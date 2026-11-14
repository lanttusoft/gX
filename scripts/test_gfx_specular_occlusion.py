#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: synthetic controls for the specular-occlusion formula and source wiring.
import unittest

import gfx_specular_occlusion_check as check


class SpecularOcclusionTests(unittest.TestCase):
    def test_full_ao_is_fully_occluded(self):
        self.assertAlmostEqual(check.specular_ao(1.0, 1.0, 0.5), 1.0)

    def test_zero_ao_is_zero(self):
        self.assertAlmostEqual(check.specular_ao(0.0, 0.5, 0.5), 0.0)

    def test_glossy_face_on_is_less_occluded(self):
        self.assertGreater(check.specular_ao(0.2, 1.0, 0.03), 0.2)

    def test_rough_converges_to_ao(self):
        self.assertAlmostEqual(check.specular_ao(0.2, 0.5, 1.0), 0.2, places=2)

    def test_bounds_are_finite(self):
        for ao in (0.0, 0.2, 0.5, 1.0):
            for ndotv in (0.0, 0.25, 0.5, 1.0):
                for roughness in (0.0, 0.03, 0.2, 0.5, 1.0):
                    value = check.specular_ao(ao, ndotv, roughness)
                    self.assertGreaterEqual(value, 0.0)
                    self.assertLessEqual(value, 1.0)

    def test_source_wiring(self):
        check.source_checks()


if __name__ == "__main__":
    unittest.main()
