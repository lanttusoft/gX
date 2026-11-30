/**********************************************************************************************
*
*   [gX: src/rhi/rhi_debug.c]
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


//opencode: RHI Debug — GL_KHR_debug implementations.
#include "rhi_debug.h"
#include "rhi_caps.h"
#include "rhi_gl.h"
#include "rhi_event_log.h"
#include "rhi_fbo.h"
#include "rhi_state.h"
#include "../common/log.h"
#include "../common/threading.h"
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#if defined(__linux__)
#include <execinfo.h>
#include <unistd.h>
#endif

//opencode: v0.3.8 — storm control. The planar reflection pass emits
//   ~14 GL_INVALID_OPERATION per frame from raylib's loc-based uniform
//   path (known + harmless, vision-verified; root call never isolated —
//   see gameX summary 2026-08-05). Per-frame floods filled logs and
//   stalled frame-count captures, so identical (type,id,message) repeats
//   are printed once, then counted with a periodic summary line.
#define GX_GL_DEBUG_DEDUP_SLOTS 16
#define GX_GL_DEBUG_SUMMARY_EVERY 500
//ai: GX-I171 — shadow debug-group stack so GL_DEBUG lines carry the pass
//    even on the raylib GL 3.3 path where glPushDebugGroup is unavailable.
#define GX_RHI_DEBUG_GROUP_MAX 8
#define GX_RHI_DEBUG_GROUP_NAME 64
static gX_I8 s_debugGroups[GX_RHI_DEBUG_GROUP_MAX][GX_RHI_DEBUG_GROUP_NAME];
static gX_U32 s_debugGroupDepth = 0;

//ai: GX-I171 — opt-in call-scope trace joined to the event ring.
#ifndef GX_LEAN_RELEASE
#define GX_RHI_DEBUG_CALL_LABEL 32
#define GX_RHI_DEBUG_TRACE_EVENTS 8
typedef struct {
    gX_I8 label[GX_RHI_DEBUG_CALL_LABEL];
    gX_U32 a, b, c;
    gX_I1 valid;
} gX_RHI_DebugCallScope;
gX_I1 g_rhiCallTraceEnabled = 0;
static gX_RHI_DebugCallScope s_activeCall;
static gX_I1 s_traceLatched = 0;

static gX_I1 s_budgetEnabled = 0;
static gX_U64 s_budgetFrame = 0;
static gX_U32 s_budgetErrors, s_budgetWarnings;
static gX_U32 s_budgetPending, s_budgetRejects;
static gX_U32 s_budgetPassErrors, s_budgetPassWarnings;
static gX_U32 s_budgetPassPending, s_budgetPassRejects;
static gX_U32 s_budgetStartErrors, s_budgetStartWarnings;
static gX_U32 s_budgetStartPending, s_budgetStartRejects;
static gX_U32 s_budgetPassDepth = 0;
static gX_U64 s_debugFrame = 0;

static gX_RHI_DebugMessage *s_messages = NULL;
static gX_U32 s_messageCap = 0;
static gX_U32 s_messageCount = 0;
static gX_U32 s_messageHead = 0;
static gX_U32 s_messageSeq = 0;
#endif
typedef struct GX_GlDebugDedupEntry {
    gX_U32 source;
    gX_U32 type;
    gX_U32 id;
    gX_U32 groupHash;
    gX_U32 count;
    gX_I8  msg[192];
} GX_GlDebugDedupEntry;
static GX_GlDebugDedupEntry s_glDedup[GX_GL_DEBUG_DEDUP_SLOTS];
static gX_U32 s_glDedupUsed = 0;

// ─── Error-hint table ───
//opencode: error hints - every entry is hard-won hunt knowledge. a/b are
//   substrings (b optional); first full match wins. Hints stay one line:
//   they ride log lines. Extend here AND in docs/error_hints.md.
typedef struct GX_HintEntry {
    const gX_I8 *a;
    const gX_I8 *b;
    const gX_I8 *hint;
} GX_HintEntry;
static const GX_HintEntry s_hints[] = {
    // GL framebuffer / feedback
    {"feedback loop", NULL, "HINT: texture sampled while attached to DRAW FBO - unbind the unit (planar unit 19?) or blit instead"},
    {"incomplete", "framebuffer", "HINT: incomplete FBO - attachments missing/mismatched (depth-exclusive rule; layered vs 2D; equal sizes)"},
    {"INCOMPLETE", NULL, "HINT: incomplete FBO - attachments missing/mismatched (depth-exclusive rule; layered vs 2D; equal sizes)"},
    // GL state / uniforms
    {"location", "-1", "HINT: invalid uniform location - hook-gated CacheLocs or optimized-out uniform (SetValues need rlEnableShader first)"},
    {"no program", NULL, "HINT: no current program - shader failed to load (NULL vertex path?) or BeginShader skipped"},
    {"program=0", NULL, "HINT: no current program - draw will be silently skipped; check shader load + BeginShader"},
    {"not a valid GL program", NULL, "HINT: deleted program still bound - check shader hot-reload swap order"},
    {"out of memory", NULL, "HINT: GPU OOM - check nvidia-smi; 110x 12MB guest loads share nothing, batch/instance instead"},
    {"viewport", NULL, "HINT: viewport vs FBO mismatch - BeginTexture missed after an RT resize?"},
    {"degenerate", NULL, "HINT: degenerate viewport - window minimized or RT sized 0?"},
    {"deleted", "texture", "HINT: use-after-delete on a unit - EvictUnits missed it?"},
    {"invalid tex", NULL, "HINT: use-after-delete on a unit - EvictUnits missed it?"},
    {"attrib", NULL, "HINT: VAO/attrib mismatch - depth shader must declare all 6 standard attributes (raylib 6.0 layout)"},
    {"nan", NULL, "HINT: NaN in pipeline - InjectNaN test left on? degenerate matrix (zero scale)?"},
    {"NaN", NULL, "HINT: NaN in pipeline - InjectNaN test left on? degenerate matrix (zero scale)?"},
    {"pending GL error", NULL, "HINT: earlier call left an error - bisect with GX_VALIDATE=1 draw labels (last label = nearest)"},
#ifndef GX_LEAN_RELEASE
    {"RHI_VALIDATE: sampler", NULL, "HINT: sampler target/format mismatch - bind the matching target (2D/cube/array) and an integer texture for isampler/usampler"},
    {"buffer use-after-delete", NULL, "HINT: a live binding or GL call still references a deleted buffer - unbind before delete or fix the recycler order"},
    {"RHI_VALIDATE: compute", NULL, "HINT: bind every active SSBO/image before dispatch; check binding index, buffer size and image unit"},
#endif
    // GLSL compile/link (RHI_SHADER lines; errors follow #line directives)
    {"undeclared identifier", NULL, "HINT: hot-reload #include search path? hook-gated uniform? vs/fs varying name mismatch?"},
    {"undefined variable", NULL, "HINT: hot-reload #include search path? hook-gated uniform? vs/fs varying name mismatch? (NVIDIA C1503 wording)"},
    {"no matching overloaded function", "texture", "HINT: sampler/texture kind mismatch (2D vs 2DArray vs shadow sampler)"},
    {"syntax error", NULL, "HINT: dump preprocessed source: GX_DUMP_SHADER=<substr> writes /tmp/gxshader_<name>.frag"},
    {"varyings", NULL, "HINT: vs-out vs fs-in varying mismatch (names AND types must match)"},
    {"link error", NULL, "HINT: linker - mismatched varyings or missing main(); dump with GX_DUMP_SHADER"},
    {"'main'", NULL, "HINT: missing main()? emptied TEMP region or bad revert?"},
    // shader file loading
    {"cannot open", NULL, "HINT: shader search path - check resources/shader + GX search dirs (falls back to direct load)"},
    {"preprocessing failed", NULL, "HINT: #include chain broken - check angle-bracket paths + search dirs (falls back to direct load)"},
};

//opencode: error-hint matcher - first entry whose substrings all occur wins.
const gX_I8 *gX_RHI_Hint_For(const gX_I8 *message)
{
    if (!message || !message[0]) return NULL;
    for (gX_U32 i = 0; i < sizeof(s_hints) / sizeof(s_hints[0]); i++) {
        if (strstr(message, s_hints[i].a) == NULL) continue;
        if (s_hints[i].b && strstr(message, s_hints[i].b) == NULL) continue;
        return s_hints[i].hint;
    }
    return NULL;
}

static gX_U32 gX_Debug_GroupHash(const gX_I8 *group)
{
    gX_U32 hash = 2166136261u;
    if (!group) return hash;
    for (const gX_I8 *p = group; *p; p++) {
        hash ^= (gX_U8)*p;
        hash *= 16777619u;
    }
    return hash;
}

// ─── GL debug message callback (static, routed to log system) ───
static void GX_DebugCallback(GLenum source, GLenum type, GLuint id,
    GLenum severity, GLsizei length, const GLchar *message, const void *userParam)
{
    (void)length;
    (void)userParam;

    const gX_I8 *group = gX_RHI_Debug_CurrentGroup();
    gX_U32 groupHash = gX_Debug_GroupHash(group);
    gX_RHI_Debug_BudgetObserveError((gX_U32)type, (gX_U32)severity);
    gX_RHI_Debug_MessageRecord((gX_U32)source, (gX_U32)type, id,
        (gX_U32)severity, (const gX_I8 *)message);
#ifndef GX_LEAN_RELEASE
    if (type == GL_DEBUG_TYPE_ERROR || severity == GL_DEBUG_SEVERITY_HIGH)
        gX_RHI_Debug_TraceFirst("gl_debug", id, (const gX_I8 *)message);
#endif

    //opencode: dedupe — identical (source,type,id,group,message) repeats are suppressed
    //   and counted; a summary line fires every 500 suppressed repeats so
    //   steady storms stay visible without flooding the log
    if (message && message[0]) {
        gX_U32 si = 0;
        for (; si < s_glDedupUsed; si++) {
            if (s_glDedup[si].source == (gX_U32)source
                && s_glDedup[si].type == (gX_U32)type
                && s_glDedup[si].id == (gX_U32)id
                && s_glDedup[si].groupHash == groupHash
                && strncmp(s_glDedup[si].msg, message,
                    sizeof(s_glDedup[si].msg) - 1) == 0) {
                break;
            }
        }
        if (si < s_glDedupUsed) {
            s_glDedup[si].count++;
            if (s_glDedup[si].count % GX_GL_DEBUG_SUMMARY_EVERY == 0) {
                gX_TraceLog(gX_LOG_WARNING,
                    "GL_DEBUG: suppressed %u repeats of id=%u (%s)",
                    s_glDedup[si].count, s_glDedup[si].id, s_glDedup[si].msg);
            }
            return;
        }
        if (s_glDedupUsed < GX_GL_DEBUG_DEDUP_SLOTS) {
            gX_U32 slot = s_glDedupUsed++;
            s_glDedup[slot].source = (gX_U32)source;
            s_glDedup[slot].type = (gX_U32)type;
            s_glDedup[slot].id = (gX_U32)id;
            s_glDedup[slot].groupHash = groupHash;
            s_glDedup[slot].count = 0;
            snprintf(s_glDedup[slot].msg, sizeof(s_glDedup[slot].msg), "%s", message);
        }
    }

    //ai: opt-in call stack for a GL error whose call site is not obvious.
    if (message && strstr(message, "GL_INVALID_OPERATION")
        && getenv("GX_GL_BACKTRACE")) {
#if defined(__linux__)
        void *frames[32];
        gX_I32 count = (gX_I32)backtrace(frames, 32);
        backtrace_symbols_fd(frames, count, STDERR_FILENO);
#endif
    }

    gX_I32 logLevel = gX_LOG_INFO;
    if (type == GL_DEBUG_TYPE_ERROR ||
        type == GL_DEBUG_TYPE_UNDEFINED_BEHAVIOR) {
        logLevel = gX_LOG_ERROR;
    } else if (severity == GL_DEBUG_SEVERITY_HIGH) {
        logLevel = gX_LOG_WARNING;
    } else if (severity == GL_DEBUG_SEVERITY_MEDIUM) {
        logLevel = gX_LOG_INFO;
    } else {
        logLevel = gX_LOG_DEBUG;
    }
    const gX_I8 *sevName = "UNKNOWN";
    switch (severity) {
        case GL_DEBUG_SEVERITY_HIGH:          sevName = "HIGH"; break;
        case GL_DEBUG_SEVERITY_MEDIUM:        sevName = "MEDIUM"; break;
        case GL_DEBUG_SEVERITY_LOW:           sevName = "LOW"; break;
        case GL_DEBUG_SEVERITY_NOTIFICATION:  sevName = "NOTIF"; break;
    }

    gX_TraceLog(logLevel, "GL_DEBUG [%s] src=0x%x id=%u %s | group=%s",
        sevName, source, id, message ? message : "",
        group[0] ? group : "-");
    //opencode: error hints - errors and high warnings carry their recipe.
    if ((logLevel == gX_LOG_ERROR || logLevel == gX_LOG_WARNING) && message && message[0]) {
        const gX_I8 *hint = gX_RHI_Hint_For((const gX_I8 *)message);
        if (hint) gX_TraceLog(logLevel, "GL_DEBUG id=%u %s", id, hint);
    }
}

#ifndef GX_LEAN_RELEASE
// [ai: GX-I185 read-only GL diagnostics; context-ready guard.]
static gX_I1 s_rhiContextReady = 0;

gX_I0 gX_RHI_Debug_DumpCaps(const gX_I8 *label)
{
    if (!gX_RHI_Debug_ContextReady()) {
        gX_TraceLog(gX_LOG_WARNING,
            "RHI_CAPS label=%s skipped: GL context not ready or not owner",
            label ? label : "?");
        return;
    }
    const gX_RHI_Caps *caps = gX_RHI_GetCaps();
    if (!caps) return;
    const gX_I8 *renderer = (const gX_I8 *)glGetString(GL_RENDERER);
    const gX_I8 *vendor = (const gX_I8 *)glGetString(GL_VENDOR);
    const gX_I8 *version = (const gX_I8 *)glGetString(GL_VERSION);
    const gX_I8 *glsl = (const gX_I8 *)glGetString(GL_SHADING_LANGUAGE_VERSION);
    GLint textureUnits = 0, combinedUnits = 0, vertexTextureUnits = 0;
    GLint maxTexture = 0, maxCube = 0, maxRenderbuffer = 0;
    GLint viewport[2] = {0, 0}, drawBuffers = 0, maxSamples = 0;
    glGetIntegerv(GL_MAX_TEXTURE_IMAGE_UNITS, &textureUnits);
    glGetIntegerv(GL_MAX_COMBINED_TEXTURE_IMAGE_UNITS, &combinedUnits);
    glGetIntegerv(GL_MAX_VERTEX_TEXTURE_IMAGE_UNITS, &vertexTextureUnits);
    glGetIntegerv(GL_MAX_TEXTURE_SIZE, &maxTexture);
    glGetIntegerv(GL_MAX_CUBE_MAP_TEXTURE_SIZE, &maxCube);
    glGetIntegerv(GL_MAX_RENDERBUFFER_SIZE, &maxRenderbuffer);
    glGetIntegerv(GL_MAX_VIEWPORT_DIMS, viewport);
    glGetIntegerv(GL_MAX_DRAW_BUFFERS, &drawBuffers);
    glGetIntegerv(GL_MAX_SAMPLES, &maxSamples);
    GLint vertexAttribs = 0, arrayLayers = 0, texture3D = 0;
#if defined(GX_GLES)
    GLint contextFlags = 0;
#else
    GLint contextFlags = 0, profileMask = 0;
#endif
    GLint framebufferSamples = 0, framebufferSampleBuffers = 0;
    GLint framebufferDouble = 0, framebufferStereo = 0;
    GLint previousDraw = 0;
    GLint extensions = -1, compressedFormats = 0, programBinaryFormats = -1;
    glGetIntegerv(GL_MAX_VERTEX_ATTRIBS, &vertexAttribs);
    glGetIntegerv(GL_MAX_ARRAY_TEXTURE_LAYERS, &arrayLayers);
    glGetIntegerv(GL_MAX_3D_TEXTURE_SIZE, &texture3D);
    glGetIntegerv(GL_NUM_COMPRESSED_TEXTURE_FORMATS, &compressedFormats);
    if (caps->glMajor >= 3) glGetIntegerv(GL_NUM_EXTENSIONS, &extensions);
#if !defined(GX_GLES)
    if (caps->glMajor >= 3) glGetIntegerv(GL_CONTEXT_FLAGS, &contextFlags);
    if (caps->glMajor > 3 || (caps->glMajor == 3 && caps->glMinor >= 2))
        glGetIntegerv(GL_CONTEXT_PROFILE_MASK, &profileMask);
#endif
    const gX_I8 *profile = caps->isGLES ? "es" : "legacy";
#if !defined(GX_GLES)
    if (!caps->isGLES && (caps->glMajor > 3
            || (caps->glMajor == 3 && caps->glMinor >= 2))) {
        if (profileMask & GL_CONTEXT_CORE_PROFILE_BIT) profile = "core";
        else if (profileMask & GL_CONTEXT_COMPATIBILITY_PROFILE_BIT) profile = "compat";
        else profile = "none";
    }
#endif
    gX_I1 forward = 0;
    gX_I1 debugContext = (contextFlags & GL_CONTEXT_FLAG_DEBUG_BIT) != 0;
#if !defined(GX_GLES)
    forward = (contextFlags & GL_CONTEXT_FLAG_FORWARD_COMPATIBLE_BIT) != 0;
#endif
    glGetIntegerv(GL_DRAW_FRAMEBUFFER_BINDING, &previousDraw);
    if (previousDraw != 0) glBindFramebuffer(GL_DRAW_FRAMEBUFFER, 0);
    glGetIntegerv(GL_SAMPLES, &framebufferSamples);
    glGetIntegerv(GL_SAMPLE_BUFFERS, &framebufferSampleBuffers);
#if !defined(GX_GLES)
    glGetIntegerv(GL_DOUBLEBUFFER, &framebufferDouble);
    glGetIntegerv(GL_STEREO, &framebufferStereo);
#endif
    if (previousDraw != 0)
        glBindFramebuffer(GL_DRAW_FRAMEBUFFER, (GLuint)previousDraw);
    gX_I1 hasUbo = caps->isGLES ? caps->glMajor >= 3
        : (caps->glMajor > 3 || (caps->glMajor == 3 && caps->glMinor >= 1));
    gX_I1 hasImages = caps->isGLES
        ? (caps->glMajor > 3 || (caps->glMajor == 3 && caps->glMinor >= 1))
        : (caps->glMajor > 4 || (caps->glMajor == 4 && caps->glMinor >= 2));
#if !defined(GX_GLES)
    if (!caps->isGLES && GLAD_GL_ARB_shader_image_load_store) hasImages = 1;
#endif
    GLint uboBindings = -1, uboBlock = -1, uboAlign = -1;
    GLint ssboBindings = -1, ssboAlign = -1;
    GLint64 ssboBlock = -1;
    GLint imageUnits = -1;
    GLint computeInvocations = -1, computeShared = -1;
    GLint computeCount[3] = {-1, -1, -1};
    GLint computeSize[3] = {-1, -1, -1};
    if (hasUbo) {
        glGetIntegerv(GL_MAX_UNIFORM_BUFFER_BINDINGS, &uboBindings);
        glGetIntegerv(GL_MAX_UNIFORM_BLOCK_SIZE, &uboBlock);
        glGetIntegerv(GL_UNIFORM_BUFFER_OFFSET_ALIGNMENT, &uboAlign);
    }
    if (caps->hasSSBO) {
        glGetIntegerv(GL_MAX_SHADER_STORAGE_BUFFER_BINDINGS, &ssboBindings);
        glGetInteger64v(GL_MAX_SHADER_STORAGE_BLOCK_SIZE, &ssboBlock);
        glGetIntegerv(GL_SHADER_STORAGE_BUFFER_OFFSET_ALIGNMENT, &ssboAlign);
    }
    if (caps->hasProgramBinary) {
        glGetIntegerv(GL_NUM_PROGRAM_BINARY_FORMATS, &programBinaryFormats);
    }
    if (hasImages) {
        glGetIntegerv(GL_MAX_IMAGE_UNITS, &imageUnits);
    }
    if (caps->hasCompute) {
        glGetIntegerv(GL_MAX_COMPUTE_WORK_GROUP_INVOCATIONS, &computeInvocations);
        glGetIntegerv(GL_MAX_COMPUTE_SHARED_MEMORY_SIZE, &computeShared);
        for (gX_I32 i = 0; i < 3; i++) {
            glGetIntegeri_v(GL_MAX_COMPUTE_WORK_GROUP_COUNT, (GLuint)i,
                &computeCount[i]);
            glGetIntegeri_v(GL_MAX_COMPUTE_WORK_GROUP_SIZE, (GLuint)i,
                &computeSize[i]);
        }
    }
    gX_TraceLog(gX_LOG_NOTICE,
        "RHI_CAPS label=%s backend=%s version=%s renderer=%s vendor=%s "
        "glsl=%s", label ? label : "?", caps->isGLES ? "GLES" : "GL",
        version ? version : "?", renderer ? renderer : "?",
        vendor ? vendor : "?", glsl ? glsl : "?");
    gX_TraceLog(gX_LOG_NOTICE,
        "RHI_CAPS limits textureUnits=%d combined=%d vertexTexture=%d "
        "textureSize=%d cubeSize=%d renderbuffer=%d viewport=%dx%d "
        "drawBuffers=%d samples=%d anisotropy=%.2f", textureUnits,
        combinedUnits, vertexTextureUnits, maxTexture, maxCube,
        maxRenderbuffer, viewport[0], viewport[1], drawBuffers, maxSamples,
        caps->maxAnisotropy);
    gX_TraceLog(gX_LOG_NOTICE,
        "RHI_CAPS context profile=%s flags=0x%x forward=%d debug=%d",
        profile, (gX_U32)contextFlags, (gX_I32)forward, (gX_I32)debugContext);
    gX_TraceLog(gX_LOG_NOTICE,
        "RHI_CAPS framebuffer samples=%d sampleBuffers=%d double=%d stereo=%d",
        framebufferSamples, framebufferSampleBuffers, framebufferDouble,
        framebufferStereo);
    gX_TraceLog(gX_LOG_NOTICE,
        "RHI_CAPS limits2 maxSamples=%d vertexAttribs=%d arrayLayers=%d "
        "texture3D=%d extensions=%d compressed=%d programBinary=%d",
        maxSamples, vertexAttribs, arrayLayers, texture3D, extensions,
        compressedFormats, programBinaryFormats);
    gX_TraceLog(gX_LOG_NOTICE,
        "RHI_CAPS limits uboBindings=%d uboBlock=%d ssboBindings=%d "
        "ssboBlock=%lld imageUnits=%d", uboBindings, uboBlock, ssboBindings,
        (long long)ssboBlock, imageUnits);
    gX_TraceLog(gX_LOG_NOTICE,
        "RHI_CAPS limits3 uboAlign=%d ssboAlign=%d", uboAlign, ssboAlign);
    gX_TraceLog(gX_LOG_NOTICE,
        "RHI_CAPS compute invocations=%d count=%dx%dx%d size=%dx%dx%d "
        "shared=%d", computeInvocations, computeCount[0], computeCount[1],
        computeCount[2], computeSize[0], computeSize[1], computeSize[2],
        computeShared);
    gX_TraceLog(gX_LOG_NOTICE,
        "RHI_CAPS hardware gles=%d fbo=%d transformFeedback=%d "
        "tessellation=%d subroutine=%d programBinary=%d bindless=%d "
        "multiDraw=%d compute=%d ssbo=%d cubeArray=%d geometry=%d ms=%d "
        "instancing=%d immutable=%d layered=%d bptc=%d rgtc=%d",
        (gX_I32)caps->isGLES, (gX_I32)caps->hasFBO,
        (gX_I32)caps->hasTransformFeedback, (gX_I32)caps->hasTessellation,
        (gX_I32)caps->hasShaderSubroutine, (gX_I32)caps->hasProgramBinary,
        (gX_I32)caps->hasBindless, (gX_I32)caps->hasMultiDrawIndirect,
        (gX_I32)caps->hasCompute, (gX_I32)caps->hasSSBO,
        (gX_I32)caps->hasCubeMapArray, (gX_I32)caps->hasGeometryShaders,
        (gX_I32)caps->hasMSTexture, (gX_I32)caps->hasInstancing,
        (gX_I32)caps->hasImmutableStorage, (gX_I32)caps->hasLayeredShadows,
        (gX_I32)caps->hasBPTC, (gX_I32)caps->hasRGTC);
}
#endif

#ifndef GX_LEAN_RELEASE
static gX_Thread s_contextThread;
static gX_I1 s_contextThreadValid;
static gX_I1 s_contextThreadWarned;

gX_I0 gX_RHI_Debug_ContextInit(const gX_I8 *label)
{
    if (s_rhiContextReady) return;
    if (glad_glGetString == NULL || glad_glGetIntegerv == NULL) {
        if (!s_contextThreadValid
            && gX_Thread_Self(&s_contextThread) == 0) {
            s_contextThreadValid = 1;
        }
        gX_TraceLog(gX_LOG_WARNING,
            "RHI_CONTEXT label=%s: GL loader/context unavailable",
            label ? label : "?");
        return;
    }
    if (gX_Thread_Self(&s_contextThread) != 0) {
        gX_TraceLog(gX_LOG_WARNING,
            "RHI_CONTEXT: unable to record the owner thread");
        return;
    }
    s_contextThreadValid = 1;
    s_contextThreadWarned = 0;
    s_rhiContextReady = 1;
    gX_TraceLog(gX_LOG_NOTICE,
        "RHI_CONTEXT label=%s owner=1",
        label ? label : "?");
}

gX_I1 gX_RHI_Debug_ContextReady(gX_I0)
{
    if (!s_rhiContextReady || !s_contextThreadValid) return 0;
    if (!gX_Thread_IsCurrent(&s_contextThread)) return 0;
    return (glad_glGetString != NULL && glad_glGetIntegerv != NULL) ? 1 : 0;
}

gX_I1 gX_RHI_Debug_ThreadOwned(void)
{
    if (!s_contextThreadValid) return 1;
    return (gX_I1)gX_Thread_IsCurrent(&s_contextThread);
}

gX_I1 gX_RHI_Debug_AssertThread(const gX_I8 *operation)
{
    if (!s_contextThreadValid) return 1;
    if (gX_Thread_IsCurrent(&s_contextThread)) return 1;
    if (!s_contextThreadWarned) {
        s_contextThreadWarned = 1;
        gX_TraceLog(gX_LOG_WARNING,
            "RHI_CONTEXT: '%s' called from a non-owner thread; GL call "
            "skipped", operation ? operation : "?");
    }
    return 0;
}
#endif

gX_I0 gX_RHI_Debug_Init(gX_I0)
{
    static gX_I1 initialized = 0;
    if (initialized) return;
    initialized = 1;
    if (gX_RHI_Debug_HasKHR()) {
        glEnable(GL_DEBUG_OUTPUT);
        glEnable(GL_DEBUG_OUTPUT_SYNCHRONOUS);
        glDebugMessageCallback((GLDEBUGPROC)GX_DebugCallback, NULL);
        // Suppress known-spam notifications (e.g., NVIDIA shader buffer info)
        glDebugMessageControl(GL_DONT_CARE, GL_DONT_CARE, GL_DEBUG_SEVERITY_NOTIFICATION, 0, NULL, GL_FALSE);
        gX_TraceLog(gX_LOG_INFO, "RHI_DEBUG: GL_KHR_debug initialized");
        return;
    }
    //opencode: raylib's GL 3.3 has no KHR_debug, but NVIDIA drivers expose
    //   GL_ARB_debug_output (glDebugMessageCallbackARB) which glad loads.
    //   The ARB extension shares enum values with KHR_debug (GL_DEBUG_OUTPUT,
    //   GL_DEBUG_SEVERITY_*, GL_DEBUG_TYPE_*). This surfaces GL errors on the
    //   raylib backend the same way the 4.3 callback does on GLFW — the GLFW
    //   error audit (28K errors/run) was only possible because GLFW had a
    //   callback; raylib was blind to the same bugs.
#if !defined(GX_GLES)
    if (GLAD_GL_ARB_debug_output) {
        //ai: GX-I171 — ARB_debug_output has no GL_DEBUG_OUTPUT or NOTIFICATION
        //    severity; enabling/filtering with KHR-only enums queues
        //    GL_INVALID_ENUM and strict validation then rejects the frame.
        glEnable(GL_DEBUG_OUTPUT_SYNCHRONOUS_ARB);
        glDebugMessageCallbackARB((GLDEBUGPROCARB)GX_DebugCallback, NULL);
        gX_TraceLog(gX_LOG_INFO, "RHI_DEBUG: GL_ARB_debug_output initialized (raylib GL 3.3)");
        return;
    }
#endif
    gX_TraceLog(gX_LOG_INFO, "RHI_DEBUG: no GL debug callback available — GL errors invisible");
}

gX_I1 gX_RHI_Debug_HasKHR(gX_I0)
{
    //opencode: raylib's bundled glad only loads the unprefixed debug functions
    //   under GL_VERSION_4_3 (no GLAD_GL_KHR_debug symbol), so a 4.3 check is
    //   required to avoid NULL function pointers. GLFW backend requests 4.3+,
    //   so labels/debug groups work there; on raylib's GL 3.3 they no-op.
    //ai: GX-I171 — GLES 3.2 has the same core debug entry points.
    return (gX_I1)GX_RHI_GL_DEBUG_AVAILABLE;
}

gX_I0 gX_RHI_Debug_PushGroup(const gX_I8 *name)
{
    const gX_I8 *safe = name ? name : (const gX_I8 *)"";
    gX_I1 native = s_debugGroupDepth < GX_RHI_DEBUG_GROUP_MAX;
    if (native) {
        snprintf((char *)s_debugGroups[s_debugGroupDepth],
            sizeof(s_debugGroups[s_debugGroupDepth]), "%s",
            (const char *)safe);
    }
    s_debugGroupDepth++;
    if (GX_RHI_GL_DEBUG_AVAILABLE && native)
        glPushDebugGroup(GL_DEBUG_SOURCE_APPLICATION, 0, -1, safe);
}

gX_I0 gX_RHI_Debug_PopGroup(gX_I0)
{
    if (s_debugGroupDepth == 0) return;
    s_debugGroupDepth--;
    if (GX_RHI_GL_DEBUG_AVAILABLE
        && s_debugGroupDepth < GX_RHI_DEBUG_GROUP_MAX)
        glPopDebugGroup();
}

const gX_I8 *gX_RHI_Debug_CurrentGroup(gX_I0)
{
    if (s_debugGroupDepth == 0) return (const gX_I8 *)"";
    gX_U32 index = s_debugGroupDepth - 1;
    if (index >= GX_RHI_DEBUG_GROUP_MAX) index = GX_RHI_DEBUG_GROUP_MAX - 1;
    return s_debugGroups[index];
}

#ifndef GX_LEAN_RELEASE
gX_I0 gX_RHI_Debug_TraceInit(gX_I0)
{
    const gX_I8 *hook = getenv("GX_GL_CALL_TRACE");
    g_rhiCallTraceEnabled = (hook && hook[0] && hook[0] != '0') ? 1 : 0;
}

gX_I0 gX_RHI_Debug_CallBegin(const gX_I8 *label, gX_U32 a, gX_U32 b,
    gX_U32 c)
{
    if (!g_rhiCallTraceEnabled) return;
    snprintf((char *)s_activeCall.label, sizeof(s_activeCall.label), "%s",
        label ? (const char *)label : "?");
    s_activeCall.a = a;
    s_activeCall.b = b;
    s_activeCall.c = c;
    s_activeCall.valid = 1;
    gX_RHI_EventLog_Push(GX_RHI_EVENT_CALL, a, b, c,
        label ? label : (const gX_I8 *)"?");
}

gX_I0 gX_RHI_Debug_CallEnd(gX_I0)
{
    if (!g_rhiCallTraceEnabled) return;
    s_activeCall.valid = 0;
}

gX_I0 gX_RHI_Debug_TraceDump(gX_I32 logLevel)
{
    if (!g_rhiCallTraceEnabled) return;
    const gX_I8 *group = gX_RHI_Debug_CurrentGroup();
    if (s_activeCall.valid) {
        gX_TraceLog(logLevel,
            "RHI_TRACE active=%s a=%u b=%u c=%u group=%s",
            s_activeCall.label, s_activeCall.a, s_activeCall.b,
            s_activeCall.c, group[0] ? group : "-");
    }
    gX_U32 count = gX_RHI_EventLog_Count();
    gX_U32 start = count > GX_RHI_DEBUG_TRACE_EVENTS
        ? count - GX_RHI_DEBUG_TRACE_EVENTS : 0;
    for (gX_U32 i = start; i < count; i++) {
        const gX_RHI_Event *event = gX_RHI_EventLog_At(i);
        if (!event) continue;
        gX_TraceLog(logLevel,
            "RHI_TRACE [%u] type=%u label=%s a=%u b=%u c=%u frame=%u",
            i, (gX_U32)event->type, event->label, event->id0,
            event->id1, event->id2, event->frameNumber);
    }
}

gX_I0 gX_RHI_Debug_TraceFirst(const gX_I8 *kind, gX_U32 id,
    const gX_I8 *detail)
{
    if (!g_rhiCallTraceEnabled || s_traceLatched) return;
    s_traceLatched = 1;
    gX_TraceLog(gX_LOG_WARNING,
        "RHI_TRACE_FIRST: %s id=%u active=%s detail=%s",
        kind ? kind : "?", id,
        s_activeCall.valid ? s_activeCall.label : "-",
        detail ? detail : "-");
    gX_RHI_Debug_TraceDump(gX_LOG_WARNING);
}

gX_I0 gX_RHI_Debug_BudgetInit(gX_I0)
{
    const gX_I8 *hook = getenv("GX_GL_ERROR_BUDGET");
    s_budgetEnabled = (hook && hook[0] && hook[0] != '0') ? 1 : 0;
}

gX_I0 gX_RHI_Debug_BudgetBeginFrame(gX_U64 frame)
{
    s_debugFrame = frame;
    if (!s_budgetEnabled) return;
    s_budgetFrame = frame;
    s_budgetErrors = s_budgetWarnings = 0;
    s_budgetPending = s_budgetRejects = 0;
    s_budgetPassErrors = s_budgetPassWarnings = 0;
    s_budgetPassPending = s_budgetPassRejects = 0;
    s_budgetPassDepth = 0;
}

gX_I0 gX_RHI_Debug_BudgetBeginPass(const gX_I8 *name)
{
    if (!s_budgetEnabled) return;
    if (s_budgetPassDepth++ > 0) return;
    (void)name;
    s_budgetStartErrors = s_budgetErrors;
    s_budgetStartWarnings = s_budgetWarnings;
    s_budgetStartPending = s_budgetPending;
    s_budgetStartRejects = s_budgetRejects;
}

gX_I0 gX_RHI_Debug_BudgetEndPass(const gX_I8 *name)
{
    if (!s_budgetEnabled || s_budgetPassDepth == 0) return;
    if (--s_budgetPassDepth > 0) return;
    gX_U32 errors = s_budgetErrors - s_budgetStartErrors;
    gX_U32 warnings = s_budgetWarnings - s_budgetStartWarnings;
    gX_U32 pending = s_budgetPending - s_budgetStartPending;
    gX_U32 rejects = s_budgetRejects - s_budgetStartRejects;
    s_budgetPassErrors += errors;
    s_budgetPassWarnings += warnings;
    s_budgetPassPending += pending;
    s_budgetPassRejects += rejects;
    if (errors || warnings || pending || rejects) {
        gX_TraceLog(gX_LOG_WARNING,
            "RHI_BUDGET pass=%s errors=%u warnings=%u pending=%u rejects=%u",
            name ? (const char *)name : "?", errors, warnings, pending,
            rejects);
    }
}

gX_I0 gX_RHI_Debug_BudgetEndFrame(gX_I0)
{
    if (!s_budgetEnabled) return;
    gX_U32 outsideErrors = s_budgetErrors - s_budgetPassErrors;
    gX_U32 outsideWarnings = s_budgetWarnings - s_budgetPassWarnings;
    gX_U32 outsidePending = s_budgetPending - s_budgetPassPending;
    gX_U32 outsideRejects = s_budgetRejects - s_budgetPassRejects;
    if (s_budgetErrors || s_budgetWarnings || s_budgetPending
        || s_budgetRejects) {
        gX_TraceLog(gX_LOG_WARNING,
            "RHI_BUDGET frame=%llu errors=%u warnings=%u pending=%u "
            "rejects=%u outside_errors=%u outside_warnings=%u "
            "outside_pending=%u outside_rejects=%u",
            (unsigned long long)s_budgetFrame, s_budgetErrors,
            s_budgetWarnings, s_budgetPending, s_budgetRejects,
            outsideErrors, outsideWarnings, outsidePending, outsideRejects);
    }
}

gX_I0 gX_RHI_Debug_BudgetObserveError(gX_U32 type, gX_U32 severity)
{
    if (!s_budgetEnabled) return;
    if (type == GL_DEBUG_TYPE_ERROR
        || type == GL_DEBUG_TYPE_UNDEFINED_BEHAVIOR)
        s_budgetErrors++;
    else if (severity == GL_DEBUG_SEVERITY_HIGH)
        s_budgetWarnings++;
}

gX_I0 gX_RHI_Debug_BudgetObservePending(gX_U32 code, const gX_I8 *label)
{
    (void)code;
    (void)label;
    if (s_budgetEnabled) s_budgetPending++;
}

gX_I0 gX_RHI_Debug_BudgetObserveReject(const gX_I8 *label)
{
    (void)label;
    if (s_budgetEnabled) s_budgetRejects++;
}

gX_I0 gX_RHI_Debug_MessageInit(gX_I0)
{
    if (s_messages) return;
    const gX_I8 *ring = getenv("GX_GL_MESSAGE_RING");
    const gX_I8 *exportPath = getenv("GX_GL_MESSAGE_EXPORT");
    if ((!ring || !ring[0]) && (!exportPath || !exportPath[0])) return;
    gX_U32 cap = 64;
    if (ring && ring[0]) {
        gX_I32 requested = atoi((const char *)ring);
        if (requested > 0) cap = (gX_U32)requested;
    }
    if (cap > 128) cap = 128;
    s_messages = (gX_RHI_DebugMessage *)calloc(cap, sizeof(*s_messages));
    if (!s_messages) {
        gX_TraceLog(gX_LOG_WARNING, "RHI_MESSAGE: ring allocation failed");
        return;
    }
    s_messageCap = cap;
    s_messageCount = 0;
    s_messageHead = 0;
    s_messageSeq = 0;
}

gX_I0 gX_RHI_Debug_MessageRecord(gX_U32 source, gX_U32 type, gX_U32 id,
    gX_U32 severity, const gX_I8 *text)
{
    if (!s_messages || s_messageCap == 0) return;
    gX_RHI_DebugMessage *message = &s_messages[s_messageHead];
    message->frame = s_debugFrame;
    message->sequence = s_messageSeq++;
    message->source = source;
    message->type = type;
    message->id = id;
    message->severity = severity;
    snprintf((char *)message->group, sizeof(message->group), "%s",
        (const char *)gX_RHI_Debug_CurrentGroup());
    snprintf((char *)message->call, sizeof(message->call), "%s",
        s_activeCall.valid ? (const char *)s_activeCall.label : "-");
    snprintf((char *)message->text, sizeof(message->text), "%s",
        text ? (const char *)text : "");
    s_messageHead = (s_messageHead + 1) % s_messageCap;
    if (s_messageCount < s_messageCap) s_messageCount++;
}

gX_U32 gX_RHI_Debug_MessageCount(gX_I0)
{
    return s_messageCount;
}

const gX_RHI_DebugMessage *gX_RHI_Debug_MessageAt(gX_U32 logicalIndex)
{
    if (!s_messages || logicalIndex >= s_messageCount) return NULL;
    gX_U32 start = (s_messageHead + s_messageCap - s_messageCount)
        % s_messageCap;
    return &s_messages[(start + logicalIndex) % s_messageCap];
}

static gX_I1 gX_Debug_JsonEscape(FILE *file, const gX_I8 *text)
{
    if (!file) return 0;
    if (!text) text = (const gX_I8 *)"";
    for (const gX_I8 *p = text; *p; p++) {
        gX_U8 c = (gX_U8)*p;
        switch (c) {
            case '"': fputs("\\\"", file); break;
            case '\\': fputs("\\\\", file); break;
            case '\n': fputs("\\n", file); break;
            case '\r': fputs("\\r", file); break;
            case '\t': fputs("\\t", file); break;
            default:
                if (c < 0x20) fprintf(file, "\\u%04x", c);
                else fputc(c, file);
                break;
        }
    }
    return 1;
}

gX_I1 gX_RHI_Debug_MessageExport(const gX_I8 *path)
{
    if (!path || !path[0] || !s_messages) return 0;
    FILE *file = fopen((const char *)path, "wb");
    if (!file) {
        gX_TraceLog(gX_LOG_WARNING, "RHI_MESSAGE: cannot open %s", path);
        return 0;
    }
    for (gX_U32 i = 0; i < s_messageCount; i++) {
        const gX_RHI_DebugMessage *message = gX_RHI_Debug_MessageAt(i);
        if (!message) continue;
        fprintf(file,
            "{\"frame\":%llu,\"seq\":%u,\"source\":%u,\"type\":%u,"
            "\"id\":%u,\"severity\":%u,\"group\":\"",
            (unsigned long long)message->frame, message->sequence,
            message->source, message->type, message->id,
            message->severity);
        gX_Debug_JsonEscape(file, message->group);
        fputs("\",\"call\":\"", file);
        gX_Debug_JsonEscape(file, message->call);
        fputs("\",\"text\":\"", file);
        gX_Debug_JsonEscape(file, message->text);
        fputs("\"}\n", file);
    }
    gX_I1 ok = ferror(file) ? 0 : 1;
    fclose(file);
    if (ok) {
        gX_TraceLog(gX_LOG_NOTICE, "RHI_MESSAGE export=%s count=%u",
            path, s_messageCount);
    } else {
        gX_TraceLog(gX_LOG_WARNING, "RHI_MESSAGE: write failed for %s", path);
    }
    return ok;
}

gX_I0 gX_RHI_Debug_MessageShutdown(gX_I0)
{
    const gX_I8 *exportPath = getenv("GX_GL_MESSAGE_EXPORT");
    if (exportPath && exportPath[0] && s_messages)
        (void)gX_RHI_Debug_MessageExport(exportPath);
    free(s_messages);
    s_messages = NULL;
    s_messageCap = 0;
    s_messageCount = 0;
    s_messageHead = 0;
    s_messageSeq = 0;
}

static gX_I0 gX_Debug_Attachment(GLenum attachment, gX_U32 *name,
    gX_U32 *type, gX_U32 *level, gX_U32 *layer)
{
    GLint value = 0;
    *name = *type = *level = *layer = 0;
    glGetFramebufferAttachmentParameteriv(GL_DRAW_FRAMEBUFFER, attachment,
        GL_FRAMEBUFFER_ATTACHMENT_OBJECT_NAME, &value);
    *name = (gX_U32)value;
    if (*name == 0) return;
    glGetFramebufferAttachmentParameteriv(GL_DRAW_FRAMEBUFFER, attachment,
        GL_FRAMEBUFFER_ATTACHMENT_OBJECT_TYPE, &value);
    *type = (gX_U32)value;
    if (*type == GL_TEXTURE) {
        glGetFramebufferAttachmentParameteriv(GL_DRAW_FRAMEBUFFER, attachment,
            GL_FRAMEBUFFER_ATTACHMENT_TEXTURE_LEVEL, &value);
        *level = (gX_U32)value;
        glGetFramebufferAttachmentParameteriv(GL_DRAW_FRAMEBUFFER, attachment,
            GL_FRAMEBUFFER_ATTACHMENT_TEXTURE_LAYER, &value);
        *layer = (gX_U32)value;
    }
}

gX_I0 gX_RHI_Debug_CaptureState(gX_RHI_DebugSnapshot *out)
{
    if (!out) return;
    memset(out, 0, sizeof(*out));
    out->frame = s_debugFrame;
    GLint draw = 0, read = 0, value = 0;
    glGetIntegerv(GL_DRAW_FRAMEBUFFER_BINDING, &draw);
    glGetIntegerv(GL_READ_FRAMEBUFFER_BINDING, &read);
    out->drawFbo = (gX_U32)draw;
    out->readFbo = (gX_U32)read;
    out->cachedDrawFbo = gX_RHI_GetDrawFBO();
    out->cachedReadFbo = gX_RHI_GetReadFBO();
    out->drawCacheUnknown = (out->cachedDrawFbo == 0 && out->drawFbo != 0);
    out->readCacheUnknown = (out->cachedReadFbo == 0 && out->readFbo != 0);
    glGetIntegerv(GL_CURRENT_PROGRAM, &value);
    out->program = (gX_U32)value;
    glGetIntegerv(GL_VERTEX_ARRAY_BINDING, &value);
    out->vao = (gX_U32)value;
    glGetIntegerv(GL_VIEWPORT, out->viewport);
    glGetIntegerv(GL_ACTIVE_TEXTURE, &value);
    out->activeTexture = (gX_U32)value;
    glGetIntegerv(GL_SAMPLER_BINDING, &value);
    out->sampler = (gX_U32)value;
    glGetIntegerv(GL_TEXTURE_BINDING_2D, &value);
    out->texture2D = (gX_U32)value;
    glGetIntegerv(GL_TEXTURE_BINDING_3D, &value);
    out->texture3D = (gX_U32)value;
    glGetIntegerv(GL_TEXTURE_BINDING_CUBE_MAP, &value);
    out->textureCube = (gX_U32)value;
    glGetIntegerv(GL_TEXTURE_BINDING_2D_ARRAY, &value);
    out->texture2DArray = (gX_U32)value;
    const gX_RHI_Caps *caps = gX_RHI_GetCaps();
    if (caps && caps->hasMSTexture) {
        glGetIntegerv(GL_TEXTURE_BINDING_2D_MULTISAMPLE, &value);
        out->texture2DMS = (gX_U32)value;
    }
    if (out->drawFbo != 0) {
        gX_Debug_Attachment(GL_COLOR_ATTACHMENT0, &out->colorName,
            &out->colorType, &out->colorLevel, &out->colorLayer);
        gX_Debug_Attachment(GL_DEPTH_ATTACHMENT, &out->depthName,
            &out->depthType, &out->depthLevel, &out->depthLayer);
    }
    snprintf((char *)out->group, sizeof(out->group), "%s",
        (const char *)gX_RHI_Debug_CurrentGroup());
}

gX_I0 gX_RHI_Debug_DumpState(const gX_I8 *label)
{
    gX_RHI_DebugSnapshot state;
    gX_RHI_Debug_CaptureState(&state);
    gX_TraceLog(gX_LOG_NOTICE,
        "RHI_STATE label=%s frame=%llu group=%s",
        label ? label : "?", (unsigned long long)state.frame,
        state.group[0] ? state.group : "-");
    gX_TraceLog(gX_LOG_NOTICE,
        "RHI_STATE fbo draw=%u read=%u cached=%u/%u unknown=%d/%d",
        state.drawFbo, state.readFbo, state.cachedDrawFbo,
        state.cachedReadFbo, (gX_I32)state.drawCacheUnknown,
        (gX_I32)state.readCacheUnknown);
    gX_TraceLog(gX_LOG_NOTICE,
        "RHI_STATE program=%u vao=%u viewport=%d,%d,%d,%d active=0x%x "
        "sampler=%u",
        state.program, state.vao, state.viewport[0], state.viewport[1],
        state.viewport[2], state.viewport[3], state.activeTexture,
        state.sampler);
    gX_TraceLog(gX_LOG_NOTICE,
        "RHI_STATE tex 2d=%u 3d=%u cube=%u array=%u ms=%u",
        state.texture2D, state.texture3D, state.textureCube,
        state.texture2DArray, state.texture2DMS);
    gX_TraceLog(gX_LOG_NOTICE,
        "RHI_STATE color=%u type=0x%x level=%u layer=%u depth=%u "
        "type=0x%x level=%u layer=%u",
        state.colorName, state.colorType, state.colorLevel, state.colorLayer,
        state.depthName, state.depthType, state.depthLevel, state.depthLayer);
}
#endif

//ai: GX-I171 — name unnamed RHI objects for RenderDoc/NSight.
#ifndef GX_LEAN_RELEASE
static const gX_I8 *gX_RHI_Debug_LabelKind(gX_U32 glEnum)
{
    switch (glEnum) {
        case GL_TEXTURE: return (const gX_I8 *)"texture";
        case GL_BUFFER: return (const gX_I8 *)"buffer";
        case GL_FRAMEBUFFER: return (const gX_I8 *)"framebuffer";
        case GL_RENDERBUFFER: return (const gX_I8 *)"renderbuffer";
        case GL_VERTEX_ARRAY: return (const gX_I8 *)"vao";
        case GL_PROGRAM: return (const gX_I8 *)"program";
        case GL_SHADER: return (const gX_I8 *)"shader";
        case GL_QUERY: return (const gX_I8 *)"query";
        case GL_SAMPLER: return (const gX_I8 *)"sampler";
        default: return (const gX_I8 *)"object";
    }
}
#endif

gX_I0 gX_RHI_Debug_Label(gX_U32 identifier, gX_U32 glEnum, const gX_I8 *label)
{
    if (!GX_RHI_GL_DEBUG_AVAILABLE || identifier == 0) return;
#ifndef GX_LEAN_RELEASE
    gX_I8 fallback[64];
    if (!label || !label[0]) {
        snprintf((char *)fallback, sizeof(fallback), "gX_%s_%u",
            (const char *)gX_RHI_Debug_LabelKind(glEnum), identifier);
        label = fallback;
    }
#else
    if (!label || !label[0]) return;
#endif
    glObjectLabel((GLenum)glEnum, (GLuint)identifier, -1, label);
}
