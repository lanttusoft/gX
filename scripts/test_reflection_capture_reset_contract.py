#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I173 — preset/scene loads must invalidate retained dynamic-cube and
#   probe-grid captures; a previous-scene teapot must not survive in a mirror.
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DRAW = ROOT / "src/renderer/gfx/draw.c"
SCHEMA = ROOT / "src/renderer/gfx/schema.c"
SCENE = ROOT / "src/renderer/gfx/scene.c"
CUBEMAP = ROOT / "src/renderer/cubemap.c"
LOAD = ROOT / "src/renderer/gfx/load.c"
UPDATE = ROOT / "src/renderer/gfx/update.c"
GATE = ROOT / "scripts/reflection_systems_lab_check.py"


class ReflectionCaptureResetContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.draw = DRAW.read_text()
        cls.schema = SCHEMA.read_text()
        cls.scene = SCENE.read_text()
        cls.cubemap = CUBEMAP.read_text()
        cls.load = LOAD.read_text()
        cls.update = UPDATE.read_text()
        cls.gate = GATE.read_text()

    def test_reset_function_deletes_cube_and_probes(self):
        self.assertIn("gX_RendererGFX_Reflection_InvalidateScene", self.draw)
        self.assertIn("gX_RHI_Tex_Delete(gfx->reflection.dynamicCubemap.id)",
                      self.draw)
        self.assertIn("gfx->reflection.cubeReady = false;", self.draw)
        self.assertIn("gfx->reflection.probeCount = 0;", self.draw)
        self.assertIn("gfx->reflection.probesReady = false;", self.draw)
        self.assertIn("REFLECTION_CAPTURE_RESET:", self.draw)

    def test_preset_load_calls_reset(self):
        self.assertIn("gX_RendererGFX_Reflection_InvalidateScene(gfx)",
                      self.schema)
        start = self.schema.index("gX_RendererGFX_IBL_Invalidate(gfx);")
        reset = self.schema.index(
            "gX_RendererGFX_Reflection_InvalidateScene(gfx)", start)
        self.assertGreater(reset, start)

    def test_cubemap_render_publishes_success_only_after_faces(self):
        self.assertIn("gX_I1 gX_Cubemap_RenderEx", self.cubemap)
        self.assertIn("gX_I1 success = 1;", self.cubemap)
        self.assertIn("if (!gX_RHI_FBO_IsComplete())", self.cubemap)
        self.assertIn("if (success)\n        gX_RHI_Tex_GenMipmap", self.cubemap)
        self.assertIn("return success;", self.cubemap)

    def test_probe_readiness_requires_generation(self):
        self.assertIn("probeGeneration", self.draw)
        self.assertIn("bakedGeneration", self.draw)
        self.assertIn("probeOk", self.draw)
        self.assertIn("check->bakedGeneration", self.draw)
        self.assertIn("PROBE_STATE:", self.draw)

    def test_clear_scene_invalidates_retained_grid(self):
        start = self.scene.index("gX_RendererGFX_ClearScene")
        end = self.scene.index("return 0;", start)
        self.assertIn("gX_RendererGFX_Reflection_InvalidateScene(gfx)",
                      self.scene[start:end])

    def test_gate_checks_reset_rebake_and_probe_state(self):
        self.assertIn("GX_GFX_PRESET_RELOAD", self.gate)
        self.assertIn("REFLECTION_CAPTURE_RESET:", self.gate)
        self.assertIn('stale_log.count("probe grid:") < 2', self.gate)
        self.assertIn("GX_PROBE_GRID", self.gate)
        self.assertIn("PROBE_STATE", self.gate)
        self.assertIn("probe_state", self.gate)
        self.assertIn("probe_gen=", self.gate)

    def test_dynamic_cube_reuse_has_complete_key_and_invalidation(self):
        for token in (
            "cubeCacheSignature", "cubeCacheValid",
            "gfx_cube_cache_signature", "gfx_cube_cache_allowed",
            "GX_T_CUBEMAP_REUSE", "gfx_cube_hash_bytes",
            "gfx->state", "gfx->sun", "gfx->shadeLights",
            "gfx->lights.amount", "gfx->textures.amount",
            "gfx->models.amount", "model->params",
            "model->model.transform", "skeleton.boneCount",
            "boneMatrices", "material->maps", "cookieRects",
            "shadowState.sunVP", "pointShadowArray",
        ):
            self.assertIn(token, self.draw)
        start = self.draw.index("static gX_U64 gfx_cube_cache_signature")
        end = self.draw.index("static gX_I1 gfx_cube_cache_allowed")
        signature = self.draw[start:end]
        self.assertNotIn("shadowState.sunFrame", signature)
        self.assertNotIn("shadowState.pointFrame", signature)
        self.assertIn("cubeCacheValid = 0", self.draw)
        self.assertIn("cubeCacheValid = 0", self.load)
        self.assertIn("cubeCacheValid = 0", self.update)

    def test_dynamic_cube_reuse_bypasses_diagnostics_and_time_inputs(self):
        for token in (
            "GX_CUBEMAP_FACE_DEBUG", "GX_CUBEMAP_HDR_PREFIX",
            "GX_CUBEMAP_STATE_TRACE", "GX_CUBEMAP_TEST",
            "GX_DYNAMIC_ORIGIN_TRACE", "GX_T_ORACLE",
            "starTwinkle", "waveAmplitude", "planarReflection",
            "enableRefraction",
        ):
            self.assertIn(token, self.draw)
        self.assertIn("GX_T_CUBEMAP_SKIP_FROM", self.draw)
        self.assertIn("cubeSkip", self.draw)


if __name__ == "__main__":
    unittest.main()
