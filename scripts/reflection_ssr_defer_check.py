#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I201 — single-plane SSR defer must use the current plane even when
#   the optional aux view is off. A vertical mirror defers SSR on-plane, a
#   non-planar sphere keeps SSR, a rejected capture keeps SSR on the mirror,
#   and the next frame recovers. Native SSR confidence and resolved HDR.
"""Check single-plane SSR defer with the optional aux view off/on."""

import argparse
import copy
import json
import struct
import sys
from pathlib import Path

import numpy as np

import audit_common as audit


OUT = audit.SCRATCH / "reflection_ssr_defer_check"
WIDTH = 640
HEIGHT = 480
FRAME = 30
MAX_DEFERRED_ALPHA = 0.01
MIN_SPHERE_ALPHA = 0.10
MIN_FAIL_ALPHA = 0.10
MIN_HDR_DELTA = 0.01
MAX_VALID_HDR_RATIO = 0.5
WALL_BANDS = ((0.05, 0.20, 0.30, 0.70),
              (0.70, 0.20, 0.95, 0.70))
SPHERE_ROI = (0.40, 0.40, 0.60, 0.60)
OWNER_RE = r"SSR_OWNER: frame=(\d+) planes=(\d+) capture0=(\d+) " \
           r"auxValid=(\d+) owner=(\d+) defer=(\d+)"


def rgb(value):
    return [int(value[0]), int(value[1]), int(value[2]), 255]


def fixture(aux):
    source = json.loads(
        (audit.ROOT / "resources/tools/axis_mirrors_ssr.json").read_text())
    wall = copy.deepcopy(source["models"][3])
    wall["params"].update({
        "planarReflection": True,
        "receiveSSR": True,
        "enableReflections": False,
        "usePBR": True,
        "metalness": 1.0,
        "roughness": 0.02,
        "albedo": 1.0,
        "albedoTint": rgb((255, 255, 255)),
        "emissiveColor": rgb((0, 0, 0)),
        "emissiveFactor": 0.0,
        "reflectionNormal": [0.0, 0.0, -1.0],
        "reflectionPlaneHeight": -5.0,
        "planarReflectionStrength": 1.0,
    })
    sphere = copy.deepcopy(source["models"][6])
    sphere["params"].update({
        "pos": [0.0, 1.5, 0.0],
        "scale": [1.2, 1.2, 1.2],
        "rotation": [0.0, 0.0, 0.0],
        "usePBR": True,
        "metalness": 1.0,
        "roughness": 0.02,
        "albedo": 1.0,
        "albedoTint": rgb((200, 200, 200)),
        "emissiveColor": rgb((0, 0, 0)),
        "emissiveFactor": 0.0,
        "receiveSSR": True,
        "enableReflections": False,
        "planarReflection": False,
        "nonPlanarReflection": False,
    })
    data = copy.deepcopy(source)
    data["name"] = "Single-plane SSR defer lab"
    data["description"] = (
        "A vertical mirror and a non-planar sphere. The mirror must defer SSR "
        "with the aux view off or on; the sphere keeps SSR; a rejected mirror "
        "capture keeps SSR and recovers on the next frame.")
    data["state"].update({
        "ENABLE_SSR": True,
        "SSR_HDR": True,
        "ENABLE_PLANAR_REFLECTIONS": True,
        "ENABLE_SSR_AUXVIEW": bool(aux),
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
    data["ssr"].update({
        "resolutionDivisor": 1,
        "maxBounces": 1,
    })
    camera = {
        "position": [0.0, 2.0, -8.0],
        "target": [0.0, 1.5, 5.0],
        "up": [0.0, 1.0, 0.0],
        "fovy": 45.0,
        "projection": 0,
    }
    data["camera"] = camera
    data["cameras"] = [{"name": "Camera 1", "description": "", "view": camera}]
    data["models"] = [wall, sphere]
    data["lights"] = []
    data["textures"] = []
    return data


def read_rt(path):
    data = path.read_bytes()
    if len(data) < 20 or data[:8] != b"GXRTF32\0":
        raise RuntimeError(f"{path}: invalid RT dump header")
    width, height, channels = struct.unpack_from("<III", data, 8)
    values = np.frombuffer(data, dtype="<f4", offset=20)
    if width != WIDTH or height != HEIGHT or channels < 4 \
            or values.size != width * height * channels:
        raise RuntimeError(f"{path}: invalid RT dump dimensions")
    pixels = values.reshape((height, width, channels))
    if not np.isfinite(pixels).all():
        raise RuntimeError(f"{path}: non-finite RT payload")
    return pixels


def read_hdr(path):
    data = path.read_bytes()
    if len(data) < 20 or data[:8] != b"GXHDR1\0\0":
        raise RuntimeError(f"{path}: invalid HDR dump header")
    width, height, channels = struct.unpack_from("<III", data, 8)
    values = np.frombuffer(data, dtype="<f4", offset=20)
    if (width, height, channels) != (WIDTH, HEIGHT, 4) \
            or values.size != width * height * channels:
        raise RuntimeError(f"{path}: invalid HDR dump dimensions")
    pixels = values.reshape((height, width, channels))
    if not np.isfinite(pixels).all():
        raise RuntimeError(f"{path}: non-finite HDR payload")
    return pixels


def capture(run, tag, aux, extra_env=None, hdr=False, ssr=True):
    directory = run / tag
    directory.mkdir()
    preset = run / (tag + ".json")
    preset.write_text(json.dumps(fixture(aux)))
    environment = {
        "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
        "GX_NO_AE": "1",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_EDITOR_DEFAULT_SCENE": "0",
        "GX_T_SSRENV": "0",
        "GX_T_SSR_RES": "1",
        "GX_T_SSRAUX": "1" if aux else "0",
        "GX_T_PLANAR_OWNER": "1",
        "GX_T_PLANAR_OWNER_GATE": "1",
        "GX_SSR_AUX_TRACE": "1",
        "GX_T_PLANAR_CAPTURE_TRACE": "1",
        "GX_RT_VIEW": "ssr",
        "GX_RT_DUMP_DIR": str(directory),
        "GX_RT_DUMP_FRAME": str(FRAME),
        "GX_RT_DUMP_COUNT": "1",
    }
    if not ssr:
        environment["GX_T_SSR"] = "0"
    if extra_env:
        environment.update(extra_env)
    if hdr:
        environment.update({
            "GX_T_HDRDUMP": "1",
            "GX_HDRDUMP_RT": "ssr",
            "GX_HDRDUMP_FRAME": str(FRAME),
            "GX_HDRDUMP_PATH": str(directory / "hdr.bin"),
        })
    result = audit.run_scene(
        "--gfx", audit.scene_env(environment, clean=True),
        width=WIDTH, height=HEIGHT, frames=FRAME + 10, shot_frame=FRAME,
        timeout=240, check=False, extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (run / (tag + ".log")).write_text(log)
    if result.returncode != 0:
        raise RuntimeError(f"{tag}: exit {result.returncode}")
    if "Preset loaded" not in log:
        raise RuntimeError(f"{tag}: preset did not load")
    if "GL_DEBUG [HIGH]" in log or "[ ERROR ]" in log:
        raise RuntimeError(f"{tag}: engine/GL error")
    if hdr:
        return read_hdr(directory / "hdr.bin")
    files = sorted(directory.glob(f"ssr_{FRAME:06d}.gxrt"))
    if len(files) != 1:
        raise RuntimeError(
            f"{tag}: SSR dump missing/stale ({len(files)} files)")
    return read_rt(files[0])


def roi_mean(image, roi):
    x0, y0, x1, y1 = roi
    xa = int(x0 * WIDTH)
    xb = int(x1 * WIDTH)
    ya = int(y0 * HEIGHT)
    yb = int(y1 * HEIGHT)
    region = image[ya:yb, xa:xb]
    if not np.isfinite(region).all():
        raise RuntimeError("ROI payload contains non-finite samples")
    result = float(region.mean())
    if not np.isfinite(result):
        raise RuntimeError("ROI mean is non-finite")
    return result


def wall_alpha(pixels):
    alpha = pixels[..., 3]
    return max(roi_mean(alpha, band) for band in WALL_BANDS)


def sphere_alpha(pixels):
    return roi_mean(pixels[..., 3], SPHERE_ROI)


def owner_state(log, tag):
    import re
    rows = re.findall(OWNER_RE, log)
    if not rows:
        raise RuntimeError(f"{tag}: SSR_OWNER trace missing")
    frame = str(FRAME)
    match = [row for row in rows if row[0] == frame]
    if not match:
        raise RuntimeError(f"{tag}: SSR_OWNER frame {FRAME} missing")
    row = match[-1]
    return int(row[2]), int(row[4])


def hdr_wall(pixels):
    return max(roi_mean(pixels[..., :3], band) for band in WALL_BANDS)


def hdr_sphere(pixels):
    return roi_mean(pixels[..., :3], SPHERE_ROI)


def checks(run):
    off = capture(run, "aux_off", False)
    on = capture(run, "aux_on", True)
    fail = capture(run, "aux_off_fail", False,
        extra_env={"GX_T_PLANAR_CAPTURE_FAIL": f"0@{FRAME}"})
    warm = capture(run, "aux_off_warm", False,
        extra_env={"GX_T_PLANAR_CAPTURE_FAIL": f"0@{FRAME - 1}"})

    for tag, pixels in (("aux_off", off), ("aux_on", on), ("warm", warm)):
        if wall_alpha(pixels) > MAX_DEFERRED_ALPHA:
            raise RuntimeError(
                f"{tag}: mirror SSR was not deferred "
                f"({wall_alpha(pixels):.4f})")
        if sphere_alpha(pixels) < MIN_SPHERE_ALPHA:
            raise RuntimeError(
                f"{tag}: sphere SSR was lost ({sphere_alpha(pixels):.4f})")
    if wall_alpha(fail) < MIN_FAIL_ALPHA:
        raise RuntimeError(
            f"fail: rejected mirror capture lost SSR "
            f"({wall_alpha(fail):.4f})")
    if sphere_alpha(fail) < MIN_SPHERE_ALPHA:
        raise RuntimeError(
            f"fail: sphere SSR was lost ({sphere_alpha(fail):.4f})")

    for tag, expected in (("aux_off", (1, 1)), ("aux_on", (1, 1)),
                          ("aux_off_warm", (1, 1)), ("aux_off_fail", (0, 0))):
        log = (run / (tag + ".log")).read_text()
        capture0, owner = owner_state(log, tag)
        if (capture0, owner) != expected:
            raise RuntimeError(
                f"{tag}: owner state {(capture0, owner)} != {expected}")

    off_hdr = capture(run, "hdr_off", False, hdr=True)
    fail_hdr = capture(run, "hdr_fail", False, hdr=True,
        extra_env={"GX_T_PLANAR_CAPTURE_FAIL": f"0@{FRAME}"})
    off_ref = capture(run, "hdr_ssr_off", False, hdr=True, ssr=False)
    off_delta = abs(hdr_wall(off_hdr) - hdr_wall(off_ref))
    fail_delta = abs(hdr_wall(fail_hdr) - hdr_wall(off_ref))
    if fail_delta < MIN_HDR_DELTA:
        raise RuntimeError(
            f"resolved HDR did not see the rejected-mirror SSR overlay "
            f"({fail_delta:.4f})")
    if off_delta > fail_delta * MAX_VALID_HDR_RATIO:
        raise RuntimeError(
            f"deferred mirror HDR differs from the SSR-off reference "
            f"({off_delta:.4f} vs {fail_delta:.4f})")
    sphere_delta = abs(hdr_sphere(off_hdr) - hdr_sphere(fail_hdr))
    if sphere_delta > 0.05:
        raise RuntimeError(
            f"sphere HDR changed with the mirror capture ({sphere_delta:.4f})")

    print("REFLECTION_SSR_DEFER_CHECK: PASS "
          f"wall_off={wall_alpha(off):.4f} wall_on={wall_alpha(on):.4f} "
          f"wall_fail={wall_alpha(fail):.4f} wall_warm={wall_alpha(warm):.4f} "
          f"sphere={sphere_alpha(off):.4f}/{sphere_alpha(fail):.4f} "
          f"hdr={off_delta:.4f}/{fail_delta:.4f} "
          f"sphere_hdr={sphere_delta:.4f} owner=1/0")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    try:
        with audit.settings_clean():
            with audit.scratch_run(
                    "reflection_ssr_defer_check",
                    root=args.out.resolve()) as run:
                checks(run)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"REFLECTION_SSR_DEFER_CHECK: FAIL — {error}",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
