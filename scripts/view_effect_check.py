#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu
# This file is part of gX. See LICENSE.

#ai: GX-I127 live gate. Proves the view-space effect moves the rendered scene
#   while gameplay/sun/CSM hashes stay identical, Reduce Motion is identity,
#   translation leaves the rotation-only sky fixed, TAA repeats exactly, and a
#   planar/SSR preset consumes the shaken capture camera.

import re
import sys
from pathlib import Path

import numpy as np

import audit_common as audit


ROOT = audit.ROOT
PRESET = ROOT / "resources" / "tools" / "gfx_reflection_lab.json"
WIDTH = 1024
HEIGHT = 768
FRAME = 30
GL_ERROR = re.compile(
    r"GL_DEBUG \[HIGH\].*GL_INVALID_OPERATION|"
    r"\bGL_INVALID_OPERATION\b")
TRACE_RE = re.compile(
    r"VIEW_EFFECT frame=(\d+) active=(\d+).*?"
    r"sun=([0-9a-fA-F]+) csm=([0-9a-fA-F]+) "
    r"gameplayHash=([0-9a-fA-F]+) renderHash=([0-9a-fA-F]+)")
PLANAR_CAM_RE = re.compile(r"ORACLEDUMP f=\d+ .*?cam=\(([^)]+)\)")

OFF = {"GX_T_VIEW_SHAKE": "0"}
ON = {
    "GX_T_VIEW_SHAKE": "1",
    "GX_T_VIEW_SHAKE_AMP": "0.20",
    "GX_T_VIEW_SHAKE_ANGLE": "2.0",
    "GX_T_VIEW_SHAKE_FREQ": "2.2",
    "GX_T_VIEW_SHAKE_SEED": "7",
    "GX_T_VIEW_SHAKE_TIME": "0.5",
}
REDUCED = dict(ON, GX_REDUCE_MOTION="1")
TRANSLATION = dict(ON, GX_T_VIEW_SHAKE_ANGLE="0.0")
TAA = {key: value for key, value in ON.items()
       if key != "GX_T_VIEW_SHAKE_TIME"}
TAA["GX_T_TAA"] = "1"
TAA["GX_T_FOG"] = "0"
TAA["GX_T_SSR"] = "0"


def base_env():
    return {
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_TAA": "0",
        "GX_T_FOG": "0",
        "GX_T_SSR": "0",
        "GX_T_SSAO": "0",
        "GX_T_BLOOM": "0",
        "GX_T_MOTION_BLUR": "0",
        "GX_T_DOF": "0",
        "GX_T_PARTICLES": "0",
        "GX_VIEW_EFFECT_TRACE": "1",
    }


def parse_trace(log):
    found = {}
    for match in TRACE_RE.finditer(log):
        frame = int(match.group(1))
        found[frame] = {
            "active": int(match.group(2)),
            "sun": match.group(3).lower(),
            "csm": match.group(4).lower(),
            "gameplay": match.group(5).lower(),
            "render": match.group(6).lower(),
        }
    return found


def capture(run, tag, overrides, extra_args=()):
    directory = run / tag
    directory.mkdir()
    environment = dict(base_env())
    environment.update(overrides)
    environment = audit.scene_env(environment, clean=True)
    result = audit.run_scene(
        "--gfx", environment, width=WIDTH, height=HEIGHT,
        frames=FRAME + 1, shot_frame=FRAME, screenshot_dir=directory,
        timeout=180, check=True, extra_args=extra_args)
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    if GL_ERROR.search(log):
        raise RuntimeError(f"{tag}: GL invalid operation in log")
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: no screenshot")
    image = audit.load_rgb(shot)
    trace = parse_trace(log)
    if FRAME not in trace:
        raise RuntimeError(f"{tag}: no VIEW_EFFECT trace at frame {FRAME}")
    return image, trace[FRAME], log


def metrics(first, second):
    if first.shape != second.shape:
        raise RuntimeError(f"capture size mismatch: {first.shape} vs {second.shape}")
    delta = np.abs(first - second)
    return {
        "max": float(delta.max()),
        "mean": float(delta.mean()),
        "fraction": float((delta.max(axis=2) > 2.0).mean()),
    }


def require_exact(label, first, second):
    if not np.array_equal(first, second):
        raise RuntimeError(f"{label}: capture is not exact: {metrics(first, second)}")


def require_change(label, first, second, mean=1.0, fraction=0.02):
    measured = metrics(first, second)
    if measured["mean"] < mean or measured["fraction"] < fraction:
        raise RuntimeError(f"{label}: effect too small: {measured}")
    return measured


def require_same_owner(off, on, label):
    for key in ("sun", "csm", "gameplay"):
        if off[key] != on[key]:
            raise RuntimeError(
                f"{label}: {key} hash changed ({off[key]} != {on[key]})")


def reflection_env(overrides):
    result = dict(overrides)
    result.update({
        "GX_GFX_PRESET_LOAD": str(PRESET),
        "GX_EDITOR_DEFAULT_SCENE": "0",
        "GX_GFX_PANEL_SCENE": "0",
        "GX_GFX_PANEL_INSPECTOR": "0",
        "GX_GFX_PANEL_LABS": "0",
        "GX_GFX_PANEL_ASSET": "0",
        "GX_GFX_PANEL_FOOTER": "0",
    })
    return result


def checks(out):
    out.mkdir(parents=True, exist_ok=True)
    with audit.scratch_run("view_effect", root=out) as run:
        off_a, off_trace, _ = capture(run, "off_a", OFF)
        off_b, _, _ = capture(run, "off_b", OFF)
        on_a, on_trace, _ = capture(run, "on_a", ON)
        on_b, _, _ = capture(run, "on_b", ON)
        require_exact("off repeat", off_a, off_b)
        require_exact("on repeat", on_a, on_b)
        changed = require_change("view effect", off_a, on_a)
        if off_trace["active"] != 0 or on_trace["active"] != 1:
            raise RuntimeError(
                f"active flag mismatch: off={off_trace['active']} "
                f"on={on_trace['active']}")
        if off_trace["render"] != off_trace["gameplay"]:
            raise RuntimeError("off render camera is not the gameplay camera")
        if on_trace["render"] == on_trace["gameplay"]:
            raise RuntimeError("on render camera did not move")
        require_same_owner(off_trace, on_trace, "main")

        reduced, reduced_trace, _ = capture(run, "reduced", REDUCED)
        require_exact("reduce motion", off_a, reduced)
        if reduced_trace["active"] != 0:
            raise RuntimeError("reduce motion left the effect active")
        if reduced_trace["render"] != reduced_trace["gameplay"]:
            raise RuntimeError("reduce motion render camera is not gameplay")
        require_same_owner(off_trace, reduced_trace, "reduce motion")

        translation, translation_trace, _ = capture(
            run, "translation", TRANSLATION)
        require_same_owner(off_trace, translation_trace, "translation")
        if translation_trace["render"] == translation_trace["gameplay"]:
            raise RuntimeError("translation-only render camera did not move")
        sky_rows = max(1, int(off_a.shape[0] * 0.15))
        sky = metrics(off_a[:sky_rows], translation[:sky_rows])
        if sky["mean"] > 0.05 or sky["fraction"] > 0.001:
            raise RuntimeError(
                f"translation-only shake moved the rotation-only sky: {sky}")

        taa_a, taa_trace, _ = capture(run, "taa_a", TAA)
        taa_b, _, _ = capture(run, "taa_b", TAA)
        require_exact("TAA repeat", taa_a, taa_b)
        require_same_owner(off_trace, taa_trace, "TAA")
        if taa_trace["render"] == taa_trace["gameplay"]:
            raise RuntimeError("TAA render camera did not move")

        reflection_off, reflection_off_trace, off_log = capture(
            run, "reflection_off", reflection_env(OFF), ("--gfx-editor",))
        reflection_on, reflection_on_trace, on_log = capture(
            run, "reflection_on", reflection_env(ON), ("--gfx-editor",))
        require_change("reflection view effect", reflection_off,
                       reflection_on, mean=0.5, fraction=0.01)
        require_same_owner(reflection_off_trace, reflection_on_trace,
                           "reflection")
        off_cam = PLANAR_CAM_RE.findall(off_log)
        on_cam = PLANAR_CAM_RE.findall(on_log)
        if not off_cam or not on_cam:
            raise RuntimeError("reflection preset produced no planar capture")
        if off_cam[-1] == on_cam[-1]:
            raise RuntimeError("planar capture camera did not follow the view effect")

        print(f"view effect       mean={changed['mean']:.3f} "
              f"fraction={changed['fraction']:.4f}")
        print(f"sky delta         mean={sky['mean']:.6f} "
              f"fraction={sky['fraction']:.6f}")
        print("shadow/gameplay   hashes identical")
        print("planar            capture camera changed")


def main():
    out = audit.SCRATCH / "view_effect"
    try:
        checks(out)
    except Exception as exc:
        print(f"VIEW-EFFECT: FAIL — {exc}")
        return 1
    print("VIEW-EFFECT: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
