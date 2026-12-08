#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I195 — the primitive gate measures scene visibility, not a whole
#   frame diluted by unchanged panels.
import unittest
from pathlib import Path

import numpy as np

import gfx_primitive_check as gate


ROOT = Path(__file__).resolve().parents[1]


class PrimitiveVisibilityContract(unittest.TestCase):
    def test_noop_fails(self):
        image = np.zeros((64, 64, 3), dtype=np.float32)
        metrics = gate.visibility_metrics(image, image)
        self.assertEqual(metrics["changed"], 0.0)
        self.assertEqual(metrics["max"], 0.0)
        with self.assertRaises(RuntimeError):
            gate.require_visible(metrics)

    def test_visible_patch_passes(self):
        baseline = np.zeros((100, 100, 3), dtype=np.float32)
        frame = baseline.copy()
        frame[0:8, 0:10] = 40.0
        metrics = gate.visibility_metrics(baseline, frame)
        self.assertAlmostEqual(metrics["changed"], 0.008)
        self.assertEqual(metrics["max"], 40.0)
        gate.require_visible(metrics)

    def test_sub_visible_patch_fails(self):
        baseline = np.zeros((100, 100, 3), dtype=np.float32)
        frame = np.full((100, 100, 3), 5.0, dtype=np.float32)
        metrics = gate.visibility_metrics(baseline, frame)
        self.assertEqual(metrics["changed"], 0.0)
        with self.assertRaises(RuntimeError):
            gate.require_visible(metrics)

    def test_capture_pins_the_scene_stage(self):
        source = (ROOT / "scripts" / "gfx_primitive_check.py").read_text()
        self.assertIn('"GX_EDITOR_FOCUS_VIEWPORT": "1"', source)
        self.assertIn('"GX_GFX_PANEL_FOOTER": "0"', source)


if __name__ == "__main__":
    unittest.main()
