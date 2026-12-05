#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I188 controls for proof guard/source/gate metadata validation.
import json
from pathlib import Path
import tempfile
import unittest

import proof_guard_check


class ProofGuardCheckTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        (self.root / "Makefile").write_text("math-check:\n\ttrue\n")

    def manifest(self, entry):
        return {"modules": {"GxTest": entry}}

    def test_missing_named_guard_is_an_issue(self):
        issues, warnings = proof_guard_check.check_manifest(
            self.manifest({"guard": "scripts/test_window_resize_contract.py",
                           "gate": "make math-check"}),
            self.root)
        self.assertEqual(warnings, [])
        self.assertTrue(any("missing guard" in item for item in issues))

    def test_unknown_missing_guard_is_issue(self):
        issues, warnings = proof_guard_check.check_manifest(
            self.manifest({"guard": "scripts/test_missing_guard.py",
                           "gate": "make math-check"}),
            self.root)
        self.assertEqual(warnings, [])
        self.assertTrue(any("missing guard" in item for item in issues))

    def test_missing_source_is_issue(self):
        issues, _ = proof_guard_check.check_manifest(
            self.manifest({"source": ["src/missing.c"],
                           "gate": "make math-check"}),
            self.root)
        self.assertTrue(any("missing source" in item for item in issues))

    def test_missing_gate_target_is_issue(self):
        issues, _ = proof_guard_check.check_manifest(
            self.manifest({"gate": "make absent-check"}),
            self.root)
        self.assertTrue(any("missing make target" in item for item in issues))

    def test_missing_title_flow_target_is_an_issue(self):
        manifest = {"modules": {"GxProofs.ToolsRegistry": {
            "gate": "make title-flow"}}}
        issues, warnings = proof_guard_check.check_manifest(
            manifest, self.root)
        self.assertEqual(warnings, [])
        self.assertTrue(any("missing make target" in item for item in issues))

    def test_unsupported_gate_form_is_issue(self):
        issues, _ = proof_guard_check.check_manifest(
            self.manifest({"gate": "python3 scripts/check.py"}),
            self.root)
        self.assertTrue(any("unsupported gate form" in item for item in issues))

    def test_existing_paths_and_gate_pass(self):
        (self.root / "src").mkdir()
        (self.root / "src" / "source.c").write_text("")
        (self.root / "scripts").mkdir()
        (self.root / "scripts" / "test_guard.py").write_text("")
        issues, warnings = proof_guard_check.check_manifest(
            self.manifest({"source": ["src/source.c"],
                           "guard": "scripts/test_guard.py",
                           "gate": "make math-check"}),
            self.root)
        self.assertEqual(issues, [])
        self.assertEqual(warnings, [])

    def test_cli_check_fails_on_unknown_guard(self):
        path = self.root / "manifest.json"
        path.write_text(json.dumps(self.manifest({
            "guard": "scripts/test_missing_guard.py",
            "gate": "make math-check"})))
        result = proof_guard_check.main(
            ["--manifest", str(path), "--check"])
        self.assertEqual(result, 1)


if __name__ == "__main__":
    unittest.main()
