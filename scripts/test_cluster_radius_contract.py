#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: P1-8 — compile the shared radius policy and pin the production consumer.
from pathlib import Path
import tempfile
import unittest

from water_ripple_check import compile_run


ROOT = Path(__file__).resolve().parents[1]
HEADER = ROOT / "src/renderer/gfx/cluster_radius.h"
CLUSTERS = ROOT / "src/renderer/gfx/clusters.c"
CULL = ROOT / "resources/shader/light_cull.comp"
GATE = ROOT / "scripts/cluster_radius_check.py"
MAKEFILE = ROOT / "Makefile"
GATES = ROOT / "gates.toml"

C_PROGRAM = r"""
#include <assert.h>
#include <math.h>
#include <stdio.h>

static void check(float brightness, float k0, float k1, float k2,
                  int kind, float distance) {
    gX_RendererGFX_ClusterRadiusResult result =
        gX_RendererGFX_ClusterRadius_Policy(brightness, k0, k1, k2);
    assert(result.kind == kind);
    if (kind == GX_CLUSTER_RADIUS_FINITE)
        assert(fabsf(result.distance - distance) < 1e-4f);
    else
        assert(result.distance == 0.0f);
}

int main(void) {
    check(0.001f, 1.0f, 0.0f, 0.35f, GX_CLUSTER_RADIUS_ZERO, 0.0f);
    check(0.04f, 0.1f, 1.0f, 0.0f, GX_CLUSTER_RADIUS_FINITE, 9.9f);
    check(0.04f, 0.1f, 0.0f, 0.0f, GX_CLUSTER_RADIUS_UNBOUNDED, 0.0f);
    check(0.04f, 0.1f, 0.0f, -0.1f, GX_CLUSTER_RADIUS_UNBOUNDED, 0.0f);
    check(0.04f, 0.1f, -0.1f, 0.35f, GX_CLUSTER_RADIUS_UNBOUNDED, 0.0f);
    check(0.04f, 0.1f, 0.0f, NAN, GX_CLUSTER_RADIUS_UNBOUNDED, 0.0f);
    check(0.04f, 0.1f, INFINITY, 0.35f, GX_CLUSTER_RADIUS_UNBOUNDED, 0.0f);
    gX_RendererGFX_ClusterRadiusResult quadratic =
        gX_RendererGFX_ClusterRadius_Policy(0.04f, 0.1f, 0.0f, 0.35f);
    assert(quadratic.kind == GX_CLUSTER_RADIUS_FINITE);
    float denominator = 0.1f + 0.35f * quadratic.distance * quadratic.distance;
    assert(fabsf(denominator - 10.0f) < 1e-3f);
    printf("CLUSTER_RADIUS_POLICY: PASS\n");
    return 0;
}
"""


class ClusterRadiusContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.header = HEADER.read_text()
        cls.clusters = CLUSTERS.read_text()
        cls.cull = CULL.read_text()
        cls.gate = GATE.read_text()
        cls.makefile = MAKEFILE.read_text()
        cls.gates = GATES.read_text()

    def test_policy_compiles_and_runs(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-cluster-radius-", dir="/tmp/opencode") as temporary:
            compile_run(Path(temporary), "cluster_radius",
                        self.header + "\n" + C_PROGRAM)

    def test_production_consumes_policy(self):
        self.assertIn('#include "cluster_radius.h"', self.clusters)
        self.assertIn("gX_RendererGFX_ClusterRadius_Policy", self.clusters)
        self.assertIn("GX_CLUSTER_RADIUS_UNBOUNDED", self.clusters)
        self.assertIn("return INFINITY;", self.clusters)
        self.assertIn("CLUSTER_RADIUS:", self.clusters)
        self.assertIn("GX_T_CLUSTER_NONFINITE_SLOT", self.clusters)
        self.assertIn("pli.w > 0.5", self.cull)
        for token in ("zero", "linear", "constant", "negative",
                      "non-finite", "coverage"):
            self.assertIn(token, self.gate.lower())
        self.assertIn("cluster-radius-check", self.makefile)
        self.assertIn("[gate.cluster-radius]", self.gates)


if __name__ == "__main__":
    unittest.main()
