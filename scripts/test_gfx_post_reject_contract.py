#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I198 — the rejection verdict must fail publication, stale warm state
#   and broken recovery through the same function the live gate uses.

import unittest
from pathlib import Path

import numpy as np

import gfx_post_reject_check as gate


ROOT = Path(__file__).resolve().parents[1]


class RejectionVerdictTests(unittest.TestCase):
    def setUp(self):
        self.pre = np.full((4, 4, 4), 0.4, dtype=np.float32)
        self.warm = np.full((4, 4, 4), 0.5, dtype=np.float32)
        self.healthy = self.pre.copy()
        self.healthy[0, 0, :3] = 0.9
        self.healthy_next = self.pre.copy()
        self.healthy_next[1, 1, :3] = 0.8

    def judge(self, rejected=None, recovered=None, healthy=None,
              healthy_next=None, pre=None):
        return gate.judge_rejection(
            "fixture",
            self.warm if pre is None else pre,
            self.pre if pre is None else pre,
            self.healthy if healthy is None else healthy,
            self.healthy_next if healthy_next is None else healthy_next,
            self.pre if rejected is None else rejected,
            self.healthy_next if recovered is None else recovered)

    def test_rejected_pre_effect_frame_passes(self):
        self.assertEqual(self.judge(), [])

    def test_published_candidate_fails(self):
        failures = self.judge(rejected=self.healthy)
        self.assertTrue(any("published" in item for item in failures), failures)

    def test_stale_warm_frame_fails(self):
        failures = self.judge(rejected=self.warm)
        self.assertTrue(any("warm frame" in item for item in failures), failures)

    def test_broken_recovery_fails(self):
        failures = self.judge(recovered=self.healthy)
        self.assertTrue(any("recovery" in item for item in failures), failures)

    def test_invisible_healthy_effect_fails(self):
        failures = self.judge(healthy=self.pre)
        self.assertTrue(any("invisible" in item for item in failures), failures)

    def test_extent_mismatch_fails(self):
        failures = self.judge(rejected=np.zeros((2, 2, 4), dtype=np.float32))
        self.assertTrue(any("extent" in item for item in failures), failures)


class HookWiringTests(unittest.TestCase):
    def test_motion_blur_stage_hooks_exist(self):
        source = (ROOT / "src/renderer/gfx/motionblur.c").read_text()
        self.assertIn("GX_T_MOTIONBLUR_DRAW_REJECT_FRAME", source)
        self.assertIn("GX_T_MOTIONBLUR_COPY_REJECT_FRAME", source)
        self.assertEqual(source.count("MotionBlur_RejectFrame("), 3)

    def test_dof_stage_hooks_exist(self):
        source = (ROOT / "src/renderer/gfx/dof.c").read_text()
        for hook in ("GX_T_DOF_COC_REJECT_FRAME",
                     "GX_T_DOF_BLURH_REJECT_FRAME",
                     "GX_T_DOF_BLURV_REJECT_FRAME",
                     "GX_T_DOF_COMPOSITE_REJECT_FRAME",
                     "GX_T_DOF_COPY_REJECT_FRAME"):
            self.assertIn(hook, source)
        self.assertEqual(source.count("Dof_RejectFrame("), 5)

    def test_gate_reads_final_canvas_not_present_dump(self):
        source = (ROOT / "src/renderer/gfx/gfx_pipeline.c").read_text()
        self.assertIn("GX_T_POSTFX_DUMP", source)
        self.assertIn("(const gX_I8 *)\"postfx\"", source)
        check = (ROOT / "scripts/gfx_post_reject_check.py").read_text()
        self.assertIn("GX_T_POSTFX_DUMP", check)
        self.assertIn("postfx_*.gxrt", check)
        self.assertNotIn("GX_T_PRESENT_DUMP", check)


if __name__ == "__main__":
    unittest.main()
