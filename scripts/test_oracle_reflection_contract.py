#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I190 slice 2a — display-free reflection AOV, hit-record and Snell/TIR
#    controls plus source seams for the opt-in reflection-detail gate.
import math
from pathlib import Path
import unittest

import numpy as np

import oracle_cpu_path as oracle
import oracle_reflection_detail_check as detail


ROOT = Path(__file__).resolve().parents[1]


class OracleReflectionContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bvh, _ = oracle.make_scene(matte_fixture=False)

    def test_cpu_reflection_direction_and_hit(self):
        aov = oracle.reflection_aovs(self.bvh, 16, 12)
        self.assertGreater(int(aov["primary_coverage"].sum()), 0)
        self.assertGreater(int(aov["coverage"].sum()), 0)
        directions = aov["direction"][aov["coverage"]]
        self.assertTrue(np.allclose(
            np.linalg.norm(directions, axis=1), 1.0, atol=1.0e-9))
        self.assertTrue((aov["distance"][aov["coverage"]] > 0.0).all())
        self.assertTrue((aov["triangle_index"][aov["coverage"]] >= 0).all())

    def test_snell_known_answers_and_tir(self):
        incident = np.array([math.sin(math.radians(30.0)), 0.0,
                             -math.cos(math.radians(30.0))])
        normal = np.array([0.0, 0.0, 1.0])
        direction, cos_i, k = oracle.snell_refract(
            incident, normal, 1.0 / 1.5)
        self.assertGreater(k, 0.0)
        self.assertAlmostEqual(math.degrees(math.asin(direction[0])),
                               19.4712206, places=5)
        self.assertAlmostEqual(cos_i, math.cos(math.radians(30.0)),
                               places=12)

        direction, _, k = oracle.snell_refract(
            incident, normal, 1.5)
        self.assertGreater(k, 0.0)
        self.assertAlmostEqual(math.degrees(math.asin(direction[0])),
                               48.5903779, places=5)

        direction, _, k = oracle.snell_refract(
            np.array([math.sin(math.radians(50.0)), 0.0,
                      -math.cos(math.radians(50.0))]), normal, 1.5)
        self.assertIsNone(direction)
        self.assertLess(k, 0.0)

        direction, _, _ = oracle.snell_refract(
            np.array([0.0, 0.0, -1.0]), normal, 1.5)
        self.assertTrue(np.allclose(direction, (0.0, 0.0, -1.0)))
        direction, _, _ = oracle.snell_refract(incident, normal, 1.0)
        self.assertTrue(np.allclose(direction, incident))

    def test_hit_record_decoder_and_validation(self):
        raw = np.zeros((detail.HEIGHT, detail.WIDTH, 4), dtype=np.float32)
        raw[:10, 0, 0] = 0.5
        raw[:10, 0, 1] = 0.5
        raw[:10, 0, 2] = 0.5
        raw[:10, 0, 3] = 1.0
        raw[10:20, 0, 3] = 2.0
        record = detail.decode_hit_record(raw)
        self.assertEqual(detail.validate_hit_record(record), [])

        raw[0, 0, 3] = 4.0
        raw[1, 0, 0] = 1.5
        raw[2, 0, 2] = 0.0
        failures = detail.validate_hit_record(
            detail.decode_hit_record(raw))
        self.assertTrue(any("unknown SSR hit state" in item
                            for item in failures))
        self.assertTrue(any("UV outside" in item for item in failures))
        self.assertTrue(any("non-positive" in item for item in failures))

    def test_source_map_validation(self):
        raw = np.zeros((detail.HEIGHT, detail.WIDTH, 4), dtype=np.float32)
        raw[:, :, 3] = 1.0
        raw[:, :, 0] = 6.0 / 255.0
        raw[:, :, 2] = 6.0 / 255.0
        flat = raw.reshape(-1, 4)
        flat[:60, 0] = 2.0 / 255.0
        flat[:60, 1] = 0.5
        failures, stats = detail.validate_source_map(raw)
        self.assertEqual(failures, [])
        self.assertEqual(stats["ssr"], 60)

        raw[0, 0, 1] = 0.0
        raw[1, 0, 0] = 9.0 / 255.0
        raw[2, 0, 3] = 0.0
        failures, _ = detail.validate_source_map(raw)
        self.assertTrue(any("no confidence" in item for item in failures))
        self.assertTrue(any("unknown reflection source" in item
                            for item in failures))
        self.assertTrue(any("alpha is not 1" in item for item in failures))

    def test_gate_uses_frame_addressed_owned_seams(self):
        shader = (ROOT / "resources/shader/gfx_ssr.frag").read_text()
        pipeline = (ROOT / "src/renderer/gfx/gfx_pipeline.c").read_text()
        gate = (ROOT / "scripts/oracle_reflection_detail_check.py").read_text()
        self.assertIn("debugMode == 36", shader)
        self.assertIn("GX-I190 slice 2a", shader)
        self.assertIn('"reflection_source"', pipeline)
        self.assertIn("GX_T_SSRDEBUG", gate)
        self.assertIn("GX_RT_VIEW", gate)
        self.assertIn("GX_T_REFLECTION_SOURCE_MAP", gate)
        self.assertIn("GX_T_REFLECTION_SOURCE_FAIL_FRAME", gate)
        self.assertIn("capture_rejected_source", gate)
        self.assertIn("sourceMapFrame", pipeline)
        self.assertIn("GX_T_REFLECTION_SOURCE_FAIL_FRAME", pipeline)


if __name__ == "__main__":
    unittest.main()
