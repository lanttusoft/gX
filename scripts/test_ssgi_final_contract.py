#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: P2 — pin SSGI final-alias freshness and rejection handling.
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
SSAO = ROOT / "src/renderer/gfx/ssao.h"
DRAW = ROOT / "src/renderer/gfx/draw.c"
BLOOM = ROOT / "src/renderer/gfx/bloom.c"
GATE = ROOT / "scripts/ssgi_acceptance_check.py"
MAKEFILE = ROOT / "Makefile"
GATES = ROOT / "gates.toml"


class SsgiFinalContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ssao = SSAO.read_text()
        cls.draw = DRAW.read_text()
        cls.bloom = BLOOM.read_text()
        cls.gate = GATE.read_text()
        cls.makefile = MAKEFILE.read_text()
        cls.gates = GATES.read_text()

    def test_final_alias_has_a_frame_stamp(self):
        self.assertIn("ssgiFinalFrame", self.ssao)
        for token in ("GX_T_SSGI_DRAW_REJECT", "SSGI_FINAL:",
                      "ssgiFinalFrame = maindata.frameCount",
                      "gX_RendererGFX_TemporalHistory_RejectPass"):
            self.assertIn(token, self.draw)
        self.assertIn("ssgiFinalFrame == maindata.frameCount", self.bloom)

    def test_gate_and_registration(self):
        for token in ("SSGI_FINAL", "REJECT_FRAME", "accepted",
                      "stage", "tex"):
            self.assertIn(token, self.gate)
        self.assertIn("ssgi-acceptance-check", self.makefile)
        self.assertIn("[gate.ssgi-acceptance]", self.gates)
        self.assertIn('script = "ssgi_acceptance_check.py"', self.gates)


if __name__ == "__main__":
    unittest.main()
