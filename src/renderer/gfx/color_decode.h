/**********************************************************************************************
*
*   [gX: src/renderer/gfx/color_decode.h]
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


#ifndef RENDERER_GFX_COLOR_DECODE_H
#define RENDERER_GFX_COLOR_DECODE_H

#include "../../common/types.h"
#include "../../common/enum.h"

//ai: GX-I112 — only base-color and emissive map slots carry sRGB scene color.
//    Normal, height, ORM/roughness/metalness/AO and lightmap slots are data.
static inline gX_I1 gX_RendererGFX_Texture_MapUsesColorDecode(gX_I32 mapIndex) {
    return mapIndex == gX_MATERIAL_MAP_ALBEDO
        || mapIndex == gX_MATERIAL_MAP_EMISSION;
}

#endif //RENDERER_GFX_COLOR_DECODE_H
