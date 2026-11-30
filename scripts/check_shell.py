#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I184 — optional SHELL proxy for make check timing. It is a normal
#   /bin/sh execution when GX_CHECK_PROFILE_LOG is unset.
"""Time make recipe commands and append JSONL records."""

import json
import os
from pathlib import Path
import subprocess
import sys
import time


def main():
    args = sys.argv[1:]
    log_path = os.environ.get("GX_CHECK_PROFILE_LOG")
    if not log_path:
        os.execvp("/bin/sh", ["/bin/sh"] + args)
    command = args[1] if len(args) >= 2 and args[0] == "-c" else " ".join(args)
    started = time.monotonic()
    result = subprocess.run(["/bin/sh"] + args)
    elapsed = time.monotonic() - started
    record = {
        "seconds": round(elapsed, 4),
        "returncode": result.returncode,
        "command": command[:600],
        "pid": os.getpid(),
    }
    path = Path(log_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as handle:
        handle.write(json.dumps(record) + "\n")
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
