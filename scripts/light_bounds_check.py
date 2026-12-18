#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: L02/L03 CPU bounds gate. The tile grid must reject dimensions that
#   exceed its fixed storage, and point-shadow slots >=64 must not be clamped
#   onto the last admitted six-layer range.

import os
import subprocess
import sys

import audit_common as audit


def main():
    if not audit.BIN.is_file():
        print(f"LIGHT_BOUNDS: binary missing: {audit.BIN}", file=sys.stderr)
        return 1
    try:
        environment = audit.scene_env({"GX_NO_SETTINGS_SAVE": "1"}, clean=True)
        with audit.settings_preserved():
            result = subprocess.run(
                [str(audit.BIN), "--test-only"], cwd=str(audit.ROOT),
                env=environment, capture_output=True, text=True, timeout=180)
        log = audit.strip_ansi((result.stdout or "") + (result.stderr or ""))
        if result.returncode != 0:
            print(f"LIGHT_BOUNDS: FAIL: --test-only exited "
                  f"{result.returncode}", file=sys.stderr)
            print(log[-3000:], file=sys.stderr)
            return 1
        if "LIGHT_BOUNDS: PASS" not in log:
            print("LIGHT_BOUNDS: FAIL: native admission cases missing",
                  file=sys.stderr)
            return 1
        if "CAPABILITY_ADMISSION: PASS" not in log:
            print("LIGHT_BOUNDS: FAIL: capability admission profiles missing",
                  file=sys.stderr)
            return 1
        if "LIMITS_FAILURE_SAFETY: PASS" not in log:
            print("LIGHT_BOUNDS: FAIL: failure-safety admission cases "
                  "missing", file=sys.stderr)
            return 1
        if "TEST_ONLY: 0 errors" not in log:
            print("LIGHT_BOUNDS: FAIL: test suite errors", file=sys.stderr)
            return 1
        if "CLUSTERS: grid invalid" not in log:
            print("LIGHT_BOUNDS: note — invalid-grid trace not reached in "
                  "this run")
        print("LIGHT_BOUNDS: PASS — tile 4096/4097/5120, shadow "
              "63/64, capability admission and failure-safety profiles")
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        print(f"LIGHT_BOUNDS: FAIL: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
