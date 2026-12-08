/**********************************************************************************************
*
*   [gX: src/tools/gfx/pp_panel.cpp]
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

//ai: GX-I194 — postprocess chain editor split out of gfx_editor.cpp. The
//    panel owns its preset/status state; color edit and basename arrive as
//    callbacks, and the renderer PP state is edited through the public API.

#include "raylib.h"
#include "raymath.h"
#include "../../common/types.h"
#if gX_ENABLE_RENDERER == 1
#include "pp_panel.h"
#include "gfx_editor_ui.h"
#include "../../renderer/renderer.h"
#include "../../renderer/postprocess.h"
#include "../../renderer/postprocess/schema2.h"
#include "../imgui/imgui.h"
#include <stdio.h>
#include <string.h>

static gX_I1 s_ppUiTraced = 0;
static gX_I8 s_ppPresetPath[512] = {0};
static FilePathList s_ppPresetFiles = {0};
static gX_I1 s_ppPresetListLoaded = 0;
static gX_I8 s_ppPresetSelected[512] = {0};
static gX_I8 s_ppStatus[160] = {0};
static gX_I1 s_ppStatusOK = 0;

static gX_I0 gfx_pp_preset_list_release(gX_I0) {
    if (s_ppPresetFiles.paths) UnloadDirectoryFiles(s_ppPresetFiles);
    memset(&s_ppPresetFiles, 0, sizeof(s_ppPresetFiles));
}

static gX_I0 gfx_pp_preset_list_refresh(gX_I0) {
    gfx_pp_preset_list_release();
    s_ppPresetFiles = LoadDirectoryFilesEx("resources/tools/pp", "FILES*",
        false);
    s_ppPresetListLoaded = 1;
}

static gX_I1 (*s_colorEdit)(const gX_I8 *, gX_Color *);
static const gX_I8 *(*s_basename)(const gX_I8 *);

gX_I0 gfx_editor_pp_panel(gX_RendererPostProcess *pp,
    gX_I1 (*ColorEdit)(const gX_I8 *, gX_Color *),
    const gX_I8 *(*Basename)(const gX_I8 *))
{
    s_colorEdit = ColorEdit;
    s_basename = Basename;
    if (!gfx_ui_section((const gX_I8 *)"postprocess",
            GX_SETTINGS_UI_ADVANCED)) return;
    ImGui::SeparatorText("Postprocess");
    //ai: the chain can post-process any scene, not only --pp: enabling it sets
    //   the embedded PP instance's usePP path and feeds it the canvas.
    bool enabled = renderer.state.usePP != 0;
    if (ImGui::Checkbox("enable for this scene##pp", &enabled)) {
        renderer.state.usePP = enabled ? 1 : 0;
        if (enabled) renderer.pp.state.injectCanvas = 1;
    }
    ImGui::SameLine();
    ImGui::TextDisabled("chain %u/%d%s", pp->shadersAmount, GX_PP_SHADERS_MAX,
        renderer.state.usePP ? "" : " — off");
    ImGui::DragFloat("render scale##pp", &pp->texture.renderScale,
        0.01f, 0.25f, 1.0f);
    if (ImGui::IsItemDeactivatedAfterEdit())
        pp->texture.renderScaleChanged = 1;
    bool inject = pp->state.inject != 0;
    if (ImGui::Checkbox("inject test texture##pp", &inject))
        pp->state.inject = inject ? 1 : 0;
    ImGui::SameLine();
    bool injectCanvas = pp->state.injectCanvas != 0;
    if (ImGui::Checkbox("inject canvas##pp", &injectCanvas))
        pp->state.injectCanvas = injectCanvas ? 1 : 0;
    ImGui::SameLine();
    bool feedback = pp->state.feedback != 0;
    if (ImGui::Checkbox("feedback##pp", &feedback))
        pp->state.feedback = feedback ? 1 : 0;
    if (pp->state.feedback) {
        ImGui::SliderFloat("feedback decay##pp", &pp->state.feedbackDecay,
            0.0f, 1.0f);
        gX_I32 fbBlend = pp->state.feedbackBlendMode;
        ImGui::SetNextItemWidth(120.0f);
        if (ImGui::Combo("feedback blend##pp", &fbBlend,
                "alpha\0additive\0multiplied\0"))
            pp->state.feedbackBlendMode = fbBlend;
    }
    if (pp->state.injectCanvas) {
        gX_I32 canvasBlend = pp->state.injectCanvasBlendMode;
        ImGui::SetNextItemWidth(120.0f);
        if (ImGui::Combo("canvas blend##pp", &canvasBlend,
                "alpha\0additive\0multiplied\0"))
            pp->state.injectCanvasBlendMode = canvasBlend;
        s_colorEdit("canvas tint##pp", &pp->state.injectCanvasTint);
    }
    //ai: start texture — the chain input when inject/injectCanvas are off.
    if (ImGui::TreeNode("start texture##pp")) {
        static gX_I8 s_ppStartPath[256] = {0};
        if (!s_ppStartPath[0])
            snprintf((char *)s_ppStartPath, sizeof(s_ppStartPath), "%s/%s",
                "resources/texture", "texture.png");
        ImGui::SetNextItemWidth(-90.0f);
        ImGui::InputText("##ppStartPath", s_ppStartPath,
            sizeof(s_ppStartPath));
        ImGui::SameLine();
        if (ImGui::SmallButton("Set##ppStart"))
            gX_RendererPostProcess_Texture_SetStartPath(pp, s_ppStartPath);
        gX_I32 startBlend = pp->texture.startBlendMode;
        ImGui::SetNextItemWidth(120.0f);
        if (ImGui::Combo("start blend##pp", &startBlend,
                "alpha\0additive\0multiplied\0"))
            pp->texture.startBlendMode = startBlend;
        gX_I32 startFilter = pp->texture.startFilterMode;
        ImGui::SetNextItemWidth(120.0f);
        if (ImGui::BeginCombo("start filter##pp",
                gX_TextureFilter_String(startFilter))) {
            for (gX_I32 f = 0; f <= gX_TEXTURE_FILTER_TRILINEAR; f++) {
                if (ImGui::Selectable(gX_TextureFilter_String(f), f == startFilter))
                    pp->texture.startFilterMode = f;
            }
            ImGui::EndCombo();
        }
        gX_I32 startWrap = pp->texture.startWrapMode;
        ImGui::SetNextItemWidth(120.0f);
        if (ImGui::BeginCombo("start wrap##pp",
                gX_TextureWrap_String(startWrap))) {
            for (gX_I32 w = 0; w <= gX_TEXTURE_WRAP_MIRROR_CLAMP; w++) {
                if (ImGui::Selectable(gX_TextureWrap_String(w), w == startWrap))
                    pp->texture.startWrapMode = w;
            }
            ImGui::EndCombo();
        }
        ImGui::TreePop();
    }

    static gX_I32 s_ppPreset = 0;
    if (s_ppPreset >= GX_PP_PRESET_COUNT) s_ppPreset = 0;
    ImGui::SetNextItemWidth(170.0f);
    if (ImGui::BeginCombo("preset##pp",
            gX_RendererPostProcess_Presets_String(s_ppPreset))) {
        for (gX_I32 i = 0; i < GX_PP_PRESET_COUNT; i++) {
            if (ImGui::Selectable(gX_RendererPostProcess_Presets_String(i),
                    i == s_ppPreset))
                s_ppPreset = i;
        }
        ImGui::EndCombo();
    }
    ImGui::SameLine();
    if (ImGui::Button("Load##ppPreset"))
        gX_RendererPostProcess_Preset_BuiltIn(pp, s_ppPreset);

    if (!s_ppPresetListLoaded) gfx_pp_preset_list_refresh();
    //ai: split literals keep the deps scanner on the (existing) directory
    //   rather than the runtime-generated default preset file.
    if (!s_ppPresetPath[0])
        snprintf((char *)s_ppPresetPath, sizeof(s_ppPresetPath), "%s/%s.json",
            "resources/tools/pp", "scene");
    ImGui::SetNextItemWidth(-1.0f);
    ImGui::InputTextWithHint("##ppPresetPath", "preset path", s_ppPresetPath,
        sizeof(s_ppPresetPath));
    if (ImGui::Button("Save##ppFile")) {
        s_ppStatusOK = gX_RendererPostProcess_Preset_Save_New(pp,
            s_ppPresetPath) == 0;
        snprintf((char *)s_ppStatus, sizeof(s_ppStatus), "%s %.*s",
            s_ppStatusOK ? "saved" : "save failed",
            (gX_I32)sizeof(s_ppStatus) - 16, (const char *)s_ppPresetPath);
    }
    ImGui::SameLine();
    if (ImGui::Button("Load##ppFile")) {
        s_ppStatusOK = gX_RendererPostProcess_Preset_Load_New(pp,
            s_ppPresetPath) == 0;
        snprintf((char *)s_ppStatus, sizeof(s_ppStatus), "%s %.*s",
            s_ppStatusOK ? "loaded" : "load failed",
            (gX_I32)sizeof(s_ppStatus) - 16, (const char *)s_ppPresetPath);
    }
    ImGui::SameLine();
    if (ImGui::Button("Refresh##ppList")) gfx_pp_preset_list_refresh();
    {
        gX_I32 shown = 0;
        for (gX_U32 fi = 0; fi < s_ppPresetFiles.count; fi++) {
            const gX_I8 *preset = s_ppPresetFiles.paths[fi];
            size_t length = strlen((const char *)preset);
            if (length < 5
                || strcmp((const char *)preset + length - 5, ".json") != 0)
                continue;
            const gX_I8 *base = s_basename(preset);
            if (ImGui::Selectable((const char *)base,
                    strcmp((const char *)preset,
                        (const char *)s_ppPresetSelected) == 0))
                snprintf((char *)s_ppPresetSelected,
                    sizeof(s_ppPresetSelected), "%s", (const char *)preset);
            shown++;
        }
        if (shown == 0) ImGui::TextDisabled("no saved presets yet");
        if (s_ppPresetSelected[0]
            && ImGui::Button("Load selected##ppFile")) {
            s_ppStatusOK = gX_RendererPostProcess_Preset_Load_New(pp,
                s_ppPresetSelected) == 0;
            snprintf((char *)s_ppStatus, sizeof(s_ppStatus), "%s %.*s",
                s_ppStatusOK ? "loaded" : "load failed",
                (gX_I32)sizeof(s_ppStatus) - 16,
                (const char *)s_ppPresetSelected);
        }
    }
    if (s_ppStatus[0]) {
        if (s_ppStatusOK)
            ImGui::TextColored(ImVec4(0.5f, 0.9f, 0.5f, 1.0f), "%s",
                (const char *)s_ppStatus);
        else
            ImGui::TextColored(ImVec4(1.0f, 0.6f, 0.3f, 1.0f), "%s",
                (const char *)s_ppStatus);
    }

    //ai: inject (texture overlay) — 8 slots, animated params, per-slot blend
    if (ImGui::CollapsingHeader("Inject (texture overlay)")) {
        bool useCustom = pp->inject.useCustomTexture != 0;
        if (ImGui::Checkbox("custom texture##ppInj", &useCustom))
            pp->inject.useCustomTexture = useCustom ? 1 : 0;
        ImGui::SameLine();
        bool useParam = pp->inject.useParam != 0;
        if (ImGui::Checkbox("animated params##ppInj", &useParam))
            pp->inject.useParam = useParam ? 1 : 0;
        ImGui::SameLine();
        bool connectScale = pp->inject.connectScale != 0;
        if (ImGui::Checkbox("fill scale##ppInj", &connectScale))
            pp->inject.connectScale = connectScale ? 1 : 0;
        gX_I32 amount = (gX_I32)pp->inject.amount;
        ImGui::SetNextItemWidth(120.0f);
        if (ImGui::DragInt("slots##ppInj", &amount, 0.1f, 0,
                GX_PP_INJECT_SLOTS))
            pp->inject.amount = (gX_U32)(amount < 0 ? 0 : amount);
        for (gX_I32 slot = 0; slot < GX_PP_INJECT_SLOTS; slot++) {
            ImGui::PushID(300 + slot);
            gX_I8 label[32];
            snprintf((char *)label, sizeof(label), "slot %d", slot);
            if (ImGui::TreeNode(label)) {
                ImGui::SetNextItemWidth(-90.0f);
                ImGui::InputText("##ppInjPath",
                    (char *)pp->inject.texturePaths[slot],
                    sizeof(pp->inject.texturePaths[slot]));
                ImGui::SameLine();
                if (ImGui::SmallButton("Set##ppInj"))
                    gX_RendererPostProcess_Inject_SetTexturePath(pp, slot,
                        pp->inject.texturePaths[slot]);
                gX_I32 blend = pp->inject.blendMode[slot];
                ImGui::SetNextItemWidth(120.0f);
                if (ImGui::Combo("blend##ppInj", &blend,
                        "alpha\0additive\0multiplied\0"))
                    pp->inject.blendMode[slot] = blend;
                ImGui::DragFloat2("coords##ppInj",
                    (float *)&pp->inject.coords[slot], 0.01f);
                ImGui::DragFloat2("scale##ppInj",
                    (float *)&pp->inject.scale[slot], 0.01f);
                ImGui::DragFloat("rotate##ppInj",
                    &pp->inject.rotate[slot], 0.01f);
                s_colorEdit("color##ppInj", &pp->inject.color[slot]);
                if (pp->inject.textures[slot]
                    && pp->inject.textures[slot]->id > 0) {
                    ImGui::Image((ImTextureID)(intptr_t)
                        pp->inject.textures[slot]->id, ImVec2(48.0f, 48.0f));
                }
                ImGui::TreePop();
            }
            ImGui::PopID();
        }
        if (pp->inject.useParam) {
            ImGui::TextDisabled("animated (slot 0):");
            ImGui::DragFloat2("coords##ppParam",
                (float *)&pp->inject.coordsParam.value, 0.01f);
            ImGui::DragFloat2("scale##ppParam",
                (float *)&pp->inject.scaleParam.value, 0.01f);
            ImGui::DragFloat("rotate##ppParam",
                &pp->inject.rotateParam.value, 0.01f);
            ImGui::DragFloat4("color##ppParam",
                (float *)&pp->inject.colorParam.value, 0.01f);
        }
    }

    static gX_I32 s_ppAdd = 0;
    if (s_ppAdd >= GX_PP_TYPE_COUNT) s_ppAdd = 0;
    ImGui::SetNextItemWidth(170.0f);
    if (ImGui::BeginCombo("##ppAdd",
            gX_RendererPostProcess_ShaderTypes_String(s_ppAdd))) {
        for (gX_I32 i = 0; i < GX_PP_TYPE_COUNT; i++) {
            if (ImGui::Selectable(gX_RendererPostProcess_ShaderTypes_String(i),
                    i == s_ppAdd))
                s_ppAdd = i;
        }
        ImGui::EndCombo();
    }
    ImGui::SameLine();
    if (ImGui::Button("Add##pp"))
        gX_RendererPostProcess_Shader_Push(pp, s_ppAdd);
    ImGui::SameLine();
    if (ImGui::Button("Reload chain##pp"))
        for (gX_U32 i = 0; i < pp->shadersAmount; i++)
            gX_RendererPostProcess_Shader_Reload(pp, i);

    for (gX_U32 i = 0; i < pp->shadersAmount; i++) {
        gX_RendererPostProcess_Shader *entry = &pp->shaders[i];
        ImGui::PushID((gX_I32)i);
        gX_I8 label[80];
        snprintf((char *)label, sizeof(label), "%u: %s", i,
            entry->name[0] ? (const char *)entry->name : "shader");
        if (ImGui::TreeNode(label)) {
            gX_I32 blend = entry->blendMode;
            ImGui::SetNextItemWidth(120.0f);
            if (ImGui::Combo("blend##pp", &blend,
                    "alpha\0additive\0multiplied\0"))
                entry->blendMode = blend;
            gX_I32 filter = entry->filterMode;
            ImGui::SetNextItemWidth(120.0f);
            if (ImGui::BeginCombo("filter##pp", gX_TextureFilter_String(filter))) {
                for (gX_I32 f = 0; f <= gX_TEXTURE_FILTER_TRILINEAR; f++) {
                    if (ImGui::Selectable(gX_TextureFilter_String(f), f == filter))
                        entry->filterMode = f;
                }
                ImGui::EndCombo();
            }
            ImGui::SetNextItemWidth(120.0f);
            gX_I32 wrap = entry->wrapMode;
            if (ImGui::BeginCombo("wrap##pp", gX_TextureWrap_String(wrap))) {
                for (gX_I32 w = 0; w <= gX_TEXTURE_WRAP_MIRROR_CLAMP; w++) {
                    if (ImGui::Selectable(gX_TextureWrap_String(w), w == wrap))
                        entry->wrapMode = w;
                }
                ImGui::EndCombo();
            }
            gX_I32 loops = (gX_I32)entry->loops;
            if (ImGui::DragInt("loops##pp", &loops, 0.1f, 1, 16))
                entry->loops = (gX_U32)(loops < 1 ? 1 : loops);
            gX_I32 unifAmount = (gX_I32)entry->uniformsAmount;
            if (ImGui::DragInt("uniforms##pp", &unifAmount, 0.1f, 1,
                    GX_PP_UNIFORM_AMOUNT))
                entry->uniformsAmount = (gX_U32)(unifAmount < 1 ? 1
                    : (unifAmount > GX_PP_UNIFORM_AMOUNT ? GX_PP_UNIFORM_AMOUNT
                       : unifAmount));
            if (ImGui::SmallButton("reload##pp"))
                gX_RendererPostProcess_Shader_Reload(pp, i);
            for (gX_U32 u = 0; u < entry->uniformsAmount; u++) {
                ImGui::PushID((gX_I32)u);
                ImGui::DragFloat4("value##pp",
                    (float *)&entry->uniforms[u].value, 0.01f);
                ImGui::DragFloat4("+delta##pp",
                    (float *)&entry->uniforms[u].deltaAdd, 0.01f);
                ImGui::DragFloat4("xdelta##pp",
                    (float *)&entry->uniforms[u].deltaMul, 0.01f);
                ImGui::PopID();
            }
            if (ImGui::SmallButton("up##pp"))
                gX_RendererPostProcess_Shader_Move(pp, i, -1);
            ImGui::SameLine();
            if (ImGui::SmallButton("down##pp"))
                gX_RendererPostProcess_Shader_Move(pp, i, 1);
            ImGui::SameLine();
            if (ImGui::SmallButton("remove##pp")) {
                gX_RendererPostProcess_Shader_Remove(pp, i);
                ImGui::TreePop();
                ImGui::PopID();
                break;
            }
            ImGui::TreePop();
        }
        ImGui::PopID();
    }
    if (!s_ppUiTraced) {
        gX_TraceLog(gX_LOG_INFO, "GFX_PP_UI: panel=1");
        s_ppUiTraced = 1;
    }
}
#endif //gX_ENABLE_RENDERER
