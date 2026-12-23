#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I190 slice 2b — opt-in glass interface record. Compares the as-written
#    screen-space refraction convention (not physical TIR transport) against
#    an analytic CPU sphere, and proves a rejected pre-glass copy produces no
#    matching record.
"""Compare glass interface depth/direction against an analytic CPU sphere."""

import argparse
import copy
import json
import math
from pathlib import Path
import struct
import sys

import numpy as np

import audit_common as audit
import glass_refraction_check as glass
import oracle_cpu_path as oracle
import oracle_surface_detail_check as detail
from gfx_buffer_audit import read_dump


WIDTH = 800
HEIGHT = 600
FRAME = 13
FAR = 1000.0
ETA = 1.0 / 1.5
UV_OFFSET = 0.015
MIN_GLASS = 1000
DEPTH_P95_REL = 5.0e-3
DEPTH_MAX_REL = 5.0e-2
DIRECTION_P95_DEG = 2.0
DIRECTION_MAX_DEG = 6.0
MATCH_DEPTH_REL = 1.0e-2
MATCH_DIRECTION_DEG = 15.0
VALID_STATES = (1, 2, 3)
MIN_PARITY_PIXELS = 100
MIN_PARITY_AGREEMENT = 0.95
MIN_EDGE_CLAMPED = 1000


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def camera_ray(x, y, position, target, up, fovy, width, height):
    position = np.asarray(position, dtype=np.float64)
    forward = np.asarray(target, dtype=np.float64) - position
    forward /= max(float(np.linalg.norm(forward)), 1.0e-12)
    right = np.cross(forward, np.asarray(up, dtype=np.float64))
    right /= max(float(np.linalg.norm(right)), 1.0e-12)
    true_up = np.cross(right, forward)
    aspect = width / float(height)
    tangent = math.tan(math.radians(fovy) * 0.5)
    sx = ((x + 0.5) / width * 2.0 - 1.0) * aspect * tangent
    sy = (1.0 - (y + 0.5) / height * 2.0) * tangent
    direction = forward + right * sx + true_up * sy
    return position, direction / max(float(np.linalg.norm(direction)),
                                     1.0e-12), forward


def sphere_hit(origin, direction, center, radius):
    offset = origin - center
    half_b = float(np.dot(offset, direction))
    c = float(np.dot(offset, offset)) - radius * radius
    discriminant = half_b * half_b - c
    if discriminant < 0.0:
        return None
    distance = -half_b - math.sqrt(discriminant)
    if distance <= 0.0:
        return None
    return origin + direction * distance


def read_hdr(path):
    data = path.read_bytes()
    magic, width, height, channels = struct.unpack_from("<8sIII", data, 0)
    if magic != b"GXHDR1\x00\x00" or (width, height, channels) != (
            WIDTH, HEIGHT, 4):
        raise RuntimeError(f"invalid HDR dump header: {path}")
    values = np.frombuffer(data, dtype="<f4", offset=20)
    if values.size != width * height * channels:
        raise RuntimeError(f"truncated HDR payload: {path}")
    image = values.reshape(height, width, channels).copy()
    if not np.isfinite(image).all():
        raise RuntimeError(f"non-finite HDR pixel: {path}")
    return image


def decode(image):
    alpha = image[:, :, 3].astype(np.float64)
    state = np.floor(alpha + 1.0e-6).astype(np.int32)
    return {
        "depth": image[:, :, 0] * FAR,
        "direction": np.stack((
            (image[:, :, 1] - 0.5) * 2.0,
            (image[:, :, 2] - 0.5) * 2.0), axis=2),
        "state": state,
        "marker": alpha - state,
    }


def capture(directory, preset, fail_blit=False, fail_model=False):
    directory.mkdir(parents=True, exist_ok=True)
    source = directory / "input.json"
    source.write_text(json.dumps(preset))
    dump_dir = directory / "rt"
    dump_dir.mkdir(exist_ok=True)
    hooks = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_PRESET_LOAD": str(source),
        "GX_T_GLASS_DEBUG": "1",
        "GX_T_REFRACTION_TRACE": "1",
        "GX_T_GLASS_RECORD_TRACE": "1",
        "GX_RT_VIEW": "glass_record",
        "GX_RT_DUMP_DIR": str(dump_dir),
        "GX_RT_DUMP_FRAME": str(FRAME),
        "GX_RT_DUMP_COUNT": "1",
    }
    if fail_blit:
        hooks["GX_T_REFRACTION_BLIT_FAIL_FRAME"] = str(FRAME)
    if fail_model:
        hooks["GX_T_MODEL_ZERO_VAO_GLASS_FRAME"] = str(FRAME)
    result = audit.run_scene(
        "--gfx", audit.scene_env(hooks, clean=True),
        width=WIDTH, height=HEIGHT, fps=None, frames=FRAME + 1,
        timeout=180, check=False, extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log, encoding="utf-8")
    require(result.returncode == 0,
            f"glass capture exited {result.returncode}")
    lowered = log.lower()
    require("gl_invalid" not in lowered and "compile failed" not in lowered
            and "link failed" not in lowered,
            "glass capture reported a GL/shader error")
    if fail_model:
        #ai: GX-I286 — a rejected refractive model must not publish a record.
        accepted = 0
        require(f"REFRACTION_BG: frame={FRAME} accepted=1" in log,
                "model-reject arm lost the accepted pre-glass copy")
        matching = [line for line in log.splitlines()
                    if f"GLASS_RECORD: frame={FRAME}" in line]
        require(matching and "copy=1 clear=1 depth=1 draws=1" in matching[-1]
                and "accepted=0" in matching[-1],
                "model-rejected glass record was not rejected")
        require(f"RT_DUMP: glass_record frame={FRAME}" not in log,
                "model-rejected glass record was still dumped")
        path = dump_dir / f"glass_record_{FRAME:06d}.gxrt"
        require(not path.is_file(),
                "model-rejected glass record file exists")
        return None, log
    accepted = 0 if fail_blit else 1
    require(f"REFRACTION_BG: frame={FRAME} accepted={accepted}" in log,
            "pre-glass copy acceptance trace missing")
    if fail_blit:
        require(any(f"REFRACTION_BG: frame={frame} accepted=1" in log
                    for frame in range(1, FRAME)),
                "rejected-copy arm was not preceded by an accepted frame")
        require(f"GLASS_RECORD: frame={FRAME} copy=0 clear=1 depth=1 "
                "draws=0 transparent=" in log,
                "rejected-copy record did not stay empty and frame-local")
    else:
        require(f"GLASS_RECORD: frame={FRAME} copy=1 clear=1 depth=1 "
                "draws=1", f"accepted record trace missing")
    require(f"RT_DUMP: glass_record frame={FRAME} "
            f"{WIDTH}x{HEIGHT} channels=4" in log,
            "glass record RT dump missing")
    path = dump_dir / f"glass_record_{FRAME:06d}.gxrt"
    require(path.is_file(), "glass record RT dump file missing")
    image = read_dump(path)
    require(image.shape == (HEIGHT, WIDTH, 4),
            "glass record dump has an unexpected extent")
    require(np.isfinite(image).all(),
            "glass record dump contains non-finite samples")
    return image, log


def capture_beauty(directory, preset, debug):
    directory.mkdir(parents=True, exist_ok=True)
    source = directory / "input.json"
    source.write_text(json.dumps(preset))
    dump = directory / "beauty.bin"
    hooks = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_PRESET_LOAD": str(source),
        "GX_T_HDRDUMP": "1",
        "GX_HDRDUMP_FRAME": str(FRAME),
        "GX_HDRDUMP_PATH": str(dump),
    }
    if debug:
        hooks["GX_T_GLASS_DEBUG"] = "1"
    result = audit.run_scene(
        "--gfx", audit.scene_env(hooks, clean=True),
        width=WIDTH, height=HEIGHT, fps=None, frames=FRAME + 1,
        timeout=180, check=False, extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log, encoding="utf-8")
    require(result.returncode == 0,
            f"beauty capture exited {result.returncode}")
    audit.require_hdr_dump(log, str(dump), FRAME, WIDTH, HEIGHT)
    return read_hdr(dump)


def capture_background(directory, preset):
    directory.mkdir(parents=True, exist_ok=True)
    variant = copy.deepcopy(preset)
    variant["models"].pop(variant["glass_index"])
    source = directory / "input.json"
    source.write_text(json.dumps(variant))
    dump = directory / "background.bin"
    hooks = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_PRESET_LOAD": str(source),
        "GX_T_HDRDUMP": "1",
        "GX_HDRDUMP_FRAME": str(FRAME),
        "GX_HDRDUMP_PATH": str(dump),
    }
    result = audit.run_scene(
        "--gfx", audit.scene_env(hooks, clean=True),
        width=WIDTH, height=HEIGHT, fps=None, frames=FRAME + 1,
        timeout=180, check=False, extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log, encoding="utf-8")
    require(result.returncode == 0,
            f"background capture exited {result.returncode}")
    audit.require_hdr_dump(log, str(dump), FRAME, WIDTH, HEIGHT)
    return read_hdr(dump)


def camera_basis(camera):
    position = np.asarray(camera["position"], dtype=np.float64)
    forward = np.asarray(camera["target"], dtype=np.float64) - position
    forward /= max(float(np.linalg.norm(forward)), 1.0e-12)
    right = np.cross(forward, np.asarray(camera["up"], dtype=np.float64))
    right /= max(float(np.linalg.norm(right)), 1.0e-12)
    up = np.cross(right, forward)
    return position, forward, right, up


def build_cpu_interface(preset):
    camera = preset["camera"]
    _, forward_vec, right_vec, up_vec = camera_basis(camera)
    center = np.asarray(
        preset["models"][preset["glass_index"]]["params"]["pos"],
        dtype=np.float64)
    scale = preset["models"][preset["glass_index"]]["params"]["scale"]
    radius = float(max(scale))
    mask = np.zeros((HEIGHT, WIDTH), dtype=bool)
    depth = np.zeros((HEIGHT, WIDTH), dtype=np.float64)
    normal = np.zeros((HEIGHT, WIDTH, 3), dtype=np.float64)
    origin = np.zeros((HEIGHT, WIDTH, 3), dtype=np.float64)
    point = np.zeros((HEIGHT, WIDTH, 3), dtype=np.float64)
    for y in range(HEIGHT):
        top_y = HEIGHT - 1 - y
        for x in range(WIDTH):
            ray_origin, ray_dir, forward = camera_ray(
                x, top_y, camera["position"], camera["target"], camera["up"],
                camera["fovy"], WIDTH, HEIGHT)
            hit = sphere_hit(ray_origin, ray_dir, center, radius)
            if hit is None:
                continue
            mask[top_y, x] = True
            depth[top_y, x] = float(np.dot(hit - ray_origin, forward))
            normal[top_y, x] = (hit - center) / max(
                float(np.linalg.norm(hit - center)), 1.0e-12)
            origin[top_y, x] = ray_origin
            point[top_y, x] = hit
    return {"mask": mask, "depth": depth, "normal": normal,
            "origin": origin, "point": point,
            "right": right_vec, "up": up_vec, "forward": forward_vec}


def shader_refract(incident, normal, eta):
    #ai: reproduce the shipped GLSL refract(viewDir, normal, ratio) convention,
    #    where viewDir points from the fragment toward the camera.
    incident = incident / max(float(np.linalg.norm(incident)), 1.0e-12)
    normal = normal / max(float(np.linalg.norm(normal)), 1.0e-12)
    cosine = float(np.dot(incident, normal))
    k = 1.0 - eta * eta * (1.0 - cosine * cosine)
    if k < 0.0:
        return None
    return eta * incident - (eta * cosine + math.sqrt(k)) * normal


def expected_direction(cpu, top_y, x):
    incident = cpu["origin"][top_y, x] - cpu["point"][top_y, x]
    return shader_refract(incident, cpu["normal"][top_y, x], ETA)


def direction_angle(record, y, x, expected):
    direction = np.array((record["direction"][y, x, 0],
                          record["direction"][y, x, 1], 0.0))
    if expected is None:
        return None
    direction[2] = math.copysign(math.sqrt(max(0.0, 1.0 - float(
        np.dot(direction[:2], direction[:2])))), expected[2])
    dot = float(np.clip(np.dot(direction, expected), -1.0, 1.0))
    return math.degrees(math.acos(dot))


def matching_pixels(record, cpu):
    matched = 0
    for y, x in np.argwhere(cpu["mask"][::-1]):
        top_y = HEIGHT - 1 - y
        if record["state"][y, x] not in (1, 2):
            continue
        expected_depth = float(cpu["depth"][top_y, x])
        actual_depth = float(record["depth"][y, x])
        depth_ok = abs(actual_depth - expected_depth) / max(
            expected_depth, 1.0e-4) <= MATCH_DEPTH_REL
        angle = direction_angle(
            record, y, x, expected_direction(cpu, top_y, x))
        direction_ok = angle is not None and angle <= MATCH_DIRECTION_DEG
        if depth_ok and direction_ok:
            matched += 1
    return matched


def validate_record(record, preset, background=None):
    failures = []
    cpu = build_cpu_interface(preset)
    bottom = cpu["mask"][::-1]
    if int(bottom.sum()) < MIN_GLASS:
        failures.append(
            f"CPU glass support {int(bottom.sum())} < {MIN_GLASS}")
        return failures, {}, cpu

    state_at = record["state"][bottom]
    unknown = sorted(set(int(value) for value in np.unique(state_at))
                     - set(VALID_STATES) - {0})
    if unknown:
        failures.append(f"unknown glass state(s) {unknown}")
    if np.any(state_at == 3):
        failures.append("air-to-glass fixture produced a TIR/zero vector")
    direction_length = np.linalg.norm(record["direction"], axis=2)
    #ai: the editor keeps scene pixels behind the glass; a valid record is
    #    state 1/2 with a unit-or-shorter encoded direction.
    valid_bottom = bottom & ~(
        (record["state"] != 1) & (record["state"] != 2)) & (
        direction_length <= 1.01)
    missing_top = cpu["mask"] & ~valid_bottom[::-1]
    collar = detail.dilate(cpu["mask"], 2) & ~detail.erode(cpu["mask"], 2)
    missing = int(missing_top.sum())
    outside = missing_top & ~collar
    if np.any(outside):
        failures.append(
            f"{int(outside.sum())} glass pixel(s) missing outside the "
            "CPU silhouette collar")
    if np.any(record["depth"][valid_bottom] <= 0.0):
        failures.append("glass interface depth is non-positive")

    uv_x = np.arange(WIDTH, dtype=np.float64) + 0.5
    uv_y = np.arange(HEIGHT, dtype=np.float64) + 0.5
    uv = np.stack(np.meshgrid(uv_x / WIDTH, uv_y / HEIGHT), axis=2)
    unclamped = uv + record["direction"] * UV_OFFSET
    clamped = np.any((unclamped < 0.0) | (unclamped > 1.0), axis=2)
    expected_state = np.where(clamped, 2, 1)
    if np.any(valid_bottom & (record["state"] != expected_state)):
        failures.append("clamped/unclamped state disagrees with UV offset")
    clamped_pixels = int((valid_bottom & (record["state"] == 2)).sum())

    #ai: GX-I192 — the fractional alpha marker witnesses the actual accepted
    #    pre-glass sample; compare it with the no-glass background capture.
    parity_pixels = 0
    parity_agree = 0
    if background is not None:
        clamped_uv = np.clip(unclamped, 0.0, 1.0)
        sample_x = np.clip((clamped_uv[..., 0] * WIDTH).astype(np.int32),
                           0, WIDTH - 1)
        sample_y = np.clip((clamped_uv[..., 1] * HEIGHT).astype(np.int32),
                           0, HEIGHT - 1)
        sample = background[sample_y, sample_x, :3]
        red_blue = sample[..., 0] - sample[..., 2]
        expected_parity = np.where(
            np.abs(red_blue) < 0.05, 0.0,
            np.where(red_blue > 0.0, 0.25, 0.75))
        marked = valid_bottom & (record["marker"] > 0.01)
        agrees = marked & (
            np.abs(record["marker"] - expected_parity) <= 0.01)
        parity_pixels = int(marked.sum())
        parity_agree = int(agrees.sum())
        if parity_pixels < MIN_PARITY_PIXELS:
            failures.append(
                f"only {parity_pixels} background-parity sample(s)")
        elif parity_agree / parity_pixels < MIN_PARITY_AGREEMENT:
            failures.append(
                f"background parity agreement "
                f"{parity_agree}/{parity_pixels}")

    depth_errors = []
    direction_errors = []
    compare = valid_bottom & ~collar[::-1]
    for y, x in np.argwhere(compare):
        if record["state"][y, x] not in (1, 2):
            continue
        top_y = HEIGHT - 1 - y
        expected_depth = float(cpu["depth"][top_y, x])
        actual_depth = float(record["depth"][y, x])
        depth_errors.append(
            abs(actual_depth - expected_depth) / max(expected_depth, 1.0e-4))
        angle = direction_angle(
            record, y, x, expected_direction(cpu, top_y, x))
        if angle is not None:
            direction_errors.append(angle)
    depth_p95 = float(np.percentile(depth_errors, 95))
    depth_max = float(max(depth_errors))
    if depth_p95 > DEPTH_P95_REL or depth_max > DEPTH_MAX_REL:
        failures.append(
            f"interface depth P95 {depth_p95:.6g} max {depth_max:.6g}")
    dir_p95 = float(np.percentile(direction_errors, 95))
    dir_max = float(max(direction_errors))
    if dir_p95 > DIRECTION_P95_DEG or dir_max > DIRECTION_MAX_DEG:
        failures.append(
            f"refract direction P95 {dir_p95:.6g} deg "
            f"max {dir_max:.6g} deg")
    return failures, {
        "glass_pixels": int(bottom.sum()),
        "clamped_pixels": clamped_pixels,
        "mask_center_x": float(np.argwhere(bottom)[:, 1].mean()),
        "missing_record": missing,
        "parity_pixels": parity_pixels,
        "parity_agreement": (
            parity_agree / parity_pixels if parity_pixels else 0.0),
        "depth_p95_relative": depth_p95,
        "depth_max_relative": depth_max,
        "direction_p95_deg": dir_p95,
        "direction_max_deg": dir_max,
    }, cpu


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep-evidence", action="store_true")
    args = parser.parse_args()
    failures = []
    try:
        with audit.settings_preserved():
            with audit.scratch_run(
                    "oracle_glass_detail_check",
                    keep=args.keep_evidence) as run:
                preset, index = glass.fixture()
                preset["glass_index"] = index
                first, first_log = capture(run / "first", preset)
                repeat, _ = capture(run / "repeat", preset)
                background = capture_background(run / "background", preset)
                beauty_plain = capture_beauty(
                    run / "beauty_plain", preset, debug=False)
                beauty_debug = capture_beauty(
                    run / "beauty_debug", preset, debug=True)
                if not np.array_equal(beauty_plain, beauty_debug):
                    failures.append("isolated record leaked into beauty")
                rejected, rejected_log = capture(
                    run / "rejected", preset, fail_blit=True)
                _, rejected_model_log = capture(
                    run / "rejected_model", preset, fail_model=True)
                if "GLASS_RECORD:" not in rejected_model_log:
                    failures.append("model-rejected glass record trace missing")
                if "accepted=0" not in rejected_model_log:
                    failures.append("model-rejected glass record was accepted")
                if not np.array_equal(first, repeat):
                    failures.append("glass record repeat is not exact")
                record = decode(first)
                record_failures, metrics, cpu = validate_record(
                    record, preset, background)
                failures.extend(record_failures)

                edge_preset = copy.deepcopy(preset)
                edge_preset["models"][index]["params"]["pos"][0] = 3.5
                edge, _ = capture(run / "edge", edge_preset)
                _, edge_metrics, _ = validate_record(
                    decode(edge), edge_preset)
                if abs(edge_metrics.get("mask_center_x", WIDTH * 0.5)
                       - WIDTH * 0.5) < WIDTH * 0.15:
                    failures.append("edge arm did not displace the fixture")
                if edge_metrics.get("clamped_pixels", 0) < MIN_EDGE_CLAMPED:
                    failures.append(
                        "edge arm produced too few clamped records")

                rejected_matches = matching_pixels(decode(rejected), cpu)
                if rejected_matches:
                    failures.append(
                        f"rejected pre-glass copy still matches "
                        f"{rejected_matches} interface pixel(s)")
                if np.any(rejected != 0.0):
                    failures.append("rejected glass record is not all zero")
                if "REFRACTION_BG:" not in rejected_log:
                    failures.append("rejected-copy trace missing")
                report = {
                    "fixture": "glass_refraction_check sphere",
                    "extent": [WIDTH, HEIGHT],
                    "frame": FRAME,
                    "metrics": metrics,
                    "edge_metrics": edge_metrics,
                    "accepted_trace": "REFRACTION_BG" in first_log,
                    "rejected_matches": rejected_matches,
                    "rejected_zero": bool(np.all(rejected == 0.0)),
                    "model_rejected_record": "accepted=0" in rejected_model_log,
                    "beauty_isolated": bool(
                        np.array_equal(beauty_plain, beauty_debug)),
                    "pass": not failures,
                    "failures": failures,
                }
                (run / "report.json").write_text(
                    json.dumps(report, indent=2, allow_nan=False) + "\n",
                    encoding="utf-8")
                print(
                    "ORACLE_GLASS_DETAIL "
                    f"glass={metrics.get('glass_pixels')} "
                    f"clamped={metrics.get('clamped_pixels')} "
                    f"parity={metrics.get('parity_agreement'):.4f} "
                    f"edge_clamped={edge_metrics.get('clamped_pixels')} "
                    f"depth_p95_rel={metrics.get('depth_p95_relative')} "
                    f"dir_p95_deg={metrics.get('direction_p95_deg')} "
                    f"rejected={rejected_matches} "
                    f"pass={not failures}")
                if failures:
                    for failure in failures:
                        print(f"  FAIL {failure}", file=sys.stderr)
                    raise RuntimeError(
                        "oracle glass detail thresholds failed")
    except (OSError, RuntimeError) as error:
        print(f"ORACLE_GLASS_DETAIL: FAIL - {error}", file=sys.stderr)
        return 1
    print("ORACLE_GLASS_DETAIL: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
