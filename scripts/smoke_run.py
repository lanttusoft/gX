#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

# [ai: idea=GX-I270] bounded scene-smoke runner: retain failure logs under
#   scratch and print a bounded tail plus the exact replay command. Successful
#   smokes stay quiet and clean up their own log.
"""Run one bounded scene smoke and keep failure evidence."""

import argparse
import os
from pathlib import Path
import shlex
import signal
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
TAIL_LINES = 40


def tail_text(path, lines=TAIL_LINES):
    try:
        content = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return "\n".join(content.splitlines()[-lines:])


def _terminate(process):
    if os.name == "posix":
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        except ProcessLookupError:
            pass
    else:
        process.kill()


def replay_command(environment, extra_env, command):
    prefix = []
    display = environment.get("DISPLAY")
    if display:
        prefix.append(f"DISPLAY={shlex.quote(display)}")
    for item in extra_env:
        key, _, value = item.partition("=")
        prefix.append(f"{key}={shlex.quote(value)}")
    return " ".join(prefix + [shlex.join(command)])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True)
    parser.add_argument("--timeout", type=float, required=True)
    parser.add_argument("--scratch", type=Path, default=None,
                        help="scratch root (default: GX_SCRATCH or /tmp/opencode)")
    parser.add_argument("--env", action="append", default=[],
                        metavar="KEY=VALUE",
                        help="extra environment entry for the smoke")
    parser.add_argument("command", nargs=argparse.REMAINDER,
                        help="command after --")
    args = parser.parse_args(argv)
    command = args.command
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        print("SMOKE_RUN: FAIL — no command after --", file=sys.stderr)
        return 2
    environment = dict(os.environ)
    for item in args.env:
        if "=" not in item:
            print(f"SMOKE_RUN: FAIL — invalid --env {item!r}", file=sys.stderr)
            return 2
        key, value = item.split("=", 1)
        environment[key] = value
    scratch = args.scratch or Path(
        os.environ.get("GX_SCRATCH", "/tmp/opencode"))
    scratch.mkdir(parents=True, exist_ok=True)
    safe_name = "".join(ch if ch.isalnum() or ch in "-_." else "_"
                        for ch in args.name)
    descriptor, filename = tempfile.mkstemp(
        prefix=f"gx_smoke_{safe_name}_", suffix=".log", dir=str(scratch))
    log_path = Path(filename)
    replay = replay_command(environment, args.env, command)
    timed_out = False
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8",
                       errors="replace") as stream:
            try:
                process = subprocess.Popen(
                    command, cwd=str(ROOT), env=environment, stdout=stream,
                    stderr=subprocess.STDOUT,
                    start_new_session=(os.name == "posix"))
            except OSError as error:
                print(f"SMOKE_RUN: FAIL — name={args.name} cannot run "
                      f"{command[0]}: {error}", file=sys.stderr)
                return 127
            try:
                returncode = process.wait(timeout=args.timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
                _terminate(process)
                process.wait()
                returncode = 124
    except Exception:
        log_path.unlink(missing_ok=True)
        raise
    if returncode == 0 and not timed_out:
        log_path.unlink(missing_ok=True)
        return 0
    state = (f"timed out after {args.timeout:g}s" if timed_out
             else f"exit={returncode}")
    print(f"SMOKE_RUN: FAIL — name={args.name} {state} log={log_path}")
    print(f"SMOKE_RUN: replay: {replay}")
    tail = tail_text(log_path)
    if tail:
        print(f"SMOKE_RUN: last {TAIL_LINES} lines of {log_path}:")
        print(tail)
    return 124 if timed_out else (returncode or 1)


if __name__ == "__main__":
    sys.exit(main())
