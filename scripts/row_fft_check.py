#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I122 CPU row-FFT lab gate — the visible analog mode must route, run
#   the CPU luma filter and capture, and the row KAT must pass. The GPU
#   compute path is a separate follow-up gate.

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import audit_common as audit


ROOT = audit.ROOT
BIN = audit.BIN
TIMEOUT = 180


def clean_env(**extra):
    environment = {k: v for k, v in os.environ.items() if not k.startswith("GX_")}
    environment["DISPLAY"] = os.environ.get("DISPLAY", ":1")
    environment["GX_NO_SETTINGS_SAVE"] = "1"
    environment["GX_AUDIT_WINDOW"] = "hidden"
    environment["GX_SKIP_TESTS"] = "1"
    environment["GX_AUDIO_MUTE"] = "1"
    environment["GX_FRAMES"] = "60"
    environment.update(extra)
    return environment


def run(args, env):
    return subprocess.run([str(BIN), *args], cwd=str(ROOT), env=env,
                          capture_output=True, text=True, timeout=TIMEOUT)


def main():
    failures = []
    with tempfile.TemporaryDirectory(
            prefix="row_fft_check_", dir="/tmp/opencode") as temp:
        shots = Path(temp) / "shots"
        shots.mkdir()
        result = run(["--analog", "--analog-mode", "fft",
                      "--screenWidth", "1024", "--screenHeight", "768",
                      "--ai-screenshot-final"],
                     clean_env(GX_FRAMES="60", GX_SHOT_FRAME="50",
                               GX_SCREENSHOT_DIR=str(shots)))
        log = audit.strip_ansi(result.stdout + result.stderr)
        if result.returncode != 0:
            failures.append(f"analog FFT run exited {result.returncode}")
        if "ANALOG: mode set from CLI to Row FFT (CPU baseline)" not in log:
            failures.append("row FFT mode did not route from the CLI")
        if "ANALOG: row FFT luma filter 640x480 (CPU baseline)" not in log:
            failures.append("row FFT filter did not run")
        if re.search(r"ANALOG_ROW_FFT:.*(FAIL|not independent|not attenuated)",
                     log):
            failures.append("row FFT KAT failure in the scene log")
        if not list(shots.glob("*.png")):
            failures.append("row FFT capture produced no screenshot")

        tests = run(["--test-only"], clean_env())
        test_log = audit.strip_ansi(tests.stdout + tests.stderr)
        if tests.returncode != 0:
            failures.append(f"--test-only exited {tests.returncode}")
        if "ANALOG_ROW_FFT tests: all passed" not in test_log:
            failures.append("row FFT CPU KAT did not pass")

    if failures:
        for failure in failures:
            print(f"ROW_FFT_CHECK: FAIL — {failure}")
        return 1
    print("ROW_FFT_CHECK: PASS (CLI mode, CPU luma filter, capture, row KAT)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
