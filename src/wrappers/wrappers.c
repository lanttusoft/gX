/**********************************************************************************************
* 
*   [wrappers/wrappers.c]
*   Uses borrowed code from: raylib v5.x
*   All instances are marked with respective labels
*
*   Copyright (c) 2025-2026 lanttu, opencode
* 
*   [raylib]
*   LICENSE: zlib/libpng
*
*   raylib is licensed under an unmodified zlib/libpng license, which is an OSI-certified,
*   BSD-like license that allows static linking with closed source software:
*
*   Copyright (c) 2013-2023 Ramon Santamaria (@raysan5)
*
*   This software is provided "as-is", without any express or implied warranty. In no event
*   will the authors be held liable for any damages arising from the use of this software.
*
*   Permission is granted to anyone to use this software for any purpose, including commercial
*   applications, and to alter it and redistribute it freely, subject to the following restrictions:
*
*     1. The origin of this software must not be misrepresented; you must not claim that you
*     wrote the original software. If you use this software in a product, an acknowledgment
*     in the product documentation would be appreciated but is not required.
*
*     2. Altered source versions must be plainly marked as such, and must not be misrepresented
*     as being the original software.
*
*     3. This notice may not be removed or altered from any source distribution.
*
**********************************************************************************************/
//lanttu: original wrapper for raylib backend init/shutdown/FPS/volume/screenshot
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>

#include "wrappers_header.h"
#include "wrappers.h"
#include "../main.h"
#include "../common/platform.h"
//ai: register the context backend's extension resolver after window creation.
#include "../rhi/rhi_bindless.h"
//[ai: idea=GX-I349] install the coherent active-program observer seam.
#include "../rhi/rhi.h"

//opencode: GX — simple timer-based frame time using clock_gettime
static gX_F64 gX_Time_GetSeconds(gX_I0) {
    return gX_Platform_MonotonicSeconds();
}

gX_I32 exitKey;

//[ai: idea=GX-I301, reason="report the requested desktop context before creation"]
#if !defined(GX_GLES)
static gX_I0 gX_Backend_RequestedContext(gX_I8 *out, gX_U32 size)
{
    const gX_I8 *gl43 = getenv("GX_GL43_CONTEXT");
    const gX_I8 *gl30 = getenv("GX_GL30_CONTEXT");
    const gX_I8 *gl31 = getenv("GX_GL31_CONTEXT");
    const gX_I8 *gl32 = getenv("GX_GL32_CONTEXT");
    gX_I32 major = 3;
    gX_I32 minor = 3;
    const gX_I8 *profile = "core";
    gX_I32 api = rlGetVersion();
    if (api == RL_OPENGL_43) {
        major = 4;
        minor = 3;
    } else if (api == RL_OPENGL_21) {
        major = 2;
        minor = 1;
        profile = "any";
    } else if (api == RL_OPENGL_11) {
        major = 1;
        minor = 1;
        profile = "any";
    }
    if (gl43 && gl43[0] && gl43[0] != '0') {
        major = 4;
        minor = 3;
        profile = "core";
    } else if (gl30 && gl30[0] && gl30[0] != '0') {
        major = 3;
        minor = 0;
        profile = "any";
    } else if (gl31 && gl31[0] && gl31[0] != '0') {
        major = 3;
        minor = 1;
        profile = "any";
    } else if (gl32 && gl32[0] && gl32[0] != '0') {
        major = 3;
        minor = 2;
        profile = "any";
    }
    snprintf((char *)out, size, "desktop OpenGL %d.%d %s",
        (int)major, (int)minor, (const char *)profile);
}
#endif

//[ai: idea=GX-I349] install/clear the coherent active-program observer with the context.
gX_I32 gX_Backend_Load(gX_U32 width, gX_U32 height, const gX_I8 *name) {
    GX_WRAPPER_BACKEND_PROLOGUE
    gX_I8 requested[64] = {0};
    //ai: GX-I116 K2 — deterministic CPU-only failure control for the startup
    //    unwind gate. It must fail before InitWindow creates anything.
    if (getenv("GX_FORCE_BACKEND_FAIL")) {
        gX_TraceLog_WRAPPERS(gX_LOG_ERROR,
            "Backend: forced failure (GX_FORCE_BACKEND_FAIL); skipping InitWindow");
        return 1;
    }
#if defined(GX_GLES)
    //ai: GX-I171 P0 — a windowed ES context reset the KWin compositor on the
    //    local NVIDIA/Xwayland host. GLES is headless-only until a context
    //    path is proven not to affect the host; the RHI fixture runs on an
    //    EGL surfaceless Mesa software context.
    gX_TraceLog_WRAPPERS(gX_LOG_ERROR,
        "Backend: windowed GLES is disabled (P0 external-effect guard); use the headless rhi-gles fixture");
    return 1;
#else
    gX_Backend_RequestedContext(requested, sizeof(requested));
#endif
    gX_TraceLog_WRAPPERS(gX_LOG_NOTICE,
        "Backend: InitWindow(%ux%u, \"%s\") requesting %s",
        width, height, name ? name : "", requested);
    SetTraceLogCallback(gX_TraceLog_Print);
    //ai: public-beta UI is locked to its design resolution until the A2 reflow
    //    lands; arbitrary aspect resizing mixes logical canvas and live text space.
    maindata.configFlags &= ~(gX_U32)0x00000004;
    SetConfigFlags((unsigned int)maindata.configFlags);
    InitWindow((gX_I32)width,(gX_I32)height,(const char*)name);
    if (!IsWindowReady()) {
        gX_TraceLog_WRAPPERS(gX_LOG_ERROR,
            "Backend: InitWindow failed: %s unavailable (see preceding GLFW error for driver detail)",
            requested);
        gX_TraceLog_WRAPPERS(gX_LOG_ERROR,
            "Backend: check the graphical session and active OpenGL driver; CPU tests: --test-only");
        return 1;
    }
    SetWindowMinSize(320, 240);
    gX_RHI_SetProcAddressFn((gX_RHI_ProcAddressFn)raylib_GetProcAddress());
    rlSetProgramUseCallback(gX_RHI_Shader_NotifyProgramUse);
    gX_RHI_Shader_EnableProgramObserver(1);
    GX_WRAPPER_BACKEND_EPILOGUE
    return 0;
}

gX_I0 gX_Backend_Unload(gX_I0) {
    GX_WRAPPER_BACKEND_PROLOGUE
    rlSetProgramUseCallback(NULL);
    gX_RHI_Shader_EnableProgramObserver(0);
    CloseWindow();
    GX_WRAPPER_BACKEND_EPILOGUE
}

gX_I32 gX_BackendAudio_Load(gX_I0) {
    GX_WRAPPER_BACKEND_PROLOGUE
    InitAudioDevice();
    if (!IsAudioDeviceReady()) {
        gX_TraceLog_WRAPPERS(gX_LOG_WARNING,
            "Backend: audio device unavailable — continuing without it");
        return 1;
    }
    GX_WRAPPER_BACKEND_EPILOGUE
    return 0;
}

gX_I0 gX_BackendAudio_Unload(gX_I0) {
    GX_WRAPPER_BACKEND_PROLOGUE
    CloseAudioDevice();
    GX_WRAPPER_BACKEND_EPILOGUE
}

gX_I32 gX_Backend_RerouteLogtype(gX_I32 logType) {
    switch (logType) {
        case LOG_NONE:      { return gX_LOG_NONE;       break; }
        case LOG_FATAL:     { return gX_LOG_FATAL;      break; }
        case LOG_ERROR:     { return gX_LOG_ERROR;      break; }
        case LOG_WARNING:   { return gX_LOG_WARNING;    break; }
        case LOG_INFO:      { return gX_LOG_INFO;       break; }
        case LOG_DEBUG:     { return gX_LOG_DEBUG;      break; }
        case LOG_TRACE:     { return gX_LOG_TRACE;      break; }
        case LOG_ALL:       { return gX_LOG_ALL;        break; }
        default: break;
    }
    return logType;
}

gX_I0 gX_TargetFPS_Set(gX_F32 fps) {
    SetTargetFPS((gX_I32)fps);
}

//ai: console playback sets this only around the simulation block; UI, OSD and
//   audio continue to read the real backend clock.
static gX_I1 gx_frameTimeSimulationActive = 0;
static gX_F64 gx_frameTimeSimulation = 0.0;

gX_I0 gX_FrameTime_SetSimulationOverride(gX_F64 dt) {
    if (dt < 0.0) dt = 0.0;
    gx_frameTimeSimulation = dt;
    gx_frameTimeSimulationActive = 1;
}

gX_I0 gX_FrameTime_ClearSimulationOverride(gX_I0) {
    gx_frameTimeSimulationActive = 0;
}

#ifndef GX_LEAN_RELEASE
//[ai: idea=GX-I344] headless precondition witness for scoped simulation-clock fixtures.
gX_I1 gX_FrameTime_TestSimulationActive(gX_I0) {
    return gx_frameTimeSimulationActive;
}
#endif

//[ai: idea=GX-I349] cache the parsed fixed-frame override once per process.
typedef struct FrameTimeEnv
{
    gX_I1 fixedReady;
    gX_I1 fixedValid;
    gX_F64 fixedDt;
} FrameTimeEnv;

static FrameTimeEnv frameTimeEnv;

static gX_F64 FrameTime_FixedDt(gX_I0)
{
    if (!frameTimeEnv.fixedReady)
    {
        const char *fixed = getenv("GX_FIXED_DT");
        frameTimeEnv.fixedReady = 1;
        if (fixed && fixed[0])
        {
            char *end = NULL;
            gX_F64 dt = strtod(fixed, &end);
            if (end != fixed && dt > 0.0)
            {
                frameTimeEnv.fixedValid = 1;
                frameTimeEnv.fixedDt = dt;
            }
        }
    }
    return frameTimeEnv.fixedValid ? frameTimeEnv.fixedDt : 0.0;
}

//opencode: deterministic capture hook — GX_FIXED_DT overrides the backend
//   frame clock without changing normal runtime timing.
gX_F64 gX_FrameTime_Get(gX_I0) {
    if (gx_frameTimeSimulationActive) return gx_frameTimeSimulation;
    gX_F64 fixed = FrameTime_FixedDt();
    if (fixed > 0.0) return fixed;
    return GetFrameTime();
}

gX_I0 gX_MasterVolume_Set(gX_F32 volume) {
    SetMasterVolume(volume);
}

//opencode: release follow-up — best-effort mkdir -p for the capture parent
//   (fresh tarball extracts have no screenshot/ dir; ExportImage failed
//   silently). Warns instead of dropping errors.
static gX_I0 gX_MakeParentDirs(const gX_I8 *path)
{
    gX_I8 buf[512];
    gX_I32 len = 0;
    gX_I32 i = 0;
    if (!path)
    {
        return;
    }
    len = (gX_I32)strlen((const char *)path);
    if ((len <= 0) || (len >= 511))
    {
        return;
    }
    memcpy(buf, path, (gX_U64)len + 1);
    for (i = 1; i < len; i++)
    {
        if (buf[i] == '/')
        {
            buf[i] = '\0';
            if ((gX_Platform_MakeDirectory(buf) != 0) && (errno != EEXIST))
            {
                gX_TraceLog_WRAPPERS(gX_LOG_WARNING, "Screenshot: mkdir failed for %s", buf);
                return;
            }
            buf[i] = '/';
        }
    }
}

gX_I1 gX_TakeScreenShot(const gX_I8 *fileName) {
    Image img = LoadImageFromScreen();
    gX_MakeParentDirs(fileName);
    gX_I1 exported = ExportImage(img, fileName) ? 1 : 0;
    if (!exported)
    {
        gX_TraceLog_WRAPPERS(gX_LOG_WARNING, "Screenshot: export failed for %s", fileName ? fileName : (const gX_I8 *)"(null)");
    }
    else
    {
        gX_TraceLog_WRAPPERS(gX_LOG_NOTICE,
            "SCREENSHOT_FILE: path=%s size=%dx%d accepted=1",
            fileName, img.width, img.height);
    }
    UnloadImage(img);
    return exported;
}
