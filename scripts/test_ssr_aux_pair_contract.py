#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I176 C02 — display-free contract for the tagged pair aux tuple.
"""Pin A-owned pair coefficients and the bounce depth separation."""

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
DRAW = (ROOT / "src/renderer/gfx/draw.c").read_text()
GATE = (ROOT / "scripts/ssr_aux_pair_check.py").read_text()
MANIFEST = (ROOT / "gates.toml").read_text()


class SsrAuxPairContract(unittest.TestCase):
    def test_pair_aux_uses_a_coefficients(self):
        self.assertIn("GX_T_SSR_AUX_PAIR_LEGACY", DRAW)
        self.assertIn("planarDist[0]", DRAW)
        self.assertIn("planarNormal[0]", DRAW)
        self.assertIn("filledThisFrame", DRAW)
        self.assertIn("SSR_AUX_TUPLE", DRAW)

    def test_bounce_depth_stays_shared(self):
        # A private bounce D24 was reverted: it made the two-bounce material
        # floor flat. The shared first-bounce depth claim stays open.
        self.assertNotIn("planar_bounce_depth", DRAW)
        self.assertNotIn("PLANAR_BOUNCE_DEPTH", DRAW)

    def test_pair_gate_is_registered(self):
        self.assertIn("SSR_AUX_TUPLE", GATE)
        self.assertIn("GX_T_SSR_AUX_PAIR_LEGACY", GATE)
        self.assertIn("[gate.ssr-aux-pair]", MANIFEST)


if __name__ == "__main__":
    unittest.main()
