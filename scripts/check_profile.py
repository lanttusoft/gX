#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I184 — run a Makefile check lane through the timing SHELL proxy and
#   report the slowest recipe commands. Nested make totals are marked and
#   excluded from the leaf sum.
#ai: GX-I253 — group command wall time by lane category and bind the profile
#   to git revision, binary identity, job counts and wall-clock timestamps.
"""Profile make check / check-fast command timings."""

import argparse
import datetime
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

import gate_receipt


ROOT = Path(__file__).resolve().parents[1]
SHELL_PROXY = ROOT / "scripts" / "check_shell.py"
CATEGORY_ORDER = (
    "nested_make",
    "build",
    "build_internal",
    "native_test",
    "python_suite",
    "direct_display",
    "dispatcher",
    "python_script",
    "other",
)
NESTED_CATEGORIES = ("nested_make", "build_internal")
BUILD_WRAPPER_RE = re.compile(
    r"^(?:bash\s+)?(?:\S*/)?build\.sh(?:\s|$)")
BUILD_CMD_RE = re.compile(r"^(?:[^\s;&|]*/)?cmake(?:\s|$)")
BUILD_INTERNAL_RE = re.compile(
    r"^/[^\s]*/cmake(?:\s|$)"
    r"|^cd\s+\S+\s+&&\s+(?:\S*/)?(?:cmake|ctest|g?make)(?:\s|$)"
    r"|^(?:\S*/)?g?make\b.*\s-f\s+\S*(?:CMakeFiles|build\.make)")
NESTED_MAKE_RE = re.compile(
    r"^(?:\$\(MAKE\)|(?:[^\s;&|]*/)?g?make)(?:\s|$)")
NATIVE_RE = re.compile(
    r"(?:^|[;\s])(?:\./)?build/(?:[^\s;]*/)?gX_build(?:\s|$)")


def load_records(path):
    records = []
    if not path.is_file():
        return records
    for line in path.read_text().splitlines():
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if (isinstance(record, dict)
                and isinstance(record.get("seconds"), (int, float))
                and isinstance(record.get("command"), str)):
            records.append(record)
    return records


def is_nested(command):
    return bool(NESTED_MAKE_RE.match(command.lstrip()))


def classify_command(command):
    stripped = command.lstrip()
    if BUILD_WRAPPER_RE.match(stripped):
        return "build"
    if BUILD_INTERNAL_RE.match(stripped):
        return "build_internal"
    if is_nested(stripped):
        return "nested_make"
    if BUILD_CMD_RE.match(stripped):
        return "build"
    if ("scripts/audit_summary.py" in stripped
            or "scripts/gates.py" in stripped):
        return "dispatcher"
    if ("DISPLAY=" in stripped[:160]):
        return "direct_display"
    if NATIVE_RE.search(stripped):
        return "native_test"
    if re.match(r"^python3\s+-m\s+unittest(?:\s|$)", stripped):
        return "python_suite"
    if re.match(
            r"^python3\s+scripts/(?:test_[A-Za-z0-9_]+\.py|"
            r"check_cpu_runner\.py)(?:\s|$)", stripped):
        return "python_suite"
    if re.match(r"^python3\s+scripts/[A-Za-z0-9_./-]+\.py(?:\s|$)",
                stripped):
        return "python_script"
    return "other"


def record_interval(record):
    started = record.get("started_at")
    finished = record.get("finished_at")
    if (isinstance(started, (int, float))
            and isinstance(finished, (int, float))
            and finished >= started):
        return float(started), float(finished)
    return None


def build_wrapper_spans(records):
    spans = []
    for record in records:
        if BUILD_WRAPPER_RE.match(record["command"].lstrip()):
            interval = record_interval(record)
            if interval is not None:
                spans.append(interval)
    return spans


def classify_record(record, spans):
    stripped = record["command"].lstrip()
    if BUILD_WRAPPER_RE.match(stripped):
        return "build"
    interval = record_interval(record)
    if (interval is not None
            and any(start - 1e-6 <= interval[0]
                    and interval[1] <= finish + 1e-6
                    for start, finish in spans)):
        return "build_internal"
    return classify_command(record["command"])


def classify_records(records):
    spans = build_wrapper_spans(records)
    return [(record, classify_record(record, spans))
            for record in records]


def summarize_groups(records, classified=None):
    if classified is None:
        classified = classify_records(records)
    totals = {
        name: {"commands": 0, "seconds": 0.0,
               "leaf_commands": 0, "leaf_seconds": 0.0}
        for name in CATEGORY_ORDER
    }
    for record, category in classified:
        bucket = totals.setdefault(
            category,
            {"commands": 0, "seconds": 0.0,
             "leaf_commands": 0, "leaf_seconds": 0.0})
        seconds = float(record["seconds"])
        bucket["commands"] += 1
        bucket["seconds"] += seconds
        if category not in NESTED_CATEGORIES:
            bucket["leaf_commands"] += 1
            bucket["leaf_seconds"] += seconds
    for bucket in totals.values():
        bucket["seconds"] = round(bucket["seconds"], 4)
        bucket["leaf_seconds"] = round(bucket["leaf_seconds"], 4)
    return totals


def display_path(path):
    resolved = Path(path).resolve()
    try:
        return str(resolved.relative_to(ROOT.resolve()))
    except ValueError:
        return str(resolved)


def binary_identity(path):
    path = Path(path)
    result = {"path": display_path(path)}
    if path.is_file():
        result.update(gate_receipt.file_identity(path))
        result["exists"] = True
    else:
        result.update({"sha256": None, "bytes": None, "exists": False})
    return result


def git_metadata(root=ROOT):
    return gate_receipt.git_identity(root)


def timestamp(value=None):
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if value.tzinfo is None:
        value = value.replace(tzinfo=datetime.timezone.utc)
    return value.astimezone(datetime.timezone.utc).isoformat(
        timespec="seconds").replace("+00:00", "Z")


def summarize(records, target, returncode, wall, top, *, git=None,
              binary=None, jobs=None, cpu_jobs=None, started=None,
              finished=None):
    classified = classify_records(records)
    leaves = [record for record, category in classified
              if category not in NESTED_CATEGORIES]
    ordered = sorted(records, key=lambda item: item["seconds"], reverse=True)
    result = {
        "target": target,
        "returncode": returncode,
        "started": timestamp(started),
        "finished": timestamp(finished),
        "wall_seconds": round(wall, 4),
        "commands": len(records),
        "leaf_commands": len(leaves),
        "leaf_seconds": round(
            sum(float(item["seconds"]) for item in leaves), 4),
        "jobs": jobs,
        "cpu_jobs": cpu_jobs,
        "git": git or {},
        "binary": binary or {},
        "groups": summarize_groups(records, classified),
        "top": ordered[:top],
    }
    return result


def env_int(name):
    value = os.environ.get(name)
    if value is None or not value.strip():
        return None
    try:
        return int(value)
    except ValueError:
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", default="check")
    parser.add_argument("--json", type=Path,
                        default=ROOT / "build" / "check-profile.json")
    parser.add_argument("--log", type=Path,
                        default=ROOT / "build" / "check-profile.jsonl")
    parser.add_argument("--top", type=int, default=30)
    parser.add_argument("--jobs", type=int, default=None,
                        help="audit job count used by the lane")
    parser.add_argument("--cpu-jobs", type=int, default=None,
                        help="CPU test runner job count used by the lane")
    parser.add_argument("--binary", type=Path,
                        default=ROOT / "build" / "gX_build")
    args = parser.parse_args()
    if not SHELL_PROXY.is_file():
        print("CHECK_PROFILE: timing shell missing", file=sys.stderr)
        return 1
    make = shutil.which("make")
    if not make:
        print("CHECK_PROFILE: make missing", file=sys.stderr)
        return 1
    jobs = args.jobs if args.jobs is not None else env_int("AUDIT_JOBS")
    cpu_jobs = (args.cpu_jobs if args.cpu_jobs is not None
                else env_int("CPU_TEST_JOBS"))
    args.log.parent.mkdir(parents=True, exist_ok=True)
    args.log.write_text("")
    environment = dict(os.environ)
    environment["GX_CHECK_PROFILE_LOG"] = str(args.log)
    started = datetime.datetime.now(datetime.timezone.utc)
    started_mono = time.monotonic()
    result = subprocess.run(
        [make, "SHELL=" + str(SHELL_PROXY), args.target],
        cwd=ROOT, env=environment)
    wall = time.monotonic() - started_mono
    finished = datetime.datetime.now(datetime.timezone.utc)
    records = load_records(args.log)
    summary = summarize(
        records, args.target, result.returncode, wall, args.top,
        git=git_metadata(), binary=binary_identity(args.binary),
        jobs=jobs, cpu_jobs=cpu_jobs, started=started, finished=finished)
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(summary, indent=2) + "\n")
    print(f"CHECK_PROFILE: target={args.target} rc={result.returncode} "
          f"commands={summary['commands']} leaves={summary['leaf_commands']} "
          f"wall={summary['wall_seconds']:.2f}s "
          f"leaf-sum={summary['leaf_seconds']:.2f}s")
    git = summary["git"]
    binary = summary["binary"]
    print(f"CHECK_PROFILE: git={git.get('head') or '?'} "
          f"branch={git.get('branch') or '?'} "
          f"dirty={git.get('tracked_dirty')} "
          f"binary={binary.get('sha256') or '?'} "
          f"jobs={summary['jobs']} cpu_jobs={summary['cpu_jobs']}")
    for category in CATEGORY_ORDER:
        bucket = summary["groups"].get(category, {})
        if bucket.get("commands"):
            print(f"  group {category:14s} commands={bucket['commands']} "
                  f"seconds={bucket['seconds']:.2f} "
                  f"leaf_commands={bucket['leaf_commands']} "
                  f"leaf_seconds={bucket['leaf_seconds']:.2f}")
    for record in summary["top"]:
        nested = " nested" if is_nested(record["command"]) else ""
        print(f"  {record['seconds']:8.2f}s rc={record['returncode']} "
              f"{nested} {record['command'][:160]}")
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
