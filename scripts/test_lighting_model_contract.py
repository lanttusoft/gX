#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu
# This file is part of gX. See LICENSE.

#ai: display-free source contract for GX-I126. The authored enum is ordered
#   Unlit..PBR, -1 is the legacy resolver, and one shader dispatch owns the
#   five branches.

from pathlib import Path
import unittest

from gfx_editor_sources import editor_source_text


ROOT = Path(__file__).resolve().parents[1]
MODEL_H = ROOT / "src/renderer/gfx/model.h"
SCHEMA = ROOT / "src/renderer/gfx/schema.c"
MODEL_C = ROOT / "src/renderer/gfx/model.c"
FRAG = ROOT / "resources/shader/standard.frag"
VERT = ROOT / "resources/shader/standard.vert"
EDITOR = ROOT / "src/tools/gfx/gfx_editor.cpp"
TESTS = ROOT / "src/main_tests.c"


class LightingModelContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model_h = MODEL_H.read_text()
        cls.schema = SCHEMA.read_text()
        cls.model_c = MODEL_C.read_text()
        cls.frag = FRAG.read_text()
        cls.vert = VERT.read_text()
        cls.editor = editor_source_text()
        cls.tests = TESTS.read_text()

    def test_enum_is_canonical_and_has_unset(self):
        for token in (
                "gX_LIGHTING_MODEL_UNSET = -1",
                "gX_LIGHTING_MODEL_UNLIT = 0",
                "gX_LIGHTING_MODEL_FLAT = 1",
                "gX_LIGHTING_MODEL_GOURAUD = 2",
                "gX_LIGHTING_MODEL_PHONG = 3",
                "gX_LIGHTING_MODEL_PBR = 4"):
            self.assertIn(token, self.model_h)
        self.assertIn("gX_I32  lightingModel;", self.model_h)
        self.assertIn("gX_RendererGFX_LightingModel_String", self.model_h)

    def test_preset_default_is_legacy_not_unlit(self):
        self.assertIn('GX_SCHEMA_I32_DEF("lightingModel"', self.schema)
        self.assertIn("lightingModel, -1", self.schema)
        self.assertIn("model->params.lightingModel = gX_LIGHTING_MODEL_UNSET;",
                      self.model_c)

    def test_legacy_resolver_keeps_old_precedence(self):
        start = self.model_c.index("gX_RendererGFX_Model_LightingModel")
        end = self.model_c.index("\n}\n", start) + 3
        body = self.model_c[start:end]
        for token in ("ENABLE_GOURAUD", "usePBR", "shaderQuality",
                      "ENABLE_PHONG", "ENABLE_FLAT",
                      "gX_LIGHTING_MODEL_UNSET"):
            self.assertIn(token, body)
        self.assertIn("authored > gX_LIGHTING_MODEL_PBR", body)

    def test_shader_has_one_dispatch_and_all_five_branches(self):
        self.assertIn("uniform int lightingModel = -1;", self.frag)
        self.assertIn("uniform int lightingModel = -1;", self.vert)
        for value in (0, 1, 2, 3, 4):
            self.assertIn(f"lightingModel == {value}", self.frag)
        self.assertIn("vec3 gX_FaceNormal()", self.frag)
        self.assertIn("lightingModel == 1) return gX_FaceNormal();", self.frag)
        self.assertIn("if (lightingModel == 2) {", self.vert)

    def test_unlit_skips_lighting_receivers(self):
        self.assertIn("if (lightingModel != 0)\n        color.rgb += "
                      "gX_LightmapContribution", self.frag)
        self.assertIn(
            "if (lightingModel != 0 && enableRefraction == 1)", self.frag)
        self.assertIn(
            "if (lightingModel != 0\n        && (enableReflections == 1", self.frag)
        self.assertIn("if (lightingModel != 0) {\n        float ssaoGate",
                      self.frag)
        self.assertIn("float ssrOutputAlpha = (lightingModel == 0)", self.frag)
        self.assertIn("if (lightingModel != 4) {", self.frag)

    def test_legacy_alias_and_editor_selector(self):
        self.assertIn('GX_SCHEMA_BOOL("usePBR"', self.schema)
        self.assertIn('"Legacy (scene)", "Unlit", "Flat", "Gouraud", "Phong", "PBR"',
                      self.editor)
        self.assertIn("PBR renders as Phong at Low quality.", self.editor)
        self.assertIn("Legacy alias: usePBR=%d", self.editor)

    def test_native_resolver_witness_exists(self):
        self.assertIn("gX_Tests_LightingModel", self.tests)
        self.assertIn("gX_Tests_LightingModel();", self.tests)


if __name__ == "__main__":
    unittest.main()
