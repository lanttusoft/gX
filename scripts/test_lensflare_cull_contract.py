#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu
# This file is part of gX. See LICENSE.

#ai: GX-I136 — the shared sun projection must report raw UV and on-screen
#   visibility; lens flare culls an offscreen sun, while god rays keep their
#   explicit clamped edge-shaft policy.

from pathlib import Path
import unittest

import numpy as np

import optical_hdr_check


ROOT = Path(__file__).resolve().parents[1]
SUN_C = ROOT / "src/renderer/gfx/sun_uv.c"
SUN_H = ROOT / "src/renderer/gfx/sun_uv.h"
LENSFLARE = ROOT / "src/renderer/gfx/lensflare.c"
GODRAY = ROOT / "src/renderer/gfx/godray.c"
SHADER = ROOT / "resources/shader/gfx_lensflare.frag"
CHECK = ROOT / "scripts/optical_hdr_check.py"
MAKEFILE = ROOT / "Makefile"


class LensflareCullContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sun_c = SUN_C.read_text()
        cls.sun_h = SUN_H.read_text()
        cls.lensflare = LENSFLARE.read_text()
        cls.godray = GODRAY.read_text()
        cls.shader = SHADER.read_text()
        cls.check = CHECK.read_text()
        cls.makefile = MAKEFILE.read_text()

    def test_sun_projection_reports_raw_uv_and_on_screen(self):
        self.assertIn("outOnScreen", self.sun_h)
        self.assertIn("raw UV", self.sun_h)
        self.assertIn("gX_I1 *outOnScreen", self.sun_c)
        self.assertIn("uv.x >= 0.0f && uv.x <= 1.0f", self.sun_c)
        self.assertIn("uv.y >= 0.0f && uv.y <= 1.0f", self.sun_c)
        self.assertNotIn("if (uv.x < 0.0f) uv.x = 0.0f;", self.sun_c)
        self.assertNotIn("if (uv.y < 0.0f) uv.y = 0.0f;", self.sun_c)

    def test_lensflare_culls_and_godray_clamps(self):
        self.assertIn("sunOnScreen", self.lensflare)
        self.assertIn("if (sunBehind || !sunOnScreen)", self.lensflare)
        self.assertIn("LENSFLARE_CULL", self.lensflare)
        self.assertIn("GetSunScreenUV(gfx, &sunBehind, NULL)", self.godray)
        self.assertIn("if (sunUV.x < 0.0f) sunUV.x = 0.0f;", self.godray)
        self.assertIn("if (sunUV.y < 0.0f) sunUV.y = 0.0f;", self.godray)

    def test_live_gate_covers_offscreen_and_onscreen(self):
        for needle in ("LENSFLARE_SUN", "LENSFLARE_CULL",
                       "LENSFLARE_DEPTH_PROBE", "lensflare_offscreen_on",
                       "lensflare_onscreen", "lensflare_occluded_on",
                       "GX_T_SUNDIR"):
            self.assertIn(needle, self.check)

    def test_sky_occlusion_threshold_is_unchanged(self):
        #ai: GX-I200 — the zero-pixel flare was an under-floor fixture pose,
        #    not a threshold miss; pin the exact true-sky cutoff.
        self.assertIn("(d > 0.999) ? 1.0 : 0.0", self.shader)

    #ai: GX-I200 — a corner patch must not satisfy the localized flare witness.
    def test_flare_band_rejects_corner_patch(self):
        height, width = 120, 160
        off = np.zeros((height, width, 3), dtype=np.float32)
        on = off.copy()
        on[:, 72:88] = (90.0, 60.0, 30.0)
        good = optical_hdr_check.flare_region_metrics(
            np.abs(on - off).mean(axis=2), 0.5)
        self.assertGreater(good["band_fraction"], 0.6)
        bad = off.copy()
        bad[0:60, 0:40] = (60.0, 60.0, 60.0)
        corner = optical_hdr_check.flare_region_metrics(
            np.abs(on - bad).mean(axis=2), 0.5)
        self.assertLess(corner["band_fraction"], 0.6)
        self.assertGreater(corner["outside_mean"], 0.5)

    def test_gate_is_registered(self):
        self.assertIn("test_lensflare_cull_contract.py", self.makefile)


if __name__ == "__main__":
    unittest.main()
