#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I123 — run one gate command against a private GX_SCRATCH. A pass
#   removes the scratch; a failure keeps it and prints the evidence path.

import argparse
import os
import subprocess
import sys
from pathlib import Path

import audit_common as audit
#ai: GX-I254 — wrapper keeps the child gate's profile path but does not write its own.
import gate_profile


def main():
    parser = argparse.ArgumentParser(
        description="Run a gate with a per-run GX_SCRATCH.")
    parser.add_argument("--name", required=True,
                        help="stable gate name for the scratch directory")
    parser.add_argument("--root", type=Path, default=None,
                        help="parent directory (default: audit scratch root)")
    parser.add_argument("--keep-evidence", action="store_true",
                        help="keep the scratch directory even on success")
    parser.add_argument("command", nargs=argparse.REMAINDER,
                        help="command to run after --")
    args = parser.parse_args()
    command = args.command
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        print("GATE_SCRATCH: no command after --", file=sys.stderr)
        return 2
    root = args.root or audit.SCRATCH
    with audit.scratch_run(args.name, root=root,
                           keep=args.keep_evidence) as run:
        environment = dict(os.environ)
        environment["GX_SCRATCH"] = str(run)
        gate_profile.detach_parent_export()
        try:
            result = subprocess.run(command, cwd=str(audit.ROOT),
                                    env=environment)
        except OSError as error:
            print(f"GATE_SCRATCH: cannot run {command[0]}: {error}",
                  file=sys.stderr)
            raise SystemExit(127)
        if result.returncode != 0:
            raise SystemExit(result.returncode)
    return 0


if __name__ == "__main__":
    sys.exit(main())
