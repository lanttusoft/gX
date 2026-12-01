#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I184 — opt-in parallel runner for the CPU-lane unittest processes.
#   It discovers the test commands from check-cpu, runs each in its own
#   process (as the Makefile does), and keeps output/latency attributable.
"""Run the check-cpu unittest commands concurrently."""

import argparse
import concurrent.futures
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time

import check_plan


ROOT = check_plan.ROOT


def test_commands(target):
    recipes = check_plan.parse_recipes(check_plan.MAKEFILE.read_text())
    commands = []
    seen = set()
    for _, command in check_plan.expand_target(target, recipes):
        if not check_plan.classify(command).startswith("test:"):
            continue
        if command in seen:
            continue
        seen.add(command)
        commands.append(command)
    return commands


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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", default="check-cpu")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be at least 1")
    commands = test_commands(args.target)
    if not commands:
        print(f"CHECK_CPU_RUNNER: no unittest commands in {args.target}",
              file=sys.stderr)
        return 1
    if args.list:
        for command in commands:
            print(command)
        return 0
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
