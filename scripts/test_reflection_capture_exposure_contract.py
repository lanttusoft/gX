#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for GX-I156 planar capture exposure ownership.
import unittest

import reflection_capture_exposure_check as check


ROOT = check.ROOT


class ReflectionCaptureExposureTests(unittest.TestCase):
    def test_opt_in_and_capture_scope(self):
        reflection = (ROOT / "src/renderer/gfx/reflection.h").read_text()
        self.assertIn("captureExposureEnabled", reflection)
        load = (ROOT / "src/renderer/gfx/load.c").read_text()
        self.assertIn("GX_T_REFLECTION_CAPTURE_EXPOSURE", load)
        self.assertIn("captureExposureEnabled", load)
        draw = (ROOT / "src/renderer/gfx/draw.c").read_text()
        self.assertIn("captureSavedExposure", draw)
        self.assertIn("gfx->state.exposure = 1.0f;", draw)
        self.assertIn("gfx->state.exposure = captureSavedExposure;", draw)
        self.assertIn("captureExposureLoc", draw)

    def test_ssr_planar_aux_compensation(self):
        ssr = (ROOT / "src/renderer/gfx/ssr.h").read_text()
        self.assertIn("captureExposureLoc", ssr)
        update = (ROOT / "src/renderer/gfx/update.c").read_text()
        self.assertIn('"captureExposure"', update)
        shader = (ROOT / "resources/shader/gfx_ssr.frag").read_text()
        self.assertIn("uniform float captureExposure = 1.0;", shader)
        self.assertIn("* captureExposure;", shader)

    def test_gate_fixture_and_ratios(self):
        document = check.fixture(
            __import__("json").loads(
                (ROOT / "resources/tools/gfx_editor.json").read_text()),
            0.5, True)
        self.assertTrue(document["state"]["ENABLE_PLANAR_REFLECTIONS"])
        self.assertFalse(document["state"]["ENABLE_SSR"])
        self.assertFalse(document["models"][1]["params"]
                         ["excludeFromPlanarCapture"])
        self.assertGreater(check.MIN_OFF_RATIO, check.MAX_ON_RATIO)
        self.assertLess(check.MAX_ON_FRACTION, 1.0)


if __name__ == "__main__":
    unittest.main()
