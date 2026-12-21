#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu
# This file is part of gX. See LICENSE.

#ai: GX-I139 portable Windows beta gate. Builds the MinGW cross target, stages
#   the tracked resources, licenses and SBOM, validates the ZIP manifest and layout,
#   then runs the extracted package's --test-only suite under Wine when
#   available. No release asset is published.

import argparse
import os
import shutil
import subprocess
import sys
import zipfile

import audit_common as audit
import windows_portable


def build_windows():
    result = subprocess.run(["./build-mingw.sh"], cwd=windows_portable.ROOT,
                            check=False)
    if result.returncode != 0:
        raise RuntimeError(f"build-mingw.sh exited {result.returncode}")


def run_package_test(extracted):
    wine = shutil.which("wine")
    if not wine:
        print("WINDOWS_PORTABLE: wine not installed - exe smoke skipped")
        return "skipped"
    prefix = extracted.parent / "wineprefix"
    env = os.environ.copy()
    env["WINEDEBUG"] = "-all"
    env["WINEPREFIX"] = str(prefix)
    env.setdefault("DISPLAY", audit.display())
    result = subprocess.run(
        [wine, str(extracted / "gX_build.exe"), "--test-only"],
        cwd=str(extracted), env=env, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True, timeout=900, check=False)
    log = audit.strip_ansi(result.stdout or "")
    if result.returncode != 0 or "TEST_ONLY: 0 errors" not in log:
        tail = "\n".join(log.splitlines()[-20:])
        raise RuntimeError(
            f"extracted package --test-only failed ({result.returncode})\n{tail}")
    if "TESTS: not built into this release" in log:
        raise RuntimeError(
            "extracted package --test-only used the Release test stub")
    if "PLATFORM PATH tests: all passed" not in log:
        raise RuntimeError(
            "extracted package --test-only did not run the unit suite")
    return "pass"


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check the portable Windows beta package")
    parser.add_argument("--build", action="store_true",
                        help="run ./build-mingw.sh before packaging")
    args = parser.parse_args(argv)
    root = audit.SCRATCH / "windows_portable"
    try:
        if args.build:
            build_windows()
        with audit.scratch_run("windows_portable", root=root) as run:
            result = windows_portable.package(run / "package")
            staged = windows_portable.validate_tree(result["package_dir"])
            with zipfile.ZipFile(result["zip"]) as archive:
                bad = archive.testzip()
                if bad is not None:
                    raise RuntimeError(f"corrupt ZIP member: {bad}")
                archive.extractall(run / "extract")
            extracted = run / "extract" / result["package_name"]
            checked = windows_portable.validate_tree(extracted)
            wine = run_package_test(extracted)
            print(f"WINDOWS_PORTABLE_CHECK: PASS files={staged['files']} "
                  f"resources={staged['resources']} "
                  f"zip={result['size']} sha256={result['sha256']} wine={wine}")
            print("  scratch package extracted and validated; run "
                  "`make windows-portable` for a persistent artifact")
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"WINDOWS_PORTABLE_CHECK: FAIL - {error}", file=sys.stderr)
        print(f"EVIDENCE: {root}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
