/**********************************************************************************************
*
*   [gX: src/tools/gfx/raymarch_panel.h]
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

//ai: GX-I194 — private raymarch leaf panel; the editor supplies its services.
#ifndef GX_TOOLS_GFX_RAYMARCH_PANEL_H
#define GX_TOOLS_GFX_RAYMARCH_PANEL_H

#include "../../renderer/gfx.h"
#include "../../renderer/raymarch/schema2.h"

#if gX_ENABLE_RENDERER == 1
enum {
    GFX_RAYMARCH_BROWSE_TEX = 0,
    GFX_RAYMARCH_BROWSE_SKYBOX = 1
};

gX_I0 gfx_editor_raymarch_panel(gX_RendererRaymarch *rm, gX_I1 HasGFX,
    gX_I1 (*ColorEdit)(const gX_I8 *, gX_Color *),
    gX_I0 (*TextDisabled)(const gX_I8 *),
    gX_I0 (*BrowseTexture)(gX_I32 Kind, gX_I32 Slot),
    const gX_I8 *(*Basename)(const gX_I8 *));
#endif

#endif //GX_TOOLS_GFX_RAYMARCH_PANEL_H
