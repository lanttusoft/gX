#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the decorative-glass live A/B: texture-slot
#   wiring, deterministic comparison bounds and fixture dimensions.
"""Unit tests for the cellular decorative-glass gate."""

from pathlib import Path
import unittest

import numpy as np
from PIL import Image

import audit_common as audit
import decorative_glass_check as check


class DecorativeGlassFixtureTests(unittest.TestCase):
    def model(self, color_path, normal_path):
        document = check.fixture(color_path, normal_path)
        index = next(index for index, model in enumerate(document["models"])
                     if model["params"].get("enableRefraction"))
        return document, document["models"][index]

    def test_none_has_no_injected_maps(self):
        document, model = self.model(None, None)
        self.assertEqual(document["textures"], [])
        self.assertEqual(model["textureID"], [-1] * 8)
        self.assertEqual(model["texturePurpose"], [-1] * 8)
        self.assertEqual(model["params"]["injectedNormalMapID"], -1)

    def test_color_uses_the_albedo_slot(self):
        document, model = self.model(check.COLOR, None)
        self.assertEqual(document["textures"], [{"path": check.COLOR}])
        self.assertEqual(model["textureID"][0], 0)
        self.assertEqual(model["texturePurpose"][0], 0)
        self.assertTrue(all(value == -1 for value in model["textureID"][1:]))
        self.assertEqual(model["params"]["injectedNormalMapID"], -1)

    def test_normal_uses_the_injected_normal_slot(self):
        document, model = self.model(None, check.NORMAL)
        self.assertEqual(document["textures"], [{"path": check.NORMAL}])
        self.assertEqual(model["textureID"], [-1] * 8)
        self.assertEqual(model["params"]["injectedNormalMapID"], 0)

    def test_both_use_disjoint_texture_slots(self):
        document, model = self.model(check.COLOR, check.NORMAL)
        self.assertEqual(document["textures"],
                         [{"path": check.COLOR}, {"path": check.NORMAL}])
        self.assertEqual(model["textureID"][0], 0)
        self.assertEqual(model["texturePurpose"][0], 0)
        self.assertEqual(model["params"]["injectedNormalMapID"], 1)
        self.assertEqual(model["params"]["normalMapScale"], [6.0, 6.0])

    def test_shadow_and_temporal_effects_stay_off(self):
        document, _ = self.model(check.COLOR, check.NORMAL)
        for key in ("ENABLE_SHADOWS", "ENABLE_POINT_SHADOWS", "ENABLE_SSR",
                    "ENABLE_TAA", "ENABLE_SSAO", "ENABLE_BLOOM"):
            self.assertIs(document["state"][key], False)

    def test_assets_are_present_and_distinct(self):
        root = audit.ROOT
        color = np.asarray(Image.open(root / check.COLOR).convert("RGBA"))
        normal = np.asarray(Image.open(root / check.NORMAL).convert("RGBA"))
        self.assertEqual(color.shape, (128, 128, 4))
        self.assertEqual(normal.shape, (128, 128, 4))
        unique = len(np.unique(color[..., :3].reshape(-1, 3), axis=0))
        self.assertGreater(unique, 256)
        self.assertFalse(np.array_equal(color, normal))


class DecorativeGlassMetricTests(unittest.TestCase):
    def test_compare_counts_changed_pixels(self):
        base = np.zeros((32, 32, 3), dtype=np.float32)
        changed = base.copy()
        changed[4:12, 4:12] = 10.0
        metrics = check.compare(changed, base)
        self.assertEqual(metrics["max"], 10.0)
        self.assertEqual(metrics["changed_2"], 64)
        check.require_change("patch", metrics, 64)
        with self.assertRaisesRegex(RuntimeError, "too small"):
            check.require_change("patch", metrics, 65)

    def test_identical_is_exact(self):
        image = np.zeros((32, 32, 3), dtype=np.float32)
        check.require_exact("repeat", check.compare(image, image.copy()))
        changed = image.copy()
        changed[0, 0, 0] = 1.0
        with self.assertRaisesRegex(RuntimeError, "not exact"):
            check.require_exact("repeat", check.compare(changed, image))

    def test_shape_mismatch_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "size mismatch"):
            check.compare(np.zeros((8, 8, 3), dtype=np.float32),
                          np.zeros((9, 8, 3), dtype=np.float32))


if __name__ == "__main__":
    unittest.main()
