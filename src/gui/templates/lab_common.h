/**********************************************************************************************
*
*   [gX: src/gui/templates/lab_common.h]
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

//ai: GX-I189 — shared native builder chrome for the ShaderLab/MaterialsLab
//    template pair.

#ifndef GUI_TEMPLATES_LAB_COMMON_H
#define GUI_TEMPLATES_LAB_COMMON_H

#ifdef __cplusplus
extern "C" {
#endif

#include "../../common/types.h"
#include "../builder.h"

gX_I0 gX_GUI_Template_Lab_Shadow(gX_GUI_Builder *b,
    gX_F32 gridX, gX_F32 gridY);
gX_I0 gX_GUI_Template_Lab_Back(gX_I0 *arg);
//[ai: idea=GX-I307, reason="deferred validated MaterialsLab/ShaderLab Back teardown and Back navigation"]
gX_I1 gX_GUI_Template_Lab_RequestClose(gX_I32 templateID);
gX_I1 gX_GUI_Template_Lab_RequestActiveClose(gX_I0);
gX_I0 gX_GUI_Template_Lab_FlushPending(gX_I0);

#ifdef __cplusplus
}
#endif

#endif //GUI_TEMPLATES_LAB_COMMON_H
