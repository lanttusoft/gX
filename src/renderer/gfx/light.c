/**********************************************************************************************
*
*   [gX: src/renderer/gfx/light.c]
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


#include "light.h"
#include "motion_path.h"
#include "glb_loader.h"

#include "../gfx.h"

#include <string.h>
#include <stdlib.h>

#include "../../common/macros.h"
#include "boilerplate.h"

#include "../../gxmath/matrix.h"
#include "../../gxmath/vector3.h"
#include "../../gxmath/gxmath.h"
#include <math.h>
#include "../../rhi/rhi_fbo.h"
#include "../../rhi/rhi.h"
#include "../../rhi/rhi_caps.h"
#include "../../rhi/rhi_tex.h"

gX_I32 gX_RendererGFX_Light_Init(gX_RendererGFX_Light *light) {
    light->ownerUid = 0;
#ifndef GX_LEAN_RELEASE
    light->sourceLightIndex = -1;
    light->sourceOwnerUid = 0;
    light->orbitAutoPaused = 0;
#endif
    light->dir = (gX_F32v3){1.0f,-1.0f,1.0f}; //opencode: sun shines from above, casts downward shadows
    //opencode: initialize pos to a visible default (was uninit, causing debug spheres at origin)
    light->pos = (gX_F32v3){0.0f, 5.0f, 0.0f}; //opencode: above center for shadow testing
    light->orbitEnabled = 0;
    light->orbitPaused = 0;
    light->orbitLoop = 1;
    light->orbitPlane = 1;
    light->orbitCenter = light->pos;
    light->orbitRadius = 2.0f;
    light->orbitSpeed = 45.0f;
    light->orbitPhase = 0.0f;
    light->orbitElapsed = 0.0;
    //opencode: waypoint paths start empty; circle mode is the default.
    light->pathMode = 0;
    light->pathWaypointCount = 0;
    light->pathPingPong = 0;
    light->pathSmooth = 0;
    memset(light->pathWaypoints, 0, sizeof(light->pathWaypoints));
    //opencode: in-handles mirror the out side until authored independently.
    light->pathHandlesIndependent = 0;
    memset(light->pathTangentsIn, 0, sizeof(light->pathTangentsIn));
    gX_RendererGFX_Camera_Init(&light->camera);
    light->camera.camera3D.position.x = 0.1f;
    light->brightness = 1.0f;
    light->diffuseTint = gX_WHITE;
    light->specularTint = gX_WHITE;
    light->diffuseFactor = 1.0f;
    light->specularFactor = 1.0f;
    light->color = gX_WHITE;
    light->attenConst = 1.0f;
    light->attenLinear = 0.09f;
    light->attenQuad = 0.032f;
    //opencode: light cookie defaults
    light->cookieTex = (gX_Texture){0};
    light->cookieEnabled = false;
    //opencode: spot light cone default — 0 made spot lights invisible
    //   (smoothstep(cos(0), cos(0), cosAng) = 0 for any off-axis fragment)
    light->fov = 45.0f;

    //opencode: point light shadow defaults
    light->castShadows = false;
    light->shadowSize = gX_GFX_SHADOW_MAP_SIZE;
    light->shadowFov = 90.0f;
    light->shadowFboID = 0;
    light->shadowDepth = (gX_Texture){0};
    light->shadowFar = 50.0f;
    light->shadowRange = 0.0f; //opencode: 0 = unlimited shadow range
    return 0;
}

//opencode: evaluate point-light orbit state in world space with a bounded
//   frame delta so window stalls do not teleport the light around its path.
gX_I0 gX_RendererGFX_Light_Orbit_Update(gX_RendererGFX_Light *light,
    gX_F64 deltaTime) {
    if (!light) return;
#ifndef GX_LEAN_RELEASE
    if (!light->orbitEnabled || light->type != 1 || !light->orbitPaused)
        light->orbitAutoPaused = 0;
#endif
    if (!light->orbitEnabled || light->type != 1) return;
    if (light->pathMode == 1 && light->pathWaypointCount >= 2) {
#ifndef GX_LEAN_RELEASE
        gX_I1 wasPaused = light->orbitPaused;
#endif
        gX_MotionPath_Waypoint_Update(light->pathWaypoints, light->pathTangents,
            light->pathTangentsIn, light->pathHandlesIndependent,
            &light->pathWaypointCount, gX_GFX_LIGHT_WAYPOINTS, light->orbitLoop,
            light->pathPingPong, light->pathSmooth, light->pathBezier,
            light->orbitSpeed, deltaTime, &light->orbitElapsed,
            &light->orbitPaused, &light->pos);
#ifndef GX_LEAN_RELEASE
        if (!wasPaused && light->orbitPaused) light->orbitAutoPaused = 1;
#endif
    } else {
        if (!isfinite(light->orbitElapsed) || light->orbitElapsed < 0.0)
            light->orbitElapsed = 0.0;
        if (!light->orbitPaused && isfinite(deltaTime) && deltaTime > 0.0) {
            if (deltaTime > 0.25) deltaTime = 0.25;
            light->orbitElapsed += deltaTime;
        }
        gX_F64 speed = isfinite(light->orbitSpeed) ? light->orbitSpeed : 0.0;
        if (!light->orbitLoop && !light->orbitPaused && fabs(speed) > 0.000001) {
            gX_F64 duration = 360.0 / fabs(speed);
            if (light->orbitElapsed >= duration) {
                light->orbitElapsed = duration;
                light->orbitPaused = 1;
#ifndef GX_LEAN_RELEASE
                light->orbitAutoPaused = 1;
#endif
            }
        }
        gX_F64 phase = isfinite(light->orbitPhase) ? light->orbitPhase : 0.0;
        gX_F64 angle = fmod(phase + light->orbitElapsed * speed, 360.0);
        if (angle < 0.0) angle += 360.0;
        gX_F32 radians = (gX_F32)angle * gX_DEG2RAD;
        gX_F32 radius = isfinite(light->orbitRadius) && light->orbitRadius > 0.0f
            ? light->orbitRadius : 0.0f;
        gX_F32 x = cosf(radians) * radius;
        gX_F32 y = sinf(radians) * radius;
        switch (light->orbitPlane) {
            case 0:
                light->pos = (gX_F32v3){light->orbitCenter.x + x,
                    light->orbitCenter.y + y, light->orbitCenter.z};
                break;
            case 2:
                light->pos = (gX_F32v3){light->orbitCenter.x,
                    light->orbitCenter.y + x, light->orbitCenter.z + y};
                break;
            default:
                light->pos = (gX_F32v3){light->orbitCenter.x + x,
                    light->orbitCenter.y, light->orbitCenter.z + y};
                break;
        }
    }
    //opencode: cache the trace hook — this runs per orbiting light per frame.
    static gX_I1 s_motionTraceChecked = 0;
    static gX_I1 s_motionTrace = 0;
    if (!s_motionTraceChecked) {
        const gX_I8 *trace = getenv("GX_MOTION_TRACE");
        s_motionTrace = (trace && trace[0] && trace[0] != '0') ? 1 : 0;
        s_motionTraceChecked = 1;
    }
    if (s_motionTrace) {
        gX_TraceLog(gX_LOG_INFO,
            "GFX_MOTION: kind=light pos=(%.3f,%.3f,%.3f) elapsed=%.3f paused=%d",
            light->pos.x, light->pos.y, light->pos.z,
            light->orbitElapsed, light->orbitPaused);
    }
}

//opencode: point light shadow depth resources — a SINGLE shared 2D array
//   texture (6 layers per shadow light) replaces the per-light depth cubemaps.
//   The array is created once (gX_RendererGFX_PointShadow_InitArray); lights
//   reference it via shadowFboID/shadowDepth.
//opencode: Phase 1b — lazy storage: the full array is created only for a real
//   shadow-casting point light (see the demand scan in shader.c + Light_Update
//   below). Otherwise a tiny 1-layer placeholder keeps the sampler valid
//   (farPlanes stay 0 → never sampled).
//ai: GX-I235 — array-depth admission and lifecycle evidence. Candidate storage
//    is fully validated before the placeholder is retired; failed attempts keep
//    the placeholder usable and allow a later retry.
static gX_U32 PointShadow_MaxLayers(void)
{
    gX_U32 layers = 0;
    const gX_RHI_Caps *caps = gX_RHI_GetCaps();
    if (caps && caps->maxArrayTextureLayers > 0)
        layers = (gX_U32)caps->maxArrayTextureLayers;
    else
        layers = (gX_U32)gX_GFX_MAX_POINT_SHADOW_LIGHTS * 6u;
#ifndef GX_LEAN_RELEASE
    const gX_I8 *hook = getenv("GX_T_POINT_SHADOW_MAX_LAYERS");
    if (hook && hook[0])
    {
        gX_I32 value = atoi((const char *)hook);
        if (value >= 0) layers = (gX_U32)value;
    }
#endif
    return layers;
}

GX_NOINLINE_OPTIMIZE_OS
gX_I0 gX_RendererGFX_PointShadow_CacheLimits(gX_RendererGFX *gfx)
{
    if (!gfx) return;
    gX_U32 maxLayers = PointShadow_MaxLayers();
    gX_U32 maxLights = gX_RendererGFX_PointShadow_AdmitLights(maxLayers);
    gfx->common.pointShadowMaxLayers = maxLayers;
    gfx->common.pointShadowMaxLights = maxLights;
    gX_TraceLog_GFX(gX_LOG_NOTICE,
        "POINT_SHADOW_LIMIT: max_layers=%u admitted_lights=%u engine_lights=%u",
        maxLayers, maxLights, (gX_U32)gX_GFX_MAX_POINT_SHADOW_LIGHTS);
}

#ifndef GX_LEAN_RELEASE
static gX_I1 PointShadow_TakeHookOnce(const gX_I8 *name, gX_I1 *used)
{
    if (*used) return 0;
    const gX_I8 *value = getenv(name);
    if (!value || !value[0] || value[0] == '0') return 0;
    *used = 1;
    return 1;
}

static gX_I1 PointShadow_HookEnabled(const gX_I8 *name)
{
    const gX_I8 *value = getenv(name);
    return value && value[0] && value[0] != '0';
}
#endif

GX_NOINLINE_OPTIMIZE_OS
gX_I0 gX_RendererGFX_PointShadow_InitPlaceholder(gX_RendererGFX *gfx) {
    if (gfx->common.pointShadowInited) return;
    gX_U32 tex = gX_RHI_Tex_Gen(gX_RHI_TEXTURE_2D_ARRAY, "point_shadow_placeholder");
    if (tex == 0 || gX_RHI_Tex_Storage3D(tex, gX_RHI_TEXTURE_2D_ARRAY, 1,
            gX_RHI_DEPTH_COMPONENT24, 8, 8, 1) != 0) {
        if (tex > 0) gX_RHI_Tex_Delete(tex);
        gX_TraceLog_GFX(gX_LOG_WARNING,
            "POINT_SHADOW: placeholder allocation failed");
        return;
    }
    gX_RHI_Tex_Param(tex, gX_RHI_TEXTURE_2D_ARRAY, gX_RHI_TEXTURE_MIN_FILTER, gX_RHI_NEAREST);
    gX_RHI_Tex_Param(tex, gX_RHI_TEXTURE_2D_ARRAY, gX_RHI_TEXTURE_MAG_FILTER, gX_RHI_NEAREST);
    gX_RHI_Tex_Param(tex, gX_RHI_TEXTURE_2D_ARRAY, gX_RHI_TEXTURE_WRAP_S, gX_RHI_CLAMP_TO_EDGE);
    gX_RHI_Tex_Param(tex, gX_RHI_TEXTURE_2D_ARRAY, gX_RHI_TEXTURE_WRAP_T, gX_RHI_CLAMP_TO_EDGE);
    gX_RHI_Tex_Param(tex, gX_RHI_TEXTURE_2D_ARRAY, gX_RHI_TEXTURE_COMPARE_MODE, gX_RHI_NONE);
    gfx->common.pointShadowArray = tex;
    gfx->common.pointShadowFbo = 0;
    gfx->common.pointShadowSize = 8;
    gfx->common.pointShadowInited = true;
    gfx->common.pointShadowPlaceholder = true;
#ifndef GX_LEAN_RELEASE
    gfx->common.pointShadowVramBytes = 0;
#endif
    gX_TraceLog_GFX(gX_LOG_NOTICE,
        "point shadow placeholder created: 8x8 layers=1 tex=%u", tex);
}

GX_NOINLINE_OPTIMIZE_OS
//[ai: idea=GX-I301, reason="synthetic VRAM budget can deny point-shadow array, keeping placeholder"]
gX_I0 gX_RendererGFX_PointShadow_InitArray(gX_RendererGFX *gfx) {
    if (gfx->common.pointShadowInited && !gfx->common.pointShadowPlaceholder) return;
    gX_U32 maxLights = gfx->common.pointShadowMaxLights;
    if (maxLights == 0) {
        if (!gfx->common.pointShadowInited)
            gX_RendererGFX_PointShadow_InitPlaceholder(gfx);
        return;
    }
#ifndef GX_LEAN_RELEASE
    if (PointShadow_HookEnabled("GX_T_POINT_SHADOW_PLACEHOLDER_FIRST")
        && !gfx->common.pointShadowInited)
        gX_RendererGFX_PointShadow_InitPlaceholder(gfx);
#endif
    gX_I1 hadPlaceholder = gfx->common.pointShadowInited
        && gfx->common.pointShadowPlaceholder;
    gX_U32 size = gX_GFX_POINT_SHADOW_ARRAY_SIZE;
    const gX_RHI_Caps *caps = gX_RHI_GetCaps();
    if (caps && caps->maxTextureSize > 0
        && (gX_U32)caps->maxTextureSize < size)
        size = (gX_U32)caps->maxTextureSize;
    if (size == 0) size = 1;
    gX_U32 layers = maxLights * 6u;
    gX_U64 need = (gX_U64)size * (gX_U64)size * (gX_U64)layers * 4u;
    gX_U32 tex = 0;
    gX_U32 fbo = 0;
    gX_I1 storageFailed = 0;
    gX_I1 fboFailed = 0;
#ifndef GX_LEAN_RELEASE
    if (caps && caps->virtualVramMb > 0) {
        gX_U64 budget = (gX_U64)caps->virtualVramMb * 1024u * 1024u;
        gX_U64 used = gX_RendererGFX_RT_VramBytes();
        if (used + need > budget) {
            static gX_U64 deniedNeed = 0;
            static gX_U64 deniedBudget = 0;
            if (need != deniedNeed || budget != deniedBudget) {
                gX_TraceLog_GFX(gX_LOG_WARNING,
                    "POINT_SHADOW: virtual budget denied size=%u layers=%u "
                    "need=%.3f MB used=%.3f MB budget=%.3f MB",
                    size, layers, (gX_F64)need / (1024.0 * 1024.0),
                    (gX_F64)used / (1024.0 * 1024.0),
                    (gX_F64)budget / (1024.0 * 1024.0));
                deniedNeed = need;
                deniedBudget = budget;
            }
            storageFailed = 1;
        }
    }
    static gX_I1 storageHookUsed = 0;
    static gX_I1 fboHookUsed = 0;
    if (PointShadow_TakeHookOnce("GX_T_POINT_SHADOW_STORAGE_FAIL_ONCE",
            &storageHookUsed))
        storageFailed = 1;
#endif
    if (!storageFailed) {
        tex = gX_RHI_Tex_Gen(gX_RHI_TEXTURE_2D_ARRAY, "point_shadow_array");
        if (tex == 0) storageFailed = 1;
    }
    if (!storageFailed) {
        if (gX_RHI_Tex_Storage3D(tex, gX_RHI_TEXTURE_2D_ARRAY, 1,
                gX_RHI_DEPTH_COMPONENT24, size, size, layers) != 0)
            storageFailed = 1;
    }
    if (!storageFailed) {
        gX_RHI_Tex_Param(tex, gX_RHI_TEXTURE_2D_ARRAY, gX_RHI_TEXTURE_MIN_FILTER, gX_RHI_NEAREST);
        gX_RHI_Tex_Param(tex, gX_RHI_TEXTURE_2D_ARRAY, gX_RHI_TEXTURE_MAG_FILTER, gX_RHI_NEAREST);
        gX_RHI_Tex_Param(tex, gX_RHI_TEXTURE_2D_ARRAY, gX_RHI_TEXTURE_WRAP_S, gX_RHI_CLAMP_TO_EDGE);
        gX_RHI_Tex_Param(tex, gX_RHI_TEXTURE_2D_ARRAY, gX_RHI_TEXTURE_WRAP_T, gX_RHI_CLAMP_TO_EDGE);
        gX_RHI_Tex_Param(tex, gX_RHI_TEXTURE_2D_ARRAY, gX_RHI_TEXTURE_COMPARE_MODE, gX_RHI_NONE);
        if (gX_RHI_FBO_Gen(1, &fbo) != 0 || fbo == 0)
            fboFailed = 1;
    }
    if (!storageFailed && !fboFailed) {
        gX_RHI_BindFBO(fbo);
        gX_RHI_FBO_AttachLayer(tex, gX_RHI_DEPTH_ATTACHMENT, 0, 0);
        gX_RHI_DrawBuffer(gX_RHI_NONE);
        gX_RHI_ReadBuffer(gX_RHI_NONE);
        gX_I1 complete = gX_RHI_FBO_IsComplete();
#ifndef GX_LEAN_RELEASE
        if (complete && PointShadow_TakeHookOnce(
                "GX_T_POINT_SHADOW_FBO_FAIL_ONCE", &fboHookUsed))
            complete = 0;
#endif
        gX_RHI_UnbindFBO();
        gX_RHI_DrawBuffer(gX_RHI_BACK);
        if (!complete) fboFailed = 1;
    }
    if (storageFailed || fboFailed) {
        if (fbo > 0) gX_RHI_FBO_Delete(fbo);
        if (tex > 0) gX_RHI_Tex_Delete(tex);
        if (!gfx->common.pointShadowInited)
            gX_RendererGFX_PointShadow_InitPlaceholder(gfx);
        gX_I1 hasPlaceholder = gfx->common.pointShadowInited
            && gfx->common.pointShadowPlaceholder;
        gX_TraceLog_GFX(gX_LOG_WARNING,
            "POINT_SHADOW: candidate rejected reason=%s layers=%u size=%u "
            "keeping=%s",
            storageFailed ? "storage" : "fbo", layers, size,
            hasPlaceholder ? "placeholder" : "none");
        return;
    }
    if (hadPlaceholder && gfx->common.pointShadowArray > 0)
        gX_RHI_Tex_Delete(gfx->common.pointShadowArray);
#ifndef GX_LEAN_RELEASE
    gX_RendererGFX_RT_VramReserve(need);
    gfx->common.pointShadowVramBytes = need;
#endif
    gfx->common.pointShadowArray = tex;
    gfx->common.pointShadowFbo = fbo;
    gfx->common.pointShadowSize = (gX_I32)size;
    gfx->common.pointShadowInited = true;
    gfx->common.pointShadowPlaceholder = false;
    gX_TraceLog_GFX(gX_LOG_NOTICE,
        "point shadow array created: %dx%d layers=%u tex=%u fbo=%u "
        "admitted_lights=%u max_layers=%u",
        size, size, layers, tex, fbo, maxLights,
        gfx->common.pointShadowMaxLayers);
}

//opencode: attach a shadow light to the shared array (no per-light FBO/cubemap)
static gX_I0 gX_AttachPointShadowToArray(gX_RendererGFX *gfx, gX_RendererGFX_Light *light) {
    if (!gfx->common.pointShadowInited || gfx->common.pointShadowPlaceholder
        || gfx->common.pointShadowFbo == 0) {
        light->shadowFboID = 0;
        light->shadowDepth = (gX_Texture){0};
        light->shadowSize = 0;
        return;
    }
    light->shadowFboID = gfx->common.pointShadowFbo;
    light->shadowDepth.id = gfx->common.pointShadowArray;
    light->shadowDepth.width = gfx->common.pointShadowSize;
    light->shadowDepth.height = gfx->common.pointShadowSize;
    light->shadowSize = (gX_U32)gfx->common.pointShadowSize;
}

//opencode: compute 6 cubemap face view-projection matrices for point light shadow
static gX_I0 gX_ComputePointShadowMatrices(gX_RendererGFX_Light *light) {
    gX_F32v3 pos = light->pos;
    gX_F32 far = light->shadowFar;
    //ai: GX-I176 C10 — cubemap sampling is canonical 90° per face; an authored
    //    non-90 point FOV produces a projection those lookups cannot invert.
    const gX_I8 *legacyHook = getenv("GX_T_POINT_SHADOW_FOV_LEGACY");
    gX_I1 legacyFov = legacyHook && legacyHook[0] == '1';
    gX_F32 authoredFov = light->shadowFov;
    gX_F32 usedFov = 90.0f;
    if (legacyFov) {
        usedFov = isfinite(authoredFov) ? authoredFov : 90.0f;
        if (usedFov < 10.0f) usedFov = 10.0f;
        if (usedFov > 170.0f) usedFov = 170.0f;
    }
    if (!legacyFov && light->castShadows && isfinite(authoredFov)
        && fabsf(authoredFov - 90.0f) > 0.01f) {
        static gX_I1 warnedAuthoredFov = 0;
        if (!warnedAuthoredFov) {
            warnedAuthoredFov = 1;
            gX_TraceLog_GFX(gX_LOG_WARNING,
                "POINT_SHADOW_FOV: authored=%.3f ignored; cube lookup is 90 "
                "(GX_T_POINT_SHADOW_FOV_LEGACY=1 keeps it)", authoredFov);
        }
    }
    if (getenv("GX_T_POINT_SHADOW_FOV_TRACE"))
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "POINT_SHADOW_FOV: authored=%.3f used=%.3f legacy=%d",
            authoredFov, usedFov, legacyFov ? 1 : 0);
    gX_Matrix proj = gX_Matrix_Perspective(usedFov * gX_DEG2RAD, 1.0f, 0.1f, far); // deg→rad
    
    gX_F32v3 targets[6];
    gX_F32v3 ups[6];
    targets[0] = gX_F32v3_Add(pos, (gX_F32v3){ 1.0f, 0.0f, 0.0f}); ups[0] = (gX_F32v3){0.0f,-1.0f, 0.0f};
    targets[1] = gX_F32v3_Add(pos, (gX_F32v3){-1.0f, 0.0f, 0.0f}); ups[1] = (gX_F32v3){0.0f,-1.0f, 0.0f};
    targets[2] = gX_F32v3_Add(pos, (gX_F32v3){ 0.0f, 1.0f, 0.0f}); ups[2] = (gX_F32v3){0.0f, 0.0f, 1.0f};
    targets[3] = gX_F32v3_Add(pos, (gX_F32v3){ 0.0f,-1.0f, 0.0f}); ups[3] = (gX_F32v3){0.0f, 0.0f,-1.0f};
    targets[4] = gX_F32v3_Add(pos, (gX_F32v3){ 0.0f, 0.0f, 1.0f}); ups[4] = (gX_F32v3){0.0f,-1.0f, 0.0f};
    targets[5] = gX_F32v3_Add(pos, (gX_F32v3){ 0.0f, 0.0f,-1.0f}); ups[5] = (gX_F32v3){0.0f,-1.0f, 0.0f};
    
    for (int i = 0; i < 6; i++) {
        gX_Matrix view = gX_Matrix_LookAt(pos, targets[i], ups[i]);
        light->shadowViews[i] = gX_Matrix_Multiply(view, proj); // view then projection
    }
}

//opencode: update camera3D.position so depth pass matches matLightSpace (was modifying a local copy, leaving camera3D at init position)
gX_I0 gX_RendererGFX_Light_Update(gX_RendererGFX *gfx, gX_RendererGFX_Light *light) {
    gX_F32 near = light->camera.near;
    gX_F32 far = light->camera.far;
    gX_F32 size = light->camera.size;
    gX_F32v3 lightDir = gX_F32v3_Normalize(light->dir);
    light->camera.camera3D.position = gX_F32v3_Sub(light->camera.camera3D.target,
                                                    gX_F32v3_MulScalar(lightDir, far * 0.5f));
    //opencode: compute a safe up vector for the light camera — the default (0,1,0)
    //   is degenerate when the light direction is parallel to Y (cross product of
    //   parallel vectors is zero, producing a NaN view matrix). Tilt the up vector
    //   to Z when the view direction aligns with Y, matching the pattern in draw.c
    //   for decal orientation (line 857: "if (fabsf(d->normal.y) > 0.99f)").
    gX_F32v3 viewDir = gX_F32v3_Normalize(gX_F32v3_Sub(light->camera.camera3D.target,
                                                       light->camera.camera3D.position));
    gX_F32v3 safeUp = (gX_F32v3){0.0f, 1.0f, 0.0f};
    if (fabsf(viewDir.y) > 0.99f) {
        safeUp = (gX_F32v3){0.0f, 0.0f, 1.0f};
    }
    light->camera.view = gX_Matrix_LookAt(light->camera.camera3D.position,
                                          light->camera.camera3D.target,
                                          safeUp);
    light->camera.projection = gX_Matrix_Ortho(-size, +size, -size, +size, near, far);
    light->camera.viewProjection = gX_Matrix_Multiply(light->camera.view, light->camera.projection); //opencode: view then projection (row-major storage: matrices transpose in GLSL, so multiply order is reversed)
    
    //opencode: update point light shadow resources — the light shares the
    //   renderer-wide 2D array texture (created on demand); the light only
    //   owns its 6 face view matrices
    if (light->castShadows && !light->sun) {
        if (gfx->state.ENABLE_POINT_SHADOWS) {
            gX_U32 slot = 0;
            if (gfx->lights.data) {
                const gX_U8 *base = (const gX_U8 *)gfx->lights.data;
                const gX_U8 *ptr = (const gX_U8 *)light;
                if (ptr >= base) slot = (gX_U32)((ptr - base) / sizeof(*light));
            }
            gX_I1 wanted = gX_RendererGFX_PointShadow_SlotAdmit(slot)
                && slot < gfx->common.pointShadowMaxLights;
            if (wanted) {
                if (!gfx->common.pointShadowInited || gfx->common.pointShadowPlaceholder) {
                    gX_RendererGFX_PointShadow_InitArray(gfx);
                }
            }
            gX_I1 admitted = wanted
                && gfx->common.pointShadowInited
                && !gfx->common.pointShadowPlaceholder
                && gfx->common.pointShadowFbo > 0;
            if (admitted)
                gX_AttachPointShadowToArray(gfx, light);
            else {
                light->shadowFboID = 0;
                light->shadowDepth = (gX_Texture){0};
                light->shadowSize = 0;
            }
            gX_ComputePointShadowMatrices(light);
        }
    }
}

#ifndef GX_LEAN_RELEASE
static gX_I1 gfx_light_model_attached(gX_RendererGFX *gfx,
    gX_RendererGFX_Model *model, gX_RendererGFX_Light *light) {
    if (!gfx || !model || !model->glbData || !gfx->lights.data) return 0;
    gX_U8 *base = (gX_U8 *)gfx->lights.data;
    gX_U8 *ptr = (gX_U8 *)light;
    if (ptr < base || ptr >= base
        + (size_t)gfx->lights.amount * sizeof(*light)) return 0;
    gX_I32 slot = (gX_I32)((ptr - base) / sizeof(*light));
    for (gX_I32 i = 0; i < model->glbData->lightCount; i++)
        if (model->glbData->lightIndices[i] == slot) return 1;
    return 0;
}

static gX_I1 gfx_light_set_source_mask(gX_RendererGFX *gfx,
    gX_RendererGFX_Light *light, gX_I1 suppressed) {
    if (!gfx || !light || light->sourceLightIndex < 0) return 0;
    gX_U32 owner = light->sourceOwnerUid
        ? light->sourceOwnerUid : light->ownerUid;
    if (owner == 0) return 0;
    for (gX_U32 i = 0; i < gfx->models.amount; i++) {
        if (!gfx->models.meta[i].USED) continue;
        gX_RendererGFX_Model *model = (gX_RendererGFX_Model *)
            gX_Heap_SeekPtr_Index(&gfx->models, i);
        if (!model || model->uid != owner || !model->glbData) continue;
        gX_I32 *list = model->glbSuppressedLights;
        if (suppressed) {
            for (gX_U32 j = 0; j < gX_GFX_MODEL_SUPPRESSED_LIGHTS; j++)
                if (list[j] == light->sourceLightIndex) return 1;
            for (gX_U32 j = 0; j < gX_GFX_MODEL_SUPPRESSED_LIGHTS; j++)
                if (list[j] < 0) {
                    list[j] = light->sourceLightIndex;
                    return 1;
                }
            return 0;
        }
        for (gX_U32 j = 0; j < gX_GFX_MODEL_SUPPRESSED_LIGHTS; j++)
            if (list[j] == light->sourceLightIndex) {
                for (gX_U32 k = j; k + 1 < gX_GFX_MODEL_SUPPRESSED_LIGHTS; k++)
                    list[k] = list[k + 1];
                list[gX_GFX_MODEL_SUPPRESSED_LIGHTS - 1] = -1;
                break;
            }
        return 1;
    }
    return 0;
}

//ai: clear model ownership and suppress the replaced source light on reload.
gX_I1 gX_RendererGFX_Light_Promote(gX_RendererGFX *gfx,
    gX_RendererGFX_Light *light) {
    if (!light || light->ownerUid == 0) return 0;
    if (!gfx_light_set_source_mask(gfx, light, 1)) return 0;
    light->ownerUid = 0;
    return 1;
}

//ai: undo/redo restores ownership and keeps the source-suppression list in sync.
gX_I0 gX_RendererGFX_Light_RestoreOwner(gX_RendererGFX *gfx,
    gX_RendererGFX_Light *light, gX_U32 ownerUid) {
    if (!light) return;
    gX_I1 ownerValid = 0;
    if (ownerUid != 0 && gfx && light->sourceOwnerUid == ownerUid) {
        for (gX_U32 i = 0; i < gfx->models.amount; i++) {
            if (!gfx->models.meta[i].USED) continue;
            gX_RendererGFX_Model *model = (gX_RendererGFX_Model *)
                gX_Heap_SeekPtr_Index(&gfx->models, i);
            if (model && model->uid == ownerUid && model->glbData
                && gfx_light_model_attached(gfx, model, light)) {
                ownerValid = 1;
                break;
            }
        }
    }
    if (ownerValid) {
        gfx_light_set_source_mask(gfx, light, 0);
        light->ownerUid = ownerUid;
    } else {
        gfx_light_set_source_mask(gfx, light, 1);
        light->ownerUid = 0;
    }
}
#endif

//opencode: dynamic scene management via heap
gX_I32 gX_RendererGFX_Light_Add(gX_RendererGFX *gfx) {
    gX_RendererGFX_Light *light = gX_Heap_Add_FirstEmpty_NoPtr(&gfx->lights);
    if (!light) return -1;
    gX_RendererGFX_Light_Init(light);
    //opencode: return index by computing offset within heap block
    return (gX_I32)((gX_U8*)light - (gX_U8*)gfx->lights.data) / (gX_I32)sizeof(gX_RendererGFX_Light);
}

//opencode: point-shadow storage is shared and owned by gfx->common; removing
//   one light only drops its borrowed references.
static gX_I0 gX_DetachShadowResources(gX_RendererGFX_Light *light) {
    light->shadowFboID = 0;
    light->shadowDepth = (gX_Texture){0};
}

gX_I32 gX_RendererGFX_Light_Remove(gX_RendererGFX *gfx, gX_U32 index) {
    if (index >= gfx->lights.amount) return -1;
    gX_RendererGFX_Light *light = gX_Heap_SeekPtr_Index(&gfx->lights, index);
    if (light) gX_DetachShadowResources(light);
    gX_Heap_Remove_Index_NoPtr(&gfx->lights, index);
    return 0;
}

gX_I32 gX_RendererGFX_Light_RemoveAll(gX_RendererGFX *gfx) {
    GX_HEAP_FOREACH(gfx->lights, gX_RendererGFX_Light, light) {
        gX_DetachShadowResources(light);
    }
    GX_HEAP_REMOVE_ALL(gfx->lights);
    return 0;
}

//ai: cluster only decorative point lights. Shadow casters and cookie owners
//    keep their authored slot because the shader shadow/cookie arrays are
//    indexed by that slot.
#define GX_LED_CLUSTER_CORE_LEVEL 0.25f
#define GX_LED_CLUSTER_DISTANCE_FRACTION 0.35f
#define GX_LED_CLUSTER_CHROMA_DISTANCE 0.18f
#define GX_LED_CLUSTER_RADIUS_RATIO 2.0f
#define GX_LED_CLUSTER_EXTENT_MAX 12.0f
#define GX_LED_CLUSTER_EXTENT_FRACTION 0.75f

static gX_I0 gx_led_shade_copy(gX_RendererGFX_ShadeLight *dst,
    const gX_RendererGFX_Light *src)
{
    memset(dst, 0, sizeof(*dst));
    dst->type = src->type;
    dst->fov = src->fov;
    dst->pos = src->pos;
    dst->dir = src->dir;
    dst->brightness = src->brightness;
    dst->color = src->color;
    dst->attenConst = src->attenConst;
    dst->attenLinear = src->attenLinear;
    dst->attenQuad = src->attenQuad;
    dst->diffuseFactor = src->diffuseFactor;
    dst->specularFactor = src->specularFactor;
    dst->sun = src->sun;
    dst->castShadows = src->castShadows;
    dst->cookieEnabled = src->cookieEnabled;
    dst->hasShadowDepth = src->castShadows && src->shadowDepth.id > 0;
    dst->shadowRange = src->shadowRange;
    dst->shadowFar = src->shadowFar;
    dst->memberCount = 1;
}

//ai: radius where attenuation falls to a quarter of its peak. The culling
//    radius uses a much lower epsilon; clustering needs a perceptual core.
static gX_F32 gx_led_core_radius(const gX_RendererGFX_Light *light)
{
    gX_F32 constant = light->attenConst > 1e-6f ? light->attenConst : 1e-6f;
    gX_F32 linear = light->attenLinear > 0.0f ? light->attenLinear : 0.0f;
    gX_F32 quad = light->attenQuad > 0.0f ? light->attenQuad : 0.0f;
    gX_F32 target = constant * (1.0f / GX_LED_CLUSTER_CORE_LEVEL - 1.0f);
    if (quad > 1e-8f) {
        gX_F32 disc = linear * linear + 4.0f * quad * target;
        if (disc < 0.0f) return 0.0f;
        return (-linear + sqrtf(disc)) / (2.0f * quad);
    }
    if (linear > 1e-8f) return target / linear;
    return 0.0f;
}

static gX_F32v3 gx_led_chroma(gX_Color color)
{
    gX_F32 red = (gX_F32)color.r / 255.0f;
    gX_F32 green = (gX_F32)color.g / 255.0f;
    gX_F32 blue = (gX_F32)color.b / 255.0f;
    gX_F32 maximum = fmaxf(red, fmaxf(green, blue));
    if (maximum <= 1e-6f) return (gX_F32v3){0.0f, 0.0f, 0.0f};
    return (gX_F32v3){red / maximum, green / maximum, blue / maximum};
}

static gX_F32 gx_led_chroma_distance(gX_F32v3 first, gX_F32v3 second)
{
    gX_F32 red = first.x - second.x;
    gX_F32 green = first.y - second.y;
    gX_F32 blue = first.z - second.z;
    return sqrtf(red * red + green * green + blue * blue) / 1.7320508f;
}

static gX_I1 gx_led_cluster_eligible(const gX_RendererGFX_Light *light)
{
    if (!light || light->sun || light->type != 1) return 0;
    if (light->castShadows || light->cookieEnabled) return 0;
    if (!(light->brightness > 0.0f)) return 0;
    gX_F32v3 chroma = gx_led_chroma(light->color);
    if (chroma.x <= 0.0f && chroma.y <= 0.0f && chroma.z <= 0.0f)
        return 0;
    return gx_led_core_radius(light) >= 0.05f;
}

static gX_F32 gx_led_group_extent(const gX_RendererGFX_Light *base,
    const gX_I32 *members, gX_I32 count)
{
    gX_F32 extent = 0.0f;
    for (gX_I32 first = 0; first < count; first++) {
        for (gX_I32 second = first + 1; second < count; second++) {
            gX_F32 x = base[members[first]].pos.x - base[members[second]].pos.x;
            gX_F32 y = base[members[first]].pos.y - base[members[second]].pos.y;
            gX_F32 z = base[members[first]].pos.z - base[members[second]].pos.z;
            gX_F32 distance = sqrtf(x * x + y * y + z * z);
            if (distance > extent) extent = distance;
        }
    }
    return extent;
}

//ai: build the transient shading list. Clusters occupy the lowest member
//    slot; shadow/cookie lights and ineligible lights are copied verbatim so
//    every per-slot shadow array keeps its authored index.
gX_I0 gX_RendererGFX_LightShading_Build(gX_RendererGFX *gfx)
{
    if (!gfx) return;
    gX_RendererGFX_ShadeLights *shade = &gfx->shadeLights;
    memset(shade, 0, sizeof(*shade));
    gX_RendererGFX_Light *authored = (gX_RendererGFX_Light *)gfx->lights.data;
    if (!authored || !gfx->lights.meta) return;

    gX_I32 assigned[GX_GFX_MAX_SHADE_LIGHTS];
    memset(assigned, 0, sizeof(assigned));
    gX_U32 authoredUsed = 0;
    gX_U32 limit = gfx->lights.amount;
    if (limit > GX_GFX_MAX_SHADE_LIGHTS) limit = GX_GFX_MAX_SHADE_LIGHTS;
    for (gX_U32 slot = 0; slot < limit; slot++) {
        if (gfx->lights.meta[slot].USED) authoredUsed++;
    }

    if (gfx->state.ENABLE_LED_CLUSTER) {
        for (gX_U32 seed = 0; seed < limit; seed++) {
            if (!gfx->lights.meta[seed].USED || assigned[seed]
                || !gx_led_cluster_eligible(&authored[seed])) continue;

            gX_I32 members[GX_GFX_MAX_SHADE_LIGHTS];
            gX_I32 count = 1;
            members[0] = (gX_I32)seed;
            assigned[seed] = 1;

            gX_F32 totalBrightness = authored[seed].brightness;
            gX_F32 centroidX = authored[seed].pos.x;
            gX_F32 centroidY = authored[seed].pos.y;
            gX_F32 centroidZ = authored[seed].pos.z;
            gX_F32v3 chroma = gx_led_chroma(authored[seed].color);
            gX_F32v3 chromaSum = (gX_F32v3){
                chroma.x * totalBrightness,
                chroma.y * totalBrightness,
                chroma.z * totalBrightness};
            gX_F32 diffuseSum = authored[seed].diffuseFactor * totalBrightness;
            gX_F32 specularSum = authored[seed].specularFactor * totalBrightness;
            gX_F32 maximumRadius = gx_led_core_radius(&authored[seed]);

            for (;;) {
                if (count >= GX_GFX_MAX_SHADE_LIGHTS) break;
                gX_F32v3 clusterChroma = {
                    chromaSum.x / totalBrightness,
                    chromaSum.y / totalBrightness,
                    chromaSum.z / totalBrightness};
                gX_I32 best = -1;
                gX_F32 bestDistance = 1e30f;
                for (gX_U32 candidate = 0; candidate < limit; candidate++) {
                    if (candidate == seed || assigned[candidate]
                        || !gfx->lights.meta[candidate].USED
                        || !gx_led_cluster_eligible(&authored[candidate]))
                        continue;
                    gX_F32 candidateRadius =
                        gx_led_core_radius(&authored[candidate]);
                    gX_F32 radiusRatio = maximumRadius / candidateRadius;
                    if (radiusRatio > GX_LED_CLUSTER_RADIUS_RATIO
                        || 1.0f / radiusRatio > GX_LED_CLUSTER_RADIUS_RATIO)
                        continue;
                    if (gx_led_chroma_distance(clusterChroma,
                            gx_led_chroma(authored[candidate].color))
                        > GX_LED_CLUSTER_CHROMA_DISTANCE)
                        continue;
                    gX_F32 x = authored[candidate].pos.x - centroidX;
                    gX_F32 y = authored[candidate].pos.y - centroidY;
                    gX_F32 z = authored[candidate].pos.z - centroidZ;
                    gX_F32 distance = sqrtf(x * x + y * y + z * z);
                    if (distance > GX_LED_CLUSTER_DISTANCE_FRACTION
                        * fminf(maximumRadius, candidateRadius))
                        continue;
                    gX_I32 test[GX_GFX_MAX_SHADE_LIGHTS];
                    for (gX_I32 index = 0; index < count; index++)
                        test[index] = members[index];
                    test[count] = (gX_I32)candidate;
                    gX_F32 extent = gx_led_group_extent(authored, test,
                        count + 1);
                    gX_F32 extentLimit = fminf(GX_LED_CLUSTER_EXTENT_MAX,
                        GX_LED_CLUSTER_EXTENT_FRACTION
                        * fmaxf(maximumRadius, candidateRadius));
                    if (extent > extentLimit) continue;
                    if (distance < bestDistance) {
                        bestDistance = distance;
                        best = (gX_I32)candidate;
                    }
                }
                if (best < 0) break;

                gX_F32 candidateBrightness = authored[best].brightness;
                gX_F32 newTotal = totalBrightness + candidateBrightness;
                centroidX = (centroidX * totalBrightness
                    + authored[best].pos.x * candidateBrightness) / newTotal;
                centroidY = (centroidY * totalBrightness
                    + authored[best].pos.y * candidateBrightness) / newTotal;
                centroidZ = (centroidZ * totalBrightness
                    + authored[best].pos.z * candidateBrightness) / newTotal;
                chroma = gx_led_chroma(authored[best].color);
                chromaSum.x += chroma.x * candidateBrightness;
                chromaSum.y += chroma.y * candidateBrightness;
                chromaSum.z += chroma.z * candidateBrightness;
                diffuseSum += authored[best].diffuseFactor
                    * candidateBrightness;
                specularSum += authored[best].specularFactor
                    * candidateBrightness;
                maximumRadius = fmaxf(maximumRadius,
                    gx_led_core_radius(&authored[best]));
                totalBrightness = newTotal;
                members[count++] = best;
                assigned[best] = 1;
            }

            if (count >= 2) {
                gX_F32 maximum = fmaxf(chromaSum.x,
                    fmaxf(chromaSum.y, chromaSum.z));
                gX_RendererGFX_ShadeLight *cluster = &shade->lights[seed];
                cluster->type = 1;
                cluster->pos = (gX_F32v3){centroidX, centroidY, centroidZ};
                cluster->brightness = maximum;
                cluster->color = (gX_Color){
                    (gX_U8)roundf(chromaSum.x / maximum * 255.0f),
                    (gX_U8)roundf(chromaSum.y / maximum * 255.0f),
                    (gX_U8)roundf(chromaSum.z / maximum * 255.0f),
                    255};
                cluster->diffuseFactor = diffuseSum / totalBrightness;
                cluster->specularFactor = specularSum / totalBrightness;
                cluster->memberCount = count;
                for (gX_I32 index = 0; index < count; index++) {
                    gX_I32 member = members[index];
                    if (gx_led_core_radius(&authored[member])
                        >= maximumRadius - 1e-5f) {
                        cluster->attenConst = authored[member].attenConst;
                        cluster->attenLinear = authored[member].attenLinear;
                        cluster->attenQuad = authored[member].attenQuad;
                        break;
                    }
                }
                shade->used[seed] = 1;
                if (seed + 1 > shade->span) shade->span = seed + 1;
                shade->clusterCount++;
                shade->mergedMembers += (gX_U32)count;
                continue;
            }
            gx_led_shade_copy(&shade->lights[seed], &authored[seed]);
            shade->used[seed] = 1;
            if (seed + 1 > shade->span) shade->span = seed + 1;
        }
    }

    for (gX_U32 slot = 0; slot < limit; slot++) {
        if (!gfx->lights.meta[slot].USED || assigned[slot]
            || shade->used[slot]) continue;
        gx_led_shade_copy(&shade->lights[slot], &authored[slot]);
        shade->used[slot] = 1;
        if (slot + 1 > shade->span) shade->span = slot + 1;
    }

    const gX_I8 *trace = getenv("GX_LED_CLUSTER_TRACE");
    if (trace && trace[0] && trace[0] != '0') {
        gX_U32 shading = 0;
        for (gX_U32 slot = 0; slot < shade->span; slot++)
            if (shade->used[slot]) shading++;
        gX_U32 signature = gfx->state.ENABLE_LED_CLUSTER ? 1u : 0u;
        signature = signature * 33u + authoredUsed;
        signature = signature * 33u + shading;
        signature = signature * 33u + shade->clusterCount;
        signature = signature * 33u + shade->mergedMembers;
        signature = signature * 33u + shade->span;
        static gX_U32 tracedSignature = 0xFFFFFFFFu;
        if (signature != tracedSignature) {
            tracedSignature = signature;
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "LED_CLUSTER: enabled=%d authored=%u shading=%u clusters=%u "
                "merged=%u span=%u",
                gfx->state.ENABLE_LED_CLUSTER ? 1 : 0, authoredUsed, shading,
                shade->clusterCount, shade->mergedMembers, shade->span);
        }
    }
}

//opencode: set a spot light's cookie from a texture path — stores the path and
//   marks the cookie atlas dirty so the next lights upload rebuilds it.
gX_I0 gX_RendererGFX_Light_SetCookie(gX_RendererGFX *gfx, gX_RendererGFX_Light *light, const gX_I8 *path) {
    if (!light || !path) return;
    strncpy(light->cookiePath, path, sizeof(light->cookiePath) - 1);
    light->cookiePath[sizeof(light->cookiePath) - 1] = '\0';
    light->cookieEnabled = true;
    if (gfx) gfx->common.cookieAtlasDirty = true;
}
