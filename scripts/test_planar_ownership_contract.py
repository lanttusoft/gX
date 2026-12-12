#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GPT-6.2 Sol audit P1 controls: per-frame ownership reset, explicit SSR
#   source precedence, failed-capture freshness, and bounded A/B tag writes.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
DRAW = (ROOT / "src/renderer/gfx/draw.c").read_text()
MODEL = (ROOT / "src/renderer/gfx/model.c").read_text()


class PlanarOwnershipContract(unittest.TestCase):
    def test_ownership_resets_before_the_capture_gate(self):
        reset = DRAW.index("gfx->reflection.planarCount = 0;")
        gate = DRAW.index("if (planarCaptureEnabled)", reset)
        self.assertLess(reset, gate)
        self.assertIn(
            "gfx->reflection.planarCount = 0;\n"
            "    for (gX_I32 plane = 0; plane < GFX_PLANAR_MAX; plane++)\n"
            "        gfx->reflection.planarFilled[plane] = 0;", DRAW)

    def test_ssr_suppression_requires_receiver_ownership(self):
        #ai: GX-I201/GX-I202 — a current pair owns both tagged receivers;
        #    otherwise only the receiver's own validated capture suppresses SSR.
        self.assertIn("gX_I1 receiverPlanarValid = 0;", MODEL)
        self.assertIn("gX_I1 pairCurrent", MODEL)
        self.assertIn("gX_RendererGFX_Mirror_Current(gfx)", MODEL)
        self.assertIn(
            "receiverPlanarValid = gX_RendererGFX_Planar_GetCapture(gfx,", MODEL)
        self.assertIn(
            "if (receiverPlanarValid)\n"
            "            receiveSSR = 0;", MODEL)
        self.assertIn("planarAuxValid ? 1 : 0", DRAW)
        self.assertNotIn("Mirror_Active(gfx))\n                receiverPlanarValid = 1", MODEL)

    def test_model_init_clears_runtime_source_owner(self):
        #ai: GX-I173 — reflectionSource is a built-in-scene runtime flag and is
        #    not serialized. Preset models are added through Model_Init, so the
        #    default must clear a previous scene's fill-only owner.
        start = MODEL.index("gX_I32 gX_RendererGFX_Model_Init(")
        end = MODEL.index("model->params.emissiveColor", start)
        self.assertIn("model->params.reflectionSource = false;",
                      MODEL[start:end])

    def test_explicit_source_is_collected_before_receivers(self):
        start = DRAW.index("if (!needRefl && pairCount != 2)")
        source = DRAW.index("gfx_model_reflection_source(gfx, amodel)", start)
        receivers = DRAW.index("if (gfx->state.ENABLE_PLANAR_REFLECTIONS)",
            source)
        self.assertLess(source, receivers)
        self.assertNotIn("if (pmodel->params.reflectionSource) continue;", DRAW)
        self.assertIn("gfx_model_reflection_source", DRAW)

    def test_failed_fbo_capture_is_rejected_before_freshness(self):
        completeness = DRAW.index("if (!gX_RHI_FBO_IsComplete())")
        freshness = DRAW.index("gfx->reflection.filledThisFrame = true;",
            completeness)
        self.assertLess(completeness, freshness)
        self.assertIn(
            "if (planeIndex == 0)\n"
            "                    gfx->reflection.filledThisFrame = true;", DRAW)

    def test_duplicate_pair_tags_are_bounded(self):
        start = DRAW.index("gX_I1 pairValid = 1;")
        end = DRAW.index("//ai: an explicit SSR auxiliary source", start)
        block = DRAW[start:end]
        self.assertIn("matches != 1", block)
        self.assertIn("pairNormal[tag - 1]", block)
        self.assertNotIn("pairNormal[pairCount]", block)
        self.assertNotIn("pairDist[pairCount]", block)


if __name__ == "__main__":
    unittest.main()
