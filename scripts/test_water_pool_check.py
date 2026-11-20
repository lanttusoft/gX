#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the bounded shallow-pool gate: fixture,
#   CPU pool projection, masked comparisons, thresholds and source wiring.

import unittest

import numpy as np

import water_pool_check as check


class PoolFixtureTests(unittest.TestCase):
    def test_fixture_sets_pool_and_flat_water(self):
        document = check.fixture(6.0)
        water = document["water"]
        self.assertEqual(water["poolHalfSize"], 6.0)
        self.assertEqual(water["waveCount"], 0)
        self.assertEqual(water["automaticRipples"], False)
        self.assertEqual(water["rippleHeightScale"], 0.0)
        self.assertEqual(document["state"]["ENABLE_WATER"], True)
        self.assertEqual(document["state"]["ENABLE_SSR"], True)

    def test_fixture_can_disable_water(self):
        document = check.fixture(20.0, water=False)
        self.assertEqual(document["state"]["ENABLE_WATER"], False)

    def test_camera_matches_the_water_scene(self):
        camera = check.camera()
        self.assertEqual(camera["position"], [0, 3, -8])
        self.assertEqual(camera["fovy"], 45)


class PoolMaskTests(unittest.TestCase):
    def test_center_is_inside_and_corner_is_outside(self):
        camera = {
            "position": [0, 10, 0],
            "target": [0, 0, 0],
            "up": [0, 0, -1],
            "fovy": 90,
            "projection": 0,
        }
        mask = check.pool_mask((9, 9), 1.0, 0.0, camera)
        self.assertTrue(mask[4, 4])
        self.assertFalse(mask[0, 0])
        self.assertFalse(mask[8, 8])

    def test_larger_half_covers_more(self):
        camera = {
            "position": [0, 10, 0],
            "target": [0, 0, 0],
            "up": [0, 0, -1],
            "fovy": 90,
            "projection": 0,
        }
        small = check.pool_mask((51, 51), 1.0, 0.0, camera)
        large = check.pool_mask((51, 51), 4.0, 0.0, camera)
        self.assertGreater(int(large.sum()), int(small.sum()))
        self.assertTrue(np.all(large[small]))


class MetricTests(unittest.TestCase):
    def test_compare_masked_separates_inside_and_outside(self):
        first = np.zeros((4, 5, 3), dtype=np.float32)
        second = first.copy()
        second[0, 0] = (4.0, 0.0, 0.0)
        second[3, 4] = (4.0, 0.0, 0.0)
        mask = np.zeros((4, 5), dtype=bool)
        mask[3, 4] = True
        metrics = check.compare_masked(first, second, mask)
        self.assertEqual(metrics["changed_2"], 2)
        self.assertEqual(metrics["inside_changed"], 1)
        self.assertEqual(metrics["outside_changed"], 1)

    def test_require_exact(self):
        check.require_exact(
            "exact", {"max": 0.0, "changed_2": 0,
                      "inside_changed": 0, "outside_changed": 0})
        with self.assertRaisesRegex(RuntimeError, "not exact"):
            check.require_exact(
                "drift", {"max": 1.0, "changed_2": 1,
                          "inside_changed": 1, "outside_changed": 0})

    def test_require_stable_inside_ignores_outside_change(self):
        check.require_stable_inside(
            "core", {"max": 9.0, "changed_2": 10,
                     "inside_changed": 2, "outside_changed": 10})
        with self.assertRaisesRegex(RuntimeError, "beyond tolerance"):
            check.require_stable_inside(
                "core", {"max": 9.0, "changed_2": 10,
                         "inside_changed": check.CORE_CHANGED_MAX + 1,
                         "outside_changed": 9})

    def test_require_range(self):
        check.require_range("ok", 10, minimum=5, maximum=15)
        with self.assertRaisesRegex(RuntimeError, "too small"):
            check.require_range("small", 4, minimum=5)
        with self.assertRaisesRegex(RuntimeError, "too large"):
            check.require_range("large", 16, maximum=15)


class TraceTests(unittest.TestCase):
    def test_parse_trace(self):
        log = ("x\nWATER_RIPPLE_TRACE: count=4 heightScale=0.000 "
               "heightAbsSum=0.000000\n")
        trace = check.parse_trace(log)
        self.assertEqual(trace["count"], 4)
        self.assertEqual(trace["height_scale"], 0.0)

    def test_missing_trace_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "missing"):
            check.parse_trace("no trace here")


class SourceWiringTests(unittest.TestCase):
    def test_source_wiring(self):
        check.source_checks()


if __name__ == "__main__":
    unittest.main()
