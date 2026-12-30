#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu
# This file is part of gX. See LICENSE.

#ai: display-free source contract for GX-I127. The view effect owns a separate
#   render camera/view; gameplay, shadow and screen-space UI paths keep their
#   existing camera owner.

import os
from pathlib import Path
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


if __name__ == "__main__":
    unittest.main()
