/*
 *   [gX: scripts/fixtures/rhi_gles/main.c]
 *   gX — a game engine
 *
 *   Copyright (c) 2026 lanttu, opencode
 *
 *   SPDX-License-Identifier: GPL-3.0-or-later
 *   This file is part of gX. See LICENSE.
 */

//ai: GX-I171 P0 — headless ES 3.2 loader/context witness. EGL surfaceless
//    plus Mesa software; never creates a window or touches the host desktop.
#include <glad/gles2.h>
#include <EGL/egl.h>
#include <EGL/eglext.h>

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "common/types.h"
#include "common/shader_compiler.h"
#include "rhi/rhi.h"
#include "rhi/rhi_buf.h"
#include "rhi/rhi_caps.h"
#include "rhi/rhi_enums.h"
#include "rhi/rhi_fbo.h"
#include "rhi/rhi_state.h"
#include "rhi/rhi_tex.h"
#include "main.h"

static int g_failures;

#define EXPECT(cond, ...) do { \
    if (!(cond)) { \
        fprintf(stderr, "FAIL %s:%d: ", __FILE__, __LINE__); \
        fprintf(stderr, __VA_ARGS__); \
        fprintf(stderr, "\n"); \
        g_failures++; \
    } \
} while (0)

gX_MainData maindata;

static EGLDisplay make_display(void)
{
    PFNEGLGETPLATFORMDISPLAYEXTPROC getPlatform =
        (PFNEGLGETPLATFORMDISPLAYEXTPROC)eglGetProcAddress(
            "eglGetPlatformDisplayEXT");
#ifndef EGL_PLATFORM_SURFACELESS_MESA
#define EGL_PLATFORM_SURFACELESS_MESA 0x31DD
#endif
    if (!getPlatform)
        return EGL_NO_DISPLAY;
    return getPlatform(EGL_PLATFORM_SURFACELESS_MESA,
        EGL_DEFAULT_DISPLAY, NULL);
}

static gX_I1 test_es_preprocess(void)
{
    gX_Shader_Compiler_SetESMode(1);
    gX_U64 vertLen = 0, fragLen = 0;
    gX_I8 *vert = gX_Shader_Compiler_Preprocess(
        (const gX_I8 *)"resources/shader/gfx_velocity.vert", NULL, &vertLen);
    gX_I8 *frag = gX_Shader_Compiler_Preprocess(
        (const gX_I8 *)"resources/shader/gfx_velocity.frag", NULL, &fragLen);
    EXPECT(vert && frag, "velocity ES preprocessing failed");
    if (vert) {
        EXPECT(strstr((const char *)vert, "#define GX_GLSL_ES 1") != NULL,
            "ES preprocess did not define GX_GLSL_ES");
        EXPECT(strstr((const char *)vert, "layout(location = 0) uniform") == NULL,
            "ES preprocess left a desktop uniform location");
        EXPECT(strstr((const char *)vert, "GX_UNIFORM_LOC(0)") != NULL,
            "ES preprocess did not retain the location macro");
    }
    if (vert && frag) {
        gX_I8 error[1024] = {0};
        gX_U32 program = gX_RHI_Shader_Compile(vert, NULL, frag,
            "gles_velocity_preprocess", error, sizeof(error));
        EXPECT(program != 0, "preprocessed velocity shader failed: %s", error);
        if (program) gX_RHI_Shader_Delete(program);
    }
    if (vert) gX_Shader_Compiler_FreeSource(vert);
    if (frag) gX_Shader_Compiler_FreeSource(frag);
    return g_failures == 0;
}

static gX_I1 test_rhi(const gX_RHI_Caps *caps)
{
    static const gX_F32 vertices[] = {
        -1.0f, -1.0f, 1.0f, -1.0f, 0.0f, 1.0f
    };
    static const gX_I8 *vertexSource =
        "#version 300 es\n"
        "precision highp float;\n"
        "layout(location = 0) in vec2 aPos;\n"
        "void main() { gl_Position = vec4(aPos, 0.0, 1.0); }\n";
    static const gX_I8 *fragmentSource =
        "#version 300 es\n"
        "precision highp float;\n"
        "out vec4 color;\n"
        "void main() { color = vec4(1.0, 0.0, 0.0, 1.0); }\n";

    gX_U32 texture = gX_RHI_Tex_Create2D_Immutable(4, 4, GL_RGBA8,
        GL_RGBA, GL_UNSIGNED_BYTE, NULL, "gles_texture");
    EXPECT(texture != 0, "texture creation failed");
    gX_RHI_FBO fbo = gX_RHI_FBO_Create(texture, 0, "gles_fbo");
    EXPECT(fbo != 0, "FBO creation failed");
    if (fbo != 0) {
        gX_RHI_UnbindFBO();
        gX_RHI_BindFBO(fbo);
        GLint draw = 0, read = 0, objectType = 0, objectName = 0;
        glGetIntegerv(GL_DRAW_FRAMEBUFFER_BINDING, &draw);
        glGetIntegerv(GL_READ_FRAMEBUFFER_BINDING, &read);
        glGetFramebufferAttachmentParameteriv(GL_FRAMEBUFFER,
            GL_COLOR_ATTACHMENT0, GL_FRAMEBUFFER_ATTACHMENT_OBJECT_TYPE,
            &objectType);
        glGetFramebufferAttachmentParameteriv(GL_FRAMEBUFFER,
            GL_COLOR_ATTACHMENT0, GL_FRAMEBUFFER_ATTACHMENT_OBJECT_NAME,
            &objectName);
        EXPECT(draw == (GLint)fbo && read == (GLint)fbo,
            "FBO bind did not reach draw/read bindings");
        EXPECT(objectType == GL_TEXTURE && objectName == (GLint)texture,
            "FBO color attachment is not the test texture");
        EXPECT(glCheckFramebufferStatus(GL_FRAMEBUFFER)
            == GL_FRAMEBUFFER_COMPLETE, "FBO is incomplete");
    }
    gX_U32 vao = gX_RHI_VAO_Create("gles_vao");
    gX_U32 vbo = gX_RHI_Buffer_Create("gles_vbo");
    EXPECT(vao != 0 && vbo != 0, "VAO/VBO creation failed");
    gX_RHI_VAO_Bind(vao);
    gX_RHI_Buffer_Bind(gX_RHI_ARRAY_BUFFER, vbo);
    gX_RHI_Buffer_Data(gX_RHI_ARRAY_BUFFER, sizeof(vertices), vertices,
        gX_RHI_STATIC_DRAW);
    gX_RHI_Attrib_Pointer(0, 2, gX_RHI_FLOAT, 0, 2 * sizeof(gX_F32), NULL);
    gX_RHI_Attrib_Enable(0);

    gX_I8 error[1024] = {0};
    gX_U32 program = gX_RHI_Shader_Compile(vertexSource, NULL,
        fragmentSource, "gles_draw", error, sizeof(error));
    EXPECT(program != 0, "shader compile failed: %s", error);
    if (program != 0 && fbo != 0) {
        gX_RHI_BindFBO(fbo);
        gX_RHI_Viewport(0, 0, 4, 4);
        gX_RHI_ClearColor(0.0f, 0.0f, 0.0f, 1.0f);
        gX_RHI_Clear(gX_RHI_COLOR_BUFFER_BIT);
        gX_RHI_Shader_Use(program);
        gX_RHI_DrawArrays(gX_RHI_TRIANGLES, 0, 3);
        gX_U8 pixel[4] = {0};
        gX_RHI_ReadPixels(0, 0, 1, 1, gX_RHI_RGBA,
            gX_RHI_UNSIGNED_BYTE, pixel);
        EXPECT(pixel[0] > 200 && pixel[1] < 50 && pixel[2] < 50,
            "readback %u/%u/%u does not match the ES draw",
            pixel[0], pixel[1], pixel[2]);
        gX_RHI_Shader_Use(0);
    }
    EXPECT(glGetError() == GL_NO_ERROR, "ES draw left a GL error");
    if (program) gX_RHI_Shader_Delete(program);
    gX_RHI_UnbindFBO();
    gX_RHI_Buffer_Delete(vbo);
    gX_RHI_VAO_Delete(vao);
    gX_RHI_FBO_Delete(fbo);
    gX_RHI_Tex_Delete(texture);
    (void)caps;
    return g_failures == 0;
}

int main(void)
{
    if (access("/dev/dri", F_OK) == 0
        || access("/tmp/.X11-unix", F_OK) == 0
        || getenv("DISPLAY") || getenv("WAYLAND_DISPLAY")) {
        fprintf(stderr,
            "RHI_GLES_CHECK: FAIL — host DRM/display is visible; run inside bwrap\n");
        return 1;
    }
    EGLDisplay display = make_display();
    EGLint major = 0, minor = 0;
    if (display == EGL_NO_DISPLAY || !eglInitialize(display, &major, &minor)) {
        fprintf(stderr, "RHI_GLES_CHECK: FAIL — EGL surfaceless init\n");
        return 1;
    }
    if (!eglBindAPI(EGL_OPENGL_ES_API)) {
        fprintf(stderr, "RHI_GLES_CHECK: FAIL — EGL ES API bind\n");
        eglTerminate(display);
        return 1;
    }
    const EGLint configAttrs[] = {
        EGL_SURFACE_TYPE, EGL_PBUFFER_BIT,
        EGL_RENDERABLE_TYPE, EGL_OPENGL_ES3_BIT,
        EGL_RED_SIZE, 8, EGL_GREEN_SIZE, 8, EGL_BLUE_SIZE, 8,
        EGL_ALPHA_SIZE, 8, EGL_NONE
    };
    EGLConfig config = NULL;
    EGLint configCount = 0;
    if (!eglChooseConfig(display, configAttrs, &config, 1, &configCount)
        || configCount == 0) {
        fprintf(stderr, "RHI_GLES_CHECK: FAIL — EGL ES3 config\n");
        eglTerminate(display);
        return 1;
    }
    const EGLint pbufferAttrs[] = {
        EGL_WIDTH, 64, EGL_HEIGHT, 64, EGL_NONE
    };
    EGLSurface surface = eglCreatePbufferSurface(display, config,
        pbufferAttrs);
    const EGLint contextAttrs[] = {
        EGL_CONTEXT_CLIENT_VERSION, 3, EGL_NONE
    };
    EGLContext context = eglCreateContext(display, config, EGL_NO_CONTEXT,
        contextAttrs);
    if (surface == EGL_NO_SURFACE || context == EGL_NO_CONTEXT
        || !eglMakeCurrent(display, surface, surface, context)) {
        fprintf(stderr, "RHI_GLES_CHECK: FAIL — EGL ES3 context\n");
        if (context != EGL_NO_CONTEXT) eglDestroyContext(display, context);
        if (surface != EGL_NO_SURFACE) eglDestroySurface(display, surface);
        eglTerminate(display);
        return 1;
    }
    if (!gladLoadGLES2((GLADloadfunc)eglGetProcAddress)) {
        fprintf(stderr, "RHI_GLES_CHECK: FAIL — glad GLES loader\n");
        return 1;
    }
    const char *version = (const char *)glGetString(GL_VERSION);
    const char *renderer = (const char *)glGetString(GL_RENDERER);
    printf("RHI_GLES_CHECK: context=%s\n", version ? version : "?");
    printf("RHI_GLES_CHECK: renderer=%s\n", renderer ? renderer : "?");
    if (!version || strstr(version, "OpenGL ES 3.2") == NULL) {
        fprintf(stderr, "RHI_GLES_CHECK: FAIL — ES 3.2 context required\n");
        return 1;
    }
    if (!renderer || (strstr(renderer, "llvmpipe") == NULL
            && strstr(renderer, "softpipe") == NULL
            && strstr(renderer, "swrast") == NULL
            && strstr(renderer, "SwiftShader") == NULL)) {
        fprintf(stderr, "RHI_GLES_CHECK: FAIL — software renderer required\n");
        return 1;
    }
    const gX_RHI_Caps *caps = gX_RHI_GetCaps();
    EXPECT(caps && caps->isGLES, "RHI caps did not report GLES");
    EXPECT(caps && caps->glMajor == 3 && caps->glMinor >= 2,
        "RHI caps did not report ES 3.2");
    test_es_preprocess();
    test_rhi(caps);
    eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    eglDestroyContext(display, context);
    eglDestroySurface(display, surface);
    eglTerminate(display);
    if (g_failures != 0) {
        fprintf(stderr, "RHI_GLES_CHECK: FAIL (%d assertions)\n",
            g_failures);
        return 1;
    }
    printf("RHI_GLES_CHECK: PASS context=ES3.2 loader=glad-gles32 "
        "renderer=software texture-fbo-shader-readback\n");
    return 0;
}
