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
            "GX_T_SCENE_MASK_TRACE", "GX_T_PRESENT_CLEAR_FAIL",
            "GX_T_PRESENT_CALLER_TARGET", "GX_T_FXAA_DRAW_REJECT",
            "GX_T_PRESENT_INHERIT_SCISSOR_FRAME",
            "GX_T_PRESENT_BLIT_FAIL", "GX_T_PRESENT_BLIT_FAIL_FRAME",
            "GX_T_PRESENT_SENTINEL_FRAME", "GX_T_PRESENT_SENTINEL_MODE",
            "GX_T_MSAA_PRESENT_DUMP", "GX_T_PRESENT_DUMP",
            "GX_T_PALETTE_BLIT_FAIL", "GX_T_INTERLACE_BLIT_FAIL",
            "GX_T_POSTFX_DUMP", "GX_RT_DUMP_DIR")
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
            self._slice(self.pipeline, "static gX_I0 Pass_Run_SsrComposite",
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
    expected = 43;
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
    expected = 56;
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
    assert(env->sceneCopyDrawFail == 0 && env->presentInheritSet == 0);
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


if __name__ == "__main__":
    unittest.main()
