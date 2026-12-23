#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for GX-I165 unified reflection source map.
import struct
import tempfile
import unittest
from pathlib import Path

import numpy as np

import reflection_source_map_check as check


ROOT = check.ROOT


class ReflectionSourceMapTests(unittest.TestCase):
    def test_target_lifetime_and_env(self):
        ssr = (ROOT / "src/renderer/gfx/ssr.h").read_text()
        for token in ("sourceMap", "sourceMapEnabled", "materialF0Enabled",
                      "sourceMapShader", "sourceMapMaterialLoc",
                      "sourceMapHasSsrLoc", "sourceMapResLoc",
                      "sourceMapRouteLoc", "sourceMapHasRouteLoc"):
            self.assertIn(token, ssr)
        load = (ROOT / "src/renderer/gfx/load.c").read_text()
        self.assertIn("GX_T_REFLECTION_SOURCE_MAP", load)
        self.assertIn("GX_T_REFLECTION_F0", load)
        self.assertIn("materialF0Enabled", load)
        self.assertIn("sourceMap.wrapper.loadingState.loadAsap", load)
        self.assertIn("GX_GFX_RT_UNLOAD(gfx, ssr.sourceMap)", load)
        update = (ROOT / "src/renderer/gfx/update.c").read_text()
        self.assertIn("ssr.sourceMap", update)
        self.assertIn("sourceMapShader", update)
        self.assertIn("sourceMapEnabled", update)

    def test_resolve_pass_and_source_stats(self):
        pipeline = (ROOT / "src/renderer/gfx/gfx_pipeline.c").read_text()
        self.assertIn("PASS_REFLECTION_SOURCE", pipeline)
        self.assertIn('"reflection_source"', pipeline)
        self.assertIn("Pass_Run_ReflectionSource", pipeline)
        self.assertIn("REFLECTION_SOURCE_MAP:", pipeline)
        self.assertIn("fallback=%u", pipeline)
        self.assertIn("GX_T_REFLECTION_SOURCE_STATS", pipeline)
        self.assertIn("gX_GL_State_Push();", pipeline)
        self.assertIn("gX_RendererGFX_SSR_DrawMaterial(gfx);", pipeline)
        self.assertIn("gfx->ssr.sourceMapEnabled", pipeline)

    def test_material_binding_is_f0_only(self):
        draw = (ROOT / "src/renderer/gfx/draw.c").read_text()
        self.assertIn("gfx->ssr.materialF0Enabled", draw)
        self.assertIn("gfx->ssr.materialBufferEnabled", draw)
        self.assertIn("ssrMaterialPassLoc, 0", draw)
        self.assertIn("ssrNormalPassLoc, 0", draw)
        self.assertIn("materialRender.skipOcclusion = true;", draw)
        render = (ROOT / "src/renderer/gfx/gfx_render.c").read_text()
        self.assertIn("render->skipOcclusion", render)
        self.assertIn("gX_RendererGFX_Model_Draw(model, gfx", render)

    def test_source_map_shader_contract(self):
        shader = (ROOT / "resources/shader/gfx_reflection_source.frag").read_text()
        self.assertIn("textureLod(materialMap, uv, 0.0).a * 255.0", shader)
        self.assertIn("textureLod(ssrMap, uv, 0.0).a", shader)
        self.assertIn("textureLod(routeDepthMap, uv, 0.0).r", shader)
        self.assertIn("? (route < 0.5 ? 8 : 2) : forwardSource;", shader)
        self.assertIn("uniform sampler2D routeDepthMap;", shader)
        self.assertIn("uniform int hasRouteDepth = 0;", shader)
        self.assertIn("float(source) / 255.0", shader)
        self.assertIn("float(forwardSource) / 255.0", shader)
        self.assertIn("vec4(float(source) / 255.0, confidence,", shader)

    def test_committed_route_is_carried_by_ssr_depth(self):
        #ai: GX-I201 — the SSR pass writes only its own committed bit into the
        #    map depth; the resolve pass reads that bit and never infers ID 8.
        #ai: GX-I202 — every path must define the route depth before its first
        #    early return; glass/sky/debug must not inherit the quad depth.
        ssr = (ROOT / "resources/shader/gfx_ssr.frag").read_text()
        main = ssr[ssr.index("void main() {"):]
        self.assertIn("gl_FragDepth = 1.0;", main)
        self.assertLess(main.index("gl_FragDepth = 1.0;"),
                        main.index("return;"))
        self.assertIn("if (fallbackCommitted) gl_FragDepth = 0.25;", ssr)
        self.assertIn("float paletteConfidence = coverage * fresnel * fade", ssr)
        self.assertIn("? vec4(1.00, 0.05, 0.05, 1.0)", ssr)
        draw = (ROOT / "src/renderer/gfx/draw.c").read_text()
        self.assertIn("gX_RHI_Depth_Func(gX_RHI_ALWAYS)", draw)
        self.assertIn("gfx->ssr.sourceMapEnabled\n                && gfx->ssr.map.wrapper.rt.depth.id > 0", draw)
        load = (ROOT / "src/renderer/gfx/load.c").read_text()
        self.assertIn("gfx->ssr.map.colorOnly = 0;", load)
        pipeline = (ROOT / "src/renderer/gfx/gfx_pipeline.c").read_text()
        self.assertIn("gX_GFX_TEXUNIT_SSR_ROUTE", pipeline)
        self.assertIn("gfx->ssr.map.wrapper.rt.depth.id", pipeline)

    def test_source_map_reader_rejects_nonfinite_inactive_pixels(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ssr.gxrt"
            clean = np.zeros((4, 4, 4), dtype="<f4")
            header = struct.pack("<8sIII", b"GXRTF32\0", 4, 4, 4)
            path.write_bytes(header + clean.tobytes())
            self.assertTrue(np.isfinite(check.read_rt(path)).all())
            for value in (np.nan, np.inf, -np.inf):
                dirty = clean.copy()
                dirty[3, 3, 3] = value
                path.write_bytes(header + dirty.tobytes())
                with self.subTest(value=value):
                    with self.assertRaisesRegex(RuntimeError,
                                                "non-finite"):
                        check.read_rt(path)

    def test_gate_uses_committed_debug_bit(self):
        gate = (ROOT / "scripts/reflection_source_map_check.py").read_text()
        for token in ("GX_T_SSRDEBUG", "GX_RT_VIEW", "GX_RT_DUMP_DIR",
                      "fallback_bit_mask", "committed", "fallback",
                      "published", "GX_T_SSRDEBUG\": \"19"):
            self.assertIn(token, gate)
        self.assertIn("fallback[\"fallback\"] < MIN_FALLBACK", gate)
        self.assertIn("ID 8 pixels outside the committed bit", gate)
        self.assertIn("visible_set(committed, raw_confidence)", gate)
        self.assertIn("publication_mismatches(", gate)
        self.assertIn("CONFIDENCE_THRESHOLD = 0.01", gate)
        self.assertIn("CONFIDENCE_QUANTIZATION", gate)
        self.assertIn("subthreshold on committed pixels", gate)
        self.assertIn("raw confidence", gate)
        self.assertIn("MIN_ROUTE_OVERLAP", gate)
        self.assertIn("palette lost the ID 8 color", gate)
        self.assertIn("palette_outside > MAX_PALETTE_BOUNDARY", gate)
        self.assertIn("palette_low_confidence_errors", gate)
        self.assertIn("published ID 8 set", gate)

    def test_low_confidence_publication_and_precision_policy(self):
        committed = np.zeros((2, 5), dtype=bool)
        committed[0, :] = True
        confidence = np.zeros((2, 5), dtype=np.float64)
        confidence[0] = [0.0, 0.01, 0.0101, 0.2, 1.0]
        visible = check.visible_set(committed, confidence)
        self.assertEqual(visible[0].tolist(),
                         [False, False, True, True, True])
        published = visible.copy()
        mismatches = check.publication_mismatches(
            committed, confidence, published)
        self.assertEqual(mismatches, {
            "extra": 0, "missing": 0, "outside": 0, "low_confidence": 0})
        #ai: GX-I286 — a single subthreshold committed ID 8 is rejected even
        #    when the high-confidence region is large.
        injected = published.copy()
        injected[0, 0] = True
        errors = check.publication_mismatches(
            committed, confidence, injected)
        self.assertEqual(errors["extra"], 1)
        self.assertEqual(errors["low_confidence"], 1)
        self.assertEqual(errors["outside"], 0)
        palette = np.zeros_like(committed)
        palette[0, 1] = True
        palette[0, 2] = True
        palette_errors = check.palette_low_confidence_errors(
            committed, confidence, palette)
        self.assertEqual(palette_errors["strict_low"], 0)
        self.assertEqual(palette_errors["boundary_extra"], 1)
        palette[0, 0] = True
        palette_errors = check.palette_low_confidence_errors(
            committed, confidence, palette)
        self.assertEqual(palette_errors["strict_low"], 1)

    def test_gate_fixture_and_thresholds(self):
        document = check.lab_fixture(True)
        self.assertTrue(document["state"]["ENABLE_SSR"])
        self.assertFalse(document["state"]["ENABLE_REFLECTIONS"])
        self.assertTrue(document["state"]["ENABLE_PLANAR_REFLECTIONS"])
        self.assertTrue(all(model["params"]["receiveSSR"]
                            for model in document["models"]))
        self.assertTrue(any(model["params"].get("planarReflection")
                            for model in document["models"]))
        self.assertGreater(check.MIN_AXIS_PLANAR, 0)
        self.assertGreater(check.MIN_PROBE, 0)
        self.assertGreater(check.MIN_DYNAMIC, 0)
        self.assertGreater(check.MIN_SSR, 0)
        self.assertGreater(check.MIN_SSR_PLANAR, 0)
        self.assertGreater(check.MIN_FALLBACK, 0)


if __name__ == "__main__":
    unittest.main()
