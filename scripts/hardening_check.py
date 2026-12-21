#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: hardening-check — inspect a Linux ELF built with GX_HARDEN=ON and prove
#   the expected mitigation surface is present. This is an engineering check,
#   not a security certification.
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RELEASE_STUB_MARKER = "TESTS: not built into this release"
TEST_SUITE_MARKER = "PLATFORM PATH tests: all passed"


def run(command):
    environment = dict(os.environ)
    environment["LC_ALL"] = "C"
    environment["LANG"] = "C"
    return subprocess.run(command, cwd=ROOT, capture_output=True, text=True,
                          check=False, env=environment)


def fail(message, failures):
    failures.append(message)


def test_output_error(returncode, output):
    if returncode != 0:
        return f"hardening binary --test-only failed (exit {returncode})"
    if "TEST_ONLY: 0 errors" not in output:
        return "hardening binary --test-only did not report zero errors"
    if RELEASE_STUB_MARKER in output:
        return "hardening binary is the Release test stub; unit tests did not run"
    if TEST_SUITE_MARKER not in output:
        return "hardening binary --test-only did not run the unit suite"
    return None


def read_flags(command, failures):
    result = run(command)
    if result.returncode != 0:
        fail(f"command failed: {' '.join(command)}", failures)
        return ""
    return result.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", default="build/harden/gX_build")
    parser.add_argument("--compile-db",
                        default="build/harden/compile_commands.json")
    parser.add_argument("--cache", default="build/harden/CMakeCache.txt")
    parser.add_argument("--test", action="store_true",
                        help="also run the hardening binary with --test-only")
    args = parser.parse_args()
    binary = ROOT / args.binary
    if not binary.is_file():
        print(f"HARDENING_CHECK: FAIL — missing binary: {binary}",
              file=sys.stderr)
        return 2
    if sys.platform != "linux":
        print("HARDENING_CHECK: SKIP — ELF checks are Linux-only")
        return 0
    failures = []
    header = read_flags(["readelf", "-hW", str(binary)], failures)
    if not re.search(r"Type:\s+DYN", header):
        fail("binary is not PIE (ELF type is not DYN)", failures)
    program = read_flags(["readelf", "-lW", str(binary)], failures)
    if "GNU_RELRO" not in program:
        fail("GNU_RELRO segment is missing", failures)
    stack = re.search(r"GNU_STACK\s+.*?\s(RW|RWE)\s", program)
    if not stack:
        fail("GNU_STACK segment is missing", failures)
    elif stack.group(1) == "RWE":
        fail("GNU_STACK is executable (RWE)", failures)
    dynamic = read_flags(["readelf", "-dW", str(binary)], failures)
    if "BIND_NOW" not in dynamic and not re.search(
            r"FLAGS_1.*\bNOW\b", dynamic):
        fail("full RELRO/BIND_NOW is missing", failures)
    symbols = read_flags(["readelf", "-sW", str(binary)], failures)
    if "__stack_chk_fail" not in symbols:
        fail("stack-protector canary symbol is missing", failures)
    fortified = ("__memcpy_chk" in symbols or "__snprintf_chk" in symbols
                 or "__sprintf_chk" in symbols or "__strcpy_chk" in symbols
                 or "__memset_chk" in symbols)
    if not fortified:
        fail("no FORTIFY_SOURCE checked-libc symbols were found", failures)
    compile_db = ROOT / args.compile_db
    if not compile_db.is_file():
        fail(f"compile database is missing: {compile_db}", failures)
    else:
        entries = json.loads(compile_db.read_text(encoding="utf-8"))
        commands = "\n".join(entry.get("command", "") for entry in entries
                             if "/src/" in entry.get("file", ""))
        if "_FORTIFY_SOURCE=2" not in commands:
            fail("compile database does not define _FORTIFY_SOURCE=2", failures)
        if "-fstack-protector-strong" not in commands:
            fail("compile database does not use -fstack-protector-strong",
                 failures)
        if "-fPIE" not in commands:
            fail("compile database does not use -fPIE", failures)
    cache = ROOT / args.cache
    if not cache.is_file() or "GX_HARDEN:BOOL=ON" not in cache.read_text(
            encoding="utf-8", errors="ignore"):
        fail("CMake cache does not record GX_HARDEN=ON", failures)
    if args.test:
        result = run([str(binary), "--test-only"])
        output = (result.stdout or "") + (result.stderr or "")
        error = test_output_error(result.returncode, output)
        if error:
            fail(error, failures)
    if failures:
        for failure in failures:
            print(f"HARDENING_CHECK: FAIL — {failure}", file=sys.stderr)
        return 1
    print("HARDENING_CHECK: PASS — PIE, RELRO/NOW, NX stack, stack canary, "
          "FORTIFY, GX_HARDEN flags and --test-only (real unit suite)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
