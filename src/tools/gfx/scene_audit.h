/**********************************************************************************************
*
*   [gX: src/tools/gfx/scene_audit.h]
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

//ai: GX-I194 — live scene audit types and entry points.
#ifndef GX_TOOLS_GFX_SCENE_AUDIT_H
#define GX_TOOLS_GFX_SCENE_AUDIT_H

#include "../../renderer/gfx.h"

#if gX_ENABLE_RENDERER == 1
#define GX_GFX_LIVE_AUDIT_MAX_FINDINGS 48
#define GX_GFX_LIVE_AUDIT_MAX_MODELS   128
#define GX_GFX_LIVE_AUDIT_MAX_PLANES   16
#define GX_GFX_LIVE_AUDIT_EPS          1.0e-4f

typedef struct gX_GFX_LiveAuditFinding {
    gX_I32 severity;
    gX_I8  kind[48];
    gX_I8  objects[128];
    gX_I8  detail[128];
} gX_GFX_LiveAuditFinding;

typedef struct gX_GFX_LiveAuditModel {
    gX_I32 slot;
    gX_F32 min[3];
    gX_F32 max[3];
    gX_I1 shadowCaster;
    gX_I1 postCapture;
    gX_I8  label[96];
} gX_GFX_LiveAuditModel;

typedef struct gX_GFX_LiveAudit {
    gX_I32 models;
    gX_I32 lights;
    gX_I32 cameras;
    gX_I32 decals;
    gX_I32 emitters;
    gX_I32 shadowCasters;
    gX_I32 postCapture;
    gX_I32 planar;
    gX_I32 ssr;
    gX_I32 environment;
    gX_I32 unbounded;
    gX_I32 overlaps;
    gX_I32 contained;
    gX_I32 duplicates;
    gX_I32 coplanar;
    gX_I32 transparent;
    gX_I32 findings;
    gX_I32 high;
    gX_I32 medium;
    gX_I32 low;
    gX_I1  truncated;
    gX_GFX_LiveAuditFinding finding[GX_GFX_LIVE_AUDIT_MAX_FINDINGS];
} gX_GFX_LiveAudit;

typedef struct GfxSceneAuditContext {
    gX_RendererGFX_Model *(*ModelAt)(gX_RendererGFX *, gX_I32);
    gX_RendererGFX_Light *(*LightAt)(gX_RendererGFX *, gX_I32);
    gX_RendererGFX_Decal *(*DecalAt)(gX_RendererGFX *, gX_I32);
    gX_RendererGFX_Emitter *(*EmitterAt)(gX_RendererGFX *, gX_I32);
    const gX_I8 *(*Basename)(const gX_I8 *);
    gX_I32 CameraCount;
    gX_I0 (*CameraPosition)(gX_I32, gX_F32v3 *);
} GfxSceneAuditContext;

const gX_I8 *gfx_editor_live_audit_severity_name(gX_I32 severity);
gX_I0 gfx_editor_live_audit_run(gX_RendererGFX *gfx,
    const GfxSceneAuditContext *Context, gX_GFX_LiveAudit *audit);
gX_I0 gfx_editor_live_audit_report(const gX_GFX_LiveAudit *audit);
gX_I0 gfx_editor_live_audit_trace(gX_RendererGFX *gfx,
    const GfxSceneAuditContext *Context);
#endif

#endif //GX_TOOLS_GFX_SCENE_AUDIT_H
