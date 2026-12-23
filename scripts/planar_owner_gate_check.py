#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I168 phase 1 — the visible owner mask is the planar receiver
#   authority. A flat mirror must stay byte-identical with the gate on, a
#   curved model carrying the planar flag must be rejected (same image as
#   planar-off), and the explicit nonPlanarReflection approximation must
#   keep its existing path.
"""Check the opt-in planar owner beauty gate."""

import argparse
import json
from pathlib import Path
import re
import sys
import tempfile

import numpy as np

import audit_common as audit
import planar_owner_check as owner


ROOT = audit.ROOT
BIN = audit.BIN
OUT = audit.SCRATCH / "planar_owner_gate_check"
PRESET = ROOT / "resources/tools/axis_mirrors_ssr.json"
MIN_CURVED_PIXELS = 1000
MIN_CURVED_DELTA = 0.05
OWNER_CURVED = re.compile(
    r"PLANAR_OWNER_CURVED: frame=(\d+) curved=(\d+) flat=(\d+)")


def curved_fixture(planar=True, nonplanar=False, ssr=False,
                   receive_ssr=None):
    data = json.loads(PRESET.read_text())
    data["state"].update({
        "ENABLE_SSR": bool(ssr),
        "ENABLE_SSR_AUXVIEW": bool(ssr),
        "ENABLE_REFLECTIONS": False,
        "ENABLE_BLOOM": False,
        "ENABLE_TAA": False,
        "ENABLE_FOG": False,
        "ENABLE_SSAO": False,
        "ENABLE_SHADOWS": False,
        "ENABLE_POINT_SHADOWS": False,
    })
    sphere = data["models"][6]
    sphere["params"]["planarReflection"] = bool(planar)
    sphere["params"]["nonPlanarReflection"] = bool(nonplanar)
    if receive_ssr is not None:
        sphere["params"]["receiveSSR"] = bool(receive_ssr)
    sphere["params"]["pos"][1] = 0.45
    return data


def diff(left, right):
    delta = np.abs(left[..., :3] - right[..., :3])
    return {
        "mean": float(delta.mean()),
        "max": float(delta.max()),
        "pixels": int((delta.max(axis=2) > 0.001).sum()),
    }


def owner_curved(log, tag):
    rows = OWNER_CURVED.findall(log)
    if not rows:
        raise RuntimeError(f"{tag}: PLANAR_OWNER_CURVED trace missing")
    _frame, curved, flat = rows[-1]
    return int(curved), int(flat)


def capture(run, tag, document, gate, extra_env=None):
    extra = {"GX_T_PLANAR_OWNER_GATE": "1"} if gate else {}
    if extra_env:
        extra.update(extra_env)
    return owner.capture(run, tag, document, owner=True, coverage=False,
        extra_env=extra or None)


def screen_capture(run, tag, document, extra_env=None, ssr_debug=True):
    directory = run / tag
    directory.mkdir()
    preset = run / (tag + ".json")
    preset.write_text(json.dumps(document))
    environment = {
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
        "GX_T_BLOOM": "0",
        "GX_T_TAA": "0",
        "GX_T_SSR_RES": "1",
    }
    if ssr_debug:
        environment["GX_T_SSRDEBUG"] = "31"
    if extra_env:
        environment.update(extra_env)
    result = audit.run_scene(
        "--gfx", audit.scene_env(environment, clean=True), binary=BIN,
        width=1024, height=768, frames=31, shot_frame=30,
        screenshot_dir=directory, timeout=240, check=True,
        extra_args=("--gfx-editor",), clean=True)
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: screenshot missing")
    return audit.load_rgb(shot)


def green_mask(image):
    rgb = image[..., :3]
    red = rgb[..., 0]
    green = rgb[..., 1]
    blue = rgb[..., 2]
    return (green > 150.0) & (green > red + 60.0) & (green > blue + 60.0)


def seam_metric(image):
    mask = np.abs(image[..., 3] - 0.321) < 0.01
    eroded = mask.copy()
    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1),
                   (1, 1), (-1, -1), (1, -1), (-1, 1)):
        eroded &= np.roll(mask, (dy, dx), (0, 1))
    direction = image[..., :3] * 2.0 - 1.0
    length = np.linalg.norm(direction, axis=2)
    direction /= np.maximum(length[..., None], 1.0e-6)
    values = []
    for dy, dx in ((1, 0), (0, 1)):
        pair = eroded & np.roll(eroded, (dy, dx), (0, 1))
        left = direction[pair]
        right = np.roll(direction, (dy, dx), (0, 1))[pair]
        dot = np.clip((left * right).sum(axis=1), -1.0, 1.0)
        values.append(np.degrees(np.arccos(dot)))
    values = np.concatenate(values)
    return (float(np.percentile(values, 99.9)), float(values.max()),
        int(mask.sum()))


def green_fraction(image):
    return float(green_mask(image).mean())


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.out
    OUT.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=OUT))

    flat_off, _ = capture(run, "flat_off", owner.fixture(), gate=False)
    flat_on, _ = capture(run, "flat_on", owner.fixture(), gate=True)
    flat = diff(flat_off, flat_on)
    if flat["max"] > 0.000001:
        raise RuntimeError(
            "flat receiver changed with the owner gate: "
            f"max={flat['max']:.6f} pixels={flat['pixels']}")
    flat_offset, _ = capture(run, "flat_offset", owner.fixture(), gate=True,
        extra_env={"GX_T_PLANAR_OWNER_ID_OFFSET": "1"})
    owner_offset = diff(flat_on, flat_offset)
    if owner_offset["pixels"] < MIN_CURVED_PIXELS:
        raise RuntimeError(
            "adjacent owner id survived the exact gate: "
            f"pixels={owner_offset['pixels']}")
    #ai: GX-I285 — a rejected owner producer must not stamp a current frame.
    owner_failed, owner_failed_log = capture(
        run, "flat_owner_failed", owner.fixture(), gate=True,
        extra_env={"GX_T_MODEL_ZERO_VAO_OWNER_FRAME": str(owner.FRAME)})
    owner_failed_delta = diff(flat_on, owner_failed)
    if owner_failed_delta["pixels"] < MIN_CURVED_PIXELS:
        raise RuntimeError(
            "rejected owner producer stayed current: "
            f"pixels={owner_failed_delta['pixels']}")
    if not any("PLANAR_OWNER:" in line and "accepted=0" in line
               for line in owner_failed_log.splitlines()):
        raise RuntimeError("owner producer rejection trace missing")

    curved_off, curved_off_log = capture(run, "curved_off",
        curved_fixture(True, False), gate=False)
    flat_curved, flat_owner = owner_curved(curved_off_log, "curved_off")
    if flat_curved != 0 or flat_owner < 1000:
        raise RuntimeError(
            "flat owner map curved flag leaked or missing: "
            f"curved={flat_curved} flat={flat_owner}")
    planar_off, _ = capture(run, "curved_planar_off",
        curved_fixture(False, False), gate=False)
    curved_on, _ = capture(run, "curved_on", curved_fixture(True, False),
        gate=True)
    curved_delta = diff(curved_off, planar_off)
    if curved_delta["pixels"] < MIN_CURVED_PIXELS \
            or curved_delta["max"] < MIN_CURVED_DELTA:
        raise RuntimeError(
            "curved control did not receive the planar approximation: "
            f"{curved_delta}")
    rejected = diff(curved_on, planar_off)
    if rejected["max"] > 0.000001:
        raise RuntimeError(
            "curved model survived the owner gate: "
            f"max={rejected['max']:.6f} pixels={rejected['pixels']}")

    explicit_off, explicit_off_log = capture(run, "explicit_off",
        curved_fixture(True, True), gate=False)
    explicit_curved, explicit_flat = owner_curved(explicit_off_log,
        "explicit_off")
    if explicit_curved < 1000:
        raise RuntimeError(
            "explicit curved owner flag missing: "
            f"curved={explicit_curved} flat={explicit_flat}")
    explicit_on, _ = capture(run, "explicit_on",
        curved_fixture(True, True), gate=True)
    explicit = diff(explicit_off, explicit_on)
    if explicit["max"] > 0.000001:
        raise RuntimeError(
            "explicit nonPlanarReflection path changed with the gate: "
            f"max={explicit['max']:.6f} pixels={explicit['pixels']}")

    #ai: GX-I173 — the explicit curved path must not fall back to the legacy
    #    component-wise box; the diagnostic hook is the witness control.
    explicit_legacy, _ = capture(run, "explicit_legacy",
        curved_fixture(True, True), gate=False,
        extra_env={"GX_T_CURVED_LEGACY_BOX": "1"})
    legacy = diff(explicit_off, explicit_legacy)
    if legacy["pixels"] < MIN_CURVED_PIXELS \
            or legacy["max"] < MIN_CURVED_DELTA:
        raise RuntimeError(
            "curved exact-box path did not differ from legacy control: "
            f"{legacy}")

    #ai: GX-I173 — explicit curved receivers keep the authored SSR tier in a
    #    multi-plane scene. The receiver debug (31) colors admitted SSR
    #    receivers green; a whole-frame HDR readback is before the composite,
    #    so this arm reads the final screenshot instead.
    def curved_ssr_document(receive_ssr, enable_ssr=True):
        data = curved_fixture(True, True, enable_ssr, receive_ssr)
        data["models"] = [model for model in data["models"]
            if not model["path"].endswith("axis.glb")]
        sphere = next(model["params"] for model in data["models"]
            if model["path"].endswith("sphere.glb"))
        sphere["scale"] = [2.0, 2.0, 2.0]
        sphere["pos"][1] = 1.4
        data["ssr"]["resolutionDivisor"] = 1
        data["state"]["ENABLE_SSR"] = bool(enable_ssr)
        data["state"]["ENABLE_SSR_AUXVIEW"] = bool(enable_ssr)
        return data
    curved_ssr_on = screen_capture(run, "curved_ssr_on",
        curved_ssr_document(True))
    curved_ssr_off = screen_capture(run, "curved_ssr_off",
        curved_ssr_document(False))
    green_on = green_fraction(curved_ssr_on)
    green_off = green_fraction(curved_ssr_off)
    if green_on - green_off < 0.01:
        raise RuntimeError(
            "explicit curved receiver was not admitted to the SSR pass: "
            f"green_on={green_on:.4f} green_off={green_off:.4f}")
    #ai: GX-I173 — per-pixel witness: the forward planar confidence versus
    #    the SSR receiver mask. The weight arm disables SSR so the debug
    #    colour is not composited; the receiver mask comes from debug 31.
    default_weight_image = screen_capture(run, "curved_weight_default",
        curved_ssr_document(True, False), ssr_debug=False,
        extra_env={"GX_T_PLANAR_WEIGHT_DEBUG": "1"})
    weight_image = screen_capture(run, "curved_weight",
        curved_ssr_document(True, False), ssr_debug=False,
        extra_env={"GX_T_PLANAR_WEIGHT_DEBUG": "1",
                   "GX_T_CURVED_NORMAL_WEIGHT": "1"})
    sphere = green_mask(curved_ssr_on)
    default_weight = default_weight_image[..., 0]
    default_hit = int((sphere & (default_weight > 64.0)).sum())
    default_miss = int((sphere & (default_weight < 13.0)).sum())
    weight = weight_image[..., 0]
    photo_hit = sphere & (weight > 64.0)
    photo_miss = sphere & (weight < 13.0)
    hit_count = int(photo_hit.sum())
    miss_count = int(photo_miss.sum())
    #ai: GX-I173 — the normal-alignment diagnostic must create a real
    #    photo-miss population inside the SSR receiver mask; otherwise the
    #    curved planar photo still saturates the receiver.
    if hit_count < 500 or miss_count < 500:
        raise RuntimeError(
            "curved normal-weight witness has no photo-hit/miss split: "
            f"hit={hit_count} miss={miss_count}")

    #ai: GX-I173 — direction-encoded HDR sentinel arm. The alpha sentinel
    #    isolates the curved sphere; the eroded ROI removes its silhouette.
    direction_document = curved_ssr_document(True, False)
    dir_exact, _ = owner.capture(run, "seam_exact", direction_document,
        owner=True, coverage=False,
        extra_env={"GX_T_CURVED_DIR_DEBUG": "1"})
    dir_legacy, _ = owner.capture(run, "seam_legacy", direction_document,
        owner=True, coverage=False,
        extra_env={"GX_T_CURVED_DIR_DEBUG": "1",
                   "GX_T_CURVED_LEGACY_BOX": "1"})
    exact_p999, exact_max, exact_mask = seam_metric(dir_exact)
    legacy_p999, legacy_max, legacy_mask = seam_metric(dir_legacy)
    if exact_mask < 1000 or legacy_mask != exact_mask:
        raise RuntimeError(
            "direction seam mask missing or mismatched: "
            f"exact={exact_mask} legacy={legacy_mask}")
    if exact_p999 >= 10.0 or legacy_p999 <= 30.0:
        raise RuntimeError(
            "direction seam witness failed: "
            f"exact_p99.9={exact_p999:.2f} legacy_p99.9={legacy_p999:.2f}")

    #ai: GX-I173 — curved owner fallback diagnostic. The owner map tags the
    #    explicit curved receiver; the opt-in fallback may accept it as a
    #    terminal origin while the hit remains exact planar.
    fallback_env = {
        "GX_T_PLANAR_SSR_FALLBACK": "1",
        "GX_T_REFLECTION_F0": "1",
    }
    curved_fallback_off = screen_capture(run, "curved_fallback_off",
        curved_ssr_document(True), ssr_debug=False, extra_env=fallback_env)
    curved_fallback_on = screen_capture(run, "curved_fallback_on",
        curved_ssr_document(True), ssr_debug=False,
        extra_env={**fallback_env, "GX_T_CURVED_OWNER_FALLBACK": "1"})
    fallback_delta = np.abs(curved_fallback_on.astype(int)
        - curved_fallback_off.astype(int))
    fallback_changed = int((fallback_delta.max(axis=2) > 2).sum())
    if fallback_changed < 500:
        raise RuntimeError(
            "curved owner fallback did not change the image: "
            f"changed={fallback_changed} mean={fallback_delta.mean():.4f}")

    ssr_off, _ = capture(run, "ssr_off", curved_fixture(True, False, True),
        gate=False)
    ssr_planar_off, _ = capture(run, "ssr_planar_off",
        curved_fixture(False, False, True), gate=False)
    ssr_on, _ = capture(run, "ssr_on", curved_fixture(True, False, True),
        gate=True)
    ssr_control = diff(ssr_off, ssr_planar_off)
    if ssr_control["pixels"] < MIN_CURVED_PIXELS:
        raise RuntimeError(
            f"SSR curved control did not change: {ssr_control}")
    ssr_rejected = diff(ssr_on, ssr_planar_off)
    if ssr_rejected["max"] > 0.000001:
        raise RuntimeError(
            "curved model survived the SSR owner gate: "
            f"max={ssr_rejected['max']:.6f} pixels={ssr_rejected['pixels']}")

    print("PLANAR_OWNER_GATE_CHECK: PASS "
          f"flat=identity curved_control={curved_delta['pixels']}px/"
          f"max{curved_delta['max']:.4f} "
          f"curved_gate=identity explicit=identity "
          f"owner_offset={owner_offset['pixels']}px "
          f"curved_box={legacy['pixels']}px/max{legacy['max']:.4f} "
          f"curved_ssr=green{green_on:.4f}/{green_off:.4f} "
          f"weight={hit_count}/{miss_count} "
          f"default_weight={default_hit}/{default_miss} "
          f"seam={exact_p999:.2f}/{legacy_p999:.2f} "
          f"owner_curved={explicit_curved} "
          f"owner_fallback={fallback_changed}px/{fallback_delta.mean():.4f} "
          f"ssr_control={ssr_control['pixels']}px ssr_gate=identity")
    return 0


if __name__ == "__main__":
    sys.exit(main())
