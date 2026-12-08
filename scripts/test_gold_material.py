#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: gold PBR contract — a metal needs the measured gold F0, a polished
#   roughness, an assigned normal map that the material preset must preserve,
#   and environment lighting so the metal body is not black.

import json
from pathlib import Path
import re
import unittest

from gfx_editor_sources import editor_source_text


ROOT = Path(__file__).resolve().parents[1]
EDITOR = ROOT / "src/tools/gfx/gfx_editor.cpp"
PRESET = ROOT / "resources/tools/golden_teapot.json"
MATERIAL_PANEL = ROOT / "src/tools/gfx/model_material_panel.cpp"


class GoldMaterialContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.editor = editor_source_text()
        cls.material_panel = MATERIAL_PANEL.read_text()
        cls.preset = json.loads(PRESET.read_text())

    def preset_body(self):
        start = self.material_panel.index(
            "static gX_I0 gfx_model_material_preset")
        end = self.material_panel.index("\n}\n", start) + 3
        return self.material_panel[start:end]

    def gold_branch(self):
        body = self.preset_body()
        start = body.index("} else if (preset == 5) {")
        end = body.index("} else if (preset == 6) {", start)
        return body[start:end]

    def test_material_presets_preserve_the_normal_map(self):
        body = self.preset_body()
        self.assertNotIn("model->params.hasNormalMap = 0;", body)
        self.assertNotIn("model->params.injectedNormalMapID = -1;", body)

    def test_gold_branch_is_a_measured_metal(self):
        branch = self.gold_branch()
        self.assertIn("model->params.metalness = 1.0f;", branch)
        self.assertIn("model->params.roughness = 0.26f;", branch)
        self.assertIn(
            "model->params.albedoTint = (gX_Color){255, 196, 88, 255};",
            branch)
        self.assertIn("model->params.enableReflections = 0;", branch)

    def test_golden_teapot_preset_has_environment_and_normal_map(self):
        state = self.preset["state"]
        self.assertTrue(state["ENABLE_ENV_AMBIENT"])
        self.assertGreaterEqual(state["envAmbientFactor"], 0.5)
        self.assertTrue(self.preset["lights"])
        teapot = self.preset["models"][0]
        self.assertEqual(teapot["path"], "resources/model/teapot.glb")
        params = teapot["params"]
        self.assertTrue(params["usePBR"])
        self.assertEqual(params["metalness"], 1.0)
        self.assertGreaterEqual(params["roughness"], 0.22)
        self.assertLessEqual(params["roughness"], 0.30)
        self.assertEqual(params["albedoTint"], [255, 196, 88, 255])
        self.assertTrue(params["hasNormalMap"])
        self.assertGreaterEqual(params["injectedNormalMapID"], 0)
        texture = self.preset["textures"][params["injectedNormalMapID"]]
        texture_path = ROOT / texture["path"]
        self.assertTrue(texture_path.is_file(), texture_path)


if __name__ == "__main__":
    unittest.main()
