#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu
# This file is part of gX. See LICENSE.

#ai: GX-I130 SSR audit admission. Native Hi-Z reduction is checked against an
#   independent CPU min oracle at even and odd sizes; the fixed-camera route
#   pass classifies geometry/sky/environment pixels and proves the SSR image
#   changes when the route is enabled.

import copy
import json
import os
import re
import struct
import sys
from pathlib import Path

import numpy as np

import audit_common as audit


ROOT = audit.ROOT
PRESET = ROOT / "resources" / "tools" / "gfx_reflection_lab.json"
GL_ERROR = re.compile(
    r"GL_DEBUG \[HIGH\].*GL_INVALID_OPERATION|"
    r"\bGL_INVALID_OPERATION\b")
ROUTE_DEBUG_MODES = {
    "routes": 14,
    "bounce": 10,
    "early": 15,
}
#ai: GX-I364 — isolated curved-receiver admission witnesses. Authored teapot
#   self-reflections stay; projected silhouette/phantom hits must validate at
#   level zero with local world-gap and valid final depth across pose/camera
#   controls; a convex sphere is the no-self-hit negative.
SELF_HIT_VARIANTS = {
    "base": {
        "min_hits": 350,
        "max_hits": 620,
        "positive_rois": [
            {"name": "lid", "rows": [225, 280], "cols": [350, 450],
             "min_hits": 150},
            {"name": "spout", "rows": [305, 330], "cols": [445, 465],
             "min_hits": 85},
        ],
    },
    "rot35": {"min_hits": 350, "max_hits": 610, "rotation": [0.0, 35.0, 0.0]},
    "back35": {"min_hits": 260, "max_hits": 470, "rotation": [0.0, -35.0, 0.0]},
    "camleft": {
        "min_hits": 400,
        "max_hits": 690,
        "camera": {
            "position": [4.6, 4.4, 9.2],
            "target": [-1.45, 0.95, 0.25],
            "up": [0.0, 1.0, 0.0],
            "fovy": 45.0,
            "projection": 0,
        },
        "negative_rois": [
            {"name": "sky_bracket", "rows": [325, 334], "cols": [565, 576],
             "max_hits": 18},
        ],
    },
    "closecam": {
        "min_hits": 500,
        "max_hits": 2300,
        "camera": {
            "position": [0.1, 2.2, 2.4],
            "target": [-1.45, 1.2, 0.25],
            "up": [0.0, 1.0, 0.0],
            "fovy": 45.0,
            "projection": 0,
        },
    },
}
SELF_HIT_MAX_RATIO = 1.001
SELF_HIT_MIN_SIGNED = -0.02
SELF_HIT_MAX_SIGNED = 0.06
SELF_HIT_MAX_VIEWZ = 0.5
SELF_HIT_MIN_SKY = 1000.0
#ai: GX-I364 — debug40 bounce/cumulative budget witness records.
BOUNCE_LIMIT = 3
BOUNCE_DEBUG = 40
BOUNCE_MIN_ACTIVE = 1000
#ai: GX-I364 — primary strict admission leaves 5 secondary self-depth A/B
#   beauty pixels (mean 5.66e-5, fraction 4.77e-6); keep a nonzero witness.
MIN_SELF_BEAUTY_MEAN = 2e-5
MIN_SELF_BEAUTY_CHANGED = 2e-6


def read_rt(path):
    data = path.read_bytes()
    if len(data) < 20 or data[:8] != b"GXRTF32\0":
        raise RuntimeError(f"bad RT dump header: {path}")
    width, height, channels = struct.unpack_from("<III", data, 8)
    values = np.frombuffer(data, dtype="<f4", offset=20)
    if width == 0 or height == 0 or channels != 4:
        raise RuntimeError(f"bad RT dump extent/channels: {path}")
    if values.size != width * height * channels:
        raise RuntimeError(f"bad RT dump payload: {path}")
    return values.reshape(height, width, channels).copy()[::-1]


def parse_hiz(path):
    data = path.read_bytes()
    if data[:8] != b"HIZD0001":
        raise RuntimeError(f"bad Hi-Z dump magic: {data[:8]!r}")
    offset = 8
    width, height, levels = struct.unpack_from("<III", data, offset)
    offset += 12
    images = []
    for level in range(levels):
        level_width, level_height = struct.unpack_from("<II", data, offset)
        offset += 8
        count = level_width * level_height
        image = np.frombuffer(data, dtype="<f4", count=count,
                              offset=offset).reshape(level_height,
                                                     level_width).copy()
        offset += count * 4
        images.append(image)
    if offset != len(data):
        raise RuntimeError("Hi-Z dump has trailing bytes")
    if not images or images[0].shape != (height, width):
        raise RuntimeError("Hi-Z level 0 does not match the header")
    return images


def reduce_level(source, width, height):
    src_height, src_width = source.shape
    out = np.empty((height, width), dtype=np.float32)
    for y in range(height):
        for x in range(width):
            base_x = 2 * x
            base_y = 2 * y
            limit_x = 3 if base_x + 2 == src_width - 1 else 2
            limit_y = 3 if base_y + 2 == src_height - 1 else 2
            values = []
            for dy in range(limit_y):
                for dx in range(limit_x):
                    px = min(base_x + dx, src_width - 1)
                    py = min(base_y + dy, src_height - 1)
                    values.append(source[py, px])
            out[y, x] = min(values)
    return out


def hiz_case(run, width, height, scratch=None, feedback=False,
             validate=True):
    #ai: GX-I130 — scratch=None runs the production default without the A/B
    #    hook; True/False keep explicit corrected/legacy control arms.
    suffix = ("default" if scratch is None
              else "scratch" if scratch else "isolate")
    suffix += "_feedback" if feedback else ""
    dump = run / f"hiz_{width}x{height}_{suffix}.bin"
    env = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_SSR": "1",
        "GX_T_TAA": "0",
        "GX_T_FXAA": "0",
        "GX_T_SSAO": "0",
        "GX_T_BLOOM": "0",
        "GX_T_REFL": "0",
        "GX_T_SSRAUX": "0",
        "GX_T_SSRDEBUG": "0",
        "GX_T_SSRENV": "0",
        "GX_T_SSR_ENV_TRACE": "1",
        "GX_HIZ_ISOLATE_TRACE": "1",
        "GX_T_BLEND_INHERIT": "1",
        "GX_T_BLEND_TRACE": "1",
        "GX_HIZ_DUMP": str(dump),
        **({} if scratch is None
           else {"GX_SSR_HIZ_SCRATCH": "1" if scratch else "0"}),
        **({"GX_SSR_HIZ_LEGACY_FEEDBACK": "1"} if feedback else {}),
    }, clean=True)
    result = audit.run_scene("--gfx", env, width=width, height=height,
                             frames=8, fps=None, timeout=180, check=True)
    log = audit.strip_ansi(result.stdout or "")
    if GL_ERROR.search(log):
        raise RuntimeError(f"Hi-Z {width}x{height}: GL invalid operation")
    if ("SSR_ENV_BIND: " not in log
            or "hasEnv=0 dummy=1" not in log):
        raise RuntimeError(
            f"Hi-Z {width}x{height}: no-env dummy cube bind missing")
    trace = [line for line in log.splitlines()
             if "BLEND_TRACE: label=ssr " in line]
    if not trace:
        raise RuntimeError(f"Hi-Z {width}x{height}: no SSR blend restore trace")
    fields = {}
    for token in trace[-1].split("BLEND_TRACE:", 1)[1].split():
        if "=" in token:
            key, value = token.split("=", 1)
            fields[key] = value
    expected = {"label": "ssr", "enabled": "1", "src": "770", "dst": "1",
                "srcA": "771", "dstA": "0", "eq": "32778", "eqA": "32779"}
    if fields != expected:
        raise RuntimeError(
            f"Hi-Z {width}x{height}: SSR blend restore diverged "
            f"{fields} expected {expected}")
    if not dump.is_file():
        raise RuntimeError(f"Hi-Z {width}x{height}: dump missing")
    images = parse_hiz(dump)
    if len(images) < 2:
        raise RuntimeError("Hi-Z dump has no reduced levels")
    if not np.isfinite(images[0]).all():
        raise RuntimeError("Hi-Z level 0 is not finite")
    if float(images[0].min()) < -1e-6 or float(images[0].max()) > 1.0001:
        raise RuntimeError("Hi-Z level 0 is outside the depth range")
    if validate:
        for level in range(1, len(images)):
            expected = reduce_level(images[level - 1],
                                    images[level].shape[1],
                                    images[level].shape[0])
            difference = np.abs(expected - images[level])
            if difference.max() > 1e-6:
                raise RuntimeError(
                    f"Hi-Z {width}x{height} level {level}: "
                    f"max error {difference.max():.9g}")
            if abs(float(images[level].min()) - float(images[level - 1].min())) > 1e-6:
                raise RuntimeError(
                    f"Hi-Z {width}x{height} level {level}: min changed "
                    f"{images[level - 1].min():.9g} -> {images[level].min():.9g}")
    return images, log


def route_document():
    document = json.loads(PRESET.read_text())
    document["state"].update({
        "ENABLE_SSR": True,
        "ENABLE_SSR_AUXVIEW": False,
        "ENABLE_PLANAR_REFLECTIONS": False,
        "ENABLE_REFLECTIONS": False,
        "ENABLE_TAA": False,
        "ENABLE_FXAA": False,
        "ENABLE_BLOOM": False,
        "ENABLE_SSAO": False,
        "ENABLE_MOTION_BLUR": False,
    })
    for model in document.get("models", []):
        params = model.get("params", {})
        params["planarReflection"] = False
        params["enableReflections"] = False
        params["receiveSSR"] = float(params.get("metalness", 0.0)) > 0.5
    return document


#ai: GX-I364 — bounce bounds/cumulative budget fixture and showcase-hook arm.
def bounce_document(overrides):
    document = route_document()
    document.setdefault("ssr", {}).update(overrides)
    return document


def route_capture(run, tag, document, debug=None, ssr=True, bounces=None,
                  self_follow=None, legacy_secondary=False):
    directory = run / tag
    directory.mkdir()
    preset = run / f"{tag}.json"
    preset.write_text(json.dumps(document))
    env = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_SSR": "1" if ssr else "0",
        "GX_T_TAA": "0",
        "GX_T_FXAA": "0",
        "GX_T_SSAO": "0",
        "GX_T_BLOOM": "0",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_EDITOR_DEFAULT_SCENE": "0",
        "GX_GFX_PANEL_SCENE": "0",
        "GX_GFX_PANEL_INSPECTOR": "0",
        "GX_GFX_PANEL_LABS": "0",
        "GX_GFX_PANEL_ASSET": "0",
        "GX_GFX_PANEL_FOOTER": "0",
        **({"GX_T_SSRDEBUG": str(debug)} if debug is not None else {}),
    }, clean=True)
    if bounces is not None:
        env["GX_SSR_BOUNCES"] = str(bounces)
    if self_follow is not None:
        env["GX_SSR_SELF_FOLLOW"] = "1" if self_follow else "0"
    if legacy_secondary:
        #ai: GX-I209 P1-5 — the GX-I132 self-depth fixture was built for the
        #    legacy eye-ray bounce; pin it explicitly so the default incoming
        #    ray is witnessed by reflection-secondary-march-check instead.
        env["GX_T_SSR_SECONDARY_LEGACY"] = "1"
    if debug is not None:
        env["GX_RT_VIEW"] = "ssr"
        env["GX_RT_DUMP_DIR"] = str(directory)
        env["GX_RT_DUMP_FRAME"] = "30"
        env["GX_RT_DUMP_COUNT"] = "1"
    result = audit.run_scene("--gfx", env, width=1024, height=768,
                             frames=31, shot_frame=30,
                             screenshot_dir=directory, timeout=180,
                             check=True, extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    if GL_ERROR.search(log):
        raise RuntimeError(f"{tag}: GL invalid operation")
    if debug is not None:
        dump = directory / "ssr_000030.gxrt"
        if not dump.is_file():
            raise RuntimeError(f"{tag}: raw SSR dump missing")
        return read_rt(dump)
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: no screenshot")
    return audit.load_rgb(shot)


def showcase_capture(run, tag, bounces=None, max_distance=None):
    directory = run / tag
    directory.mkdir()
    environment = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_SSR": "1",
        "GX_T_TAA": "0",
        "GX_T_FXAA": "0",
        "GX_T_SSAO": "0",
        "GX_T_BLOOM": "0",
        "GX_T_SSRDEBUG": str(BOUNCE_DEBUG),
        "GX_RT_VIEW": "ssr",
        "GX_RT_DUMP_DIR": str(directory),
        "GX_RT_DUMP_FRAME": "30",
        "GX_RT_DUMP_COUNT": "1",
    }
    if bounces is not None:
        environment["GX_T_BOUNCES"] = str(bounces)
    if max_distance is not None:
        environment["GX_T_MAXDIST"] = str(max_distance)
    result = audit.run_scene(
        "--showcase-minimal", audit.scene_env(environment, clean=True),
        width=1024, height=768, frames=31, shot_frame=30,
        screenshot_dir=directory, timeout=180, check=True)
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    if GL_ERROR.search(log):
        raise RuntimeError(f"{tag}: GL invalid operation")
    dump = directory / "ssr_000030.gxrt"
    if not dump.is_file():
        raise RuntimeError(f"{tag}: SSR dump missing")
    return read_rt(dump)


def bounce_metrics(image, label):
    require_finite_map(label, image)
    active = image[..., 3] > 0.5
    count = int(active.sum())
    if count < BOUNCE_MIN_ACTIVE:
        raise RuntimeError(
            f"{label}: too few active debug40 pixels ({count})")
    values = image[active]
    ratio = values[:, 0]
    final = np.rint(values[:, 1] * float(BOUNCE_LIMIT)).astype(int)
    limit = np.rint(values[:, 2] * float(BOUNCE_LIMIT)).astype(int)
    if np.any(ratio < -1.0e-4) or np.any(ratio > 1.0001):
        raise RuntimeError(
            f"{label}: cumulative travel ratio out of bounds "
            f"({float(ratio.min()):.6f}..{float(ratio.max()):.6f})")
    if np.any(limit < 0) or np.any(limit > BOUNCE_LIMIT):
        raise RuntimeError(f"{label}: decoded bounce limit out of range")
    if np.any(final < 0) or np.any(final > limit):
        raise RuntimeError(f"{label}: final bounce exceeds limit")
    return {"active": count, "ratio": ratio, "final": final, "limit": limit}


def require_bounce_limit(metrics, expected, label):
    unique = sorted(set(int(value) for value in np.unique(metrics["limit"])))
    if unique != [expected]:
        raise RuntimeError(
            f"{label}: bounce limit {unique}, expected [{expected}]")


def bounce_hit_metrics(image, label):
    require_finite_map(label, image)
    active = image[..., 3] > 0.5
    count = int(active.sum())
    if count < BOUNCE_MIN_ACTIVE:
        raise RuntimeError(
            f"{label}: too few active debug41 pixels ({count})")
    values = image[active]
    hits = np.rint(values[:, 0]).astype(int)
    final = np.rint(values[:, 1]).astype(int)
    ratio = values[:, 2]
    if np.any(ratio < -1.0e-4) or np.any(ratio > 1.0001):
        raise RuntimeError(
            f"{label}: cumulative travel ratio out of bounds "
            f"({float(ratio.min()):.6f}..{float(ratio.max()):.6f})")
    if np.any(hits < 0) or np.any(hits > BOUNCE_LIMIT + 1):
        raise RuntimeError(f"{label}: decoded geometry hit count out of range")
    if np.any(final < 0) or np.any(final > BOUNCE_LIMIT):
        raise RuntimeError(f"{label}: decoded final bounce out of range")
    if np.any(hits > final + 1):
        raise RuntimeError(f"{label}: geometry hits exceed bounces")
    return {"active": count, "hits": hits, "final": final, "ratio": ratio}


def preset_roundtrip(run, tag, overrides):
    source = run / f"{tag}_in.json"
    target = run / f"{tag}_out.json"
    document = bounce_document(overrides if overrides is not None else {})
    if overrides is None:
        for key in ("maxBounces", "bounceAtten", "maxDistance"):
            document.get("ssr", {}).pop(key, None)
    source.write_text(json.dumps(document))
    environment = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_PRESET_LOAD": str(source),
        "GX_GFX_PRESET_SAVE": str(target),
        "GX_GFX_PRESET_SAVE_FRAME": "5",
    }
    result = audit.run_scene(
        "--gfx", audit.scene_env(environment, clean=True),
        width=640, height=480, fps=None, frames=8, timeout=180,
        check=True, extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (run / f"{tag}.log").write_text(log)
    if GL_ERROR.search(log):
        raise RuntimeError(f"{tag}: GL invalid operation")
    if "Loading preset (new schema)" not in log:
        raise RuntimeError(f"{tag}: preset did not load")
    if "GFX_PRESET: Preset saved" not in log:
        raise RuntimeError(f"{tag}: preset did not save")
    if not target.is_file():
        raise RuntimeError(f"{tag}: saved preset missing")
    return json.loads(target.read_text())


#ai: GX-I364 — primary hit-admission witness fixtures and map checks.
def self_hit_document(source, spec):
    document = copy.deepcopy(source)
    teapot = copy.deepcopy(source["models"][0])
    document["models"] = [teapot]
    document["state"].update({
        "ENABLE_SSR": True,
        "ENABLE_SSR_AUXVIEW": False,
        "ENABLE_PLANAR_REFLECTIONS": False,
        "ENABLE_REFLECTIONS": False,
        "ENABLE_TAA": False,
        "ENABLE_FXAA": False,
        "ENABLE_BLOOM": False,
        "ENABLE_SSAO": False,
        "ENABLE_FOG": False,
        "ENABLE_GODRAYS": False,
        "ENABLE_VOLUME_FOG": False,
        "ENABLE_SKYBOX": False,
        "ENABLE_PROCEDURAL_SKY": False,
    })
    params = teapot["params"]
    params.update({
        "planarReflection": False,
        "receiveSSR": True,
        "enableReflections": False,
    })
    document.setdefault("ssr", {})["maxBounces"] = 0
    if "rotation" in spec:
        params["rotation"] = list(spec["rotation"])
    if "camera" in spec:
        camera = copy.deepcopy(spec["camera"])
        document["camera"] = camera
        if document.get("cameras"):
            document["cameras"][0]["view"] = copy.deepcopy(camera)
    return document


def convex_self_hit_document(source):
    document = self_hit_document(source, SELF_HIT_VARIANTS["base"])
    sphere = copy.deepcopy(source["models"][1])
    sphere["params"].update({
        "planarReflection": False,
        "receiveSSR": True,
        "enableReflections": False,
    })
    document["models"] = [sphere]
    return document


def geometry_mask(image):
    red, green, blue = image[:, :, 0], image[:, :, 1], image[:, :, 2]
    return (red > 0.5) & (green < 0.1) & (blue < 0.1)


def sky_mask(image):
    red, green, blue = image[:, :, 0], image[:, :, 1], image[:, :, 2]
    return (green > 0.5) & (red < 0.1) & (blue < 0.1)


def require_finite_map(label, image):
    if image.ndim != 3 or image.shape[2] != 4:
        raise RuntimeError(f"{label}: expected an RGBA float map")
    if not np.isfinite(image).all():
        raise RuntimeError(f"{label}: non-finite SSR map")


def validate_self_hit_maps(label, debug14, debug39, debug36, spec):
    for name, image in (("debug14", debug14), ("debug39", debug39),
                        ("debug36", debug36)):
        require_finite_map(f"{label} {name}", image)
        if image.shape != debug14.shape:
            raise RuntimeError(f"{label}: map shape mismatch at {name}")
    geometry = geometry_mask(debug14)
    sky = sky_mask(debug14)
    hits = int(geometry.sum())
    sky_pixels = int(sky.sum())
    if sky_pixels < SELF_HIT_MIN_SKY:
        raise RuntimeError(
            f"{label}: SSR did not run over the sky ({sky_pixels})")
    if not spec["min_hits"] <= hits <= spec["max_hits"]:
        raise RuntimeError(
            f"{label}: geometry hits {hits} outside admission band "
            f"[{spec['min_hits']}, {spec['max_hits']}]")
    positive = {}
    for roi in spec.get("positive_rois", []):
        rows, cols = roi["rows"], roi["cols"]
        count = int(geometry[rows[0]:rows[1], cols[0]:cols[1]].sum())
        positive[roi["name"]] = count
        if count < roi["min_hits"]:
            raise RuntimeError(
                f"{label}: positive self-reflection ROI {roi['name']} "
                f"{count} below {roi['min_hits']}")
    negative = {}
    for roi in spec.get("negative_rois", []):
        rows, cols = roi["rows"], roi["cols"]
        count = int(geometry[rows[0]:rows[1], cols[0]:cols[1]].sum())
        negative[roi["name"]] = count
        if count > roi["max_hits"]:
            raise RuntimeError(
                f"{label}: negative sky-bracket ROI {roi['name']} "
                f"{count} above {roi['max_hits']}")
    records = debug39[geometry]
    final_hits = debug36[geometry]
    record_ok = int((records[:, 3] <= 0.5).sum())
    final_ratio = records[:, 0]
    candidate_ratio = records[:, 1]
    signed = records[:, 2]
    final_bad = int(((final_ratio < 0.0)
                     | (final_ratio > SELF_HIT_MAX_RATIO)).sum())
    candidate_bad = int(((candidate_ratio < 0.0)
                         | (candidate_ratio > SELF_HIT_MAX_RATIO)).sum())
    signed_bad = int(((signed < SELF_HIT_MIN_SIGNED)
                      | (signed > SELF_HIT_MAX_SIGNED)).sum())
    viewz = final_hits[:, 2]
    nonpositive = int((viewz <= 0.0).sum())
    far = int((viewz > SELF_HIT_MAX_VIEWZ).sum())
    bad_state = int((np.abs(final_hits[:, 3] - 1.0) > 0.01).sum())
    uv = final_hits[:, :2]
    bad_uv = int(((uv < -0.001) | (uv > 1.001)).any(axis=1).sum())
    if record_ok:
        raise RuntimeError(
            f"{label}: {record_ok} geometry hits lack final verification "
            "record")
    if final_bad:
        raise RuntimeError(
            f"{label}: {final_bad} final sampled ray-gap ratios exceed "
            f"the local footprint bound (max {float(final_ratio.max()):.4f})")
    if candidate_bad:
        raise RuntimeError(
            f"{label}: {candidate_bad} candidate ray-gap ratios exceed "
            f"the local footprint bound (max {float(candidate_ratio.max()):.4f})")
    if signed_bad:
        raise RuntimeError(
            f"{label}: {signed_bad} signed candidate residuals outside "
            f"[{SELF_HIT_MIN_SIGNED}, {SELF_HIT_MAX_SIGNED}]")
    if nonpositive:
        raise RuntimeError(
            f"{label}: {nonpositive} geometry hits sample non-positive "
            "final view depth")
    if far:
        raise RuntimeError(
            f"{label}: {far} geometry hits sample far/sky depth")
    if bad_state:
        raise RuntimeError(
            f"{label}: {bad_state} debug36 records are not geometry state")
    if bad_uv:
        raise RuntimeError(f"{label}: {bad_uv} hit UVs are out of range")
    return {
        "hits": hits,
        "sky": sky_pixels,
        "max_final_ratio": float(final_ratio.max()),
        "max_candidate_ratio": float(candidate_ratio.max()),
        "max_signed": float(signed.max()),
        "min_signed": float(signed.min()),
        "positive_rois": positive,
        "negative_rois": negative,
        "mask": geometry,
    }


def validate_convex_self_hit(label, debug14):
    require_finite_map(f"{label} debug14", debug14)
    geometry = int(geometry_mask(debug14).sum())
    sky_pixels = int(sky_mask(debug14).sum())
    if geometry:
        raise RuntimeError(
            f"{label}: convex control accepted {geometry} geometry hits")
    if sky_pixels < SELF_HIT_MIN_SKY:
        raise RuntimeError(
            f"{label}: SSR did not run over the sky ({sky_pixels})")
    return {"hits": 0, "sky": sky_pixels}


def check_self_hit_admission(run):
    source = json.loads(PRESET.read_text(encoding="utf-8"))
    metrics = {}
    masks = {}
    for label, spec in SELF_HIT_VARIANTS.items():
        document = self_hit_document(source, spec)
        debug14 = route_capture(
            run, f"self_hit_{label}_debug14", document,
            debug=14, bounces=0)
        debug39 = route_capture(
            run, f"self_hit_{label}_debug39", document,
            debug=39, bounces=0)
        debug36 = route_capture(
            run, f"self_hit_{label}_debug36", document,
            debug=36, bounces=0)
        metrics[label] = validate_self_hit_maps(
            label, debug14, debug39, debug36, spec)
        masks[label] = metrics[label].pop("mask")
    signatures = {label: mask.tobytes() for label, mask in masks.items()}
    if len(set(signatures.values())) != len(signatures):
        raise RuntimeError(
            "self-hit pose/camera controls produced duplicate geometry masks")
    sphere = route_capture(
        run, "self_hit_convex_sphere_debug14",
        convex_self_hit_document(source), debug=14, bounces=0)
    metrics["convex_sphere"] = validate_convex_self_hit(
        "convex_sphere", sphere)
    return metrics


def route_fraction(image, predicate):
    return float(predicate(image).mean())


def check_routes(run):
    document = route_document()
    off_document = copy.deepcopy(document)
    off_document["state"]["ENABLE_SSR"] = False
    off = route_capture(run, "route_off", off_document, ssr=False)
    on = route_capture(run, "route_on", document)
    on_repeat = route_capture(run, "route_on_repeat", document)
    if not np.array_equal(on, on_repeat):
        raise RuntimeError("SSR route capture is not deterministic")
    difference = np.abs(on - off)
    if difference.mean() < 0.2 or (difference.max(axis=2) > 2).mean() < 0.01:
        raise RuntimeError("SSR route did not change the image")

    routes = route_capture(run, "route_debug14", document,
                           debug=ROUTE_DEBUG_MODES["routes"])
    r, g, b = routes[:, :, 0], routes[:, :, 1], routes[:, :, 2]
    geometry = float(((r > 0.5) & (g < 0.1) & (b < 0.1)).mean())
    sky = float(((g > 0.5) & (r < 0.1) & (b < 0.1)).mean())
    environment = float(((b > 0.5) & (r < 0.1) & (g < 0.1)).mean())
    if geometry <= 0.0:
        raise RuntimeError("SSR route: no geometry-hit pixels")
    if environment <= 0.0:
        raise RuntimeError("SSR route: no environment fallback pixels")

    bounce = route_capture(run, "route_debug10", document,
                           debug=ROUTE_DEBUG_MODES["bounce"])
    bounce0 = float(((bounce[:, :, 0] > 0.5)
                     & (bounce[:, :, 1] < 0.1)
                     & (bounce[:, :, 2] < 0.1)).mean())
    bounce1 = float(((bounce[:, :, 1] > 0.5)
                     & (bounce[:, :, 0] < 0.1)).mean())

    early = route_capture(run, "route_debug15", document,
                          debug=ROUTE_DEBUG_MODES["early"])
    early_white = float((early.min(axis=2) > 0.9).mean())
    secondary = route_capture(run, "route_self_secondary", document,
                              debug=33, bounces=3, self_follow=True,
                              legacy_secondary=True)
    secondary_repeat = route_capture(run, "route_self_secondary_repeat",
                                     document, debug=33, bounces=3,
                                     self_follow=True,
                                     legacy_secondary=True)
    if not np.array_equal(secondary, secondary_repeat):
        raise RuntimeError("secondary self probe is not deterministic")
    secondary_self = float((secondary[:, :, 0] > 0.0).mean())
    pinned = route_capture(run, "route_self_pinned", document,
                           debug=33, bounces=3, self_follow=False,
                           legacy_secondary=True)
    pinned_self = float((pinned[:, :, 0] > 0.0).mean())
    if secondary_self <= 1e-5:
        raise RuntimeError(
            f"secondary bounce did not exercise self ownership: "
            f"{secondary_self:.9g}")
    if not np.array_equal(secondary[:, :, 1], pinned[:, :, 1]):
        raise RuntimeError("self-depth A/B changed primary self rejects")
    #ai: GX-I130 — the corrected Hi-Z changes the self-depth control from the
    #    legacy over-rejection direction. Require a material A/B separation,
    #    not a particular sign, while keeping primary rejects identical.
    low = min(secondary_self, pinned_self)
    high = max(secondary_self, pinned_self)
    self_ratio = high / low if low > 0.0 else float("inf")
    if self_ratio < 1.5:
        raise RuntimeError(
            f"self-depth A/B did not separate secondary self rejects: "
            f"follow={secondary_self:.9g} pinned={pinned_self:.9g} "
            f"ratio={self_ratio:.3f}")

    beauty_follow = route_capture(run, "beauty_self_follow", document,
                                  bounces=3, self_follow=True,
                                  legacy_secondary=True)
    beauty_follow_repeat = route_capture(
        run, "beauty_self_follow_repeat", document, bounces=3,
        self_follow=True, legacy_secondary=True)
    if not np.array_equal(beauty_follow, beauty_follow_repeat):
        raise RuntimeError(
            "self-depth follow beauty capture is not deterministic")
    beauty_pinned = route_capture(run, "beauty_self_pinned", document,
                                  bounces=3, self_follow=False,
                                  legacy_secondary=True)
    beauty_pinned_repeat = route_capture(
        run, "beauty_self_pinned_repeat", document, bounces=3,
        self_follow=False, legacy_secondary=True)
    if not np.array_equal(beauty_pinned, beauty_pinned_repeat):
        raise RuntimeError(
            "self-depth pinned beauty capture is not deterministic")
    beauty_delta = np.abs(beauty_follow.astype(np.int16)
                          - beauty_pinned.astype(np.int16))
    beauty_mean = float(beauty_delta.mean())
    beauty_changed = float((beauty_delta.max(axis=2) > 2).mean())
    #ai: GX-I130 — the corrected conservative chain reduces the legacy
    #    self-depth beauty delta (legacy threshold 2e-4/2e-5). Keep a nonzero
    #    corrected-chain control at the GX-I364 measured scale with margin.
    if beauty_mean < MIN_SELF_BEAUTY_MEAN or beauty_changed < MIN_SELF_BEAUTY_CHANGED:
        raise RuntimeError(
            f"self-depth A/B did not change the beauty image: "
            f"mean={beauty_mean:.9g} changed={beauty_changed:.9g}")
    return {
        "geometry": geometry,
        "sky": sky,
        "environment": environment,
        "bounce0": bounce0,
        "bounce1": bounce1,
        "early_white": early_white,
        "secondary_self": secondary_self,
        "pinned_self": pinned_self,
        "self_ratio": self_ratio,
        "self_mean": beauty_mean,
        "self_changed": beauty_changed,
        "mean_delta": float(difference.mean()),
        "changed": float((difference.max(axis=2) > 2).mean()),
    }


def build_admission_case(run, tag, extra, inspector_dir=None):
    env = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_FRAMES": "24",
        "GX_T_SSR": "1",
        "GX_T_TAA": "0",
        "GX_T_FXAA": "0",
        "GX_T_SSAO": "0",
        "GX_T_BLOOM": "0",
        "GX_T_REFL": "0",
        "GX_T_SSRAUX": "0",
        "GX_T_HIZ_TRACE": "1",
        "GX_T_SSR_MARCH_TRACE": "1",
        "GX_T_SSR_COMP_TRACE": "1",
        "GX_CAM_CUT_FRAME": "20",
        "GX_CAM_CUT_YAW": "180",
        **(extra or {}),
    }, clean=True)
    if inspector_dir is not None:
        env["GX_RT_VIEW"] = "ssr"
        env["GX_RT_DUMP_DIR"] = str(inspector_dir)
        env["GX_RT_DUMP_FRAME"] = "20"
        env["GX_RT_DUMP_COUNT"] = "1"
    result = audit.run_scene("--gfx", env, width=640, height=480,
                             frames=24, fps=None, timeout=180, check=True)
    log = audit.strip_ansi(result.stdout or "")
    if GL_ERROR.search(log):
        raise RuntimeError(f"{tag}: GL invalid operation")
    build, build_skip, march = parse_build_march_records(log, tag)
    comp, blend = parse_ssr_composite_trace(log, tag)
    if set(comp) != set(blend):
        raise RuntimeError(f"{tag}: composite trace sets differ")
    return build, build_skip, march, comp, log


def check_build_admission(run):
    arms = {
        "skip": {"GX_T_HIZ_SKIP_FRAME": "20"},
        "fail-level": {"GX_T_HIZ_FAIL_LEVEL": "2",
                       "GX_T_HIZ_FAIL_FRAME": "20"},
        "march-fail": {"GX_T_SSR_MARCH_FAIL_FRAME": "20"},
        "march-setup-error": {"GX_T_SSR_MARCH_SETUP_ERROR_FRAME": "20"},
        "march-pending-error": {
            "GX_VALIDATE": "1",
            "GX_T_SSR_MARCH_PENDING_ERROR_FRAME": "20"},
    }
    for tag, extra in arms.items():
        build, build_skip, march, comp, log = build_admission_case(
            run, tag, extra)
        for frame in (19, 21):
            if build.get(frame) != 1 or frame in build_skip:
                raise RuntimeError(
                    f"{tag}: frame {frame} build not fresh")
            if march.get(frame) != (1, 1, False):
                raise RuntimeError(
                    f"{tag}: frame {frame} march state {march.get(frame)}")
            record = comp.get(frame)
            if record is None:
                raise RuntimeError(
                    f"{tag}: frame {frame} composite not admitted")
            require_composite_tuple(f"{tag} frame {frame}", record,
                                    COMP_SUCCESS)
        if tag in ("march-fail", "march-setup-error", "march-pending-error"):
            if build.get(20) != 1 or 20 in build_skip:
                raise RuntimeError(
                    f"{tag}: build should stay fresh at frame 20")
            if march.get(20) != (0, 1, False):
                raise RuntimeError(
                    f"{tag}: frame 20 march state {march.get(20)} != "
                    "(0, 1, False)")
        else:
            if build.get(20) != 0:
                raise RuntimeError(
                    f"{tag}: frame 20 build was published fresh")
            if march.get(20) != (0, 0, True):
                raise RuntimeError(
                    f"{tag}: frame 20 march state {march.get(20)} != "
                    "(0, 0, True)")
            if tag == "skip" and 20 not in build_skip:
                raise RuntimeError(
                    "skip: frame 20 was not a skip build")
            if tag == "fail-level" and 20 in build_skip:
                raise RuntimeError(
                    "fail-level: frame 20 was mislabeled as skip build")
        if 20 in comp:
            raise RuntimeError(f"{tag}: frame 20 composite accepted the map")
    valid_dir = run / "inspector-valid"
    valid_dir.mkdir()
    build_admission_case(run, "inspector-valid", {},
                         inspector_dir=valid_dir)
    if len(list(valid_dir.glob("ssr_000020.gxrt"))) != 1:
        raise RuntimeError(
            "valid SSR inspector did not publish a current-march dump")
    fail_dir = run / "inspector-fail"
    fail_dir.mkdir()
    build_admission_case(
        run, "inspector-fail", {"GX_T_SSR_MARCH_FAIL_FRAME": "20"},
        inspector_dir=fail_dir)
    if list(fail_dir.glob("ssr_000020.gxrt")):
        raise RuntimeError(
            "rejected SSR march was still inspectable")
    return len(arms)


#ai: GX-I364 — SSR composite acceptance, forced ADD and blend restore witness.
COMPOSITE_FRAME = 30
COMP_DIFF_PIXEL = 1e-5
COMP_MIN_DIFF_MEAN = 0.001
COMP_MIN_DIFF_CHANGED = 0.001


def read_composite_hdr(path):
    data = path.read_bytes()
    if len(data) < 20 or data[:8] != b"GXHDR1\0\0":
        raise RuntimeError(f"{path}: invalid HDR dump header")
    width, height, channels = struct.unpack_from("<III", data, 8)
    values = np.frombuffer(data, dtype="<f4", offset=20)
    if (width, height, channels) != (1024, 768, 4) \
            or values.size != width * height * channels:
        raise RuntimeError(f"{path}: invalid HDR dump dimensions")
    pixels = values.reshape((height, width, channels))
    if not np.isfinite(pixels).all():
        raise RuntimeError(f"{path}: non-finite HDR payload")
    return pixels


#ai: GX-I364 — strict composite trace parser (duplicates/malformed rejected).
COMP_FIELDS = ("frame", "target", "accepted", "draw", "valid", "map",
               "rejects", "glerr", "pending")
BLEND_FIELDS = ("frame", "applied_enabled", "applied_src",
                "applied_dst", "applied_srcA", "applied_dstA",
                "applied_eq", "applied_eqA", "restored_enabled",
                "restored_src", "restored_dst", "restored_srcA",
                "restored_dstA", "restored_eq", "restored_eqA", "match")


def parse_trace_values(text, fields, tag):
    values = {}
    for token in text.split():
        if "=" not in token:
            raise RuntimeError(f"{tag}: malformed trace token {token!r}")
        key, value = token.split("=", 1)
        if key in values:
            raise RuntimeError(f"{tag}: duplicate trace key {key}")
        if key not in fields:
            raise RuntimeError(f"{tag}: unexpected trace key {key}")
        try:
            values[key] = int(value)
        except ValueError as error:
            raise RuntimeError(
                f"{tag}: non-integer trace value {key}={value}") from error
    missing = [key for key in fields if key not in values]
    if missing:
        raise RuntimeError(f"{tag}: missing trace keys {missing}")
    return values


def parse_ssr_composite_trace(log, tag):
    comp = {}
    blend = {}
    for line in log.splitlines():
        if "SSR_COMP_BLEND:" in line:
            text = line.split("SSR_COMP_BLEND:", 1)[1].strip()
            record = parse_trace_values(text, BLEND_FIELDS, tag)
            frame = record["frame"]
            if frame in blend:
                raise RuntimeError(
                    f"{tag}: duplicate SSR_COMP_BLEND frame {frame}")
            blend[frame] = record
        elif "SSR_COMP:" in line:
            text = line.split("SSR_COMP:", 1)[1].strip()
            record = parse_trace_values(text, COMP_FIELDS, tag)
            frame = record["frame"]
            if frame in comp:
                raise RuntimeError(f"{tag}: duplicate SSR_COMP frame {frame}")
            comp[frame] = record
    if set(comp) != set(blend):
        raise RuntimeError(
            f"{tag}: SSR_COMP frames {sorted(comp)} and blend frames "
            f"{sorted(blend)} disagree")
    return comp, blend


def parse_composite_trace(log, tag):
    comp, blend = parse_ssr_composite_trace(log, tag)
    frame_comp = comp.get(COMPOSITE_FRAME)
    frame_blend = blend.get(COMPOSITE_FRAME)
    if frame_comp is None or frame_blend is None:
        raise RuntimeError(
            f"{tag}: frame-{COMPOSITE_FRAME} composite trace missing")
    previous = comp.get(COMPOSITE_FRAME - 1)
    if previous is None:
        raise RuntimeError(f"{tag}: previous composite frame missing")
    require_composite_tuple(f"{tag} previous", previous, COMP_SUCCESS)
    return comp, blend, frame_comp, frame_blend

def parse_hdr_lines(tag, log, marker, regex):
    records = []
    for line in log.splitlines():
        if marker not in line:
            continue
        text = line.split(marker, 1)[1].strip()
        match = regex.fullmatch(text)
        if not match:
            raise RuntimeError(f"{tag}: malformed {marker} {text!r}")
        records.append(match.groups())
    return records


HDR_SOURCE_RE = re.compile(r"frame=(\d+) source=(\S+) tex=(\d+) rt=(\d+)")
HDR_REJECT_RE = re.compile(
    r"frame=(\d+) source=(\S+) reason=(\S+) resolve_frame=(\d+)")
HDR_PATH_RE = re.compile(r"(\S+) size=(\d+)x(\d+) frame=(\d+)")


def composite_capture(run, tag, extra, expect_hdr=True):
    directory = run / tag
    directory.mkdir()
    document = route_document()
    preset = run / f"{tag}.json"
    preset.write_text(json.dumps(document))
    hdr_path = directory / "hdr.bin"
    environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_SSR": "1",
        "GX_T_TAA": "0",
        "GX_T_FXAA": "0",
        "GX_T_SSAO": "0",
        "GX_T_BLOOM": "0",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_EDITOR_DEFAULT_SCENE": "0",
        "GX_GFX_PANEL_SCENE": "0",
        "GX_GFX_PANEL_INSPECTOR": "0",
        "GX_GFX_PANEL_LABS": "0",
        "GX_GFX_PANEL_ASSET": "0",
        "GX_GFX_PANEL_FOOTER": "0",
        "GX_SSR_HDR": "1",
        "GX_T_SSR_COMP_TRACE": "1",
        "GX_T_HDRDUMP": "1",
        "GX_HDRDUMP_RT": "ssr",
        "GX_HDRDUMP_FRAME": str(COMPOSITE_FRAME),
        "GX_HDRDUMP_PATH": str(hdr_path),
        "GX_T_POSTFX_DUMP": "1",
        "GX_RT_DUMP_DIR": str(directory),
        "GX_RT_DUMP_FRAME": str(COMPOSITE_FRAME),
        "GX_RT_DUMP_COUNT": "1",
        **extra,
    }, clean=True)
    result = audit.run_scene("--gfx", environment, width=1024, height=768,
                             frames=COMPOSITE_FRAME + 1,
                             shot_frame=COMPOSITE_FRAME,
                             screenshot_dir=directory, timeout=180,
                             check=True, extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    if GL_ERROR.search(log):
        raise RuntimeError(f"{tag}: GL invalid operation")
    comp, blend, frame_comp, frame_blend = parse_composite_trace(log, tag)
    source_records = parse_hdr_lines(
        tag, log, "HDRDUMP_SOURCE:", HDR_SOURCE_RE)
    hdr_paths = parse_hdr_lines(tag, log, "HDRDUMP path=", HDR_PATH_RE)
    hdr_rejects = parse_hdr_lines(
        tag, log, "HDRDUMP_REJECT:", HDR_REJECT_RE)
    if expect_hdr:
        audit.require_hdr_dump(log, hdr_path, COMPOSITE_FRAME, 1024, 768)
        pixels = read_composite_hdr(hdr_path)
        if len(hdr_paths) != 1 or int(hdr_paths[0][3]) != COMPOSITE_FRAME:
            raise RuntimeError(f"{tag}: HDRDUMP path records {hdr_paths}")
        frame_sources = [
            row for row in source_records if int(row[0]) == COMPOSITE_FRAME]
        if len(frame_sources) != 1:
            raise RuntimeError(
                f"{tag}: HDRDUMP_SOURCE frame {COMPOSITE_FRAME} count "
                f"{len(frame_sources)}")
        source = frame_sources[0]
        if (source[1] != "ssr" or int(source[2]) != frame_comp["target"]
                or int(source[3]) == 0):
            raise RuntimeError(
                f"{tag}: HDR dump source {source} does not match "
                f"composite target {frame_comp['target']}")
        if any(int(row[0]) == COMPOSITE_FRAME for row in hdr_rejects):
            raise RuntimeError(f"{tag}: accepted composite logged reject")
    else:
        pixels = None
        if hdr_path.exists() or hdr_paths or source_records:
            raise RuntimeError(
                f"{tag}: rejected composite wrote HDR evidence")
        if len(hdr_rejects) != 1:
            raise RuntimeError(
                f"{tag}: rejected composite HDR reject count "
                f"{len(hdr_rejects)}")
        reject = hdr_rejects[0]
        if (int(reject[0]), reject[1], reject[2],
                int(reject[3])) != (COMPOSITE_FRAME, "ssr", "current", 0):
            raise RuntimeError(
                f"{tag}: malformed rejected composite HDR reject {reject}")
    postfx_path = directory / f"postfx_{COMPOSITE_FRAME:06d}.gxrt"
    if not postfx_path.is_file():
        raise RuntimeError(f"{tag}: final canvas postfx dump missing")
    postfx = read_rt(postfx_path)
    return pixels, postfx, comp, blend, frame_comp, frame_blend


#ai: GX-I364 — rejected-frame evidence routes and frame-addressed raw outputs.
EVIDENCE_FRAMES = (19, 20, 21, 22)
EVIDENCE_FIRST_FRAME = 2
EVIDENCE_LAST_FRAME = EVIDENCE_FRAMES[-1]
EVIDENCE_ACCEPTED = (19, 22)
EVIDENCE_REJECTED = (20, 21)
EVIDENCE_SIZE = (1024, 768)
EVIDENCE_MIN_ALPHA = 1.0e-4
EVIDENCE_MAX_MAGENTA = 0.02
EVIDENCE_MIN_HDR_MEAN = 1.0e-3
EVIDENCE_MIN_HDR_PEAK = 1.0e-2
EVIDENCE_MIN_SCENE_DIFF_MEAN = 1.0e-3


def read_ssr_map_dump(path, width=EVIDENCE_SIZE[0],
                      height=EVIDENCE_SIZE[1]):
    data = path.read_bytes()
    if len(data) < 16 or data[:8] != b"SSRMAP01":
        raise RuntimeError(f"{path}: invalid SSR map dump header")
    dump_width, dump_height = struct.unpack_from("<II", data, 8)
    if (dump_width, dump_height) != (width, height):
        raise RuntimeError(
            f"{path}: invalid SSR map dump dimensions "
            f"{dump_width}x{dump_height}")
    if len(data) != 16 + width * height * 4 * 4:
        raise RuntimeError(f"{path}: invalid SSR map dump payload length")
    payload = np.frombuffer(data, dtype="<f4", offset=16).reshape(
        height, width, 4)[::-1].copy()
    if not np.isfinite(payload).all():
        raise RuntimeError(f"{path}: non-finite SSR map dump payload")
    return payload


def magenta_fraction(image):
    rgb = image[..., :3]
    magenta = ((rgb[..., 0] > 0.5) & (rgb[..., 1] < 0.2)
               & (rgb[..., 2] > 0.5))
    return float(magenta.mean())


HIZ_OK_RE = re.compile(
    r"frame=(\d+) fresh=([01]) levels=(\d+) fail_level=(-?\d+) "
    r"fail_frame=([01])")
HIZ_SKIP_RE = re.compile(r"frame=(\d+) fresh=([01]) levels=(\d+) skip=1")
MARCH_RE = re.compile(
    r"frame=(\d+) accepted=([01]) fresh=([01])( skipped=1)?")
STATS_RE = re.compile(
    r"frame=(\d+) size=(\d+)x(\d+) "
    r"mean=([-+0-9.eE]+),([-+0-9.eE]+),([-+0-9.eE]+),([-+0-9.eE]+)")
STATS_REJECT_RE = re.compile(
    r"frame=(\d+) accepted=([01]) map_frame=(\d+) loaded=([01])")
DUMP_RE = re.compile(r"frame=(\d+) path=(\S+) size=(\d+)x(\d+)")
RT_SSR_RE = re.compile(r"ssr frame=(\d+) (\d+)x(\d+) channels=4")
POISON_RE = re.compile(
    r"frame=(\d+) phase=rejected-map ok=1 "
    r"r=([-+0-9.eE]+) g=([-+0-9.eE]+) b=([-+0-9.eE]+) a=([-+0-9.eE]+) "
    r"restored=1")
POISON_FAIL_RE = re.compile(r"frame=(\d+) phase=rejected-map ok=0")
SEED_RE = re.compile(r"frame=(\d+) ssr=([01]) scene=([01])")
SEED_CHECK_RE = re.compile(
    r"frame=(\d+) target=(ssr|scene) ok=([01]) "
    r"r=([-+0-9.eE]+) g=([-+0-9.eE]+) b=([-+0-9.eE]+) a=([-+0-9.eE]+) "
    r"restored=([01])")


def strict_records(log, marker, regex, label):
    records = []
    for line in log.splitlines():
        if marker not in line:
            continue
        text = line.split(marker, 1)[1].strip()
        match = regex.fullmatch(text)
        if not match:
            raise RuntimeError(f"{label}: malformed record {text!r}")
        records.append(match.groups())
    return records


def check_magenta_pixel(label, red, green, blue, alpha):
    values = tuple(float(value) for value in (red, green, blue, alpha))
    if not all(np.isfinite(value) for value in values):
        raise RuntimeError(f"{label}: non-finite magenta pixel {values}")
    if not (values[0] > 0.9 and values[1] < 0.1
            and values[2] > 0.9 and values[3] > 0.9):
        raise RuntimeError(f"{label}: poison pixel is not magenta {values}")


def parse_build_march_records(log, tag):
    build_fresh = {}
    build_skip = set()
    for line in log.splitlines():
        if "HIZ_BUILD:" not in line:
            continue
        text = line.split("HIZ_BUILD:", 1)[1].strip()
        match = HIZ_SKIP_RE.fullmatch(text)
        if match:
            frame = int(match.group(1))
            if frame in build_fresh or frame in build_skip:
                raise RuntimeError(f"{tag}: duplicate HIZ_BUILD frame {frame}")
            if int(match.group(2)) != 0 or int(match.group(3)) <= 0:
                raise RuntimeError(f"{tag}: malformed skip build {text!r}")
            build_skip.add(frame)
            build_fresh[frame] = 0
            continue
        match = HIZ_OK_RE.fullmatch(text)
        if not match:
            raise RuntimeError(f"{tag}: malformed HIZ_BUILD {text!r}")
        frame = int(match.group(1))
        if frame in build_fresh or frame in build_skip:
            raise RuntimeError(f"{tag}: duplicate HIZ_BUILD frame {frame}")
        fresh = int(match.group(2))
        levels = int(match.group(3))
        fail_frame = int(match.group(5))
        if levels <= 0 or (fresh == 1 and fail_frame != 0):
            raise RuntimeError(f"{tag}: inconsistent HIZ_BUILD {text!r}")
        build_fresh[frame] = fresh
    march = {}
    for groups in strict_records(log, "SSR_MARCH:", MARCH_RE, tag):
        frame = int(groups[0])
        accepted = int(groups[1])
        fresh = int(groups[2])
        skipped = groups[3] is not None
        if frame in march:
            raise RuntimeError(f"{tag}: duplicate SSR_MARCH frame {frame}")
        if skipped and (accepted != 0 or fresh != 0):
            raise RuntimeError(f"{tag}: malformed skipped march frame {frame}")
        if not skipped and fresh == 0:
            raise RuntimeError(
                f"{tag}: fresh=0 march without skip at frame {frame}")
        march[frame] = (accepted, fresh, skipped)
    if not march:
        raise RuntimeError(f"{tag}: no SSR_MARCH records")
    if set(build_fresh) != set(march):
        raise RuntimeError(
            f"{tag}: build frames {sorted(build_fresh)} != march frames "
            f"{sorted(march)}")
    for frame in sorted(march):
        accepted, fresh, skipped = march[frame]
        if skipped:
            expected = (0, 0, True)
        elif accepted:
            expected = (1, 1, False)
        else:
            expected = (0, 1, False)
        if (accepted, fresh, skipped) != expected:
            raise RuntimeError(f"{tag}: bad march state frame {frame}")
        if build_fresh[frame] != fresh:
            raise RuntimeError(
                f"{tag}: build/march freshness disagrees at frame {frame}")
    return build_fresh, build_skip, march


def validate_evidence_log(log, directory, tag="rejected-evidence"):
    directory = Path(directory)
    build_fresh, build_skip, march = parse_build_march_records(log, tag)
    expected_frames = set(range(EVIDENCE_FIRST_FRAME,
                                EVIDENCE_LAST_FRAME + 1))
    if set(march) != expected_frames:
        raise RuntimeError(
            f"{tag}: march frames {sorted(march)} != contiguous "
            f"{EVIDENCE_FIRST_FRAME}..{EVIDENCE_LAST_FRAME}")
    if set(build_fresh) != expected_frames:
        raise RuntimeError(
            f"{tag}: build frames {sorted(build_fresh)} != contiguous "
            f"{EVIDENCE_FIRST_FRAME}..{EVIDENCE_LAST_FRAME}")
    for frame, expected in (
            (EVIDENCE_ACCEPTED[0], (1, 1, False)),
            (EVIDENCE_REJECTED[0], (0, 0, True)),
            (EVIDENCE_REJECTED[1], (0, 1, False)),
            (EVIDENCE_ACCEPTED[1], (1, 1, False))):
        if march.get(frame) != expected:
            raise RuntimeError(
                f"{tag}: frame {frame} march state {march.get(frame)} "
                f"!= {expected}")
        if expected[2]:
            if frame not in build_skip:
                raise RuntimeError(f"{tag}: frame {frame} missing skip build")
        elif frame in build_skip or build_fresh.get(frame) != 1:
            raise RuntimeError(
                f"{tag}: frame {frame} build not fresh")
    rejected_frames = {
        frame for frame, state in march.items() if state[0] == 0}
    accepted_frames = {
        frame for frame, state in march.items() if state[0] == 1}
    if rejected_frames != set(EVIDENCE_REJECTED):
        raise RuntimeError(
            f"{tag}: rejected march frames {sorted(rejected_frames)}")

    stats = {}
    for groups in strict_records(log, "SSR_MAP_STATS:", STATS_RE, tag):
        frame = int(groups[0])
        if frame in stats:
            raise RuntimeError(f"{tag}: duplicate SSR_MAP_STATS frame {frame}")
        if (int(groups[1]), int(groups[2])) != EVIDENCE_SIZE:
            raise RuntimeError(f"{tag}: SSR_MAP_STATS size mismatch {frame}")
        means = tuple(float(groups[index]) for index in range(3, 7))
        if not all(np.isfinite(value) for value in means):
            raise RuntimeError(f"{tag}: non-finite SSR_MAP_STATS {frame}")
        stats[frame] = means
    if set(stats) != accepted_frames:
        raise RuntimeError(
            f"{tag}: SSR_MAP_STATS frames {sorted(stats)} != "
            f"{sorted(accepted_frames)}")

    stats_rejects = set()
    for groups in strict_records(
            log, "SSR_MAP_STATS_REJECT:", STATS_REJECT_RE, tag):
        frame = int(groups[0])
        if frame in stats_rejects:
            raise RuntimeError(
                f"{tag}: duplicate SSR_MAP_STATS_REJECT frame {frame}")
        if (int(groups[1]), int(groups[2]), int(groups[3])) != (0, 0, 1):
            raise RuntimeError(
                f"{tag}: bad SSR_MAP_STATS_REJECT state frame {frame}")
        stats_rejects.add(frame)
    if stats_rejects != rejected_frames:
        raise RuntimeError(
            f"{tag}: SSR_MAP_STATS_REJECT frames {sorted(stats_rejects)} != "
            f"{sorted(rejected_frames)}")

    dumps = {}
    for groups in strict_records(log, "SSR_MAP_DUMP:", DUMP_RE, tag):
        frame = int(groups[0])
        if frame in dumps:
            raise RuntimeError(f"{tag}: duplicate SSR_MAP_DUMP frame {frame}")
        if (int(groups[2]), int(groups[3])) != EVIDENCE_SIZE:
            raise RuntimeError(f"{tag}: SSR_MAP_DUMP size mismatch {frame}")
        expected_path = str(directory / f"ssr_map_{frame:06d}.f32")
        if groups[1] != expected_path:
            raise RuntimeError(
                f"{tag}: SSR_MAP_DUMP frame {frame} path {groups[1]!r} "
                f"!= {expected_path!r}")
        dumps[frame] = groups[1]
    if set(dumps) != accepted_frames:
        raise RuntimeError(
            f"{tag}: SSR_MAP_DUMP frames {sorted(dumps)} != "
            f"{sorted(accepted_frames)}")

    comp, blend = parse_ssr_composite_trace(log, tag)
    if set(comp) != accepted_frames or set(blend) != accepted_frames:
        raise RuntimeError(
            f"{tag}: composite frames {sorted(comp)} != "
            f"{sorted(accepted_frames)}")
    for frame in sorted(accepted_frames):
        require_composite_tuple(
            f"{tag} frame {frame}", comp[frame], COMP_SUCCESS)

    hdr_paths = {}
    for groups in strict_records(log, "HDRDUMP path=", HDR_PATH_RE, tag):
        frame = int(groups[3])
        if frame in hdr_paths:
            raise RuntimeError(f"{tag}: duplicate HDRDUMP frame {frame}")
        if (int(groups[1]), int(groups[2])) != EVIDENCE_SIZE:
            raise RuntimeError(f"{tag}: HDRDUMP size mismatch {frame}")
        expected_path = str(directory / f"hdr_{frame}.bin")
        if groups[0] != expected_path:
            raise RuntimeError(
                f"{tag}: HDRDUMP frame {frame} path {groups[0]!r} "
                f"!= {expected_path!r}")
        hdr_paths[frame] = groups[0]
    if set(hdr_paths) != set(EVIDENCE_ACCEPTED):
        raise RuntimeError(f"{tag}: HDRDUMP frames {sorted(hdr_paths)}")

    hdr_sources = {}
    for groups in strict_records(log, "HDRDUMP_SOURCE:", HDR_SOURCE_RE, tag):
        frame = int(groups[0])
        if frame in hdr_sources:
            raise RuntimeError(f"{tag}: duplicate HDRDUMP_SOURCE frame {frame}")
        if frame not in comp or groups[1] != "ssr" \
                or int(groups[2]) != comp[frame]["target"] \
                or int(groups[3]) == 0:
            raise RuntimeError(
                f"{tag}: HDRDUMP_SOURCE frame {frame} mismatch {groups}")
        hdr_sources[frame] = {
            "source": groups[1],
            "tex": int(groups[2]),
            "rt": int(groups[3]),
        }
    if set(hdr_sources) != set(EVIDENCE_ACCEPTED):
        raise RuntimeError(
            f"{tag}: HDRDUMP_SOURCE frames {sorted(hdr_sources)}")

    hdr_rejects = set()
    for groups in strict_records(log, "HDRDUMP_REJECT:", HDR_REJECT_RE, tag):
        frame = int(groups[0])
        if frame in hdr_rejects:
            raise RuntimeError(f"{tag}: duplicate HDRDUMP_REJECT frame {frame}")
        if (groups[1], groups[2], int(groups[3])) != ("ssr", "current", 0):
            raise RuntimeError(
                f"{tag}: HDRDUMP_REJECT frame {frame} state {groups}")
        hdr_rejects.add(frame)
    if hdr_rejects != set(EVIDENCE_REJECTED):
        raise RuntimeError(
            f"{tag}: HDRDUMP_REJECT frames {sorted(hdr_rejects)}")

    rt_frames = set()
    for groups in strict_records(log, "RT_DUMP:", RT_SSR_RE, tag):
        frame = int(groups[0])
        if frame in rt_frames:
            raise RuntimeError(f"{tag}: duplicate RT_DUMP ssr frame {frame}")
        if (int(groups[1]), int(groups[2])) != EVIDENCE_SIZE:
            raise RuntimeError(f"{tag}: RT_DUMP ssr size mismatch {frame}")
        rt_frames.add(frame)
    if rt_frames != set(EVIDENCE_ACCEPTED):
        raise RuntimeError(f"{tag}: RT_DUMP ssr frames {sorted(rt_frames)}")

    poison = {}
    for groups in strict_records(log, "SSR_MAP_POISON:", POISON_RE, tag):
        frame = int(groups[0])
        if frame in poison:
            raise RuntimeError(f"{tag}: duplicate SSR_MAP_POISON frame {frame}")
        check_magenta_pixel(
            f"{tag} map poison frame {frame}",
            groups[1], groups[2], groups[3], groups[4])
        poison[frame] = tuple(float(value) for value in groups[1:5])
    if set(poison) != {EVIDENCE_REJECTED[0]}:
        raise RuntimeError(f"{tag}: map poison frames {sorted(poison)}")
    if any("SSR_MAP_POISON_FAIL:" in line for line in log.splitlines()):
        raise RuntimeError(f"{tag}: map poison failed")

    seed_frames = set()
    for groups in strict_records(log, "SCENE_COPY_SEED:", SEED_RE, tag):
        frame = int(groups[0])
        if frame in seed_frames:
            raise RuntimeError(f"{tag}: duplicate SCENE_COPY_SEED frame {frame}")
        if (int(groups[1]), int(groups[2])) != (1, 0):
            raise RuntimeError(
                f"{tag}: SCENE_COPY_SEED frame {frame} seed mismatch")
        seed_frames.add(frame)
    if not set(EVIDENCE_FRAMES).issubset(seed_frames):
        raise RuntimeError(
            f"{tag}: SCENE_COPY_SEED frames {sorted(seed_frames)}")
    seed_checks = {}
    for groups in strict_records(
            log, "SCENE_COPY_SEED_CHECK:", SEED_CHECK_RE, tag):
        key = (int(groups[0]), groups[1])
        if key in seed_checks:
            raise RuntimeError(f"{tag}: duplicate seed check {key}")
        if groups[1] != "ssr":
            raise RuntimeError(f"{tag}: unexpected seed target {groups[1]}")
        pixel = tuple(float(value) for value in groups[3:7])
        ok = int(groups[2]) == 1 and int(groups[7]) == 1
        seed_checks[key] = (ok, pixel)
    required_seeds = {(frame, "ssr") for frame in EVIDENCE_FRAMES}
    if not required_seeds.issubset(seed_checks):
        raise RuntimeError(
            f"{tag}: missing seed checks {sorted(required_seeds - set(seed_checks))}")
    for key in sorted(required_seeds):
        ok, pixel = seed_checks[key]
        if not ok:
            raise RuntimeError(f"{tag}: seed check failed {key}")
        check_magenta_pixel(
            f"{tag} seed check {key}",
            pixel[0], pixel[1], pixel[2], pixel[3])

    return {
        "accepted_frames": sorted(accepted_frames),
        "rejected_frames": sorted(rejected_frames),
        "stats": stats,
        "dumps": dumps,
        "hdr_paths": hdr_paths,
        "hdr_sources": hdr_sources,
        "rt_frames": sorted(rt_frames),
        "poison": poison,
        "seed_checks": seed_checks,
    }


def validate_single_hdr_reject(log, tag="single-hdr"):
    if "HDRDUMP path=" in log:
        raise RuntimeError(f"{tag}: rejected selector wrote HDR path")
    sources = strict_records(log, "HDRDUMP_SOURCE:", HDR_SOURCE_RE, tag)
    if sources:
        raise RuntimeError(f"{tag}: rejected selector wrote HDR source")
    rejects = strict_records(log, "HDRDUMP_REJECT:", HDR_REJECT_RE, tag)
    if len(rejects) != 1:
        raise RuntimeError(f"{tag}: reject count {len(rejects)}")
    groups = rejects[0]
    if (int(groups[0]), groups[1], groups[2], int(groups[3])) != (
            20, "ssr", "current", 0):
        raise RuntimeError(f"{tag}: malformed reject {groups}")
    return groups


def read_rejected_evidence_hdr(path, label):
    image = read_composite_hdr(path)
    rgb = image[..., :3]
    if not np.isfinite(image).all():
        raise RuntimeError(f"{label}: non-finite HDR")
    if float(np.abs(rgb).mean()) < EVIDENCE_MIN_HDR_MEAN:
        raise RuntimeError(f"{label}: blank HDR payload")
    if float(np.abs(rgb).max()) < EVIDENCE_MIN_HDR_PEAK:
        raise RuntimeError(f"{label}: HDR payload has no signal")
    return image


#ai: GX-I364 — showcase debug view 4 must draw only a current accepted SSR map.
SHOWCASE_VIEW_SIZE = (640, 480)
SHOWCASE_VIEW_CROP_Y = 120


def showcase_view_capture(run, tag, view, skip_build=False):
    directory = run / tag
    directory.mkdir()
    environment = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_SSR": "1",
        "GX_T_TAA": "0",
        "GX_T_FXAA": "0",
        "GX_T_SSAO": "0",
        "GX_T_BLOOM": "0",
        "GX_NO_AE": "1",
        "GX_T_HUD": "1",
    }
    if skip_build:
        environment["GX_T_HIZ_SKIP_BUILD"] = "1"
    result = audit.run_scene(
        "--showcase-minimal", audit.scene_env(environment, clean=True),
        width=SHOWCASE_VIEW_SIZE[0], height=SHOWCASE_VIEW_SIZE[1],
        frames=24, shot_frame=23, screenshot_dir=directory, timeout=120,
        check=True, extra_args=("--debug-view", str(view)))
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: screenshot missing")
    return audit.load_rgb(shot)[SHOWCASE_VIEW_CROP_Y:]


def check_showcase_ssr_view(run):
    root = run / "showcase-ssr-view"
    root.mkdir()
    valid_view = showcase_view_capture(root, "valid_view4", 4)
    valid_base = showcase_view_capture(root, "valid_view0", 0)
    skip_view = showcase_view_capture(root, "skip_view4", 4, skip_build=True)
    skip_base = showcase_view_capture(root, "skip_view0", 0, skip_build=True)
    valid_delta = np.abs(valid_view - valid_base)
    valid_mean = float(valid_delta.mean())
    valid_changed = float((valid_delta.max(axis=2) > 0).mean())
    if valid_mean < 1.0 or valid_changed < 0.05:
        raise RuntimeError(
            "showcase view 4 did not draw the current SSR map "
            f"(mean={valid_mean:.3f} changed={valid_changed:.3f})")
    if not np.array_equal(skip_view, skip_base):
        raise RuntimeError(
            "showcase view 4 drew a stale or rejected SSR map")
    skip_delta = np.abs(skip_view - valid_view)
    if float(skip_delta.mean()) < 1.0:
        raise RuntimeError(
            "showcase view 4 skip control did not change the image")
    return {"valid_mean": valid_mean, "valid_changed": valid_changed}


def hdr_early_capture(run, tag, frame_hook, paths, extra=None):
    directory = run / tag
    directory.mkdir()
    values = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_SSR": "1",
        "GX_T_TAA": "0",
        "GX_T_FXAA": "0",
        "GX_T_SSAO": "0",
        "GX_T_BLOOM": "0",
        "GX_T_HDRDUMP": "1",
        "GX_HDRDUMP_RT": "ssr",
        "GX_HDRDUMP_PATH": ",".join(str(path) for path in paths),
    }
    if frame_hook is not None:
        values["GX_HDRDUMP_FRAME"] = frame_hook
    if extra:
        values.update(extra)
    environment = audit.scene_env(values, clean=True)
    result = audit.run_scene(
        "--gfx", environment, width=1024, height=768, frames=5,
        timeout=120, check=True, extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    if GL_ERROR.search(log):
        raise RuntimeError(f"{tag}: GL invalid operation")
    return log


def check_hdr_early_reject(run):
    root = run / "hdr-early"
    root.mkdir()
    single_path = root / "single.bin"
    single_log = hdr_early_capture(root, "single", "1", [single_path])
    rejects = strict_records(
        single_log, "HDRDUMP_REJECT:", HDR_REJECT_RE, "early single")
    if len(rejects) != 1:
        raise RuntimeError(f"early single: reject count {len(rejects)}")
    if (int(rejects[0][0]), rejects[0][1], rejects[0][2]) != (
            2, "ssr", "stale-frame"):
        raise RuntimeError(f"early single: bad reject {rejects[0]}")
    if (single_path.exists() or "HDRDUMP path=" in single_log
            or "HDRDUMP_SOURCE:" in single_log):
        raise RuntimeError("early single: stale SSR HDR was written")
    miss_path = root / "miss.bin"
    ok_path = root / "ok.bin"
    multi_log = hdr_early_capture(
        root, "multi", "1,2", [miss_path, ok_path])
    rejects = strict_records(
        multi_log, "HDRDUMP_REJECT:", HDR_REJECT_RE, "early multi")
    if len(rejects) != 1:
        raise RuntimeError(f"early multi: reject count {len(rejects)}")
    if (int(rejects[0][0]), rejects[0][1], rejects[0][2]) != (
            2, "ssr", "stale-frame"):
        raise RuntimeError(f"early multi: bad reject {rejects[0]}")
    if miss_path.exists():
        raise RuntimeError("early multi: missed frame wrote evidence")
    paths = strict_records(
        multi_log, "HDRDUMP path=", HDR_PATH_RE, "early multi")
    if len(paths) != 1:
        raise RuntimeError(f"early multi: path records {paths}")
    if (paths[0][0], int(paths[0][1]), int(paths[0][2]),
            int(paths[0][3])) != (str(ok_path), 1024, 768, 2):
        raise RuntimeError(f"early multi: bad path record {paths[0]}")
    sources = strict_records(
        multi_log, "HDRDUMP_SOURCE:", HDR_SOURCE_RE, "early multi")
    if len(sources) != 1 or int(sources[0][0]) != 2 \
            or sources[0][1] != "ssr" or int(sources[0][2]) == 0 \
            or int(sources[0][3]) == 0:
        raise RuntimeError(f"early multi: source records {sources}")
    if not ok_path.is_file():
        raise RuntimeError("early multi: current frame HDR missing")
    read_rejected_evidence_hdr(ok_path, "early multi current")
    implicit_path = root / "implicit.bin"
    implicit_log = hdr_early_capture(root, "implicit", None, [implicit_path])
    if "HDRDUMP_REJECT:" in implicit_log:
        raise RuntimeError("early implicit: no-frame-hook control rejected")
    paths = strict_records(
        implicit_log, "HDRDUMP path=", HDR_PATH_RE, "early implicit")
    if len(paths) != 1 or (paths[0][0], int(paths[0][1]),
            int(paths[0][2]), int(paths[0][3])) != (
            str(implicit_path), 1024, 768, 2):
        raise RuntimeError(f"early implicit: path records {paths}")
    sources = strict_records(
        implicit_log, "HDRDUMP_SOURCE:", HDR_SOURCE_RE, "early implicit")
    if len(sources) != 1 or int(sources[0][0]) != 2 \
            or sources[0][1] != "ssr" or int(sources[0][2]) == 0 \
            or int(sources[0][3]) == 0:
        raise RuntimeError(f"early implicit: source records {sources}")
    if not implicit_path.is_file():
        raise RuntimeError("early implicit: no-frame-hook HDR missing")
    read_rejected_evidence_hdr(implicit_path, "early implicit")
    fail_root = root / "write-fail"
    fail_root.mkdir()
    protected = fail_root / "protected.bin"
    raw_protected = fail_root / "raw-protected.bin"
    protected.write_bytes(b"keep")
    raw_protected.write_bytes(b"raw-keep")
    hdr_link = fail_root / "hdr.bin"
    raw_link = fail_root / "raw.bin"
    os.symlink(str(protected), str(hdr_link))
    os.symlink(str(raw_protected), str(raw_link))
    fail_log = hdr_early_capture(
        fail_root, "run", None, [hdr_link], {
            "GX_T_SSR_MAP_STATS": "1",
            "GX_T_SSR_MAP_DUMP": str(raw_link),
        })
    if "SSR_MAP_DUMP_FAIL:" not in fail_log \
            or "HDRDUMP write failed:" not in fail_log:
        raise RuntimeError("early write-fail: symlink reject markers missing")
    for marker in ("SSR_MAP_DUMP:", "HDRDUMP path=", "HDRDUMP_SOURCE:"):
        if marker in fail_log:
            raise RuntimeError(f"early write-fail: success marker {marker}")
    if not hdr_link.is_symlink() or not raw_link.is_symlink():
        raise RuntimeError("early write-fail: destination link removed")
    if protected.read_bytes() != b"keep" \
            or raw_protected.read_bytes() != b"raw-keep":
        raise RuntimeError("early write-fail: symlink target modified")
    if list(fail_root.glob("*.gxtmp.*")):
        raise RuntimeError("early write-fail: temporary file leaked")
    stage_root = root / "write-fail-stage"
    stage_root.mkdir()
    stage_hdr = stage_root / "hdr.bin"
    stage_raw = stage_root / "raw.bin"
    stage_hdr.write_bytes(b"old-hdr")
    stage_raw.write_bytes(b"old-raw")
    stage_log = hdr_early_capture(
        stage_root, "run", None, [stage_hdr], {
            "GX_T_PERSIST_FAIL": "write",
            "GX_T_SSR_MAP_STATS": "1",
            "GX_T_SSR_MAP_DUMP": str(stage_raw),
        })
    if "SSR_MAP_DUMP_FAIL:" not in stage_log \
            or "HDRDUMP write failed:" not in stage_log:
        raise RuntimeError("early write-fail: stage failure markers missing")
    for marker in ("SSR_MAP_DUMP:", "HDRDUMP path=", "HDRDUMP_SOURCE:"):
        if marker in stage_log:
            raise RuntimeError(
                f"early write-fail: stage success marker {marker}")
    if stage_hdr.read_bytes() != b"old-hdr" \
            or stage_raw.read_bytes() != b"old-raw":
        raise RuntimeError("early write-fail: staged destination changed")
    if list(stage_root.glob("*.gxtmp.*")):
        raise RuntimeError("early write-fail: staged temporary leaked")
    return {"single": 2, "multi": (1, 2), "implicit": 2,
            "write_fail": "closed"}


def check_rejected_evidence(run):
    directory = run / "rejected-evidence"
    directory.mkdir()
    document = route_document()
    document["state"]["SSR_HDR"] = True
    preset = run / "rejected-evidence.json"
    preset.write_text(json.dumps(document))
    hdr_paths = [directory / f"hdr_{frame}.bin"
                 for frame in EVIDENCE_FRAMES]
    environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_SSR": "1",
        "GX_T_TAA": "0",
        "GX_T_FXAA": "0",
        "GX_T_SSAO": "0",
        "GX_T_BLOOM": "0",
        "GX_SSR_HDR": "1",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_EDITOR_DEFAULT_SCENE": "0",
        "GX_GFX_PANEL_SCENE": "0",
        "GX_GFX_PANEL_INSPECTOR": "0",
        "GX_GFX_PANEL_LABS": "0",
        "GX_GFX_PANEL_ASSET": "0",
        "GX_GFX_PANEL_FOOTER": "0",
        "GX_T_HIZ_TRACE": "1",
        "GX_T_SSR_MARCH_TRACE": "1",
        "GX_T_SSR_COMP_TRACE": "1",
        "GX_T_SSR_MAP_STATS": "1",
        "GX_T_SSR_MAP_DUMP": str(directory / "ssr_map_{frame}.f32"),
        "GX_T_SSR_MAP_POISON_REJECT_FRAME": "20",
        "GX_T_SCENE_COPY_SEED": "ssr",
        "GX_T_VIEW_SHAKE": "1",
        "GX_T_VIEW_SHAKE_AMP": "0.3",
        "GX_T_VIEW_SHAKE_ANGLE": "2",
        "GX_T_VIEW_SHAKE_FREQ": "2.2",
        "GX_T_VIEW_SHAKE_SEED": "7",
        "GX_T_HIZ_SKIP_FRAME": "20",
        "GX_T_SSR_MARCH_FAIL_FRAME": "21",
        "GX_T_HDRDUMP": "1",
        "GX_HDRDUMP_RT": "ssr",
        "GX_HDRDUMP_FRAME": ",".join(str(frame) for frame in EVIDENCE_FRAMES),
        "GX_HDRDUMP_PATH": ",".join(str(path) for path in hdr_paths),
        "GX_RT_VIEW": "ssr",
        "GX_RT_DUMP_DIR": str(directory),
        "GX_RT_DUMP_FRAME": str(EVIDENCE_FRAMES[0]),
        "GX_RT_DUMP_COUNT": str(len(EVIDENCE_FRAMES)),
    }, clean=True)
    result = audit.run_scene(
        "--gfx", environment, width=EVIDENCE_SIZE[0],
        height=EVIDENCE_SIZE[1], frames=EVIDENCE_FRAMES[-1] + 1,
        shot_frame=EVIDENCE_FRAMES[-1], screenshot_dir=directory,
        timeout=180, check=True, extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    if GL_ERROR.search(log):
        raise RuntimeError("rejected-evidence: GL invalid operation")
    parsed = validate_evidence_log(log, directory)
    accepted_frames = parsed["accepted_frames"]
    raw_files = sorted(path.name for path in directory.glob("ssr_map_*.f32"))
    expected_raw = sorted(f"ssr_map_{frame:06d}.f32"
                          for frame in accepted_frames)
    if raw_files != expected_raw:
        raise RuntimeError(
            f"rejected-evidence: raw map files {raw_files} != {expected_raw}")
    maps = {}
    for frame in EVIDENCE_ACCEPTED:
        path = directory / f"ssr_map_{frame:06d}.f32"
        image = read_ssr_map_dump(path)
        raw_means = tuple(float(image[..., channel].mean())
                          for channel in range(4))
        if max(abs(raw_means[channel] - parsed["stats"][frame][channel])
                for channel in range(4)) > 2.0e-5:
            raise RuntimeError(
                f"frame {frame}: raw map mean {raw_means} disagrees with "
                f"stats {parsed['stats'][frame]}")
        if raw_means[3] < EVIDENCE_MIN_ALPHA:
            raise RuntimeError(
                f"frame {frame}: raw map alpha mean {raw_means[3]} too weak")
        if magenta_fraction(image) > EVIDENCE_MAX_MAGENTA:
            raise RuntimeError(
                f"frame {frame}: raw map still contains poison magenta")
        maps[frame] = image

    control_directory = run / "rejected-evidence-control"
    control_directory.mkdir()
    control_paths = [
        control_directory / f"control_{frame}.bin"
        for frame in EVIDENCE_ACCEPTED]
    control_environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_SSR": "1",
        "GX_T_TAA": "0",
        "GX_T_FXAA": "0",
        "GX_T_SSAO": "0",
        "GX_T_BLOOM": "0",
        "GX_SSR_HDR": "1",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_EDITOR_DEFAULT_SCENE": "0",
        "GX_GFX_PANEL_SCENE": "0",
        "GX_GFX_PANEL_INSPECTOR": "0",
        "GX_GFX_PANEL_LABS": "0",
        "GX_GFX_PANEL_ASSET": "0",
        "GX_GFX_PANEL_FOOTER": "0",
        "GX_T_VIEW_SHAKE": "1",
        "GX_T_VIEW_SHAKE_AMP": "0.3",
        "GX_T_VIEW_SHAKE_ANGLE": "2",
        "GX_T_VIEW_SHAKE_FREQ": "2.2",
        "GX_T_VIEW_SHAKE_SEED": "7",
        "GX_T_HDRDUMP": "1",
        "GX_HDRDUMP_RT": "ssr",
        "GX_HDRDUMP_FRAME": ",".join(
            str(frame) for frame in EVIDENCE_ACCEPTED),
        "GX_HDRDUMP_PATH": ",".join(str(path) for path in control_paths),
    }, clean=True)
    control_result = audit.run_scene(
        "--gfx", control_environment, width=EVIDENCE_SIZE[0],
        height=EVIDENCE_SIZE[1], frames=EVIDENCE_FRAMES[-1] + 1,
        shot_frame=EVIDENCE_FRAMES[-1], screenshot_dir=control_directory,
        timeout=180, check=True, extra_args=("--gfx-editor",))
    control_log = audit.strip_ansi(control_result.stdout or "")
    (control_directory / "renderer.log").write_text(control_log)
    if GL_ERROR.search(control_log):
        raise RuntimeError("rejected-evidence control: GL invalid operation")
    control_sources = {}
    for groups in strict_records(
            control_log, "HDRDUMP_SOURCE:", HDR_SOURCE_RE,
            "rejected-evidence-control"):
        frame = int(groups[0])
        if frame in control_sources or groups[1] != "ssr" \
                or int(groups[2]) == 0 or int(groups[3]) == 0:
            raise RuntimeError(
                f"control HDR source malformed frame {frame}")
        control_sources[frame] = groups
    control_hdr = {}
    for index, frame in enumerate(EVIDENCE_ACCEPTED):
        if not control_paths[index].is_file():
            raise RuntimeError(f"control HDR frame {frame} missing")
        control = read_rejected_evidence_hdr(
            control_paths[index], f"control HDR frame {frame}")
        clean_magenta = magenta_fraction(control)
        if clean_magenta > EVIDENCE_MAX_MAGENTA:
            raise RuntimeError(
                f"control HDR frame {frame} contains magenta "
                f"({clean_magenta:.4f})")
        control_hdr[frame] = control
    if set(control_sources) != set(EVIDENCE_ACCEPTED):
        raise RuntimeError(
            f"control HDR sources {sorted(control_sources)}")
    scene_delta = np.abs(
        control_hdr[EVIDENCE_ACCEPTED[0]][..., :3].astype(np.float32)
        - control_hdr[EVIDENCE_ACCEPTED[1]][..., :3].astype(np.float32))
    scene_mean = float(scene_delta.mean())
    if scene_mean < EVIDENCE_MIN_SCENE_DIFF_MEAN:
        raise RuntimeError(
            f"control accepted frames did not change scene ({scene_mean})")

    hdr = {}
    for frame in EVIDENCE_ACCEPTED:
        path = directory / f"hdr_{frame}.bin"
        image = read_rejected_evidence_hdr(path, f"HDR frame {frame}")
        if not hdr_byte_identical(image, control_hdr[frame]):
            delta = np.abs(
                image[..., :3].astype(np.float32)
                - control_hdr[frame][..., :3].astype(np.float32))
            raise RuntimeError(
                f"HDR frame {frame} differs from clean reference "
                f"(mean={float(delta.mean()):.6f})")
        hdr[frame] = image
    for frame in EVIDENCE_FRAMES:
        path = hdr_paths[EVIDENCE_FRAMES.index(frame)]
        if frame not in EVIDENCE_ACCEPTED and path.exists():
            raise RuntimeError(
                f"HDRDUMP rejected frame {frame} wrote {path}")

    rt_files = sorted(path.name for path in directory.glob("ssr_*.gxrt"))
    expected_rt = sorted(f"ssr_{frame:06d}.gxrt"
                         for frame in EVIDENCE_ACCEPTED)
    if rt_files != expected_rt:
        raise RuntimeError(
            f"rejected-evidence: RT view files {rt_files} != {expected_rt}")
    for frame in EVIDENCE_ACCEPTED:
        image = read_rt(directory / f"ssr_{frame:06d}.gxrt")
        if not np.array_equal(image, maps[frame]):
            raise RuntimeError(
                f"frame {frame}: RT view dump and raw map dump disagree")

    single_directory = run / "rejected-evidence-single"
    single_directory.mkdir()
    single_path = single_directory / "hdr_single.bin"
    single_environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_SSR": "1",
        "GX_T_TAA": "0",
        "GX_T_FXAA": "0",
        "GX_T_SSAO": "0",
        "GX_T_BLOOM": "0",
        "GX_SSR_HDR": "1",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_T_HIZ_SKIP_FRAME": "20",
        "GX_T_HDRDUMP": "1",
        "GX_HDRDUMP_RT": "ssr",
        "GX_HDRDUMP_FRAME": "20",
        "GX_HDRDUMP_PATH": str(single_path),
    }, clean=True)
    single_result = audit.run_scene(
        "--gfx", single_environment, width=EVIDENCE_SIZE[0],
        height=EVIDENCE_SIZE[1], frames=22, shot_frame=21,
        screenshot_dir=single_directory, timeout=120, check=True,
        extra_args=("--gfx-editor",))
    single_log = audit.strip_ansi(single_result.stdout or "")
    (single_directory / "renderer.log").write_text(single_log)
    if GL_ERROR.search(single_log):
        raise RuntimeError("single HDR reject: GL invalid operation")
    validate_single_hdr_reject(single_log)
    if single_path.exists() or list(single_directory.glob("*.bin")):
        raise RuntimeError("single HDR selector wrote a rejected frame")

    return {
        "warm": EVIDENCE_ACCEPTED[0],
        "recovered": EVIDENCE_ACCEPTED[1],
        "rejected": EVIDENCE_REJECTED,
        "raw": len(maps),
        "hdr": len(hdr),
        "rt": len(expected_rt),
        "rejects": len(parsed["rejected_frames"]) * 2 + 1,
        "scene_diff": scene_mean,
    }
COMP_SUCCESS = (1, 1, 1, 1, 0, 0, 0)


def require_composite_tuple(tag, record, expected):
    actual = (record["accepted"], record["draw"], record["valid"],
              record["map"], record["rejects"], record["glerr"],
              record["pending"])
    if actual != expected:
        raise RuntimeError(
            f"{tag}: composite tuple {actual} != {expected}: {record}")


def require_composite_applied(tag, trace):
    if (trace["applied_enabled"] != 1
            or trace["applied_src"] != 770
            or trace["applied_dst"] != 771
            or trace["applied_srcA"] != 770
            or trace["applied_dstA"] != 771
            or trace["applied_eq"] != 32774
            or trace["applied_eqA"] != 32774 or trace["match"] != 1):
        raise RuntimeError(f"{tag}: composite blend ADD/factors/restore invalid {trace}")


def hdr_byte_identical(left, right):
    return (left.dtype == right.dtype and left.shape == right.shape
            and left.tobytes() == right.tobytes())


def composite_delta(tag, left, right):
    delta = np.abs(left[..., :3] - right[..., :3])
    mean = float(delta.mean())
    changed = float((delta.max(axis=2) > COMP_DIFF_PIXEL).mean())
    return mean, changed, float(delta.max())


#ai: GX-I364 — composite acceptance, ADD forcing, and exact blend restore witness.
def check_composite_acceptance(run):
    base, base_out, _, _, base_comp, base_blend = composite_capture(
        run, "comp_base", {})
    require_composite_tuple("comp_base", base_comp, COMP_SUCCESS)
    require_composite_applied("comp_base", base_blend)
    seed, seed_out, _, _, seed_comp, seed_blend = composite_capture(
        run, "comp_seed", {"GX_T_SSR_COMP_BLEND_SEED": "1"})
    require_composite_tuple("comp_seed", seed_comp, COMP_SUCCESS)
    require_composite_applied("comp_seed", seed_blend)
    if (seed_blend["restored_enabled"], seed_blend["restored_src"],
            seed_blend["restored_dst"], seed_blend["restored_srcA"],
            seed_blend["restored_dstA"], seed_blend["restored_eq"],
            seed_blend["restored_eqA"]) != (1, 770, 771, 770, 771, 32779, 32778):
        raise RuntimeError(f"comp_seed: seeded state not restored {seed_blend}")
    inherit, inherit_out, _, _, inherit_comp, inherit_blend = \
        composite_capture(
            run, "comp_inherit", {"GX_T_BLEND_INHERIT": "1"})
    require_composite_tuple("comp_inherit", inherit_comp, COMP_SUCCESS)
    require_composite_applied("comp_inherit", inherit_blend)
    if (inherit_blend["restored_enabled"], inherit_blend["restored_src"],
            inherit_blend["restored_dst"], inherit_blend["restored_srcA"],
            inherit_blend["restored_dstA"], inherit_blend["restored_eq"],
            inherit_blend["restored_eqA"]) != (1, 770, 1, 771, 0, 32778, 32779):
        raise RuntimeError(
            f"comp_inherit: inherited state not restored {inherit_blend}")
    drop_hdr, drop_out, drop_comp_all, _, drop_comp, drop_blend = \
        composite_capture(
            run, "comp_drop",
            {"GX_T_SSR_COMP_DRAW_REJECT_FRAME": str(COMPOSITE_FRAME)},
            expect_hdr=False)
    if drop_hdr is not None:
        raise RuntimeError("comp_drop: unexpected HDR payload")
    require_composite_tuple("comp_drop", drop_comp, (0, 0, 1, 1, 0, 0, 0))
    if drop_comp_all.get(COMPOSITE_FRAME - 1, {}).get("draw") != 1:
        raise RuntimeError("comp_drop: frame-30 drop affected earlier frame")
    require_composite_applied("comp_drop", drop_blend)
    error_hdr, error_out, _, _, error_comp, error_blend = composite_capture(
        run, "comp_error",
        {"GX_T_SSR_COMP_ERROR_FRAME": str(COMPOSITE_FRAME)},
        expect_hdr=False)
    if error_hdr is not None:
        raise RuntimeError("comp_error: unexpected HDR payload")
    require_composite_tuple("comp_error", error_comp, (0, 1, 1, 1, 0, 1282, 0))
    require_composite_applied("comp_error", error_blend)
    setup_hdr, setup_out, _, _, setup_comp, setup_blend = composite_capture(
        run, "comp_setup_error",
        {"GX_T_SSR_COMP_SETUP_ERROR_FRAME": str(COMPOSITE_FRAME)},
        expect_hdr=False)
    if setup_hdr is not None:
        raise RuntimeError("comp_setup_error: unexpected HDR payload")
    require_composite_tuple("comp_setup_error", setup_comp, (0, 0, 1, 1, 0, 1282, 0))
    require_composite_applied("comp_setup_error", setup_blend)
    batch_hdr, batch_out, batch_all, _, batch_comp, batch_blend = \
        composite_capture(
            run, "comp_batch_reject",
            {"GX_T_SSR_COMP_BATCH_REJECT_FRAME": str(COMPOSITE_FRAME)},
            expect_hdr=False)
    if batch_hdr is not None:
        raise RuntimeError("comp_batch_reject: unexpected HDR payload")
    require_composite_tuple("comp_batch_reject", batch_comp, (0, 0, 1, 1, 0, 0, 0))
    if batch_all.get(COMPOSITE_FRAME - 1, {}).get("draw") != 1:
        raise RuntimeError("comp_batch_reject: drop affected earlier frame")
    require_composite_applied("comp_batch_reject", batch_blend)
    pending_hdr, pending_out, _, _, pending_comp, pending_blend = \
        composite_capture(
            run, "comp_pending_error",
            {"GX_VALIDATE": "1",
             "GX_T_SSR_COMP_PENDING_ERROR_FRAME": str(COMPOSITE_FRAME)},
            expect_hdr=False)
    if pending_hdr is not None:
        raise RuntimeError("comp_pending_error: unexpected HDR payload")
    require_composite_tuple("comp_pending_error", pending_comp,
                            (0, 1, 1, 1, 0, 0, 1))
    require_composite_applied("comp_pending_error", pending_blend)
    for label, image in (("seed", seed), ("inherit", inherit)):
        if not hdr_byte_identical(base, image):
            mean, changed, _ = composite_delta(label, base, image)
            raise RuntimeError(
                f"comp_{label}: resolved HDR bytes changed "
                f"(mean={mean:.6f} changed={changed:.4%})")
    for label, image in (("error", error_out), ("pending", pending_out)):
        if not hdr_byte_identical(base_out, image):
            mean, changed, _ = composite_delta(label, base_out, image)
            raise RuntimeError(
                f"comp_{label}: final canvas bytes changed "
                f"(mean={mean:.6f} changed={changed:.4%})")
    for label, image in (("setup", setup_out), ("batch", batch_out)):
        if not hdr_byte_identical(drop_out, image):
            mean, changed, _ = composite_delta(label, drop_out, image)
            raise RuntimeError(
                f"comp_{label}: skipped draw final canvas differs from "
                f"drop (mean={mean:.6f} changed={changed:.4%})")
    mean, changed, maximum = composite_delta("drop", base_out, drop_out)
    if mean < COMP_MIN_DIFF_MEAN or changed < COMP_MIN_DIFF_CHANGED:
        raise RuntimeError(
            "comp_drop: dropped composite still matched final canvas "
            f"(mean={mean:.6f} changed={changed:.4%} max={maximum:.6f})")
    return {
        "drop_mean": mean,
        "drop_changed": changed,
        "drop_max": maximum,
        "seed_eq": seed_blend["restored_eq"],
        "inherit_alpha": (inherit_blend["restored_srcA"],
                          inherit_blend["restored_dstA"]),
        "error_gl": error_comp["glerr"],
        "setup_gl": setup_comp["glerr"],
        "pending_err": pending_comp["pending"],
    }

def check_bounce_budget(run):
    neg_preset = route_capture(
        run, "bounds_preset_neg",
        bounce_document({"maxBounces": -5}), debug=BOUNCE_DEBUG)
    neg_hook = route_capture(
        run, "bounds_hook_neg", bounce_document({}),
        debug=BOUNCE_DEBUG, bounces=-5)
    neg = bounce_metrics(neg_preset, "preset negative maxBounces")
    require_bounce_limit(neg, 0, "preset negative maxBounces")
    if np.any(neg["final"] != 0):
        raise RuntimeError("negative maxBounces left a non-primary bounce")
    if float(neg["ratio"].max()) <= 0.05:
        raise RuntimeError("negative maxBounces skipped the primary march")
    if not np.array_equal(neg_preset, neg_hook):
        raise RuntimeError(
            "GX_SSR_BOUNCES negative control diverged from clamped preset")

    neg_first = route_capture(
        run, "bounds_preset_neg_first",
        bounce_document({"maxBounces": -5}), debug=36)
    require_finite_map("negative maxBounces first-hit map", neg_first)
    hit_mask = neg_first[..., 3] == 1.0
    hit_count = int(hit_mask.sum())
    if hit_count < BOUNCE_MIN_ACTIVE:
        raise RuntimeError(
            f"negative maxBounces left firstMr uninitialized ({hit_count})")
    if np.any(neg_first[hit_mask, 0] < 0.0) \
            or np.any(neg_first[hit_mask, 0] > 1.0) \
            or np.any(neg_first[hit_mask, 1] < 0.0) \
            or np.any(neg_first[hit_mask, 1] > 1.0):
        raise RuntimeError("negative maxBounces first-hit UVs out of range")
    if np.any(neg_first[hit_mask, 2] <= 0.0) \
            or np.any(neg_first[hit_mask, 2] > 0.5):
        raise RuntimeError("negative maxBounces first-hit depth invalid")

    high_preset = route_capture(
        run, "bounds_preset_high",
        bounce_document({"maxBounces": 999}), debug=BOUNCE_DEBUG)
    high_hook = route_capture(
        run, "bounds_hook_high", bounce_document({}),
        debug=BOUNCE_DEBUG, bounces=4294967295)
    high = bounce_metrics(high_preset, "preset high maxBounces")
    require_bounce_limit(high, BOUNCE_LIMIT, "preset high maxBounces")
    if int(high["final"].max()) != BOUNCE_LIMIT:
        raise RuntimeError("high maxBounces did not reach the capped chain")
    if not np.array_equal(high_preset, high_hook):
        raise RuntimeError(
            "GX_SSR_BOUNCES high control diverged from clamped preset")

    cum_near_map = route_capture(
        run, "bounds_cumulative_near",
        bounce_document({"maxDistance": 4.0}),
        debug=BOUNCE_DEBUG, bounces=2)
    cum_far_map = route_capture(
        run, "bounds_cumulative_far",
        bounce_document({"maxDistance": 100.0}),
        debug=BOUNCE_DEBUG, bounces=2)
    cum_near = bounce_metrics(cum_near_map, "cumulative near budget")
    cum_far = bounce_metrics(cum_far_map, "cumulative far budget")
    for label, metrics in (("cumulative near budget", cum_near),
                           ("cumulative far budget", cum_far)):
        require_bounce_limit(metrics, 2, label)
        if int(metrics["final"].max()) != 2:
            raise RuntimeError(f"{label}: second bounce did not run")
    near_sat = int(((cum_near["ratio"] >= 0.99)
                    & (cum_near["final"] >= 1)).sum())
    if near_sat < BOUNCE_MIN_ACTIVE:
        raise RuntimeError(
            f"cumulative near budget never exhausted after a hit ({near_sat})")
    if float(cum_far["ratio"].max()) >= 0.5:
        raise RuntimeError(
            "cumulative far budget unexpectedly exhausted "
            f"({float(cum_far['ratio'].max()):.6f})")
    if int((cum_far["ratio"] >= 0.99).sum()) != 0:
        raise RuntimeError("cumulative far budget exhausted at 0.99")
    near_hits = bounce_hit_metrics(route_capture(
        run, "bounds_cumulative_hits_near",
        bounce_document({"maxDistance": 4.0}),
        debug=41, bounces=2), "cumulative near hits")
    far_hits = bounce_hit_metrics(route_capture(
        run, "bounds_cumulative_hits_far",
        bounce_document({"maxDistance": 100.0}),
        debug=41, bounces=2), "cumulative far hits")
    near_multi = int((near_hits["hits"] >= 2).sum())
    far_multi = int((far_hits["hits"] >= 2).sum())
    if far_multi < 2000 or near_multi < 500:
        raise RuntimeError(
            f"multi-bounce geometry hits missing (near {near_multi}, "
            f"far {far_multi})")
    if near_multi > 1200 or near_multi * 2 >= far_multi:
        raise RuntimeError(
            "cumulative budget did not restrict later geometry hits "
            f"(near {near_multi}, far {far_multi})")
    near_three_hits = bounce_hit_metrics(route_capture(
        run, "bounds_cumulative_hits_near3",
        bounce_document({"maxDistance": 2.0}),
        debug=41, bounces=2), "cumulative third-hit near")
    near_three = int((near_three_hits["hits"] >= 3).sum())
    far_three = int((far_hits["hits"] >= 3).sum())
    if near_three != 0:
        raise RuntimeError(
            f"cumulative budget retained {near_three} third geometry hits")
    if far_three < 20:
        raise RuntimeError(
            f"far fixture missing third geometry hits ({far_three})")

    md_neg = route_capture(
        run, "bounds_maxdist_neg",
        bounce_document({"maxDistance": -10.0}), debug=BOUNCE_DEBUG)
    md_floor = route_capture(
        run, "bounds_maxdist_floor",
        bounce_document({"maxDistance": 1.0}), debug=BOUNCE_DEBUG)
    md_neg_metrics = bounce_metrics(md_neg, "negative maxDistance")
    require_bounce_limit(md_neg_metrics, 1, "negative maxDistance")
    if float(md_neg_metrics["ratio"].max()) < 0.99:
        raise RuntimeError("negative maxDistance did not saturate at the floor")
    if not np.array_equal(md_neg, md_floor):
        raise RuntimeError("negative maxDistance did not clamp to the floor")
    md_high = route_capture(
        run, "bounds_maxdist_high",
        bounce_document({"maxDistance": 9999.0}), debug=BOUNCE_DEBUG)
    md_max = route_capture(
        run, "bounds_maxdist_max",
        bounce_document({"maxDistance": 200.0}), debug=BOUNCE_DEBUG)
    bounce_metrics(md_high, "high maxDistance")
    if not np.array_equal(md_high, md_max):
        raise RuntimeError("high maxDistance did not clamp to the ceiling")

    atten_neg = route_capture(
        run, "bounds_atten_neg",
        bounce_document({"bounceAtten": -5.0}), debug=0, bounces=1)
    atten_zero = route_capture(
        run, "bounds_atten_zero",
        bounce_document({"bounceAtten": 0.0}), debug=0, bounces=1)
    atten_high = route_capture(
        run, "bounds_atten_high",
        bounce_document({"bounceAtten": 99.0}), debug=0, bounces=1)
    atten_one = route_capture(
        run, "bounds_atten_one",
        bounce_document({"bounceAtten": 1.0}), debug=0, bounces=1)
    for label, image in (
            ("negative bounceAtten", atten_neg),
            ("zero bounceAtten", atten_zero),
            ("high bounceAtten", atten_high),
            ("one bounceAtten", atten_one)):
        require_finite_map(label, image)
    neg_delta = np.abs(atten_neg - atten_zero)
    if float(neg_delta.max()) > 5.0e-3 \
            or float(neg_delta.mean()) > 1.0e-5:
        raise RuntimeError("negative bounceAtten was not clamped to zero")
    high_delta = np.abs(atten_high - atten_one)
    if float(high_delta.max()) > 5.0e-3 \
            or float(high_delta.mean()) > 1.0e-5:
        raise RuntimeError("high bounceAtten was not clamped to one")
    control_delta = np.abs(atten_zero - atten_one)
    if float(control_delta.max()) < 1.0e-2:
        raise RuntimeError("bounceAtten control did not change the bounce")

    show_neg = bounce_metrics(showcase_capture(
        run, "bounds_showcase_neg", bounces=-5),
        "showcase negative bounces")
    require_bounce_limit(show_neg, 0, "showcase negative bounces")
    if np.any(show_neg["final"] != 0):
        raise RuntimeError("GX_T_BOUNCES negative left a non-primary bounce")
    if float(show_neg["ratio"].max()) <= 0.01:
        raise RuntimeError("GX_T_BOUNCES negative skipped the primary march")
    show_high = bounce_metrics(showcase_capture(
        run, "bounds_showcase_high", bounces=4294967295),
        "showcase high bounces")
    require_bounce_limit(show_high, BOUNCE_LIMIT, "showcase high bounces")
    if int(show_high["final"].max()) < 2:
        raise RuntimeError("GX_T_BOUNCES high did not run secondary bounce")
    show_md_map = showcase_capture(
        run, "bounds_showcase_maxdist", max_distance=-5)
    show_md = bounce_metrics(show_md_map, "showcase negative max distance")
    require_bounce_limit(show_md, 1, "showcase negative max distance")
    show_md_floor = showcase_capture(
        run, "bounds_showcase_maxdist_floor", max_distance=1.0)
    if float(show_md["ratio"].max()) < 0.99:
        raise RuntimeError("GX_T_MAXDIST negative did not saturate at the floor")
    if not np.array_equal(show_md_map, show_md_floor):
        raise RuntimeError("GX_T_MAXDIST negative did not clamp to the floor")

    neg_saved = preset_roundtrip(
        run, "bounds_roundtrip_neg",
        {"maxBounces": -5, "bounceAtten": -2.0, "maxDistance": -10.0})
    high_saved = preset_roundtrip(
        run, "bounds_roundtrip_high",
        {"maxBounces": 999, "bounceAtten": 99.0, "maxDistance": 9999.0})
    default_saved = preset_roundtrip(run, "bounds_roundtrip_default", None)
    neg_ssr = neg_saved.get("ssr", {})
    high_ssr = high_saved.get("ssr", {})
    default_ssr = default_saved.get("ssr", {})
    if neg_ssr.get("maxBounces") != 0 \
            or neg_ssr.get("bounceAtten") != 0.0 \
            or neg_ssr.get("maxDistance") != 1.0:
        raise RuntimeError(f"negative preset did not normalize: {neg_ssr}")
    if high_ssr.get("maxBounces") != 3 \
            or high_ssr.get("bounceAtten") != 1.0 \
            or high_ssr.get("maxDistance") != 200.0:
        raise RuntimeError(f"high preset did not normalize: {high_ssr}")
    if default_ssr.get("maxBounces") != 1 \
            or abs(float(default_ssr.get("bounceAtten", -1.0)) - 0.4) > 1e-4 \
            or default_ssr.get("maxDistance") != 100.0:
        raise RuntimeError(f"default preset values changed: {default_ssr}")

    return {
        "negative_ratio": float(neg["ratio"].max()),
        "high_ratio": float(high["ratio"].max()),
        "near_sat": near_sat,
        "near_multi": near_multi,
        "far_multi": far_multi,
        "near_three": near_three,
        "far_three": far_three,
        "far_ratio": float(cum_far["ratio"].max()),
        "showcase_high_ratio": float(show_high["ratio"].max()),
    }


def checks(out):
    out.mkdir(parents=True, exist_ok=True)
    with audit.scratch_run("ssr_hiz_route", root=out) as run, \
            audit.settings_preserved():
        even, _ = hiz_case(run, 256, 192)
        odd, _ = hiz_case(run, 255, 191)
        isolated, isolate_log = hiz_case(run, 256, 192, scratch=False,
                                          validate=False)
        feedback, feedback_log = hiz_case(run, 256, 192, scratch=False,
                                          feedback=True, validate=False)
        if len(isolated) != len(feedback):
            raise RuntimeError("isolated/feedback Hi-Z level count differs")
        for level, (new_level, old_level) in enumerate(zip(isolated, feedback)):
            difference = np.abs(new_level - old_level)
            if difference.max() > 1e-6:
                raise RuntimeError(
                    f"Hi-Z isolation changed level {level}: "
                    f"max {difference.max():.9g}")
        if "HIZ_ISOLATE: feedback=0" not in isolate_log:
            raise RuntimeError("default Hi-Z isolation trace missing")
        if "HIZ_ISOLATE: feedback=1" not in feedback_log:
            raise RuntimeError("feedback A/B trace missing")
        route = check_routes(run)
        admission = check_build_admission(run)
        self_hit = check_self_hit_admission(run)
        bounds = check_bounce_budget(run)
        composite = check_composite_acceptance(run)
        evidence = check_rejected_evidence(run)
        early_hdr = check_hdr_early_reject(run)
        showcase_view = check_showcase_ssr_view(run)
    print(f"Hi-Z even levels={len(even)} odd levels={len(odd)} "
          f"isolated_levels={len(isolated)} feedback=exact")
    print(f"SSR build admission arms={admission} skipped/rejected never "
          f"march or composite; inspector=1/0")
    print("SSR composite acceptance "
          f"drop_mean={composite['drop_mean']:.6f} "
          f"drop_changed={composite['drop_changed']:.4f} "
          f"drop_max={composite['drop_max']:.4f} "
          f"seed_eq={composite['seed_eq']} "
          f"inherit_alpha={composite['inherit_alpha'][0]}/"
          f"{composite['inherit_alpha'][1]} "
          f"error_gl={composite['error_gl']} "
          f"setup_gl={composite['setup_gl']} "
          f"pending_err={composite['pending_err']}")
    print("SSR rejected evidence "
          f"warm={evidence['warm']} rejected={evidence['rejected']} "
          f"recovered={evidence['recovered']} raw={evidence['raw']} "
          f"hdr={evidence['hdr']} rt={evidence['rt']} "
          f"rejects={evidence['rejects']} "
          f"scene_diff={evidence['scene_diff']:.6f}")
    print("SSR HDR selector early-frame reject "
          f"single={early_hdr['single']} multi={early_hdr['multi']} "
          f"implicit={early_hdr['implicit']} "
          f"write-fail={early_hdr['write_fail']} stale=closed")
    print("SSR showcase view4 "
          f"mean={showcase_view['valid_mean']:.3f} "
          f"changed={showcase_view['valid_changed']:.3f} skip=closed")
    print("SSR routes "
          f"geometry={route['geometry']:.4f} sky={route['sky']:.4f} "
          f"env={route['environment']:.4f}")
    print("SSR bounces "
          f"b0={route['bounce0']:.4f} b1={route['bounce1']:.4f} "
          f"early_white={route['early_white']:.4f} "
          f"secondary_self={route['secondary_self']:.6f} "
          f"pinned_self={route['pinned_self']:.6f} "
          f"self_ratio={route['self_ratio']:.3f}")
    print(f"SSR self A/B mean={route['self_mean']:.6f} "
          f"changed={route['self_changed']:.6f}")
    print(f"SSR on/off mean={route['mean_delta']:.3f} "
          f"changed={route['changed']:.2%}")
    print("SSR self-hit admission " + " ".join(
        f"{label}={value['hits']}/ratio{value['max_final_ratio']:.3f}"
        if label != "convex_sphere" else
        f"{label}={value['hits']}"
        for label, value in self_hit.items()))
    print("SSR bounce bounds "
          f"negative_ratio={bounds['negative_ratio']:.3f} "
          f"high_ratio={bounds['high_ratio']:.3f} "
          f"near_sat={bounds['near_sat']} "
          f"near_multi={bounds['near_multi']} "
          f"far_multi={bounds['far_multi']} "
          f"near_three={bounds['near_three']} "
          f"far_three={bounds['far_three']} "
          f"far_ratio={bounds['far_ratio']:.3f} "
          f"showcase_ratio={bounds['showcase_high_ratio']:.3f}")


def main():
    out = audit.SCRATCH / "ssr_hiz_route"
    try:
        checks(out)
    except Exception as exc:
        print(f"SSR-HIZ-ROUTE: FAIL — {exc}")
        return 1
    print("SSR-HIZ-ROUTE: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
