#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for shallow-pool footstep ripple metrics.
import unittest

import numpy as np

import water_footstep_check as check


class WaterFootstepTests(unittest.TestCase):
    def test_fixture_forces_flat_normal_detail(self):
        document = check.fixture(0.0)
        water = document["water"]
        self.assertEqual(water["waveCount"], 0)
        self.assertEqual(water["automaticRipples"], False)
        self.assertEqual(water["rippleHeightScale"], 0.0)
        self.assertEqual(water["proceduralNormalStrength"], 0.0)
        self.assertEqual(water["normalMapPath"], "")

    def test_parse_trace(self):
        log = "x\nWATER_RIPPLE_TRACE: count=3 heightScale=0.000 heightAbsSum=0.000000\n"
        trace = check.parse_trace(log)
        self.assertEqual(trace["count"], 3)
        self.assertEqual(trace["height_scale"], 0.0)
        self.assertLess(trace["height_abs_sum"], 1e-7)

    def test_compare_counts_visible_change(self):
        first = np.zeros((4, 5, 3), dtype=np.float32)
        second = first.copy()
        second[0, 0] = (4.0, 0.0, 0.0)
        metrics = check.compare(first, second)
        self.assertEqual(metrics["max"], 4.0)
        self.assertEqual(metrics["changed_2"], 1)

    def test_change_and_exact_contracts(self):
        check.require_change("ok", {"max": 3.0, "mean": 0.1, "changed_2": 1000}, 1000)
        with self.assertRaisesRegex(RuntimeError, "too small"):
            check.require_change("small", {"max": 0.5, "mean": 0.0,
                                           "changed_2": 999}, 1000)
        check.require_exact("exact", {"max": 0.0, "mean": 0.0, "changed_2": 0})
        with self.assertRaisesRegex(RuntimeError, "not exact"):
            check.require_exact("drift", {"max": 1.0, "mean": 0.0,
                                          "changed_2": 1})

    def test_trace_contracts(self):
        check.require_flat_trace({"count": 3, "height_scale": 0.0,
                                  "height_abs_sum": 0.0})
        with self.assertRaisesRegex(RuntimeError, "not flat"):
            check.require_flat_trace({"count": 3, "height_scale": 0.0,
                                      "height_abs_sum": 0.1})
        check.require_height_trace({"count": 3, "height_scale": 1.0,
                                    "height_abs_sum": 0.5})
        with self.assertRaisesRegex(RuntimeError, "missing ripple"):
            check.require_height_trace({"count": 3, "height_scale": 1.0,
                                        "height_abs_sum": 0.0})

    def test_source_wiring(self):
        check.source_checks()


if __name__ == "__main__":
    unittest.main()
