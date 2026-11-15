#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the wading-source gate: fixture, trace parsing,
#   required conditions and source wiring.

import unittest

import water_wade_check as check


class FixtureTests(unittest.TestCase):
    def test_fixture_sets_flat_bounded_water(self):
        document = check.fixture()
        water = document["water"]
        self.assertEqual(water["poolHalfSize"], 6.0)
        self.assertEqual(water["waveCount"], 0)
        self.assertEqual(water["automaticRipples"], False)
        self.assertEqual(document["state"]["ENABLE_WATER"], True)
        self.assertEqual(document["state"]["ENABLE_SSR"], False)


class TraceTests(unittest.TestCase):
    def test_parse_trace(self):
        log = ("x\nWATER_WADE_TRACE: time=0.983 x=1.933 steps=5 left=2 "
               "right=3 rejected=0 audio=5 phase=0.244 spawned=0\n")
        trace = check.parse_trace(log)
        self.assertEqual(trace["steps"], 5)
        self.assertEqual(trace["left"], 2)
        self.assertEqual(trace["right"], 3)
        self.assertEqual(trace["rejected"], 0)
        self.assertEqual(trace["audio"], 5)
        self.assertAlmostEqual(trace["x"], 1.933)

    def test_missing_trace_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "missing"):
            check.parse_trace("no trace")

    def test_require(self):
        check.require(True, "ok")
        with self.assertRaisesRegex(RuntimeError, "failed"):
            check.require(False, "failed")


class SourceWiringTests(unittest.TestCase):
    def test_source_wiring(self):
        check.source_checks()


if __name__ == "__main__":
    unittest.main()
