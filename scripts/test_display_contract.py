#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I349 slice 6 — display reject/fail hooks are cached in Bloom_Env.
#ai: display-contract test — bloom compose is HDR-only; tonemap is a separate,
#   always-running pass; Raw is a display operator, not a bloom precondition.

from pathlib import Path
import unittest

from gfx_editor_sources import editor_source_text


ROOT = Path(__file__).resolve().parents[1]
BLOOM_FRAG = ROOT / "resources/shader/gfx_bloom_composite.frag"
TONEMAP_FRAG = ROOT / "resources/shader/gfx_tonemap.frag"
BLOOM_C = ROOT / "src/renderer/gfx/bloom.c"
BLOOM_H = ROOT / "src/renderer/gfx/bloom.h"
PIPELINE = ROOT / "src/renderer/gfx/gfx_pipeline.c"
LOAD = ROOT / "src/renderer/gfx/load.c"
SCENE = ROOT / "src/renderer/gfx/scene.c"
STATE = ROOT / "src/renderer/gfx.h"
SCHEMA = ROOT / "src/renderer/gfx/schema.c"
EDITOR = ROOT / "src/tools/gfx/gfx_editor.cpp"
TAA = ROOT / "src/renderer/gfx/taa.c"
UPDATE = ROOT / "src/renderer/gfx/update.c"
RAW_CHECK = ROOT / "scripts/gfx_display_raw_check.py"


class DisplayContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bloom_frag = BLOOM_FRAG.read_text()
        cls.tonemap_frag = TONEMAP_FRAG.read_text()
        cls.bloom_c = BLOOM_C.read_text()
        cls.bloom_h = BLOOM_H.read_text()
        cls.pipeline = PIPELINE.read_text()
        cls.load = LOAD.read_text()
        cls.scene = SCENE.read_text()
        cls.state = STATE.read_text()
        cls.schema = SCHEMA.read_text()
        cls.editor = editor_source_text()
        cls.taa = TAA.read_text()
        cls.raw_check = RAW_CHECK.read_text()

    def test_bloom_compose_has_no_display_math(self):
        for forbidden in ("toneMapACES", "toneMapAgX", "toneMapReinhard",
                          "linearToSrgb", "vignette", "saturation",
                          "contrast", "ditherMode", "enableACES",
                          "enableAgX"):
            self.assertNotIn(forbidden, self.bloom_frag)
        self.assertIn("sceneTex", self.bloom_frag)
        self.assertIn("bloomTex", self.bloom_frag)
        self.assertIn("ssgiTex", self.bloom_frag)

    def test_tonemap_owns_display_and_raw(self):
        for required in ("rawDisplay", "neutralDisplay", "toneMapACES",
                         "toneMapAgX", "toneMapReinhard", "linearToSrgb",
                         "ditherMode", "vignette", "saturation", "contrast"):
            self.assertIn(required, self.tonemap_frag)
        self.assertIn("rawDisplay == 1", self.tonemap_frag)
        self.assertIn("neutralDisplay == 1", self.tonemap_frag)
        self.assertIn("clamp(color * exposure", self.tonemap_frag)

    #ai: GX-I197 — bloom H and V are separate programs; their location
    #   caches must not be shared.
    def test_bloom_h_v_locations_are_per_program(self):
        update = UPDATE.read_text()
        for token in ("blurHInputLoc", "blurHResLoc", "blurHAmountLoc",
                      "blurVInputLoc", "blurVResLoc", "blurVAmountLoc"):
            self.assertIn(token, self.bloom_h)
            self.assertIn(token, update)
        self.assertIn("GX_T_BLOOM_LOCS_TRACE", update)
        self.assertEqual(self.bloom_c.count("gfx->bloom.blurHInputLoc"), 2)
        self.assertEqual(self.bloom_c.count("gfx->bloom.blurVInputLoc"), 2)

    def test_hdr_compose_and_display_pass_are_separate(self):
        self.assertIn("tonemapShader", self.bloom_h)
        self.assertIn("hdrComposite", self.bloom_h)
        self.assertIn("gfx_tonemap.frag", self.load)
        self.assertIn("hdrComposite", self.load)
        self.assertIn("hdrComposite", self.bloom_c)
        self.assertIn("gfx->common.displayFresh = 1", self.bloom_c)
        self.assertNotIn("Bloom_AddSsgi", self.bloom_c)
        #ai: Bloom_Draw now stops at the linear HDR image; the always-running
        #    display pass owns the shared transform used by the ray preview.
        start = self.bloom_c.index("gX_RendererGFX_Bloom_Draw")
        body = self.bloom_c[start:]
        self.assertIn("gfx->common.hdrComposeTarget", body)
        self.assertNotIn("gX_RendererGFX_Display_Draw", body)
        display_start = self.pipeline.index("static gX_I0 Pass_Run_Display")
        display_end = self.pipeline.index(
            "static gX_I0 Pass_Run_Lensflare", display_start)
        display = self.pipeline[display_start:display_end]
        self.assertIn(
            "gX_RendererGFX_Display_Draw(gfx, source->texture, displayTgt)",
            display)
        self.assertIn("DISPLAY_PASS", display)
        helper = self.bloom_c[
            self.bloom_c.index("gX_I1 gX_RendererGFX_Display_Draw("):start]
        self.assertIn("rawDisplay", helper)
        self.assertIn("GX_T_DISPLAY_GL_FAIL", self.bloom_c)
        for token in ("Bloom_Env()->displayGlFail",
                      "gX_RHI_GetDrawFBOActual",
                      "gX_RHI_DRAW_BUFFER0", "DISPLAY_DRAW:"):
            self.assertIn(token, helper)

    def test_explicit_display_routing(self):
        self.assertIn("displayTarget", self.pipeline)
        self.assertIn("displayFresh", self.pipeline)
        self.assertIn("Pass_On_OptionalPost", self.pipeline)
        self.assertIn(
            "gX_RendererGFX_DisplayRouter_Present(gfx->common.displayFresh, displayValid)",
            self.pipeline)
        self.assertIn("displayFresh = 0", self.pipeline)

    def test_raw_state_schema_and_editor(self):
        self.assertIn("ENABLE_RAW_OUTPUT", self.state)
        self.assertIn('"ENABLE_RAW_OUTPUT"', self.schema)
        self.assertIn("Raw", self.editor)
        self.assertIn("Raw look", self.editor)
        self.assertIn(
            "ENABLE_RAW_OUTPUT = gfx->state.ENABLE_RAW_OUTPUT ? 0 : 1",
            self.editor)

    def test_neutral_is_default_and_separate_from_raw_look(self):
        self.assertIn("ENABLE_NEUTRAL_DISPLAY = true", self.load)
        self.assertIn("ENABLE_ACES_TONEMAP = false", self.load)
        self.assertIn("ENABLE_AGX_TONEMAP = false", self.load)
        self.assertIn("ENABLE_NEUTRAL_DISPLAY", self.state)
        self.assertIn('"ENABLE_NEUTRAL_DISPLAY"', self.schema)
        self.assertIn('"Neutral"', self.editor)
        self.assertIn("gfx->state.ENABLE_RAW_OUTPUT = 0;", self.editor)
        self.assertIn("ENABLE_NEUTRAL_DISPLAY", self.taa)

    def test_tonemap_debug_hook_selects_raw_when_off(self):
        self.assertIn("ENABLE_RAW_OUTPUT = t ? 0 : 1", self.scene)

    def test_ldr_route_is_image_gated(self):
        self.assertIn(
            "DISPLAY_ROUTE: hdr=%d ldr=%d producer=%d", self.bloom_c)
        self.assertIn("GX_T_DISPLAY_ROUTE_TRACE", self.bloom_c)
        for token in ("capture_ldr", "--showcase-y2k",
                      "GX_T_DISPLAY_ROUTE_TRACE",
                      'require_route("true_ldr", true_ldr_log, 0, 1, 2)',
                      "unencoded=1 exposure=0 transfer=0",
                      "DISPLAY: raw=", "operator_delta", "GX_NO_AE"):
            self.assertIn(token, self.raw_check)


if __name__ == "__main__":
    unittest.main()
