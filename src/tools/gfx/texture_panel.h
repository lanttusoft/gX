/**********************************************************************************************
*
*   [gX: src/tools/gfx/texture_panel.h]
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

//ai: GX-I194 — private texture/material-set panel; generators are callbacks.
#ifndef GX_TOOLS_GFX_TEXTURE_PANEL_H
#define GX_TOOLS_GFX_TEXTURE_PANEL_H

#include "../../renderer/gfx.h"

#if gX_ENABLE_RENDERER == 1
typedef struct GfxTexturePanelContext {
    gX_I1 (*Generate)(gX_I32, gX_I32, gX_I32, gX_F32, gX_Color, gX_Color,
        const gX_I8 *, gX_I8 *, gX_I32);
    gX_I1 (*NormalFromHeight)(const gX_I8 *, gX_F32, const gX_I8 *,
        gX_I8 *, gX_I32);
    gX_I1 (*PackOrm)(const gX_I8 *, const gX_I8 *, const gX_I8 *,
        const gX_I8 *, gX_I8 *, gX_I32);
    gX_I1 (*MaterialBrushed)(gX_I32, gX_I32, gX_F32, gX_F32, gX_F32,
        gX_F32, gX_I32, gX_Color, const gX_I8 *, gX_I8 *, gX_I32);
    gX_I1 (*ColorEdit)(const gX_I8 *, gX_Color *);
    Texture2D Preview;
    const gX_I8 *PreviewPath;
} GfxTexturePanelContext;

gX_I0 gfx_editor_texture_panel(gX_RendererGFX *gfx,
    const GfxTexturePanelContext *Context);
#endif

#endif //GX_TOOLS_GFX_TEXTURE_PANEL_H
