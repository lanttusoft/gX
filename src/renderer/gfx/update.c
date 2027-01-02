/**********************************************************************************************
*
*   [gX: src/renderer/gfx/update.c]
*   gX — a game engine
*
*   Copyright (c) 2025-2026 lanttu
*
*
*   SPDX-License-Identifier: GPL-3.0-or-later
*
*   This file is part of gX.
*   gX is free software: you can redistribute it and/or modify it under the
*   terms of the GNU General Public License as published by the Free Software
*   Foundation, either version 3 of the License, or (at your option) any later
*   version.
*   gX is distributed in the hope that it will be useful, but WITHOUT ANY
*   WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
*   FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
*   details.
*   You should have received a copy of the GNU General Public License along
*   with gX. If not, see <https://www.gnu.org/licenses/>.
*
*
**********************************************************************************************/


//opencode: extracted from gfx.c Update — per-frame update, including authored
//   point-light orbit motion before light/shadow matrices are refreshed.
#include <string.h>
#include <stdlib.h>
#include <stdio.h>
#include <math.h>

#include "../../common/log.h"
#include "../../common/enum.h"
#include "../../common/macros.h"
#include "../../common/utils.h"
#include "../../common/path.h"
#include "../../input.h"
#include "../../gxmath/matrix.h"
#include "../../gxmath/constants.h"
#include "../../gxmath/vector3.h"
#include "../gfx.h"
#include "../renderer.h"
#include "../../main.h"
#include "../../camera.h"
#include "../../wrappers/wrappers.h"
#include "boilerplate.h"
#include "gl_level.h"
#include "features.h"
#include "layout.h"
#include "glass_contract.h"
#include "animation.h"
#include "bloom.h"
#include "dof.h"
#include "taa.h"
#include "motionblur.h"
#include "rt_helpers.h"
#include "../cubemap.h"
#include "shader.h"
#include "texture.h"
#include "load.h"
#include "../../rhi/gl_state.h"

//opencode: needed for IBL/cubemap init
#include "../../rhi/rhi_fbo.h"
#include "../../rhi/rhi_matrix.h"
#include "../../rhi/rhi.h"
#include "../../rhi/rhi_tex.h"
#include "../../rhi/rhi_state.h"
#include "scene.h"

//ai: GX-I349 — cache launch-time update diagnostic env hooks once.
typedef struct UpdateEnv
{
    gX_I1 ready;
    gX_I1 consoleMax;
    gX_I1 consoleMaxFull;
    gX_I1 rawSet;
    gX_I1 neutralSet;
    gX_I1 ledClusterSet;
    gX_I1 filterStepsSet;
    gX_I1 biasStepsSet;
    gX_I1 paletteActive;
    gX_I1 interlaceActive;
    gX_I1 layoutNoReseat;
    gX_I1 csmStorageDisabled;
    gX_I1 csmTransitionSet;
    gX_I1 csmSplitSet;
    gX_I1 velocityResizeTrace;
    gX_I1 rtViewActive;
    gX_I1 terrainDepthActive;
    gX_I1 contactEnabled;
    gX_I1 iblSourceTrace;
    gX_I1 iblForceSet;
    gX_I1 iblSkipPrefilterSet;
    gX_I1 iblPairTrace;
    gX_I1 iblStateTrace;
    gX_I1 iblRefreshDisabled;
    gX_I1 probeGrid;
    gX_I1 textureFilterTrace;
    gX_I32 glassMoveMode;
    gX_I32 waterToggleMode;
    gX_I1 mirrorPairMove;
    gX_I1 skyEditSet;
    gX_I1 fogEditSet;
    gX_I1 taaOffSet;
    gX_I1 waterTransition;
    gX_I1 iblRefreshTestSet;
#ifndef GX_LEAN_RELEASE
    gX_I1 bloomLocsTrace;
    gX_I1 contactTrace;
    gX_I1 ssaoLocsTrace;
    gX_I1 modelUnloadSet;
    gX_I1 autoExposureResetSet;
    gX_I1 shadowsFromSet;
    gX_I1 pointShadowsFromSet;
    gX_I1 cookiesFromSet;
#endif
    gX_I32 rawValue;
    gX_I32 neutralValue;
    gX_I32 ledClusterValue;
    gX_I32 dofRes;
    gX_I32 csmTransitionCount;
    gX_I32 iblFailFrame;
    gX_I32 iblFailMip;
    gX_U32 probeSize;
    gX_F32 csmSplit;
    gX_F32 iblRefreshTestDensity;
    gX_U64 csmTransitionAt;
    gX_U64 iblForceFrame;
    gX_U64 iblSkipPrefilterFrame;
    gX_U64 skyEditFrame;
    gX_U64 fogEditFrame;
    gX_U64 taaOffFrame;
#ifndef GX_LEAN_RELEASE
    gX_U64 autoExposureResetFrame;
    gX_U64 modelUnloadFrame;
    gX_U64 shadowsFromFrame;
    gX_U64 pointShadowsFromFrame;
    gX_U64 cookiesFromFrame;
#endif
} UpdateEnv;

static UpdateEnv updateEnv;
static gX_I8 *filterStepsOwned = NULL;
static gX_I8 *biasStepsOwned = NULL;

static const UpdateEnv *Update_Env(void)
{
    UpdateEnv *env = &updateEnv;
    if (env->ready) return env;
    const gX_I8 *hook = getenv("GX_CONSOLE_MAX");
    env->consoleMax = (hook && hook[0] == '1') ? 1 : 0;
    if (env->consoleMax)
    {
        hook = getenv("GX_CONSOLE_MAX_FULL");
        env->consoleMaxFull = (hook && hook[0] == '1') ? 1 : 0;
    }
    hook = getenv("GX_RAW_OUTPUT");
    if (hook && hook[0])
    {
        env->rawSet = 1;
        env->rawValue = atoi((const char *)hook);
    }
    hook = getenv("GX_T_NEUTRAL");
    if (hook && hook[0])
    {
        env->neutralSet = 1;
        env->neutralValue = atoi((const char *)hook);
    }
    hook = getenv("GX_T_LEDCLUSTER");
    if (hook && hook[0])
    {
        env->ledClusterSet = 1;
        env->ledClusterValue = atoi((const char *)hook);
    }
    hook = getenv("GX_T_TEXTURE_FILTER_STEPS");
    if (filterStepsOwned)
    {
        free(filterStepsOwned);
        filterStepsOwned = NULL;
    }
    if (hook && hook[0])
    {
        size_t length = strlen((const char *)hook) + 1u;
        filterStepsOwned = (gX_I8 *)malloc(length);
        if (filterStepsOwned)
        {
            memcpy(filterStepsOwned, hook, length);
            env->filterStepsSet = 1;
        }
    }
    hook = getenv("GX_T_TEXTURE_FILTER_BIAS_STEPS");
    if (biasStepsOwned)
    {
        free(biasStepsOwned);
        biasStepsOwned = NULL;
    }
    if (hook && hook[0])
    {
        size_t length = strlen((const char *)hook) + 1u;
        biasStepsOwned = (gX_I8 *)malloc(length);
        if (biasStepsOwned)
        {
            memcpy(biasStepsOwned, hook, length);
            env->biasStepsSet = 1;
        }
    }
    hook = getenv("GX_T_PALETTE_MODE");
    env->paletteActive = (hook && atoi((const char *)hook) > 0) ? 1 : 0;
    hook = getenv("GX_T_INTERLACE_MODE");
    env->interlaceActive = (hook && atoi((const char *)hook) > 0) ? 1 : 0;
    hook = getenv("GX_T_DOF_RES");
    env->dofRes = hook ? atoi((const char *)hook) : 0;
    hook = getenv("GX_LAYOUT_NORESEAT");
    env->layoutNoReseat = hook != NULL;
    hook = getenv("GX_T_CSM_TRANSITION");
    if (hook && hook[0])
    {
        const gX_I8 *colon = strchr((const char *)hook, ':');
        if (colon)
        {
            gX_U64 at = (gX_U64)strtoull((const char *)hook, NULL, 10);
            gX_I32 count = atoi((const char *)colon + 1);
            if (count >= 1 && count <= 4)
            {
                env->csmTransitionSet = 1;
                env->csmTransitionAt = at;
                env->csmTransitionCount = count;
            }
        }
    }
    hook = getenv("GX_T_CSMSPLIT");
    if (hook)
    {
        env->csmSplitSet = 1;
        env->csmSplit = (gX_F32)atof((const char *)hook);
    }
    hook = getenv("GX_T_CSM_STORAGE");
    env->csmStorageDisabled = (hook && hook[0] == '0') ? 1 : 0;
    env->velocityResizeTrace =
        getenv("GX_T_VELOCITY_RESIZE_TRACE") != NULL;
    hook = getenv("GX_RT_VIEW");
    env->rtViewActive = (hook && hook[0]) ? 1 : 0;
    hook = getenv("GX_T_TERRAINDEPTH");
    env->terrainDepthActive = (hook && hook[0] != '\0'
        && atof((const char *)hook) != 0.0) ? 1 : 0;
    hook = getenv("GX_T_CONTACT");
    env->contactEnabled = (hook && hook[0] != '\0' && hook[0] != '0') ? 1 : 0;
    env->iblSourceTrace = getenv("GX_IBL_SOURCE_TRACE") != NULL;
    hook = getenv("GX_T_IBL_FORCE_REFRESH");
    if (hook && hook[0])
    {
        env->iblForceSet = 1;
        env->iblForceFrame = (gX_U64)strtoull((const char *)hook, NULL, 10);
    }
    env->iblFailFrame = -1;
    hook = getenv("GX_T_IBL_FAIL_FRAME");
    if (hook && hook[0])
        env->iblFailFrame = (gX_I32)strtol((const char *)hook, NULL, 10);
    env->iblFailMip = -1;
    hook = getenv("GX_T_IBL_FAIL_MIP");
    if (hook && hook[0])
        env->iblFailMip = (gX_I32)strtol((const char *)hook, NULL, 10);
    hook = getenv("GX_T_IBL_SKIP_PREFILTER");
    if (hook && hook[0])
    {
        env->iblSkipPrefilterSet = 1;
        env->iblSkipPrefilterFrame =
            (gX_U64)strtoull((const char *)hook, NULL, 10);
    }
    env->iblPairTrace = getenv("GX_IBL_PAIR_TRACE") != NULL;
    env->iblStateTrace = getenv("GX_IBL_STATE_TRACE") != NULL;
    hook = getenv("GX_PROBE_GRID");
    env->probeGrid = (hook && atoi((const char *)hook) != 0) ? 1 : 0;
    env->probeSize = 128u;
    hook = getenv("GX_PROBE_SIZE");
    if (hook && atoi((const char *)hook) > 0)
        env->probeSize = (gX_U32)atoi((const char *)hook);
    hook = getenv("GX_GFX_IBL_REFRESH_DISABLE");
    env->iblRefreshDisabled = (hook && hook[0]
        && strcmp((const char *)hook, "0") != 0) ? 1 : 0;
    hook = getenv("GX_GFX_IBL_REFRESH_TEST");
    if (hook && hook[0])
    {
        env->iblRefreshTestSet = 1;
        env->iblRefreshTestDensity = (gX_F32)atof((const char *)hook);
    }
    hook = getenv("GX_GLASS_TEST_MOVE");
    env->glassMoveMode = 0;
    if (hook)
    {
        if (strcmp((const char *)hook, "camera") == 0)
            env->glassMoveMode = 1;
        else if (strcmp((const char *)hook, "model") == 0)
            env->glassMoveMode = 2;
    }
    hook = getenv("GX_T_MIRROR_PAIR_MOVE");
    env->mirrorPairMove = (hook && hook[0]) ? 1 : 0;
    hook = getenv("GX_T_SKY_EDIT_FRAME");
    if (hook && hook[0])
    {
        env->skyEditSet = 1;
        env->skyEditFrame = (gX_U64)strtoull((const char *)hook, NULL, 10);
    }
    hook = getenv("GX_T_FOG_VIEW_EDIT_FRAME");
    if (hook && hook[0])
    {
        env->fogEditSet = 1;
        env->fogEditFrame = (gX_U64)strtoull((const char *)hook, NULL, 10);
    }
    hook = getenv("GX_T_TAA_OFF_FROM");
    if (hook && hook[0])
    {
        env->taaOffSet = 1;
        env->taaOffFrame = (gX_U64)strtoull((const char *)hook, NULL, 10);
    }
    hook = getenv("GX_WATER_REFRACTION_TEST_TOGGLE");
    if (hook)
    {
        if (strcmp((const char *)hook, "on") == 0)
            env->waterToggleMode = 1;
        else if (strcmp((const char *)hook, "cycle") == 0)
            env->waterToggleMode = 2;
        else
            env->waterToggleMode = 3;
    }
    hook = getenv("GX_WATER_REFRACTION_TEST_TRANSITION");
    env->waterTransition = (hook && strcmp((const char *)hook, "1") == 0)
        ? 1 : 0;
#ifndef GX_LEAN_RELEASE
    env->bloomLocsTrace = getenv("GX_T_BLOOM_LOCS_TRACE") != NULL;
    env->contactTrace = getenv("GX_T_CONTACT_TRACE") != NULL;
    hook = getenv("GX_T_SHADOWS_FROM");
    if (hook && hook[0])
    {
        env->shadowsFromSet = 1;
        env->shadowsFromFrame = (gX_U64)strtoull(
            (const char *)hook, NULL, 10);
    }
    hook = getenv("GX_T_POINT_SHADOWS_FROM");
    if (hook && hook[0])
    {
        env->pointShadowsFromSet = 1;
        env->pointShadowsFromFrame = (gX_U64)strtoull(
            (const char *)hook, NULL, 10);
    }
    hook = getenv("GX_T_COOKIES_FROM");
    if (hook && hook[0])
    {
        env->cookiesFromSet = 1;
        env->cookiesFromFrame = (gX_U64)strtoull(
            (const char *)hook, NULL, 10);
    }
    hook = getenv("GX_T_AUTOEXPOSURE_RESET_FROM");
    if (hook && hook[0])
    {
        env->autoExposureResetSet = 1;
        env->autoExposureResetFrame = (gX_U64)strtoull(
            (const char *)hook, NULL, 10);
    }
    env->ssaoLocsTrace = getenv("GX_T_SSAO_LOCS_TRACE") != NULL;
    hook = getenv("GX_T_MODEL_UNLOAD_FRAME");
    if (hook && hook[0])
    {
        env->modelUnloadSet = 1;
        env->modelUnloadFrame = (gX_U64)strtoull(
            (const char *)hook, NULL, 10);
    }
#else
    (void)hook;
#endif
    env->textureFilterTrace =
        getenv("GX_T_TEXTURE_FILTER_TRACE") != NULL;
    env->ready = 1;
    return env;
}


#ifndef GX_LEAN_RELEASE
#include "glb_loader.h"
static gX_I0 gfx_low_gpu_preview_step(gX_RendererGFX *gfx)
{
    gX_I32 oldFilter = gfx->state.textureFilter;
    gX_F32 oldBias = gfx->state.mipmapBias;
    gX_RendererGFX_LowGpuPreview_Apply(gfx);
    if (gfx->state.textureFilter != oldFilter
        || fabsf(gfx->state.mipmapBias - oldBias) > 0.001f)
        gX_RendererGFX_Textures_ApplyFilter(gfx);
}
#endif
//opencode: hunt - implicit-decl sweep

//ai: isolated glass diagnostics move the actual camera or first refractive model once, without resizing.
static gX_I0 glass_test_move(gX_RendererGFX *Gfx)
{
    const UpdateEnv *env = Update_Env();
    if (env->glassMoveMode == 0 || maindata.frameCount != 12) return;
    if (env->glassMoveMode == 1)
    {
        camera.camera3D.position.x += 0.75f;
        gX_TraceLog(gX_LOG_NOTICE, "GLASS_TEST_MOVE: frame=12 cameraX=%.9g", camera.camera3D.position.x);
    }
    else if (env->glassMoveMode == 2)
    {
        GX_HEAP_FOREACH(Gfx->models, gX_RendererGFX_Model, Model)
        {
            if (!Model->loaded || !Model->params.enableRefraction) continue;
            Model->params.pos.x += 0.5f;
            gX_TraceLog(gX_LOG_NOTICE, "GLASS_TEST_MOVE: frame=12 modelX=%.9g", Model->params.pos.x);
            break;
        }
    }
}

//ai: GX-I176 C02 — move tagged slab A with its authored world plane once, so
//   pair history must clear instead of sampling the old reflected image.
static gX_I0 mirror_pair_test_move(gX_RendererGFX *Gfx)
{
    if (!Update_Env()->mirrorPairMove || maindata.frameCount != 12) return;
    GX_HEAP_FOREACH(Gfx->models, gX_RendererGFX_Model, Model)
    {
        if (!Model->loaded || Model->params.mirrorPair != 1) continue;
        Model->params.pos.x += 0.25f;
        Model->params.reflectionPlaneHeight += 0.25f;
        gX_TraceLog(gX_LOG_NOTICE,
            "MIRROR_PAIR_MOVE: frame=12 modelX=%.9g plane=%.9g",
            Model->params.pos.x, Model->params.reflectionPlaneHeight);
        break;
    }
}

//ai: GX-I176 C08 — edit the authored sky once so the LUT token can be tested
//   against the previous frame's admitted sky.
static gX_I0 sky_test_edit(gX_RendererGFX *Gfx)
{
    const UpdateEnv *env = Update_Env();
    if (!env->skyEditSet) return;
    if (maindata.frameCount != env->skyEditFrame) return;
    Gfx->sky.density += 0.2f;
    gX_TraceLog(gX_LOG_NOTICE, "SKY_EDIT: frame=%llu density=%.4f",
        (unsigned long long)maindata.frameCount, Gfx->sky.density);
}

//ai: GX-I176 C08 — move the camera once so an age-one fog LUT's view token
//   can be tested against the current view.
static gX_I0 fog_view_test_edit(gX_I0)
{
    const UpdateEnv *env = Update_Env();
    if (!env->fogEditSet) return;
    if (maindata.frameCount != env->fogEditFrame) return;
    camera.camera3D.position.x += 0.5f;
    gX_TraceLog(gX_LOG_NOTICE, "FOG_VIEW_EDIT: frame=%llu x=%.4f",
        (unsigned long long)maindata.frameCount, camera.camera3D.position.x);
}

//ai: G07 test hook — disable TAA from a warm frame so SSR-only can be tested
//    against a retained velocity map.
static gX_I0 taa_test_off_from(gX_RendererGFX *Gfx)
{
    const UpdateEnv *env = Update_Env();
    if (!env->taaOffSet) return;
    if (maindata.frameCount >= env->taaOffFrame)
        Gfx->state.ENABLE_TAA = 0;
}

#ifndef GX_LEAN_RELEASE
//[ai: GX-I261 — one-way runtime shadow enable hooks for paired off/on captures.]
static gX_I0 cutout_shadow_test_on_from(gX_RendererGFX *Gfx)
{
    const UpdateEnv *env = Update_Env();
    gX_I1 Changed = 0;
    if (env->shadowsFromSet && !Gfx->state.ENABLE_SHADOWS
        && maindata.frameCount >= env->shadowsFromFrame)
    {
        Gfx->state.ENABLE_SHADOWS = 1;
        Changed = 1;
    }
    if (env->pointShadowsFromSet && !Gfx->state.ENABLE_POINT_SHADOWS
        && maindata.frameCount >= env->pointShadowsFromFrame)
    {
        Gfx->state.ENABLE_POINT_SHADOWS = 1;
        Changed = 1;
    }
    if (Changed)
        gX_TraceLog(gX_LOG_NOTICE,
            "SHADOW_TEST_ON: frame=%llu sun=%d point=%d",
            (unsigned long long)maindata.frameCount,
            (gX_I32)Gfx->state.ENABLE_SHADOWS,
            (gX_I32)Gfx->state.ENABLE_POINT_SHADOWS);
}

//[ai: idea=GX-I366] one-way runtime cookie disable hook for paired on/off captures.
static gX_I0 cookies_test_off_from(gX_RendererGFX *Gfx)
{
    const UpdateEnv *env = Update_Env();
    if (!env->cookiesFromSet) return;
    if (maindata.frameCount >= env->cookiesFromFrame
        && Gfx->state.ENABLE_COOKIES)
    {
        Gfx->state.ENABLE_COOKIES = 0;
        gX_TraceLog(gX_LOG_NOTICE, "COOKIE_TEST_OFF: frame=%llu",
            (unsigned long long)maindata.frameCount);
    }
}

//[ai: GX-I261 — replay auto-exposure adaptation after a runtime shadow toggle.]
static gX_I0 autoexposure_test_reset_from(gX_RendererGFX *Gfx)
{
    const UpdateEnv *env = Update_Env();
    if (!env->autoExposureResetSet) return;
    if (maindata.frameCount != env->autoExposureResetFrame) return;
    Gfx->bloom.adaptedExposure = 1.0f;
    Gfx->bloom.meterValid = 0;
    Gfx->bloom.luminanceAvg = 0.0f;
    Gfx->bloom.luminanceFrame = 0;
    gX_TraceLog(gX_LOG_NOTICE, "AUTOEXPOSURE_RESET: frame=%llu",
        (unsigned long long)maindata.frameCount);
}
#endif

//ai: bounded headless transitions exercise authored runtime state, not launch overrides or shader reloads.
static gX_I0 water_refraction_test_toggle(gX_RendererGFX *Gfx)
{
    const UpdateEnv *env = Update_Env();
    if (env->waterToggleMode == 0) return;
    if (maindata.frameCount == 12) Gfx->water.sceneRefractionEnabled = true;
    if (maindata.frameCount == 20 && env->waterToggleMode != 1)
        Gfx->water.sceneRefractionEnabled = false;
    if (maindata.frameCount == 24 && env->waterToggleMode == 2)
        Gfx->water.sceneRefractionEnabled = true;
}

//ai: opt-in headless seam drives the native resolution-reload path before any scene/capture draw.
static gX_I0 water_refraction_test_transition(gX_RendererGFX *Gfx)
{
    if (!Update_Env()->waterTransition || maindata.frameCount < 12) return;
    maindata.renderWidth = 800;
    maindata.renderHeight = 600;
    if (maindata.frameCount != 12) return;
    camera.camera3D.position.x = 0.75f;
    Gfx->state.RELOAD = true;
    gX_TraceLog(gX_LOG_NOTICE, "WATER_REFRACTION_TEST_TRANSITION: frame=12 cameraX=0.75 size=800x600");
}

//ai: live IBL refresh limits — settle a slider before rebuilding, but keep a
//   slow cadence while an animated sun or a drag keeps changing the source.
#define gX_GFX_IBL_REFRESH_SETTLE_FRAMES 2
#define gX_GFX_IBL_REFRESH_MIN_FRAMES   12
#define gX_GFX_IBL_REFRESH_MAX_HOLD     30

static gX_U64 gfx_ibl_hash_mix(gX_U64 hash, const gX_I0 *data, gX_U32 size)
{
    const gX_U8 *bytes = (const gX_U8 *)data;
    for (gX_U32 i = 0; i < size; i++) {
        hash ^= bytes[i];
        hash *= 1099511628211ULL;
    }
    return hash;
}

static gX_U64 gfx_ibl_source_hash(gX_RendererGFX *gfx)
{
    gX_U64 hash = 14695981039346656037ULL;
    hash = gfx_ibl_hash_mix(hash, &gfx->state.ENABLE_PROCEDURAL_SKY,
        sizeof(gfx->state.ENABLE_PROCEDURAL_SKY));
    hash = gfx_ibl_hash_mix(hash, &gfx->sun.dir.x, sizeof(gX_F32));
    hash = gfx_ibl_hash_mix(hash, &gfx->sun.dir.y, sizeof(gX_F32));
    hash = gfx_ibl_hash_mix(hash, &gfx->sun.dir.z, sizeof(gX_F32));
    hash = gfx_ibl_hash_mix(hash, &gfx->sky.altitude, sizeof(gX_F32));
    hash = gfx_ibl_hash_mix(hash, &gfx->sky.turbidity, sizeof(gX_F32));
    hash = gfx_ibl_hash_mix(hash, &gfx->sky.density, sizeof(gX_F32));
    hash = gfx_ibl_hash_mix(hash, &gfx->sky.hue, sizeof(gX_F32));
    hash = gfx_ibl_hash_mix(hash, &gfx->sky.horizon, sizeof(gX_F32));
    hash = gfx_ibl_hash_mix(hash, &gfx->sky.sunIntensity, sizeof(gX_F32));
    hash = gfx_ibl_hash_mix(hash, &gfx->sky.contrast, sizeof(gX_F32));
    return hash;
}

static gX_I1 gfx_ibl_live_refresh_allowed(gX_I0)
{
    static gX_I32 software = -1;
    if (software < 0) {
        const gX_I8 *renderer = gX_RHI_GetString(gX_RHI_RENDERER);
        software = (renderer && (strstr((const char *)renderer, "llvmpipe")
            || strstr((const char *)renderer, "softpipe")
            || strstr((const char *)renderer, "swrast"))) ? 1 : 0;
    }
    if (software) return 0;
    if (Update_Env()->iblRefreshDisabled) return 0;
    return 1;
}

static gX_I0 gfx_ibl_ortho(gX_F32 width, gX_F32 height)
{
    gX_RHI_Matrix_Mode(GX_RHI_MATRIX_PROJECTION);
    gX_RHI_Matrix_LoadIdentity();
    gX_RHI_Matrix_Ortho(0, width, height, 0, 0.0, 1.0);
    gX_RHI_Matrix_Mode(GX_RHI_MATRIX_MODELVIEW);
    gX_RHI_Matrix_LoadIdentity();
}

static gX_I0 gfx_ibl_refresh_test(gX_RendererGFX *gfx)
{
    const UpdateEnv *env = Update_Env();
    if (!env->iblRefreshTestSet || maindata.frameCount != 25) return;
    gfx->sky.density = env->iblRefreshTestDensity;
    gX_TraceLog(gX_LOG_NOTICE, "IBL_REFRESH_TEST: density=%.3f",
        gfx->sky.density);
}

static gX_I0 gfx_ibl_refresh_update(gX_RendererGFX *gfx)
{
    if (!gfx->state.ENABLE_ENV_AMBIENT
        || !gfx->state.ENABLE_PROCEDURAL_SKY) return;
    //ai: P1-7 — deterministic refresh probe for the atomic-pair gate.
    {
        const UpdateEnv *env = Update_Env();
        if (env->iblForceSet && gfx->ibl.ready
            && maindata.frameCount == env->iblForceFrame)
        {
            gfx->ibl.refreshRequested = 1;
            gfx->ibl.refreshPending = 0;
            gfx->ibl.refreshFrame = maindata.frameCount;
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "IBL_FORCE_REFRESH: frame=%llu",
                (unsigned long long)maindata.frameCount);
        }
    }
    gX_U64 hash = gfx_ibl_source_hash(gfx);
    gX_U64 frame = maindata.frameCount;
    if (!gfx->ibl.ready || gfx->ibl.sourceHash == 0) {
        gfx->ibl.sourceHash = hash;
        return;
    }
    if (hash != gfx->ibl.sourceHash) {
        gfx->ibl.sourceHash = hash;
        gfx->ibl.refreshPending = 1;
        gfx->ibl.refreshChangeFrame = frame;
        gfx->ibl.refreshSettleFrames = 0;
    } else if (gfx->ibl.refreshPending) {
        gfx->ibl.refreshSettleFrames++;
    }
    if (!gfx->ibl.refreshPending) return;
    if (!gfx_ibl_live_refresh_allowed()) {
        gfx->ibl.refreshPending = 0;
        return;
    }
    if (gfx->ibl.refreshFrame > 0
        && frame - gfx->ibl.refreshFrame < gX_GFX_IBL_REFRESH_MIN_FRAMES)
        return;
    gX_I1 overdue = gfx->ibl.refreshFrame > 0
        && frame - gfx->ibl.refreshFrame >= gX_GFX_IBL_REFRESH_MAX_HOLD;
    if (gfx->ibl.refreshSettleFrames < gX_GFX_IBL_REFRESH_SETTLE_FRAMES
        && !overdue) return;
    //ai: double-buffered refresh — keep the previous irradiance/prefilter
    //   pair bound while the replacement is generated. The sky cube is
    //   recaptured first; the generation block below swaps the maps only
    //   after the new pair is complete, so a live sky/sun edit never falls
    //   back to the dummy cubemap for a frame.
    gfx->ibl.skyCubeReady = 0;
    gfx->ibl.refreshRequested = 1;
    gfx->ibl.refreshPending = 0;
    gfx->ibl.refreshFrame = frame;
    gfx->ibl.refreshCount++;
    gX_TraceLog_GFX(gX_LOG_NOTICE,
        "IBL refresh invalidated (count=%d; previous maps retained)",
        gfx->ibl.refreshCount);
}

//opencode: keep an opted-in fog/void color link live across editor tabs.
//ai: refresh the active TAA safety-uniform location together with the matrix locations on reload.
//ai: cache GTAO/SSGI authored normal-separation bias uniforms alongside radius.
//ai: detect GTAO/SSGI activation and algorithm transitions before clearing temporal targets.
//ai: cache SSGI's exact hasVelocity uniform so its accumulation pass can reproject history.
//ai: load the shared velocity pass whenever temporal GTAO is active.
//[ai: idea=GX-I366] translated scene and camera-travel-aware sun/CSM projection helpers.
typedef struct gfx_shadow_basis
{
    gX_F32v3 dir;
    gX_F32v3 right;
    gX_F32v3 up;
} gfx_shadow_basis;

typedef struct gfx_shadow_bounds
{
    gX_F32 minRight;
    gX_F32 maxRight;
    gX_F32 minUp;
    gX_F32 maxUp;
    gX_F32 minDepth;
    gX_F32 maxDepth;
    gX_I1 any;
} gfx_shadow_bounds;

typedef struct gfx_shadow_volume
{
    gX_F32v3 target;
    gX_F32 size;
    gX_F32 nearPlane;
    gX_F32 farPlane;
} gfx_shadow_volume;

static gX_I1 gfx_shadow_normalize(gX_F32v3 value, gX_F32v3 *out)
{
    gX_F32 length = sqrtf(value.x * value.x + value.y * value.y
        + value.z * value.z);
    if (!(length > 1e-6f) || !isfinite(length)) return 0;
    out->x = value.x / length;
    out->y = value.y / length;
    out->z = value.z / length;
    return 1;
}

static gX_I1 gfx_shadow_basis_build(gX_F32v3 lightDir, gfx_shadow_basis *basis)
{
    if (!basis) return 0;
    gX_F32v3 dir;
    if (!gfx_shadow_normalize(lightDir, &dir)) return 0;
    gX_F32v3 upRef = {0.0f, 1.0f, 0.0f};
    if (fabsf(dir.y) > 0.99f) upRef = (gX_F32v3){0.0f, 0.0f, 1.0f};
    gX_F32v3 right = {
        dir.y * upRef.z - dir.z * upRef.y,
        dir.z * upRef.x - dir.x * upRef.z,
        dir.x * upRef.y - dir.y * upRef.x};
    if (!gfx_shadow_normalize(right, &right)) return 0;
    gX_F32v3 up = {
        right.y * dir.z - right.z * dir.y,
        right.z * dir.x - right.x * dir.z,
        right.x * dir.y - right.y * dir.x};
    basis->dir = dir;
    basis->right = right;
    basis->up = up;
    return 1;
}

static gX_I0 gfx_shadow_bounds_reset(gfx_shadow_bounds *bounds)
{
    if (!bounds) return;
    bounds->minRight = 1e30f;
    bounds->maxRight = -1e30f;
    bounds->minUp = 1e30f;
    bounds->maxUp = -1e30f;
    bounds->minDepth = 1e30f;
    bounds->maxDepth = -1e30f;
    bounds->any = 0;
}

static gX_I0 gfx_shadow_bounds_add(gfx_shadow_bounds *bounds,
    const gfx_shadow_basis *basis, gX_F32v3 point)
{
    if (!bounds || !basis) return;
    gX_F32 right = point.x * basis->right.x + point.y * basis->right.y
        + point.z * basis->right.z;
    gX_F32 up = point.x * basis->up.x + point.y * basis->up.y
        + point.z * basis->up.z;
    gX_F32 depth = point.x * basis->dir.x + point.y * basis->dir.y
        + point.z * basis->dir.z;
    if (!bounds->any)
    {
        bounds->minRight = right;
        bounds->maxRight = right;
        bounds->minUp = up;
        bounds->maxUp = up;
        bounds->minDepth = depth;
        bounds->maxDepth = depth;
        bounds->any = 1;
        return;
    }
    if (right < bounds->minRight) bounds->minRight = right;
    if (right > bounds->maxRight) bounds->maxRight = right;
    if (up < bounds->minUp) bounds->minUp = up;
    if (up > bounds->maxUp) bounds->maxUp = up;
    if (depth < bounds->minDepth) bounds->minDepth = depth;
    if (depth > bounds->maxDepth) bounds->maxDepth = depth;
}

static gX_I0 gfx_shadow_bounds_union_depth(gfx_shadow_bounds *bounds,
    const gfx_shadow_bounds *other)
{
    if (!bounds || !other || !other->any) return;
    if (!bounds->any)
    {
        *bounds = *other;
        return;
    }
    if (other->minDepth < bounds->minDepth)
        bounds->minDepth = other->minDepth;
    if (other->maxDepth > bounds->maxDepth)
        bounds->maxDepth = other->maxDepth;
}

static gX_I1 gfx_shadow_volume_finish(const gfx_shadow_basis *basis,
    const gfx_shadow_bounds *bounds, gfx_shadow_volume *volume)
{
    if (!basis || !bounds || !volume || !bounds->any) return 0;
    gX_F32 midRight = (bounds->minRight + bounds->maxRight) * 0.5f;
    gX_F32 midUp = (bounds->minUp + bounds->maxUp) * 0.5f;
    gX_F32 midDepth = (bounds->minDepth + bounds->maxDepth) * 0.5f;
    gX_F32 halfRight = (bounds->maxRight - bounds->minRight) * 0.5f;
    gX_F32 halfUp = (bounds->maxUp - bounds->minUp) * 0.5f;
    gX_F32 halfDepth = (bounds->maxDepth - bounds->minDepth) * 0.5f;
    gX_F32 maxLateral = fmaxf(halfRight, halfUp);
    if (!isfinite(midRight) || !isfinite(midUp) || !isfinite(midDepth)
        || !isfinite(maxLateral) || !isfinite(halfDepth)) return 0;
    if (halfRight < 0.0f || halfUp < 0.0f || halfDepth < 0.0f) return 0;
    gX_F32 lateralPadding = fmaxf(0.1f, maxLateral * 0.05f);
    gX_F32 depthPadding = fmaxf(0.1f, halfDepth * 0.05f);
    gX_F32 lateral = maxLateral + lateralPadding;
    gX_F32 depthHalf = halfDepth + depthPadding;
    if (!(lateral > 0.0f) || !(depthHalf > 0.0f)) return 0;
    volume->target.x = basis->right.x * midRight + basis->up.x * midUp
        + basis->dir.x * midDepth;
    volume->target.y = basis->right.y * midRight + basis->up.y * midUp
        + basis->dir.y * midDepth;
    volume->target.z = basis->right.z * midRight + basis->up.z * midUp
        + basis->dir.z * midDepth;
    volume->size = lateral;
    volume->nearPlane = 0.05f;
    volume->farPlane = depthHalf * 2.0f;
    return 1;
}

static gX_I1 gfx_shadow_slice_bounds(gX_F32v3 cameraPosition,
    gX_F32v3 cameraTarget, gX_F32v3 cameraUp, gX_F32 fovyDegrees,
    gX_F32 aspect, gX_F32 nearDepth, gX_F32 farDepth,
    const gfx_shadow_basis *basis, gfx_shadow_bounds *bounds)
{
    if (!basis || !bounds) return 0;
    if (!(aspect > 0.0f) || !isfinite(aspect)) return 0;
    if (!(fovyDegrees > 0.0f) || fovyDegrees >= 180.0f
        || !isfinite(fovyDegrees)) return 0;
    if (!(nearDepth > 0.0f) || !(farDepth > nearDepth)
        || !isfinite(nearDepth) || !isfinite(farDepth)) return 0;
    gX_F32v3 forwardInput = {
        cameraTarget.x - cameraPosition.x,
        cameraTarget.y - cameraPosition.y,
        cameraTarget.z - cameraPosition.z};
    gX_F32v3 forward;
    if (!gfx_shadow_normalize(forwardInput, &forward)) return 0;
    gX_F32v3 upHint = cameraUp;
    if (!gfx_shadow_normalize(upHint, &upHint))
        upHint = (gX_F32v3){0.0f, 1.0f, 0.0f};
    gX_F32v3 right = {
        forward.y * upHint.z - forward.z * upHint.y,
        forward.z * upHint.x - forward.x * upHint.z,
        forward.x * upHint.y - forward.y * upHint.x};
    if (!gfx_shadow_normalize(right, &right))
    {
        upHint = fabsf(forward.y) > 0.99f
            ? (gX_F32v3){0.0f, 0.0f, 1.0f}
            : (gX_F32v3){0.0f, 1.0f, 0.0f};
        right = (gX_F32v3){
            forward.y * upHint.z - forward.z * upHint.y,
            forward.z * upHint.x - forward.x * upHint.z,
            forward.x * upHint.y - forward.y * upHint.x};
        if (!gfx_shadow_normalize(right, &right)) return 0;
    }
    gX_F32v3 up = {
        right.y * forward.z - right.z * forward.y,
        right.z * forward.x - right.x * forward.z,
        right.x * forward.y - right.y * forward.x};
    if (!gfx_shadow_normalize(up, &up)) return 0;
    gX_F32 tanHalf = tanf(fovyDegrees * 0.5f * gX_DEG2RAD);
    if (!(tanHalf > 0.0f) || !isfinite(tanHalf)) return 0;
    for (gX_I32 di = 0; di < 2; di++)
    {
        gX_F32 depth = di == 0 ? nearDepth : farDepth;
        gX_F32 halfH = depth * tanHalf;
        gX_F32 halfW = halfH * aspect;
        gX_F32v3 center = {
            cameraPosition.x + forward.x * depth,
            cameraPosition.y + forward.y * depth,
            cameraPosition.z + forward.z * depth};
        for (gX_I32 sx = -1; sx <= 1; sx += 2)
        {
            for (gX_I32 sy = -1; sy <= 1; sy += 2)
            {
                gX_F32v3 point = {
                    center.x + right.x * halfW * (gX_F32)sx
                        + up.x * halfH * (gX_F32)sy,
                    center.y + right.y * halfW * (gX_F32)sx
                        + up.y * halfH * (gX_F32)sy,
                    center.z + right.z * halfW * (gX_F32)sx
                        + up.z * halfH * (gX_F32)sy};
                gfx_shadow_bounds_add(bounds, basis, point);
            }
        }
    }
    return 1;
}

//[ai: idea=GX-I366] fit sun/CSM volumes to rotated/translated scene and camera frustum slices.
gX_I0 gX_RendererGFX_Update(gX_RendererGFX *gfx)
{
    const UpdateEnv *env = Update_Env();
    {
        static gX_I1 consoleMaxApplied = 0;
        if (env->consoleMax && !consoleMaxApplied)
        {
            if (env->consoleMaxFull)
                gX_RendererGFX_ConsoleMaxFull_Apply(gfx);
            else
                gX_RendererGFX_ConsoleMax_Apply(gfx);
            consoleMaxApplied = 1;
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "GX_CONSOLE_MAX: max preset applied");
        }
    }
    glass_test_move(gfx);
    mirror_pair_test_move(gfx);
    sky_test_edit(gfx);
    water_refraction_test_toggle(gfx);
    water_refraction_test_transition(gfx);
    gfx_ibl_refresh_test(gfx);
    if (gfx->fog.matchVoidColor) gfx->fog.color = gfx->sky.color;
    //opencode: interactive showcase controller (--showcase) — orbit camera,
    //   effect hotkeys, model focus. Runs before the frame's rendering.
    extern gX_I0 gX_Showcase_Update(gX_RendererGFX *gfx);
    gX_Showcase_Update(gfx);
    fog_view_test_edit();
    taa_test_off_from(gfx);
#ifndef GX_LEAN_RELEASE
    cutout_shadow_test_on_from(gfx);
    cookies_test_off_from(gfx);
    autoexposure_test_reset_from(gfx);
#endif
    //ai: deterministic Raw-display probe for display/comparison gates.
    {
        if (env->rawSet)
            gfx->state.ENABLE_RAW_OUTPUT = (gX_I1)env->rawValue;
        //ai: GX-I195 — composite grading probes need the non-Neutral display
        //   transform; Neutral deliberately skips vignette/grading.
        if (env->neutralSet)
            gfx->state.ENABLE_NEUTRAL_DISPLAY = (gX_I1)env->neutralValue;
        //ai: deterministic LED-cluster A/B hook for the cluster gate.
        if (env->ledClusterSet)
            gfx->state.ENABLE_LED_CLUSTER = (gX_I1)env->ledClusterValue;
    }
#ifndef GX_LEAN_RELEASE
    gfx_low_gpu_preview_step(gfx);
#endif

    //opencode: flush deferred shader hot-reload swaps at frame start — swaps
    //   queued during the previous DrawTo (deferred so the old program is never
    //   deleted while bound mid-pass) are applied here, before any rendering
    extern gX_I0 gX_Shader_Compiler_FlushDeferredSwaps(gX_I0);
    gX_Shader_Compiler_FlushDeferredSwaps();

    //opencode: file-scope one-shot flags — reset on RELOAD so freshly recreated
    //   SSAO maps get re-cleared after a resize
    static gX_I1 ssaoCleared = false;

    //ai: GX-I171 sampler-transition witness — replay explicit filter/bias
    //    steps on the same live objects so anisotropy reset and LOD-bias
    //    replay are observable. Diagnostic only; unset in normal runs.
    {
        static const gX_I8 *filterCursor = NULL;
        static gX_I1 filterStarted = false;
        static gX_I1 filterDone = false;
        static const gX_I8 *biasCursor = NULL;
        static gX_I1 biasStarted = false;
        static gX_I1 biasDone = false;
        const gX_I8 *filterSteps = (env->filterStepsSet && !filterDone)
            ? (const gX_I8 *)filterStepsOwned : NULL;
        if (filterSteps && filterSteps[0])
        {
            gX_I1 waiting = 0;
            if (!filterStarted) {
                filterCursor = filterSteps;
                filterStarted = true;
            }
            gX_I32 value = 0;
            gX_I32 at = 0;
            gX_I32 used = 0;
            while (filterCursor && *filterCursor
                && sscanf((const char *)filterCursor, "%d@%d%n",
                    &value, &at, &used) == 2) {
                if ((gX_I32)maindata.frameCount < at)
                {
                    waiting = 1;
                    break;
                }
                gfx->state.textureFilter = value;
                gX_RendererGFX_Textures_ApplyFilter(gfx);
                gX_TraceLog_GFX(gX_LOG_NOTICE,
                    "TEXTURE_FILTER_STEP: filter=%d at=%llu", value,
                    (unsigned long long)maindata.frameCount);
                filterCursor += used;
                if (*filterCursor == ',') filterCursor++;
                else filterDone = true;
            }
            if (filterCursor && !*filterCursor) filterDone = true;
            else if (!filterDone && !waiting) filterDone = true;
            if (filterDone && filterStepsOwned)
            {
                free(filterStepsOwned);
                filterStepsOwned = NULL;
                filterCursor = NULL;
            }
        }
        const gX_I8 *biasSteps = (env->biasStepsSet && !biasDone)
            ? (const gX_I8 *)biasStepsOwned : NULL;
        if (biasSteps && biasSteps[0])
        {
            gX_I1 waiting = 0;
            if (!biasStarted) {
                biasCursor = biasSteps;
                biasStarted = true;
            }
            gX_F32 value = 0.0f;
            gX_I32 at = 0;
            gX_I32 used = 0;
            while (biasCursor && *biasCursor
                && sscanf((const char *)biasCursor, "%f@%d%n",
                    &value, &at, &used) == 2) {
                if ((gX_I32)maindata.frameCount < at)
                {
                    waiting = 1;
                    break;
                }
                gfx->state.mipmapBias = value;
                gX_RendererGFX_Textures_ApplyFilter(gfx);
                gX_TraceLog_GFX(gX_LOG_NOTICE,
                    "TEXTURE_BIAS_STEP: bias=%.4f at=%llu", value,
                    (unsigned long long)maindata.frameCount);
                biasCursor += used;
                if (*biasCursor == ',') biasCursor++;
                else biasDone = true;
            }
            if (biasCursor && !*biasCursor) biasDone = true;
            else if (!biasDone && !waiting) biasDone = true;
            if (biasDone && biasStepsOwned)
            {
                free(biasStepsOwned);
                biasStepsOwned = NULL;
                biasCursor = NULL;
            }
        }
    }

    //opencode: detect texture filter changes and re-apply to all loaded textures
    {
        static gX_I32 prevFilter = gX_TEXTURE_FILTER_BILINEAR;
        static gX_F32 prevLodBias = 0.0f;
        if (gfx->state.textureFilter != prevFilter || fabsf(gfx->state.mipmapBias - prevLodBias) > 0.001f) {
            gX_RendererGFX_Textures_ApplyFilter(gfx);
            prevFilter = gfx->state.textureFilter;
            prevLodBias = gfx->state.mipmapBias;
        }
    }

    //opencode: detect quality preset change — cascades to dependent fields.
    //   Individual change detectors (textureFilter, shaderQuality, msaaLevel,
    //   mipmapBias) pick up the cascaded values and trigger their own updates.
    {
        static gX_I32 prevPreset = 0;
        if (gfx->state.qualityPreset != prevPreset) {
            gX_RendererGFX_ApplyQualityPreset(gfx);
            prevPreset = gfx->state.qualityPreset;
            gX_TraceLog_GFX(gX_LOG_NOTICE, "qualityPreset=%d cascaded to filter=%d shader=%d msaa=%d lod=%.1f",
                prevPreset, gfx->state.textureFilter, gfx->state.shaderQuality,
                gfx->state.msaaLevel, gfx->state.mipmapBias);
        }
    }

    //opencode: detect MSAA level change — recreate MSAA FBO
    {
        static gX_I32 prevMsaa = 0;
        if (gfx->state.msaaLevel != prevMsaa) {
            gX_RendererGFX_MSAA_Create(gfx);
            prevMsaa = gfx->state.msaaLevel;
            gX_TraceLog_GFX(gX_LOG_NOTICE, "msaaLevel changed from %d to %d", prevMsaa, gfx->state.msaaLevel);
        }
    }

    //opencode: detect shader quality change — cascade to runtime feature toggles,
    //   then trigger reload on all GFX shaders so the compile-time QUALITY gates
    //   (standard.frag #if QUALITY >= N) are regenerated with the new level.
    {
        static gX_I32 prevQuality = 0;
        //opencode: PBR requires the QUALITY >= 1 shader path. Raise before
        //   the change test so a preset that loads at LOW (or a runtime PBR
        //   toggle) always forces the shader reload, even when prevQuality
        //   already reads 1 from an earlier transition.
        gX_I1 pbrForced = 0;
        gX_I1 lowGpuPreview = 0;
#ifndef GX_LEAN_RELEASE
        lowGpuPreview = gX_RendererGFX_LowGpuPreview_Enabled();
#endif
        if (gfx->state.shaderQuality < 1 && !lowGpuPreview) {
            gX_I1 pbrWanted = 0;
            GX_HEAP_FOREACH(gfx->models, gX_RendererGFX_Model, pbrModel) {
                if (pbrModel->params.usePBR) pbrWanted = 1;
            }
            if (pbrWanted) {
                gfx->state.qualityPreset = 1;
                gfx->state.shaderQuality = 1;
                pbrForced = 1;
                gX_TraceLog_GFX(gX_LOG_NOTICE,
                    "PBR model requires MEDIUM quality — raised qualityPreset/shaderQuality to 1");
            }
        }
        if (gfx->state.shaderQuality != prevQuality || pbrForced) {
            gX_I32 q = gfx->state.shaderQuality;
            //opencode: cascade quality to CPU-side state so it matches shader QUALITY gates
            if (q <= 0) {
                // LOW: force Phong path, disable parallax/rim/detail/refraction/SSAO.
                //   The force is snapshot-guarded (M6): Q-cycling LOW->HIGH used
                //   to leave every model Phong permanently (no restore path).
                gfx->state.ENABLE_MAP_PARALLAX = 0;
                gfx->state.ENABLE_RIM = 0;
                gfx->state.ENABLE_DETAIL = 0;
                //opencode: SSAO is a scene feature, not a shader-quality
                //   detail level; the cascade must not silently turn it off
                //   (or back on for the PBR auto-raise) and change HDR needs.
                GX_HEAP_FOREACH(gfx->models, gX_RendererGFX_Model, m) {
                    if (m->loaded) {
                        if (!m->qualitySaved) {
                            m->savedUsePBR = m->params.usePBR;
                            m->savedParallaxMode = m->params.parallaxMode;
                            m->qualitySaved = 1;
                        }
                        m->params.usePBR = 0;
                    }
                }
            } else {
                // MEDIUM/HIGH: enable PBR features (disabled by LOW above)
                gfx->state.ENABLE_MAP_PARALLAX = 1;
                gfx->state.ENABLE_RIM = 1;
                gfx->state.ENABLE_DETAIL = 1;
                //opencode: SSAO is scene-authored; quality never enables it.
                // MEDIUM/HIGH does NOT force usePBR=1 — per-model usePBR is set by the
                // scene and should be preserved. The shader's #if QUALITY >= 1 gates
                // handle Fresnel, rim, detail, and refraction. PBR-only models already
                // have usePBR=1 from their scene setup; Phong-only models stay Phong
                // to avoid the GGX distribution blowing up at low roughness values.
                //opencode: M6 - restore any LOW/MEDIUM snapshot first (Q-cycle
                //   return to HIGH must undo the force/cap above).
                GX_HEAP_FOREACH(gfx->models, gX_RendererGFX_Model, m) {
                    if (m->loaded && m->qualitySaved) {
                        m->params.usePBR = m->savedUsePBR;
                        m->params.parallaxMode = m->savedParallaxMode;
                        m->qualitySaved = 0;
                    }
                }
                if (q <= 1) {
                    // MEDIUM: cap parallaxMode at 1 (steep+POM, no self-shadow).
                    //   Snapshot-guarded like LOW: the cap restores on HIGH.
                    GX_HEAP_FOREACH(gfx->models, gX_RendererGFX_Model, m) {
                        if (m->loaded && m->params.parallaxMode >= 2) {
                            if (!m->qualitySaved) {
                                m->savedUsePBR = m->params.usePBR;
                                m->savedParallaxMode = m->params.parallaxMode;
                                m->qualitySaved = 1;
                            }
                            m->params.parallaxMode = 1;
                        }
                    }
                }
            }
            gX_TraceLog_GFX(gX_LOG_NOTICE, "shaderQuality=%d cascaded to %d models, parallax=%d rim=%d detail=%d ssao=%d",
                q, gfx->models.amount,
                gfx->state.ENABLE_MAP_PARALLAX,
                gfx->state.ENABLE_RIM,
                gfx->state.ENABLE_DETAIL,
                gfx->state.ENABLE_SSAO);
            gfx->shader.reload = true;
            gfx->depth.reload = true;
            gfx->depthVisualizer.reload = true;
            gfx->proceduralSky.reload = true;
            gfx->pointDepth.shader.reload = true;
            // Bloom sub-shaders
            gfx->bloom.extractShader.reload = true;
            gfx->bloom.blurHShader.reload = true;
            gfx->bloom.blurVShader.reload = true;
            gfx->bloom.compositeShader.reload = true;
            gfx->bloom.tonemapShader.reload = true;
            // DOF sub-shaders
            gfx->dof.cocShader.reload = true;
            gfx->dof.blurShader.reload = true;
            gfx->dof.compositeShader.reload = true;
            // Motion blur, TAA, SSR, SSAO
            gfx->motionBlur.shader.reload = true;
            gfx->taa.resolveShader.reload = true;
            gfx->ssr.shader.reload = true;
            gfx->ssao.blurShader.reload = true;
            // IBL shaders
            gfx->ibl.brdfShader.reload = true;
            gfx->ibl.irradianceShader.reload = true;
            gfx->ibl.prefilterShader.reload = true;
            // Godray shaders
            gfx->godray.genShader.reload = true;
            // Fog volume shaders
            gfx->fogVolume.genShader.reload = true;
            gfx->fogVolume.blendShader.reload = true;
            // Lens flare shader
            gfx->lensflare.shader.reload = true;
            // Aperture diffraction shader
            gfx->diffraction.shader.reload = true;
            //opencode: include every lazily-enabled shader in quality reloads
            gfx->fxaaShader.reload = true;
            //opencode: reload the experimental palette shader only when active.
            if (env->paletteActive)
                gfx->paletteShader.reload = true;
            //opencode: reload the experimental interlace shader only when active.
            if (env->interlaceActive)
                gfx->interlaceShader.reload = true;
            if (gfx->transparentBackground)
                gfx->alphaMaskShader.reload = true;
            gfx->ssr.hizShader.reload = true;
            gfx->ssao.gtaoShader.reload = true;
            gfx->ssao.gtaoAccumShader.reload = true;
            gfx->ssao.ssgiShader.reload = true;
            gfx->ssao.ssgiBlurShader.reload = true;
            gfx->ssao.ssgiAccumShader.reload = true;
            gfx->velocity.shader.reload = true;
            gfx->terrain.depthShader.reload = true;
            gfx->terrain.velShader.reload = true;
            gfx->contact.genShader.reload = true;
            gfx->bloom.luminanceShader.reload = true;
            gX_TraceLog_GFX(gX_LOG_NOTICE, "shaderQuality changed from %d to %d — triggering reload of all GFX shaders",
                prevQuality, gfx->state.shaderQuality);
            prevQuality = gfx->state.shaderQuality;
        }
    }

    //opencode: reload RTs on resolution change
    if (gfx->state.RELOAD && maindata.backendLoaded)
    {
        gfx->state.RELOAD = false;
        GX_GFX_RT_RELOAD(gfx, motionBlur.map);
        gfx->motionBlur.map.wrapper.width = maindata.renderWidth;
        gfx->motionBlur.map.wrapper.height = maindata.renderHeight;

        //opencode: reload CSM array texture (recreate on resize)
        if (gfx->csm.arrayTexId > 0) {
            gX_RHI_Tex_Delete(gfx->csm.arrayTexId);
            gfx->csm.arrayTexId = 0;
        }
        if (gfx->csm.fboId > 0) {
            gX_RHI_FBO_Delete(gfx->csm.fboId);
            gfx->csm.fboId = 0;
        }
        gfx->csm.map.wrapper.loadingState.loaded = false;
        gfx->csm.inited = false;

        gX_RendererGFX_RT_ReloadSized(&gfx->taa.historyMap,
            (gX_U32)maindata.renderWidth, (gX_U32)maindata.renderHeight);
        gX_RendererGFX_RT_ReloadSized(&gfx->taa.resolveMap,
            (gX_U32)maindata.renderWidth, (gX_U32)maindata.renderHeight);
        //opencode: v0.1.38 — velocity buffer follows render resolution
        //ai: G09 — unload the old velocity tuple before the next load; a bare
        //    loaded=false would orphan its FBO/color/depth handles.
        gX_RendererGFX_RT_ReloadSized(&gfx->velocity.map,
            (gX_U32)maindata.renderWidth, (gX_U32)maindata.renderHeight);
        gfx->velocity.hasPrevVP = false; //opencode: camera jump on resize
        gfx->velocity.writtenFrame = 0;
        gX_RendererGFX_TemporalHistory_Reset(&gfx->taa.temporal);
        gfx->taa.jitter = (gX_F32v2){0.0f, 0.0f};
        gfx->taa.prevJitter = (gX_F32v2){0.0f, 0.0f};

        gX_RendererGFX_RT_ReloadSized(&gfx->dof.cocMap,
            (gX_U32)maindata.renderWidth, (gX_U32)maindata.renderHeight);
        gX_U32 dofDivisor = 1;
        if (env->dofRes == 1) dofDivisor = 2;
        if (env->dofRes >= 2) dofDivisor = 4;
        gX_RendererGFX_RT_ReloadSized(&gfx->dof.blurMap,
            (gX_U32)maindata.renderWidth / dofDivisor,
            (gX_U32)maindata.renderHeight / dofDivisor);
        gX_RendererGFX_RT_ReloadSized(&gfx->dof.blurPing,
            (gX_U32)maindata.renderWidth / dofDivisor,
            (gX_U32)maindata.renderHeight / dofDivisor);
        if (dofDivisor > 1)
            gX_RendererGFX_RT_ReloadSized(&gfx->dof.compositeMap,
                (gX_U32)maindata.renderWidth, (gX_U32)maindata.renderHeight);

        //opencode: two-mirror feedback RTs stay half-res across resizes.
        gX_RendererGFX_RT_ReloadSized(&gfx->mirror.freshB,
            (gX_U32)maindata.renderWidth / 2, (gX_U32)maindata.renderHeight / 2);
        gX_RendererGFX_RT_ReloadSized(&gfx->mirror.histA,
            (gX_U32)maindata.renderWidth / 2, (gX_U32)maindata.renderHeight / 2);
        gX_RendererGFX_RT_ReloadSized(&gfx->mirror.histB,
            (gX_U32)maindata.renderWidth / 2, (gX_U32)maindata.renderHeight / 2);

        gX_RendererGFX_RenderTexture *bloomRTs[] = {
            &gfx->bloom.hdrScene, &gfx->bloom.extract, &gfx->bloom.ping,
            &gfx->bloom.pong, &gfx->bloom.hdrComposite, &gfx->bloom.scene
        };
        for (gX_U32 i = 0; i < 6; i++)
        {
            if (bloomRTs[i]->wrapper.loadingState.loaded) gX_RendererGFX_RenderTexture_Unload(bloomRTs[i]);
            bloomRTs[i]->wrapper.loadingState.loaded = false;
            bloomRTs[i]->wrapper.loadingState.loadAsap = true;
            //opencode: restore HDR flag — Unload doesn't clear it but be explicit on reload.
            bloomRTs[i]->hdr = true;
        }
        // Update dimensions
        gfx->bloom.hdrScene.wrapper.width  = maindata.renderWidth;
        gfx->bloom.hdrScene.wrapper.height = maindata.renderHeight;
        gfx->bloom.extract.wrapper.width   = maindata.renderWidth / 2;
        gfx->bloom.extract.wrapper.height  = maindata.renderHeight / 2;
        gfx->bloom.ping.wrapper.width      = maindata.renderWidth / 2;
        gfx->bloom.ping.wrapper.height     = maindata.renderHeight / 2;
        gfx->bloom.pong.wrapper.width      = maindata.renderWidth / 2;
        gfx->bloom.pong.wrapper.height     = maindata.renderHeight / 2;
        gfx->bloom.hdrComposite.wrapper.width  = maindata.renderWidth;
        gfx->bloom.hdrComposite.wrapper.height = maindata.renderHeight;
        gfx->bloom.scene.wrapper.width     = maindata.renderWidth;
        gfx->bloom.scene.wrapper.height    = maindata.renderHeight;
        //ai: opt-in pre-bloom SSR scene copy; load lazily only when active.
        if (gfx->bloom.ssrScene.wrapper.loadingState.loaded)
            gX_RendererGFX_RenderTexture_Unload(&gfx->bloom.ssrScene);
        gfx->bloom.ssrScene.wrapper.loadingState.loaded = false;
        gfx->bloom.ssrScene.wrapper.loadingState.loadAsap = false;
        gfx->bloom.ssrScene.hdr = true;
        gfx->bloom.ssrScene.colorOnly = 1;
        gfx->bloom.ssrScene.wrapper.width  = maindata.renderWidth;
        gfx->bloom.ssrScene.wrapper.height = maindata.renderHeight;

        GX_GFX_RT_RELOAD(gfx, godray.genMap);
        gfx->godray.genMap.wrapper.width = maindata.renderWidth / 2;
        gfx->godray.genMap.wrapper.height = maindata.renderHeight / 2;

        GX_GFX_RT_RELOAD(gfx, fogVolume.genMap);
        gfx->fogVolume.genMap.wrapper.width = maindata.renderWidth / 2;
        gfx->fogVolume.genMap.wrapper.height = maindata.renderHeight / 2;
        gfx->fogVolume.genFrame = 0;
        gfx->fogVolume.genWriter = 0;
        gfx->fogVolume.genTexId = 0;

        GX_GFX_RT_RELOAD(gfx, diffraction.map);
        gfx->diffraction.map.wrapper.width = maindata.renderWidth / 2;
        gfx->diffraction.map.wrapper.height = maindata.renderHeight / 2;

        //opencode: E-5 — 7 RTs were missing from the resize handler and kept
        //   stale dimensions after a window resize (RenderTexture_Update only
        //   loads, never resizes): planar reflection, SSR map, SSAO
        //   map + blur (half-res), refraction background, sceneColorLDR.
        GX_GFX_RT_RELOAD(gfx, reflection.planar);
        gfx->reflection.planar.wrapper.width = maindata.renderWidth;
        gfx->reflection.planar.wrapper.height = maindata.renderHeight;
        if (gfx->reflection.planarOwnerEnabled) {
            GX_GFX_RT_RELOAD(gfx, reflection.planarOwner);
            gfx->reflection.planarOwner.wrapper.width = maindata.renderWidth;
            gfx->reflection.planarOwner.wrapper.height = maindata.renderHeight;
            gfx->reflection.planarOwnerFrame = 0;
        }
        for (gX_I32 plane = 0; plane < GFX_PLANAR_MAX; plane++) {
            gfx->reflection.planarCoverageFrame[plane] = 0;
            gfx->reflection.planarCaptureFrame[plane] = 0;
            gfx->reflection.planarCaptureGeneration[plane] = 0;
        }
        GX_GFX_RT_RELOAD(gfx, ssr.map);
        {
            gX_I32 ssrDivisor = gfx->ssr.resolutionDivisor;
            if (ssrDivisor != 2 && ssrDivisor != 4) ssrDivisor = 1;
            gfx->ssr.map.wrapper.width = maindata.renderWidth / (gX_U32)ssrDivisor;
            gfx->ssr.map.wrapper.height = maindata.renderHeight / (gX_U32)ssrDivisor;
        }
        gfx->ssr.mapFrame = 0;
        gfx->ssr.resolveFrame = 0;
        if (gfx->ssr.normalBufferEnabled) {
            GX_GFX_RT_RELOAD(gfx, ssr.normalMap);
            gfx->ssr.normalMap.wrapper.width = maindata.renderWidth;
            gfx->ssr.normalMap.wrapper.height = maindata.renderHeight;
        }
        gfx->ssr.normalMapFrame = 0;
        if (gfx->ssr.materialBufferEnabled) {
            GX_GFX_RT_RELOAD(gfx, ssr.materialMap);
            gfx->ssr.materialMap.wrapper.width = maindata.renderWidth;
            gfx->ssr.materialMap.wrapper.height = maindata.renderHeight;
        }
        gfx->ssr.materialMapFrame = 0;
        if (gfx->ssr.sourceMapEnabled) {
            GX_GFX_RT_RELOAD(gfx, ssr.sourceMap);
            gfx->ssr.sourceMap.wrapper.width = maindata.renderWidth;
            gfx->ssr.sourceMap.wrapper.height = maindata.renderHeight;
            gfx->ssr.sourceMapFrame = 0;
        }
        GX_GFX_RT_RELOAD(gfx, ssao.map);
        gfx->ssao.map.wrapper.width = maindata.renderWidth / 2;
        gfx->ssao.map.wrapper.height = maindata.renderHeight / 2;
        GX_GFX_RT_RELOAD(gfx, ssao.blurMap);
        gfx->ssao.blurMap.wrapper.width = maindata.renderWidth / 2;
        gfx->ssao.blurMap.wrapper.height = maindata.renderHeight / 2;
        //ai: P2 — contact is a half-res late producer; a resize must drop the
        //    old map and its frame stamp before the next forward pass.
        GX_GFX_RT_RELOAD(gfx, contact.map);
        gfx->contact.map.wrapper.width = maindata.renderWidth / 2;
        gfx->contact.map.wrapper.height = maindata.renderHeight / 2;
        gfx->contact.mapFrame = 0;
#ifndef GX_LEAN_RELEASE
        if (env->contactTrace)
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "CONTACT_RESIZE: frame=%llu size=%ux%u mapFrame=0",
                (unsigned long long)maindata.frameCount,
                maindata.renderWidth / 2, maindata.renderHeight / 2);
#endif
        gX_RendererGFX_RT_ReloadSized(&gfx->ssao.gtaoAccumA,
            (gX_U32)maindata.renderWidth / 2, (gX_U32)maindata.renderHeight / 2);
        gX_RendererGFX_RT_ReloadSized(&gfx->ssao.gtaoAccumB,
            (gX_U32)maindata.renderWidth / 2, (gX_U32)maindata.renderHeight / 2);
        gfx->ssao.gtaoFinalTex = (gX_Texture){0};
        gfx->ssao.gtaoFinalEpoch = 0;
        gX_RendererGFX_TemporalHistory_Reset(&gfx->ssao.gtaoTemporal);
        gX_RendererGFX_RT_ReloadSized(&gfx->ssao.ssgiMap,
            (gX_U32)maindata.renderWidth / 2, (gX_U32)maindata.renderHeight / 2);
        gX_RendererGFX_RT_ReloadSized(&gfx->ssao.ssgiBlurMap,
            (gX_U32)maindata.renderWidth / 2, (gX_U32)maindata.renderHeight / 2);
        gX_RendererGFX_RT_ReloadSized(&gfx->ssao.ssgiAccumA,
            (gX_U32)maindata.renderWidth / 2, (gX_U32)maindata.renderHeight / 2);
        gX_RendererGFX_RT_ReloadSized(&gfx->ssao.ssgiAccumB,
            (gX_U32)maindata.renderWidth / 2, (gX_U32)maindata.renderHeight / 2);
        gfx->ssao.ssgiFinalTex = (gX_Texture){0};
        gfx->ssao.ssgiFinalFrame = 0;
        gX_RendererGFX_TemporalHistory_Reset(&gfx->ssao.ssgiTemporal);
        GX_GFX_RT_RELOAD(gfx, debugVis.refractionBg);
        gfx->debugVis.refractionBg.wrapper.width = maindata.renderWidth;
        gfx->debugVis.refractionBg.wrapper.height = maindata.renderHeight;
        if (gX_RendererGFX_GlassRecordAdmitted()) {
            GX_GFX_RT_RELOAD(gfx, debugVis.glassRecord);
            gfx->debugVis.glassRecord.wrapper.width = maindata.renderWidth;
            gfx->debugVis.glassRecord.wrapper.height = maindata.renderHeight;
        }
        gfx->debugVis.glassRecordFrame = 0;
        GX_GFX_RT_RELOAD(gfx, sceneColorLDR);
        gfx->sceneColorLDR.wrapper.width = maindata.renderWidth;
        gfx->sceneColorLDR.wrapper.height = maindata.renderHeight;

        //opencode: recreate the MSAA FBO at the new resolution — hdrMSAA is
        //   MSAA_Create-owned (excluded from the generic reload above, which
        //   would single-sample-allocate it); MSAA_Create destroys first.
        gX_RendererGFX_MSAA_Create(gfx);

        //opencode: reset one-shot state so freshly recreated RTs are re-cleared
        //   (TAA history, SSAO maps) and the SSR roughness texture is re-created
        //   and re-attached to the new hdrScene FBO (COLOR_ATTACHMENT1).
        ssaoCleared = false;

    }


    //opencode: deferred load sphere marker model
    if (!gfx->common.sphereMarkerLoaded && maindata.backendLoaded) {
        gfx->common.sphereMarkerLoaded = 1;
        gfx->common.sphereMarker = gX_Model_Load(GX_PATH("model", "primitive/sphere.glb"));
        if (!(gfx->common.sphereMarker.meshCount > 0)) gfx->common.sphereMarkerLoaded = 0;
        else gX_TraceLog_GFX(gX_LOG_NOTICE, "Sphere marker loaded (%u meshes)", gfx->common.sphereMarker.meshCount);
    }

    //opencode: populate the default demo scene (--gfx / --showcase) once the
    //   backend is up — models + point lights so the scene is not empty.
    //ai: battle and physics sandbox scenes own their heap content; the demo
    //   content must not be injected while they are the active scene.
    if (!gfx->common.demoSceneAdded && maindata.backendLoaded
        && maindata.masterIndex != gX_SCENE_BATTLE
        && maindata.masterIndex != gX_SCENE_PHYSICS) {
        gX_RendererGFX_Scene_AddDemoContent(gfx);
        gX_TraceLog_GFX(gX_LOG_NOTICE, "Demo scene content added (%u models, %u lights)",
            gfx->models.amount, gfx->lights.amount);
    }
#ifndef GX_LEAN_RELEASE
    gfx_low_gpu_preview_step(gfx);
#endif

    //opencode: auto-seat — once models finish loading, lift sunk models onto
    //   the support plane and push overlapping footprints apart (heap order,
    //   deterministic). Skipped for the pristine verification scenes
    //   (minimal/planar/reflectrow) and via GX_LAYOUT_NORESEAT=1.
    //   --layout-check instead verifies before/after and exits the loop.
    {
        extern gX_MainArguments arguments;
        static gX_I1 s_layoutDone = 0;
        if (!s_layoutDone && gfx->common.demoSceneAdded && maindata.backendLoaded) {
            gX_I1 pristine = (maindata.masterIndex == gX_SCENE_BATTLE
                || maindata.masterIndex == gX_SCENE_PHYSICS
                || arguments.showcaseMinimal || arguments.showcasePlanar
                || arguments.showcaseOffscreen
                || arguments.showcaseReflectRow || arguments.showcaseLedRow
                || arguments.showcaseY2K
                || arguments.showcaseForest || arguments.showcaseLake) ? 1 : 0;
            gX_I1 allLoaded = 1;
            gX_I1 anyValid = 0;
            {
                gX_RendererGFX_Model *mp = (gX_RendererGFX_Model*)gfx->models.data;
                for (gX_U32 mi = 0; mi < gfx->models.amount; mi++) {
                    if (!gfx->models.meta[mi].USED) continue;
                    if (!mp[mi].loaded) { allLoaded = 0; break; }
                    if (mp[mi].aabbValid) anyValid = 1;
                }
            }
            if ((allLoaded && anyValid) || maindata.frameCount > 600) {
                s_layoutDone = 1;
                if (arguments.layoutCheck) {
                    gX_F32 supY = gX_RendererGFX_Layout_SupportY(gfx);
                    gX_I32 before = gX_RendererGFX_Layout_Verify(gfx, supY);
                    gX_I32 moves = gX_RendererGFX_Layout_Reseat(gfx, supY);
                    gX_I32 after = gX_RendererGFX_Layout_Verify(gfx, supY);
                    gX_TraceLog(gX_LOG_WARNING, "LAYOUT_CHECK: before=%d moves=%d after=%d verdict=%s",
                        before, moves, after,
                        (before > 0 && after == 0) ? "PASS" : "FAIL");
                    maindata.loop = 0;
                } else if (!pristine && !env->layoutNoReseat)
                {
                    gX_F32 supY = gX_RendererGFX_Layout_SupportY(gfx);
                    gX_RendererGFX_Layout_Reseat(gfx, supY);
                }
            }
        }
    }

    //opencode: deferred load geometry demo shader + model
    if (!gfx->geoDemo.loaded && maindata.backendLoaded) {
        gfx->geoDemo.loaded = 1;
        //opencode: geometry shaders are GL 3.2 / ES 3.2+ — skip on ES 3.0/3.1
        //   (strict ES3.0 has no geometry shader stage at all).
        if (gX_GL.hasGeometryShaders) {
            gfx->geoDemo.program = gX_Shader_Load_Geo(
                GX_PATH("shader", "geo_demo.vert"),
                GX_PATH("shader", "geo_demo.geom"),
                GX_PATH("shader", "geo_demo.frag"));
            if (gfx->geoDemo.program.id > 0)
            {
                gfx->geoDemo.matModelLoc = gX_Shader_GetLocation(gfx->geoDemo.program, "matModel");
                gfx->geoDemo.matViewLoc = gX_Shader_GetLocation(gfx->geoDemo.program, "matView");
                gfx->geoDemo.matProjectionLoc = gX_Shader_GetLocation(gfx->geoDemo.program, "matProjection");
                gfx->geoDemo.explodeLoc = gX_Shader_GetLocation(gfx->geoDemo.program, "u_Explode");
                gfx->geoDemo.viewPosLoc = gX_Shader_GetLocation(gfx->geoDemo.program, "viewPosition");
                gfx->geoDemo.explodeFactor = 0.0f;
            }
            gfx->geoDemo.model = gX_Model_Load(GX_PATH("model", "props/tubetech_vt.glb"));
        }
        gX_TraceLog_GFX(gX_LOG_NOTICE, "Geo demo loaded: shader_id=%u meshes=%u",
            gfx->geoDemo.program.id, gfx->geoDemo.model.meshCount);
    }

    //opencode: animate explode factor using elapsed time
    if (gfx->state.ENABLE_GEO_DEMO && gfx->geoDemo.loaded && gfx->geoDemo.program.id > 0)
    {
        gfx->geoDemo.explodeFactor = (gX_F32)(sin(maindata.simulationTime) * 0.15 + 0.15);
    }

    //opencode: shader debug visualization — keyboard toggles (built-in SHOW_* uniforms)
    {
        // F3: cycle fragment debug mode using existing SHOW_* state flags
        if (input.keyboard.keys[gX_KEY_F3].state.PRESSED) {
            static gX_I32 cycleIdx = 0;
            cycleIdx = (cycleIdx + 1) % 7;
            gfx->state.SHOW_POSITION  = 0;
            gfx->state.SHOW_TEXCOORD  = 0;
            gfx->state.SHOW_TEXCOORD2 = 0;
            gfx->state.SHOW_NORMAL    = 0;
            gfx->state.SHOW_COLOR     = 0;
            gfx->state.SHOW_TANGENT   = 0;
            if (cycleIdx == 1) gfx->state.SHOW_TEXCOORD  = 1;
            if (cycleIdx == 2) gfx->state.SHOW_NORMAL    = 1;
            if (cycleIdx == 3) gfx->state.SHOW_TANGENT   = 1;
            if (cycleIdx == 4) gfx->state.SHOW_POSITION  = 1;
            if (cycleIdx == 5) gfx->state.SHOW_COLOR     = 1;
            if (cycleIdx == 6) gfx->state.SHOW_TEXCOORD2 = 1;
            gX_TraceLog(gX_LOG_NOTICE, "GFX_DEBUG: F3 debug vis cycle=%d (0=off)", cycleIdx);
        }
        // F4: toggle normal lines geo shader — deferred load on first use
        if (input.keyboard.keys[gX_KEY_F4].state.PRESSED) {
            gfx->debugVis.debugNormalsMode = (gfx->debugVis.debugNormalsMode + 1) % 4;
            gX_TraceLog(gX_LOG_NOTICE, "GFX_DEBUG: F4 normal lines mode=%d (0=off 1=normals 2=tangents 3=both)", gfx->debugVis.debugNormalsMode);
        }
        // Deferred load debug normal lines shader (V+G+F) — only when enabled;
        //   loading + unloading every frame (when mode==0) leaked programs and
        //   spammed GL_INVALID_OPERATION ("Wrong component type or count")
        if (gfx->debugVis.debugNormalsMode > 0 && !gfx->debugVis.debugNormalsLoaded && maindata.backendLoaded
            && gX_GL.hasGeometryShaders) {
            gfx->debugVis.debugNormalsLoaded = 1;
            gfx->debugVis.debugNormalsShader = gX_Shader_Load_Geo(
                GX_PATH("shader", "debug_normals.vert"),
                GX_PATH("shader", "debug_normals.geom"),
                GX_PATH("shader", "debug_normals.frag"));
            if (!(gfx->debugVis.debugNormalsShader.id > 0)) gfx->debugVis.debugNormalsLoaded = 0;
            else gX_TraceLog(gX_LOG_NOTICE, "GFX_DEBUG: normal lines shader loaded id=%u", gfx->debugVis.debugNormalsShader.id);
        }
        if (gfx->debugVis.debugNormalsLoaded && gfx->debugVis.debugNormalsMode == 0) {
            gX_Shader_Unload(gfx->debugVis.debugNormalsShader);
            gfx->debugVis.debugNormalsShader = (gX_Shader){0};
            gfx->debugVis.debugNormalsLoaded = 0;
        }
    }

#ifndef GX_LEAN_RELEASE
    GX_HEAP_FOREACH(gfx->models, gX_RendererGFX_Model, attachedModel) {
        if (attachedModel->loaded && attachedModel->glbData)
            gX_RendererGFX_GLB_UpdateModelLights(gfx, attachedModel);
    }
#endif
    //opencode: CSM shadow map deferred init — create 2D array depth texture + FBO
    //ai: L05 test hook — force the single-map fallback with CSM shape present.
    if (!env->csmStorageDisabled
        && !gfx->csm.inited && gfx->csm.arrayTexId == 0)
    {
        gX_U32 w = gX_GFX_SHADOW_MAP_SIZE;
        gX_U32 h = gX_GFX_SHADOW_MAP_SIZE;
        gX_U32 tex = gX_RHI_Tex_CreateArrayDepth(w, h, 4,
            gX_RHI_DEPTH_COMPONENT24, "csm_array");
        gX_U32 fbo = 0;
        if (tex == 0) {
            gX_TraceLog_GFX(gX_LOG_WARNING,
                "CSM array allocation failed — CSM disabled for this attempt");
        } else {
            gX_F32 borderColor[] = {1.0f, 1.0f, 1.0f, 1.0f};
            gX_RHI_Tex_Param(tex, gX_RHI_TEXTURE_2D_ARRAY,
                gX_RHI_TEXTURE_MIN_FILTER, gX_RHI_NEAREST);
            gX_RHI_Tex_Param(tex, gX_RHI_TEXTURE_2D_ARRAY,
                gX_RHI_TEXTURE_MAG_FILTER, gX_RHI_NEAREST);
            gX_RHI_Tex_Param(tex, gX_RHI_TEXTURE_2D_ARRAY,
                gX_RHI_TEXTURE_WRAP_S, gX_RHI_CLAMP_TO_BORDER);
            gX_RHI_Tex_Param(tex, gX_RHI_TEXTURE_2D_ARRAY,
                gX_RHI_TEXTURE_WRAP_T, gX_RHI_CLAMP_TO_BORDER);
            gX_RHI_Tex_Paramfv(tex, gX_RHI_TEXTURE_2D_ARRAY,
                gX_RHI_TEXTURE_BORDER_COLOR, borderColor);
            fbo = gX_RHI_FBO_CreateLayerDepth(tex, 0, "csm_fbo");
            if (fbo == 0) {
                gX_TraceLog_GFX(gX_LOG_WARNING,
                    "CSM layer FBO allocation failed — CSM disabled for this attempt");
                gX_RHI_Tex_Delete(tex);
                tex = 0;
            }
        }
        if (tex == 0 || fbo == 0) {
            gfx->csm.arrayTexId = 0;
            gfx->csm.fboId = 0;
            gfx->csm.map.wrapper.rt.id = 0;
            gfx->csm.map.wrapper.rt.depth.id = 0;
            gfx->csm.map.wrapper.rt.texture.id = 0;
            gfx->csm.map.wrapper.width = 0;
            gfx->csm.map.wrapper.height = 0;
            gfx->csm.map.wrapper.loadingState.loaded = false;
            gfx->csm.inited = false;
        } else {
            gfx->csm.arrayTexId = tex;
            gfx->csm.fboId = fbo;
            gfx->csm.map.wrapper.rt.id = fbo;
            gfx->csm.map.wrapper.rt.depth.id = tex;
            gfx->csm.map.wrapper.rt.texture.id = 0;
            //opencode: texture.width/height drive the viewport in BeginTexture —
            //   without these the CSM layers rendered at 0x0 (nothing drawn)
            gfx->csm.map.wrapper.rt.texture.width = (gX_I32)w;
            gfx->csm.map.wrapper.rt.texture.height = (gX_I32)h;
            gfx->csm.map.wrapper.width = w;
            gfx->csm.map.wrapper.height = h;
            gfx->csm.map.wrapper.loadingState.loaded = true;
            gfx->csm.inited = true;
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "CSM array texture created: %dx%d layers=4 tex=%u fbo=%u",
                w, h, tex, fbo);
        }
    }

    {
        gfx_shadow_basis shadowBasis;
        gX_I1 basisOk = gfx_shadow_basis_build(gfx->sun.dir, &shadowBasis);
        gfx_shadow_bounds sceneBounds;
        gfx_shadow_bounds casterBounds;
        gfx_shadow_bounds_reset(&sceneBounds);
        gfx_shadow_bounds_reset(&casterBounds);
        if (basisOk)
        {
            GX_HEAP_FOREACH(gfx->models, gX_RendererGFX_Model, model)
            {
                if (!model->loaded || !model->aabbValid) continue;
                gX_Matrix world = gX_RendererGFX_Model_WorldMatrix(model);
                gX_I1 casts = gfx_shadow_caster(
                    model->params.enableRefraction,
                    model->params.enableBlending,
                    model->params.blendOpacity, gfx->state.shaderQuality);
                for (gX_I32 corner = 0; corner < 8; corner++)
                {
                    gX_F32v3 local = {
                        (corner & 1) ? model->aabbMax[0] : model->aabbMin[0],
                        (corner & 2) ? model->aabbMax[1] : model->aabbMin[1],
                        (corner & 4) ? model->aabbMax[2] : model->aabbMin[2]};
                    gX_F32v3 point = gX_F32v3_Transform(local, world);
                    gfx_shadow_bounds_add(&sceneBounds, &shadowBasis, point);
                    if (casts)
                        gfx_shadow_bounds_add(&casterBounds, &shadowBasis,
                            point);
                }
            }
        }
        gfx_shadow_volume sceneVolume;
        gX_I1 sceneVolumeOk = basisOk
            && gfx_shadow_volume_finish(&shadowBasis, &sceneBounds,
                &sceneVolume);
        if (!sceneVolumeOk)
        {
            sceneVolume.target = (gX_F32v3){0.0f, 0.0f, 0.0f};
            sceneVolume.size = 20.0f;
            sceneVolume.nearPlane = 0.1f;
            sceneVolume.farPlane = 80.0f;
        }
        if (env->csmTransitionSet
            && maindata.frameCount >= env->csmTransitionAt)
            gfx->csm.cascadeCount = env->csmTransitionCount;
        gX_F32 aspect = (gX_F32)maindata.renderWidth
            / (gX_F32)maindata.renderHeight;
        if (!(aspect > 0.0f) || !isfinite(aspect)) aspect = 1.0f;
        gX_F32 nearPlane = camera.frustum.near;
        if (!(nearPlane > 0.0f) || !isfinite(nearPlane)) nearPlane = 0.1f;
        gX_F32 farPlane = camera.frustum.far;
        if (!(farPlane > nearPlane) || !isfinite(farPlane))
            farPlane = nearPlane + 1000.0f;
        gX_I1 csmStorageReady = gfx->csm.cascadeCount > 1
            && gfx->csm.fboId > 0 && gfx->csm.arrayTexId > 0;
        gX_I32 cascadeCount = gfx->csm.cascadeCount;
        if (cascadeCount > 4) cascadeCount = 4;
        gX_F32 blendScale = gfx->csm.blendScale;
        if (!isfinite(blendScale) || blendScale < 0.0f) blendScale = 0.0f;
        if (csmStorageReady)
        {
            for (gX_I32 ci = 0; ci < 4; ci++)
            {
                gX_F32 split = gfx->csm.cascadeDistances[ci];
                if (!isfinite(split) || split < 0.0f) split = 0.0f;
                if (ci == 0 && env->csmSplitSet)
                    split = env->csmSplit;
                split = fminf(split, farPlane);
                gfx->csm.splits[ci] = split;
                gX_F32 sliceNear = ci == 0 ? nearPlane
                    : gfx->csm.splits[ci - 1];
                gX_F32 sliceFar = split;
                if (ci + 1 < cascadeCount && split > 0.0f)
                {
                    gX_F32 blendEnd = split * (1.0f + 0.1f * blendScale);
                    if (blendEnd > sliceFar)
                        sliceFar = fminf(blendEnd, farPlane);
                }
                gfx_shadow_volume volume = sceneVolume;
                gfx_shadow_bounds sliceBounds;
                gfx_shadow_bounds_reset(&sliceBounds);
                if (basisOk && sliceFar > sliceNear
                    && gfx_shadow_slice_bounds(camera.camera3D.position,
                        camera.camera3D.target, camera.camera3D.up,
                        camera.camera3D.fovy, aspect, sliceNear, sliceFar,
                        &shadowBasis, &sliceBounds))
                {
                    if (casterBounds.any)
                        gfx_shadow_bounds_union_depth(&sliceBounds,
                            &casterBounds);
                    else if (sceneBounds.any)
                        gfx_shadow_bounds_union_depth(&sliceBounds,
                            &sceneBounds);
                    if (!gfx_shadow_volume_finish(&shadowBasis, &sliceBounds,
                            &volume))
                        volume = sceneVolume;
                }
                gfx->csm.centers[ci] = volume.target;
                gfx->csm.frustumSizes[ci] = volume.size;
                gfx->csm.nearPlanes[ci] = volume.nearPlane;
                gfx->csm.farPlanes[ci] = volume.farPlane;
            }
            gfx->sun.camera.camera3D.target = gfx->csm.centers[0];
            gfx->sun.camera.size = gfx->csm.frustumSizes[0];
            gfx->sun.camera.near = gfx->csm.nearPlanes[0];
            gfx->sun.camera.far = gfx->csm.farPlanes[0];
        }
        else
        {
            for (gX_I32 ci = 0; ci < 4; ci++)
            {
                gfx->csm.splits[ci] = 0.0f;
                gfx->csm.centers[ci] = sceneVolume.target;
                gfx->csm.frustumSizes[ci] = sceneVolume.size;
                gfx->csm.nearPlanes[ci] = sceneVolume.nearPlane;
                gfx->csm.farPlanes[ci] = sceneVolume.farPlane;
            }
            gfx->sun.camera.camera3D.target = sceneVolume.target;
            gfx->sun.camera.size = sceneVolume.size;
            gfx->sun.camera.near = sceneVolume.nearPlane;
            gfx->sun.camera.far = sceneVolume.farPlane;
        }
    }

    gX_RendererGFX_Light_Update(gfx, &gfx->sun);
    //opencode: ENABLE_SHADOWS is now independent from sun.castShadows.
    //   ImGui toggles of ENABLE_SHADOWS are no longer overwritten per-frame.
    //   The shader still respects per-light castShadows for individual lights.
    //   The depth shadow pass gates on ENABLE_SHADOWS; if it's true but no light
    //   has shadows enabled, the pass renders empty depth (harmless).

    //opencode: update all lights via heap iteration
    {
        gX_F64 lightDeltaTime = gX_FrameTime_Get();
        GX_HEAP_FOREACH(gfx->lights, gX_RendererGFX_Light, light) {
            gX_RendererGFX_Light_Orbit_Update(light, lightDeltaTime);
            gX_RendererGFX_Light_Update(gfx, light);
        }
    }
    //ai: one transient shade list per frame, after orbit/animation/editor edits.
    gX_RendererGFX_LightShading_Build(gfx);

    gX_RendererGFX_Texture_Update(&gfx->sky.skybox);

    //ai: one deterministic view-effect sample per real frame, before temporal
    //    history and shader uploads consume the render view.
    gX_RendererGFX_ViewEffect_Update(gfx, gX_FrameTime_Get());

    //ai: invalidate history before the jitter is chosen, so live fog/sky or
    //    preset edits do not leave the current geometry on stale jitter.
    gX_RendererGFX_TAA_CheckHistory(gfx);

    //opencode: compute Halton jitter for TAA BEFORE shader update so the main
    //   shader receives the CURRENT frame's jitter (not the stale value from
    //   last frame). Previously this was AFTER shader update, causing a one-frame
    //   mismatch between what the scene rendered with and what TAA expected.
    //   When TAA is disabled, jitter is reset to zero to avoid sub-pixel offset.
    if (gfx->state.ENABLE_TAA && !gfx->state.ENABLE_RAW_OUTPUT)
    {
        gfx->taa.prevJitter = gfx->taa.jitter;
        gX_F32 h2 = 0.0f, h3 = 0.0f;
        gX_I32 idx = gX_RendererGFX_TemporalHistory_FrameIndex(&gfx->taa.temporal);
        gX_F32 f2 = 1.0f, f3 = 1.0f;
        gX_I32 i2 = idx, i3 = idx;
        while (i2 > 0) { f2 /= 2.0f; h2 += f2 * (gX_F32)(i2 % 2); i2 /= 2; }
        while (i3 > 0) { f3 /= 3.0f; h3 += f3 * (gX_F32)(i3 % 3); i3 /= 3; }
        gfx->taa.jitter.x = (h2 - 0.5f) * 2.0f / (gX_F32)maindata.renderWidth;
        gfx->taa.jitter.y = (h3 - 0.5f) * 2.0f / (gX_F32)maindata.renderHeight;
    } else {
        gfx->taa.jitter = (gX_F32v2){0.0f, 0.0f};
        gfx->taa.prevJitter = (gX_F32v2){0.0f, 0.0f};
    }

    gX_RendererGFX_Shader_Update(&gfx->shader, gfx);
    //ai: GX-I168 — the coverage-only depth pass needs the depth shader even
    //    when the shadow producer is disabled.
    if (gfx->state.ENABLE_SHADOWS || gfx->reflection.planarCoverageEnabled)
        gX_RendererGFX_Shader_Update(&gfx->depth, gfx);
    gX_RendererGFX_Shader_Update(&gfx->depthVisualizer, gfx);
    gX_RendererGFX_Shader_Update(&gfx->proceduralSky, gfx);
    gX_RendererGFX_Shader_Update(&gfx->fxaaShader, gfx); //opencode: v0.1.18 — hot reload
    //opencode: avoid polling the opt-in palette shader on production frames.
    if (env->paletteActive)
        gX_RendererGFX_Shader_Update(&gfx->paletteShader, gfx);
    //opencode: avoid polling the opt-in interlace shader on production frames.
    if (env->interlaceActive)
        gX_RendererGFX_Shader_Update(&gfx->interlaceShader, gfx);
    //ai: update the alpha mask only when Battle or the GFX demo enables it.
    if (gfx->transparentBackground)
        gX_RendererGFX_Shader_Update(&gfx->alphaMaskShader, gfx);
    if (gfx->state.ENABLE_POINT_SHADOWS)
        gX_RendererGFX_Shader_Update(&gfx->pointDepth.shader, gfx);

    //opencode: cache point depth shader uniform locations after first load
    if (gfx->state.ENABLE_POINT_SHADOWS && gfx->pointDepth.shader.loaded
        && (!gfx->pointDepth.locsCached || gfx->pointDepth.shader.locsStale))
    {
        gfx->pointDepth.lightSpaceLoc = gX_Shader_GetLocation(gfx->pointDepth.shader.shader, "matLightSpace");
        gfx->pointDepth.lightPosLoc = gX_Shader_GetLocation(gfx->pointDepth.shader.shader, "lightPos");
        gfx->pointDepth.farPlaneLoc = gX_Shader_GetLocation(gfx->pointDepth.shader.shader, "farPlane");
        gfx->pointDepth.matModelLoc = gX_Shader_GetLocation(gfx->pointDepth.shader.shader, "matModelDepth");
        //ai: E5 layered-shadow uniforms (all -1 on the legacy 3.3 shader).
        gfx->pointDepth.layeredLoc = gX_Shader_GetLocation(gfx->pointDepth.shader.shader, "gX_LayeredShadow");
        gfx->pointDepth.layerBaseLoc = gX_Shader_GetLocation(gfx->pointDepth.shader.shader, "gX_LayerBase");
        gfx->pointDepth.layeredMatsLoc = gX_Shader_GetLocation(gfx->pointDepth.shader.shader, "matPointLayers");
        gfx->pointDepth.useSkinningLoc = gX_Shader_GetLocation(gfx->pointDepth.shader.shader, "gX_UseSkinning");
        //ai: point-depth alpha cutout locations (sun path has its own program).
        gfx->pointDepth.boneMatricesLoc = gX_Shader_GetLocation(gfx->pointDepth.shader.shader, "boneMatrices");
        gfx->pointDepth.cutoutMapLoc = gX_Shader_GetLocation(gfx->pointDepth.shader.shader, "cutoutMap");
        gfx->pointDepth.cutoutEnabledLoc = gX_Shader_GetLocation(gfx->pointDepth.shader.shader, "cutoutEnabled");
        gfx->pointDepth.cutoutThresholdLoc = gX_Shader_GetLocation(gfx->pointDepth.shader.shader, "cutoutThreshold");
        gfx->pointDepth.cutoutUvScaleLoc = gX_Shader_GetLocation(gfx->pointDepth.shader.shader, "cutoutUvScale");
        gfx->pointDepth.cutoutUvOffsetLoc = gX_Shader_GetLocation(gfx->pointDepth.shader.shader, "cutoutUvOffset");
        gX_TraceLog_GFX(gX_LOG_INFO, "pointDepth locs: lightSpace=%d lightPos=%d farPlane=%d matModel=%d layered=%d layerBase=%d layers=%d skin=%d bones=%d cutout=%d/%d/%d",
            gfx->pointDepth.lightSpaceLoc, gfx->pointDepth.lightPosLoc,
            gfx->pointDepth.farPlaneLoc, gfx->pointDepth.matModelLoc,
            gfx->pointDepth.layeredLoc, gfx->pointDepth.layerBaseLoc,
            gfx->pointDepth.layeredMatsLoc, gfx->pointDepth.useSkinningLoc,
            gfx->pointDepth.boneMatricesLoc, gfx->pointDepth.cutoutMapLoc,
            gfx->pointDepth.cutoutEnabledLoc, gfx->pointDepth.cutoutThresholdLoc);
        gfx->pointDepth.locsCached = true;
        gfx->pointDepth.shader.locsStale = false;
    }

    //opencode: update HDR→LDR passthrough shader

    //opencode: update bloom shaders and render textures
    //ai: GX-I140 — diffraction/god rays stage HDR without bloom; the composite
    //    shader and its locations must be ready in a cold optical-only run.
    gX_I1 hdrOptical = (gfx->state.ENABLE_DIFFRACTION
        || gfx->state.ENABLE_GODRAYS) ? 1 : 0;
    if (gfx->state.ENABLE_BLOOM || gX_RendererGFX_Feature_HasSsgi(gfx)
        || hdrOptical) {
        gX_RendererGFX_Shader_Update(&gfx->bloom.extractShader, gfx);
        gX_RendererGFX_Shader_Update(&gfx->bloom.blurHShader, gfx);
        gX_RendererGFX_Shader_Update(&gfx->bloom.blurVShader, gfx);
        gX_RendererGFX_Shader_Update(&gfx->bloom.compositeShader, gfx);
    }
    //ai: auto exposure meters display exposure, so it is not bloom-owned.
    if (gfx->bloom.autoExposure)
        gX_RendererGFX_Shader_Update(&gfx->bloom.luminanceShader, gfx); //opencode: v0.3-M1
    //ai: the display transform is independent of bloom; load/update it always.
    gX_RendererGFX_Shader_Update(&gfx->bloom.tonemapShader, gfx);
    // Cache bloom uniform locations once all shaders are loaded
    if ((gfx->state.ENABLE_BLOOM || gX_RendererGFX_Feature_HasSsgi(gfx)
        || hdrOptical)
        && (!gfx->bloom.locsCached
        || gfx->bloom.extractShader.locsStale
        || gfx->bloom.blurHShader.locsStale
        || gfx->bloom.blurVShader.locsStale
        || gfx->bloom.compositeShader.locsStale
        || gfx->bloom.luminanceShader.locsStale)
        && gfx->bloom.compositeShader.loaded)
    {
        //opencode: luminance caches its sampler independently in bloom.c
        if (gfx->bloom.luminanceShader.locsStale)
            gfx->bloom.luminanceInputLoc = -1;
        gX_Shader ex = gfx->bloom.extractShader.shader;
        gfx->bloom.extractInputLoc    = gX_Shader_GetLocation(ex, "sceneTex");
        gfx->bloom.extractThresholdLoc = gX_Shader_GetLocation(ex, "threshold");
        gfx->bloom.extractKneeLoc      = gX_Shader_GetLocation(ex, "knee");
        gfx->bloom.blurHInputLoc      = gX_Shader_GetLocation(gfx->bloom.blurHShader.shader, "inputTex");
        gfx->bloom.blurHResLoc        = gX_Shader_GetLocation(gfx->bloom.blurHShader.shader, "resolution");
        gfx->bloom.blurHAmountLoc     = gX_Shader_GetLocation(gfx->bloom.blurHShader.shader, "amount");
        gfx->bloom.blurVInputLoc      = gX_Shader_GetLocation(gfx->bloom.blurVShader.shader, "inputTex");
        gfx->bloom.blurVResLoc        = gX_Shader_GetLocation(gfx->bloom.blurVShader.shader, "resolution");
        gfx->bloom.blurVAmountLoc     = gX_Shader_GetLocation(gfx->bloom.blurVShader.shader, "amount");
#ifndef GX_LEAN_RELEASE
        if (env->bloomLocsTrace)
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "BLOOM_LOCS: h=(%d,%d,%d) v=(%d,%d,%d)",
                gfx->bloom.blurHInputLoc, gfx->bloom.blurHResLoc,
                gfx->bloom.blurHAmountLoc, gfx->bloom.blurVInputLoc,
                gfx->bloom.blurVResLoc, gfx->bloom.blurVAmountLoc);
#endif
        gX_Shader co = gfx->bloom.compositeShader.shader;
        gfx->bloom.compositeSceneLoc    = gX_Shader_GetLocation(co, "sceneTex");
        gfx->bloom.compositeBloomLoc    = gX_Shader_GetLocation(co, "bloomTex");
        gfx->bloom.compositeIntensityLoc = gX_Shader_GetLocation(co, "intensity");
        gfx->bloom.compositeExposureLoc = gX_Shader_GetLocation(co, "exposure");
        //opencode: 0x502 hunt — these three were never queried (stale cacher
        //   predates the uniforms); the fields sat at 0 and uploads hit
        //   location 0 (the vertex mvp mat4) with wrong types → per-frame
        //   GL_INVALID_OPERATION on every driver. The sibling RHI-based
        //   cacher (Bloom_CacheLocs) has them but is dead code — deleted.
        gfx->bloom.compositeSsgiTexLoc  = gX_Shader_GetLocation(co, "ssgiTex");
        gfx->bloom.compositeSsgiGainLoc = gX_Shader_GetLocation(co, "ssgiGain");
        gfx->bloom.locsCached = true;
        gfx->bloom.extractShader.locsStale = false;
        gfx->bloom.blurHShader.locsStale = false;
        gfx->bloom.blurVShader.locsStale = false;
        gfx->bloom.compositeShader.locsStale = false;
        gfx->bloom.luminanceShader.locsStale = false;
    }

    //opencode: cookie fallback texture — deferred GL init (1x1 white pixel)
    if (gfx->common.cookieFallback.id == 0)
    {
        gX_U8 whitePixel[4] = {255, 255, 255, 255};
        gfx->common.cookieFallback.id = gX_RHI_Tex_Create2D(1, 1, gX_RHI_RGBA, gX_RHI_RGBA, gX_RHI_UNSIGNED_BYTE, whitePixel, "cookie_fallback");
        gX_RHI_Tex_Param(gfx->common.cookieFallback.id, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_MIN_FILTER, gX_RHI_LINEAR);
        gX_RHI_Tex_Param(gfx->common.cookieFallback.id, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_MAG_FILTER, gX_RHI_LINEAR);
        gX_TraceLog_GFX(gX_LOG_TRACE, "Cookie fallback texture created (id=%u)", gfx->common.cookieFallback.id);
    }

    //opencode: DOF shader updates
    if (gfx->state.ENABLE_DOF) {
        gX_RendererGFX_Shader_Update(&gfx->dof.cocShader, gfx);
        gX_RendererGFX_Shader_Update(&gfx->dof.blurShader, gfx);
        gX_RendererGFX_Shader_Update(&gfx->dof.compositeShader, gfx);
        gX_RendererGFX_RenderTexture_Update(&gfx->dof.cocMap);
        gX_RendererGFX_RenderTexture_Update(&gfx->dof.blurMap);
        gX_RendererGFX_RenderTexture_Update(&gfx->dof.blurPing);
        if (env->dofRes > 0)
            gX_RendererGFX_RenderTexture_Update(&gfx->dof.compositeMap);
    }
    //opencode: two-mirror feedback shader + RT updates (pair-gated loads).
    gX_RendererGFX_Shader_Update(&gfx->mirror.feedbackShader, gfx);
    gX_RendererGFX_RenderTexture_Update(&gfx->mirror.freshB);
    gX_RendererGFX_RenderTexture_Update(&gfx->mirror.histA);
    gX_RendererGFX_RenderTexture_Update(&gfx->mirror.histB);
    if ((!gfx->dof.locsCached || gfx->dof.cocShader.locsStale || gfx->dof.blurShader.locsStale || gfx->dof.compositeShader.locsStale) && gfx->dof.cocShader.loaded && gfx->dof.blurShader.loaded && gfx->dof.compositeShader.loaded)
    {
        gX_Shader cocS = gfx->dof.cocShader.shader;
        gfx->dof.cocDepthMapLoc = gX_Shader_GetLocation(cocS, "depthMap");
        gfx->dof.cocResLoc      = gX_Shader_GetLocation(cocS, "resolution");
        gfx->dof.cocFocalDistLoc = gX_Shader_GetLocation(cocS, "focalDistance");
        gfx->dof.cocFocalRangeLoc = gX_Shader_GetLocation(cocS, "focalRange");
        gfx->dof.cocNearLoc     = gX_Shader_GetLocation(cocS, "nearPlane");
        gfx->dof.cocFarLoc      = gX_Shader_GetLocation(cocS, "farPlane");
        gX_Shader blrS = gfx->dof.blurShader.shader;
        gfx->dof.blurColorMapLoc = gX_Shader_GetLocation(blrS, "colorMap");
        gfx->dof.blurCocMapLoc   = gX_Shader_GetLocation(blrS, "cocMap");
        gfx->dof.blurDirLoc      = gX_Shader_GetLocation(blrS, "direction");
        gfx->dof.blurResLoc      = gX_Shader_GetLocation(blrS, "resolution");
        gfx->dof.blurMaxRadiusLoc = gX_Shader_GetLocation(blrS, "maxRadius");
        gX_Shader cmpS = gfx->dof.compositeShader.shader;
        gfx->dof.compColorMapLoc = gX_Shader_GetLocation(cmpS, "colorMap");
        gfx->dof.compBlurMapLoc  = gX_Shader_GetLocation(cmpS, "blurMap");
        gfx->dof.compCocMapLoc   = gX_Shader_GetLocation(cmpS, "cocMap");
        gfx->dof.compDepthMapLoc = gX_Shader_GetLocation(cmpS, "depthMap");
        gfx->dof.locsCached = true;
        gfx->dof.cocShader.locsStale = false;
        gfx->dof.blurShader.locsStale = false;
        gfx->dof.compositeShader.locsStale = false;
    }

    if (gfx->state.ENABLE_MOTION_BLUR) {
        gX_RendererGFX_Shader_Update(&gfx->motionBlur.shader, gfx);
        gX_RendererGFX_RenderTexture_Update(&gfx->motionBlur.map);
    }
    if ((!gfx->motionBlur.locsCached || gfx->motionBlur.shader.locsStale) && gfx->motionBlur.shader.loaded)
    {
        gX_Shader mb = gfx->motionBlur.shader.shader;
        gfx->motionBlur.colorMapLoc  = gX_Shader_GetLocation(mb, "colorMap");
        gfx->motionBlur.depthMapLoc  = gX_Shader_GetLocation(mb, "depthMap");
        gfx->motionBlur.prevVPLoc    = gX_Shader_GetLocation(mb, "prevVP");
        gfx->motionBlur.invVPLoc     = gX_Shader_GetLocation(mb, "invVP");
        gfx->motionBlur.resolutionLoc = gX_Shader_GetLocation(mb, "resolution");
        gfx->motionBlur.samplesLoc   = gX_Shader_GetLocation(mb, "samples");
        gfx->motionBlur.strengthLoc  = gX_Shader_GetLocation(mb, "blurStrength");
        //opencode: velocity-tap locs live here (not in the dead
        //   MotionBlur_CacheLocs below): uncached struct fields stay 0 and
        //   pass every `>= 0` guard, uploading to location 0 of whatever
        //   program is current (caught on strict GL 3.2 as int-into-mvp).
        gfx->motionBlur.velocityMapLoc = gX_Shader_GetLocation(mb, "velocityMap");
        gfx->motionBlur.hasVelocityLoc = gX_Shader_GetLocation(mb, "hasVelocityBuffer");
        gfx->motionBlur.locsCached = true;
        gfx->motionBlur.shader.locsStale = false;
    }

    //opencode: TAA update — shader, RTs, jitter
    if (gfx->state.ENABLE_TAA && !gfx->state.ENABLE_RAW_OUTPUT) {
        gX_RendererGFX_Shader_Update(&gfx->taa.resolveShader, gfx);
        gX_RendererGFX_RenderTexture_Update(&gfx->taa.historyMap);
        gX_RendererGFX_RenderTexture_Update(&gfx->taa.resolveMap);
    }
    if (gfx->state.ENABLE_TAA || gX_RendererGFX_Feature_HasSsgi(gfx)
        || gfx->state.ENABLE_MOTION_BLUR
        || (gfx->state.ENABLE_SSAO && gfx->ssao.useGTAO)) {
        gX_RendererGFX_Shader_Update(&gfx->velocity.shader, gfx);
        gX_RendererGFX_RenderTexture_Update(&gfx->velocity.map);
        if (env->velocityResizeTrace)
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "VELOCITY_STATE frame=%llu size=%ux%u fbo=%u color=%u "
                "depth=%u vram=%llu total=%llu loaded=%d gen=%llu "
                "retired=%llu retired_gen=%llu retired_fbo=%u "
                "retired_color=%u retired_depth=%u retired_vram=%llu "
                "name_reuse=%u",
                (unsigned long long)maindata.frameCount,
                gfx->velocity.map.wrapper.width,
                gfx->velocity.map.wrapper.height,
                gfx->velocity.map.wrapper.rt.id,
                gfx->velocity.map.wrapper.rt.texture.id,
                gfx->velocity.map.wrapper.rt.depth.id,
                (unsigned long long)gfx->velocity.map.vramBytes,
                (unsigned long long)gX_RendererGFX_RT_VramBytes(),
                gfx->velocity.map.wrapper.loadingState.loaded ? 1 : 0,
                (unsigned long long)gfx->velocity.map.loadGeneration,
                (unsigned long long)gfx->velocity.map.retireCount,
                (unsigned long long)gfx->velocity.map.retiredGeneration,
                gfx->velocity.map.retiredFbo,
                gfx->velocity.map.retiredColor,
                gfx->velocity.map.retiredDepth,
                (unsigned long long)gfx->velocity.map.retiredVramBytes,
                gfx->velocity.map.nameReuseMask);
    }
    //opencode: RT inspector (GX_RT_VIEW) — viewer shader + locs, live only
    //   while the hook is set so default runs pay nothing.
    {
        if (env->rtViewActive)
        {
            gX_RendererGFX_Shader_Update(&gfx->rtview.shader, gfx);
            if ((!gfx->rtview.locsCached || gfx->rtview.shader.locsStale)
                && gfx->rtview.shader.loaded) {
                gX_Shader vs = gfx->rtview.shader.shader;
                gfx->rtview.colorMapLoc = gX_Shader_GetLocation(vs, "colorMap");
                gfx->rtview.cubeMapLoc = gX_Shader_GetLocation(vs, "cubeMap");
                gfx->rtview.cubeModeLoc = gX_Shader_GetLocation(vs, "cubeMode");
                gfx->rtview.channelModeLoc = gX_Shader_GetLocation(vs, "channelMode");
                gfx->rtview.gainLoc = gX_Shader_GetLocation(vs, "gain");
                gfx->rtview.biasLoc = gX_Shader_GetLocation(vs, "bias");
                gfx->rtview.locsCached = true;
                gfx->rtview.shader.locsStale = false;
            }
        }
    }
    //opencode: E-10 — scene switch: force-reclear the TAA history map
    //   so the new scene doesn't blend with stale ghost frames of the old one.
    if (maindata.masterIndexSwitched) {
        gX_RendererGFX_TemporalHistory_Reset(&gfx->taa.temporal);
        gX_RendererGFX_TemporalHistory_Reset(&gfx->ssao.gtaoTemporal);
        gX_RendererGFX_TemporalHistory_Reset(&gfx->ssao.ssgiTemporal);
        gfx->taa.jitter = (gX_F32v2){0.0f, 0.0f};
        gfx->taa.prevJitter = (gX_F32v2){0.0f, 0.0f};
        gfx->ssao.gtaoFinalTex = (gX_Texture){0};
        gfx->ssao.gtaoFinalEpoch = 0;
        gfx->ssao.ssgiFinalTex = (gX_Texture){0};
        gfx->ssao.ssgiFinalFrame = 0;
        gfx->contact.mapFrame = 0;
        gX_RendererGFX_IBL_Invalidate(gfx);
        gfx->ssr.fogLutFrame = 0;
        gfx->ssr.fogLutTexId = 0;
        gfx->ssr.fogLutViewToken = 0;
        gfx->ssr.skyLutFrame = 0;
        gfx->ssr.skyLutTexId = 0;
        gfx->ssr.skyLutToken = 0;
        gfx->fogVolume.genFrame = 0;
        gfx->fogVolume.genWriter = 0;
        gfx->fogVolume.genTexId = 0;
    }
    {
        gX_I1 GtaoActive = gfx->state.ENABLE_SSAO && gfx->ssao.useGTAO;
        gX_I1 SsgiActive = gfx->state.ENABLE_SSAO && gfx->ssao.useSSGI;
        if (gfx->ssao.temporalModesInitialized) {
            if (GtaoActive != gfx->ssao.gtaoWasActive)
                gX_RendererGFX_TemporalHistory_Reset(&gfx->ssao.gtaoTemporal);
            if (SsgiActive != gfx->ssao.ssgiWasActive)
                gX_RendererGFX_TemporalHistory_Reset(&gfx->ssao.ssgiTemporal);
        }
        gfx->ssao.temporalModesInitialized = true;
        gfx->ssao.gtaoWasActive = GtaoActive;
        gfx->ssao.ssgiWasActive = SsgiActive;
    }
    //opencode: SSAO is a scene feature; when it turns off, neutral-clear its
    //   maps and drop the accumulated-final texture aliases so a later frame
    //   cannot sample the last enabled frame's AO/SSGI.
    if (gfx->ssao.wasEnabled && !gfx->state.ENABLE_SSAO) {
        if (gfx->ssao.map.wrapper.loadingState.loaded) {
            gX_Drawing_BeginTexture(gfx->ssao.map.wrapper.rt);
                gX_Drawing_ClearBG((gX_Color){255, 255, 255, 255});
            gX_Drawing_EndTexture();
        }
        if (gfx->ssao.blurMap.wrapper.loadingState.loaded) {
            gX_Drawing_BeginTexture(gfx->ssao.blurMap.wrapper.rt);
                gX_Drawing_ClearBG((gX_Color){255, 255, 255, 255});
            gX_Drawing_EndTexture();
        }
        gfx->ssao.gtaoFinalTex = (gX_Texture){0};
        gfx->ssao.gtaoFinalEpoch = 0;
        gfx->ssao.ssgiFinalTex = (gX_Texture){0};
        gfx->ssao.ssgiFinalFrame = 0;
        gX_RendererGFX_TemporalHistory_Reset(&gfx->ssao.gtaoTemporal);
        gX_RendererGFX_TemporalHistory_Reset(&gfx->ssao.ssgiTemporal);
    }
    gfx->ssao.wasEnabled = gfx->state.ENABLE_SSAO;
    //opencode: clear both temporal targets before their first use; the shader's
    //   black-history test cannot safely reject arbitrary GPU memory contents.
    if (gX_RendererGFX_TemporalHistory_NeedsClear(&gfx->taa.temporal)
        && gfx->taa.historyMap.wrapper.loadingState.loaded
        && gfx->taa.resolveMap.wrapper.loadingState.loaded) {
        gX_Drawing_BeginTexture(gfx->taa.historyMap.wrapper.rt);
            gX_Drawing_ClearBG((gX_Color){0, 0, 0, 0});
        gX_Drawing_EndTexture();
        gX_Drawing_BeginTexture(gfx->taa.resolveMap.wrapper.rt);
            gX_Drawing_ClearBG((gX_Color){0, 0, 0, 0});
        gX_Drawing_EndTexture();
        gX_RendererGFX_TemporalHistory_MarkCleared(&gfx->taa.temporal);
    }
    //opencode: per-pixel roughness rides the hdrScene color ALPHA (standard.frag
    //   writes ssrRoughness into finalColor.a for opaque draws). The former MRT
    //   attachment-1 path was removed: the NVIDIA driver silently drops a
    //   fragment's location-1 output when the shader uses the full VS_OUT
    //   interface (verified via the mrtprobe harness — see session notes).
    if ((!gfx->taa.locsCached || gfx->taa.resolveShader.locsStale) && gfx->taa.resolveShader.loaded)
    {
        gX_Shader ts = gfx->taa.resolveShader.shader;
        gfx->taa.colorMapLoc    = gX_Shader_GetLocation(ts, "colorMap");
        gfx->taa.depthMapLoc    = gX_Shader_GetLocation(ts, "depthMap");
        gfx->taa.historyMapLoc  = gX_Shader_GetLocation(ts, "historyMap");
        gfx->taa.prevVPLoc      = gX_Shader_GetLocation(ts, "prevVP");
        gfx->taa.invVPLoc       = gX_Shader_GetLocation(ts, "invVP");
        gfx->taa.reprojectionValidLoc = gX_Shader_GetLocation(ts, "reprojectionValid");
        gfx->taa.resolutionLoc  = gX_Shader_GetLocation(ts, "resolution");
        gfx->taa.blendFactorLoc = gX_Shader_GetLocation(ts, "blendFactor");
        gfx->taa.staticBlendFactorLoc = gX_Shader_GetLocation(ts, "staticBlendFactor");
        gfx->taa.jitterLoc      = gX_Shader_GetLocation(ts, "jitter");
        gfx->taa.prevJitterLoc  = gX_Shader_GetLocation(ts, "prevJitter");
        //opencode: velocity-buffer locs were never queried (stayed 0, hitting
        //   location 0 = the wrong uniform): the velocity path could never
        //   engage and hasVelocityBuffer stayed default-off in-shader.
        gfx->taa.velocityMapLoc = gX_Shader_GetLocation(ts, "velocityMap");
        gfx->taa.hasVelocityLoc = gX_Shader_GetLocation(ts, "hasVelocityBuffer");
        //opencode: oracle (Paper 1) - clamp-bypass loc; lives here (the live
        //   cache site), not TAA_CacheLocs (dead twin, never called).
        gfx->taa.oracleAccumLoc = gX_Shader_GetLocation(ts, "oracleAccum");
        //ai: refresh native temporal diagnostics together with the resolve shader.
        gfx->taa.hybridReprojectionDebugLoc = gX_Shader_GetLocation(ts, "hybridReprojectionDebug");
        gfx->taa.locsCached = true;
        gfx->taa.resolveShader.locsStale = false;
    }

    //opencode: godray update — shader + RT + loc caching
    if (gfx->state.ENABLE_GODRAYS) {
        gX_RendererGFX_Shader_Update(&gfx->godray.genShader, gfx);
        gX_RendererGFX_RenderTexture_Update(&gfx->godray.genMap);
    }
    gX_RendererGFX_Godray_CacheLocs(gfx);

    //opencode: Paper 2 spike — terrain depth shader (hook-gated update).
    {
        if (env->terrainDepthActive)
        {
            gX_RendererGFX_Shader_Update(&gfx->terrain.depthShader, gfx);
            gX_RendererGFX_Shader_Update(&gfx->terrain.velShader, gfx);
        }
    }
    gX_RendererGFX_Terrain_CacheLocs(gfx);

    //opencode: contact shadows (spike 1) — hook-gated update (both load
    //   and loc caching: querying locations on an unloaded program emits
    //   GL_INVALID_VALUE noise into VALIDATE runs).
    {
        gX_I1 contactOn = env->contactEnabled;
        gX_U64 contactEpoch = gX_RendererGFX_RT_DietEpoch();
        if (gfx->contact.mapEpoch != contactEpoch) {
            gfx->contact.mapEpoch = contactEpoch;
            gfx->contact.mapFrame = 0;
        }
        if (contactOn) {
            gX_RendererGFX_Shader_Update(&gfx->contact.genShader, gfx);
            gX_RendererGFX_RenderTexture_Update(&gfx->contact.map);
            if (!gfx->contact.map.wrapper.loadingState.loaded)
                gfx->contact.mapFrame = 0;
            gX_RendererGFX_Contact_CacheLocs(gfx);
        }
    }

    //opencode: volumetric fog update — shaders + RT + loc caching
    if (gfx->state.ENABLE_VOLUME_FOG) {
        gX_RendererGFX_Shader_Update(&gfx->fogVolume.genShader, gfx);
        gX_RendererGFX_Shader_Update(&gfx->fogVolume.blendShader, gfx);
        gX_RendererGFX_RenderTexture_Update(&gfx->fogVolume.genMap);
    }
    gX_RendererGFX_FogVolume_CacheLocs(gfx);

    //opencode: lens flare update — shader + loc caching (no RT)
    if (gfx->state.ENABLE_LENS_FLARE)
        gX_RendererGFX_Shader_Update(&gfx->lensflare.shader, gfx);
    gX_RendererGFX_LensFlare_CacheLocs(gfx);

    if (gfx->state.ENABLE_DIFFRACTION)
        gX_RendererGFX_Shader_Update(&gfx->diffraction.shader, gfx);
    gX_RendererGFX_Diffraction_CacheLocs(gfx);

    //opencode: particle system update (compute dispatch)
    gX_RendererGFX_Particle_Update(gfx);

    //opencode: CPU falling snow update (deterministic sim)
    gX_RendererGFX_Weather_Update(gfx);

    //opencode: gaussian splat fixture update (env/LOD)
    gX_RendererGFX_Splat_Update(gfx);

    //opencode: IBL shader updates
    gX_RendererGFX_Shader_Update(&gfx->ibl.brdfShader, gfx);
    gX_RendererGFX_Shader_Update(&gfx->ibl.irradianceShader, gfx);
    gX_RendererGFX_Shader_Update(&gfx->ibl.prefilterShader, gfx);
    gfx_ibl_refresh_update(gfx);
    //opencode: IBL generation — BRDF LUT + irradiance + prefilter (one-time,
    //   deferred GL). Gated on ENABLE_ENV_AMBIENT: when it's off the shader
    //   receives envAmbientFactor=0 so IBL contributes exactly zero (and at
    //   QUALITY=0 the IBL samplers are compiled out entirely) — generating the
    //   maps is pure dead work. On software rasterizers (lavapipe) the
    //   irradiance convolution alone is ~97M cubemap samples ≈ 30-90s of
    //   single-thread rasterization before the first frame presents.
    gX_I1 iblSkyCube = (gfx->state.ENABLE_PROCEDURAL_SKY
        && gfx->ibl.skyCubeReady && gfx->ibl.skyCube.id > 0) ? 1 : 0;
    //opencode: the sky-only capture happens in Draw_Reflections, after this
    //   update. Wait one frame instead of locking the static image skybox in.
    //ai: a non-procedural source is admitted only after this frame's dynamic
    //    capture; a sticky cubeReady can belong to the previous preset/scene.
    //ai: PBR night/preset source — procedural sky, an explicitly enabled
    //    image skybox, or the current dynamic cube. A disabled skybox asset
    //    must never light PBR by accident.
    gX_I1 iblImageSky = !gfx->state.ENABLE_PROCEDURAL_SKY
        && gfx->state.ENABLE_SKYBOX
        && gfx->sky.skybox.wrapper.texture.id > 0;
    gX_I1 iblSourceReady = gfx->state.ENABLE_PROCEDURAL_SKY
        ? iblSkyCube
        : (iblImageSky || (gfx->reflection.cubeReady
            && gfx->reflection.cubeUpdatedThisFrame));
    //ai: on a live refresh the old pair stays bound while the new pair is
    //   built; both are committed together below.
    gX_I1 iblRefresh = gfx->ibl.refreshRequested && gfx->ibl.ready;
    gX_I1 iblWasReady = gfx->ibl.ready;
    gX_U32 iblSourceTex = 0;
    const char *iblSource = "none";
    if (iblSkyCube) {
        iblSourceTex = gfx->ibl.skyCube.id;
        iblSource = "procedural";
    } else if (iblImageSky) {
        iblSourceTex = gfx->sky.skybox.wrapper.texture.id;
        iblSource = "image";
    } else if (gfx->reflection.cubeReady
            && gfx->reflection.cubeUpdatedThisFrame) {
        iblSourceTex = gfx->reflection.dynamicCubemap.id;
        iblSource = "dynamic";
    }
    if (env->iblSourceTrace)
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "IBL_SOURCE frame=%llu source=%s tex=%u procedural=%d skyCube=%d "
            "cubeReady=%d cubeUpdated=%d ready=%d models=%u lights=%u env=%d",
            (unsigned long long)maindata.frameCount, iblSource, iblSourceTex,
            gfx->state.ENABLE_PROCEDURAL_SKY ? 1 : 0,
            gfx->ibl.skyCubeReady ? 1 : 0,
            gfx->reflection.cubeReady ? 1 : 0,
            gfx->reflection.cubeUpdatedThisFrame ? 1 : 0,
            gfx->ibl.ready ? 1 : 0,
            gfx->models.amount, gfx->lights.amount,
            gfx->state.ENABLE_ENV_AMBIENT ? 1 : 0);
    gX_Texture oldIrr = gfx->ibl.irradianceMap;
    gX_Texture oldPre = gfx->ibl.prefilterMap;
    gX_Texture newIrr = (gX_Texture){0};
    gX_Texture newPre = (gX_Texture){0};
    //ai: P1-7 — both replacement maps form one pending pair. A skipped side,
    //    a failed late draw or an incomplete target rejects the whole pair.
    gX_I1 irrOk = 0;
    gX_I1 preOk = 0;
    gX_U32 iblReleased = 0;
    gX_I32 iblFailFrame = -1;
    gX_I32 iblFailMip = -1;
    gX_I1 iblSkipPrefilter = 0;
    {
        iblFailFrame = env->iblFailFrame;
        iblFailMip = env->iblFailMip;
        iblSkipPrefilter = (env->iblSkipPrefilterSet
            && maindata.frameCount == env->iblSkipPrefilterFrame) ? 1 : 0;
        if (iblFailFrame >= 0
            && maindata.frameCount != (gX_U64)iblFailFrame) {
            iblFailFrame = -1;
            iblFailMip = -1;
        }
    }
    if (gfx->state.ENABLE_ENV_AMBIENT && (!gfx->ibl.ready || iblRefresh)
        && !gfx->ibl.failed
        && maindata.frameCount >= 4
        && gfx->ibl.brdfShader.loaded && gfx->ibl.irradianceShader.loaded &&
        gfx->ibl.prefilterShader.loaded && iblSourceReady)
    {
        //opencode: keep the pre-capture selectors for the state witness; the
        //    GL state stack owns the actual restoration.
        gX_RHI_FBO savedFbo = gX_RHI_GetDrawFBOResolved();
        gX_I32 savedDrawBuffer = 0;
        gX_I32 savedReadBuffer = 0;
        gX_RHI_GetIntegerv(gX_RHI_DRAW_BUFFER0, &savedDrawBuffer);
        gX_RHI_GetIntegerv(gX_RHI_READ_BUFFER, &savedReadBuffer);
        //ai: GX-I176 C07 — snapshot before binding the IBL scratch FBO so a
        //    split draw/read binding or seamless cap cannot leak out.
        gX_GL_State iblBeforeState;
        gX_GL_State_Save(&iblBeforeState);
        gX_GL_State_Push();

        const gX_I32 lutSize = gX_GFX_IBL_LUT_SIZE;
        gX_U32 capFbo = 0;
        gX_RHI_FBO_Gen(1, &capFbo);

        // ---- 1. BRDF LUT (2D RG16F) ----
        if (gfx->ibl.brdfLut.id == 0) {
            gX_U32 lutTex = 0;
            lutTex = gX_RHI_Tex_Create2D((gX_U32)lutSize, (gX_U32)lutSize, gX_RHI_RG16F, gX_RHI_RG, gX_RHI_FLOAT, NULL, "brdf_lut");
            gX_RHI_Tex_Param(lutTex, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_MIN_FILTER, gX_RHI_LINEAR);
            gX_RHI_Tex_Param(lutTex, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_MAG_FILTER, gX_RHI_LINEAR);
            gX_RHI_Tex_Param(lutTex, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_WRAP_S, gX_RHI_CLAMP_TO_EDGE);
            gX_RHI_Tex_Param(lutTex, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_WRAP_T, gX_RHI_CLAMP_TO_EDGE);

            gX_RHI_BindFBO(capFbo);
            gX_RHI_FBO_AttachTexture(lutTex, gX_RHI_COLOR_ATTACHMENT0, gX_RHI_TEXTURE_2D);
            if (!gX_RHI_FBO_IsComplete()) {
                gX_TraceLog_GFX(gX_LOG_ERROR, "IBL BRDF LUT FBO incomplete — IBL disabled");
                if (iblRefresh) gfx->ibl.refreshRequested = 0;
                else gfx->ibl.failed = true;
                if (lutTex) gX_RHI_Tex_Delete(lutTex);
                gX_RHI_FBO_Delete(capFbo);
                gX_GL_State_Pop();
                return;
            }
            gX_RHI_Viewport(0, 0, lutSize, lutSize);
            gX_RHI_Clear(gX_RHI_COLOR_BUFFER_BIT);

            gX_Shader brdfS = gfx->ibl.brdfShader.shader;
            gfx_ibl_ortho((gX_F32)lutSize, (gX_F32)lutSize);
            gX_Drawing_BeginShader(brdfS);
                gX_Drawing_DrawScreenQuad(0, 0, (gX_F32)lutSize, (gX_F32)lutSize);
            gX_Drawing_EndShader();

            gfx->ibl.brdfLut.id = lutTex;
            gfx->ibl.brdfLut.width = lutSize;
            gfx->ibl.brdfLut.height = lutSize;
            gX_TraceLog_GFX(gX_LOG_NOTICE, "IBL BRDF LUT generated (%dx%d RG16F)", lutSize, lutSize);
        }

        // ---- 2. Irradiance cubemap (32x32 RGB16F) ----
        //opencode: prefer the sky-only procedural capture; the image skybox is
        //   a separate, usually darker art asset and must not light PBR.
        gX_U32 skyboxId = iblSourceTex;
        gX_Shader irrS = gfx->ibl.irradianceShader.shader;
        if (skyboxId > 0 && irrS.id > 0)
        {
            const gX_I32 irrSize = 32;
            const gX_F32v3 targets[6] = {{ 1,0,0},{-1,0,0},{ 0, 1, 0},{ 0,-1, 0},{ 0,0, 1},{ 0,0,-1}};
            const gX_F32v3 ups[6]      = {{ 0,-1,0},{ 0,-1,0},{ 0, 0, 1},{ 0, 0,-1},{ 0,-1, 0},{ 0,-1, 0}};

            gX_U32 irrTex = 0;
            irrTex = gX_RHI_Tex_CreateCubemap((gX_U32)irrSize, gX_RHI_RGB16F, gX_RHI_RGB, gX_RHI_FLOAT, "irradiance");
            gX_RHI_Tex_Param(irrTex, gX_RHI_TEXTURE_CUBE_MAP, gX_RHI_TEXTURE_MIN_FILTER, gX_RHI_LINEAR);
            gX_RHI_Tex_Param(irrTex, gX_RHI_TEXTURE_CUBE_MAP, gX_RHI_TEXTURE_MAG_FILTER, gX_RHI_LINEAR);
            gX_RHI_Tex_Param(irrTex, gX_RHI_TEXTURE_CUBE_MAP, gX_RHI_TEXTURE_WRAP_S, gX_RHI_CLAMP_TO_EDGE);
            gX_RHI_Tex_Param(irrTex, gX_RHI_TEXTURE_CUBE_MAP, gX_RHI_TEXTURE_WRAP_T, gX_RHI_CLAMP_TO_EDGE);
            gX_RHI_Tex_Param(irrTex, gX_RHI_TEXTURE_CUBE_MAP, gX_RHI_TEXTURE_WRAP_R, gX_RHI_CLAMP_TO_EDGE);

            gX_I32 sourceLoc = gX_RHI_GetUniformLocation(irrS.id, "sourceMap");
            gX_I32 cvLoc = gX_RHI_GetUniformLocation(irrS.id, "captureView");
            gX_RHI_BindFBO(capFbo);
            gX_RHI_FBO_AttachCubeFace(irrTex, 0);
            gX_RHI_DrawBuffer(gX_RHI_COLOR_ATTACHMENT0);
            gX_RHI_ReadBuffer(gX_RHI_COLOR_ATTACHMENT0);
            gfx_ibl_ortho((gX_F32)irrSize, (gX_F32)irrSize);
            if (!gX_RHI_FBO_IsComplete()) {
                gX_TraceLog_GFX(gX_LOG_ERROR, iblRefresh
                    ? "IBL irradiance FBO incomplete — keeping previous maps"
                    : "IBL irradiance FBO incomplete — IBL disabled");
                if (irrTex) gX_RHI_Tex_Delete(irrTex);
                if (iblRefresh) gfx->ibl.refreshRequested = 0;
                else gfx->ibl.failed = true;
                gX_RHI_FBO_Delete(capFbo);
                gX_GL_State_Pop();
                return;
            }
            gX_I1 irrDrawOk = 1;
            for (gX_I32 face = 0; face < 6; face++)
            {
                gX_RHI_FBO_AttachCubeFace(irrTex, (gX_U32)face);
                if (!gX_RHI_FBO_IsComplete()) {
                    irrDrawOk = 0;
                    break;
                }
                gX_RHI_Viewport(0, 0, irrSize, irrSize);
                while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
                gX_RHI_Clear(gX_RHI_COLOR_BUFFER_BIT);
                if (gX_RHI_GetError() != gX_RHI_NO_ERROR) {
                    irrDrawOk = 0;
                    break;
                }

                gX_Matrix faceView = gX_Matrix_LookAt(
                    (gX_F32v3){0,0,0}, targets[face], ups[face]);
                gX_Drawing_BeginShader(irrS);
                    gX_RHI_Tex_BindCubemapOnUnit(skyboxId, 0);
                    gX_RHI_UniformInt(sourceLoc, 0);
                    gX_RHI_UniformMatrix(cvLoc, 1, 1, &faceView.m0);
                    if (!gX_Drawing_DrawScreenQuad(0, 0,
                            (gX_F32)irrSize, (gX_F32)irrSize)
                        || gX_RHI_GetError() != gX_RHI_NO_ERROR)
                        irrDrawOk = 0;
                gX_Drawing_EndShader();
                if (!irrDrawOk) break;
            }

            if (!irrDrawOk)
            {
                gX_TraceLog_GFX(gX_LOG_ERROR,
                    "IBL irradiance draw rejected — keeping previous pair");
                if (irrTex) {
                    gX_RHI_Tex_Delete(irrTex);
                    iblReleased++;
                }
            }
            else
            {
                newIrr.id = irrTex;
                newIrr.width = irrSize;
                newIrr.height = irrSize;
                irrOk = 1;
                gX_TraceLog_GFX(gX_LOG_NOTICE, "IBL irradiance cubemap generated (%dx%d density=%.3f)", irrSize, irrSize, gfx->sky.density);
            }
        }

        // ---- 3. Prefilter cubemap (128x128 RGB16F, 5 mip levels) ----
        gX_Shader preS = gfx->ibl.prefilterShader.shader;
        if (irrOk && skyboxId > 0 && preS.id > 0 && !iblSkipPrefilter)
        {
            const gX_I32 preSize = 128;
            const gX_I32 preMips = 5; // 128→64→32→16→8
            const gX_F32v3 targets[6] = {{ 1,0,0},{-1,0,0},{ 0, 1, 0},{ 0,-1, 0},{ 0,0, 1},{ 0,0,-1}};
            const gX_F32v3 ups[6]      = {{ 0,-1,0},{ 0,-1,0},{ 0, 0, 1},{ 0, 0,-1},{ 0,-1, 0},{ 0,-1, 0}};

            gX_U32 preTex = 0;
            //opencode: immutable storage defines all 5 mips atomically — mutable
            //   glTexImage2D mip allocation left levels undefined on NVIDIA
            //   (silently, no GL error), making every per-mip FBO attachment
            //   GL_FRAMEBUFFER_INCOMPLETE_ATTACHMENT.
            preTex = gX_RHI_Tex_Gen(gX_RHI_TEXTURE_CUBE_MAP, "prefilter");
            if (preTex) {
                gX_RHI_Tex_Storage2D(preTex, gX_RHI_TEXTURE_CUBE_MAP, preMips,
                    gX_RHI_RGB16F, (gX_U32)preSize, (gX_U32)preSize);
            }
            gX_RHI_Tex_Param(preTex, gX_RHI_TEXTURE_CUBE_MAP, gX_RHI_TEXTURE_MIN_FILTER, gX_RHI_LINEAR_MIPMAP_LINEAR);
            gX_RHI_Tex_Param(preTex, gX_RHI_TEXTURE_CUBE_MAP, gX_RHI_TEXTURE_MAG_FILTER, gX_RHI_LINEAR);
            gX_RHI_Tex_Param(preTex, gX_RHI_TEXTURE_CUBE_MAP, gX_RHI_TEXTURE_WRAP_S, gX_RHI_CLAMP_TO_EDGE);
            gX_RHI_Tex_Param(preTex, gX_RHI_TEXTURE_CUBE_MAP, gX_RHI_TEXTURE_WRAP_T, gX_RHI_CLAMP_TO_EDGE);
            gX_RHI_Tex_Param(preTex, gX_RHI_TEXTURE_CUBE_MAP, gX_RHI_TEXTURE_WRAP_R, gX_RHI_CLAMP_TO_EDGE);

            gX_I32 sourceLoc = gX_RHI_GetUniformLocation(preS.id, "sourceMap");
            gX_I32 preResLoc = gX_RHI_GetUniformLocation(preS.id, "resolution");
            gX_I32 roughLoc  = gX_RHI_GetUniformLocation(preS.id, "roughness");
            gX_I32 preCVLoc  = gX_RHI_GetUniformLocation(preS.id, "captureView");

            gX_RHI_BindFBO(capFbo);
            gX_RHI_FBO_AttachCubeFaceLevel(preTex, 0, 0);
            //opencode: explicit draw/read buffers — stale per-name FBO state
            //   (e.g. GL_NONE from a recycled colorless FBO) made glClear raise
            //   GL_INVALID_FRAMEBUFFER_OPERATION despite a complete framebuffer.
            gX_RHI_DrawBuffer(gX_RHI_COLOR_ATTACHMENT0);
            gX_RHI_ReadBuffer(gX_RHI_COLOR_ATTACHMENT0);
            if (!gX_RHI_FBO_IsComplete()) {
                gX_TraceLog_GFX(gX_LOG_ERROR, iblRefresh
                    ? "IBL prefilter FBO incomplete — keeping previous maps"
                    : "IBL prefilter FBO incomplete — IBL disabled");
                if (preTex) gX_RHI_Tex_Delete(preTex);
                if (newIrr.id > 0) gX_RHI_Tex_Delete(newIrr.id);
                if (iblRefresh) gfx->ibl.refreshRequested = 0;
                else gfx->ibl.failed = true;
                gX_RHI_FBO_Delete(capFbo);
                gX_GL_State_Pop();
                return;
            }
            gX_I1 preDrawOk = 1;
            for (gX_I32 mip = 0; mip < preMips && preDrawOk; mip++)
            {
                gX_I32 mipSize = preSize >> mip;
                gfx_ibl_ortho((gX_F32)mipSize, (gX_F32)mipSize);
                gX_F32 roughness = (gX_F32)mip / (gX_F32)(preMips - 1);
                for (gX_I32 face = 0; face < 6; face++)
                {
                    gX_RHI_FBO_AttachCubeFaceLevel(preTex, (gX_U32)face, mip);
                    if (!gX_RHI_FBO_IsComplete()) {
                        preDrawOk = 0;
                        break;
                    }
                    gX_RHI_Viewport(0, 0, mipSize, mipSize);
                    while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
                    gX_RHI_Clear(gX_RHI_COLOR_BUFFER_BIT);
                    if (gX_RHI_GetError() != gX_RHI_NO_ERROR) {
                        preDrawOk = 0;
                        break;
                    }

                    gX_Matrix faceView = gX_Matrix_LookAt(
                        (gX_F32v3){0,0,0}, targets[face], ups[face]);
                    gX_Drawing_BeginShader(preS);
                        gX_RHI_Tex_BindCubemapOnUnit(skyboxId, 0);
                        gX_RHI_UniformInt(sourceLoc, 0);
                        gX_RHI_Uniform_Float(preResLoc, (gX_F32)mipSize);
                        gX_RHI_Uniform_Float(roughLoc, roughness);
                        gX_RHI_UniformMatrix(preCVLoc, 1, 1, &faceView.m0);
#ifndef GX_LEAN_RELEASE
                        if (iblFailMip >= 0 && mip == iblFailMip)
                            gX_Drawing_RejectNextScreenQuad();
#endif
                        if (!gX_Drawing_DrawScreenQuad(0, 0,
                                (gX_F32)mipSize, (gX_F32)mipSize)
                            || gX_RHI_GetError() != gX_RHI_NO_ERROR)
                            preDrawOk = 0;
                    gX_Drawing_EndShader();
                    if (!preDrawOk) break;
                }
            }

            if (!preDrawOk)
            {
                gX_TraceLog_GFX(gX_LOG_ERROR,
                    "IBL prefilter draw rejected — keeping previous pair");
                if (preTex) {
                    gX_RHI_Tex_Delete(preTex);
                    iblReleased++;
                }
                if (newIrr.id > 0) {
                    gX_RHI_Tex_Delete(newIrr.id);
                    iblReleased++;
                    newIrr = (gX_Texture){0};
                }
            }
            else
            {
                newPre.id = preTex;
                newPre.width = preSize;
                newPre.height = preSize;
                preOk = 1;
                gX_TraceLog_GFX(gX_LOG_NOTICE, "IBL prefilter cubemap generated (%dx%d, %d mips)", preSize, preSize, preMips);
            }
        }

        //ai: P1-7 — one shared commit. The replacement pair is published only
        //   when both sides are complete; otherwise both candidates are
        //   released and the old active pair remains bound.
        gX_I1 pairOk = irrOk && preOk && newIrr.id > 0 && newPre.id > 0;
        gX_U32 candidateIrr = newIrr.id;
        gX_U32 candidatePre = newPre.id;
        if (pairOk)
        {
            gfx->ibl.irradianceMap = newIrr;
            gfx->ibl.prefilterMap = newPre;
            if (oldIrr.id > 0 && oldIrr.id != newIrr.id)
                gX_RHI_Tex_Delete(oldIrr.id);
            if (oldPre.id > 0 && oldPre.id != newPre.id)
                gX_RHI_Tex_Delete(oldPre.id);
            gfx->ibl.refreshRequested = 0;
        }
        else
        {
            if (newIrr.id > 0) {
                gX_RHI_Tex_Delete(newIrr.id);
                iblReleased++;
            }
            if (newPre.id > 0) {
                gX_RHI_Tex_Delete(newPre.id);
                iblReleased++;
            }
            newIrr = (gX_Texture){0};
            newPre = (gX_Texture){0};
            if (iblRefresh) gfx->ibl.refreshRequested = 0;
            else gfx->ibl.failed = true;
        }
        if (env->iblPairTrace || !pairOk)
            gX_TraceLog_GFX(pairOk ? gX_LOG_NOTICE : gX_LOG_ERROR,
                "IBL_PAIR: frame=%llu commit=%d active_irr=%u active_pre=%u "
                "old_irr=%u old_pre=%u candidate_irr=%u candidate_pre=%u "
                "released=%u refresh=%d",
                (unsigned long long)maindata.frameCount, (gX_I32)pairOk,
                gfx->ibl.irradianceMap.id, gfx->ibl.prefilterMap.id,
                oldIrr.id, oldPre.id, candidateIrr, candidatePre,
                iblReleased, (gX_I32)iblRefresh);

        gX_RHI_FBO_Delete(capFbo);
        //ai: GX-I176 C07 — Pop restores viewport, matrices, program, active
        //    texture and the split draw/read FBO+buffer pair as one snapshot.
        //    Never write the saved read selector onto the saved draw FBO first.
        gX_GL_State_Pop();
        if (env->iblStateTrace)
        {
            gX_I32 nowDraw = 0;
            gX_I32 nowRead = 0;
            gX_RHI_GetIntegerv(gX_RHI_DRAW_BUFFER0, &nowDraw);
            gX_RHI_GetIntegerv(gX_RHI_READ_BUFFER, &nowRead);
            gX_GL_State iblAfterState;
            gX_GL_State_Save(&iblAfterState);
            gX_GL_State_Diff(&iblBeforeState, &iblAfterState, "ibl_capture");
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "IBL_STATE: draw=%d/%d read=%d/%d fbo=%d seamless=%d",
                savedDrawBuffer, nowDraw, savedReadBuffer, nowRead,
                gX_RHI_GetDrawFBOActual() == savedFbo ? 1 : 0,
                gX_RHI_IsEnabled(gX_RHI_TEXTURE_CUBE_MAP_SEAMLESS)
                    == iblBeforeState.seamlessEnabled ? 1 : 0);
        }
        gfx->ibl.ready = (gfx->ibl.brdfLut.id > 0 && gfx->ibl.irradianceMap.id > 0 && gfx->ibl.prefilterMap.id > 0);
        if (gfx->ibl.ready && (!iblWasReady || pairOk))
            gX_TraceLog_GFX(gX_LOG_NOTICE, "IBL ready — all 3 textures generated");
    }

    //ai: HDR/MSAA/luminance are feature-owned. A scene that never enables a
    //   float target starts on the LDR path; enabling a feature later loads
    //   the target at the next update.
    if (gX_RendererGFX_Feature_NeedHdr(gfx)) {
        if (!gfx->bloom.hdrScene.wrapper.loadingState.loaded) {
            gfx->bloom.hdrScene.wrapper.loadingState.loadAsap = true;
            gX_RendererGFX_RenderTexture_Update(&gfx->bloom.hdrScene);
        }
        if (gfx->bloom.hdrScene.wrapper.loadingState.loaded
            && gfx->state.msaaLevel >= 2
            && !gfx->bloom.hdrMSAA.wrapper.loadingState.loaded) {
            gX_RendererGFX_MSAA_Create(gfx);
        }
        //ai: HDR SSR owns a linear scene copy independent of bloom; the target
        //   is created lazily when the route is active.
        if (gfx->state.SSR_HDR && gfx->state.ENABLE_SSR
            && gfx->bloom.hdrScene.wrapper.loadingState.loaded
            && !gfx->bloom.ssrScene.wrapper.loadingState.loaded) {
            gfx->bloom.ssrScene.wrapper.loadingState.loadAsap = true;
            gX_RendererGFX_RenderTexture_Update(&gfx->bloom.ssrScene);
        }
    }
    //ai: display exposure is metered independently of bloom; the 64x64 target
    //    is tiny and only loaded when auto exposure is authored.
    if (gfx->bloom.autoExposure) {
        if (!gfx->bloom.luminanceRT.wrapper.loadingState.loaded)
            gfx->bloom.luminanceRT.wrapper.loadingState.loadAsap = true;
        gX_RendererGFX_RenderTexture_Update(&gfx->bloom.luminanceRT);
    }
    //opencode: one closure predicate now owns the composite-chain lifecycle.
    //   The old hand list missed DOF, motion blur and particles, so those
    //   effects could run with bloom.scene never allocated and write nowhere.
    if (gX_RendererGFX_Feature_HasEffects(gfx)) {
        gX_RendererGFX_RenderTexture_Update(&gfx->bloom.extract);
        gX_RendererGFX_RenderTexture_Update(&gfx->bloom.ping);
        gX_RendererGFX_RenderTexture_Update(&gfx->bloom.pong);
        gX_RendererGFX_RenderTexture_Update(&gfx->bloom.hdrComposite);
    }
    //ai: the display intermediate is not an optional effect. It must survive
    //    bloom-off and resize so Present never falls back to an untreated HDR
    //    target, and caller render targets still receive a display image.
    gX_RendererGFX_RenderTexture_Update(&gfx->bloom.scene);
    if (gfx->state.ENABLE_DIFFRACTION) {
        gfx->diffraction.map.wrapper.loadingState.loadAsap = true;
        gX_RendererGFX_RenderTexture_Update(&gfx->diffraction.map);
    }
    gX_RendererGFX_Feature_Trace(gfx);
    if (gfx->state.ENABLE_PLANAR_REFLECTIONS
        || (gfx->state.ENABLE_SSR && gfx->state.ENABLE_SSR_AUXVIEW))
        gX_RendererGFX_RenderTexture_Update(&gfx->reflection.planar);
    gX_RendererGFX_RenderTexture_Update(&gfx->sceneColorLDR);

    //opencode: clear SSAO maps to white on first load so the main shader
    //   doesn't sample garbage during model draw (SSAO compute runs after
    //   opaque draw, but the shader reads ssaoBlurMap during the draw).
    {
        if (!ssaoCleared && gfx->ssao.blurMap.wrapper.loadingState.loaded) {
            gX_Drawing_BeginTexture(gfx->ssao.map.wrapper.rt);
                gX_Drawing_ClearBG((gX_Color){255, 255, 255, 255});
            gX_Drawing_EndTexture();
            gX_Drawing_BeginTexture(gfx->ssao.blurMap.wrapper.rt);
                gX_Drawing_ClearBG((gX_Color){255, 255, 255, 255});
            gX_Drawing_EndTexture();
            ssaoCleared = true;
        }
    }

    //opencode: decal quad mesh — deferred GL init (needs GL context)
    if (gfx->decalQuad.meshCount == 0)
    {
        gX_Mesh quad = gX_Mesh_GenPlane(1.0f, 1.0f, 1, 1);
        gfx->decalQuad = gX_Model_LoadMesh(quad);
        gX_TraceLog_GFX(gX_LOG_TRACE, "Decal quad model created");
    }

    //opencode: dynamic reflection cubemap — deferred GL init (GL context not ready during Load)
    if (!gfx->reflection.cubeReady)
    {
        gX_U32 size = gX_GFX_REFLECTION_CUBE_SIZE; //opencode: v0.1.14 — 512 (was shadow-map 1024): 4x cheaper, visually identical for the blurry env fallback
        gfx->reflection.cubeSize = size;
        gX_U32 fbo = 0, depthRbo = 0;
        gX_U32 tex = gX_RHI_Tex_CreateCubemap(size, gX_RHI_RGBA16F, gX_RHI_RGBA, gX_RHI_HALF_FLOAT, "reflection_cube");
        gX_RHI_Tex_Param(tex, gX_RHI_TEXTURE_CUBE_MAP, gX_RHI_TEXTURE_MIN_FILTER, gX_RHI_LINEAR_MIPMAP_LINEAR);
        gX_RHI_Tex_Param(tex, gX_RHI_TEXTURE_CUBE_MAP, gX_RHI_TEXTURE_MAG_FILTER, gX_RHI_LINEAR);
        gX_RHI_Tex_Param(tex, gX_RHI_TEXTURE_CUBE_MAP, gX_RHI_TEXTURE_WRAP_S, gX_RHI_CLAMP_TO_EDGE);
        gX_RHI_Tex_Param(tex, gX_RHI_TEXTURE_CUBE_MAP, gX_RHI_TEXTURE_WRAP_T, gX_RHI_CLAMP_TO_EDGE);
        gX_RHI_Tex_Param(tex, gX_RHI_TEXTURE_CUBE_MAP, gX_RHI_TEXTURE_WRAP_R, gX_RHI_CLAMP_TO_EDGE);
        //opencode: generate mipmaps now so first-frame sampling is valid even
        // before the first reflection render (refraction, SSR use the cubemap too)
        gX_RHI_Tex_GenMipmap(tex, gX_RHI_TEXTURE_CUBE_MAP);

        depthRbo = gX_RHI_RBO_Create(size, size, gX_RHI_DEPTH_COMPONENT24);
        gX_RHI_FBO_Gen(1, &fbo);
        gX_RHI_BindFBO(fbo);
        gX_RHI_FBO_AttachDepthRBO(depthRbo);
        //opencode: v0.1.16 — was DrawBuffer/ReadBuffer(NONE): every color clear
        //   AND draw into the faces was silently discarded (the completeness
        //   check passed — a depth-only FBO is complete) and the cubemap stayed
        //   BLACK forever. RenderEx's reuse branch never re-enables the draw
        //   buffer, so the color attachment must be wired at creation.
        gX_RHI_DrawBuffer(gX_RHI_COLOR_ATTACHMENT0);
        gX_RHI_ReadBuffer(gX_RHI_COLOR_ATTACHMENT0);
        if (!gX_RHI_FBO_IsComplete()) {
            gX_TraceLog_GFX(gX_LOG_ERROR, "reflCube FBO incomplete");
            gX_RHI_FBO_Delete(fbo);
            gX_RHI_RBO_Delete(depthRbo);
            gX_RHI_Tex_Delete(tex);
            gfx->reflection.dynamicCubemap.id = 0;
            gX_RHI_UnbindFBO();
            gX_RHI_DrawBuffer(gX_RHI_BACK);
            gfx->reflection.cubeReady = false;
            return;
        }
        gX_RHI_UnbindFBO();

        gfx->reflection.dynamicCubemap.id = tex;
        gfx->reflection.dynamicCubemap.width = (gX_I32)size;
        gfx->reflection.dynamicCubemap.height = (gX_I32)size;
        gfx->reflection.cubeFboID = fbo;
        gfx->reflection.cubeDepthRbo = depthRbo;
        gfx->reflection.cubeReady = true;
#ifndef GX_LEAN_RELEASE
        //ai: GX-I212 P2 — clear quick key with the full cache signature.
        gfx->reflection.cubeCacheSignature = 0;
        gfx->reflection.cubeCacheQuick = 0;
        gfx->reflection.cubeCacheValid = 0;
#endif
        //opencode: seamless cubemap sampling — blends across face boundaries
        gX_RHI_Enable(gX_RHI_TEXTURE_CUBE_MAP_SEAMLESS);
    }

    //opencode: probe grid MVP-1 — static baked probes (GX_PROBE_GRID=1).
    //   Same texture format/filter/wrap as the dynamic cubemap so the
    //   existing box projection and roughness sampling behave identically;
    //   only smaller (default 128). Faces render on demand in draw.c.
    {
        gX_I1 wantProbes = env->probeGrid;
        if (wantProbes && gfx->reflection.probeCount == 0 && gfx->reflection.cubeReady) {
            gX_U32 psize = env->probeSize;
            static const gX_F32v3 probePos[GFX_PROBE_MAX] = {
                {-3.0f, 1.5f, -3.0f}, {3.0f, 1.5f, -3.0f},
                {-3.0f, 1.5f, 3.0f}, {3.0f, 1.5f, 3.0f}
            };
            gX_U32 made = 0;
            for (gX_U32 pi = 0; pi < (gX_U32)GFX_PROBE_MAX; pi++) {
                gX_U32 ptex = gX_RHI_Tex_CreateCubemap(psize, gX_RHI_RGBA16F,
                    gX_RHI_RGBA, gX_RHI_HALF_FLOAT, "probe_cube");
                if (ptex == 0) break;
                gX_RHI_Tex_Param(ptex, gX_RHI_TEXTURE_CUBE_MAP, gX_RHI_TEXTURE_MIN_FILTER, gX_RHI_LINEAR_MIPMAP_LINEAR);
                gX_RHI_Tex_Param(ptex, gX_RHI_TEXTURE_CUBE_MAP, gX_RHI_TEXTURE_MAG_FILTER, gX_RHI_LINEAR);
                gX_RHI_Tex_Param(ptex, gX_RHI_TEXTURE_CUBE_MAP, gX_RHI_TEXTURE_WRAP_S, gX_RHI_CLAMP_TO_EDGE);
                gX_RHI_Tex_Param(ptex, gX_RHI_TEXTURE_CUBE_MAP, gX_RHI_TEXTURE_WRAP_T, gX_RHI_CLAMP_TO_EDGE);
                gX_RHI_Tex_Param(ptex, gX_RHI_TEXTURE_CUBE_MAP, gX_RHI_TEXTURE_WRAP_R, gX_RHI_CLAMP_TO_EDGE);
                gX_RHI_Tex_GenMipmap(ptex, gX_RHI_TEXTURE_CUBE_MAP);
                gX_U32 pdepth = gX_RHI_RBO_Create(psize, psize, gX_RHI_DEPTH_COMPONENT24);
                gX_U32 pfbo = 0;
                gX_RHI_FBO_Gen(1, &pfbo);
                gX_RHI_BindFBO(pfbo);
                gX_RHI_FBO_AttachDepthRBO(pdepth);
                gX_RHI_DrawBuffer(gX_RHI_COLOR_ATTACHMENT0);
                gX_RHI_ReadBuffer(gX_RHI_COLOR_ATTACHMENT0);
                if (!gX_RHI_FBO_IsComplete()) {
                    gX_TraceLog_GFX(gX_LOG_ERROR, "probe cube FBO incomplete");
                    gX_RHI_FBO_Delete(pfbo);
                    gX_RHI_RBO_Delete(pdepth);
                    gX_RHI_Tex_Delete(ptex);
                    gX_RHI_UnbindFBO();
                    break;
                }
                gX_RHI_UnbindFBO();
                gfx->reflection.probes[pi].pos = probePos[pi];
                gfx->reflection.probes[pi].cube.id = ptex;
                gfx->reflection.probes[pi].cube.width = (gX_I32)psize;
                gfx->reflection.probes[pi].cube.height = (gX_I32)psize;
                gfx->reflection.probes[pi].fboID = pfbo;
                gfx->reflection.probes[pi].depthRbo = pdepth;
                gfx->reflection.probes[pi].baked = false;
                gfx->reflection.probes[pi].bakedGeneration = 0;
                //ai: only a completed capture can establish direction-only content.
                gfx->reflection.probes[pi].skyOnly = false;
                made++;
            }
            gfx->reflection.probeCount = made;
            gfx->reflection.probeSize = psize;
            gfx->reflection.nextProbe = 0;
            gfx->reflection.probesReady = false;
            gX_TraceLog_GFX(gX_LOG_NOTICE, "probe grid: %u probes at %u", made, psize);
        }
    }

    if (gfx->state.ENABLE_SSR) {
        //ai: preset/editor divisor changes (and the lab env override) resize
        //   the march target before the lazy RT load.
        {
            static gX_I32 envDivisor = -1;
            if (envDivisor < 0) {
                const gX_I8 *hook = getenv("GX_T_SSR_RES");
                envDivisor = (hook && hook[0]) ? atoi((const char *)hook) : 0;
                if (envDivisor < 0) envDivisor = 0;
            }
            gX_I32 divisor = gfx->ssr.resolutionDivisor;
            if (envDivisor == 1 || envDivisor == 2 || envDivisor == 4)
                divisor = envDivisor;
            //ai: GX-I173 phase 3 — fallback ownership/route decisions are
            //    per-pixel; a reduced march would upsample owner boundaries.
            if (gfx->reflection.planarSsrFallback > 0) divisor = 1;
            if (divisor != 2 && divisor != 4) divisor = 1;
            gX_U32 wantW = maindata.renderWidth / (gX_U32)divisor;
            gX_U32 wantH = maindata.renderHeight / (gX_U32)divisor;
            if (gfx->ssr.map.wrapper.width != wantW
                || gfx->ssr.map.wrapper.height != wantH) {
                if (gfx->ssr.map.wrapper.loadingState.loaded)
                    gX_RendererGFX_RenderTexture_Unload(&gfx->ssr.map);
                gfx->ssr.map.wrapper.width = wantW;
                gfx->ssr.map.wrapper.height = wantH;
                gfx->ssr.map.wrapper.loadingState.loaded = false;
                gfx->ssr.map.wrapper.loadingState.loadAsap = true;
                gfx->ssr.map.wrapper.loadingState.reload = false;
                gfx->ssr.mapFrame = 0;
                gfx->ssr.resolveFrame = 0;
            }
        }
        gX_RendererGFX_RenderTexture_Update(&gfx->ssr.map);
        if (gfx->ssr.normalBufferEnabled)
            gX_RendererGFX_RenderTexture_Update(&gfx->ssr.normalMap);
        gX_RendererGFX_RenderTexture_Update(&gfx->ssr.skyLut);
        gX_RendererGFX_RenderTexture_Update(&gfx->ssr.fogLut);   //opencode: v0.3.8
        gX_RendererGFX_Shader_Update(&gfx->ssr.shader, gfx);
        gX_RendererGFX_Shader_Update(&gfx->ssr.hizShader, gfx);
        //opencode: recreate the Hi-Z chain if the SSR RTs (re)loaded at a new size
        if (gfx->ssr.hizInited &&
            (gfx->ssr.hizTex.width != maindata.renderWidth ||
             gfx->ssr.hizTex.height != maindata.renderHeight))
        {
            if (gfx->ssr.hizTex.id > 0) gX_RHI_Tex_Delete(gfx->ssr.hizTex.id);
            if (gfx->ssr.hizFbo > 0) gX_RHI_FBO_Delete(gfx->ssr.hizFbo);
            if (gfx->ssr.hizScratchTex.id > 0) gX_RHI_Tex_Delete(gfx->ssr.hizScratchTex.id);
            if (gfx->ssr.hizScratchFbo > 0) gX_RHI_FBO_Delete(gfx->ssr.hizScratchFbo);
            gfx->ssr.hizTex.id = 0;
            gfx->ssr.hizFbo = 0;
            gfx->ssr.hizScratchTex.id = 0;
            gfx->ssr.hizScratchFbo = 0;
            gfx->ssr.hizInited = false;
        }
        //opencode: one-shot Hi-Z texture + FBO creation (immutable storage so
        //   every mip level exists for FBO attachment, like the IBL prefilter)
        if (!gfx->ssr.hizInited && gfx->bloom.hdrScene.wrapper.loadingState.loaded)
        {
            gX_U32 hizW = maindata.renderWidth;
            gX_U32 hizH = maindata.renderHeight;
            gX_I32 levels = 1;
            while (((hizW >> levels) > 0) || ((hizH >> levels) > 0)) levels++;
            gX_RHI_FBO prevDraw = gX_RHI_GetDrawFBOResolved();
            gX_RHI_FBO prevRead = gX_RHI_GetReadFBOResolved();
            gX_U32 hizTex = gX_RHI_Tex_CreateMipped2D(hizW, hizH,
                levels, gX_RHI_R32F, "ssr_hiz");
            gX_U32 hizScratch = 0;
            gX_U32 hizFbo = 0;
            gX_U32 scratchFbo = 0;
            if (hizTex)
            {
                gX_RHI_Tex_Param(hizTex, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_MIN_FILTER, gX_RHI_NEAREST_MIPMAP_NEAREST);
                gX_RHI_Tex_Param(hizTex, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_MAG_FILTER, gX_RHI_NEAREST);
                gX_RHI_Tex_Param(hizTex, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_WRAP_S, gX_RHI_CLAMP_TO_EDGE);
                gX_RHI_Tex_Param(hizTex, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_WRAP_T, gX_RHI_CLAMP_TO_EDGE);
                hizScratch = gX_RHI_Tex_CreateMipped2D(hizW, hizH,
                    levels, gX_RHI_R32F, "ssr_hiz_scratch");
            }
            if (hizTex && hizScratch)
            {
                gX_RHI_Tex_Param(hizScratch, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_MIN_FILTER, gX_RHI_NEAREST);
                gX_RHI_Tex_Param(hizScratch, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_MAG_FILTER, gX_RHI_NEAREST);
                gX_RHI_Tex_Param(hizScratch, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_WRAP_S, gX_RHI_CLAMP_TO_EDGE);
                gX_RHI_Tex_Param(hizScratch, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_WRAP_T, gX_RHI_CLAMP_TO_EDGE);
                hizFbo = gX_RHI_FBO_Create(hizTex, 0, "ssr_hiz_fbo");
                if (hizFbo)
                    scratchFbo = gX_RHI_FBO_Create(hizScratch, 0,
                        "ssr_hiz_scratch_fbo");
            }
            gX_RHI_BindDrawFBO(prevDraw);
            gX_RHI_BindReadFBO(prevRead);
            if (!hizTex || !hizScratch || !hizFbo || !scratchFbo)
            {
                gX_TraceLog_GFX(gX_LOG_WARNING,
                    "SSR Hi-Z allocation failed — Hi-Z disabled for this attempt");
                if (scratchFbo) gX_RHI_FBO_Delete(scratchFbo);
                if (hizFbo) gX_RHI_FBO_Delete(hizFbo);
                if (hizScratch) gX_RHI_Tex_Delete(hizScratch);
                if (hizTex) gX_RHI_Tex_Delete(hizTex);
                scratchFbo = 0;
                hizScratch = 0;
                hizFbo = 0;
                hizTex = 0;
            }
            gfx->ssr.hizTex.id = hizTex;
            gfx->ssr.hizTex.width = hizTex ? hizW : 0;
            gfx->ssr.hizTex.height = hizTex ? hizH : 0;
            gfx->ssr.hizFbo = hizFbo;
            gfx->ssr.hizScratchTex.id = hizScratch;
            gfx->ssr.hizScratchTex.width = hizScratch ? hizW : 0;
            gfx->ssr.hizScratchTex.height = hizScratch ? hizH : 0;
            gfx->ssr.hizScratchFbo = scratchFbo;
            gfx->ssr.hizLevels = levels;
            gfx->ssr.hizInited = hizTex && hizScratch && hizFbo && scratchFbo;
            if (gfx->ssr.hizInited)
                gX_TraceLog_GFX(gX_LOG_INFO, "SSR Hi-Z created (%ux%u, %d levels)", hizW, hizH, levels);
        }
    }
    //ai: GX-I165 — the material/source debug targets are independent of SSR
    //    enable; only the SSR map and its staging stay behind the SSR gate.
    if (gfx->ssr.materialBufferEnabled)
        gX_RendererGFX_RenderTexture_Update(&gfx->ssr.materialMap);
    if (gfx->ssr.sourceMapEnabled) {
        gX_RendererGFX_RenderTexture_Update(&gfx->ssr.sourceMap);
        gX_RendererGFX_Shader_Update(&gfx->ssr.sourceMapShader, gfx);
    }
    if (gfx->reflection.planarOwnerEnabled)
        gX_RendererGFX_RenderTexture_Update(&gfx->reflection.planarOwner);
    gX_RendererGFX_RenderTexture_Update(&gfx->debugVis.refractionBg);
    if (gX_RendererGFX_GlassRecordAdmitted())
        gX_RendererGFX_RenderTexture_Update(&gfx->debugVis.glassRecord);
    if (gfx->state.ENABLE_SSAO) {
        gX_RendererGFX_Shader_Update(&gfx->ssao.gtaoShader, gfx); //opencode: v0.3-M2
        gX_RendererGFX_Shader_Update(&gfx->ssao.gtaoAccumShader, gfx);
        gX_RendererGFX_Shader_Update(&gfx->ssao.ssgiShader, gfx); //opencode: v0.3-M4
        gX_RendererGFX_Shader_Update(&gfx->ssao.ssgiBlurShader, gfx);
        gX_RendererGFX_Shader_Update(&gfx->ssao.ssgiAccumShader, gfx);
        gX_RendererGFX_Shader_Update(&gfx->ssao.blurShader, gfx);
        gX_RendererGFX_RenderTexture_Update(&gfx->ssao.map);
        gX_RendererGFX_RenderTexture_Update(&gfx->ssao.blurMap);
        gX_RendererGFX_RenderTexture_Update(&gfx->ssao.gtaoAccumA);
        gX_RendererGFX_RenderTexture_Update(&gfx->ssao.gtaoAccumB);
        gX_RendererGFX_RenderTexture_Update(&gfx->ssao.ssgiMap);
        gX_RendererGFX_RenderTexture_Update(&gfx->ssao.ssgiBlurMap);
        gX_RendererGFX_RenderTexture_Update(&gfx->ssao.ssgiAccumA);
        gX_RendererGFX_RenderTexture_Update(&gfx->ssao.ssgiAccumB); //opencode: v0.3-M4
        if (gX_RendererGFX_TemporalHistory_NeedsClear(&gfx->ssao.gtaoTemporal)
            && gfx->ssao.gtaoAccumA.wrapper.loadingState.loaded
            && gfx->ssao.gtaoAccumB.wrapper.loadingState.loaded) {
            gX_Drawing_BeginTexture(gfx->ssao.gtaoAccumA.wrapper.rt);
                gX_Drawing_ClearBG((gX_Color){255, 255, 255, 255});
            gX_Drawing_EndTexture();
            gX_Drawing_BeginTexture(gfx->ssao.gtaoAccumB.wrapper.rt);
                gX_Drawing_ClearBG((gX_Color){255, 255, 255, 255});
            gX_Drawing_EndTexture();
            gX_RendererGFX_TemporalHistory_MarkCleared(&gfx->ssao.gtaoTemporal);
        }
        if (gX_RendererGFX_TemporalHistory_NeedsClear(&gfx->ssao.ssgiTemporal)
            && gfx->ssao.ssgiAccumA.wrapper.loadingState.loaded
            && gfx->ssao.ssgiAccumB.wrapper.loadingState.loaded) {
            gX_Drawing_BeginTexture(gfx->ssao.ssgiAccumA.wrapper.rt);
                gX_Drawing_ClearBG((gX_Color){0, 0, 0, 255});
            gX_Drawing_EndTexture();
            gX_Drawing_BeginTexture(gfx->ssao.ssgiAccumB.wrapper.rt);
                gX_Drawing_ClearBG((gX_Color){0, 0, 0, 255});
            gX_Drawing_EndTexture();
            gX_RendererGFX_TemporalHistory_MarkCleared(&gfx->ssao.ssgiTemporal);
        }
    }
    // SSR uniform locations (cached once)
    {
        static gX_I1 ssrLocsCached = false;
        if ((!ssrLocsCached || gfx->ssr.shader.locsStale) && gfx->ssr.shader.loaded)
        {
            gX_Shader sh = gfx->ssr.shader.shader;
            gfx->ssr.depthMapLoc = gX_Shader_GetLocation(sh, "depthMap");
            gfx->ssr.colorMapLoc = gX_Shader_GetLocation(sh, "colorMap");
            gfx->ssr.normalMapLoc = gX_Shader_GetLocation(sh, "normalMap");
            gfx->ssr.hasNormalMapLoc = gX_Shader_GetLocation(sh, "hasNormalMap");
            gfx->ssr.materialMapLoc = gX_Shader_GetLocation(sh, "materialMap");
            gfx->ssr.hasMaterialMapLoc = gX_Shader_GetLocation(sh, "hasMaterialMap");
            //ai: GX-I155 — local probe fallback inputs.
            {
                static const gX_I8 *mapNames[4] = {
                    (const gX_I8 *)"probeMap0", (const gX_I8 *)"probeMap1",
                    (const gX_I8 *)"probeMap2", (const gX_I8 *)"probeMap3"};
                static const gX_I8 *posNames[4] = {
                    (const gX_I8 *)"probePos0", (const gX_I8 *)"probePos1",
                    (const gX_I8 *)"probePos2", (const gX_I8 *)"probePos3"};
                for (gX_U32 pi = 0; pi < 4; pi++) {
                    gfx->ssr.probeMapLoc[pi] = gX_Shader_GetLocation(sh, mapNames[pi]);
                    gfx->ssr.probePosLoc[pi] = gX_Shader_GetLocation(sh, posNames[pi]);
                }
            }
            gfx->ssr.probeCountLoc = gX_Shader_GetLocation(sh, "probeCount");
            gfx->ssr.probeBoxLoc = gX_Shader_GetLocation(sh, "probeBox");
            gfx->ssr.hasPlanarOwnerLoc = gX_Shader_GetLocation(sh, "hasPlanarOwner");
            gfx->ssr.planarOwnerMapLoc = gX_Shader_GetLocation(sh, "planarOwnerMap");
            gfx->ssr.hasPlanarOwnerMapLoc = gX_Shader_GetLocation(sh, "hasPlanarOwnerMap");
            gfx->ssr.planarOwnerGateLoc = gX_Shader_GetLocation(sh, "planarOwnerGate");
            gfx->ssr.planarOwnerIdLoc = gX_Shader_GetLocation(sh, "planarOwnerId");
            gfx->ssr.planarSsrFallbackLoc = gX_Shader_GetLocation(sh, "planarSsrFallback");
            gfx->ssr.curvedOwnerFallbackLoc = gX_Shader_GetLocation(sh,
                "curvedOwnerFallback");
            gfx->ssr.planarCaptureMaskLoc = gX_Shader_GetLocation(sh, "planarCaptureMask");
            gfx->ssr.planarCaptureVPLoc = gX_Shader_GetLocation(sh, "planarCaptureVP[0]");
            for (gX_U32 pi = 0; pi < 6; pi++) {
                gX_I8 name[48];
                snprintf(name, sizeof(name), "planarCoverage%u", pi);
                gfx->ssr.planarCoverageLoc[pi] =
                    gX_Shader_GetLocation(sh, name);
            }
            gfx->ssr.receiverF0ResponseLoc = gX_Shader_GetLocation(sh, "receiverF0Response");
            gfx->ssr.captureExposureLoc = gX_Shader_GetLocation(sh, "captureExposure");
            gfx->ssr.normalFallbackAngleLoc = gX_Shader_GetLocation(sh, "normalFallbackAngle");
            gfx->ssr.normalLiftModeLoc = gX_Shader_GetLocation(sh, "normalLiftMode");
            gfx->ssr.normalLiftHybridAngleLoc = gX_Shader_GetLocation(sh, "normalLiftHybridAngle");
            gfx->ssr.normalAcceptModeLoc = gX_Shader_GetLocation(sh, "normalAcceptMode");
            //opencode: cache edge-ray A/B control.
            gfx->ssr.selfPlaneRejectEnabledLoc = gX_Shader_GetLocation(sh, "selfPlaneRejectEnabled");
            gfx->ssr.vpLoc = gX_Shader_GetLocation(sh, "vp");
            gfx->ssr.invVPLoc = gX_Shader_GetLocation(sh, "invVP");
            gfx->ssr.camPosLoc = gX_Shader_GetLocation(sh, "cameraPos");
            //opencode: SSR tuning parameter locations
            gfx->ssr.reducedLoc = gX_Shader_GetLocation(sh, "ssrReduced");
            gfx->ssr.maxStepsLoc = gX_Shader_GetLocation(sh, "maxSteps");
            gfx->ssr.stepSizeLoc = gX_Shader_GetLocation(sh, "stepSize");
            gfx->ssr.maxDistanceLoc = gX_Shader_GetLocation(sh, "maxDistance");
            gfx->ssr.depthBiasLoc = gX_Shader_GetLocation(sh, "depthBias");
            gfx->ssr.planarMapLoc = gX_Shader_GetLocation(sh, "planarMap");
            gfx->ssr.planarDepthMapLoc = gX_Shader_GetLocation(sh, "planarDepthMap");
            gfx->ssr.hasPlanarDepthLoc = gX_Shader_GetLocation(sh, "hasPlanarDepth");
            gfx->ssr.hasPlanarLoc = gX_Shader_GetLocation(sh, "hasPlanar");
            gfx->ssr.planarVPLoc = gX_Shader_GetLocation(sh, "planarVP");
            gfx->ssr.planeDistLoc = gX_Shader_GetLocation(sh, "planeDist");
            gfx->ssr.planeNormalLoc = gX_Shader_GetLocation(sh, "planeNormal");
            gfx->ssr.opacityLoc = gX_Shader_GetLocation(sh, "opacity");
            gfx->ssr.roughnessLoc = gX_Shader_GetLocation(sh, "roughness");
            gfx->ssr.maxLodLoc = gX_Shader_GetLocation(sh, "maxLod");
            gfx->ssr.maxDepthDeltaLoc = gX_Shader_GetLocation(sh, "maxDepthDelta");
            //opencode: cache opt-in silhouette distance-scale A/B control.
            gfx->ssr.maxDepthDistanceScaleLoc = gX_Shader_GetLocation(sh, "maxDepthDistanceScale");
            gfx->ssr.worldGapThresholdLoc = gX_Shader_GetLocation(sh, "worldGapThreshold");
            gfx->ssr.finalDepthThresholdLoc = gX_Shader_GetLocation(sh, "finalDepthThreshold");
            gfx->ssr.hitFacingThresholdLoc = gX_Shader_GetLocation(sh, "hitFacingThreshold");
            gfx->ssr.debugModeLoc = gX_Shader_GetLocation(sh, "debugMode");
            gfx->ssr.planarDeferLoc = gX_Shader_GetLocation(sh, "ssrPlanarDefer");
            gfx->ssr.hizMapLoc = gX_Shader_GetLocation(sh, "hizMap");
            gfx->ssr.skyLutMapLoc = gX_Shader_GetLocation(sh, "skyLutMap");
            gfx->ssr.hasSkyLutLoc = gX_Shader_GetLocation(sh, "hasSkyLut");
            gfx->ssr.skyLutFallbackLoc = gX_Shader_GetLocation(sh, "skyLutFallback");
            //opencode: v0.3.8 — fog delta LUT for sky escapes
            gfx->ssr.fogLutMapLoc = gX_Shader_GetLocation(sh, "fogLutMap");
            gfx->ssr.hasFogLutLoc = gX_Shader_GetLocation(sh, "hasFogLut");
            gfx->ssr.sunDirLoc = gX_Shader_GetLocation(sh, "sunDir");
            gfx->ssr.sunSizeLoc = gX_Shader_GetLocation(sh, "sunSize");
            gfx->ssr.sunColorLoc = gX_Shader_GetLocation(sh, "sunColor");
            gfx->ssr.waterYLoc = gX_Shader_GetLocation(sh, "waterY");
            gfx->ssr.waterHalfSizeLoc = gX_Shader_GetLocation(sh, "waterHalfSize");
            gfx->ssr.waterCenterLoc = gX_Shader_GetLocation(sh, "waterCenter");
            gfx->ssr.hasWaterLoc = gX_Shader_GetLocation(sh, "hasWater");
            //opencode: v0.1.15 — water SSR wave/ripple uniforms
            gfx->ssr.waterWaveCountLoc = gX_Shader_GetLocation(sh, "waterWaveCount");
            gfx->ssr.waterWaveDirsLoc = gX_Shader_GetLocation(sh, "waterWaveDirs");
            gfx->ssr.waterWaveAmpsLoc = gX_Shader_GetLocation(sh, "waterWaveAmps");
            gfx->ssr.waterWaveFreqsLoc = gX_Shader_GetLocation(sh, "waterWaveFreqs");
            gfx->ssr.waterWaveSpeedsLoc = gX_Shader_GetLocation(sh, "waterWaveSpeeds");
            gfx->ssr.waterWaveSteepsLoc = gX_Shader_GetLocation(sh, "waterWaveSteeps");
            gfx->ssr.waterRippleCountLoc = gX_Shader_GetLocation(sh, "waterRippleCount");
            gfx->ssr.waterRipplePosLoc = gX_Shader_GetLocation(sh, "waterRipplePos");
            gfx->ssr.waterRippleAmpLoc = gX_Shader_GetLocation(sh, "waterRippleAmp");
            gfx->ssr.waterRippleRadiusLoc = gX_Shader_GetLocation(sh, "waterRippleRadius");
            gfx->ssr.waterRipplePhaseLoc = gX_Shader_GetLocation(sh, "waterRipplePhase");
            gfx->ssr.waterRippleHeightScaleLoc =
                gX_Shader_GetLocation(sh, "waterRippleHeightScale");
            gfx->ssr.waterTimeLoc = gX_Shader_GetLocation(sh, "waterTime");
            //opencode: v0.1.11 — cubemap env fallback + edge/bounce tuning
            gfx->ssr.envMapLoc = gX_Shader_GetLocation(sh, "envMap");
            gfx->ssr.hasEnvMapLoc = gX_Shader_GetLocation(sh, "hasEnvMap");
            //opencode: M1-b — velocity.w glass flag for the env-escape
            gfx->ssr.velMapLoc = gX_Shader_GetLocation(sh, "velocityMap");
            gfx->ssr.hasVelMapLoc = gX_Shader_GetLocation(sh, "hasVelocityMap");
            gfx->ssr.glassOnLoc = gX_Shader_GetLocation(sh, "ssrGlassOn");
            //ai: GTAO-derived specular occlusion for reflected radiance.
            gfx->ssr.ssaoMapLoc = gX_Shader_GetLocation(sh, "ssaoMap");
            gfx->ssr.enableSpecularOcclusionLoc = gX_Shader_GetLocation(sh, "enableSpecularOcclusion");
            gfx->ssr.specularOcclusionLoc = gX_Shader_GetLocation(sh, "specularOcclusion");
            gfx->ssr.specularOcclusionForceAOLoc = gX_Shader_GetLocation(sh, "specularOcclusionForceAO");
            //ai: follow shader reloads without per-frame location queries.
            gfx->ssr.hybridGapTraversalLoc = gX_Shader_GetLocation(sh, "hybridGapTraversal");
            gfx->ssr.edgeFadeLoc = gX_Shader_GetLocation(sh, "edgeFade");
            gfx->ssr.maxBouncesLoc = gX_Shader_GetLocation(sh, "maxBounces");
            gfx->ssr.selfDepthFollowLoc = gX_Shader_GetLocation(sh, "selfDepthFollow");
#ifndef GX_LEAN_RELEASE
            gfx->ssr.secondaryLegacyLoc = gX_Shader_GetLocation(sh, "secondaryLegacy");
#endif
            gfx->ssr.bounceAttenLoc = gX_Shader_GetLocation(sh, "bounceAtten");
            ssrLocsCached = true;
            gfx->ssr.shader.locsStale = false;
        }
    }
    //ai: GX-I165 — source-map resolve shader locations.
    {
        static gX_I1 sourceLocsCached = false;
        if ((!sourceLocsCached || gfx->ssr.sourceMapShader.locsStale)
            && gfx->ssr.sourceMapShader.loaded)
        {
            gX_Shader sm = gfx->ssr.sourceMapShader.shader;
            gfx->ssr.sourceMapMaterialLoc = gX_Shader_GetLocation(sm, "materialMap");
            gfx->ssr.sourceMapSsrLoc = gX_Shader_GetLocation(sm, "ssrMap");
            gfx->ssr.sourceMapHasMaterialLoc = gX_Shader_GetLocation(sm, "hasMaterial");
            gfx->ssr.sourceMapHasSsrLoc = gX_Shader_GetLocation(sm, "hasSsr");
            gfx->ssr.sourceMapResLoc = gX_Shader_GetLocation(sm, "resolution");
            gfx->ssr.sourceMapRouteLoc = gX_Shader_GetLocation(sm, "routeDepthMap");
            gfx->ssr.sourceMapHasRouteLoc = gX_Shader_GetLocation(sm, "hasRouteDepth");
            sourceLocsCached = true;
            gfx->ssr.sourceMapShader.locsStale = false;
        }
    }
    //opencode: SSR Hi-Z shader locations (cached once)
    {
        static gX_I1 ssrHizLocsCached = false;
        if ((!ssrHizLocsCached || gfx->ssr.hizShader.locsStale) && gfx->ssr.hizShader.loaded)
        {
            gX_Shader hz = gfx->ssr.hizShader.shader;
            gfx->ssr.hizDepthMapLoc = gX_Shader_GetLocation(hz, "depthMap");
            gfx->ssr.hizHizMapLoc   = gX_Shader_GetLocation(hz, "hizMap");
            gfx->ssr.hizModeLoc     = gX_Shader_GetLocation(hz, "mode");
            gfx->ssr.hizScratchModeLoc = gX_Shader_GetLocation(hz, "hizScratchMode");
            gfx->ssr.hizSrcLevelLoc = gX_Shader_GetLocation(hz, "srcLevel");
            ssrHizLocsCached = true;
            gfx->ssr.hizShader.locsStale = false;
        }
    }
    //ai: GX-I197 — cache each SSAO program independently. A missing/disabled
    //    program (for example SSGI while GTAO runs) must not blank the active
    //    route's locations.
    if (gfx->ssao.blurShader.loaded
        && (!gfx->ssao.blurLocsCached
            || gfx->ssao.blurShader.locsStale))
    {
        gX_Shader bs = gfx->ssao.blurShader.shader;
        gfx->ssao.blurMapLoc       = gX_Shader_GetLocation(bs, "ssaoMap");
        gfx->ssao.blurDepthMapLoc  = gX_Shader_GetLocation(bs, "depthMap");
        gfx->ssao.blurResolutionLoc= gX_Shader_GetLocation(bs, "resolution");
        gfx->ssao.blurEdgeThresholdLoc = gX_Shader_GetLocation(bs, "edgeThreshold");
        gfx->ssao.blurLocsCached = 1;
        gfx->ssao.blurShader.locsStale = false;
    }
    if (gfx->ssao.gtaoShader.loaded
        && (!gfx->ssao.gtaoLocsCached
            || gfx->ssao.gtaoShader.locsStale))
    {
        gX_Shader gs = gfx->ssao.gtaoShader.shader;
        gfx->ssao.gtaoDepthMapLoc  = gX_Shader_GetLocation(gs, "depthMap");
        gfx->ssao.gtaoInvProjLoc   = gX_Shader_GetLocation(gs, "invProjection");
        gfx->ssao.gtaoProjLoc      = gX_Shader_GetLocation(gs, "projection");
        gfx->ssao.gtaoResolutionLoc= gX_Shader_GetLocation(gs, "resolution");
        gfx->ssao.gtaoRadiusLoc    = gX_Shader_GetLocation(gs, "radius");
        gfx->ssao.gtaoBiasLoc      = gX_Shader_GetLocation(gs, "aoBias");
        gfx->ssao.gtaoThicknessLoc = gX_Shader_GetLocation(gs, "thickness");
        gfx->ssao.gtaoStrengthLoc  = gX_Shader_GetLocation(gs, "aoStrength");
        gfx->ssao.gtaoSeedLoc       = gX_Shader_GetLocation(gs, "oracleSeed");
        gfx->ssao.gtaoSeedActiveLoc = gX_Shader_GetLocation(gs, "oracleSeedActive");
        gfx->ssao.gtaoLocsCached = 1;
        gfx->ssao.gtaoShader.locsStale = false;
#ifndef GX_LEAN_RELEASE
        if (env->ssaoLocsTrace)
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "GTAO_LOCS: cached=%d depth=%d inv=%d proj=%d res=%d radius=%d",
                gfx->ssao.gtaoLocsCached, gfx->ssao.gtaoDepthMapLoc,
                gfx->ssao.gtaoInvProjLoc, gfx->ssao.gtaoProjLoc,
                gfx->ssao.gtaoResolutionLoc, gfx->ssao.gtaoRadiusLoc);
#endif
    }
    if (gfx->ssao.gtaoAccumShader.loaded
        && (!gfx->ssao.gtaoAccumLocsCached
            || gfx->ssao.gtaoAccumShader.locsStale))
    {
        gX_Shader ga = gfx->ssao.gtaoAccumShader.shader;
        gfx->ssao.gtaoAccCurLoc    = gX_Shader_GetLocation(ga, "currentMap");
        gfx->ssao.gtaoAccHistLoc   = gX_Shader_GetLocation(ga, "historyMap");
        gfx->ssao.gtaoAccDepthMapLoc = gX_Shader_GetLocation(ga, "depthMap");
        gfx->ssao.gtaoAccHistoryValidLoc = gX_Shader_GetLocation(ga, "historyValid");
        gfx->ssao.gtaoAccVelLoc    = gX_Shader_GetLocation(ga, "velocityMap");
        gfx->ssao.gtaoAccHasVelLoc = gX_Shader_GetLocation(ga, "hasVelocity");
        gfx->ssao.gtaoAccCameraMovedLoc = gX_Shader_GetLocation(ga, "cameraMoving");
        gfx->ssao.gtaoAccResLoc    = gX_Shader_GetLocation(ga, "resolution");
        gfx->ssao.gtaoAccumLocsCached = 1;
        gfx->ssao.gtaoAccumShader.locsStale = false;
    }
    if (gfx->ssao.ssgiShader.loaded
        && (!gfx->ssao.ssgiLocsCached
            || gfx->ssao.ssgiShader.locsStale))
    {
        gX_Shader gi = gfx->ssao.ssgiShader.shader;
        gfx->ssao.ssgiSceneColorLoc = gX_Shader_GetLocation(gi, "sceneColor");
        gfx->ssao.ssgiDepthLoc      = gX_Shader_GetLocation(gi, "depthMap");
        gfx->ssao.ssgiInvProjLoc    = gX_Shader_GetLocation(gi, "invProjection");
        gfx->ssao.ssgiProjLoc       = gX_Shader_GetLocation(gi, "projection");
        gfx->ssao.ssgiResLoc        = gX_Shader_GetLocation(gi, "resolution");
        gfx->ssao.ssgiRadiusLoc     = gX_Shader_GetLocation(gi, "radius");
        gfx->ssao.ssgiBiasLoc       = gX_Shader_GetLocation(gi, "giBias");
        gfx->ssao.ssgiThicknessLoc  = gX_Shader_GetLocation(gi, "thickness");
        gfx->ssao.ssgiIntensityLoc  = gX_Shader_GetLocation(gi, "intensity");
        gfx->ssao.ssgiPrevLoc       = gX_Shader_GetLocation(gi, "prevGI");
        gfx->ssao.ssgiBounceLoc     = gX_Shader_GetLocation(gi, "bounceGain");
        gfx->ssao.ssgiSeedLoc       = gX_Shader_GetLocation(gi, "oracleSeed");
        gfx->ssao.ssgiSeedActiveLoc = gX_Shader_GetLocation(gi, "oracleSeedActive");
        gfx->ssao.ssgiLocsCached = 1;
        gfx->ssao.ssgiShader.locsStale = false;
    }
    if (gfx->ssao.ssgiBlurShader.loaded
        && (!gfx->ssao.ssgiBlurLocsCached
            || gfx->ssao.ssgiBlurShader.locsStale))
    {
        gX_Shader gb = gfx->ssao.ssgiBlurShader.shader;
        gfx->ssao.ssgiBlurMapLoc  = gX_Shader_GetLocation(gb, "ssgiMap");
        gfx->ssao.ssgiBlurDepthLoc= gX_Shader_GetLocation(gb, "depthMap");
        gfx->ssao.ssgiBlurResLoc  = gX_Shader_GetLocation(gb, "resolution");
        gfx->ssao.ssgiBlurNearLoc = -1;
        gfx->ssao.ssgiBlurFarLoc = -1;
        gfx->ssao.ssgiBlurLocsCached = 1;
        gfx->ssao.ssgiBlurShader.locsStale = false;
    }
    if (gfx->ssao.ssgiAccumShader.loaded
        && (!gfx->ssao.ssgiAccumLocsCached
            || gfx->ssao.ssgiAccumShader.locsStale))
    {
        gX_Shader ga2 = gfx->ssao.ssgiAccumShader.shader;
        gfx->ssao.ssgiAccCurLoc    = gX_Shader_GetLocation(ga2, "currentMap");
        gfx->ssao.ssgiAccHistLoc   = gX_Shader_GetLocation(ga2, "historyMap");
        gfx->ssao.ssgiAccHistoryValidLoc = gX_Shader_GetLocation(ga2, "historyValid");
        gfx->ssao.ssgiAccVelLoc    = gX_Shader_GetLocation(ga2, "velocityMap");
        gfx->ssao.ssgiAccHasVelLoc = gX_Shader_GetLocation(ga2, "hasVelocity");
        gfx->ssao.ssgiAccResLoc    = gX_Shader_GetLocation(ga2, "resolution");
        gfx->ssao.ssgiAccumLocsCached = 1;
        gfx->ssao.ssgiAccumShader.locsStale = false;
    }

    //opencode: heap iteration for models
    {
        gX_F64 modelDeltaTime = gX_FrameTime_Get();
        GX_HEAP_FOREACH(gfx->models, gX_RendererGFX_Model, model) {
            gX_RendererGFX_Model_Orbit_Update(model, modelDeltaTime);
            gX_RendererGFX_Animation_Update(model, modelDeltaTime);
            gX_RendererGFX_Model_Update(model, gfx);
        }
    }
    //ai: GX-I175 — deterministic unload witness for owned OBJ textures.
#ifndef GX_LEAN_RELEASE
    {
        static gX_I1 unloaded = 0;
        if (!unloaded && env->modelUnloadSet
            && maindata.frameCount >= env->modelUnloadFrame)
        {
            unloaded = 1;
            gX_RendererGFX_Model_RemoveAll(gfx);
            gX_U32 remaining = 0;
            GX_HEAP_FOREACH(gfx->models, gX_RendererGFX_Model, unloadedModel) {
                if (unloadedModel->loaded) remaining++;
            }
#ifndef GX_LEAN_RELEASE
            gX_TraceLog_GFX(gX_LOG_NOTICE, "MODEL_UNLOAD: remaining=%u",
                remaining);
#endif
        }
    }
#endif

    //opencode: heap iteration for textures
    {
        GX_HEAP_FOREACH(gfx->textures, gX_RendererGFX_Texture, tex) {
            gX_I1 wasLoaded = tex->wrapper.loadingState.loaded;
            //ai: newly loaded ordinary heap textures inherit the current policy without a settings toggle.
            if (!tex->wrapper.isSkybox && (!tex->wrapper.loadingState.loaded
                || tex->wrapper.filter != gfx->state.textureFilter))
            {
                tex->wrapper.filter = gfx->state.textureFilter;
                tex->wrapper.filterChanged = true;
            }
            gX_RendererGFX_Texture_Update(tex);
            if (!wasLoaded && tex->wrapper.loadingState.loaded
                && tex->wrapper.texture.id > 0) {
                //ai: a late load must inherit the current LOD bias, not wait
                //    for the next global filter change.
                gX_U32 target = gX_RHI_Tex_GetTarget(tex->wrapper.texture.id);
                if (target == 0) target = gX_RHI_TEXTURE_2D;
                if (target != gX_RHI_TEXTURE_2D_MULTISAMPLE)
                    gX_RHI_Tex_Paramf(tex->wrapper.texture.id,
                        (gX_I32)target, gX_RHI_TEXTURE_LOD_BIAS,
                        gfx->state.mipmapBias);
            }
            if (env->textureFilterTrace
                && tex->wrapper.loadingState.loaded
                && tex->wrapper.texture.id > 0) {
                gX_U32 id = tex->wrapper.texture.id;
                gX_I32 minimum = gX_RHI_Tex_GetParam(id, gX_RHI_TEXTURE_2D,
                    gX_RHI_TEXTURE_MIN_FILTER);
                gX_I32 maximum = gX_RHI_Tex_GetParam(id, gX_RHI_TEXTURE_2D,
                    gX_RHI_TEXTURE_MAG_FILTER);
                gX_I32 anisotropy = gX_RHI_Tex_GetParam(id, gX_RHI_TEXTURE_2D,
                    gX_RHI_TEXTURE_MAX_ANISOTROPY);
                gX_F32 bias = gX_RHI_Tex_GetParamf(id, gX_RHI_TEXTURE_2D,
                    gX_RHI_TEXTURE_LOD_BIAS);
                gX_TraceLog_GFX(gX_LOG_NOTICE,
                    "TEXTURE_FILTER: path=%s id=%u frame=%llu filter=%d "
                    "min=%d mag=%d aniso=%d bias=%.4f",
                    tex->wrapper.path, id,
                    (unsigned long long)maindata.frameCount,
                    tex->wrapper.filter, minimum, maximum, anisotropy, bias);
            }
        }
    }

    gX_RendererGFX_RenderTexture *map0u = gX_Heap_SeekPtr_Index(&gfx->maps, 0);
    if (map0u) gX_RendererGFX_RenderTexture_Update(map0u);

    //opencode: decal lifetime update
    gX_RendererGFX_Decal_UpdateAll(gfx);

    //ai: update water dynamics without resetting the editor/preset's authored plane height.
    if (gfx->state.ENABLE_WATER) {
        gX_RendererWater_Update(&gfx->water);
    }

}
