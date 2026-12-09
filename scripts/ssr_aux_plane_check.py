#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu
# This file is part of gX. See LICENSE.

#ai: GX-I131 planar wrong-plane guard. The SSR aux RT is a single plane view;
#   it must remain active for a one-plane scene and must be disabled once more
#   than one world plane is active, so non-planar receivers cannot sample
#   plane 0 as if it were their own plane.

import copy
import json
import re
import sys
from pathlib import Path

import numpy as np

import audit_common as audit


ROOT = audit.ROOT
SINGLE = ROOT / "resources" / "tools" / "gfx_reflection_lab.json"
MULTI = ROOT / "resources" / "tools" / "axis_mirrors_ssr.json"
WIDTH = 1024
HEIGHT = 768
FRAME = 30
TRACE_RE = re.compile(r"SSR_AUX planes=(\d+) enabled=(\d+) filled=(\d+)")
GL_ERROR = re.compile(
    r"GL_DEBUG \[HIGH\].*GL_INVALID_OPERATION|"
    r"\bGL_INVALID_OPERATION\b")


def prepare(source):
    document = copy.deepcopy(source)
    document["state"].update({
        "ENABLE_SSR": True,
        "ENABLE_SSR_AUXVIEW": True,
        "ENABLE_TAA": False,
        "ENABLE_FXAA": False,
        "ENABLE_BLOOM": False,
        "ENABLE_SSAO": False,
        "ENABLE_MOTION_BLUR": False,
    })
    document.setdefault("bloom", {})["autoExposure"] = False
    for model in document.get("models", []):
        params = model.get("params", {})
        if "receiveSSR" in params:
            params["receiveSSR"] = True
    return document


#ai: GX-I200 — strengthen the one-plane positive with a low camera and an
#    emissive marker that the planar capture sees; measured 0.186 mean /
#    0.0067 fraction / max 82, versus the old 0.0448 / 0.0032 failure.
def focus_single(document):
    view = {
        "position": [4.0, 2.0, 6.0],
        "target": [0.0, 0.0, 0.0],
        "up": [0.0, 1.0, 0.0],
        "fovy": 45.0,
        "projection": 0,
    }
    document["camera"] = view
    if document.get("cameras"):
        document["cameras"][0]["view"] = view
    marker = copy.deepcopy(document["models"][1])
    params = marker["params"]
    params.update({
        "pos": [0.0, 1.0, 0.0],
        "scale": [0.5, 0.5, 0.5],
        "metalness": 0.0,
        "roughness": 0.9,
        "emissiveFactor": 10.0,
        "emissiveColor": [255, 255, 255, 255],
        "usePBR": True,
    })
    document["models"].append(marker)
    return document


def capture(run, tag, document, aux):
    directory = run / tag
    directory.mkdir()
    preset = run / f"{tag}.json"
    preset.write_text(json.dumps(document))
    env = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_SSR": "1",
        "GX_T_SSRAUX": "1",
        "GX_PLANAR_AUX": "1" if aux else "0",
        "GX_SSR_AUX_TRACE": "1",
        "GX_T_TAA": "0",
        "GX_T_FXAA": "0",
        "GX_T_BLOOM": "0",
        "GX_T_SSAO": "0",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_EDITOR_DEFAULT_SCENE": "0",
        "GX_GFX_PANEL_SCENE": "0",
        "GX_GFX_PANEL_INSPECTOR": "0",
        "GX_GFX_PANEL_LABS": "0",
        "GX_GFX_PANEL_ASSET": "0",
        "GX_GFX_PANEL_FOOTER": "0",
    }, clean=True)
    result = audit.run_scene("--gfx", env, width=WIDTH, height=HEIGHT,
                             frames=FRAME + 1, shot_frame=FRAME,
                             screenshot_dir=directory, timeout=180,
                             check=True, extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    if GL_ERROR.search(log):
        raise RuntimeError(f"{tag}: GL invalid operation")
    traces = TRACE_RE.findall(log)
    if not traces:
        raise RuntimeError(f"{tag}: SSR_AUX trace missing")
    planes, enabled, filled = (int(value) for value in traces[-1])
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: no screenshot")
    return audit.load_rgb(shot), planes, enabled, filled


def metrics(first, second):
    difference = np.abs(first - second)
    return {
        "mean": float(difference.mean()),
        "max": float(difference.max()),
        "fraction": float((difference.max(axis=2) > 2.0).mean()),
    }


def checks(out):
    out.mkdir(parents=True, exist_ok=True)
    with audit.scratch_run("ssr_aux_plane", root=out) as run, \
            audit.engine_default_settings():
        single = focus_single(prepare(json.loads(SINGLE.read_text())))
        single_on, single_planes, single_enabled, _ = capture(
            run, "single_on", single, True)
        single_off, _, _, _ = capture(run, "single_off", single, False)
        single_delta = metrics(single_on, single_off)
        if single_planes != 1 or single_enabled != 1:
            raise RuntimeError(
                f"single-plane aux trace planes={single_planes} "
                f"enabled={single_enabled}")
        if single_delta["mean"] < 0.15 or single_delta["fraction"] < 0.005:
            raise RuntimeError(
                f"single-plane aux changed too little: {single_delta}")

        multi = prepare(json.loads(MULTI.read_text()))
        multi_on, multi_planes, multi_enabled, _ = capture(
            run, "multi_on", multi, True)
        multi_off, _, _, _ = capture(run, "multi_off", multi, False)
        multi_delta = metrics(multi_on, multi_off)
        if multi_planes <= 1 or multi_enabled != 0:
            raise RuntimeError(
                f"multi-plane aux trace planes={multi_planes} "
                f"enabled={multi_enabled}")
        if multi_delta["mean"] > 0.01 or multi_delta["fraction"] > 0.001:
            raise RuntimeError(
                f"multi-plane aux still changed the image: {multi_delta}")

        print(f"single plane aux={single_enabled} "
              f"mean={single_delta['mean']:.3f} "
              f"fraction={single_delta['fraction']:.4f}")
        print(f"multi planes={multi_planes} aux={multi_enabled} "
              f"mean={multi_delta['mean']:.6f}")


def main():
    out = audit.SCRATCH / "ssr_aux_plane"
    try:
        checks(out)
    except Exception as exc:
        print(f"SSR-AUX-PLANE: FAIL — {exc}")
        return 1
    print("SSR-AUX-PLANE: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
