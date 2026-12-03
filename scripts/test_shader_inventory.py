#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I121 shader-inventory controls — stage/version/include/role parsing,
#   computed workgroups and the committed generated index.

import unittest
from types import SimpleNamespace
from unittest.mock import patch

import gen_shader_inventory as inventory


class ShaderInventoryTests(unittest.TestCase):
    def test_compute_stage_and_workgroup(self):
        entry = inventory.parse_shader(
            inventory.SHADER_DIR / "light_cull.comp")
        self.assertEqual(entry["stage"], "compute")
        self.assertEqual(entry["version"], "430")
        self.assertEqual(entry["local_size"], [1, 1, 1])
        self.assertTrue(entry["main"])

    def test_compute_glsl_is_classified(self):
        entry = inventory.parse_shader(
            inventory.SHADER_DIR / "gfx_particle_update.glsl")
        self.assertEqual(entry["stage"], "compute (glsl)")
        self.assertEqual(entry["version"], "430")
        self.assertIsNotNone(entry["local_size"])

    def test_families_and_license_references(self):
        self.assertEqual(inventory.family_for("common/noise.glsl"), "common")
        self.assertEqual(inventory.family_for("postprocess/blur.frag"),
                         "postprocess")
        self.assertEqual(inventory.family_for("analog.frag"), "analog")
        self.assertEqual(inventory.family_for("gfx_ssr.frag"), "gfx")
        self.assertEqual(inventory.family_for("vhs_tape.frag"), "analog")
        gtao = inventory.parse_shader(
            inventory.SHADER_DIR / "gfx_gtao.frag")
        self.assertIn("license/three/LICENSE", gtao["license_refs"])
        self.assertFalse(gtao["third_party_review"])

    def test_fragment_include_and_role(self):
        entry = inventory.parse_shader(
            inventory.SHADER_DIR / "vhs_format.frag")
        self.assertEqual(entry["stage"], "fragment (include)")
        self.assertIsNone(entry["version"])
        self.assertIn("VHS format", entry["role"])
        noise = inventory.parse_shader(
            inventory.SHADER_DIR / "common" / "noise.glsl")
        self.assertEqual(noise["stage"], "include")
        self.assertIn("shared noise", noise["role"])

    def test_tracked_corpus_command_ignores_untracked_files(self):
        with patch.object(inventory.subprocess, "run") as run:
            run.return_value = SimpleNamespace(stdout=b"src/main.c\0")
            names = inventory.tracked_names()
        self.assertEqual(names, ["src/main.c"])
        command = run.call_args.args[0]
        self.assertIn("--cached", command)
        self.assertNotIn("--others", command)

    def test_inventory_is_consistent(self):
        report = inventory.build_inventory()
        self.assertGreaterEqual(report["files"], 150)
        self.assertGreater(report["stages"].get("fragment", 0), 50)
        self.assertGreater(report["stages"].get("vertex", 0), 5)
        self.assertGreater(report["stages"].get("compute", 0), 0)
        self.assertEqual(report["missing_versions"], [])
        self.assertEqual(report["unresolved_includes"], [])
        self.assertEqual(sum(report["families"].values()), report["files"])
        refs = {(item["file"], item["reference"])
                for item in report["license_refs"]}
        for expected in (
                ("common/noise.glsl", "license/ashima/LICENSE"),
                ("common/sdf_basic.glsl", "license/iq/LICENSE"),
                ("gfx_gtao.frag", "license/three/LICENSE"),
                ("gfx_fxaa.frag", "license/fxaa/LICENSE")):
            self.assertIn(expected, refs)
        files = {entry["file"] for entry in report["entries"]}
        for name in ("light_cull.comp", "oracle_gpu.comp",
                     "gfx_particle_update.glsl"):
            self.assertIn(name, files)
        self.assertIn("gX shader inventory", inventory.render_inventory(report))


if __name__ == "__main__":
    unittest.main()
