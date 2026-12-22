#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

# [ai: idea=GX-I273] display-free controls for the native-module trust policy:
#   autoload guard, clean package allowlist, explicit loader runtime probes,
#   ABI/missing/disabled-feature distinctions and docs/registry wiring.
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest

import module_policy_check as policy
import windows_portable


ROOT = Path(__file__).resolve().parents[1]


def fake_runtime(responses=None):
    responses = responses or {}

    def runner(command, cwd, environment):
        command = [str(item) for item in command]
        key = "ordinary"
        if "--script" in command:
            key = "script"
        elif "--module" in command:
            module = command[command.index("--module") + 1]
            if "bad_abi" in module:
                key = "bad_abi"
            elif "missing_module" in module:
                key = "missing_module"
            else:
                key = "explicit_module"
        elif environment.get("GX_MODULE"):
            key = "env_module"
        defaults = {
            "ordinary": (0, "normal startup\n"),
            "explicit_module": (0, "MODULE: loaded 'x'\nDEVCUBE: entry\n"),
            "env_module": (0, "MODULE: loaded 'x'\nDEVCUBE: entry\n"),
            "bad_abi": (1, "MODULE: 'bad' ABI 999 != host 2\n"
                           "MODULE: load 'bad' failed\n"),
            "missing_module": (1, "MODULE: load 'missing' failed\n"),
            "script": (0, "MAIN: --script needs a module (gx_shell.so)\n"),
        }
        return responses.get(key, defaults[key])

    return runner


def fake_compile(compiler, directory):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "bad_abi.so"
    path.write_text("fake", encoding="utf-8")
    return path


class ModulePolicyTests(unittest.TestCase):
    def test_static_policy_passes_on_repository(self):
        self.assertEqual(policy.static_findings(), [])
        output = io.StringIO()
        with redirect_stdout(output):
            code = policy.main([])
        self.assertEqual(code, 0)
        self.assertIn("MODULE_POLICY_CHECK: PASS", output.getvalue())

    def test_autoload_guard_detection(self):
        text = (
            "#if defined(GX_MODULE_AUTOLOAD) && GX_MODULE_AUTOLOAD\n"
            "static void gX_Module_LoadDirectory(void) {}\n"
            "void call(void) { gX_Module_LoadDirectory(\"modules\"); }\n"
            "#endif\n"
            "void unguarded(void) { gX_Module_LoadDirectory(\"modules\"); }\n")
        self.assertTrue(policy.guarded_by_autoload(
            text, "static void gX_Module_LoadDirectory"))
        self.assertFalse(policy.guarded_by_autoload(
            text, "void unguarded"))

    def test_static_policy_detects_drift(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "src/module").mkdir(parents=True)
            (root / "docs").mkdir()
            (root / "CMakeLists.txt").write_text(
                "option(GX_MODULE_AUTOLOAD \"x\" ON)\n")
            (root / "src/module/module.c").write_text(
                "void f(void) { gX_Module_LoadDirectory(\"modules\"); }\n")
            (root / "docs/dynamic_modules.md").write_text("old docs\n")
            findings = policy.static_findings(root=root, tracked=[])
            joined = "\n".join(findings)
            self.assertIn("default OFF", joined)
            self.assertIn("GX_PROFILE=development", joined)
            self.assertIn("compiled only under GX_MODULE_AUTOLOAD", joined)
            self.assertIn("docs/dynamic_modules.md is missing policy token",
                          joined)

    def test_clean_package_policy_and_native_allowlist(self):
        self.assertEqual(
            windows_portable.EXE_FILES,
            ("gX_build.exe", "libwinpthread-1.dll"))
        for name in ("gx_devcube.dll", "gx_shell.dll"):
            self.assertNotIn(name, windows_portable.EXE_FILES)
            self.assertNotIn(name, windows_portable.PACKAGE_REQUIRED)
        self.assertEqual(
            windows_portable.native_policy_violations([
                "gX_build.exe", "libwinpthread-1.dll",
                "resources/tools/gfx_editor.json"]), [])
        self.assertEqual(
            windows_portable.native_policy_violations([
                "gx_devcube.dll", "modules/gx_shell.so", "gX_build.exe"]),
            ["gx_devcube.dll", "modules/gx_shell.so"])
        self.assertNotIn("OPTIONAL_FILES", (
            ROOT / "scripts/windows_portable.py").read_text(encoding="utf-8"))

    def test_runtime_probe_accepts_clean_policy(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "gX_build"
            module = Path(directory) / "gx_devcube.so"
            binary.write_text("stub", encoding="utf-8")
            module.write_text("stub", encoding="utf-8")
            findings = policy.runtime_findings(
                binary=binary, module=module, display=":1",
                runner=fake_runtime(), compiler="cc",
                compile_bad=fake_compile)
        self.assertEqual(findings, [])

    def test_runtime_probe_rejects_each_policy_violation(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "gX_build"
            module = Path(directory) / "gx_devcube.so"
            binary.write_text("stub", encoding="utf-8")
            module.write_text("stub", encoding="utf-8")
            cases = [
                ({"ordinary": (0, "DEVCUBE: entry\n")},
                 "implicitly loaded modules/"),
                ({"explicit_module": (1, "FAIL\n")},
                 "explicit --module opt-in"),
                ({"env_module": (0, "no marker\n")},
                 "GX_MODULE opt-in"),
                ({"bad_abi": (0, "MODULE: loaded\nDEVCUBE: entry\n")},
                 "incompatible module ABI"),
                ({"missing_module": (0, "ok\n")},
                 "missing explicit module"),
                ({"script": (0, "clean exit without warning\n")},
                 "disabled optional scripting feature"),
            ]
            for responses, expected in cases:
                findings = policy.runtime_findings(
                    binary=binary, module=module, display=":1",
                    runner=fake_runtime(responses), compiler="cc",
                    compile_bad=fake_compile)
                self.assertTrue(
                    any(expected in finding for finding in findings),
                    f"{expected!r} not in {findings!r}")

    def test_cli_json_and_missing_runtime_binary(self):
        output = io.StringIO()
        with redirect_stdout(output):
            code = policy.main(["--json"])
        self.assertEqual(code, 0)
        payload = json.loads(output.getvalue())
        self.assertTrue(payload["passed"])
        self.assertFalse(payload["runtime"])
        self.assertEqual(payload["findings"], [])
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "no-binary"
            output = io.StringIO()
            with redirect_stdout(output):
                code = policy.main([
                    "--runtime", "--binary", str(missing),
                    "--module", str(missing), "--json"])
            self.assertEqual(code, 1)
            payload = json.loads(output.getvalue())
            self.assertFalse(payload["passed"])
            self.assertIn("runtime binary missing", payload["findings"][0])

    def test_makefile_docs_registry_and_manifest_contracts(self):
        makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
        self.assertRegex(
            makefile,
            r"(?m)^module-policy-check: all\n"
            r"\tDISPLAY=\$\$\{DISPLAY:-:1\} python3 scripts/"
            r"module_policy_check\.py --runtime$")
        dynamic = (ROOT / "docs/dynamic_modules.md").read_text(
            encoding="utf-8")
        for token in ("GX_MODULE_AUTOLOAD", "GX_PROFILE=development",
                      "explicit `--module", "not sandboxed", "operator",
                      "module-policy-check", "no module binaries"):
            self.assertIn(token, dynamic)
        self.assertIn("clean `windows-portable` package excludes module DLLs",
                      (ROOT / "docs/platforms.md").read_text(
                          encoding="utf-8"))
        self.assertIn("never implicitly scan `modules/`",
                      (ROOT / "SECURITY.md").read_text(encoding="utf-8"))
        self.assertIn("module_policy_check.py",
                      (ROOT / "scripts/README.md").read_text(
                          encoding="utf-8"))
        self.assertIn("[tool.module-policy]",
                      (ROOT / "tools.toml").read_text(encoding="utf-8"))
        self.assertIn("module-policy",
                      (ROOT / "docs/tools.md").read_text(encoding="utf-8"))
        self.assertIn(
            "test_module_policy_check.py",
            (ROOT / "scripts/fixtures/check_cpu_tests.txt").read_text(
                encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
