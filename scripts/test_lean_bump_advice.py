#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I203 — report-only decision controls for lean bump advice. No cap or
#   baseline writes are exercised here.
import unittest

from lean_bump_advice import advise, rationale_draft


class LeanBumpAdviceTests(unittest.TestCase):
    def test_fit_keeps_the_reserve(self):
        result = advise(1000, 1000, 100000, 100, 100, 10000, "core",
                        reserve=1000)
        self.assertEqual(result["decision"], "fit")
        self.assertEqual(result["headroom"], 99000)

    def test_low_headroom_reclaims(self):
        result = advise(99900, 100000, 100000, 100, 100, 10000, "core",
                        reserve=1000)
        self.assertEqual(result["decision"], "reclaim")

    def test_optional_reduction_still_reclaims_a_low_reserve(self):
        result = advise(99900, 100000, 100000, 100, 100, 10000,
                        "optional-authoring", reserve=1000)
        self.assertEqual(result["decision"], "reclaim")

    def test_optional_goes_to_profile(self):
        for tier in ("optional-authoring", "optional-diagnostics", "test"):
            result = advise(5000, 4000, 100000, 100, 100, 10000, tier,
                            reserve=1000)
            self.assertEqual(result["decision"], "profile")

    def test_core_growth_is_a_bump_candidate(self):
        result = advise(5000, 4000, 100000, 100, 100, 10000, "core",
                        reserve=1000)
        self.assertEqual(result["decision"], "bump-candidate")
        self.assertEqual(result["delta"], 1000)

    def test_over_cap_is_not_a_bump(self):
        result = advise(100001, 100000, 100000, 100, 100, 10000, "core")
        self.assertEqual(result["decision"], "over-cap")

    def test_unknown_growth_is_classified(self):
        result = advise(5000, 4000, 100000, 100, 100, 10000, "unknown",
                        reserve=1000)
        self.assertEqual(result["decision"], "classify")

    def test_rationale_carries_measurements_and_alternatives(self):
        result = advise(5000, 4000, 100000, 100, 100, 10000, "core",
                        reserve=1000)
        draft = rationale_draft(result, "a core feature", "abc123",
                                "deadbeef", "reclaim and profile checks")
        for token in ("+1000 B payload", "base 4000", "abc123", "deadbeef",
                      "reclaim and profile checks", "baseline is unchanged"):
            self.assertIn(token, draft)


if __name__ == "__main__":
    unittest.main()
