#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

# [ai: idea=GX-I276] display-free controls for the vendor health contract:
#   tree digests, coverage, version/SBOM/NOTICE sync, lock staleness, patch
#   application state, script fix, docs and registry wiring.
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import vendor_health_check as check


ROOT = Path(__file__).resolve().parents[1]


class VendorHealthTests(unittest.TestCase):
    def test_repository_contract_passes(self):
        findings, report = check.verify()
        self.assertEqual(findings, [])
        self.assertEqual(report["component_count"], 5)
        self.assertEqual(report["patch_count"], 4)
        self.assertGreaterEqual(report["component_file_count"], 318)
        self.assertIn("raylib", report["components"])
        output = io.StringIO()
        with redirect_stdout(output):
            code = check.main(["--check"])
        self.assertEqual(code, 0)
        self.assertIn("VENDOR_HEALTH: PASS", output.getvalue())

    def test_lock_is_deterministic_and_current(self):
        contract = check.read_contract(ROOT / "vendor.toml")
        lock = check.compute_lock(ROOT, contract)
        rendered = check.render_lock(lock)
        self.assertEqual(
            (ROOT / "vendor.lock.json").read_text(encoding="utf-8"),
            rendered)
        self.assertEqual(rendered, check.render_lock(lock))
        self.assertEqual(lock["schema_version"], 1)
        self.assertEqual(lock["contract"], "vendor.toml")
        self.assertEqual(len(lock["components"]), 5)
        self.assertEqual(len(lock["patches"]), 4)

    def test_tree_digest_detects_file_change(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "a.txt").write_text("one", encoding="utf-8")
            (root / "sub").mkdir()
            (root / "sub" / "b.txt").write_text("two", encoding="utf-8")
            files = ["a.txt", "sub/b.txt"]
            first = check.tree_digest(root, files)
            self.assertEqual(first["files"], 2)
            second = check.tree_digest(root, files)
            self.assertEqual(first, second)
            (root / "a.txt").write_text("one!", encoding="utf-8")
            changed = check.tree_digest(root, files)
            self.assertNotEqual(first["sha256"], changed["sha256"])
            self.assertEqual(first["bytes"] + 1, changed["bytes"])

    def test_coverage_reports_missing_and_extra(self):
        findings = check.coverage_findings(
            ["external/a/one.c", "external/a/two.c"],
            ["external/a/one.c", "external/a/extra.c"])
        self.assertTrue(any("not declared: external/a/two.c" in item
                            for item in findings), findings)
        self.assertTrue(any("outside scope: external/a/extra.c" in item
                            for item in findings), findings)

    def test_stale_lock_and_wrong_version_are_detected(self):
        contract = check.read_contract(ROOT / "vendor.toml")
        contract["components"]["raylib"]["version"] = "6.0"
        with tempfile.TemporaryDirectory() as directory:
            contract_path = Path(directory) / "vendor.toml"
            contract_path.write_text(
                (ROOT / "vendor.toml").read_text(encoding="utf-8").replace(
                    'version = "6.1-dev"', 'version = "6.0"'),
                encoding="utf-8")
            lock_path = Path(directory) / "vendor.lock.json"
            lock_path.write_text(
                check.render_lock(check.compute_lock(ROOT, contract)),
                encoding="utf-8")
            findings, _ = check.verify(
                contract_path=contract_path, lock_path=lock_path,
                verify_patches=False)
            self.assertTrue(any("version mismatch" in item for item in findings),
                            findings)

    def test_patch_runner_command_and_failure_are_checked(self):
        commands = []

        def success(command, **kwargs):
            commands.append(command)
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        findings, report = check.verify(patch_runner=success)
        self.assertEqual(findings, [])
        self.assertEqual(len(commands), report["patch_count"])
        for command in commands:
            self.assertIn("--directory=external/raylib", command)
            self.assertIn("--reverse", command)
            self.assertIn("--check", command)
        findings, _ = check.verify(
            patch_runner=lambda command, **kwargs: SimpleNamespace(
                returncode=1, stdout="", stderr="conflict"))
        self.assertTrue(any("patch not applied cleanly" in item
                            for item in findings), findings)

    def test_cli_json_reports_success(self):
        output = io.StringIO()
        with redirect_stdout(output):
            code = check.main(["--json"])
        self.assertEqual(code, 0)
        payload = json.loads(output.getvalue())
        self.assertTrue(payload["passed"])
        self.assertEqual(payload["component_count"], 5)
        self.assertEqual(payload["patch_count"], 4)
        self.assertEqual(payload["findings"], [])

    def test_apply_script_uses_directory_and_repository_root(self):
        script = (ROOT / "scripts/apply_raylib_patches.sh").read_text(
            encoding="utf-8")
        self.assertIn(
            'git -C "$ROOT" apply --directory="external/raylib" '
            '--reverse --check "$relative"', script)
        self.assertIn(
            'git -C "$ROOT" apply --directory="external/raylib" "$relative"',
            script)
        self.assertNotIn('git -C "$RL" apply', script)
        result = subprocess.run(
            ["bash", "scripts/apply_raylib_patches.sh"], cwd=ROOT,
            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=30, check=False)
        self.assertEqual(result.returncode, 0, result.stdout)
        for name in ("raylib-gx-gl30-context.patch",
                     "raylib-gx-gl-diagnostics.patch",
                     "raylib-gx-legacy-default-shader.patch",
                     "raylib-gx-program-observer.patch"):
            self.assertIn(f"already applied: {name}", result.stdout)

    # [ai: idea=GX-I349] raylib observer patch stays declared and applied.
    def test_raylib_program_observer_patch_contract(self):
        contract = (ROOT / "vendor.toml").read_text(encoding="utf-8")
        self.assertIn("patches/raylib-gx-program-observer.patch", contract)
        patch = (
            ROOT / "patches/raylib-gx-program-observer.patch"
        ).read_text(encoding="utf-8")
        for pattern in (
                r"typedef\s+void\s*\(\*\s*rlProgramUseCallback\s*\)"
                r"\s*\(\s*unsigned\s+int\s+id\s*\)\s*;",
                r"void\s+rlSetProgramUseCallback\s*\(\s*"
                r"rlProgramUseCallback\s+callback\s*\)",
                r"static\s+void\s+rlUseProgram\s*\(\s*unsigned\s+int\s+id"
                r"\s*\)",
                r"if\s*\(\s*rlProgramUseObserver\s*!=\s*NULL\s*\)\s*"
                r"rlProgramUseObserver\s*\(\s*id\s*\)\s*;"):
            self.assertRegex(patch, pattern)
        self.assertEqual(
            len(re.findall(
                r"(?m)^\+\s*rlUseProgram\s*\(\s*RLGL\.State\."
                r"currentShaderId\s*\)\s*;", patch)),
            1)
        self.assertEqual(
            len(re.findall(
                r"(?m)^\+\s*rlUseProgram\s*\(\s*0\s*\)\s*;", patch)),
            3)

    def test_docs_registry_manifest_and_notice_contract(self):
        makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
        self.assertRegex(
            makefile,
            r"(?m)^vendor-health-check:\n"
            r"\tpython3 scripts/vendor_health_check\.py --check$")
        docs = (ROOT / "docs/vendor_health.md").read_text(encoding="utf-8")
        for token in ("vendor.toml", "vendor.lock.json", "vendor-health-check",
                      "patch", "offline", "Limitations"):
            self.assertIn(token, docs)
        self.assertIn("vendor_health.md",
                      (ROOT / "docs/README.md").read_text(encoding="utf-8"))
        self.assertIn("vendor_health_check.py",
                      (ROOT / "scripts/README.md").read_text(
                          encoding="utf-8"))
        self.assertIn("[tool.vendor-health]",
                      (ROOT / "tools.toml").read_text(encoding="utf-8"))
        self.assertIn("vendor-health",
                      (ROOT / "docs/tools.md").read_text(encoding="utf-8"))
        self.assertIn(
            "test_vendor_health_check.py",
            (ROOT / "scripts/fixtures/check_cpu_tests.txt").read_text(
                encoding="utf-8"))
        notice = (ROOT / "license/NOTICE.md").read_text(encoding="utf-8")
        self.assertIn("### raylib 6.1-dev", notice)
        self.assertNotIn("### raylib 6.0", notice)


if __name__ == "__main__":
    unittest.main()
