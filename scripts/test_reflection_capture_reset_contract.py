#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I173 — preset/scene loads must invalidate retained dynamic-cube and
#   probe-grid captures; a previous-scene teapot must not survive in a mirror.
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DRAW = ROOT / "src/renderer/gfx/draw.c"
SCHEMA = ROOT / "src/renderer/gfx/schema.c"
GATE = ROOT / "scripts/reflection_systems_lab_check.py"


class ReflectionCaptureResetContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.draw = DRAW.read_text()
        cls.schema = SCHEMA.read_text()
        cls.gate = GATE.read_text()

    def test_reset_function_deletes_cube_and_probes(self):
        self.assertIn("gX_RendererGFX_Reflection_InvalidateScene", self.draw)
        self.assertIn("gX_RHI_Tex_Delete(gfx->reflection.dynamicCubemap.id)",
                      self.draw)
        self.assertIn("gfx->reflection.cubeReady = false;", self.draw)
        self.assertIn("gfx->reflection.probeCount = 0;", self.draw)
        self.assertIn("gfx->reflection.probesReady = false;", self.draw)
        self.assertIn("REFLECTION_CAPTURE_RESET:", self.draw)

    def test_preset_load_calls_reset(self):
        self.assertIn("gX_RendererGFX_Reflection_InvalidateScene(gfx)",
                      self.schema)
        start = self.schema.index("gX_RendererGFX_IBL_Invalidate(gfx);")
        reset = self.schema.index(
            "gX_RendererGFX_Reflection_InvalidateScene(gfx)", start)
        self.assertGreater(reset, start)

    def test_gate_checks_reset_and_rebake(self):
        self.assertIn("GX_GFX_PRESET_RELOAD", self.gate)
        self.assertIn("REFLECTION_CAPTURE_RESET:", self.gate)
        self.assertIn('stale_log.count("probe grid:") < 2', self.gate)
        self.assertIn("GX_PROBE_GRID", self.gate)


if __name__ == "__main__":
    unittest.main()
