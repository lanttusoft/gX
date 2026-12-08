/**********************************************************************************************
*
*   [gX: src/tools/gfx/decals_panel.h]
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

//ai: GX-I194 — private decals panel; editor selection/bake state and services.
#ifndef GX_TOOLS_GFX_DECALS_PANEL_H
#define GX_TOOLS_GFX_DECALS_PANEL_H

#include "../../renderer/gfx.h"

#if gX_ENABLE_RENDERER == 1
typedef struct GfxDecalsPanelContext {
    gX_F32 *DecalSize;
    gX_I32 *SelectedDecal;
    gX_I32 *SelectedModel;
    gX_I32 *BakeSize;
    gX_F32 *BakeRough;
    gX_F32 *BakeMetal;
    gX_Color *BakeColor;
    gX_I1 *BakeStatusOK;
    gX_I8 *BakeName;
    gX_I32 BakeNameCapacity;
    gX_I8 *BakeStatus;
    gX_I32 BakeStatusCapacity;
    gX_I32 DecalTarget;
    gX_RendererGFX_Model *(*ModelAt)(gX_RendererGFX *, gX_I32);
    gX_RendererGFX_Decal *(*DecalAt)(gX_RendererGFX *, gX_I32);
    gX_I0 (*TextureCombo)(const gX_I8 *, gX_RendererGFX *, gX_I32 *,
        gX_I32, gX_I32, gX_I32, gX_I32);
    gX_I1 (*ColorEdit)(const gX_I8 *, gX_Color *);
    gX_I1 (*DecalBake)(gX_RendererGFX *, gX_I32, gX_F32, gX_F32, gX_Color,
        const gX_I8 *, const gX_I8 *, gX_I8 *, gX_I32);
} GfxDecalsPanelContext;

gX_I0 gfx_editor_decals_panel(gX_RendererGFX *gfx,
    const GfxDecalsPanelContext *Context);
#endif

#endif //GX_TOOLS_GFX_DECALS_PANEL_H
