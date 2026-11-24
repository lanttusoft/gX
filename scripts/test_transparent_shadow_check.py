#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the transparent-shadow predicate, fixture and mask bounds.
import tempfile
import unittest
from pathlib import Path

import numpy as np

import transparent_shadow_check as check


class TransparentShadowTests(unittest.TestCase):
    def test_native_routing_predicate(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-shadow-routing-", dir="/tmp/opencode") as temporary:
            check.native(Path(temporary))

    def test_source_wiring(self):
        check.source_checks()

    def test_point_fixture_has_refractive_glass_and_caster(self):
        document = check.fixture(True, True, True)
        self.assertEqual(len(document["models"]), 3)
        glass = document["models"][2]["params"]
        self.assertTrue(glass["enableRefraction"])
        self.assertTrue(glass["enableBlending"])
        self.assertEqual(glass["blendOpacity"], 1.0)
        self.assertTrue(document["lights"][0]["castShadows"])
        self.assertTrue(document["state"]["ENABLE_POINT_SHADOWS"])

    def test_layered_fixture_requests_layer_path(self):
        document = check.fixture(True, True, True, layered=True)
        self.assertTrue(document["state"]["ENABLE_LAYERED_SHADOWS"])
        self.assertTrue(document["state"]["ENABLE_POINT_SHADOWS"])
        self.assertTrue(document["models"][2]["params"]["enableRefraction"])

    def test_sun_fixture_enables_sun_shadows_only(self):
        document = check.fixture(False, True, False)
        self.assertEqual(document["lights"], [])
        self.assertTrue(document["sun"]["castShadows"])
        self.assertTrue(document["state"]["ENABLE_SHADOWS"])
        self.assertFalse(document["state"]["ENABLE_POINT_SHADOWS"])

    def test_shadow_metrics_accept_identical_masks(self):
        base_off = np.zeros((200, 200, 3), dtype=np.float32)
        base_off[80:120, 80:120] = 100.0
        base_on = np.zeros((200, 200, 3), dtype=np.float32)
        glass_off = base_off.copy()
        glass_off[0:50, 0:50] = 50.0
        glass_on = base_on.copy()
        metrics = check.shadow_metrics(
            base_off, base_on, glass_off, glass_on)
        self.assertEqual(metrics["base_count"], 1600)
        self.assertEqual(metrics["mask_diff"], 0)
        self.assertGreaterEqual(metrics["visible"], 1000)
        check.require_shadow_match("synthetic", metrics)

    def test_extra_glass_shadow_is_rejected(self):
        base_off = np.zeros((200, 200, 3), dtype=np.float32)
        base_off[80:120, 80:120] = 100.0
        base_on = np.zeros((200, 200, 3), dtype=np.float32)
        glass_off = base_off.copy()
        glass_off[0:50, 0:50] = 50.0
        glass_off[140:180, 140:180] = 100.0
        glass_on = base_on.copy()
        metrics = check.shadow_metrics(
            base_off, base_on, glass_off, glass_on)
        self.assertGreater(metrics["mask_diff"], metrics["allowed"])
        with self.assertRaisesRegex(RuntimeError, "glass changed the shadow mask"):
            check.require_shadow_match("synthetic", metrics)


if __name__ == "__main__":
    unittest.main()
