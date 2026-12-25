/**********************************************************************************************
*
*   [gX: src/resource/rmheap.c]
*   [resource/rmheap.c] — Resource heap management (ported from gameX)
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

#include <string.h>
#include <stdio.h>
#include <stdlib.h>

#include "resource.h"

#include "../common/log.h"
#include "../common/enum.h"
#include "../common/utils.h"

#include "../wrappers/wrappers.h"
#include "../rhi/rhi.h"

#include "../main.h"

//ai: GX-I116 K4 — admission helpers. A slot is only usable when its heap is
//   sized and the slot is marked used; metadata paths must fit their fixed
//   gX_TextLine storage before the loader publishes anything.
static gX_I1 gX_RMHeap_IsLoadType(gX_I32 type) {
    switch (type) {
        case gX_DATATYPE_STRUCT_TEXTURE:
        case gX_DATATYPE_STRUCT_SHADER:
        case gX_DATATYPE_STRUCT_FONT:
        case gX_DATATYPE_STRUCT_MODEL:
        case gX_DATATYPE_STRUCT_SOUND:
        case gX_DATATYPE_STRUCT_MUSIC:
            return 1;
        default:
            return 0;
    }
}

static gX_I1 gX_RMHeap_IsValueType(gX_I32 type) {
    return type == gX_DATATYPE_STRUCT_RENDERTEXTURE;
}

static gX_I1 gX_RMHeap_PathFits(const gX_I8 *path) {
    return !path || strlen(path) < sizeof(gX_TextLine);
}

static gX_I1 gX_RMHeap_SlotUsed(gX_Heap *rmheap, gX_U32 index) {
    return rmheap && rmheap->meta && index < rmheap->amount
        && rmheap->meta[index].USED;
}

gX_I0 gX_RMHeap_Clear(gX_Heap *rmheap) {
    gX_TRACELOG_PROLOGUE_LEVEL(gX_LOG_TRACE,"RMHeap_Clear","RESOURCE_HEAP: Clearing heap")
    for (gX_U32 i = 0; i < rmheap->amount; i++) {
        gX_TraceLog_RESOURCE(gX_LOG_TRACE,"i: %i",i);
        gX_RMHeap_Unload(rmheap, i);
    }
    gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Heap cleared")
}

#define RMHEAP_LOAD_SLOT(lc,mc,uc) \
    case gX_DATATYPE_STRUCT_##uc: { \
        gX_##mc *lc##Ptr = slotPtr; \
        *lc##Ptr = gX_##mc##_Load(path1); \
        break; \
    } \
    
#define RMHEAP_LOAD_SLOT2(lc,mc,uc) \
    case gX_DATATYPE_STRUCT_##uc: { \
        gX_##mc *lc##Ptr = slotPtr; \
        const gX_I8 *p1 = (path1 && path1[0]) ? path1 : NULL; \
        const gX_I8 *p2 = (path2 && path2[0]) ? path2 : NULL; \
        *lc##Ptr = gX_##mc##_Load(p1, p2); \
        break; \
    } \

static gX_I0 gX_RMHeap_Load_Slot(gX_I0 *slotPtr, gX_I32 type, const gX_I8 *path1, const gX_I8 *path2) {
    gX_TRACELOG_PROLOGUE_LEVEL(gX_LOG_TRACE,"RMHeap_Load_Slot","RESOURCE_HEAP: Loading slot")
    gX_TraceLog_RESOURCE(gX_LOG_TRACE,"type: %i",type);
    gX_TraceLog_RESOURCE(gX_LOG_TRACE,"path1: %s",path1);
    gX_TraceLog_RESOURCE(gX_LOG_TRACE,"path2: %s",path2);
    switch (type) {
        RMHEAP_LOAD_SLOT(texture,Texture,TEXTURE)
        RMHEAP_LOAD_SLOT2(shader,Shader,SHADER)
        RMHEAP_LOAD_SLOT(font,Font,FONT)
        RMHEAP_LOAD_SLOT(model,Model,MODEL)
        RMHEAP_LOAD_SLOT(sound,Sound,SOUND)
        RMHEAP_LOAD_SLOT(music,Music,MUSIC)
        default: break;
    }
    gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Slot loaded")
}

static gX_I0 gX_RMHeap_LoadValues_Slot(gX_I0 *slotPtr, gX_I32 type, gX_F32 val1, gX_F32 val2) {
    gX_TRACELOG_PROLOGUE_LEVEL(gX_LOG_TRACE,"RMHeap_LoadValues_Slot","RESOURCE_HEAP: Loading values to slot")
    gX_TraceLog_RESOURCE(gX_LOG_TRACE,"type: %i",type);
    gX_TraceLog_RESOURCE(gX_LOG_TRACE,"val1: %.3f",val1);
    gX_TraceLog_RESOURCE(gX_LOG_TRACE,"val2: %.3f",val2);
    switch (type) {
        case gX_DATATYPE_STRUCT_RENDERTEXTURE: {
            gX_RenderTexture *rtPtr = slotPtr;
            *rtPtr = gX_RenderTexture_Load((gX_U32)val1,(gX_U32)val2);
            break;
        }
        default: break;
    }
    gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Slot loaded")
}

//opencode: zero the slot without calling the backend unload wrapper.
//   Renderers unload their OWN copies of GPU resources (textures, shaders,
//   models) during gX_Renderer_Unload(). This RM slot has a duplicate copy
//   with the same GPU resource ID. Calling the wrapper again = double-free
//   (heap corruption, exit 134). The RM slot data is just tracking metadata —
//   actual GPU cleanup happens in rlglClose() at shutdown or when the
//   renderer that loaded it explicitly unloads.
#define RMHEAP_UNLOAD_SLOT(lc,mc,uc) \
    case gX_DATATYPE_STRUCT_##uc: { \
        gX_##mc *lc##Ptr = slotPtr; \
        memset(lc##Ptr, 0, sizeof(gX_##mc)); \
        break; \
    } \

static gX_I0 gX_RMHeap_Unload_Slot(gX_I0 *slotPtr, gX_I32 type) {
    gX_TRACELOG_PROLOGUE_LEVEL(gX_LOG_TRACE,"RMHeap_Unload_Slot","RESOURCE_HEAP: Unloading slot")
    gX_TraceLog_RESOURCE(gX_LOG_TRACE,"type: %i",type);
    switch (type) {
        RMHEAP_UNLOAD_SLOT(texture,Texture,TEXTURE)
        RMHEAP_UNLOAD_SLOT(rt,RenderTexture,RENDERTEXTURE)
        RMHEAP_UNLOAD_SLOT(shader,Shader,SHADER)
        RMHEAP_UNLOAD_SLOT(font,Font,FONT)
        RMHEAP_UNLOAD_SLOT(model,Model,MODEL)
        RMHEAP_UNLOAD_SLOT(sound,Sound,SOUND)
        RMHEAP_UNLOAD_SLOT(music,Music,MUSIC)
        default: break;
    }
    gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Unloading done")
}

gX_I0 *gX_RMHeap_Load(gX_Heap *rmheap, const gX_I8 *path1, const gX_I8 *path2) {
    gX_TRACELOG_PROLOGUE_LEVEL(gX_LOG_TRACE,"RMHeap_Load","RESOURCE_HEAP: Loading to heap")
    if (!rmheap || !gX_RMHeap_IsLoadType(rmheap->type)
        || ((!path1 || !path1[0]) && (!path2 || !path2[0]))
        || !gX_RMHeap_PathFits(path1) || !gX_RMHeap_PathFits(path2)) {
        gX_TraceLog_RESOURCE(gX_LOG_ERROR,
            "Rejected resource load (type %i, invalid path/meta)",
            rmheap ? rmheap->type : -1);
        gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Load failed")
        return 0;
    }
    gX_I32 slotIndex = -1;
    gX_I0 *slot = gX_Heap_Add_FirstEmpty_NoPtr_GetIndex(rmheap,&slotIndex);
    if (!slot || slotIndex < 0 || (gX_U32)slotIndex >= rmheap->amount) {
        gX_TraceLog_RESOURCE(gX_LOG_ERROR, "Failed to allocate slot in heap (type %i)", rmheap->type);
        gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Load failed")
        return 0;
    }
    gX_Heap_ClearBlock(rmheap, (gX_U32)slotIndex);
    
    gX_TraceLog_RESOURCE(gX_LOG_TRACE,"slotIndex %i",slotIndex);
    
    gX_RMHeap_Load_Slot(slot,rmheap->type,path1,path2);
    
    if ((path1 && gX_Heap_SetFileName(rmheap, (gX_U32)slotIndex, path1))
        || (path2 && gX_Heap_SetFileName2(rmheap, (gX_U32)slotIndex, path2))) {
        gX_Heap_Remove_Index_NoPtr(rmheap, (gX_U32)slotIndex);
        gX_TraceLog_RESOURCE(gX_LOG_ERROR,
            "Rejected resource metadata (type %i)", rmheap->type);
        gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Load failed")
        return 0;
    }
    gX_TraceLog_RESOURCE(gX_LOG_INFO, "Loaded [%s]%s type=%i slot=%i", path1 ? path1 : "", path2 ? path2 : "", rmheap->type, slotIndex);
    gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Loading done")
    return slot;
}

gX_I0 *gX_RMHeap_LoadFileName(gX_Heap *rmheap, const gX_I8 *dir, const gX_I8 *fn1, const gX_I8 *fn2) {
    gX_TRACELOG_PROLOGUE_LEVEL(gX_LOG_TRACE,"RMHeap_Load","RESOURCE_HEAP: Loading to heap")
    if (!rmheap || !gX_RMHeap_IsLoadType(rmheap->type)
        || ((!fn1 || !fn1[0]) && (!fn2 || !fn2[0]))
        || !gX_RMHeap_PathFits(fn1) || !gX_RMHeap_PathFits(fn2)) {
        gX_TraceLog_RESOURCE(gX_LOG_ERROR,
            "Rejected file resource load (type %i, invalid name)",
            rmheap ? rmheap->type : -1);
        gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Load failed")
        return 0;
    }
    const gX_I8 *prefix = dir ? dir : (const gX_I8 *)"";
    gX_I8 path1[1024] = {0};
    gX_I8 path2[1024] = {0};
    if (fn1 && snprintf(path1, sizeof(path1), "%s%s", prefix, fn1)
            >= (gX_I32)sizeof(path1)) {
        gX_TraceLog_RESOURCE(gX_LOG_ERROR,
            "Rejected resource path (truncated)");
        gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Load failed")
        return 0;
    }
    if (fn2 && snprintf(path2, sizeof(path2), "%s%s", prefix, fn2)
            >= (gX_I32)sizeof(path2)) {
        gX_TraceLog_RESOURCE(gX_LOG_ERROR,
            "Rejected resource path (truncated)");
        gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Load failed")
        return 0;
    }

    gX_I32 slotIndex = -1;
    gX_I0 *slot = gX_Heap_Add_FirstEmpty_NoPtr_GetIndex(rmheap,&slotIndex);
    if (!slot || slotIndex < 0 || (gX_U32)slotIndex >= rmheap->amount) {
        gX_TraceLog_RESOURCE(gX_LOG_ERROR,
            "Failed to allocate slot in heap (type %i)", rmheap->type);
        gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Load failed")
        return 0;
    }
    if (gX_Heap_ClearBlock(rmheap, (gX_U32)slotIndex) != 0) {
        gX_Heap_Remove_Index_NoPtr(rmheap, (gX_U32)slotIndex);
        gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Load failed")
        return 0;
    }
    
    gX_TraceLog_RESOURCE(gX_LOG_TRACE,"slotIndex %i",slotIndex);
    
    gX_RMHeap_Load_Slot(slot,rmheap->type,path1,path2);
    
    if ((fn1 && gX_Heap_SetFileName(rmheap, (gX_U32)slotIndex, fn1))
        || (fn2 && gX_Heap_SetFileName2(rmheap, (gX_U32)slotIndex, fn2))) {
        gX_Heap_Remove_Index_NoPtr(rmheap, (gX_U32)slotIndex);
        gX_TraceLog_RESOURCE(gX_LOG_ERROR,
            "Rejected resource metadata (type %i)", rmheap->type);
        gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Load failed")
        return 0;
    }
    gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Loading done")
    return slot;
}

//ai: GX-I192 — a reload candidate must be a real resource. A failed shader
//    compile returns the borrowed default program and a missing texture
//    returns the checkerboard fallback; neither may replace a working slot.
static gX_I1 gX_RMHeap_LoadedValueValid(gX_I32 type, const gX_I0 *value)
{
    if (!value) return 0;
    switch (type) {
        case gX_DATATYPE_STRUCT_TEXTURE: {
            const gX_Texture *texture = (const gX_Texture *)value;
            return texture->id != 0 && !gX_Texture_LastLoadFallback;
        }
        case gX_DATATYPE_STRUCT_SHADER: {
            const gX_Shader *shader = (const gX_Shader *)value;
            return shader->id != 0
                && shader->id != gX_RHI_Shader_GetDefault();
        }
        case gX_DATATYPE_STRUCT_FONT: {
            const gX_Font *font = (const gX_Font *)value;
            return font->glyphCount > 0 && font->texture.id != 0;
        }
        case gX_DATATYPE_STRUCT_MODEL: {
            const gX_Model *model = (const gX_Model *)value;
            return model->meshCount > 0 && model->meshes != NULL;
        }
        case gX_DATATYPE_STRUCT_SOUND: {
            const gX_Sound *sound = (const gX_Sound *)value;
            return sound->stream.buffer != NULL && sound->frameCount > 0;
        }
        case gX_DATATYPE_STRUCT_MUSIC: {
            const gX_Music *music = (const gX_Music *)value;
            return music->stream.buffer != NULL || music->ctxData != NULL;
        }
        default: return 0;
    }
}

//ai: GX-I192 — discard the synthetic fallback the loader created for a
//    rejected candidate; other failed loads are left to the backend.
static gX_I0 gX_RMHeap_DiscardCandidate(gX_I32 type, gX_I0 *value)
{
    if (!value || type != gX_DATATYPE_STRUCT_TEXTURE) return;
    gX_Texture *texture = (gX_Texture *)value;
    if (texture->id != 0 && gX_Texture_LastLoadFallback)
        gX_Texture_Unload(*texture);
}

gX_I32 gX_RMHeap_IndexOfPtr(gX_Heap *rmheap, const gX_I0 *ptr)
{
    if (!rmheap || !rmheap->data || !ptr || rmheap->blockSize == 0) return -1;
    const gX_I8 *base = (const gX_I8 *)rmheap->data;
    const gX_I8 *value = (const gX_I8 *)ptr;
    if (value < base) return -1;
    size_t offset = (size_t)(value - base);
    if (offset % rmheap->blockSize != 0) return -1;
    size_t index = offset / rmheap->blockSize;
    if (index >= rmheap->amount) return -1;
    return (gX_I32)index;
}

gX_I0 *gX_RMHeap_ReloadResolved(gX_Heap *rmheap, gX_U32 index,
    const gX_I8 *key1, const gX_I8 *key2,
    const gX_I8 *load1, const gX_I8 *load2) {
    gX_TRACELOG_PROLOGUE_LEVEL(gX_LOG_TRACE,"RMHeap_ReloadResolved","RESOURCE_HEAP: Reloading to heap")
    if (!rmheap || !gX_RMHeap_IsLoadType(rmheap->type)
        || !gX_RMHeap_SlotUsed(rmheap, index)
        || ((!load1 || !load1[0]) && (!load2 || !load2[0]))
        || !gX_RMHeap_PathFits(load1) || !gX_RMHeap_PathFits(load2)) {
        gX_TraceLog_RESOURCE(gX_LOG_ERROR,
            "Rejected resource reload (type %i, index %u)",
            rmheap ? rmheap->type : -1, index);
        gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Reload failed")
        return 0;
    }
    gX_I0 *slot = gX_Heap_SeekPtr_Index(rmheap,index);
    if (!slot) {
        gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Reload failed")
        return 0;
    }
    gX_U32 blockSize = rmheap->blockSize;
    if (blockSize == 0 || blockSize > (1u << 20)) {
        gX_TraceLog_RESOURCE(gX_LOG_ERROR,
            "Rejected resource reload size (type %i, size %u)",
            rmheap->type, blockSize);
        gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Reload failed")
        return 0;
    }
    gX_I0 *candidate = malloc(blockSize);
    if (!candidate) {
        gX_TraceLog_RESOURCE(gX_LOG_ERROR,
            "Resource reload allocation failed (type %i, size %u)",
            rmheap->type, blockSize);
        gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Reload failed")
        return 0;
    }
    memset(candidate, 0, blockSize);
    gX_RMHeap_Load_Slot(candidate, rmheap->type, load1, load2);
    if (!gX_RMHeap_LoadedValueValid(rmheap->type, candidate)) {
        gX_RMHeap_DiscardCandidate(rmheap->type, candidate);
        free(candidate);
        gX_TraceLog_RESOURCE(gX_LOG_WARNING,
            "Rejected resource reload candidate (type %i, index %u)",
            rmheap->type, index);
        gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Reload failed")
        return 0;
    }
    gX_RMHeap_Unload_Slot(slot, rmheap->type);
    memcpy(slot, candidate, blockSize);
    free(candidate);
    if (key1) gX_Heap_SetFileName( rmheap, index, key1);
    if (key2) gX_Heap_SetFileName2(rmheap, index, key2);
    gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Reloading done")
    return slot;
}

gX_I0 *gX_RMHeap_Reload(gX_Heap *rmheap, gX_U32 index, const gX_I8 *path1, const gX_I8 *path2) {
    return gX_RMHeap_ReloadResolved(rmheap, index, path1, path2, path1, path2);
}

gX_I0 *gX_RMHeap_LoadValues(gX_Heap *rmheap, gX_F32 val1, gX_F32 val2) {
    gX_TRACELOG_PROLOGUE_LEVEL(gX_LOG_TRACE,"RMHeap_LoadValues","RESOURCE_HEAP: Loading values to heap")
    if (!rmheap || !gX_RMHeap_IsValueType(rmheap->type)) {
        gX_TraceLog_RESOURCE(gX_LOG_ERROR,
            "Rejected value resource load (type %i)",
            rmheap ? rmheap->type : -1);
        gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Load failed")
        return 0;
    }
    //opencode: fix index — use GetIndex directly instead of broken SeekIndex_FirstEmpty
    gX_I32 slotIndex = -1;
    gX_I0 *slot = gX_Heap_Add_FirstEmpty_NoPtr_GetIndex(rmheap, &slotIndex);
    if (!slot || slotIndex < 0 || (gX_U32)slotIndex >= rmheap->amount) {
        gX_TraceLog_RESOURCE(gX_LOG_ERROR,
            "Failed to allocate value slot (type %i)", rmheap->type);
        gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Load failed")
        return 0;
    }
    gX_Heap_ClearBlock(rmheap, (gX_U32)slotIndex);
    gX_RMHeap_LoadValues_Slot(slot,rmheap->type,val1,val2);
    gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Loading done")
    return slot;
}

gX_I0 *gX_RMHeap_ReloadValues(gX_Heap *rmheap, gX_U32 index, gX_F32 val1, gX_F32 val2) {
    gX_TRACELOG_PROLOGUE_LEVEL(gX_LOG_TRACE,"RMHeap_ReloadValues","RESOURCE_HEAP: Reloading values to heap")
    if (!rmheap || !gX_RMHeap_IsValueType(rmheap->type)
        || !gX_RMHeap_SlotUsed(rmheap, index)) {
        gX_TraceLog_RESOURCE(gX_LOG_ERROR,
            "Rejected value reload (type %i, index %u)",
            rmheap ? rmheap->type : -1, index);
        gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Reload failed")
        return 0;
    }
    gX_I0 *slot = gX_Heap_SeekPtr_Index(rmheap,index);
    if (!slot) {
        gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Reload failed")
        return 0;
    }

    gX_RMHeap_Unload_Slot(slot, rmheap->type);
    gX_RMHeap_LoadValues_Slot(slot,rmheap->type,val1,val2);
    gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Reloading done")
    return slot;
}

gX_I0 gX_RMHeap_Unload(gX_Heap *rmheap, gX_U32 index) {
    gX_TRACELOG_PROLOGUE_LEVEL(gX_LOG_TRACE,"RMHeap_Unload","RESOURCE_HEAP: Unloading from heap")
    if (!gX_RMHeap_SlotUsed(rmheap, index)) {
        gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Unload skipped")
        return;
    }
    gX_I0 *slot = gX_Heap_Remove_Index_NoPtr(rmheap,index);
    if (!slot) {
        gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Unload failed")
        return;
    }
    gX_RMHeap_Unload_Slot(slot, rmheap->type);
    gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Unloading done")
}

//first check is resource exists: if not, load
gX_I0 *gX_RMHeap_CheckElseLoad(gX_Heap *rmheap, const gX_I8 *path1, const gX_I8 *path2) {
    gX_TRACELOG_PROLOGUE_LEVEL(gX_LOG_TRACE,"RMHeap_CheckElseLoad","RESOURCE_HEAP: Checking if loaded - loading if not")
    gX_I0 *result = 0;
    
    gX_I0 *testLoaded = 0;
    testLoaded = gX_RMHeap_GetPtr_FileName(rmheap, path1);
    if (testLoaded == 0) {
        gX_TraceLog_RESOURCE(gX_LOG_TRACE,"nothing found: loading");
        result = gX_RMHeap_Load(rmheap, path1, path2);
        gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Loading done")
    }
    else {
        gX_TraceLog_RESOURCE(gX_LOG_TRACE,"something found: returning ptr to resource");
        result = testLoaded;
        gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Checking done")
    }
    
    return result;
}

gX_I0 *gX_RMHeap_CheckElseLoadFileName(gX_Heap *rmheap, const gX_I8 *dir, const gX_I8 *fn1, const gX_I8 *fn2) {
    gX_TRACELOG_PROLOGUE_LEVEL(gX_LOG_TRACE,"RMHeap_CheckElseLoad","RESOURCE_HEAP: Checking if loaded - loading if not")
    gX_I0 *result = 0;
    
    gX_I0 *testLoaded = 0;
    if (fn1 && fn1[0]) {
        testLoaded = gX_RMHeap_GetPtr_FileName(rmheap, fn1);
    } else if (fn2 && fn2[0]) {
        //opencode: fragment-only shader — look up by fn2
        testLoaded = gX_RMHeap_GetPtr_FileName2(rmheap, fn2);
    }
    if (testLoaded == 0) {
        gX_TraceLog_RESOURCE(gX_LOG_TRACE,"nothing found: loading");
        result = gX_RMHeap_LoadFileName(rmheap, dir, fn1, fn2);
        gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Loading done")
    }
    else {
        gX_TraceLog_RESOURCE(gX_LOG_TRACE,"something found: returning ptr to resource");
        result = testLoaded;
        gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Checking done")
    }
    
    return result;
}

gX_I0 *gX_RMHeap_GetPtr_FileName( gX_Heap *rmheap, const gX_I8 *filename) {
    gX_TRACELOG_PROLOGUE_LEVEL(gX_LOG_TRACE,"RMHeap_GetPtr_FileName",
                         gX_Text_Format("RESOURCE_HEAP: Getting ptr for filename %s",filename))
    gX_I0 *result = 0;
    if (!rmheap || !rmheap->fileName || !rmheap->meta
        || !filename || !filename[0]) {
        gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: null filename")
        return result;
    }
    gX_U32 i = 0;
    for (i = 0; i < rmheap->amount; i++) {
        gX_TraceLog_RESOURCE(gX_LOG_TRACE,"i: %i",i);
        if (rmheap->meta[i].USED
            && !strcmp(rmheap->fileName[i],filename)) {
            gX_TraceLog_RESOURCE(gX_LOG_TRACE,"found: %i",i);
            result = gX_Heap_SeekPtr_Index(rmheap, i);
            break;
        }
    }
    if (!result) {
        gX_TraceLog_RESOURCE(gX_LOG_TRACE,"did not find anything");
    }
    
    gX_TraceLog_RESOURCE(gX_LOG_TRACE,"i: %i, p: 0x%x",i,result);
    
    gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Getting done")
    return result;
}

//opencode: filename2 lookup (searches fileName2[], used for fragment shader paths)
gX_I0 *gX_RMHeap_GetPtr_FileName2(gX_Heap *rmheap, const gX_I8 *filename2) {
    gX_TRACELOG_PROLOGUE_LEVEL(gX_LOG_TRACE,"RMHeap_GetPtr_FileName2",
                         gX_Text_Format("RESOURCE_HEAP: Getting ptr for filename2 %s",filename2))
    gX_I0 *result = 0;
    //[ai: idea=GX-I307, reason="early return must balance the trace stack so later logs stay visible"]
    if (!rmheap || !filename2 || !filename2[0] || !rmheap->fileName2
        || !rmheap->meta) {
        gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Getting done")
        return result;
    }
    
    gX_U32 i = 0;
    for (i = 0; i < rmheap->amount; i++) {
        gX_TraceLog_RESOURCE(gX_LOG_TRACE,"i: %i",i);
        if (rmheap->meta[i].USED
            && !strcmp(rmheap->fileName2[i],filename2)) {
            gX_TraceLog_RESOURCE(gX_LOG_TRACE,"found: %i",i);
            result = gX_Heap_SeekPtr_Index(rmheap, i);
            break;
        }
    }
    if (!result) {
        gX_TraceLog_RESOURCE(gX_LOG_TRACE,"did not find anything");
    }
    
    gX_TraceLog_RESOURCE(gX_LOG_TRACE,"i: %i, p: 0x%x",i,result);
    
    gX_TRACELOG_EPILOGUE_LEVEL(gX_LOG_TRACE,"RESOURCE_HEAP: Getting done")
    return result;
}
