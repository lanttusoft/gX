/**********************************************************************************************
*
*   [gX: src/common/path.c]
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


//opencode: multi-tier resource path resolution — search dirs, type aliases, fallback
#include "path.h"
#include "platform.h"
#include "log.h"
#include "shader_compiler.h"
#include "../main.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <limits.h>
#include <pthread.h>
#include <sys/stat.h>

#define GX_PATH_MAX_DIRS    8
#define GX_PATH_MAX_ALIASES 16

//opencode: type alias entry — maps a type to a subdirectory name
typedef struct {
    gX_I8 type[64];     // e.g. "model"
    gX_I8 alias[64];    // e.g. "models"
} gX_PathAlias;

static struct {
    gX_I8  dirs[GX_PATH_MAX_DIRS][256];
    gX_I32 dirCount;
    gX_I1  initialized;
    gX_PathAlias aliases[GX_PATH_MAX_ALIASES];
    gX_I32 aliasCount;
    gX_I8  overrideDir[512];
} s_path;
static pthread_mutex_t s_overrideMutex = PTHREAD_MUTEX_INITIALIZER;

//[ai: idea=GX-I189, reason="shared path helpers used by logging, tools, loaders and core"]
const gX_I8 *gX_Path_Basename(const gX_I8 *path)
{
    const gX_I8 *base = path;
    if (!path) return (const gX_I8 *)"";
    for (gX_I32 i = 0; path[i]; i++) {
        if (path[i] == '/' || path[i] == '\\') base = &path[i + 1];
    }
    return base;
}

const gX_I8 *gX_Path_Extension(const gX_I8 *path)
{
    const gX_I8 *base;
    const gX_I8 *extension = NULL;
    if (!path) return NULL;
    base = gX_Path_Basename(path);
    for (const gX_I8 *cursor = base; *cursor; cursor++) {
        if (*cursor == '.') extension = cursor;
    }
    return extension;
}

gX_I1 gX_Path_WithinRoot(const gX_I8 *candidate, const gX_I8 *root)
{
    size_t rootLength;
    if (!candidate || !candidate[0] || !root || !root[0]) return 0;
    rootLength = strlen((const char *)root);
    if (rootLength > 1 && root[rootLength - 1] == '/') rootLength--;
    if (rootLength == 0) return 0;
    if (strncmp((const char *)candidate, (const char *)root, rootLength) != 0)
        return 0;
    return candidate[rootLength] == 0 || candidate[rootLength] == '/'
        ? 1 : 0;
}

gX_I1 gX_Path_Join(gX_I8 *out, gX_U32 capacity, const gX_I8 *dir,
    const gX_I8 *name)
{
    gX_I32 written;
    size_t dirLength;
    if (!out || capacity < 2 || !dir || !name) return 0;
    if (!dir[0]) {
        written = snprintf((char *)out, capacity, "%s", (const char *)name);
        return written >= 0 && (gX_U32)written < capacity ? 1 : 0;
    }
    dirLength = strlen((const char *)dir);
    if (dir[dirLength - 1] == '/' || dir[dirLength - 1] == '\\')
        written = snprintf((char *)out, capacity, "%s%s", (const char *)dir,
            (const char *)name);
    else
        written = snprintf((char *)out, capacity, "%s/%s", (const char *)dir,
            (const char *)name);
    return written >= 0 && (gX_U32)written < capacity ? 1 : 0;
}

gX_I0 gX_Path_Init(gX_I0)
{
    if (s_path.initialized) return;
    s_path.dirCount = 0;
    s_path.aliasCount = 0;
    s_path.initialized = 1;

    //opencode: register type aliases for common resource directories
    gX_Path_RegisterType("shader",  "shader");
    gX_Path_RegisterType("model",   "model");
    gX_Path_RegisterType("model",   "models");
    gX_Path_RegisterType("texture", "texture");
    gX_Path_RegisterType("texture", "textures");
    gX_Path_RegisterType("font",    "font");
    gX_Path_RegisterType("font",    "fonts");
    gX_Path_RegisterType("audio",   "audio");
    gX_Path_RegisterType("audio",   "sounds");
    gX_Path_RegisterType("music",   "music");
    gX_Path_RegisterType("music",   "songs");

    //opencode: default search dirs — priority order (first = highest)
    gX_Path_AddSearchDir("custom/");         // user overrides
    gX_Path_AddSearchDir("../resources/");   // external guest assets
    gX_Path_AddSearchDir("resources/");      // internal fallback

    gX_TraceLog(gX_LOG_INFO, "PATH: initialized with %d dirs and %d type aliases",
        s_path.dirCount, s_path.aliasCount);

    //opencode: register search dirs as shader include paths for #include resolution
    for (gX_I32 di = 0; di < s_path.dirCount; di++) {
        gX_I8 shaderDir[512];
        gX_I32 n = snprintf(shaderDir, sizeof(shaderDir), "%s%s", s_path.dirs[di], "shader");
        if (n > 0 && (gX_U32)n < sizeof(shaderDir))
            gX_Shader_Compiler_AddIncludePath(shaderDir);
    }
}

gX_I32 gX_Path_AddSearchDir(const gX_I8 *dir)
{
    if (!dir || !dir[0]) return -1;
    if (s_path.dirCount >= GX_PATH_MAX_DIRS) {
        gX_TraceLog(gX_LOG_WARNING, "PATH: max dirs (%d) reached, can't add '%s'",
            GX_PATH_MAX_DIRS, dir);
        return -1;
    }
    gX_I32 n = snprintf(s_path.dirs[s_path.dirCount], sizeof(s_path.dirs[0]), "%s", dir);
    if (n < 0 || (gX_U32)n >= sizeof(s_path.dirs[0])) {
        gX_TraceLog(gX_LOG_WARNING, "PATH: dir name too long '%s'", dir);
        return -1;
    }
    s_path.dirCount++;
    gX_TraceLog(gX_LOG_TRACE, "PATH: added search dir #%d = '%s'", s_path.dirCount - 1, dir);
    return s_path.dirCount - 1;
}

gX_I32 gX_Path_RegisterType(const gX_I8 *type, const gX_I8 *alias)
{
    if (!type || !type[0] || !alias || !alias[0]) return -1;
    if (s_path.aliasCount >= GX_PATH_MAX_ALIASES) {
        gX_TraceLog(gX_LOG_WARNING, "PATH: max aliases (%d) reached, can't add '%s'->'%s'",
            GX_PATH_MAX_ALIASES, type, alias);
        return -1;
    }
    gX_I32 idx = s_path.aliasCount;
    gX_I32 nt = snprintf(s_path.aliases[idx].type,  sizeof(s_path.aliases[idx].type),  "%s", type);
    gX_I32 na = snprintf(s_path.aliases[idx].alias, sizeof(s_path.aliases[idx].alias), "%s", alias);
    if (nt < 0 || na < 0 || (gX_U32)nt >= sizeof(s_path.aliases[idx].type) ||
        (gX_U32)na >= sizeof(s_path.aliases[idx].alias)) {
        gX_TraceLog(gX_LOG_WARNING, "PATH: type/alias too long '%s'->'%s'", type, alias);
        return -1;
    }
    s_path.aliasCount++;
    return idx;
}

static gX_I1 fileExists(const gX_I8 *path)
{
    struct stat st;
    return (stat(path, &st) == 0 && S_ISREG(st.st_mode));
}

//ai: external preset asset root; traversal/symlink escapes fail closed.
//   This is deliberately independent of
//   the registered search dirs so a preset can prefer its own tree.
static gX_I1 path_has_traversal(const gX_I8 *subpath)
{
    if (!subpath || !subpath[0]) return 1;
    const char *cursor = (const char *)subpath;
    while (*cursor) {
        while (*cursor == '/') cursor++;
        const char *start = cursor;
        while (*cursor && *cursor != '/') cursor++;
        size_t length = (size_t)(cursor - start);
        if (length == 2 && start[0] == '.' && start[1] == '.') return 1;
    }
    return 0;
}

gX_I0 gX_Path_SetOverrideDir(const gX_I8 *dir)
{
    if (!dir || !dir[0]) {
        gX_Path_ClearOverride();
        return;
    }
    gX_I8 resolved[PATH_MAX];
    if (gX_Platform_RealPath(dir, resolved, sizeof(resolved)) != 0
        || strlen((const char *)resolved) >= sizeof(s_path.overrideDir) - 1) {
        gX_TraceLog(gX_LOG_WARNING, "PATH: invalid override dir '%s'", dir);
        gX_Path_ClearOverride();
        return;
    }
    size_t length = strlen((const char *)resolved);
    pthread_mutex_lock(&s_overrideMutex);
    memcpy(s_path.overrideDir, resolved, length + 1);
    if (s_path.overrideDir[length - 1] != '/') {
        s_path.overrideDir[length] = '/';
        s_path.overrideDir[length + 1] = 0;
    }
    gX_I8 stored[sizeof(s_path.overrideDir)];
    snprintf((char *)stored, sizeof(stored), "%s",
        (const char *)s_path.overrideDir);
    pthread_mutex_unlock(&s_overrideMutex);
    gX_TraceLog(gX_LOG_INFO, "PATH: override dir '%s'", (const char *)stored);
}

gX_I0 gX_Path_ClearOverride(gX_I0)
{
    pthread_mutex_lock(&s_overrideMutex);
    s_path.overrideDir[0] = 0;
    pthread_mutex_unlock(&s_overrideMutex);
}

gX_I32 gX_Path_ResolveOverride(const gX_I8 *type, const gX_I8 *subpath,
    gX_I8 *out, gX_U32 capacity)
{
    if (!subpath || !subpath[0] || !out || capacity == 0) return 0;
    gX_I8 root[sizeof(s_path.overrideDir)];
    pthread_mutex_lock(&s_overrideMutex);
    snprintf((char *)root, sizeof(root), "%s", (const char *)s_path.overrideDir);
    pthread_mutex_unlock(&s_overrideMutex);
    if (!root[0]) return 0;
    if (subpath[0] == '/' || strstr((const char *)subpath, "://"))
        return 0;
    if (path_has_traversal(subpath)) {
        gX_TraceLog(gX_LOG_WARNING,
            "PATH: refused traversal in asset path '%s'", subpath);
        return -1;
    }
    for (gX_I32 pass = 0; pass < 2; pass++) {
        if (pass == 0 && type && type[0]) {
            for (gX_I32 ai = 0; ai < s_path.aliasCount; ai++) {
                if (strcmp((const char *)s_path.aliases[ai].type,
                        (const char *)type) != 0) continue;
                gX_I8 candidate[PATH_MAX];
                gX_I32 n = snprintf((char *)candidate, sizeof(candidate),
                    "%s%s/%s", (const char *)root,
                    (const char *)s_path.aliases[ai].alias,
                    (const char *)subpath);
                if (n <= 0 || (gX_U32)n >= sizeof(candidate)) continue;
                if (!fileExists(candidate)) continue;
                gX_I8 real[PATH_MAX];
                if (gX_Platform_RealPath(candidate, real, sizeof(real)) != 0)
                    return -1;
                if (!gX_Path_WithinRoot(real, root)) {
                    gX_TraceLog(gX_LOG_WARNING,
                        "PATH: refused asset escape '%s'", subpath);
                    return -1;
                }
                snprintf((char *)out, capacity, "%s", (const char *)real);
                return 1;
            }
        }
        if (pass == 1) {
            gX_I8 candidate[PATH_MAX];
            gX_I32 n = snprintf((char *)candidate, sizeof(candidate), "%s%s",
                (const char *)root, (const char *)subpath);
            if (n <= 0 || (gX_U32)n >= sizeof(candidate)) return 0;
            if (!fileExists(candidate)) return 0;
            gX_I8 real[PATH_MAX];
            if (gX_Platform_RealPath(candidate, real, sizeof(real)) != 0)
                return -1;
            if (!gX_Path_WithinRoot(real, root)) {
                gX_TraceLog(gX_LOG_WARNING,
                    "PATH: refused asset escape '%s'", subpath);
                return -1;
            }
            snprintf((char *)out, capacity, "%s", (const char *)real);
            return 1;
        }
    }
    return 0;
}

//opencode: v0.3.8 - guest fallback (see path.h). Only reachable on load
//   failure at the call sites, so gX's own assets always win.
const gX_I8 *gX_Path_GuestFallback(const gX_I8 *type, const gX_I8 *fullPath)
{
    if (!type || !fullPath || !fullPath[0]) return NULL;
    gX_I8 seg[96];
    gX_I32 n = snprintf(seg, sizeof(seg), "/%s/", type);
    if (n < 0 || (gX_U32)n >= sizeof(seg)) return NULL;
    const gX_I8 *after = strstr(fullPath, seg);
    if (!after) return NULL;
    return gX_Path_Resolve(type, after + n - 1);
}

//opencode: resolve a resource path by searching registered dirs and type aliases.
//   For each registered search dir (priority order):
//     Phase 1 — try each type alias: dir + alias + "/" + subpath
//     Phase 2 — literal fallback:  dir + subpath
//   Returns a pointer to a static buffer (valid until next call) or NULL.
const gX_I8 *gX_Path_Resolve(const gX_I8 *type, const gX_I8 *subpath)
{
    if (!s_path.initialized) gX_Path_Init();
    if (!type || !subpath) return NULL;

    static gX_I8 result[1024];

    for (gX_I32 di = 0; di < s_path.dirCount; di++) {
        // Phase 1 — try each type alias
        for (gX_I32 ai = 0; ai < s_path.aliasCount; ai++) {
            if (strcmp(s_path.aliases[ai].type, type) != 0) continue;
            gX_I32 n = snprintf(result, sizeof(result), "%s%s/%s",
                s_path.dirs[di], s_path.aliases[ai].alias, subpath);
            if (n > 0 && (gX_U32)n < sizeof(result) && fileExists(result))
                return result;
        }
        // Phase 2 — literal fallback
        gX_I32 n = snprintf(result, sizeof(result), "%s%s",
            s_path.dirs[di], subpath);
        if (n > 0 && (gX_U32)n < sizeof(result) && fileExists(result))
            return result;
    }
    return NULL;
}
