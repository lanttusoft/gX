/**********************************************************************************************
*
*   [gX: src/wrappers/file.c]
*   File wrapper — read/write/exists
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

//opencode: backend-aware file data operations + working directory
#include "file.h"

#include "../common/log.h"
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <unistd.h>

#include "../backend/raylib/raylib_wrappers.h"

gX_U8 *gX_FileData_Load(const gX_I8 *fileName, gX_I32 *dataSize) {
    gX_U8 *data = LoadFileData(fileName, dataSize);
    if (!data && dataSize) {
        gX_TraceLog(gX_LOG_WARNING, "FILE: could not load: %s", fileName);
        *dataSize = 0;
    }
    return data;
}

gX_I0 gX_FileData_Unload(gX_U8 *data) {
    if (!data) return;
    UnloadFileData(data);
}

gX_I1 gX_FileData_Save(const gX_I8 *fileName, gX_I0 *data, gX_I32 dataSize) {
    return (gX_I1)SaveFileData(fileName, data, dataSize);
}

gX_I8 *gX_File_ReadText(const gX_I8 *path, gX_I64 *outLen)
{
    if (!path || !path[0]) return NULL;
    FILE *fp = fopen((const char *)path, "rb");
    if (!fp) {
        gX_TraceLog(gX_LOG_ERROR, "FILE: text not found: %s", path);
        return NULL;
    }
    if (fseek(fp, 0, SEEK_END) != 0) {
        fclose(fp);
        return NULL;
    }
    gX_I64 len = (gX_I64)ftell(fp);
    if (len < 0 || fseek(fp, 0, SEEK_SET) != 0) {
        fclose(fp);
        return NULL;
    }
    gX_I8 *src = (gX_I8 *)malloc((size_t)len + 1u);
    if (!src) {
        fclose(fp);
        return NULL;
    }
    size_t nread = fread(src, 1, (size_t)len, fp);
    src[nread] = '\0';
    fclose(fp);
    if (outLen) *outLen = len;
    return src;
}

gX_I32 gX_File_Rename(const gX_I8 *fileName, const gX_I8 *fileRename) {
    gX_I32 result = rename(fileName, fileRename);
    if (result != 0) {
        gX_TraceLog(gX_LOG_WARNING, "FILE: rename failed: %s -> %s", fileName, fileRename);
    }
    return result;
}

gX_I32 gX_File_Directory_List(const gX_I8 *path, gX_File_Directory *out) {
    if (!path || !path[0] || !out) return -1;
    memset(out, 0, sizeof(gX_File_Directory));

    FilePathList files = LoadDirectoryFiles(path);
    if (!files.paths) return -1;

    for (unsigned int i = 0; i < files.count && out->count < GX_FILE_DIRECTORY_MAX; i++) {
        const gX_I8 *name = GetFileName(files.paths[i]);
        if (!name) continue;
        snprintf(out->names[out->count], sizeof(out->names[0]), "%s", name);
        out->count++;
    }
    UnloadDirectoryFiles(files);
    return out->count;
}

gX_I32 gX_File_Directory_ListSuffix(const gX_I8 *path, const gX_I8 *suffix,
    gX_I8 names[][GX_FILE_TOOL_NAME_MAX], gX_I32 capacity)
{
    if (!path || !path[0] || !suffix || !suffix[0] || !names || capacity <= 0)
        return 0;
    gX_File_Directory listing;
    gX_I32 count = 0;
    if (gX_File_Directory_List(path, &listing) > 0) {
        size_t suffixLen = strlen((const char *)suffix);
        for (gX_I32 i = 0; i < listing.count && count < capacity; i++) {
            const gX_I8 *name = listing.names[i];
            size_t len = strlen((const char *)name);
            if (len < suffixLen
                || strcmp((const char *)name + len - suffixLen,
                    (const char *)suffix) != 0)
                continue;
            strncpy((char *)names[count], (const char *)name,
                GX_FILE_TOOL_NAME_MAX - 1);
            names[count][GX_FILE_TOOL_NAME_MAX - 1] = '\0';
            count++;
        }
    }
    return count;
}

//ai: GX-I177 — test/admission surface for the vendored recursive scanner's
//    symlink guard; returns the recursive file count for a raylib filter.
gX_I32 gX_File_Directory_CountRecursive(const gX_I8 *path, const gX_I8 *filter)
{
    if (!path || !filter) return -1;
    return (gX_I32)GetDirectoryFileCountEx((const char *)path,
        (const char *)filter, true);
}

const gX_I8 *gX_Directory_Working_Get(gX_I0) {
    return GetWorkingDirectory();
}
