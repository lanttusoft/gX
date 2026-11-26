#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I168 phase 2 — a regular planar receiver samples only a validated
#   current capture tuple. The diagnostic fail hook invalidates one plane and
#   the gate proves the receiver goes inactive instead of aliasing plane 0.
"""Check validated per-plane planar capture admission."""

import argparse
import json
import re
import sys
import tempfile
from pathlib import Path

import numpy as np

import audit_common as audit
import planar_owner_check as owner


OUT = audit.SCRATCH / "planar_capture_check"
BIND_RE = re.compile(
    r"PLANAR_BIND: path=(\S+) plane=(-?\d+) capture=(\d+) pair=(\d+) "
    r"bounce=(\d+) active=(\d+)")
MIN_CHANGED_PIXELS = 1000
RESIZE_RE = re.compile(
    r"PLANAR_DEPTH_STATS: frame=(\d+) plane=(\d+) tex=(\d+) "
    r"size=(\d+)x(\d+)")
RESIZE_TRACE = re.compile(
    r"MAIN: resize stress -> (\d+)x(\d+) at frame (\d+) step=(\d+)")


def parse_rows(log):
    rows = []
    for match in BIND_RE.findall(log):
        rows.append({
            "path": match[0],
            "plane": int(match[1]),
            "capture": int(match[2]),
            "pair": int(match[3]),
            "bounce": int(match[4]),
            "active": int(match[5]),
        })
    return rows


def capture(run, tag, fail_plane=None, extra_env=None):
    extra = {"GX_T_PLANAR_CAPTURE_TRACE": "1"}
    if fail_plane is not None:
        extra["GX_T_PLANAR_CAPTURE_FAIL"] = str(fail_plane)
    if extra_env:
        extra.update(extra_env)
    image, log = owner.capture(
        run, tag, owner.fixture(), owner=True, coverage=False,
        extra_env=extra)
    rows = parse_rows(log)
    if not rows:
        raise RuntimeError(f"{tag}: no PLANAR_BIND trace")
    return image, rows


def resize_capture(run):
    directory = run / "resize"
    directory.mkdir()
    preset = run / "resize.json"
    preset.write_text(json.dumps(owner.fixture()))
    environment = audit.scene_env({
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_GL43_CONTEXT": "1",
        "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
        "GX_RESIZE_STRESS": "1024x768,641x479",
        "GX_RESIZE_STRESS_FRAME": "10",
        "GX_RESIZE_STRESS_EVERY": "2",
        "GX_T_PLANAR_OWNER": "1",
        "GX_T_PLANAR_CAPTURE_TRACE": "1",
        "GX_T_PLANAR_DEPTH_STATS": "1",
        "GX_T_BLOOM": "0",
        "GX_T_TAA": "0",
        "GX_T_FOG": "0",
        "GX_T_SSAO": "0",
        "GX_T_SHADOWS": "0",
    }, clean=True)
    result = audit.run_scene(
        "--gfx", environment, binary=audit.BIN, width=1024, height=768,
        frames=44, shot_frame=43, timeout=300, check=True,
        extra_args=("--gfx-editor",), clean=True)
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    if "Preset loaded" not in log:
        raise RuntimeError("resize: preset did not load")
    if "GL_DEBUG [HIGH]" in log or "[ ERROR" in log:
        raise RuntimeError("resize: engine/GL error")
    stats = RESIZE_RE.findall(log)
    if not stats:
        raise RuntimeError("resize: no planar depth stats")
    last = max(int(row[0]) for row in stats)
    planes = {}
    for frame, plane, texture, width, height in stats:
        if int(frame) != last:
            continue
        planes[int(plane)] = (int(texture), int(width), int(height))
    if len(planes) < 5:
        raise RuntimeError(f"resize: only {len(planes)} planar planes")
    extents = {(width, height) for _, width, height in planes.values()}
    if len(extents) != 1:
        raise RuntimeError(f"resize: mixed plane extents {extents}")
    if any(texture == 0 for texture, _, _ in planes.values()):
        raise RuntimeError("resize: plane depth texture missing")
    rows = [row for row in parse_rows(log)
            if row["capture"] == 1 and row["active"] == 1]
    if len({row["plane"] for row in rows}) < 5:
        raise RuntimeError("resize: a receiver went inactive")
    trace = RESIZE_TRACE.findall(log)
    if not trace:
        raise RuntimeError("resize: no resize stress trace")
    width, height = extents.pop()
    return width, height


def active_planes(rows):
    return {row["plane"] for row in rows if row["active"] == 1}


def changed(left, right):
    delta = np.abs(left[..., :3] - right[..., :3])
    return int((delta.max(axis=2) > 0.001).sum()), float(delta.max())


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.out
    OUT.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=OUT))

    base, base_rows = capture(run, "base")
    fail1, fail1_rows = capture(run, "fail1", 1)
    fail0, fail0_rows = capture(run, "fail0", 0)

    base_active = active_planes(base_rows)
    if not {0, 1, 2, 3, 4}.issubset(base_active):
        raise RuntimeError(
            f"base capture did not bind all five planes: {sorted(base_active)}")
    fail1_active = active_planes(fail1_rows)
    if 1 in fail1_active:
        raise RuntimeError("plane 1 stayed active after its capture failed")
    if not fail1_rows or not any(
            row["plane"] == 1 and row["capture"] == 0 and row["active"] == 0
            for row in fail1_rows):
        raise RuntimeError("plane 1 failure was not observed in the trace")
    if fail1_active != base_active - {1}:
        raise RuntimeError(
            f"plane 1 failure changed other receivers: {sorted(fail1_active)}")
    fail0_active = active_planes(fail0_rows)
    if 0 in fail0_active:
        raise RuntimeError("plane 0 stayed active after its capture failed")
    if fail0_active != base_active - {0}:
        raise RuntimeError(
            f"plane 0 failure changed other receivers: {sorted(fail0_active)}")

    fail1_pixels, fail1_max = changed(base, fail1)
    fail0_pixels, fail0_max = changed(base, fail0)
    if fail1_pixels < MIN_CHANGED_PIXELS or fail1_max <= 0.0:
        raise RuntimeError("plane 1 failure did not change the image")
    if fail0_pixels < MIN_CHANGED_PIXELS or fail0_max <= 0.0:
        raise RuntimeError("plane 0 failure did not change the image")

    resize_w, resize_h = resize_capture(run)

    same, same_log = owner.capture(
        run, "same_size", owner.fixture(), owner=True, coverage=False,
        extra_env={
            "GX_T_PLANAR_CAPTURE_TRACE": "1",
            "GX_RESIZE_TEST": "1024x768",
            "GX_RESIZE_TEST_FRAME": "20",
        })
    same_depth = owner.depth_stats(same_log, "same_size")
    if len(same_depth) < 5:
        raise RuntimeError("same-size reload lost a plane")
    same_active = active_planes(parse_rows(same_log))
    if not {0, 1, 2, 3, 4}.issubset(same_active):
        raise RuntimeError("same-size reload deactivated a receiver")
    if not np.array_equal(same, base):
        raise RuntimeError("same-size reload changed the beauty frame")

    reloaded, reload_log = owner.capture(
        run, "same_reload", owner.fixture(), owner=True, coverage=False,
        extra_env={
            "GX_T_PLANAR_CAPTURE_TRACE": "1",
            "GX_GFX_PRESET_RELOAD": str(run / "same_reload.json"),
            "GX_GFX_PRESET_RELOAD_FRAME": "20",
        })
    if "GFX_PRESET: reload at frame 20" not in reload_log:
        raise RuntimeError("preset reload hook did not fire")
    owner.depth_stats(reload_log, "same_reload")
    reload_active = active_planes(parse_rows(reload_log))
    if not {0, 1, 2, 3, 4}.issubset(reload_active):
        raise RuntimeError("preset reload deactivated a receiver")
    if not np.array_equal(reloaded, base):
        raise RuntimeError("preset reload changed the beauty frame")

    print("PLANAR_CAPTURE_CHECK: PASS "
          f"base_planes={len(base_active)} "
          f"fail1_planes={len(fail1_active)} fail1_pixels={fail1_pixels} "
          f"fail0_planes={len(fail0_active)} fail0_pixels={fail0_pixels} "
          f"resize={resize_w}x{resize_h} same_size=identity "
          "same_reload=identity")
    return 0


if __name__ == "__main__":
    sys.exit(main())
