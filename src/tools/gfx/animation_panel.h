/**********************************************************************************************
*
*   [gX: src/tools/gfx/animation_panel.h]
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

//ai: GX-I194 — private animation panel; the editor owns rig/selection state.
#ifndef GX_TOOLS_GFX_ANIMATION_PANEL_H
#define GX_TOOLS_GFX_ANIMATION_PANEL_H

#include "../../renderer/gfx.h"

#if gX_ENABLE_RENDERER == 1
typedef struct GfxAnimationPanelContext {
    gX_I32 *RigBone;
    gX_I32 *RigBoneModel;
    gX_I32 *SelectedModel;
    gX_I0 (*ItemRect)(gX_F32 *Out);
} GfxAnimationPanelContext;

gX_I0 gfx_editor_animation_panel(gX_RendererGFX_Model *model,
    const GfxAnimationPanelContext *Context);
gX_I0 gfx_editor_rig_panel(gX_RendererGFX *gfx, gX_RendererGFX_Model *model,
    const GfxAnimationPanelContext *Context);
#endif

#endif //GX_TOOLS_GFX_ANIMATION_PANEL_H
