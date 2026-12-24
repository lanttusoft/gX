/**********************************************************************************************
*
*   [gX: src/tools/tools_ui_id.h]
*   gX — a game engine
*
*   Copyright (c) 2026 lanttu, opencode
*
*   SPDX-License-Identifier: GPL-3.0-or-later
*
*   This file is part of gX.
*
**********************************************************************************************/
//[ai: idea=GX-I300, reason="scoped ImGui IDs prevent repeated rows and section headers from colliding"]
#ifndef TOOLS_UI_ID_H
#define TOOLS_UI_ID_H

#include "imgui/imgui.h"
#include "../common/types.h"

class ToolsUIIdScope
{
public:
    explicit ToolsUIIdScope(const char *id)
    {
        ImGui::PushID(id && id[0] ? id : "##id");
    }
    explicit ToolsUIIdScope(gX_I32 id)
    {
        ImGui::PushID((int)id);
    }
    explicit ToolsUIIdScope(const void *id)
    {
        ImGui::PushID(id);
    }
    ~ToolsUIIdScope()
    {
        ImGui::PopID();
    }
    ToolsUIIdScope(const ToolsUIIdScope &) = delete;
    ToolsUIIdScope &operator=(const ToolsUIIdScope &) = delete;
};

#endif //TOOLS_UI_ID_H
