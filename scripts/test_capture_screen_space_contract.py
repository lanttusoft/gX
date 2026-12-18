#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I176 C01 — display-free contract for capture screen-space isolation.
"""Pin the capture helper, planar/cubemap call sites and the gate arm."""

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
SHADER_C = (ROOT / "src/renderer/gfx/shader.c").read_text()
SHADER_H = (ROOT / "src/renderer/gfx/shader.h").read_text()
DRAW = (ROOT / "src/renderer/gfx/draw.c").read_text()
GATE = (ROOT / "scripts/capture_screen_space_check.py").read_text()
MANIFEST = (ROOT / "gates.toml").read_text()


class CaptureScreenSpaceContract(unittest.TestCase):
    def test_helper_owns_the_three_inputs(self):
        self.assertIn("gX_RendererGFX_Shader_SetCaptureScreenSpace", SHADER_H)
        self.assertIn("gX_RendererGFX_Shader_SetCaptureScreenSpace", SHADER_C)
        self.assertIn("enableSSAOLoc", SHADER_C)
        self.assertIn("enableContactLoc", SHADER_C)
        self.assertIn("clusteredEnabled", SHADER_C)
        self.assertIn("GX_T_CAPTURE_SCREEN_SPACE_TRACE", SHADER_C)

    def test_planar_and_cubemap_capture_paths_call_it(self):
        self.assertIn("gfx_capture_screen_space_legacy", DRAW)
        self.assertIn("GX_T_CAPTURE_SCREEN_SPACE_LEGACY", DRAW)
        self.assertGreaterEqual(DRAW.count(
            "gX_RendererGFX_Shader_SetCaptureScreenSpace(gfx,"), 1)
        self.assertGreaterEqual(DRAW.count(
            "gX_RendererGFX_Shader_SetCaptureScreenSpace(cgfx,"), 1)
        self.assertIn("gX_RendererGFX_Shader_SetCaptureScreenSpace(gfx, 1)",
                      DRAW)
        self.assertIn("gX_RendererGFX_Shader_SetCaptureScreenSpace(cgfx, 1)",
                      DRAW)

    def test_gate_has_main_delta_and_trace(self):
        self.assertIn("GX_T_CAPTURE_SCREEN_SPACE_TRACE", GATE)
        self.assertIn("main_delta", GATE)
        self.assertIn("planar_delta", GATE)
        self.assertIn("GX_T_CAPTURE_SCREEN_SPACE_LEGACY", GATE)
        self.assertIn("[gate.capture-screen-space]", MANIFEST)

    #ai: GX-I215 — current-frame shadow uniforms and cache reuse witness.
    def test_reflection_capture_shadow_publication_witness(self):
        for token in ("GX_T_SHADOW_UNIFORM_TRACE", "GX_T_CUBEMAP_REUSE_TRACE",
                      "GX_T_SHADOW_SKIP_SUN", "GX_T_SHADOW_SKIP_POINT",
                      "GX_CUBEMAP_HDR_PREFIX", "GX_RT_VIEW", "shadow_capture_witness",
                      "SHADOW_UNIFORMS", "CUBEMAP_CACHE", "point_far0",
                      "planar_pixels", "cube_pixels"):
            self.assertIn(token, GATE)
        self.assertIn("Pass_Run_Shadow", (ROOT / "src/renderer/gfx/gfx_pipeline.c").read_text())
        self.assertIn("gX_RendererGFX_Shader_UploadWorldShadows(&gfx->shader, gfx);",
                      (ROOT / "src/renderer/gfx/gfx_pipeline.c").read_text())
        for token in ("GX_T_SHADOW_UNIFORM_TRACE", "SHADOW_UNIFORMS: frame=",
                      "stamps_sun=", "stamps_point=", "pointFar0="):
            self.assertIn(token, SHADER_C)
        for token in ("sunCurrent ? 1u : 0u", "shadowState.pointFrame[li]",
                      "gfx_cube_cache_signature"):
            self.assertIn(token, DRAW)
        self.assertIn("GX_T_CSM_DEPTH_DUMP", DRAW)


if __name__ == "__main__":
    unittest.main()
