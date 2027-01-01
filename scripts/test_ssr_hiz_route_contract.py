#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu
# This file is part of gX. See LICENSE.

#ai: display-free contract for GX-I130. Hi-Z reduction reads a scratch target
#   instead of sampling the attached mip chain; the live gate owns the CPU
#   min oracle and fixed-camera route classification.

from pathlib import Path
import copy
import json
import unittest

import numpy as np

import ssr_hiz_route_check as check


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

    #ai: GX-I364 — primary opaque hit admission witnesses and preset cleanup.
    def test_primary_admission_shader_contract(self):
        shader = SSR.read_text()
        for token in (
                "SELF_HIT_VARIANTS", "self_hit_document",
                "convex_self_hit_document", "validate_self_hit_maps",
                "validate_convex_self_hit", "check_self_hit_admission",
                "MIN_SELF_BEAUTY_MEAN", "MIN_SELF_BEAUTY_CHANGED",
                "SELF_HIT_MAX_RATIO", "SELF_HIT_MIN_SIGNED",
                "positive_rois", "negative_rois", "sky_bracket",
                "debug=39",
                "beauty_self_follow_repeat", "beauty_self_pinned_repeat",
                "duplicate geometry masks",
                "self_hit = check_self_hit_admission(run)"):
            self.assertIn(token, self.gate)
        for token in (
                "int strictPrimaryHit",
                "bool strictBracketFailed = false",
                "bool exactDepthResidual(vec3 point, out float residual)",
                "if (raw >= 0.999) return false;",
                "float depthFootprintAt(vec2 uv, float raw)",
                "float rayGapAt(vec3 surfacePoint, vec3 rayOrigin, vec3 rayDir)",
                "if (strictBracketFailed || !finalProjection || !finalDepth)",
                "float allowedGap = min(worldGapThreshold, footprint * 4.0);",
                "r.candidateGapLimit = allowedGap;",
                "if (facing < 0.0)",
                "if (reliableNormal) phantom = true;",
                "float finalAllowed = min(worldGapThreshold,",
                "for (int k = 0; k < 8; k++)",
                "depthFootprintAt(um, rawM) * 0.25",
                "if (debugMode == 39)",
                "firstMr.candidateGapLimit",
                "int strictPrimaryHit = (b == 0 && !isWater && "
                "hybridGapTraversal == 0) ? 1 : 0;"):
            self.assertIn(token, shader)
        self.assertEqual(
            shader.count("if (strictPrimaryHit != 0) t += step; else t += lastStep;"),
            3)
        self.assertIn("//[ai: idea=GX-I364]", shader)

    def test_lab_preset_cleanup(self):
        data = json.loads(
            (ROOT / "resources/tools/gfx_reflection_lab.json").read_text())
        self.assertEqual(len(data["models"]), 7)
        self.assertEqual(
            data["models"][0]["path"], "resources/model/teapot.glb")
        self.assertEqual(
            data["models"][1]["path"],
            "resources/model/primitive/sphere.glb")
        self.assertIs(
            data["models"][2]["params"]["planarReflection"], False)
        signatures = [json.dumps(model, sort_keys=True)
                      for model in data["models"]]
        self.assertEqual(len(signatures), len(set(signatures)))
        cylinders = [model for model in data["models"]
                     if model["path"].endswith("primitive/cylinder.glb")]
        self.assertEqual(len(cylinders), 1)

    def synthetic_self_hit_maps(self):
        size = 40
        debug14 = np.zeros((size, size, 4), dtype=np.float32)
        debug14[..., 1] = 1.0
        debug14[2, 3] = (1.0, 0.0, 0.0, 1.0)
        debug39 = np.zeros((size, size, 4), dtype=np.float32)
        debug39[2, 3] = (0.5, 0.5, 0.01, 1.0)
        debug36 = np.zeros((size, size, 4), dtype=np.float32)
        debug36[2, 3] = (0.5, 0.5, 0.01, 1.0)
        return debug14, debug39, debug36

    def test_primary_admission_map_validation_and_mutations(self):
        spec = {"min_hits": 1, "max_hits": 1}
        debug14, debug39, debug36 = self.synthetic_self_hit_maps()
        metrics = check.validate_self_hit_maps(
            "fixture", debug14, debug39, debug36, spec)
        self.assertEqual(metrics["hits"], 1)
        self.assertEqual(metrics["sky"], 1599)
        self.assertAlmostEqual(metrics["max_final_ratio"], 0.5, places=6)
        self.assertAlmostEqual(metrics["max_candidate_ratio"], 0.5, places=6)
        self.assertAlmostEqual(metrics["min_signed"], 0.01, places=6)
        self.assertTrue(np.array_equal(metrics["mask"], debug14[..., 0] > 0.5))

        positive_spec = dict(
            spec, positive_rois=[
                {"name": "hit", "rows": [2, 3], "cols": [3, 4],
                 "min_hits": 1}])
        positive = check.validate_self_hit_maps(
            "fixture", debug14, debug39, debug36, positive_spec)
        self.assertEqual(positive["positive_rois"]["hit"], 1)
        missed_roi = dict(
            spec, positive_rois=[
                {"name": "miss", "rows": [0, 2], "cols": [0, 2],
                 "min_hits": 1}])
        with self.assertRaisesRegex(RuntimeError, "positive self-reflection ROI"):
            check.validate_self_hit_maps(
                "fixture", debug14, debug39, debug36, missed_roi)
        capped = dict(
            spec, negative_rois=[
                {"name": "guard", "rows": [2, 3], "cols": [3, 4],
                 "max_hits": 0}])
        with self.assertRaisesRegex(RuntimeError, "negative sky-bracket ROI"):
            check.validate_self_hit_maps(
                "fixture", debug14, debug39, debug36, capped)
        allowed = dict(
            spec, negative_rois=[
                {"name": "guard", "rows": [2, 3], "cols": [3, 4],
                 "max_hits": 1}])
        metrics = check.validate_self_hit_maps(
            "fixture", debug14, debug39, debug36, allowed)
        self.assertEqual(metrics["negative_rois"]["guard"], 1)

        missing = debug39.copy()
        missing[2, 3, 3] = 0.0
        with self.assertRaisesRegex(RuntimeError, "final verification"):
            check.validate_self_hit_maps(
                "fixture", debug14, missing, debug36, spec)

        final_ratio = debug39.copy()
        final_ratio[2, 3, 0] = 1.2
        with self.assertRaisesRegex(RuntimeError, "final sampled ray-gap"):
            check.validate_self_hit_maps(
                "fixture", debug14, final_ratio, debug36, spec)

        candidate_ratio = debug39.copy()
        candidate_ratio[2, 3, 1] = 1.2
        with self.assertRaisesRegex(RuntimeError, "candidate ray-gap"):
            check.validate_self_hit_maps(
                "fixture", debug14, candidate_ratio, debug36, spec)

        negative_signed = debug39.copy()
        negative_signed[2, 3, 2] = -0.03
        with self.assertRaisesRegex(RuntimeError, "signed candidate residuals"):
            check.validate_self_hit_maps(
                "fixture", debug14, negative_signed, debug36, spec)

        positive_signed = debug39.copy()
        positive_signed[2, 3, 2] = 0.07
        with self.assertRaisesRegex(RuntimeError, "signed candidate residuals"):
            check.validate_self_hit_maps(
                "fixture", debug14, positive_signed, debug36, spec)

        zero_depth = debug36.copy()
        zero_depth[2, 3, 2] = 0.0
        with self.assertRaisesRegex(RuntimeError, "non-positive final view"):
            check.validate_self_hit_maps(
                "fixture", debug14, debug39, zero_depth, spec)

        far = debug36.copy()
        far[2, 3, 2] = 1.0
        with self.assertRaisesRegex(RuntimeError, "far/sky depth"):
            check.validate_self_hit_maps(
                "fixture", debug14, debug39, far, spec)

        state = debug36.copy()
        state[2, 3, 3] = 2.0
        with self.assertRaisesRegex(RuntimeError, "not geometry state"):
            check.validate_self_hit_maps(
                "fixture", debug14, debug39, state, spec)

        bad_uv = debug36.copy()
        bad_uv[2, 3, 0] = 1.2
        with self.assertRaisesRegex(RuntimeError, "UVs are out of range"):
            check.validate_self_hit_maps(
                "fixture", debug14, debug39, bad_uv, spec)

        too_many = debug14.copy()
        too_many[3, 3] = (1.0, 0.0, 0.0, 1.0)
        with self.assertRaisesRegex(RuntimeError, "outside admission band"):
            check.validate_self_hit_maps(
                "fixture", too_many, debug39, debug36, spec)

        no_sky = debug14.copy()
        no_sky[..., :3] = 0.0
        no_sky[2, 3] = (1.0, 0.0, 0.0, 1.0)
        with self.assertRaisesRegex(RuntimeError, "did not run over the sky"):
            check.validate_self_hit_maps(
                "fixture", no_sky, debug39, debug36, spec)

        nonfinite = debug39.copy()
        nonfinite[2, 3, 0] = np.nan
        with self.assertRaisesRegex(RuntimeError, "non-finite SSR map"):
            check.validate_self_hit_maps(
                "fixture", debug14, nonfinite, debug36, spec)

        with self.assertRaisesRegex(RuntimeError, "map shape mismatch"):
            check.validate_self_hit_maps(
                "fixture", debug14, debug39[:-1], debug36, spec)

        cone = debug14.copy()
        cone[2, 3] = (0.0, 1.0, 0.0, 1.0)
        self.assertEqual(
            check.validate_convex_self_hit("sphere", cone)["hits"], 0)
        with self.assertRaisesRegex(RuntimeError, "convex control accepted"):
            check.validate_convex_self_hit("sphere", debug14)

    def test_self_hit_fixture_isolation_and_controls(self):
        source = json.loads(
            (ROOT / "resources/tools/gfx_reflection_lab.json").read_text())
        base = check.self_hit_document(
            source, check.SELF_HIT_VARIANTS["base"])
        self.assertEqual(len(base["models"]), 1)
        self.assertEqual(base["models"][0]["path"],
                         "resources/model/teapot.glb")
        self.assertIs(base["models"][0]["params"]["receiveSSR"], True)
        self.assertIs(base["models"][0]["params"]["planarReflection"], False)
        self.assertIs(base["state"]["ENABLE_SSR"], True)
        self.assertIs(base["state"]["ENABLE_PLANAR_REFLECTIONS"], False)
        self.assertIs(base["state"]["ENABLE_SSR_AUXVIEW"], False)
        self.assertEqual(base["ssr"]["maxBounces"], 0)
        rotated = check.self_hit_document(
            source, check.SELF_HIT_VARIANTS["rot35"])
        self.assertEqual(rotated["models"][0]["params"]["rotation"],
                         [0.0, 35.0, 0.0])
        moved = check.self_hit_document(
            source, check.SELF_HIT_VARIANTS["camleft"])
        self.assertEqual(moved["camera"]["position"], [4.6, 4.4, 9.2])
        self.assertEqual(moved["cameras"][0]["view"]["target"],
                         [-1.45, 0.95, 0.25])
        close = check.self_hit_document(
            source, check.SELF_HIT_VARIANTS["closecam"])
        self.assertEqual(close["camera"]["position"], [0.1, 2.2, 2.4])
        self.assertEqual(close["models"][0]["params"]["scale"],
                         [0.55, 0.55, 0.55])
        sphere = check.convex_self_hit_document(source)
        self.assertEqual(len(sphere["models"]), 1)
        self.assertEqual(sphere["models"][0]["path"],
                         "resources/model/primitive/sphere.glb")
        self.assertIs(sphere["state"]["ENABLE_SSR"], True)

    def test_gate_is_registered(self):
        self.assertIn("ssr-hiz-route-check", self.makefile)
        self.assertIn(
            "test_ssr_hiz_route_contract.py",
            self.makefile
            + (ROOT / "scripts" / "fixtures" / "check_fast_tests.txt").read_text())


if __name__ == "__main__":
    unittest.main()
