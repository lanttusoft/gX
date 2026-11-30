/**********************************************************************************************
*
*   [gX: src/rhi/rhi_buf.c]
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


//opencode: RHI Buffer — VAO/VBO lifecycle + attribute binding.
#include "rhi_buf.h"
#include "rhi_debug.h"
#include "rhi_gl.h"
#include "rhi_validate.h"
#include "rhi_caps.h"
#include "../common/log.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

//opencode: VAO availability — GL 3.0+ core, GLES 3.0+, or GL_OES_vertex_array_object
//   On GLFW/raylib (GL 3.3+/4.3+) VAOs are always mandatory.
gX_I1 gX_RHI_HasVAOs(gX_I0) {
    return 1; // GL 3.3+ core profile — VAOs are mandatory
}

#ifndef GX_LEAN_RELEASE
//ai: GX-I171 — debug-only buffer ownership. Names, sizes, labels and indexed
//    binds are tracked; glIsBuffer supplies the liveness truth so a name
//    recycled by raylib or raw GL is not mistaken for a use-after-delete.
#define GX_BUFFER_OWNER_MAX 1024
#define GX_BUFFER_LABEL_MAX 48
#define GX_BUFFER_INDEXED_MAX 64
#define GX_BUFFER_IMAGE_MAX 32

typedef struct {
    gX_U32 id;
    gX_U32 size;
    gX_U32 usage;
    gX_U32 generation;
    gX_I1 alive;
    gX_I1 foreign;
    gX_I8 label[GX_BUFFER_LABEL_MAX];
} gX_BufferOwner;

typedef struct {
    gX_U32 target;
    gX_U32 index;
    gX_U32 buffer;
} gX_BufferIndexedBind;

typedef struct {
    gX_U32 texture;
    gX_U32 unit;
    gX_U32 access;
    gX_U32 format;
} gX_BufferImageBind;

static gX_BufferOwner *s_bufferOwners;
static gX_U32 s_bufferOwnerCount;
static gX_I1 s_bufferOwnerFull;
static gX_I1 s_bufferOwnerFailed;
static gX_BufferIndexedBind s_bufferIndexed[GX_BUFFER_INDEXED_MAX];
static gX_I32 s_bufferIndexedCount;
static gX_BufferImageBind s_bufferImages[GX_BUFFER_IMAGE_MAX];
static gX_I32 s_bufferImageCount;
static gX_I1 s_bufferTraceEnv;
static gX_I1 s_bufferTraceChecked;
static gX_I1 s_bufferIndexedFullWarned;
static gX_I1 s_bufferImageFullWarned;
static GLint s_bufferMaxUboBindings = -1;
static GLint s_bufferMaxSsboBindings = -1;
static gX_U32 s_bufferDeadWarned[64];
static gX_I32 s_bufferDeadWarnedCount;

static gX_I1 gX_Buffer_WarnOnce(gX_U32 id, gX_U32 generation)
{
    gX_U32 key = id * 2654435761u ^ generation * 31u;
    for (gX_I32 i = 0; i < s_bufferDeadWarnedCount; i++) {
        if (s_bufferDeadWarned[i] == key) return 0;
    }
    if (s_bufferDeadWarnedCount < 64)
        s_bufferDeadWarned[s_bufferDeadWarnedCount++] = key;
    return 1;
}

static GLenum gX_Buffer_BindingPname(GLuint target);

static gX_I1 gX_BufferDebug_Checks(void)
{
    if (!s_bufferTraceChecked) {
        s_bufferTraceChecked = 1;
        const gX_I8 *value = (const gX_I8 *)getenv("GX_BUFFER_TRACE");
        s_bufferTraceEnv = value && value[0] && value[0] != '0';
    }
    return s_bufferTraceEnv || g_rhiValidateEnabled;
}

static gX_I0 gX_BufferDebug_Init(void)
{
    if (s_bufferOwners || s_bufferOwnerFailed) return;
    s_bufferOwners = (gX_BufferOwner *)calloc(GX_BUFFER_OWNER_MAX,
        sizeof(*s_bufferOwners));
    if (!s_bufferOwners) {
        s_bufferOwnerFailed = 1;
        gX_TraceLog(gX_LOG_WARNING,
            "RHI_BUFFER: owner registry allocation failed");
    }
}

static gX_BufferOwner *gX_BufferOwner_Find(gX_U32 id)
{
    if (!s_bufferOwners || id == 0) return NULL;
    for (gX_U32 i = 0; i < s_bufferOwnerCount; i++) {
        if (s_bufferOwners[i].id == id) return &s_bufferOwners[i];
    }
    return NULL;
}

static gX_BufferOwner *gX_BufferOwner_Add(gX_U32 id, const gX_I8 *label,
    gX_U32 size, gX_U32 usage, gX_I1 foreign)
{
    if (id == 0) return NULL;
    gX_BufferDebug_Init();
    if (!s_bufferOwners) return NULL;
    gX_BufferOwner *owner = gX_BufferOwner_Find(id);
    if (!owner) {
        if (s_bufferOwnerCount >= GX_BUFFER_OWNER_MAX) {
            if (!s_bufferOwnerFull) {
                s_bufferOwnerFull = 1;
                gX_TraceLog(gX_LOG_WARNING,
                    "RHI_BUFFER: owner registry full at %d names; "
                    "new allocations are untracked", GX_BUFFER_OWNER_MAX);
            }
            return NULL;
        }
        owner = &s_bufferOwners[s_bufferOwnerCount++];
        memset(owner, 0, sizeof(*owner));
        owner->id = id;
        owner->generation = 1;
    } else {
        owner->generation++;
    }
    owner->alive = 1;
    owner->foreign = foreign;
    owner->size = size;
    owner->usage = usage;
    snprintf((char *)owner->label, sizeof(owner->label), "%s",
        label && label[0] ? (const char *)label : "buffer");
    return owner;
}

static gX_I0 gX_BufferOwner_MarkDead(gX_U32 id)
{
    gX_BufferOwner *owner = gX_BufferOwner_Find(id);
    if (owner) owner->alive = 0;
}

static gX_I0 gX_BufferOwner_UpdateSize(gX_U32 id, gX_U32 size, gX_U32 usage)
{
    gX_BufferOwner *owner = gX_BufferOwner_Find(id);
    if (!owner) return;
    owner->size = size;
    owner->usage = usage;
}

static gX_I1 gX_Buffer_IsLive(gX_U32 id, const gX_I8 *operation)
{
    if (id == 0) return 1;
    if (!gX_BufferDebug_Checks()) return 1;
    GLboolean live = glIsBuffer((GLuint)id);
    gX_BufferOwner *owner = gX_BufferOwner_Find(id);
    if (live) {
        if (!owner) {
            gX_BufferOwner_Add(id, (const gX_I8 *)"foreign", 0, 0, 1);
        } else if (!owner->alive) {
            gX_BufferOwner_Add(id, (const gX_I8 *)"reused", 0, 0, 1);
            gX_TraceLog(gX_LOG_TRACE,
                "RHI_BUFFER: name %u recycled by a live buffer during %s",
                id, operation ? operation : "?");
        }
        return 1;
    }
    if (!owner) {
        gX_TraceLog(gX_LOG_TRACE,
            "RHI_BUFFER: name %u is not live yet; allowing the first bind "
            "in %s", id, operation ? operation : "?");
        return 1;
    }
    gX_U32 generation = owner ? owner->generation : 0;
    if (owner) owner->alive = 0;
    if (!gX_Buffer_WarnOnce(id, generation)) return 0;
    const gX_I8 *hint = gX_RHI_Hint_For(
        (const gX_I8 *)"buffer use-after-delete");
    if (hint) {
        gX_TraceLog(gX_LOG_WARNING,
            "RHI_VALIDATE: buffer %u use after delete in %s | %s",
            id, operation ? operation : "?", hint);
    } else {
        gX_TraceLog(gX_LOG_WARNING,
            "RHI_VALIDATE: buffer %u use after delete in %s",
            id, operation ? operation : "?");
    }
    return 0;
}

static gX_I1 gX_Buffer_IsLiveTexture(gX_U32 id)
{
    if (id == 0) return 1;
    if (!gX_BufferDebug_Checks()) return 1;
    return glIsTexture((GLuint)id) ? 1 : 0;
}

static gX_I1 gX_Buffer_HasUbo(const gX_RHI_Caps *caps)
{
    if (!caps) return 0;
    if (caps->isGLES) return caps->glMajor >= 3;
    return caps->glMajor > 3 || (caps->glMajor == 3 && caps->glMinor >= 1);
}

static gX_I0 gX_Buffer_CheckCurrent(gX_U32 id)
{
    static const GLenum targets[] = {
        GL_ARRAY_BUFFER, GL_ELEMENT_ARRAY_BUFFER, GL_UNIFORM_BUFFER,
        GL_PIXEL_PACK_BUFFER, GL_PIXEL_UNPACK_BUFFER,
        GL_COPY_READ_BUFFER, GL_COPY_WRITE_BUFFER,
        GL_TRANSFORM_FEEDBACK_BUFFER
    };
    const gX_RHI_Caps *caps = gX_RHI_GetCaps();
    gX_I1 hasUbo = gX_Buffer_HasUbo(caps);
    for (gX_U32 i = 0; i < sizeof(targets) / sizeof(targets[0]); i++) {
        if ((targets[i] == GL_COPY_READ_BUFFER
                || targets[i] == GL_COPY_WRITE_BUFFER) && !hasUbo)
            continue;
        if (targets[i] == GL_UNIFORM_BUFFER && !hasUbo) continue;
        GLenum pname = gX_Buffer_BindingPname(targets[i]);
        GLint bound = 0;
        if (pname == 0) continue;
        glGetIntegerv(pname, &bound);
        if ((gX_U32)bound == id) {
            gX_TraceLog(gX_LOG_TRACE,
                "RHI_BUFFER: name %u deleted while bound target=0x%x",
                id, targets[i]);
        }
    }
    GLint max = 0;
    if (hasUbo) {
        glGetIntegerv(GL_MAX_UNIFORM_BUFFER_BINDINGS, &max);
        for (GLint i = 0; i < max && i < 128; i++) {
            GLint bound = 0;
            glGetIntegeri_v(GL_UNIFORM_BUFFER_BINDING, (GLuint)i, &bound);
            if ((gX_U32)bound == id) {
                gX_TraceLog(gX_LOG_TRACE,
                    "RHI_BUFFER: name %u deleted while UBO index=%d", id, i);
            }
        }
    }
    if (caps && caps->hasSSBO) {
        max = 0;
        glGetIntegerv(GL_MAX_SHADER_STORAGE_BUFFER_BINDINGS, &max);
        for (GLint i = 0; i < max && i < 128; i++) {
            GLint bound = 0;
            glGetIntegeri_v(GL_SHADER_STORAGE_BUFFER_BINDING, (GLuint)i,
                &bound);
            if ((gX_U32)bound == id) {
                gX_TraceLog(gX_LOG_TRACE,
                    "RHI_BUFFER: name %u deleted while SSBO index=%d", id, i);
            }
        }
    }
}

static gX_I0 gX_Buffer_IndexedRecord(gX_U32 target, gX_U32 index,
    gX_U32 buffer)
{
    gX_I32 found = -1;
    for (gX_I32 i = 0; i < s_bufferIndexedCount; i++) {
        if (s_bufferIndexed[i].target == target
            && s_bufferIndexed[i].index == index) {
            found = i;
            break;
        }
    }
    if (buffer == 0) {
        if (found >= 0) {
            s_bufferIndexed[found] = s_bufferIndexed[--s_bufferIndexedCount];
        }
        return;
    }
    if (found < 0) {
        if (s_bufferIndexedCount >= GX_BUFFER_INDEXED_MAX) {
            if (!s_bufferIndexedFullWarned) {
                s_bufferIndexedFullWarned = 1;
                gX_TraceLog(gX_LOG_WARNING,
                    "RHI_BUFFER: indexed bind table full at %d entries",
                    GX_BUFFER_INDEXED_MAX);
            }
            return;
        }
        found = s_bufferIndexedCount++;
    }
    s_bufferIndexed[found].target = target;
    s_bufferIndexed[found].index = index;
    s_bufferIndexed[found].buffer = buffer;
}

static gX_I0 gX_Buffer_ImageRecord(gX_U32 texture, gX_U32 unit,
    gX_U32 access, gX_U32 format)
{
    gX_I32 found = -1;
    for (gX_I32 i = 0; i < s_bufferImageCount; i++) {
        if (s_bufferImages[i].unit == unit) {
            found = i;
            break;
        }
    }
    if (texture == 0) {
        if (found >= 0) {
            s_bufferImages[found] = s_bufferImages[--s_bufferImageCount];
        }
        return;
    }
    if (found < 0) {
        if (s_bufferImageCount >= GX_BUFFER_IMAGE_MAX) {
            if (!s_bufferImageFullWarned) {
                s_bufferImageFullWarned = 1;
                gX_TraceLog(gX_LOG_WARNING,
                    "RHI_BUFFER: image bind table full at %d entries",
                    GX_BUFFER_IMAGE_MAX);
            }
            return;
        }
        found = s_bufferImageCount++;
    }
    s_bufferImages[found].texture = texture;
    s_bufferImages[found].unit = unit;
    s_bufferImages[found].access = access;
    s_bufferImages[found].format = format;
}

gX_I0 gX_RHI_Buffer_DebugDump(const gX_I8 *label)
{
    gX_BufferDebug_Init();
    gX_U32 alive = 0;
    for (gX_U32 i = 0; i < s_bufferOwnerCount; i++) {
        if (s_bufferOwners[i].alive) alive++;
    }
    gX_TraceLog(gX_LOG_NOTICE,
        "RHI_BUFFER label=%s owners=%u alive=%u indexed=%d images=%d",
        label ? label : "?", s_bufferOwnerCount, alive,
        s_bufferIndexedCount, s_bufferImageCount);
    for (gX_U32 i = 0; i < s_bufferOwnerCount; i++) {
        gX_BufferOwner *owner = &s_bufferOwners[i];
        if (!owner->alive) continue;
        gX_TraceLog(gX_LOG_NOTICE,
            "RHI_BUFFER id=%u size=%u usage=0x%x foreign=%d gen=%u label=%s",
            owner->id, owner->size, owner->usage, (gX_I32)owner->foreign,
            owner->generation, owner->label);
    }
    for (gX_I32 i = 0; i < s_bufferIndexedCount; i++) {
        gX_TraceLog(gX_LOG_NOTICE,
            "RHI_BUFFER bind target=0x%x index=%u buffer=%u",
            s_bufferIndexed[i].target, s_bufferIndexed[i].index,
            s_bufferIndexed[i].buffer);
    }
    for (gX_I32 i = 0; i < s_bufferImageCount; i++) {
        gX_TraceLog(gX_LOG_NOTICE,
            "RHI_BUFFER image unit=%u texture=%u access=0x%x format=0x%x",
            s_bufferImages[i].unit, s_bufferImages[i].texture,
            s_bufferImages[i].access, s_bufferImages[i].format);
    }
}

gX_I1 gX_RHI_Buffer_TrackIndexedBind(gX_U32 target, gX_U32 index,
    gX_U32 buffer)
{
    if (!gX_BufferDebug_Checks()) return 1;
    if (target != GL_UNIFORM_BUFFER
        && target != GL_SHADER_STORAGE_BUFFER
        && target != GL_ATOMIC_COUNTER_BUFFER
        && target != GL_TRANSFORM_FEEDBACK_BUFFER) {
        gX_TraceLog(gX_LOG_WARNING,
            "RHI_VALIDATE: buffer indexed bind target 0x%x is not indexed",
            target);
        return 0;
    }
    gX_I1 ok = gX_Buffer_IsLive(buffer, (const gX_I8 *)"indexed bind");
    if (gX_BufferDebug_Checks()) {
        GLint max = 0;
        GLenum maxPname = 0;
        if (target == GL_UNIFORM_BUFFER) {
            maxPname = GL_MAX_UNIFORM_BUFFER_BINDINGS;
            if (s_bufferMaxUboBindings < 0) {
                glGetIntegerv(maxPname, &s_bufferMaxUboBindings);
                if (s_bufferMaxUboBindings < 0) s_bufferMaxUboBindings = 0;
            }
            max = s_bufferMaxUboBindings;
        } else if (target == GL_SHADER_STORAGE_BUFFER) {
            const gX_RHI_Caps *caps = gX_RHI_GetCaps();
            if (caps && caps->hasSSBO) {
                maxPname = GL_MAX_SHADER_STORAGE_BUFFER_BINDINGS;
                if (s_bufferMaxSsboBindings < 0) {
                    glGetIntegerv(maxPname, &s_bufferMaxSsboBindings);
                    if (s_bufferMaxSsboBindings < 0)
                        s_bufferMaxSsboBindings = 0;
                }
                max = s_bufferMaxSsboBindings;
            }
        }
        if (maxPname) {
            if (max > 0 && index >= (gX_U32)max) {
                gX_TraceLog(gX_LOG_WARNING,
                    "RHI_VALIDATE: buffer indexed bind target=0x%x "
                    "index=%u >= max=%d", target, index, max);
                ok = 0;
            }
        }
    }
    if (ok) gX_Buffer_IndexedRecord(target, index, buffer);
    return ok;
}

gX_I1 gX_RHI_Buffer_TrackImageBind(gX_U32 texture, gX_U32 unit,
    gX_U32 access, gX_U32 format)
{
    if (!gX_BufferDebug_Checks()) return 1;
    gX_I1 ok = gX_Buffer_IsLiveTexture(texture);
    const gX_RHI_Caps *caps = gX_RHI_GetCaps();
    if (caps && caps->hasCompute) {
        GLint maxUnits = 0;
        glGetIntegerv(GL_MAX_IMAGE_UNITS, &maxUnits);
        if (maxUnits > 0 && unit >= (gX_U32)maxUnits) {
            gX_TraceLog(gX_LOG_WARNING,
                "RHI_VALIDATE: image unit %u >= max=%d", unit, maxUnits);
            ok = 0;
        }
        if (access != GL_READ_ONLY && access != GL_WRITE_ONLY
            && access != GL_READ_WRITE) {
            gX_TraceLog(gX_LOG_WARNING,
                "RHI_VALIDATE: image bind access 0x%x is not READ_ONLY/"
                "WRITE_ONLY/READ_WRITE", access);
            ok = 0;
        }
        if (format == 0) {
            gX_TraceLog(gX_LOG_WARNING,
                "RHI_VALIDATE: image bind unit=%u has format 0", unit);
            ok = 0;
        }
    }
    if (!ok && texture != 0) {
        gX_TraceLog(gX_LOG_WARNING,
            "RHI_VALIDATE: image bind unit=%u texture %u is not live",
            unit, texture);
    }
    if (ok) gX_Buffer_ImageRecord(texture, unit, access, format);
    return ok;
}
#endif

gX_U32 gX_RHI_VAO_Create(const gX_I8 *name) {
    //opencode: no fake-ID fallback — VAO_Bind/VAO_Delete would crash with
    //   virtual IDs on a VAO-less context. A real software-VAO emulation
    //   (attribute-state shadow table) must be implemented at GLES port time.
    if (!gX_RHI_HasVAOs()) return 0;
    gX_U32 vao = 0;
    glGenVertexArrays(1, &vao);
    //opencode: bind before labeling — NVIDIA's glObjectLabel rejects names
    //   that were never bound ("unknown vertex array object").
    glBindVertexArray(vao);
    gX_RHI_Debug_Label(vao, GL_VERTEX_ARRAY, name);
    glBindVertexArray(0);
    return vao;
}

gX_I0 gX_RHI_VAO_Bind(gX_U32 vao) {
    glBindVertexArray(vao);
}

gX_I0 gX_RHI_VAO_Delete(gX_U32 vao) {
    if (vao) glDeleteVertexArrays(1, &vao);
}

gX_U32 gX_RHI_Buffer_Create(const gX_I8 *name) {
    gX_U32 buf = 0;
#ifndef GX_LEAN_RELEASE
    gX_I1 track = gX_BufferDebug_Checks();
    if (track) gX_BufferDebug_Init();
#endif
    glGenBuffers(1, &buf);
    //opencode: bind before labeling — NVIDIA's glObjectLabel rejects names
    //   that were never bound ("unknown buffer object").
    glBindBuffer(GL_ARRAY_BUFFER, buf);
    gX_RHI_Debug_Label(buf, GL_BUFFER, name);
    glBindBuffer(GL_ARRAY_BUFFER, 0);
#ifndef GX_LEAN_RELEASE
    if (track) {
        if (buf) {
            gX_BufferOwner_Add(buf, name, 0, 0, 0);
        } else {
            gX_TraceLog(gX_LOG_WARNING,
                "RHI_BUFFER: glGenBuffers returned 0");
        }
    }
#endif
    return buf;
}

gX_I0 gX_RHI_Buffer_Bind(gX_U32 target, gX_U32 buffer) {
    if (!gX_RHI_Debug_AssertThread("Buffer_Bind")) return;
#ifndef GX_LEAN_RELEASE
    if (gX_BufferDebug_Checks() && gX_Buffer_BindingPname(target) == 0) {
        gX_TraceLog(gX_LOG_WARNING,
            "RHI_VALIDATE: buffer bind target 0x%x is not a tracked target",
            target);
        return;
    }
    if (buffer && !gX_Buffer_IsLive(buffer, (const gX_I8 *)"Buffer_Bind"))
        return;
#endif
    glBindBuffer(target, buffer);
}

gX_I0 gX_RHI_Buffer_BindBase(gX_U32 target, gX_U32 index, gX_U32 buffer) {
    if (!gX_RHI_Debug_AssertThread("Buffer_BindBase")) return;
#ifndef GX_LEAN_RELEASE
    if (!gX_RHI_Buffer_TrackIndexedBind(target, index, buffer)) return;
#endif
    glBindBufferBase(target, index, buffer);
}

gX_I0 gX_RHI_Buffer_Data(gX_U32 target, gX_U32 size, const void *data, gX_U32 usage) {
    if (!gX_RHI_Debug_AssertThread("Buffer_Data")) return;
#ifndef GX_LEAN_RELEASE
    GLint bound = 0;
    GLenum bindingPname = gX_Buffer_BindingPname(target);
    if (gX_BufferDebug_Checks()) {
        if (bindingPname == 0) {
            gX_TraceLog(gX_LOG_WARNING,
                "RHI_VALIDATE: Buffer_Data target 0x%x is not a tracked "
                "target", target);
            return;
        }
        glGetIntegerv(bindingPname, &bound);
        if (bound == 0) {
            gX_TraceLog(gX_LOG_WARNING,
                "RHI_VALIDATE: Buffer_Data target 0x%x has no bound buffer",
                target);
            return;
        }
        if (!gX_Buffer_IsLive((gX_U32)bound,
                (const gX_I8 *)"Buffer_Data")) {
            return;
        }
    }
#endif
    glBufferData(target, (GLsizeiptr)size, data, (GLenum)usage);
#ifndef GX_LEAN_RELEASE
    if (gX_BufferDebug_Checks()) {
        GLint owner = 0;
        GLenum pname = gX_Buffer_BindingPname(target);
        if (pname) glGetIntegerv(pname, &owner);
        if (owner) gX_BufferOwner_UpdateSize((gX_U32)owner, size, usage);
    }
#endif
}

#ifndef GX_LEAN_RELEASE
static GLenum gX_Buffer_BindingPname(GLuint target)
{
    switch (target) {
        case GL_ARRAY_BUFFER: return GL_ARRAY_BUFFER_BINDING;
        case GL_ELEMENT_ARRAY_BUFFER: return GL_ELEMENT_ARRAY_BUFFER_BINDING;
        case GL_UNIFORM_BUFFER: return GL_UNIFORM_BUFFER_BINDING;
        case GL_SHADER_STORAGE_BUFFER: return GL_SHADER_STORAGE_BUFFER_BINDING;
        case GL_PIXEL_PACK_BUFFER: return GL_PIXEL_PACK_BUFFER_BINDING;
        case GL_PIXEL_UNPACK_BUFFER: return GL_PIXEL_UNPACK_BUFFER_BINDING;
        case GL_COPY_READ_BUFFER: return GL_COPY_READ_BUFFER_BINDING;
        case GL_COPY_WRITE_BUFFER: return GL_COPY_WRITE_BUFFER_BINDING;
        case GL_TRANSFORM_FEEDBACK_BUFFER:
            return GL_TRANSFORM_FEEDBACK_BUFFER_BINDING;
        default: return 0;
    }
}

static gX_I1 gX_Buffer_ValidateRange(GLuint target, gX_U32 offset,
    gX_U32 size, const gX_I8 *label)
{
    if (!g_rhiValidateEnabled || size == 0) return 1;
    GLenum bindingPname = gX_Buffer_BindingPname(target);
    GLint binding = 0;
    if (bindingPname == 0) return 1;
    glGetIntegerv(bindingPname, &binding);
    if (binding == 0) {
        gX_TraceLog(gX_LOG_WARNING,
            "RHI_VALIDATE: buffer %s has no bound target 0x%x",
            label ? label : "?", target);
        return g_rhiValidateStrict ? 0 : 1;
    }
    if (!gX_Buffer_IsLive((gX_U32)binding, label)) return 0;
    GLint capacity = 0;
    glGetBufferParameteriv(target, GL_BUFFER_SIZE, &capacity);
    if ((gX_U64)offset + (gX_U64)size > (gX_U64)capacity) {
        gX_TraceLog(gX_LOG_WARNING,
            "RHI_VALIDATE: buffer %s range %u+%u > %d (binding=%d)",
            label ? label : "?", offset, size, capacity, binding);
        return g_rhiValidateStrict ? 0 : 1;
    }
    return 1;
}
#endif

gX_I0 gX_RHI_Buffer_SubData(gX_U32 target, gX_U32 offset, gX_U32 size, const void *data) {
    if (!gX_RHI_Debug_AssertThread("Buffer_SubData")) return;
#ifndef GX_LEAN_RELEASE
    if (!gX_Buffer_ValidateRange(target, offset, size, "Buffer_SubData"))
        return;
#endif
    glBufferSubData(target, (GLintptr)offset, (GLsizeiptr)size, data);
}

gX_I0 gX_RHI_Buffer_Delete(gX_U32 buffer) {
    if (buffer == 0) return;
    if (!gX_RHI_Debug_AssertThread("Buffer_Delete")) return;
#ifndef GX_LEAN_RELEASE
    if (gX_BufferDebug_Checks()) {
        gX_Buffer_CheckCurrent(buffer);
        gX_BufferOwner_MarkDead(buffer);
    } else if (s_bufferOwners) {
        gX_BufferOwner_MarkDead(buffer);
    }
#endif
    glDeleteBuffers(1, &buffer);
}

gX_I0 gX_RHI_Attrib_Pointer(gX_U32 index, gX_I32 size, gX_U32 type, gX_I1 normalized, gX_I32 stride, const void *pointer) {
    glVertexAttribPointer((GLuint)index, (GLint)size, (GLenum)type, normalized ? GL_TRUE : GL_FALSE, (GLsizei)stride, pointer);
}

gX_I0 gX_RHI_Attrib_Enable(gX_U32 index) {
    glEnableVertexAttribArray((GLuint)index);
}

gX_I0 gX_RHI_Attrib_Disable(gX_U32 index) {
    glDisableVertexAttribArray((GLuint)index);
}
