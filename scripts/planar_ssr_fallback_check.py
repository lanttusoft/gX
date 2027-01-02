#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I173 phase 3 — opt-in planar-to-planar terminal fallback. A planar
#   receiver may take one accepted, front-facing SSR hit on a different
#   currently captured planar receiver; same-plane/self hits, missing owner
#   data, missing captures and non-planar origins keep the forward baseline.
"""Check the opt-in planar-to-planar screen-space fallback."""

import argparse
import copy
import json
from pathlib import Path
import re
import struct
import sys
import tempfile

import numpy as np

import audit_common as audit
import planar_owner_check as owner


ROOT = audit.ROOT
BIN = audit.BIN
OUT = audit.SCRATCH / "planar_ssr_fallback_check"
WIDTH = 1024
HEIGHT = 768
FRAME = 30
MIN_CHANGED_PIXELS = 10000
MIN_CHANGED_MEAN = 0.001
MIN_CHANGED_MAX = 0.05
MAX_ZERO_OWNER_FRACTION = 0.001
MIN_ROUTE_PIXELS = 10000
MIN_ROUTE_OVERLAP = 0.90
MIN_REJECT_ROUTE = 10000
MIN_REJECT_SSR = 50000
MIN_REJECT_SSR_MEAN = 0.01
MIN_REJECT_HDR = 10000
MIN_GLASS_MASK = 50000
MIN_GLASS_ROUTE = 10000
MIN_GLASS_SPLIT = 0.25
MIN_GLASS_ID8 = 10000
MIN_GLASS_SSR = 10000
MIN_GLASS_SSR_MEAN = 0.01
MIN_GLASS_HDR = 10000
MIN_GLASS_HDR_MEAN = 0.001
EXACT_EPSILON = 1.0e-6
ROUTE_CODE_TOLERANCE = 1.0e-3
FALLBACK = "1"
TRACE_FALLBACK = re.compile(
    r"PLANAR_SSR_FALLBACK: frame=(\d+) enabled=(\d+) map=(\d+) "
    r"f0=(\d+) coverage=(\d+) capture_mask=0x([0-9a-fA-F]+) "
    r"defer=(\d+) planar=(\d+) owner=(\d+)")
TRACE_OWNER = re.compile(
    r"SSR_OWNER: frame=(\d+) planes=(\d+) capture0=(\d+) auxValid=(\d+) "
    r"owner=(\d+) defer=(\d+) state=(\d+) gate=(\d+) ownerMap=(\d+) "
    r"exactOwner=(\d+)")
TRACE_VELOCITY = re.compile(
    r"SSR_VELOCITY: frame=(\d+) admitted=(\d+) written=(\d+) "
    r"hasPrev=(\d+) loaded=(\d+)")


def fixture(planar_off=False, ssr=True):
    document = owner.fixture()
    document["state"]["ENABLE_SSR"] = ssr
    if planar_off:
        document["state"]["ENABLE_SSR"] = True
        for model in document["models"]:
            model["params"]["planarReflection"] = False
    return document


def tint_fixture():
    document = copy.deepcopy(fixture())
    document["models"][1]["params"]["albedoTint"] = [255, 0, 0, 255]
    return document


def glass_fixture(with_glass=True):
    document = fixture()
    if with_glass:
        template = json.loads(
            (ROOT / "resources/tools/axis_mirrors_ssr_glass.json").read_text())
        glass = copy.deepcopy(next(
            model for model in template["models"]
            if model["params"].get("enableRefraction")))
        glass["params"].update({
            "pos": [-2.42, 0.0, -11.48],
            "scale": [0.55, 6.54, 0.5],
            "rotation": [0.0, 0.0, 0.0],
            "planarReflection": False,
            "nonPlanarReflection": False,
            "mirrorPair": 0,
            "receiveSSR": True,
            "enableRefraction": True,
            "enableBlending": True,
            "blendOpacity": 0.3,
            "useTextures": False,
            "excludeFromPlanarCapture": True,
        })
        document["models"].append(glass)
    document["state"]["ENABLE_MOTION_BLUR"] = True
    return document


def glass_env(extra_env=None):
    environment = {
        "GX_T_PLANAR_SSR_FALLBACK": FALLBACK,
        "GX_T_MOTIONBLUR": "1",
        "GX_T_PLANAR_SSR_FALLBACK_TRACE": "1",
        "GX_SSR_AUX_TRACE": "1",
        "GX_T_PLANAR_CAPTURE_TRACE": "1",
        "GX_T_SSR_MAP_STATS": "1",
        "GX_T_VELOCITY_ADMIT_TRACE": "1",
    }
    if extra_env:
        environment.update(extra_env)
    return environment


def capture(run, tag, document, extra_env=None):
    environment = {
        "GX_T_REFLECTION_F0": "1",
        # The fallback forces a full-res march; keep every control on the same
        # SSR resolution so the comparison isolates the fallback decision.
        "GX_T_SSR_RES": "1",
    }
    if document.get("state", {}).get("ENABLE_SSR", True):
        environment["GX_HDRDUMP_RT"] = "ssr"
    if extra_env:
        environment.update(extra_env)
    return owner.capture(run, tag, document, owner=True, coverage=False,
        extra_env=environment)


def diff(left, right):
    if not np.isfinite(left).all() or not np.isfinite(right).all():
        raise RuntimeError("non-finite image payload in diff")
    delta = np.abs(left[..., :3] - right[..., :3])
    mean = float(delta.mean())
    maximum = float(delta.max())
    if not np.isfinite(mean) or not np.isfinite(maximum):
        raise RuntimeError("non-finite derived diff metric")
    return {
        "mean": mean,
        "max": maximum,
        "pixels": int((delta.max(axis=2) > 0.001).sum()),
        "mask": delta.max(axis=2) > 0.001,
    }


def require_exact(tag, left, right):
    delta = diff(left, right)
    if delta["max"] > 0.000001:
        raise RuntimeError(
            f"{tag}: control changed the frame "
            f"(mean={delta['mean']:.6f} max={delta['max']:.6f} "
            f"pixels={delta['pixels']})")


def _read_ssr_map_payload(path):
    data = Path(path).read_bytes()
    if len(data) < 16 or data[:8] != b"SSRMAP01":
        raise RuntimeError("invalid SSR map dump header")
    width, height = struct.unpack_from("<II", data, 8)
    if (width, height) != (WIDTH, HEIGHT):
        raise RuntimeError("invalid SSR map dump dimensions")
    if len(data) != 16 + width * height * 16:
        raise RuntimeError("invalid SSR map dump extent")
    payload = np.frombuffer(data, dtype="<f4", offset=16).reshape(
        height, width, 4)[::-1].copy()
    if not np.isfinite(payload).all():
        raise RuntimeError("non-finite SSR map payload")
    return payload


def read_map(path):
    return _read_ssr_map_payload(path)


def read_route_ids(path):
    route = _read_ssr_map_payload(path)
    for channel in (0, 1):
        values = route[..., channel]
        if np.any(values < 0.0) or np.any(values > 1.0):
            raise RuntimeError("malformed route plane-id channel")
    origin_float = route[..., 0] * 255.0
    hit_float = route[..., 1] * 255.0
    origin = np.floor(origin_float + 0.5).astype(int)
    hit = np.floor(hit_float + 0.5).astype(int)
    if np.any(np.abs(origin_float - origin) > ROUTE_CODE_TOLERANCE) \
            or np.any(np.abs(hit_float - hit) > ROUTE_CODE_TOLERANCE):
        raise RuntimeError("malformed route plane-id encoding")
    raw_flag = route[..., 2]
    if not np.all((np.abs(raw_flag) <= ROUTE_CODE_TOLERANCE)
            | (np.abs(raw_flag - 1.0) <= ROUTE_CODE_TOLERANCE)):
        raise RuntimeError("malformed route flag")
    raw_alpha = route[..., 3]
    if not np.all((np.abs(raw_alpha) <= ROUTE_CODE_TOLERANCE)
            | (np.abs(raw_alpha - 1.0) <= ROUTE_CODE_TOLERANCE)):
        raise RuntimeError("malformed route coverage")
    flag = raw_flag > 0.5
    if np.any(flag & (raw_alpha < 1.0 - ROUTE_CODE_TOLERANCE)):
        raise RuntimeError("committed route lacks coverage")
    if int(flag.sum()) < MIN_ROUTE_PIXELS:
        raise RuntimeError(
            f"too few committed routes ({int(flag.sum())})")
    if np.any(origin[flag] <= 0) or np.any(hit[flag] <= 0):
        raise RuntimeError("committed route has a zero plane id")
    if np.any(origin[flag] == hit[flag]):
        raise RuntimeError("committed route is a same-plane/self hit")
    if np.any(origin[flag] > 6) or np.any(hit[flag] > 6):
        raise RuntimeError("committed route has an out-of-range plane id")
    return origin, hit, flag


def read_route(path):
    return read_route_ids(path)[2]


def read_rt(path):
    data = Path(path).read_bytes()
    if len(data) < 20 or data[:8] != b"GXRTF32\0":
        raise RuntimeError(f"{path}: invalid RT dump header")
    width, height, channels = struct.unpack_from("<III", data, 8)
    values = np.frombuffer(data, dtype="<f4", offset=20)
    if (width, height) != (WIDTH, HEIGHT) or channels != 4 \
            or values.size != width * height * channels:
        raise RuntimeError(f"{path}: invalid RT dump extent")
    pixels = values.reshape((height, width, channels))[::-1].copy()
    if not np.isfinite(pixels).all():
        raise RuntimeError(f"{path}: non-finite RT payload")
    return pixels


def source_ids(pixels, tag):
    raw = pixels[..., 0]
    if not np.isfinite(raw).all():
        raise RuntimeError(f"{tag}: non-finite source-map id")
    if np.any(raw < -ROUTE_CODE_TOLERANCE) \
            or np.any(raw > 1.0 + ROUTE_CODE_TOLERANCE):
        raise RuntimeError(f"{tag}: source-map id out of range")
    scaled = np.clip(raw, 0.0, 1.0) * 255.0
    ids = np.rint(scaled).astype(int)
    if np.any(np.abs(scaled - ids) > ROUTE_CODE_TOLERANCE):
        raise RuntimeError(f"{tag}: source-map id encoding")
    return ids


def _trace_row(pattern, log, frame, tag, kind):
    rows = pattern.findall(log)
    if not rows:
        raise RuntimeError(f"{tag}: {kind} trace missing")
    match = [row for row in rows if int(row[0]) == frame]
    if not match:
        raise RuntimeError(f"{tag}: {kind} frame {frame} missing")
    if len(match) != 1:
        raise RuntimeError(
            f"{tag}: duplicate {kind} trace for frame {frame} "
            f"({len(match)} rows)")
    return match[0]


def fallback_trace(log, tag):
    row = _trace_row(TRACE_FALLBACK, log, FRAME, tag, "PLANAR_SSR_FALLBACK")
    return {
        "enabled": int(row[1]), "map": int(row[2]),
        "f0": int(row[3]), "coverage": int(row[4]),
        "mask": int(row[5], 16), "defer": int(row[6]),
        "planar": int(row[7]), "owner": int(row[8]),
    }


def owner_trace(log, tag):
    row = _trace_row(TRACE_OWNER, log, FRAME, tag, "SSR_OWNER")
    return {
        "planes": int(row[1]), "capture0": int(row[2]),
        "auxValid": int(row[3]), "owner": int(row[4]),
        "defer": int(row[5]), "ownerMap": int(row[8]),
        "exactOwner": int(row[9]),
    }


def velocity_trace(log, tag, admitted):
    row = _trace_row(TRACE_VELOCITY, log, FRAME, tag, "SSR_VELOCITY")
    if int(row[1]) != admitted:
        raise RuntimeError(
            f"{tag}: SSR_VELOCITY admitted={row[1]} != {admitted}")
    return {
        "admitted": int(row[1]), "written": int(row[2]),
        "hasPrev": int(row[3]), "loaded": int(row[4]),
    }


def require_exact_payload(tag, left, right):
    if left.shape != right.shape:
        raise RuntimeError(
            f"{tag}: payload shape {left.shape} != {right.shape}")
    if not np.isfinite(left).all() or not np.isfinite(right).all():
        raise RuntimeError(f"{tag}: non-finite payload")
    delta = float(np.abs(left - right).max())
    if delta > EXACT_EPSILON:
        raise RuntimeError(f"{tag}: payload changed (max {delta:.6f})")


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
        height, width, 4)[::-1].copy()
    return pixels[..., 0]


def frame_dump(directory, name, tag):
    expected = directory / f"{name}_{FRAME:06d}.gxrt"
    files = sorted(directory.glob(f"{name}_*.gxrt"))
    if files != [expected]:
        raise RuntimeError(
            f"{tag}: expected one {expected.name}, found "
            f"{[path.name for path in files]}")
    return read_rt(expected)


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.out.resolve()
    OUT.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=OUT))

    try:
        base, _ = capture(run, "base", fixture())
        fallback, _ = capture(
            run, "fallback", fixture(), {"GX_T_PLANAR_SSR_FALLBACK": FALLBACK})
        repeat, _ = capture(
            run, "repeat", fixture(), {"GX_T_PLANAR_SSR_FALLBACK": FALLBACK})

        delta = diff(fallback, base)
        if delta["pixels"] < MIN_CHANGED_PIXELS \
                or delta["mean"] < MIN_CHANGED_MEAN \
                or delta["max"] < MIN_CHANGED_MAX:
            raise RuntimeError(
                "fallback did not replace planar holes "
                f"(mean={delta['mean']:.6f} max={delta['max']:.6f} "
                f"pixels={delta['pixels']})")
        require_exact("repeat", fallback, repeat)

        masked, _ = capture(run, "mask_zero", fixture(), {
            "GX_T_PLANAR_SSR_FALLBACK": FALLBACK,
            "GX_T_PLANAR_FALLBACK_MASK": "0"})
        require_exact("capture-mask zero", masked, base)

        no_map, _ = capture(run, "no_map", fixture(), {
            "GX_T_PLANAR_SSR_FALLBACK": FALLBACK,
            "GX_T_PLANAR_FALLBACK_NOMAP": "1"})
        require_exact("missing owner map", no_map, base)

        no_coverage, _ = capture(run, "no_coverage", fixture(), {
            "GX_T_PLANAR_SSR_FALLBACK": FALLBACK,
            "GX_T_PLANAR_FALLBACK_NOCOVERAGE": "1"})
        require_exact("missing coverage depth", no_coverage, base)

        #ai: GX-I285 — allocated coverage depth without a current successful
        #    write must not admit the terminal fallback.
        coverage_failed, coverage_failed_log = capture(
            run, "coverage_failed", fixture(), {
                "GX_T_PLANAR_SSR_FALLBACK": FALLBACK,
                "GX_T_MODEL_ZERO_VAO_COVERAGE_FRAME": str(FRAME),
                "GX_T_PLANAR_COVERAGE_TRACE": "1"})
        require_exact("coverage producer failure", coverage_failed, base)
        if not any("PLANAR_COVERAGE_DRAW:" in line and "accepted=0" in line
                   for line in coverage_failed_log.splitlines()):
            raise RuntimeError("coverage producer failure trace missing")

        no_f0_base, _ = capture(run, "no_f0_base", fixture(), {
            "GX_T_REFLECTION_F0": "0"})
        no_f0_fallback, _ = capture(run, "no_f0_fallback", fixture(), {
            "GX_T_REFLECTION_F0": "0",
            "GX_T_PLANAR_SSR_FALLBACK": FALLBACK})
        require_exact("F0 response off", no_f0_fallback, no_f0_base)

        planar_off, _ = capture(run, "planar_off", fixture(planar_off=True), {
            "GX_T_PLANAR_SSR_FALLBACK": FALLBACK})
        planar_base, _ = capture(run, "planar_off_base", fixture(planar_off=True))
        require_exact("planar off", planar_off, planar_base)

        ssr_off, _ = capture(run, "ssr_off", fixture(ssr=False), {
            "GX_T_PLANAR_SSR_FALLBACK": FALLBACK})
        ssr_base, _ = capture(run, "ssr_off_base", fixture(ssr=False))
        require_exact("SSR off", ssr_off, ssr_base)

        owner_path = run / "owner.bin"
        owned, _ = capture(run, "owned", fixture(), {
            "GX_T_PLANAR_SSR_FALLBACK": FALLBACK,
            "GX_T_PLANAR_OWNER_DUMP": str(owner_path)})
        owned_delta = diff(owned, base)
        owner_ids = read_owner(owner_path)
        if owner_ids.shape != (HEIGHT, WIDTH):
            raise RuntimeError("owner dump extent does not match the frame")
        changed = owned_delta["mask"]
        zero_owner = int((changed & (owner_ids == 0)).sum())
        if zero_owner > int(delta["pixels"] * MAX_ZERO_OWNER_FRACTION):
            raise RuntimeError(
                f"{zero_owner} changed pixels have no planar owner")

        same_plane, _ = capture(run, "same_plane", fixture(), {
            "GX_T_PLANAR_SSR_FALLBACK": "2"})
        same_delta = diff(same_plane, fallback)
        if same_delta["pixels"] != 0:
            raise RuntimeError(
                "same-plane mutation changed an exact-owner scene")

        wrong_coverage, _ = capture(run, "wrong_coverage", fixture(), {
            "GX_T_PLANAR_SSR_FALLBACK": FALLBACK,
            "GX_T_PLANAR_FALLBACK_COVERAGE_PLANE": "0"})
        wrong_delta = diff(wrong_coverage, fallback)
        if wrong_delta["pixels"] < 1000 \
                or wrong_delta["mean"] < 0.0005:
            raise RuntimeError(
                "wrong-coverage mutation did not change the committed set "
                f"(mean={wrong_delta['mean']:.6f} "
                f"pixels={wrong_delta['pixels']})")

        tinted, _ = capture(run, "tinted", tint_fixture(), {
            "GX_T_PLANAR_SSR_FALLBACK": FALLBACK})
        tinted_off, _ = capture(run, "tinted_off", tint_fixture())
        route_path = run / "route.f32"
        route_doc = fixture()
        route_doc["state"]["ENABLE_MOTION_BLUR"] = True
        _, route_log = capture(run, "route", route_doc, {
            "GX_T_PLANAR_SSR_FALLBACK": FALLBACK,
            "GX_T_SSRDEBUG": "35",
            "GX_T_SSR_MAP_STATS": "1",
            "GX_T_SSR_MAP_DUMP": str(route_path),
            "GX_T_MOTIONBLUR": "1",
            "GX_T_VELOCITY_SKIP_FROM": str(FRAME),
            "GX_T_VELOCITY_ADMIT_TRACE": "1"})
        velocity_trace(route_log, "route", 0)
        route_origin, route_hit, route = read_route_ids(route_path)
        if route.shape != (HEIGHT, WIDTH):
            raise RuntimeError(
                f"fallback route is not full-res ({route.shape[1]}x"
                f"{route.shape[0]})")
        overlap = int((changed & route).sum())
        if overlap < int(changed.sum() * MIN_ROUTE_OVERLAP):
            raise RuntimeError(
                f"only {overlap}/{int(changed.sum())} changed pixels follow "
                "the committed route")

        # Landmark arm: recolour a planar receiver that appears as the B side
        # of the route. The fallback-on arm must gain changed pixels inside the
        # route versus the same recolour with fallback off.
        tinted_delta = diff(tinted, fallback)["mask"] & route
        tinted_off_delta = diff(tinted_off, base)["mask"] & route
        tinted_pixels = int(tinted_delta.sum())
        tinted_off_pixels = int(tinted_off_delta.sum())
        if tinted_pixels < MIN_CHANGED_PIXELS \
                or tinted_pixels < tinted_off_pixels + 10000:
            raise RuntimeError(
                "landmark recolour did not follow the fallback route "
                f"(on={tinted_pixels} off={tinted_off_pixels})")

        #ai: GX-I364 — baseline source map with velocity on and no glass.
        base_src_dir = run / "base_src_rt"
        base_src_dir.mkdir()
        base_src_img, base_src_log = capture(
            run, "base_src", glass_fixture(False), glass_env({
                "GX_T_REFLECTION_SOURCE_MAP": "1",
                "GX_T_REFLECTION_SOURCE_STATS": "1",
                "GX_RT_VIEW": "reflection_source",
                "GX_RT_DUMP_DIR": str(base_src_dir),
                "GX_RT_DUMP_FRAME": str(FRAME),
                "GX_RT_DUMP_COUNT": "1"}))
        velocity_trace(base_src_log, "base_src", 1)
        require_exact("velocity-on no-glass HDR", base_src_img, fallback)
        base_src = frame_dump(base_src_dir, "reflection_source", "base_src")
        base_src_id = source_ids(base_src, "base_src")
        base_id8 = base_src_id == 8

        #ai: GX-I364 — plane-0 rejection must not veto unrelated routes,
        #    and a rejected nonzero owner must keep ordinary SSR.
        plane12 = route & (route_origin == 2) & (route_hit == 3)
        plane12_count = int(plane12.sum())
        if plane12_count < MIN_REJECT_ROUTE:
            raise RuntimeError(
                f"plane-1->2 route ROI too small ({plane12_count})")
        if int((base_id8 & plane12).sum()) < MIN_REJECT_ROUTE:
            raise RuntimeError("plane-1->2 baseline ID 8 witness too weak")
        fail0_route_path = run / "fail0_route.f32"
        fail0_owner_path = run / "fail0_owner.bin"
        _, fail0_route_log = capture(run, "fail0_route", fixture(), {
            "GX_T_PLANAR_SSR_FALLBACK": FALLBACK,
            "GX_T_PLANAR_CAPTURE_FAIL": "0",
            "GX_T_PLANAR_SSR_FALLBACK_TRACE": "1",
            "GX_SSR_AUX_TRACE": "1",
            "GX_T_SSRDEBUG": "35",
            "GX_T_SSR_MAP_STATS": "1",
            "GX_T_SSR_MAP_DUMP": str(fail0_route_path),
            "GX_T_PLANAR_OWNER_DUMP": str(fail0_owner_path)})
        fail0_origin, fail0_hit, fail0_route = read_route_ids(fail0_route_path)
        fail0_kept = int((fail0_route & plane12).sum())
        if fail0_kept != plane12_count \
                or not np.array_equal(fail0_origin[plane12],
                    route_origin[plane12]) \
                or not np.array_equal(fail0_hit[plane12], route_hit[plane12]):
            raise RuntimeError(
                "plane-0 rejection changed the plane-1->2 route identity "
                f"({fail0_kept}/{plane12_count})")
        if np.any(fail0_route & ((fail0_origin == 1) | (fail0_hit == 1))):
            raise RuntimeError(
                "plane-0 rejection still committed a route on plane 0")
        fail0_trace = fallback_trace(fail0_route_log, "fail0_route")
        if (fail0_trace["enabled"], fail0_trace["map"],
                fail0_trace["mask"], fail0_trace["defer"]) \
                != (1, 1, 0x1e, 1):
            raise RuntimeError(
                f"fail0_route: fallback trace changed: {fail0_trace}")
        fail0_owner_trace = owner_trace(fail0_route_log, "fail0_route")
        if (fail0_owner_trace["capture0"], fail0_owner_trace["owner"],
                fail0_owner_trace["ownerMap"]) != (0, 1, 1):
            raise RuntimeError(
                f"fail0_route: owner trace changed: {fail0_owner_trace}")
        fail0_owner_ids = read_owner(fail0_owner_path)
        if not np.array_equal(fail0_owner_ids, owner_ids):
            raise RuntimeError("plane-0 rejection changed the owner map")
        if int((fail0_owner_ids == 1).sum()) < MIN_REJECT_ROUTE:
            raise RuntimeError("plane-0 rejection erased its owner-map tag")
        fail0_src_dir = run / "fail0_src_rt"
        fail0_src_dir.mkdir()
        fail0_img, fail0_src_log = capture(run, "fail0_src", fixture(), {
            "GX_T_PLANAR_SSR_FALLBACK": FALLBACK,
            "GX_T_PLANAR_CAPTURE_FAIL": "0",
            "GX_T_REFLECTION_SOURCE_MAP": "1",
            "GX_T_REFLECTION_SOURCE_STATS": "1",
            "GX_RT_VIEW": "reflection_source",
            "GX_RT_DUMP_DIR": str(fail0_src_dir),
            "GX_RT_DUMP_FRAME": str(FRAME),
            "GX_RT_DUMP_COUNT": "1",
            "GX_T_PLANAR_SSR_FALLBACK_TRACE": "1",
            "GX_SSR_AUX_TRACE": "1"})
        fail0_src = frame_dump(fail0_src_dir, "reflection_source", "fail0_src")
        fail0_id8 = source_ids(fail0_src, "fail0_src") == 8
        if int((fail0_id8 & (owner_ids == 1)).sum()) != 0:
            raise RuntimeError("plane-0 rejection still published ID 8")
        if not np.array_equal(fail0_id8[plane12], base_id8[plane12]):
            raise RuntimeError(
                "plane-0 rejection changed ID 8 on the plane-1->2 ROI")
        hdr_stable = float(np.abs(
            fail0_img[..., :3][plane12] - fallback[..., :3][plane12]).max())
        if not np.isfinite(hdr_stable) or hdr_stable > EXACT_EPSILON:
            raise RuntimeError(
                f"plane-0 rejection changed plane-1->2 HDR ({hdr_stable:.6f})")
        if not fail0_src_log.count("REFLECTION_SOURCE_MAP: frame=30 "):
            raise RuntimeError("plane-0 rejection source stats missing")

        stable_route = route & (route_origin == 3) & (route_hit == 4)
        if int(stable_route.sum()) < MIN_REJECT_ROUTE \
                or int((base_id8 & stable_route).sum()) < MIN_REJECT_ROUTE:
            raise RuntimeError("unaffected plane-3->4 route control too weak")

        fail1_ssr_path = run / "fail1_ssr.f32"
        fail1_owner_path = run / "fail1_owner.bin"
        fail1_src_dir = run / "fail1_src_rt"
        fail1_src_dir.mkdir()
        fail1_img, fail1_log = capture(run, "fail1", fixture(), {
            "GX_T_PLANAR_SSR_FALLBACK": FALLBACK,
            "GX_T_PLANAR_CAPTURE_FAIL": "1",
            "GX_T_REFLECTION_SOURCE_MAP": "1",
            "GX_T_REFLECTION_SOURCE_STATS": "1",
            "GX_T_SSR_MAP_STATS": "1",
            "GX_T_SSR_MAP_DUMP": str(fail1_ssr_path),
            "GX_T_PLANAR_OWNER_DUMP": str(fail1_owner_path),
            "GX_RT_VIEW": "reflection_source",
            "GX_RT_DUMP_DIR": str(fail1_src_dir),
            "GX_RT_DUMP_FRAME": str(FRAME),
            "GX_RT_DUMP_COUNT": "1",
            "GX_T_PLANAR_SSR_FALLBACK_TRACE": "1",
            "GX_SSR_AUX_TRACE": "1"})
        fail1_owner_ids = read_owner(fail1_owner_path)
        if not np.array_equal(fail1_owner_ids, owner_ids):
            raise RuntimeError("plane-1 rejection changed the owner map")
        plane1 = fail1_owner_ids == 2
        if int(plane1.sum()) < MIN_REJECT_ROUTE:
            raise RuntimeError("rejected plane-1 owner tag missing")
        fail1_trace = fallback_trace(fail1_log, "fail1")
        if (fail1_trace["enabled"], fail1_trace["map"],
                fail1_trace["mask"], fail1_trace["defer"]) \
                != (1, 1, 0x1d, 1):
            raise RuntimeError(f"fail1: fallback trace changed: {fail1_trace}")
        fail1_owner_trace = owner_trace(fail1_log, "fail1")
        if (fail1_owner_trace["capture0"], fail1_owner_trace["owner"],
                fail1_owner_trace["ownerMap"]) != (1, 1, 1):
            raise RuntimeError(
                f"fail1: owner trace changed: {fail1_owner_trace}")
        fail1_ssr = read_map(fail1_ssr_path)
        fail1_alpha = fail1_ssr[..., 3][plane1]
        fail1_pixels = int((fail1_alpha > 0.01).sum())
        fail1_mean = float(fail1_alpha.mean())
        if fail1_pixels < MIN_REJECT_SSR \
                or fail1_mean < MIN_REJECT_SSR_MEAN:
            raise RuntimeError(
                "rejected plane 1 lost ordinary SSR "
                f"(pixels={fail1_pixels} mean={fail1_mean:.4f})")
        fail1_defer0_path = run / "fail1_defer0_ssr.f32"
        fail1_defer0_img, fail1_defer0_log = capture(
            run, "fail1_defer0", fixture(), {
                "GX_T_PLANAR_SSR_FALLBACK": FALLBACK,
                "GX_T_PLANAR_CAPTURE_FAIL": "1",
                "GX_T_DEFER": "0",
                "GX_T_SSR_MAP_STATS": "1",
                "GX_T_SSR_MAP_DUMP": str(fail1_defer0_path),
                "GX_T_PLANAR_SSR_FALLBACK_TRACE": "1",
                "GX_SSR_AUX_TRACE": "1"})
        fail1_defer0 = read_map(fail1_defer0_path)
        fail1_defer0_trace = fallback_trace(fail1_defer0_log, "fail1_defer0")
        if (fail1_defer0_trace["enabled"], fail1_defer0_trace["map"],
                fail1_defer0_trace["mask"], fail1_defer0_trace["defer"]) \
                != (1, 1, 0x1d, 0):
            raise RuntimeError(
                f"fail1_defer0: fallback trace changed: {fail1_defer0_trace}")
        fail1_defer0_owner = owner_trace(fail1_defer0_log, "fail1_defer0")
        if (fail1_defer0_owner["capture0"], fail1_defer0_owner["owner"],
                fail1_defer0_owner["ownerMap"], fail1_defer0_owner["defer"]) \
                != (1, 0, 1, 0):
            raise RuntimeError(
                f"fail1_defer0: owner trace changed: {fail1_defer0_owner}")
        require_exact_payload("rejected plane-1 SSR map",
            fail1_ssr[plane1], fail1_defer0[plane1])
        hdr_reject = float(np.abs(
            fail1_img[..., :3][plane1] - fail1_defer0_img[..., :3][plane1]).max())
        if not np.isfinite(hdr_reject) or hdr_reject > EXACT_EPSILON:
            raise RuntimeError(
                f"rejected plane-1 HDR changed with defer ({hdr_reject:.6f})")
        fail1_src = frame_dump(fail1_src_dir, "reflection_source", "fail1")
        fail1_id8 = source_ids(fail1_src, "fail1") == 8
        if int((fail1_id8 & plane1).sum()) != 0:
            raise RuntimeError("rejected plane 1 still published ID 8")
        if not np.array_equal(fail1_id8[stable_route],
                base_id8[stable_route]):
            raise RuntimeError(
                "plane-1 rejection changed ID 8 on the unaffected ROI")
        fail1_route_path = run / "fail1_route.f32"
        _, fail1_route_log = capture(run, "fail1_route", fixture(), {
            "GX_T_PLANAR_SSR_FALLBACK": FALLBACK,
            "GX_T_PLANAR_CAPTURE_FAIL": "1",
            "GX_T_PLANAR_SSR_FALLBACK_TRACE": "1",
            "GX_SSR_AUX_TRACE": "1",
            "GX_T_SSRDEBUG": "35",
            "GX_T_SSR_MAP_STATS": "1",
            "GX_T_SSR_MAP_DUMP": str(fail1_route_path)})
        fail1_route_origin, fail1_route_hit, fail1_route = read_route_ids(
            fail1_route_path)
        if np.any(fail1_route & ((fail1_route_origin == 2)
                | (fail1_route_hit == 2))):
            raise RuntimeError(
                "plane-1 rejection still committed a route on plane 1")
        if not np.array_equal(fail1_route[stable_route],
                route[stable_route]) \
                or not np.array_equal(fail1_route_origin[stable_route],
                    route_origin[stable_route]) \
                or not np.array_equal(fail1_route_hit[stable_route],
                    route_hit[stable_route]):
            raise RuntimeError(
                "plane-1 rejection changed the unaffected plane-3->4 route")
        fail1_route_trace = fallback_trace(fail1_route_log, "fail1_route")
        if (fail1_route_trace["enabled"], fail1_route_trace["map"],
                fail1_route_trace["mask"], fail1_route_trace["defer"]) \
                != (1, 1, 0x1d, 1):
            raise RuntimeError(
                f"fail1_route: fallback trace changed: {fail1_route_trace}")

        #ai: GX-I364 — a refractive glass overlay must not reopen terminal
        #    fallback or expose SSR where its distinct opt-out marker owns.
        glass_route_path = run / "glass_route.f32"
        glass_vel_dir = run / "glass_vel_rt"
        glass_vel_dir.mkdir()
        _, glass_route_log = capture(run, "glass_route", glass_fixture(True),
            glass_env({
                "GX_T_SSRDEBUG": "35",
                "GX_T_SSR_MAP_DUMP": str(glass_route_path),
                "GX_RT_VIEW": "velocity",
                "GX_RT_DUMP_DIR": str(glass_vel_dir),
                "GX_RT_DUMP_FRAME": str(FRAME),
                "GX_RT_DUMP_COUNT": "1"}))
        velocity_trace(glass_route_log, "glass_route", 1)
        velocity = frame_dump(glass_vel_dir, "velocity", "glass_route")
        velocity_alpha = velocity[..., 3]
        if np.any(velocity_alpha < -EXACT_EPSILON) \
                or np.any(velocity_alpha > 1.0 + EXACT_EPSILON):
            raise RuntimeError("velocity glass flag out of range")
        glass_mask = velocity_alpha < 0.5
        glass_mask_count = int(glass_mask.sum())
        if glass_mask_count < MIN_GLASS_MASK:
            raise RuntimeError(
                f"glass velocity mask too small ({glass_mask_count})")
        glass_origin, glass_hit, glass_route = read_route_ids(
            glass_route_path)
        inside = plane12 & glass_mask
        outside = plane12 & ~glass_mask
        inside_count = int(inside.sum())
        outside_count = int(outside.sum())
        if inside_count < MIN_GLASS_ROUTE \
                or outside_count < MIN_GLASS_ROUTE:
            raise RuntimeError(
                "glass did not split the committed route ROI "
                f"(inside={inside_count} outside={outside_count})")
        if min(inside_count, outside_count) \
                < int(plane12_count * MIN_GLASS_SPLIT):
            raise RuntimeError(
                "glass coverage is not a half split "
                f"(inside={inside_count} outside={outside_count})")
        if int((glass_route & glass_mask).sum()) != 0:
            raise RuntimeError(
                "glass received a committed terminal fallback route")
        if not np.array_equal(glass_route[~glass_mask], route[~glass_mask]) \
                or not np.array_equal(glass_origin[~glass_mask],
                    route_origin[~glass_mask]) \
                or not np.array_equal(glass_hit[~glass_mask],
                    route_hit[~glass_mask]):
            raise RuntimeError("glass changed routes outside its mask")
        glass_route_trace = fallback_trace(glass_route_log, "glass_route")
        if (glass_route_trace["enabled"], glass_route_trace["map"],
                glass_route_trace["mask"], glass_route_trace["defer"]) \
                != (1, 1, 0x1f, 1):
            raise RuntimeError(
                f"glass_route: fallback trace changed: {glass_route_trace}")

        glass_src_dir = run / "glass_src_rt"
        glass_src_dir.mkdir()
        glass_ssr_path = run / "glass_ssr.f32"
        glass_on_img, glass_src_log = capture(run, "glass_src",
            glass_fixture(True), glass_env({
                "GX_T_REFLECTION_SOURCE_MAP": "1",
                "GX_T_REFLECTION_SOURCE_STATS": "1",
                "GX_RT_VIEW": "reflection_source",
                "GX_RT_DUMP_DIR": str(glass_src_dir),
                "GX_RT_DUMP_FRAME": str(FRAME),
                "GX_RT_DUMP_COUNT": "1",
                "GX_T_SSR_MAP_DUMP": str(glass_ssr_path)}))
        velocity_trace(glass_src_log, "glass_src", 1)
        glass_src = frame_dump(glass_src_dir, "reflection_source",
            "glass_src")
        glass_src_id = source_ids(glass_src, "glass_src")
        glass_id8 = glass_src_id == 8
        glass_ssr = read_map(glass_ssr_path)
        glass_alpha = glass_ssr[..., 3]
        if float(np.abs(glass_alpha[glass_mask]).max()) > EXACT_EPSILON:
            raise RuntimeError("SSR alpha leaked over refractive glass")
        glass_alpha_out = glass_alpha[outside]
        if int((glass_alpha_out > 0.01).sum()) < MIN_GLASS_SSR \
                or float(glass_alpha_out.mean()) < MIN_GLASS_SSR_MEAN:
            raise RuntimeError("outside glass SSR alpha witness too weak")
        glass_off_img, _ = capture(run, "glass_off", glass_fixture(True),
            glass_env({"GX_T_PLANAR_SSR_FALLBACK": "0"}))
        glass_hdr = np.abs(
            glass_on_img[..., :3] - glass_off_img[..., :3]).max(axis=2)
        if not np.isfinite(glass_hdr).all():
            raise RuntimeError("non-finite glass HDR delta")
        if float(glass_hdr[glass_mask].max()) > EXACT_EPSILON \
                or int((glass_hdr[glass_mask] > 0.001).sum()) != 0:
            raise RuntimeError("fallback changed HDR inside glass")
        if int((glass_hdr[outside] > 0.001).sum()) < MIN_GLASS_HDR \
                or float(glass_hdr[outside].mean()) < MIN_GLASS_HDR_MEAN:
            raise RuntimeError("fallback changed too little outside glass")
        base_hdr = np.abs(
            fallback[..., :3] - base[..., :3]).max(axis=2)
        for roi, label in ((inside, "inside"), (outside, "outside")):
            if int((base_hdr[roi] > 0.001).sum()) < MIN_GLASS_HDR \
                    or float(base_hdr[roi].mean()) < MIN_GLASS_HDR_MEAN:
                raise RuntimeError(
                    f"baseline fallback ROI {label} is too weak")
        if int((glass_id8 & glass_mask).sum()) != 0:
            raise RuntimeError("ID 8 published over refractive glass")
        glass_id8_out = glass_id8 & outside
        if int(glass_id8_out.sum()) < MIN_GLASS_ID8 \
                or not np.array_equal(glass_id8_out, base_id8 & outside):
            raise RuntimeError("outside glass ID 8 does not match baseline")
        restored_id8 = int((base_id8 & inside).sum())
        if restored_id8 < MIN_GLASS_ID8:
            raise RuntimeError(
                f"removing glass did not restore ID 8 ({restored_id8})")

        glass_vo_route_path = run / "glass_vo_route.f32"
        _, glass_vo_route_log = capture(
            run, "glass_vo_route", glass_fixture(True), glass_env({
                "GX_T_VELOCITY_SKIP_FROM": str(FRAME),
                "GX_T_SSRDEBUG": "35",
                "GX_T_SSR_MAP_DUMP": str(glass_vo_route_path)}))
        velocity_trace(glass_vo_route_log, "glass_vo_route", 0)
        vo_origin, vo_hit, vo_route = read_route_ids(glass_vo_route_path)
        if int((vo_route & glass_mask).sum()) != 0:
            raise RuntimeError(
                "velocity-off glass received a committed route")
        if not np.array_equal(vo_route[~glass_mask], route[~glass_mask]) \
                or not np.array_equal(vo_origin[~glass_mask],
                    route_origin[~glass_mask]) \
                or not np.array_equal(vo_hit[~glass_mask],
                    route_hit[~glass_mask]):
            raise RuntimeError(
                "velocity-off glass changed routes outside its mask")

        glass_vo_dir = run / "glass_vo_rt"
        glass_vo_dir.mkdir()
        glass_vo_ssr_path = run / "glass_vo_ssr.f32"
        glass_vo_img, glass_vo_log = capture(
            run, "glass_veloff", glass_fixture(True), glass_env({
                "GX_T_VELOCITY_SKIP_FROM": str(FRAME),
                "GX_T_REFLECTION_SOURCE_MAP": "1",
                "GX_T_REFLECTION_SOURCE_STATS": "1",
                "GX_RT_VIEW": "reflection_source",
                "GX_RT_DUMP_DIR": str(glass_vo_dir),
                "GX_RT_DUMP_FRAME": str(FRAME),
                "GX_RT_DUMP_COUNT": "1",
                "GX_T_SSR_MAP_DUMP": str(glass_vo_ssr_path)}))
        velocity_trace(glass_vo_log, "glass_vo", 0)
        glass_vo_src = frame_dump(glass_vo_dir, "reflection_source",
            "glass_veloff")
        glass_vo_id8 = source_ids(glass_vo_src, "glass_veloff") == 8
        glass_vo_ssr = read_map(glass_vo_ssr_path)
        if int((glass_vo_id8 & glass_mask).sum()) != 0:
            raise RuntimeError("velocity-off glass published ID 8")
        if not np.array_equal(glass_vo_id8 & outside, glass_id8_out):
            raise RuntimeError("velocity-off glass changed ID 8 outside")
        if float(np.abs(glass_vo_ssr[..., 3][glass_mask]).max()) \
                > EXACT_EPSILON:
            raise RuntimeError("velocity-off glass leaked SSR alpha")
        require_exact_payload("velocity-off glass SSR outside",
            glass_ssr[outside], glass_vo_ssr[outside])
        glass_vo_off_img, glass_vo_off_log = capture(
            run, "glass_vo_off", glass_fixture(True), glass_env({
                "GX_T_VELOCITY_SKIP_FROM": str(FRAME),
                "GX_T_PLANAR_SSR_FALLBACK": "0"}))
        velocity_trace(glass_vo_off_log, "glass_vo_off", 0)
        glass_vo_hdr = np.abs(
            glass_vo_img[..., :3] - glass_vo_off_img[..., :3]).max(axis=2)
        if float(glass_vo_hdr[glass_mask].max()) > EXACT_EPSILON \
                or int((glass_vo_hdr[glass_mask] > 0.001).sum()) != 0:
            raise RuntimeError("velocity-off fallback changed HDR inside glass")
        if int((glass_vo_hdr[outside] > 0.001).sum()) < MIN_GLASS_HDR \
                or float(glass_vo_hdr[outside].mean()) < MIN_GLASS_HDR_MEAN:
            raise RuntimeError(
                "velocity-off fallback changed too little outside glass")
        require_exact_payload("glass velocity-on/off HDR",
            glass_on_img, glass_vo_img)

        base_vo_dir = run / "base_vo_rt"
        base_vo_dir.mkdir()
        base_vo_ssr_path = run / "base_vo_ssr.f32"
        base_vo_img, base_vo_log = capture(
            run, "base_vo", glass_fixture(False), glass_env({
                "GX_T_VELOCITY_SKIP_FROM": str(FRAME),
                "GX_T_REFLECTION_SOURCE_MAP": "1",
                "GX_T_REFLECTION_SOURCE_STATS": "1",
                "GX_RT_VIEW": "reflection_source",
                "GX_RT_DUMP_DIR": str(base_vo_dir),
                "GX_RT_DUMP_FRAME": str(FRAME),
                "GX_RT_DUMP_COUNT": "1",
                "GX_T_SSR_MAP_DUMP": str(base_vo_ssr_path)}))
        velocity_trace(base_vo_log, "base_vo", 0)
        base_vo_src = frame_dump(base_vo_dir, "reflection_source", "base_vo")
        base_vo_id8 = source_ids(base_vo_src, "base_vo") == 8
        if not np.array_equal(base_vo_id8, base_id8):
            raise RuntimeError("velocity-off no-glass changed ID 8")
        if int((base_vo_id8 & inside).sum()) < MIN_GLASS_ID8:
            raise RuntimeError("velocity-off no-glass lost ID 8 in ROI")
        base_vo_ssr = read_map(base_vo_ssr_path)
        base_vo_alpha = base_vo_ssr[..., 3]
        if int((base_vo_alpha[inside] > 0.01).sum()) < MIN_GLASS_SSR \
                or int((base_vo_alpha[outside] > 0.01).sum()) < MIN_GLASS_SSR:
            raise RuntimeError(
                "velocity-off no-glass lost SSR alpha on the committed ROI")
        require_exact("velocity-off no-glass HDR", base_vo_img, fallback)

        print("PLANAR_SSR_FALLBACK_CHECK: PASS "
              f"changed={delta['pixels']} mean={delta['mean']:.4f} "
              f"max={delta['max']:.4f} route={int(route.sum())} "
              f"zero_owner={zero_owner} repeat=identity "
              f"mask0=identity nomap=identity nocov=identity "
              f"cov_fail=identity f0_off=identity "
              f"planar_off=identity ssr_off=identity same_plane={same_delta['pixels']} "
              f"wrong_cov={wrong_delta['pixels']} "
              f"landmark={tinted_pixels}/{tinted_off_pixels} "
              f"overlap={overlap} "
              f"plane0_reject={fail0_kept}/{plane12_count} "
              f"plane1_reject_ssr={fail1_pixels}/{fail1_mean:.4f} "
              f"glass={inside_count}/{outside_count} "
              f"glass_mask={glass_mask_count} "
              f"glass_restore={restored_id8} "
              f"base_vo_id8={int((base_vo_id8 & inside).sum())} "
              f"veloff={float(glass_vo_hdr[outside].mean()):.6f} "
              f"glass_vo_route=0")
        return 0
    except (OSError, RuntimeError, ValueError) as error:
        print(f"PLANAR_SSR_FALLBACK_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
