#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I184 — controls for the checked CPU test manifest and runner.
#ai: GX-I282 — parallel fast manifest subset and run_one failure/timeout controls.
import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import check_cpu_runner as runner


class CheckCpuRunnerTests(unittest.TestCase):
    def test_manifest_is_valid(self):
        commands = runner.manifest_commands(runner.DEFAULT_MANIFEST)
        runner.validate_commands(commands)
        self.assertGreaterEqual(len(commands), 60)

    def test_duplicate_manifest_entry_is_rejected(self):
        commands = runner.manifest_commands(runner.DEFAULT_MANIFEST)
        with self.assertRaises(RuntimeError):
            runner.validate_commands(commands + [commands[0]])

    def test_fast_manifest_is_valid_checked_subset(self):
        fast = runner.ROOT / "scripts" / "fixtures" / "check_fast_tests.txt"
        commands = runner.manifest_commands(fast)
        runner.validate_commands(commands)
        cpu = set(runner.manifest_commands(runner.DEFAULT_MANIFEST))
        self.assertEqual(len(commands), 70)
        self.assertEqual(len(commands), len(set(commands)))
        self.assertTrue(set(commands) <= cpu)

    def test_validation_rejects_bad_commands_and_missing_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "bad.txt"
            for text in (
                    "",
                    "python3 script.py\n",
                    "python3 -m unittest discover -s scripts "
                    "-p test_missing_runner_fixture.py\n"):
                path.write_text(text, encoding="utf-8")
                with self.subTest(text=text), self.assertRaises(RuntimeError):
                    commands = runner.manifest_commands(path)
                    runner.validate_commands(commands)
            with self.assertRaises(RuntimeError):
                runner.manifest_commands(Path(temporary) / "missing.txt")

    def test_run_one_success_failure_timeout_missing(self):
        ok = runner.run_one(0, "python3 -c \"print('ok')\"", 5.0)
        self.assertEqual(ok["returncode"], 0)
        self.assertIn("ok", ok["output"])
        self.assertGreaterEqual(ok["seconds"], 0.0)
        fail = runner.run_one(
            1, "python3 -c \"import sys; sys.exit(3)\"", 5.0)
        self.assertEqual(fail["returncode"], 3)
        slow = runner.run_one(
            2, "python3 -c \"import time; time.sleep(2)\"", 0.05)
        self.assertEqual(slow["returncode"], 124)
        self.assertIn("TIMEOUT", slow["output"])
        missing = runner.run_one(3, "/nonexistent/check-runner-binary", 1.0)
        self.assertEqual(missing["returncode"], 127)
        self.assertTrue(missing["output"])

    def test_main_runs_manifest_and_reports_failure_without_hiding(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "fast.txt"
            path.write_text(
                "python3 -m unittest discover -s scripts "
                "-p test_check_plan.py\n"
                "python3 -m unittest discover -s scripts "
                "-p test_tool_index.py\n", encoding="utf-8")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = runner.main([
                    "--manifest", str(path), "--jobs", "2",
                    "--timeout", "60"])
            self.assertEqual(code, 0, output.getvalue())
            text = output.getvalue()
            self.assertIn("CHECK_CPU_RUNNER: 2 tests, jobs=2", text)
            self.assertIn("CHECK_CPU_RUNNER: PASS — 2/2", text)
            self.assertLess(text.index("test_check_plan.py"),
                            text.index("test_tool_index.py"))

            def fake_run(index, command, timeout):
                return {
                    "index": index,
                    "command": command,
                    "returncode": 0 if index == 0 else 3,
                    "seconds": 0.01,
                    "output": "" if index == 0 else "injected failure",
                }

            output = io.StringIO()
            error = io.StringIO()
            with mock.patch.object(runner, "run_one", side_effect=fake_run):
                with contextlib.redirect_stdout(output), \
                        contextlib.redirect_stderr(error):
                    code = runner.main([
                        "--manifest", str(path), "--jobs", "2",
                        "--timeout", "60"])
            self.assertEqual(code, 1)
            self.assertIn("FAIL", output.getvalue())
            self.assertIn("injected failure", output.getvalue())
            self.assertIn("CHECK_CPU_RUNNER: FAIL — 1/2 failed",
                          error.getvalue())



if __name__ == "__main__":
    unittest.main()
