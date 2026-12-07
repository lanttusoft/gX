/*
  SPDX-License-Identifier: GPL-3.0-or-later
  Copyright (c) 2026 lanttu, opencode

  This file is part of gX.
  gX is free software: you can redistribute it and/or modify it under the
  terms of the GNU General Public License as published by the Free Software
  Foundation, either version 3 of the License, or (at your option) any later
  version.
  gX is distributed in the hope that it will be useful, but WITHOUT ANY
  WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
  FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
  details.
  You should have received a copy of the GNU General Public License along with
  gX. If not, see <https://www.gnu.org/licenses/>.
*/

//ai: GX-I193 — implementation of the typed property/section layer.

#include "imgui_property.h"

#include "../../common/log.h"

#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>

static gX_I1 s_trace = 0;
static gX_I1 s_traceInit = 0;
static gX_I32 s_tier = GX_TOOLS_UI_TIER_EXPERT;
static gX_F32 s_labelWidth = 160.0f;
static gX_F32 s_controlWidth = 0.0f;
static gX_I8 s_sectionStack[4][64];
static gX_I32 s_sectionDepth = 0;

static gX_I1 gX_Tools_UI_TraceEnabled(gX_I0)
{
    if (!s_traceInit) {
        const char *hook = getenv("GX_T_UI_TRACE");
        s_traceInit = 1;
        s_trace = hook && hook[0] == '1';
    }
    return s_trace;
}

static const char *gX_Tools_UI_SectionId(gX_I0)
{
    return s_sectionDepth > 0 ? s_sectionStack[s_sectionDepth - 1] : "-";
}

gX_I0 gX_Tools_UI_SetTier(gX_I32 tier)
{
    if (tier < GX_TOOLS_UI_TIER_BASIC) tier = GX_TOOLS_UI_TIER_BASIC;
    if (tier > GX_TOOLS_UI_TIER_EXPERT) tier = GX_TOOLS_UI_TIER_EXPERT;
    s_tier = tier;
}

gX_I32 gX_Tools_UI_GetTier(gX_I0)
{
    return s_tier;
}

gX_I0 gX_Tools_UI_Form_Begin(const char *id, gX_F32 labelWidth,
    gX_F32 controlWidth)
{
    s_labelWidth = labelWidth > 0.0f ? labelWidth : 160.0f;
    s_controlWidth = controlWidth;
    s_sectionDepth = 0;
    if (!gX_Tools_UI_TraceEnabled()) return;
    ImVec2 position = ImGui::GetWindowPos();
    ImVec2 size = ImGui::GetWindowSize();
    gX_TraceLog(gX_LOG_NOTICE,
        "UI_FORM: id=%s label=%.1f control=%.1f window=%.1f,%.1f,%.1f,%.1f",
        id && id[0] ? id : "-", s_labelWidth, s_controlWidth,
        position.x, position.y, position.x + size.x, position.y + size.y);
}

gX_I0 gX_Tools_UI_Form_End(gX_I0)
{
    s_sectionDepth = 0;
    s_controlWidth = 0.0f;
}

gX_I1 gX_Tools_UI_Section_Begin(const char *id, const char *label,
    gX_I32 tier, gX_I1 defaultOpen)
{
    if (!id || !id[0]) return 0;
    if (tier > s_tier) return 0;
    ImGui::PushID(id);
    ImGuiTreeNodeFlags flags = defaultOpen
        ? ImGuiTreeNodeFlags_DefaultOpen : ImGuiTreeNodeFlags_None;
    gX_I1 open = ImGui::CollapsingHeader(
        label && label[0] ? label : id, flags) ? 1 : 0;
    if (gX_Tools_UI_TraceEnabled())
        gX_TraceLog(gX_LOG_NOTICE,
            "UI_SECTION: id=%s label=\"%s\" tier=%d open=%d",
            id, label && label[0] ? label : id, tier, open);
    if (!open) {
        ImGui::PopID();
        return 0;
    }
    if (s_sectionDepth < 4) {
        snprintf((char *)s_sectionStack[s_sectionDepth],
            sizeof(s_sectionStack[s_sectionDepth]), "%s", id);
        s_sectionDepth++;
    }
    return 1;
}

gX_I0 gX_Tools_UI_Section_End(gX_I0)
{
    if (s_sectionDepth > 0) s_sectionDepth--;
    ImGui::PopID();
}

static gX_Tools_UI_RowResult gX_Tools_UI_RowFloatImpl(const char *id,
    const char *label, gX_F32 *value, gX_I1 drag, gX_F32 speed,
    gX_F32 minimum, gX_F32 maximum, const char *format, gX_F32 resetValue,
    const char *tooltip)
{
    gX_Tools_UI_RowResult result = {0};
    if (!value) return result;
    ImGui::PushID(id && id[0] ? id : (label && label[0] ? label : "row"));
    if (label && label[0]) {
        ImGui::TextUnformatted(label);
        ImGui::SameLine(s_labelWidth);
    }
    if (s_controlWidth > 0.0f) ImGui::SetNextItemWidth(s_controlWidth);
    const char *fmt = format && format[0] ? format : "%.3f";
    bool changed = drag
        ? ImGui::DragFloat("##value", value, speed, minimum, maximum, fmt)
        : ImGui::SliderFloat("##value", value, minimum, maximum, fmt);
    result.changed = changed ? 1 : 0;
    result.hovered = ImGui::IsItemHovered() ? 1 : 0;
    result.active = ImGui::IsItemActive() ? 1 : 0;
    ImVec2 minimumRect = ImGui::GetItemRectMin();
    ImVec2 maximumRect = ImGui::GetItemRectMax();
    if (tooltip && tooltip[0] && result.hovered)
        ImGui::SetTooltip("%s", tooltip);
    if (!std::isnan(resetValue) && ImGui::BeginPopupContextItem("##reset")) {
        if (ImGui::MenuItem("Reset to default")) {
            *value = resetValue;
            result.changed = 1;
            result.reset = 1;
        }
        ImGui::EndPopup();
    }
    if (gX_Tools_UI_TraceEnabled())
        gX_TraceLog(gX_LOG_NOTICE,
            "UI_ROW: section=%s id=%s kind=%s label=\"%s\" value=%.6g "
            "changed=%d reset=%d hovered=%d active=%d "
            "rect=%.1f,%.1f,%.1f,%.1f",
            gX_Tools_UI_SectionId(), id && id[0] ? id : "-",
            drag ? "float-drag" : "float", label && label[0] ? label : "",
            *value, result.changed, result.reset, result.hovered,
            result.active, minimumRect.x, minimumRect.y,
            maximumRect.x, maximumRect.y);
    ImGui::PopID();
    return result;
}

gX_Tools_UI_RowResult gX_Tools_UI_RowFloat(const char *id,
    const char *label, gX_F32 *value, gX_F32 minimum, gX_F32 maximum,
    const char *format, gX_F32 resetValue, const char *tooltip)
{
    return gX_Tools_UI_RowFloatImpl(id, label, value, 0, 0.0f,
        minimum, maximum, format, resetValue, tooltip);
}

gX_Tools_UI_RowResult gX_Tools_UI_RowFloatDrag(const char *id,
    const char *label, gX_F32 *value, gX_F32 speed, gX_F32 minimum,
    gX_F32 maximum, const char *format, gX_F32 resetValue,
    const char *tooltip)
{
    return gX_Tools_UI_RowFloatImpl(id, label, value, 1, speed,
        minimum, maximum, format, resetValue, tooltip);
}

gX_Tools_UI_RowResult gX_Tools_UI_RowBool(const char *id,
    const char *label, gX_I1 *value, gX_I1 resetValue, const char *tooltip)
{
    gX_Tools_UI_RowResult result = {0};
    if (!value) return result;
    ImGui::PushID(id && id[0] ? id : (label && label[0] ? label : "row"));
    bool checked = *value != 0;
    bool changed = ImGui::Checkbox(
        label && label[0] ? label : "##value", &checked);
    if (changed) {
        *value = checked ? 1 : 0;
        result.changed = 1;
    }
    result.hovered = ImGui::IsItemHovered() ? 1 : 0;
    result.active = ImGui::IsItemActive() ? 1 : 0;
    ImVec2 minimumRect = ImGui::GetItemRectMin();
    ImVec2 maximumRect = ImGui::GetItemRectMax();
    if (tooltip && tooltip[0] && result.hovered)
        ImGui::SetTooltip("%s", tooltip);
    if (ImGui::BeginPopupContextItem("##reset")) {
        if (ImGui::MenuItem("Reset to default")) {
            *value = resetValue;
            result.changed = 1;
            result.reset = 1;
        }
        ImGui::EndPopup();
    }
    if (gX_Tools_UI_TraceEnabled())
        gX_TraceLog(gX_LOG_NOTICE,
            "UI_ROW: section=%s id=%s kind=bool label=\"%s\" value=%d "
            "changed=%d reset=%d hovered=%d active=%d "
            "rect=%.1f,%.1f,%.1f,%.1f",
            gX_Tools_UI_SectionId(), id && id[0] ? id : "-",
            label && label[0] ? label : "", *value, result.changed,
            result.reset, result.hovered, result.active, minimumRect.x,
            minimumRect.y, maximumRect.x, maximumRect.y);
    ImGui::PopID();
    return result;
}
