#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the GX-I104 witness: ROI/green metrics and the
#   scene/gate wiring. The GPU witness is offscreen_reflection_check.py.

from pathlib import Path
import unittest

import numpy as np

import offscreen_reflection_check as check


ROOT = Path(__file__).resolve().parents[1]


class MetricTests(unittest.TestCase):
    def test_green_mask_requires_green_dominance(self):
        image = np.array([[[10, 255, 10], [200, 200, 200], [10, 80, 200]]],
                         dtype=np.int16)
        mask = check.green_mask(image)
        self.assertEqual(int(mask.sum()), 1)
        self.assertTrue(bool(mask[0, 0]))
        self.assertFalse(bool(mask[0, 1]))
        self.assertFalse(bool(mask[0, 2]))

    def test_compare_handles_images_and_flat_pixels(self):
        first = np.zeros((2, 2, 3), dtype=np.int16)
        second = first.copy()
        second[0, 0, 0] = 5
        metrics = check.compare(first, second)
        self.assertEqual(metrics["max"], 5)
        self.assertEqual(metrics["changed_2"], 1)
        flat = check.compare(first.reshape(-1, 3), second.reshape(-1, 3))
        self.assertEqual(flat["changed_2"], 1)

    def test_roi_is_inside_the_frame(self):
        y0, y1, x0, x1 = check.roi_bounds((100, 200, 3))
        self.assertEqual((y0, y1, x0, x1), (20, 80, 60, 140))
        image = np.zeros((100, 200, 3), dtype=np.int16)
        self.assertEqual(check.roi(image).shape, (60, 80, 3))
        self.assertEqual(check.outside_roi(image).shape, (100 * 200 - 60 * 80, 3))


class WiringTests(unittest.TestCase):
    def test_fixture_and_arms_are_wired(self):
        main_h = (ROOT / "src/main.h").read_text()
        parse = (ROOT / "src/main_parse.c").read_text()
        scene = (ROOT / "src/renderer/gfx/scene.c").read_text()
        showcase = (ROOT / "src/renderer/gfx/showcase.c").read_text()
        update = (ROOT / "src/renderer/gfx/update.c").read_text()
        script = (ROOT / "scripts/offscreen_reflection_check.py").read_text()
        makefile = (ROOT / "Makefile").read_text()
        gates = (ROOT / "gates.toml").read_text()
        summary = (ROOT / "scripts/audit_summary.py").read_text()

        self.assertIn("showcaseOffscreen", main_h)
        self.assertIn('"showcase-offscreen"', parse)
        self.assertIn("arguments.showcaseOffscreen = true;", parse)
        self.assertIn("if (arguments.showcaseOffscreen)", scene)
        self.assertIn("GX_OFFSCREEN_HIDE", scene)
        self.assertIn("OFFSCREEN:", scene)
        self.assertIn("arguments.showcaseOffscreen", showcase)
        self.assertIn("arguments.showcaseOffscreen", update)
        self.assertIn("GX_T_SSRENV", script)
        self.assertIn("GX_PROBE_BOX_CORRECT", script)
        self.assertIn("CUBE_ARM", script)
        self.assertIn("SSR_ARM", script)
        self.assertIn("offscreen-reflection-check", makefile)
        self.assertIn("[gate.offscreen-reflection]", gates)
        #ai: GX-I169 — gate names live in the manifest; the summary must load it
        #    instead of keeping a second hardcoded gate list.
        self.assertIn("gate_manifest.load", summary)


if __name__ == "__main__":
    unittest.main()
