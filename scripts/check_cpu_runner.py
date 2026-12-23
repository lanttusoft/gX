#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I184 — parallel runner for the checked CPU test manifest. The
#   manifest is the admission list and is intentionally not auto-discovered.
"""Run the manifest of check-cpu unittest commands concurrently."""

import argparse
import concurrent.futures
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import time

import check_plan


ROOT = check_plan.ROOT
DEFAULT_MANIFEST = ROOT / "scripts" / "fixtures" / "check_cpu_tests.txt"
TEST_PREFIX = "python3 -m unittest discover -s scripts -p "
TEST_FILE = re.compile(r"-p\s+(\S+)")


def manifest_commands(path):
    if not path.is_file():
        raise RuntimeError(f"manifest missing: {path}")
    commands = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        commands.append(line)
    return commands


def validate_commands(commands):
    if not commands:
        raise RuntimeError("manifest is empty")
    if len(commands) != len(set(commands)):
        raise RuntimeError("manifest contains duplicate commands")
    for command in commands:
        if not command.startswith(TEST_PREFIX):
            raise RuntimeError(f"not a unittest command: {command}")
        match = TEST_FILE.search(command)
        if not match:
            raise RuntimeError(f"missing test pattern: {command}")
        test_path = ROOT / "scripts" / match.group(1)
        if not test_path.is_file():
            raise RuntimeError(f"test file missing: {test_path}")


def run_one(index, command, timeout):
    started = time.monotonic()
    try:
        result = subprocess.run(
            shlex.split(command), cwd=ROOT, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=timeout)
        return {
            "index": index,
            "command": command,
            "returncode": result.returncode,
            "seconds": time.monotonic() - started,
            "output": result.stdout or "",
        }
    except subprocess.TimeoutExpired as error:
        return {
            "index": index,
            "command": command,
            "returncode": 124,
            "seconds": time.monotonic() - started,
            "output": (error.stdout or "") + "\nTIMEOUT\n",
        }
    except OSError as error:
        return {
            "index": index,
            "command": command,
            "returncode": 127,
            "seconds": time.monotonic() - started,
            "output": f"{error}\n",
        }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--check", action="store_true",
                        help="validate the manifest and exit")
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args(argv)
    if args.jobs < 1:
        parser.error("--jobs must be at least 1")
    try:
        commands = manifest_commands(args.manifest)
        validate_commands(commands)
        if args.check:
            print(f"CHECK_CPU_RUNNER: manifest OK — {len(commands)} tests")
            return 0
        if args.list:
            for command in commands:
                print(command)
            return 0
    except (OSError, RuntimeError) as error:
        print(f"CHECK_CPU_RUNNER: FAIL — {error}", file=sys.stderr)
        return 1
    print(f"CHECK_CPU_RUNNER: {len(commands)} tests, jobs={args.jobs}",
          flush=True)
    started = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(
            max_workers=args.jobs) as pool:
        futures = [pool.submit(run_one, index, command, args.timeout)
                   for index, command in enumerate(commands)]
        results = [future.result() for future in futures]
    wall = time.monotonic() - started
    failed = [result for result in results if result["returncode"] != 0]
    for result in sorted(results, key=lambda item: item["index"]):
        status = "ok" if result["returncode"] == 0 else "FAIL"
        print(f"{status:4s} {result['seconds']:7.1f}s {result['command']}",
              flush=True)
        if result["returncode"] != 0:
            print(result["output"], flush=True)
    if failed:
        print(f"CHECK_CPU_RUNNER: FAIL — {len(failed)}/{len(results)} "
              f"failed in {wall:.1f}s", file=sys.stderr)
        return 1
    print(f"CHECK_CPU_RUNNER: PASS — {len(results)}/{len(results)} "
          f"in {wall:.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
