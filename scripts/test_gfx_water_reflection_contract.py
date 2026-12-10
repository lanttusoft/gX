#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu
# This file is part of gX. See LICENSE.

#ai: GX-I200 — the water gate measures the mirrored object, not the SSR sky
#   route: a calm single-cube fixture with present/absent arms and a reflection
#   ROI below the cube body.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / "scripts/gfx_water_check.py"
SCENE = ROOT / "src/renderer/gfx/scene.c"
SHOWCASE = ROOT / "src/renderer/gfx/showcase.c"
MAKEFILE = ROOT / "Makefile"


class WaterReflectionContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gate = GATE.read_text()
        cls.scene = SCENE.read_text()
        cls.showcase = SHOWCASE.read_text()
        cls.makefile = MAKEFILE.read_text()

    def test_gate_uses_object_presence_pair(self):
        for needle in ("GX_T_WATER_FIXTURE", '"2"',
                       "GX_T_MODEL_UNLOAD_FRAME", "object-reflection",
                       "OBJECT_ROI", "open-left", "open-right", "sky-top"):
            self.assertIn(needle, self.gate)
        self.assertNotIn('"GX_T_SSR": str(ssr)', self.gate)
        self.assertNotIn("def capture(ssr)", self.gate)

    def test_fixture_is_calm_single_cube(self):
        for needle in ("waterFixture == 2",
                       "gfx->water.calmWater = 1",
                       "gfx->water.waveCount = 0",
                       "gfx->water.proceduralNormalStrength = 0.0f",
                       "gfx->state.ENABLE_PROCEDURAL_SKY = 0",
                       "m->params.emissiveFactor = 2.0f"):
            self.assertIn(needle, self.scene)
        self.assertIn("waterFixture[0] == '2'", self.showcase)
        self.assertIn("s_pitch = 0.0f", self.showcase)

    def test_gate_is_registered(self):
        self.assertIn("test_gfx_water_reflection_contract.py", self.makefile)
        self.assertIn("scripts/gfx_water_check.py", self.makefile)


if __name__ == "__main__":
    unittest.main()
