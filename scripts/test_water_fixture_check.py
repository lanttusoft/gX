#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the live water fixture A/B metrics.
import unittest

import numpy as np

import water_fixture_check as check


class WaterFixtureTests(unittest.TestCase):
    def test_fixture_isolates_the_normal_map(self):
        document = check.fixture(check.RIPPLE, check.SCROLL, 1.0)
        water = document["water"]
        self.assertEqual(water["normalMapPath"], check.RIPPLE)
        self.assertEqual(water["normalMapScroll"], check.SCROLL)
        self.assertEqual(water["proceduralNormalStrength"], 0.0)
        self.assertEqual(water["automaticRipples"], False)
        self.assertEqual(water["waveCount"], 0)
        self.assertEqual(water["waveAmplitudes"], [0.0] * 6)
        self.assertTrue(document["state"]["ENABLE_WATER"])

    def test_compare_reports_change(self):
        first = np.zeros((4, 5, 3), dtype=np.float32)
        second = first.copy()
        second[0, 0] = (1.0, 0.0, 0.0)
        metrics = check.compare(first, second)
        self.assertEqual(metrics["max"], 1.0)
        self.assertEqual(metrics["changed"], 1)
        self.assertAlmostEqual(metrics["mean"], 1.0 / 60.0)

    def test_require_change_accepts_visible_delta(self):
        check.require_change("ok", {"max": 2.0, "mean": 0.1, "changed": 1200})

    def test_require_change_rejects_small_delta(self):
        with self.assertRaisesRegex(RuntimeError, "change too small"):
            check.require_change("small", {"max": 0.5, "mean": 0.0,
                                           "changed": 999})

    def test_require_exact_rejects_any_delta(self):
        check.require_exact("exact", {"max": 0.0, "mean": 0.0, "changed": 0})
        with self.assertRaisesRegex(RuntimeError, "not exact"):
            check.require_exact("drift", {"max": 1.0, "mean": 0.0,
                                          "changed": 1})


if __name__ == "__main__":
    unittest.main()
