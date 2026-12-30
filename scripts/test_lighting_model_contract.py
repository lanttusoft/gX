#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu
# This file is part of gX. See LICENSE.

#ai: display-free source contract for GX-I126. The authored enum is ordered
#   Unlit..PBR, -1 is the legacy resolver, and one shader dispatch owns the
#   five branches.

from pathlib import Path
import subprocess
import tempfile
import unittest

from gfx_editor_sources import editor_source_text


ROOT = Path(__file__).resolve().parents[1]
MODEL_H = ROOT / "src/renderer/gfx/model.h"
SCHEMA = ROOT / "src/renderer/gfx/schema.c"
MODEL_C = ROOT / "src/renderer/gfx/model.c"
FRAG = ROOT / "resources/shader/standard.frag"
VERT = ROOT / "resources/shader/standard.vert"
EDITOR = ROOT / "src/tools/gfx/gfx_editor.cpp"
TESTS = ROOT / "src/main_tests.c"


class LightingModelContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model_h = MODEL_H.read_text()
        cls.schema = SCHEMA.read_text()
        cls.model_c = MODEL_C.read_text()
        cls.frag = FRAG.read_text()
        cls.vert = VERT.read_text()
        cls.editor = editor_source_text()
        cls.tests = TESTS.read_text()

    def test_enum_is_canonical_and_has_unset(self):
        for token in (
                "gX_LIGHTING_MODEL_UNSET = -1",
                "gX_LIGHTING_MODEL_UNLIT = 0",
                "gX_LIGHTING_MODEL_FLAT = 1",
                "gX_LIGHTING_MODEL_GOURAUD = 2",
                "gX_LIGHTING_MODEL_PHONG = 3",
                "gX_LIGHTING_MODEL_PBR = 4"):
            self.assertIn(token, self.model_h)
        self.assertIn("gX_I32  lightingModel;", self.model_h)
        self.assertIn("gX_RendererGFX_LightingModel_String", self.model_h)

    def test_preset_default_is_legacy_not_unlit(self):
        self.assertIn('GX_SCHEMA_I32_DEF("lightingModel"', self.schema)
        self.assertIn("lightingModel, -1", self.schema)
        self.assertIn("model->params.lightingModel = gX_LIGHTING_MODEL_UNSET;",
                      self.model_c)

    def test_legacy_resolver_keeps_old_precedence(self):
        start = self.model_c.index("gX_RendererGFX_Model_LightingModel")
        end = self.model_c.index("\n}\n", start) + 3
        body = self.model_c[start:end]
        for token in ("ENABLE_GOURAUD", "usePBR", "shaderQuality",
                      "ENABLE_PHONG", "ENABLE_FLAT",
                      "gX_LIGHTING_MODEL_UNSET"):
            self.assertIn(token, body)
        self.assertIn("authored > gX_LIGHTING_MODEL_PBR", body)

    def test_shader_has_one_dispatch_and_all_five_branches(self):
        self.assertIn("uniform int lightingModel = -1;", self.frag)
        self.assertIn("uniform int lightingModel = -1;", self.vert)
        for value in (0, 1, 2, 3, 4):
            self.assertIn(f"lightingModel == {value}", self.frag)
        self.assertIn("vec3 gX_FaceNormal()", self.frag)
        self.assertIn("lightingModel == 1) return gX_FaceNormal();", self.frag)
        self.assertIn("if (lightingModel == 2) {", self.vert)

    def test_unlit_skips_lighting_receivers(self):
        self.assertIn("if (lightingModel != 0)\n        color.rgb += "
                      "gX_LightmapContribution", self.frag)
        self.assertIn(
            "if (lightingModel != 0 && enableRefraction == 1)", self.frag)
        self.assertIn(
            "if (lightingModel != 0\n        && (enableReflections == 1", self.frag)
        self.assertIn("if (lightingModel != 0) {\n        float ssaoGate",
                      self.frag)
        self.assertIn("float ssrOutputAlpha = (lightingModel == 0)", self.frag)
        self.assertIn("if (lightingModel != 4) {", self.frag)

    def test_legacy_alias_and_editor_selector(self):
        self.assertIn('GX_SCHEMA_BOOL("usePBR"', self.schema)
        self.assertIn('"Legacy (scene)", "Unlit", "Flat", "Gouraud", "Phong", "PBR"',
                      self.editor)
        self.assertIn("PBR renders as Phong at Low quality.", self.editor)
        self.assertIn("Legacy alias: usePBR=%d", self.editor)

    def test_native_resolver_witness_exists(self):
        self.assertIn("gX_Tests_LightingModel", self.tests)
        self.assertIn("gX_Tests_LightingModel();", self.tests)

    #ai: GX-I349 — per-model hot hooks cache launch-time env values once.
    def test_model_draw_hot_paths_use_env_cache(self):
        self.assertIn("typedef struct gfx_model_env_cache", self.model_c)
        self.assertIn("gfx_model_env_init", self.model_c)
        self.assertIn("gfx_model_env_get", self.model_c)
        draw_start = self.model_c.index("gX_I1 gX_RendererGFX_Model_Draw(")
        draw_end = self.model_c.index(
            "\ngX_I1 gX_RendererGFX_Model_Draw_Occluded(", draw_start)
        bodies = {"Model_Draw": self.model_c[draw_start:draw_end]}
        for marker in ("gfx_model_material_debug_mode(",
                       "gfx_probe_trace_upload(",
                       "gfx_probe_debug_select(",
                       "gfx_model_zero_vao_forced("):
            start = self.model_c.index(marker)
            end = self.model_c.index("\n}\n", start) + 3
            bodies[marker] = self.model_c[start:end]
        instanced_start = self.model_c.rindex(
            "static gX_I1 gfx_model_draw_instanced(")
        instanced_end = self.model_c.index("\n}\n", instanced_start) + 3
        bodies["gfx_model_draw_instanced"] = self.model_c[
            instanced_start:instanced_end]
        for name, body in bodies.items():
            if name == "gfx_model_material_debug_mode(":
                self.assertNotIn('getenv("GX_MATERIAL_DEBUG_MODE")', body)
                self.assertLess(
                    body.index("if (!env->materialDebugEnabled) return -1;"),
                    body.index('getenv("GX_MATERIAL_DEBUG_RESOURCE")'))
                self.assertIn(
                    "if (!resource || !resource[0] || nameSelected == indexSelected) return -1;",
                    body)
            elif name == "gfx_model_draw_instanced":
                self.assertNotIn("getenv(", body, name)
                self.assertIn("gfx_model_env_get()->instancedTrace", body)
            else:
                self.assertNotIn("getenv(", body, name)
                self.assertIn("env->", body, name)

    def test_model_env_cache_parsing_native(self):
        start = self.model_c.index(
            "#ifndef GX_LEAN_RELEASE\ntypedef struct gfx_model_frame_hook")
        getter = self.model_c.index(
            "static const gfx_model_env_cache *gfx_model_env_get", start)
        end = self.model_c.index("\n}\n", getter) + 3
        cache_source = self.model_c[start:end]
        matcher = self.model_c.index(
            "static gX_I1 gfx_frame_hook_matches(const gfx_model_frame_hook *hook)")
        matcher_end = self.model_c.index("\n}\n", matcher) + 3
        matcher_source = self.model_c[matcher:matcher_end]
        probe = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef void gX_I0;
typedef _Bool gX_I1;
typedef int32_t gX_I32;
typedef int64_t gX_I64;
typedef uint64_t gX_U64;
typedef char gX_I8;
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
        if (strcmp(probeEnvNames[i], name) == 0)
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
''' + cache_source + r'''
#ifndef GX_LEAN_RELEASE
typedef struct ProbeMainData { gX_U64 frameCount; } ProbeMainData;
static ProbeMainData maindata;
''' + matcher_source + r'''
#endif
static void probe_env_reset(void)
{
    probeEnvCount = 0;
    probeEnvLookups = 0;
    gfx_model_env.ready = 0;
}
int main(void)
{
    const gfx_model_env_cache *env;
    probe_env_reset();
    env = gfx_model_env_get();
    assert(env->ready == 1);
    assert(probeEnvLookups > 0);
    assert(env->oracleMatteOn == 0);
    assert(env->planarAdmitTrace == 0);
    assert(env->oracleGgxOn == 0);
    assert(env->oracleBounceOn == 0);
    assert(env->oracleSeedOn == 0);
    assert(env->oraclePathOn == 0);
    assert(env->oracleEstOn == 0);
    assert(env->oracleRays == 1);
    assert(env->planarBounceLegacy == 0);
    assert(env->planarCaptureTrace == 0);
    assert(env->planarWeightDebug == 0);
    assert(env->curvedNormalWeight == 0);
    assert(env->curvedDirDebug == 0);
    assert(env->curvedLegacyBox == 0);
    assert(env->probeBlendOn == 1);
    assert(env->probeTraceBoxCorrect == 0);
    assert(env->dynamicLegacyOrigin == 0);
    assert(env->dynamicOriginTrace == 0);
    assert(env->reflectionTraceActive == 0);
    assert(env->reflectionTraceFrame == 0);
    assert(env->planarBindTrace == 0);
    assert(env->skinTrace == 0);
    assert(env->materialDebugEnabled == 0);
    assert(env->probeTraceMode == 0);
    assert(env->probeDebugActive == 0);
#ifndef GX_LEAN_RELEASE
    assert(env->dynamicBindTrace == 0);
    assert(env->ssrReceiverTrace == 0);
    assert(env->planarOwnerOffset == 0);
    assert(env->reflectionPrepassTrace == 0);
    assert(env->materialUniformTrace == 0);
    assert(env->transparentDepthTrace == 0);
    assert(env->instancedTrace == 0);
    assert(env->zeroVaoFrame.active == 0);
    assert(env->zeroVaoFrame.range == 0);
    assert(env->zeroVaoFrame.start == 0);
    assert(env->zeroVaoFrame.end == 0);
    assert(env->zeroVaoAnyFrame.active == 0);
    assert(env->zeroVaoGlassFrame.active == 0);
#endif
    {
        const gfx_model_env_cache *again;
        int lookups = probeEnvLookups;
        probe_env_set("GX_T_ORACLE_MATTE", "1");
        probe_env_set("GX_T_ORACLEPATH", "1");
        probe_env_set("GX_T_ORACLERAYS", "4");
        again = gfx_model_env_get();
        assert(again == env);
        assert(probeEnvLookups == lookups);
        assert(env->oracleMatteOn == 0);
        assert(env->oraclePathOn == 0);
        assert(env->oracleRays == 1);
    }

    probe_env_reset();
    probe_env_set("GX_T_DYNAMIC_BIND_TRACE", "1");
    probe_env_set("GX_T_ORACLE_MATTE", "1");
    probe_env_set("GX_T_PLANAR_ADMIT_TRACE", "1");
    probe_env_set("GX_T_ORACLE_GGX", "1");
    probe_env_set("GX_T_ORACLE_BOUNCE", "0");
    probe_env_set("GX_T_ORACLESEED", "1");
    probe_env_set("GX_T_ORACLEPATH", "0");
    probe_env_set("GX_T_ORACLEEST", "1");
    probe_env_set("GX_T_ORACLERAYS", "99");
    probe_env_set("GX_T_PLANAR_BOUNCE_LEGACY", "1");
    probe_env_set("GX_T_SSR_RECEIVER_TRACE", "1");
    probe_env_set("GX_T_PLANAR_CAPTURE_TRACE", "1");
    probe_env_set("GX_T_PLANAR_OWNER_ID_OFFSET", "99");
    probe_env_set("GX_T_PLANAR_WEIGHT_DEBUG", "0");
    probe_env_set("GX_T_CURVED_NORMAL_WEIGHT", "1");
    probe_env_set("GX_T_CURVED_DIR_DEBUG", "00");
    probe_env_set("GX_T_CURVED_LEGACY_BOX", "0");
    probe_env_set("GX_PROBE_BLEND", "0");
    probe_env_set("GX_PROBE_BOX_CORRECT", "1");
    probe_env_set("GX_T_DYNAMIC_LEGACY_ORIGIN", "1");
    probe_env_set("GX_DYNAMIC_ORIGIN_TRACE", "");
    probe_env_set("GX_T_REFLECTION_TRACE", "42");
    probe_env_set("GX_T_PLANAR_BIND_TRACE", "1");
    probe_env_set("GX_SKIN_TRACE", "0");
    probe_env_set("GX_T_REFLECTION_PREPASS_TRACE", "1");
    probe_env_set("GX_MATERIAL_UNIFORM_TRACE", "1");
    probe_env_set("GX_T_TRANSPARENT_DEPTH_TRACE", "1");
    probe_env_set("GX_T_INSTANCED_TRACE", "1");
    probe_env_set("GX_MATERIAL_DEBUG_MODE", "baseColorMap");
    probe_env_set("GX_MATERIAL_DEBUG_RESOURCE", "res");
    probe_env_set("GX_MATERIAL_DEBUG_MATERIAL", "mat");
    probe_env_set("GX_MATERIAL_DEBUG_MATERIAL_INDEX", "2");
    probe_env_set("GX_PROBE_TRACE_MODE", "15");
    probe_env_set("GX_PROBE_DEBUG_INDEX", "3");
    probe_env_set("GX_T_MODEL_ZERO_VAO_FRAME", "5");
    probe_env_set("GX_T_MODEL_ZERO_VAO_ANY_FRAME", "50:51");
    probe_env_set("GX_T_MODEL_ZERO_VAO_GLASS_FRAME", "10:20");
    probe_env_set("GX_T_MODEL_ZERO_VAO_MATERIAL_FRAME", "1:2");
    probe_env_set("GX_T_MODEL_ZERO_VAO_OWNER_FRAME", "30");
    probe_env_set("GX_T_MODEL_ZERO_VAO_COVERAGE_FRAME", "40:41");
    env = gfx_model_env_get();
    assert(env->oracleMatteOn == 1);
    assert(env->planarAdmitTrace == 1);
    assert(env->oracleGgxOn == 1);
    assert(env->oracleBounceOn == 0);
    assert(env->oracleSeedOn == 1);
    assert(env->oraclePathOn == 0);
    assert(env->oracleEstOn == 1);
    assert(env->oracleRays == 4);
    assert(env->planarBounceLegacy == 1);
    assert(env->planarCaptureTrace == 1);
    assert(env->planarWeightDebug == 0);
    assert(env->curvedNormalWeight == 1);
    assert(env->curvedDirDebug == 1);
    assert(env->curvedLegacyBox == 0);
    assert(env->probeBlendOn == 0);
    assert(env->probeTraceBoxCorrect == 1);
    assert(env->dynamicLegacyOrigin == 1);
    assert(env->dynamicOriginTrace == 1);
    assert(env->reflectionTraceActive == 1);
    assert(env->reflectionTraceFrame == 42);
    assert(env->planarBindTrace == 1);
    assert(env->skinTrace == 0);
    assert(env->materialDebugEnabled == 1);
    assert(env->probeTraceMode == 15);
    assert(env->probeDebugActive == 1);
    assert(env->probeDebugStart == 3);
#ifndef GX_LEAN_RELEASE
    assert(env->dynamicBindTrace == 1);
    assert(env->ssrReceiverTrace == 1);
    assert(env->planarOwnerOffset == 16);
    assert(env->reflectionPrepassTrace == 1);
    assert(env->materialUniformTrace == 1);
    assert(env->transparentDepthTrace == 1);
    assert(env->instancedTrace == 1);
    assert(env->zeroVaoFrame.active == 1);
    assert(env->zeroVaoFrame.range == 0);
    assert(env->zeroVaoFrame.start == 5);
    assert(env->zeroVaoAnyFrame.active == 1);
    assert(env->zeroVaoAnyFrame.range == 1);
    assert(env->zeroVaoAnyFrame.start == 50);
    assert(env->zeroVaoAnyFrame.end == 51);
    assert(env->zeroVaoGlassFrame.active == 1);
    assert(env->zeroVaoGlassFrame.range == 1);
    assert(env->zeroVaoGlassFrame.start == 10);
    assert(env->zeroVaoGlassFrame.end == 20);
    assert(env->zeroVaoMaterialFrame.active == 1);
    assert(env->zeroVaoMaterialFrame.range == 1);
    assert(env->zeroVaoMaterialFrame.start == 1);
    assert(env->zeroVaoMaterialFrame.end == 2);
    assert(env->zeroVaoOwnerFrame.active == 1);
    assert(env->zeroVaoOwnerFrame.range == 0);
    assert(env->zeroVaoOwnerFrame.start == 30);
    assert(env->zeroVaoCoverageFrame.active == 1);
    assert(env->zeroVaoCoverageFrame.range == 1);
    assert(env->zeroVaoCoverageFrame.start == 40);
    assert(env->zeroVaoCoverageFrame.end == 41);
#endif

    probe_env_reset();
    probe_env_set("GX_T_PLANAR_OWNER_ID_OFFSET", "-99");
    probe_env_set("GX_T_ORACLERAYS", "0");
    probe_env_set("GX_PROBE_BOX_CORRECT", "0");
    probe_env_set("GX_PROBE_TRACE_MODE", "9");
    probe_env_set("GX_PROBE_DEBUG_INDEX", "12");
    probe_env_set("GX_MATERIAL_DEBUG_MODE", "other");
    probe_env_set("GX_T_MODEL_ZERO_VAO_FRAME", "");
    env = gfx_model_env_get();
    assert(env->oracleRays == 1);
    assert(env->probeTraceBoxCorrect == 0);
    assert(env->probeTraceMode == 9);
    assert(env->probeDebugActive == 0);
    assert(env->materialDebugEnabled == 0);
    assert(env->probeBlendOn == 1);
#ifndef GX_LEAN_RELEASE
    assert(env->planarOwnerOffset == -16);
    assert(env->zeroVaoFrame.active == 0);
    assert(env->zeroVaoFrame.range == 0);
#endif

    probe_env_reset();
    probe_env_set("GX_T_ORACLE_MATTE", "");
    probe_env_set("GX_T_ORACLE_GGX", "00");
    probe_env_set("GX_T_ORACLERAYS", "999999999999999999999999");
    probe_env_set("GX_T_PLANAR_OWNER_ID_OFFSET", "999999999999999999999999");
    probe_env_set("GX_PROBE_TRACE_MODE", "05");
    probe_env_set("GX_PROBE_DEBUG_INDEX", "4");
    probe_env_set("GX_MATERIAL_DEBUG_MODE", "baseColorMapX");
    env = gfx_model_env_get();
    assert(env->oracleMatteOn == 1);
    assert(env->oracleGgxOn == 0);
    assert(env->oracleRays == 4);
    assert(env->probeTraceMode == 0);
    assert(env->probeDebugActive == 0);
    assert(env->materialDebugEnabled == 0);
#ifndef GX_LEAN_RELEASE
    assert(env->planarOwnerOffset == 16);
    {
        gfx_model_frame_hook h;
        h = gfx_model_frame_parse((const gX_I8 *)"");
        assert(h.active == 0 && h.range == 0);
        h = gfx_model_frame_parse((const gX_I8 *)"5");
        assert(h.active == 1 && h.range == 0 && h.start == 5);
        maindata.frameCount = 4;
        assert(gfx_frame_hook_matches(&h) == 0);
        maindata.frameCount = 5;
        assert(gfx_frame_hook_matches(&h) == 1);
        maindata.frameCount = 6;
        assert(gfx_frame_hook_matches(&h) == 0);
        h = gfx_model_frame_parse((const gX_I8 *)"10:20");
        assert(h.active == 1 && h.range == 1 && h.start == 10 && h.end == 20);
        maindata.frameCount = 9;
        assert(gfx_frame_hook_matches(&h) == 0);
        maindata.frameCount = 10;
        assert(gfx_frame_hook_matches(&h) == 1);
        maindata.frameCount = 19;
        assert(gfx_frame_hook_matches(&h) == 1);
        maindata.frameCount = 20;
        assert(gfx_frame_hook_matches(&h) == 0);
        h = gfx_model_frame_parse((const gX_I8 *)"20:10");
        maindata.frameCount = 15;
        assert(gfx_frame_hook_matches(&h) == 0);
        h = gfx_model_frame_parse((const gX_I8 *)":5");
        assert(h.active == 1 && h.range == 1 && h.start == 0 && h.end == 5);
        maindata.frameCount = 0;
        assert(gfx_frame_hook_matches(&h) == 1);
        maindata.frameCount = 4;
        assert(gfx_frame_hook_matches(&h) == 1);
        maindata.frameCount = 5;
        assert(gfx_frame_hook_matches(&h) == 0);
        h = gfx_model_frame_parse((const gX_I8 *)"5:");
        assert(h.active == 1 && h.range == 1 && h.end == 0);
        maindata.frameCount = 5;
        assert(gfx_frame_hook_matches(&h) == 0);
        h = gfx_model_frame_parse((const gX_I8 *)" 5");
        maindata.frameCount = 5;
        assert(gfx_frame_hook_matches(&h) == 1);
        h = gfx_model_frame_parse((const gX_I8 *)"-1");
        assert(h.active == 1 && h.start == (gX_U64)-1);
        maindata.frameCount = 0;
        assert(gfx_frame_hook_matches(&h) == 0);
    }
#endif
    puts("MODEL_ENV_CACHE: PASS");
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="gx_model_env_") as directory:
            path = Path(directory)
            (path / "probe.c").write_text(probe)
            for defines in ((), ("-DGX_LEAN_RELEASE",)):
                subprocess.run(["cc", "-std=gnu11", "-O0", "-g", "-Wall",
                                "-Wextra", "-Werror", *defines,
                                str(path / "probe.c"),
                                "-o", str(path / "probe")], check=True)
                result = subprocess.run([str(path / "probe")], check=True,
                                        capture_output=True, text=True)
                self.assertIn("MODEL_ENV_CACHE: PASS", result.stdout)


if __name__ == "__main__":
    unittest.main()
