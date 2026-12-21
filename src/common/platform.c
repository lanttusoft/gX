/**********************************************************************************************
*
*   [gX: src/common/platform.c]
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

//ai: non-inline platform helpers that need POSIX feature-test macros or the
//   MinGW CRT headers without leaking either into shared C/C++ headers.
#if !defined(_WIN32)
#define _XOPEN_SOURCE 700
#endif
#include "platform.h"
#include <stdlib.h>
#include <string.h>
#include <time.h>
#if defined(_WIN32)
#include <sys/stat.h>
#endif

//ai: GX-I189 — shared monotonic clock and checked env/number parsing.
gX_U64 gX_Platform_MonotonicNs(gX_I0)
{
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0) return 0;
    return (gX_U64)now.tv_sec * 1000000000ull + (gX_U64)now.tv_nsec;
}

gX_U64 gX_Platform_MonotonicMs(gX_I0)
{
    return gX_Platform_MonotonicNs() / 1000000ull;
}

gX_F64 gX_Platform_MonotonicSeconds(gX_I0)
{
    return (gX_F64)gX_Platform_MonotonicNs() / 1000000000.0;
}

gX_U64 gX_Platform_ParseUnsigned(const gX_I8 *text, gX_U64 fallback,
    gX_U64 maximum)
{
    gX_I8 *end = NULL;
    gX_U64 value;
    if (!text || !text[0]) return fallback;
    if (text[0] == '-') return 0;
    value = (gX_U64)strtoull((const char *)text, (char **)&end, 10);
    if (!end || end == text || *end != '\0') return 0;
    if (value > maximum) return maximum;
    return value;
}

gX_U64 gX_Platform_EnvUnsigned(const gX_I8 *name, gX_U64 fallback,
    gX_U64 maximum)
{
    const gX_I8 *text = name ? (const gX_I8 *)getenv((const char *)name) : NULL;
    return gX_Platform_ParseUnsigned(text, fallback, maximum);
}

//ai: canonicalize into caller storage. Allocate the platform result first so
//   POSIX realpath cannot overflow a caller buffer smaller than PATH_MAX;
//   MinGW has _fullpath instead of realpath. Returns 0 on success.
gX_I32 gX_Platform_RealPath(const gX_I8 *path, gX_I8 *out, gX_U32 size)
{
    if (!path || !path[0] || !out || size < 2) return -1;
#if defined(_WIN32)
    //ai: _fullpath does not require the path to exist; realpath does. Match
    //    the POSIX admission semantics before canonicalizing.
    struct stat info;
    if (stat((const char *)path, &info) != 0) return -1;
    char *resolved = _fullpath(NULL, (const char *)path, 0);
#else
    char *resolved = realpath((const char *)path, NULL);
#endif
    if (!resolved) return -1;
    size_t length = strlen(resolved);
    gX_I32 result = -1;
    if (length < (size_t)size) {
        memcpy(out, resolved, length + 1);
        result = 0;
    }
    free(resolved);
    return result;
}
