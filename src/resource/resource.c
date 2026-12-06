/**********************************************************************************************
*
*   [gX: src/resource/resource.c]
*   [resource/resource.c] — Resource manager (ported from gameX)
*
*   Copyright (c) 2025-2026 lanttu, opencode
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

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>

#include "resource.h"

#include "../common/log.h"
#include "../common/enum.h"
#include "../common/utils.h"
#include "../common/path.h"

#include "../wrappers/wrappers.h"

#include "../main.h"

//opencode: rewritten — typed slot array replaces heap-of-heaps
gX_ResourceManager resources;

//ai: GX-I108 — the watcher must observe the same selected source as the
//    loader: external override resolution plus a DDS sidecar when present.
static const gX_I8 *gX_Resource_OverrideType(gX_I32 type)
{
    switch (type) {
        case gX_DATATYPE_STRUCT_TEXTURE: return (const gX_I8 *)"texture";
        case gX_DATATYPE_STRUCT_MODEL: return (const gX_I8 *)"model";
        case gX_DATATYPE_STRUCT_SHADER: return (const gX_I8 *)"shader";
        case gX_DATATYPE_STRUCT_FONT: return (const gX_I8 *)"font";
        case gX_DATATYPE_STRUCT_SOUND: return (const gX_I8 *)"audio";
        case gX_DATATYPE_STRUCT_MUSIC: return (const gX_I8 *)"music";
        default: return NULL;
    }
}

//ai: GX-I192 — combine presence and mtime so adding/removing an older DDS
//    sidecar changes the stamp even when the PNG mtime is newer.
static gX_I64 gX_Resource_MixStamp(gX_I64 first, gX_I64 second)
{
    gX_U64 stamp = 0xcbf29ce484222325ULL;
    stamp = (stamp ^ (gX_U64)first) * 0x100000001b3ULL;
    stamp = (stamp ^ (gX_U64)second) * 0x100000001b3ULL;
    return (gX_I64)(stamp | 1);
}

static gX_I64 gX_Resource_SourceStamp(gX_ResourceSlot *slot, const gX_I8 *fn)
{
    if (!slot || !fn || !fn[0]) return 0;
    gX_I8 path[1024];
    snprintf(path, sizeof(path), "%s%s", slot->directory, fn);
    const gX_I8 *type = gX_Resource_OverrideType(slot->type);
    gX_I8 resolved[1024];
    if (type && gX_Path_ResolveOverride(type, path, resolved,
            sizeof(resolved)) > 0)
        snprintf(path, sizeof(path), "%s", (const char *)resolved);
    struct stat st;
    gX_I64 primary = 0;
    if (stat(path, &st) == 0) primary = (gX_I64)st.st_mtime;
    gX_I64 sidecar = 0;
    size_t length = strlen(path);
    if (slot->type == gX_DATATYPE_STRUCT_TEXTURE && length > 4
        && strcmp((const char *)path + length - 4, ".png") == 0) {
        gX_I8 sidecarPath[1024];
        snprintf(sidecarPath, sizeof(sidecarPath), "%s", (const char *)path);
        snprintf(sidecarPath + length - 4, sizeof(sidecarPath) - (length - 4),
            ".dds");
        if (stat(sidecarPath, &st) == 0) sidecar = (gX_I64)st.st_mtime;
    }
    if (primary == 0 && sidecar == 0) return 0;
    return gX_Resource_MixStamp(primary, sidecar);
}

//ai: GX-I192 — a shader slot has a vertex and a fragment source; either edit
//    must arm the reload.
static gX_I64 gX_Resource_SourceStamp2(gX_ResourceSlot *slot,
    const gX_I8 *fn1, const gX_I8 *fn2)
{
    gX_I64 first = gX_Resource_SourceStamp(slot, fn1);
    gX_I64 second = gX_Resource_SourceStamp(slot, fn2);
    if (first == 0) return second;
    if (second == 0) return first;
    return gX_Resource_MixStamp(first, second);
}

gX_ResourceSlot *gX_ResourceSlot_Find(gX_I32 type) {
    for (gX_U32 i = 0; i < GX_RESOURCE_SLOT_COUNT; i++) {
        if (resources.slots[i].active && resources.slots[i].type == type)
            return &resources.slots[i];
    }
    return 0;
}

gX_ResourceSlot *gX_ResourceSlot_Add(gX_I32 type) {
    // Reuse inactive slot or use first empty
    gX_ResourceSlot *slot = 0;
    for (gX_U32 i = 0; i < GX_RESOURCE_SLOT_COUNT; i++) {
        if (!resources.slots[i].active) { slot = &resources.slots[i]; break; }
    }
    if (!slot) return 0;
    
    slot->active = true;
    slot->type = type;
    
    gX_U32 blocksize = (gX_U32)gX_Struct_GetSize(type);
    gX_Heap_Zero(&slot->heap);
    gX_Heap_SetBlockSize(&slot->heap, blocksize);
    gX_Heap_SetMax(&slot->heap, 128);
    gX_Heap_SetAmount(&slot->heap, 1);
    gX_Heap_SetType(&slot->heap, type);
    slot->heap.state.ENABLE_FILENAME = true;
    slot->heap.state.ENABLE_FILENAME2 = true;
    gX_Heap_Init(&slot->heap);
    
    switch (type) {
        case gX_DATATYPE_STRUCT_FONT:    strcpy(slot->name, "fontheap");    strcpy(slot->directory, "resources/font/"); break;
        case gX_DATATYPE_STRUCT_MODEL:   strcpy(slot->name, "modelheap");   strcpy(slot->directory, "resources/model/"); break;
        case gX_DATATYPE_STRUCT_MUSIC:   strcpy(slot->name, "musicheap");   strcpy(slot->directory, "resources/music/"); break;
        case gX_DATATYPE_STRUCT_SHADER:  strcpy(slot->name, "shaderheap");  strcpy(slot->directory, "resources/shader/"); break;
        case gX_DATATYPE_STRUCT_SOUND:   strcpy(slot->name, "audioheap");   strcpy(slot->directory, "resources/audio/"); break;
        case gX_DATATYPE_STRUCT_TEXTURE: strcpy(slot->name, "textureheap"); strcpy(slot->directory, "resources/texture/"); break;
        default:                         strcpy(slot->name, "resourceheap"); break;
    }
    gX_Heap_SetName(&slot->heap, slot->name);
    gX_Heap_SetDescription(&slot->heap, slot->directory);
    
    //opencode: allocate mtime array for hot-reload tracking
    slot->loadMtimes = (gX_I64*)calloc(128, sizeof(gX_I64));
    //ai: GX-I192 — a changed source is marked stale, not replaced behind
    //    existing owners; the next load performs the validated reload.
    slot->stale = (gX_I1*)calloc(128, sizeof(gX_I1));

    return slot;
}

gX_Heap *gX_ResourceManager_GetHeap_Type(gX_U32 type) {
    gX_ResourceSlot *slot = gX_ResourceSlot_Find((gX_I32)type);
    return slot ? &slot->heap : 0;
}

gX_I32 gX_ResourceManager_Load(gX_I0) {
    gX_TRACELOG_PROLOGUE("ResourceManager_Load","RESOURCE: Loading resourcemanager")
    
    strcpy(resources.name,"[gX] ResourceManager");
    strcpy(resources.description,"resourcemanager");
    gX_TraceLog_RESOURCE(gX_LOG_GREEN,"name: %s",resources.name);
    gX_TraceLog_RESOURCE(gX_LOG_GREEN,"desc: %s",resources.description);
    
    resources.defaultsLoaded = false;
    resources.defaultsLoadAsap = true;
    
    gX_TRACELOG_EPILOGUE("RESOURCE: Loading done")
    return 0;
}

gX_I32 gX_ResourceManager_Unload(gX_I0) {
    gX_TRACELOG_PROLOGUE("ResourceManager_Unload","RESOURCE: Unloading resourcemanager")
    
    for (gX_U32 i = 0; i < GX_RESOURCE_SLOT_COUNT; i++) {
        if (resources.slots[i].active) {
            gX_RMHeap_Clear(&resources.slots[i].heap);
            gX_Heap_DeInit(&resources.slots[i].heap);
            free(resources.slots[i].loadMtimes);
            resources.slots[i].loadMtimes = NULL;
            free(resources.slots[i].stale);
            resources.slots[i].stale = NULL;
            resources.slots[i].active = false;
        }
    }
    resources.defaultsLoaded = false;
    
    gX_TRACELOG_EPILOGUE("RESOURCE: Unloading done")
    return 0;
}

gX_I0 gX_ResourceManager_Clear(gX_I0) {
    for (gX_U32 i = 0; i < GX_RESOURCE_SLOT_COUNT; i++) {
        if (resources.slots[i].active)
            gX_RMHeap_Clear(&resources.slots[i].heap);
    }
}

gX_I0 gX_ResourceManager_Update(gX_I0) {
    if (resources.defaultsLoadAsap && !(resources.defaultsLoaded) && maindata.backendLoaded) {
        resources.defaultsLoadAsap = false;
        gX_TraceLog_RESOURCE(gX_LOG_INFO, "Loading default resources (slot count: %u)...",
                             (gX_U32)GX_RESOURCE_SLOT_COUNT);
        gX_F64 start = gX_Time_Get();
        gX_ResourceManager_Load_Defaults();
        gX_F64 elapsed = (gX_Time_Get() - start) * 1000.0;
        gX_TraceLog_RESOURCE(gX_LOG_INFO, "Default resources loaded in %.0f ms", elapsed);
        resources.defaultsLoaded = true;
    }

    //opencode: hot-reload — check file modification times once per second
    {
        static gX_U32 frameCount = 0;
        if (++frameCount % 60 == 0) {  //opencode: once per second at 60fps
            for (gX_U32 si = 0; si < GX_RESOURCE_SLOT_COUNT; si++) {
                gX_ResourceSlot *slot = &resources.slots[si];
                if (!slot->active || !slot->loadMtimes) continue;
                gX_Heap *h = &slot->heap;
                for (gX_U32 hi = 0; hi < h->amount; hi++) {
                    if (!h->meta[hi].USED) continue;
                    const gX_I8 *fn = (h->fileName && h->fileName[hi][0])
                        ? h->fileName[hi] : NULL;
                    const gX_I8 *fn2 = (h->fileName2 && h->fileName2[hi][0])
                        ? h->fileName2[hi] : NULL;
                    if (!fn && !fn2) continue;
                    gX_I64 fileStamp = gX_Resource_SourceStamp2(slot, fn, fn2);
                    if (fileStamp == 0) continue;
                    if (fileStamp != slot->loadMtimes[hi]) {
                        slot->loadMtimes[hi] = fileStamp;
                        //ai: GX-I192 — do not replace the heap value behind
                        //    by-value owners. Arm a lazy, validated reload;
                        //    a missing-to-present transition also arms it.
                        if (slot->stale) slot->stale[hi] = 1;
                        gX_TraceLog(gX_LOG_NOTICE,
                            "RESOURCE: source changed [%s] %s (reload on next use)",
                            slot->name, fn ? fn : fn2);
                    }
                }
            }
        }
    }
}

//ai: GX-I192 — reload only when a caller asks for the resource again. The
//    new value is validated in a scratch block first, so a failed edit keeps
//    the previous heap value; existing by-value owners keep their last-good
//    object and the heap publishes the replacement to the next owner.
static gX_I0 *gX_Resource_Existing(gX_ResourceSlot *slot,
    const gX_I8 *fn1, const gX_I8 *fn2)
{
    if (!slot) return NULL;
    if (fn1 && fn1[0])
        return gX_RMHeap_GetPtr_FileName(&slot->heap, fn1);
    if (fn2 && fn2[0])
        return gX_RMHeap_GetPtr_FileName2(&slot->heap, fn2);
    return NULL;
}

static gX_I1 gX_Resource_ReloadIfStale(gX_ResourceSlot *slot, gX_U32 index,
    const gX_I8 *fn1, const gX_I8 *fn2)
{
    if (!slot || !slot->stale || index >= slot->heap.amount
        || !slot->stale[index]) return 0;
    gX_I8 load1[1024] = {0};
    gX_I8 load2[1024] = {0};
    if (fn1 && fn1[0])
        snprintf(load1, sizeof(load1), "%s%s", slot->directory, fn1);
    if (fn2 && fn2[0])
        snprintf(load2, sizeof(load2), "%s%s", slot->directory, fn2);
    gX_I1 reloaded = gX_RMHeap_ReloadResolved(&slot->heap, index, fn1, fn2,
        load1, load2) != NULL;
    slot->stale[index] = 0;
    gX_TraceLog(gX_LOG_NOTICE, "RESOURCE: %s [%s] %s",
        reloaded ? "reloaded" : "reload rejected", slot->name,
        fn1 ? fn1 : fn2);
    return reloaded;
}

// ========================================================================
// Unified resource loader
// ========================================================================

gX_I0 *gX_Resource_Load(gX_I32 type, const gX_I8 *subpath) {
    gX_ResourceSlot *slot = gX_ResourceSlot_Find(type);
    if (!slot) {
        slot = gX_ResourceSlot_Add(type);
        if (!slot) return NULL;
    }
    gX_I0 *existing = gX_Resource_Existing(slot, subpath, NULL);
    gX_I0 *result = gX_RMHeap_CheckElseLoadFileName(&slot->heap, slot->directory, subpath, NULL);
    if (!result) return NULL;
    gX_I32 idx = gX_RMHeap_IndexOfPtr(&slot->heap, result);
    if (idx < 0) return result;
    if (!existing) {
        //opencode: new resource loaded — record mtime for hot-reload
        slot->loadMtimes[idx] = gX_Resource_SourceStamp(slot, subpath);
        if (slot->stale) slot->stale[idx] = 0;
    } else {
        gX_Resource_ReloadIfStale(slot, (gX_U32)idx, subpath, NULL);
    }
    return result;
}

gX_I0 *gX_Resource_Load2(gX_I32 type, const gX_I8 *subpath1, const gX_I8 *subpath2) {
    gX_ResourceSlot *slot = gX_ResourceSlot_Find(type);
    if (!slot) {
        slot = gX_ResourceSlot_Add(type);
        if (!slot) return NULL;
    }
    gX_I0 *existing = gX_Resource_Existing(slot, subpath1, subpath2);
    gX_I0 *result = gX_RMHeap_CheckElseLoadFileName(&slot->heap, slot->directory, subpath1, subpath2);
    if (!result) return NULL;
    gX_I32 idx = gX_RMHeap_IndexOfPtr(&slot->heap, result);
    if (idx < 0) return result;
    if (!existing) {
        slot->loadMtimes[idx] = gX_Resource_SourceStamp2(slot,
            subpath1, subpath2);
        if (slot->stale) slot->stale[idx] = 0;
    } else {
        gX_Resource_ReloadIfStale(slot, (gX_U32)idx, subpath1, subpath2);
    }
    return result;
}

gX_Shader *gX_Resource_LoadShaderFrag(const gX_I8 *frag) {
    gX_ResourceSlot *slot = gX_ResourceSlot_Find(gX_DATATYPE_STRUCT_SHADER);
    if (!slot) {
        slot = gX_ResourceSlot_Add(gX_DATATYPE_STRUCT_SHADER);
        if (!slot) return NULL;
    }
    gX_I0 *result = gX_RMHeap_LoadFileName(&slot->heap, slot->directory, NULL, frag);
    gX_I32 idx = gX_RMHeap_IndexOfPtr(&slot->heap, result);
    if (result && idx >= 0 && frag) {
        slot->loadMtimes[idx] = gX_Resource_SourceStamp(slot, frag);
        if (slot->stale) slot->stale[idx] = 0;
    }
    return (gX_Shader*)result;
}
