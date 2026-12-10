/**********************************************************************************************
*
*   [gX: src/renderer/gfx/lensflare.c]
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


//ai: GX-I112 C2c lens flare — a declared display-domain artistic overlay. It
//   is not scene-linear light, so it runs after the one display transform and
//   never contributes to bloom, exposure, the tone curve or transfer.
#include <string.h>
#include <math.h>
#include <stdlib.h>

#include "../gfx.h"
#include "lensflare.h"
#include "display_router.h"
#include "../renderer.h"

#include "../../wrappers/wrappers.h"

#include "../../main.h"
#include "../../camera.h"

#include "../../common/log.h"
#include "../../common/utils/shader.h"
//opencode: hunt - SetValue_* prototypes (implicit decl promoted float args to double, zeroing uploads)
#include "../../common/macros.h"
#include "../../common/profiler.h"


#include "../../gxmath/matrix.h"
#include "sun_uv.h"
#include "../../rhi/rhi.h"
#include "../../rhi/rhi_state.h"
//opencode: hunt - implicit-decl sweep

//ai: normalize flare distances and fullscreen coverage against the actual composite target.
gX_I0 gX_RendererGFX_LensFlare_Draw(gX_RendererGFX *gfx)
{
    if (!gfx->state.ENABLE_LENS_FLARE) return;
    if (!gfx->lensflare.shader.loaded) {
        gX_TraceLog_GFX(gX_LOG_WARNING, "lensflare: shader not loaded");
        return;
    }
    gX_RenderTexture *tgt = gfx->common.displayFresh
        ? gfx->common.displayTarget : NULL;
    if (!tgt || tgt->id == 0 || tgt->texture.id == 0) {
        gX_TraceLog_GFX(gX_LOG_WARNING,
            "lensflare: no fresh display target");
        return;
    }
    if (gX_RendererGFX_DisplayRouter_SameImage(tgt->texture.id,
            gfx->sceneColorLDR.wrapper.rt.texture.id)) {
        static gX_I1 loggedFeedback = 0;
        if (!loggedFeedback) {
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "lensflare: skipped on unencoded LDR display target");
            loggedFeedback = 1;
        }
        return;
    }

    GX_PROFILE_ZONE_BEGIN("gfx:lensflare");

    //opencode: compute sun screen-space UV (shared helper — same projection as godray)
    gX_I1 sunBehind = false;
    gX_I1 sunOnScreen = false;
    gX_F32v2 sunUV = gX_RendererGFX_GetSunScreenUV(gfx, &sunBehind,
        &sunOnScreen);
#ifndef GX_LEAN_RELEASE
    //ai: GX-I200 — per-frame sun-depth evidence. The gate reads the probe
    //    from the captured frame, not a stale first-frame sample; the tap uses
    //    the shader's nearest texel (uv * extent), not uv * (extent - 1).
    if (getenv("GX_LENSFLARE_DEPTH_PROBE")) {
        gX_RenderTexture *depth = &gfx->bloom.hdrScene.wrapper.rt;
        gX_U32 width = depth->texture.width;
        gX_U32 height = depth->texture.height;
        if (width > 1 && height > 1) {
            gX_I32 px = (gX_I32)(sunUV.x * (gX_F32)width);
            gX_I32 py = (gX_I32)(sunUV.y * (gX_F32)height);
            gX_I32 pyFlip = (gX_I32)((1.0f - sunUV.y) * (gX_F32)height);
            if (px >= (gX_I32)width) px = (gX_I32)width - 1;
            if (py >= (gX_I32)height) py = (gX_I32)height - 1;
            if (pyFlip >= (gX_I32)height) pyFlip = (gX_I32)height - 1;
            if (px < 0) px = 0;
            if (py < 0) py = 0;
            if (pyFlip < 0) pyFlip = 0;
            gX_F32 direct = 0.0f;
            gX_F32 flipped = 0.0f;
            gX_I1 directOk = gX_RHI_ReadPixelsChecked(depth->id, 0,
                px, py, 1, 1, gX_RHI_DEPTH_COMPONENT, gX_RHI_FLOAT, &direct);
            gX_I1 flipOk = gX_RHI_ReadPixelsChecked(depth->id, 0,
                px, pyFlip, 1, 1, gX_RHI_DEPTH_COMPONENT, gX_RHI_FLOAT, &flipped);
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "LENSFLARE_DEPTH_PROBE: uv=(%.3f,%.3f) direct=%d,%d "
                "d=%.6f ok=%d flipped=%d,%d d=%.6f ok=%d",
                sunUV.x, sunUV.y, px, py, (double)direct, directOk,
                px, pyFlip, (double)flipped, flipOk);
            static gX_I1 gridProbed = 0;
            if (!gridProbed) {
                const gX_F32 sampleUv[7][2] = {
                    {0.10f, 0.10f}, {0.50f, 0.10f}, {0.90f, 0.10f},
                    {0.50f, 0.50f}, {0.50f, 0.90f},
                    {0.10f, 0.50f}, {0.90f, 0.50f}};
                for (gX_I32 sample = 0; sample < 7; sample++) {
                    gX_I32 sx = (gX_I32)(sampleUv[sample][0] * (gX_F32)width);
                    gX_I32 sy = (gX_I32)(sampleUv[sample][1] * (gX_F32)height);
                    gX_I32 sfy = (gX_I32)((1.0f - sampleUv[sample][1])
                        * (gX_F32)height);
                    if (sx >= (gX_I32)width) sx = (gX_I32)width - 1;
                    if (sy >= (gX_I32)height) sy = (gX_I32)height - 1;
                    if (sfy >= (gX_I32)height) sfy = (gX_I32)height - 1;
                    gX_F32 sd = 0.0f, sfd = 0.0f;
                    gX_I1 sok = gX_RHI_ReadPixelsChecked(depth->id, 0,
                        sx, sy, 1, 1, gX_RHI_DEPTH_COMPONENT, gX_RHI_FLOAT, &sd);
                    gX_I1 sfok = gX_RHI_ReadPixelsChecked(depth->id, 0,
                        sx, sfy, 1, 1, gX_RHI_DEPTH_COMPONENT, gX_RHI_FLOAT, &sfd);
                    gX_TraceLog_GFX(gX_LOG_NOTICE,
                        "LENSFLARE_DEPTH_GRID: uv=(%.2f,%.2f) d=%.6f ok=%d "
                        "flip=%.6f ok=%d",
                        sampleUv[sample][0], sampleUv[sample][1],
                        (double)sd, sok, (double)sfd, sfok);
                }
                gridProbed = 1;
            }
        }
    }
#endif

    const gX_I8 *sunTrace = getenv("GX_LENSFLARE_TRACE");
    if (sunTrace && sunTrace[0])
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "LENSFLARE_SUN raw=(%.3f,%.3f) onscreen=%d behind=%d",
            sunUV.x, sunUV.y, (gX_I32)sunOnScreen, (gX_I32)sunBehind);
    {
        static gX_I1 logged = false;
        if (!logged) {
            gX_TraceLog_GFX(gX_LOG_NOTICE, "lensflare: domain=display target=%u sunUV=(%.3f,%.3f) onscreen=%d intensity=%.2f dispersal=%.2f hdrSceneDepth=%d bloomScene=%d",
                tgt->texture.id, sunUV.x, sunUV.y, (gX_I32)sunOnScreen,
                gfx->lensflare.intensity, gfx->lensflare.dispersal,
                gfx->bloom.hdrScene.wrapper.loadingState.loaded,
                gfx->bloom.scene.wrapper.loadingState.loaded);
            logged = true;
        }
    }
    //ai: GX-I136 — an offscreen sun is not a lens flare source. Only god rays
    //    keep the clamped edge-shaft policy.
    if (sunBehind || !sunOnScreen) {
        if (sunTrace && sunTrace[0])
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "LENSFLARE_CULL raw=(%.3f,%.3f) onscreen=%d behind=%d",
                sunUV.x, sunUV.y, (gX_I32)sunOnScreen, (gX_I32)sunBehind);
        GX_PROFILE_ZONE_END("gfx:lensflare");
        return;
    }

    //ai: display-domain overlay — additive blend onto the transformed image,
    //    sourced from the separate LDR sky seed for occlusion/brightness.
    gX_Drawing_BeginTexture(*tgt);
        gX_I1 prevBlendFlare = gX_RHI_IsEnabled(gX_RHI_BLEND);
        gX_I32 prevBlendSrc, prevBlendDst, prevBlendEq;
        gX_RHI_GetIntegerv(gX_RHI_BLEND_SRC_RGB, &prevBlendSrc);
        gX_RHI_GetIntegerv(gX_RHI_BLEND_DST_RGB, &prevBlendDst);
        gX_RHI_GetIntegerv(gX_RHI_BLEND_EQUATION_RGB, &prevBlendEq);
        gX_RHI_Enable(gX_RHI_BLEND);
        gX_RHI_Blend_Func_Separate(gX_RHI_ONE, gX_RHI_ONE, gX_RHI_ONE, gX_RHI_ONE);
        gX_Shader sha = gfx->lensflare.shader.shader;
        gX_Drawing_BeginShader(sha);
        //opencode: bind uniforms AFTER BeginShader
        gX_Shader_SetValue_TextureSlot(sha, gfx->lensflare.sceneColorLoc,
            gfx->sceneColorLDR.wrapper.rt.texture, gX_GFX_TEXUNIT_SCENE);
        gX_Shader_SetValue_TextureSlot(sha, gfx->lensflare.sceneDepthLoc,
            gfx->bloom.hdrScene.wrapper.rt.depth, gX_GFX_TEXUNIT_DEPTH);
        gX_Shader_SetValue_V2(sha, gfx->lensflare.sunScreenPosLoc, sunUV);
        gX_Shader_SetValue_Float(sha, gfx->lensflare.intensityLoc, gfx->lensflare.intensity);
        gX_Shader_SetValue_Float(sha, gfx->lensflare.dispersalLoc, gfx->lensflare.dispersal);
        gX_Shader_SetValue_V2(sha, gfx->lensflare.resolutionLoc,
            (gX_F32v2){(gX_F32)tgt->texture.width, (gX_F32)tgt->texture.height});
            gX_Drawing_DrawScreenQuad(0, 0, (gX_F32)tgt->texture.width, (gX_F32)tgt->texture.height);
        gX_Drawing_EndShader();
        gX_RHI_Blend_Equation((gX_U32)prevBlendEq);
        gX_RHI_Blend_Func_Separate((gX_U32)prevBlendSrc, (gX_U32)prevBlendDst, (gX_U32)prevBlendSrc, (gX_U32)prevBlendDst);
        if (!prevBlendFlare) gX_RHI_Disable(gX_RHI_BLEND);
    gX_Drawing_EndTexture();

    GX_PROFILE_ZONE_END("gfx:lensflare");
}

gX_I0 gX_RendererGFX_LensFlare_CacheLocs(gX_RendererGFX *gfx)
{
    if (gfx->lensflare.locsCached && !gfx->lensflare.shader.locsStale) return;
    if (!gfx->lensflare.shader.loaded) return;

    gX_Shader sha = gfx->lensflare.shader.shader;
    gfx->lensflare.sceneColorLoc  = gX_Shader_GetLocation(sha, "sceneColor");
    gfx->lensflare.sceneDepthLoc  = gX_Shader_GetLocation(sha, "sceneDepth");
    gfx->lensflare.sunScreenPosLoc = gX_Shader_GetLocation(sha, "sunScreenPos");
    gfx->lensflare.intensityLoc   = gX_Shader_GetLocation(sha, "intensity");
    gfx->lensflare.dispersalLoc   = gX_Shader_GetLocation(sha, "dispersal");
    gfx->lensflare.resolutionLoc  = gX_Shader_GetLocation(sha, "resolution");

    gfx->lensflare.locsCached = true;
    gfx->lensflare.shader.locsStale = false;
}
