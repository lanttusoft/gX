#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I195 — contrast ROIs are logical pixels at 1024x768 and 125% UI scale.
import unittest
from pathlib import Path

import numpy as np

import gui_effect_contrast_check as gate


ROOT = Path(__file__).resolve().parents[1]


class ContrastGeometryContract(unittest.TestCase):
    def test_expected_capture_accepts_every_roi(self):
        image = np.zeros((gate.EXPECTED_HEIGHT, gate.EXPECTED_WIDTH, 3))
        gate.require_geometry(image, gate.CURSOR_ON_HINT)
        gate.require_geometry(image, gate.CURSOR_AWAY)

    def test_wrong_extent_is_rejected(self):
        with self.assertRaises(RuntimeError):
            gate.require_geometry(
                np.zeros((gate.EXPECTED_HEIGHT + 1, gate.EXPECTED_WIDTH, 3)),
                gate.CURSOR_ON_HINT)
        with self.assertRaises(RuntimeError):
            gate.require_geometry(
                np.zeros((gate.EXPECTED_HEIGHT, gate.EXPECTED_WIDTH + 1, 3)),
                gate.CURSOR_ON_HINT)

    def test_cursor_and_rois_are_in_bounds(self):
        image = np.zeros((gate.EXPECTED_HEIGHT, gate.EXPECTED_WIDTH, 3))
        with self.assertRaises(RuntimeError):
            gate.require_geometry(image, (gate.EXPECTED_WIDTH, 0))
        for name, (x0, y0, x1, y1) in gate.ROIS.items():
            self.assertLess(x0, x1, name)
            self.assertLess(y0, y1, name)
            self.assertLessEqual(x1, gate.EXPECTED_WIDTH, name)
            self.assertLessEqual(y1, gate.EXPECTED_HEIGHT, name)

    def test_capture_pins_size_and_ui_scale(self):
        source = (ROOT / "scripts/gui_effect_contrast_check.py").read_text()
        self.assertIn('"GX_UI_SCALE": "1.25"', source)
        self.assertIn("width=EXPECTED_WIDTH", source)
        self.assertIn("height=EXPECTED_HEIGHT", source)


if __name__ == "__main__":
    unittest.main()
