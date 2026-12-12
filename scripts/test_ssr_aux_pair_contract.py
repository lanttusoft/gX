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
MODEL = (ROOT / "src/renderer/gfx/model.c").read_text()
MIRROR = (ROOT / "src/renderer/gfx/mirror.c").read_text()
REFLECTION = (ROOT / "src/renderer/gfx/reflection.h").read_text()
GATE = (ROOT / "scripts/ssr_aux_pair_check.py").read_text()
MIRROR_GATE = (ROOT / "scripts/mirror_check.py").read_text()
MANIFEST = (ROOT / "gates.toml").read_text()


class SsrAuxPairContract(unittest.TestCase):
    def test_pair_aux_uses_a_coefficients(self):
        self.assertIn("GX_T_SSR_AUX_PAIR_LEGACY", DRAW)
        self.assertIn("planarDist[0]", DRAW)
        self.assertIn("planarNormal[0]", DRAW)
        self.assertIn("filledThisFrame", DRAW)
        self.assertIn("SSR_AUX_TUPLE", DRAW)

    def test_bounce_depth_is_private_and_bound(self):
        #ai: the bounce image must not overwrite the receiver's first-bounce
        #    D24, and the consumer must bind the bounce's own depth.
        self.assertIn("planarBounceDepthTex", REFLECTION)
        self.assertIn("planar_bounce_depth", DRAW)
        self.assertIn("PLANAR_BOUNCE_DEPTH", DRAW)
        self.assertIn("GX_T_PLANAR_BOUNCE_LEGACY", MODEL)
        self.assertIn("PLANAR_BIND_DEPTH", MODEL)
        self.assertIn("planarBounceDepthTex", MODEL)

    def test_forward_pair_requires_current_complete_capture(self):
        #ai: GX-I201 — existence-only Mirror_Active is not enough for a
        #    forward consumer. Both fresh sides, current commit and aspect
        #    must hold, and the odd-resize arm must observe pair_current=0.
        for token in ("gX_RendererGFX_Mirror_Current",
                      "freshValidA", "freshValidB",
                      "lastFrame != maindata.frameCount",
                      "planeB->texture.width * height"):
            self.assertIn(token, MIRROR)
        self.assertIn("gX_RendererGFX_Mirror_Current(gfx)", MODEL)
        self.assertIn("pair_current", MIRROR_GATE)
        self.assertIn("641x479", MIRROR_GATE)

    def test_pair_history_tracks_planes_and_mvps(self):
        #ai: a moved/turned tagged slab must not reuse the other side's old
        #    history or the current plane MVP.
        self.assertIn("GX_T_MIRROR_PAIR_MOVE", GATE)
        self.assertIn("GX_T_MIRROR_PAIR_HISTORY_LEGACY", MIRROR)
        self.assertIn("lastNormalA", MIRROR)
        self.assertIn("lastDistA", MIRROR)
        self.assertIn("histMvpA", MIRROR)
        self.assertIn("plane/continuity change", MIRROR)
        self.assertIn("GX_T_MIRROR_PAIR_HISTORY_LEGACY", GATE)
        #ai: a failed side clears both histories rather than committing half.
        self.assertIn("freshValidA", MIRROR)
        self.assertIn("freshValidB", DRAW)
        self.assertIn("incomplete pair capture", MIRROR)

    def test_pair_gate_is_registered(self):
        self.assertIn("SSR_AUX_TUPLE", GATE)
        self.assertIn("GX_T_SSR_AUX_PAIR_LEGACY", GATE)
        self.assertIn("SSR_RECEIVER", GATE)
        self.assertIn("GX_T_SSR_RECEIVER_TRACE", GATE)
        self.assertIn("[gate.ssr-aux-pair]", MANIFEST)


if __name__ == "__main__":
    unittest.main()
