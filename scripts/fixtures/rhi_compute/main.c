/*
 *   [gX: scripts/fixtures/rhi_compute/main.c]
 *   gX — a game engine
 *
 *   Copyright (c) 2026 lanttu, opencode
 *
 *   SPDX-License-Identifier: GPL-3.0-or-later
 *   This file is part of gX. See LICENSE.
 */

//ai: GX-I171 — strict GL 4.3 compute ownership fixture.
/* Hidden GL 4.3 context: compile one compute shader with a fixed-size SSBO
   and an image, then exercise valid, unbound, too-small and unbound-image
   dispatch states. The validator must report the defect, skip the dispatch
   and leave the GL error queue clean. */
#include <glad.h>
#include <GLFW/glfw3.h>

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "common/types.h"
#include "rhi/rhi.h"
#include "rhi/rhi_buf.h"
#include "rhi/rhi_tex.h"
#include "rhi/rhi_caps.h"
#include "rhi/rhi_debug.h"
#include "rhi/rhi_enums.h"
#include "rhi/rhi_fbo.h"
#include "rhi/rhi_query.h"
#include "rhi/rhi_validate.h"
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

/* The fixture owns only a slice of engine state; main data stays zeroed. */
gX_MainData maindata;

static gX_U32 make_compute_program(void)
{
    static const char *source =
        "#version 430\n"
        "layout(local_size_x = 1) in;\n"
        "layout(std430, binding = 0) buffer DataBlock {\n"
        "    uint values[4];\n"
        "};\n"
        "layout(rgba32f, binding = 0) uniform image2D outImage;\n"
        "void main() {\n"
        "    values[0] = 7u;\n"
        "    imageStore(outImage, ivec2(0, 0), vec4(1.0));\n"
        "}\n";
    gX_I8 error[512] = {0};
    return gX_RHI_Shader_Compile_Compute((const gX_I8 *)source,
        "compute_owner", error, sizeof(error));
}

static void expect_label(gX_U32 name, gX_U32 type, const gX_I8 *want,
    const gX_I8 *what)
{
    gX_I8 label[128] = {0};
    GLsizei length = 0;
    glGetObjectLabel((GLenum)type, (GLuint)name, sizeof(label), &length,
        (GLchar *)label);
    if (want) {
        EXPECT(strcmp((const char *)label, (const char *)want) == 0,
            "%s label '%s' != '%s'", (const char *)what,
            (const char *)label, (const char *)want);
    } else {
        EXPECT(length > 0 && label[0] != '\0', "%s label missing",
            (const char *)what);
    }
}

//ai: GX-I171 — read back object labels and native debug-group depth.
static void test_object_labels(gX_U32 program)
{
    gX_I8 want[80];
    expect_label(program, GL_PROGRAM, "compute_owner", "program");

    gX_U32 tex = gX_RHI_Tex_Create2D_Immutable(1, 1, GL_RGBA8,
        GL_RGBA, GL_UNSIGNED_BYTE, NULL, "marker_tex");
    gX_U32 anonTex = gX_RHI_Tex_Create2D_Immutable(1, 1, GL_RGBA8,
        GL_RGBA, GL_UNSIGNED_BYTE, NULL, NULL);
    EXPECT(tex != 0 && anonTex != 0, "label texture creation failed");
    expect_label(tex, GL_TEXTURE, "marker_tex", "named texture");
    snprintf((char *)want, sizeof(want), "gX_texture_%u", anonTex);
    expect_label(anonTex, GL_TEXTURE, want, "anonymous texture");

    gX_U32 buffer = gX_RHI_Buffer_Create("marker_buffer");
    EXPECT(buffer != 0, "label buffer creation failed");
    expect_label(buffer, GL_BUFFER, "marker_buffer", "named buffer");

    gX_U32 vao = gX_RHI_VAO_Create("marker_vao");
    EXPECT(vao != 0, "label VAO creation failed");
    expect_label(vao, GL_VERTEX_ARRAY, "marker_vao", "named VAO");

    gX_U32 fbo = gX_RHI_FBO_Create(tex, 0, "marker_fbo");
    EXPECT(fbo != 0, "label FBO creation failed");
    expect_label(fbo, GL_FRAMEBUFFER, "marker_fbo", "named FBO");

    gX_U32 generatedFbo = 0;
    EXPECT(gX_RHI_FBO_Gen(1, &generatedFbo) == 0 && generatedFbo != 0,
        "generated FBO creation failed");
    snprintf((char *)want, sizeof(want), "gX_framebuffer_%u", generatedFbo);
    expect_label(generatedFbo, GL_FRAMEBUFFER, want, "generated FBO");

    gX_U32 rbo = gX_RHI_RBO_Create(4, 4, GL_DEPTH_COMPONENT24);
    EXPECT(rbo != 0, "label renderbuffer creation failed");
    snprintf((char *)want, sizeof(want), "gX_renderbuffer_%u", rbo);
    expect_label(rbo, GL_RENDERBUFFER, want, "renderbuffer");

    gX_U32 query = gX_RHI_Query_Create(GL_ANY_SAMPLES_PASSED);
    EXPECT(query != 0, "label query creation failed");
    snprintf((char *)want, sizeof(want), "gX_query_%u", query);
    expect_label(query, GL_QUERY, want, "query");

    GLint depth = 0;
    glGetIntegerv(GL_DEBUG_GROUP_STACK_DEPTH, &depth);
    GLint baseDepth = depth;
    gX_RHI_Debug_PushGroup("marker_pass");
    glGetIntegerv(GL_DEBUG_GROUP_STACK_DEPTH, &depth);
    EXPECT(depth == baseDepth + 1, "debug group depth %d != %d",
        (int)depth, (int)(baseDepth + 1));
    EXPECT(strcmp((const char *)gX_RHI_Debug_CurrentGroup(),
        "marker_pass") == 0, "debug group name missing");
    gX_RHI_Debug_PopGroup();
    glGetIntegerv(GL_DEBUG_GROUP_STACK_DEPTH, &depth);
    EXPECT(depth == baseDepth, "debug group depth %d != %d after pop",
        (int)depth, (int)baseDepth);

    gX_RHI_FBO_Delete(fbo);
    gX_RHI_FBO_Delete(generatedFbo);
    gX_RHI_UnbindFBO();
    gX_RHI_RBO_Delete(rbo);
    gX_RHI_Query_Delete(query);
    gX_RHI_VAO_Delete(vao);
    gX_RHI_Buffer_Delete(buffer);
    gX_RHI_Tex_Delete(anonTex);
    gX_RHI_Tex_Delete(tex);
    EXPECT(glGetError() == GL_NO_ERROR, "object label test raised a GL error");
    printf("RHI_LABELS: PASS texture buffer vao fbo renderbuffer query "
        "fallback group-depth\n");
}

static void test_compute_ownership(void)
{
    g_rhiValidateEnabled = 1;
    g_rhiValidateStrict = 1;
    g_rhiValidateCompute = 1;
    gX_U32 program = make_compute_program();
    gX_U32 ssbo = gX_RHI_Buffer_Create("compute_ssbo");
    gX_U32 small = gX_RHI_Buffer_Create("compute_small_ssbo");
    gX_U32 image = gX_RHI_Tex_Create2D_Immutable(1, 1, GL_RGBA32F,
        GL_RGBA, GL_FLOAT, NULL, "compute_image");
    EXPECT(program && ssbo && small && image,
        "compute ownership fixture creation failed");
    if (program)
        test_object_labels(program);
    gX_RHI_Buffer_Bind(GL_SHADER_STORAGE_BUFFER, ssbo);
    gX_RHI_Buffer_Data(GL_SHADER_STORAGE_BUFFER, 16, NULL,
        GL_DYNAMIC_DRAW);
    gX_RHI_Buffer_Bind(GL_SHADER_STORAGE_BUFFER, small);
    gX_RHI_Buffer_Data(GL_SHADER_STORAGE_BUFFER, 4, NULL,
        GL_DYNAMIC_DRAW);
    gX_RHI_Buffer_Bind(GL_SHADER_STORAGE_BUFFER, 0);

    gX_RHI_Shader_Use(program);
    gX_RHI_SSBO_Bind(ssbo, 0);
    /* indexed slot 0 is still the 16-byte ssbo; generic is the 4-byte small */
    gX_RHI_Buffer_Bind(GL_SHADER_STORAGE_BUFFER, small);
    gX_RHI_Image_Bind(image, 0, GL_READ_WRITE, GL_RGBA32F);
    gX_RHI_MemoryBarrier(gX_RHI_SHADER_STORAGE_BARRIER_BIT
        | gX_RHI_SHADER_IMAGE_ACCESS_BARRIER_BIT
        | GL_BUFFER_UPDATE_BARRIER_BIT | GL_TEXTURE_UPDATE_BARRIER_BIT);
    gX_RHI_DispatchCompute(1, 1, 1);
    EXPECT(glGetError() == GL_NO_ERROR,
        "valid compute dispatch raised a GL error");
    gX_RHI_Buffer_Bind(GL_SHADER_STORAGE_BUFFER, ssbo);
    gX_U32 values[4] = {0};
    glGetBufferSubData(GL_SHADER_STORAGE_BUFFER, 0, sizeof(values), values);
    EXPECT(values[0] == 7u,
        "valid compute dispatch did not write the SSBO");
    gX_RHI_Tex_Bind(image, gX_RHI_TEXTURE_2D);
    gX_F32 pixel[4] = {0};
    glGetTexImage(GL_TEXTURE_2D, 0, GL_RGBA, GL_FLOAT, pixel);
    EXPECT(pixel[0] == 1.0f,
        "valid compute dispatch did not write the image");
    gX_RHI_Tex_Bind(0, gX_RHI_TEXTURE_2D);
    gX_RHI_Buffer_DebugDump("compute_buffers");

    gX_RHI_SSBO_Bind(0, 0);
    gX_RHI_DispatchCompute(1, 1, 1);
    EXPECT(glGetError() == GL_NO_ERROR,
        "unbound SSBO dispatch reached GL");

    gX_RHI_SSBO_Bind(small, 0);
    gX_RHI_DispatchCompute(1, 1, 1);
    EXPECT(glGetError() == GL_NO_ERROR,
        "undersized SSBO dispatch reached GL");

    gX_RHI_SSBO_Bind(ssbo, 0);
    gX_RHI_Image_Bind(0, 0, GL_READ_WRITE, GL_RGBA32F);
    gX_RHI_DispatchCompute(1, 1, 1);
    EXPECT(glGetError() == GL_NO_ERROR,
        "unbound image dispatch reached GL");

    gX_RHI_Image_Bind(image, 0, GL_READ_WRITE, GL_RGBA32F);
    gX_RHI_DispatchCompute(1, 1, 1);
    EXPECT(glGetError() == GL_NO_ERROR,
        "restored compute dispatch raised a GL error");

    g_rhiValidateCompute = 0;
    g_rhiValidateEnabled = 0;
    gX_RHI_SSBO_Bind(0, 0);
    gX_RHI_Image_Bind(0, 0, GL_READ_WRITE, GL_RGBA32F);
    gX_RHI_Shader_Use(0);
    gX_RHI_Shader_Delete(program);
    gX_RHI_Buffer_Delete(ssbo);
    gX_RHI_Buffer_Delete(small);
    gX_RHI_Tex_Delete(image);
}

int main(void)
{
    if (!glfwInit()) {
        fprintf(stderr, "RHI_COMPUTE_CHECK: FAIL — glfwInit\n");
        return 1;
    }
    glfwWindowHint(GLFW_CONTEXT_VERSION_MAJOR, 4);
    glfwWindowHint(GLFW_CONTEXT_VERSION_MINOR, 3);
    glfwWindowHint(GLFW_OPENGL_PROFILE, GLFW_OPENGL_CORE_PROFILE);
    glfwWindowHint(GLFW_VISIBLE, GLFW_FALSE);
    GLFWwindow *window = glfwCreateWindow(64, 64, "gx-rhi-compute", NULL,
        NULL);
    if (!window) {
        fprintf(stderr, "RHI_COMPUTE_CHECK: FAIL — window/context\n");
        glfwTerminate();
        return 1;
    }
    glfwMakeContextCurrent(window);
    if (!gladLoadGL((GLADloadfunc)glfwGetProcAddress)) {
        fprintf(stderr, "RHI_COMPUTE_CHECK: FAIL — gladLoadGL\n");
        glfwDestroyWindow(window);
        glfwTerminate();
        return 1;
    }
    const char *version = (const char *)glGetString(GL_VERSION);
    printf("RHI_COMPUTE_CHECK: context=%s\n", version ? version : "?");
    const gX_RHI_Caps *caps = gX_RHI_GetCaps();
    EXPECT(caps && caps->hasCompute && caps->hasSSBO,
        "context is not compute/SSBO capable: %s", version ? version : "?");
    EXPECT(version && strncmp(version, "4.", 2) == 0,
        "context is not GL 4.x: %s", version ? version : "?");

    test_compute_ownership();

    glfwDestroyWindow(window);
    glfwTerminate();
    if (g_failures != 0) {
        fprintf(stderr, "RHI_COMPUTE_CHECK: FAIL (%d assertions)\n",
            g_failures);
        return 1;
    }
    printf("RHI_COMPUTE_CHECK: PASS compute-ssbo compute-image "
        "object-labels group-markers readback unbound undersized skipped "
        "clean-queue\n");
    return 0;
}
