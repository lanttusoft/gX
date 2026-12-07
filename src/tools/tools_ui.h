/**********************************************************************************************
*
*   [gX: src/tools/tools_ui.h]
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
*
*   gX is distributed in the hope that it will be useful, but WITHOUT ANY
*   WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
*   FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
*   details.
*
*   You should have received a copy of the GNU General Public License along
*   with gX. If not, see <https://www.gnu.org/licenses/>.
*
*
**********************************************************************************************/

//ai: GX-I189 — bounded ImGui helpers shared by the standalone tool editors.

#ifndef TOOLS_UI_H
#define TOOLS_UI_H

#ifdef __cplusplus
extern "C" {
#endif

#include "../common/types.h"

gX_I32 gX_Tools_UI_PresetList(const char *childId, gX_F32 height,
    const char *emptyText, const gX_I8 names[][128], gX_I32 count);
gX_I0 gX_Tools_UI_Status(char *buffer, gX_I32 capacity, const char *fmt, ...);

//ai: GX-I194 — shared asset-path row for standalone editors. The caller owns
//    the path/status buffers and callbacks; the row only draws the consistent
//    path field, Load/Save and Refresh controls. Returns a bitmask of actions.
typedef gX_I0 (*gX_Tools_UI_PathAction)(const char *path, gX_I0 *user);
#define GX_TOOLS_UI_PATH_LOADED 1
#define GX_TOOLS_UI_PATH_SAVED 2
#define GX_TOOLS_UI_PATH_REFRESHED 4
gX_I32 gX_Tools_UI_AssetPathRow(const char *id, char *path, gX_I32 capacity,
    gX_Tools_UI_PathAction load, gX_Tools_UI_PathAction save,
    gX_Tools_UI_PathAction refresh, gX_I0 *user);

#ifdef __cplusplus
}
#endif

#endif //TOOLS_UI_H
