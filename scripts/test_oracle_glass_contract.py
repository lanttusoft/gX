#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I190 slice 2b — display-free glass interface decode, analytic sphere
#    and seam controls for the opt-in glass-detail gate.
from pathlib import Path
import unittest

import numpy as np

import oracle_glass_detail_check as detail


ROOT = Path(__file__).resolve().parents[1]


class OracleGlassContract(unittest.TestCase):
    def test_center_ray_matches_camera_forward(self):
        origin, direction, forward = detail.camera_ray(
            400, 300, [0, 1, -8], [0, 0, 0], [0, 1, 0], 45, 801, 601)
        self.assertTrue(np.allclose(origin, (0, 1, -8)))
        self.assertTrue(np.allclose(direction, forward))

    def test_sphere_known_answer(self):
        point = detail.sphere_hit(
            np.array((0.0, 0.0, -8.0)), np.array((0.0, 0.0, 1.0)),
            np.array((0.0, 0.0, 0.0)), 1.5)
        self.assertIsNotNone(point)
        self.assertAlmostEqual(float(point[2]), -1.5, places=12)
        self.assertIsNone(detail.sphere_hit(
            np.array((0.0, 2.0, -8.0)), np.array((0.0, 0.0, 1.0)),
            np.array((0.0, 0.0, 0.0)), 0.5))

    def test_debug_record_decode(self):
        image = np.zeros((2, 2, 4), dtype=np.float32)
        image[0, 0] = (6.5 / detail.FAR, 0.5, 0.5, 1.0)
        image[0, 1] = (6.5 / detail.FAR, 0.75, 0.25, 2.0)
        image[1, 0] = (0.0, 0.0, 0.0, 0.0)
        image[1, 1] = (6.5 / detail.FAR, 0.5, 0.5, 3.0)
        record = detail.decode(image)
        self.assertAlmostEqual(float(record["depth"][0, 0]), 6.5)
        self.assertTrue(np.allclose(record["direction"][0, 1],
                                    (0.5, -0.5)))
        self.assertEqual(record["state"].tolist(),
                         [[1, 2], [0, 3]])

    def test_glass_debug_seams_are_owned(self):
        shader = (ROOT / "resources/shader/standard.frag").read_text()
        draw = (ROOT / "src/renderer/gfx/draw.c").read_text()
        model = (ROOT / "src/renderer/gfx/model.c").read_text()
        gate = (ROOT / "scripts/oracle_glass_detail_check.py").read_text()
        for token in ("glassDebug", "gX_GlassDebugRecord",
                      "unclampedUv", "interfaceDepth"):
            self.assertIn(token, shader)
        for token in ("GX_T_GLASS_DEBUG", "gX_RHI_ClearColor",
                      "gX_RHI_ONE, gX_RHI_ZERO"):
            self.assertIn(token, draw)
        self.assertIn("glassDebugLoc", model)
        self.assertIn("GX_T_REFRACTION_BLIT_FAIL", gate)
        self.assertIn("rejected", gate)


if __name__ == "__main__":
    unittest.main()
