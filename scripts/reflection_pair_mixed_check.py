#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I202 — a tagged A/B pair is an exclusive scene. If an unrelated
#   ordinary planar receiver is present, the pair must fail closed and every
#   plane must get a regular capture instead of the unrelated mirror losing
#   its tuple. The control keeps the pair active with its history mapping.
"""Check the tagged pair versus unrelated ordinary planar receivers."""

import argparse
import copy
import json
import re
import sys
from pathlib import Path

import audit_common as audit


OUT = audit.SCRATCH / "reflection_pair_mixed_check"
WIDTH = 640
HEIGHT = 480
FRAME = 30
BIND_RE = re.compile(
    r"PLANAR_BIND: path=(\S+) plane=(-?\d+) capture=(\d+) pair=(\d+) "
    r"bounce=(\d+) active=(\d+)")
HISTORY_RE = re.compile(
    r"MIRROR_HISTORY: frame=(\d+) capture=(\d+) model=(\d+) "
    r"other=(\d+) tex=(\d+)")
MIXED_WARNING = "tagged pair requires an exclusive A/B scene"


def fixture(mixed):
    source = json.loads(
        (audit.ROOT / "resources/tools/axis_mirrors_ssr.json").read_text())
    left = copy.deepcopy(source["models"][2])
    right = copy.deepcopy(source["models"][0])
    back = copy.deepcopy(source["models"][3])
    sphere = copy.deepcopy(source["models"][6])
    for model, tag, normal in ((left, 1, [1.0, 0.0, 0.0]),
                               (right, 2, [-1.0, 0.0, 0.0])):
        model["params"].update({
            "planarReflection": True,
            "receiveSSR": False,
            "enableReflections": False,
            "usePBR": True,
            "metalness": 1.0,
            "roughness": 0.02,
            "mirrorPair": tag,
            "reflectionNormal": normal,
            "reflectionPlaneHeight": -5.0,
            "planarReflectionStrength": 1.0,
        })
    back["params"].update({
        "planarReflection": True,
        "receiveSSR": False,
        "enableReflections": False,
        "usePBR": True,
        "metalness": 1.0,
        "roughness": 0.02,
        "mirrorPair": 0,
        "reflectionNormal": [0.0, 0.0, -1.0],
        "reflectionPlaneHeight": -5.0,
        "planarReflectionStrength": 1.0,
    })
    sphere["params"].update({
        "receiveSSR": False,
        "planarReflection": False,
        "enableReflections": False,
    })
    models = [left, right, sphere]
    if mixed:
        models.append(back)
    data = copy.deepcopy(source)
    data["name"] = "Pair mixed lab"
    data["description"] = (
        "Two tagged facing mirrors plus a non-planar source. The mixed arm "
        "adds an unrelated ordinary mirror and must fall back to regular "
        "per-plane captures.")
    data["state"].update({
        "ENABLE_SSR": False,
        "ENABLE_PLANAR_REFLECTIONS": True,
        "ENABLE_REFLECTIONS": False,
        "ENABLE_ENV_AMBIENT": False,
        "ENABLE_TAA": False,
        "ENABLE_BLOOM": False,
        "ENABLE_FOG": False,
        "ENABLE_SHADOWS": False,
        "ENABLE_POINT_SHADOWS": False,
        "ENABLE_SSAO": False,
        "ENABLE_VOLUME_FOG": False,
        "ENABLE_GODRAYS": False,
        "ENABLE_LENS_FLARE": False,
        "ENABLE_DIFFRACTION": False,
        "ENABLE_MOTION_BLUR": False,
        "ENABLE_DOF": False,
        "ENABLE_FXAA": False,
        "msaaLevel": 0,
    })
    camera = {
        "position": [0.0, 2.0, -8.0],
        "target": [0.0, 1.5, 0.0],
        "up": [0.0, 1.0, 0.0],
        "fovy": 45.0,
        "projection": 0,
    }
    data["camera"] = camera
    data["cameras"] = [{"name": "Camera 1", "description": "", "view": camera}]
    data["models"] = models
    data["lights"] = []
    data["textures"] = []
    return data


def capture(run, tag, mixed, extra_env=None):
    directory = run / tag
    directory.mkdir()
    preset = run / (tag + ".json")
    preset.write_text(json.dumps(fixture(mixed)))
    environment = {
        "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
        "GX_NO_AE": "1",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_EDITOR_DEFAULT_SCENE": "0",
        "GX_T_PLANAR_CAPTURE_TRACE": "1",
        "GX_T_MIRROR_HISTORY_TRACE": "1",
        "GX_T_SSR": "0",
        "GX_T_SSRAUX": "0",
        "GX_T_BLOOM": "0",
        "GX_T_TAA": "0",
        "GX_T_FOG": "0",
        "GX_T_SSAO": "0",
        "GX_T_SHADOWS": "0",
    }
    if extra_env:
        environment.update(extra_env)
    result = audit.run_scene(
        "--gfx", audit.scene_env(environment, clean=True),
        width=WIDTH, height=HEIGHT, frames=FRAME + 1, shot_frame=FRAME,
        timeout=240, check=False, extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (run / (tag + ".log")).write_text(log)
    if result.returncode != 0:
        raise RuntimeError(f"{tag}: exit {result.returncode}")
    if "Preset loaded" not in log:
        raise RuntimeError(f"{tag}: preset did not load")
    if "GL_DEBUG [HIGH]" in log or "[ ERROR ]" in log:
        raise RuntimeError(f"{tag}: engine/GL error")
    rows = [(row[0], int(row[1]), int(row[2]), int(row[3]), int(row[5]))
            for row in BIND_RE.findall(log)]
    history = {(int(row[1]), int(row[2]), int(row[3]))
               for row in HISTORY_RE.findall(log)}
    return rows, history, log


def checks(run):
    control_rows, control_history, control_log = capture(
        run, "pair_control", False)
    mixed_rows, mixed_history, mixed_log = capture(
        run, "pair_mixed", True)
    if MIXED_WARNING in control_log:
        raise RuntimeError("control pair reported the mixed-scene warning")
    pair_rows = [row for row in control_rows if row[3] == 1]
    if len(pair_rows) < 2 or any(row[4] != 1 for row in pair_rows):
        raise RuntimeError(f"control pair did not bind: {pair_rows}")
    if control_history != {(0, 2, 0), (1, 1, 1)}:
        raise RuntimeError(
            f"control pair history mapping wrong: {sorted(control_history)}")
    if MIXED_WARNING not in mixed_log:
        raise RuntimeError("mixed scene did not disable the tagged pair")
    if any(row[3] == 1 for row in mixed_rows):
        raise RuntimeError("mixed scene still bound a tagged pair")
    regular = [row for row in mixed_rows
               if row[3] == 0 and row[2] == 1 and row[4] == 1]
    planes = {row[1] for row in regular}
    if not {0, 1, 2}.issubset(planes):
        raise RuntimeError(
            f"mixed scene lost a regular plane: {sorted(planes)}")
    if mixed_history:
        raise RuntimeError(
            f"mixed scene still bound pair history: {sorted(mixed_history)}")
    #ai: GX-I202 — the mixed fallback must consume only validated regular
    #    captures. Reject plane 0 for every frame and require its receiver to
    #    fail closed while the other regular planes keep their own captures.
    reject_rows, reject_history, reject_log = capture(
        run, "pair_mixed_reject", True,
        extra_env={"GX_T_PLANAR_CAPTURE_FAIL": "0"})
    if MIXED_WARNING not in reject_log:
        raise RuntimeError("rejected mixed scene lost the pair warning")
    if any(row[3] == 1 for row in reject_rows):
        raise RuntimeError("rejected mixed scene still bound a tagged pair")
    rejected = [row for row in reject_rows if row[1] == 0]
    if not rejected:
        raise RuntimeError("rejected plane 0 was never traced")
    if any(row[2] != 0 or row[3] != 0 or row[4] != 0
           for row in rejected):
        raise RuntimeError(
            f"rejected plane 0 still bound a capture: {rejected[:3]}")
    remaining = {row[1] for row in reject_rows
                 if row[3] == 0 and row[2] == 1 and row[4] == 1}
    if not {1, 2}.issubset(remaining):
        raise RuntimeError(
            f"rejected mixed scene lost a regular plane: {sorted(remaining)}")
    if reject_history:
        raise RuntimeError(
            f"rejected mixed scene still bound pair history: "
            f"{sorted(reject_history)}")
    if ("PLANAR_GETCAP_FAIL:" not in reject_log
            or "plane=0" not in reject_log
            or "reason=failed" not in reject_log):
        raise RuntimeError("rejected mixed scene did not report the failed tuple")
    print("REFLECTION_PAIR_MIXED_CHECK: PASS "
          f"control_pair={len(pair_rows)} control_history="
          f"{sorted(control_history)} mixed_planes={sorted(planes)} "
          f"rejected_planes={sorted(remaining)} mixed_history=0 "
          "rejected_history=0")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    try:
        with audit.settings_clean():
            with audit.scratch_run(
                    "reflection_pair_mixed_check",
                    root=args.out.resolve()) as run:
                checks(run)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"REFLECTION_PAIR_MIXED_CHECK: FAIL — {error}",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
