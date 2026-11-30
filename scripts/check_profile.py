#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I184 — run a Makefile check lane through the timing SHELL proxy and
#   report the slowest recipe commands. Nested make totals are marked and
#   excluded from the leaf sum.
"""Profile make check / check-fast command timings."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time


ROOT = Path(__file__).resolve().parents[1]
SHELL_PROXY = ROOT / "scripts" / "check_shell.py"


def load_records(path):
    records = []
    if not path.is_file():
        return records
    for line in path.read_text().splitlines():
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict) and "seconds" in record:
            records.append(record)
    return records


def is_nested(command):
    stripped = command.lstrip()
    return stripped.startswith(("make ", "$(MAKE)", "make -"))


def summarize(records, target, returncode, wall, top):
    leaves = [record for record in records if not is_nested(record["command"])]
    ordered = sorted(records, key=lambda item: item["seconds"], reverse=True)
    result = {
        "target": target,
        "returncode": returncode,
        "wall_seconds": round(wall, 4),
        "commands": len(records),
        "leaf_commands": len(leaves),
        "leaf_seconds": round(sum(item["seconds"] for item in leaves), 4),
        "top": ordered[:top],
    }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", default="check")
    parser.add_argument("--json", type=Path,
                        default=ROOT / "build" / "check-profile.json")
    parser.add_argument("--log", type=Path,
                        default=ROOT / "build" / "check-profile.jsonl")
    parser.add_argument("--top", type=int, default=30)
    args = parser.parse_args()
    if not SHELL_PROXY.is_file():
        print("CHECK_PROFILE: timing shell missing", file=sys.stderr)
        return 1
    make = shutil.which("make")
    if not make:
        print("CHECK_PROFILE: make missing", file=sys.stderr)
        return 1
    args.log.parent.mkdir(parents=True, exist_ok=True)
    args.log.write_text("")
    environment = dict(os.environ)
    environment["GX_CHECK_PROFILE_LOG"] = str(args.log)
    started = time.monotonic()
    result = subprocess.run(
        [make, "SHELL=" + str(SHELL_PROXY), args.target],
        cwd=ROOT, env=environment)
    wall = time.monotonic() - started
    records = load_records(args.log)
    summary = summarize(records, args.target, result.returncode, wall,
                        args.top)
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(summary, indent=2) + "\n")
    print(f"CHECK_PROFILE: target={args.target} rc={result.returncode} "
          f"commands={summary['commands']} leaves={summary['leaf_commands']} "
          f"wall={summary['wall_seconds']:.2f}s "
          f"leaf-sum={summary['leaf_seconds']:.2f}s")
    for record in summary["top"]:
        nested = " nested" if is_nested(record["command"]) else ""
        print(f"  {record['seconds']:8.2f}s rc={record['returncode']} "
              f"{nested} {record['command'][:160]}")
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
