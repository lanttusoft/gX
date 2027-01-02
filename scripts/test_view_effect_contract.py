#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu
# This file is part of gX. See LICENSE.

#ai: display-free source contract for GX-I127. The view effect owns a separate
#   render camera/view; gameplay, shadow and screen-space UI paths keep their
#   existing camera owner.

import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
GFX = ROOT / "src" / "renderer" / "gfx"
VIEW_EFFECT = GFX / "view_effect.c"
UPDATE = GFX / "update.c"
PIPELINE = GFX / "gfx_pipeline.c"
ENV_PROBE_HEADER = r'''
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
typedef uint64_t gX_U64;
typedef float gX_F32;
typedef double gX_F64;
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
static void probe_env_reset(void)
{
    probeEnvCount = 0;
    probeEnvLookups = 0;
}
'''


class ViewEffectContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.view_effect = VIEW_EFFECT.read_text()
        cls.update = UPDATE.read_text()
        cls.pipeline = PIPELINE.read_text()

    def test_render_camera_is_separate_from_gameplay(self):
        self.assertIn("camera.render3D", self.view_effect)
        self.assertIn("camera.renderView", self.view_effect)
        self.assertIn("&camera.camera3D", self.view_effect)
        self.assertNotIn("camera.camera3D =", self.view_effect)
        self.assertNotIn("camera.camera3D.", self.view_effect)

    def test_render_consumers_use_the_render_view(self):
        expected = {
            "shader.c": ("camera.renderView", "camera.render3D"),
            "taa.c": ("camera.renderView", "camera.render3D"),
            "velocity.c": ("camera.renderView", "camera.render3D"),
            "motionblur.c": ("camera.renderView", "camera.render3D"),
            "fog_volume.c": ("camera.renderView", "camera.render3D"),
            "clusters.c": ("camera.renderView", "camera.render3D"),
            "terrain.c": ("camera.renderView", "camera.render3D"),
            "sun_uv.c": ("camera.renderView", "camera.render3D"),
            "mirror.c": ("camera.renderView", "camera.render3D"),
            "contact.c": ("camera.renderView", "camera.render3D"),
            "particle.c": ("camera.renderView", "camera.render3D"),
            "splat.c": ("camera.renderView", "camera.render3D"),
            "weather.c": ("camera.renderView", "camera.render3D"),
            "oracle_gpu.c": ("camera.render3D",),
            "gfx_render.c": ("camera.renderView", "camera.render3D"),
            "draw.c": ("camera.renderView", "camera.render3D"),
        }
        for name, needles in expected.items():
            text = (GFX / name).read_text()
            clean = text.replace("sun.camera.camera3D", "")
            for needle in needles:
                self.assertIn(needle, text, f"{name} missing {needle}")
            self.assertNotIn("camera.camera3D", clean,
                             f"{name} still reads the gameplay camera")

    def test_non_render_owners_keep_the_gameplay_camera(self):
        self.assertIn("camera.camera3D", (GFX / "update.c").read_text())
        scene = (GFX / "scene.c").read_text()
        self.assertIn("camera.camera3D", scene)
        self.assertIn("gX_Mouse_GetRay(screenPos, camera.render3D)", scene)
        self.assertIn("camera.camera3D", (GFX / "showcase.c").read_text())
        self.assertIn("camera.camera3D",
                      (GFX / "viewport_grid.c").read_text())
        self.assertIn("sun.camera.camera3D",
                      (GFX / "gfx_render.c").read_text())
        self.assertIn("cubeCenter = camera.camera3D.position",
                      (GFX / "model.c").read_text())

    def test_update_precedes_history_and_draw_refreshes(self):
        self.assertLess(self.update.index("gX_RendererGFX_ViewEffect_Update"),
                        self.update.index("gX_RendererGFX_TAA_CheckHistory"))
        self.assertIn("gX_RendererGFX_ViewEffect_Refresh", self.pipeline)
        end = self.pipeline[self.pipeline.index("gX_RendererGFX_Profile_End"):
                             self.pipeline.index("gfx->taaPrevVP =")]
        self.assertIn("camera.renderView", end)

    def test_screen_space_ui_does_not_read_the_render_camera(self):
        for path in list((ROOT / "src" / "gui").rglob("*")):
            if path.is_file() and path.suffix in (".c", ".h", ".cpp"):
                text = path.read_text(errors="ignore")
                self.assertNotIn("camera.render3D", text, str(path))
                self.assertNotIn("camera.renderView", text, str(path))
        editor = ROOT / "src" / "tools" / "gfx" / "gfx_editor.cpp"
        text = editor.read_text(errors="ignore")
        self.assertNotIn("camera.render3D", text)
        self.assertNotIn("camera.renderView", text)


#ai: GX-I349 — hot GFX env hooks cache launch-time values once.
class GfxHotEnvCacheContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.view_effect = (GFX / "view_effect.c").read_text()
        cls.features = (GFX / "features.c").read_text()
        cls.clusters = (GFX / "clusters.c").read_text()

    def test_view_effect_env_cache(self):
        start = self.view_effect.index("static const ViewEffectEnv *ViewEffect_Env")
        end = self.view_effect.index("static gX_F32 ViewEffect_Finite", start)
        helper = self.view_effect[start:end]
        self.assertIn("static ViewEffectEnv viewEffectEnv;", self.view_effect)
        for token in ("GX_T_VIEW_SHAKE_TIME", "GX_T_VIEW_SHAKE",
                      "GX_T_VIEW_SHAKE_AMP", "GX_T_VIEW_SHAKE_ANGLE",
                      "GX_T_VIEW_SHAKE_FREQ", "GX_T_VIEW_SHAKE_PHASE",
                      "GX_T_VIEW_SHAKE_SEED", "GX_T_VIEW_SHAKE_DECAY",
                      "GX_T_VIEW_SHAKE_DURATION", "GX_VIEW_EFFECT_TRACE"):
            self.assertIn(f'getenv("{token}")', helper)
        self.assertEqual(self.view_effect.count("getenv("), helper.count("getenv("))
        self.assertIn("const ViewEffectEnv *env = ViewEffect_Env();",
                      self.view_effect)
        self.assertIn("if (!env->timeSet) return fallback;", self.view_effect)
        self.assertIn("if (env->shakeSet) effect->enabled = env->enabled;",
                      self.view_effect)
        self.assertIn("if (!env->trace || !gfx", self.view_effect)

    def test_features_env_cache(self):
        start = self.features.index("static const FeatureEnv *feature_env_get")
        end = self.features.index("static gX_I1 feature_shadows", start)
        helper = self.features[start:end]
        self.assertIn("static FeatureEnv featureEnv;", self.features)
        for token in ("GX_GFX_RAYMARCH_VIEW", "GX_GFX_RAYMARCH_DEPTH",
                      "GX_GFX_RAYMARCH_COMPOSITE", "GX_RAYMARCH_DEPTH_TEST",
                      "GX_T_PALETTE_MODE", "GX_GFX_PLAN",
                      "GX_GFX_FEATURE_TRACE"):
            self.assertIn(f'getenv("{token}")', helper)
        self.assertEqual(self.features.count("getenv("), helper.count("getenv("))
        self.assertIn("return feature_env_get()->raymarch ? 1 : 0;",
                      self.features)
        self.assertIn("if (!feature_env_get()->palette) return 0;",
                      self.features)
        self.assertIn("if (!feature_env_get()->planLog || logged) return;",
                      self.features)
        self.assertIn("if (!feature_env_get()->trace || traced) return;",
                      self.features)

    def test_cluster_env_cache(self):
        start = self.clusters.index("static const ClusterEnv *Cluster_Env")
        end = self.clusters.index("static float Cluster_EffectiveRadius", start)
        helper = self.clusters[start:end]
        self.assertIn("static ClusterEnv clusterEnv;", self.clusters)
        for token in ("GX_T_CLUSTER_RADIUS_TRACE", "GX_T_CLUSTER_TRACE",
                      "GX_BENCH", "GX_NO_COMPUTE",
                      "GX_T_CLUSTER_NONFINITE_SLOT"):
            self.assertIn(f'getenv("{token}")', helper)
        grid_start = self.clusters.index(
            "static gX_U32 Cluster_BuildCpuGrid")
        grid_end = self.clusters.index(
            "static gX_I0 Cluster_CheckParity", grid_start)
        self.assertNotIn("getenv(", self.clusters[grid_start:grid_end])
        self.assertIn("const ClusterEnv *env = Cluster_Env();",
                      self.clusters[grid_start:grid_end])
        self.assertIn("if (env->nonfiniteSet && slot == env->nonfiniteSlot)",
                      self.clusters[grid_start:grid_end])
        self.assertIn("if (env->radiusTrace)", self.clusters[grid_start:grid_end])
        build = self.clusters[self.clusters.index(
            "gX_I0 gX_RendererGFX_LightClusters_Build"):]
        self.assertNotIn("getenv(", build)
        self.assertIn("if (env->trace)", build)
        self.assertIn("gX_I1 bench = env->bench ? 1 : 0;", build)
        self.assertIn("gX_I1 noCompute = env->noCompute ? 1 : 0;", build)


    def _run_probe(self, source, defines=()):
        with tempfile.TemporaryDirectory(prefix="gx_hot_env_") as directory:
            path = Path(directory)
            (path / "probe.c").write_text(source)
            compiler = shlex.split(os.environ.get("CC", "cc"))
            subprocess.run([*compiler, "-std=gnu11", "-O0", "-g", "-Wall",
                            "-Wextra", "-Werror", *defines,
                            str(path / "probe.c"), "-o", str(path / "probe")],
                           check=True)
            result = subprocess.run([str(path / "probe")], check=True,
                                    capture_output=True, text=True)
            return result.stdout

    def test_view_effect_env_cache_native(self):
        source = self.view_effect[
            self.view_effect.index("typedef struct ViewEffectEnv"):
            self.view_effect.index("static gX_F32 ViewEffect_Finite")]
        probe = ENV_PROBE_HEADER + source + r'''
int main(void)
{
    const ViewEffectEnv *env;
    int lookups;
    probe_env_reset();
    memset(&viewEffectEnv, 0, sizeof(viewEffectEnv));
    env = ViewEffect_Env();
    assert(env == &viewEffectEnv && env->ready == 1);
    assert(env->timeSet == 0 && env->shakeSet == 0 && env->ampSet == 0
        && env->angleSet == 0 && env->freqSet == 0 && env->phaseSet == 0
        && env->seedSet == 0 && env->decaySet == 0 && env->durationSet == 0
        && env->trace == 0);
    assert(probeEnvLookups > 0);
    lookups = probeEnvLookups;
    probe_env_set("GX_T_VIEW_SHAKE_TIME", "0.5");
    probe_env_set("GX_T_VIEW_SHAKE", "1");
    probe_env_set("GX_VIEW_EFFECT_TRACE", "1");
    assert(ViewEffect_Env() == env && probeEnvLookups == lookups);
    assert(env->timeSet == 0 && env->shakeSet == 0 && env->trace == 0);

    probe_env_reset();
    memset(&viewEffectEnv, 0, sizeof(viewEffectEnv));
    probe_env_set("GX_T_VIEW_SHAKE_TIME", "");
    probe_env_set("GX_T_VIEW_SHAKE", "");
    probe_env_set("GX_T_VIEW_SHAKE_AMP", "");
    probe_env_set("GX_VIEW_EFFECT_TRACE", "");
    env = ViewEffect_Env();
    assert(env->timeSet == 0 && env->shakeSet == 0 && env->ampSet == 0
        && env->trace == 0);

    probe_env_reset();
    memset(&viewEffectEnv, 0, sizeof(viewEffectEnv));
    probe_env_set("GX_T_VIEW_SHAKE_TIME", "-1");
    probe_env_set("GX_T_VIEW_SHAKE", "0");
    probe_env_set("GX_T_VIEW_SHAKE_AMP", "abc");
    probe_env_set("GX_T_VIEW_SHAKE_ANGLE", "30");
    probe_env_set("GX_T_VIEW_SHAKE_FREQ", "2.5");
    probe_env_set("GX_T_VIEW_SHAKE_PHASE", "1.5");
    probe_env_set("GX_T_VIEW_SHAKE_SEED", "42");
    probe_env_set("GX_T_VIEW_SHAKE_DECAY", "0.5");
    probe_env_set("GX_T_VIEW_SHAKE_DURATION", "5");
    probe_env_set("GX_VIEW_EFFECT_TRACE", "true");
    env = ViewEffect_Env();
    assert(env->timeSet == 0 && env->shakeSet == 1 && env->enabled == 0);
    assert(env->ampSet == 1 && env->amplitude == 0.0f);
    assert(env->angleSet == 1 && env->angle == 30.0f);
    assert(env->freqSet == 1 && env->frequency == 2.5f);
    assert(env->phaseSet == 1 && env->phase == 1.5f);
    assert(env->seedSet == 1 && env->seed == 42u);
    assert(env->decaySet == 1 && env->decay == 0.5f);
    assert(env->durationSet == 1 && env->duration == 5.0f);
    assert(env->trace == 0);

    probe_env_reset();
    memset(&viewEffectEnv, 0, sizeof(viewEffectEnv));
    probe_env_set("GX_T_VIEW_SHAKE_TIME", "0.25");
    probe_env_set("GX_T_VIEW_SHAKE", "1");
    probe_env_set("GX_VIEW_EFFECT_TRACE", "1");
    env = ViewEffect_Env();
    assert(env->timeSet == 1 && env->time == 0.25);
    assert(env->shakeSet == 1 && env->enabled == 1);
    assert(env->trace == 1);
    puts("VIEW_EFFECT_ENV: PASS");
    return 0;
}
'''
        self.assertIn("VIEW_EFFECT_ENV: PASS",
                      self._run_probe(probe))

    def test_features_env_cache_native(self):
        source = self.features[
            self.features.index("typedef struct FeatureEnv"):
            self.features.index("static gX_I1 feature_shadows")]
        probe = ENV_PROBE_HEADER + source + r'''
int main(void)
{
    const FeatureEnv *env;
    int lookups;
    probe_env_reset();
    memset(&featureEnv, 0, sizeof(featureEnv));
    env = feature_env_get();
    assert(env == &featureEnv && env->ready == 1);
    assert(env->raymarch == 0 && env->palette == 0
        && env->planLog == 0 && env->trace == 0);
    assert(probeEnvLookups > 0);
    lookups = probeEnvLookups;
    probe_env_set("GX_GFX_RAYMARCH_VIEW", "1");
    probe_env_set("GX_T_PALETTE_MODE", "1");
    probe_env_set("GX_GFX_PLAN", "1");
    probe_env_set("GX_GFX_FEATURE_TRACE", "1");
    assert(feature_env_get() == env && probeEnvLookups == lookups);
    assert(env->raymarch == 0 && env->palette == 0
        && env->planLog == 0 && env->trace == 0);

    probe_env_reset();
    memset(&featureEnv, 0, sizeof(featureEnv));
    probe_env_set("GX_GFX_RAYMARCH_VIEW", "");
    probe_env_set("GX_GFX_RAYMARCH_DEPTH", "");
    probe_env_set("GX_GFX_RAYMARCH_COMPOSITE", "");
    probe_env_set("GX_T_PALETTE_MODE", "");
    probe_env_set("GX_GFX_PLAN", "");
    probe_env_set("GX_GFX_FEATURE_TRACE", "");
    env = feature_env_get();
    assert(env->raymarch == 1 && env->palette == 0);
    assert(env->planLog == 1 && env->trace == 1);

    probe_env_reset();
    memset(&featureEnv, 0, sizeof(featureEnv));
    probe_env_set("GX_GFX_RAYMARCH_COMPOSITE", "abc");
    env = feature_env_get();
    assert(env->raymarch == 1);

    probe_env_reset();
    memset(&featureEnv, 0, sizeof(featureEnv));
    probe_env_set("GX_GFX_RAYMARCH_COMPOSITE", "0");
    env = feature_env_get();
    assert(env->raymarch == 0);

    probe_env_reset();
    memset(&featureEnv, 0, sizeof(featureEnv));
    probe_env_set("GX_GFX_RAYMARCH_COMPOSITE", "0");
    probe_env_set("GX_T_PALETTE_MODE", "0");
    probe_env_set("GX_GFX_PLAN", "0");
    probe_env_set("GX_GFX_FEATURE_TRACE", "0");
    env = feature_env_get();
    assert(env->raymarch == 0 && env->palette == 0);
    assert(env->planLog == 0 && env->trace == 0);

    probe_env_reset();
    memset(&featureEnv, 0, sizeof(featureEnv));
    probe_env_set("GX_GFX_RAYMARCH_VIEW", "1");
    probe_env_set("GX_T_PALETTE_MODE", "2");
    probe_env_set("GX_GFX_PLAN", "1");
    probe_env_set("GX_GFX_FEATURE_TRACE", "1");
    env = feature_env_get();
    assert(env->raymarch == 1 && env->palette == 1);
    assert(env->planLog == 1 && env->trace == 1);

    probe_env_reset();
    memset(&featureEnv, 0, sizeof(featureEnv));
    probe_env_set("GX_GFX_RAYMARCH_DEPTH", "1");
    probe_env_set("GX_T_PALETTE_MODE", "abc");
    env = feature_env_get();
    assert(env->raymarch == 1 && env->palette == 0);

    probe_env_reset();
    memset(&featureEnv, 0, sizeof(featureEnv));
    probe_env_set("GX_RAYMARCH_DEPTH_TEST", "");
    probe_env_set("GX_T_PALETTE_MODE", "1");
    env = feature_env_get();
    assert(env->raymarch == 1 && env->palette == 1);
    puts("FEATURES_ENV: PASS");
    return 0;
}
'''
        self.assertIn("FEATURES_ENV: PASS",
                      self._run_probe(probe))

    def test_cluster_env_cache_native(self):
        source = self.clusters[
            self.clusters.index("typedef struct ClusterEnv"):
            self.clusters.index("static float Cluster_EffectiveRadius")]
        probe = ENV_PROBE_HEADER + source + r'''
int main(void)
{
    const ClusterEnv *env;
    int lookups;
    int expected = 3;
#ifdef GX_COMPUTE
    expected++;
#endif
#ifndef GX_LEAN_RELEASE
    expected++;
#endif
    probe_env_reset();
    memset(&clusterEnv, 0, sizeof(clusterEnv));
    env = Cluster_Env();
    assert(env == &clusterEnv && env->ready == 1);
    assert(probeEnvLookups == expected);
    assert(env->radiusTrace == 0 && env->trace == 0 && env->bench == 0);
#ifdef GX_COMPUTE
    assert(env->noCompute == 0);
#endif
#ifndef GX_LEAN_RELEASE
    assert(env->nonfiniteSet == 0);
#endif
    lookups = probeEnvLookups;
    probe_env_set("GX_T_CLUSTER_RADIUS_TRACE", "1");
    probe_env_set("GX_T_CLUSTER_TRACE", "1");
    probe_env_set("GX_BENCH", "1");
#ifdef GX_COMPUTE
    probe_env_set("GX_NO_COMPUTE", "1");
#endif
#ifndef GX_LEAN_RELEASE
    probe_env_set("GX_T_CLUSTER_NONFINITE_SLOT", "7");
#endif
    assert(Cluster_Env() == env && probeEnvLookups == lookups);
    assert(env->radiusTrace == 0 && env->trace == 0 && env->bench == 0);
#ifdef GX_COMPUTE
    assert(env->noCompute == 0);
#endif
#ifndef GX_LEAN_RELEASE
    assert(env->nonfiniteSet == 0);
#endif

    probe_env_reset();
    memset(&clusterEnv, 0, sizeof(clusterEnv));
    probe_env_set("GX_T_CLUSTER_RADIUS_TRACE", "");
    probe_env_set("GX_T_CLUSTER_TRACE", "0");
    probe_env_set("GX_BENCH", "1");
#ifdef GX_COMPUTE
    probe_env_set("GX_NO_COMPUTE", "1");
#endif
#ifndef GX_LEAN_RELEASE
    probe_env_set("GX_T_CLUSTER_NONFINITE_SLOT", "7");
#endif
    env = Cluster_Env();
    assert(env->radiusTrace == 1 && env->trace == 1 && env->bench == 1);
#ifdef GX_COMPUTE
    assert(env->noCompute == 1);
#endif
#ifndef GX_LEAN_RELEASE
    assert(env->nonfiniteSet == 1 && env->nonfiniteSlot == 7u);
#endif

    probe_env_reset();
    memset(&clusterEnv, 0, sizeof(clusterEnv));
    probe_env_set("GX_T_CLUSTER_RADIUS_TRACE", "0");
    probe_env_set("GX_T_CLUSTER_TRACE", "");
    probe_env_set("GX_BENCH", "true");
#ifdef GX_COMPUTE
    probe_env_set("GX_NO_COMPUTE", "0");
#endif
#ifndef GX_LEAN_RELEASE
    probe_env_set("GX_T_CLUSTER_NONFINITE_SLOT", "");
#endif
    env = Cluster_Env();
    assert(env->radiusTrace == 1 && env->trace == 1 && env->bench == 0);
#ifdef GX_COMPUTE
    assert(env->noCompute == 0);
#endif
#ifndef GX_LEAN_RELEASE
    assert(env->nonfiniteSet == 0);
#endif
    puts("CLUSTER_ENV: PASS");
    return 0;
}
'''
        for defines in ((), ("-DGX_COMPUTE",), ("-DGX_LEAN_RELEASE",),
                        ("-DGX_COMPUTE", "-DGX_LEAN_RELEASE")):
            self.assertIn("CLUSTER_ENV: PASS",
                          self._run_probe(probe, defines))


#ai: GX-I349 slice 6 — remaining hot GFX diagnostic env hooks cache
#   launch-time values once per process.
class GfxDiagnosticEnvCacheContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shader = (GFX / "shader.c").read_text()
        cls.pipeline = (GFX / "gfx_pipeline.c").read_text()
        cls.update = (GFX / "update.c").read_text()
        cls.bloom = (GFX / "bloom.c").read_text()
        cls.contact = (GFX / "contact.c").read_text()
        cls.terrain = (GFX / "terrain.c").read_text()
        cls.load = (GFX / "load.c").read_text()

    def _slice(self, text, start, end):
        self.assertIn(start, text)
        begin = text.index(start)
        self.assertIn(end, text[begin:])
        return text[begin:text.index(end, begin)]

    def _probe(self, source, defines=()):
        with tempfile.TemporaryDirectory(prefix="gx_diag_env_") as directory:
            path = Path(directory)
            (path / "probe.c").write_text(source)
            compiler = shlex.split(os.environ.get("CC", "cc"))
            subprocess.run([*compiler, "-std=gnu11", "-O0", "-g", "-Wall",
                            "-Wextra", "-Werror", *defines,
                            str(path / "probe.c"), "-o", str(path / "probe")],
                           check=True)
            result = subprocess.run([str(path / "probe")], check=True,
                                    capture_output=True, text=True)
            return result.stdout

    def _assert_no_pointers(self, struct_text):
        self.assertNotIn("*", struct_text)

    def test_shader_env_cache_source(self):
        helper = self._slice(self.shader, "typedef struct ShaderEnv",
                             "//ai: GX-I111")
        self._assert_no_pointers(
            self._slice(helper, "typedef struct ShaderEnv", "} ShaderEnv;"))
        for token in (
                "GX_LOW_SAMPLER_FRAG", "GX_LOW_GPU_PREVIEW",
                "GX_T_SHADOW_UNIFORM_TRACE", "GX_T_SSGI_SHADER_FAIL",
                "GX_REFLECTION_DEBUG", "GX_T_REFLECTION_F0",
                "GX_T_SSAO_BIND_TRACE", "GX_T_CONTACTAPPLY",
                "GX_T_FOG_EXPOSURE_AFTER", "GX_T_SAMPLER_AUDIT",
                "GX_T_SAMPLER_AUDIT_FRAME",
                "GX_T_CAPTURE_SCREEN_SPACE_TRACE",
                "GX_T_LIGHT_SSBO_FAIL_FRAME"):
            self.assertIn(f'getenv("{token}")', helper)
        self.assertIn("static ShaderEnv shaderEnv;", self.shader)
        blocks = [
            self._slice(self.shader, "gX_U32 gfx_shader_tex_unit(gX_U32 unit)",
                        "//ai: load the standard and diagnostic shader"),
            self._slice(self.shader, "static gX_I0 gfx_upload_compute_light_ssbo",
                        "static gX_I0 gfx_upload_world_shadows"),
            self._slice(self.shader, "static gX_I0 gfx_upload_world_shadows",
                        "gX_I0 gX_RendererGFX_Shader_UploadWorldShadows"),
            self._slice(self.shader,
                        "static gX_I0 gX_RendererGFX_Shader_SetValues",
                        "gX_I0 gX_RendererGFX_CookieAtlas_Rebuild"),
            self._slice(self.shader, "static gX_I1 gX_BuildShaderDefines",
                        "gX_I0 gX_RendererGFX_Shader_Update"),
            self._slice(self.shader, "gX_I0 gX_RendererGFX_Shader_Update",
                        "//ai: GX-I176 C01"),
            self.shader[self.shader.index(
                "gX_I0 gX_RendererGFX_Shader_SetCaptureScreenSpace"):],
        ]
        for block in blocks:
            self.assertIn("Shader_Env()", block)
            for token in (
                    "GX_LOW_SAMPLER_FRAG", "GX_LOW_GPU_PREVIEW",
                    "GX_T_SHADOW_UNIFORM_TRACE", "GX_T_SSGI_SHADER_FAIL",
                    "GX_REFLECTION_DEBUG", "GX_T_REFLECTION_F0",
                    "GX_T_SSAO_BIND_TRACE", "GX_T_CONTACTAPPLY",
                    "GX_T_FOG_EXPOSURE_AFTER", "GX_T_SAMPLER_AUDIT",
                    "GX_T_SAMPLER_AUDIT_FRAME",
                    "GX_T_CAPTURE_SCREEN_SPACE_TRACE",
                    "GX_T_LIGHT_SSBO_FAIL_FRAME"):
                self.assertNotIn(f'getenv("{token}")', block)

    def test_pipeline_env_cache_source(self):
        helper = self._slice(self.pipeline, "typedef struct PipelineEnv",
                             "//opencode: Step 2")
        self._assert_no_pointers(self._slice(
            helper, "typedef struct PipelineEnv", "} PipelineEnv;"))
        tokens = (
            "GX_RT_VIEW", "GX_T_RTVIEW_TRACE", "GX_T_CONTACT",
            "GX_SKY_PRECISION_PAIR_DIR", "GX_SKY_PRECISION_PAIR_FRAME",
            "GX_T_SKY_DIRECT_HDR", "GX_T_SCENE_TARGET_TRACE",
            "GX_RAYMARCH_TEMPORAL", "GX_T_HDR_MIP_TRACE",
            "GX_T_HDR_MIP_RESTORE", "GX_T_SCENE_COPY_SEED",
            "GX_T_SCENE_COPY_FAIL", "GX_T_SCENE_COPY_TRACE",
            "GX_T_DISPLAY_PASS_TRACE", "GX_T_SSR_COMP_TRACE",
            "GX_T_REFLECTION_SOURCE_TRACE", "GX_T_REFLECTION_SOURCE_STATS",
            "GX_T_REFLECTION_SOURCE_FAIL_FRAME", "GX_T_HDRDUMP",
            "GX_T_PRESENT_TRACE", "GX_PLANAR_VIEW",
            "GX_T_PLANAR_VIEW_TRACE", "GX_T_DITHER_MODE",
            "GX_T_DITHER_SEED", "GX_T_DITHER_STRENGTH",
            "GX_T_DITHER_ANIMATE", "GX_T_PALETTE_MODE",
            "GX_T_INTERLACE_MODE", "GX_T_INTERLACE_STRENGTH",
            "GX_T_INTERLACE_PHASE", "GX_T_INTERLACE_ANIMATE",
            "GX_T_LDR_TARGET_FAIL_FRAME", "GX_T_SCENE_TARGET_FAIL_FRAME",
            "GX_T_AOV_DUMP", "GX_T_MSAA_DEPTH_DUMP",
            "GX_T_MSAA_COLOR_DUMP", "GX_RAYMARCH_SURFACE_DUMP",
            "GX_T_HDR_MIP_FAIL", "GX_T_HDR_MIP_FAIL_FRAME",
            "GX_T_SKY_LUT_DRAW_REJECT", "GX_T_SCENE_COPY_DRAW_FAIL",
            "GX_T_SCENE_COPY_BATCH_REJECT",
            "GX_T_SCENE_COPY_BATCH_REJECT_FRAME",
            "GX_T_SCENE_MASK_TRACE", "GX_T_PRESENT_CLEAR_FAIL",
            "GX_T_PRESENT_CALLER_TARGET", "GX_T_FXAA_DRAW_REJECT",
            "GX_T_PRESENT_INHERIT_SCISSOR_FRAME",
            "GX_T_PRESENT_BLIT_FAIL", "GX_T_PRESENT_BLIT_FAIL_FRAME",
            "GX_T_PRESENT_SENTINEL_FRAME", "GX_T_PRESENT_SENTINEL_MODE",
            "GX_T_MSAA_PRESENT_DUMP", "GX_T_PRESENT_DUMP",
            "GX_T_PALETTE_BLIT_FAIL", "GX_T_INTERLACE_BLIT_FAIL",
            "GX_T_POSTFX_DUMP", "GX_RT_DUMP_DIR",
            "GX_T_SSR_COMP_DRAW_REJECT_FRAME",
            "GX_T_SSR_COMP_BATCH_REJECT_FRAME",
            "GX_T_SSR_COMP_SETUP_ERROR_FRAME",
            "GX_T_SSR_COMP_PENDING_ERROR_FRAME",
            "GX_T_SSR_COMP_ERROR_FRAME",
            "GX_T_SSR_COMP_BLEND_SEED")
        for token in tokens:
            self.assertIn(f'getenv("{token}")', helper)
        self.assertIn("static PipelineEnv pipelineEnv;", self.pipeline)
        hot_blocks = [
            self._slice(self.pipeline, "static gX_I1 Pass_On_RtView",
                        "static gX_I1 Pass_On_Ssao"),
            self._slice(self.pipeline, "static gX_I1 Pass_On_Contact",
                        "static gX_I1 Pass_On_Ssgi"),
            self._slice(self.pipeline, "static gX_I0 Pass_Run_SceneSetup",
                        "static gX_I0 Pass_Run_Opaque"),
            self._slice(self.pipeline, "static gX_I0 Pass_Dump_AovBundle",
                        "static gX_I0 Pass_Run_Resolve"),
            self._slice(self.pipeline, "static gX_I0 Pass_Run_Resolve",
                        "static gX_I1 Pass_On_RaymarchDepth"),
            self._slice(self.pipeline, "static gX_I0 Pass_Run_RaymarchDepth",
                        "static gX_I0 Pass_Run_Water"),
            self._slice(self.pipeline, "static gX_I0 Pass_Run_SsrInputs",
                        "static gX_I0 Pass_Run_Ssr("),
            self._slice(self.pipeline, "static gX_I0 Pass_Run_Ssr(",
                        "static gX_I0 Pass_Run_SsrVis"),
            self._slice(self.pipeline, "static gX_I0 SceneCopy_Seed",
                        "static gX_I0 Pass_Run_Bloom"),
            self._slice(self.pipeline, "static gX_I0 Pass_Run_Display",
                        "static gX_I0 Pass_Run_Lensflare"),
            self._slice(self.pipeline, "static gX_I1 Pass_Run_SsrComposite",
                        "static gX_I0 Pass_Run_SsrComp(gX_RendererGFX"),
            self._slice(self.pipeline, "static gX_I0 Pass_Run_ReflectionSource",
                        "//[ai: GX-I260"),
            self._slice(self.pipeline, "static gX_I1 Pass_On_SceneMask",
                        "//opencode: writes the gfx layer's alpha"),
            self._slice(self.pipeline, "static gX_I1 Pass_PresentClear",
                        "//ai: GX-I215 P1-5"),
            self._slice(self.pipeline, "static gX_I0 Pass_Run_Present",
                        "static gX_I0 Pass_Run_Particles"),
            self._slice(self.pipeline, "static gX_I0 Pass_Run_Palette",
                        "static gX_I1 Pass_On_Interlace"),
            self._slice(self.pipeline, "static gX_I1 Pass_On_Interlace",
                        "//opencode: final opt-in interlacing"),
            self._slice(self.pipeline, "static gX_I0 Pass_Run_Interlace",
                        "#ifndef GX_LEAN_RELEASE\n//opencode: Optional native"),
            self._slice(self.pipeline, "static gX_I0 Pass_Run_RtView",
                        "//opencode: Step 2 — the frame graph"),
            self.pipeline[self.pipeline.index(
                "gX_I0 gX_RendererGFX_DrawTo"):],
        ]
        for block in hot_blocks:
            self.assertNotIn("getenv(", block)
            self.assertIn("Pipeline_Env()", block)
        dump_hdr = self._slice(
            self.pipeline, "static gX_I0 gX_RendererGFX_DumpHDR",
            "static gX_I1 Pass_On_SceneMask")
        self.assertIn("Pipeline_Env()", dump_hdr)
        self.assertNotIn('getenv("GX_T_HDRDUMP")', dump_hdr)
        self.assertEqual(dump_hdr.count("getenv("), 3)
        dump_start = self.pipeline.rindex(
            "static gX_I0 Pass_Dump_RtViewTarget")
        dump_end = self.pipeline.index(
            "static gX_I0 Pass_Run_RtView", dump_start)
        dump_rt = self.pipeline[dump_start:dump_end]
        guard_at = dump_rt.index("if (!Pipeline_Env()->rtDumpDirSet) return;")
        getenv_at = dump_rt.index('getenv("GX_RT_DUMP_DIR")')
        self.assertLess(guard_at, getenv_at)
        sky_pair = self._slice(
            self.pipeline, "static gX_I1 Pass_DumpSkyPrecisionPair",
            "//[ai: idea=GX-I336")
        self.assertEqual(sky_pair.count("getenv("), 1)
        self.assertIn('getenv("GX_SKY_PRECISION_PAIR_DIR")', sky_pair)
        self.assertIn("Pipeline_Env()", sky_pair)

    def test_update_env_cache_source(self):
        helper = self._slice(
            self.update, "typedef struct UpdateEnv",
            '\n#ifndef GX_LEAN_RELEASE\n#include "glb_loader.h"')
        self._assert_no_pointers(self._slice(
            helper, "typedef struct UpdateEnv", "} UpdateEnv;"))
        for token in (
                "GX_CONSOLE_MAX", "GX_CONSOLE_MAX_FULL", "GX_RAW_OUTPUT",
                "GX_T_NEUTRAL", "GX_T_LEDCLUSTER",
                "GX_T_TEXTURE_FILTER_STEPS",
                "GX_T_TEXTURE_FILTER_BIAS_STEPS", "GX_T_PALETTE_MODE",
                "GX_T_INTERLACE_MODE", "GX_T_DOF_RES",
                "GX_LAYOUT_NORESEAT", "GX_T_CSM_TRANSITION",
                "GX_T_CSMSPLIT", "GX_T_CSM_STORAGE",
                "GX_T_VELOCITY_RESIZE_TRACE", "GX_RT_VIEW",
                "GX_T_TERRAINDEPTH", "GX_T_CONTACT",
                "GX_IBL_SOURCE_TRACE", "GX_T_IBL_FORCE_REFRESH",
                "GX_T_IBL_FAIL_FRAME", "GX_T_IBL_FAIL_MIP",
                "GX_T_IBL_SKIP_PREFILTER", "GX_IBL_PAIR_TRACE",
                "GX_IBL_STATE_TRACE", "GX_PROBE_GRID", "GX_PROBE_SIZE",
                "GX_GFX_IBL_REFRESH_DISABLE", "GX_GFX_IBL_REFRESH_TEST",
                "GX_GLASS_TEST_MOVE", "GX_T_MIRROR_PAIR_MOVE",
                "GX_T_SKY_EDIT_FRAME", "GX_T_FOG_VIEW_EDIT_FRAME",
                "GX_T_TAA_OFF_FROM", "GX_WATER_REFRACTION_TEST_TOGGLE",
                "GX_WATER_REFRACTION_TEST_TRANSITION",
                "GX_T_BLOOM_LOCS_TRACE", "GX_T_CONTACT_TRACE",
                "GX_T_SHADOWS_FROM", "GX_T_POINT_SHADOWS_FROM",
                "GX_T_COOKIES_FROM",
                "GX_T_AUTOEXPOSURE_RESET_FROM", "GX_T_SSAO_LOCS_TRACE",
                "GX_T_MODEL_UNLOAD_FRAME", "GX_T_TEXTURE_FILTER_TRACE"):
            self.assertIn(f'getenv("{token}")', helper)
        self.assertIn("static UpdateEnv updateEnv;", self.update)
        helpers = self._slice(
            self.update, "static gX_I0 gfx_low_gpu_preview_step",
            "gX_I0 gX_RendererGFX_Update")
        self.assertNotIn("getenv(", helpers)
        self.assertIn("Update_Env()", helpers)
        body = self.update[self.update.index("gX_I0 gX_RendererGFX_Update"):]
        found = set(re.findall(r'getenv\("([^"]+)"\)', body))
        self.assertEqual(found, {"GX_T_SSR_RES"})
        self.assertIn("const UpdateEnv *env = Update_Env();", body)
        self.assertIn("const gX_I8 *filterSteps = (env->filterStepsSet && !filterDone)", body)
        self.assertIn("const gX_I8 *biasSteps = (env->biasStepsSet && !biasDone)", body)
        self.assertIn("free(filterStepsOwned);", body)
        self.assertIn("free(biasStepsOwned);", body)
        self.assertIn("if (envDivisor < 0) envDivisor = 0;", body)

    def test_bloom_contact_terrain_load_env_cache_source(self):
        bloom_helper = self._slice(self.bloom, "typedef struct BloomEnv",
                                   "//ai: bloom consumes")
        self._assert_no_pointers(self._slice(
            bloom_helper, "typedef struct BloomEnv", "} BloomEnv;"))
        for token in (
                "GX_NO_AE", "GX_TONEMAP_OP", "GX_TONEMAP_TRACE",
                "GX_T_DISPLAY_DRAW_REJECT", "GX_T_DISPLAY_GL_FAIL",
                "GX_T_DISPLAY_PASS_TRACE", "GX_T_DISPLAY_ROUTE_TRACE",
                "GX_T_DITHER_MODE", "GX_T_DITHER_SEED",
                "GX_T_DITHER_STRENGTH", "GX_T_DITHER_ANIMATE",
                "GX_T_BLOOM_COMPOSE_ADD",
                "GX_T_BLOOM_COMPOSE_FAIL_FRAME",
                "GX_T_BLOOM_COMPOSE_TRACE"):
            self.assertIn(f'getenv("{token}")', bloom_helper)
        self.assertEqual(self.bloom.count("getenv("),
                         bloom_helper.count("getenv("))
        for token in ("Bloom_Env()->noAe", "Bloom_Env()->tonemapOp",
                      "Bloom_Env()->displayPassTrace",
                      "Bloom_Env()->displayRouteTrace",
                      "Bloom_Env()->composeTrace"):
            self.assertIn(token, self.bloom)

        contact_helper = self._slice(self.contact, "typedef struct ContactEnv",
                                     "//ai: P2")
        self._assert_no_pointers(self._slice(
            contact_helper, "typedef struct ContactEnv", "} ContactEnv;"))
        for token in (
                "GX_T_CONTACT", "GX_T_CONTACT_TRACE",
                "GX_T_CONTACT_DRAW_REJECT", "GX_T_AO_LEGACY_JITTER",
                "GX_T_JITTER_BOUNDARY_TRACE", "GX_T_CONTACTSTATS"):
            self.assertIn(f'getenv("{token}")', contact_helper)
        self.assertEqual(self.contact.count("getenv("),
                         contact_helper.count("getenv("))
        self.assertIn("Contact_Env()->enabled", self.contact)
        self.assertIn("const ContactEnv *env = Contact_Env();", self.contact)

        terrain_helper = self._slice(self.terrain, "typedef struct TerrainEnv",
                                     "static gX_U32 Terrain_Hash2")
        self._assert_no_pointers(self._slice(
            terrain_helper, "typedef struct TerrainEnv", "} TerrainEnv;"))
        for token in ("GX_T_TERRAINDEPTH", "GX_T_TERRAINNOISE",
                      "GX_T_TERRAIN_SHADOW_TRACE"):
            self.assertIn(f'getenv("{token}")', terrain_helper)
        self.assertIn("static TerrainEnv terrainEnv;", self.terrain)
        self.assertEqual(self.terrain.count("getenv("),
                         terrain_helper.count("getenv("))
        after = self.terrain[
            self.terrain.index("gX_RendererGFX_Terrain_Draw("):]
        self.assertNotIn("getenv(", after)
        self.assertIn("if (!env->depthActiveFloat) return;", self.terrain)
        self.assertIn("if (!env->depthActiveDouble) return;", self.terrain)
        self.assertIn("Terrain_Env()->heightNoise", self.terrain)
        self.assertIn("Terrain_Env()->shadowTrace", self.terrain)
        self.assertIn("const TerrainEnv *env = Terrain_Env();", self.terrain)

        load_guard = self._slice(
            self.load,
            "#ifndef GX_LEAN_RELEASE\n//ai: GX-I349",
            "\n#endif\n\ngX_I0 gX_RendererGFX_Load_SetDefaults")
        self.assertIn("typedef struct LowGpuPreviewEnv", load_guard)
        self.assertIn("gX_RendererGFX_LowGpuPreview_Enabled", load_guard)
        load_helper = self._slice(
            load_guard, "typedef struct LowGpuPreviewEnv",
            "//[ai: idea=GX-I301")
        self._assert_no_pointers(self._slice(
            load_helper, "typedef struct LowGpuPreviewEnv",
            "} LowGpuPreviewEnv;"))
        self.assertIn('getenv("GX_LOW_GPU_PREVIEW")', load_helper)
        self.assertIn("static LowGpuPreviewEnv lowGpuPreviewEnv;", self.load)
        enabled = self._slice(
            self.load, "gX_I1 gX_RendererGFX_LowGpuPreview_Enabled(gX_I0)",
            "gX_I0 gX_RendererGFX_LowGpuPreview_Apply")
        self.assertNotIn("getenv(", enabled)
        self.assertIn("LowGpuPreview_Env()->enabled", enabled)

    def test_shader_env_cache_native(self):
        source = self._slice(self.shader, "typedef struct ShaderEnv",
                             "//ai: GX-I111")
        probe = ENV_PROBE_HEADER + source + r'''
int main(void)
{
    const ShaderEnv *env;
    int lookups;
    int expected = 7;
#ifndef GX_LEAN_RELEASE
    expected += 4;
#endif
#if defined(GX_COMPUTE) && !defined(GX_LEAN_RELEASE)
    expected++;
#endif
    probe_env_reset();
    memset(&shaderEnv, 0, sizeof(shaderEnv));
    env = Shader_Env();
    assert(env == &shaderEnv && env->ready == 1);
    assert(probeEnvLookups == expected);
    assert(env->reflectionDebug == 0 && env->reflectionF0 == 0);
    assert(env->ssaoBindTrace == 0 && env->contactApply == 0);
    assert(env->fogExposureAfter == 0 && env->samplerAudit == 0);
    assert(env->samplerAuditHasFrame == 0);
    assert(env->captureScreenSpaceTrace == 0);
#ifndef GX_LEAN_RELEASE
    assert(env->lowSamplerRequested == 0);
    assert(env->shadowUniformTrace == 0 && env->ssgiShaderFail == 0);
#endif
#if defined(GX_COMPUTE) && !defined(GX_LEAN_RELEASE)
    assert(env->lightSsboFailSet == 0);
#endif
    lookups = probeEnvLookups;
    probe_env_set("GX_LOW_SAMPLER_FRAG", "1");
    probe_env_set("GX_LOW_GPU_PREVIEW", "1");
    probe_env_set("GX_T_SHADOW_UNIFORM_TRACE", "1");
    probe_env_set("GX_T_SSGI_SHADER_FAIL", "1");
    probe_env_set("GX_REFLECTION_DEBUG", "1");
    probe_env_set("GX_T_REFLECTION_F0", "1");
    probe_env_set("GX_T_SSAO_BIND_TRACE", "1");
    probe_env_set("GX_T_CONTACTAPPLY", "1");
    probe_env_set("GX_T_FOG_EXPOSURE_AFTER", "1");
    probe_env_set("GX_T_SAMPLER_AUDIT", "1");
    probe_env_set("GX_T_SAMPLER_AUDIT_FRAME", "42");
    probe_env_set("GX_T_CAPTURE_SCREEN_SPACE_TRACE", "1");
    probe_env_set("GX_T_LIGHT_SSBO_FAIL_FRAME", "12");
    assert(Shader_Env() == env && probeEnvLookups == lookups);
    assert(env->reflectionDebug == 0 && env->reflectionF0 == 0);
    assert(env->contactApply == 0 && env->samplerAudit == 0);
#ifndef GX_LEAN_RELEASE
    assert(env->lowSamplerRequested == 0);
    assert(env->shadowUniformTrace == 0 && env->ssgiShaderFail == 0);
#endif

    probe_env_reset();
    memset(&shaderEnv, 0, sizeof(shaderEnv));
    probe_env_set("GX_LOW_SAMPLER_FRAG", "0");
    probe_env_set("GX_LOW_GPU_PREVIEW", "1");
    probe_env_set("GX_T_SHADOW_UNIFORM_TRACE", "");
    probe_env_set("GX_T_SSGI_SHADER_FAIL", "");
    probe_env_set("GX_REFLECTION_DEBUG", "1");
    probe_env_set("GX_T_REFLECTION_F0", "1");
    probe_env_set("GX_T_SSAO_BIND_TRACE", "");
    probe_env_set("GX_T_CONTACTAPPLY", "1");
    probe_env_set("GX_T_FOG_EXPOSURE_AFTER", "1");
    probe_env_set("GX_T_SAMPLER_AUDIT", "");
    probe_env_set("GX_T_SAMPLER_AUDIT_FRAME", "42");
    probe_env_set("GX_T_CAPTURE_SCREEN_SPACE_TRACE", "");
    probe_env_set("GX_T_LIGHT_SSBO_FAIL_FRAME", "12");
    env = Shader_Env();
#ifndef GX_LEAN_RELEASE
    assert(env->lowSamplerRequested == 1);
    assert(env->shadowUniformTrace == 1 && env->ssgiShaderFail == 1);
#else
    assert(probeEnvLookups == 8);
#endif
    assert(env->reflectionDebug == 1 && env->reflectionF0 == 1);
    assert(env->ssaoBindTrace == 1 && env->contactApply == 1);
    assert(env->fogExposureAfter == 1 && env->samplerAudit == 1);
    assert(env->samplerAuditHasFrame == 1 && env->samplerAuditFrame == 42u);
    assert(env->captureScreenSpaceTrace == 1);
#if defined(GX_COMPUTE) && !defined(GX_LEAN_RELEASE)
    assert(env->lightSsboFailSet == 1 && env->lightSsboFailFrame == 12u);
#endif

    probe_env_reset();
    memset(&shaderEnv, 0, sizeof(shaderEnv));
    probe_env_set("GX_LOW_SAMPLER_FRAG", "");
    probe_env_set("GX_LOW_GPU_PREVIEW", "");
    probe_env_set("GX_REFLECTION_DEBUG", "0");
    probe_env_set("GX_T_REFLECTION_F0", "2");
    probe_env_set("GX_T_CONTACTAPPLY", "");
    probe_env_set("GX_T_FOG_EXPOSURE_AFTER", "0");
    probe_env_set("GX_T_SAMPLER_AUDIT", "0");
    probe_env_set("GX_T_SAMPLER_AUDIT_FRAME", "");
    env = Shader_Env();
#ifndef GX_LEAN_RELEASE
    assert(env->lowSamplerRequested == 0);
#endif
    assert(env->reflectionDebug == 0 && env->reflectionF0 == 0);
    assert(env->contactApply == 0 && env->fogExposureAfter == 0);
    assert(env->samplerAudit == 1 && env->samplerAuditHasFrame == 0);

    probe_env_reset();
    memset(&shaderEnv, 0, sizeof(shaderEnv));
    probe_env_set("GX_LOW_SAMPLER_FRAG", "1");
    env = Shader_Env();
#ifndef GX_LEAN_RELEASE
    assert(env->lowSamplerRequested == 1);
#endif
    puts("SHADER_ENV: PASS");
    return 0;
}
'''
        for defines in ((), ("-DGX_COMPUTE",), ("-DGX_LEAN_RELEASE",),
                        ("-DGX_COMPUTE", "-DGX_LEAN_RELEASE")):
            self.assertIn("SHADER_ENV: PASS",
                          self._probe(probe, defines))

    def test_bloom_env_cache_native(self):
        source = self._slice(self.bloom, "typedef struct BloomEnv",
                             "//ai: bloom consumes")
        probe = ENV_PROBE_HEADER + source + r'''
int main(void)
{
    const BloomEnv *env;
    int lookups;
    int expected = 12;
#ifndef GX_LEAN_RELEASE
    expected += 2;
#endif
    probe_env_reset();
    memset(&bloomEnv, 0, sizeof(bloomEnv));
    env = Bloom_Env();
    assert(env == &bloomEnv && env->ready == 1);
    assert(probeEnvLookups == expected);
    assert(env->noAe == 0 && env->tonemapOp == 0 && env->tonemapTrace == 0);
    assert(env->ditherMode == 1 && env->ditherSeed == 0.0f);
    assert(env->ditherStrength == 1.5f && env->ditherAnimate == 0);
    assert(env->displayPassTrace == 0 && env->displayRouteTrace == 0);
    assert(env->composeAdd == 0 && env->composeFailSet == 0);
    assert(env->composeTrace == 0);
#ifndef GX_LEAN_RELEASE
    assert(env->displayDrawReject == 0 && env->displayGlFail == 0);
#endif
    lookups = probeEnvLookups;
    probe_env_set("GX_NO_AE", "1");
    probe_env_set("GX_TONEMAP_OP", "aces");
    probe_env_set("GX_T_DITHER_MODE", "2");
    probe_env_set("GX_T_DITHER_SEED", "3.5");
    probe_env_set("GX_T_DITHER_STRENGTH", "0.5");
    probe_env_set("GX_T_DITHER_ANIMATE", "1");
    probe_env_set("GX_TONEMAP_TRACE", "1");
    probe_env_set("GX_T_DISPLAY_DRAW_REJECT", "1");
    probe_env_set("GX_T_DISPLAY_GL_FAIL", "1");
    probe_env_set("GX_T_DISPLAY_PASS_TRACE", "1");
    probe_env_set("GX_T_DISPLAY_ROUTE_TRACE", "1");
    probe_env_set("GX_T_BLOOM_COMPOSE_ADD", "1");
    probe_env_set("GX_T_BLOOM_COMPOSE_FAIL_FRAME", "17");
    probe_env_set("GX_T_BLOOM_COMPOSE_TRACE", "1");
    assert(Bloom_Env() == env && probeEnvLookups == lookups);
    assert(env->noAe == 0 && env->tonemapOp == 0);
    assert(env->ditherMode == 1 && env->ditherAnimate == 0);

    probe_env_reset();
    memset(&bloomEnv, 0, sizeof(bloomEnv));
    probe_env_set("GX_NO_AE", "1");
    probe_env_set("GX_TONEMAP_OP", "aces");
    probe_env_set("GX_T_DITHER_MODE", "-3");
    probe_env_set("GX_T_DITHER_SEED", "2.5");
    probe_env_set("GX_T_DITHER_STRENGTH", "5.25");
    probe_env_set("GX_T_DITHER_ANIMATE", "2");
    probe_env_set("GX_TONEMAP_TRACE", "");
    probe_env_set("GX_T_DISPLAY_DRAW_REJECT", "");
    probe_env_set("GX_T_DISPLAY_GL_FAIL", "");
    probe_env_set("GX_T_DISPLAY_PASS_TRACE", "");
    probe_env_set("GX_T_DISPLAY_ROUTE_TRACE", "");
    probe_env_set("GX_T_BLOOM_COMPOSE_ADD", "1");
    probe_env_set("GX_T_BLOOM_COMPOSE_FAIL_FRAME", "17");
    probe_env_set("GX_T_BLOOM_COMPOSE_TRACE", "x");
    env = Bloom_Env();
    assert(env->noAe == 1 && env->tonemapOp == 1 && env->tonemapTrace == 1);
    assert(env->ditherMode == -3 && env->ditherSeed == 2.5f);
    assert(env->ditherStrength == 5.25f && env->ditherAnimate == 1);
    assert(env->displayPassTrace == 1 && env->displayRouteTrace == 1);
    assert(env->composeAdd == 1 && env->composeFailSet == 1);
    assert(env->composeFailFrame == 17u && env->composeTrace == 1);
#ifndef GX_LEAN_RELEASE
    assert(env->displayDrawReject == 1 && env->displayGlFail == 1);
#endif

    probe_env_reset();
    memset(&bloomEnv, 0, sizeof(bloomEnv));
    probe_env_set("GX_TONEMAP_OP", "agx");
    probe_env_set("GX_NO_AE", "0");
    probe_env_set("GX_T_DITHER_MODE", "");
    probe_env_set("GX_T_DITHER_SEED", "");
    probe_env_set("GX_T_DITHER_STRENGTH", "");
    probe_env_set("GX_T_DITHER_ANIMATE", "0");
    probe_env_set("GX_T_BLOOM_COMPOSE_ADD", "0");
    probe_env_set("GX_T_BLOOM_COMPOSE_FAIL_FRAME", "");
    env = Bloom_Env();
    assert(env->noAe == 0 && env->tonemapOp == 2);
    assert(env->ditherMode == 1 && env->ditherSeed == 0.0f);
    assert(env->ditherStrength == 1.5f && env->ditherAnimate == 0);
    assert(env->composeAdd == 0 && env->composeFailSet == 0);
#ifndef GX_LEAN_RELEASE
    probe_env_reset();
    memset(&bloomEnv, 0, sizeof(bloomEnv));
    probe_env_set("GX_T_DISPLAY_DRAW_REJECT", "1");
    env = Bloom_Env();
    assert(env->displayDrawReject == 1 && env->displayGlFail == 0);
    probe_env_reset();
    memset(&bloomEnv, 0, sizeof(bloomEnv));
    probe_env_set("GX_T_DISPLAY_GL_FAIL", "1");
    env = Bloom_Env();
    assert(env->displayDrawReject == 0 && env->displayGlFail == 1);
#endif
    probe_env_reset();
    memset(&bloomEnv, 0, sizeof(bloomEnv));
    probe_env_set("GX_T_BLOOM_COMPOSE_FAIL_FRAME", " 17");
    env = Bloom_Env();
    assert(env->composeFailSet == 1 && env->composeFailFrame == 17u);
    probe_env_reset();
    memset(&bloomEnv, 0, sizeof(bloomEnv));
    probe_env_set("GX_T_BLOOM_COMPOSE_FAIL_FRAME", "abc");
    env = Bloom_Env();
    assert(env->composeFailSet == 1 && env->composeFailFrame == 0u);
    probe_env_reset();
    memset(&bloomEnv, 0, sizeof(bloomEnv));
    probe_env_set("GX_T_BLOOM_COMPOSE_FAIL_FRAME", "-1");
    env = Bloom_Env();
    assert(env->composeFailSet == 1 && env->composeFailFrame == (gX_U64)-1);
    puts("BLOOM_ENV: PASS");
    return 0;
}
'''
        for defines in ((), ("-DGX_LEAN_RELEASE",)):
            self.assertIn("BLOOM_ENV: PASS",
                          self._probe(probe, defines))

    def test_contact_env_cache_native(self):
        source = self._slice(self.contact, "typedef struct ContactEnv",
                             "//ai: P2")
        probe = ENV_PROBE_HEADER + source + r'''
int main(void)
{
    const ContactEnv *env;
    int lookups;
    int expected = 4;
#ifndef GX_LEAN_RELEASE
    expected += 2;
#endif
    probe_env_reset();
    memset(&contactEnv, 0, sizeof(contactEnv));
    env = Contact_Env();
    assert(env == &contactEnv && env->ready == 1);
    assert(probeEnvLookups == expected);
    assert(env->enabled == 0 && env->aoLegacy == 0);
    assert(env->jitterTrace == 0 && env->stats == 0);
#ifndef GX_LEAN_RELEASE
    assert(env->trace == 0 && env->rejectSet == 0);
#endif
    lookups = probeEnvLookups;
    probe_env_set("GX_T_CONTACT", "1");
    probe_env_set("GX_T_CONTACT_TRACE", "1");
    probe_env_set("GX_T_CONTACT_DRAW_REJECT", "17");
    probe_env_set("GX_T_AO_LEGACY_JITTER", "1");
    probe_env_set("GX_T_JITTER_BOUNDARY_TRACE", "1");
    probe_env_set("GX_T_CONTACTSTATS", "1");
    assert(Contact_Env() == env && probeEnvLookups == lookups);
    assert(env->enabled == 0 && env->aoLegacy == 0);
#ifndef GX_LEAN_RELEASE
    assert(env->trace == 0 && env->rejectSet == 0);
#endif

    probe_env_reset();
    memset(&contactEnv, 0, sizeof(contactEnv));
    probe_env_set("GX_T_CONTACT", "1");
    probe_env_set("GX_T_CONTACT_TRACE", "");
    probe_env_set("GX_T_CONTACT_DRAW_REJECT", "17");
    probe_env_set("GX_T_AO_LEGACY_JITTER", "1");
    probe_env_set("GX_T_JITTER_BOUNDARY_TRACE", "");
    probe_env_set("GX_T_CONTACTSTATS", "2");
    env = Contact_Env();
    assert(env->enabled == 1 && env->aoLegacy == 1);
    assert(env->jitterTrace == 1 && env->stats == 1);
#ifndef GX_LEAN_RELEASE
    assert(env->trace == 1 && env->rejectSet == 1 && env->rejectFrame == 17u);
#else
    assert(probeEnvLookups == 4);
#endif

    probe_env_reset();
    memset(&contactEnv, 0, sizeof(contactEnv));
    probe_env_set("GX_T_CONTACT", "0");
    probe_env_set("GX_T_CONTACT_TRACE", "0");
    probe_env_set("GX_T_CONTACT_DRAW_REJECT", "");
    probe_env_set("GX_T_AO_LEGACY_JITTER", "2");
    probe_env_set("GX_T_JITTER_BOUNDARY_TRACE", NULL);
    probe_env_set("GX_T_CONTACTSTATS", "0");
    env = Contact_Env();
    assert(env->enabled == 0 && env->aoLegacy == 0);
    assert(env->jitterTrace == 0 && env->stats == 0);
#ifndef GX_LEAN_RELEASE
    assert(env->trace == 1 && env->rejectSet == 0);
#endif
    probe_env_reset();
    memset(&contactEnv, 0, sizeof(contactEnv));
    probe_env_set("GX_T_CONTACT", "");
    probe_env_set("GX_T_CONTACT_TRACE", NULL);
    probe_env_set("GX_T_CONTACT_DRAW_REJECT", "0");
    probe_env_set("GX_T_AO_LEGACY_JITTER", "0");
    probe_env_set("GX_T_JITTER_BOUNDARY_TRACE", "");
    probe_env_set("GX_T_CONTACTSTATS", "");
    env = Contact_Env();
    assert(env->enabled == 0 && env->stats == 0);
#ifndef GX_LEAN_RELEASE
    assert(env->trace == 0 && env->rejectSet == 1
        && env->rejectFrame == 0u);
#endif
    puts("CONTACT_ENV: PASS");
    return 0;
}
'''
        for defines in ((), ("-DGX_LEAN_RELEASE",)):
            self.assertIn("CONTACT_ENV: PASS",
                          self._probe(probe, defines))

    def test_terrain_env_cache_native(self):
        source = self._slice(self.terrain, "typedef struct TerrainEnv",
                             "static gX_U32 Terrain_Hash2")
        probe = ENV_PROBE_HEADER + source + r'''
int main(void)
{
    const TerrainEnv *env;
    int lookups;
    probe_env_reset();
    memset(&terrainEnv, 0, sizeof(terrainEnv));
    env = Terrain_Env();
    assert(env == &terrainEnv && env->ready == 1);
    assert(probeEnvLookups == 3);
    assert(env->depthActiveFloat == 0 && env->depthActiveDouble == 0);
    assert(env->heightNoise == 0 && env->shadowTrace == 0);
    assert(env->hillAmpValue == 0.0f);
    lookups = probeEnvLookups;
    probe_env_set("GX_T_TERRAINDEPTH", "0.6");
    assert(Terrain_Env() == env && probeEnvLookups == lookups);
    assert(env->depthActiveFloat == 0 && env->depthActiveDouble == 0);
    assert(env->hillAmpValue == 0.0f);

    probe_env_reset();
    memset(&terrainEnv, 0, sizeof(terrainEnv));
    probe_env_set("GX_T_TERRAINNOISE", "");
    probe_env_set("GX_T_TERRAIN_SHADOW_TRACE", "");
    env = Terrain_Env();
    assert(env->heightNoise == 1 && env->shadowTrace == 1);
    probe_env_reset();
    memset(&terrainEnv, 0, sizeof(terrainEnv));
    probe_env_set("GX_T_TERRAINNOISE", "0");
    env = Terrain_Env();
    assert(env->heightNoise == 0 && env->shadowTrace == 0);

    probe_env_reset();
    memset(&terrainEnv, 0, sizeof(terrainEnv));
    probe_env_set("GX_T_TERRAINDEPTH", "1");
    env = Terrain_Env();
    assert(env->depthActiveFloat == 1 && env->depthActiveDouble == 1);
    assert(env->hillAmpValue == 0.0f);

    probe_env_reset();
    memset(&terrainEnv, 0, sizeof(terrainEnv));
    probe_env_set("GX_T_TERRAINDEPTH", "0.6");
    env = Terrain_Env();
    assert(env->depthActiveFloat == 1 && env->depthActiveDouble == 1);
    assert(env->hillAmpValue == 0.6f);

    probe_env_reset();
    memset(&terrainEnv, 0, sizeof(terrainEnv));
    probe_env_set("GX_T_TERRAINDEPTH", "1.0");
    env = Terrain_Env();
    assert(env->depthActiveFloat == 1 && env->depthActiveDouble == 1);
    assert(env->hillAmpValue == 1.0f);

    probe_env_reset();
    memset(&terrainEnv, 0, sizeof(terrainEnv));
    probe_env_set("GX_T_TERRAINDEPTH", "-0.5");
    env = Terrain_Env();
    assert(env->depthActiveFloat == 1 && env->depthActiveDouble == 1);
    assert(env->hillAmpValue == -0.5f);

    probe_env_reset();
    memset(&terrainEnv, 0, sizeof(terrainEnv));
    probe_env_set("GX_T_TERRAINDEPTH", "1e-50");
    env = Terrain_Env();
    assert(env->depthActiveFloat == 0 && env->depthActiveDouble == 1);
    assert(env->hillAmpValue == 0.0f);

    probe_env_reset();
    memset(&terrainEnv, 0, sizeof(terrainEnv));
    probe_env_set("GX_T_TERRAINDEPTH", "0");
    env = Terrain_Env();
    assert(env->depthActiveFloat == 0 && env->depthActiveDouble == 0);
    assert(env->hillAmpValue == 0.0f);

    probe_env_reset();
    memset(&terrainEnv, 0, sizeof(terrainEnv));
    probe_env_set("GX_T_TERRAINDEPTH", "");
    env = Terrain_Env();
    assert(env->depthActiveFloat == 0 && env->depthActiveDouble == 0);

    probe_env_reset();
    memset(&terrainEnv, 0, sizeof(terrainEnv));
    probe_env_set("GX_T_TERRAINDEPTH", "abc");
    env = Terrain_Env();
    assert(env->depthActiveFloat == 0 && env->depthActiveDouble == 0);
    puts("TERRAIN_ENV: PASS");
    return 0;
}
'''
        self.assertIn("TERRAIN_ENV: PASS", self._probe(probe))

    def test_load_env_cache_native(self):
        source = self._slice(self.load, "typedef struct LowGpuPreviewEnv",
                             "//[ai: idea=GX-I301")
        probe = ENV_PROBE_HEADER + source + r'''
int main(void)
{
    const LowGpuPreviewEnv *env;
    int lookups;
    probe_env_reset();
    memset(&lowGpuPreviewEnv, 0, sizeof(lowGpuPreviewEnv));
    env = LowGpuPreview_Env();
    assert(env == &lowGpuPreviewEnv && env->ready == 1);
    assert(probeEnvLookups == 1 && env->enabled == 0);
    lookups = probeEnvLookups;
    probe_env_set("GX_LOW_GPU_PREVIEW", "1");
    assert(LowGpuPreview_Env() == env && probeEnvLookups == lookups);
    assert(env->enabled == 0);

    probe_env_reset();
    memset(&lowGpuPreviewEnv, 0, sizeof(lowGpuPreviewEnv));
    probe_env_set("GX_LOW_GPU_PREVIEW", "1");
    env = LowGpuPreview_Env();
    assert(env->enabled == 1);
    probe_env_reset();
    memset(&lowGpuPreviewEnv, 0, sizeof(lowGpuPreviewEnv));
    probe_env_set("GX_LOW_GPU_PREVIEW", "true");
    env = LowGpuPreview_Env();
    assert(env->enabled == 1);
    probe_env_reset();
    memset(&lowGpuPreviewEnv, 0, sizeof(lowGpuPreviewEnv));
    probe_env_set("GX_LOW_GPU_PREVIEW", "0");
    env = LowGpuPreview_Env();
    assert(env->enabled == 0);
    probe_env_reset();
    memset(&lowGpuPreviewEnv, 0, sizeof(lowGpuPreviewEnv));
    probe_env_set("GX_LOW_GPU_PREVIEW", "");
    env = LowGpuPreview_Env();
    assert(env->enabled == 0);
    puts("LOAD_ENV: PASS");
    return 0;
}
'''
        self.assertIn("LOAD_ENV: PASS", self._probe(probe))

    def test_update_env_cache_native(self):
        source = self._slice(
            self.update, "typedef struct UpdateEnv",
            '\n#ifndef GX_LEAN_RELEASE\n#include "glb_loader.h"')
        probe = ENV_PROBE_HEADER + source + r'''
int main(void)
{
    const UpdateEnv *env;
    int lookups;
    char filterSchedule[16] = "1@2";
    char biasSchedule[16] = "0.5@3";
    int expected = 36;
#ifndef GX_LEAN_RELEASE
    expected = 44;
#endif
    probe_env_reset();
    memset(&updateEnv, 0, sizeof(updateEnv));
    env = Update_Env();
    assert(env == &updateEnv && env->ready == 1);
    assert(probeEnvLookups == expected);
    assert(env->consoleMax == 0 && env->rawSet == 0);
    assert(env->paletteActive == 0 && env->interlaceActive == 0);
    assert(env->dofRes == 0 && env->layoutNoReseat == 0);
    assert(env->glassMoveMode == 0 && env->waterToggleMode == 0);
    assert(env->iblFailFrame == -1 && env->iblFailMip == -1);
    assert(env->probeSize == 128u && env->probeGrid == 0);
    assert(env->terrainDepthActive == 0 && env->contactEnabled == 0);
    assert(env->iblForceSet == 0 && env->iblSkipPrefilterSet == 0);
    assert(env->csmTransitionSet == 0 && env->csmSplitSet == 0);
    lookups = probeEnvLookups;
    probe_env_set("GX_RAW_OUTPUT", "1");
    probe_env_set("GX_GLASS_TEST_MOVE", "camera");
    probe_env_set("GX_T_PALETTE_MODE", "1");
    assert(Update_Env() == env && probeEnvLookups == lookups);
    assert(env->rawSet == 0 && env->glassMoveMode == 0);
    assert(env->paletteActive == 0);

    probe_env_reset();
    memset(&updateEnv, 0, sizeof(updateEnv));
    probe_env_set("GX_CONSOLE_MAX", "1");
    probe_env_set("GX_CONSOLE_MAX_FULL", "1");
    probe_env_set("GX_RAW_OUTPUT", "1");
    probe_env_set("GX_T_NEUTRAL", "0");
    probe_env_set("GX_T_LEDCLUSTER", "2");
    probe_env_set("GX_T_TEXTURE_FILTER_STEPS", filterSchedule);
    probe_env_set("GX_T_TEXTURE_FILTER_BIAS_STEPS", biasSchedule);
    probe_env_set("GX_T_PALETTE_MODE", "2");
    probe_env_set("GX_T_INTERLACE_MODE", "1");
    probe_env_set("GX_T_DOF_RES", "2");
    probe_env_set("GX_LAYOUT_NORESEAT", "");
    probe_env_set("GX_T_CSM_TRANSITION", "5:3");
    probe_env_set("GX_T_CSMSPLIT", "10.5");
    probe_env_set("GX_T_CSM_STORAGE", "0");
    probe_env_set("GX_T_VELOCITY_RESIZE_TRACE", "");
    probe_env_set("GX_RT_VIEW", "ssr:2");
    probe_env_set("GX_T_TERRAINDEPTH", "0.6");
    probe_env_set("GX_T_CONTACT", "1");
    probe_env_set("GX_IBL_SOURCE_TRACE", "");
    probe_env_set("GX_T_IBL_FORCE_REFRESH", "12");
    probe_env_set("GX_T_IBL_FAIL_FRAME", "3");
    probe_env_set("GX_T_IBL_FAIL_MIP", "2");
    probe_env_set("GX_T_IBL_SKIP_PREFILTER", "15");
    probe_env_set("GX_IBL_PAIR_TRACE", "");
    probe_env_set("GX_IBL_STATE_TRACE", "");
    probe_env_set("GX_PROBE_GRID", "2");
    probe_env_set("GX_PROBE_SIZE", "64");
    probe_env_set("GX_GFX_IBL_REFRESH_DISABLE", "1");
    probe_env_set("GX_GFX_IBL_REFRESH_TEST", "0.75");
    probe_env_set("GX_GLASS_TEST_MOVE", "camera");
    probe_env_set("GX_T_MIRROR_PAIR_MOVE", "1");
    probe_env_set("GX_T_SKY_EDIT_FRAME", "20");
    probe_env_set("GX_T_FOG_VIEW_EDIT_FRAME", "21");
    probe_env_set("GX_T_TAA_OFF_FROM", "22");
    probe_env_set("GX_WATER_REFRACTION_TEST_TOGGLE", "cycle");
    probe_env_set("GX_WATER_REFRACTION_TEST_TRANSITION", "1");
    probe_env_set("GX_T_BLOOM_LOCS_TRACE", "");
    probe_env_set("GX_T_CONTACT_TRACE", "");
    probe_env_set("GX_T_SHADOWS_FROM", "5");
    probe_env_set("GX_T_POINT_SHADOWS_FROM", "6");
    probe_env_set("GX_T_COOKIES_FROM", "9");
    probe_env_set("GX_T_AUTOEXPOSURE_RESET_FROM", "7");
    probe_env_set("GX_T_SSAO_LOCS_TRACE", "");
    probe_env_set("GX_T_MODEL_UNLOAD_FRAME", "8");
    probe_env_set("GX_T_TEXTURE_FILTER_TRACE", "");
    env = Update_Env();
    assert(probeEnvLookups == expected + 1);
    assert(env->consoleMax == 1 && env->consoleMaxFull == 1);
    assert(env->rawSet == 1 && env->rawValue == 1);
    assert(env->neutralSet == 1 && env->neutralValue == 0);
    assert(env->ledClusterSet == 1 && env->ledClusterValue == 2);
    assert(env->filterStepsSet == 1 && env->biasStepsSet == 1);
    assert(filterStepsOwned != NULL
        && strcmp((const char *)filterStepsOwned, "1@2") == 0);
    assert(biasStepsOwned != NULL
        && strcmp((const char *)biasStepsOwned, "0.5@3") == 0);
    filterSchedule[0] = '9';
    biasSchedule[0] = '9';
    assert(strcmp((const char *)filterStepsOwned, "1@2") == 0);
    assert(strcmp((const char *)biasStepsOwned, "0.5@3") == 0);
    assert(env->paletteActive == 1 && env->interlaceActive == 1);
    assert(env->dofRes == 2 && env->layoutNoReseat == 1);
    assert(env->csmTransitionSet == 1 && env->csmTransitionAt == 5u
        && env->csmTransitionCount == 3);
    assert(env->csmSplitSet == 1 && env->csmSplit == 10.5f);
    assert(env->csmStorageDisabled == 1 && env->velocityResizeTrace == 1);
    assert(env->rtViewActive == 1 && env->terrainDepthActive == 1);
    assert(env->contactEnabled == 1 && env->iblSourceTrace == 1);
    assert(env->iblForceSet == 1 && env->iblForceFrame == 12u);
    assert(env->iblFailFrame == 3 && env->iblFailMip == 2);
    assert(env->iblSkipPrefilterSet == 1
        && env->iblSkipPrefilterFrame == 15u);
    assert(env->iblPairTrace == 1 && env->iblStateTrace == 1);
    assert(env->probeGrid == 1 && env->probeSize == 64u);
    assert(env->iblRefreshDisabled == 1 && env->iblRefreshTestSet == 1);
    assert(env->iblRefreshTestDensity == 0.75f);
    assert(env->glassMoveMode == 1 && env->mirrorPairMove == 1);
    assert(env->skyEditSet == 1 && env->skyEditFrame == 20u);
    assert(env->fogEditSet == 1 && env->fogEditFrame == 21u);
    assert(env->taaOffSet == 1 && env->taaOffFrame == 22u);
    assert(env->waterToggleMode == 2 && env->waterTransition == 1);
#ifndef GX_LEAN_RELEASE
    assert(env->bloomLocsTrace == 1 && env->contactTrace == 1);
    assert(env->shadowsFromSet == 1 && env->shadowsFromFrame == 5u);
    assert(env->pointShadowsFromSet == 1
        && env->pointShadowsFromFrame == 6u);
    assert(env->cookiesFromSet == 1 && env->cookiesFromFrame == 9u);
    assert(env->autoExposureResetSet == 1
        && env->autoExposureResetFrame == 7u);
    assert(env->ssaoLocsTrace == 1 && env->modelUnloadSet == 1
        && env->modelUnloadFrame == 8u);
#endif
    assert(env->textureFilterTrace == 1);

    probe_env_reset();
    memset(&updateEnv, 0, sizeof(updateEnv));
    probe_env_set("GX_CONSOLE_MAX", "0");
    probe_env_set("GX_RAW_OUTPUT", "");
    probe_env_set("GX_T_NEUTRAL", "0");
    probe_env_set("GX_T_LEDCLUSTER", "0");
    probe_env_set("GX_T_PALETTE_MODE", "0");
    probe_env_set("GX_T_INTERLACE_MODE", "0");
    probe_env_set("GX_T_DOF_RES", "0");
    probe_env_set("GX_T_CSM_TRANSITION", "5:9");
    probe_env_set("GX_T_CSMSPLIT", "");
    probe_env_set("GX_T_CSM_STORAGE", "1");
    probe_env_set("GX_PROBE_GRID", "abc");
    probe_env_set("GX_PROBE_SIZE", "0");
    probe_env_set("GX_GFX_IBL_REFRESH_DISABLE", "0");
    probe_env_set("GX_GFX_IBL_REFRESH_TEST", "");
    probe_env_set("GX_GLASS_TEST_MOVE", "other");
    probe_env_set("GX_T_MIRROR_PAIR_MOVE", "");
    probe_env_set("GX_WATER_REFRACTION_TEST_TOGGLE", "on");
    probe_env_set("GX_WATER_REFRACTION_TEST_TRANSITION", "0");
    probe_env_set("GX_T_TERRAINDEPTH", "0");
    probe_env_set("GX_T_CONTACT", "0");
    probe_env_set("GX_T_IBL_FAIL_FRAME", "");
    probe_env_set("GX_T_IBL_FAIL_MIP", "");
    env = Update_Env();
    assert(env->consoleMax == 0 && env->rawSet == 0);
    assert(env->neutralSet == 1 && env->neutralValue == 0);
    assert(env->ledClusterSet == 1 && env->ledClusterValue == 0);
    assert(env->paletteActive == 0 && env->interlaceActive == 0);
    assert(env->dofRes == 0 && env->csmTransitionSet == 0);
    assert(env->csmSplitSet == 1 && env->csmSplit == 0.0f);
    assert(env->csmStorageDisabled == 0 && env->probeGrid == 0);
    assert(env->probeSize == 128u && env->iblRefreshDisabled == 0);
    assert(env->iblRefreshTestSet == 0 && env->glassMoveMode == 0);
    assert(env->mirrorPairMove == 0 && env->waterToggleMode == 1);
    assert(env->waterTransition == 0 && env->terrainDepthActive == 0);
    assert(env->contactEnabled == 0 && env->iblForceSet == 0);
    assert(env->iblFailFrame == -1 && env->iblFailMip == -1);

    probe_env_reset();
    memset(&updateEnv, 0, sizeof(updateEnv));
    probe_env_set("GX_GLASS_TEST_MOVE", "model");
    probe_env_set("GX_WATER_REFRACTION_TEST_TOGGLE", "other");
    probe_env_set("GX_T_PALETTE_MODE", "abc");
    probe_env_set("GX_T_CSM_TRANSITION", "5");
    probe_env_set("GX_T_IBL_FAIL_FRAME", "0");
    env = Update_Env();
    assert(env->glassMoveMode == 2 && env->waterToggleMode == 3);
    assert(env->paletteActive == 0 && env->csmTransitionSet == 0);
    assert(env->iblFailFrame == 0 && env->iblFailMip == -1);

    probe_env_reset();
    memset(&updateEnv, 0, sizeof(updateEnv));
    probe_env_set("GX_T_IBL_FORCE_REFRESH", " 9");
    probe_env_set("GX_T_IBL_FAIL_FRAME", " -2");
    probe_env_set("GX_T_IBL_FAIL_MIP", " 7");
    probe_env_set("GX_T_IBL_SKIP_PREFILTER", "4294967297");
    probe_env_set("GX_T_SKY_EDIT_FRAME", "abc");
    probe_env_set("GX_T_DOF_RES", " 2");
    probe_env_set("GX_T_PALETTE_MODE", " 1");
    probe_env_set("GX_PROBE_GRID", " 1");
    probe_env_set("GX_PROBE_SIZE", " 64");
    probe_env_set("GX_T_CSM_TRANSITION", " 5: 2");
    env = Update_Env();
    assert(env->iblForceSet == 1 && env->iblForceFrame == 9u);
    assert(env->iblFailFrame == -2 && env->iblFailMip == 7);
    assert(env->iblSkipPrefilterSet == 1
        && env->iblSkipPrefilterFrame == 4294967297u);
    assert(env->skyEditSet == 1 && env->skyEditFrame == 0u);
    assert(env->dofRes == 2 && env->paletteActive == 1);
    assert(env->probeGrid == 1 && env->probeSize == 64u);
    assert(env->csmTransitionSet == 1 && env->csmTransitionAt == 5u
        && env->csmTransitionCount == 2);
#ifndef GX_LEAN_RELEASE
    probe_env_reset();
    memset(&updateEnv, 0, sizeof(updateEnv));
    probe_env_set("GX_T_MODEL_UNLOAD_FRAME", "abc");
    env = Update_Env();
    assert(env->modelUnloadSet == 1 && env->modelUnloadFrame == 0u);
#endif
    puts("UPDATE_ENV: PASS");
    return 0;
}
'''
        for defines in ((), ("-DGX_LEAN_RELEASE",)):
            self.assertIn("UPDATE_ENV: PASS",
                          self._probe(probe, defines))

    def test_pipeline_env_cache_native(self):
        source = self._slice(self.pipeline, "typedef struct PipelineEnv",
                             "//opencode: Step 2")
        probe = ENV_PROBE_HEADER + source + r'''
int main(void)
{
    const PipelineEnv *env;
    int lookups;
    int expected = 31;
#ifndef GX_LEAN_RELEASE
    expected = 64;
#endif
    probe_env_reset();
    memset(&pipelineEnv, 0, sizeof(pipelineEnv));
    env = Pipeline_Env();
    assert(env == &pipelineEnv && env->ready == 1);
    assert(probeEnvLookups == expected);
    assert(env->rtViewSet == 0 && env->rtViewActive == 0);
    assert(env->rtViewValid == 0 && env->rtViewGain == 1.0f);
    assert(env->rtViewBias == 0.0f && env->rtViewTrace == 0);
    assert(env->contactEnabled == 0 && env->skyPairDirSet == 0);
    assert(env->skyDirectHdr == 0 && env->sceneTargetTrace == 0);
    assert(env->rayMarchTemporal == 0 && env->hdrMipTrace == 0);
    assert(env->hdrMipRestoreLinear == 1 && env->sceneCopySeedSet == 0);
    assert(env->sceneCopyFail == 0 && env->displayPassTrace == 0);
    assert(env->hdrDump == 0 && env->presentTrace == 0);
    assert(env->planarView == 0 && env->planarViewTrace == 0);
    assert(env->ditherMode == 1 && env->ditherSeed == 0.0f);
    assert(env->ditherStrength == 1.5f && env->ditherAnimate == 0);
    assert(env->paletteMode == 0 && env->interlaceMode == 1);
    assert(env->interlaceEnabled == 0 && env->interlaceStrength == 0.35f);
    assert(env->interlacePhase == 0.0f && env->interlaceAnimate == 0);
    lookups = probeEnvLookups;
    probe_env_set("GX_T_PRESENT_TRACE", "1");
    probe_env_set("GX_T_CONTACT", "1");
    probe_env_set("GX_T_DITHER_MODE", "2");
    assert(Pipeline_Env() == env && probeEnvLookups == lookups);
    assert(env->presentTrace == 0 && env->contactEnabled == 0);
    assert(env->ditherMode == 1);

    probe_env_reset();
    memset(&pipelineEnv, 0, sizeof(pipelineEnv));
    probe_env_set("GX_RT_VIEW", "velocity");
    probe_env_set("GX_T_RTVIEW_TRACE", "");
    probe_env_set("GX_T_CONTACT", "1");
    probe_env_set("GX_SKY_PRECISION_PAIR_DIR", "/tmp/pair");
    probe_env_set("GX_SKY_PRECISION_PAIR_FRAME", "15");
    probe_env_set("GX_T_SKY_DIRECT_HDR", "0");
    probe_env_set("GX_T_SCENE_TARGET_TRACE", "");
    probe_env_set("GX_RAYMARCH_TEMPORAL", "1");
    probe_env_set("GX_T_HDR_MIP_TRACE", "");
    probe_env_set("GX_T_HDR_MIP_RESTORE", "0");
    probe_env_set("GX_T_SCENE_COPY_SEED", "both");
    probe_env_set("GX_T_SCENE_COPY_FAIL", "1");
    probe_env_set("GX_T_SCENE_COPY_TRACE", "");
    probe_env_set("GX_T_DISPLAY_PASS_TRACE", "");
    probe_env_set("GX_T_SSR_COMP_TRACE", "");
    probe_env_set("GX_T_REFLECTION_SOURCE_TRACE", "");
    probe_env_set("GX_T_REFLECTION_SOURCE_STATS", "");
    probe_env_set("GX_T_REFLECTION_SOURCE_FAIL_FRAME", "12");
    probe_env_set("GX_T_HDRDUMP", "1");
    probe_env_set("GX_T_PRESENT_TRACE", "");
    probe_env_set("GX_PLANAR_VIEW", "");
    probe_env_set("GX_T_PLANAR_VIEW_TRACE", "");
    probe_env_set("GX_T_DITHER_MODE", "-2");
    probe_env_set("GX_T_DITHER_SEED", "1.25");
    probe_env_set("GX_T_DITHER_STRENGTH", "5.5");
    probe_env_set("GX_T_DITHER_ANIMATE", "2");
    probe_env_set("GX_T_PALETTE_MODE", "2");
    probe_env_set("GX_T_INTERLACE_MODE", "2");
    probe_env_set("GX_T_INTERLACE_STRENGTH", "0.5");
    probe_env_set("GX_T_INTERLACE_PHASE", "1.5");
    probe_env_set("GX_T_INTERLACE_ANIMATE", "1");
    probe_env_set("GX_T_LDR_TARGET_FAIL_FRAME", "4");
    probe_env_set("GX_T_SCENE_TARGET_FAIL_FRAME", "5");
    probe_env_set("GX_T_AOV_DUMP", "1");
    probe_env_set("GX_T_MSAA_DEPTH_DUMP", "");
    probe_env_set("GX_T_MSAA_COLOR_DUMP", "");
    probe_env_set("GX_RAYMARCH_SURFACE_DUMP", "");
    probe_env_set("GX_T_HDR_MIP_FAIL", "1");
    probe_env_set("GX_T_HDR_MIP_FAIL_FRAME", "7");
    probe_env_set("GX_T_SKY_LUT_DRAW_REJECT", "8");
    probe_env_set("GX_T_SCENE_COPY_DRAW_FAIL", "1");
    probe_env_set("GX_T_SCENE_COPY_BATCH_REJECT", "1");
    probe_env_set("GX_T_SCENE_COPY_BATCH_REJECT_FRAME", "9");
    probe_env_set("GX_T_SSR_COMP_DRAW_REJECT_FRAME", "21");
    probe_env_set("GX_T_SSR_COMP_BATCH_REJECT_FRAME", "22");
    probe_env_set("GX_T_SSR_COMP_SETUP_ERROR_FRAME", "23");
    probe_env_set("GX_T_SSR_COMP_PENDING_ERROR_FRAME", "24");
    probe_env_set("GX_T_SSR_COMP_ERROR_FRAME", "25");
    probe_env_set("GX_T_SSR_COMP_BLEND_SEED", "1");
    probe_env_set("GX_T_SCENE_MASK_TRACE", "");
    probe_env_set("GX_T_PRESENT_CLEAR_FAIL", "");
    probe_env_set("GX_T_PRESENT_CALLER_TARGET", "800x600");
    probe_env_set("GX_T_FXAA_DRAW_REJECT", "");
    probe_env_set("GX_T_PRESENT_INHERIT_SCISSOR_FRAME", "9");
    probe_env_set("GX_T_PRESENT_BLIT_FAIL", "1");
    probe_env_set("GX_T_PRESENT_BLIT_FAIL_FRAME", "10");
    probe_env_set("GX_T_PRESENT_SENTINEL_FRAME", "11");
    probe_env_set("GX_T_PRESENT_SENTINEL_MODE", "2");
    probe_env_set("GX_T_MSAA_PRESENT_DUMP", "");
    probe_env_set("GX_T_PRESENT_DUMP", "");
    probe_env_set("GX_T_PALETTE_BLIT_FAIL", "1");
    probe_env_set("GX_T_INTERLACE_BLIT_FAIL", "1");
    probe_env_set("GX_T_POSTFX_DUMP", "");
    probe_env_set("GX_RT_DUMP_DIR", "/tmp/rtdump");
    env = Pipeline_Env();
    assert(env->rtViewSet == 1 && env->rtViewActive == 1);
    assert(env->rtViewValid == 1);
    assert(strcmp((const char *)env->rtViewName, "velocity") == 0);
    assert(env->rtViewGain == 20.0f && env->rtViewBias == 0.5f);
    assert(env->rtViewTrace == 1 && env->contactEnabled == 1);
    assert(env->skyPairDirSet == 1 && env->skyPairFrameSet == 1);
    assert(env->skyPairFrame == 15u && env->skyDirectHdr == 0);
    assert(env->sceneTargetTrace == 1 && env->rayMarchTemporal == 1);
    assert(env->hdrMipTrace == 1 && env->hdrMipRestoreLinear == 0);
    assert(env->sceneCopySeedSet == 1 && env->sceneCopySeedSsr == 1);
    assert(env->sceneCopySeedScene == 1 && env->sceneCopyFail == 1);
    assert(env->sceneCopyTrace == 1 && env->displayPassTrace == 1);
    assert(env->ssrCompTrace == 1 && env->reflectionSourceTrace == 1);
    assert(env->reflectionSourceStats == 1
        && env->reflectionSourceFailSet == 1
        && env->reflectionSourceFailAt == 12u);
    assert(env->hdrDump == 1 && env->presentTrace == 1);
    assert(env->planarView == 1 && env->planarViewTrace == 1);
    assert(env->ditherMode == -2 && env->ditherSeed == 1.25f);
    assert(env->ditherStrength == 5.5f && env->ditherAnimate == 1);
    assert(env->paletteMode == 2 && env->interlaceMode == 2);
    assert(env->interlaceEnabled == 1 && env->interlaceStrength == 0.5f);
    assert(env->interlacePhase == 1.5f && env->interlaceAnimate == 1);
#ifndef GX_LEAN_RELEASE
    assert(env->ldrFailSet == 1 && env->ldrFailAt == 4u);
    assert(env->targetFailSet == 1 && env->targetFailAt == 5u);
    assert(env->aovDump == 1 && env->msaaDepthDump == 1);
    assert(env->msaaColorDump == 1 && env->rayMarchSurfaceDump == 1);
    assert(env->hdrMipFail == 1 && env->hdrMipFailSet == 1);
    assert(env->hdrMipFailAt == 7u && env->skyLutDrawRejectSet == 1);
    assert(env->skyLutDrawRejectAt == 8u && env->sceneCopyDrawFail == 1);
    assert(env->sceneCopyBatchReject == 1);
    assert(env->sceneCopyBatchRejectSet == 1
        && env->sceneCopyBatchRejectAt == 9u);
    assert(env->ssrCompDrawRejectSet == 1 && env->ssrCompDrawRejectAt == 21u);
    assert(env->ssrCompBatchRejectSet == 1 && env->ssrCompBatchRejectAt == 22u);
    assert(env->ssrCompSetupErrorSet == 1 && env->ssrCompSetupErrorAt == 23u);
    assert(env->ssrCompPendingErrorSet == 1
        && env->ssrCompPendingErrorAt == 24u);
    assert(env->ssrCompErrorSet == 1 && env->ssrCompErrorAt == 25u);
    assert(env->ssrCompBlendSeed == 1);
    assert(env->sceneMaskTrace == 1 && env->presentClearFail == 1);
    assert(env->presentCallerSet == 1 && env->presentCallerWidth == 800u);
    assert(env->presentCallerHeight == 600u && env->fxaaDrawReject == 1);
    assert(env->presentInheritSet == 1 && env->presentInheritAt == 9u);
    assert(env->presentBlitFail == 1 && env->presentBlitFailSet == 1);
    assert(env->presentBlitFailAt == 10u && env->presentSentinelSet == 1);
    assert(env->presentSentinelAt == 11u && env->presentSentinelMode == 2);
    assert(env->msaaPresentDump == 1 && env->presentDump == 1);
    assert(env->paletteBlitFail == 1 && env->interlaceBlitFail == 1);
    assert(env->postfxDump == 1 && env->rtDumpDirSet == 1);
#endif

    probe_env_reset();
    memset(&pipelineEnv, 0, sizeof(pipelineEnv));
    probe_env_set("GX_RT_VIEW", "ssr:2:0.5");
    probe_env_set("GX_T_CONTACT", "0");
    probe_env_set("GX_SKY_PRECISION_PAIR_DIR", "");
    probe_env_set("GX_SKY_PRECISION_PAIR_FRAME", "");
    probe_env_set("GX_T_SKY_DIRECT_HDR", "");
    probe_env_set("GX_RAYMARCH_TEMPORAL", "0");
    probe_env_set("GX_T_HDR_MIP_RESTORE", "1");
    probe_env_set("GX_T_SCENE_COPY_SEED", "ssr");
    probe_env_set("GX_T_SCENE_COPY_FAIL", "0");
    probe_env_set("GX_T_REFLECTION_SOURCE_FAIL_FRAME", "");
    probe_env_set("GX_T_HDRDUMP", "0");
    probe_env_set("GX_T_DITHER_MODE", "");
    probe_env_set("GX_T_DITHER_SEED", "");
    probe_env_set("GX_T_DITHER_STRENGTH", "");
    probe_env_set("GX_T_DITHER_ANIMATE", "0");
    probe_env_set("GX_T_PALETTE_MODE", "");
    probe_env_set("GX_T_INTERLACE_MODE", "0");
    probe_env_set("GX_T_INTERLACE_STRENGTH", "");
    probe_env_set("GX_T_INTERLACE_PHASE", "");
    probe_env_set("GX_T_INTERLACE_ANIMATE", "0");
    env = Pipeline_Env();
    assert(env->rtViewSet == 1 && env->rtViewActive == 1);
    assert(env->rtViewValid == 1);
    assert(strcmp((const char *)env->rtViewName, "ssr") == 0);
    assert(env->rtViewGain == 2.0f && env->rtViewBias == 0.5f);
    assert(env->contactEnabled == 0 && env->skyPairDirSet == 0);
    assert(env->skyPairFrameSet == 0 && env->skyDirectHdr == 1);
    assert(env->rayMarchTemporal == 0 && env->hdrMipRestoreLinear == 1);
    assert(env->sceneCopySeedSet == 1 && env->sceneCopySeedSsr == 1);
    assert(env->sceneCopySeedScene == 0 && env->sceneCopyFail == 0);
    assert(env->reflectionSourceFailSet == 0 && env->hdrDump == 0);
    assert(env->ditherMode == 1 && env->ditherSeed == 0.0f);
    assert(env->ditherStrength == 1.5f && env->ditherAnimate == 0);
    assert(env->paletteMode == 0 && env->interlaceMode == 0);
    assert(env->interlaceEnabled == 0 && env->interlaceStrength == 0.35f);
    assert(env->interlacePhase == 0.0f);

    probe_env_reset();
    memset(&pipelineEnv, 0, sizeof(pipelineEnv));
    probe_env_set("GX_RT_VIEW", ":2");
    probe_env_set("GX_T_SKY_DIRECT_HDR", "1");
    probe_env_set("GX_RAYMARCH_TEMPORAL", "");
    probe_env_set("GX_T_SCENE_COPY_SEED", "scene");
    probe_env_set("GX_T_HDRDUMP", "");
    probe_env_set("GX_T_LDR_TARGET_FAIL_FRAME", "");
    probe_env_set("GX_T_SCENE_TARGET_FAIL_FRAME", "");
    probe_env_set("GX_T_HDR_MIP_FAIL", "0");
    probe_env_set("GX_T_HDR_MIP_FAIL_FRAME", "");
    probe_env_set("GX_T_SKY_LUT_DRAW_REJECT", "");
    probe_env_set("GX_T_SCENE_COPY_DRAW_FAIL", "0");
    probe_env_set("GX_T_SCENE_COPY_BATCH_REJECT", "0");
    probe_env_set("GX_T_SCENE_COPY_BATCH_REJECT_FRAME", "");
    probe_env_set("GX_T_PRESENT_CALLER_TARGET", "0x5");
    probe_env_set("GX_T_PRESENT_INHERIT_SCISSOR_FRAME", "");
    probe_env_set("GX_T_PRESENT_BLIT_FAIL", "0");
    probe_env_set("GX_T_PRESENT_BLIT_FAIL_FRAME", "0");
    probe_env_set("GX_T_PRESENT_SENTINEL_FRAME", "12");
    probe_env_set("GX_T_PALETTE_BLIT_FAIL", "0");
    probe_env_set("GX_T_INTERLACE_BLIT_FAIL", "0");
    env = Pipeline_Env();
    assert(env->rtViewSet == 1 && env->rtViewActive == 1);
    assert(env->rtViewValid == 0);
    assert(env->skyDirectHdr == 1 && env->rayMarchTemporal == 1);
    assert(env->sceneCopySeedSet == 1 && env->sceneCopySeedSsr == 0);
    assert(env->sceneCopySeedScene == 1 && env->hdrDump == 1);
#ifndef GX_LEAN_RELEASE
    assert(env->presentCallerSet == 0 && env->ldrFailSet == 0);
    assert(env->targetFailSet == 0 && env->hdrMipFail == 0);
    assert(env->hdrMipFailSet == 0 && env->skyLutDrawRejectSet == 0);
    assert(env->sceneCopyDrawFail == 0 && env->sceneCopyBatchReject == 0
        && env->sceneCopyBatchRejectSet == 0);
    assert(env->presentInheritSet == 0);
    assert(env->presentBlitFail == 0 && env->presentBlitFailSet == 1);
    assert(env->presentBlitFailAt == 0u && env->presentSentinelSet == 1);
    assert(env->presentSentinelAt == 12u && env->presentSentinelMode == 1);
    assert(env->paletteBlitFail == 0 && env->interlaceBlitFail == 0);
#endif
    probe_env_reset();
    memset(&pipelineEnv, 0, sizeof(pipelineEnv));
    probe_env_set("GX_RT_VIEW", "");
    probe_env_set("GX_T_SCENE_COPY_SEED", "foo");
    probe_env_set("GX_T_PRESENT_CALLER_TARGET", " 640x480");
    env = Pipeline_Env();
    assert(env->rtViewSet == 1 && env->rtViewActive == 0);
    assert(env->sceneCopySeedSet == 1 && env->sceneCopySeedSsr == 0);
    assert(env->sceneCopySeedScene == 0);
#ifndef GX_LEAN_RELEASE
    assert(env->presentCallerSet == 1 && env->presentCallerWidth == 640u);
    assert(env->presentCallerHeight == 480u && env->rtDumpDirSet == 0);
    probe_env_reset();
    memset(&pipelineEnv, 0, sizeof(pipelineEnv));
    probe_env_set("GX_T_MSAA_DEPTH_DUMP", "1");
    env = Pipeline_Env();
    assert(env->msaaDepthDump == 1 && env->msaaColorDump == 0);
    probe_env_reset();
    memset(&pipelineEnv, 0, sizeof(pipelineEnv));
    probe_env_set("GX_T_MSAA_COLOR_DUMP", "1");
    env = Pipeline_Env();
    assert(env->msaaDepthDump == 0 && env->msaaColorDump == 1);
    probe_env_reset();
    memset(&pipelineEnv, 0, sizeof(pipelineEnv));
    probe_env_set("GX_T_LDR_TARGET_FAIL_FRAME", " 42");
    probe_env_set("GX_T_SCENE_TARGET_FAIL_FRAME", "0x10");
    probe_env_set("GX_T_HDR_MIP_FAIL_FRAME", " -3");
    probe_env_set("GX_T_PRESENT_INHERIT_SCISSOR_FRAME", "4294967297");
    probe_env_set("GX_T_PRESENT_BLIT_FAIL_FRAME", " 17");
    probe_env_set("GX_T_PRESENT_SENTINEL_FRAME", "abc");
    probe_env_set("GX_T_PRESENT_SENTINEL_MODE", "2");
    probe_env_set("GX_SKY_PRECISION_PAIR_DIR", "/tmp/pair");
    probe_env_set("GX_SKY_PRECISION_PAIR_FRAME", " 15");
    env = Pipeline_Env();
    assert(env->ldrFailSet == 1 && env->ldrFailAt == 42u);
    assert(env->targetFailSet == 1 && env->targetFailAt == 0u);
    assert(env->hdrMipFailSet == 1 && env->hdrMipFailAt == (gX_U64)-3);
    assert(env->presentInheritSet == 1
        && env->presentInheritAt == 4294967297u);
    assert(env->presentBlitFailSet == 1 && env->presentBlitFailAt == 17u);
    assert(env->presentSentinelSet == 1 && env->presentSentinelAt == 0u);
    assert(env->presentSentinelMode == 2);
    assert(env->skyPairFrameSet == 1 && env->skyPairFrame == 15u);
#endif
    puts("PIPELINE_ENV: PASS");
    return 0;
}
'''
        for defines in ((), ("-DGX_LEAN_RELEASE",)):
            self.assertIn("PIPELINE_ENV: PASS",
                          self._probe(probe, defines))


#ai: GX-I349 slice 7 — remaining per-frame runtime diagnostic env hook caches.
class RuntimeEnvCacheContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        wrappers = ROOT / "src" / "wrappers"
        cls.drawing = (wrappers / "drawing.c").read_text()
        cls.wrappers = (wrappers / "wrappers.c").read_text()
        cls.oracle = (GFX / "oracle_gpu.c").read_text()
        cls.compiler = (ROOT / "src" / "common" / "shader_compiler.c").read_text()
        cls.glb = (GFX / "glb_loader.c").read_text()
        cls.draw = (GFX / "draw.c").read_text()
        cls.model = (GFX / "model.c").read_text()
        cls.debug_vis = (GFX / "debug_vis.h").read_text()
        cls.renderer = (ROOT / "src" / "renderer" / "renderer.c").read_text()
        cls.debug = (ROOT / "src" / "common" / "debug.c").read_text()
        cls.grid = (GFX / "viewport_grid.c").read_text()
        cls.editor_input = (
            ROOT / "src" / "tools" / "editor" / "editor_input.c").read_text()

    def _slice(self, text, start, end):
        self.assertIn(start, text)
        begin = text.index(start)
        self.assertIn(end, text[begin:])
        return text[begin:text.index(end, begin)]

    def _probe(self, source, defines=()):
        with tempfile.TemporaryDirectory(prefix="gx_runtime_env_") as directory:
            path = Path(directory)
            (path / "probe.c").write_text(source)
            compiler = shlex.split(os.environ.get("CC", "cc"))
            subprocess.run([*compiler, "-std=gnu11", "-O0", "-g", "-Wall",
                            "-Wextra", "-Werror", *defines,
                            str(path / "probe.c"), "-o", str(path / "probe")],
                           check=True)
            result = subprocess.run([str(path / "probe")], check=True,
                                    capture_output=True, text=True)
            return result.stdout

    def _preprocess(self, source, defines=()):
        compiler = shlex.split(os.environ.get("CC", "cc"))
        result = subprocess.run(
            [*compiler, "-std=gnu11", "-E", "-P", *defines, "-x", "c", "-"],
            input=source, text=True, capture_output=True, check=True)
        return result.stdout

    def _assert_no_pointers(self, struct_text):
        self.assertNotIn("*", struct_text)

    def test_drawing_env_cache_source(self):
        helper = self._slice(
            self.drawing, "typedef struct DrawingEnv",
            "gX_I0 gX_Drawing_Viewport_GLRect")
        self._assert_no_pointers(self._slice(
            helper, "typedef struct DrawingEnv", "} DrawingEnv;"))
        self.assertIn('getenv("GX_DRAW_TARGET_TRACE")', helper)
        self.assertIn('getenv("GX_T_DRAW_TARGET_SPLIT_FRAME")', helper)
        self.assertEqual(self.drawing.count("getenv("), helper.count("getenv("))
        self.assertIn("static DrawingEnv drawingEnv;", self.drawing)
        begin = self._slice(self.drawing, "gX_I0 gX_Drawing_BeginTexture",
                            "gX_I0 gX_Drawing_EndTexture")
        end = self._slice(self.drawing, "gX_I0 gX_Drawing_EndTexture",
                          "static gX_U32 g_prevShaderId")
        self.assertIn("Drawing_Env()", begin)
        self.assertIn("Drawing_Env()", end)
        self.assertNotIn("getenv(", begin)
        self.assertNotIn("getenv(", end)
        self.assertIn("env->splitSet", begin)
        self.assertIn("s_drawTargetDepth == 1", begin)
        self.assertIn("maindata.frameCount == env->splitFrame", begin)
        self.assertIn("env->targetTrace", begin)
        self.assertIn("env->targetTrace", end)

    def test_drawing_env_cache_native(self):
        source = self._slice(
            self.drawing, "typedef struct DrawingEnv",
            "gX_I0 gX_Drawing_Viewport_GLRect")
        probe = ENV_PROBE_HEADER + source + r'''
int main(void)
{
    const DrawingEnv *env;
    int expected = 2;
    int lookups;
#ifndef GX_LEAN_RELEASE
    expected = 2;
#else
    expected = 1;
#endif
    probe_env_reset();
    memset(&drawingEnv, 0, sizeof(drawingEnv));
    env = Drawing_Env();
    assert(env == &drawingEnv && env->ready == 1);
    assert(probeEnvLookups == expected);
    assert(env->targetTrace == 0);
#ifndef GX_LEAN_RELEASE
    assert(env->splitSet == 0 && env->splitFrame == 0);
#endif
    lookups = probeEnvLookups;
    probe_env_set("GX_DRAW_TARGET_TRACE", "");
    probe_env_set("GX_T_DRAW_TARGET_SPLIT_FRAME", "1");
    assert(Drawing_Env() == env && probeEnvLookups == lookups);
    assert(env->targetTrace == 0);
#ifndef GX_LEAN_RELEASE
    assert(env->splitSet == 0 && env->splitFrame == 0);
#endif

    probe_env_reset();
    memset(&drawingEnv, 0, sizeof(drawingEnv));
    probe_env_set("GX_DRAW_TARGET_TRACE", "");
    probe_env_set("GX_T_DRAW_TARGET_SPLIT_FRAME", "  +42xyz");
    env = Drawing_Env();
    assert(env->targetTrace == 1);
    assert(probeEnvLookups == expected);
#ifndef GX_LEAN_RELEASE
    assert(env->splitSet == 1 && env->splitFrame == 42u);
#endif

    probe_env_reset();
    memset(&drawingEnv, 0, sizeof(drawingEnv));
    probe_env_set("GX_T_DRAW_TARGET_SPLIT_FRAME", "abc");
    env = Drawing_Env();
#ifndef GX_LEAN_RELEASE
    assert(env->splitSet == 1 && env->splitFrame == 0u);
#endif

    probe_env_reset();
    memset(&drawingEnv, 0, sizeof(drawingEnv));
    probe_env_set("GX_T_DRAW_TARGET_SPLIT_FRAME", "");
    env = Drawing_Env();
#ifndef GX_LEAN_RELEASE
    assert(env->splitSet == 0 && env->splitFrame == 0);
#endif

    probe_env_reset();
    memset(&drawingEnv, 0, sizeof(drawingEnv));
    probe_env_set("GX_T_DRAW_TARGET_SPLIT_FRAME",
        "18446744073709551616");
    env = Drawing_Env();
#ifndef GX_LEAN_RELEASE
    assert(env->splitSet == 1 && env->splitFrame == (gX_U64)-1);
#endif
    puts("DRAWING_ENV: PASS");
    return 0;
}
'''
        for defines in ((), ("-DGX_LEAN_RELEASE",)):
            self.assertIn("DRAWING_ENV: PASS", self._probe(probe, defines))

    def test_frame_time_env_cache_source(self):
        helper = self._slice(
            self.wrappers, "typedef struct FrameTimeEnv",
            "gX_F64 gX_FrameTime_Get")
        self._assert_no_pointers(self._slice(
            helper, "typedef struct FrameTimeEnv", "} FrameTimeEnv;"))
        self.assertIn('getenv("GX_FIXED_DT")', helper)
        self.assertIn("static FrameTimeEnv frameTimeEnv;", self.wrappers)
        getter = self._slice(self.wrappers, "gX_F64 gX_FrameTime_Get",
                             "gX_I0 gX_MasterVolume_Set")
        self.assertIn("FrameTime_FixedDt()", getter)
        self.assertNotIn("getenv(", getter)
        self.assertNotIn("strtod(", getter)
        self.assertIn("gx_frameTimeSimulationActive", getter)

    def test_frame_time_env_cache_native(self):
        source = self._slice(
            self.wrappers, "static gX_I1 gx_frameTimeSimulationActive = 0;",
            "gX_I0 gX_MasterVolume_Set")
        probe = ENV_PROBE_HEADER + r'''
static gX_F64 probeBackendFrameTime = 1.25;
gX_F64 GetFrameTime(void)
{
    return probeBackendFrameTime;
}
''' + source + r'''
static void reset_frame_time(void)
{
    probe_env_reset();
    memset(&frameTimeEnv, 0, sizeof(frameTimeEnv));
    gx_frameTimeSimulationActive = 0;
    gx_frameTimeSimulation = 0.0;
}
int main(void)
{
    gX_F64 value;
    reset_frame_time();
    probeBackendFrameTime = 1.25;
    assert(gX_FrameTime_Get() == 1.25);
    assert(probeEnvLookups == 1);
    probe_env_set("GX_FIXED_DT", "0.5");
    assert(gX_FrameTime_Get() == 1.25);
    assert(probeEnvLookups == 1);

    reset_frame_time();
    probe_env_set("GX_FIXED_DT", "0.25");
    gX_FrameTime_SetSimulationOverride(0.05);
    assert(gX_FrameTime_Get() == 0.05);
    assert(probeEnvLookups == 0);
    gX_FrameTime_ClearSimulationOverride();
    assert(gX_FrameTime_Get() == 0.25);
    assert(probeEnvLookups == 1);
    gX_FrameTime_SetSimulationOverride(0.1);
    assert(gX_FrameTime_Get() == 0.1);
    assert(probeEnvLookups == 1);
    gX_FrameTime_ClearSimulationOverride();
    assert(gX_FrameTime_Get() == 0.25);

    reset_frame_time();
    probe_env_set("GX_FIXED_DT", "0.0166666667");
    value = gX_FrameTime_Get();
    assert(value > 0.0166666 && value < 0.0166667);
    assert(probeEnvLookups == 1);
    probe_env_set("GX_FIXED_DT", "0.5");
    assert(gX_FrameTime_Get() == value);
    assert(probeEnvLookups == 1);

    reset_frame_time();
    probe_env_set("GX_FIXED_DT", "  +0.25xyz");
    assert(gX_FrameTime_Get() == 0.25);

    reset_frame_time();
    probe_env_set("GX_FIXED_DT", "abc");
    assert(gX_FrameTime_Get() == 1.25);

    reset_frame_time();
    probe_env_set("GX_FIXED_DT", "0");
    assert(gX_FrameTime_Get() == 1.25);

    reset_frame_time();
    probe_env_set("GX_FIXED_DT", "-1");
    assert(gX_FrameTime_Get() == 1.25);

    reset_frame_time();
    probe_env_set("GX_FIXED_DT", "");
    assert(gX_FrameTime_Get() == 1.25);

    reset_frame_time();
    probe_env_set("GX_FIXED_DT", "nan");
    assert(gX_FrameTime_Get() == 1.25);

    reset_frame_time();
    probe_env_set("GX_FIXED_DT", "inf");
    value = gX_FrameTime_Get();
    assert(value > 1.0e300);
    puts("FRAME_TIME_ENV: PASS");
    return 0;
}
'''
        for defines in ((), ("-DGX_LEAN_RELEASE",)):
            self.assertIn("FRAME_TIME_ENV: PASS", self._probe(probe, defines))

    def test_oracle_gpu_env_cache_source_and_native(self):
        helper = self._slice(
            self.oracle, "typedef struct OracleGPUEnv",
            "static gX_U64 gX_OracleGPU_HashData")
        self._assert_no_pointers(self._slice(
            helper, "typedef struct OracleGPUEnv", "} OracleGPUEnv;"))
        self.assertIn('getenv("GX_T_ORACLE_GPU")', helper)
        self.assertIn("static OracleGPUEnv oracleGpuEnv;", self.oracle)
        hook = self._slice(self.oracle, "static gX_I1 gX_OracleGPU_HookOn",
                           "static gX_U64 gX_OracleGPU_HashData")
        self.assertIn("OracleGPU_Env()->hookOn", hook)
        self.assertNotIn("getenv(", hook)
        source = self._slice(self.oracle, "typedef struct OracleGPUEnv",
                             "static gX_U64 gX_OracleGPU_HashData")
        probe = ENV_PROBE_HEADER + source + r'''
static void check_value(const char *value, int expected)
{
    probe_env_reset();
    memset(&oracleGpuEnv, 0, sizeof(oracleGpuEnv));
    if (value) probe_env_set("GX_T_ORACLE_GPU", value);
    assert(gX_OracleGPU_HookOn() == expected);
    assert(probeEnvLookups == 1);
    probe_env_set("GX_T_ORACLE_GPU", expected ? "0" : "1");
    assert(gX_OracleGPU_HookOn() == expected);
    assert(probeEnvLookups == 1);
}
int main(void)
{
    check_value(NULL, 0);
    check_value("", 1);
    check_value("0", 0);
    check_value("00", 0);
    check_value("1", 1);
    check_value("x", 1);
    puts("ORACLE_GPU_ENV: PASS");
    return 0;
}
'''
        for defines in ((), ("-DGX_LEAN_RELEASE",)):
            self.assertIn("ORACLE_GPU_ENV: PASS", self._probe(probe, defines))

    def test_shader_reload_env_cache_source_and_native(self):
        self.assertIn("#define GX_SHADER_COMPILER_WATCH_PATH 256",
                      self.compiler)
        helper = self._slice(
            self.compiler, "typedef struct ShaderReloadEnv",
            "static gX_I1 gX_Shader_Compiler_ForceReload(")
        self._assert_no_pointers(self._slice(
            helper, "typedef struct ShaderReloadEnv", "} ShaderReloadEnv;"))
        self.assertIn('getenv("GX_T_SHADER_FORCE_RELOAD")', helper)
        self.assertIn("gX_I8 hook[GX_SHADER_COMPILER_WATCH_PATH];", helper)
        self.assertIn("static ShaderReloadEnv shaderReloadEnv;", self.compiler)
        body = self._slice(self.compiler, "static gX_I1 gX_Shader_Compiler_ForceReload(",
                           "gX_I1 gX_Shader_Compiler_CheckReload")
        self.assertLess(body.index("if (env->forced) return 0;"),
                        body.index("gX_Shader_Compiler_ReloadHook()"))
        self.assertNotIn("getenv(", body)
        source = self._slice(
            self.compiler, "typedef struct ShaderReloadEnv",
            "gX_I1 gX_Shader_Compiler_CheckReload")
        probe = ENV_PROBE_HEADER + r'''
#define GX_SHADER_COMPILER_WATCH_PATH 256
''' + source + r'''
static void reset_reload(const char *hook)
{
    probe_env_reset();
    memset(&shaderReloadEnv, 0, sizeof(shaderReloadEnv));
    if (hook) probe_env_set("GX_T_SHADER_FORCE_RELOAD", hook);
}
static void fill_hook(char *out, size_t length, char value)
{
    memset(out, value, length);
    out[length] = '\0';
}
int main(void)
{
    char path[300];
    char hook[300];
    char other[300];
    size_t lengths[3] = {128, 255, 256};
    reset_reload(NULL);
    assert(gX_Shader_Compiler_ForceReload((const gX_I8 *)"standard.frag") == 0);
    assert(probeEnvLookups == 1);
    assert(gX_Shader_Compiler_ForceReload((const gX_I8 *)"standard.frag") == 0);
    assert(probeEnvLookups == 1);
    assert(gX_Shader_Compiler_ForceReload(NULL) == 0);
    assert(probeEnvLookups == 1);

    reset_reload("");
    assert(gX_Shader_Compiler_ForceReload((const gX_I8 *)"standard.frag") == 0);
    assert(probeEnvLookups == 1);

    reset_reload("missing.frag");
    assert(gX_Shader_Compiler_ForceReload(
        (const gX_I8 *)"shaders/standard.frag") == 0);
    assert(probeEnvLookups == 1);
    assert(gX_Shader_Compiler_ForceReload(NULL) == 0);
    assert(gX_Shader_Compiler_ForceReload("") == 0);
    assert(gX_Shader_Compiler_ForceReload(
        (const gX_I8 *)"shaders/standard.frag") == 0);
    assert(probeEnvLookups == 1);

    reset_reload("standard.frag");
    assert(gX_Shader_Compiler_ForceReload(NULL) == 0);
    assert(gX_Shader_Compiler_ForceReload("") == 0);
    assert(gX_Shader_Compiler_ForceReload(
        (const gX_I8 *)"shaders/standard.frag") == 1);
    assert(probeEnvLookups == 1);
    assert(gX_Shader_Compiler_ForceReload(
        (const gX_I8 *)"shaders/standard.frag") == 0);
    assert(probeEnvLookups == 1);

    fill_hook(hook, 127, 'a');
    fill_hook(other, 127, 'b');
    reset_reload(hook);
    assert(gX_Shader_Compiler_ForceReload(
        (const gX_I8 *)"shaders/none.frag") == 0);
    assert(probeEnvLookups == 1);
    probe_env_set("GX_T_SHADER_FORCE_RELOAD", other);
    assert(gX_Shader_Compiler_ForceReload((const gX_I8 *)hook) == 1);
    assert(probeEnvLookups == 1);
    assert(gX_Shader_Compiler_ForceReload((const gX_I8 *)hook) == 0);
    assert(probeEnvLookups == 1);

    for (int i = 0; i < 3; i++)
    {
        size_t length = lengths[i];
        fill_hook(hook, length, 'a');
        fill_hook(other, length, 'b');
        snprintf(path, sizeof(path), "%s", hook);
        reset_reload(hook);
        assert(gX_Shader_Compiler_ForceReload(
            (const gX_I8 *)"shaders/none.frag") == 0);
        assert(probeEnvLookups == 1);
        probe_env_set("GX_T_SHADER_FORCE_RELOAD", other);
        assert(gX_Shader_Compiler_ForceReload(
            (const gX_I8 *)"shaders/none.frag") == 0);
        assert(probeEnvLookups == 1);
        if (length < 256)
            assert(gX_Shader_Compiler_ForceReload(
                (const gX_I8 *)path) == 1);
        else
            assert(gX_Shader_Compiler_ForceReload(
                (const gX_I8 *)path) == 0);
        assert(probeEnvLookups == 1);
        assert(gX_Shader_Compiler_ForceReload(
            (const gX_I8 *)path) == 0);
        assert(probeEnvLookups == 1);
    }
    puts("SHADER_RELOAD_ENV: PASS");
    return 0;
}
'''
        for defines in ((), ("-DGX_LEAN_RELEASE",)):
            self.assertIn("SHADER_RELOAD_ENV: PASS", self._probe(probe, defines))

    def test_glb_loader_env_cache_source_and_native(self):
        helper = self._slice(
            self.glb, "typedef struct GlbLoaderEnv",
            "gX_I0 gX_RendererGFX_GLB_UpdateModelLights")
        self._assert_no_pointers(self._slice(
            helper, "typedef struct GlbLoaderEnv", "} GlbLoaderEnv;"))
        self.assertIn('getenv("GX_GLB_TRS_TRACE")', helper)
        self.assertIn("static GlbLoaderEnv glbLoaderEnv;", self.glb)
        update = self._slice(
            self.glb, "gX_I0 gX_RendererGFX_GLB_UpdateModelLights",
            "static gX_I1 glb_light_suppressed")
        self.assertIn("GlbLoader_Env()->trsTrace", update)
        self.assertNotIn("getenv(", update)
        self.assertEqual(self.glb.count('getenv("GX_GLB_TRS_TRACE")'), 1)
        start = self.glb.index("typedef struct GlbLoaderEnv")
        guard = self.glb.rfind("#ifndef GX_LEAN_RELEASE", 0, start)
        self.assertGreaterEqual(guard, 0)
        guard_end = self.glb.index("#endif", start) + len("#endif")
        guard_source = self.glb[guard:guard_end]
        self.assertIn("typedef struct GlbLoaderEnv", guard_source)
        self.assertNotIn("GlbLoaderEnv",
                         self._preprocess(guard_source,
                                          ("-DGX_LEAN_RELEASE",)))
        self.assertIn("GlbLoaderEnv", self._preprocess(guard_source))
        source = self._slice(self.glb, "typedef struct GlbLoaderEnv",
                             "gX_I0 gX_RendererGFX_GLB_UpdateModelLights")
        probe = ENV_PROBE_HEADER + r'''
#ifndef GX_LEAN_RELEASE
''' + source + r'''
static void check_value(const char *value, int expected)
{
    probe_env_reset();
    memset(&glbLoaderEnv, 0, sizeof(glbLoaderEnv));
    if (value) probe_env_set("GX_GLB_TRS_TRACE", value);
    assert(GlbLoader_Env()->trsTrace == expected);
    assert(probeEnvLookups == 1);
    probe_env_set("GX_GLB_TRS_TRACE", expected ? "0" : "1");
    assert(GlbLoader_Env()->trsTrace == expected);
    assert(probeEnvLookups == 1);
}
#endif
int main(void)
{
#ifndef GX_LEAN_RELEASE
    check_value(NULL, 0);
    check_value("", 0);
    check_value("0", 0);
    check_value("0x", 0);
    check_value("1", 1);
    check_value("x", 1);
#else
    probe_env_reset();
    probe_env_set("GX_GLB_TRS_TRACE", "1");
    assert(probeEnvLookups == 0);
#endif
    puts("GLB_LOADER_ENV: PASS");
    return 0;
}
'''
        for defines in ((), ("-DGX_LEAN_RELEASE",)):
            self.assertIn("GLB_LOADER_ENV: PASS", self._probe(probe, defines))

    def _draw_env_source(self):
        begin = self.draw.index("typedef struct DrawEnv")
        glass = self.draw.index("typedef struct GlassDebugEnv")
        end = self.draw.rfind("#ifndef GX_LEAN_RELEASE", begin, glass)
        return self.draw[begin:end]

    def test_draw_env_cache_source(self):
        helper = self._draw_env_source()
        self._assert_no_pointers(self._slice(
            helper, "typedef struct DrawEnv", "} DrawEnv;"))
        self.assertIn("static DrawEnv drawEnv;", self.draw)
        self.assertIn("#if !defined(GX_GLES)\n    gX_I1 planarDepthStats;",
                      helper)
        self.assertIn("#if !defined(GX_GLES)\n    env->planarDepthStats",
                      helper)
        for token in (
                "GX_T_SHADOW_ADMIT_TRACE", "GX_T_PLANAR_DEPTH_STATS",
                "GX_T_REFLECTION_CAPTURE_TRACE", "GX_PLANAR_MAX",
                "GX_T_CUBEMAP_SKIP_FROM", "GX_DYNAMIC_ORIGIN_TRACE",
                "GX_T_SSR_MAP_STATS", "GX_T_SSR_MARCH_TRACE", "GX_T_DEFER",
                "GX_T_BLEND_INHERIT", "GX_T_BLEND_TRACE",
                "GX_T_PLANAR_CAPTURE_TRACE", "GX_T_CUBEMAP_REUSE_TRACE",
                "GX_DEPTH_PRECISION_PROBE", "GX_T_DRAW_PROGRAM_TRACE",
                "GX_T_SSR_MAP_POISON_REJECT_FRAME",
                "GX_T_SSR_MARCH_SETUP_ERROR_FRAME",
                "GX_T_SSR_MARCH_PENDING_ERROR_FRAME"):
            self.assertIn(f'getenv("{token}")', helper)
        plan = self._slice(self.draw, "gX_I1 gX_RendererGFX_Planar_GetCapture",
                           "gX_I0 gX_RendererGFX_Draw_Reflections")
        self.assertIn("Draw_Env()->planarCaptureTrace", plan)
        self.assertNotIn('getenv("GX_T_PLANAR_CAPTURE_TRACE")', plan)
        refl = self._slice(self.draw, "gX_I0 gX_RendererGFX_Draw_Reflections",
                           "gX_I0 gX_RendererGFX_Draw_Sky")
        for token in ("GX_T_REFLECTION_CAPTURE_TRACE", "GX_PLANAR_MAX",
                      "GX_T_CUBEMAP_SKIP_FROM", "GX_T_CUBEMAP_REUSE_TRACE",
                      "GX_DYNAMIC_ORIGIN_TRACE"):
            self.assertNotIn(f'getenv("{token}")', refl)
        self.assertIn("const DrawEnv *env = Draw_Env();", refl)
        self.assertIn("env->cubemapSkipSet", refl)
        self.assertIn("maindata.frameCount >= env->cubemapSkipFrame", refl)
        opaque = self._slice(self.draw, "gX_I0 gX_RendererGFX_Draw_Opaque",
                             "gX_I0 gX_RendererGFX_Draw_Water")
        self.assertNotIn('getenv("GX_DEPTH_PRECISION_PROBE")', opaque)
        self.assertNotIn('getenv("GX_T_DRAW_PROGRAM_TRACE")', opaque)
        ssr = self._slice(self.draw, "gX_I0 gX_RendererGFX_Draw_SSR",
                          "gX_I0 gX_RendererGFX_Draw_Transparent")
        self.assertNotIn('getenv("GX_T_DEFER")', ssr)
        self.assertNotIn('getenv("GX_T_SSR_MARCH_TRACE")', ssr)
        shadow = self._slice(self.draw,
                             "gX_I0 gX_RendererGFX_Shadow_TraceAdmission",
                             "gX_I32 gX_RendererGFX_Planar_IndexForModel")
        self.assertIn("Draw_Env()->shadowAdmitTrace", shadow)
        stats = self._slice(self.draw, "static gX_I0 gfx_planar_depth_stats",
                            "gX_I0 gX_RendererGFX_Draw_Reflections")
        self.assertNotIn('getenv("GX_T_PLANAR_DEPTH_STATS")', stats)
        ssrmap = self._slice(self.draw,
                             "gX_I0 gX_RendererGFX_SSR_DumpMapStats",
                             "gX_I0 gX_RendererGFX_Planar_DrawOwner")
        self.assertNotIn('getenv("GX_T_SSR_MAP_STATS")', ssrmap)

    def test_draw_env_cache_native(self):
        source = self._draw_env_source()
        probe = ENV_PROBE_HEADER + "#define GFX_PLANAR_MAX 6\n" + source + r'''
int main(void)
{
    const DrawEnv *env;
    int expected = 9;
    int lookups;
#ifndef GX_LEAN_RELEASE
    expected += 9;
#endif
#ifdef GX_GLES
    expected -= 1;
#endif
    probe_env_reset();
    memset(&drawEnv, 0, sizeof(drawEnv));
    env = Draw_Env();
    assert(env == &drawEnv && env->ready == 1);
    assert(probeEnvLookups == expected);
    assert(env->shadowAdmitTrace == 0);
#if !defined(GX_GLES)
    assert(env->planarDepthStats == 0);
#endif
    assert(env->reflectionCaptureTrace == 0 && env->planarMax == 6);
    assert(env->cubemapSkipSet == 0 && env->cubemapSkipFrame == 0);
    assert(env->dynamicOriginTrace == 0 && env->ssrMapStats == 0);
    assert(env->ssrMarchTrace == 0 && env->ssrDeferSet == 0);
    assert(env->ssrDefer == 0);
#ifndef GX_LEAN_RELEASE
    assert(env->blendInherit == 0 && env->blendTrace == 0);
    assert(env->planarCaptureTrace == 0 && env->cubemapReuseTrace == 0);
    assert(env->depthPrecisionProbe == 0 && env->drawProgramTrace == 0);
    assert(env->ssrMapPoisonRejectSet == 0
        && env->ssrMapPoisonRejectAt == 0);
    assert(env->ssrMarchSetupErrorSet == 0
        && env->ssrMarchSetupErrorAt == 0);
    assert(env->ssrMarchPendingErrorSet == 0
        && env->ssrMarchPendingErrorAt == 0);
#endif
    lookups = probeEnvLookups;
    probe_env_set("GX_T_SHADOW_ADMIT_TRACE", "1");
    probe_env_set("GX_PLANAR_MAX", "3");
    assert(Draw_Env() == env && probeEnvLookups == lookups);
    assert(env->shadowAdmitTrace == 0 && env->planarMax == 6);

    probe_env_reset();
    memset(&drawEnv, 0, sizeof(drawEnv));
    probe_env_set("GX_T_SHADOW_ADMIT_TRACE", "");
    probe_env_set("GX_T_PLANAR_DEPTH_STATS", "1");
    probe_env_set("GX_T_REFLECTION_CAPTURE_TRACE", "");
    probe_env_set("GX_PLANAR_MAX", "3");
    probe_env_set("GX_T_CUBEMAP_SKIP_FROM", "  +42xyz");
    probe_env_set("GX_DYNAMIC_ORIGIN_TRACE", "");
    probe_env_set("GX_T_SSR_MAP_STATS", "1");
    probe_env_set("GX_T_SSR_MARCH_TRACE", "");
    probe_env_set("GX_T_DEFER", "2");
#ifndef GX_LEAN_RELEASE
    probe_env_set("GX_T_BLEND_INHERIT", "1x");
    probe_env_set("GX_T_BLEND_TRACE", "1x");
    probe_env_set("GX_T_PLANAR_CAPTURE_TRACE", "");
    probe_env_set("GX_T_CUBEMAP_REUSE_TRACE", "1");
    probe_env_set("GX_DEPTH_PRECISION_PROBE", "1x");
    probe_env_set("GX_T_DRAW_PROGRAM_TRACE", "");
    probe_env_set("GX_T_SSR_MAP_POISON_REJECT_FRAME", "42");
    probe_env_set("GX_T_SSR_MARCH_SETUP_ERROR_FRAME", "43");
    probe_env_set("GX_T_SSR_MARCH_PENDING_ERROR_FRAME", "44");
#endif
    env = Draw_Env();
    assert(probeEnvLookups == expected);
    assert(env->shadowAdmitTrace == 1);
#if !defined(GX_GLES)
    assert(env->planarDepthStats == 1);
#endif
    assert(env->reflectionCaptureTrace == 1 && env->planarMax == 3);
    assert(env->cubemapSkipSet == 1 && env->cubemapSkipFrame == 42u);
    assert(env->dynamicOriginTrace == 1 && env->ssrMapStats == 1);
    assert(env->ssrMarchTrace == 1 && env->ssrDeferSet == 1);
    assert(env->ssrDefer == 2);
#ifndef GX_LEAN_RELEASE
    assert(env->blendInherit == 1 && env->blendTrace == 1);
    assert(env->planarCaptureTrace == 1 && env->cubemapReuseTrace == 1);
    assert(env->depthPrecisionProbe == 1 && env->drawProgramTrace == 1);
    assert(env->ssrMapPoisonRejectSet == 1
        && env->ssrMapPoisonRejectAt == 42u);
    assert(env->ssrMarchSetupErrorSet == 1
        && env->ssrMarchSetupErrorAt == 43u);
    assert(env->ssrMarchPendingErrorSet == 1
        && env->ssrMarchPendingErrorAt == 44u);
#endif
    lookups = probeEnvLookups;
    probe_env_set("GX_T_SHADOW_ADMIT_TRACE", (const char *)0);
    probe_env_set("GX_PLANAR_MAX", "0");
    probe_env_set("GX_T_SSR_MARCH_TRACE", (const char *)0);
    assert(Draw_Env() == env && probeEnvLookups == lookups);
    assert(env->shadowAdmitTrace == 1 && env->planarMax == 3);
    assert(env->ssrMarchTrace == 1);

    probe_env_reset();
    memset(&drawEnv, 0, sizeof(drawEnv));
    probe_env_set("GX_T_BLEND_INHERIT", "0");
    probe_env_set("GX_T_BLEND_TRACE", "0");
    env = Draw_Env();
#ifndef GX_LEAN_RELEASE
    assert(env->blendInherit == 0 && env->blendTrace == 0);
#endif

    probe_env_reset();
    memset(&drawEnv, 0, sizeof(drawEnv));
    probe_env_set("GX_PLANAR_MAX", "0");
    probe_env_set("GX_T_CUBEMAP_SKIP_FROM", "");
    probe_env_set("GX_T_DEFER", "");
    env = Draw_Env();
    assert(env->planarMax == 6);
    assert(env->cubemapSkipSet == 0 && env->cubemapSkipFrame == 0);
    assert(env->ssrDeferSet == 0 && env->ssrDefer == 0);

    probe_env_reset();
    memset(&drawEnv, 0, sizeof(drawEnv));
    probe_env_set("GX_PLANAR_MAX", "7");
    probe_env_set("GX_T_CUBEMAP_SKIP_FROM", "abc");
    probe_env_set("GX_T_DEFER", "abc");
    env = Draw_Env();
    assert(env->planarMax == 6);
    assert(env->cubemapSkipSet == 1 && env->cubemapSkipFrame == 0);
    assert(env->ssrDeferSet == 1 && env->ssrDefer == 0);
    puts("DRAW_ENV: PASS");
    return 0;
}
'''
        for defines in ((), ("-DGX_LEAN_RELEASE",), ("-DGX_GLES",),
                        ("-DGX_LEAN_RELEASE", "-DGX_GLES")):
            self.assertIn("DRAW_ENV: PASS", self._probe(probe, defines))

    def test_glass_debug_env_cache_source_and_native(self):
        self.assertIn("gX_I1 gX_RendererGFX_GlassRecordAdmitted(gX_I0);",
                      self.debug_vis)
        self.assertNotIn("getenv(", self.debug_vis)
        self.assertNotIn("static inline gX_I1 gX_RendererGFX_GlassRecordAdmitted",
                         self.debug_vis)
        start = self.draw.rindex(
            "#ifndef GX_LEAN_RELEASE", 0,
            self.draw.index("typedef struct GlassDebugEnv"))
        end = self.draw.index("static gX_RendererGFX *g_cubemap_gfx", start)
        func = self.draw[start:end]
        self.assertIn('getenv("GX_T_GLASS_DEBUG")', func)
        self.assertIn("typedef struct GlassDebugEnv", func)
        self.assertIn("} GlassDebugEnv;", func)
        self._assert_no_pointers(self._slice(
            func, "typedef struct GlassDebugEnv", "} GlassDebugEnv;"))
        self.assertIn("static GlassDebugEnv glassDebugEnv;", func)
        self.assertIn("gX_I1 gX_RendererGFX_GlassRecordAdmitted(gX_I0)", func)
        self.assertEqual(self.draw.count('getenv("GX_T_GLASS_DEBUG")'), 1)
        self.assertIn("gX_RendererGFX_GlassRecordAdmitted()", self.model)
        self.assertNotIn("GX_T_GLASS_DEBUG", self.model)
        self.assertNotIn("gfx_glass_debug_enabled", self.model)
        probe = ENV_PROBE_HEADER + func + r'''
int main(void)
{
#ifndef GX_LEAN_RELEASE
    int lookups;
    probe_env_reset();
    memset(&glassDebugEnv, 0, sizeof(glassDebugEnv));
    probe_env_set("GX_T_GLASS_DEBUG", "1x");
    assert(gX_RendererGFX_GlassRecordAdmitted() == 1);
    assert(probeEnvLookups == 1);
    lookups = probeEnvLookups;
    probe_env_set("GX_T_GLASS_DEBUG", "0");
    assert(gX_RendererGFX_GlassRecordAdmitted() == 1);
    assert(probeEnvLookups == lookups);

    probe_env_reset();
    memset(&glassDebugEnv, 0, sizeof(glassDebugEnv));
    probe_env_set("GX_T_GLASS_DEBUG", "0");
    assert(gX_RendererGFX_GlassRecordAdmitted() == 0);
    assert(probeEnvLookups == 1);

    probe_env_reset();
    memset(&glassDebugEnv, 0, sizeof(glassDebugEnv));
    probe_env_set("GX_T_GLASS_DEBUG", "");
    assert(gX_RendererGFX_GlassRecordAdmitted() == 0);
    assert(probeEnvLookups == 1);

    probe_env_reset();
    memset(&glassDebugEnv, 0, sizeof(glassDebugEnv));
    probe_env_set("GX_T_GLASS_DEBUG", (const char *)0);
    assert(gX_RendererGFX_GlassRecordAdmitted() == 0);
    assert(probeEnvLookups == 1);
#else
    probe_env_reset();
    probe_env_set("GX_T_GLASS_DEBUG", "1");
    assert(gX_RendererGFX_GlassRecordAdmitted() == 0);
    assert(probeEnvLookups == 0);
#endif
    puts("GLASS_ENV: PASS");
    return 0;
}
'''
        for defines in ((), ("-DGX_LEAN_RELEASE",)):
            self.assertIn("GLASS_ENV: PASS", self._probe(probe, defines))

    def test_renderer_env_cache_source_and_native(self):
        helper = self._slice(
            self.renderer, "typedef struct RendererEnv",
            "#define RENDERER_MODULE_HEAP_INIT")
        self._assert_no_pointers(self._slice(
            helper, "typedef struct RendererEnv", "} RendererEnv;"))
        for token in ("GX_GFX_RAYMARCH_VIEW", "GX_GFX_RAYMARCH_COMPOSITE",
                      "GX_GFX_RAYMARCH_DEPTH", "GX_RAYMARCH_DEPTH_TEST",
                      "GX_PP_VIEW"):
            self.assertIn(f'getenv("{token}")', helper)
        self.assertIn("static RendererEnv rendererEnv;", self.renderer)
        update = self._slice(self.renderer, "gX_I0 gX_Renderer_Update",
                             "gX_I0 gX_Renderer_RaymarchDepth_Set")
        self.assertIn("const RendererEnv *env = Renderer_Env();", update)
        self.assertIn("env->raymarchDepth && maindata.masterIndexSwitched",
                      update)
        self.assertIn("env->ppView && renderer.ppLoaded", update)
        for token in ("GX_GFX_RAYMARCH_VIEW", "GX_GFX_RAYMARCH_COMPOSITE",
                      "GX_GFX_RAYMARCH_DEPTH", "GX_RAYMARCH_DEPTH_TEST",
                      "GX_PP_VIEW"):
            self.assertNotIn(f'getenv("{token}")', update)
        source = self._slice(
            self.renderer, "typedef struct RendererEnv",
            "#define RENDERER_MODULE_HEAP_INIT")
        probe = ENV_PROBE_HEADER + source + r'''
int main(void)
{
    const RendererEnv *env;
    int lookups;
    probe_env_reset();
    memset(&rendererEnv, 0, sizeof(rendererEnv));
    env = Renderer_Env();
    assert(env == &rendererEnv && env->ready == 1);
    assert(probeEnvLookups == 5);
    assert(env->raymarchView == 0 && env->raymarchComposite == 0);
    assert(env->raymarchDepth == 0 && env->raymarchDepthTest == 0);
    assert(env->ppView == 0);
    lookups = probeEnvLookups;
    probe_env_set("GX_GFX_RAYMARCH_VIEW", "1");
    probe_env_set("GX_PP_VIEW", "1");
    assert(Renderer_Env() == env && probeEnvLookups == lookups);
    assert(env->raymarchView == 0 && env->ppView == 0);

    probe_env_reset();
    memset(&rendererEnv, 0, sizeof(rendererEnv));
    probe_env_set("GX_GFX_RAYMARCH_VIEW", "1x");
    probe_env_set("GX_GFX_RAYMARCH_COMPOSITE", "2");
    probe_env_set("GX_GFX_RAYMARCH_DEPTH", "1");
    probe_env_set("GX_RAYMARCH_DEPTH_TEST", "");
    probe_env_set("GX_PP_VIEW", "1x");
    env = Renderer_Env();
    assert(env->raymarchView == 1 && env->raymarchComposite == 2);
    assert(env->raymarchDepth == 1 && env->raymarchDepthTest == 1);
    assert(env->ppView == 1);
    assert(probeEnvLookups == 5);

    probe_env_reset();
    memset(&rendererEnv, 0, sizeof(rendererEnv));
    probe_env_set("GX_GFX_RAYMARCH_VIEW", "0");
    probe_env_set("GX_GFX_RAYMARCH_COMPOSITE", "1x");
    probe_env_set("GX_GFX_RAYMARCH_DEPTH", "2x");
    probe_env_set("GX_PP_VIEW", "0");
    env = Renderer_Env();
    assert(env->raymarchView == 0 && env->raymarchComposite == 1);
    assert(env->raymarchDepth == 2 && env->raymarchDepthTest == 0);
    assert(env->ppView == 0);

    probe_env_reset();
    memset(&rendererEnv, 0, sizeof(rendererEnv));
    probe_env_set("GX_GFX_RAYMARCH_COMPOSITE", "3");
    probe_env_set("GX_GFX_RAYMARCH_DEPTH", "3");
    probe_env_set("GX_PP_VIEW", "2");
    env = Renderer_Env();
    assert(env->raymarchComposite == 0 && env->raymarchDepth == 0);
    assert(env->ppView == 0);
    puts("RENDERER_ENV: PASS");
    return 0;
}
'''
        for defines in ((), ("-DGX_LEAN_RELEASE",)):
            self.assertIn("RENDERER_ENV: PASS", self._probe(probe, defines))

    def test_debug_env_cache_source_and_native(self):
        helper = self._slice(
            self.debug, "typedef struct DebugEnv",
            "#if defined(_WIN32)")
        self._assert_no_pointers(self._slice(
            helper, "typedef struct DebugEnv", "} DebugEnv;"))
        for token in ("GX_DEBUG_WATCH_TEST", "GX_LOG_TEST_REPEAT",
                      "GX_LOG_TEST_EVENT", "GX_DEBUG_ASSERT_TEST"):
            self.assertIn(f'getenv("{token}")', helper)
        self.assertIn("static DebugEnv debugEnv;", self.debug)
        update = self.debug[self.debug.index("gX_I0 gX_Debug_Update"):]
        self.assertIn("const DebugEnv *env = Debug_Env();", update)
        self.assertIn("if (!repeatDone && env->repeatSet", update)
        self.assertIn("if (!eventDone && env->eventTest", update)
        self.assertIn("if (!assertTestDone && env->assertSet", update)
        for token in ("GX_DEBUG_WATCH_TEST", "GX_LOG_TEST_REPEAT",
                      "GX_LOG_TEST_EVENT", "GX_DEBUG_ASSERT_TEST"):
            self.assertNotIn(f'getenv("{token}")', update)
        self.assertIn('getenv("GX_DEBUG_WATCH_TEST_THRESHOLD")', update)
        source = self._slice(
            self.debug, "typedef struct DebugEnv",
            "#if defined(_WIN32)")
        probe = ENV_PROBE_HEADER + "typedef int64_t gX_I64;\n" + source + r'''
int main(void)
{
    const DebugEnv *env;
    int expected = 4;
    int lookups;
#ifndef GX_LEAN_RELEASE
    expected = 4;
#else
    expected = 3;
#endif
    probe_env_reset();
    memset(&debugEnv, 0, sizeof(debugEnv));
    env = Debug_Env();
    assert(env == &debugEnv && env->ready == 1);
    assert(probeEnvLookups == expected);
    assert(env->watchTest == 0 && env->repeatSet == 0);
    assert(env->repeatCount == 0 && env->assertSet == 0);
    assert(env->assertFrame == 0);
#ifndef GX_LEAN_RELEASE
    assert(env->eventTest == 0);
#endif
    lookups = probeEnvLookups;
    probe_env_set("GX_DEBUG_WATCH_TEST", "1");
    probe_env_set("GX_LOG_TEST_REPEAT", "3");
    assert(Debug_Env() == env && probeEnvLookups == lookups);
    assert(env->watchTest == 0 && env->repeatSet == 0);

    probe_env_reset();
    memset(&debugEnv, 0, sizeof(debugEnv));
    probe_env_set("GX_DEBUG_WATCH_TEST", "1x");
    probe_env_set("GX_LOG_TEST_REPEAT", "3");
    probe_env_set("GX_LOG_TEST_EVENT", "1");
    probe_env_set("GX_DEBUG_ASSERT_TEST", "  +42xyz");
    env = Debug_Env();
    assert(probeEnvLookups == expected);
    assert(env->watchTest == 1 && env->repeatSet == 1);
    assert(env->repeatCount == 3 && env->assertSet == 1);
    assert(env->assertFrame == 42);
#ifndef GX_LEAN_RELEASE
    assert(env->eventTest == 1);
#endif

    probe_env_reset();
    memset(&debugEnv, 0, sizeof(debugEnv));
    probe_env_set("GX_DEBUG_WATCH_TEST", "0");
    probe_env_set("GX_LOG_TEST_REPEAT", "");
    probe_env_set("GX_LOG_TEST_EVENT", "");
    probe_env_set("GX_DEBUG_ASSERT_TEST", "");
    env = Debug_Env();
    assert(env->watchTest == 0 && env->repeatSet == 0);
    assert(env->assertSet == 0);
#ifndef GX_LEAN_RELEASE
    assert(env->eventTest == 0);
#endif

    probe_env_reset();
    memset(&debugEnv, 0, sizeof(debugEnv));
    probe_env_set("GX_LOG_TEST_EVENT", "0");
    env = Debug_Env();
#ifndef GX_LEAN_RELEASE
    assert(env->eventTest == 1);
#endif
    puts("DEBUG_ENV: PASS");
    return 0;
}
'''
        for defines in ((), ("-DGX_LEAN_RELEASE",)):
            self.assertIn("DEBUG_ENV: PASS", self._probe(probe, defines))

    def test_viewport_grid_env_cache_source_and_native(self):
        helper = self._slice(
            self.grid, "typedef struct ViewportGridEnv",
            "gX_I0 gX_RendererGFX_ViewportGrid_Init")
        self._assert_no_pointers(self._slice(
            helper, "typedef struct ViewportGridEnv", "} ViewportGridEnv;"))
        self.assertIn('getenv("GX_GFX_GRID")', helper)
        self.assertEqual(self.grid.count("getenv("), helper.count("getenv("))
        self.assertIn("ViewportGrid_Env()->enabled", helper)
        source = self._slice(
            self.grid, "typedef struct ViewportGridEnv",
            "gX_I0 gX_RendererGFX_ViewportGrid_Init")
        probe = ENV_PROBE_HEADER + r'''
typedef struct ProbeViewportArgs
{
    gX_I1 showcase;
    gX_I1 disableModuleGUI;
} ProbeViewportArgs;
static ProbeViewportArgs arguments = {1, 0};
''' + source + r'''
static void check_value(const char *value, int expected)
{
    int lookups;
    probe_env_reset();
    memset(&viewportGridEnv, 0, sizeof(viewportGridEnv));
    arguments.showcase = 1;
    arguments.disableModuleGUI = 0;
    if (value) probe_env_set("GX_GFX_GRID", value);
    assert(gX_RendererGFX_ViewportGrid_Enabled() == expected);
    assert(probeEnvLookups == 1);
    lookups = probeEnvLookups;
    probe_env_set("GX_GFX_GRID", expected ? "0" : "1");
    assert(gX_RendererGFX_ViewportGrid_Enabled() == expected);
    assert(probeEnvLookups == lookups);
    arguments.showcase = 0;
    assert(gX_RendererGFX_ViewportGrid_Enabled() == 0);
    arguments.showcase = 1;
    arguments.disableModuleGUI = 1;
    assert(gX_RendererGFX_ViewportGrid_Enabled() == 0);
}
int main(void)
{
    check_value(NULL, 0);
    check_value("", 0);
    check_value("0", 0);
    check_value("abc", 0);
    check_value("1", 1);
    check_value("2", 1);
    check_value("-1", 1);
    check_value("  +1", 1);
    puts("VIEWPORT_GRID_ENV: PASS");
    return 0;
}
'''
        for defines in ((), ("-DGX_LEAN_RELEASE",)):
            self.assertIn("VIEWPORT_GRID_ENV: PASS", self._probe(probe, defines))

    def test_editor_input_env_cache_source_and_native(self):
        helper = self._slice(
            self.editor_input, "typedef struct EditorInputEnv",
            "static gX_I0 editor_input_trace")
        self._assert_no_pointers(self._slice(
            helper, "typedef struct EditorInputEnv", "} EditorInputEnv;"))
        self.assertIn('getenv("GX_EDITOR_INPUT_TRACE")', helper)
        self.assertEqual(self.editor_input.count("getenv("),
                         helper.count("getenv("))
        trace = self._slice(self.editor_input,
                            "static gX_I0 editor_input_trace",
                            "gX_I0 gX_EditorInput_BeginFrame")
        self.assertIn("EditorInput_Env()->trace", trace)
        self.assertNotIn("getenv(", trace)
        source = self._slice(
            self.editor_input, "typedef struct EditorInputEnv",
            "static gX_I0 editor_input_trace")
        probe = ENV_PROBE_HEADER + source + r'''
static void check_value(const char *value, int expected)
{
    probe_env_reset();
    memset(&editorInputEnv, 0, sizeof(editorInputEnv));
    if (value) probe_env_set("GX_EDITOR_INPUT_TRACE", value);
    assert(EditorInput_Env()->trace == expected);
    assert(probeEnvLookups == 1);
    probe_env_set("GX_EDITOR_INPUT_TRACE", expected ? "0" : "1");
    assert(EditorInput_Env()->trace == expected);
    assert(probeEnvLookups == 1);
}
int main(void)
{
    check_value(NULL, 0);
    check_value("", 0);
    check_value("0", 0);
    check_value("00", 0);
    check_value("1", 1);
    check_value("x", 1);
    puts("EDITOR_INPUT_ENV: PASS");
    return 0;
}
'''
        for defines in ((), ("-DGX_LEAN_RELEASE",)):
            self.assertIn("EDITOR_INPUT_ENV: PASS", self._probe(probe, defines))


#ai: idea=GX-I366 slice 3 — translated/rotated scene and camera-aware CSM volume contract.
class CsmProjectionContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.update = UPDATE.read_text()
        cls.draw = (GFX / "draw.c").read_text()
        cls.csm = (GFX / "csm.h").read_text()

    def _run_csm_probe(self, source):
        header = r"""
#include <assert.h>
#include <math.h>
#include <stdio.h>
typedef void gX_I0;
typedef int gX_I1;
typedef int gX_I32;
typedef float gX_F32;
typedef struct { gX_F32 x, y, z; } gX_F32v3;
#define gX_DEG2RAD 0.017453292519943295f
"""
        with tempfile.TemporaryDirectory(prefix="gx_csm_proj_") as directory:
            path = Path(directory)
            (path / "probe.c").write_text(header + source)
            compiler = shlex.split(os.environ.get("CC", "cc"))
            subprocess.run([
                *compiler, "-std=gnu11", "-O0", "-g", "-Wall", "-Wextra",
                "-Werror", str(path / "probe.c"), "-lm", "-o",
                str(path / "probe")], check=True)
            result = subprocess.run(
                [str(path / "probe")], check=True, capture_output=True,
                text=True)
            return result.stdout

    def test_csm_projection_helpers_native(self):
        start = self.update.index("typedef struct gfx_shadow_basis")
        end = self.update.index(
            "//[ai: idea=GX-I366] fit sun/CSM volumes", start)
        helpers = self.update[start:end]
        probe = helpers + r"""
static gX_F32 dot3(gX_F32v3 a, gX_F32v3 b)
{
    return a.x * b.x + a.y * b.y + a.z * b.z;
}
static gX_F32 vlen(gX_F32v3 a)
{
    return sqrtf(dot3(a, a));
}
static gX_I1 point_inside(const gfx_shadow_basis *basis,
    const gfx_shadow_volume *volume, gX_F32v3 point)
{
    gX_F32 dx = point.x - volume->target.x;
    gX_F32 dy = point.y - volume->target.y;
    gX_F32 dz = point.z - volume->target.z;
    gX_F32 right = dx * basis->right.x + dy * basis->right.y
        + dz * basis->right.z;
    gX_F32 up = dx * basis->up.x + dy * basis->up.y + dz * basis->up.z;
    gX_F32 depth = dx * basis->dir.x + dy * basis->dir.y
        + dz * basis->dir.z + volume->farPlane * 0.5f;
    return fabsf(right) <= volume->size + 0.001f
        && fabsf(up) <= volume->size + 0.001f
        && depth >= volume->nearPlane - 0.001f
        && depth <= volume->farPlane + 0.001f;
}
static void assert_inside(const gfx_shadow_basis *basis,
    const gfx_shadow_volume *volume, gX_F32v3 point)
{
    assert(point_inside(basis, volume, point));
}
static gX_F32v3 normalize3(gX_F32v3 value)
{
    gX_F32 length = sqrtf(dot3(value, value));
    return (gX_F32v3){value.x / length, value.y / length,
        value.z / length};
}
static gX_I1 slice_covers(const gfx_shadow_basis *basis,
    const gfx_shadow_volume *volume, gX_F32v3 position, gX_F32v3 target,
    gX_F32v3 upHint, gX_F32 fovyDegrees, gX_F32 aspect, gX_F32 nearDepth,
    gX_F32 farDepth)
{
    gX_F32v3 forward = normalize3((gX_F32v3){
        target.x - position.x, target.y - position.y,
        target.z - position.z});
    gX_F32v3 right = normalize3((gX_F32v3){
        forward.y * upHint.z - forward.z * upHint.y,
        forward.z * upHint.x - forward.x * upHint.z,
        forward.x * upHint.y - forward.y * upHint.x});
    gX_F32v3 up = normalize3((gX_F32v3){
        right.y * forward.z - right.z * forward.y,
        right.z * forward.x - right.x * forward.z,
        right.x * forward.y - right.y * forward.x});
    gX_F32 tanHalf = tanf(fovyDegrees * 0.5f * gX_DEG2RAD);
    for (int di = 0; di < 2; di++)
    {
        gX_F32 depth = di == 0 ? nearDepth : farDepth;
        gX_F32 halfH = depth * tanHalf;
        gX_F32 halfW = halfH * aspect;
        gX_F32v3 center = {
            position.x + forward.x * depth,
            position.y + forward.y * depth,
            position.z + forward.z * depth};
        for (int sx = -1; sx <= 1; sx += 2)
        {
            for (int sy = -1; sy <= 1; sy += 2)
            {
                gX_F32v3 point = {
                    center.x + right.x * halfW * (gX_F32)sx
                        + up.x * halfH * (gX_F32)sy,
                    center.y + right.y * halfW * (gX_F32)sx
                        + up.y * halfH * (gX_F32)sy,
                    center.z + right.z * halfW * (gX_F32)sx
                        + up.z * halfH * (gX_F32)sy};
                if (!point_inside(basis, volume, point)) return 0;
            }
        }
    }
    return 1;
}
int main(void)
{
    gfx_shadow_basis basis;
    gfx_shadow_bounds bounds;
    gfx_shadow_volume volume;
    gfx_shadow_volume translated;
    gX_F32 angle = 35.0f * gX_DEG2RAD;
    gX_F32 ca = cosf(angle), sa = sinf(angle);
    assert(gfx_shadow_basis_build((gX_F32v3){1.0f, -1.0f, 1.0f},
        &basis));
    assert(fabsf(vlen(basis.dir) - 1.0f) < 1e-6f);
    assert(fabsf(vlen(basis.right) - 1.0f) < 1e-6f);
    assert(fabsf(vlen(basis.up) - 1.0f) < 1e-6f);
    assert(fabsf(dot3(basis.dir, basis.right)) < 1e-6f);
    assert(fabsf(dot3(basis.dir, basis.up)) < 1e-6f);
    assert(fabsf(dot3(basis.right, basis.up)) < 1e-6f);
    assert(gfx_shadow_basis_build((gX_F32v3){0.0f, -1.0f, 0.0f},
        &basis));
    assert(fabsf(vlen(basis.right) - 1.0f) < 1e-6f);
    assert(!gfx_shadow_basis_build((gX_F32v3){0.0f, 0.0f, 0.0f},
        &basis));
    assert(gfx_shadow_basis_build((gX_F32v3){1.0f, -1.0f, 1.0f},
        &basis));

    gfx_shadow_bounds_reset(&bounds);
    for (int i = 0; i < 8; i++)
    {
        gX_F32 lx = (i & 1) ? 10.0f : -10.0f;
        gX_F32 ly = (i & 2) ? 0.06f : -0.06f;
        gX_F32 lz = (i & 4) ? 6.0f : -6.0f;
        gfx_shadow_bounds_add(&bounds, &basis,
            (gX_F32v3){lx, ly, lz});
    }
    assert(gfx_shadow_volume_finish(&basis, &bounds, &volume));
    assert(volume.size > 0.0f && volume.farPlane > volume.nearPlane);
    assert(fabsf(volume.target.x) < 0.001f
        && fabsf(volume.target.y) < 0.001f
        && fabsf(volume.target.z) < 0.001f);
    for (int i = 0; i < 8; i++)
    {
        gX_F32 lx = (i & 1) ? 10.0f : -10.0f;
        gX_F32 ly = (i & 2) ? 0.06f : -0.06f;
        gX_F32 lz = (i & 4) ? 6.0f : -6.0f;
        assert_inside(&basis, &volume, (gX_F32v3){lx, ly, lz});
    }
    gfx_shadow_bounds deepBounds = bounds;
    gfx_shadow_bounds_add(&deepBounds, &basis, (gX_F32v3){
        volume.target.x + basis.dir.x * 10000.0f,
        volume.target.y + basis.dir.y * 10000.0f,
        volume.target.z + basis.dir.z * 10000.0f});
    gfx_shadow_volume deepVolume;
    assert(gfx_shadow_volume_finish(&basis, &deepBounds, &deepVolume));
    assert(fabsf(deepVolume.size - volume.size) < 0.001f);

    gfx_shadow_bounds_reset(&bounds);
    gfx_shadow_bounds rotatedBounds;
    gfx_shadow_bounds_reset(&rotatedBounds);
    for (int i = 0; i < 8; i++)
    {
        gX_F32 lx = (i & 1) ? 10.0f : -10.0f;
        gX_F32 ly = (i & 2) ? 0.06f : -0.06f;
        gX_F32 lz = (i & 4) ? 6.0f : -6.0f;
        gX_F32 rx = ca * lx - sa * lz;
        gX_F32 rz = sa * lx + ca * lz;
        gfx_shadow_bounds_add(&bounds, &basis,
            (gX_F32v3){rx, ly, rz});
        gfx_shadow_bounds_add(&rotatedBounds, &basis,
            (gX_F32v3){24.0f + rx, -0.06f + ly, -12.0f + rz});
    }
    assert(gfx_shadow_volume_finish(&basis, &bounds, &volume));
    assert(gfx_shadow_volume_finish(&basis, &rotatedBounds, &translated));
    assert(fabsf(translated.target.x - 24.0f - volume.target.x) < 0.001f);
    assert(fabsf(translated.target.z + 12.0f - volume.target.z) < 0.001f);
    assert(fabsf(translated.size - volume.size) < 0.001f);
    assert(fabsf(translated.farPlane - volume.farPlane) < 0.001f);
    gfx_shadow_bounds unrotated;
    gfx_shadow_bounds_reset(&unrotated);
    for (int i = 0; i < 8; i++)
    {
        gX_F32 lx = (i & 1) ? 10.0f : -10.0f;
        gX_F32 ly = (i & 2) ? 0.06f : -0.06f;
        gX_F32 lz = (i & 4) ? 6.0f : -6.0f;
        gfx_shadow_bounds_add(&unrotated, &basis,
            (gX_F32v3){24.0f + lx, -0.06f + ly, -12.0f + lz});
    }
    assert(gfx_shadow_volume_finish(&basis, &unrotated, &volume));
    assert(gfx_shadow_volume_finish(&basis, &rotatedBounds, &translated));
    assert(fabsf(volume.size - translated.size) > 0.5f);

    gfx_shadow_bounds slice;
    gfx_shadow_bounds_reset(&slice);
    gX_F32v3 nearPosition = {24.0f, 5.0f, -5.0f};
    gX_F32v3 farPosition = {24.0f, 8.0f, 4.0f};
    gX_F32v3 sliceTarget = {24.0f, 0.5f, -12.0f};
    gX_F32v3 sliceUp = {0.0f, 1.0f, 0.0f};
    assert(gfx_shadow_slice_bounds(nearPosition, sliceTarget, sliceUp,
        45.0f, 4.0f / 3.0f, 0.1f, 11.0f, &basis, &slice));
    assert(gfx_shadow_volume_finish(&basis, &slice, &volume));
    assert(volume.size > 0.0f && volume.farPlane > volume.nearPlane);
    assert(fabsf(volume.target.x) > 1.0f || fabsf(volume.target.z) > 1.0f);
    assert(slice_covers(&basis, &volume, nearPosition, sliceTarget, sliceUp,
        45.0f, 4.0f / 3.0f, 0.1f, 11.0f));
    gfx_shadow_bounds wide;
    gfx_shadow_bounds_reset(&wide);
    gX_F32v3 widePoints[2] = {
        {24.0f - basis.dir.x * 60.0f, -0.06f - basis.dir.y * 60.0f,
         -12.0f - basis.dir.z * 60.0f},
        {24.0f + basis.dir.x * 60.0f, -0.06f + basis.dir.y * 60.0f,
         -12.0f + basis.dir.z * 60.0f}};
    for (int i = 0; i < 2; i++)
        gfx_shadow_bounds_add(&wide, &basis, widePoints[i]);
    gfx_shadow_bounds_union_depth(&slice, &wide);
    assert(gfx_shadow_volume_finish(&basis, &slice, &volume));
    for (int i = 0; i < 2; i++)
        assert_inside(&basis, &volume, widePoints[i]);

    gfx_shadow_bounds farSlice;
    gfx_shadow_bounds_reset(&farSlice);
    assert(gfx_shadow_slice_bounds(farPosition, sliceTarget, sliceUp,
        45.0f, 4.0f / 3.0f, 10.0f, 30.0f, &basis, &farSlice));
    assert(gfx_shadow_volume_finish(&basis, &farSlice, &translated));
    assert(fabsf(translated.target.z - volume.target.z) > 0.5f);
    assert(slice_covers(&basis, &translated, farPosition, sliceTarget,
        sliceUp, 45.0f, 4.0f / 3.0f, 10.0f, 30.0f));
    assert(!slice_covers(&basis, &volume, farPosition, sliceTarget,
        sliceUp, 45.0f, 4.0f / 3.0f, 10.0f, 30.0f));
    gfx_shadow_volume small = translated;
    small.size *= 0.5f;
    assert(!slice_covers(&basis, &small, farPosition, sliceTarget,
        sliceUp, 45.0f, 4.0f / 3.0f, 10.0f, 30.0f));
    gfx_shadow_volume displaced = translated;
    displaced.target.x += basis.right.x * translated.size * 2.0f;
    displaced.target.z += basis.right.z * translated.size * 2.0f;
    assert(!slice_covers(&basis, &displaced, farPosition, sliceTarget,
        sliceUp, 45.0f, 4.0f / 3.0f, 10.0f, 30.0f));
    gfx_shadow_bounds_reset(&slice);
    assert(!gfx_shadow_slice_bounds(
        (gX_F32v3){0, 0, 0}, (gX_F32v3){0, 0, -1}, (gX_F32v3){0, 1, 0},
        45.0f, 0.0f, 0.1f, 10.0f, &basis, &slice));
    assert(!gfx_shadow_slice_bounds(
        (gX_F32v3){0, 0, 0}, (gX_F32v3){0, 0, -1}, (gX_F32v3){0, 1, 0},
        45.0f, 1.0f, 10.0f, 10.0f, &basis, &slice));
    gfx_shadow_bounds_reset(&bounds);
    assert(!gfx_shadow_volume_finish(&basis, &bounds, &volume));
    puts("CSM_PROJECTION_HELPERS: PASS");
    return 0;
}
"""
        self.assertIn("CSM_PROJECTION_HELPERS: PASS",
                      self._run_csm_probe(probe))

    def test_csm_projection_source_and_witness_wiring(self):
        for token in (
                "gfx_shadow_basis_build(gfx->sun.dir, &shadowBasis)",
                "gX_RendererGFX_Model_WorldMatrix(model)",
                "gX_F32v3_Transform(local, world)",
                "gfx_shadow_slice_bounds(camera.camera3D.position,",
                "camera.camera3D.target, camera.camera3D.up,",
                "camera.camera3D.fovy, aspect, sliceNear, sliceFar",
                "gfx_shadow_bounds_union_depth(&sliceBounds,",
                "if (casterBounds.any)",
                "gfx_shadow_bounds_union_depth(&sliceBounds,\n                            &casterBounds);",
                "gX_F32 blendEnd = split * (1.0f + 0.1f * blendScale);",
                "if (ci + 1 < cascadeCount && split > 0.0f)",
                "gX_F32 lateralPadding = fmaxf(0.1f, maxLateral * 0.05f);",
                "gX_F32 depthPadding = fmaxf(0.1f, halfDepth * 0.05f);",
                "gX_I1 casts = gfx_shadow_caster(",
                "gfx_shadow_bounds_add(&sceneBounds, &shadowBasis, point);",
                "if (casts)",
                "gfx_shadow_bounds_add(&casterBounds, &shadowBasis,",
                "gX_I1 csmStorageReady = gfx->csm.cascadeCount > 1",
                "&& gfx->csm.fboId > 0 && gfx->csm.arrayTexId > 0;",
                "if (csmStorageReady)",
                "gfx->csm.centers[ci] = volume.target;",
                "gfx->csm.nearPlanes[ci] = volume.nearPlane;",
                "gfx->csm.farPlanes[ci] = volume.farPlane;",
                "gfx->sun.camera.camera3D.target = gfx->csm.centers[0];",
                "gfx->sun.camera.camera3D.target = sceneVolume.target;"):
            self.assertIn(token, self.update)
        self.assertNotIn("camera.render3D", self.update)
        self.assertNotIn("gX_F32 hw = (maxX - minX) * 0.5f;", self.update)
        self.assertNotIn("gfx->sun.camera.far = sceneSize * 4.0f;",
                         self.update)
        self.assertLess(
            self.update.index("gX_RendererGFX_GLB_UpdateModelLights"),
            self.update.index("gfx_shadow_basis_build(gfx->sun.dir"))
        self.assertLess(
            self.update.index("gX_RHI_Tex_CreateArrayDepth(w, h, 4,"),
            self.update.index("gfx_shadow_basis_build(gfx->sun.dir"))
        for token in (
                "gfx->sun.camera.camera3D.target = gfx->csm.centers[0];",
                "gfx->sun.camera.camera3D.target = gfx->csm.centers[ci];",
                "gfx->sun.camera.size = gfx->csm.frustumSizes[ci];",
                "gfx->sun.camera.near = gfx->csm.nearPlanes[ci];",
                "gfx->sun.camera.far = gfx->csm.farPlanes[ci];",
                "gX_F32v3 savedTarget = gfx->sun.camera.camera3D.target;",
                "gX_F32v3 savedPosition = gfx->sun.camera.camera3D.position;",
                "gfx->sun.camera.camera3D.target = savedTarget;",
                "gfx->sun.camera.camera3D.position = savedPosition;",
                "CSM_VOLUME: frame=%llu cascade=%d "
                "target=%.6f,%.6f,%.6f size=%.6f near=%.6f far=%.6f",
                'if (getenv("GX_T_SHADOW_BUILD_TRACE"))\n'
                '                gX_TraceLog_GFX(gX_LOG_NOTICE,\n'
                '                    "CSM_VOLUME: frame=%llu cascade=0 '
                'target=%.6f,%.6f,%.6f size=%.6f near=%.6f far=%.6f",'):
            self.assertIn(token, self.draw)
        self.assertEqual(
            self.draw.count("CSM_VOLUME: frame=%llu cascade="), 2)
        for token in ("gX_F32v3   centers[4];",
                      "gX_F32     nearPlanes[4];",
                      "gX_F32     farPlanes[4];"):
            self.assertIn(token, self.csm)
        gate = (ROOT / "scripts/shadow_admission_check.py").read_text()
        for token in (
                "def csm_projection_fixture(",
                "def csm_volumes(",
                "def csm_view_depth(",
                "def csm_projection_checks(",
                "CSM_VOLUME_RE = re.compile(",
                "single_translated", "single_rotated",
                "camera_cascade0", "camera_cascade1",
                "SHADOW_CSM_PROJECTION: PASS",
                "rotated scene bounds did not change the fitted ",
                '"usePBR": True, "lightingModel": 4',
                "GX_T_SHADOW_FAIL_SUN_LAYER",
                "camera_cascade1_fail",
                "projected shadow patch too weak",
                "projected shadow patch did not clear",
                "layer-1 failure kept",
                "if patch_off - patch_on < 15.0:",
                "if abs(patch_off - patch_fail) > 3.0:",
                "if fail_shadow > 500:",
                "far_shadow_depth",
                "csm_require_volume",
                "csm_volume_covers",
                "csm_expected_volume",
                'if not (unrotated["size"] - rotated["size"] > 0.5):',
                "if travel < 1.0:",
                'if math.dist(volumes[0]["target"], '
                'volumes[1]["target"]) < 0.5:',
                "camera travel depths"):
            self.assertIn(token, gate)

if __name__ == "__main__":
    unittest.main()
