#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: requested 30/60/120/240 Hz frame-rate matrix. This display-free contract
#   keeps the TAA blend/stability rows and the distance-driven wading rows from
#   silently shrinking back to a lower-rate subset.

from pathlib import Path
import unittest

import gfx_temporal_check as temporal
import water_wade_check as wading


ROOT = Path(__file__).resolve().parents[1]


class FpsMatrixContract(unittest.TestCase):
    def test_temporal_matrix_covers_240hz(self):
        self.assertEqual(temporal.FPS_CASES, (30, 60, 120, 240))
        self.assertEqual(set(temporal.FPS_DELTA_TIME),
                         set(temporal.FPS_CASES))
        for fps in temporal.FPS_CASES:
            self.assertAlmostEqual(
                float(temporal.FPS_DELTA_TIME[fps]) * fps, 1.0, places=5)

    def test_temporal_static_and_motion_rows_cover_every_rate(self):
        for fps in temporal.FPS_CASES:
            suffix = "_on" if fps == 60 else f"_{fps}fps"
            for mode in ("static", "spin"):
                name = f"y2k_{mode}_taa{suffix}"
                self.assertIn(name, temporal.CASE_SPECS)
                delta_time = temporal.CASE_SPECS[name][4] or temporal.FIXED_DT
                self.assertAlmostEqual(
                    float(delta_time),
                    float(temporal.FPS_DELTA_TIME[fps]), places=8)

    def test_wading_covers_the_same_matrix(self):
        self.assertEqual(wading.FPS_CASES, temporal.FPS_CASES)

    def test_cpu_weight_cases_and_gate_wiring(self):
        main_tests = (ROOT / "src/main_tests.c").read_text()
        makefile = (ROOT / "Makefile").read_text()
        gates = (ROOT / "gates.toml").read_text()
        self.assertIn('"240 Hz static floor"', main_tests)
        self.assertIn('"240 Hz authored"', main_tests)
        self.assertIn(
            "test_fps_matrix.py",
            makefile
            + (ROOT / "scripts" / "fixtures" / "check_fast_tests.txt").read_text())
        self.assertIn("temporal audit gate: 30/60/120/240 Hz", gates)
        self.assertIn("30/60/120/240 fps repeat", gates)


if __name__ == "__main__":
    unittest.main()
