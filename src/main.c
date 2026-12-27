/**********************************************************************************************
*
*   [gX: src/main.c]
*   gX — a game engine
*
*   Copyright (c) 2025-2026 lanttu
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


#include <signal.h>
#include <stdlib.h>
#include <string.h>
#include <limits.h>

#include "main.h"
#include "common/types.h"
#include "common/alloc.h"
#include "common/debug.h"
#include "common/color_code.h"
#include "common/platform.h"

#include "module/module.h"
#ifndef GX_LEAN_RELEASE
#include "tools/agent/agent_protocol.h"
#endif

#include <stdio.h>
#include "common/log.h"
#include "camera.h"
#include "input.h"

extern gX_I32 gX_Parse( int argc, char **argv);
extern gX_I32 gX_Tests( gX_I0);
extern gX_I32 gX_Load(  gX_I0);
extern gX_I32 gX_Unload(gX_I0);
extern gX_I32 gX_Loop(  gX_I0);

gX_MainData maindata;

#if gX_ENABLE_RENDERER == 1
#endif //gX_ENABLE_RENDERER

#ifndef GX_LEAN_RELEASE
//[ai: idea=GX-I338] path allocations owned by agent CLI modes.
static gX_I0 gX_Main_AgentFreePaths(gX_I0)
{
    if (arguments.agentFilePath)
    {
        gX_Free((gX_I0 *)arguments.agentFilePath);
        arguments.agentFilePath = NULL;
    }
    if (arguments.agentOutputPath)
    {
        gX_Free((gX_I0 *)arguments.agentOutputPath);
        arguments.agentOutputPath = NULL;
    }
    if (arguments.agentSocketPath)
    {
        gX_Free((gX_I0 *)arguments.agentSocketPath);
        arguments.agentSocketPath = NULL;
    }
}

static gX_I0 gX_Main_AgentApplyCapability(gX_I0)
{
    if (arguments.hasAgentCapability)
        gX_Agent_SetCapability((const gX_I8 *)(
            arguments.agentCapabilityAuthor ? "author" : "observe"));
}
#endif

//ai: make the executable relocatable when launched outside the repository root.
//   Paths such as resources/ are intentionally relative to the project root;
//   resolve that root from /proc/self/exe before settings/tests touch them.
static gX_I1 gX_Main_HasResources(const gX_I8 *root) {
    gX_I8 probe[PATH_MAX];
    if (snprintf(probe, sizeof(probe), "%s/resources", root) >= (gX_I32)sizeof(probe))
        return false;
    return access(probe, R_OK | X_OK) == 0;
}

static gX_I0 gX_Main_ResolveResourceRoot(const gX_I8 *argv0) {
    gX_I8 exe[PATH_MAX];
    gX_I8 base[PATH_MAX];
    ssize_t len;
    gX_I32 level;

    if (gX_Main_HasResources(".")) return;

    len = gX_Platform_ExecutablePath(exe, (gX_U32)sizeof(exe));
    if (len <= 0) {
        if (!argv0 || !argv0[0]) return;
        len = (ssize_t)strlen(argv0);
        if (len >= (ssize_t)sizeof(exe)) return;
        memcpy(exe, argv0, (size_t)len);
        exe[len] = '\0';
    } else {
        exe[len] = '\0';
    }

    for (level = 1; level <= 4; level++) {
        gX_I8 *slash;
        gX_I32 strip;
        snprintf(base, sizeof(base), "%s", exe);
        for (strip = 0; strip < level; strip++) {
            slash = strrchr(base, '/');
            if (!slash) slash = strrchr(base, '\\');
            if (!slash) break;
            *slash = '\0';
        }
        if (slash && gX_Main_HasResources(base) && chdir(base) == 0) {
            fprintf(stderr, "MAIN: resource root: %s\n", base);
            return;
        }
    }
}

#if gX_ENABLE_RENDERER == 1
#endif //gX_ENABLE_RENDERER

//ai: keep the SymPy corpus-dump entry point in Debug, not the lean Release image.
int main(int argc, char **argv) {
    gX_I32 errors = 0;
    gX_I32 scriptExit = 0;

#if defined(GX_GLES)
    //ai: GX-I171 P0 — the GLES application is a compile-only profile. Do not
    //    initialize the crash handler, parse output paths, open logs/audio or
    //    reach any window/display path; the headless fixture is the runtime.
    (void)argc;
    (void)argv;
    fprintf(stderr,
        "gX: GX_GLES is a headless compile-only profile; use rhi-gles-check\n");
    return 1;
#endif

    //opencode: crash handler (registers + stack) lives in common/debug.c
    gX_Debug_Init();

    errors = gX_Parse(argc,argv);
    if (errors > 0) goto parse_ret;
    //ai: --help is a successful query and must exit 0 without booting.
    if (arguments.showHelp) goto parse_ret;

    //opencode: apply logLevel from arguments
    if (arguments.hasLogLevel) {
        gX_LogState.globalLevel = arguments.logLevel;
    }

    gX_Main_ResolveResourceRoot(argv[0]);

#ifndef GX_LEAN_RELEASE
    //opencode: GX_MATH_DUMP=1 emits the gxmath corpus for the CAS math pass
    //   (scripts/math_pass.py verifies it against SymPy) and exits before any
    //   window/GPU work.
    {
        const gX_I8 *mathDump = getenv("GX_MATH_DUMP");
        if (mathDump && mathDump[0] == '1') {
            extern gX_I32 gX_Tests_MathDump(gX_I0);
            gX_Tests_MathDump();
            return 0;
        }
    }
#endif

#ifndef GX_LEAN_RELEASE
    gX_Main_AgentApplyCapability();
    gX_I1 agentPending = 0;
    if (arguments.hasAgentQuery || arguments.hasAgentFile)
    {
        gX_I32 agentResult = gX_Agent_RunEarly(
            arguments.hasAgentQuery ? arguments.agentQuery : NULL,
            arguments.hasAgentFile ? arguments.agentFilePath : NULL,
            arguments.agentOutputPath);
        if (agentResult == GX_AGENT_DEFER)
        {
            agentPending = 1;
        }
        else
        {
            gX_Main_AgentFreePaths();
            return agentResult;
        }
    }
#endif

    //opencode: the unit suite is opt-in. Scene launches used to run it
    //   implicitly, so its negative-test diagnostics (shipped-path refusals,
    //   missing scratch files) read as errors on every boot and cost ~2 s.
    //   `--test-only` and GX_RUN_TESTS=1 run it; GX_SKIP_TESTS=1 still wins.
    const gX_I8 *runTests = getenv("GX_RUN_TESTS");
    const gX_I8 *skipTests = getenv("GX_SKIP_TESTS");
    gX_I1 skipBootTests = (skipTests && strcmp(skipTests, "1") == 0) ? 1 : 0;
    //opencode: --test-only always runs (the audit helpers inherit
    //   GX_SKIP_TESTS=1 and still call it explicitly); a plain boot is opt-in.
    gX_I1 testsRequested = (arguments.hasTestOnly
        || ((runTests && strcmp(runTests, "1") == 0) && !skipBootTests)) ? 1 : 0;
    if (testsRequested)
        errors = gX_Tests();
    else
        errors = 0;
    //opencode: --test-only runs tests and exits immediately (no window, no GPU)
    if (arguments.hasTestOnly) {
        gX_TraceLog(gX_LOG_INFO, "TEST_ONLY: %d errors — exiting", errors);
        return errors;
    }
    if (errors > 0) goto error;
    //opencode: --es-dump-shader writes the ES-rewritten frag source to a file
    //   and exits. The soft-shader oracle harness compiles it on a real ES
    //   context and compares against the CPU reference (validates the ES
    //   rewrite itself). Output path: --es-dump-shader <in.frag> <out>
    if (arguments.hasEsDumpShader) {
        extern gX_I8 *gX_Shader_Compiler_Preprocess(const gX_I8 *path, const gX_I8 *defines, gX_U64 *outLen);
        extern gX_I0 gX_Shader_Compiler_FreeSource(gX_I8 *source);
        extern gX_I0 gX_Shader_Compiler_SetESMode(gX_I1 on);
        gX_Shader_Compiler_SetESMode(1);
        gX_U64 len = 0;
        gX_I8 *src = gX_Shader_Compiler_Preprocess(arguments.esDumpPath, NULL, &len);
        if (!src) {
            gX_TraceLog(gX_LOG_ERROR, "ES_DUMP: preprocess failed for '%s'", arguments.esDumpPath);
            return 1;
        }
        FILE *f = fopen(arguments.esDumpOutPath, "wb");
        if (!f) {
            gX_TraceLog(gX_LOG_ERROR, "ES_DUMP: cannot write '%s'", arguments.esDumpOutPath);
            gX_Shader_Compiler_FreeSource(src);
            return 1;
        }
        fwrite(src, 1, len - 1, f);
        fclose(f);
        gX_Shader_Compiler_FreeSource(src);
        gX_TraceLog(gX_LOG_INFO, "ES_DUMP: wrote %s -> %s", arguments.esDumpPath, arguments.esDumpOutPath);
        return 0;
    }
    //opencode: --vk-dump-shader <in> <out> [--vk-dump-vert] — preprocess in
    //   Vulkan mode + apply the dialect rewrite, write the result for
    //   glslangValidator verification (Stage 1C). --vk-dump-vert selects the
    //   vertex stage (attributes 0-5); default is the fragment stage.
    if (arguments.hasVkDumpShader) {
        extern gX_I8 *gX_Shader_Compiler_Preprocess(const gX_I8 *path, const gX_I8 *defines, gX_U64 *outLen);
        extern gX_I0 gX_Shader_Compiler_FreeSource(gX_I8 *source);
        extern gX_I0 gX_Shader_Compiler_SetVulkanMode(gX_I1 on);
        extern gX_I8 *gX_Shader_Compiler_ToVulkanDialect(const gX_I8 *src, gX_U64 srcLen, gX_I1 isVertex);
        gX_Shader_Compiler_SetVulkanMode(1);
        gX_U64 len = 0;
        gX_I8 *src = gX_Shader_Compiler_Preprocess(arguments.vkDumpPath, NULL, &len);
        if (!src) {
            gX_TraceLog(gX_LOG_ERROR, "VK_DUMP: preprocess failed for '%s'", arguments.vkDumpPath);
            return 1;
        }
        gX_I8 *dialect = gX_Shader_Compiler_ToVulkanDialect(src, len, arguments.vkDumpIsVertex);
        gX_Shader_Compiler_FreeSource(src);
        if (!dialect) {
            gX_TraceLog(gX_LOG_ERROR, "VK_DUMP: dialect transform failed for '%s'", arguments.vkDumpPath);
            return 1;
        }
        FILE *f = fopen(arguments.vkDumpOutPath, "wb");
        if (!f) {
            gX_TraceLog(gX_LOG_ERROR, "VK_DUMP: cannot write '%s'", arguments.vkDumpOutPath);
            free(dialect);
            return 1;
        }
        fwrite(dialect, 1, strlen(dialect), f);
        fclose(f);
        free(dialect);
        gX_TraceLog(gX_LOG_INFO, "VK_DUMP: wrote %s -> %s", arguments.vkDumpPath, arguments.vkDumpOutPath);
        return 0;
    }

#ifndef GX_LEAN_RELEASE
    //[ai: idea=GX-I338] stderr routing stays stdio-only; POSIX ignores SIGPIPE
    //   for both live channel transports.
    if (arguments.hasAgentStdio)
    {
        FILE *console = stderr;
        gX_Log_SetConsoleStream(console);
    }
#if !defined(_WIN32)
    if (arguments.hasAgentStdio || arguments.hasAgentSocket)
        signal(SIGPIPE, SIG_IGN);
#endif
    gX_Main_AgentApplyCapability();
#endif

    errors = gX_Load();
    if (errors > 0) goto error;

#ifndef GX_LEAN_RELEASE
    if (arguments.hasAgentStdio && gX_Agent_ChannelStart() != 0)
    {
        errors = 1;
        goto error;
    }
    //[ai: idea=GX-I338] local channel starts after a successful gX_Load.
    if (arguments.hasAgentSocket
        && gX_Agent_ChannelStartLocal(arguments.agentSocketPath) != 0)
    {
        errors = 1;
        goto error;
    }
    if (agentPending)
    {
        errors = gX_Agent_RunRuntime(
            arguments.hasAgentQuery ? arguments.agentQuery : NULL,
            arguments.hasAgentFile ? arguments.agentFilePath : NULL,
            arguments.agentOutputPath);
        goto error;
    }
#endif

#if gX_ENABLE_RENDERER == 1
#ifndef GX_PROFILE_CORE
    //ai: GX-I204 — Core rejects the screen-code family before boot and drops
    //    this presenter; the shared codec stays linked for other consumers.
    if (arguments.hasColorCode) {
        extern gX_I32 gX_ColorCode_Present(const gX_I8 *payload, gX_I1 tv);
        extern gX_I32 gX_ColorCode_PresentFile(const gX_I8 *path, gX_I1 tv);
        if (arguments.colorCodeEcc)
            gX_ColorCode_SetEccMode(arguments.colorCodeEcc);
        if (arguments.colorCodePalette)
            gX_ColorCode_SetPaletteMode(arguments.colorCodePalette);
        if (arguments.hasColorCodeFile)
            errors = gX_ColorCode_PresentFile(arguments.colorCodeFilePath,
                arguments.colorCodeTv);
        else
            errors = gX_ColorCode_Present(arguments.colorCodePayload,
                arguments.colorCodeTv);
        gX_Free(arguments.colorCodePayload);
        arguments.colorCodePayload = NULL;
        goto error;
    }
#endif
#endif

    errors = gX_Loop();

    //opencode: module harness — a shell script's Quit() code (or any failed
    //   assert) drives the process exit code so gate scripts read pass/fail
    //   from the return.
    scriptExit = gX_Module_ExitCode();

    //opencode: flush the Chrome trace after the loop (no-op unless
    //   GX_PROFILE_TRACE was set)
    {
        extern gX_I0 gX_Profiler_TraceWrite(gX_I0);
        gX_Profiler_TraceWrite();
    }

error:
    {
        //opencode: keep the boot/loop failure code — the unload result only
        //   surfaces when nothing else failed (was: unload overwrote every
        //   boot error, so a failed load still exited 0).
        gX_I32 earlierErrors = errors;
#ifndef GX_LEAN_RELEASE
        if (arguments.hasAgentStdio || arguments.hasAgentSocket)
        {
            if (gX_Agent_ChannelStop() != 0 && earlierErrors == 0)
                earlierErrors = 1;
        }
        gX_Main_AgentFreePaths();
#endif
        //ai: GX-I116 K2 — a boot that never started must not run full
        //   teardown or persist settings.
        gX_I32 unloadErrors = maindata.loadStarted ? gX_Unload() : 0;
        errors = earlierErrors > 0 ? earlierErrors : unloadErrors;
    }

    if (scriptExit > 0) errors = scriptExit;

    //opencode: GX_MEM_DEBUG=1 dumps the allocator accounting (and any live
    //   allocations) after the unload, where leaks are real
    {
        const gX_I8 *memDebug = getenv("GX_MEM_DEBUG");
        if (memDebug && memDebug[0] == '1') {
            extern gX_U32 gX_Alloc_Dump(gX_I0);
            gX_Alloc_Dump();
        }
    }
parse_ret:
#ifndef GX_LEAN_RELEASE
    gX_Main_AgentFreePaths();
#endif
    return errors;
}
