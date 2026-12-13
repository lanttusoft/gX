/**********************************************************************************************
*
*   [gX: src/renderer/gfx/mirror.c]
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


//opencode: two-mirror temporal feedback — bounded ping-pong regress.
//   Recursion budget is 1 stored bounce per mirror; regress depth grows
//   with settled frames and is energy-capped every commit. Validity is
//   frame-global and conservative (camera VP, size, exposure); per-pixel
//   velocity masking is deferred. Plane 0 reuses the legacy planar RT.
#include <string.h>
#include <stdlib.h>
#include <math.h>

#include "../gfx.h"
#include "boilerplate.h"
#include "mirror.h"
#include "fullscreen_pass.h"
#include "../renderer.h"

#include "../../wrappers/wrappers.h"

#include "../../main.h"
#include "../../camera.h"

#include "../../common/log.h"
#include "../../common/macros.h"
#include "../../common/profiler.h"
#include "../../common/utils/shader.h"

#include "../../rhi/rhi.h"
#include "../../rhi/rhi_state.h"

#include "../../gxmath/matrix.h"
#include "../../gxmath/gxmath.h"

//opencode: editor-driven pair — two loaded planar models tagged Plane A/B.
gX_I1 gX_RendererGFX_Mirror_Active(gX_RendererGFX *gfx)
{
    if (!gfx) return 0;
    if (!gfx->mirror.freshB.wrapper.loadingState.loaded) return 0;
    if (!gfx->mirror.histA.wrapper.loadingState.loaded) return 0;
    if (!gfx->mirror.histB.wrapper.loadingState.loaded) return 0;
    if (!gfx->mirror.feedbackShader.loaded) return 0;
    gX_I1 tagA = 0;
    gX_I1 tagB = 0;
    GX_HEAP_FOREACH(gfx->models, gX_RendererGFX_Model, model) {
        if (!model->loaded || !model->params.planarReflection) continue;
        if (model->params.mirrorPair == 1) tagA = 1;
        else if (model->params.mirrorPair == 2) tagB = 1;
        if (tagA && tagB) return 1;
    }
    return 0;
}

//ai: GX-I201 — forward consumers need a complete current pair, not merely
//    loaded targets. A skipped half-res B side, duplicate tag, one-side write
//    failure or odd resize must fail closed instead of sampling retained color.
gX_I1 gX_RendererGFX_Mirror_Current(gX_RendererGFX *gfx)
{
    if (!gX_RendererGFX_Mirror_Active(gfx)) return 0;
    gX_RendererGFX_Mirror *mirror = &gfx->mirror;
    if (!mirror->freshValidA || !mirror->freshValidB) return 0;
    if (mirror->lastFrame != maindata.frameCount) return 0;
    if (mirror->renderingPlane >= 0) return 0;
    if (!gfx->reflection.planar.wrapper.loadingState.loaded) return 0;
    if (!mirror->freshB.wrapper.loadingState.loaded) return 0;
    gX_U32 width = (gX_U32)maindata.renderWidth;
    gX_U32 height = (gX_U32)maindata.renderHeight;
    gX_RenderTexture *planeA = &gfx->reflection.planar.wrapper.rt;
    gX_RenderTexture *planeB = &mirror->freshB.wrapper.rt;
    if (planeA->texture.id == 0 || planeB->texture.id == 0) return 0;
    if ((gX_U64)planeA->texture.width * height
        != (gX_U64)planeA->texture.height * width) return 0;
    if ((gX_U64)planeB->texture.width * height
        != (gX_U64)planeB->texture.height * width) return 0;
    return 1;
}

//ai: GX-I202 — a scene/preset replacement is a history discontinuity even
//    when the camera and plane tuple are byte-identical. Invalidate the VP/
//    size/exposure tuple too so the diagnostic history-legacy control cannot
//    carry the old scene across the boundary.
gX_I0 gX_RendererGFX_Mirror_Invalidate(gX_RendererGFX *gfx)
{
    if (!gfx) return;
    memset(&gfx->mirror.lastVP, 0, sizeof(gfx->mirror.lastVP));
    gfx->mirror.lastWidth = 0;
    gfx->mirror.lastHeight = 0;
    gfx->mirror.lastExposure = -1.0f;
    gfx->mirror.lastPairValid = 0;
    gfx->mirror.historyValid = 0;
    gfx->mirror.lastFrame = 0;
    gfx->mirror.freshValidA = 0;
    gfx->mirror.freshValidB = 0;
    gfx->mirror.renderingPlane = -1;
}

//opencode: validity gate — exact compare is deterministic under fixed
//   cameras and trips on any drift, resize, or exposure change.
gX_I0 gX_RendererGFX_Mirror_BeginFrame(gX_RendererGFX *gfx,
    const gX_F32v3 *normals, const gX_F32 *dists, gX_I32 count)
{
    gX_RendererGFX_Mirror *mirror = &gfx->mirror;
    mirror->freshValidA = 0;
    mirror->freshValidB = 0;
    if (!gX_RendererGFX_Mirror_Active(gfx))
    {
        //ai: pair deactivation is a discontinuity; keep lastFrame so the
        //    next activation sees the gap and cannot reuse stale history.
        mirror->lastPairValid = 0;
        mirror->renderingPlane = -1;
        return;
    }
    const gX_I8 *energyHook = getenv("GX_MIRROR_ENERGY");
    gX_F32 energy = energyHook ? (gX_F32)atof((const char *)energyHook) : 0.90f;
    if (energy < 0.0f) energy = 0.0f;
    if (energy > 1.0f) energy = 1.0f;
    mirror->energy = energy;
    gX_Matrix view = camera.renderView;
    gX_F32 aspect = (gX_F32)maindata.renderWidth / (gX_F32)maindata.renderHeight;
    gX_Matrix proj = gX_Matrix_Perspective(camera.render3D.fovy * gX_DEG2RAD, aspect, camera.frustum.near, camera.frustum.far);
    gX_Matrix vp = gX_Matrix_Multiply(view, proj);
    gX_I1 cameraSame = 1;
    // cppcheck-suppress objectIndex
    const gX_F32 *have = &vp.m0;
    const gX_F32 *last = &mirror->lastVP.m0;
    for (gX_I32 i = 0; i < 16; i++)
    {
        // cppcheck-suppress objectIndex
        if (have[i] != last[i]) { cameraSame = 0; break; }
    }
    if (mirror->lastWidth != (gX_I32)maindata.renderWidth) cameraSame = 0;
    if (mirror->lastHeight != (gX_I32)maindata.renderHeight) cameraSame = 0;
    if (mirror->lastExposure != gfx->state.exposure) cameraSame = 0;
    //ai: GX-I176 C02 — a tagged slab can move or rotate while camera, size
    //    and exposure stay fixed. Each side owns its plane identity; any
    //    change invalidates both histories because each view samples the
    //    other side's previous color.
    gX_I1 pairValid = count == 2 && normals != NULL && dists != NULL;
    gX_I1 planeSame = pairValid && mirror->lastPairValid;
    if (planeSame)
    {
        for (gX_I32 side = 0; side < 2; side++)
        {
            gX_F32v3 previous = side == 0 ? mirror->lastNormalA
                : mirror->lastNormalB;
            gX_F32 previousDist = side == 0 ? mirror->lastDistA
                : mirror->lastDistB;
            if (fabsf(normals[side].x - previous.x) > 0.0001f
                || fabsf(normals[side].y - previous.y) > 0.0001f
                || fabsf(normals[side].z - previous.z) > 0.0001f
                || fabsf(dists[side] - previousDist) > 0.0001f)
            {
                planeSame = 0;
                break;
            }
        }
    }
    gX_I1 continuity = mirror->lastFrame != 0
        && maindata.frameCount == mirror->lastFrame + 1;
    const gX_I8 *historyLegacyHook = getenv(
        "GX_T_MIRROR_PAIR_HISTORY_LEGACY");
    gX_I1 historyLegacy = historyLegacyHook && historyLegacyHook[0] == '1';
    gX_I1 same = historyLegacy ? cameraSame
        : (cameraSame && pairValid && planeSame && continuity);
    mirror->lastVP = vp;
    mirror->lastWidth = (gX_I32)maindata.renderWidth;
    mirror->lastHeight = (gX_I32)maindata.renderHeight;
    mirror->lastExposure = gfx->state.exposure;
    if (pairValid)
    {
        mirror->lastNormalA = normals[0];
        mirror->lastNormalB = normals[1];
        mirror->lastDistA = dists[0];
        mirror->lastDistB = dists[1];
    }
    mirror->lastPairValid = pairValid;
    if (!same)
    {
        gX_Drawing_BeginTexture(mirror->histA.wrapper.rt);
            gX_Drawing_ClearBG((gX_Color){0, 0, 0, 255});
        gX_Drawing_EndTexture();
        gX_Drawing_BeginTexture(mirror->histB.wrapper.rt);
            gX_Drawing_ClearBG((gX_Color){0, 0, 0, 255});
        gX_Drawing_EndTexture();
        if (!cameraSame)
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "MIRROR: history cleared (camera/size/exposure change) frame=%llu",
                (unsigned long long)maindata.frameCount);
        else
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "MIRROR: history cleared (plane/continuity change) frame=%llu",
                (unsigned long long)maindata.frameCount);
    }
    mirror->historyValid = same;
    mirror->renderingPlane = -1;
    return;
}

gX_RenderTexture *gX_RendererGFX_Mirror_PlaneTarget(gX_RendererGFX *gfx, gX_I32 plane)
{
    if (plane == 1) return &gfx->mirror.freshB.wrapper.rt;
    return &gfx->reflection.planar.wrapper.rt;
}

//opencode: plane 0 keeps the legacy planar RT out of this module — the
//   caller (draw.c) owns it for oracle parity. Only plane 1+ live here.
gX_I0 gX_RendererGFX_Mirror_StoreMvp(gX_RendererGFX *gfx, gX_I32 plane, const gX_Matrix *mvp)
{
    if (plane == 1) gfx->mirror.mvpB = *mvp;
    else gfx->mirror.mvpA = *mvp;
    return;
}

gX_I1 gX_RendererGFX_Mirror_IsCounterpart(gX_RendererGFX *gfx, gX_I32 mirrorPair)
{
    if (!gX_RendererGFX_Mirror_Active(gfx)) return 0;
    if (gfx->mirror.renderingPlane < 0) return 0;
    if (mirrorPair <= 0) return 0;
    if ((mirrorPair - 1) == gfx->mirror.renderingPlane) return 0;
    return 1;
}

//opencode: feedback commit — fresh bounces to history with energy decay.
//   Runs after both plane renders, inside the reflections stage.
gX_I0 gX_RendererGFX_Mirror_Commit(gX_RendererGFX *gfx)
{
    gX_RendererGFX_Mirror *mirror = &gfx->mirror;
    if (!gX_RendererGFX_Mirror_Active(gfx)) return;
    if (!mirror->freshValidA || !mirror->freshValidB)
    {
        //ai: GX-I176 C02 — one failed side makes the pair's next history
        //    sample a stale image; clear both instead of committing half.
        gX_Drawing_BeginTexture(mirror->histA.wrapper.rt);
            gX_Drawing_ClearBG((gX_Color){0, 0, 0, 255});
        gX_Drawing_EndTexture();
        gX_Drawing_BeginTexture(mirror->histB.wrapper.rt);
            gX_Drawing_ClearBG((gX_Color){0, 0, 0, 255});
        gX_Drawing_EndTexture();
        mirror->historyValid = 0;
        mirror->lastFrame = 0;
        mirror->renderingPlane = -1;
#ifndef GX_LEAN_RELEASE
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "MIRROR: history cleared (incomplete pair capture) frame=%llu",
            (unsigned long long)maindata.frameCount);
#endif
        return;
    }
    if (!mirror->locsCached)
    {
        gX_Shader feedback = mirror->feedbackShader.shader;
        mirror->histMapLoc = gX_Shader_GetLocation(feedback, "colorMap");
        mirror->energyLoc = gX_Shader_GetLocation(feedback, "energy");
        mirror->locsCached = 1;
    }
    GX_PROFILE_ZONE_BEGIN("gfx:mirror_feedback");
    gX_I1 feedbackOk = 1;
    for (gX_I32 plane = 0; plane < 2; plane++)
    {
        gX_RenderTexture *fresh = (plane == 1)
            ? &mirror->freshB.wrapper.rt : &gfx->reflection.planar.wrapper.rt;
        gX_RenderTexture *hist = (plane == 1)
            ? &mirror->histB.wrapper.rt : &mirror->histA.wrapper.rt;
        if (plane == 0 && !gfx->reflection.planar.wrapper.loadingState.loaded) continue;
        gX_Shader feedback = mirror->feedbackShader.shader;
#ifndef GX_LEAN_RELEASE
        //ai: GX-I209 P1-4 — reject one history copy to prove the pair never
        //    advances a mixed-age/unwritten side.
        {
            const gX_I8 *rejectHook =
                getenv("GX_T_MIRROR_FEEDBACK_REJECT");
            if (rejectHook && rejectHook[0]) {
                const gX_I8 *at = strchr((const char *)rejectHook, '@');
                gX_U64 frame = at ? strtoull((const char *)at + 1, NULL, 10)
                    : maindata.frameCount;
                if (maindata.frameCount == frame
                    && atoi((const char *)rejectHook) == plane)
                    gX_Drawing_RejectNextScreenQuad();
            }
        }
#endif
        gX_RendererGFX_Fullscreen_Begin(*hist, feedback);
            gX_Shader_SetValue_TextureSlot(feedback, mirror->histMapLoc,
                fresh->texture, gX_GFX_TEXUNIT_SCENE);
            gX_Shader_SetValue_Float(feedback, mirror->energyLoc, mirror->energy);
            feedbackOk = feedbackOk
                && gX_RendererGFX_Fullscreen_Draw(0, 0,
                    (gX_F32)hist->texture.width,
                    (gX_F32)hist->texture.height);
        gX_RendererGFX_Fullscreen_End();
    }
    if (!feedbackOk)
    {
        //ai: GX-I209 P1-4 — one rejected copy clears both histories; the
        //    next frame must not pass continuity on a mixed pair.
        gX_Drawing_BeginTexture(mirror->histA.wrapper.rt);
            gX_Drawing_ClearBG((gX_Color){0, 0, 0, 255});
        gX_Drawing_EndTexture();
        gX_Drawing_BeginTexture(mirror->histB.wrapper.rt);
            gX_Drawing_ClearBG((gX_Color){0, 0, 0, 255});
        gX_Drawing_EndTexture();
        mirror->historyValid = 0;
        mirror->lastFrame = 0;
        mirror->renderingPlane = -1;
#ifndef GX_LEAN_RELEASE
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "MIRROR: history cleared (feedback rejected) frame=%llu",
            (unsigned long long)maindata.frameCount);
#endif
        GX_PROFILE_ZONE_END("gfx:mirror_feedback");
        return;
    }
    //ai: GX-I176 C02 — history color now belongs to the current plane MVP.
    //    The next frame's counterpart samples this exact pair, not whatever
    //    MVP the plane happens to have after it moves.
    mirror->histMvpA = mirror->mvpA;
    mirror->histMvpB = mirror->mvpB;
    mirror->lastFrame = maindata.frameCount;
    mirror->historyValid = 1;
    mirror->renderingPlane = -1;
    GX_PROFILE_ZONE_END("gfx:mirror_feedback");
    return;
}

gX_Texture gX_RendererGFX_Mirror_FreshTex(gX_RendererGFX *gfx, gX_I32 plane)
{
    if (plane == 1) return gfx->mirror.freshB.wrapper.rt.texture;
    return gfx->reflection.planar.wrapper.rt.texture;
}

gX_Matrix gX_RendererGFX_Mirror_FreshMvp(gX_RendererGFX *gfx, gX_I32 plane)
{
    if (plane == 1) return gfx->mirror.mvpB;
    return gfx->reflection.mvp;
}

gX_Texture gX_RendererGFX_Mirror_HistTex(gX_RendererGFX *gfx, gX_I32 plane)
{
    if (plane == 1) return gfx->mirror.histB.wrapper.rt.texture;
    return gfx->mirror.histA.wrapper.rt.texture;
}

gX_Matrix gX_RendererGFX_Mirror_HistMvp(gX_RendererGFX *gfx, gX_I32 plane)
{
    if (plane == 1) return gfx->mirror.histMvpB;
    return gfx->mirror.histMvpA;
}
