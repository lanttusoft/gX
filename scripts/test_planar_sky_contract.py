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

    def test_gate_has_both_arms_and_a_repeat(self):
        self.assertIn("GX_PLANAR_VIEW", GATE)
        self.assertIn("GX_T_PLANAR_SKY_LEGACY", GATE)
        self.assertIn("exact_repeat", GATE)
        self.assertIn("MIN_EXACT_BLUE", GATE)
        self.assertIn("MIN_LEGACY_GREEN", GATE)
        self.assertIn("[gate.planar-sky]", MANIFEST)


if __name__ == "__main__":
    unittest.main()
