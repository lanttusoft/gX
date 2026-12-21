#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#opencode: profiler gate. Runs a gfx scene with GX_PROFILE_DUMP and asserts
#   the dump: a frame total, the main-loop phases and nested zones with calls
#   and sane times, and a phase sum that stays near the frame budget.
# GX-I263: also validates hierarchical parent/depth fields, inclusive/self
#   time, rolling p50/p95/max, pass/content coverage and structured trace args.

import json
import re
import sys
import tempfile
from pathlib import Path

import audit_common as audit


ROOT = audit.ROOT
BIN = audit.BIN
FRAME_RE = re.compile(
    r"GX_PROFILE: frame=(\d+) total_ms=([\d.]+) min_ms=([\d.]+) "
    r"avg_ms=([\d.]+) max_ms=([\d.]+) history=(\d+) entries=(\d+)")
ENTRY_RE = re.compile(
    r"GX_PROFILE:\s+name=([\w:]+) calls=(\d+) ms=([\d.]+) pct=([\d.]+)")
EXT_ENTRY_RE = re.compile(
    r"GX_PROFILE:\s+name=(?P<name>.+?) calls=(?P<calls>\d+) "
    r"ms=(?P<ms>[\d.]+) pct=(?P<pct>[\d.]+) "
    r"self_ms=(?P<self_ms>[\d.]+) self_pct=(?P<self_pct>[\d.]+) "
    r"p50_ms=(?P<p50_ms>[\d.]+) p95_ms=(?P<p95_ms>[\d.]+) "
    r"max_ms=(?P<max_ms>[\d.]+) self_p50_ms=(?P<self_p50_ms>[\d.]+) "
    r"self_p95_ms=(?P<self_p95_ms>[\d.]+) "
    r"self_max_ms=(?P<self_max_ms>[\d.]+) depth=(?P<depth>\d+) "
    r"parent=(?P<parent>-?\d+) index=(?P<index>\d+) "
    r"window=(?P<window>\d+) total_calls=(?P<total_calls>\d+)")
PHASES = ("renderer", "gui", "input", "settings")
SECTIONS = ("section:update", "section:draw")
REQUIRED_PASSES = (
    "pass:shadow", "pass:reflections", "pass:scene_setup", "pass:clusters",
    "pass:opaque", "pass:present", "pass:overlays")
REQUIRED_CONTENT = ("module:gfx:update", "module:gfx:draw")
ROLLING_WINDOW = 32


def parse_entries(block):
    entries = []
    for match in EXT_ENTRY_RE.finditer(block):
        group = match.groupdict()
        entries.append({
            "name": group["name"],
            "calls": int(group["calls"]),
            "ms": float(group["ms"]),
            "pct": float(group["pct"]),
            "self_ms": float(group["self_ms"]),
            "self_pct": float(group["self_pct"]),
            "p50_ms": float(group["p50_ms"]),
            "p95_ms": float(group["p95_ms"]),
            "max_ms": float(group["max_ms"]),
            "self_p50_ms": float(group["self_p50_ms"]),
            "self_p95_ms": float(group["self_p95_ms"]),
            "self_max_ms": float(group["self_max_ms"]),
            "depth": int(group["depth"]),
            "parent": int(group["parent"]),
            "index": int(group["index"]),
            "window": int(group["window"]),
            "total_calls": int(group["total_calls"]),
        })
    return entries


def parse_last_dump(log):
    frames = list(FRAME_RE.finditer(log))
    if not frames:
        raise RuntimeError("no profiler dump")
    last = frames[-1]
    tail = log[last.end():]
    following = FRAME_RE.search(tail)
    if following:
        tail = tail[:following.start()]
    entries = parse_entries(tail)
    legacy_rows = ENTRY_RE.findall(tail)
    return last.groups(), entries, legacy_rows


def validate_entries(entries, legacy_rows, total_ms):
    if not entries:
        raise RuntimeError("no structured per-entry lines")
    by_index = {}
    by_name = {}
    for entry in entries:
        index = entry["index"]
        if index in by_index:
            raise RuntimeError(f"duplicate profiler index {index}")
        if entry["name"] in by_name:
            raise RuntimeError(f"duplicate profiler name {entry['name']}")
        by_index[index] = entry
        by_name[entry["name"]] = entry
        if entry["calls"] < 1:
            raise RuntimeError(f"{entry['name']}: calls={entry['calls']}")
        if entry["total_calls"] < entry["calls"]:
            raise RuntimeError(
                f"{entry['name']}: total_calls < calls")
        if entry["window"] < 1 or entry["window"] > ROLLING_WINDOW:
            raise RuntimeError(
                f"{entry['name']}: bad rolling window {entry['window']}")
        if entry["depth"] > 32:
            raise RuntimeError(
                f"{entry['name']}: implausible depth {entry['depth']}")
        if entry["ms"] < 0.0 or entry["self_ms"] < 0.0:
            raise RuntimeError(f"{entry['name']}: negative time")
        if entry["pct"] < 0.0 or entry["pct"] > 200.0:
            raise RuntimeError(f"{entry['name']}: bad pct {entry['pct']}")
        if entry["self_pct"] < 0.0 or entry["self_pct"] > 200.0:
            raise RuntimeError(
                f"{entry['name']}: bad self_pct {entry['self_pct']}")
        if entry["self_ms"] > entry["ms"] + 0.02:
            raise RuntimeError(
                f"{entry['name']}: self {entry['self_ms']} exceeds "
                f"inclusive {entry['ms']}")
        if entry["self_pct"] > entry["pct"] + 0.2:
            raise RuntimeError(
                f"{entry['name']}: self_pct exceeds pct")
        for prefix in ("", "self_"):
            p50 = entry[f"{prefix}p50_ms"]
            p95 = entry[f"{prefix}p95_ms"]
            maximum = entry[f"{prefix}max_ms"]
            if not (0.0 <= p50 <= p95 + 1e-6 <= maximum + 1e-6):
                raise RuntimeError(
                    f"{entry['name']}: {prefix}rolling order "
                    f"{p50}/{p95}/{maximum}")
        if entry["self_p50_ms"] > entry["p50_ms"] + 0.02 \
                or entry["self_p95_ms"] > entry["p95_ms"] + 0.02 \
                or entry["self_max_ms"] > entry["max_ms"] + 0.02:
            raise RuntimeError(
                f"{entry['name']}: self rolling exceeds inclusive")
    for entry in entries:
        parent = entry["parent"]
        if parent == -1:
            if entry["depth"] != 0:
                raise RuntimeError(
                    f"{entry['name']}: root depth {entry['depth']}")
        else:
            if parent not in by_index:
                raise RuntimeError(
                    f"{entry['name']}: missing parent index {parent}")
            if by_index[parent]["depth"] + 1 != entry["depth"]:
                raise RuntimeError(
                    f"{entry['name']}: parent depth mismatch")
    for row in legacy_rows:
        name, calls, ms, pct = row
        if name not in by_name:
            raise RuntimeError(
                f"legacy entry '{name}' missing from structured dump")
        if int(calls) < 1 or float(ms) < 0.0 or float(pct) > 200.0:
            raise RuntimeError(f"{name}: bad legacy fields")
    for section in SECTIONS:
        entry = by_name.get(section)
        if not entry or entry["parent"] != -1 or entry["depth"] != 0:
            raise RuntimeError(f"section '{section}' missing or not root")
    for phase in PHASES:
        entry = by_name.get(phase)
        if not entry:
            raise RuntimeError(f"phase '{phase}' missing from dump")
        if entry["parent"] not in by_index \
                or by_index[entry["parent"]]["name"] not in SECTIONS:
            raise RuntimeError(
                f"phase '{phase}' not parented by a section")
    names = set(by_name)
    zones = [name for name in names if ":" in name]
    if len(zones) < 3:
        raise RuntimeError(f"too few zones: {zones}")
    if max(entry["depth"] for entry in entries) < 2:
        raise RuntimeError("profiler tree has no subsections")
    for pass_name in REQUIRED_PASSES:
        if pass_name not in names:
            raise RuntimeError(f"missing pass coverage '{pass_name}'")
    if len([name for name in names if name.startswith("pass:")]) < 10:
        raise RuntimeError("too few pass zones")
    for content_name in REQUIRED_CONTENT:
        if content_name not in names:
            raise RuntimeError(
                f"missing content coverage '{content_name}'")
    phase_sum = 0.0
    for name, calls, ms, pct in legacy_rows:
        if ":" not in name:
            phase_sum += float(ms)
    if phase_sum > total_ms * 1.5:
        raise RuntimeError(
            f"phase sum {phase_sum:.2f} ms exceeds 1.5x the frame "
            f"({total_ms:.2f} ms)")
    return by_name, phase_sum, zones


def validate_trace(document):
    if not isinstance(document, dict):
        raise RuntimeError("trace document is not an object")
    trace_events = document.get("traceEvents", [])
    if not isinstance(trace_events, list):
        raise RuntimeError("trace events are not a list")
    if len(trace_events) < 50:
        raise RuntimeError(f"too few trace events: {len(trace_events)}")
    trace_names = set()
    deep_events = 0
    structured_pass = 0
    for event in trace_events:
        if not isinstance(event, dict):
            raise RuntimeError("trace event is not an object")
        name = event.get("name", "")
        if not isinstance(name, str) or not name:
            raise RuntimeError("trace event lacks a name")
        trace_names.add(name)
        ts = event.get("ts")
        dur = event.get("dur")
        if not isinstance(ts, (int, float)) or isinstance(ts, bool) \
                or not isinstance(dur, (int, float)) or isinstance(dur, bool):
            raise RuntimeError("trace event lacks numeric ts/dur")
        if dur < 0.0 or dur > 60.0e6:
            raise RuntimeError(f"implausible trace dur {dur}")
        if ts < 0.0 or ts > 600.0e6:
            raise RuntimeError(f"implausible trace ts {ts}")
        args = event.get("args")
        if not isinstance(args, dict):
            raise RuntimeError(f"trace event '{name}' lacks args")
        parent = args.get("parent")
        depth = args.get("depth")
        slot = args.get("slot")
        self_ms = args.get("self_ms")
        if not isinstance(parent, str):
            raise RuntimeError(f"trace event '{name}' lacks parent")
        if not isinstance(depth, int) or isinstance(depth, bool) \
                or depth < 0:
            raise RuntimeError(f"trace event '{name}' lacks depth")
        if not isinstance(slot, int) or isinstance(slot, bool) or slot < 0:
            raise RuntimeError(f"trace event '{name}' lacks slot")
        if not isinstance(self_ms, (int, float)) \
                or isinstance(self_ms, bool) or self_ms < 0.0:
            raise RuntimeError(f"trace event '{name}' lacks self_ms")
        if self_ms > dur / 1000.0 + 0.05:
            raise RuntimeError(
                f"trace event '{name}' self_ms exceeds dur")
        if depth == 0 and parent != "-":
            raise RuntimeError(
                f"trace event '{name}' root parent is '{parent}'")
        if depth > 0 and parent == "-":
            raise RuntimeError(
                f"trace event '{name}' non-root lacks parent")
        if depth >= 2:
            deep_events += 1
        if name.startswith("pass:") and depth >= 1 and parent != "-":
            structured_pass += 1
    for zone in ("renderer:modules_update", "gui:canvas_updates"):
        if zone not in trace_names:
            raise RuntimeError(f"trace misses zone '{zone}'")
    for section in SECTIONS:
        if section not in trace_names:
            raise RuntimeError(f"trace misses section '{section}'")
    if not any(name.startswith("pass:") for name in trace_names):
        raise RuntimeError("trace misses pass zones")
    if deep_events == 0:
        raise RuntimeError("trace has no nested structured events")
    if structured_pass == 0:
        raise RuntimeError("trace pass events lack parent structure")
    return trace_events, trace_names


def main():
    if not BIN.is_file():
        print("PROFILE_CHECK: missing binary", file=sys.stderr)
        return 1
    try:
        environment = audit.scene_env({
            "GX_FIXED_DT": "0.0166666667",
            "GX_FRAMES": "90",
            "GX_PROFILE_DUMP": "60",
        }, clean=True)
        with audit.settings_preserved():
            result = audit.run_scene("--gfx", environment, width=None,
                height=None, fps=None, frames=90, timeout=120, check=True)
        log = audit.strip_ansi(result.stdout or "")
        frame_group, dump_entries, rows = parse_last_dump(log)
        frame, total_ms, min_ms, avg_ms, max_ms, history, entries = \
            frame_group
        total_ms = float(total_ms)
        min_ms = float(min_ms)
        avg_ms = float(avg_ms)
        max_ms = float(max_ms)
        history = int(history)
        entries = int(entries)
        if int(frame) < 60:
            raise RuntimeError(f"unexpected dump frame {frame}")
        if entries < 20:
            raise RuntimeError(f"too few entries: {entries}")
        if total_ms <= 0.0 or total_ms > 500.0:
            raise RuntimeError(f"implausible frame total {total_ms} ms")
        if history < 30:
            raise RuntimeError(f"frame history too short: {history}")
        if not (min_ms <= avg_ms <= max_ms):
            raise RuntimeError(
                f"history stats out of order: {min_ms}/{avg_ms}/{max_ms}")
        if not rows:
            raise RuntimeError("no per-entry lines")
        by_name, phase_sum, zones = validate_entries(
            dump_entries, rows, total_ms)
        trace_events = []
        with tempfile.TemporaryDirectory(prefix="profile_trace_",
                                         dir="/tmp/opencode") as temporary:
            trace_path = Path(temporary) / "trace.json"
            environment = audit.scene_env({
                "GX_FIXED_DT": "0.0166666667",
                "GX_FRAMES": "40",
                "GX_PROFILE_TRACE": str(trace_path),
            }, clean=True)
            with audit.settings_preserved():
                audit.run_scene("--gfx", environment, width=None, height=None,
                    fps=None, frames=40, timeout=120, check=True)
            if not trace_path.is_file():
                raise RuntimeError("trace export produced no file")
            document = json.loads(trace_path.read_text())
            trace_events, trace_names = validate_trace(document)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"PROFILE_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    passes = len([name for name in by_name if name.startswith("pass:")])
    max_depth = max(entry["depth"] for entry in dump_entries)
    print(f"PROFILE_CHECK: PASS frame {total_ms:.2f} ms (history "
          f"{min_ms:.2f}/{avg_ms:.2f}/{max_ms:.2f}), {entries} entries, "
          f"{len(zones)} zones, {passes} passes, depth {max_depth}, "
          f"phases {phase_sum:.2f} ms, "
          f"{len(trace_events)} trace events, {len(trace_names)} trace names")
    return 0


if __name__ == "__main__":
    sys.exit(main())
