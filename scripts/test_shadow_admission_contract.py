#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for L05 shadow production stamps and consumer wiring.
import tempfile
import unittest
from pathlib import Path

import shadow_admission_check as check
from water_ripple_check import compile_run


ROOT = check.ROOT


class ShadowAdmissionTests(unittest.TestCase):
    def test_frame_current_predicate(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-shadow-admit-", dir="/tmp/opencode") as temporary:
            source = (ROOT / "src/renderer/gfx/light.h").read_text()
            start = source.index(
                "static inline gX_I1 gX_RendererGFX_Shadow_FrameCurrent")
            end = source.index("\n}", start) + 2
            function = source[start:end]
            harness = r'''
#include <assert.h>
typedef int gX_I1; typedef unsigned long long gX_U64;
''' + function + r'''
int main(void) {
    assert(gX_RendererGFX_Shadow_FrameCurrent(0, 0) == 0);
    assert(gX_RendererGFX_Shadow_FrameCurrent(0, 5) == 0);
    assert(gX_RendererGFX_Shadow_FrameCurrent(5, 5) == 1);
    assert(gX_RendererGFX_Shadow_FrameCurrent(4, 5) == 0);
    assert(gX_RendererGFX_Shadow_FrameCurrent(5, 4) == 0);
    assert(gX_RendererGFX_Shadow_FrameCurrent(~0ULL, ~0ULL) == 1);
}
'''
            compile_run(Path(temporary), "frame_current", harness)

    def test_producer_stamps_only_after_writes(self):
        draw = (ROOT / "src/renderer/gfx/draw.c").read_text()
        stamp = "gfx->shadowState.pointFrame[lightIdx] = maindata.frameCount;"
        self.assertGreaterEqual(draw.count(stamp), 2)
        start = draw.index("gX_RendererGFX_PointShadow_Draw")
        layered = draw.index(stamp, start)
        self.assertGreater(layered, draw.index("if (accepted) {", start))
        legacy = draw.index(stamp, layered + len(stamp))
        self.assertGreater(legacy, draw.rindex("if (accepted) {", start, legacy))
        csm = draw.index("gfx->shadowState.sunCascades = admitted;")
        self.assertGreater(
            csm,
            draw.rindex("gX_RendererGFX_Render_Draw(&gfx->first, gfx);",
                        draw.index("gX_RendererGFX_Draw_Shadow"),
                        csm))
        self.assertIn("gfx->shadowState.sunCascades = 0;", draw)
        single = draw.index("gfx->shadowState.sunCascades = 1;")
        self.assertGreater(
            single,
            draw.index("gX_RendererGFX_Render_Draw(&gfx->first, gfx);",
                       draw.index("GX_PROFILE_ZONE_BEGIN(\"gfx:shadow\")")))
        for token in ("GX_T_SHADOW_FAIL_SUN_LAYER",
                      "GX_T_SHADOW_FAIL_POINT_SLOT",
                      "GX_T_SHADOW_FAIL_POINT_FACE",
                      "gfx_shadow_fbo_complete",
                      "gX_RHI_Validate_DrawRejects",
                      "SUN_SHADOW_BUILD", "POINT_SHADOW_BUILD"):
            self.assertIn(token, draw)
        self.assertIn('gfx_shadow_skip_from("GX_T_SHADOW_SKIP_SUN")', draw)
        self.assertIn('gfx_shadow_skip_from("GX_T_SHADOW_SKIP_POINT")', draw)
        (ROOT / "src/renderer/gfx.c").read_text().index(
            "memset(&gfx->shadowState, 0, sizeof(gfx->shadowState));")

    def test_layer_rejection_controls(self):
        validate_c = (ROOT / "src/rhi/rhi_validate.c").read_text()
        validate_h = (ROOT / "src/rhi/rhi_validate.h").read_text()
        self.assertIn("gX_RHI_Validate_DrawRejects", validate_c)
        self.assertIn("gX_U32 gX_RHI_Validate_DrawRejects", validate_h)
        self.assertGreaterEqual(validate_c.count("g_drawRejects++;"), 2)
        gate = (ROOT / "scripts/shadow_admission_check.py").read_text()
        for token in ("GX_T_SHADOW_FAIL_SUN_LAYER",
                      "GX_T_SHADOW_FAIL_POINT_SLOT",
                      "GX_T_SHADOW_FAIL_POINT_FACE",
                      "SUN_SHADOW_BUILD", "POINT_SHADOW_BUILD",
                      "surface=2", "source=2", "valid_far_max",
                      "point_pair_fixture", "slots=2"):
            self.assertIn(token, gate)

    def test_consumers_require_current_production(self):
        shader = (ROOT / "src/renderer/gfx/shader.c").read_text()
        fog = (ROOT / "src/renderer/gfx/fog_volume.c").read_text()
        self.assertIn("gfx->shadowState.sunRequested", fog)
        self.assertIn("requested > sourceCascades", fog)
        terrain = (ROOT / "src/renderer/gfx/terrain.c").read_text()
        self.assertIn("gfx->shadowState.sunCascades", terrain)
        self.assertIn("gfx->shadowState.sunVP", terrain)
        self.assertIn("gX_RendererGFX_Shadow_FrameCurrent(\n"
                      "        gfx->shadowState.sunFrame, shadowFrame)", shader)
        self.assertIn("(gfx->state.ENABLE_SHADOWS && sunShadowCurrent) ? 1 : 0",
                      shader)
        self.assertIn("shader->locations.cascadeCountLoc, sunShadowCascades",
                      shader)
        self.assertGreaterEqual(
            shader.count("gX_RendererGFX_Shadow_FrameCurrent(\n"
                         "                    gfx->shadowState.pointFrame["),
            1)
        self.assertIn("gX_RendererGFX_Shadow_FrameCurrent(\n"
                      "                    gfx->shadowState.pointFrame[slot], "
                      "shadowFrame)", shader)
        update = (ROOT / "src/renderer/gfx/update.c").read_text()
        self.assertIn('getenv("GX_T_CSM_STORAGE")', update)
        pipeline = (ROOT / "src/renderer/gfx/gfx_pipeline.c").read_text()
        self.assertIn("gX_RendererGFX_Shadow_TraceAdmission(gfx);", pipeline)

    def test_point_shadow_capacity_and_retry_witnesses(self):
        gate = (ROOT / "scripts/shadow_admission_check.py").read_text()
        for token in (
                "GX_T_POINT_SHADOW_MAX_LAYERS",
                "GX_T_POINT_SHADOW_PLACEHOLDER_FIRST",
                "GX_T_POINT_SHADOW_STORAGE_FAIL_ONCE",
                "GX_T_POINT_SHADOW_FBO_FAIL_ONCE",
                "POINT_SHADOW_LIMIT: max_layers=256 admitted_lights=42",
                "point shadow array created: 512x512 layers=252",
                "POINT_SHADOW_LIMIT: max_layers=6 admitted_lights=1",
                "point shadow array created: 512x512 layers=6 tex=",
                "POINT_SHADOW_LIMIT: max_layers=5 admitted_lights=0",
                "point shadow placeholder created: 8x8 layers=1",
                "candidate rejected reason=storage",
                "candidate rejected reason=fbo",
                "keeping=placeholder",
                "point cap5 fallback",
                "point retry"):
            self.assertIn(token, gate)

    def test_fixtures_keep_shadow_state_isolated(self):
        sun = check.fixture(False, True, 1)
        self.assertTrue(sun["state"]["ENABLE_SHADOWS"])
        self.assertFalse(sun["state"]["ENABLE_POINT_SHADOWS"])
        self.assertEqual(sun["csm"]["cascadeCount"], 1)
        point = check.fixture(True, True)
        self.assertFalse(point["state"]["ENABLE_SHADOWS"])
        self.assertTrue(point["state"]["ENABLE_POINT_SHADOWS"])
        self.assertTrue(point["lights"][0]["castShadows"])


if __name__ == "__main__":
    unittest.main()
