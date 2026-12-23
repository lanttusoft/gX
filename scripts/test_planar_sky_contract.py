#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I173 — display-free contract for the planar RT sky camera choice.
"""Pin the mirrored-camera sky path and its main-camera control."""

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
DRAW = (ROOT / "src" / "renderer" / "gfx" / "draw.c").read_text()
PIPELINE = (ROOT / "src" / "renderer" / "gfx" / "gfx_pipeline.c").read_text()
SHOWCASE = (ROOT / "src" / "renderer" / "gfx" / "showcase.c").read_text()
GATE = (ROOT / "scripts" / "planar_sky_check.py").read_text()
MANIFEST = (ROOT / "gates.toml").read_text()


class PlanarSkyContract(unittest.TestCase):
    def test_mirrored_camera_owns_the_planar_sky(self):
        self.assertIn("gfx_sky_draw_to_camera", DRAW)
        self.assertIn("GX_T_PLANAR_SKY_LEGACY", DRAW)
        self.assertIn("skyCam", DRAW)
        self.assertIn("&mirrorCam", DRAW)
        self.assertNotIn("gX_RendererGFX_Sky_DrawTo(gfx, *planeRT, 0)",
                         DRAW)

    def test_public_sky_draw_keeps_the_main_camera(self):
        self.assertIn(
            "gfx_sky_draw_to_camera(gfx, target, equirect,", DRAW)
        self.assertIn("&camera.render3D", DRAW)

    def test_diagnostic_uses_a_current_capture_and_own_extent(self):
        self.assertIn("gX_RendererGFX_Planar_GetCapture", PIPELINE)
        self.assertIn("GX_T_PLANAR_VIEW_TRACE", PIPELINE)
        self.assertIn("planarView.width", PIPELINE)
        self.assertIn("planarView.height", PIPELINE)
        self.assertIn("planarValid ? 1 : 0", PIPELINE)
        self.assertNotIn(
            "gX_RHI_Blit(gfx->reflection.planar.wrapper.rt.id", PIPELINE)

    def test_gate_has_both_arms_and_a_repeat(self):
        self.assertIn("GX_PLANAR_VIEW", GATE)
        self.assertIn("GX_T_PLANAR_SKY_LEGACY", GATE)
        self.assertIn("exact_repeat", GATE)
        self.assertIn("MIN_EXACT_BLUE", GATE)
        self.assertIn("MIN_LEGACY_GREEN", GATE)
        self.assertIn("repeat=pixelwise", GATE)
        self.assertIn("GX_T_PLANAR_CAPTURE_FAIL", GATE)
        self.assertIn("GX_T_PLANAR_SKY_DRAW_REJECT", GATE)
        self.assertIn("fail_sky", GATE)
        self.assertIn("sky_reject_view", GATE)
        self.assertIn("assert_stale", GATE)
        self.assertIn("GX_T_PLANAR_SKY_DRAW_REJECT", DRAW)
        self.assertIn("gfx_planar_sky_reject_frame", DRAW)
        self.assertIn("gX_I1 skyAccepted = gfx_sky_draw_to_camera", DRAW)
        self.assertIn("ENABLE_PROCEDURAL_SKY && !skyAccepted", DRAW)
        self.assertIn("sky_reject=fallback", GATE)
        self.assertIn("[gate.planar-sky]", MANIFEST)

    def test_rolled_odd_aspect_oracle_is_gated(self):
        self.assertIn("GX_CAM_ROLL", SHOWCASE)
        self.assertIn("GX_CAM_ROLL", GATE)
        self.assertIn("rolled_check", GATE)
        self.assertIn("ORACLEDUMP", GATE)
        self.assertIn("PLANAR_DEPTH_STATS", GATE)
        self.assertIn("markerError", GATE)
        self.assertIn("ghost_left", GATE)
        self.assertIn("ROLL_WIDTH = 961", GATE)
        self.assertIn("repeat=pixelwise stale=fallback", GATE)


if __name__ == "__main__":
    unittest.main()
