/**********************************************************************************************
*
*   [gX: src/tools/gfx/debug_panel.h]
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

//ai: GX-I194 — private Debug lab panel; the editor supplies scene accessors.
#ifndef GX_TOOLS_GFX_DEBUG_PANEL_H
#define GX_TOOLS_GFX_DEBUG_PANEL_H

#include "../../renderer/gfx.h"

#if gX_ENABLE_RENDERER == 1
typedef struct GfxDebugPanelContext {
    gX_RendererGFX_Model *(*ModelAt)(gX_RendererGFX *, gX_I32);
    gX_RendererGFX_Light *(*LightAt)(gX_RendererGFX *, gX_I32);
    gX_RendererGFX_Decal *(*DecalAt)(gX_RendererGFX *, gX_I32);
    gX_RendererGFX_Emitter *(*EmitterAt)(gX_RendererGFX *, gX_I32);
} GfxDebugPanelContext;

gX_I0 gfx_editor_debug_lab(gX_RendererGFX *gfx,
    const GfxDebugPanelContext *Context);
gX_I0 gfx_editor_scene_stats(gX_RendererGFX *gfx,
    const GfxDebugPanelContext *Context);
#endif

#endif //GX_TOOLS_GFX_DEBUG_PANEL_H
