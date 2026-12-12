#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I202 — tagged pair exclusivity and incomplete-pair aux controls.
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DRAW = ROOT / "src/renderer/gfx/draw.c"
GATE = ROOT / "scripts/reflection_pair_mixed_check.py"
AUX_GATE = ROOT / "scripts/ssr_aux_pair_check.py"
GATES = ROOT / "gates.toml"
MAKEFILE = ROOT / "Makefile"


class ReflectionPairMixedContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.draw = DRAW.read_text()
        cls.gate = GATE.read_text()
        cls.aux_gate = AUX_GATE.read_text()
        cls.gates = GATES.read_text()
        cls.makefile = MAKEFILE.read_text()

    def test_mixed_pair_fails_closed_to_regular_captures(self):
        for token in ("pairMixed",
                      "tagged pair requires an exclusive A/B scene",
                      "pairCount == 2 && pmodel->params.mirrorPair > 0"):
            self.assertIn(token, self.draw)

    def test_pair_aux_requires_a_current_pair(self):
        self.assertIn(
            "planarPairAux = gfx->reflection.planarCount == 0\n"
            "                && gX_RendererGFX_Mirror_Current(gfx);",
            self.draw)

    def test_aux_gate_pins_the_incomplete_pair_arm(self):
        for token in ("odd_resize", "incomplete pair still supplied SSR aux",
                      "valid=", "SSR_AUX"):
            self.assertIn(token, self.aux_gate)

    def test_mixed_gate_pins_control_and_fallback(self):
        for token in ("pair_control", "pair_mixed", "MIXED_WARNING",
                      "control_history", "mixed_planes", "mixed_history",
                      "{0, 1, 2}"):
            self.assertIn(token, self.gate)
        for token in ("pair_mixed_reject", "GX_T_PLANAR_CAPTURE_FAIL",
                      "rejected_planes", "rejected_history", "reason=failed"):
            self.assertIn(token, self.gate)
        self.assertIn("[gate.reflection-pair-mixed]", self.gates)
        self.assertIn("reflection_pair_mixed_check.py", self.gates)
        self.assertIn('tier = ["diagnostic"]', self.gates)
        self.assertIn("reflection-pair-mixed-check", self.makefile)


if __name__ == "__main__":
    unittest.main()
