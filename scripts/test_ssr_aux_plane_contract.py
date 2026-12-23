#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu
# This file is part of gX. See LICENSE.

#ai: display-free contract for GX-I131. One aux RT is valid only for one world
#   plane; multi-plane scenes must not bind it as a generic SSR fallback.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
DRAW = ROOT / "src/renderer/gfx/draw.c"
GATE = ROOT / "scripts/ssr_aux_plane_check.py"
MAKEFILE = ROOT / "Makefile"


class SsrAuxPlaneContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.draw = DRAW.read_text()
        cls.gate = GATE.read_text()
        cls.makefile = MAKEFILE.read_text()

    def test_single_plane_guard_and_trace(self):
        self.assertIn("gfx->reflection.planarCount <= 1", self.draw)
        self.assertIn("SSR_AUX planes=%d enabled=%d filled=%d", self.draw)
        self.assertIn("GX_SSR_AUX_TRACE", self.draw)

    def test_gate_covers_single_and_multi_plane(self):
        self.assertIn('SINGLE = ROOT / "resources" / "tools" / "gfx_reflection_lab.json"',
                      self.gate)
        self.assertIn('MULTI = ROOT / "resources" / "tools" / "axis_mirrors_ssr.json"',
                      self.gate)
        self.assertIn("GX_PLANAR_AUX", self.gate)
        self.assertIn("single_delta", self.gate)
        self.assertIn("multi_delta", self.gate)

    def test_gate_is_registered(self):
        self.assertIn("ssr-aux-plane-check", self.makefile)
        self.assertIn(
            "test_ssr_aux_plane_contract.py",
            self.makefile
            + (ROOT / "scripts" / "fixtures" / "check_fast_tests.txt").read_text())


if __name__ == "__main__":
    unittest.main()
