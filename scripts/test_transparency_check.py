#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: synthetic controls for the transparency center-sample and color checks.
import unittest

import numpy as np

import transparency_check as check


class TransparencyTests(unittest.TestCase):
    def test_center_sample_averages_eight_by_eight(self):
        image = np.zeros((100, 100, 3), dtype=np.float32)
        image[46:54, 46:54] = 10.0
        value = check.center_rgb(image)
        self.assertAlmostEqual(float(value[0]), 10.0)

    def test_check_color_accepts_valid(self):
        check.check_color("ok", (80.0, 20.0, 0.0),
                          lambda r, g, b: r > 40 and g < 30 and b < 5)

    def test_check_color_rejects_invalid(self):
        with self.assertRaises(RuntimeError):
            check.check_color("bad", (80.0, 40.0, 0.0),
                              lambda r, g, b: r > 40 and g < 30 and b < 5)


if __name__ == "__main__":
    unittest.main()
