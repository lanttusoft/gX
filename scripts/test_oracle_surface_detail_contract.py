#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: P2/oracle — display-free controls for the CPU primary-hit AOVs and the
#    raster surface-detail comparator contract.
from pathlib import Path
import unittest

import numpy as np

import oracle_cpu_path as oracle
import oracle_surface_detail_check as detail


ROOT = Path(__file__).resolve().parents[1]


class OracleSurfaceDetailContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bvh, cls.materials = oracle.make_scene(matte_fixture=True)
        cls.aov = oracle.surface_aovs(cls.bvh, 16, 12)
        cls.source = (ROOT / "scripts" / "oracle_surface_detail_check.py"
                      ).read_text()
        cls.makefile = (ROOT / "Makefile").read_text()

    def test_primary_hit_aovs_are_valid(self):
        coverage = self.aov["coverage"]
        self.assertGreater(int(coverage.sum()), 0)
        self.assertLess(int(coverage.sum()), coverage.size)
        depth = self.aov["depth_view"][coverage]
        self.assertTrue(np.isfinite(depth).all())
        self.assertGreater(float(depth.min()), detail.NEAR)
        self.assertLess(float(depth.max()), detail.FAR)
        normals = self.aov["normal"][coverage]
        self.assertTrue(np.allclose(
            np.linalg.norm(normals, axis=1), 1.0, atol=1.0e-9))
        triangles = self.aov["triangle_index"]
        self.assertTrue((triangles[coverage] >= 0).all())
        self.assertTrue((triangles[~coverage] == -1).all())
        self.assertTrue(np.allclose(
            self.aov["position"][~coverage], 0.0))

    def test_normal_decode_and_angular_error(self):
        raw = np.zeros((2, 1, 4), dtype=np.float32)
        raw[0, 0] = (0.5, 1.0, 0.5, 1.0)
        raw[1, 0] = (0.5, 0.5, 0.5, 0.0)
        coverage, decoded = detail.decode_normals(raw)
        self.assertEqual(coverage.tolist(), [[True], [False]])
        self.assertTrue(np.allclose(decoded[0, 0], (0.0, 1.0, 0.0)))
        reference = np.array([[[0.0, 1.0, 0.0], [1.0, 0.0, 0.0]]])
        actual = np.array([[[1.0, 0.0, 0.0], [1.0, 0.0, 0.0]]])
        mask = np.ones((1, 2), dtype=bool)
        angles = detail.angular_error(reference, actual, mask)
        self.assertAlmostEqual(float(angles[0]), 90.0)
        self.assertAlmostEqual(float(angles[1]), 0.0)

    def test_comparator_uses_frame_addressed_dumps(self):
        for token in ("GX_RT_VIEW", "GX_T_MSAA_DEPTH_DUMP",
                      "normal_{FRAME:06d}.gxrt",
                      "msaa_resolved_depth_{FRAME:06d}.gxrt",
                      "linear_depth", "coverage_stats", "angular_error",
                      "image_stats", "depth_p95_relative"):
            self.assertIn(token, self.source)
        self.assertIn("oracle-surface-detail-check", self.makefile)
        self.assertIn("test_oracle_surface_detail_contract.py", self.makefile)

    def test_interior_coverage_dropout_is_rejected(self):
        cpu = np.zeros((12, 16), dtype=bool)
        cpu[3:9, 4:12] = True
        boundary = np.zeros_like(cpu)
        depth = cpu.copy()
        normal = cpu.copy()
        gate = detail.coverage_gate(cpu, depth, normal, boundary)
        self.assertEqual(gate["depth_unexplained_count"], 0)
        self.assertEqual(gate["normal_unexplained_count"], 0)

        depth[5, 7] = False
        normal[5, 7] = False
        gate = detail.coverage_gate(cpu, depth, normal, boundary)
        self.assertEqual(gate["depth_unexplained_count"], 1)
        self.assertEqual(gate["normal_unexplained_count"], 1)

        edge = cpu & ~detail.erode(cpu, 1)
        y, x = np.argwhere(edge)[0]
        depth = cpu.copy()
        normal = cpu.copy()
        depth[y, x] = False
        normal[y, x] = False
        gate = detail.coverage_gate(cpu, depth, normal, boundary)
        self.assertEqual(gate["depth_unexplained_count"], 0)
        self.assertEqual(gate["normal_unexplained_count"], 0)

    def test_thresholds_are_declared(self):
        self.assertGreater(detail.MIN_INTERIOR, 0)
        self.assertGreater(detail.MIN_BACKGROUND, 0)
        self.assertGreater(detail.DEPTH_P95_REL, 0.0)
        self.assertGreaterEqual(detail.DEPTH_MAX_REL, detail.DEPTH_P95_REL)
        self.assertGreater(detail.NORMAL_P95_DEG, 0.0)
        self.assertGreaterEqual(detail.NORMAL_MAX_DEG, detail.NORMAL_P95_DEG)


if __name__ == "__main__":
    unittest.main()
