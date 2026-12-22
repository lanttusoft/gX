#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

# [ai: idea=GX-I270] display-free controls for verification-result integrity:
#   real-suite markers, retained smoke logs, no-op/skip states and disposable
#   Git fixture signing isolation.
from contextlib import redirect_stderr, redirect_stdout
import io
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import gates
import gx_diagnose
import smoke_run
import unit_result


ROOT = Path(__file__).resolve().parents[1]
VALID_SUITE = ("PLATFORM PATH tests: all passed\nTEST_ONLY: 0 errors — exiting\n")
STUB_OUTPUT = ("TESTS: not built into this release (use a Debug build)\n"
               "TEST_ONLY: 0 errors — exiting\n")


class VerificationIntegrityTests(unittest.TestCase):
    def test_unit_result_validates_real_suite_and_rejects_stub(self):
        self.assertIsNone(unit_result.validate(0, VALID_SUITE))
        self.assertIn("Release test stub",
                      unit_result.validate(0, STUB_OUTPUT))
        self.assertIn("did not run the unit suite",
                      unit_result.validate(0, "TEST_ONLY: 0 errors\n"))
        self.assertIn("did not report zero errors",
                      unit_result.validate(0, "done\n"))
        self.assertIn("failed (exit 3)",
                      unit_result.validate(3, VALID_SUITE))
        self.assertIsNone(unit_result.validate(
            0, "TEST_ONLY: 0 errors\n", require_suite=False))
        with tempfile.TemporaryDirectory(dir="/tmp/opencode") as directory:
            log = Path(directory) / "valid.log"
            log.write_text(VALID_SUITE, encoding="utf-8")
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(unit_result.main(
                    ["--status", "0", "--log", str(log)]), 0)
            self.assertIn("UNIT_RESULT: PASS", output.getvalue())
            log.write_text(STUB_OUTPUT, encoding="utf-8")
            error = io.StringIO()
            with redirect_stderr(error):
                self.assertEqual(unit_result.main(
                    ["--status", "0", "--log", str(log)]), 1)
            self.assertIn("Release test stub", error.getvalue())
            error = io.StringIO()
            with redirect_stderr(error):
                self.assertEqual(unit_result.main(
                    ["--status", "0", "--log",
                     str(Path(directory) / "missing.log")]), 2)
            self.assertIn("cannot read log", error.getvalue())

    def test_diagnostic_wrapper_reuses_unit_result_suite_witness(self):
        diagnose = (ROOT / "scripts/gx_diagnose.py").read_text(
            encoding="utf-8")
        for token in ("import unit_result", "unit_result.validate(",
                      "require_suite=True", "complete_log",
                      "MAX_LOG_BYTES"):
            self.assertIn(token, diagnose)
        valid = VALID_SUITE
        complete = valid + "tail\n"
        with mock.patch.object(unit_result, "validate",
                               return_value=None) as validate:
            result = gx_diagnose.test_result({
                "exit_code": 0,
                "log": valid[:8],
                "complete_log": complete,
                "duration_ms": 1})
        validate.assert_called_once_with(
            0, complete, require_suite=True,
            label="diagnostic unit tests")
        self.assertEqual(result["status"], "pass")
        self.assertEqual(
            "release_stub",
            gx_diagnose.test_result({
                "exit_code": 0, "log": STUB_OUTPUT,
                "duration_ms": 1})["reason"])
        docs = (ROOT / "docs/diagnostics.md").read_text(encoding="utf-8")
        for token in ("scripts/unit_result.py", "require_suite=True",
                      "real-suite witness", "MAX_LOG_BYTES",
                      "sanitized failure reason"):
            self.assertIn(token, docs)

    def test_makefile_native_recipes_and_smokes_use_strict_helpers(self):
        makefile = (ROOT / "Makefile").read_text()
        self.assertIn('scripts/unit_result.py --status "$$status"',
                      makefile)
        self.assertIn('--label "native unit tests"', makefile)
        self.assertIn('--label "native unit tests (fast)"', makefile)
        self.assertIn('--label "texture-registry unit tests"', makefile)
        self.assertNotIn('grep -q "TEST_ONLY: 0 errors"', makefile)
        for name in ("scene_title_ci", "scene_gfx_ci",
                     "scene_showcase_y2k_ci", "scene_title_fast",
                     "scene_gfx_fast", "scene_showcase_y2k_fast"):
            self.assertIn("scripts/smoke_run.py --name " + name, makefile)
        for line in makefile.splitlines():
            if "scripts/smoke_run.py" in line:
                self.assertNotIn(">/dev/null", line)
        self.assertNotIn("timeout 60 ./build/gX_build --screenWidth", makefile)
        self.assertNotIn("timeout 45 ./build/gX_build --screenWidth", makefile)

    def test_smoke_run_retains_failure_evidence_and_cleans_success(self):
        with tempfile.TemporaryDirectory(dir="/tmp/opencode") as directory:
            scratch = Path(directory)
            fail = ["--name", "demo_fail", "--timeout", "10",
                    "--scratch", str(scratch), "--", sys.executable, "-c",
                    "import sys; print('smoke failure line'); sys.exit(3)"]
            output = io.StringIO()
            with redirect_stdout(output):
                code = smoke_run.main(fail)
            self.assertEqual(code, 3)
            text = output.getvalue()
            self.assertIn("SMOKE_RUN: FAIL", text)
            self.assertIn("exit=3", text)
            self.assertIn("SMOKE_RUN: replay:", text)
            self.assertIn("smoke failure line", text)
            logs = sorted(scratch.glob("gx_smoke_*.log"))
            self.assertEqual(len(logs), 1)
            self.assertIn("smoke failure line",
                          logs[0].read_text(encoding="utf-8"))
            ok = ["--name", "demo_ok", "--timeout", "10",
                  "--scratch", str(scratch), "--", sys.executable, "-c",
                  "print('ok')"]
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(smoke_run.main(ok), 0)
            self.assertEqual(output.getvalue(), "")
            self.assertEqual(sorted(scratch.glob("gx_smoke_*.log")), logs)
            slow = ["--name", "demo_timeout", "--timeout", "0.15",
                    "--scratch", str(scratch), "--", sys.executable, "-c",
                    "import time; time.sleep(5)"]
            output = io.StringIO()
            with redirect_stdout(output):
                code = smoke_run.main(slow)
            self.assertEqual(code, 124)
            self.assertIn("timed out after 0.15s", output.getvalue())
            self.assertEqual(len(list(scratch.glob("gx_smoke_*.log"))), 2)

    def test_temp_git_fixtures_disable_signing(self):
        for name in ("test_certify.py", "test_evidence_capture.py",
                     "test_gate_manifest.py"):
            text = (ROOT / "scripts" / name).read_text()
            self.assertIn('"commit.gpgsign", "false"', text, name)
            self.assertIn('"tag.gpgsign", "false"', text, name)

    def test_noop_and_skip_states_are_explicit(self):
        manifest = {"path": Path("gates.toml"), "gates": [],
                    "groups": {}, "shared": [], "defaults": {}}
        args = SimpleNamespace(tier="quick", json=False,
                               files="docs/README.md", changed=None,
                               no_untracked=False)
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(gates.command_plan(manifest, args), 0)
        self.assertIn("GATES: no affected gates", output.getvalue())
        self.assertIn("no-op only", output.getvalue())
        self.assertIn("not verification evidence", output.getvalue())
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(gates.command_run(manifest, args), 0)
        self.assertIn("not verification evidence", output.getvalue())
        self.assertIn("skipped, not PASS",
                      (ROOT / "scripts/cppcheck_check.py").read_text())
        self.assertIn("skipped, not PASS",
                      (ROOT / "scripts/lint_check.py").read_text())

    def test_shared_validator_wiring_and_docs(self):
        for name in ("hardening_check.py", "mingw_runtime_check.py",
                     "kernel_cpu_check.py", "light_bounds_check.py"):
            text = (ROOT / "scripts" / name).read_text()
            self.assertIn("import unit_result", text, name)
            self.assertIn("unit_result.validate", text, name)
        makefile = (ROOT / "Makefile").read_text()
        self.assertGreaterEqual(makefile.count("mktemp"), 3)
        self.assertIn("gx_test_only_XXXXXX.log", makefile)
        self.assertIn("gx_test_only_fast_XXXXXX.log", makefile)
        self.assertIn("gx_test_only_texture_XXXXXX.log", makefile)
        self.assertIn("UNIT_RESULT: log retained at $$log", makefile)
        pipeline = (ROOT / "docs/check_pipeline.md").read_text()
        for token in ("Result states", "SKIP", "no-op", "unit_result.py",
                      "smoke_run.py"):
            self.assertIn(token, pipeline)
        self.assertIn("test_verification_integrity.py",
                      (ROOT / "scripts/fixtures/check_cpu_tests.txt").read_text())


if __name__ == "__main__":
    unittest.main()
