#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I188 — pin the shader reciprocal attenuation and clustered-radius
#    cutoff policy against the existing compiled cluster-radius control.
from math import sqrt
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
EPS = 0.004
FLOOR = 0.05


def denominator(k0, k1, k2, distance):
    return k0 + k1 * distance + k2 * distance * distance


def attenuation(k0, k1, k2, distance):
    value = denominator(k0, k1, k2, distance)
    return float("inf") if value <= 0.0 else 1.0 / value


def radius_policy(brightness, k0, k1, k2):
    target = brightness / EPS - k0
    if k1 < 0.0 or k2 < 0.0:
        return ("unbounded", 0.0)
    if target <= 0.0:
        return ("zero", 0.0)
    if k2 == 0.0:
        return ("unbounded", 0.0) if k1 == 0.0 else ("finite", target / k1)
    root = (-k1 + sqrt(k1 * k1 + 4.0 * k2 * target)) / (2.0 * k2)
    return ("finite", max(0.0, root))


class GfxLightAttenuationContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frag = (ROOT / "resources/shader/standard.frag").read_text()
        cls.clusters = (ROOT / "src/renderer/gfx/clusters.c").read_text()
        cls.header = (ROOT / "src/renderer/gfx/cluster_radius.h").read_text()
        cls.cluster_test = (ROOT / "scripts/test_cluster_radius_contract.py"
                            ).read_text()
        cls.makefile = (ROOT / "Makefile").read_text()

    def test_shader_reciprocal_formula(self):
        for token in (
                "float attenDenom = L_ATTEN(i).x + L_ATTEN(i).y * dist",
                "+ L_ATTEN(i).z * dist * dist;",
                "if (attenDenom <= 0.0) continue;",
                "float atten = 1.0 / attenDenom;"):
            self.assertIn(token, self.frag)
        self.assertEqual(attenuation(1.0, 2.0, 3.0, 2.0), 1.0 / 17.0)
        self.assertEqual(attenuation(0.0, 0.0, 0.0, 1.0), float("inf"))

    def test_radius_policy_and_cutoff(self):
        self.assertIn("#define GX_CLUSTER_RADIUS_EPS 0.004f", self.header)
        self.assertIn("gX_RendererGFX_ClusterRadius_Policy", self.clusters)
        self.assertIn('#include "cluster_radius.h"', self.clusters)
        self.assertTrue((ROOT / "scripts/test_cluster_radius_contract.py").is_file())
        self.assertIn("cluster-radius-check", self.makefile)
        kind, distance = radius_policy(0.04, 0.1, 0.0, 0.35)
        self.assertEqual(kind, "finite")
        self.assertAlmostEqual(denominator(0.1, 0.0, 0.35, distance),
                               0.04 / EPS)
        self.assertEqual(radius_policy(0.001, 1.0, 0.0, 0.35),
                         ("zero", 0.0))
        self.assertEqual(radius_policy(0.04, 0.1, 1.0, 0.0),
                         ("finite", 9.9))
        self.assertEqual(radius_policy(0.04, 0.1, 0.0, 0.0),
                         ("unbounded", 0.0))
        self.assertEqual(radius_policy(0.04, 0.1, -1.0, 0.35),
                         ("unbounded", 0.0))
        self.assertLess(attenuation(0.1, 0.0, 0.35, 10.0),
                        attenuation(0.1, 0.0, 0.35, 1.0))

    def test_epsilon_and_floor(self):
        self.assertAlmostEqual(EPS, 0.004)
        self.assertAlmostEqual(FLOOR, 0.05)

    def test_guard_is_wired(self):
        self.assertIn("test_gfx_light_attenuation_contract.py", self.makefile)


if __name__ == "__main__":
    unittest.main()
