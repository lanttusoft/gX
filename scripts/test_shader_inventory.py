#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I121 shader-inventory controls — stage/version/include/role parsing,
#   computed workgroups and the committed generated index.

import unittest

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

    def test_inventory_is_consistent(self):
        report = inventory.build_inventory()
        self.assertGreaterEqual(report["files"], 150)
        self.assertGreater(report["stages"].get("fragment", 0), 50)
        self.assertGreater(report["stages"].get("vertex", 0), 5)
        self.assertGreater(report["stages"].get("compute", 0), 0)
        self.assertEqual(report["missing_versions"], [])
        self.assertEqual(report["unresolved_includes"], [])
        files = {entry["file"] for entry in report["entries"]}
        for name in ("light_cull.comp", "oracle_gpu.comp",
                     "gfx_particle_update.glsl"):
            self.assertIn(name, files)
        self.assertIn("gX shader inventory", inventory.render_inventory(report))


if __name__ == "__main__":
    unittest.main()
