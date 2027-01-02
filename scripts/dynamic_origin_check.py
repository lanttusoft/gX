#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I176 C03 — dynamic-cube consumers must use the producer's recorded
#   capture origin only with a current completed face set; the legacy
#   per-receiver origin is a control, and a warm-skipped cube fails closed.
"""Check dynamic-cube capture origin ownership, consumer gating and warm-skip fallback."""

import argparse
import json
import re
from pathlib import Path
import sys
import tempfile

import numpy as np

import audit_common as audit


OUT = audit.SCRATCH / "dynamic_origin_check"
WIDTH = 640
HEIGHT = 480
FRAME = 40
ACTIVE_MIN_MEAN = 0.5
ACTIVE_MIN_FRACTION = 0.01
CAP_RE = re.compile(
    r"DYNAMIC_CAPTURE: frame=(\d+) pos=\(([-0-9.]+),([-0-9.]+),([-0-9.]+)\) "
    r"ok=(\d) skyOnly=(\d)")
ORG_RE = re.compile(
    r"DYNAMIC_ORIGIN: frame=(\d+) model=.*? current=(\d) legacy=(\d) "
    r"recorded=\(([-0-9.]+),([-0-9.]+),([-0-9.]+)\) "
    r"used=\(([-0-9.]+),([-0-9.]+),([-0-9.]+)\)")
MAT_RE = re.compile(
    r"DYNAMIC_MATERIAL: frame=(\d+) model=(\S+) matCube=(\d+) "
    r"dynamic=(\d+) current=(\d)")


def capture(run, tag, legacy=False, skip=0):
    directory = run / tag
    directory.mkdir()
    environment = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_MIRROR_PAIR": "1",
        "GX_DYNAMIC_ORIGIN_TRACE": "1",
        "GX_T_DYNAMIC_BIND_TRACE": "1",
        "GX_T_VIEW_SHAKE": "1",
        "GX_T_VIEW_SHAKE_AMP": "0.2",
        "GX_T_VIEW_SHAKE_ANGLE": "0",
        "GX_T_VIEW_SHAKE_TIME": "0.5",
        "GX_T_VIEW_SHAKE_SEED": "7",
        "GX_T_TAA": "0",
        "GX_T_BLOOM": "0",
        "GX_T_FOG": "0",
        "GX_T_SSAO": "0",
    }
    if legacy:
        environment["GX_T_DYNAMIC_LEGACY_ORIGIN"] = "1"
    if skip:
        environment["GX_T_CUBEMAP_SKIP_FROM"] = str(skip)
    result = audit.run_scene(
        "--showcase-minimal", audit.scene_env(environment, clean=True),
        width=WIDTH, height=HEIGHT, frames=FRAME + 1, shot_frame=FRAME,
        screenshot_dir=directory, timeout=180, check=True, clean=True)
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: screenshot missing")
    return audit.load_rgb(shot), log


#ai: GX-I364 — generic cube inspector must require a current accepted capture.
def capture_cube_view(run, tag, skip=None, view=True):
    directory = run / tag
    directory.mkdir()
    environment = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_MIRROR_PAIR": "1",
        "GX_DYNAMIC_ORIGIN_TRACE": "1",
        "GX_T_VIEW_SHAKE": "1",
        "GX_T_VIEW_SHAKE_AMP": "0.2",
        "GX_T_VIEW_SHAKE_ANGLE": "0",
        "GX_T_VIEW_SHAKE_TIME": "0.5",
        "GX_T_VIEW_SHAKE_SEED": "7",
        "GX_T_TAA": "0",
        "GX_T_BLOOM": "0",
        "GX_T_FOG": "0",
        "GX_T_SSAO": "0",
    }
    if view:
        environment["GX_RT_VIEW"] = "cube"
    if skip is not None:
        environment["GX_T_CUBEMAP_SKIP_FROM"] = str(skip)
    result = audit.run_scene(
        "--showcase-minimal", audit.scene_env(environment, clean=True),
        width=WIDTH, height=HEIGHT, frames=24, shot_frame=23,
        screenshot_dir=directory, timeout=120, check=True, clean=True)
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: screenshot missing")
    return audit.load_rgb(shot), log


#ai: default planar state without a reflection consumer must not capture a cube.
def capture_preset_gate(run, tag, reflective):
    directory = run / tag
    directory.mkdir()
    preset = directory / "preset.json"
    preset.write_text(json.dumps({
        "name": "Dynamic cube consumer gate",
        "state": {
            "ENABLE_ENV_AMBIENT": False,
            "ENABLE_REFLECTIONS": bool(reflective),
            "ENABLE_PLANAR_REFLECTIONS": True,
            "ENABLE_SSR": False,
            "ENABLE_WATER": False,
            "ENABLE_SHADOWS": False,
            "ENABLE_BLOOM": False,
            "ENABLE_TAA": False,
            "ENABLE_SSAO": False,
            "ENABLE_FOG": False,
            "ENABLE_PROCEDURAL_SKY": False,
            "ENABLE_SKYBOX": False,
            "ENABLE_PHONG": True,
            "shaderQuality": 0,
        },
        "models": [{
            "path": "resources/model/primitive/cube.glb",
            "params": {
                "pos": [0, 0, 0], "scale": [1, 1, 1],
                "textVisible": False,
                "enableReflections": bool(reflective),
                "planarReflection": False,
            },
        }],
        "camera": {
            "position": [0, 2, -8], "target": [0, 0, 0],
            "up": [0, 1, 0], "fovy": 45, "projection": 0,
        },
    }))
    environment = audit.scene_env({
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_FIXED_DT": "0.0166666667",
        "GX_DYNAMIC_ORIGIN_TRACE": "1",
    }, clean=True)
    result = audit.run_scene(
        "--gfx", environment, width=WIDTH, height=HEIGHT, fps=None,
        frames=12, timeout=60, check=True, clean=True,
        extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    marker = log.find("Preset loaded")
    if marker < 0:
        raise RuntimeError(f"{tag}: preset did not load")
    return log[marker:]


def close(a, b, tol=0.01):
    return all(abs(a[i] - b[i]) <= tol for i in range(3))


def difference(first, second):
    delta = np.abs(first[96:] - second[96:])
    return {
        "mean_abs_channel": float(delta.mean()),
        "fraction_over_2": float((delta.mean(axis=2) > 2.0).mean()),
    }


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.out.resolve()
    OUT.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=OUT))
    try:
        with audit.settings_clean():
            current, current_log = capture(run, "current")
            repeat, repeat_log = capture(run, "current_repeat")
            legacy, legacy_log = capture(run, "legacy", legacy=True)
            skip, skip_log = capture(run, "skip", skip=25)
            never, never_log = capture(run, "never", skip=1)
            cube_view, cube_view_log = capture_cube_view(
                run, "cube_view_valid")
            cube_baseline, _ = capture_cube_view(
                run, "cube_view_baseline", view=False)
            skipped_view, skipped_view_log = capture_cube_view(
                run, "cube_view_skip", skip=20)
            skipped_baseline, _ = capture_cube_view(
                run, "cube_view_skip_baseline", skip=20, view=False)
            no_consumer_log = capture_preset_gate(
                run, "no_consumer", False)
            consumer_log = capture_preset_gate(
                run, "consumer_control", True)

        caps = CAP_RE.findall(current_log)
        orgs = ORG_RE.findall(current_log)
        if not caps or not orgs:
            raise RuntimeError("current trace missing")
        cap = caps[-1]
        if cap[4] != "1":
            raise RuntimeError(f"current capture not ok: {cap}")
        recorded = tuple(float(value) for value in cap[1:4])
        latest = [row for row in orgs if int(row[0]) == int(cap[0])]
        if not latest or any(row[1] != "1" or row[2] != "0" for row in latest):
            raise RuntimeError(f"current consumer state wrong: {latest[-3:]}")
        for row in latest:
            used = tuple(float(value) for value in row[6:9])
            if not close(used, recorded):
                raise RuntimeError(
                    f"current consumer used={used} recorded={recorded}")

        legacy_orgs = [row for row in ORG_RE.findall(legacy_log)
                       if int(row[0]) == FRAME]
        if not legacy_orgs or any(row[1] != "1" or row[2] != "1"
                                 for row in legacy_orgs):
            raise RuntimeError("legacy origin trace missing")
        legacy_used = {tuple(round(float(value), 3) for value in row[6:9])
                       for row in legacy_orgs}
        if len(legacy_used) < 2 or any(close(row, recorded)
                for row in legacy_used):
            raise RuntimeError(
                f"legacy did not split receiver origins: {legacy_used}")

        skip_caps = [row for row in CAP_RE.findall(skip_log)
                     if int(row[0]) > 25 and row[4] == "1"]
        skip_orgs = [row for row in ORG_RE.findall(skip_log)
                     if int(row[0]) == FRAME]
        if skip_caps:
            raise RuntimeError(f"warm-skip still captured a cube: {skip_caps}")
        if not skip_orgs or any(row[1] != "0" for row in skip_orgs):
            raise RuntimeError("warm-skip did not fail closed")

        no_consumer_caps = CAP_RE.findall(no_consumer_log)
        if no_consumer_caps:
            raise RuntimeError(
                f"unused dynamic cube captured without a consumer: "
                f"{no_consumer_caps[:2]}")
        consumer_caps = CAP_RE.findall(consumer_log)
        if not any(row[4] == "1" for row in consumer_caps):
            raise RuntimeError(
                "consumer control did not capture a complete cube")

        mat_rows = MAT_RE.findall(
            current_log + skip_log + never_log)
        cube_view_delta = float(np.abs(
            cube_view.astype(np.float32)
            - cube_baseline.astype(np.float32)).mean())
        if cube_view_delta < 0.5:
            raise RuntimeError(
                f"cube inspector valid arm did not draw ({cube_view_delta})")
        valid_caps = CAP_RE.findall(cube_view_log)
        valid_ok = [int(row[0]) for row in valid_caps if row[4] == "1"]
        if not valid_ok or max(valid_ok) < 22:
            raise RuntimeError(
                f"cube inspector valid arm capture missing "
                f"(max={max(valid_ok) if valid_ok else None})")
        skip_caps = CAP_RE.findall(skipped_view_log)
        skip_ok = [int(row[0]) for row in skip_caps if row[4] == "1"]
        if not any(frame < 20 for frame in skip_ok):
            raise RuntimeError(
                f"cube inspector skip arm lacked warm capture: {skip_ok}")
        if any(frame >= 20 for frame in skip_ok):
            raise RuntimeError(
                f"cube inspector skip arm captured after skip: {skip_ok}")
        skipped_view_delta = float(np.abs(
            skipped_view.astype(np.float32)
            - skipped_baseline.astype(np.float32)).mean())
        if skipped_view_delta > 0.01:
            raise RuntimeError(
                "warm-skipped cube inspector drew retained content "
                f"({skipped_view_delta})")
        if not mat_rows:
            raise RuntimeError("dynamic material trace missing")
        if not any(int(row[3]) > 0 for row in mat_rows):
            raise RuntimeError("dynamic material trace never saw a cube")
        leaks = [row for row in mat_rows
                 if int(row[3]) > 0 and int(row[2]) == int(row[3])]
        if leaks:
            raise RuntimeError(
                f"material retained the dynamic cube: {leaks[:3]}")
        active_delta = difference(current, skip)
        if (active_delta["mean_abs_channel"] < ACTIVE_MIN_MEAN
                or active_delta["fraction_over_2"] < ACTIVE_MIN_FRACTION):
            raise RuntimeError(
                "warm-skip did not change the image: "
                f"mean={active_delta['mean_abs_channel']:.4f} "
                f"fraction={active_delta['fraction_over_2']:.4f}")

        delta = np.abs(current - legacy)
        mean = float(delta.mean())
        fraction = float((delta.max(axis=2) > 2.0).mean())
        if mean < 0.5 or fraction < 0.01:
            raise RuntimeError(
                f"origin change too small: mean={mean:.4f} "
                f"fraction={fraction:.4f}")
        repeat_delta = float(np.abs(current - repeat).mean())
        if repeat_delta > 0.01:
            raise RuntimeError(f"current origin not deterministic: {repeat_delta:.4f}")
        print("DYNAMIC_ORIGIN_CHECK: PASS "
              f"recorded={recorded} legacy={sorted(legacy_used)} "
              f"mean={mean:.3f} fraction={fraction:.4f} "
              f"skip=closed mat=clean unused=0 "
              f"control={len(consumer_caps)} "
              f"active_mean={active_delta['mean_abs_channel']:.3f} "
              f"repeat={repeat_delta:.4f}")
        return 0
    except (OSError, RuntimeError) as error:
        print(f"DYNAMIC_ORIGIN_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
