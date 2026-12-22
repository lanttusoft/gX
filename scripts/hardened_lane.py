#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

# [ai: idea=GX-I272] opt-in hardened verification-lane orchestration (Astra H1).
#   Runs existing compiler/hardening/sanitize/clang/tsan targets sequentially,
#   validates native --test-only results through unit_result, and emits an
#   explicit PASS/FAIL/SKIPPED/UNAVAILABLE engineering summary. It never
#   replaces check-fast/check/check-all or issues release certification.
"""Orchestrate and summarize the opt-in gX hardened verification lane."""

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

import unit_result


ROOT = Path(__file__).resolve().parents[1]
SCHEMA_VERSION = 1
STAGES = (
    {
        "name": "compiler",
        "description": "Compiler probes, language modes and effective Release/"
                       "warning flags",
        "configuration": "configured Debug build compiler feature report",
        "target": "compiler-check",
        "build_dir": "build",
        "marker": "COMPILER_CHECK: PASS",
        "require_suite": False,
        "preflight_tools": ("cmake", "make"),
        "skip_markers": (),
        "compiler_probe": (),
    },
    {
        "name": "hardening",
        "description": "RelWithDebInfo GX_HARDEN=ON ELF protections and real "
                       "unit suite",
        "configuration": "RelWithDebInfo + GX_HARDEN=ON",
        "target": "hardening-check",
        "build_dir": "build/harden",
        "marker": "HARDENING_CHECK: PASS",
        "require_suite": False,
        "preflight_tools": ("cmake", "make", "readelf"),
        "skip_markers": ("HARDENING_CHECK: SKIP",),
        "compiler_probe": (),
    },
    {
        "name": "sanitize",
        "description": "Debug ASan+UBSan build, fixture checks and real unit "
                       "suite",
        "configuration": "Debug + GX_SANITIZE=ON (ASan + UBSan)",
        "target": "sanitize-check",
        "build_dir": "build/sanitize",
        "marker": "UNIT_RESULT: PASS",
        "require_suite": True,
        "preflight_tools": ("cmake", "make"),
        "skip_markers": (),
        "compiler_probe": ("-fsanitize=address,undefined",),
    },
    {
        "name": "clang",
        "description": "Clang Debug build, compiler-feature report and real "
                       "unit suite",
        "configuration": "Debug + Clang (GCC release reference unchanged)",
        "target": "clang-check",
        "build_dir": "build/clang",
        "marker": "UNIT_RESULT: PASS",
        "require_suite": True,
        "preflight_tools": ("cmake", "make", "clang", "clang++"),
        "skip_markers": (),
        "compiler_probe": (),
    },
    {
        "name": "tsan",
        "description": "Debug ThreadSanitizer build and real unit suite",
        "configuration": "Debug + GX_TSAN=ON (ThreadSanitizer)",
        "target": "tsan-check",
        "build_dir": "build/tsan",
        "marker": "UNIT_RESULT: PASS",
        "require_suite": True,
        "preflight_tools": ("cmake", "make"),
        "skip_markers": (),
        "compiler_probe": ("-fsanitize=thread",),
    },
)


def stage_names():
    return [stage["name"] for stage in STAGES]


def stage_command(stage, make="make"):
    return [make, "-s", stage["target"]]


def _version_line(command):
    try:
        result = subprocess.run(
            [command, "--version"], stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, timeout=15, check=False)
    except (OSError, subprocess.SubprocessError):
        return "unavailable"
    lines = [line.strip() for line in (result.stdout or "").splitlines()
             if line.strip()]
    return lines[0][:160] if lines else "unavailable"


def collect_tools(which=shutil.which, version=_version_line):
    tools = {}
    for name in ("cc", "gcc", "clang", "clang++", "cmake", "make", "readelf"):
        path = which(name)
        tools[name] = version(path) if path else "unavailable"
    return tools


def host_info():
    return {
        "platform": sys.platform,
        "machine": platform.machine(),
        "python": platform.python_version(),
    }


def compiler_flags_supported(flags, which=shutil.which):
    cc_setting = os.environ.get("CC", "").strip()
    if cc_setting:
        compiler = shlex.split(cc_setting)[0]
    else:
        compiler = which("cc") or which("gcc")
    if not compiler:
        return "C compiler not found for sanitizer capability probe"
    with tempfile.TemporaryDirectory(prefix="gx_hardened_probe_") as directory:
        output = Path(directory) / "probe"
        try:
            result = subprocess.run(
                [compiler, *flags, "-x", "c", "-", "-o", str(output)],
                input="int main(void) { return 0; }\n",
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                timeout=60, check=False)
        except (OSError, subprocess.SubprocessError) as error:
            return f"compiler capability probe unavailable: {error}"
    if result.returncode != 0:
        return ("C compiler does not support/link "
                f"{' '.join(flags)}")
    return ""


def preflight_stage(stage, which=shutil.which, probe=compiler_flags_supported):
    for tool in stage["preflight_tools"]:
        if not which(tool):
            return f"missing prerequisite tool: {tool}"
    flags = stage.get("compiler_probe", ())
    if flags:
        error = probe(flags)
        if error:
            return error
    return ""


def run_command(command):
    environment = dict(os.environ)
    environment["LC_ALL"] = "C"
    environment["LANG"] = "C"
    try:
        result = subprocess.run(
            command, cwd=str(ROOT), env=environment, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=3600,
            check=False)
        return result.returncode, result.stdout or ""
    except FileNotFoundError as error:
        return 127, str(error)
    except subprocess.TimeoutExpired as error:
        output = error.stdout or ""
        if isinstance(output, bytes):
            output = output.decode("utf-8", "replace")
        return 124, output + "\ncommand timed out"


def classify_stage(stage, returncode, output):
    if returncode != 0:
        return "FAIL", f"command exited {returncode}"
    for marker in stage["skip_markers"]:
        if marker in output:
            return "SKIPPED", marker
    if stage["require_suite"]:
        error = unit_result.validate(
            returncode, output, require_suite=True,
            label=f"{stage['name']} unit suite")
        if error:
            return "FAIL", error
    if stage["marker"] not in output:
        return "FAIL", f"expected marker missing: {stage['marker']}"
    return "PASS", ""


def tail_output(output, limit=40, max_chars=4000):
    lines = (output or "").strip().splitlines()
    text = "\n".join(lines[-limit:])
    if len(text) > max_chars:
        text = text[-max_chars:]
    return text


def run_lane(stages=STAGES, runner=None, preflight=None, tools=None,
             skipped=(), clock=time.monotonic, timestamp=None):
    runner = run_command if runner is None else runner
    preflight = preflight_stage if preflight is None else preflight
    tools = collect_tools() if tools is None else dict(tools)
    skipped = tuple(skipped)
    known = {stage["name"] for stage in stages}
    unknown = sorted(name for name in skipped if name not in known)
    if unknown:
        raise ValueError("unknown stage(s) to skip: " + ", ".join(unknown))
    timestamp = timestamp or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    started = clock()
    records = []
    counts = Counter({"PASS": 0, "FAIL": 0, "SKIPPED": 0, "UNAVAILABLE": 0})
    for stage in stages:
        record = {
            "name": stage["name"],
            "description": stage["description"],
            "configuration": stage["configuration"],
            "build_dir": stage["build_dir"],
            "target": stage["target"],
            "command": " ".join(stage_command(stage)),
            "marker": stage["marker"],
            "require_suite": stage["require_suite"],
            "status": "",
            "reason": "",
            "returncode": None,
            "seconds": 0.0,
            "output_tail": "",
        }
        if stage["name"] in skipped:
            record["status"] = "SKIPPED"
            record["reason"] = "explicitly skipped by --skip"
        else:
            reason = preflight(stage)
            if reason:
                record["status"] = "UNAVAILABLE"
                record["reason"] = reason
            else:
                stage_start = clock()
                result = runner(stage_command(stage))
                record["seconds"] = round(clock() - stage_start, 3)
                returncode, output = result
                record["returncode"] = returncode
                status, reason = classify_stage(stage, returncode, output)
                record["status"] = status
                record["reason"] = reason
                if status != "PASS":
                    record["output_tail"] = tail_output(output)
        counts[record["status"]] += 1
        records.append(record)
    if counts["FAIL"]:
        verdict = "FAIL"
    elif counts["SKIPPED"] or counts["UNAVAILABLE"]:
        verdict = "INCOMPLETE"
    else:
        verdict = "PASS"
    summary = {
        "schema": SCHEMA_VERSION,
        "kind": "hardened-lane",
        "engineering_only": True,
        "certification": False,
        "timestamp": timestamp,
        "duration_seconds": round(clock() - started, 3),
        "host": host_info(),
        "tools": tools,
        "stages": records,
        "counts": {key: counts[key] for key in
                   ("PASS", "FAIL", "SKIPPED", "UNAVAILABLE")},
        "verdict": verdict,
        "exit_code": 0 if verdict == "PASS" else 1,
        "cautions": [
            "hardened lane is opt-in engineering evidence only; not release "
            "certification, Lean proof or a replacement for check-fast, "
            "check or check-all",
            "PASS requires every selected stage to pass; FAIL or any "
            "SKIPPED/UNAVAILABLE stage yields FAIL/INCOMPLETE and exits "
            "nonzero",
            "missing tools or unsupported sanitizer/TSan instrumentation are "
            "reported explicitly and never count as PASS",
            "stage build directories stay separate; default Release payload/"
            "BSS caps, gates and plans are unchanged",
        ],
    }
    return summary


def planned_stages(stages=STAGES, skipped=()):
    skipped = set(skipped)
    plan = []
    for stage in stages:
        plan.append({
            "name": stage["name"],
            "description": stage["description"],
            "configuration": stage["configuration"],
            "build_dir": stage["build_dir"],
            "command": " ".join(stage_command(stage)),
            "marker": stage["marker"],
            "require_suite": stage["require_suite"],
            "preflight_tools": list(stage["preflight_tools"]),
            "compiler_probe": list(stage["compiler_probe"]),
            "skipped": stage["name"] in skipped,
        })
    return plan


def format_plan(stages=STAGES, skipped=()):
    lines = [
        "HARDENED_LANE PLAN: dry-run only; pass --run or make "
        "check-hardened to execute",
    ]
    for item in planned_stages(stages, skipped):
        status = "SKIP" if item["skipped"] else "PLAN"
        lines.append(
            f"  {item['name']:9s} {status:4s} {item['command']:30s} "
            f"build={item['build_dir']:14s} marker={item['marker']} "
            f"({item['configuration']})")
    lines.append("  note: PASS requires every stage to pass; "
                 "SKIPPED/UNAVAILABLE stages make the verdict INCOMPLETE")
    return "\n".join(lines)


def format_summary(summary):
    counts = summary["counts"]
    lines = [
        "HARDENED_LANE: engineering evidence only; not release certification",
        f"  verdict  {summary['verdict']} (PASS={counts['PASS']} "
        f"FAIL={counts['FAIL']} SKIPPED={counts['SKIPPED']} "
        f"UNAVAILABLE={counts['UNAVAILABLE']})",
        f"  host     {summary['host']['platform']} "
        f"{summary['host']['machine']} python {summary['host']['python']}",
        f"  tools    cc={summary['tools'].get('cc', 'unavailable')}; "
        f"clang={summary['tools'].get('clang', 'unavailable')}",
        f"  elapsed  {summary['duration_seconds']}s at "
        f"{summary['timestamp']}",
    ]
    for stage in summary["stages"]:
        line = (f"  {stage['name']:9s} {stage['status']:11s} "
                f"{stage['seconds']:6.2f}s {stage['target']} "
                f"[{stage['configuration']}]")
        if stage["reason"]:
            line += " — " + stage["reason"]
        lines.append(line)
        if stage["output_tail"] and stage["status"] != "PASS":
            for tail_line in stage["output_tail"].splitlines():
                lines.append("    | " + tail_line)
    for caution in summary["cautions"]:
        lines.append("  caution: " + caution)
    return "\n".join(lines)


def main(argv=None, *, runner=None, preflight=None, tools=None,
         clock=time.monotonic, timestamp=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--run", action="store_true",
                      help="execute stages")
    mode.add_argument("--plan", action="store_true",
                      help="print the dry-run plan (default)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--summary", type=Path,
                        help="write the JSON evidence summary (requires --run)")
    parser.add_argument("--skip", action="append", default=[],
                        metavar="STAGE", help="explicitly mark a stage SKIPPED")
    args = parser.parse_args(argv)
    try:
        known = set(stage_names())
        unknown = sorted(name for name in args.skip if name not in known)
        if unknown:
            raise ValueError(
                "unknown stage(s) to skip: " + ", ".join(unknown))
        if not args.run:
            if args.summary:
                raise ValueError("--summary requires --run")
            if args.json:
                print(json.dumps({
                    "schema": SCHEMA_VERSION,
                    "mode": "plan",
                    "engineering_only": True,
                    "stages": planned_stages(STAGES, args.skip),
                }, indent=2, sort_keys=True))
            else:
                print(format_plan(STAGES, args.skip))
            return 0
        summary = run_lane(
            STAGES, runner=runner, preflight=preflight, tools=tools,
            skipped=args.skip, clock=clock, timestamp=timestamp)
        if args.summary:
            args.summary.parent.mkdir(parents=True, exist_ok=True)
            args.summary.write_text(
                json.dumps(summary, indent=2, sort_keys=True) + "\n",
                encoding="utf-8")
        if args.json:
            print(json.dumps(summary, indent=2, sort_keys=True))
        else:
            print(format_summary(summary))
        return summary["exit_code"]
    except (OSError, RuntimeError, ValueError) as error:
        print(f"HARDENED_LANE: FAIL — {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
