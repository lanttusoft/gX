#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I188 — pin the live bounded water-height query. The external
#    WaterHeight model's horizontal-offset inversion/12-iteration path is not
#    present in the shipped C function; this guard records the live behavior.
from math import sin
from pathlib import Path
import unittest

from test_color_units_contract import c_body, compact


ROOT = Path(__file__).resolve().parents[1]


def contains(x, z, half=20.0, center=(0.0, 0.0)):
    if half <= 0.0:
        return True
    return abs(x - center[0]) <= half and abs(z - center[1]) <= half


def live_height(x, z, t, waves, ripples=()):
    if not contains(x, z):
        return 0.0
    total = 0.0
    for direction, amplitude, frequency, speed in waves:
        theta = frequency * (direction[0] * x + direction[1] * z) + t * speed
        total += amplitude * sin(theta)
    for center, amplitude, radius, phase in ripples:
        dx, dz = x - center[0], z - center[1]
        distance = (dx * dx + dz * dz) ** 0.5
        if distance < radius:
            envelope = 1.0 - (distance / radius) ** 2
            total += amplitude * sin(distance * 3.0 - phase) * envelope
    return total


class WaterHeightContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.water = (ROOT / "src/renderer/water.c").read_text()
        cls.headers = (ROOT / "src/renderer/water.h").read_text()
        cls.makefile = (ROOT / "Makefile").read_text()

    def test_live_query_source(self):
        body = compact(c_body(self.water, "gX_RendererWater_GetHeight"))
        for token in (
                "if (!water || !water->loadingstate.loaded) return 0.0f;",
                "if (!gX_RendererWater_Contains(water, x, z)) return 0.0f;",
                "gX_F32 t = (gX_F32)maindata.timeElapsed;",
                "gX_F32v2 pos = {x, z};",
                "for (gX_I32 i = 0; i < water->waveCount && i < GX_WATER_MAX_WAVES; i++)",
                "gX_F32 theta = water->waveFrequencies[i] * (dir.x * pos.x + dir.y * pos.y)",
                "totalY += water->waveAmplitudes[i] * sinf(theta);",
                "if (dist < water->rippleRadius[i])",
                "gX_F32 envelope = 1.0f - r * r;",
                "gX_F32 wave = sinf(dist * 3.0f - water->ripplePhase[i]);",
                "totalY += water->rippleAmp[i] * water->rippleHeightScale * wave * envelope;"):
            self.assertIn(compact(token), body)
        self.assertNotIn("12", body)

    def test_bounded_contains(self):
        body = compact(self.water)
        for token in (
                "if (!water || water->poolHalfSize <= 0.0f) return 1;",
                "return fabsf(x - water->poolCenter.x) <= water->poolHalfSize",
                "&& fabsf(z - water->poolCenter.y) <= water->poolHalfSize;"):
            self.assertIn(compact(token), body)
        self.assertTrue(contains(20.0, 20.0))
        self.assertFalse(contains(20.01, 20.0))
        self.assertTrue(contains(100.0, 100.0, half=0.0))

    def test_live_height_known_values(self):
        waves = (((1.0, 0.0), 0.5, 0.25, 2.0),)
        self.assertAlmostEqual(live_height(2.0, 0.0, 1.0, waves),
                               0.5 * sin(0.5 + 2.0))
        self.assertEqual(live_height(30.0, 0.0, 1.0, waves), 0.0)
        ripple = (((0.0, 0.0), 0.25, 2.0, 0.0),)
        self.assertAlmostEqual(live_height(1.0, 0.0, 0.0, (), ripple),
                               0.25 * sin(3.0) * 0.75)

    def test_proof_model_gap_is_recorded(self):
        self.assertIn("GetHeight", self.headers)
        self.assertIn("WaterHeight", (ROOT /
            "docs/c_lean_correspondence_audit_2026-12.md").read_text())

    def test_guard_is_wired(self):
        self.assertIn("test_water_height_contract.py", self.makefile)


if __name__ == "__main__":
    unittest.main()
