/**********************************************************************************************
*
*   [gX: src/tools/gfx/gfx_editor_ui.h]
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

//ai: GX-I194 — editor-owned UI level/domain gate, split out of gfx_editor.cpp
//    so panels can include it without the whole editor translation unit.
//[ai: idea=GX-I269] Shared helpers are implemented in gfx_editor_ui.cpp;
//    panel-specific controls remain in the editor and sibling panel modules.

#ifndef GX_GFX_EDITOR_UI_H
#define GX_GFX_EDITOR_UI_H

#include "../../common/types.h"
#include "../../settings.h"

//ai: GX-I194 — editor-local palette push/pop; the caller balances the count.
gX_I32 gfx_editor_palette_push(void);
gX_I0 gfx_editor_palette_pop(gX_I32 count);

gX_I1 gfx_ui_section(const gX_I8 *name, gX_Settings_UILevel minimum);
gX_I1 gfx_ui_domain_section(gX_Settings_UIDomain domain,
    const gX_I8 *name, gX_Settings_UILevel minimum);
gX_I0 gfx_ui_domain_selector(gX_Settings_UIDomain domain,
    const gX_I8 *label, gX_I32 *value);
gX_I1 gfx_ui_lab(const gX_I8 *label, gX_Settings_UILevel minimum);
gX_I0 gfx_ui_level_selector(gX_I0);
//[ai: idea=GX-I266, reason="bounded ImGui index control for authoring selectors"]
gX_I1 gfx_ui_index_slider(const gX_I8 *label, gX_I32 *value,
    gX_I32 minimum, gX_I32 maximum);

#endif //GX_GFX_EDITOR_UI_H
