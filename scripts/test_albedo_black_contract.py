#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I112 C4 — zero albedo is authored black, not absence. The shader must
#   never substitute white from a zero color; the no-map witness uses the same
#   uniform branch the planar raw fill selects.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
SHADER = ROOT / "resources/shader/standard.frag"
MODEL = ROOT / "src/renderer/gfx/model.c"
TESTS = ROOT / "src/main_tests.c"
GATE = ROOT / "scripts/gfx_color_decode_check.py"
MAKEFILE = ROOT / "Makefile"
CONTRACT = ROOT / "docs/gfx_pipeline_contract.md"
API = ROOT / "docs/api_reference.md"


class AlbedoBlackContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shader = SHADER.read_text()
        cls.model = MODEL.read_text()
        cls.tests = TESTS.read_text()
        cls.gate = GATE.read_text()
        cls.makefile = MAKEFILE.read_text()
        cls.contract = CONTRACT.read_text()
        cls.api = API.read_text()

    def test_shader_does_not_infer_absence_from_zero(self):
        self.assertEqual(self.shader.count("vec3 baseAlbedo = albedoColor.rgb;"), 2)
        self.assertNotIn("length(baseAlbedo) < 0.001", self.shader)
        self.assertNotIn("baseAlbedo = vec3(1.0)", self.shader)
        self.assertIn("zero is a valid authored base color", self.shader)

    def test_no_map_witness_reaches_the_shader_branch(self):
        self.assertIn("gfx_model_force_no_albedo", self.model)
        self.assertIn("GX_T_NO_ALBEDO_MAP", self.model)
        self.assertIn("mapFlags &= ~(1 << gX_MATERIAL_MAP_ALBEDO)",
                      self.model)
        self.assertIn("gfx_model_force_no_albedo() ? 0", self.model)
        self.assertIn("GLTF_ALBEDO_BLACK", self.gate)
        self.assertIn("factor_black", self.gate)
        self.assertIn('"GX_NO_SHADER_CACHE": "1"', self.gate)

    def test_cpu_contract_covers_black_white_and_alpha(self):
        self.assertIn("gX_Tests_AlbedoBlackContract", self.tests)
        self.assertIn("gX_RendererGFX_AlbedoTint_Apply(black, 1.0f, white)",
                      self.tests)
        self.assertIn("gX_RendererGFX_AlbedoTint_Apply(white, 1.0f, black)",
                      self.tests)
        self.assertIn("result.a != 128", self.tests)
        self.assertIn("gX_Tests_AlbedoBlackContract()", self.tests)

    def test_wiring_and_docs_are_current(self):
        self.assertIn(
            "test_albedo_black_contract.py",
            self.makefile
            + (ROOT / "scripts" / "fixtures" / "check_fast_tests.txt").read_text())
        self.assertIn("valid black", self.contract)
        self.assertIn("AlbedoTint_Apply", self.api)


if __name__ == "__main__":
    unittest.main()
