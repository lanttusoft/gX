/**********************************************************************************************
*
*   [gX: src/tools/gfx/texture_panel.cpp]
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

//ai: GX-I194 — procedural texture and material-set panel split out of
//    gfx_editor.cpp. The panel owns its generator/preview state; the shared
//    generators and color edit stay editor services.

#include "raylib.h"
#include "raymath.h"
#include "../../common/types.h"
#if gX_ENABLE_RENDERER == 1
#include "texture_panel.h"
#include "gfx_editor_ui.h"
#include "../../renderer/gfx.h"
#include "../imgui/imgui.h"
#include <stdio.h>
#include <string.h>

//opencode: texture utilities (tooling scope): generator settings, normal
//   and ORM inputs, plus the headless gate flag. Outputs land in the
//   generated-textures folder unless GX_GFX_TEXTURE_DIR redirects them.
static gX_I32 s_texKind = 1;
static gX_I32 s_texWidth = 512;
static gX_I32 s_texHeight = 512;
static gX_F32 s_texParam = 8.0f;
static gX_Color s_texColorA = { 255, 255, 255, 255 };
static gX_Color s_texColorB = { 51, 51, 51, 255 };
static gX_I8 s_texName[128] = {0};
static gX_I8 s_texSource[512] = {0};
static gX_F32 s_texStrength = 2.0f;
static gX_I8 s_ormAo[512] = {0};
static gX_I8 s_ormRough[512] = {0};
static gX_I8 s_ormMetal[512] = {0};
static gX_I8 s_texStatus[640] = {0};
static gX_I1 s_texStatusOK = 0;

//opencode: preview thumbnail — the last generated/baked texture, shown in the
//   Texture tools panel and reloaded only when the path changes.
static Texture2D s_preview;
static const gX_I8 *s_previewPath;
//ai: procedural material sets — one preset selects tint/streak/ORM defaults,
//   every value stays editable, and the set exports albedo/height/roughness/
//   metalness/AO/normal/ORM through the same writer as the texture tools.
static gX_I32 s_materialPreset = 0;
static gX_F32 s_materialStretch = 6.0f;
static gX_F32 s_materialRoughness = 0.30f;
static gX_F32 s_materialMetalness = 1.0f;
static gX_F32 s_materialContrast = 0.45f;
static gX_I32 s_materialSeed = 1;
static gX_Color s_materialTint = { 196, 200, 206, 255 };
static gX_I8 s_materialName[128] = "brushed";

static gX_I0 gfx_texture_status(const char *label, const gX_I8 *path,
    gX_I1 ok)
{
    if (path && path[0])
        snprintf((char *)s_texStatus, sizeof(s_texStatus), "%s %s", label,
            (const char *)path);
    else
        snprintf((char *)s_texStatus, sizeof(s_texStatus), "%s", label);
    s_texStatusOK = ok;
}

static gX_I1 (*s_generate)(gX_I32, gX_I32, gX_I32, gX_F32, gX_Color,
    gX_Color, const gX_I8 *, gX_I8 *, gX_I32);
static gX_I1 (*s_normalFromHeight)(const gX_I8 *, gX_F32, const gX_I8 *,
    gX_I8 *, gX_I32);
static gX_I1 (*s_packOrm)(const gX_I8 *, const gX_I8 *, const gX_I8 *,
    const gX_I8 *, gX_I8 *, gX_I32);
static gX_I1 (*s_materialBrushed)(gX_I32, gX_I32, gX_F32, gX_F32, gX_F32,
    gX_F32, gX_I32, gX_Color, const gX_I8 *, gX_I8 *, gX_I32);
static gX_I1 (*s_colorEdit)(const gX_I8 *, gX_Color *);

gX_I0 gfx_editor_texture_panel(gX_RendererGFX *gfx,
    const GfxTexturePanelContext *Context)
{
    if (!Context) return;
    s_generate = Context->Generate;
    s_normalFromHeight = Context->NormalFromHeight;
    s_packOrm = Context->PackOrm;
    s_materialBrushed = Context->MaterialBrushed;
    s_colorEdit = Context->ColorEdit;
    s_preview = Context->Preview;
    s_previewPath = Context->PreviewPath;
    if (!gfx_ui_domain_section(GX_SETTINGS_UI_DOMAIN_RENDER, (const gX_I8 *)"texture_tools",
            GX_SETTINGS_UI_ADVANCED)) return;
    (void)gfx;
    ImGui::SeparatorText("Texture tools");
    static const gX_I8 *kinds[] = {
        "solid", "checker", "gradient", "radial", "noise", "perlin",
        "cellular", "value" };
    static const gX_I8 *params[] = {
        "params##tex", "cells##tex", "degrees##tex", "density##tex",
        "factor##tex", "scale##tex", "tile##tex", "scale##tex" };
    ImGui::SetNextItemWidth(-1.0f);
    ImGui::Combo("##texKind", &s_texKind, kinds, 8);
    ImGui::SetNextItemWidth(ImGui::GetContentRegionAvail().x * 0.5f);
    ImGui::DragInt("w##texSize", &s_texWidth, 1.0f, 8, 2048);
    ImGui::SameLine();
    ImGui::SetNextItemWidth(-1.0f);
    ImGui::DragInt("h##texSize", &s_texHeight, 1.0f, 8, 2048);
    s_colorEdit("A##texColor", &s_texColorA);
    ImGui::SameLine();
    s_colorEdit("B##texColor", &s_texColorB);
    if (s_texKind != 0) {
        ImGui::SetNextItemWidth(ImGui::GetContentRegionAvail().x * 0.45f);
        ImGui::DragFloat(params[s_texKind], &s_texParam, 0.05f, 0.0f, 64.0f);
        ImGui::SameLine();
    }
    ImGui::SetNextItemWidth(-1.0f);
    ImGui::InputTextWithHint("##texName", "texture name", s_texName,
        sizeof(s_texName));
    if (ImGui::Button("Generate & save##tex")) {
        gX_I8 want[160];
        gX_I8 outgoing[640];
        const gX_I8 *chosen = s_texName[0] ? s_texName : kinds[s_texKind];
        snprintf((char *)want, sizeof(want), "%s", (const char *)chosen);
        if (s_generate(s_texKind, s_texWidth, s_texHeight,
                s_texParam, s_texColorA, s_texColorB, want, outgoing,
                sizeof(outgoing)))
            gfx_texture_status("saved", outgoing, 1);
        else
            gfx_texture_status("generate failed", NULL, 0);
    }
    ImGui::Spacing();
    ImGui::TextDisabled("Normal from height (Sobel on luminance)");
    ImGui::SetNextItemWidth(-1.0f);
    ImGui::InputTextWithHint("##texSource", "source image path", s_texSource,
        sizeof(s_texSource));
    ImGui::SetNextItemWidth(ImGui::GetContentRegionAvail().x * 0.45f);
    ImGui::DragFloat("strength##tex", &s_texStrength, 0.05f, 0.05f, 16.0f);
    ImGui::SameLine();
    if (ImGui::Button("Bake normal##tex")) {
        gX_I8 want[160];
        gX_I8 outgoing[640];
        if (s_texName[0])
            snprintf((char *)want, sizeof(want), "%s_n", s_texName);
        else
            snprintf((char *)want, sizeof(want), "height_normal");
        if (s_texSource[0] && s_normalFromHeight(s_texSource,
                s_texStrength, want, outgoing, sizeof(outgoing)))
            gfx_texture_status("saved", outgoing, 1);
        else
            gfx_texture_status("bake failed (need a loadable source image)",
                NULL, 0);
    }
    ImGui::Spacing();
    ImGui::TextDisabled("ORM pack: R occlusion / G roughness / B metallic");
    ImGui::SetNextItemWidth(-1.0f);
    ImGui::InputTextWithHint("##ormAo", "occlusion image", s_ormAo,
        sizeof(s_ormAo));
    ImGui::SetNextItemWidth(-1.0f);
    ImGui::InputTextWithHint("##ormRough", "roughness image", s_ormRough,
        sizeof(s_ormRough));
    ImGui::SetNextItemWidth(-1.0f);
    ImGui::InputTextWithHint("##ormMetal", "metallic image", s_ormMetal,
        sizeof(s_ormMetal));
    if (ImGui::Button("Pack ORM##tex")) {
        gX_I8 want[160];
        gX_I8 outgoing[640];
        if (s_texName[0])
            snprintf((char *)want, sizeof(want), "%s_orm", s_texName);
        else
            snprintf((char *)want, sizeof(want), "packed_orm");
        if (s_ormAo[0] && s_ormRough[0] && s_ormMetal[0]
            && s_packOrm(s_ormAo, s_ormRough, s_ormMetal, want,
                outgoing, sizeof(outgoing)))
            gfx_texture_status("saved", outgoing, 1);
        else
            gfx_texture_status("pack failed (need three loadable images)",
                NULL, 0);
    }
    ImGui::Spacing();
    ImGui::TextDisabled("Material set: tileable brushed metal");
    static const gX_I8 *materialPresets[] = {
        "brushed steel", "anodized aluminum", "gunmetal", "chrome",
        "copper", "painted metal" };
    static const gX_Color materialTints[] = {
        { 196, 200, 206, 255 }, { 158, 166, 178, 255 },
        { 92, 98, 108, 255 }, { 232, 236, 242, 255 },
        { 196, 124, 84, 255 }, { 70, 110, 140, 255 } };
    static const gX_F32 materialDefaults[][4] = {
        { 6.0f, 0.30f, 1.00f, 0.45f }, { 5.0f, 0.38f, 0.90f, 0.35f },
        { 7.0f, 0.32f, 0.95f, 0.40f }, { 8.0f, 0.08f, 1.00f, 0.25f },
        { 5.0f, 0.26f, 1.00f, 0.50f }, { 4.0f, 0.55f, 0.25f, 0.30f } };
    ImGui::SetNextItemWidth(-1.0f);
    if (ImGui::Combo("##materialPreset", &s_materialPreset, materialPresets,
            6)) {
        s_materialTint = materialTints[s_materialPreset];
        s_materialStretch = materialDefaults[s_materialPreset][0];
        s_materialRoughness = materialDefaults[s_materialPreset][1];
        s_materialMetalness = materialDefaults[s_materialPreset][2];
        s_materialContrast = materialDefaults[s_materialPreset][3];
    }
    s_colorEdit("tint##material", &s_materialTint);
    ImGui::SetNextItemWidth(ImGui::GetContentRegionAvail().x * 0.5f);
    ImGui::DragFloat("stretch##material", &s_materialStretch, 0.1f,
        1.0f, 24.0f);
    ImGui::SameLine();
    ImGui::SetNextItemWidth(-1.0f);
    ImGui::DragFloat("contrast##material", &s_materialContrast, 0.01f,
        0.0f, 1.0f);
    ImGui::SetNextItemWidth(ImGui::GetContentRegionAvail().x * 0.5f);
    ImGui::DragFloat("roughness##material", &s_materialRoughness, 0.01f,
        0.0f, 1.0f);
    ImGui::SameLine();
    ImGui::SetNextItemWidth(-1.0f);
    ImGui::DragFloat("metalness##material", &s_materialMetalness, 0.01f,
        0.0f, 1.0f);
    ImGui::SetNextItemWidth(ImGui::GetContentRegionAvail().x * 0.5f);
    ImGui::InputTextWithHint("##materialName", "material name",
        s_materialName, sizeof(s_materialName));
    ImGui::SameLine();
    ImGui::SetNextItemWidth(-1.0f);
    ImGui::SliderInt("seed##material", &s_materialSeed, 0, 999);
    if (ImGui::Button("Generate material set##tex")) {
        gX_I8 outgoing[640];
        const gX_I8 *stem = s_materialName[0] ? s_materialName
            : (const gX_I8 *)"brushed";
        if (s_materialBrushed(s_texWidth, s_texHeight,
                s_materialStretch, s_materialRoughness, s_materialMetalness,
                s_materialContrast, s_materialSeed, s_materialTint, stem,
                outgoing, sizeof(outgoing)))
            gfx_texture_status("saved set", outgoing, 1);
        else
            gfx_texture_status("material set failed", NULL, 0);
    }
    ImGui::TextDisabled("%s_albedo/height/roughness/metalness/ao/normal/orm",
        s_materialName[0] ? (const char *)s_materialName : "brushed");
    if (s_preview.id > 0) {
        ImGui::SeparatorText("Preview");
        ImGui::Image((ImTextureID)(intptr_t)s_preview.id,
            ImVec2(160.0f, 160.0f));
        ImGui::TextDisabled("%s", (const char *)s_previewPath);
    }
    ImGui::TextDisabled("saved under the generated-textures folder");
    if (s_texStatus[0]) {
        if (s_texStatusOK)
            ImGui::TextColored(ImVec4(0.5f, 0.9f, 0.5f, 1.0f), "%s",
                (const char *)s_texStatus);
        else
            ImGui::TextColored(ImVec4(1.0f, 0.6f, 0.3f, 1.0f), "%s",
                (const char *)s_texStatus);
    }
}
#endif //gX_ENABLE_RENDERER
