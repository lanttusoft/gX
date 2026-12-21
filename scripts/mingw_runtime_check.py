#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

# [ai: idea=GX-I267] strict MinGW runtime smoke: Wine unit tests and module
# smoke both propagate failure statuses and reject the Release test stub.

import os
from pathlib import Path
import shutil
import subprocess
import sys

import audit_common as audit


ROOT = audit.ROOT
BIN = ROOT / "build" / "mingw" / "gX_build.exe"
MODULE_CHECK = ROOT / "scripts" / "mingw_module_check.py"
RELEASE_STUB_MARKER = "TESTS: not built into this release"
TEST_SUITE_MARKER = "PLATFORM PATH tests: all passed"


def validate_test_log(returncode, log):
    if returncode != 0:
        return f"wine --test-only failed (exit {returncode})"
    if "TEST_ONLY: 0 errors" not in log:
        return "wine --test-only did not report zero errors"
    if RELEASE_STUB_MARKER in log:
        return "wine --test-only used the Release test stub; unit tests did not run"
    if TEST_SUITE_MARKER not in log:
        return "wine --test-only did not run the unit suite"
    return None


def run_unit_tests(prefix):
    environment = os.environ.copy()
    environment["WINEDEBUG"] = "-all"
    environment["WINEPREFIX"] = str(prefix)
    environment["DISPLAY"] = environment.get("DISPLAY") or audit.display()
    try:
        result = subprocess.run(
            ["wine", str(BIN), "--test-only"], cwd=ROOT, env=environment,
            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=900, check=False)
    except subprocess.TimeoutExpired:
        return 124, "wine --test-only timed out"
    return result.returncode, audit.strip_ansi(result.stdout or "")


def main():
    if not BIN.is_file():
        print("MINGW_RUNTIME_CHECK: FAIL — build/mingw/gX_build.exe missing "
              "(run ./build-mingw.sh)", file=sys.stderr)
        return 1
    if not shutil.which("wine"):
        print("mingw-check: wine not found — cross-build only")
        return 0
    default_prefix = ROOT / "build" / "mingw" / "wineprefix"
    prefix = Path(os.environ.get("WINEPREFIX") or str(default_prefix))
    returncode, log = run_unit_tests(prefix)
    error = validate_test_log(returncode, log)
    if error:
        print(f"MINGW_RUNTIME_CHECK: FAIL — {error}", file=sys.stderr)
        tail = "\n".join(log.splitlines()[-30:])
        if tail:
            print(tail, file=sys.stderr)
        return 1
    print("MINGW_RUNTIME_CHECK: PASS — Wine --test-only")
    module_environment = os.environ.copy()
    module_environment["DISPLAY"] = (
        module_environment.get("DISPLAY") or audit.display())
    result = subprocess.run([sys.executable, str(MODULE_CHECK)], cwd=ROOT,
                            env=module_environment, check=False)
    if result.returncode != 0:
        print(f"MINGW_RUNTIME_CHECK: FAIL — module smoke exited "
              f"{result.returncode}", file=sys.stderr)
        return result.returncode or 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
