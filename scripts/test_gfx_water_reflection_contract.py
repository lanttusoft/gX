#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu
# This file is part of gX. See LICENSE.

#ai: GX-I200 — the water gate measures the mirrored object, not the SSR sky
#   route: a calm single-cube fixture with present/absent arms, a body/ROI
#   attenuation check, a cube-route trace and a behavior-level body-paste
#   negative.

from pathlib import Path
import unittest

import numpy as np

import gfx_water_check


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
                       "OBJECT_ROI", "BODY_ROI", "evaluate_frames",
                       "WATER_SKY", "MODEL_UNLOAD", "WATER_FIXTURE",
                       "open-left", "open-right", "sky-top"):
            self.assertIn(needle, self.gate)
        self.assertNotIn('"GX_T_SSR": str(ssr)', self.gate)
        self.assertNotIn("def capture(ssr)", self.gate)

    def test_fixture_is_calm_single_cube(self):
        for needle in ("waterFixture == 2",
                       "gfx->water.calmWater = 1",
                       "gfx->water.waveCount = 0",
                       "gfx->water.proceduralNormalStrength = 0.0f",
                       "gfx->state.ENABLE_PROCEDURAL_SKY = 0",
                       "m->params.emissiveFactor = 2.0f",
                       "WATER_FIXTURE: models="):
            self.assertIn(needle, self.scene)
        self.assertIn("waterFixtureId == 2", self.showcase)
        self.assertIn("s_pitch = 0.0f", self.showcase)

    #ai: GX-I200 — a pasted body crop in the absent arm must fail the gate.
    def test_reflection_verdict_rejects_body_paste(self):
        height, width = 768, 1024
        absent = np.zeros((height, width, 3), dtype=np.float32)
        absent[..., 1] = 6.0
        absent[..., 2] = 11.0
        present = absent.copy()
        body = (slice(160, 340), slice(350, 660))
        roi = (slice(460, 640), slice(350, 660))
        present[body] = (220.0, 120.0, 60.0)
        present[roi] = (110.0, 50.0, 25.0)
        _, _, _, _, errors = gfx_water_check.evaluate_frames(present, absent)
        self.assertEqual(errors, [])
        bad = absent.copy()
        bad[roi] = present[body]
        _, _, _, _, errors = gfx_water_check.evaluate_frames(present, bad)
        self.assertTrue(any("bright reflection ROI" in item
                            for item in errors), errors)

    def test_last_route_uses_last_water_sky(self):
        log = ("WATER_SKY: frame=1 route=panorama\n"
               "WATER_SKY: frame=2 route=cube\n")
        self.assertEqual(gfx_water_check.last_route(log), "cube")
        self.assertIsNone(gfx_water_check.last_route("no trace"))

    def test_gate_is_registered(self):
        self.assertIn("test_gfx_water_reflection_contract.py", self.makefile)
        self.assertIn("scripts/gfx_water_check.py", self.makefile)


if __name__ == "__main__":
    unittest.main()
