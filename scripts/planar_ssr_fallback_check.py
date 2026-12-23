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
FALLBACK = "1"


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


def capture(run, tag, document, extra_env=None):
    environment = {
        "GX_T_REFLECTION_F0": "1",
        "GX_HDRDUMP_RT": "ssr",
        # The fallback forces a full-res march; keep every control on the same
        # SSR resolution so the comparison isolates the fallback decision.
        "GX_T_SSR_RES": "1",
    }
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


def read_route(path):
    data = Path(path).read_bytes()
    if len(data) < 16 or data[:8] != b"SSRMAP01":
        raise RuntimeError("invalid SSR route dump header")
    width, height = struct.unpack_from("<II", data, 8)
    if len(data) != 16 + width * height * 16:
        raise RuntimeError("invalid SSR route dump extent")
    route = np.frombuffer(data, dtype="<f4", offset=16).reshape(
        height, width, 4)[::-1].copy()
    if not np.isfinite(route).all():
        raise RuntimeError("non-finite SSR route payload")
    origin = np.rint(np.clip(route[..., 0], 0.0, 1.0) * 255).astype(int)
    hit = np.rint(np.clip(route[..., 1], 0.0, 1.0) * 255).astype(int)
    flag = route[..., 2] > 0.5
    if int(flag.sum()) < MIN_ROUTE_PIXELS:
        raise RuntimeError(
            f"too few committed routes ({int(flag.sum())})")
    if np.any(origin[flag] <= 0) or np.any(hit[flag] <= 0):
        raise RuntimeError("committed route has a zero plane id")
    if np.any(origin[flag] == hit[flag]):
        raise RuntimeError("committed route is a same-plane/self hit")
    if np.any(origin[flag] > 6) or np.any(hit[flag] > 6):
        raise RuntimeError("committed route has an out-of-range plane id")
    return flag


def read_owner(path):
    data = Path(path).read_bytes()
    if len(data) < 16 or data[:8] != b"PLANOW01":
        raise RuntimeError("invalid owner dump header")
    width, height = struct.unpack_from("<II", data, 8)
    if len(data) != 16 + width * height * 4:
        raise RuntimeError("invalid owner dump extent")
    pixels = np.frombuffer(data, dtype=np.uint8, offset=16).reshape(
        height, width, 4)[::-1].copy()
    return pixels[..., 0]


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
        capture(run, "route", fixture(), {
            "GX_T_PLANAR_SSR_FALLBACK": FALLBACK,
            "GX_T_SSRDEBUG": "35",
            "GX_T_SSR_MAP_STATS": "1",
            "GX_T_SSR_MAP_DUMP": str(route_path)})
        route = read_route(route_path)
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

        print("PLANAR_SSR_FALLBACK_CHECK: PASS "
              f"changed={delta['pixels']} mean={delta['mean']:.4f} "
              f"max={delta['max']:.4f} route={int(route.sum())} "
              f"zero_owner={zero_owner} repeat=identity "
              f"mask0=identity nomap=identity nocov=identity "
              f"cov_fail=identity f0_off=identity "
              f"planar_off=identity ssr_off=identity same_plane={same_delta['pixels']} "
              f"wrong_cov={wrong_delta['pixels']} "
              f"landmark={tinted_pixels}/{tinted_off_pixels} "
              f"overlap={overlap}")
        return 0
    except (OSError, RuntimeError, ValueError) as error:
        print(f"PLANAR_SSR_FALLBACK_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
