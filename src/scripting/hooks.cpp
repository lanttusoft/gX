/**********************************************************************************************
*
*   [gX: src/scripting/hooks.cpp]
*   gX — a game engine
*
*   Copyright (c) 2025-2026 lanttu, opencode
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


//ai: ported from gameX src/scripting/hooks.cpp — registry storage (dedupe by
//   name+function, AddRef on store) and firing on fresh one-shot contexts.
#include "hooks.h"

#include <string.h>

#include <angelscript.h>

#include "../common/log.h"

gX_I32 gX_Scripting_Hook_Register(const gX_I8 *name, asIScriptFunction *func) {
    if (!name || !func) return -1;

    for (gX_U32 i = 0; i < g_scripting.hooksCount; i++) {
        if (strcmp(g_scripting.hooks[i].name, name) == 0 &&
            g_scripting.hooks[i].func == func) {
            return 0;
        }
    }

    if (g_scripting.hooksCount >= GX_SCRIPT_MAX_HOOKS) {
        gX_TraceLog_SCRIPTING(gX_LOG_WARNING, "hook limit reached (%d)", GX_SCRIPT_MAX_HOOKS);
        return -2;
    }

    gX_ScriptHook *hook = &g_scripting.hooks[g_scripting.hooksCount++];
    strncpy(hook->name, name, sizeof(hook->name) - 1);
    hook->name[sizeof(hook->name) - 1] = '\0';
    hook->func = func;
    func->AddRef();

    gX_TraceLog_SCRIPTING(gX_LOG_DEBUG, "registered hook '%s'", name);
    return 0;
}

//[ai: idea=GX-I338] nested hook calls share the provider watchdog guard.
gX_I32 gX_Scripting_Hook_Trigger(const gX_I8 *name) {
    if (!name) return -1;
    if (!g_scripting.engine) return -1;

    int count = 0;
    for (gX_U32 i = 0; i < g_scripting.hooksCount; i++) {
        if (strcmp(g_scripting.hooks[i].name, name) != 0) continue;
#ifndef GX_LEAN_RELEASE
        if (gX_Scripting_ProviderWatchdogTimedOut()) break;
        gX_I1 guardActive = gX_Scripting_ProviderWatchdogActive();
#endif
        asIScriptContext *ctx = g_scripting.engine->CreateContext();
        if (!ctx) continue;
#ifndef GX_LEAN_RELEASE
        if (guardActive) {
            gX_Scripting_ProviderWatchdogAttach(ctx);
            gX_Scripting_ProviderWatchdogRegister(ctx);
            if (gX_Scripting_ProviderWatchdogTimedOut()) {
                gX_Scripting_ProviderWatchdogUnregister(ctx);
                ctx->Release();
                break;
            }
        }
#endif
        int r = ctx->Prepare(g_scripting.hooks[i].func);
        if (r >= 0) r = ctx->Execute();
#ifndef GX_LEAN_RELEASE
        if (guardActive) {
            if (r == asEXECUTION_SUSPENDED
                || gX_Scripting_ProviderWatchdogTimedOut()) {
                gX_Scripting_ProviderWatchdogTrip();
                gX_Scripting_ProviderWatchdogUnregister(ctx);
                ctx->Abort();
                ctx->Release();
                count++;
                break;
            }
            if (r == asEXECUTION_EXCEPTION) {
                gX_TraceLog_SCRIPTING(gX_LOG_WARNING,
                    "hook '%s' exception: %s", name, ctx->GetExceptionString());
                gX_Scripting_ProviderWatchdogFail();
                gX_Scripting_ProviderWatchdogUnregister(ctx);
                ctx->Abort();
                ctx->Release();
                count++;
                break;
            }
            gX_Scripting_ProviderWatchdogUnregister(ctx);
        }
        else
#endif
        if (r == asEXECUTION_EXCEPTION) {
            gX_TraceLog_SCRIPTING(gX_LOG_WARNING, "hook '%s' exception: %s",
                name, ctx->GetExceptionString());
        }
        ctx->Release();
        count++;
    }

    return count;
}

gX_I32 gX_Scripting_Hook_RemoveAll(const gX_I8 *name) {
    int removed = 0;
    gX_U32 writeIdx = 0;
    gX_U32 oldCount = g_scripting.hooksCount;
    for (gX_U32 i = 0; i < oldCount; i++) {
        if (!name || strcmp(g_scripting.hooks[i].name, name) == 0) {
            if (g_scripting.hooks[i].func)
                g_scripting.hooks[i].func->Release();
            g_scripting.hooks[i].func = 0;
            removed++;
            continue;
        }
        if (writeIdx != i) {
            g_scripting.hooks[writeIdx] = g_scripting.hooks[i];
        }
        writeIdx++;
    }
    g_scripting.hooksCount = writeIdx;
    for (gX_U32 i = writeIdx; i < oldCount; i++) {
        memset(&g_scripting.hooks[i], 0, sizeof(g_scripting.hooks[i]));
    }
    return removed;
}

#ifndef GX_LEAN_RELEASE
static gX_I1 gX_Scripting_HookOwnedByModule(asIScriptFunction *func,
    struct asIScriptModule *module) {
    if (!func || !module) return 0;
    if (func->GetFuncType() == asFUNC_DELEGATE) {
        asIScriptFunction *base = func->GetDelegateFunction();
        if (base && base->GetModule() == module) return 1;
        asITypeInfo *objectType = func->GetDelegateObjectType();
        if (objectType && objectType->GetModule() == module) return 1;
        return 0;
    }
    return func->GetModule() == module ? 1 : 0;
}

gX_I32 gX_Scripting_Hook_RemoveModule(struct asIScriptModule *module) {
    if (!module) return 0;
    int removed = 0;
    gX_U32 writeIdx = 0;
    gX_U32 oldCount = g_scripting.hooksCount;
    for (gX_U32 i = 0; i < oldCount; i++) {
        gX_ScriptHook *hook = &g_scripting.hooks[i];
        if (hook->func
            && gX_Scripting_HookOwnedByModule(hook->func, module)) {
            hook->func->Release();
            hook->func = 0;
            removed++;
            continue;
        }
        if (writeIdx != i) {
            g_scripting.hooks[writeIdx] = g_scripting.hooks[i];
        }
        writeIdx++;
    }
    g_scripting.hooksCount = writeIdx;
    for (gX_U32 i = writeIdx; i < oldCount; i++) {
        memset(&g_scripting.hooks[i], 0, sizeof(g_scripting.hooks[i]));
    }
    return removed;
}
#endif
