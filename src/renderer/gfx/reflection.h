/**********************************************************************************************
*
*   [gX: src/renderer/gfx/reflection.h]
*   gX — a game engine
*
*   Copyright (c) 2026 lanttu, opencode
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



#ifndef RENDERER_GFX_REFLECTION_H
#define RENDERER_GFX_REFLECTION_H

#ifdef __cplusplus
extern "C" {
#endif

#include "../../common/types.h"
#include "../../gxmath/matrix.h"
#include "texture.h"

//ai: GX-I168 phase 2 — one validated capture record per regular planar
//    plane. Consumers use this instead of pairing a plane index with shared
//    color/depth/VP/extent state; a stale or incomplete tuple is rejected,
//    never replaced with plane 0.
typedef struct gX_RendererGFX_PlanarCapture {
    gX_I32     plane;
    gX_Texture color;
    gX_U32     depthTex;
    gX_U32     width;
    gX_U32     height;
    gX_Matrix  mvp;
    gX_F32v3   normal;
    gX_F32     dist;
    gX_U64     frame;
    gX_U64     generation;
} gX_RendererGFX_PlanarCapture;

//opencode: probe grid MVP-1 — static baked cubemap probes for
//   parallax-correct direct reflections. The single mirror-camera capture
//   is tuned for the floor; off-plane surfaces eat parallax error. Probes
//   reuse the capture path/units: per-model nearest-probe rebind needs
//   zero new texture units (same MAP_CUBEMAP slot), and the existing box
//   projection consumes the probe position via cubePos unmodified.
#define GFX_PROBE_MAX 4
//ai: GX-I162 — source ids shared by the forward trace/debug palette.
typedef enum gX_RendererGFX_ReflectionSource {
    gX_REFLECTION_SOURCE_NONE = 0,
    gX_REFLECTION_SOURCE_PLANAR = 1,
    gX_REFLECTION_SOURCE_SSR = 2,
    gX_REFLECTION_SOURCE_PROBE_A = 3,
    gX_REFLECTION_SOURCE_PROBE_B = 4,
    gX_REFLECTION_SOURCE_DYNAMIC = 5,
    gX_REFLECTION_SOURCE_SKY_LUT = 6,
    gX_REFLECTION_SOURCE_IBL = 7,
    gX_REFLECTION_SOURCE_REJECTED = 8
} gX_RendererGFX_ReflectionSource;

static inline const gX_I8 *gX_RendererGFX_ReflectionSource_Name(gX_I32 Source)
{
    switch (Source) {
        case gX_REFLECTION_SOURCE_PLANAR: return (const gX_I8 *)"planar";
        case gX_REFLECTION_SOURCE_SSR: return (const gX_I8 *)"ssr";
        case gX_REFLECTION_SOURCE_PROBE_A: return (const gX_I8 *)"probeA";
        case gX_REFLECTION_SOURCE_PROBE_B: return (const gX_I8 *)"probeB";
        case gX_REFLECTION_SOURCE_DYNAMIC: return (const gX_I8 *)"dynamic";
        case gX_REFLECTION_SOURCE_SKY_LUT: return (const gX_I8 *)"skyLut";
        case gX_REFLECTION_SOURCE_IBL: return (const gX_I8 *)"ibl";
        case gX_REFLECTION_SOURCE_REJECTED: return (const gX_I8 *)"rejected";
        default: return (const gX_I8 *)"none";
    }
}
//ai: bounded multi-plane planar capture. Plane 0 keeps the legacy shared RT;
//    each additional unique receiver plane owns one extra full-res target.
#define GFX_PLANAR_MAX 6
typedef struct gX_RendererGFX_Probe {
    gX_F32v3    pos;
    gX_Texture  cube;
    gX_U32      fboID;
    gX_U32      depthRbo;
    gX_I1       baked;
    //ai: GX-I173 — a probe is usable only after a successful six-face render
    //    in the current scene generation.
    gX_U32      bakedGeneration;
    //ai: capture-level classification; mixed captures still need per-sample coverage.
    gX_I1       skyOnly;
} gX_RendererGFX_Probe;

typedef struct gX_RendererGFX_Reflection {
    gX_RendererGFX_RenderTexture planar;
    gX_Matrix  mvp;
    gX_Texture  dynamicCubemap;
    //ai: world-space origin owned by the dynamic capture, shared by every consumer.
    gX_F32v3    dynamicCapturePosition;
    //ai: no finite model submissions in the last dynamic capture.
    gX_I1       dynamicSkyOnly;
    gX_U32      cubeFboID;
    gX_U32      cubeDepthRbo;
    gX_RendererGFX_Probe probes[GFX_PROBE_MAX];
    gX_U32      probeCount;
    gX_U32      probeSize;
    gX_U32      nextProbe;
    gX_U32      probeGeneration;
    gX_I1       probesReady;
    gX_Matrix   cubeViews[6];
    gX_U32      cubeSize;
    gX_I1       cubeReady;
    //opencode: v0.1.25 — true only for frames where the 6-face render actually
    //   ran. cubeReady alone stays true after one-time GL init even when no
    //   reflective model exists, so the SSR env fallback then samples stale
    //   (never-written) faces instead of the moon-bearing equirect sky LUT —
    //   celestial features vanished from reflections.
    //   Audit: now WRITTEN (reset at Draw_Reflections top, set after
    //   RenderEx) and read by the SSR env gate, the IBL fallback bind, and
    //   the Reflect lab status line. filledThisFrame got the same reset
    //   treatment (was gated inside ENABLE_REFLECTIONS).
    gX_I1       cubeUpdatedThisFrame;
#ifndef GX_LEAN_RELEASE
    //ai: verified-unchanged dynamic capture reuse; invalidated on scene reset,
    //    capture failure, or any capture-input signature change.
    gX_U64      cubeCacheSignature;
    gX_U64      cubeCacheQuick;
    gX_I1       cubeCacheValid;
#endif
    gX_F32      bias;
    //ai: GX-I156 — render planar captures without the receiver scene gain.
    gX_I1       captureExposureEnabled;
    gX_I1       filledThisFrame;    //opencode: v0.3.4 auxview - planar RT contains fresh mirror content
    gX_F32      planeDist;          //opencode: v0.3.6 - mirror plane (dot(n,x)=d)
    gX_F32v3    planeNormal;        //opencode: v0.3.6
    gX_U32      planarFbo;          //opencode: planar terrain - dedicated
                                    //   FBO id (draw.c static mirrored here
                                    //   for stats readback after EndTexture)
    //ai: multi-plane ownership — additional unique receiver planes. Plane 0
    //    continues to use `planar`/`mvp`; extras fill 1..planarCount-1.
    gX_RendererGFX_RenderTexture planarExtra[GFX_PLANAR_MAX - 1];
    gX_Matrix   planarMvp[GFX_PLANAR_MAX];
    gX_F32      planarDist[GFX_PLANAR_MAX];
    gX_F32v3    planarNormal[GFX_PLANAR_MAX];
    gX_I1       planarFilled[GFX_PLANAR_MAX];
    gX_I32      planarCount;
    //ai: GX-I168 — sampleable depth for every captured plane. The coverage
    //    slice compares this capture depth against a coverage-only capture.
    gX_U32      planarDepthTex[GFX_PLANAR_MAX];
    gX_U32      planarDepthWidth[GFX_PLANAR_MAX];
    gX_U32      planarDepthHeight[GFX_PLANAR_MAX];
    //ai: GX-I168 phase 2 — one writer stamp/generation per plane so a
    //    resized or partially captured plane cannot pair with another
    //    plane's extent or VP.
    gX_U64      planarCaptureFrame[GFX_PLANAR_MAX];
    gX_U64      planarCaptureGeneration[GFX_PLANAR_MAX];
    gX_U64      planarGeneration;
    //ai: GX-I168 — coverage-only depth includes the other planar receivers.
    gX_I1       planarCoverageEnabled;
    gX_I1       planarCoveragePass;
    gX_U32      planarCoverageDepthTex[GFX_PLANAR_MAX];
    gX_U32      planarCoverageWidth[GFX_PLANAR_MAX];
    gX_U32      planarCoverageHeight[GFX_PLANAR_MAX];
    gX_U64      planarCoverageFrame[GFX_PLANAR_MAX];
    //ai: opt-in second-bounce target for one receiver plane. It samples only
    //    immutable first-bounce targets, so the hard two-bounce cap holds.
    gX_RendererGFX_RenderTexture planarBounce;
    gX_Matrix   planarBounceMvp;
    gX_F32      planarBounceDist;
    gX_F32v3    planarBounceNormal;
    gX_I1       planarBounceFilled;
    gX_I32      planarBounceIndex;
    //ai: GX-I176 C02 — private sampleable D24 for the bounce image. The bounce
    //    pass must not overwrite the receiver's first-bounce depth.
    gX_U32      planarBounceDepthTex;
    gX_U32      planarBounceDepthWidth;
    gX_U32      planarBounceDepthHeight;
    gX_U64      planarBounceFrame;
    //ai: GX-I168 — visible receiver/plane ownership probe. R = plane id + 1,
    //    G = on-plane confidence, B = surface-normal alignment, A = 1.
    //    The opt-in gate reads R*G*B before beauty arbitration.
    gX_I1       planarOwnerEnabled;
    gX_I1       planarOwnerGate;
    //ai: GX-I173 phase 3 — opt-in terminal planar-to-planar screen-space hit.
    gX_I32      planarSsrFallback; // 0=off, 1=strict A->B, 2=same-plane mutation
    gX_I1       planarOwnerPass;
    gX_U64      planarOwnerFrame;
    gX_RendererGFX_RenderTexture planarOwner;
} gX_RendererGFX_Reflection;

struct gX_RendererGFX;
struct gX_RendererGFX_Model;
//ai: receiver helpers — resolve a model's plane index and bind its target.
gX_I32 gX_RendererGFX_Planar_IndexForModel(struct gX_RendererGFX *gfx,
    struct gX_RendererGFX_Model *model);
//ai: GX-I168 phase 1 — conservative receiver planarity admission. A flat
//    slab passes a thin-axis AABB ratio; a sphere/volume fails unless the
//    explicit nonPlanarReflection approximation is authored.
gX_I1 gX_RendererGFX_Planar_ModelAdmitted(
    const struct gX_RendererGFX_Model *model);
//ai: GX-I168 phase 2 — accept only a complete, current capture tuple.
gX_I1 gX_RendererGFX_Planar_GetCapture(struct gX_RendererGFX *gfx,
    gX_I32 plane, gX_RendererGFX_PlanarCapture *out);
gX_Texture gX_RendererGFX_Planar_Texture(struct gX_RendererGFX *gfx,
    gX_I32 plane);
gX_Matrix gX_RendererGFX_Planar_Mvp(struct gX_RendererGFX *gfx, gX_I32 plane);
//ai: GX-I173 — a preset changes the scene, so retained dynamic-cube/probe
//    captures are no longer current. Delete them and let update recreate/bake.
gX_I0 gX_RendererGFX_Reflection_InvalidateScene(struct gX_RendererGFX *gfx);

#ifdef __cplusplus
}
#endif

#endif //RENDERER_GFX_REFLECTION_H
