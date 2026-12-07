#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: logo/detail-map contract — the base normal/height maps stay independent,
#   the detail layer mixes in tangent space, the generated maps are
#   reproducible from the project-owned logo, and the shipped art preset
#   exercises both paths on the cube atlas.

import json
import os
import subprocess
import sys
import tempfile
import unittest

from gfx_editor_sources import editor_source_text
from pathlib import Path

import numpy as np
from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
SHADER = ROOT / "resources/shader/standard.frag"
MODEL_H = ROOT / "src/renderer/gfx/model.h"
SCHEMA = ROOT / "src/renderer/gfx/schema.c"
CONSTANTS = ROOT / "src/renderer/gfx/constants.h"
SHADER_H = ROOT / "src/renderer/gfx/shader.h"
EDITOR = ROOT / "src/tools/gfx/gfx_editor.cpp"
PRESET = ROOT / "resources/tools/gx_logo_brushed_plate.json"
GEN = ROOT / "scripts/gen_gx_logo_maps.py"
HEIGHT = ROOT / "resources/texture/gx_logo_height.png"
NORMAL = ROOT / "resources/texture/gx_logo_normal.png"


class DetailMapContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shader = SHADER.read_text()
        cls.model_h = MODEL_H.read_text()
        cls.schema = SCHEMA.read_text()
        cls.constants = CONSTANTS.read_text()
        cls.shader_h = SHADER_H.read_text()
        cls.editor = editor_source_text()
        cls.preset = json.loads(PRESET.read_text())

    def test_shader_owns_independent_detail_layers(self):
        self.assertIn("uniform sampler2D detailNormalMap, detailHeightMap;",
                      self.shader)
        for name in ("hasDetailNormalMap", "detailNormalMapFactor",
                     "detailNormalMix", "detailNormalMapScale",
                     "detailNormalMapOffset", "hasDetailHeightMap",
                     "detailHeightMapFactor", "detailHeightMapScale",
                     "detailHeightMapOffset"):
            self.assertIn(name, self.shader)
        self.assertGreaterEqual(self.shader.count("hasDetailNormalMap == 1"), 2)
        self.assertIn("detail.xy * detailNormalMapFactor", self.shader)
        self.assertIn("mapNormal.z * detail.z", self.shader)
        self.assertEqual(self.shader.count("clamp(detailNormalMix, 0.0, 1.0)"), 2)
        self.assertIn("detail * detailHeightMapFactor", self.shader)
        #ai: each detail layer is usable on its own; the base layer is optional.
        self.assertIn("hasHeightMap == 0 && hasDetailHeightMap == 0",
                      self.shader)
        self.assertIn("(hasNormalMap == 1) || (hasDetailNormalMap == 1)",
                      self.shader)

    def test_model_params_schema_and_units(self):
        for field in ("injectedDetailNormalMapID", "injectedDetailHeightMapID",
                      "detailNormalMapFactor", "detailNormalMix",
                      "detailNormalMapScale", "detailNormalMapOffset",
                      "detailHeightMapFactor", "detailHeightMapScale",
                      "detailHeightMapOffset"):
            self.assertIn(field, self.model_h)
            self.assertIn(f'"{field}"', self.schema)
        self.assertIn("gX_GFX_TEXUNIT_DETAIL_NORMAL", self.constants)
        self.assertIn("gX_GFX_TEXUNIT_DETAIL_HEIGHT", self.constants)
        for field in ("hasDetailNormalMapLoc", "detailNormalMapLoc",
                      "detailHeightMapLoc", "hasDetailHeightMapLoc"):
            self.assertIn(field, self.shader_h)

    def test_editor_exposes_authoring_controls(self):
        self.assertIn("Detail maps (logo overlay)", self.editor)
        self.assertIn("Inject detail normal", self.editor)
        self.assertIn("Inject detail height", self.editor)
        self.assertIn("detail normal mix", self.editor)
        self.assertIn("Clear detail normal", self.editor)
        self.assertIn("Clear detail height", self.editor)

    def test_injected_flags_respect_authoring_toggle(self):
        model_c = (ROOT / "src/renderer/gfx/model.c").read_text()
        self.assertNotIn(
            "if (model->params.injectedNormalMapID >= 0)\n"
            "            model->params.hasNormalMap = 1;", model_c)
        self.assertNotIn(
            "if (model->params.injectedDetailNormalMapID >= 0)\n"
            "            model->params.hasDetailNormalMap = 1;", model_c)
        self.assertNotIn(
            "if (!model->params.hasNormalMap) "
            "model->params.hasNormalMap = true;", model_c)
        inject = self.editor.index("static gX_I0 gfx_model_inject_normal")
        body = self.editor[inject:self.editor.index(
            "static gX_I32 gfx_model_inject_detail_texture", inject)]
        self.assertIn("model->params.hasNormalMap = 1;", body)

    def test_logo_maps_match_the_generator(self):
        for path in (HEIGHT, NORMAL, GEN):
            self.assertTrue(path.is_file(), path)
        height = np.asarray(Image.open(HEIGHT).convert("L"))
        normal = np.asarray(Image.open(NORMAL).convert("RGB")).astype(np.float32)
        self.assertEqual(height.shape, (512, 512))
        self.assertEqual(normal.shape, (512, 512, 3))
        self.assertEqual(int(height.min()), 0)
        self.assertEqual(int(height.max()), 255)
        self.assertGreater(int((height > 16).sum()), 10000)
        #ai: the generator bakes OpenGL-style tangent normals; the flat body
        #    dominates, with real x/y variation only at the logo bevel.
        means = normal.mean(axis=(0, 1))
        self.assertLess(abs(means[0] - 127.5), 2.0)
        self.assertLess(abs(means[1] - 127.5), 2.0)
        self.assertGreater(means[2], 240.0)
        self.assertGreater(np.abs(normal[..., :2] - 127.5).max(), 90.0)
        with tempfile.TemporaryDirectory() as tmp:
            environment = dict(os.environ)
            environment["GX_LOGO_MAP_OUT"] = tmp
            subprocess.run([sys.executable, str(GEN)], cwd=ROOT,
                           env=environment, check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            self.assertEqual((Path(tmp) / HEIGHT.name).read_bytes(),
                             HEIGHT.read_bytes())
            self.assertEqual((Path(tmp) / NORMAL.name).read_bytes(),
                             NORMAL.read_bytes())

    def test_art_preset_uses_base_and_logo_layers(self):
        textures = self.preset["textures"]
        paths = [entry["path"] for entry in textures]
        self.assertIn("resources/texture/test/brushed_normal.png", paths)
        self.assertIn("resources/texture/test/brushed_height.png", paths)
        self.assertIn("resources/texture/gx_logo_normal.png", paths)
        self.assertIn("resources/texture/gx_logo_height.png", paths)
        for path in paths:
            self.assertTrue((ROOT / path).is_file(), path)
        model = self.preset["models"][0]
        self.assertEqual(model["path"], "resources/model/primitive/cube.glb")
        self.assertEqual(model["textureID"][0], paths.index(
            "resources/texture/test/brushed_height.png"))
        self.assertEqual(model["texturePurpose"][0], 6)
        params = model["params"]
        self.assertTrue(params["usePBR"])
        self.assertTrue(params["hasNormalMap"])
        self.assertTrue(params["hasHeightMap"])
        self.assertTrue(params["hasDetailNormalMap"])
        self.assertTrue(params["hasDetailHeightMap"])
        self.assertEqual(params["injectedNormalMapID"],
                         paths.index("resources/texture/test/brushed_normal.png"))
        self.assertEqual(params["injectedDetailNormalMapID"],
                         paths.index("resources/texture/gx_logo_normal.png"))
        self.assertEqual(params["injectedDetailHeightMapID"],
                         paths.index("resources/texture/gx_logo_height.png"))
        #ai: the cube's top-face atlas sub-rect is 0.625..0.875 x 0.5..0.75;
        #    scale 4 and offset (2.5, 2.0) map the whole logo onto that face.
        for prefix in ("detailNormalMap", "detailHeightMap"):
            self.assertEqual(params[prefix + "Scale"], [4.0, 4.0])
            self.assertEqual(params[prefix + "Offset"], [2.5, 2.0])


if __name__ == "__main__":
    unittest.main()
