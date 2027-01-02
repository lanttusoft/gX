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
MIN_PROXIMITY_PIXELS = int(WIDTH * HEIGHT * 0.8)
MIN_PROXIMITY_ALPHA = 0.20
MIN_CURVED_OWNER_PIXELS = 1000
MIN_CURVED_SSR_PIXELS = 500
MIN_CURVED_SSR_MEAN = 0.01
MIN_CURVED_COMMIT_PIXELS = 100
EXACT_EPSILON = 1.0e-6
WALL_BANDS = ((0.05, 0.20, 0.30, 0.70),
              (0.70, 0.20, 0.95, 0.70))
SPHERE_ROI = (0.40, 0.40, 0.60, 0.60)
OWNER_RE = r"SSR_OWNER: frame=(\d+) planes=(\d+) capture0=(\d+) " \
           r"auxValid=(\d+) owner=(\d+) defer=(\d+) state=(\d+) gate=(\d+) " \
           r"ownerMap=(\d+) exactOwner=(\d+)"
FALLBACK_RE = r"PLANAR_SSR_FALLBACK: frame=(\d+) enabled=(\d+) " \
              r"map=(\d+) f0=(\d+) coverage=(\d+) " \
              r"capture_mask=0x([0-9a-fA-F]+) defer=(\d+) " \
              r"planar=(\d+) owner=(\d+)"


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


#ai: GX-I364 — non-owner surface close to the mirror plane; fallback-only
#   defer must follow the owner map, not plane proximity.
def proximity_fixture():
    data = fixture(False)
    slab = copy.deepcopy(data["models"][1])
    slab["path"] = "resources/model/primitive/cube.glb"
    slab["useTextures"] = False
    slab["params"].update({
        "pos": [0.0, 1.5, 4.95],
        "scale": [20.0, 20.0, 0.02],
        "rotation": [0.0, 0.0, 0.0],
        "planarReflection": False,
        "nonPlanarReflection": False,
        "receiveSSR": True,
        "enableReflections": False,
        "usePBR": True,
        "metalness": 1.0,
        "roughness": 0.02,
        "albedo": 1.0,
        "albedoTint": rgb((200, 200, 200)),
        "emissiveColor": rgb((0, 0, 0)),
        "emissiveFactor": 0.0,
    })
    data["name"] = "Fallback-only proximity negative"
    data["description"] = (
        "A non-planar metallic slab sits 0.05 from the planar wall plane. "
        "Exact owner-map defer must keep its ordinary SSR unchanged.")
    data["models"].append(slab)
    return data


#ai: GX-I364 — explicit curved planar owner on a nonzero plane; ordinary
#   map-mode defer must not suppress its authored SSR when fallback is off.
def curved_owner_fixture(receive_ssr=True):
    data = fixture(False)
    sphere = data["models"][1]
    sphere["params"].update({
        "pos": [0.0, 0.5, 0.0],
        "scale": [3.0, 0.75, 3.0],
        "rotation": [0.0, 0.0, 0.0],
        "planarReflection": True,
        "nonPlanarReflection": True,
        "receiveSSR": receive_ssr,
        "enableReflections": False,
        "usePBR": True,
        "metalness": 1.0,
        "roughness": 0.02,
        "albedo": 1.0,
        "albedoTint": rgb((200, 200, 200)),
        "emissiveColor": rgb((0, 0, 0)),
        "emissiveFactor": 0.0,
        "reflectionNormal": [0.0, 1.0, 0.0],
        "reflectionPlaneHeight": 0.92,
        "planarReflectionStrength": 1.0,
    })
    data["name"] = "Explicit curved owner SSR defer"
    data["description"] = (
        "An explicit curved planar receiver creates a nonzero plane. Ordinary "
        "owner-map defer must keep its SSR; only flat owners defer.")
    return data


def read_rt(path):
    data = path.read_bytes()
    if len(data) < 20 or data[:8] != b"GXRTF32\0":
        raise RuntimeError(f"{path}: invalid RT dump header")
    width, height, channels = struct.unpack_from("<III", data, 8)
    values = np.frombuffer(data, dtype="<f4", offset=20)
    if width != WIDTH or height != HEIGHT or channels != 4 \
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


def capture(run, tag, aux, extra_env=None, hdr=False, ssr=True,
            document=None, with_map=False, frames=None):
    directory = run / tag
    directory.mkdir()
    preset = run / (tag + ".json")
    if document is None:
        document = fixture(aux)
    preset.write_text(json.dumps(document))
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
            "GX_HDRDUMP_RT": "ssr" if ssr else "",
            "GX_HDRDUMP_FRAME": str(FRAME),
            "GX_HDRDUMP_PATH": str(directory / "hdr.bin"),
        })
    result = audit.run_scene(
        "--gfx", audit.scene_env(environment, clean=True),
        width=WIDTH, height=HEIGHT,
        frames=FRAME + 10 if frames is None else frames,
        shot_frame=FRAME, timeout=240, check=False,
        extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (run / (tag + ".log")).write_text(log)
    if result.returncode != 0:
        raise RuntimeError(f"{tag}: exit {result.returncode}")
    if "Preset loaded" not in log:
        raise RuntimeError(f"{tag}: preset did not load")
    if "GL_DEBUG [HIGH]" in log or "[ ERROR ]" in log:
        raise RuntimeError(f"{tag}: engine/GL error")
    if hdr:
        hdr_pixels = read_hdr(directory / "hdr.bin")
        if not with_map:
            return hdr_pixels
        files = sorted(directory.glob("ssr_*.gxrt"))
        if len(files) != 1 \
                or files[0].name != f"ssr_{FRAME:06d}.gxrt":
            raise RuntimeError(
                f"{tag}: SSR dump missing/stale ({len(files)} files)")
        return hdr_pixels, read_rt(files[0])
    files = sorted(directory.glob("ssr_*.gxrt"))
    if len(files) != 1 \
            or files[0].name != f"ssr_{FRAME:06d}.gxrt":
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


def owner_trace(log, tag):
    import re
    rows = re.findall(OWNER_RE, log)
    if not rows:
        raise RuntimeError(f"{tag}: SSR_OWNER trace missing")
    frame = str(FRAME)
    match = [row for row in rows if row[0] == frame]
    if not match:
        raise RuntimeError(f"{tag}: SSR_OWNER frame {FRAME} missing")
    if len(match) != 1:
        raise RuntimeError(
            f"{tag}: duplicate SSR_OWNER trace for frame {FRAME} "
            f"({len(match)} rows)")
    row = match[0]
    return {
        "planes": int(row[1]), "capture0": int(row[2]),
        "auxValid": int(row[3]), "owner": int(row[4]),
        "defer": int(row[5]), "state": int(row[6]), "gate": int(row[7]),
        "ownerMap": int(row[8]), "exactOwner": int(row[9]),
    }


def fallback_trace(log, tag):
    import re
    rows = re.findall(FALLBACK_RE, log)
    if not rows:
        raise RuntimeError(f"{tag}: PLANAR_SSR_FALLBACK trace missing")
    frame = str(FRAME)
    match = [row for row in rows if row[0] == frame]
    if not match:
        raise RuntimeError(
            f"{tag}: PLANAR_SSR_FALLBACK frame {FRAME} missing")
    if len(match) != 1:
        raise RuntimeError(
            f"{tag}: duplicate PLANAR_SSR_FALLBACK trace for frame {FRAME} "
            f"({len(match)} rows)")
    row = match[0]
    return {
        "enabled": int(row[1]), "map": int(row[2]),
        "f0": int(row[3]), "coverage": int(row[4]),
        "mask": int(row[5], 16), "defer": int(row[6]),
        "planar": int(row[7]), "owner": int(row[8]),
    }


def owner_state(log, tag):
    trace = owner_trace(log, tag)
    return trace["capture0"], trace["owner"]


def read_owner(path):
    data = Path(path).read_bytes()
    if len(data) < 16 or data[:8] != b"PLANOW01":
        raise RuntimeError("invalid owner dump header")
    width, height = struct.unpack_from("<II", data, 8)
    if (width, height) != (WIDTH, HEIGHT):
        raise RuntimeError("invalid owner dump dimensions")
    if len(data) != 16 + width * height * 4:
        raise RuntimeError("invalid owner dump extent")
    pixels = np.frombuffer(data, dtype=np.uint8, offset=16).reshape(
        height, width, 4).copy()
    return pixels


def curved_owner_mask(rgba):
    owner_g = rgba[..., 1].astype("<f4") / 255.0
    owner_b = rgba[..., 2].astype("<f4") / 255.0
    conf_t = np.clip((owner_g * owner_b - 0.15) / 0.40, 0.0, 1.0)
    owner_conf = conf_t * conf_t * (3.0 - 2.0 * conf_t)
    return ((rgba[..., 0] == 2)
            & (rgba[..., 3] > 64)
            & (rgba[..., 3] < 192)
            & (owner_conf > 0.5))


def require_exact_payload(label, left, right):
    if left.shape != right.shape:
        raise RuntimeError(f"{label}: shape {left.shape} != {right.shape}")
    delta = float(np.abs(left - right).max())
    if not np.isfinite(delta) or delta > EXACT_EPSILON:
        raise RuntimeError(f"{label}: payload changed (max {delta:.6f})")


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
                          ("aux_off_warm", (1, 1)), ("aux_off_fail", (0, 1))):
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

    #ai: GX-I364 — fallback-only defer must not use plane proximity to zero
    #    ordinary SSR on a non-owner surface beside the mirror plane.
    prox_doc = proximity_fixture()
    prox_env = {
        "GX_T_PLANAR_OWNER_GATE": "0",
        "GX_T_PLANAR_SSR_FALLBACK": "1",
        "GX_T_REFLECTION_F0": "1",
        "GX_T_PLANAR_SSR_FALLBACK_TRACE": "1",
    }
    prox_owner_paths = {
        tag: run / f"prox_{tag}_owner.bin"
        for tag in ("on", "off", "zero")
    }
    prox_on_hdr, prox_on_map = capture(
        run, "prox_on", False,
        extra_env={**prox_env,
                   "GX_T_PLANAR_OWNER_DUMP": str(prox_owner_paths["on"])},
        hdr=True, with_map=True, document=prox_doc, frames=FRAME)
    prox_off_hdr, prox_off_map = capture(
        run, "prox_off", False,
        extra_env={**prox_env, "GX_T_DEFER": "0",
                   "GX_T_PLANAR_OWNER_DUMP": str(prox_owner_paths["off"])},
        hdr=True, with_map=True, document=prox_doc, frames=FRAME)
    prox_zero_hdr, prox_zero_map = capture(
        run, "prox_zero", False,
        extra_env={**prox_env, "GX_T_PLANAR_SSR_FALLBACK": "0",
                   "GX_T_PLANAR_OWNER_DUMP": str(prox_owner_paths["zero"])},
        hdr=True, with_map=True, document=prox_doc, frames=FRAME)
    prox_owner = read_owner(prox_owner_paths["on"])[..., 0]
    if int((prox_owner == 0).sum()) < int(WIDTH * HEIGHT * 0.9):
        raise RuntimeError("proximity fixture is not a non-owner surface")
    prox_alpha = prox_on_map[..., 3]
    nonowner_alpha = prox_alpha[prox_owner == 0]
    prox_pixels = int((nonowner_alpha > 0.01).sum())
    prox_mean = float(nonowner_alpha.mean())
    if prox_pixels < MIN_PROXIMITY_PIXELS \
            or prox_mean < MIN_PROXIMITY_ALPHA:
        raise RuntimeError(
            "proximity positive: non-owner slab lost ordinary SSR "
            f"(pixels={prox_pixels} mean={prox_mean:.4f})")
    for label, hdr_img, map_img in (
            ("defer-off", prox_off_hdr, prox_off_map),
            ("fallback-off", prox_zero_hdr, prox_zero_map)):
        require_exact_payload(f"proximity {label} HDR",
            prox_on_hdr, hdr_img)
        require_exact_payload(f"proximity {label} SSR map",
            prox_on_map, map_img)
    prox_traces = {
        tag: (owner_trace((run / f"prox_{tag}.log").read_text(), f"prox_{tag}"),
              fallback_trace((run / f"prox_{tag}.log").read_text(),
                             f"prox_{tag}"))
        for tag in ("on", "off", "zero")
    }
    on_owner, on_fallback = prox_traces["on"]
    if (on_owner["state"], on_owner["gate"], on_owner["capture0"],
            on_owner["owner"], on_owner["defer"], on_owner["ownerMap"],
            on_owner["exactOwner"]) != (1, 0, 1, 1, 1, 1, 1):
        raise RuntimeError(
            f"prox_on: fallback-only owner state changed: {on_owner}")
    if (on_fallback["enabled"], on_fallback["map"], on_fallback["f0"],
            on_fallback["coverage"], on_fallback["mask"],
            on_fallback["defer"], on_fallback["planar"]) \
            != (1, 1, 1, 1, 0x1, 1, 1):
        raise RuntimeError(
            f"prox_on: fallback admission changed: {on_fallback}")
    off_owner, off_fallback = prox_traces["off"]
    if (off_owner["owner"], off_owner["defer"], off_owner["ownerMap"],
            off_owner["exactOwner"]) != (0, 0, 1, 1):
        raise RuntimeError(f"prox_off: owner state changed: {off_owner}")
    if (off_fallback["enabled"], off_fallback["map"], off_fallback["f0"],
            off_fallback["coverage"], off_fallback["mask"],
            off_fallback["defer"], off_fallback["planar"]) \
            != (1, 1, 1, 1, 0x1, 0, 1):
        raise RuntimeError(
            f"prox_off: fallback state changed: {off_fallback}")
    zero_owner, zero_fallback = prox_traces["zero"]
    if (zero_owner["gate"], zero_owner["capture0"], zero_owner["owner"],
            zero_owner["defer"], zero_owner["ownerMap"],
            zero_owner["exactOwner"]) != (0, 1, 0, 0, 0, 0):
        raise RuntimeError(f"prox_zero: owner state changed: {zero_owner}")
    if (zero_fallback["enabled"], zero_fallback["map"],
            zero_fallback["f0"], zero_fallback["coverage"],
            zero_fallback["mask"], zero_fallback["defer"],
            zero_fallback["planar"]) != (0, 0, 1, 0, 0x1, 0, 1):
        raise RuntimeError(
            f"prox_zero: fallback state changed: {zero_fallback}")

    #ai: GX-I364 — explicit curved owners carry alpha 0.5; ordinary defer
    #    must use flat owner alpha 1.0, not suppress curved SSR.
    curved_doc = curved_owner_fixture()
    curved_owner_paths = {
        "on": run / "curved_on_owner.bin",
        "off": run / "curved_off_owner.bin",
    }
    curved_env = {
        "GX_T_PLANAR_OWNER_GATE": "1",
        "GX_T_PLANAR_SSR_FALLBACK": "0",
        "GX_T_PLANAR_SSR_FALLBACK_TRACE": "1",
    }
    curved_on_hdr, curved_on_map = capture(
        run, "curved_on", False,
        extra_env={**curved_env,
                   "GX_T_PLANAR_OWNER_DUMP": str(curved_owner_paths["on"])},
        hdr=True, with_map=True, document=curved_doc, frames=FRAME)
    curved_off_hdr, curved_off_map = capture(
        run, "curved_off", False,
        extra_env={**curved_env, "GX_T_DEFER": "0",
                   "GX_T_PLANAR_OWNER_DUMP": str(curved_owner_paths["off"])},
        hdr=True, with_map=True, document=curved_doc, frames=FRAME)
    curved_rgba = read_owner(curved_owner_paths["on"])
    curved_off_rgba = read_owner(curved_owner_paths["off"])
    if not np.array_equal(curved_rgba, curved_off_rgba):
        raise RuntimeError("curved owner map changed with defer")
    curved_mask = curved_owner_mask(curved_rgba)
    curved_pixels = int(curved_mask.sum())
    if curved_pixels < MIN_CURVED_OWNER_PIXELS:
        raise RuntimeError(
            f"curved owner mask too small ({curved_pixels})")
    curved_on_log = (run / "curved_on.log").read_text()
    curved_on_fallback = fallback_trace(curved_on_log, "curved_on")
    curved_off_log = (run / "curved_off.log").read_text()
    curved_off_fallback = fallback_trace(curved_off_log, "curved_off")
    if (curved_on_fallback["mask"] & 0x2) == 0 \
            or (curved_off_fallback["mask"] & 0x2) == 0:
        raise RuntimeError(
            "curved owner plane capture bit missing: "
            f"{curved_on_fallback} / {curved_off_fallback}")
    curved_alpha = curved_on_map[..., 3][curved_mask]
    curved_ssr_pixels = int((curved_alpha > 0.01).sum())
    curved_ssr_mean = float(curved_alpha.mean())
    if curved_ssr_pixels < MIN_CURVED_SSR_PIXELS \
            or curved_ssr_mean < MIN_CURVED_SSR_MEAN:
        raise RuntimeError(
            "curved owner lost authored SSR "
            f"(pixels={curved_ssr_pixels} mean={curved_ssr_mean:.4f})")
    require_exact_payload("curved owner SSR map",
        curved_on_map[curved_mask], curved_off_map[curved_mask])
    require_exact_payload("curved owner HDR",
        curved_on_hdr[curved_mask], curved_off_hdr[curved_mask])
    curved_on_trace = owner_trace(curved_on_log, "curved_on")
    if (curved_on_trace["gate"], curved_on_trace["capture0"],
            curved_on_trace["owner"], curved_on_trace["defer"],
            curved_on_trace["ownerMap"], curved_on_trace["exactOwner"]) \
            != (1, 1, 1, 1, 1, 1):
        raise RuntimeError(
            f"curved_on: owner trace changed: {curved_on_trace}")
    curved_off_trace = owner_trace(curved_off_log, "curved_off")
    if (curved_off_trace["gate"], curved_off_trace["capture0"],
            curved_off_trace["owner"], curved_off_trace["defer"],
            curved_off_trace["ownerMap"], curved_off_trace["exactOwner"]) \
            != (1, 1, 0, 0, 1, 1):
        raise RuntimeError(
            f"curved_off: owner trace changed: {curved_off_trace}")

    #ai: GX-I364 — a curved planar opt-out must not reopen ordinary SSR
    #    through the terminal-fallback marker; default admission stays flat.
    curved_opt_doc = curved_owner_fixture(False)
    curved_opt_env = {
        "GX_T_PLANAR_OWNER_GATE": "1",
        "GX_T_PLANAR_SSR_FALLBACK": "1",
        "GX_T_REFLECTION_F0": "1",
        "GX_T_PLANAR_SSR_FALLBACK_TRACE": "1",
    }
    curved_opt_owner_paths = {
        "on": run / "curved_optout_on_owner.bin",
        "off": run / "curved_optout_off_owner.bin",
    }
    curved_opt_on_hdr, curved_opt_on_map = capture(
        run, "curved_optout_on", False,
        extra_env={**curved_opt_env,
                   "GX_T_PLANAR_OWNER_DUMP": str(curved_opt_owner_paths["on"])},
        hdr=True, with_map=True, document=curved_opt_doc, frames=FRAME)
    curved_opt_off_hdr, curved_opt_off_map = capture(
        run, "curved_optout_off", False,
        extra_env={**curved_opt_env, "GX_T_PLANAR_SSR_FALLBACK": "0",
                   "GX_T_PLANAR_OWNER_DUMP": str(curved_opt_owner_paths["off"])},
        hdr=True, with_map=True, document=curved_opt_doc, frames=FRAME)
    curved_opt_rgba = read_owner(curved_opt_owner_paths["on"])
    curved_opt_off_rgba = read_owner(curved_opt_owner_paths["off"])
    if not np.array_equal(curved_opt_rgba, curved_opt_off_rgba):
        raise RuntimeError("curved opt-out owner map changed with fallback")
    if not np.array_equal(curved_opt_rgba, curved_rgba):
        raise RuntimeError("curved opt-out owner map changed with receiveSSR")
    curved_opt_mask = curved_owner_mask(curved_opt_rgba)
    curved_opt_pixels = int(curved_opt_mask.sum())
    if curved_opt_pixels < MIN_CURVED_OWNER_PIXELS:
        raise RuntimeError(
            f"curved opt-out owner mask too small ({curved_opt_pixels})")
    curved_opt_alpha = curved_opt_on_map[..., 3][curved_opt_mask]
    curved_opt_leaks = int((np.abs(curved_opt_alpha) > EXACT_EPSILON).sum())
    if curved_opt_leaks != 0:
        raise RuntimeError(
            "curved planar opt-out leaked SSR through terminal fallback "
            f"({curved_opt_leaks} pixels, "
            f"max={float(np.abs(curved_opt_alpha).max()):.6f})")
    require_exact_payload("curved opt-out HDR",
        curved_opt_on_hdr[curved_opt_mask],
        curved_opt_off_hdr[curved_opt_mask])
    curved_opt_log = (run / "curved_optout_on.log").read_text()
    curved_opt_fallback = fallback_trace(curved_opt_log, "curved_optout_on")
    if (curved_opt_fallback["enabled"], curved_opt_fallback["map"],
            curved_opt_fallback["f0"], curved_opt_fallback["coverage"],
            curved_opt_fallback["defer"]) != (1, 1, 1, 1, 1) \
            or (curved_opt_fallback["mask"] & 0x2) == 0:
        raise RuntimeError(
            f"curved opt-out fallback admission changed: "
            f"{curved_opt_fallback}")
    curved_opt_trace = owner_trace(curved_opt_log, "curved_optout_on")
    if (curved_opt_trace["owner"], curved_opt_trace["defer"],
            curved_opt_trace["ownerMap"], curved_opt_trace["exactOwner"]) \
            != (1, 1, 1, 1):
        raise RuntimeError(
            f"curved opt-out owner trace changed: {curved_opt_trace}")

    #ai: GX-I364 — authored curved SSR needs the explicit curved-origin
    #    opt-in; fallback enabled alone must not commit a curved route.
    curved_auth_owner_path = run / "curved_authored_owner.bin"
    curved_auth_route_map = capture(
        run, "curved_authored_fallback_route", False,
        extra_env={
            "GX_T_PLANAR_OWNER_GATE": "1",
            "GX_T_PLANAR_SSR_FALLBACK": "1",
            "GX_T_REFLECTION_F0": "1",
            "GX_T_SSRDEBUG": "35",
            "GX_T_PLANAR_SSR_FALLBACK_TRACE": "1",
            "GX_T_PLANAR_OWNER_DUMP": str(curved_auth_owner_path),
        },
        document=curved_doc, frames=FRAME)
    if not np.array_equal(read_owner(curved_auth_owner_path), curved_rgba):
        raise RuntimeError("curved authored fallback owner map changed")
    curved_auth_flag = curved_auth_route_map[..., 2]
    if not np.all((np.abs(curved_auth_flag) <= EXACT_EPSILON)
            | (np.abs(curved_auth_flag - 1.0) <= EXACT_EPSILON)):
        raise RuntimeError("curved authored fallback route flag malformed")
    curved_auth_commits = int(
        (curved_auth_flag[curved_mask] > 0.5).sum())
    if curved_auth_commits != 0:
        raise RuntimeError(
            "authored curved SSR entered terminal fallback without opt-in "
            f"({curved_auth_commits} commits)")
    curved_auth_log = (run / "curved_authored_fallback_route.log").read_text()
    curved_auth_trace = fallback_trace(
        curved_auth_log, "curved_authored_fallback_route")
    if (curved_auth_trace["enabled"], curved_auth_trace["map"],
            curved_auth_trace["f0"], curved_auth_trace["coverage"],
            curved_auth_trace["defer"]) != (1, 1, 1, 1, 1) \
            or (curved_auth_trace["mask"] & 0x2) == 0:
        raise RuntimeError(
            f"authored curved fallback admission changed: "
            f"{curved_auth_trace}")

    #ai: GX-I364 — explicit curved-origin fallback admits marker 3.0 owners
    #    only when enabled; uncommitted marker pixels stay suppressed.
    curved_fallback_env = {
        **curved_opt_env,
        "GX_T_CURVED_OWNER_FALLBACK": "1",
    }
    curved_route_owner_path = run / "curved_fallback_route_owner.bin"
    curved_ssr_owner_path = run / "curved_fallback_ssr_owner.bin"
    curved_route_map = capture(
        run, "curved_fallback_route", False,
        extra_env={**curved_fallback_env, "GX_T_SSRDEBUG": "35",
                   "GX_T_PLANAR_OWNER_DUMP": str(curved_route_owner_path)},
        document=curved_opt_doc, frames=FRAME)
    curved_fallback_ssr = capture(
        run, "curved_fallback_ssr", False,
        extra_env={**curved_fallback_env,
                   "GX_T_PLANAR_OWNER_DUMP": str(curved_ssr_owner_path)},
        document=curved_opt_doc, frames=FRAME)
    if not np.array_equal(read_owner(curved_route_owner_path), curved_rgba) \
            or not np.array_equal(read_owner(curved_ssr_owner_path), curved_rgba):
        raise RuntimeError("curved fallback owner map changed")
    curved_route_flag = curved_route_map[..., 2]
    if not np.all((np.abs(curved_route_flag) <= EXACT_EPSILON)
            | (np.abs(curved_route_flag - 1.0) <= EXACT_EPSILON)):
        raise RuntimeError("curved fallback route flag malformed")
    curved_committed = curved_opt_mask & (curved_route_flag > 0.5)
    curved_uncommitted = curved_opt_mask & ~(curved_route_flag > 0.5)
    curved_commit_pixels = int(curved_committed.sum())
    curved_uncommit_pixels = int(curved_uncommitted.sum())
    if curved_commit_pixels < MIN_CURVED_COMMIT_PIXELS \
            or curved_uncommit_pixels < MIN_CURVED_OWNER_PIXELS:
        raise RuntimeError(
            "curved fallback split too small "
            f"(committed={curved_commit_pixels} "
            f"uncommitted={curved_uncommit_pixels})")
    curved_ssr_alpha = curved_fallback_ssr[..., 3]
    curved_uncommit_leaks = int(
        (np.abs(curved_ssr_alpha[curved_uncommitted]) > EXACT_EPSILON).sum())
    if curved_uncommit_leaks != 0:
        raise RuntimeError(
            "uncommitted curved marker pixel leaked SSR "
            f"({curved_uncommit_leaks})")
    curved_commit_ssr = int(
        (curved_ssr_alpha[curved_committed] > 0.01).sum())
    if curved_commit_ssr < MIN_CURVED_COMMIT_PIXELS:
        raise RuntimeError(
            f"curved fallback commit output too weak ({curved_commit_ssr})")
    curved_fallback_log = (run / "curved_fallback_ssr.log").read_text()
    curved_fallback_trace = fallback_trace(
        curved_fallback_log, "curved_fallback_ssr")
    if (curved_fallback_trace["enabled"], curved_fallback_trace["map"],
            curved_fallback_trace["f0"], curved_fallback_trace["coverage"],
            curved_fallback_trace["defer"]) != (1, 1, 1, 1, 1) \
            or (curved_fallback_trace["mask"] & 0x2) == 0:
        raise RuntimeError(
            f"curved fallback trace changed: {curved_fallback_trace}")

    print("REFLECTION_SSR_DEFER_CHECK: PASS "
          f"wall_off={wall_alpha(off):.4f} wall_on={wall_alpha(on):.4f} "
          f"wall_fail={wall_alpha(fail):.4f} wall_warm={wall_alpha(warm):.4f} "
          f"sphere={sphere_alpha(off):.4f}/{sphere_alpha(fail):.4f} "
          f"hdr={off_delta:.4f}/{fail_delta:.4f} "
          f"sphere_hdr={sphere_delta:.4f} owner=1/1 "
          f"prox={prox_pixels}/{prox_mean:.4f} "
          f"curved={curved_pixels}/{curved_ssr_pixels}/{curved_ssr_mean:.4f} "
          f"curved_optout={curved_opt_leaks}/{curved_opt_pixels} "
          f"curved_fallback={curved_commit_pixels}/{curved_uncommit_pixels} "
          f"curved_auth_commits={curved_auth_commits}")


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
