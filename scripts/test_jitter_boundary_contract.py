#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I176 C09 — display-free contract for shared jitter and planar aspect.
"""Pin active-jitter consumers and the unjittered planar-sky policy."""

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
DRAW = (ROOT / "src/renderer/gfx/draw.c").read_text()
CONTACT = (ROOT / "src/renderer/gfx/contact.c").read_text()
GATE = (ROOT / "scripts/jitter_boundary_check.py").read_text()
MANIFEST = (ROOT / "gates.toml").read_text()
MAKEFILE = (ROOT / "Makefile").read_text()


class JitterBoundaryContract(unittest.TestCase):
    def test_water_and_ao_use_the_shared_projection(self):
        self.assertIn("gfx_projection_jittered(gfx, waterLegacy)", DRAW)
        self.assertIn("gfx_projection_jittered(gfx, aoLegacy)", DRAW)
        self.assertIn("GX_T_WATER_LEGACY_JITTER", DRAW)
        self.assertIn("GX_T_AO_LEGACY_JITTER", DRAW)
        self.assertIn("JITTER_BOUNDARY: path=ssgi", DRAW)
        self.assertIn("JITTER_BOUNDARY: path=gtao", DRAW)
        self.assertIn("JITTER_BOUNDARY: path=water", DRAW)
        self.assertIn("gX_Matrix_Multiply(proj, jitter)", CONTACT)
        self.assertIn("JITTER_BOUNDARY: path=contact", CONTACT)

    def test_planar_sky_uses_scene_aspect(self):
        self.assertIn("target aspect %dx%d != scene %dx%d", DRAW)
        self.assertIn("PLANAR_SKY_EXTENT", DRAW)
        self.assertIn("PLANAR_SKY_EXTENT", GATE)
        self.assertIn("planar sky extent mismatch", GATE)
        self.assertIn("intentionally unjittered", DRAW)

    def test_gate_is_registered(self):
        self.assertIn("[gate.jitter-boundary]", MANIFEST)
        self.assertIn("jitter-boundary-check", MAKEFILE)
        self.assertIn("JITTER_BOUNDARY_CHECK", GATE)
        self.assertIn("legacy=water0/ao0", GATE)


if __name__ == "__main__":
    unittest.main()
