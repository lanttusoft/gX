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

//ai: GX-I193 — generic function-pointer row core and typed leaves.

#include "imgui_property.h"

#include "../../common/log.h"
#include "../editor/editor_commands.h"

#include <cfloat>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>

static gX_I1 s_trace = 0;
static gX_I1 s_traceInit = 0;
static gX_I1 s_tuning = 0;
static gX_I1 s_tuningInit = 0;
static gX_I32 s_tier = GX_TOOLS_UI_TIER_EXPERT;
static gX_F32 s_labelWidth = 160.0f;
static gX_F32 s_controlWidth = 0.0f;
static gX_I8 s_sectionStack[4][64];
static gX_I32 s_sectionDepth = 0;
static gX_Tools_UI_Node *s_nodes = NULL;
static gX_I32 s_nodeCapacity = 0;
static gX_I32 s_nodeCount = 0;
static gX_I32 s_nodeParent = -1;
static gX_I32 s_formNode = -1;
static gX_I32 s_nodeStack[4] = {-1, -1, -1, -1};
static gX_I1 s_formActive = 0;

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

gX_I0 gX_Tools_UI_SetTuning(gX_I1 enabled)
{
    s_tuningInit = 1;
    s_tuning = enabled ? 1 : 0;
}

gX_I1 gX_Tools_UI_GetTuning(gX_I0)
{
    if (!s_tuningInit) {
        const char *hook = getenv("GX_T_UI_TUNING");
        s_tuningInit = 1;
        s_tuning = hook && hook[0] == '1';
    }
    return s_tuning;
}

gX_I0 gX_Tools_UI_Tree_Attach(gX_Tools_UI_Node *nodes, gX_I32 capacity)
{
    s_nodes = capacity > 0 ? nodes : NULL;
    s_nodeCapacity = s_nodes ? capacity : 0;
    s_nodeCount = 0;
    s_nodeParent = -1;
    s_formNode = -1;
    for (gX_I32 i = 0; i < 4; i++) s_nodeStack[i] = -1;
}

gX_I0 gX_Tools_UI_Tree_Detach(gX_I0)
{
    s_nodes = NULL;
    s_nodeCapacity = 0;
    s_nodeCount = 0;
    s_nodeParent = -1;
    s_formNode = -1;
}

gX_I32 gX_Tools_UI_Tree_Count(gX_I0)
{
    return s_nodeCount;
}

const gX_Tools_UI_Node *gX_Tools_UI_Tree_At(gX_I32 index)
{
    if (!s_nodes || index < 0 || index >= s_nodeCount) return NULL;
    return &s_nodes[index];
}

gX_I0 gX_Tools_UI_Tree_Walk(gX_Tools_UI_TreeVisitor visitor, gX_I0 *user)
{
    if (!visitor || !s_nodes) return;
    for (gX_I32 i = 0; i < s_nodeCount; i++)
        visitor(&s_nodes[i], i, user);
}

static gX_I32 gX_Tools_UI_TreeRecord(gX_I32 kind, const char *id,
    const char *label, gX_I32 tier)
{
    if (!s_nodes || s_nodeCount >= s_nodeCapacity) return -1;
    gX_I32 index = s_nodeCount++;
    gX_Tools_UI_Node *node = &s_nodes[index];
    node->id = id;
    node->label = label;
    node->kind = kind;
    node->parent = s_nodeParent;
    node->tier = tier;
    node->depth = s_nodeParent >= 0 && s_nodeParent < index
        ? s_nodes[s_nodeParent].depth + 1 : 0;
    return index;
}

gX_I0 gX_Tools_UI_Form_Begin(const char *id, gX_F32 labelWidth,
    gX_F32 controlWidth)
{
    if (s_formActive) {
        gX_TraceLog(gX_LOG_WARNING, "UI_FORM: nested form ignored");
        return;
    }
    ImGui::PushID(id && id[0] ? id : "form");
    s_formActive = 1;
    s_labelWidth = labelWidth > 0.0f ? labelWidth : 160.0f;
    s_controlWidth = controlWidth;
    s_sectionDepth = 0;
    s_nodeCount = 0;
    s_nodeParent = -1;
    s_formNode = gX_Tools_UI_TreeRecord(GX_TOOLS_UI_NODE_FORM, id, id, 0);
    s_nodeParent = s_formNode;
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
    if (!s_formActive) return;
    s_sectionDepth = 0;
    s_nodeParent = -1;
    s_controlWidth = 0.0f;
    ImGui::PopID();
    s_formActive = 0;
}

gX_I1 gX_Tools_UI_Section_Begin(const char *id, const char *label,
    gX_I32 tier, gX_I1 defaultOpen)
{
    if (!id || !id[0]) return 0;
    if (tier > s_tier) return 0;
    if (s_sectionDepth >= 4) {
        if (gX_Tools_UI_TraceEnabled())
            gX_TraceLog(gX_LOG_WARNING,
                "UI_SECTION: depth limit rejected id=%s", id);
        return 0;
    }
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
    snprintf((char *)s_sectionStack[s_sectionDepth],
        sizeof(s_sectionStack[s_sectionDepth]), "%s", id);
    gX_I32 node = gX_Tools_UI_TreeRecord(
        GX_TOOLS_UI_NODE_SECTION, id, label, tier);
    s_nodeStack[s_sectionDepth] = node;
    s_sectionDepth++;
    if (node >= 0) s_nodeParent = node;
    return 1;
}

gX_I0 gX_Tools_UI_Section_End(gX_I0)
{
    if (s_sectionDepth > 0) s_sectionDepth--;
    s_nodeParent = s_sectionDepth > 0
        ? s_nodeStack[s_sectionDepth - 1] : s_formNode;
    ImGui::PopID();
}

gX_Tools_UI_RowResult gX_Tools_UI_Row(gX_Tools_UI_RowSpec *spec,
    const gX_Tools_UI_RowOps *ops)
{
    gX_Tools_UI_RowResult result = {0};
    if (!spec || !ops || !ops->draw) return result;
    if (spec->tier > s_tier) return result;
    ImGui::PushID(spec->id && spec->id[0] ? spec->id : "row");
    if (spec->label && spec->label[0]) {
        ImGui::TextUnformatted(spec->label);
        ImGui::SameLine(s_labelWidth);
    }
    gX_Tools_UI_RowLayout layout = {s_labelWidth, s_controlWidth};
    gX_Tools_UI_TreeRecord(GX_TOOLS_UI_NODE_ROW, spec->id, spec->label,
        spec->tier);
    gX_I1 changed = ops->draw(spec, &layout) ? 1 : 0;
    ImVec2 minimumRect = ImGui::GetItemRectMin();
    ImVec2 maximumRect = ImGui::GetItemRectMax();
    result.hovered = ImGui::IsItemHovered() ? 1 : 0;
    result.active = ImGui::IsItemActive() ? 1 : 0;
    if (spec->tooltip && spec->tooltip[0] && result.hovered)
        ImGui::SetTooltip("%s", spec->tooltip);
    if (spec->resettable && ops->reset
        && ImGui::BeginPopupContextItem("##reset")) {
        if (ImGui::MenuItem("Reset to default")) {
            if (ops->reset(spec)) {
                changed = 1;
                result.reset = 1;
            }
        }
        ImGui::EndPopup();
    }
    if (ops->extras && ops->extras(spec)) changed = 1;
    result.changed = changed;
    if (gX_Tools_UI_TraceEnabled()) {
        char text[192] = "-";
        if (ops->format) ops->format(spec, text, sizeof(text));
        const char *scale = spec->range.scale == GX_TOOLS_UI_SCALE_LOG
            ? "log" : "linear";
        gX_TraceLog(gX_LOG_NOTICE,
            "UI_ROW: section=%s id=%s kind=%s label=\"%s\" value=\"%s\" "
            "changed=%d reset=%d hovered=%d active=%d range=%.6g,%.6g "
            "default=%.6g scale=%s flags=%d rect=%.1f,%.1f,%.1f,%.1f",
            gX_Tools_UI_SectionId(), spec->id && spec->id[0] ? spec->id : "-",
            ops->kind && ops->kind[0] ? ops->kind : "custom",
            spec->label && spec->label[0] ? spec->label : "", text,
            result.changed, result.reset, result.hovered, result.active,
            spec->range.minimum, spec->range.maximum,
            spec->range.defaultValue, scale, spec->range.flags,
            minimumRect.x, minimumRect.y, maximumRect.x, maximumRect.y);
    }
    if (changed && ops->changed) ops->changed(spec);
    ImGui::PopID();
    return result;
}

typedef struct gX_Tools_UI_FloatState {
    const char *format;
    gX_I1 drag;
    gX_F32 speed;
} gX_Tools_UI_FloatState;

static gX_I1 gX_Tools_UI_TuningRow(gX_Tools_UI_RowSpec *row)
{
    gX_F32 *value = (gX_F32 *)row->value;
    if (!value) return 0;
    gX_F32 minimum = row->range.minimum;
    gX_F32 maximum = row->range.maximum;
    gX_I1 unbounded = (row->range.flags & GX_TOOLS_UI_RANGE_UNBOUNDED) != 0;
    gX_I1 logarithmic = row->range.scale == GX_TOOLS_UI_SCALE_LOG;
    if (gX_Tools_UI_TraceEnabled())
        gX_TraceLog(gX_LOG_NOTICE,
            "UI_BUTTON_ROW: section=%s id=%s "
            "actions=-1,-.1,-.01,C,+.01,+.1,+1,x2,/2,x10,/10,0,1,neg,inv",
            gX_Tools_UI_SectionId(),
            row->id && row->id[0] ? row->id : "-");
    ImGuiTreeNodeFlags flags = (ImGuiTreeNodeFlags)(
        ImGuiTreeNodeFlags_DefaultOpen | ImGuiTreeNodeFlags_SpanAvailWidth);
    if (!ImGui::TreeNodeEx("##tuning", flags)) return 0;
    typedef struct gX_Tools_UI_TuningAction {
        const char *label;
        gX_I32 kind;
        gX_F32 operand;
    } gX_Tools_UI_TuningAction;
    enum {
        GX_TUNING_ADD = 0, GX_TUNING_MUL, GX_TUNING_SET,
        GX_TUNING_NEG, GX_TUNING_INV, GX_TUNING_RESET
    };
    static const gX_Tools_UI_TuningAction actions[] = {
        {"-1", GX_TUNING_ADD, -1.0f},
        {"-.1", GX_TUNING_ADD, -0.1f},
        {"-.01", GX_TUNING_ADD, -0.01f},
        {"C", GX_TUNING_RESET, 0.0f},
        {"+.01", GX_TUNING_ADD, 0.01f},
        {"+.1", GX_TUNING_ADD, 0.1f},
        {"+1", GX_TUNING_ADD, 1.0f},
        {"x2", GX_TUNING_MUL, 2.0f},
        {"/2", GX_TUNING_MUL, 0.5f},
        {"x10", GX_TUNING_MUL, 10.0f},
        {"/10", GX_TUNING_MUL, 0.1f},
        {"0", GX_TUNING_SET, 0.0f},
        {"1", GX_TUNING_SET, 1.0f},
        {"neg", GX_TUNING_NEG, 0.0f},
        {"inv", GX_TUNING_INV, 0.0f}
    };
    gX_I1 changed = 0;
    gX_I32 count = (gX_I32)(sizeof(actions) / sizeof(actions[0]));
    for (gX_I32 i = 0; i < count; i++) {
        if (i == 8) ImGui::NewLine();
        else if (i > 0) ImGui::SameLine();
        if (!ImGui::SmallButton(actions[i].label)) continue;
        gX_F32 next = *value;
        switch (actions[i].kind) {
            case GX_TUNING_ADD: next += actions[i].operand; break;
            case GX_TUNING_MUL: next *= actions[i].operand; break;
            case GX_TUNING_SET: next = actions[i].operand; break;
            case GX_TUNING_NEG: next = -next; break;
            case GX_TUNING_INV:
                if (fabsf(next) > 0.001f) next = 1.0f / next;
                break;
            case GX_TUNING_RESET:
                if (std::isnan(row->range.defaultValue)) continue;
                next = row->range.defaultValue;
                break;
            default: break;
        }
        if (!unbounded) {
            if (logarithmic && minimum <= 0.0f) minimum = 0.0001f;
            if (next < minimum) next = minimum;
            if (next > maximum) next = maximum;
        }
        if (next != *value) {
            *value = next;
            changed = 1;
            if (gX_Tools_UI_TraceEnabled())
                gX_TraceLog(gX_LOG_NOTICE,
                    "UI_BUTTON: section=%s id=%s action=%s changed=1",
                    gX_Tools_UI_SectionId(),
                    row->id && row->id[0] ? row->id : "-",
                    actions[i].label);
        }
    }
    ImGui::TreePop();
    return changed;
}

static gX_I1 gX_Tools_UI_FloatDraw(gX_Tools_UI_RowSpec *row,
    const gX_Tools_UI_RowLayout *layout)
{
    gX_F32 *value = (gX_F32 *)row->value;
    gX_Tools_UI_FloatState *state = (gX_Tools_UI_FloatState *)row->user;
    if (!value || !state) return 0;
    if (layout->controlWidth > 0.0f)
        ImGui::SetNextItemWidth(layout->controlWidth);
    gX_F32 minimum = row->range.minimum;
    gX_F32 maximum = row->range.maximum;
    gX_I1 unbounded = (row->range.flags & GX_TOOLS_UI_RANGE_UNBOUNDED) != 0;
    gX_I1 logarithmic = row->range.scale == GX_TOOLS_UI_SCALE_LOG;
    if (logarithmic && minimum <= 0.0f) logarithmic = 0;
    if (logarithmic && maximum <= minimum) maximum = minimum * 10.0f;
    gX_I1 clamped = 0;
    if (logarithmic && *value < minimum) {
        *value = minimum;
        clamped = 1;
    }
    const char *format = state->format ? state->format : "%.3f";
    ImGuiSliderFlags flags = (ImGuiSliderFlags)(logarithmic
        ? ImGuiSliderFlags_Logarithmic : 0);
    gX_I1 edited = 0;
    if (unbounded) {
        edited = ImGui::DragFloat("##value", value,
            state->speed > 0.0f ? state->speed : 0.01f,
            -FLT_MAX, FLT_MAX, format) ? 1 : 0;
    } else if (state->drag) {
        flags = (ImGuiSliderFlags)(flags | ImGuiSliderFlags_AlwaysClamp);
        edited = ImGui::DragFloat("##value", value,
            state->speed > 0.0f ? state->speed : 0.01f,
            minimum, maximum, format, flags) ? 1 : 0;
    } else {
        flags = (ImGuiSliderFlags)(flags | ImGuiSliderFlags_AlwaysClamp);
        edited = ImGui::SliderFloat("##value", value, minimum, maximum,
            format, flags) ? 1 : 0;
    }
    return edited || clamped;
}

static gX_I1 gX_Tools_UI_FloatReset(gX_Tools_UI_RowSpec *row)
{
    gX_F32 *value = (gX_F32 *)row->value;
    if (!value || std::isnan(row->range.defaultValue)) return 0;
    *value = row->range.defaultValue;
    return 1;
}

static gX_I0 gX_Tools_UI_FloatFormat(gX_Tools_UI_RowSpec *row,
    char *out, size_t size)
{
    gX_F32 *value = (gX_F32 *)row->value;
    snprintf(out, size, "%.6g", value ? *value : 0.0f);
}

static gX_I1 gX_Tools_UI_FloatExtras(gX_Tools_UI_RowSpec *row)
{
    if (!(row->range.flags & GX_TOOLS_UI_RANGE_TUNING)) return 0;
    if (!gX_Tools_UI_GetTuning()) return 0;
    return gX_Tools_UI_TuningRow(row);
}

static const gX_Tools_UI_RowOps gX_Tools_UI_FloatOps = {
    "float", gX_Tools_UI_FloatDraw, gX_Tools_UI_FloatExtras,
    gX_Tools_UI_FloatReset, gX_Tools_UI_FloatFormat, NULL
};

static gX_Tools_UI_RowResult gX_Tools_UI_FloatRow(const char *id,
    const char *label, gX_F32 *value, const gX_Tools_UI_Range *range,
    const char *format, gX_I1 drag, gX_F32 speed, const char *tooltip)
{
    gX_Tools_UI_FloatState state = {
        format, drag, speed > 0.0f ? speed : 0.01f
    };
    gX_Tools_UI_RowSpec spec = {
        id, label, tooltip, 0, 0, {0}, value, &state
    };
    if (range) spec.range = *range;
    spec.resettable = !std::isnan(spec.range.defaultValue);
    return gX_Tools_UI_Row(&spec, &gX_Tools_UI_FloatOps);
}

gX_Tools_UI_RowResult gX_Tools_UI_RowFloatRange(const char *id,
    const char *label, gX_F32 *value, const gX_Tools_UI_Range *range,
    const char *format, const char *tooltip)
{
    return gX_Tools_UI_FloatRow(id, label, value, range, format, 0,
        0.01f, tooltip);
}

gX_Tools_UI_RowResult gX_Tools_UI_RowFloat(const char *id,
    const char *label, gX_F32 *value, gX_F32 minimum, gX_F32 maximum,
    const char *format, gX_F32 resetValue, const char *tooltip)
{
    gX_Tools_UI_Range range = {
        minimum, maximum, resetValue,
        GX_TOOLS_UI_SCALE_LINEAR, GX_TOOLS_UI_RANGE_CLAMP
    };
    return gX_Tools_UI_FloatRow(id, label, value, &range, format, 0,
        0.01f, tooltip);
}

gX_Tools_UI_RowResult gX_Tools_UI_RowFloatDrag(const char *id,
    const char *label, gX_F32 *value, gX_F32 speed, gX_F32 minimum,
    gX_F32 maximum, const char *format, gX_F32 resetValue,
    const char *tooltip)
{
    gX_Tools_UI_Range range = {
        minimum, maximum, resetValue,
        GX_TOOLS_UI_SCALE_LINEAR, GX_TOOLS_UI_RANGE_CLAMP
    };
    return gX_Tools_UI_FloatRow(id, label, value, &range, format, 1,
        speed, tooltip);
}

typedef struct gX_Tools_UI_BoolState {
    gX_I1 defaultValue;
} gX_Tools_UI_BoolState;

static gX_I1 gX_Tools_UI_BoolDraw(gX_Tools_UI_RowSpec *row,
    const gX_Tools_UI_RowLayout *)
{
    gX_I1 *value = (gX_I1 *)row->value;
    if (!value) return 0;
    gX_I1 checked = *value != 0;
    if (!ImGui::Checkbox("##value", &checked)) return 0;
    *value = checked ? 1 : 0;
    return 1;
}

static gX_I1 gX_Tools_UI_BoolReset(gX_Tools_UI_RowSpec *row)
{
    gX_Tools_UI_BoolState *state = (gX_Tools_UI_BoolState *)row->user;
    gX_I1 *value = (gX_I1 *)row->value;
    if (!value || !state) return 0;
    *value = state->defaultValue;
    return 1;
}

static gX_I0 gX_Tools_UI_BoolFormat(gX_Tools_UI_RowSpec *row,
    char *out, size_t size)
{
    gX_I1 *value = (gX_I1 *)row->value;
    snprintf(out, size, "%d", value && *value ? 1 : 0);
}

static const gX_Tools_UI_RowOps gX_Tools_UI_BoolOps = {
    "bool", gX_Tools_UI_BoolDraw, NULL,
    gX_Tools_UI_BoolReset, gX_Tools_UI_BoolFormat, NULL
};

gX_Tools_UI_RowResult gX_Tools_UI_RowBool(const char *id,
    const char *label, gX_I1 *value, gX_I1 resetValue, const char *tooltip)
{
    gX_Tools_UI_BoolState state = {resetValue};
    gX_Tools_UI_RowSpec spec = {
        id, label, tooltip, 0, 1, {0}, value, &state
    };
    return gX_Tools_UI_Row(&spec, &gX_Tools_UI_BoolOps);
}

gX_Tools_UI_RowResult gX_Tools_UI_ButtonRow(const char *id,
    const char *label, const gX_Tools_UI_Action *actions, gX_I32 count)
{
    gX_Tools_UI_RowResult result = {0};
    if (!actions || count <= 0) return result;
    ImGui::PushID(id && id[0] ? id : "actions");
    if (label && label[0]) {
        ImGui::TextUnformatted(label);
        ImGui::SameLine(s_labelWidth);
    }
    gX_I32 changed = 0;
    char list[192] = {0};
    size_t used = 0;
    for (gX_I32 i = 0; i < count; i++) {
        const gX_Tools_UI_Action *action = &actions[i];
        const char *actionId = action->id && action->id[0]
            ? action->id : (action->label ? action->label : "action");
        if (used < sizeof(list) - 1) {
            int written = snprintf(list + used, sizeof(list) - used,
                "%s%s", used ? "," : "", actionId);
            if (written > 0) used += (size_t)written;
        }
        gX_I1 enabled = action->commandId && action->commandId[0]
            ? gX_EditorCommands_Enabled(action->commandId)
            : (action->enabled ? action->enabled(action->user) : 1);
        if (i > 0) ImGui::SameLine();
        ImGui::PushID(actionId);
        ImGui::BeginDisabled(!enabled);
        if (ImGui::Button(action->label && action->label[0]
                ? action->label : actionId)) {
            gX_I1 ran = 0;
            if (action->commandId && action->commandId[0])
                ran = gX_EditorCommands_Run(action->commandId);
            else if (action->run) {
                action->run(action->user);
                ran = 1;
            }
            if (ran) changed = 1;
            if (gX_Tools_UI_TraceEnabled())
                gX_TraceLog(gX_LOG_NOTICE,
                    "UI_ACTION: section=%s row=%s id=%s command=%s "
                    "enabled=%d changed=%d",
                    gX_Tools_UI_SectionId(), id && id[0] ? id : "-",
                    actionId,
                    action->commandId ? action->commandId : "-",
                    enabled, ran);
        }
        ImGui::EndDisabled();
        ImGui::PopID();
    }
    ImGui::PopID();
    gX_Tools_UI_TreeRecord(GX_TOOLS_UI_NODE_ACTION_ROW, id, label, 0);
    if (gX_Tools_UI_TraceEnabled())
        gX_TraceLog(gX_LOG_NOTICE,
            "UI_ACTION_ROW: section=%s id=%s count=%d actions=%s",
            gX_Tools_UI_SectionId(), id && id[0] ? id : "-",
            count, list);
    result.changed = changed ? 1 : 0;
    return result;
}

typedef struct gX_Tools_UI_IntState {
    const char *format;
} gX_Tools_UI_IntState;

static gX_I1 gX_Tools_UI_IntDraw(gX_Tools_UI_RowSpec *row,
    const gX_Tools_UI_RowLayout *layout)
{
    gX_I32 *value = (gX_I32 *)row->value;
    gX_Tools_UI_IntState *state = (gX_Tools_UI_IntState *)row->user;
    if (!value || !state) return 0;
    if (layout->controlWidth > 0.0f)
        ImGui::SetNextItemWidth(layout->controlWidth);
    return ImGui::SliderInt("##value", value, (gX_I32)row->range.minimum,
        (gX_I32)row->range.maximum,
        state->format ? state->format : "%d",
        ImGuiSliderFlags_AlwaysClamp) ? 1 : 0;
}

static gX_I1 gX_Tools_UI_IntReset(gX_Tools_UI_RowSpec *row)
{
    gX_I32 *value = (gX_I32 *)row->value;
    if (!value) return 0;
    *value = (gX_I32)row->range.defaultValue;
    return 1;
}

static gX_I0 gX_Tools_UI_IntFormat(gX_Tools_UI_RowSpec *row,
    char *out, size_t size)
{
    gX_I32 *value = (gX_I32 *)row->value;
    snprintf(out, size, "%d", value ? *value : 0);
}

static const gX_Tools_UI_RowOps gX_Tools_UI_IntOps = {
    "int", gX_Tools_UI_IntDraw, NULL,
    gX_Tools_UI_IntReset, gX_Tools_UI_IntFormat, NULL
};

gX_Tools_UI_RowResult gX_Tools_UI_RowInt(const char *id,
    const char *label, gX_I32 *value, gX_I32 minimum, gX_I32 maximum,
    const char *format, gX_I32 resetValue, const char *tooltip)
{
    gX_Tools_UI_IntState state = {format ? format : "%d"};
    gX_Tools_UI_RowSpec spec = {
        id, label, tooltip, 0, 1,
        {(gX_F32)minimum, (gX_F32)maximum, (gX_F32)resetValue,
            GX_TOOLS_UI_SCALE_LINEAR, GX_TOOLS_UI_RANGE_CLAMP},
        value, &state
    };
    return gX_Tools_UI_Row(&spec, &gX_Tools_UI_IntOps);
}

typedef struct gX_Tools_UI_EnumState {
    const char *const *items;
    gX_I32 count;
    gX_I32 defaultValue;
} gX_Tools_UI_EnumState;

static gX_I1 gX_Tools_UI_EnumDraw(gX_Tools_UI_RowSpec *row,
    const gX_Tools_UI_RowLayout *layout)
{
    gX_I32 *value = (gX_I32 *)row->value;
    gX_Tools_UI_EnumState *state = (gX_Tools_UI_EnumState *)row->user;
    if (!value || !state || !state->items || state->count <= 0) return 0;
    if (layout->controlWidth > 0.0f)
        ImGui::SetNextItemWidth(layout->controlWidth);
    if (!ImGui::Combo("##value", value, state->items, state->count))
        return 0;
    if (*value < 0) *value = 0;
    if (*value >= state->count) *value = state->count - 1;
    return 1;
}

static gX_I1 gX_Tools_UI_EnumReset(gX_Tools_UI_RowSpec *row)
{
    gX_I32 *value = (gX_I32 *)row->value;
    gX_Tools_UI_EnumState *state = (gX_Tools_UI_EnumState *)row->user;
    if (!value || !state || state->count <= 0) return 0;
    *value = state->defaultValue;
    if (*value < 0) *value = 0;
    if (*value >= state->count) *value = state->count - 1;
    return 1;
}

static gX_I0 gX_Tools_UI_EnumFormat(gX_Tools_UI_RowSpec *row,
    char *out, size_t size)
{
    gX_I32 *value = (gX_I32 *)row->value;
    gX_Tools_UI_EnumState *state = (gX_Tools_UI_EnumState *)row->user;
    if (!value || !state || !state->items || *value < 0
        || *value >= state->count)
        snprintf(out, size, "?");
    else
        snprintf(out, size, "%s",
            state->items[*value] ? state->items[*value] : "?");
}

static const gX_Tools_UI_RowOps gX_Tools_UI_EnumOps = {
    "enum", gX_Tools_UI_EnumDraw, NULL,
    gX_Tools_UI_EnumReset, gX_Tools_UI_EnumFormat, NULL
};

gX_Tools_UI_RowResult gX_Tools_UI_RowEnum(const char *id,
    const char *label, gX_I32 *value, const char *const *items,
    gX_I32 count, gX_I32 resetValue, const char *tooltip)
{
    gX_Tools_UI_EnumState state = {
        items, count > 0 ? count : 0, resetValue
    };
    gX_Tools_UI_RowSpec spec = {
        id, label, tooltip, 0, 1,
        {0.0f, (gX_F32)(count > 0 ? count - 1 : 0), (gX_F32)resetValue,
            GX_TOOLS_UI_SCALE_LINEAR, GX_TOOLS_UI_RANGE_CLAMP},
        value, &state
    };
    return gX_Tools_UI_Row(&spec, &gX_Tools_UI_EnumOps);
}

gX_I0 gX_Tools_UI_DirectionToSpherical(const gX_F32v3 *direction,
    gX_F32 *azimuth, gX_F32 *elevation)
{
    if (!azimuth || !elevation) return;
    *azimuth = 0.0f;
    *elevation = 0.0f;
    if (!direction) return;
    gX_F32 length = sqrtf(direction->x * direction->x
        + direction->y * direction->y + direction->z * direction->z);
    if (length <= 0.0001f) return;
    *azimuth = atan2f(direction->z, direction->x) * 57.29578f;
    *elevation = asinf(direction->y / length) * 57.29578f;
}

gX_I0 gX_Tools_UI_DirectionFromSpherical(gX_F32 azimuth, gX_F32 elevation,
    gX_F32v3 *direction)
{
    if (!direction) return;
    gX_F32 h = azimuth * 0.01745329f;
    gX_F32 v = elevation * 0.01745329f;
    direction->x = cosf(h) * cosf(v);
    direction->y = sinf(v);
    direction->z = sinf(h) * cosf(v);
}

static gX_I0 gX_Tools_UI_DirectionNormalize(gX_F32v3 *direction)
{
    gX_F32 length = sqrtf(direction->x * direction->x
        + direction->y * direction->y + direction->z * direction->z);
    if (length <= 0.0001f) return;
    direction->x /= length;
    direction->y /= length;
    direction->z /= length;
}

typedef struct gX_Tools_UI_DirectionState {
    gX_I32 *mode;
    gX_I1 normalize;
    gX_F32v3 defaultDirection;
} gX_Tools_UI_DirectionState;

static gX_I1 gX_Tools_UI_DirectionDraw(gX_Tools_UI_RowSpec *row,
    const gX_Tools_UI_RowLayout *layout)
{
    gX_F32v3 *direction = (gX_F32v3 *)row->value;
    gX_Tools_UI_DirectionState *state =
        (gX_Tools_UI_DirectionState *)row->user;
    if (!direction || !state) return 0;
    if (layout->controlWidth > 0.0f)
        ImGui::SetNextItemWidth(layout->controlWidth);
    gX_I32 mode = state->mode && *state->mode == GX_TOOLS_UI_DIRECTION_CARTESIAN
        ? 1 : 0;
    gX_I1 modeChanged = ImGui::Combo("##mode", &mode,
        "Spherical\0Cartesian\0") ? 1 : 0;
    if (modeChanged && state->mode) *state->mode = mode;
    gX_I1 changed = 0;
    ImGui::Indent(layout->labelWidth);
    if (layout->controlWidth > 0.0f)
        ImGui::SetNextItemWidth(layout->controlWidth);
    if (mode == 0) {
        gX_F32 azimuth = 0.0f;
        gX_F32 elevation = 0.0f;
        gX_Tools_UI_DirectionToSpherical(direction, &azimuth, &elevation);
        gX_I1 edited = 0;
        if (ImGui::SliderFloat("##azimuth", &azimuth, -180.0f, 180.0f,
                "az %.1f")) edited = 1;
        if (layout->controlWidth > 0.0f)
            ImGui::SetNextItemWidth(layout->controlWidth);
        if (ImGui::SliderFloat("##elevation", &elevation, -90.0f, 90.0f,
                "el %.1f")) edited = 1;
        if (edited) {
            gX_Tools_UI_DirectionFromSpherical(azimuth, elevation, direction);
            changed = 1;
        }
    } else {
        if (ImGui::DragFloat3("##xyz", &direction->x, 0.01f,
                -1.0f, 1.0f)) changed = 1;
    }
    if (changed && state->normalize)
        gX_Tools_UI_DirectionNormalize(direction);
    ImGui::Unindent(layout->labelWidth);
    return changed;
}

static gX_I1 gX_Tools_UI_DirectionReset(gX_Tools_UI_RowSpec *row)
{
    gX_Tools_UI_DirectionState *state =
        (gX_Tools_UI_DirectionState *)row->user;
    gX_F32v3 *direction = (gX_F32v3 *)row->value;
    if (!direction || !state) return 0;
    *direction = state->defaultDirection;
    if (state->normalize) gX_Tools_UI_DirectionNormalize(direction);
    return 1;
}

static gX_I0 gX_Tools_UI_DirectionFormat(gX_Tools_UI_RowSpec *row,
    char *out, size_t size)
{
    gX_F32v3 *direction = (gX_F32v3 *)row->value;
    gX_Tools_UI_DirectionState *state =
        (gX_Tools_UI_DirectionState *)row->user;
    gX_F32 azimuth = 0.0f;
    gX_F32 elevation = 0.0f;
    gX_Tools_UI_DirectionToSpherical(direction, &azimuth, &elevation);
    snprintf(out, size, "h=%.1f v=%.1f x=%.3f y=%.3f z=%.3f mode=%s",
        azimuth, elevation,
        direction ? direction->x : 0.0f,
        direction ? direction->y : 0.0f,
        direction ? direction->z : 0.0f,
        state && state->mode
            && *state->mode == GX_TOOLS_UI_DIRECTION_CARTESIAN
            ? "cartesian" : "spherical");
}

static const gX_Tools_UI_RowOps gX_Tools_UI_DirectionOps = {
    "direction", gX_Tools_UI_DirectionDraw, NULL,
    gX_Tools_UI_DirectionReset, gX_Tools_UI_DirectionFormat, NULL
};

gX_Tools_UI_RowResult gX_Tools_UI_RowDirection(const char *id,
    const char *label, gX_F32v3 *direction, gX_I32 *mode, gX_I1 normalize,
    gX_F32v3 defaultDirection, const char *tooltip)
{
    gX_Tools_UI_DirectionState state = {mode, normalize, defaultDirection};
    gX_Tools_UI_RowSpec spec = {
        id, label, tooltip, 0, 1, {0}, direction, &state
    };
    return gX_Tools_UI_Row(&spec, &gX_Tools_UI_DirectionOps);
}
