#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I192 — water capture and sampler-unit source controls for the paired
#    color/depth blit, unit restore and always-assigned sampler policy.
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class WaterRefractionContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.water = (ROOT / "src/renderer/water.c").read_text()
        cls.check = (ROOT / "scripts/water_refraction_check.py").read_text()

    def test_capture_accepts_a_complete_split_blit(self):
        block = self.water[
            self.water.index("static gX_I0 water_refraction_capture"):
            self.water.index("//ai: measured blend eligibility")]
        for token in ("gX_RHI_BindReadFBO(Target->id)",
                      "gX_RHI_ReadBuffer(gX_RHI_COLOR_ATTACHMENT0)",
                      "gX_RHI_BindDrawFBO(Water->refractionCapture.id)",
                      "gX_RHI_FBO_IsComplete()",
                      "GX_WATER_REFRACTION_DEPTH_FAIL",
                      "Water->refractionValid = Complete && BlitOk"):
            self.assertIn(token, block)
        self.assertIn("WATER_REFRACTION_BLIT", block)

    def test_water_units_use_gl_enums_and_restore_every_unit(self):
        for token in ("gX_RHI_TEXTURE0 + (gX_U32)waterBindingUnits[i]",
                      "gX_RHI_TEXTURE_BINDING_CUBE_MAP",
                      "water_bindings_save", "water_bindings_restore",
                      "gX_RHI_ActiveTexture((gX_U32)state->active)"):
            self.assertIn(token, self.water)
        self.assertNotIn("gX_RHI_ActiveTexture((gX_U32)Active -",
                         self.water)

    def test_all_active_samplers_get_distinct_units(self):
        for token in ("skyCubeTex", "sky2DTex",
                      "gX_RHI_Tex_BindCubemapOnUnit(0, 7)",
                      "gX_RHI_Tex_BindOnUnit(0, 9)",
                      "gX_RHI_Tex_BindOnUnit(0, 1)",
                      "gX_RHI_Tex_BindOnUnit(0, gX_GFX_TEXUNIT_SCENE)",
                      "gX_RHI_Tex_BindOnUnit(0, gX_GFX_TEXUNIT_DEPTH)"):
            self.assertIn(token, self.water)
        self.assertIn("GX_WATER_REFRACTION_DEPTH_FAIL", self.check)
        self.assertIn("accepted == '0'", self.check)


if __name__ == "__main__":
    unittest.main()
