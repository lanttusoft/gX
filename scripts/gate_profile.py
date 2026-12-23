#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I254 — opt-in gate-internal process profiler. Disabled by default;
#   set GX_GATE_PROFILE_JSON=<path> on a gate script to write per-process
#   wall timings, labels, offsets and residual time without changing gate
#   output or verdicts.
"""Opt-in per-process timing records for gate and check scripts."""

import atexit
import copy
import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time


ENV_PATH = "GX_GATE_PROFILE_JSON"
SCHEMA_VERSION = 1
KIND = "gx-gate-profile"
ROOT = Path(__file__).resolve().parents[1]
_STARTED_AT = datetime.datetime.now(datetime.timezone.utc)
_STARTED_MONO = time.monotonic()
_EVENTS = []
_CAPTURES = []
_LOCK = threading.Lock()


def profile_path():
    value = os.environ.get(ENV_PATH)
    if value is None or not value.strip():
        return None
    return Path(value)


def enabled():
    return profile_path() is not None


def _env_positive_int(name):
    raw = os.environ.get(name, "").strip()
    if not raw:
        return None
    try:
        value = int(raw)
    except ValueError:
        return None
    return value if value > 0 else None


def audit_concurrency():
    return {
        "gate": os.environ.get("GX_AUDIT_GATE", ""),
        "outer_jobs": _env_positive_int("GX_AUDIT_OUTER_JOBS"),
    }


def record_capture_stats(summary):
    if not enabled() or not isinstance(summary, dict):
        return
    with _LOCK:
        _CAPTURES.append(copy.deepcopy(summary))


def _iso(value):
    if value.tzinfo is None:
        value = value.replace(tzinfo=datetime.timezone.utc)
    return value.astimezone(datetime.timezone.utc).isoformat(
        timespec="seconds").replace("+00:00", "Z")


def _script_name():
    raw = sys.argv[0] if sys.argv else ""
    if not raw:
        return ""
    path = Path(raw)
    try:
        return str(path.resolve().relative_to(ROOT.resolve()))
    except (OSError, ValueError):
        return path.name


def _program_name(command):
    if isinstance(command, (str, os.PathLike)):
        parts = str(command).strip().split()
        program = parts[0] if parts else str(command)
    elif command:
        program = str(command[0])
    else:
        program = ""
    return Path(program).name


def _default_label(command, program):
    if isinstance(command, (str, os.PathLike)):
        text = " ".join(str(command).strip().split()[:3])
    else:
        parts = [str(part) for part in command]
        text = " ".join(parts[:3])
    text = text[:160]
    return text or program or "process"


def run(command, *, label=None, **kwargs):
    if not enabled():
        return subprocess.run(command, **kwargs)
    program = _program_name(command)
    if label is None:
        label = _default_label(command, program)
    started = time.monotonic()
    offset = started - _STARTED_MONO
    returncode = None
    error_name = None
    try:
        result = subprocess.run(command, **kwargs)
        returncode = result.returncode
        return result
    except BaseException as error:
        error_name = type(error).__name__
        raise
    finally:
        event = {
            "kind": "process",
            "label": str(label),
            "program": program,
            "seconds": round(time.monotonic() - started, 4),
            "returncode": returncode,
            "error": error_name,
            "offset": round(offset, 4),
        }
        if enabled():
            with _LOCK:
                _EVENTS.append(event)


def _by_label(events):
    totals = {}
    for event in events:
        label = event["label"]
        bucket = totals.setdefault(
            label, {"count": 0, "seconds": 0.0, "returncodes": []})
        bucket["count"] += 1
        bucket["seconds"] += float(event["seconds"])
        code = event.get("returncode")
        if code is not None and code not in bucket["returncodes"]:
            bucket["returncodes"].append(code)
    ordered = sorted(totals.items(),
                     key=lambda item: (-item[1]["seconds"], item[0]))
    result = {}
    for label, bucket in ordered:
        result[label] = {
            "count": bucket["count"],
            "seconds": round(bucket["seconds"], 4),
            "returncodes": sorted(bucket["returncodes"]),
        }
    return result


def build_payload():
    finished_at = datetime.datetime.now(datetime.timezone.utc)
    wall = time.monotonic() - _STARTED_MONO
    with _LOCK:
        events = sorted(_EVENTS, key=lambda item: item["offset"])
        captures = copy.deepcopy(_CAPTURES)
    process_seconds = round(
        sum(float(event["seconds"]) for event in events), 4)
    return {
        "schema": KIND,
        "version": SCHEMA_VERSION,
        "script": _script_name(),
        "started": _iso(_STARTED_AT),
        "finished": _iso(finished_at),
        "wall_seconds": round(wall, 4),
        "process_count": len(events),
        "process_seconds": process_seconds,
        "residual_seconds": round(wall - process_seconds, 4),
        "by_label": _by_label(events),
        "events": events,
        "concurrency": audit_concurrency(),
        "capture_pools": captures,
    }


def default_export_path():
    current = profile_path()
    if current is None:
        return
    payload = build_payload()
    try:
        current.parent.mkdir(parents=True, exist_ok=True)
        current.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    except OSError as error:
        print(f"GATE_PROFILE: cannot write {current}: {error}",
              file=sys.stderr)


def detach_parent_export():
    os.environ.pop(ENV_PATH, None)


atexit.register(default_export_path)
