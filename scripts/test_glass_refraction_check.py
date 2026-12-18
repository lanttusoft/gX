#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the glass routing predicate, source wiring and HDR deltas.
import tempfile
import unittest
from pathlib import Path

import numpy as np

import glass_refraction_check as check


class GlassRefractionTests(unittest.TestCase):
    def test_native_routing_predicate(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-glass-routing-", dir="/tmp/opencode") as temporary:
            check.routing(Path(temporary))

    def test_source_wiring(self):
        check.source_checks()

    def test_fixture_has_one_full_opacity_refractive_model(self):
        preset, index = check.fixture()
        refractive = [i for i, model in enumerate(preset['models'])
                      if model['params'].get('enableRefraction')]
        self.assertEqual(refractive, [index])
        params = preset['models'][index]['params']
        self.assertTrue(params['enableBlending'])
        self.assertEqual(params['blendOpacity'], 1.0)

    def test_decal_fixture_toggles_off_roi_transparent_predecessor(self):
        plain = check.decal_fixture(True, False)
        after = check.decal_fixture(True, True)
        self.assertEqual(len(plain['decals']), 1)
        self.assertEqual(len(plain['models']), 1)
        self.assertTrue(plain['state']['ENABLE_DECALS'])
        self.assertEqual(len(after['models']), 2)
        model = after['models'][1]['params']
        self.assertTrue(model['enableBlending'])
        self.assertLess(model['blendOpacity'], 0.999)

    def test_compare_reports_max_mean_and_changed_pixels(self):
        moved = np.zeros((2, 3, 3), dtype=np.float32)
        fresh = moved.copy()
        fresh[0, 1] = (0.5, 0.0, 0.0)
        metrics = check.compare(moved, fresh)
        self.assertAlmostEqual(metrics['max'], 0.5)
        self.assertAlmostEqual(metrics['mean'], 0.5 / 18.0)
        self.assertEqual(metrics['changed_1e-5'], 1)


if __name__ == '__main__':
    unittest.main()
