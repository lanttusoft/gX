#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I119 Synth Lab gate — both open paths, the LMMS key rows through the
#   routed virtual keyboard, A4 tuning/transpose/octave, note-off edges and
#   the tool's patch capture/save/load path. Audio stays muted; the note
#   traces prove the playable mapping without a device.

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import audit_common as audit


ROOT = audit.ROOT
BIN = audit.BIN
DISPLAY = os.environ.get("DISPLAY", ":1")
TIMEOUT = 180


def clean_env(**extra):
    environment = {k: v for k, v in os.environ.items() if not k.startswith("GX_")}
    environment["DISPLAY"] = DISPLAY
    environment["GX_NO_SETTINGS_SAVE"] = "1"
    environment["GX_AUDIT_WINDOW"] = "hidden"
    environment["GX_SKIP_TESTS"] = "1"
    environment["GX_SYNTH_MUTE"] = "1"
    environment["GX_FRAMES"] = "90"
    environment.update(extra)
    return environment


def run(args, env):
    return subprocess.run([str(BIN), *args], cwd=str(ROOT), env=env,
                          capture_output=True, text=True, timeout=TIMEOUT)


def main():
    failures = []
    with tempfile.TemporaryDirectory(prefix="synth_lab_", dir="/tmp/opencode") as temp:
        patch = Path(temp) / "synth_lab_patch.json"

        result = run(["--synth-lab", "--screenWidth", "1024",
                      "--screenHeight", "768"],
                     clean_env(GX_SYNTH_LAB_PATCH=str(patch)))
        log = audit.strip_ansi(result.stdout + result.stderr)
        if result.returncode != 0:
            failures.append(f"--synth-lab exited {result.returncode}")
        if "Tools: synth lab opened at runtime" not in log:
            failures.append("--synth-lab did not open the tool")
        if "SYNTH_LAB: ready" not in log:
            failures.append("--synth-lab did not reach the ready state")

        result = run(["--screenWidth", "1024", "--screenHeight", "768"],
                     clean_env(GX_TOOLS_OPEN="synth",
                               GX_SYNTH_LAB_PATCH=str(patch)))
        log = audit.strip_ansi(result.stdout + result.stderr)
        if result.returncode != 0:
            failures.append(f"GX_TOOLS_OPEN=synth exited {result.returncode}")
        if "Tools: synth lab opened at runtime" not in log:
            failures.append("GX_TOOLS_OPEN=synth did not open the tool")

        result = run([], clean_env(GX_TOOLS_OPEN="synth_typo"))
        log = audit.strip_ansi(result.stdout + result.stderr)
        if "|sky|synth — got" not in log:
            failures.append("unknown GX_TOOLS_OPEN value missing the synth hint")

        result = run(["--synth-lab", "--screenWidth", "1024",
                      "--screenHeight", "768"],
                     clean_env(
                         GX_SYNTH_LAB_PATCH=str(patch),
                         GX_SYNTH_LAB_TRACE="1",
                         GX_SYNTH_LAB_A4="432",
                         GX_SYNTH_LAB_TRANSPOSE="2",
                         GX_SYNTH_LAB_OCTAVE="1",
                         GX_FIXED_DT="0.0166666667",
                         GX_FRAMES="180",
                         GX_AI_INPUT="1.0 click 200 200;1.6 key 90;2.0 key 81"))
        log = audit.strip_ansi(result.stdout + result.stderr)
        lower = re.search(
            r"SYNTH_LAB_NOTE: on source=key semitone=0 note=D5 midi=74 "
            r"hz=([0-9.]+)", log)
        upper = re.search(
            r"SYNTH_LAB_NOTE: on source=key semitone=12 note=D6 midi=86 "
            r"hz=([0-9.]+)", log)
        if result.returncode != 0 or not lower or not upper:
            failures.append("LMMS key-row notes did not reach the synth")
        else:
            if abs(float(lower.group(1)) - 576.651) > 0.05:
                failures.append(
                    f"lower-row tuning wrong: {lower.group(1)} Hz")
            if abs(float(upper.group(1)) - 1153.302) > 0.05:
                failures.append(
                    f"upper-row tuning wrong: {upper.group(1)} Hz")
        if "SYNTH_LAB_NOTE: off source=key semitone=0" not in log:
            failures.append("lower-row key did not release")
        if "SYNTH_LAB_NOTE: off source=key semitone=12" not in log:
            failures.append("upper-row key did not release")

        result = run(["--synth-lab"],
                     clean_env(GX_SYNTH_LAB_PATCH=str(patch),
                               GX_SYNTH_LAB_SELFTEST="1",
                               GX_FRAMES="30"))
        log = audit.strip_ansi(result.stdout + result.stderr)
        if result.returncode != 0 or "SYNTH_LAB: selftest ok" not in log:
            failures.append("patch capture/save/load self-test failed")
        if not patch.is_file():
            failures.append("patch self-test wrote no file")

    if failures:
        for failure in failures:
            print(f"SYNTH_LAB_CHECK: FAIL — {failure}")
        return 1
    print("SYNTH_LAB_CHECK: PASS (CLI/env open, LMMS rows, A4/transpose/octave, "
          "note-off, patch round trip)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
