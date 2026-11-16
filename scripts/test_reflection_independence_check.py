#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the reflection-independence gate: flag mapping,
#   planar-capture detection, metric thresholds and exact repeat.
"""Unit tests for the public SSR/planar reflection-independence gate."""

import json
import unittest

import numpy as np

import reflection_independence_check as check


class ReflectionVariantTests(unittest.TestCase):
    def setUp(self):
        self.source = json.loads(check.PRESET.read_text())

    def test_ssr_only_has_no_planar_or_environment(self):
        document = check.variant(self.source, True, False)
        self.assertIs(document["state"]["ENABLE_SSR"], True)
        self.assertIs(document["state"]["ENABLE_PLANAR_REFLECTIONS"], False)
        self.assertIs(document["state"]["ENABLE_SSR_AUXVIEW"], False)
        self.assertIs(document["state"]["ENABLE_REFLECTIONS"], False)
        self.assertIs(document["state"]["ENABLE_TAA"], False)
        for model in document["models"]:
            params = model["params"]
            self.assertIs(params["enableReflections"], False)
            if "planarReflection" in params:
                self.assertIs(params["planarReflection"], False)
            metal = float(params.get("metalness", 0.0)) > 0.5
            self.assertIs(params["receiveSSR"], metal)

    def test_planar_only_keeps_planar_and_clears_ssr(self):
        document = check.variant(self.source, False, True)
        self.assertIs(document["state"]["ENABLE_SSR"], False)
        self.assertIs(document["state"]["ENABLE_PLANAR_REFLECTIONS"], True)
        self.assertTrue(any(
            model["params"].get("planarReflection") is True
            for model in document["models"]))
        for model in document["models"]:
            params = model["params"]
            self.assertIs(params["receiveSSR"], False)
            self.assertIs(params["enableReflections"], False)

    def test_both_preserves_both_independent_effects(self):
        document = check.variant(self.source, True, True)
        self.assertIs(document["state"]["ENABLE_SSR"], True)
        self.assertIs(document["state"]["ENABLE_PLANAR_REFLECTIONS"], True)
        self.assertTrue(any(model["params"].get("receiveSSR")
                            for model in document["models"]))
        self.assertTrue(any(model["params"].get("planarReflection")
                            for model in document["models"]))

    def test_planar_capture_detection(self):
        self.assertTrue(check.has_planar_capture(
            "render: ORACLEDUMP f=42 path=/tmp/mirror.png"))
        self.assertFalse(check.has_planar_capture(
            "render: SSR only, no mirror capture"))


class ReflectionMetricTests(unittest.TestCase):
    def test_compare_and_thresholds(self):
        first = np.zeros((32, 32, 3), dtype=np.float32)
        second = first.copy()
        second[4:12, 4:12] = 20.0
        metrics = check.compare(second, first)
        self.assertGreaterEqual(metrics["mean"], 0.2)
        self.assertGreaterEqual(metrics["fraction"], 0.01)
        check.require_change("ssr", metrics, 0.2, 0.01)
        with self.assertRaisesRegex(RuntimeError, "too small"):
            check.require_change("ssr", metrics, 2.0, 0.5)

    def test_exact_repeat_and_shape_guard(self):
        image = np.zeros((32, 32, 3), dtype=np.float32)
        check.require_exact("repeat", check.compare(image, image.copy()))
        changed = image.copy()
        changed[0, 0, 0] = 1.0
        with self.assertRaisesRegex(RuntimeError, "not exact"):
            check.require_exact("repeat", check.compare(changed, image))
        with self.assertRaisesRegex(RuntimeError, "size mismatch"):
            check.compare(np.zeros((8, 8, 3), dtype=np.float32),
                          np.zeros((9, 8, 3), dtype=np.float32))

    def test_gl_error_regex_catches_driver_failure(self):
        self.assertTrue(check.GL_ERROR.search(
            "GL_DEBUG [HIGH] src=0x824C id=7 GL_INVALID_OPERATION"))
        self.assertTrue(check.GL_ERROR.search("renderer: 0x502"))
        self.assertFalse(check.GL_ERROR.search("clean reflection log"))

    def test_public_preset_exists(self):
        self.assertTrue(check.PRESET.is_file())


if __name__ == "__main__":
    unittest.main()
