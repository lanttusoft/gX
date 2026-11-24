#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for G08 water sky-source freshness and fallback.
import unittest

import water_sky_freshness_check as check


ROOT = check.ROOT


class WaterSkyFreshnessTests(unittest.TestCase):
    def test_water_consumer_requires_fresh_sources(self):
        water = (ROOT / "src/renderer/water.c").read_text()
        self.assertIn("reflection.cubeUpdatedThisFrame", water)
        self.assertIn('skyRoute = "lut";', water)
        self.assertIn('skyRoute = "cube";', water)
        self.assertIn('skyRoute = "panorama";', water)
        self.assertIn("skyFallback = 1;", water)
        self.assertIn('getenv("GX_T_WATER_SKY_PANORAMA")', water)
        self.assertIn('getenv("GX_T_WATER_SKY_TRACE")', water)
        header = (ROOT / "src/renderer/water.h").read_text()
        self.assertIn("shader_skyFallbackLoc", header)
        self.assertIn("shader_skyFallbackColorLoc", header)

    def test_water_only_capture_and_stale_cube_skip(self):
        draw = (ROOT / "src/renderer/gfx/draw.c").read_text()
        self.assertIn("waterUsesCubeOuter", draw)
        self.assertIn('getenv("GX_T_CUBEMAP_SKIP_FROM")', draw)
        self.assertIn("|| gfx->state.ENABLE_SSR || waterUsesCubeOuter", draw)

    def test_water_shader_has_flat_fallback(self):
        shader = (ROOT / "resources/shader/water.frag").read_text()
        self.assertIn("uniform int        skyFallback;", shader)
        self.assertIn("uniform vec3       skyFallbackColor;", shader)
        self.assertGreaterEqual(shader.count("if (skyFallback == 1)"), 2)
        self.assertIn("skyRefl = skyFallbackColor;", shader)
        self.assertIn("skyAbove = skyFallbackColor;", shader)

    def test_fixture_isolates_water(self):
        data = check.document(False)
        self.assertTrue(data["state"]["ENABLE_WATER"])
        self.assertFalse(data["state"]["ENABLE_SSR"])
        self.assertFalse(data["state"]["ENABLE_REFLECTIONS"])
        self.assertTrue(data["state"]["ENABLE_PROCEDURAL_SKY"])
        self.assertEqual(data["camera"]["position"], [0, 2, -10])


if __name__ == "__main__":
    unittest.main()
