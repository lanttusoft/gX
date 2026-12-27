/**********************************************************************************************
*
*   [gX: src/scripting/provider.cpp]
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

//[ai: idea=GX-I338] optional gx_shell agent script provider: compile-only
//   AgentCmd_* loading, transactional reload, deterministic describe and
//   watchdog-bounded invoke.

#if defined(_WIN32)
#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0600
#elif _WIN32_WINNT < 0x0600
#undef _WIN32_WINNT
#define _WIN32_WINNT 0x0600
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#endif
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

#include <string>

#include <angelscript.h>

#include "../common/heap.h"
#include "../common/log.h"
#include "../common/path.h"
#include "../main.h"
#include "../scripting.h"
#include "../scripting/hooks.h"
#include "../scripting/script.h"
#include "../tools/agent/agent_protocol.h"

#ifndef GX_LEAN_RELEASE

#include <chrono>

#if defined(_WIN32)
#include <io.h>
#include <windows.h>
#else
#include <unistd.h>
#endif

#define GX_PROVIDER_DETAIL_MAX 256
#define GX_PROVIDER_DESCRIPTION_MAX 192
#define GX_PROVIDER_DESCRIPTION_CAP 160
#define GX_PROVIDER_COMMAND_NAME_MAX 64
#define GX_PROVIDER_SUFFIX_MAX 41
#define GX_PROVIDER_DEFAULT_TIMEOUT_MS 200ull
#define GX_PROVIDER_MAX_TIMEOUT_MS 60000ull
#define GX_PROVIDER_DEFAULT_MAX_LINES 100000ull
#define GX_PROVIDER_MAX_LINES_LIMIT 100000000ull
#define GX_PROVIDER_PATH_BUFFER 4096
#define GX_PROVIDER_WATCHDOG_CONTEXT_MAX 32
#define GX_PROVIDER_DESCRIPTION_PREFIX "Script command from "

typedef struct gX_ProviderScript {
    gX_I1 used;
    gX_I8 path[GX_SCRIPT_PATH_MAX];
} gX_ProviderScript;

typedef struct gX_ProviderCommandRecord {
    gX_I8 suffix[GX_PROVIDER_SUFFIX_MAX];
    gX_I8 wireName[GX_PROVIDER_COMMAND_NAME_MAX];
    gX_I8 funcName[GX_PROVIDER_COMMAND_NAME_MAX];
    gX_I8 description[GX_PROVIDER_DESCRIPTION_MAX];
    gX_Script *owner;
} gX_ProviderCommandRecord;

typedef struct gX_ProviderWatchdog {
    std::chrono::steady_clock::time_point deadline;
    gX_U64 lines;
    gX_U64 maxLines;
    gX_I1 timedOut;
    gX_I1 failed;
    asIScriptContext *contexts[GX_PROVIDER_WATCHDOG_CONTEXT_MAX];
    gX_U32 contextCount;
} gX_ProviderWatchdog;

typedef struct gX_ProviderCleanupGuard {
    gX_I1 active;
    gX_ProviderWatchdog watchdog;
    gX_ProviderWatchdog *previousWatchdog;
    asPWORD previousAutoGc;
    gX_I32 savedFailures;
    gX_I32 savedExitCode;
    gX_I1 savedLoop;
} gX_ProviderCleanupGuard;

static gX_ProviderScript s_providerScripts[GX_AGENT_PROVIDER_MAX_SCRIPTS];
static gX_ProviderWatchdog *s_providerWatchdog = NULL;
static gX_ProviderCleanupGuard s_providerCleanupGuard;
static gX_I1 s_providerCallbacksInstalled = 0;
static gX_I0 ProviderInstallContextCallbacks(void);
static gX_I8 s_providerDescribeNames[GX_AGENT_PROVIDER_MAX_COMMANDS][GX_PROVIDER_COMMAND_NAME_MAX];
static gX_I8 s_providerDescribeDescriptions[GX_AGENT_PROVIDER_MAX_COMMANDS][GX_PROVIDER_DESCRIPTION_MAX];

//[ai: idea=GX-I338] strict UTF-8 helpers and out-of-place path scrubbing.
static gX_I32 ProviderUtf8CharLen(const char *text, size_t remaining)
{
    if (!text || remaining == 0) return 0;
    gX_U8 first = (gX_U8)text[0];
    if (first < 0x80) return 1;
    if (first >= 0xC2 && first <= 0xDF) {
        if (remaining < 2) return 0;
        gX_U8 next = (gX_U8)text[1];
        return (next >= 0x80 && next <= 0xBF) ? 2 : 0;
    }
    if (first >= 0xE0 && first <= 0xEF) {
        if (remaining < 3) return 0;
        gX_U8 next = (gX_U8)text[1];
        gX_U8 last = (gX_U8)text[2];
        if (last < 0x80 || last > 0xBF) return 0;
        if (first == 0xE0)
            return (next >= 0xA0 && next <= 0xBF) ? 3 : 0;
        if (first == 0xED)
            return (next >= 0x80 && next <= 0x9F) ? 3 : 0;
        return (next >= 0x80 && next <= 0xBF) ? 3 : 0;
    }
    if (first >= 0xF0 && first <= 0xF4) {
        if (remaining < 4) return 0;
        gX_U8 next = (gX_U8)text[1];
        gX_U8 second = (gX_U8)text[2];
        gX_U8 last = (gX_U8)text[3];
        if (second < 0x80 || second > 0xBF || last < 0x80 || last > 0xBF)
            return 0;
        if (first == 0xF0)
            return (next >= 0x90 && next <= 0xBF) ? 4 : 0;
        if (first == 0xF4)
            return (next >= 0x80 && next <= 0x8F) ? 4 : 0;
        return (next >= 0x80 && next <= 0xBF) ? 4 : 0;
    }
    return 0;
}

static gX_I1 ProviderAppendBytes(char *out, size_t outCapacity,
    size_t *written, size_t maxBytes, const char *bytes, size_t length)
{
    if (!out || !written || outCapacity == 0) return 0;
    if (*written + length > maxBytes) return 0;
    if (*written + length >= outCapacity) return 0;
    if (length > 0) memcpy(out + *written, bytes, length);
    *written += length;
    out[*written] = '\0';
    return 1;
}

static gX_I0 ProviderAppendSanitized(char *out, size_t outCapacity,
    size_t *written, size_t maxBytes, const char *text, size_t length,
    char controlReplacement)
{
    if (!out || !written || outCapacity == 0) return;
    size_t offset = 0;
    while (offset < length) {
        gX_I32 step = ProviderUtf8CharLen(text + offset, length - offset);
        if (step <= 0) {
            if (!ProviderAppendBytes(out, outCapacity, written, maxBytes,
                    "?", 1))
                break;
            offset++;
            continue;
        }
        if (step == 1) {
            gX_U8 value = (gX_U8)text[offset];
            if (value < 0x20 || value == 0x7F) {
                char replacement = controlReplacement;
                if (!ProviderAppendBytes(out, outCapacity, written, maxBytes,
                        &replacement, 1))
                    break;
                offset++;
                continue;
            }
        }
        if (!ProviderAppendBytes(out, outCapacity, written, maxBytes,
                text + offset, (size_t)step))
            break;
        offset += (size_t)step;
    }
}

static gX_I1 ProviderPathBoundary(const char *text, size_t index)
{
    if (index == 0) return 1;
    gX_U8 prev = (gX_U8)text[index - 1];
    if (prev <= 0x20) return 1;
    switch (prev) {
        case '(':
        case '[':
        case '{':
        case '=':
        case ':':
        case ',':
        case ';':
        case '<':
        case '>':
        case '|':
            return 1;
        default:
            return 0;
    }
}

static gX_I1 ProviderPathAt(const char *text, size_t length, size_t index)
{
    if (index >= length) return 0;
    gX_U8 value = (gX_U8)text[index];
    if (value == '/') return 1;
    if (value == '\\' && index + 1 < length && text[index + 1] == '\\')
        return 1;
    if (((value >= 'A' && value <= 'Z')
            || (value >= 'a' && value <= 'z'))
        && index + 2 < length && text[index + 1] == ':'
        && (text[index + 2] == '/' || text[index + 2] == '\\'))
        return 1;
    return 0;
}

static gX_I0 ProviderBuildSafeText(gX_I8 *out, size_t outCapacity,
    size_t maxBytes, const char *input, size_t length, char controlReplacement)
{
    if (!out || outCapacity == 0) return;
    out[0] = '\0';
    if (!input) return;
    if (maxBytes >= outCapacity) maxBytes = outCapacity - 1;
    size_t written = 0;
    size_t offset = 0;
    while (offset < length) {
        char value = input[offset];
        if (value == '"' || value == '\'') {
            if (ProviderPathAt(input, length, offset + 1)) {
                if (!ProviderAppendBytes(out, outCapacity, &written, maxBytes,
                        &value, 1))
                    break;
                if (!ProviderAppendBytes(out, outCapacity, &written, maxBytes,
                        "<path>", 6))
                    break;
                size_t cursor = offset + 1;
                while (cursor < length && input[cursor] != value) cursor++;
                if (cursor < length) {
                    if (!ProviderAppendBytes(out, outCapacity, &written,
                            maxBytes, &value, 1))
                        break;
                    offset = cursor + 1;
                } else {
                    offset = length;
                }
                continue;
            }
            if (!ProviderAppendBytes(out, outCapacity, &written, maxBytes,
                    &value, 1))
                break;
            offset++;
            continue;
        }
        if (ProviderPathBoundary(input, offset)
            && ProviderPathAt(input, length, offset)) {
            if (!ProviderAppendBytes(out, outCapacity, &written, maxBytes,
                    "<path>", 6))
                break;
            size_t cursor = offset;
            while (cursor < length) {
                gX_U8 pathByte = (gX_U8)input[cursor];
                if (pathByte <= 0x20 || input[cursor] == '"'
                    || input[cursor] == '\'')
                    break;
                cursor++;
            }
            offset = cursor;
            continue;
        }
        gX_I32 step = ProviderUtf8CharLen(input + offset, length - offset);
        if (step <= 0) {
            if (!ProviderAppendBytes(out, outCapacity, &written, maxBytes,
                    "?", 1))
                break;
            offset++;
            continue;
        }
        if (step == 1) {
            gX_U8 byte = (gX_U8)value;
            if (byte < 0x20 || byte == 0x7F) {
                char replacement = controlReplacement;
                if (!ProviderAppendBytes(out, outCapacity, &written, maxBytes,
                        &replacement, 1))
                    break;
                offset++;
                continue;
            }
        }
        if (!ProviderAppendBytes(out, outCapacity, &written, maxBytes,
                input + offset, (size_t)step))
            break;
        offset += (size_t)step;
    }
    out[written] = '\0';
}

//[ai: idea=GX-I338] bounded, UTF-8-safe, path-scrubbed provider details.
static gX_I0 ProviderSetDetail(gX_I8 *detail, gX_U32 detailCapacity,
    const char *text)
{
    if (!detail || detailCapacity == 0) return;
    detail[0] = '\0';
    if (!text) return;
    size_t limit = (size_t)detailCapacity - 1;
    if (limit > (size_t)GX_PROVIDER_DETAIL_MAX - 1)
        limit = (size_t)GX_PROVIDER_DETAIL_MAX - 1;
    ProviderBuildSafeText(detail, detailCapacity, limit, text, strlen(text),
        ' ');
}

static gX_I0 ProviderFormatDetail(gX_I8 *detail, gX_U32 detailCapacity,
    const char *prefix, const char *suffix)
{
    std::string message;
    if (prefix) message += prefix;
    if (suffix) message += suffix;
    ProviderSetDetail(detail, detailCapacity, message.c_str());
}

static gX_I0 ProviderBuildDescription(const gX_I8 *path, gX_I8 *out,
    size_t outSize)
{
    if (!out || outSize == 0) return;
    out[0] = '\0';
    size_t maxBytes = (size_t)GX_PROVIDER_DESCRIPTION_CAP;
    if (maxBytes >= outSize) maxBytes = outSize - 1;
    const char *prefix = GX_PROVIDER_DESCRIPTION_PREFIX;
    size_t prefixLength = strlen(prefix);
    if (prefixLength > maxBytes) prefixLength = maxBytes;
    memcpy(out, prefix, prefixLength);
    size_t written = prefixLength;
    out[written] = '\0';
    const char *base = gX_Path_Basename(path);
    if (!base || !base[0]) base = "script";
    ProviderAppendSanitized(out, outSize, &written, maxBytes, base,
        strlen(base), '?');
}

//[ai: idea=GX-I338] platform path comparison and containment helpers.
static gX_I1 ProviderPathEqual(const char *left, const char *right)
{
    if (!left || !right) return 0;
#if defined(_WIN32)
    return _stricmp(left, right) == 0 ? 1 : 0;
#else
    return strcmp(left, right) == 0 ? 1 : 0;
#endif
}

static gX_I1 ProviderPathPrefixEqual(const char *left, const char *right,
    size_t length)
{
#if defined(_WIN32)
    return _strnicmp(left, right, length) == 0 ? 1 : 0;
#else
    return strncmp(left, right, length) == 0 ? 1 : 0;
#endif
}

#if defined(_WIN32)
static char *ProviderWindowsFinalPath(const char *path)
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

static gX_I1 ProviderForbiddenRoot(const char *resolved)
{
    if (!resolved || !resolved[0]) return 1;
    static const char *roots[] = {"/proc", "/sys", "/dev"};
    for (gX_U32 i = 0; i < (gX_U32)(sizeof(roots) / sizeof(roots[0])); i++) {
        size_t length = strlen(roots[i]);
        if (strncmp(resolved, roots[i], length) == 0
            && (resolved[length] == 0 || resolved[length] == '/'))
            return 1;
    }
    return 0;
}

static gX_I1 ProviderRealPath(const char *path, gX_I8 *out, size_t outSize)
{
    if (!path || !path[0] || !out || outSize < 2) return 0;
#if defined(_WIN32)
    struct _stat64 info;
    if (_stat64(path, &info) != 0) return 0;
    char *resolved = ProviderWindowsFinalPath(path);
    if (!resolved) resolved = _fullpath(NULL, path, 0);
#else
    char *resolved = realpath(path, NULL);
#endif
    if (!resolved) return 0;
    size_t length = strlen(resolved);
    if (length + 1 > outSize) {
        free(resolved);
        return 0;
    }
    memcpy(out, resolved, length + 1);
    free(resolved);
    return 1;
}

static gX_I1 ProviderPathWithinRoot(const char *candidate, const char *root)
{
    if (!candidate || !candidate[0] || !root || !root[0]) return 0;
    size_t rootLength = strlen(root);
#if defined(_WIN32)
    while (rootLength > 1
        && (root[rootLength - 1] == '/' || root[rootLength - 1] == '\\'))
        rootLength--;
#else
    while (rootLength > 1 && root[rootLength - 1] == '/')
        rootLength--;
#endif
    if (rootLength == 0) return 0;
    if (rootLength == 1 && root[0] == '/') return candidate[0] == '/';
    if (!ProviderPathPrefixEqual(candidate, root, rootLength)) return 0;
    char next = candidate[rootLength];
#if defined(_WIN32)
    return next == 0 || next == '/' || next == '\\';
#else
    return next == 0 || next == '/';
#endif
}

static gX_I1 ProviderPathRelative(const char *root, const char *candidate,
    gX_I8 *relativeOut, size_t relativeCapacity)
{
    if (!relativeOut || relativeCapacity < 2) return 0;
    relativeOut[0] = '\0';
    if (!ProviderPathWithinRoot(candidate, root)) return 0;
    size_t rootLength = strlen(root);
#if defined(_WIN32)
    while (rootLength > 1
        && (root[rootLength - 1] == '/' || root[rootLength - 1] == '\\'))
        rootLength--;
#else
    while (rootLength > 1 && root[rootLength - 1] == '/')
        rootLength--;
#endif
    if (strlen(candidate) <= rootLength) return 0;
    const char *cursor = candidate + rootLength;
#if defined(_WIN32)
    if (*cursor == '/' || *cursor == '\\') cursor++;
#else
    if (*cursor == '/') cursor++;
#endif
    if (!*cursor) return 0;
    size_t length = strlen(cursor);
    if (length + 1 > relativeCapacity) return 0;
    memcpy(relativeOut, cursor, length + 1);
    return 1;
}

static gX_I1 ProviderRelativeSafe(const char *relative)
{
    if (!relative || !relative[0]) return 0;
    if (relative[0] == '/' || relative[0] == '\\') return 0;
    if (strchr(relative, ':')) return 0;
    const char *cursor = relative;
    while (*cursor) {
        while (*cursor == '/' || *cursor == '\\') cursor++;
        const char *start = cursor;
        while (*cursor && *cursor != '/' && *cursor != '\\') cursor++;
        if ((size_t)(cursor - start) == 2 && start[0] == '.'
            && start[1] == '.')
            return 0;
    }
    return 1;
}

#if defined(_WIN32)
typedef struct _stat64 gX_ProviderStat;
static gX_I1 ProviderStatPath(const char *path, gX_ProviderStat *info)
{
    return _stat64(path, info) == 0 ? 1 : 0;
}
static gX_I1 ProviderFstatFd(int fd, gX_ProviderStat *info)
{
    return _fstat64(fd, info) == 0 ? 1 : 0;
}
static gX_I1 ProviderStatRegular(const gX_ProviderStat *info)
{
    return (info->st_mode & _S_IFMT) == _S_IFREG ? 1 : 0;
}
static gX_I1 ProviderStatDirectory(const gX_ProviderStat *info)
{
    return (info->st_mode & _S_IFMT) == _S_IFDIR ? 1 : 0;
}
static int ProviderOpenRead(const char *path)
{
    return _open(path, _O_RDONLY | _O_BINARY);
}
static gX_I64 ProviderReadFd(int fd, void *buffer, size_t count)
{
    return (gX_I64)_read(fd, buffer, (unsigned int)count);
}
static gX_I0 ProviderCloseFd(int fd)
{
    _close(fd);
}
#else
typedef struct stat gX_ProviderStat;
static gX_I1 ProviderStatPath(const char *path, gX_ProviderStat *info)
{
    return stat(path, info) == 0 ? 1 : 0;
}
static gX_I1 ProviderFstatFd(int fd, gX_ProviderStat *info)
{
    return fstat(fd, info) == 0 ? 1 : 0;
}
static gX_I1 ProviderStatRegular(const gX_ProviderStat *info)
{
    return S_ISREG(info->st_mode) ? 1 : 0;
}
static gX_I1 ProviderStatDirectory(const gX_ProviderStat *info)
{
    return S_ISDIR(info->st_mode) ? 1 : 0;
}
static int ProviderOpenRead(const char *path)
{
    int flags = O_RDONLY;
#ifdef O_CLOEXEC
    flags |= O_CLOEXEC;
#endif
#ifdef O_NOFOLLOW
    flags |= O_NOFOLLOW;
#endif
    return open(path, flags);
}
static gX_I64 ProviderReadFd(int fd, void *buffer, size_t count)
{
    return (gX_I64)read(fd, buffer, count);
}
static gX_I0 ProviderCloseFd(int fd)
{
    close(fd);
}
#endif

//[ai: idea=GX-I338] root admission and bounded no-follow script file load.
static gX_I32 ProviderAdmitScriptPath(const char *root,
    const char *canonicalPath, gX_I8 *resolvedOut, size_t resolvedCapacity,
    gX_I8 *detail, gX_U32 detailCapacity)
{
    if (detail && detailCapacity) detail[0] = '\0';
    if (!root || !root[0]) root = "resources/script";
    if (!canonicalPath || !canonicalPath[0]) {
        ProviderSetDetail(detail, detailCapacity, "missing script path");
        return GX_AGENT_PROVIDER_FAILED;
    }
    size_t pathLength = strlen(canonicalPath);
    if (pathLength >= (size_t)GX_AGENT_PROVIDER_MAX_SCRIPT_PATH
        || pathLength >= (size_t)GX_SCRIPT_PATH_MAX) {
        ProviderSetDetail(detail, detailCapacity, "script path too long");
        return GX_AGENT_PROVIDER_FAILED;
    }
    gX_I8 rootReal[GX_PROVIDER_PATH_BUFFER];
    if (!ProviderRealPath(root, rootReal, sizeof(rootReal))) {
        ProviderSetDetail(detail, detailCapacity,
            "script root unavailable");
        return GX_AGENT_PROVIDER_FAILED;
    }
    if (ProviderForbiddenRoot((const char *)rootReal)) {
        ProviderSetDetail(detail, detailCapacity,
            "script root is not admitted");
        return GX_AGENT_PROVIDER_FAILED;
    }
    gX_ProviderStat rootInfo;
    if (!ProviderStatPath((const char *)rootReal, &rootInfo)
        || !ProviderStatDirectory(&rootInfo)) {
        ProviderSetDetail(detail, detailCapacity,
            "script root is not a directory");
        return GX_AGENT_PROVIDER_FAILED;
    }
    gX_I8 nowReal[GX_PROVIDER_PATH_BUFFER];
    if (!ProviderRealPath(canonicalPath, nowReal, sizeof(nowReal))) {
        ProviderSetDetail(detail, detailCapacity, "script file not found");
        return GX_AGENT_PROVIDER_FAILED;
    }
    if (!ProviderPathEqual((const char *)nowReal, canonicalPath)) {
        ProviderSetDetail(detail, detailCapacity,
            "script path is not canonical");
        return GX_AGENT_PROVIDER_FAILED;
    }
    if (ProviderForbiddenRoot((const char *)nowReal)) {
        ProviderSetDetail(detail, detailCapacity,
            "script path is not admitted under the script root");
        return GX_AGENT_PROVIDER_FAILED;
    }
    const gX_I8 *extension = gX_Path_Extension((const gX_I8 *)nowReal);
    if (!extension || strcmp((const char *)extension, ".as") != 0) {
        ProviderSetDetail(detail, detailCapacity, "script must be .as");
        return GX_AGENT_PROVIDER_FAILED;
    }
    if (!ProviderPathWithinRoot((const char *)nowReal,
            (const char *)rootReal)) {
        ProviderSetDetail(detail, detailCapacity,
            "script path is not admitted under the script root");
        return GX_AGENT_PROVIDER_FAILED;
    }
    gX_I8 relative[GX_PROVIDER_PATH_BUFFER];
    if (!ProviderPathRelative((const char *)rootReal,
            (const char *)nowReal, relative, sizeof(relative))
        || !ProviderRelativeSafe((const char *)relative)) {
        ProviderSetDetail(detail, detailCapacity,
            "script path is not admitted under the script root");
        return GX_AGENT_PROVIDER_FAILED;
    }
    char joined[GX_PROVIDER_PATH_BUFFER];
    int written = snprintf(joined, sizeof(joined), "%s/%s",
        (const char *)rootReal, (const char *)relative);
    if (written <= 0 || (size_t)written >= sizeof(joined)) {
        ProviderSetDetail(detail, detailCapacity, "script path too long");
        return GX_AGENT_PROVIDER_FAILED;
    }
    gX_I8 againReal[GX_PROVIDER_PATH_BUFFER];
    if (!ProviderRealPath(joined, againReal, sizeof(againReal))) {
        ProviderSetDetail(detail, detailCapacity, "script file not found");
        return GX_AGENT_PROVIDER_FAILED;
    }
    if (!ProviderPathEqual((const char *)againReal, canonicalPath)) {
        ProviderSetDetail(detail, detailCapacity,
            "script path is not admitted under the script root");
        return GX_AGENT_PROVIDER_FAILED;
    }
    gX_ProviderStat info;
    if (!ProviderStatPath(canonicalPath, &info)) {
        ProviderSetDetail(detail, detailCapacity, "script file not found");
        return GX_AGENT_PROVIDER_FAILED;
    }
    if (!ProviderStatRegular(&info)) {
        ProviderSetDetail(detail, detailCapacity,
            "script is not a regular file");
        return GX_AGENT_PROVIDER_FAILED;
    }
    if (info.st_size < 0) {
        ProviderSetDetail(detail, detailCapacity,
            "script is not a regular file");
        return GX_AGENT_PROVIDER_FAILED;
    }
    if ((gX_U64)info.st_size
        > (gX_U64)GX_AGENT_PROVIDER_MAX_SCRIPT_BYTES) {
        ProviderSetDetail(detail, detailCapacity,
            "script exceeds size limit");
        return GX_AGENT_PROVIDER_TOO_LARGE;
    }
    if (resolvedOut && resolvedCapacity >= 2) {
        if (pathLength + 1 > resolvedCapacity) {
            ProviderSetDetail(detail, detailCapacity, "script path too long");
            return GX_AGENT_PROVIDER_FAILED;
        }
        memcpy(resolvedOut, canonicalPath, pathLength + 1);
    }
    return GX_AGENT_PROVIDER_OK;
}

static gX_I32 ProviderReadScriptFile(const char *path, gX_I8 **textOut,
    gX_U32 *lengthOut, gX_I64 *mtimeOut, gX_I8 *detail, gX_U32 detailCapacity)
{
    if (textOut) *textOut = NULL;
    if (lengthOut) *lengthOut = 0;
    if (mtimeOut) *mtimeOut = 0;
    int fd = ProviderOpenRead(path);
    if (fd < 0) {
        ProviderSetDetail(detail, detailCapacity, "script file open failed");
        return GX_AGENT_PROVIDER_FAILED;
    }
    gX_ProviderStat info;
    if (!ProviderFstatFd(fd, &info)) {
        ProviderCloseFd(fd);
        ProviderSetDetail(detail, detailCapacity, "script file stat failed");
        return GX_AGENT_PROVIDER_FAILED;
    }
    if (!ProviderStatRegular(&info)) {
        ProviderCloseFd(fd);
        ProviderSetDetail(detail, detailCapacity,
            "script is not a regular file");
        return GX_AGENT_PROVIDER_FAILED;
    }
    if (info.st_size < 0
        || (gX_U64)info.st_size
            > (gX_U64)GX_AGENT_PROVIDER_MAX_SCRIPT_BYTES) {
        ProviderCloseFd(fd);
        ProviderSetDetail(detail, detailCapacity,
            "script exceeds size limit");
        return GX_AGENT_PROVIDER_TOO_LARGE;
    }
    size_t size = (size_t)info.st_size;
    gX_I8 *buffer = (gX_I8 *)malloc(size + 1);
    if (!buffer) {
        ProviderCloseFd(fd);
        ProviderSetDetail(detail, detailCapacity,
            "script buffer allocation failed");
        return GX_AGENT_PROVIDER_FAILED;
    }
    size_t offset = 0;
    while (offset < size) {
        gX_I64 got = ProviderReadFd(fd, buffer + offset, size - offset);
        if (got < 0) {
#if !defined(_WIN32)
            if (errno == EINTR) continue;
#endif
            free(buffer);
            ProviderCloseFd(fd);
            ProviderSetDetail(detail, detailCapacity, "script read failed");
            return GX_AGENT_PROVIDER_FAILED;
        }
        if (got == 0) break;
        offset += (size_t)got;
    }
    ProviderCloseFd(fd);
    if (offset != size) {
        free(buffer);
        ProviderSetDetail(detail, detailCapacity, "script read incomplete");
        return GX_AGENT_PROVIDER_FAILED;
    }
    buffer[size] = '\0';
    if (textOut) *textOut = buffer;
    else free(buffer);
    if (lengthOut) *lengthOut = (gX_U32)size;
    if (mtimeOut) *mtimeOut = (gX_I64)info.st_mtime;
    return GX_AGENT_PROVIDER_OK;
}

//[ai: idea=GX-I338] provider table lookup, pruning and basename convention.
static gX_I1 ProviderSuffixValid(const char *suffix)
{
    if (!suffix) return 0;
    size_t length = strlen(suffix);
    if (length < 1 || length > 40) return 0;
    for (size_t i = 0; i < length; i++) {
        char c = suffix[i];
        if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9')
                || c == '_'))
            return 0;
    }
    if (strcmp(suffix, "load") == 0) return 0;
    return 1;
}

static gX_I1 ProviderFunctionSignatureValid(asIScriptFunction *func,
    const char *funcName)
{
    if (!func || !funcName) return 0;
    const char *nameSpace = func->GetNamespace();
    if (nameSpace && nameSpace[0]) return 0;
    const char *name = func->GetName();
    if (!name || strcmp(name, funcName) != 0) return 0;
    const char *declaration = func->GetDeclaration(false, false, false);
    if (!declaration) return 0;
    char expected[128];
    snprintf(expected, sizeof(expected), "string %s(const string&in)",
        funcName);
    return strcmp(declaration, expected) == 0 ? 1 : 0;
}

static gX_Script *ProviderFindScript(const char *path, gX_U32 *indexOut)
{
    if (!g_scripting.loaded || !path || !path[0]) return NULL;
    if (!g_scripting.scripts.data || !g_scripting.scripts.meta) return NULL;
    gX_Script *scripts = (gX_Script *)g_scripting.scripts.data;
    for (gX_U32 i = 0; i < g_scripting.scripts.amount; i++) {
        if (!g_scripting.scripts.meta[i].USED) continue;
        gX_Script *script = &scripts[i];
        if (!script->providerOwned || !script->path[0]) continue;
        if (ProviderPathEqual((const char *)script->path, path)) {
            if (indexOut) *indexOut = i;
            return script;
        }
    }
    return NULL;
}

static gX_I0 ProviderPruneScripts(void)
{
    for (gX_U32 i = 0; i < GX_AGENT_PROVIDER_MAX_SCRIPTS; i++) {
        if (!s_providerScripts[i].used) continue;
        if (!ProviderFindScript((const char *)s_providerScripts[i].path,
                NULL)) {
            s_providerScripts[i].used = 0;
            s_providerScripts[i].path[0] = '\0';
        }
    }
}

static gX_I1 ProviderPathLoadedOutside(const char *resolvedPath)
{
    if (!g_scripting.loaded) return 0;
    if (!g_scripting.scripts.data || !g_scripting.scripts.meta) return 0;
    gX_Script *scripts = (gX_Script *)g_scripting.scripts.data;
    for (gX_U32 i = 0; i < g_scripting.scripts.amount; i++) {
        if (!g_scripting.scripts.meta[i].USED) continue;
        gX_Script *script = &scripts[i];
        if (script->providerOwned) continue;
        if (!script->path[0]) continue;
        if (ProviderPathEqual((const char *)script->path, resolvedPath))
            return 1;
        gX_I8 canonical[GX_PROVIDER_PATH_BUFFER];
        if (script->loaded
            && ProviderRealPath((const char *)script->path, canonical,
                sizeof(canonical))
            && ProviderPathEqual((const char *)canonical, resolvedPath))
            return 1;
    }
    return 0;
}

static gX_I0 ProviderModuleNameFromPath(const char *path, gX_I8 *out,
    size_t outSize)
{
    if (!out || outSize == 0) return;
    out[0] = '\0';
    const gX_I8 *base = gX_Path_Basename((const gX_I8 *)path);
    snprintf((char *)out, outSize, "%s", base ? (const char *)base : "");
    char *dot = strrchr((char *)out, '.');
    if (dot) *dot = '\0';
}

static gX_I1 ProviderBasenameCollision(const char *path, gX_Script *exclude,
    gX_I8 *detail, gX_U32 detailCapacity)
{
    const char *newBase = (const char *)gX_Path_Basename(
        (const gX_I8 *)path);
    if (!newBase || !newBase[0]) return 0;
    if (!g_scripting.scripts.data || !g_scripting.scripts.meta) return 0;
    gX_Script *scripts = (gX_Script *)g_scripting.scripts.data;
    for (gX_U32 i = 0; i < g_scripting.scripts.amount; i++) {
        if (!g_scripting.scripts.meta[i].USED) continue;
        gX_Script *script = &scripts[i];
        if (script == exclude) continue;
        if (!script->path[0]) continue;
        const char *base = (const char *)gX_Path_Basename(
            (const gX_I8 *)script->path);
        if (base && base[0] && ProviderPathEqual(newBase, base)) {
            ProviderFormatDetail(detail, detailCapacity,
                "script basename already loaded: ", newBase);
            return 1;
        }
    }
    return 0;
}

static gX_I1 ProviderFunctionNameForCommand(const gX_I8 *command,
    gX_I8 *funcName, size_t funcNameSize)
{
    if (!command || strncmp((const char *)command, "script.", 7) != 0)
        return 0;
    const char *suffix = (const char *)command + 7;
    if (!ProviderSuffixValid(suffix)) return 0;
    int written = snprintf((char *)funcName, funcNameSize, "AgentCmd_%s",
        suffix);
    return written > 0 && (size_t)written < funcNameSize ? 1 : 0;
}

//[ai: idea=GX-I338] strict module command scan and cross-script validation.
static gX_I1 ProviderScanCommands(asIScriptModule *module, gX_Script *owner,
    gX_ProviderCommandRecord *out, gX_U32 maxOut, gX_U32 *countOut,
    gX_I8 *detail, gX_U32 detailCapacity)
{
    if (countOut) *countOut = 0;
    if (!module) {
        ProviderSetDetail(detail, detailCapacity, "script module unavailable");
        return 0;
    }
    asUINT functionCount = module->GetFunctionCount();
    gX_U32 count = 0;
    for (asUINT i = 0; i < functionCount; i++) {
        asIScriptFunction *func = module->GetFunctionByIndex(i);
        if (!func) continue;
        if (func->IsShared()) {
            ProviderFormatDetail(detail, detailCapacity,
                "shared script functions are not supported: ",
                func->GetName() ? func->GetName() : "?");
            return 0;
        }
        const char *name = func->GetName();
        if (!name || strncmp(name, "AgentCmd_", 9) != 0) continue;
        const char *suffix = name + 9;
        if (!ProviderSuffixValid(suffix)) {
            ProviderFormatDetail(detail, detailCapacity,
                "invalid AgentCmd_ function name: ", name);
            return 0;
        }
        if (!ProviderFunctionSignatureValid(func, name)) {
            ProviderFormatDetail(detail, detailCapacity,
                "invalid AgentCmd_ signature: ", name);
            return 0;
        }
        if (!out || count >= maxOut) {
            ProviderSetDetail(detail, detailCapacity,
                "provider command limit reached");
            return 0;
        }
        for (gX_U32 j = 0; j < count; j++) {
            if (strcmp((const char *)out[j].suffix, suffix) == 0) {
                ProviderFormatDetail(detail, detailCapacity,
                    "duplicate AgentCmd_ function: ", name);
                return 0;
            }
        }
        memset(&out[count], 0, sizeof(out[count]));
        snprintf((char *)out[count].suffix, sizeof(out[count].suffix),
            "%s", suffix);
        snprintf((char *)out[count].funcName, sizeof(out[count].funcName),
            "%s", name);
        snprintf((char *)out[count].wireName, sizeof(out[count].wireName),
            "script.%s", suffix);
        out[count].owner = owner;
        count++;
    }
    asUINT typeCount = module->GetObjectTypeCount();
    for (asUINT i = 0; i < typeCount; i++) {
        asITypeInfo *type = module->GetObjectTypeByIndex(i);
        if (type && (type->GetFlags() & asOBJ_SHARED) != 0) {
            ProviderFormatDetail(detail, detailCapacity,
                "shared script types are not supported: ",
                type->GetName() ? type->GetName() : "?");
            return 0;
        }
    }
    if (countOut) *countOut = count;
    return 1;
}

static gX_I1 ProviderAppendModuleCommands(asIScriptModule *module,
    gX_Script *owner, gX_ProviderCommandRecord *records, gX_U32 *total,
    gX_I8 *detail, gX_U32 detailCapacity)
{
    gX_ProviderCommandRecord temp[GX_AGENT_PROVIDER_MAX_COMMANDS];
    memset(temp, 0, sizeof(temp));
    gX_U32 tempCount = 0;
    if (!ProviderScanCommands(module, owner, temp,
            GX_AGENT_PROVIDER_MAX_COMMANDS, &tempCount, detail,
            detailCapacity))
        return 0;
    if (tempCount == 0) {
        ProviderSetDetail(detail, detailCapacity,
            "provider script has no AgentCmd_ functions");
        return 0;
    }
    if (*total + tempCount > (gX_U32)GX_AGENT_PROVIDER_MAX_COMMANDS) {
        ProviderSetDetail(detail, detailCapacity,
            "provider command limit reached");
        return 0;
    }
    for (gX_U32 j = 0; j < tempCount; j++) {
        for (gX_U32 k = 0; k < *total; k++) {
            if (strcmp((const char *)records[k].wireName,
                    (const char *)temp[j].wireName) == 0) {
                ProviderFormatDetail(detail, detailCapacity,
                    "duplicate script command: ", (const char *)temp[j].wireName);
                return 0;
            }
        }
        records[(*total)++] = temp[j];
    }
    return 1;
}

static gX_I1 ProviderCollectCommands(gX_Script *replaceOld,
    gX_Script *candidate, gX_ProviderCommandRecord *records,
    gX_U32 *countOut, gX_I8 *detail, gX_U32 detailCapacity)
{
    gX_U32 total = 0;
    for (gX_U32 i = 0; i < GX_AGENT_PROVIDER_MAX_SCRIPTS; i++) {
        if (!s_providerScripts[i].used) continue;
        gX_Script *script = ProviderFindScript(
            (const char *)s_providerScripts[i].path, NULL);
        if (!script) {
            ProviderSetDetail(detail, detailCapacity,
                "provider script state invalid");
            return 0;
        }
        if (replaceOld && script == replaceOld) continue;
        if (!script->loaded || !script->compiled || !script->module) {
            ProviderSetDetail(detail, detailCapacity,
                "provider script state invalid");
            return 0;
        }
        if (!ProviderAppendModuleCommands((asIScriptModule *)script->module,
                script, records, &total, detail, detailCapacity))
            return 0;
    }
    if (candidate) {
        if (!candidate->loaded || !candidate->compiled
            || !candidate->module) {
            ProviderSetDetail(detail, detailCapacity,
                "provider script state invalid");
            return 0;
        }
        if (!ProviderAppendModuleCommands(
                (asIScriptModule *)candidate->module, candidate, records,
                &total, detail, detailCapacity))
            return 0;
    }
    if (countOut) *countOut = total;
    return 1;
}

//[ai: idea=GX-I338] deterministic describe with UTF-8-safe bounded text.
static gX_I32 ProviderCommandRecordCompare(const gX_I0 *left,
    const gX_I0 *right)
{
    const gX_ProviderCommandRecord *a =
        (const gX_ProviderCommandRecord *)left;
    const gX_ProviderCommandRecord *b =
        (const gX_ProviderCommandRecord *)right;
    return strcmp((const char *)a->wireName, (const char *)b->wireName);
}

static gX_I32 ProviderDescribe(gX_I0 *user, gX_AgentProviderCommand *out,
    gX_U32 maxCommands, gX_U32 *count)
{
    (void)user;
    if (count) *count = 0;
    if (!out || !count || maxCommands == 0)
        return GX_AGENT_PROVIDER_FAILED;
    if (!g_scripting.loaded || !g_scripting.engine)
        return GX_AGENT_PROVIDER_FAILED;
    ProviderPruneScripts();
    gX_ProviderCommandRecord records[GX_AGENT_PROVIDER_MAX_COMMANDS];
    memset(records, 0, sizeof(records));
    gX_U32 total = 0;
    if (!ProviderCollectCommands(NULL, NULL, records, &total, NULL, 0))
        return GX_AGENT_PROVIDER_FAILED;
    if (total > maxCommands || total > (gX_U32)GX_AGENT_PROVIDER_MAX_COMMANDS)
        return GX_AGENT_PROVIDER_FAILED;
    for (gX_U32 i = 0; i < total; i++) {
        const gX_I8 *sourcePath = records[i].owner
            ? records[i].owner->path : (const gX_I8 *)"script";
        ProviderBuildDescription(sourcePath, records[i].description,
            sizeof(records[i].description));
    }
    if (total > 1) {
        qsort(records, total, sizeof(records[0]),
            (int (*)(const void *, const void *))
                ProviderCommandRecordCompare);
    }
    memset(s_providerDescribeNames, 0, sizeof(s_providerDescribeNames));
    memset(s_providerDescribeDescriptions, 0,
        sizeof(s_providerDescribeDescriptions));
    for (gX_U32 i = 0; i < total; i++) {
        memcpy(s_providerDescribeNames[i], records[i].wireName,
            sizeof(s_providerDescribeNames[i]));
        memcpy(s_providerDescribeDescriptions[i], records[i].description,
            sizeof(s_providerDescribeDescriptions[i]));
        out[i].name = s_providerDescribeNames[i];
        out[i].description = s_providerDescribeDescriptions[i];
    }
    *count = total;
    return GX_AGENT_PROVIDER_OK;
}

//[ai: idea=GX-I338] compile-only candidate transaction and safe reload.
static gX_I32 ProviderBuildCandidate(const char *canonicalPath,
    gX_Script *candidate, gX_I8 *detail, gX_U32 detailCapacity)
{
    gX_Script_Init(candidate);
    candidate->providerOwned = 1;
    if (!g_scripting.engine) {
        ProviderSetDetail(detail, detailCapacity, "scripting engine unavailable");
        return GX_AGENT_PROVIDER_UNAVAILABLE;
    }
    gX_I8 *text = NULL;
    gX_U32 length = 0;
    gX_I64 mtime = 0;
    gX_I32 readStatus = ProviderReadScriptFile(canonicalPath, &text, &length,
        &mtime, detail, detailCapacity);
    if (readStatus != GX_AGENT_PROVIDER_OK)
        return readStatus;
    if (strlen(canonicalPath) >= (size_t)GX_SCRIPT_PATH_MAX) {
        free(text);
        ProviderSetDetail(detail, detailCapacity, "script path too long");
        return GX_AGENT_PROVIDER_FAILED;
    }
    snprintf((char *)candidate->path, sizeof(candidate->path), "%s",
        canonicalPath);
    ProviderModuleNameFromPath(canonicalPath, candidate->name,
        sizeof(candidate->name));
    candidate->text = text;
    candidate->length = length;
    candidate->mtime = mtime;
    candidate->loaded = 1;
    candidate->execute = 0;
    g_scripting.lastError[0] = '\0';
    gX_I32 compileStatus = gX_Script_CompileModuleDeferred(candidate,
        g_scripting.engine);
    if (compileStatus != 0) {
        if (detail && detailCapacity) {
            if (g_scripting.lastError[0])
                ProviderSetDetail(detail, detailCapacity,
                    (const char *)g_scripting.lastError);
            else
                ProviderSetDetail(detail, detailCapacity,
                    "script compile failed");
        }
        gX_Script_Unload(candidate);
        memset(candidate, 0, sizeof(*candidate));
        return GX_AGENT_PROVIDER_FAILED;
    }
    return GX_AGENT_PROVIDER_OK;
}

static gX_I32 ProviderLoadScript(gX_I0 *user, const gX_I8 *resolvedPath,
    gX_I1 *alreadyLoaded, gX_I8 *detail, gX_U32 detailCapacity)
{
    (void)user;
    if (alreadyLoaded) *alreadyLoaded = 0;
    if (detail && detailCapacity) detail[0] = '\0';
    if (!g_scripting.loaded || !g_scripting.engine) {
        ProviderSetDetail(detail, detailCapacity, "scripting engine unavailable");
        return GX_AGENT_PROVIDER_UNAVAILABLE;
    }
    ProviderInstallContextCallbacks();
    if (!resolvedPath || !resolvedPath[0]) {
        ProviderSetDetail(detail, detailCapacity, "missing script path");
        return GX_AGENT_PROVIDER_FAILED;
    }
    const char *path = (const char *)resolvedPath;
    if (strlen(path) >= (size_t)GX_AGENT_PROVIDER_MAX_SCRIPT_PATH) {
        ProviderSetDetail(detail, detailCapacity, "script path too long");
        return GX_AGENT_PROVIDER_FAILED;
    }
    ProviderPruneScripts();
    for (gX_U32 i = 0; i < GX_AGENT_PROVIDER_MAX_SCRIPTS; i++) {
        if (!s_providerScripts[i].used) continue;
        if (!ProviderPathEqual((const char *)s_providerScripts[i].path, path))
            continue;
        gX_Script *existing = ProviderFindScript(path, NULL);
        if (!existing || !existing->loaded || !existing->compiled
            || !existing->module) {
            ProviderSetDetail(detail, detailCapacity,
                "provider script state invalid");
            return GX_AGENT_PROVIDER_FAILED;
        }
        gX_ProviderCommandRecord records[GX_AGENT_PROVIDER_MAX_COMMANDS];
        gX_U32 count = 0;
        if (!ProviderCollectCommands(NULL, NULL, records, &count, detail,
                detailCapacity))
            return GX_AGENT_PROVIDER_FAILED;
        if (alreadyLoaded) *alreadyLoaded = 1;
        return GX_AGENT_PROVIDER_OK;
    }
    const char *root = getenv("GX_SCRIPT_DIR");
    if (!root || !root[0]) root = "resources/script";
    gX_I8 canonical[GX_PROVIDER_PATH_BUFFER];
    gX_I32 admitted = ProviderAdmitScriptPath(root, path, canonical,
        sizeof(canonical), detail, detailCapacity);
    if (admitted != GX_AGENT_PROVIDER_OK)
        return admitted;
    if (!ProviderPathEqual((const char *)canonical, path)) {
        ProviderSetDetail(detail, detailCapacity,
            "script path is not canonical");
        return GX_AGENT_PROVIDER_FAILED;
    }
    if (ProviderPathLoadedOutside((const char *)canonical)) {
        ProviderSetDetail(detail, detailCapacity,
            "script path already loaded outside provider");
        return GX_AGENT_PROVIDER_FAILED;
    }
    if (ProviderBasenameCollision((const char *)canonical, NULL, detail,
            detailCapacity))
        return GX_AGENT_PROVIDER_FAILED;
    gX_U32 usedScripts = 0;
    for (gX_U32 i = 0; i < GX_AGENT_PROVIDER_MAX_SCRIPTS; i++) {
        if (s_providerScripts[i].used) usedScripts++;
    }
    if (usedScripts >= (gX_U32)GX_AGENT_PROVIDER_MAX_SCRIPTS) {
        ProviderSetDetail(detail, detailCapacity,
            "provider script limit reached");
        return GX_AGENT_PROVIDER_FAILED;
    }
    gX_Script candidate;
    gX_I32 built = ProviderBuildCandidate((const char *)canonical, &candidate,
        detail, detailCapacity);
    if (built != GX_AGENT_PROVIDER_OK)
        return built;
    gX_ProviderCommandRecord records[GX_AGENT_PROVIDER_MAX_COMMANDS];
    gX_U32 total = 0;
    if (!ProviderCollectCommands(NULL, &candidate, records, &total, detail,
            detailCapacity)) {
        gX_Script_Unload(&candidate);
        memset(&candidate, 0, sizeof(candidate));
        return GX_AGENT_PROVIDER_FAILED;
    }
    gX_I32 tableSlot = -1;
    for (gX_U32 i = 0; i < GX_AGENT_PROVIDER_MAX_SCRIPTS; i++) {
        if (!s_providerScripts[i].used) {
            tableSlot = (gX_I32)i;
            break;
        }
    }
    if (tableSlot < 0) {
        gX_Script_Unload(&candidate);
        memset(&candidate, 0, sizeof(candidate));
        ProviderSetDetail(detail, detailCapacity,
            "provider script limit reached");
        return GX_AGENT_PROVIDER_FAILED;
    }
    gX_Script *slot = (gX_Script *)gX_Heap_Add_FirstEmpty_NoPtr(
        &g_scripting.scripts);
    if (!slot) {
        gX_Script_Unload(&candidate);
        memset(&candidate, 0, sizeof(candidate));
        ProviderSetDetail(detail, detailCapacity, "script slot unavailable");
        return GX_AGENT_PROVIDER_FAILED;
    }
    *slot = candidate;
    memset(&candidate, 0, sizeof(candidate));
    slot->providerOwned = 1;
    slot->providerGlobalsReady = 0;
    slot->providerGlobalsFailed = 0;
    slot->execute = 0;
    slot->context = NULL;
    memset(&s_providerScripts[tableSlot], 0,
        sizeof(s_providerScripts[tableSlot]));
    memcpy(s_providerScripts[tableSlot].path, canonical,
        strlen((const char *)canonical) + 1);
    s_providerScripts[tableSlot].used = 1;
    gX_TraceLog_SCRIPTING(gX_LOG_DEBUG, "SCRIPT: provider script loaded");
    return GX_AGENT_PROVIDER_OK;
}

gX_I32 gX_Scripting_ProviderReload(gX_Script *s)
{
    if (!s || !s->providerOwned || !g_scripting.loaded
        || !g_scripting.engine)
        return -1;
    ProviderPruneScripts();
    gX_I1 tracked = 0;
    for (gX_U32 i = 0; i < GX_AGENT_PROVIDER_MAX_SCRIPTS; i++) {
        if (!s_providerScripts[i].used) continue;
        if (ProviderPathEqual((const char *)s_providerScripts[i].path,
                (const char *)s->path)) {
            tracked = 1;
            break;
        }
    }
    if (!tracked) return -1;
    const char *root = getenv("GX_SCRIPT_DIR");
    if (!root || !root[0]) root = "resources/script";
    gX_I8 detail[GX_PROVIDER_DETAIL_MAX];
    detail[0] = '\0';
    gX_I8 admitted[GX_PROVIDER_PATH_BUFFER];
    gX_I32 admitStatus = ProviderAdmitScriptPath(root,
        (const char *)s->path, admitted, sizeof(admitted), detail,
        (gX_U32)sizeof(detail));
    if (admitStatus != GX_AGENT_PROVIDER_OK
        || !ProviderPathEqual((const char *)admitted,
            (const char *)s->path)) {
        gX_TraceLog_SCRIPTING(gX_LOG_WARNING,
            "SCRIPT: provider reload rejected: %s",
            detail[0] ? detail : "path rejected");
        return -1;
    }
    if (ProviderBasenameCollision((const char *)s->path, s, detail,
            (gX_U32)sizeof(detail))) {
        gX_TraceLog_SCRIPTING(gX_LOG_WARNING,
            "SCRIPT: provider reload rejected: %s",
            detail[0] ? detail : "basename collision");
        return -1;
    }
    gX_Script candidate;
    gX_I32 built = ProviderBuildCandidate((const char *)s->path, &candidate,
        detail, (gX_U32)sizeof(detail));
    if (built != GX_AGENT_PROVIDER_OK) {
        gX_TraceLog_SCRIPTING(gX_LOG_WARNING,
            "SCRIPT: provider reload rejected: %s",
            detail[0] ? detail : "compile rejected");
        return -1;
    }
    gX_ProviderCommandRecord records[GX_AGENT_PROVIDER_MAX_COMMANDS];
    gX_U32 total = 0;
    if (!ProviderCollectCommands(s, &candidate, records, &total, detail,
            (gX_U32)sizeof(detail))) {
        gX_Script_Unload(&candidate);
        memset(&candidate, 0, sizeof(candidate));
        gX_TraceLog_SCRIPTING(gX_LOG_WARNING,
            "SCRIPT: provider reload rejected: %s",
            detail[0] ? detail : "validation rejected");
        return -1;
    }
    gX_Script old = *s;
    *s = candidate;
    memset(&candidate, 0, sizeof(candidate));
    s->providerOwned = 1;
    s->providerGlobalsReady = 0;
    s->providerGlobalsFailed = 0;
    s->execute = 0;
    s->context = NULL;
    //[ai: idea=GX-I338] global destructors on discard cannot poison shell state.
    gX_I32 savedFailures = g_scripting.shellFailures;
    gX_I32 savedExitCode = g_scripting.shellExitCode;
    gX_I1 savedLoop = maindata.loop;
    gX_Script_Unload(&old);
    g_scripting.shellFailures = savedFailures;
    g_scripting.shellExitCode = savedExitCode;
    maindata.loop = savedLoop;
    gX_TraceLog_SCRIPTING(gX_LOG_DEBUG, "SCRIPT: provider script reloaded");
    return 0;
}

//[ai: idea=GX-I338] shared per-invocation watchdog guard and env limits.
static gX_U64 ProviderParseLimit(const char *text, gX_U64 fallback,
    gX_U64 minimum, gX_U64 maximum)
{
    if (!text || !text[0]) return fallback;
    if (text[0] < '0' || text[0] > '9') return fallback;
    errno = 0;
    char *end = NULL;
    unsigned long long parsed = strtoull(text, &end, 10);
    if (errno != 0 || !end || end == text || *end != '\0')
        return fallback;
    gX_U64 value = (gX_U64)parsed;
    if (value < minimum) value = minimum;
    if (value > maximum) value = maximum;
    return value;
}

static gX_I0 ProviderInitWatchdog(gX_ProviderWatchdog *watchdog)
{
    const char *timeoutText = getenv("GX_T_AGENT_PROVIDER_TIMEOUT_MS");
    const char *linesText = getenv("GX_T_AGENT_PROVIDER_MAX_LINES");
    gX_U64 timeoutMs = ProviderParseLimit(timeoutText,
        GX_PROVIDER_DEFAULT_TIMEOUT_MS, 1, GX_PROVIDER_MAX_TIMEOUT_MS);
    *watchdog = gX_ProviderWatchdog();
    watchdog->deadline = std::chrono::steady_clock::now()
        + std::chrono::milliseconds((long long)timeoutMs);
    watchdog->lines = 0;
    watchdog->maxLines = ProviderParseLimit(linesText,
        GX_PROVIDER_DEFAULT_MAX_LINES, 1, GX_PROVIDER_MAX_LINES_LIMIT);
    watchdog->timedOut = 0;
    watchdog->failed = 0;
    watchdog->contextCount = 0;
}

static gX_I0 ProviderWatchdogAbortAll(gX_ProviderWatchdog *watchdog)
{
    if (!watchdog) return;
    for (gX_U32 i = 0; i < watchdog->contextCount; i++) {
        if (watchdog->contexts[i]) watchdog->contexts[i]->Abort();
    }
}

static gX_I0 ProviderWatchdogSampleDeadline(gX_ProviderWatchdog *watchdog)
{
    if (!watchdog || watchdog->timedOut || watchdog->failed) return;
    if (std::chrono::steady_clock::now() >= watchdog->deadline) {
        watchdog->timedOut = 1;
        ProviderWatchdogAbortAll(watchdog);
    }
}

static void ProviderWatchdogLineCallback(asIScriptContext *ctx)
{
    gX_ProviderWatchdog *watchdog = s_providerWatchdog;
    if (!ctx || !watchdog) return;
    if (watchdog->timedOut || watchdog->failed) {
        ctx->Abort();
        return;
    }
    watchdog->lines++;
    gX_I1 expire = 0;
    if (watchdog->lines >= watchdog->maxLines) expire = 1;
    if (std::chrono::steady_clock::now() >= watchdog->deadline) expire = 1;
    if (expire) {
        watchdog->timedOut = 1;
        ProviderWatchdogAbortAll(watchdog);
        ctx->Abort();
    }
}

gX_I1 gX_Scripting_ProviderWatchdogActive(gX_I0)
{
    return s_providerWatchdog ? 1 : 0;
}

gX_I1 gX_Scripting_ProviderWatchdogTimedOut(gX_I0)
{
    return (s_providerWatchdog && s_providerWatchdog->timedOut) ? 1 : 0;
}

gX_I1 gX_Scripting_ProviderWatchdogFailed(gX_I0)
{
    return (s_providerWatchdog && s_providerWatchdog->failed) ? 1 : 0;
}

gX_I0 gX_Scripting_ProviderWatchdogAttach(struct asIScriptContext *ctx)
{
    if (!ctx || !s_providerWatchdog) return;
    if (ctx->SetLineCallback(asFUNCTION(ProviderWatchdogLineCallback), NULL,
            asCALL_CDECL) < 0) {
        s_providerWatchdog->failed = 1;
        ProviderWatchdogAbortAll(s_providerWatchdog);
    }
    if (s_providerWatchdog->timedOut || s_providerWatchdog->failed)
        ctx->Abort();
}

gX_I0 gX_Scripting_ProviderWatchdogRegister(struct asIScriptContext *ctx)
{
    if (!ctx || !s_providerWatchdog) return;
    gX_ProviderWatchdog *watchdog = s_providerWatchdog;
    for (gX_U32 i = 0; i < watchdog->contextCount; i++) {
        if (watchdog->contexts[i] == ctx) return;
    }
    if (watchdog->contextCount < GX_PROVIDER_WATCHDOG_CONTEXT_MAX)
        watchdog->contexts[watchdog->contextCount++] = ctx;
}

gX_I0 gX_Scripting_ProviderWatchdogUnregister(struct asIScriptContext *ctx)
{
    if (!ctx || !s_providerWatchdog) return;
    gX_ProviderWatchdog *watchdog = s_providerWatchdog;
    for (gX_U32 i = 0; i < watchdog->contextCount; i++) {
        if (watchdog->contexts[i] == ctx) {
            watchdog->contexts[i] =
                watchdog->contexts[watchdog->contextCount - 1];
            watchdog->contexts[watchdog->contextCount - 1] = NULL;
            watchdog->contextCount--;
            return;
        }
    }
}

gX_I0 gX_Scripting_ProviderWatchdogTrip(gX_I0)
{
    if (!s_providerWatchdog) return;
    s_providerWatchdog->timedOut = 1;
    ProviderWatchdogAbortAll(s_providerWatchdog);
}

gX_I0 gX_Scripting_ProviderWatchdogFail(gX_I0)
{
    if (!s_providerWatchdog) return;
    s_providerWatchdog->failed = 1;
    ProviderWatchdogAbortAll(s_providerWatchdog);
}

static asIScriptContext *ProviderRequestContext(asIScriptEngine *engine,
    void *param)
{
    (void)param;
    if (!engine) return NULL;
    asIScriptContext *ctx = engine->CreateContext();
    if (ctx && s_providerWatchdog) {
        gX_Scripting_ProviderWatchdogAttach(ctx);
        gX_Scripting_ProviderWatchdogRegister(ctx);
        if (s_providerWatchdog->timedOut || s_providerWatchdog->failed)
            ctx->Abort();
    }
    return ctx;
}

static void ProviderReturnContext(asIScriptEngine *engine,
    asIScriptContext *ctx, void *param)
{
    (void)engine;
    (void)param;
    if (!ctx) return;
    if (s_providerWatchdog)
        gX_Scripting_ProviderWatchdogUnregister(ctx);
    ctx->Release();
}

static gX_I0 ProviderInstallContextCallbacks(void)
{
    if (!g_scripting.engine || s_providerCallbacksInstalled) return;
    if (g_scripting.engine->SetContextCallbacks(ProviderRequestContext,
            ProviderReturnContext, NULL) == 0)
        s_providerCallbacksInstalled = 1;
}

//[ai: idea=GX-I338] bounded cleanup guard for provider script destruction.
gX_I0 gX_Scripting_ProviderCleanupBegin(gX_I0)
{
    if (s_providerCleanupGuard.active) return;
    ProviderInstallContextCallbacks();
    gX_ProviderCleanupGuard *guard = &s_providerCleanupGuard;
    *guard = gX_ProviderCleanupGuard();
    guard->active = 1;
    guard->savedFailures = g_scripting.shellFailures;
    guard->savedExitCode = g_scripting.shellExitCode;
    guard->savedLoop = maindata.loop;
    guard->previousWatchdog = s_providerWatchdog;
    ProviderInitWatchdog(&guard->watchdog);
    if (g_scripting.engine) {
        guard->previousAutoGc = g_scripting.engine->GetEngineProperty(
            asEP_AUTO_GARBAGE_COLLECT);
        g_scripting.engine->SetEngineProperty(asEP_AUTO_GARBAGE_COLLECT, 0);
    }
    s_providerWatchdog = &guard->watchdog;
}

gX_I0 gX_Scripting_ProviderCleanupEnd(gX_I0)
{
    gX_ProviderCleanupGuard *guard = &s_providerCleanupGuard;
    if (!guard->active) return;
    if (g_scripting.engine)
        g_scripting.engine->SetEngineProperty(asEP_AUTO_GARBAGE_COLLECT,
            guard->previousAutoGc);
    s_providerWatchdog = guard->previousWatchdog;
    g_scripting.shellFailures = guard->savedFailures;
    g_scripting.shellExitCode = guard->savedExitCode;
    maindata.loop = guard->savedLoop;
    guard->active = 0;
}

static gX_I0 ProviderFinishCall(asIScriptContext *ctx,
    gX_ProviderWatchdog *watchdog, gX_ProviderWatchdog *previous,
    gX_I32 savedFailures, gX_I32 savedExitCode, gX_I1 savedLoop)
{
    if (ctx) {
        asEContextState state = ctx->GetState();
        if (state == asEXECUTION_SUSPENDED || state == asEXECUTION_ACTIVE)
            ctx->Abort();
        if (watchdog && s_providerWatchdog == watchdog)
            gX_Scripting_ProviderWatchdogUnregister(ctx);
        ctx->Release();
    }
    g_scripting.shellFailures = savedFailures;
    g_scripting.shellExitCode = savedExitCode;
    maindata.loop = savedLoop;
    s_providerWatchdog = previous;
}

static gX_I32 ProviderEndInvocation(asIScriptContext *ctx,
    gX_ProviderWatchdog *watchdog, gX_ProviderWatchdog *previous,
    gX_I32 savedFailures, gX_I32 savedExitCode, gX_I1 savedLoop,
    gX_I32 status, const char *message, gX_I8 *detail,
    gX_U32 detailCapacity)
{
    ProviderFinishCall(ctx, watchdog, previous, savedFailures, savedExitCode,
        savedLoop);
    if (watchdog->timedOut) {
        ProviderSetDetail(detail, detailCapacity, "script command timed out");
        return GX_AGENT_PROVIDER_TIMEOUT;
    }
    if (watchdog->failed) {
        ProviderSetDetail(detail, detailCapacity, "script hook failed");
        return GX_AGENT_PROVIDER_FAILED;
    }
    if (message && message[0])
        ProviderSetDetail(detail, detailCapacity, message);
    return status;
}

//[ai: idea=GX-I338] fresh-context invocation with lazy globals and isolation.
static gX_I32 ProviderInvoke(gX_I0 *user, const gX_I8 *command,
    const gX_I8 *argsJson, gX_I8 *resultJson, gX_U32 resultCapacity,
    gX_U32 *resultLength, gX_I8 *detail, gX_U32 detailCapacity)
{
    (void)user;
    if (resultLength) *resultLength = 0;
    if (resultJson && resultCapacity > 0) resultJson[0] = '\0';
    if (detail && detailCapacity) detail[0] = '\0';
    if (!g_scripting.loaded || !g_scripting.engine) {
        ProviderSetDetail(detail, detailCapacity, "scripting engine unavailable");
        return GX_AGENT_PROVIDER_UNAVAILABLE;
    }
    gX_I8 funcName[GX_PROVIDER_COMMAND_NAME_MAX];
    if (!ProviderFunctionNameForCommand(command, funcName, sizeof(funcName))) {
        ProviderSetDetail(detail, detailCapacity, "unknown script command");
        return GX_AGENT_PROVIDER_FAILED;
    }
    if (!argsJson || !resultJson || !resultLength || resultCapacity == 0) {
        ProviderSetDetail(detail, detailCapacity, "invalid invocation buffers");
        return GX_AGENT_PROVIDER_FAILED;
    }
    if (strlen((const char *)argsJson)
        > (size_t)GX_AGENT_PROVIDER_MAX_ARGS_BYTES) {
        ProviderSetDetail(detail, detailCapacity,
            "arguments exceed size limit");
        return GX_AGENT_PROVIDER_FAILED;
    }
    ProviderPruneScripts();
    gX_ProviderCommandRecord records[GX_AGENT_PROVIDER_MAX_COMMANDS];
    gX_U32 recordCount = 0;
    if (!ProviderCollectCommands(NULL, NULL, records, &recordCount, detail,
            detailCapacity))
        return GX_AGENT_PROVIDER_FAILED;
    gX_ProviderCommandRecord *match = NULL;
    for (gX_U32 i = 0; i < recordCount; i++) {
        if (strcmp((const char *)records[i].wireName,
                (const char *)command) != 0)
            continue;
        if (match) {
            ProviderSetDetail(detail, detailCapacity,
                "duplicate script command");
            return GX_AGENT_PROVIDER_FAILED;
        }
        match = &records[i];
    }
    if (!match) {
        ProviderSetDetail(detail, detailCapacity, "script command not found");
        return GX_AGENT_PROVIDER_FAILED;
    }
    gX_Script *target = match->owner;
    if (!target || !target->loaded || !target->compiled
        || !target->module || !target->providerOwned) {
        ProviderSetDetail(detail, detailCapacity,
            "provider script state invalid");
        return GX_AGENT_PROVIDER_FAILED;
    }
    asIScriptFunction *targetFunc =
        ((asIScriptModule *)target->module)->GetFunctionByName(
            (const char *)funcName);
    if (!targetFunc
        || !ProviderFunctionSignatureValid(targetFunc,
            (const char *)funcName)) {
        ProviderSetDetail(detail, detailCapacity,
            "invalid script command signature");
        return GX_AGENT_PROVIDER_FAILED;
    }
    if (target->providerGlobalsFailed) {
        ProviderSetDetail(detail, detailCapacity,
            "script global initialization failed");
        return GX_AGENT_PROVIDER_FAILED;
    }
    ProviderInstallContextCallbacks();
    gX_I32 savedFailures = g_scripting.shellFailures;
    gX_I32 savedExitCode = g_scripting.shellExitCode;
    gX_I1 savedLoop = maindata.loop;
    gX_ProviderWatchdog watchdog;
    ProviderInitWatchdog(&watchdog);
    gX_ProviderWatchdog *previousWatchdog = s_providerWatchdog;
    s_providerWatchdog = &watchdog;
    asIScriptContext *ctx = g_scripting.engine->CreateContext();
    if (!ctx) {
        return ProviderEndInvocation(NULL, &watchdog, previousWatchdog,
            savedFailures, savedExitCode, savedLoop,
            GX_AGENT_PROVIDER_FAILED, "context creation failed", detail,
            detailCapacity);
    }
    gX_Scripting_ProviderWatchdogRegister(ctx);
    if (ctx->SetLineCallback(asFUNCTION(ProviderWatchdogLineCallback), NULL,
            asCALL_CDECL) < 0) {
        return ProviderEndInvocation(ctx, &watchdog, previousWatchdog,
            savedFailures, savedExitCode, savedLoop,
            GX_AGENT_PROVIDER_FAILED, "watchdog setup failed", detail,
            detailCapacity);
    }
    if (!target->providerGlobalsReady) {
        int initResult = ((asIScriptModule *)target->module)->ResetGlobalVars(
            ctx);
        ProviderWatchdogSampleDeadline(&watchdog);
        asEContextState initState = ctx->GetState();
        if (watchdog.timedOut || initState == asEXECUTION_SUSPENDED) {
            target->providerGlobalsFailed = 1;
            gX_I32 result = ProviderEndInvocation(ctx, &watchdog,
                previousWatchdog, savedFailures, savedExitCode, savedLoop,
                GX_AGENT_PROVIDER_TIMEOUT,
                "script global initialization timed out", detail,
                detailCapacity);
            gX_Scripting_Hook_RemoveModule(target->module);
            return result;
        }
        if (initResult != asSUCCESS || watchdog.failed) {
            target->providerGlobalsFailed = 1;
            gX_I32 result = ProviderEndInvocation(ctx, &watchdog,
                previousWatchdog, savedFailures, savedExitCode, savedLoop,
                GX_AGENT_PROVIDER_FAILED,
                "script global initialization failed", detail,
                detailCapacity);
            gX_Scripting_Hook_RemoveModule(target->module);
            return result;
        }
        target->providerGlobalsReady = 1;
    }
    int prepared = ctx->Prepare(targetFunc);
    if (prepared < 0) {
        return ProviderEndInvocation(ctx, &watchdog, previousWatchdog,
            savedFailures, savedExitCode, savedLoop,
            GX_AGENT_PROVIDER_FAILED, "context prepare failed", detail,
            detailCapacity);
    }
    std::string args((const char *)argsJson);
    int setup = ctx->SetArgObject(0, &args);
    if (setup < 0) {
        return ProviderEndInvocation(ctx, &watchdog, previousWatchdog,
            savedFailures, savedExitCode, savedLoop,
            GX_AGENT_PROVIDER_FAILED, "argument setup failed", detail,
            detailCapacity);
    }
    int executed = ctx->Execute();
    ProviderWatchdogSampleDeadline(&watchdog);
    if (watchdog.timedOut || executed == asEXECUTION_SUSPENDED) {
        return ProviderEndInvocation(ctx, &watchdog, previousWatchdog,
            savedFailures, savedExitCode, savedLoop,
            GX_AGENT_PROVIDER_TIMEOUT, "script command timed out", detail,
            detailCapacity);
    }
    if (watchdog.failed) {
        return ProviderEndInvocation(ctx, &watchdog, previousWatchdog,
            savedFailures, savedExitCode, savedLoop,
            GX_AGENT_PROVIDER_FAILED, "script hook failed", detail,
            detailCapacity);
    }
    if (executed == asEXECUTION_EXCEPTION) {
        int line = ctx->GetExceptionLineNumber();
        const char *exception = ctx->GetExceptionString();
        char message[GX_PROVIDER_DETAIL_MAX];
        snprintf(message, sizeof(message), "script exception (line %d): %s",
            line, exception ? exception : "unknown");
        return ProviderEndInvocation(ctx, &watchdog, previousWatchdog,
            savedFailures, savedExitCode, savedLoop,
            GX_AGENT_PROVIDER_FAILED, message, detail, detailCapacity);
    }
    if (executed != asEXECUTION_FINISHED) {
        return ProviderEndInvocation(ctx, &watchdog, previousWatchdog,
            savedFailures, savedExitCode, savedLoop,
            GX_AGENT_PROVIDER_FAILED, "script execution failed", detail,
            detailCapacity);
    }
    std::string *returned = (std::string *)ctx->GetReturnObject();
    if (!returned) {
        return ProviderEndInvocation(ctx, &watchdog, previousWatchdog,
            savedFailures, savedExitCode, savedLoop,
            GX_AGENT_PROVIDER_FAILED, "script returned no string", detail,
            detailCapacity);
    }
    size_t length = returned->size();
    if (length > (size_t)GX_AGENT_PROVIDER_MAX_RESULT_BYTES
        || length + 1 > (size_t)resultCapacity) {
        return ProviderEndInvocation(ctx, &watchdog, previousWatchdog,
            savedFailures, savedExitCode, savedLoop,
            GX_AGENT_PROVIDER_TOO_LARGE, "script result exceeds size limit",
            detail, detailCapacity);
    }
    if (length > 0) memcpy(resultJson, returned->data(), length);
    resultJson[length] = '\0';
    gX_U32 copyLength = (gX_U32)length;
    gX_I32 result = ProviderEndInvocation(ctx, &watchdog, previousWatchdog,
        savedFailures, savedExitCode, savedLoop, GX_AGENT_PROVIDER_OK, NULL,
        detail, detailCapacity);
    if (result == GX_AGENT_PROVIDER_OK) {
        *resultLength = copyLength;
    } else {
        resultJson[0] = '\0';
    }
    return result;
}

static const gX_AgentProvider s_provider = {
    GX_AGENT_PROVIDER_ABI,
    (gX_U32)sizeof(gX_AgentProvider),
    (const gX_I8 *)"script",
    ProviderDescribe,
    ProviderLoadScript,
    ProviderInvoke,
    NULL
};

//[ai: idea=GX-I338] module-facing provider handle and shutdown reset.
extern "C" const gX_AgentProvider *gX_Scripting_AgentProvider(void)
{
    ProviderInstallContextCallbacks();
    return &s_provider;
}

extern "C" gX_I0 gX_Scripting_AgentProviderReset(void)
{
    memset(s_providerScripts, 0, sizeof(s_providerScripts));
    memset(s_providerDescribeNames, 0, sizeof(s_providerDescribeNames));
    memset(s_providerDescribeDescriptions, 0,
        sizeof(s_providerDescribeDescriptions));
    s_providerWatchdog = NULL;
}

#endif //GX_LEAN_RELEASE
