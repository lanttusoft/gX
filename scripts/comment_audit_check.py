#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I121 comment-audit gate — unit controls plus a full tracked-file
#   report. Missing tags and body comments stay report-only; private material
#   is the gate failure.

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "comment_audit.py"


def run(args, timeout=180):
    return subprocess.run(args, cwd=str(ROOT), text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          timeout=timeout, env=os.environ.copy())


def main():
    try:
        tests = run([sys.executable, "-m", "unittest", "discover",
                     "-s", "scripts", "-p", "test_comment_audit.py"], 120)
        if tests.returncode != 0:
            raise RuntimeError(f"unit controls failed\n{tests.stdout[-2000:]}")
        with tempfile.TemporaryDirectory(
                prefix="comment_audit_check_", dir="/tmp/opencode") as temp:
            report_path = Path(temp) / "comments.json"
            audit = run([sys.executable, str(SCRIPT), "--all", "--strict",
                         "--json", str(report_path)], 180)
            if audit.returncode != 0:
                raise RuntimeError(
                    f"private-material gate failed\n{audit.stdout[-2000:]}")
            if not report_path.is_file():
                raise RuntimeError("comment audit wrote no JSON report")
            report = json.loads(report_path.read_text(encoding="utf-8"))
            if report.get("schema") != "gx.comment_audit/1":
                raise RuntimeError("wrong comment-audit schema")
            if report.get("files", 0) < 100:
                raise RuntimeError("too few scanned files")
            if report.get("comments", 0) < 100:
                raise RuntimeError("too few parsed comments")
            if report.get("tagged", 0) < 1:
                raise RuntimeError("no attribution tags parsed")
            if report.get("nested_unmarked", 0) < 1:
                raise RuntimeError("nested comment scope not exercised")
            if report.get("private"):
                raise RuntimeError("private material in comments")
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        print(f"COMMENT_AUDIT_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    print("COMMENT_AUDIT_CHECK: PASS (unit controls, tracked-file parse, "
          "legacy/new tags, nested scope, private material clean)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
