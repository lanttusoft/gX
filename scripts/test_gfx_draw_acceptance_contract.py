#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: P1-2 — pin the draw-acceptance return path and the display/FXAA rejects.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
RHI_H = ROOT / "src/rhi/rhi.h"
RHI_DRAW = ROOT / "src/rhi/gl_draw.c"
DRAWING_H = ROOT / "src/wrappers/drawing.h"
DRAWING_C = ROOT / "src/wrappers/drawing.c"
BLOOM = ROOT / "src/renderer/gfx/bloom.c"
PIPELINE = ROOT / "src/renderer/gfx/gfx_pipeline.c"
CHECK = ROOT / "scripts/gfx_draw_acceptance_check.py"
MAKEFILE = ROOT / "Makefile"
GATES = ROOT / "gates.toml"


class DrawAcceptanceContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rhi_h = RHI_H.read_text()
        cls.rhi_draw = RHI_DRAW.read_text()
        cls.drawing_h = DRAWING_H.read_text()
        cls.drawing_c = DRAWING_C.read_text()
        cls.bloom = BLOOM.read_text()
        cls.pipeline = PIPELINE.read_text()
        cls.check = CHECK.read_text()
        cls.makefile = MAKEFILE.read_text()
        cls.gates = GATES.read_text()

    def test_rhi_draw_arrays_returns_acceptance(self):
        self.assertIn("gX_I1 gX_RHI_DrawArrays", self.rhi_h)
        self.assertIn("gX_I1 gX_RHI_DrawArrays", self.rhi_draw)
        self.assertIn(
            'if (!gX_RHI_Validate_PreDraw("DrawArrays")) return 0;',
            self.rhi_draw)
        self.assertIn("return 1;", self.rhi_draw)

    def test_screen_quad_returns_acceptance(self):
        self.assertIn("gX_I1 gX_Drawing_DrawScreenQuad", self.drawing_h)
        self.assertIn("gX_I1 gX_Drawing_DrawScreenQuad", self.drawing_c)
        for token in ("s_rejectNextScreenQuad",
                      "gX_Drawing_RejectNextScreenQuad",
                      "gX_RHI_VAO_Delete(vao)",
                      "gX_RHI_Buffer_Delete(vbo)",
                      "gX_I1 accepted = gX_RHI_DrawArrays",
                      "return accepted;"):
            self.assertIn(token, self.drawing_c)

    def test_tonemap_reject_does_not_publish(self):
        for token in ("GX_T_DISPLAY_DRAW_REJECT",
                      "gX_Drawing_RejectNextScreenQuad",
                      "gX_I1 accepted = gX_Drawing_DrawScreenQuad",
                      "DISPLAY: tonemap draw rejected",
                      "return accepted;"):
            self.assertIn(token, self.bloom)

    def test_fxaa_reject_retains_source(self):
        for token in ("GX_T_FXAA_DRAW_REJECT",
                      "gX_I1 fxaaAccepted",
                      "fxaaAccepted = gX_Drawing_DrawScreenQuad",
                      "if (fxaaAccepted) {",
                      "DISPLAY: FXAA draw rejected"):
            self.assertIn(token, self.pipeline)
        self.assertIn("GX_T_PRESENT_DUMP", self.pipeline)

    def test_bloom_compose_rejects_retained_scratch(self):
        for token in ("GX_T_BLOOM_COMPOSE_FAIL_FRAME", "composeAccepted",
                      "composePublished", "bloomPassesOk",
                      "BLOOM_COMPOSE: frame=", "meterAccepted",
                      "meterRead"):
            self.assertIn(token, self.bloom)
        for token in ("bloom_compose_reject", "BLOOM_COMPOSE: frame=20 "
                      "accepted=0 passes=1", "retained HDR scratch"):
            self.assertIn(token, self.check)

    def test_gate_and_wiring(self):
        for token in ("GX_T_DISPLAY_DRAW_REJECT", "GX_T_FXAA_DRAW_REJECT",
                      "GX_T_PRESENT_DUMP", "rejected tonemap published",
                      "rejected FXAA promoted", "DISPLAY_PASS",
                      "DISPLAY_ROUTE", "hdr=1 ldr=1 producer=1"):
            self.assertIn(token, self.check)
        self.assertIn("DISPLAY_ROUTE: hdr=%d ldr=%d producer=%d", self.bloom)
        self.assertIn("gfx-draw-acceptance-check", self.makefile)
        self.assertIn("[gate.gfx-draw-acceptance]", self.gates)
        self.assertIn('script = "gfx_draw_acceptance_check.py"', self.gates)


if __name__ == "__main__":
    unittest.main()
