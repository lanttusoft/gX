#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I167 — display-free controls for the oracle preset reference.
import unittest

import oracle_preset_reference as reference


ROOT = reference.ROOT


class OraclePresetReferenceTests(unittest.TestCase):
    def test_opt_in_hooks_and_fields(self):
        source = (ROOT / "src/renderer/gfx/oracle_gpu.c").read_text()
        for token in (
                "GX_T_ORACLE_GPU_REFERENCE",
                "GX_T_ORACLE_GPU_REFERENCE_ONLY",
                "GX_T_ORACLE_GPU_REFERENCE_BOUNCES",
                "GX_T_ORACLE_GPU_REFERENCE_ALL",
                "GX_T_ORACLE_GPU_REFERENCE_TRACE",
                "GX_T_ORACLE_GPU_PREVIEW_WIDTH",
                "ORACLE_REFERENCE:",
                "referenceMode", "referenceOnly", "referenceBounces",
                "referenceAll",
                "gX_RendererGFX_OracleGPU_ReferenceEnabled",
                "referenceActive"):
            self.assertIn(token, source)
        header = (ROOT / "src/renderer/gfx/oracle_gpu.h").read_text()
        for token in ("referenceMode", "referenceOnly", "referenceBounces",
                      "referenceAll", "referenceModeLoc",
                      "referenceOnlyLoc", "referenceBouncesLoc",
                      "referenceAllLoc"):
            self.assertIn(token, header)

    def test_planar_ownership_upload(self):
        source = (ROOT / "src/renderer/gfx/oracle_gpu.c").read_text()
        self.assertIn("gX_F32 flags[4];", source)
        self.assertIn("model->params.planarReflection ? 1.0f : 0.0f", source)
        self.assertIn("&model->params.planarReflection", source)

    def test_shader_mirror_chain(self):
        shader = (ROOT / "resources/shader/oracle_gpu.comp").read_text()
        for token in (
                "vec4 flags;",
                "uniform int referenceMode;",
                "uniform int referenceOnly;",
                "uniform int referenceBounces;",
                "uniform int referenceAll;",
                "hitTriangle.flags.x > 0.5",
                "hitGeometric",
                "normalize(reflect(refDirection, hitGeometric))",
                "oracleMaterialAlbedo(hitTriangle, hitBary)",
                "oracleDirectGGX(hitPoint, hitNormal",
                "referenceOnly == 0",
                "bounce < 5",
                "mirrorBounces >= maxMirrorBounces",
                "previewMode == 1"):
            self.assertIn(token, shader)
        #ai: GX-I167 audit — the cap must not inject an untraced sky sample.
        self.assertNotIn("radiance += oracleEnvironment(normalize(",
                         shader)

    def test_pass_gate_and_pipeline(self):
        pipeline = (ROOT / "src/renderer/gfx/gfx_pipeline.c").read_text()
        self.assertIn("gX_RendererGFX_OracleGPU_ReferenceEnabled(gfx)", pipeline)
        self.assertIn('"oracle_gpu"', pipeline)

    def test_fixture_and_thresholds(self):
        document = reference.fixture()
        self.assertFalse(document["state"]["ENABLE_SSR"])
        self.assertFalse(document["state"]["ENABLE_REFLECTIONS"])
        self.assertFalse(document["state"]["ENABLE_BLOOM"])
        self.assertFalse(document["state"]["ENABLE_TAA"])
        self.assertEqual(len(document["models"]), 7)
        self.assertTrue(document["models"][0]["params"]["planarReflection"])
        self.assertGreater(reference.MIN_MIRROR_COVERAGE, 0.0)
        self.assertGreater(reference.MIN_BOUNCE_CHANGED, 0.0)
        self.assertGreater(reference.MIN_MOVED_CHANGED, 0.0)
        self.assertGreater(reference.MIN_REFERENCE_DELTA, 0.0)
        self.assertGreater(reference.MIN_FLAG_CHANGED, 0.0)
        self.assertLess(reference.MOVED_DELTA, reference.BOUNCE_DELTA)
        flag_on = reference.fixture(floor_planar=True, floor_metalness=0.0)
        flag_off = reference.fixture(floor_planar=False, floor_metalness=0.0)
        self.assertTrue(flag_on["models"][1]["params"]["planarReflection"])
        self.assertFalse(flag_off["models"][1]["params"]["planarReflection"])
        self.assertEqual(flag_on["models"][1]["params"]["metalness"], 0.0)

    def test_opt_in_target_and_docs(self):
        makefile = (ROOT / "Makefile").read_text()
        self.assertIn("oracle-preset-reference-check", makefile)
        self.assertIn("oracle-gpu-reference-check", makefile)
        cpu = (ROOT / "scripts/oracle_cpu_path.py").read_text()
        self.assertIn("def render_gpu_reference(", cpu)
        paper = (ROOT / "docs/papers/paper_1_oracle.md").read_text()
        self.assertIn("GX_T_ORACLE_GPU_REFERENCE", paper)
        self.assertIn("axis_mirrors_ssr.json", paper)


if __name__ == "__main__":
    unittest.main()
