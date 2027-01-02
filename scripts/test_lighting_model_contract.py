#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu
# This file is part of gX. See LICENSE.

#ai: display-free source contract for GX-I126. The authored enum is ordered
#   Unlit..PBR, -1 is the legacy resolver, and one shader dispatch owns the
#   five branches.

import json
import os
import re
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

import numpy as np

import gfx_skin_bones_check as skin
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

    #ai: GX-I366 slice 1 — skinned point-shadow witness and route/reset wiring.
    def test_skin_bones_gate_covers_point_shadow_pose_and_layered_fallback(self):
        script = (ROOT / "scripts" / "gfx_skin_bones_check.py").read_text()
        for token in (
                "def point_fixture(",
                "def capture_point_pair(",
                "GX_T_POINT_SHADOWS_FROM",
                "def point_trace(",
                "def parse_skin_traces(",
                "def animated_shadow_metrics(",
                "def require_animated_shadows(",
                "FLOOR_SATURATION_MAX",
                "LAYERED_FALLBACK",
                "for layered in (False, True):",
                '"LAYERED_SHADOWS: active"',
                "layered_fallback=exact",
                "did not track pose",
                "layered-requested skinned "):
            self.assertIn(token, script)
        self.assertIn(
            "GX_SKIN_TRACE: pass=point model=%s bones=%d uploaded=%d cap=%d",
            self.model_c)
        draw_meshes = self.model_c[self.model_c.index(
            "gX_RendererGFX_Model_PointShadow_DrawMeshes("):
            self.model_c.index("\n}\n", self.model_c.index(
                "gX_RendererGFX_Model_PointShadow_DrawMeshes(")) + 3]
        self.assertIn("gX_RHI_UniformMatrix(gfx->pointDepth.boneMatricesLoc",
                      draw_meshes)
        self.assertIn("gX_RendererGFX_Model_MeshSkinning(model,", draw_meshes)
        draw_c = (ROOT / "src/renderer/gfx/draw.c").read_text()
        self.assertIn("gX_RHI_UniformInt(gfx->pointDepth.useSkinningLoc, 0);",
                      draw_c)
        self.assertIn("LAYERED_SHADOWS: fallback=skinned", draw_c)
        self.assertIn("!model->model.boneMatrices || "
                      "model->model.skeleton.boneCount <= 0", self.model_c)
        self.assertIn("material->alphaMode", self.model_c)

    #ai: GX-I366 slice 1 — strict skinned shadow trace parser controls.
    def test_skin_trace_parser_rejects_malformed_and_missing_uploads(self):
        good = ("[ INFO ] GX_SKIN_TRACE: pass=point "
                "model=skinprobe80.glb bones=80 uploaded=80 cap=128\n")
        self.assertEqual(skin.parse_skin_traces(good), [
            ("point", "skinprobe80.glb", 80, 80, 128)])
        self.assertEqual(skin.point_trace(good), skin.parse_skin_traces(good))
        cases = (
            (good + "GX_SKIN_TRACE truncated\n",
             "malformed GX_SKIN_TRACE"),
            ("GX_SKIN_TRACE: pass=point model=skinprobe80.glb bones=80 "
             "uploaded=79 cap=128\n", "trace tuples"),
            ("GX_SKIN_TRACE: pass=point model=other.glb bones=80 "
             "uploaded=80 cap=128\n", "unexpected skin trace model"),
            ("GX_SKIN_TRACE: pass=main model=skinprobe80.glb bones=80 "
             "uploaded=80 cap=128\n", "missing point pass trace"),
            ("GX_SKIN_TRACE: pass=bad model=skinprobe80.glb bones=80 "
             "uploaded=80 cap=128\n", "unexpected skin trace pass"),
        )
        for log, pattern in cases:
            with self.subTest(pattern=pattern):
                with self.assertRaisesRegex(RuntimeError, pattern):
                    skin.point_trace(log)

    #ai: GX-I366 slice 1 — floor-isolated animated shadow validation controls.
    def test_animated_shadow_metrics_reject_frozen_or_ribbon_only_motion(self):
        def pair(shadow_x0, shadow_x1, caster_x):
            off = np.full((200, 200, 3), 200.0, dtype=np.float32)
            on = off.copy()
            on[80:160, shadow_x0:shadow_x1] = 100.0
            for image in (off, on):
                image[80:120, caster_x:caster_x + 20] = (40.0, 180.0, 90.0)
            return off, on

        t0_off, t0_on = pair(20, 80, 90)
        t1_off, t1_on = pair(100, 160, 10)
        metrics = skin.animated_shadow_metrics(
            t0_off, t0_on, t1_off, t1_on)
        self.assertGreaterEqual(metrics["visible_floor"], 10000)
        self.assertGreaterEqual(metrics["t0_count"], 4000)
        self.assertGreaterEqual(metrics["t1_count"], 4000)
        self.assertGreaterEqual(metrics["gained"], 1000)
        self.assertGreaterEqual(metrics["lost"], 500)
        skin.require_animated_shadows("synthetic", metrics)

        frozen_off, frozen_on = pair(20, 80, 90)
        frozen1_off, frozen1_on = pair(20, 80, 10)
        frozen = skin.animated_shadow_metrics(
            frozen_off, frozen_on, frozen1_off, frozen1_on)
        self.assertEqual(frozen["xor"], 0)
        with self.assertRaisesRegex(RuntimeError, "did not track pose"):
            skin.require_animated_shadows("synthetic", frozen)

        ribbon0_off = np.full((200, 200, 3), 200.0, dtype=np.float32)
        ribbon0_on = ribbon0_off.copy()
        ribbon0_off[80:120, 90:110] = (40.0, 180.0, 90.0)
        ribbon0_on[80:120, 90:110] = (40.0, 180.0, 90.0)
        ribbon1_off = np.full((200, 200, 3), 200.0, dtype=np.float32)
        ribbon1_on = ribbon1_off.copy()
        ribbon1_off[80:120, 10:30] = (40.0, 180.0, 90.0)
        ribbon1_on[80:120, 10:30] = (40.0, 180.0, 90.0)
        ribbon = skin.animated_shadow_metrics(
            ribbon0_off, ribbon0_on, ribbon1_off, ribbon1_on)
        self.assertEqual(ribbon["t0_count"], 0)
        with self.assertRaisesRegex(RuntimeError, "t0_count shadow too small"):
            skin.require_animated_shadows("synthetic", ribbon)

        # Caster self-shadow differences are not floor receiver evidence.
        caster_t0_off = np.full((200, 200, 3), 200.0, dtype=np.float32)
        caster_t0_on = caster_t0_off.copy()
        caster_t0_on[80:160, 20:80] = 100.0
        caster_t0_off[60:90, 90:190] = (40.0, 180.0, 90.0)
        caster_t0_on[60:90, 90:190] = (20.0, 100.0, 50.0)
        caster_t1_off = np.full((200, 200, 3), 200.0, dtype=np.float32)
        caster_t1_on = caster_t1_off.copy()
        caster_t1_on[80:160, 20:80] = 100.0
        caster_t1_off[60:90, 10:110] = (40.0, 180.0, 90.0)
        caster_t1_on[60:90, 10:110] = (20.0, 100.0, 50.0)
        caster_only = skin.animated_shadow_metrics(
            caster_t0_off, caster_t0_on, caster_t1_off, caster_t1_on)
        self.assertEqual(caster_only["xor"], 0)
        with self.assertRaisesRegex(RuntimeError, "did not track pose"):
            skin.require_animated_shadows("synthetic", caster_only)

    #ai: GX-I366 slice 1 — mocked point-pair captures reject bad manifest/route/trace.
    def test_capture_point_pair_rejects_bad_manifest_route_and_trace(self):
        manifest = [
            {"frame": skin.PAIR_OFF_FRAME, "index": 0,
             "path": "frames/000000.png"},
            {"frame": skin.PAIR_ON_FRAME, "index": 1,
             "path": "frames/000001.png"},
        ]
        base_log = (
            "SHADOW_TEST_ON: frame=40 sun=0 point=1\n"
            "AUTOEXPOSURE_RESET: frame=40\n"
            "GL: layered shadows available=0\n"
            "GX_SKIN_TRACE: pass=point model=skinprobe80.glb "
            "bones=80 uploaded=80 cap=128\n")

        def invoke(entries, log, layered):
            run = Path(directory) / "run"
            run.mkdir(exist_ok=True)

            def run_scene(scene, env, **kwargs):
                capture = Path(env["GX_TEMPORAL_CAPTURE"])
                (capture / "frames").mkdir(exist_ok=True)
                for entry in entries:
                    if entry.get("path"):
                        (capture / entry["path"]).write_bytes(b"")
                (capture / "capture.json").write_text(
                    json.dumps({"frames": entries}))
                return SimpleNamespace(stdout=log)

            with mock.patch.object(skin.audit, "run_scene",
                                   side_effect=run_scene), \
                    mock.patch.object(
                        skin.audit, "load_rgb",
                        side_effect=lambda path: np.zeros(
                            (4, 4, 3), dtype=np.float32)):
                return skin.capture_point_pair(
                    run, f"case-{len(list(run.glob('case-*')))}",
                    0.0, layered)

        with tempfile.TemporaryDirectory(
                prefix="gx-skin-capture-", dir="/tmp/opencode") as directory:
            off, on, log = invoke(manifest, base_log, False)
            self.assertEqual(off.shape, (4, 4, 3))
            self.assertEqual(on.shape, (4, 4, 3))
            self.assertEqual(log, base_log)
            layered_log = base_log.replace(
                "available=0", "available=1") + (
                    "LAYERED_SHADOWS: fallback=skinned\n")
            invoke(manifest, layered_log, True)
            cases = (
                ([{**manifest[0], "index": 1}, manifest[1]], base_log,
                 False, "capture indices did not match"),
                ([manifest[0], {**manifest[1], "path": "frames/000002.png"}],
                 base_log, False, "capture paths did not match"),
                (manifest, base_log.replace(
                    "GL: layered shadows available=0\n", ""),
                 False, "layered shadow capability witness missing"),
                (manifest, base_log + "LAYERED_SHADOWS: active\n",
                 False, "layered route activated without request"),
                (manifest, base_log.replace(
                    "available=0", "available=1"), True,
                 "layered fallback witness missing"),
                (manifest, layered_log + "LAYERED_SHADOWS: active\n",
                 True, "layered route activated for skinned caster"),
                (manifest, base_log + "GL_INVALID_OPERATION\n",
                 False, "GL error line"),
                (manifest, base_log + "GL_INVALID_FRAMEBUFFER_OPERATION\n",
                 False, "GL error line"),
                (manifest, base_log + "GL_OUT_OF_MEMORY\n",
                 False, "GL error line"),
                (manifest, base_log + "0x0505\n",
                 False, "GL error line"),
                (manifest, base_log
                 + "GL_DEBUG [HIGH] src=0x824C id=7 warnings | group=raw\n",
                 False, "GL error line"),
                (manifest, base_log + "GX_SKIN_TRACE: garbage\n",
                 False, "malformed GX_SKIN_TRACE"),
            )
            for entries, log_text, layered, pattern in cases:
                with self.subTest(pattern=pattern):
                    with self.assertRaisesRegex(RuntimeError, pattern):
                        invoke(entries, log_text, layered)

    #ai: GX-I366 slice 1 — point/beauty captures strip hostile ambient hooks.
    def test_skin_scenario_env_strips_ambient_hooks(self):
        hostile = {
            "GX_SCRIPT_DIR": "/ambient/scripts",
            "GX_SCRIPT_STATE": "/ambient/state.json",
            "GX_HDRDUMP_RT": "ssr",
            "GX_HDRDUMP_PATH": "/ambient/out.bin",
            "GX_LOG_FILE": "/ambient/log.txt",
            "GX_LOG_CONSOLE": "0",
            "GX_CAPTURE_START": "5",
            "GX_CAPTURE_FRAMES": "9",
            "GX_TEMPORAL_CAPTURE": "/ambient/capture",
            "GX_GL43_CONTEXT": "1",
            "GX_LAYERED_SHADOWS": "1",
            "GX_GLASS_TEST_MOVE": "camera",
            "GX_RAW_OUTPUT": "1",
        }
        with mock.patch.dict(os.environ, hostile, clear=False):
            before = dict(os.environ)
            plain = skin.point_scene_env(
                Path("/run/capture"), Path("/run/fixture.json"), False)
            layered = skin.point_scene_env(
                Path("/run/capture"), Path("/run/fixture.json"), True)
            direct = skin.scenario_env({"GX_FIXED_DT": "0.5"})
            self.assertEqual(dict(os.environ), before)
        for environment in (plain, layered, direct):
            for key in hostile:
                if key in ("GX_TEMPORAL_CAPTURE", "GX_GL43_CONTEXT",
                           "GX_LAYERED_SHADOWS", "GX_SCRIPT_STATE",
                           "GX_CAPTURE_START", "GX_CAPTURE_FRAMES"):
                    continue
                self.assertNotIn(key, environment, key)
            self.assertEqual(environment["GX_SCRIPT_STATE"], "0")
        for key in ("GX_LOG_FILE", "GX_LOG_CONSOLE", "GX_HDRDUMP_RT",
                    "GX_HDRDUMP_PATH", "GX_GLASS_TEST_MOVE",
                    "GX_RAW_OUTPUT"):
            self.assertNotIn(key, plain, key)
        self.assertEqual(plain["GX_TEMPORAL_CAPTURE"], "/run/capture")
        self.assertEqual(plain["GX_CAPTURE_START"], "40")
        self.assertEqual(plain["GX_CAPTURE_FRAMES"], "2")
        self.assertNotIn("GX_GL43_CONTEXT", plain)
        self.assertNotIn("GX_LAYERED_SHADOWS", plain)
        self.assertEqual(layered["GX_GL43_CONTEXT"], "1")
        self.assertEqual(layered["GX_LAYERED_SHADOWS"], "1")
        self.assertEqual(layered["GX_SKIN_TRACE"], "1")
        self.assertEqual(layered["GX_NO_AE"], "1")
        self.assertEqual(direct["GX_FIXED_DT"], "0.5")
        self.assertEqual(direct["GX_SCRIPT_STATE"], "0")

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


    #ai: GX-I366 slice 4 — live Phong CSM coverage and authored shadow weights.
    def test_phong_csm_and_shadow_weights_contract(self):
        gate = (ROOT / "scripts/shadow_admission_check.py").read_text()
        for token in (
                "def phong_csm_fixture(",
                "def phong_csm_checks(",
                "SHADOW_CSM_PHONG: PASS",
                "diffuse_bias=0.25", "diffuse_bias=0.75",
                "spec_bias=0.0", "spec_bias=1.0",
                "shadowDiffuseBias", "shadowSpecularBias"):
            self.assertIn(token, gate)
        for token in (
                "float gX_SunShadowSample(",
                "gX_SunShadowSample(fs_in.fragPosition",
                "shadowDiffuseAttn = 1.0 - shadowDiffuseBias * shadow",
                "shadowSpecularAttn = 1.0 - shadowSpecularBias * shadow",
                "vDist > csmValidFar",
                "vDist > csmSplits.x && cascadeCount >= 2"):
            self.assertIn(token, self.frag)
        self.assertNotIn("1.0 - shadow * 0.85", self.frag)
        terrain = (ROOT / "resources/shader/gfx_terrain_depth.frag").read_text()
        for token in ("vDist > csmValidFar",
                      "vDist > csmSplits.x && cascadeCount >= 2",
                      "uniform float csmValidFar = 1.0e30;"):
            self.assertIn(token, terrain)

    #ai: GX-I366 slice 2 — live PBR/Phong range/far gate and direct-light source.
    def test_shadow_range_far_gate_covers_both_models_and_routes(self):
        gate = (ROOT / "scripts/shadow_admission_check.py").read_text()
        for token in (
                "RANGE_MODELS = (\"pbr\", \"phong\")",
                "RANGE_SHADOWED = {",
                "CLUSTERS: Init ran",
                "GL: detected version",
                "compute cull kernel loaded",
                "SHADOW_RANGE_FAR: PASS",
                "range_traces",
                "range_patches"):
            self.assertIn(token, gate)
        self.assertNotIn("worldDist > L_SHADOWRANGE(i)) continue", self.frag)
        self.assertNotIn("worldDistP > L_SHADOWRANGE(i)) continue", self.frag)
        self.assertIn("if (!(farPlane > 0.0) || currentDepth > farPlane) "
                      "return 0.0;", (ROOT / "resources/shader/common/shadow.glsl").read_text())
        clusters = re.sub(r"//[^\n]*", "",
            (ROOT / "src/renderer/gfx/clusters.c").read_text())
        self.assertNotIn("shadowRange", clusters)

if __name__ == "__main__":
    unittest.main()
