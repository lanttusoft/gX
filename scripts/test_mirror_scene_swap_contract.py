#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I202 — display-free controls for mirror history invalidation at a
#   scene/preset boundary.
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MIRROR = (ROOT / "src/renderer/gfx/mirror.c").read_text()
DRAW = (ROOT / "src/renderer/gfx/draw.c").read_text()
GATE = (ROOT / "scripts/mirror_scene_swap_check.py").read_text()
MANIFEST = (ROOT / "gates.toml").read_text()
MAKEFILE = (ROOT / "Makefile").read_text()


class MirrorSceneSwapContract(unittest.TestCase):
    def test_invalidate_resets_history_and_admission(self):
        start = MIRROR.index("gX_I0 gX_RendererGFX_Mirror_Invalidate")
        end = MIRROR.index("gX_I0 gX_RendererGFX_Mirror_BeginFrame", start)
        block = MIRROR[start:end]
        for token in ("lastVP", "lastFrame = 0", "lastPairValid = 0",
                      "historyValid = 0", "freshValidA = 0",
                      "freshValidB = 0", "renderingPlane = -1"):
            self.assertIn(token, block)

    def test_scene_invalidation_calls_mirror_reset(self):
        start = DRAW.index("gX_I0 gX_RendererGFX_Reflection_InvalidateScene")
        end = DRAW.index("gX_I0 gX_RendererGFX_Planar_DepthCleanup", start)
        self.assertIn("gX_RendererGFX_Mirror_Invalidate(gfx)",
                      DRAW[start:end])

    def test_gate_uses_preset_swap_and_clear(self):
        for token in ("GX_GFX_PRESET_RELOAD", "GX_GFX_PRESET_RELOAD_FRAME",
                      "history cleared", "cold_red", "swap_red"):
            self.assertIn(token, GATE)
        self.assertIn("[gate.mirror-scene-swap]", MANIFEST)
        self.assertIn("mirror-scene-swap-check", MAKEFILE)


if __name__ == "__main__":
    unittest.main()
