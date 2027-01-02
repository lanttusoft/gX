/**********************************************************************************************
*
*   [gX: src/renderer/gfx/fog_volume.c]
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


//opencode: volumetric fog — screen-space ray-march through height-based density
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

#include "../gfx.h"
#include "draw.h"
#include "features.h"
#include "fog_volume.h"
#include "../renderer.h"

#include "../../wrappers/wrappers.h"

#include "../../main.h"
#include "../../camera.h"

#include "../../common/log.h"
#include "../../common/macros.h"
#include "../../common/profiler.h"


#include "../../gxmath/matrix.h"
#include "../../gxmath/constants.h"
#include "../../rhi/rhi.h"
#include "../../rhi/rhi_state.h"
#include "../../rhi/rhi_tex.h"
#include "../../rhi/rhi_fbo.h"
#include "../../rhi/batch.h"
//opencode: hunt - implicit-decl sweep
//opencode: hunt - implicit-decl sweep
#include "../../rhi/renderdoc_hook.h"
#include "../../rhi/rhi_gl.h"

//ai: P1-6 — one-shot second-view rejection probe for the LUT producer.
#ifndef GX_LEAN_RELEASE
static gX_I1 s_fogLutSecondViewReject = 0;
#endif
//opencode: v0.3.8 - per-frame cascade copies (extracted so the fog LUT
//   pass and the main gen share one refresh per frame)
//ai: GX-I143 — test hooks: "1" always skips, a number skips that exact frame.
static gX_I1 FogVolume_SkipFrameHook(const gX_I8 *name)
{
    const gX_I8 *value = getenv((const char *)name);
    if (!value || !value[0] || value[0] == '0') return 0;
    if (!strcmp((const char *)value, "1")) return 1;
    return (gX_U64)strtoull((const char *)value, NULL, 10)
        == maindata.frameCount;
}

//ai: GX-I143 — test hook: skip from the named frame onward.
static gX_I1 FogVolume_SkipFromHook(const gX_I8 *name)
{
    const gX_I8 *value = getenv((const char *)name);
    if (!value || !value[0] || value[0] == '0') return 0;
    return maindata.frameCount
        >= (gX_U64)strtoull((const char *)value, NULL, 10);
}

//[ai: reason="linked scene fog resolves at upload without changing the authored tint"]
static gX_I0 FogVolume_UploadColor(gX_RendererGFX *gfx)
{
    gX_Color Color = gfx->fogVolume.matchSceneFog
        ? gfx->fog.color : gfx->fogVolume.color;
    if (gfx->fogVolume.genColorLoc >= 0)
        gX_RHI_Uniform_Vec3(gfx->fogVolume.genColorLoc,
            Color.r / 255.0f,
            Color.g / 255.0f,
            Color.b / 255.0f);
}

//ai: GX-I174 — farthest distance covered by the currently admitted copy
//    prefix. The last source cascade reaches the camera far plane; a partial
//    prefix stops at the boundary before the first missing cascade.
static gX_F32 FogVolume_CsmValidFar(gX_RendererGFX *gfx)
{
    gX_I32 count = gfx->fogVolume.csmCopyCount;
    if (count <= 0) return 0.0f;
    gX_I32 sourceCascades = gfx->shadowState.sunCascades;
    //ai: P1-4 — a producer that admitted only a prefix also stops at the
    //    split before its first missing cascade; do not stretch the last
    //    admitted map to the far plane.
    gX_I32 requested = gfx->shadowState.sunRequested;
    if ((sourceCascades > 0 && count < sourceCascades)
        || (sourceCascades > 0 && requested > sourceCascades)) {
        gX_I32 splitIndex = count - 1;
        if (splitIndex >= 0 && splitIndex < 3)
            return gfx->csm.splits[splitIndex];
    }
    if (camera.frustum.far > 0.001f) return camera.frustum.far;
    return 1.0e6f;
}

gX_I0 gX_RendererGFX_FogVolume_UpdateCascadeCopies(gX_RendererGFX *gfx)
{
    gX_U64 frame = maindata.frameCount;
    if (!gX_RendererGFX_Feature_VolumeFogEnabled(gfx)) return;
    if (gfx->fogVolume.copiesFrame == frame) return;
    gfx->fogVolume.copiesFrame = frame;
    gfx->fogVolume.csmCopyCount = 0;
    gfx->fogVolume.csmCopyFrame = 0;
    gfx->fogVolume.csmCopyValidFar = 0.0f;
    if (!gX_RendererGFX_Shadow_FrameCurrent(
            gfx->shadowState.sunFrame, frame)) return;
    gfx->fogVolume.csmCopyVP[0] = gfx->shadowState.sunVP[0];
    gfx->fogVolume.csmCopyCount = 1;
    gfx->fogVolume.csmCopyFrame = (gX_U32)frame;
    gfx->fogVolume.csmCopyValidFar = FogVolume_CsmValidFar(gfx);
    gX_I32 wanted = gfx->shadowState.sunCascades;
    if (wanted > 4) wanted = 4;
    if (wanted < 2 || !gfx->csm.inited || gfx->csm.arrayTexId == 0) return;
    if (!gfx->fogVolume.copiesInited) {
        for (int ci = 0; ci < 4; ci++) {
            gX_U32 tex = gX_RHI_Tex_Gen(gX_RHI_TEXTURE_2D, "fog_csm_copy");
            gX_RHI_Tex_Storage2D(tex, gX_RHI_TEXTURE_2D, 1, gX_RHI_DEPTH_COMPONENT24,
                gX_GFX_SHADOW_MAP_SIZE, gX_GFX_SHADOW_MAP_SIZE);
            gX_RHI_Tex_Param(tex, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_MIN_FILTER, gX_RHI_NEAREST);
            gX_RHI_Tex_Param(tex, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_MAG_FILTER, gX_RHI_NEAREST);
            gX_RHI_Tex_Param(tex, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_WRAP_S, gX_RHI_CLAMP_TO_BORDER);
            gX_RHI_Tex_Param(tex, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_WRAP_T, gX_RHI_CLAMP_TO_BORDER);
            gX_F32 borderC[] = {1.0f, 1.0f, 1.0f, 1.0f};
            gX_RHI_Tex_Paramfv(tex, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_BORDER_COLOR, borderC);
            gX_U32 fbo = 0;
            gX_RHI_FBO_Gen(1, &fbo);
            gX_RHI_BindFBO(fbo);
            gX_RHI_FBO_AttachTexture(tex, gX_RHI_DEPTH_ATTACHMENT, gX_RHI_TEXTURE_2D);
            gfx->fogVolume.csmCopyTex[ci] = tex;
            gfx->fogVolume.csmCopyFbo[ci] = fbo;
        }
        gX_RHI_FBO_Gen(1, &gfx->fogVolume.csmSrcFbo);
        gfx->fogVolume.copiesInited = true;
    }
    const gX_I8 *failHook = getenv("GX_T_FOG_CSM_COPY_FAIL");
    gX_I32 failLayer = failHook && failHook[0] ? atoi((const char *)failHook) : 0;
    gX_F32 blitW = (gX_F32)gX_GFX_SHADOW_MAP_SIZE, blitH = (gX_F32)gX_GFX_SHADOW_MAP_SIZE;
    //opencode: cascade 0 lives in sun.camera.map, not csm.array layer 0.
    for (int ci = 1; ci < wanted; ci++) {
        if (failLayer > 0 && ci >= failLayer) break;
        gX_RHI_BindFBO(gfx->fogVolume.csmSrcFbo);
        while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
        //ai: GX-I133 F02 — a rejected layer attachment must truncate the
        //    prefix before the blit; completeness alone can retain the prior
        //    layer and copy it into this cascade.
        gX_I1 attachFailed = 0;
#ifndef GX_LEAN_RELEASE
        {
            const gX_I8 *attachHook =
                getenv("GX_T_FOG_CSM_ATTACH_FAIL");
            if (attachHook && attachHook[0]
                && ci == atoi((const char *)attachHook))
                attachFailed = 1;
        }
#endif
        if (!attachFailed)
            gX_RHI_FBO_AttachLayer(gfx->csm.arrayTexId,
                gX_RHI_DEPTH_ATTACHMENT, 0, ci);
        if (attachFailed || gX_RHI_GetError() != gX_RHI_NO_ERROR) {
            if (getenv("GX_T_FOG_CSM_COPY_TRACE"))
                gX_TraceLog_GFX(gX_LOG_WARNING,
                    "FOG_CSM_COPY: cascade=%d attach_failed=%d",
                    ci, (gX_I32)attachFailed);
            break;
        }
        if (!gX_RHI_FBO_IsComplete()) break;
        gX_RHI_Blit(gfx->fogVolume.csmSrcFbo, gfx->fogVolume.csmCopyFbo[ci],
            0, 0, (gX_U32)blitW, (gX_U32)blitH,
            0, 0, (gX_U32)blitW, (gX_U32)blitH,
            gX_RHI_DEPTH_BUFFER_BIT, gX_RHI_NEAREST);
        //ai: GX-I174 — publish a prefix only after a successful blit.
        if (gX_RHI_GetError() != 0) break;
        gfx->fogVolume.csmCopyVP[ci] = gfx->shadowState.sunVP[ci];
        gfx->fogVolume.csmCopyCount = ci + 1;
        gfx->fogVolume.csmCopyValidFar = FogVolume_CsmValidFar(gfx);
    }
}

//[ai: idea=GX-I247, reason="fit atlas to caps and publish only a complete initialized resource"]
//opencode: point-shadow atlas refresh — plain-2D tile copies of the point
//   array layers for shadow-casting dense lights (the fog gen program
//   cannot declare sampler2DArray — M3.1 poison — so layers are blitted
//   per frame like the CSM cascade copies above). The dense->heap walk
//   mirrors FogVolume_UploadPoints order exactly; beyond
//   GX_FOGVOL_MAX_PT_SHADOW casters the rest stay unshadowed (tile.w=0).
//   GX_T_FOGPTSHADOW=0 zeroes the tiles (clean unshadowed A/B).
//[ai: idea=GX-I366] publish per-light shadowRange for fog visibility.
static gX_I0 FogVolume_UpdatePointShadowCopies(gX_RendererGFX *gfx)
{
    gX_I32 n;
    gX_I32 slots;
    const gX_I8 *hook;
    const gX_I8 *failHook;
    gX_I32 failHeap;
    gX_I32 failFace = -1;
    gX_U32 p;
    gX_U32 tileSize;
    gX_U64 frame = maindata.frameCount;
    if (!gX_RendererGFX_Feature_VolumeFogEnabled(gfx)) return;
    hook = getenv("GX_T_FOGPTSHADOW");
    failHook = getenv("GX_T_FOG_PT_COPY_FAIL");
    failHeap = failHook && failHook[0] ? atoi((const char *)failHook) : -2;
    {
        const gX_I8 *faceHook = getenv("GX_T_FOG_PT_COPY_FACE_FAIL");
        if (faceHook && faceHook[0])
            failFace = atoi((const char *)faceHook);
        if (failFace < 0 || failFace > 5) failFace = -1;
    }
    if (hook && hook[0] == '0')
    {
        for (n = 0; n < GX_FOGVOL_MAX_POINT_LIGHTS; n++)
        {
            gfx->fogVolume.ptShadowTiles[n * 4 + 0] = 0.0f;
            gfx->fogVolume.ptShadowTiles[n * 4 + 1] = 0.0f;
            gfx->fogVolume.ptShadowTiles[n * 4 + 2] = 0.0f;
            gfx->fogVolume.ptShadowTiles[n * 4 + 3] = 0.0f;
            gfx->fogVolume.ptShadowRanges[n] = 0.0f;
            gfx->fogVolume.ptShadowHeapIdx[n] = -1;
        }
        return;
    }
    if (gfx->fogVolume.ptShadowFrame == frame) return;
    gfx->fogVolume.ptShadowFrame = frame;
    for (n = 0; n < GX_FOGVOL_MAX_POINT_LIGHTS; n++)
    {
        gfx->fogVolume.ptShadowTiles[n * 4 + 0] = 0.0f;
        gfx->fogVolume.ptShadowTiles[n * 4 + 1] = 0.0f;
        gfx->fogVolume.ptShadowTiles[n * 4 + 2] = 0.0f;
        gfx->fogVolume.ptShadowTiles[n * 4 + 3] = 0.0f;
        gfx->fogVolume.ptShadowRanges[n] = 0.0f;
        gfx->fogVolume.ptShadowHeapIdx[n] = -1;
    }
    if (!gfx->state.ENABLE_POINT_SHADOWS) return;
    if (gfx->common.pointShadowPlaceholder) return;
    if (gfx->common.pointShadowArray == 0) return;
    p = (gX_U32)gfx->common.pointShadowSize;
    if (!gfx->common.pointShadowInited || p == 0) return;
    if (!gfx->fogVolume.ptShadowInited)
    {
        static gX_I1 capacityWarned = 0;
        static gX_I1 rejectLogged = 0;
        const gX_RHI_Caps *caps = gX_RHI_GetCaps();
        gX_U32 maxTex = 0;
        gX_U32 tile;
        gX_U32 w;
        gX_U32 tex = 0;
        gX_U32 atlasFbo = 0;
        gX_U32 srcFbo = 0;
        gX_RHI_FBO prevDraw = 0;
        gX_RHI_FBO prevRead = 0;
        gX_I32 fboFailStage = 0;
        gX_I1 storageFail = 0;
        gX_I1 incompleteFail = 0;
        gX_I1 ok = 1;
        const gX_I8 *reason = NULL;
        if (caps && caps->maxTextureSize > 0)
            maxTex = (gX_U32)caps->maxTextureSize;
#ifndef GX_LEAN_RELEASE
        {
            const gX_I8 *capHook = getenv("GX_T_FOG_PT_ATLAS_MAX_TEX");
            if (capHook && capHook[0]) {
                gX_U32 value = (gX_U32)strtoul((const char *)capHook, NULL, 10);
                if (maxTex > 0 && value > 0 && value < maxTex)
                    maxTex = value;
            }
        }
        {
            static gX_I1 storageUsed = 0;
            static gX_I1 fboUsed = 0;
            static gX_I1 incompleteUsed = 0;
            const gX_I8 *h = getenv("GX_T_FOG_PT_ATLAS_STORAGE_FAIL_ONCE");
            if (!storageUsed && h && h[0] && h[0] != '0') {
                storageUsed = 1;
                storageFail = 1;
            }
            h = getenv("GX_T_FOG_PT_ATLAS_FBO_FAIL_ONCE");
            if (!fboUsed && h && h[0] && h[0] != '0') {
                fboUsed = 1;
                fboFailStage = atoi((const char *)h);
            }
            h = getenv("GX_T_FOG_PT_ATLAS_INCOMPLETE_FAIL_ONCE");
            if (!incompleteUsed && h && h[0] && h[0] != '0') {
                incompleteUsed = 1;
                incompleteFail = 1;
            }
        }
#endif
        tile = maxTex / (6u * (gX_U32)GX_FOGVOL_MAX_PT_SHADOW);
        if (tile > p) tile = p;
        if (tile == 0) {
            if (!capacityWarned) {
                capacityWarned = 1;
                gX_TraceLog_GFX(gX_LOG_WARNING,
                    "PTSHADOW: atlas init rejected reason=capacity src=%u max=%u tile=0",
                    p, maxTex);
            }
            return;
        }
        w = 6u * (gX_U32)GX_FOGVOL_MAX_PT_SHADOW * tile;
        if (storageFail) {
            ok = 0;
            reason = (const gX_I8 *)"storage";
        }
        if (ok) {
            tex = gX_RHI_Tex_Gen(gX_RHI_TEXTURE_2D, "fog_ptshadow_atlas");
            if (tex == 0) {
                ok = 0;
                reason = (const gX_I8 *)"texture";
            }
        }
        if (ok && gX_RHI_Tex_Storage2D(tex, gX_RHI_TEXTURE_2D, 1,
                gX_RHI_DEPTH_COMPONENT24, (gX_I32)w, (gX_I32)tile) != 0) {
            ok = 0;
            reason = (const gX_I8 *)"storage";
        }
        if (ok) {
            gX_RHI_Tex_Param(tex, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_MIN_FILTER, gX_RHI_NEAREST);
            gX_RHI_Tex_Param(tex, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_MAG_FILTER, gX_RHI_NEAREST);
            gX_RHI_Tex_Param(tex, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_WRAP_S, gX_RHI_CLAMP_TO_BORDER);
            gX_RHI_Tex_Param(tex, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_WRAP_T, gX_RHI_CLAMP_TO_BORDER);
            {
                gX_F32 borderC[] = {1.0f, 1.0f, 1.0f, 1.0f};
                gX_RHI_Tex_Paramfv(tex, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_BORDER_COLOR, borderC);
            }
        }
        if (ok && (fboFailStage == 1
                || gX_RHI_FBO_Gen(1, &atlasFbo) != 0 || atlasFbo == 0)) {
            ok = 0;
            reason = (const gX_I8 *)"fbo";
        }
        if (ok) {
            prevDraw = gX_RHI_GetDrawFBOResolved();
            prevRead = gX_RHI_GetReadFBOResolved();
            gX_RHI_BindFBO(atlasFbo);
            while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
            gX_RHI_FBO_AttachTexture(tex, gX_RHI_DEPTH_ATTACHMENT, gX_RHI_TEXTURE_2D);
            if (incompleteFail || !gX_RHI_FBO_IsComplete()
                || gX_RHI_GetError() != gX_RHI_NO_ERROR) {
                ok = 0;
                reason = (const gX_I8 *)"incomplete";
            }
        }
        if (ok && (fboFailStage == 2
                || gX_RHI_FBO_Gen(1, &srcFbo) != 0 || srcFbo == 0)) {
            ok = 0;
            reason = (const gX_I8 *)"fbo";
        }
        if (!ok) {
            if (atlasFbo > 0) {
                gX_RHI_BindDrawFBO(prevDraw);
                gX_RHI_BindReadFBO(prevRead);
                gX_RHI_FBO_Delete(atlasFbo);
            }
            if (srcFbo > 0) gX_RHI_FBO_Delete(srcFbo);
            if (tex > 0) gX_RHI_Tex_Delete(tex);
            gfx->fogVolume.ptShadowAtlasTex = 0;
            gfx->fogVolume.ptShadowAtlasFbo = 0;
            gfx->fogVolume.ptShadowSrcFbo = 0;
            gfx->fogVolume.ptShadowAtlasTile = 0;
            gfx->fogVolume.ptShadowInited = 0;
            if (!rejectLogged) {
                rejectLogged = 1;
                gX_TraceLog_GFX(gX_LOG_WARNING,
                    "PTSHADOW: atlas init rejected reason=%s src=%u max=%u tile=%u",
                    reason ? (const char *)reason : "?",
                    p, maxTex, tile);
            }
            return;
        }
        gfx->fogVolume.ptShadowAtlasTex = tex;
        gfx->fogVolume.ptShadowAtlasFbo = atlasFbo;
        gfx->fogVolume.ptShadowSrcFbo = srcFbo;
        gfx->fogVolume.ptShadowAtlasTile = tile;
        gfx->fogVolume.ptShadowInited = 1;
        rejectLogged = 0;
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "PTSHADOW: atlas init src=%u max=%u tile=%u size=%ux%u",
            p, maxTex, tile, w, tile);
    }
    //ai: GX-I174 — do not publish any tile into an incomplete atlas.
    gX_RHI_BindFBO(gfx->fogVolume.ptShadowAtlasFbo);
    tileSize = gfx->fogVolume.ptShadowAtlasTile;
    if (tileSize == 0) return;
    slots = 0;
    n = 0;
    if (gfx->fogVolume.enablePointLights)
    {
        gX_RendererGFX_ShadeLights *shade = &gfx->shadeLights;
        for (gX_U32 li = 0;
             li < shade->span && n < GX_FOGVOL_MAX_POINT_LIGHTS; li++)
        {
            gX_RendererGFX_ShadeLight *l;
            gX_I1 has;
            if (!shade->used[li]) continue;
            l = &shade->lights[li];
            if (l->sun || (l->type != 1 && l->type != 2)) continue;
            has = (l->castShadows && l->hasShadowDepth
                && gX_RendererGFX_Shadow_FrameCurrent(
                    gfx->shadowState.pointFrame[li], frame)
                && failHeap != (gX_I32)li && failHeap != -1
                && gX_RendererGFX_PointShadow_SlotAdmit(li)
                && li < gfx->common.pointShadowMaxLights) ? 1 : 0;
            if (has && slots < GX_FOGVOL_MAX_PT_SHADOW)
            {
                gfx->fogVolume.ptShadowTiles[n * 4 + 0] = (gX_F32)slots / (gX_F32)GX_FOGVOL_MAX_PT_SHADOW;
                gfx->fogVolume.ptShadowTiles[n * 4 + 1] = l->shadowFar;
                gfx->fogVolume.ptShadowTiles[n * 4 + 2] = (gX_F32)((gX_I32)li * 6);
                gfx->fogVolume.ptShadowTiles[n * 4 + 3] = 1.0f;
                gfx->fogVolume.ptShadowRanges[n] = l->shadowRange;
                gfx->fogVolume.ptShadowHeapIdx[n] = (gX_I32)li;
                slots++;
            }
            n++;
        }
    }
    gX_I32 published = 0;
    for (n = 0; n < GX_FOGVOL_MAX_POINT_LIGHTS; n++)
    {
        gX_I32 heap;
        gX_I32 slot;
        if (gfx->fogVolume.ptShadowTiles[n * 4 + 3] < 0.5f) continue;
        heap = gfx->fogVolume.ptShadowHeapIdx[n];
        slot = (gX_I32)(gfx->fogVolume.ptShadowTiles[n * 4 + 0]
            * (gX_F32)GX_FOGVOL_MAX_PT_SHADOW);
        gX_I1 copied = 1;
        for (gX_I32 f = 0; f < 6; f++)
        {
            if (failFace == f) { copied = 0; break; }
            gX_U32 dx = (gX_U32)(slot * 6 + f) * tileSize;
            gX_RHI_BindFBO(gfx->fogVolume.ptShadowSrcFbo);
            while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
            //ai: GX-I133 F02 — a rejected face attachment must invalidate the
            //    whole tile, not leave the prior face bound for the blit.
            gX_I1 attachFailed = 0;
#ifndef GX_LEAN_RELEASE
            {
                const gX_I8 *attachHook =
                    getenv("GX_T_FOG_PT_ATTACH_FAIL");
                if (attachHook && attachHook[0]
                    && f == atoi((const char *)attachHook))
                    attachFailed = 1;
            }
#endif
            if (!attachFailed)
                gX_RHI_FBO_AttachLayer(gfx->common.pointShadowArray,
                    gX_RHI_DEPTH_ATTACHMENT, 0, heap * 6 + f);
            if (attachFailed || gX_RHI_GetError() != gX_RHI_NO_ERROR) {
                copied = 0;
                break;
            }
            if (!gX_RHI_FBO_IsComplete()) { copied = 0; break; }
            gX_RHI_Blit(gfx->fogVolume.ptShadowSrcFbo, gfx->fogVolume.ptShadowAtlasFbo,
                0, 0, p, p, dx, 0, tileSize, tileSize,
                gX_RHI_DEPTH_BUFFER_BIT, gX_RHI_NEAREST);
            if (gX_RHI_GetError() != 0) { copied = 0; break; }
        }
        if (!copied)
        {
            //ai: GX-I174 — a failed face must not leave a partially copied
            //    tile visible; the fog falls back lit for this light.
            gfx->fogVolume.ptShadowTiles[n * 4 + 0] = 0.0f;
            gfx->fogVolume.ptShadowTiles[n * 4 + 1] = 0.0f;
            gfx->fogVolume.ptShadowTiles[n * 4 + 2] = 0.0f;
            gfx->fogVolume.ptShadowTiles[n * 4 + 3] = 0.0f;
            gfx->fogVolume.ptShadowRanges[n] = 0.0f;
            gfx->fogVolume.ptShadowHeapIdx[n] = -1;
            if (getenv("GX_T_FOG_PT_COPY_TRACE"))
                gX_TraceLog_GFX(gX_LOG_NOTICE,
                    "FOG_PT_COPY: heap=%d slot=%d face=%d failed=1",
                    heap, slot, failFace);
            continue;
        }
        published++;
        if (getenv("GX_T_FOG_PT_COPY_TRACE"))
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "FOG_PT_COPY: heap=%d slot=%d failed=0", heap, slot);
    }
    {
        static gX_I1 logged = 0;
        if (!logged && published > 0)
        {
            logged = 1;
            gX_TraceLog_GFX(gX_LOG_NOTICE, "PTSHADOW: atlas=%u tile=%u slots=%d",
                gfx->fogVolume.ptShadowAtlasTex, tileSize, published);
        }
    }
    return;
}

//ai: G25 — report admitted fog shadow sources, not requested state.
gX_I0 gX_RendererGFX_FogVolume_TraceShadowAdmission(gX_RendererGFX *gfx)
{
    static gX_U64 logged = 0;
    gX_U64 frame = maindata.frameCount;
    gX_I32 tiles = 0;
    if (!getenv("GX_T_FOG_SHADOW_TRACE") || logged == frame) return;
    logged = frame;
    for (gX_I32 n = 0; n < GX_FOGVOL_MAX_POINT_LIGHTS; n++)
        if (gfx->fogVolume.ptShadowTiles[n * 4 + 3] >= 0.5f) tiles++;
    gX_TraceLog_GFX(gX_LOG_NOTICE,
        "FOG_SHADOW: frame=%llu csm=%d source=%d requested=%d valid_far=%.1f "
        "tiles=%d tile0=(%.3f,%.1f,%.0f,%.0f) tileRange0=%.3f",
        (unsigned long long)frame, gfx->fogVolume.csmCopyCount,
        gfx->shadowState.sunCascades, gfx->csm.cascadeCount,
        (gX_F64)gfx->fogVolume.csmCopyValidFar, tiles,
        (gX_F64)gfx->fogVolume.ptShadowTiles[0],
        (gX_F64)gfx->fogVolume.ptShadowTiles[1],
        (gX_F64)gfx->fogVolume.ptShadowTiles[2],
        (gX_F64)gfx->fogVolume.ptShadowTiles[3],
        (gX_F64)gfx->fogVolume.ptShadowRanges[0]);
}

//opencode: fog inscatter shares directional sun radiance in every gen pass.
static gX_I0 FogVolume_SetSunRadiance(gX_RendererGFX *gfx)
{
    gX_RHI_Uniform_Vec3(gfx->fogVolume.genSunColorLoc,
        (gX_F32)gfx->sun.color.r / 255.0f,
        (gX_F32)gfx->sun.color.g / 255.0f,
        (gX_F32)gfx->sun.color.b / 255.0f);
    gX_RHI_Uniform_Float(gfx->fogVolume.genSunBrightnessLoc, gfx->sun.brightness);
}

//ai: G25 — bind only the cascade copies admitted for this frame's source.
static gX_I0 FogVolume_UploadShadowAdmission(gX_RendererGFX *gfx)
{
    gX_I32 count = gfx->fogVolume.csmCopyCount;
    gX_U32 smId = 0;
    if (gfx->fogVolume.csmCopyFrame != (gX_U32)maindata.frameCount) count = 0;
    if (count < 0) count = 0;
    if (count > 4) count = 4;
    if (gfx->sun.camera.map)
        smId = gfx->sun.camera.map->depth.id;
    if (smId > 0 && gfx->fogVolume.genShadowMapLoc >= 0) {
        gX_RHI_Tex_BindOnUnit(smId, gX_GFX_TEXUNIT_SHADOW);
        gX_RHI_UniformInt(gfx->fogVolume.genShadowMapLoc, gX_GFX_TEXUNIT_SHADOW);
    }
    if (gfx->fogVolume.genShadowEnableLoc >= 0)
        gX_RHI_UniformInt(gfx->fogVolume.genShadowEnableLoc, count > 0 ? 1 : 0);
    if (count <= 0) {
        gfx->fogVolume.csmCopyValidFar = 0.0f;
        if (gfx->fogVolume.genCascadeCountLoc >= 0)
            gX_RHI_UniformInt(gfx->fogVolume.genCascadeCountLoc, 0);
        if (gfx->fogVolume.genCsmValidFarLoc >= 0)
            gX_RHI_Uniform_Float(gfx->fogVolume.genCsmValidFarLoc, 0.0f);
        return;
    }
    //ai: GX-I174 — a partial cascade prefix must leave the interval beyond
    //    its last admitted split lit instead of stretching that map. The
    //    update publishes the admitted distance with the copy tuple.
    if (gfx->fogVolume.genCsmValidFarLoc >= 0)
        gX_RHI_Uniform_Float(gfx->fogVolume.genCsmValidFarLoc,
            gfx->fogVolume.csmCopyValidFar);
    if (gfx->fogVolume.genLayer0MatLoc >= 0)
        gX_RHI_UniformMatrix(gfx->fogVolume.genLayer0MatLoc, 1, 1,
            &gfx->fogVolume.csmCopyVP[0].m0);
    if (count > 1) {
        gX_RHI_Tex_BindOnUnit(gfx->fogVolume.csmCopyTex[1], gX_GFX_TEXUNIT_FOG_CSM1);
        gX_RHI_UniformInt(gfx->fogVolume.genCsmTex1Loc, gX_GFX_TEXUNIT_FOG_CSM1);
        gX_RHI_Tex_BindOnUnit(gfx->fogVolume.csmCopyTex[2], gX_GFX_TEXUNIT_FOG_CSM2);
        gX_RHI_UniformInt(gfx->fogVolume.genCsmTex2Loc, gX_GFX_TEXUNIT_FOG_CSM2);
        gX_RHI_Tex_BindOnUnit(gfx->fogVolume.csmCopyTex[3], gX_GFX_TEXUNIT_FOG_CSM3);
        gX_RHI_UniformInt(gfx->fogVolume.genCsmTex3Loc, gX_GFX_TEXUNIT_FOG_CSM3);
        gX_RHI_UniformMatrix(gfx->fogVolume.genCsmVp1Loc, 1, 1, &gfx->fogVolume.csmCopyVP[1].m0);
        gX_RHI_UniformMatrix(gfx->fogVolume.genCsmVp2Loc, 1, 1, &gfx->fogVolume.csmCopyVP[2].m0);
        gX_RHI_UniformMatrix(gfx->fogVolume.genCsmVp3Loc, 1, 1, &gfx->fogVolume.csmCopyVP[3].m0);
        gX_RHI_Uniform_Vec3(gfx->fogVolume.genCsmSplitsLoc,
            gfx->csm.splits[0], gfx->csm.splits[1], gfx->csm.splits[2]);
    }
    if (gfx->fogVolume.genCascadeCountLoc >= 0)
        gX_RHI_UniformInt(gfx->fogVolume.genCascadeCountLoc, count);
}

//opencode: item-13 - pack USED non-sun point (type 1) and spot (type 2)
//   lights for the fog march, dense heap-order up to
//   GX_FOGVOL_MAX_POINT_LIGHTS. Dense packing is safe here (this program
//   is the only consumer - no shadow-layer or cookie coupling like
//   standard.frag's heap-indexed arrays). Spots carry axis + cosines for
//   the cone falloff (mirrors standard.frag); points carry the -2.0
//   sentinel and skip the cone. Raw RHI uploads: the wrapper SetValue
//   path writes garbage for this program (see Draw note).
static gX_I0 FogVolume_UploadPoints(gX_RendererGFX *gfx)
{
    gX_F32 poss[GX_FOGVOL_MAX_POINT_LIGHTS * 4] = {0};
    gX_F32 cols[GX_FOGVOL_MAX_POINT_LIGHTS * 4] = {0};
    gX_F32 atts[GX_FOGVOL_MAX_POINT_LIGHTS * 4] = {0};
    gX_F32 sdirs[GX_FOGVOL_MAX_POINT_LIGHTS * 4] = {0};
    gX_I32 n = 0;
    if (gfx->fogVolume.enablePointLights) {
        gX_RendererGFX_ShadeLights *shade = &gfx->shadeLights;
        for (gX_U32 li = 0;
             li < shade->span && n < GX_FOGVOL_MAX_POINT_LIGHTS; li++) {
            if (!shade->used[li]) continue;
            gX_RendererGFX_ShadeLight *l = &shade->lights[li];
            if (l->sun || (l->type != 1 && l->type != 2)) continue;
            poss[n * 4 + 0] = l->pos.x;
            poss[n * 4 + 1] = l->pos.y;
            poss[n * 4 + 2] = l->pos.z;
            cols[n * 4 + 0] = (gX_F32)l->color.r / 255.0f;
            cols[n * 4 + 1] = (gX_F32)l->color.g / 255.0f;
            cols[n * 4 + 2] = (gX_F32)l->color.b / 255.0f;
            cols[n * 4 + 3] = l->brightness;
            atts[n * 4 + 0] = l->attenConst;
            atts[n * 4 + 1] = l->attenLinear;
            atts[n * 4 + 2] = l->attenQuad;
            if (l->type == 2) {
                gX_F32 halfA = l->fov * 0.5f * gX_DEG2RAD;
                sdirs[n * 4 + 0] = l->dir.x;
                sdirs[n * 4 + 1] = l->dir.y;
                sdirs[n * 4 + 2] = l->dir.z;
                sdirs[n * 4 + 3] = cosf(halfA);
                atts[n * 4 + 3] = cosf(halfA * 0.9f);
            } else {
                sdirs[n * 4 + 3] = -2.0f;
            }
            n++;
        }
    }
    if (gfx->fogVolume.genPointCountLoc >= 0)
        gX_RHI_UniformInt(gfx->fogVolume.genPointCountLoc, n);
    if (gfx->fogVolume.genPointPosLoc >= 0)
        gX_RHI_UniformVec4(gfx->fogVolume.genPointPosLoc,
            GX_FOGVOL_MAX_POINT_LIGHTS, poss);
    if (gfx->fogVolume.genPointColorLoc >= 0)
        gX_RHI_UniformVec4(gfx->fogVolume.genPointColorLoc,
            GX_FOGVOL_MAX_POINT_LIGHTS, cols);
    if (gfx->fogVolume.genPointAttenLoc >= 0)
        gX_RHI_UniformVec4(gfx->fogVolume.genPointAttenLoc,
            GX_FOGVOL_MAX_POINT_LIGHTS, atts);
    if (gfx->fogVolume.genSpotDirLoc >= 0)
        gX_RHI_UniformVec4(gfx->fogVolume.genSpotDirLoc,
            GX_FOGVOL_MAX_POINT_LIGHTS, sdirs);
    //opencode: point-shadow tiles (staged by UpdatePointShadowCopies earlier
    //   this frame; zeros when the hook is off or nothing casts).
    if (gfx->fogVolume.genPointShadowTileLoc >= 0)
        gX_RHI_UniformVec4(gfx->fogVolume.genPointShadowTileLoc,
            GX_FOGVOL_MAX_POINT_LIGHTS, gfx->fogVolume.ptShadowTiles);
    if (gfx->fogVolume.genPointShadowRangeLoc >= 0)
        gX_RHI_Uniform_FloatArray(gfx->fogVolume.genPointShadowRangeLoc,
            GX_FOGVOL_MAX_POINT_LIGHTS, gfx->fogVolume.ptShadowRanges);
    if (gfx->fogVolume.genPointShadowTileWLoc >= 0)
        gX_RHI_Uniform_Float(gfx->fogVolume.genPointShadowTileWLoc,
            1.0f / (gX_F32)(6 * GX_FOGVOL_MAX_PT_SHADOW));
    if (gfx->fogVolume.genPointShadowBiasLoc >= 0)
        gX_RHI_Uniform_Float(gfx->fogVolume.genPointShadowBiasLoc, gfx->state.pointShadowBias);
    if (gfx->fogVolume.genPointShadowAtlasLoc >= 0 && gfx->fogVolume.ptShadowAtlasTex > 0)
    {
        gX_RHI_Tex_BindOnUnit(gfx->fogVolume.ptShadowAtlasTex, gX_GFX_TEXUNIT_FOG_PTSHADOW);
        gX_RHI_UniformInt(gfx->fogVolume.genPointShadowAtlasLoc, gX_GFX_TEXUNIT_FOG_PTSHADOW);
    }
    return;
}

//ai: GX-I133 F03 — the gen program must expose every uniform the C upload
//    path writes; a location of -1 is a silent default, not a valid setup.
static gX_I1 FogVolume_GenLocationsReady(gX_RendererGFX *gfx)
{
    if (!gfx || !gfx->fogVolume.genShader.loaded) return 0;
    return gfx->fogVolume.genSceneColorLoc >= 0
        && gfx->fogVolume.genSceneDepthLoc >= 0
        && gfx->fogVolume.genSunDirLoc >= 0
        && gfx->fogVolume.genSunColorLoc >= 0
        && gfx->fogVolume.genSunBrightnessLoc >= 0
        && gfx->fogVolume.genDensityLoc >= 0
        && gfx->fogVolume.genHeightFalloffLoc >= 0
        && gfx->fogVolume.genScatteringLoc >= 0
        && gfx->fogVolume.genColorLoc >= 0
        && gfx->fogVolume.genCamPosLoc >= 0
        && gfx->fogVolume.genInvProjLoc >= 0
        && gfx->fogVolume.genInvViewLoc >= 0
        && gfx->fogVolume.genLutModeLoc >= 0
        && gfx->fogVolume.genHgLoc >= 0
        && gfx->fogVolume.genShadowMapLoc >= 0
        && gfx->fogVolume.genPointCountLoc >= 0
        && gfx->fogVolume.genSpotDirLoc >= 0;
}

//ai: GX-I135 — main fog reconstructs against the TAA-jittered projection.
gX_I0 gX_RendererGFX_FogVolume_Draw(gX_RendererGFX *gfx)
{
    if (!gX_RendererGFX_Feature_VolumeFogEnabled(gfx)) return;
    if (FogVolume_SkipFrameHook((const gX_I8 *)"GX_T_FOG_SKIP_MAIN")) return;
    if (!gfx->fogVolume.genMap.wrapper.loadingState.loaded) return;
    if (!gfx->fogVolume.genShader.loaded || !gfx->fogVolume.blendShader.loaded) return;
    if (!gfx->bloom.hdrScene.wrapper.loadingState.loaded) return;
    //ai: GX-I112 C2a — generate and composite against the resolved linear
    //    scene before bloom; pre-bloom SSR makes ssrScene the scene source.
    gX_I1 prebloomScene = gX_RendererGFX_Feature_SsrHdrEnabled(gfx)
        && gfx->bloom.ssrScene.wrapper.loadingState.loaded
        && gfx->bloom.ssrScene.wrapper.rt.texture.id != 0;
    gX_RenderTexture *fogTarget = prebloomScene
        ? &gfx->bloom.ssrScene.wrapper.rt : &gfx->bloom.hdrScene.wrapper.rt;
    gX_Texture linearScene = fogTarget->texture;
    if (linearScene.id == 0) return;

    GX_PROFILE_ZONE_BEGIN("gfx:fog_volume");



    gX_I32 gw = (gX_I32)gfx->fogVolume.genMap.wrapper.width;
    gX_I32 gh = (gX_I32)gfx->fogVolume.genMap.wrapper.height;
    if (gw < 1 || gh < 1) { GX_PROFILE_ZONE_END("gfx:fog_volume"); return; }

    //opencode: compute view + inverse view matrices for reconstructing world pos from depth
    gX_Matrix view = camera.renderView;
    gX_Matrix invView = gX_Matrix_Invert(view);
    gX_F32 aspect = (gX_F32)maindata.renderWidth / (gX_F32)maindata.renderHeight;
    gX_Matrix proj = gX_Matrix_Perspective(camera.render3D.fovy * gX_DEG2RAD, aspect,
        camera.frustum.near, camera.frustum.far);
    gX_Matrix jitterT = gX_Matrix_Translate(gfx->taa.jitter.x,
        gfx->taa.jitter.y, 0.0f);
    gX_Matrix projJ = gX_Matrix_Multiply(proj, jitterT);
    gX_Matrix invProj = gX_Matrix_Invert(projJ);

    //opencode: sun direction toward light (negate sun.dir which is direction light travels)
    gX_F32v3 sunDir = gX_F32v3_Scale(gfx->sun.dir, -1.0f);

    //opencode: v0.3.8 - cascade copies refreshed once per frame (shared with
    //   the fog LUT pass)
    gX_RendererGFX_FogVolume_UpdateCascadeCopies(gfx);
    //opencode: point-shadow atlas tiles (same once-per-frame discipline)
    FogVolume_UpdatePointShadowCopies(gfx);
    gX_RendererGFX_FogVolume_TraceShadowAdmission(gfx);

    //opencode: 1) Generate — half-res fog accumulation
    gX_Drawing_BeginTexture(gfx->fogVolume.genMap.wrapper.rt);
        gX_RHI_Clear(gX_RHI_COLOR_BUFFER_BIT | gX_RHI_DEPTH_BUFFER_BIT | gX_RHI_STENCIL_BUFFER_BIT);
        gX_Drawing_ClearBG((gX_Color){0, 0, 0, 255});
        gX_Shader genS = gfx->fogVolume.genShader.shader;
        //opencode: v0.3.8 - RAW RHI uploads: the gX_Shader_SetValue_* wrapper
        //   path writes garbage for this program (uniform readback showed
        //   2^65 bit patterns); raw calls after an explicit Use are verified
        gX_RHI_Shader_Use(genS.id);
        //opencode: startup race: CacheLocs can run before the GPU program is
        //   linked (deferred load) and cache -1 forever. Any dead location
        //   re-runs the whole query pass (sceneDepth -1 silently collapsed
        //   every march to a 0.1-unit path: fog was invisible)
        if (gfx->fogVolume.genSceneColorLoc < 0
            || gfx->fogVolume.genSceneDepthLoc < 0
            || gfx->fogVolume.genDensityLoc < 0
            || gfx->fogVolume.genInvProjLoc < 0
            || gfx->fogVolume.genInvViewLoc < 0
            || gfx->fogVolume.genCamPosLoc < 0
            || gfx->fogVolume.genSunColorLoc < 0
            || gfx->fogVolume.genSunBrightnessLoc < 0
            || gfx->fogVolume.genShadowMapLoc < 0
            || gfx->fogVolume.genPointCountLoc < 0
            || gfx->fogVolume.genSpotDirLoc < 0) {
            gfx->fogVolume.locsCached = false;
            gX_RendererGFX_FogVolume_CacheLocs(gfx);
        }
        //ai: GX-I133 F03 — clear stale errors before setup, then reject a
        //    generation whose required uniform locations or uploads are not
        //    intact instead of publishing a default-driven image.
        while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
        gX_I1 genLocsOk = FogVolume_GenLocationsReady(gfx);
        gX_Drawing_BeginShader(genS);
        gX_RHI_Shader_Use(genS.id);
        //opencode: bind uniforms AFTER BeginShader
        gX_RHI_Tex_BindOnUnit(linearScene.id, gX_GFX_TEXUNIT_SCENE);
        gX_RHI_UniformInt(gfx->fogVolume.genSceneColorLoc, gX_GFX_TEXUNIT_SCENE);
        gX_RHI_Tex_BindOnUnit(gfx->bloom.hdrScene.wrapper.rt.depth.id, gX_GFX_TEXUNIT_DEPTH);
        gX_RHI_UniformInt(gfx->fogVolume.genSceneDepthLoc, gX_GFX_TEXUNIT_DEPTH);
        gX_RHI_Uniform_Vec3(gfx->fogVolume.genSunDirLoc, sunDir.x, sunDir.y, sunDir.z);
        FogVolume_SetSunRadiance(gfx);
        FogVolume_UploadPoints(gfx);   //opencode: item-13
        gX_RHI_Uniform_Vec3(gfx->fogVolume.genCamPosLoc, camera.render3D.position.x,
            camera.render3D.position.y, camera.render3D.position.z);
        gX_RHI_Uniform_Float(gfx->fogVolume.genDensityLoc, gfx->fogVolume.density);
        gX_RHI_Uniform_Float(gfx->fogVolume.genHeightFalloffLoc, gfx->fogVolume.heightFalloff);
        gX_RHI_Uniform_Float(gfx->fogVolume.genScatteringLoc, gfx->fogVolume.scattering);
        FogVolume_UploadColor(gfx);
        gX_RHI_Uniform_Vec2(gfx->fogVolume.genResLoc, (gX_F32)gw, (gX_F32)gh);
        gX_RHI_UniformMatrix(gfx->fogVolume.genInvProjLoc, 1, 1, &invProj.m0);
        gX_RHI_UniformMatrix(gfx->fogVolume.genInvViewLoc, 1, 1, &invView.m0);
        //opencode: cascade 0 is the dedicated 2D sun map; array copies begin at 1.
        FogVolume_UploadShadowAdmission(gfx);

        gX_RHI_Uniform_Float(gfx->fogVolume.genHgLoc, gfx->fogVolume.hgAsymmetry);
        gX_RHI_UniformInt(gfx->fogVolume.genLutModeLoc, 0);   //opencode: v0.3.8 - the LUT pass shares this program
        //ai: GX-I112 C2a — the main-view delta is consumed by the linear HDR
        //    composite before display; the legacy LDR cap must stay off.
        if (gfx->fogVolume.genClampLdrLoc >= 0)
            gX_RHI_UniformInt(gfx->fogVolume.genClampLdrLoc, 0);

#ifndef GX_LEAN_RELEASE
        const gX_I8 *genUploadFail =
            getenv("GX_T_FOG_GEN_UPLOAD_FAIL_FRAME");
        if (genUploadFail && genUploadFail[0]
            && maindata.frameCount == strtoull(
                (const char *)genUploadFail, NULL, 10))
            gX_RHI_Debug_InjectError(gX_RHI_INVALID_OPERATION);
#endif
        gX_I1 genSetupOk = genLocsOk
            && gX_RHI_GetError() == gX_RHI_NO_ERROR;
#ifndef GX_LEAN_RELEASE
        if (genSetupOk) {
            const gX_I8 *genReject =
                getenv("GX_T_FOG_GEN_DRAW_REJECT_FRAME");
            if (genReject && genReject[0]
                && maindata.frameCount == strtoull(
                    (const char *)genReject, NULL, 10))
                gX_Drawing_RejectNextScreenQuad();
            const gX_I8 *genGlFail =
                getenv("GX_T_FOG_GEN_GL_FAIL_FRAME");
            if (genGlFail && genGlFail[0]
                && maindata.frameCount == strtoull(
                    (const char *)genGlFail, NULL, 10))
                gX_RHI_Debug_InjectError(gX_RHI_INVALID_OPERATION);
        }
#endif
        gX_I1 genOk = genSetupOk
            && gX_Drawing_DrawScreenQuad(0, 0,
                (gX_F32)gw, (gX_F32)gh)
            && gX_RHI_GetError() == gX_RHI_NO_ERROR;
        gX_Drawing_EndShader();
    gX_Drawing_EndTexture();
#ifndef GX_LEAN_RELEASE
    if (getenv("GX_T_FOG_GEN_TRACE"))
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "FOG_GEN_ACCEPT: frame=%llu accepted=%d",
            (unsigned long long)maindata.frameCount, genOk);
#endif

    //ai: composite the HDR fog delta in place before bloom. Preserve hdrScene
    //    alpha because it carries the per-pixel SSR roughness.
    if (genOk) {
    {
        gX_RHI_BlendState previousBlendState;
        gX_RHI_Blend_Save(&previousBlendState);
        gX_RHI_Enable(gX_RHI_BLEND);
        gX_RHI_Blend_Equation(gX_RHI_FUNC_ADD);
        gX_RHI_Blend_Func_Separate(gX_RHI_ONE, gX_RHI_ONE,
            gX_RHI_ZERO, gX_RHI_ONE);
        gX_Drawing_BeginTexture(*fogTarget);
            gX_Texture_Draw(gfx->fogVolume.genMap.wrapper.rt.texture,
                (gX_Texture_Draw_Params){
                    .dst = (gX_Rectangle){0, 0,
                        (gX_F32)maindata.renderWidth,
                        (gX_F32)maindata.renderHeight},
                    .tint = gX_WHITE,
                    .scale = {1, 1}
                });
            gX_Batch_Flush();
        gX_Drawing_EndTexture();
        gX_RHI_Blend_Restore(&previousBlendState);
    }
    gfx->fogVolume.genFrame = maindata.frameCount;
    gfx->fogVolume.genWriter = 1;
    gfx->fogVolume.genTexId = gfx->fogVolume.genMap.wrapper.rt.texture.id;
    if (getenv("GX_TONEMAP_TRACE")) {
        gX_TraceLog(gX_LOG_NOTICE,
            "FOG: gen linear target=%u source=%u clamp=0 frame=%llu",
            gfx->fogVolume.genMap.wrapper.rt.texture.id, linearScene.id,
            (unsigned long long)gfx->fogVolume.genFrame);
        gX_TraceLog(gX_LOG_NOTICE,
            "FOG: composite hdr target=%u alpha=preserve frame=%llu",
            fogTarget->texture.id,
            (unsigned long long)gfx->fogVolume.genFrame);
    }
    }

    GX_PROFILE_ZONE_END("gfx:fog_volume");
}

static gX_U64 FogVolume_ViewToken(gX_RendererGFX *gfx)
{
    (void)gfx;
    gX_U64 hash = 1469598103934665603ULL;
    const gX_F32 *view = &camera.renderView.m0;
    for (gX_I32 index = 0; index < 16; index++)
    {
        gX_U32 bits = 0;
        memcpy(&bits, &view[index], sizeof(bits));
        hash ^= bits;
        hash *= 1099511628211ULL;
    }
    const gX_F32 values[4] = {
        camera.render3D.fovy, camera.frustum.near, camera.frustum.far,
        (gX_F32)maindata.renderWidth / (gX_F32)maindata.renderHeight
    };
    for (gX_I32 index = 0; index < 4; index++)
    {
        gX_U32 bits = 0;
        memcpy(&bits, &values[index], sizeof(bits));
        hash ^= bits;
        hash *= 1099511628211ULL;
    }
    return hash ? hash : 1;
}

//opencode: v0.3.8 - fog delta LUT. Runs the gen program's sky branch per
//   equirect texel (lutMode 1): the delta for a sky ray along each direction,
//   anchored at the main camera. The SSR escape path adds it to the env
//   fallback so reflected sky carries the same fog as direct sky.
gX_I1 gX_RendererGFX_FogVolume_LutFresh(gX_RendererGFX *gfx)
{
    gX_I1 fresh = 0;
    gX_I1 skyFresh = 0;
    gX_U64 viewNow = gfx ? FogVolume_ViewToken(gfx) : 0;
    if (gfx && gfx->ssr.fogLutFrame != 0
        && gfx->ssr.fogLutTexId != 0
        && gfx->ssr.fogLutTexId == gfx->ssr.fogLut.wrapper.rt.texture.id
        && gfx->ssr.fogLutViewToken != 0
        && gfx->ssr.fogLutViewToken == viewNow
        && maindata.frameCount >= gfx->ssr.fogLutFrame) {
        skyFresh = gX_RendererGFX_Sky_LutFresh(gfx, 1);
        fresh = skyFresh
            && (maindata.frameCount - gfx->ssr.fogLutFrame <= 1) ? 1 : 0;
    }
    if (gfx && getenv("GX_T_FOG_LUT_TRACE")) {
        static gX_U64 traceFrame = 0;
        if (traceFrame != maindata.frameCount) {
            traceFrame = maindata.frameCount;
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "FOG_LUT: fresh frame=%llu source=%llu view=%llu now=%llu "
                "sky=%d result=%d",
                (unsigned long long)maindata.frameCount,
                (unsigned long long)gfx->ssr.fogLutFrame,
                (unsigned long long)gfx->ssr.fogLutViewToken,
                (unsigned long long)viewNow, skyFresh ? 1 : 0, fresh);
        }
    }
    return fresh;
}

//ai: GX-I143 — SSR runs after the LUT producer and must require the current
//    draw/generation; forward IBL intentionally keeps the age-one allowance.
gX_I1 gX_RendererGFX_FogVolume_LutCurrent(gX_RendererGFX *gfx)
{
    if (!gfx || !gX_RendererGFX_Feature_VolumeFogEnabled(gfx)) return 0;
    if (gfx->ssr.fogLutFrame != maindata.frameCount) return 0;
    if (gfx->ssr.fogLutTexId == 0
        || gfx->ssr.fogLutTexId != gfx->ssr.fogLut.wrapper.rt.texture.id)
        return 0;
    if (gfx->ssr.fogLutViewToken == 0
        || gfx->ssr.fogLutViewToken != FogVolume_ViewToken(gfx)) return 0;
    if (!gX_RendererGFX_Sky_LutFresh(gfx, 0)) return 0;
    return 1;
}

gX_I0 gX_RendererGFX_FogVolume_LutPass(gX_RendererGFX *gfx)
{
    if (!gX_RendererGFX_Feature_VolumeFogEnabled(gfx)) return;
    if (FogVolume_SkipFrameHook((const gX_I8 *)"GX_T_FOG_SKIP_LUT")) return;
    if (FogVolume_SkipFromHook((const gX_I8 *)"GX_T_FOG_SKIP_LUT_FROM")) return;
    if (!gfx->fogVolume.genShader.loaded) return;
    if (!gfx->ssr.fogLut.wrapper.loadingState.loaded) return;
    if (!gfx->ssr.skyLut.wrapper.loadingState.loaded) return;
    //ai: the delta is against this frame's sky base; never build it from a
    //    retained or never-produced sky LUT.
    if (!gX_RendererGFX_Sky_LutFresh(gfx, 0)) return;

    gX_I32 lw = gfx->ssr.fogLut.wrapper.width;
    gX_I32 lh = gfx->ssr.fogLut.wrapper.height;
    if (lw < 1 || lh < 1) return;

    gX_RendererGFX_FogVolume_UpdateCascadeCopies(gfx);

    gX_F32v3 sunDir = gX_F32v3_Scale(gfx->sun.dir, -1.0f);

    gX_Matrix lutView = camera.renderView;
    gX_F32 lutAspect = (gX_F32)maindata.renderWidth / (gX_F32)maindata.renderHeight;
    gX_Matrix lutProj = gX_Matrix_Perspective(camera.render3D.fovy * gX_DEG2RAD, lutAspect,
        camera.frustum.near, camera.frustum.far);
    gX_Matrix lutInvView = gX_Matrix_Invert(lutView);
    gX_Matrix lutInvProj = gX_Matrix_Invert(lutProj);

    gX_I1 lutAccepted = 0;
    gX_Drawing_BeginTexture(gfx->ssr.fogLut.wrapper.rt);
        gX_RHI_Clear(gX_RHI_COLOR_BUFFER_BIT | gX_RHI_DEPTH_BUFFER_BIT | gX_RHI_STENCIL_BUFFER_BIT);
        gX_Drawing_ClearBG((gX_Color){0, 0, 0, 255});
        gX_Shader genS = gfx->fogVolume.genShader.shader;
        gX_RHI_Shader_Use(genS.id);
        if (gfx->fogVolume.genSceneColorLoc < 0
            || gfx->fogVolume.genSceneDepthLoc < 0
            || gfx->fogVolume.genDensityLoc < 0
            || gfx->fogVolume.genInvProjLoc < 0
            || gfx->fogVolume.genInvViewLoc < 0
            || gfx->fogVolume.genCamPosLoc < 0
            || gfx->fogVolume.genSunColorLoc < 0
            || gfx->fogVolume.genSunBrightnessLoc < 0) {
            gfx->fogVolume.locsCached = false;
            gX_RendererGFX_FogVolume_CacheLocs(gfx);
        }
        while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
        gX_I1 lutLocsOk = FogVolume_GenLocationsReady(gfx);
        gX_Drawing_BeginShader(genS);
        gX_RHI_Shader_Use(genS.id);
        //opencode: color source = the sky LUT (the sceneCol term of the delta
        //   becomes the sky color at that direction); depth unused (all sky)
        gX_RHI_Tex_BindOnUnit(gfx->ssr.skyLut.wrapper.rt.texture.id, gX_GFX_TEXUNIT_SCENE);
        gX_RHI_UniformInt(gfx->fogVolume.genSceneColorLoc, gX_GFX_TEXUNIT_SCENE);
        gX_RHI_Tex_BindOnUnit(gfx->bloom.hdrScene.wrapper.rt.depth.id, gX_GFX_TEXUNIT_DEPTH);
        gX_RHI_UniformInt(gfx->fogVolume.genSceneDepthLoc, gX_GFX_TEXUNIT_DEPTH);
        gX_RHI_UniformInt(gfx->fogVolume.genLutModeLoc, 1);
        gX_RHI_Uniform_Vec3(gfx->fogVolume.genSunDirLoc, sunDir.x, sunDir.y, sunDir.z);
        FogVolume_SetSunRadiance(gfx);
        //opencode: item-13 - LUT stays sun-only directional: point glow is
        //   positional (baked per-direction-at-camera would misattribute it
        //   at every other reflection point), so force count 0 here.
        if (gfx->fogVolume.genPointCountLoc >= 0)
            gX_RHI_UniformInt(gfx->fogVolume.genPointCountLoc, 0);
        gX_RHI_Uniform_Vec3(gfx->fogVolume.genCamPosLoc, camera.render3D.position.x,
            camera.render3D.position.y, camera.render3D.position.z);
        gX_RHI_Uniform_Float(gfx->fogVolume.genDensityLoc, gfx->fogVolume.density);
        gX_RHI_Uniform_Float(gfx->fogVolume.genHeightFalloffLoc, gfx->fogVolume.heightFalloff);
        gX_RHI_Uniform_Float(gfx->fogVolume.genScatteringLoc, gfx->fogVolume.scattering);
        FogVolume_UploadColor(gfx);
        gX_RHI_Uniform_Vec2(gfx->fogVolume.genResLoc, (gX_F32)lw, (gX_F32)lh);
        gX_RHI_UniformMatrix(gfx->fogVolume.genInvProjLoc, 1, 1, &lutInvProj.m0);
        gX_RHI_UniformMatrix(gfx->fogVolume.genInvViewLoc, 1, 1, &lutInvView.m0);
        FogVolume_UploadShadowAdmission(gfx);
        gX_RHI_Uniform_Float(gfx->fogVolume.genHgLoc, gfx->fogVolume.hgAsymmetry);
        //opencode: O-blowout - LUT feeds SSR escapes + IBL globally: keep HDR
        //   (the LDR cap visibly darkened all specular reflections); the sun
        //   lobe itself is bounded by the HG peak cap in-shader instead.
        if (gfx->fogVolume.genClampLdrLoc >= 0)
            gX_RHI_UniformInt(gfx->fogVolume.genClampLdrLoc, 0);
#ifndef GX_LEAN_RELEASE
        const gX_I8 *lutUploadFail =
            getenv("GX_T_FOG_LUT_UPLOAD_FAIL_FRAME");
        if (lutUploadFail && lutUploadFail[0]
            && maindata.frameCount == (gX_U64)strtoull(
                (const char *)lutUploadFail, NULL, 10))
            gX_RHI_Debug_InjectError(gX_RHI_INVALID_OPERATION);
#endif
        gX_I1 lutSetupOk = lutLocsOk
            && gX_RHI_GetError() == gX_RHI_NO_ERROR;
#ifndef GX_LEAN_RELEASE
        if (lutSetupOk)
        {
            gX_I1 reject = s_fogLutSecondViewReject;
            const gX_I8 *rejectHook = getenv("GX_T_FOG_LUT_DRAW_REJECT");
            if (rejectHook && rejectHook[0]
                && maindata.frameCount == (gX_U64)strtoull(
                    (const char *)rejectHook, NULL, 10))
                reject = 1;
            if (reject) gX_Drawing_RejectNextScreenQuad();
        }
#endif
        lutAccepted = lutSetupOk
            && gX_Drawing_DrawScreenQuad(0, 0, (gX_F32)lw, (gX_F32)lh)
            && gX_RHI_GetError() == gX_RHI_NO_ERROR;
        gX_Drawing_EndShader();
    gX_Drawing_EndTexture();
    if (lutAccepted)
    {
        gfx->ssr.fogLutFrame = maindata.frameCount;
        gfx->ssr.fogLutTexId = gfx->ssr.fogLut.wrapper.rt.texture.id;
        gfx->ssr.fogLutViewToken = FogVolume_ViewToken(gfx);
    }
    else
    {
        //ai: P1-6 — a rejected LUT draw has no publishable content. Clear the
        //    tuple even if an earlier view in this frame had accepted.
        gfx->ssr.fogLutFrame = 0;
        gfx->ssr.fogLutTexId = 0;
        gfx->ssr.fogLutViewToken = 0;
    }
    if (getenv("GX_T_FOG_LUT_TRACE") || !lutAccepted)
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "FOG_LUT: produced frame=%llu accepted=%d tex=%u view=%llu current=%d",
            (unsigned long long)maindata.frameCount, (gX_I32)lutAccepted,
            gfx->ssr.fogLutTexId,
            (unsigned long long)gfx->ssr.fogLutViewToken,
            gX_RendererGFX_FogVolume_LutCurrent(gfx) ? 1 : 0);
#ifndef GX_LEAN_RELEASE
    if (lutAccepted)
    {
        //ai: P1-6 — second view in the same frame. Its rejected production
        //    must invalidate the tuple the first view just published.
        const gX_I8 *secondView = getenv("GX_T_FOG_LUT_SECOND_VIEW_REJECT");
        if (!s_fogLutSecondViewReject && secondView && secondView[0]
            && maindata.frameCount == (gX_U64)strtoull(
                (const char *)secondView, NULL, 10)) {
            s_fogLutSecondViewReject = 1;
            gX_RendererGFX_FogVolume_LutPass(gfx);
            s_fogLutSecondViewReject = 0;
        }
    }
#endif
}

//opencode: v0.3.8 - planar-reflection fog. The planar RT renders the
//   mirrored view WITHOUT fog, so a fogged direct view next to an unfogged
//   reflection painted a hard luminance seam at the mirror horizon. This
//   runs the same gen program with the MIRRORED camera matrices and the
//   planar pass's own depth texture, then composites additively into the
//   planar RT before the main model pass samples it. The genMap is reused
//   sequentially (the main-view gen overwrites it later in the frame).
gX_I0 gX_RendererGFX_FogVolume_PlanarFog(gX_RendererGFX *gfx, gX_F32v3 camPos,
    gX_F32 fovy, gX_Matrix invView, gX_Matrix invProj, gX_U32 depthTexId)
{
    if (!gX_RendererGFX_Feature_VolumeFogEnabled(gfx)) return;
    if (FogVolume_SkipFrameHook((const gX_I8 *)"GX_T_FOG_SKIP_PLANAR")) return;
    if (!gfx->fogVolume.genMap.wrapper.loadingState.loaded) return;
    if (!gfx->fogVolume.genShader.loaded) return;
    if (!gfx->reflection.planar.wrapper.loadingState.loaded) return;
    if (depthTexId == 0) return;

    //opencode: point-shadow atlas tiles (world-space lights: mirror-valid)
    FogVolume_UpdatePointShadowCopies(gfx);
    //ai: G25 — the planar pass consumes this frame's admitted cascade copies.
    gX_RendererGFX_FogVolume_UpdateCascadeCopies(gfx);

    gX_I32 gw = (gX_I32)gfx->fogVolume.genMap.wrapper.width;
    gX_I32 gh = (gX_I32)gfx->fogVolume.genMap.wrapper.height;
    if (gw < 1 || gh < 1) return;

    gX_F32v3 sunDir = gX_F32v3_Scale(gfx->sun.dir, -1.0f);

    gX_Drawing_BeginTexture(gfx->fogVolume.genMap.wrapper.rt);
        gX_RHI_Clear(gX_RHI_COLOR_BUFFER_BIT | gX_RHI_DEPTH_BUFFER_BIT | gX_RHI_STENCIL_BUFFER_BIT);
        gX_Drawing_ClearBG((gX_Color){0, 0, 0, 255});
        gX_Shader genS = gfx->fogVolume.genShader.shader;
        gX_RHI_Shader_Use(genS.id);
        if (gfx->fogVolume.genSceneColorLoc < 0
            || gfx->fogVolume.genSceneDepthLoc < 0
            || gfx->fogVolume.genDensityLoc < 0
            || gfx->fogVolume.genInvProjLoc < 0
            || gfx->fogVolume.genInvViewLoc < 0
            || gfx->fogVolume.genCamPosLoc < 0
            || gfx->fogVolume.genSunColorLoc < 0
            || gfx->fogVolume.genSunBrightnessLoc < 0
            || gfx->fogVolume.genShadowMapLoc < 0
            || gfx->fogVolume.genPointCountLoc < 0
            || gfx->fogVolume.genSpotDirLoc < 0) {
            gfx->fogVolume.locsCached = false;
            gX_RendererGFX_FogVolume_CacheLocs(gfx);
        }
        while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
        gX_I1 genLocsOk = FogVolume_GenLocationsReady(gfx);
        gX_Drawing_BeginShader(genS);
        gX_RHI_Shader_Use(genS.id);
        //opencode: color source = the planar RT itself (the mirrored scene);
        //   genMap is a separate RT so sampling it here is legal
        gX_RHI_Tex_BindOnUnit(gfx->reflection.planar.wrapper.rt.texture.id, gX_GFX_TEXUNIT_SCENE);
        gX_RHI_UniformInt(gfx->fogVolume.genSceneColorLoc, gX_GFX_TEXUNIT_SCENE);
        gX_RHI_Tex_BindOnUnit(depthTexId, gX_GFX_TEXUNIT_DEPTH);
        gX_RHI_UniformInt(gfx->fogVolume.genSceneDepthLoc, gX_GFX_TEXUNIT_DEPTH);
        gX_RHI_Uniform_Vec3(gfx->fogVolume.genSunDirLoc, sunDir.x, sunDir.y, sunDir.z);
        FogVolume_SetSunRadiance(gfx);
        FogVolume_UploadPoints(gfx);   //opencode: item-13 (world-space: valid for the mirrored camera too)
        gX_RHI_Uniform_Vec3(gfx->fogVolume.genCamPosLoc, camPos.x, camPos.y, camPos.z);
        gX_RHI_Uniform_Float(gfx->fogVolume.genDensityLoc, gfx->fogVolume.density);
        gX_RHI_Uniform_Float(gfx->fogVolume.genHeightFalloffLoc, gfx->fogVolume.heightFalloff);
        gX_RHI_Uniform_Float(gfx->fogVolume.genScatteringLoc, gfx->fogVolume.scattering);
        FogVolume_UploadColor(gfx);
        gX_RHI_Uniform_Vec2(gfx->fogVolume.genResLoc, (gX_F32)gw, (gX_F32)gh);
        gX_RHI_UniformMatrix(gfx->fogVolume.genInvProjLoc, 1, 1, &invProj.m0);
        gX_RHI_UniformMatrix(gfx->fogVolume.genInvViewLoc, 1, 1, &invView.m0);
        FogVolume_UploadShadowAdmission(gfx);
        gX_RHI_Uniform_Float(gfx->fogVolume.genHgLoc, gfx->fogVolume.hgAsymmetry);
        gX_RHI_UniformInt(gfx->fogVolume.genLutModeLoc, 0);   //opencode: v0.3.8 - the LUT pass shares this program
        //opencode: O-blowout - planar RT is pre-tonemap HDR: keep full range
        if (gfx->fogVolume.genClampLdrLoc >= 0)
            gX_RHI_UniformInt(gfx->fogVolume.genClampLdrLoc, 0);
#ifndef GX_LEAN_RELEASE
        const gX_I8 *genUploadFail =
            getenv("GX_T_FOG_PLANAR_GEN_UPLOAD_FAIL_FRAME");
        if (genUploadFail && genUploadFail[0]
            && maindata.frameCount == strtoull(
                (const char *)genUploadFail, NULL, 10))
            gX_RHI_Debug_InjectError(gX_RHI_INVALID_OPERATION);
#endif
        gX_I1 genSetupOk = genLocsOk
            && gX_RHI_GetError() == gX_RHI_NO_ERROR;
#ifndef GX_LEAN_RELEASE
        if (genSetupOk) {
            const gX_I8 *genReject =
                getenv("GX_T_FOG_PLANAR_GEN_DRAW_REJECT_FRAME");
            if (genReject && genReject[0]
                && maindata.frameCount == strtoull(
                    (const char *)genReject, NULL, 10))
                gX_Drawing_RejectNextScreenQuad();
            const gX_I8 *genGlFail =
                getenv("GX_T_FOG_PLANAR_GEN_GL_FAIL_FRAME");
            if (genGlFail && genGlFail[0]
                && maindata.frameCount == strtoull(
                    (const char *)genGlFail, NULL, 10))
                gX_RHI_Debug_InjectError(gX_RHI_INVALID_OPERATION);
        }
#endif
        gX_I1 genOk = genSetupOk
            && gX_Drawing_DrawScreenQuad(0, 0,
                (gX_F32)gw, (gX_F32)gh)
            && gX_RHI_GetError() == gX_RHI_NO_ERROR;
        gX_Drawing_EndShader();
    gX_Drawing_EndTexture();
#ifndef GX_LEAN_RELEASE
    if (getenv("GX_T_FOG_GEN_TRACE"))
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "FOG_GEN_ACCEPT: frame=%llu plan=%d accepted=%d",
            (unsigned long long)maindata.frameCount, 1, genOk);
#endif

    //opencode: composite the mirrored-view delta additively into the planar RT
    //   (same ONE/ONE recipe as FogVolume_Draw's composite)
    if (genOk) {
    gX_Drawing_BeginTexture(gfx->reflection.planar.wrapper.rt);
        gX_RHI_BlendState prevBlendFog;
        gX_RHI_Blend_Save(&prevBlendFog);
        gX_RHI_Enable(gX_RHI_BLEND);
        gX_RHI_Blend_Equation(gX_RHI_FUNC_ADD);
        gX_RHI_Blend_Func_Separate(gX_RHI_ONE, gX_RHI_ONE, gX_RHI_ONE, gX_RHI_ONE);
        gX_Texture_Draw(gfx->fogVolume.genMap.wrapper.rt.texture, (gX_Texture_Draw_Params){
            .dst = (gX_Rectangle){0, 0, (gX_F32)maindata.renderWidth, (gX_F32)maindata.renderHeight},
            .tint = gX_WHITE,
            .scale = {1, 1}
        });
        gX_Batch_Flush();
        gX_RHI_Blend_Restore(&prevBlendFog);
    gX_Drawing_EndTexture();
    gfx->fogVolume.genFrame = maindata.frameCount;
    gfx->fogVolume.genWriter = 2;
    gfx->fogVolume.genTexId = gfx->fogVolume.genMap.wrapper.rt.texture.id;
    }
}

gX_I0 gX_RendererGFX_FogVolume_CacheLocs(gX_RendererGFX *gfx)
{
    if (gfx->fogVolume.locsCached && !gfx->fogVolume.genShader.locsStale && !gfx->fogVolume.blendShader.locsStale) return;
    if (!gfx->fogVolume.genShader.loaded || !gfx->fogVolume.blendShader.loaded) return;

    gX_Shader genS = gfx->fogVolume.genShader.shader;
    gfx->fogVolume.genSceneColorLoc = gX_Shader_GetLocation(genS, "sceneColor");
    gfx->fogVolume.genSceneDepthLoc = gX_Shader_GetLocation(genS, "sceneDepth");
    gfx->fogVolume.genSunDirLoc     = gX_Shader_GetLocation(genS, "sunDir");
    gfx->fogVolume.genSunColorLoc   = gX_Shader_GetLocation(genS, "fogSunColor");
    gfx->fogVolume.genSunBrightnessLoc = gX_Shader_GetLocation(genS, "fogSunBrightness");
    gfx->fogVolume.genDensityLoc    = gX_Shader_GetLocation(genS, "density");
    gfx->fogVolume.genHeightFalloffLoc = gX_Shader_GetLocation(genS, "heightFalloff");
    gfx->fogVolume.genScatteringLoc = gX_Shader_GetLocation(genS, "scattering");
    gfx->fogVolume.genColorLoc      = gX_Shader_GetLocation(genS, "fogVolumeColor");
    gfx->fogVolume.genResLoc        = gX_Shader_GetLocation(genS, "resolution");
    gfx->fogVolume.genCamPosLoc     = gX_Shader_GetLocation(genS, "cameraPos");
    gfx->fogVolume.genInvProjLoc    = gX_Shader_GetLocation(genS, "invProjection");
    gfx->fogVolume.genInvViewLoc    = gX_Shader_GetLocation(genS, "invView");
    //opencode: v0.3-M3 — god rays
    gfx->fogVolume.genCsmArrayLoc   = gX_Shader_GetLocation(genS, "csmShadowMapArray");
    gfx->fogVolume.genShadowMapLoc  = gX_Shader_GetLocation(genS, "sunShadowMap");
    gfx->fogVolume.genCsmVPLoc      = gX_Shader_GetLocation(genS, "csmVP");
    gfx->fogVolume.genCsmSplitsLoc  = gX_Shader_GetLocation(genS, "csmSplits");
    gfx->fogVolume.genCascadeCountLoc = gX_Shader_GetLocation(genS, "cascadeCount");
    gfx->fogVolume.genCsmValidFarLoc = gX_Shader_GetLocation(genS, "csmValidFar");
    gfx->fogVolume.genLayer0MatLoc  = gX_Shader_GetLocation(genS, "layer0Mat");
    gfx->fogVolume.genShadowEnableLoc = gX_Shader_GetLocation(genS, "shadowEnabled");
    gfx->fogVolume.genCsmTex1Loc    = gX_Shader_GetLocation(genS, "csmTex1");
    gfx->fogVolume.genCsmTex2Loc    = gX_Shader_GetLocation(genS, "csmTex2");
    gfx->fogVolume.genCsmTex3Loc    = gX_Shader_GetLocation(genS, "csmTex3");
    gfx->fogVolume.genCsmVp1Loc     = gX_Shader_GetLocation(genS, "csmVp1");
    gfx->fogVolume.genCsmVp2Loc     = gX_Shader_GetLocation(genS, "csmVp2");
    gfx->fogVolume.genCsmVp3Loc     = gX_Shader_GetLocation(genS, "csmVp3");
    gfx->fogVolume.genHgLoc         = gX_Shader_GetLocation(genS, "hgAsymmetry");
    gfx->fogVolume.genLutModeLoc   = gX_Shader_GetLocation(genS, "lutMode");   //opencode: v0.3.8
    gfx->fogVolume.genClampLdrLoc  = gX_Shader_GetLocation(genS, "clampLdr");  //opencode: O-blowout
    gfx->fogVolume.genPointCountLoc = gX_Shader_GetLocation(genS, "fogPointCount");   //opencode: item-13
    gfx->fogVolume.genPointPosLoc   = gX_Shader_GetLocation(genS, "fogPointPos");
    gfx->fogVolume.genPointColorLoc = gX_Shader_GetLocation(genS, "fogPointColor");
    gfx->fogVolume.genPointAttenLoc = gX_Shader_GetLocation(genS, "fogPointAtten");
    gfx->fogVolume.genSpotDirLoc    = gX_Shader_GetLocation(genS, "fogSpotDir");   //opencode: spot cone
    gfx->fogVolume.genPointShadowAtlasLoc = gX_Shader_GetLocation(genS, "fogPointShadowAtlas");
    gfx->fogVolume.genPointShadowTileLoc  = gX_Shader_GetLocation(genS, "fogPointShadowTile");
    gfx->fogVolume.genPointShadowTileWLoc = gX_Shader_GetLocation(genS, "fogPointShadowTileW");
    gfx->fogVolume.genPointShadowBiasLoc  = gX_Shader_GetLocation(genS, "fogPointShadowBias");
    gfx->fogVolume.genPointShadowRangeLoc = gX_Shader_GetLocation(genS, "fogPointShadowRange");

    gX_Shader blendS = gfx->fogVolume.blendShader.shader;
    gfx->fogVolume.blendSceneColorLoc = gX_Shader_GetLocation(blendS, "sceneColor");
    gfx->fogVolume.blendFogMapLoc     = gX_Shader_GetLocation(blendS, "fogMap");
    gfx->fogVolume.blendSunColorLoc   = gX_Shader_GetLocation(blendS, "sunColor");

    gfx->fogVolume.locsCached = true;
    gfx->fogVolume.genShader.locsStale = false;
    gfx->fogVolume.blendShader.locsStale = false;
}
