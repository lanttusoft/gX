/**********************************************************************************************
*
*   [gX: src/common/profiler.c]
*   [common/profiler.c] — frame profiler (checkpoint phases + nested zones)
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

//[ai: idea=GX-I263, reason="hierarchical sections/phases/zones with inclusive/self time and rolling percentiles"]
//[ai: idea=GX-I265] stable overrun/dump events; dump causal tail before the zone list.
#include "profiler.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "log.h"
#include "alloc.h"
#include "json_escape.h"
#include "platform.h"

#define GX_PROFILER_MAX_ENTRIES 192
#define GX_PROFILER_HASH_SIZE   512
#define GX_PROFILER_MAX_DEPTH   32
#define GX_PROFILER_HISTORY     120
#define GX_PROFILER_SAMPLES     32
#define GX_PROFILER_TRACE_DEFAULT_EVENTS 65536
#define GX_PROFILER_FRAME_ZONE  1
#define GX_PROFILER_FRAME_PHASE 2

typedef struct gX_ProfilerSlot {
    gX_I8 name[48];
    gX_I16 parent;
    gX_U8 depth;
    gX_U8 used;
    gX_U32 frameCalls;
    gX_U32 lastCalls;
    gX_U16 sampleCount;
    gX_U16 sampleHead;
    gX_U64 frameNs;
    gX_U64 frameSelfNs;
    gX_U64 lastNs;
    gX_U64 lastSelfNs;
    gX_U64 totalCalls;
} gX_ProfilerSlot;

typedef struct gX_ProfilerFrame {
    gX_I16 slot;
    gX_U8 kind;
    gX_U8 reserved;
    gX_I32 traceIndex;
    gX_U64 startNs;
    gX_U64 childNs;
} gX_ProfilerFrame;

//opencode: GX_PROFILE_TRACE ring — one entry per section/phase/zone instance.
//   Heap-backed (a static ring would blow the lean gate's bss budget) and
//   overwrites the oldest events when full, so long runs keep the tail.
typedef struct gX_ProfilerTraceEvent {
    gX_U64 startNs;
    gX_U64 endNs;
    gX_U64 selfNs;
    gX_I32 slot;
} gX_ProfilerTraceEvent;

static gX_ProfilerTraceEvent *gX_Profiler_TraceEvents;
static gX_U32 gX_Profiler_TraceCapacity;
static gX_U32 gX_Profiler_TraceHead;
static gX_U64 gX_Profiler_TraceTotal;
static gX_I8 gX_Profiler_TracePath[512];
static gX_I1 gX_Profiler_TraceChecked;

//[ai: idea=GX-I263, reason="heap-backed rolling window keeps lean bss bounded"]
static gX_U16 *gX_Profiler_Samples;
static gX_I1 gX_Profiler_SamplesChecked;

//opencode: GX_FRAME_WATCHDOG_MS=<ms> flags frames over the budget with a
//   zone dump + the log tail; GX_FRAME_WATCHDOG_ABORT=1 aborts on the first
//   overrun so the crash handler captures everything.
static gX_F64 gX_Profiler_WatchdogMs = -1.0;
static gX_U64 gX_Profiler_WatchdogHits;
static gX_U64 gX_Profiler_WatchdogLastDump;
static gX_I1 gX_Profiler_DumpEnvChecked;
static gX_I32 gX_Profiler_DumpInterval;

static gX_ProfilerSlot gX_Profiler_Slots[GX_PROFILER_MAX_ENTRIES];
static gX_U32 gX_Profiler_SlotCount;
static gX_U16 *gX_Profiler_HashTable;
static gX_I1 gX_Profiler_HashDisabled;
static gX_ProfilerFrame gX_Profiler_Frames[GX_PROFILER_MAX_DEPTH];
static gX_U32 gX_Profiler_FrameDepth;
static gX_U64 gX_Profiler_LastCheckNs;
static gX_U64 gX_Profiler_FrameStartNs;
static gX_U64 gX_Profiler_LastFrameNs;
static gX_U64 gX_Profiler_FrameIndex;
static gX_F32 gX_Profiler_History[GX_PROFILER_HISTORY];
static gX_U32 gX_Profiler_HistoryCount;
static gX_U32 gX_Profiler_HistoryHead;

static gX_U64 gX_Profiler_Now(gX_I0) {
    return gX_Platform_MonotonicNs();
}

static gX_I32 gX_Profiler_SlotIndex(const gX_ProfilerSlot *slot) {
    return (gX_I32)(slot - gX_Profiler_Slots);
}

static gX_I32 gX_Profiler_TopSlot(gX_I0) {
    if (gX_Profiler_FrameDepth == 0) return -1;
    return gX_Profiler_Frames[gX_Profiler_FrameDepth - 1].slot;
}

//[ai: idea=GX-I349] heap-backed zone-name lookup while keeping slot creation order.
static gX_ProfilerSlot *gX_Profiler_SlotCreate(const gX_I8 *name,
    gX_I32 parent)
{
    gX_ProfilerSlot *slot;
    gX_I32 resolvedParent = -1;
    if (!name || gX_Profiler_SlotCount >= GX_PROFILER_MAX_ENTRIES)
        return NULL;
    if (parent >= 0 && (gX_U32)parent < gX_Profiler_SlotCount)
        resolvedParent = parent;
    slot = &gX_Profiler_Slots[gX_Profiler_SlotCount++];
    memset(slot, 0, sizeof(*slot));
    snprintf((char *)slot->name, sizeof(slot->name), "%s",
        (const char *)name);
    slot->parent = (gX_I16)resolvedParent;
    slot->depth = resolvedParent >= 0
        ? (gX_U8)(gX_Profiler_Slots[resolvedParent].depth + 1) : 0;
    slot->used = 1;
    return slot;
}

static gX_U32 gX_Profiler_NameHash(const gX_I8 *name, gX_U32 limit,
    gX_U32 *length)
{
    const gX_U8 *cursor = (const gX_U8 *)name;
    gX_U32 hash = 2166136261u;
    gX_U32 count = 0;
    while (count < limit && *cursor)
    {
        hash ^= (gX_U32)*cursor++;
        hash *= 16777619u;
        count++;
    }
    if (length) *length = count;
    return hash;
}

static gX_I1 gX_Profiler_HashReady(gX_I0)
{
    if (gX_Profiler_HashDisabled) return 0;
    if (gX_Profiler_HashTable) return 1;
    gX_Profiler_HashTable = (gX_U16 *)gX_Malloc(
        GX_PROFILER_HASH_SIZE * (gX_U32)sizeof(gX_U16));
    if (!gX_Profiler_HashTable)
    {
        gX_Profiler_HashDisabled = 1;
        return 0;
    }
    memset(gX_Profiler_HashTable, 0,
        GX_PROFILER_HASH_SIZE * sizeof(gX_U16));
    return 1;
}

static gX_ProfilerSlot *gX_Profiler_FindLinear(const gX_I8 *name,
    gX_I1 create, gX_I32 parent)
{
    for (gX_U32 i = 0; i < gX_Profiler_SlotCount; i++)
    {
        if (strcmp((const char *)gX_Profiler_Slots[i].name,
                (const char *)name) == 0)
            return &gX_Profiler_Slots[i];
    }
    if (!create) return NULL;
    return gX_Profiler_SlotCreate(name, parent);
}

static gX_ProfilerSlot *gX_Profiler_Find(const gX_I8 *name, gX_I1 create,
    gX_I32 parent)
{
    gX_U32 limit = (gX_U32)sizeof(gX_Profiler_Slots[0].name);
    gX_U32 length = 0;
    gX_U32 hash;
    gX_U32 index;
    gX_ProfilerSlot *slot;
    if (!name) return NULL;
    if (!create && gX_Profiler_SlotCount == 0) return NULL;
    if (gX_Profiler_HashDisabled || !gX_Profiler_HashReady())
        return gX_Profiler_FindLinear(name, create, parent);
    hash = gX_Profiler_NameHash(name, limit, &length);
    if (length < limit)
    {
        index = hash & (GX_PROFILER_HASH_SIZE - 1u);
        for (;;)
        {
            gX_U16 entry = gX_Profiler_HashTable[index];
            if (!entry)
            {
                if (!create
                    || gX_Profiler_SlotCount >= GX_PROFILER_MAX_ENTRIES)
                    return NULL;
                slot = gX_Profiler_SlotCreate(name, parent);
                if (!slot) return NULL;
                gX_Profiler_HashTable[index] = (gX_U16)(
                    (slot - gX_Profiler_Slots) + 1);
                return slot;
            }
            slot = &gX_Profiler_Slots[entry - 1u];
            if (strcmp((const char *)slot->name,
                    (const char *)name) == 0)
                return slot;
            index = (index + 1u) & (GX_PROFILER_HASH_SIZE - 1u);
        }
    }
    if (!create || gX_Profiler_SlotCount >= GX_PROFILER_MAX_ENTRIES)
        return NULL;
    slot = gX_Profiler_SlotCreate(name, parent);
    if (!slot) return NULL;
    gX_Profiler_HashDisabled = 1;
    return slot;
}

//opencode: lazy trace setup — read once on the first frame reset.
static gX_I0 gX_Profiler_TraceInit(gX_I0) {
    gX_U32 capacity;
    const gX_I8 *path;
    const gX_I8 *capEnv;
    if (gX_Profiler_TraceChecked) return;
    gX_Profiler_TraceChecked = 1;
    path = (const gX_I8 *)getenv("GX_PROFILE_TRACE");
    if (!path || !path[0]) return;
    snprintf((char *)gX_Profiler_TracePath, sizeof(gX_Profiler_TracePath),
        "%s", (const char *)path);
    capEnv = (const gX_I8 *)getenv("GX_PROFILE_TRACE_EVENTS");
    capacity = (capEnv && capEnv[0])
        ? (gX_U32)strtoul((const char *)capEnv, NULL, 10)
        : GX_PROFILER_TRACE_DEFAULT_EVENTS;
    if (capacity < 64) capacity = 64;
    gX_Profiler_TraceEvents = (gX_ProfilerTraceEvent *)gX_Malloc(
        capacity * (gX_U32)sizeof(gX_ProfilerTraceEvent));
    if (!gX_Profiler_TraceEvents) {
        gX_Profiler_TracePath[0] = '\0';
        gX_TraceLog(gX_LOG_WARNING, "GX_PROFILE_TRACE: ring allocation failed");
        return;
    }
    gX_Profiler_TraceCapacity = capacity;
    gX_TraceLog(gX_LOG_INFO, "GX_PROFILE_TRACE: recording %u events -> %s",
        capacity, gX_Profiler_TracePath);
}

//[ai: idea=GX-I263]
static gX_I0 gX_Profiler_SamplesInit(gX_I0) {
    gX_U32 bytes;
    if (gX_Profiler_SamplesChecked) return;
    gX_Profiler_SamplesChecked = 1;
    bytes = GX_PROFILER_MAX_ENTRIES * GX_PROFILER_SAMPLES * 2
        * (gX_U32)sizeof(gX_U16);
    gX_Profiler_Samples = (gX_U16 *)gX_Malloc(bytes);
    if (!gX_Profiler_Samples) {
        gX_TraceLog(gX_LOG_WARNING,
            "GX_PROFILE: rolling sample allocation failed");
        return;
    }
    memset(gX_Profiler_Samples, 0, bytes);
}

static gX_U16 *gX_Profiler_SampleAt(gX_U32 slot, gX_U32 sample,
    gX_U32 self) {
    gX_U32 index = (slot * GX_PROFILER_SAMPLES + sample) * 2u + self;
    return &gX_Profiler_Samples[index];
}

static gX_U16 gX_Profiler_Quantize(gX_U64 ns) {
    gX_U64 centiMs = ns / 10000ull;
    if (centiMs > 65535ull) centiMs = 65535ull;
    return (gX_U16)centiMs;
}

static gX_I32 gX_Profiler_TraceReserve(gX_U64 startNs, gX_I32 slot) {
    gX_U32 index;
    gX_ProfilerTraceEvent *event;
    if (!gX_Profiler_TraceEvents || slot < 0) return -1;
    index = gX_Profiler_TraceHead;
    event = &gX_Profiler_TraceEvents[index];
    event->startNs = startNs;
    event->endNs = 0;
    event->selfNs = 0;
    event->slot = slot;
    gX_Profiler_TraceHead = (gX_Profiler_TraceHead + 1)
        % gX_Profiler_TraceCapacity;
    gX_Profiler_TraceTotal++;
    return (gX_I32)index;
}

static gX_I0 gX_Profiler_TraceFinish(gX_I32 index, gX_U64 endNs,
    gX_U64 selfNs) {
    if (index < 0 || !gX_Profiler_TraceEvents) return;
    gX_Profiler_TraceEvents[index].endNs = endNs;
    gX_Profiler_TraceEvents[index].selfNs = selfNs;
}

static gX_I0 gX_Profiler_TraceAdd(gX_U64 startNs, gX_U64 endNs,
    gX_U64 selfNs, gX_I32 slot) {
    gX_I32 index = gX_Profiler_TraceReserve(startNs, slot);
    gX_Profiler_TraceFinish(index, endNs, selfNs);
}

static gX_U32 gX_Profiler_PercentileIndex(gX_U32 count, gX_U32 percent) {
    gX_U32 rank = (count * percent + 99u) / 100u;
    if (rank == 0) rank = 1;
    if (rank > count) rank = count;
    return rank - 1u;
}

static gX_I0 gX_Profiler_Rolling(gX_U32 slotIndex, gX_U32 self,
    gX_U64 *p50, gX_U64 *p95, gX_U64 *maxNs) {
    gX_U64 values[GX_PROFILER_SAMPLES];
    gX_ProfilerSlot *slot = &gX_Profiler_Slots[slotIndex];
    gX_U32 count = slot->sampleCount;
    gX_U32 start;
    *p50 = 0;
    *p95 = 0;
    *maxNs = 0;
    if (!gX_Profiler_Samples || count == 0) return;
    if (count > GX_PROFILER_SAMPLES) count = GX_PROFILER_SAMPLES;
    start = (slot->sampleHead + GX_PROFILER_SAMPLES - count)
        % GX_PROFILER_SAMPLES;
    for (gX_U32 i = 0; i < count; i++) {
        gX_U32 sample = (start + i) % GX_PROFILER_SAMPLES;
        values[i] = (gX_U64)(*gX_Profiler_SampleAt(slotIndex, sample, self))
            * 10000ull;
    }
    for (gX_U32 i = 1; i < count; i++) {
        gX_U64 key = values[i];
        gX_U32 j = i;
        while (j > 0 && values[j - 1] > key) {
            values[j] = values[j - 1];
            j--;
        }
        values[j] = key;
    }
    *p50 = values[gX_Profiler_PercentileIndex(count, 50)];
    *p95 = values[gX_Profiler_PercentileIndex(count, 95)];
    *maxNs = values[count - 1];
}

gX_I0 gX_Profiler_Reset(gX_I0) {
    gX_U64 now;
    gX_F64 frameMs;
    gX_Profiler_TraceInit();
    gX_Profiler_SamplesInit();
    if (gX_Profiler_WatchdogMs < 0.0) {
        const gX_I8 *wd = (const gX_I8 *)getenv("GX_FRAME_WATCHDOG_MS");
        gX_Profiler_WatchdogMs = (wd && wd[0])
            ? atof((const char *)wd) : 0.0;
    }
    now = gX_Profiler_Now();
    gX_Profiler_LastFrameNs = (gX_Profiler_FrameStartNs > 0)
        ? now - gX_Profiler_FrameStartNs : 0;
    gX_Profiler_FrameStartNs = now;
    if (gX_Profiler_LastFrameNs > 0) {
        gX_Profiler_History[gX_Profiler_HistoryHead] =
            (gX_F32)((gX_F64)gX_Profiler_LastFrameNs / 1000000.0);
        gX_Profiler_HistoryHead = (gX_Profiler_HistoryHead + 1)
            % GX_PROFILER_HISTORY;
        if (gX_Profiler_HistoryCount < GX_PROFILER_HISTORY)
            gX_Profiler_HistoryCount++;
    }
    for (gX_U32 i = 0; i < gX_Profiler_SlotCount; i++) {
        gX_ProfilerSlot *slot = &gX_Profiler_Slots[i];
        slot->lastNs = slot->frameNs;
        slot->lastSelfNs = slot->frameSelfNs;
        slot->lastCalls = slot->frameCalls;
        if (slot->lastCalls > 0 && gX_Profiler_Samples) {
            gX_U32 head = slot->sampleHead;
            *gX_Profiler_SampleAt(i, head, 0) =
                gX_Profiler_Quantize(slot->lastNs);
            *gX_Profiler_SampleAt(i, head, 1) =
                gX_Profiler_Quantize(slot->lastSelfNs);
            slot->sampleHead = (gX_U16)((head + 1u) % GX_PROFILER_SAMPLES);
            if (slot->sampleCount < GX_PROFILER_SAMPLES)
                slot->sampleCount++;
        }
        slot->frameNs = 0;
        slot->frameSelfNs = 0;
        slot->frameCalls = 0;
    }
    gX_Profiler_FrameDepth = 0;
    frameMs = (gX_F64)gX_Profiler_LastFrameNs / 1000000.0;
    if (gX_Profiler_WatchdogMs > 0.0 && gX_Profiler_LastFrameNs > 0) {
        if (frameMs > gX_Profiler_WatchdogMs) {
            const gX_I8 *abortEnv =
                (const gX_I8 *)getenv("GX_FRAME_WATCHDOG_ABORT");
            gX_I8 fields[96];
            gX_Profiler_WatchdogHits++;
            snprintf((char *)fields, sizeof(fields),
                "frame=%llu budget_ms=%.2f overruns=%llu",
                (unsigned long long)gX_Profiler_FrameIndex,
                gX_Profiler_WatchdogMs,
                (unsigned long long)gX_Profiler_WatchdogHits);
            if (abortEnv && abortEnv[0] == '1') {
                gX_Log_ScopeBegin("profiler", "overrun", fields);
                gX_TraceLog(gX_LOG_ERROR,
                    "GX_WATCHDOG: frame %llu took %.2f ms (budget %.2f ms) "
                    "— aborting",
                    (unsigned long long)gX_Profiler_FrameIndex, frameMs,
                    gX_Profiler_WatchdogMs);
                gX_Log_ScopeEnd();
                abort();
            }
            if (gX_Profiler_WatchdogLastDump == 0
                || gX_Profiler_FrameIndex - gX_Profiler_WatchdogLastDump >= 60) {
                gX_Profiler_WatchdogLastDump = gX_Profiler_FrameIndex;
                gX_Log_ScopeBegin("profiler", "overrun", fields);
                gX_TraceLog(gX_LOG_WARNING,
                    "GX_WATCHDOG: frame %llu took %.2f ms (budget %.2f ms, "
                    "%llu overruns) — zone dump follows",
                    (unsigned long long)gX_Profiler_FrameIndex, frameMs,
                    gX_Profiler_WatchdogMs,
                    (unsigned long long)gX_Profiler_WatchdogHits);
                gX_Log_RingDump();
                gX_Profiler_Dump();
                gX_Log_ScopeEnd();
            }
        }
    }
    gX_Profiler_LastCheckNs = now;
    gX_Profiler_FrameIndex++;
    if (!gX_Profiler_DumpEnvChecked) {
        const gX_I8 *interval =
            (const gX_I8 *)getenv("GX_PROFILE_DUMP");
        gX_Profiler_DumpEnvChecked = 1;
        gX_Profiler_DumpInterval = (interval && interval[0])
            ? atoi((const char *)interval) : 0;
    }
    if (gX_Profiler_DumpInterval > 0
        && (gX_Profiler_FrameIndex % (gX_U64)gX_Profiler_DumpInterval) == 0)
        gX_Profiler_Dump();
}

gX_I0 gX_Profiler_Check(const gX_I8 *name) {
    gX_U64 now = gX_Profiler_Now();
    gX_U64 start = gX_Profiler_LastCheckNs;
    gX_U64 delta = now - start;
    gX_I32 parent = gX_Profiler_TopSlot();
    gX_ProfilerSlot *slot = gX_Profiler_Find(name, 1, parent);
    if (slot) {
        slot->frameNs += delta;
        slot->frameSelfNs += delta;
        slot->frameCalls++;
        slot->totalCalls++;
        gX_Profiler_TraceAdd(start, now, delta,
            gX_Profiler_SlotIndex(slot));
    }
    if (gX_Profiler_FrameDepth > 0)
        gX_Profiler_Frames[gX_Profiler_FrameDepth - 1].childNs += delta;
    gX_Profiler_LastCheckNs = now;
}

gX_I0 gX_Profiler_ZoneBegin(const gX_I8 *name) {
    gX_ProfilerSlot *slot;
    gX_ProfilerFrame *frame;
    gX_I32 parent;
    gX_I32 slotIndex = -1;
    gX_U64 start;
    if (gX_Profiler_FrameDepth >= GX_PROFILER_MAX_DEPTH) return;
    parent = gX_Profiler_TopSlot();
    slot = gX_Profiler_Find(name, 1, parent);
    if (slot) slotIndex = gX_Profiler_SlotIndex(slot);
    start = gX_Profiler_Now();
    frame = &gX_Profiler_Frames[gX_Profiler_FrameDepth];
    frame->slot = (gX_I16)slotIndex;
    frame->kind = GX_PROFILER_FRAME_ZONE;
    frame->reserved = 0;
    frame->startNs = start;
    frame->childNs = 0;
    frame->traceIndex = gX_Profiler_TraceReserve(start, slotIndex);
    gX_Profiler_FrameDepth++;
}

gX_I0 gX_Profiler_ZoneEnd(const gX_I8 *name) {
    gX_ProfilerFrame frame;
    gX_U64 endNs;
    gX_U64 delta;
    gX_U64 selfDelta;
    gX_I32 recursive = 0;
    gX_I32 slotIndex;
    gX_ProfilerSlot *slot = NULL;
    if (gX_Profiler_FrameDepth == 0) return;
    if (gX_Profiler_Frames[gX_Profiler_FrameDepth - 1].kind
        != GX_PROFILER_FRAME_ZONE) return;
    frame = gX_Profiler_Frames[--gX_Profiler_FrameDepth];
    endNs = gX_Profiler_Now();
    delta = endNs - frame.startNs;
    selfDelta = delta > frame.childNs ? delta - frame.childNs : 0;
    gX_Profiler_TraceFinish(frame.traceIndex, endNs, selfDelta);
    for (gX_U32 i = 0; i < gX_Profiler_FrameDepth; i++) {
        if (gX_Profiler_Frames[i].kind == GX_PROFILER_FRAME_ZONE
            && gX_Profiler_Frames[i].slot == frame.slot) {
            recursive = 1;
            break;
        }
    }
    slotIndex = frame.slot;
    if (slotIndex >= 0 && (gX_U32)slotIndex < gX_Profiler_SlotCount) {
        slot = &gX_Profiler_Slots[slotIndex];
        if (!recursive) slot->frameNs += delta;
        slot->frameSelfNs += selfDelta;
        slot->frameCalls++;
        slot->totalCalls++;
    }
    if (gX_Profiler_FrameDepth > 0)
        gX_Profiler_Frames[gX_Profiler_FrameDepth - 1].childNs += delta;
    (void)name;
}

gX_I0 gX_Profiler_SectionBegin(const gX_I8 *name) {
    gX_Profiler_ZoneBegin(name);
}

gX_I0 gX_Profiler_SectionEnd(const gX_I8 *name) {
    gX_Profiler_ZoneEnd(name);
}

gX_I0 gX_Profiler_PhaseBegin(const gX_I8 *name) {
    gX_ProfilerSlot *slot;
    gX_ProfilerFrame *frame;
    gX_I32 parent;
    gX_I32 slotIndex = -1;
    if (gX_Profiler_FrameDepth >= GX_PROFILER_MAX_DEPTH) return;
    parent = gX_Profiler_TopSlot();
    slot = gX_Profiler_Find(name, 1, parent);
    if (slot) slotIndex = gX_Profiler_SlotIndex(slot);
    frame = &gX_Profiler_Frames[gX_Profiler_FrameDepth];
    frame->slot = (gX_I16)slotIndex;
    frame->kind = GX_PROFILER_FRAME_PHASE;
    frame->reserved = 0;
    frame->traceIndex = -1;
    frame->startNs = 0;
    frame->childNs = 0;
    gX_Profiler_FrameDepth++;
}

gX_I0 gX_Profiler_PhaseEnd(const gX_I8 *name) {
    gX_ProfilerFrame frame;
    gX_U64 now;
    gX_U64 start;
    gX_U64 delta;
    gX_U64 selfDelta;
    gX_I32 slotIndex;
    gX_I32 frameIndex;
    frameIndex = (gX_I32)gX_Profiler_FrameDepth - 1;
    while (frameIndex >= 0
        && gX_Profiler_Frames[frameIndex].kind
            != GX_PROFILER_FRAME_PHASE)
        frameIndex--;
    if (frameIndex < 0) return;
    frame = gX_Profiler_Frames[frameIndex];
    gX_Profiler_FrameDepth = (gX_U32)frameIndex;
    now = gX_Profiler_Now();
    start = gX_Profiler_LastCheckNs;
    delta = now - start;
    selfDelta = delta > frame.childNs ? delta - frame.childNs : 0;
    slotIndex = frame.slot;
    if (slotIndex >= 0 && (gX_U32)slotIndex < gX_Profiler_SlotCount) {
        gX_ProfilerSlot *slot = &gX_Profiler_Slots[slotIndex];
        slot->frameNs += delta;
        slot->frameSelfNs += selfDelta;
        slot->frameCalls++;
        slot->totalCalls++;
        gX_Profiler_TraceAdd(start, now, selfDelta, slotIndex);
    }
    if (gX_Profiler_FrameDepth > 0)
        gX_Profiler_Frames[gX_Profiler_FrameDepth - 1].childNs += delta;
    gX_Profiler_LastCheckNs = now;
    (void)name;
}

gX_I0 gX_Profiler_TraceWrite(gX_I0) {
    gX_U32 capacity;
    gX_U32 count;
    gX_U32 first;
    gX_U32 written = 0;
    gX_U64 baseNs = 0;
    FILE *file;
    if (!gX_Profiler_TraceEvents || !gX_Profiler_TracePath[0]) return;
    file = fopen((const char *)gX_Profiler_TracePath, "w");
    if (!file) {
        gX_TraceLog(gX_LOG_WARNING, "GX_PROFILE_TRACE: cannot write '%s'",
            gX_Profiler_TracePath);
        return;
    }
    capacity = gX_Profiler_TraceCapacity;
    count = (gX_Profiler_TraceTotal < capacity)
        ? (gX_U32)gX_Profiler_TraceTotal : capacity;
    first = (gX_Profiler_TraceTotal < capacity)
        ? 0 : gX_Profiler_TraceHead;
    for (gX_U32 i = 0; i < count; i++) {
        const gX_ProfilerTraceEvent *event =
            &gX_Profiler_TraceEvents[(first + i) % capacity];
        if (event->startNs && event->endNs >= event->startNs
            && (baseNs == 0 || event->startNs < baseNs))
            baseNs = event->startNs;
    }
    fprintf(file, "{\"traceEvents\":[");
    for (gX_U32 i = 0; i < count; i++) {
        const gX_ProfilerTraceEvent *event =
            &gX_Profiler_TraceEvents[(first + i) % capacity];
        const gX_ProfilerSlot *slot;
        const gX_I8 *parentName;
        if (event->slot < 0
            || (gX_U32)event->slot >= gX_Profiler_SlotCount) continue;
        if (!event->startNs || event->endNs < event->startNs) continue;
        slot = &gX_Profiler_Slots[event->slot];
        parentName = (slot->parent >= 0
            && (gX_U32)slot->parent < gX_Profiler_SlotCount)
            ? gX_Profiler_Slots[slot->parent].name
            : (const gX_I8 *)"-";
        if (written) fputs(",", file);
        fputs("{\"name\":\"", file);
        gX_JSON_EscapeFile(file, slot->name);
        fputs("\",\"ph\":\"X\",", file);
        fprintf(file, "\"ts\":%.3f,"
            "\"dur\":%.3f,\"pid\":1,\"tid\":1,\"args\":{\"parent\":\"",
            (gX_F64)(event->startNs - baseNs) / 1000.0,
            (gX_F64)(event->endNs - event->startNs) / 1000.0);
        gX_JSON_EscapeFile(file, parentName);
        fprintf(file, "\","
            "\"depth\":%u,\"slot\":%d,\"self_ms\":%.3f}}",
            (gX_U32)slot->depth, (gX_I32)event->slot,
            (gX_F64)event->selfNs / 1000000.0);
        written++;
    }
    fprintf(file, "]}\n");
    fclose(file);
    gX_TraceLog(gX_LOG_INFO, "GX_PROFILE_TRACE: %u events -> %s",
        written, gX_Profiler_TracePath);
}

gX_I0 gX_Profiler_Dump(gX_I0) {
    gX_F64 frameMs = (gX_F64)gX_Profiler_LastFrameNs / 1000000.0;
    gX_F32 minMs = 0.0f;
    gX_F32 maxMs = 0.0f;
    gX_F64 avgMs = 0.0;
    gX_I8 fields[96];
    if (gX_Profiler_HistoryCount > 0) {
        minMs = gX_Profiler_History[0];
        for (gX_U32 hi = 0; hi < gX_Profiler_HistoryCount; hi++) {
            gX_F32 sample = gX_Profiler_History[hi];
            if (sample < minMs) minMs = sample;
            if (sample > maxMs) maxMs = sample;
            avgMs += (gX_F64)sample;
        }
        avgMs /= (gX_F64)gX_Profiler_HistoryCount;
    }
    snprintf((char *)fields, sizeof(fields), "frame=%llu entries=%u",
        (unsigned long long)gX_Profiler_FrameIndex,
        (unsigned)gX_Profiler_SlotCount);
    gX_Log_ScopeBegin("profiler", "dump", fields);
    gX_TraceLog(gX_LOG_INFO,
        "GX_PROFILE: frame=%llu total_ms=%.2f min_ms=%.2f avg_ms=%.2f "
        "max_ms=%.2f history=%u entries=%u",
        (unsigned long long)gX_Profiler_FrameIndex, frameMs,
        (gX_F64)minMs, avgMs, (gX_F64)maxMs, gX_Profiler_HistoryCount,
        gX_Profiler_SlotCount);
    for (gX_U32 i = 0; i < gX_Profiler_SlotCount; i++) {
        const gX_ProfilerEntry *entry = gX_Profiler_Entry(i);
        gX_F64 ms;
        gX_F64 pct;
        if (!entry || entry->lastCalls == 0) continue;
        ms = (gX_F64)entry->lastNs / 1000000.0;
        pct = (gX_Profiler_LastFrameNs > 0)
            ? 100.0 * (gX_F64)entry->lastNs
                / (gX_F64)gX_Profiler_LastFrameNs : 0.0;
        gX_TraceLog(gX_LOG_INFO,
            "GX_PROFILE:   name=%s calls=%u ms=%.3f pct=%.1f "
            "self_ms=%.3f self_pct=%.1f p50_ms=%.3f p95_ms=%.3f max_ms=%.3f "
            "self_p50_ms=%.3f self_p95_ms=%.3f self_max_ms=%.3f "
            "depth=%u parent=%d index=%u window=%u total_calls=%llu",
            (const char *)entry->name, entry->lastCalls, ms, pct,
            (gX_F64)entry->lastSelfNs / 1000000.0,
            (gX_Profiler_LastFrameNs > 0)
                ? 100.0 * (gX_F64)entry->lastSelfNs
                    / (gX_F64)gX_Profiler_LastFrameNs : 0.0,
            (gX_F64)entry->rollingP50Ns / 1000000.0,
            (gX_F64)entry->rollingP95Ns / 1000000.0,
            (gX_F64)entry->rollingMaxNs / 1000000.0,
            (gX_F64)entry->rollingSelfP50Ns / 1000000.0,
            (gX_F64)entry->rollingSelfP95Ns / 1000000.0,
            (gX_F64)entry->rollingSelfMaxNs / 1000000.0,
            entry->depth, (gX_I32)entry->parent, i, entry->window,
            (unsigned long long)entry->totalCalls);
    }
    gX_Log_ScopeEnd();
}

gX_U32 gX_Profiler_EntryCount(gX_I0) {
    return gX_Profiler_SlotCount;
}

const gX_ProfilerEntry *gX_Profiler_Entry(gX_U32 index) {
    static gX_ProfilerEntry entry;
    gX_ProfilerSlot *slot;
    if (index >= gX_Profiler_SlotCount) return NULL;
    slot = &gX_Profiler_Slots[index];
    entry.name = slot->name;
    entry.lastNs = slot->lastNs;
    entry.lastCalls = slot->lastCalls;
    entry.lastSelfNs = slot->lastSelfNs;
    entry.totalCalls = slot->totalCalls;
    entry.parent = (gX_I32)slot->parent;
    entry.depth = (gX_U32)slot->depth;
    entry.window = (gX_U32)slot->sampleCount;
    gX_Profiler_Rolling(index, 0, &entry.rollingP50Ns,
        &entry.rollingP95Ns, &entry.rollingMaxNs);
    gX_Profiler_Rolling(index, 1, &entry.rollingSelfP50Ns,
        &entry.rollingSelfP95Ns, &entry.rollingSelfMaxNs);
    return &entry;
}

gX_F64 gX_Profiler_FrameMs(gX_I0) {
    return (gX_F64)gX_Profiler_LastFrameNs / 1000000.0;
}

gX_U32 gX_Profiler_HistoryCopy(gX_F32 *out, gX_U32 max) {
    gX_U32 count;
    gX_U32 start;
    if (!out || max == 0) return 0;
    count = gX_Profiler_HistoryCount < max
        ? gX_Profiler_HistoryCount : max;
    start = (gX_Profiler_HistoryHead + GX_PROFILER_HISTORY
        - gX_Profiler_HistoryCount) % GX_PROFILER_HISTORY;
    for (gX_U32 hi = 0; hi < count; hi++)
        out[hi] = gX_Profiler_History[(start + hi) % GX_PROFILER_HISTORY];
    return count;
}

gX_I0 gX_Profiler_Shutdown(gX_I0) {
    if (gX_Profiler_TraceEvents) {
        gX_Free((gX_I0 *)gX_Profiler_TraceEvents);
        gX_Profiler_TraceEvents = NULL;
    }
    if (gX_Profiler_Samples) {
        gX_Free((gX_I0 *)gX_Profiler_Samples);
        gX_Profiler_Samples = NULL;
    }
    if (gX_Profiler_HashTable)
    {
        gX_Free((gX_I0 *)gX_Profiler_HashTable);
        gX_Profiler_HashTable = NULL;
    }
    gX_Profiler_HashDisabled = 0;
    memset(gX_Profiler_Slots, 0, sizeof(gX_Profiler_Slots));
    memset(gX_Profiler_Frames, 0, sizeof(gX_Profiler_Frames));
    memset(gX_Profiler_History, 0, sizeof(gX_Profiler_History));
    gX_Profiler_TracePath[0] = '\0';
    gX_Profiler_TraceCapacity = 0;
    gX_Profiler_TraceHead = 0;
    gX_Profiler_TraceTotal = 0;
    gX_Profiler_TraceChecked = 0;
    gX_Profiler_SamplesChecked = 0;
    gX_Profiler_SlotCount = 0;
    gX_Profiler_FrameDepth = 0;
    gX_Profiler_LastCheckNs = 0;
    gX_Profiler_FrameStartNs = 0;
    gX_Profiler_LastFrameNs = 0;
    gX_Profiler_FrameIndex = 0;
    gX_Profiler_HistoryCount = 0;
    gX_Profiler_HistoryHead = 0;
    gX_Profiler_WatchdogMs = -1.0;
    gX_Profiler_WatchdogHits = 0;
    gX_Profiler_WatchdogLastDump = 0;
    gX_Profiler_DumpEnvChecked = 0;
    gX_Profiler_DumpInterval = 0;
}
