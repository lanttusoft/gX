#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for GX-I156 opt-in reflection F0 wiring.
import unittest

import reflection_f0_identity_check as check


ROOT = check.ROOT


class ReflectionF0Tests(unittest.TestCase):
    def test_pbr_f0_feeds_direct_reflections(self):
        shader = (ROOT / "resources/shader/standard.frag").read_text()
        self.assertIn("uniform int reflectionF0 = 0;", shader)
        self.assertIn("vec3 gX_ReflectionReceiverF0 = vec3(0.04);", shader)
        self.assertIn("gX_ReflectionReceiverF0 = F0;", shader)
        self.assertIn("if (reflectionF0 == 1)", shader)
        self.assertIn("if (reflectionF0 == 1) ref *= fresVec;", shader)
        self.assertIn("reflectionBias * fresVec * ref", shader)

    def test_uniform_upload_and_default_off(self):
        shader_h = (ROOT / "src/renderer/gfx/shader.h").read_text()
        self.assertIn("reflectionF0Loc", shader_h)
        shader_c = (ROOT / "src/renderer/gfx/shader.c").read_text()
        self.assertIn("GFX_SHADER_GETLOC(reflectionF0)", shader_c)
        self.assertIn('getenv("GX_T_REFLECTION_F0")', shader_c)
        self.assertIn("f0Hook[0] == '1' ? 1 : 0", shader_c)

    def test_fixture_isolates_reflection_and_control(self):
        reflective = check.fixture(True)
        sphere = reflective["models"][1]["params"]
        self.assertEqual(sphere["metalness"], 1.0)
        self.assertTrue(sphere["enableReflections"])
        self.assertEqual(sphere["albedoTint"], [230, 30, 30, 255])
        control = check.fixture(False)
        self.assertFalse(control["state"]["ENABLE_REFLECTIONS"])
        self.assertTrue(all(not model["params"]["enableReflections"]
                            for model in control["models"]))
        self.assertTrue(all(not model["params"]["planarReflection"]
                            for model in control["models"]))

    def test_gate_mask_and_thresholds(self):
        self.assertGreaterEqual(check.MIN_DYNAMIC_PIXELS, 1000)
        self.assertGreaterEqual(check.MIN_PLANAR_PIXELS, 10000)
        self.assertGreater(check.MIN_TINT_SHIFT, 0.0)
        self.assertGreater(check.MAX_CONTROL_MEAN, 0.0)


if __name__ == "__main__":
    unittest.main()
