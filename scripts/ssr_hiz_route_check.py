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
    build = {}
    for match in re.finditer(
            r"HIZ_BUILD: frame=(\d+) fresh=(\d) levels=(\d+)", log):
        build[int(match.group(1))] = int(match.group(2))
    march = {}
    for match in re.finditer(
            r"SSR_MARCH: frame=(\d+) accepted=(\d) fresh=(\d)", log):
        march[int(match.group(1))] = int(match.group(2))
    comp = {int(match.group(1)) for match in re.finditer(
        r"SSR_COMP: frame=(\d+)", log)}
    return build, march, comp, log


def check_build_admission(run):
    arms = {
        "skip": {"GX_T_HIZ_SKIP_FRAME": "20"},
        "fail-level": {"GX_T_HIZ_FAIL_LEVEL": "2",
                       "GX_T_HIZ_FAIL_FRAME": "20"},
        "march-fail": {"GX_T_SSR_MARCH_FAIL_FRAME": "20"},
    }
    for tag, extra in arms.items():
        build, march, comp, log = build_admission_case(run, tag, extra)
        for frame in (19, 21):
            if build.get(frame) != 1:
                raise RuntimeError(
                    f"{tag}: frame {frame} build not fresh")
            if march.get(frame) != 1:
                raise RuntimeError(
                    f"{tag}: frame {frame} march not accepted")
            if frame not in comp:
                raise RuntimeError(
                    f"{tag}: frame {frame} composite not admitted")
        if march.get(20) != 0:
            raise RuntimeError(f"{tag}: frame 20 march was accepted")
        if 20 in comp:
            raise RuntimeError(f"{tag}: frame 20 composite accepted the map")
        if tag == "march-fail":
            if build.get(20) != 1:
                raise RuntimeError(
                    "march-fail: build should stay fresh at frame 20")
        elif build.get(20) != 0:
            raise RuntimeError(f"{tag}: frame 20 build was published")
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
    print(f"Hi-Z even levels={len(even)} odd levels={len(odd)} "
          f"isolated_levels={len(isolated)} feedback=exact")
    print(f"SSR build admission arms={admission} skipped/rejected never "
          f"march or composite; inspector=1/0")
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
