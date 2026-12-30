#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

# [ai: idea=GX-I263] display-free controls for profiler hierarchy, rolling
# detail, structured dump/trace validation and call-site contracts.

import copy
import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest

import profile_check as gate


ROOT = Path(__file__).resolve().parents[1]

# [ai: idea=GX-I349] hash-backed zone lookup controls and native probe.
def compile_probe(source, defines=()):
    with tempfile.TemporaryDirectory(prefix="gx_profiler_hash_") as directory:
        path = Path(directory)
        (path / "probe.c").write_text(source)
        compiler = shlex.split(os.environ.get("CC", "cc"))
        subprocess.run([*compiler, "-std=gnu11", "-O0", "-g", "-Wall",
                        "-Wextra", "-Werror", *defines,
                        str(path / "probe.c"), "-o", str(path / "probe")],
                       check=True)
        return subprocess.run([str(path / "probe")], check=True,
                              capture_output=True, text=True).stdout


def entry(index, name, parent, depth, calls=1, total_calls=None,
          ms=5.0, self_ms=2.0, p50=4.0, p95=5.0, maximum=6.0,
          self_p50=1.0, self_p95=2.0, self_max=3.0, window=32):
    if total_calls is None:
        total_calls = calls
    return {
        "name": name, "calls": calls, "ms": ms, "pct": ms * 10.0,
        "self_ms": self_ms, "self_pct": self_ms * 10.0,
        "p50_ms": p50, "p95_ms": p95, "max_ms": maximum,
        "self_p50_ms": self_p50, "self_p95_ms": self_p95,
        "self_max_ms": self_max, "depth": depth, "parent": parent,
        "index": index, "window": window, "total_calls": total_calls,
    }


def dump_line(row):
    return (
        "GX_PROFILE:   name={name} calls={calls} ms={ms:.3f} "
        "pct={pct:.1f} self_ms={self_ms:.3f} self_pct={self_pct:.1f} "
        "p50_ms={p50_ms:.3f} p95_ms={p95_ms:.3f} max_ms={max_ms:.3f} "
        "self_p50_ms={self_p50_ms:.3f} self_p95_ms={self_p95_ms:.3f} "
        "self_max_ms={self_max_ms:.3f} depth={depth} parent={parent} "
        "index={index} window={window} total_calls={total_calls}".format(
            **row))


def fixture_entries():
    rows = []
    def add(name, parent=-1, **extra):
        depth = 0 if parent < 0 else rows[parent]["depth"] + 1
        rows.append(entry(len(rows), name, parent, depth, **extra))
        return len(rows) - 1
    add("section:update", ms=4.0, self_ms=1.0, p50=3.0, p95=4.0, maximum=5.0)
    add("section:draw", ms=6.0, self_ms=2.0, p50=5.0, p95=6.0, maximum=7.0)
    add("renderer", 0, ms=2.0, self_ms=1.0)
    add("gui", 0, ms=1.0, self_ms=0.5, p50=1.0, p95=1.0, maximum=1.0,
        self_p50=0.5, self_p95=0.5, self_max=0.5)
    add("input", 0, ms=0.5, self_ms=0.5, p50=0.5, p95=0.5, maximum=0.5,
        self_p50=0.5, self_p95=0.5, self_max=0.5)
    add("settings", 0, ms=0.2, self_ms=0.2, p50=0.2, p95=0.2, maximum=0.2,
        self_p50=0.2, self_p95=0.2, self_max=0.2)
    modules_update = add("renderer:modules_update", 2, ms=1.5, self_ms=1.2)
    add("module:gfx:update", modules_update, ms=1.4, self_ms=1.4,
        p50=1.4, p95=1.4, maximum=1.5, self_p50=1.4, self_p95=1.4,
        self_max=1.5)
    renderer_draw = add("renderer draw", 1, ms=5.0, self_ms=0.5,
                        p50=4.5, p95=5.0, maximum=5.5,
                        self_p50=0.4, self_p95=0.5, self_max=0.6)
    modules_draw = add("renderer:modules", renderer_draw, ms=4.8,
                       self_ms=0.3, p50=4.3, p95=4.8, maximum=5.0,
                       self_p50=0.2, self_p95=0.3, self_max=0.4)
    gfx_draw = add("module:gfx:draw", modules_draw, ms=4.7, self_ms=0.2,
                   p50=4.2, p95=4.7, maximum=4.9,
                   self_p50=0.1, self_p95=0.2, self_max=0.25)
    for name in (
            "pass:shadow", "pass:reflections", "pass:scene_setup",
            "pass:clusters", "pass:opaque", "pass:present",
            "pass:overlays", "pass:bloom", "pass:ui_extra", "pass:extra"):
        add(name, gfx_draw, ms=0.4, self_ms=0.3, p50=0.3, p95=0.4,
            maximum=0.5, self_p50=0.2, self_p95=0.3, self_max=0.35)
    add("gui:canvas_updates", 3, ms=0.8, self_ms=0.8, p50=0.7, p95=0.8,
        maximum=0.9, self_p50=0.7, self_p95=0.8, self_max=0.9)
    return rows


def fixture_log(rows, frame=60, total_ms=10.0):
    lines = [
        f"GX_PROFILE: frame={frame} total_ms={total_ms:.2f} "
        f"min_ms=5.00 avg_ms=8.00 max_ms=12.00 history=60 "
        f"entries={len(rows)}"]
    lines.extend(dump_line(row) for row in rows)
    return "\n".join(lines) + "\n"


def fixture_trace():
    events = []
    def add(name, depth, parent, dur=1000.0, ts=None, self_ms=None):
        if ts is None:
            ts = len(events) * 1000.0
        if self_ms is None:
            self_ms = dur / 4000.0
        events.append({
            "name": name, "ph": "X", "ts": ts, "dur": dur,
            "pid": 1, "tid": 1,
            "args": {"parent": parent, "depth": depth,
                     "slot": len(events), "self_ms": self_ms},
        })
    add("section:update", 0, "-")
    add("renderer", 1, "section:update")
    add("renderer:modules_update", 2, "renderer")
    add("gui", 1, "section:update")
    add("gui:canvas_updates", 2, "gui")
    add("section:draw", 0, "-")
    add("renderer draw", 1, "section:draw")
    add("pass:shadow", 2, "renderer draw")
    add("pass:opaque", 3, "pass:shadow")
    for index in range(70):
        add("gui:canvas_updates", 2, "gui", dur=500.0)
    return {"traceEvents": events}


class ProfilerDumpTests(unittest.TestCase):
    def test_extended_dump_round_trip_and_legacy_compatibility(self):
        rows = fixture_entries()
        log = fixture_log(rows)
        frame, entries, legacy = gate.parse_last_dump(log)
        self.assertEqual(int(frame[0]), 60)
        self.assertEqual(len(entries), len(rows))
        self.assertEqual(entries[0]["name"], "section:update")
        by_name, phase_sum, zones = gate.validate_entries(
            entries, legacy, 10.0)
        self.assertIn("renderer:modules_update", by_name)
        self.assertIn("renderer draw", by_name)
        self.assertGreaterEqual(len(zones), 10)
        self.assertLessEqual(phase_sum, 15.0)
        old_line = (
            "GX_PROFILE:   name=renderer calls=1 ms=2.000 pct=20.0\n")
        self.assertEqual(gate.ENTRY_RE.findall(old_line),
                         [("renderer", "1", "2.000", "20.0")])
        old_frame = (
            "GX_PROFILE: frame=60 total_ms=10.00 min_ms=5.00 "
            "avg_ms=8.00 max_ms=12.00 history=60 entries=40\n")
        self.assertEqual(gate.FRAME_RE.findall(old_frame), [
            ("60", "10.00", "5.00", "8.00", "12.00", "60", "40")])

    def test_parse_last_dump_ignores_earlier_blocks(self):
        rows = fixture_entries()
        old = fixture_log([entry(0, "old", -1, 0)], frame=30)
        new = fixture_log(rows, frame=60)
        frame, entries, legacy = gate.parse_last_dump(old + new)
        self.assertEqual(int(frame[0]), 60)
        self.assertNotIn("old", {row["name"] for row in entries})
        self.assertEqual(len(legacy), len(rows) - 1)

    def test_validation_rejects_broken_rolling_and_hierarchy(self):
        rows = fixture_entries()
        log = fixture_log(rows)
        _, entries, legacy = gate.parse_last_dump(log)
        mutations = (
            ("rolling order", lambda data: data[0].__setitem__(
                "p50_ms", 99.0)),
            ("self exceeds", lambda data: data[0].__setitem__(
                "self_ms", data[0]["ms"] + 5.0)),
            ("missing parent", lambda data: data[2].__setitem__(
                "parent", 999)),
            ("parent depth", lambda data: data[2].__setitem__(
                "depth", 4)),
            ("section root", lambda data: data[1].__setitem__(
                "parent", 0)),
        )
        for label, mutate in mutations:
            with self.subTest(label=label):
                candidate = copy.deepcopy(entries)
                mutate(candidate)
                with self.assertRaises(RuntimeError):
                    gate.validate_entries(candidate, legacy, 10.0)

    def test_validation_requires_pass_and_content_coverage(self):
        rows = fixture_entries()
        _, entries, legacy = gate.parse_last_dump(fixture_log(rows))
        passless = [row for row in copy.deepcopy(entries)
                    if row["name"] != "pass:present"]
        passless_legacy = [row for row in legacy if row[0] != "pass:present"]
        with self.assertRaisesRegex(RuntimeError, "missing pass coverage"):
            gate.validate_entries(passless, passless_legacy, 10.0)
        contentless = copy.deepcopy(entries)
        for row in contentless:
            if row["name"] == "module:gfx:draw":
                row["name"] = "module:other:draw"
        contentless_legacy = [
            ("module:other:draw",) + row[1:]
            if row[0] == "module:gfx:draw" else row for row in legacy]
        with self.assertRaisesRegex(RuntimeError, "missing content coverage"):
            gate.validate_entries(contentless, contentless_legacy, 10.0)


class ProfilerTraceTests(unittest.TestCase):
    def test_structured_trace_accepts_parents_depth_and_self(self):
        document = fixture_trace()
        events, names = gate.validate_trace(document)
        self.assertGreaterEqual(len(events), 50)
        self.assertIn("renderer:modules_update", names)
        self.assertIn("section:draw", names)
        self.assertIn("pass:opaque", names)

    def test_trace_rejects_missing_args_and_bad_self_time(self):
        mutated = fixture_trace()
        del mutated["traceEvents"][0]["args"]
        with self.assertRaisesRegex(RuntimeError, "lacks args"):
            gate.validate_trace(mutated)
        mutated = fixture_trace()
        mutated["traceEvents"][1]["args"]["self_ms"] = 999.0
        with self.assertRaisesRegex(RuntimeError, "self_ms exceeds dur"):
            gate.validate_trace(mutated)
        mutated = fixture_trace()
        mutated["traceEvents"][0]["args"]["parent"] = "renderer"
        with self.assertRaisesRegex(RuntimeError, "root parent"):
            gate.validate_trace(mutated)
        mutated = fixture_trace()
        for event in mutated["traceEvents"]:
            if event["name"].startswith("pass:"):
                event["name"] = "renamed"
        with self.assertRaisesRegex(RuntimeError, "pass zones"):
            gate.validate_trace(mutated)


class ProfilerSourceContractTests(unittest.TestCase):
    def test_header_and_core_expose_hierarchy_and_rolling(self):
        header = (ROOT / "src/common/profiler.h").read_text()
        source = (ROOT / "src/common/profiler.c").read_text()
        for token in (
                "gX_Profiler_SectionBegin", "gX_Profiler_SectionEnd",
                "gX_Profiler_PhaseBegin", "gX_Profiler_PhaseEnd",
                "gX_Profiler_Shutdown", "rollingP50Ns", "rollingP95Ns",
                "rollingMaxNs", "lastSelfNs", "parent", "depth",
                "GX_PROFILE_SECTION_BEGIN"):
            self.assertIn(token, header)
        for token in (
                "GX_PROFILER_MAX_ENTRIES 192",
                "GX_PROFILER_HASH_SIZE   512",
                "gX_Profiler_PhaseBegin", "gX_Profiler_PhaseEnd",
                "gX_Profiler_SectionBegin", "gX_Profiler_Shutdown",
                "recursive", "gX_Profiler_Rolling", "self_ms=%.3f",
                "p50_ms=%.3f", r'\"parent\":\"', r'self_ms\":%.3f',
                "gX_JSON_EscapeFile(file, slot->name)",
                "gX_JSON_EscapeFile(file, parentName)",
                "gX_Profiler_HashTable[index]", "gX_Profiler_HashReady",
                "gX_Profiler_NameHash", "gX_Profiler_FindLinear",
                "gX_Profiler_HashDisabled",
                "gX_Free((gX_I0 *)gX_Profiler_HashTable)"):
            self.assertIn(token, source)
        self.assertIn("GX_PROFILER_SAMPLES 32", " ".join(source.split()))

    def test_hash_lookup_native(self):
        source = (ROOT / "src/common/profiler.c").read_text()

        def take(start, end):
            self.assertIn(start, source)
            begin = source.index(start)
            self.assertIn(end, source[begin:])
            return source[begin:source.index(end, begin)]

        macros = take("#define GX_PROFILER_MAX_ENTRIES 192",
                      "typedef struct gX_ProfilerSlot")
        types = take("typedef struct gX_ProfilerSlot",
                     "static gX_ProfilerTraceEvent *gX_Profiler_TraceEvents;")
        state = take("static gX_ProfilerTraceEvent *gX_Profiler_TraceEvents;",
                     "static gX_U64 gX_Profiler_Now(gX_I0)")
        lookup = take(
            "//[ai: idea=GX-I349] heap-backed zone-name lookup",
            "//opencode: lazy trace setup")
        shutdown = source[source.index("gX_I0 gX_Profiler_Shutdown(gX_I0)"):]
        probe = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef void gX_I0;
typedef _Bool gX_I1;
typedef int16_t gX_I16;
typedef int32_t gX_I32;
typedef uint16_t gX_U16;
typedef uint32_t gX_U32;
typedef uint64_t gX_U64;
typedef uint8_t gX_U8;
typedef char gX_I8;
typedef float gX_F32;
typedef double gX_F64;
static int probeFailMalloc;
static int probeStrcmps;
static gX_I0 *gX_Malloc(gX_U32 amount)
{
    if (probeFailMalloc) return NULL;
    return malloc((size_t)amount);
}
static gX_I32 gX_Free(gX_I0 *ptr)
{
    free(ptr);
    return 1;
}
static int probe_strcmp(const char *left, const char *right)
{
    const unsigned char *a = (const unsigned char *)left;
    const unsigned char *b = (const unsigned char *)right;
    probeStrcmps++;
    while (*a && *a == *b)
    {
        a++;
        b++;
    }
    return (int)*a - (int)*b;
}
#define strcmp probe_strcmp
''' + macros + types + state + lookup + shutdown + r'''
static void reset_probe(void)
{
    gX_Profiler_Shutdown();
    probeFailMalloc = 0;
    probeStrcmps = 0;
}
int main(void)
{
    char name[64];
    char longName[64];
    char shortPrefix[48];
    char wrapA[32] = "";
    char wrapB[32] = "";
    gX_ProfilerSlot *slot;
    gX_ProfilerSlot *first;
    gX_U32 hashLength;
    int i;
    int foundA = 0;
    int foundB = 0;
    reset_probe();
    probeFailMalloc = 1;
    assert(gX_Profiler_Find((const gX_I8 *)"missing", 0, -1) == NULL);
    assert(gX_Profiler_HashTable == NULL);
    assert(gX_Profiler_HashDisabled == 0);
    probeFailMalloc = 0;
    assert(gX_Profiler_Find(NULL, 1, -1) == NULL);
    slot = gX_Profiler_Find((const gX_I8 *)"alpha", 1, -1);
    assert(slot == &gX_Profiler_Slots[0]);
    assert(strcmp(slot->name, "alpha") == 0);
    assert(slot->parent == -1 && slot->depth == 0 && slot->used == 1);
    assert(gX_Profiler_SlotCount == 1);
    assert(gX_Profiler_HashTable != NULL && gX_Profiler_HashDisabled == 0);
    assert(gX_Profiler_Find((const gX_I8 *)"alpha", 1, -1) == slot);
    assert(gX_Profiler_Find((const gX_I8 *)"alpha", 0, -1) == slot);
    assert(gX_Profiler_SlotCount == 1);
    assert(gX_Profiler_Find((const gX_I8 *)"missing", 0, -1) == NULL);
    assert(gX_Profiler_Find((const gX_I8 *)"beta", 1, 0)
        == &gX_Profiler_Slots[1]);
    assert(gX_Profiler_Slots[1].parent == 0
        && gX_Profiler_Slots[1].depth == 1);
    assert(gX_Profiler_Find((const gX_I8 *)"gamma", 1, 1)
        == &gX_Profiler_Slots[2]);
    assert(gX_Profiler_Slots[2].parent == 1
        && gX_Profiler_Slots[2].depth == 2);
    assert(gX_Profiler_Find((const gX_I8 *)"delta", 1, 99)
        == &gX_Profiler_Slots[3]);
    assert(gX_Profiler_Slots[3].parent == -1
        && gX_Profiler_Slots[3].depth == 0);
    for (i = 4; i < GX_PROFILER_MAX_ENTRIES; i++)
    {
        snprintf(name, sizeof(name), "zone:%03d", i);
        slot = gX_Profiler_Find((const gX_I8 *)name, 1, -1);
        assert(slot == &gX_Profiler_Slots[i]);
        assert(slot->parent == -1 && slot->depth == 0);
    }
    assert(gX_Profiler_Find((const gX_I8 *)"overflow", 1, -1) == NULL);
    memset(longName, 'x', 48);
    longName[48] = '\0';
    assert(gX_Profiler_Find((const gX_I8 *)longName, 0, -1) == NULL);
    assert(gX_Profiler_Find((const gX_I8 *)longName, 1, -1) == NULL);
    assert(gX_Profiler_HashDisabled == 0);
    probeStrcmps = 0;
    for (i = 0; i < GX_PROFILER_MAX_ENTRIES; i++)
    {
        if (i == 0) strcpy(name, "alpha");
        else if (i == 1) strcpy(name, "beta");
        else if (i == 2) strcpy(name, "gamma");
        else if (i == 3) strcpy(name, "delta");
        else snprintf(name, sizeof(name), "zone:%03d", i);
        slot = gX_Profiler_Find((const gX_I8 *)name, 1, -1);
        assert(slot == &gX_Profiler_Slots[i]);
    }
    assert(probeStrcmps >= GX_PROFILER_MAX_ENTRIES && probeStrcmps < 1000);

    reset_probe();
    memset(shortPrefix, 'm', 47);
    shortPrefix[47] = '\0';
    slot = gX_Profiler_Find((const gX_I8 *)shortPrefix, 1, -1);
    assert(slot == &gX_Profiler_Slots[0]);
    assert(gX_Profiler_HashTable != NULL && gX_Profiler_HashDisabled == 0);
    assert(gX_Profiler_Find((const gX_I8 *)shortPrefix, 0, -1) == slot);
    assert(gX_Profiler_HashDisabled == 0);

    reset_probe();
    memset(longName, 'a', 47);
    longName[47] = 'X';
    longName[48] = '\0';
    memcpy(shortPrefix, longName, 47);
    shortPrefix[47] = '\0';
    slot = gX_Profiler_Find((const gX_I8 *)longName, 0, -1);
    assert(slot == NULL);
    assert(gX_Profiler_HashTable == NULL && gX_Profiler_HashDisabled == 0);
    slot = gX_Profiler_Find((const gX_I8 *)"alpha", 1, -1);
    assert(slot == &gX_Profiler_Slots[0]);
    assert(gX_Profiler_HashTable != NULL && gX_Profiler_HashDisabled == 0);
    assert(gX_Profiler_Find((const gX_I8 *)longName, 0, -1) == NULL);
    assert(gX_Profiler_HashDisabled == 0);
    assert(gX_Profiler_SlotCount == 1);
    reset_probe();
    slot = gX_Profiler_Find((const gX_I8 *)longName, 1, -1);
    assert(slot == &gX_Profiler_Slots[0]);
    assert(strcmp(slot->name, shortPrefix) == 0);
    assert(gX_Profiler_HashDisabled == 1);
    assert(gX_Profiler_Find((const gX_I8 *)shortPrefix, 1, -1) == slot);

    reset_probe();
    memset(shortPrefix, 'a', 47);
    shortPrefix[47] = '\0';
    assert(gX_Profiler_Find((const gX_I8 *)shortPrefix, 1, -1)
        == &gX_Profiler_Slots[0]);
    memcpy(longName, shortPrefix, 47);
    longName[47] = 'X';
    longName[48] = '\0';
    slot = gX_Profiler_Find((const gX_I8 *)longName, 1, -1);
    assert(slot == &gX_Profiler_Slots[1]);
    assert(strcmp(slot->name, shortPrefix) == 0);
    assert(gX_Profiler_HashDisabled == 1);
    first = gX_Profiler_Find((const gX_I8 *)shortPrefix, 1, -1);
    assert(first == &gX_Profiler_Slots[0]);
    slot = gX_Profiler_Find((const gX_I8 *)longName, 1, -1);
    assert(slot == &gX_Profiler_Slots[2]);
    assert(gX_Profiler_SlotCount == 3);
    gX_Profiler_Shutdown();
    assert(gX_Profiler_HashTable == NULL && gX_Profiler_HashDisabled == 0);
    assert(gX_Profiler_SlotCount == 0);
    slot = gX_Profiler_Find((const gX_I8 *)"fresh", 1, -1);
    assert(slot == &gX_Profiler_Slots[0]);
    assert(gX_Profiler_HashTable != NULL && gX_Profiler_HashDisabled == 0);
    gX_Profiler_Shutdown();
    gX_Profiler_Shutdown();
    assert(gX_Profiler_HashTable == NULL && gX_Profiler_SlotCount == 0);

    reset_probe();
    probeFailMalloc = 1;
    slot = gX_Profiler_Find((const gX_I8 *)"zonk", 1, -1);
    assert(slot == &gX_Profiler_Slots[0]);
    assert(gX_Profiler_HashTable == NULL);
    assert(gX_Profiler_HashDisabled == 1);
    probeFailMalloc = 0;
    assert(gX_Profiler_Find((const gX_I8 *)"zonk", 1, -1) == slot);
    assert(gX_Profiler_HashDisabled == 1);
    gX_Profiler_Shutdown();
    assert(gX_Profiler_HashTable == NULL && gX_Profiler_HashDisabled == 0);
    slot = gX_Profiler_Find((const gX_I8 *)"fresh", 1, -1);
    assert(slot == &gX_Profiler_Slots[0]);
    assert(gX_Profiler_HashTable != NULL && gX_Profiler_HashDisabled == 0);

    for (unsigned n = 0; n < 200000; n++)
    {
        snprintf(name, sizeof(name), "wrap:%u", n);
        hashLength = 0;
        if ((gX_Profiler_NameHash((const gX_I8 *)name, 48u,
                &hashLength) & 511u) == 511u)
        {
            if (!foundA)
            {
                strcpy(wrapA, name);
                foundA = 1;
            }
            else
            {
                strcpy(wrapB, name);
                foundB = 1;
                break;
            }
        }
    }
    assert(foundA && foundB);
    reset_probe();
    slot = gX_Profiler_Find((const gX_I8 *)wrapA, 1, -1);
    assert(slot == &gX_Profiler_Slots[0]);
    slot = gX_Profiler_Find((const gX_I8 *)wrapB, 1, -1);
    assert(slot == &gX_Profiler_Slots[1]);
    assert(gX_Profiler_HashTable != NULL && gX_Profiler_HashDisabled == 0);
    assert(gX_Profiler_Find((const gX_I8 *)wrapA, 0, -1)
        == &gX_Profiler_Slots[0]);
    assert(gX_Profiler_Find((const gX_I8 *)wrapB, 0, -1)
        == &gX_Profiler_Slots[1]);
    puts("PROFILER_HASH: PASS");
    return 0;
}
'''
        for defines in ((), ("-DGX_LEAN_RELEASE",)):
            self.assertIn("PROFILER_HASH: PASS",
                          compile_probe(probe, defines))

    def test_main_loop_and_render_passes_are_wired(self):
        loop = (ROOT / "src/main_loop.c").read_text()
        pipeline = (ROOT / "src/renderer/gfx/gfx_pipeline.c").read_text()
        renderer = (ROOT / "src/renderer/renderer.c").read_text()
        for token in ("section:update", "section:draw",
                      "gX_Profiler_PhaseBegin(name)",
                      "gX_Profiler_PhaseEnd(name)",
                      "GX_PROFILE_SECTION_BEGIN",
                      "GX_PROFILE_SECTION_END"):
            self.assertIn(token, loop)
        pass_range = pipeline[pipeline.index("static gX_I0 Pass_RunRange"):
                              pipeline.index("Pass_AuditTarget")]
        for token in ("\"pass:%s\"", "GX_PROFILE_ZONE_BEGIN(zoneName)",
                      "GX_PROFILE_ZONE_END(zoneName)",
                      "gX_RHI_BufferAudit_BeginPass(p->name)",
                      "gX_RHI_BufferAudit_EndPass()"):
            self.assertIn(token, pass_range)
        for token in ("module:\" #field \":update",
                      "module:\" #field \":draw",
                      "module:background:draw"):
            self.assertIn(token, renderer)

    def test_scene_tree_ui_and_docs_are_wired(self):
        panel = (ROOT / "src/tools/gfx/debug_panel.cpp").read_text()
        docs = (ROOT / "docs/debugging.md").read_text()
        manifest = (ROOT / "scripts/fixtures/check_cpu_tests.txt").read_text()
        for token in ("gfx_profiler_tree_row",
                      "ImGui::TreeNodeEx",
                      "ImGuiTreeNodeFlags_Leaf",
                      "TableSetupColumn(\"self\"",
                      "TableSetupColumn(\"p50\"",
                      "TableSetupColumn(\"p95\"",
                      "TableSetupColumn(\"max\"",
                      "rollingP50Ns", "rollingP95Ns", "rollingMaxNs"):
            self.assertIn(token, panel)
        for token in ("section:update", "rolling", "p50", "p95",
                      "self_ms", "Scene panel", "Profiler tree"):
            self.assertIn(token, docs)
        self.assertIn("test_profiler_hierarchy.py", manifest)


if __name__ == "__main__":
    unittest.main()
