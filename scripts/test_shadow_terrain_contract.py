#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I174 — source contract for terrain's validated sun/CSM tuple and
#   marched-hit cascade selection.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
LIGHT = ROOT / "src/renderer/gfx/light.h"
DRAW = ROOT / "src/renderer/gfx/draw.c"
TERRAIN = ROOT / "src/renderer/gfx/terrain.c"
SHADER = ROOT / "resources/shader/gfx_terrain_depth.frag"
MAKEFILE = ROOT / "Makefile"
GATE = ROOT / "scripts/terrain_shadow_check.py"


class ShadowTerrainContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.light = LIGHT.read_text()
        cls.draw = DRAW.read_text()
        cls.terrain = TERRAIN.read_text()
        cls.shader = SHADER.read_text()
        cls.makefile = MAKEFILE.read_text()
        cls.gate = GATE.read_text()

    def test_sun_tuple(self):
        self.assertIn("gX_RendererGFX_ShadowSun", self.light)
        self.assertIn("gX_RendererGFX_Shadow_GetSun", self.light)
        self.assertIn("gX_RendererGFX_Shadow_GetSun", self.draw)
        self.assertIn("gX_RendererGFX_Shadow_FrameCurrent", self.draw)
        self.assertIn("gX_RHI_TEXTURE_2D", self.draw)

    def test_terrain_uses_tuple(self):
        self.assertIn("gX_RendererGFX_Shadow_GetSun", self.terrain)
        self.assertIn("TERRAIN_SHADOW", self.terrain)
        self.assertIn("sunShadow.cascades", self.terrain)
        self.assertIn("sunShadow.map0Tex", self.terrain)
        start = self.terrain.index("gX_RendererGFX_ShadowSun sunShadow")
        end = self.terrain.index("if (gfx->terrain.shNearLoc", start)
        body = self.terrain[start:end]
        self.assertNotIn("gfx->state.ENABLE_SHADOWS ? 1 : 0", body)
        #[ai: idea=GX-I366] terrain partial-prefix upload and zero-fill pins.
        for token in (
                "gfx_csm_upload_splits(",
                "gfx_csm_valid_far(",
                "gX_Matrix zero = {0};",
                "ci < 4; ci++",
                "TERRAIN_CSM",
                "gfx->terrain.shValidFarLoc"):
            self.assertIn(token, self.terrain)

    def test_hit_depth_selection(self):
        self.assertIn("float hitDepth", self.shader)
        self.assertIn("gl_FragDepth = hitDepth;", self.shader)
        self.assertIn("linearViewDist(hitDepth", self.shader)
        self.assertNotIn("linearViewDist(gl_FragCoord.z", self.shader)

    def test_mirror_scope_restores_depth_state(self):
        start = self.terrain.index(
            "gX_I0 gX_RendererGFX_Terrain_DrawMirror")
        end = self.terrain.index(
            "gX_I0 gX_RendererGFX_Terrain_PlanarStats", start)
        body = self.terrain[start:end]
        for token in (
                "gX_RHI_GetBooleanv(gX_RHI_DEPTH_TEST, &svDepthTest);",
                "gX_RHI_GetIntegerv(gX_RHI_DEPTH_FUNC, &svDepthFunc);",
                "gX_RHI_Depth_Func((gX_U32)svDepthFunc);",
                "if (svDepthTest) gX_RHI_Enable(gX_RHI_DEPTH_TEST);",
                "else gX_RHI_Disable(gX_RHI_DEPTH_TEST);"):
            self.assertIn(token, body)

    def test_gate_target(self):
        self.assertIn("terrain-shadow-check", self.makefile)
        self.assertIn("terrain_shadow_check.py", self.makefile)
        self.assertIn("GX_T_SHADOW_SKIP_SUN", self.gate)
        self.assertIn("GX_T_CSM_STORAGE", self.gate)
        self.assertIn("GX_T_SHADOW_FAIL_SUN_LAYER", self.gate)
        self.assertIn("TERRAIN_CSM", self.gate)
        self.assertIn("partial prefix uniform upload mismatch", self.gate)
        self.assertIn("GX_T_CSM_TRANSITION", self.gate)
        self.assertIn("transition stale VP not cleared", self.gate)
        self.assertIn("transition pre-state missing four-cascade VP3", self.gate)
        self.assertIn("nonfinite TERRAIN_CSM", self.gate)
        self.assertIn("vp2m0", self.terrain)
        self.assertIn("vp2m0", self.gate)


if __name__ == "__main__":
    unittest.main()
