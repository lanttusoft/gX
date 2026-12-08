/**********************************************************************************************
*
*   [gX: src/tools/gfx/scene_prefabs_panel.cpp]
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

//ai: GX-I194 — scene prefab panel split out of gfx_editor.cpp. Selection,
//    tag masks, fixture list and placement state stay caller-owned.

#include "raylib.h"
#include "raymath.h"
#include "../../common/types.h"
#if gX_ENABLE_RENDERER == 1
#include "scene_prefabs_panel.h"
#include "../../camera.h"
#include "../../renderer/gfx.h"
#include "../imgui/imgui.h"
#include <stdio.h>
#include <string.h>

static FilePathList *s_prefabFiles;
static gX_I1 *s_prefabListLoaded;
static gX_I8 *s_prefabSelectedPath;
static gX_I32 s_prefabSelectedPathCapacity;
static gX_I8 *s_prefabName;
static gX_I32 s_prefabNameCapacity;
static gX_F32 s_prefabRadius = 8.0f;
static gX_I1 s_prefabPlaceArm = 0;
static gX_I1 s_prefabUseTags = 0;
static gX_I1 s_prefabPlaceInit = 0;
static gX_F32v3 s_prefabPlaceAt = {0.0f, 0.0f, 0.0f};
static gX_I8 *s_prefabStatus;
static gX_I1 *s_prefabStatusOK;
static gX_U32 s_taggedModels = 0;
static gX_U32 s_taggedLights = 0;
static gX_U32 s_taggedDecals = 0;
static gX_U32 s_taggedEmitters = 0;
static gX_I32 s_selectedModel = -1;
static gX_I32 s_selectedLight = -1;
static gX_I32 s_selectedDecal = -1;
static gX_I32 s_selectedEmitter = -1;
static const gX_I8 *(*s_modelBasename)(const gX_I8 *);
static gX_I1 (*s_prefabCapture)(gX_RendererGFX *, const gX_I8 *, const gX_I8 *, gX_F32, gX_I1);
static gX_I0 (*s_prefabListRefresh)(gX_I0);
static gX_I32 (*s_prefabPlace)(gX_RendererGFX *, const gX_I8 *, gX_F32v3);
static gX_I0 (*s_prefabStatusSet)(const gX_I8 *, gX_I1);

static gX_I0 gfx_scene_prefabs_panel(gX_RendererGFX *gfx) {
    ImGui::SeparatorText("Prefabs");
    if (!(*s_prefabListLoaded)) s_prefabListRefresh();
    if (ImGui::Button("Refresh##prefabs"))
        s_prefabListRefresh();
    gX_I32 shown = 0;
    for (gX_U32 fi = 0; fi < s_prefabFiles->count; fi++) {
        const gX_I8 *path = s_prefabFiles->paths[fi];
        size_t length = strlen((const char *)path);
        if (length < 12
            || strcmp((const char *)path + length - 12, ".prefab.json") != 0)
            continue;
        const gX_I8 *base = s_modelBasename(path);
        if (ImGui::Selectable((const char *)base,
                strcmp((const char *)path,
                    (const char *)s_prefabSelectedPath) == 0))
            snprintf((char *)s_prefabSelectedPath, (size_t)s_prefabSelectedPathCapacity,
                "%s", (const char *)path);
        shown++;
    }
    if (shown == 0) ImGui::TextDisabled("no prefabs yet (save one below)");
    ImGui::SetNextItemWidth(-1.0f);
    ImGui::InputText("##prefabName", s_prefabName, (size_t)s_prefabNameCapacity);
    ImGui::SetNextItemWidth(-1.0f);
    ImGui::DragFloat("save radius##prefab", &s_prefabRadius, 0.2f, 0.5f, 100.0f);
    if (ImGui::Button("Tag selected")) {
        if (s_selectedModel >= 0 && s_selectedModel < 32)
            s_taggedModels |= 1u << s_selectedModel;
        if (s_selectedLight >= 0 && s_selectedLight < 32)
            s_taggedLights |= 1u << s_selectedLight;
        if (s_selectedDecal >= 0 && s_selectedDecal < 32)
            s_taggedDecals |= 1u << s_selectedDecal;
        if (s_selectedEmitter >= 0 && s_selectedEmitter < 32)
            s_taggedEmitters |= 1u << s_selectedEmitter;
        s_prefabStatusSet("Tagged the current selection", 1);
    }
    ImGui::SameLine();
    if (ImGui::Button("Clear tags##prefab")) {
        s_taggedModels = 0;
        s_taggedLights = 0;
        s_taggedDecals = 0;
        s_taggedEmitters = 0;
    }
    bool useTags = s_prefabUseTags != 0;
    if (ImGui::Checkbox("capture tagged group##prefab", &useTags))
        s_prefabUseTags = useTags ? 1 : 0;
    ImGui::TextDisabled("tagged: models %d, lights %d, decals %d, emitters %d",
        __builtin_popcount(s_taggedModels), __builtin_popcount(s_taggedLights),
        __builtin_popcount(s_taggedDecals),
        __builtin_popcount(s_taggedEmitters));
    if (ImGui::Button("Save selected as prefab")) {
        gX_I8 slug[128];
        gX_I32 si = 0;
        for (const gX_I8 *cursor = s_prefabName; *cursor && si < 120; cursor++) {
            gX_I8 c = *cursor;
            if (c >= 'A' && c <= 'Z') c = (gX_I8)(c - 'A' + 'a');
            if ((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-'
                || c == '_')
                slug[si++] = c;
            else if (si > 0 && slug[si - 1] != '-')
                slug[si++] = '-';
        }
        if (si == 0) {
            snprintf((char *)slug, sizeof(slug), "prefab");
            si = 6;
        }
        slug[si] = 0;
        if (!DirectoryExists("resources/tools/prefabs"))
            MakeDirectory("resources/tools/prefabs");
        gX_I8 path[320];
        snprintf((char *)path, sizeof(path), "%s/%s.prefab.json",
            "resources/tools/prefabs", (const char *)slug);
        if (s_prefabCapture(gfx, s_prefabName, path, s_prefabRadius,
                s_prefabUseTags))
            s_prefabListRefresh();
    }
    if (!s_prefabPlaceInit) {
        s_prefabPlaceAt = camera.camera3D.target;
        s_prefabPlaceInit = 1;
    }
    ImGui::DragFloat3("place at##prefab", (float *)&s_prefabPlaceAt, 0.1f);
    ImGui::SameLine();
    if (ImGui::SmallButton("view target")) {
        s_prefabPlaceAt = camera.camera3D.target;
    }
    bool arm = s_prefabPlaceArm != 0;
    if (ImGui::Checkbox("place at click##prefab", &arm))
        s_prefabPlaceArm = arm ? 1 : 0;
    ImGui::SameLine();
    ImGui::TextDisabled("next viewport click sets the point");
    if (ImGui::Button("Place prefab")) {
        if (s_prefabSelectedPath[0])
            s_prefabPlace(gfx, s_prefabSelectedPath, s_prefabPlaceAt);
        else
            s_prefabStatusSet("Select or save a prefab first", 0);
    }
    if (s_prefabStatus[0]) {
        if ((*s_prefabStatusOK))
            ImGui::TextColored(ImVec4(0.5f, 0.9f, 0.5f, 1.0f), "%s",
                s_prefabStatus);
        else
            ImGui::TextColored(ImVec4(1.0f, 0.6f, 0.3f, 1.0f), "%s",
                s_prefabStatus);
    }
}
gX_I0 gfx_editor_scene_prefabs_panel(gX_RendererGFX *gfx,
    const GfxScenePrefabsPanelContext *Context)
{
    if (!Context || !Context->PrefabFiles || !Context->PrefabListLoaded
        || !Context->PrefabName || !Context->PrefabSelectedPath
        || !Context->PrefabStatus || !Context->PrefabStatusOK) return;
    s_prefabFiles = Context->PrefabFiles;
    s_prefabListLoaded = Context->PrefabListLoaded;
    s_prefabSelectedPath = Context->PrefabSelectedPath;
    s_prefabSelectedPathCapacity = Context->PrefabSelectedPathCapacity;
    s_prefabName = Context->PrefabName;
    s_prefabNameCapacity = Context->PrefabNameCapacity;
    s_prefabRadius = Context->PrefabRadius ? *Context->PrefabRadius : 8.0f;
    s_prefabPlaceArm = Context->PrefabPlaceArm ? *Context->PrefabPlaceArm : 0;
    s_prefabUseTags = Context->PrefabUseTags ? *Context->PrefabUseTags : 0;
    s_prefabPlaceInit = Context->PrefabPlaceInit ? *Context->PrefabPlaceInit : 0;
    s_prefabPlaceAt = Context->PrefabPlaceAt ? *Context->PrefabPlaceAt
        : (gX_F32v3){0.0f, 0.0f, 0.0f};
    s_prefabStatus = Context->PrefabStatus;
    s_prefabStatusOK = Context->PrefabStatusOK;
    s_taggedModels = Context->TaggedModels ? *Context->TaggedModels : 0;
    s_taggedLights = Context->TaggedLights ? *Context->TaggedLights : 0;
    s_taggedDecals = Context->TaggedDecals ? *Context->TaggedDecals : 0;
    s_taggedEmitters = Context->TaggedEmitters ? *Context->TaggedEmitters : 0;
    s_selectedModel = Context->SelectedModel ? *Context->SelectedModel : -1;
    s_selectedLight = Context->SelectedLight ? *Context->SelectedLight : -1;
    s_selectedDecal = Context->SelectedDecal ? *Context->SelectedDecal : -1;
    s_selectedEmitter = Context->SelectedEmitter ? *Context->SelectedEmitter : -1;
    s_modelBasename = Context->ModelBasename;
    s_prefabCapture = Context->PrefabCapture;
    s_prefabListRefresh = Context->PrefabListRefresh;
    s_prefabPlace = Context->PrefabPlace;
    s_prefabStatusSet = Context->PrefabStatusSet;
    gfx_scene_prefabs_panel(gfx);
    if (Context->PrefabRadius) *Context->PrefabRadius = s_prefabRadius;
    if (Context->PrefabPlaceArm) *Context->PrefabPlaceArm = s_prefabPlaceArm;
    if (Context->PrefabUseTags) *Context->PrefabUseTags = s_prefabUseTags;
    if (Context->PrefabPlaceInit) *Context->PrefabPlaceInit = s_prefabPlaceInit;
    if (Context->PrefabPlaceAt) *Context->PrefabPlaceAt = s_prefabPlaceAt;
    if (Context->TaggedModels) *Context->TaggedModels = s_taggedModels;
    if (Context->TaggedLights) *Context->TaggedLights = s_taggedLights;
    if (Context->TaggedDecals) *Context->TaggedDecals = s_taggedDecals;
    if (Context->TaggedEmitters) *Context->TaggedEmitters = s_taggedEmitters;
    if (Context->SelectedModel) *Context->SelectedModel = s_selectedModel;
    if (Context->SelectedLight) *Context->SelectedLight = s_selectedLight;
    if (Context->SelectedDecal) *Context->SelectedDecal = s_selectedDecal;
    if (Context->SelectedEmitter) *Context->SelectedEmitter = s_selectedEmitter;
}

#endif //gX_ENABLE_RENDERER
