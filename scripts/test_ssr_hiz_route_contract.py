#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu
# This file is part of gX. See LICENSE.

#ai: display-free contract for GX-I130. Hi-Z reduction reads a scratch target
#   instead of sampling the attached mip chain; the live gate owns the CPU
#   min oracle and fixed-camera route classification.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
HIZ = ROOT / "resources/shader/gfx_hiz.frag"
SSR = ROOT / "resources/shader/gfx_ssr.frag"
DRAW = ROOT / "src/renderer/gfx/draw.c"
LOAD = ROOT / "src/renderer/gfx/load.c"
UPDATE = ROOT / "src/renderer/gfx/update.c"
SSR_H = ROOT / "src/renderer/gfx/ssr.h"
PIPELINE = ROOT / "src/renderer/gfx/gfx_pipeline.c"
GATE = ROOT / "scripts/ssr_hiz_route_check.py"
MAKEFILE = ROOT / "Makefile"


class SsrHizRouteContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hiz = HIZ.read_text()
        cls.draw = DRAW.read_text()
        cls.load = LOAD.read_text()
        cls.update = UPDATE.read_text()
        cls.ssr_h = SSR_H.read_text()
        cls.pipeline = PIPELINE.read_text()
        cls.gate = GATE.read_text()
        cls.makefile = MAKEFILE.read_text()

    def test_reduction_does_not_sample_the_attached_chain(self):
        self.assertIn("hizScratchTex", self.ssr_h)
        self.assertIn("hizScratchFbo", self.ssr_h)
        self.assertIn("gX_RHI_BindFBO(gfx->ssr.hizScratchFbo)", self.draw)
        self.assertIn("gfx->ssr.hizScratchTex, gX_GFX_TEXUNIT_HIZ", self.draw)
        self.assertIn("gfx->ssr.hizScratchTex.id", self.load)
        self.assertIn("gfx->ssr.hizScratchFbo", self.update)
        self.assertIn("gX_I1 hizScratchFix = 1;", self.draw)
        self.assertIn("GX_SSR_HIZ_SCRATCH", self.draw)
        self.assertIn("GX_SSR_HIZ_LEGACY_FEEDBACK", self.draw)
        self.assertIn("scratch=None", self.gate)
        self.assertIn("HIZ_ISOLATE", self.draw)
        self.assertIn("gX_RHI_Blit(gfx->ssr.hizFbo, gfx->ssr.hizScratchFbo",
                      self.draw)
        self.assertIn("hizScratchMode", self.hiz)
        self.assertIn("hizScratchTex.id", self.update)
        self.assertIn("GX_HIZ_ISOLATE_TRACE", self.gate)
        self.assertIn("isolated_levels", self.gate)
        self.assertIn("feedback=exact", self.gate)

    def test_shader_has_scratch_copy_and_odd_tail_taps(self):
        self.assertIn("else if (mode == 2)", self.hiz)
        self.assertIn("texelFetch(hizMap, ivec2(gl_FragCoord.xy), 0)", self.hiz)
        self.assertIn("base.x + 2 == srcSize.x - 1", self.hiz)
        self.assertIn("base.y + 2 == srcSize.y - 1", self.hiz)
        self.assertIn("base = ivec2(gl_FragCoord.xy) * 2", self.hiz)
        self.assertIn("limitX", self.hiz)
        self.assertIn("limitY", self.hiz)

    def test_native_dump_and_route_hooks_exist(self):
        self.assertIn("GX_HIZ_DUMP", self.draw)
        self.assertIn("'H','I','Z','D','0','0','0','1'", self.draw)
        self.assertIn("GX_T_SSRDEBUG", self.draw)
        self.assertIn("GX_RT_VIEW", self.gate)
        self.assertIn("reduce_level", self.gate)
        self.assertIn("ROUTE_DEBUG_MODES", self.gate)
        self.assertIn("dSelfSurface", SSR.read_text())
        self.assertIn("secondarySelfRejects", SSR.read_text())
        self.assertIn("selfDepthFollow", SSR.read_text())
        self.assertIn("GX_SSR_SELF_FOLLOW", self.draw)
        self.assertIn("GX_SSR_BOUNCES", self.draw)
        self.assertIn("GX_T_SSR_SECONDARY_LEGACY", self.draw)
        self.assertIn("legacy_secondary", self.gate)
        self.assertIn("GX_T_SSR_SECONDARY_LEGACY", self.gate)
        self.assertIn("secondary_self", self.gate)
        self.assertIn("pinned_self", self.gate)
        self.assertIn("beauty_self_pinned", self.gate)
        self.assertIn("inspector-valid", self.gate)
        self.assertIn("inspector-fail", self.gate)
        self.assertIn("rejected SSR march was still inspectable", self.gate)

    def test_inspectors_require_current_capture_or_march(self):
        self.assertIn("gfx->ssr.drewThisFrame", self.pipeline)
        self.assertIn(
            "gX_RendererGFX_Planar_GetCapture(gfx, plane, &capture)",
            self.pipeline)
        self.assertIn("gX_RendererGFX_Planar_GetCapture(gfx,",
                      self.draw)
        self.assertIn("sourcePlane, &sourceCapture", self.draw)

    def test_build_acceptance_is_current_frame(self):
        for token in ("hizFresh", "hizFrame"):
            self.assertIn(token, self.ssr_h)
        for token in ("gX_I1 gX_RendererGFX_SSR_HiZ_Chain",
                      "gfx->ssr.hizFresh = 0",
                      "gfx->ssr.hizFresh = ok",
                      "GX_T_HIZ_SKIP_BUILD", "GX_T_HIZ_SKIP_FRAME",
                      "GX_T_HIZ_FAIL_LEVEL", "GX_T_HIZ_FAIL_FRAME",
                      "HIZ_BUILD:", "gfx_hiz_draw", "gfx->ssr.hizFresh)",
                      "GX_T_SSR_MARCH_FAIL_FRAME", "SSR_MARCH:",
                      "gfx->ssr.drewThisFrame = marchAccepted"):
            self.assertIn(token, self.draw)
        for token in ("gfx->ssr.hizFresh = 0",
                      "GX_T_SSR_COMP_TRACE", "SSR_COMP:"):
            self.assertIn(token, self.pipeline)
        for token in ("check_build_admission", "march-fail",
                      "GX_T_HIZ_FAIL_LEVEL",
                      "GX_T_SSR_MARCH_FAIL_FRAME",
                      "GX_T_SSR_COMP_TRACE"):
            self.assertIn(token, self.gate)

    def test_gate_is_registered(self):
        self.assertIn("ssr-hiz-route-check", self.makefile)
        self.assertIn(
            "test_ssr_hiz_route_contract.py",
            self.makefile
            + (ROOT / "scripts" / "fixtures" / "check_fast_tests.txt").read_text())


if __name__ == "__main__":
    unittest.main()
