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
                      "gX_RendererGFX_LightClusters_TileCount",
                      "1 + (extent - 1) / GX_CLUSTER_TILE",
                      "GX_CLUSTER_TILE", "GX_CLUSTER_GRID_SIDE"):
            self.assertIn(token, self.clusters_h)
        self.assertNotIn("(width + GX_CLUSTER_TILE - 1)", self.clusters_h)
        self.assertIn("gX_RendererGFX_LightClusters_TileCount(rw)", self.clusters_c)
        self.assertNotIn("(rw + GX_CLUSTER_TILE - 1)", self.clusters_c)
        self.assertIn("!gX_RendererGFX_LightClusters_Admit(rw, rh)",
                      self.clusters_c)
        self.assertIn("gfx->clusters.gridValid = 0;", self.clusters_c)
        self.assertIn("gfx->clusters.gridValid = 1;", self.clusters_c)
        self.assertIn("gfx->clusters.gridValid", self.shader_c)

    def test_point_shadow_slot_is_rejected_not_clamped(self):
        self.assertIn("gX_RendererGFX_PointShadow_SlotAdmit", self.light_h)
        self.assertIn("gX_RendererGFX_PointShadow_SlotAdmit(lightIdx)",
                      self.draw_c)
        self.assertIn("POINT_SHADOW: skip authored slot", self.draw_c)
        self.assertNotIn("lightIdx >= gX_GFX_MAX_POINT_SHADOW_LIGHTS",
                         self.draw_c)
        self.assertNotIn("lightIdx = gX_GFX_MAX_POINT_SHADOW_LIGHTS - 1",
                         self.draw_c)

    def test_native_cases_and_gate(self):
        for token in ("LIGHT_BOUNDS: PASS", "4097", "5120",
                      "gX_RendererGFX_PointShadow_SlotAdmit(64)"):
            self.assertIn(token, self.tests)
        for token in ("LIGHT_BOUNDS: PASS", "TEST_ONLY: 0 errors"):
            self.assertIn(token, self.check)
        self.assertIn("light-bounds-check", self.makefile)
        self.assertIn('script = "light_bounds_check.py"', self.gates)


    def test_cookie_ssbo_cluster_failure_safety(self):
        shader_c = (ROOT / "src/renderer/gfx/shader.c").read_text()
        common_h = (ROOT / "src/renderer/gfx/common.h").read_text()
        self.assertIn("cookieAtlasReady", common_h)
        for token in ("GX_T_COOKIE_STAGING_FAIL",
                      "COOKIE_ATLAS: bounded tile fallback cleared atlas",
                      "COOKIE_ATLAS: staging allocation failed; publication aborted",
                      "cookiesReady", "cookieFallback.id"):
            self.assertIn(token, shader_c)
        self.assertLess(
            shader_c.index('gX_RHI_Tex_Upload(gfx->common.cookieAtlasTex, gX_RHI_TEXTURE_2D, 0, 0, 0,'),
            shader_c.index('gfx->common.cookieAtlasReady = 1;'))
        self.assertIn("GX_T_LIGHT_SSBO_FAIL_FRAME", shader_c)
        self.assertIn("LIGHT_SSBO: allocation rejected", shader_c)
        self.assertIn("LIGHT_SSBO: storage update rejected", shader_c)
        self.assertIn("LIGHT_SSBO: storage recovered", shader_c)
        self.assertLess(
            shader_c.index("gfx->clusters.lightSsbo = rlLoadShaderBuffer("),
            shader_c.index("gX_Shader_SetValue_Int(shader->shader,shader->locations.lightsAmountLoc, (gX_I32)usedLightCount);", shader_c.index("#ifdef GX_COMPUTE")))
        self.assertIn("lightStorageReady && gfx->clusters.lightSsbo > 0", shader_c)
        for token in ("INT32_MAX", "gX_RendererGFX_LightClusters_TileCount"):
            self.assertIn(token, self.tests)

if __name__ == "__main__":
    unittest.main()
