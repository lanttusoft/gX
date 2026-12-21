/**********************************************************************************************
*
*   [gX: src/common/log.c]
*
*   Copyright (c) 2025 lanttu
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

//[ai: idea=GX-I264, reason="bounded log events, scopes, extended JSONL, sinks, counters and error report"]
#include <errno.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <time.h>
#include <unistd.h>

#if !defined(_WIN32)
#include <pthread.h>
#endif

#include "log.h"
#include "alloc.h"
#include "msg.h"
#include "config.h"
#include "error.h"

#include "../wrappers/wrappers.h"
#include "../wrappers/wrappers_stdlib.h"

#include "../audio.h"

#if defined(_WIN32)
    #define GX_LOG_WRITE(...) fprintf(stderr, __VA_ARGS__)
#else
    #define GX_LOG_WRITE(...) dprintf(STDERR_FILENO, __VA_ARGS__)
#endif

//opencode: crash-context log ring — heap-backed (the static footprint would
//   blow the lean gate's bss budget), allocated on the first emitted line.
#define GX_LOG_RING_LINE 512
#define GX_LOG_RING_MAX_LINES 4096
#define GX_LOG_CONTEXT_DEPTH 8
#define GX_LOG_CONTEXT_SECTION 32
#define GX_LOG_CONTEXT_EVENT 32
#define GX_LOG_CONTEXT_FIELDS 96

typedef struct gX_LogContext {
    gX_I8 section[GX_LOG_CONTEXT_SECTION];
    gX_I8 event[GX_LOG_CONTEXT_EVENT];
    gX_I8 fields[GX_LOG_CONTEXT_FIELDS];
    gX_I1 truncated;
} gX_LogContext;

static FILE *gX_LogFile;
static gX_I1 gX_LogFileBuffered;
static gX_I1 gX_LogConsoleOn = 1;
static gX_I8 gX_LogFilePath[512];
static gX_U64 gX_LogFileBytes;
static gX_U64 gX_LogFileMaxBytes;
static gX_I32 gX_LogFileKeep = 3;
static gX_I32 gX_LogFileLevel = -1;
static gX_I32 gX_LogConsoleLevel = -1;
static gX_I1 gX_LogSinkChecked;
static gX_I1 gX_LogSummaryChecked;
static gX_I1 gX_LogSummaryOn;
static gX_I1 gX_LogAtExitRegistered;
static gX_I8 gX_LogDedupLast[512];
static gX_U32 gX_LogDedupCount;
static gX_I1 gX_LogDedupChecked;
static gX_I1 gX_LogDedupOn;
static gX_I32 gX_LogDedupLastModule;
static gX_I32 gX_LogDedupLastType;
static gX_I1 gX_LogJsonOn;
static gX_I1 gX_LogJsonlOn;
static gX_I1 gX_LogModuleLevelsApplied;
static gX_LogContext gX_LogContexts[GX_LOG_CONTEXT_DEPTH];
static gX_U32 gX_LogContextDepth;
static gX_U32 gX_LogContextOverflow;
static gX_U32 gX_LogStackOverflow;
static gX_U64 gX_LogFrame;
static gX_U64 gX_LogSeq;
static gX_LogStats gX_LogStatsState;
#ifndef GX_LEAN_RELEASE
static gX_I8 gX_LogReportPath[512];
static gX_I1 gX_LogReportChecked;
static gX_I1 gX_LogInReport;
static gX_I32 gX_LogLastErrorModule;
static gX_I8 gX_LogLastErrorMsg[256];
static gX_I8 gX_LogLastErrorSource[128];
static gX_I32 gX_LogLastErrorLine;
static gX_I64 gX_LogLastErrorSeq = -1;
static gX_I1 gX_LogLastErrorTruncated;
#endif

static gX_I8 *gX_LogRing;
static gX_U32 gX_LogRingCapacity;
static gX_U32 gX_LogRingHead;
static gX_U32 gX_LogRingCount;
static gX_I1 gX_LogRingChecked;
static gX_I32 gX_LogRingSetting = -1;

static gX_I0 gX_Log_CloseFile(gX_I0);

static gX_U64 gX_Log_ParseUnsigned(const gX_I8 *text, gX_U64 fallback,
    gX_U64 maximum) {
    gX_I8 *end = NULL;
    gX_U64 value;
    if (!text || !text[0]) return fallback;
    if (text[0] == '-') return 0;
    value = (gX_U64)strtoull((const char *)text, (char **)&end, 10);
    if (!end || end == text || *end != '\0') return 0;
    if (value > maximum) return maximum;
    return value;
}

static gX_I32 gX_Log_ParseLevelName(const gX_I8 *name) {
    static const gX_I8 *const levelNames[] = {
        "all", "trace5", "trace4", "trace3", "trace2", "trace",
        "debug", "info", "notice", "warning", "warnings", "warn",
        "error", "alert", "fatal", "none", "off"
    };
    static const gX_I32 levelValues[] = {
        gX_LOG_ALL, gX_LOG_TRACE5, gX_LOG_TRACE4, gX_LOG_TRACE3,
        gX_LOG_TRACE2, gX_LOG_TRACE, gX_LOG_DEBUG, gX_LOG_INFO,
        gX_LOG_NOTICE, gX_LOG_WARNING, gX_LOG_WARNING, gX_LOG_WARNING,
        gX_LOG_ERROR, gX_LOG_ALERT, gX_LOG_FATAL, gX_LOG_NONE, gX_LOG_NONE
    };
    if (!name || !name[0]) return -1;
    for (gX_U32 i = 0;
        i < (gX_U32)(sizeof(levelNames) / sizeof(levelNames[0])); i++) {
        if (!strcasecmp((const char *)name, (const char *)levelNames[i]))
            return levelValues[i];
    }
    return -1;
}

static const gX_I8 *gX_Log_Basename(const gX_I8 *path) {
    const gX_I8 *base = path;
    if (!path) return (const gX_I8 *)"";
    for (gX_I32 i = 0; path[i]; i++) {
        if (path[i] == '/' || path[i] == '\\') base = &path[i + 1];
    }
    return base;
}

static gX_U64 gX_Log_ThreadId(gX_I0) {
#if defined(_WIN32)
    return 1;
#else
    return (gX_U64)(uintptr_t)pthread_self();
#endif
}

static gX_U64 gX_Log_ElapsedUs(gX_I0) {
    struct timespec now;
    gX_I64 elapsedSec;
    gX_I64 elapsedNsec;
    if (gX_LogState.startTime.tv_sec == 0
        && gX_LogState.startTime.tv_nsec == 0)
        clock_gettime(CLOCK_MONOTONIC, &gX_LogState.startTime);
    clock_gettime(CLOCK_MONOTONIC, &now);
    elapsedSec = (gX_I64)(now.tv_sec - gX_LogState.startTime.tv_sec);
    elapsedNsec = (gX_I64)now.tv_nsec - (gX_I64)gX_LogState.startTime.tv_nsec;
    if (elapsedNsec < 0) {
        elapsedNsec += 1000000000;
        elapsedSec--;
    }
    if (elapsedSec < 0) return 0;
    return (gX_U64)elapsedSec * 1000000ull + (gX_U64)(elapsedNsec / 1000);
}

//opencode: the clean level name for JSON sinks (the details tag is padded)
static const gX_I8 *gX_Log_LevelName(gX_I32 logTypePrint) {
    switch (logTypePrint) {
        case gX_LOG_ALL: return "ALL";
        case gX_LOG_TRACE5: return "TRACE5";
        case gX_LOG_TRACE4: return "TRACE4";
        case gX_LOG_TRACE3: return "TRACE3";
        case gX_LOG_TRACE2: return "TRACE2";
        case gX_LOG_TRACE: return "TRACE";
        case gX_LOG_DEBUG: return "DEBUG";
        case gX_LOG_INFO: return "INFO";
        case gX_LOG_NOTICE: return "NOTICE";
        case gX_LOG_WARNING: return "WARNING";
        case gX_LOG_ERROR: return "ERROR";
        case gX_LOG_ALERT: return "ALERT";
        case gX_LOG_FATAL: return "FATAL";
        case gX_LOG_GREEN: return "GREEN";
        case gX_LOG_MAGENTA: return "MAGENTA";
        case gX_LOG_DEBUG_NOTICE:
        case gX_LOG_TRACE_NOTICE:
        case gX_LOG_TRACE2_NOTICE: return "DEBUG";
        case gX_LOG_DEBUG_WARNING:
        case gX_LOG_TRACE_WARNING:
        case gX_LOG_TRACE2_WARNING: return "WARNING";
        default: return "OTHER";
    }
}

static gX_I0 gX_Log_JsonEscape(const gX_I8 *in, gX_I8 *out, gX_I32 outSize,
    gX_I1 *truncated) {
    gX_I32 o = 0;
    gX_I32 i = 0;
    if (!in) in = (const gX_I8 *)"";
    while (in[i] && o < outSize - 1) {
        gX_U8 c = (gX_U8)in[i];
        gX_I8 esc[8];
        gX_I32 need = 1;
        if (c >= 0x80) {
            gX_I32 len = 0;
            gX_I1 valid = 1;
            if (c >= 0xC2 && c <= 0xDF) len = 2;
            else if (c >= 0xE0 && c <= 0xEF) len = 3;
            else if (c >= 0xF0 && c <= 0xF4) len = 4;
            for (gX_I32 j = 1; valid && len > 0 && j < len; j++) {
                gX_U8 next = (gX_U8)in[i + j];
                if (next < 0x80 || next > 0xBF) valid = 0;
            }
            if (valid && len > 0) {
                if (o + len >= outSize) {
                    if (truncated) *truncated = 1;
                    break;
                }
                memcpy(&out[o], &in[i], (size_t)len);
                o += len;
                i += len;
                continue;
            }
            esc[0] = '?';
            need = 1;
        } else if (c == '"' || c == '\\') {
            esc[0] = '\\'; esc[1] = (gX_I8)c; need = 2;
        } else if (c == '\n') {
            esc[0] = '\\'; esc[1] = 'n'; need = 2;
        } else if (c == '\r') {
            esc[0] = '\\'; esc[1] = 'r'; need = 2;
        } else if (c == '\t') {
            esc[0] = '\\'; esc[1] = 't'; need = 2;
        } else if (c < 0x20) {
            snprintf((char *)esc, sizeof(esc), "\\u%04x", (unsigned int)c);
            need = 6;
        } else {
            esc[0] = (gX_I8)c; need = 1;
        }
        if (o + need >= outSize) {
            if (truncated) *truncated = 1;
            break;
        }
        memcpy(&out[o], esc, (size_t)need);
        o += need;
        i++;
    }
    out[o] = 0;
}

static gX_LogContext *gX_Log_CurrentContext(gX_I0) {
    if (gX_LogContextDepth == 0) return NULL;
    return &gX_LogContexts[gX_LogContextDepth - 1];
}

gX_I0 gX_Log_ScopeBegin(const gX_I8 *section, const gX_I8 *event,
    const gX_I8 *fields) {
    gX_LogContext *context;
    gX_I32 written;
    if (gX_LogContextDepth >= GX_LOG_CONTEXT_DEPTH) {
        gX_LogContextOverflow++;
        return;
    }
    context = &gX_LogContexts[gX_LogContextDepth++];
    context->truncated = 0;
    written = snprintf((char *)context->section, sizeof(context->section),
        "%s", section ? (const char *)section : "");
    if (written < 0 || written >= (gX_I32)sizeof(context->section))
        context->truncated = 1;
    written = snprintf((char *)context->event, sizeof(context->event), "%s",
        event ? (const char *)event : "");
    if (written < 0 || written >= (gX_I32)sizeof(context->event))
        context->truncated = 1;
    written = snprintf((char *)context->fields, sizeof(context->fields), "%s",
        fields ? (const char *)fields : "");
    if (written < 0 || written >= (gX_I32)sizeof(context->fields))
        context->truncated = 1;
}

gX_I0 gX_Log_ScopeEnd(gX_I0) {
    if (gX_LogContextOverflow > 0) {
        gX_LogContextOverflow--;
        return;
    }
    if (gX_LogContextDepth > 0) gX_LogContextDepth--;
}

gX_I0 gX_Log_SetFrame(gX_U64 frame) {
    gX_LogFrame = frame;
}

gX_I0 gX_Log_GetStats(gX_LogStats *out) {
    if (!out) return;
    *out = gX_LogStatsState;
}

//opencode: GX_LOG_MODULE_LEVELS="gfx=debug,gui=info" — per-module overrides
//   applied once at startup (the UI can still change them afterwards). Names
//   match the detail tags (MAIN/GFX/GUI/…), case-insensitive; levels accept
//   trace/trace2/trace3/debug/info/notice/warning/error.
static gX_I0 gX_Log_ApplyModuleLevels(gX_I0) {
    if (gX_LogModuleLevelsApplied) return;
    gX_LogModuleLevelsApplied = 1;
    const gX_I8 *spec = (const gX_I8 *)getenv("GX_LOG_MODULE_LEVELS");
    if (!spec || !spec[0]) return;
    gX_I8 buffer[256];
    snprintf((char *)buffer, sizeof(buffer), "%s", (const char *)spec);
    gX_I8 *save = NULL;
    for (gX_I8 *token = strtok_r((char *)buffer, ",", &save); token;
         token = strtok_r(NULL, ",", &save)) {
        gX_I8 *equals = strchr((const char *)token, '=');
        gX_I32 module = -1;
        if (!equals) continue;
        *equals = 0;
        for (gX_I32 m = 1; m < gX_LOG_MODULE_COUNT; m++) {
            const gX_I8 *name = gX_Log_GetModuleName(m);
            if (name[0] && strcasecmp((const char *)token,
                    (const char *)name) == 0) { module = m; break; }
        }
        if (module < 0) continue;
        gX_I32 level = gX_Log_ParseLevelName(equals + 1);
        if (level >= 0) gX_LogState.moduleLevels[module] = level;
    }
}

//opencode: unified singleton — replaces all scattered globals + gX_TraceLog2
gX_Log gX_LogState = {
    .globalLevel = LOG_TYPE_LEVEL,
    .allowGreen = true,
    .allowMagenta = true,
    .allowBackendLog = true,
    //opencode: warningPlaysound is opt-in. Default off because warnings
    // (heap growth, missed targets, etc.) can fire per-frame during
    // scene transitions and would produce constant audible noise.
    // Set gX_LogState.warningPlaysound = true at runtime to re-enable.
    .warningPlaysound = false,
    .maxStackDepth = MAX_STACK_DEPTH,
    .maxStackDepthToLog = 8,
    .furtherTraceLevel = 3,
};

//stackoverflow
#define ANSI_COLOR_RED     "\x1b[31m"
#define ANSI_COLOR_GREEN   "\x1b[32m"
#define ANSI_COLOR_YELLOW  "\x1b[33m"
#define ANSI_COLOR_BLUE    "\x1b[34m"
#define ANSI_COLOR_MAGENTA "\x1b[35m"
#define ANSI_COLOR_CYAN    "\x1b[36m"
#define ANSI_COLOR_RESET   "\x1b[0m"

//game_TraceLog from game3
#define MAX_TRACELOG_MSG_LENGTH 4096

static gX_I0 gX_Log_CloseFile(gX_I0) {
    if (gX_LogSummaryOn) {
        gX_LogSummaryOn = 0;
        gX_Log_PrintSummary();
    }
    if (!gX_LogFile) return;
    if (fflush(gX_LogFile) != 0) gX_LogStatsState.sinkErrors++;
    if (fclose(gX_LogFile) != 0) gX_LogStatsState.sinkErrors++;
    gX_LogFile = NULL;
}

gX_I0 gX_Log_Init(gX_I0) {
    gX_LogSummaryOn = 0;
    gX_Log_CloseFile();
    if (gX_LogRing) {
        gX_Free((gX_I0 *)gX_LogRing);
        gX_LogRing = NULL;
    }
    gX_LogRingCapacity = 0;
    gX_LogRingHead = 0;
    gX_LogRingCount = 0;
    gX_LogRingChecked = 0;
    gX_LogRingSetting = -1;
    gX_LogFileBuffered = 0;
    gX_LogConsoleOn = 1;
    gX_LogFilePath[0] = '\0';
    gX_LogFileBytes = 0;
    gX_LogFileMaxBytes = 0;
    gX_LogFileKeep = 3;
    gX_LogFileLevel = -1;
    gX_LogConsoleLevel = -1;
    gX_LogSinkChecked = 0;
    gX_LogSummaryChecked = 0;
    gX_LogSummaryOn = 0;
    gX_LogDedupLast[0] = '\0';
    gX_LogDedupCount = 0;
    gX_LogDedupChecked = 0;
    gX_LogDedupOn = 0;
    gX_LogDedupLastModule = 0;
    gX_LogDedupLastType = 0;
    gX_LogJsonOn = 0;
    gX_LogJsonlOn = 0;
    gX_LogModuleLevelsApplied = 0;
    memset(gX_LogContexts, 0, sizeof(gX_LogContexts));
    gX_LogContextDepth = 0;
    gX_LogContextOverflow = 0;
    gX_LogStackOverflow = 0;
    gX_LogFrame = 0;
    gX_LogSeq = 0;
    memset(&gX_LogStatsState, 0, sizeof(gX_LogStatsState));
#ifndef GX_LEAN_RELEASE
    gX_LogReportPath[0] = '\0';
    gX_LogReportChecked = 0;
    gX_LogInReport = 0;
    gX_LogLastErrorModule = 0;
    gX_LogLastErrorMsg[0] = '\0';
    gX_LogLastErrorSource[0] = '\0';
    gX_LogLastErrorLine = 0;
    gX_LogLastErrorSeq = -1;
    gX_LogLastErrorTruncated = 0;
#endif
    memset(&gX_LogState, 0, sizeof(gX_LogState));
    gX_LogState.globalLevel = LOG_TYPE_LEVEL;
    gX_LogState.allowGreen = true;
    gX_LogState.allowMagenta = true;
    gX_LogState.allowBackendLog = true;
    gX_LogState.maxStackDepth = MAX_STACK_DEPTH;
    gX_LogState.maxStackDepthToLog = 8;
    gX_LogState.furtherTraceLevel = 3;
    clock_gettime(CLOCK_MONOTONIC, &gX_LogState.startTime);
}

//opencode: stack tracking
gX_I0 gX_Log_StackPush(const gX_I8 *funName) {
    gX_U32 limit;
    if (gX_LogState.maxStackDepth == 0) return;
    limit = gX_LogState.maxStackDepth > 1
        ? gX_LogState.maxStackDepth - 1 : 0;
    if (gX_LogState.stackDepth >= limit) {
        gX_LogStackOverflow++;
        return;
    }
    snprintf((char *)gX_LogState.functionStack[gX_LogState.stackDepth],
        sizeof(gX_LogState.functionStack[gX_LogState.stackDepth]), "%s",
        funName ? (const char *)funName : "");
    gX_LogState.stackDepth++;
}

gX_I0 gX_Log_StackPop(gX_I0) {
    if (gX_LogStackOverflow > 0) {
        gX_LogStackOverflow--;
        return;
    }
    if (gX_LogState.stackDepth > 0) gX_LogState.stackDepth--;
}

//opencode: suppression
gX_I0 gX_Log_SuppressStart(gX_I0) {
    gX_LogState.suppress = true;
}

gX_I0 gX_Log_SuppressEnd(gX_I0) {
    gX_LogState.suppress = false;
}

//opencode: error reporting
gX_I0 gX_Log_ErrorSet(const gX_I8 *name, const gX_I8 *desc, gX_I32 code,
    const gX_I8 *file, gX_I32 line) {
    snprintf((char *)gX_LogState.errorName, sizeof(gX_LogState.errorName),
        "%s", name ? (const char *)name : "");
    snprintf((char *)gX_LogState.errorDescription,
        sizeof(gX_LogState.errorDescription), "%s",
        desc ? (const char *)desc : "");
    gX_LogState.errorCode = code;
    snprintf((char *)gX_LogState.errorFileName, sizeof(gX_LogState.errorFileName),
        "%s", file ? (const char *)file : "");
    gX_LogState.errorLineNumber = line;
}

#ifndef GX_LEAN_RELEASE
gX_I0 gX_Log_ErrorWriteReport(gX_I0) {
    gX_I8 path[512];
    gX_I8 messageEsc[768];
    gX_I8 nameEsc[768];
    gX_I8 descEsc[768];
    gX_I8 fileEsc[768];
    gX_I8 sourceEsc[256];
    gX_I8 slotMsgEsc[768];
    gX_I8 slotFileEsc[256];
    gX_I1 truncated = gX_LogLastErrorTruncated;
    const gX_ErrorInfo *slot;
    FILE *report;
    if (gX_LogInReport) return;
    if (!gX_LogReportChecked) {
        const gX_I8 *configured =
            (const gX_I8 *)getenv("GX_LOG_ERROR_REPORT");
        gX_LogReportChecked = 1;
        if (configured
            && strlen((const char *)configured) >= sizeof(gX_LogReportPath)) {
            gX_LogStatsState.sinkErrors++;
            gX_LogReportPath[0] = '\0';
        } else {
            snprintf((char *)gX_LogReportPath, sizeof(gX_LogReportPath), "%s",
                configured ? (const char *)configured : "");
        }
    }
    if (!gX_LogReportPath[0]) return;
    if (gX_LogFile && strcmp((const char *)gX_LogFilePath,
            (const char *)gX_LogReportPath) == 0) {
        gX_LogStatsState.sinkErrors++;
        return;
    }
    snprintf((char *)path, sizeof(path), "%s", (const char *)gX_LogReportPath);
    gX_LogInReport = 1;
    report = fopen((const char *)path, "w");
    if (!report) {
        gX_LogStatsState.sinkErrors++;
        gX_LogInReport = 0;
        return;
    }
    slot = gX_Error_Get();
    gX_Log_JsonEscape(gX_LogLastErrorMsg, messageEsc, sizeof(messageEsc),
        &truncated);
    gX_Log_JsonEscape(gX_LogState.errorName, nameEsc, sizeof(nameEsc), NULL);
    gX_Log_JsonEscape(gX_LogState.errorDescription, descEsc, sizeof(descEsc),
        NULL);
    gX_Log_JsonEscape(gX_Log_Basename(gX_LogState.errorFileName), fileEsc,
        sizeof(fileEsc), NULL);
    gX_Log_JsonEscape(gX_LogLastErrorSource, sourceEsc, sizeof(sourceEsc),
        NULL);
    gX_Log_JsonEscape(slot ? (const gX_I8 *)slot->message
        : (const gX_I8 *)"", slotMsgEsc, sizeof(slotMsgEsc), NULL);
    gX_Log_JsonEscape(slot ? gX_Log_Basename(slot->file)
        : (const gX_I8 *)"", slotFileEsc, sizeof(slotFileEsc), NULL);
    fprintf(report,
        "{\"schema\":1,\"seq\":%llu,\"frame\":%llu,\"thread\":%llu,"
        "\"module\":\"%s\",\"level\":\"ERROR\",\"source\":\"%s\","
        "\"line\":%d,\"message\":\"%s\",\"truncated\":%s,"
        "\"error\":{\"code\":%d,\"name\":\"%s\",\"description\":\"%s\","
        "\"file\":\"%s\",\"line\":%d},"
        "\"last_error\":{\"code\":%d,\"message\":\"%s\",\"file\":\"%s\","
        "\"line\":%d}}\n",
        (unsigned long long)(gX_LogLastErrorSeq > 0
            ? (gX_U64)gX_LogLastErrorSeq : 0ull),
        (unsigned long long)gX_LogFrame,
        (unsigned long long)gX_Log_ThreadId(),
        (const char *)gX_Log_GetModuleName(gX_LogLastErrorModule),
        (const char *)sourceEsc, (gX_I32)gX_LogLastErrorLine,
        (const char *)messageEsc, truncated ? "true" : "false",
        gX_LogState.errorCode, (const char *)nameEsc,
        (const char *)descEsc, (const char *)fileEsc,
        gX_LogState.errorLineNumber, slot ? (gX_I32)slot->code : 0,
        (const char *)slotMsgEsc, (const char *)slotFileEsc,
        slot ? (gX_I32)slot->line : 0);
    if (ferror(report)) gX_LogStatsState.sinkErrors++;
    if (fclose(report) != 0) gX_LogStatsState.sinkErrors++;
    gX_LogInReport = 0;
}

#else
gX_I0 gX_Log_ErrorWriteReport(gX_I0) {
    (void)0;
}
#endif

//opencode: module name lookup
const gX_I8 *gX_Log_GetModuleName(gX_I32 module) {
    switch (module) {
        case gX_LOG_MODULE_DEFAULT:    return "";
        case gX_LOG_MODULE_MAIN:       return "MAIN";
        case gX_LOG_MODULE_GFX:        return "GFX";
        case gX_LOG_MODULE_GUI:        return "GUI";
        case gX_LOG_MODULE_HEAP:       return "HEAP";
        case gX_LOG_MODULE_AUDIO:      return "AUDIO";
        case gX_LOG_MODULE_INPUT:      return "INPUT";
        case gX_LOG_MODULE_SCENE:      return "SCENE";
        case gX_LOG_MODULE_BACKGROUND: return "BG";
        case gX_LOG_MODULE_POSTPROCESS:return "POSTFX";
        case gX_LOG_MODULE_RENDERER:   return "RENDER";
        case gX_LOG_MODULE_COMMON:     return "COMMON";
        case gX_LOG_MODULE_RESOURCE:   return "RES";
        case gX_LOG_MODULE_ARCADE:     return "ARCADE";
        case gX_LOG_MODULE_GAME:       return "GAME";
        case gX_LOG_MODULE_CAMERA:     return "CAM";
        case gX_LOG_MODULE_WRAPPERS:   return "WRAP";
        case gX_LOG_MODULE_SCRIPTING:  return "SCRIPT";
        default: return "";
    }
}

inline static gX_I0 gX_TraceLog_Print_GetColor(gX_I8 *buffer, gX_I32 logTypePrint) {
    if (logTypePrint == gX_LOG_ALL ||
        logTypePrint == gX_LOG_TRACE5 ||
        logTypePrint == gX_LOG_TRACE4 ||
        logTypePrint == gX_LOG_TRACE3 ||
        logTypePrint == gX_LOG_TRACE2 ||
        logTypePrint == gX_LOG_TRACE) {          strcpy(buffer,ANSI_COLOR_BLUE);
    }
    if (logTypePrint == gX_LOG_DEBUG)            strcpy(buffer,ANSI_COLOR_CYAN);
    if (logTypePrint == gX_LOG_INFO ||
        logTypePrint == gX_LOG_NOTICE ) {        strcpy(buffer,ANSI_COLOR_RESET);
    }
    if (logTypePrint == gX_LOG_WARNING       || 
        logTypePrint == gX_LOG_DEBUG_WARNING ||
        logTypePrint == gX_LOG_TRACE_WARNING) {  strcpy(buffer,ANSI_COLOR_YELLOW);
    }
    if (logTypePrint == gX_LOG_ERROR ||
        logTypePrint == gX_LOG_ALERT || 
        logTypePrint == gX_LOG_FATAL) {          strcpy(buffer,ANSI_COLOR_RED);
    }
    if (logTypePrint == gX_LOG_GREEN)            strcpy(buffer,ANSI_COLOR_GREEN);
    if (logTypePrint == gX_LOG_MAGENTA)          strcpy(buffer,ANSI_COLOR_MAGENTA);
}

inline static gX_I0 gX_TraceLog_Print_GetTimeStamp(gX_I8 *buffer, gX_I32 logTypePrint) {
    gX_I32 hour = 0, min = 0, sec = 0, nsec = 0;
    if (gX_LogState.clockRelative) {
        struct timespec now;
        clock_gettime(CLOCK_MONOTONIC, &now);
        gX_I64 elapsed = (gX_I64)(now.tv_sec - gX_LogState.startTime.tv_sec);
        gX_I32 remaining = (gX_I32)(now.tv_nsec - gX_LogState.startTime.tv_nsec);
        if (remaining < 0) { remaining += 1000000000; elapsed--; }
        hour   = (gX_I32)(elapsed / 3600);
        min    = (gX_I32)((elapsed % 3600) / 60);
        sec    = (gX_I32)(elapsed % 60);
        nsec   = remaining;
    } else {
        time_t tim = time(NULL);
        struct tm tm = *localtime(&tim);
        struct timespec ts;
        timespec_get(&ts, TIME_UTC);
        hour = tm.tm_hour;
        min  = tm.tm_min;
        sec  = tm.tm_sec;
        nsec = (gX_I32)ts.tv_nsec;
    }
    gX_I32 div = gX_LogState.secondsDivision;
    if (div <= 0 || div > 9) div = 9;
    gX_I32 precisionDiv = 1;
    for (gX_I32 i = 0; i < 9 - div; i++) precisionDiv *= 10;
    nsec = nsec / precisionDiv;
    gX_I8 tsPrefix = gX_LogState.clockRelative ? '+' : '<';
    gX_I8 tsSuffix = '>';
    gX_I8 tsPart[64];
    snprintf(tsPart, sizeof(tsPart), "%c%02i:%02i:%02i.%0*i%c ",
             tsPrefix, hour, min, sec, div, nsec, tsSuffix);
    const gX_I8 *tag = "";
    switch (logTypePrint) {
        case gX_LOG_ALL:             tag = " ALL "; break;
        case gX_LOG_TRACE5:          tag = "TRACE5"; break;
        case gX_LOG_TRACE4:          tag = "TRACE4"; break;
        case gX_LOG_TRACE3:          tag = "TRACE3"; break;
        case gX_LOG_TRACE2:          tag = "TRACE2"; break;
        case gX_LOG_TRACE:           tag = " TRACE"; break;
        case gX_LOG_DEBUG:           tag = " DEBUG"; break;
        case gX_LOG_INFO:            tag = " INFO "; break;
        case gX_LOG_NOTICE:          tag = "NOTICE"; break;
        case gX_LOG_WARNING:         tag = " WARN "; break;
        case gX_LOG_ERROR:           tag = "ERROR!"; break;
        case gX_LOG_ALERT:           tag = "ALERT!"; break;
        case gX_LOG_FATAL:           tag = "FATAL!"; break;
        case gX_LOG_GREEN:           tag = "GREEN "; break;
        case gX_LOG_MAGENTA:         tag = "MAGEN "; break;
        case gX_LOG_DEBUG_WARNING:   tag = "DWARN"; break;
        case gX_LOG_TRACE_WARNING:   tag = "TWARN"; break;
        default:                     tag = "?????"; break;
    }
    strcat(buffer, tsPart);
    gX_String_Cat(buffer, gX_Text_Format("[%s] ", tag));
}

inline static gX_I0 gX_TraceLog_Print_GetDetails(gX_I8 *buffer, gX_I32 module, gX_I32 logTypePrint) {
    if (logTypePrint <= gX_LOG_DEBUG || logTypePrint == gX_LOG_DEBUG_WARNING || logTypePrint == gX_LOG_TRACE_WARNING || logTypePrint == gX_LOG_TRACE2_WARNING) {
        gX_I32 depth = 0;
        depth = (gX_I32)gX_LogState.stackDepth - 1;
        if (depth > 0) {
            if (depth > (gX_I32)gX_LogState.maxStackDepth) {
                depth = (gX_I32)gX_LogState.maxStackDepth;
                gX_String_Cat(buffer, gX_Text_Format("{%i+} ", depth));
            }
            else {
                gX_String_Cat(buffer, gX_Text_Format("{%i} ", depth));
            }
            gX_String_Cat(buffer, gX_LogState.functionStack[depth]);
            gX_String_Cat(buffer, ": ");
        }
    }
    else {
        const gX_I8 *modName = gX_Log_GetModuleName(module);
        if (modName[0] != '\0') {
            gX_String_Cat(buffer, gX_Text_Format("[%s] ", modName));
        }
    }
}

static gX_I0 gX_Log_ConfigureFileBuffer(FILE *file) {
    if (!file) return;
    setvbuf(file, NULL, gX_LogFileBuffered ? _IOFBF : _IOLBF,
        gX_LogFileBuffered ? (1u << 16) : 0);
}

static gX_I0 gX_Log_FormatPathNumber(gX_I8 *out, gX_I32 outSize,
    gX_I32 number) {
    snprintf((char *)out, (size_t)outSize, "%s.%d",
        (const char *)gX_LogFilePath, number);
}

static gX_I0 gX_Log_ReopenAppend(gX_I0) {
    gX_LogFile = fopen((const char *)gX_LogFilePath, "a");
    gX_Log_ConfigureFileBuffer(gX_LogFile);
}

static gX_I0 gX_Log_RotateFile(gX_I0) {
    gX_I8 oldPath[560];
    gX_I8 newPath[560];
    gX_I32 keep = gX_LogFileKeep;
    if (keep < 1) keep = 1;
    if (keep > 9) keep = 9;
    if (gX_LogFile) {
        if (fflush(gX_LogFile) != 0) gX_LogStatsState.sinkErrors++;
        if (fclose(gX_LogFile) != 0) gX_LogStatsState.sinkErrors++;
        gX_LogFile = NULL;
    }
    for (gX_I32 gen = keep - 1; gen >= 1; gen--) {
        gX_Log_FormatPathNumber(oldPath, sizeof(oldPath), gen);
        gX_Log_FormatPathNumber(newPath, sizeof(newPath), gen + 1);
#if defined(_WIN32)
        remove((const char *)newPath);
#endif
        if (rename((const char *)oldPath, (const char *)newPath) != 0
            && errno != ENOENT) {
            gX_LogStatsState.sinkErrors++;
            gX_Log_ReopenAppend();
            return;
        }
    }
    gX_Log_FormatPathNumber(newPath, sizeof(newPath), 1);
#if defined(_WIN32)
    remove((const char *)newPath);
#endif
    if (rename((const char *)gX_LogFilePath, (const char *)newPath) != 0) {
        gX_LogStatsState.sinkErrors++;
        gX_Log_ReopenAppend();
        return;
    }
    gX_LogFile = fopen((const char *)gX_LogFilePath, "w");
    if (!gX_LogFile) {
        gX_LogStatsState.sinkErrors++;
        return;
    }
    gX_Log_ConfigureFileBuffer(gX_LogFile);
    gX_LogFileBytes = 0;
    gX_LogStatsState.rotations++;
}

static gX_I0 gX_Log_InitSinks(gX_I0) {
    if (gX_LogSinkChecked) return;
    gX_LogSinkChecked = 1;
    const gX_I8 *path = (const gX_I8 *)getenv("GX_LOG_FILE");
    if (path && path[0]) {
        if (strlen((const char *)path) >= sizeof(gX_LogFilePath)) {
            gX_LogStatsState.sinkErrors++;
        } else {
            snprintf((char *)gX_LogFilePath, sizeof(gX_LogFilePath), "%s",
                (const char *)path);
            gX_LogFile = fopen((const char *)gX_LogFilePath, "w");
            if (gX_LogFile) {
                const gX_I8 *buffered =
                    (const gX_I8 *)getenv("GX_LOG_FILE_BUFFERED");
                gX_LogFileBuffered = (buffered && buffered[0] == '1');
                gX_Log_ConfigureFileBuffer(gX_LogFile);
            } else {
                gX_LogStatsState.sinkErrors++;
                gX_TraceLog(gX_LOG_WARNING,
                    "GX_LOG_FILE: cannot open '%s'", gX_LogFilePath);
            }
        }
    }
    const gX_I8 *maxBytes =
        (const gX_I8 *)getenv("GX_LOG_FILE_MAX_BYTES");
    gX_LogFileMaxBytes = gX_Log_ParseUnsigned(maxBytes, 0, 1ull << 30);
    const gX_I8 *keep = (const gX_I8 *)getenv("GX_LOG_FILE_KEEP");
    gX_LogFileKeep = (gX_I32)gX_Log_ParseUnsigned(keep, 3, 9);
    if (gX_LogFileKeep < 1) gX_LogFileKeep = 1;
    gX_LogFileLevel = gX_Log_ParseLevelName(
        (const gX_I8 *)getenv("GX_LOG_FILE_LEVEL"));
    gX_LogConsoleLevel = gX_Log_ParseLevelName(
        (const gX_I8 *)getenv("GX_LOG_CONSOLE_LEVEL"));
    const gX_I8 *json = (const gX_I8 *)getenv("GX_LOG_JSON");
    gX_LogJsonOn = (json && json[0] == '1');
    const gX_I8 *jsonl = (const gX_I8 *)getenv("GX_LOG_JSONL");
    gX_LogJsonlOn = (jsonl && jsonl[0] == '1');
    const gX_I8 *console = (const gX_I8 *)getenv("GX_LOG_CONSOLE");
    if (console && console[0] == '0') gX_LogConsoleOn = 0;
    if (!gX_LogSummaryChecked) {
        const gX_I8 *summary = (const gX_I8 *)getenv("GX_LOG_SUMMARY");
        gX_LogSummaryChecked = 1;
        gX_LogSummaryOn = (summary && summary[0] == '1');
    }
    if ((gX_LogFile || gX_LogSummaryOn) && !gX_LogAtExitRegistered) {
        gX_LogAtExitRegistered = 1;
        atexit(gX_Log_CloseFile);
    }
}

gX_I0 gX_Log_PrintSummary(gX_I0) {
    gX_I8 detail[320];
    gX_I8 line[768];
    gX_TextLine timestamp = { 0 };
    gX_I8 plainTs[sizeof(gX_TextLine)];
    gX_I8 *start = plainTs;
    gX_I8 *end;
    snprintf((char *)detail, sizeof(detail),
        "GX_LOG_SUMMARY: emitted=%llu filtered=%llu deduped=%llu "
        "truncated=%llu ring_overwritten=%llu sink_errors=%llu "
        "rotations=%llu",
        (unsigned long long)gX_LogStatsState.emitted,
        (unsigned long long)gX_LogStatsState.filtered,
        (unsigned long long)gX_LogStatsState.deduped,
        (unsigned long long)gX_LogStatsState.truncated,
        (unsigned long long)gX_LogStatsState.ringOverwritten,
        (unsigned long long)gX_LogStatsState.sinkErrors,
        (unsigned long long)gX_LogStatsState.rotations);
    if (gX_LogJsonOn || gX_LogJsonlOn) {
        gX_TraceLog_Print_GetTimeStamp(timestamp, gX_LOG_INFO);
        snprintf((char *)plainTs, sizeof(plainTs), "%s",
            (const char *)timestamp);
        while (*start == '<' || *start == '+') start++;
        end = strchr((const char *)start, '>');
        if (end) *end = 0;
        if (gX_LogJsonlOn) {
            snprintf((char *)line, sizeof(line),
                "{\"schema\":1,\"seq\":%llu,\"ts\":\"%s\","
                "\"elapsed_us\":%llu,\"frame\":%llu,\"thread\":%llu,"
                "\"level\":\"INFO\",\"module\":\"\",\"section\":\"\","
                "\"event\":\"log_summary\",\"fields\":\"\",\"source\":\"\","
                "\"line\":0,\"func\":\"\",\"truncated\":false,"
                "\"msg\":\"%s\"}",
                (unsigned long long)(++gX_LogSeq), (const char *)start,
                (unsigned long long)gX_Log_ElapsedUs(),
                (unsigned long long)gX_LogFrame,
                (unsigned long long)gX_Log_ThreadId(),
                (const char *)detail);
        } else {
            snprintf((char *)line, sizeof(line),
                "{\"ts\":\"%s\",\"level\":\"INFO\",\"module\":\"\","
                "\"msg\":\"%s\"}", (const char *)start,
                (const char *)detail);
        }
    } else {
        snprintf((char *)line, sizeof(line), "%s", (const char *)detail);
    }
    if (gX_LogFile) {
        if (fputs((const char *)line, gX_LogFile) < 0
            || fputs("\n", gX_LogFile) < 0)
            gX_LogStatsState.sinkErrors++;
        fflush(gX_LogFile);
    }
    if (gX_LogConsoleOn) {
        fputs((const char *)line, stdout);
        fputs("\n", stdout);
        fflush(stdout);
    }
}

static gX_I0 gX_Log_FlushWarning(gX_I32 logTypePrint) {
    if (gX_LogFile && gX_LogFileBuffered
        && logTypePrint >= gX_LOG_WARNING)
        if (fflush(gX_LogFile) != 0) gX_LogStatsState.sinkErrors++;
}

static gX_I0 gX_Log_PrintFormatted(gX_I32 module, gX_I32 logType,
    const gX_I8 *formattedMsg, gX_I1 truncated,
    const gX_I8 *siteFile, gX_I32 siteLine, const gX_I8 *siteFunction) {
    gX_I32 logTypePrint = logType;
    gX_I32 effectiveLevel;
    gX_I32 filterLevel;
    gX_I1 isFatal;
    gX_I1 jsonMode;
    gX_LogContext *context;
    if (gX_LogState.backendMode)
        logTypePrint = gX_Backend_RerouteLogtype(logTypePrint);
    isFatal = (logTypePrint == gX_LOG_FATAL) ? 1 : 0;
    gX_Log_ApplyModuleLevels();
    if (gX_LogState.suppress) {
        gX_LogStatsState.filtered++;
        if (isFatal) exit(EXIT_FAILURE);
        return;
    }
    if (logTypePrint == gX_LOG_TRACE) gX_LogState.furtherTraceLevel = 1;
    effectiveLevel = gX_LogState.globalLevel;
    if (module > 0 && module < gX_LOG_MODULE_COUNT
        && gX_LogState.moduleLevels[module] > 0)
        effectiveLevel = gX_LogState.moduleLevels[module];
    filterLevel = logTypePrint;
    switch (logTypePrint) {
        case gX_LOG_GREEN:
        case gX_LOG_MAGENTA:
        case gX_LOG_DEBUG_NOTICE:
        case gX_LOG_TRACE_NOTICE:
        case gX_LOG_TRACE2_NOTICE:
            filterLevel = gX_LOG_DEBUG;
            break;
        case gX_LOG_DEBUG_WARNING:
        case gX_LOG_TRACE_WARNING:
        case gX_LOG_TRACE2_WARNING:
            filterLevel = gX_LOG_WARNING;
            break;
        default:
            break;
    }
    if (effectiveLevel > filterLevel) {
        gX_LogStatsState.filtered++;
        if (isFatal) exit(EXIT_FAILURE);
        return;
    }
    if (gX_LogRingSetting != 0) {
        if (!gX_LogRingChecked) {
            gX_LogRingChecked = 1;
            const gX_I8 *ring = (const gX_I8 *)getenv("GX_LOG_RING");
            gX_LogRingSetting = (gX_I32)gX_Log_ParseUnsigned(ring, 32,
                GX_LOG_RING_MAX_LINES);
            if (gX_LogRingSetting > 0) {
                gX_LogRing = (gX_I8 *)gX_Malloc(
                    (gX_U32)gX_LogRingSetting * GX_LOG_RING_LINE);
                if (!gX_LogRing) gX_LogRingSetting = 0;
                else gX_LogRingCapacity = (gX_U32)gX_LogRingSetting;
            }
        }
        if (gX_LogRing) {
            gX_I8 *slot = gX_LogRing
                + (gX_LogRingHead * GX_LOG_RING_LINE);
            if (gX_LogRingCount >= gX_LogRingCapacity)
                gX_LogStatsState.ringOverwritten++;
            snprintf((char *)slot, GX_LOG_RING_LINE, "%.*s",
                GX_LOG_RING_LINE - 1, (const char *)formattedMsg);
            gX_LogRingHead = (gX_LogRingHead + 1) % gX_LogRingCapacity;
            if (gX_LogRingCount < gX_LogRingCapacity) gX_LogRingCount++;
        }
    }
    if (!gX_LogDedupChecked) {
        const gX_I8 *dedup = (const gX_I8 *)getenv("GX_LOG_DEDUP");
        gX_LogDedupChecked = 1;
        gX_LogDedupOn = (dedup && dedup[0] == '1');
    }
    if (gX_LogDedupOn && !isFatal) {
        if (strcmp((const char *)formattedMsg,
                (const char *)gX_LogDedupLast) == 0
            && gX_LogDedupLastModule == module
            && gX_LogDedupLastType == logTypePrint) {
            gX_LogDedupCount++;
            gX_LogStatsState.deduped++;
            return;
        }
        if (gX_LogDedupCount > 0) {
            gX_U32 repeats = gX_LogDedupCount;
            gX_LogDedupCount = 0;
            gX_TraceLog(gX_LOG_INFO,
                repeats == 1 ? "GX_LOG: last message repeated once"
                             : "GX_LOG: last message repeated %u times",
                repeats);
        }
        snprintf((char *)gX_LogDedupLast, sizeof(gX_LogDedupLast), "%.*s",
            (int)(sizeof(gX_LogDedupLast) - 1), (const char *)formattedMsg);
        gX_LogDedupLastModule = module;
        gX_LogDedupLastType = logTypePrint;
    }
    if (gX_LogState.stackDepth > gX_LogState.maxStackDepthToLog) {
        gX_LogStatsState.filtered++;
        if (isFatal) exit(EXIT_FAILURE);
        return;
    }
    if ((effectiveLevel > gX_LOG_DEBUG)
        && (logTypePrint == gX_LOG_DEBUG_WARNING)) {
        gX_LogStatsState.filtered++;
        return;
    }
    if ((effectiveLevel > gX_LOG_TRACE)
        && (logTypePrint == gX_LOG_TRACE_WARNING)) {
        gX_LogStatsState.filtered++;
        return;
    }
    if (!gX_LogState.allowGreen && logTypePrint == gX_LOG_GREEN) {
        gX_LogStatsState.filtered++;
        return;
    }
    if (!gX_LogState.allowMagenta && logTypePrint == gX_LOG_MAGENTA) {
        gX_LogStatsState.filtered++;
        return;
    }
    gX_Log_InitSinks();
    jsonMode = (gX_LogJsonlOn || gX_LogJsonOn) ? 1 : 0;
    {
        gX_TextLine color = { 0 };
        gX_TextLine timestamp = { 0 };
        gX_TextLine details = { 0 };
        gX_I8 output[MAX_TRACELOG_MSG_LENGTH * 3 + 1024] = { 0 };
        gX_I8 escaped[MAX_TRACELOG_MSG_LENGTH * 2];
        gX_I8 sectionEsc[GX_LOG_CONTEXT_SECTION * 6 + 2];
        gX_I8 eventEsc[GX_LOG_CONTEXT_EVENT * 6 + 2];
        gX_I8 fieldsEsc[GX_LOG_CONTEXT_FIELDS * 6 + 2];
        gX_I8 sourceEsc[256];
        gX_I8 functionEsc[256];
        gX_I1 anyTruncated = truncated;
        gX_U64 eventSeq = ++gX_LogSeq;
        context = gX_Log_CurrentContext();
        if (context && context->truncated) anyTruncated = 1;
        gX_TraceLog_Print_GetColor(color, logTypePrint);
        gX_TraceLog_Print_GetTimeStamp(timestamp, logTypePrint);
        gX_TraceLog_Print_GetDetails(details, module, logTypePrint);
        if (jsonMode) {
            gX_I8 plainTs[sizeof(gX_TextLine)];
            gX_I8 *start = plainTs;
            gX_I8 *end;
            gX_Log_JsonEscape(formattedMsg, escaped, sizeof(escaped),
                &anyTruncated);
            snprintf((char *)plainTs, sizeof(plainTs), "%s",
                (const char *)timestamp);
            while (*start == '<' || *start == '+') start++;
            end = strchr((const char *)start, '>');
            if (end) *end = 0;
            if (gX_LogJsonlOn) {
                gX_Log_JsonEscape(context ? (const gX_I8 *)context->section
                    : (const gX_I8 *)"", sectionEsc, sizeof(sectionEsc),
                    &anyTruncated);
                gX_Log_JsonEscape(context ? (const gX_I8 *)context->event
                    : (const gX_I8 *)"", eventEsc, sizeof(eventEsc),
                    &anyTruncated);
                gX_Log_JsonEscape(context ? (const gX_I8 *)context->fields
                    : (const gX_I8 *)"", fieldsEsc, sizeof(fieldsEsc),
                    &anyTruncated);
                gX_Log_JsonEscape(gX_Log_Basename(siteFile), sourceEsc,
                    sizeof(sourceEsc), &anyTruncated);
                gX_Log_JsonEscape(siteFunction, functionEsc,
                    sizeof(functionEsc), &anyTruncated);
                snprintf((char *)output, sizeof(output),
                    "{\"schema\":1,\"seq\":%llu,\"ts\":\"%s\","
                    "\"elapsed_us\":%llu,\"frame\":%llu,\"thread\":%llu,"
                    "\"level\":\"%s\",\"module\":\"%s\",\"section\":\"%s\","
                    "\"event\":\"%s\",\"fields\":\"%s\",\"source\":\"%s\","
                    "\"line\":%d,\"func\":\"%s\",\"truncated\":%s,"
                    "\"msg\":\"%s\"}",
                    (unsigned long long)eventSeq, (const char *)start,
                    (unsigned long long)gX_Log_ElapsedUs(),
                    (unsigned long long)gX_LogFrame,
                    (unsigned long long)gX_Log_ThreadId(),
                    (const char *)gX_Log_LevelName(logTypePrint),
                    (const char *)gX_Log_GetModuleName(module),
                    (const char *)sectionEsc, (const char *)eventEsc,
                    (const char *)fieldsEsc, (const char *)sourceEsc,
                    siteLine, (const char *)functionEsc,
                    anyTruncated ? "true" : "false", (const char *)escaped);
            } else {
                snprintf((char *)output, sizeof(output),
                    "{\"ts\":\"%s\",\"level\":\"%s\",\"module\":\"%s\","
                    "\"msg\":\"%s\"}",
                    (const char *)start, (const char *)gX_Log_LevelName(logTypePrint),
                    (const char *)gX_Log_GetModuleName(module),
                    (const char *)escaped);
            }
        } else {
            gX_String_Cat(output, color);
            gX_String_Cat(output, timestamp);
            if (gX_LogState.backendMode) strcat(output, "[BACKEND] ");
            gX_String_Cat(output, details);
            gX_String_Cat(output, formattedMsg);
            strcat(output, "\n");
            strcat(output, ANSI_COLOR_RESET);
        }
        gX_LogStatsState.emitted++;
        if (anyTruncated) gX_LogStatsState.truncated++;
        {
            gX_U64 fileLength = jsonMode
                ? (gX_U64)strlen((const char *)output) + 1ull
                : (gX_U64)strlen((const char *)timestamp)
                    + (gX_LogState.backendMode ? 10ull : 0ull)
                    + (gX_U64)strlen((const char *)details)
                    + (gX_U64)strlen((const char *)formattedMsg) + 1ull;
            gX_I1 fileAllowed = (gX_LogFile && (gX_LogFileLevel < 0
                || filterLevel >= gX_LogFileLevel)) ? 1 : 0;
            gX_I1 consoleAllowed = (gX_LogConsoleLevel < 0
                || filterLevel >= gX_LogConsoleLevel) ? 1 : 0;
            if (fileAllowed && gX_LogFileMaxBytes > 0
                && gX_LogFileBytes > 0
                && gX_LogFileBytes + fileLength > gX_LogFileMaxBytes) {
                gX_Log_RotateFile();
                fileAllowed = (gX_LogFile && (gX_LogFileLevel < 0
                    || filterLevel >= gX_LogFileLevel)) ? 1 : 0;
            }
            if (fileAllowed) {
                if (jsonMode) {
                    fputs((const char *)output, gX_LogFile);
                    fputs("\n", gX_LogFile);
                } else {
                    fputs((const char *)timestamp, gX_LogFile);
                    if (gX_LogState.backendMode) fputs("[BACKEND] ", gX_LogFile);
                    fputs((const char *)details, gX_LogFile);
                    fputs((const char *)formattedMsg, gX_LogFile);
                    fputs("\n", gX_LogFile);
                }
                if (ferror(gX_LogFile)) gX_LogStatsState.sinkErrors++;
                gX_LogFileBytes += fileLength;
                gX_Log_FlushWarning(logTypePrint);
            }
            if (gX_LogConsoleOn && consoleAllowed) {
                fputs((const char *)output, stdout);
                if (jsonMode) fputs("\n", stdout);
                fflush(stdout);
            }
        }
        if (logTypePrint == gX_LOG_WARNING && gX_LogState.warningPlaysound
            && audio.loaded) {
            gX_Sound_Parameters params = { 0 };
            params.volume = 0.25f;
            params.pitch = 1.0f;
            params.pan = 0.0f;
            gX_Sound_Play_Parameters(*(gX_Audio_SoundGet("warning")), params);
        }
        if (logTypePrint >= gX_LOG_NOTICE && logTypePrint < gX_LOG_NONE) {
            gX_Msg_Output_Push_Type(formattedMsg, logTypePrint);
            if (gX_LogState.historyCount < MAX_HISTORY) {
                snprintf((char *)gX_LogState.history[gX_LogState.historyCount],
                    256, "%.*s", 255, (const char *)formattedMsg);
                gX_LogState.history[gX_LogState.historyCount][255] = '\0';
                gX_LogState.historyCount++;
            }
        }
        if (logTypePrint == gX_LOG_ERROR) {
#ifndef GX_LEAN_RELEASE
            gX_I32 written;
            gX_LogLastErrorModule = module;
            gX_LogLastErrorTruncated = truncated;
            written = snprintf((char *)gX_LogLastErrorMsg,
                sizeof(gX_LogLastErrorMsg), "%s", formattedMsg);
            if (written < 0 || written >= (gX_I32)sizeof(gX_LogLastErrorMsg))
                gX_LogLastErrorTruncated = 1;
            written = snprintf((char *)gX_LogLastErrorSource,
                sizeof(gX_LogLastErrorSource), "%s",
                gX_Log_Basename(siteFile));
            if (written < 0 || written >= (gX_I32)sizeof(gX_LogLastErrorSource))
                gX_LogLastErrorTruncated = 1;
            gX_LogLastErrorLine = siteLine;
            gX_LogLastErrorSeq = (gX_I64)eventSeq;
#endif
            gX_Log_ErrorWriteReport();
        }
        if (logTypePrint == gX_LOG_FATAL) exit(EXIT_FAILURE);
    }
}

gX_I0 gX_Log_RingDump(gX_I0) {
    if (!gX_LogRing || gX_LogRingCount == 0) return;
    GX_LOG_WRITE("LOG TAIL (%u lines):\n", gX_LogRingCount);
    gX_U32 start = (gX_LogRingCount < gX_LogRingCapacity)
        ? 0 : gX_LogRingHead;
    for (gX_U32 i = 0; i < gX_LogRingCount; i++) {
        const gX_I8 *line = gX_LogRing
            + (((start + i) % gX_LogRingCapacity) * GX_LOG_RING_LINE);
        GX_LOG_WRITE("  %s\n", line);
    }
}

static gX_I0 gX_Log_EmitVa(gX_I32 module, gX_I32 logType,
    const gX_I8 *siteFile, gX_I32 siteLine, const gX_I8 *siteFunction,
    const gX_I8 *text, va_list args) {
    gX_I8 formattedMsg[MAX_TRACELOG_MSG_LENGTH];
    gX_I32 written;
    formattedMsg[0] = '\0';
    written = vsnprintf((char *)formattedMsg, MAX_TRACELOG_MSG_LENGTH,
        text ? (const char *)text : "", args);
    formattedMsg[MAX_TRACELOG_MSG_LENGTH - 1] = '\0';
    gX_Log_PrintFormatted(module, logType, formattedMsg,
        (written < 0 || written >= MAX_TRACELOG_MSG_LENGTH) ? 1 : 0,
        siteFile, siteLine, siteFunction);
}

gX_I0 gX_Log_Message(gX_I32 module, gX_I32 logType, const gX_I8 *text, ...) {
    va_list args;
    va_start(args, text);
    gX_Log_EmitVa(module, logType, NULL, 0, NULL, text, args);
    va_end(args);
}

gX_I0 gX_Log_MessageAt(gX_I32 module, gX_I32 logType,
    const gX_I8 *file, gX_I32 line, const gX_I8 *function,
    const gX_I8 *text, ...) {
    va_list args;
    va_start(args, text);
    gX_Log_EmitVa(module, logType, file, line, function, text, args);
    va_end(args);
}

gX_I0 gX_TraceLog(gX_I32 logType, const gX_I8 *text, ...) {
    va_list args;
    va_start(args, text);
    gX_Log_EmitVa(gX_LOG_MODULE_DEFAULT, logType, NULL, 0, NULL, text, args);
    va_end(args);
}

gX_I0 gX_TraceLog_Module(gX_I32 module, gX_I32 logType, const gX_I8 *text, ...) {
    va_list args;
    va_start(args, text);
    gX_Log_EmitVa(module, logType, NULL, 0, NULL, text, args);
    va_end(args);
}

gX_I0 gX_TraceLog_Print(gX_I32 logType, const gX_I8 *text, va_list args) {
    gX_Log_EmitVa(gX_LOG_MODULE_DEFAULT, logType, NULL, 0, NULL, text, args);
}

gX_I0 gX_TraceLog_Print_Module(gX_I32 module, gX_I32 logType,
    const gX_I8 *text, va_list args) {
    gX_Log_EmitVa(module, logType, NULL, 0, NULL, text, args);
}

inline gX_I0 gX_TraceLog_SuppressStart(gX_I0) {
    gX_Log_SuppressStart();
}

inline gX_I0 gX_TraceLog_SuppressEnd(gX_I0) {
    gX_Log_SuppressEnd();
}

inline gX_I0 gX_TraceLog_StackIncrement(const gX_I8 *funName) {
    gX_Log_StackPush(funName);
}

inline gX_I0 gX_TraceLog_StackDecrement(gX_I0) {
    gX_Log_StackPop();
}

const gX_I8 *gX_TraceLog_GetModuleName(gX_I32 module) {
    return gX_Log_GetModuleName(module);
}

const gX_I8 *gX_TraceLog_Error_GetName(gX_I0) {
    return gX_LogState.errorName;
}

const gX_I8 *gX_TraceLog_Error_GetDescription(gX_I0) {
    return gX_LogState.errorDescription;
}

gX_I0 gX_TraceLog_Error_WriteReport(gX_I0) {
    gX_Log_ErrorWriteReport();
}
