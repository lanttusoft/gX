/**********************************************************************************************
*
*   [gX: src/main_tests.c]
*   Test runner
*
*   Copyright (c) 2026 lanttu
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


#include "common/platform.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <time.h>
#include <unistd.h>
#if !defined(_WIN32)
#include <sys/stat.h>
#endif

#include "common/admission.h"
#include "common/alloc.h"
#include "common/error.h"
#include "common/hashmap.h"
#include "common/heap.h"
#include "common/log.h"
#include "common/json_escape.h"
#include "common/msg.h"
#include "common/path.h"
#include "common/profiler.h"
#include "common/utils.h"
#include "common/utils/shader.h"
#include "common/threading.h"
#include "rhi/rhi_fbo.h"
#include "rhi/rhi_tex.h"
#include "rhi/rhi_event_log.h"
#include "rhi/rhi_matrix.h"
#include "gxmath/matrix.h"
#include "common/types/3d.h"
#include "resource/resource.h"
#include "module/module.h"
#include "module/devcube_phase.h"
#include "common/marshal/json_impl.h"
#include "gui/element/textinput.h"
#include "common/shader_compiler.h"
#include "common/hardware.h"
#include "common/polisher.h"

#include "gui/css.h"
#include "gui/canvas.h"
#include "gui/element/struct.h"
#include "gui/element/element.h"
#include "gui/gui.h"
#include "gui/markup.h"
#include "tools/editor/editor_commands.h"
#include "tools/editor/editor_documents.h"
#include "tools/editor/editor_modal.h"
#include "tools/tools.h"
#include "tools/agent/agent_protocol.h"
#include "gui/style.h"
#include "gui/binding.h"
#include "gui/builder.h"
#include "gui/layout.h"
#include "gui/enum.h"
#include "gui/templates/template_registry.h"
#include "gui/templates/element_template_registry.h"
#include "gxmath/constants.h"
#include "input.h"
#include "camera.h"
#include "common/enum.h"
#include "settings.h"
#include "wrappers/model.h"
#include "wrappers/file.h"
#include "wrappers/text.h"
#include "wrappers/camera.h"
#include "wrappers/input.h"
#include "wrappers/drawing.h"
#include "wrappers/wrappers_gl.h"

//[ai: idea=GX-I269] C unit-test registration uses the normal gX_Tests runner
//    near EOF; this GX_LEAN_RELEASE branch is a stub. Python CPU admission
//    tests are registered in scripts/fixtures/check_cpu_tests.txt.
//opencode: release-lean guard — the unit-test suite is a development gate
//   (make check runs it on the Debug build); Release keeps only a stub so the
//   runner and its reachable helpers stay out of the payload. The other test
//   translation units become unreachable and are dropped by --gc-sections.
#ifdef GX_LEAN_RELEASE
gX_I32 gX_Tests(gX_I0) {
    gX_TraceLog(gX_LOG_NOTICE,
        "TESTS: not built into this release (use a Debug build)");
    return 0;
}
#else
//opencode: per-process temp path — parallel suite instances (concurrent audit
//   captures) must not clobber each other's round-trip files.
static gX_I0 gX_Tests_TempPath(const gX_I8 *name, gX_I8 *out, size_t size)
{
    snprintf((char *)out, size, "/tmp/gx_test_%ld_%s", (long)getpid(), name);
}

//ai: long capture roots must keep the full path and the .png suffix; the old
//   fixed 128-byte writer truncated both.
static gX_I32 gX_Tests_ScreenshotPath(gX_I0)
{
    gX_I8 previous[512];
    const gX_I8 *current = getenv("GX_SCREENSHOT_DIR");
    gX_I1 hadPrevious = current != NULL;
    if (current) snprintf((char *)previous, sizeof(previous), "%s", (const char *)current);
    gX_I8 longDir[320];
    for (gX_I32 i = 0; i < 300; i++) longDir[i] = 'a';
    longDir[300] = '\0';
    gX_I8 path[1024];
    setenv("GX_SCREENSHOT_DIR", (const char *)longDir, 1);
    gX_Text_ScreenshotEx(path, sizeof(path));
    gX_I32 errors = 0;
    size_t length = strlen((const char *)path);
    if (strncmp((const char *)path, (const char *)longDir, 300) != 0)
    {
        gX_TraceLog(gX_LOG_INFO, "SCREENSHOT PATH: directory truncated: %s", path);
        errors++;
    }
    if (length < 4 || strcmp((const char *)path + length - 4, ".png") != 0)
    {
        gX_TraceLog(gX_LOG_INFO, "SCREENSHOT PATH: suffix lost: %s", path);
        errors++;
    }
    if (hadPrevious) setenv("GX_SCREENSHOT_DIR", (const char *)previous, 1);
    else unsetenv("GX_SCREENSHOT_DIR");
    return errors;
}

extern gX_I0 gX_GUI_Test_Dock_RTs_WindowSize(gX_I0);
extern gX_I32 gX_Tools_Editor_TestInputCapture(gX_I0);
extern gX_I32 gX_Tools_Editor_TestSnapshotRoundTrip(gX_I0);
//[ai: idea=GX-I294] headless editor regression hooks.
extern gX_I32 gX_Tools_Editor_TestHistoryIsolation(gX_I0);
extern gX_I32 gX_Tools_Editor_TestSaveIsolation(gX_I0);
//[ai: idea=GX-I300] Properties persistence, duplicate safety and ImGui scope lifecycle hook.
extern gX_I32 gX_Tools_Editor_TestElementLifecycle(gX_I0);
extern gX_I32 gX_Tools_Editor_TestRetargetIsolation(gX_I0);
extern gX_I32 gX_Tools_Editor_TestTransformAlignment(gX_I0);
extern gX_I32 gX_Tools_Editor_TestReloadCapture(gX_I0);
//[ai: idea=GX-I294] headless theme reload/transaction regression hooks.
extern gX_I0 gX_GUI_Style_TestForceReloadCheck(gX_I0);
//[ai: idea=GX-I343] headless CSS reload regression hook.
extern gX_I0 gX_GUI_CSS_TestForceReloadCheck(gX_I0);
extern gX_I0 gX_Tools_Theme_Open(const gX_I8 *themePath);
extern gX_I32 gX_Tools_Theme_TestReload(const gX_I8 *path);
extern gX_I32 gX_Tools_Theme_TestDirty(gX_I0);
extern gX_I32 gX_Tools_Theme_TestBaseline(const gX_I8 *key, gX_U8 *out, gX_U32 cap);
//[ai: idea=GX-I295] headless medium-fix regression hooks.
extern gX_I32 gX_Tools_Theme_TestEditColor(const gX_I8 *key,
    gX_U32 r, gX_U32 g, gX_U32 b, gX_U32 a);
extern gX_I32 gX_Tools_Theme_TestSave(const gX_I8 *path);
extern gX_I32 gX_Tools_Theme_TestResetAll(gX_I0);
extern gX_I32 gX_Tools_Theme_TestUndo(gX_I0);
extern gX_I32 gX_Tools_Theme_TestRedo(gX_I0);
extern const gX_I8 *gX_Tools_Theme_TestPath(gX_I0);
extern gX_I0 gX_GUI_Test_ResolveAndPick(gX_I0);
//[ai: idea=GX-I303] headless helper for toast refresh decision.
extern gX_I1 gX_GUI_Test_ToastNeedsRefresh(gX_I1 wasVisible,
    const gX_I8 *previous, const gX_I8 *current);
//[ai: idea=GX-I303] headless helper for outgoing transition focus-input gate.
extern gX_I1 gX_GUI_Test_KeyboardFocusInputAllowed(gX_I0);
//[ai: idea=GX-I304] headless controls for focus admission, scroll ownership and renderer-direct modal order.
extern gX_I1 gX_GUI_Test_FocusCycle(gX_I1 previous);
extern gX_I0 gX_GUI_Test_PruneClippedFocus(gX_I0);
extern gX_I0 gX_GUI_Test_ScrollListSeed(gX_GUI_Canvas *canvas,
    gX_I32 *scrollPtr, gX_I32 totalItems, gX_I32 visibleItems,
    gX_Rectangle listRect, gX_Rectangle thumbRect);
extern gX_U32 gX_GUI_Test_ScrollListCountForCanvas(const gX_GUI_Canvas *canvas);
extern gX_I1 gX_GUI_Test_ScrollListDragging(const gX_GUI_Canvas *canvas,
    const gX_I32 *scrollPtr);
//[ai: idea=GX-I344] construction-capacity and registration-field witnesses.
extern gX_I0 gX_Input_Test_ApplyVirtualKey(gX_I0);
extern gX_U32 gX_GUI_Test_ScrollListCapacity(gX_I0);
extern gX_U32 gX_GUI_Test_ScrollListRegistryCount(gX_I0);
extern gX_I32 gX_GUI_Test_ScrollListTotalItems(const gX_GUI_Canvas *canvas,
    const gX_I32 *scrollPtr);
extern gX_I1 gX_FrameTime_TestSimulationActive(gX_I0);
#if gX_ENABLE_RENDERER == 1
extern gX_U32 gX_GUI_Test_RendererDirectOrder(gX_U32 *order, gX_U32 maxOrder);
#endif
//[ai: idea=GX-I307] headless controls for template safety (deferred lab close and slider resolver).
extern gX_I0 gX_GUI_Template_Lab_Back(gX_I0 *arg);
extern gX_I1 gX_GUI_Template_Lab_RequestClose(gX_I32 templateID);
extern gX_I1 gX_GUI_Template_Lab_RequestActiveClose(gX_I0);
extern gX_I32 gX_GUI_Template_TitleGX_ExtrasCardSlot(gX_I32 which);
extern gX_I0 gX_GUI_Template_Lab_FlushPending(gX_I0);
//[ai: idea=GX-I332] headless SDF unload-order witness hooks.
extern gX_I1 gX_GUI_Test_WidgetSDFLoaded(gX_I0);
extern gX_I0 gX_GUI_Test_WidgetSDFForceLoaded(gX_I1 loaded);
extern gX_I0 gX_GUI_Test_WidgetSDFTrackAttach(gX_I1 enabled);
extern gX_U32 gX_GUI_Test_WidgetSDFAttachCalls(gX_I0);
extern gX_I1 gX_GUI_Test_WidgetSDFAttachSawLoaded(gX_I0);
extern gX_I0 gX_FrameTime_SetSimulationOverride(gX_F64 dt);
extern gX_I0 gX_FrameTime_ClearSimulationOverride(gX_I0);
//[ai: idea=GX-I344] headless transition state-machine update host.
extern gX_I0 gX_GUI_Canvas_Transition_Update(gX_GUI_Canvas_Transition *tra);
extern gX_I1 gX_GUI_Test_FocusAdjustSlider(gX_GUI_Element *element,
    gX_I32 direction, gX_I1 coarse);
//[ai: idea=GX-I309] headless reset hook for the ThemLab sample/clarity regression.
extern gX_I0 gX_GUI_Template_ThemLab_ResetState(gX_I0);
//[ai: idea=GX-I321] headless GuiTester fixture witnesses for button and text-commit state.
extern gX_I0 gX_GUI_Template_GuiTester_ResetState(gX_I0);
extern gX_I32 gX_GUI_Template_GuiTester_ButtonState(gX_I0);
extern gX_I32 gX_GUI_Template_GuiTester_CommitCount(gX_I0);
//[ai: idea=GX-I316] headless controls for GuiEditor sync focus retention and directional input parity.
extern gX_I1 gX_GUI_Test_EditorSyncTick(gX_I0);
extern gX_I0 gX_GUI_Test_KeyboardFocusUpdate(gX_I0);
extern gX_I0 gX_GUI_Test_ApplyPendingFocus(gX_I0);

//ai: bounded screen-color-code encoder/decoder and synthetic camera round trip.
gX_I32 gX_Tests_ColorCode(gX_I0);
//opencode: math tests
gX_I32 gX_Tests_Math(gX_I0);
//opencode: math-pass corpus dump (GX_MATH_DUMP=1) — verified by scripts/math_pass.py
gX_I32 gX_Tests_MathDump(gX_I0);
//ai: physics wrapper integration tests (src/physics/physics_tests.c)
gX_I32 gX_Tests_Physics(gX_I0);
//ai: toolgun framework suite (mode state, tool cycling) — headless.
gX_I32 gX_Tests_Toolgun(gX_I0);
//ai: synth engine offline-render tests (src/audio/synth_tests.c)
gX_I32 gX_Tests_Synth(gX_I0);
//ai: procedural SFX pool + mixer/reverb CPU tests (src/audio/sfx_tests.c)
gX_I32 gX_Tests_AudioSFX(gX_I0);
//ai: OPX 8-operator FM engine offline suite (src/audio/opx_tests.c)
gX_I32 gX_Tests_OPX(gX_I0);
//ai: PAD layered ensemble engine offline suite (src/audio/pad_tests.c)
gX_I32 gX_Tests_Pad(gX_I0);
//ai: shared filter core + master filter suite (src/audio/filter_tests.c)
gX_I32 gX_Tests_AudioFilter(gX_I0);
//ai: threading primitives + worker-pool wait contract (src/common/threading_tests.c)
gX_I32 gX_Tests_Threading(gX_I0);

//opencode: background renderer CPU tests (param oscillators, transitions, imgpro)
//   Cluster-gated: renderer/background/tests.c compiles only in full builds.
#if gX_ENABLE_RENDERER == 1
//ai: RHI failure reporting must set a stable code before any GL call; these
//   invalid-argument paths are context-free and permanent admission controls.
static gX_I32 gX_Tests_RHIErrorCodes(gX_I0)
{
    gX_I32 errors = 0;
    gX_Error_Clear();
    if (gX_RHI_Tex_Storage3D(0, 0, 0, 0, 0, 0, 0) != -1) errors++;
    const gX_ErrorInfo *info = gX_Error_Get();
    if (!info || info->code != GX_ERR_INVALID
        || !strstr((const char *)info->message, "invalid texture storage")) errors++;
    gX_Error_Clear();
    if (gX_RHI_Tex_Storage2D(0, 0, 0, 0, 0, 0) != -1) errors++;
    info = gX_Error_Get();
    if (!info || info->code != GX_ERR_INVALID) errors++;
    gX_Error_Clear();
    if (gX_RHI_Tex_Samples(0) != 0) errors++;
    if (gX_Error_Get()->code != GX_ERR_NONE) errors++;
    if (errors == 0) gX_TraceLog(gX_LOG_INFO, "RHI ERROR CODE tests: all passed");
    return errors;
}

//ai: the RHI matrix stack consumes &matrix.m0 (physical layout); the logical
//   row-major array from gX_Matrix_To_F32a16 is a different representation.
static gX_I32 gX_Tests_RHIMatrixLayout(gX_I0)
{
    gX_I32 errors = 0;
    gX_Matrix translate = gX_Matrix_Translate(2.0f,3.0f,5.0f);
    gX_F32a16 logical = gX_Matrix_To_F32a16(translate);
    if (fabsf(logical.v[12] - 2.0f) > 0.0001f
        || fabsf(logical.v[13] - 3.0f) > 0.0001f
        || fabsf(logical.v[14] - 5.0f) > 0.0001f) errors++;
    gX_RHI_Matrix_Mode(GX_RHI_MATRIX_MODELVIEW);
    gX_RHI_Matrix_Push();
    gX_RHI_Matrix_LoadIdentity();
    gX_RHI_Matrix_Mult(&translate.m0);
    gX_Matrix result = gX_RHI_Matrix_GetModelview();
    if (fabsf(result.m12 - 2.0f) > 0.0001f
        || fabsf(result.m13 - 3.0f) > 0.0001f
        || fabsf(result.m14 - 5.0f) > 0.0001f) errors++;
    gX_RHI_Matrix_Pop();
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "RHI MATRIX layout tests: all passed");
    return errors;
}

gX_I32 gX_Tests_Background(gX_I0);
gX_I32 gX_Tests_Raymarch(gX_I0);
//opencode: textwriter parser tests (TXT loader, tags, capacity guards)
gX_I32 gX_Tests_TextWriter(gX_I0);
gX_I32 gX_Tests_Sky(gX_I0);
gX_I32 gX_Tests_PostProcess(gX_I0);
gX_I32 gX_Tests_Battle(gX_I0);
gX_I32 gX_Tests_ScenePhysics(gX_I0);
//ai: impact-audio palette mapping (pure; no world/renderer/audio device)
gX_I32 gX_Tests_SceneImpactSound(gX_I0);
gX_I32 gX_Tests_SceneSynthVis(gX_I0);
gX_I32 gX_Tests_Renderer_SceneTransition(gX_I0);
gX_I32 gX_Tests_FeatureManifest(gX_I0);
#include "renderer/gfx.h"
#include "renderer/gfx/light.h"
#include "renderer/gfx/clusters.h"
#include "renderer/gfx/temporal_history.h"
#include "renderer/gfx/taa.h"
#include "renderer/gfx/view_effect.h"
#include "renderer/gfx/texture.h"
#include "renderer/gfx/color_decode.h"
#include "renderer/gfx/glb_writer.h"
#include "renderer/gfx/glb_loader.h"
#include "gxmath/convert.h"
#endif

//opencode: temporal-history state-machine tests
#if gX_ENABLE_RENDERER == 1
//ai: compare fields rather than padding when checking the Lean temporal-history state contract.
static gX_I1 gX_Tests_TemporalHistory_StateEqual(
    gX_RendererGFX_TemporalHistory Left, gX_RendererGFX_TemporalHistory Right)
{
    return Left.frameIndex == Right.frameIndex && Left.historyValid == Right.historyValid
        && Left.clearPending == Right.clearPending && Left.passActive == Right.passActive
        && Left.parity == Right.parity;
}

//ai: expose the exact counter/flag/loading/pointer witness for a native contract mismatch.
static gX_I32 gX_Tests_TemporalHistory_ContractFailure(const gX_I8 *Stage,
    gX_I32 Frame, gX_U32 Flags, gX_U32 Loaded, gX_U32 Pointers)
{
    gX_TraceLog(gX_LOG_INFO,"TEMPORAL HISTORY contract FAIL: %s frame=%d flags=%u loaded=%u pointers=%u",
        Stage,Frame,Flags,Loaded,Pointers);
    return 1;
}

//ai: exhaust the Boolean guard/state space and signed-boundary witnesses without ever overflowing C.
static gX_I32 gX_Tests_TemporalHistory_ContractMatrix(gX_I0)
{
    const gX_I32 Frames[] = {0,7,2147483646,2147483647};
    gX_RendererGFX_RenderTexture TargetA = {0};
    gX_RendererGFX_RenderTexture TargetB = {0};
    gX_RendererGFX_TemporalHistory Initial = {.clearPending=true};
    gX_RendererGFX_TemporalHistory Initialized = {0};
    gX_RendererGFX_TemporalHistory_Init(&Initialized);
    if (!gX_Tests_TemporalHistory_StateEqual(Initialized,Initial))
        return gX_Tests_TemporalHistory_ContractFailure("init",0,0,0,0);
    gX_U32 BeginCases = 0;
    gX_U32 BackingCases = 0;
    for (gX_U32 FrameCase = 0; FrameCase < 4; FrameCase++)
    {
        for (gX_U32 Flags = 0; Flags < 16; Flags++)
        {
            gX_RendererGFX_TemporalHistory Input = {
                .frameIndex = Frames[FrameCase],.historyValid = (Flags & 1) != 0,
                .clearPending = (Flags & 2) != 0,.passActive = (Flags & 4) != 0,
                .parity = (Flags & 8) != 0};
            gX_RendererGFX_TemporalHistory Actual = Input;
            gX_RendererGFX_TemporalHistory Expected = Input;
            gX_RendererGFX_TemporalHistory_Reset(&Actual);
            if (!gX_Tests_TemporalHistory_StateEqual(Actual,Initial))
                return gX_Tests_TemporalHistory_ContractFailure("reset",Input.frameIndex,Flags,0,0);
            Actual = Input;
            Expected.clearPending = false;
            Expected.historyValid = false;
            gX_RendererGFX_TemporalHistory_MarkCleared(&Actual);
            if (!gX_Tests_TemporalHistory_StateEqual(Actual,Expected))
                return gX_Tests_TemporalHistory_ContractFailure("clear",Input.frameIndex,Flags,0,0);
            Actual = Input;
            Expected = Input;
            if (Input.passActive)
            {
                Expected.frameIndex = Input.frameIndex == 2147483647 ? 0 : Input.frameIndex + 1;
                Expected.historyValid = true;
                Expected.passActive = false;
                Expected.parity = !Input.parity;
            }
            gX_RendererGFX_TemporalHistory_CommitPass(&Actual);
            if (!gX_Tests_TemporalHistory_StateEqual(Actual,Expected)
                || gX_RendererGFX_TemporalHistory_CurrentTarget(&Actual,&TargetA,&TargetB)
                    != (Expected.parity ? &TargetB : &TargetA))
                return gX_Tests_TemporalHistory_ContractFailure("commit",Input.frameIndex,Flags,0,0);
            gX_RendererGFX_TemporalHistory_CommitPass(&Actual);
            if (!gX_Tests_TemporalHistory_StateEqual(Actual,Expected))
                return gX_Tests_TemporalHistory_ContractFailure("double commit",Input.frameIndex,Flags,0,0);
            Actual = Input;
            Expected = Input;
            Expected.passActive = false;
            gX_RendererGFX_TemporalHistory_AbortPass(&Actual);
            gX_RendererGFX_TemporalHistory_CommitPass(&Actual);
            if (!gX_Tests_TemporalHistory_StateEqual(Actual,Expected))
                return gX_Tests_TemporalHistory_ContractFailure("abort then commit",Input.frameIndex,Flags,0,0);
            TargetA.wrapper.rt.id = 1;
            TargetB.wrapper.rt.id = 2;
            TargetA.wrapper.rt.texture.id = 1;
            TargetB.wrapper.rt.texture.id = 2;
            for (gX_U32 Loaded = 0; Loaded < 4; Loaded++)
            {
                TargetA.wrapper.loadingState.loaded = (Loaded & 1) != 0;
                TargetB.wrapper.loadingState.loaded = (Loaded & 2) != 0;
                for (gX_U32 Pointers = 0; Pointers < 16; Pointers++)
                {
                    Actual = Input;
                    Expected = Input;
                    gX_RendererGFX_TemporalHistoryTargets Targets = {&TargetB,&TargetB};
                    gX_I1 Accept = !Input.clearPending && !Input.passActive && Loaded == 3 && Pointers == 15;
                    gX_I1 Accepted = gX_RendererGFX_TemporalHistory_BeginPass(
                        (Pointers & 1) ? &Actual : NULL,(Pointers & 2) ? &TargetA : NULL,
                        (Pointers & 4) ? &TargetB : NULL,(Pointers & 8) ? &Targets : NULL);
                    if (Accept) Expected.passActive = true;
                    if (Accepted != Accept || !gX_Tests_TemporalHistory_StateEqual(Actual,Expected)
                        || Targets.read != (Accept ? (Input.parity ? &TargetB : &TargetA) : &TargetB)
                        || Targets.write != (Accept ? (Input.parity ? &TargetA : &TargetB) : &TargetB))
                        return gX_Tests_TemporalHistory_ContractFailure("begin",Input.frameIndex,Flags,Loaded,Pointers);
                    BeginCases++;
                }
            }
            TargetA.wrapper.loadingState.loaded = true;
            TargetB.wrapper.loadingState.loaded = true;
            for (gX_U32 Backing = 0; Backing < 81; Backing++)
            {
                TargetA.wrapper.rt.id = Backing % 3;
                TargetB.wrapper.rt.id = (Backing / 3) % 3;
                TargetA.wrapper.rt.texture.id = (Backing / 9) % 3;
                TargetB.wrapper.rt.texture.id = (Backing / 27) % 3;
                Actual = Input;
                Expected = Input;
                gX_RendererGFX_TemporalHistoryTargets Targets = {&TargetB,&TargetB};
                gX_I1 Accept = !Input.clearPending && !Input.passActive
                    && TargetA.wrapper.rt.id && TargetB.wrapper.rt.id
                    && TargetA.wrapper.rt.texture.id && TargetB.wrapper.rt.texture.id
                    && TargetA.wrapper.rt.id != TargetB.wrapper.rt.id
                    && TargetA.wrapper.rt.texture.id != TargetB.wrapper.rt.texture.id;
                gX_I1 Accepted = gX_RendererGFX_TemporalHistory_BeginPass(&Actual,&TargetA,&TargetB,&Targets);
                if (Accept) Expected.passActive = true;
                if (Accepted != Accept || !gX_Tests_TemporalHistory_StateEqual(Actual,Expected)
                    || Targets.read != (Accept ? (Input.parity ? &TargetB : &TargetA) : &TargetB)
                    || Targets.write != (Accept ? (Input.parity ? &TargetA : &TargetB) : &TargetB))
                    return gX_Tests_TemporalHistory_ContractFailure("backing",Input.frameIndex,Flags,Backing,15);
                BackingCases++;
            }
        }
    }
    gX_RendererGFX_TemporalHistory History = Initial;
    History.frameIndex = 2147483647;
    gX_RendererGFX_TemporalHistory_CommitPass(&History);
    if (History.frameIndex != 2147483647)
        return gX_Tests_TemporalHistory_ContractFailure("idle signed maximum",History.frameIndex,0,0,0);
    gX_RendererGFX_TemporalHistory_Init(NULL);
    gX_RendererGFX_TemporalHistory_Reset(NULL);
    gX_RendererGFX_TemporalHistory_MarkCleared(NULL);
    gX_RendererGFX_TemporalHistory_AbortPass(NULL);
    gX_RendererGFX_TemporalHistory_CommitPass(NULL);
    if (gX_RendererGFX_TemporalHistory_NeedsClear(NULL)
        || gX_RendererGFX_TemporalHistory_FrameIndex(NULL) != 0
        || gX_RendererGFX_TemporalHistory_CurrentTarget(NULL,&TargetA,&TargetB) != &TargetA)
        return gX_Tests_TemporalHistory_ContractFailure("null queries",0,0,0,0);
    History = Initial;
    gX_RendererGFX_TemporalHistory_MarkCleared(&History);
    TargetA.wrapper.loadingState.loaded = true;
    TargetA.wrapper.rt.id = 1;
    TargetA.wrapper.rt.texture.id = 1;
    gX_RendererGFX_TemporalHistory Before = History;
    gX_RendererGFX_TemporalHistoryTargets Targets = {&TargetB,&TargetB};
    if (gX_RendererGFX_TemporalHistory_BeginPass(&History,&TargetA,&TargetA,&Targets)
        || !gX_Tests_TemporalHistory_StateEqual(History,Before)
        || Targets.read != &TargetB || Targets.write != &TargetB)
        return gX_Tests_TemporalHistory_ContractFailure("same wrapper rejection",0,0,0,0);
    gX_TraceLog(gX_LOG_INFO,"TEMPORAL HISTORY contract matrix: %u begin and %u backing cases passed",BeginCases,BackingCases);
    return 0;
}

static gX_I32 gX_Tests_TemporalHistory(gX_I0) {
    gX_I32 errors = 0;
    gX_RendererGFX_TemporalHistory history = {0};
    gX_RendererGFX_RenderTexture targetA = {0};
    gX_RendererGFX_RenderTexture targetB = {0};
    gX_RendererGFX_TemporalHistoryTargets targets = {0};
    targetA.wrapper.loadingState.loaded = true;
    targetB.wrapper.loadingState.loaded = true;
    targetA.wrapper.rt.id = 1;
    targetB.wrapper.rt.id = 2;
    targetA.wrapper.rt.texture.id = 1;
    targetB.wrapper.rt.texture.id = 2;

    gX_RendererGFX_TemporalHistory_Init(&history);
    if (!gX_RendererGFX_TemporalHistory_NeedsClear(&history)
        || gX_RendererGFX_TemporalHistory_FrameIndex(&history) != 0
        || gX_RendererGFX_TemporalHistory_BeginPass(
            &history, &targetA, &targetB, &targets)) {
        gX_TraceLog(gX_LOG_INFO, "TEMPORAL HISTORY 1 FAIL: initial state");
        errors++;
    }

    gX_RendererGFX_TemporalHistory_MarkCleared(&history);
    if (gX_RendererGFX_TemporalHistory_NeedsClear(&history)
        || !gX_RendererGFX_TemporalHistory_BeginPass(
            &history, &targetA, &targetB, &targets)
        || targets.read != &targetA || targets.write != &targetB) {
        gX_TraceLog(gX_LOG_INFO, "TEMPORAL HISTORY 2 FAIL: first target pair");
        errors++;
    }
    gX_RendererGFX_TemporalHistory_CommitPass(&history);
    if (gX_RendererGFX_TemporalHistory_FrameIndex(&history) != 1
        || !history.historyValid
        || gX_RendererGFX_TemporalHistory_CurrentTarget(
            &history, &targetA, &targetB) != &targetB) {
        gX_TraceLog(gX_LOG_INFO, "TEMPORAL HISTORY 3 FAIL: commit state");
        errors++;
    }

    if (!gX_RendererGFX_TemporalHistory_BeginPass(
            &history, &targetA, &targetB, &targets)
        || targets.read != &targetB || targets.write != &targetA) {
        gX_TraceLog(gX_LOG_INFO, "TEMPORAL HISTORY 4 FAIL: swapped target pair");
        errors++;
    }
    gX_RendererGFX_TemporalHistory_AbortPass(&history);
    if (gX_RendererGFX_TemporalHistory_FrameIndex(&history) != 1
        || gX_RendererGFX_TemporalHistory_CurrentTarget(
            &history, &targetA, &targetB) != &targetB) {
        gX_TraceLog(gX_LOG_INFO, "TEMPORAL HISTORY 5 FAIL: abort changed state");
        errors++;
    }

    gX_RendererGFX_TemporalHistory_Reset(&history);
    if (!gX_RendererGFX_TemporalHistory_NeedsClear(&history)
        || history.historyValid
        || gX_RendererGFX_TemporalHistory_FrameIndex(&history) != 0
        || gX_RendererGFX_TemporalHistory_CurrentTarget(
            &history, &targetA, &targetB) != &targetA) {
        gX_TraceLog(gX_LOG_INFO, "TEMPORAL HISTORY 6 FAIL: reset state");
        errors++;
    }
    errors += gX_Tests_TemporalHistory_ContractMatrix();
    if (errors == 0) gX_TraceLog(gX_LOG_INFO, "TEMPORAL HISTORY tests: all passed");
    return errors;
}

//ai: TAA weights are authored at 60 Hz. These cases pin the frame-time
//   conversion and its dt/base clamps so a fixed per-frame weight cannot return.
static gX_I32 gX_Tests_TAA(gX_I0)
{
    gX_I32 errors = 0;
    const gX_F32 tolerance = 1.0e-5f;
    struct { gX_F32 base; gX_F32 dt; gX_F32 expected; const gX_I8 *label; }
    cases[] = {
        {0.95f, 1.0f / 60.0f, 0.9500000f, "60 Hz static floor"},
        {0.95f, 1.0f / 30.0f, 0.9025000f, "30 Hz static floor"},
        {0.95f, 1.0f / 120.0f, 0.9746794f, "120 Hz static floor"},
        {0.95f, 1.0f / 240.0f, 0.9872585f, "240 Hz static floor"},
        {0.85f, 1.0f / 60.0f, 0.8500000f, "60 Hz authored"},
        {0.85f, 1.0f / 30.0f, 0.7225000f, "30 Hz authored"},
        {0.85f, 1.0f / 120.0f, 0.9219544f, "120 Hz authored"},
        {0.85f, 1.0f / 240.0f, 0.9601846f, "240 Hz authored"},
        {0.95f, 0.0f, 0.9500000f, "zero dt"},
        {0.95f, -1.0f, 0.9500000f, "negative dt"},
        {0.95f, NAN, 0.9500000f, "nan dt"},
        {0.95f, 1.0f / 1000.0f, 0.9872590f, "high-rate clamp"},
        {0.95f, 0.2f, 0.8145063f, "low-rate clamp"},
        {NAN, 1.0f / 60.0f, 0.8500000f, "nan base"},
        {1.5f, 1.0f / 60.0f, 0.9990000f, "high base clamp"},
        {-0.5f, 1.0f / 60.0f, 0.0000000f, "low base clamp"},
    };
    for (gX_U32 index = 0; index < sizeof(cases) / sizeof(cases[0]); index++)
    {
        gX_F32 actual = gX_RendererGFX_TAA_TimeCorrect(cases[index].base,
            cases[index].dt);
        if (fabsf(actual - cases[index].expected) > tolerance)
        {
            gX_TraceLog(gX_LOG_INFO,
                "TAA TIME %s FAIL: expected %.7f got %.7f",
                cases[index].label, cases[index].expected, actual);
            errors++;
        }
    }
    gX_RendererGFX_TAA_Reset(NULL);
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "TAA TIME tests: all passed");
    return errors;
}

//ai: texture identity is pure path normalization; the registry stores this
//    canonical form so duplicate runtime assets share one heap entry.
static gX_I32 gX_Tests_TexturePath(gX_I0)
{
    gX_I32 errors = 0;
    struct { const gX_I8 *input; const gX_I8 *expected; gX_I32 ok; } cases[] = {
        {"res/texture/a.png", "res/texture/a.png", 0},
        {"./res//texture/./a.png", "res/texture/a.png", 0},
        {"res\\texture\\a.png", "res/texture/a.png", 0},
        {"res/texture/sub/../a.png", "res/texture/a.png", 0},
        {"/res//texture/../a.png", "/res/a.png", 0},
        {"../texture/a.png", "../texture/a.png", 0},
        {"../../a.png", "../../a.png", 0},
        {"res/../../a.png", "../a.png", 0},
        {"", "", -1},
    };
    for (gX_U32 index = 0; index < sizeof(cases) / sizeof(cases[0]); index++)
    {
        gX_I8 output[512] = {0};
        gX_I32 result = gX_RendererGFX_Texture_CanonicalPath(
            cases[index].input, output, sizeof(output));
        if (result != cases[index].ok
            || (result == 0 && strcmp(output, cases[index].expected) != 0))
        {
            gX_TraceLog(gX_LOG_INFO,
                "TEXTURE PATH FAIL: '%s' -> '%s' (result=%d)",
                cases[index].input, output, result);
            errors++;
        }
    }
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "TEXTURE PATH tests: all passed");
    return errors;
}

//ai: heap-backed registry checks use a private, backend-free texture heap.
static gX_I32 gX_Tests_TextureRegistry(gX_I0)
{
    gX_I32 errors = 0;
    gX_RendererGFX *gfx = calloc(1, sizeof(*gfx));
    if (!gfx) return 1;
    gX_Heap_SetBlockSize(&gfx->textures, (gX_U32)sizeof(gX_RendererGFX_Texture));
    if (gX_Heap_Init(&gfx->textures) != 0)
    {
        free(gfx);
        return 1;
    }
    gX_I32 first = gX_RendererGFX_Texture_Add(gfx,
        "res/texture/registry.png");
    gX_I32 second = gX_RendererGFX_Texture_Add(gfx,
        "./res//texture/../texture/registry.png");
    gX_I32 third = gX_RendererGFX_Texture_Add(gfx,
        "res/texture/registry.png");
    if (first < 0 || first != second || first != third) errors++;
    gX_RendererGFX_Texture *texture = gX_Heap_SeekPtr_Index(&gfx->textures,
        (gX_U32)(first < 0 ? 0 : first));
    if (!texture || texture->refCount != 3) errors++;
    if (gX_RendererGFX_Texture_Retain(gfx, first) != 4) errors++;
    if (gX_RendererGFX_Texture_Release(gfx, first) != 3) errors++;
    if (gX_RendererGFX_Texture_Release(gfx, first) != 2) errors++;
    if (gX_RendererGFX_Texture_Release(gfx, first) != 1) errors++;
    if (gX_RendererGFX_Texture_Release(gfx, first) != 0) errors++;
    if (gX_RendererGFX_Texture_Find(gfx, "res/texture/registry.png") >= 0)
        errors++;
    gX_U32 heapBefore = gfx->textures.amount;
    gX_U32 pathCapacity = (gX_U32)sizeof(((gX_RendererGFX_Texture *)0)->wrapper.path);
    gX_I8 longPath[192];
    memset(longPath, 'a', pathCapacity);
    longPath[pathCapacity] = 0;
    if (gX_RendererGFX_Texture_Add(gfx, longPath) != -1) errors++;
    if (gfx->textures.amount != heapBefore) errors++;
    longPath[pathCapacity - 1] = 0;
    gX_I32 fits = gX_RendererGFX_Texture_Add(gfx, longPath);
    if (fits < 0) errors++;
    else if (gX_RendererGFX_Texture_Release(gfx, fits) != 0) errors++;
    gX_Heap_DeInit(&gfx->textures);
    free(gfx);
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "TEXTURE REGISTRY tests: all passed");
    return errors;
}

//ai: GX-I112 C4 — a zero base/tint is authored black, not a missing-value
//    sentinel; white remains the identity default.
static gX_I32 gX_Tests_AlbedoBlackContract(gX_I0)
{
    gX_I32 errors = 0;
    gX_Color black = {0, 0, 0, 255};
    gX_Color white = {255, 255, 255, 255};
    gX_Color nearBlack = {1, 1, 1, 255};
    gX_Color result = gX_RendererGFX_AlbedoTint_Apply(black, 1.0f, white);
    if (result.r != 0 || result.g != 0 || result.b != 0 || result.a != 255)
        errors++;
    result = gX_RendererGFX_AlbedoTint_Apply(white, 1.0f, black);
    if (result.r != 0 || result.g != 0 || result.b != 0 || result.a != 255)
        errors++;
    result = gX_RendererGFX_AlbedoTint_Apply(white, 1.0f, white);
    if (result.r != 255 || result.g != 255 || result.b != 255
        || result.a != 255) errors++;
    result = gX_RendererGFX_AlbedoTint_Apply(white, 1.0f, nearBlack);
    if (result.r != 1 || result.g != 1 || result.b != 1) errors++;
    result = gX_RendererGFX_AlbedoTint_Apply(
        (gX_Color){10, 20, 30, 128}, 1.0f, black);
    if (result.a != 128) errors++;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO,
            "ALBEDO BLACK tests: all passed (zero is valid, alpha preserved)");
    return errors;
}

//ai: GX-I112 C1 — color/data map roles and exact IEC sRGB known answers.
static gX_I32 gX_Tests_ColorDecodeContract(gX_I0)
{
    gX_I32 errors = 0;
    const gX_I32 colorMaps[] = {
        gX_MATERIAL_MAP_ALBEDO,
        gX_MATERIAL_MAP_EMISSION,
    };
    const gX_I32 dataMaps[] = {
        gX_MATERIAL_MAP_METALNESS,
        gX_MATERIAL_MAP_NORMAL,
        gX_MATERIAL_MAP_ROUGHNESS,
        gX_MATERIAL_MAP_OCCLUSION,
        gX_MATERIAL_MAP_HEIGHT,
        gX_MATERIAL_MAP_CUBEMAP,
        gX_MATERIAL_MAP_IRRADIANCE,
        gX_MATERIAL_MAP_PREFILTER,
        gX_MATERIAL_MAP_BRDF,
    };
    for (gX_U32 index = 0;
         index < sizeof(colorMaps) / sizeof(colorMaps[0]); index++) {
        if (!gX_RendererGFX_Texture_MapUsesColorDecode(colorMaps[index]))
            errors++;
    }
    for (gX_U32 index = 0;
         index < sizeof(dataMaps) / sizeof(dataMaps[0]); index++) {
        if (gX_RendererGFX_Texture_MapUsesColorDecode(dataMaps[index]))
            errors++;
    }
    if (gX_RHI_SRGB8_ALPHA8 != 0x8C43) errors++;
    if (fabsf(gX_F32_Convert_SRGB2Linear(0.0f)) > 1.0e-7f) errors++;
    if (fabsf(gX_F32_Convert_SRGB2Linear(1.0f) - 1.0f) > 1.0e-6f) errors++;
    if (fabsf(gX_F32_Convert_SRGB2Linear(128.0f / 255.0f)
        - 0.215860531f) > 2.0e-6f) errors++;
    if (fabsf(gX_F32_Convert_Linear2SRGB(0.215860531f)
        - 128.0f / 255.0f) > 2.0e-6f) errors++;
    if (fabsf(gX_F32_Convert_Linear2SRGB(1.0f) - 1.0f) > 1.0e-6f) errors++;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO,
            "COLOR DECODE tests: all passed (color/data roles + IEC sRGB)");
    return errors;
}

//opencode: pure point-light path checks run headless without a GL context.
static gX_I32 gX_Tests_LightOrbit(gX_I0) {
    gX_I32 errors = 0;
    gX_RendererGFX_Light light = {0};
    gX_RendererGFX_Light_Init(&light);
    light.type = 1;
    light.orbitEnabled = 1;
    light.orbitPlane = 1;
    light.orbitCenter = (gX_F32v3){3.0f, 4.0f, 5.0f};
    light.orbitRadius = 2.0f;
    light.orbitSpeed = 360.0f;
    light.orbitLoop = 1;
    gX_RendererGFX_Light_Orbit_Update(&light, 0.25);
    if (fabsf(light.pos.x - 3.0f) > 0.001f
        || fabsf(light.pos.y - 4.0f) > 0.001f
        || fabsf(light.pos.z - 7.0f) > 0.001f
        || fabs(light.orbitElapsed - 0.25) > 0.000001) errors++;
    light.orbitPlane = 0;
    light.orbitElapsed = 0.0;
    gX_RendererGFX_Light_Orbit_Update(&light, 0.25);
    if (fabsf(light.pos.x - 3.0f) > 0.001f
        || fabsf(light.pos.y - 6.0f) > 0.001f
        || fabsf(light.pos.z - 5.0f) > 0.001f) errors++;
    gX_F32v3 pausedPosition = light.pos;
    light.orbitPaused = 1;
    gX_RendererGFX_Light_Orbit_Update(&light, 0.25);
    if (fabsf(light.pos.x - pausedPosition.x) > 0.001f
        || fabsf(light.pos.y - pausedPosition.y) > 0.001f
        || fabsf(light.pos.z - pausedPosition.z) > 0.001f
        || fabs(light.orbitElapsed - 0.25) > 0.000001) errors++;
    light.orbitEnabled = 0;
    light.pos = (gX_F32v3){9.0f, 8.0f, 7.0f};
    gX_RendererGFX_Light_Orbit_Update(&light, 0.25);
    if (fabsf(light.pos.x - 9.0f) > 0.001f
        || fabsf(light.pos.y - 8.0f) > 0.001f
        || fabsf(light.pos.z - 7.0f) > 0.001f) errors++;
    light.orbitEnabled = 1;
    light.orbitPaused = 0;
    light.orbitLoop = 0;
    light.orbitElapsed = 0.0;
    light.orbitSpeed = 720.0f;
    gX_RendererGFX_Light_Orbit_Update(&light, 0.25);
    if (light.orbitPaused || fabs(light.orbitElapsed - 0.25) > 0.000001) errors++;
    gX_RendererGFX_Light_Orbit_Update(&light, 0.25);
    if (!light.orbitPaused || fabs(light.orbitElapsed - 0.5) > 0.000001
        || fabsf(light.pos.x - light.orbitCenter.x - light.orbitRadius) > 0.001f)
        errors++;
    gX_TraceLog(errors == 0 ? gX_LOG_INFO : gX_LOG_ERROR,
        "GFX LIGHT ORBIT tests: %s", errors == 0 ? "all passed" : "failed");
    return errors;
}
#endif

//[ai: idea=GX-I263, reason="display-free hierarchy, recursive self-time and rolling stats controls"]
static gX_I0 gX_Tests_ProfilerDelay(gX_U64 micro)
{
    struct timespec start;
    struct timespec now;
    gX_U64 startNs;
    gX_U64 nowNs;
    clock_gettime(CLOCK_MONOTONIC, &start);
    startNs = (gX_U64)start.tv_sec * 1000000000ull + (gX_U64)start.tv_nsec;
    do {
        clock_gettime(CLOCK_MONOTONIC, &now);
        nowNs = (gX_U64)now.tv_sec * 1000000000ull + (gX_U64)now.tv_nsec;
    } while (nowNs - startNs < micro * 1000ull);
}

static gX_I32 gX_Tests_ProfilerLookup(const gX_I8 *name)
{
    for (gX_U32 i = 0; i < gX_Profiler_EntryCount(); i++) {
        const gX_ProfilerEntry *entry = gX_Profiler_Entry(i);
        if (entry && strcmp((const char *)entry->name,
                (const char *)name) == 0)
            return (gX_I32)i;
    }
    return -1;
}

static gX_I32 gX_Tests_Profiler(gX_I0)
{
    gX_I32 errors = 0;
    gX_I32 sectionIndex;
    gX_I32 phaseIndex;
    gX_I32 parentIndex;
    gX_I32 childIndex;
    gX_I32 recIndex;
    gX_I32 recPhaseIndex;
    const gX_ProfilerEntry *entry;
    gX_Profiler_Shutdown();
    gX_Profiler_Reset();
    for (gX_I32 frame = 0; frame < 5; frame++) {
        GX_PROFILE_SECTION_BEGIN("section:test");
        gX_Profiler_PhaseBegin("phase:one");
        gX_Profiler_ZoneBegin("zone:parent");
        gX_Profiler_ZoneBegin("zone:child");
        gX_Tests_ProfilerDelay((gX_U64)(1000 + frame * 200));
        gX_Profiler_ZoneEnd("zone:child");
        gX_Tests_ProfilerDelay(500);
        gX_Profiler_ZoneEnd("zone:parent");
        gX_Profiler_PhaseEnd("phase:one");
        GX_PROFILE_SECTION_END("section:test");
        gX_Profiler_Reset();
    }
    sectionIndex = gX_Tests_ProfilerLookup("section:test");
    phaseIndex = gX_Tests_ProfilerLookup("phase:one");
    parentIndex = gX_Tests_ProfilerLookup("zone:parent");
    childIndex = gX_Tests_ProfilerLookup("zone:child");
    if (sectionIndex < 0 || phaseIndex < 0 || parentIndex < 0
        || childIndex < 0) {
        gX_TraceLog(gX_LOG_INFO, "PROFILER FAIL: missing hierarchy slots");
        errors++;
    } else {
        entry = gX_Profiler_Entry((gX_U32)sectionIndex);
        if (!entry || entry->parent != -1 || entry->depth != 0
            || entry->lastCalls != 1 || entry->totalCalls != 5
            || entry->window != 5 || entry->rollingP50Ns == 0
            || entry->rollingP50Ns > entry->rollingP95Ns
            || entry->rollingP95Ns > entry->rollingMaxNs
            || entry->lastSelfNs > entry->lastNs) {
            gX_TraceLog(gX_LOG_INFO, "PROFILER FAIL: section entry");
            errors++;
        }
        entry = gX_Profiler_Entry((gX_U32)phaseIndex);
        if (!entry || entry->parent != sectionIndex || entry->depth != 1
            || entry->lastCalls != 1 || entry->totalCalls != 5
            || entry->window != 5 || entry->rollingP50Ns == 0
            || entry->rollingP50Ns > entry->rollingP95Ns
            || entry->rollingP95Ns > entry->rollingMaxNs
            || entry->lastSelfNs > entry->lastNs) {
            gX_TraceLog(gX_LOG_INFO, "PROFILER FAIL: phase entry");
            errors++;
        }
        entry = gX_Profiler_Entry((gX_U32)parentIndex);
        if (!entry || entry->parent != phaseIndex || entry->depth != 2
            || entry->lastCalls != 1 || entry->totalCalls != 5
            || entry->window != 5 || entry->rollingSelfMaxNs == 0
            || entry->rollingSelfP50Ns > entry->rollingSelfP95Ns
            || entry->rollingSelfP95Ns > entry->rollingSelfMaxNs
            || entry->lastSelfNs > entry->lastNs) {
            gX_TraceLog(gX_LOG_INFO, "PROFILER FAIL: parent zone");
            errors++;
        }
        entry = gX_Profiler_Entry((gX_U32)childIndex);
        if (!entry || entry->parent != parentIndex || entry->depth != 3
            || entry->lastCalls != 1 || entry->totalCalls != 5
            || entry->window != 5 || entry->rollingMaxNs == 0
            || entry->rollingSelfMaxNs == 0 || entry->lastNs == 0
            || entry->rollingMaxNs + 200000ull < entry->lastNs
            || entry->lastSelfNs != entry->lastNs) {
            gX_TraceLog(gX_LOG_INFO, "PROFILER FAIL: child zone");
            errors++;
        }
    }
    entry = parentIndex >= 0
        ? gX_Profiler_Entry((gX_U32)parentIndex) : NULL;
    if (parentIndex >= 0 && childIndex >= 0 && entry) {
        gX_U64 parentNs = entry->lastNs;
        entry = gX_Profiler_Entry((gX_U32)childIndex);
        if (!entry || parentNs <= entry->lastNs) {
            gX_TraceLog(gX_LOG_INFO, "PROFILER FAIL: parent/child time");
            errors++;
        }
    }
    gX_Profiler_Shutdown();
    gX_Profiler_Reset();
    GX_PROFILE_SECTION_BEGIN("section:rec");
    gX_Profiler_PhaseBegin("phase:rec");
    gX_Profiler_ZoneBegin("gfx:rec");
    gX_Tests_ProfilerDelay(500);
    gX_Profiler_ZoneBegin("gfx:rec");
    gX_Tests_ProfilerDelay(6000);
    gX_Profiler_ZoneEnd("gfx:rec");
    gX_Tests_ProfilerDelay(500);
    gX_Profiler_ZoneEnd("gfx:rec");
    gX_Profiler_PhaseEnd("phase:rec");
    GX_PROFILE_SECTION_END("section:rec");
    gX_Profiler_Reset();
    recIndex = gX_Tests_ProfilerLookup("gfx:rec");
    recPhaseIndex = gX_Tests_ProfilerLookup("phase:rec");
    if (recIndex < 0 || recPhaseIndex < 0) {
        gX_TraceLog(gX_LOG_INFO, "PROFILER FAIL: missing recursive slots");
        errors++;
    } else {
        entry = gX_Profiler_Entry((gX_U32)recIndex);
        if (!entry || entry->lastCalls != 2 || entry->totalCalls != 2
            || entry->parent != recPhaseIndex || entry->depth != 2
            || entry->lastNs == 0
            || entry->lastSelfNs > entry->lastNs + 100000ull
            || entry->lastSelfNs + 100000ull < entry->lastNs) {
            gX_TraceLog(gX_LOG_INFO, "PROFILER FAIL: recursive zone");
            errors++;
        }
    }
    gX_Profiler_Shutdown();
    if (gX_Profiler_EntryCount() != 0) {
        gX_TraceLog(gX_LOG_INFO, "PROFILER FAIL: shutdown state");
        errors++;
    }
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "PROFILER tests: all passed");
    return errors;
}

//opencode: input tests — bind aliases, release edges, named lookup, and gamepad mappings.
static gX_I32 gX_Tests_Input(gX_I0) {
    gX_I32 errors = 0;
    gX_Input savedInput = input;
    input = (gX_Input){0};
    input.bindAmount = gX_BIND_COMMON_AMOUNT;
    gX_Input_Bind_ClearAll();

    gX_Input_Bind_Set(0, gX_KEY_W, 0);
    gX_Input_Bind_Set(0, gX_KEY_UP, 1);
    input.keyboard.keys[gX_KEY_W].state.DOWN = true;
    input.keyboard.keys[gX_KEY_W].state.PRESSED = true;
    input.keyboard.keys[gX_KEY_UP].state.UP = true;
    gX_Input_Bind_Process(&input.binds[0]);
    if (!input.binds[0].state.DOWN || !input.binds[0].state.PRESSED
        || input.binds[0].state.UP || input.binds[0].state.RELEASED) {
        gX_TraceLog(gX_LOG_INFO, "INPUT 1 FAIL: alias state aggregation");
        errors++;
    }

    input.keyboard = (gX_Input_Keyboard){0};
    input.keyboard.keys[gX_KEY_UP].state.RELEASED = true;
    gX_Input_Bind_Process(&input.binds[0]);
    if (!input.binds[0].state.UP || !input.binds[0].state.RELEASED) {
        gX_TraceLog(gX_LOG_INFO, "INPUT 2 FAIL: release state");
        errors++;
    }

    input.gamepad[0].available = true;
    input.gamepad[0].buttons[GX_GAMEPAD_FACE_SOUTH].DOWN = true;
    input.gamepad[0].buttons[GX_GAMEPAD_FACE_SOUTH].PRESSED = true;
    input.gamepadBindMap[1] = GX_GAMEPAD_FACE_SOUTH;
    gX_Input_Bind_Process(&input.binds[1]);
    if (!input.binds[1].state.DOWN || !input.binds[1].state.PRESSED
        || input.binds[1].state.UP) {
        gX_TraceLog(gX_LOG_INFO, "INPUT 3 FAIL: gamepad button mapping");
        errors++;
    }

    input.gamepad[0] = (gX_Input_Gamepad){0};
    input.gamepad[0].available = true;
    input.gamepad[0].axisCount = 2;
    input.gamepad[0].axisMovement[0] = 0.8f;
    input.gamepadBindMap[gX_BIND_MOVE_RIGHT] = GX_GAMEPAD_AXIS_LX;
    gX_Input_Bind_Process(&input.binds[gX_BIND_MOVE_RIGHT]);
    if (!input.binds[gX_BIND_MOVE_RIGHT].state.DOWN) {
        gX_TraceLog(gX_LOG_INFO, "INPUT 4 FAIL: positive stick direction");
        errors++;
    }
    input.gamepad[0].axisMovement[0] = -0.8f;
    gX_Input_Bind_Process(&input.binds[gX_BIND_MOVE_RIGHT]);
    if (input.binds[gX_BIND_MOVE_RIGHT].state.DOWN) {
        gX_TraceLog(gX_LOG_INFO, "INPUT 5 FAIL: opposite stick direction");
        errors++;
    }

    gX_Input_Bind_Set(gX_BIND_MENU, gX_KEY_ESCAPE, 0);
    input.keyboard.keys[gX_KEY_ESCAPE].state.DOWN = true;
    input.keyboard.keys[gX_KEY_ESCAPE].state.PRESSED = true;
    gX_Input_Bind_Process(&input.binds[gX_BIND_MENU]);
    if (!input.binds[gX_BIND_MENU].state.DOWN || !input.binds[gX_BIND_MENU].state.PRESSED) {
        gX_TraceLog(gX_LOG_INFO, "INPUT 6 FAIL: terminal standard bind");
        errors++;
    }

    input.gamepad[0].axisMovement[1] = -0.8f;
    input.gamepadBindMap[gX_BIND_MOVE_FORWARD] = GX_GAMEPAD_AXIS_LY;
    gX_Input_Bind_Process(&input.binds[gX_BIND_MOVE_FORWARD]);
    if (!input.binds[gX_BIND_MOVE_FORWARD].state.DOWN) {
        gX_TraceLog(gX_LOG_INFO, "INPUT 7 FAIL: forward stick direction");
        errors++;
    }
    input.gamepadBindMap[gX_BIND_MOVE_BACKWARD] = GX_GAMEPAD_AXIS_LY;
    gX_Input_Bind_Process(&input.binds[gX_BIND_MOVE_BACKWARD]);
    if (input.binds[gX_BIND_MOVE_BACKWARD].state.DOWN) {
        gX_TraceLog(gX_LOG_INFO, "INPUT 8 FAIL: backward stick direction");
        errors++;
    }
    input.gamepad[0].axisMovement[1] = 0.8f;
    gX_Input_Bind_Process(&input.binds[gX_BIND_MOVE_BACKWARD]);
    if (!input.binds[gX_BIND_MOVE_BACKWARD].state.DOWN) {
        gX_TraceLog(gX_LOG_INFO, "INPUT 9 FAIL: reverse stick direction");
        errors++;
    }

    //ai: digital-only pads use the D-pad for free-camera movement.
    input.gamepad[0].axisMovement[0] = 0.0f;
    input.gamepad[0].buttons[gX_GAMEPAD_BUTTON_LEFT_FACE_RIGHT].DOWN = true;
    input.gamepad[0].buttons[gX_GAMEPAD_BUTTON_LEFT_FACE_RIGHT].PRESSED = true;
    gX_Input_Bind_Process(&input.binds[gX_BIND_MOVE_RIGHT]);
    if (!input.binds[gX_BIND_MOVE_RIGHT].state.DOWN
        || !input.binds[gX_BIND_MOVE_RIGHT].state.PRESSED) {
        gX_TraceLog(gX_LOG_INFO, "INPUT 10 FAIL: dpad movement fallback");
        errors++;
    }
    input.gamepad[0].buttons[gX_GAMEPAD_BUTTON_LEFT_FACE_RIGHT] = (gX_Input_State){0};

    //ai: a digital pad's D-pad arrives on the left-stick axes; synthesize it.
    input.gamepad[0] = (gX_Input_Gamepad){0};
    input.gamepad[0].available = true;
    input.gamepad[0].axisCount = 2;
    gX_Input_Gamepad_SynthesizeDpad(&input.gamepad[0]);
    input.gamepad[0].axisMovement[1] = -1.0f;
    gX_Input_Gamepad_SynthesizeDpad(&input.gamepad[0]);
    if (!input.gamepad[0].buttons[gX_GAMEPAD_BUTTON_LEFT_FACE_UP].DOWN
        || !input.gamepad[0].buttons[gX_GAMEPAD_BUTTON_LEFT_FACE_UP].PRESSED) {
        gX_TraceLog(gX_LOG_INFO, "INPUT 11 FAIL: axis dpad synthesis");
        errors++;
    }
    for (gX_I32 b = 0; b < 4; b++)
        input.gamepad[0].buttons[gX_GAMEPAD_BUTTON_LEFT_FACE_UP + b]
            = (gX_Input_State){0};
    gX_Input_Gamepad_SynthesizeDpad(&input.gamepad[0]);
    if (!input.gamepad[0].buttons[gX_GAMEPAD_BUTTON_LEFT_FACE_UP].DOWN
        || input.gamepad[0].buttons[gX_GAMEPAD_BUTTON_LEFT_FACE_UP].PRESSED) {
        gX_TraceLog(gX_LOG_INFO, "INPUT 12 FAIL: axis dpad held edge");
        errors++;
    }
    for (gX_I32 b = 0; b < 4; b++)
        input.gamepad[0].buttons[gX_GAMEPAD_BUTTON_LEFT_FACE_UP + b]
            = (gX_Input_State){0};
    input.gamepad[0].axisMovement[1] = 0.0f;
    gX_Input_Gamepad_SynthesizeDpad(&input.gamepad[0]);
    if (input.gamepad[0].buttons[gX_GAMEPAD_BUTTON_LEFT_FACE_UP].DOWN
        || !input.gamepad[0].buttons[gX_GAMEPAD_BUTTON_LEFT_FACE_UP].RELEASED) {
        gX_TraceLog(gX_LOG_INFO, "INPUT 13 FAIL: axis dpad release");
        errors++;
    }

    gX_Input_Bind_SetName(&input.binds[gX_BIND_CONFIRM], "confirm");
    input.binds[gX_BIND_CONFIRM].state.PRESSED = true;
    gX_Input_State named = gX_Input_Get_Bind_State_Name("confirm");
    gX_Input_State missing = gX_Input_Get_Bind_State_Name("missing");
    if (!named.PRESSED || missing.DOWN || gX_Input_Get_Bind_State_Name(NULL).DOWN) {
        gX_TraceLog(gX_LOG_INFO, "INPUT 14 FAIL: named bind lookup");
        errors++;
    }

    //ai: GX-I117 I1 — camera commands must not consume look while admission
    //   is blocked. Guard the zeroed controller using a copy/restore.
    {
        gX_Camera savedCamera = camera;
        gX_I1 savedSwitch = maindata.masterIndexSwitched;
        maindata.masterIndexSwitched = 0;
        memset(&camera, 0, sizeof(camera));
        input.gameplayInputAllowed = 0;
        input.mouse.coordDelta = (gX_F32v2){100.0f, 0.0f};
        gX_F32v3 before = camera.camera3D.position;
        gX_Camera_Update();
        if (memcmp(&before, &camera.camera3D.position, sizeof(before)) != 0) {
            gX_TraceLog(gX_LOG_INFO,
                "INPUT 15 FAIL: camera consumed blocked look");
            errors++;
        }
        camera = savedCamera;
        maindata.masterIndexSwitched = savedSwitch;
    }

    //ai: GX-I345 — key-only virtual input must not take over mouse position,
    //   and deactivation must retire pending transient events; held keys stay.
    {
        gX_Input_Virtual savedVirtual = input.virtInput;
        input.virtInput = (gX_Input_Virtual){0};
        gX_Input_Virtual_SetKey(gX_KEY_A, true);
        if (!input.virtInput.active || !input.virtInput.keyPending
            || !input.virtInput.keyShift || input.virtInput.keyCtrl
            || input.virtInput.mouseOverride) {
            gX_TraceLog(gX_LOG_INFO,
                "INPUT 16 FAIL: key-only virtual input set mouse/modifier state");
            errors++;
        }
        gX_Input_Virtual_SetMouse(11, 22);
        if (!input.virtInput.mouseOverride
            || input.virtInput.mouseX != 11 || input.virtInput.mouseY != 22) {
            gX_TraceLog(gX_LOG_INFO, "INPUT 17 FAIL: virtual mouse override");
            errors++;
        }
        input.virtInput.active = true;
        input.virtInput.keyPending = true;
        input.virtInput.keyCode = gX_KEY_A;
        input.virtInput.keyShift = true;
        input.virtInput.keyCtrl = true;
        input.keyboard.keys[gX_KEY_A].state.UP = true;
        input.keyboard.keys[gX_KEY_A].state.RELEASED = true;
        input.keyboard.keys[gX_KEY_LEFT_SHIFT].state.UP = true;
        input.keyboard.keys[gX_KEY_LEFT_SHIFT].state.RELEASED = true;
        input.keyboard.keys[gX_KEY_LEFT_CONTROL].state.UP = true;
        input.keyboard.keys[gX_KEY_LEFT_CONTROL].state.RELEASED = true;
        gX_Input_Test_ApplyVirtualKey();
        if (!input.keyboard.keys[gX_KEY_A].state.PRESSED
            || !input.keyboard.keys[gX_KEY_A].state.DOWN
            || input.keyboard.keys[gX_KEY_A].state.UP
            || input.keyboard.keys[gX_KEY_A].state.RELEASED
            || !input.keyboard.keys[gX_KEY_LEFT_SHIFT].state.DOWN
            || input.keyboard.keys[gX_KEY_LEFT_SHIFT].state.UP
            || input.keyboard.keys[gX_KEY_LEFT_SHIFT].state.RELEASED
            || !input.keyboard.keys[gX_KEY_LEFT_CONTROL].state.DOWN
            || input.keyboard.keys[gX_KEY_LEFT_CONTROL].state.UP
            || input.keyboard.keys[gX_KEY_LEFT_CONTROL].state.RELEASED
            || input.virtInput.keyPending) {
            gX_TraceLog(gX_LOG_INFO, "INPUT 18 FAIL: virtual key modifiers not applied");
            errors++;
        }
        input.keyboard.keys[gX_KEY_A].state = (gX_Input_State){0};
        input.keyboard.keys[gX_KEY_LEFT_SHIFT].state = (gX_Input_State){0};
        input.keyboard.keys[gX_KEY_LEFT_CONTROL].state = (gX_Input_State){0};
        gX_Input_Test_ApplyVirtualKey();
        if (input.keyboard.keys[gX_KEY_A].state.DOWN
            || input.keyboard.keys[gX_KEY_LEFT_SHIFT].state.DOWN
            || input.keyboard.keys[gX_KEY_LEFT_CONTROL].state.DOWN) {
            gX_TraceLog(gX_LOG_INFO, "INPUT 19 FAIL: virtual modifiers leaked a frame");
            errors++;
        }
        gX_Input_Virtual_Click(33, 44);
        if (!input.virtInput.clickPending || !input.virtInput.mouseOverride
            || input.virtInput.mouseX != 33 || input.virtInput.mouseY != 44) {
            gX_TraceLog(gX_LOG_INFO, "INPUT 20 FAIL: virtual click target");
            errors++;
        }
        input.virtInput.held[gX_KEY_W] = true;
        input.virtInput.heldShift[gX_KEY_W] = true;
        gX_Input_Virtual_Deactivate();
        if (input.virtInput.active || input.virtInput.clickPending
            || input.virtInput.keyPending || input.virtInput.keyShift
            || input.virtInput.keyCtrl || input.virtInput.mouseOverride) {
            gX_TraceLog(gX_LOG_INFO,
                "INPUT 21 FAIL: deactivate left transient virtual state");
            errors++;
        }
        if (!input.virtInput.held[gX_KEY_W]
            || !input.virtInput.heldShift[gX_KEY_W]) {
            gX_TraceLog(gX_LOG_INFO, "INPUT 22 FAIL: deactivate dropped held keys");
            errors++;
        }
        gX_Input_Virtual_Click(55, 66);
        gX_Input_Virtual_Deactivate();
        gX_Input_Virtual_SetKey(gX_KEY_B, false);
        if (input.virtInput.clickPending || input.virtInput.mouseOverride) {
            gX_TraceLog(gX_LOG_INFO,
                "INPUT 23 FAIL: deactivated click revived by key");
            errors++;
        }
        gX_Input_Virtual_Deactivate();
        gX_Input_Virtual_SetKey(gX_KEY_C, true);
        gX_Input_Virtual_Deactivate();
        gX_Input_Virtual_SetMouse(77, 88);
        if (input.virtInput.keyPending || input.virtInput.keyShift
            || input.virtInput.keyCtrl) {
            gX_TraceLog(gX_LOG_INFO,
                "INPUT 24 FAIL: deactivated key revived by mouse");
            errors++;
        }
        input.virtInput = savedVirtual;
    }

    input = savedInput;
    if (errors == 0) gX_TraceLog(gX_LOG_INFO, "INPUT tests: all passed");
    return errors;
}

//opencode: scene input tests — persisted remaps survive scene bind rebuilds.
static gX_I32 gX_Tests_Input_Transitions(gX_I0) {
    gX_I32 errors = 0;
    gX_Input savedInput = input;
    gX_Settings savedSettings = settings;
    gX_I32 savedScene = maindata.masterIndex;
    input = (gX_Input){0};
    input.bindAmount = gX_BIND_COMMON_AMOUNT;
    for (gX_I32 i = 0; i < gX_BIND_COMMON_AMOUNT; i++) {
        settings.bindKeys[i][0] = -1;
        settings.bindKeys[i][1] = -1;
    }
    gX_Input_Bind_SetPersistent(gX_BIND_MOVE_FORWARD, gX_KEY_I, 0);
    gX_Input_Bind_SetPersistent(gX_BIND_MOVE_FORWARD, -1, 1);
    if (!settings.dirtyFlag) {
        gX_TraceLog(gX_LOG_INFO, "INPUT TRANS 0 FAIL: remap did not mark settings dirty");
        errors++;
    }
    input.bindCaptureActive = true;
    input.bindCaptureIndex = gX_BIND_MOVE_UP;
    input.bindCaptureSlot = 0;
    if (!gX_Input_Bind_CaptureKey(gX_KEY_J)
        || input.bindCaptureActive
        || settings.bindKeys[gX_BIND_MOVE_UP][0] != gX_KEY_J) {
        gX_TraceLog(gX_LOG_INFO, "INPUT TRANS 0b FAIL: capture commit");
        errors++;
    }
    maindata.masterIndex = gX_SCENE_TITLE;
    gX_Input_Respond();
    if (input.binds[gX_BIND_MOVE_FORWARD].keysAmount != 1
        || input.binds[gX_BIND_MOVE_FORWARD].keys[0] != gX_KEY_I) {
        gX_TraceLog(gX_LOG_INFO, "INPUT TRANS 1 FAIL: title remap");
        errors++;
    }
    maindata.masterIndex = gX_SCENE_RENDERER_GFX;
    gX_Input_Respond();
    if (input.binds[gX_BIND_MOVE_FORWARD].keysAmount != 1
        || input.binds[gX_BIND_MOVE_FORWARD].keys[0] != gX_KEY_I
        || input.binds[gX_BIND_MOVE_FORWARD].keys[1] != 0) {
        gX_TraceLog(gX_LOG_INFO, "INPUT TRANS 2 FAIL: remap after scene switch");
        errors++;
    }
    maindata.masterIndex = gX_SCENE_RENDERER_WIREFRAME;
    gX_Input_Respond();
    if (input.gamepadBindMap[gX_BIND_MOVE_FORWARD] != GX_GAMEPAD_AXIS_LY
        || input.binds[gX_BIND_MOVE_FORWARD].keys[0] != gX_KEY_I) {
        gX_TraceLog(gX_LOG_INFO, "INPUT TRANS 3 FAIL: free-camera remap");
        errors++;
    }
    maindata.masterIndex = gX_SCENE_TITLE;
    gX_Input_Respond();
    if (input.gamepadBindMap[gX_BIND_MOVE_FORWARD] != -1) {
        gX_TraceLog(gX_LOG_INFO, "INPUT TRANS 4 FAIL: stale gamepad mapping");
        errors++;
    }
    if (errors == 0) gX_TraceLog(gX_LOG_INFO, "INPUT transition tests: all passed");
    input = savedInput;
    settings = savedSettings;
    maindata.masterIndex = savedScene;
    return errors;
}

//[ai: idea=GX-I308, reason="headless regressions for binding-only reset and mapped native actions"]
static gX_I32 gX_Test_BindingClicks = 0;
static gX_I0 gX_Test_BindingClick(gX_I0 *arg)
{
    (void)arg;
    gX_Test_BindingClicks++;
}

static gX_I32 gX_Tests_SettingsBindings(gX_I0)
{
    gX_I32 errors = 0;
    gX_Input savedInput = input;
    gX_Settings savedSettings = settings;
    gX_GUI_Canvas_Transition savedTransition = gui.transition;
    gX_I1 savedKeyboard = gui.nativeKeyboardAllowed;
    gX_I1 savedTools = gui.toolsInputCaptured;
    gX_I1 savedFocusEnabled = gui.focusEnabled;
    gX_I1 savedFocusFirst = gui.focusFirstPending;
    gX_Heap savedCanvases = gui.canvases;
    gX_GUI_Canvas *savedMenuCanvas = gui.menuCanvas;
    gX_I32 savedScene = maindata.masterIndex;

    settings.fullScreen = true;
    settings.masterVolume = 0.25f;
    settings.uiLevel = GX_SETTINGS_UI_EXPERT;
    settings.cameraSens = 7.5f;
    settings.toolUiScale = 1.5f;
    settings.resetFlag = 0;
    settings.dirtyFlag = false;
    settings.bindKeys[gX_BIND_CONFIRM][0] = gX_KEY_F;
    settings.bindKeys[gX_BIND_CONFIRM][1] = gX_KEY_G;
    settings.bindKeys[gX_BIND_CANCEL][0] = gX_KEY_J;
    settings.bindKeys[gX_BIND_MENU][0] = gX_KEY_M;
    settings.bindKeys[gX_BIND_MOVE_FORWARD][0] = gX_KEY_I;
    gX_Settings_ResetBindings();
    if (settings.bindKeys[gX_BIND_CONFIRM][0] != gX_KEY_ENTER
        || settings.bindKeys[gX_BIND_CONFIRM][1] != gX_KEY_SPACE
        || settings.bindKeys[gX_BIND_CANCEL][0] != gX_KEY_ESCAPE
        || settings.bindKeys[gX_BIND_MENU][0] != gX_KEY_ESCAPE
        || settings.bindKeys[gX_BIND_MOVE_FORWARD][0] != gX_KEY_W
        || settings.bindKeys[gX_BIND_MOVE_FORWARD][1] != gX_KEY_UP
        || !settings.dirtyFlag
        || !settings.fullScreen || settings.masterVolume != 0.25f
        || settings.uiLevel != GX_SETTINGS_UI_EXPERT
        || settings.cameraSens != 7.5f || settings.toolUiScale != 1.5f
        || settings.resetFlag) {
        gX_TraceLog(gX_LOG_INFO,
            "SETTINGS BINDINGS FAIL: reset touched unrelated settings or missed defaults");
        errors++;
    }

    settings.bindKeys[gX_BIND_CONFIRM][0] = gX_KEY_F;
    settings.dirtyFlag = false;
    input = (gX_Input){0};
    input.bindCaptureActive = true;
    maindata.masterIndex = gX_SCENE_TITLE;
    gui.canvases = (gX_Heap){0};
    gui.menuCanvas = NULL;
    gX_Widget_OnClick_ResetBindings(NULL);
    if (input.bindCaptureActive
        || settings.bindKeys[gX_BIND_CONFIRM][0] != gX_KEY_ENTER
        || settings.bindKeys[gX_BIND_CONFIRM][1] != gX_KEY_SPACE
        || !settings.dirtyFlag || !gui.focusFirstPending) {
        gX_TraceLog(gX_LOG_INFO,
            "SETTINGS BINDINGS FAIL: Reset Keys callback did not reset bindings/capture");
        errors++;
    }

    settings.bindKeys[gX_BIND_CONFIRM][0] = gX_KEY_F;
    settings.bindKeys[gX_BIND_CONFIRM][1] = -1;
    input = (gX_Input){0};
    input.bindCaptureActive = true;
    input.bindCaptureIndex = gX_BIND_CONFIRM;
    input.bindCaptureSlot = 0;
    if (!gX_Input_Bind_CaptureKey(gX_KEY_G)
        || input.bindCaptureActive
        || settings.bindKeys[gX_BIND_CONFIRM][0] != gX_KEY_G) {
        gX_TraceLog(gX_LOG_INFO,
            "SETTINGS BINDINGS FAIL: capture did not update Confirm binding");
        errors++;
    }
    input.keyboard.keys[gX_KEY_G].state.PRESSED = true;
    if (!gX_Input_Action_Pressed(gX_BIND_CONFIRM)) {
        gX_TraceLog(gX_LOG_INFO,
            "SETTINGS BINDINGS FAIL: captured Confirm binding did not fire");
        errors++;
    }
    input.keyboard.keys[gX_KEY_G].state.PRESSED = false;
    input.keyboard.keys[gX_KEY_ENTER].state.PRESSED = true;
    if (gX_Input_Action_Pressed(gX_BIND_CONFIRM)) {
        gX_TraceLog(gX_LOG_INFO,
            "SETTINGS BINDINGS FAIL: remapped Confirm still fired on Enter");
        errors++;
    }
    input.keyboard.keys[gX_KEY_ENTER].state.PRESSED = false;

    {
        gX_GUI_Canvas canvas = {0};
        if (gX_GUI_Canvas_Load(&canvas) != 0
            || gX_GUI_Canvas_Add_Element(&canvas) != 0) {
            errors++;
        } else {
            canvas.canvasBox = (gX_Rectangle){0, 0, 800, 600};
            gX_GUI_Element *el = (gX_GUI_Element *)canvas.elements.data;
            el->type = gX_GUI_ELEMENT_TYPE_BUTTON;
            el->rect = (gX_Rectangle){10, 10, 80, 30};
            el->visible = 1;
            el->state.FOCUSABLE = true;
            el->state.CLICKABLE_LEFT = true;
            el->state.HOVERABLE = true;
            el->state.FOCUSED = true;
            gX_GUI_OnClick(el, gX_Test_BindingClick, NULL);
            input = (gX_Input){0};
            input.mouse.coord = (gX_F32v2){-100.0f, -100.0f};
            gui.nativeKeyboardAllowed = 1;
            gui.toolsInputCaptured = 0;
            gui.transition = (gX_GUI_Canvas_Transition){0};
            gX_Test_BindingClicks = 0;
            input.keyboard.keys[gX_KEY_G].state.PRESSED = true;
            gX_GUI_Element_Update(el, &canvas);
            if (gX_Test_BindingClicks != 1) {
                gX_TraceLog(gX_LOG_INFO,
                    "SETTINGS BINDINGS FAIL: remapped Confirm did not activate");
                errors++;
            }
            input.keyboard.keys[gX_KEY_G].state.PRESSED = false;
            input.keyboard.keys[gX_KEY_ENTER].state.PRESSED = true;
            el->state.CLICKED_LEFT = false;
            gX_Test_BindingClicks = 0;
            gX_GUI_Element_Update(el, &canvas);
            if (gX_Test_BindingClicks != 0) {
                gX_TraceLog(gX_LOG_INFO,
                    "SETTINGS BINDINGS FAIL: old Confirm key activated after remap");
                errors++;
            }
            gX_GUI_Canvas_Unload(&canvas);
        }
    }

    input = (gX_Input){0};
    settings.bindKeys[gX_BIND_CANCEL][0] = gX_KEY_J;
    settings.bindKeys[gX_BIND_CANCEL][1] = -1;
    settings.bindKeys[gX_BIND_MENU][0] = gX_KEY_M;
    settings.bindKeys[gX_BIND_MENU][1] = -1;
    input.keyboard.keys[gX_KEY_J].state.PRESSED = true;
    if (!gX_Input_BackActionPressed()
        || !gX_Input_Action_Pressed(gX_BIND_CANCEL)
        || gX_Input_Action_Pressed(gX_BIND_MENU)) {
        errors++;
    }
    input.keyboard.keys[gX_KEY_J].state.PRESSED = false;
    input.keyboard.keys[gX_KEY_M].state.PRESSED = true;
    if (!gX_Input_BackActionPressed()
        || !gX_Input_Action_Pressed(gX_BIND_MENU)
        || gX_Input_Action_Pressed(gX_BIND_CANCEL)) {
        errors++;
    }
    input.keyboard.keys[gX_KEY_M].state.PRESSED = false;
    input.keyboard.keys[gX_KEY_ESCAPE].state.PRESSED = true;
    if (!gX_Input_BackActionPressed()) {
        gX_TraceLog(gX_LOG_INFO,
            "SETTINGS BINDINGS FAIL: Escape recovery stopped working");
        errors++;
    }
    input.keyboard.keys[gX_KEY_ESCAPE].state.PRESSED = false;
    input.keyboard.keys[gX_KEY_ENTER].state.PRESSED = true;
    if (gX_Input_BackActionPressed()) {
        errors++;
    }
    input.keyboard.keys[gX_KEY_ENTER].state.PRESSED = false;

    gX_Settings_ResetBindings();
    input.keyboard.keys[gX_KEY_ENTER].state.PRESSED = true;
    if (!gX_Input_Action_Pressed(gX_BIND_CONFIRM)
        || gX_Input_BackActionPressed()) {
        gX_TraceLog(gX_LOG_INFO,
            "SETTINGS BINDINGS FAIL: default Confirm binding broken");
        errors++;
    }
    input.keyboard.keys[gX_KEY_ENTER].state.PRESSED = false;
    input.keyboard.keys[gX_KEY_KP_ENTER].state.PRESSED = true;
    if (!gX_Input_Action_Pressed(gX_BIND_CONFIRM)) {
        gX_TraceLog(gX_LOG_INFO,
            "SETTINGS BINDINGS FAIL: keypad Enter alias lost");
        errors++;
    }
    input.keyboard.keys[gX_KEY_KP_ENTER].state.PRESSED = false;
    input.keyboard.keys[gX_KEY_SPACE].state.PRESSED = true;
    if (!gX_Input_Action_Pressed(gX_BIND_CONFIRM)
        || gX_Input_BackActionPressed()) {
        errors++;
    }
    input.keyboard.keys[gX_KEY_SPACE].state.PRESSED = false;
    input.keyboard.keys[gX_KEY_ESCAPE].state.PRESSED = true;
    if (!gX_Input_BackActionPressed()) {
        errors++;
    }

    input = savedInput;
    settings = savedSettings;
    gui.transition = savedTransition;
    gui.nativeKeyboardAllowed = savedKeyboard;
    gui.toolsInputCaptured = savedTools;
    gui.focusEnabled = savedFocusEnabled;
    gui.focusFirstPending = savedFocusFirst;
    gui.canvases = savedCanvases;
    gui.menuCanvas = savedMenuCanvas;
    maindata.masterIndex = savedScene;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "SETTINGS keyboard binding tests: all passed");
    return errors;
}

//[ai: idea=GX-I315, reason="headless regressions for settings exit/save feedback, reset slider sync and capture focus restore"]
extern gX_I32 gX_GUI_Template_TitleGX_GetView(gX_I0);
static gX_GUI_Element *gX_Test_FindTextElement(gX_GUI_Canvas *canvas,
    const gX_I8 *text, gX_I1 prefix);
static gX_GUI_Element *gX_Test_FindSliderFor(gX_GUI_Canvas *canvas,
    gX_F32 *target) {
    if (!canvas || !canvas->elements.data || !canvas->elements.meta
        || !target) return NULL;
    gX_GUI_Element *elements = (gX_GUI_Element*)canvas->elements.data;
    for (gX_U32 i = 0; i < canvas->elements.amount; i++) {
        if (!canvas->elements.meta[i].USED) continue;
        if (elements[i].type != gX_GUI_ELEMENT_TYPE_SLIDER) continue;
        gX_GUI_Element_Data *data = gX_GUI_Element_Data_Get(&elements[i], 0);
        if (data && data->dst.ptr == target) return &elements[i];
    }
    return NULL;
}

static gX_I32 gX_Tests_GUI_SettingsLifecycle(gX_I0)
{
    gX_I32 errors = 0;
    gX_Settings savedSettings = settings;
    gX_Input savedInput = input;
    gX_Heap savedCanvases = gui.canvases;
    gX_GUI_Canvas *savedMenuCanvas = gui.menuCanvas;
    gX_I1 savedShowMsg = gui.state.SHOW_MSG;
    gX_I1 savedShowMenu = gui.state.SHOW_MENU;
    gX_I8 savedToast[sizeof(gui.state.toastMessage)];
    memcpy(savedToast, gui.state.toastMessage, sizeof(savedToast));
    gX_I1 savedFocusFirst = gui.focusFirstPending;
    gX_I32 savedFocusCanvas = gui.focusCanvasID;
    gX_I32 savedFocusElement = gui.focusElementID;
    gX_I32 savedRestoreCanvas = gui.focusRestoreCanvasID;
    gX_I32 savedRestoreElement = gui.focusRestoreElementID;
    gX_I1 savedRefresh = gui.refresh;
    gX_I1 savedMake = gui.make;
    gX_U32 savedMakeAmount = gui.makeAmount;
    gX_I32 savedMakeToken[gX_GUI_MAKE_QUEUE_MAX];
    gX_I32 savedCanvasToken[gX_GUI_MAKE_QUEUE_MAX];
    memcpy(savedMakeToken, gui.makeToken, sizeof(gui.makeToken));
    memcpy(savedCanvasToken, gui.canvasToken, sizeof(gui.canvasToken));
    gX_I32 savedScene = maindata.masterIndex;
    gX_I32 savedTitleView = gX_GUI_Template_TitleGX_GetView();
    const gX_I8 *oldPathEnv = getenv("GX_SETTINGS_PATH");
    gX_I8 oldPathCopy[1024] = {0};
    gX_I1 hadOldPath = oldPathEnv && oldPathEnv[0];
    if (hadOldPath)
        snprintf((char*)oldPathCopy, sizeof(oldPathCopy), "%s", (const char*)oldPathEnv);
    const gX_I8 *oldNoSaveEnv = getenv("GX_NO_SETTINGS_SAVE");
    gX_I8 oldNoSaveCopy[32] = {0};
    gX_I1 hadOldNoSave = oldNoSaveEnv != NULL;
    if (hadOldNoSave)
        snprintf((char*)oldNoSaveCopy, sizeof(oldNoSaveCopy), "%s", (const char*)oldNoSaveEnv);

    // Exit feedback from both hosts and both Back paths.
    gui.canvases = (gX_Heap){0};
    gui.menuCanvas = NULL;
    maindata.masterIndex = gX_SCENE_TITLE;
    settings.dirtyFlag = true;
    gX_GUI_Template_TitleGX_SetView(4);
    gui.state.SHOW_MSG = false;
    gui.state.toastMessage[0] = '\0';
    if (!gX_GUI_Template_TitleGX_Back()
        || gX_GUI_Template_TitleGX_GetView() != 0
        || !gui.state.SHOW_MSG
        || strcmp((const char*)gui.state.toastMessage,
            "Unsaved changes — click Save to keep them") != 0) {
        gX_TraceLog(gX_LOG_INFO,
            "SETTINGS LIFECYCLE FAIL: title Escape exit lacked dirty toast");
        errors++;
    }
    gX_GUI_Template_TitleGX_SetView(4);
    gui.state.SHOW_MSG = false;
    gui.state.toastMessage[0] = '\0';
    gX_Widget_OnClick_BackToEscapeMenu(NULL);
#if gX_ENABLE_SCENE == 1
    if (gX_GUI_Template_TitleGX_GetView() != 0
        || !gui.state.SHOW_MSG
        || strcmp((const char*)gui.state.toastMessage,
            "Unsaved changes — click Save to keep them") != 0) {
        gX_TraceLog(gX_LOG_INFO,
            "SETTINGS LIFECYCLE FAIL: title Back exit lacked dirty toast");
        errors++;
    }
#else
    if (!gui.state.SHOW_MSG
        || strcmp((const char*)gui.state.toastMessage,
            "Unsaved changes — click Save to keep them") != 0) {
        gX_TraceLog(gX_LOG_INFO,
            "SETTINGS LIFECYCLE FAIL: title Back exit lacked dirty toast");
        errors++;
    }
#endif
    settings.dirtyFlag = false;
    gX_GUI_Template_TitleGX_SetView(4);
    gui.state.SHOW_MSG = false;
    gui.state.toastMessage[0] = '\0';
    gX_GUI_Template_TitleGX_Back();
    if (gui.state.SHOW_MSG) {
        gX_TraceLog(gX_LOG_INFO,
            "SETTINGS LIFECYCLE FAIL: clean title exit showed dirty toast");
        errors++;
    }
    maindata.masterIndex = gX_SCENE_RENDERER_GFX;
    settings.dirtyFlag = true;
    gui.state.SHOW_MSG = false;
    gui.state.toastMessage[0] = '\0';
    gX_Widget_OnClick_BackToEscapeMenu(NULL);
    if (!gui.state.SHOW_MSG
        || strcmp((const char*)gui.state.toastMessage,
            "Unsaved changes — click Save to keep them") != 0) {
        gX_TraceLog(gX_LOG_INFO,
            "SETTINGS LIFECYCLE FAIL: pause Back exit lacked dirty toast");
        errors++;
    }
    settings.dirtyFlag = false;
    gui.state.SHOW_MSG = false;
    gui.state.toastMessage[0] = '\0';
    gX_Widget_OnClick_BackToEscapeMenu(NULL);
    if (gui.state.SHOW_MSG) {
        gX_TraceLog(gX_LOG_INFO,
            "SETTINGS LIFECYCLE FAIL: clean pause exit showed dirty toast");
        errors++;
    }

    // Save success, failure with preserved dirty state, and a reachable retry.
    {
        const gX_I8 *scratch = getenv("GX_SCRATCH");
        if (!scratch || !scratch[0]) scratch = (const gX_I8*)"/tmp/opencode";
        gX_I8 okPath[512];
        gX_I8 badPath[512];
        snprintf((char*)okPath, sizeof(okPath),
            "%s/gx_settings_lifecycle_%ld.json", (const char*)scratch,
            (long)getpid());
        snprintf((char*)badPath, sizeof(badPath),
            "%s/gx_settings_lifecycle_missing_%ld/settings.json",
            (const char*)scratch, (long)getpid());
        remove((const char*)okPath);
        setenv("GX_SETTINGS_PATH", (const char*)okPath, 1);
        unsetenv("GX_NO_SETTINGS_SAVE");
        settings.resetFlag = false;
        settings.applyFlag = false;
        settings.dirtyFlag = true;
        settings.saveFlag = true;
        gui.state.SHOW_MSG = false;
        gui.state.toastMessage[0] = '\0';
        gX_Settings_Update();
        if (settings.dirtyFlag || !gui.state.SHOW_MSG
            || strcmp((const char*)gui.state.toastMessage,
                "Settings saved") != 0) {
            gX_TraceLog(gX_LOG_INFO,
                "SETTINGS LIFECYCLE FAIL: save success feedback wrong");
            errors++;
        }
        setenv("GX_SETTINGS_PATH", (const char*)badPath, 1);
        settings.dirtyFlag = true;
        settings.saveFlag = true;
        gui.state.SHOW_MSG = false;
        gui.state.toastMessage[0] = '\0';
        gX_Settings_Update();
        if (!settings.dirtyFlag || !gui.state.SHOW_MSG
            || strstr((const char*)gui.state.toastMessage, "Save failed") == NULL
            || strstr((const char*)gui.state.toastMessage, "retry") == NULL) {
            gX_TraceLog(gX_LOG_INFO,
                "SETTINGS LIFECYCLE FAIL: save failure feedback/dirty wrong");
            errors++;
        }
        setenv("GX_SETTINGS_PATH", (const char*)okPath, 1);
        settings.saveFlag = true;
        gui.state.SHOW_MSG = false;
        gui.state.toastMessage[0] = '\0';
        gX_Settings_Update();
        if (settings.dirtyFlag || !gui.state.SHOW_MSG
            || strcmp((const char*)gui.state.toastMessage,
                "Settings saved") != 0) {
            gX_TraceLog(gX_LOG_INFO,
                "SETTINGS LIFECYCLE FAIL: save retry did not report success");
            errors++;
        }
        remove((const char*)okPath);
    }

    // Reset refresh and idle slider sync.
    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 3);
    gX_Heap_SetAmount(&gui.canvases, 0);
    if (gX_Heap_Init(&gui.canvases) != 0 || gX_GUI_Add_Canvas() != 0
        || gX_GUI_Add_Canvas() != 0 || gX_GUI_Add_Canvas() != 0) {
        gX_TraceLog(gX_LOG_INFO,
            "SETTINGS LIFECYCLE FAIL: synthetic canvas setup");
        errors++;
    } else {
        if (gX_guiTemplateCount == 0) gX_GUI_Template_InitRegistry();
        gX_GUI_Canvas *canvases = (gX_GUI_Canvas*)gui.canvases.data;
        gX_GUI_Canvas *settingsCanvas = &canvases[2];
        for (gX_U32 i = 0; i < 3; i++)
            canvases[i].canvasBox = (gX_Rectangle){0, 0, 1024, 768};
        gui.canvases.meta[2].UPDATE = true;
        gui.canvases.meta[2].DRAW = true;
        settings.bindView = false;
        settings.uiLevel = GX_SETTINGS_UI_EXPERT;
        settings.uiThemePreset = GX_SETTINGS_UI_THEME_DEFAULT;
        settings.masterVolume = 1.0f;
        settings.resetFlag = false;
        settings.applyFlag = false;
        settings.saveFlag = false;
        if (gX_GUI_Template_Dispatch(gX_GUI_TEMPLATE_SETTINGS, 2) != 0) {
            gX_TraceLog(gX_LOG_INFO,
                "SETTINGS LIFECYCLE FAIL: settings template build");
            errors++;
        } else {
            gX_GUI_Element *volume =
                gX_Test_FindSliderFor(settingsCanvas, &settings.masterVolume);
            if (!volume) {
                gX_TraceLog(gX_LOG_INFO,
                    "SETTINGS LIFECYCLE FAIL: Volume slider missing");
                errors++;
            } else {
                input = (gX_Input){0};
                input.mouse.coord = (gX_F32v2){-100.0f, -100.0f};
                gX_GUI_Element_Update(volume, settingsCanvas);
                settings.masterVolume = 0.25f;
                for (gX_I32 frame = 0; frame < 3; frame++)
                    gX_GUI_Element_Update(volume, settingsCanvas);
                gX_GUI_Element_Text *vt =
                    gX_GUI_Element_Text_Get(volume, 0);
                if (fabsf(settings.masterVolume - 0.25f) > 0.0001f
                    || !vt || strstr((const char*)vt->text, "0.250") == NULL) {
                    gX_TraceLog(gX_LOG_INFO,
                        "SETTINGS LIFECYCLE FAIL: idle slider reverted external value (%.3f)",
                        (double)settings.masterVolume);
                    errors++;
                }
            }
            settings.masterVolume = 0.25f;
            settings.cameraSens = 7.5f;
            settings.cameraFov = 110.0f;
            settings.toolUiScale = 1.5f;
            settings.resetFlag = true;
            settings.dirtyFlag = true;
            settingsCanvas->refresh = false;
            gui.focusFirstPending = false;
            gui.refresh = false;
            gX_Settings_Update();
            if (fabsf(settings.masterVolume - 1.0f) > 0.0001f
                || fabsf(settings.cameraSens - 3.0f) > 0.0001f
                || fabsf(settings.cameraFov - 90.0f) > 0.0001f
                || fabsf(settings.toolUiScale - 1.25f) > 0.0001f
                || settings.resetFlag || !settings.dirtyFlag
                || !settingsCanvas->refresh || !gui.focusFirstPending) {
                gX_TraceLog(gX_LOG_INFO,
                    "SETTINGS LIFECYCLE FAIL: reset values or host refresh (%d/%d/%d)",
                    settingsCanvas->refresh, gui.focusFirstPending,
                    settings.resetFlag ? 1 : 0);
                errors++;
            }
            if (volume) {
                gX_GUI_Element_Update(volume, settingsCanvas);
                gX_GUI_Element_Text *vt =
                    gX_GUI_Element_Text_Get(volume, 0);
                if (fabsf(settings.masterVolume - 1.0f) > 0.0001f
                    || !vt || strstr((const char*)vt->text, "1.000") == NULL) {
                    gX_TraceLog(gX_LOG_INFO,
                        "SETTINGS LIFECYCLE FAIL: slider restored stale post-reset track (%.3f)",
                        (double)settings.masterVolume);
                    errors++;
                }
            }
        }

        // Key capture cancel/commit restores the originating focus slot.
        settings.bindView = true;
        input = (gX_Input){0};
        gX_GUI_Canvas_Clear(settingsCanvas);
        settingsCanvas->templateID = gX_GUI_TEMPLATE_NULL;
        gui.canvases.meta[2].UPDATE = true;
        gui.canvases.meta[2].DRAW = true;
        if (gX_GUI_Template_Dispatch(gX_GUI_TEMPLATE_SETTINGS, 2) != 0) {
            gX_TraceLog(gX_LOG_INFO,
                "SETTINGS LIFECYCLE FAIL: bindings template build");
            errors++;
        } else {
            gX_GUI_Element *hint = gX_Test_FindTextElement(settingsCanvas,
                (const gX_I8*)"Esc always backs out (recovery key)", false);
            if (!hint) {
                gX_TraceLog(gX_LOG_INFO,
                    "SETTINGS LIFECYCLE FAIL: idle capture hint missing");
                errors++;
            }
            gui.focusCanvasID = 2;
            gui.focusElementID = 17;
            gui.focusRestoreCanvasID = -1;
            gui.focusRestoreElementID = -1;
            settings.bindKeys[gX_BIND_MOVE_FORWARD][0] = gX_KEY_W;
            gX_GUI_BindCaptureContext ctx = { gX_BIND_MOVE_FORWARD, 0 };
            settingsCanvas->refresh = false;
            gX_Widget_OnClick_CaptureBind((gX_I0*)&ctx);
            if (!input.bindCaptureActive
                || !input.bindCaptureRestoreFocus
                || input.bindCaptureFocusCanvas != 2
                || input.bindCaptureFocusElement != 17
                || gui.focusCanvasID != -1 || !settingsCanvas->refresh) {
                gX_TraceLog(gX_LOG_INFO,
                    "SETTINGS LIFECYCLE FAIL: capture start did not preserve origin");
                errors++;
            }
            if (!gX_Input_Bind_CaptureKey(gX_KEY_ESCAPE)
                || input.bindCaptureActive
                || input.bindCaptureRestoreFocus
                || settings.bindKeys[gX_BIND_MOVE_FORWARD][0] != gX_KEY_W
                || gui.focusRestoreCanvasID != 2
                || gui.focusRestoreElementID != 17) {
                gX_TraceLog(gX_LOG_INFO,
                    "SETTINGS LIFECYCLE FAIL: Escape did not cancel capture/restore focus");
                errors++;
            }
            gui.focusCanvasID = 2;
            gui.focusElementID = 17;
            gui.focusRestoreCanvasID = -1;
            gui.focusRestoreElementID = -1;
            gX_Widget_OnClick_CaptureBind((gX_I0*)&ctx);
            if (!gX_Input_Bind_CaptureKey(gX_KEY_K)
                || input.bindCaptureActive
                || settings.bindKeys[gX_BIND_MOVE_FORWARD][0] != gX_KEY_K
                || !settings.dirtyFlag
                || gui.focusRestoreCanvasID != 2
                || gui.focusRestoreElementID != 17) {
                gX_TraceLog(gX_LOG_INFO,
                    "SETTINGS LIFECYCLE FAIL: capture commit/restore wrong");
                errors++;
            }
            input.bindCaptureActive = true;
            input.bindCaptureRestoreFocus = true;
            input.bindCaptureFocusCanvas = 2;
            input.bindCaptureFocusElement = 17;
            gX_Input_Bind_CancelCapture();
            if (input.bindCaptureActive || input.bindCaptureRestoreFocus
                || input.bindCaptureFocusCanvas != -1
                || input.bindCaptureFocusElement != -1) {
                gX_TraceLog(gX_LOG_INFO,
                    "SETTINGS LIFECYCLE FAIL: clear capture left stale restore fields");
                errors++;
            }
            input.bindCaptureActive = true;
            gX_GUI_Canvas_Clear(settingsCanvas);
            settingsCanvas->templateID = gX_GUI_TEMPLATE_NULL;
            gui.canvases.meta[2].UPDATE = true;
            gui.canvases.meta[2].DRAW = true;
            if (gX_GUI_Template_Dispatch(gX_GUI_TEMPLATE_SETTINGS, 2) != 0
                || !gX_Test_FindTextElement(settingsCanvas,
                    (const gX_I8*)"Press a key; Esc cancels capture", false)) {
                gX_TraceLog(gX_LOG_INFO,
                    "SETTINGS LIFECYCLE FAIL: active capture hint missing");
                errors++;
            }
            maindata.masterIndex = gX_SCENE_TITLE;
            gui.state.SHOW_MENU = true;
            settings.bindView = true;
            input.bindCaptureActive = true;
            input.bindCaptureRestoreFocus = true;
            input.bindCaptureFocusCanvas = 2;
            input.bindCaptureFocusElement = 17;
            gui.focusFirstPending = false;
            if (!gX_GUI_Handle_Back() || settings.bindView
                || input.bindCaptureActive
                || input.bindCaptureRestoreFocus
                || !gui.focusFirstPending) {
                gX_TraceLog(gX_LOG_INFO,
                    "SETTINGS LIFECYCLE FAIL: pad Back did not cancel capture and leave bindings");
                errors++;
            }
        }
        gX_GUI_Canvas_Unload(settingsCanvas);
        gX_Heap_DeInit(&gui.canvases);
    }

    if (hadOldPath)
        setenv("GX_SETTINGS_PATH", (const char*)oldPathCopy, 1);
    else
        unsetenv("GX_SETTINGS_PATH");
    if (hadOldNoSave)
        setenv("GX_NO_SETTINGS_SAVE", (const char*)oldNoSaveCopy, 1);
    else
        unsetenv("GX_NO_SETTINGS_SAVE");
    gX_Heap_Zero(&gui.canvases);
    gui.canvases = savedCanvases;
    gui.menuCanvas = savedMenuCanvas;
    gui.state.SHOW_MSG = savedShowMsg;
    gui.state.SHOW_MENU = savedShowMenu;
    memcpy(gui.state.toastMessage, savedToast, sizeof(savedToast));
    gui.focusCanvasID = savedFocusCanvas;
    gui.focusElementID = savedFocusElement;
    gui.focusRestoreCanvasID = savedRestoreCanvas;
    gui.focusRestoreElementID = savedRestoreElement;
    gui.focusFirstPending = savedFocusFirst;
    gui.refresh = savedRefresh;
    gui.make = savedMake;
    gui.makeAmount = savedMakeAmount;
    memcpy(gui.makeToken, savedMakeToken, sizeof(gui.makeToken));
    memcpy(gui.canvasToken, savedCanvasToken, sizeof(gui.canvasToken));
    input = savedInput;
    settings = savedSettings;
    maindata.masterIndex = savedScene;
    gX_GUI_Template_TitleGX_SetView(savedTitleView);
    gui.focusFirstPending = savedFocusFirst;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "SETTINGS lifecycle tests: all passed");
    return errors;
}

//ai: GX-I244 — cursor stack rejects full-stack pushes and overlength owners.
static gX_I32 gX_Tests_CursorOwnership(gX_I0) {
    gX_I32 errors = 0;
    gX_Input savedInput = input;
    gX_I8 owner[40];
    gX_Cursor_Reset(GX_CURSOR_STATE_UI);
    for (gX_I32 i = 0; i < 9; i++) {
        snprintf((char *)owner, sizeof(owner), "owner%ld", (long)i);
        gX_Cursor_Push(GX_CURSOR_STATE_CAPTURED, owner, 10 + i);
    }
    if (strcmp((const char *)gX_Cursor_Owner(), "owner7") != 0
        || gX_Cursor_Get() != GX_CURSOR_STATE_CAPTURED) {
        gX_TraceLog(gX_LOG_INFO,
            "CURSOR OWNERSHIP FAIL: ninth push was not rejected");
        errors++;
    }
    gX_Cursor_Pop("owner8");
    if (strcmp((const char *)gX_Cursor_Owner(), "owner7") != 0) {
        gX_TraceLog(gX_LOG_INFO,
            "CURSOR OWNERSHIP FAIL: rejected owner entered stack");
        errors++;
    }
    gX_Cursor_Push(GX_CURSOR_STATE_UI, "owner3", 77);
    if (strcmp((const char *)gX_Cursor_Owner(), "owner3") != 0
        || gX_Cursor_Get() != GX_CURSOR_STATE_UI) {
        gX_TraceLog(gX_LOG_INFO,
            "CURSOR OWNERSHIP FAIL: full-stack owner update failed");
        errors++;
    }
    gX_Cursor_Pop("owner3");
    if (strcmp((const char *)gX_Cursor_Owner(), "owner7") != 0) errors++;
    gX_Cursor_Pop("owner7");
    if (strcmp((const char *)gX_Cursor_Owner(), "owner6") != 0) errors++;
    gX_Cursor_Push(GX_CURSOR_STATE_CAPTURED, "owner8", 99);
    if (strcmp((const char *)gX_Cursor_Owner(), "owner8") != 0
        || gX_Cursor_Get() != GX_CURSOR_STATE_CAPTURED) errors++;
    gX_Cursor_Reset(GX_CURSOR_STATE_UI);
    for (gX_I32 i = 0; i < 32; i++) owner[i] = 'x';
    owner[32] = '\0';
    gX_Cursor_Push(GX_CURSOR_STATE_CAPTURED, owner, 100);
    if (gX_Cursor_Get() != GX_CURSOR_STATE_UI
        || strcmp((const char *)gX_Cursor_Owner(), "scene") != 0) {
        gX_TraceLog(gX_LOG_INFO,
            "CURSOR OWNERSHIP FAIL: 32-byte owner was accepted");
        errors++;
    }
    gX_Cursor_Pop(owner);
    owner[31] = '\0';
    gX_Cursor_Push(GX_CURSOR_STATE_CAPTURED, owner, 100);
    if (gX_Cursor_Get() != GX_CURSOR_STATE_CAPTURED
        || strcmp((const char *)gX_Cursor_Owner(), (const char *)owner) != 0) {
        gX_TraceLog(gX_LOG_INFO,
            "CURSOR OWNERSHIP FAIL: 31-byte owner was rejected");
        errors++;
    }
    gX_Cursor_Reset(GX_CURSOR_STATE_UI);
    input = savedInput;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "CURSOR ownership tests: all passed");
    return errors;
}

//opencode: v0.6.0 — GUI word-wrap tests (headless: mock glyph measurement)
typedef gX_F32 (*gX_GUI_TextMeasureFn)(const gX_I8 *segment, gX_I0 *userData);
extern gX_I32 gX_GUI_Element_Text_Wrap(const gX_I8 *text, gX_F32 maxWidth,
                                       gX_GUI_TextMeasureFn measure, gX_I0 *userData,
                                       gX_I8 *out, gX_U32 outSize);
extern gX_I32 gX_GUI_Element_Text_WrapEx(const gX_I8 *text, gX_F32 maxWidth,
                                         gX_GUI_TextMeasureFn measure, gX_I0 *userData,
                                         gX_I8 *out, gX_U32 outSize,
                                         gX_I1 *truncated);
extern gX_I32 gX_GUI_Element_Text_Ellipsize(gX_I8 *text, gX_U32 capacity,
                                            gX_I32 keep);
extern gX_I32 gX_GUI_Element_Text_EllipsizeFit(const gX_I8 *text, gX_F32 maxWidth,
                                               gX_GUI_TextMeasureFn measure,
                                               gX_I0 *userData,
                                               gX_I8 *out, gX_U32 outSize);
extern gX_I32 gX_GUI_Element_Text_EllipsizeWrapped(const gX_I8 *text, gX_F32 maxWidth,
                                                   gX_GUI_TextMeasureFn measure,
                                                   gX_I0 *userData,
                                                   gX_I8 *out, gX_U32 outSize);
static gX_F32 gX_Test_Wrap_Measure(const gX_I8 *segment, gX_I0 *userData) {
    (void)userData;
    gX_F32 w = 0.0f;
    for (const gX_U8 *p = (const gX_U8*)segment; *p; ) {
        if ((*p & 0x80) == 0) { w += 8.0f; p++; }
        else { w += 16.0f; p += ((*p & 0xE0) == 0xE0) ? 3 : 2; }
    }
    return w;
}

static gX_I1 gX_Test_Utf8Valid(const gX_I8 *s) {
    const gX_U8 *p = (const gX_U8*)s;
    while (*p) {
        gX_U32 n;
        if ((*p & 0x80) == 0) n = 1;
        else if ((*p & 0xE0) == 0xC0) n = 2;
        else if ((*p & 0xF0) == 0xE0) n = 3;
        else if ((*p & 0xF8) == 0xF0) n = 4;
        else return false;
        for (gX_U32 i = 1; i < n; i++)
            if ((p[i] & 0xC0) != 0x80) return false;
        p += n;
    }
    return true;
}
static gX_I32 gX_Tests_Wrap(gX_I0) {
    gX_I32 errors = 0;
    gX_I8 out[512];
    const gX_I8 *in;
    const gX_I8 *want;

    in = "the quick brown fox jumps over";
    want = "the quick\nbrown fox\njumps over";
    gX_GUI_Element_Text_Wrap(in, 80.0f, gX_Test_Wrap_Measure, NULL, out, sizeof(out));
    if (strcmp(out, want) != 0) { gX_TraceLog(gX_LOG_INFO, "WRAP 1 FAIL: got [%s] want [%s]", out, want); errors++; }

    in = "1234567890";
    want = "1234567890";
    gX_GUI_Element_Text_Wrap(in, 80.0f, gX_Test_Wrap_Measure, NULL, out, sizeof(out));
    if (strcmp(out, want) != 0) { gX_TraceLog(gX_LOG_INFO, "WRAP 2 FAIL: got [%s]", out); errors++; }

    in = "abcdefghijklmnop";
    want = "abcdefghijklmnop";
    gX_GUI_Element_Text_Wrap(in, 80.0f, gX_Test_Wrap_Measure, NULL, out, sizeof(out));
    if (strcmp(out, want) != 0) { gX_TraceLog(gX_LOG_INFO, "WRAP 3 FAIL: got [%s]", out); errors++; }

    in = "\xe4\xbd\xa0\xe5\xa5\xbd\xe4\xb8\x96\xe7\x95\x8c" "abc"; // 你好世界abc
    want = "\xe4\xbd\xa0\xe5\xa5\xbd\xe4\xb8\x96\n" "\xe7\x95\x8c" "abc"; // 你好世\n界abc
    gX_GUI_Element_Text_Wrap(in, 48.0f, gX_Test_Wrap_Measure, NULL, out, sizeof(out));
    if (strcmp(out, want) != 0) { gX_TraceLog(gX_LOG_INFO, "WRAP 4 (CJK) FAIL: got [%s]", out); errors++; }

    in = "ab\ncd";
    want = "ab\ncd";
    gX_GUI_Element_Text_Wrap(in, 200.0f, gX_Test_Wrap_Measure, NULL, out, sizeof(out));
    if (strcmp(out, want) != 0) { gX_TraceLog(gX_LOG_INFO, "WRAP 5 FAIL: got [%s]", out); errors++; }

    in = "aa   bb";
    want = "aa   bb";
    gX_GUI_Element_Text_Wrap(in, 200.0f, gX_Test_Wrap_Measure, NULL, out, sizeof(out));
    if (strcmp(out, want) != 0) { gX_TraceLog(gX_LOG_INFO, "WRAP 6 (spaces) FAIL: got [%s]", out); errors++; }

    in = "";
    if (gX_GUI_Element_Text_Wrap(in, 80.0f, gX_Test_Wrap_Measure, NULL, out, sizeof(out)) != 0 || out[0] != '\0')
        { gX_TraceLog(gX_LOG_INFO, "WRAP 7 (empty) FAIL"); errors++; }

    in = "abcdefghij";
    gX_GUI_Element_Text_Wrap(in, 200.0f, gX_Test_Wrap_Measure, NULL, out, 6);
    if (strlen(out) >= 6 || out[5] != '\0') { gX_TraceLog(gX_LOG_INFO, "WRAP 8 (cap) FAIL: got [%s]", out); errors++; }

    //[ai: idea=GX-I326, reason="LL-01 wrap/ellipsis terminator and capacity canaries"]
    out[0] = 'X';
    if (gX_GUI_Element_Text_Wrap("ab", 200.0f, gX_Test_Wrap_Measure,
            NULL, out, 1) != 0 || out[0] != '\0') {
        gX_TraceLog(gX_LOG_INFO, "WRAP LL01a FAIL: cap1"); errors++;
    }
    memset(out, 0x5A, sizeof(out));
    gX_I32 nnewline = gX_GUI_Element_Text_Wrap("ab\ncd", 200.0f,
        gX_Test_Wrap_Measure, NULL, out, 4);
    if (nnewline != 3 || strcmp(out, "ab\n") != 0
        || (gX_U8)out[4] != 0x5A) {
        gX_TraceLog(gX_LOG_INFO, "WRAP LL01b FAIL: newline cap"); errors++;
    }
    {
        const gX_I8 *multi = "\xe4\xbd\xa0\xe5\xa5\xbd\nab\ncd ef";
        gX_I8 guard[32];
        gX_I1 boundsOk = true;
        for (gX_U32 cap = 1; cap <= 8 && boundsOk; cap++) {
            memset(guard, 0x5A, sizeof(guard));
            gX_I8 *slot = guard + 8;
            gX_I32 n = gX_GUI_Element_Text_Wrap(multi, 16.0f,
                gX_Test_Wrap_Measure, NULL, slot, cap);
            if (n < 0 || (gX_U32)n >= cap
                || memchr(slot, '\0', cap) == NULL || slot[n] != '\0'
                || !gX_Test_Utf8Valid(slot)) {
                boundsOk = false;
                break;
            }
            for (gX_U32 bi = 0; bi < 8; bi++)
                if ((gX_U8)guard[bi] != 0x5A) boundsOk = false;
            for (gX_U32 ai = 8 + cap; ai < sizeof(guard); ai++)
                if ((gX_U8)guard[ai] != 0x5A) boundsOk = false;
        }
        if (!boundsOk) {
            gX_TraceLog(gX_LOG_INFO, "WRAP LL01c FAIL: CJK/newline caps"); errors++;
        }
        gX_I8 longIn[gX_GUI_ELEMENT_TEXT_MAX];
        for (gX_U32 i = 0; i + 1 < sizeof(longIn); i++)
            longIn[i] = (i % 17 == 16) ? '\n' : 'a';
        longIn[sizeof(longIn) - 1] = '\0';
        memset(guard, 0x5A, sizeof(guard));
        gX_I32 longN = gX_GUI_Element_Text_Wrap(longIn, 40.0f,
            gX_Test_Wrap_Measure, NULL, guard + 4, 24);
        if (longN < 0 || longN >= 24
            || memchr(guard + 4, '\0', 24) == NULL
            || (gX_U8)guard[3] != 0x5A || (gX_U8)guard[28] != 0x5A) {
            gX_TraceLog(gX_LOG_INFO, "WRAP LL01d FAIL: 255-byte lines"); errors++;
        }
    }
    {
        gX_I8 ell[16];
        memset(ell, 'Z', sizeof(ell));
        if (gX_GUI_Element_Text_Ellipsize(ell, 3, 1) != 0
            || ell[0] != 'Z') {
            gX_TraceLog(gX_LOG_INFO, "WRAP LL01e FAIL: ellipsis cap<4"); errors++;
        }
        memset(ell, 'Z', sizeof(ell));
        memcpy(ell + 1, "abcdef", 7);
        ell[7] = 'Z';
        if (gX_GUI_Element_Text_Ellipsize(ell + 1, 6, 99) != 5
            || strcmp(ell + 1, "ab...") != 0
            || ell[0] != 'Z' || ell[7] != 'Z') {
            gX_TraceLog(gX_LOG_INFO, "WRAP LL01f FAIL: ellipsis clamp"); errors++;
        }
    }

    {
        gX_I1 trunc = true;
        gX_I32 wn = gX_GUI_Element_Text_WrapEx("\n\nab", 200.0f,
            gX_Test_Wrap_Measure, NULL, out, (gX_U32)sizeof(out), &trunc);
        if (wn != 4 || strcmp(out, "\n\nab") != 0 || trunc) {
            gX_TraceLog(gX_LOG_INFO, "WRAP LEAD FAIL: got [%s] n=%d trunc=%d",
                out, wn, (gX_I32)trunc); errors++;
        }
        trunc = false;
        wn = gX_GUI_Element_Text_WrapEx("ab", 200.0f,
            gX_Test_Wrap_Measure, NULL, out, 64, &trunc);
        if (wn != 2 || strcmp(out, "ab") != 0 || trunc) {
            gX_TraceLog(gX_LOG_INFO, "WRAP FLAG 1 FAIL: [%s] n=%d trunc=%d",
                out, wn, (gX_I32)trunc); errors++;
        }
        trunc = false;
        wn = gX_GUI_Element_Text_WrapEx("ab\ncd", 200.0f,
            gX_Test_Wrap_Measure, NULL, out, 4, &trunc);
        if (wn != 3 || strcmp(out, "ab\n") != 0 || !trunc) {
            gX_TraceLog(gX_LOG_INFO, "WRAP FLAG 2 FAIL: [%s] n=%d trunc=%d",
                out, wn, (gX_I32)trunc); errors++;
        }
        trunc = true;
        wn = gX_GUI_Element_Text_WrapEx("ab\ncd", 200.0f,
            gX_Test_Wrap_Measure, NULL, out, 6, &trunc);
        if (wn != 5 || strcmp(out, "ab\ncd") != 0 || trunc) {
            gX_TraceLog(gX_LOG_INFO, "WRAP FLAG 3 FAIL: [%s] n=%d trunc=%d",
                out, wn, (gX_I32)trunc); errors++;
        }
        trunc = true;
        wn = gX_GUI_Element_Text_WrapEx("A\xE4\xBD\xA0\nB", 200.0f,
            gX_Test_Wrap_Measure, NULL, out, 4, &trunc);
        if (wn != 1 || strcmp(out, "A") != 0 || !trunc) {
            gX_TraceLog(gX_LOG_INFO, "WRAP PREFIX FAIL: [%s] n=%d trunc=%d",
                out, wn, (gX_I32)trunc); errors++;
        }
        wn = gX_GUI_Element_Text_Wrap("ab \ncd", 200.0f,
            gX_Test_Wrap_Measure, NULL, out, (gX_U32)sizeof(out));
        if (wn != 5 || strcmp(out, "ab\ncd") != 0) {
            gX_TraceLog(gX_LOG_INFO, "WRAP WS 1 FAIL: got [%s]", out); errors++;
        }
        wn = gX_GUI_Element_Text_Wrap("ab\t\ncd", 200.0f,
            gX_Test_Wrap_Measure, NULL, out, (gX_U32)sizeof(out));
        if (wn != 5 || strcmp(out, "ab\ncd") != 0) {
            gX_TraceLog(gX_LOG_INFO, "WRAP WS 2 FAIL: got [%s]", out); errors++;
        }
        wn = gX_GUI_Element_Text_Wrap(" \nabc", 200.0f,
            gX_Test_Wrap_Measure, NULL, out, (gX_U32)sizeof(out));
        if (wn != 4 || strcmp(out, "\nabc") != 0) {
            gX_TraceLog(gX_LOG_INFO, "WRAP WS 3 FAIL: got [%s]", out); errors++;
        }
        wn = gX_GUI_Element_Text_Wrap("ab \n \ncd", 200.0f,
            gX_Test_Wrap_Measure, NULL, out, (gX_U32)sizeof(out));
        if (wn != 6 || strcmp(out, "ab\n\ncd") != 0) {
            gX_TraceLog(gX_LOG_INFO, "WRAP WS 4 FAIL: got [%s]", out); errors++;
        }
    }
    {
        gX_I8 cjkIn[256];
        for (gX_U32 i = 0; i < 85; i++) {
            cjkIn[i * 3] = (gX_I8)0xE4;
            cjkIn[i * 3 + 1] = (gX_I8)0xBD;
            cjkIn[i * 3 + 2] = (gX_I8)0xA0;
        }
        cjkIn[255] = '\0';
        gX_I8 fullWrapped[512];
        gX_I1 fullTrunc = true;
        gX_I32 fullN = gX_GUI_Element_Text_WrapEx(cjkIn, 48.0f,
            gX_Test_Wrap_Measure, NULL, fullWrapped,
            (gX_U32)sizeof(fullWrapped), &fullTrunc);
        gX_I8 guard[96];
        gX_I1 boundsOk = (fullN > 0 && !fullTrunc && gX_Test_Utf8Valid(fullWrapped));
        for (gX_U32 cap = 1; cap <= 64 && boundsOk; cap++) {
            memset(guard, 0x5A, sizeof(guard));
            gX_I1 trunc = false;
            gX_I8 *slot = guard + 16;
            gX_I32 n = gX_GUI_Element_Text_WrapEx(cjkIn, 48.0f,
                gX_Test_Wrap_Measure, NULL, slot, cap, &trunc);
            if (n < 0 || (gX_U32)n >= cap || slot[n] != '\0'
                || (gX_U32)strlen(slot) != (gX_U32)n
                || strncmp(slot, fullWrapped, (size_t)n) != 0
                || !trunc || !gX_Test_Utf8Valid(slot)) {
                boundsOk = false;
                break;
            }
            for (gX_U32 bi = 0; bi < 16; bi++)
                if ((gX_U8)guard[bi] != 0x5A) boundsOk = false;
            for (gX_U32 ai = 16 + cap; ai < sizeof(guard); ai++)
                if ((gX_U8)guard[ai] != 0x5A) boundsOk = false;
        }
        if (!boundsOk) {
            gX_TraceLog(gX_LOG_INFO, "WRAP CJK CAP FAIL: utf8 or canary"); errors++;
        }
        gX_I8 wrapped[256];
        gX_I1 trunc = false;
        gX_I32 wn = gX_GUI_Element_Text_WrapEx(cjkIn, 48.0f,
            gX_Test_Wrap_Measure, NULL, wrapped, (gX_U32)sizeof(wrapped), &trunc);
        gX_I8 fitted[256];
        gX_I32 fn = gX_GUI_Element_Text_EllipsizeWrapped(
            wrapped, 40.0f, gX_Test_Wrap_Measure, NULL, fitted,
            (gX_U32)sizeof(fitted));
        if (wn <= 0 || !trunc || !gX_Test_Utf8Valid(wrapped)
            || (gX_U32)strlen(wrapped) != (gX_U32)wn
            || strncmp(wrapped, fullWrapped, (size_t)wn) != 0
            || fn <= 0 || fn >= (gX_I32)sizeof(fitted)
            || fitted[fn] != '\0' || !gX_Test_Utf8Valid(fitted)
            || strcmp(fitted, wrapped) == 0) {
            gX_TraceLog(gX_LOG_INFO,
                "WRAP CJK FIT FAIL: wn=%d trunc=%d fn=%d", wn,
                (gX_I32)trunc, fn); errors++;
        }
    }
    {
        gX_I8 big[264];
        memset(big, 'A', 257);
        big[255] = '\0';
        gX_I1 trunc = true;
        gX_I32 wn = gX_GUI_Element_Text_WrapEx(big, 5000.0f,
            gX_Test_Wrap_Measure, NULL, out, (gX_U32)sizeof(out), &trunc);
        if (wn != 255 || strncmp(out, big, 255) != 0 || out[255] != '\0'
            || trunc) {
            gX_TraceLog(gX_LOG_INFO, "WRAP BIG 255 FAIL: n=%d trunc=%d",
                wn, (gX_I32)trunc); errors++;
        }
        big[255] = 'A';
        big[256] = '\0';
        trunc = false;
        wn = gX_GUI_Element_Text_WrapEx(big, 5000.0f,
            gX_Test_Wrap_Measure, NULL, out, (gX_U32)sizeof(out), &trunc);
        if (wn != 255 || strncmp(out, big, 255) != 0 || !trunc) {
            gX_TraceLog(gX_LOG_INFO, "WRAP BIG 256 FAIL: n=%d trunc=%d",
                wn, (gX_I32)trunc); errors++;
        }
        big[256] = 'A';
        big[257] = '\0';
        trunc = false;
        wn = gX_GUI_Element_Text_WrapEx(big, 5000.0f,
            gX_Test_Wrap_Measure, NULL, out, (gX_U32)sizeof(out), &trunc);
        if (wn != 255 || strncmp(out, big, 255) != 0 || !trunc) {
            gX_TraceLog(gX_LOG_INFO, "WRAP BIG 257 FAIL: n=%d trunc=%d",
                wn, (gX_I32)trunc); errors++;
        }
        memset(big, 'A', 253);
        big[253] = (gX_I8)0xC3;
        big[254] = (gX_I8)0xA9;
        big[255] = 'A';
        big[256] = '\0';
        trunc = false;
        wn = gX_GUI_Element_Text_WrapEx(big, 5000.0f,
            gX_Test_Wrap_Measure, NULL, out, (gX_U32)sizeof(out), &trunc);
        if (wn != 255 || strncmp(out, big, 255) != 0 || !trunc
            || !gX_Test_Utf8Valid(out)) {
            gX_TraceLog(gX_LOG_INFO, "WRAP BIG UTF8 FAIL: n=%d trunc=%d",
                wn, (gX_I32)trunc); errors++;
        }
        trunc = true;
        wn = gX_GUI_Element_Text_WrapEx("   \t", 100.0f,
            gX_Test_Wrap_Measure, NULL, out, 64, &trunc);
        if (wn != 0 || out[0] != '\0' || trunc) {
            gX_TraceLog(gX_LOG_INFO, "WRAP WS EMPTY FAIL: [%s] n=%d trunc=%d",
                out, wn, (gX_I32)trunc); errors++;
        }
        gX_I8 lead[258];
        lead[0] = ' ';
        memset(lead + 1, 'A', 255);
        lead[256] = '\0';
        trunc = true;
        wn = gX_GUI_Element_Text_WrapEx(lead, 5000.0f,
            gX_Test_Wrap_Measure, NULL, out, (gX_U32)sizeof(out), &trunc);
        if (wn != 255 || strncmp(out, lead + 1, 255) != 0
            || out[0] == '\n' || trunc) {
            gX_TraceLog(gX_LOG_INFO, "WRAP LEAD WS FAIL: n=%d trunc=%d",
                wn, (gX_I32)trunc); errors++;
        }
    }

    if (errors == 0) gX_TraceLog(gX_LOG_INFO, "GUI WRAP tests: all passed");
    return errors;
}

//[ai: idea=GX-I363, reason="headless measured ellipsis and wrapped-line fitting with UTF-8 and mixed widths"]
static gX_F32 gX_Test_Ellipsis_Measure(const gX_I8 *segment, gX_I0 *userData) {
    (void)userData;
    gX_F32 w = 0.0f;
    for (const gX_U8 *p = (const gX_U8*)segment; *p; ) {
        if ((*p & 0x80) == 0) {
            if (*p == 'i') w += 4.0f;
            else if (*p == 'W') w += 20.0f;
            else if (*p == '.') w += 6.0f;
            else w += 10.0f;
            p++;
        } else if ((*p & 0xE0) == 0xC0) {
            w += 12.0f;
            p += 2;
        } else if ((*p & 0xF0) == 0xE0) {
            w += 18.0f;
            p += 3;
        } else {
            w += 20.0f;
            p += 4;
        }
    }
    return w;
}

static gX_I32 gX_Tests_TextEllipsis(gX_I0) {
    gX_I32 errors = 0;
    gX_I8 out[64];
    gX_I8 guard[32];
    gX_I32 n;

    n = gX_GUI_Element_Text_EllipsizeFit("WWWWWWWWWWWW", 100.0f,
        gX_Test_Ellipsis_Measure, NULL, out, (gX_U32)sizeof(out));
    if (n != 7 || strcmp(out, "WWWW...") != 0
        || gX_Test_Ellipsis_Measure(out, NULL) > 100.0f) {
        gX_TraceLog(gX_LOG_INFO, "ELLIPSIS FIT 1 FAIL: got [%s] n=%d", out, n);
        errors++;
    }

    n = gX_GUI_Element_Text_EllipsizeFit("iiiiWWWWWWWW", 100.0f,
        gX_Test_Ellipsis_Measure, NULL, out, (gX_U32)sizeof(out));
    if (n != 10 || strcmp(out, "iiiiWWW...") != 0
        || gX_Test_Ellipsis_Measure(out, NULL) > 100.0f) {
        gX_TraceLog(gX_LOG_INFO, "ELLIPSIS FIT 2 FAIL: got [%s] n=%d", out, n);
        errors++;
    }

    n = gX_GUI_Element_Text_EllipsizeFit("ab\xE4\xBD\xA0\xE5\xA5\xBD", 48.0f,
        gX_Test_Ellipsis_Measure, NULL, out, (gX_U32)sizeof(out));
    if (n != 5 || strcmp(out, "ab...") != 0) {
        gX_TraceLog(gX_LOG_INFO, "ELLIPSIS FIT 3 FAIL: utf8 got [%s] n=%d", out, n);
        errors++;
    }

    n = gX_GUI_Element_Text_EllipsizeFit(
        "\xE4\xBD\xA0\xE5\xA5\xBD\xE4\xB8\x96\xE7\x95\x8C", 60.0f,
        gX_Test_Ellipsis_Measure, NULL, out, (gX_U32)sizeof(out));
    if (n != 9 || strcmp(out, "\xE4\xBD\xA0\xE5\xA5\xBD...") != 0) {
        gX_TraceLog(gX_LOG_INFO, "ELLIPSIS FIT 4 FAIL: cjk got [%s] n=%d", out, n);
        errors++;
    }

    out[0] = 'X';
    n = gX_GUI_Element_Text_EllipsizeFit("WWW", 17.0f,
        gX_Test_Ellipsis_Measure, NULL, out, (gX_U32)sizeof(out));
    if (n != 0 || out[0] != '\0') {
        gX_TraceLog(gX_LOG_INFO, "ELLIPSIS FIT 5 FAIL: ellipsis too wide [%s]", out);
        errors++;
    }
    n = gX_GUI_Element_Text_EllipsizeFit("WWW", 18.0f,
        gX_Test_Ellipsis_Measure, NULL, out, (gX_U32)sizeof(out));
    if (n != 3 || strcmp(out, "...") != 0) {
        gX_TraceLog(gX_LOG_INFO, "ELLIPSIS FIT 6 FAIL: bare ellipsis [%s]", out);
        errors++;
    }

    memset(guard, 0x5A, sizeof(guard));
    n = gX_GUI_Element_Text_EllipsizeFit("WWWWWWWWWWWW", 1000.0f,
        gX_Test_Ellipsis_Measure, NULL, guard + 8, 8);
    if (n != 7 || strcmp(guard + 8, "WWWW...") != 0
        || (gX_U8)guard[7] != 0x5A || (gX_U8)guard[16] != 0x5A) {
        gX_TraceLog(gX_LOG_INFO, "ELLIPSIS FIT 7 FAIL: output cap");
        errors++;
    }
    memset(guard, 0x5A, sizeof(guard));
    n = gX_GUI_Element_Text_EllipsizeFit("WWWW", 100.0f,
        gX_Test_Ellipsis_Measure, NULL, guard + 8, 4);
    if (n != 3 || strcmp(guard + 8, "...") != 0
        || (gX_U8)guard[7] != 0x5A || (gX_U8)guard[12] != 0x5A) {
        gX_TraceLog(gX_LOG_INFO, "ELLIPSIS FIT 8 FAIL: outSize 4");
        errors++;
    }
    memset(guard, 0x5A, sizeof(guard));
    n = gX_GUI_Element_Text_EllipsizeFit("WWWW", 100.0f,
        gX_Test_Ellipsis_Measure, NULL, guard + 8, 3);
    if (n != -1 || (gX_U8)guard[8] != 0x5A) {
        gX_TraceLog(gX_LOG_INFO, "ELLIPSIS FIT 9 FAIL: outSize 3 touched");
        errors++;
    }
    if (gX_GUI_Element_Text_EllipsizeFit(NULL, 100.0f,
            gX_Test_Ellipsis_Measure, NULL, out, (gX_U32)sizeof(out)) != -1
        || gX_GUI_Element_Text_EllipsizeFit("WW", 100.0f,
            NULL, NULL, out, (gX_U32)sizeof(out)) != -1
        || gX_GUI_Element_Text_EllipsizeFit("WW", 100.0f,
            gX_Test_Ellipsis_Measure, NULL, NULL, 8) != -1) {
        gX_TraceLog(gX_LOG_INFO, "ELLIPSIS FIT 10 FAIL: invalid args");
        errors++;
    }

    n = gX_GUI_Element_Text_EllipsizeWrapped("WWWWWWWWWW\nshort\nWWWWWWWWWW",
        100.0f, gX_Test_Ellipsis_Measure, NULL, out, (gX_U32)sizeof(out));
    if (n != 21 || strcmp(out, "WWWW...\nshort\nWWWW...") != 0) {
        gX_TraceLog(gX_LOG_INFO, "ELLIPSIS WRAP 1 FAIL: got [%s] n=%d", out, n);
        errors++;
    }

    n = gX_GUI_Element_Text_EllipsizeWrapped(
        "ab\xE4\xBD\xA0\xE5\xA5\xBD\nok", 48.0f,
        gX_Test_Ellipsis_Measure, NULL, out, (gX_U32)sizeof(out));
    if (n != 8 || strcmp(out, "ab...\nok") != 0) {
        gX_TraceLog(gX_LOG_INFO, "ELLIPSIS WRAP 2 FAIL: utf8 got [%s] n=%d", out, n);
        errors++;
    }

    n = gX_GUI_Element_Text_EllipsizeWrapped("\nWWWWWW\ni\n", 17.0f,
        gX_Test_Ellipsis_Measure, NULL, out, (gX_U32)sizeof(out));
    if (n != 4 || strcmp(out, "\n\ni\n") != 0) {
        gX_TraceLog(gX_LOG_INFO, "ELLIPSIS WRAP 3 FAIL: too wide [%s] n=%d", out, n);
        errors++;
    }

    n = gX_GUI_Element_Text_EllipsizeWrapped("ab\ncd", 100.0f,
        gX_Test_Ellipsis_Measure, NULL, out, (gX_U32)sizeof(out));
    if (n != 5 || strcmp(out, "ab\ncd") != 0) {
        gX_TraceLog(gX_LOG_INFO, "ELLIPSIS WRAP 4 FAIL: unchanged [%s] n=%d", out, n);
        errors++;
    }

    n = gX_GUI_Element_Text_EllipsizeWrapped("AAAA\nWWWWWWWWWW", 48.0f,
        gX_Test_Ellipsis_Measure, NULL, out, (gX_U32)sizeof(out));
    if (n != 9 || strcmp(out, "AAAA\nW...") != 0) {
        gX_TraceLog(gX_LOG_INFO, "ELLIPSIS WRAP 7 FAIL: hardline [%s] n=%d", out, n);
        errors++;
    }

    memset(guard, 0x5A, sizeof(guard));
    n = gX_GUI_Element_Text_EllipsizeWrapped("WWWWWWWWWW\nWWWWWWWWWW", 100.0f,
        gX_Test_Ellipsis_Measure, NULL, guard + 8, 8);
    if (n != 7 || strcmp(guard + 8, "WWWW...") != 0
        || (gX_U8)guard[7] != 0x5A || (gX_U8)guard[16] != 0x5A) {
        gX_TraceLog(gX_LOG_INFO, "ELLIPSIS WRAP 5 FAIL: output cap");
        errors++;
    }
    memset(guard, 0x5A, sizeof(guard));
    n = gX_GUI_Element_Text_EllipsizeWrapped("ab", 100.0f,
        gX_Test_Ellipsis_Measure, NULL, guard + 8, 0);
    if (n != -1 || (gX_U8)guard[8] != 0x5A) {
        gX_TraceLog(gX_LOG_INFO, "ELLIPSIS WRAP 6 FAIL: outSize 0 touched");
        errors++;
    }

    gX_I8 u8[16];
    memset(u8, 'Z', sizeof(u8));
    memcpy(u8 + 1, "a\xE4\xBD\xA0", 5);
    if (gX_GUI_Element_Text_Ellipsize(u8 + 1, 8, 3) != 4
        || strcmp(u8 + 1, "a...") != 0
        || u8[0] != 'Z' || u8[6] != 'Z') {
        gX_TraceLog(gX_LOG_INFO, "ELLIPSIS UTF8 1 FAIL: split [%s]", u8 + 1);
        errors++;
    }
    memset(u8, 'Z', sizeof(u8));
    memcpy(u8 + 1, "a\xE4\xBD\xA0", 5);
    if (gX_GUI_Element_Text_Ellipsize(u8 + 1, 8, 4) != 7
        || strcmp(u8 + 1, "a\xE4\xBD\xA0...") != 0
        || u8[0] != 'Z' || u8[9] != 'Z') {
        gX_TraceLog(gX_LOG_INFO, "ELLIPSIS UTF8 2 FAIL: boundary [%s]", u8 + 1);
        errors++;
    }
    memset(u8, 'Z', sizeof(u8));
    memcpy(u8 + 1, "\xE4\xBD\xA0", 4);
    if (gX_GUI_Element_Text_Ellipsize(u8 + 1, 6, 99) != 3
        || strcmp(u8 + 1, "...") != 0
        || u8[0] != 'Z' || u8[5] != 'Z') {
        gX_TraceLog(gX_LOG_INFO, "ELLIPSIS UTF8 3 FAIL: clamp backoff [%s]", u8 + 1);
        errors++;
    }

    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI TEXT ELLIPSIS tests: all passed");
    return errors;
}

//opencode: draw-truth text layout — the shrink floor is pinned font-free,
//   and the full analyzer (wrap/truncate/overflow) runs when a font is
//   available (the GPU layout gate covers the windowed measurement path).
static gX_F32 gX_Test_F32_Delta(gX_F32 a, gX_F32 b);

static gX_I32 gX_Tests_GUI_TextLayout(gX_I0)
{
    gX_I32 errors = 0;

    // pure fit-scale math: exact fit, floor clamp, and no-op cases
    if (gX_Test_F32_Delta(gX_GUI_Element_Text_FitScale(100.0f, 120.0f), 1.0f) > 0.0001f
        || gX_Test_F32_Delta(gX_GUI_Element_Text_FitScale(150.0f, 120.0f), 0.8f) > 0.0001f
        || gX_Test_F32_Delta(gX_GUI_Element_Text_FitScale(240.0f, 120.0f),
            gX_GUI_TEXT_AUTOSHRINK_MIN_SCALE) > 0.0001f
        || gX_Test_F32_Delta(gX_GUI_Element_Text_FitScale(0.0f, 120.0f), 1.0f) > 0.0001f
        || gX_Test_F32_Delta(gX_GUI_Element_Text_FitScale(150.0f, 0.0f), 1.0f) > 0.0001f) {
        gX_TraceLog(gX_LOG_INFO, "GUI TEXT LAYOUT 1 FAIL: fit scale floor math");
        errors++;
    }

    //opencode: raylib's default font exists only after window init, so the
    //   measurement-dependent assertions are skipped in --test-only when the
    //   font probe returns zero.
    gX_F32v2 probe = gX_RawString_Measure("M", gX_Font_GetDefault(), 32.0f, 0.0f);
    if (probe.x <= 0.0f) {
        if (errors == 0)
            gX_TraceLog(gX_LOG_INFO, "GUI TEXT LAYOUT tests: all passed (font probe skipped)");
        return errors;
    }

    gX_GUI_Canvas canvas = {0};
    if (gX_GUI_Canvas_Load(&canvas) != 0) return errors + 1;
    canvas.canvasBox = (gX_Rectangle){0, 0, 1024, 768};
    if (gX_GUI_Canvas_Add_Element(&canvas) != 0) {
        gX_GUI_Canvas_Unload(&canvas);
        return errors + 1;
    }
    gX_GUI_Element *element = &((gX_GUI_Element *)canvas.elements.data)[0];
    element->rect = (gX_Rectangle){0, 0, 120, 30};
    element->visible = true;
    if (gX_GUI_Element_Add_Text(element) != 0) errors++;
    gX_GUI_Element_Text *text = gX_GUI_Element_Text_Get(element, 0);
    if (!text) {
        gX_GUI_Canvas_Unload(&canvas);
        return errors + 1;
    }
    snprintf(text->text, sizeof(text->text), "%s", "WWWWWWWWWWWWWWWWWWWWWWWW");
    text->fontSize = 32.0f;

    // baseline: the long label truncates with a measured fit inside the box
    gX_GUI_Element_Text_Layout layout = gX_GUI_Element_Text_Analyze(element, 0);
    gX_F32 naturalW = layout.natural.x;
    if (!layout.hasText || !layout.truncated || layout.shrinkScale != 1.0f
        || layout.overflowX || naturalW <= layout.rectWidth
        || layout.measure.x > layout.rectWidth + 0.5f
        || layout.lineCount != 1 || layout.bounds.width <= 0.0f
        || layout.bounds.width > layout.rectWidth + 0.5f
        || layout.bounds.height <= 0.0f) {
        gX_TraceLog(gX_LOG_INFO, "GUI TEXT LAYOUT 2 FAIL: trunc=%d shrink=%.2f over=%d measure=%.0f lines=%u bounds=%.0fx%.0f",
            (gX_I32)layout.truncated, layout.shrinkScale,
            (gX_I32)layout.overflowX, layout.measure.x, layout.lineCount,
            layout.bounds.width, layout.bounds.height);
        errors++;
    }

    // opt-in shrink: fits within a width derived from natural text
    text->autoShrink = true;
    if (naturalW > 0.0f) element->rect.width = naturalW * 0.75f;
    layout = gX_GUI_Element_Text_Analyze(element, 0);
    if (!layout.hasText || layout.shrinkScale >= 1.0f
        || layout.shrinkScale < gX_GUI_TEXT_AUTOSHRINK_MIN_SCALE - 0.001f
        || layout.truncated || layout.overflowX
        || layout.measure.x > layout.rectWidth + 0.5f) {
        gX_TraceLog(gX_LOG_INFO, "GUI TEXT LAYOUT 3 FAIL: shrink=%.2f trunc=%d measure=%.0fx%.0f",
            layout.shrinkScale, (gX_I32)layout.truncated,
            layout.measure.x, layout.measure.y);
        errors++;
    }

    // floor: a string that cannot fit at the minimum scale stays truncated
    {
        gX_I8 longText[200];
        memset(longText, 'W', sizeof(longText) - 1);
        longText[sizeof(longText) - 1] = '\0';
        snprintf(text->text, sizeof(text->text), "%s", longText);
        layout = gX_GUI_Element_Text_Analyze(element, 0);
        if (!layout.truncated
            || layout.shrinkScale > gX_GUI_TEXT_AUTOSHRINK_MIN_SCALE + 0.001f) {
            gX_TraceLog(gX_LOG_INFO, "GUI TEXT LAYOUT 4 FAIL: shrink=%.2f trunc=%d",
                layout.shrinkScale, (gX_I32)layout.truncated);
            errors++;
        }
    }

    // wrap: a multi-word label wraps instead of truncating
    text->autoShrink = false;
    text->wrap = true;
    {
        const gX_I8 *phrase = "wrap this sentence across lines";
        const gX_I8 *words[] = { "wrap", "this", "sentence", "across", "lines" };
        gX_Font wrapFont = gui.style.uiFontLoaded ? gui.style.uiFont
            : gX_Font_GetDefault();
        gX_F32 resScale = (gX_F32)maindata.screenWidth / 1024.0f * gX_scale_mult;
        if (resScale < 0.5f) resScale = 0.5f;
        if (resScale > 4.0f) resScale = 4.0f;
        gX_F32 wrapSize = 32.0f * resScale;
        gX_F32 wrapSpacing = 3.0f * resScale;
        gX_F32 widest = 0.0f;
        for (gX_U32 i = 0; i < sizeof(words) / sizeof(words[0]); i++) {
            gX_F32 width = gX_RawString_Measure(words[i], wrapFont,
                wrapSize, wrapSpacing).x;
            if (width > widest) widest = width;
        }
        gX_F32 full = gX_RawString_Measure(phrase, wrapFont,
            wrapSize, wrapSpacing).x;
        gX_F32 wrapWidth = widest + (full - widest) * 0.6f;
        snprintf(text->text, sizeof(text->text), "%s", phrase);
        element->rect = (gX_Rectangle){0, 0, wrapWidth, 120};
        layout = gX_GUI_Element_Text_Analyze(element, 0);
        if (!layout.hasText || !layout.wraps || layout.truncated
            || layout.measure.x > layout.rectWidth + 0.5f
            || layout.lineCount < 2
            || layout.bounds.width > layout.rectWidth + 0.5f) {
            gX_TraceLog(gX_LOG_INFO, "GUI TEXT LAYOUT 5 FAIL: wraps=%d trunc=%d measure=%.0fx%.0f lines=%u bounds=%.0fx%.0f width=%.0f",
                (gX_I32)layout.wraps, (gX_I32)layout.truncated,
                layout.measure.x, layout.measure.y, layout.lineCount,
                layout.bounds.width, layout.bounds.height, wrapWidth);
            errors++;
        }
        snprintf(text->text, sizeof(text->text), "%s",
            "WWWWWWWWWWWWWWWWWWWWWWWW");
        element->rect = (gX_Rectangle){0, 0, 120, 120};
        layout = gX_GUI_Element_Text_Analyze(element, 0);
        if (!layout.hasText || !layout.wraps || !layout.truncated
            || layout.overflowX
            || layout.measure.x > layout.rectWidth + 0.5f
            || layout.lineCount != 1
            || layout.bounds.width > layout.rectWidth + 0.5f) {
            gX_TraceLog(gX_LOG_INFO, "GUI TEXT LAYOUT 6 FAIL: wraps=%d trunc=%d over=%d measure=%.0fx%.0f lines=%u bounds=%.0fx%.0f",
                (gX_I32)layout.wraps, (gX_I32)layout.truncated,
                (gX_I32)layout.overflowX, layout.measure.x, layout.measure.y,
                layout.lineCount, layout.bounds.width, layout.bounds.height);
            errors++;
        }
        snprintf(text->text, sizeof(text->text), "%s", "     ");
        element->rect = (gX_Rectangle){0, 0, 60, 80};
        layout = gX_GUI_Element_Text_Analyze(element, 0);
        if (!layout.hasText || !layout.wraps || layout.truncated
            || layout.overflowX || layout.measure.x > 0.5f
            || layout.lineCount != 1 || layout.bounds.width > 0.5f) {
            gX_TraceLog(gX_LOG_INFO, "GUI TEXT LAYOUT 7 FAIL: wraps=%d trunc=%d over=%d measure=%.0fx%.0f lines=%u bounds=%.0fx%.0f",
                (gX_I32)layout.wraps, (gX_I32)layout.truncated,
                (gX_I32)layout.overflowX, layout.measure.x, layout.measure.y,
                layout.lineCount, layout.bounds.width, layout.bounds.height);
            errors++;
        }
    }

    gX_GUI_Canvas_Unload(&canvas);
    if (errors == 0) gX_TraceLog(gX_LOG_INFO, "GUI TEXT LAYOUT tests: all passed");
    return errors;
}

//opencode: textinput widget tests — external-buffer capacity contract
//   (audit CRITICAL #1), replace-selection-at-maxLength (finding #9), and
//   UTF-8-safe truncation. The two editing helpers exercised here are
//   module-internal but exposed (not static) for unit tests.
extern gX_I0 gX_GUI_Element_TextInput_InsertChar(gX_GUI_Element_TextInput *ti, gX_I8 c);
extern gX_I0 gX_GUI_Element_TextInput_SyncExternalBuffer(gX_GUI_Element_TextInput *ti);
extern gX_I0 gX_GUI_Element_Update_TextInputs(gX_GUI_Element *element,
    gX_GUI_Canvas *canvas);

static gX_I0 gX_Test_TI_Init(gX_GUI_Element_TextInput *ti) {
    memset(ti, 0, sizeof(*ti));
    ti->maxLength = gX_GUI_ELEMENT_TEXT_MAX - 1;
}

//opencode: canary guard for the external-buffer sync tests — sentinel bytes on
//   both sides of the target buffer must survive every sync byte-for-byte.
//   Content checks alone cannot prove the old fixed-512-byte copy stayed inside
//   a short caller buffer (audit CRITICAL #1), so each capacity case below is
//   paired with guard verification.
#define GX_TEST_GUARD_BYTES 16
#define GX_TEST_GUARD_FILL  0xAB
typedef struct {
    gX_I8 before[GX_TEST_GUARD_BYTES];
    gX_I8 buffer[GX_TEST_GUARD_BYTES];
    gX_I8 after[GX_TEST_GUARD_BYTES];
} gX_Test_GuardedBuffer;

static gX_I1 gX_Test_GuardIntact(const gX_Test_GuardedBuffer *guard) {
    for (gX_U32 i = 0; i < GX_TEST_GUARD_BYTES; i++) {
        if ((gX_U8)guard->before[i] != GX_TEST_GUARD_FILL) return false;
        if ((gX_U8)guard->after[i] != GX_TEST_GUARD_FILL) return false;
    }
    return true;
}

//opencode: sentinel bytes from the end of the written text through the whole
//   16-byte test array must stay untouched — that range includes the bytes
//   past the declared capacity, which is exactly where an off-by-one or a
//   fixed-count copy would land.
static gX_I1 gX_Test_BufferTailIntact(const gX_Test_GuardedBuffer *guard,
    gX_U32 from) {
    for (gX_U32 i = from; i < GX_TEST_GUARD_BYTES; i++) {
        if ((gX_U8)guard->buffer[i] != GX_TEST_GUARD_FILL) return false;
    }
    return true;
}

static gX_I32 gX_Tests_TextInput(gX_I0) {
    gX_I32 errors = 0;

    // 1. canary-backed: capacity 8, longer text truncates at capacity-1 and
    //    the guard bytes on both sides stay untouched
    {
        gX_GUI_Element_TextInput ti;
        gX_Test_GuardedBuffer guard;
        gX_Test_TI_Init(&ti);
        memset(&guard, GX_TEST_GUARD_FILL, sizeof(guard));
        gX_GUI_Element_TextInput_SetText(&ti, "hello world");
        gX_GUI_Element_TextInput_SetExternalBuffer(&ti, guard.buffer, 8);
        gX_GUI_Element_TextInput_SyncExternalBuffer(&ti);
        if (memcmp(guard.buffer, "hello w\0", 8) != 0) {
            gX_TraceLog(gX_LOG_INFO, "TI 1 FAIL: caller buffer [%s]", guard.buffer); errors++;
        }
        if (!gX_Test_BufferTailIntact(&guard, 8)) {
            gX_TraceLog(gX_LOG_INFO, "TI 1 FAIL: write past capacity 8"); errors++;
        }
        if (!gX_Test_GuardIntact(&guard)) {
            gX_TraceLog(gX_LOG_INFO, "TI 1 FAIL: guard bytes overwritten"); errors++;
        }
    }

    // 1b. canary-backed: short text writes only text+NUL — the buffer tail is
    //     not zero-padded (the old strncpy wrote its full count)
    {
        gX_GUI_Element_TextInput ti;
        gX_Test_GuardedBuffer guard;
        gX_Test_TI_Init(&ti);
        memset(&guard, GX_TEST_GUARD_FILL, sizeof(guard));
        gX_GUI_Element_TextInput_SetText(&ti, "hi");
        gX_GUI_Element_TextInput_SetExternalBuffer(&ti, guard.buffer, 8);
        gX_GUI_Element_TextInput_SyncExternalBuffer(&ti);
        if (memcmp(guard.buffer, "hi\0", 3) != 0) {
            gX_TraceLog(gX_LOG_INFO, "TI 1b FAIL: caller buffer [%s]", guard.buffer); errors++;
        }
        if (!gX_Test_BufferTailIntact(&guard, 3)) {
            gX_TraceLog(gX_LOG_INFO, "TI 1b FAIL: tail zero-padded past the text"); errors++;
        }
        if (!gX_Test_GuardIntact(&guard)) {
            gX_TraceLog(gX_LOG_INFO, "TI 1b FAIL: guard bytes overwritten"); errors++;
        }
    }

    // 1c. canary-backed: capacity 4 truncates to three bytes plus NUL
    {
        gX_GUI_Element_TextInput ti;
        gX_Test_GuardedBuffer guard;
        gX_Test_TI_Init(&ti);
        memset(&guard, GX_TEST_GUARD_FILL, sizeof(guard));
        gX_GUI_Element_TextInput_SetText(&ti, "abcdef");
        gX_GUI_Element_TextInput_SetExternalBuffer(&ti, guard.buffer, 4);
        gX_GUI_Element_TextInput_SyncExternalBuffer(&ti);
        if (memcmp(guard.buffer, "abc\0", 4) != 0) {
            gX_TraceLog(gX_LOG_INFO, "TI 1c FAIL: caller buffer [%s]", guard.buffer); errors++;
        }
        if (!gX_Test_BufferTailIntact(&guard, 4)) {
            gX_TraceLog(gX_LOG_INFO, "TI 1c FAIL: write past capacity 4"); errors++;
        }
        if (!gX_Test_GuardIntact(&guard)) {
            gX_TraceLog(gX_LOG_INFO, "TI 1c FAIL: guard bytes overwritten"); errors++;
        }
    }

    // 1d. canary-backed: capacity 1 writes only the terminator
    {
        gX_GUI_Element_TextInput ti;
        gX_Test_GuardedBuffer guard;
        gX_Test_TI_Init(&ti);
        memset(&guard, GX_TEST_GUARD_FILL, sizeof(guard));
        gX_GUI_Element_TextInput_SetText(&ti, "abc");
        gX_GUI_Element_TextInput_SetExternalBuffer(&ti, guard.buffer, 1);
        gX_GUI_Element_TextInput_SyncExternalBuffer(&ti);
        if (guard.buffer[0] != '\0') {
            gX_TraceLog(gX_LOG_INFO, "TI 1d FAIL: capacity 1 not terminated"); errors++;
        }
        if (!gX_Test_BufferTailIntact(&guard, 1)) {
            gX_TraceLog(gX_LOG_INFO, "TI 1d FAIL: write past capacity 1"); errors++;
        }
        if (!gX_Test_GuardIntact(&guard)) {
            gX_TraceLog(gX_LOG_INFO, "TI 1d FAIL: guard bytes overwritten"); errors++;
        }
    }

    // 1e. canary-backed: text of capacity-1 bytes copies in full (no truncation)
    {
        gX_GUI_Element_TextInput ti;
        gX_Test_GuardedBuffer guard;
        gX_Test_TI_Init(&ti);
        memset(&guard, GX_TEST_GUARD_FILL, sizeof(guard));
        gX_GUI_Element_TextInput_SetText(&ti, "0123456789abcde");
        gX_GUI_Element_TextInput_SetExternalBuffer(&ti, guard.buffer, 16);
        gX_GUI_Element_TextInput_SyncExternalBuffer(&ti);
        if (memcmp(guard.buffer, "0123456789abcde\0", 16) != 0) {
            gX_TraceLog(gX_LOG_INFO, "TI 1e FAIL: caller buffer [%s]", guard.buffer); errors++;
        }
        if (!gX_Test_GuardIntact(&guard)) {
            gX_TraceLog(gX_LOG_INFO, "TI 1e FAIL: guard bytes overwritten"); errors++;
        }
    }

    // 1f. canary-backed: the template pattern — a caller buffer larger than
    //     the configured maxLength syncs at most maxLength+1 bytes, tail intact
    {
        gX_GUI_Element_TextInput ti;
        gX_Test_GuardedBuffer guard;
        gX_Test_TI_Init(&ti);
        memset(&guard, GX_TEST_GUARD_FILL, sizeof(guard));
        gX_GUI_Element_TextInput_SetMaxLength(&ti, 4);
        gX_GUI_Element_TextInput_SetText(&ti, "abcdef");
        gX_GUI_Element_TextInput_SetExternalBuffer(&ti, guard.buffer, 16);
        gX_GUI_Element_TextInput_SyncExternalBuffer(&ti);
        if (memcmp(guard.buffer, "abcd\0", 5) != 0) {
            gX_TraceLog(gX_LOG_INFO, "TI 1f FAIL: caller buffer [%s]", guard.buffer); errors++;
        }
        if (!gX_Test_BufferTailIntact(&guard, 5)) {
            gX_TraceLog(gX_LOG_INFO, "TI 1f FAIL: tail written past maxLength"); errors++;
        }
        if (!gX_Test_GuardIntact(&guard)) {
            gX_TraceLog(gX_LOG_INFO, "TI 1f FAIL: guard bytes overwritten"); errors++;
        }
    }

    // 1g. canary-backed: a later shorter sync writes exactly its own text —
    //     no stale tail from the previous longer sync, guards untouched
    {
        gX_GUI_Element_TextInput ti;
        gX_Test_GuardedBuffer guard;
        gX_Test_TI_Init(&ti);
        memset(&guard, GX_TEST_GUARD_FILL, sizeof(guard));
        gX_GUI_Element_TextInput_SetText(&ti, "abcdefghij");
        gX_GUI_Element_TextInput_SetExternalBuffer(&ti, guard.buffer, 8);
        gX_GUI_Element_TextInput_SyncExternalBuffer(&ti);
        memset(guard.buffer, GX_TEST_GUARD_FILL, sizeof(guard.buffer));
        gX_GUI_Element_TextInput_SetText(&ti, "x");
        gX_GUI_Element_TextInput_SyncExternalBuffer(&ti);
        if (memcmp(guard.buffer, "x\0", 2) != 0) {
            gX_TraceLog(gX_LOG_INFO, "TI 1g FAIL: caller buffer [%s]", guard.buffer); errors++;
        }
        if (!gX_Test_BufferTailIntact(&guard, 2)) {
            gX_TraceLog(gX_LOG_INFO, "TI 1g FAIL: stale tail after a shorter sync"); errors++;
        }
        if (!gX_Test_GuardIntact(&guard)) {
            gX_TraceLog(gX_LOG_INFO, "TI 1g FAIL: guard bytes overwritten"); errors++;
        }
    }

    // 2. NULL pointer or zero capacity disables syncing entirely — the whole
    //    guarded block (buffer and both guard regions) stays sentinel
    {
        gX_GUI_Element_TextInput ti;
        gX_Test_GuardedBuffer guard;
        gX_Test_TI_Init(&ti);
        memset(&guard, GX_TEST_GUARD_FILL, sizeof(guard));
        gX_GUI_Element_TextInput_SetText(&ti, "abc");
        gX_GUI_Element_TextInput_SetExternalBuffer(&ti, NULL, 0);
        gX_GUI_Element_TextInput_SyncExternalBuffer(&ti);
        gX_GUI_Element_TextInput_SetExternalBuffer(&ti, guard.buffer, 0);
        gX_GUI_Element_TextInput_SyncExternalBuffer(&ti);
        if (!gX_Test_GuardIntact(&guard)
            || !gX_Test_BufferTailIntact(&guard, 0)) {
            gX_TraceLog(gX_LOG_INFO, "TI 2 FAIL: disabled sync wrote the buffer"); errors++;
        }
    }

    // 3. inserting at maxLength with a selection replaces the selection
    {
        gX_GUI_Element_TextInput ti;
        gX_Test_TI_Init(&ti);
        gX_GUI_Element_TextInput_SetMaxLength(&ti, 5);
        gX_GUI_Element_TextInput_SetText(&ti, "abcde");
        ti.selectionStart = 0;
        ti.cursorPos = 5;
        ti.hasSelection = true;
        gX_GUI_Element_TextInput_InsertChar(&ti, 'X');
        if (strcmp(ti.text, "X") != 0 || ti.length != 1) {
            gX_TraceLog(gX_LOG_INFO, "TI 3 FAIL: got [%s] len %u", ti.text, ti.length); errors++;
        }
    }

    // 4. inserting at maxLength without a selection is still rejected
    {
        gX_GUI_Element_TextInput ti;
        gX_Test_TI_Init(&ti);
        gX_GUI_Element_TextInput_SetMaxLength(&ti, 3);
        gX_GUI_Element_TextInput_SetText(&ti, "abc");
        gX_GUI_Element_TextInput_InsertChar(&ti, 'Z');
        if (strcmp(ti.text, "abc") != 0 || ti.length != 3) {
            gX_TraceLog(gX_LOG_INFO, "TI 4 FAIL: got [%s] len %u", ti.text, ti.length); errors++;
        }
    }

    // 5. SetText truncates to maxLength (ASCII)
    {
        gX_GUI_Element_TextInput ti;
        gX_Test_TI_Init(&ti);
        gX_GUI_Element_TextInput_SetMaxLength(&ti, 4);
        gX_GUI_Element_TextInput_SetText(&ti, "abcdef");
        if (strcmp(ti.text, "abcd") != 0 || ti.length != 4) {
            gX_TraceLog(gX_LOG_INFO, "TI 5 FAIL: got [%s] len %u", ti.text, ti.length); errors++;
        }
    }

    // 6. SetText truncation keeps UTF-8 boundaries (never splits a codepoint)
    {
        gX_GUI_Element_TextInput ti;
        gX_Test_TI_Init(&ti);
        gX_GUI_Element_TextInput_SetMaxLength(&ti, 4);
        gX_GUI_Element_TextInput_SetText(&ti, "a\xe4\xbd\xa0" "b"); // a你b → a你 kept, b dropped
        if (strcmp(ti.text, "a\xe4\xbd\xa0") != 0 || ti.length != 4) {
            gX_TraceLog(gX_LOG_INFO, "TI 6a FAIL: got [%s] len %u", ti.text, ti.length); errors++;
        }
        gX_GUI_Element_TextInput_SetMaxLength(&ti, 2);
        gX_GUI_Element_TextInput_SetText(&ti, "a\xe4\xbd\xa0"); // 4 bytes → 2 → 'a' only (你 dropped)
        if (strcmp(ti.text, "a") != 0 || ti.length != 1) {
            gX_TraceLog(gX_LOG_INFO, "TI 6b FAIL: got [%s] len %u", ti.text, ti.length); errors++;
        }
    }

    // 7. SetMaxLength shrink keeps UTF-8 boundaries
    {
        gX_GUI_Element_TextInput ti;
        gX_Test_TI_Init(&ti);
        gX_GUI_Element_TextInput_SetText(&ti, "a\xe4\xbd\xa0" "bc"); // a你bc (6 bytes)
        gX_GUI_Element_TextInput_SetMaxLength(&ti, 3); // would cut inside 你 → back off to 'a'
        if (strcmp(ti.text, "a") != 0 || ti.length != 1) {
            gX_TraceLog(gX_LOG_INFO, "TI 7 FAIL: got [%s] len %u", ti.text, ti.length); errors++;
        }
    }

    // 8. word jumps land on word starts (Ctrl+Left/Right targets)
    {
        gX_GUI_Element_TextInput ti;
        gX_Test_TI_Init(&ti);
        gX_GUI_Element_TextInput_SetText(&ti, "foo bar  baz");
        if (gX_GUI_Element_TextInput_WordLeft(&ti, 12) != 9) {
            gX_TraceLog(gX_LOG_INFO, "TI 8a FAIL: wordleft end %u",
                gX_GUI_Element_TextInput_WordLeft(&ti, 12)); errors++;
        }
        if (gX_GUI_Element_TextInput_WordLeft(&ti, 9) != 4) {
            gX_TraceLog(gX_LOG_INFO, "TI 8b FAIL: wordleft mid %u",
                gX_GUI_Element_TextInput_WordLeft(&ti, 9)); errors++;
        }
        if (gX_GUI_Element_TextInput_WordRight(&ti, 0) != 4) {
            gX_TraceLog(gX_LOG_INFO, "TI 8c FAIL: wordright start %u",
                gX_GUI_Element_TextInput_WordRight(&ti, 0)); errors++;
        }
        if (gX_GUI_Element_TextInput_WordRight(&ti, 4) != 9) {
            gX_TraceLog(gX_LOG_INFO, "TI 8d FAIL: wordright mid %u",
                gX_GUI_Element_TextInput_WordRight(&ti, 4)); errors++;
        }
    }

    // 9. undo/redo round-trips a typed char; new edits clear the redo tail
    {
        gX_GUI_Element_TextInput ti;
        gX_Test_TI_Init(&ti);
        gX_GUI_Element_TextInput_SetText(&ti, "ab");
        gX_GUI_Element_TextInput_InsertChar(&ti, 'c');
        if (strcmp(ti.text, "abc") != 0) {
            gX_TraceLog(gX_LOG_INFO, "TI 9a FAIL: got [%s]", ti.text); errors++;
        }
        gX_GUI_Element_TextInput_Undo(&ti);
        if (strcmp(ti.text, "ab") != 0) {
            gX_TraceLog(gX_LOG_INFO, "TI 9b FAIL: undo got [%s]", ti.text); errors++;
        }
        gX_GUI_Element_TextInput_Redo(&ti);
        if (strcmp(ti.text, "abc") != 0) {
            gX_TraceLog(gX_LOG_INFO, "TI 9c FAIL: redo got [%s]", ti.text); errors++;
        }
        gX_GUI_Element_TextInput_Undo(&ti);
        gX_GUI_Element_TextInput_InsertChar(&ti, 'd');
        gX_GUI_Element_TextInput_Redo(&ti);
        if (strcmp(ti.text, "abd") != 0) {
            gX_TraceLog(gX_LOG_INFO, "TI 9d FAIL: redo after fork got [%s]", ti.text); errors++;
        }
    }

    // 10. Ctrl+Backspace removes the previous word
    {
        gX_GUI_Element_TextInput ti;
        gX_Test_TI_Init(&ti);
        gX_GUI_Element_TextInput_SetText(&ti, "foo bar");
        gX_GUI_Element_TextInput_DeleteWordLeft(&ti);
        if (strcmp(ti.text, "foo ") != 0) {
            gX_TraceLog(gX_LOG_INFO, "TI 10 FAIL: got [%s]", ti.text); errors++;
        }
        gX_GUI_Element_TextInput_Undo(&ti);
        if (strcmp(ti.text, "foo bar") != 0) {
            gX_TraceLog(gX_LOG_INFO, "TI 10b FAIL: undo got [%s]", ti.text); errors++;
        }
    }

    if (errors == 0) gX_TraceLog(gX_LOG_INFO, "GX_TESTS: textinput done — 0 errors");
    return errors;
}

//opencode: scroll math tests — pure offset/selection helpers (no input heap).
static gX_I32 s_editorCommandRuns = 0;
static gX_I1 s_editorCommandEnabled = 1;

static gX_I0 gX_Tests_EditorCommand_Run(gX_I0 *user) {
    (void)user;
    s_editorCommandRuns++;
}

static gX_I1 gX_Tests_EditorCommand_Enabled(gX_I0 *user) {
    (void)user;
    return s_editorCommandEnabled;
}

static gX_I32 s_documentSaveCalls = 0;
static gX_I32 s_documentLoadCalls = 0;
static gX_I1 s_documentCloseResult = 1;

static gX_I32 gX_Tests_EditorDocument_Save(gX_EditorDocument *document) {
    (void)document;
    s_documentSaveCalls++;
    return 1;
}

static gX_I32 gX_Tests_EditorDocument_Load(gX_EditorDocument *document) {
    (void)document;
    s_documentLoadCalls++;
    return 1;
}

static gX_I1 gX_Tests_EditorDocument_Close(gX_EditorDocument *document) {
    (void)document;
    return s_documentCloseResult;
}

static gX_I32 gX_Tests_EditorDocuments(gX_I0) {
    gX_I32 errors = 0;
    gX_EditorDocument document;
    gX_EditorDocument_Init(&document, "test.document", "first.json",
        gX_Tests_EditorDocument_Save, gX_Tests_EditorDocument_Load,
        gX_Tests_EditorDocument_Close, NULL);
    if (strcmp((const char *)gX_EditorDocument_Path(&document),
            "first.json") != 0) errors++;
    if (gX_EditorDocument_Dirty(&document)) errors++;
    gX_EditorDocument_MarkDirty(&document);
    if (!gX_EditorDocument_Dirty(&document)) errors++;
    s_documentCloseResult = 0;
    if (gX_EditorDocument_CanClose(&document)) errors++;
    s_documentCloseResult = 1;
    if (!gX_EditorDocument_CanClose(&document)) errors++;
    s_documentSaveCalls = 0;
    if (!gX_EditorDocument_Save(&document) || s_documentSaveCalls != 1
        || gX_EditorDocument_Dirty(&document)) errors++;
    gX_EditorDocument_MarkDirty(&document);
    s_documentLoadCalls = 0;
    if (!gX_EditorDocument_Load(&document) || s_documentLoadCalls != 1
        || gX_EditorDocument_Dirty(&document)) errors++;
    gX_EditorDocument_SetPath(&document, "second.json");
    if (strcmp((const char *)gX_EditorDocument_Path(&document),
            "second.json") != 0) errors++;
    document.readOnly = 1;
    gX_EditorDocument_MarkDirty(&document);
    if (gX_EditorDocument_Save(&document) || !gX_EditorDocument_Dirty(&document))
        errors++;
    gX_TraceLog(gX_LOG_INFO, "EDITOR_DOCUMENT_TESTS: %s",
        errors == 0 ? "all passed" : "failed");
    return errors;
}

static gX_I32 gX_Tests_EditorCommands(gX_I0) {
    gX_I32 errors = 0;
    gX_I32 before = gX_EditorCommands_Count();
    gX_EditorCommand command = {
        "test.editor.command", "Test command", NULL,
        gX_Tests_EditorCommand_Enabled, gX_Tests_EditorCommand_Run, NULL
    };
    if (!gX_EditorCommands_Register(&command)) errors++;
    if (gX_EditorCommands_Count() != before + 1) errors++;
    s_editorCommandEnabled = 1;
    s_editorCommandRuns = 0;
    if (!gX_EditorCommands_Run("test.editor.command")
        || s_editorCommandRuns != 1) errors++;
    s_editorCommandEnabled = 0;
    if (gX_EditorCommands_Run("test.editor.command")
        || s_editorCommandRuns != 1
        || gX_EditorCommands_Enabled("test.editor.command")) errors++;
    gX_EditorCommand replacement = {
        "test.editor.command", "Test command v2", NULL,
        NULL, gX_Tests_EditorCommand_Run, NULL
    };
    if (!gX_EditorCommands_Register(&replacement)) errors++;
    if (!gX_EditorCommands_Run("test.editor.command")
        || s_editorCommandRuns != 2) errors++;
    if (gX_EditorCommands_Count() != before + 1) errors++;
    if (!gX_EditorCommands_Unregister("test.editor.command")) errors++;
    if (gX_EditorCommands_Count() != before) errors++;
    if (gX_EditorCommands_Run("test.editor.command")) errors++;
    gX_TraceLog(gX_LOG_INFO, "EDITOR_COMMAND_TESTS: %s",
        errors == 0 ? "all passed" : "failed");
    return errors;
}

static gX_I32 gX_Tests_ScrollMath(gX_I0) {
    gX_I32 errors = 0;
    if (gX_GUI_Scroll_Clamp(-3, 10, 4) != 0) {
        gX_TraceLog(gX_LOG_INFO, "SCROLL 1 FAIL: clamp low"); errors++;
    }
    if (gX_GUI_Scroll_Clamp(99, 10, 4) != 6) {
        gX_TraceLog(gX_LOG_INFO, "SCROLL 1 FAIL: clamp high"); errors++;
    }
    if (gX_GUI_Scroll_Clamp(2, 3, 4) != 0) {
        gX_TraceLog(gX_LOG_INFO, "SCROLL 1 FAIL: short list"); errors++;
    }
    if (gX_GUI_Scroll_WheelStep(3, 10, 4, 1) != 2) {
        gX_TraceLog(gX_LOG_INFO, "SCROLL 2 FAIL: wheel up"); errors++;
    }
    if (gX_GUI_Scroll_WheelStep(0, 10, 4, 1) != 0) {
        gX_TraceLog(gX_LOG_INFO, "SCROLL 2 FAIL: wheel top"); errors++;
    }
    if (gX_GUI_Scroll_WheelStep(6, 10, 4, -2) != 6) {
        gX_TraceLog(gX_LOG_INFO, "SCROLL 2 FAIL: wheel bottom"); errors++;
    }
    if (gX_GUI_Scroll_PageStep(0, 10, 4, 1) != 4) {
        gX_TraceLog(gX_LOG_INFO, "SCROLL 3 FAIL: page down"); errors++;
    }
    if (gX_GUI_Scroll_PageStep(5, 10, 4, 1) != 6) {
        gX_TraceLog(gX_LOG_INFO, "SCROLL 3 FAIL: page clamp"); errors++;
    }
    {
        gX_I32 sel = 3;
        gX_I32 scr = 0;
        gX_GUI_Scroll_MoveSelection(&sel, &scr, 10, 4, 1);
        if (sel != 4 || scr != 1) {
            gX_TraceLog(gX_LOG_INFO, "SCROLL 4 FAIL: move down autoscroll (%d,%d)", sel, scr); errors++;
        }
        gX_GUI_Scroll_MoveSelection(&sel, &scr, 10, 4, -4);
        if (sel != 0 || scr != 0) {
            gX_TraceLog(gX_LOG_INFO, "SCROLL 4 FAIL: move up autoscroll (%d,%d)", sel, scr); errors++;
        }
    }
    // 5. thumb drag maps pointer Y onto the range, clamped at both ends
    if (gX_GUI_Scroll_DragStep(100.0f, 200.0f, 50.0f, 100.0f, 10, 4) != 0) {
        gX_TraceLog(gX_LOG_INFO, "SCROLL 5 FAIL: drag top"); errors++;
    }
    if (gX_GUI_Scroll_DragStep(100.0f, 200.0f, 50.0f, 250.0f, 10, 4) != 6) {
        gX_TraceLog(gX_LOG_INFO, "SCROLL 5 FAIL: drag bottom"); errors++;
    }
    if (gX_GUI_Scroll_DragStep(100.0f, 200.0f, 50.0f, 175.0f, 10, 4) != 3) {
        gX_TraceLog(gX_LOG_INFO, "SCROLL 5 FAIL: drag middle"); errors++;
    }
    if (gX_GUI_Scroll_DragStep(100.0f, 200.0f, 50.0f, -50.0f, 10, 4) != 0) {
        gX_TraceLog(gX_LOG_INFO, "SCROLL 5 FAIL: drag above"); errors++;
    }
    if (gX_GUI_Scroll_DragStep(100.0f, 200.0f, 50.0f, 999.0f, 10, 4) != 6) {
        gX_TraceLog(gX_LOG_INFO, "SCROLL 5 FAIL: drag below"); errors++;
    }
    if (gX_GUI_Scroll_DragStep(0.0f, 100.0f, 0.0f, 50.0f, 3, 4) != 0) {
        gX_TraceLog(gX_LOG_INFO, "SCROLL 5 FAIL: short list"); errors++;
    }
    if (errors == 0) gX_TraceLog(gX_LOG_INFO, "SCROLL MATH tests: all passed");
    return errors;
}

//ai: GX-I116 K4 — RM admission must reject bad indices, overlong metadata,
//   full heaps and unsupported types before touching a slot or loader.
static gX_I32 gX_Tests_ResourceAdmission(gX_I0) {
    gX_I32 errors = 0;
    gX_Heap heap;
    gX_Heap_Zero(&heap);
    gX_Heap_SetBlockSize(&heap, (gX_U32)sizeof(gX_Texture));
    gX_Heap_SetMax(&heap, 2);
    gX_Heap_SetAmount(&heap, 0);
    gX_Heap_SetType(&heap, gX_DATATYPE_STRUCT_TEXTURE);
    heap.state.ENABLE_FILENAME = true;
    heap.state.ENABLE_FILENAME2 = true;
    if (gX_Heap_Init(&heap) != 0) return 1;

    gX_I32 first = -1, second = -1;
    if (!gX_Heap_Add_FirstEmpty_NoPtr_GetIndex(&heap, &first)
        || !gX_Heap_Add_FirstEmpty_NoPtr_GetIndex(&heap, &second)
        || first != 0 || second != 1) {
        gX_TraceLog(gX_LOG_INFO, "RM ADMISSION FAIL: slot setup");
        errors++;
    }
    if (gX_Heap_SetFileName(&heap, 0, "a.png") != 0
        || gX_Heap_SetFileName(&heap, 1, "b.png") != 0) {
        gX_TraceLog(gX_LOG_INFO, "RM ADMISSION FAIL: valid filename rejected");
        errors++;
    }
    gX_I0 *firstPtr = gX_Heap_SeekPtr_Index(&heap, 0);
    gX_I0 *secondPtr = gX_Heap_SeekPtr_Index(&heap, 1);
    if (gX_RMHeap_IndexOfPtr(&heap, firstPtr) != 0
        || gX_RMHeap_IndexOfPtr(&heap, secondPtr) != 1
        || gX_RMHeap_IndexOfPtr(&heap, NULL) != -1
        || gX_RMHeap_IndexOfPtr(&heap, (gX_I0 *)((gX_I8 *)firstPtr + 1))
            != -1) {
        gX_TraceLog(gX_LOG_INFO, "RM ADMISSION FAIL: pointer index lookup");
        errors++;
    }
    if (gX_Heap_SetFileName(&heap, 2, "c.png") == 0
        || strcmp(heap.fileName[1], "b.png") != 0) {
        gX_TraceLog(gX_LOG_INFO,
            "RM ADMISSION FAIL: invalid filename index clamped");
        errors++;
    }
    gX_I8 longName[256];
    memset(longName, 'x', sizeof(longName) - 1);
    longName[sizeof(longName) - 1] = '\0';
    if (gX_Heap_SetFileName(&heap, 0, longName) == 0
        || strcmp(heap.fileName[0], "a.png") != 0) {
        gX_TraceLog(gX_LOG_INFO,
            "RM ADMISSION FAIL: overlong filename changed slot");
        errors++;
    }
    if (gX_RMHeap_LoadFileName(&heap, "dir/", "new.png", NULL) != NULL) {
        gX_TraceLog(gX_LOG_INFO, "RM ADMISSION FAIL: full heap published");
        errors++;
    }
    if (gX_RMHeap_Reload(&heap, 9, "x.png", NULL) != NULL) {
        gX_TraceLog(gX_LOG_INFO, "RM ADMISSION FAIL: invalid reload accepted");
        errors++;
    }
    gX_RMHeap_Unload(&heap, 9);
    gX_I32 savedType = heap.type;
    heap.type = -1;
    if (gX_RMHeap_Load(&heap, "x.png", NULL) != NULL) {
        gX_TraceLog(gX_LOG_INFO, "RM ADMISSION FAIL: unsupported type loaded");
        errors++;
    }
    heap.type = savedType;
    gX_I8 longPath[256];
    memset(longPath, 'p', sizeof(longPath) - 1);
    longPath[sizeof(longPath) - 1] = '\0';
    gX_U32 before = heap.amount;
    if (gX_RMHeap_Load(&heap, longPath, NULL) != NULL
        || heap.amount != before) {
        gX_TraceLog(gX_LOG_INFO,
            "RM ADMISSION FAIL: overlong load added a slot");
        errors++;
    }
    gX_RMHeap_Unload(&heap, 0);
    if (gX_RMHeap_GetPtr_FileName(&heap, "a.png") != NULL) {
        gX_TraceLog(gX_LOG_INFO,
            "RM ADMISSION FAIL: unloaded slot still found");
        errors++;
    }
    gX_RMHeap_Unload(&heap, 1);
    gX_Heap_DeInit(&heap);
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "RM ADMISSION tests: all passed");
    return errors;
}

//opencode: JSON round-trip tests (self-contained parser replacing json-c)
static gX_I32 gX_Tests_JSON(gX_I0) {
    gX_I32 errors = 0;
    gX_I8 pathBuf[160];
    gX_Tests_TempPath("json_test.json", pathBuf, sizeof(pathBuf));
    const gX_I8 *path = pathBuf;
    FILE *f;

    // 1. basic parse
    f = fopen(path, "wb");
    if (!f) return errors + 1;
    fputs("{\"a\":1,\"b\":2.5,\"c\":\"hi\",\"d\":true,\"e\":[1,2,3],\"f\":{\"g\":null}}", f);
    fclose(f);
    struct json_object *root = json_object_from_file(path);
    if (!root) { gX_TraceLog(gX_LOG_INFO, "JSON test 1: parse failed"); errors++; }
    else {
        struct json_object *a = json_object_object_get(root, "a");
        struct json_object *b = json_object_object_get(root, "b");
        struct json_object *c = json_object_object_get(root, "c");
        struct json_object *d = json_object_object_get(root, "d");
        struct json_object *e = json_object_object_get(root, "e");
        struct json_object *fobj = json_object_object_get(root, "f");
        if (!a || json_object_get_int(a) != 1) errors++;
        if (!b || json_object_get_double(b) != 2.5) errors++;
        if (!c || strcmp(json_object_get_string(c), "hi") != 0) errors++;
        if (!d || json_object_get_boolean(d) != 1) errors++;
        if (!e || json_object_array_length(e) != 3) errors++;
        if (!e || json_object_get_int(json_object_array_get_idx(e, 1)) != 2) errors++;
        if (!fobj || json_object_object_get(fobj, "g") != NULL) errors++;
        json_object_put(root);
    }

    // 2. escapes + unicode
    f = fopen(path, "wb");
    if (!f) return errors + 1;
    fputs("{\"s\":\"a\\\"b\\\\c\\/d\\ne\\tf\\u0041\"}", f);
    fclose(f);
    root = json_object_from_file(path);
    if (!root) { gX_TraceLog(gX_LOG_INFO, "JSON test 2: parse failed"); errors++; }
    else {
        struct json_object *s = json_object_object_get(root, "s");
        const gX_I8 *v = s ? json_object_get_string(s) : NULL;
        if (!v || strcmp(v, "a\"b\\c/d\ne\tfA") != 0) {
            gX_TraceLog(gX_LOG_INFO, "JSON test 2: escape mismatch: '%s'", v ? v : "(null)");
            errors++;
        }
        json_object_put(root);
    }

    // 3. surrogate pair → 4-byte UTF-8 (U+1F600)
    f = fopen(path, "wb");
    if (!f) return errors + 1;
    fputs("{\"s\":\"\\uD83D\\uDE00\"}", f);
    fclose(f);
    root = json_object_from_file(path);
    if (!root) { gX_TraceLog(gX_LOG_INFO, "JSON test 3: parse failed"); errors++; }
    else {
        struct json_object *s = json_object_object_get(root, "s");
        const gX_I8 *v = s ? json_object_get_string(s) : NULL;
        if (!v || v[0] != (gX_I8)0xF0 || v[1] != (gX_I8)0x9F || v[2] != (gX_I8)0x98 || v[3] != (gX_I8)0x80 || v[4] != '\0') {
            gX_TraceLog(gX_LOG_INFO, "JSON test 3: surrogate mismatch");
            errors++;
        }
        json_object_put(root);
    }

    // 3b. lone surrogates and NUL object keys fail closed
    f = fopen(path, "wb");
    if (!f) return errors + 1;
    fputs("{\"s\":\"\\uD800\"}", f);
    fclose(f);
    if (json_object_from_file(path) != NULL) {
        gX_TraceLog(gX_LOG_INFO, "JSON test 3b: lone high surrogate accepted");
        errors++;
    }
    f = fopen(path, "wb");
    if (!f) return errors + 1;
    fputs("{\"s\":\"\\uDC00\"}", f);
    fclose(f);
    if (json_object_from_file(path) != NULL) {
        gX_TraceLog(gX_LOG_INFO, "JSON test 3b: lone low surrogate accepted");
        errors++;
    }
    f = fopen(path, "wb");
    if (!f) return errors + 1;
    fputs("{\"a\\u0000b\":1}", f);
    fclose(f);
    if (json_object_from_file(path) != NULL) {
        gX_TraceLog(gX_LOG_INFO, "JSON test 3b: NUL object key accepted");
        errors++;
    }

    // 4. int vs double fidelity
    f = fopen(path, "wb");
    if (!f) return errors + 1;
    fputs("{\"i\":42,\"d\":42.0}", f);
    fclose(f);
    root = json_object_from_file(path);
    if (!root) { gX_TraceLog(gX_LOG_INFO, "JSON test 4: parse failed"); errors++; }
    else {
        struct json_object *i = json_object_object_get(root, "i");
        struct json_object *d = json_object_object_get(root, "d");
        if (!i || json_object_get_type(i) != json_type_int) errors++;
        if (!d || json_object_get_type(d) != json_type_double) errors++;
        if (!d || json_object_get_double(d) != 42.0) errors++;
        json_object_put(root);
    }

    // 5. duplicate keys → last-wins
    f = fopen(path, "wb");
    if (!f) return errors + 1;
    fputs("{\"k\":1,\"k\":2}", f);
    fclose(f);
    root = json_object_from_file(path);
    if (!root) { gX_TraceLog(gX_LOG_INFO, "JSON test 5: parse failed"); errors++; }
    else {
        struct json_object *k = json_object_object_get(root, "k");
        if (!k || json_object_get_int(k) != 2) errors++;
        json_object_put(root);
    }

    // 6. malformed → NULL
    f = fopen(path, "wb");
    if (!f) return errors + 1;
    fputs("{\"a\":", f);
    fclose(f);
    if (json_object_from_file(path) != NULL) { gX_TraceLog(gX_LOG_INFO, "JSON test 6a: malformed accepted"); errors++; }
    f = fopen(path, "wb");
    if (!f) return errors + 1;
    fputs("[1,2", f);
    fclose(f);
    if (json_object_from_file(path) != NULL) { gX_TraceLog(gX_LOG_INFO, "JSON test 6b: malformed accepted"); errors++; }
    f = fopen(path, "wb");
    if (!f) return errors + 1;
    fputs("{\"a\" 1}", f);
    fclose(f);
    if (json_object_from_file(path) != NULL) { gX_TraceLog(gX_LOG_INFO, "JSON test 6c: malformed accepted"); errors++; }

    // 7. double serialization keeps decimal point (round-trips as double)
    {
        struct json_object *o = json_object_new_object();
        json_object_object_add(o, "x", json_object_new_double(63.0));
        const gX_I8 *str = json_object_to_json_string(o);
        if (!str || strstr(str, "63.0") == NULL) {
            gX_TraceLog(gX_LOG_INFO, "JSON test 7: double serialization: '%s'", str ? str : "(null)");
            errors++;
        }
        json_object_put(o);
    }

    // 8. round-trip: build → serialize → file → parse → compare
    {
        struct json_object *o = json_object_new_object();
        json_object_object_add(o, "name", json_object_new_string("gX"));
        json_object_object_add(o, "count", json_object_new_int(7));
        json_object_object_add(o, "ratio", json_object_new_double(0.5));
        json_object_object_add(o, "ok", json_object_new_boolean(1));
        struct json_object *arr = json_object_new_array();
        json_object_array_add(arr, json_object_new_int(1));
        json_object_array_add(arr, json_object_new_int(2));
        json_object_object_add(o, "list", arr);
        int flags = JSON_C_TO_STRING_SPACED | JSON_C_TO_STRING_PRETTY | JSON_C_TO_STRING_PRETTY_TAB;
        if (json_object_to_file_ext(path, o, flags) != 0) { gX_TraceLog(gX_LOG_INFO, "JSON test 8: write failed"); errors++; }
#if !defined(_WIN32)
        //ai: GX-I178 — identical JSON saves must not rewrite the file.
        struct stat beforeSave, afterSave;
        gX_I1 haveBefore = stat((const char *)path, &beforeSave) == 0;
        if (json_object_to_file_ext(path, o, flags) != 0) {
            gX_TraceLog(gX_LOG_INFO, "JSON test 8: repeat write failed");
            errors++;
        } else if (haveBefore
            && (stat((const char *)path, &afterSave) != 0
                || beforeSave.st_ino != afterSave.st_ino)) {
            gX_TraceLog(gX_LOG_INFO, "JSON test 8: identical save rewrote file");
            errors++;
        }
#endif
        json_object_put(o);
        root = json_object_from_file(path);
        if (!root) { gX_TraceLog(gX_LOG_INFO, "JSON test 8: reparse failed"); errors++; }
        else {
            struct json_object *n = json_object_object_get(root, "name");
            struct json_object *c = json_object_object_get(root, "count");
            struct json_object *r = json_object_object_get(root, "ratio");
            struct json_object *ok = json_object_object_get(root, "ok");
            struct json_object *l = json_object_object_get(root, "list");
            if (!n || strcmp(json_object_get_string(n), "gX") != 0) errors++;
            if (!c || json_object_get_int(c) != 7) errors++;
            if (!r || json_object_get_double(r) != 0.5) errors++;
            if (!ok || json_object_get_boolean(ok) != 1) errors++;
            if (!l || json_object_array_length(l) != 2) errors++;
            if (!l || json_object_get_int(json_object_array_get_idx(l, 1)) != 2) errors++;
            json_object_put(root);
        }
    }

    // 9. non-finite numeric nodes must fail before replacing a valid file
    {
        struct json_object *bad = json_object_new_object();
        json_object_object_add(bad, "bad", json_object_new_double(INFINITY));
        int flags = JSON_C_TO_STRING_SPACED | JSON_C_TO_STRING_PRETTY;
        if (json_object_to_file_ext(path, bad, flags) == 0) {
            gX_TraceLog(gX_LOG_INFO, "JSON test 9: non-finite save accepted");
            errors++;
        }
        json_object_put(bad);
        root = json_object_from_file(path);
        if (!root) {
            gX_TraceLog(gX_LOG_INFO, "JSON test 9: valid target lost");
            errors++;
        } else {
            struct json_object *n = json_object_object_get(root, "name");
            if (!n || strcmp(json_object_get_string(n), "gX") != 0) {
                gX_TraceLog(gX_LOG_INFO,
                    "JSON test 9: non-finite save replaced valid target");
                errors++;
            }
            json_object_put(root);
        }
    }

    // 10. injected replacement failure preserves the previous valid file
    {
        struct json_object *next = json_object_new_object();
        json_object_object_add(next, "name", json_object_new_string("updated"));
        int flags = JSON_C_TO_STRING_SPACED | JSON_C_TO_STRING_PRETTY;
        setenv("GX_T_PERSIST_FAIL", "replace", 1);
        if (json_object_to_file_ext(path, next, flags) == 0) {
            gX_TraceLog(gX_LOG_INFO, "JSON test 10: injected replace accepted");
            errors++;
        }
        unsetenv("GX_T_PERSIST_FAIL");
        json_object_put(next);
        root = json_object_from_file(path);
        if (!root) {
            gX_TraceLog(gX_LOG_INFO, "JSON test 10: previous save lost");
            errors++;
        } else {
            struct json_object *n = json_object_object_get(root, "name");
            if (!n || strcmp(json_object_get_string(n), "gX") != 0) {
                gX_TraceLog(gX_LOG_INFO,
                    "JSON test 10: failed replace changed live file");
                errors++;
            }
            json_object_put(root);
        }
    }

    remove(path);
    if (errors == 0) gX_TraceLog(gX_LOG_INFO, "GX_TESTS: JSON round-trip done — 0 errors");
    return errors;
}

//opencode: shader-compiler reload-observer tests (headless — the watch table
//   is pure C bookkeeping; CheckReload needs a GL context and is not exercised)
static gX_I0 gX_Test_Shader_Observer(gX_Shader *shader, gX_I0 *userData) {
    (void)shader;
    gX_I32 *count = (gX_I32 *)userData;
    if (count) (*count)++;
}
static gX_I32 gX_Tests_ShaderCompiler(gX_I0) {
    gX_I32 errors = 0;
    gX_I8 vpBuf[160];
    gX_I8 fpBuf[160];
    gX_Tests_TempPath("obs_test.vert", vpBuf, sizeof(vpBuf));
    gX_Tests_TempPath("obs_test.frag", fpBuf, sizeof(fpBuf));
    const gX_I8 *vp = vpBuf;
    const gX_I8 *fp = fpBuf;
    FILE *f = fopen(vp, "wb");
    if (f) { fputs("#version 330\nvoid main(){ gl_Position = vec4(0); }\n", f); fclose(f); }
    f = fopen(fp, "wb");
    if (f) { fputs("#version 330\nvoid main(){ gl_FragColor = vec4(1); }\n", f); fclose(f); }

    gX_Shader sh = {0};
    sh.id = 424242;   //opencode: fake program id — Watch/Subscribe do not touch GL
    gX_Shader other = {0};
    other.id = 424243;

    // 1. path-less Watch_Ex refused (the old GUI misuse — must not register)
    gX_Shader_Compiler_Watch_Ex(sh, NULL, NULL, NULL, NULL, NULL);
    if (gX_Shader_Compiler_GetObserverCount(sh) != 0) errors++;

    // 2. owner watch with real paths creates an entry, zero observers
    gX_Shader_Compiler_Watch_Ex(sh, vp, fp, NULL, NULL, NULL);
    if (gX_Shader_Compiler_GetObserverCount(sh) != 0) errors++;

    //opencode: dynamic watch-table regression — more than the old 16-entry limit
    {
        gX_Shader expanded[20] = {0};
        for (gX_I32 i = 0; i < 20; i++) {
            expanded[i].id = (gX_U32)(425000 + i);
            gX_Shader_Compiler_Watch_Ex(expanded[i], vp, fp, NULL, NULL, NULL);
            if (gX_Shader_Compiler_GetObserverCount(expanded[i]) != 0) errors++;
        }
        for (gX_I32 i = 0; i < 20; i++)
            gX_Shader_Compiler_Unwatch(expanded[i]);
    }

    // 3. subscribe to an unwatched program → 0 (must NOT create an entry)
    if (gX_Shader_Compiler_Subscribe(other, gX_Test_Shader_Observer, (gX_I0*)1) != 0) errors++;

    // 4. additive observers — two distinct subscribers survive
    gX_I32 hitsA = 0, hitsB = 0;
    if (gX_Shader_Compiler_Subscribe(sh, gX_Test_Shader_Observer, (gX_I0*)&hitsA) != 1) errors++;
    if (gX_Shader_Compiler_Subscribe(sh, gX_Test_Shader_Observer, (gX_I0*)&hitsB) != 1) errors++;
    if (gX_Shader_Compiler_GetObserverCount(sh) != 2) errors++;

    // 5. dedupe — same (callback,userData) again is a no-op
    if (gX_Shader_Compiler_Subscribe(sh, gX_Test_Shader_Observer, (gX_I0*)&hitsA) != 1) errors++;
    if (gX_Shader_Compiler_GetObserverCount(sh) != 2) errors++;

    // 6. NULL callback rejected
    if (gX_Shader_Compiler_Subscribe(sh, NULL, (gX_I0*)&hitsA) != 0) errors++;

    // 7. observer table cap (GX_SHADER_COMPILER_MAX_OBSERVERS = 4)
    gX_I32 hitsC = 0, hitsD = 0, hitsE = 0;
    if (gX_Shader_Compiler_Subscribe(sh, gX_Test_Shader_Observer, (gX_I0*)&hitsC) != 1) errors++;
    if (gX_Shader_Compiler_Subscribe(sh, gX_Test_Shader_Observer, (gX_I0*)&hitsD) != 1) errors++;
    if (gX_Shader_Compiler_Subscribe(sh, gX_Test_Shader_Observer, (gX_I0*)&hitsE) != 0) errors++;  // table full
    if (gX_Shader_Compiler_GetObserverCount(sh) != 4) errors++;

    // 8. unsubscribe removes exactly one observer
    gX_Shader_Compiler_Unsubscribe(sh, gX_Test_Shader_Observer, (gX_I0*)&hitsB);
    if (gX_Shader_Compiler_GetObserverCount(sh) != 3) errors++;
    // 9. repeat unsubscribe → no-op
    gX_Shader_Compiler_Unsubscribe(sh, gX_Test_Shader_Observer, (gX_I0*)&hitsB);
    if (gX_Shader_Compiler_GetObserverCount(sh) != 3) errors++;
    // 10. unsubscribe unknown userData → no-op
    gX_I32 hitsZ = 0;
    gX_Shader_Compiler_Unsubscribe(sh, gX_Test_Shader_Observer, (gX_I0*)&hitsZ);
    if (gX_Shader_Compiler_GetObserverCount(sh) != 3) errors++;
    // 11. freed slot is reusable
    if (gX_Shader_Compiler_Subscribe(sh, gX_Test_Shader_Observer, (gX_I0*)&hitsB) != 1) errors++;
    if (gX_Shader_Compiler_GetObserverCount(sh) != 4) errors++;

    // 12. unwatch deactivates the entry (observers die with it)
    gX_Shader_Compiler_Unwatch(sh);
    if (gX_Shader_Compiler_GetObserverCount(sh) != 0) errors++;
    // 13. re-watch of the same program reuses the slot — stale observers cleared
    gX_Shader_Compiler_Watch_Ex(sh, vp, fp, NULL, NULL, NULL);
    if (gX_Shader_Compiler_GetObserverCount(sh) != 0) errors++;

    gX_Shader_Compiler_Unwatch(sh);
    remove(vp);
    remove(fp);
    if (errors == 0) gX_TraceLog(gX_LOG_INFO, "SHADER_COMPILER observer tests: all passed");
    return errors;
}

//ai: GX-I111 — the preprocessor must resolve #elif chains and comparison
//    operators; the old evaluator treated any nonzero define as true.
static gX_I32 gX_Tests_ShaderPreprocess(gX_I0) {
    gX_I32 errors = 0;
    gX_I8 path[160];
    gX_Tests_TempPath("preprocess_test.frag", path, sizeof(path));
    const gX_I8 *source =
        "#version 330\n"
        "#if MODE == 1\n"
        "int selected = 1;\n"
        "#elif MODE == 2\n"
        "int selected = 2;\n"
        "#else\n"
        "int selected = 3;\n"
        "#endif\n"
        "#if OUTER == 0\n"
        "#if INNER == 1\n"
        "int nested = 1;\n"
        "#elif INNER == 2\n"
        "int nested = 2;\n"
        "#else\n"
        "int nested = 3;\n"
        "#endif\n"
        "#endif\n"
        "#if QUALITY >= 1\n"
        "int high = 1;\n"
        "#else\n"
        "int low = 1;\n"
        "#endif\n"
        "#if QUALITY < 1\n"
        "int low2 = 1;\n"
        "#elif QUALITY == 1\n"
        "int mid2 = 1;\n"
        "#else\n"
        "int high2 = 1;\n"
        "#endif\n";
    FILE *file = fopen(path, "wb");
    if (!file) return 1;
    fputs(source, file);
    fclose(file);
    struct {
        const char *defines;
        const char *want;
        const char *want2;
        const char *reject;
        const char *reject2;
    } cases[] = {
        {"#define MODE 1\n", "int selected = 1;", NULL,
         "int selected = 2;", "int selected = 3;"},
        {"#define MODE 2\n", "int selected = 2;", NULL,
         "int selected = 1;", "int selected = 3;"},
        {"#define MODE 3\n", "int selected = 3;", NULL,
         "int selected = 1;", "int selected = 2;"},
        {"#define OUTER 0\n#define INNER 2\n", "int nested = 2;", NULL,
         "int nested = 1;", "int nested = 3;"},
        {"#define OUTER 1\n#define INNER 2\n", NULL, NULL,
         "int nested", NULL},
        {"#define QUALITY 0\n", "int low = 1;", "int low2 = 1;",
         "int high = 1;", "int high2 = 1;"},
        {"#define QUALITY 1\n", "int high = 1;", "int mid2 = 1;",
         "int low = 1;", "int high2 = 1;"},
        {"#define QUALITY 2\n", "int high = 1;", "int high2 = 1;",
         "int low = 1;", "int mid2 = 1;"},
    };
    for (gX_U32 i = 0; i < sizeof(cases) / sizeof(cases[0]); i++) {
        gX_U64 len = 0;
        gX_I8 *out = gX_Shader_Compiler_Preprocess(path,
            (const gX_I8 *)cases[i].defines, &len);
        if (!out) {
            errors++;
            continue;
        }
        const char *text = (const char *)out;
        gX_I1 bad = 0;
        if (cases[i].want && !strstr(text, cases[i].want)) bad = 1;
        if (cases[i].want2 && !strstr(text, cases[i].want2)) bad = 1;
        if (cases[i].reject && strstr(text, cases[i].reject)) bad = 1;
        if (cases[i].reject2 && strstr(text, cases[i].reject2)) bad = 1;
        if (bad) {
            errors++;
            gX_TraceLog(gX_LOG_WARNING,
                "SHADER_COMPILER preprocess case %u output:\n%s", i, text);
        }
        gX_Shader_Compiler_FreeSource(out);
    }
    remove(path);
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "SHADER_COMPILER preprocess tests: all passed");
    return errors;
}

//ai: RM heap growth must not leave a GUI shader element holding freed storage.
//    The observed water boot loaded a shader after the GUI templates were
//    built, relocated the shader heap, and the next clear read
//    shader->shader->id through the stale slice (ASan heap-use-after-free).
static gX_I32 gX_Tests_GUI_ShaderLifetime(gX_I0) {
    gX_I32 errors = 0;
    //opencode: --test-only runs before gX_Load; a pre-existing slot belongs to
    //   another fixture, so leave it untouched.
    if (gX_ResourceSlot_Find(gX_DATATYPE_STRUCT_SHADER)) return 0;

    gX_ResourceSlot *slot = gX_ResourceSlot_Add(gX_DATATYPE_STRUCT_SHADER);
    if (!slot) {
        gX_TraceLog(gX_LOG_INFO, "GUI SHADER LIFETIME: slot allocation failed");
        return 1;
    }
    gX_Heap *heap = &slot->heap;
    gX_Shader *oldView = (gX_Shader *)gX_Heap_SeekPtr_Index(heap, 0);
    if (!oldView || !heap->fileName2) {
        gX_TraceLog(gX_LOG_INFO, "GUI SHADER LIFETIME: heap setup failed");
        errors++;
    } else {
        oldView->id = 0;   // no watch entry: Clear must not touch GL
        heap->meta[0].USED = true;
        strncpy(heap->fileName2[0], "lifetime_probe.frag",
                sizeof(heap->fileName2[0]) - 1);

        gX_GUI_Element_Shader element = {0};
        strncpy(element.fragPath, "lifetime_probe.frag",
                sizeof(element.fragPath) - 1);
        element.shader = oldView;
        if (gX_GUI_Element_Shader_Resolve(&element) != oldView) errors++;

        //opencode: force the same relocation a late resource load performs.
        if (!gX_Heap_Add_Push_NoPtr(heap)) errors++;
        gX_Shader *liveView = (gX_Shader *)gX_Heap_SeekPtr_Index(heap, 0);
        if (!liveView || liveView == oldView) errors++;
        if (gX_GUI_Element_Shader_Resolve(&element) != liveView) errors++;

        //opencode: deliberately restore the stale slice; Clear must resolve
        //   the live slot instead of dereferencing the freed block.
        element.shader = oldView;
        gX_GUI_Element_Shader_Clear(&element);
        if (element.shader || element.fragPath[0]) errors++;
    }

    gX_RMHeap_Clear(heap);
    gX_Heap_DeInit(heap);
    free(slot->loadMtimes);
    slot->loadMtimes = NULL;
    free(slot->stale);
    slot->stale = NULL;
    slot->active = false;
    slot->type = 0;

    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI SHADER lifetime tests: all passed");
    return errors;
}

//ai: GUI texture/model elements must resolve their live RM slot after a
//    resource-heap growth, just like shader elements (GX-I024 residual).
static gX_I32 gX_Tests_GUI_ResourceLifetime(gX_I0) {
    gX_I32 errors = 0;

    if (!gX_ResourceSlot_Find(gX_DATATYPE_STRUCT_TEXTURE)) {
        gX_ResourceSlot *slot = gX_ResourceSlot_Add(gX_DATATYPE_STRUCT_TEXTURE);
        if (!slot) {
            errors++;
        } else {
            gX_Heap *heap = &slot->heap;
            gX_Texture *oldView = (gX_Texture *)gX_Heap_SeekPtr_Index(heap, 0);
            if (!oldView || !heap->fileName) {
                errors++;
            } else {
                heap->meta[0].USED = true;
                strncpy(heap->fileName[0], "lifetime_probe.png",
                        sizeof(heap->fileName[0]) - 1);
                gX_GUI_Element_Texture element = {0};
                strncpy(element.texturePath, "lifetime_probe.png",
                        sizeof(element.texturePath) - 1);
                element.texture = oldView;
                if (gX_GUI_Element_Texture_Resolve(&element) != oldView) errors++;
                if (!gX_Heap_Add_Push_NoPtr(heap)) errors++;
                gX_Texture *liveView = (gX_Texture *)gX_Heap_SeekPtr_Index(heap, 0);
                if (!liveView || liveView == oldView) errors++;
                if (gX_GUI_Element_Texture_Resolve(&element) != liveView) errors++;
                element.texturePath[0] = '\0';
                if (gX_GUI_Element_Texture_Resolve(&element) != liveView) errors++;
            }
            gX_RMHeap_Clear(heap);
            gX_Heap_DeInit(heap);
            free(slot->loadMtimes);
            slot->loadMtimes = NULL;
            free(slot->stale);
            slot->stale = NULL;
            slot->active = false;
            slot->type = 0;
        }
    }

    if (!gX_ResourceSlot_Find(gX_DATATYPE_STRUCT_MODEL)) {
        gX_ResourceSlot *slot = gX_ResourceSlot_Add(gX_DATATYPE_STRUCT_MODEL);
        if (!slot) {
            errors++;
        } else {
            gX_Heap *heap = &slot->heap;
            gX_Model *oldView = (gX_Model *)gX_Heap_SeekPtr_Index(heap, 0);
            if (!oldView || !heap->fileName) {
                errors++;
            } else {
                heap->meta[0].USED = true;
                strncpy(heap->fileName[0], "lifetime_probe.glb",
                        sizeof(heap->fileName[0]) - 1);
                gX_GUI_Element_Model element = {0};
                strncpy(element.modelPath, "lifetime_probe.glb",
                        sizeof(element.modelPath) - 1);
                element.model = oldView;
                if (gX_GUI_Element_Model_Resolve(&element) != oldView) errors++;
                if (!gX_Heap_Add_Push_NoPtr(heap)) errors++;
                gX_Model *liveView = (gX_Model *)gX_Heap_SeekPtr_Index(heap, 0);
                if (!liveView || liveView == oldView) errors++;
                if (gX_GUI_Element_Model_Resolve(&element) != liveView) errors++;
                element.modelPath[0] = '\0';
                if (gX_GUI_Element_Model_Resolve(&element) != liveView) errors++;
            }
            gX_RMHeap_Clear(heap);
            gX_Heap_DeInit(heap);
            free(slot->loadMtimes);
            slot->loadMtimes = NULL;
            free(slot->stale);
            slot->stale = NULL;
            slot->active = false;
            slot->type = 0;
        }
    }

    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI resource lifetime tests: all passed");
    return errors;
}

//ai: async OBJ parsing must deindex independent position/normal/UV streams;
//    the old path copied attrib.num_vertices for every stream and overran
//    shared or missing attributes (GX-I024 M11F-01).
static gX_I32 gX_Tests_ModelObjParse(gX_I0) {
    gX_I32 errors = 0;
    const gX_U64 uploadBoundary =
        (0xFFFFFFFFu / (3 * sizeof(gX_F32))) / 3u * 3u;
    if (gX_Model_ObjCountsValid(0) || gX_Model_ObjCountsValid(1)
        || gX_Model_ObjCountsValid(2) || gX_Model_ObjCountsValid(4)
        || gX_Model_ObjCountsValid(0x7FFFFFFFULL)
        || gX_Model_ObjCountsValid(uploadBoundary + 3u)) {
        gX_TraceLog(gX_LOG_INFO, "MODEL OBJ count admission accepted bad counts");
        errors++;
    }
    if (!gX_Model_ObjCountsValid(3) || !gX_Model_ObjCountsValid(6)
        || !gX_Model_ObjCountsValid(uploadBoundary)) {
        gX_TraceLog(gX_LOG_INFO, "MODEL OBJ count admission rejected valid counts");
        errors++;
    }
    if (!gX_Model_PathIsObj("mesh.obj") || !gX_Model_PathIsObj("mesh.OBJ")
        || !gX_Model_PathIsObj("mesh.Obj") || gX_Model_PathIsObj("mesh.objx")
        || gX_Model_PathIsObj("mesh") || gX_Model_PathIsObj(NULL)) {
        gX_TraceLog(gX_LOG_INFO, "MODEL OBJ extension predicate is wrong");
        errors++;
    }
    struct {
        const gX_I8 *name;
        const gX_I8 *text;
        gX_U32 vertices;
        gX_U32 triangles;
    } cases[] = {
        { "shared normal",
          "v 0 0 0\nv 1 0 0\nv 0 1 0\n"
          "vt 0 0\nvt 1 0\nvt 0 1\nvn 0 0 1\n"
          "f 1/1/1 2/2/1 3/3/1\n", 3, 1 },
        { "no normals",
          "v 0 0 0\nv 1 0 0\nv 0 1 0\n"
          "vt 0 0\nvt 1 0\nvt 0 1\n"
          "f 1/1 2/2 3/3\n", 3, 1 },
        { "no uvs",
          "v 0 0 0\nv 1 0 0\nv 0 1 0\n"
          "vn 0 0 1\nvn 0 0 1\nvn 0 0 1\n"
          "f 1//1 2//2 3//3\n", 3, 1 },
        { "positions only",
          "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", 3, 1 },
        { "quad triangulation",
          "v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nf 1 2 3 4\n", 6, 2 },
        { "six-gon fan",
          "v 0 0 0\nv 1 0 0\nv 2 1 0\nv 1 2 0\nv 0 2 0\nv -1 1 0\n"
          "f 1 2 3 4 5 6\n", 12, 4 },
        { "indexed quad",
          "v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\n"
          "vn 0 0 1\n"
          "f 1//1 2//1 3//1\nf 1//1 3//1 4//1\n", 6, 2 },
    };

    for (gX_U32 i = 0; i < sizeof(cases) / sizeof(cases[0]); i++) {
        gX_Model_ObjData data = {0};
        gX_I32 parseError = gX_Model_ObjParse(cases[i].text,
            (gX_U32)strlen(cases[i].text), &data);
        if (parseError != 0) {
            gX_TraceLog(gX_LOG_INFO, "MODEL OBJ parse '%s' failed: %d",
                cases[i].name, parseError);
            errors++;
            continue;
        }
        if (data.vertexCount != cases[i].vertices
            || data.triangleCount != cases[i].triangles
            || !data.positions) {
            gX_TraceLog(gX_LOG_INFO,
                "MODEL OBJ parse '%s' counts %u/%u want %u/%u",
                cases[i].name, data.vertexCount, data.triangleCount,
                cases[i].vertices, cases[i].triangles);
            errors++;
        }
        if (strcmp(cases[i].name, "shared normal") == 0) {
            if (!data.normals || !data.texcoords) {
                errors++;
            } else {
                for (gX_U32 v = 0; v < 3; v++) {
                    if (data.normals[v * 3 + 2] != 1.0f) errors++;
                }
                if (data.texcoords[0] != 0.0f || data.texcoords[1] != 1.0f
                    || data.texcoords[2] != 1.0f || data.texcoords[3] != 1.0f) {
                    errors++;
                }
            }
        }
        if (strcmp(cases[i].name, "no normals") == 0
            && (data.normals != NULL || data.texcoords == NULL)) errors++;
        if (strcmp(cases[i].name, "no uvs") == 0
            && (data.texcoords != NULL || data.normals == NULL)) errors++;
        if (strcmp(cases[i].name, "positions only") == 0
            && (data.normals != NULL || data.texcoords != NULL)) errors++;
        if (strcmp(cases[i].name, "quad triangulation") == 0
            && (data.normals != NULL || data.texcoords != NULL)) errors++;
        if (strcmp(cases[i].name, "indexed quad") == 0 && data.positions) {
            if (data.positions[0] != 0.0f || data.positions[3] != 1.0f
                || data.positions[6] != 1.0f || data.positions[9] != 0.0f
                || data.positions[12] != 1.0f || data.positions[13] != 1.0f) errors++;
        }
        gX_Model_ObjFree(&data);
    }

    //ai: GX-I175 — a 47-corner face must use the heap path and emit 45
    //    triangles; the old fixed 16-slot parser aborted at six corners.
    {
        gX_I8 text[4096];
        gX_I32 n = 0;
        for (gX_I32 i = 0; i < 47; i++)
            n += snprintf(text + n, sizeof(text) - (size_t)n,
                "v %d 0 0\n", i);
        n += snprintf(text + n, sizeof(text) - (size_t)n, "f");
        for (gX_I32 i = 1; i <= 47; i++)
            n += snprintf(text + n, sizeof(text) - (size_t)n, " %d", i);
        n += snprintf(text + n, sizeof(text) - (size_t)n, "\n");
        gX_Model_ObjData data = {0};
        gX_I32 parseError = gX_Model_ObjParse(text, (gX_U32)n, &data);
        if (parseError != 0 || data.vertexCount != 135
            || data.triangleCount != 45 || !data.positions) {
            gX_TraceLog(gX_LOG_INFO,
                "MODEL OBJ 47-gon failed: err=%d counts %u/%u",
                parseError, data.vertexCount, data.triangleCount);
            errors++;
        } else if (data.positions[0] != 0.0f
            || data.positions[3] != 1.0f
            || data.positions[6] != 2.0f
            || data.positions[396] != 0.0f
            || data.positions[399] != 45.0f
            || data.positions[402] != 46.0f) {
            errors++;
        }
        gX_Model_ObjFree(&data);
    }

    //ai: GX-I175 — raw (non-triangulated) shapes keep one face record with
    //    the full corner ring and a one-face emitted range.
    {
        const gX_I8 *text =
            "v 0 0 0\nv 1 0 0\nv 2 1 0\nv 1 2 0\nv 0 2 0\nv -1 1 0\n"
            "f 1 2 3 4 5 6\n";
        gX_U32 faces = 0, corners = 0, shapeLength = 0;
        if (gX_Model_ObjRawProbe(text, (gX_U32)strlen(text), &faces, &corners,
                &shapeLength) != 0
            || faces != 1 || corners != 6 || shapeLength != 1) {
            gX_TraceLog(gX_LOG_INFO,
                "MODEL OBJ raw shape failed: faces=%u corners=%u len=%u",
                faces, corners, shapeLength);
            errors++;
        }
    }

    //ai: GX-I175 — OBJ indices are 1-based; zero and out-of-range relative
    //    references must not alias vertex 0.
    {
        const gX_I8 *zeroIndex =
            "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 0 1 2\n";
        const gX_I8 *negativeIndex =
            "v 0 0 0\nv 1 0 0\nv 0 1 0\nf -4 1 2\n";
        gX_Model_ObjData data = {0};
        if (gX_Model_ObjParse(zeroIndex, (gX_U32)strlen(zeroIndex),
                &data) == 0) {
            gX_TraceLog(gX_LOG_INFO, "MODEL OBJ zero index was accepted");
            errors++;
        }
        gX_Model_ObjFree(&data);
        if (gX_Model_ObjParse(negativeIndex, (gX_U32)strlen(negativeIndex),
                &data) == 0) {
            gX_TraceLog(gX_LOG_INFO, "MODEL OBJ out-of-range index was accepted");
            errors++;
        }
        gX_Model_ObjFree(&data);
    }

    //ai: GX-I175 — a concave clip must validate the resolved position index
    //    before sampling; bad indices fall back to the fan and are rejected.
    {
        const gX_I8 *quadZero =
            "v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nf 0 1 2 3\n";
        const gX_I8 *quadFar =
            "v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nf 1 2 3 99\n";
        gX_Model_ObjData data = {0};
        if (gX_Model_ObjParse(quadZero, (gX_U32)strlen(quadZero),
                &data) == 0) {
            gX_TraceLog(gX_LOG_INFO, "MODEL OBJ quad zero index was accepted");
            errors++;
        }
        gX_Model_ObjFree(&data);
        if (gX_Model_ObjParse(quadFar, (gX_U32)strlen(quadFar),
                &data) == 0) {
            gX_TraceLog(gX_LOG_INFO, "MODEL OBJ quad far index was accepted");
            errors++;
        }
        gX_Model_ObjFree(&data);
    }

    //ai: GX-I175 — an empty o/g/usemtl/mtllib payload must not scan past the
    //    line; the parse result is not asserted, only memory safety.
    {
        const gX_I8 *emptyNames =
            "o \n"
            "g \n"
            "usemtl \n"
            "mtllib \n"
            "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n";
        gX_Model_ObjData data = {0};
        gX_Model_ObjParse(emptyNames, (gX_U32)strlen(emptyNames), &data);
        gX_Model_ObjFree(&data);
    }

    //ai: GX-I175 — a concave ring must not be forced through a fan; every
    //    emitted triangle keeps the ring winding and the areas sum to the
    //    polygon area. The C-shape fan has a negative triangle.
    {
        const gX_I8 *text =
            "v 0 0 0\n"
            "v 3 0 0\n"
            "v 3 1 0\n"
            "v 1 1 0\n"
            "v 1 2 0\n"
            "v 3 2 0\n"
            "v 3 3 0\n"
            "v 0 3 0\n"
            "f 1 2 3 4 5 6 7 8\n";
        gX_Model_ObjData data = {0};
        gX_I32 parseError = gX_Model_ObjParse(text, (gX_U32)strlen(text),
            &data);
        if (parseError != 0 || data.vertexCount != 18
            || data.triangleCount != 6 || !data.positions) {
            gX_TraceLog(gX_LOG_INFO,
                "MODEL OBJ concave parse failed: err=%d counts %u/%u",
                parseError, data.vertexCount, data.triangleCount);
            errors++;
        } else {
            gX_F64 sum = 0.0;
            gX_I1 positive = 1;
            for (gX_U32 tri = 0; tri < data.triangleCount; tri++) {
                const gX_F32 *a = &data.positions[tri * 9 + 0];
                const gX_F32 *b = &data.positions[tri * 9 + 3];
                const gX_F32 *c = &data.positions[tri * 9 + 6];
                gX_F64 area2 = ((gX_F64)b[0] - a[0])
                    * ((gX_F64)c[1] - a[1])
                    - ((gX_F64)b[1] - a[1])
                    * ((gX_F64)c[0] - a[0]);
                if (area2 <= 1.0e-6) positive = 0;
                if ((a[0] == b[0] && a[1] == b[1] && a[2] == b[2])
                    || (a[0] == c[0] && a[1] == c[1] && a[2] == c[2])
                    || (b[0] == c[0] && b[1] == c[1] && b[2] == c[2]))
                    positive = 0;
                sum += area2;
            }
            if (!positive || fabs(sum - 14.0) > 1.0e-4) {
                gX_TraceLog(gX_LOG_INFO,
                    "MODEL OBJ concave winding failed: positive=%d sum=%.6f",
                    positive, sum);
                errors++;
            }
        }
        gX_Model_ObjFree(&data);
    }

    //ai: GX-I175 — an overlong face is fatal; it must not be skipped and
    //    leave later indices pointing at a shortened stream.
    {
        gX_I8 overlong[6000];
        gX_I32 n = snprintf(overlong, sizeof(overlong),
            "v 0 0 0\nv 1 0 0\nv 0 1 0\nf");
        for (gX_I32 i = 0; i < 2200; i++)
            n += snprintf(overlong + n, sizeof(overlong) - (size_t)n,
                " 1");
        n += snprintf(overlong + n, sizeof(overlong) - (size_t)n, "\n");
        gX_Model_ObjData data = {0};
        if (gX_Model_ObjParse(overlong, (gX_U32)n, &data) == 0) errors++;
        gX_Model_ObjFree(&data);
    }

    //ai: GX-I175 — an overlong declaration after valid geometry is fatal.
    {
        gX_I8 overlong[6200];
        gX_I32 n = snprintf(overlong, sizeof(overlong),
            "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\nv");
        for (gX_I32 i = 0; i < 2200; i++)
            n += snprintf(overlong + n, sizeof(overlong) - (size_t)n,
                " 1");
        n += snprintf(overlong + n, sizeof(overlong) - (size_t)n, "\n");
        gX_Model_ObjData data = {0};
        if (gX_Model_ObjParse(overlong, (gX_U32)n, &data) == 0) errors++;
        gX_Model_ObjFree(&data);
    }

    //ai: GX-I175 — an overlong comment is safe to ignore; the valid face
    //    before it must survive with its original indices.
    {
        gX_I8 overlong[6200];
        gX_I32 n = snprintf(overlong, sizeof(overlong),
            "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n#");
        for (gX_I32 i = 0; i < 2200; i++)
            n += snprintf(overlong + n, sizeof(overlong) - (size_t)n,
                " x");
        n += snprintf(overlong + n, sizeof(overlong) - (size_t)n, "\n");
        gX_Model_ObjData data = {0};
        gX_I32 parseError = gX_Model_ObjParse(overlong, (gX_U32)n, &data);
        if (parseError != 0 || data.vertexCount != 3
            || data.triangleCount != 1) errors++;
        gX_Model_ObjFree(&data);
    }

    //ai: GX-I175 — a short invalid face between valid faces is ignored,
    //    not fatal; the later face defines the geometry.
    {
        const gX_I8 *shortFace =
            "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1\nf 1 2 3\n";
        gX_Model_ObjData data = {0};
        if (gX_Model_ObjParse(shortFace, (gX_U32)strlen(shortFace),
                &data) != 0
            || data.vertexCount != 3 || data.triangleCount != 1) errors++;
        gX_Model_ObjFree(&data);
    }

    gX_Model_ObjData invalid = {0};
    const gX_I8 *invalidText = "v 0 0 0\nf 1 2 3\n";
    if (gX_Model_ObjParse(invalidText, (gX_U32)strlen(invalidText), &invalid) == 0) errors++;
    gX_Model_ObjFree(&invalid);

    //ai: GX-I175 — omitted optional indices stay absent; explicit zero and
    //    out-of-range positive/negative references are fatal in both loaders.
    {
        const gX_I8 *badUV =
            "v 0 0 0\nv 1 0 0\nv 0 1 0\nvt 0 0\nf 1/2 2/2 3/2\n";
        const gX_I8 *badNormal =
            "v 0 0 0\nv 1 0 0\nv 0 1 0\nvn 0 0 1\nf 1//2 2//2 3//2\n";
        const gX_I8 *zeroUV =
            "v 0 0 0\nv 1 0 0\nv 0 1 0\nvt 0 0\nf 1/0 2/1 3/1\n";
        const gX_I8 *negativeUV =
            "v 0 0 0\nv 1 0 0\nv 0 1 0\nvt 0 0\nf 1/-4 2/1 3/1\n";
        const gX_I8 *omitted =
            "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n";
        const gX_I8 *intMinIndex =
            "v 0 0 0\nv 1 0 0\nv 0 1 0\nvt 0 0\n"
            "f 1/-2147483648 2 3\n";
        const gX_I8 *intMaxIndex =
            "v 0 0 0\nv 1 0 0\nv 0 1 0\nvt 0 0\nf 1/2147483647 2/1 3/1\n";
        const gX_I8 *texts[7] = {badUV, badNormal, zeroUV, negativeUV,
            omitted, intMinIndex, intMaxIndex};
        for (gX_I32 i = 0; i < 7; i++) {
            gX_Model_ObjData data = {0};
            gX_I32 parseError = gX_Model_ObjParse(texts[i],
                (gX_U32)strlen(texts[i]), &data);
            if ((i != 4 && parseError == 0) || (i == 4 && parseError != 0))
                errors++;
            gX_Model_ObjFree(&data);
        }
    }

    //ai: GX-I175 — object boundaries split meshes even when the material is
    //    unchanged; async must reproduce the same ordered runs.
    {
        const gX_I8 *text =
            "o first\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n"
            "o second\nv 2 0 0\nv 3 0 0\nv 2 1 0\nf 4 5 6\n";
        gX_Model_ObjData data = {0};
        if (gX_Model_ObjParse(text, (gX_U32)strlen(text), &data) != 0
            || data.meshCount != 2 || !data.meshIds
            || data.meshIds[0] != 0 || data.meshIds[1] != 1) errors++;
        gX_Model_ObjFree(&data);
    }

    //ai: GX-I175 — public loaders must finalize finite UV/normal attributes
    //    without losing authored entries in a partially missing mesh.
    {
        gX_Model model = {0};
        gX_Mesh mesh = {0};
        gX_F32 vertices[9] = {0, 0, 0, 1, 0, 0, 0, 1, 0};
        gX_F32 normals[9] = {0, 1, 0, NAN, NAN, NAN, NAN, NAN, NAN};
        gX_F32 texcoords[6] = {0.25f, 0.5f, NAN, NAN, NAN, NAN};
        mesh.vertexCount = 3;
        mesh.triangleCount = 1;
        mesh.vertices = vertices;
        mesh.normals = normals;
        mesh.texcoords = texcoords;
        model.meshCount = 1;
        model.meshes = &mesh;
        if (gX_Model_PrepareAttributes(&model, "finalize.obj") < 1
            || mesh.normals[0] != 0.0f || mesh.normals[1] != 1.0f
            || mesh.normals[2] != 0.0f
            || mesh.texcoords[0] != 0.25f
            || mesh.texcoords[1] != 0.5f) errors++;
        for (gX_I32 v = 0; v < 9; v++)
            if (!isfinite(mesh.normals[v])) errors++;
        for (gX_I32 v = 0; v < 6; v++)
            if (!isfinite(mesh.texcoords[v])) errors++;

        gX_Mesh generated = {0};
        gX_F32 generatedVertices[9] = {0, 0, 0, 1, 0, 0, 0, 1, 0};
        generated.vertexCount = 3;
        generated.triangleCount = 1;
        generated.vertices = generatedVertices;
        model.meshes = &generated;
        if (gX_Model_PrepareAttributes(&model, "finalize.obj") < 1
            || generated.normals == NULL || generated.texcoords == NULL) {
            errors++;
        } else {
            for (gX_I32 v = 0; v < 9; v++)
                if (!isfinite(generated.normals[v])) errors++;
            for (gX_I32 v = 0; v < 6; v++)
                if (!isfinite(generated.texcoords[v])) errors++;
        }
        free(generated.normals);
        free(generated.texcoords);
    }

    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "MODEL OBJ parse tests: all passed");
    return errors;
}

//ai: GX-I175 — pending requests are owned by handle, not by path; cancelling
//    four abandoned requests must not exhaust the queue for later loads.
static gX_I32 gX_Tests_ModelAsyncOwnership(gX_I0) {
    gX_I32 errors = 0;
    gX_I8 pathA[256], pathB[256];
    gX_Tests_TempPath("async_a.obj", pathA, sizeof(pathA));
    gX_Tests_TempPath("async_b.obj", pathB, sizeof(pathB));
    const gX_I8 *text = "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n";
    FILE *file = fopen((const char *)pathA, "wb");
    if (file) { fputs((const char *)text, file); fclose(file); }
    file = fopen((const char *)pathB, "wb");
    if (file) { fputs((const char *)text, file); fclose(file); }

    gX_U32 first = gX_Model_AsyncLoadStart(pathA);
    gX_U32 second = gX_Model_AsyncLoadStart(pathB);
    if (first == 0 || second == 0 || first == second) {
        gX_TraceLog(gX_LOG_INFO, "MODEL async ownership: distinct start failed");
        errors++;
    }
    gX_Model_AsyncLoadCancel(first);
    gX_Model_AsyncLoadCancel(second);
    for (gX_I32 wait = 0; wait < 2000
            && (!gX_Model_AsyncLoadIsDone(first)
                || !gX_Model_AsyncLoadIsDone(second)); wait++)
        gX_Thread_Sleep(1);

    gX_U32 requests[4];
    for (gX_I32 i = 0; i < 4; i++)
        requests[i] = gX_Model_AsyncLoadStart(pathA);
    for (gX_I32 i = 0; i < 4; i++) {
        if (requests[i] == 0) {
            gX_TraceLog(gX_LOG_INFO,
                "MODEL async ownership: queue not reclaimed at %d", i);
            errors++;
        }
        for (gX_I32 j = 0; j < i; j++)
            if (requests[i] == requests[j]) errors++;
        gX_Model_AsyncLoadCancel(requests[i]);
    }
    for (gX_I32 wait = 0; wait < 2000; wait++) {
        gX_I1 allDone = 1;
        for (gX_I32 i = 0; i < 4; i++)
            if (!gX_Model_AsyncLoadIsDone(requests[i])) allDone = 0;
        if (allDone) break;
        gX_Thread_Sleep(1);
    }
    gX_U32 last = gX_Model_AsyncLoadStart(pathA);
    if (last == 0) {
        gX_TraceLog(gX_LOG_INFO, "MODEL async ownership: final start failed");
        errors++;
    }
    gX_Model_AsyncLoadCancel(last);
    for (gX_I32 wait = 0; wait < 2000
            && !gX_Model_AsyncLoadIsDone(last); wait++)
        gX_Thread_Sleep(1);

    //ai: GX-I175 — Finish must own the completed slot and release it on error.
    {
        gX_I8 pathC[256];
        gX_Tests_TempPath("async_bad.obj", pathC, sizeof(pathC));
        file = fopen((const char *)pathC, "wb");
        if (file) { fputs("v 0 0 0\nf 1 2 99\n", file); fclose(file); }
        gX_U32 failed = gX_Model_AsyncLoadStart(pathC);
        for (gX_I32 wait = 0; wait < 2000
                && !gX_Model_AsyncLoadIsDone(failed); wait++)
            gX_Thread_Sleep(1);
        gX_Model failedModel = gX_Model_AsyncLoadFinish(failed);
        if (failedModel.meshCount != 0) {
            gX_TraceLog(gX_LOG_INFO,
                "MODEL async ownership: failed finish published geometry");
            errors++;
        }
        gX_Model_Unload(failedModel);

        gX_U32 cancelled = gX_Model_AsyncLoadStart(pathC);
        for (gX_I32 wait = 0; wait < 2000
                && !gX_Model_AsyncLoadIsDone(cancelled); wait++)
            gX_Thread_Sleep(1);
        gX_Model_AsyncLoadCancel(cancelled);
        gX_Model cancelledModel = gX_Model_AsyncLoadFinish(cancelled);
        if (cancelledModel.meshCount != 0) errors++;
        gX_Model_Unload(cancelledModel);

        gX_U32 resumed = gX_Model_AsyncLoadStart(pathA);
        if (resumed == 0) {
            gX_TraceLog(gX_LOG_INFO,
                "MODEL async ownership: finish did not release the slot");
            errors++;
        }
        gX_Model_AsyncLoadCancel(resumed);
        for (gX_I32 wait = 0; wait < 2000
                && !gX_Model_AsyncLoadIsDone(resumed); wait++)
            gX_Thread_Sleep(1);

        //ai: GX-I175 — a full queue of completed failures must drain through
        //    Finish without leaving a stale slot.
        {
            gX_U32 failedRequests[4] = {0};
            for (gX_I32 i = 0; i < 4; i++) {
                failedRequests[i] = gX_Model_AsyncLoadStart(pathC);
                if (failedRequests[i] == 0) errors++;
            }
            for (gX_I32 i = 0; i < 4; i++) {
                for (gX_I32 wait = 0; wait < 2000 && failedRequests[i] != 0
                        && !gX_Model_AsyncLoadIsDone(failedRequests[i]); wait++)
                    gX_Thread_Sleep(1);
            }
            for (gX_I32 i = 0; i < 4; i++) {
                gX_Model failed = gX_Model_AsyncLoadFinish(failedRequests[i]);
                if (failed.meshCount != 0) errors++;
                gX_Model_Unload(failed);
            }
        }
        remove((const char *)pathC);
    }

    remove((const char *)pathA);
    remove((const char *)pathB);
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "MODEL async ownership tests: all passed");
    return errors;
}

//ai: GX-I243 — glTF confinement fails closed for truncated roots and joins,
//    unresolvable roots and indeterminate sidecar canonicalization.
static gX_I1 gx_test_write_text_file(const gX_I8 *path, const gX_I8 *text)
{
    FILE *file = fopen((const char *)path, "wb");
    if (!file) return 0;
    fputs((const char *)text, file);
    fclose(file);
    return 1;
}

//ai: GX-I243 — renderer-only confinement tests stay out of kernel builds.
#if gX_ENABLE_RENDERER == 1
static gX_I32 gX_Tests_GLTFConfinement(gX_I0)
{
#if defined(_WIN32)
    return 0;
#else
    gX_I32 errors = 0;
    gX_I8 root[256], model[384], sidecar[384], blocked[384];
    gX_I8 longPath[2048], longModel[2080];
    snprintf((char *)root, sizeof(root), "/tmp/gx_gltf_conf_%ld", (long)getpid());
    rmdir((char *)root);
    if (mkdir((char *)root, 0700) != 0) return 1;
    snprintf((char *)sidecar, sizeof(sidecar), "%s/secret.png", root);
    if (!gx_test_write_text_file(sidecar, "x")) errors++;
    snprintf((char *)model, sizeof(model), "%s/safe.gltf", root);
    if (!gx_test_write_text_file(model,
            "{\"asset\":{\"version\":\"2.0\"},\"images\":[{\"uri\":\"secret.png\"}]}")
        || !gX_RendererGFX_GLB_ValidateImageConfinement(model)) {
        gX_TraceLog(gX_LOG_INFO,
            "GLTF CONFINEMENT FAIL: in-root sidecar rejected");
        errors++;
    }
    snprintf((char *)model, sizeof(model), "%s/missing.gltf", root);
    if (!gx_test_write_text_file(model,
            "{\"asset\":{\"version\":\"2.0\"},\"images\":[{\"uri\":\"missing.png\"}]}")
        || !gX_RendererGFX_GLB_ValidateImageConfinement(model)) {
        gX_TraceLog(gX_LOG_INFO,
            "GLTF CONFINEMENT FAIL: missing sidecar rejected");
        errors++;
    }
    snprintf((char *)blocked, sizeof(blocked), "%s/blocked", root);
    if (mkdir((char *)blocked, 0700) != 0) {
        errors++;
    } else {
        if (chmod((char *)blocked, 0) != 0) errors++;
        snprintf((char *)model, sizeof(model), "%s/blocked.gltf", root);
        if (!gx_test_write_text_file(model,
                "{\"asset\":{\"version\":\"2.0\"},\"images\":[{\"uri\":\"blocked/secret.png\"}]}")
            || gX_RendererGFX_GLB_ValidateImageConfinement(model)) {
            gX_TraceLog(gX_LOG_INFO,
                "GLTF CONFINEMENT FAIL: unreadable sidecar accepted");
            errors++;
        }
        chmod((char *)blocked, 0700);
        rmdir((char *)blocked);
    }
    rmdir((char *)root);

    gX_I32 baseLength = snprintf((char *)longPath, sizeof(longPath),
        "/tmp/gx_gltf_long_%ld", (long)getpid());
    if (baseLength <= 0 || baseLength >= (gX_I32)sizeof(longPath)) return errors + 1;
    if (mkdir((char *)longPath, 0700) != 0) errors++;
    for (gX_I32 d = 0; d < 5; d++) {
        size_t length = strlen((char *)longPath);
        if (length + 1 + 220 + 16 >= sizeof(longPath)) break;
        longPath[length++] = '/';
        memset(longPath + length, (int)('a' + d), 220);
        length += 220;
        longPath[length] = '\0';
        if (mkdir((char *)longPath, 0700) != 0) { errors++; break; }
    }
    snprintf((char *)longModel, sizeof(longModel), "%s/long.gltf", longPath);
    if (strlen((char *)longModel) <= 1023
        || !gx_test_write_text_file(longModel,
            "{\"asset\":{\"version\":\"2.0\"}}")
        || gX_RendererGFX_GLB_ValidateImageConfinement(longModel)) {
        gX_TraceLog(gX_LOG_INFO,
            "GLTF CONFINEMENT FAIL: long model root accepted");
        errors++;
    }
    remove((char *)longModel);
    while ((gX_I32)strlen((char *)longPath) > baseLength) {
        rmdir((char *)longPath);
        gX_I8 *slash = strrchr((char *)longPath, '/');
        if (!slash) break;
        *slash = '\0';
    }
    rmdir((char *)longPath);
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GLTF confinement tests: all passed");
    return errors;
#endif
}
#endif

//ai: GX-I244 — shader includes resolve per directory and condition overflow fails.
static gX_I0 gx_test_append_text(gX_I8 *dst, size_t size, const gX_I8 *src)
{
    size_t have = strlen((const char *)dst);
    size_t add = strlen((const char *)src);
    if (have + add + 1 >= size) return;
    memcpy(dst + have, src, add + 1);
}

static gX_I32 gX_Tests_ShaderCompilerBounds(gX_I0)
{
#if defined(_WIN32)
    return 0;
#else
    gX_I32 errors = 0;
    gX_I8 root[256], dirA[320], dirB[320], file[384], mainPath[384];
    gX_I8 dirLocal[320], dirNoLocal[320], dirOnly[320], dirMissing[320];
    snprintf((char *)root, sizeof(root), "/tmp/gx_shader_bounds_%ld",
        (long)getpid());
    rmdir((char *)root);
    if (mkdir((char *)root, 0700) != 0) return 1;
    snprintf((char *)dirA, sizeof(dirA), "%s/a", root);
    snprintf((char *)dirB, sizeof(dirB), "%s/b", root);
    if (mkdir((char *)dirA, 0700) != 0 || mkdir((char *)dirB, 0700) != 0) {
        rmdir((char *)dirA);
        rmdir((char *)dirB);
        rmdir((char *)root);
        return 1;
    }
    snprintf((char *)file, sizeof(file), "%s/common.glsl", dirA);
    if (!gx_test_write_text_file(file, "float commonA = 11.0;\n")) errors++;
    snprintf((char *)file, sizeof(file), "%s/common.glsl", dirB);
    if (!gx_test_write_text_file(file, "float commonB = 22.0;\n")) errors++;
    snprintf((char *)file, sizeof(file), "%s/a.glsl", dirA);
    if (!gx_test_write_text_file(file,
            "#include \"common.glsl\"\nfloat fromA = commonA;\n")) errors++;
    snprintf((char *)file, sizeof(file), "%s/b.glsl", dirB);
    if (!gx_test_write_text_file(file,
            "#include \"common.glsl\"\nfloat fromB = commonB;\n")) errors++;
    snprintf((char *)mainPath, sizeof(mainPath), "%s/main.frag", root);
    if (!gx_test_write_text_file(mainPath,
            "#version 330\n#include \"a/a.glsl\"\n#include \"b/b.glsl\"\n"
            "void main(){gl_FragColor=vec4(fromA+fromB);}\n")) errors++;
    gX_U64 length = 0;
    gX_I8 *preprocessed = gX_Shader_Compiler_Preprocess(mainPath, NULL, &length);
    if (!preprocessed) {
        gX_TraceLog(gX_LOG_INFO,
            "SHADER BOUNDS FAIL: include preprocessing failed");
        errors++;
    } else {
        const char *text = (const char *)preprocessed;
        if (!strstr(text, "float commonA = 11.0;")
            || !strstr(text, "float commonB = 22.0;")
            || !strstr(text, "float fromA = commonA;")
            || !strstr(text, "float fromB = commonB;")
            || strstr(text, "// [missing:")) {
            gX_TraceLog(gX_LOG_INFO,
                "SHADER BOUNDS FAIL: nested include cache leaked directories");
            errors++;
        }
        gX_Shader_Compiler_FreeSource(preprocessed);
    }

    snprintf((char *)dirLocal, sizeof(dirLocal), "%s/localc", root);
    snprintf((char *)dirNoLocal, sizeof(dirNoLocal), "%s/nolocalc", root);
    snprintf((char *)dirOnly, sizeof(dirOnly), "%s/onlylocal", root);
    snprintf((char *)dirMissing, sizeof(dirMissing), "%s/onlymissing", root);
    if (mkdir((char *)dirLocal, 0700) != 0
        || mkdir((char *)dirNoLocal, 0700) != 0
        || mkdir((char *)dirOnly, 0700) != 0
        || mkdir((char *)dirMissing, 0700) != 0) errors++;
    snprintf((char *)file, sizeof(file), "%s/fractal_math.glsl", dirLocal);
    if (!gx_test_write_text_file(file, "float localMath = 44.0;\n")) errors++;
    snprintf((char *)file, sizeof(file), "%s/step.glsl", dirNoLocal);
    if (!gx_test_write_text_file(file,
            "#include \"fractal_math.glsl\"\nfloat noLocal = 33.0;\n")) errors++;
    snprintf((char *)file, sizeof(file), "%s/step.glsl", dirLocal);
    if (!gx_test_write_text_file(file,
            "#include \"fractal_math.glsl\"\nfloat localStep = localMath;\n")) errors++;
    snprintf((char *)file, sizeof(file), "%s/only.glsl", dirOnly);
    if (!gx_test_write_text_file(file, "float localOnly = 55.0;\n")) errors++;
    snprintf((char *)file, sizeof(file), "%s/step.glsl", dirOnly);
    if (!gx_test_write_text_file(file,
            "#include \"only.glsl\"\nfloat fromLocal = localOnly;\n")) errors++;
    snprintf((char *)file, sizeof(file), "%s/step.glsl", dirMissing);
    if (!gx_test_write_text_file(file, "#include \"only.glsl\"\n")) errors++;
    snprintf((char *)mainPath, sizeof(mainPath), "%s/cache_main.frag", root);
    if (!gx_test_write_text_file(mainPath,
            "#version 330\n"
            "#include \"nolocalc/step.glsl\"\n"
            "#include \"localc/step.glsl\"\n"
            "#include \"onlylocal/step.glsl\"\n"
            "#include \"onlymissing/step.glsl\"\n"
            "void main(){}\n")) errors++;
    length = 0;
    preprocessed = gX_Shader_Compiler_Preprocess(mainPath, NULL, &length);
    if (!preprocessed) {
        gX_TraceLog(gX_LOG_INFO,
            "SHADER BOUNDS FAIL: shared/local include preprocessing failed");
        errors++;
    } else {
        const char *text = (const char *)preprocessed;
        if (!strstr(text, "vec2 dd_quick_two_sum")
            || !strstr(text, "float noLocal = 33.0;")
            || !strstr(text, "float localMath = 44.0;")
            || !strstr(text, "float localStep = localMath;")
            || !strstr(text, "float localOnly = 55.0;")
            || !strstr(text, "float fromLocal = localOnly;")
            || !strstr(text, "// [missing: only.glsl]")
            || strstr(text, "// [missing: fractal_math.glsl]")) {
            gX_TraceLog(gX_LOG_INFO,
                "SHADER BOUNDS FAIL: shared/local include cache ordering drifted");
            errors++;
        }
        gX_Shader_Compiler_FreeSource(preprocessed);
    }

    gX_I8 source[2048];
    source[0] = '\0';
    gx_test_append_text(source, sizeof(source), "#version 330\n");
    for (gX_I32 i = 0; i < 31; i++)
        gx_test_append_text(source, sizeof(source), "#if 1\n");
    gx_test_append_text(source, sizeof(source), "int keep = 31;\n");
    for (gX_I32 i = 0; i < 31; i++)
        gx_test_append_text(source, sizeof(source), "#endif\n");
    gx_test_append_text(source, sizeof(source),
        "#if 0\nint hidden = 1;\n#else\nint sibling = 1;\n#endif\n");
    snprintf((char *)file, sizeof(file), "%s/nest31.frag", root);
    if (!gx_test_write_text_file(file, source)) errors++;
    length = 0;
    preprocessed = gX_Shader_Compiler_Preprocess(file, NULL, &length);
    if (!preprocessed) {
        gX_TraceLog(gX_LOG_INFO,
            "SHADER BOUNDS FAIL: 31 nested conditions rejected");
        errors++;
    } else {
        const char *text = (const char *)preprocessed;
        if (!strstr(text, "int keep = 31;")
            || !strstr(text, "int sibling = 1;")
            || strstr(text, "int hidden = 1;")) {
            gX_TraceLog(gX_LOG_INFO,
                "SHADER BOUNDS FAIL: valid nesting/sibling state lost");
            errors++;
        }
        gX_Shader_Compiler_FreeSource(preprocessed);
    }

    source[0] = '\0';
    gx_test_append_text(source, sizeof(source), "#version 330\n");
    for (gX_I32 i = 0; i < 32; i++)
        gx_test_append_text(source, sizeof(source), "#if 1\n");
    gx_test_append_text(source, sizeof(source), "int keep = 32;\n");
    for (gX_I32 i = 0; i < 32; i++)
        gx_test_append_text(source, sizeof(source), "#endif\n");
    snprintf((char *)file, sizeof(file), "%s/nest32.frag", root);
    if (!gx_test_write_text_file(file, source)) errors++;
    length = 0;
    preprocessed = gX_Shader_Compiler_Preprocess(file, NULL, &length);
    if (preprocessed) {
        gX_TraceLog(gX_LOG_INFO,
            "SHADER BOUNDS FAIL: 32 nested conditions accepted");
        gX_Shader_Compiler_FreeSource(preprocessed);
        errors++;
    }

    snprintf((char *)file, sizeof(file), "%s/deep.glsl", root);
    if (!gx_test_write_text_file(file, source)) errors++;
    snprintf((char *)mainPath, sizeof(mainPath), "%s/deep_root.frag", root);
    if (!gx_test_write_text_file(mainPath,
            "#version 330\n#include \"deep.glsl\"\nvoid main(){}\n")) errors++;
    length = 0;
    preprocessed = gX_Shader_Compiler_Preprocess(mainPath, NULL, &length);
    if (preprocessed) {
        gX_TraceLog(gX_LOG_INFO,
            "SHADER BOUNDS FAIL: nested include overflow masked as missing");
        gX_Shader_Compiler_FreeSource(preprocessed);
        errors++;
    }

    snprintf((char *)file, sizeof(file), "%s/localc/fractal_math.glsl", root); remove((char *)file);
    snprintf((char *)file, sizeof(file), "%s/localc/step.glsl", root); remove((char *)file);
    snprintf((char *)file, sizeof(file), "%s/nolocalc/step.glsl", root); remove((char *)file);
    snprintf((char *)file, sizeof(file), "%s/onlylocal/only.glsl", root); remove((char *)file);
    snprintf((char *)file, sizeof(file), "%s/onlylocal/step.glsl", root); remove((char *)file);
    snprintf((char *)file, sizeof(file), "%s/onlymissing/step.glsl", root); remove((char *)file);
    snprintf((char *)file, sizeof(file), "%s/cache_main.frag", root); remove((char *)file);
    rmdir((char *)dirLocal);
    rmdir((char *)dirNoLocal);
    rmdir((char *)dirOnly);
    rmdir((char *)dirMissing);
    snprintf((char *)file, sizeof(file), "%s/a/common.glsl", root); remove((char *)file);
    snprintf((char *)file, sizeof(file), "%s/b/common.glsl", root); remove((char *)file);
    snprintf((char *)file, sizeof(file), "%s/a/a.glsl", root); remove((char *)file);
    snprintf((char *)file, sizeof(file), "%s/b/b.glsl", root); remove((char *)file);
    snprintf((char *)file, sizeof(file), "%s/main.frag", root); remove((char *)file);
    snprintf((char *)file, sizeof(file), "%s/nest31.frag", root); remove((char *)file);
    snprintf((char *)file, sizeof(file), "%s/nest32.frag", root); remove((char *)file);
    snprintf((char *)file, sizeof(file), "%s/deep.glsl", root); remove((char *)file);
    snprintf((char *)file, sizeof(file), "%s/deep_root.frag", root); remove((char *)file);
    rmdir((char *)dirA);
    rmdir((char *)dirB);
    rmdir((char *)root);
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "SHADER compiler bounds tests: all passed");
    return errors;
#endif
}

//ai: GX-I249 — hot-reload dependencies follow the resolved preprocessor
//    closure for every stage, including fragment-only and long paths.
static gX_I32 gX_Tests_ShaderWatchDependencies(gX_I0)
{
#if defined(_WIN32)
    return 0;
#else
    gX_I32 errors = 0;
    gX_I8 root[160], inc[192], cond[192], longBase[192], longDir[512];
    gX_I8 file[768], longLeaf[768], frag[256], vert[256], geo[256];
    gX_I8 fragCond[256], fragShort[256], fragLong[256];
    gX_I8 longComponent[240], overlong[300], source[1024], line[128];
    snprintf((char *)root, sizeof(root), "/tmp/gx_shader_watch_%ld",
        (long)getpid());
    if (mkdir((char *)root, 0700) != 0) return 1;
    snprintf((char *)inc, sizeof(inc), "%s/inc", root);
    snprintf((char *)cond, sizeof(cond), "%s/cond", root);
    snprintf((char *)longBase, sizeof(longBase), "%s/long", root);
    if (mkdir((char *)inc, 0700) != 0 || mkdir((char *)cond, 0700) != 0
        || mkdir((char *)longBase, 0700) != 0) {
        rmdir((char *)inc);
        rmdir((char *)cond);
        rmdir((char *)longBase);
        rmdir((char *)root);
        return 1;
    }
    memset(longComponent, 'a', 230);
    longComponent[230] = '\0';
    snprintf((char *)longDir, sizeof(longDir), "%s/%s", longBase, longComponent);
    if (mkdir((char *)longDir, 0700) != 0) {
        rmdir((char *)longBase);
        rmdir((char *)root);
        return 1;
    }
    snprintf((char *)file, sizeof(file), "%s/leaf.glsl", inc);
    if (!gx_test_write_text_file(file, "float leaf = 1.0;\n")) errors++;
    snprintf((char *)file, sizeof(file), "%s/wrap.glsl", inc);
    if (!gx_test_write_text_file(file, "#include \"leaf.glsl\"\nfloat wrap = 1.0;\n"))
        errors++;
    snprintf((char *)file, sizeof(file), "%s/v.glsl", inc);
    if (!gx_test_write_text_file(file, "float vertDep = 1.0;\n")) errors++;
    snprintf((char *)file, sizeof(file), "%s/g.glsl", inc);
    if (!gx_test_write_text_file(file, "float geoDep = 1.0;\n")) errors++;
    for (gX_I32 i = 1; i <= 5; i++) {
        snprintf((char *)file, sizeof(file), "%s/d%d.glsl", inc, i);
        snprintf((char *)line, sizeof(line), "float d%d = 1.0;\n", i);
        if (!gx_test_write_text_file(file, line)) errors++;
    }
    snprintf((char *)file, sizeof(file), "%s/extra.glsl", cond);
    if (!gx_test_write_text_file(file, "float extra = 1.0;\n")) errors++;
    snprintf((char *)file, sizeof(file), "%s/leaf.glsl", longDir);
    if (!gx_test_write_text_file(file, "float longLeaf = 1.0;\n")) errors++;
    snprintf((char *)longLeaf, sizeof(longLeaf), "%s/leaf.glsl", longDir);
    snprintf((char *)frag, sizeof(frag), "%s/frag.frag", root);
    source[0] = '\0';
    gx_test_append_text(source, sizeof(source),
        "#version 330\n#include \"inc/wrap.glsl\"\n");
    for (gX_I32 i = 1; i <= 5; i++) {
        snprintf((char *)line, sizeof(line), "#include \"inc/d%d.glsl\"\n", i);
        gx_test_append_text(source, sizeof(source), line);
    }
    gx_test_append_text(source, sizeof(source), "void main(){}\n");
    if (!gx_test_write_text_file(frag, source)) errors++;
    snprintf((char *)vert, sizeof(vert), "%s/stage.vert", root);
    if (!gx_test_write_text_file(vert,
            "#version 330\n#include \"inc/v.glsl\"\nvoid main(){}\n")) errors++;
    snprintf((char *)geo, sizeof(geo), "%s/stage.geom", root);
    if (!gx_test_write_text_file(geo,
            "#version 330\n#include \"inc/g.glsl\"\nvoid main(){}\n")) errors++;
    snprintf((char *)fragCond, sizeof(fragCond), "%s/cond.frag", root);
    if (!gx_test_write_text_file(fragCond,
            "#version 330\n#if GX_WATCH_EXTRA\n"
            "#include \"cond/extra.glsl\"\n#endif\nvoid main(){}\n")) errors++;
    snprintf((char *)fragShort, sizeof(fragShort), "%s/short.frag", root);
    if (!gx_test_write_text_file(fragShort,
            "#version 330\n#include \"inc/d1.glsl\"\nvoid main(){}\n")) errors++;
    snprintf((char *)fragLong, sizeof(fragLong), "%s/long.frag", root);
    snprintf((char *)source, sizeof(source),
        "#version 330\n#include \"long/%s/leaf.glsl\"\nvoid main(){}\n",
        longComponent);
    if (!gx_test_write_text_file(fragLong, source)) errors++;

    gX_Shader shader = {0};
    shader.id = 460001;
    gX_Shader_Compiler_Watch_Ex(shader, NULL, frag, NULL, NULL, NULL);
    if (gX_Shader_Compiler_GetDependencyCount(shader) != 7) {
        gX_TraceLog(gX_LOG_INFO,
            "SHADER WATCH FAIL: fragment closure count=%d want 7",
            gX_Shader_Compiler_GetDependencyCount(shader));
        errors++;
    }
    gX_Shader_Compiler_Unwatch(shader);
    if (gX_Shader_Compiler_GetDependencyCount(shader) != 0) errors++;

    gX_Shader_Compiler_Watch_Ex(shader, vert, NULL, geo, NULL, NULL);
    if (gX_Shader_Compiler_GetDependencyCount(shader) != 2) {
        gX_TraceLog(gX_LOG_INFO,
            "SHADER WATCH FAIL: independent stages count=%d want 2",
            gX_Shader_Compiler_GetDependencyCount(shader));
        errors++;
    }
    gX_Shader_Compiler_Unwatch(shader);

    gX_Shader_Compiler_Watch_Ex(shader, NULL, fragLong, NULL, NULL, NULL);
    if (gX_Shader_Compiler_GetDependencyCount(shader) != 1) {
        gX_TraceLog(gX_LOG_INFO,
            "SHADER WATCH FAIL: long resolved include count=%d want 1",
            gX_Shader_Compiler_GetDependencyCount(shader));
        errors++;
    }
    gX_Shader_Compiler_Unwatch(shader);

    gX_Shader_Compiler_Watch_Ex(shader, NULL, fragCond, NULL, NULL, NULL);
    if (gX_Shader_Compiler_GetDependencyCount(shader) != 0) errors++;
    gX_Shader_Compiler_SetDefines(shader, "#define GX_WATCH_EXTRA 1\n");
    if (gX_Shader_Compiler_GetDependencyCount(shader) != 1) errors++;
    gX_Shader_Compiler_SetDefines(shader, "#define GX_WATCH_EXTRA 0\n");
    if (gX_Shader_Compiler_GetDependencyCount(shader) != 0) errors++;
    gX_Shader_Compiler_Unwatch(shader);

    gX_Shader_Compiler_Watch_Ex(shader, NULL, fragShort, NULL, NULL, NULL);
    if (gX_Shader_Compiler_GetDependencyCount(shader) != 1) errors++;
    gx_test_write_text_file(fragShort,
        "#version 330\n#include \"inc/d1.glsl\"\n"
        "#include \"inc/d2.glsl\"\nvoid main(){}\n");
    gX_Shader_Compiler_Watch_Ex(shader, NULL, fragShort, NULL, NULL, NULL);
    if (gX_Shader_Compiler_GetDependencyCount(shader) != 2) errors++;
    gX_Shader_Compiler_Unwatch(shader);

    memset(overlong, 'a', sizeof(overlong) - 1);
    overlong[sizeof(overlong) - 1] = '\0';
    gX_Shader other = {0};
    other.id = 460002;
    gX_Shader_Compiler_Watch_Ex(other, overlong, NULL, NULL, NULL, NULL);
    if (gX_Shader_Compiler_GetDependencyCount(other) != 0) errors++;

    snprintf((char *)file, sizeof(file), "%s/leaf.glsl", inc); remove((char *)file);
    snprintf((char *)file, sizeof(file), "%s/wrap.glsl", inc); remove((char *)file);
    snprintf((char *)file, sizeof(file), "%s/v.glsl", inc); remove((char *)file);
    snprintf((char *)file, sizeof(file), "%s/g.glsl", inc); remove((char *)file);
    for (gX_I32 i = 1; i <= 5; i++) {
        snprintf((char *)file, sizeof(file), "%s/d%d.glsl", inc, i);
        remove((char *)file);
    }
    snprintf((char *)file, sizeof(file), "%s/extra.glsl", cond); remove((char *)file);
    remove((char *)longLeaf);
    remove((char *)frag);
    remove((char *)vert);
    remove((char *)geo);
    remove((char *)fragCond);
    remove((char *)fragShort);
    remove((char *)fragLong);
    rmdir((char *)cond);
    rmdir((char *)inc);
    rmdir((char *)longDir);
    rmdir((char *)longBase);
    rmdir((char *)root);
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO,
            "SHADER watch dependency tests: all passed");
    return errors;
#endif
}

//ai: GX-I177 — recursive asset scans must skip symlinked directories; a
//    guest root containing loop -> parent must not recurse forever.
static gX_I32 gX_Tests_DirectoryLoopGuard(gX_I0) {
#if defined(_WIN32)
    return 0;
#else
    gX_I32 errors = 0;
    gX_I8 root[256];
    gX_I8 model[320];
    gX_I8 file[384];
    gX_I8 link[384];
    snprintf(root, sizeof(root), "/tmp/gx_dir_loop_%ld", (long)getpid());
    rmdir(root);
    if (mkdir(root, 0700) != 0) return 1;
    snprintf(model, sizeof(model), "%s/model", root);
    if (mkdir(model, 0700) != 0) { rmdir(root); return 1; }
    snprintf(file, sizeof(file), "%s/real.glb", model);
    FILE *fp = fopen(file, "wb");
    if (!fp) { rmdir(model); rmdir(root); return 1; }
    fputs("x", fp);
    fclose(fp);
    snprintf(link, sizeof(link), "%s/loop", model);
    if (symlink(root, link) != 0) {
        unlink(file); rmdir(model); rmdir(root); return 1;
    }
    gX_I32 count = gX_File_Directory_CountRecursive(model, "FILES*.glb");
    if (count != 1) {
        gX_TraceLog(gX_LOG_INFO,
            "DIRECTORY loop guard count=%d want 1", count);
        errors++;
    }
    unlink(link);
    unlink(file);
    rmdir(model);
    rmdir(root);
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "directory symlink loop guard: all passed");
    return errors;
#endif
}

//ai: tangent generation must follow indexed triangles and reject partial
//    non-indexed vertex counts; the old loop read i+1/i+2 past a 4-vertex
//    indexed quad (GX-I024 M11F-04).
static gX_I32 gX_Tests_MeshTangents(gX_I0) {
    gX_I32 errors = 0;
    {
        gX_Mesh mesh = {0};
        gX_F32 vertices[12] = { 0,0,0, 1,0,0, 1,1,0, 0,1,0 };
        gX_F32 texcoords[8] = { 0,0, 1,0, 1,1, 0,1 };
        gX_F32 normals[12] = { 0,0,1, 0,0,1, 0,0,1, 0,0,1 };
        unsigned short indices[6] = { 0, 1, 2, 0, 2, 3 };
        mesh.vertexCount = 4;
        mesh.triangleCount = 2;
        mesh.vertices = vertices;
        mesh.texcoords = texcoords;
        mesh.normals = normals;
        mesh.indices = indices;
        gX_Mesh_GenTangents(&mesh);
        if (!mesh.tangents) errors++;
        free(mesh.tangents);
    }
    {
        gX_Mesh mesh = {0};
        gX_F32 vertices[9] = { 0,0,0, 1,0,0, 0,1,0 };
        gX_F32 texcoords[6] = { 0,0, 1,0, 0,1 };
        gX_F32 normals[9] = { 0,0,1, 0,0,1, 0,0,1 };
        mesh.vertexCount = 3;
        mesh.triangleCount = 1;
        mesh.vertices = vertices;
        mesh.texcoords = texcoords;
        mesh.normals = normals;
        gX_Mesh_GenTangents(&mesh);
        if (!mesh.tangents) errors++;
        free(mesh.tangents);
    }
    {
        gX_Mesh mesh = {0};
        gX_F32 vertices[12] = { 0,0,0, 1,0,0, 0,1,0, 1,1,0 };
        gX_F32 texcoords[8] = { 0,0, 1,0, 0,1, 1,1 };
        gX_F32 normals[12] = { 0,0,1, 0,0,1, 0,0,1, 0,0,1 };
        mesh.vertexCount = 4;
        mesh.triangleCount = 1;
        mesh.vertices = vertices;
        mesh.texcoords = texcoords;
        mesh.normals = normals;
        gX_Mesh_GenTangents(&mesh);
        if (mesh.tangents) {
            errors++;
            free(mesh.tangents);
        }
    }
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "MESH tangent boundary tests: all passed");
    return errors;
}

//opencode: gameCSS cascade tests (audit finding 8) — the key must compare
//   origin, importance, specificity, and source order lexicographically.
//   The old weighted key (origin*64 + important*2 + specificity*3) let one
//   specificity point outweigh !important and let a default-origin ID rule
//   beat a later-origin rule.
static gX_I32 gX_Tests_CSS_Cascade(gX_I0) {
    gX_I32 errors = 0;
    gX_CSS_Decl da = {0}, db = {0};
    gX_CSS_Rule ra = {0}, rb = {0};

    // 1. origin dominates importance + specificity
    ra.origin = 0; ra.selector.specificity = 100; da.important = true;
    rb.origin = 1; rb.selector.specificity = 0;   db.important = false;
    if (!gX_GUI_CSS_KeyLess(&da, &ra, &db, &rb)) {
        gX_TraceLog(gX_LOG_INFO, "CSS CASCADE 1 FAIL: later origin must win over default-origin ID + !important");
        errors++;
    }
    if (gX_GUI_CSS_KeyLess(&db, &rb, &da, &ra)) {
        gX_TraceLog(gX_LOG_INFO, "CSS CASCADE 1b FAIL: origin not antisymmetric");
        errors++;
    }

    // 2. !important beats specificity within the same origin
    ra.origin = 1; ra.selector.specificity = 10; da.important = false;
    rb.origin = 1; rb.selector.specificity = 0;  db.important = true;
    if (!gX_GUI_CSS_KeyLess(&da, &ra, &db, &rb)) {
        gX_TraceLog(gX_LOG_INFO, "CSS CASCADE 2 FAIL: !important must beat higher specificity");
        errors++;
    }

    // 3. specificity beats source order within the same origin + importance
    //   (higher specificity wins → sorts LATER, so KeyLess is false for it)
    ra.origin = 1; ra.selector.specificity = 100; da.important = false; ra.order = 99;
    rb.origin = 1; rb.selector.specificity = 10;  db.important = false; rb.order = 0;
    if (gX_GUI_CSS_KeyLess(&da, &ra, &db, &rb)) {
        gX_TraceLog(gX_LOG_INFO, "CSS CASCADE 3 FAIL: higher specificity must win over earlier source order");
        errors++;
    }
    if (!gX_GUI_CSS_KeyLess(&db, &rb, &da, &ra)) {
        gX_TraceLog(gX_LOG_INFO, "CSS CASCADE 3b FAIL: lower specificity must sort first");
        errors++;
    }

    // 4. source order breaks ties
    ra.origin = 1; ra.selector.specificity = 10; da.important = false; ra.order = 5;
    rb.origin = 1; rb.selector.specificity = 10; db.important = false; rb.order = 6;
    if (!gX_GUI_CSS_KeyLess(&da, &ra, &db, &rb)) {
        gX_TraceLog(gX_LOG_INFO, "CSS CASCADE 4 FAIL: lower source order must sort first");
        errors++;
    }
    if (gX_GUI_CSS_KeyLess(&db, &rb, &da, &ra)) {
        gX_TraceLog(gX_LOG_INFO, "CSS CASCADE 4b FAIL: higher source order must not sort first");
        errors++;
    }

    // 5. equal keys — not less in either direction (stable sort keeps order)
    ra.order = 3; rb.order = 3;
    if (gX_GUI_CSS_KeyLess(&da, &ra, &db, &rb) || gX_GUI_CSS_KeyLess(&db, &rb, &da, &ra)) {
        gX_TraceLog(gX_LOG_INFO, "CSS CASCADE 5 FAIL: equal keys must compare not-less both ways");
        errors++;
    }

    if (errors == 0) gX_TraceLog(gX_LOG_INFO, "CSS CASCADE tests: all passed");
    return errors;
}

//opencode: gameCSS candidate collection must not silently truncate. Two
//   sheets × 64 universal rules = 128 matching declarations (> the old fixed
//   64-candidate cap). The winner by cascade order is the LAST rule of the
//   second sheet; the truncated collection dropped it and applied the first
//   sheet's last rule instead.
static gX_I32 gX_Tests_CSS_Overflow(gX_I0) {
    gX_I32 errors = 0;
    gX_I8 pathABuf[160];
    gX_I8 pathBBuf[160];
    gX_Tests_TempPath("css_overflow_a.css", pathABuf, sizeof(pathABuf));
    gX_Tests_TempPath("css_overflow_b.css", pathBBuf, sizeof(pathBBuf));
    const gX_I8 *pathA = pathABuf;
    const gX_I8 *pathB = pathBBuf;
    FILE *f;
    gX_I32 sheetA, sheetB;

    f = fopen(pathA, "wb");
    if (!f) { gX_TraceLog(gX_LOG_INFO, "CSS OVERFLOW: cannot write %s", pathA); return 1; }
    for (gX_I32 i = 0; i < 64; i++)
        fprintf(f, "* { background-color: rgb(%d, 0, 0); }\n", i);
    fclose(f);

    f = fopen(pathB, "wb");
    if (!f) { gX_TraceLog(gX_LOG_INFO, "CSS OVERFLOW: cannot write %s", pathB); return 1; }
    for (gX_I32 i = 0; i < 64; i++)
        fprintf(f, "* { background-color: rgb(0, %d, 0); }\n", i);
    fclose(f);

    sheetA = gX_GUI_CSS_LoadSheet(pathA);
    sheetB = gX_GUI_CSS_LoadSheet(pathB);
    if (sheetA < 0 || sheetB < 0) {
        gX_TraceLog(gX_LOG_INFO, "CSS OVERFLOW: sheet load failed (A=%d B=%d)", sheetA, sheetB);
        errors++;
        remove(pathA);
        remove(pathB);
        return errors;
    }

    gX_GUI_Element element;
    memset(&element, 0, sizeof(element));
    gX_Heap_Meta meta;
    memset(&meta, 0, sizeof(meta));
    meta.USED = true;
    gX_Heap heap;
    memset(&heap, 0, sizeof(heap));
    heap.data = &element;
    heap.meta = &meta;
    heap.amount = 1;

    gX_GUI_Canvas canvas;
    memset(&canvas, 0, sizeof(canvas));
    canvas.elements = heap;
    canvas.cssSheetCount = 2;
    canvas.cssSheets[0] = sheetA;
    canvas.cssSheets[1] = sheetB;

    gX_GUI_CSS_ResolveCanvas(&canvas);

    //opencode: winner = sheet B rule 63 (green 63); a truncated collection
    //   would have applied sheet A rule 63 (red 63)
    if (element.color.r != 0 || element.color.g != 63 || element.color.b != 0) {
        gX_TraceLog(gX_LOG_INFO, "CSS OVERFLOW FAIL: got (%d,%d,%d) want (0,63,0)",
            (gX_I32)element.color.r, (gX_I32)element.color.g, (gX_I32)element.color.b);
        errors++;
    }

    remove(pathA);
    remove(pathB);
    if (errors == 0) gX_TraceLog(gX_LOG_INFO, "CSS OVERFLOW tests: all passed");
    return errors;
}

//opencode: canvas composite transform round-trip (audit finding 7) — the
//   inverse hit-test transform must undo the forward composite transform
//   (offset + canvasScale + canvasAngle around the unscaled dst center, the
//   exact mapping gX_Texture_Draw applies when the canvas buffer is drawn).
static gX_F32 gX_Test_F32_Delta(gX_F32 a, gX_F32 b) {
    gX_F32 d = a - b;
    return (d < 0.0f) ? -d : d;
}

//[ai: idea=GX-I313] raylib-native 2D draws read RLGL matrices while the engine
//   sets the RHI stack; the backend sync must copy the logical projection even
//   when the docked window is wider than the logical screen.
static gX_I32 gX_Tests_Drawing_BackendMatrixSync(gX_I0)
{
    gX_I32 errors = 0;
    gX_Matrix savedRhiProjection = gX_RHI_Matrix_GetProjection();
    gX_Matrix savedRhiModelview = gX_RHI_Matrix_GetModelview();
    gX_Matrix savedGlProjection = gX_GL_Matrix_GetProjection();
    gX_Matrix savedGlModelview = gX_GL_Matrix_GetModelView();
    gX_U32 savedScreenWidth = maindata.screenWidth;
    gX_U32 savedScreenHeight = maindata.screenHeight;
    gX_U32 savedWindowWidth = maindata.windowWidth;
    gX_U32 savedWindowHeight = maindata.windowHeight;

    maindata.screenWidth = 1024;
    maindata.screenHeight = 768;
    maindata.windowWidth = 1365;
    maindata.windowHeight = 768;
    gX_RHI_Matrix_Mode(GX_RHI_MATRIX_PROJECTION);
    gX_RHI_Matrix_LoadIdentity();
    gX_RHI_Matrix_Ortho(0, (gX_F64)maindata.screenWidth,
        (gX_F64)maindata.screenHeight, 0, 0.0, 1.0);
    gX_RHI_Matrix_Mode(GX_RHI_MATRIX_MODELVIEW);
    gX_RHI_Matrix_LoadIdentity();
    gX_RHI_Matrix_Translate(12.0f, -7.0f, 0.0f);
    gX_Drawing_SyncBackendMatrices();

    gX_Matrix glProjection = gX_GL_Matrix_GetProjection();
    gX_Matrix glModelview = gX_GL_Matrix_GetModelView();
    gX_Matrix rhiProjection = gX_RHI_Matrix_GetProjection();
    gX_Matrix rhiModelview = gX_RHI_Matrix_GetModelview();
    gX_Matrix expectedProjection = gX_Matrix_Ortho(0.0f, 1024.0f, 768.0f, 0.0f, 0.0f, 1.0f);
    if (memcmp(&glProjection, &rhiProjection, sizeof(gX_Matrix)) != 0
        || memcmp(&glModelview, &rhiModelview, sizeof(gX_Matrix)) != 0) {
        gX_TraceLog(gX_LOG_INFO,
            "DRAWING MATRIX SYNC FAIL: RLGL projection/modelview not copied from RHI");
        errors++;
    }
    if (fabsf(glProjection.m0 - expectedProjection.m0) > 1e-6f) {
        gX_TraceLog(gX_LOG_INFO,
            "DRAWING MATRIX SYNC FAIL: projection used window width (m0=%.8f want %.8f)",
            glProjection.m0, expectedProjection.m0);
        errors++;
    }

    gX_RHI_Matrix_Mode(GX_RHI_MATRIX_PROJECTION);
    gX_RHI_Matrix_SetProjection(savedRhiProjection);
    gX_RHI_Matrix_Mode(GX_RHI_MATRIX_MODELVIEW);
    gX_RHI_Matrix_SetModelview(savedRhiModelview);
    gX_GL_Matrix_SetProjection(savedGlProjection);
    gX_GL_Matrix_SetModelView(savedGlModelview);
    maindata.screenWidth = savedScreenWidth;
    maindata.screenHeight = savedScreenHeight;
    maindata.windowWidth = savedWindowWidth;
    maindata.windowHeight = savedWindowHeight;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "DRAWING BACKEND MATRIX SYNC tests: all passed");
    return errors;
}

static gX_I32 gX_Tests_CanvasTransform(gX_I0) {
    gX_I32 errors = 0;
    gX_GUI_Canvas canvas;
    memset(&canvas, 0, sizeof(canvas));
    canvas.canvasBox = (gX_Rectangle){0, 0, 800, 600};
    canvas.buffer.width = 800;
    canvas.buffer.height = 600;
    canvas.buffer.loadingState.loaded = true;
    canvas.canvasOffset = (gX_F32v2){30.0f, -20.0f};
    canvas.canvasScale = (gX_F32v2){0.92f, 0.92f};
    canvas.canvasAngle = 12.0f;

    //opencode: forward composite (mirrors raylib_Texture_Draw: scale then
    //   rotate around the unscaled dst center)
    gX_F32 dstW = canvas.canvasBox.width, dstH = canvas.canvasBox.height;
    gX_F32 dstX = canvas.canvasBox.x + canvas.canvasOffset.x;
    gX_F32 dstY = canvas.canvasBox.y + canvas.canvasOffset.y;
    gX_F32 cx = dstX + dstW * 0.5f, cy = dstY + dstH * 0.5f;
    gX_F32 rad = canvas.canvasAngle * (gX_F32)gX_DEG2RAD;
    gX_F32 cosR = cosf(rad), sinR = sinf(rad);

    gX_F32v2 p = {140.0f, 220.0f};   // buffer-space point (inside an element)
    gX_F32 px = dstX + p.x * (dstW / (gX_F32)canvas.buffer.width);
    gX_F32 py = dstY + p.y * (dstH / (gX_F32)canvas.buffer.height);
    gX_F32 rx = (px - cx) * canvas.canvasScale.x;
    gX_F32 ry = (py - cy) * canvas.canvasScale.y;
    gX_F32v2 screen = { cx + rx * cosR - ry * sinR, cy + rx * sinR + ry * cosR };

    gX_F32v2 back = {0, 0};
    if (!gX_GUI_Canvas_ToBufferPoint(&canvas, screen, &back)) {
        gX_TraceLog(gX_LOG_INFO, "CANVAS TF 1 FAIL: inverse transform rejected");
        errors++;
    } else if (gX_Test_F32_Delta(back.x, p.x) > 0.5f || gX_Test_F32_Delta(back.y, p.y) > 0.5f) {
        gX_TraceLog(gX_LOG_INFO, "CANVAS TF 1 FAIL: round trip (%.1f,%.1f) -> (%.1f,%.1f)",
            p.x, p.y, back.x, back.y);
        errors++;
    }

    //opencode: identity transform (scale 1, no offset/angle) is exact
    canvas.canvasOffset = (gX_F32v2){0, 0};
    canvas.canvasScale = (gX_F32v2){1, 1};
    canvas.canvasAngle = 0.0f;
    p = (gX_F32v2){350.0f, 120.0f};
    if (!gX_GUI_Canvas_ToBufferPoint(&canvas, p, &back) ||
        gX_Test_F32_Delta(back.x, p.x) > 0.01f || gX_Test_F32_Delta(back.y, p.y) > 0.01f) {
        gX_TraceLog(gX_LOG_INFO, "CANVAS TF 2 FAIL: identity round trip (%.1f,%.1f) -> (%.1f,%.1f)",
            p.x, p.y, back.x, back.y);
        errors++;
    }

    //opencode: no buffer (direct screen-space draw) → no transform, reject
    canvas.buffer.loadingState.loaded = false;
    if (gX_GUI_Canvas_ToBufferPoint(&canvas, p, &back)) {
        gX_TraceLog(gX_LOG_INFO, "CANVAS TF 3 FAIL: no-buffer canvas must reject");
        errors++;
    }

    //opencode: degenerate scale → reject (collapsed canvas)
    canvas.buffer.loadingState.loaded = true;
    canvas.canvasScale = (gX_F32v2){0.0f, 0.0f};
    if (gX_GUI_Canvas_ToBufferPoint(&canvas, p, &back)) {
        gX_TraceLog(gX_LOG_INFO, "CANVAS TF 4 FAIL: zero-scale canvas must reject");
        errors++;
    }

    if (errors == 0) gX_TraceLog(gX_LOG_INFO, "CANVAS TRANSFORM tests: all passed");
    return errors;
}

//opencode: theme hot reload restores C defaults and validates shipped presets.
static gX_I32 gX_Tests_StyleReload(gX_I0) {
    gX_I32 errors = 0;
    gX_I8 pathBuf[160];
    gX_Tests_TempPath("theme_test.json", pathBuf, sizeof(pathBuf));
    const gX_I8 *path = pathBuf;
    FILE *f = fopen(path, "wb");
    if (!f) { gX_TraceLog(gX_LOG_INFO, "STYLE RELOAD: cannot write %s", path); return 1; }
    fputs("{\"core\":{\"panelBg\":[255,0,0,255]}}", f);
    fclose(f);

    gX_GUI_Style_SetThemePath(path);
    gX_GUI_Style_LoadDefault();
    if (gui.style.panelBg.r != 255 || gui.style.panelBg.g != 0 || gui.style.panelBg.b != 0) {
        gX_TraceLog(gX_LOG_INFO, "STYLE RELOAD 1 FAIL: theme key not applied (%d,%d,%d)",
            (gX_I32)gui.style.panelBg.r, (gX_I32)gui.style.panelBg.g, (gX_I32)gui.style.panelBg.b);
        errors++;
    }

    //opencode: rewrite the theme WITHOUT panelBg — reload must fall back to
    //   the C default {63,63,127,255}, not retain the stale red
    f = fopen(path, "wb");
    if (!f) { gX_TraceLog(gX_LOG_INFO, "STYLE RELOAD: cannot rewrite %s", path); return 1; }
    fputs("{\"core\":{\"textColor\":[10,20,30,255]}}", f);
    fclose(f);
    gX_GUI_Style_LoadDefault();
    if (gui.style.panelBg.r != 63 || gui.style.panelBg.g != 63 || gui.style.panelBg.b != 127) {
        gX_TraceLog(gX_LOG_INFO, "STYLE RELOAD 2 FAIL: removed key retained stale value (%d,%d,%d)",
            (gX_I32)gui.style.panelBg.r, (gX_I32)gui.style.panelBg.g, (gX_I32)gui.style.panelBg.b);
        errors++;
    }

    //opencode: a11y tokens fall back too — no a11y key in either theme, so
    //   the C default typeLineHeight (1.0) must be in effect
    if (gui.style.a11y.typeLineHeight != 1.0f || gui.style.a11y.motionReduced != false) {
        gX_TraceLog(gX_LOG_INFO, "STYLE RELOAD 3 FAIL: a11y C defaults not restored");
        errors++;
    }

    remove(path);
    gX_GUI_Style_SetThemePath("resources/style/theme_high_contrast.json");
    if (gX_GUI_Style_LoadDefault() != 0
        || gui.style.panelBg.r != 0 || gui.style.panelBg.g != 0
        || gui.style.panelBg.b != 0 || gui.style.focusRing.r != 255
        || gui.style.focusRing.g != 235 || gui.style.focusRing.b != 0) {
        gX_TraceLog(gX_LOG_INFO, "STYLE PRESET 1 FAIL: high-contrast palette not loaded");
        errors++;
    }
    gX_GUI_Style_SetThemePath("resources/style/theme_color_vision.json");
    if (gX_GUI_Style_LoadDefault() != 0
        || gui.style.shared.hpGreen.b <= gui.style.shared.hpGreen.r
        || gui.style.shared.alertRed.r <= gui.style.shared.alertRed.b
        || gui.style.shared.hpGreen.b == gui.style.shared.alertRed.r) {
        gX_TraceLog(gX_LOG_INFO, "STYLE PRESET 2 FAIL: color-vision palette not loaded");
        errors++;
    }
    gX_GUI_Style_SetThemePath(GX_GUI_STYLE_DEFAULT_PATH);
    if (gX_GUI_Style_LoadDefault() != 0) {
        gX_TraceLog(gX_LOG_INFO, "STYLE PRESET 3 FAIL: default palette did not reload");
        errors++;
    }
    if (errors == 0) gX_TraceLog(gX_LOG_INFO, "STYLE RELOAD tests: all passed");
    return errors;
}

//opencode: theme save/reload fixed point — the serialized token set must
//   round-trip byte-identically through the save path, and a load must
//   overwrite in-memory mutations with the saved values.
static gX_I32 gX_Tests_StyleRoundTrip(gX_I0)
{
    gX_I32 errors = 0;
    gX_I8 pathABuf[160];
    gX_I8 pathBBuf[160];
    gX_Tests_TempPath("style_roundtrip_a.json", pathABuf, sizeof(pathABuf));
    gX_Tests_TempPath("style_roundtrip_b.json", pathBBuf, sizeof(pathBBuf));
    const gX_I8 *pathA = pathABuf;
    const gX_I8 *pathB = pathBBuf;

    gX_GUI_Style_SetThemePath(GX_GUI_STYLE_DEFAULT_PATH);
    if (gX_GUI_Style_LoadDefault() != 0 || gX_GUI_Style_TokenCount() <= 0) {
        gX_TraceLog(gX_LOG_INFO, "STYLE ROUNDTRIP FAIL: default theme not loaded");
        return 1;
    }
    if (gX_GUI_Style_Save(pathA) != 0) {
        gX_TraceLog(gX_LOG_INFO, "STYLE ROUNDTRIP FAIL: save '%s'", pathA);
        return 1;
    }

    //opencode: mutate a known token, then reload the saved file and require
    //   the saved value back (a load that is a silent no-op must fail).
    gX_Color expected = gui.style.panelBg;
    gui.style.panelBg = (gX_Color){255, 0, 0, 255};
    gX_GUI_Style_SetThemePath(pathA);
    if (gX_GUI_Style_LoadDefault() != 0) {
        gX_TraceLog(gX_LOG_INFO, "STYLE ROUNDTRIP FAIL: saved theme did not load");
        errors++;
    } else if (gui.style.panelBg.r != expected.r || gui.style.panelBg.g != expected.g
        || gui.style.panelBg.b != expected.b || gui.style.panelBg.a != expected.a) {
        gX_TraceLog(gX_LOG_INFO, "STYLE ROUNDTRIP FAIL: panelBg (%d,%d,%d,%d) != (%d,%d,%d,%d)",
            (gX_I32)gui.style.panelBg.r, (gX_I32)gui.style.panelBg.g,
            (gX_I32)gui.style.panelBg.b, (gX_I32)gui.style.panelBg.a,
            (gX_I32)expected.r, (gX_I32)expected.g, (gX_I32)expected.b, (gX_I32)expected.a);
        errors++;
    }
    if (gX_GUI_Style_Save(pathB) != 0) {
        gX_TraceLog(gX_LOG_INFO, "STYLE ROUNDTRIP FAIL: second save");
        errors++;
    }

    //opencode: byte-identical fixed point — load->save must not drift.
    FILE *fileA = fopen(pathA, "rb");
    FILE *fileB = fopen(pathB, "rb");
    if (!fileA || !fileB) {
        gX_TraceLog(gX_LOG_INFO, "STYLE ROUNDTRIP FAIL: compare open");
        errors++;
    } else {
        fseek(fileA, 0, SEEK_END); long sizeA = ftell(fileA); fseek(fileA, 0, SEEK_SET);
        fseek(fileB, 0, SEEK_END); long sizeB = ftell(fileB); fseek(fileB, 0, SEEK_SET);
        if (sizeA <= 0 || sizeA != sizeB) {
            gX_TraceLog(gX_LOG_INFO, "STYLE ROUNDTRIP FAIL: size %ld != %ld", sizeA, sizeB);
            errors++;
        } else {
            gX_I8 *bytesA = (gX_I8*)malloc((size_t)sizeA);
            gX_I8 *bytesB = (gX_I8*)malloc((size_t)sizeA);
            if (!bytesA || !bytesB
                || fread(bytesA, 1, (size_t)sizeA, fileA) != (size_t)sizeA
                || fread(bytesB, 1, (size_t)sizeA, fileB) != (size_t)sizeA
                || memcmp(bytesA, bytesB, (size_t)sizeA) != 0) {
                gX_TraceLog(gX_LOG_INFO, "STYLE ROUNDTRIP FAIL: save/load is not a fixed point");
                errors++;
            }
            free(bytesA);
            free(bytesB);
        }
    }
    if (fileA) fclose(fileA);
    if (fileB) fclose(fileB);
    remove(pathA);
    remove(pathB);

    gX_GUI_Style_SetThemePath(GX_GUI_STYLE_DEFAULT_PATH);
    if (gX_GUI_Style_LoadDefault() != 0) {
        gX_TraceLog(gX_LOG_INFO, "STYLE ROUNDTRIP FAIL: default theme did not restore");
        errors++;
    }
    if (errors == 0) gX_TraceLog(gX_LOG_INFO, "STYLE ROUNDTRIP tests: all passed");
    return errors;
}

//[ai: idea=GX-I294, reason="failed reload must keep edited token, CSS, baseline and dirty state"]
static gX_I1 gX_Tests_WriteFile(const gX_I8 *path, const gX_I8 *text) {
    FILE *f = fopen((const char *)path, "wb");
    if (!f) return false;
    gX_I1 ok = fputs((const char *)text, f) >= 0;
    if (fclose(f) != 0) ok = false;
    return ok;
}

static gX_Color gX_Tests_ThemeButtonBaseColor(gX_I0) {
    gX_GUI_Element element;
    memset(&element, 0, sizeof(element));
    strcpy((char *)element.cssClass, "btn");
    gX_Heap_Meta meta;
    memset(&meta, 0, sizeof(meta));
    meta.USED = true;
    gX_Heap heap;
    memset(&heap, 0, sizeof(heap));
    heap.data = &element;
    heap.meta = &meta;
    heap.amount = 1;
    heap.blockSize = (gX_U32)sizeof(element);
    gX_GUI_Canvas canvas;
    memset(&canvas, 0, sizeof(canvas));
    canvas.elements = heap;
    canvas.cssSheetCount = 1;
    canvas.cssSheets[0] = gX_GUI_CSS_MAX_SHEETS;
    gX_GUI_CSS_ResolveCanvas(&canvas);
    return element.color;
}

static gX_I1 gX_Tests_ColorEquals(gX_Color a, gX_Color b) {
    return a.r == b.r && a.g == b.g && a.b == b.b && a.a == b.a;
}

static gX_I32 gX_Tests_GUIReloadIsolation(gX_I0) {
    gX_I32 errors = 0;
    gX_I8 validBuf[160], sparseBuf[160], malformedBuf[160], missingBuf[160];
    gX_Tests_TempPath("theme_reload_valid.json", validBuf, sizeof(validBuf));
    gX_Tests_TempPath("theme_reload_sparse.json", sparseBuf, sizeof(sparseBuf));
    gX_Tests_TempPath("theme_reload_malformed.json", malformedBuf, sizeof(malformedBuf));
    gX_Tests_TempPath("theme_reload_missing.json", missingBuf, sizeof(missingBuf));
    const gX_I8 *validPath = validBuf;
    const gX_I8 *sparsePath = sparseBuf;
    const gX_I8 *malformedPath = malformedBuf;
    const gX_I8 *missingPath = missingBuf;
    remove((char *)validPath);
    remove((char *)sparsePath);
    remove((char *)malformedPath);
    remove((char *)missingPath);
    const gX_I8 *validText = (const gX_I8 *)"{\"core\":{\"buttonBase\":[10,20,30,255],\"textColor\":[9,8,7,255]}}";
    const gX_I8 *sparseText = (const gX_I8 *)"{\"core\":{\"buttonBase\":[8,9,10,255]}}";
    const gX_I8 *malformedText = (const gX_I8 *)"{\"core\":{\"buttonBase\":[";
    const gX_I8 *editEnvSaved = getenv("GX_THEME_EDIT");
    gX_I8 editEnvCopy[128] = { 0 };
    gX_I1 hadEditEnv = editEnvSaved != NULL;
    if (hadEditEnv) strncpy((char *)editEnvCopy, (const char *)editEnvSaved, sizeof(editEnvCopy) - 1);
    const gX_I8 *themeEnvSaved = getenv("GX_GUI_THEME");
    gX_I8 themeEnvCopy[128] = { 0 };
    gX_I1 hadThemeEnv = themeEnvSaved != NULL;
    if (hadThemeEnv) strncpy((char *)themeEnvCopy, (const char *)themeEnvSaved, sizeof(themeEnvCopy) - 1);
    unsetenv("GX_GUI_THEME");
    if (!gX_Tests_WriteFile(validPath, validText)
        || !gX_Tests_WriteFile(sparsePath, sparseText)
        || !gX_Tests_WriteFile(malformedPath, malformedText)) {
        gX_TraceLog(gX_LOG_INFO, "RELOAD ISOLATION FAIL: cannot write fixtures");
        return 1;
    }
    gX_GUI_Style_SetThemePath(GX_GUI_STYLE_DEFAULT_PATH);
    if (gX_GUI_Style_LoadDefault() != 0) {
        gX_TraceLog(gX_LOG_INFO, "RELOAD ISOLATION FAIL: default theme load");
        errors++;
    }
    gX_GUI_Style_SetThemePath(validPath);
    if (gX_GUI_Style_LoadDefault() != 0) {
        gX_TraceLog(gX_LOG_INFO, "RELOAD ISOLATION FAIL: valid theme load");
        errors++;
    }
    setenv("GX_THEME_EDIT", "core.buttonBase=210,120,80,255", 1);
    gX_Tools_Theme_Open(validPath);
    if (hadEditEnv) setenv("GX_THEME_EDIT", (const char *)editEnvCopy, 1);
    else unsetenv("GX_THEME_EDIT");
    gX_Color editedColor = { 210, 120, 80, 255 };
    gX_Color baselineColor = { 10, 20, 30, 255 };
    gX_Color sparseColor = { 8, 9, 10, 255 };
    if (!gX_Tests_ColorEquals(gui.style.buttonBase, editedColor)
        || gX_Tools_Theme_TestDirty() != 1) {
        gX_TraceLog(gX_LOG_INFO, "RELOAD ISOLATION FAIL: edited token/dirty fixture");
        errors++;
    }
    gX_U8 baseline[4] = { 0, 0, 0, 0 };
    if (gX_Tools_Theme_TestBaseline((const gX_I8 *)"buttonBase", baseline, 4) != 4
        || baseline[0] != baselineColor.r || baseline[1] != baselineColor.g
        || baseline[2] != baselineColor.b || baseline[3] != baselineColor.a) {
        gX_TraceLog(gX_LOG_INFO, "RELOAD ISOLATION FAIL: baseline fixture");
        errors++;
    }
    gX_I32 baselineBefore[1] = { 0 };
    //[ai: idea=GX-I307, reason="unsigned shifts avoid UBSan signed-overflow in the pre-existing fixture"]
    baselineBefore[0] = (gX_I32)((gX_U32)baseline[0] | ((gX_U32)baseline[1] << 8)
        | ((gX_U32)baseline[2] << 16) | ((gX_U32)baseline[3] << 24));
    gX_Color cssBefore = gX_Tests_ThemeButtonBaseColor();
    if (!gX_Tests_ColorEquals(cssBefore, editedColor)) {
        gX_TraceLog(gX_LOG_INFO, "RELOAD ISOLATION FAIL: edited CSS not applied");
        errors++;
    }
    if (gX_Tools_Theme_TestReload(missingPath) != 0) {
        gX_TraceLog(gX_LOG_INFO, "RELOAD ISOLATION FAIL: missing reload returned success");
        errors++;
    }
    if (gX_Tools_Theme_TestReload(malformedPath) != 0) {
        gX_TraceLog(gX_LOG_INFO, "RELOAD ISOLATION FAIL: malformed reload returned success");
        errors++;
    }
    if (!gX_Tests_WriteFile(validPath, malformedText)) {
        gX_TraceLog(gX_LOG_INFO, "RELOAD ISOLATION FAIL: rewrite active theme");
        errors++;
    }
    gX_GUI_Style_TestForceReloadCheck();
    if (!gX_Tests_ColorEquals(gui.style.buttonBase, editedColor)
        || gX_Tools_Theme_TestDirty() != 1
        || strcmp((const char *)gX_GUI_Style_GetThemePath(), (const char *)validPath) != 0
        || !gX_Tests_ColorEquals(gX_Tests_ThemeButtonBaseColor(), editedColor)) {
        gX_TraceLog(gX_LOG_INFO, "RELOAD ISOLATION FAIL: failed reload altered token/path/css/dirty");
        errors++;
    }
    memset(baseline, 0, sizeof(baseline));
    if (gX_Tools_Theme_TestBaseline((const gX_I8 *)"buttonBase", baseline, 4) != 4
        || baseline[0] != baselineColor.r || baseline[1] != baselineColor.g
        || baseline[2] != baselineColor.b || baseline[3] != baselineColor.a
        || baselineBefore[0] == 0) {
        gX_TraceLog(gX_LOG_INFO, "RELOAD ISOLATION FAIL: failed reload changed baseline");
        errors++;
    }
    if (!gX_Tests_WriteFile(validPath, validText) || !gX_Tests_WriteFile(sparsePath, sparseText)) {
        gX_TraceLog(gX_LOG_INFO, "RELOAD ISOLATION FAIL: restore fixtures");
        errors++;
    }
    if (gX_Tools_Theme_TestReload(sparsePath) != 1) {
        gX_TraceLog(gX_LOG_INFO, "RELOAD ISOLATION FAIL: valid sparse reload failed");
        errors++;
    }
    if (!gX_Tests_ColorEquals(gui.style.buttonBase, sparseColor)
        || gX_Tools_Theme_TestDirty() != 0
        || strcmp((const char *)gX_GUI_Style_GetThemePath(), (const char *)sparsePath) != 0
        || !gX_Tests_ColorEquals(gX_Tests_ThemeButtonBaseColor(), sparseColor)) {
        gX_TraceLog(gX_LOG_INFO, "RELOAD ISOLATION FAIL: valid reload did not commit token/css/dirty/path");
        errors++;
    }
    memset(baseline, 0, sizeof(baseline));
    if (gX_Tools_Theme_TestBaseline((const gX_I8 *)"buttonBase", baseline, 4) != 4
        || baseline[0] != sparseColor.r || baseline[1] != sparseColor.g
        || baseline[2] != sparseColor.b || baseline[3] != sparseColor.a) {
        gX_TraceLog(gX_LOG_INFO, "RELOAD ISOLATION FAIL: valid reload did not commit baseline");
        errors++;
    }
    remove((char *)validPath);
    remove((char *)sparsePath);
    remove((char *)malformedPath);
    remove((char *)missingPath);
    gX_GUI_Style_SetThemePath(GX_GUI_STYLE_DEFAULT_PATH);
    if (gX_GUI_Style_LoadDefault() != 0) {
        gX_TraceLog(gX_LOG_INFO, "RELOAD ISOLATION FAIL: default theme restore");
        errors++;
    }
    if (hadThemeEnv) setenv("GX_GUI_THEME", (const char *)themeEnvCopy, 1);
    else unsetenv("GX_GUI_THEME");
    if (errors == 0) gX_TraceLog(gX_LOG_INFO, "GUI RELOAD ISOLATION tests: all passed");
    return errors;
}

//[ai: idea=GX-I343, reason="LL-12 reload hidden -> block -> declaration removed restores visibility, picking, layer and width"]
static gX_I32 gX_Tests_CSS_Reload(gX_I0) {
    gX_I32 errors = 0;
    gX_I8 pathBuf[160];
    gX_Tests_TempPath("css_reload_restore.css", pathBuf, sizeof(pathBuf));
    const gX_I8 *path = pathBuf;
    remove((char *)path);
    const gX_I8 *phaseOne = (const gX_I8 *)
        "#css_reload_target { display: none; width: 4; height: 3; layer: 9; "
        "background-color: rgb(255, 0, 0); opacity: 0.5; "
        "color: rgb(10, 20, 30); font-size: 31; line-height: 1.5; "
        "margin: 2; padding: 1; justify-content: center; align-items: end; "
        "gap: 3; flex-direction: row; angle: 45; }\n"
        "#css_reload_target { text-align: center; }";
    const gX_I8 *phaseTwo = (const gX_I8 *)
        "#css_reload_target { display: block; width: 2; layer: 4; }";
    const gX_I8 *phaseThree = (const gX_I8 *)
        "/* reloaded with no matching declarations */";
    if (!gX_Tests_WriteFile(path, phaseOne)) {
        gX_TraceLog(gX_LOG_INFO, "CSS RELOAD FAIL: cannot write fixture");
        return 1;
    }
    gX_Heap savedCanvases = gui.canvases;
    gX_GUI_OcclusionCheck savedOcclusion = gui.occlusion;
    gX_F32v2 savedMouse = input.mouse.coord;
    gX_I32 savedModal = gui.modalCanvasID;
    gX_I1 savedPtrActive = gui.pointerCaptureActive;
    gX_I32 savedPtrCanvas = gui.pointerCaptureCanvasID;
    gX_I32 savedPtrElement = gui.pointerCaptureElementID;
    gX_I32 savedFocusCanvas = gui.focusCanvasID;
    gX_I32 savedFocusElement = gui.focusElementID;
    gX_I32 sheet = -1;
    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 1);
    gX_Heap_SetAmount(&gui.canvases, 0);
    if (gX_Heap_Init(&gui.canvases) != 0 || gX_GUI_Add_Canvas() != 0) {
        gX_TraceLog(gX_LOG_INFO, "CSS RELOAD FAIL: canvas setup");
        errors++;
    } else {
        gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(0);
        canvas->canvasBox = (gX_Rectangle){0, 0, 800, 600};
        canvas->buffer.loadingState.loaded = false;
        gui.pointerCaptureActive = false;
        gui.pointerCaptureCanvasID = -1;
        gui.pointerCaptureElementID = -1;
        gui.modalCanvasID = -1;
        if (gX_GUI_Canvas_Add_Element(canvas) != 0) {
            errors++;
        } else {
            gX_GUI_Element *el = (gX_GUI_Element *)canvas->elements.data;
            errors += gX_GUI_Element_Add_Layout(el);
            errors += gX_GUI_Element_Add_Text(el);
            gX_GUI_Element_Layout *layout = gX_GUI_Element_Layout_Get(el, 0);
            gX_GUI_Element_Text *text = gX_GUI_Element_Text_Get(el, 0);
            sheet = gX_GUI_CSS_LoadSheet(path);
            if (sheet < 0 || !layout || !text) {
                gX_TraceLog(gX_LOG_INFO, "CSS RELOAD FAIL: fixture setup sheet=%d layout=%d text=%d",
                    (gX_I32)sheet, layout != NULL, text != NULL);
                errors++;
            } else {
                strcpy((char *)el->name, "css_reload_target");
                el->visible = 1;
                el->layer = 2;
                el->rect = (gX_Rectangle){10, 10, 100, 40};
                el->color = (gX_Color){11, 22, 33, 255};
                for (gX_U32 i = 0; i < 4; i++) el->margin[i] = 0.5f;
                layout->display = gX_GUI_ELEMENT_LAYOUT_DISPLAY_FLEX_COL;
                layout->justify = gX_GUI_ELEMENT_LAYOUT_JUSTIFY_START;
                layout->align = gX_GUI_ELEMENT_LAYOUT_ALIGN_STRETCH;
                layout->gap = 0.25f;
                for (gX_U32 i = 0; i < 4; i++) layout->padding[i] = 0.25f;
                text->color = (gX_Color){200, 190, 180, 255};
                text->colorOriginal = text->color;
                text->fontSize = 12.0f;
                text->lineSpacing = 0.0f;
                el->stateRendering.TEXT_CENTER_X = false;
                el->stateRendering.TEXT_CENTER_Y = false;
                el->params.angle = 7.0f;
                canvas->cssSheetCount = 1;
                canvas->cssSheets[0] = sheet;
                input.mouse.coord = (gX_F32v2){50.0f, 30.0f};
                gX_GUI_Test_ResolveAndPick();
                if (el->visible != 0 || el->layer != 9
                    || gX_Test_F32_Delta(el->rect.width, 400.0f) > 0.01f
                    || gX_Test_F32_Delta(el->rect.height, 225.0f) > 0.01f
                    || el->color.r != 255 || el->color.g != 0 || el->color.b != 0
                    || gX_GUI_Canvas_Element_Eligible(canvas, 0)
                    || gui.occlusion.canvasID != -1) {
                    gX_TraceLog(gX_LOG_INFO,
                        "CSS RELOAD FAIL: hidden phase visible=%u layer=%u width=%.1f hit=%d",
                        el->visible, (gX_U32)el->layer, (double)el->rect.width,
                        gui.occlusion.canvasID);
                    errors++;
                }
                if (layout->display != gX_GUI_ELEMENT_LAYOUT_DISPLAY_FLEX_ROW
                    || layout->justify != gX_GUI_ELEMENT_LAYOUT_JUSTIFY_CENTER
                    || layout->align != gX_GUI_ELEMENT_LAYOUT_ALIGN_END
                    || gX_Test_F32_Delta(layout->gap, 3.0f) > 0.01f
                    || gX_Test_F32_Delta(layout->padding[0], 1.0f) > 0.01f
                    || gX_Test_F32_Delta(el->margin[0], 2.0f) > 0.01f
                    || text->color.r != 10 || text->color.g != 20 || text->color.b != 30
                    || gX_Test_F32_Delta(text->fontSize, 31.0f) > 0.01f
                    || gX_Test_F32_Delta(text->lineSpacing, 0.5f) > 0.01f
                    || !el->stateRendering.TEXT_CENTER_X
                    || !el->stateRendering.TEXT_CENTER_Y
                    || gX_Test_F32_Delta(el->params.angle, 45.0f) > 0.01f) {
                    gX_TraceLog(gX_LOG_INFO, "CSS RELOAD FAIL: phase-one declaration apply");
                    errors++;
                }
                if (!gX_Tests_WriteFile(path, phaseTwo)) {
                    errors++;
                } else {
                    gX_GUI_CSS_TestForceReloadCheck();
                    gX_GUI_Test_ResolveAndPick();
                    if (el->visible != 1 || el->layer != 4
                        || gX_Test_F32_Delta(el->rect.width, 200.0f) > 0.01f
                        || gX_Test_F32_Delta(el->rect.height, 40.0f) > 0.01f
                        || layout->display != gX_GUI_ELEMENT_LAYOUT_DISPLAY_BLOCK
                        || layout->justify != gX_GUI_ELEMENT_LAYOUT_JUSTIFY_START
                        || layout->align != gX_GUI_ELEMENT_LAYOUT_ALIGN_STRETCH
                        || gX_Test_F32_Delta(layout->gap, 0.25f) > 0.01f
                        || gX_Test_F32_Delta(layout->padding[0], 0.25f) > 0.01f
                        || gX_Test_F32_Delta(el->margin[0], 0.5f) > 0.01f
                        || el->color.r != 11 || el->color.g != 22 || el->color.b != 33
                        || text->color.r != 200 || text->color.g != 190
                        || text->color.b != 180
                        || gX_Test_F32_Delta(text->fontSize, 12.0f) > 0.01f
                        || gX_Test_F32_Delta(text->lineSpacing, 0.0f) > 0.01f
                        || el->stateRendering.TEXT_CENTER_X
                        || el->stateRendering.TEXT_CENTER_Y
                        || gX_Test_F32_Delta(el->params.angle, 7.0f) > 0.01f
                        || !gX_GUI_Canvas_Element_Eligible(canvas, 0)
                        || gui.occlusion.canvasID != 0
                        || gui.occlusion.elementID != 0) {
                        gX_TraceLog(gX_LOG_INFO,
                            "CSS RELOAD FAIL: block phase visible=%u layer=%u width=%.1f display=%d hit=%d/%d",
                            el->visible, (gX_U32)el->layer, (double)el->rect.width,
                            layout->display, gui.occlusion.canvasID,
                            gui.occlusion.elementID);
                        errors++;
                    }
                }
                if (!gX_Tests_WriteFile(path, phaseThree)) {
                    errors++;
                } else {
                    gX_GUI_CSS_TestForceReloadCheck();
                    gX_GUI_Test_ResolveAndPick();
                    if (el->visible != 1 || el->layer != 2
                        || gX_Test_F32_Delta(el->rect.width, 100.0f) > 0.01f
                        || gX_Test_F32_Delta(el->rect.height, 40.0f) > 0.01f
                        || layout->display != gX_GUI_ELEMENT_LAYOUT_DISPLAY_FLEX_COL
                        || layout->justify != gX_GUI_ELEMENT_LAYOUT_JUSTIFY_START
                        || layout->align != gX_GUI_ELEMENT_LAYOUT_ALIGN_STRETCH
                        || gX_Test_F32_Delta(layout->gap, 0.25f) > 0.01f
                        || el->color.r != 11 || el->color.g != 22 || el->color.b != 33
                        || text->color.r != 200 || text->color.g != 190
                        || text->color.b != 180
                        || gX_Test_F32_Delta(text->fontSize, 12.0f) > 0.01f
                        || gX_Test_F32_Delta(text->lineSpacing, 0.0f) > 0.01f
                        || gX_Test_F32_Delta(el->params.angle, 7.0f) > 0.01f
                        || gui.occlusion.canvasID != 0
                        || gui.occlusion.elementID != 0) {
                        gX_TraceLog(gX_LOG_INFO,
                            "CSS RELOAD FAIL: removed phase visible=%u layer=%u width=%.1f display=%d hit=%d/%d",
                            el->visible, (gX_U32)el->layer, (double)el->rect.width,
                            layout->display, gui.occlusion.canvasID,
                            gui.occlusion.elementID);
                        errors++;
                    }
                }
                snprintf((char *)el->cssStyle, sizeof(el->cssStyle),
                    "%s", "layer: 12; width: 0.5;");
                gX_GUI_Test_ResolveAndPick();
                if (el->layer != 12
                    || gX_Test_F32_Delta(el->rect.width, 50.0f) > 0.01f) {
                    gX_TraceLog(gX_LOG_INFO,
                        "CSS RELOAD FAIL: inline apply layer=%u width=%.1f",
                        (gX_U32)el->layer, (double)el->rect.width);
                    errors++;
                }
                el->cssStyle[0] = '\0';
                gX_GUI_Test_ResolveAndPick();
                if (el->layer != 2
                    || gX_Test_F32_Delta(el->rect.width, 100.0f) > 0.01f) {
                    gX_TraceLog(gX_LOG_INFO,
                        "CSS RELOAD FAIL: inline removal layer=%u width=%.1f",
                        (gX_U32)el->layer, (double)el->rect.width);
                    errors++;
                }
            }
        }
        gX_GUI_Canvas_Unload(canvas);
    }
    if (sheet >= 0) gX_GUI_CSS_UnloadSheet(path);
    remove((char *)path);
    gX_Heap_DeInit(&gui.canvases);
    gX_Heap_Zero(&gui.canvases);
    gui.canvases = savedCanvases;
    gui.occlusion = savedOcclusion;
    input.mouse.coord = savedMouse;
    gui.modalCanvasID = savedModal;
    gui.pointerCaptureActive = savedPtrActive;
    gui.pointerCaptureCanvasID = savedPtrCanvas;
    gui.pointerCaptureElementID = savedPtrElement;
    gui.focusCanvasID = savedFocusCanvas;
    gui.focusElementID = savedFocusElement;
    if (errors == 0) gX_TraceLog(gX_LOG_INFO, "CSS RELOAD tests: all passed");
    return errors;
}

//[ai: idea=GX-I295, reason="theme save recaptures baseline; reset/undo compare against it"]
static gX_I32 gX_Tests_ThemeSaveBaseline(gX_I0) {
    gX_I32 errors = 0;
    gX_I8 pathBuf[192], badBuf[192];
    gX_Tests_TempPath("theme_save_baseline.json", pathBuf, sizeof(pathBuf));
    gX_Tests_TempPath("theme_missing_dir/theme.json", badBuf, sizeof(badBuf));
    const gX_I8 *path = pathBuf;
    const gX_I8 *badPath = badBuf;
    remove((char *)path);
    const gX_I8 *themeText = (const gX_I8 *)
        "{\"core\":{\"buttonBase\":[10,20,30,250],\"textColor\":[9,8,7,255]}}";
    if (!gX_Tests_WriteFile(path, themeText)) return errors + 1;
    gX_Color colorA = { 10, 20, 30, 250 };
    gX_Color colorB = { 210, 120, 80, 255 };
    if (gX_Tools_Theme_TestReload(path) != 1
        || gX_Tools_Theme_TestDirty() != 0
        || !gX_Tests_ColorEquals(gui.style.buttonBase, colorA)) {
        gX_TraceLog(gX_LOG_INFO, "THEME SAVE BASELINE FAIL: setup A");
        errors++;
    }
    if (gX_Tools_Theme_TestEditColor((const gX_I8 *)"buttonBase",
            210, 120, 80, 255) != 0
        || gX_Tools_Theme_TestDirty() != 1
        || !gX_Tests_ColorEquals(gui.style.buttonBase, colorB)) {
        gX_TraceLog(gX_LOG_INFO, "THEME SAVE BASELINE FAIL: edit A->B");
        errors++;
    }
    if (gX_Tools_Theme_TestSave(path) != 1
        || gX_Tools_Theme_TestDirty() != 0) {
        gX_TraceLog(gX_LOG_INFO, "THEME SAVE BASELINE FAIL: save B");
        errors++;
    }
    gX_U8 baseline[4] = {0};
    if (gX_Tools_Theme_TestBaseline((const gX_I8 *)"buttonBase", baseline, 4) != 4
        || baseline[0] != colorB.r || baseline[1] != colorB.g
        || baseline[2] != colorB.b || baseline[3] != colorB.a) {
        gX_TraceLog(gX_LOG_INFO, "THEME SAVE BASELINE FAIL: saved baseline not recaptured");
        errors++;
    }
    if (gX_Tools_Theme_TestResetAll() != 0
        || !gX_Tests_ColorEquals(gui.style.buttonBase, colorB)) {
        gX_TraceLog(gX_LOG_INFO, "THEME SAVE BASELINE FAIL: reset did not yield saved B");
        errors++;
    }
    if (gX_Tools_Theme_TestUndo() != 1
        || !gX_Tests_ColorEquals(gui.style.buttonBase, colorA)
        || gX_Tools_Theme_TestDirty() != 1) {
        gX_TraceLog(gX_LOG_INFO, "THEME SAVE BASELINE FAIL: undo to A did not dirty");
        errors++;
    }
    if (gX_Tools_Theme_TestSave(badPath) != 0
        || !gX_Tests_ColorEquals(gui.style.buttonBase, colorA)
        || gX_Tools_Theme_TestDirty() != 1) {
        gX_TraceLog(gX_LOG_INFO, "THEME SAVE BASELINE FAIL: failed save changed edits/dirty");
        errors++;
    }
    memset(baseline, 0, sizeof(baseline));
    if (gX_Tools_Theme_TestBaseline((const gX_I8 *)"buttonBase", baseline, 4) != 4
        || baseline[0] != colorB.r || baseline[1] != colorB.g
        || baseline[2] != colorB.b || baseline[3] != colorB.a) {
        gX_TraceLog(gX_LOG_INFO, "THEME SAVE BASELINE FAIL: failed save changed baseline");
        errors++;
    }
    if (gX_Tools_Theme_TestRedo() != 0
        || !gX_Tests_ColorEquals(gui.style.buttonBase, colorB)
        || gX_Tools_Theme_TestDirty() != 0) {
        gX_TraceLog(gX_LOG_INFO, "THEME SAVE BASELINE FAIL: redo to B did not clear dirty");
        errors++;
    }
    {
        gX_Color colorE = { 30, 200, 120, 255 };
        if (gX_Tools_Theme_TestEditColor((const gX_I8 *)"buttonBase",
                30, 200, 120, 255) != 0
            || !gX_Tests_ColorEquals(gui.style.buttonBase, colorE)) {
            gX_TraceLog(gX_LOG_INFO, "THEME SAVE BASELINE FAIL: edit to E");
            errors++;
        }
        if (gX_Tools_Theme_TestUndo() != 0
            || !gX_Tests_ColorEquals(gui.style.buttonBase, colorB)
            || gX_Tools_Theme_TestDirty() != 0) {
            gX_TraceLog(gX_LOG_INFO, "THEME SAVE BASELINE FAIL: undo E->B");
            errors++;
        }
        if (gX_Tools_Theme_TestResetAll() != 0
            || !gX_Tests_ColorEquals(gui.style.buttonBase, colorB)) {
            gX_TraceLog(gX_LOG_INFO, "THEME SAVE BASELINE FAIL: no-op reset changed state");
            errors++;
        }
        if (gX_Tools_Theme_TestRedo() != 1
            || !gX_Tests_ColorEquals(gui.style.buttonBase, colorE)
            || gX_Tools_Theme_TestDirty() != 1) {
            gX_TraceLog(gX_LOG_INFO, "THEME SAVE BASELINE FAIL: no-op reset cleared redo");
            errors++;
        }
        if (gX_Tools_Theme_TestResetAll() != 0
            || !gX_Tests_ColorEquals(gui.style.buttonBase, colorB)
            || gX_Tools_Theme_TestDirty() != 0) {
            gX_TraceLog(gX_LOG_INFO, "THEME SAVE BASELINE FAIL: reset did not restore B");
            errors++;
        }
        if (gX_Tools_Theme_TestUndo() != 1
            || !gX_Tests_ColorEquals(gui.style.buttonBase, colorE)
            || gX_Tools_Theme_TestDirty() != 1) {
            gX_TraceLog(gX_LOG_INFO, "THEME SAVE BASELINE FAIL: changed reset did not push undo");
            errors++;
        }
    }
    remove((char *)path);
    gX_GUI_Style_SetThemePath(GX_GUI_STYLE_DEFAULT_PATH);
    if (gX_GUI_Style_LoadDefault() != 0) {
        gX_TraceLog(gX_LOG_INFO, "THEME SAVE BASELINE FAIL: default restore");
        errors++;
    }
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "THEME SAVE BASELINE tests: all passed");
    return errors;
}

//[ai: idea=GX-I297, reason="theme reopen follows the active style path and failed explicit loads keep identity/edits"]
static gX_I32 gX_Tests_ThemeOpenIdentity(gX_I0) {
    gX_I32 errors = 0;
    gX_I8 pathABuf[192], pathBBuf[192], pathCBuf[192];
    gX_Tests_TempPath("theme_open_a.json", pathABuf, sizeof(pathABuf));
    gX_Tests_TempPath("theme_open_b.json", pathBBuf, sizeof(pathBBuf));
    gX_Tests_TempPath("theme_open_c.json", pathCBuf, sizeof(pathCBuf));
    const gX_I8 *pathA = pathABuf;
    const gX_I8 *pathB = pathBBuf;
    const gX_I8 *pathC = pathCBuf;
    remove((char *)pathA);
    remove((char *)pathB);
    remove((char *)pathC);
    const gX_I8 *textA = (const gX_I8 *)
        "{\"core\":{\"buttonBase\":[10,20,30,255],\"textColor\":[9,8,7,255]}}";
    const gX_I8 *textB = (const gX_I8 *)
        "{\"core\":{\"buttonBase\":[210,120,80,255],\"textColor\":[7,8,9,255]}}";
    const gX_I8 *textC = (const gX_I8 *)"{\"core\":{\"buttonBase\":[";
    gX_Color colorA = { 10, 20, 30, 255 };
    gX_Color colorB = { 210, 120, 80, 255 };
    gX_Color colorE = { 30, 200, 120, 255 };
    if (!gX_Tests_WriteFile(pathA, textA) || !gX_Tests_WriteFile(pathB, textB)
        || !gX_Tests_WriteFile(pathC, textC)) {
        gX_TraceLog(gX_LOG_INFO, "THEME OPEN IDENTITY FAIL: fixtures");
        return 1;
    }
    const gX_I8 *editEnv = getenv("GX_THEME_EDIT");
    const gX_I8 *saveEnv = getenv("GX_THEME_SAVE");
    const gX_I8 *saveActiveEnv = getenv("GX_THEME_TEST_SAVE_ACTIVE");
    const gX_I8 *themeEnv = getenv("GX_GUI_THEME");
    unsetenv("GX_THEME_EDIT");
    unsetenv("GX_THEME_SAVE");
    unsetenv("GX_THEME_TEST_SAVE_ACTIVE");
    unsetenv("GX_GUI_THEME");
    gX_GUI_Style_SetThemePath(pathB);
    if (gX_GUI_Style_LoadDefault() != 0) {
        gX_TraceLog(gX_LOG_INFO, "THEME OPEN IDENTITY FAIL: load B");
        errors++;
    }
    gX_Tools_Theme_Open(NULL);
    if (strcmp((const char *)gX_Tools_Theme_TestPath(), (const char *)pathB) != 0
        || strcmp((const char *)gX_GUI_Style_GetThemePath(), (const char *)pathB) != 0
        || !gX_Tests_ColorEquals(gui.style.buttonBase, colorB)
        || gX_Tools_Theme_TestDirty() != 0) {
        gX_TraceLog(gX_LOG_INFO, "THEME OPEN IDENTITY FAIL: active path reopen");
        errors++;
    }
    gX_U8 baseline[4] = {0};
    if (gX_Tools_Theme_TestBaseline((const gX_I8 *)"buttonBase", baseline, 4) != 4
        || baseline[0] != colorB.r || baseline[1] != colorB.g
        || baseline[2] != colorB.b || baseline[3] != colorB.a) {
        gX_TraceLog(gX_LOG_INFO, "THEME OPEN IDENTITY FAIL: B baseline");
        errors++;
    }
    if (gX_Tools_Theme_TestEditColor((const gX_I8 *)"buttonBase",
            30, 200, 120, 255) != 0
        || gX_Tools_Theme_TestDirty() != 1
        || !gX_Tests_ColorEquals(gui.style.buttonBase, colorE)) {
        gX_TraceLog(gX_LOG_INFO, "THEME OPEN IDENTITY FAIL: edit B");
        errors++;
    }
    gX_Tools_Theme_Open(pathC);
    memset(baseline, 0, sizeof(baseline));
    if (strcmp((const char *)gX_Tools_Theme_TestPath(), (const char *)pathB) != 0
        || strcmp((const char *)gX_GUI_Style_GetThemePath(), (const char *)pathB) != 0
        || !gX_Tests_ColorEquals(gui.style.buttonBase, colorE)
        || gX_Tools_Theme_TestDirty() != 1
        || gX_Tools_Theme_TestBaseline((const gX_I8 *)"buttonBase", baseline, 4) != 4
        || baseline[0] != colorB.r || baseline[1] != colorB.g
        || baseline[2] != colorB.b || baseline[3] != colorB.a) {
        gX_TraceLog(gX_LOG_INFO, "THEME OPEN IDENTITY FAIL: failed explicit load changed state");
        errors++;
    }
    if (gX_Tools_Theme_TestUndo() != 0
        || !gX_Tests_ColorEquals(gui.style.buttonBase, colorB)
        || gX_Tools_Theme_TestRedo() != 1
        || !gX_Tests_ColorEquals(gui.style.buttonBase, colorE)) {
        gX_TraceLog(gX_LOG_INFO, "THEME OPEN IDENTITY FAIL: failed explicit load cleared history");
        errors++;
    }
    gX_Tools_Theme_Open(pathA);
    if (strcmp((const char *)gX_Tools_Theme_TestPath(), (const char *)pathA) != 0
        || strcmp((const char *)gX_GUI_Style_GetThemePath(), (const char *)pathA) != 0
        || !gX_Tests_ColorEquals(gui.style.buttonBase, colorA)
        || gX_Tools_Theme_TestDirty() != 0) {
        gX_TraceLog(gX_LOG_INFO, "THEME OPEN IDENTITY FAIL: explicit valid load");
        errors++;
    }
    if (gX_Tools_Theme_TestUndo() != 0
        || !gX_Tests_ColorEquals(gui.style.buttonBase, colorA)
        || gX_Tools_Theme_TestDirty() != 0) {
        gX_TraceLog(gX_LOG_INFO, "THEME OPEN IDENTITY FAIL: successful open did not clear history");
        errors++;
    }
    remove((char *)pathA);
    remove((char *)pathB);
    remove((char *)pathC);
    gX_GUI_Style_SetThemePath(GX_GUI_STYLE_DEFAULT_PATH);
    if (gX_GUI_Style_LoadDefault() != 0) {
        gX_TraceLog(gX_LOG_INFO, "THEME OPEN IDENTITY FAIL: default restore");
        errors++;
    }
    if (editEnv) setenv("GX_THEME_EDIT", (const char *)editEnv, 1);
    if (saveEnv) setenv("GX_THEME_SAVE", (const char *)saveEnv, 1);
    if (saveActiveEnv) setenv("GX_THEME_TEST_SAVE_ACTIVE", (const char *)saveActiveEnv, 1);
    if (themeEnv) setenv("GX_GUI_THEME", (const char *)themeEnv, 1);
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "THEME OPEN IDENTITY tests: all passed");
    return errors;
}

//opencode: interaction foundation tests — modal scope, exclusive focus,
//   and drag capture on the live canvas heap (headless, restored on exit).
static gX_I32 gX_Tests_GUI_Interaction(gX_I0)
{
    gX_I32 errors = 0;
    //opencode: isolated heap — tests run before Load so the global heap is free.
    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 4);
    gX_Heap_SetAmount(&gui.canvases, 0);
    if (gX_Heap_Init(&gui.canvases) != 0)
    {
        gX_TraceLog(gX_LOG_INFO, "GUI INTERACT: canvas heap init failed");
        return 1;
    }
    gui.focusEnabled = true;
    gui.focusCanvasID = -1;
    gui.focusElementID = -1;
    gui.modalCanvasID = -1;
    gui.modalPreviousFocusCanvasID = -1;
    gui.modalPreviousFocusElementID = -1;
    gui.modalDismissOnOutside = false;
    gui.focusFirstPending = false;
    gX_GUI_PointerCapture_Clear();
    if (gX_GUI_Add_Canvas() != 0 || gX_GUI_Add_Canvas() != 0)
    {
        gX_TraceLog(gX_LOG_INFO, "GUI INTERACT: canvas add failed");
        errors++;
    }
    gX_I32 s0 = gX_GUI_Canvas_Add_Element(&((gX_GUI_Canvas*)gui.canvases.data)[0]);
    gX_I32 s1 = gX_GUI_Canvas_Add_Element(&((gX_GUI_Canvas*)gui.canvases.data)[1]);
    if (s0 != 0 || s1 != 0)
    {
        gX_TraceLog(gX_LOG_INFO, "GUI INTERACT: element add FAIL (%d,%d)", s0, s1);
        errors++;
    }
    gX_GUI_Canvas *c0 = &((gX_GUI_Canvas*)gui.canvases.data)[0];
    gX_GUI_Canvas *c1 = &((gX_GUI_Canvas*)gui.canvases.data)[1];
    gX_GUI_Element *e0 = &((gX_GUI_Element*)c0->elements.data)[0];
    gX_GUI_Element *e1 = &((gX_GUI_Element*)c1->elements.data)[0];
    e0->visible = true;
    e1->visible = true;
    e0->state.FOCUSABLE = true;
    e1->state.FOCUSABLE = true;
    e1->state.DRAGGABLE_LEFT = true;
    //opencode: no modal — both canvases accept input.
    if (!gX_GUI_Canvas_InputAllowed(0) || !gX_GUI_Canvas_InputAllowed(1))
    {
        gX_TraceLog(gX_LOG_INFO, "GUI INTERACT 1 FAIL: input blocked without modal");
        errors++;
    }
    //opencode: exclusive focus set/clear.
    if (!gX_GUI_Focus_Set(0, 0))
    {
        gX_TraceLog(gX_LOG_INFO, "GUI INTERACT 2 FAIL: Focus_Set(0,0) rejected");
        errors++;
    }
    if (gui.focusCanvasID != 0 || gui.focusElementID != 0 || !e0->state.FOCUSED)
    {
        gX_TraceLog(gX_LOG_INFO, "GUI INTERACT 2 FAIL: focus IDs/bits diverged");
        errors++;
    }
    if (!gX_GUI_Focus_Set(1, 0) || e0->state.FOCUSED || !e1->state.FOCUSED)
    {
        gX_TraceLog(gX_LOG_INFO, "GUI INTERACT 3 FAIL: exclusive transfer broken");
        errors++;
    }
    //opencode: invalid targets never take focus.
    if (gX_GUI_Focus_Set(-1, 0) || gX_GUI_Focus_Set(9, 0) || gX_GUI_Focus_Set(0, 9))
    {
        gX_TraceLog(gX_LOG_INFO, "GUI INTERACT 4 FAIL: invalid focus accepted");
        errors++;
    }
    //opencode: modal scopes input and focus to its canvas.
    if (gX_GUI_Modal_Open(1, false) != 0)
    {
        gX_TraceLog(gX_LOG_INFO, "GUI INTERACT 5 FAIL: Modal_Open rejected");
        errors++;
    }
    if (gX_GUI_Canvas_InputAllowed(0) || !gX_GUI_Canvas_InputAllowed(1))
    {
        gX_TraceLog(gX_LOG_INFO, "GUI INTERACT 5 FAIL: modal scope wrong");
        errors++;
    }
    if (gX_GUI_Focus_Set(0, 0))
    {
        gX_TraceLog(gX_LOG_INFO, "GUI INTERACT 6 FAIL: background focus inside modal");
        errors++;
    }
    if (!gX_GUI_Focus_Set(1, 0))
    {
        gX_TraceLog(gX_LOG_INFO, "GUI INTERACT 6 FAIL: modal focus rejected");
        errors++;
    }
    //opencode: capture requires a draggable owner and resolves by pointer.
    if (!gX_GUI_PointerCapture_Begin(1, 0))
    {
        gX_TraceLog(gX_LOG_INFO, "GUI INTERACT 7 FAIL: capture begin rejected");
        errors++;
    }
    if (!gX_GUI_PointerCapture_IsOwner(c1, e1) || gX_GUI_PointerCapture_IsOwner(c0, e0))
    {
        gX_TraceLog(gX_LOG_INFO, "GUI INTERACT 7 FAIL: capture owner mismatch");
        errors++;
    }
    if (gX_GUI_PointerCapture_Begin(0, 0))
    {
        gX_TraceLog(gX_LOG_INFO, "GUI INTERACT 8 FAIL: non-draggable capture accepted");
        errors++;
    }
    //opencode: close restores the pre-modal focus (canvas 1 element 0 here).
    gX_GUI_Modal_Close();
    if (gui.modalCanvasID != -1 || !gX_GUI_Canvas_InputAllowed(0))
    {
        gX_TraceLog(gX_LOG_INFO, "GUI INTERACT 9 FAIL: modal close did not release scope");
        errors++;
    }
    if (gui.focusCanvasID != 1 || gui.focusElementID != 0)
    {
        gX_TraceLog(gX_LOG_INFO, "GUI INTERACT 9 FAIL: focus not restored (%d,%d)",
            gui.focusCanvasID, gui.focusElementID);
        errors++;
    }
    //opencode: removal drops focus and capture that pointed into the slot.
    gX_GUI_Focus_Set(1, 0);
    gX_GUI_PointerCapture_Begin(1, 0);
    gX_GUI_Canvas_Remove_Element(c1, 0);
    if (gui.focusCanvasID != -1 || gui.pointerCaptureActive)
    {
        gX_TraceLog(gX_LOG_INFO, "GUI INTERACT 10 FAIL: removal kept stale focus/capture");
        errors++;
    }
    gX_GUI_Canvas_Unload(c0);
    gX_GUI_Canvas_Unload(c1);
    gX_Heap_DeInit(&gui.canvases);
    gX_Heap_Zero(&gui.canvases);
    gui.focusCanvasID = -1;
    gui.focusElementID = -1;
    gui.modalCanvasID = -1;
    gui.modalPreviousFocusCanvasID = -1;
    gui.modalPreviousFocusElementID = -1;
    gui.modalDismissOnOutside = false;
    gui.focusFirstPending = false;
    gui.modalDepth = 0;
    gX_GUI_PointerCapture_Clear();
    if (errors == 0) gX_TraceLog(gX_LOG_INFO, "GUI INTERACT tests: all passed");
    return errors;
}

//ai: title keyboard Back returns settings and Demos subviews to the menu.
static gX_I32 gX_Tests_GUI_TitleKeyboardBack(gX_I0)
{
    gX_I32 errors = 0;
    gX_I1 focusPending = gui.focusFirstPending;
    gX_GUI_Template_TitleGX_SetView(4);
    if (!gX_GUI_Template_TitleGX_Back()) {
        gX_TraceLog(gX_LOG_INFO, "GUI TITLE BACK 1 FAIL: settings subview was not handled");
        errors++;
    }
    if (gX_GUI_Template_TitleGX_Back()) {
        gX_TraceLog(gX_LOG_INFO, "GUI TITLE BACK 2 FAIL: root menu handled Back");
        errors++;
    }
    gX_GUI_Template_TitleGX_SetView(5);
    if (!gX_GUI_Template_TitleGX_Back()) {
        gX_TraceLog(gX_LOG_INFO, "GUI TITLE BACK 3 FAIL: demos subview was not handled");
        errors++;
    }
    if (gX_GUI_Template_TitleGX_Back()) {
        gX_TraceLog(gX_LOG_INFO, "GUI TITLE BACK 4 FAIL: demos Back did not return to root");
        errors++;
    }
    gX_GUI_Template_TitleGX_SetView(0);
    gui.focusFirstPending = focusPending;
    if (errors == 0) gX_TraceLog(gX_LOG_INFO, "GUI TITLE BACK tests: all passed");
    return errors;
}

//opencode: dialog test spies — count confirmed/cancelled closes.
static gX_I32 gX_Test_DialogOkCount = 0;
static gX_I32 gX_Test_DialogCancelCount = 0;
static gX_I0 gX_Test_DialogOnOk(gX_I0 *arg) {
    (void)arg;
    gX_Test_DialogOkCount++;
}
static gX_I0 gX_Test_DialogOnCancel(gX_I0 *arg) {
    (void)arg;
    gX_Test_DialogCancelCount++;
}

//ai: GX-I114 G1 — find the real dialog button by its label and require the
//   click data module that drives the dangerous callback path.
static gX_GUI_Element *gX_Test_DialogButton(gX_I32 canvasIndex,
    const gX_I8 *label) {
    gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(canvasIndex);
    if (!canvas || !canvas->elements.data || !canvas->elements.meta) return NULL;
    for (gX_U32 i = 0; i < canvas->elements.amount; i++) {
        if (!canvas->elements.meta[i].USED) continue;
        gX_GUI_Element *element =
            &((gX_GUI_Element*)canvas->elements.data)[i];
        gX_GUI_Element_Text *text = gX_GUI_Element_Text_Get(element, 0);
        if (!text || strcmp(text->text, label) != 0) continue;
        if (!gX_GUI_Element_Data_Get(element, 0)) continue;
        return element;
    }
    return NULL;
}

//opencode: modal stack + dialog tests — nested open/pop with inner focus
//   restore, stack-full rejection, and dialog open/close callback routing.
static gX_I32 gX_Tests_GUI_Dialog(gX_I0)
{
    gX_I32 errors = 0;
    gX_U32 savedMakeAmount = gui.makeAmount;
    gX_I1 savedMake = gui.make;
    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 4);
    gX_Heap_SetAmount(&gui.canvases, 0);
    if (gX_Heap_Init(&gui.canvases) != 0)
    {
        gX_TraceLog(gX_LOG_INFO, "GUI DIALOG: canvas heap init failed");
        return 1;
    }
    gui.focusEnabled = true;
    gui.focusCanvasID = -1;
    gui.focusElementID = -1;
    gui.modalCanvasID = -1;
    gui.modalPreviousFocusCanvasID = -1;
    gui.modalPreviousFocusElementID = -1;
    gui.modalDismissOnOutside = false;
    gui.focusFirstPending = false;
    gui.modalDepth = 0;
    gui.dialogOpen = false;
    gui.dialogCanvasIndex = 3;
    gX_GUI_PointerCapture_Clear();
    for (gX_U32 i = 0; i < 4; i++)
    {
        if (gX_GUI_Add_Canvas() != 0)
        {
            gX_TraceLog(gX_LOG_INFO, "GUI DIALOG: canvas add %u failed", i);
            errors++;
        }
    }
    for (gX_U32 i = 0; i < 4; i++)
    {
        gX_GUI_Canvas *c = &((gX_GUI_Canvas*)gui.canvases.data)[i];
        if (gX_GUI_Canvas_Add_Element(c) != 0)
        {
            gX_TraceLog(gX_LOG_INFO, "GUI DIALOG: element add %u failed", i);
            errors++;
        }
        else
        {
            gX_GUI_Element *e = &((gX_GUI_Element*)c->elements.data)[0];
            e->visible = true;
            e->state.FOCUSABLE = true;
        }
    }
    //opencode: nested modal — menu on 0, dialog on 1, pop restores inner focus.
    if (!gX_GUI_Focus_Set(0, 0))
    {
        gX_TraceLog(gX_LOG_INFO, "GUI DIALOG 1 FAIL: initial focus rejected");
        errors++;
    }
    if (gX_GUI_Modal_Open(0, false) != 0)
    {
        gX_TraceLog(gX_LOG_INFO, "GUI DIALOG 1 FAIL: outer open rejected");
        errors++;
    }
    if (!gX_GUI_Focus_Set(0, 0))
    {
        gX_TraceLog(gX_LOG_INFO, "GUI DIALOG 1 FAIL: outer focus rejected");
        errors++;
    }
    if (gX_GUI_Modal_Open(1, false) != 0)
    {
        gX_TraceLog(gX_LOG_INFO, "GUI DIALOG 2 FAIL: nested open rejected");
        errors++;
    }
    if (gui.modalDepth != 1 || gui.modalCanvasID != 1)
    {
        gX_TraceLog(gX_LOG_INFO, "GUI DIALOG 2 FAIL: stack top wrong (%u/%d)",
            gui.modalDepth, gui.modalCanvasID);
        errors++;
    }
    if (gX_GUI_Canvas_InputAllowed(0) || !gX_GUI_Canvas_InputAllowed(1))
    {
        gX_TraceLog(gX_LOG_INFO, "GUI DIALOG 2 FAIL: nested scope wrong");
        errors++;
    }
    if (!gX_GUI_Focus_Set(1, 0))
    {
        gX_TraceLog(gX_LOG_INFO, "GUI DIALOG 2 FAIL: inner focus rejected");
        errors++;
    }
    gX_GUI_Modal_Close();
    if (gui.modalCanvasID != 0 || gui.modalDepth != 0)
    {
        gX_TraceLog(gX_LOG_INFO, "GUI DIALOG 3 FAIL: pop did not restore outer (%d/%u)",
            gui.modalCanvasID, gui.modalDepth);
        errors++;
    }
    if (gui.focusCanvasID != 0 || gui.focusElementID != 0)
    {
        gX_TraceLog(gX_LOG_INFO, "GUI DIALOG 3 FAIL: inner focus not restored (%d,%d)",
            gui.focusCanvasID, gui.focusElementID);
        errors++;
    }
    gX_GUI_Modal_Close();
    if (gui.modalCanvasID != -1 || gui.modalDepth != 0)
    {
        gX_TraceLog(gX_LOG_INFO, "GUI DIALOG 4 FAIL: bottom close wrong (%d/%u)",
            gui.modalCanvasID, gui.modalDepth);
        errors++;
    }
    //opencode: stack full — depth 3 reached, one more nested open rejected.
    gX_GUI_Modal_Open(0, false);
    gX_GUI_Modal_Open(1, false);
    gX_GUI_Modal_Open(2, false);
    gX_GUI_Modal_Open(3, false);
    if (gui.modalDepth != GX_GUI_MODAL_STACK)
    {
        gX_TraceLog(gX_LOG_INFO, "GUI DIALOG 5 FAIL: depth %u, want %u",
            gui.modalDepth, (gX_U32)GX_GUI_MODAL_STACK);
        errors++;
    }
    if (gX_GUI_Modal_Open(0, false) == 0)
    {
        gX_TraceLog(gX_LOG_INFO, "GUI DIALOG 5 FAIL: over-full open accepted");
        errors++;
    }
    while (gX_GUI_Modal_IsOpen()) gX_GUI_Modal_Close();
    //opencode: dialog open routes to the dialog canvas modal; double open fails.
    gX_Test_DialogOkCount = 0;
    gX_Test_DialogCancelCount = 0;
    if (gX_GUI_Dialog_Open("Quit", "Quit to desktop?", "Quit", "Cancel",
        gX_Test_DialogOnOk, NULL, gX_Test_DialogOnCancel, NULL) != 0)
    {
        gX_TraceLog(gX_LOG_INFO, "GUI DIALOG 6 FAIL: Dialog_Open rejected");
        errors++;
    }
    if (!gui.dialogOpen || gui.modalCanvasID != 3 || !gX_GUI_Dialog_IsOpen())
    {
        gX_TraceLog(gX_LOG_INFO, "GUI DIALOG 6 FAIL: dialog state wrong");
        errors++;
    }
    if (gX_GUI_Dialog_Open("Quit", "again?", "Quit", "Cancel",
        gX_Test_DialogOnOk, NULL, gX_Test_DialogOnCancel, NULL) == 0)
    {
        gX_TraceLog(gX_LOG_INFO, "GUI DIALOG 6 FAIL: double open accepted");
        errors++;
    }
    gX_GUI_Dialog_Close(true);
    if (gX_Test_DialogOkCount != 1 || gX_Test_DialogCancelCount != 0)
    {
        gX_TraceLog(gX_LOG_INFO, "GUI DIALOG 7 FAIL: confirm routed %d/%d",
            gX_Test_DialogOkCount, gX_Test_DialogCancelCount);
        errors++;
    }
    if (gui.dialogOpen || gX_GUI_Modal_IsOpen())
    {
        gX_TraceLog(gX_LOG_INFO, "GUI DIALOG 7 FAIL: confirm did not close");
        errors++;
    }
    if (gX_GUI_Dialog_Open("Quit", "Quit to desktop?", "Quit", "Cancel",
        gX_Test_DialogOnOk, NULL, gX_Test_DialogOnCancel, NULL) != 0)
    {
        gX_TraceLog(gX_LOG_INFO, "GUI DIALOG 8 FAIL: reopen rejected");
        errors++;
    }
    gX_GUI_Dialog_Close(false);
    if (gX_Test_DialogOkCount != 1 || gX_Test_DialogCancelCount != 1)
    {
        gX_TraceLog(gX_LOG_INFO, "GUI DIALOG 8 FAIL: cancel routed %d/%d",
            gX_Test_DialogOkCount, gX_Test_DialogCancelCount);
        errors++;
    }

    //ai: GX-I114 G1 — activate the real buttons through their data modules.
    //    The callback must only request close: the dialog stays open and the
    //    action count stays zero until the update boundary flushes. Old code
    //    closed synchronously and freed the data heap under this dispatch.
    if (gX_guiTemplateCount == 0) gX_GUI_Template_InitRegistry();
    gX_Test_DialogOkCount = 0;
    gX_Test_DialogCancelCount = 0;
    if (!gX_GUI_Focus_Set(0, 0))
    {
        gX_TraceLog(gX_LOG_INFO, "GUI DIALOG 9 FAIL: pre-dialog focus rejected");
        errors++;
    }
    if (gX_GUI_Dialog_Open("Quit", "Quit to desktop?", "Quit", "Cancel",
        gX_Test_DialogOnOk, NULL, gX_Test_DialogOnCancel, NULL) != 0)
    {
        gX_TraceLog(gX_LOG_INFO, "GUI DIALOG 9 FAIL: reopen rejected");
        errors++;
    }
    gX_GUI_Canvas *dialogCanvas = gX_GUI_Canvas_FromIndex(gui.dialogCanvasIndex);
    if (!dialogCanvas)
    {
        gX_TraceLog(gX_LOG_INFO, "GUI DIALOG 9 FAIL: dialog canvas missing");
        errors++;
    }
    else
    {
        gX_GUI_Canvas_Clear(dialogCanvas);
        gX_GUI_Template_Dispatch(gX_GUI_TEMPLATE_DIALOG,
            gui.dialogCanvasIndex);
        gX_GUI_Element *ok = gX_Test_DialogButton(gui.dialogCanvasIndex, "Quit");
        gX_GUI_Element_Data *okData = ok ? gX_GUI_Element_Data_Get(ok, 0) : NULL;
        if (!ok || !okData)
        {
            gX_TraceLog(gX_LOG_INFO, "GUI DIALOG 9 FAIL: OK button missing");
            errors++;
        }
        else
        {
            okData->executeAnyway = true;
            gX_GUI_Element_Update_Datas(ok);
            if (gX_Test_DialogOkCount != 0 || !gX_GUI_Dialog_IsOpen())
            {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI DIALOG 9 FAIL: OK closed during dispatch (%d open=%d)",
                    gX_Test_DialogOkCount, gX_GUI_Dialog_IsOpen());
                errors++;
            }
            gX_GUI_Dialog_FlushPending();
            if (gX_Test_DialogOkCount != 1
                || gX_Test_DialogCancelCount != 0)
            {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI DIALOG 9 FAIL: OK routed %d/%d",
                    gX_Test_DialogOkCount, gX_Test_DialogCancelCount);
                errors++;
            }
            if (gX_GUI_Dialog_IsOpen() || gX_GUI_Modal_IsOpen())
            {
                gX_TraceLog(gX_LOG_INFO, "GUI DIALOG 9 FAIL: OK did not close");
                errors++;
            }
            if (gui.focusCanvasID != 0 || gui.focusElementID != 0)
            {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI DIALOG 9 FAIL: focus not restored (%d,%d)",
                    gui.focusCanvasID, gui.focusElementID);
                errors++;
            }
        }

        gX_Test_DialogOkCount = 0;
        gX_Test_DialogCancelCount = 0;
        if (gX_GUI_Dialog_Open("Quit", "Quit to desktop?", "Quit", "Cancel",
            gX_Test_DialogOnOk, NULL, gX_Test_DialogOnCancel, NULL) != 0)
        {
            gX_TraceLog(gX_LOG_INFO, "GUI DIALOG 10 FAIL: reopen rejected");
            errors++;
        }
        dialogCanvas = gX_GUI_Canvas_FromIndex(gui.dialogCanvasIndex);
        if (!dialogCanvas)
        {
            gX_TraceLog(gX_LOG_INFO, "GUI DIALOG 10 FAIL: dialog canvas missing");
            errors++;
        }
        else
        {
            gX_GUI_Canvas_Clear(dialogCanvas);
            gX_GUI_Template_Dispatch(gX_GUI_TEMPLATE_DIALOG,
            gui.dialogCanvasIndex);
            gX_GUI_Element *cancel =
                gX_Test_DialogButton(gui.dialogCanvasIndex, "Cancel");
            gX_GUI_Element_Data *cancelData =
                cancel ? gX_GUI_Element_Data_Get(cancel, 0) : NULL;
            if (!cancel || !cancelData)
            {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI DIALOG 10 FAIL: Cancel button missing");
                errors++;
            }
            else
            {
                cancelData->executeAnyway = true;
                gX_GUI_Element_Update_Datas(cancel);
                if (gX_Test_DialogCancelCount != 0
                    || !gX_GUI_Dialog_IsOpen())
                {
                    gX_TraceLog(gX_LOG_INFO,
                        "GUI DIALOG 10 FAIL: Cancel closed during dispatch "
                        "(%d open=%d)", gX_Test_DialogCancelCount,
                        gX_GUI_Dialog_IsOpen());
                    errors++;
                }
                gX_GUI_Dialog_FlushPending();
                if (gX_Test_DialogOkCount != 0
                    || gX_Test_DialogCancelCount != 1)
                {
                    gX_TraceLog(gX_LOG_INFO,
                        "GUI DIALOG 10 FAIL: Cancel routed %d/%d",
                        gX_Test_DialogOkCount, gX_Test_DialogCancelCount);
                    errors++;
                }
                if (gX_GUI_Dialog_IsOpen() || gX_GUI_Modal_IsOpen())
                {
                    gX_TraceLog(gX_LOG_INFO,
                        "GUI DIALOG 10 FAIL: Cancel did not close");
                    errors++;
                }
            }
        }
    }
    for (gX_U32 i = 0; i < 4; i++)
    {
        gX_GUI_Canvas_Unload(&((gX_GUI_Canvas*)gui.canvases.data)[i]);
    }
    gX_Heap_DeInit(&gui.canvases);
    gX_Heap_Zero(&gui.canvases);
    gui.focusCanvasID = -1;
    gui.focusElementID = -1;
    gui.modalCanvasID = -1;
    gui.modalPreviousFocusCanvasID = -1;
    gui.modalPreviousFocusElementID = -1;
    gui.modalDismissOnOutside = false;
    gui.focusFirstPending = false;
    gui.modalDepth = 0;
    gui.dialogOpen = false;
    gui.dialogCanvasIndex = -1;
    gui.makeAmount = savedMakeAmount;
    gui.make = savedMake;
    gX_GUI_PointerCapture_Clear();
    if (errors == 0) gX_TraceLog(gX_LOG_INFO, "GUI DIALOG tests: all passed");
    return errors;
}

//opencode: GUI core audit tests (findings #2/#3/#6) — headless invariants on
//   the element heap: render-order index stability (no physical array sort),
//   removal metadata inertness, slot reuse freshness, and the shared
//   interaction-eligibility predicate.
static gX_I32 gX_Tests_GUI_CoreAudit(gX_I0) {
    gX_I32 errors = 0;
    //ai: template id 0 is the explicit empty canvas; it must be a no-op, not
    //   a warning on every startup build.
    if (gX_GUI_Template_Dispatch(0, 0) != 0) {
        gX_TraceLog(gX_LOG_INFO, "GUI core audit: empty template dispatch FAIL");
        errors++;
    }
    gX_GUI_Canvas canvas = {0};
    gX_U32 order[gX_GUI_CANVAS_DEFAULT_MAX_ELEMENTS];
    gX_U32 drawCount = 0;

    if (gX_GUI_Canvas_Load(&canvas) != 0) {
        gX_TraceLog(gX_LOG_INFO, "GUI core audit: Canvas_Load failed");
        return errors + 1;
    }

    gX_I32 sA = gX_GUI_Canvas_Add_Element(&canvas);
    gX_I32 sB = gX_GUI_Canvas_Add_Element(&canvas);
    gX_I32 sC = gX_GUI_Canvas_Add_Element(&canvas);
    if (sA != 0 || sB != 1 || sC != 2) {
        gX_TraceLog(gX_LOG_INFO, "GUI core audit: slot assignment FAIL (%d,%d,%d)", sA, sB, sC);
        errors++;
    }
    gX_GUI_Element *elems = (gX_GUI_Element*)canvas.elements.data;
    elems[0].layer = 2;
    elems[1].layer = 0;
    elems[2].layer = 1;
    elems[0].state.FOCUSABLE = true;
    elems[1].state.FOCUSABLE = true;
    elems[2].state.FOCUSABLE = true;

    //opencode: BuildDrawOrder returns stable layer order (B:0, C:1, A:2)
    //   WITHOUT permuting the owning array.
    gX_GUI_Canvas_BuildDrawOrder(&canvas, order, gX_GUI_CANVAS_DEFAULT_MAX_ELEMENTS, &drawCount);
    if (drawCount != 3 || order[0] != 1 || order[1] != 2 || order[2] != 0) {
        gX_TraceLog(gX_LOG_INFO, "GUI core audit: draw order FAIL (%u: %u,%u,%u)", drawCount, order[0], order[1], order[2]);
        errors++;
    }
    //opencode: heap identity intact — id stays aligned with the slot, meta
    //   stays aligned with the element at that slot.
    if (elems[0].id != 0 || elems[1].id != 1 || elems[2].id != 2) errors++;
    if (!canvas.elements.meta[0].USED || !canvas.elements.meta[1].USED || !canvas.elements.meta[2].USED) errors++;

    //opencode: eligibility — live+visible+enabled is eligible; hidden and
    //   disabled are not.
    if (!gX_GUI_Canvas_Element_Eligible(&canvas, 0)) errors++;
    elems[0].visible = 0;
    if (gX_GUI_Canvas_Element_Eligible(&canvas, 0)) errors++;
    elems[0].visible = 1;
    elems[0].state.DISABLED = true;
    if (gX_GUI_Canvas_Element_Eligible(&canvas, 0)) errors++;
    elems[0].state.DISABLED = false;
    if (!gX_GUI_Canvas_Element_Eligible(&canvas, 0)) errors++;

    //opencode: removal clears the full operational metadata (heap clears only
    //   USED) and the slot leaves render order; the array is never permuted.
    gX_GUI_Canvas_Remove_Element(&canvas, 1);
    if (canvas.elements.meta[1].USED) errors++;
    if (canvas.elements.meta[1].UPDATE) errors++;
    if (canvas.elements.meta[1].DRAW) errors++;
    if (elems[1].visible != 0 || elems[1].rect.width != 0.0f) {
        gX_TraceLog(gX_LOG_INFO, "GUI core audit: removed slot not zeroed (visible=%u w=%.1f)", elems[1].visible, elems[1].rect.width);
        errors++;
    }
    if (gX_GUI_Canvas_Element_Eligible(&canvas, 1)) errors++;
    gX_GUI_Canvas_BuildDrawOrder(&canvas, order, gX_GUI_CANVAS_DEFAULT_MAX_ELEMENTS, &drawCount);
    if (drawCount != 2 || order[0] != 2 || order[1] != 0) {
        gX_TraceLog(gX_LOG_INFO, "GUI core audit: order after remove FAIL (%u: %u,%u)", drawCount, order[0], order[1]);
        errors++;
    }

    //opencode: the freed slot is reused by first-empty and the replacement is
    //   fully fresh — no stale focus, defaults, or metadata from the prior
    //   occupant.
    gX_I32 sD = gX_GUI_Canvas_Add_Element(&canvas);
    if (sD != 1) {
        gX_TraceLog(gX_LOG_INFO, "GUI core audit: slot reuse FAIL (%d)", sD);
        errors++;
    }
    gX_GUI_Element *elems2 = (gX_GUI_Element*)canvas.elements.data;
    if (!canvas.elements.meta[1].USED) errors++;
    if (elems2[1].id != 1) errors++;
    if (elems2[1].state.FOCUSED) errors++;
    if (elems2[1].visible != 1) errors++;
    if (!gX_GUI_Canvas_Element_Eligible(&canvas, 1)) errors++;

    gX_GUI_Canvas_Unload(&canvas);
    if (errors == 0) gX_TraceLog(gX_LOG_INFO, "GUI core audit tests: all passed");
    return errors;
}

//opencode: transition stagger tests — per-canvas delay math
//   (headless, no frame clock needed). Callback-context coverage lives in
//   gX_Tests_GUI_CallbackContext below.
static gX_I32 gX_Tests_GUI_Transition(gX_I0)
{
    gX_I32 errors = 0;
    gX_GUI_Canvas_Transition tra = {0};
    tra.doOut = true;
    tra.doMiddle = true;
    tra.doIn = true;
    tra.out.Tseconds = 0.2f;
    tra.middle.Tseconds = 0.1f;
    tra.in.Tseconds = 0.2f;
    tra.start = (gX_F32v4){255.0f, 255.0f, 255.0f, 255.0f};
    tra.end = (gX_F32v4){0.0f, 0.0f, 0.0f, 255.0f};
    tra.easeOut = gX_EASE_LINEAR;
    tra.easeMiddle = gX_EASE_LINEAR;
    tra.easeIn = gX_EASE_LINEAR;
    tra.style = GX_GUI_TRANSITION_STYLE_FADE;
    tra.targetColor = true;
    //opencode: total active time without stagger.
    if (gX_Test_F32_Delta(gX_GUI_Transition_TotalSeconds(&tra), 0.5f) > 0.001f)
    {
        gX_TraceLog(gX_LOG_INFO, "GUI TRANS 1 FAIL: total %f", (double)gX_GUI_Transition_TotalSeconds(&tra));
        errors++;
    }
    gX_F32v4 c = {0, 0, 0, 0};
    gX_F32v2 p = {0, 0};
    gX_F32v2 s = {0, 0};
    gX_F32 a = 0.0f;
    //opencode: pre-delay clock holds the start state without finishing.
    if (gX_GUI_Transition_EvalLocal(&tra, -0.1f, &c, &p, &s, &a))
    {
        gX_TraceLog(gX_LOG_INFO, "GUI TRANS 2 FAIL: pre-start reported done");
        errors++;
    }
    if (gX_Test_F32_Delta(c.x, 255.0f) > 1.0f)
    {
        gX_TraceLog(gX_LOG_INFO, "GUI TRANS 2 FAIL: pre-start color %f", (double)c.x);
        errors++;
    }
    //opencode: mid-out lerps halfway white to black.
    if (gX_GUI_Transition_EvalLocal(&tra, 0.1f, &c, &p, &s, &a))
    {
        gX_TraceLog(gX_LOG_INFO, "GUI TRANS 3 FAIL: mid-out reported done");
        errors++;
    }
    if (gX_Test_F32_Delta(c.x, 127.5f) > 2.0f)
    {
        gX_TraceLog(gX_LOG_INFO, "GUI TRANS 3 FAIL: mid-out color %f", (double)c.x);
        errors++;
    }
    //opencode: middle holds the end color.
    if (gX_GUI_Transition_EvalLocal(&tra, 0.25f, &c, &p, &s, &a))
    {
        gX_TraceLog(gX_LOG_INFO, "GUI TRANS 4 FAIL: middle reported done");
        errors++;
    }
    if (gX_Test_F32_Delta(c.x, 0.0f) > 1.0f)
    {
        gX_TraceLog(gX_LOG_INFO, "GUI TRANS 4 FAIL: middle color %f", (double)c.x);
        errors++;
    }
    //opencode: past the end lands steady white and done.
    if (!gX_GUI_Transition_EvalLocal(&tra, 0.6f, &c, &p, &s, &a))
    {
        gX_TraceLog(gX_LOG_INFO, "GUI TRANS 5 FAIL: past-end not done");
        errors++;
    }
    if (gX_Test_F32_Delta(c.x, 255.0f) > 1.0f)
    {
        gX_TraceLog(gX_LOG_INFO, "GUI TRANS 5 FAIL: end color %f", (double)c.x);
        errors++;
    }
    //opencode: delay offsets the same curve (elapsed minus delay).
    if (gX_GUI_Transition_EvalLocal(&tra, 0.1f - 0.3f, &c, &p, &s, &a))
    {
        gX_TraceLog(gX_LOG_INFO, "GUI TRANS 6 FAIL: delayed start reported done");
        errors++;
    }
    if (!gX_GUI_Transition_EvalLocal(&tra, 0.8f - 0.3f, &c, &p, &s, &a))
    {
        gX_TraceLog(gX_LOG_INFO, "GUI TRANS 6 FAIL: delayed end not done");
        errors++;
    }
    //opencode: stagger scenario — at elapsed 0.1 the undelayed canvas is
    //   mid-out while the 0.3s-delayed canvas still holds start; at 0.8
    //   both finished, so the shared done gate may close.
    {
        gX_I1 aDone = gX_GUI_Transition_EvalLocal(&tra, 0.1f, &c, &p, &s, &a);
        gX_F32 aColor = c.x;
        gX_I1 bDone = gX_GUI_Transition_EvalLocal(&tra, 0.1f - 0.3f, &c, &p, &s, &a);
        if (aDone || bDone)
        {
            gX_TraceLog(gX_LOG_INFO, "GUI TRANS 8a FAIL: stagger mid-flight done");
            errors++;
        }
        if (gX_Test_F32_Delta(aColor, 255.0f) < 1.0f
            || gX_Test_F32_Delta(c.x, 255.0f) > 1.0f)
        {
            gX_TraceLog(gX_LOG_INFO, "GUI TRANS 8a FAIL: stagger colors %f/%f",
                (double)aColor, (double)c.x);
            errors++;
        }
        aDone = gX_GUI_Transition_EvalLocal(&tra, 0.8f, &c, &p, &s, &a);
        bDone = gX_GUI_Transition_EvalLocal(&tra, 0.8f - 0.3f, &c, &p, &s, &a);
        if (!aDone || !bDone)
        {
            gX_TraceLog(gX_LOG_INFO, "GUI TRANS 8b FAIL: stagger end not done");
            errors++;
        }
    }
    if (errors == 0) gX_TraceLog(gX_LOG_INFO, "GUI TRANS tests: all passed");
    return errors;
}

static gX_I0 gX_Test_TransitionMidCount(gX_I0 *arg) {
    if (arg) (*(gX_I32*)arg)++;
}

typedef struct gX_Test_TransitionActionCtx {
    gX_I32 count;
    gX_I32 action;
    gX_I32 replacement;
} gX_Test_TransitionActionCtx;

static gX_I0 gX_Test_TransitionActionCallback(gX_I0 *arg) {
    gX_Test_TransitionActionCtx *ctx = (gX_Test_TransitionActionCtx*)arg;
    if (!ctx) return;
    ctx->count++;
    if (ctx->action == 1) {
        gX_GUI_Transition_Clear();
    } else if (ctx->action == 2) {
        gX_GUI_Transition_Fade(0.20f, 0.10f, 0.20f,
            gX_Test_TransitionMidCount, &ctx->replacement);
    }
}

static gX_I1 gX_Test_CanvasSentinelIntact(const gX_GUI_Canvas *canvas) {
    return canvas
        && canvas->canvasHue.r == 12 && canvas->canvasHue.g == 34
        && canvas->canvasHue.b == 56 && canvas->canvasHue.a == 200
        && canvas->canvasOffset.x == 7.0f && canvas->canvasOffset.y == -5.0f
        && canvas->canvasScale.x == 0.75f && canvas->canvasScale.y == 0.5f
        && canvas->canvasAngle == 9.0f;
}

static gX_I0 gX_Test_CanvasSetSentinel(gX_GUI_Canvas *canvas) {
    if (!canvas) return;
    canvas->canvasHue = (gX_Color){12, 34, 56, 200};
    canvas->canvasOffset = (gX_F32v2){7.0f, -5.0f};
    canvas->canvasScale = (gX_F32v2){0.75f, 0.5f};
    canvas->canvasAngle = 9.0f;
}

static gX_I0 gX_Test_CanvasSetNonIdentity(gX_GUI_Canvas *canvas) {
    if (!canvas) return;
    canvas->canvasHue = (gX_Color){200, 180, 160, 220};
    canvas->canvasOffset = (gX_F32v2){11.0f, -7.0f};
    canvas->canvasScale = (gX_F32v2){0.8f, 0.6f};
    canvas->canvasAngle = 13.0f;
}

//[ai: idea=GX-I344, reason="low-level audit coverage: transition interruption, registry saturation/overlap and model/shape order/picking"]
static gX_I32 gX_Tests_GUI_AuditCoverage(gX_I0) {
    gX_I32 errors = 0;
    gX_GUI_Canvas_Transition savedTransition = gui.transition;
    gX_Heap savedCanvases = gui.canvases;
    gX_I1 savedSkip = gui.state.SKIP_TRANSITION;
    gX_I1 savedReduced = gui.style.a11y.motionReduced;
    gX_I1 savedRefresh = gui.refresh;
    gX_GUI_OcclusionCheck savedOcclusion = gui.occlusion;
    gX_Input savedInput = input;
    gX_I32 savedModal = gui.modalCanvasID;
    gX_I1 savedPtrActive = gui.pointerCaptureActive;
    gX_I32 savedPtrCanvas = gui.pointerCaptureCanvasID;
    gX_I32 savedPtrElement = gui.pointerCaptureElementID;
    gX_I32 savedFocusCanvas = gui.focusCanvasID;
    gX_I32 savedFocusElement = gui.focusElementID;

    if (gX_FrameTime_TestSimulationActive()
        || gX_GUI_Test_ScrollListRegistryCount() != 0) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI COVERAGE FAIL: fixture precondition (clock=%d registry=%u)",
            gX_FrameTime_TestSimulationActive(),
            gX_GUI_Test_ScrollListRegistryCount());
        return errors + 1;
    }
    gX_GUI_Builder_Widget_ScrollList_ResetRegistry();
    {
        gX_GUI_Canvas canvasA = {0};
        gX_GUI_Canvas canvasB = {0};
        gX_I32 scrollA[8] = {0};
        gX_I32 scrollB[8] = {0};
        gX_I32 scrollExtra = 0;
        gX_Rectangle listRect = {0, 0, 100, 100};
        gX_Rectangle thumbRect = {90, 0, 10, 20};
        gX_U32 capacity = gX_GUI_Test_ScrollListCapacity();
        if (capacity != 16) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI COVERAGE FAIL: scroll registry capacity %u != 16",
                capacity);
            errors++;
        }
        for (gX_U32 i = 0; i < 8; i++)
            gX_GUI_Test_ScrollListSeed(&canvasA, &scrollA[i], 10, 2,
                listRect, thumbRect);
        for (gX_U32 i = 0; i < 8; i++)
            gX_GUI_Test_ScrollListSeed(&canvasB, &scrollB[i], 10, 2,
                listRect, thumbRect);
        if (gX_GUI_Test_ScrollListCountForCanvas(&canvasA) != 8
            || gX_GUI_Test_ScrollListCountForCanvas(&canvasB) != 8) {
            gX_TraceLog(gX_LOG_INFO, "GUI COVERAGE FAIL: registry fill counts");
            errors++;
        }
        gX_GUI_Test_ScrollListSeed(&canvasA, &scrollExtra, 10, 2,
            listRect, thumbRect);
        if (gX_GUI_Test_ScrollListCountForCanvas(&canvasA) != 8
            || gX_GUI_Test_ScrollListTotalItems(&canvasA, &scrollExtra) != -1) {
            gX_TraceLog(gX_LOG_INFO, "GUI COVERAGE FAIL: 17th registry entry accepted");
            errors++;
        }
        gX_GUI_Test_ScrollListSeed(&canvasA, &scrollA[0], 42, 3,
            listRect, thumbRect);
        if (gX_GUI_Test_ScrollListCountForCanvas(&canvasA) != 8
            || gX_GUI_Test_ScrollListTotalItems(&canvasA, &scrollA[0]) != 42) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI COVERAGE FAIL: full-registry existing-key update");
            errors++;
        }
        gX_GUI_Builder_Widget_ScrollList_InvalidateCanvas(&canvasA);
        if (gX_GUI_Test_ScrollListCountForCanvas(&canvasA) != 0
            || gX_GUI_Test_ScrollListCountForCanvas(&canvasB) != 8) {
            gX_TraceLog(gX_LOG_INFO, "GUI COVERAGE FAIL: selective reclamation");
            errors++;
        }
        gX_GUI_Test_ScrollListSeed(&canvasA, &scrollExtra, 10, 2,
            listRect, thumbRect);
        if (gX_GUI_Test_ScrollListCountForCanvas(&canvasA) != 1
            || gX_GUI_Test_ScrollListCountForCanvas(&canvasB) != 8
            || gX_GUI_Test_ScrollListTotalItems(&canvasA, &scrollExtra) != 10) {
            gX_TraceLog(gX_LOG_INFO, "GUI COVERAGE FAIL: reclaimed slot registration");
            errors++;
        }
        gX_GUI_Builder_Widget_ScrollList_InvalidateCanvas(&canvasB);
        if (gX_GUI_Test_ScrollListCountForCanvas(&canvasB) != 0
            || gX_GUI_Test_ScrollListCountForCanvas(&canvasA) != 1) {
            gX_TraceLog(gX_LOG_INFO, "GUI COVERAGE FAIL: second-canvas reclamation");
            errors++;
        }
    }
    gX_GUI_Builder_Widget_ScrollList_ResetRegistry();

    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 2);
    gX_Heap_SetAmount(&gui.canvases, 0);
    gX_I1 heapReady = gX_Heap_Init(&gui.canvases) == 0;
    gX_I1 canvasesReady = heapReady && gX_GUI_Add_Canvas() == 0
        && gX_GUI_Add_Canvas() == 0;
    if (!canvasesReady) {
        gX_TraceLog(gX_LOG_INFO, "GUI COVERAGE FAIL: canvas setup");
        errors++;
        if (heapReady && gui.canvases.data) {
            gX_GUI_Canvas *partial = (gX_GUI_Canvas*)gui.canvases.data;
            for (gX_U32 i = 0; i < gui.canvases.amount; i++) {
                if (gui.canvases.meta && gui.canvases.meta[i].USED)
                    gX_GUI_Canvas_Unload(&partial[i]);
            }
        }
        if (heapReady && gui.canvases.state.INITIALIZED)
            gX_Heap_DeInit(&gui.canvases);
    } else {
        gX_GUI_Canvas *canvases = (gX_GUI_Canvas*)gui.canvases.data;
        gX_GUI_Canvas *canvas = &canvases[0];
        gX_GUI_Canvas *optOut = &canvases[1];
        canvas->canvasBox = (gX_Rectangle){0, 0, 400, 200};
        optOut->canvasBox = (gX_Rectangle){0, 0, 400, 200};
        canvas->buffer.loadingState.loaded = false;
        optOut->buffer.loadingState.loaded = false;
        canvas->doTransition = true;
        optOut->doTransition = false;
        gX_Test_CanvasSetSentinel(optOut);
        gui.state.SKIP_TRANSITION = false;
        gui.style.a11y.motionReduced = false;
        gui.modalCanvasID = -1;
        gui.pointerCaptureActive = false;
        gui.pointerCaptureCanvasID = -1;
        gui.pointerCaptureElementID = -1;
        input = (gX_Input){0};
        gX_FrameTime_SetSimulationOverride(0.05);

        gX_I32 midA = 0;
        gX_I32 midB = 0;
        gX_Test_CanvasSetNonIdentity(canvas);
        gX_GUI_Transition_Fade(0.20f, 0.10f, 0.20f,
            gX_Test_TransitionMidCount, &midA);
        gX_GUI_Canvas_Transition_Update(&gui.transition);
        gX_U8 firstR = canvas->canvasHue.r;
        gX_GUI_Canvas_Transition_Update(&gui.transition);
        gX_U8 secondR = canvas->canvasHue.r;
        if (firstR >= 255 || firstR == 0 || secondR >= firstR
            || midA != 0 || !gui.transition.out.execute
            || canvas->canvasOffset.x != 11.0f
            || !gX_Test_CanvasSentinelIntact(optOut)) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI COVERAGE FAIL: fade advance first=%u second=%u mid=%d",
                firstR, secondR, midA);
            errors++;
        }
        gX_GUI_Transition_Clear();
        if (canvas->canvasHue.r != 255 || canvas->canvasHue.g != 255
            || canvas->canvasHue.b != 255 || canvas->canvasHue.a != 255
            || canvas->canvasOffset.x != 11.0f
            || canvas->canvasScale.x != 0.8f || canvas->canvasAngle != 13.0f
            || !gX_Test_CanvasSentinelIntact(optOut)) {
            gX_TraceLog(gX_LOG_INFO, "GUI COVERAGE FAIL: clear restored wrong fields");
            errors++;
        }
        if (gui.transition.enabled || gui.transition.execute
            || gui.transition.setup || gui.transition.done
            || gui.transition.out.T != 0.0f
            || gui.transition.out.Tseconds != 0.0f
            || gui.transition.elapsed != 0.0f
            || gui.transition.callback != NULL
            || gX_GUI_Transition_Fade_IsActive()) {
            gX_TraceLog(gX_LOG_INFO, "GUI COVERAGE FAIL: transition clear reset");
            errors++;
        }

        gX_Test_CanvasSetNonIdentity(canvas);
        canvas->canvasOffset = (gX_F32v2){0, 0};
        canvas->canvasScale = (gX_F32v2){1, 1};
        canvas->canvasAngle = 0.0f;
        canvas->canvasHue = (gX_Color){30, 40, 50, 255};
        midA = 0;
        midB = 0;
        gX_GUI_Transition_Style(0.20f, 0.10f, 0.20f,
            GX_GUI_TRANSITION_STYLE_SKEW_SLIDE,
            gX_Test_TransitionMidCount, &midA);
        gX_GUI_Canvas_Transition_Update(&gui.transition);
        if (canvas->canvasOffset.x >= 0.0f || canvas->canvasAngle <= 0.0f
            || canvas->canvasHue.r != 30) {
            gX_TraceLog(gX_LOG_INFO, "GUI COVERAGE FAIL: skew-slide setup offset=%.2f angle=%.2f hue=%u",
                (double)canvas->canvasOffset.x, (double)canvas->canvasAngle,
                canvas->canvasHue.r);
            errors++;
        }
        gX_GUI_Transition_Fade(0.10f, 0.0f, 0.10f,
            gX_Test_TransitionMidCount, &midB);
        if (canvas->canvasOffset.x != 0.0f || canvas->canvasOffset.y != 0.0f
            || canvas->canvasAngle != 0.0f
            || canvas->canvasHue.r != 30 || canvas->canvasHue.g != 40
            || canvas->canvasHue.b != 50
            || !gX_Test_CanvasSentinelIntact(optOut) || midA != 0) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI COVERAGE FAIL: cross-style replacement restoration");
            errors++;
        }
        gX_I32 guard = 0;
        while (gX_GUI_Transition_Fade_IsActive() && guard < 32) {
            gX_GUI_Canvas_Transition_Update(&gui.transition);
            guard++;
        }
        if (guard >= 32 || midA != 0 || midB != 1
            || canvas->canvasHue.r != 255 || !gui.transition.done
            || !gX_Test_CanvasSentinelIntact(optOut)) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI COVERAGE FAIL: replacement fade completion guard=%d midA=%d midB=%d hue=%u",
                guard, midA, midB, canvas->canvasHue.r);
            errors++;
        }

        canvas->canvasHue = (gX_Color){255, 255, 255, 255};
        canvas->canvasOffset = (gX_F32v2){0, 0};
        canvas->canvasScale = (gX_F32v2){1, 1};
        canvas->canvasAngle = 0.0f;
        midA = 0;
        gX_GUI_Transition_Fade(0.10f, 0.10f, 0.10f,
            gX_Test_TransitionMidCount, &midA);
        gX_GUI_Canvas_Transition_Update(&gui.transition);
        if (midA != 0 || !gui.transition.out.execute
            || gui.transition.middle.execute || canvas->canvasHue.r == 0
            || canvas->canvasHue.r >= 255) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI COVERAGE FAIL: midpoint frame 1 mid=%d hue=%u",
                midA, canvas->canvasHue.r);
            errors++;
        }
        gX_GUI_Canvas_Transition_Update(&gui.transition);
        if (midA != 1 || gui.transition.out.execute
            || !gui.transition.middle.execute || gui.transition.in.execute
            || canvas->canvasHue.r != 0 || canvas->canvasHue.g != 0
            || canvas->canvasHue.b != 0 || canvas->canvasHue.a != 255) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI COVERAGE FAIL: midpoint frame 2 mid=%d out=%d middle=%d hue=%u",
                midA, gui.transition.out.execute,
                gui.transition.middle.execute, canvas->canvasHue.r);
            errors++;
        }
        gX_GUI_Canvas_Transition_Update(&gui.transition);
        gX_GUI_Canvas_Transition_Update(&gui.transition);
        if (midA != 1 || !gui.transition.in.execute
            || canvas->canvasHue.r != 0) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI COVERAGE FAIL: midpoint in entry mid=%d in=%d hue=%u",
                midA, gui.transition.in.execute, canvas->canvasHue.r);
            errors++;
        }
        guard = 0;
        while (gX_GUI_Transition_Fade_IsActive() && guard < 32) {
            gX_GUI_Canvas_Transition_Update(&gui.transition);
            guard++;
        }
        if (guard >= 32 || midA != 1 || canvas->canvasHue.r != 255
            || !gui.transition.done || gui.transition.executing
            || gui.transition.overrideRefresh) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI COVERAGE FAIL: midpoint fade completion mid=%d hue=%u done=%d",
                midA, canvas->canvasHue.r, gui.transition.done);
            errors++;
        }

        canvas->canvasHue = (gX_Color){255, 255, 255, 255};
        midA = 0;
        gX_GUI_Transition_Fade(0.20f, 0.05f, 0.05f,
            gX_Test_TransitionMidCount, &midA);
        guard = 0;
        while (gX_GUI_Transition_Fade_IsActive() && guard < 32) {
            gX_GUI_Canvas_Transition_Update(&gui.transition);
            if ((gui.transition.out.execute && gui.transition.out.done)
                || (gui.transition.middle.execute && gui.transition.middle.done)
                || (gui.transition.in.execute && gui.transition.in.done)) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI COVERAGE FAIL: phase execute/done boundary overlap");
                errors++;
            }
            guard++;
        }
        if (guard >= 32 || midA != 1 || !gui.transition.done) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI COVERAGE FAIL: phase boundary completion guard=%d mid=%d",
                guard, midA);
            errors++;
        }

        gX_Test_CanvasSetNonIdentity(canvas);
        midA = 0;
        gX_GUI_Transition_Fade(0.10f, 0.0f, 0.10f,
            gX_Test_TransitionMidCount, &midA);
        guard = 0;
        while (gX_GUI_Transition_Fade_IsActive() && guard < 32) {
            gX_GUI_Canvas_Transition_Update(&gui.transition);
            guard++;
        }
        if (guard >= 32 || midA != 1
            || canvas->canvasHue.r != 255 || canvas->canvasHue.g != 255
            || canvas->canvasHue.b != 255 || canvas->canvasHue.a != 255
            || canvas->canvasOffset.x != 0.0f || canvas->canvasOffset.y != 0.0f
            || canvas->canvasScale.x != 1.0f || canvas->canvasScale.y != 1.0f
            || canvas->canvasAngle != 0.0f
            || !gX_Test_CanvasSentinelIntact(optOut)) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI COVERAGE FAIL: normal completion transform reset");
            errors++;
        }

        canvas->canvasHue = (gX_Color){30, 40, 50, 255};
        canvas->canvasOffset = (gX_F32v2){11.0f, -7.0f};
        canvas->canvasScale = (gX_F32v2){0.8f, 0.6f};
        canvas->canvasAngle = 13.0f;
        midA = 0;
        gX_GUI_Transition_Slide(0.10f, 0.0f, 0.10f,
            (gX_F32v2){0, 0}, (gX_F32v2){-60, 0},
            gX_Test_TransitionMidCount, &midA);
        if (canvas->canvasHue.r != 30 || canvas->canvasHue.g != 40
            || canvas->canvasHue.b != 50
            || canvas->canvasOffset.x != 11.0f
            || canvas->canvasScale.x != 0.8f
            || canvas->canvasAngle != 13.0f
            || !gX_Test_CanvasSentinelIntact(optOut)) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI COVERAGE FAIL: completed fade clear overwrote custom visuals");
            errors++;
        }
        gX_GUI_Transition_Clear();
        if (canvas->canvasHue.r != 30 || canvas->canvasOffset.x != 11.0f
            || canvas->canvasAngle != 13.0f) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI COVERAGE FAIL: unapplied slide clear overwrote custom visuals");
            errors++;
        }

        gX_Test_CanvasSetNonIdentity(canvas);
        midA = 0;
        gui.style.a11y.motionReduced = true;
        gX_GUI_Transition_Fade(0.20f, 0.10f, 0.20f,
            gX_Test_TransitionMidCount, &midA);
        gX_Test_CanvasSetNonIdentity(canvas);
        gX_GUI_Canvas_Transition_Update(&gui.transition);
        if (gX_GUI_Transition_Fade_IsActive() || !gui.transition.done
            || gui.transition.execute || midA != 1
            || canvas->canvasHue.r != 255 || canvas->canvasHue.g != 255
            || canvas->canvasHue.b != 255 || canvas->canvasHue.a != 255
            || canvas->canvasOffset.x != 0.0f || canvas->canvasOffset.y != 0.0f
            || canvas->canvasScale.x != 1.0f || canvas->canvasScale.y != 1.0f
            || canvas->canvasAngle != 0.0f
            || !gX_Test_CanvasSentinelIntact(optOut)) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI COVERAGE FAIL: reduced-motion transition snap mid=%d hue=%u optOut=%d",
                midA, canvas->canvasHue.r,
                gX_Test_CanvasSentinelIntact(optOut));
            errors++;
        }
        gui.style.a11y.motionReduced = false;

        gX_Test_CanvasSetNonIdentity(canvas);
        gX_Test_TransitionActionCtx reducedClearCtx = {0, 1, 0};
        gX_GUI_Transition_Fade(0.20f, 0.10f, 0.20f,
            gX_Test_TransitionActionCallback, &reducedClearCtx);
        gX_GUI_Canvas_Transition_Update(&gui.transition);
        if (canvas->canvasHue.r == 255 || canvas->canvasOffset.x != 11.0f) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI COVERAGE FAIL: reduced-motion mid-toggle fixture hue=%u offset=%.1f",
                canvas->canvasHue.r, (double)canvas->canvasOffset.x);
            errors++;
        }
        gui.style.a11y.motionReduced = true;
        gX_GUI_Canvas_Transition_Update(&gui.transition);
        if (reducedClearCtx.count != 1 || gui.transition.execute
            || gui.transition.enabled || gui.transition.setup
            || canvas->canvasHue.r != 255 || canvas->canvasHue.g != 255
            || canvas->canvasHue.b != 255 || canvas->canvasHue.a != 255
            || canvas->canvasOffset.x != 0.0f || canvas->canvasOffset.y != 0.0f
            || canvas->canvasScale.x != 1.0f || canvas->canvasScale.y != 1.0f
            || canvas->canvasAngle != 0.0f
            || !gX_Test_CanvasSentinelIntact(optOut)) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI COVERAGE FAIL: reduced-motion mid-toggle clear count=%d hue=%u",
                reducedClearCtx.count, canvas->canvasHue.r);
            errors++;
        }
        gX_Test_TransitionActionCtx reducedReplaceCtx = {0, 2, 0};
        gX_GUI_Transition_Fade(0.10f, 0.0f, 0.10f,
            gX_Test_TransitionActionCallback, &reducedReplaceCtx);
        gX_GUI_Canvas_Transition_Update(&gui.transition);
        if (reducedReplaceCtx.count != 1 || reducedReplaceCtx.replacement != 0
            || !gX_GUI_Transition_Fade_IsActive()
            || gui.transition.setup || gui.transition.elapsed != 0.0f
            || gui.transition.out.Tseconds != 0.20f) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI COVERAGE FAIL: reduced-motion callback replacement count=%d repl=%d active=%d",
                reducedReplaceCtx.count, reducedReplaceCtx.replacement,
                gX_GUI_Transition_Fade_IsActive());
            errors++;
        }
        gX_GUI_Canvas_Transition_Update(&gui.transition);
        if (reducedReplaceCtx.replacement != 1 || !gui.transition.done
            || canvas->canvasHue.r != 255
            || !gX_Test_CanvasSentinelIntact(optOut)) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI COVERAGE FAIL: reduced-motion replacement completion repl=%d hue=%u",
                reducedReplaceCtx.replacement, canvas->canvasHue.r);
            errors++;
        }
        gui.style.a11y.motionReduced = false;

        canvas->canvasHue = (gX_Color){255, 255, 255, 255};
        canvas->canvasOffset = (gX_F32v2){0, 0};
        canvas->canvasScale = (gX_F32v2){1, 1};
        canvas->canvasAngle = 0.0f;
        gX_Test_TransitionActionCtx actionCtx = {0, 1, 0};
        gX_GUI_Transition_Fade(0.10f, 0.0f, 0.10f,
            gX_Test_TransitionActionCallback, &actionCtx);
        gX_GUI_Canvas_Transition_Update(&gui.transition);
        gX_GUI_Canvas_Transition_Update(&gui.transition);
        if (actionCtx.count != 1 || gui.transition.execute
            || gui.transition.executing || gui.transition.enabled
            || canvas->canvasHue.r != 255
            || !gX_Test_CanvasSentinelIntact(optOut)) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI COVERAGE FAIL: callback clear replacement count=%d exec=%d hue=%u",
                actionCtx.count, gui.transition.execute, canvas->canvasHue.r);
            errors++;
        }

        canvas->canvasHue = (gX_Color){255, 255, 255, 255};
        canvas->canvasOffset = (gX_F32v2){0, 0};
        canvas->canvasScale = (gX_F32v2){1, 1};
        canvas->canvasAngle = 0.0f;
        actionCtx = (gX_Test_TransitionActionCtx){0, 2, 0};
        gX_GUI_Transition_Fade(0.10f, 0.0f, 0.10f,
            gX_Test_TransitionActionCallback, &actionCtx);
        gX_GUI_Canvas_Transition_Update(&gui.transition);
        gX_GUI_Canvas_Transition_Update(&gui.transition);
        if (actionCtx.count != 1 || actionCtx.replacement != 0
            || !gX_GUI_Transition_Fade_IsActive()
            || gui.transition.setup || gui.transition.elapsed != 0.0f
            || gui.transition.out.Tseconds != 0.20f
            || !gX_Test_CanvasSentinelIntact(optOut)) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI COVERAGE FAIL: callback replacement state count=%d repl=%d active=%d setup=%d elapsed=%.3f",
                actionCtx.count, actionCtx.replacement,
                gX_GUI_Transition_Fade_IsActive(), gui.transition.setup,
                (double)gui.transition.elapsed);
            errors++;
        }
        guard = 0;
        while (gX_GUI_Transition_Fade_IsActive() && guard < 32) {
            gX_GUI_Canvas_Transition_Update(&gui.transition);
            guard++;
        }
        if (guard >= 32 || actionCtx.count != 1
            || actionCtx.replacement != 1 || !gui.transition.done
            || canvas->canvasHue.r != 255
            || !gX_Test_CanvasSentinelIntact(optOut)) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI COVERAGE FAIL: callback replacement completion guard=%d count=%d repl=%d",
                guard, actionCtx.count, actionCtx.replacement);
            errors++;
        }

        canvas->canvasHue = (gX_Color){255, 255, 255, 255};
        canvas->canvasOffset = (gX_F32v2){0, 0};
        canvas->canvasScale = (gX_F32v2){1, 1};
        canvas->canvasAngle = 0.0f;
        midA = 0;
        gX_GUI_Transition_Fade(0.10f, 0.20f, 0.10f,
            gX_Test_TransitionMidCount, &midA);
        gX_GUI_Canvas_Transition_Update(&gui.transition);
        gX_GUI_Canvas_Transition_Update(&gui.transition);
        gX_GUI_Canvas_Transition_Update(&gui.transition);
        if (midA != 1 || !gui.transition.middle.execute
            || canvas->canvasHue.r != 0) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI COVERAGE FAIL: mid-middle fixture mid=%d middle=%d hue=%u",
                midA, gui.transition.middle.execute, canvas->canvasHue.r);
            errors++;
        }
        gX_GUI_Transition_Clear();
        if (canvas->canvasHue.r != 255 || canvas->canvasHue.g != 255
            || canvas->canvasHue.b != 255 || canvas->canvasHue.a != 255
            || gX_GUI_Transition_Fade_IsActive()
            || !gX_Test_CanvasSentinelIntact(optOut)) {
            gX_TraceLog(gX_LOG_INFO, "GUI COVERAGE FAIL: mid-middle clear restoration");
            errors++;
        }

        gX_GUI_Builder_Widget_ScrollList_ResetRegistry();
        {
            gX_I32 scrollLow = 0;
            gX_I32 scrollHigh = 0;
            gX_I32 scrollFill[14] = {0};
            gX_Rectangle listRect = {0, 0, 100, 100};
            gX_Rectangle thumbRect = {90, 0, 10, 20};
            gX_Rectangle fillList = {300, 100, 80, 80};
            gX_Rectangle fillThumb = {370, 100, 10, 20};
            gX_GUI_Test_ScrollListSeed(optOut, &scrollHigh, 10, 2,
                listRect, thumbRect);
            gX_GUI_Test_ScrollListSeed(canvas, &scrollLow, 10, 2,
                listRect, thumbRect);
            for (gX_U32 i = 0; i < 14; i++)
                gX_GUI_Test_ScrollListSeed(optOut, &scrollFill[i], 10, 2,
                    fillList, fillThumb);
            if (gX_GUI_Test_ScrollListCountForCanvas(canvas) != 1
                || gX_GUI_Test_ScrollListCountForCanvas(optOut) != 15) {
                gX_TraceLog(gX_LOG_INFO, "GUI COVERAGE FAIL: cross-canvas overlap saturation setup");
                errors++;
            }
            scrollLow = 5;
            scrollHigh = 5;
            input = (gX_Input){0};
            input.mouse.coord = (gX_F32v2){95.0f, 10.0f};
            input.mouse.scroll = 1.0f;
            gX_GUI_ScrollList_UpdateWheel();
            if (scrollHigh != 4 || scrollLow != 5) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI COVERAGE FAIL: cross-canvas wheel low/high=%d/%d",
                    scrollLow, scrollHigh);
                errors++;
            }
            scrollLow = 0;
            scrollHigh = 0;
            input = (gX_Input){0};
            input.mouse.coord = (gX_F32v2){95.0f, 10.0f};
            input.mouse.leftButton.PRESSED = 1;
            input.mouse.leftButton.DOWN = 1;
            gX_GUI_ScrollList_UpdateDrag();
            if (!gX_GUI_Test_ScrollListDragging(optOut, &scrollHigh)
                || gX_GUI_Test_ScrollListDragging(canvas, &scrollLow)) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI COVERAGE FAIL: cross-canvas thumb capture low/high=%d/%d",
                    gX_GUI_Test_ScrollListDragging(canvas, &scrollLow),
                    gX_GUI_Test_ScrollListDragging(optOut, &scrollHigh));
                errors++;
            }
            input.mouse.leftButton.PRESSED = 0;
            input.mouse.coord = (gX_F32v2){95.0f, 90.0f};
            gX_GUI_ScrollList_UpdateDrag();
            if (scrollHigh <= 0 || scrollLow != 0
                || !gX_GUI_Test_ScrollListDragging(optOut, &scrollHigh)
                || gX_GUI_Test_ScrollListDragging(canvas, &scrollLow)) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI COVERAGE FAIL: cross-canvas drag moved low/high=%d/%d",
                    scrollLow, scrollHigh);
                errors++;
            }
            input.mouse.leftButton.DOWN = 0;
            gX_GUI_ScrollList_UpdateDrag();
            if (gX_GUI_Test_ScrollListDragging(canvas, &scrollLow)
                || gX_GUI_Test_ScrollListDragging(optOut, &scrollHigh)) {
                gX_TraceLog(gX_LOG_INFO, "GUI COVERAGE FAIL: cross-canvas drag release");
                errors++;
            }
            gX_GUI_Builder_Widget_ScrollList_InvalidateCanvas(canvas);
            gX_GUI_Test_ScrollListSeed(canvas, &scrollLow, 10, 2,
                listRect, thumbRect);
            if (gX_GUI_Test_ScrollListCountForCanvas(canvas) != 1
                || gX_GUI_Test_ScrollListCountForCanvas(optOut) != 15) {
                gX_TraceLog(gX_LOG_INFO, "GUI COVERAGE FAIL: lower-canvas rebuild saturation");
                errors++;
            }
            scrollLow = 0;
            scrollHigh = 0;
            input = (gX_Input){0};
            input.mouse.coord = (gX_F32v2){95.0f, 10.0f};
            input.mouse.leftButton.PRESSED = 1;
            input.mouse.leftButton.DOWN = 1;
            gX_GUI_ScrollList_UpdateDrag();
            if (!gX_GUI_Test_ScrollListDragging(optOut, &scrollHigh)
                || gX_GUI_Test_ScrollListDragging(canvas, &scrollLow)) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI COVERAGE FAIL: rebuilt lower canvas captured drag");
                errors++;
            }
            input.mouse.leftButton.PRESSED = 0;
            input.mouse.coord = (gX_F32v2){95.0f, 90.0f};
            gX_GUI_ScrollList_UpdateDrag();
            if (scrollHigh <= 0 || scrollLow != 0) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI COVERAGE FAIL: rebuilt lower canvas drag moved low/high=%d/%d",
                    scrollLow, scrollHigh);
                errors++;
            }
            input.mouse.leftButton.DOWN = 0;
            gX_GUI_ScrollList_UpdateDrag();

            scrollLow = 5;
            scrollHigh = 5;
            input = (gX_Input){0};
            input.mouse.coord = (gX_F32v2){95.0f, 10.0f};
            input.mouse.scroll = 1.0f;
            gui.canvases.meta[1].DRAW = false;
            gX_GUI_ScrollList_UpdateWheel();
            if (scrollLow != 4 || scrollHigh != 5) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI COVERAGE FAIL: hidden upper canvas wheel low/high=%d/%d",
                    scrollLow, scrollHigh);
                errors++;
            }
            scrollLow = 0;
            scrollHigh = 0;
            input = (gX_Input){0};
            input.mouse.coord = (gX_F32v2){95.0f, 10.0f};
            input.mouse.leftButton.PRESSED = 1;
            input.mouse.leftButton.DOWN = 1;
            gX_GUI_ScrollList_UpdateDrag();
            if (!gX_GUI_Test_ScrollListDragging(canvas, &scrollLow)
                || gX_GUI_Test_ScrollListDragging(optOut, &scrollHigh)) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI COVERAGE FAIL: hidden upper canvas drag fallback");
                errors++;
            }
            input.mouse.leftButton.PRESSED = 0;
            input.mouse.coord = (gX_F32v2){95.0f, 90.0f};
            gX_GUI_ScrollList_UpdateDrag();
            if (scrollLow <= 0 || scrollHigh != 0) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI COVERAGE FAIL: hidden upper canvas fallback move low/high=%d/%d",
                    scrollLow, scrollHigh);
                errors++;
            }
            input.mouse.leftButton.DOWN = 0;
            gX_GUI_ScrollList_UpdateDrag();
            gui.canvases.meta[1].DRAW = true;

            scrollLow = 0;
            scrollHigh = 0;
            input = (gX_Input){0};
            input.mouse.coord = (gX_F32v2){95.0f, 10.0f};
            input.mouse.leftButton.PRESSED = 1;
            input.mouse.leftButton.DOWN = 1;
            gX_GUI_ScrollList_UpdateDrag();
            if (!gX_GUI_Test_ScrollListDragging(optOut, &scrollHigh)) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI COVERAGE FAIL: active upper drag setup");
                errors++;
            }
            gX_I32 highBeforeHide = scrollHigh;
            gui.canvases.meta[1].DRAW = false;
            input.mouse.leftButton.PRESSED = 0;
            input.mouse.coord = (gX_F32v2){95.0f, 90.0f};
            gX_GUI_ScrollList_UpdateDrag();
            if (scrollHigh != highBeforeHide || scrollLow != 0
                || gX_GUI_Test_ScrollListDragging(optOut, &scrollHigh)) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI COVERAGE FAIL: hidden upper canvas kept capture");
                errors++;
            }
            gui.canvases.meta[1].DRAW = true;
            input.mouse.leftButton.DOWN = 0;
            gX_GUI_ScrollList_UpdateDrag();
            gX_GUI_Builder_Widget_ScrollList_ResetRegistry();

            gX_I32 scrollTieFirst = 0;
            gX_I32 scrollTieSecond = 0;
            gX_GUI_Test_ScrollListSeed(canvas, &scrollTieFirst, 10, 2,
                listRect, thumbRect);
            gX_GUI_Test_ScrollListSeed(canvas, &scrollTieSecond, 10, 2,
                listRect, thumbRect);
            scrollTieFirst = 5;
            scrollTieSecond = 5;
            input = (gX_Input){0};
            input.mouse.coord = (gX_F32v2){95.0f, 10.0f};
            input.mouse.scroll = 1.0f;
            gX_GUI_ScrollList_UpdateWheel();
            if (scrollTieFirst != 5 || scrollTieSecond != 4) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI COVERAGE FAIL: same-canvas wheel tie first/second=%d/%d",
                    scrollTieFirst, scrollTieSecond);
                errors++;
            }
            scrollTieFirst = 0;
            scrollTieSecond = 0;
            input = (gX_Input){0};
            input.mouse.coord = (gX_F32v2){95.0f, 10.0f};
            input.mouse.leftButton.PRESSED = 1;
            input.mouse.leftButton.DOWN = 1;
            gX_GUI_ScrollList_UpdateDrag();
            if (!gX_GUI_Test_ScrollListDragging(canvas, &scrollTieSecond)
                || gX_GUI_Test_ScrollListDragging(canvas, &scrollTieFirst)) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI COVERAGE FAIL: same-canvas drag tie capture");
                errors++;
            }
            input.mouse.leftButton.PRESSED = 0;
            input.mouse.coord = (gX_F32v2){95.0f, 90.0f};
            gX_GUI_ScrollList_UpdateDrag();
            if (scrollTieFirst != 0 || scrollTieSecond <= 0) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI COVERAGE FAIL: same-canvas drag tie moved first/second=%d/%d",
                    scrollTieFirst, scrollTieSecond);
                errors++;
            }
            input.mouse.leftButton.DOWN = 0;
            gX_GUI_ScrollList_UpdateDrag();
            gX_GUI_Builder_Widget_ScrollList_ResetRegistry();
        }

        gX_I32 adds[4];
        gX_I1 addOk = true;
        for (gX_U32 i = 0; i < 4; i++) {
            adds[i] = gX_GUI_Canvas_Add_Element(canvas);
            if (adds[i] != (gX_I32)i) addOk = false;
        }
        if (!addOk) {
            gX_TraceLog(gX_LOG_INFO, "GUI COVERAGE FAIL: model/shape element add");
            errors++;
        } else {
            gX_GUI_Element *elems = (gX_GUI_Element*)canvas->elements.data;
            gX_GUI_Element_Type types[4] = {
                gX_GUI_ELEMENT_TYPE_RECT, gX_GUI_ELEMENT_TYPE_MODEL,
                gX_GUI_ELEMENT_TYPE_SHAPE, gX_GUI_ELEMENT_TYPE_RECT };
            gX_U32 layers[4] = {1, 5, 5, 2};
            for (gX_U32 i = 0; i < 4; i++) {
                elems[i].type = types[i];
                elems[i].layer = (gX_U8)layers[i];
                elems[i].visible = 1;
                elems[i].rect = (gX_Rectangle){20, 10, 100, 60};
            }
            gX_U32 order[gX_GUI_CANVAS_DEFAULT_MAX_ELEMENTS];
            gX_U32 count = 0;
            gX_GUI_Canvas_BuildDrawOrder(canvas, order,
                gX_GUI_CANVAS_DEFAULT_MAX_ELEMENTS, &count);
            if (count != 4 || order[0] != 0 || order[1] != 3
                || order[2] != 1 || order[3] != 2) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI COVERAGE FAIL: model/shape draw order %u: %u,%u,%u,%u",
                    count, count > 0 ? order[0] : 9, count > 1 ? order[1] : 9,
                    count > 2 ? order[2] : 9, count > 3 ? order[3] : 9);
                errors++;
            }
            if (elems[0].id != 0 || elems[1].id != 1 || elems[2].id != 2
                || elems[3].id != 3) {
                gX_TraceLog(gX_LOG_INFO, "GUI COVERAGE FAIL: order permuted ids");
                errors++;
            }
            input.mouse.coord = (gX_F32v2){60.0f, 30.0f};
            gX_GUI_Test_ResolveAndPick();
            if (gui.occlusion.canvasID != 0 || gui.occlusion.elementID != 2) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI COVERAGE FAIL: shape top pick %d/%d",
                    gui.occlusion.canvasID, gui.occlusion.elementID);
                errors++;
            }
            elems[2].visible = 0;
            gX_GUI_Test_ResolveAndPick();
            if (gui.occlusion.canvasID != 0 || gui.occlusion.elementID != 1) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI COVERAGE FAIL: hidden shape fallback pick %d/%d",
                    gui.occlusion.canvasID, gui.occlusion.elementID);
                errors++;
            }
            elems[1].state.DISABLED = true;
            gX_GUI_Test_ResolveAndPick();
            if (gui.occlusion.canvasID != 0 || gui.occlusion.elementID != 3) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI COVERAGE FAIL: disabled model fallback pick %d/%d",
                    gui.occlusion.canvasID, gui.occlusion.elementID);
                errors++;
            }
        }
        for (gX_U32 i = 0; i < gui.canvases.amount; i++)
            gX_GUI_Canvas_Unload(&canvases[i]);
        gX_Heap_DeInit(&gui.canvases);
    }
    gX_FrameTime_ClearSimulationOverride();
    gX_GUI_Builder_Widget_ScrollList_ResetRegistry();
    if (gX_FrameTime_TestSimulationActive()
        || gX_GUI_Test_ScrollListRegistryCount() != 0) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI COVERAGE FAIL: fixture teardown cleanup (clock=%d registry=%u)",
            gX_FrameTime_TestSimulationActive(),
            gX_GUI_Test_ScrollListRegistryCount());
        errors++;
    }
    gX_Heap_Zero(&gui.canvases);
    gui.canvases = savedCanvases;
    gui.transition = savedTransition;
    gui.state.SKIP_TRANSITION = savedSkip;
    gui.style.a11y.motionReduced = savedReduced;
    gui.refresh = savedRefresh;
    gui.occlusion = savedOcclusion;
    input = savedInput;
    gui.modalCanvasID = savedModal;
    gui.pointerCaptureActive = savedPtrActive;
    gui.pointerCaptureCanvasID = savedPtrCanvas;
    gui.pointerCaptureElementID = savedPtrElement;
    gui.focusCanvasID = savedFocusCanvas;
    gui.focusElementID = savedFocusElement;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI AUDIT COVERAGE tests: all passed");
    return errors;
}

//[ai: idea=GX-I303, reason="regressions for outgoing input gating, toast refresh and legacy Make file helpers"]
static gX_I32 gX_Test_OutgoingClicks = 0;
static gX_I0 gX_Test_OutgoingClick(gX_I0 *arg) {
    (void)arg;
    gX_Test_OutgoingClicks++;
}

static gX_I32 gX_Tests_GUI_AuditResiduals(gX_I0)
{
    gX_I32 errors = 0;
    gX_Input savedInput = input;
    gX_GUI_Canvas_Transition savedTransition = gui.transition;
    gX_I1 savedKeyboard = gui.nativeKeyboardAllowed;
    gX_I1 savedTools = gui.toolsInputCaptured;
    gX_I1 savedFocusEnabled = gui.focusEnabled;
    gX_GUI_Canvas canvas = {0};
    if (gX_GUI_Canvas_Load(&canvas) != 0) {
        errors++;
    } else {
        canvas.canvasBox = (gX_Rectangle){0, 0, 800, 600};
        if (gX_GUI_Canvas_Add_Element(&canvas) != 0) {
            errors++;
        } else {
            gX_GUI_Element *el = (gX_GUI_Element *)canvas.elements.data;
            el->type = gX_GUI_ELEMENT_TYPE_BUTTON;
            el->rect = (gX_Rectangle){10, 10, 80, 30};
            el->visible = 1;
            el->state.FOCUSABLE = true;
            el->state.CLICKABLE_LEFT = true;
            el->state.HOVERABLE = true;
            el->state.FOCUSED = true;
            gX_GUI_OnClick(el, gX_Test_OutgoingClick, NULL);
            canvas.elements.meta[0].UPDATE = true;
            canvas.elements.meta[0].DRAW = true;
            input = (gX_Input){0};
            input.mouse.coord = (gX_F32v2){-100.0f, -100.0f};
            input.keyboard.keys[gX_KEY_ENTER].state.PRESSED = true;
            gui.nativeKeyboardAllowed = 1;
            gui.toolsInputCaptured = 0;
            gui.transition = (gX_GUI_Canvas_Transition){0};
            gui.transition.out.execute = 1;
            gX_Test_OutgoingClicks = 0;
            gX_GUI_Element_Update(el, &canvas);
            if (gX_Test_OutgoingClicks != 0 || el->state.CLICKED_LEFT) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI AUDIT RESIDUAL FAIL: outgoing keyboard activation fired");
                errors++;
            }
            input.keyboard = (gX_Input_Keyboard){0};
            input.gamepad[0].available = true;
            input.gamepad[0].buttons[gX_GAMEPAD_BUTTON_RIGHT_FACE_DOWN].PRESSED = true;
            el->state.CLICKED_LEFT = false;
            gX_Test_OutgoingClicks = 0;
            gX_GUI_Element_Update(el, &canvas);
            if (gX_Test_OutgoingClicks != 0 || el->state.CLICKED_LEFT) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI AUDIT RESIDUAL FAIL: outgoing gamepad activation fired");
                errors++;
            }
            gui.transition.out.execute = 0;
            gui.transition.in.execute = 1;
            el->state.CLICKED_LEFT = false;
            gX_Test_OutgoingClicks = 0;
            gX_GUI_Element_Update(el, &canvas);
            if (gX_Test_OutgoingClicks != 1) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI AUDIT RESIDUAL FAIL: incoming gamepad activation blocked");
                errors++;
            }
            input.gamepad[0] = (gX_Input_Gamepad){0};
            input.keyboard.keys[gX_KEY_ENTER].state.PRESSED = true;
            el->state.CLICKED_LEFT = false;
            gX_Test_OutgoingClicks = 0;
            gX_GUI_Element_Update(el, &canvas);
            if (gX_Test_OutgoingClicks != 1) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI AUDIT RESIDUAL FAIL: incoming keyboard activation blocked");
                errors++;
            }
        }
        gX_GUI_Canvas_Unload(&canvas);
    }
    input = savedInput;
    gui.transition = savedTransition;
    gui.nativeKeyboardAllowed = savedKeyboard;
    gui.toolsInputCaptured = savedTools;
    gui.focusEnabled = savedFocusEnabled;

    gui.focusEnabled = 1;
    gui.nativeKeyboardAllowed = 1;
    gui.transition = (gX_GUI_Canvas_Transition){0};
    gui.transition.out.execute = 1;
    if (gX_GUI_Test_KeyboardFocusInputAllowed()) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI AUDIT RESIDUAL FAIL: outgoing focus navigation allowed");
        errors++;
    }
    gui.transition.out.execute = 0;
    gui.transition.in.execute = 1;
    if (!gX_GUI_Test_KeyboardFocusInputAllowed()) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI AUDIT RESIDUAL FAIL: incoming focus navigation blocked");
        errors++;
    }
    gui.nativeKeyboardAllowed = 0;
    if (gX_GUI_Test_KeyboardFocusInputAllowed()) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI AUDIT RESIDUAL FAIL: captured keyboard focus navigation allowed");
        errors++;
    }
    gui.focusEnabled = savedFocusEnabled;
    gui.nativeKeyboardAllowed = savedKeyboard;
    gui.transition = savedTransition;

    if (!gX_GUI_Test_ToastNeedsRefresh(0, (const gX_I8 *)"", (const gX_I8 *)"A")
        || !gX_GUI_Test_ToastNeedsRefresh(1, (const gX_I8 *)"A", (const gX_I8 *)"B")
        || gX_GUI_Test_ToastNeedsRefresh(1, (const gX_I8 *)"B", (const gX_I8 *)"B")) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI AUDIT RESIDUAL FAIL: toast refresh decision wrong");
        errors++;
    }

    gX_Heap savedCanvases = gui.canvases;
    gX_JSON_Schema *savedSchema = json.schema;
    gX_I8 validBuf[160], missingBuf[160], badBuf[200];
    gX_Tests_TempPath("audit_legacy.json", validBuf, sizeof(validBuf));
    gX_Tests_TempPath("audit_legacy_missing.json", missingBuf, sizeof(missingBuf));
    gX_Tests_TempPath("audit_legacy_no_dir/legacy.json", badBuf, sizeof(badBuf));
    const gX_I8 *validPath = validBuf;
    const gX_I8 *missingPath = missingBuf;
    const gX_I8 *badPath = badBuf;
    remove((char *)validPath);
    remove((char *)missingPath);
    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 1);
    gX_Heap_SetAmount(&gui.canvases, 1);
    if (gX_Heap_Init(&gui.canvases) != 0) {
        errors++;
    } else {
        gX_GUI_Canvas *schemaCanvas = (gX_GUI_Canvas *)gui.canvases.data;
        if (gX_GUI_Canvas_Load(schemaCanvas) != 0) {
            errors++;
        } else {
            if (gX_GUI_Make_SaveFile(validPath, 0) != 0
                || gX_GUI_Make_LoadFile(validPath, 0) != 0) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI AUDIT RESIDUAL FAIL: valid legacy save/load failed");
                errors++;
            }
            if (gX_GUI_Make_LoadFile(missingPath, 0) == 0) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI AUDIT RESIDUAL FAIL: missing legacy load reported success");
                errors++;
            }
            if (gX_GUI_Make_SaveFile(badPath, 0) == 0) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI AUDIT RESIDUAL FAIL: failing legacy save reported success");
                errors++;
            }
            if (gX_GUI_Make_SaveFile(validPath, 0) != 0) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI AUDIT RESIDUAL FAIL: legacy save failed after error recovery");
                errors++;
            }
        }
        gX_GUI_Canvas_Unload(schemaCanvas);
        gX_Heap_DeInit(&gui.canvases);
    }
    gui.canvases = savedCanvases;
    json.schema = savedSchema;
    remove((char *)validPath);
    remove((char *)missingPath);
    if (errors == 0) {
        gX_TraceLog(gX_LOG_INFO, "GUI AUDIT RESIDUAL tests: all passed");
    }
    return errors;
}

//[ai: idea=GX-I304, reason="headless regressions for focus admission, modal identity and clip-aware picking"]
static gX_I32 gX_Test_FocusableElement(gX_GUI_Canvas *canvas)
{
    gX_I32 slot = gX_GUI_Canvas_Add_Element(canvas);
    if (slot < 0) return slot;
    gX_GUI_Element *element =
        &((gX_GUI_Element*)canvas->elements.data)[slot];
    element->visible = true;
    element->state.FOCUSABLE = true;
    return slot;
}

static gX_I32 gX_Tests_GUI_FocusModalResiduals(gX_I0)
{
    gX_I32 errors = 0;
    gX_Heap savedCanvases = gui.canvases;
    gX_I32 savedFocusCanvas = gui.focusCanvasID;
    gX_I32 savedFocusElement = gui.focusElementID;
    gX_I1 savedFocusEnabled = gui.focusEnabled;
    gX_I32 savedModalCanvas = gui.modalCanvasID;
    gX_I32 savedPrevCanvas = gui.modalPreviousFocusCanvasID;
    gX_I32 savedPrevElement = gui.modalPreviousFocusElementID;
    gX_U32 savedPrevGeneration = gui.modalPreviousFocusGeneration;
    gX_I1 savedDismiss = gui.modalDismissOnOutside;
    gX_I1 savedFirstPending = gui.focusFirstPending;
    gX_U32 savedModalDepth = gui.modalDepth;
    gX_U8 savedStack[sizeof(gui.modalStack)];
    memcpy(savedStack, gui.modalStack, sizeof(gui.modalStack));

    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 3);
    gX_Heap_SetAmount(&gui.canvases, 0);
    if (gX_Heap_Init(&gui.canvases) != 0) {
        gX_TraceLog(gX_LOG_INFO, "GUI CORE FOCUS FAIL: heap init");
        errors++;
    } else {
        for (gX_U32 i = 0; i < 3; i++) {
            if (gX_GUI_Add_Canvas() != 0) errors++;
        }
        gui.focusEnabled = true;
        gui.focusCanvasID = -1;
        gui.focusElementID = -1;
        gui.modalCanvasID = -1;
        gui.modalPreviousFocusCanvasID = -1;
        gui.modalPreviousFocusElementID = -1;
        gui.modalPreviousFocusGeneration = 0;
        gui.modalDismissOnOutside = false;
        gui.focusFirstPending = false;
        gui.modalDepth = 0;
        memset(gui.modalStack, 0, sizeof(gui.modalStack));
        gX_GUI_PointerCapture_Clear();
        gX_GUI_Canvas *canvases = (gX_GUI_Canvas*)gui.canvases.data;
        for (gX_U32 ci = 0; ci < 2; ci++) {
            for (gX_U32 ei = 0; ei < 2; ei++) {
                if (gX_Test_FocusableElement(&canvases[ci]) != (gX_I32)ei)
                    errors++;
            }
        }
        gX_GUI_Canvas *c0 = &canvases[0];
        gX_GUI_Element *e0 = &((gX_GUI_Element*)c0->elements.data)[0];
        if (!gX_GUI_Focus_Admitted(0, 0) || gX_GUI_Focus_Admitted(0, 9)
            || gX_GUI_Focus_Admitted(-1, 0) || gX_GUI_Focus_Admitted(0, -1)
            || !gX_GUI_Focus_Set(0, 1)) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE FOCUS FAIL: base admission rejected or accepted bad slot");
            errors++;
        }
        e0->visible = false;
        if (gX_GUI_Focus_Admitted(0, 0) || gX_GUI_Focus_Set(0, 0)) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE FOCUS FAIL: hidden element admitted");
            errors++;
        }
        e0->visible = true;
        c0->editLock = 1;
        if (gX_GUI_Focus_Admitted(0, 0) || gX_GUI_Focus_Set(0, 0)) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE FOCUS FAIL: locked canvas admitted focus");
            errors++;
        }
        if (!gX_GUI_Focus_Set(1, 0)) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE FOCUS FAIL: unlocked canvas focus rejected");
            errors++;
        }
        if (!gX_GUI_Test_FocusCycle(false)
            || gui.focusCanvasID != 1 || gui.focusElementID != 1) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE FOCUS FAIL: cycle next entered locked canvas (%d,%d)",
                gui.focusCanvasID, gui.focusElementID);
            errors++;
        }
        if (!gX_GUI_Test_FocusCycle(false)
            || gui.focusCanvasID != 1 || gui.focusElementID != 0) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE FOCUS FAIL: cycle wrap entered locked canvas (%d,%d)",
                gui.focusCanvasID, gui.focusElementID);
            errors++;
        }
        if (!gX_GUI_Test_FocusCycle(true)
            || gui.focusCanvasID != 1 || gui.focusElementID != 1) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE FOCUS FAIL: cycle previous entered locked canvas (%d,%d)",
                gui.focusCanvasID, gui.focusElementID);
            errors++;
        }
        c0->editLock = 0;
        if (!gX_GUI_Focus_Set(0, 1)
            || gX_GUI_Modal_Open(2, false) != 0) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE MODAL FAIL: unchanged restore setup");
            errors++;
        }
        if (gui.focusCanvasID != -1 || gui.focusElementID != -1) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE MODAL FAIL: focus not cleared on open");
            errors++;
        }
        gX_GUI_Modal_Close();
        if (gui.focusCanvasID != 0 || gui.focusElementID != 1) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE MODAL FAIL: unchanged focus not restored (%d,%d)",
                gui.focusCanvasID, gui.focusElementID);
            errors++;
        }
        if (!gX_GUI_Focus_Set(0, 1)
            || gX_GUI_Modal_Open(2, false) != 0
            || gX_GUI_Canvas_Clear(c0) != 0) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE MODAL FAIL: rebuilt underlay setup");
            errors++;
        }
        if (gX_Test_FocusableElement(c0) != 0
            || gX_Test_FocusableElement(c0) != 1) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE MODAL FAIL: rebuilt underlay add");
            errors++;
        }
        gX_GUI_Modal_Close();
        if (gui.focusCanvasID != 0 || gui.focusElementID != 0) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE MODAL FAIL: rebuilt slot restored stale identity (%d,%d)",
                gui.focusCanvasID, gui.focusElementID);
            errors++;
        }
        if (!gX_GUI_Focus_Set(0, 0)
            || gX_GUI_Modal_Open(1, false) != 0
            || !gX_GUI_Focus_Set(1, 1)
            || gX_GUI_Modal_Open(2, false) != 0
            || gX_GUI_Canvas_Clear(&canvases[1]) != 0
            || gX_Test_FocusableElement(&canvases[1]) != 0
            || gX_Test_FocusableElement(&canvases[1]) != 1) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE MODAL FAIL: nested rebuilt setup");
            errors++;
        }
        gX_GUI_Modal_Close();
        if (gui.modalCanvasID != 1
            || gui.focusCanvasID != 1 || gui.focusElementID != 0) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE MODAL FAIL: nested rebuilt slot restored stale identity (%d,%d,%d)",
                gui.modalCanvasID, gui.focusCanvasID, gui.focusElementID);
            errors++;
        }
        gX_GUI_Modal_Close();
        if (gui.modalCanvasID != -1
            || gui.focusCanvasID != 0 || gui.focusElementID != 0) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE MODAL FAIL: nested close did not restore background (%d,%d,%d)",
                gui.modalCanvasID, gui.focusCanvasID, gui.focusElementID);
            errors++;
        }
        //[ai: idea=GX-I362, reason="clipRect excludes fully clipped elements from focus admission and cycling"]
        {
            gX_GUI_Element *clip0 = &((gX_GUI_Element*)c0->elements.data)[0];
            gX_GUI_Element *clip1 = &((gX_GUI_Element*)c0->elements.data)[1];
            clip0->rect = (gX_Rectangle){10, 10, 50, 40};
            clip1->rect = (gX_Rectangle){100, 10, 50, 40};
            c0->clipRect = (gX_Rectangle){60, 0, 60, 100};
            if (gX_GUI_Focus_Admitted(0, 0) || !gX_GUI_Focus_Admitted(0, 1)
                || gX_GUI_Focus_Set(0, 0) || !gX_GUI_Focus_Set(0, 1)) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI CORE FOCUS FAIL: clip admission accepted clipped element");
                errors++;
            }
            clip1->rect = (gX_Rectangle){100, 10, 0, 40};
            if (gX_GUI_Focus_Admitted(0, 1) || gX_GUI_Focus_Set(0, 1)) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI CORE FOCUS FAIL: zero-area element admitted focus");
                errors++;
            }
            clip1->rect = (gX_Rectangle){100, 10, 50, 40};
            if (!gX_GUI_Test_FocusCycle(true)
                || gui.focusCanvasID != 1 || gui.focusElementID != 1) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI CORE FOCUS FAIL: clip cycle entered clipped element (%d,%d)",
                    gui.focusCanvasID, gui.focusElementID);
                errors++;
            }
            c0->clipRect = (gX_Rectangle){59, 0, 60, 100};
            if (!gX_GUI_Focus_Admitted(0, 0)) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI CORE FOCUS FAIL: partial clip admission rejected");
                errors++;
            }
            c0->clipRect = (gX_Rectangle){0, 20, 60, 0};
            if (gX_GUI_Focus_Admitted(0, 0) || gX_GUI_Focus_Admitted(0, 1)) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI CORE FOCUS FAIL: empty clip admitted focus");
                errors++;
            }
            c0->clipRect = (gX_Rectangle){60, 0, 60, 100};
            if (!gX_GUI_Focus_Set(0, 1)) errors++;
            c0->clipRect = (gX_Rectangle){0, 0, 60, 100};
            gX_GUI_Test_PruneClippedFocus();
            if (gui.focusCanvasID != -1 || gui.focusElementID != -1
                || clip1->state.FOCUSED) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI CORE FOCUS FAIL: clipped stale focus survived prune");
                errors++;
            }
            c0->clipRect = (gX_Rectangle){59, 0, 60, 100};
            if (!gX_GUI_Focus_Set(0, 0)) errors++;
            gX_GUI_Test_PruneClippedFocus();
            if (gui.focusCanvasID != 0 || gui.focusElementID != 0
                || !clip0->state.FOCUSED) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI CORE FOCUS FAIL: partially clipped focus pruned");
                errors++;
            }
            gX_GUI_Focus_Clear();
            c0->clipRect = (gX_Rectangle){0, 0, 0, 0};
        }
        for (gX_U32 i = 0; i < gui.canvases.amount; i++)
            gX_GUI_Canvas_Unload(&canvases[i]);
        gX_Heap_DeInit(&gui.canvases);
    }
    gX_Heap_Zero(&gui.canvases);
    gui.canvases = savedCanvases;
    gui.focusCanvasID = savedFocusCanvas;
    gui.focusElementID = savedFocusElement;
    gui.focusEnabled = savedFocusEnabled;
    gui.modalCanvasID = savedModalCanvas;
    gui.modalPreviousFocusCanvasID = savedPrevCanvas;
    gui.modalPreviousFocusElementID = savedPrevElement;
    gui.modalPreviousFocusGeneration = savedPrevGeneration;
    gui.modalDismissOnOutside = savedDismiss;
    gui.focusFirstPending = savedFirstPending;
    gui.modalDepth = savedModalDepth;
    memcpy(gui.modalStack, savedStack, sizeof(gui.modalStack));
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI CORE FOCUS MODAL tests: all passed");
    return errors;
}

static gX_I32 gX_Test_ClipPick(gX_F32 x, gX_F32 y, gX_I1 expectHit,
    const gX_I8 *label)
{
    input.mouse.coord = (gX_F32v2){x, y};
    gX_GUI_Test_ResolveAndPick();
    gX_I1 hit = (gui.occlusion.canvasID == 0 && gui.occlusion.elementID == 0);
    if (hit != expectHit) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI CORE CLIP FAIL: %s at %.1f,%.1f hit=%d want=%d",
            label, (double)x, (double)y, hit, expectHit);
        return 1;
    }
    return 0;
}

static gX_I32 gX_Tests_GUI_ClipPicking(gX_I0)
{
    gX_I32 errors = 0;
    gX_Heap savedCanvases = gui.canvases;
    gX_GUI_OcclusionCheck savedOcclusion = gui.occlusion;
    gX_F32v2 savedMouse = input.mouse.coord;
    gX_I32 savedModal = gui.modalCanvasID;
    gX_I1 savedPtrActive = gui.pointerCaptureActive;
    gX_I32 savedPtrCanvas = gui.pointerCaptureCanvasID;
    gX_I32 savedPtrElement = gui.pointerCaptureElementID;

    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 1);
    gX_Heap_SetAmount(&gui.canvases, 0);
    if (gX_Heap_Init(&gui.canvases) != 0 || gX_GUI_Add_Canvas() != 0) {
        gX_TraceLog(gX_LOG_INFO, "GUI CORE CLIP FAIL: canvas setup");
        errors++;
    } else {
        gX_GUI_Canvas *canvas = &((gX_GUI_Canvas*)gui.canvases.data)[0];
        canvas->canvasBox = (gX_Rectangle){0, 0, 200, 100};
        canvas->buffer.loadingState.loaded = true;
        canvas->buffer.width = 200;
        canvas->buffer.height = 100;
        gui.modalCanvasID = -1;
        gui.pointerCaptureActive = false;
        gui.pointerCaptureCanvasID = -1;
        gui.pointerCaptureElementID = -1;
        if (gX_GUI_Canvas_Add_Element(canvas) != 0) {
            gX_TraceLog(gX_LOG_INFO, "GUI CORE CLIP FAIL: element add");
            errors++;
        } else {
            gX_GUI_Element *element =
                &((gX_GUI_Element*)canvas->elements.data)[0];
            element->visible = true;
            element->rect = (gX_Rectangle){20, 10, 120, 60};
            canvas->clipRect = (gX_Rectangle){60, 0, 80, 100};
            errors += gX_Test_ClipPick(30, 30, false, "buffered left clip");
            errors += gX_Test_ClipPick(100, 30, true, "buffered visible center");
            errors += gX_Test_ClipPick(140, 30, false, "buffered clip right edge");
            errors += gX_Test_ClipPick(150, 30, false, "buffered right clip");
            errors += gX_Test_ClipPick(70, 5, false, "buffered above element");
            errors += gX_Test_ClipPick(70, 75, false, "buffered below element");
            element->rect = (gX_Rectangle){10, 10, 50, 40};
            canvas->clipRect = (gX_Rectangle){60, 0, 60, 100};
            errors += gX_Test_ClipPick(60, 20, false, "buffered touch clip left edge");
            element->rect = (gX_Rectangle){20, 10, 120, 60};
            canvas->clipRect = (gX_Rectangle){60, 0, 80, 100};
            element->stateRendering.RECT_SDF_SURFACE = 1;
            errors += gX_Test_ClipPick(30, 30, false, "SDF left clip");
            errors += gX_Test_ClipPick(100, 30, true, "SDF visible center");
            errors += gX_Test_ClipPick(150, 30, false, "SDF right clip");
            element->stateRendering.RECT_SDF_SURFACE = 0;
            canvas->clipRect = (gX_Rectangle){150, 0, 100, 100};
            element->rect = (gX_Rectangle){150, 0, 80, 40};
            errors += gX_Test_ClipPick(190, 20, true, "buffered in bounds");
            errors += gX_Test_ClipPick(210, 20, false, "buffered outside buffer");
            canvas->buffer.loadingState.loaded = false;
            canvas->clipRect = (gX_Rectangle){60, 0, 80, 100};
            element->rect = (gX_Rectangle){20, 10, 120, 60};
            errors += gX_Test_ClipPick(30, 30, false, "direct left clip");
            errors += gX_Test_ClipPick(100, 30, true, "direct visible center");
            errors += gX_Test_ClipPick(140, 30, false, "direct clip right edge");
            errors += gX_Test_ClipPick(150, 30, false, "direct right clip");
            element->rect = (gX_Rectangle){10, 10, 50, 40};
            canvas->clipRect = (gX_Rectangle){60, 0, 60, 100};
            errors += gX_Test_ClipPick(60, 20, false, "direct touch clip left edge");
            element->rect = (gX_Rectangle){20, 10, 120, 60};
            canvas->clipRect = (gX_Rectangle){60, 0, 80, 100};
            element->stateRendering.RECT_SDF_SURFACE = 1;
            errors += gX_Test_ClipPick(30, 30, false, "direct SDF left clip");
            errors += gX_Test_ClipPick(100, 30, true, "direct SDF visible center");
            element->stateRendering.RECT_SDF_SURFACE = 0;
            canvas->clipRect = (gX_Rectangle){0, 0, 0, 0};
            errors += gX_Test_ClipPick(30, 30, true, "direct no clip");
        }
        canvas->buffer.loadingState.loaded = false;
        gX_GUI_Canvas_Unload(canvas);
        gX_Heap_DeInit(&gui.canvases);
    }
    gX_Heap_Zero(&gui.canvases);
    gui.canvases = savedCanvases;
    gui.occlusion = savedOcclusion;
    input.mouse.coord = savedMouse;
    gui.modalCanvasID = savedModal;
    gui.pointerCaptureActive = savedPtrActive;
    gui.pointerCaptureCanvasID = savedPtrCanvas;
    gui.pointerCaptureElementID = savedPtrElement;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI CORE CLIP tests: all passed");
    return errors;
}

static gX_I32 gX_Tests_GUI_ScrollRegistry(gX_I0)
{
    gX_I32 errors = 0;
    gX_Heap savedCanvases = gui.canvases;
    gX_Input savedInput = input;
    gX_I32 savedFocusCanvas = gui.focusCanvasID;
    gX_I32 savedFocusElement = gui.focusElementID;
    gX_I32 savedModal = gui.modalCanvasID;
    gX_I32 savedPrevCanvas = gui.modalPreviousFocusCanvasID;
    gX_I32 savedPrevElement = gui.modalPreviousFocusElementID;
    gX_U32 savedPrevGeneration = gui.modalPreviousFocusGeneration;
    gX_I1 savedDismiss = gui.modalDismissOnOutside;
    gX_I1 savedFirstPending = gui.focusFirstPending;
    gX_U32 savedModalDepth = gui.modalDepth;
    gX_U8 savedStack[sizeof(gui.modalStack)];
    memcpy(savedStack, gui.modalStack, sizeof(gui.modalStack));

    gX_GUI_Builder_Widget_ScrollList_ResetRegistry();
    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 2);
    gX_Heap_SetAmount(&gui.canvases, 0);
    if (gX_Heap_Init(&gui.canvases) != 0 || gX_GUI_Add_Canvas() != 0
        || gX_GUI_Add_Canvas() != 0) {
        gX_TraceLog(gX_LOG_INFO, "GUI CORE SCROLL FAIL: canvas setup");
        errors++;
    } else {
        gX_GUI_Canvas *canvases = (gX_GUI_Canvas*)gui.canvases.data;
        gui.focusCanvasID = -1;
        gui.focusElementID = -1;
        gui.modalCanvasID = -1;
        gui.modalPreviousFocusCanvasID = -1;
        gui.modalPreviousFocusElementID = -1;
        gui.modalPreviousFocusGeneration = 0;
        gui.modalDismissOnOutside = false;
        gui.focusFirstPending = false;
        gui.modalDepth = 0;
        memset(gui.modalStack, 0, sizeof(gui.modalStack));
        gX_I32 scroll0 = 0;
        gX_I32 scroll1 = 0;
        gX_GUI_Test_ScrollListSeed(&canvases[0], &scroll0, 10, 2,
            (gX_Rectangle){0, 0, 100, 100}, (gX_Rectangle){90, 0, 10, 20});
        gX_GUI_Test_ScrollListSeed(&canvases[1], &scroll1, 10, 2,
            (gX_Rectangle){200, 200, 50, 50}, (gX_Rectangle){240, 200, 10, 20});
        if (gX_GUI_Test_ScrollListCountForCanvas(&canvases[0]) != 1
            || gX_GUI_Test_ScrollListCountForCanvas(&canvases[1]) != 1) {
            gX_TraceLog(gX_LOG_INFO, "GUI CORE SCROLL FAIL: seed count");
            errors++;
        }
        //[ai: idea=GX-I362, reason="canvas clipRect gates scroll-list wheel and thumb press hits"]
        canvases[0].clipRect = (gX_Rectangle){0, 0, 20, 20};
        scroll0 = 2;
        input = (gX_Input){0};
        input.mouse.coord = (gX_F32v2){50, 50};
        input.mouse.scroll = -1.0f;
        if (gX_GUI_ScrollList_UpdateWheel() || scroll0 != 2) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE SCROLL FAIL: clipped-away wheel moved (%d)", scroll0);
            errors++;
        }
        canvases[0].clipRect = (gX_Rectangle){40, 40, 20, 20};
        if (!gX_GUI_ScrollList_UpdateWheel() || scroll0 != 3) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE SCROLL FAIL: clipped-visible wheel blocked (%d)", scroll0);
            errors++;
        }
        canvases[0].clipRect = (gX_Rectangle){0, 20, 100, 0};
        scroll0 = 2;
        input.mouse.coord = (gX_F32v2){50, 20};
        input.mouse.scroll = -1.0f;
        if (gX_GUI_ScrollList_UpdateWheel() || scroll0 != 2) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE SCROLL FAIL: zero-height clip wheel moved (%d)", scroll0);
            errors++;
        }
        canvases[0].clipRect = (gX_Rectangle){0, 0, 50, 50};
        input.mouse.coord = (gX_F32v2){50, 25};
        if (gX_GUI_ScrollList_UpdateWheel() || scroll0 != 2) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE SCROLL FAIL: right-edge clip wheel moved (%d)", scroll0);
            errors++;
        }
        input.mouse.coord = (gX_F32v2){49, 25};
        if (!gX_GUI_ScrollList_UpdateWheel() || scroll0 != 3) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE SCROLL FAIL: inside-clip wheel blocked (%d)", scroll0);
            errors++;
        }
        canvases[0].clipRect = (gX_Rectangle){100, 0, 50, 50};
        scroll0 = 2;
        input.mouse.coord = (gX_F32v2){100, 10};
        input.mouse.scroll = -1.0f;
        if (gX_GUI_ScrollList_UpdateWheel() || scroll0 != 2) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE SCROLL FAIL: touching-clip wheel moved (%d)", scroll0);
            errors++;
        }
        canvases[0].clipRect = (gX_Rectangle){0, 0, 20, 20};
        scroll0 = 2;
        input = (gX_Input){0};
        input.mouse.coord = (gX_F32v2){95, 10};
        input.mouse.leftButton.PRESSED = 1;
        input.mouse.leftButton.DOWN = 1;
        gX_GUI_ScrollList_UpdateDrag();
        if (gX_GUI_Test_ScrollListDragging(&canvases[0], &scroll0)
            || scroll0 != 2) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE SCROLL FAIL: clipped-away thumb captured (%d)", scroll0);
            errors++;
        }
        canvases[0].clipRect = (gX_Rectangle){80, 0, 20, 20};
        input.mouse.coord = (gX_F32v2){100, 10};
        gX_GUI_ScrollList_UpdateDrag();
        if (gX_GUI_Test_ScrollListDragging(&canvases[0], &scroll0)
            || scroll0 != 2) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE SCROLL FAIL: right-edge thumb captured (%d)", scroll0);
            errors++;
        }
        canvases[0].clipRect = (gX_Rectangle){100, 0, 20, 20};
        input.mouse.coord = (gX_F32v2){100, 10};
        gX_GUI_ScrollList_UpdateDrag();
        if (gX_GUI_Test_ScrollListDragging(&canvases[0], &scroll0)
            || scroll0 != 2) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE SCROLL FAIL: touching-clip thumb captured (%d)", scroll0);
            errors++;
        }
        canvases[0].clipRect = (gX_Rectangle){80, 0, 20, 20};
        input.mouse.coord = (gX_F32v2){95, 10};
        gX_GUI_ScrollList_UpdateDrag();
        if (!gX_GUI_Test_ScrollListDragging(&canvases[0], &scroll0)
            || scroll0 != 1) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE SCROLL FAIL: clipped-visible thumb blocked (%d, dragging=%d)",
                scroll0, gX_GUI_Test_ScrollListDragging(&canvases[0], &scroll0));
            errors++;
        }
        input.mouse.leftButton.DOWN = 0;
        gX_GUI_ScrollList_UpdateDrag();
        if (gX_GUI_Test_ScrollListDragging(&canvases[0], &scroll0)) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE SCROLL FAIL: clipped thumb release kept capture");
            errors++;
        }
        canvases[0].clipRect = (gX_Rectangle){0, 0, 0, 0};
        scroll0 = 0;
        input = (gX_Input){0};
        input.mouse.coord = (gX_F32v2){95, 10};
        input.mouse.leftButton.PRESSED = 1;
        input.mouse.leftButton.DOWN = 1;
        gX_GUI_ScrollList_UpdateDrag();
        if (!gX_GUI_Test_ScrollListDragging(&canvases[0], &scroll0)
            || scroll0 != 1) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE SCROLL FAIL: drag start (%d, dragging=%d)",
                scroll0, gX_GUI_Test_ScrollListDragging(&canvases[0], &scroll0));
            errors++;
        }
        input.mouse.leftButton.PRESSED = 0;
        input.mouse.coord = (gX_F32v2){95, 90};
        gX_I32 beforeModal = scroll0;
        if (gX_GUI_Modal_Open(1, false) != 0) errors++;
        gX_GUI_ScrollList_UpdateDrag();
        if (scroll0 != beforeModal
            || gX_GUI_Test_ScrollListDragging(&canvases[0], &scroll0)) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE SCROLL FAIL: modal did not cancel underlying drag (%d/%d)",
                scroll0, beforeModal);
            errors++;
        }
        input.mouse.coord = (gX_F32v2){50, 50};
        input.mouse.scroll = 1.0f;
        if (gX_GUI_ScrollList_UpdateWheel() || scroll0 != beforeModal) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE SCROLL FAIL: modal allowed underlying wheel");
            errors++;
        }
        gX_GUI_Modal_Close();
        input.mouse.scroll = 0.0f;
        input.mouse.coord = (gX_F32v2){95, 10};
        input.mouse.leftButton.PRESSED = 1;
        input.mouse.leftButton.DOWN = 1;
        gX_GUI_ScrollList_UpdateDrag();
        gX_I32 afterRestart = scroll0;
        input.mouse.leftButton.PRESSED = 0;
        input.mouse.coord = (gX_F32v2){95, 90};
        gX_GUI_ScrollList_UpdateDrag();
        if (scroll0 <= afterRestart) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE SCROLL FAIL: drag did not resume after modal (%d/%d)",
                scroll0, afterRestart);
            errors++;
        }
        gX_GUI_Builder_Widget_ScrollList_InvalidateCanvas(&canvases[1]);
        if (gX_GUI_Test_ScrollListCountForCanvas(&canvases[1]) != 0
            || gX_GUI_Test_ScrollListCountForCanvas(&canvases[0]) != 1) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE SCROLL FAIL: per-canvas invalidation wrong");
            errors++;
        }
        gX_GUI_Canvas_Clear(&canvases[0]);
        if (gX_GUI_Test_ScrollListCountForCanvas(&canvases[0]) != 0) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE SCROLL FAIL: canvas clear kept registry entry");
            errors++;
        }
        input.mouse.coord = (gX_F32v2){95, 90};
        gX_I32 frozen = scroll0;
        gX_GUI_ScrollList_UpdateDrag();
        if (scroll0 != frozen
            || gX_GUI_Test_ScrollListDragging(&canvases[0], &scroll0)) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE SCROLL FAIL: cleared canvas kept drag state");
            errors++;
        }
        //[ai: idea=GX-I335, reason="rebuild preserves active scrollbar capture while teardown and release cancel it"]
        input.mouse.leftButton.PRESSED = 0;
        input.mouse.leftButton.DOWN = 0;
        gX_GUI_ScrollList_UpdateDrag();
        if (gX_GUI_Test_ScrollListDragging(&canvases[0], &scroll0)) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE SCROLL FAIL: release kept drag state");
            errors++;
        }
        gX_GUI_Test_ScrollListSeed(&canvases[0], &scroll0, 10, 2,
            (gX_Rectangle){0, 0, 100, 100}, (gX_Rectangle){90, 0, 10, 20});
        scroll0 = 0;
        input.mouse.coord = (gX_F32v2){95, 10};
        input.mouse.leftButton.PRESSED = 1;
        input.mouse.leftButton.DOWN = 1;
        gX_GUI_ScrollList_UpdateDrag();
        input.mouse.leftButton.PRESSED = 0;
        input.mouse.coord = (gX_F32v2){95, 90};
        gX_GUI_ScrollList_UpdateDrag();
        gX_GUI_Canvas_Clear(&canvases[0]);
        gX_GUI_Test_ScrollListSeed(&canvases[0], &scroll0, 10, 2,
            (gX_Rectangle){0, 0, 100, 100}, (gX_Rectangle){90, 0, 10, 20});
        if (!gX_GUI_Test_ScrollListDragging(&canvases[0], &scroll0)
            || gX_GUI_Test_ScrollListCountForCanvas(&canvases[0]) != 1) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE SCROLL FAIL: rebuild lost drag capture");
            errors++;
        }
        scroll0 = 0;
        input.mouse.coord = (gX_F32v2){95, 95};
        gX_GUI_ScrollList_UpdateDrag();
        if (scroll0 <= 0) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE SCROLL FAIL: dragged list did not move after rebuild (%d)",
                scroll0);
            errors++;
        }
        gX_GUI_Canvas_Unload(&canvases[0]);
        if (gX_GUI_Test_ScrollListCountForCanvas(&canvases[0]) != 0) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE SCROLL FAIL: canvas unload kept registry entry");
            errors++;
        }
        gX_GUI_Test_ScrollListSeed(&canvases[0], &scroll0, 10, 2,
            (gX_Rectangle){0, 0, 100, 100}, (gX_Rectangle){90, 0, 10, 20});
        if (gX_GUI_Test_ScrollListDragging(&canvases[0], &scroll0)) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE SCROLL FAIL: unload did not cancel active drag");
            errors++;
        }
        gX_GUI_Canvas_Unload(&canvases[1]);
        gX_Heap_DeInit(&gui.canvases);
    }
    gX_GUI_Builder_Widget_ScrollList_ResetRegistry();
    gX_Heap_Zero(&gui.canvases);
    gui.canvases = savedCanvases;
    input = savedInput;
    gui.focusCanvasID = savedFocusCanvas;
    gui.focusElementID = savedFocusElement;
    gui.modalCanvasID = savedModal;
    gui.modalPreviousFocusCanvasID = savedPrevCanvas;
    gui.modalPreviousFocusElementID = savedPrevElement;
    gui.modalPreviousFocusGeneration = savedPrevGeneration;
    gui.modalDismissOnOutside = savedDismiss;
    gui.focusFirstPending = savedFirstPending;
    gui.modalDepth = savedModalDepth;
    memcpy(gui.modalStack, savedStack, sizeof(gui.modalStack));
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI CORE SCROLL tests: all passed");
    return errors;
}

#if gX_ENABLE_RENDERER == 1
static gX_I32 gX_Tests_GUI_RendererDirectOrder(gX_I0)
{
    gX_I32 errors = 0;
    gX_Heap savedCanvases = gui.canvases;
    gX_I1 savedShowMenu = gui.state.SHOW_MENU;
    gX_I32 savedMenu = gui.menuCanvasIndex;
    gX_I32 savedModal = gui.modalCanvasID;

    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 3);
    gX_Heap_SetAmount(&gui.canvases, 0);
    if (gX_Heap_Init(&gui.canvases) != 0 || gX_GUI_Add_Canvas() != 0
        || gX_GUI_Add_Canvas() != 0 || gX_GUI_Add_Canvas() != 0) {
        gX_TraceLog(gX_LOG_INFO, "GUI CORE DIRECT FAIL: canvas setup");
        errors++;
    } else {
        gX_U32 order[2] = {99, 99};
        gui.menuCanvasIndex = 0;
        gui.state.SHOW_MENU = true;
        gui.modalCanvasID = -1;
        if (gX_GUI_Test_RendererDirectOrder(order, 2) != 1
            || order[0] != 0) {
            gX_TraceLog(gX_LOG_INFO, "GUI CORE DIRECT FAIL: menu only");
            errors++;
        }
        gui.modalCanvasID = 2;
        order[0] = 99;
        order[1] = 99;
        if (gX_GUI_Test_RendererDirectOrder(order, 2) != 2
            || order[0] != 0 || order[1] != 2) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE DIRECT FAIL: modal not drawn above menu (%u:%u,%u)",
                gX_GUI_Test_RendererDirectOrder(order, 2), order[0], order[1]);
            errors++;
        }
        gui.modalCanvasID = 0;
        order[0] = 99;
        order[1] = 99;
        if (gX_GUI_Test_RendererDirectOrder(order, 2) != 1
            || order[0] != 0) {
            gX_TraceLog(gX_LOG_INFO, "GUI CORE DIRECT FAIL: menu modal duplicated");
            errors++;
        }
        gui.state.SHOW_MENU = false;
        gui.modalCanvasID = -1;
        order[0] = 99;
        order[1] = 99;
        if (gX_GUI_Test_RendererDirectOrder(order, 2) != 1
            || order[0] != 0) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CORE DIRECT FAIL: fading menu not drawn");
            errors++;
        }
        gui.canvases.meta[0].DRAW = false;
        order[0] = 99;
        order[1] = 99;
        if (gX_GUI_Test_RendererDirectOrder(order, 2) != 0) {
            gX_TraceLog(gX_LOG_INFO, "GUI CORE DIRECT FAIL: hidden scene drew");
            errors++;
        }
        gui.modalCanvasID = 2;
        order[0] = 99;
        order[1] = 99;
        if (gX_GUI_Test_RendererDirectOrder(order, 2) != 1
            || order[0] != 2) {
            gX_TraceLog(gX_LOG_INFO, "GUI CORE DIRECT FAIL: renderer dialog bare");
            errors++;
        }
        gX_GUI_Canvas *canvases = (gX_GUI_Canvas*)gui.canvases.data;
        gui.canvases.meta[2].DRAW = false;
        order[0] = 99;
        order[1] = 99;
        if (gX_GUI_Test_RendererDirectOrder(order, 2) != 0) {
            gX_TraceLog(gX_LOG_INFO, "GUI CORE DIRECT FAIL: non-DRAW modal drawn");
            errors++;
        }
        for (gX_U32 i = 0; i < gui.canvases.amount; i++)
            gX_GUI_Canvas_Unload(&canvases[i]);
        gX_Heap_DeInit(&gui.canvases);
    }
    gX_Heap_Zero(&gui.canvases);
    gui.canvases = savedCanvases;
    gui.state.SHOW_MENU = savedShowMenu;
    gui.menuCanvasIndex = savedMenu;
    gui.modalCanvasID = savedModal;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI CORE RENDERER DIRECT tests: all passed");
    return errors;
}
#endif

//opencode: owner-scoped callback contexts (GUI audit finding 4) — the widget
//   callback argument lives in the owning element's data module, so two
//   elements never alias and a partial canvas refresh cannot invalidate it.
//   Also asserts that plain gX_GUI_OnClick keeps arbitrary external userData.
static gX_I32 gX_Test_CtxProbe = -1;
static gX_I0 gX_Test_CtxCallback(gX_I0 *arg) {
    if (arg) gX_Test_CtxProbe = *(gX_I32*)arg;
}
static gX_I1 gX_Test_CtxOwnerDataPassed = false;
static gX_I0 gX_Test_CtxOwnerDataCallback(gX_I0 *arg) {
    gX_GUI_Element_Data *data = (gX_GUI_Element_Data*)arg;
    gX_Test_CtxOwnerDataPassed = data
        && strcmp(data->format, "owner-script.as") == 0
        && strcmp((gX_I8*)data->callbackCtx.bytes, "OwnerHandler") == 0;
}

static gX_I32 gX_Tests_GUI_CallbackContext(gX_I0)
{
    gX_I32 errors = 0;
    gX_GUI_Canvas canvas = {0};
    gX_I32 ctxA = 111;
    gX_I32 ctxB = 222;
    gX_I32 external = 333;

    if (gX_GUI_Canvas_Load(&canvas) != 0) return errors + 1;
    gX_GUI_Canvas_Add_Element(&canvas);
    gX_GUI_Canvas_Add_Element(&canvas);
    gX_GUI_Canvas_Add_Element(&canvas);
    gX_GUI_Canvas_Add_Element(&canvas);
    gX_GUI_Element *elems = (gX_GUI_Element*)canvas.elements.data;

    if (!gX_GUI_OnClick_Context(&elems[0], gX_Test_CtxCallback, &ctxA, sizeof(ctxA))) errors++;
    if (!gX_GUI_OnClick_Context(&elems[1], gX_Test_CtxCallback, &ctxB, sizeof(ctxB))) errors++;

    gX_GUI_Element_Data *dA = gX_GUI_Element_Data_Get(&elems[0], 0);
    gX_GUI_Element_Data *dB = gX_GUI_Element_Data_Get(&elems[1], 0);
    if (!dA || !dB)
    {
        gX_TraceLog(gX_LOG_INFO, "GUI CTX FAIL: data module missing");
        errors++;
    }
    else
    {
        if (!dA->usesCallbackContext || !dB->usesCallbackContext) errors++;
        if (dA->funcPtrArg != NULL || dB->funcPtrArg != NULL) errors++;
        if (*(gX_I32*)dA->callbackCtx.bytes != 111 || *(gX_I32*)dB->callbackCtx.bytes != 222)
        {
            gX_TraceLog(gX_LOG_INFO, "GUI CTX FAIL: context bytes not copied");
            errors++;
        }
        // mutate A — B must be untouched (independent owner storage)
        *(gX_I32*)dA->callbackCtx.bytes = -7;
        if (*(gX_I32*)dB->callbackCtx.bytes != 222) errors++;
        // execute: the resolved inline context reaches the callback
        dA->executeAnyway = true;
        gX_Test_CtxProbe = -1;
        gX_GUI_Element_Update_Datas(&elems[0]);
        if (gX_Test_CtxProbe != -7)
        {
            gX_TraceLog(gX_LOG_INFO, "GUI CTX FAIL: A callback got %d", gX_Test_CtxProbe);
            errors++;
        }
        dB->executeAnyway = true;
        gX_Test_CtxProbe = -1;
        gX_GUI_Element_Update_Datas(&elems[1]);
        if (gX_Test_CtxProbe != 222) errors++;
    }

    // arbitrary external userData still routes through funcPtrArg
    if (!gX_GUI_OnClick_Context(&elems[2], gX_Test_CtxCallback, &ctxA, sizeof(ctxA))) errors++;
    gX_GUI_OnClick(&elems[2], gX_Test_CtxCallback, &external);
    gX_GUI_Element_Data *dC = gX_GUI_Element_Data_Get(&elems[2], 0);
    if (!dC)
    {
        errors++;
    }
    else
    {
        if (dC->usesCallbackContext) errors++;
        if (dC->funcPtrArg != &external) errors++;
        dC->executeAnyway = true;
        gX_Test_CtxProbe = -1;
        gX_GUI_Element_Update_Datas(&elems[2]);
        if (gX_Test_CtxProbe != 333) errors++;
    }

    //opencode: owner-data callbacks receive their live module at execution
    //   time, keeping references valid when the data heap reallocates.
    const gX_I8 ownerHandler[] = "OwnerHandler";
    gX_Test_CtxOwnerDataPassed = false;
    if (!gX_GUI_OnClick_Context(&elems[3], gX_Test_CtxOwnerDataCallback,
        ownerHandler, sizeof(ownerHandler))) errors++;
    gX_GUI_Element_Data *dD = gX_GUI_Element_Data_Get(&elems[3], 0);
    if (!dD) {
        errors++;
    } else {
        snprintf(dD->format, sizeof(dD->format), "%s", "owner-script.as");
        dD->callbackReceivesOwnerData = true;
        dD->executeAnyway = true;
        gX_GUI_Element_Update_Datas(&elems[3]);
        if (!gX_Test_CtxOwnerDataPassed) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CTX FAIL: owner callback did not receive its module");
            errors++;
        }
    }

    gX_GUI_Canvas_Unload(&canvas);
    if (errors == 0) gX_TraceLog(gX_LOG_INFO, "GUI callback context tests: all passed");
    return errors;
}

//opencode: partial-rebuild coverage (GUI audit coverage gap 1) — refreshing
//   one canvas must leave another canvas's owner-scoped callback contexts
//   untouched, and repeated refreshes must hand each rebuilt element its own
//   fresh context. The Clear + rebuild body mirrors the per-canvas branch of
//   gX_GUI_Update_Refresh.
static gX_I32 gX_Tests_GUI_CallbackRebuild(gX_I0)
{
    gX_I32 errors = 0;
    gX_GUI_Canvas canvasA = {0};
    gX_GUI_Canvas canvasB = {0};
    gX_I32 ctxA = 111;
    gX_I32 ctxB = 222;
    gX_I32 ctxA2 = 333;
    gX_U8 snapshotB[gX_GUI_ELEMENT_CALLBACK_CTX_MAX] = {0};
    gX_GUI_Element *elemsA = NULL;
    gX_GUI_Element *elemsB = NULL;
    gX_GUI_Element_Data *dataB = NULL;

    if (gX_GUI_Canvas_Load(&canvasA) != 0 || gX_GUI_Canvas_Load(&canvasB) != 0) {
        return errors + 1;
    }

    // baseline: each canvas carries its own context on its own element
    gX_GUI_Canvas_Add_Element(&canvasA);
    gX_GUI_Canvas_Add_Element(&canvasB);
    elemsA = (gX_GUI_Element *)canvasA.elements.data;
    elemsB = (gX_GUI_Element *)canvasB.elements.data;
    if (!gX_GUI_OnClick_Context(&elemsA[0], gX_Test_CtxCallback, &ctxA, sizeof(ctxA))
        || !gX_GUI_OnClick_Context(&elemsB[0], gX_Test_CtxCallback, &ctxB, sizeof(ctxB))) {
        gX_TraceLog(gX_LOG_INFO, "GUI CTX REBUILD FAIL: context attach rejected");
        errors++;
    }
    dataB = gX_GUI_Element_Data_Get(&elemsB[0], 0);
    if (!dataB) {
        gX_GUI_Canvas_Unload(&canvasA);
        gX_GUI_Canvas_Unload(&canvasB);
        return errors + 1;
    }
    memcpy(snapshotB, dataB->callbackCtx.bytes, sizeof(snapshotB));

    for (gX_I32 round = 0; round < 3; round++) {
        gX_I32 ctxNow = (round % 2 == 0) ? ctxA2 : ctxA;
        gX_GUI_Element_Data *dataA = NULL;

        // refresh canvas A only: clear it, rebuild one element with a fresh
        // context (mirrors gX_GUI_Update_Refresh for a single canvas)
        if (gX_GUI_Canvas_Clear(&canvasA) != 0) {
            errors++;
            break;
        }
        if (gX_GUI_Canvas_Add_Element(&canvasA) < 0) {
            gX_TraceLog(gX_LOG_INFO, "GUI CTX REBUILD %i FAIL: element add rejected", round);
            errors++;
            break;
        }
        elemsA = (gX_GUI_Element *)canvasA.elements.data;
        gX_GUI_OnClick_Context(&elemsA[0], gX_Test_CtxCallback, &ctxNow, sizeof(ctxNow));

        // canvas B was not refreshed: same module, same context bytes, still
        // fires its own callback with its own context
        dataB = gX_GUI_Element_Data_Get(&elemsB[0], 0);
        if (!dataB || !dataB->usesCallbackContext
            || dataB->funcPtr != gX_Test_CtxCallback
            || dataB->funcPtrArg != NULL
            || memcmp(dataB->callbackCtx.bytes, snapshotB, sizeof(snapshotB)) != 0) {
            gX_TraceLog(gX_LOG_INFO, "GUI CTX REBUILD %i FAIL: untouched canvas was reset", round);
            errors++;
        } else {
            dataB->executeAnyway = true;
            gX_Test_CtxProbe = -1;
            gX_GUI_Element_Update_Datas(&elemsB[0]);
            if (gX_Test_CtxProbe != ctxB) {
                gX_TraceLog(gX_LOG_INFO, "GUI CTX REBUILD %i FAIL: B fired %d",
                    round, gX_Test_CtxProbe);
                errors++;
            }
        }

        // A's rebuilt element fires the fresh context, not B's stale one
        dataA = gX_GUI_Element_Data_Get(&elemsA[0], 0);
        if (!dataA) {
            errors++;
        } else {
            dataA->executeAnyway = true;
            gX_Test_CtxProbe = -1;
            gX_GUI_Element_Update_Datas(&elemsA[0]);
            if (gX_Test_CtxProbe != ctxNow) {
                gX_TraceLog(gX_LOG_INFO, "GUI CTX REBUILD %i FAIL: A fired %d",
                    round, gX_Test_CtxProbe);
                errors++;
            }
        }
    }

    gX_GUI_Canvas_Unload(&canvasA);
    gX_GUI_Canvas_Unload(&canvasB);
    if (errors == 0) gX_TraceLog(gX_LOG_INFO, "GUI partial rebuild context tests: all passed");
    return errors;
}

//opencode: generation identity coverage — a reused element heap slot must not
//   satisfy a handle captured for its previous occupant.
static gX_I32 gX_Tests_GUI_ElementGeneration(gX_I0)
{
    gX_I32 errors = 0;
    gX_I32 firstIndex = -1;
    gX_I32 reusedIndex = -1;
    gX_U32 firstGeneration = 0;
    gX_GUI_Canvas canvas = {0};
    gX_GUI_Element *elements = NULL;

    if (gX_GUI_Canvas_Load(&canvas) != 0) return 1;
    firstIndex = gX_GUI_Canvas_Add_Element(&canvas);
    if (firstIndex < 0) {
        gX_GUI_Canvas_Unload(&canvas);
        return 1;
    }
    elements = (gX_GUI_Element *)canvas.elements.data;
    firstGeneration = elements[firstIndex].generation;
    if (firstGeneration == 0 || elements[firstIndex].id != (gX_U32)firstIndex) errors++;
    if (gX_GUI_Canvas_Remove_Element(&canvas, (gX_U32)firstIndex) != 0) errors++;
    reusedIndex = gX_GUI_Canvas_Add_Element(&canvas);
    elements = (gX_GUI_Element *)canvas.elements.data;
    if (reusedIndex != firstIndex) errors++;
    if (reusedIndex >= 0 && elements[reusedIndex].generation == firstGeneration) errors++;
    if (reusedIndex >= 0 && elements[reusedIndex].id != (gX_U32)reusedIndex) errors++;
    gX_GUI_Canvas_Unload(&canvas);
    if (errors == 0) gX_TraceLog(gX_LOG_INFO, "GUI element generation tests: all passed");
    return errors;
}

//opencode: editor identity coverage — the GUI editor's selection and slider
//   handles carry canvas + slot + generation, so an external target rebuild
//   that recycles slots must never let the editor alias a different element
//   (audit finding 11 / gate gap: editor selection after an external rebuild).
extern gX_I0 gX_GUI_Editor_Selection_Set(gX_I32 elementIndex);
extern gX_GUI_Element *gX_GUI_Editor_Selection_Resolve(gX_I0);
extern gX_I0 *gX_GUI_Editor_Field_Resolve(gX_I32 canvasIndex,
    gX_U32 elementIndex, gX_U32 generation, gX_U32 field);

static gX_I32 gX_Tests_GUI_EditorIdentity(gX_I0) {
    gX_I32 errors = 0;
    gX_I32 canvasIndex = 0;
    gX_GUI_Canvas *canvas = 0;
    gX_GUI_Element *elements = 0;
    gX_U32 firstGeneration = 0;
    gX_I8 savedTarget[32] = {0};
    const gX_I8 *savedTargetEnv = getenv("GX_GUI_EDITOR_TARGET");

    if (savedTargetEnv) strncpy(savedTarget, savedTargetEnv, sizeof(savedTarget) - 1);
    //opencode: isolated heap like the interaction tests — the global canvas
    //   heap is free between GUI test groups.
    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 4);
    gX_Heap_SetAmount(&gui.canvases, 0);
    if (gX_Heap_Init(&gui.canvases) != 0) {
        gX_TraceLog(gX_LOG_INFO, "EDITOR 0 FAIL: canvas heap init failed");
        return 1;
    }
    if (gX_GUI_Add_Canvas() != 0) {
        gX_TraceLog(gX_LOG_INFO, "EDITOR 0 FAIL: canvas add rejected");
        errors++;
        goto editorIdentityCleanup;
    }
    canvas = gX_GUI_Canvas_FromIndex(canvasIndex);
    setenv("GX_GUI_EDITOR_TARGET", "0", 1);

    for (gX_U32 i = 0; i < 3; i++) {
        if (gX_GUI_Canvas_Add_Element(canvas) < 0) {
            gX_TraceLog(gX_LOG_INFO, "EDITOR 0 FAIL: element add rejected");
            errors++;
        }
    }
    elements = (gX_GUI_Element *)canvas->elements.data;
    firstGeneration = elements[1].generation;

    // 1. the selection resolves to the exact element while generations match
    gX_GUI_Editor_Selection_Set(1);
    if (gX_GUI_Editor_Selection_Resolve() != &elements[1]) {
        gX_TraceLog(gX_LOG_INFO, "EDITOR 1 FAIL: selection did not resolve");
        errors++;
    }

    // 2. external rebuild: every slot is recycled with a fresh generation
    for (gX_U32 i = 0; i < 3; i++) {
        if (gX_GUI_Canvas_Remove_Element(canvas, i) != 0) {
            gX_TraceLog(gX_LOG_INFO, "EDITOR 0 FAIL: element remove %u rejected", i);
            errors++;
        }
    }
    for (gX_U32 i = 0; i < 3; i++) {
        if (gX_GUI_Canvas_Add_Element(canvas) < 0) {
            gX_TraceLog(gX_LOG_INFO, "EDITOR 0 FAIL: element re-add %u rejected", i);
            errors++;
        }
    }
    elements = (gX_GUI_Element *)canvas->elements.data;
    if (elements[1].generation == firstGeneration) {
        gX_TraceLog(gX_LOG_INFO, "EDITOR 2 FAIL: recycled slot kept its generation");
        errors++;
    }
    if (gX_GUI_Editor_Selection_Resolve() != 0) {
        gX_TraceLog(gX_LOG_INFO, "EDITOR 3 FAIL: stale selection aliased the recycled slot");
        errors++;
    }

    // 3. the slider field handle obeys the same generation contract
    if (gX_GUI_Editor_Field_Resolve(canvasIndex, 1, firstGeneration, 0) != 0) {
        gX_TraceLog(gX_LOG_INFO, "EDITOR 4 FAIL: stale field handle survived");
        errors++;
    }
    if (gX_GUI_Editor_Field_Resolve(canvasIndex, 1, elements[1].generation, 0)
        != &elements[1].rect.x) {
        gX_TraceLog(gX_LOG_INFO, "EDITOR 5 FAIL: fresh field handle did not resolve");
        errors++;
    }
    if (gX_GUI_Editor_Field_Resolve(canvasIndex, 1, elements[1].generation, 99) != 0) {
        gX_TraceLog(gX_LOG_INFO, "EDITOR 6 FAIL: unknown field id resolved");
        errors++;
    }

    // 4. a removed slot dies without reuse; out-of-range selections are rejected
    gX_GUI_Editor_Selection_Set(2);
    if (gX_GUI_Editor_Selection_Resolve() != &elements[2]) {
        gX_TraceLog(gX_LOG_INFO, "EDITOR 7 FAIL: fresh selection did not resolve");
        errors++;
    }
    if (gX_GUI_Canvas_Remove_Element(canvas, 2) != 0) {
        gX_TraceLog(gX_LOG_INFO, "EDITOR 0 FAIL: slot 2 remove rejected");
        errors++;
    }
    if (gX_GUI_Editor_Selection_Resolve() != 0) {
        gX_TraceLog(gX_LOG_INFO, "EDITOR 8 FAIL: removed slot resolved");
        errors++;
    }
    gX_GUI_Editor_Selection_Set(99);
    if (gX_GUI_Editor_Selection_Resolve() != 0) {
        gX_TraceLog(gX_LOG_INFO, "EDITOR 9 FAIL: out-of-range selection resolved");
        errors++;
    }

    gX_GUI_Canvas_Unload(canvas);
editorIdentityCleanup:
    if (savedTargetEnv) setenv("GX_GUI_EDITOR_TARGET", savedTarget, 1);
    else unsetenv("GX_GUI_EDITOR_TARGET");
    gX_Heap_DeInit(&gui.canvases);
    gX_Heap_Zero(&gui.canvases);
    if (errors == 0) gX_TraceLog(gX_LOG_INFO, "GUI editor identity tests: all passed");
    return errors;
}

static gX_GUI_Element *gX_Test_FindClickElement(gX_GUI_Canvas *canvas,
    gX_GUI_ClickCallback callback, gX_GUI_Element_Data **dataOut)
{
    if (!canvas || !canvas->elements.data || !callback) return NULL;
    gX_GUI_Element *elements = (gX_GUI_Element*)canvas->elements.data;
    for (gX_U32 i = 0; i < canvas->elements.amount; i++) {
        if (!canvas->elements.meta || !canvas->elements.meta[i].USED) continue;
        for (gX_U32 d = 0; d < elements[i].datas.amount; d++) {
            gX_GUI_Element_Data *data = gX_GUI_Element_Data_Get(&elements[i], d);
            if (!data || !data->isFunctionPtr || data->funcPtr != callback) continue;
            if (dataOut) *dataOut = data;
            return &elements[i];
        }
    }
    return NULL;
}

static gX_U32 gX_Test_CanvasLiveElements(gX_GUI_Canvas *canvas)
{
    gX_U32 live = 0;
    if (!canvas || !canvas->elements.meta) return 0;
    for (gX_U32 i = 0; i < canvas->elements.amount; i++) {
        if (canvas->elements.meta[i].USED) live++;
    }
    return live;
}

static gX_F32 *gX_Test_ResolveSliderTarget = NULL;
static gX_I32 gX_Test_ResolveSliderCalls = 0;
static gX_I0 *gX_Test_SliderResolver(gX_GUI_Element_Data *data,
    gX_GUI_Element *element)
{
    (void)data;
    (void)element;
    gX_Test_ResolveSliderCalls++;
    return gX_Test_ResolveSliderTarget;
}

//[ai: idea=GX-I307, reason="headless regressions for deferred lab teardown and resolver-checked keyboard sliders"]
static gX_I32 gX_Tests_GUI_TemplateSafety(gX_I0)
{
    gX_I32 errors = 0;
    gX_Heap savedCanvases = gui.canvases;
    gX_I32 savedAuditTemplate = gui.auditTemplateID;
    gX_I32 savedFocusCanvas = gui.focusCanvasID;
    gX_I32 savedFocusElement = gui.focusElementID;
    gX_I1 savedMake = gui.make;
    gX_U32 savedMakeAmount = gui.makeAmount;
    gX_I8 savedMakeToken[sizeof(gui.makeToken)];
    gX_I8 savedCanvasToken[sizeof(gui.canvasToken)];
    memcpy(savedMakeToken, gui.makeToken, sizeof(gui.makeToken));
    memcpy(savedCanvasToken, gui.canvasToken, sizeof(gui.canvasToken));

    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 3);
    gX_Heap_SetAmount(&gui.canvases, 0);
    if (gX_Heap_Init(&gui.canvases) != 0 || gX_GUI_Add_Canvas() != 0
        || gX_GUI_Add_Canvas() != 0 || gX_GUI_Add_Canvas() != 0) {
        gX_TraceLog(gX_LOG_INFO, "TEMPLATE SAFETY FAIL: canvas setup");
        errors++;
    } else {
        if (gX_guiTemplateCount == 0) gX_GUI_Template_InitRegistry();
        gX_GUI_Canvas *canvases = (gX_GUI_Canvas*)gui.canvases.data;
        for (gX_U32 i = 0; i < 3; i++) {
            canvases[i].canvasBox = (gX_Rectangle){0, 0, 1024, 768};
        }
        gui.focusCanvasID = -1;
        gui.focusElementID = -1;
        gX_I32 labIDs[2] = {gX_GUI_TEMPLATE_MATERIALSLAB,
            gX_GUI_TEMPLATE_SHADERLAB};
        for (gX_U32 li = 0; li < 2; li++) {
            gX_I32 labID = labIDs[li];
            gX_GUI_Canvas *lab = &canvases[2];
            gX_GUI_Canvas_Clear(lab);
            lab->templateID = gX_GUI_TEMPLATE_NULL;
            gui.canvases.meta[2].UPDATE = true;
            gui.canvases.meta[2].DRAW = true;
            gui.auditTemplateID = labID;
            if (gX_GUI_Template_Dispatch(labID, 2) != 0
                || lab->templateID != labID
                || gX_Test_CanvasLiveElements(lab) == 0) {
                gX_TraceLog(gX_LOG_INFO,
                    "TEMPLATE SAFETY FAIL: lab %d did not build", labID);
                errors++;
                continue;
            }
            gX_GUI_Element_Data *backData = NULL;
            gX_GUI_Element *back = gX_Test_FindClickElement(lab,
                gX_GUI_Template_Lab_Back, &backData);
            if (!back || !backData) {
                gX_TraceLog(gX_LOG_INFO,
                    "TEMPLATE SAFETY FAIL: lab %d Back missing", labID);
                errors++;
                continue;
            }
            backData->executeAnyway = true;
            gX_GUI_Element_Update_Datas(back);
            if (lab->templateID != labID
                || gX_Test_CanvasLiveElements(lab) == 0
                || gui.auditTemplateID != labID
                || !gui.canvases.meta[2].UPDATE || !gui.canvases.meta[2].DRAW
                || !backData->execute.done) {
                gX_TraceLog(gX_LOG_INFO,
                    "TEMPLATE SAFETY FAIL: lab %d cleared during callback (template=%d live=%u audit=%d upd=%d draw=%d done=%d)",
                    labID, lab->templateID, gX_Test_CanvasLiveElements(lab),
                    gui.auditTemplateID, gui.canvases.meta[2].UPDATE,
                    gui.canvases.meta[2].DRAW, backData->execute.done);
                errors++;
            }
            gX_GUI_Template_Lab_FlushPending();
            if (lab->templateID != gX_GUI_TEMPLATE_NULL
                || gX_Test_CanvasLiveElements(lab) != 0
                || gui.auditTemplateID != -1
                || gui.canvases.meta[2].UPDATE || gui.canvases.meta[2].DRAW
                || !canvases[0].refresh) {
                gX_TraceLog(gX_LOG_INFO,
                    "TEMPLATE SAFETY FAIL: lab %d deferred flush incomplete (template=%d live=%u audit=%d upd=%d draw=%d titleRefresh=%d)",
                    labID, lab->templateID, gX_Test_CanvasLiveElements(lab),
                    gui.auditTemplateID, gui.canvases.meta[2].UPDATE,
                    gui.canvases.meta[2].DRAW, canvases[0].refresh);
                errors++;
            }
        }
        {
            gX_GUI_Canvas *lab = &canvases[2];
            gX_GUI_Canvas_Clear(lab);
            gui.canvases.meta[2].UPDATE = true;
            gui.canvases.meta[2].DRAW = true;
            gui.auditTemplateID = gX_GUI_TEMPLATE_SHADERLAB;
            canvases[0].refresh = false;
            if (gX_GUI_Template_Dispatch(gX_GUI_TEMPLATE_SHADERLAB, 2) != 0
                || !gX_GUI_Handle_Back()) {
                gX_TraceLog(gX_LOG_INFO,
                    "TEMPLATE SAFETY FAIL: Back navigation did not queue close");
                errors++;
            }
            if (lab->templateID != gX_GUI_TEMPLATE_SHADERLAB) {
                gX_TraceLog(gX_LOG_INFO,
                    "TEMPLATE SAFETY FAIL: Back navigation closed synchronously");
                errors++;
            }
            gX_GUI_Template_Lab_FlushPending();
            if (lab->templateID != gX_GUI_TEMPLATE_NULL
                || gX_Test_CanvasLiveElements(lab) != 0
                || !canvases[0].refresh) {
                gX_TraceLog(gX_LOG_INFO,
                    "TEMPLATE SAFETY FAIL: Back navigation flush incomplete");
                errors++;
            }
        }
        {
            gX_GUI_Canvas *lab = &canvases[2];
            gX_GUI_Canvas_Clear(lab);
            gui.canvases.meta[2].UPDATE = true;
            gui.canvases.meta[2].DRAW = true;
            gui.auditTemplateID = gX_GUI_TEMPLATE_MATERIALSLAB;
            if (gX_GUI_Template_Dispatch(gX_GUI_TEMPLATE_MATERIALSLAB, 2) != 0) {
                errors++;
            } else {
                gX_GUI_Element_Data *backData = NULL;
                gX_GUI_Element *back = gX_Test_FindClickElement(lab,
                    gX_GUI_Template_Lab_Back, &backData);
                if (!back || !backData) {
                    errors++;
                } else {
                    backData->executeAnyway = true;
                    gX_GUI_Element_Update_Datas(back);
                }
            }
            gX_U32 staleGeneration = lab->buildGeneration;
            gX_GUI_Canvas_Clear(lab);
            gui.canvases.meta[2].UPDATE = true;
            gui.canvases.meta[2].DRAW = true;
            gui.auditTemplateID = gX_GUI_TEMPLATE_MATERIALSLAB;
            if (gX_GUI_Template_Dispatch(gX_GUI_TEMPLATE_MATERIALSLAB, 2) != 0
                || lab->buildGeneration == staleGeneration) {
                errors++;
            }
            gX_U32 freshAmount = gX_Test_CanvasLiveElements(lab);
            gX_GUI_Template_Lab_FlushPending();
            if (lab->templateID != gX_GUI_TEMPLATE_MATERIALSLAB
                || gX_Test_CanvasLiveElements(lab) != freshAmount
                || gui.auditTemplateID != gX_GUI_TEMPLATE_MATERIALSLAB) {
                gX_TraceLog(gX_LOG_INFO,
                    "TEMPLATE SAFETY FAIL: stale lab close replaced/cleared new lab");
                errors++;
            }
            gX_GUI_Canvas_Clear(lab);
            lab->templateID = gX_GUI_TEMPLATE_NULL;
            gui.auditTemplateID = -1;
        }
        for (gX_U32 i = 0; i < 3; i++) {
            gX_GUI_Canvas_Unload(&canvases[i]);
        }
        gX_Heap_DeInit(&gui.canvases);

        {
            gX_GUI_Canvas canvas = {0};
            if (gX_GUI_Canvas_Load(&canvas) != 0
                || gX_GUI_Canvas_Add_Element(&canvas) != 0) {
                errors++;
            } else {
                gX_GUI_Element *slider =
                    &((gX_GUI_Element*)canvas.elements.data)[0];
                slider->type = gX_GUI_ELEMENT_TYPE_SLIDER;
                slider->rect = (gX_Rectangle){0, 0, 100, 10};
                slider->state.FOCUSABLE = true;
                gX_GUI_Element_Add_Data(slider);
                gX_GUI_Element_Data *data =
                    gX_GUI_Element_Data_Get(slider, 0);
                if (!data) {
                    errors++;
                } else {
                    gX_F32 target = 5.0f;
                    gX_F32 decoy = 77.0f;
                    data->usePotentio = true;
                    data->dst.datatype = gX_DATATYPE_F32;
                    data->resolveDstPtr = gX_Test_SliderResolver;
                    data->potentio.min.y = 0.0f;
                    data->potentio.max.y = 10.0f;
                    data->potentio.min.x = 0.0f;
                    data->potentio.max.x = 100.0f;
                    data->dst.ptr = &decoy;
                    gX_Test_ResolveSliderTarget = &target;
                    gX_Test_ResolveSliderCalls = 0;
                    gX_GUI_Test_FocusAdjustSlider(slider, 1, false);
                    if (gX_Test_ResolveSliderCalls != 1
                        || target != 5.5f || decoy != 77.0f
                        || data->dst.ptr != &target
                        || data->potentio.reg.x != 55.0f) {
                        gX_TraceLog(gX_LOG_INFO,
                            "TEMPLATE SAFETY FAIL: resolver adjustment wrong target=%.2f decoy=%.2f calls=%d",
                            (double)target, (double)decoy,
                            gX_Test_ResolveSliderCalls);
                        errors++;
                    }
                    gX_Test_ResolveSliderTarget = NULL;
                    gX_Test_ResolveSliderCalls = 0;
                    data->dst.ptr = &decoy;
                    gX_F32 frozen = target;
                    gX_GUI_Test_FocusAdjustSlider(slider, -1, false);
                    if (gX_Test_ResolveSliderCalls != 1
                        || target != frozen || decoy != 77.0f
                        || data->dst.ptr != NULL) {
                        gX_TraceLog(gX_LOG_INFO,
                            "TEMPLATE SAFETY FAIL: stale resolver wrote cached target");
                        errors++;
                    }
                    gX_Test_ResolveSliderTarget = &target;
                    target = 9.8f;
                    gX_GUI_Test_FocusAdjustSlider(slider, 1, true);
                    if (target != 10.0f || data->potentio.reg.x != 100.0f) {
                        errors++;
                    }
                    target = 0.2f;
                    gX_GUI_Test_FocusAdjustSlider(slider, -1, false);
                    if (target != 0.0f || data->potentio.reg.x != 0.0f) {
                        errors++;
                    }
                    gX_Test_ResolveSliderTarget = NULL;
                }
                gX_GUI_Canvas_Unload(&canvas);
            }
        }
    }
    gX_GUI_Template_Lab_FlushPending();
    gX_Heap_Zero(&gui.canvases);
    gui.canvases = savedCanvases;
    gui.auditTemplateID = savedAuditTemplate;
    gui.focusCanvasID = savedFocusCanvas;
    gui.focusElementID = savedFocusElement;
    gui.make = savedMake;
    gui.makeAmount = savedMakeAmount;
    memcpy(gui.makeToken, savedMakeToken, sizeof(gui.makeToken));
    memcpy(gui.canvasToken, savedCanvasToken, sizeof(gui.canvasToken));
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI template safety tests: all passed");
    return errors;
}

//[ai: idea=GX-I309, reason="headless regressions for ThemLab sample truthfulness and token contrast"]
static gX_GUI_Element *gX_Test_FindTextElement(gX_GUI_Canvas *canvas,
    const gX_I8 *text, gX_I1 prefix)
{
    if (!canvas || !canvas->elements.data || !canvas->elements.meta || !text)
        return NULL;
    gX_GUI_Element *elements = (gX_GUI_Element*)canvas->elements.data;
    for (gX_U32 i = 0; i < canvas->elements.amount; i++) {
        if (!canvas->elements.meta[i].USED) continue;
        for (gX_U32 t = 0; t < elements[i].texts.amount; t++) {
            gX_GUI_Element_Text *textData =
                gX_GUI_Element_Text_Get(&elements[i], t);
            if (!textData) continue;
            if (prefix) {
                if (strncmp((const char *)textData->text, (const char *)text,
                        strlen((const char *)text)) == 0)
                    return &elements[i];
            } else if (strcmp((const char *)textData->text,
                    (const char *)text) == 0) {
                return &elements[i];
            }
        }
    }
    return NULL;
}

static gX_F32 gX_Test_ColorLuminance(gX_Color color)
{
    gX_F32 channels[3] = {
        color.r / 255.0f, color.g / 255.0f, color.b / 255.0f
    };
    for (gX_I32 i = 0; i < 3; i++) {
        channels[i] = channels[i] <= 0.04045f
            ? channels[i] / 12.92f
            : powf((channels[i] + 0.055f) / 1.055f, 2.4f);
    }
    return 0.2126f * channels[0] + 0.7152f * channels[1]
        + 0.0722f * channels[2];
}

static gX_F32 gX_Test_Contrast(gX_Color a, gX_Color b)
{
    gX_F32 la = gX_Test_ColorLuminance(a);
    gX_F32 lb = gX_Test_ColorLuminance(b);
    if (la < lb) {
        gX_F32 swap = la;
        la = lb;
        lb = swap;
    }
    return (la + 0.05f) / (lb + 0.05f);
}

static gX_I1 gX_Test_InvokeClickElement(gX_GUI_Element *element)
{
    if (!element) return false;
    gX_GUI_Element_Data *data = gX_GUI_Element_Data_Get(element, 0);
    if (!data || !data->isFunctionPtr || !data->funcPtr) return false;
    gX_I0 *arg = data->funcPtrArg;
    if (data->usesCallbackContext) {
        arg = data->callbackReceivesOwnerData
            ? (gX_I0 *)data : (gX_I0 *)data->callbackCtx.bytes;
    }
    data->funcPtr(arg);
    return true;
}

static gX_I32 gX_Tests_GUI_ThemLabSamples(gX_I0)
{
    gX_I32 errors = 0;
    gX_Heap savedCanvases = gui.canvases;
    gX_I1 savedFocusFirst = gui.focusFirstPending;
    gX_I1 savedToastShow = gui.state.SHOW_MSG;
    gX_I8 savedToast[sizeof(gui.state.toastMessage)];
    memcpy(savedToast, gui.state.toastMessage, sizeof(savedToast));
    gX_GUI_Template_ThemLab_ResetState();
    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 1);
    gX_Heap_SetAmount(&gui.canvases, 0);
    if (gX_Heap_Init(&gui.canvases) != 0 || gX_GUI_Add_Canvas() != 0) {
        gX_TraceLog(gX_LOG_INFO, "THEMLAB SAMPLES FAIL: canvas setup");
        errors++;
    } else {
        gX_GUI_Canvas *canvas = (gX_GUI_Canvas*)gui.canvases.data;
        canvas->canvasBox = (gX_Rectangle){0, 0, 1024, 768};
        gui.canvases.meta[0].UPDATE = true;
        gui.canvases.meta[0].DRAW = true;
        if (gX_GUI_Template_Dispatch(gX_GUI_TEMPLATE_THEMLAB, 0) != 0) {
            gX_TraceLog(gX_LOG_INFO, "THEMLAB SAMPLES FAIL: template build");
            errors++;
        } else {
            const gX_I8 *previewLabels[3] = {
                "RESUME", "RUN DEMO", "LOAD SAVE"
            };
            for (gX_I32 i = 0; i < 3; i++) {
                gX_GUI_Element *preview =
                    gX_Test_FindTextElement(canvas, previewLabels[i], false);
                if (!preview || preview->state.FOCUSABLE
                    || preview->state.CLICKABLE_LEFT
                    || preview->state.PRESSABLE_LEFT) {
                    gX_TraceLog(gX_LOG_INFO,
                        "THEMLAB SAMPLES FAIL: preview '%s' still interactive",
                        previewLabels[i]);
                    errors++;
                }
            }
            if (!gX_Test_FindTextElement(canvas,
                    (const gX_I8 *)"Button samples (preview only)", false)) {
                gX_TraceLog(gX_LOG_INFO,
                    "THEMLAB SAMPLES FAIL: preview-only button heading missing");
                errors++;
            }
            gX_GUI_Element *play =
                gX_Test_FindTextElement(canvas, (const gX_I8 *)"PLAY", false);
            if (!gX_Test_InvokeClickElement(play)) {
                gX_TraceLog(gX_LOG_INFO,
                    "THEMLAB SAMPLES FAIL: PLAY sample missing callback");
                errors++;
            }
            gX_GUI_Canvas_Clear(canvas);
            canvas->templateID = gX_GUI_TEMPLATE_NULL;
            gui.canvases.meta[0].UPDATE = true;
            gui.canvases.meta[0].DRAW = true;
            if (gX_GUI_Template_Dispatch(gX_GUI_TEMPLATE_THEMLAB, 0) != 0
                || !gX_Test_FindTextElement(canvas,
                    (const gX_I8 *)"Button sample: PLAY (preview only)", false)) {
                gX_TraceLog(gX_LOG_INFO,
                    "THEMLAB SAMPLES FAIL: PLAY sample result not observable");
                errors++;
            }
            gX_GUI_Element *toast =
                gX_Test_FindTextElement(canvas, (const gX_I8 *)"TOAST", false);
            if (!toast
                || gX_Test_FindTextElement(canvas, (const gX_I8 *)"APPLY", false)) {
                gX_TraceLog(gX_LOG_INFO,
                    "THEMLAB SAMPLES FAIL: toast demo label missing");
                errors++;
            }
            gui.state.SHOW_MSG = false;
            gui.state.toastMessage[0] = '\0';
            if (!gX_Test_InvokeClickElement(toast)
                || !gui.state.SHOW_MSG
                || strcmp((const char *)gui.state.toastMessage,
                    "Toast demo (preview only)") != 0) {
                gX_TraceLog(gX_LOG_INFO,
                    "THEMLAB SAMPLES FAIL: toast demo claimed a committed change");
                errors++;
            }
            gX_GUI_Element *dialog =
                gX_Test_FindTextElement(canvas, (const gX_I8 *)"DIALOG", false);
            gX_GUI_Element_Data *dialogData = dialog
                ? gX_GUI_Element_Data_Get(dialog, 0) : NULL;
            if (!dialog || !dialog->state.FOCUSABLE
                || !dialog->state.CLICKABLE_LEFT || !dialogData
                || !dialogData->funcPtr) {
                gX_TraceLog(gX_LOG_INFO,
                    "THEMLAB SAMPLES FAIL: reset dialog sample lost");
                errors++;
            }

            gX_GUI_Element *tabContent = gX_Test_FindTextElement(canvas,
                (const gX_I8 *)"[tokens content]", false);
            gX_GUI_Element_Text *tabText = tabContent
                ? gX_GUI_Element_Text_Get(tabContent, 0) : NULL;
            if (!tabContent || !tabText
                || !gX_Tests_ColorEquals(tabContent->color,
                    gui.style.a11y.surfaceSunken)
                || !gX_Tests_ColorEquals(tabText->color,
                    gui.style.a11y.textOnSunken)) {
                gX_TraceLog(gX_LOG_INFO,
                    "THEMLAB SAMPLES FAIL: tab content contrast tokens wrong");
                errors++;
            }
            const gX_I8 *tabLabels[3] = {
                "design", "tokens", "export"
            };
            for (gX_I32 i = 0; i < 3; i++) {
                gX_GUI_Element *tab =
                    gX_Test_FindTextElement(canvas, tabLabels[i], false);
                gX_GUI_Element_Text *text = tab
                    ? gX_GUI_Element_Text_Get(tab, 0) : NULL;
                if (!tab || !text
                    || gX_Test_Contrast(tab->color, text->color) < 4.5f) {
                    gX_TraceLog(gX_LOG_INFO,
                        "THEMLAB SAMPLES FAIL: tab '%s' contrast", tabLabels[i]);
                    errors++;
                }
            }
            gX_GUI_Element *progress =
                gX_Test_FindTextElement(canvas, (const gX_I8 *)"73%", false);
            gX_GUI_Element_Text *progressText = progress
                ? gX_GUI_Element_Text_Get(progress, 0) : NULL;
            if (!progress || !progressText
                || !gX_Tests_ColorEquals(progressText->color,
                    gui.style.a11y.textOnCanvas)
                || gX_Test_Contrast(gui.style.a11y.surfaceOverlay,
                    progressText->color) < 4.5f) {
                gX_TraceLog(gX_LOG_INFO,
                    "THEMLAB SAMPLES FAIL: progress percentage contrast");
                errors++;
            }
            const gX_I8 *readoutPrefixes[3] = { "ink ", "accent ", "cell " };
            for (gX_I32 i = 0; i < 3; i++) {
                gX_GUI_Element *readout = gX_Test_FindTextElement(canvas,
                    readoutPrefixes[i], true);
                gX_GUI_Element_Text *text = readout
                    ? gX_GUI_Element_Text_Get(readout, 0) : NULL;
                if (!readout || !text
                    || !gX_Tests_ColorEquals(text->color,
                        gui.style.a11y.textOnSunken)
                    || gX_Test_Contrast(gui.style.a11y.surfaceSunken,
                        text->color) < 4.5f) {
                    gX_TraceLog(gX_LOG_INFO,
                        "THEMLAB SAMPLES FAIL: readout '%s' contrast",
                        readoutPrefixes[i]);
                    errors++;
                }
            }
            const gX_I8 *swatches[3] = { "ink", "accent", "lattice" };
            for (gX_I32 i = 0; i < 3; i++) {
                gX_GUI_Element *swatch =
                    gX_Test_FindTextElement(canvas, swatches[i], false);
                gX_GUI_Element_Text *text = swatch
                    ? gX_GUI_Element_Text_Get(swatch, 0) : NULL;
                if (!swatch || !text
                    || gX_Test_Contrast(swatch->color, text->color) < 4.5f) {
                    gX_TraceLog(gX_LOG_INFO,
                        "THEMLAB SAMPLES FAIL: swatch '%s' contrast %f",
                        swatches[i], (double)(swatch && text
                            ? gX_Test_Contrast(swatch->color, text->color) : 0.0f));
                    errors++;
                }
            }
            gX_GUI_Element *hero =
                gX_Test_FindTextElement(canvas, (const gX_I8 *)"hero band", false);
            gX_GUI_Element_Text *heroText = hero
                ? gX_GUI_Element_Text_Get(hero, 0) : NULL;
            if (!hero || !heroText
                || gX_Test_Contrast(gui.style.blueprint.accentColor,
                    heroText->color) < 4.5f) {
                gX_TraceLog(gX_LOG_INFO,
                    "THEMLAB SAMPLES FAIL: hero band label contrast");
                errors++;
            }
            const gX_I8 *surfaces[4] = {
                "canvas", "raised", "overlay", "sunken"
            };
            for (gX_I32 i = 0; i < 4; i++) {
                gX_GUI_Element *chip =
                    gX_Test_FindTextElement(canvas, surfaces[i], false);
                gX_GUI_Element_Text *text = chip
                    ? gX_GUI_Element_Text_Get(chip, 0) : NULL;
                if (!chip || !text
                    || gX_Test_Contrast(chip->color, text->color) < 4.5f) {
                    gX_TraceLog(gX_LOG_INFO,
                        "THEMLAB SAMPLES FAIL: surface '%s' contrast",
                        surfaces[i]);
                    errors++;
                }
            }
        }
        gX_GUI_Canvas_Unload(canvas);
        gX_Heap_DeInit(&gui.canvases);
    }
    gX_GUI_Template_ThemLab_ResetState();
    gui.state.SHOW_MSG = savedToastShow;
    memcpy(gui.state.toastMessage, savedToast, sizeof(savedToast));
    gui.focusFirstPending = savedFocusFirst;
    gX_Heap_Zero(&gui.canvases);
    gui.canvases = savedCanvases;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "THEMLAB sample/contrast tests: all passed");
    return errors;
}

//[ai: idea=GX-I310, reason="headless regressions for GuiEditor live-list paging, labels and target geometry bounds"]
static gX_I32 gX_Tests_GUI_EditorList(gX_I0)
{
    gX_I32 errors = 0;
    gX_Heap savedCanvases = gui.canvases;
    gX_I32 savedFocusCanvas = gui.focusCanvasID;
    gX_I32 savedFocusElement = gui.focusElementID;
    gX_I8 savedTarget[32] = {0};
    const gX_I8 *savedTargetEnv = getenv("GX_GUI_EDITOR_TARGET");
    if (savedTargetEnv)
        strncpy(savedTarget, savedTargetEnv, sizeof(savedTarget) - 1);
    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 3);
    gX_Heap_SetAmount(&gui.canvases, 0);
    if (gX_Heap_Init(&gui.canvases) != 0 || gX_GUI_Add_Canvas() != 0
        || gX_GUI_Add_Canvas() != 0 || gX_GUI_Add_Canvas() != 0) {
        gX_TraceLog(gX_LOG_INFO, "EDITOR LIST FAIL: canvas setup");
        errors++;
    } else {
        if (gX_guiTemplateCount == 0) gX_GUI_Template_InitRegistry();
        gX_GUI_Canvas *canvases = (gX_GUI_Canvas*)gui.canvases.data;
        gX_GUI_Canvas *target = &canvases[0];
        gX_GUI_Canvas *editor = &canvases[2];
        for (gX_U32 i = 0; i < 3; i++)
            canvases[i].canvasBox = (gX_Rectangle){0, 0, 1024, 768};
        target->canvasBox = (gX_Rectangle){0, 0, 800, 600};
        gui.focusCanvasID = -1;
        gui.focusElementID = -1;
        for (gX_U32 i = 0; i < 20; i++) {
            gX_I32 slot = gX_GUI_Canvas_Add_Element(target);
            if (slot != (gX_I32)i) errors++;
        }
        if (gX_GUI_Canvas_Remove_Element(target, 2) != 0
            || gX_GUI_Canvas_Remove_Element(target, 5) != 0) errors++;
        gX_GUI_Element *targetElements =
            (gX_GUI_Element*)target->elements.data;
        for (gX_U32 i = 0; i < 20; i++) {
            if (!target->elements.meta[i].USED) continue;
            snprintf((char*)targetElements[i].name,
                sizeof(targetElements[i].name), "Item%02u", (unsigned)i);
            targetElements[i].type = gX_GUI_ELEMENT_TYPE_BUTTON;
        }
        strcpy((char*)targetElements[14].name, "unnamed");
        targetElements[14].type = gX_GUI_ELEMENT_TYPE_PANEL;
        if (gX_GUI_Element_Add_Text(&targetElements[14]) != 0) errors++;
        gX_GUI_Element_Text *derived =
            gX_GUI_Element_Text_Get(&targetElements[14], 0);
        if (derived) {
            strcpy((char*)derived->text, "DerivedName");
            derived->length = (gX_U32)strlen((const char*)derived->text);
        }
        strcpy((char*)targetElements[19].name, "LastButton");
        targetElements[19].type = gX_GUI_ELEMENT_TYPE_BUTTON;
        setenv("GX_GUI_EDITOR_TARGET", "0", 1);
        gui.canvases.meta[2].UPDATE = true;
        gui.canvases.meta[2].DRAW = true;
        if (gX_GUI_Template_Dispatch(gX_GUI_TEMPLATE_GUIEDITOR, 2) != 0) {
            gX_TraceLog(gX_LOG_INFO, "EDITOR LIST FAIL: template build");
            errors++;
        } else {
            gX_U32 rowCount = 0;
            for (gX_U32 i = 0; i < editor->elements.amount; i++) {
                if (!editor->elements.meta[i].USED) continue;
                gX_GUI_Element *el =
                    &((gX_GUI_Element*)editor->elements.data)[i];
                gX_GUI_Element_Text *text = gX_GUI_Element_Text_Get(el, 0);
                if (text && text->text[0] == '[') rowCount++;
            }
            if (rowCount != 12
                || !gX_Test_FindTextElement(editor,
                    (const gX_I8 *)"GUI EDITOR - target canvas 0 (18 live)", false)
                || !gX_Test_FindTextElement(editor, (const gX_I8 *)"1/2", false)
                || gX_Test_FindTextElement(editor, (const gX_I8 *)"[14]", true)) {
                gX_TraceLog(gX_LOG_INFO,
                    "EDITOR LIST FAIL: page 1 live rows/header wrong (rows=%u)",
                    rowCount);
                errors++;
            }
            gX_GUI_Element *next =
                gX_Test_FindTextElement(editor, (const gX_I8 *)"NEXT", false);
            if (!gX_Test_InvokeClickElement(next)) errors++;
            gX_GUI_Canvas_Clear(editor);
            editor->templateID = gX_GUI_TEMPLATE_NULL;
            gui.canvases.meta[2].UPDATE = true;
            gui.canvases.meta[2].DRAW = true;
            if (gX_GUI_Template_Dispatch(gX_GUI_TEMPLATE_GUIEDITOR, 2) != 0) {
                errors++;
            } else {
                rowCount = 0;
                for (gX_U32 i = 0; i < editor->elements.amount; i++) {
                    if (!editor->elements.meta[i].USED) continue;
                    gX_GUI_Element *el =
                        &((gX_GUI_Element*)editor->elements.data)[i];
                    gX_GUI_Element_Text *text =
                        gX_GUI_Element_Text_Get(el, 0);
                    if (text && text->text[0] == '[') rowCount++;
                }
                if (rowCount != 6
                    || !gX_Test_FindTextElement(editor,
                        (const gX_I8 *)"2/2", false)
                    || !gX_Test_FindTextElement(editor,
                        (const gX_I8 *)"[14] DerivedName", true)
                    || !gX_Test_FindTextElement(editor,
                        (const gX_I8 *)"[19] LastButton", true)) {
                    gX_TraceLog(gX_LOG_INFO,
                        "EDITOR LIST FAIL: page 2 rows/final element wrong (rows=%u)",
                        rowCount);
                    errors++;
                }
                gX_GUI_Element *last =
                    gX_Test_FindTextElement(editor,
                        (const gX_I8 *)"[19] LastButton", true);
                if (!gX_Test_InvokeClickElement(last)
                    || gX_GUI_Editor_Selection_Resolve()
                        != &targetElements[19]) {
                    gX_TraceLog(gX_LOG_INFO,
                        "EDITOR LIST FAIL: final live element not selectable");
                    errors++;
                }
                gX_GUI_Canvas_Clear(editor);
                editor->templateID = gX_GUI_TEMPLATE_NULL;
                gui.canvases.meta[2].UPDATE = true;
                gui.canvases.meta[2].DRAW = true;
                if (gX_GUI_Template_Dispatch(gX_GUI_TEMPLATE_GUIEDITOR, 2) != 0) {
                    errors++;
                } else {
                    gX_I32 found = 0;
                    gX_I1 scaleFound = false;
                    for (gX_U32 i = 0; i < editor->elements.amount; i++) {
                        if (!editor->elements.meta[i].USED) continue;
                        gX_GUI_Element *el =
                            &((gX_GUI_Element*)editor->elements.data)[i];
                        gX_GUI_Element_Data *data =
                            gX_GUI_Element_Data_Get(el, 0);
                        if (!data || !data->usePotentio) continue;
                        if (strncmp(data->format, "x: ", 3) == 0
                            && data->potentio.max.y == 800.0f) found++;
                        if (strncmp(data->format, "y: ", 3) == 0
                            && data->potentio.max.y == 600.0f) found++;
                        if (strncmp(data->format, "w: ", 3) == 0
                            && data->potentio.max.y == 800.0f) found++;
                        if (strncmp(data->format, "h: ", 3) == 0
                            && data->potentio.max.y == 600.0f) found++;
                        if (strncmp(data->format, "Scale X: ", 9) == 0
                            && data->potentio.max.y == 4.0f) {
                            found++;
                            scaleFound = true;
                        }
                    }
                    if (found != 5 || !scaleFound
                        || gX_GUI_Editor_Field_Resolve(0, 19,
                            targetElements[19].generation, 4)
                            != &targetElements[19].params.scale.x) {
                        gX_TraceLog(gX_LOG_INFO,
                            "EDITOR LIST FAIL: Scale X/target bounds wrong (found=%d)",
                            found);
                        errors++;
                    }
                }
            }
        }
        gX_GUI_Editor_Selection_Set(-1);
        gX_GUI_Canvas_Unload(&canvases[0]);
        gX_GUI_Canvas_Unload(&canvases[1]);
        gX_GUI_Canvas_Unload(&canvases[2]);
        gX_Heap_DeInit(&gui.canvases);
    }
    if (savedTargetEnv) setenv("GX_GUI_EDITOR_TARGET", savedTarget, 1);
    else unsetenv("GX_GUI_EDITOR_TARGET");
    gui.focusCanvasID = savedFocusCanvas;
    gui.focusElementID = savedFocusElement;
    gX_Heap_Zero(&gui.canvases);
    gui.canvases = savedCanvases;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI editor list tests: all passed");
    return errors;
}

//[ai: idea=GX-I316, reason="headless regressions for GuiEditor sync focus retention and D-pad directional parity"]
static gX_I32 gX_Tests_GUI_EditorSync(gX_I0)
{
    gX_I32 errors = 0;
    gX_Input savedInput = input;
    gX_Heap savedCanvases = gui.canvases;
    gX_I32 savedFocusCanvas = gui.focusCanvasID;
    gX_I32 savedFocusElement = gui.focusElementID;
    gX_I32 savedRestoreCanvas = gui.focusRestoreCanvasID;
    gX_I32 savedRestoreElement = gui.focusRestoreElementID;
    gX_I1 savedFocusFirst = gui.focusFirstPending;
    gX_I1 savedRefresh = gui.refresh;
    gX_I8 savedTarget[32] = {0};
    const gX_I8 *savedTargetEnv = getenv("GX_GUI_EDITOR_TARGET");
    if (savedTargetEnv)
        snprintf((char*)savedTarget, sizeof(savedTarget), "%s",
            (const char*)savedTargetEnv);
    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 3);
    gX_Heap_SetAmount(&gui.canvases, 0);
    if (gX_Heap_Init(&gui.canvases) != 0 || gX_GUI_Add_Canvas() != 0
        || gX_GUI_Add_Canvas() != 0 || gX_GUI_Add_Canvas() != 0) {
        gX_TraceLog(gX_LOG_INFO, "EDITOR SYNC FAIL: canvas setup");
        errors++;
    } else {
        if (gX_guiTemplateCount == 0) gX_GUI_Template_InitRegistry();
        gX_GUI_Canvas *canvases = (gX_GUI_Canvas*)gui.canvases.data;
        gX_GUI_Canvas *target = &canvases[0];
        gX_GUI_Canvas *editor = &canvases[2];
        for (gX_U32 i = 0; i < 3; i++)
            canvases[i].canvasBox = (gX_Rectangle){0, 0, 1024, 768};
        if (gX_GUI_Canvas_Add_Element(target) != 0
            || gX_GUI_Canvas_Add_Element(target) != 1) errors++;
        gX_GUI_Element *targetElements =
            (gX_GUI_Element*)target->elements.data;
        targetElements[0].rect = (gX_Rectangle){10, 20, 120, 40};
        targetElements[1].rect = (gX_Rectangle){30, 60, 80, 30};
        targetElements[0].type = gX_GUI_ELEMENT_TYPE_BUTTON;
        targetElements[1].type = gX_GUI_ELEMENT_TYPE_BUTTON;
        setenv("GX_GUI_EDITOR_TARGET", "0", 1);
        gui.focusCanvasID = -1;
        gui.focusElementID = -1;
        gui.focusRestoreCanvasID = -1;
        gui.focusRestoreElementID = -1;
        gui.focusFirstPending = false;
        gX_GUI_Editor_Selection_Set(0);
        gui.canvases.meta[2].UPDATE = true;
        gui.canvases.meta[2].DRAW = true;
        if (gX_GUI_Template_Dispatch(gX_GUI_TEMPLATE_GUIEDITOR, 2) != 0) {
            gX_TraceLog(gX_LOG_INFO, "EDITOR SYNC FAIL: editor build");
            errors++;
        } else {
            gX_GUI_Element *slider = gX_Test_FindSliderFor(editor,
                &targetElements[0].rect.x);
            gX_I32 sliderSlot = slider
                ? (gX_I32)(slider - (gX_GUI_Element*)editor->elements.data)
                : -1;
            input = (gX_Input){0};
            input.mouse.coord = (gX_F32v2){-100.0f, -100.0f};
            if (!slider || sliderSlot < 0
                || !gX_GUI_Focus_Set(2, sliderSlot)) {
                gX_TraceLog(gX_LOG_INFO,
                    "EDITOR SYNC FAIL: slider focus setup (%d)", sliderSlot);
                errors++;
            } else {
                gX_I1 periodicRebuild = false;
                gui.refresh = false;
                editor->refresh = false;
                for (gX_I32 tick = 0; tick < 3; tick++) {
                    if (gX_GUI_Test_EditorSyncTick()) periodicRebuild = true;
                }
                if (periodicRebuild || gui.refresh || editor->refresh
                    || gui.focusCanvasID != 2
                    || gui.focusElementID != sliderSlot) {
                    gX_TraceLog(gX_LOG_INFO,
                        "EDITOR SYNC FAIL: idle timer rebuilt or dropped focus");
                    errors++;
                }
                targetElements[0].rect.x += 12.0f;
                gui.refresh = false;
                editor->refresh = false;
                if (!gX_GUI_Test_EditorSyncTick() || !gui.refresh
                    || !editor->refresh || gui.focusRestoreCanvasID != 2
                    || gui.focusRestoreElementID != sliderSlot) {
                    gX_TraceLog(gX_LOG_INFO,
                        "EDITOR SYNC FAIL: changed readout did not queue restore");
                    errors++;
                }
                input.mouse.leftButton.DOWN = true;
                targetElements[0].rect.x += 4.0f;
                gui.refresh = false;
                editor->refresh = false;
                if (gX_GUI_Test_EditorSyncTick() || gui.refresh
                    || editor->refresh) {
                    gX_TraceLog(gX_LOG_INFO,
                        "EDITOR SYNC FAIL: drag-active refresh not suppressed");
                    errors++;
                }
                input.mouse.leftButton.DOWN = false;
                if (!gX_GUI_Test_EditorSyncTick()) {
                    gX_TraceLog(gX_LOG_INFO,
                        "EDITOR SYNC FAIL: release did not defer changed refresh");
                    errors++;
                }
                gX_GUI_Focus_Clear();
                gX_GUI_Canvas_Clear(editor);
                editor->templateID = gX_GUI_TEMPLATE_NULL;
                gui.canvases.meta[2].UPDATE = true;
                gui.canvases.meta[2].DRAW = true;
                if (gX_GUI_Template_Dispatch(gX_GUI_TEMPLATE_GUIEDITOR, 2) != 0) {
                    gX_TraceLog(gX_LOG_INFO,
                        "EDITOR SYNC FAIL: rebuild dispatch failed");
                    errors++;
                } else {
                    gX_GUI_Element *refocused = NULL;
                    gX_GUI_Element_Data *rd = NULL;
                    gui.focusFirstPending = false;
                    gX_GUI_Test_ApplyPendingFocus();
                    if (gui.focusCanvasID == 2 && gui.focusElementID >= 0
                        && (gX_U32)gui.focusElementID < editor->elements.amount)
                        refocused = &((gX_GUI_Element*)editor->elements.data)
                            [gui.focusElementID];
                    if (refocused)
                        rd = gX_GUI_Element_Data_Get(refocused, 0);
                    if (!refocused || gui.focusElementID != sliderSlot
                        || refocused->type != gX_GUI_ELEMENT_TYPE_SLIDER || !rd
                        || rd->dst.ptr != &targetElements[0].rect.x
                        || strncmp((const char*)rd->format, "x: ", 3) != 0) {
                        gX_TraceLog(gX_LOG_INFO,
                            "EDITOR SYNC FAIL: focus did not return to same field");
                        errors++;
                    }
                    gui.refresh = false;
                    editor->refresh = false;
                    if (gX_GUI_Test_EditorSyncTick() || gui.refresh
                        || editor->refresh) {
                        gX_TraceLog(gX_LOG_INFO,
                            "EDITOR SYNC FAIL: snapshot not refreshed after rebuild");
                        errors++;
                    }
                }
            }
        }
        gX_GUI_Editor_Selection_Set(-1);
        for (gX_U32 i = 0; i < 3; i++)
            gX_GUI_Canvas_Unload(&canvases[i]);
        gX_Heap_DeInit(&gui.canvases);
    }
    if (savedTargetEnv) setenv("GX_GUI_EDITOR_TARGET", (const char*)savedTarget, 1);
    else unsetenv("GX_GUI_EDITOR_TARGET");
    gui.focusCanvasID = savedFocusCanvas;
    gui.focusElementID = savedFocusElement;
    gui.focusRestoreCanvasID = savedRestoreCanvas;
    gui.focusRestoreElementID = savedRestoreElement;
    gui.focusFirstPending = savedFocusFirst;
    gui.refresh = savedRefresh;
    input = savedInput;
    gX_Heap_Zero(&gui.canvases);
    gui.canvases = savedCanvases;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI editor sync tests: all passed");
    return errors;
}

static gX_I32 gX_Test_ScrollSel = 0;
static gX_I32 gX_Test_ScrollOff = 0;
static const gX_I8 gX_Test_ListItems[] =
    "alpha\0beta\0gamma\0delta\0epsilon\0zeta\0eta\0theta\0";

static gX_I32 gX_Test_BuildScrollList(gX_I32 canvasIndex)
{
    gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(canvasIndex);
    gX_GUI_Builder builder;
    if (!canvas) return 1;
    canvas->canvasBox = (gX_Rectangle){0, 0, 800, 600};
    builder = gX_GUI_Builder_New(canvas, "TestList", "test scroll list", 0);
    gui.canvases.meta[canvasIndex].UPDATE = true;
    gui.canvases.meta[canvasIndex].DRAW = true;
    gX_GUI_Builder_Widget_ScrollableList(&builder, 1.0f, 1.0f, 2.0f, 2.0f,
        gX_Test_ListItems, 8, &gX_Test_ScrollSel, &gX_Test_ScrollOff);
    gX_GUI_Builder_Free(&builder);
    return 0;
}

static gX_I32 gX_Tests_GUI_DirectionalParity(gX_I0)
{
    gX_I32 errors = 0;
    gX_Input savedInput = input;
    gX_Heap savedCanvases = gui.canvases;
    gX_I32 savedFocusCanvas = gui.focusCanvasID;
    gX_I32 savedFocusElement = gui.focusElementID;
    gX_I32 savedRestoreCanvas = gui.focusRestoreCanvasID;
    gX_I32 savedRestoreElement = gui.focusRestoreElementID;
    gX_I1 savedFocusFirst = gui.focusFirstPending;
    gX_I1 savedRefresh = gui.refresh;
    gX_I1 savedFocusEnabled = gui.focusEnabled;
    gX_I1 savedNativeKeyboard = gui.nativeKeyboardAllowed;
    gX_I1 savedToolsInput = gui.toolsInputCaptured;
    gX_I32 savedModalCanvas = gui.modalCanvasID;
    gX_GUI_Canvas_Transition savedTransition = gui.transition;
    gX_F32 sliderValue = 5.0f;
    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 2);
    gX_Heap_SetAmount(&gui.canvases, 0);
    if (gX_Heap_Init(&gui.canvases) != 0 || gX_GUI_Add_Canvas() != 0
        || gX_GUI_Add_Canvas() != 0) {
        gX_TraceLog(gX_LOG_INFO, "DIRECTIONAL PARITY FAIL: canvas setup");
        errors++;
    } else {
        gX_GUI_Canvas *canvases = (gX_GUI_Canvas*)gui.canvases.data;
        gX_GUI_Canvas *c0 = &canvases[0];
        gX_GUI_Canvas *c1 = &canvases[1];
        gX_GUI_Builder builder;
        gX_GUI_Element *slider;
        gX_GUI_Element *other;
        gX_I32 otherSlot;
        c0->canvasBox = (gX_Rectangle){0, 0, 800, 600};
        gui.canvases.meta[0].UPDATE = true;
        gui.canvases.meta[0].DRAW = true;
        builder = gX_GUI_Builder_New(c0, "TestSlider", "test slider", 0);
        gX_GUI_Builder_Widget_Slider(&builder, 0.5f, 0.5f, 2.0f, 0.4f,
            "val", &sliderValue, 0.0f, 10.0f);
        gX_GUI_Builder_Free(&builder);
        otherSlot = gX_GUI_Canvas_Add_Element(c0);
        if (otherSlot != 1) errors++;
        slider = &((gX_GUI_Element*)c0->elements.data)[0];
        other = &((gX_GUI_Element*)c0->elements.data)[otherSlot];
        slider->visible = 1;
        other->visible = 1;
        other->type = gX_GUI_ELEMENT_TYPE_BUTTON;
        other->rect = (gX_Rectangle){400, 50, 100, 30};
        other->state.FOCUSABLE = true;
        other->state.CLICKABLE_LEFT = true;
        gX_GUI_Builder_Widget_ScrollList_ResetRegistry();
        gX_Test_ScrollSel = 0;
        gX_Test_ScrollOff = 0;
        if (gX_Test_BuildScrollList(1) != 0) errors++;
        gX_GUI_Element *row = gX_Test_FindTextElement(c1,
            (const gX_I8*)"alpha", false);
        gX_I32 rowSlot = row
            ? (gX_I32)(row - (gX_GUI_Element*)c1->elements.data) : -1;
        input = (gX_Input){0};
        input.mouse.coord = (gX_F32v2){-100.0f, -100.0f};
        gui.focusEnabled = true;
        gui.nativeKeyboardAllowed = true;
        gui.toolsInputCaptured = false;
        gui.modalCanvasID = -1;
        gui.transition = (gX_GUI_Canvas_Transition){0};
        gui.focusRestoreCanvasID = -1;
        gui.focusRestoreElementID = -1;
        gui.focusFirstPending = false;
        gui.focusCanvasID = -1;
        gui.focusElementID = -1;
        if (!gX_GUI_Focus_Set(0, 0)) {
            gX_TraceLog(gX_LOG_INFO,
                "DIRECTIONAL PARITY FAIL: slider focus setup");
            errors++;
        } else {
            input.keyboard.keys[gX_KEY_LEFT].state.PRESSED = true;
            gX_GUI_Test_KeyboardFocusUpdate();
            gX_F32 afterKeyLeft = sliderValue;
            input = (gX_Input){0};
            input.gamepad[0].available = true;
            input.gamepad[0].buttons[gX_GAMEPAD_BUTTON_LEFT_FACE_LEFT].PRESSED = true;
            gX_GUI_Test_KeyboardFocusUpdate();
            gX_F32 afterPadLeft = sliderValue;
            input = (gX_Input){0};
            input.gamepad[0].available = true;
            input.gamepad[0].buttons[gX_GAMEPAD_BUTTON_LEFT_FACE_RIGHT].PRESSED = true;
            gX_GUI_Test_KeyboardFocusUpdate();
            gX_F32 afterPadRight = sliderValue;
            input = (gX_Input){0};
            input.keyboard.keys[gX_KEY_RIGHT].state.PRESSED = true;
            gX_GUI_Test_KeyboardFocusUpdate();
            gX_F32 afterKeyRight = sliderValue;
            input = (gX_Input){0};
            input.keyboard.keys[gX_KEY_PAGE_UP].state.PRESSED = true;
            gX_GUI_Test_KeyboardFocusUpdate();
            gX_F32 afterPageUp = sliderValue;
            gX_F32 keyStep = afterKeyLeft - 5.0f;
            gX_F32 padStep = afterPadLeft - afterKeyLeft;
            if (fabsf(keyStep + 0.5f) > 0.001f
                || fabsf(padStep - keyStep) > 0.001f
                || fabsf(afterPadRight - afterPadLeft - 0.5f) > 0.001f
                || fabsf(afterKeyRight - 5.0f) > 0.001f
                || fabsf(afterPageUp - 7.0f) > 0.001f
                || gui.focusCanvasID != 0 || gui.focusElementID != 0) {
                gX_TraceLog(gX_LOG_INFO,
                    "DIRECTIONAL PARITY FAIL: slider key/pad %f/%f/%f/%f/%f focus=%d,%d",
                    (double)afterKeyLeft, (double)afterPadLeft,
                    (double)afterPadRight, (double)afterKeyRight,
                    (double)afterPageUp, gui.focusCanvasID, gui.focusElementID);
                errors++;
            }
            input = (gX_Input){0};
            input.gamepad[0].available = true;
            input.gamepad[0].buttons[gX_GAMEPAD_BUTTON_LEFT_FACE_UP].PRESSED = true;
            gX_GUI_Test_KeyboardFocusUpdate();
            if (fabsf(sliderValue - afterPageUp) > 0.001f
                || (gui.focusCanvasID == 0 && gui.focusElementID == 0)) {
                gX_TraceLog(gX_LOG_INFO,
                    "DIRECTIONAL PARITY FAIL: pad up did not leave slider focus");
                errors++;
            }
        }
        if (rowSlot < 0 || !gX_GUI_Focus_Set(1, rowSlot)) {
            gX_TraceLog(gX_LOG_INFO,
                "DIRECTIONAL PARITY FAIL: scroll row focus setup (%d)", rowSlot);
            errors++;
        } else {
            input = (gX_Input){0};
            input.keyboard.keys[gX_KEY_DOWN].state.PRESSED = true;
            gX_GUI_Test_KeyboardFocusUpdate();
            if (gX_Test_ScrollSel != 1 || !c1->refresh || !gui.refresh
                || gui.focusRestoreCanvasID != 1
                || gui.focusRestoreElementID != rowSlot
                || gui.focusCanvasID != 1 || gui.focusElementID != rowSlot) {
                gX_TraceLog(gX_LOG_INFO,
                    "DIRECTIONAL PARITY FAIL: keyboard list nav (%d refresh=%d restore=%d,%d)",
                    gX_Test_ScrollSel, c1->refresh,
                    gui.focusRestoreCanvasID, gui.focusRestoreElementID);
                errors++;
            }
            gui.refresh = false;
            c1->refresh = false;
            gX_GUI_Focus_Clear();
            gX_GUI_Canvas_Clear(c1);
            c1->templateID = gX_GUI_TEMPLATE_NULL;
            if (gX_Test_BuildScrollList(1) != 0) errors++;
            gX_GUI_Test_ApplyPendingFocus();
            if (gui.focusCanvasID != 1 || gui.focusElementID != rowSlot) {
                gX_TraceLog(gX_LOG_INFO,
                    "DIRECTIONAL PARITY FAIL: list focus not restored after rebuild");
                errors++;
            }
            gui.focusRestoreCanvasID = -1;
            gui.focusRestoreElementID = -1;
            input = (gX_Input){0};
            input.gamepad[0].available = true;
            input.gamepad[0].buttons[gX_GAMEPAD_BUTTON_LEFT_FACE_DOWN].PRESSED = true;
            gX_GUI_Test_KeyboardFocusUpdate();
            if (gX_Test_ScrollSel != 2 || !c1->refresh || !gui.refresh
                || gui.focusRestoreCanvasID != 1
                || gui.focusRestoreElementID != rowSlot
                || gui.focusCanvasID != 1 || gui.focusElementID != rowSlot) {
                gX_TraceLog(gX_LOG_INFO,
                    "DIRECTIONAL PARITY FAIL: pad list nav (%d restore=%d,%d focus=%d,%d)",
                    gX_Test_ScrollSel, gui.focusRestoreCanvasID,
                    gui.focusRestoreElementID, gui.focusCanvasID,
                    gui.focusElementID);
                errors++;
            }
            gui.refresh = false;
            c1->refresh = false;
            gX_GUI_Focus_Clear();
            gX_GUI_Canvas_Clear(c1);
            c1->templateID = gX_GUI_TEMPLATE_NULL;
            if (gX_Test_BuildScrollList(1) != 0) errors++;
            gX_GUI_Test_ApplyPendingFocus();
            gui.focusRestoreCanvasID = -1;
            gui.focusRestoreElementID = -1;
            input = (gX_Input){0};
            input.keyboard.keys[gX_KEY_UP].state.PRESSED = true;
            gX_GUI_Test_KeyboardFocusUpdate();
            gX_I32 afterKeyUp = gX_Test_ScrollSel;
            gui.focusRestoreCanvasID = -1;
            gui.focusRestoreElementID = -1;
            if (gui.focusCanvasID != 1 || gui.focusElementID != rowSlot) {
                gX_TraceLog(gX_LOG_INFO,
                    "DIRECTIONAL PARITY FAIL: focus lost before pad up");
                errors++;
            }
            input = (gX_Input){0};
            input.gamepad[0].available = true;
            input.gamepad[0].buttons[gX_GAMEPAD_BUTTON_LEFT_FACE_UP].PRESSED = true;
            gX_GUI_Test_KeyboardFocusUpdate();
            if (afterKeyUp != 1 || gX_Test_ScrollSel != 0) {
                gX_TraceLog(gX_LOG_INFO,
                    "DIRECTIONAL PARITY FAIL: list up key=%d pad=%d",
                    afterKeyUp, gX_Test_ScrollSel);
                errors++;
            }
        }
        for (gX_U32 i = 0; i < 2; i++)
            gX_GUI_Canvas_Unload(&canvases[i]);
        gX_Heap_DeInit(&gui.canvases);
        gX_GUI_Builder_Widget_ScrollList_ResetRegistry();
    }
    gX_Test_ScrollSel = 0;
    gX_Test_ScrollOff = 0;
    gui.focusCanvasID = savedFocusCanvas;
    gui.focusElementID = savedFocusElement;
    gui.focusRestoreCanvasID = savedRestoreCanvas;
    gui.focusRestoreElementID = savedRestoreElement;
    gui.focusFirstPending = savedFocusFirst;
    gui.refresh = savedRefresh;
    gui.focusEnabled = savedFocusEnabled;
    gui.nativeKeyboardAllowed = savedNativeKeyboard;
    gui.toolsInputCaptured = savedToolsInput;
    gui.modalCanvasID = savedModalCanvas;
    gui.transition = savedTransition;
    input = savedInput;
    gX_Heap_Zero(&gui.canvases);
    gui.canvases = savedCanvases;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI directional parity tests: all passed");
    return errors;
}

//[ai: idea=GX-I317, reason="headless regressions for control typography, overlay hierarchy and tokenized template colors"]
static gX_I1 gX_Test_ColorEq(gX_Color a, gX_Color b)
{
    return a.r == b.r && a.g == b.g && a.b == b.b && a.a == b.a;
}

static gX_I32 gX_Test_RebuildTemplate(gX_GUI_Canvas *canvas, gX_I32 templateID)
{
    gX_I32 index = (gX_I32)(canvas - (gX_GUI_Canvas*)gui.canvases.data);
    gX_GUI_Canvas_Clear(canvas);
    canvas->templateID = gX_GUI_TEMPLATE_NULL;
    gui.canvases.meta[index].UPDATE = true;
    gui.canvases.meta[index].DRAW = true;
    return gX_GUI_Template_Dispatch(templateID, index);
}

static gX_I32 gX_Tests_GUI_TypographyTokens(gX_I0)
{
    gX_I32 errors = 0;
    gX_GUI_Style savedStyle = gui.style;
    gX_Settings savedSettings = settings;
    gX_Heap savedCanvases = gui.canvases;
    gX_I32 savedView = gX_GUI_Template_TitleGX_GetView();
    gX_I1 savedY2K = arguments.cartridgeY2K;
    gX_I1 savedRay1 = arguments.cartridgeRay1;
    gX_I1 savedParticle = arguments.cartridgeParticle;
    gX_I1 savedConsoleShell = arguments.consoleShell;
    gX_I1 savedCancel = gui.dialogHasCancel;
    gX_U32 savedScreenW = maindata.screenWidth;
    gX_U32 savedScreenH = maindata.screenHeight;
    gX_I8 savedDialogTitle[sizeof(gui.dialogTitle)];
    gX_I8 savedDialogMessage[sizeof(gui.dialogMessage)];
    gX_I8 savedDialogOk[sizeof(gui.dialogOkLabel)];
    gX_I8 savedDialogCancel[sizeof(gui.dialogCancelLabel)];
    memcpy(savedDialogTitle, gui.dialogTitle, sizeof(savedDialogTitle));
    memcpy(savedDialogMessage, gui.dialogMessage, sizeof(savedDialogMessage));
    memcpy(savedDialogOk, gui.dialogOkLabel, sizeof(savedDialogOk));
    memcpy(savedDialogCancel, gui.dialogCancelLabel, sizeof(savedDialogCancel));
    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 1);
    gX_Heap_SetAmount(&gui.canvases, 0);
    if (gX_Heap_Init(&gui.canvases) != 0 || gX_GUI_Add_Canvas() != 0) {
        gX_TraceLog(gX_LOG_INFO, "GUI TYPOGRAPHY FAIL: canvas setup");
        errors++;
    } else {
        if (gX_guiTemplateCount == 0) gX_GUI_Template_InitRegistry();
        gX_GUI_Canvas *canvas = (gX_GUI_Canvas*)gui.canvases.data;
        gX_Color tokenSunken = {11, 22, 33, 255};
        gX_Color tokenOnSunken = {44, 55, 66, 255};
        gX_Color tokenSlot = {77, 88, 99, 255};
        gX_Color tokenDim = {123, 45, 67, 200};
        gX_Color tokenPanelDark = {12, 34, 56, 200};
        gX_Color tokenQuitBg = {90, 80, 70, 255};
        gX_Color tokenQuitText = {200, 210, 220, 255};
        gX_Color tokenButtonText = {33, 44, 55, 255};
        canvas->canvasBox = (gX_Rectangle){0, 0, 1024, 768};
        maindata.screenWidth = 1024;
        maindata.screenHeight = 768;
        settings.uiLevel = GX_SETTINGS_UI_EXPERT;
        settings.toolKeyboardNav = false;
        arguments.cartridgeY2K = false;
        arguments.cartridgeRay1 = false;
        arguments.cartridgeParticle = false;
        arguments.consoleShell = false;
        gui.style.a11y.surfaceSunken = tokenSunken;
        gui.style.a11y.textOnSunken = tokenOnSunken;
        gui.style.title2.saveSlotText = tokenSlot;
        gui.style.escape.dimOverlay = tokenDim;
        gui.style.shared.panelDark = tokenPanelDark;
        gui.style.title2.quitBg = tokenQuitBg;
        gui.style.title2.quitText = tokenQuitText;
        gui.style.buttonText = tokenButtonText;
        gui.style.bodySize = 20.0f;
        gui.style.smallSize = 13.0f;

        if (gX_Test_RebuildTemplate(canvas, gX_GUI_TEMPLATE_ESCAPEMENU) != 0) {
            errors++;
        } else {
            gX_GUI_Element *heading =
                gX_Test_FindTextElement(canvas, (const gX_I8*)"Pause", false);
            gX_GUI_Element *back =
                gX_Test_FindTextElement(canvas, (const gX_I8*)"Back to Title", false);
            gX_GUI_Element *close =
                gX_Test_FindTextElement(canvas, (const gX_I8*)"X", false);
            gX_GUI_Element *hint =
                gX_Test_FindTextElement(canvas, (const gX_I8*)"ESC to close", false);
            gX_GUI_Element_Text *ht = heading ? gX_GUI_Element_Text_Get(heading, 0) : NULL;
            gX_GUI_Element_Text *bt = back ? gX_GUI_Element_Text_Get(back, 0) : NULL;
            gX_GUI_Element_Text *ct = close ? gX_GUI_Element_Text_Get(close, 0) : NULL;
            gX_GUI_Element_Text *it = hint ? gX_GUI_Element_Text_Get(hint, 0) : NULL;
            if (!heading || !ht || !ht->fontSize
                || fabsf(ht->fontSize - gui.style.bodySize * 1.5f) > 0.01f
                || !heading->stateRendering.TEXT_CENTER_X
                || !heading->stateRendering.TEXT_CENTER_Y) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI TYPOGRAPHY FAIL: pause heading scale/center wrong");
                errors++;
            }
            if (!back || !bt || !bt->autoShrink || bt->fontSize > 36.01f
                || bt->fontSize <= gui.style.bodySize) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI TYPOGRAPHY FAIL: pause action font wrong (%f)",
                    bt ? (double)bt->fontSize : 0.0);
                errors++;
            }
            if (!close || !ct || fabsf(ct->fontSize - gui.style.bodySize) > 0.01f
                || !close->stateRendering.TEXT_CENTER_Y) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI TYPOGRAPHY FAIL: pause close glyph scale/center wrong");
                errors++;
            }
            if (!hint || !it || fabsf(it->fontSize - gui.style.smallSize) > 0.01f
                || !gX_Test_ColorEq(it->color, tokenOnSunken)) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI TYPOGRAPHY FAIL: pause hint scale/token wrong");
                errors++;
            }
        }

        if (gX_Test_RebuildTemplate(canvas, gX_GUI_TEMPLATE_SETTINGS) != 0) {
            errors++;
        } else {
            gX_GUI_Element *backdrop = &((gX_GUI_Element*)canvas->elements.data)[0];
            gX_GUI_Element *volume =
                gX_Test_FindSliderFor(canvas, &settings.masterVolume);
            gX_GUI_Element_Text *vt = volume
                ? gX_GUI_Element_Text_Get(volume, 0) : NULL;
            gX_GUI_Element *res = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"Virtual: ", true);
            gX_GUI_Element *sensitivity =
                gX_Test_FindSliderFor(canvas, &settings.cameraSens);
            gX_GUI_Element_Data *sd = sensitivity
                ? gX_GUI_Element_Data_Get(sensitivity, 0) : NULL;
            if (!gX_Test_ColorEq(backdrop->color, tokenDim)) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI TYPOGRAPHY FAIL: settings backdrop not tokenized");
                errors++;
            }
            if (!volume || !vt
                || fabsf(vt->fontSize - gui.style.smallSize) > 0.01f
                || !vt->autoShrink || !gX_Test_ColorEq(vt->color, tokenOnSunken)
                || !gX_Test_ColorEq(volume->color, tokenSunken)) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI TYPOGRAPHY FAIL: slider text token/scale wrong");
                errors++;
            }
            if (!res || !gX_Test_ColorEq(
                    gX_GUI_Element_Text_Get(res, 0)->color, tokenSlot)
                || !gX_Test_FindTextElement(canvas,
                    (const gX_I8*)"Tool Keyboard Nav: OFF", false)) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI TYPOGRAPHY FAIL: settings labels/token wrong");
                errors++;
            }
            if (!sensitivity || !sd
                || strncmp((const char*)sd->format, "Sensitivity: ", 13) != 0) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI TYPOGRAPHY FAIL: sensitivity label wrong");
                errors++;
            }
        }

        settings.bindView = true;
        settings.bindKeys[gX_BIND_MOVE_FORWARD][0] = gX_KEY_RIGHT_CONTROL;
        if (gX_Test_RebuildTemplate(canvas, gX_GUI_TEMPLATE_SETTINGS) != 0) {
            errors++;
        } else {
            gX_GUI_Element *label =
                gX_Test_FindTextElement(canvas, (const gX_I8*)"Move Fwd", false);
            gX_GUI_Element *hint = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"Esc always backs out (recovery key)", false);
            const gX_I8 *longKey = gX_Keys_String(gX_KEY_RIGHT_CONTROL);
            gX_GUI_Element *keyButton =
                longKey ? gX_Test_FindTextElement(canvas, longKey, false) : NULL;
            gX_GUI_Element_Text *lt = label
                ? gX_GUI_Element_Text_Get(label, 0) : NULL;
            gX_GUI_Element_Text *ht = hint
                ? gX_GUI_Element_Text_Get(hint, 0) : NULL;
            gX_GUI_Element_Text *kt = keyButton
                ? gX_GUI_Element_Text_Get(keyButton, 0) : NULL;
            gX_F32 minButtonX = 1e9f;
            for (gX_U32 i = 0; i < canvas->elements.amount; i++) {
                if (!canvas->elements.meta[i].USED) continue;
                gX_GUI_Element *el = &((gX_GUI_Element*)canvas->elements.data)[i];
                if (!el->state.CLICKABLE_LEFT) continue;
                if (label && fabsf(el->rect.y - label->rect.y) > 2.0f) continue;
                if (label && el->rect.x <= label->rect.x) continue;
                if (el->rect.x < minButtonX) minButtonX = el->rect.x;
            }
            if (!label || !lt || !lt->autoShrink
                || !gX_Test_ColorEq(lt->color, tokenSlot)
                || label->rect.x + label->rect.width > minButtonX + 0.01f) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI TYPOGRAPHY FAIL: binding label overlap/token wrong");
                errors++;
            }
            if (!hint || !ht || !ht->autoShrink
                || !gX_Test_ColorEq(ht->color, tokenSlot)) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI TYPOGRAPHY FAIL: bindings hint token/scale wrong");
                errors++;
            }
            if (!keyButton || !kt || !kt->autoShrink
                || !gX_Test_ColorEq(kt->color, tokenButtonText)
                || fabsf(kt->fontSize - 11.0f) > 0.01f) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI TYPOGRAPHY FAIL: long key label fit/token wrong");
                errors++;
            }
        }
        settings.bindView = false;
        settings.bindKeys[gX_BIND_MOVE_FORWARD][0] =
            savedSettings.bindKeys[gX_BIND_MOVE_FORWARD][0];

        gui.dialogHasCancel = true;
        gui.dialogTitle[0] = '\0';
        gui.dialogMessage[0] = '\0';
        gui.dialogOkLabel[0] = '\0';
        gui.dialogCancelLabel[0] = '\0';
        if (gX_Test_RebuildTemplate(canvas, gX_GUI_TEMPLATE_DIALOG) != 0) {
            errors++;
        } else {
            gX_GUI_Element *backdrop = &((gX_GUI_Element*)canvas->elements.data)[0];
            gX_GUI_Element *title =
                gX_Test_FindTextElement(canvas, (const gX_I8*)"Confirm", false);
            gX_GUI_Element *ok =
                gX_Test_FindTextElement(canvas, (const gX_I8*)"OK", false);
            gX_GUI_Element_Text *tt = title
                ? gX_GUI_Element_Text_Get(title, 0) : NULL;
            gX_GUI_Element_Text *ot = ok
                ? gX_GUI_Element_Text_Get(ok, 0) : NULL;
            if (!gX_Test_ColorEq(backdrop->color, tokenPanelDark)
                || !title || !tt || !gX_Test_ColorEq(tt->color, tokenOnSunken)
                || !ok || !ot || !gX_Test_ColorEq(ok->color, tokenQuitBg)
                || !gX_Test_ColorEq(ot->color, tokenQuitText)) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI TYPOGRAPHY FAIL: dialog tokens wrong");
                errors++;
            }
        }
        gui.dialogHasCancel = savedCancel;

        if (gX_Test_RebuildTemplate(canvas, gX_GUI_TEMPLATE_MESSAGE) != 0) {
            errors++;
        } else {
            gX_GUI_Element *close =
                gX_Test_FindTextElement(canvas, (const gX_I8*)"X", false);
            gX_GUI_Element_Text *ct = close
                ? gX_GUI_Element_Text_Get(close, 0) : NULL;
            if (!close || !ct
                || fabsf(ct->fontSize - gui.style.bodySize) > 0.01f) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI TYPOGRAPHY FAIL: message close scale wrong");
                errors++;
            }
        }

        gX_GUI_Template_ThemLab_ResetState();
        if (gX_Test_RebuildTemplate(canvas, gX_GUI_TEMPLATE_THEMLAB) != 0) {
            errors++;
        } else {
            gX_GUI_Element *header = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"THEME LAB", true);
            gX_GUI_Element *toggle = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"Blueprint: ON", false);
            gX_GUI_Element *dialog =
                gX_Test_FindTextElement(canvas, (const gX_I8*)"DIALOG", false);
            gX_GUI_Element_Text *dt = dialog
                ? gX_GUI_Element_Text_Get(dialog, 0) : NULL;
            if (!header || !toggle || !dialog || !dt
                || !gX_Test_ColorEq(dialog->color, tokenQuitBg)
                || !gX_Test_ColorEq(dt->color, tokenQuitText)) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI TYPOGRAPHY FAIL: ThemLab copy/token wrong");
                errors++;
            }
        }

        gX_GUI_Template_TitleGX_SetView(7);
        if (gX_Test_RebuildTemplate(canvas, gX_GUI_TEMPLATE_TITLEGX) != 0
            || !gX_Test_FindTextElement(canvas,
                (const gX_I8*)"DEMOS  Battle, Physics, GFX", true)) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI TYPOGRAPHY FAIL: help demo summary missing Physics");
            errors++;
        }
        gX_GUI_Canvas_Unload(canvas);
        gX_Heap_DeInit(&gui.canvases);
    }
    gui.style = savedStyle;
    settings = savedSettings;
    gX_GUI_Template_TitleGX_SetView(savedView);
    arguments.cartridgeY2K = savedY2K;
    arguments.cartridgeRay1 = savedRay1;
    arguments.cartridgeParticle = savedParticle;
    arguments.consoleShell = savedConsoleShell;
    gui.dialogHasCancel = savedCancel;
    maindata.screenWidth = savedScreenW;
    maindata.screenHeight = savedScreenH;
    memcpy(gui.dialogTitle, savedDialogTitle, sizeof(savedDialogTitle));
    memcpy(gui.dialogMessage, savedDialogMessage, sizeof(savedDialogMessage));
    memcpy(gui.dialogOkLabel, savedDialogOk, sizeof(savedDialogOk));
    memcpy(gui.dialogCancelLabel, savedDialogCancel, sizeof(savedDialogCancel));
    gX_Heap_Zero(&gui.canvases);
    gui.canvases = savedCanvases;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI typography/token tests: all passed");
    return errors;
}

//[ai: idea=GX-I319, reason="headless regressions for Settings/Themlab panel insets, equal gaps and action alignment"]
static gX_I32 gX_Tests_GUI_SpacingRhythm(gX_I0)
{
    gX_I32 errors = 0;
    gX_Settings savedSettings = settings;
    gX_Heap savedCanvases = gui.canvases;
    gX_U32 savedScreenW = maindata.screenWidth;
    gX_U32 savedScreenH = maindata.screenHeight;
    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 1);
    gX_Heap_SetAmount(&gui.canvases, 0);
    if (gX_Heap_Init(&gui.canvases) != 0 || gX_GUI_Add_Canvas() != 0) {
        gX_TraceLog(gX_LOG_INFO, "GUI SPACING FAIL: canvas setup");
        errors++;
    } else {
        if (gX_guiTemplateCount == 0) gX_GUI_Template_InitRegistry();
        gX_GUI_Canvas *canvas = (gX_GUI_Canvas*)gui.canvases.data;
        gX_F32 left = 0.8f * 128.0f;
        gX_F32 right = 7.2f * 128.0f;
        gX_F32 innerLeft = 0.95f * 128.0f;
        gX_F32 innerLeftR = 3.65f * 128.0f;
        gX_F32 innerRight = 4.35f * 128.0f;
        gX_F32 innerRightR = 7.05f * 128.0f;
        gX_F32 bindLeft = 1.0f * 128.0f;
        gX_F32 gapH = 0.15f * 128.0f;
        canvas->canvasBox = (gX_Rectangle){0, 0, 1024, 768};
        maindata.screenWidth = 1024;
        maindata.screenHeight = 768;
        settings.uiLevel = GX_SETTINGS_UI_EXPERT;
        settings.bindView = false;

        if (gX_Test_RebuildTemplate(canvas, gX_GUI_TEMPLATE_SETTINGS) != 0) {
            errors++;
        } else {
            gX_GUI_Element *de = gX_Test_FindTextElement(canvas, (const gX_I8*)"Defaults", false);
            gX_GUI_Element *kb = gX_Test_FindTextElement(canvas, (const gX_I8*)"Key Bindings", false);
            gX_GUI_Element *ap = gX_Test_FindTextElement(canvas, (const gX_I8*)"Apply", false);
            gX_GUI_Element *sv = gX_Test_FindTextElement(canvas, (const gX_I8*)"Save", false);
            gX_GUI_Element *back = gX_Test_FindTextElement(canvas, (const gX_I8*)"BACK", false);
            gX_GUI_Element *ver = gX_Test_FindTextElement(canvas, (const gX_I8*)"v0.46.0 BETA", false);
            gX_GUI_Element *full = gX_Test_FindTextElement(canvas, (const gX_I8*)"Fullscreen", true);
            gX_GUI_Element *fps = gX_Test_FindTextElement(canvas, (const gX_I8*)"FPS", true);
            gX_GUI_Element *res = gX_Test_FindTextElement(canvas, (const gX_I8*)"Virtual:", true);
            gX_GUI_Element *vol = gX_Test_FindSliderFor(canvas, &settings.masterVolume);
            gX_GUI_Element *color = gX_Test_FindTextElement(canvas, (const gX_I8*)"( ) Color-safe", false);
            gX_GUI_Element *red = gX_Test_FindTextElement(canvas, (const gX_I8*)"Reduce Motion", true);
            gX_GUI_Element *nav = gX_Test_FindTextElement(canvas, (const gX_I8*)"Tool Keyboard Nav", true);
            gX_GUI_Element *ui = gX_Test_FindSliderFor(canvas, &settings.toolUiScale);
            gX_GUI_Element *sens = gX_Test_FindSliderFor(canvas, &settings.cameraSens);
            gX_GUI_Element *inv = gX_Test_FindTextElement(canvas, (const gX_I8*)"Invert Y", true);
            gX_GUI_Element *fov = gX_Test_FindSliderFor(canvas, &settings.cameraFov);
            if (!de || !kb || !ap || !sv || !back || !ver || !full || !fps
                || !res || !vol || !color || !red || !nav || !ui || !sens
                || !inv || !fov) {
                gX_TraceLog(gX_LOG_INFO, "GUI SPACING FAIL: settings elements missing");
                errors++;
            } else {
                gX_F32 edges[5] = { de->rect.x, kb->rect.x, ap->rect.x,
                    sv->rect.x, sv->rect.x + sv->rect.width };
                if (fabsf(edges[0] - left) > 1.0f
                    || fabsf(edges[4] - right) > 1.0f
                    || fabsf(edges[1] - edges[0] - de->rect.width - gapH) > 1.0f
                    || fabsf(edges[2] - edges[1] - kb->rect.width - gapH) > 1.0f
                    || fabsf(edges[3] - edges[2] - ap->rect.width - gapH) > 1.0f
                    || fabsf(de->rect.y - sv->rect.y) > 0.6f
                    || back->rect.y - (de->rect.y + de->rect.height) < 10.0f
                    || fabsf(ver->rect.x - left) > 1.0f
                    || fabsf(ver->rect.y - back->rect.y) > 0.6f
                    || fabsf(ver->rect.height - back->rect.height) > 0.6f
                    || !ver->stateRendering.TEXT_CENTER_Y) {
                    gX_TraceLog(gX_LOG_INFO,
                        "GUI SPACING FAIL: settings action/footer alignment wrong");
                    errors++;
                }
                if (fabsf(full->rect.x - innerLeft) > 1.0f
                    || fabsf(full->rect.x + full->rect.width - innerLeftR) > 1.0f
                    || fabsf(red->rect.x - innerRight) > 1.0f
                    || fabsf(red->rect.x + red->rect.width - innerRightR) > 1.0f
                    || fps->rect.y - (full->rect.y + full->rect.height) < 8.0f
                    || res->rect.y - (fps->rect.y + fps->rect.height) < 7.0f
                    || vol->rect.y - (res->rect.y + res->rect.height) < 30.0f
                    || de->rect.y - (color->rect.y + color->rect.height) < 18.0f
                    || nav->rect.y - (red->rect.y + red->rect.height) < 8.0f
                    || ui->rect.y - (nav->rect.y + nav->rect.height) < 8.0f
                    || inv->rect.y - (sens->rect.y + sens->rect.height) < 10.0f
                    || fov->rect.y - (inv->rect.y + inv->rect.height) < 10.0f
                    || de->rect.y - (fov->rect.y + fov->rect.height) < 25.0f) {
                    gX_TraceLog(gX_LOG_INFO,
                        "GUI SPACING FAIL: settings column insets/gaps wrong");
                    errors++;
                }
            }
        }

        settings.bindView = true;
        if (gX_Test_RebuildTemplate(canvas, gX_GUI_TEMPLATE_SETTINGS) != 0) {
            errors++;
        } else {
            gX_GUI_Element *rk = gX_Test_FindTextElement(canvas, (const gX_I8*)"Reset Keys", false);
            gX_GUI_Element *sv = gX_Test_FindTextElement(canvas, (const gX_I8*)"Save", false);
            gX_GUI_Element *bk = gX_Test_FindTextElement(canvas, (const gX_I8*)"Back", false);
            gX_GUI_Element *hint = gX_Test_FindTextElement(canvas, (const gX_I8*)"Esc always backs out", true);
            gX_GUI_Element *lab = gX_Test_FindTextElement(canvas, (const gX_I8*)"Move Fwd", false);
            if (!rk || !sv || !bk || !hint || !lab
                || fabsf(rk->rect.x - left) > 1.0f
                || fabsf(bk->rect.x + bk->rect.width - right) > 1.0f
                || fabsf(sv->rect.x - (rk->rect.x + rk->rect.width) - 25.6f) > 1.0f
                || fabsf(bk->rect.x - (sv->rect.x + sv->rect.width) - 25.6f) > 1.0f
                || fabsf(hint->rect.x - left) > 1.0f
                || fabsf(hint->rect.x + hint->rect.width - right) > 1.0f
                || rk->rect.y - (hint->rect.y + hint->rect.height) < 12.0f
                || fabsf(lab->rect.x - bindLeft) > 1.0f
                || rk->rect.y - (lab->rect.y + lab->rect.height) < 200.0f) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI SPACING FAIL: binding insets/actions wrong");
                errors++;
            }
        }
        settings.bindView = false;

        gX_GUI_Template_ThemLab_ResetState();
        if (gX_Test_RebuildTemplate(canvas, gX_GUI_TEMPLATE_THEMLAB) != 0) {
            errors++;
        } else {
            gX_GUI_Element *header = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"THEME LAB - live design preview", false);
            gX_GUI_Element *inputs = gX_Test_FindTextElement(canvas, (const gX_I8*)"Inputs", false);
            gX_GUI_Element *minus = gX_Test_FindTextElement(canvas, (const gX_I8*)"-", false);
            gX_GUI_Element *plus = gX_Test_FindTextElement(canvas, (const gX_I8*)"+", false);
            gX_GUI_Element *prog = gX_Test_FindTextElement(canvas, (const gX_I8*)"73%", false);
            gX_GUI_Element *check = gX_Test_FindTextElement(canvas, (const gX_I8*)"[ ] check", false);
            gX_GUI_Element *toggle = gX_Test_FindTextElement(canvas, (const gX_I8*)"toggle", true);
            gX_GUI_Element *dialog = gX_Test_FindTextElement(canvas, (const gX_I8*)"DIALOG", false);
            gX_GUI_Element *bp = gX_Test_FindTextElement(canvas, (const gX_I8*)"Blueprint", true);
            gX_GUI_Element *hero = gX_Test_FindTextElement(canvas, (const gX_I8*)"hero band", false);
            gX_GUI_Element *ink = gX_Test_FindTextElement(canvas, (const gX_I8*)"ink ", true);
            gX_GUI_Element *canvasChip = gX_Test_FindTextElement(canvas, (const gX_I8*)"canvas", false);
            gX_GUI_Element *raisedChip = gX_Test_FindTextElement(canvas, (const gX_I8*)"raised", false);
            gX_GUI_Element *sunkenChip = gX_Test_FindTextElement(canvas, (const gX_I8*)"sunken", false);
            gX_GUI_Element *inputEl = NULL;
            gX_GUI_Element *elements = (gX_GUI_Element*)canvas->elements.data;
            for (gX_U32 i = 0; i < canvas->elements.amount; i++) {
                if (!canvas->elements.meta[i].USED) continue;
                if (elements[i].type == gX_GUI_ELEMENT_TYPE_TEXTINPUT)
                    inputEl = &elements[i];
            }
            if (!header || !inputs || !minus || !plus || !prog || !check
                || !toggle || !dialog || !bp || !hero || !ink || !canvasChip
                || !raisedChip || !sunkenChip || !inputEl
                || !header->stateRendering.TEXT_CENTER_X
                || !header->stateRendering.TEXT_CENTER_Y
                || fabsf(inputs->rect.x - 0.15f * 128.0f) > 1.0f
                || fabsf(inputs->rect.x + inputs->rect.width - 4.55f * 128.0f) > 1.0f
                || fabsf(check->rect.x - 0.15f * 128.0f) > 1.0f
                || fabsf(toggle->rect.x - (check->rect.x + check->rect.width) - 0.10f * 128.0f) > 1.0f
                || fabsf(inputEl->rect.x - (toggle->rect.x + toggle->rect.width) - 0.10f * 128.0f) > 1.0f
                || fabsf(inputEl->rect.x + inputEl->rect.width - 4.55f * 128.0f) > 1.0f
                || fabsf(minus->rect.x - 0.15f * 128.0f) > 1.0f
                || fabsf(plus->rect.x - (minus->rect.x + minus->rect.width + 128.0f)) > 1.0f
                || fabsf(prog->rect.x - (plus->rect.x + plus->rect.width) - 0.10f * 128.0f) > 1.0f
                || fabsf(prog->rect.x + prog->rect.width - 4.55f * 128.0f) > 1.0f
                || fabsf(dialog->rect.x + dialog->rect.width - 4.55f * 128.0f) > 1.0f
                || fabsf(bp->rect.x - 5.2f * 128.0f) > 1.0f
                || fabsf(bp->rect.x + bp->rect.width - 7.7f * 128.0f) > 1.0f
                || fabsf(hero->rect.x - 5.2f * 128.0f) > 1.0f
                || fabsf(hero->rect.x + hero->rect.width - 7.7f * 128.0f) > 1.0f
                || fabsf(ink->rect.x + ink->rect.width - (7.7f * 128.0f - 12.8f)) > 1.0f
                || fabsf(canvasChip->rect.x - 5.2f * 128.0f) > 1.0f
                || fabsf(raisedChip->rect.x - canvasChip->rect.x - 1.2f * 128.0f - 0.10f * 128.0f) > 1.0f
                || fabsf(raisedChip->rect.x + raisedChip->rect.width - 7.7f * 128.0f) > 1.0f
                || fabsf(sunkenChip->rect.x + sunkenChip->rect.width - 7.7f * 128.0f) > 1.0f) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI SPACING FAIL: themlab grid alignment wrong");
                errors++;
            }
        }
        gX_GUI_Canvas_Unload(canvas);
        gX_Heap_DeInit(&gui.canvases);
    }
    settings = savedSettings;
    maindata.screenWidth = savedScreenW;
    maindata.screenHeight = savedScreenH;
    gX_Heap_Zero(&gui.canvases);
    gui.canvases = savedCanvases;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI spacing rhythm tests: all passed");
    return errors;
}

//[ai: idea=GX-I320, reason="headless registry hardening: idempotent init, invalid/duplicate rejection, bounded fill and dispatch"]
static gX_I32 gX_Test_RegistryCalls = 0;
static gX_I32 gX_Test_RegistryCanvas = -1;

static gX_I0 gX_Test_RegistryTemplateA(gX_I32 canvasIndex) {
    gX_Test_RegistryCalls++;
    gX_Test_RegistryCanvas = canvasIndex;
}

static gX_I0 gX_Test_RegistryTemplateB(gX_I32 canvasIndex) {
    (void)canvasIndex;
    gX_Test_RegistryCalls += 100;
}

static gX_I0 gX_Test_RegistryElementA(gX_GUI_Element *element) {
    (void)element;
    gX_Test_RegistryCalls++;
}

static gX_I0 gX_Test_RegistryElementB(gX_GUI_Element *element) {
    (void)element;
    gX_Test_RegistryCalls += 100;
}

static gX_I32 gX_Tests_GUI_RegistryHardening(gX_I0)
{
    gX_I32 errors = 0;
    gX_GUI_TemplateEntry savedTemplates[GX_GUI_TEMPLATE_REGISTRY_MAX];
    gX_GUI_ElementTemplateEntry savedElements[GX_GUI_ELEMENT_TEMPLATE_REGISTRY_MAX];
    gX_GUI_Template_InitRegistry();
    gX_GUI_ElementTemplate_InitRegistry();
    gX_U32 templateCount = gX_guiTemplateCount;
    gX_U32 elementCount = gX_elementTemplateCount;
    memcpy(savedTemplates, gX_guiTemplateRegistry, sizeof(savedTemplates));
    memcpy(savedElements, gX_elementTemplateRegistry, sizeof(savedElements));

    gX_GUI_Template_InitRegistry();
    gX_GUI_ElementTemplate_InitRegistry();
    if (templateCount == 0 || elementCount == 0
        || gX_guiTemplateCount != templateCount
        || gX_elementTemplateCount != elementCount) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI REGISTRY FAIL: repeated init changed counts");
        errors++;
    }

    gX_GUI_Template_Register(9001, "BadNullFunc", NULL);
    gX_GUI_Template_Register(9002, NULL, gX_Test_RegistryTemplateA);
    gX_GUI_Template_Register(0, "BadZero", gX_Test_RegistryTemplateA);
    if (gX_guiTemplateCount != templateCount) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI REGISTRY FAIL: invalid template accepted");
        errors++;
    }
    gX_GUI_Template_Register(9001, "RegA", gX_Test_RegistryTemplateA);
    if (gX_guiTemplateCount != templateCount + 1) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI REGISTRY FAIL: valid template not registered");
        errors++;
    }
    gX_Test_RegistryCalls = 0;
    gX_Test_RegistryCanvas = -1;
    if (gX_GUI_Template_Dispatch(9001, 7) != 0
        || gX_Test_RegistryCalls != 1 || gX_Test_RegistryCanvas != 7) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI REGISTRY FAIL: template dispatch mismatch");
        errors++;
    }
    gX_GUI_Template_Register(9001, "RegB", gX_Test_RegistryTemplateB);
    gX_GUI_Template_Register(9001, "RegA", gX_Test_RegistryTemplateA);
    gX_Test_RegistryCalls = 0;
    if (gX_guiTemplateCount != templateCount + 1
        || gX_GUI_Template_Dispatch(9001, 3) != 0
        || gX_Test_RegistryCalls != 1) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI REGISTRY FAIL: duplicate template replaced first entry");
        errors++;
    }
    if (gX_GUI_Template_Dispatch(987654, 0) != 1) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI REGISTRY FAIL: unknown template accepted");
        errors++;
    }
    while (gX_guiTemplateCount < GX_GUI_TEMPLATE_REGISTRY_MAX) {
        gX_GUI_Template_Register(10000 + (gX_I32)gX_guiTemplateCount,
            "Fill", gX_Test_RegistryTemplateB);
    }
    if (gX_guiTemplateCount != GX_GUI_TEMPLATE_REGISTRY_MAX) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI REGISTRY FAIL: template registry did not fill");
        errors++;
    }
    gX_GUI_Template_Register(999999, "Overflow", gX_Test_RegistryTemplateB);
    if (gX_guiTemplateCount != GX_GUI_TEMPLATE_REGISTRY_MAX
        || gX_GUI_Template_Dispatch(999999, 0) != 1) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI REGISTRY FAIL: template overflow not bounded");
        errors++;
    }
    memcpy(gX_guiTemplateRegistry, savedTemplates, sizeof(savedTemplates));
    gX_guiTemplateCount = templateCount;

    gX_GUI_ElementTemplate_Register(901, "BadNullFunc", NULL);
    gX_GUI_ElementTemplate_Register(902, NULL, gX_Test_RegistryElementA);
    gX_GUI_ElementTemplate_Register(0, "BadZero", gX_Test_RegistryElementA);
    if (gX_elementTemplateCount != elementCount) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI REGISTRY FAIL: invalid element template accepted");
        errors++;
    }
    gX_GUI_ElementTemplate_Register(901, "RegElemA", gX_Test_RegistryElementA);
    gX_Test_RegistryCalls = 0;
    if (gX_elementTemplateCount != elementCount + 1
        || gX_GUI_ElementTemplate_Dispatch(901, NULL) != 0
        || gX_Test_RegistryCalls != 1) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI REGISTRY FAIL: element template dispatch mismatch");
        errors++;
    }
    gX_GUI_ElementTemplate_Register(901, "RegElemB", gX_Test_RegistryElementB);
    gX_Test_RegistryCalls = 0;
    if (gX_elementTemplateCount != elementCount + 1
        || gX_GUI_ElementTemplate_Dispatch(901, NULL) != 0
        || gX_Test_RegistryCalls != 1) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI REGISTRY FAIL: duplicate element template replaced first entry");
        errors++;
    }
    if (gX_GUI_ElementTemplate_Dispatch(987, NULL) != 1) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI REGISTRY FAIL: unknown element template accepted");
        errors++;
    }
    while (gX_elementTemplateCount < GX_GUI_ELEMENT_TEMPLATE_REGISTRY_MAX) {
        gX_GUI_ElementTemplate_Register(
            20000 + (gX_I32)gX_elementTemplateCount, "Fill",
            gX_Test_RegistryElementB);
    }
    gX_GUI_ElementTemplate_Register(999999, "Overflow",
        gX_Test_RegistryElementB);
    if (gX_elementTemplateCount != GX_GUI_ELEMENT_TEMPLATE_REGISTRY_MAX
        || gX_GUI_ElementTemplate_Dispatch(999999, NULL) != 1) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI REGISTRY FAIL: element overflow not bounded");
        errors++;
    }
    memcpy(gX_elementTemplateRegistry, savedElements, sizeof(savedElements));
    gX_elementTemplateCount = elementCount;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI registry hardening tests: all passed");
    return errors;
}

//[ai: idea=GX-I321, reason="headless GuiTester fixture witnesses: button writes nonzero state and text commit increments"]
static gX_I32 gX_Tests_GUI_GuiTesterWitness(gX_I0)
{
    gX_I32 errors = 0;
    gX_Heap savedCanvases = gui.canvases;
    gX_U32 savedScreenW = maindata.screenWidth;
    gX_U32 savedScreenH = maindata.screenHeight;
    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 1);
    gX_Heap_SetAmount(&gui.canvases, 0);
    if (gX_Heap_Init(&gui.canvases) != 0 || gX_GUI_Add_Canvas() != 0) {
        gX_TraceLog(gX_LOG_INFO, "GUI GUITESTER FAIL: canvas setup");
        errors++;
    } else {
        if (gX_guiTemplateCount == 0) gX_GUI_Template_InitRegistry();
        gX_GUI_Canvas *canvas = (gX_GUI_Canvas*)gui.canvases.data;
        canvas->canvasBox = (gX_Rectangle){0, 0, 1024, 768};
        maindata.screenWidth = 1024;
        maindata.screenHeight = 768;
        gX_GUI_Template_GuiTester_ResetState();
        if (gX_Test_RebuildTemplate(canvas, gX_GUI_TEMPLATE_GUITESTER) != 0) {
            gX_TraceLog(gX_LOG_INFO, "GUI GUITESTER FAIL: build");
            errors++;
        } else {
            gX_GUI_Element *btn =
                gX_Test_FindTextElement(canvas, (const gX_I8*)"Btn", false);
            gX_GUI_Element_Data *data = btn
                ? gX_GUI_Element_Data_Get(btn, 0) : NULL;
            if (!btn || !data || !data->useDataOperator || !data->dst.ptr
                || gX_GUI_Template_GuiTester_ButtonState() != 0) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI GUITESTER FAIL: button binding missing");
                errors++;
            } else {
                btn->state.CLICKED_LEFT = true;
                gX_GUI_Element_Update_Datas(btn);
                btn->state.CLICKED_LEFT = false;
                if (gX_GUI_Template_GuiTester_ButtonState() != 1) {
                    gX_TraceLog(gX_LOG_INFO,
                        "GUI GUITESTER FAIL: button did not write nonzero state");
                    errors++;
                }
            }
            gX_GUI_Element *elements = (gX_GUI_Element*)canvas->elements.data;
            gX_GUI_Element *inputEl = NULL;
            for (gX_U32 i = 0; i < canvas->elements.amount; i++) {
                if (!canvas->elements.meta[i].USED) continue;
                if (elements[i].type == gX_GUI_ELEMENT_TYPE_TEXTINPUT
                    && strcmp((const char*)elements[i].name, "tiText") == 0)
                    inputEl = &elements[i];
            }
            gX_GUI_Element_TextInput *ti = inputEl
                ? gX_GUI_Element_TextInput_Get(inputEl, 0) : NULL;
            if (!inputEl || !ti || !ti->onCommit
                || strcmp((const char*)ti->text, "Hello") != 0) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI GUITESTER FAIL: text input commit hook missing");
                errors++;
            } else {
                ti->onCommit(ti->onCommitUserData);
                if (gX_GUI_Template_GuiTester_CommitCount() != 1) {
                    gX_TraceLog(gX_LOG_INFO,
                        "GUI GUITESTER FAIL: commit count did not increment");
                    errors++;
                }
                if (gX_Test_RebuildTemplate(canvas,
                        gX_GUI_TEMPLATE_GUITESTER) != 0) {
                    errors++;
                } else {
                    elements = (gX_GUI_Element*)canvas->elements.data;
                    inputEl = NULL;
                    for (gX_U32 i = 0; i < canvas->elements.amount; i++) {
                        if (!canvas->elements.meta[i].USED) continue;
                        if (elements[i].type == gX_GUI_ELEMENT_TYPE_TEXTINPUT
                            && strcmp((const char*)elements[i].name, "tiText") == 0)
                            inputEl = &elements[i];
                    }
                    ti = inputEl ? gX_GUI_Element_TextInput_Get(inputEl, 0) : NULL;
                    if (!ti || !ti->onCommit) {
                        gX_TraceLog(gX_LOG_INFO,
                            "GUI GUITESTER FAIL: commit hook lost on rebuild");
                        errors++;
                    } else {
                        ti->onCommit(ti->onCommitUserData);
                        if (gX_GUI_Template_GuiTester_CommitCount() != 2) {
                            gX_TraceLog(gX_LOG_INFO,
                                "GUI GUITESTER FAIL: rebuilt commit hook failed");
                            errors++;
                        }
                    }
                }
            }
        }
        gX_GUI_Template_GuiTester_ResetState();
        if (gX_GUI_Template_GuiTester_ButtonState() != 0
            || gX_GUI_Template_GuiTester_CommitCount() != 0) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI GUITESTER FAIL: reset did not clear witnesses");
            errors++;
        }
        gX_GUI_Canvas_Unload(canvas);
        gX_Heap_DeInit(&gui.canvases);
    }
    maindata.screenWidth = savedScreenW;
    maindata.screenHeight = savedScreenH;
    gX_Heap_Zero(&gui.canvases);
    gui.canvases = savedCanvases;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI GuiTester witness tests: all passed");
    return errors;
}

//[ai: idea=GX-I326, reason="headless regressions for slider format safety and ScrollableList allocation-failure bounds"]
static gX_I32 gX_Tests_GUI_LowLevelHighs(gX_I0)
{
    gX_I32 errors = 0;

    // LL-02: label percents must stay literal while the value uses one numeric conversion.
    {
        gX_GUI_Canvas canvas = {0};
        canvas.state.doNotLoadBuffer = 1;
        if (gX_GUI_Canvas_Load(&canvas) != 0) {
            gX_TraceLog(gX_LOG_INFO, "GUI LOW LEVEL HIGHS FAIL: slider canvas");
            errors++;
        } else {
            canvas.canvasBox = (gX_Rectangle){0, 0, 800, 600};
            gX_F32 value = 0.5f;
            gX_GUI_Builder builder = gX_GUI_Builder_New(&canvas,
                "FmtSlider", "slider format safety", 0);
            gX_GUI_Builder_Widget_Slider(&builder, 0.5f, 0.5f, 2.0f, 0.4f,
                (const gX_I8*)"100% %s %d", &value, 0.0f, 1.0f);
            gX_GUI_Builder_Free(&builder);
            gX_GUI_Element *slider = canvas.elements.amount > 0
                ? &((gX_GUI_Element*)canvas.elements.data)[0] : NULL;
            gX_GUI_Element_Text *label = slider
                ? gX_GUI_Element_Text_Get(slider, 0) : NULL;
            if (!slider || !label) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI LOW LEVEL HIGHS FAIL: slider elements missing");
                errors++;
            } else {
                gX_GUI_Element_Update_Datas(slider);
                if (strcmp((const char*)label->text, "100% %s %d: 0.500") != 0) {
                    gX_TraceLog(gX_LOG_INFO,
                        "GUI LOW LEVEL HIGHS FAIL: slider label format");
                    errors++;
                }
            }
            gX_GUI_Canvas_Unload(&canvas);
        }
    }

    // LL-04: composite ScrollableList construction must stop safely at element capacity.
    {
        static const gX_I8 items[] = "alpha\0beta\0gamma\0delta\0epsilon\0zeta\0eta\0theta\0";
        for (gX_U32 slots = 1; slots <= 8; slots++) {
            gX_GUI_Canvas canvas = {0};
            canvas.state.doNotLoadBuffer = 1;
            if (gX_GUI_Canvas_Load(&canvas) != 0) {
                errors++;
                break;
            }
            canvas.canvasBox = (gX_Rectangle){0, 0, 800, 600};
            gX_Heap_SetMax(&canvas.elements, slots);
            gX_I32 sel = 0, off = 0;
            gX_GUI_Builder builder = gX_GUI_Builder_New(&canvas,
                "CapList", "scroll list capacity", 0);
            gX_GUI_Builder_Widget_ScrollableList(&builder, 1.0f, 1.0f,
                2.0f, 1.8f, items, 8, &sel, &off);
            gX_GUI_Builder_Free(&builder);
            if (canvas.elements.amount > slots) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI LOW LEVEL HIGHS FAIL: scroll list exceeded slots");
                errors++;
            }
            gX_GUI_Canvas_Unload(&canvas);
            if (gX_GUI_Test_ScrollListCountForCanvas(&canvas) != 0) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI LOW LEVEL HIGHS FAIL: unloaded scroll registry");
                errors++;
            }
        }
    }

    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI low-level High tests: all passed");
    return errors;
}

static gX_I8 s_lowMediumCommitSeen[64];
static gX_I32 s_lowMediumCommitCalls = 0;

static gX_I0 gX_Test_LowMediumCommit(gX_I0 *userData) {
    const gX_I8 *external = (const gX_I8*)userData;
    s_lowMediumCommitCalls++;
    snprintf((char*)s_lowMediumCommitSeen, sizeof(s_lowMediumCommitSeen),
        "%s", external ? (const char*)external : "");
}

//[ai: idea=GX-I328, reason="headless regressions for UTF-8 previous-codepoint edits, commit external-buffer sync and inactive/unadmitted focus navigation"]
static gX_I32 gX_Tests_GUI_LowLevelMediums(gX_I0)
{
    gX_I32 errors = 0;
    gX_Input savedInput = input;
    gX_GUI_Canvas_Transition savedTransition = gui.transition;
    gX_I1 savedNativeTextAllowed = gui.nativeTextAllowed;
    gX_I1 savedNativeTextConsumed = gui.nativeTextConsumed;
    gX_Heap savedCanvases = gui.canvases;
    gX_I32 savedFocusCanvas = gui.focusCanvasID;
    gX_I32 savedFocusElement = gui.focusElementID;
    gX_I32 savedRestoreCanvas = gui.focusRestoreCanvasID;
    gX_I32 savedRestoreElement = gui.focusRestoreElementID;
    gX_I1 savedFocusFirst = gui.focusFirstPending;
    gX_I1 savedRefresh = gui.refresh;
    gX_I1 savedFocusEnabled = gui.focusEnabled;
    gX_I1 savedNativeKeyboard = gui.nativeKeyboardAllowed;
    gX_I1 savedToolsInput = gui.toolsInputCaptured;
    gX_I32 savedModalCanvas = gui.modalCanvasID;

    {
        gX_GUI_Canvas canvas = {0};
        canvas.state.doNotLoadBuffer = 1;
        if (gX_GUI_Canvas_Load(&canvas) != 0) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI LOW LEVEL MEDIUM FAIL: text input canvas setup");
            errors++;
        } else {
            canvas.canvasBox = (gX_Rectangle){0, 0, 800, 600};
            gX_I8 field[64] = "old";
            gX_GUI_Builder builder = gX_GUI_Builder_New(&canvas,
                "LowMediumTI", "low-level medium text input", 0);
            gX_GUI_Builder_Widget_TextInput(&builder, 0.5f, 0.5f,
                3.0f, 0.5f, "ti", field, (gX_U32)sizeof(field), 32,
                "ph", false, gX_Test_LowMediumCommit, field);
            gX_GUI_Builder_Free(&builder);
            if (canvas.elements.amount < 1) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI LOW LEVEL MEDIUM FAIL: text input element missing");
                errors++;
            } else {
                gX_GUI_Element *el =
                    &((gX_GUI_Element*)canvas.elements.data)[0];
                gX_GUI_Element_TextInput *ti =
                    gX_GUI_Element_TextInput_Get(el, 0);
                if (!ti) {
                    gX_TraceLog(gX_LOG_INFO,
                        "GUI LOW LEVEL MEDIUM FAIL: text input module missing");
                    errors++;
                } else {
                    el->state.FOCUSED = true;
                    gui.nativeTextAllowed = true;
                    gui.transition = (gX_GUI_Canvas_Transition){0};
                    input = (gX_Input){0};
                    s_lowMediumCommitCalls = 0;
                    s_lowMediumCommitSeen[0] = '\0';
                    input.keyboard.charQueue[0] = '!';
                    input.keyboard.charQueueTail = 1;
                    input.keyboard.charQueueCount = 1;
                    input.keyboard.keys[gX_KEY_ENTER].state.PRESSED = true;
                    gX_GUI_Element_Update_TextInputs(el, &canvas);
                    if (s_lowMediumCommitCalls != 1
                        || strcmp((const char*)s_lowMediumCommitSeen,
                            "old!") != 0
                        || strcmp((const char*)ti->text, "old!") != 0
                        || strcmp((const char*)field, "old!") != 0
                        || !ti->committed) {
                        gX_TraceLog(gX_LOG_INFO,
                            "GUI LOW LEVEL MEDIUM FAIL: commit sync seen='%s' field='%s' text='%s' calls=%d",
                            s_lowMediumCommitSeen, field, ti->text,
                            (gX_I32)s_lowMediumCommitCalls);
                        errors++;
                    }
                    gX_GUI_Element_TextInput_SetText(ti,
                        "a\xc3\xa9\xe4\xb8\xad\xf0\x9f\x98\x80" "b");
                    input = (gX_Input){0};
                    input.keyboard.keys[gX_KEY_LEFT].state.PRESSED = true;
                    gX_GUI_Element_Update_TextInputs(el, &canvas);
                    if (ti->cursorPos != 10) {
                        gX_TraceLog(gX_LOG_INFO,
                            "GUI LOW LEVEL MEDIUM FAIL: Left across ASCII cursor=%u",
                            ti->cursorPos);
                        errors++;
                    }
                    input = (gX_Input){0};
                    input.keyboard.keys[gX_KEY_LEFT].state.PRESSED = true;
                    gX_GUI_Element_Update_TextInputs(el, &canvas);
                    if (ti->cursorPos != 6) {
                        gX_TraceLog(gX_LOG_INFO,
                            "GUI LOW LEVEL MEDIUM FAIL: Left across 4-byte cursor=%u",
                            ti->cursorPos);
                        errors++;
                    }
                    input = (gX_Input){0};
                    input.keyboard.keys[gX_KEY_BACKSPACE].state.PRESSED = true;
                    gX_GUI_Element_Update_TextInputs(el, &canvas);
                    if (strcmp((const char*)ti->text,
                            "a\xc3\xa9\xf0\x9f\x98\x80" "b") != 0
                        || ti->length != 8 || ti->cursorPos != 3) {
                        gX_TraceLog(gX_LOG_INFO,
                            "GUI LOW LEVEL MEDIUM FAIL: Backspace 3-byte text='%s' len=%u cursor=%u",
                            ti->text, ti->length, ti->cursorPos);
                        errors++;
                    }
                    gX_GUI_Element_TextInput_Undo(ti);
                    if (strcmp((const char*)ti->text,
                            "a\xc3\xa9\xe4\xb8\xad\xf0\x9f\x98\x80" "b") != 0) {
                        gX_TraceLog(gX_LOG_INFO,
                            "GUI LOW LEVEL MEDIUM FAIL: UTF-8 undo text='%s'",
                            ti->text);
                        errors++;
                    }
                    input = (gX_Input){0};
                    input.keyboard.keys[gX_KEY_LEFT].state.PRESSED = true;
                    gX_GUI_Element_Update_TextInputs(el, &canvas);
                    if (ti->cursorPos != 3) {
                        gX_TraceLog(gX_LOG_INFO,
                            "GUI LOW LEVEL MEDIUM FAIL: Left across 3-byte cursor=%u",
                            ti->cursorPos);
                        errors++;
                    }
                    input = (gX_Input){0};
                    input.keyboard.keys[gX_KEY_LEFT].state.PRESSED = true;
                    gX_GUI_Element_Update_TextInputs(el, &canvas);
                    if (ti->cursorPos != 1) {
                        gX_TraceLog(gX_LOG_INFO,
                            "GUI LOW LEVEL MEDIUM FAIL: Left across 2-byte cursor=%u",
                            ti->cursorPos);
                        errors++;
                    }
                }
            }
            gX_GUI_Canvas_Unload(&canvas);
        }
    }

    {
        gX_F32 sliderValue = 5.0f;
        gX_Heap_Zero(&gui.canvases);
        gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
        gX_Heap_SetMax(&gui.canvases, 2);
        gX_Heap_SetAmount(&gui.canvases, 0);
        if (gX_Heap_Init(&gui.canvases) != 0 || gX_GUI_Add_Canvas() != 0
            || gX_GUI_Add_Canvas() != 0) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI LOW LEVEL MEDIUM FAIL: focus canvas setup");
            errors++;
        } else {
            gX_GUI_Canvas *canvases = (gX_GUI_Canvas*)gui.canvases.data;
            gX_GUI_Canvas *c0 = &canvases[0];
            gX_GUI_Canvas *c1 = &canvases[1];
            gX_GUI_Builder builder;
            gX_GUI_Element *slider;
            c0->canvasBox = (gX_Rectangle){0, 0, 800, 600};
            gui.canvases.meta[0].UPDATE = true;
            gui.canvases.meta[0].DRAW = true;
            builder = gX_GUI_Builder_New(c0, "TestSlider",
                "test slider", 0);
            gX_GUI_Builder_Widget_Slider(&builder, 0.5f, 0.5f, 2.0f, 0.4f,
                "val", &sliderValue, 0.0f, 10.0f);
            gX_GUI_Builder_Free(&builder);
            slider = c0->elements.amount > 0
                ? &((gX_GUI_Element*)c0->elements.data)[0] : NULL;
            gX_GUI_Builder_Widget_ScrollList_ResetRegistry();
            gX_Test_ScrollSel = 0;
            gX_Test_ScrollOff = 0;
            if (!slider || gX_Test_BuildScrollList(1) != 0) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI LOW LEVEL MEDIUM FAIL: focus widgets missing");
                errors++;
            } else {
                gX_GUI_Element *row = gX_Test_FindTextElement(c1,
                    (const gX_I8*)"alpha", false);
                gX_I32 rowSlot = row
                    ? (gX_I32)(row - (gX_GUI_Element*)c1->elements.data) : -1;
                slider->visible = 1;
                input = (gX_Input){0};
                input.mouse.coord = (gX_F32v2){-100.0f, -100.0f};
                gui.focusEnabled = true;
                gui.nativeKeyboardAllowed = true;
                gui.toolsInputCaptured = false;
                gui.modalCanvasID = -1;
                gui.transition = (gX_GUI_Canvas_Transition){0};
                gui.focusRestoreCanvasID = -1;
                gui.focusRestoreElementID = -1;
                gui.focusFirstPending = false;
                gui.focusCanvasID = -1;
                gui.focusElementID = -1;
                if (rowSlot < 0 || !gX_GUI_Focus_Set(0, 0)
                    || !gX_GUI_Focus_Set(1, rowSlot)) {
                    gX_TraceLog(gX_LOG_INFO,
                        "GUI LOW LEVEL MEDIUM FAIL: focus setup (%d)", rowSlot);
                    errors++;
                } else {
                    if (!gX_GUI_Focus_Set(0, 0)) errors++;
                    c0->editLock = true;
                    input = (gX_Input){0};
                    input.keyboard.keys[gX_KEY_LEFT].state.PRESSED = true;
                    gX_GUI_Test_KeyboardFocusUpdate();
                    if (fabsf(sliderValue - 5.0f) > 0.001f) {
                        gX_TraceLog(gX_LOG_INFO,
                            "GUI LOW LEVEL MEDIUM FAIL: edit-locked slider adjusted to %f",
                            (double)sliderValue);
                        errors++;
                    }
                    c0->editLock = false;
                    if (!gX_GUI_Focus_Set(0, 0)) errors++;
                    gui.canvases.meta[0].UPDATE = false;
                    input = (gX_Input){0};
                    input.keyboard.keys[gX_KEY_PAGE_UP].state.PRESSED = true;
                    gX_GUI_Test_KeyboardFocusUpdate();
                    if (fabsf(sliderValue - 5.0f) > 0.001f) {
                        gX_TraceLog(gX_LOG_INFO,
                            "GUI LOW LEVEL MEDIUM FAIL: inactive-canvas slider adjusted to %f",
                            (double)sliderValue);
                        errors++;
                    }
                    gui.canvases.meta[0].UPDATE = true;
                    if (!gX_GUI_Focus_Set(0, 0)) errors++;
                    slider->state.DISABLED = true;
                    input = (gX_Input){0};
                    input.keyboard.keys[gX_KEY_RIGHT].state.PRESSED = true;
                    gX_GUI_Test_KeyboardFocusUpdate();
                    if (fabsf(sliderValue - 5.0f) > 0.001f) {
                        gX_TraceLog(gX_LOG_INFO,
                            "GUI LOW LEVEL MEDIUM FAIL: disabled slider adjusted to %f",
                            (double)sliderValue);
                        errors++;
                    }
                    slider->state.DISABLED = false;
                    if (!gX_GUI_Focus_Set(1, rowSlot)) errors++;
                    c1->editLock = true;
                    input = (gX_Input){0};
                    input.keyboard.keys[gX_KEY_DOWN].state.PRESSED = true;
                    gX_GUI_Test_KeyboardFocusUpdate();
                    if (gX_Test_ScrollSel != 0 || gX_Test_ScrollOff != 0) {
                        gX_TraceLog(gX_LOG_INFO,
                            "GUI LOW LEVEL MEDIUM FAIL: edit-locked list moved sel=%d off=%d",
                            gX_Test_ScrollSel, gX_Test_ScrollOff);
                        errors++;
                    }
                    c1->editLock = false;
                    if (!gX_GUI_Focus_Set(1, rowSlot)) errors++;
                    gui.canvases.meta[1].UPDATE = false;
                    input = (gX_Input){0};
                    input.keyboard.keys[gX_KEY_PAGE_DOWN].state.PRESSED = true;
                    gX_GUI_Test_KeyboardFocusUpdate();
                    if (gX_Test_ScrollSel != 0 || gX_Test_ScrollOff != 0) {
                        gX_TraceLog(gX_LOG_INFO,
                            "GUI LOW LEVEL MEDIUM FAIL: inactive-canvas list moved sel=%d off=%d",
                            gX_Test_ScrollSel, gX_Test_ScrollOff);
                        errors++;
                    }
                    gui.canvases.meta[1].UPDATE = true;
                    if (!gX_GUI_Focus_Set(1, rowSlot)) errors++;
                    row = gX_Test_FindTextElement(c1,
                        (const gX_I8*)"alpha", false);
                    if (row) row->state.DISABLED = true;
                    input = (gX_Input){0};
                    input.keyboard.keys[gX_KEY_DOWN].state.PRESSED = true;
                    gX_GUI_Test_KeyboardFocusUpdate();
                    if (gX_Test_ScrollSel != 0 || gX_Test_ScrollOff != 0) {
                        gX_TraceLog(gX_LOG_INFO,
                            "GUI LOW LEVEL MEDIUM FAIL: disabled row list moved sel=%d off=%d",
                            gX_Test_ScrollSel, gX_Test_ScrollOff);
                        errors++;
                    }
                    if (row) row->state.DISABLED = false;
                }
            }
            gX_GUI_Builder_Widget_ScrollList_ResetRegistry();
            for (gX_I32 i = 0; i < 2; i++)
                gX_GUI_Canvas_Unload(&canvases[i]);
            gX_Heap_DeInit(&gui.canvases);
        }
    }

    gX_Test_ScrollSel = 0;
    gX_Test_ScrollOff = 0;
    gui.focusCanvasID = savedFocusCanvas;
    gui.focusElementID = savedFocusElement;
    gui.focusRestoreCanvasID = savedRestoreCanvas;
    gui.focusRestoreElementID = savedRestoreElement;
    gui.focusFirstPending = savedFocusFirst;
    gui.refresh = savedRefresh;
    gui.focusEnabled = savedFocusEnabled;
    gui.nativeKeyboardAllowed = savedNativeKeyboard;
    gui.toolsInputCaptured = savedToolsInput;
    gui.modalCanvasID = savedModalCanvas;
    gui.transition = savedTransition;
    gui.nativeTextAllowed = savedNativeTextAllowed;
    gui.nativeTextConsumed = savedNativeTextConsumed;
    input = savedInput;
    gX_Heap_Zero(&gui.canvases);
    gui.canvases = savedCanvases;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI low-level Medium tests: all passed");
    return errors;
}

//[ai: idea=GX-I335, reason="headless transformed-canvas slider click maps cursor into buffer space and current rect bounds"]
static gX_I32 gX_Tests_GUI_SliderTransform(gX_I0)
{
    gX_I32 errors = 0;
    gX_Input savedInput = input;
    gX_GUI_OcclusionCheck savedOcclusion = gui.occlusion;
    gX_Heap savedCanvases = gui.canvases;
    gX_I32 savedFocusCanvas = gui.focusCanvasID;
    gX_I32 savedFocusElement = gui.focusElementID;
    gX_I32 savedModal = gui.modalCanvasID;
    gX_I1 savedCaptureActive = gui.pointerCaptureActive;
    gX_I32 savedCaptureCanvas = gui.pointerCaptureCanvasID;
    gX_I32 savedCaptureElement = gui.pointerCaptureElementID;
    gX_F32 sliderValue = 5.0f;
    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 1);
    gX_Heap_SetAmount(&gui.canvases, 0);
    if (gX_Heap_Init(&gui.canvases) != 0 || gX_GUI_Add_Canvas() != 0) {
        gX_TraceLog(gX_LOG_INFO, "GUI SLIDER TRANSFORM FAIL: canvas setup");
        errors++;
    } else {
        gX_GUI_Canvas *canvas = (gX_GUI_Canvas*)gui.canvases.data;
        canvas->canvasBox = (gX_Rectangle){0, 0, 800, 600};
        canvas->buffer.width = 800;
        canvas->buffer.height = 600;
        canvas->buffer.loadingState.loaded = true;
        gui.canvases.meta[0].UPDATE = true;
        gui.canvases.meta[0].DRAW = true;
        gX_GUI_Builder builder = gX_GUI_Builder_New(canvas,
            "SliderTransform", "slider transform", 0);
        gX_GUI_Builder_Widget_Slider(&builder, 1.0f, 1.0f, 4.0f, 0.5f,
            "vol", &sliderValue, 0.0f, 10.0f);
        gX_GUI_Builder_Free(&builder);
        gX_GUI_Element *slider = canvas->elements.amount > 0
            ? &((gX_GUI_Element*)canvas->elements.data)[0] : NULL;
        if (!slider) {
            gX_TraceLog(gX_LOG_INFO, "GUI SLIDER TRANSFORM FAIL: slider missing");
            errors++;
        } else {
            canvas->canvasOffset = (gX_F32v2){37.0f, -19.0f};
            canvas->canvasScale = (gX_F32v2){1.3f, 0.7f};
            canvas->canvasAngle = 23.0f;
            gui.modalCanvasID = -1;
            gui.pointerCaptureActive = false;
            for (gX_I32 pass = 0; pass < 2; pass++) {
                if (pass == 1) {
                    slider->rect.x += 48.0f;
                    slider->rect.y += 12.0f;
                    sliderValue = 1.0f;
                }
                gX_F32 frac = pass == 0 ? 0.25f : 0.75f;
                gX_F32v2 bufferPoint = {
                    slider->rect.x + slider->rect.width * frac,
                    slider->rect.y + slider->rect.height * 0.5f};
                gX_F32v2 gamePoint = {0, 0};
                if (!gX_GUI_Canvas_ToScreenPoint(canvas, bufferPoint,
                        &gamePoint)) {
                    errors++;
                    continue;
                }
                input = (gX_Input){0};
                input.mouse.coord = gamePoint;
                input.mouse.leftButton.DOWN = true;
                gui.occlusion.canvasPtr = canvas;
                gui.occlusion.elementPtr = slider;
                gui.occlusion.canvasID = 0;
                gui.occlusion.elementID = 0;
                slider->state.PRESSED_LEFT = false;
                slider->state.DRAGGED_LEFT = false;
                gX_GUI_Element_Update(slider, canvas);
                gX_F32 expect = pass == 0 ? 2.5f : 7.5f;
                if (fabsf(sliderValue - expect) > 0.08f) {
                    gX_TraceLog(gX_LOG_INFO,
                        "GUI SLIDER TRANSFORM FAIL: pass=%d value=%.3f expected=%.3f",
                        pass, (double)sliderValue, (double)expect);
                    errors++;
                }
            }
        }
        canvas->buffer.loadingState.load = false;
        canvas->buffer.loadingState.loaded = false;
        gX_GUI_Canvas_Unload(canvas);
        gX_Heap_DeInit(&gui.canvases);
    }
    gX_Heap_Zero(&gui.canvases);
    gui.canvases = savedCanvases;
    gui.occlusion = savedOcclusion;
    gui.focusCanvasID = savedFocusCanvas;
    gui.focusElementID = savedFocusElement;
    gui.modalCanvasID = savedModal;
    gui.pointerCaptureActive = savedCaptureActive;
    gui.pointerCaptureCanvasID = savedCaptureCanvas;
    gui.pointerCaptureElementID = savedCaptureElement;
    input = savedInput;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI slider transform tests: all passed");
    return errors;
}

//[ai: idea=GX-I335, reason="headless Settings dirty tracking compares persisted fields with the saved baseline"]
static gX_I32 gX_Tests_GUI_SettingsDirtyTracking(gX_I0)
{
    gX_I32 errors = 0;
    gX_Settings savedSettings = settings;
    const gX_I8 *oldNoSave = getenv("GX_NO_SETTINGS_SAVE");
    gX_I8 savedNoSave[32] = {0};
    gX_I1 hadNoSave = oldNoSave && strlen((const char*)oldNoSave)
        < sizeof(savedNoSave);
    if (hadNoSave) strcpy((char*)savedNoSave, (const char*)oldNoSave);
    setenv("GX_NO_SETTINGS_SAVE", "1", 1);
    settings.resetFlag = false;
    settings.applyFlag = false;
    settings.saveFlag = false;
    settings.dirtyFlag = false;
    gX_Settings_Update();
    if (gX_Settings_Save() != 0) errors++;
    settings.dirtyFlag = false;
    gX_Settings_Update();
    if (settings.dirtyFlag) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI SETTINGS DIRTY FAIL: unchanged update marked dirty");
        errors++;
    }
    settings.masterVolume = 1.37f;
    gX_Settings_Update();
    if (!settings.dirtyFlag) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI SETTINGS DIRTY FAIL: direct slider field edit stayed clean");
        errors++;
    }
    settings.dirtyFlag = false;
    if (gX_Settings_Save() != 0) errors++;
    {
        gX_GUI_Canvas canvas = {0};
        canvas.state.doNotLoadBuffer = 1;
        if (gX_GUI_Canvas_Load(&canvas) != 0) {
            errors++;
        } else {
            canvas.canvasBox = (gX_Rectangle){0, 0, 800, 600};
            gX_GUI_Builder builder = gX_GUI_Builder_New(&canvas,
                "SettingsDirty", "settings dirty slider", 0);
            gX_GUI_Builder_Widget_Slider(&builder, 0.5f, 0.5f, 2.0f, 0.4f,
                "sens", &settings.cameraSens, 0.5f, 10.0f);
            gX_GUI_Builder_Free(&builder);
            gX_GUI_Element *slider = canvas.elements.amount > 0
                ? &((gX_GUI_Element*)canvas.elements.data)[0] : NULL;
            gX_F32 before = settings.cameraSens;
            if (!slider || !gX_GUI_Test_FocusAdjustSlider(slider, 1, false)) {
                errors++;
            } else {
                gX_Settings_Update();
                if (!settings.dirtyFlag
                    || fabsf(settings.cameraSens - before) < 0.001f) {
                    gX_TraceLog(gX_LOG_INFO,
                        "GUI SETTINGS DIRTY FAIL: keyboard slider edit stayed clean (%.3f)",
                        (double)settings.cameraSens);
                    errors++;
                }
            }
            gX_GUI_Canvas_Unload(&canvas);
        }
    }
    if (hadNoSave)
        setenv("GX_NO_SETTINGS_SAVE", (const char*)savedNoSave, 1);
    else
        unsetenv("GX_NO_SETTINGS_SAVE");
    settings = savedSettings;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI Settings dirty tracking tests: all passed");
    return errors;
}

//[ai: idea=GX-I324, reason="headless Settings refresh regressions: header/level alignment, override subtitle, cards and Basic info card, binding card"]
static gX_I32 gX_Tests_GUI_SettingsRefresh(gX_I0)
{
    gX_I32 errors = 0;
    gX_GUI_Style savedStyle = gui.style;
    gX_Settings savedSettings = settings;
    gX_Heap savedCanvases = gui.canvases;
    gX_U32 savedScreenW = maindata.screenWidth;
    gX_U32 savedScreenH = maindata.screenHeight;
    const gX_I8 *oldEnv = (const gX_I8*)getenv("GX_UI_LEVEL");
    gX_I8 savedEnv[64] = {0};
    gX_I1 hadEnv = false;
    if (oldEnv && strlen((const char*)oldEnv) < sizeof(savedEnv)) {
        strcpy((char*)savedEnv, (const char*)oldEnv);
        hadEnv = true;
    }
    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 1);
    gX_Heap_SetAmount(&gui.canvases, 0);
    if (gX_Heap_Init(&gui.canvases) != 0 || gX_GUI_Add_Canvas() != 0) {
        gX_TraceLog(gX_LOG_INFO, "GUI SETTINGS REFRESH FAIL: canvas setup");
        errors++;
    } else {
        if (gX_guiTemplateCount == 0) gX_GUI_Template_InitRegistry();
        gX_GUI_Canvas *canvas = (gX_GUI_Canvas*)gui.canvases.data;
        gX_Color tokenOverlay = {12, 34, 56, 255};
        canvas->canvasBox = (gX_Rectangle){0, 0, 1024, 768};
        maindata.screenWidth = 1024;
        maindata.screenHeight = 768;
        gui.style.a11y.surfaceOverlay = tokenOverlay;

        unsetenv("GX_UI_LEVEL");
        settings.uiLevel = GX_SETTINGS_UI_EXPERT;
        settings.toolKeyboardNav = false;
        settings.bindView = false;
        if (gX_Test_RebuildTemplate(canvas, gX_GUI_TEMPLATE_SETTINGS) != 0) {
            errors++;
        } else {
            gX_GUI_Element *title = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"SETTINGS", false);
            gX_GUI_Element *rb = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"( ) Basic", false);
            gX_GUI_Element *ra = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"( ) Advanced", false);
            gX_GUI_Element *re = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"(*) Expert", false);
            gX_U32 cards = 0;
            gX_GUI_Element *elements = (gX_GUI_Element*)canvas->elements.data;
            for (gX_U32 i = 0; i < canvas->elements.amount; i++) {
                if (!canvas->elements.meta[i].USED) continue;
                if (gX_Test_ColorEq(elements[i].color, tokenOverlay)) cards++;
            }
            if (!title || title->stateRendering.TEXT_CENTER_X
                || !title->stateRendering.TEXT_CENTER_Y
                || fabsf(title->rect.x - 0.98f * 128.0f) > 1.0f
                || !rb || !ra || !re
                || fabsf(rb->rect.x - 3.25f * 128.0f) > 1.0f
                || fabsf(ra->rect.x - 4.50f * 128.0f) > 1.0f
                || fabsf(re->rect.x - 6.05f * 128.0f) > 1.0f
                || fabsf(ra->rect.x - (rb->rect.x + rb->rect.width)
                    - 0.10f * 128.0f) > 1.0f
                || fabsf(re->rect.x - (ra->rect.x + ra->rect.width)
                    - 0.10f * 128.0f) > 1.0f
                || cards != 5) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI SETTINGS REFRESH FAIL: header/cards wrong (%u cards)", cards);
                errors++;
            }
        }

        settings.uiLevel = GX_SETTINGS_UI_BASIC;
        setenv("GX_UI_LEVEL", "advanced", 1);
        if (gX_Test_RebuildTemplate(canvas, gX_GUI_TEMPLATE_SETTINGS) != 0) {
            errors++;
        } else {
            gX_GUI_Element *sub = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"Effective level:", true);
            gX_GUI_Element *stored = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"(*) Basic", false);
            gX_GUI_Element *adv = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"Tool Keyboard Nav: OFF", false);
            if (!sub || !stored || !adv
                || !strstr((const char*)gX_GUI_Element_Text_Get(sub, 0)->text,
                    "Advanced (override)")) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI SETTINGS REFRESH FAIL: override indication wrong");
                errors++;
            }
        }

        setenv("GX_UI_LEVEL", "basic", 1);
        if (gX_Test_RebuildTemplate(canvas, gX_GUI_TEMPLATE_SETTINGS) != 0) {
            errors++;
        } else {
            gX_GUI_Element *info = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"Advanced options", false);
            gX_GUI_Element *line = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"Tool Keyboard Nav\n", true);
            gX_GUI_Element *adv = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"Tool Keyboard Nav: OFF", false);
            gX_U32 cards = 0;
            gX_GUI_Element *elements = (gX_GUI_Element*)canvas->elements.data;
            for (gX_U32 i = 0; i < canvas->elements.amount; i++) {
                if (!canvas->elements.meta[i].USED) continue;
                if (gX_Test_ColorEq(elements[i].color, tokenOverlay)) cards++;
            }
            if (!info || !line || adv || cards != 6) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI SETTINGS REFRESH FAIL: Basic info/card count wrong (%u)", cards);
                errors++;
            }
        }
        unsetenv("GX_UI_LEVEL");

        settings.uiLevel = GX_SETTINGS_UI_EXPERT;
        settings.bindView = true;
        if (gX_Test_RebuildTemplate(canvas, gX_GUI_TEMPLATE_SETTINGS) != 0) {
            errors++;
        } else {
            gX_GUI_Element *title = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"KEYBOARD BINDINGS", false);
            gX_GUI_Element *lab = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"Move Fwd", false);
            gX_U32 cards = 0;
            gX_GUI_Element *elements = (gX_GUI_Element*)canvas->elements.data;
            for (gX_U32 i = 0; i < canvas->elements.amount; i++) {
                if (!canvas->elements.meta[i].USED) continue;
                if (gX_Test_ColorEq(elements[i].color, tokenOverlay)) cards++;
            }
            if (!title || !lab || cards != 1
                || !lab->stateRendering.TEXT_CENTER_Y) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI SETTINGS REFRESH FAIL: binding card wrong (%u)", cards);
                errors++;
            }
        }
        settings.bindView = false;
        gX_GUI_Canvas_Unload(canvas);
        gX_Heap_DeInit(&gui.canvases);
    }
    if (hadEnv) setenv("GX_UI_LEVEL", (const char*)savedEnv, 1);
    else unsetenv("GX_UI_LEVEL");
    gui.style = savedStyle;
    settings = savedSettings;
    maindata.screenWidth = savedScreenW;
    maindata.screenHeight = savedScreenH;
    gX_Heap_Zero(&gui.canvases);
    gui.canvases = savedCanvases;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI Settings refresh tests: all passed");
    return errors;
}

//[ai: idea=GX-I318, reason="headless regressions for lab caption strips/card balance, title footer spacing and telemetry columns"]
static gX_I32 gX_Tests_GUI_VisualPolish(gX_I0)
{
    gX_I32 errors = 0;
    gX_GUI_Style savedStyle = gui.style;
    gX_Heap savedCanvases = gui.canvases;
    gX_I32 savedView = gX_GUI_Template_TitleGX_GetView();
    gX_I32 savedScene = maindata.masterIndex;
    gX_U32 savedScreenW = maindata.screenWidth;
    gX_U32 savedScreenH = maindata.screenHeight;
    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 1);
    gX_Heap_SetAmount(&gui.canvases, 0);
    if (gX_Heap_Init(&gui.canvases) != 0 || gX_GUI_Add_Canvas() != 0) {
        gX_TraceLog(gX_LOG_INFO, "GUI VISUAL POLISH FAIL: canvas setup");
        errors++;
    } else {
        if (gX_guiTemplateCount == 0) gX_GUI_Template_InitRegistry();
        gX_GUI_Canvas *canvas = (gX_GUI_Canvas*)gui.canvases.data;
        gX_Color tokenSunken = {21, 32, 43, 255};
        gX_Color tokenOnSunken = {54, 65, 76, 255};
        gX_Color tokenPanelDark = {22, 44, 66, 200};
        gX_Color tokenOnOverlay = {110, 120, 130, 255};
        canvas->canvasBox = (gX_Rectangle){0, 0, 1024, 768};
        maindata.screenWidth = 1024;
        maindata.screenHeight = 768;
        maindata.masterIndex = gX_SCENE_TITLE;
        gui.style.a11y.surfaceSunken = tokenSunken;
        gui.style.a11y.textOnSunken = tokenOnSunken;
        gui.style.shared.panelDark = tokenPanelDark;
        gui.style.a11y.textOnOverlay = tokenOnOverlay;

        if (gX_Test_RebuildTemplate(canvas, gX_GUI_TEMPLATE_MATERIALSLAB) != 0) {
            errors++;
        } else {
            gX_GUI_Element *flat =
                gX_Test_FindTextElement(canvas, (const gX_I8*)"FLAT", false);
            gX_GUI_Element *plastic =
                gX_Test_FindTextElement(canvas, (const gX_I8*)"PLASTIC", false);
            gX_GUI_Element *glass =
                gX_Test_FindTextElement(canvas, (const gX_I8*)"GLASS", false);
            gX_GUI_Element *metal =
                gX_Test_FindTextElement(canvas, (const gX_I8*)"METAL", false);
            gX_GUI_Element *desc = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"Five surface responses", true);
            gX_GUI_Element_Text *ft = flat
                ? gX_GUI_Element_Text_Get(flat, 0) : NULL;
            if (!flat || !plastic || !glass || !metal || !desc || !ft
                || fabsf(flat->rect.x - 102.4f) > 0.5f
                || fabsf(plastic->rect.x + plastic->rect.width
                    - (1024.0f - 102.4f)) > 0.5f
                || fabsf(glass->rect.x - 185.6f) > 0.5f
                || fabsf(metal->rect.x + metal->rect.width
                    - (1024.0f - 185.6f)) > 0.5f
                || flat->rect.height < 50.0f
                || !gX_Test_ColorEq(flat->color, tokenSunken)
                || !gX_Test_ColorEq(ft->color, tokenOnSunken)
                || fabsf(desc->rect.x - 102.4f) > 0.5f) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI VISUAL POLISH FAIL: MaterialsLab balance/caption wrong");
                errors++;
            }
        }

        if (gX_Test_RebuildTemplate(canvas, gX_GUI_TEMPLATE_SHADERLAB) != 0) {
            errors++;
        } else {
            gX_GUI_Element *frost =
                gX_Test_FindTextElement(canvas, (const gX_I8*)"FROST", false);
            gX_GUI_Element *lens =
                gX_Test_FindTextElement(canvas, (const gX_I8*)"LENS", false);
            gX_GUI_Element_Text *ft = frost
                ? gX_GUI_Element_Text_Get(frost, 0) : NULL;
            if (!frost || !lens || !ft
                || fabsf(frost->rect.x - 102.4f) > 0.5f
                || fabsf(lens->rect.x + lens->rect.width
                    - (1024.0f - 102.4f)) > 0.5f
                || !gX_Test_ColorEq(frost->color, tokenSunken)
                || !gX_Test_ColorEq(ft->color, tokenOnSunken)) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI VISUAL POLISH FAIL: ShaderLab balance/caption wrong");
                errors++;
            }
        }

        if (gX_Test_RebuildTemplate(canvas, gX_GUI_TEMPLATE_DEBUGDISPLAY) != 0) {
            errors++;
        } else {
            gX_GUI_Element *panel = &((gX_GUI_Element*)canvas->elements.data)[0];
            gX_GUI_Element *label =
                gX_Test_FindTextElement(canvas, (const gX_I8*)"screen", false);
            gX_GUI_Element *value =
                gX_Test_FindTextElement(canvas, (const gX_I8*)"1024x768", false);
            gX_GUI_Element *header =
                gX_Test_FindTextElement(canvas, (const gX_I8*)"debug display", false);
            if (!label || !value || !header
                || fabsf(label->rect.x - 16.0f) > 0.5f
                || fabsf(value->rect.x - 108.0f) > 0.5f
                || fabsf(label->rect.y - value->rect.y) > 0.5f
                || !gX_Test_ColorEq(panel->color, tokenPanelDark)
                || !gX_Test_ColorEq(
                    gX_GUI_Element_Text_Get(label, 0)->color, tokenOnSunken)
                || !gX_Test_ColorEq(
                    gX_GUI_Element_Text_Get(value, 0)->color, tokenOnOverlay)) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI VISUAL POLISH FAIL: DebugDisplay alignment/tokens wrong");
                errors++;
            }
        }

        gX_GUI_Template_TitleGX_SetView(0);
        if (gX_Test_RebuildTemplate(canvas, gX_GUI_TEMPLATE_TITLEGX) != 0) {
            errors++;
        } else {
            gX_GUI_Element *hint = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"ARROWS SELECT", true);
            gX_GUI_Element *help =
                gX_Test_FindTextElement(canvas, (const gX_I8*)"HELP", false);
            gX_GUI_Element *version = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"gX ENGINE  /  v0.46.0", true);
            if (!hint || !help || !version
                || hint->rect.x + hint->rect.width > help->rect.x - 24.0f
                || fabsf(hint->rect.y - help->rect.y) > 0.5f
                || fabsf(hint->rect.height - help->rect.height) > 0.5f
                || !hint->stateRendering.TEXT_CENTER_Y
                || version->stateRendering.TEXT_SHADOW) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI VISUAL POLISH FAIL: title footer/version wrong");
                errors++;
            }
        }
        gX_GUI_Canvas_Unload(canvas);
        gX_Heap_DeInit(&gui.canvases);
    }
    gui.style = savedStyle;
    gX_GUI_Template_TitleGX_SetView(savedView);
    maindata.masterIndex = savedScene;
    maindata.screenWidth = savedScreenW;
    maindata.screenHeight = savedScreenH;
    gX_Heap_Zero(&gui.canvases);
    gui.canvases = savedCanvases;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI visual polish tests: all passed");
    return errors;
}

//[ai: idea=GX-I327, reason="headless regressions for ShaderLab lower-row columns, ThemLab hero label and three-row list, EscapeMenu hint centering"]
static gX_I32 gX_Tests_GUI_AuditPolish(gX_I0)
{
    gX_I32 errors = 0;
    gX_GUI_Style savedStyle = gui.style;
    gX_Settings savedSettings = settings;
    gX_Heap savedCanvases = gui.canvases;
    gX_I1 savedY2K = arguments.cartridgeY2K;
    gX_I1 savedRay1 = arguments.cartridgeRay1;
    gX_I1 savedParticle = arguments.cartridgeParticle;
    gX_U32 savedScreenW = maindata.screenWidth;
    gX_U32 savedScreenH = maindata.screenHeight;
    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 1);
    gX_Heap_SetAmount(&gui.canvases, 0);
    if (gX_Heap_Init(&gui.canvases) != 0 || gX_GUI_Add_Canvas() != 0) {
        gX_TraceLog(gX_LOG_INFO, "GUI AUDIT POLISH FAIL: canvas setup");
        errors++;
    } else {
        if (gX_guiTemplateCount == 0) gX_GUI_Template_InitRegistry();
        gX_GUI_Canvas *canvas = (gX_GUI_Canvas*)gui.canvases.data;
        canvas->canvasBox = (gX_Rectangle){0, 0, 1024, 768};
        maindata.screenWidth = 1024;
        maindata.screenHeight = 768;
        arguments.cartridgeY2K = false;
        arguments.cartridgeRay1 = false;
        arguments.cartridgeParticle = false;

        if (gX_Test_RebuildTemplate(canvas, gX_GUI_TEMPLATE_SHADERLAB) != 0) {
            errors++;
        } else {
            gX_GUI_Element *frost = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"FROST", false);
            gX_GUI_Element *glass = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"GLASS", false);
            gX_GUI_Element *lens = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"LENS", false);
            gX_GUI_Element *chroma = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"CHROMA", false);
            gX_GUI_Element *grade = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"GRADE", false);
            gX_GUI_Element *poster = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"POSTER", false);
            if (!frost || !glass || !lens || !chroma || !grade || !poster
                || fabsf(chroma->rect.x - 0.80f * 128.0f) > 0.5f
                || fabsf(grade->rect.x - 3.00f * 128.0f) > 0.5f
                || fabsf(poster->rect.x - 5.20f * 128.0f) > 0.5f
                || fabsf(chroma->rect.x - frost->rect.x) > 0.5f
                || fabsf(grade->rect.x - glass->rect.x) > 0.5f
                || fabsf(poster->rect.x - lens->rect.x) > 0.5f
                || fabsf(chroma->rect.width - frost->rect.width) > 0.5f
                || fabsf(grade->rect.width - glass->rect.width) > 0.5f
                || fabsf(poster->rect.width - lens->rect.width) > 0.5f
                || fabsf(grade->rect.y - chroma->rect.y) > 0.5f
                || fabsf(poster->rect.y - chroma->rect.y) > 0.5f
                || chroma->rect.y <= frost->rect.y) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI AUDIT POLISH FAIL: ShaderLab lower row columns");
                errors++;
            }
        }

        gX_GUI_Template_ThemLab_ResetState();
        if (gX_Test_RebuildTemplate(canvas, gX_GUI_TEMPLATE_THEMLAB) != 0) {
            errors++;
        } else {
            gX_GUI_Element *hero = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"hero band", false);
            gX_GUI_Element *row0 = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"continue", false);
            gX_GUI_Element *row1 = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"new game", false);
            gX_GUI_Element *row2 = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"load game", false);
            gX_GUI_Element *row3 = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"settings", false);
            if (!hero || !hero->stateRendering.TEXT_CENTER_X
                || !hero->stateRendering.TEXT_CENTER_Y
                || fabsf(hero->rect.x - 5.20f * 128.0f) > 0.5f
                || fabsf(hero->rect.y - 0.82f * 96.0f) > 0.5f
                || fabsf(hero->rect.width - 2.50f * 128.0f) > 0.5f
                || fabsf(hero->rect.height - 0.40f * 96.0f) > 0.5f) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI AUDIT POLISH FAIL: ThemLab hero label centering");
                errors++;
            }
            if (!row0 || !row1 || !row2 || row3
                || fabsf(row0->rect.x - 0.15f * 128.0f) > 0.5f
                || fabsf(row1->rect.y - row0->rect.y
                    - 0.6f * 96.0f) > 0.5f
                || fabsf(row2->rect.y - row1->rect.y
                    - 0.6f * 96.0f) > 0.5f
                || row2->rect.y + row2->rect.height
                    > 6.25f * 96.0f + 0.5f) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI AUDIT POLISH FAIL: ThemLab three-row list");
                errors++;
            }
        }

        if (gX_Test_RebuildTemplate(canvas, gX_GUI_TEMPLATE_ESCAPEMENU) != 0) {
            errors++;
        } else {
            gX_GUI_Element *hint = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"ESC to close", false);
            if (!hint || !hint->stateRendering.TEXT_CENTER_X
                || !hint->stateRendering.TEXT_CENTER_Y) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI AUDIT POLISH FAIL: EscapeMenu hint centering");
                errors++;
            }
        }
        arguments.cartridgeY2K = true;
        if (gX_Test_RebuildTemplate(canvas, gX_GUI_TEMPLATE_ESCAPEMENU) != 0) {
            errors++;
        } else {
            gX_GUI_Element *hint = gX_Test_FindTextElement(canvas,
                (const gX_I8*)"F6 STEP", true);
            if (!hint || !hint->stateRendering.TEXT_CENTER_X
                || !hint->stateRendering.TEXT_CENTER_Y) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI AUDIT POLISH FAIL: console hint centering");
                errors++;
            }
        }
        gX_GUI_Canvas_Unload(canvas);
        gX_Heap_DeInit(&gui.canvases);
    }
    arguments.cartridgeY2K = savedY2K;
    arguments.cartridgeRay1 = savedRay1;
    arguments.cartridgeParticle = savedParticle;
    gui.style = savedStyle;
    settings = savedSettings;
    maindata.screenWidth = savedScreenW;
    maindata.screenHeight = savedScreenH;
    gX_Heap_Zero(&gui.canvases);
    gui.canvases = savedCanvases;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI audit polish tests: all passed");
    return errors;
}

//[ai: idea=GX-I329, reason="headless regressions for opaque GuiEditor sidebars and shared title view/callback metadata"]
static gX_I32 gX_Tests_GUI_CurrentAuditPolish(gX_I0)
{
    gX_I32 errors = 0;
    gX_GUI_Style savedStyle = gui.style;
    gX_Settings savedSettings = settings;
    gX_Heap savedCanvases = gui.canvases;
    gX_I32 savedFocusCanvas = gui.focusCanvasID;
    gX_I32 savedFocusElement = gui.focusElementID;
    gX_I32 savedRestoreCanvas = gui.focusRestoreCanvasID;
    gX_I32 savedRestoreElement = gui.focusRestoreElementID;
    gX_I1 savedFocusFirst = gui.focusFirstPending;
    gX_I1 savedRefresh = gui.refresh;
    gX_I1 savedFocusEnabled = gui.focusEnabled;
    gX_I1 savedNativeKeyboard = gui.nativeKeyboardAllowed;
    gX_I1 savedToolsInput = gui.toolsInputCaptured;
    gX_I32 savedModalCanvas = gui.modalCanvasID;
    gX_GUI_Canvas_Transition savedTransition = gui.transition;
    gX_Input savedInput = input;
    gX_I32 savedView = gX_GUI_Template_TitleGX_GetView();
    gX_I1 savedY2K = arguments.cartridgeY2K;
    gX_I1 savedRay1 = arguments.cartridgeRay1;
    gX_I1 savedParticle = arguments.cartridgeParticle;
    gX_I1 savedConsoleShell = arguments.consoleShell;
    gX_I32 savedScene = maindata.masterIndex;
    gX_U32 savedScreenW = maindata.screenWidth;
    gX_U32 savedScreenH = maindata.screenHeight;
    gX_I8 savedTarget[32] = {0};
    const gX_I8 *savedTargetEnv = getenv("GX_GUI_EDITOR_TARGET");
    if (savedTargetEnv)
        strncpy((char*)savedTarget, (const char*)savedTargetEnv,
            sizeof(savedTarget) - 1);
    if (gX_guiTemplateCount == 0) gX_GUI_Template_InitRegistry();

    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 2);
    gX_Heap_SetAmount(&gui.canvases, 0);
    if (gX_Heap_Init(&gui.canvases) != 0 || gX_GUI_Add_Canvas() != 0
        || gX_GUI_Add_Canvas() != 0) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI CURRENT AUDIT POLISH FAIL: canvas setup");
        errors++;
    } else {
        gX_GUI_Canvas *canvases = (gX_GUI_Canvas*)gui.canvases.data;
        gX_GUI_Canvas *target = &canvases[0];
        gX_GUI_Canvas *editor = &canvases[1];
        gX_Color sidebarToken = {11, 22, 33, 255};
        for (gX_I32 i = 0; i < 2; i++)
            canvases[i].canvasBox = (gX_Rectangle){0, 0, 1024, 768};
        target->canvasBox = (gX_Rectangle){0, 0, 800, 600};
        gui.canvases.meta[0].UPDATE = true;
        gui.canvases.meta[0].DRAW = true;
        gui.canvases.meta[1].UPDATE = true;
        gui.canvases.meta[1].DRAW = true;
        if (gX_GUI_Canvas_Add_Element(target) != 0) errors++;
        gui.style.a11y.surfaceSunken = sidebarToken;
        setenv("GX_GUI_EDITOR_TARGET", "0", 1);
        gX_GUI_Editor_Selection_Set(-1);
        if (gX_GUI_Template_Dispatch(gX_GUI_TEMPLATE_GUIEDITOR, 1) != 0) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CURRENT AUDIT POLISH FAIL: GuiEditor build");
            errors++;
        } else {
            gX_U32 panels = 0;
            gX_U32 opaque = 0;
            gX_GUI_Element *elements = (gX_GUI_Element*)editor->elements.data;
            for (gX_U32 i = 0; i < editor->elements.amount; i++) {
                if (!editor->elements.meta[i].USED) continue;
                gX_GUI_Element *el = &elements[i];
                gX_I1 left = fabsf(el->rect.x) < 1.0f
                    && fabsf(el->rect.width - 256.0f) < 1.0f
                    && fabsf(el->rect.height - 720.0f) < 1.0f;
                gX_I1 right = fabsf(el->rect.x - 768.0f) < 1.0f
                    && fabsf(el->rect.width - 256.0f) < 1.0f
                    && fabsf(el->rect.height - 720.0f) < 1.0f;
                if (!left && !right) continue;
                panels++;
                if (gX_Test_ColorEq(el->color, sidebarToken)
                    && el->color.a == 255) opaque++;
            }
            if (panels != 2 || opaque != 2) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI CURRENT AUDIT POLISH FAIL: sidebar opacity (%u/%u)",
                    opaque, panels);
                errors++;
            }
        }
        gX_GUI_Editor_Selection_Set(-1);
        gX_GUI_Canvas_Unload(&canvases[0]);
        gX_GUI_Canvas_Unload(&canvases[1]);
        gX_Heap_DeInit(&gui.canvases);
    }

    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 1);
    gX_Heap_SetAmount(&gui.canvases, 0);
    if (gX_Heap_Init(&gui.canvases) != 0 || gX_GUI_Add_Canvas() != 0) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI CURRENT AUDIT POLISH FAIL: title canvas setup");
        errors++;
    } else {
        gX_GUI_Canvas *canvas = (gX_GUI_Canvas*)gui.canvases.data;
        static const struct {
            gX_I0 (*callback)(gX_I0 *arg);
            gX_I32 view;
        } nav[6] = {
            { gX_Widget_OnClick_TitleSaves, TITLEGX_VIEW_SAVES },
            { gX_Widget_OnClick_TitleExtras, TITLEGX_VIEW_EXTRAS },
            { gX_Widget_OnClick_TitleCredits, TITLEGX_VIEW_CREDITS },
            { gX_Widget_OnClick_TitleDemos, TITLEGX_VIEW_DEMOS },
            { gX_Widget_OnClick_TitleHelp, TITLEGX_VIEW_HELP },
            { gX_Widget_OnClick_TitleConsole, TITLEGX_VIEW_CONSOLE },
        };
        static const struct {
            const gX_I8 *label;
            gX_I32 which;
            gX_I0 (*callback)(gX_I0 *arg);
        } toolRows[12] = {
            { "GUI EDITOR", 0, gX_Widget_OnClick_OpenEditor },
            { "THEME EDITOR", 1, gX_Widget_OnClick_OpenTheme },
            { "THEME LAB", 2, gX_Widget_OnClick_OpenThemLab },
            { "GFX EDITOR", 3, gX_Widget_OnClick_OpenGfx },
            { "MATERIAL LAB", 4, gX_Widget_OnClick_OpenMaterials },
            { "SHADER LAB", 5, gX_Widget_OnClick_OpenShaderLab },
            { "WAVETABLE EDITOR", 6, gX_Widget_OnClick_OpenWavetable },
            { "TEXTWRITER EDITOR", 7, gX_Widget_OnClick_OpenTextwriter },
            { "PHYSICS EDITOR", 8, gX_Widget_OnClick_OpenPhysics },
            { "RAIL EDITOR", 9, gX_Widget_OnClick_OpenRail },
            { "BACKGROUND EDITOR", 10, gX_Widget_OnClick_OpenBackground },
            { "SKY EDITOR", 11, gX_Widget_OnClick_OpenSky },
        };
        canvas->canvasBox = (gX_Rectangle){0, 0, 1024, 768};
        gui.canvases.meta[0].UPDATE = true;
        gui.canvases.meta[0].DRAW = true;
        maindata.screenWidth = 1024;
        maindata.screenHeight = 768;
        arguments.cartridgeY2K = false;
        arguments.cartridgeRay1 = false;
        arguments.cartridgeParticle = false;
        arguments.consoleShell = false;
        gui.focusEnabled = true;
        gui.nativeKeyboardAllowed = true;
        gui.toolsInputCaptured = false;
        gui.modalCanvasID = -1;
        gui.transition = (gX_GUI_Canvas_Transition){0};
        gui.focusRestoreCanvasID = -1;
        gui.focusRestoreElementID = -1;
        input = (gX_Input){0};

        for (gX_I32 i = 0; i < 6; i++) {
            arguments.consoleShell = false;
            arguments.cartridgeY2K = false;
            arguments.cartridgeRay1 = false;
            arguments.cartridgeParticle = false;
            gX_GUI_Template_TitleGX_SetView(TITLEGX_VIEW_MENU);
            canvas->refresh = false;
            gui.focusFirstPending = false;
            gui.focusCanvasID = 0;
            gui.focusElementID = 0;
            nav[i].callback(0);
            if (gX_GUI_Template_TitleGX_GetView() != nav[i].view
                || !gui.focusFirstPending || !canvas->refresh
                || gui.focusCanvasID != -1 || gui.focusElementID != -1
                || (nav[i].view == TITLEGX_VIEW_CONSOLE
                    && !arguments.consoleShell)) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI CURRENT AUDIT POLISH FAIL: title nav %d view=%d pending=%d refresh=%d focus=%d,%d",
                    i, gX_GUI_Template_TitleGX_GetView(),
                    gui.focusFirstPending, canvas->refresh,
                    gui.focusCanvasID, gui.focusElementID);
                errors++;
            }
        }
        arguments.consoleShell = true;
        arguments.cartridgeY2K = true;
        arguments.cartridgeRay1 = true;
        arguments.cartridgeParticle = true;
        gX_GUI_Template_TitleGX_SetView(TITLEGX_VIEW_SAVES);
        canvas->refresh = false;
        gui.focusFirstPending = false;
        gui.focusCanvasID = 0;
        gui.focusElementID = 0;
        gX_Widget_OnClick_TitleBack(0);
        if (gX_GUI_Template_TitleGX_GetView() != TITLEGX_VIEW_MENU
            || arguments.consoleShell || arguments.cartridgeY2K
            || arguments.cartridgeRay1 || arguments.cartridgeParticle
            || !gui.focusFirstPending || !canvas->refresh
            || gui.focusCanvasID != -1 || gui.focusElementID != -1) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CURRENT AUDIT POLISH FAIL: title back flags/view");
            errors++;
        }
#if gX_ENABLE_SCENE == 1
        maindata.masterIndex = gX_SCENE_TITLE;
        settings.bindView = true;
        gX_GUI_Template_TitleGX_SetView(TITLEGX_VIEW_MENU);
        canvas->refresh = false;
        gui.focusFirstPending = false;
        gui.focusCanvasID = 0;
        gui.focusElementID = 0;
        gX_Widget_OnClick_OpenSettings(0);
        if (gX_GUI_Template_TitleGX_GetView() != TITLEGX_VIEW_SETTINGS
            || settings.bindView || !gui.focusFirstPending
            || !canvas->refresh || gui.focusCanvasID != -1
            || gui.focusElementID != -1) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI CURRENT AUDIT POLISH FAIL: title settings route");
            errors++;
        }
#endif

        const gX_I32 views[8] = {
            TITLEGX_VIEW_MENU, TITLEGX_VIEW_SAVES, TITLEGX_VIEW_EXTRAS,
            TITLEGX_VIEW_CREDITS, TITLEGX_VIEW_SETTINGS,
            TITLEGX_VIEW_DEMOS, TITLEGX_VIEW_CONSOLE, TITLEGX_VIEW_HELP
        };
        for (gX_I32 vi = 0; vi < 8; vi++) {
            arguments.consoleShell =
                (views[vi] == TITLEGX_VIEW_CONSOLE) ? true : false;
            arguments.cartridgeY2K = false;
            arguments.cartridgeRay1 = false;
            arguments.cartridgeParticle = false;
            gX_GUI_Template_TitleGX_SetView(views[vi]);
            if (gX_Test_RebuildTemplate(canvas, gX_GUI_TEMPLATE_TITLEGX) != 0) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI CURRENT AUDIT POLISH FAIL: title view %d build",
                    views[vi]);
                errors++;
                continue;
            }
            gX_I32 expected = -1;
            for (gX_U32 ei = 0; ei < canvas->elements.amount; ei++) {
                if (gX_GUI_Focus_Admitted(0, (gX_I32)ei)) {
                    expected = (gX_I32)ei;
                    break;
                }
            }
            gX_GUI_Focus_Clear();
            gui.focusFirstPending = false;
            if (expected < 0 || !gX_GUI_Focus_First()
                || gui.focusCanvasID != 0 || gui.focusElementID != expected) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI CURRENT AUDIT POLISH FAIL: title view %d focus order expected=%d got=%d,%d",
                    views[vi], expected, gui.focusCanvasID,
                    gui.focusElementID);
                errors++;
            }
            if (views[vi] == TITLEGX_VIEW_EXTRAS) {
                for (gX_I32 k = 0; k < 12; k++) {
                    if (!gX_Tools_ToolAvailable(toolRows[k].which)) continue;
                    gX_GUI_Element *tool = gX_Test_FindTextElement(canvas,
                        toolRows[k].label, false);
                    gX_GUI_Element_Data *data = tool
                        ? gX_GUI_Element_Data_Get(tool, 0) : NULL;
                    if (!tool || !data || !data->isFunctionPtr
                        || data->funcPtr != toolRows[k].callback) {
                        gX_TraceLog(gX_LOG_INFO,
                            "GUI CURRENT AUDIT POLISH FAIL: extras callback '%s'",
                            toolRows[k].label);
                        errors++;
                    }
                }
            }
        }
        gX_GUI_Canvas_Unload(canvas);
        gX_Heap_DeInit(&gui.canvases);
    }
    if (savedTargetEnv) setenv("GX_GUI_EDITOR_TARGET", (const char*)savedTarget, 1);
    else unsetenv("GX_GUI_EDITOR_TARGET");
    gX_GUI_Template_TitleGX_SetView(savedView);
    gui.style = savedStyle;
    settings = savedSettings;
    gui.focusCanvasID = savedFocusCanvas;
    gui.focusElementID = savedFocusElement;
    gui.focusRestoreCanvasID = savedRestoreCanvas;
    gui.focusRestoreElementID = savedRestoreElement;
    gui.focusFirstPending = savedFocusFirst;
    gui.refresh = savedRefresh;
    gui.focusEnabled = savedFocusEnabled;
    gui.nativeKeyboardAllowed = savedNativeKeyboard;
    gui.toolsInputCaptured = savedToolsInput;
    gui.modalCanvasID = savedModalCanvas;
    gui.transition = savedTransition;
    input = savedInput;
    arguments.cartridgeY2K = savedY2K;
    arguments.cartridgeRay1 = savedRay1;
    arguments.cartridgeParticle = savedParticle;
    arguments.consoleShell = savedConsoleShell;
    maindata.masterIndex = savedScene;
    maindata.screenWidth = savedScreenW;
    maindata.screenHeight = savedScreenH;
    gX_Heap_Zero(&gui.canvases);
    gui.canvases = savedCanvases;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI current audit polish tests: all passed");
    return errors;
}

//[ai: idea=GX-I331, reason="headless regressions for validated gallery closure, THEMLAB ownership and EXTRAS card focus restoration"]
static gX_I32 gX_Tests_GUI_LabOwnership(gX_I0)
{
    gX_I32 errors = 0;
    gX_Heap savedCanvases = gui.canvases;
    gX_I32 savedAudit = gui.auditTemplateID;
    gX_I32 savedView = gX_GUI_Template_TitleGX_GetView();
    gX_I32 savedFocusCanvas = gui.focusCanvasID;
    gX_I32 savedFocusElement = gui.focusElementID;
    gX_I32 savedRestoreCanvas = gui.focusRestoreCanvasID;
    gX_I32 savedRestoreElement = gui.focusRestoreElementID;
    gX_I1 savedFocusFirst = gui.focusFirstPending;
    gX_I1 savedMake = gui.make;
    gX_U32 savedMakeAmount = gui.makeAmount;
    gX_I8 savedMakeToken[sizeof(gui.makeToken)];
    gX_I8 savedCanvasToken[sizeof(gui.canvasToken)];
    gX_Input savedInput = input;
    gX_I32 savedScene = maindata.masterIndex;
    memcpy(savedMakeToken, gui.makeToken, sizeof(gui.makeToken));
    memcpy(savedCanvasToken, gui.canvasToken, sizeof(gui.canvasToken));
    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 3);
    gX_Heap_SetAmount(&gui.canvases, 0);
    if (gX_Heap_Init(&gui.canvases) != 0 || gX_GUI_Add_Canvas() != 0
        || gX_GUI_Add_Canvas() != 0 || gX_GUI_Add_Canvas() != 0) {
        gX_TraceLog(gX_LOG_INFO, "LAB OWNERSHIP FAIL: canvas setup");
        errors++;
    } else {
        static const gX_I32 labIDs[3] = {
            gX_GUI_TEMPLATE_MATERIALSLAB, gX_GUI_TEMPLATE_SHADERLAB,
            gX_GUI_TEMPLATE_THEMLAB
        };
        static const gX_I32 expectedWhich[3] = { 4, 5, 2 };
        static const gX_I8 *expectedLabels[3] = {
            "MATERIAL LAB", "SHADER LAB", "THEME LAB"
        };
        gX_I32 expectedSlots[3] = { -1, -1, -1 };
        if (gX_guiTemplateCount == 0) gX_GUI_Template_InitRegistry();
        gX_GUI_Canvas *canvases = (gX_GUI_Canvas*)gui.canvases.data;
        for (gX_U32 i = 0; i < 3; i++)
            canvases[i].canvasBox = (gX_Rectangle){0, 0, 1024, 768};
        gui.canvases.meta[0].UPDATE = true;
        gui.canvases.meta[0].DRAW = true;
        gX_GUI_Template_TitleGX_SetView(TITLEGX_VIEW_EXTRAS);
        if (gX_GUI_Template_Dispatch(gX_GUI_TEMPLATE_TITLEGX, 0) != 0) {
            gX_TraceLog(gX_LOG_INFO,
                "LAB OWNERSHIP FAIL: title extras build");
            errors++;
        } else {
            gX_GUI_Element *elements =
                (gX_GUI_Element*)canvases[0].elements.data;
            for (gX_I32 i = 0; i < 3; i++) {
                gX_GUI_Element *card = gX_Test_FindTextElement(&canvases[0],
                    expectedLabels[i], false);
                expectedSlots[i] = card
                    ? (gX_I32)(card - elements) : -1;
                if (!card || expectedSlots[i] < 0
                    || gX_GUI_Template_TitleGX_ExtrasCardSlot(
                        expectedWhich[i]) != expectedSlots[i]) {
                    gX_TraceLog(gX_LOG_INFO,
                        "LAB OWNERSHIP FAIL: extras slot %d found %d slot=%d",
                        i, expectedSlots[i],
                        gX_GUI_Template_TitleGX_ExtrasCardSlot(
                            expectedWhich[i]));
                    errors++;
                }
            }
            for (gX_I32 i = 0; i < 3; i++) {
                gX_GUI_Canvas *lab = &canvases[2];
                gX_GUI_Canvas_Clear(lab);
                lab->templateID = gX_GUI_TEMPLATE_NULL;
                gui.canvases.meta[2].UPDATE = true;
                gui.canvases.meta[2].DRAW = true;
                gui.auditTemplateID = labIDs[i];
                gui.focusCanvasID = 2;
                gui.focusElementID = 0;
                gui.focusRestoreCanvasID = -1;
                gui.focusRestoreElementID = -1;
                canvases[0].refresh = false;
                if (gX_GUI_Template_Dispatch(labIDs[i], 2) != 0
                    || lab->templateID != labIDs[i]) {
                    gX_TraceLog(gX_LOG_INFO,
                        "LAB OWNERSHIP FAIL: lab %d build", labIDs[i]);
                    errors++;
                    continue;
                }
                if (i == 0) {
                    gX_Tools_Close_Runtime();
                } else if (i == 1) {
                    if (!gX_GUI_Template_Lab_RequestClose(labIDs[i]))
                        errors++;
                    gX_GUI_Template_Lab_FlushPending();
                } else {
                    gX_GUI_Template_Lab_Back(0);
                    gX_GUI_Template_Lab_FlushPending();
                }
                if (lab->templateID != gX_GUI_TEMPLATE_NULL
                    || gX_Test_CanvasLiveElements(lab) != 0
                    || gui.auditTemplateID != -1
                    || gui.canvases.meta[2].UPDATE
                    || gui.canvases.meta[2].DRAW
                    || !canvases[0].refresh
                    || gui.focusRestoreCanvasID >= 0
                    || gui.focusRestoreElementID >= 0) {
                    gX_TraceLog(gX_LOG_INFO,
                        "LAB OWNERSHIP FAIL: closure/pending %d template=%d live=%u audit=%d upd=%d draw=%d refresh=%d restore=%d,%d",
                        i, lab->templateID,
                        gX_Test_CanvasLiveElements(lab), gui.auditTemplateID,
                        gui.canvases.meta[2].UPDATE,
                        gui.canvases.meta[2].DRAW, canvases[0].refresh,
                        gui.focusRestoreCanvasID, gui.focusRestoreElementID);
                    errors++;
                    continue;
                }
                gX_GUI_Canvas_Clear(&canvases[0]);
                canvases[0].templateID = gX_GUI_TEMPLATE_NULL;
                gui.canvases.meta[0].UPDATE = true;
                gui.canvases.meta[0].DRAW = true;
                if (gX_GUI_Template_Dispatch(gX_GUI_TEMPLATE_TITLEGX, 0) != 0) {
                    errors++;
                    continue;
                }
                if (gui.focusRestoreCanvasID != 0
                    || gui.focusRestoreElementID != expectedSlots[i]) {
                    gX_TraceLog(gX_LOG_INFO,
                        "LAB OWNERSHIP FAIL: rebuilt slot restore %d restore=%d,%d expected=%d",
                        i, gui.focusRestoreCanvasID,
                        gui.focusRestoreElementID, expectedSlots[i]);
                    errors++;
                }
                gX_GUI_Test_ApplyPendingFocus();
                elements = (gX_GUI_Element*)canvases[0].elements.data;
                gX_GUI_Element_Text *focusText =
                    (gui.focusCanvasID == 0
                        && (gX_U32)gui.focusElementID
                            < canvases[0].elements.amount)
                    ? gX_GUI_Element_Text_Get(
                        &elements[gui.focusElementID], 0) : NULL;
                if (gui.focusCanvasID != 0
                    || gui.focusElementID != expectedSlots[i]
                    || !focusText
                    || strcmp((const char*)focusText->text,
                        (const char*)expectedLabels[i]) != 0) {
                    gX_TraceLog(gX_LOG_INFO,
                        "LAB OWNERSHIP FAIL: focus restore %d focus=%d,%d label=%s",
                        i, gui.focusCanvasID, gui.focusElementID,
                        focusText ? (const char*)focusText->text : "(none)");
                    errors++;
                }
            }
        }
        //[ai: idea=GX-I334, reason="queued gallery open closed before Make drains must cancel, not open later"]
        {
            gui.makeAmount = 0;
            gui.make = false;
            gui.refresh = false;
            canvases[0].refresh = false;
            gui.auditTemplateID = -1;
            gX_GUI_Canvas_Clear(&canvases[2]);
            canvases[2].templateID = gX_GUI_TEMPLATE_NULL;
            gui.canvases.meta[2].UPDATE = true;
            gui.canvases.meta[2].DRAW = true;
            gX_Tools_OpenMaterials_Runtime();
            if (gui.auditTemplateID != gX_GUI_TEMPLATE_MATERIALSLAB
                || !gX_GUI_Template_Lab_RequestActiveClose()) {
                gX_TraceLog(gX_LOG_INFO,
                    "LAB OWNERSHIP FAIL: queued active close request");
                errors++;
            }
            gX_GUI_Template_Lab_FlushPending();
            if (gui.makeAmount != 0 || gui.make
                || gui.auditTemplateID != -1
                || canvases[2].templateID != gX_GUI_TEMPLATE_NULL
                || gX_Test_CanvasLiveElements(&canvases[2]) != 0
                || gui.canvases.meta[2].UPDATE
                || gui.canvases.meta[2].DRAW) {
                gX_TraceLog(gX_LOG_INFO,
                    "LAB OWNERSHIP FAIL: queued active close make=%u flag=%d audit=%d template=%d live=%u upd=%d draw=%d",
                    gui.makeAmount, gui.make, gui.auditTemplateID,
                    canvases[2].templateID,
                    gX_Test_CanvasLiveElements(&canvases[2]),
                    gui.canvases.meta[2].UPDATE,
                    gui.canvases.meta[2].DRAW);
                errors++;
            }
            gui.canvases.meta[2].UPDATE = true;
            gui.canvases.meta[2].DRAW = true;
            gX_Tools_OpenShaderLab_Runtime();
            gX_Tools_Close_Runtime();
            if (gui.makeAmount != 0 || gui.make
                || gui.auditTemplateID != -1
                || canvases[2].templateID != gX_GUI_TEMPLATE_NULL
                || gX_Test_CanvasLiveElements(&canvases[2]) != 0
                || gui.canvases.meta[2].UPDATE
                || gui.canvases.meta[2].DRAW) {
                gX_TraceLog(gX_LOG_INFO,
                    "LAB OWNERSHIP FAIL: queued tools close make=%u flag=%d audit=%d template=%d live=%u upd=%d draw=%d",
                    gui.makeAmount, gui.make, gui.auditTemplateID,
                    canvases[2].templateID,
                    gX_Test_CanvasLiveElements(&canvases[2]),
                    gui.canvases.meta[2].UPDATE,
                    gui.canvases.meta[2].DRAW);
                errors++;
            }
        }
        for (gX_U32 i = 0; i < 3; i++)
            gX_GUI_Canvas_Unload(&canvases[i]);
        gX_Heap_DeInit(&gui.canvases);
    }
    gX_GUI_Template_Lab_FlushPending();
    gX_GUI_Template_TitleGX_SetView(savedView);
    gX_Heap_Zero(&gui.canvases);
    gui.canvases = savedCanvases;
    gui.auditTemplateID = savedAudit;
    gui.focusCanvasID = savedFocusCanvas;
    gui.focusElementID = savedFocusElement;
    gui.focusRestoreCanvasID = savedRestoreCanvas;
    gui.focusRestoreElementID = savedRestoreElement;
    gui.focusFirstPending = savedFocusFirst;
    gui.make = savedMake;
    gui.makeAmount = savedMakeAmount;
    memcpy(gui.makeToken, savedMakeToken, sizeof(gui.makeToken));
    memcpy(gui.canvasToken, savedCanvasToken, sizeof(gui.canvasToken));
    input = savedInput;
    maindata.masterIndex = savedScene;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI lab ownership tests: all passed");
    return errors;
}

//[ai: idea=GX-I332, reason="headless witness that SDF program teardown runs after canvas element clears during GUI unload"]
static gX_I32 gX_Tests_GUI_SdfUnloadOrder(gX_I0)
{
    gX_I32 errors = 0;
    gX_Heap savedCanvases = gui.canvases;
    gX_I1 savedLoaded = gui.loaded;
    gX_GUI_Style savedStyle = gui.style;
    gX_I1 savedBackend = maindata.backendLoaded;
    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 1);
    gX_Heap_SetAmount(&gui.canvases, 0);
    if (gX_Heap_Init(&gui.canvases) != 0 || gX_GUI_Add_Canvas() != 0) {
        gX_TraceLog(gX_LOG_INFO, "GUI SDF UNLOAD FAIL: canvas setup");
        errors++;
    } else {
        gX_GUI_Canvas *canvas = (gX_GUI_Canvas*)gui.canvases.data;
        if (gX_GUI_Canvas_Add_Element(canvas) != 0) {
            gX_TraceLog(gX_LOG_INFO, "GUI SDF UNLOAD FAIL: element setup");
            errors++;
        } else {
            maindata.backendLoaded = false;
            gui.style.widgetSDF = true;
            gX_GUI_Test_WidgetSDFForceLoaded(true);
            gX_GUI_Test_WidgetSDFTrackAttach(true);
            if (gX_GUI_Unload() != 0
                || gX_GUI_Test_WidgetSDFLoaded()
                || gX_GUI_Test_WidgetSDFAttachCalls() == 0
                || !gX_GUI_Test_WidgetSDFAttachSawLoaded()) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI SDF UNLOAD FAIL: loaded=%d attachCalls=%u sawLoaded=%d",
                    (gX_I32)gX_GUI_Test_WidgetSDFLoaded(),
                    gX_GUI_Test_WidgetSDFAttachCalls(),
                    (gX_I32)gX_GUI_Test_WidgetSDFAttachSawLoaded());
                errors++;
            }
            gX_GUI_Test_WidgetSDFTrackAttach(false);
            gX_GUI_Test_WidgetSDFForceLoaded(false);
            gX_Heap_Zero(&gui.canvases);
        }
    }
    gui.canvases = savedCanvases;
    gui.loaded = savedLoaded;
    gui.style = savedStyle;
    maindata.backendLoaded = savedBackend;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI SDF unload order tests: all passed");
    return errors;
}

//[ai: idea=GX-I333, reason="headless multi-frame EscapeMenu fade-out regression using deterministic frame time"]
static gX_I32 gX_Tests_GUI_MenuFade(gX_I0)
{
    gX_I32 errors = 0;
    gX_GUI savedGui = gui;
    gX_MainData savedMain = maindata;
    gX_Input savedInput = input;
    gui = (gX_GUI){0};
    gui.style = savedGui.style;
    gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 1);
    gX_Heap_SetAmount(&gui.canvases, 0);
    if (gX_Heap_Init(&gui.canvases) != 0 || gX_GUI_Add_Canvas() != 0) {
        gX_TraceLog(gX_LOG_INFO, "GUI MENU FADE FAIL: canvas setup");
        errors++;
    } else {
        if (gX_guiTemplateCount == 0) gX_GUI_Template_InitRegistry();
        gX_GUI_Canvas *canvas = (gX_GUI_Canvas*)gui.canvases.data;
        canvas->canvasBox = (gX_Rectangle){0, 0, 1024, 768};
        gui.canvases.meta[0].UPDATE = true;
        gui.canvases.meta[0].DRAW = true;
        maindata.screenWidth = 1024;
        maindata.screenHeight = 768;
        maindata.backendLoaded = false;
        maindata.refreshOngoing = false;
        maindata.masterIndex = gX_SCENE_TITLE;
        maindata.masterIndexSwitch = 0;
        maindata.masterIndexSwitched = 0;
        gui.menuCanvasIndex = 0;
        gui.menuCanvas = canvas;
        gui.messagesCanvasIndex = -1;
        gui.debugDisplayCanvasIndex = -1;
        gui.dialogCanvasIndex = -1;
        gui.modalCanvasID = -1;
        gui.modalDepth = 0;
        gui.modalDismissOnOutside = false;
        gui.state = (gX_GUI_State){0};
        gui.state.SHOW_MENU = true;
        gui.style.a11y.motionReduced = false;
        gui.style.a11y.motionShort = 150.0f;
        input = (gX_Input){0};
        gX_FrameTime_SetSimulationOverride(0.05);
        gX_GUI_Update();
        gX_U8 firstAlpha = canvas->canvasHue.a;
        gX_GUI_Update();
        gX_U8 secondAlpha = canvas->canvasHue.a;
        gX_GUI_Update();
        gX_GUI_Update();
        gX_U8 fullAlpha = canvas->canvasHue.a;
        if (!gui.canvases.meta[0].UPDATE || !gui.canvases.meta[0].DRAW
            || firstAlpha == 0 || firstAlpha >= 255
            || secondAlpha <= firstAlpha || fullAlpha < 250) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI MENU FADE FAIL: fade-in upd=%d draw=%d first=%u second=%u alpha=%u",
                gui.canvases.meta[0].UPDATE, gui.canvases.meta[0].DRAW,
                firstAlpha, secondAlpha, fullAlpha);
            errors++;
        }
        gui.state.SHOW_MENU = false;
        gX_GUI_Update();
        gX_U8 midAlpha = canvas->canvasHue.a;
        if (gui.canvases.meta[0].UPDATE || !gui.canvases.meta[0].DRAW
            || gui.modalCanvasID == 0
            || midAlpha == 0 || midAlpha >= fullAlpha) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI MENU FADE FAIL: close frame 1 upd=%d draw=%d modal=%d alpha=%u full=%u",
                gui.canvases.meta[0].UPDATE, gui.canvases.meta[0].DRAW,
                gui.modalCanvasID, midAlpha, fullAlpha);
            errors++;
        }
        gX_GUI_Update();
        gX_U8 lateAlpha = canvas->canvasHue.a;
        if (gui.canvases.meta[0].UPDATE || !gui.canvases.meta[0].DRAW
            || gui.modalCanvasID == 0 || lateAlpha == 0
            || lateAlpha >= midAlpha) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI MENU FADE FAIL: close frame 2 upd=%d draw=%d modal=%d alpha=%u mid=%u",
                gui.canvases.meta[0].UPDATE, gui.canvases.meta[0].DRAW,
                gui.modalCanvasID, lateAlpha, midAlpha);
            errors++;
        }
        gX_GUI_Update();
        if (gui.canvases.meta[0].DRAW || gui.canvases.meta[0].UPDATE
            || canvas->canvasHue.a != 0 || gui.modalCanvasID == 0) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI MENU FADE FAIL: close frame 3 draw=%d upd=%d alpha=%u modal=%d",
                gui.canvases.meta[0].DRAW, gui.canvases.meta[0].UPDATE,
                canvas->canvasHue.a, gui.modalCanvasID);
            errors++;
        }
        gui.state.SHOW_MENU = true;
        gui.style.a11y.motionReduced = true;
        gX_GUI_Update();
        if (!gui.canvases.meta[0].UPDATE || !gui.canvases.meta[0].DRAW
            || canvas->canvasHue.a != 255 || gui.modalCanvasID != 0) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI MENU FADE FAIL: reduced open upd=%d draw=%d alpha=%u modal=%d",
                gui.canvases.meta[0].UPDATE, gui.canvases.meta[0].DRAW,
                canvas->canvasHue.a, gui.modalCanvasID);
            errors++;
        }
        gui.state.SHOW_MENU = false;
        gX_GUI_Update();
        if (gui.canvases.meta[0].DRAW || gui.canvases.meta[0].UPDATE
            || canvas->canvasHue.a != 0 || gui.modalCanvasID == 0) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI MENU FADE FAIL: reduced close upd=%d draw=%d alpha=%u modal=%d",
                gui.canvases.meta[0].UPDATE, gui.canvases.meta[0].DRAW,
                canvas->canvasHue.a, gui.modalCanvasID);
            errors++;
        }
        gX_GUI_Canvas_Unload(canvas);
        gX_Heap_DeInit(&gui.canvases);
    }
    gX_FrameTime_ClearSimulationOverride();
    gui = savedGui;
    maindata = savedMain;
    input = savedInput;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI menu fade tests: all passed");
    return errors;
}

//[ai: idea=GX-I311, reason="headless regressions for EscapeMenu/Example canvas fixture dimensions and resize"]
static gX_I32 gX_Tests_GUI_CanvasFixtures(gX_I0)
{
    gX_I32 errors = 0;
    gX_Heap savedCanvases = gui.canvases;
    gX_I32 savedFocusCanvas = gui.focusCanvasID;
    gX_I32 savedFocusElement = gui.focusElementID;
    gX_U32 savedScreenWidth = maindata.screenWidth;
    gX_U32 savedScreenHeight = maindata.screenHeight;
    gX_I1 savedY2K = arguments.cartridgeY2K;
    gX_I1 savedRay1 = arguments.cartridgeRay1;
    gX_I1 savedParticle = arguments.cartridgeParticle;
    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 1);
    gX_Heap_SetAmount(&gui.canvases, 0);
    if (gX_Heap_Init(&gui.canvases) != 0 || gX_GUI_Add_Canvas() != 0) {
        gX_TraceLog(gX_LOG_INFO, "CANVAS FIXTURE FAIL: canvas setup");
        errors++;
    } else {
        if (gX_guiTemplateCount == 0) gX_GUI_Template_InitRegistry();
        gX_GUI_Canvas *canvas = (gX_GUI_Canvas*)gui.canvases.data;
        arguments.cartridgeY2K = false;
        arguments.cartridgeRay1 = false;
        arguments.cartridgeParticle = false;
        canvas->canvasBox = (gX_Rectangle){40, 20, 640, 480};
        maindata.screenWidth = 1024;
        maindata.screenHeight = 768;
        if (gX_GUI_Template_Dispatch(gX_GUI_TEMPLATE_ESCAPEMENU, 0) != 0) {
            gX_TraceLog(gX_LOG_INFO, "CANVAS FIXTURE FAIL: EscapeMenu build");
            errors++;
        } else if (canvas->canvasBox.x != 0.0f || canvas->canvasBox.y != 0.0f
            || canvas->canvasBox.width != 1024.0f
            || canvas->canvasBox.height != 768.0f) {
            gX_TraceLog(gX_LOG_INFO, "CANVAS FIXTURE FAIL: EscapeMenu canvasBox");
            errors++;
        } else {
            gX_GUI_Element *resume =
                gX_Test_FindTextElement(canvas, (const gX_I8 *)"Resume", false);
            gX_GUI_Element *close =
                gX_Test_FindTextElement(canvas, (const gX_I8 *)"X", false);
            if (!resume || fabsf(resume->rect.x - 281.6f) > 0.8f
                || fabsf(resume->rect.y - 225.6f) > 0.8f
                || fabsf(resume->rect.width - 460.8f) > 0.8f
                || fabsf(resume->rect.height - 48.0f) > 0.8f
                || !close || fabsf(close->rect.x - 780.8f) > 0.8f
                || fabsf(close->rect.y - 153.6f) > 0.8f
                || fabsf(close->rect.width - 51.2f) > 0.8f
                || fabsf(close->rect.height - 38.4f) > 0.8f) {
                gX_TraceLog(gX_LOG_INFO,
                    "CANVAS FIXTURE FAIL: EscapeMenu grid used stale canvasBox");
                errors++;
            }
        }
        gX_GUI_Canvas_Clear(canvas);
        canvas->templateID = gX_GUI_TEMPLATE_NULL;
        canvas->canvasBox = (gX_Rectangle){0, 0, 640, 480};
        maindata.screenWidth = 800;
        maindata.screenHeight = 600;
        if (gX_GUI_Template_Dispatch(gX_GUI_TEMPLATE_ESCAPEMENU, 0) != 0
            || canvas->canvasBox.width != 800.0f
            || canvas->canvasBox.height != 600.0f) {
            errors++;
        } else {
            gX_GUI_Element *resume =
                gX_Test_FindTextElement(canvas, (const gX_I8 *)"Resume", false);
            gX_GUI_Element *close =
                gX_Test_FindTextElement(canvas, (const gX_I8 *)"X", false);
            if (!resume || fabsf(resume->rect.x - 220.0f) > 0.8f
                || fabsf(resume->rect.y - 176.25f) > 0.8f
                || fabsf(resume->rect.width - 360.0f) > 0.8f
                || fabsf(resume->rect.height - 37.5f) > 0.8f
                || !close || fabsf(close->rect.x - 610.0f) > 0.8f
                || fabsf(close->rect.y - 120.0f) > 0.8f
                || fabsf(close->rect.width - 40.0f) > 0.8f
                || fabsf(close->rect.height - 30.0f) > 0.8f) {
                gX_TraceLog(gX_LOG_INFO,
                    "CANVAS FIXTURE FAIL: EscapeMenu resize geometry wrong");
                errors++;
            }
        }
        gX_GUI_Canvas_Clear(canvas);
        canvas->templateID = gX_GUI_TEMPLATE_NULL;
        canvas->canvasBox = (gX_Rectangle){32, 16, 400, 300};
        maindata.screenWidth = 1024;
        maindata.screenHeight = 768;
        if (gX_GUI_Template_Dispatch(gX_GUI_TEMPLATE_EXAMPLE, 0) != 0
            || canvas->canvasBox.x != 32.0f || canvas->canvasBox.y != 16.0f
            || canvas->canvasBox.width != 400.0f
            || canvas->canvasBox.height != 300.0f
            || !canvas->elements.data
            || gX_Test_CanvasLiveElements(canvas) != 8) {
            gX_TraceLog(gX_LOG_INFO, "CANVAS FIXTURE FAIL: Example build/box");
            errors++;
        } else {
            gX_GUI_Element *elements =
                (gX_GUI_Element*)canvas->elements.data;
            if (fabsf(elements[0].rect.x - 0.0f) > 0.8f
                || fabsf(elements[0].rect.y - 262.5f) > 0.8f
                || fabsf(elements[0].rect.width - 50.0f) > 0.8f
                || fabsf(elements[0].rect.height - 37.5f) > 0.8f
                || fabsf(elements[7].rect.x - 350.0f) > 0.8f
                || fabsf(elements[7].rect.width - 50.0f) > 0.8f) {
                gX_TraceLog(gX_LOG_INFO,
                    "CANVAS FIXTURE FAIL: Example grid used global screen size");
                errors++;
            }
        }
        gX_GUI_Canvas_Unload(canvas);
        gX_Heap_DeInit(&gui.canvases);
    }
    arguments.cartridgeY2K = savedY2K;
    arguments.cartridgeRay1 = savedRay1;
    arguments.cartridgeParticle = savedParticle;
    maindata.screenWidth = savedScreenWidth;
    maindata.screenHeight = savedScreenHeight;
    gui.focusCanvasID = savedFocusCanvas;
    gui.focusElementID = savedFocusElement;
    gX_Heap_Zero(&gui.canvases);
    gui.canvases = savedCanvases;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI canvas fixture tests: all passed");
    return errors;
}

//[ai: idea=GX-I312, reason="headless regressions for compact Message/Dialog composition and long-text bounds"]
static gX_I1 gX_Test_OverlayRectsOverlap(gX_Rectangle a, gX_Rectangle b)
{
    return a.x < b.x + b.width && a.x + a.width > b.x
        && a.y < b.y + b.height && a.y + a.height > b.y;
}

static gX_I1 gX_Test_OverlayRectInside(gX_Rectangle rect, gX_Rectangle box)
{
    return rect.x >= box.x - 0.5f && rect.y >= box.y - 0.5f
        && rect.x + rect.width <= box.x + box.width + 0.5f
        && rect.y + rect.height <= box.y + box.height + 0.5f;
}

static gX_I32 gX_Tests_GUI_OverlayComposition(gX_I0)
{
    gX_I32 errors = 0;
    gX_Heap savedCanvases = gui.canvases;
    gX_I32 savedFocusCanvas = gui.focusCanvasID;
    gX_I32 savedFocusElement = gui.focusElementID;
    gX_I1 savedShowMsg = gui.state.SHOW_MSG;
    gX_I8 savedToast[sizeof(gui.state.toastMessage)];
    memcpy(savedToast, gui.state.toastMessage, sizeof(savedToast));
    gX_I8 savedTitle[sizeof(gui.dialogTitle)];
    gX_I8 savedMessage[sizeof(gui.dialogMessage)];
    gX_I8 savedOk[sizeof(gui.dialogOkLabel)];
    gX_I8 savedCancel[sizeof(gui.dialogCancelLabel)];
    memcpy(savedTitle, gui.dialogTitle, sizeof(savedTitle));
    memcpy(savedMessage, gui.dialogMessage, sizeof(savedMessage));
    memcpy(savedOk, gui.dialogOkLabel, sizeof(savedOk));
    memcpy(savedCancel, gui.dialogCancelLabel, sizeof(savedCancel));
    gX_I1 savedHasCancel = gui.dialogHasCancel;
    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 1);
    gX_Heap_SetAmount(&gui.canvases, 0);
    if (gX_Heap_Init(&gui.canvases) != 0 || gX_GUI_Add_Canvas() != 0) {
        errors++;
    } else {
        if (gX_guiTemplateCount == 0) gX_GUI_Template_InitRegistry();
        gX_GUI_Canvas *canvas = (gX_GUI_Canvas*)gui.canvases.data;
        gX_GUI_Canvas_Clear(canvas);
        canvas->canvasBox = (gX_Rectangle){0, 0, 1024, 768};
        gui.canvases.meta[0].UPDATE = true;
        gui.canvases.meta[0].DRAW = true;
        strcpy((char*)gui.state.toastMessage, "message");
        if (gX_GUI_Template_Dispatch(gX_GUI_TEMPLATE_MESSAGE, 0) != 0) {
            errors++;
        } else {
            gX_GUI_Element *textEl =
                gX_Test_FindTextElement(canvas, (const gX_I8 *)"message", false);
            gX_GUI_Element *closeEl =
                gX_Test_FindTextElement(canvas, (const gX_I8 *)"X", false);
            gX_GUI_Element_Text *text = textEl
                ? gX_GUI_Element_Text_Get(textEl, 0) : NULL;
            if (!textEl || !closeEl || !text || !text->wrap
                || !gX_Tests_ColorEquals(text->color,
                    gui.style.a11y.textOnSunken)
                || gX_Test_OverlayRectsOverlap(textEl->rect, closeEl->rect)
                || !gX_Test_OverlayRectInside(textEl->rect,
                    canvas->canvasBox)
                || !gX_Test_OverlayRectInside(closeEl->rect,
                    canvas->canvasBox)
                || !closeEl->state.CLICKABLE_LEFT
                || !closeEl->state.FOCUSABLE) {
                gX_TraceLog(gX_LOG_INFO,
                    "OVERLAY COMPOSITION FAIL: short Message gutter/wrap");
                errors++;
            }
            gX_F32 shortTextH = textEl ? textEl->rect.height : 0.0f;
            gX_F32 shortPanelH = 0.0f;
            gX_U32 dimIndex = (gX_U32)-1;
            gX_U32 panelIndex = (gX_U32)-1;
            gX_GUI_Element *overlayElements =
                (gX_GUI_Element*)canvas->elements.data;
            for (gX_U32 i = 0; i < canvas->elements.amount; i++) {
                if (!canvas->elements.meta[i].USED) continue;
                gX_GUI_Element *el = &overlayElements[i];
                if (fabsf(el->rect.x) < 0.5f
                    && fabsf(el->rect.y) < 0.5f
                    && fabsf(el->rect.width - 1024.0f) < 0.5f
                    && fabsf(el->rect.height - 768.0f) < 0.5f
                    && el->color.a > 0 && el->color.a < 255) {
                    dimIndex = i;
                }
                if (gX_Test_ColorEq(el->color,
                        gui.style.a11y.surfaceSunken)
                    && el->rect.width > 200.0f
                    && el->rect.height < 90.0f) {
                    panelIndex = i;
                }
            }
            if (dimIndex == (gX_U32)-1 || panelIndex == (gX_U32)-1
                || dimIndex >= panelIndex
                || overlayElements[panelIndex].rect.y > 60.0f
                || (textEl && textEl->rect.y > 100.0f)) {
                gX_TraceLog(gX_LOG_INFO,
                    "OVERLAY COMPOSITION FAIL: Message top anchor/backdrop dim");
                errors++;
            }
            if (panelIndex != (gX_U32)-1)
                shortPanelH = overlayElements[panelIndex].rect.height;
            gX_GUI_Canvas_Clear(canvas);
            canvas->templateID = gX_GUI_TEMPLATE_NULL;
            gui.canvases.meta[0].UPDATE = true;
            gui.canvases.meta[0].DRAW = true;
            strcpy((char*)gui.state.toastMessage,
                "first line\nsecond line");
            if (gX_GUI_Template_Dispatch(gX_GUI_TEMPLATE_MESSAGE, 0) != 0) {
                errors++;
            } else {
                gX_GUI_Element *lineEl = gX_Test_FindTextElement(canvas,
                    (const gX_I8 *)"first line", true);
                gX_GUI_Element *lineClose = gX_Test_FindTextElement(canvas,
                    (const gX_I8 *)"X", false);
                gX_GUI_Element_Text_Layout lineLayout =
                    lineEl ? gX_GUI_Element_Text_Analyze(lineEl, 0)
                           : (gX_GUI_Element_Text_Layout){0};
                gX_F32 newlinePanelH = 0.0f;
                gX_GUI_Element *lineElements =
                    (gX_GUI_Element*)canvas->elements.data;
                for (gX_U32 i = 0; i < canvas->elements.amount; i++) {
                    if (!canvas->elements.meta[i].USED) continue;
                    gX_GUI_Element *el = &lineElements[i];
                    if (gX_Test_ColorEq(el->color,
                            gui.style.a11y.surfaceSunken)
                        && el->rect.width > 200.0f)
                        newlinePanelH = el->rect.height;
                }
                if (!lineEl || !lineClose || lineLayout.lineCount < 2
                    || lineEl->rect.height <= shortTextH
                    || lineEl->rect.height < lineLayout.bounds.height
                    || newlinePanelH <= shortPanelH
                    || gX_Test_OverlayRectsOverlap(lineEl->rect,
                        lineClose->rect)) {
                    gX_TraceLog(gX_LOG_INFO,
                        "OVERLAY COMPOSITION FAIL: newline Message height lines=%u textH=%.1f shortH=%.1f boundsH=%.1f panelH=%.1f shortPanelH=%.1f close=%d overlap=%d",
                        lineLayout.lineCount,
                        lineEl ? (double)lineEl->rect.height : -1.0,
                        (double)shortTextH, (double)lineLayout.bounds.height,
                        (double)newlinePanelH, (double)shortPanelH,
                        lineClose ? 1 : 0,
                        (lineEl && lineClose) ? (gX_I32)gX_Test_OverlayRectsOverlap(lineEl->rect, lineClose->rect) : -1);
                    errors++;
                }
            }
            gX_GUI_Canvas_Clear(canvas);
            canvas->templateID = gX_GUI_TEMPLATE_NULL;
            gui.canvases.meta[0].UPDATE = true;
            gui.canvases.meta[0].DRAW = true;
            gX_I8 longToast[sizeof(gui.state.toastMessage)];
            memset(longToast, 0, sizeof(longToast));
            const gX_I8 *chunk =
                (const gX_I8 *)"Long notification text with wrapped words ";
            for (gX_U32 i = 0; i + strlen((const char*)chunk)
                < sizeof(longToast); i += (gX_U32)strlen((const char*)chunk)) {
                strcpy((char*)longToast + i, (const char*)chunk);
            }
            memcpy(gui.state.toastMessage, longToast, sizeof(longToast));
            if (gX_GUI_Template_Dispatch(gX_GUI_TEMPLATE_MESSAGE, 0) != 0) {
                errors++;
            } else {
                gX_GUI_Element *longTextEl = gX_Test_FindTextElement(canvas,
                    (const gX_I8 *)"Long notification text", true);
                gX_GUI_Element *longCloseEl =
                    gX_Test_FindTextElement(canvas, (const gX_I8 *)"X", false);
                if (!longTextEl || !longCloseEl
                    || gX_Test_OverlayRectsOverlap(longTextEl->rect,
                        longCloseEl->rect)
                    || !gX_Test_OverlayRectInside(longTextEl->rect,
                        canvas->canvasBox)
                    || longTextEl->rect.height <= shortTextH) {
                    gX_TraceLog(gX_LOG_INFO,
                        "OVERLAY COMPOSITION FAIL: multiline Message bounds textEl=%d close=%d textH=%.1f shortH=%.1f overlap=%d insideT=%d insideC=%d longClose=%d",
                        longTextEl ? 1 : 0, longCloseEl ? 1 : 0,
                        longTextEl ? (double)longTextEl->rect.height : -1.0,
                        (double)shortTextH,
                        (longTextEl && longCloseEl) ? (gX_I32)gX_Test_OverlayRectsOverlap(longTextEl->rect, longCloseEl->rect) : -1,
                        longTextEl ? (gX_I32)gX_Test_OverlayRectInside(longTextEl->rect, canvas->canvasBox) : -1,
                        longCloseEl ? (gX_I32)gX_Test_OverlayRectInside(longCloseEl->rect, canvas->canvasBox) : -1,
                        longCloseEl ? 1 : 0);
                    errors++;
                }
            }
            gX_GUI_Canvas_Clear(canvas);
            canvas->templateID = gX_GUI_TEMPLATE_NULL;
            gui.canvases.meta[0].UPDATE = true;
            gui.canvases.meta[0].DRAW = true;
            memset(gui.state.toastMessage, 'W',
                sizeof(gui.state.toastMessage) - 1);
            gui.state.toastMessage[sizeof(gui.state.toastMessage) - 1] = '\0';
            if (gX_GUI_Template_Dispatch(gX_GUI_TEMPLATE_MESSAGE, 0) != 0) {
                errors++;
            } else {
                gX_GUI_Element *wordEl = gX_Test_FindTextElement(canvas,
                    (const gX_I8 *)"WWWW", true);
                gX_GUI_Element *wordClose =
                    gX_Test_FindTextElement(canvas, (const gX_I8 *)"X", false);
                if (!wordEl || !wordClose
                    || gX_Test_OverlayRectsOverlap(wordEl->rect,
                        wordClose->rect)
                    || !gX_Test_OverlayRectInside(wordEl->rect,
                        canvas->canvasBox)) {
                    gX_TraceLog(gX_LOG_INFO,
                        "OVERLAY COMPOSITION FAIL: unbroken Message word");
                    errors++;
                }
            }
            gX_GUI_Canvas_Clear(canvas);
            canvas->templateID = gX_GUI_TEMPLATE_NULL;
            gui.canvases.meta[0].UPDATE = true;
            gui.canvases.meta[0].DRAW = true;
            memset(gui.state.toastMessage, 0, sizeof(gui.state.toastMessage));
            memcpy(gui.state.toastMessage, "Tall", 4);
            for (gX_U32 i = 4; i + 5 < sizeof(gui.state.toastMessage); i += 5)
                memcpy((gX_I8*)gui.state.toastMessage + i, "\ntall", 5);
            if (gX_GUI_Template_Dispatch(gX_GUI_TEMPLATE_MESSAGE, 0) != 0) {
                errors++;
            } else {
                //[ai: idea=GX-I334, reason="very tall multiline toast shrinks to stay inside the capped panel"]
                gX_GUI_Element *tallEl = gX_Test_FindTextElement(canvas,
                    (const gX_I8 *)"Tall", true);
                gX_GUI_Element *tallClose =
                    gX_Test_FindTextElement(canvas, (const gX_I8 *)"X", false);
                gX_GUI_Element_Text_Layout tallLayout = tallEl
                    ? gX_GUI_Element_Text_Analyze(tallEl, 0)
                    : (gX_GUI_Element_Text_Layout){0};
                gX_F32 tallPanelH = 0.0f;
                gX_GUI_Element *tallElements =
                    (gX_GUI_Element*)canvas->elements.data;
                for (gX_U32 i = 0; i < canvas->elements.amount; i++) {
                    if (!canvas->elements.meta[i].USED) continue;
                    gX_GUI_Element *el = &tallElements[i];
                    if (gX_Test_ColorEq(el->color,
                            gui.style.a11y.surfaceSunken)
                        && el->rect.width > 200.0f)
                        tallPanelH = el->rect.height;
                }
                if (!tallEl || !tallClose || tallLayout.bounds.height <= 0.0f
                    || tallLayout.bounds.height > tallEl->rect.height + 0.5f
                    || !gX_Test_OverlayRectInside(tallLayout.bounds,
                        tallEl->rect)
                    || tallPanelH <= 0.0f || tallPanelH > 5.4f * 96.0f + 1.0f
                    || gX_Test_OverlayRectsOverlap(tallEl->rect,
                        tallClose->rect)
                    || !gX_Test_OverlayRectInside(tallEl->rect,
                        canvas->canvasBox)
                    || !gX_Test_OverlayRectInside(tallClose->rect,
                        canvas->canvasBox)) {
                    gX_TraceLog(gX_LOG_INFO,
                        "OVERLAY COMPOSITION FAIL: tall multiline Message bounds=%d panel=%.1f textH=%.1f rectH=%.1f lines=%u",
                        tallEl ? 1 : 0, (double)tallPanelH,
                        (double)tallLayout.bounds.height,
                        tallEl ? (double)tallEl->rect.height : -1.0,
                        tallLayout.lineCount);
                    errors++;
                }
            }
        }
        gX_GUI_Canvas_Clear(canvas);
        canvas->templateID = gX_GUI_TEMPLATE_NULL;
        canvas->canvasBox = (gX_Rectangle){0, 0, 1024, 768};
        gui.canvases.meta[0].UPDATE = true;
        gui.canvases.meta[0].DRAW = true;
        gui.dialogHasCancel = true;
        strcpy((char*)gui.dialogTitle,
            "Long dialog title that wraps across several lines without overflowing its panel");
        strcpy((char*)gui.dialogMessage,
            "Long dialog message with enough words to wrap across multiple lines and still keep a clear separation between the question and the action labels.");
        strcpy((char*)gui.dialogOkLabel,
            "Confirm long action label");
        strcpy((char*)gui.dialogCancelLabel,
            "Cancel long action label");
        if (gX_GUI_Template_Dispatch(gX_GUI_TEMPLATE_DIALOG, 0) != 0) {
            errors++;
        } else {
            gX_GUI_Element *titleEl = gX_Test_FindTextElement(canvas,
                (const gX_I8 *)"Long dialog title", true);
            gX_GUI_Element *bodyEl = gX_Test_FindTextElement(canvas,
                (const gX_I8 *)"Long dialog message", true);
            gX_GUI_Element *cancelEl = gX_Test_FindTextElement(canvas,
                (const gX_I8 *)"Cancel long action", true);
            gX_GUI_Element *okEl = gX_Test_FindTextElement(canvas,
                (const gX_I8 *)"Confirm long action", true);
            gX_GUI_Element_Text *titleText = titleEl
                ? gX_GUI_Element_Text_Get(titleEl, 0) : NULL;
            gX_GUI_Element_Text *bodyText = bodyEl
                ? gX_GUI_Element_Text_Get(bodyEl, 0) : NULL;
            gX_GUI_Element_Text *cancelText = cancelEl
                ? gX_GUI_Element_Text_Get(cancelEl, 0) : NULL;
            gX_GUI_Element_Text *okText = okEl
                ? gX_GUI_Element_Text_Get(okEl, 0) : NULL;
            if (!titleEl || !bodyEl || !cancelEl || !okEl
                || !titleText || !bodyText || !cancelText || !okText
                || !titleText->wrap || !bodyText->wrap
                || !cancelText->autoShrink || !okText->autoShrink
                || gX_Test_OverlayRectsOverlap(titleEl->rect, bodyEl->rect)
                || gX_Test_OverlayRectsOverlap(bodyEl->rect, cancelEl->rect)
                || gX_Test_OverlayRectsOverlap(bodyEl->rect, okEl->rect)
                || !gX_Test_OverlayRectInside(titleEl->rect,
                    canvas->canvasBox)
                || !gX_Test_OverlayRectInside(bodyEl->rect,
                    canvas->canvasBox)
                || !gX_Test_OverlayRectInside(cancelEl->rect,
                    canvas->canvasBox)
                || !gX_Test_OverlayRectInside(okEl->rect,
                    canvas->canvasBox)) {
                gX_TraceLog(gX_LOG_INFO,
                    "OVERLAY COMPOSITION FAIL: long Dialog wrap/bounds");
                errors++;
            }
            gX_GUI_Canvas_Clear(canvas);
            canvas->templateID = gX_GUI_TEMPLATE_NULL;
            canvas->canvasBox = (gX_Rectangle){0, 0, 640, 480};
            gui.canvases.meta[0].UPDATE = true;
            gui.canvases.meta[0].DRAW = true;
            if (gX_GUI_Template_Dispatch(gX_GUI_TEMPLATE_DIALOG, 0) != 0) {
                errors++;
            } else {
                gX_GUI_Element *narrowBody = gX_Test_FindTextElement(canvas,
                    (const gX_I8 *)"Long dialog message", true);
                gX_GUI_Element *narrowOk = gX_Test_FindTextElement(canvas,
                    (const gX_I8 *)"Confirm long action", true);
                if (!narrowBody || !narrowOk
                    || gX_Test_OverlayRectsOverlap(narrowBody->rect,
                        narrowOk->rect)
                    || !gX_Test_OverlayRectInside(narrowBody->rect,
                        canvas->canvasBox)
                    || !gX_Test_OverlayRectInside(narrowOk->rect,
                        canvas->canvasBox)) {
                    gX_TraceLog(gX_LOG_INFO,
                        "OVERLAY COMPOSITION FAIL: narrow Dialog bounds");
                    errors++;
                }
            }
        }
        gX_GUI_Canvas_Unload(canvas);
        gX_Heap_DeInit(&gui.canvases);
    }
    gui.dialogHasCancel = savedHasCancel;
    memcpy(gui.dialogTitle, savedTitle, sizeof(savedTitle));
    memcpy(gui.dialogMessage, savedMessage, sizeof(savedMessage));
    memcpy(gui.dialogOkLabel, savedOk, sizeof(savedOk));
    memcpy(gui.dialogCancelLabel, savedCancel, sizeof(savedCancel));
    gui.state.SHOW_MSG = savedShowMsg;
    memcpy(gui.state.toastMessage, savedToast, sizeof(savedToast));
    gui.focusCanvasID = savedFocusCanvas;
    gui.focusElementID = savedFocusElement;
    gX_Heap_Zero(&gui.canvases);
    gui.canvases = savedCanvases;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI overlay composition tests: all passed");
    return errors;
}

//opencode: layout tests — flex grow distribution, min/max clamps, wrap
//   lines, and anchor/percent placement (pure math + headless builder).
static gX_I32 gX_Tests_Layout(gX_I0)
{
    gX_I32 errors = 0;
    gX_GUI_Layout_Style style = {0};
    style.display = gX_GUI_ELEMENT_LAYOUT_DISPLAY_FLEX_ROW;
    style.justify = gX_GUI_ELEMENT_LAYOUT_JUSTIFY_START;
    style.align = gX_GUI_ELEMENT_LAYOUT_ALIGN_START;
    style.gap = 0.0f;
    //opencode: grow splits leftover space by weight (50/50 + 200 free 1:2).
    {
        gX_GUI_Layout_Item items[2] = {0};
        items[0].inW = 50.0f;
        items[0].inH = 20.0f;
        items[0].grow = 1.0f;
        items[1].inW = 50.0f;
        items[1].inH = 20.0f;
        items[1].grow = 2.0f;
        gX_GUI_Layout_Resolve(&style, 0.0f, 0.0f, 300.0f, 100.0f, items, 2);
        if (gX_Test_F32_Delta(items[0].outW, 116.67f) > 0.1f
            || gX_Test_F32_Delta(items[1].outW, 183.33f) > 0.1f)
        {
            gX_TraceLog(gX_LOG_INFO, "LAYOUT 1 FAIL: grow %f/%f",
                (double)items[0].outW, (double)items[1].outW);
            errors++;
        }
        if (gX_Test_F32_Delta(items[1].outX, 116.67f) > 0.1f)
        {
            gX_TraceLog(gX_LOG_INFO, "LAYOUT 1 FAIL: second x %f", (double)items[1].outX);
            errors++;
        }
    }
    //opencode: max clamps growth (second item pinned at 120).
    {
        gX_GUI_Layout_Item items[2] = {0};
        items[0].inW = 50.0f;
        items[0].inH = 20.0f;
        items[0].grow = 1.0f;
        items[1].inW = 50.0f;
        items[1].inH = 20.0f;
        items[1].grow = 2.0f;
        items[1].maxW = 120.0f;
        gX_GUI_Layout_Resolve(&style, 0.0f, 0.0f, 300.0f, 100.0f, items, 2);
        if (gX_Test_F32_Delta(items[1].outW, 120.0f) > 0.1f)
        {
            gX_TraceLog(gX_LOG_INFO, "LAYOUT 2 FAIL: max %f", (double)items[1].outW);
            errors++;
        }
    }
    //opencode: no-wrap overflow keeps one line (third item past the edge).
    {
        gX_GUI_Layout_Item items[3] = {0};
        for (gX_U32 i = 0; i < 3; i++)
        {
            items[i].inW = 100.0f;
            items[i].inH = 20.0f;
        }
        gX_GUI_Layout_Resolve(&style, 0.0f, 0.0f, 250.0f, 100.0f, items, 3);
        if (gX_Test_F32_Delta(items[2].outY, 0.0f) > 0.01f
            || gX_Test_F32_Delta(items[2].outX, 200.0f) > 0.01f)
        {
            gX_TraceLog(gX_LOG_INFO, "LAYOUT 3 FAIL: flat %f/%f",
                (double)items[2].outX, (double)items[2].outY);
            errors++;
        }
    }
    //opencode: wrap breaks the third item onto a second line.
    {
        gX_GUI_Layout_Item items[3] = {0};
        gX_GUI_Layout_Style wstyle = style;
        wstyle.wrap = true;
        for (gX_U32 i = 0; i < 3; i++)
        {
            items[i].inW = 100.0f;
            items[i].inH = 20.0f;
        }
        gX_GUI_Layout_Resolve(&wstyle, 0.0f, 0.0f, 250.0f, 100.0f, items, 3);
        if (gX_Test_F32_Delta(items[0].outX, 0.0f) > 0.01f
            || gX_Test_F32_Delta(items[1].outX, 100.0f) > 0.01f)
        {
            gX_TraceLog(gX_LOG_INFO, "LAYOUT 4 FAIL: line one %f/%f",
                (double)items[0].outX, (double)items[1].outX);
            errors++;
        }
        if (gX_Test_F32_Delta(items[2].outX, 0.0f) > 0.01f
            || gX_Test_F32_Delta(items[2].outY, 20.0f) > 0.01f)
        {
            gX_TraceLog(gX_LOG_INFO, "LAYOUT 4 FAIL: line two %f/%f",
                (double)items[2].outX, (double)items[2].outY);
            errors++;
        }
    }
    //opencode: anchor/percent placement on a synthetic 800x600 grid.
    //   A bare builder is used (Builder_New needs the resource manager,
    //   which is not up this early in the test run).
    {
        gX_GUI_Builder b = {0};
        gX_GUI_Element el = {0};
        b.widthDiv = 100;
        b.heightDiv = 75;
        b.currentElement = &el;
        gX_GUI_Builder_RectAnchored(&b, 2.0f, 1.0f,
            GX_GUI_ANCHOR_END, GX_GUI_ANCHOR_END, 0.0f, 0.0f);
        if (gX_Test_F32_Delta(el.rect.x, 600.0f) > 0.01f
            || gX_Test_F32_Delta(el.rect.y, 525.0f) > 0.01f
            || gX_Test_F32_Delta(el.rect.width, 200.0f) > 0.01f)
        {
            gX_TraceLog(gX_LOG_INFO, "LAYOUT 5 FAIL: anchor end %f/%f",
                (double)el.rect.x, (double)el.rect.y);
            errors++;
        }
        gX_GUI_Builder_RectAnchored(&b, 2.0f, 1.0f,
            GX_GUI_ANCHOR_CENTER, GX_GUI_ANCHOR_CENTER, 0.0f, 0.0f);
        if (gX_Test_F32_Delta(el.rect.x, 300.0f) > 0.01f
            || gX_Test_F32_Delta(el.rect.y, 262.5f) > 0.01f)
        {
            gX_TraceLog(gX_LOG_INFO, "LAYOUT 5 FAIL: anchor center %f/%f",
                (double)el.rect.x, (double)el.rect.y);
            errors++;
        }
        gX_GUI_Builder_RectPercent(&b, 0.5f, 0.5f, 0.5f, 0.5f);
        if (gX_Test_F32_Delta(el.rect.x, 400.0f) > 0.01f
            || gX_Test_F32_Delta(el.rect.y, 300.0f) > 0.01f
            || gX_Test_F32_Delta(el.rect.width, 400.0f) > 0.01f
            || gX_Test_F32_Delta(el.rect.height, 300.0f) > 0.01f)
        {
            gX_TraceLog(gX_LOG_INFO, "LAYOUT 5 FAIL: percent %f/%f",
                (double)el.rect.x, (double)el.rect.y);
            errors++;
        }
    }
    //[ai: idea=GX-I295, reason="M6 flex min/max apply with stretch, wrap, grow and transpose"]
    {
        gX_GUI_Layout_Style rowStyle = style;
        rowStyle.align = gX_GUI_ELEMENT_LAYOUT_ALIGN_STRETCH;
        gX_GUI_Layout_Item items[2] = {0};
        items[0].inW = 60.0f;
        items[0].inH = 0.0f;
        items[0].maxW = 25.0f;
        items[0].maxH = 12.0f;
        items[1].inW = 10.0f;
        items[1].inH = 20.0f;
        gX_GUI_Layout_Resolve(&rowStyle, 0.0f, 0.0f, 100.0f, 100.0f,
            items, 2);
        if (gX_Test_F32_Delta(items[0].outW, 25.0f) > 0.01f
            || gX_Test_F32_Delta(items[0].outH, 12.0f) > 0.01f
            || gX_Test_F32_Delta(items[1].outX, 25.0f) > 0.01f) {
            gX_TraceLog(gX_LOG_INFO, "LAYOUT 7 FAIL: row bounds %.1fx%.1f next=%.1f",
                (double)items[0].outW, (double)items[0].outH,
                (double)items[1].outX);
            errors++;
        }
    }
    {
        gX_GUI_Layout_Style colStyle = style;
        colStyle.display = gX_GUI_ELEMENT_LAYOUT_DISPLAY_FLEX_COL;
        colStyle.align = gX_GUI_ELEMENT_LAYOUT_ALIGN_STRETCH;
        gX_GUI_Layout_Item items[2] = {0};
        items[0].inW = 0.0f;
        items[0].inH = 60.0f;
        items[0].maxW = 12.0f;
        items[0].maxH = 25.0f;
        items[1].inW = 20.0f;
        items[1].inH = 10.0f;
        gX_GUI_Layout_Resolve(&colStyle, 0.0f, 0.0f, 100.0f, 100.0f,
            items, 2);
        if (gX_Test_F32_Delta(items[0].outW, 12.0f) > 0.01f
            || gX_Test_F32_Delta(items[0].outH, 25.0f) > 0.01f
            || gX_Test_F32_Delta(items[1].outY, 25.0f) > 0.01f) {
            gX_TraceLog(gX_LOG_INFO, "LAYOUT 8 FAIL: transpose bounds %.1fx%.1f next=%.1f",
                (double)items[0].outW, (double)items[0].outH,
                (double)items[1].outY);
            errors++;
        }
    }
    {
        gX_GUI_Layout_Style wrapStyle = style;
        wrapStyle.align = gX_GUI_ELEMENT_LAYOUT_ALIGN_STRETCH;
        wrapStyle.wrap = true;
        gX_GUI_Layout_Item items[2] = {0};
        items[0].inW = 60.0f;
        items[0].inH = 20.0f;
        items[0].maxW = 25.0f;
        items[0].maxH = 12.0f;
        items[1].inW = 20.0f;
        items[1].inH = 20.0f;
        gX_GUI_Layout_Resolve(&wrapStyle, 0.0f, 0.0f, 30.0f, 100.0f,
            items, 2);
        if (gX_Test_F32_Delta(items[0].outW, 25.0f) > 0.01f
            || gX_Test_F32_Delta(items[0].outH, 12.0f) > 0.01f
            || gX_Test_F32_Delta(items[1].outX, 0.0f) > 0.01f
            || gX_Test_F32_Delta(items[1].outY, 12.0f) > 0.01f) {
            gX_TraceLog(gX_LOG_INFO, "LAYOUT 9 FAIL: wrap bounds %.1fx%.1f next=%.1f,%.1f",
                (double)items[0].outW, (double)items[0].outH,
                (double)items[1].outX, (double)items[1].outY);
            errors++;
        }
    }
    {
        gX_GUI_Layout_Style growStyle = style;
        growStyle.align = gX_GUI_ELEMENT_LAYOUT_ALIGN_START;
        gX_GUI_Layout_Item items[2] = {0};
        items[0].inW = 20.0f;
        items[0].inH = 10.0f;
        items[0].grow = 1.0f;
        items[0].maxW = 25.0f;
        items[1].inW = 20.0f;
        items[1].inH = 10.0f;
        items[1].grow = 1.0f;
        gX_GUI_Layout_Resolve(&growStyle, 0.0f, 0.0f, 100.0f, 100.0f,
            items, 2);
        if (gX_Test_F32_Delta(items[0].outW, 25.0f) > 0.01f
            || gX_Test_F32_Delta(items[1].outW, 50.0f) > 0.01f
            || gX_Test_F32_Delta(items[1].outX, 25.0f) > 0.01f) {
            gX_TraceLog(gX_LOG_INFO, "LAYOUT 10 FAIL: grow bounds %.1f/%.1f next=%.1f",
                (double)items[0].outW, (double)items[1].outW,
                (double)items[1].outX);
            errors++;
        }
    }
    //[ai: idea=GX-I295, reason="M4 repeated layout resolve keeps authored auto sizing"]
    {
        gX_GUI_Canvas canvas = {0};
        gX_GUI_Canvas_Load(&canvas);
        canvas.canvasBox = (gX_Rectangle){0, 0, 100, 100};
        gX_GUI_Canvas_Add_Element(&canvas);
        gX_GUI_Canvas_Add_Element(&canvas);
        gX_GUI_Canvas_Add_Element(&canvas);
        gX_GUI_Element *elems = (gX_GUI_Element *)canvas.elements.data;
        elems[0].id = 0;
        elems[1].id = 1;
        elems[2].id = 2;
        elems[0].visible = elems[1].visible = elems[2].visible = true;
        gX_GUI_Element_Add_Layout(&elems[0]);
        gX_GUI_Element_Layout *layout = gX_GUI_Element_Layout_Get(&elems[0], 0);
        if (!layout) {
            errors++;
        } else {
            layout->display = gX_GUI_ELEMENT_LAYOUT_DISPLAY_FLEX_ROW;
            layout->align = gX_GUI_ELEMENT_LAYOUT_ALIGN_STRETCH;
            layout->childCount = 2;
            layout->children[0] = 1;
            layout->children[1] = 2;
            elems[0].rect = (gX_Rectangle){0, 0, 200, 100};
            elems[1].rect = (gX_Rectangle){0, 0, 0, 0};
            elems[1].stateRendering.RECT_AUTO_WIDTH = true;
            elems[1].stateRendering.RECT_AUTO_HEIGHT = true;
            gX_Texture fake = {0};
            fake.width = 30;
            fake.height = 15;
            if (gX_GUI_Element_Add_Texture(&elems[1]) != 0) {
                errors++;
            } else {
                gX_GUI_Element_Texture *tex =
                    gX_GUI_Element_Texture_Get(&elems[1], 0);
                if (!tex) errors++;
                else {
                    tex->texture = &fake;
                    tex->params.scale = (gX_F32v2){1.0f, 1.0f};
                }
            }
            elems[2].rect = (gX_Rectangle){0, 0, 40, 0};
            gX_GUI_Element_Layout_Resolve(&elems[0], &canvas);
            if (elems[1].rect.width != 30.0f
                || elems[2].rect.x != 30.0f
                || elems[2].rect.height != 100.0f) {
                gX_TraceLog(gX_LOG_INFO,
                    "LAYOUT 11 FAIL: first solve w=%.1f x=%.1f h=%.1f",
                    (double)elems[1].rect.width, (double)elems[2].rect.x,
                    (double)elems[2].rect.height);
                errors++;
            }
            fake.width = 45;
            elems[0].rect.height = 50.0f;
            gX_GUI_Element_Layout_Resolve(&elems[0], &canvas);
            if (elems[1].rect.width != 45.0f
                || elems[2].rect.x != 45.0f
                || elems[2].rect.height != 50.0f) {
                gX_TraceLog(gX_LOG_INFO,
                    "LAYOUT 12 FAIL: repeat solve lost auto sizes w=%.1f x=%.1f h=%.1f",
                    (double)elems[1].rect.width, (double)elems[2].rect.x,
                    (double)elems[2].rect.height);
                errors++;
            }
        }
        gX_GUI_Canvas_Unload(&canvas);
    }
    //opencode: nested capture — grandchildren owned by a closed inner
    //   container are skipped by the outer capture (no double-parenting).
    {
        gX_GUI_Canvas *c = NULL;
        gX_GUI_Element *elems = NULL;
        gX_GUI_Element_Layout *outer = NULL;
        gX_GUI_Element_Layout *inner = NULL;
        gX_Heap_Zero(&gui.canvases);
        gX_Heap_SetBlockSize(&gui.canvases, sizeof(gX_GUI_Canvas));
        gX_Heap_SetMax(&gui.canvases, 2);
        gX_Heap_SetAmount(&gui.canvases, 0);
        if (gX_Heap_Init(&gui.canvases) != 0)
        {
            gX_TraceLog(gX_LOG_INFO, "LAYOUT 6 FAIL: canvas heap init");
            errors++;
        }
        else
        {
            gX_U32 i = 0;
            gX_GUI_Add_Canvas();
            c = &((gX_GUI_Canvas*)gui.canvases.data)[0];
            for (i = 0; i < 6; i++)
            {
                if (gX_GUI_Canvas_Add_Element(c) < 0)
                {
                    gX_TraceLog(gX_LOG_INFO, "LAYOUT 6 FAIL: element add %u", i);
                    errors++;
                }
            }
            elems = (gX_GUI_Element*)c->elements.data;
            for (i = 0; i < 6; i++) elems[i].id = i;
            gX_GUI_Element_Add_Layout(&elems[0]);
            gX_GUI_Element_Add_Layout(&elems[2]);
            outer = gX_GUI_Element_Layout_Get(&elems[0], 0);
            inner = gX_GUI_Element_Layout_Get(&elems[2], 0);
            if (!outer || !inner)
            {
                gX_TraceLog(gX_LOG_INFO, "LAYOUT 6 FAIL: layout add/get");
                errors++;
            }
            else
            {
                //opencode: simulate the already-closed inner container
                //   owning slots 3..4; outer must capture 1, 2, 5 only.
                inner->childCount = 2;
                inner->children[0] = 3;
                inner->children[1] = 4;
                inner->memberFirst = 3;
                inner->memberLast = 4;
                gX_GUI_Canvas_Layout_Capture(c, 0, outer);
                if (outer->childCount != 3
                    || outer->children[0] != 1
                    || outer->children[1] != 2
                    || outer->children[2] != 5)
                {
                    gX_TraceLog(gX_LOG_INFO, "LAYOUT 6 FAIL: children %u [%d %d %d]",
                        outer->childCount,
                        outer->childCount > 0 ? outer->children[0] : -9,
                        outer->childCount > 1 ? outer->children[1] : -9,
                        outer->childCount > 2 ? outer->children[2] : -9);
                    errors++;
                }
                if (outer->memberFirst != 1 || outer->memberLast != 5)
                {
                    gX_TraceLog(gX_LOG_INFO, "LAYOUT 6 FAIL: range %d..%d",
                        outer->memberFirst, outer->memberLast);
                    errors++;
                }
            }
            gX_GUI_Canvas_Unload(c);
            gX_Heap_DeInit(&gui.canvases);
            gX_Heap_Zero(&gui.canvases);
        }
    }
    if (errors == 0) gX_TraceLog(gX_LOG_INFO, "LAYOUT tests: all passed");
    return errors;
}

//[ai: idea=GX-I295, reason="M4 first-frame picking resolves CSS/layout before hit tests"]
static gX_I32 gX_Tests_GUI_LayoutPrePick(gX_I0) {
    gX_I32 errors = 0;
    gX_Heap savedCanvases = gui.canvases;
    gX_GUI_OcclusionCheck savedOcclusion = gui.occlusion;
    gX_F32v2 savedMouse = input.mouse.coord;
    gX_I32 savedModal = gui.modalCanvasID;
    gX_I1 savedPtrActive = gui.pointerCaptureActive;
    gX_I32 savedPtrCanvas = gui.pointerCaptureCanvasID;
    gX_I32 savedPtrElement = gui.pointerCaptureElementID;
    gX_I32 savedFocusCanvas = gui.focusCanvasID;
    gX_I32 savedFocusElement = gui.focusElementID;

    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 1);
    gX_Heap_SetAmount(&gui.canvases, 0);
    if (gX_Heap_Init(&gui.canvases) != 0 || gX_GUI_Add_Canvas() != 0) {
        gX_TraceLog(gX_LOG_INFO, "LAYOUT PREPICK FAIL: canvas setup");
        errors++;
    } else {
        gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(0);
        canvas->canvasBox = (gX_Rectangle){0, 0, 400, 200};
        canvas->buffer.loadingState.loaded = false;
        gui.pointerCaptureActive = false;
        gui.pointerCaptureCanvasID = -1;
        gui.pointerCaptureElementID = -1;
        gui.modalCanvasID = -1;

        gX_I32 addFirst = gX_GUI_Canvas_Add_Element(canvas);
        gX_I32 addSecond = gX_GUI_Canvas_Add_Element(canvas);
        if (addFirst != 0) errors++;
        if (addSecond != 1) errors++;
        if (addFirst == 0 && addSecond == 1) {
            gX_GUI_Element *elems = (gX_GUI_Element *)canvas->elements.data;
            elems[0].id = 0;
            elems[1].id = 1;
            elems[0].visible = true;
            elems[1].visible = true;
            elems[0].rect = (gX_Rectangle){0, 0, 200, 100};
            elems[1].rect = (gX_Rectangle){250, 0, 80, 40};
            gX_GUI_Element_Add_Layout(&elems[0]);
            gX_GUI_Element_Layout *layout =
                gX_GUI_Element_Layout_Get(&elems[0], 0);
            if (!layout) {
                errors++;
            } else {
                layout->display = gX_GUI_ELEMENT_LAYOUT_DISPLAY_FLEX_ROW;
                layout->align = gX_GUI_ELEMENT_LAYOUT_ALIGN_START;
                layout->childCount = 1;
                layout->children[0] = 1;
                input.mouse.coord = (gX_F32v2){290.0f, 20.0f};
                gX_GUI_Test_ResolveAndPick();
                if (gui.occlusion.canvasID != -1
                    || elems[1].rect.x != 0.0f || elems[1].rect.width != 80.0f) {
                    gX_TraceLog(gX_LOG_INFO,
                        "LAYOUT PREPICK FAIL: old rect hit or unresolved x=%.1f hit=%d",
                        (double)elems[1].rect.x, gui.occlusion.canvasID);
                    errors++;
                }
                input.mouse.coord = (gX_F32v2){40.0f, 20.0f};
                gX_GUI_Test_ResolveAndPick();
                if (gui.occlusion.canvasID != 0
                    || gui.occlusion.elementID != 1) {
                    gX_TraceLog(gX_LOG_INFO,
                        "LAYOUT PREPICK FAIL: new rect miss hit=%d/%d",
                        gui.occlusion.canvasID, gui.occlusion.elementID);
                    errors++;
                }
            }
        }

        if (gX_GUI_Canvas_Clear(canvas) != 0
            || gX_GUI_Canvas_Add_Element(canvas) != 0
            || gX_GUI_Canvas_Add_Element(canvas) != 1) {
            errors++;
        } else {
            gX_GUI_Element *elems = (gX_GUI_Element *)canvas->elements.data;
            elems[0].id = 0;
            elems[1].id = 1;
            elems[0].visible = true;
            elems[1].visible = true;
            elems[0].rect = (gX_Rectangle){20, 20, 100, 50};
            elems[1].rect = (gX_Rectangle){20, 20, 100, 50};
            snprintf((char *)elems[0].cssStyle, sizeof(elems[0].cssStyle),
                "%s", "layer: 5;");
            snprintf((char *)elems[1].cssStyle, sizeof(elems[1].cssStyle),
                "%s", "layer: 1;");
            input.mouse.coord = (gX_F32v2){50.0f, 40.0f};
            gX_GUI_Test_ResolveAndPick();
            if (gui.occlusion.elementID != 0) {
                gX_TraceLog(gX_LOG_INFO,
                    "LAYOUT PREPICK FAIL: CSS layer top lost (%d)",
                    gui.occlusion.elementID);
                errors++;
            }
            snprintf((char *)elems[0].cssStyle, sizeof(elems[0].cssStyle),
                "%s", "layer: 1;");
            snprintf((char *)elems[1].cssStyle, sizeof(elems[1].cssStyle),
                "%s", "layer: 5;");
            gX_GUI_Test_ResolveAndPick();
            if (gui.occlusion.elementID != 1) {
                gX_TraceLog(gX_LOG_INFO,
                    "LAYOUT PREPICK FAIL: swapped CSS layer winner wrong (%d)",
                    gui.occlusion.elementID);
                errors++;
            }
        }
        gX_GUI_Canvas_Unload(canvas);
        gX_Heap_DeInit(&gui.canvases);
    }
    gX_Heap_Zero(&gui.canvases);
    gui.canvases = savedCanvases;
    gui.occlusion = savedOcclusion;
    input.mouse.coord = savedMouse;
    gui.modalCanvasID = savedModal;
    gui.pointerCaptureActive = savedPtrActive;
    gui.pointerCaptureCanvasID = savedPtrCanvas;
    gui.pointerCaptureElementID = savedPtrElement;
    gui.focusCanvasID = savedFocusCanvas;
    gui.focusElementID = savedFocusElement;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI LAYOUT PREPICK tests: all passed");
    return errors;
}

//[ai: idea=GX-I295, reason="M7 validate markup limits and stage reload before clearing"]
static gX_I1 gX_Test_MarkupHeap_Init(gX_Heap *heap, gX_U32 blockSize,
    gX_U32 amount);
static gX_I1 gX_Test_Markup_Init(gX_Markup *markup, gX_U32 amount);
static gX_I1 gX_Test_MarkupWriteNested(const gX_I8 *path, gX_I32 containers) {
    FILE *f = fopen((const char *)path, "wb");
    if (!f) return false;
    gX_I1 ok = fputs("{\"name\":\"nested\",\"templateID\":0,\"elements\":[", f) >= 0;
    for (gX_I32 i = 0; ok && i < containers; i++)
        ok = fputs("{\"type\":\"container\",\"children\":[", f) >= 0;
    if (ok) ok = fputs("{\"type\":\"rect\"}", f) >= 0;
    for (gX_I32 i = 0; ok && i < containers; i++)
        ok = fputs("]}", f) >= 0;
    if (ok) ok = fputs("]}", f) >= 0;
    if (fclose(f) != 0) ok = false;
    return ok;
}

static gX_I1 gX_Test_MarkupWriteChildren(const gX_I8 *path, gX_I32 children) {
    FILE *f = fopen((const char *)path, "wb");
    if (!f) return false;
    gX_I1 ok = fputs("{\"name\":\"children\",\"templateID\":0,\"elements\":[{\"type\":\"container\",\"children\":[", f) >= 0;
    for (gX_I32 i = 0; ok && i < children; i++) {
        if (i > 0) ok = fputc(',', f) != EOF;
        if (ok) ok = fputs("{\"type\":\"rect\"}", f) >= 0;
    }
    if (ok) ok = fputs("]}]}", f) >= 0;
    if (fclose(f) != 0) ok = false;
    return ok;
}

static gX_I1 gX_Test_MarkupWriteFlat(const gX_I8 *path, gX_I32 elements,
    const gX_I8 *name) {
    FILE *f = fopen((const char *)path, "wb");
    if (!f) return false;
    gX_I1 ok = fputs("{\"name\":\"flat\",\"templateID\":0,\"elements\":[", f) >= 0;
    for (gX_I32 i = 0; ok && i < elements; i++) {
        if (i > 0) ok = fputc(',', f) != EOF;
        if (!ok) break;
        if (name) ok = fprintf(f, "{\"type\":\"rect\",\"name\":\"%s\"}",
            (const char *)name) > 0;
        else ok = fputs("{\"type\":\"rect\"}", f) >= 0;
    }
    if (ok) ok = fputs("]}", f) >= 0;
    if (fclose(f) != 0) ok = false;
    return ok;
}

static gX_I32 gX_Tests_GUI_MarkupValidation(gX_I0) {
    gX_I32 errors = 0;
    gX_I8 nestedBuf[160], childrenBuf[160], totalBuf[160], malformedBuf[160];
    gX_I8 txBuf[160];
    gX_Tests_TempPath("markup_nested.json", nestedBuf, sizeof(nestedBuf));
    gX_Tests_TempPath("markup_children.json", childrenBuf, sizeof(childrenBuf));
    gX_Tests_TempPath("markup_total.json", totalBuf, sizeof(totalBuf));
    gX_Tests_TempPath("markup_malformed.json", malformedBuf, sizeof(malformedBuf));
    gX_Tests_TempPath("markup_tx.json", txBuf, sizeof(txBuf));
    const gX_I8 *nestedPath = nestedBuf;
    const gX_I8 *childrenPath = childrenBuf;
    const gX_I8 *totalPath = totalBuf;
    const gX_I8 *malformedPath = malformedBuf;
    const gX_I8 *txPath = txBuf;

    if (!gX_Test_MarkupWriteNested(nestedPath, 8)
        || !gX_Test_MarkupWriteChildren(childrenPath, 32)
        || !gX_Test_MarkupWriteFlat(totalPath, 128, NULL)
        || !gX_Tests_WriteFile(malformedPath, (const gX_I8 *)"{\"elements\":[")) {
        gX_TraceLog(gX_LOG_INFO, "GUI MARKUP VALIDATION FAIL: fixture write");
        return errors + 1;
    }
    {
        gX_Markup m = {0};
        if (gX_GUI_Markup_Load(&m, nestedPath) != 0) {
            gX_TraceLog(gX_LOG_INFO, "GUI MARKUP VALIDATION FAIL: depth 8 rejected");
            errors++;
        }
        gX_GUI_Markup_Clear(&m);
        gX_Test_MarkupWriteNested(nestedPath, 9);
        if (gX_GUI_Markup_Load(&m, nestedPath) == 0) {
            gX_TraceLog(gX_LOG_INFO, "GUI MARKUP VALIDATION FAIL: depth 9 accepted");
            errors++;
        }
        gX_Test_MarkupWriteChildren(childrenPath, 33);
        if (gX_GUI_Markup_Load(&m, childrenPath) == 0) {
            gX_TraceLog(gX_LOG_INFO, "GUI MARKUP VALIDATION FAIL: 33 children accepted");
            errors++;
        }
        gX_Test_MarkupWriteFlat(totalPath, 129, NULL);
        if (gX_GUI_Markup_Load(&m, totalPath) == 0) {
            gX_TraceLog(gX_LOG_INFO, "GUI MARKUP VALIDATION FAIL: total 129 accepted");
            errors++;
        }
        if (gX_GUI_Markup_Load(&m, malformedPath) == 0) {
            gX_TraceLog(gX_LOG_INFO, "GUI MARKUP VALIDATION FAIL: malformed JSON accepted");
            errors++;
        }
    }

    {
        gX_GUI_Canvas canvas = {0};
        gX_GUI_Builder b = {0};
        if (gX_GUI_Canvas_Load(&canvas) == 0) {
            b.canvas = &canvas;
            b.width = 800;
            b.height = 600;
            b.widthDiv = 100;
            b.heightDiv = 75;
            b.aspRatio = 800.0f / 600.0f;
            b.elementIndex = -1;
            gX_I1 ok = 1;
            for (gX_I32 i = 0; i < 8; i++)
                if (!gX_GUI_Builder_Layout_Begin(&b, 0.5f, 0.5f, 1.0f, 1.0f))
                    ok = 0;
            if (!ok || b.layoutDepth != 8) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI MARKUP VALIDATION FAIL: eight layout frames rejected/depth %d",
                    b.layoutDepth);
                errors++;
            }
            if (gX_GUI_Builder_Layout_Begin(&b, 0.5f, 0.5f, 1.0f, 1.0f)
                || b.layoutDepth != 8) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI MARKUP VALIDATION FAIL: ninth layout frame accepted/corrupted depth %d",
                    b.layoutDepth);
                errors++;
            }
            for (gX_I32 i = 0; i < 8; i++) gX_GUI_Builder_Layout_End(&b);
            if (b.layoutDepth != 0 || b.curLayout != NULL) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI MARKUP VALIDATION FAIL: paired End did not unwind");
                errors++;
            }
            gX_GUI_Canvas_Unload(&canvas);
        } else {
            errors++;
        }
    }

    {
        gX_GUI_Canvas canvas = {0};
        gX_Markup bad = {0};
        if (gX_Test_Markup_Init(&bad, 1)) {
            gX_MarkupElement *root = (gX_MarkupElement *)bad.elements.data;
            snprintf((char *)root[0].type, sizeof(root[0].type), "%s", "container");
            if (gX_Test_MarkupHeap_Init(&root[0].children,
                    sizeof(gX_MarkupElement), 33)) {
                if (gX_GUI_Canvas_Load(&canvas) != 0
                    || gX_GUI_Canvas_Add_Element(&canvas) != 0) {
                    errors++;
                } else {
                    gX_GUI_Element *old = (gX_GUI_Element *)canvas.elements.data;
                    snprintf((char *)old[0].name, sizeof(old[0].name), "%s", "keep");
                    if (gX_GUI_Markup_Build(&bad, &canvas)
                        || canvas.elements.amount != 1
                        || strcmp((const char *)old[0].name, "keep") != 0) {
                        gX_TraceLog(gX_LOG_INFO,
                            "GUI MARKUP VALIDATION FAIL: over-limit build mutated canvas");
                        errors++;
                    }
                }
            } else {
                errors++;
            }
            gX_GUI_Markup_Clear(&bad);
        } else {
            errors++;
        }
        if (canvas.elements.state.INITIALIZED) gX_GUI_Canvas_Unload(&canvas);
    }

    {
        gX_Heap savedCanvases = gui.canvases;
        gX_Heap_Zero(&gui.canvases);
        gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
        gX_Heap_SetMax(&gui.canvases, 1);
        gX_Heap_SetAmount(&gui.canvases, 0);
        if (gX_Heap_Init(&gui.canvases) != 0 || gX_GUI_Add_Canvas() != 0) {
            errors++;
        } else {
            gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(0);
            canvas->canvasBox = (gX_Rectangle){0, 0, 800, 600};
            if (gX_GUI_Canvas_Add_Element(canvas) != 0) {
                errors++;
            } else {
                gX_GUI_Element *old = (gX_GUI_Element *)canvas->elements.data;
                snprintf((char *)old[0].name, sizeof(old[0].name), "%s", "keep");
            }
            if (!gX_Tests_WriteFile(txPath, (const gX_I8 *)
                    "{\"name\":\"tx\",\"templateID\":0,\"elements\":[{\"type\":\"rect\",\"name\":\"good\"}]}")) {
                errors++;
            }
            gX_GUI_Template_RegisterMarkup(txPath);
            if (gX_GUI_Template_Dispatch(GX_GUI_TEMPLATE_MARKUP, 0) != 0
                || canvas->elements.amount != 1
                || strcmp((const char *)((gX_GUI_Element *)canvas->elements.data)[0].name,
                    "good") != 0
                || canvas->templateID != GX_GUI_TEMPLATE_MARKUP) {
                gX_TraceLog(gX_LOG_INFO,
                    "GUI MARKUP VALIDATION FAIL: staged valid build not committed");
                errors++;
            }
            if (gX_Tests_WriteFile(txPath, (const gX_I8 *)"{\"elements\":[")) {
                gX_GUI_Template_Dispatch(GX_GUI_TEMPLATE_MARKUP, 0);
                if (canvas->elements.amount != 1
                    || strcmp((const char *)((gX_GUI_Element *)canvas->elements.data)[0].name,
                        "good") != 0) {
                    gX_TraceLog(gX_LOG_INFO,
                        "GUI MARKUP VALIDATION FAIL: rejected reload replaced prior controls");
                    errors++;
                }
            } else {
                errors++;
            }
            if (gX_Test_MarkupWriteNested(txPath, 9)) {
                gX_GUI_Template_Dispatch(GX_GUI_TEMPLATE_MARKUP, 0);
                if (canvas->elements.amount != 1
                    || strcmp((const char *)((gX_GUI_Element *)canvas->elements.data)[0].name,
                        "good") != 0) {
                    gX_TraceLog(gX_LOG_INFO,
                        "GUI MARKUP VALIDATION FAIL: over-depth reload replaced prior controls");
                    errors++;
                }
            } else {
                errors++;
            }
            gX_GUI_Canvas_Unload(canvas);
            gX_Heap_DeInit(&gui.canvases);
        }
        gX_Heap_Zero(&gui.canvases);
        gui.canvases = savedCanvases;
    }
    remove((char *)nestedPath);
    remove((char *)childrenPath);
    remove((char *)totalPath);
    remove((char *)malformedPath);
    remove((char *)txPath);
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI MARKUP VALIDATION tests: all passed");
    return errors;
}

//opencode: build deterministic nested markup heaps for the lifecycle tests.
static gX_I1 gX_Test_MarkupHeap_Init(gX_Heap *heap, gX_U32 blockSize,
    gX_U32 amount)
{
    if (!heap || blockSize == 0 || amount == 0) return false;
    gX_Heap_Zero(heap);
    gX_Heap_SetBlockSize(heap, blockSize);
    gX_Heap_SetMax(heap, amount);
    gX_Heap_SetAmount(heap, amount);
    if (gX_Heap_Init(heap) != 0 || !heap->data || !heap->meta) return false;
    for (gX_U32 i = 0; i < amount; i++) heap->meta[i].USED = true;
    return true;
}

//opencode: initialize a root markup heap with all requested slots live.
static gX_I1 gX_Test_Markup_Init(gX_Markup *markup, gX_U32 amount)
{
    if (!markup || !gX_Test_MarkupHeap_Init(&markup->elements,
        sizeof(gX_MarkupElement), amount)) return false;
    return true;
}

//opencode: dock RT resize must pool old targets and mark new-size targets
//   unloaded/pending so the allocator replaces their backing storage.
static gX_I32 gX_Tests_GUI_DockResize(gX_I0)
{
    gX_I32 errors = 0;
    gX_U32 savedWindowWidth = maindata.windowWidth;
    gX_U32 savedWindowHeight = maindata.windowHeight;
    gX_RenderTexture_Wrapper savedPing = gui.ping;
    gX_RenderTexture_Wrapper savedPong = gui.pong;
    gX_RenderTexture_Wrapper savedBackground = gui.composite.background;
    gX_I0 *savedPool = gX_Malloc(sizeof(gui.bufferPool));
    if (!savedPool) return 1;
    memcpy(savedPool, gui.bufferPool, sizeof(gui.bufferPool));
    memset(gui.bufferPool, 0, sizeof(gui.bufferPool));

    gui.ping = (gX_RenderTexture_Wrapper){0};
    gui.pong = (gX_RenderTexture_Wrapper){0};
    gui.composite.background = (gX_RenderTexture_Wrapper){0};
    gui.ping.width = 800;
    gui.ping.height = 600;
    gui.ping.rt.id = 101;
    gui.ping.loadingState.loaded = true;
    gui.pong.width = 800;
    gui.pong.height = 600;
    gui.pong.rt.id = 102;
    gui.pong.loadingState.loaded = true;
    gui.composite.background.width = 800;
    gui.composite.background.height = 600;
    gui.composite.background.rt.id = 103;
    gui.composite.background.loadingState.loaded = true;
    maindata.windowWidth = 1280;
    maindata.windowHeight = 720;

    gX_GUI_Test_Dock_RTs_WindowSize();
    if (gui.ping.width != 1280 || gui.ping.height != 720
        || gui.pong.width != 1280 || gui.pong.height != 720
        || gui.composite.background.width != 1280
        || gui.composite.background.height != 720) errors++;
    if (!gui.ping.loadingState.load || gui.ping.loadingState.loaded
        || !gui.pong.loadingState.load || gui.pong.loadingState.loaded
        || !gui.composite.background.loadingState.load
        || gui.composite.background.loadingState.loaded) {
        gX_TraceLog(gX_LOG_INFO, "GUI DOCK RESIZE FAIL: targets not pending allocation");
        errors++;
    }
    if (!gui.bufferPool[0].used || !gui.bufferPool[1].used
        || !gui.bufferPool[2].used
        || gui.bufferPool[0].rt.rt.id != 101
        || gui.bufferPool[1].rt.rt.id != 102
        || gui.bufferPool[2].rt.rt.id != 103
        || gui.bufferPool[0].width != 800 || gui.bufferPool[0].height != 600
        || gui.bufferPool[1].width != 800 || gui.bufferPool[1].height != 600
        || gui.bufferPool[2].width != 800 || gui.bufferPool[2].height != 600) {
        gX_TraceLog(gX_LOG_INFO, "GUI DOCK RESIZE FAIL: old targets not pooled");
        errors++;
    }

    maindata.windowWidth = savedWindowWidth;
    maindata.windowHeight = savedWindowHeight;
    gui.ping = savedPing;
    gui.pong = savedPong;
    gui.composite.background = savedBackground;
    memcpy(gui.bufferPool, savedPool, sizeof(gui.bufferPool));
    gX_Free(savedPool);
    if (errors == 0) gX_TraceLog(gX_LOG_INFO, "GUI DOCK RESIZE tests: all passed");
    return errors;
}

//opencode: removing an active modal canvas must close its scope and restore
//   the background canvas focus instead of leaving stale IDs behind.
static gX_I32 gX_Tests_GUI_ModalCanvasRemoval(gX_I0)
{
    gX_I32 errors = 0;
    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 2);
    gX_Heap_SetAmount(&gui.canvases, 0);
    if (gX_Heap_Init(&gui.canvases) != 0) return 1;
    gui.focusEnabled = true;
    gui.focusCanvasID = -1;
    gui.focusElementID = -1;
    gui.modalCanvasID = -1;
    gui.modalPreviousFocusCanvasID = -1;
    gui.modalPreviousFocusElementID = -1;
    gui.modalDismissOnOutside = false;
    gui.focusFirstPending = false;
    gui.modalDepth = 0;
    gX_GUI_PointerCapture_Clear();

    for (gX_U32 i = 0; i < 2; i++) {
        if (gX_GUI_Add_Canvas() != 0) errors++;
    }
    gX_GUI_Canvas *canvases = (gX_GUI_Canvas *)gui.canvases.data;
    for (gX_U32 i = 0; i < 2; i++) {
        if (gX_GUI_Canvas_Add_Element(&canvases[i]) != 0) errors++;
        else {
            gX_GUI_Element *element = &((gX_GUI_Element *)canvases[i].elements.data)[0];
            element->visible = true;
            element->state.FOCUSABLE = true;
        }
    }
    if (!gX_GUI_Focus_Set(0, 0) || gX_GUI_Modal_Open(1, false) != 0
        || !gX_GUI_Focus_Set(1, 0)) errors++;
    if (gX_GUI_Remove_Canvas(1) != 0) errors++;
    if (gX_GUI_Modal_IsOpen() || !gX_GUI_Canvas_InputAllowed(0)
        || gui.focusCanvasID != 0 || gui.focusElementID != 0) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI MODAL REMOVE FAIL: removed modal retained scope/focus (%d,%d,%d)",
            gui.modalCanvasID, gui.focusCanvasID, gui.focusElementID);
        errors++;
    }

    if (gX_GUI_Modal_IsOpen()) gX_GUI_Modal_Close();
    if (gui.canvases.data && gui.canvases.meta[0].USED)
        gX_GUI_Canvas_Unload(&((gX_GUI_Canvas *)gui.canvases.data)[0]);
    gX_Heap_DeInit(&gui.canvases);
    gX_Heap_Zero(&gui.canvases);
    gui.focusCanvasID = -1;
    gui.focusElementID = -1;
    gui.modalCanvasID = -1;
    gui.modalPreviousFocusCanvasID = -1;
    gui.modalPreviousFocusElementID = -1;
    gui.modalDismissOnOutside = false;
    gui.focusFirstPending = false;
    gui.modalDepth = 0;
    gX_GUI_PointerCapture_Clear();
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI MODAL REMOVE tests: all passed");
    return errors;
}

//opencode: repeated markup builds must not alias callback payloads, and
//   explicit visibility must survive tree-to-canvas construction.
static gX_I32 gX_Tests_GUI_MarkupRegressions(gX_I0)
{
    gX_I32 errors = 0;
    gX_Markup markupA = {0};
    gX_Markup markupB = {0};
    gX_Markup visibleMarkup = {0};
    gX_GUI_Canvas canvasA = {0};
    gX_GUI_Canvas canvasB = {0};
    gX_GUI_Canvas visibleCanvas = {0};
    gX_I1 canvasALoaded = false;
    gX_I1 canvasBLoaded = false;
    gX_I1 visibleCanvasLoaded = false;

    if (!gX_Test_Markup_Init(&markupA, 1)
        || !gX_Test_Markup_Init(&markupB, 1)
        || !gX_Test_Markup_Init(&visibleMarkup, 3)) {
        errors++;
        goto markup_cleanup;
    }
    snprintf(markupA.script, sizeof(markupA.script), "%s", "script-a.as");
    snprintf(markupB.script, sizeof(markupB.script), "%s", "script-b.as");
    snprintf(((gX_MarkupElement *)markupA.elements.data)[0].type,
        sizeof(((gX_MarkupElement *)markupA.elements.data)[0].type), "%s", "button");
    snprintf(((gX_MarkupElement *)markupA.elements.data)[0].onclick,
        sizeof(((gX_MarkupElement *)markupA.elements.data)[0].onclick), "%s", "HandlerA()");
    snprintf(((gX_MarkupElement *)markupB.elements.data)[0].type,
        sizeof(((gX_MarkupElement *)markupB.elements.data)[0].type), "%s", "button");
    snprintf(((gX_MarkupElement *)markupB.elements.data)[0].onclick,
        sizeof(((gX_MarkupElement *)markupB.elements.data)[0].onclick), "%s", "HandlerB()");

    gX_MarkupElement *visibilityElements = visibleMarkup.elements.data;
    snprintf(visibilityElements[0].type, sizeof(visibilityElements[0].type), "%s", "rect");
    visibilityElements[0].visible = false;
    snprintf(visibilityElements[1].type, sizeof(visibilityElements[1].type), "%s", "rect");
    visibilityElements[1].visible = true;
    visibilityElements[2].visible = false;
    if (!gX_Test_MarkupHeap_Init(&visibilityElements[2].children,
        sizeof(gX_MarkupElement), 1)) {
        errors++;
        goto markup_cleanup;
    }
    gX_MarkupElement *hiddenChild = visibilityElements[2].children.data;
    snprintf(hiddenChild[0].type, sizeof(hiddenChild[0].type), "%s", "rect");
    hiddenChild[0].visible = false;

    canvasALoaded = gX_GUI_Canvas_Load(&canvasA) == 0;
    canvasBLoaded = gX_GUI_Canvas_Load(&canvasB) == 0;
    visibleCanvasLoaded = gX_GUI_Canvas_Load(&visibleCanvas) == 0;
    if (!canvasALoaded || !canvasBLoaded || !visibleCanvasLoaded) {
        errors++;
        goto markup_cleanup;
    }
    canvasA.canvasBox = (gX_Rectangle){0, 0, 800, 600};
    canvasB.canvasBox = (gX_Rectangle){0, 0, 800, 600};
    visibleCanvas.canvasBox = (gX_Rectangle){0, 0, 800, 600};

    gX_GUI_Markup_Build(&markupA, &canvasA);
    gX_GUI_Element *elementsA = canvasA.elements.data;
    gX_GUI_Element_Data *dataA = gX_GUI_Element_Data_Get(&elementsA[0], 0);
    gX_U8 callbackSnapshot[gX_GUI_ELEMENT_CALLBACK_CTX_MAX] = {0};
    if (dataA && dataA->usesCallbackContext)
        memcpy(callbackSnapshot, dataA->callbackCtx.bytes, sizeof(callbackSnapshot));

    gX_GUI_Markup_Build(&markupB, &canvasB);
    gX_GUI_Element *elementsB = canvasB.elements.data;
    gX_GUI_Element_Data *dataB = gX_GUI_Element_Data_Get(&elementsB[0], 0);
    if (!dataA || !dataB || !dataA->usesCallbackContext
        || !dataB->usesCallbackContext
        || !dataA->callbackReceivesOwnerData
        || !dataB->callbackReceivesOwnerData
        || strcmp(dataA->format, "script-a.as") != 0
        || strcmp(dataB->format, "script-b.as") != 0
        || strcmp((gX_I8*)dataA->callbackCtx.bytes, "HandlerA") != 0
        || strcmp((gX_I8*)dataB->callbackCtx.bytes, "HandlerB") != 0
        || memcmp(callbackSnapshot, dataA->callbackCtx.bytes,
            sizeof(callbackSnapshot)) != 0
        || dataA == dataB) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI MARKUP CALLBACK FAIL: later build changed an earlier handler");
        errors++;
    }

    gX_GUI_Markup_Build(&visibleMarkup, &visibleCanvas);
    gX_GUI_Element *visibleElements = visibleCanvas.elements.data;
    if (visibleCanvas.elements.amount < 4
        || visibleElements[0].visible || !visibleElements[1].visible
        || visibleElements[2].visible || visibleElements[3].visible) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI MARKUP VISIBLE FAIL: explicit visibility was not preserved");
        errors++;
    }

markup_cleanup:
    if (canvasALoaded) gX_GUI_Canvas_Unload(&canvasA);
    if (canvasBLoaded) gX_GUI_Canvas_Unload(&canvasB);
    if (visibleCanvasLoaded) gX_GUI_Canvas_Unload(&visibleCanvas);
    gX_GUI_Markup_Clear(&markupA);
    gX_GUI_Markup_Clear(&markupB);
    gX_GUI_Markup_Clear(&visibleMarkup);
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI MARKUP regressions tests: all passed");
    return errors;
}

//opencode: allocator tracker assertions make nested cleanup leaks observable.
static gX_U32 gX_Test_HeapTracker_Count(gX_I0)
{
    gX_U32 count = 0;
    for (gX_U32 i = 0; i < GX_HEAPINSTANCES_AMOUNT; i++)
        if (heaptracker.instances[i].used) count++;
    return count;
}

//opencode: check whether a specific allocation is still tracked as live.
static gX_I1 gX_Test_HeapTracker_Has(gX_I0 *address)
{
    for (gX_U32 i = 0; i < GX_HEAPINSTANCES_AMOUNT; i++) {
        if (heaptracker.instances[i].used
            && heaptracker.instances[i].address == (gX_I64)address) return true;
    }
    return false;
}

//opencode: cleanup must recursively release arbitrarily nested child heaps.
static gX_I32 gX_Tests_GUI_MarkupRecursiveCleanup(gX_I0)
{
    gX_I32 errors = 0;
    gX_U32 before = gX_Test_HeapTracker_Count();
    gX_Markup markup = {0};
    gX_I0 *deepData = NULL;
    gX_I0 *deepMeta = NULL;
    if (!gX_Test_Markup_Init(&markup, 1)) return 1;

    gX_MarkupElement *level0 = markup.elements.data;
    if (!gX_Test_MarkupHeap_Init(&level0[0].children,
        sizeof(gX_MarkupElement), 1)) errors++;
    if (errors == 0) {
        gX_MarkupElement *level1 = level0[0].children.data;
        if (!gX_Test_MarkupHeap_Init(&level1[0].children,
            sizeof(gX_MarkupElement), 1)) errors++;
    }
    if (errors == 0) {
        gX_MarkupElement *level1 = level0[0].children.data;
        gX_MarkupElement *level2 = level1[0].children.data;
        if (!gX_Test_MarkupHeap_Init(&level2[0].children,
            sizeof(gX_MarkupElement), 1)) errors++;
        else {
            deepData = level2[0].children.data;
            deepMeta = (gX_I0 *)level2[0].children.meta;
        }
    }

    gX_GUI_Markup_Clear(&markup);
    if (deepData && gX_Test_HeapTracker_Has(deepData)) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI MARKUP CLEAR FAIL: deeply nested element data remains allocated");
        errors++;
        gX_Free(deepData);
    }
    if (deepMeta && gX_Test_HeapTracker_Has(deepMeta)) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI MARKUP CLEAR FAIL: deeply nested metadata remains allocated");
        errors++;
        gX_Free(deepMeta);
    }
    if (gX_Test_HeapTracker_Count() != before) {
        gX_TraceLog(gX_LOG_INFO, "GUI MARKUP CLEAR FAIL: allocation count changed (%u -> %u)",
            before, gX_Test_HeapTracker_Count());
        errors++;
    }
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI MARKUP CLEAR tests: all passed");
    return errors;
}

//opencode: nested containers — children inherit the parent's visibility and
//   every callback keeps its own owning element's context, including across
//   a rebuild of the same markup into a fresh canvas.
static gX_I32 gX_Tests_GUI_MarkupOwnership(gX_I0)
{
    gX_I32 errors = 0;
    gX_Markup nested = {0};
    gX_GUI_Canvas canvasA = {0};
    gX_GUI_Canvas canvasB = {0};
    gX_I1 canvasALoaded = false;
    gX_I1 canvasBLoaded = false;

    if (!gX_Test_Markup_Init(&nested, 1)) return 1;
    snprintf(nested.script, sizeof(nested.script), "%s", "nested.as");
    //[ai: idea=GX-I302, reason="root metadata, container layout and container onclick survive markup build"]
    snprintf(nested.css, sizeof(nested.css), "%s", "nested-unloaded.css");

    gX_MarkupElement *root = nested.elements.data;
    snprintf(root[0].type, sizeof(root[0].type), "%s", "container");
    snprintf(root[0].display, sizeof(root[0].display), "%s", "flex-row");
    snprintf(root[0].justify, sizeof(root[0].justify), "%s", "center");
    snprintf(root[0].align, sizeof(root[0].align), "%s", "end");
    root[0].gap = 1.5f;
    root[0].padding[0] = 0.25f;
    root[0].padding[1] = 0.5f;
    root[0].padding[2] = 0.75f;
    root[0].padding[3] = 1.0f;
    root[0].wrap = 1;
    snprintf(root[0].onclick, sizeof(root[0].onclick), "%s", "RootHandler()");
    root[0].visible = false;
    if (!gX_Test_MarkupHeap_Init(&root[0].children,
        sizeof(gX_MarkupElement), 2)) {
        gX_GUI_Markup_Clear(&nested);
        return 1;
    }
    gX_MarkupElement *kids = root[0].children.data;
    snprintf(kids[0].type, sizeof(kids[0].type), "%s", "button");
    snprintf(kids[0].onclick, sizeof(kids[0].onclick), "%s", "HandlerChildA()");
    kids[0].visible = true;
    snprintf(kids[1].type, sizeof(kids[1].type), "%s", "button");
    snprintf(kids[1].onclick, sizeof(kids[1].onclick), "%s", "HandlerChildB()");
    kids[1].visible = true;

    canvasALoaded = gX_GUI_Canvas_Load(&canvasA) == 0;
    canvasBLoaded = gX_GUI_Canvas_Load(&canvasB) == 0;
    if (!canvasALoaded || !canvasBLoaded) {
        errors++;
        goto ownership_cleanup;
    }
    canvasA.canvasBox = (gX_Rectangle){0, 0, 800, 600};
    canvasB.canvasBox = (gX_Rectangle){0, 0, 800, 600};

    gX_GUI_Markup_Build(&nested, &canvasA);
    gX_GUI_Element *elements = canvasA.elements.data;
    if (canvasA.elements.amount != 3
        || elements[0].type != gX_GUI_ELEMENT_TYPE_CONTAINER
        || elements[1].type != gX_GUI_ELEMENT_TYPE_BUTTON
        || elements[2].type != gX_GUI_ELEMENT_TYPE_BUTTON
        || elements[0].visible || elements[1].visible || elements[2].visible) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI MARKUP OWNERSHIP FAIL: nested shape or inherited visibility");
        errors++;
    }
    //[ai: idea=GX-I302, reason="markup build preserves root paths, container layout and container callbacks"]
    if (strcmp((const char *)canvasA.markupCss, "nested-unloaded.css") != 0
        || strcmp((const char *)canvasA.markupScript, "nested.as") != 0
        || elements[0].layouts.amount != 1 || !elements[0].layouts.data) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI MARKUP OWNERSHIP FAIL: root metadata or container layout missing");
        errors++;
    } else {
        const gX_GUI_Element_Layout *rootLayout =
            (const gX_GUI_Element_Layout *)elements[0].layouts.data;
        if (rootLayout->display != gX_GUI_ELEMENT_LAYOUT_DISPLAY_FLEX_ROW
            || rootLayout->justify != gX_GUI_ELEMENT_LAYOUT_JUSTIFY_CENTER
            || rootLayout->align != gX_GUI_ELEMENT_LAYOUT_ALIGN_END
            || fabsf(rootLayout->gap - 1.5f) > 0.001f
            || fabsf(rootLayout->padding[0] - 0.25f) > 0.001f
            || fabsf(rootLayout->padding[1] - 0.5f) > 0.001f
            || fabsf(rootLayout->padding[2] - 0.75f) > 0.001f
            || fabsf(rootLayout->padding[3] - 1.0f) > 0.001f
            || !rootLayout->wrap) {
            gX_TraceLog(gX_LOG_INFO,
                "GUI MARKUP OWNERSHIP FAIL: container layout values lost");
            errors++;
        }
    }
    gX_I8 rootHandler[gX_GUI_ELEMENT_CALLBACK_CTX_MAX] = {0};
    gX_I8 rootScript[gX_GUI_ELEMENT_FORMAT_MAX] = {0};
    if (!gX_GUI_Markup_OnClickInfo(&elements[0], rootHandler, sizeof(rootHandler),
            rootScript, sizeof(rootScript))
        || strcmp((const char *)rootHandler, "RootHandler") != 0
        || strcmp((const char *)rootScript, "nested.as") != 0) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI MARKUP OWNERSHIP FAIL: container onclick not bound/recoverable");
        errors++;
    }

    gX_GUI_Element_Data *dataA = gX_GUI_Element_Data_Get(&elements[1], 0);
    gX_GUI_Element_Data *dataB = gX_GUI_Element_Data_Get(&elements[2], 0);
    if (!dataA || !dataB || !dataA->usesCallbackContext
        || !dataB->usesCallbackContext
        || !dataA->callbackReceivesOwnerData
        || !dataB->callbackReceivesOwnerData
        || strcmp(dataA->format, "nested.as") != 0
        || strcmp(dataB->format, "nested.as") != 0
        || strcmp((gX_I8 *)dataA->callbackCtx.bytes, "HandlerChildA") != 0
        || strcmp((gX_I8 *)dataB->callbackCtx.bytes, "HandlerChildB") != 0
        || memcmp(dataA->callbackCtx.bytes, dataB->callbackCtx.bytes,
            sizeof(dataA->callbackCtx.bytes)) == 0) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI MARKUP OWNERSHIP FAIL: child handlers not isolated");
        errors++;
    }

    gX_GUI_Markup_Build(&nested, &canvasB);
    gX_GUI_Element *elementsB = canvasB.elements.data;
    gX_GUI_Element_Data *dataAB = canvasB.elements.amount > 1
        ? gX_GUI_Element_Data_Get(&elementsB[1], 0) : NULL;
    gX_GUI_Element_Data *dataBB = canvasB.elements.amount > 2
        ? gX_GUI_Element_Data_Get(&elementsB[2], 0) : NULL;
    if (canvasB.elements.amount != 3 || !dataAB || !dataBB
        || strcmp((gX_I8 *)dataAB->callbackCtx.bytes, "HandlerChildA") != 0
        || strcmp((gX_I8 *)dataBB->callbackCtx.bytes, "HandlerChildB") != 0
        || (dataA && memcmp(dataAB->callbackCtx.bytes, dataA->callbackCtx.bytes,
            sizeof(dataAB->callbackCtx.bytes)) != 0)
        || (dataB && memcmp(dataBB->callbackCtx.bytes, dataB->callbackCtx.bytes,
            sizeof(dataBB->callbackCtx.bytes)) != 0)) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI MARKUP OWNERSHIP FAIL: rebuild changed a child handler");
        errors++;
    }

ownership_cleanup:
    if (canvasALoaded) gX_GUI_Canvas_Unload(&canvasA);
    if (canvasBLoaded) gX_GUI_Canvas_Unload(&canvasB);
    gX_GUI_Markup_Clear(&nested);
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI MARKUP OWNERSHIP tests: all passed");
    return errors;
}

//opencode: WM resize sync — same-size and cramped sizes are no-ops; a real
//   resize syncs maindata, re-fits the viewport aspect box and re-targets the
//   window-sized RTs (olds pooled); the cramped dock falls back to overlay.
static gX_I32 gX_Tests_GUI_WMResize(gX_I0)
{
    gX_I32 errors = 0;
    gX_U32 savedWindowWidth = maindata.windowWidth;
    gX_U32 savedWindowHeight = maindata.windowHeight;
    gX_U32 savedScreenWidth = maindata.screenWidth;
    gX_U32 savedScreenHeight = maindata.screenHeight;
    gX_Rectangle savedViewportBox = gui.viewportBox;
    gX_I1 savedDocked = gui.viewportDocked;
    gX_F32 savedInset = gui.viewportRightInset;
    gX_RenderTexture_Wrapper savedPing = gui.ping;
    gX_RenderTexture_Wrapper savedPong = gui.pong;
    gX_RenderTexture_Wrapper savedBackground = gui.composite.background;
    gX_I0 *savedPool = gX_Malloc(sizeof(gui.bufferPool));
    if (!savedPool) return 1;
    memcpy(savedPool, gui.bufferPool, sizeof(gui.bufferPool));
    memset(gui.bufferPool, 0, sizeof(gui.bufferPool));

    //opencode: the test-only path boots without a window, so pin a known
    //   render size for the aspect fit and the dock-width math.
    maindata.screenWidth = 1024;
    maindata.screenHeight = 768;

    gui.ping = (gX_RenderTexture_Wrapper){0};
    gui.pong = (gX_RenderTexture_Wrapper){0};
    gui.composite.background = (gX_RenderTexture_Wrapper){0};
    gui.ping.width = 800;
    gui.ping.height = 600;
    gui.ping.rt.id = 101;
    gui.ping.loadingState.loaded = true;
    gui.pong.width = 800;
    gui.pong.height = 600;
    gui.pong.rt.id = 102;
    gui.pong.loadingState.loaded = true;
    gui.composite.background.width = 800;
    gui.composite.background.height = 600;
    gui.composite.background.rt.id = 103;
    gui.composite.background.loadingState.loaded = true;
    maindata.windowWidth = 800;
    maindata.windowHeight = 600;
    gui.viewportDocked = 0;

    //opencode: duplicate and cramped live sizes are ignored.
    if (gX_GUI_WindowResize_Sync(800, 600)
        || gX_GUI_WindowResize_Sync(300, 200)
        || maindata.windowWidth != 800 || maindata.windowHeight != 600
        || gui.ping.loadingState.load) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI WM RESIZE FAIL: ignored sizes still synced");
        errors++;
    }

    //opencode: a real resize syncs the window state, re-fits the viewport
    //   with the screen aspect and re-targets the window-sized RTs.
    if (!gX_GUI_WindowResize_Sync(1280, 720)) {
        gX_TraceLog(gX_LOG_INFO, "GUI WM RESIZE FAIL: live size not applied");
        errors++;
    }
    if (maindata.windowWidth != 1280 || maindata.windowHeight != 720) {
        gX_TraceLog(gX_LOG_INFO, "GUI WM RESIZE FAIL: maindata not synced");
        errors++;
    }
    gX_F32 screenAspect = (gX_F32)maindata.screenWidth
        / (gX_F32)maindata.screenHeight;
    gX_F32 windowAspect = 1280.0f / 720.0f;
    gX_Rectangle expected;
    if (windowAspect > screenAspect + 0.001f) {
        gX_F32 viewportWidth = 720.0f * screenAspect;
        expected = (gX_Rectangle){(1280.0f - viewportWidth) * 0.5f, 0.0f,
            viewportWidth, 720.0f};
    } else if (screenAspect > windowAspect + 0.001f) {
        gX_F32 viewportHeight = 1280.0f / screenAspect;
        expected = (gX_Rectangle){0.0f, (720.0f - viewportHeight) * 0.5f,
            1280.0f, viewportHeight};
    } else {
        expected = (gX_Rectangle){0.0f, 0.0f, 1280.0f, 720.0f};
    }
    if (fabsf(gui.viewportBox.x - expected.x) > 0.5f
        || fabsf(gui.viewportBox.y - expected.y) > 0.5f
        || fabsf(gui.viewportBox.width - expected.width) > 0.5f
        || fabsf(gui.viewportBox.height - expected.height) > 0.5f) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI WM RESIZE FAIL: viewport box not re-fit (%.1fx%.1f at %.1f,%.1f)",
            gui.viewportBox.width, gui.viewportBox.height,
            gui.viewportBox.x, gui.viewportBox.y);
        errors++;
    }
    //ai: window->game is the ray/pick contract — pin an off-centre point and
    //   the inverse round-trip inside the aspect-fit viewport.
    gX_F32v2 gamePoint = gX_GUI_ScreenToGame(
        expected.x + expected.width * 0.25f,
        expected.y + expected.height * 0.75f);
    gX_F32 gameX = (gX_F32)maindata.screenWidth * 0.25f;
    gX_F32 gameY = (gX_F32)maindata.screenHeight * 0.75f;
    gX_Rectangle roundTrip = gX_GUI_GameToScreen(
        (gX_Rectangle){gamePoint.x, gamePoint.y, 0.0f, 0.0f});
    if (fabsf(gamePoint.x - gameX) > 0.5f
        || fabsf(gamePoint.y - gameY) > 0.5f
        || fabsf(roundTrip.x - (expected.x + expected.width * 0.25f)) > 0.5f
        || fabsf(roundTrip.y - (expected.y + expected.height * 0.75f)) > 0.5f) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI WM RESIZE FAIL: window/game map off (%.1f,%.1f -> %.1f,%.1f)",
            expected.x + expected.width * 0.25f,
            expected.y + expected.height * 0.75f, gamePoint.x, gamePoint.y);
        errors++;
    }
    if (gui.ping.width != 1280 || gui.ping.height != 720
        || gui.pong.width != 1280 || gui.pong.height != 720
        || gui.composite.background.width != 1280
        || gui.composite.background.height != 720
        || !gui.ping.loadingState.load || gui.ping.loadingState.loaded
        || !gui.pong.loadingState.load || gui.pong.loadingState.loaded
        || !gui.composite.background.loadingState.load
        || gui.composite.background.loadingState.loaded) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI WM RESIZE FAIL: RTs not re-targeted at the new size");
        errors++;
    }
    if (!gui.bufferPool[0].used || !gui.bufferPool[1].used
        || !gui.bufferPool[2].used
        || gui.bufferPool[0].width != 800 || gui.bufferPool[0].height != 600
        || gui.bufferPool[1].width != 800 || gui.bufferPool[1].height != 600
        || gui.bufferPool[2].width != 800 || gui.bufferPool[2].height != 600) {
        gX_TraceLog(gX_LOG_INFO, "GUI WM RESIZE FAIL: old targets not pooled");
        errors++;
    }

    //opencode: a duplicate call does not churn the RT state again.
    gX_U32 pooledBefore = 0;
    for (gX_U32 i = 0; i < GX_GUI_BUFFER_POOL_MAX; i++)
        if (gui.bufferPool[i].used) pooledBefore++;
    if (gX_GUI_WindowResize_Sync(1280, 720)) {
        gX_TraceLog(gX_LOG_INFO, "GUI WM RESIZE FAIL: duplicate call resynced");
        errors++;
    }
    gX_U32 pooledAfter = 0;
    for (gX_U32 i = 0; i < GX_GUI_BUFFER_POOL_MAX; i++)
        if (gui.bufferPool[i].used) pooledAfter++;
    if (pooledBefore != pooledAfter) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI WM RESIZE FAIL: duplicate call churned the pool (%u -> %u)",
            pooledBefore, pooledAfter);
        errors++;
    }

    //opencode: a docked window too cramped for the minimum viewport width
    //   falls back to overlay; a wide one stays docked.
    gui.viewportDocked = 1;
    gui.viewportRightInset = 0.0f;
    maindata.windowWidth = (gX_U32)(maindata.screenWidth / 2);
    maindata.windowHeight = maindata.screenHeight;
    if (!gX_GUI_Dock_Cramped_Check()) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI WM RESIZE FAIL: cramped dock stayed docked");
        errors++;
    }
    if (gui.viewportDocked) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI WM RESIZE FAIL: cramped fallback did not flip the flag");
        errors++;
    }
    gui.viewportDocked = 1;
    maindata.windowWidth = maindata.screenWidth * 3;
    if (gX_GUI_Dock_Cramped_Check() || !gui.viewportDocked) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI WM RESIZE FAIL: wide window left the dock");
        errors++;
    }

    maindata.windowWidth = savedWindowWidth;
    maindata.windowHeight = savedWindowHeight;
    maindata.screenWidth = savedScreenWidth;
    maindata.screenHeight = savedScreenHeight;
    gui.viewportBox = savedViewportBox;
    gui.viewportDocked = savedDocked;
    gui.viewportRightInset = savedInset;
    gui.ping = savedPing;
    gui.pong = savedPong;
    gui.composite.background = savedBackground;
    memcpy(gui.bufferPool, savedPool, sizeof(gui.bufferPool));
    gX_Free(savedPool);
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI WM RESIZE tests: all passed");
    return errors;
}

//[ai: idea=GX-I347, reason="top-down GUI viewport boxes convert to bottom-left GL pixels for asymmetric top insets"]
static gX_I32 gX_Tests_GUI_ViewportOrigin(gX_I0)
{
    gX_I32 errors = 0;
    gX_U32 savedWindowWidth = maindata.windowWidth;
    gX_U32 savedWindowHeight = maindata.windowHeight;
    gX_U32 savedScreenWidth = maindata.screenWidth;
    gX_U32 savedScreenHeight = maindata.screenHeight;
    gX_Rectangle savedViewportBox = gui.viewportBox;
    gX_I1 savedDocked = gui.viewportDocked;
    gX_F32 savedLeftInset = gui.viewportLeftInset;
    gX_F32 savedRightInset = gui.viewportRightInset;
    gX_F32 savedTopInset = gui.viewportTopInset;
    gX_I32 glX = 0, glY = 0, glW = 0, glH = 0;

    gX_Drawing_Viewport_GLRect(
        (gX_Rectangle){0.0f, 0.0f, 1024.0f, 768.0f}, 768,
        &glX, &glY, &glW, &glH);
    if (glX != 0 || glY != 0 || glW != 1024 || glH != 768) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI VIEWPORT ORIGIN FAIL: identity rect %d,%d %dx%d",
            glX, glY, glW, glH);
        errors++;
    }
    gX_Drawing_Viewport_GLRect(
        (gX_Rectangle){0.0f, 100.0f, 800.0f, 600.0f}, 800,
        &glX, &glY, &glW, &glH);
    if (glY != 100 || 800 - glY - glH != 100) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI VIEWPORT ORIGIN FAIL: symmetric letterbox glY=%d raster=%d",
            glY, 800 - glY - glH);
        errors++;
    }
    gX_Drawing_Viewport_GLRect(
        (gX_Rectangle){223.8f, 80.0f, 917.3f, 688.0f}, 768,
        &glX, &glY, &glW, &glH);
    if (glX != 223 || glY != 0 || glW != 917 || glH != 688
        || fabsf((gX_F32)(768 - glY - glH) - 80.0f) > 1.0f) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI VIEWPORT ORIGIN FAIL: top inset rect %d,%d %dx%d",
            glX, glY, glW, glH);
        errors++;
    }
    gX_Drawing_Viewport_GLRect(
        (gX_Rectangle){320.0f, 137.5f, 940.0f, 705.0f}, 900,
        &glX, &glY, &glW, &glH);
    if (glY != 58 || fabsf((gX_F32)(900 - glY - glH) - 137.5f) > 1.0f) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI VIEWPORT ORIGIN FAIL: docked inset glY=%d raster=%d",
            glY, 900 - glY - glH);
        errors++;
    }
    gX_Drawing_Viewport_GLRect(
        (gX_Rectangle){13.7f, 44.6f, 965.4f, 723.3f}, 768,
        &glX, &glY, &glW, &glH);
    if (glX != 13 || glW != 965 || glH != 723
        || fabsf((gX_F32)(768 - glY - glH) - 44.6f) > 1.0f) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI VIEWPORT ORIGIN FAIL: fractional rect %d,%d %dx%d",
            glX, glY, glW, glH);
        errors++;
    }
    gX_Drawing_Viewport_GLRect(
        (gX_Rectangle){320.0f, 383.625f, 1.0f, 0.75f}, 768,
        &glX, &glY, &glW, &glH);
    if (glX != 320 || glY != 384 || glW != 1 || glH != 1) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI VIEWPORT ORIGIN FAIL: subpixel rect %d,%d %dx%d",
            glX, glY, glW, glH);
        errors++;
    }
    gX_Drawing_Viewport_GLRect(
        (gX_Rectangle){200.0f, 44.0f, 965.0f, 724.0f}, 768,
        &glX, &glY, &glW, &glH);
    gX_I32 glY768 = glY;
    gX_Drawing_Viewport_GLRect(
        (gX_Rectangle){200.0f, 44.0f, 965.0f, 724.0f}, 800,
        &glX, &glY, &glW, &glH);
    if (glY768 != 0 || glY != 32 || 800 - glY - glH != 44) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI VIEWPORT ORIGIN FAIL: resize conversion %d -> %d",
            glY768, glY);
        errors++;
    }

    maindata.screenWidth = 1024;
    maindata.screenHeight = 768;
    maindata.windowWidth = 1365;
    maindata.windowHeight = 768;
    gui.viewportDocked = 0;
    gui.viewportLeftInset = 0.0f;
    gui.viewportRightInset = 0.0f;
    gui.viewportTopInset = 80.0f;
    gX_GUI_Viewport_Refresh();
    if (fabsf(gui.viewportBox.y - 80.0f) > 0.5f
        || fabsf(gui.viewportBox.height - 688.0f) > 0.5f) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI VIEWPORT ORIGIN FAIL: inset layout box y=%.1f h=%.1f",
            gui.viewportBox.y, gui.viewportBox.height);
        errors++;
    }
    gX_Drawing_Viewport_GLRect(gui.viewportBox, 768, &glX, &glY, &glW, &glH);
    if (fabsf((gX_F32)(768 - glY - glH) - gui.viewportBox.y) > 1.0f) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI VIEWPORT ORIGIN FAIL: inset layout raster=%d box=%.1f",
            768 - glY - glH, gui.viewportBox.y);
        errors++;
    }
    gX_F32v2 gamePoint = gX_GUI_ScreenToGame(
        gui.viewportBox.x + gui.viewportBox.width * 0.25f,
        gui.viewportBox.y + gui.viewportBox.height * 0.75f);
    gX_Rectangle roundTrip = gX_GUI_GameToScreen(
        (gX_Rectangle){gamePoint.x, gamePoint.y, 0.0f, 0.0f});
    if (fabsf(gamePoint.x - 256.0f) > 0.5f
        || fabsf(gamePoint.y - 576.0f) > 0.5f
        || fabsf(roundTrip.x - (gui.viewportBox.x
            + gui.viewportBox.width * 0.25f)) > 0.5f
        || fabsf(roundTrip.y - (gui.viewportBox.y
            + gui.viewportBox.height * 0.75f)) > 0.5f) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI VIEWPORT ORIGIN FAIL: top-inset pointer roundtrip");
        errors++;
    }

    gui.viewportDocked = 1;
    maindata.windowWidth = 1600;
    maindata.windowHeight = 900;
    gui.viewportRightInset = 340.0f;
    gui.viewportTopInset = 80.0f;
    gX_GUI_Viewport_Refresh();
    if (fabsf(gui.viewportBox.x - 320.0f) > 0.5f
        || fabsf(gui.viewportBox.y - 137.5f) > 0.5f
        || fabsf(gui.viewportBox.width - 940.0f) > 0.5f
        || fabsf(gui.viewportBox.height - 705.0f) > 0.5f) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI VIEWPORT ORIGIN FAIL: docked inset box %.1f,%.1f %.1fx%.1f",
            gui.viewportBox.x, gui.viewportBox.y,
            gui.viewportBox.width, gui.viewportBox.height);
        errors++;
    }
    gX_Drawing_Viewport_GLRect(gui.viewportBox, 900, &glX, &glY, &glW, &glH);
    if (fabsf((gX_F32)(900 - glY - glH) - gui.viewportBox.y) > 1.0f) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI VIEWPORT ORIGIN FAIL: docked raster=%d box=%.1f",
            900 - glY - glH, gui.viewportBox.y);
        errors++;
    }

    gui.viewportDocked = 1;
    maindata.windowWidth = 1600;
    maindata.windowHeight = 500;
    gui.viewportRightInset = 0.0f;
    gui.viewportTopInset = 80.0f;
    gX_GUI_Viewport_Refresh();
    gX_Drawing_Viewport_GLRect(gui.viewportBox, 500, &glX, &glY, &glW, &glH);
    if (gui.viewportBox.y < 0.0f
        || gui.viewportBox.y + gui.viewportBox.height > 500.5f
        || glY < 0 || glH <= 0
        || fabsf((gX_F32)(500 - glY - glH) - gui.viewportBox.y) > 1.0f) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI VIEWPORT ORIGIN FAIL: short dock box out of bounds "
            "y=%.1f h=%.1f gl=%d/%d",
            gui.viewportBox.y, gui.viewportBox.height, glY, glH);
        errors++;
    }
    if (!gX_GUI_Dock_Cramped_Check() || gui.viewportDocked) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI VIEWPORT ORIGIN FAIL: short dock did not fall back");
        errors++;
    }
    gX_Drawing_Viewport_GLRect(gui.viewportBox, 500, &glX, &glY, &glW, &glH);
    if (glY < 0 || fabsf((gX_F32)(500 - glY - glH) - gui.viewportBox.y) > 1.0f) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI VIEWPORT ORIGIN FAIL: overlay fallback raster=%d box=%.1f",
            500 - glY - glH, gui.viewportBox.y);
        errors++;
    }

    gui.viewportDocked = 1;
    maindata.windowWidth = 600;
    maindata.windowHeight = 768;
    gui.viewportRightInset = 340.0f;
    gui.viewportTopInset = 0.0f;
    gX_GUI_Viewport_Refresh();
    gX_Drawing_Viewport_GLRect(gui.viewportBox, 768, &glX, &glY, &glW, &glH);
    if (glY < 0 || glW <= 0 || glH <= 0
        || gui.viewportBox.y + gui.viewportBox.height > 768.5f) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI VIEWPORT ORIGIN FAIL: width-starved dock %d,%d %dx%d",
            glX, glY, glW, glH);
        errors++;
    }
    if (!gX_GUI_Dock_Cramped_Check() || gui.viewportDocked) {
        gX_TraceLog(gX_LOG_INFO,
            "GUI VIEWPORT ORIGIN FAIL: width-starved dock did not fall back");
        errors++;
    }

    maindata.windowWidth = savedWindowWidth;
    maindata.windowHeight = savedWindowHeight;
    maindata.screenWidth = savedScreenWidth;
    maindata.screenHeight = savedScreenHeight;
    gui.viewportBox = savedViewportBox;
    gui.viewportDocked = savedDocked;
    gui.viewportLeftInset = savedLeftInset;
    gui.viewportRightInset = savedRightInset;
    gui.viewportTopInset = savedTopInset;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI VIEWPORT ORIGIN tests: all passed");
    return errors;
}

//ai: pointer-unit contract — world-to-screen projects in render-target px,
//   while rays and picks consume logical game px. Project an off-centre point
//   at 0.5 render scale, map through the same RT->game transform, and require
//   the ray to pass through it.
static gX_I32 gX_Tests_CameraPointerContract(gX_I0)
{
    gX_I32 errors = 0;
    gX_U16 savedScreenWidth = maindata.screenWidth;
    gX_U16 savedScreenHeight = maindata.screenHeight;
    gX_U16 savedRenderWidth = maindata.renderWidth;
    gX_U16 savedRenderHeight = maindata.renderHeight;
    maindata.screenWidth = 1024;
    maindata.screenHeight = 768;
    maindata.renderWidth = 512;
    maindata.renderHeight = 384;

    gX_Camera3D cam = {0};
    cam.position = (gX_F32v3){0.0f, 0.0f, 6.0f};
    cam.target = (gX_F32v3){0.0f, 0.0f, 0.0f};
    cam.up = (gX_F32v3){0.0f, 1.0f, 0.0f};
    cam.fovy = 60.0f;
    cam.projection = gX_CAMERA_PERSPECTIVE;
    gX_F32v3 world = {1.0f, 2.0f, 0.0f};
    gX_F32v2 rt = gX_Camera_GetWorldToScreen(world, cam);
    gX_F32v2 game = {
        rt.x / (gX_F32)maindata.renderWidth * (gX_F32)maindata.screenWidth,
        rt.y / (gX_F32)maindata.renderHeight * (gX_F32)maindata.screenHeight};
    gX_Ray ray = gX_Mouse_GetRay(game, cam);
    if (fabsf(ray.direction.z) <= 0.0001f) {
        gX_TraceLog(gX_LOG_INFO,
            "CAMERA POINTER FAIL: ray is parallel to the Z=0 plane");
        errors++;
    } else {
        gX_F32 distance = -ray.position.z / ray.direction.z;
        gX_F32v3 hit = {
            ray.position.x + ray.direction.x * distance,
            ray.position.y + ray.direction.y * distance,
            ray.position.z + ray.direction.z * distance};
        if (distance <= 0.0f
            || fabsf(hit.x - world.x) > 0.02f
            || fabsf(hit.y - world.y) > 0.02f
            || fabsf(hit.z - world.z) > 0.02f) {
            gX_TraceLog(gX_LOG_INFO,
                "CAMERA POINTER FAIL: RT (%.1f,%.1f) game (%.1f,%.1f) hit "
                "(%.3f,%.3f,%.3f), expected (%.3f,%.3f,%.3f)",
                rt.x, rt.y, game.x, game.y, hit.x, hit.y, hit.z,
                world.x, world.y, world.z);
            errors++;
        }
    }

    maindata.screenWidth = savedScreenWidth;
    maindata.screenHeight = savedScreenHeight;
    maindata.renderWidth = savedRenderWidth;
    maindata.renderHeight = savedRenderHeight;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "CAMERA POINTER tests: all passed");
    return errors;
}

//ai: polisher — register/find/report/reset/env semantics, headless.
static gX_I32 gX_Tests_Polisher(gX_I0)
{
    gX_I32 errors = 0;
    gX_F32 fval = 1.0f;
    gX_I32 ival = 2;
    gX_Polisher_RegisterFloat("TEST_FLOAT_DEFVAL", "Test", &fval, 0.0f,
        10.0f, 0.1f);
    gX_Polisher_RegisterInt("TEST_INT_DEFVAL", "Test", &ival, 0, 100, 1);
    gX_U32 count = polisher.count;
    // idempotent re-registration keeps one entry per name
    gX_Polisher_RegisterFloat("TEST_FLOAT_DEFVAL", "Test", &fval, 0.0f,
        10.0f, 0.1f);
    if (polisher.count != count || count < 2) {
        gX_TraceLog(gX_LOG_ERROR, "POLISHER TEST FAIL: registration count");
        errors++;
    }
    gX_Polisher_Entry *entry = gX_Polisher_Find("TEST_FLOAT_DEFVAL");
    if (!entry || entry->f32Original != 1.0f || entry->type
            != GX_POLISHER_TYPE_F32) {
        gX_TraceLog(gX_LOG_ERROR, "POLISHER TEST FAIL: find/original");
        errors++;
    }
    if (gX_Polisher_Find("NO_SUCH_DEFVAL") != NULL) {
        gX_TraceLog(gX_LOG_ERROR, "POLISHER TEST FAIL: unknown find");
        errors++;
    }
    // modify -> report -> reset
    fval = 3.5f;
    if (entry) entry->modified = 1;
    gX_I8 report[512];
    gX_Polisher_GenerateReport(report, sizeof(report));
    if (!strstr((const char *)report, "TEST_FLOAT_DEFVAL")
        || !strstr((const char *)report, "3.5")) {
        gX_TraceLog(gX_LOG_ERROR, "POLISHER TEST FAIL: report");
        errors++;
    }
    gX_Polisher_ResetAll();
    if (fval != 1.0f || ival != 2) {
        gX_TraceLog(gX_LOG_ERROR, "POLISHER TEST FAIL: reset");
        errors++;
    }
    // env parsing applies known names and ignores unknown ones (restore the
    //   previous value — a harness may have set GX_POLISHER for its own run)
    const gX_I8 *previousEnv = (const gX_I8 *)getenv("GX_POLISHER");
    gX_I8 savedEnv[256] = {0};
    if (previousEnv)
        snprintf((char *)savedEnv, sizeof(savedEnv), "%s",
            (const char *)previousEnv);
    setenv("GX_POLISHER", "TEST_INT_DEFVAL=7,NO_SUCH_DEFVAL=1", 1);
    gX_U32 countBefore = polisher.count;
    gX_Polisher_ApplyEnv();
    if (savedEnv[0]) setenv("GX_POLISHER", (const char *)savedEnv, 1);
    else unsetenv("GX_POLISHER");
    if (ival != 7 || polisher.count != countBefore) {
        gX_TraceLog(gX_LOG_ERROR, "POLISHER TEST FAIL: env apply");
        errors++;
    }
    if (gX_Polisher_Find("TEST_INT_DEFVAL")
        && gX_Polisher_Find("TEST_INT_DEFVAL")->modified != 1) {
        gX_TraceLog(gX_LOG_ERROR, "POLISHER TEST FAIL: env modified flag");
        errors++;
    }
    // restore the test entries for later suites
    gX_Polisher_ResetAll();
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "POLISHER_TESTS: all passed");
    return errors;
}

//[ai: idea=GX-I301, reason="assert branch-specific tier reasons and missing requirements"]
static gX_I32 gX_Tests_Hardware(gX_I0)
{
    gX_I32 errors = 0;
    gX_I8 reason[192];
    gX_RHI_Caps caps;

    if (gX_Hardware_Tier_Classify(NULL, reason, sizeof(reason))
            != gX_HW_TIER_BELOW_MINIMUM
        || strstr((const char *)reason, "no RHI capability data") == NULL) {
        gX_TraceLog(gX_LOG_ERROR, "HW TEST FAIL: null caps reason");
        errors++;
    }
    // below minimum: no GLSL 3.30 (reason names shader only when FBO exists)
    caps = (gX_RHI_Caps){0};
    caps.glMajor = 2; caps.glMinor = 1; caps.shaderModel = 120; caps.hasFBO = 1;
    if (gX_Hardware_Tier_Classify(&caps, reason, sizeof(reason))
            != gX_HW_TIER_BELOW_MINIMUM
        || strstr((const char *)reason, "GLSL 330") == NULL
        || strstr((const char *)reason, "found 120") == NULL
        || strstr((const char *)reason, "framebuffer") != NULL) {
        gX_TraceLog(gX_LOG_ERROR, "HW TEST FAIL: GLSL 120 not below minimum or reason wrong");
        errors++;
    }
    // below minimum: no framebuffer objects (reason names FBO only when shader fits)
    caps = (gX_RHI_Caps){0};
    caps.glMajor = 3; caps.glMinor = 3; caps.shaderModel = 330; caps.hasFBO = 0;
    if (gX_Hardware_Tier_Classify(&caps, reason, sizeof(reason))
            != gX_HW_TIER_BELOW_MINIMUM
        || strstr((const char *)reason, "framebuffer objects") == NULL
        || strstr((const char *)reason, "GLSL") != NULL) {
        gX_TraceLog(gX_LOG_ERROR, "HW TEST FAIL: no-FBO caps not below minimum or reason wrong");
        errors++;
    }
    // minimum: desktop GL 3.3
    caps = (gX_RHI_Caps){0};
    caps.glMajor = 3; caps.glMinor = 3; caps.shaderModel = 330; caps.hasFBO = 1;
    if (gX_Hardware_Tier_Classify(&caps, reason, sizeof(reason))
            != gX_HW_TIER_MINIMUM
        || strstr((const char *)reason, "compute+SSBO tier unavailable") == NULL) {
        gX_TraceLog(gX_LOG_ERROR, "HW TEST FAIL: GL 3.3 not minimum or reason wrong");
        errors++;
    }
    // standard: compute + SSBO without the bindless/cube-map set
    caps = (gX_RHI_Caps){0};
    caps.glMajor = 4; caps.glMinor = 3; caps.shaderModel = 430;
    caps.hasFBO = 1; caps.hasCompute = 1; caps.hasSSBO = 1;
    if (gX_Hardware_Tier_Classify(&caps, reason, sizeof(reason))
            != gX_HW_TIER_STANDARD
        || strstr((const char *)reason, "compute + SSBO available") == NULL
        || strstr((const char *)reason, "raster path") != NULL) {
        gX_TraceLog(gX_LOG_ERROR, "HW TEST FAIL: GL 4.3 compute not standard or reason wrong");
        errors++;
    }
    // standard: GL 4.2 raster path without compute+SSBO names its own branch
    caps = (gX_RHI_Caps){0};
    caps.glMajor = 4; caps.glMinor = 2; caps.shaderModel = 420;
    caps.hasFBO = 1; caps.hasBindless = 1; caps.hasImmutableStorage = 1;
    if (gX_Hardware_Tier_Classify(&caps, reason, sizeof(reason))
            != gX_HW_TIER_STANDARD
        || strstr((const char *)reason, "GL 4.2+ raster path") == NULL
        || strstr((const char *)reason, "compute + SSBO available") != NULL) {
        gX_TraceLog(gX_LOG_ERROR, "HW TEST FAIL: GL 4.2 bindless not standard or reason wrong");
        errors++;
    }
    // recommended: the full desktop feature set (capability-driven — the
    //   default desktop core context advertises 3.3 while extensions carry
    //   the probed feature flags)
    caps = (gX_RHI_Caps){0};
    caps.glMajor = 3; caps.glMinor = 3; caps.shaderModel = 330;
    caps.hasFBO = 1; caps.hasCompute = 1; caps.hasSSBO = 1;
    caps.hasBindless = 1; caps.hasCubeMapArray = 1; caps.hasTessellation = 1;
    if (gX_Hardware_Tier_Classify(&caps, reason, sizeof(reason))
            != gX_HW_TIER_RECOMMENDED
        || strstr((const char *)reason, "full feature set") == NULL) {
        gX_TraceLog(gX_LOG_ERROR, "HW TEST FAIL: full feature caps not recommended");
        errors++;
    }
    // recommended requires the whole set: missing tessellation stays standard
    caps.hasTessellation = 0;
    if (gX_Hardware_Tier_Classify(&caps, reason, sizeof(reason))
            != gX_HW_TIER_STANDARD) {
        gX_TraceLog(gX_LOG_ERROR, "HW TEST FAIL: partial feature set not standard");
        errors++;
    }
    // ES: 3.1 compute+SSBO is standard, 3.0 is minimum, 2.0 is below
    caps = (gX_RHI_Caps){0};
    caps.isGLES = 1; caps.glMajor = 3; caps.glMinor = 1; caps.shaderModel = 310;
    caps.hasFBO = 1; caps.hasCompute = 1; caps.hasSSBO = 1;
    if (gX_Hardware_Tier_Classify(&caps, reason, sizeof(reason))
            != gX_HW_TIER_STANDARD) {
        gX_TraceLog(gX_LOG_ERROR, "HW TEST FAIL: ES 3.1 compute not standard");
        errors++;
    }
    caps.hasCompute = 0; caps.hasSSBO = 0;
    if (gX_Hardware_Tier_Classify(&caps, reason, sizeof(reason))
            != gX_HW_TIER_MINIMUM) {
        gX_TraceLog(gX_LOG_ERROR, "HW TEST FAIL: ES 3.0 not minimum");
        errors++;
    }
    caps.shaderModel = 100;
    if (gX_Hardware_Tier_Classify(&caps, reason, sizeof(reason))
            != gX_HW_TIER_BELOW_MINIMUM
        || strstr((const char *)reason, "GLSL ES 300") == NULL
        || strstr((const char *)reason, "found 100") == NULL) {
        gX_TraceLog(gX_LOG_ERROR, "HW TEST FAIL: ES 2.0 not below minimum or reason wrong");
        errors++;
    }
    // tier strings stay stable (the gate greps them)
    if (strcmp(gX_Hardware_Tier_String(gX_HW_TIER_BELOW_MINIMUM),
            "below-minimum") != 0
        || strcmp(gX_Hardware_Tier_String(gX_HW_TIER_MINIMUM), "minimum") != 0
        || strcmp(gX_Hardware_Tier_String(gX_HW_TIER_STANDARD), "standard") != 0
        || strcmp(gX_Hardware_Tier_String(gX_HW_TIER_RECOMMENDED),
            "recommended") != 0) {
        gX_TraceLog(gX_LOG_ERROR, "HW TEST FAIL: tier strings changed");
        errors++;
    }
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "HW TESTS: all passed");
    return errors;
}

//ai: per-draw skin upload clamp — >128-bone skeletons must never upload past
//    the shader's boneMatrices[gX_SKIN_MAX_BONES] array.
static gX_I32 gX_Tests_SkinUploadClamp(gX_I0)
{
    gX_I32 errors = 0;
    const gX_I32 cases[][2] = {
        {0, 0}, {-1, 0}, {1, 1},
        {gX_SKIN_MAX_BONES - 1, gX_SKIN_MAX_BONES - 1},
        {gX_SKIN_MAX_BONES, gX_SKIN_MAX_BONES},
        {gX_SKIN_MAX_BONES + 1, gX_SKIN_MAX_BONES},
        {256, gX_SKIN_MAX_BONES},
    };
    for (gX_U32 i = 0; i < sizeof(cases) / sizeof(cases[0]); i++)
    {
        if (gX_Skin_UploadBoneCount(cases[i][0]) != cases[i][1])
        {
            gX_TraceLog(gX_LOG_ERROR,
                "SKIN TEST FAIL: clamp(%d) != %d", cases[i][0], cases[i][1]);
            errors++;
        }
    }
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "SKIN TESTS: upload clamp passed");
    return errors;
}

//ai: devcube 60 Hz phase — low render rates must not change the wall-clock
//    phase (20 fps = 3 ticks/frame, 30 fps = 2, 60 fps = 1).
static gX_I32 gX_Tests_DevCubePhase(gX_I0)
{
    gX_I32 errors = 0;
    const gX_I32 rates[3] = {20, 30, 60};
    for (gX_U32 r = 0; r < 3; r++)
    {
        gX_I32 fps = rates[r];
        gX_I64 previousTicks = 0;
        for (gX_I32 i = 0; i <= fps * 5; i++)
        {
            gX_F64 seconds = (gX_F64)i / (gX_F64)fps;
            gX_I64 elapsedNs = (gX_I64)(seconds * 1000000000.0 + 0.5);
            gX_I64 expected = (gX_I64)(seconds * 60.0 + 0.5);
            gX_I64 ticks = gX_DevCube_PhaseTicks(elapsedNs);
            if (ticks != expected || ticks < previousTicks)
            {
                gX_TraceLog(gX_LOG_ERROR,
                    "DEVCUBE TEST FAIL: %d fps frame %d ticks=%d expected=%d",
                    fps, i, (gX_I32)ticks, (gX_I32)expected);
                errors++;
                break;
            }
            previousTicks = ticks;
        }
        gX_I64 frameNs = (gX_I64)(1000000000.0 / (gX_F64)fps + 0.5);
        gX_I64 step = gX_DevCube_PhaseTicks(frameNs);
        gX_I64 expectedStep = 60 / fps;
        if (step != expectedStep)
        {
            gX_TraceLog(gX_LOG_ERROR,
                "DEVCUBE TEST FAIL: %d fps step=%d expected=%d",
                fps, (gX_I32)step, (gX_I32)expectedStep);
            errors++;
        }
    }
    if (gX_DevCube_PhaseTicks(1000000000LL) != 60
        || gX_DevCube_PhaseTicks(5000000000LL) != 300
        || gX_DevCube_PhaseTicks(-1) != 0
        || gX_DevCube_PhaseSeconds(1000000000LL) != 1.0)
        errors++;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "DEVCUBE TESTS: 60Hz phase passed");
    return errors;
}

//ai: the settings metadata must cover the persisted scalar surface and stay
//   inside valid levels/ranges before the expert list trusts it.
static gX_I32 gX_Tests_SettingsUI(void) {
    gX_I32 errors = 0;
    gX_U32 count = gX_Settings_FieldCount();
    if (count < 20) {
        gX_TraceLog(gX_LOG_ERROR, "SETTINGS_UI_TEST FAIL: manifest too small");
        errors++;
    }
    for (gX_U32 i = 0; i < count; i++) {
        const gX_Settings_FieldInfo *field = gX_Settings_FieldAt(i);
        if (!field || !field->key || !field->label) {
            gX_TraceLog(gX_LOG_ERROR, "SETTINGS_UI_TEST FAIL: null row %u", i);
            errors++;
            continue;
        }
        if (field->offset >= sizeof(gX_Settings)
            || field->level < GX_SETTINGS_UI_BASIC
            || field->level >= GX_SETTINGS_UI_LEVEL_COUNT
            || field->minimum > field->maximum
            || field->recommended < field->minimum
            || field->recommended > field->maximum) {
            gX_TraceLog(gX_LOG_ERROR, "SETTINGS_UI_TEST FAIL: bad row %s",
                field->key);
            errors++;
        }
    }
    if (strcmp((const char *)gX_Settings_UILevelName(GX_SETTINGS_UI_BASIC), "Basic") != 0
        || strcmp((const char *)gX_Settings_UILevelName(GX_SETTINGS_UI_EXPERT), "Expert") != 0) {
        gX_TraceLog(gX_LOG_ERROR, "SETTINGS_UI_TEST FAIL: level names");
        errors++;
    }
    //ai: the editor gates parse the env override with the same helper as the
    //   persisted setting; pin both spellings and the invalid fallback.
    if (gX_Settings_UILevelParse((const gX_I8 *)"basic") != GX_SETTINGS_UI_BASIC
        || gX_Settings_UILevelParse((const gX_I8 *)"ADVANCED") != GX_SETTINGS_UI_ADVANCED
        || gX_Settings_UILevelParse((const gX_I8 *)"Expert") != GX_SETTINGS_UI_EXPERT
        || gX_Settings_UILevelParse((const gX_I8 *)"2") != GX_SETTINGS_UI_EXPERT
        || gX_Settings_UILevelParse((const gX_I8 *)"nope") != -1
        || gX_Settings_UILevelParse(NULL) != -1) {
        gX_TraceLog(gX_LOG_ERROR, "SETTINGS_UI_TEST FAIL: level parse");
        errors++;
    }
    if (!gX_Settings_UILevelOverrideActive()) {
        gX_I32 savedLevel = settings.uiLevel;
        settings.uiLevel = GX_SETTINGS_UI_BASIC;
        if (!gX_Settings_UILevelAllows(GX_SETTINGS_UI_BASIC)
            || gX_Settings_UILevelAllows(GX_SETTINGS_UI_ADVANCED)
            || gX_Settings_UILevelAllows(GX_SETTINGS_UI_EXPERT)) {
            gX_TraceLog(gX_LOG_ERROR, "SETTINGS_UI_TEST FAIL: basic gate");
            errors++;
        }
        settings.uiLevel = GX_SETTINGS_UI_EXPERT;
        if (!gX_Settings_UILevelAllows(GX_SETTINGS_UI_EXPERT)
            || gX_Settings_UILevelAllows(GX_SETTINGS_UI_LEVEL_COUNT)) {
            gX_TraceLog(gX_LOG_ERROR, "SETTINGS_UI_TEST FAIL: expert gate");
            errors++;
        }
        //ai: per-domain overrides inherit the global level by default and
        //   only affect their own domain.
        gX_I32 savedMaterials = settings.uiLevelMaterials;
        gX_I32 savedLights = settings.uiLevelLights;
        gX_I32 savedRender = settings.uiLevelRender;
        settings.uiLevel = GX_SETTINGS_UI_BASIC;
        settings.uiLevelMaterials = -1;
        settings.uiLevelLights = -1;
        settings.uiLevelRender = -1;
        if (gX_Settings_UILevelForDomain(GX_SETTINGS_UI_DOMAIN_MATERIALS)
                != GX_SETTINGS_UI_BASIC
            || gX_Settings_UILevelForDomain(GX_SETTINGS_UI_DOMAIN_LIGHTS)
                != GX_SETTINGS_UI_BASIC) {
            gX_TraceLog(gX_LOG_ERROR, "SETTINGS_UI_TEST FAIL: domain inherit");
            errors++;
        }
        settings.uiLevelMaterials = GX_SETTINGS_UI_EXPERT;
        settings.uiLevelLights = GX_SETTINGS_UI_ADVANCED;
        settings.uiLevelRender = GX_SETTINGS_UI_BASIC;
        if (gX_Settings_UILevelForDomain(GX_SETTINGS_UI_DOMAIN_MATERIALS)
                != GX_SETTINGS_UI_EXPERT
            || !gX_Settings_UILevelAllowsDomain(
                GX_SETTINGS_UI_DOMAIN_MATERIALS, GX_SETTINGS_UI_EXPERT)
            || gX_Settings_UILevelAllowsDomain(
                GX_SETTINGS_UI_DOMAIN_LIGHTS, GX_SETTINGS_UI_EXPERT)
            || gX_Settings_UILevelForDomain(GX_SETTINGS_UI_DOMAIN_LIGHTS)
                != GX_SETTINGS_UI_ADVANCED
            || gX_Settings_UILevelForDomain(GX_SETTINGS_UI_DOMAIN_RENDER)
                != GX_SETTINGS_UI_BASIC) {
            gX_TraceLog(gX_LOG_ERROR, "SETTINGS_UI_TEST FAIL: domain override");
            errors++;
        }
        settings.uiLevelMaterials = savedMaterials;
        settings.uiLevelLights = savedLights;
        settings.uiLevelRender = savedRender;
        settings.uiLevel = savedLevel;
    }
    //ai: virtual-screen apply must keep the window size out of the path and
    //   recompute the render target from the virtual surface.
    {
        gX_U16 savedScreenW = maindata.screenWidth;
        gX_U16 savedScreenH = maindata.screenHeight;
        gX_U16 savedRenderW = maindata.renderWidth;
        gX_U16 savedRenderH = maindata.renderHeight;
        gX_I1 savedVirtual = maindata.virtualScreen;
        gX_I1 savedOverride = maindata.renderOverride;
        gX_U16 savedOverrideW = maindata.renderOverrideWidth;
        gX_U16 savedOverrideH = maindata.renderOverrideHeight;
        gX_I32 savedFilter = maindata.presentFilter;
        gX_I32 savedConsoleSSAA = maindata.consoleSSAA;
        gX_I1 savedConsolePRISM = maindata.consolePRISM1;
        gX_I1 savedConsoleGrain = maindata.consoleGrain;
        gX_U16 savedConsoleOutW = maindata.consoleOutputWidth;
        gX_U16 savedConsoleOutH = maindata.consoleOutputHeight;
        gX_F32 savedRenderScale = maindata.renderScale;
        gX_U32 savedSetW = settings.screenWidth;
        gX_U32 savedSetH = settings.screenHeight;
        gX_I32 savedSetFilter = settings.presentFilter;
        gX_I1 savedSetSSAA = settings.consoleSSAA2x;
        gX_I1 savedSetPRISM = settings.consolePRISM1;
        gX_I1 savedSetGrain = settings.consoleGrain;
        gX_F32 savedSetScale = settings.renderScale;
        settings.screenWidth = 320;
        settings.screenHeight = 240;
        settings.presentFilter = 1;
        settings.consoleSSAA2x = 0;
        settings.consolePRISM1 = 0;
        settings.consoleGrain = 0;
        settings.renderScale = 1.0f;
        maindata.renderScale = 1.0f;
        gX_Settings_Apply_VirtualScreen();
        if (maindata.screenWidth != savedScreenW
            || maindata.screenHeight != savedScreenH
            || maindata.renderWidth != 320 || maindata.renderHeight != 240
            || !maindata.renderOverride || !maindata.virtualScreen
            || maindata.renderOverrideWidth != 320
            || maindata.renderOverrideHeight != 240
            || maindata.presentFilter != 1) {
            gX_TraceLog(gX_LOG_ERROR,
                "SETTINGS_UI_TEST FAIL: virtual screen apply");
            errors++;
        }
        settings.screenWidth = 320;
        settings.screenHeight = 240;
        settings.presentFilter = 1;
        settings.consoleSSAA2x = 1;
        settings.consolePRISM1 = 1;
        settings.consoleGrain = 1;
        gX_Settings_Apply_VirtualScreen();
        if (maindata.renderWidth != 640 || maindata.renderHeight != 480
            || maindata.consoleSSAA != 2 || maindata.consolePRISM1 != 1
            || maindata.consoleGrain != 1
            || maindata.consoleOutputWidth != 320
            || maindata.consoleOutputHeight != 240
            || maindata.renderOverrideWidth != 640
            || maindata.renderOverrideHeight != 480) {
            gX_TraceLog(gX_LOG_ERROR,
                "SETTINGS_UI_TEST FAIL: console SSAA split apply");
            errors++;
        }
        settings.consoleSSAA2x = 0;
        settings.consolePRISM1 = 1;
        settings.consoleGrain = 1;
        gX_Settings_Apply_VirtualScreen();
        if (maindata.renderWidth != 320 || maindata.renderHeight != 240
            || maindata.consoleSSAA != 0 || maindata.consolePRISM1 != 1
            || maindata.consoleGrain != 1) {
            gX_TraceLog(gX_LOG_ERROR,
                "SETTINGS_UI_TEST FAIL: console PRISM/grain apply");
            errors++;
        }
        settings.screenWidth = maindata.windowWidth;
        settings.screenHeight = maindata.windowHeight;
        settings.consolePRISM1 = 1;
        settings.consoleGrain = 1;
        gX_Settings_Apply_VirtualScreen();
        if (maindata.virtualScreen || maindata.consolePRISM1 != 0
            || maindata.consoleGrain != 0) {
            gX_TraceLog(gX_LOG_ERROR,
                "SETTINGS_UI_TEST FAIL: native mode kept output effects active");
            errors++;
        }
        settings.screenWidth = savedSetW;
        settings.screenHeight = savedSetH;
        settings.presentFilter = savedSetFilter;
        settings.consoleSSAA2x = savedSetSSAA;
        settings.consolePRISM1 = savedSetPRISM;
        settings.consoleGrain = savedSetGrain;
        settings.renderScale = savedSetScale;
        maindata.consoleSSAA = savedConsoleSSAA;
        maindata.consolePRISM1 = savedConsolePRISM;
        maindata.consoleGrain = savedConsoleGrain;
        maindata.consoleOutputWidth = savedConsoleOutW;
        maindata.consoleOutputHeight = savedConsoleOutH;
        maindata.screenWidth = savedScreenW;
        maindata.screenHeight = savedScreenH;
        maindata.renderWidth = savedRenderW;
        maindata.renderHeight = savedRenderH;
        maindata.virtualScreen = savedVirtual;
        maindata.renderOverride = savedOverride;
        maindata.renderOverrideWidth = savedOverrideW;
        maindata.renderOverrideHeight = savedOverrideH;
        maindata.presentFilter = savedFilter;
        maindata.renderScale = savedRenderScale;
    }
    //ai: GX-I116 K3 — a failed settings write must report failure and keep the
    //   dirty flag. The missing parent directory makes the staged writer fail.
    {
        gX_I1 savedDirty = settings.dirtyFlag;
        const gX_I8 *oldPath = getenv("GX_SETTINGS_PATH");
        gX_I8 oldPathCopy[1024] = {0};
        gX_I1 hadOldPath = oldPath && oldPath[0] != '\0';
        if (hadOldPath) {
            snprintf((char *)oldPathCopy, sizeof(oldPathCopy), "%s",
                (const char *)oldPath);
        }
        gX_I1 hadNoSave = getenv("GX_NO_SETTINGS_SAVE") != NULL;
        const gX_I8 *scratch = getenv("GX_SCRATCH");
        if (!scratch || !scratch[0]) scratch = (const gX_I8 *)"/tmp/opencode";
        gX_I8 missing[512];
        snprintf((char *)missing, sizeof(missing),
            "%s/gx_settings_fail_%ld/settings.json",
            (const char *)scratch, (long)getpid());
        setenv("GX_SETTINGS_PATH", (const char *)missing, 1);
        unsetenv("GX_NO_SETTINGS_SAVE");
        settings.dirtyFlag = 1;
        gX_I32 result = gX_Settings_Save();
        if (result == 0 || !settings.dirtyFlag) {
            gX_TraceLog(gX_LOG_ERROR,
                "SETTINGS_UI_TEST FAIL: failed save cleared dirty (%d/%d)",
                result, settings.dirtyFlag);
            errors++;
        }
        settings.dirtyFlag = savedDirty;
        if (hadOldPath)
            setenv("GX_SETTINGS_PATH", (const char *)oldPathCopy, 1);
        else
            unsetenv("GX_SETTINGS_PATH");
        if (hadNoSave)
            setenv("GX_NO_SETTINGS_SAVE", "1", 1);
        else
            unsetenv("GX_NO_SETTINGS_SAVE");
    }
    return errors;
}

#if gX_ENABLE_RENDERER == 1
//ai: L02/L03 — CPU-only boundary admission for the tile grid and the shared
//    point-shadow layer ranges. No GL or display is needed.
static gX_I32 gX_Tests_LightBounds(gX_I0)
{
    gX_I32 errors = 0;
    if (!gX_RendererGFX_LightClusters_Admit(4096, 4096)) {
        gX_TraceLog(gX_LOG_INFO, "LIGHT BOUNDS FAIL: 4096 should admit");
        errors++;
    }
    if (gX_RendererGFX_LightClusters_Admit(4097, 4096)
        || gX_RendererGFX_LightClusters_Admit(5120, 4096)
        || gX_RendererGFX_LightClusters_Admit(4096, 4097)
        || gX_RendererGFX_LightClusters_Admit(0, 0)
        || gX_RendererGFX_LightClusters_Admit(INT32_MAX, 1)
        || gX_RendererGFX_LightClusters_Admit(1, INT32_MAX)
        || gX_RendererGFX_LightClusters_Admit(INT32_MAX, INT32_MAX)
        || gX_RendererGFX_LightClusters_Admit(INT32_MIN, 1)) {
        gX_TraceLog(gX_LOG_INFO, "LIGHT BOUNDS FAIL: oversized/empty admitted");
        errors++;
    }
    if (gX_RendererGFX_LightClusters_TileCount(4096) != 256
        || gX_RendererGFX_LightClusters_TileCount(1) != 1
        || gX_RendererGFX_LightClusters_TileCount(0) != 0
        || gX_RendererGFX_LightClusters_TileCount(INT32_MAX) <= 0) {
        gX_TraceLog(gX_LOG_INFO, "LIGHT BOUNDS FAIL: tile count overflow");
        errors++;
    }
    if (!gX_RendererGFX_PointShadow_SlotAdmit(63)
        || gX_RendererGFX_PointShadow_SlotAdmit(64)
        || gX_RendererGFX_PointShadow_SlotAdmit(127)) {
        gX_TraceLog(gX_LOG_INFO, "LIGHT BOUNDS FAIL: shadow slot 63/64");
        errors++;
    }
    if (gX_RendererGFX_PointShadow_AdmitLights(0) != 0
        || gX_RendererGFX_PointShadow_AdmitLights(5) != 0
        || gX_RendererGFX_PointShadow_AdmitLights(6) != 1
        || gX_RendererGFX_PointShadow_AdmitLights(255) != 42
        || gX_RendererGFX_PointShadow_AdmitLights(256) != 42
        || gX_RendererGFX_PointShadow_AdmitLights(258) != 43
        || gX_RendererGFX_PointShadow_AdmitLights(384) != 64
        || gX_RendererGFX_PointShadow_AdmitLights(1000000) != 64) {
        gX_TraceLog(gX_LOG_INFO, "LIGHT BOUNDS FAIL: array layer floor cap");
        errors++;
    }
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "LIGHT_BOUNDS: PASS (tile 4096/4097/5120, shadow 63/64, layers 5/6/256)");
    return errors;
}

//ai: GX-I237 — CPU capability profiles for sampler-stage admission and
//    capability-fitted vertex uniform palettes.
static gX_I32 gX_Tests_CapabilityAdmission(gX_I0)
{
    gX_I32 errors = 0;
    gX_RHI_Caps caps = {0};
    caps.glMajor = 3;
    caps.glMinor = 3;
    caps.shaderModel = 330;
    caps.hasFBO = 1;
    caps.maxTextureUnits = 48;
    caps.maxFragmentTextureUnits = 16;
    caps.maxVertexTextureUnits = 16;
    caps.maxUniformComponents = 1024;
    if (gX_Shader_MaxLevelForCaps(&caps) != 3) {
        gX_TraceLog(gX_LOG_INFO, "CAPABILITY FAIL: 48/16 must stop at L3");
        errors++;
    }
    if (!gX_Shader_AdmitSamplerInterface(&caps, 1, 0, 31)) {
        gX_TraceLog(gX_LOG_INFO, "CAPABILITY FAIL: sparse unit 31 rejected");
        errors++;
    }
    if (gX_Shader_AdmitSamplerInterface(&caps, 17, 0, 0)) {
        gX_TraceLog(gX_LOG_INFO, "CAPABILITY FAIL: fragment over-budget admitted");
        errors++;
    }
    if (gX_Shader_AdmitSamplerInterface(&caps, 0, 17, 0)) {
        gX_TraceLog(gX_LOG_INFO, "CAPABILITY FAIL: vertex over-budget admitted");
        errors++;
    }
    if (gX_Shader_AdmitSamplerInterface(&caps, 1, 0, 48)) {
        gX_TraceLog(gX_LOG_INFO, "CAPABILITY FAIL: combined unit 48 admitted");
        errors++;
    }
    caps.maxTextureUnits = 64;
    caps.maxFragmentTextureUnits = 24;
    if (gX_Shader_MaxLevelForCaps(&caps) != 5) {
        gX_TraceLog(gX_LOG_INFO, "CAPABILITY FAIL: 64/24 did not admit L5");
        errors++;
    }
    caps.maxFragmentTextureUnits = 16;
    if (gX_Shader_MaxLevelForCaps(&caps) != 3) {
        gX_TraceLog(gX_LOG_INFO, "CAPABILITY FAIL: high combined over-admitted");
        errors++;
    }
    gX_U32 bones = 0, instances = 0;
    caps.maxUniformComponents = 1024;
    gX_Shader_PaletteLimits(&caps, &bones, &instances);
    if (bones != 32 || instances != 16) {
        gX_TraceLog(gX_LOG_INFO, "CAPABILITY FAIL: 1024 palette profile");
        errors++;
    }
    caps.maxUniformComponents = 2048;
    gX_Shader_PaletteLimits(&caps, &bones, &instances);
    if (bones != 64 || instances != 32) {
        gX_TraceLog(gX_LOG_INFO, "CAPABILITY FAIL: 2048 palette profile");
        errors++;
    }
    caps.maxUniformComponents = 4096;
    gX_Shader_PaletteLimits(&caps, &bones, &instances);
    if (bones != 128 || instances != 64) {
        gX_TraceLog(gX_LOG_INFO, "CAPABILITY FAIL: 4096 palette profile");
        errors++;
    }
    caps.maxUniformComponents = 256;
    gX_Shader_PaletteLimits(&caps, &bones, &instances);
    if (bones != 0 || instances != 0) {
        gX_TraceLog(gX_LOG_INFO, "CAPABILITY FAIL: reserved budget admitted");
        errors++;
    }
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO,
            "CAPABILITY_ADMISSION: PASS (sampler 48/16, palettes 1024/2048/4096)");
    return errors;
}

//ai: GX-I236 — synthetic near-UINT32_MAX layouts must be rejected before any
//    allocation or copy, leaving no partial GLB file behind.
static gX_I32 gX_Tests_GLBWriterOverflow(gX_I0)
{
    gX_I32 errors = 0;
    gX_RendererGFX_Model model;
    gX_Mesh mesh;
    memset(&model, 0, sizeof(model));
    memset(&mesh, 0, sizeof(mesh));
    gX_F32 vertex[3] = {0.0f, 0.0f, 0.0f};
    gX_U16 index[3] = {0, 0, 0};
    mesh.vertices = vertex;
    mesh.indices = index;
    mesh.vertexCount = 3;
    mesh.triangleCount = 1;
    model.loaded = 1;
    model.model.meshCount = 1;
    model.model.meshes = &mesh;
    gX_I8 path[256];
    gX_Tests_TempPath((const gX_I8 *)"gx_glb_overflow_test.glb", path,
        sizeof(path));
    remove(path);
    mesh.vertexCount = 357913942;
    if (gX_RendererGFX_GLB_WriteModel(&model, path)) {
        gX_TraceLog(gX_LOG_INFO,
            "GLB OVERFLOW FAIL: wrapped vertex layout accepted");
        errors++;
    }
    FILE *partial = fopen((const char *)path, "rb");
    if (partial) {
        fclose(partial);
        remove(path);
        gX_TraceLog(gX_LOG_INFO,
            "GLB OVERFLOW FAIL: rejected vertex layout wrote a file");
        errors++;
    }
    mesh.vertexCount = 3;
    mesh.triangleCount = 1431655766;
    if (gX_RendererGFX_GLB_WriteModel(&model, path)) {
        gX_TraceLog(gX_LOG_INFO,
            "GLB OVERFLOW FAIL: wrapped index layout accepted");
        errors++;
    }
    partial = fopen((const char *)path, "rb");
    if (partial) {
        fclose(partial);
        remove(path);
        gX_TraceLog(gX_LOG_INFO,
            "GLB OVERFLOW FAIL: rejected index layout wrote a file");
        errors++;
    }
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO,
            "GLB WRITER OVERFLOW: PASS (vertex/index layout rejected)");
    return errors;
}

static gX_I1 gX_Tests_WeatherPointersClear(const gX_RendererGFX_Weather *w)
{
    return !w->posX && !w->posY && !w->posZ && !w->flakeSize
        && !w->flakeAlpha && !w->flakePhase && !w->flakeSpeed
        && !w->snowUpload && !w->rainPosX && !w->rainPosY
        && !w->rainPosZ && !w->rainAlpha && !w->rainUpload
        && !w->fogPosX && !w->fogPosY && !w->fogPosZ
        && !w->fogAlpha && !w->fogSize && !w->fogUpload;
}

static gX_I1 gX_Tests_SplatPointersClear(const gX_RendererGFX_Splat *sp)
{
    return !sp->posX && !sp->posY && !sp->posZ && !sp->colR && !sp->colG
        && !sp->colB && !sp->depth && !sp->conic && !sp->eigenU
        && !sp->eigenV && !sp->order && !sp->upload;
}

//ai: GX-I238 — CPU-only capability/transactional-allocation witnesses for the
//    particle, weather and splat failure-safety slice.
static gX_I32 gX_Tests_LimitsFailureSafety(gX_I0)
{
    gX_I32 errors = 0;
    gX_RHI_Caps caps = {0};
    caps.glMajor = 4;
    caps.glMinor = 3;
    caps.shaderModel = 430;
    caps.hasCompute = 1;
    caps.hasSSBO = 1;
    if (!gX_RendererGFX_Particle_Capable(&caps, 1, 1)) errors++;
    caps.hasCompute = 0;
    if (gX_RendererGFX_Particle_Capable(&caps, 1, 1)) errors++;
    caps.hasCompute = 1;
    caps.hasSSBO = 0;
    if (gX_RendererGFX_Particle_Capable(&caps, 1, 1)) errors++;
    caps.hasSSBO = 1;
    if (gX_RendererGFX_Particle_Capable(&caps, 0, 1)
        || gX_RendererGFX_Particle_Capable(&caps, 1, 0)) errors++;
    caps.isGLES = 1;
    if (gX_RendererGFX_Particle_Capable(&caps, 1, 1)) errors++;
    caps.isGLES = 0;
    if (gX_RendererGFX_Particle_Capable(NULL, 1, 1)) errors++;
    gX_RendererGFX *gfx = calloc(1, sizeof(*gfx));
    if (!gfx) return errors + 1;
    const gX_I8 *oldWeatherHook = getenv("GX_T_WEATHER_ALLOC_FAIL_AT");
    gX_I8 savedWeather[32] = {0};
    if (oldWeatherHook)
        snprintf((char *)savedWeather, sizeof(savedWeather), "%s",
            (const char *)oldWeatherHook);
    gX_I8 indexText[16];
    gX_U32 weatherFaults = 0;
    for (gX_U32 index = 1; index <= 19; index++)
    {
        snprintf((char *)indexText, sizeof(indexText), "%u", index);
        setenv("GX_T_WEATHER_ALLOC_FAIL_AT", (const char *)indexText, 1);
        gX_RendererGFX_Weather_Init(gfx);
        gX_RendererGFX_Weather *weather = &gfx->weather;
        if (weather->buffersReady
            || !gX_Tests_WeatherPointersClear(weather)) errors++;
        gfx->state.ENABLE_SNOWFALL = 1;
        gfx->state.ENABLE_RAIN = 1;
        gfx->state.ENABLE_FOGSPRITE = 1;
        gX_RendererGFX_Weather_Update(gfx);
        if (weather->activeCount || weather->rainActive || weather->fogActive)
            errors++;
        gX_RendererGFX_Weather_Unload(gfx);
        if (!gX_Tests_WeatherPointersClear(weather)) errors++;
        weatherFaults++;
    }
    setenv("GX_T_WEATHER_ALLOC_FAIL_AT", "20", 1);
    gX_RendererGFX_Weather_Init(gfx);
    if (!gfx->weather.buffersReady
        || gX_Tests_WeatherPointersClear(&gfx->weather)) errors++;
    gX_RendererGFX_Weather_Unload(gfx);
    if (oldWeatherHook) setenv("GX_T_WEATHER_ALLOC_FAIL_AT",
        (const char *)savedWeather, 1);
    else unsetenv("GX_T_WEATHER_ALLOC_FAIL_AT");
    const gX_I8 *oldSplatHook = getenv("GX_T_SPLAT_ALLOC_FAIL_AT");
    gX_I8 savedSplat[32] = {0};
    if (oldSplatHook)
        snprintf((char *)savedSplat, sizeof(savedSplat), "%s",
            (const char *)oldSplatHook);
    gX_U32 splatFaults = 0;
    for (gX_U32 index = 1; index <= 12; index++)
    {
        snprintf((char *)indexText, sizeof(indexText), "%u", index);
        setenv("GX_T_SPLAT_ALLOC_FAIL_AT", (const char *)indexText, 1);
        gX_RendererGFX_Splat_Init(gfx);
        gX_RendererGFX_Splat *splat = &gfx->splat;
        if (splat->buffersReady
            || !gX_Tests_SplatPointersClear(splat)) errors++;
        gfx->state.ENABLE_SPLAT = 1;
        gX_RendererGFX_Splat_Update(gfx);
        if (splat->activeCount) errors++;
        gX_RendererGFX_Splat_Unload(gfx);
        if (!gX_Tests_SplatPointersClear(splat)) errors++;
        splatFaults++;
    }
    setenv("GX_T_SPLAT_ALLOC_FAIL_AT", "13", 1);
    gX_RendererGFX_Splat_Init(gfx);
    if (!gfx->splat.buffersReady
        || gX_Tests_SplatPointersClear(&gfx->splat)) errors++;
    gX_RendererGFX_Splat_Unload(gfx);
    if (oldSplatHook) setenv("GX_T_SPLAT_ALLOC_FAIL_AT",
        (const char *)savedSplat, 1);
    else unsetenv("GX_T_SPLAT_ALLOC_FAIL_AT");
    free(gfx);
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO,
            "LIMITS_FAILURE_SAFETY: PASS (particle_profiles=7 "
            "weather_faults=%u splat_faults=%u)",
            weatherFaults, splatFaults);
    return errors;
}

static gX_I32 gX_Tests_LightingModel(gX_I0)
{
    gX_I32 errors = 0;
    gX_RendererGFX gfx;
    gX_RendererGFX_Model model;
    memset(&gfx, 0, sizeof(gfx));
    memset(&model, 0, sizeof(model));
    gfx.state.shaderQuality = 1;
    gfx.state.ENABLE_PHONG = 1;
    model.params.lightingModel = gX_LIGHTING_MODEL_UNSET;
    model.params.usePBR = 0;

    if (gX_RendererGFX_Model_LightingModel(&gfx, &model)
            != gX_LIGHTING_MODEL_PHONG)
    {
        gX_TraceLog(gX_LOG_INFO, "LIGHTING MODEL FAIL: legacy Phong");
        errors++;
    }
    gfx.state.ENABLE_GOURAUD = 1;
    if (gX_RendererGFX_Model_LightingModel(&gfx, &model)
            != gX_LIGHTING_MODEL_GOURAUD)
    {
        gX_TraceLog(gX_LOG_INFO, "LIGHTING MODEL FAIL: Gouraud precedence");
        errors++;
    }
    model.params.usePBR = 1;
    if (gX_RendererGFX_Model_LightingModel(&gfx, &model)
            != gX_LIGHTING_MODEL_GOURAUD)
    {
        gX_TraceLog(gX_LOG_INFO, "LIGHTING MODEL FAIL: PBR beat Gouraud");
        errors++;
    }
    gfx.state.ENABLE_GOURAUD = 0;
    if (gX_RendererGFX_Model_LightingModel(&gfx, &model)
            != gX_LIGHTING_MODEL_PBR)
    {
        gX_TraceLog(gX_LOG_INFO, "LIGHTING MODEL FAIL: legacy PBR alias");
        errors++;
    }
    gfx.state.shaderQuality = 0;
    if (gX_RendererGFX_Model_LightingModel(&gfx, &model)
            != gX_LIGHTING_MODEL_PHONG)
    {
        gX_TraceLog(gX_LOG_INFO, "LIGHTING MODEL FAIL: legacy PBR at Low");
        errors++;
    }
    gfx.state.shaderQuality = 1;
    model.params.usePBR = 0;
    gfx.state.ENABLE_PHONG = 0;
    if (gX_RendererGFX_Model_LightingModel(&gfx, &model)
            != gX_LIGHTING_MODEL_UNSET)
    {
        gX_TraceLog(gX_LOG_INFO, "LIGHTING MODEL FAIL: legacy fallthrough");
        errors++;
    }

    gfx.state.ENABLE_GOURAUD = 1;
    model.params.lightingModel = gX_LIGHTING_MODEL_UNLIT;
    if (gX_RendererGFX_Model_LightingModel(&gfx, &model)
            != gX_LIGHTING_MODEL_UNLIT)
    {
        gX_TraceLog(gX_LOG_INFO, "LIGHTING MODEL FAIL: explicit Unlit");
        errors++;
    }
    model.params.lightingModel = gX_LIGHTING_MODEL_FLAT;
    if (gX_RendererGFX_Model_LightingModel(&gfx, &model)
            != gX_LIGHTING_MODEL_FLAT)
    {
        gX_TraceLog(gX_LOG_INFO, "LIGHTING MODEL FAIL: explicit Flat");
        errors++;
    }
    model.params.lightingModel = gX_LIGHTING_MODEL_PHONG;
    if (gX_RendererGFX_Model_LightingModel(&gfx, &model)
            != gX_LIGHTING_MODEL_PHONG)
    {
        gX_TraceLog(gX_LOG_INFO, "LIGHTING MODEL FAIL: explicit Phong");
        errors++;
    }
    model.params.lightingModel = gX_LIGHTING_MODEL_PBR;
    if (gX_RendererGFX_Model_LightingModel(&gfx, &model)
            != gX_LIGHTING_MODEL_PBR)
    {
        gX_TraceLog(gX_LOG_INFO, "LIGHTING MODEL FAIL: explicit PBR");
        errors++;
    }
    gfx.state.shaderQuality = 0;
    if (gX_RendererGFX_Model_LightingModel(&gfx, &model)
            != gX_LIGHTING_MODEL_PHONG)
    {
        gX_TraceLog(gX_LOG_INFO, "LIGHTING MODEL FAIL: PBR at Low fallback");
        errors++;
    }
    model.params.lightingModel = 99;
    if (gX_RendererGFX_Model_LightingModel(&gfx, &model)
            != gX_LIGHTING_MODEL_UNSET
        || !model.lightingModelWarned)
    {
        gX_TraceLog(gX_LOG_INFO, "LIGHTING MODEL FAIL: invalid authored value");
        errors++;
    }
    if (strcmp((const char *)gX_RendererGFX_LightingModel_String(
            gX_LIGHTING_MODEL_PBR), "PBR") != 0
        || strcmp((const char *)gX_RendererGFX_LightingModel_String(
            gX_LIGHTING_MODEL_UNSET), "Legacy") != 0)
    {
        gX_TraceLog(gX_LOG_INFO, "LIGHTING MODEL FAIL: string table");
        errors++;
    }
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "LIGHTING MODEL tests: all passed");
    return errors;
}

static gX_I1 gX_Tests_ViewEffect_MatrixFinite(const gX_Matrix *matrix)
{
    const gX_F32 *values = &matrix->m0;
    for (gX_I32 index = 0; index < 16; index++)
    {
        if (!isfinite(values[index])) return 0;
    }
    return 1;
}

static gX_I32 gX_Tests_ViewEffect_MatrixDelta(gX_Matrix left, gX_Matrix right,
    gX_F32 tolerance)
{
    const gX_F32 *a = &left.m0;
    const gX_F32 *b = &right.m0;
    gX_I32 changed = 0;
    for (gX_I32 index = 0; index < 16; index++)
    {
        if (fabsf(a[index] - b[index]) > tolerance) changed++;
    }
    return changed;
}

static gX_I0 gX_Tests_ViewEffect_Config(gX_RendererGFX_ViewEffect *effect)
{
    gX_RendererGFX_ViewEffect_Reset(effect);
    effect->enabled = 1;
    effect->amplitude = 0.25f;
    effect->angle = 1.5f;
    effect->frequency = 2.2f;
    effect->phase = 30.0f;
    effect->seed = 7u;
    effect->decay = 0.0f;
    effect->duration = 0.0f;
    effect->reducedMotion = 0;
}

static gX_I32 gX_Tests_ViewEffect(gX_I0)
{
    gX_I32 errors = 0;
    gX_Matrix identity = gX_Matrix_Identity();
    gX_Matrix result;
    gX_Matrix repeat;
    gX_RendererGFX_ViewEffect effect;

    gX_RendererGFX_ViewEffect_Reset(&effect);
    gX_RendererGFX_ViewEffect_Evaluate(&effect, 1.25, &result);
    if (memcmp(&result, &identity, sizeof(result)) != 0)
    {
        gX_TraceLog(gX_LOG_INFO, "VIEW EFFECT FAIL: reset was not identity");
        errors++;
    }

    effect.enabled = 1;
    effect.reducedMotion = 1;
    gX_RendererGFX_ViewEffect_Evaluate(&effect, 1.25, &result);
    if (memcmp(&result, &identity, sizeof(result)) != 0)
    {
        gX_TraceLog(gX_LOG_INFO, "VIEW EFFECT FAIL: reduced motion was not identity");
        errors++;
    }

    effect.reducedMotion = 0;
    effect.amplitude = 0.0f;
    effect.angle = 0.0f;
    gX_RendererGFX_ViewEffect_Evaluate(&effect, 1.25, &result);
    if (memcmp(&result, &identity, sizeof(result)) != 0)
    {
        gX_TraceLog(gX_LOG_INFO, "VIEW EFFECT FAIL: zero amplitude was not identity");
        errors++;
    }

    gX_Tests_ViewEffect_Config(&effect);
    gX_RendererGFX_ViewEffect_Evaluate(&effect, 1.25, &result);
    gX_RendererGFX_ViewEffect_Evaluate(&effect, 1.25, &repeat);
    if (memcmp(&result, &repeat, sizeof(result)) != 0)
    {
        gX_TraceLog(gX_LOG_INFO, "VIEW EFFECT FAIL: repeat mismatch");
        errors++;
    }
    if (!gX_Tests_ViewEffect_MatrixFinite(&result))
    {
        gX_TraceLog(gX_LOG_INFO, "VIEW EFFECT FAIL: KAT matrix not finite");
        errors++;
    }
    const gX_Matrix katMatrix = {
        .m0 = 0.999887586f, .m1 = 0.0104281371f,
        .m2 = -0.0107686194f, .m3 = 0.0f,
        .m4 = -0.0104177184f, .m5 = 0.999945164f,
        .m6 = 0.0010231596f, .m7 = 0.0f,
        .m8 = 0.0107786991f, .m9 = -0.000910860195f,
        .m10 = 0.999941468f, .m11 = 0.0f,
        .m12 = 0.146566987f, .m13 = 0.132758692f,
        .m14 = -0.0412197039f, .m15 = 1.0f
    };
    if (gX_Tests_ViewEffect_MatrixDelta(result, katMatrix, 1e-5f) != 0)
    {
        gX_TraceLog(gX_LOG_INFO, "VIEW EFFECT FAIL: KAT matrix mismatch");
        errors++;
    }

    effect.duration = 1.0f;
    gX_RendererGFX_ViewEffect_Evaluate(&effect, 2.0, &result);
    if (memcmp(&result, &identity, sizeof(result)) != 0)
    {
        gX_TraceLog(gX_LOG_INFO, "VIEW EFFECT FAIL: expired duration not identity");
        errors++;
    }

    gX_Tests_ViewEffect_Config(&effect);
    effect.amplitude = 1.0e30f;
    effect.angle = 1.0e30f;
    effect.frequency = 1.0e30f;
    effect.decay = 1.0e30f;
    gX_RendererGFX_ViewEffect_Evaluate(&effect, 1.0e30, &result);
    if (!gX_Tests_ViewEffect_MatrixFinite(&result))
    {
        gX_TraceLog(gX_LOG_INFO, "VIEW EFFECT FAIL: clamp produced non-finite matrix");
        errors++;
    }
    const gX_F32 *clamped = &result.m0;
    for (gX_I32 index = 0; index < 16; index++)
    {
        if (fabsf(clamped[index]) > 1.0001f)
        {
            gX_TraceLog(gX_LOG_INFO,
                "VIEW EFFECT FAIL: clamp[%d]=%.9g exceeded unit bound",
                index, (double)clamped[index]);
            errors++;
            break;
        }
    }

    gX_Camera3D base = {
        .position = {1.0f, 2.0f, 3.0f},
        .target = {4.0f, 2.5f, 3.0f},
        .up = {0.0f, 1.0f, 0.0f},
        .fovy = 60.0f,
        .projection = gX_CAMERA_PERSPECTIVE
    };
    gX_Camera3D baseCopy = base;
    gX_Camera3D applied;
    gX_Matrix appliedView;
    gX_Matrix baseView = gX_Matrix_LookAt(base.position, base.target, base.up);
    gX_RendererGFX_ViewEffect_ApplyMatrix(NULL, &base, &applied, &appliedView);
    if (memcmp(&base, &baseCopy, sizeof(base)) != 0
        || memcmp(&applied, &base, sizeof(base)) != 0
        || memcmp(&appliedView, &baseView, sizeof(baseView)) != 0)
    {
        gX_TraceLog(gX_LOG_INFO, "VIEW EFFECT FAIL: identity camera apply changed state");
        errors++;
    }
    gX_Tests_ViewEffect_Config(&effect);
    gX_RendererGFX_ViewEffect_Evaluate(&effect, 1.25, &result);
    gX_RendererGFX_ViewEffect_ApplyMatrix(&result, &base, &applied, &appliedView);
    if (memcmp(&base, &baseCopy, sizeof(base)) != 0)
    {
        gX_TraceLog(gX_LOG_INFO, "VIEW EFFECT FAIL: apply mutated gameplay camera");
        errors++;
    }
    if (!gX_Tests_ViewEffect_MatrixFinite(&appliedView))
    {
        gX_TraceLog(gX_LOG_INFO, "VIEW EFFECT FAIL: applied view not finite");
        errors++;
    }
    if (fabsf(applied.position.x - base.position.x)
            + fabsf(applied.position.y - base.position.y)
            + fabsf(applied.position.z - base.position.z) < 1.0e-6f)
    {
        gX_TraceLog(gX_LOG_INFO, "VIEW EFFECT FAIL: render camera did not move");
        errors++;
    }

    effect.time = 5.0;
    gX_RendererGFX_ViewEffect_Trigger(&effect);
    if (effect.time != 0.0)
    {
        gX_TraceLog(gX_LOG_INFO, "VIEW EFFECT FAIL: trigger did not reset time");
        errors++;
    }

    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "VIEW EFFECT tests: all passed");
    return errors;
}

#endif

static gX_I32 gX_Tests_PlatformRealPath(void)
{
    gX_I8 small[4];
    gX_I8 full[1024];
    gX_I32 errors = 0;
    if (gX_Platform_RealPath(".", small, sizeof(small)) == 0)
    {
        gX_TraceLog(gX_LOG_INFO, "PLATFORM PATH FAIL: tiny buffer accepted");
        errors++;
    }
    if (gX_Platform_RealPath(".", full, sizeof(full)) != 0)
    {
        gX_TraceLog(gX_LOG_INFO, "PLATFORM PATH FAIL: current dir rejected");
        errors++;
    }
    if (gX_Platform_RealPath("gx_missing_path_contract_12345", full,
            sizeof(full)) == 0)
    {
        gX_TraceLog(gX_LOG_INFO, "PLATFORM PATH FAIL: missing path accepted");
        errors++;
    }
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "PLATFORM PATH tests: all passed");
    return errors;
}

static gX_I32 gX_Tests_CommonReuse(void)
{
    gX_I8 joined[64];
    gX_I8 escaped[32];
    gX_I1 truncated = 0;
    gX_I32 errors = 0;
    if (strcmp((const char *)gX_Path_Basename(
            (const gX_I8 *)"dir/sub\\file.glb"), "file.glb") != 0)
        errors++;
    if (gX_Path_Basename(NULL)[0] != '\0') errors++;
    if (gX_Path_Extension((const gX_I8 *)"dir.v1/file") != NULL) errors++;
    if (strcmp((const char *)gX_Path_Extension(
            (const gX_I8 *)"dir/file.glb"), ".glb") != 0)
        errors++;
    if (!gX_Path_WithinRoot((const gX_I8 *)"/tmp/root/a",
            (const gX_I8 *)"/tmp/root/")
        || !gX_Admission_WithinRoot((const gX_I8 *)"/tmp/root/a",
            (const gX_I8 *)"/tmp/root/"))
        errors++;
    if (gX_Path_WithinRoot((const gX_I8 *)"/tmp/rootx/a",
            (const gX_I8 *)"/tmp/root"))
        errors++;
    if (!gX_Path_WithinRoot((const gX_I8 *)"/etc/file",
            (const gX_I8 *)"/")
        || !gX_Path_WithinRoot((const gX_I8 *)"C:\\work\\file.png",
            (const gX_I8 *)"C:\\work\\")
        || gX_Path_WithinRoot((const gX_I8 *)"C:\\workshop\\file.png",
            (const gX_I8 *)"C:\\work"))
        errors++;
#if !defined(_WIN32)
    //[ai: idea=GX-I338] POSIX backslash is a filename byte, not a root boundary.
    if (gX_Path_WithinRoot((const gX_I8 *)"/tmp/root\\evil/file",
            (const gX_I8 *)"/tmp/root")
        || gX_Admission_WithinRoot((const gX_I8 *)"/tmp/root\\evil/file",
            (const gX_I8 *)"/tmp/root"))
        errors++;
#endif
    //[ai: idea=GX-I275] shared external-content admission boundaries.
    if (!gX_Admission_HasScheme((const gX_I8 *)"https://example/a.png")
        || !gX_Admission_HasScheme((const gX_I8 *)"data:image/png;base64,x")
        || gX_Admission_HasScheme((const gX_I8 *)"C:\\work\\a.png")
        || !gX_Admission_IsRelativeLocal((const gX_I8 *)"sub/a.png")
        || gX_Admission_IsRelativeLocal((const gX_I8 *)"../a.png")
        || gX_Admission_IsRelativeLocal((const gX_I8 *)"a\\..\\b.png")
        || gX_Admission_IsRelativeLocal((const gX_I8 *)"a:b.png"))
        errors++;
    if (!gX_Admission_IsForbiddenRoot((const gX_I8 *)"/proc/self/status")
        || !gX_Admission_IsForbiddenRoot((const gX_I8 *)"/dev/null")
        || !gX_Admission_IsForbiddenRoot((const gX_I8 *)"/sys")
        || gX_Admission_IsForbiddenRoot((const gX_I8 *)"/tmp/root"))
        errors++;
    if (!gX_Path_Join(joined, sizeof(joined), (const gX_I8 *)"/tmp/root/",
            (const gX_I8 *)"a.glb")
        || strcmp((const char *)joined, "/tmp/root/a.glb") != 0)
        errors++;
    if (gX_Path_Join(joined, 4, (const gX_I8 *)"/tmp", (const gX_I8 *)"long"))
        errors++;
    gX_JSON_Escape((const gX_I8 *)"q\"s", escaped, sizeof(escaped),
        &truncated);
    if (truncated || strcmp((const char *)escaped, "q\\\"s") != 0)
        errors++;
    truncated = 0;
    gX_JSON_Escape((const gX_I8 *)"a\n\x01", escaped, sizeof(escaped),
        &truncated);
    if (truncated || strcmp((const char *)escaped, "a\\n\\u0001") != 0)
        errors++;
    truncated = 0;
    gX_JSON_Escape((const gX_I8 *)"\xC3\xA9", escaped, sizeof(escaped),
        &truncated);
    if (truncated || strcmp((const char *)escaped, "\xC3\xA9") != 0)
        errors++;
    truncated = 0;
    gX_JSON_Escape((const gX_I8 *)"\xFF", escaped, sizeof(escaped),
        &truncated);
    if (truncated || strcmp((const char *)escaped, "?") != 0)
        errors++;
    truncated = 0;
    gX_JSON_Escape((const gX_I8 *)"abcd", escaped, 3, &truncated);
    if (!truncated || strcmp((const char *)escaped, "ab") != 0)
        errors++;
    if (gX_Platform_ParseUnsigned((const gX_I8 *)"", 7, 10) != 7) errors++;
    if (gX_Platform_ParseUnsigned((const gX_I8 *)"123", 0, 100) != 100)
        errors++;
    if (gX_Platform_ParseUnsigned((const gX_I8 *)"12x", 0, 100) != 0)
        errors++;
    if (gX_Platform_ParseUnsigned((const gX_I8 *)"-1", 0, 100) != 0)
        errors++;
    if (gX_Log_LevelParse((const gX_I8 *)"warning") != gX_LOG_WARNING)
        errors++;
    if (gX_Log_LevelParse((const gX_I8 *)"7") != gX_LOG_INFO) errors++;
    if (gX_Log_LevelParse((const gX_I8 *)"bogus") != -1) errors++;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "COMMON REUSE tests: all passed");
    return errors;
}

//ai: X2-01 — the session records the editor origin before a scene switch and
//   restores it exactly once on approved close; same-scene close does not
//   reload, and a new capture cancels a stale restore.
static gX_I32 gX_Tests_EditorSession(gX_I0) {
    extern gX_I32 gX_GUI_Template_TitleGX_GetView(gX_I0);
    extern gX_I0 gX_GUI_Template_TitleGX_SetView(gX_I32);
    gX_I32 errors = 0;
    gX_I32 savedScene = maindata.masterIndex;
    gX_I1 savedSwitch = maindata.masterIndexSwitch;
    gX_I1 savedSwitched = maindata.masterIndexSwitched;
    gX_I1 savedFade = gui.directdraw.fadeActive;
    gX_I1 savedLoading = gui.directdraw.drawLoadingScreen;
    gX_I32 savedView = gX_GUI_Template_TitleGX_GetView();

    maindata.masterIndex = gX_SCENE_RENDERER_GFX;
    maindata.masterIndexSwitch = 0;
    maindata.masterIndexSwitched = 0;
    gui.directdraw.fadeActive = 0;
    gX_Tools_Session_Capture();
    gX_Tools_Session_End(2);
    gX_Tools_Session_Update();
    if (maindata.masterIndex != gX_SCENE_RENDERER_GFX
        || maindata.masterIndexSwitch) {
        gX_TraceLog(gX_LOG_INFO,
            "EDITOR SESSION FAIL: same-scene close scheduled a switch");
        errors++;
    }

    maindata.masterIndex = gX_SCENE_TITLE;
    maindata.masterIndexSwitch = 0;
    maindata.masterIndexSwitched = 0;
    gui.directdraw.fadeActive = 0;
    gX_GUI_Template_TitleGX_SetView(2);
    gX_Tools_Session_Capture();
    gX_Tools_Session_SceneSwitch(gX_SCENE_RENDERER_GFX);
    maindata.masterIndex = gX_SCENE_RENDERER_GFX;
    gX_Tools_Session_End(2);
    gX_Tools_Session_Update();
    if (maindata.masterIndex != gX_SCENE_TITLE
        || !maindata.masterIndexSwitch
        || gX_GUI_Template_TitleGX_GetView() != 2) {
        gX_TraceLog(gX_LOG_INFO,
            "EDITOR SESSION FAIL: title origin/subview not restored");
        errors++;
    }
    maindata.masterIndexSwitch = 0;
    maindata.masterIndexSwitched = 0;

    maindata.masterIndex = gX_SCENE_TITLE;
    gX_Tools_Session_Capture();
    gX_Tools_Session_SceneSwitch(gX_SCENE_RENDERER_GFX);
    maindata.masterIndex = gX_SCENE_RENDERER_GFX;
    gX_Tools_Session_End(0);
    maindata.masterIndexSwitch = 0;
    maindata.masterIndexSwitched = 0;
    gX_Tools_Session_Update();
    if (maindata.masterIndex != gX_SCENE_TITLE
        || !maindata.masterIndexSwitch) {
        gX_TraceLog(gX_LOG_INFO,
            "EDITOR SESSION FAIL: guarded GUI did not restore Title");
        errors++;
    }
    maindata.masterIndexSwitch = 0;
    maindata.masterIndexSwitched = 0;

    maindata.masterIndex = gX_SCENE_TITLE;
    maindata.masterIndexSwitch = 0;
    maindata.masterIndexSwitched = 0;
    gX_Tools_Session_Capture();
    gX_Tools_Session_SceneSwitch(gX_SCENE_RENDERER_GFX);
    maindata.masterIndex = gX_SCENE_RENDERER_GFX;
    gX_Tools_Session_End(9);
    maindata.masterIndexSwitch = 0;
    maindata.masterIndexSwitched = 0;
    gX_Tools_Session_Update();
    if (maindata.masterIndex != gX_SCENE_TITLE
        || !maindata.masterIndexSwitch) {
        gX_TraceLog(gX_LOG_INFO,
            "EDITOR SESSION FAIL: guarded Background did not restore Title");
        errors++;
    }
    maindata.masterIndexSwitch = 0;
    maindata.masterIndexSwitched = 0;

    maindata.masterIndex = gX_SCENE_TITLE;
    gX_Tools_Session_Capture();
    gX_Tools_Session_SceneSwitch(gX_SCENE_RENDERER_GFX);
    maindata.masterIndex = gX_SCENE_RENDERER_GFX;
    gX_Tools_Session_End(2);
    gX_Tools_Session_Capture();
    gX_Tools_Session_End(2);
    maindata.masterIndexSwitch = 0;
    maindata.masterIndexSwitched = 0;
    gX_Tools_Session_Update();
    if (maindata.masterIndex != gX_SCENE_RENDERER_GFX
        || maindata.masterIndexSwitch) {
        gX_TraceLog(gX_LOG_INFO,
            "EDITOR SESSION FAIL: stale restore survived a new capture");
        errors++;
    }

    {
        extern gX_I1 gX_Module_ToolsAvailable(gX_I0);
        gX_I1 module = gX_Module_ToolsAvailable();
        if (module) {
            if (!gX_Tools_ToolAvailable(9) || !gX_Tools_ToolAvailable(12)) {
                gX_TraceLog(gX_LOG_INFO,
                    "EDITOR SESSION FAIL: module editors unavailable");
                errors++;
            }
        } else {
            if (gX_Tools_ToolAvailable(9) || gX_Tools_ToolAvailable(12)) {
                gX_TraceLog(gX_LOG_INFO,
                    "EDITOR SESSION FAIL: module editors look available");
                errors++;
            }
            if (!gX_Tools_ToolAvailable(0) || !gX_Tools_ToolAvailable(3)) {
                gX_TraceLog(gX_LOG_INFO,
                    "EDITOR SESSION FAIL: ordinary editors unavailable");
                errors++;
            }
        }
    }
    maindata.masterIndex = savedScene;
    maindata.masterIndexSwitch = savedSwitch;
    maindata.masterIndexSwitched = savedSwitched;
    gui.directdraw.fadeActive = savedFade;
    gui.directdraw.drawLoadingScreen = savedLoading;
    gX_GUI_Template_TitleGX_SetView(savedView);
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "EDITOR SESSION tests: all passed");
    return errors;
}

static gX_I32 gX_Tests_AgentBatchError(const gX_I8 *fileBuf,
    const gX_I8 *outBuf, const char *content, const char *expectedCode)
{
    remove((const char *)fileBuf);
    remove((const char *)outBuf);
    FILE *f = fopen((const char *)fileBuf, "wb");
    if (!f) return 1;
    fputs(content, f);
    fclose(f);
    gX_I32 rc = gX_Agent_RunEarly(NULL, fileBuf, outBuf);
    struct json_object *doc = json_object_from_file((const char *)outBuf);
    struct json_object *err = doc
        ? json_object_object_get(doc, "error") : NULL;
    const char *code = err
        ? json_object_get_string(json_object_object_get(err, "code")) : NULL;
    int good = rc == 1 && doc && code
        && strcmp(code, expectedCode) == 0
        && !json_object_get_boolean(json_object_object_get(doc, "ok"));
    if (doc) json_object_put(doc);
    remove((const char *)fileBuf);
    remove((const char *)outBuf);
    return good ? 0 : 1;
}

//[ai: idea=GX-I338] local transport rejects invalid endpoints without side effects.
static gX_I32 gX_Tests_AgentLocalReject(gX_I0)
{
    gX_I32 errors = 0;
    gX_I8 missingBuf[160];
    gX_Tests_TempPath("agent_local_missing/agent.sock", missingBuf,
        sizeof(missingBuf));
    if (gX_Agent_ChannelStartLocal(NULL) == 0)
        errors++;
    else
        (void)gX_Agent_ChannelStop();
    if (gX_Agent_ChannelStartLocal((const gX_I8 *)"") == 0)
        errors++;
    else
        (void)gX_Agent_ChannelStop();
    if (gX_Agent_ChannelStartLocal((const gX_I8 *)missingBuf) == 0)
        errors++;
    else
        (void)gX_Agent_ChannelStop();
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "AGENT LOCAL tests: all passed");
    return errors;
}

//[ai: idea=GX-I339] read-only editor/resource snapshots and safe path names.
//[ai: idea=GX-I341] modules snapshot and module-info failed-load/invalid checks.
static gX_I32 gX_Tests_AgentObserveQueries(const gX_I8 *outBuf)
{
    gX_I32 errors = 0;
    struct json_object *doc = NULL;
    if (gX_Agent_RunRuntime((const gX_I8 *)"modules", NULL,
            outBuf) != 0)
        errors++;
    doc = json_object_from_file((const char *)outBuf);
    struct json_object *moduleResult = doc
        ? json_object_object_get(doc, "result") : NULL;
    struct json_object *moduleList = moduleResult
        ? json_object_object_get(moduleResult, "modules") : NULL;
    gX_I32 moduleCount = gX_Module_InfoCount();
    if (!doc || !moduleResult || !moduleList
        || json_object_get_type(moduleList) != json_type_array
        || !json_object_object_has_key(moduleResult, "loaded")
        || !json_object_object_has_key(moduleResult, "max")
        || !json_object_object_has_key(moduleResult, "toolsAvailable")
        || !json_object_object_has_key(moduleResult, "providerAvailable")
        || json_object_get_int(json_object_object_get(moduleResult,
            "loaded")) != moduleCount
        || json_object_get_int(json_object_object_get(moduleResult,
            "max")) != GX_MODULE_MAX
        || json_object_array_length(moduleList) != (size_t)moduleCount
        || json_object_get_boolean(json_object_object_get(moduleResult,
            "toolsAvailable")) != (gX_Module_ToolsAvailable() ? 1 : 0)
        || json_object_get_boolean(json_object_object_get(moduleResult,
            "providerAvailable"))
            != (gX_Module_GetAgentProvider() ? 1 : 0)
        || moduleCount != 0
        || gX_Module_Load(NULL) == 0
        || gX_Module_Load((const gX_I8 *)"missing_agent_module_probe.so") == 0
        || gX_Module_InfoCount() != moduleCount
        || gX_Module_InfoName(0) != NULL
        || gX_Module_InfoFlags(0) != 0
        || gX_Module_InfoName(-1) != NULL
        || gX_Module_InfoFlags(-1) != 0)
        errors++;
    if (doc) json_object_put(doc);
    remove((const char *)outBuf);

    if (gX_Agent_RunRuntime((const gX_I8 *)"editor.state", NULL,
            outBuf) != 0)
        errors++;
    doc = json_object_from_file((const char *)outBuf);
    if (!doc || !json_object_get_boolean(json_object_object_get(doc, "ok")))
        errors++;
    struct json_object *editorResult = doc
        ? json_object_object_get(doc, "result") : NULL;
    struct json_object *activeEditor = editorResult
        ? json_object_object_get(editorResult, "activeEditor") : NULL;
    struct json_object *editorFlags = editorResult
        ? json_object_object_get(editorResult, "flags") : NULL;
    struct json_object *editorModal = editorResult
        ? json_object_object_get(editorResult, "modal") : NULL;
    if (!editorResult
        || !json_object_object_has_key(editorResult, "runtimeActive")
        || !json_object_object_has_key(editorResult, "hostOpen")
        || !json_object_object_has_key(editorResult, "hostActive")
        || !json_object_object_has_key(editorResult, "sessionValid")
        || !json_object_object_has_key(editorResult, "escapeAvailable")
        || json_object_get_boolean(json_object_object_get(editorResult,
            "runtimeActive")) != 0
        || json_object_get_boolean(json_object_object_get(editorResult,
            "hostOpen")) != 0
        || json_object_get_boolean(json_object_object_get(editorResult,
            "hostActive")) != 0
        || json_object_get_boolean(json_object_object_get(editorResult,
            "sessionValid")) != 0
        || json_object_get_boolean(json_object_object_get(editorResult,
            "escapeAvailable")) != 1
        || !activeEditor
        || !json_object_object_has_key(activeEditor, "index")
        || json_object_get_int(json_object_object_get(activeEditor,
            "index")) != -1
        || !json_object_object_has_key(activeEditor, "id")
        || strcmp(json_object_get_string(json_object_object_get(
            activeEditor, "id")), "") != 0
        || !json_object_object_has_key(activeEditor, "name")
        || strcmp(json_object_get_string(json_object_object_get(
            activeEditor, "name")), "") != 0
        || !editorFlags
        || !json_object_object_has_key(editorFlags, "gfx")
        || json_object_get_boolean(json_object_object_get(editorFlags,
            "gfx")) != 0
        || !editorModal
        || !json_object_object_has_key(editorModal, "active")
        || !json_object_object_has_key(editorModal, "count")
        || !json_object_object_has_key(editorModal, "top")
        || json_object_get_boolean(json_object_object_get(editorModal,
            "active")) != 0
        || json_object_get_int(json_object_object_get(editorModal,
            "count")) != 0
        || strcmp(json_object_get_string(json_object_object_get(
            editorModal, "top")), "") != 0)
        errors++;
    if (doc) json_object_put(doc);
    remove((const char *)outBuf);

    if (!gX_EditorModal_Open((const gX_I8 *)"agent.modal",
            (const gX_I8 *)"Agent modal"))
        errors++;
    if (gX_Agent_RunRuntime((const gX_I8 *)"editor.state", NULL,
            outBuf) != 0)
        errors++;
    doc = json_object_from_file((const char *)outBuf);
    editorResult = doc ? json_object_object_get(doc, "result") : NULL;
    editorModal = editorResult
        ? json_object_object_get(editorResult, "modal") : NULL;
    if (!editorResult || !editorModal
        || !json_object_object_has_key(editorResult, "escapeAvailable")
        || json_object_get_boolean(json_object_object_get(editorResult,
            "escapeAvailable")) != 0
        || json_object_get_boolean(json_object_object_get(editorModal,
            "active")) != 1
        || json_object_get_int(json_object_object_get(editorModal,
            "count")) != 1
        || json_object_get_string(json_object_object_get(editorModal,
            "top")) == NULL
        || strcmp(json_object_get_string(json_object_object_get(editorModal,
            "top")), "agent.modal") != 0)
        errors++;
    gX_EditorModal_Close((const gX_I8 *)"agent.modal");
    if (doc) json_object_put(doc);
    remove((const char *)outBuf);

    {
        gX_ResourceSlot *slot =
            gX_ResourceSlot_Add(gX_DATATYPE_STRUCT_TEXTURE);
        if (!slot) {
            errors++;
        } else {
            static const char *rawNames[] = {
                "/private/secret.png",
                "C:private",
                "../escape.png",
                "file:///etc/passwd",
                "\\\\server\\share\\unc.png"
            };
            static const char *expected[] = {
                "secret.png", "<path>", "escape.png", "passwd", "unc.png"
            };
            gX_I32 entryIndexes[5] = {-1, -1, -1, -1, -1};
            gX_I1 setupOk = 1;
            for (gX_U32 i = 0; i < 5; i++) {
                gX_I0 *entry = gX_Heap_Add_FirstEmpty_NoPtr_GetIndex(
                    &slot->heap, &entryIndexes[i]);
                if (!entry || entryIndexes[i] < 0
                    || gX_Heap_SetFileName(&slot->heap,
                        (gX_U32)entryIndexes[i],
                        (const gX_I8 *)rawNames[i])) {
                    setupOk = 0;
                    break;
                }
            }
            if (setupOk && gX_Heap_SetFileName2(&slot->heap,
                    (gX_U32)entryIndexes[0],
                    (const gX_I8 *)"C:\\private\\secret2.frag"))
                setupOk = 0;
            if (!setupOk) {
                errors++;
            } else {
                slot->stale[entryIndexes[0]] = 1;
                if (gX_Agent_RunRuntime((const gX_I8 *)"resources", NULL,
                        outBuf) != 0)
                    errors++;
                doc = json_object_from_file((const char *)outBuf);
                struct json_object *res = doc
                    ? json_object_object_get(doc, "result") : NULL;
                struct json_object *slots = res
                    ? json_object_object_get(res, "slots") : NULL;
                gX_I1 found = 0;
                if (res
                    && json_object_object_has_key(res, "slots")
                    && json_object_object_has_key(res, "activeSlots")
                    && json_object_object_has_key(res, "maxSlots")
                    && json_object_get_int(json_object_object_get(res,
                        "maxSlots")) == GX_RESOURCE_SLOT_COUNT
                    && json_object_get_int(json_object_object_get(res,
                        "activeSlots")) >= 1
                    && slots
                    && json_object_get_type(slots) == json_type_array) {
                    size_t slotCount = json_object_array_length(slots);
                    for (size_t i = 0; i < slotCount; i++) {
                        struct json_object *entrySlot =
                            json_object_array_get_idx(slots, i);
                        const char *slotName = entrySlot
                            ? json_object_get_string(
                                json_object_object_get(entrySlot, "name"))
                            : NULL;
                        if (!slotName
                            || strcmp(slotName, "textureheap") != 0)
                            continue;
                        found = 1;
                        struct json_object *entries = json_object_object_get(
                            entrySlot, "entries");
                        if (!json_object_object_has_key(entrySlot, "index")
                            || !json_object_object_has_key(entrySlot,
                                "typeName")
                            || !json_object_object_has_key(entrySlot,
                                "directory")
                            || !json_object_object_has_key(entrySlot,
                                "blockSize")
                            || !json_object_object_has_key(entrySlot,
                                "capacity")
                            || !json_object_object_has_key(entrySlot,
                                "allocated")
                            || strcmp(json_object_get_string(
                                json_object_object_get(entrySlot,
                                    "typeName")), "STRUCT_TEXTURE") != 0
                            || strcmp(json_object_get_string(
                                json_object_object_get(entrySlot,
                                    "directory")),
                                "resources/texture/") != 0
                            || json_object_get_int(json_object_object_get(
                                entrySlot, "blockSize")) <= 0
                            || json_object_get_int(json_object_object_get(
                                entrySlot, "capacity")) <= 0
                            || json_object_get_int(json_object_object_get(
                                entrySlot, "allocated")) <= 0
                            || json_object_get_int(json_object_object_get(
                                entrySlot, "used")) != 5
                            || json_object_get_int(json_object_object_get(
                                entrySlot, "stale")) != 1
                            || !entries
                            || json_object_array_length(entries) != 5)
                            errors++;
                        if (entries
                            && json_object_array_length(entries) == 5) {
                            for (gX_U32 i = 0; i < 5; i++) {
                                struct json_object *item =
                                    json_object_array_get_idx(entries, i);
                                const char *name1 = item
                                    ? json_object_get_string(
                                        json_object_object_get(item,
                                            "fileName")) : NULL;
                                const char *name2 = item
                                    ? json_object_get_string(
                                        json_object_object_get(item,
                                            "fileName2")) : NULL;
                                gX_I1 stale = item && json_object_get_boolean(
                                    json_object_object_get(item, "stale"));
                                gX_I1 staleKey = item
                                    && json_object_object_has_key(item,
                                        "stale");
                                if (!item || !name1 || !name2
                                    || strcmp(name1, expected[i]) != 0
                                    || (i == 0
                                        ? strcmp(name2,
                                            "secret2.frag") != 0
                                        : name2[0] != '\0')
                                    || !staleKey || stale != (i == 0)) {
                                    errors++;
                                    break;
                                }
                            }
                        }
                        break;
                    }
                }
                if (!found) errors++;
                if (doc) json_object_put(doc);
                remove((const char *)outBuf);
            }
        }
        gX_ResourceManager_Unload();
        remove((const char *)outBuf);
    }
    return errors;
}

//[ai: idea=GX-I340] bounded structured command audit ring tests.
static gX_I1 gX_Tests_AgentAuditEntry(struct json_object *entry,
    const char *id, const char *command, const char *transport,
    const char *capability, const char *provider, gX_I1 readOnly,
    gX_I1 ok, const char *error, gX_I32 client)
{
    static const char *keys[] = {
        "seq", "frame", "client", "transport", "id", "command",
        "capability", "readOnly", "provider", "ok", "error"
    };
    static const char *forbidden[] = {
        "args", "message", "detail", "result", "path", "params"
    };
    if (!entry || json_object_get_type(entry) != json_type_object)
        return 0;
    for (size_t i = 0; i < sizeof(keys) / sizeof(keys[0]); i++) {
        if (!json_object_object_has_key(entry, keys[i])) return 0;
    }
    for (size_t i = 0; i < sizeof(forbidden) / sizeof(forbidden[0]); i++) {
        if (json_object_object_has_key(entry, forbidden[i])) return 0;
    }
    const char *gotId = json_object_get_string(
        json_object_object_get(entry, "id"));
    const char *gotCommand = json_object_get_string(
        json_object_object_get(entry, "command"));
    const char *gotTransport = json_object_get_string(
        json_object_object_get(entry, "transport"));
    const char *gotCapability = json_object_get_string(
        json_object_object_get(entry, "capability"));
    const char *gotProvider = json_object_get_string(
        json_object_object_get(entry, "provider"));
    const char *gotError = json_object_get_string(
        json_object_object_get(entry, "error"));
    if (!gotId || !gotCommand || !gotTransport || !gotCapability
        || !gotProvider || !gotError) return 0;
    return json_object_get_int64(json_object_object_get(entry, "seq")) > 0
        && json_object_get_int64(json_object_object_get(entry, "frame")) >= 0
        && json_object_get_int(json_object_object_get(entry, "client"))
            == client
        && strcmp(gotId, id) == 0
        && strcmp(gotCommand, command) == 0
        && strcmp(gotTransport, transport) == 0
        && strcmp(gotCapability, capability) == 0
        && strcmp(gotProvider, provider) == 0
        && json_object_get_boolean(json_object_object_get(entry, "readOnly"))
            == (readOnly ? 1 : 0)
        && json_object_get_boolean(json_object_object_get(entry, "ok"))
            == (ok ? 1 : 0)
        && strcmp(gotError, error) == 0;
}

static gX_I32 gX_Tests_AgentAudit(const gX_I8 *outBuf,
    const gX_I8 *fileBuf)
{
    gX_I32 errors = 0;
    struct json_object *doc = NULL;
    if (gX_Agent_SetCapability((const gX_I8 *)"observe") != 0)
        errors++;
    if (gX_Agent_RunRuntime((const gX_I8 *)"hello", NULL, outBuf) != 0)
        errors++;
    remove((const char *)outBuf);
    if (gX_Agent_RunRuntime((const gX_I8 *)"audit.recent", NULL,
            outBuf) != 0)
        errors++;
    doc = json_object_from_file((const char *)outBuf);
    struct json_object *result = doc
        ? json_object_object_get(doc, "result") : NULL;
    struct json_object *entries = result
        ? json_object_object_get(result, "entries") : NULL;
    if (!doc || !result || !entries
        || json_object_get_int(json_object_object_get(result, "capacity"))
            != GX_AGENT_AUDIT_CAPACITY
        || json_object_get_int(json_object_object_get(result, "count"))
            != (gX_I32)json_object_array_length(entries)) {
        errors++;
    } else {
        size_t count = json_object_array_length(entries);
        if (count == 0 || !gX_Tests_AgentAuditEntry(
                json_object_array_get_idx(entries, count - 1),
                "query", "hello", "cli-query", "observe", "builtin",
                1, 1, "", 0))
            errors++;
    }
    if (doc) json_object_put(doc);
    remove((const char *)outBuf);

    if (gX_Agent_RunRuntime((const gX_I8 *)"bogus", NULL, outBuf) != 1)
        errors++;
    remove((const char *)outBuf);
    if (gX_Agent_RunRuntime((const gX_I8 *)"audit.recent", NULL,
            outBuf) != 0)
        errors++;
    doc = json_object_from_file((const char *)outBuf);
    result = doc ? json_object_object_get(doc, "result") : NULL;
    entries = result ? json_object_object_get(result, "entries") : NULL;
    if (!entries || json_object_array_length(entries) == 0
        || !gX_Tests_AgentAuditEntry(
            json_object_array_get_idx(entries,
                json_object_array_length(entries) - 1),
            "query", "bogus", "cli-query", "observe", "builtin",
            0, 0, "unknown_command", 0))
        errors++;
    if (doc) json_object_put(doc);
    remove((const char *)outBuf);

    FILE *file = fopen((const char *)fileBuf, "wb");
    if (!file) {
        errors++;
    } else {
        fputs("{\"schema\":1,\"commands\":[{\"id\":\"a\","
            "\"command\":\"hello\",\"args\":{"
            "\"token\":\"AUDIT_ARGS_SECRET_7719\"}},"
            "{\"id\":\"deny\",\"command\":\"missing\",\"args\":{"
            "\"token\":\"AUDIT_ARGS_SECRET_7719\","
            "\"path\":\"AUDIT_PATH_SECRET_7719\"}}]}", file);
        fclose(file);
        remove((const char *)outBuf);
        if (gX_Agent_RunEarly(NULL, fileBuf, outBuf) != 1)
            errors++;
        remove((const char *)outBuf);
        if (gX_Agent_RunEarly((const gX_I8 *)"audit.recent", NULL,
                outBuf) != 0)
            errors++;
        doc = json_object_from_file((const char *)outBuf);
        result = doc ? json_object_object_get(doc, "result") : NULL;
        entries = result ? json_object_object_get(result, "entries") : NULL;
        if (!entries || json_object_array_length(entries) < 2
            || !gX_Tests_AgentAuditEntry(
                json_object_array_get_idx(entries,
                    json_object_array_length(entries) - 2),
                "a", "hello", "cli-command-file", "observe", "builtin",
                1, 1, "", 0)
            || !gX_Tests_AgentAuditEntry(
                json_object_array_get_idx(entries,
                    json_object_array_length(entries) - 1),
                "deny", "missing", "cli-command-file", "observe",
                "builtin", 0, 0, "unknown_command", 0))
            errors++;
        FILE *auditFile = fopen((const char *)outBuf, "rb");
        if (auditFile) {
            char text[32768];
            size_t got = fread(text, 1, sizeof(text) - 1, auditFile);
            fclose(auditFile);
            text[got] = '\0';
            if (got >= sizeof(text) - 1
                || strstr(text, "AUDIT_ARGS_SECRET_7719") != NULL
                || strstr(text, "AUDIT_PATH_SECRET_7719") != NULL)
                errors++;
        } else {
            errors++;
        }
        if (doc) json_object_put(doc);
        remove((const char *)outBuf);
    }
    remove((const char *)fileBuf);

    file = fopen((const char *)fileBuf, "wb");
    if (!file) {
        errors++;
    } else {
        gX_I32 batchCount = GX_AGENT_AUDIT_CAPACITY + 8;
        fputs("{\"schema\":1,\"commands\":[", file);
        for (gX_I32 i = 0; i < batchCount; i++) {
            if (i > 0) fputc(',', file);
            fprintf(file, "{\"id\":\"w%02d\",\"command\":\"hello\"}", i + 1);
        }
        fputs("]}", file);
        fclose(file);
        remove((const char *)outBuf);
        if (gX_Agent_RunEarly(NULL, fileBuf, outBuf) != 0)
            errors++;
        remove((const char *)outBuf);
        if (gX_Agent_RunEarly((const gX_I8 *)"audit.recent", NULL,
                outBuf) != 0)
            errors++;
        doc = json_object_from_file((const char *)outBuf);
        result = doc ? json_object_object_get(doc, "result") : NULL;
        entries = result ? json_object_object_get(result, "entries") : NULL;
        if (!doc || !result || !entries
            || json_object_get_int(json_object_object_get(result,
                "capacity")) != GX_AGENT_AUDIT_CAPACITY
            || json_object_get_int(json_object_object_get(result,
                "count")) != GX_AGENT_AUDIT_CAPACITY
            || json_object_array_length(entries) != GX_AGENT_AUDIT_CAPACITY) {
            errors++;
        } else {
            struct json_object *first =
                json_object_array_get_idx(entries, 0);
            struct json_object *last =
                json_object_array_get_idx(entries,
                    GX_AGENT_AUDIT_CAPACITY - 1);
            gX_I64 firstSeq = json_object_get_int64(
                json_object_object_get(first, "seq"));
            gX_I64 lastSeq = json_object_get_int64(
                json_object_object_get(last, "seq"));
            char firstId[16];
            char lastId[16];
            snprintf(firstId, sizeof(firstId), "w%02d",
                batchCount - GX_AGENT_AUDIT_CAPACITY + 1);
            snprintf(lastId, sizeof(lastId), "w%02d", batchCount);
            if (lastSeq - firstSeq != GX_AGENT_AUDIT_CAPACITY - 1
                || !gX_Tests_AgentAuditEntry(first, firstId, "hello",
                    "cli-command-file", "observe", "builtin",
                    1, 1, "", 0)
                || !gX_Tests_AgentAuditEntry(last, lastId, "hello",
                    "cli-command-file", "observe", "builtin",
                    1, 1, "", 0))
                errors++;
            for (gX_U32 i = 1; i < GX_AGENT_AUDIT_CAPACITY; i++) {
                gX_I64 prevSeq = json_object_get_int64(
                    json_object_object_get(
                        json_object_array_get_idx(entries, i - 1), "seq"));
                gX_I64 seq = json_object_get_int64(
                    json_object_object_get(
                        json_object_array_get_idx(entries, i), "seq"));
                if (seq != prevSeq + 1) {
                    errors++;
                    break;
                }
            }
        }
        if (doc) json_object_put(doc);
        remove((const char *)outBuf);
    }
    remove((const char *)fileBuf);
    return errors;
}

//[ai: idea=GX-I341] adds runtime modules early-defer coverage.
static gX_I32 gX_Tests_AgentProtocol(void)
{
    gX_I32 errors = 0;
    gX_I8 outBuf[160], fileBuf[160], missingBuf[160];
    gX_Tests_TempPath("agent_protocol.out.jsonl", outBuf, sizeof(outBuf));
    gX_Tests_TempPath("agent_protocol.json", fileBuf, sizeof(fileBuf));
    gX_Tests_TempPath("agent_protocol_missing.json", missingBuf,
        sizeof(missingBuf));
    remove((const char *)outBuf);
    remove((const char *)fileBuf);
    remove((const char *)missingBuf);

    if (gX_Agent_RunEarly((const gX_I8 *)"hello", NULL,
            (const gX_I8 *)outBuf) != 0)
        errors++;
    struct json_object *doc = json_object_from_file((const char *)outBuf);
    if (!doc || json_object_get_int(json_object_object_get(doc, "schema")) != 1
        || strcmp(json_object_get_string(json_object_object_get(doc, "id")),
            "query") != 0
        || !json_object_get_boolean(
            json_object_object_get(doc, "ok"))) {
        errors++;
    } else {
        struct json_object *result = json_object_object_get(doc, "result");
        struct json_object *engine = result
            ? json_object_object_get(result, "engine") : NULL;
        const char *version = engine
            ? json_object_get_string(json_object_object_get(engine,
                "version")) : NULL;
        const char *revision = engine
            ? json_object_get_string(json_object_object_get(engine,
                "revision")) : NULL;
        if (!version || !version[0] || !revision || !revision[0])
            errors++;
    }
    if (doc) json_object_put(doc);
    remove((const char *)outBuf);

    if (gX_Agent_RunEarly((const gX_I8 *)"state", NULL,
            (const gX_I8 *)outBuf) != GX_AGENT_DEFER)
        errors++;
    if (gX_Agent_RunEarly((const gX_I8 *)"resources", NULL,
            (const gX_I8 *)outBuf) != GX_AGENT_DEFER)
        errors++;
    if (gX_Agent_RunEarly((const gX_I8 *)"editor.state", NULL,
            (const gX_I8 *)outBuf) != GX_AGENT_DEFER)
        errors++;
    if (gX_Agent_RunEarly((const gX_I8 *)"modules", NULL,
            (const gX_I8 *)outBuf) != GX_AGENT_DEFER)
        errors++;
    FILE *deferredFile = fopen((const char *)outBuf, "rb");
    if (deferredFile) {
        errors++;
        fclose(deferredFile);
    }
    if (gX_Agent_RunEarly((const gX_I8 *)"bogus", NULL,
            (const gX_I8 *)outBuf) != 1)
        errors++;
    doc = json_object_from_file((const char *)outBuf);
    struct json_object *err = doc
        ? json_object_object_get(doc, "error") : NULL;
    if (!doc || json_object_get_boolean(
            json_object_object_get(doc, "ok"))
        || !err || strcmp(json_object_get_string(
            json_object_object_get(err, "code")), "unknown_command") != 0)
        errors++;
    if (doc) json_object_put(doc);
    remove((const char *)outBuf);

    if (gX_Agent_RunEarly(NULL, (const gX_I8 *)missingBuf,
            (const gX_I8 *)outBuf) != 1)
        errors++;
    doc = json_object_from_file((const char *)outBuf);
    err = doc ? json_object_object_get(doc, "error") : NULL;
    if (!doc || !err || strcmp(json_object_get_string(
            json_object_object_get(err, "code")), "invalid_file") != 0)
        errors++;
    if (doc) json_object_put(doc);
    remove((const char *)outBuf);

    FILE *f = fopen((const char *)fileBuf, "wb");
    if (!f) {
        errors++;
    } else {
        fputs("{\"schema\":1,\"commands\":[{\"id\":\"one\","
            "\"command\":\"hello\"},{\"id\":\"two\","
            "\"command\":\"state\"}]}", f);
        fclose(f);
        if (gX_Agent_RunEarly(NULL, (const gX_I8 *)fileBuf,
                (const gX_I8 *)outBuf) != GX_AGENT_DEFER)
            errors++;
    }
    remove((const char *)fileBuf);

    f = fopen((const char *)fileBuf, "wb");
    if (!f) {
        errors++;
    } else {
        fputs("{\"schema\":1,\"commands\":[{\"id\":\"one\","
            "\"command\":\"hello\"},{\"id\":\"bad\","
            "\"command\":\"missing\"}]}", f);
        fclose(f);
        if (gX_Agent_RunEarly(NULL, (const gX_I8 *)fileBuf,
                (const gX_I8 *)outBuf) != 1)
            errors++;
        f = fopen((const char *)outBuf, "rb");
        if (!f) {
            errors++;
        } else {
            char text[2048];
            size_t got = fread(text, 1, sizeof(text) - 1, f);
            fclose(f);
            text[got] = '\0';
            if (strstr(text, "\"id\":\"one\"") == NULL
                || strstr(text, "\"id\":\"bad\"") == NULL
                || strstr(text, "unknown_command") == NULL
                || strchr(text, '\n') == NULL)
                errors++;
        }
    }
    remove((const char *)fileBuf);
    remove((const char *)outBuf);

    if (gX_Agent_RunRuntime((const gX_I8 *)"state", NULL,
            (const gX_I8 *)outBuf) != 0)
        errors++;
    doc = json_object_from_file((const char *)outBuf);
    if (!doc || !json_object_get_boolean(
            json_object_object_get(doc, "ok"))
        || json_object_object_get(doc, "result") == NULL)
        errors++;
    if (doc) json_object_put(doc);
    remove((const char *)outBuf);

    errors += gX_Tests_AgentObserveQueries(outBuf);

    errors += gX_Tests_AgentBatchError(fileBuf, outBuf,
        "{\"schema\":1,\"commands\":[{\"command\":\"hello\","
        "\"args\":null}]}", "invalid_schema");
    errors += gX_Tests_AgentBatchError(fileBuf, outBuf,
        "{\"schema\":null,\"commands\":[{\"command\":\"hello\"}]}",
        "invalid_schema");
    errors += gX_Tests_AgentBatchError(fileBuf, outBuf,
        "{\"schema\":1,\"commands\":[{\"command\":"
        "\"hello\\u0000x\"}]}", "invalid_json");

    {
        gX_U32 savedCount = gX_LogState.historyCount;
        gX_I8 savedHistory[MAX_HISTORY][256];
        memcpy(savedHistory, gX_LogState.history, sizeof(savedHistory));
        for (gX_I32 i = 1; i <= 20; i++)
            gX_TraceLog(gX_LOG_WARNING, "AGENT_HISTORY_%03d", i);
        gX_I1 historyCaptured = 0;
        {
            gX_U32 count = gX_LogState.historyCount;
            if (count > MAX_HISTORY) count = MAX_HISTORY;
            if (count > 0 && strstr((const char *)
                    gX_LogState.history[count - 1],
                    "AGENT_HISTORY_020") != NULL)
                historyCaptured = 1;
        }
        if (gX_Agent_RunRuntime((const gX_I8 *)"logs.recent", NULL,
                (const gX_I8 *)outBuf) != 0)
            errors++;
        doc = json_object_from_file((const char *)outBuf);
        struct json_object *result = doc
            ? json_object_object_get(doc, "result") : NULL;
        struct json_object *lines = result
            ? json_object_object_get(result, "lines") : NULL;
        if (historyCaptured) {
            if (!lines || json_object_array_length(lines) != MAX_HISTORY
                || json_object_get_int(json_object_object_get(result, "count"))
                    != (gX_I32)MAX_HISTORY) {
                errors++;
            } else {
                const char *oldest = json_object_get_string(
                    json_object_array_get_idx(lines, 0));
                const char *newest = json_object_get_string(
                    json_object_array_get_idx(lines, MAX_HISTORY - 1));
                char expectedOldest[32];
                snprintf(expectedOldest, sizeof(expectedOldest),
                    "AGENT_HISTORY_%03d", 20 - MAX_HISTORY + 1);
                if (!oldest || !newest
                    || strstr(oldest, expectedOldest) == NULL
                    || strstr(newest, "AGENT_HISTORY_020") == NULL)
                    errors++;
            }
        } else if (!result || !lines) {
            errors++;
        }
        if (doc) json_object_put(doc);
        remove((const char *)outBuf);
        gX_LogState.historyCount = savedCount;
        memcpy(gX_LogState.history, savedHistory, sizeof(savedHistory));
    }

    {
        static const char *volumeKeys[] = {
            "musicVolume", "sfxVolume", "synthVolume"
        };
        for (size_t k = 0; k < sizeof(volumeKeys) / sizeof(volumeKeys[0]);
             k++) {
            gX_I1 found = 0;
            for (gX_U32 i = 0; i < gX_Settings_FieldCount(); i++) {
                const gX_Settings_FieldInfo *field = gX_Settings_FieldAt(i);
                if (field
                    && strcmp((const char *)field->key,
                        volumeKeys[k]) == 0) {
                    found = 1;
                    if (field->minimum != 0.0f || field->maximum != 1.0f)
                        errors++;
                }
            }
            if (!found) errors++;
        }
    }

    if (gX_Agent_SetCapability((const gX_I8 *)"bogus") == 0)
        errors++;
    if (gX_Agent_SetCapability((const gX_I8 *)"author") != 0)
        errors++;
    if (gX_Agent_RunRuntime((const gX_I8 *)"scene.switch", NULL,
            (const gX_I8 *)outBuf) != 1)
        errors++;
    doc = json_object_from_file((const char *)outBuf);
    err = doc ? json_object_object_get(doc, "error") : NULL;
    if (!doc || !err || strcmp(json_object_get_string(
            json_object_object_get(err, "code")), "channel_required") != 0)
        errors++;
    if (doc) json_object_put(doc);
    remove((const char *)outBuf);

    if (gX_Agent_SetCapability((const gX_I8 *)"observe") != 0)
        errors++;
    if (gX_Agent_RunRuntime((const gX_I8 *)"scene.switch", NULL,
            (const gX_I8 *)outBuf) != 1)
        errors++;
    doc = json_object_from_file((const char *)outBuf);
    err = doc ? json_object_object_get(doc, "error") : NULL;
    if (!doc || !err || strcmp(json_object_get_string(
            json_object_object_get(err, "code")), "capability_denied") != 0)
        errors++;
    if (doc) json_object_put(doc);
    remove((const char *)outBuf);

    errors += gX_Tests_AgentAudit(outBuf, fileBuf);
    errors += gX_Tests_AgentLocalReject();

    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "AGENT PROTOCOL tests: all passed");
    return errors;
}

//[ai: idea=GX-I269] Normal C test registration: keep subsystem suites beside
//    their owners where possible, declare them above and accumulate their
//    results in gX_Tests below; the Lean branch above is only a stub.
gX_I32 gX_Tests(gX_I0);
//ai: allocator regression failures participate in the test-only admission verdict.
gX_I32 gX_Tests(gX_I0) {
    gX_I32 errors = 0;
    
    errors += gX_Alloc_Tests();
    errors += gX_Tests_PlatformRealPath();
    errors += gX_Tests_CommonReuse();
    errors += gX_Tests_AgentProtocol();
    errors += gX_Tests_ScreenshotPath();
#if gX_ENABLE_RENDERER == 1
    errors += gX_Tests_RHIErrorCodes();
    errors += gX_Tests_RHIMatrixLayout();
#endif
    errors += gX_Msg_Tests();
    errors += gX_HashMap_Tests();
    errors += gX_RHI_EventLog_Tests();
    errors += gX_Tests_Profiler();
    errors += gX_Tests_SettingsUI();
    errors += gX_Tests_Hardware();
    errors += gX_Tests_Polisher();
    errors += gX_Tests_Math();
    errors += gX_Tests_Input();
    errors += gX_Tests_Input_Transitions();
    errors += gX_Tests_SettingsBindings();
    errors += gX_Tests_GUI_SettingsLifecycle();
    errors += gX_Tests_CursorOwnership();
    errors += gX_Tests_JSON();
    errors += gX_Tests_ResourceAdmission();
    errors += gX_Tests_ShaderCompiler();
    errors += gX_Tests_ShaderPreprocess();
    errors += gX_Tests_GUI_ShaderLifetime();
    errors += gX_Tests_GUI_ResourceLifetime();
    errors += gX_Tests_ModelObjParse();
    errors += gX_Tests_ModelAsyncOwnership();
    errors += gX_Tests_DirectoryLoopGuard();
#if gX_ENABLE_RENDERER == 1
    errors += gX_Tests_GLTFConfinement();
#endif
    errors += gX_Tests_ShaderCompilerBounds();
    errors += gX_Tests_ShaderWatchDependencies();
    errors += gX_Tests_MeshTangents();
    errors += gX_Tests_Threading();
    errors += gX_Tests_SkinUploadClamp();
    errors += gX_Tests_DevCubePhase();
    //ai: screen-color-code round trip (no display, GPU or camera device).
    errors += gX_Tests_ColorCode();
    //ai: physics wrapper integration (skips when ODE is unavailable)
    errors += gX_Tests_Physics();
    //ai: toolgun mode state (the shared editor crosshair/tool framework)
    errors += gX_Tests_Toolgun();
    //ai: synth offline-render suite (no audio device needed)
    errors += gX_Tests_Synth();
    //ai: SFX wave synthesis / mixer buses / reverb core (no audio device)
    errors += gX_Tests_AudioSFX();
    //ai: OPX 8-operator FM engine (offline render core, no audio device)
    errors += gX_Tests_OPX();
    //ai: PAD layered ensemble engine (offline render core, no audio device)
    errors += gX_Tests_Pad();
    //ai: shared filter core + master filter (no audio device)
    errors += gX_Tests_AudioFilter();
#if gX_ENABLE_RENDERER == 1
    errors += gX_Tests_Background();
    errors += gX_Tests_Sky();
    errors += gX_Tests_Raymarch();
    errors += gX_Tests_TextWriter();
    errors += gX_Tests_PostProcess();
    errors += gX_Tests_Battle();
    errors += gX_Tests_ScenePhysics();
    errors += gX_Tests_SceneImpactSound();
    errors += gX_Tests_SceneSynthVis();
    errors += gX_Tests_FeatureManifest();
    errors += gX_Tests_Renderer_SceneTransition();
    errors += gX_Tests_TemporalHistory();
    errors += gX_Tests_TAA();
    errors += gX_Tests_TexturePath();
    errors += gX_Tests_TextureRegistry();
    errors += gX_Tests_ColorDecodeContract();
    errors += gX_Tests_AlbedoBlackContract();
    errors += gX_Tests_LightOrbit();
    errors += gX_Tests_ViewEffect();
    errors += gX_Tests_LightingModel();
    errors += gX_Tests_LightBounds();
    errors += gX_Tests_CapabilityAdmission();
    errors += gX_Tests_GLBWriterOverflow();
    errors += gX_Tests_LimitsFailureSafety();
#endif
    errors += gX_Tests_Wrap();
    errors += gX_Tests_TextEllipsis();
    errors += gX_Tests_GUI_TextLayout();
    errors += gX_Tests_TextInput();
    errors += gX_Tests_CSS_Cascade();
    errors += gX_Tests_CSS_Overflow();
    errors += gX_Tests_CanvasTransform();
    errors += gX_Tests_Drawing_BackendMatrixSync();
    errors += gX_Tests_StyleReload();
    errors += gX_Tests_StyleRoundTrip();
    errors += gX_Tests_GUIReloadIsolation();
    errors += gX_Tests_CSS_Reload();
    errors += gX_Tests_ThemeSaveBaseline();
    errors += gX_Tests_ThemeOpenIdentity();
    errors += gX_Tests_GUI_CoreAudit();
    errors += gX_Tests_GUI_Interaction();
    errors += gX_Tests_GUI_TitleKeyboardBack();
    errors += gX_Tests_GUI_Dialog();
    errors += gX_Tests_GUI_Transition();
    errors += gX_Tests_GUI_AuditCoverage();
    errors += gX_Tests_GUI_AuditResiduals();
    errors += gX_Tests_GUI_FocusModalResiduals();
    errors += gX_Tests_GUI_ClipPicking();
    errors += gX_Tests_GUI_ScrollRegistry();
#if gX_ENABLE_RENDERER == 1
    errors += gX_Tests_GUI_RendererDirectOrder();
#endif
    errors += gX_Tests_GUI_CallbackContext();
    errors += gX_Tests_GUI_CallbackRebuild();
    errors += gX_Tests_GUI_ElementGeneration();
    errors += gX_Tests_GUI_EditorIdentity();
    errors += gX_Tests_GUI_TemplateSafety();
    errors += gX_Tests_GUI_LabOwnership();
    errors += gX_Tests_GUI_SdfUnloadOrder();
    errors += gX_Tests_GUI_MenuFade();
    errors += gX_Tests_GUI_ThemLabSamples();
    errors += gX_Tests_GUI_EditorList();
    errors += gX_Tests_GUI_EditorSync();
    errors += gX_Tests_GUI_DirectionalParity();
    errors += gX_Tests_GUI_TypographyTokens();
    errors += gX_Tests_GUI_SpacingRhythm();
    errors += gX_Tests_GUI_RegistryHardening();
    errors += gX_Tests_GUI_GuiTesterWitness();
    errors += gX_Tests_GUI_LowLevelHighs();
    errors += gX_Tests_GUI_LowLevelMediums();
    errors += gX_Tests_GUI_SliderTransform();
    errors += gX_Tests_GUI_SettingsDirtyTracking();
    errors += gX_Tests_GUI_SettingsRefresh();
    errors += gX_Tests_GUI_VisualPolish();
    errors += gX_Tests_GUI_AuditPolish();
    errors += gX_Tests_GUI_CurrentAuditPolish();
    errors += gX_Tests_GUI_CanvasFixtures();
    errors += gX_Tests_GUI_OverlayComposition();
    errors += gX_Tests_EditorCommands();
    errors += gX_Tests_EditorDocuments();
    errors += gX_Tests_EditorSession();
    errors += gX_Tests_ScrollMath();
    errors += gX_Tests_Layout();
    errors += gX_Tests_GUI_LayoutPrePick();
    //opencode: targeted GUI audit regressions stay in the headless test gate.
    errors += gX_Tests_GUI_DockResize();
    errors += gX_Tests_GUI_ModalCanvasRemoval();
    errors += gX_Tests_GUI_MarkupRegressions();
    errors += gX_Tests_GUI_MarkupRecursiveCleanup();
    errors += gX_Tests_GUI_MarkupOwnership();
    errors += gX_Tests_GUI_MarkupValidation();
    errors += gX_Tests_GUI_WMResize();
    errors += gX_Tests_GUI_ViewportOrigin();
    errors += gX_Tests_CameraPointerContract();
    gX_I32 imguiInputErrors = gX_Tools_Editor_TestInputCapture();
    if (imguiInputErrors == 0)
        gX_TraceLog(gX_LOG_INFO, "GUI IMGUI input tests: all passed");
    else
        gX_TraceLog(gX_LOG_INFO, "GUI IMGUI input tests: %d errors", imguiInputErrors);
    errors += imguiInputErrors;
    //opencode: editor snapshot round-trip (canvas -> markup -> rebuild).
    gX_I32 snapshotErrors = gX_Tools_Editor_TestSnapshotRoundTrip();
    if (snapshotErrors != 0)
        gX_TraceLog(gX_LOG_INFO, "GUI SNAPSHOT roundtrip tests: %d errors", snapshotErrors);
    errors += snapshotErrors;
    gX_I32 historyErrors = gX_Tools_Editor_TestHistoryIsolation();
    if (historyErrors != 0)
        gX_TraceLog(gX_LOG_INFO, "EDITOR HISTORY ISOLATION tests: %d errors", historyErrors);
    errors += historyErrors;
    gX_I32 saveErrors = gX_Tools_Editor_TestSaveIsolation();
    if (saveErrors != 0)
        gX_TraceLog(gX_LOG_INFO, "EDITOR SAVE ISOLATION tests: %d errors", saveErrors);
    errors += saveErrors;
    gX_I32 lifecycleErrors = gX_Tools_Editor_TestElementLifecycle();
    if (lifecycleErrors != 0)
        gX_TraceLog(gX_LOG_INFO, "EDITOR LIFECYCLE tests: %d errors", lifecycleErrors);
    errors += lifecycleErrors;
    gX_I32 retargetErrors = gX_Tools_Editor_TestRetargetIsolation();
    if (retargetErrors != 0)
        gX_TraceLog(gX_LOG_INFO, "EDITOR RETARGET ISOLATION tests: %d errors", retargetErrors);
    errors += retargetErrors;
    gX_I32 transformErrors = gX_Tools_Editor_TestTransformAlignment();
    if (transformErrors != 0)
        gX_TraceLog(gX_LOG_INFO, "EDITOR TRANSFORM ALIGNMENT tests: %d errors", transformErrors);
    errors += transformErrors;
    gX_I32 reloadCaptureErrors = gX_Tools_Editor_TestReloadCapture();
    if (reloadCaptureErrors != 0)
        gX_TraceLog(gX_LOG_INFO, "EDITOR RELOAD CAPTURE tests: %d errors", reloadCaptureErrors);
    errors += reloadCaptureErrors;
    
    /*gX_Heap testHeap = { 0 };
    gX_Heap_Tests(&testHeap);*/
    
    return errors;
}
#endif //GX_LEAN_RELEASE
