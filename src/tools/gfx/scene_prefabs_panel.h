/**********************************************************************************************
*
*   [gX: src/tools/gfx/scene_prefabs_panel.h]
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

//ai: GX-I194 — private prefab panel; editor state and prefab services are caller-owned.
#ifndef GX_TOOLS_GFX_SCENE_PREFABS_PANEL_H
#define GX_TOOLS_GFX_SCENE_PREFABS_PANEL_H

#include "../../renderer/gfx.h"

#if gX_ENABLE_RENDERER == 1
typedef struct GfxScenePrefabsPanelContext {
    FilePathList *PrefabFiles;
    gX_I1 *PrefabListLoaded;
    gX_I8 *PrefabSelectedPath;
    gX_I32 PrefabSelectedPathCapacity;
    gX_I8 *PrefabName;
    gX_I32 PrefabNameCapacity;
    gX_F32 *PrefabRadius;
    gX_I1 *PrefabPlaceArm;
    gX_I1 *PrefabUseTags;
    gX_I1 *PrefabPlaceInit;
    gX_F32v3 *PrefabPlaceAt;
    gX_I8 *PrefabStatus;
    gX_I1 *PrefabStatusOK;
    gX_U32 *TaggedModels;
    gX_U32 *TaggedLights;
    gX_U32 *TaggedDecals;
    gX_U32 *TaggedEmitters;
    gX_I32 *SelectedModel;
    gX_I32 *SelectedLight;
    gX_I32 *SelectedDecal;
    gX_I32 *SelectedEmitter;
    const gX_I8 *(*ModelBasename)(const gX_I8 *);
    gX_I1 (*PrefabCapture)(gX_RendererGFX *, const gX_I8 *, const gX_I8 *,
        gX_F32, gX_I1);
    gX_I0 (*PrefabListRefresh)(gX_I0);
    gX_I32 (*PrefabPlace)(gX_RendererGFX *, const gX_I8 *, gX_F32v3);
    gX_I0 (*PrefabStatusSet)(const gX_I8 *, gX_I1);
} GfxScenePrefabsPanelContext;

gX_I0 gfx_editor_scene_prefabs_panel(gX_RendererGFX *gfx,
    const GfxScenePrefabsPanelContext *Context);
#endif

#endif //GX_TOOLS_GFX_SCENE_PREFABS_PANEL_H
