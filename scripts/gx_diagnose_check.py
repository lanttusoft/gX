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
            if not isinstance(document.get("hypotheses"), list):
                raise RuntimeError("quick report has no hypotheses list")

            same = run([sys.executable, str(SCRIPT), "compare",
                        str(files[0]), str(files[0]),
                        "--json", str(output / "compare-same.json")], 120)
            if same.returncode != 0:
                raise RuntimeError(f"same-report compare failed\n{same.stdout}")
            same_doc = json.loads(
                (output / "compare-same.json").read_text(encoding="utf-8"))
            if same_doc.get("schema") != "gx.diagnostic_compare/1":
                raise RuntimeError("wrong compare schema")
            if same_doc["comparability"]["status"] not in (
                    "comparable", "comparable_with_caveat"):
                raise RuntimeError("same report was not comparable")
            if same_doc["differences"]:
                raise RuntimeError("same report produced differences")

            suspect = json.loads(text)
            suspect["report_id"] = "suspect"
            suspect["runs"]["unit_tests"]["status"] = "fail"
            suspect_path = output / "suspect.json"
            suspect_path.write_text(json.dumps(suspect), encoding="utf-8")
            changed = run([sys.executable, str(SCRIPT), "compare",
                           str(files[0]), str(suspect_path),
                           "--json", str(output / "compare-regression.json")],
                          120)
            if changed.returncode != 0:
                raise RuntimeError(f"regression compare failed\n{changed.stdout}")
            changed_doc = json.loads(
                (output / "compare-regression.json").read_text(
                    encoding="utf-8"))
            if changed_doc["comparability"]["regressions"] < 1:
                raise RuntimeError("regression was not classified")
            if "run_regression" not in {
                    item["kind"] for item in changed_doc["findings"]}:
                raise RuntimeError("regression finding missing")
            if "H_UNEXPLAINED_REGRESSION" not in {
                    item["rule"] for item in changed_doc["hypotheses"]}:
                raise RuntimeError("regression hypothesis missing")

            notes_path = output / "PR_NOTES.md"
            notes = run([sys.executable, str(SCRIPT), "pr-notes",
                         str(files[0]), str(suspect_path),
                         "--out", str(notes_path)], 120)
            if notes.returncode != 0:
                raise RuntimeError(f"PR notes failed\n{notes.stdout[-2000:]}")
            notes_text = notes_path.read_text(encoding="utf-8")
            for heading in ("## Diagnostic comparison", "## Hypotheses",
                            "## Reproduction", "## Verification"):
                if heading not in notes_text:
                    raise RuntimeError(f"PR notes missing {heading}")
            if "H_UNEXPLAINED_REGRESSION" not in notes_text:
                raise RuntimeError("PR notes missing the regression hypothesis")

            not_comparable = json.loads(text)
            not_comparable["report_id"] = "other"
            not_comparable["engine"]["revision"] = "different"
            other_path = output / "other.json"
            other_path.write_text(json.dumps(not_comparable),
                                  encoding="utf-8")
            other = run([sys.executable, str(SCRIPT), "compare",
                         str(files[0]), str(other_path),
                         "--json", str(output / "compare-other.json")], 120)
            if other.returncode != 0:
                raise RuntimeError(f"not-comparable compare failed\n{other.stdout}")
            other_doc = json.loads(
                (output / "compare-other.json").read_text(encoding="utf-8"))
            if other_doc["comparability"]["status"] != "not_comparable":
                raise RuntimeError("revision mismatch was not rejected")

            render = run([sys.executable, str(SCRIPT), "render",
                          "--out", str(output / "render"),
                          "--frames", "40", "--repeats", "1",
                          "--features", "ssao,bloom"], 300)
            if render.returncode != 0:
                raise RuntimeError(f"render report failed\n{render.stdout[-2000:]}")
            render_files = sorted((output / "render").glob("gx-report-*.json"))
            if len(render_files) != 1:
                raise RuntimeError("render report JSON missing")
            render_doc = json.loads(
                render_files[0].read_text(encoding="utf-8"))
            if render_doc.get("mode") != "render":
                raise RuntimeError("render report has wrong mode")
            if render_doc.get("privacy", {}).get("mode") != "anonymous":
                raise RuntimeError("render report is not anonymous")
            matrix = render_doc.get("feature_matrix", {})
            if matrix.get("status") != "pass":
                raise RuntimeError("feature matrix unavailable")
            names = {item.get("name") for item in matrix.get("features", [])}
            if names != {"ssao", "bloom"}:
                raise RuntimeError("render matrix feature set wrong")
            if "renderer" in render_doc.get("gpu", {}):
                raise RuntimeError("render report leaked raw GPU identifiers")
            if not isinstance(render_doc.get("hypotheses"), list):
                raise RuntimeError("render report has no hypotheses list")
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        print(f"GX_DIAGNOSE_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    print("GX_DIAGNOSE_CHECK: PASS (unit controls, real quick/render reports, "
          "anonymous default, compare same/regression/not-comparable, "
          "feature matrix, deterministic hypotheses, PR-note draft)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
