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
        image[0, 0] = (6.5 / detail.FAR, 0.5, 0.5, 1.25)
        image[0, 1] = (6.5 / detail.FAR, 0.75, 0.25, 2.75)
        image[1, 0] = (0.0, 0.0, 0.0, 0.0)
        image[1, 1] = (6.5 / detail.FAR, 0.5, 0.5, 3.25)
        record = detail.decode(image)
        self.assertAlmostEqual(float(record["depth"][0, 0]), 6.5)
        self.assertTrue(np.allclose(record["direction"][0, 1],
                                    (0.5, -0.5)))
        self.assertEqual(record["state"].tolist(),
                         [[1, 2], [0, 3]])
        self.assertTrue(np.allclose(record["marker"],
                                    [[0.25, 0.75], [0.0, 0.25]]))

    def test_glass_debug_seams_are_owned(self):
        shader = (ROOT / "resources/shader/standard.frag").read_text()
        debug = (ROOT / "src/renderer/gfx/debug_vis.h").read_text()
        draw = (ROOT / "src/renderer/gfx/draw.c").read_text()
        model = (ROOT / "src/renderer/gfx/model.c").read_text()
        pipeline = (ROOT / "src/renderer/gfx/gfx_pipeline.c").read_text()
        gate = (ROOT / "scripts/oracle_glass_detail_check.py").read_text()
        for token in ("glassDebug", "gX_GlassDebugRecord", "bgParity",
                      "unclampedUv", "interfaceDepth",
                      "gX_GlassDebugRecord.a > 0.5", "vec4(0.0)"):
            self.assertIn(token, shader)
        for token in ("glassRecord", "glassRecordFrame"):
            self.assertIn(token, debug)
        #ai: GX-I349 — the shared glass-debug cache and hook live in draw.c.
        self.assertIn("GX_T_GLASS_DEBUG", draw)
        for token in ("gX_RHI_ClearColor(0.0f, 0.0f, 0.0f, 0.0f)",
                      "gX_RHI_Clear(gX_RHI_COLOR_BUFFER_BIT)",
                      "gX_RHI_DEPTH_BUFFER_BIT",
                      "glassRecordFrame = maindata.frameCount",
                      "GX_T_REFRACTION_BLIT_FAIL_FRAME",
                      "GLASS_RECORD: frame=", "transparent=%u"):
            self.assertIn(token, draw)
        for token in ("glassRecordPass", "gX_RHI_ONE, gX_RHI_ZERO"):
            self.assertIn(token, model)
        for token in ("glass_record", "glassRecordFrame == maindata.frameCount"):
            self.assertIn(token, pipeline)
        for token in ("GX_T_REFRACTION_BLIT_FAIL_FRAME", "glass_record",
                      "parity", "rejected_zero", "edge",
                      "GX_T_MODEL_ZERO_VAO_GLASS_FRAME", "fail_model",
                      "rejected_model", "model-rejected glass record"):
            self.assertIn(token, gate)
        self.assertIn("recordDrawOk = 0", draw)
        self.assertIn("GX_T_MODEL_ZERO_VAO_GLASS_FRAME", model)


if __name__ == "__main__":
    unittest.main()
