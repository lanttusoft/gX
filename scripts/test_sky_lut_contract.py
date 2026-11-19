#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I086 sky LUT contract. A loaded LUT is not a produced LUT; consumers
#   must fail closed to an explicit flat fallback, and GFX water must use the
#   same unshifted yaw convention as the LUT producer.

import math
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
SSR_H = ROOT / "src/renderer/gfx/ssr.h"
DRAW_H = ROOT / "src/renderer/gfx/draw.h"
DRAW = ROOT / "src/renderer/gfx/draw.c"
PIPELINE = ROOT / "src/renderer/gfx/gfx_pipeline.c"
FOG = ROOT / "src/renderer/gfx/fog_volume.c"
SSR_FRAG = ROOT / "resources/shader/gfx_ssr.frag"
WATER_C = ROOT / "src/renderer/water.c"
WATER_H = ROOT / "src/renderer/water.h"
WATER_FRAG = ROOT / "resources/shader/water.frag"
UPDATE = ROOT / "src/renderer/gfx/update.c"
MAKEFILE = ROOT / "Makefile"


def gfx_water_u(direction):
    z, x = direction
    return (math.atan2(z, x) / (2.0 * math.pi)) % 1.0


def legacy_water_u(direction):
    z, x = direction
    return math.atan2(z, x) / (2.0 * math.pi) + 0.5


class SkyLutContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ssr_h = SSR_H.read_text()
        cls.draw_h = DRAW_H.read_text()
        cls.draw = DRAW.read_text()
        cls.pipeline = PIPELINE.read_text()
        cls.fog = FOG.read_text()
        cls.ssr_frag = SSR_FRAG.read_text()
        cls.water_c = WATER_C.read_text()
        cls.water_h = WATER_H.read_text()
        cls.water_frag = WATER_FRAG.read_text()
        cls.update = UPDATE.read_text()
        cls.makefile = MAKEFILE.read_text()

    def test_loaded_is_not_produced(self):
        self.assertIn("skyLutFrame", self.ssr_h)
        self.assertIn("gX_RendererGFX_Sky_LutFresh", self.draw_h)
        self.assertIn("gX_RendererGFX_Sky_LutFresh(gfx, 0)", self.draw)
        self.assertIn("gX_I1 gX_RendererGFX_Sky_DrawTo", self.draw)
        self.assertIn("skyProduced", self.pipeline)
        self.assertIn("gfx->ssr.skyLutFrame = skyProduced", self.pipeline)
        self.assertIn("gX_RendererGFX_Sky_LutFresh(gfx, 0)", self.fog)

    def test_ssr_shader_has_explicit_fallback(self):
        self.assertIn("uniform int hasSkyLut = 0;", self.ssr_frag)
        self.assertIn("skyLutFallback", self.ssr_frag)
        self.assertIn("if (hasSkyLut == 0) return skyLutFallback;",
                      self.ssr_frag)
        self.assertIn("hasSkyLutLoc", self.ssr_h)
        self.assertIn("skyLutFallbackLoc", self.ssr_h)
        self.assertIn("gfx->ssr.hasSkyLutLoc", self.draw)
        self.assertIn("gfx->ssr.skyLutFallbackLoc", self.draw)

    def test_water_uses_unshifted_gfx_yaw(self):
        self.assertIn("skyGfxLut", self.water_frag)
        self.assertIn("equirectSkyUV", self.water_frag)
        self.assertIn("if (skyGfxLut == 1)", self.water_frag)
        self.assertIn("u = fract(u);", self.water_frag)
        self.assertIn("shader_skyGfxLutLoc", self.water_h)
        self.assertIn("skyGfxLut = 1;", self.water_c)
        self.assertIn("gX_RendererGFX_Sky_LutFresh(water->gfxRef, 1)",
                      self.water_c)
        # +Z: GFX u=.25; the legacy panorama offset is a half-turn.
        gfx = gfx_water_u((1.0, 0.0))
        legacy = legacy_water_u((1.0, 0.0))
        self.assertAlmostEqual(gfx, 0.25)
        self.assertAlmostEqual(legacy, 0.75)
        self.assertNotAlmostEqual(gfx, legacy)

    def test_scene_switch_and_cache_locations(self):
        self.assertIn("gfx->ssr.skyLutFrame = 0;", self.update)
        self.assertIn('"hasSkyLut"', self.update)
        self.assertIn('"skyLutFallback"', self.update)

    def test_gate_is_wired(self):
        self.assertIn("test_sky_lut_contract.py", self.makefile)


if __name__ == "__main__":
    unittest.main()
