#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I200 — calm-water object-reflection pin. The water surface samples the
#   dynamic cubemap; the fixture's single emissive cube is the only object, so
#   removing it must remove the mirrored band while open water and sky stay
#   unchanged. The gate also proves the current cube route and that the absent
#   arm is dark, so a body crop or a fallback sky route cannot satisfy it.

import json
import re
import struct
import sys
from pathlib import Path

import numpy as np
from PIL import Image

import audit_common as audit
import water_refraction_check as water_recipe


BIN = audit.BIN
WIDTH, HEIGHT = 1024, 768
FRAMES, SHOT_FRAME = 31, 30
SSR_FRAME = 30
SSR_ALPHA_EPS = 1.0e-6
SSR_MISS_RGB_MAX = 1.0e-5
SSR_RGB_HIT_MIN = 1.0e-4
SSR_HIT_PIXELS_MIN = 5000
SSR_HIT_ROI_MIN = 5000
SSR_HIT_ROI_FRACTION_MIN = 0.30
SSR_HIT_RADIANCE_MIN = 0.05
SSR_HDR_DELTA_MAX = 1.0e-5
SSR_HDR_HIT_DELTA_MIN = 1.0e-3
SSR_HDR_HIT_PIXELS_MIN = 500
SSR_PROP_HITS_MIN = 500
SSR_SHORE_HITS_MIN = 5000
SSR_LOW_PROP_ROI = ((300, 390), (400, 620))
SSR_SHORE_ROI = ((100, 500), (250, 620))
SSR_PROP_CONTROL_ROIS = {
    "top": ((0, 100), (0, WIDTH)),
    "left": ((0, HEIGHT), (0, 200)),
    "right": ((0, HEIGHT), (800, WIDTH)),
    "bottom": ((500, HEIGHT), (0, WIDTH)),
}
SSR_PANELS = {
    "GX_GFX_PANEL_SCENE": "0",
    "GX_GFX_PANEL_INSPECTOR": "0",
    "GX_GFX_PANEL_LABS": "0",
    "GX_GFX_PANEL_ASSET": "0",
    "GX_GFX_PANEL_FOOTER": "0",
}
#ai: fixed fixture geometry — the cube body ends near row 448 at this camera;
#    the ROI starts below it so only the mirrored band is measured.
BODY_ROI = ((160, 340), (350, 660))
OBJECT_ROI = ((460, 640), (350, 660))
CONTROL_ROIS = {
    "open-left": ((460, 640), (80, 300)),
    "open-right": ((460, 640), (720, 940)),
    "sky-top": ((0, 60), (0, WIDTH)),
}
SSR_HIT_ROI = OBJECT_ROI
SSR_CONTROL_ROIS = CONTROL_ROIS
OBJECT_MEAN_MIN = 8.0
OBJECT_FRAC_MIN = 0.5
CONTROL_MEAN_MAX = 1.0
REFLECTION_RED_MIN = 50.0
REFLECTION_BODY_RATIO = 0.9
ABSENT_MEAN_MAX = 30.0
REPEAT_DRIFT_MAX = 2.0


def capture(root, absent):
    tag = "absent" if absent else "present"
    directory = root / tag
    directory.mkdir(parents=True, exist_ok=True)
    for old in directory.glob("gXss_*.png"):
        old.unlink()
    env = audit.scene_env({
        "GX_NO_AE": "1",
        "GX_NOON": "0",
        "GX_T_SSR": "0",
        "GX_T_HUD": "0",
        "GX_T_WATER_FIXTURE": "2",
        "GX_T_WATER_SKY_TRACE": "1",
        "GX_FIXED_DT": "0.0166666667",
    }, clean=True)
    if absent:
        env["GX_T_MODEL_UNLOAD_FRAME"] = "20"
    result = audit.run_scene(
        "--showcase-water", env, width=WIDTH, height=HEIGHT, fps=None,
        frames=FRAMES, shot_frame=SHOT_FRAME, screenshot_dir=directory,
        timeout=180, check=False, extra_args=("--seed", "1337"))
    log = audit.strip_ansi(result.stdout or "")
    if result.returncode != 0 or "[ ERROR ]" in log or "GL_DEBUG [HIGH]" in log:
        raise RuntimeError(f"{tag}: engine/GL error (exit {result.returncode})")
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: no screenshot produced")
    frame = np.asarray(Image.open(shot).convert("RGB"), dtype=np.float32)
    if frame.shape[:2] != (HEIGHT, WIDTH):
        raise RuntimeError(
            f"{tag}: capture extent {frame.shape[1]}x{frame.shape[0]}")
    if not np.isfinite(frame).all():
        raise RuntimeError(f"{tag}: non-finite pixels")
    return frame, log


def stats(diff, roi):
    (row0, row1), (col0, col1) = roi
    region = diff[row0:row1, col0:col1]
    return float(region.mean()), float((region > 2.0).mean())


def last_route(log):
    routes = re.findall(r"WATER_SKY:.* route=(\w+)", log)
    return routes[-1] if routes else None


def read_ssr_map(path):
    data = Path(path).read_bytes()
    if len(data) < 16 or data[:8] != b"SSRMAP01":
        raise RuntimeError("invalid SSR map dump header")
    width, height = struct.unpack_from("<II", data, 8)
    if width == 0 or height == 0:
        raise RuntimeError(f"invalid SSR map dump extent {width}x{height}")
    if len(data) != 16 + width * height * 16:
        raise RuntimeError("invalid SSR map dump size")
    pixels = np.frombuffer(data, dtype="<f4", offset=16).reshape(
        height, width, 4)[::-1].copy()
    if not np.isfinite(pixels).all():
        raise RuntimeError("non-finite SSR map dump payload")
    return pixels


def read_hdr(path):
    data = Path(path).read_bytes()
    if len(data) < 20 or data[:8] != b"GXHDR1\x00\x00":
        raise RuntimeError("invalid HDR dump header")
    width, height, channels = struct.unpack_from("<III", data, 8)
    if width == 0 or height == 0 or channels != 4:
        raise RuntimeError(
            f"invalid HDR dump extent {width}x{height}x{channels}")
    if len(data) != 20 + width * height * channels * 4:
        raise RuntimeError("invalid HDR dump size")
    pixels = np.frombuffer(data, dtype="<f4", offset=20).reshape(
        height, width, channels)[::-1].copy()
    if not np.isfinite(pixels).all():
        raise RuntimeError("non-finite HDR dump payload")
    return pixels


#ai: GX-I364 — calm-water SSR arms compare pre/post HDR and native SSR map.
def capture_ssr(root, tag, present, dump_rt=None):
    directory = root / tag
    directory.mkdir(parents=True, exist_ok=True)
    for pattern in ("ssr_map.f32", "hdr.bin", "gXss_*.png"):
        for old in directory.glob(pattern):
            old.unlink()
    map_path = directory / "ssr_map.f32"
    hdr_path = directory / "hdr.bin"
    env = audit.scene_env({
        "GX_NO_AE": "1",
        "GX_NOON": "0",
        "GX_T_SSR": "1",
        "GX_T_HUD": "0",
        "GX_T_WATER_FIXTURE": "2",
        "GX_T_WATER_SKY_TRACE": "1",
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_SSR_MAP_STATS": "1",
        "GX_T_SSR_MAP_DUMP": str(map_path),
        "GX_T_HDRDUMP": "1",
        "GX_HDRDUMP_FRAME": str(SSR_FRAME),
        "GX_HDRDUMP_PATH": str(hdr_path),
    }, clean=True)
    for ambient in ("GX_HDRDUMP_RT", "GX_T_SSRDEBUG", "GX_SSR_DEBUG",
                    "GX_T_MODEL_UNLOAD_FRAME"):
        env.pop(ambient, None)
    if dump_rt:
        env["GX_HDRDUMP_RT"] = dump_rt
    if not present:
        env["GX_T_MODEL_UNLOAD_FRAME"] = "20"
    result = audit.run_scene(
        "--showcase-water", env, width=WIDTH, height=HEIGHT, fps=None,
        frames=FRAMES, shot_frame=SHOT_FRAME, screenshot_dir=directory,
        timeout=180, check=False, extra_args=("--seed", "1337"))
    log = audit.strip_ansi(result.stdout or "")
    if (result.returncode != 0 or "[ ERROR ]" in log
            or "GL_DEBUG [HIGH]" in log):
        raise RuntimeError(
            f"{tag}: engine/GL error (exit {result.returncode})")
    if f"SSR_MAP_STATS: frame={SSR_FRAME} " not in log:
        raise RuntimeError(f"{tag}: missing frame-{SSR_FRAME} SSR map stats")
    hdr_marker = (f"HDRDUMP path={hdr_path} "
                  f"size={WIDTH}x{HEIGHT} frame={SSR_FRAME}")
    if hdr_marker not in log:
        raise RuntimeError(f"{tag}: missing frame-{SSR_FRAME} HDR dump")
    pixels = read_ssr_map(map_path)
    hdr = read_hdr(hdr_path)
    if pixels.shape != (HEIGHT, WIDTH, 4):
        raise RuntimeError(f"{tag}: SSR map shape {pixels.shape}")
    if hdr.shape != (HEIGHT, WIDTH, 4):
        raise RuntimeError(f"{tag}: HDR dump shape {hdr.shape}")
    return hdr, pixels, log


def capture_ssr_prop(root, tag, models, displaced=False):
    directory = root / tag
    directory.mkdir(parents=True, exist_ok=True)
    document = water_recipe.scene()
    document["models"] = []
    document["state"]["ENABLE_SSR"] = True
    document["state"]["ENABLE_PROCEDURAL_SKY"] = True
    water = {
        "waveCount": 0,
        "waveAmplitudes": [0.0] * 6,
        "waveSteepness": [0.0] * 6,
        "automaticRipples": False,
        "normalMapStrength": 0.0,
        "proceduralNormalStrength": 0.0,
        "rippleHeightScale": 0.0,
    }
    if displaced:
        water.update({
            "waveCount": 1,
            "waveDirections": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
            "waveAmplitudes": [0.65, 0.0, 0.0, 0.0, 0.0, 0.0],
            "waveFrequencies": [1.5, 0.9, 1.1, 1.2, 0.7, 0.8],
            "waveSpeeds": [1.4, 0.2, 0.4, 0.25, 0.1, 0.2],
            "waveSteepness": [1.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        })
    document["water"].update(water)
    for pos, scale, rotation, tint in models:
        document["models"].append({
            "path": "resources/model/primitive/cube.glb",
            "params": {
                "pos": pos,
                "scale": scale,
                "rotation": rotation,
                "textVisible": False,
                "albedoTint": tint,
                "emissiveColor": tint,
                "emissiveFactor": 2.0,
            },
        })
    preset = directory / "input.json"
    preset.write_text(json.dumps(document))
    map_path = directory / "ssr_map.f32"
    env = audit.scene_env({
        **SSR_PANELS,
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_NO_AE": "1",
        "GX_T_SSR": "1",
        "GX_T_SSR_MAP_STATS": "1",
        "GX_T_SSR_MAP_DUMP": str(map_path),
    }, clean=True)
    for ambient in ("GX_HDRDUMP_RT", "GX_T_SSRDEBUG", "GX_SSR_DEBUG"):
        env.pop(ambient, None)
    result = audit.run_scene(
        "--gfx", env, width=WIDTH, height=HEIGHT, fps=None, frames=FRAMES,
        shot_frame=SHOT_FRAME, screenshot_dir=directory, timeout=180,
        check=False, extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    if (result.returncode != 0 or "[ ERROR ]" in log
            or "GL_DEBUG [HIGH]" in log):
        raise RuntimeError(
            f"{tag}: engine/GL error (exit {result.returncode})")
    if f"SSR_MAP_STATS: frame={SSR_FRAME} " not in log:
        raise RuntimeError(f"{tag}: missing frame-{SSR_FRAME} SSR map stats")
    pixels = read_ssr_map(map_path)
    if pixels.shape != (HEIGHT, WIDTH, 4):
        raise RuntimeError(f"{tag}: SSR map shape {pixels.shape}")
    return pixels


def evaluate_prop_hits(empty_pixels, low_pixels, shore_pixels,
                       low_roi=SSR_LOW_PROP_ROI,
                       shore_roi=SSR_SHORE_ROI,
                       control_rois=SSR_PROP_CONTROL_ROIS,
                       wave_pixels=None):
    metrics = {}
    errors = []
    masks = {}
    for name, pixels in (("empty", empty_pixels), ("low", low_pixels),
                         ("shore", shore_pixels)):
        _, _, hit = ssr_array_stats(pixels)
        masks[name] = hit
        metrics[name + "_total"] = int(hit.sum())
    metrics["empty"] = metrics["empty_total"]
    low_mask = roi_mask(low_pixels.shape, low_roi)
    shore_mask = roi_mask(shore_pixels.shape, shore_roi)
    metrics["low"] = int((masks["low"] & low_mask).sum())
    metrics["shore"] = int((masks["shore"] & shore_mask).sum())
    if metrics["empty_total"]:
        errors.append(
            "empty prop fixture has SSR false hits: "
            f"{metrics['empty_total']}")
    if wave_pixels is not None:
        _, _, wave_hit = ssr_array_stats(wave_pixels)
        metrics["wave_empty"] = int(wave_hit.sum())
        if metrics["wave_empty"]:
            errors.append(
                "empty displaced water has SSR false hits: "
                f"{metrics['wave_empty']}")
    if metrics["low"] < SSR_PROP_HITS_MIN:
        errors.append(
            f"low-profile prop SSR hits outside ROI: {metrics['low']}")
    if metrics["shore"] < SSR_SHORE_HITS_MIN:
        errors.append(
            f"shoreline SSR hits outside ROI: {metrics['shore']}")
    for name, roi in control_rois.items():
        control = roi_mask(low_pixels.shape, roi)
        low_count = int((masks["low"] & control).sum())
        shore_count = int((masks["shore"] & control).sum())
        metrics["control_" + name] = low_count + shore_count
        if low_count or shore_count:
            errors.append(
                f"prop SSR hits in clean control {name}: "
                f"low={low_count} shore={shore_count}")
    return metrics, errors


def hdr_delta(pre, post):
    if pre.ndim != 3 or pre.shape[2] != 4 or post.shape != pre.shape:
        raise RuntimeError("HDR capture shape mismatch")
    if not np.isfinite(pre).all() or not np.isfinite(post).all():
        raise RuntimeError("non-finite HDR capture payload")
    return np.abs(pre[..., :3] - post[..., :3]).max(axis=2)


def ssr_array_stats(pixels):
    if pixels.ndim != 3 or pixels.shape[2] != 4:
        raise RuntimeError("SSR map shape mismatch")
    if not np.isfinite(pixels).all():
        raise RuntimeError("non-finite SSR map payload")
    alpha = pixels[..., 3]
    rgb_mag = np.abs(pixels[..., :3]).max(axis=2)
    hit = (alpha > SSR_ALPHA_EPS) & (rgb_mag > SSR_RGB_HIT_MIN)
    return alpha, rgb_mag, hit


def roi_mask(shape, roi):
    (row0, row1), (col0, col1) = roi
    mask = np.zeros(shape[:2], dtype=bool)
    row0 = max(0, min(row0, shape[0]))
    row1 = max(0, min(row1, shape[0]))
    col0 = max(0, min(col0, shape[1]))
    col1 = max(0, min(col1, shape[1]))
    if row1 > row0 and col1 > col0:
        mask[row0:row1, col0:col1] = True
    return mask


def evaluate_empty_ssr(pixels, pre, post):
    if pre.shape[:2] != pixels.shape[:2] or pre.shape != post.shape:
        raise RuntimeError("SSR empty capture shape mismatch")
    alpha, rgb_mag, hit = ssr_array_stats(pixels)
    delta = hdr_delta(pre, post)
    changed = int((delta > SSR_HDR_DELTA_MAX).sum())
    metrics = {
        "alpha_max": float(np.abs(alpha).max()),
        "rgb_max": float(rgb_mag.max()),
        "hit_pixels": int(hit.sum()),
        "hdr_max": float(delta.max()),
        "hdr_changed": changed,
    }
    errors = []
    if metrics["alpha_max"] > SSR_ALPHA_EPS:
        errors.append(
            f"empty water SSR miss retains alpha {metrics['alpha_max']:.6f}")
    if metrics["rgb_max"] > SSR_MISS_RGB_MAX:
        errors.append(
            f"empty water SSR miss retains radiance {metrics['rgb_max']:.6f}")
    if changed:
        errors.append(
            "empty water SSR changed resolved HDR: "
            f"pixels={changed} max={metrics['hdr_max']:.6f}")
    return metrics, errors


def evaluate_hit_ssr(pixels, pre, post, hit_roi=None, control_rois=None):
    if pre.shape[:2] != pixels.shape[:2] or pre.shape != post.shape:
        raise RuntimeError("SSR hit capture shape mismatch")
    alpha, rgb_mag, hit = ssr_array_stats(pixels)
    delta = hdr_delta(pre, post)
    hit_pixels = int(hit.sum())
    miss = ~hit
    non_hit_alpha_max = float(np.abs(alpha[miss]).max()) if miss.any() else 0.0
    miss_rgb_max = float(rgb_mag[miss].max()) if miss.any() else 0.0
    hit_rgb_max = float(rgb_mag[hit].max()) if hit_pixels else 0.0
    miss_hdr_max = float(delta[miss].max()) if miss.any() else 0.0
    miss_hdr_changed = int((delta[miss] > SSR_HDR_DELTA_MAX).sum())
    hit_hdr_changed = int((delta[hit] > SSR_HDR_DELTA_MAX).sum())
    hit_hdr_max = float(delta[hit].max()) if hit_pixels else 0.0
    metrics = {
        "hit_pixels": hit_pixels,
        "hit_rgb_max": hit_rgb_max,
        "non_hit_alpha_max": non_hit_alpha_max,
        "non_hit_rgb_max": miss_rgb_max,
        "miss_hdr_max": miss_hdr_max,
        "miss_hdr_changed": miss_hdr_changed,
        "hit_hdr_changed": hit_hdr_changed,
        "hit_hdr_max": hit_hdr_max,
    }
    errors = []
    if hit_pixels < SSR_HIT_PIXELS_MIN:
        errors.append(
            f"SSR geometry hit witness too small: {hit_pixels} pixels")
    if hit_rgb_max < SSR_HIT_RADIANCE_MIN:
        errors.append(
            f"SSR geometry hit radiance too small: {hit_rgb_max:.6f}")
    if non_hit_alpha_max > SSR_ALPHA_EPS:
        errors.append(
            "SSR non-hit pixels retain alpha: "
            f"{non_hit_alpha_max:.6f}")
    if miss_rgb_max > SSR_MISS_RGB_MAX:
        errors.append(
            "SSR non-hit pixels retain radiance: "
            f"{miss_rgb_max:.6f}")
    if miss_hdr_changed:
        errors.append(
            "SSR miss changed resolved HDR: "
            f"pixels={miss_hdr_changed} max={miss_hdr_max:.6f}")
    if hit_hdr_changed < SSR_HDR_HIT_PIXELS_MIN:
        errors.append(
            f"resolved HDR too few hit changes: {hit_hdr_changed}")
    if hit_hdr_max < SSR_HDR_HIT_DELTA_MIN:
        errors.append(
            f"resolved HDR hit delta too small: {hit_hdr_max:.6f}")
    if hit_roi is not None:
        roi = roi_mask(pixels.shape, hit_roi)
        in_roi = int((hit & roi).sum())
        fraction = in_roi / max(hit_pixels, 1)
        changed_roi = int(((delta > SSR_HDR_DELTA_MAX) & hit & roi).sum())
        metrics["hit_in_roi"] = in_roi
        metrics["hit_roi_fraction"] = fraction
        metrics["hit_hdr_changed_in_roi"] = changed_roi
        if in_roi < SSR_HIT_ROI_MIN:
            errors.append(
                f"SSR hits outside object ROI: {in_roi} pixels inside")
        if fraction < SSR_HIT_ROI_FRACTION_MIN:
            errors.append(
                "SSR object ROI fraction too small: "
                f"{fraction:.4f}")
        if changed_roi < SSR_HDR_HIT_PIXELS_MIN:
            errors.append(
                "resolved HDR hit changes outside object ROI: "
                f"{changed_roi}")
    if control_rois:
        for name, roi in control_rois.items():
            count = int((hit & roi_mask(pixels.shape, roi)).sum())
            metrics[f"control_{name}"] = count
            if count:
                errors.append(
                    f"SSR hits in clean control {name}: {count} pixels")
    return metrics, errors


def evaluate_ssr_miss(empty_pixels, empty_pre, empty_post,
                      hit_pixels, hit_pre, hit_post,
                      hit_roi=SSR_HIT_ROI, control_rois=SSR_CONTROL_ROIS):
    empty_metrics, errors = evaluate_empty_ssr(
        empty_pixels, empty_pre, empty_post)
    hit_metrics, hit_errors = evaluate_hit_ssr(
        hit_pixels, hit_pre, hit_post, hit_roi, control_rois)
    return {"empty": empty_metrics, "hit": hit_metrics}, errors + hit_errors


def evaluate_frames(present, absent):
    diff = np.abs(present - absent).mean(axis=2)
    results = {}
    for name, roi in {"object-reflection": OBJECT_ROI,
                      **CONTROL_ROIS}.items():
        results[name] = stats(diff, roi)
    (row0, row1), (col0, col1) = OBJECT_ROI
    reflection = present[row0:row1, col0:col1].mean(axis=(0, 1))
    absent_reflection = absent[row0:row1, col0:col1].mean(axis=(0, 1))
    (body0, body1), (bcol0, bcol1) = BODY_ROI
    body = present[body0:body1, bcol0:bcol1].mean(axis=(0, 1))
    errors = []
    if (reflection[0] < REFLECTION_RED_MIN
            or not reflection[0] > reflection[1] > reflection[2]):
        errors.append(
            "object reflection is missing or not cube-tinted: "
            f"RGB={tuple(round(float(v), 1) for v in reflection)}")
    if body[0] < 100.0:
        errors.append("cube body is missing from the present arm")
    if reflection[0] >= body[0] * REFLECTION_BODY_RATIO:
        errors.append(
            "reflection is not attenuated below the cube body: "
            f"reflection={reflection[0]:.1f} body={body[0]:.1f}")
    if absent_reflection.mean() > ABSENT_MEAN_MAX:
        errors.append(
            "absent arm carries a bright reflection ROI: "
            f"mean={absent_reflection.mean():.3f}")
    mean, frac = results["object-reflection"]
    if mean < OBJECT_MEAN_MIN or frac < OBJECT_FRAC_MIN:
        errors.append(
            "object-reflection: mirrored cube outside gate "
            f"(mean={mean:.3f}, frac={frac:.4f})")
    for name in CONTROL_ROIS:
        if results[name][0] > CONTROL_MEAN_MAX:
            errors.append(
                f"{name}: object removal disturbed the control "
                f"(mean={results[name][0]:.3f})")
    return results, reflection, body, absent_reflection, errors


def main():
    if not BIN.is_file():
        print(f"WATER-CHECK: missing binary: {BIN}", file=sys.stderr)
        return 1
    try:
        root = Path(audit.fresh_output_root(audit.SCRATCH / "water_check"))
        with audit.engine_default_settings():
            present, present_log = capture(root, False)
            present_repeat, _ = capture(root, False)
            absent, absent_log = capture(root, True)
            absent_repeat, _ = capture(root, True)
            empty_hdr_pre, empty_map, _ = capture_ssr(
                root, "ssr_empty_pre", False)
            empty_hdr_post, _, _ = capture_ssr(
                root, "ssr_empty_post", False, dump_rt="ssr")
            hit_hdr_pre, _, _ = capture_ssr(
                root, "ssr_hit_pre", True)
            hit_hdr_post, hit_map, _ = capture_ssr(
                root, "ssr_hit_post", True, dump_rt="ssr")
            prop_empty = capture_ssr_prop(root, "ssr_prop_empty", [])
            prop_low = capture_ssr_prop(root, "ssr_prop_low", [
                ([0, 0.2, 0], [0.6, 0.24, 0.6], [0, 0, 0],
                 [255, 40, 20, 255]),
            ])
            prop_shore = capture_ssr_prop(root, "ssr_prop_shore", [
                ([0.8, 0.15, 0], [0.9, 0.5, 0.9], [0, 0, 35],
                 [20, 120, 255, 255]),
            ])
            prop_wave = capture_ssr_prop(
                root, "ssr_prop_wave_empty", [], displaced=True)
        for label, first, second in (("present", present, present_repeat),
                                     ("absent", absent, absent_repeat)):
            drift = float(np.abs(first - second).max())
            if drift > REPEAT_DRIFT_MAX:
                raise RuntimeError(
                    f"{label} is not repeatable: max delta {drift:.3f}")

        routes = (last_route(present_log), last_route(absent_log))
        models = re.findall(r"WATER_FIXTURE: models=(\d+)", present_log)
        unload = re.findall(r"MODEL_UNLOAD: remaining=(\d+)", absent_log)
        if routes != ("cube", "cube"):
            raise RuntimeError(f"water cubemap route not current: {routes}")
        if not models or models[-1] != "1":
            raise RuntimeError(f"water fixture model count is not one: {models}")
        if not unload or unload[-1] != "0":
            raise RuntimeError(f"absent arm did not unload the cube: {unload}")

        results, reflection, body, absent_reflection, errors = \
            evaluate_frames(present, absent)
        ssr_metrics, ssr_errors = evaluate_ssr_miss(
            empty_map, empty_hdr_pre, empty_hdr_post,
            hit_map, hit_hdr_pre, hit_hdr_post)
        errors.extend(ssr_errors)
        prop_metrics, prop_errors = evaluate_prop_hits(
            prop_empty, prop_low, prop_shore, wave_pixels=prop_wave)
        errors.extend(prop_errors)
        empty_ssr = ssr_metrics["empty"]
        hit_ssr = ssr_metrics["hit"]
        print(f"capture extent: {WIDTH}x{HEIGHT}")
        print(f"water route: present={routes[0]} absent={routes[1]} "
              f"models={models[-1]} unloaded={unload[-1]}")
        print("                     mean   frac>2")
        for name in ("object-reflection", *CONTROL_ROIS):
            print(f"{name:20s} {results[name][0]:6.3f}  "
                  f"{results[name][1]:6.4f}")
        print("reflection color: mean RGB "
              f"{tuple(round(float(v), 1) for v in reflection)}")
        print("body color: mean RGB "
              f"{tuple(round(float(v), 1) for v in body)}")
        print("absent reflection mean: "
              f"{float(absent_reflection.mean()):.3f}")
        print("ssr empty: "
              f"alpha_max={empty_ssr['alpha_max']:.6f} "
              f"rgb_max={empty_ssr['rgb_max']:.6f} "
              f"hdr_changed={empty_ssr['hdr_changed']} "
              f"hdr_max={empty_ssr['hdr_max']:.6f}")
        print("ssr hit: "
              f"pixels={hit_ssr['hit_pixels']} "
              f"rgb_max={hit_ssr['hit_rgb_max']:.6f} "
              f"roi={hit_ssr['hit_in_roi']} "
              f"miss_alpha_max={hit_ssr['non_hit_alpha_max']:.6f} "
              f"miss_rgb_max={hit_ssr['non_hit_rgb_max']:.6f} "
              f"miss_hdr_changed={hit_ssr['miss_hdr_changed']} "
              f"hit_hdr_changed={hit_ssr['hit_hdr_changed']} "
              f"hit_hdr_max={hit_ssr['hit_hdr_max']:.6f}")
        print("ssr props: "
              f"empty={prop_metrics['empty']} "
              f"wave_empty={prop_metrics['wave_empty']} "
              f"low={prop_metrics['low']} shore={prop_metrics['shore']}")
        if errors:
            raise RuntimeError("; ".join(errors))
        print("WATER-CHECK: PASS")
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"WATER-CHECK: FAIL — {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
