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


def curved_fixture(planar=True, nonplanar=False, ssr=False):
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
    sphere["params"]["pos"][1] = 0.45
    return data


def diff(left, right):
    delta = np.abs(left[..., :3] - right[..., :3])
    return {
        "mean": float(delta.mean()),
        "max": float(delta.max()),
        "pixels": int((delta.max(axis=2) > 0.001).sum()),
    }


def capture(run, tag, document, gate, extra_env=None):
    extra = {"GX_T_PLANAR_OWNER_GATE": "1"} if gate else {}
    if extra_env:
        extra.update(extra_env)
    return owner.capture(run, tag, document, owner=True, coverage=False,
        extra_env=extra or None)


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

    curved_off, _ = capture(run, "curved_off", curved_fixture(True, False),
        gate=False)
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

    explicit_off, _ = capture(run, "explicit_off",
        curved_fixture(True, True), gate=False)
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
          f"curved_box={legacy['pixels']}px/max{legacy['max']:.4f} "
          f"ssr_control={ssr_control['pixels']}px ssr_gate=identity")
    return 0


if __name__ == "__main__":
    sys.exit(main())
