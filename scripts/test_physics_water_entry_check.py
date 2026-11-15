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

    def test_require(self):
        check.require(True, "ok")
        with self.assertRaisesRegex(RuntimeError, "failed"):
            check.require(False, "failed")


class SourceWiringTests(unittest.TestCase):
    def test_source_wiring(self):
        check.source_checks()


if __name__ == "__main__":
    unittest.main()
