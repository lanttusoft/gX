/**********************************************************************************************
*
*   [gX: src/rhi/rhi_debug.h]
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


//opencode: RHI Debug — GL_KHR_debug message callback, object labeling, push/pop groups.
//   Provides centralized debug annotation and error capture for RenderDoc/NSight.
//   All functions gracefully no-op when GL_KHR_debug is unavailable.
#ifndef RHI_DEBUG_H
#define RHI_DEBUG_H

#include "../common/types.h"

#ifdef __cplusplus
extern "C" {
#endif

// ─── Initialization ───
// Registers a GL debug message callback. Call once after GL context creation.
// Messages are routed through gX_TraceLog at appropriate severity levels.
gX_I0 gX_RHI_Debug_Init(gX_I0);

// Returns 1 if GL_KHR_debug is available (GL 4.3+ or extension).
gX_I1 gX_RHI_Debug_HasKHR(gX_I0);

// ─── Debug groups (scoped annotations for RenderDoc) ───
gX_I0 gX_RHI_Debug_PushGroup(const gX_I8 *name);
gX_I0 gX_RHI_Debug_PopGroup(gX_I0);
//ai: GX-I171 — current debug-group name for GL_DEBUG attribution. Returns
//    an empty string outside a group. The shadow stack works even when the
//    GL_KHR_debug group calls are unavailable; names are truncated to 63
//    bytes and beyond eight levels the deepest admitted name is reported.
//    The return is borrowed static storage, valid until the next push.
const gX_I8 *gX_RHI_Debug_CurrentGroup(gX_I0);

// ─── Read-only capability report ───
//ai: GX-I171 — one-shot GL/GLES version, limits and feature report for the
//    debugger and the portability audit. GX_DUMP_CAPS=1 dumps at startup.
#ifndef GX_LEAN_RELEASE
gX_I0 gX_RHI_Debug_DumpCaps(const gX_I8 *label);
gX_I1 gX_RHI_Debug_ContextReady(gX_I0);
#else
#define gX_RHI_Debug_DumpCaps(label) ((gX_I0)0)
#define gX_RHI_Debug_ContextReady() ((gX_I1)0)
#endif

// ─── RHI context owner thread ───
//ai: GX-I171 — GL is single-owner; debug entry points reject calls from a
//    thread other than the one that initialized the context.
#ifndef GX_LEAN_RELEASE
gX_I0 gX_RHI_Debug_ContextInit(const gX_I8 *label);
gX_I1 gX_RHI_Debug_ThreadOwned(void);
gX_I1 gX_RHI_Debug_AssertThread(const gX_I8 *operation);
#else
#define gX_RHI_Debug_ContextInit(label) ((gX_I0)0)
#define gX_RHI_Debug_ThreadOwned() ((gX_I1)1)
#define gX_RHI_Debug_AssertThread(operation) ((gX_I1)1)
#endif

// ─── Opt-in call trace (GX_GL_CALL_TRACE=1) ───
//ai: GX-I171 — a compact call-scope token joined to the existing event ring.
//    GX_GL_CALL_TRACE arms it independently of the GL callback. The first
//    GL error or pending-error observation dumps the active call and the
//    retained lead-up once. Debug-only; compiled out of GX_LEAN_RELEASE.
#ifndef GX_LEAN_RELEASE
extern gX_I1 g_rhiCallTraceEnabled;
gX_I0 gX_RHI_Debug_TraceInit(gX_I0);
gX_I0 gX_RHI_Debug_CallBegin(const gX_I8 *label, gX_U32 a, gX_U32 b,
    gX_U32 c);
gX_I0 gX_RHI_Debug_CallEnd(gX_I0);
gX_I0 gX_RHI_Debug_TraceDump(gX_I32 logLevel);
gX_I0 gX_RHI_Debug_TraceFirst(const gX_I8 *kind, gX_U32 id,
    const gX_I8 *detail);
#define GX_RHI_CALL_BEGIN(label, a, b, c) \
    do { if (g_rhiCallTraceEnabled) \
        gX_RHI_Debug_CallBegin((label), (a), (b), (c)); } while (0)
#define GX_RHI_CALL_END() \
    do { if (g_rhiCallTraceEnabled) gX_RHI_Debug_CallEnd(); } while (0)
#else
#define gX_RHI_Debug_TraceInit() ((gX_I0)0)
#define GX_RHI_CALL_BEGIN(label, a, b, c) ((void)0)
#define GX_RHI_CALL_END() ((void)0)
#endif

// ─── Opt-in frame/pass error budget (GX_GL_ERROR_BUDGET=1) ───
//ai: GX-I171 — callback errors are counted before dedup, pending-error
//    observations and strict rejects separately, and per-pass deltas are
//    reported at the app frame boundary. Debug-only; compiled out of lean.
#ifndef GX_LEAN_RELEASE
gX_I0 gX_RHI_Debug_BudgetInit(gX_I0);
gX_I0 gX_RHI_Debug_BudgetBeginFrame(gX_U64 frame);
gX_I0 gX_RHI_Debug_BudgetEndFrame(gX_I0);
gX_I0 gX_RHI_Debug_BudgetBeginPass(const gX_I8 *name);
gX_I0 gX_RHI_Debug_BudgetEndPass(const gX_I8 *name);
gX_I0 gX_RHI_Debug_BudgetObserveError(gX_U32 type, gX_U32 severity);
gX_I0 gX_RHI_Debug_BudgetObservePending(gX_U32 code, const gX_I8 *label);
gX_I0 gX_RHI_Debug_BudgetObserveReject(const gX_I8 *label);
#else
#define gX_RHI_Debug_BudgetInit() ((gX_I0)0)
#define gX_RHI_Debug_BudgetBeginFrame(frame) ((void)0)
#define gX_RHI_Debug_BudgetEndFrame() ((void)0)
#define gX_RHI_Debug_BudgetBeginPass(name) ((void)0)
#define gX_RHI_Debug_BudgetEndPass(name) ((void)0)
#define gX_RHI_Debug_BudgetObserveError(type, severity) ((void)0)
#define gX_RHI_Debug_BudgetObservePending(code, label) ((void)0)
#define gX_RHI_Debug_BudgetObserveReject(label) ((void)0)
#endif

// ─── Structured GL-message ring (GX_GL_MESSAGE_RING=N) ───
//ai: GX-I171 — bounded opt-in heap ring captured before dedup. Export writes
//    one JSON object per retained message; text is truncated, not filtered.
//    GX_GL_MESSAGE_EXPORT=<path> exports at normal shutdown.
#ifndef GX_LEAN_RELEASE
#define gX_RHI_DEBUG_MESSAGE_TEXT 96
#define gX_RHI_DEBUG_MESSAGE_NAME 32
typedef struct {
    gX_U64 frame;
    gX_U32 sequence;
    gX_U32 source;
    gX_U32 type;
    gX_U32 id;
    gX_U32 severity;
    gX_I8 group[gX_RHI_DEBUG_MESSAGE_NAME];
    gX_I8 call[gX_RHI_DEBUG_MESSAGE_NAME];
    gX_I8 text[gX_RHI_DEBUG_MESSAGE_TEXT];
} gX_RHI_DebugMessage;
gX_I0 gX_RHI_Debug_MessageInit(gX_I0);
gX_I0 gX_RHI_Debug_MessageRecord(gX_U32 source, gX_U32 type, gX_U32 id,
    gX_U32 severity, const gX_I8 *text);
gX_U32 gX_RHI_Debug_MessageCount(gX_I0);
const gX_RHI_DebugMessage *gX_RHI_Debug_MessageAt(gX_U32 logicalIndex);
gX_I1 gX_RHI_Debug_MessageExport(const gX_I8 *path);
gX_I0 gX_RHI_Debug_MessageShutdown(gX_I0);
#else
#define gX_RHI_Debug_MessageInit() ((gX_I0)0)
#define gX_RHI_Debug_MessageRecord(source, type, id, severity, text) ((void)0)
#define gX_RHI_Debug_MessageShutdown() ((gX_I0)0)
#endif

// ─── Read-only RHI state snapshot ───
//ai: GX-I171 — caller-owned snapshot of live and tracked state. It uses only
//    read queries and never drains the pending GL error queue. Debug-only;
//    compiled out of GX_LEAN_RELEASE.
#ifndef GX_LEAN_RELEASE
typedef struct {
    gX_U64 frame;
    gX_U32 drawFbo;
    gX_U32 readFbo;
    gX_U32 cachedDrawFbo;
    gX_U32 cachedReadFbo;
    gX_I1 drawCacheUnknown;
    gX_I1 readCacheUnknown;
    gX_U32 program;
    gX_U32 vao;
    gX_I32 viewport[4];
    gX_U32 activeTexture;
    gX_U32 sampler;
    gX_U32 texture2D;
    gX_U32 texture3D;
    gX_U32 textureCube;
    gX_U32 texture2DArray;
    gX_U32 texture2DMS;
    gX_U32 colorName;
    gX_U32 colorType;
    gX_U32 colorLevel;
    gX_U32 colorLayer;
    gX_U32 depthName;
    gX_U32 depthType;
    gX_U32 depthLevel;
    gX_U32 depthLayer;
    gX_I8 group[gX_RHI_DEBUG_MESSAGE_NAME];
} gX_RHI_DebugSnapshot;
gX_I0 gX_RHI_Debug_CaptureState(gX_RHI_DebugSnapshot *out);
gX_I0 gX_RHI_Debug_DumpState(const gX_I8 *label);
#else
#define gX_RHI_Debug_CaptureState(out) ((gX_I0)0)
#define gX_RHI_Debug_DumpState(label) ((gX_I0)0)
#endif

// ─── Object labeling (names visible in RenderDoc/NSight) ───
// identifier: the GL object name (e.g., texture ID, program ID, FBO ID)
// glEnum: the object type (gX_RHI_TEXTURE, gX_RHI_PROGRAM, gX_RHI_FRAMEBUFFER, gX_RHI_BUFFER, etc.)
// label: a human-readable name (up to 256 chars); NULL/empty gets a
//        gX_<kind>_<id> fallback in non-lean builds.
gX_I0 gX_RHI_Debug_Label(gX_U32 identifier, gX_U32 glEnum, const gX_I8 *label);

// ─── Error hints ───
//opencode: error-hint table - maps an error/GLSL message to one actionable
//   hint string (or NULL). Shared by the GL callback, the shader compile
//   logs and the validate warnings so every error carries its recipe.
//   First substring match wins; matching is case-sensitive (GL/NVIDIA and
//   GLSL messages have stable case). Extend in rhi_debug.c, document in
//   docs/error_hints.md.
const gX_I8 *gX_RHI_Hint_For(const gX_I8 *message);

#ifdef __cplusplus
}
#endif

#endif
