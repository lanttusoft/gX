#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I204 — display-free controls for the profile/capability manifest and
#   Default artifact identity.
import copy
import tempfile
import unittest
from pathlib import Path

import lean_profile_check as check


ROOT = check.ROOT


class LeanProfileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = check.load_manifest(ROOT / "profiles.toml")
        cls.errors, cls.stats = check.check_manifest(ROOT, cls.manifest)

    def _errors(self, mutate):
        manifest = copy.deepcopy(self.manifest)
        mutate(manifest)
        return check.check_manifest(ROOT, manifest)[0]

    def test_real_manifest_passes(self):
        self.assertEqual(self.errors, [])
        self.assertGreaterEqual(self.stats["core"], 3)
        self.assertGreaterEqual(self.stats["optional"], 4)
        self.assertEqual(self.stats["test"], 1)

    def test_core_tier_must_include_core(self):
        errors = self._errors(
            lambda manifest: manifest["capability"]["runtime-core"]
            ["profiles"].remove("core"))
        self.assertTrue(any("core tier must include core" in error
                            for error in errors))

    def test_optional_tier_rejected_in_core(self):
        errors = self._errors(
            lambda manifest: manifest["capability"]["color-code-present"]
            ["profiles"].append("core"))
        self.assertTrue(any("optional tier must not include core" in error
                            for error in errors))

    def test_test_tier_rejected_in_default(self):
        errors = self._errors(
            lambda manifest: manifest["capability"]["tests"]["profiles"]
            .append("default"))
        self.assertTrue(any("test tier must not include default" in error
                            for error in errors))

    def test_missing_source_rejected(self):
        errors = self._errors(
            lambda manifest: manifest["capability"]["color-code-present"]
            ["sources"].append("src/does_not_exist.c"))
        self.assertTrue(any("missing sources path" in error
                            for error in errors))

    def test_missing_witness_rejected(self):
        errors = self._errors(
            lambda manifest: manifest["capability"]["diagnostics"]
            ["witnesses"].append("does-not-exist-check"))
        self.assertTrue(any("unknown witness" in error
                            for error in errors))

    def test_unknown_requirement_rejected(self):
        errors = self._errors(
            lambda manifest: manifest["capability"]["diagnostics"]
            ["requires"].append("missing-capability"))
        self.assertTrue(any("unknown requirement" in error
                            for error in errors))

    def test_dependency_cycle_rejected(self):
        def mutate(manifest):
            manifest["capability"]["runtime-core"]["requires"] = ["native-gui"]
            manifest["capability"]["native-gui"]["requires"] = ["runtime-core"]
        errors = self._errors(mutate)
        self.assertTrue(any("dependency cycle" in error for error in errors))

    def test_wrong_profile_cache_rejected(self):
        profile = self.manifest["profile"]["default"]
        cache = {"GX_PROFILE": "core", "CMAKE_BUILD_TYPE": "Release"}
        errors = check.validate_artifact_metadata(
            profile, cache, "core", "abc1234",
            '-DGX_LEAN_RELEASE=1 -DGX_PROFILE="core"', "abc1234", "abc1234")
        self.assertTrue(any("does not match default" in error
                            for error in errors))

    def test_stale_revision_rejected(self):
        profile = self.manifest["profile"]["default"]
        cache = {"GX_PROFILE": "default", "CMAKE_BUILD_TYPE": "Release"}
        errors = check.validate_artifact_metadata(
            profile, cache, "default", "abc1234",
            '-DGX_LEAN_RELEASE=1 -DGX_PROFILE="default"', "abc1234",
            "def5678")
        self.assertTrue(any("does not match HEAD" in error
                            for error in errors))

    def test_lean_flag_required(self):
        profile = self.manifest["profile"]["default"]
        cache = {"GX_PROFILE": "default", "CMAKE_BUILD_TYPE": "Release"}
        errors = check.validate_artifact_metadata(
            profile, cache, "default", "abc1234",
            '-DGX_PROFILE="default"', "abc1234", "abc1234")
        self.assertTrue(any("Lean release flag missing" in error
                            for error in errors))

    def test_matching_metadata_passes(self):
        profile = self.manifest["profile"]["default"]
        cache = {"GX_PROFILE": "default", "CMAKE_BUILD_TYPE": "Release"}
        errors = check.validate_artifact_metadata(
            profile, cache, "default", "abc1234",
            '-DGX_LEAN_RELEASE=1 -DGX_PROFILE="default"', "abc1234",
            "abc1234")
        self.assertEqual(errors, [])

    def test_wrong_profile_artifact_directory_rejected(self):
        with tempfile.TemporaryDirectory(
                prefix="lean_profile_", dir="/tmp/opencode") as temporary:
            build = Path(temporary)
            (build / "CMakeFiles/gX_build.dir").mkdir(parents=True)
            (build / "generated").mkdir()
            (build / "CMakeCache.txt").write_text(
                "GX_PROFILE:STRING=core\n"
                "CMAKE_BUILD_TYPE:STRING=Release\n")
            (build / "CMakeFiles/gX_build.dir/flags.make").write_text(
                '-DGX_LEAN_RELEASE=1 -DGX_PROFILE="core"\n')
            (build / "generated/gx_build_info.h").write_text(
                '#define GX_BUILD_PROFILE "core"\n'
                '#define GX_BUILD_REVISION "abc1234"\n')
            binary = build / "gX_build"
            binary.write_text("abc1234\n")
            errors, _ = check.check_artifact(
                ROOT, self.manifest["profile"]["default"],
                build_dir=build, binary=binary)
            self.assertTrue(any("does not match default" in error
                                for error in errors))

    def test_parse_entry_points(self):
        text = ('{"gfx", no_argument, NULL, 0},\n'
                '{"color-code", required_argument, NULL, 0},')
        self.assertEqual(
            check.parse_entry_points(text), {"--gfx", "--color-code"})

    def test_parse_cache(self):
        text = ("GX_PROFILE:STRING=default\n"
                "CMAKE_BUILD_TYPE:STRING=Release\n")
        self.assertEqual(
            check.parse_cache(text),
            {"GX_PROFILE": "default", "CMAKE_BUILD_TYPE": "Release"})


if __name__ == "__main__":
    unittest.main()
