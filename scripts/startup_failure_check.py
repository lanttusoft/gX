#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I116 K2 — a mandatory backend failure must stop before window/GL
#   resource acquisition, exit nonzero, skip full teardown and leave the
#   existing settings file byte-identical. This is a CPU-only startup witness.
# [ai: idea=GX-I301, reason="assert actionable startup guidance on failure"]

import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "build/gX_build"


def main():
    if not BIN.is_file():
        print(f"STARTUP_FAILURE: missing binary {BIN}", file=sys.stderr)
        return 1
    scratch = Path(os.environ.get("GX_SCRATCH", "/tmp/opencode"))
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="startup-failure-",
                                     dir=scratch) as temporary:
        work = Path(temporary)
        settings = work / "settings.json"
        settings.write_text('{"sentinel":1}\n')
        before = hashlib.sha256(settings.read_bytes()).hexdigest()
        environment = dict(os.environ)
        for key in ("DISPLAY", "WAYLAND_DISPLAY", "GX_NO_SETTINGS_SAVE",
                    "GX_SETTINGS_PATH", "GX_FORCE_BACKEND_FAIL"):
            environment.pop(key, None)
        environment["GX_FORCE_BACKEND_FAIL"] = "1"
        environment["GX_SETTINGS_PATH"] = str(settings)
        environment["GX_SCRATCH"] = str(scratch)
        environment["GX_SKIP_TESTS"] = "1"
        result = subprocess.run(
            [str(BIN), "--screenWidth", "640", "--screenHeight", "480",
             "--gfx"], cwd=ROOT, env=environment, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        output = result.stdout or ""
        after = hashlib.sha256(settings.read_bytes()).hexdigest()
        if result.returncode == 0:
            print("STARTUP_FAILURE: FAIL — forced backend failure exited 0",
                  file=sys.stderr)
            print(output[-3000:], file=sys.stderr)
            return 1
        if "Backend: forced failure" not in output:
            print("STARTUP_FAILURE: FAIL — forced failure trace missing",
                  file=sys.stderr)
            print(output[-3000:], file=sys.stderr)
            return 1
        if "Backend: InitWindow(" in output:
            print("STARTUP_FAILURE: FAIL — forced failure reached InitWindow",
                  file=sys.stderr)
            print(output[-3000:], file=sys.stderr)
            return 1
        if "load not committed" not in output:
            print("STARTUP_FAILURE: FAIL — load did not report uncommitted",
                  file=sys.stderr)
            print(output[-3000:], file=sys.stderr)
            return 1
        for guidance in (
                "MAIN: backend init failed (window/OpenGL context unavailable)",
                "check the graphical session and active OpenGL driver",
                "CPU tests: --test-only"):
            if guidance not in output:
                print(f"STARTUP_FAILURE: FAIL — actionable message missing: "
                      f"{guidance}", file=sys.stderr)
                print(output[-3000:], file=sys.stderr)
                return 1
        if before != after:
            print("STARTUP_FAILURE: FAIL — failed boot rewrote settings",
                  file=sys.stderr)
            return 1
        print("STARTUP_FAILURE: PASS — backend failure exits nonzero, "
              "reports actionable context guidance, skips commit/unload "
              "persistence, settings unchanged")
    return 0


if __name__ == "__main__":
    sys.exit(main())
