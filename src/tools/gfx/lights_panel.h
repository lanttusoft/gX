/**********************************************************************************************
*
*   [gX: src/tools/gfx/lights_panel.h]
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

//ai: GX-I194 — private Lights lab panel; the editor supplies selection and
//    light services.
#ifndef GX_TOOLS_GFX_LIGHTS_PANEL_H
#define GX_TOOLS_GFX_LIGHTS_PANEL_H

#include "../../renderer/gfx.h"

#if gX_ENABLE_RENDERER == 1
typedef struct GfxLightsPanelContext {
    gX_I8 *TextureScratch;
    gX_I32 TextureScratchCapacity;
    gX_I32 *SelectedLight;
    gX_I32 *SelectedModel;
    gX_RendererGFX_Light *(*LightAt)(gX_RendererGFX *, gX_I32);
    gX_I1 (*ColorEdit)(const gX_I8 *, gX_Color *);
    const gX_I8 *(*LightTypeName)(gX_I32);
    gX_I0 (*BrowseCookie)(gX_I32 LightIndex);
    gX_I1 (*FileExists)(const gX_I8 *);
    gX_I0 (*SeedTangents)(gX_F32 *Waypoints, gX_I32 Count,
        gX_F32 *Tangents, gX_F32 *TangentsIn, gX_I32 Capacity);
    gX_I0 (*MirrorIn)(const gX_F32 *Tangents, gX_F32 *TangentsIn,
        gX_I32 Count);
} GfxLightsPanelContext;

gX_I0 gfx_editor_lights_lab(gX_RendererGFX *gfx,
    const GfxLightsPanelContext *Context);
#endif

#endif //GX_TOOLS_GFX_LIGHTS_PANEL_H
