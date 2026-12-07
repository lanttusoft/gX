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
//    tooltips, reset, section state and the UI trace. Set GX_T_UI_TRACE=1
//    for the UI_FORM/UI_SECTION/UI_ROW geometry trace.

#include "imgui.h"
#include "../../common/types.h"

#ifdef __cplusplus

enum gX_Tools_UI_Tier {
    GX_TOOLS_UI_TIER_BASIC = 0,
    GX_TOOLS_UI_TIER_ADVANCED = 1,
    GX_TOOLS_UI_TIER_EXPERT = 2
};

typedef struct gX_Tools_UI_RowResult {
    gX_I1 changed;
    gX_I1 reset;
    gX_I1 hovered;
    gX_I1 active;
} gX_Tools_UI_RowResult;

// Global tier for sections created without an explicit level. The default is
// Expert (show everything); a tool may set Basic/Advanced per frame.
gX_I0 gX_Tools_UI_SetTier(gX_I32 tier);
gX_I32 gX_Tools_UI_GetTier(gX_I0);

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

// Typed rows. resetValue may be NAN to disable the reset menu. The reset
// menu opens on right-click; resetting sets changed and reset.
gX_Tools_UI_RowResult gX_Tools_UI_RowFloat(const char *id,
    const char *label, gX_F32 *value, gX_F32 minimum, gX_F32 maximum,
    const char *format, gX_F32 resetValue, const char *tooltip);
gX_Tools_UI_RowResult gX_Tools_UI_RowFloatDrag(const char *id,
    const char *label, gX_F32 *value, gX_F32 speed, gX_F32 minimum,
    gX_F32 maximum, const char *format, gX_F32 resetValue,
    const char *tooltip);
gX_Tools_UI_RowResult gX_Tools_UI_RowBool(const char *id,
    const char *label, gX_I1 *value, gX_I1 resetValue, const char *tooltip);

#endif // __cplusplus

#endif // GX_IMGUI_PROPERTY_H
