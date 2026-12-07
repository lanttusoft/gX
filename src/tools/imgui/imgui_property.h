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

#ifndef GX_IMGUI_PROPERTY_H
#define GX_IMGUI_PROPERTY_H

//ai: GX-I193 — typed property rows and sections over ImGui. This is a
//    component layer, not a second toolkit: ImGui still owns widgets, input
//    and draw lists; the layer owns the label column, stable row IDs,
//    tooltips, reset, ranges, section state and the UI trace. Set
//    GX_T_UI_TRACE=1 for the geometry trace and GX_T_UI_TUNING=1 to summon
//    the numeric tuning row.

#include "imgui.h"
#include "../../common/types.h"

#ifdef __cplusplus

enum gX_Tools_UI_Tier {
    GX_TOOLS_UI_TIER_BASIC = 0,
    GX_TOOLS_UI_TIER_ADVANCED = 1,
    GX_TOOLS_UI_TIER_EXPERT = 2
};

enum gX_Tools_UI_Scale {
    GX_TOOLS_UI_SCALE_LINEAR = 0,
    GX_TOOLS_UI_SCALE_LOG = 1
};

enum gX_Tools_UI_DirectionMode {
    GX_TOOLS_UI_DIRECTION_SPHERICAL = 0,
    GX_TOOLS_UI_DIRECTION_CARTESIAN = 1
};

// Range behaviour. CLAMP is the default (slider); UNBOUNDED uses a drag with
// no clamp; TUNING arms the summonable numeric action row.
#define GX_TOOLS_UI_RANGE_CLAMP      (1 << 0)
#define GX_TOOLS_UI_RANGE_UNBOUNDED  (1 << 1)
#define GX_TOOLS_UI_RANGE_TUNING     (1 << 2)

typedef struct gX_Tools_UI_Range {
    gX_F32 minimum;
    gX_F32 maximum;
    gX_F32 defaultValue;
    gX_I32 scale;
    gX_I32 flags;
} gX_Tools_UI_Range;

typedef struct gX_Tools_UI_RowResult {
    gX_I1 changed;
    gX_I1 reset;
    gX_I1 hovered;
    gX_I1 active;
} gX_Tools_UI_RowResult;

typedef struct gX_Tools_UI_RowLayout {
    gX_F32 labelWidth;
    gX_F32 controlWidth;
} gX_Tools_UI_RowLayout;

typedef struct gX_Tools_UI_RowSpec {
    const char *id;
    const char *label;
    const char *tooltip;
    gX_I32 tier;
    gX_I1 resettable;
    gX_Tools_UI_Range range;
    gX_I0 *value;
    gX_I0 *user;
} gX_Tools_UI_RowSpec;

// Function-pointer leaf contract. The core owns the label column, ID scope,
// tooltip, reset menu, range/tuning dispatch and the trace; draw() only draws
// the control. A tool can provide its own RowOps without adding a framework
// function per type.
typedef struct gX_Tools_UI_RowOps {
    const char *kind;
    gX_I1 (*draw)(gX_Tools_UI_RowSpec *row,
        const gX_Tools_UI_RowLayout *layout);
    // Optional rows drawn after the value and reset menu (e.g. the numeric
    // tuning row). Returns 1 when an extra action changed the value.
    gX_I1 (*extras)(gX_Tools_UI_RowSpec *row);
    gX_I1 (*reset)(gX_Tools_UI_RowSpec *row);
    gX_I0 (*format)(gX_Tools_UI_RowSpec *row, char *out, size_t size);
    gX_I0 (*changed)(gX_Tools_UI_RowSpec *row);
} gX_Tools_UI_RowOps;

gX_Tools_UI_RowResult gX_Tools_UI_Row(gX_Tools_UI_RowSpec *spec,
    const gX_Tools_UI_RowOps *ops);

// Global tier for sections created without an explicit level. The default is
// Expert (show everything); a tool may set Basic/Advanced per frame.
gX_I0 gX_Tools_UI_SetTier(gX_I32 tier);
gX_I32 gX_Tools_UI_GetTier(gX_I0);

// Summonable numeric action rows. Disabled by default; the tool or the
// GX_T_UI_TUNING hook enables them.
gX_I0 gX_Tools_UI_SetTuning(gX_I1 enabled);
gX_I1 gX_Tools_UI_GetTuning(gX_I0);

// A form fixes the label column and the control width for its rows. Widths
// are in current UI pixels; callers scale base values with
// gX_Tools_UI_Scale(). controlWidth <= 0 means "use the remaining width".
gX_I0 gX_Tools_UI_Form_Begin(const char *id, gX_F32 labelWidth,
    gX_F32 controlWidth);
gX_I0 gX_Tools_UI_Form_End(gX_I0);

// A section is a stable-ID collapsing header. Returns 1 when the body is
// visible; call gX_Tools_UI_Section_End() only when Begin returned 1. A
// section above the current tier is hidden without drawing a header.
gX_I1 gX_Tools_UI_Section_Begin(const char *id, const char *label,
    gX_I32 tier, gX_I1 defaultOpen);
gX_I0 gX_Tools_UI_Section_End(gX_I0);

// Typed leaves. resetValue may be NAN to disable the reset menu for floats.
// The reset menu opens on right-click; resetting sets changed and reset.
gX_Tools_UI_RowResult gX_Tools_UI_RowFloatRange(const char *id,
    const char *label, gX_F32 *value, const gX_Tools_UI_Range *range,
    const char *format, const char *tooltip);
gX_Tools_UI_RowResult gX_Tools_UI_RowFloat(const char *id,
    const char *label, gX_F32 *value, gX_F32 minimum, gX_F32 maximum,
    const char *format, gX_F32 resetValue, const char *tooltip);
gX_Tools_UI_RowResult gX_Tools_UI_RowFloatDrag(const char *id,
    const char *label, gX_F32 *value, gX_F32 speed, gX_F32 minimum,
    gX_F32 maximum, const char *format, gX_F32 resetValue,
    const char *tooltip);
gX_Tools_UI_RowResult gX_Tools_UI_RowBool(const char *id,
    const char *label, gX_I1 *value, gX_I1 resetValue, const char *tooltip);
gX_Tools_UI_RowResult gX_Tools_UI_RowInt(const char *id,
    const char *label, gX_I32 *value, gX_I32 minimum, gX_I32 maximum,
    const char *format, gX_I32 resetValue, const char *tooltip);
gX_Tools_UI_RowResult gX_Tools_UI_RowEnum(const char *id,
    const char *label, gX_I32 *value, const char *const *items,
    gX_I32 count, gX_I32 resetValue, const char *tooltip);

// Direction leaf: the canonical value is a vec3; the display mode is the
// caller-owned mode (spherical h/v in degrees, or Cartesian x/y/z). Both
// representations write the canonical vector.
gX_I0 gX_Tools_UI_DirectionToSpherical(const gX_F32v3 *direction,
    gX_F32 *azimuth, gX_F32 *elevation);
gX_I0 gX_Tools_UI_DirectionFromSpherical(gX_F32 azimuth, gX_F32 elevation,
    gX_F32v3 *direction);
gX_Tools_UI_RowResult gX_Tools_UI_RowDirection(const char *id,
    const char *label, gX_F32v3 *direction, gX_I32 *mode, gX_I1 normalize,
    gX_F32v3 defaultDirection, const char *tooltip);

// A command-bound action row. The caller decides when to summon it; the row
// draws its buttons inline and runs either commandId through the editor
// command registry or the direct callback. enabled == NULL means enabled;
// commandId takes precedence over run.
typedef struct gX_Tools_UI_Action {
    const char *id;
    const char *label;
    const char *commandId;
    gX_I1 (*enabled)(gX_I0 *user);
    gX_I0 (*run)(gX_I0 *user);
    gX_I0 *user;
} gX_Tools_UI_Action;

gX_Tools_UI_RowResult gX_Tools_UI_ButtonRow(const char *id,
    const char *label, const gX_Tools_UI_Action *actions, gX_I32 count);

// Caller-owned visible-node tree. Attach an array before Form_Begin; the
// layer records the form, open sections, rows and action rows with parent
// indices. No allocation and no persistent path storage: a visitor can
// reconstruct a path from parent links. Detach or re-attach each frame.
typedef enum gX_Tools_UI_NodeKind {
    GX_TOOLS_UI_NODE_FORM = 0,
    GX_TOOLS_UI_NODE_SECTION = 1,
    GX_TOOLS_UI_NODE_ROW = 2,
    GX_TOOLS_UI_NODE_ACTION_ROW = 3
} gX_Tools_UI_NodeKind;

typedef struct gX_Tools_UI_Node {
    const char *id;
    const char *label;
    gX_I32 kind;
    gX_I32 parent;
    gX_I32 depth;
    gX_I32 tier;
} gX_Tools_UI_Node;

gX_I0 gX_Tools_UI_Tree_Attach(gX_Tools_UI_Node *nodes, gX_I32 capacity);
gX_I0 gX_Tools_UI_Tree_Detach(gX_I0);
gX_I32 gX_Tools_UI_Tree_Count(gX_I0);
const gX_Tools_UI_Node *gX_Tools_UI_Tree_At(gX_I32 index);
typedef gX_I0 (*gX_Tools_UI_TreeVisitor)(const gX_Tools_UI_Node *node,
    gX_I32 index, gX_I0 *user);
gX_I0 gX_Tools_UI_Tree_Walk(gX_Tools_UI_TreeVisitor visitor, gX_I0 *user);

#endif // __cplusplus

#endif // GX_IMGUI_PROPERTY_H
