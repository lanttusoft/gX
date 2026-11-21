#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I120 quick-report gate — unit controls plus one real engine report,
#   schema/privacy assertions and the local-only output contract.

import json
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "gx_diagnose.py"
TESTS = ROOT / "scripts" / "test_gx_diagnose.py"


def run(args, timeout):
    environment = {key: value for key, value in os.environ.items()
                   if not key.startswith("GX_")}
    environment.setdefault("DISPLAY", os.environ.get("DISPLAY", ":1"))
    return subprocess.run(args, cwd=str(ROOT), env=environment, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          timeout=timeout)


def main():
    try:
        tests = run([sys.executable, "-m", "unittest", "discover",
                     "-s", "scripts", "-p", "test_gx_diagnose.py"], 120)
        if tests.returncode != 0:
            raise RuntimeError(f"unit controls failed\n{tests.stdout[-2000:]}")

        with tempfile.TemporaryDirectory(
                prefix="gx_diagnose_check_", dir="/tmp/opencode") as temp:
            output = Path(temp)
            report = run([sys.executable, str(SCRIPT), "--out", str(output)],
                         300)
            if report.returncode != 0:
                raise RuntimeError(
                    f"report run failed\n{report.stdout[-2000:]}")
            files = sorted(output.glob("gx-report-*.json"))
            markdown = sorted(output.glob("gx-report-*.md"))
            if len(files) != 1 or len(markdown) != 1:
                raise RuntimeError("expected one JSON and one Markdown report")
            text = files[0].read_text(encoding="utf-8")
            document = json.loads(text)
            if document.get("schema") != "gx.diagnostic_report/1":
                raise RuntimeError("wrong schema")
            if document.get("mode") != "quick":
                raise RuntimeError("wrong mode")
            privacy = document.get("privacy", {})
            if privacy.get("mode") != "anonymous":
                raise RuntimeError("default report is not anonymous")
            if privacy.get("include_identifiers") is not False:
                raise RuntimeError("identifiers enabled by default")
            if "hostname" not in privacy.get("omitted", []):
                raise RuntimeError("hostname omission not declared")
            gpu = document.get("gpu", {})
            if gpu.get("status") != "pass":
                raise RuntimeError("hardware report did not produce caps")
            if "renderer" in gpu or "vendor" in gpu:
                raise RuntimeError("raw GPU identifiers leaked")
            if "model" in document.get("machine", {}).get("cpu", {}):
                raise RuntimeError("raw CPU model leaked")
            host = platform.node()
            if host and len(host) > 1 and host in text:
                raise RuntimeError("hostname leaked into the report")
            home = str(Path.home())
            if home and home in text:
                raise RuntimeError("home path leaked into the report")
            runs = document.get("runs", {})
            for name in ("unit_tests", "title_smoke", "hardware_report"):
                if runs.get(name, {}).get("status") != "pass":
                    raise RuntimeError(f"{name} did not pass")
            if "full logs" not in text and "full_logs" not in text:
                raise RuntimeError("report does not declare logs omitted")
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        print(f"GX_DIAGNOSE_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    print("GX_DIAGNOSE_CHECK: PASS (unit controls, real quick report, "
          "anonymous default, passing runs)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
