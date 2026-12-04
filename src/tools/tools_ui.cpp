/**********************************************************************************************
*
*   [gX: src/tools/tools_ui.cpp]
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

#include "tools_ui.h"

#include "imgui/imgui.h"

#include <stdarg.h>
#include <stdio.h>

//ai: GX-I189 — one inline preset-list draw for the standalone editors. The
//    caller keeps path join, load, status and Refresh/Reload behavior.
extern "C" gX_I32 gX_Tools_UI_PresetList(const char *childId, gX_F32 height,
    const char *emptyText, const gX_I8 names[][128], gX_I32 count)
{
    if (!childId) return -1;
    ImGui::BeginChild(childId, ImVec2(0.0f, height), true);
    if (count <= 0)
        ImGui::TextUnformatted(emptyText ? emptyText : "");
    gX_I32 picked = -1;
    for (gX_I32 i = 0; i < count; i++) {
        if (ImGui::Selectable((const char *)names[i]))
            picked = i;
    }
    ImGui::EndChild();
    return picked;
}

extern "C" gX_I0 gX_Tools_UI_Status(char *buffer, gX_I32 capacity,
    const char *fmt, ...)
{
    if (!buffer || capacity <= 0 || !fmt) return;
    va_list args;
    va_start(args, fmt);
    vsnprintf(buffer, (size_t)capacity, fmt, args);
    va_end(args);
}
