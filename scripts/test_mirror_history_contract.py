#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I201 — pair-history correspondence contract. The A view's B
#   counterpart samples histA (the previous A capture); the B view's A
#   counterpart samples histB. The swap hook is a control, not production.
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DRAW = ROOT / "src/renderer/gfx/draw.c"
MIRROR = ROOT / "src/renderer/gfx/mirror.c"
GATE = ROOT / "scripts/mirror_check.py"
GATES = ROOT / "gates.toml"


class MirrorHistoryContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.draw = DRAW.read_text()
        cls.mirror = MIRROR.read_text()
        cls.gate = GATE.read_text()
        cls.gates = GATES.read_text()

    def test_counterpart_maps_capture_to_its_own_history(self):
        self.assertIn(
            "other = (rmodel->params.mirrorPair == 1) ? 1 : 0;", self.draw)
        self.assertIn("GX_T_MIRROR_HISTORY_SWAP", self.draw)
        self.assertIn("GX_T_MIRROR_HISTORY_TRACE", self.draw)
        self.assertIn("MIRROR_HISTORY: frame=", self.draw)
        self.assertIn("gX_RendererGFX_Mirror_HistTex(gfx, other)", self.draw)

    def test_commit_copies_fresh_to_matching_history(self):
        self.assertIn(
            "? &mirror->freshB.wrapper.rt : &gfx->reflection.planar.wrapper.rt;",
            self.mirror)
        self.assertIn(
            "? &mirror->histB.wrapper.rt : &mirror->histA.wrapper.rt;",
            self.mirror)

    def test_rejected_feedback_clears_both_histories(self):
        for token in ("GX_T_MIRROR_FEEDBACK_REJECT", "feedbackOk",
                      "history cleared (feedback rejected)"):
            self.assertIn(token, self.mirror)
        for token in ("GX_T_MIRROR_FEEDBACK_REJECT",
                      "pair_history_reject",
                      "history cleared (feedback rejected)",
                      "frame 41 did not recover the pair mapping"):
            self.assertIn(token, self.gate)

    def test_gate_pins_mapping_and_swap_control(self):
        for token in ("HISTORY_RE", "history_trace", "history_mapping",
                      "expected_history", "expected_swap",
                      "pair history mapping wrong",
                      "pair history swap control wrong"):
            self.assertIn(token, self.gate)
        self.assertIn("[gate.mirror]", self.gates)
        self.assertIn("test_mirror_history_contract.py", self.gates)


if __name__ == "__main__":
    unittest.main()
