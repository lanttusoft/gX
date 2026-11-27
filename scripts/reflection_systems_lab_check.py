#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I173 — reflection-system lab fixture: checkerboard planar floor,
#   Cornell-style planar enclosure, ceiling light and four coloured mirror
#   balls exercising environment, SSR, environment+SSR and rough SSR.
"""Check the reflection-system lab fixture loads and exercises all tiers."""

import argparse
import json
from pathlib import Path
import re
import sys
import tempfile

import numpy as np

import audit_common as audit


ROOT = audit.ROOT
BIN = audit.BIN
OUT = audit.SCRATCH / "reflection_systems_lab_check"
PRESET = ROOT / "resources/tools/reflection_systems_lab.json"
SHOWCASE = ROOT / "resources/tools/gfx_showcase.json"
WIDTH = 1280
HEIGHT = 720
FRAME = 30
MIN_PLANAR = 100000
MIN_SSR = 1000
MIN_DYNAMIC = 1000
STATS = re.compile(
    r"REFLECTION_SOURCE_MAP: frame=(\d+) none=(\d+) planar=(\d+) "
    r"ssr=(\d+) probeA=(\d+) probeB=(\d+) dynamic=(\d+) sky=(\d+) "
    r"ibl=(\d+) fallback=(\d+)")
PROBE_STATE = re.compile(
    r"PROBE_STATE: frame=(\d+) index=(\d+) ok=(\d+) ready=(\d+) "
    r"generation=(\d+)")
PROBE_RESET = re.compile(
    r"REFLECTION_CAPTURE_RESET: frame=(\d+) probes=0 cube=0 generation=(\d+)")


def capture(run, tag="lab", extra_env=None, frame=FRAME):
    directory = run / tag
    directory.mkdir()
    environment = {
        "GX_GFX_PRESET_LOAD": str(PRESET),
        "GX_T_REFLECTION_SOURCE_MAP": "1",
        "GX_T_REFLECTION_SOURCE_STATS": "1",
        "GX_T_REFLECTION_F0": "1",
        "GX_T_PROBE_TRACE": "1",
        "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
        "GX_T_BLOOM": "0",
        "GX_T_TAA": "0",
    }
    if extra_env:
        environment.update(extra_env)
    result = audit.run_scene(
        "--gfx", audit.scene_env(environment, clean=True),
        binary=BIN, width=WIDTH, height=HEIGHT, frames=frame + 1,
        shot_frame=frame, screenshot_dir=directory, timeout=180, check=True,
        extra_args=("--gfx-editor",), clean=True)
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    if "Preset loaded" not in log:
        raise RuntimeError("preset did not load")
    if "GL_DEBUG [HIGH]" in log or "[ ERROR" in log:
        raise RuntimeError("engine/GL error in lab")
    rows = STATS.findall(log)
    if not rows:
        raise RuntimeError("reflection source stats missing")
    frame, none, planar, ssr, pa, pb, dynamic, sky, ibl, fallback = map(
        int, rows[-1])
    if frame < FRAME:
        raise RuntimeError(f"source stats frame {frame} < {FRAME}")
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError("screenshot missing")
    image = audit.load_rgb(shot)
    if image.mean() < 5.0 or image.std() < 8.0:
        raise RuntimeError("lab frame is blank/flat")
    return {
        "none": none, "planar": planar, "ssr": ssr, "probeA": pa,
        "probeB": pb, "dynamic": dynamic, "sky": sky, "ibl": ibl,
        "fallback": fallback,
    }, log


def reset_generation(log):
    resets = [int(gen) for _frame, gen in PROBE_RESET.findall(log)]
    if not resets:
        raise RuntimeError("capture reset trace missing")
    return resets[-1]


def probe_state(log, label):
    resets = [int(gen) for _frame, gen in PROBE_RESET.findall(log)]
    if not resets:
        raise RuntimeError(f"{label}: capture reset trace missing")
    generation = resets[-1]
    rows = [(int(frame), int(index), int(ok), int(ready), int(gen))
        for frame, index, ok, ready, gen in PROBE_STATE.findall(log)]
    current = [row for row in rows if row[4] == generation]
    if len({row[1] for row in current if row[2] == 1}) < 4:
        raise RuntimeError(
            f"{label}: fewer than four successful probe bakes in generation "
            f"{generation}")
    seen = set()
    for _frame, index, ok, ready, _gen in current:
        if ok == 1:
            seen.add(index)
        if ready == 1 and len(seen) < 4:
            raise RuntimeError(
                f"{label}: probe grid became ready before four bakes")
    if not current or current[-1][3] != 1:
        raise RuntimeError(f"{label}: probe grid never became ready")
    return generation, len(current)


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.out.resolve()
    OUT.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=OUT))
    try:
        stats, lab_log = capture(run)
        # The direct lab does not enable GX_PROBE_GRID; only the reload arm
        # owns the probe-grid witness. Keep its reset generation as baseline.
        lab_generation = reset_generation(lab_log)
        if stats["planar"] < MIN_PLANAR:
            raise RuntimeError(f"planar tier too weak ({stats['planar']})")
        if stats["ssr"] < MIN_SSR:
            raise RuntimeError(f"SSR tier too weak ({stats['ssr']})")
        if stats["dynamic"] < MIN_DYNAMIC:
            raise RuntimeError(
                f"environment/dynamic tier too weak ({stats['dynamic']})")
        # Scene-switch arm: bake probes on the showcase, then load the lab.
        stale_stats, stale_log = capture(
            run, "reload",
            {
                "GX_GFX_PRESET_LOAD": str(SHOWCASE),
                "GX_GFX_PRESET_RELOAD": str(PRESET),
                "GX_GFX_PRESET_RELOAD_FRAME": "35",
                "GX_PROBE_GRID": "1",
            }, frame=60)
        if "REFLECTION_CAPTURE_RESET:" not in stale_log:
            raise RuntimeError("preset reload did not reset reflection captures")
        if stale_log.count("probe grid:") < 2:
            raise RuntimeError("preset reload did not rebake the probe grid")
        reload_generation, reload_states = probe_state(stale_log, "reload")
        if reload_generation <= lab_generation:
            raise RuntimeError(
                "preset reload did not advance the probe generation")
        if stale_stats["planar"] < MIN_PLANAR:
            raise RuntimeError(
                f"reload planar tier too weak ({stale_stats['planar']})")
        stale_env = (stale_stats["dynamic"] + stale_stats["probeA"]
                     + stale_stats["probeB"])
        if stale_env < MIN_DYNAMIC:
            raise RuntimeError(
                f"reload environment tier too weak ({stale_env})")

        print("REFLECTION_SYSTEMS_LAB_CHECK: PASS "
              f"planar={stats['planar']} ssr={stats['ssr']} "
              f"dynamic={stats['dynamic']} fallback={stats['fallback']} "
              f"probe_gen={lab_generation}/{reload_generation} "
              f"probe_states={reload_states} "
              "reset=1 rebaked=1")
        return 0
    except (OSError, RuntimeError) as error:
        print(f"REFLECTION_SYSTEMS_LAB_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
