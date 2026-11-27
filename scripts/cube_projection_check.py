#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I176 C10 — point-shadow cube lookup is fixed at 90 degrees, and the
#   raymarch face-cubemap API must cover each face with a face-sized quad.
"""Pin cube capture projections at the point-shadow and raymarch APIs."""

import argparse
import json
from pathlib import Path
import re
import sys

import numpy as np
from PIL import Image

import audit_common as audit
import gfx_shadow_check as shadow_fixture


ROOT = audit.ROOT
OUT = audit.SCRATCH / "cube_projection_check"
WIDTH = 1024
HEIGHT = 768
FRAME = 30
CLEAR_LUMA = 0.2126 * 0.3 + 0.7152 * 0.5 + 0.0722 * 0.8
FOV_RE = re.compile(
    r"POINT_SHADOW_FOV: authored=([-0-9.]+) used=([-0-9.]+) legacy=(\d)")
FACE_RE = re.compile(
    r"RAYMARCH_CUBE_FACE: face=(\d+) size=(\d+) fov=([-0-9.]+) "
    r"legacy=(\d) res=(\d+)x(\d+)")
PROBE_RE = re.compile(
    r"RAYMARCH_CUBE_PROBE: face=(\d+) lmin=([-0-9.]+) lmax=([-0-9.]+) "
    r"lmean=([-0-9.]+) lstd=([-0-9.]+)")


def point_fixture(template, run, tag, fov):
    preset = run / (tag + ".json")
    shadow_fixture.make_fixture(
        template, preset, "px", True, (0.04, 0.01, 0.04))
    data = json.loads(preset.read_text())
    data["lights"][0]["shadowFov"] = fov
    data["state"].update({
        "ENABLE_AUTO_EXPOSURE": False,
        "ENABLE_AGX_TONEMAP": False,
        "ENABLE_FXAA": False,
        "ENABLE_TAA": False,
    })
    preset.write_text(json.dumps(data, indent=2) + "\n")
    return preset


def point_capture(run, template, tag, fov, legacy):
    preset = point_fixture(template, run, tag, fov)
    shot = run / ("shot_" + tag)
    shot.mkdir()
    environment = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_T_POINT_SHADOW_FOV_TRACE": "1",
    }
    if legacy:
        environment["GX_T_POINT_SHADOW_FOV_LEGACY"] = "1"
    with audit.settings_clean():
        result = audit.run_scene(
            "--gfx", environment, width=WIDTH, height=HEIGHT, frames=FRAME,
            shot_frame=FRAME, timeout=180, screenshot_dir=shot,
            screenshot_after=True, check=True, clean=True,
            extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (run / (tag + ".log")).write_text(log)
    rows = [(float(authored), float(used), int(flag))
            for authored, used, flag in FOV_RE.findall(log)]
    if not rows:
        raise RuntimeError(f"{tag}: point-shadow FOV trace missing")
    if legacy:
        if any(used != fov for _, used, _ in rows):
            raise RuntimeError(
                f"{tag}: legacy did not keep authored FOV: {rows[-3:]}")
    elif any(used != 90.0 for _, used, _ in rows):
        raise RuntimeError(f"{tag}: non-canonical used FOV: {rows[-3:]}")
    if any(flag != (1 if legacy else 0) for _, _, flag in rows):
        raise RuntimeError(f"{tag}: legacy flag mismatch: {rows[-3:]}")
    if not any(authored == fov for authored, _, _ in rows):
        raise RuntimeError(f"{tag}: authored FOV was not observed")
    shots = sorted(shot.glob("gXss_*.png"))
    if not shots:
        raise RuntimeError(f"{tag}: screenshot missing")
    image = np.asarray(
        Image.open(shots[-1]).convert("RGB"), dtype=np.float32)
    return rows, image


def image_delta(first, second):
    if first.shape != second.shape:
        raise RuntimeError(
            f"capture size mismatch {first.shape} vs {second.shape}")
    delta = np.abs(first - second).mean(axis=2)
    return float(delta.mean()), float((delta > 30.0).mean())


def raymarch_run(run, tag, legacy):
    environment = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_RAYMARCH_CUBE_PROBE": "1",
        "GX_T_RAYMARCH_CUBE_TRACE": "1",
    }
    if legacy:
        environment["GX_T_RAYMARCH_CUBE_LEGACY"] = "1"
    with audit.settings_clean():
        result = audit.run_scene(
            "--raymarch", environment, width=960, height=600, frames=6,
            timeout=240, check=True, clean=True)
    log = audit.strip_ansi(result.stdout or "")
    (run / ("raymarch_" + tag + ".log")).write_text(log)
    faces = {}
    for face, size, fov, flag, width, height in FACE_RE.findall(log):
        index = int(face)
        if index in faces:
            raise RuntimeError(f"{tag}: duplicate face trace {index}")
        faces[index] = (int(size), float(fov), int(flag),
                        int(width), int(height))
    if set(faces) != set(range(6)):
        raise RuntimeError(f"{tag}: face traces {sorted(faces)}")
    for index, (size, fov, flag, width, height) in faces.items():
        if size != 64 or width != 64 or height != 64:
            raise RuntimeError(f"{tag}: face {index} extent {size}/{width}x{height}")
        if fov != 90.0:
            raise RuntimeError(f"{tag}: face {index} fov {fov}")
        if flag != (1 if legacy else 0):
            raise RuntimeError(f"{tag}: face {index} legacy flag {flag}")
    probes = {}
    for face, low, high, mean, std in PROBE_RE.findall(log):
        index = int(face)
        if index in probes:
            raise RuntimeError(f"{tag}: duplicate probe {index}")
        probes[index] = tuple(float(value) for value in (low, high, mean, std))
    if set(probes) != set(range(6)):
        raise RuntimeError(f"{tag}: probe rows {sorted(probes)}")
    return faces, probes


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.out.resolve()
    OUT.mkdir(parents=True, exist_ok=True)
    template = json.loads(
        (ROOT / "resources/tools/gfx_editor.json").read_text())
    try:
        with audit.scratch_run("cube_projection_check", root=OUT) as run:
            current90, image90 = point_capture(
                run, template, "current_90", 90.0, False)
            current60, image60 = point_capture(
                run, template, "current_60", 60.0, False)
            legacy90, legacyImage90 = point_capture(
                run, template, "legacy_90", 90.0, True)
            legacy60, legacyImage60 = point_capture(
                run, template, "legacy_60", 60.0, True)

            currentDelta = image_delta(image90, image60)
            legacyDelta = image_delta(legacyImage90, legacyImage60)
            crossDelta = image_delta(image60, legacyImage60)
            canonicalDelta = image_delta(image90, legacyImage90)
            if currentDelta[0] > 0.05 or currentDelta[1] > 0.002:
                raise RuntimeError(
                    f"current FOV 60/90 changed the frame: {currentDelta}")
            if legacyDelta[0] < 0.5 or legacyDelta[1] < 0.02:
                raise RuntimeError(
                    f"legacy FOV control is inert: {legacyDelta}")
            if crossDelta[0] < 0.5 or crossDelta[1] < 0.02:
                raise RuntimeError(
                    f"current/legacy FOV split is inert: {crossDelta}")
            if canonicalDelta[0] > 0.05 or canonicalDelta[1] > 0.002:
                raise RuntimeError(
                    f"90-degree current/legacy frames differ: {canonicalDelta}")

            currentFaces, currentProbes = raymarch_run(run, "current", False)
            legacyFaces, legacyProbes = raymarch_run(run, "legacy", True)
            currentStd = [probes[3] for probes in currentProbes.values()]
            legacyStd = [probes[3] for probes in legacyProbes.values()]
            currentMeans = [probes[2] for probes in currentProbes.values()]
            legacyMeans = [probes[2] for probes in legacyProbes.values()]
            if min(currentStd) <= 0.004 or sum(
                    std > 0.01 for std in currentStd) < 4:
                raise RuntimeError(f"current faces are empty: std={currentStd}")
            if max(currentMeans) - min(currentMeans) < 0.02:
                raise RuntimeError(
                    f"current faces are not direction-sensitive: {currentMeans}")
            if any(abs(mean - CLEAR_LUMA) <= 0.03 for mean in currentMeans):
                raise RuntimeError(
                    f"current face still shows capture clear: {currentMeans}")
            if max(legacyStd) > 1.0e-4:
                raise RuntimeError(f"legacy faces gained content: {legacyStd}")
            if max(legacyMeans) - min(legacyMeans) > 1.0e-4:
                raise RuntimeError(
                    f"legacy faces are not a uniform clear: {legacyMeans}")
            if any(abs(mean - CLEAR_LUMA) > 0.01 for mean in legacyMeans):
                raise RuntimeError(
                    f"legacy faces are not the capture clear: {legacyMeans}")
            if any(abs(first - second) <= 0.03
                   for first, second in zip(currentMeans, legacyMeans)):
                raise RuntimeError(
                    "current and legacy face means did not split")
            if len(current90) != len(current60) or len(legacy60) != len(legacy90):
                raise RuntimeError("point-shadow FOV trace count mismatch")

        print(
            "CUBE_PROJECTION_CHECK: PASS "
            f"shadow=authored90/60->used90 legacy60->60 "
            f"face_delta={crossDelta[0]:.3f}/{crossDelta[1]:.4f} "
            f"faces=6+6 rm_std={min(currentStd):.4f}..{max(currentStd):.4f} "
            f"legacy_std={max(legacyStd):.5f} clear={CLEAR_LUMA:.4f}")
        return 0
    except (OSError, RuntimeError, ValueError, KeyError) as error:
        print(f"CUBE_PROJECTION_CHECK: FAIL — {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
