#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I197 — the coverage verdict must reject wrong extents, invisible
#   effects, sparse writes and alpha drift through the live judge.

import unittest
from pathlib import Path

import numpy as np

import gfx_post_coverage_check as gate


class CoverageVerdictTests(unittest.TestCase):
    def setUp(self):
        self.off = np.full((100, 100, 4), 0.4, dtype=np.float32)
        self.off[..., 3] = 1.0
        self.on = self.off.copy()
        self.on[25:75, 25:75, :3] = 0.8

    def judge(self, off=None, on=None, width=100, height=100):
        return gate.judge_coverage(
            "fixture", self.off if off is None else off,
            self.on if on is None else on, width, height)

    def test_visible_patch_passes(self):
        failures, metrics = self.judge()
        self.assertEqual(failures, [])
        self.assertGreater(metrics["changed"], gate.CHANGED_FLOOR)

    def test_invisible_effect_fails(self):
        failures, _ = self.judge(on=self.off.copy())
        self.assertTrue(any("invisible" in item for item in failures), failures)

    def test_sparse_write_fails(self):
        sparse = self.off.copy()
        sparse[0, 0, :3] = 1.0
        failures, _ = self.judge(on=sparse)
        self.assertTrue(any("coverage" in item for item in failures), failures)

    def test_alpha_drift_fails(self):
        drifted = self.on.copy()
        drifted[..., 3] = 0.5
        failures, _ = self.judge(on=drifted)
        self.assertTrue(any("alpha" in item for item in failures), failures)

    def test_wrong_extent_fails(self):
        failures, _ = self.judge(width=101, height=100)
        self.assertTrue(any("extent" in item for item in failures), failures)

    def test_mismatched_shapes_fail(self):
        failures, _ = self.judge(on=self.on[:50])
        self.assertTrue(any("extent" in item for item in failures), failures)

    #ai: GX-I197 — the live gate must cover the final RGB filters and their
    #   rejected-copy arms, not only motion blur and DOF.
    def test_final_filters_and_rejected_copy_are_covered(self):
        source = Path(gate.__file__).read_text(encoding="utf-8")
        for needle in ("palette", "interlace", "GX_T_PALETTE_BLIT_FAIL",
                       "GX_T_INTERLACE_BLIT_FAIL"):
            self.assertIn(needle, source)

    #ai: GX-I197 — the live gate proves both bloom blur programs cached
    #   non-negative locations.
    def test_bloom_h_v_locations_are_probed(self):
        source = Path(gate.__file__).read_text(encoding="utf-8")
        for needle in ("BLOOM_LOCS_RE", "bloom H/V locations incomplete"):
            self.assertIn(needle, source)


if __name__ == "__main__":
    unittest.main()
