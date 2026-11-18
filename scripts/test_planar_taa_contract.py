#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: planar TAA contract — the mirror capture must be unjittered, the TAA
#   feature signature must own the plane layout, and reflected-content motion
#   must reach the resolve as a reactive velocity payload.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
TAA = ROOT / "src/renderer/gfx/taa.c"
VELOCITY = ROOT / "src/renderer/gfx/velocity.c"
VELOCITY_H = ROOT / "src/renderer/gfx/velocity.h"
VELOCITY_FRAG = ROOT / "resources/shader/gfx_velocity.frag"
TAA_FRAG = ROOT / "resources/shader/gfx_taa_resolve.frag"
DRAW = ROOT / "src/renderer/gfx/draw.c"
PLANAR_GATE = ROOT / "scripts/gfx_planar_material_check.py"


class PlanarTAAContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.taa = TAA.read_text()
        cls.velocity = VELOCITY.read_text()
        cls.velocity_h = VELOCITY_H.read_text()
        cls.velocity_frag = VELOCITY_FRAG.read_text()
        cls.taa_frag = TAA_FRAG.read_text()
        cls.draw = DRAW.read_text()
        cls.gate = PLANAR_GATE.read_text()

    def test_feature_signature_owns_planar_layout(self):
        start = self.taa.index("gX_RendererGFX_TAA_FeatureSignature")
        end = self.taa.index("\n}\n", start) + 3
        body = self.taa[start:end]
        for field in ("planarCount", "planarNormal", "planarDist",
                      "planarFilled", "planarBounceIndex", "mirrorPair",
                      "reflectionSource", "excludeFromPlanarCapture"):
            self.assertIn(field, body)
        self.assertIn("TAA_FEATURE_TRACE", self.taa)

    def test_planar_capture_is_unjittered(self):
        self.assertIn("planarJitterZeroed", self.draw)
        self.assertIn("taaJitterLoc", self.draw)
        self.assertIn("(gX_F32v2){0.0f, 0.0f}", self.draw)
        self.assertIn("gfx->taa.jitter", self.draw)

    def test_reflected_motion_uses_reactive_payload(self):
        self.assertIn("planarReactiveLoc", self.velocity_h)
        self.assertIn("uPlanarReactive", self.velocity)
        self.assertIn("uPlanarReactive", self.velocity_frag)
        self.assertIn("4.0 +", self.velocity_frag)
        self.assertIn("planarReactive", self.taa_frag)
        self.assertIn("velocityTap.b >= 4.0", self.taa_frag)
        self.assertIn("if (planarReactive)", self.taa_frag)
        self.assertIn("velocity.planarReactive", self.velocity)

    def test_live_gate_covers_the_moving_reflection(self):
        self.assertIn("make_taa_fixture", self.gate)
        self.assertIn("TAA_FEATURE_TRACE", self.gate)
        self.assertIn("reflected-hit", self.gate)
        self.assertIn("moving reflection left a TAA history trail",
                      self.gate)


if __name__ == "__main__":
    unittest.main()
