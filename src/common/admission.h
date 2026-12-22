/**********************************************************************************************
*
*   [gX: src/common/admission.h]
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

//[ai: idea=GX-I275, reason="unified external-content admission contract"]
#ifndef GX_COMMON_ADMISSION_H
#define GX_COMMON_ADMISSION_H

#include "types.h"

#ifdef __cplusplus
extern "C" {
#endif

#define GX_ADMISSION_REJECTED (-1)
#define GX_ADMISSION_ABSENT   0
#define GX_ADMISSION_ACCEPTED 1

gX_I1 gX_Admission_HasScheme(const gX_I8 *path);
gX_I1 gX_Admission_IsAbsoluteLocal(const gX_I8 *path);
gX_I1 gX_Admission_IsForbiddenRoot(const gX_I8 *resolved);
gX_I1 gX_Admission_HasTraversal(const gX_I8 *subpath);
gX_I1 gX_Admission_IsRelativeLocal(const gX_I8 *subpath);
gX_I1 gX_Admission_WithinRoot(const gX_I8 *candidate, const gX_I8 *root);
gX_I1 gX_Admission_RegularFile(const gX_I8 *path, gX_I64 maxBytes,
    gX_I8 *resolved, gX_U32 capacity);
gX_I1 gX_Admission_Directory(const gX_I8 *path, gX_I8 *resolved,
    gX_U32 capacity);
gX_I32 gX_Admission_InRoot(const gX_I8 *root, const gX_I8 *subpath,
    gX_I64 maxBytes, gX_I8 *resolved, gX_U32 capacity);

#ifdef __cplusplus
}
#endif

#endif // GX_COMMON_ADMISSION_H
