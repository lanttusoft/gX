#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu
# This file is part of gX. See LICENSE.

#ai: GX-I139 — portable Windows package contract: committed assets only,
#   manifest/license/SBOM, no user settings, and an extracted --test-only smoke.

from pathlib import Path
import unittest

import windows_portable


ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "scripts/windows_portable.py"
CHECK = ROOT / "scripts/windows_portable_check.py"
GATES = ROOT / "gates.toml"
MAKEFILE = ROOT / "Makefile"
ONBOARDING = ROOT / "docs/windows_onboarding_2026-11.md"
PLATFORMS = ROOT / "docs/platforms.md"


class WindowsPortableContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.package = PACKAGE.read_text()
        cls.check = CHECK.read_text()
        cls.gates = GATES.read_text()
        cls.makefile = MAKEFILE.read_text()
        cls.onboarding = ONBOARDING.read_text()
        cls.platforms = PLATFORMS.read_text()

    def test_package_uses_committed_assets_and_manifest(self):
        for needle in ("archive", "--format=tar",
                       "PACKAGE-MANIFEST.json", "README-WINDOWS.txt",
                       "BUILD-INFO.txt", "PACKAGE_REQUIRED"):
            self.assertIn(needle, self.package, needle)

    def test_user_settings_and_presets_are_forbidden(self):
        for needle in ("resources/settings.json", "golden_teapot2.json",
                       "axis_mirrors_ssr_stainedglass.json", ".save",
                       "FORBIDDEN_NAMES"):
            self.assertIn(needle, self.package, needle)

    def test_extracted_package_runs_test_only_smoke(self):
        self.assertIn("--test-only", self.check)
        self.assertIn("TEST_ONLY: 0 errors", self.check)
        self.assertIn("zipfile.ZipFile", self.check)
        self.assertIn("validate_tree", self.check)

    def test_clean_package_excludes_native_module_binaries(self):
        self.assertEqual(windows_portable.EXE_FILES,
                         ("gX_build.exe", "libwinpthread-1.dll"))
        for name in ("gx_devcube.dll", "gx_shell.dll"):
            self.assertNotIn(name, windows_portable.EXE_FILES)
            self.assertNotIn(name, windows_portable.PACKAGE_REQUIRED)
        self.assertEqual(
            windows_portable.native_policy_violations(
                ["gx_devcube.dll", "modules/gx_shell.so", "gX_build.exe"]),
            ["gx_devcube.dll", "modules/gx_shell.so"])
        self.assertIn("native_policy_violations", self.package)

    def test_gate_and_targets_are_registered(self):
        self.assertIn("[gate.windows-portable]", self.gates)
        self.assertIn('requires = ["mingw"]', self.gates)
        self.assertIn("windows-portable", self.makefile)
        self.assertIn("windows-portable-check", self.makefile)
        self.assertIn("test_windows_portable_contract.py", self.makefile)
        self.assertIn("make windows-portable", self.onboarding)
        self.assertIn("windows-portable", self.platforms)


if __name__ == "__main__":
    unittest.main()
