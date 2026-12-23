#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for GX-I164/GX-I156 SSR receiver-F0 response.
import unittest

import ssr_reflection_f0_check as check


ROOT = check.ROOT


class SsrReflectionF0Tests(unittest.TestCase):
    def test_material_target_and_lifetime(self):
        ssr = (ROOT / "src/renderer/gfx/ssr.h").read_text()
        for token in ("materialMap", "materialBufferEnabled", "materialPass",
                      "materialMapFrame", "materialMapLoc", "hasMaterialMapLoc",
                      "receiverF0ResponseLoc",
                      "gX_RendererGFX_SSR_MaterialCurrent"):
            self.assertIn(token, ssr)
        load = (ROOT / "src/renderer/gfx/load.c").read_text()
        self.assertIn("GX_T_REFLECTION_F0", load)
        self.assertIn("materialMap.wrapper.loadingState.loadAsap", load)
        self.assertIn("GX_GFX_RT_UNLOAD(gfx, ssr.materialMap)", load)
        self.assertIn("materialMapFrame = 0", load)
        update = (ROOT / "src/renderer/gfx/update.c").read_text()
        self.assertIn("ssr.materialMap", update)
        self.assertIn("materialMapLoc", update)
        self.assertIn("materialMapFrame = 0", update)
        self.assertIn("receiverF0Response", update)

    def test_prepass_and_ssr_consumption(self):
        draw = (ROOT / "src/renderer/gfx/draw.c").read_text()
        self.assertIn("gX_RendererGFX_SSR_DrawMaterial", draw)
        self.assertIn("gfx->ssr.materialPass = true;", draw)
        self.assertIn("gX_GL_State_Push();", draw)
        self.assertIn("TEXUNIT_SSR_MATERIAL", draw)
        self.assertIn("GX_T_REFLECTION_MATERIAL_BIND", draw)
        self.assertIn("gX_RendererGFX_SSR_MaterialCurrent", draw)
        self.assertIn("receiverF0ResponseLoc", draw)
        self.assertIn("GX_T_MODEL_ZERO_VAO_MATERIAL_FRAME",
                      (ROOT / "src/renderer/gfx/model.c").read_text())
        pipeline = (ROOT / "src/renderer/gfx/gfx_pipeline.c").read_text()
        self.assertIn("gX_RendererGFX_SSR_DrawMaterial(gfx);", pipeline)
        self.assertIn("gfx->ssr.materialF0Enabled", pipeline)
        self.assertIn("gX_RendererGFX_SSR_MaterialCurrent", pipeline)
        self.assertIn("gX_RHI_ONE_MINUS_SRC_ALPHA", pipeline)
        gate = (ROOT / "scripts/ssr_reflection_f0_check.py").read_text()
        self.assertIn("GX_T_MODEL_ZERO_VAO_MATERIAL_FRAME", gate)
        self.assertIn("accepted=0", gate)
        self.assertIn("material consumer admitted rejected F0 pass", gate)
        standard = (ROOT / "resources/shader/standard.frag").read_text()
        self.assertIn("ssrMaterialPass == 1", standard)
        self.assertIn("float(reflectionSource) / 255.0", standard)
        ssr = (ROOT / "resources/shader/gfx_ssr.frag").read_text()
        self.assertIn("uniform sampler2D materialMap;", ssr)
        self.assertIn("receiverF0 = clamp(texture(materialMap, uv).rgb", ssr)
        self.assertIn("fresnelColor", ssr)
        self.assertIn("uniform int   receiverF0Response = 0;", ssr)
        self.assertIn("receiverF0Response == 1", ssr)
        self.assertIn("max(dot(-viewDir, normal), 0.0)", ssr)
        self.assertIn("max(dot(viewDir, normal), 0.0)", ssr)
        self.assertIn("responseRoughness", ssr)
        self.assertIn("responseScale", ssr)
        self.assertIn("if (debugMode == 34)", ssr)

    def test_gate_fixture_and_thresholds(self):
        data = check.fixture(True)
        self.assertTrue(data["state"]["ENABLE_SSR"])
        self.assertFalse(data["state"]["ENABLE_REFLECTIONS"])
        self.assertTrue(all(model["params"]["receiveSSR"]
                            for model in data["models"]))
        self.assertEqual(data["models"][1]["params"]["albedoTint"],
                         [230, 30, 30, 255])
        self.assertLess(check.MAX_RED_UNBOUND, check.MIN_RED_BOUND)
        self.assertGreater(check.MIN_RED_DELTA, 0)
        self.assertGreater(check.MIN_BEAUTY_RATIO_SHIFT, 0)
        self.assertGreater(check.MIN_BEAUTY_MEAN, 0)
        self.assertGreater(check.MIN_BEAUTY_PIXELS, 0)


if __name__ == "__main__":
    unittest.main()
