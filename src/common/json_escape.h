/**********************************************************************************************
*
*   [gX: src/common/json_escape.h]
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

#ifndef GX_JSON_ESCAPE_H
#define GX_JSON_ESCAPE_H

#ifdef __cplusplus
extern "C" {
#endif

#include <stdio.h>

#include "types.h"

//[ai: idea=GX-I189, reason="shared bounded JSON string escaping for diagnostics"]
gX_I0 gX_JSON_Escape(const gX_I8 *in, gX_I8 *out, gX_I32 outSize,
    gX_I1 *truncated);
gX_I1 gX_JSON_EscapeFile(FILE *file, const gX_I8 *in);

#ifdef __cplusplus
}
#endif

#endif //GX_JSON_ESCAPE_H
