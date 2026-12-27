/**********************************************************************************************
*
*   [gX: src/common/admission.c]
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

//[ai: idea=GX-I275, reason="shared local-file admission for presets, assets and glTF sidecars"]
#include "admission.h"
#include "platform.h"

#include <errno.h>
#include <limits.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>

#ifndef PATH_MAX
#define PATH_MAX 4096
#endif

gX_I1 gX_Admission_HasScheme(const gX_I8 *path)
{
    if (!path || !path[0]) return 0;
    const char *cursor = (const char *)path;
    if (!((*cursor >= 'A' && *cursor <= 'Z')
            || (*cursor >= 'a' && *cursor <= 'z')))
        return strstr(cursor, "://") != NULL ? 1 : 0;
    size_t length = 1;
    cursor++;
    while ((*cursor >= 'A' && *cursor <= 'Z')
        || (*cursor >= 'a' && *cursor <= 'z')
        || (*cursor >= '0' && *cursor <= '9')
        || *cursor == '+' || *cursor == '-' || *cursor == '.') {
        cursor++;
        length++;
    }
    if (*cursor == ':' && length > 1) return 1;
    return strstr((const char *)path, "://") != NULL ? 1 : 0;
}

gX_I1 gX_Admission_IsAbsoluteLocal(const gX_I8 *path)
{
    if (!path || !path[0]) return 0;
    if (path[0] == '/' || path[0] == '\\') return 1;
    return ((path[0] >= 'A' && path[0] <= 'Z')
            || (path[0] >= 'a' && path[0] <= 'z'))
        && path[1] == ':' && (path[2] == '/' || path[2] == '\\');
}

gX_I1 gX_Admission_IsForbiddenRoot(const gX_I8 *resolved)
{
    if (!resolved || !resolved[0]) return 1;
    static const char *roots[] = {"/proc", "/sys", "/dev"};
    for (gX_U32 i = 0; i < sizeof(roots) / sizeof(roots[0]); i++) {
        size_t length = strlen(roots[i]);
        if (strncmp((const char *)resolved, roots[i], length) == 0
            && (resolved[length] == 0 || resolved[length] == '/'))
            return 1;
    }
    return 0;
}

gX_I1 gX_Admission_HasTraversal(const gX_I8 *subpath)
{
    if (!subpath) return 0;
    const char *cursor = (const char *)subpath;
    while (*cursor) {
        while (*cursor == '/' || *cursor == '\\') cursor++;
        const char *start = cursor;
        while (*cursor && *cursor != '/' && *cursor != '\\') cursor++;
        if ((size_t)(cursor - start) == 2 && start[0] == '.'
            && start[1] == '.') return 1;
    }
    return 0;
}

gX_I1 gX_Admission_IsRelativeLocal(const gX_I8 *subpath)
{
    if (!subpath || !subpath[0]) return 0;
    if (subpath[0] == '/' || subpath[0] == '\\') return 0;
    if (strchr((const char *)subpath, ':')) return 0;
    if (gX_Admission_HasScheme(subpath)) return 0;
    if (gX_Admission_HasTraversal(subpath)) return 0;
    return 1;
}

//[ai: idea=GX-I338] POSIX roots use one separator; drive/UNC roots keep both.
gX_I1 gX_Admission_WithinRoot(const gX_I8 *candidate, const gX_I8 *root)
{
    if (!candidate || !candidate[0] || !root || !root[0]) return 0;
#if defined(_WIN32)
    gX_I1 windowsRules = 1;
#else
    gX_I1 windowsRules = 0;
    if (root[1] != '\0'
        && (((root[0] >= 'A' && root[0] <= 'Z')
                || (root[0] >= 'a' && root[0] <= 'z'))
            && root[1] == ':'
            && (root[2] == '/' || root[2] == '\\')))
        windowsRules = 1;
    if (root[0] == '\\' && root[1] == '\\' && root[2] != '\0')
        windowsRules = 1;
#endif
    size_t rootLength = strlen((const char *)root);
    if (windowsRules) {
        while (rootLength > 1
            && (root[rootLength - 1] == '/' || root[rootLength - 1] == '\\'))
            rootLength--;
    } else {
        while (rootLength > 1 && root[rootLength - 1] == '/')
            rootLength--;
    }
    if (rootLength == 0) return 0;
    if (rootLength == 1 && (root[0] == '/'
            || (windowsRules && root[0] == '\\'))) {
        return candidate[0] == '/'
            || (windowsRules && candidate[0] == '\\');
    }
    for (size_t i = 0; i < rootLength; i++) {
        char candidateChar = (char)candidate[i];
        char rootChar = (char)root[i];
        if (candidateChar == '\0') return 0;
        if (windowsRules) {
            if (candidateChar == '\\') candidateChar = '/';
            if (rootChar == '\\') rootChar = '/';
        }
#if defined(_WIN32)
        if (candidateChar >= 'A' && candidateChar <= 'Z')
            candidateChar = (char)(candidateChar - 'A' + 'a');
        if (rootChar >= 'A' && rootChar <= 'Z')
            rootChar = (char)(rootChar - 'A' + 'a');
#endif
        if (candidateChar != rootChar) return 0;
    }
    char next = (char)candidate[rootLength];
    return next == '\0' || next == '/'
        || (windowsRules && next == '\\');
}

gX_I1 gX_Admission_RegularFile(const gX_I8 *path, gX_I64 maxBytes,
    gX_I8 *resolved, gX_U32 capacity)
{
    if (!path || !path[0] || gX_Admission_HasScheme(path)
        || !resolved || capacity < 2) return 0;
    if (gX_Platform_RealPath(path, resolved, capacity) != 0) return 0;
    if (gX_Admission_IsForbiddenRoot(resolved)) return 0;
    struct stat info;
    if (stat((const char *)resolved, &info) != 0
        || !S_ISREG(info.st_mode) || info.st_size < 0) return 0;
    if (maxBytes > 0 && (gX_U64)info.st_size > (gX_U64)maxBytes) return 0;
    return 1;
}

gX_I1 gX_Admission_Directory(const gX_I8 *path, gX_I8 *resolved,
    gX_U32 capacity)
{
    if (!path || !path[0] || gX_Admission_HasScheme(path)
        || !resolved || capacity < 2) return 0;
    if (gX_Platform_RealPath(path, resolved, capacity) != 0) return 0;
    if (gX_Admission_IsForbiddenRoot(resolved)) return 0;
    struct stat info;
    return stat((const char *)resolved, &info) == 0
        && S_ISDIR(info.st_mode) ? 1 : 0;
}

gX_I32 gX_Admission_InRoot(const gX_I8 *root, const gX_I8 *subpath,
    gX_I64 maxBytes, gX_I8 *resolved, gX_U32 capacity)
{
    if (!root || !root[0] || !subpath || !subpath[0]
        || !resolved || capacity < 2) return GX_ADMISSION_REJECTED;
    if (!gX_Admission_IsRelativeLocal(subpath))
        return GX_ADMISSION_REJECTED;
    gX_I8 rootReal[PATH_MAX];
    if (gX_Platform_RealPath(root, rootReal, sizeof(rootReal)) != 0)
        return GX_ADMISSION_REJECTED;
    if (gX_Admission_IsForbiddenRoot(rootReal))
        return GX_ADMISSION_REJECTED;
    struct stat rootInfo;
    if (stat((const char *)rootReal, &rootInfo) != 0
        || !S_ISDIR(rootInfo.st_mode)) return GX_ADMISSION_REJECTED;
    gX_I8 joined[PATH_MAX];
    size_t rootLength = strlen((const char *)rootReal);
    gX_I32 written;
#if defined(_WIN32)
    gX_I1 windowsRules = 1;
#else
    gX_I1 windowsRules = 0;
    if (rootReal[1] != '\0'
        && (((rootReal[0] >= 'A' && rootReal[0] <= 'Z')
                || (rootReal[0] >= 'a' && rootReal[0] <= 'z'))
            && rootReal[1] == ':'
            && (rootReal[2] == '/' || rootReal[2] == '\\')))
        windowsRules = 1;
    if (rootReal[0] == '\\' && rootReal[1] == '\\'
        && rootReal[2] != '\0')
        windowsRules = 1;
#endif
    if (rootLength > 0 && (rootReal[rootLength - 1] == '/'
            || (windowsRules && rootReal[rootLength - 1] == '\\'))) {
        written = snprintf((char *)joined, sizeof(joined), "%s%s",
            (const char *)rootReal, (const char *)subpath);
    } else {
        written = snprintf((char *)joined, sizeof(joined), "%s/%s",
            (const char *)rootReal, (const char *)subpath);
    }
    if (written <= 0 || (size_t)written >= sizeof(joined))
        return GX_ADMISSION_REJECTED;
    gX_I8 real[PATH_MAX];
    errno = 0;
    if (gX_Platform_RealPath(joined, real, sizeof(real)) != 0) {
        return (errno == ENOENT || errno == ENOTDIR)
            ? GX_ADMISSION_ABSENT : GX_ADMISSION_REJECTED;
    }
    if (!gX_Admission_WithinRoot(real, rootReal)
        || gX_Admission_IsForbiddenRoot(real))
        return GX_ADMISSION_REJECTED;
    struct stat info;
    if (stat((const char *)real, &info) != 0
        || !S_ISREG(info.st_mode) || info.st_size < 0)
        return GX_ADMISSION_REJECTED;
    if (maxBytes > 0 && (gX_U64)info.st_size > (gX_U64)maxBytes)
        return GX_ADMISSION_REJECTED;
    size_t length = strlen((const char *)real);
    if (length >= (size_t)capacity) return GX_ADMISSION_REJECTED;
    memcpy(resolved, real, length + 1);
    return GX_ADMISSION_ACCEPTED;
}
