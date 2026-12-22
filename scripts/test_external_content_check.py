#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

# [ai: idea=GX-I275] display-free controls for external-content admission:
#   shared helper policy, standalone native boundary harness, CLI and docs /
#   registry / manifest wiring.
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest import mock

import external_content_check as check


ROOT = Path(__file__).resolve().parents[1]


class ExternalContentAdmissionTests(unittest.TestCase):
    def test_static_policy_passes_on_repository(self):
        self.assertEqual(check.static_findings(), [])
        output = io.StringIO()
        with redirect_stdout(output):
            code = check.main([])
        self.assertEqual(code, 0)
        self.assertIn("EXTERNAL_CONTENT_CHECK: PASS", output.getvalue())

    def test_static_policy_detects_drift(self):
        files = (
            "src/common/admission.h", "src/common/admission.c",
            "src/renderer/gfx/schema.c", "src/common/path.c",
            "src/renderer/gfx/glb_loader.c", "CMakeLists.txt",
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for relative in files:
                target = root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / relative, target)
            schema = root / "src/renderer/gfx/schema.c"
            schema.write_text(
                schema.read_text(encoding="utf-8").replace(
                    "gX_Admission_RegularFile", "gX_LocalDuplicate"),
                encoding="utf-8")
            findings = check.static_findings(root=root)
            self.assertTrue(any("gX_Admission_RegularFile" in item
                                for item in findings), findings)
            cmake = root / "CMakeLists.txt"
            cmake.write_text(
                cmake.read_text(encoding="utf-8").replace(
                    "src/common/admission.c", "src/common/other.c"),
                encoding="utf-8")
            findings = check.static_findings(root=root)
            self.assertTrue(any("does not build" in item
                                for item in findings), findings)

    def test_native_runtime_harness_passes(self):
        code, output = check.run_runtime()
        self.assertEqual(code, 0, output)
        self.assertIn("EXTERNAL_CONTENT_HARNESS: PASS", output)
        self.assertIn("errors=0", output)

    def test_missing_compiler_and_compile_failure_are_clear(self):
        with mock.patch.object(check, "find_compiler", return_value=""):
            code, output = check.run_runtime()
        self.assertEqual(code, 2)
        self.assertIn("C compiler (cc/gcc) not found", output)
        code, output = check.run_runtime("/bin/false")
        self.assertNotEqual(code, 0)
        self.assertIn("harness compile failed", output)

    def test_cli_json_reports_static_and_runtime(self):
        output = io.StringIO()
        with redirect_stdout(output):
            code = check.main(["--json"])
        self.assertEqual(code, 0)
        payload = json.loads(output.getvalue())
        self.assertTrue(payload["passed"])
        self.assertTrue(payload["static"])
        self.assertTrue(payload["runtime"])
        self.assertEqual(payload["findings"], [])

    def test_docs_registry_manifest_and_main_tests_are_wired(self):
        makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
        self.assertRegex(
            makefile,
            r"(?m)^external-content-check:\n"
            r"\tpython3 scripts/external_content_check\.py$")
        security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
        for token in ("External content admission", "gX_Admission_",
                      "not a sandbox", "external-content-check"):
            self.assertIn(token, security)
        presets = (ROOT / "docs/presets.md").read_text(encoding="utf-8")
        for token in ("gX_Admission_", "external-content-check",
                      "canonical"):
            self.assertIn(token, presets)
        api = (ROOT / "docs/api_reference.md").read_text(encoding="utf-8")
        for token in ("gX_Admission_*", "RegularFile", "Directory",
                      "InRoot", "WithinRoot"):
            self.assertIn(token, api)
        self.assertIn("external_content_check.py",
                      (ROOT / "scripts/README.md").read_text(
                          encoding="utf-8"))
        self.assertIn("[tool.external-content]",
                      (ROOT / "tools.toml").read_text(encoding="utf-8"))
        self.assertIn("external-content",
                      (ROOT / "docs/tools.md").read_text(encoding="utf-8"))
        self.assertIn(
            "test_external_content_check.py",
            (ROOT / "scripts/fixtures/check_cpu_tests.txt").read_text(
                encoding="utf-8"))
        main_tests = (ROOT / "src/main_tests.c").read_text(encoding="utf-8")
        for token in ("gX_Admission_HasScheme", "gX_Admission_WithinRoot",
                      "gX_Admission_IsForbiddenRoot"):
            self.assertIn(token, main_tests)


if __name__ == "__main__":
    unittest.main()
