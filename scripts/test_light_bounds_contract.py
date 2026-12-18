#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: L02/L03 lighting bounds contract. The fixed tile grid must reject
#   oversized views before writes, and shadow slots outside the shared
#   six-layer range must be skipped rather than clamped.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
CLUSTERS_H = ROOT / "src/renderer/gfx/clusters.h"
CLUSTERS_C = ROOT / "src/renderer/gfx/clusters.c"
SHADER_C = ROOT / "src/renderer/gfx/shader.c"
LIGHT_H = ROOT / "src/renderer/gfx/light.h"
DRAW_C = ROOT / "src/renderer/gfx/draw.c"
TESTS = ROOT / "src/main_tests.c"
CHECK = ROOT / "scripts/light_bounds_check.py"
MAKEFILE = ROOT / "Makefile"
GATES = ROOT / "gates.toml"


class LightBoundsContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.clusters_h = CLUSTERS_H.read_text()
        cls.clusters_c = CLUSTERS_C.read_text()
        cls.shader_c = SHADER_C.read_text()
        cls.light_h = LIGHT_H.read_text()
        cls.draw_c = DRAW_C.read_text()
        cls.tests = TESTS.read_text()
        cls.check = CHECK.read_text()
        cls.makefile = MAKEFILE.read_text()
        cls.gates = GATES.read_text()

    def test_tile_grid_has_dimension_admission(self):
        for token in ("gX_RendererGFX_LightClusters_Admit",
                      "GX_CLUSTER_TILE", "GX_CLUSTER_GRID_SIDE"):
            self.assertIn(token, self.clusters_h)
        self.assertIn("!gX_RendererGFX_LightClusters_Admit(rw, rh)",
                      self.clusters_c)
        self.assertIn("gfx->clusters.gridValid = 0;", self.clusters_c)
        self.assertIn("gfx->clusters.gridValid = 1;", self.clusters_c)
        self.assertIn("gfx->clusters.gridValid", self.shader_c)

    def test_point_shadow_slot_is_rejected_not_clamped(self):
        self.assertIn("gX_RendererGFX_PointShadow_SlotAdmit", self.light_h)
        self.assertIn("gX_RendererGFX_PointShadow_AdmitLights", self.light_h)
        self.assertIn("gX_RendererGFX_PointShadow_SlotAdmit(lightIdx)",
                      self.draw_c)
        self.assertIn("POINT_SHADOW: skip authored slot", self.draw_c)
        self.assertNotIn("lightIdx >= gX_GFX_MAX_POINT_SHADOW_LIGHTS",
                         self.draw_c)
        self.assertNotIn("lightIdx = gX_GFX_MAX_POINT_SHADOW_LIGHTS - 1",
                         self.draw_c)

    def test_native_cases_and_gate(self):
        for token in ("LIGHT_BOUNDS: PASS", "4097", "5120",
                      "layers 5/6/256",
                      "gX_RendererGFX_PointShadow_SlotAdmit(64)",
                      "gX_RendererGFX_PointShadow_AdmitLights(256) != 42"):
            self.assertIn(token, self.tests)
        for token in ("LIGHT_BOUNDS: PASS", "CAPABILITY_ADMISSION: PASS",
                      "TEST_ONLY: 0 errors"):
            self.assertIn(token, self.check)
        self.assertIn("light-bounds-check", self.makefile)
        self.assertIn('script = "light_bounds_check.py"', self.gates)

    def test_capability_admission_profiles_and_bindings(self):
        caps_h = (ROOT / "src/rhi/rhi_caps.h").read_text()
        caps_c = (ROOT / "src/rhi/rhi_caps.c").read_text()
        caps_enums = (ROOT / "src/rhi/rhi_enums.h").read_text()
        utils_h = (ROOT / "src/common/utils/shader.h").read_text()
        utils_c = (ROOT / "src/common/utils/shader.c").read_text()
        gfx_shader = (ROOT / "src/renderer/gfx/shader.c").read_text()
        wrapper_shader = (ROOT / "src/wrappers/shader.c").read_text()
        for token in ("maxFragmentTextureUnits", "maxVertexTextureUnits",
                      "maxBonePalette", "maxInstancePalette"):
            self.assertIn(token, caps_h)
        for token in ("maxFragmentTextureUnits", "maxVertexTextureUnits",
                      "maxBonePalette", "maxInstancePalette"):
            self.assertIn(token, caps_c)
        self.assertIn("gX_RHI_MAX_VERTEX_TEXTURE_IMAGE_UNITS", caps_enums)
        for token in ("gX_Shader_PaletteLimits",
                      "gX_RHI_CapsPaletteLimits",
                      "gX_Shader_MaxLevelForCaps",
                      "gX_Shader_AdmitSamplerInterface",
                      "gX_Shader_AdmitSamplerSlot"):
            self.assertIn(token, utils_h)
        self.assertIn("GX_SHADER_VERTEX_RESERVED_COMPONENTS 256u", caps_h)
        for token in ("effective >= 23u", "effective >= 19u",
                      "effective >= 12u", "highestUnit >= combined",
                      "288u", "3328u", "level > 5u"):
            self.assertNotIn(token, utils_h)
        for token in ("effective >= 23u", "effective >= 19u",
                      "effective >= 12u", "highestUnit >= combined"):
            self.assertIn(token, utils_c)
        self.assertIn("GX_SHADER_VERTEX_RESERVED_COMPONENTS 256u", caps_h)
        self.assertIn("gX_RHI_CapsPaletteLimits", caps_c)
        for token in ("288u", "3328u", "level > 5u"):
            self.assertIn(token, caps_c)
        self.assertIn("gX_Shader_MaxLevelForCaps(caps)", utils_c)
        self.assertIn("GX_SHADER_TYPE_COUNT", utils_c)
        for token in ("GX_BONE_PALETTE_SIZE %u",
                      "GX_INSTANCE_PALETTE_SIZE %u",
                      "GFX_SHADER_SAMPLER/BUDGET: rejected",
                      "gfx_shader_active_sampler_count"):
            self.assertIn(token, gfx_shader)
        self.assertIn("gX_Shader_AdmitSamplerSlot", utils_c)
        self.assertIn("gX_Shader_AdmitSamplerSlot", wrapper_shader)
        for path in ("resources/shader/standard.vert",
                     "resources/shader/gfx_depth.vert",
                     "resources/shader/gfx_pointdepth.vert"):
            text = (ROOT / path).read_text()
            self.assertIn("GX_BONE_PALETTE_SIZE", text)
            self.assertIn("uniform mat4 boneMatrices[GX_BONE_PALETTE_SIZE];",
                          text)
        self.assertIn("GX_INSTANCE_PALETTE_SIZE",
                      (ROOT / "resources/shader/standard.vert").read_text())
        model_c = (ROOT / "src/renderer/gfx/model.c").read_text()
        self.assertIn("maxBonePalette", model_c)
        self.assertIn("maxInstancePalette", model_c)
        for token in ("CAPABILITY_ADMISSION: PASS",
                      "gX_Shader_MaxLevelForCaps(&caps) != 3",
                      "gX_Shader_AdmitSamplerInterface(&caps, 1, 0, 31)",
                      "bones != 32 || instances != 16",
                      "bones != 64 || instances != 32",
                      "bones != 128 || instances != 64"):
            self.assertIn(token, self.tests)


if __name__ == "__main__":
    unittest.main()
