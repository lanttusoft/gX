/*
 *   [gX: scripts/fixtures/rhi_fake_gl/fake_gl.c]
 *   gX — a game engine
 *
 *   Copyright (c) 2026 lanttu, opencode
 *
 *   SPDX-License-Identifier: GPL-3.0-or-later
 *   This file is part of gX. See LICENSE.
 */

//ai: GX-I171 — fake GL object/name model for the ownership fixture.
/* CPU fake GL backend for the RHI ownership/failure fixture. It models the
   small object/name surface rhi_tex.c and rhi_fbo.c touch, including name
   reuse, split FBO bindings, incomplete attachments and injected failures. */
#include <glad.h>

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "common/types.h"

#define FAKE_MAX_TEXTURES 512
#define FAKE_MAX_FBOS 256
#define FAKE_MAX_RBOS 128
#define FAKE_MAX_UNITS 32

typedef struct {
    int used;
    int target;
    int minFilter;
    int magFilter;
    int wrapS;
    int wrapT;
    int maxLevel;
    int immutable;
    int width;
    int height;
    int depth;
    int internalFormat;
    int samples;
} FakeTexture;

typedef struct {
    int used;
    int color;
    int depth;
    int colorLayer;
    int depthLayer;
    unsigned readBuffer;
    unsigned drawBuffer;
} FakeFbo;

typedef struct {
    int used;
    int width;
    int height;
    int internalFormat;
} FakeRbo;

static FakeTexture g_tex[FAKE_MAX_TEXTURES + 1];
static FakeFbo g_fbo[FAKE_MAX_FBOS + 1];
static FakeRbo g_rbo[FAKE_MAX_RBOS + 1];
static GLuint g_texUnit[FAKE_MAX_UNITS];
static GLuint g_renderbufferBinding;
static GLenum g_textureBinding[8];
static GLuint g_drawFbo;
static GLuint g_readFbo;
static GLenum g_error;
static GLint g_unpackAlign = 4;

int fake_gl_reuse_names;
int fake_gl_fail_gen_texture;
int fake_gl_fail_tex_storage;
int fake_gl_fail_tex_image;
int fake_gl_tex_image_level_mask;
int fake_gl_fail_gen_fbo;
int fake_gl_fail_gen_rbo;
int fake_gl_incomplete_fbo;
int fake_gl_delete_textures;
int fake_gl_delete_fbos;
int fake_gl_blit_count;
int fake_gl_last_blit_src;
int fake_gl_last_blit_dst;
int fake_gl_gen_texture_count;

static void set_error(GLenum error)
{
    if (g_error == GL_NO_ERROR) g_error = error;
}

static int target_slot(GLenum target)
{
    switch (target) {
        case GL_TEXTURE_2D: return 0;
        case GL_TEXTURE_3D: return 1;
        case GL_TEXTURE_2D_ARRAY: return 2;
        case GL_TEXTURE_CUBE_MAP: return 3;
        case GL_TEXTURE_2D_MULTISAMPLE: return 4;
        default: return -1;
    }
}

static int binding_pname(GLenum pname)
{
    switch (pname) {
        case GL_TEXTURE_BINDING_2D: return 0;
        case GL_TEXTURE_BINDING_3D: return 1;
        case GL_TEXTURE_BINDING_2D_ARRAY: return 2;
        case GL_TEXTURE_BINDING_CUBE_MAP: return 3;
        case GL_TEXTURE_BINDING_2D_MULTISAMPLE: return 4;
        default: return -1;
    }
}

static int range_target(GLenum target)
{
    if (target >= GL_TEXTURE_CUBE_MAP_POSITIVE_X
        && target <= GL_TEXTURE_CUBE_MAP_NEGATIVE_Z)
        return GL_TEXTURE_CUBE_MAP;
    return (int)target;
}

void fake_gl_reset(void)
{
    memset(g_tex, 0, sizeof(g_tex));
    memset(g_fbo, 0, sizeof(g_fbo));
    memset(g_rbo, 0, sizeof(g_rbo));
    memset(g_texUnit, 0, sizeof(g_texUnit));
    memset(g_textureBinding, 0, sizeof(g_textureBinding));
    g_drawFbo = 0;
    g_readFbo = 0;
    g_error = GL_NO_ERROR;
    g_unpackAlign = 4;
    fake_gl_reuse_names = 0;
    fake_gl_fail_gen_texture = 0;
    fake_gl_fail_tex_storage = 0;
    fake_gl_fail_tex_image = 0;
    fake_gl_tex_image_level_mask = 0;
    fake_gl_fail_gen_fbo = 0;
    fake_gl_fail_gen_rbo = 0;
    fake_gl_incomplete_fbo = 0;
    fake_gl_delete_textures = 0;
    fake_gl_delete_fbos = 0;
    fake_gl_blit_count = 0;
    fake_gl_last_blit_src = -1;
    fake_gl_last_blit_dst = -1;
    fake_gl_gen_texture_count = 0;
}

void glBindSampler(GLuint unit, GLuint sampler)
{
    (void)unit; (void)sampler;
}

void glGenSamplers(GLsizei n, GLuint *samplers)
{
    if (n != 1 || !samplers) { set_error(GL_INVALID_VALUE); return; }
    *samplers = 1;
}

void glDeleteSamplers(GLsizei n, const GLuint *samplers)
{
    (void)n; (void)samplers;
}

void glSamplerParameteri(GLuint sampler, GLenum pname, GLint param)
{
    (void)sampler; (void)pname; (void)param;
}

void glSamplerParameterf(GLuint sampler, GLenum pname, GLfloat param)
{
    (void)sampler; (void)pname; (void)param;
}

void glGenTextures(GLsizei n, GLuint *textures)
{
    if (n != 1 || !textures) { set_error(GL_INVALID_VALUE); return; }
    fake_gl_gen_texture_count++;
    if (fake_gl_fail_gen_texture) { *textures = 0; return; }
    for (int i = 1; i <= FAKE_MAX_TEXTURES; i++) {
        if (g_tex[i].used) continue;
        if (fake_gl_reuse_names && g_tex[i].internalFormat != 0) continue;
        memset(&g_tex[i], 0, sizeof(g_tex[i]));
        g_tex[i].used = 1;
        g_tex[i].target = 0;
        g_tex[i].minFilter = GL_NEAREST;
        g_tex[i].magFilter = GL_NEAREST;
        g_tex[i].wrapS = GL_REPEAT;
        g_tex[i].wrapT = GL_REPEAT;
        *textures = (GLuint)i;
        return;
    }
    *textures = 0;
}

void glDeleteTextures(GLsizei n, const GLuint *textures)
{
    if (n < 0 || !textures) return;
    for (GLsizei i = 0; i < n; i++) {
        GLuint id = textures[i];
        if (id == 0 || id > FAKE_MAX_TEXTURES) continue;
        if (g_tex[id].used) fake_gl_delete_textures++;
        memset(&g_tex[id], 0, sizeof(g_tex[id]));
        for (int u = 0; u < FAKE_MAX_UNITS; u++)
            if (g_texUnit[u] == id) g_texUnit[u] = 0;
        for (int b = 0; b < 8; b++)
            if (g_textureBinding[b] == id) g_textureBinding[b] = 0;
    }
}

void glBindTexture(GLenum target, GLuint texture)
{
    int slot = target_slot(target);
    if (slot < 0) { set_error(GL_INVALID_ENUM); return; }
    if (texture && texture <= FAKE_MAX_TEXTURES && g_tex[texture].used) {
        int want = g_tex[texture].target;
        int got = (int)target;
        if (target >= GL_TEXTURE_CUBE_MAP_POSITIVE_X
            && target <= GL_TEXTURE_CUBE_MAP_NEGATIVE_Z)
            got = GL_TEXTURE_CUBE_MAP;
        if (want == 0) g_tex[texture].target = got;
        else if (want != got) { set_error(GL_INVALID_OPERATION); return; }
    }
    g_textureBinding[slot] = texture;
}

void glActiveTexture(GLenum texture)
{
    (void)texture;
}

void glTexImage2D(GLenum target, GLint level, GLint internalformat,
    GLsizei width, GLsizei height, GLint border, GLenum format, GLenum type,
    const void *pixels)
{
    (void)format; (void)type; (void)pixels;
    if (fake_gl_fail_tex_storage || fake_gl_fail_tex_image) {
        set_error(GL_INVALID_OPERATION);
        return;
    }
    int slot = target_slot(range_target(target)) >= 0
        ? target_slot(range_target(target)) : target_slot(target);
    if (slot < 0 || border != 0) { set_error(GL_INVALID_ENUM); return; }
    GLuint id = g_textureBinding[slot];
    if (id == 0 || id > FAKE_MAX_TEXTURES) { set_error(GL_INVALID_OPERATION); return; }
    if (target == GL_TEXTURE_2D && level >= 0 && level < 32)
        fake_gl_tex_image_level_mask |= 1 << level;
    if (level == 0) {
        g_tex[id].width = width;
        g_tex[id].height = height;
        g_tex[id].internalFormat = internalformat;
    }
}

void glTexImage3D(GLenum target, GLint level, GLint internalformat,
    GLsizei width, GLsizei height, GLsizei depth, GLint border, GLenum format,
    GLenum type, const void *pixels)
{
    (void)format; (void)type; (void)pixels;
    if (fake_gl_fail_tex_storage) { set_error(GL_INVALID_OPERATION); return; }
    int slot = target_slot(target);
    if (slot < 0 || border != 0) { set_error(GL_INVALID_ENUM); return; }
    GLuint id = g_textureBinding[slot];
    if (id == 0 || id > FAKE_MAX_TEXTURES) { set_error(GL_INVALID_OPERATION); return; }
    if (level == 0) {
        g_tex[id].width = width;
        g_tex[id].height = height;
        g_tex[id].depth = depth;
        g_tex[id].internalFormat = internalformat;
    }
}

void glTexSubImage2D(GLenum target, GLint level, GLint xoffset, GLint yoffset,
    GLsizei width, GLsizei height, GLenum format, GLenum type,
    const void *pixels)
{
    (void)target; (void)level; (void)xoffset; (void)yoffset;
    (void)width; (void)height; (void)format; (void)type; (void)pixels;
}

void glCompressedTexImage2D(GLenum target, GLint level, GLenum internalformat,
    GLsizei width, GLsizei height, GLint border, GLsizei imageSize,
    const void *data)
{
    (void)level; (void)imageSize; (void)data;
    int slot = target_slot(target);
    if (slot < 0 || border != 0) { set_error(GL_INVALID_ENUM); return; }
    GLuint id = g_textureBinding[slot];
    if (id == 0 || id > FAKE_MAX_TEXTURES) { set_error(GL_INVALID_OPERATION); return; }
    g_tex[id].width = width;
    g_tex[id].height = height;
    g_tex[id].internalFormat = (int)internalformat;
}

void glTexStorage2D(GLenum target, GLsizei levels, GLenum internalformat,
    GLsizei width, GLsizei height)
{
    int slot = target_slot(target);
    if (slot < 0 || levels < 1) { set_error(GL_INVALID_ENUM); return; }
    if (fake_gl_fail_tex_storage) { set_error(GL_INVALID_OPERATION); return; }
    GLuint id = g_textureBinding[slot];
    if (id == 0 || id > FAKE_MAX_TEXTURES) { set_error(GL_INVALID_OPERATION); return; }
    g_tex[id].immutable = 1;
    g_tex[id].width = width;
    g_tex[id].height = height;
    g_tex[id].internalFormat = (int)internalformat;
}

void glTexStorage3D(GLenum target, GLsizei levels, GLenum internalformat,
    GLsizei width, GLsizei height, GLsizei depth)
{
    int slot = target_slot(target);
    if (slot < 0 || levels < 1) { set_error(GL_INVALID_ENUM); return; }
    if (fake_gl_fail_tex_storage) { set_error(GL_INVALID_OPERATION); return; }
    GLuint id = g_textureBinding[slot];
    if (id == 0 || id > FAKE_MAX_TEXTURES) { set_error(GL_INVALID_OPERATION); return; }
    g_tex[id].immutable = 1;
    g_tex[id].width = width;
    g_tex[id].height = height;
    g_tex[id].depth = depth;
    g_tex[id].internalFormat = (int)internalformat;
}

void glTexImage2DMultisample(GLenum target, GLsizei samples, GLenum internalformat,
    GLsizei width, GLsizei height, GLboolean fixedsamplelocations)
{
    (void)fixedsamplelocations;
    int slot = target_slot(target);
    if (slot < 0) { set_error(GL_INVALID_ENUM); return; }
    GLuint id = g_textureBinding[slot];
    if (id == 0 || id > FAKE_MAX_TEXTURES) { set_error(GL_INVALID_OPERATION); return; }
    g_tex[id].samples = samples;
    g_tex[id].width = width;
    g_tex[id].height = height;
    g_tex[id].internalFormat = (int)internalformat;
}

void glTexParameteri(GLenum target, GLenum pname, GLint param)
{
    int slot = target_slot(target);
    if (slot < 0) { set_error(GL_INVALID_ENUM); return; }
    GLuint id = g_textureBinding[slot];
    if (id == 0 || id > FAKE_MAX_TEXTURES) { set_error(GL_INVALID_OPERATION); return; }
    switch (pname) {
        case GL_TEXTURE_MIN_FILTER: g_tex[id].minFilter = param; break;
        case GL_TEXTURE_MAG_FILTER: g_tex[id].magFilter = param; break;
        case GL_TEXTURE_WRAP_S: g_tex[id].wrapS = param; break;
        case GL_TEXTURE_WRAP_T: g_tex[id].wrapT = param; break;
        case GL_TEXTURE_MAX_LEVEL: g_tex[id].maxLevel = param; break;
        default: break;
    }
}

void glTexParameterf(GLenum target, GLenum pname, GLfloat param)
{
    (void)param;
    if (target_slot(target) < 0) set_error(GL_INVALID_ENUM);
    (void)pname;
}

void glTexParameterfv(GLenum target, GLenum pname, const GLfloat *params)
{
    (void)params;
    if (target_slot(target) < 0) set_error(GL_INVALID_ENUM);
    (void)pname;
}

void glGetTexParameteriv(GLenum target, GLenum pname, GLint *params)
{
    int slot = target_slot(range_target(target)) >= 0
        ? target_slot(range_target(target)) : target_slot(target);
    if (slot < 0 || !params) { set_error(GL_INVALID_ENUM); return; }
    GLuint id = g_textureBinding[slot];
    if (id == 0 || id > FAKE_MAX_TEXTURES) { set_error(GL_INVALID_OPERATION); return; }
    switch (pname) {
        case GL_TEXTURE_MIN_FILTER: *params = g_tex[id].minFilter; break;
        case GL_TEXTURE_MAG_FILTER: *params = g_tex[id].magFilter; break;
        case GL_TEXTURE_WRAP_S: *params = g_tex[id].wrapS; break;
        case GL_TEXTURE_WRAP_T: *params = g_tex[id].wrapT; break;
        case GL_TEXTURE_MAX_LEVEL: *params = g_tex[id].maxLevel; break;
        case GL_TEXTURE_IMMUTABLE_FORMAT: *params = g_tex[id].immutable; break;
        default: *params = 0; break;
    }
}

void glGetTexParameterfv(GLenum target, GLenum pname, GLfloat *params)
{
    GLint value = 0;
    glGetTexParameteriv(target, pname, &value);
    if (params) *params = (GLfloat)value;
}

GLboolean glIsTexture(GLuint texture)
{
    if (texture == 0 || texture > FAKE_MAX_TEXTURES) return GL_FALSE;
    return g_tex[texture].used ? GL_TRUE : GL_FALSE;
}

void glGetTexLevelParameteriv(GLenum target, GLint level, GLenum pname,
    GLint *params)
{
    (void)level;
    int slot = target_slot(range_target(target)) >= 0
        ? target_slot(range_target(target)) : target_slot(target);
    if (slot < 0 || !params) { set_error(GL_INVALID_ENUM); return; }
    GLuint id = g_textureBinding[slot];
    if (id == 0 || id > FAKE_MAX_TEXTURES) { set_error(GL_INVALID_OPERATION); return; }
    switch (pname) {
        case GL_TEXTURE_INTERNAL_FORMAT: *params = g_tex[id].internalFormat; break;
        case GL_TEXTURE_WIDTH: *params = g_tex[id].width; break;
        case GL_TEXTURE_HEIGHT: *params = g_tex[id].height; break;
        case GL_TEXTURE_DEPTH: *params = g_tex[id].depth; break;
        case GL_TEXTURE_SAMPLES: *params = g_tex[id].samples; break;
        default: *params = 0; break;
    }
}

void glGenerateMipmap(GLenum target)
{
    if (target_slot(target) < 0) set_error(GL_INVALID_ENUM);
}

void glPixelStorei(GLenum pname, GLint param)
{
    if (pname == GL_UNPACK_ALIGNMENT) g_unpackAlign = param;
}

void glGetIntegerv(GLenum pname, GLint *data)
{
    if (!data) return;
    int slot = binding_pname(pname);
    if (slot >= 0) { *data = (GLint)g_textureBinding[slot]; return; }
    switch (pname) {
        case GL_UNPACK_ALIGNMENT: *data = g_unpackAlign; break;
        case GL_DRAW_FRAMEBUFFER_BINDING: *data = (GLint)g_drawFbo; break;
        case GL_READ_FRAMEBUFFER_BINDING: *data = (GLint)g_readFbo; break;
        default: *data = 0; break;
    }
}

GLenum glGetError(void)
{
    GLenum error = g_error;
    g_error = GL_NO_ERROR;
    return error;
}

void glObjectLabel(GLenum identifier, GLuint name, GLsizei length,
    const GLchar *label)
{
    (void)identifier; (void)name; (void)length; (void)label;
}

void glGenFramebuffers(GLsizei n, GLuint *framebuffers)
{
    if (n != 1 || !framebuffers) { set_error(GL_INVALID_VALUE); return; }
    if (fake_gl_fail_gen_fbo) { *framebuffers = 0; return; }
    for (int i = 1; i <= FAKE_MAX_FBOS; i++) {
        if (g_fbo[i].used) continue;
        memset(&g_fbo[i], 0, sizeof(g_fbo[i]));
        g_fbo[i].used = 1;
        g_fbo[i].readBuffer = GL_COLOR_ATTACHMENT0;
        g_fbo[i].drawBuffer = GL_COLOR_ATTACHMENT0;
        *framebuffers = (GLuint)i;
        return;
    }
    *framebuffers = 0;
}

void glDeleteFramebuffers(GLsizei n, const GLuint *framebuffers)
{
    if (n < 0 || !framebuffers) return;
    for (GLsizei i = 0; i < n; i++) {
        GLuint id = framebuffers[i];
        if (id == 0 || id > FAKE_MAX_FBOS) continue;
        if (g_fbo[id].used) fake_gl_delete_fbos++;
        memset(&g_fbo[id], 0, sizeof(g_fbo[id]));
        if (g_drawFbo == id) g_drawFbo = 0;
        if (g_readFbo == id) g_readFbo = 0;
    }
}

void glBindFramebuffer(GLenum target, GLuint framebuffer)
{
    if (target == GL_FRAMEBUFFER) {
        g_drawFbo = framebuffer;
        g_readFbo = framebuffer;
    } else if (target == GL_DRAW_FRAMEBUFFER) {
        g_drawFbo = framebuffer;
    } else if (target == GL_READ_FRAMEBUFFER) {
        g_readFbo = framebuffer;
    } else {
        set_error(GL_INVALID_ENUM);
    }
}

static void attach(GLenum attachment, GLuint texture, GLint layer)
{
    if (g_drawFbo == 0 || g_drawFbo > FAKE_MAX_FBOS
        || !g_fbo[g_drawFbo].used) {
        set_error(GL_INVALID_OPERATION);
        return;
    }
    if (attachment == GL_COLOR_ATTACHMENT0) {
        g_fbo[g_drawFbo].color = (int)texture;
        g_fbo[g_drawFbo].colorLayer = layer;
        g_fbo[g_drawFbo].drawBuffer = GL_COLOR_ATTACHMENT0;
        g_fbo[g_drawFbo].readBuffer = GL_COLOR_ATTACHMENT0;
    } else if (attachment == GL_DEPTH_ATTACHMENT) {
        g_fbo[g_drawFbo].depth = (int)texture;
        g_fbo[g_drawFbo].depthLayer = layer;
    } else if (attachment == GL_STENCIL_ATTACHMENT) {
        /* tracked as depth for the fixture's purposes */
    }
}

void glFramebufferTexture2D(GLenum target, GLenum attachment,
    GLenum textarget, GLuint texture, GLint level)
{
    (void)target;
    if (textarget != GL_TEXTURE_2D) set_error(GL_INVALID_ENUM);
    attach(attachment, texture, level);
}

void glFramebufferTexture(GLenum target, GLenum attachment, GLuint texture,
    GLint level)
{
    (void)target;
    attach(attachment, texture, level);
}

void glFramebufferTextureLayer(GLenum target, GLenum attachment,
    GLuint texture, GLint level, GLint layer)
{
    (void)target; (void)level;
    attach(attachment, texture, layer);
}

void glFramebufferRenderbuffer(GLenum target, GLenum attachment,
    GLenum renderbuffertarget, GLuint renderbuffer)
{
    (void)target; (void)renderbuffertarget;
    attach(attachment, renderbuffer, 0);
}

void glDrawBuffer(GLenum buf)
{
    if (g_drawFbo && g_drawFbo <= FAKE_MAX_FBOS)
        g_fbo[g_drawFbo].drawBuffer = buf;
}

void glDrawBuffers(GLsizei n, const GLenum *bufs)
{
    if (n < 0 || !bufs) return;
    if (g_drawFbo && g_drawFbo <= FAKE_MAX_FBOS)
        g_fbo[g_drawFbo].drawBuffer = n > 0 ? bufs[0] : GL_NONE;
}

void glReadBuffer(GLenum src)
{
    if (g_readFbo && g_readFbo <= FAKE_MAX_FBOS)
        g_fbo[g_readFbo].readBuffer = src;
}

GLenum glCheckFramebufferStatus(GLenum target)
{
    (void)target;
    if (fake_gl_incomplete_fbo) return GL_FRAMEBUFFER_INCOMPLETE_ATTACHMENT;
    if (g_drawFbo == 0) return GL_FRAMEBUFFER_COMPLETE;
    if (g_drawFbo > FAKE_MAX_FBOS || !g_fbo[g_drawFbo].used)
        return GL_FRAMEBUFFER_INCOMPLETE_MISSING_ATTACHMENT;
    return GL_FRAMEBUFFER_COMPLETE;
}

void glGetFramebufferAttachmentParameteriv(GLenum target, GLenum attachment,
    GLenum pname, GLint *params)
{
    (void)target; (void)pname;
    if (!params) return;
    if (g_drawFbo == 0 || g_drawFbo > FAKE_MAX_FBOS) { *params = 0; return; }
    if (attachment == GL_COLOR_ATTACHMENT0) *params = g_fbo[g_drawFbo].color;
    else if (attachment == GL_DEPTH_ATTACHMENT) *params = g_fbo[g_drawFbo].depth;
    else *params = 0;
}

void glGenRenderbuffers(GLsizei n, GLuint *renderbuffers)
{
    if (n != 1 || !renderbuffers) { set_error(GL_INVALID_VALUE); return; }
    if (fake_gl_fail_gen_rbo) { *renderbuffers = 0; return; }
    for (int i = 1; i <= FAKE_MAX_RBOS; i++) {
        if (g_rbo[i].used) continue;
        memset(&g_rbo[i], 0, sizeof(g_rbo[i]));
        g_rbo[i].used = 1;
        *renderbuffers = (GLuint)i;
        return;
    }
    *renderbuffers = 0;
}

void glDeleteRenderbuffers(GLsizei n, const GLuint *renderbuffers)
{
    if (n < 0 || !renderbuffers) return;
    for (GLsizei i = 0; i < n; i++) {
        GLuint id = renderbuffers[i];
        if (id > 0 && id <= FAKE_MAX_RBOS) memset(&g_rbo[id], 0, sizeof(g_rbo[id]));
    }
}

void glBindRenderbuffer(GLenum target, GLuint renderbuffer)
{
    (void)target;
    g_renderbufferBinding = renderbuffer;
}

void glRenderbufferStorage(GLenum target, GLenum internalformat,
    GLsizei width, GLsizei height)
{
    (void)target;
    GLuint id = g_renderbufferBinding;
    if (id == 0 || id > FAKE_MAX_RBOS || !g_rbo[id].used) {
        set_error(GL_INVALID_OPERATION);
        return;
    }
    g_rbo[id].width = width;
    g_rbo[id].height = height;
    g_rbo[id].internalFormat = internalformat;
}

void glGetRenderbufferParameteriv(GLenum target, GLenum pname, GLint *params)
{
    (void)target;
    if (!params) return;
    GLuint id = g_renderbufferBinding;
    if (id == 0 || id > FAKE_MAX_RBOS || !g_rbo[id].used) {
        set_error(GL_INVALID_OPERATION);
        return;
    }
    switch (pname) {
        case GL_RENDERBUFFER_WIDTH: *params = g_rbo[id].width; break;
        case GL_RENDERBUFFER_HEIGHT: *params = g_rbo[id].height; break;
        case GL_RENDERBUFFER_INTERNAL_FORMAT:
            *params = g_rbo[id].internalFormat; break;
        default: *params = 0; break;
    }
}

void glBlitFramebuffer(GLint srcX0, GLint srcY0, GLint srcX1, GLint srcY1,
    GLint dstX0, GLint dstY0, GLint dstX1, GLint dstY1, GLbitfield mask,
    GLenum filter)
{
    (void)srcX0; (void)srcY0; (void)srcX1; (void)srcY1;
    (void)dstX0; (void)dstY0; (void)dstX1; (void)dstY1;
    (void)mask; (void)filter;
    fake_gl_blit_count++;
    fake_gl_last_blit_src = (int)g_readFbo;
    fake_gl_last_blit_dst = (int)g_drawFbo;
    if (g_readFbo && g_readFbo <= FAKE_MAX_FBOS && !g_fbo[g_readFbo].used)
        set_error(GL_INVALID_OPERATION);
    if (g_drawFbo && g_drawFbo <= FAKE_MAX_FBOS && !g_fbo[g_drawFbo].used)
        set_error(GL_INVALID_OPERATION);
}

void glClearColor(GLfloat red, GLfloat green, GLfloat blue, GLfloat alpha)
{
    (void)red; (void)green; (void)blue; (void)alpha;
}

void glClearDepth(GLdouble depth)
{
    (void)depth;
}

void glClear(GLbitfield mask)
{
    (void)mask;
}

void glViewport(GLint x, GLint y, GLsizei width, GLsizei height)
{
    (void)x; (void)y; (void)width; (void)height;
}

/* The fake backend has no sampler/format state; rhi_tex.c only needs the
   cache-invalidation hooks linked. */
gX_I0 gX_RHI_Validate_SamplerDirty(void)
{
}

gX_I0 gX_RHI_Validate_SamplerUniformChanged(gX_I32 location, gX_I32 count)
{
    (void)location; (void)count;
}

gX_I0 gX_RHI_Validate_ProgramDeleted(gX_U32 program)
{
    (void)program;
}

gX_I1 gX_RHI_Debug_AssertThread(const gX_I8 *operation)
{
    (void)operation;
    return 1;
}
