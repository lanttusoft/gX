/**********************************************************************************************
*
*   [gX: src/tools/gfx/scene_create_panel.h]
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

//ai: GX-I194 — private scene create panel; editor state and services are caller-owned.
#ifndef GX_TOOLS_GFX_SCENE_CREATE_PANEL_H
#define GX_TOOLS_GFX_SCENE_CREATE_PANEL_H

#include "../../renderer/gfx.h"

#if gX_ENABLE_RENDERER == 1
typedef struct GfxSceneCreatePanelContext {
    gX_I8 *ModelPath;
    gX_I32 ModelPathCapacity;
    gX_I32 *PrimitiveType;
    gX_F32 *PrimitiveSize;
    gX_I32 *PrimitiveDetail;
    gX_I32 *SelectedLight;
    gX_I32 *SelectedModel;
    gX_I0 (*AssetBrowser)(gX_RendererGFX *);
    gX_I1 (*AssetIsDae)(const gX_I8 *);
    gX_I0 (*ModelImportCommand)(const gX_I8 *, gX_I8 *, gX_U32);
    gX_I1 (*FileExists)(const gX_I8 *);
    gX_I32 (*PrimitiveAdd)(gX_RendererGFX *, gX_I32, gX_F32, gX_I32);
    gX_RendererGFX_Model *(*ModelAt)(gX_RendererGFX *, gX_I32);
    gX_I0 (*TextDisabled)(const gX_I8 *);
    gX_I0 (*AddCamera)(void);
} GfxSceneCreatePanelContext;

gX_I0 gfx_editor_scene_create_panel(gX_RendererGFX *gfx,
    const GfxSceneCreatePanelContext *Context);
#endif

#endif //GX_TOOLS_GFX_SCENE_CREATE_PANEL_H
