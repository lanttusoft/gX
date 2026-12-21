#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

# [ai: idea=GX-I267] display-free controls for compiler/gate integrity P0
# fixes: hardening real-test evidence, MinGW status propagation and
# reproducibility archive/work-directory/artifact contracts.

from contextlib import redirect_stderr, redirect_stdout
import io
from pathlib import Path
import re
import tempfile
import unittest
from unittest import mock

import hardening_check
import mingw_runtime_check
import reproducible_build_check


ROOT = Path(__file__).resolve().parents[1]


class CompilerGateIntegrityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.makefile = (ROOT / "Makefile").read_text()
        cls.hardening = (ROOT / "scripts/hardening_check.py").read_text()
        cls.mingw = (ROOT / "scripts/mingw_runtime_check.py").read_text()
        cls.repro = (ROOT / "scripts/reproducible_build_check.py").read_text()
        cls.portable = (ROOT / "scripts/windows_portable_check.py").read_text()
        cls.manifest = (ROOT / "scripts/fixtures/check_cpu_tests.txt").read_text()

    def test_hardening_rejects_release_stub_and_requires_suite_marker(self):
        stub = "TESTS: not built into this release (use a Debug build)\nTEST_ONLY: 0 errors"
        self.assertIn("Release test stub",
                      hardening_check.test_output_error(0, stub))
        self.assertIn("did not run the unit suite",
                      hardening_check.test_output_error(
                          0, "TEST_ONLY: 0 errors"))
        self.assertIsNotNone(
            hardening_check.test_output_error(1, "TEST_ONLY: 0 errors"))
        valid = ("PLATFORM PATH tests: all passed\nTEST_ONLY: 0 errors")
        self.assertIsNone(hardening_check.test_output_error(0, valid))

    def test_hardening_target_is_optimized_but_test_enabled(self):
        match = re.search(r"^hardening-check:\n((?:\t.*\n)+)",
                          self.makefile, re.MULTILINE)
        self.assertIsNotNone(match)
        recipe = match.group(1)
        self.assertIn("CMAKE_BUILD_TYPE=RelWithDebInfo", recipe)
        self.assertIn("GX_HARDEN=ON", recipe)
        self.assertNotIn("CMAKE_BUILD_TYPE=Release", recipe)
        self.assertIn("--test", recipe)
        self.assertIn("test_output_error", self.hardening)

    def test_mingw_runtime_propagates_wine_failure(self):
        self.assertIn('validate_test_log', self.mingw)
        failure = mingw_runtime_check.validate_test_log(
            1, "TEST_ONLY: 0 errors")
        self.assertIsNotNone(failure)
        stub = ("TESTS: not built into this release\n"
                "PLATFORM PATH tests: all passed\nTEST_ONLY: 0 errors")
        self.assertIn("Release test stub",
                      mingw_runtime_check.validate_test_log(0, stub))
        valid = ("PLATFORM PATH tests: all passed\nTEST_ONLY: 0 errors")
        self.assertIsNone(mingw_runtime_check.validate_test_log(0, valid))
        with tempfile.TemporaryDirectory(dir="/tmp/opencode") as directory:
            fake = Path(directory) / "gX_build.exe"
            fake.write_text("stub", encoding="utf-8")
            with mock.patch.object(mingw_runtime_check, "BIN", fake), \
                    mock.patch.object(mingw_runtime_check.shutil, "which",
                                      return_value="/usr/bin/wine"), \
                    mock.patch.object(
                        mingw_runtime_check, "run_unit_tests",
                        return_value=(1, valid)), \
                    mock.patch.object(mingw_runtime_check.subprocess,
                                      "run") as runner, \
                    redirect_stdout(io.StringIO()), \
                    redirect_stderr(io.StringIO()):
                self.assertEqual(mingw_runtime_check.main(), 1)
                runner.assert_not_called()
            with mock.patch.object(mingw_runtime_check, "BIN", fake), \
                    mock.patch.object(mingw_runtime_check.shutil, "which",
                                      return_value="/usr/bin/wine"), \
                    mock.patch.object(
                        mingw_runtime_check, "run_unit_tests",
                        return_value=(0, valid)), \
                    mock.patch.object(
                        mingw_runtime_check.subprocess, "run",
                        return_value=mock.Mock(returncode=3)) as runner, \
                    redirect_stdout(io.StringIO()), \
                    redirect_stderr(io.StringIO()):
                self.assertEqual(mingw_runtime_check.main(), 3)
                runner.assert_called_once()

    def test_mingw_target_uses_strict_runtime_check(self):
        match = re.search(r"^mingw-check:\n((?:\t.*\n)+)",
                          self.makefile, re.MULTILINE)
        self.assertIsNotNone(match)
        recipe = match.group(1)
        self.assertIn("./build-mingw.sh", recipe)
        self.assertIn("scripts/mingw_runtime_check.py", recipe)
        self.assertNotIn("wine build/mingw", recipe)
        self.assertIn("TESTS: not built into this release", self.portable)
        self.assertIn("PLATFORM PATH tests: all passed", self.portable)

    def test_reproducible_archive_mismatch_fails(self):
        same = [{"build/gX_build": "a"}, {"build/gX_build": "a"}]
        self.assertEqual(
            reproducible_build_check.compare_runs([b"x", b"x"], same), [])
        failures = reproducible_build_check.compare_runs(
            [b"x", b"y"], same)
        self.assertTrue(any("archive" in item for item in failures))
        failures = reproducible_build_check.compare_runs(
            [b"x", b"x"],
            [{"build/gX_build": "a"}, {"build/gX_build": "b"}])
        self.assertTrue(any("build/gX_build" in item for item in failures))

    def test_reproducible_artifacts_and_work_ownership(self):
        self.assertIn("build/libgx_engine_core.a",
                      reproducible_build_check.ARTIFACTS)
        self.assertNotIn("build/libgx_engine_core.so",
                         reproducible_build_check.ARTIFACTS)
        with tempfile.TemporaryDirectory(dir="/tmp/opencode") as directory:
            work = Path(directory) / "work"
            work.mkdir()
            sentinel = work / "user-data"
            sentinel.write_text("keep", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "ownership marker"):
                reproducible_build_check.prepare_work(work)
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep")
            (work / reproducible_build_check.WORK_MARKER).write_text(
                "owned\n", encoding="utf-8")
            reproducible_build_check.prepare_work(work)
            self.assertTrue(
                (work / reproducible_build_check.WORK_MARKER).is_file())
            self.assertFalse(sentinel.exists())
            tree = Path(directory) / "tree"
            tree.mkdir()
            with mock.patch.object(reproducible_build_check, "run",
                                   return_value=None):
                with self.assertRaisesRegex(RuntimeError,
                                            "missing required artifact"):
                    reproducible_build_check.build_tree(tree, {}, [])

    def test_manifest_wires_contract(self):
        self.assertIn("test_compiler_gate_integrity.py", self.manifest)


if __name__ == "__main__":
    unittest.main()
