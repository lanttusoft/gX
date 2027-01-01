/**********************************************************************************************
*
*   [gX: src/rhi/rhi_validate.h]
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


//opencode: RHI Validation — per-draw GL state validation for debugging.
//   Catches silent state bugs (program=0, incomplete FBO, viewport mismatch,
//   unbound textures, NaN uniforms) before they produce garbage output.
//   All checks are guarded by a global enable flag — zero overhead when off.
#ifndef RHI_VALIDATE_H
#define RHI_VALIDATE_H

#include "../common/types.h"

#ifdef __cplusplus
extern "C" {
#endif

// ─── Global enable flag (toggled from ImGui) ───
// Set to 1 to enable per-draw validation; 0 to skip all checks.
extern gX_I1 g_rhiValidateEnabled;
//ai: GX-I171 — opt-in strict mode. Validation still logs by default; with
//    strict set, PreDraw returns 0 and the draw wrappers skip the submission.
extern gX_I1 g_rhiValidateStrict;
//ai: GX-I171 — sampler checks are a separate opt-in: an active sampler whose
//    shader path is gated off is legitimately parked on an unbound unit.
#ifndef GX_LEAN_RELEASE
extern gX_I1 g_rhiValidateSamplers;
//ai: GX-I171 — compute resources can be conditionally unbound under a shader
//    gate, so dispatch preflight is a separate opt-in too.
extern gX_I1 g_rhiValidateCompute;
#endif

// ─── NaN injection (for testing detection) ───
//   Sets all float/vector/matrix uniforms in the given program to NaN with
//   the matching glUniform* type, restoring the previous program. Only runs
//   when g_rhiValidateEnabled is 1. Debug-only.
#ifndef GX_LEAN_RELEASE
gX_I0 gX_RHI_Validate_InjectNaN(gX_U32 program);
//ai: GX-I108 — enumerate real active sampler uniforms and their linked units.
gX_I0 gX_RHI_DumpProgramSamplers(const gX_I8 *label, gX_U32 program);
#else
#define gX_RHI_Validate_InjectNaN(program) ((void)0)
#define gX_RHI_DumpProgramSamplers(label, program) ((void)0)
#endif

// ─── Per-draw validation — call before every glDrawArrays/Elements ───
// Validates: current program, FBO completeness, viewport vs FBO size,
//   bound texture validity, sampler target/format compatibility and current
//   GL error state.
// Returns 1 to continue. Logs all issues at WARNING; returns 0 only when
// g_rhiValidateStrict is set and a check failed.
gX_I1 gX_RHI_Validate_PreDraw(const gX_I8 *label);

//ai: P1-4 — monotonic count of draws actually skipped by validation. Shadow
//    producers snapshot it around one layer/face and publish only when the
//    layer produced no rejected submissions.
gX_U32 gX_RHI_Validate_DrawRejects(void);
//[ai: idea=GX-I364] monotonic count of pending GL errors observed by validation.
gX_U32 gX_RHI_Validate_PendingErrors(void);
#ifndef GX_LEAN_RELEASE
//ai: GX-I212 P1 — monotonic raw-mesh submission reject count and diagnostic
//    one-shot reject for capture-acceptance recovery tests.
gX_U32 gX_RHI_RawDrawRejects(void);
gX_I0 gX_RHI_RejectNextRawDraw(gX_I0);
gX_I0 gX_RHI_ClearNextRawDrawReject(gX_I0);
#endif

//ai: GX-I171 — sampler/target/format checks are debug-only. The cache is
//    invalidated by RHI texture/sampler binds, sampler-uniform uploads and
//    program deletion, so a clean state is not re-queried on every draw.
#ifndef GX_LEAN_RELEASE
gX_I1 gX_RHI_Validate_Samplers(const gX_I8 *label);
gX_I0 gX_RHI_Validate_SamplerDirty(void);
gX_I0 gX_RHI_Validate_SamplerUniformChanged(gX_I32 location, gX_I32 count);
gX_I0 gX_RHI_Validate_ProgramDeleted(gX_U32 program);
//ai: GX-I171 — pre-dispatch SSBO/image binding and size preflight.
gX_I1 gX_RHI_Validate_Compute(const gX_I8 *label);
#else
#define gX_RHI_Validate_Samplers(label) ((gX_I1)1)
#define gX_RHI_Validate_SamplerDirty() ((void)0)
#define gX_RHI_Validate_SamplerUniformChanged(location, count) ((void)0)
#define gX_RHI_Validate_ProgramDeleted(program) ((void)0)
#define gX_RHI_Validate_Compute(label) ((gX_I1)1)
#endif

// ─── NaN check on float uniform uploads ───
// Returns 1 if any component is NaN (not-a-number).
gX_I1 gX_RHI_Validate_IsNaN(gX_F32 value);
gX_I1 gX_RHI_Validate_IsNaNv(const gX_F32 *values, gX_U32 count);

#ifdef __cplusplus
}
#endif

#endif
