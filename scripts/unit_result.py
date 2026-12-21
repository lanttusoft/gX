#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

# [ai: idea=GX-I270] shared strict unit-suite result validation for native
#   recipes and evidence wrappers; reject the Release test stub and require
#   the real-suite witness instead of trusting a bare zero-error summary.
"""Validate gX --test-only output for a real passing unit suite."""

import argparse
from pathlib import Path
import sys


RELEASE_STUB_MARKER = "TESTS: not built into this release"
TEST_SUITE_MARKER = "PLATFORM PATH tests: all passed"
ZERO_ERRORS_MARKER = "TEST_ONLY: 0 errors"


def validate(returncode, output, require_suite=True, label="unit tests"):
    if returncode != 0:
        return f"{label} failed (exit {returncode})"
    if ZERO_ERRORS_MARKER not in output:
        return f"{label} did not report zero errors"
    if require_suite:
        if RELEASE_STUB_MARKER in output:
            return f"{label} is the Release test stub; unit tests did not run"
        if TEST_SUITE_MARKER not in output:
            return f"{label} did not run the unit suite"
    return None


def validate_test_log(returncode, log, require_suite=True, label="unit tests"):
    return validate(returncode, log, require_suite=require_suite, label=label)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--status", type=int, required=True,
                        help="process exit status from --test-only")
    parser.add_argument("--log", type=Path, required=True,
                        help="captured --test-only output")
    parser.add_argument("--label", default="unit tests",
                        help="label used in failure messages")
    parser.add_argument("--allow-missing-suite", action="store_true",
                        help="only require the zero-error marker (helpers)")
    args = parser.parse_args(argv)
    try:
        output = args.log.read_text(encoding="utf-8", errors="replace")
    except OSError as error:
        print(f"UNIT_RESULT: FAIL — cannot read log: {error}", file=sys.stderr)
        return 2
    error = validate(args.status, output,
                     require_suite=not args.allow_missing_suite,
                     label=args.label)
    if error:
        print(f"UNIT_RESULT: FAIL — {error}", file=sys.stderr)
        return 1
    if args.allow_missing_suite:
        print("UNIT_RESULT: PASS — zero errors (suite marker not required)")
    else:
        print("UNIT_RESULT: PASS — real unit suite marker present")
    return 0


if __name__ == "__main__":
    sys.exit(main())
