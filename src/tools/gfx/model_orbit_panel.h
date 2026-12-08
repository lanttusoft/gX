/**********************************************************************************************
*
*   [gX: src/tools/gfx/model_orbit_panel.h]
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

//ai: GX-I194 — private model motion-path panel; path helpers stay caller-owned.
#ifndef GX_TOOLS_GFX_MODEL_ORBIT_PANEL_H
#define GX_TOOLS_GFX_MODEL_ORBIT_PANEL_H

#include "../../renderer/gfx.h"

#if gX_ENABLE_RENDERER == 1
typedef struct GfxModelOrbitPanelContext {
    gX_I0 (*SeedTangents)(gX_F32 *Waypoints, gX_I32 Count,
        gX_F32 *Tangents, gX_F32 *TangentsIn, gX_I32 Capacity);
    gX_I0 (*MirrorIn)(const gX_F32 *Tangents, gX_F32 *TangentsIn,
        gX_I32 Count);
} GfxModelOrbitPanelContext;

gX_I0 gfx_editor_model_orbit_panel(gX_RendererGFX_Model *model,
    const GfxModelOrbitPanelContext *Context);
#endif

#endif //GX_TOOLS_GFX_MODEL_ORBIT_PANEL_H
