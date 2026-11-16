#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the physics water-entry bridge gate: trace
#   parsing, required conditions and source wiring.

import unittest

import physics_water_entry_check as check


class TraceTests(unittest.TestCase):
    def test_parse_physics(self):
        log = ("x\nPHYSICS_WATER_TRACE: entries=3 ripples=3 half=2.95 "
               "center=6.4,-2.4\n")
        trace = check.parse_physics(log)
        self.assertEqual(trace["entries"], 3)
        self.assertEqual(trace["ripples"], 3)
        self.assertAlmostEqual(trace["half"], 2.95)
        self.assertAlmostEqual(trace["center_x"], 6.4)
        self.assertAlmostEqual(trace["center_z"], -2.4)

    def test_missing_physics_trace_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "missing"):
            check.parse_physics("no trace")

    def test_parse_water_and_missing(self):
        log = ("WATER_RIPPLE_TRACE: count=3 heightScale=0.000 "
               "heightAbsSum=0.000000\n")
        trace = check.parse_water(log)
        self.assertEqual(trace["count"], 3)
        self.assertIsNone(check.parse_water("no water trace"))

    def test_parse_wader(self):
        log = ("x\nPHYSICS_WADER_TRACE: steps=3 left=1 right=2 rejected=0 "
               "x=6.40 z=-1.67 yaw=0.00 model=1\n")
        trace = check.parse_wader(log)
        self.assertEqual(trace["steps"], 3)
        self.assertEqual(trace["left"], 1)
        self.assertEqual(trace["right"], 2)
        self.assertEqual(trace["rejected"], 0)
        self.assertEqual(trace["model"], 1)
        self.assertAlmostEqual(trace["z"], -1.67)

    def test_missing_wader_trace_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "missing"):
            check.parse_wader("no wader trace")

    def test_require(self):
        check.require(True, "ok")
        with self.assertRaisesRegex(RuntimeError, "failed"):
            check.require(False, "failed")


class SourceWiringTests(unittest.TestCase):
    def test_source_wiring(self):
        check.source_checks()


if __name__ == "__main__":
    unittest.main()
