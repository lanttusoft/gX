#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I173 — preset/scene loads must invalidate retained dynamic-cube and
#   probe-grid captures; a previous-scene teapot must not survive in a mirror.
import os
import shlex
import subprocess
import tempfile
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
        cls.cubemap_h = (ROOT / "src/renderer/cubemap.h").read_text()
        cls.load = LOAD.read_text()
        cls.update = UPDATE.read_text()
        cls.gate = GATE.read_text()
        cls.shader = (ROOT / "src/renderer/gfx/shader.c").read_text()
        cls.common = (ROOT / "src/renderer/gfx/common.h").read_text()
        cls.reflection = (ROOT / "src/renderer/gfx/reflection.h").read_text()
        cls.gl_draw = (ROOT / "src/rhi/gl_draw.c").read_text()
        cls.cache_audit = (
            ROOT / "scripts/cubemap_cache_audit_check.py").read_text()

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

    def test_cubemap_render_error_owner_and_face_acceptance(self):
        self.assertIn("gX_I1 gX_Cubemap_RenderEx", self.cubemap)
        self.assertIn("gX_I1 success = 1;", self.cubemap)
        self.assertIn("if (!gX_RHI_FBO_IsComplete())", self.cubemap)
        self.assertIn("gX_Cubemap_FaceAcceptReset();", self.cubemap)
        self.assertIn("if (!gX_Cubemap_FaceAccepted())", self.cubemap)
        self.assertIn("if (success)\n        gX_RHI_Tex_GenMipmap", self.cubemap)
        self.assertIn("return success;", self.cubemap)
        self.assertIn("typedef gX_I0 (*gX_Cubemap_DrawFace)", self.cubemap_h)
        self.assertNotIn(
            "#ifndef GX_LEAN_RELEASE\nstatic gX_I1 gx_cubemap_face_accepted",
            self.cubemap)
        self.assertNotIn(
            "#ifndef GX_LEAN_RELEASE\ngX_I0 gX_Cubemap_FaceAcceptReset",
            self.cubemap_h)
        face_start = self.draw.index("static gX_I0 gfx_cubemap_draw_face")
        face_end = self.draw.index(
            "//opencode: render a one-time, sky-only cubemap", face_start)
        face = self.draw[face_start:face_end]
        self.assertIn("gX_I1 accepted = 1;", face)
        self.assertIn("gX_I1 modelAccepted = gX_RendererGFX_Model_Draw("
                      "m, cgfx, false);", face)
        self.assertIn("if (!modelAccepted) accepted = 0;", face)
        self.assertIn("gX_Cubemap_FaceAccept(accepted);", face)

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
        #ai: GX-I283 — model-level capture rejection witness for probes and cube.
        self.assertIn("GX_T_MODEL_ZERO_VAO_ANY_FRAME", self.gate)
        self.assertIn("model rejection did not block the probe bake", self.gate)
        self.assertIn("failed probe was not retried", self.gate)
        self.assertIn("model rejection did not reject the dynamic cube", self.gate)
        self.assertIn("CUBEMAP_CACHE", self.gate)

    def test_dynamic_cube_reuse_has_complete_key_and_invalidation(self):
        start = self.draw.index("static gX_U64 gfx_cube_cache_signature")
        end = self.draw.index("static gX_I1 gfx_cube_cache_allowed")
        signature = self.draw[start:end]
        for token in (
            "gfx->state", "gfx->sun", "gfx->shadeLights",
            "gfx->lights.amount", "gfx->textures.amount",
            "gfx->models.amount", "model->params",
            "model->model.transform", "skeleton.boneCount",
            "boneMatrices", "material->maps", "cookieRects",
            "cookieAtlasGeneration", "gX_RendererGFX_Shader_FlatSkyActive",
            "skybox.wrapper.loadingState.loaded",
            "skybox.wrapper.texture", "skybox.assetGeneration",
            "shadowState.sunVP", "pointShadowArray",
            "shadowState.sunRequested",
            "sunCurrent ? 1u : 0u",
        ):
            self.assertIn(token, signature)
        self.assertIn(
            "gX_RendererGFX_Shadow_FrameCurrent(\n"
            "            gfx->shadowState.sunFrame, shadowFrame)", signature)
        self.assertIn(
            "gX_RendererGFX_Shadow_FrameCurrent(\n"
            "                    gfx->shadowState.pointFrame[li], shadowFrame)",
            signature)
        for token in (
            "gfx_cube_hash_u64(hash, gfx->shadowState.sunFrame",
            "gfx_cube_hash_u32(hash, (gX_U32)gfx->shadowState.sunFrame",
            "gfx_cube_hash_bytes(hash, &gfx->shadowState.sunFrame",
            "gfx_cube_hash_u64(hash, gfx->shadowState.pointFrame",
            "gfx_cube_hash_bytes(hash, &gfx->shadowState.pointFrame",
        ):
            self.assertNotIn(token, signature)
        for token in (
            "cubeCacheSignature", "cubeCacheQuick", "cubeCacheValid",
            "gfx_cube_cache_signature", "gfx_cube_cache_quick_signature",
            "gfx_cube_cache_allowed", "GX_T_CUBEMAP_REUSE",
            "gfx_cube_hash_bytes", "cubeQuickMatch",
        ):
            self.assertIn(token, self.draw + self.reflection)
        self.assertIn("cubeCacheValid = 0", self.draw)
        self.assertIn("cubeCacheQuick = 0", self.draw)
        self.assertIn("cubeCacheValid = 0", self.load)
        self.assertIn("cubeCacheQuick = 0", self.load)
        self.assertIn("cubeCacheValid = 0", self.update)
        self.assertIn("cubeCacheQuick = 0", self.update)
        self.assertIn("gX_U32      cookieAtlasGeneration", self.common)
        self.assertGreaterEqual(self.shader.count("cookieAtlasGeneration++"), 2)
        self.assertIn("gX_I1 gX_RendererGFX_Shader_FlatSkyActive", self.shader)
        self.assertIn("return Shader_FlatSkyActive(gfx);", self.shader)
        self.assertIn("gfx_cube_hash_model_params(hash, &model->params)",
                      signature)
        self.assertNotIn("sizeof(model->params)", signature)
        helper_start = self.draw.index(
            "static gX_U64 gfx_cube_hash_model_params")
        helper_end = self.draw.index(
            "static gX_I1 gfx_cube_env_present", helper_start)
        helper = " ".join(self.draw[helper_start:helper_end].split())
        for token in (
            "offsetof(gX_RendererGFX_Model_Parameters, materialOverrides)",
            "params->materialOverrideCount",
            "gX_GFX_MATERIAL_OVERRIDES",
            "params->materialOverrides[oi]",
            "offsetof(gX_RendererGFX_Model_Parameters, materialOverrideCount)",
        ):
            self.assertIn(token, helper)

    #ai: GX-I349 — scalar and block cube-cache hash helpers stay sensitive to
    #   every input byte while unused material-override slots stay ignored.
    def test_cube_hash_helpers_native_sensitivity(self):
        start = self.draw.index("static gX_U64 gfx_cube_hash_u32")
        end = self.draw.index(
            "//ai: GX-I212 P2 — presence-based diagnostic bypass", start)
        hash_source = self.draw[start:end]
        probe = r'''
#include <assert.h>
#include <limits.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include "src/renderer/gfx/constants.h"
#include "src/renderer/gfx/model.h"
''' + hash_source + r'''
int main(void)
{
    gX_U64 base = 1469598103934665603ULL;
    gX_U64 seen32[32];
    gX_U64 seen64[64];
    for (gX_I32 bit = 0; bit < 32; bit++)
    {
        gX_U64 h = gfx_cube_hash_u32(base, 1u << bit);
        assert(h != base);
        for (gX_I32 prior = 0; prior < bit; prior++)
            assert(h != seen32[prior]);
        seen32[bit] = h;
    }
    for (gX_I32 bit = 0; bit < 64; bit++)
    {
        gX_U64 h = gfx_cube_hash_u64(base, 1ULL << bit);
        assert(h != base);
        for (gX_I32 prior = 0; prior < bit; prior++)
            assert(h != seen64[prior]);
        seen64[bit] = h;
    }
    assert(gfx_cube_hash_bytes(base, "", 0) == base);
    assert(gfx_cube_hash_f32(base, 1.0f) != base);
    gX_Texture texture;
    memset(&texture, 0, sizeof(texture));
    assert(gfx_cube_hash_texture(base, &texture) != base);
    assert(gfx_cube_hash_string(base, "x") != base);
    static const size_t sizes[] = {1, 7, 8, 9, 15, 16, 17, 31, 32, 33,
        63, 64, 65, 127};
    gX_U8 buffer[128];
    for (size_t si = 0; si < sizeof(sizes) / sizeof(sizes[0]); si++)
    {
        size_t size = sizes[si];
        memset(buffer, 0, size);
        gX_U64 zero = gfx_cube_hash_bytes(base, buffer, size);
        assert(zero != base);
        for (size_t pos = 0; pos < size; pos++)
        {
            memset(buffer, 0, size);
            buffer[pos] = 1;
            assert(gfx_cube_hash_bytes(base, buffer, size) != zero);
        }
        memset(buffer, 0, size);
        buffer[size - 1] = 0x80;
        assert(gfx_cube_hash_bytes(base, buffer, size) != zero);
    }
    static const size_t pair_sizes[] = {16, 32, 40, 64, 65};
    for (size_t si = 0; si < sizeof(pair_sizes) / sizeof(pair_sizes[0]); si++)
    {
        size_t size = pair_sizes[si];
        memset(buffer, 0, size);
        gX_U64 zero = gfx_cube_hash_bytes(base, buffer, size);
        gX_U64 high = 1ULL << 63;
        memcpy(buffer, &high, sizeof(high));
        memcpy(buffer + 8, &high, sizeof(high));
        assert(gfx_cube_hash_bytes(base, buffer, size) != zero);
        if (size > 40)
        {
            memset(buffer, 0, size);
            memcpy(buffer, &high, sizeof(high));
            memcpy(buffer + 32, &high, sizeof(high));
            assert(gfx_cube_hash_bytes(base, buffer, size) != zero);
        }
    }
    memset(buffer, 0, 16);
    gX_U64 swapA = 0x0123456789ABCDEFULL;
    gX_U64 swapB = 0xFEDCBA9876543210ULL;
    memcpy(buffer, &swapA, sizeof(swapA));
    memcpy(buffer + 8, &swapB, sizeof(swapB));
    gX_U64 order1 = gfx_cube_hash_bytes(base, buffer, 16);
    memcpy(buffer, &swapB, sizeof(swapB));
    memcpy(buffer + 8, &swapA, sizeof(swapA));
    assert(gfx_cube_hash_bytes(base, buffer, 16) != order1);
    gX_RendererGFX_Model_Parameters params;
    memset(&params, 0, sizeof(params));
    params.materialOverrideCount = 0;
    gX_U64 h0 = gfx_cube_hash_model_params(base, &params);
    memset(&params.materialOverrides[0], 0x5A,
        sizeof(params.materialOverrides[0]));
    assert(gfx_cube_hash_model_params(base, &params) == h0);
    memset(&params.materialOverrides[0], 0, sizeof(params.materialOverrides[0]));
    params.materialOverrideCount = 1;
    gX_U64 h1 = gfx_cube_hash_model_params(base, &params);
    assert(h1 != h0);
    memset(&params.materialOverrides[1], 0x6B,
        sizeof(params.materialOverrides[1]));
    assert(gfx_cube_hash_model_params(base, &params) == h1);
    memset(&params.materialOverrides[1], 0, sizeof(params.materialOverrides[1]));
    params.materialOverrides[0].material[0] = 'A';
    gX_U64 h2 = gfx_cube_hash_model_params(base, &params);
    assert(h2 != h1);
    params.materialOverrides[0].material[0] = 0;
    params.albedo = 0.5f;
    assert(gfx_cube_hash_model_params(base, &params) != h1);
    params.albedo = 0.0f;
    params.alphaCutoff = 0.25f;
    assert(gfx_cube_hash_model_params(base, &params) != h1);
    params.alphaCutoff = 0.0f;
    params.materialOverrideCount = 2;
    gX_U64 h_count2 = gfx_cube_hash_model_params(base, &params);
    assert(h_count2 != h1);
    params.materialOverrides[1].material[0] = 'B';
    gX_U64 h_slot1 = gfx_cube_hash_model_params(base, &params);
    assert(h_slot1 != h_count2);
    params.materialOverrides[1].material[0] = 0;
    params.materialOverrideCount = gX_GFX_MATERIAL_OVERRIDES;
    gX_U64 hmax = gfx_cube_hash_model_params(base, &params);
    assert(hmax != h_count2);
    for (gX_I32 slot = 0; slot < gX_GFX_MATERIAL_OVERRIDES; slot++)
    {
        params.materialOverrides[slot].terrainDetailTexture.id =
            (gX_U32)(100 + slot);
        assert(gfx_cube_hash_model_params(base, &params) != hmax);
        params.materialOverrides[slot].terrainDetailTexture.id = 0;
        assert(gfx_cube_hash_model_params(base, &params) == hmax);
    }
    params.materialOverrides[gX_GFX_MATERIAL_OVERRIDES - 1]
        .terrainDetailTexture.id = 123;
    gX_U64 hmax_active = gfx_cube_hash_model_params(base, &params);
    assert(hmax_active != hmax);
    params.materialOverrideCount = gX_GFX_MATERIAL_OVERRIDES - 1;
    gX_U64 hmax_minus = gfx_cube_hash_model_params(base, &params);
    params.materialOverrides[gX_GFX_MATERIAL_OVERRIDES - 1]
        .terrainDetailTexture.id = 456;
    assert(gfx_cube_hash_model_params(base, &params) == hmax_minus);
    params.materialOverrides[gX_GFX_MATERIAL_OVERRIDES - 1]
        .terrainDetailTexture.id = 0;
    params.materialOverrideCount = INT_MAX;
    gX_U64 hintmax = gfx_cube_hash_model_params(base, &params);
    assert(hintmax != hmax);
    params.materialOverrides[gX_GFX_MATERIAL_OVERRIDES - 1]
        .terrainDetailTexture.id = 789;
    assert(gfx_cube_hash_model_params(base, &params) != hintmax);
    params.materialOverrides[gX_GFX_MATERIAL_OVERRIDES - 1]
        .terrainDetailTexture.id = 0;
    params.materialOverrideCount = INT_MIN;
    gX_U64 hintmin = gfx_cube_hash_model_params(base, &params);
    assert(hintmin != h0);
    params.materialOverrideCount = 0;
    assert(gfx_cube_hash_model_params(base, &params) == h0);
    puts("CUBE_HASH_HELPERS: PASS");
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="gx_cube_hash_") as directory:
            path = Path(directory)
            (path / "probe.c").write_text(probe)
            compiler = shlex.split(os.environ.get("CC", "cc"))
            subprocess.run([*compiler, "-std=gnu11", "-O0", "-g", "-Wall",
                            "-Wextra", "-Werror", "-I", str(ROOT),
                            str(path / "probe.c"), "-o", str(path / "probe")],
                           check=True)
            result = subprocess.run([str(path / "probe")], check=True,
                                    capture_output=True, text=True)
            self.assertIn("CUBE_HASH_HELPERS: PASS", result.stdout)

    def test_dynamic_cube_reuse_bypasses_diagnostics_and_time_inputs(self):
        start = self.draw.index("static gX_I1 gfx_cube_cache_allowed")
        allowed = self.draw[start:self.draw.index("#endif", start)]
        for token in (
            "GX_CUBEMAP_FACE_DEBUG", "GX_CUBEMAP_HDR_PREFIX",
            "GX_CUBEMAP_STATE_TRACE", "GX_CUBEMAP_TEST",
            "GX_DYNAMIC_ORIGIN_TRACE", "GX_T_ORACLE",
            "GX_T_CAPTURE_SCREEN_SPACE_LEGACY",
            "GX_T_CAPTURE_SCREEN_SPACE_TRACE",
            "GX_PROBE_COVERAGE", "GX_PROBE_PROXY_FIXTURE",
            "GX_PROBE_PROXY_SPLIT",
            "starTwinkle",
        ):
            self.assertIn(token, allowed)
        self.assertIn("gfx_cube_env_present(diagnosticHooks[i])", allowed)
        self.assertIn("gfx_cube_env_present(oracleHooks[i])", allowed)
        signature_start = self.draw.index("static gX_U64 gfx_cube_cache_signature")
        signature = self.draw[signature_start:start]
        for token in ("waveAmplitude", "planarReflection",
                      "enableRefraction"):
            self.assertIn(token, signature)
        self.assertIn("GX_T_CUBEMAP_SKIP_FROM", self.draw)
        self.assertIn("cubeSkip", self.draw)
        #ai: GX-I349 — launch-time diagnostics/oracle presence is cached.
        self.assertIn("static gX_I1 hookStateChecked = 0;", allowed)
        self.assertIn("static gX_I1 hookStateBlocked = 0;", allowed)
        self.assertIn("if (!hookStateChecked)", allowed)
        self.assertIn("hookStateChecked = 1;", allowed)
        self.assertIn('const gX_I8 *optOut = getenv("GX_T_CUBEMAP_REUSE");',
                      allowed)
        self.assertIn("if (optOut && optOut[0] == '0') hookStateBlocked = 1;",
                      allowed)
        self.assertGreaterEqual(allowed.count("hookStateBlocked = 1;"), 3)
        self.assertIn("if (hookStateBlocked) return 0;", allowed)
        self.assertLess(allowed.index("if (!hookStateChecked)"),
                        allowed.index("gfx_cube_env_present(diagnosticHooks[i])"))
        self.assertLess(allowed.index("gfx_cube_env_present(oracleHooks[i])"),
                        allowed.index("if (hookStateBlocked) return 0;"))
        self.assertLess(allowed.index("if (hookStateBlocked) return 0;"),
                        allowed.index("gfx->state.ENABLE_PROCEDURAL_SKY"))
        present_start = self.draw.index(
            "static gX_I1 gfx_cube_env_present")
        present_end = self.draw.index("\n}\n", present_start) + 3
        self.assertIn("return getenv(name) != NULL;",
                      self.draw[present_start:present_end])

    #ai: GX-I349 — cached cubemap eligibility respects env and live sky state.
    def test_cube_cache_allowed_hooks_native(self):
        present_start = self.draw.index(
            "static gX_I1 gfx_cube_env_present")
        present_end = self.draw.index("\n}\n", present_start) + 3
        allowed_start = self.draw.index(
            "static gX_I1 gfx_cube_cache_allowed")
        allowed_end = self.draw.index("\n}\n", allowed_start) + 3
        source = self.draw[present_start:present_end]
        source += self.draw[allowed_start:allowed_end]
        probe = r'''
#include <assert.h>
#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef void gX_I0;
typedef _Bool gX_I1;
typedef int32_t gX_I32;
typedef uint32_t gX_U32;
typedef float gX_F32;
typedef char gX_I8;
typedef struct ProbeState { gX_I1 ENABLE_PROCEDURAL_SKY; } ProbeState;
typedef struct ProbeSky {
    gX_F32 starDensity;
    gX_F32 starBrightness;
    gX_F32 starTwinkle;
} ProbeSky;
typedef struct ProbeSun {
    struct { gX_F32 x; gX_F32 y; gX_F32 z; } dir;
} ProbeSun;
typedef struct gX_RendererGFX {
    ProbeState state;
    ProbeSky sky;
    ProbeSun sun;
} gX_RendererGFX;
static const char *probeEnvNames[64];
static const char *probeEnvValues[64];
static int probeEnvCount;
static int probeEnvLookups;
char *getenv(const char *name)
{
    int i;
    probeEnvLookups++;
    for (i = 0; i < probeEnvCount; i++)
    {
        if (probeEnvValues[i] && strcmp(probeEnvNames[i], name) == 0)
            return (char *)probeEnvValues[i];
    }
    return NULL;
}
static void probe_env_set(const char *name, const char *value)
{
    int i;
    for (i = 0; i < probeEnvCount; i++)
    {
        if (strcmp(probeEnvNames[i], name) == 0)
        {
            probeEnvValues[i] = value;
            return;
        }
    }
    probeEnvNames[probeEnvCount] = name;
    probeEnvValues[probeEnvCount] = value;
    probeEnvCount++;
}
static void probe_env_unset(const char *name)
{
    int i;
    for (i = 0; i < probeEnvCount; i++)
    {
        if (strcmp(probeEnvNames[i], name) == 0)
        {
            probeEnvValues[i] = NULL;
            return;
        }
    }
}
''' + source + r'''
int main(int argc, char **argv)
{
    gX_RendererGFX gfx;
    memset(&gfx, 0, sizeof(gfx));
    if (argc < 2) return 2;
    if (strcmp(argv[1], "default") == 0)
    {
        int lookups;
        assert(gfx_cube_cache_allowed(&gfx) == 1);
        lookups = probeEnvLookups;
        assert(lookups >= 30);
        probe_env_set("GX_CUBEMAP_FACE_DEBUG", "1");
        assert(gfx_cube_cache_allowed(&gfx) == 1);
        assert(probeEnvLookups == lookups);
        gfx.state.ENABLE_PROCEDURAL_SKY = 1;
        gfx.sky.starDensity = 1.0f;
        gfx.sky.starBrightness = 1.0f;
        gfx.sky.starTwinkle = 1.0f;
        gfx.sun.dir.y = 1.0f;
        assert(gfx_cube_cache_allowed(&gfx) == 0);
        gfx.sky.starTwinkle = 0.0f;
        assert(gfx_cube_cache_allowed(&gfx) == 1);
        gfx.sky.starTwinkle = 1.0f;
        gfx.sun.dir.y = -1.0f;
        assert(gfx_cube_cache_allowed(&gfx) == 1);
        assert(probeEnvLookups == lookups);
        assert(gfx_cube_cache_allowed(NULL) == 0);
    }
    else if (strcmp(argv[1], "blocked") == 0)
    {
        int lookups;
        probe_env_set("GX_DYNAMIC_ORIGIN_TRACE", "");
        assert(gfx_cube_cache_allowed(&gfx) == 0);
        lookups = probeEnvLookups;
        probe_env_unset("GX_DYNAMIC_ORIGIN_TRACE");
        assert(gfx_cube_cache_allowed(&gfx) == 0);
        assert(probeEnvLookups == lookups);
    }
    else if (strcmp(argv[1], "oracle") == 0)
    {
        int lookups;
        probe_env_set("GX_T_ORACLESEED", "0");
        assert(gfx_cube_cache_allowed(&gfx) == 0);
        lookups = probeEnvLookups;
        probe_env_unset("GX_T_ORACLESEED");
        assert(gfx_cube_cache_allowed(&gfx) == 0);
        assert(probeEnvLookups == lookups);
    }
    else if (strcmp(argv[1], "optout") == 0)
    {
        probe_env_set("GX_T_CUBEMAP_REUSE", "0");
        assert(gfx_cube_cache_allowed(&gfx) == 0);
        assert(probeEnvLookups == 1);
        probe_env_unset("GX_T_CUBEMAP_REUSE");
        assert(gfx_cube_cache_allowed(&gfx) == 0);
        assert(probeEnvLookups == 1);
    }
    else if (strcmp(argv[1], "optout_empty") == 0)
    {
        int lookups;
        probe_env_set("GX_T_CUBEMAP_REUSE", "");
        assert(gfx_cube_cache_allowed(&gfx) == 1);
        lookups = probeEnvLookups;
        probe_env_set("GX_CUBEMAP_FACE_DEBUG", "1");
        assert(gfx_cube_cache_allowed(&gfx) == 1);
        assert(probeEnvLookups == lookups);
    }
    else if (strcmp(argv[1], "optout_on") == 0)
    {
        probe_env_set("GX_T_CUBEMAP_REUSE", "1");
        assert(gfx_cube_cache_allowed(&gfx) == 1);
    }
    else return 3;
    puts("CUBE_ALLOWED: PASS");
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="gx_cube_allowed_") as directory:
            path = Path(directory)
            (path / "probe.c").write_text(probe)
            compiler = shlex.split(os.environ.get("CC", "cc"))
            subprocess.run([*compiler, "-std=gnu11", "-O0", "-g", "-Wall",
                            "-Wextra", "-Werror", str(path / "probe.c"),
                            "-o", str(path / "probe"), "-lm"], check=True)
            for scenario in ("default", "blocked", "oracle", "optout",
                             "optout_empty", "optout_on"):
                result = subprocess.run([str(path / "probe"), scenario],
                                        check=True, capture_output=True,
                                        text=True)
                self.assertIn("CUBE_ALLOWED: PASS", result.stdout)

    def test_face_callback_aggregates_sky_and_raw_rejections(self):
        start = self.draw.index("static gX_I0 gfx_cubemap_draw_face")
        end = self.draw.index("//opencode: render a one-time, sky-only cubemap",
                              start)
        face = self.draw[start:end]
        for token in (
            "accepted = 1;", "gX_I1 skyAccepted", "if (!skyAccepted) accepted = 0;",
            "gX_RHI_Validate_DrawRejects()", "gX_RHI_RawDrawRejects()",
            "gX_RHI_RejectNextRawDraw()", "gX_RHI_ClearNextRawDrawReject()",
            "if (accepted && faceLocal)",
            "gX_Cubemap_FaceAccept(accepted)", "GX_T_CUBEMAP_FACE_SKY_REJECT",
            "GX_T_CUBEMAP_FACE_RAW_REJECT",
        ):
            self.assertIn(token, face)
        self.assertIn("gX_Cubemap_FaceAccepted()", self.cubemap)
        self.assertIn("g_rawDrawRejects++", self.gl_draw)
        self.assertIn("gX_RHI_RawDrawRejects", self.gl_draw)

    def test_runtime_audit_check_witnesses_reload_bypass_and_recovery(self):
        for token in (
            "GX_T_COOKIE_RELOAD_TEST", "GX_T_CUBEMAP_REUSE",
            "failed cookie replacement modified the original asset",
            "out-of-root cookie replacement modified the original asset",
            "cookie replacement touched an existing temporary file",
            "one-shot raw reject escaped zero-eligible capture",
            "six-callback capture on the injected frame",
            "out-of-root cookie replacement was not rejected",
            "binary=str(binary)",
            "GX_CUBEMAP_FACE_DEBUG",
            "GX_T_CAPTURE_SCREEN_SPACE_LEGACY",
            "GX_T_CAPTURE_SCREEN_SPACE_TRACE",
            "GX_T_CUBEMAP_FACE_SKY_REJECT",
            "GX_T_CUBEMAP_FACE_RAW_REJECT",
            "GX_T_MODEL_ZERO_VAO_ANY_FRAME",
            "model rejection frame not rejected once",
            "model rejection did not recover",
            "model rejection recovery image differs from clean control",
            'delta(reload_on_img, reload_off_img)["max"] == 0.0',
            'delta(base_img, off_img)["max"] == 0.0',
            "rejection did not return to reuse",
            "rejection recovery image differs from clean control",
        ):
            self.assertIn(token, self.cache_audit)
        editor = (ROOT / "src/tools/gfx/gfx_editor.cpp").read_text()
        for token in (
            "GX_T_COOKIE_RELOAD_TEST", "COOKIE_RELOAD_TEST:",
            "gX_Platform_RealPath", "gfx_cookie_resolve_path",
            'fopen(tempPath, "wbx")', "resolvedDestination",
            "resolvedSource", "resolvedRoot",
        ):
            self.assertIn(token, editor)


if __name__ == "__main__":
    unittest.main()
