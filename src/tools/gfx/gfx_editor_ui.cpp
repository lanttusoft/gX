/**********************************************************************************************
*
*   [gX: src/tools/gfx/gfx_editor_ui.cpp]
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

//ai: GX-I194 — first module split out of gfx_editor.cpp: the Basic/Advanced/
//    Expert gate, the per-domain selector and the first-seen trace cache. The
//    cache stays caller-transparent: panels only ask whether a row is visible.

#include "gfx_editor_ui.h"

#if gX_ENABLE_RENDERER == 1

#include "../imgui/imgui.h"
#include "../../common/log.h"
#include "../../settings.h"

#include <stdlib.h>

//ai: 16 B per row (name + packed level/domain + flags), down from 24 B; the
//    capacity and pointer-keyed identity contract are unchanged.
typedef struct GfxUiTraceRow {
    const gX_I8 *name;
    gX_I16 level;
    gX_I16 domain;
    gX_I1 isLab;
    gX_I1 visible;
} GfxUiTraceRow;

static gX_I0 gfx_ui_trace_log(gX_I1 isLab, const gX_I8 *name,
    gX_Settings_UILevel minimum, gX_I1 visible, gX_I32 domain)
{
    gX_I32 level = (gX_I32)gX_Settings_UILevelEffective();
    if (domain >= 0)
        gX_TraceLog(gX_LOG_INFO,
            "GFX_UI_%s: level=%s name=%s min=%s visible=%d domain=%s",
            isLab ? "LAB" : "SECTION",
            (const char *)gX_Settings_UILevelName(level),
            (const char *)name,
            (const char *)gX_Settings_UILevelName((gX_I32)minimum),
            (gX_I32)visible,
            (const char *)gX_Settings_UIDomainName(domain));
    else
        gX_TraceLog(gX_LOG_INFO,
            "GFX_UI_%s: level=%s name=%s min=%s visible=%d",
            isLab ? "LAB" : "SECTION",
            (const char *)gX_Settings_UILevelName(level),
            (const char *)name,
            (const char *)gX_Settings_UILevelName((gX_I32)minimum),
            (gX_I32)visible);
}

static gX_I0 gfx_ui_trace_ex(gX_I1 isLab, const gX_I8 *name,
    gX_Settings_UILevel minimum, gX_I1 visible, gX_I32 domain)
{
    const gX_I8 *trace = getenv("GX_UI_TRACE");
    if (!trace || !trace[0] || trace[0] == '0') return;
    static GfxUiTraceRow rows[96];
    static gX_U32 rowCount = 0;
    gX_I32 level = (gX_I32)gX_Settings_UILevelEffective();
    for (gX_U32 i = 0; i < rowCount; i++) {
        if (rows[i].isLab != isLab || rows[i].name != name
            || (gX_I32)rows[i].level != level
            || (gX_I32)rows[i].domain != domain) continue;
        if (rows[i].visible == visible) return;
        rows[i].visible = visible;
        gfx_ui_trace_log(isLab, name, minimum, visible, domain);
        return;
    }
    if (rowCount >= sizeof(rows) / sizeof(rows[0])) return;
    rows[rowCount].isLab = isLab;
    rows[rowCount].name = name;
    rows[rowCount].level = (gX_I16)level;
    rows[rowCount].domain = (gX_I16)domain;
    rows[rowCount].visible = visible;
    rowCount++;
    gfx_ui_trace_log(isLab, name, minimum, visible, domain);
}

static gX_I0 gfx_ui_trace(gX_I1 isLab, const gX_I8 *name,
    gX_Settings_UILevel minimum, gX_I1 visible)
{
    gfx_ui_trace_ex(isLab, name, minimum, visible, -1);
}

//ai: editor-local plum/lavender/amber palette; accessible themes stay untouched.
gX_I32 gfx_editor_palette_push(void)
{
    if (settings.uiThemePreset != GX_SETTINGS_UI_THEME_DEFAULT) return 0;
    ImGui::PushStyleColor(ImGuiCol_Text, ImVec4(0.95f, 0.92f, 1.00f, 1.00f));
    ImGui::PushStyleColor(ImGuiCol_TextDisabled, ImVec4(0.74f, 0.70f, 0.86f, 1.00f));
    ImGui::PushStyleColor(ImGuiCol_WindowBg, ImVec4(0.055f, 0.040f, 0.090f, 0.96f));
    ImGui::PushStyleColor(ImGuiCol_ChildBg, ImVec4(0.075f, 0.055f, 0.115f, 0.94f));
    ImGui::PushStyleColor(ImGuiCol_PopupBg, ImVec4(0.070f, 0.050f, 0.110f, 0.98f));
    ImGui::PushStyleColor(ImGuiCol_Border, ImVec4(0.38f, 0.30f, 0.52f, 0.85f));
    ImGui::PushStyleColor(ImGuiCol_FrameBg, ImVec4(0.12f, 0.09f, 0.18f, 0.95f));
    ImGui::PushStyleColor(ImGuiCol_FrameBgHovered, ImVec4(0.18f, 0.13f, 0.27f, 1.00f));
    ImGui::PushStyleColor(ImGuiCol_FrameBgActive, ImVec4(0.24f, 0.17f, 0.34f, 1.00f));
    ImGui::PushStyleColor(ImGuiCol_TitleBg, ImVec4(0.08f, 0.06f, 0.13f, 1.00f));
    ImGui::PushStyleColor(ImGuiCol_TitleBgActive, ImVec4(0.16f, 0.11f, 0.24f, 1.00f));
    ImGui::PushStyleColor(ImGuiCol_MenuBarBg, ImVec4(0.07f, 0.05f, 0.11f, 0.96f));
    ImGui::PushStyleColor(ImGuiCol_CheckMark, ImVec4(0.98f, 0.72f, 0.32f, 1.00f));
    ImGui::PushStyleColor(ImGuiCol_SliderGrab, ImVec4(0.72f, 0.55f, 0.92f, 1.00f));
    ImGui::PushStyleColor(ImGuiCol_SliderGrabActive, ImVec4(0.98f, 0.72f, 0.32f, 1.00f));
    ImGui::PushStyleColor(ImGuiCol_Button, ImVec4(0.20f, 0.14f, 0.30f, 1.00f));
    ImGui::PushStyleColor(ImGuiCol_ButtonHovered, ImVec4(0.28f, 0.20f, 0.40f, 1.00f));
    ImGui::PushStyleColor(ImGuiCol_ButtonActive, ImVec4(0.38f, 0.27f, 0.52f, 1.00f));
    ImGui::PushStyleColor(ImGuiCol_Header, ImVec4(0.20f, 0.15f, 0.30f, 1.00f));
    ImGui::PushStyleColor(ImGuiCol_HeaderHovered, ImVec4(0.28f, 0.21f, 0.40f, 1.00f));
    ImGui::PushStyleColor(ImGuiCol_HeaderActive, ImVec4(0.36f, 0.26f, 0.50f, 1.00f));
    ImGui::PushStyleColor(ImGuiCol_Separator, ImVec4(0.45f, 0.36f, 0.62f, 0.70f));
    ImGui::PushStyleColor(ImGuiCol_Tab, ImVec4(0.14f, 0.10f, 0.21f, 1.00f));
    ImGui::PushStyleColor(ImGuiCol_TabHovered, ImVec4(0.24f, 0.17f, 0.34f, 1.00f));
    ImGui::PushStyleColor(ImGuiCol_TabSelected, ImVec4(0.30f, 0.21f, 0.44f, 1.00f));
    ImGui::PushStyleColor(ImGuiCol_TabSelectedOverline, ImVec4(0.98f, 0.72f, 0.32f, 1.00f));
    ImGui::PushStyleColor(ImGuiCol_TabDimmedSelected, ImVec4(0.20f, 0.15f, 0.30f, 1.00f));
    ImGui::PushStyleColor(ImGuiCol_ScrollbarBg, ImVec4(0.06f, 0.045f, 0.09f, 0.60f));
    ImGui::PushStyleColor(ImGuiCol_ScrollbarGrab, ImVec4(0.32f, 0.24f, 0.44f, 0.90f));
    ImGui::PushStyleColor(ImGuiCol_ScrollbarGrabHovered, ImVec4(0.42f, 0.32f, 0.56f, 1.00f));
    ImGui::PushStyleColor(ImGuiCol_ScrollbarGrabActive, ImVec4(0.52f, 0.40f, 0.68f, 1.00f));
    ImGui::PushStyleColor(ImGuiCol_NavHighlight, ImVec4(1.00f, 0.78f, 0.40f, 1.00f));
    ImGui::PushStyleColor(ImGuiCol_TextSelectedBg, ImVec4(0.38f, 0.28f, 0.54f, 0.60f));
    return 33;
}

gX_I0 gfx_editor_palette_pop(gX_I32 count)
{
    if (count > 0) ImGui::PopStyleColor(count);
}

gX_I1 gfx_ui_section(const gX_I8 *name, gX_Settings_UILevel minimum)
{
    gX_I1 visible = gX_Settings_UILevelAllows(minimum);
    gfx_ui_trace(0, name, minimum, visible);
    return visible;
}

gX_I1 gfx_ui_domain_section(gX_Settings_UIDomain domain,
    const gX_I8 *name, gX_Settings_UILevel minimum)
{
    gX_I1 visible = gX_Settings_UILevelAllowsDomain(domain, minimum);
    gfx_ui_trace_ex(0, name, minimum, visible, (gX_I32)domain);
    return visible;
}

gX_I0 gfx_ui_domain_selector(gX_Settings_UIDomain domain,
    const gX_I8 *label, gX_I32 *value)
{
    static const gX_I8 *items[] = {
        "Global", "Basic", "Advanced", "Expert"};
    gX_I32 index = (*value >= GX_SETTINGS_UI_BASIC
        && *value < GX_SETTINGS_UI_LEVEL_COUNT) ? *value + 1 : 0;
    if (ImGui::Combo(label, &index, items, 4)) {
        *value = index - 1;
        settings.dirtyFlag = 1;
    }
    const gX_I8 *trace = getenv("GX_UI_DOMAIN_TRACE");
    static gX_I1 traced[GX_SETTINGS_UI_DOMAIN_COUNT] = {0};
    gX_I1 *tracedDomain = (domain >= 0 && domain < GX_SETTINGS_UI_DOMAIN_COUNT)
        ? &traced[domain] : &traced[0];
    if (trace && trace[0] && trace[0] != '0' && !*tracedDomain) {
        *tracedDomain = 1;
        ImVec2 tmin = ImGui::GetItemRectMin();
        ImVec2 tmax = ImGui::GetItemRectMax();
        gX_TraceLog(gX_LOG_INFO,
            "GFX_UI_DOMAIN_SELECTOR: domain=%s rect=(%.0f,%.0f,%.0f,%.0f)",
            (const char *)gX_Settings_UIDomainName((gX_I32)domain),
            tmin.x, tmin.y, tmax.x, tmax.y);
    }
}

gX_I1 gfx_ui_lab(const gX_I8 *label, gX_Settings_UILevel minimum)
{
    gX_I1 visible = gX_Settings_UILevelAllows(minimum);
    gfx_ui_trace(1, label, minimum, visible);
    return visible;
}

//[ai: idea=GX-I266, reason="keep authoring index widgets inside valid array bounds"]
gX_I1 gfx_ui_index_slider(const gX_I8 *label, gX_I32 *value,
    gX_I32 minimum, gX_I32 maximum)
{
    gX_I32 original;
    gX_I32 current;
    gX_I32 edited;
    gX_I1 changed = 0;
    if (!label || !value || maximum < minimum) return 0;
    original = *value;
    current = original;
    if (current < minimum) current = minimum;
    if (current > maximum) current = maximum;
    if (current != original) changed = 1;
    edited = current;
    if (ImGui::SliderInt(label, &edited, minimum, maximum, "%d",
            ImGuiSliderFlags_AlwaysClamp))
        changed = 1;
    if (edited < minimum) edited = minimum;
    if (edited > maximum) edited = maximum;
    if (edited != current) changed = 1;
    *value = edited;
    return changed;
}

gX_I0 gfx_ui_level_selector(gX_I0)
{
    gX_Settings_UILevel effective = gX_Settings_UILevelEffective();
    if (gX_Settings_UILevelOverrideActive()) {
        ImGui::TextDisabled("UI level: %s (GX_UI_LEVEL)",
            (const char *)gX_Settings_UILevelName(effective));
        if (effective == GX_SETTINGS_UI_BASIC)
            ImGui::TextDisabled("Basic keeps scene, transform, materials, lights, camera and quality; Advanced unlocks labs and tuning.");
        return;
    }
    ImGui::TextDisabled("UI level");
    for (gX_I32 level = GX_SETTINGS_UI_BASIC;
         level < GX_SETTINGS_UI_LEVEL_COUNT; level++) {
        if (level != GX_SETTINGS_UI_BASIC) ImGui::SameLine();
        if (ImGui::RadioButton((const char *)gX_Settings_UILevelName(level),
                settings.uiLevel == level)) {
            settings.uiLevel = level;
            settings.dirtyFlag = 1;
        }
    }
    if (effective == GX_SETTINGS_UI_BASIC)
        ImGui::TextDisabled("Basic keeps scene, transform, materials, lights, camera and quality; Advanced unlocks labs and tuning.");
    ImGui::Separator();
}

#endif //gX_ENABLE_RENDERER
