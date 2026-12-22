#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

# [ai: idea=GX-I274] display-free controls for transactional persistence:
#   native failure-injection harness, debug-only hook placement, atomic helper
#   consumers, Make target, docs and registry wiring.
from contextlib import redirect_stderr, redirect_stdout
import io
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock

import persistence_failure_check as check


ROOT = Path(__file__).resolve().parents[1]


class PersistenceFailureTests(unittest.TestCase):
    def test_native_failure_harness_passes(self):
        code, output = check.run_check()
        self.assertEqual(code, 0, output)
        self.assertIn("PERSISTENCE_FAILURE_CHECK: PASS", output)
        self.assertIn("errors=0", output)

    def test_missing_compiler_reports_clear_failure(self):
        output = io.StringIO()
        with mock.patch.object(check, "find_compiler", return_value=""):
            with redirect_stderr(output):
                code = check.main([])
        self.assertEqual(code, 1)
        self.assertIn("C compiler (cc/gcc) not found", output.getvalue())

    def test_compile_failure_is_distinct_from_pass(self):
        code, output = check.run_check("/bin/false")
        self.assertNotEqual(code, 0)
        self.assertIn("harness compile failed", output)

    def test_platform_atomic_helper_and_debug_hook(self):
        source = (ROOT / "src/common/platform.c").read_text(encoding="utf-8")
        header = (ROOT / "src/common/platform.h").read_text(encoding="utf-8")
        for token in ("gX_Platform_WriteFileAtomic",
                      "gX_Platform_ReplaceFile",
                      "GX_T_PERSIST_FAIL", "GX_LEAN_RELEASE",
                      "GX_TEMP_OPEN_FLAGS",
                      "O_WRONLY | O_CREAT | O_EXCL",
                      "MOVEFILE_REPLACE_EXISTING",
                      "gX_Platform_Sync", "remove((const char *)temp)"):
            self.assertIn(token, source, token)
        self.assertIn("gX_Platform_WriteFileAtomic", header)
        self.assertIn("gX_Platform_ReplaceFile", header)
        self.assertLess(
            source.index("#if defined(GX_LEAN_RELEASE)"),
            source.index('getenv("GX_T_PERSIST_FAIL")'))

    def test_json_and_persistence_consumers_use_helper(self):
        json_impl = (ROOT / "src/common/marshal/json_impl.c").read_text(
            encoding="utf-8")
        console = (ROOT / "src/gui/console_state.c").read_text(
            encoding="utf-8")
        editor = (ROOT / "src/tools/gfx/gfx_editor.cpp").read_text(
            encoding="utf-8")
        tests = (ROOT / "src/main_tests.c").read_text(encoding="utf-8")
        self.assertIn("gX_Platform_WriteFileAtomic", json_impl)
        self.assertIn("GX_JSON_MAX_FILE_BYTES", json_impl)
        self.assertIn("json_file_equals", json_impl)
        self.assertNotIn(".tmp", json_impl)
        self.assertNotIn("rename(", json_impl)
        self.assertNotIn("rename(", console)
        self.assertNotIn(".tmp", console)
        self.assertIn("gX_Platform_ReplaceFile", editor)
        self.assertIn('setenv("GX_T_PERSIST_FAIL", "replace", 1)', tests)

    def test_makefile_docs_registry_and_manifest_contracts(self):
        makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
        self.assertRegex(
            makefile,
            r"(?m)^persistence-failure-check: all\n"
            r"\tpython3 scripts/persistence_failure_check\.py$")
        hardening = (ROOT / "docs/release_hardening.md").read_text(
            encoding="utf-8")
        for token in ("Transactional persistence",
                      "gX_Platform_WriteFileAtomic",
                      "gX_Platform_ReplaceFile",
                      "GX_T_PERSIST_FAIL",
                      "persistence-failure-check",
                      "directory entry"):
            self.assertIn(token, hardening)
        api = (ROOT / "docs/api_reference.md").read_text(encoding="utf-8")
        for token in ("gX_Platform_ReplaceFile",
                      "gX_Platform_WriteFileAtomic"):
            self.assertIn(token, api)
        self.assertIn("persistence_failure_check.py",
                      (ROOT / "scripts/README.md").read_text(
                          encoding="utf-8"))
        self.assertIn("[tool.persistence-failure]",
                      (ROOT / "tools.toml").read_text(encoding="utf-8"))
        self.assertIn("persistence-failure",
                      (ROOT / "docs/tools.md").read_text(encoding="utf-8"))
        self.assertIn(
            "test_persistence_failure.py",
            (ROOT / "scripts/fixtures/check_cpu_tests.txt").read_text(
                encoding="utf-8"))

    def test_standalone_json_runtime_probe_links_platform_helper(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts/runtime_input_check.py")],
            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=120, check=False)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("RUNTIME_INPUT: PASS", result.stdout)

    def test_standalone_json_fuzzer_links_platform_helper(self):
        fuzz = (ROOT / "scripts/fuzz_json.py").read_text(encoding="utf-8")
        self.assertIn('str(ROOT / "src" / "common" / "platform.c")', fuzz)
        runtime = (ROOT / "scripts/runtime_input_check.py").read_text(
            encoding="utf-8")
        self.assertIn('sources.append(str(ROOT / "src" / "common" / "platform.c"))',
                      runtime)


if __name__ == "__main__":
    unittest.main()
