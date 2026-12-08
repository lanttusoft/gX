/**********************************************************************************************
*
*   [gX: src/tools/gfx/reflect_panel.h]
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

//ai: GX-I194 — private Reflect lab panel; editor services are callbacks.
#ifndef GX_TOOLS_GFX_REFLECT_PANEL_H
#define GX_TOOLS_GFX_REFLECT_PANEL_H

#include "../../renderer/gfx.h"

#if gX_ENABLE_RENDERER == 1
gX_I0 gfx_editor_reflect_panel(gX_RendererGFX *gfx,
    gX_I0 (*SSRNormalBufferSet)(gX_RendererGFX *, gX_I1),
    gX_I0 (*TextDisabled)(const gX_I8 *));
#endif

#endif //GX_TOOLS_GFX_REFLECT_PANEL_H
