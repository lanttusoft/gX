#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the glass normal-fixture A/B.
import unittest

import numpy as np

import glass_normal_check as check


class GlassNormalTests(unittest.TestCase):
    def test_fixture_injects_the_generated_map(self):
        document = check.fixture(check.SMUDGE)
        self.assertEqual(document["textures"], [{"path": check.SMUDGE}])
        refractive = [model for model in document["models"]
                      if model["params"].get("enableRefraction")]
        self.assertEqual(len(refractive), 1)
        params = refractive[0]["params"]
        self.assertEqual(params["injectedNormalMapID"], 0)
        self.assertEqual(params["normalMapFactor"], 1.0)
        self.assertEqual(params["normalMapScale"], [6.0, 6.0])

    def test_fixture_without_map_clears_injection(self):
        document = check.fixture(None)
        self.assertEqual(document["textures"], [])
        refractive = [model for model in document["models"]
                      if model["params"].get("enableRefraction")]
        self.assertEqual(refractive[0]["params"]["injectedNormalMapID"], -1)

    def test_compare_counts_pixels_above_two(self):
        first = np.zeros((4, 5, 3), dtype=np.float32)
        second = first.copy()
        second[0, 0] = (3.0, 0.0, 0.0)
        second[1, 1] = (1.0, 0.0, 0.0)
        metrics = check.compare(first, second)
        self.assertEqual(metrics["max"], 3.0)
        self.assertEqual(metrics["changed_2"], 1)

    def test_require_change_accepts_visible_delta(self):
        check.require_change("ok", {"max": 3.0, "mean": 0.1,
                                    "changed_2": 1200}, 1000)

    def test_require_change_rejects_small_delta(self):
        with self.assertRaisesRegex(RuntimeError, "effect too small"):
            check.require_change("small", {"max": 0.5, "mean": 0.0,
                                           "changed_2": 999}, 1000)

    def test_require_exact_rejects_drift(self):
        check.require_exact("exact", {"max": 0.0, "mean": 0.0, "changed_2": 0})
        with self.assertRaisesRegex(RuntimeError, "not exact"):
            check.require_exact("drift", {"max": 1.0, "mean": 0.0,
                                          "changed_2": 1})


if __name__ == "__main__":
    unittest.main()
