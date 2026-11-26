#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I168 — a flattened solid is not flat at its centroid. Generate
#   best-fit plane must place the mirror on the visible support face so the
#   owner-position confidence admits the cap instead of the mid-plane.
"""Check planar face fitting on a flattened cylinder."""

import argparse
import copy
import json
from pathlib import Path
import re
import sys
import tempfile

import audit_common as audit


ROOT = audit.ROOT
BIN = audit.BIN
OUT = audit.SCRATCH / "planar_face_fit_check"
SOURCE = ROOT / "resources/tools/gfx_editor.json"
WIDTH = 1024
HEIGHT = 768
FRAME = 30
MIN_FACE_PIXELS = 1000
STATS_RE = re.compile(
    r"PLANAR_OWNER_STATS: frame=(\d+) size=(\d+)x(\d+) "
    r"ids=([\d,]+) onplane=([\d,]+)")


def fixture():
    document = json.loads(SOURCE.read_text())
    document["models"] = [copy.deepcopy(document["models"][0])]
    model = document["models"][0]
    model["path"] = "resources/model/primitive/cylinder.glb"
    model["params"].update({
        "pos": [0.0, 0.5, 0.0],
        "scale": [1.0, 0.1, 1.0],
        "rotation": [0.0, 0.0, 0.0],
        "planarReflection": True,
        "nonPlanarReflection": False,
        "receiveSSR": False,
        "enableReflections": False,
        "reflectionPlaneFollowsModel": False,
        "reflectionNormal": [0.0, 1.0, 0.0],
        "reflectionPlaneHeight": 0.0,
    })
    document["state"].update({
        "ENABLE_PLANAR_REFLECTIONS": True,
        "ENABLE_SSR": False,
        "ENABLE_REFLECTIONS": False,
        "ENABLE_BLOOM": False,
        "ENABLE_TAA": False,
        "ENABLE_FOG": False,
        "ENABLE_SSAO": False,
        "ENABLE_SHADOWS": False,
    })
    return document


def run(run_dir, tag, fit):
    directory = run_dir / tag
    directory.mkdir()
    preset = run_dir / (tag + ".json")
    preset.write_text(json.dumps(fixture()))
    environment = audit.scene_env({
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_T_PLANAR_OWNER": "1",
        "GX_T_PLANAR_OWNER_STATS": "1",
        "GX_T_PLANAR_OWNER_GATE": "1",
        "GX_T_PLANAR_CAPTURE_TRACE": "1",
        "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
        "GX_T_BLOOM": "0",
        "GX_T_TAA": "0",
        "GX_T_FOG": "0",
        "GX_T_SSAO": "0",
        "GX_T_SHADOWS": "0",
        "GX_GFX_REFLECT_FIT": "0" if fit else "",
        "GX_GFX_REFLECT_FIT_FRAME": "5",
        "GX_GFX_REFLECT_TRACE": "1",
    }, clean=True)
    result = audit.run_scene(
        "--gfx", environment, binary=BIN, width=WIDTH, height=HEIGHT,
        frames=FRAME + 1, shot_frame=FRAME, timeout=240, check=True,
        extra_args=("--gfx-editor",), clean=True)
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    if "Preset loaded" not in log:
        raise RuntimeError(f"{tag}: preset did not load")
    rows = STATS_RE.findall(log)
    if not rows:
        raise RuntimeError(f"{tag}: owner stats missing")
    frame, width, height, ids, onplane = rows[-1]
    if int(frame) < FRAME or int(width) != WIDTH or int(height) != HEIGHT:
        raise RuntimeError(f"{tag}: owner stats extent/frame mismatch")
    ids = [int(value) for value in ids.split(",")]
    onplane = [int(value) for value in onplane.split(",")]
    if len(ids) != 7 or len(onplane) != 6:
        raise RuntimeError(f"{tag}: owner stats shape mismatch")
    return ids, onplane, log


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.out.resolve()
    OUT.mkdir(parents=True, exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="run_", dir=OUT))

    try:
        base_ids, base_onplane, _ = run(run_dir, "mid_plane", fit=False)
        fit_ids, fit_onplane, fit_log = run(run_dir, "face_plane", fit=True)
        if base_ids[1] < MIN_FACE_PIXELS:
            raise RuntimeError(f"baseline cylinder too small: {base_ids[1]}")
        if base_onplane[0] != 0:
            raise RuntimeError(
                f"mid-plane baseline unexpectedly passed: {base_onplane[0]}")
        if "GFX_REFLECT_FIT: index=0 ok=1" not in fit_log:
            raise RuntimeError("face fit did not run")
        if fit_onplane[0] < MIN_FACE_PIXELS:
            raise RuntimeError(
                f"visible-face fit admitted too few pixels: {fit_onplane[0]}")
        if fit_onplane[0] > fit_ids[1]:
            raise RuntimeError("face fit admitted more pixels than the model")
        if not any("PLANAR_BIND:" in line and "active=1" in line
                   for line in fit_log.splitlines()):
            raise RuntimeError("face fit left the receiver inactive")

        print("PLANAR_FACE_FIT_CHECK: PASS "
              f"base_onplane={base_onplane[0]} "
              f"face_onplane={fit_onplane[0]} ids={fit_ids[1]}")
        return 0
    except (OSError, RuntimeError) as error:
        print(f"PLANAR_FACE_FIT_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run_dir}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
