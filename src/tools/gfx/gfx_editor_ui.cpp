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
