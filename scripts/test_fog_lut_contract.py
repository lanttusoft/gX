#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I086 reflection fog LUT contract. The LUT must use the same equirect
#   pitch convention as sky_new.frag, and consumers may only sample a LUT
#   produced this frame or the immediately preceding frame.

import math
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
GEN = ROOT / "resources/shader/gfx_fog_vol_gen.frag"
SKY = ROOT / "resources/shader/sky_new.frag"
SSR_H = ROOT / "src/renderer/gfx/ssr.h"
FOG = ROOT / "src/renderer/gfx/fog_volume.c"
SHADER = ROOT / "src/renderer/gfx/shader.c"
DRAW = ROOT / "src/renderer/gfx/draw.c"
UPDATE = ROOT / "src/renderer/gfx/update.c"
MAKEFILE = ROOT / "Makefile"


def lut_fresh(current, produced):
    if produced == 0:
        return False
    if current < produced:
        return False
    return current - produced <= 1


class FogLutContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gen = GEN.read_text()
        cls.sky = SKY.read_text()
        cls.ssr_h = SSR_H.read_text()
        cls.fog = FOG.read_text()
        cls.shader = SHADER.read_text()
        cls.draw = DRAW.read_text()
        cls.update = UPDATE.read_text()
        cls.makefile = MAKEFILE.read_text()

    def test_lut_pitch_matches_sky_equirect(self):
        self.assertIn("float pitch = uv.y * 3.14159265;", self.gen)
        self.assertNotIn("vec2 equ = vec2(uv.x, 1.0 - uv.y);", self.gen)
        self.assertIn("vec2 equ = vec2(fragTexCoord.x, 1.0 - fragTexCoord.y);",
                      self.sky)
        self.assertIn("float pitch = equ.y * pi;", self.sky)

    def test_direction_mapping_is_asymmetric(self):
        frag_y = 0.75
        uv_y = 1.0 - frag_y
        sky_pitch = (1.0 - frag_y) * math.pi
        old_pitch = (1.0 - uv_y) * math.pi
        new_pitch = uv_y * math.pi
        self.assertAlmostEqual(new_pitch, sky_pitch)
        self.assertNotAlmostEqual(old_pitch, sky_pitch)
        self.assertGreater(math.cos(new_pitch), 0.0)
        self.assertLess(math.cos(old_pitch), 0.0)

    def test_lut_has_a_freshness_stamp(self):
        self.assertIn("fogLutFrame", self.ssr_h)
        self.assertIn("fogLutTexId", self.ssr_h)
        self.assertIn("gX_RendererGFX_FogVolume_LutFresh", self.fog)
        self.assertIn("gfx->ssr.fogLutFrame = maindata.frameCount;", self.fog)
        self.assertIn(
            "gfx->ssr.fogLutTexId = gfx->ssr.fogLut.wrapper.rt.texture.id",
            self.fog)
        self.assertIn("gX_RendererGFX_FogVolume_LutFresh(gfx)", self.shader)
        #ai: GX-I143 — SSR runs after the producer and requires the current
        #    generation; forward IBL keeps the age-one allowance.
        self.assertIn("gX_RendererGFX_FogVolume_LutCurrent(gfx)", self.draw)
        self.assertIn("gfx->ssr.fogLutFrame = 0;", self.update)
        self.assertIn("gfx->ssr.fogLutTexId = 0;", self.update)
        self.assertTrue(lut_fresh(10, 10))
        self.assertTrue(lut_fresh(10, 9))
        self.assertFalse(lut_fresh(10, 8))
        self.assertFalse(lut_fresh(10, 0))

    def test_gate_is_wired(self):
        self.assertIn("test_fog_lut_contract.py", self.makefile)


if __name__ == "__main__":
    unittest.main()
