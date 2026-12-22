#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu
# This file is part of gX. See LICENSE.

#ai: GX-I139 — portable Windows package contract: committed assets only,
#   manifest/license/SBOM, no user settings, and an extracted --test-only smoke.

from pathlib import Path
import tempfile
import unittest
from unittest import mock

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
        self.assertEqual(
            windows_portable.native_policy_violations(
                ["gX_build.exe", "libwinpthread-1.dll",
                 "nested/gX_build.exe", "resources/libwinpthread-1.dll"]),
            ["nested/gX_build.exe", "resources/libwinpthread-1.dll"])
        self.assertIn("native_policy_violations", self.package)

    def test_output_safety_contract_is_wired(self):
        for needle in ("OWNER_MARKER_NAME", "OWNER_MARKER_TEXT",
                       "_prepare_output", "_publish_staged",
                       "_require_binaries", "_build_package_tree",
                       "refusing non-empty unowned output directory",
                       "refusing symlink output path",
                       "refusing unsafe output directory"):
            self.assertIn(needle, self.package)
        onboarding = self.onboarding
        self.assertIn("owner marker", onboarding)
        platforms = self.platforms
        self.assertIn("unowned non-empty", platforms)

    def test_gate_and_targets_are_registered(self):
        self.assertIn("[gate.windows-portable]", self.gates)
        self.assertIn('requires = ["mingw"]', self.gates)
        self.assertIn("windows-portable", self.makefile)
        self.assertIn("windows-portable-check", self.makefile)
        self.assertIn("test_windows_portable_contract.py", self.makefile)
        self.assertIn("make windows-portable", self.onboarding)
        self.assertIn("windows-portable", self.platforms)


class PackagingOutputSafetyTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(
            prefix="gx_windows_portable_")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.mingw = self.root / "mingw"
        self.mingw.mkdir()
        for name in windows_portable.EXE_FILES:
            (self.mingw / name).write_bytes(b"fake " + name.encode())
        self.output = self.root / "package-output"

    def fake_build(self, staging, package_name, package_version):
        package_dir = staging / package_name
        package_dir.mkdir(parents=True)
        (package_dir / "marker.txt").write_text(
            f"new {package_version}\n", encoding="utf-8")
        zip_path = staging / f"{package_name}.zip"
        zip_path.write_bytes(b"fake zip")
        sidecar = staging / f"{package_name}.zip.sha256"
        sidecar.write_text("hash  file\n", encoding="utf-8")
        return {
            "package_dir": package_dir,
            "package_name": package_name,
            "version": package_version,
            "zip": zip_path,
            "sha256": "hash",
            "sidecar": sidecar,
            "files": 1,
            "size": 8,
        }

    def patches(self, build=None):
        return (
            mock.patch.object(windows_portable, "MINGW", self.mingw),
            mock.patch.object(windows_portable, "version",
                              return_value="0.46.0"),
            mock.patch.object(windows_portable, "validate_tree",
                              return_value={"files": 1, "resources": 1}),
            mock.patch.object(
                windows_portable, "_build_package_tree",
                side_effect=build or self.fake_build),
        )

    def run_package(self, output, build=None):
        contexts = self.patches(build)
        with contexts[0], contexts[1], contexts[2], contexts[3]:
            return windows_portable.package(output)

    def staging_leftovers(self):
        return sorted(
            path.name for path in self.root.iterdir()
            if ".gx-stage-" in path.name or ".gx-backup-" in path.name)

    def test_fresh_empty_and_owned_outputs_repeat_safely(self):
        fresh = self.run_package(self.output)
        self.assertTrue(fresh["package_dir"].is_dir())
        self.assertTrue(fresh["zip"].is_file())
        self.assertTrue(fresh["sidecar"].is_file())
        self.assertEqual(
            (self.output / windows_portable.OWNER_MARKER_NAME).read_text(),
            windows_portable.OWNER_MARKER_TEXT)
        stale = self.output / "stale.txt"
        stale.write_text("old", encoding="utf-8")
        repeated = self.run_package(self.output)
        self.assertTrue(repeated["package_dir"].is_dir())
        self.assertFalse(stale.exists())
        self.assertEqual(self.staging_leftovers(), [])
        empty = self.root / "empty-output"
        empty.mkdir()
        self.run_package(empty)
        self.assertTrue((empty / windows_portable.OWNER_MARKER_NAME).is_file())

    def test_unowned_nonempty_directory_and_sentinel_preserved(self):
        self.output.mkdir()
        sentinel = self.output / "keep.txt"
        sentinel.write_text("keep\n", encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "unowned"):
            self.run_package(self.output)
        self.assertEqual(sentinel.read_text(), "keep\n")
        self.assertFalse(
            (self.output / windows_portable.OWNER_MARKER_NAME).exists())

    def test_symlink_and_non_directory_outputs_are_refused(self):
        real = self.root / "real"
        real.mkdir()
        link = self.root / "link"
        try:
            link.symlink_to(real, target_is_directory=True)
        except OSError as error:
            self.skipTest(f"symlinks unavailable: {error}")
        with self.assertRaisesRegex(RuntimeError, "symlink"):
            self.run_package(link)
        parent_link = self.root / "parent-link"
        parent_link.symlink_to(real, target_is_directory=True)
        with self.assertRaisesRegex(RuntimeError, "symlink"):
            self.run_package(parent_link / "child")
        file_output = self.root / "not-a-directory"
        file_output.write_text("file\n", encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "non-directory"):
            self.run_package(file_output)
        self.assertEqual(file_output.read_text(), "file\n")

    def test_repository_ancestors_and_metadata_are_refused(self):
        for candidate, pattern in (
                (windows_portable.ROOT, "unsafe output"),
                (windows_portable.ROOT.parent, "unsafe output"),
                (windows_portable.ROOT / ".git", "repository metadata")):
            with self.subTest(candidate=candidate):
                with self.assertRaisesRegex(RuntimeError, pattern):
                    self.run_package(candidate)

    def test_missing_binaries_leave_owned_output_untouched(self):
        first = self.run_package(self.output)
        sentinel = self.output / "keep.txt"
        sentinel.write_text("old\n", encoding="utf-8")
        self.mingw.joinpath(windows_portable.EXE_FILES[1]).unlink()
        with self.assertRaisesRegex(RuntimeError, "missing"):
            self.run_package(self.output)
        self.assertTrue(sentinel.is_file())
        self.assertTrue(first["package_dir"].is_dir())
        self.assertEqual(self.staging_leftovers(), [])

    def test_failed_staging_preserves_previous_output(self):
        first = self.run_package(self.output)
        sentinel = self.output / "keep.txt"
        sentinel.write_text("old\n", encoding="utf-8")
        old_zip = first["zip"].read_bytes()

        def broken_build(staging, package_name, package_version):
            self.fake_build(staging, package_name, package_version)
            raise RuntimeError("injected staging failure")

        with self.assertRaisesRegex(RuntimeError, "injected staging failure"):
            self.run_package(self.output, build=broken_build)
        self.assertEqual(sentinel.read_text(), "old\n")
        self.assertTrue(first["package_dir"].is_dir())
        self.assertEqual(first["zip"].read_bytes(), old_zip)
        self.assertEqual(self.staging_leftovers(), [])


if __name__ == "__main__":
    unittest.main()
