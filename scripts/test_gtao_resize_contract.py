#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: G05 — GTAO's cached final texture is valid only for the current diet
#   epoch and current accumulation/blur targets; resize and scene switches
#   drop it before opaque can bind a stale handle.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
UPDATE = ROOT / "src/renderer/gfx/update.c"
DRAW = ROOT / "src/renderer/gfx/draw.c"
SHADER = ROOT / "src/renderer/gfx/shader.c"
SSAO_H = ROOT / "src/renderer/gfx/ssao.h"
CHECK = ROOT / "scripts/gtao_resize_check.py"
MAKEFILE = ROOT / "Makefile"
GATES = ROOT / "gates.toml"


class GtaoResizeContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.update = UPDATE.read_text()
        cls.draw = DRAW.read_text()
        cls.shader = SHADER.read_text()
        cls.ssao_h = SSAO_H.read_text()
        cls.check = CHECK.read_text()
        cls.makefile = MAKEFILE.read_text()
        cls.gates = GATES.read_text()

    def test_resize_and_scene_switch_drop_the_alias(self):
        start = self.update.index("gX_RendererGFX_RT_ReloadSized(&gfx->ssao.gtaoAccumB")
        end = self.update.index("gX_RendererGFX_RT_ReloadSized(&gfx->ssao.ssgiMap", start)
        block = self.update[start:end]
        self.assertIn("gfx->ssao.gtaoFinalTex = (gX_Texture){0};", block)
        self.assertIn("gfx->ssao.gtaoFinalEpoch = 0;", block)
        scene = self.update.index("if (maindata.masterIndexSwitched)")
        scene_end = self.update.index("gfx->ssao.temporalModesInitialized", scene)
        self.assertIn("gfx->ssao.gtaoFinalEpoch = 0;",
                      self.update[scene:scene_end])
        self.assertIn("gfx->ssao.gtaoFinalTex = (gX_Texture){0};",
                      self.update[scene:scene_end])

    def test_alias_carries_a_generation_and_is_validated(self):
        self.assertIn("gX_U64 gtaoFinalEpoch", self.ssao_h)
        self.assertEqual(self.draw.count(
            "gfx->ssao.gtaoFinalEpoch = gX_RendererGFX_RT_DietEpoch();"), 3)
        self.assertIn("gfx->ssao.gtaoFinalEpoch == gX_RendererGFX_RT_DietEpoch()",
                      self.shader)
        for token in ("gfx->ssao.gtaoAccumA.wrapper.rt.texture.id",
                      "gfx->ssao.gtaoAccumB.wrapper.rt.texture.id",
                      "GX_T_SSAO_BIND_TRACE", "SSAO_BIND frame="):
            self.assertIn(token, self.shader)

    #ai: GX-I197 — rejected GTAO stages must not be committed or published.
    #ai: GX-I197 — AO locations cache per program, not behind the SSGI family.
    def test_ao_locations_cache_per_program(self):
        for token in ("blurLocsCached", "gtaoLocsCached",
                      "gtaoAccumLocsCached", "ssgiLocsCached",
                      "ssgiBlurLocsCached", "ssgiAccumLocsCached"):
            self.assertIn(token, self.ssao_h)
        for token in ("gfx->ssao.blurLocsCached",
                      "gfx->ssao.gtaoLocsCached",
                      "GX_T_SSAO_LOCS_TRACE"):
            self.assertIn(token, self.update)
        for token in ("GX_T_SSGI_SHADER_FAIL", "GTAO_LOCS", "SSGI_HELD"):
            self.assertIn(token, self.check)
        for token in ("GX_T_SSGI_SHADER_FAIL", "SSGI_HELD"):
            self.assertIn(token, self.shader)

    def test_stage_acceptance_is_fail_closed(self):
        for token in ("GX_T_GTAO_GATHER_REJECT_FRAME",
                      "GX_T_GTAO_BLUR_REJECT_FRAME",
                      "GX_T_GTAO_ACCUM_REJECT_FRAME",
                      "GX_T_GTAO_ACCUM_GL_FAIL_FRAME",
                      "gX_RHI_Debug_InjectError",
                      "GTAO_ACCEPT", "accumOk", "blurOk", "gatherOk"):
            self.assertIn(token, self.draw)
        for token in ("rejected GTAO accumulation was committed",
                      "rejected GTAO blur was committed",
                      "rejected GTAO gather was committed",
                      "GTAO GL-error accumulation was committed",
                      "GTAO_ACCEPT"):
            self.assertIn(token, self.check)

    def test_gate_checks_first_bind_and_recovery(self):
        for token in ("first post-resize bind was not the current blur map",
                      "post-resize GTAO bind used a stale handle",
                      "GTAO did not return to a current accumulation target",
                      "GX_RESIZE_TEST_FRAME", "GX_T_SSAO_BIND_TRACE"):
            self.assertIn(token, self.check)
        self.assertIn("gtao-resize-check", self.makefile)
        self.assertIn('script = "gtao_resize_check.py"', self.gates)


if __name__ == "__main__":
    unittest.main()
