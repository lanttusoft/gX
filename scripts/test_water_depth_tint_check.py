#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the depth-tint gate: fixture, luma/delta
#   metrics, exact fallbacks, thresholds and source wiring.

import unittest

import numpy as np

import water_depth_tint_check as check


class FixtureTests(unittest.TestCase):
    def test_fixture_sets_flat_water_and_depth_controls(self):
        document = check.fixture(-4.0, enabled=True, density=0.5)
        water = document["water"]
        self.assertEqual(water["depthTintEnabled"], True)
        self.assertEqual(water["depthDensity"], 0.5)
        self.assertEqual(water["sceneRefractionEnabled"], True)
        self.assertEqual(water["waveCount"], 0)
        self.assertEqual(water["automaticRipples"], False)
        self.assertEqual(water["poolHalfSize"], 20.0)
        self.assertEqual(document["models"][0]["params"]["pos"][1], -4.0)

    def test_fixture_can_disable_depth_tint(self):
        document = check.fixture(-0.5, enabled=False)
        self.assertEqual(document["water"]["depthTintEnabled"], False)


class MetricTests(unittest.TestCase):
    def test_luma_and_masked_change(self):
        first = np.zeros((4, 5, 3), dtype=np.float32)
        second = first.copy()
        second[0, 0] = (4.0, 0.0, 0.0)
        second[3, 4] = (4.0, 4.0, 4.0)
        mask = np.zeros((4, 5), dtype=bool)
        mask[3, 4] = True
        self.assertAlmostEqual(check.mean_luma(second, mask), 4.0)
        self.assertEqual(check.changed(first, second, mask), 1)
        self.assertAlmostEqual(check.mean_delta(second, first, mask), 4.0)

    def test_require_range(self):
        check.require_range("ok", 10, minimum=5, maximum=15)
        with self.assertRaisesRegex(RuntimeError, "too small"):
            check.require_range("small", 4, minimum=5)
        with self.assertRaisesRegex(RuntimeError, "too large"):
            check.require_range("large", 16, maximum=15)

    def test_require_exact(self):
        first = np.zeros((2, 2, 3), dtype=np.float32)
        check.require_exact("exact", first, first.copy())
        second = first.copy()
        second[0, 0, 0] = 1.0
        with self.assertRaisesRegex(RuntimeError, "not exact"):
            check.require_exact("drift", first, second)


class SourceWiringTests(unittest.TestCase):
    def test_source_wiring(self):
        check.source_checks()


if __name__ == "__main__":
    unittest.main()
