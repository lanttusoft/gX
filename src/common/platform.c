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
#else
#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0600
#elif _WIN32_WINNT < 0x0600
#undef _WIN32_WINNT
#define _WIN32_WINNT 0x0600
#endif
#endif
#include "platform.h"
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#if defined(_WIN32)
#include <io.h>
#include <process.h>
#include <sys/stat.h>
#include <windows.h>
#define gX_Platform_Open _open
#define gX_Platform_Close _close
#define gX_Platform_FdOpen _fdopen
#define gX_Platform_Fileno _fileno
#define gX_Platform_Sync _commit
#define gX_Platform_GetPid() ((long)_getpid())
#define GX_TEMP_OPEN_FLAGS (_O_WRONLY | _O_CREAT | _O_EXCL | _O_BINARY)
#define GX_TEMP_OPEN_MODE (_S_IREAD | _S_IWRITE)
#else
#include <sys/stat.h>
#include <unistd.h>
#define gX_Platform_Open open
#define gX_Platform_Close close
#define gX_Platform_FdOpen fdopen
#define gX_Platform_Fileno fileno
#define gX_Platform_Sync fsync
#define gX_Platform_GetPid() ((long)getpid())
#define GX_TEMP_OPEN_FLAGS (O_WRONLY | O_CREAT | O_EXCL)
#define GX_TEMP_OPEN_MODE 0666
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

#if defined(_WIN32)
//[ai: idea=GX-I338] resolve Windows junctions/symlinks to a final drive or UNC path.
static char *gX_Platform_WindowsFinalPath(const char *path)
{
    size_t pathLength = strlen(path);
    char *openPath = (char *)malloc(pathLength + 1);
    if (!openPath) return NULL;
    memcpy(openPath, path, pathLength + 1);
    size_t length = pathLength;
    while (length > 1
        && (openPath[length - 1] == '/' || openPath[length - 1] == '\\')
        && !(length == 3 && openPath[1] == ':'))
        openPath[--length] = '\0';
    HANDLE handle = CreateFileA(openPath, 0,
        FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL,
        OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, NULL);
    free(openPath);
    if (handle == INVALID_HANDLE_VALUE) return NULL;
    char *resolved = NULL;
    DWORD capacity = 256;
    char *buffer = (char *)malloc((size_t)capacity);
    while (buffer) {
        DWORD length = GetFinalPathNameByHandleA(handle, buffer, capacity, 0);
        if (length == 0) break;
        if (length < capacity) {
            resolved = buffer;
            buffer = NULL;
            break;
        }
        capacity = length + 1;
        char *next = (char *)realloc(buffer, (size_t)capacity);
        if (!next) break;
        buffer = next;
    }
    free(buffer);
    CloseHandle(handle);
    if (!resolved) return NULL;
    if (strncmp(resolved, "\\\\?\\UNC\\", 8) == 0) {
        size_t length = strlen(resolved + 8);
        memmove(resolved + 2, resolved + 8, length + 1);
        resolved[0] = '\\';
        resolved[1] = '\\';
    } else if (strncmp(resolved, "\\\\?\\", 4) == 0) {
        memmove(resolved, resolved + 4, strlen(resolved + 4) + 1);
    }
    return resolved;
}
#endif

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
    char *resolved = gX_Platform_WindowsFinalPath((const char *)path);
    if (!resolved) resolved = _fullpath(NULL, (const char *)path, 0);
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

// [ai: idea=GX-I274] debug-only persistence failure injection stages:
// open/write/flush/close/replace. Release builds compile the hook out.
static gX_I1 gX_Platform_PersistFail(const gX_I8 *stage)
{
#if defined(GX_LEAN_RELEASE)
    (void)stage;
    return 0;
#else
    const gX_I8 *hook = (const gX_I8 *)getenv("GX_T_PERSIST_FAIL");
    return (hook && strcmp((const char *)hook, (const char *)stage) == 0)
        ? 1 : 0;
#endif
}

gX_I32 gX_Platform_ReplaceFile(const gX_I8 *source,
    const gX_I8 *destination)
{
    if (!source || !source[0] || !destination || !destination[0]) return -1;
#if defined(_WIN32)
    if (MoveFileExA((const char *)source, (const char *)destination,
            MOVEFILE_REPLACE_EXISTING) == 0) return -1;
#else
    if (rename((const char *)source, (const char *)destination) != 0)
        return -1;
#endif
    return 0;
}

//[ai: idea=GX-I364] atomic replacement never overwrites symlink/special entries.
static gX_I1 gX_Platform_TargetRegularOrAbsent(const gX_I8 *path)
{
#if defined(_WIN32)
    DWORD attrs = GetFileAttributesA((const char *)path);
    if (attrs == INVALID_FILE_ATTRIBUTES)
    {
        DWORD error = GetLastError();
        return error == ERROR_FILE_NOT_FOUND || error == ERROR_PATH_NOT_FOUND;
    }
    if (attrs & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT))
        return 0;
    return 1;
#else
    struct stat info;
    if (lstat((const char *)path, &info) != 0)
        return errno == ENOENT;
    return S_ISREG(info.st_mode) ? 1 : 0;
#endif
}

static gX_I32 gX_Platform_OpenPrivateTemp(const gX_I8 *path,
    gX_I8 **tempOut, gX_I32 *fdOut)
{
    size_t length = strlen((const char *)path);
    size_t capacity = length + 64;
    gX_I8 *temp = (gX_I8 *)malloc(capacity);
    if (!temp) return -1;
    gX_U64 stamp = gX_Platform_MonotonicNs();
    for (gX_U32 attempt = 0; attempt < 64; attempt++) {
        int result = snprintf((char *)temp, capacity,
            "%s.gxtmp.%ld.%llu.%u", (const char *)path,
            gX_Platform_GetPid(), (unsigned long long)stamp,
            (unsigned int)attempt);
        if (result <= 0 || (size_t)result >= capacity) break;
        gX_I32 fd = gX_Platform_Open((const char *)temp,
            GX_TEMP_OPEN_FLAGS, GX_TEMP_OPEN_MODE);
        if (fd >= 0) {
            *tempOut = temp;
            *fdOut = fd;
            return 0;
        }
        if (errno != EEXIST) break;
    }
    free(temp);
    return -1;
}

gX_I32 gX_Platform_WriteFileAtomic(const gX_I8 *path, const void *data,
    gX_U64 size, gX_I1 durable)
{
    if (!path || !path[0] || (!data && size > 0)) return -1;
    if (size > (gX_U64)(size_t)-1) return -1;
    if (!gX_Platform_TargetRegularOrAbsent(path)) return -1;
    gX_I8 *temp = NULL;
    gX_I32 fd = -1;
    if (gX_Platform_OpenPrivateTemp(path, &temp, &fd) != 0) return -1;
    if (gX_Platform_PersistFail("open")) {
        gX_Platform_Close(fd);
        remove((const char *)temp);
        free(temp);
        return -1;
    }
    FILE *file = gX_Platform_FdOpen(fd, "wb");
    if (!file) {
        gX_Platform_Close(fd);
        remove((const char *)temp);
        free(temp);
        return -1;
    }
    size_t total = (size_t)size;
    size_t offset = 0;
    gX_I1 failed = gX_Platform_PersistFail("write");
    while (!failed && offset < total) {
        size_t chunk = total - offset;
        if (chunk > 1024u * 1024u) chunk = 1024u * 1024u;
        size_t wrote = fwrite((const gX_U8 *)data + offset, 1, chunk, file);
        if (wrote == 0) failed = 1;
        else offset += wrote;
    }
    if (!failed && gX_Platform_PersistFail("flush")) failed = 1;
    if (!failed && fflush(file) != 0) failed = 1;
    if (!failed && durable
        && gX_Platform_Sync(gX_Platform_Fileno(file)) != 0) failed = 1;
    if (gX_Platform_PersistFail("close")) failed = 1;
    if (fclose(file) != 0) failed = 1;
    if (failed) {
        remove((const char *)temp);
        free(temp);
        return -1;
    }
    if (gX_Platform_PersistFail("replace")) {
        remove((const char *)temp);
        free(temp);
        return -1;
    }
    if (gX_Platform_ReplaceFile(temp, path) != 0) {
        remove((const char *)temp);
        free(temp);
        return -1;
    }
    free(temp);
    return 0;
}
