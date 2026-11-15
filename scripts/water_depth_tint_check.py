#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: depth-based shallow-water tint gate. The fixture places a large opaque
#   plane below the water at two known depths. With the scene-depth capture
#   active, the shallow surface must stay lighter than the deep surface; the
#   density-zero and missing-depth controls must fall back exactly.
"""Check opt-in depth tint against shallow/deep known-answer fixtures."""

import argparse
import copy
import json
from pathlib import Path
import sys
import tempfile

import numpy as np

import audit_common as audit
from water_refraction_check import capture, scene
from water_pool_check import pool_mask


OUT = Path("/tmp/opencode/water_depth_tint_check")
SHALLOW = -0.5
DEEP = -4.0
DENSITY = 0.5
CHANGED_MIN = 100000
LUMA_MIN = 2.0
DELTA_MIN = 2.0
DIAG_SEPARATION = 10.0


def fixture(depth, enabled=True, density=DENSITY):
    document = copy.deepcopy(scene())
    document["state"].update({
        "ENABLE_WATER": True,
        "ENABLE_SHADOWS": False,
        "ENABLE_POINT_SHADOWS": False,
        "ENABLE_SSR": False,
        "ENABLE_SSAO": False,
        "ENABLE_BLOOM": False,
        "ENABLE_TAA": False,
        "ENABLE_FXAA": False,
        "ENABLE_AGX_TONEMAP": False,
    })
    document["water"].update({
        "poolHalfSize": 20.0,
        "waveCount": 0,
        "waveAmplitudes": [0.0] * 6,
        "waveSteepness": [0.0] * 6,
        "automaticRipples": False,
        "normalMapPath": "",
        "normalMapStrength": 0.0,
        "proceduralNormalStrength": 0.0,
        "normalMapScroll": [0.0, 0.0],
        "rippleHeightScale": 0.0,
        "sceneRefractionEnabled": True,
        "depthTintEnabled": enabled,
        "depthDensity": density,
    })
    document["models"] = [{
        "path": "resources/model/primitive/cube.glb",
        "params": {
            "pos": [0.0, depth, 0.0],
            "scale": [14.0, 0.1, 14.0],
            "rotation": [0, 0, 0],
            "textVisible": False,
            "albedoTint": [120, 120, 120, 255],
            "emissiveColor": [70, 70, 70, 255],
            "emissiveFactor": 1.0,
        },
    }]
    return document


def capture_case(run, tag, depth, binary, enabled=True, density=DENSITY,
                 diagnostic=False, missing=False):
    document = fixture(depth, enabled, density)
    source = run / f"{tag}.json"
    source.write_text(json.dumps(document))
    hooks = {
        "GX_GFX_PRESET_LOAD": str(source),
        "GX_WATER_REFRACTION": "1",
        "GX_WATER_REFRACTION_PIXELS": "0",
    }
    if diagnostic:
        hooks["GX_WATER_DEPTH_TINT_DIAGNOSTIC"] = "1"
    if missing:
        hooks["GX_WATER_REFRACTION_MISSING"] = "1"
    image, log = capture(run, tag, document, binary, hooks)
    (run / f"{tag}.log").write_text(log)
    return image, log


def luma(image):
    return image.mean(axis=2)


def changed(first, second, mask):
    delta = np.abs(first - second).max(axis=2)
    return int(((delta > 2.0) & mask).sum())


def mean_luma(image, mask):
    return float(luma(image)[mask].mean())


def mean_delta(first, second, mask):
    return float((first.astype(np.float64)
                  - second.astype(np.float64)).mean(axis=2)[mask].mean())


def require_range(label, value, minimum=None, maximum=None):
    if minimum is not None and value < minimum:
        raise RuntimeError(f"{label}: too small: {value} < {minimum}")
    if maximum is not None and value > maximum:
        raise RuntimeError(f"{label}: too large: {value} > {maximum}")


def require_exact(label, first, second):
    if np.abs(first - second).max() != 0.0:
        raise RuntimeError(f"{label}: not exact")


def source_checks():
    header = (audit.ROOT / "src/renderer/water.h").read_text()
    water = (audit.ROOT / "src/renderer/water.c").read_text()
    schema = (audit.ROOT / "src/renderer/gfx/schema.c").read_text()
    fragment = (audit.ROOT / "resources/shader/water.frag").read_text()
    panel = (audit.ROOT / "src/tools/gfx/water_panel.cpp").read_text()
    required = (
        (header, "GX_WATER_DEPTH_DENSITY_DEFAULT"),
        (header, "gX_I1 depthTintEnabled"),
        (header, "gX_F32 depthDensity"),
        (water, "water->depthTintEnabled = false"),
        (water, "water->depthDensity = GX_WATER_DEPTH_DENSITY_DEFAULT"),
        (water, "waterDepthTintEnabled"),
        (water, "waterDepthDensity"),
        (water, "waterDepthTintDiagnostic"),
        (schema, 'GX_SCHEMA_BOOL("depthTintEnabled"'),
        (schema, 'GX_SCHEMA_F32("depthDensity"'),
        (fragment, "uniform int waterDepthTintEnabled"),
        (fragment, "uniform float waterDepthDensity"),
        (fragment, "float waterSceneColumnDepth()"),
        (fragment, "exp(-depthColumn * waterDepthDensity)"),
        (fragment, "waterDepthTintDiagnostic"),
        (panel, "depth tint"),
        (panel, "depth density"),
    )
    missing = [item for source, item in required if item not in source]
    if missing:
        raise RuntimeError(f"depth-tint source wiring missing: {missing}")


def checks(out, binary):
    out.mkdir(parents=True, exist_ok=True)
    source_checks()
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    shallow_off, _ = capture_case(
        run, "shallow_off", SHALLOW, binary, enabled=False)
    shallow_on, _ = capture_case(
        run, "shallow_on", SHALLOW, binary, enabled=True)
    deep_off, _ = capture_case(
        run, "deep_off", DEEP, binary, enabled=False)
    deep_on, _ = capture_case(
        run, "deep_on", DEEP, binary, enabled=True)
    zero, _ = capture_case(
        run, "zero", DEEP, binary, enabled=True, density=0.0)
    missing, _ = capture_case(
        run, "missing", DEEP, binary, enabled=True, missing=True)
    repeat, _ = capture_case(
        run, "repeat", DEEP, binary, enabled=True)
    shallow_diag, _ = capture_case(
        run, "shallow_diag", SHALLOW, binary, enabled=True, diagnostic=True)
    deep_diag, _ = capture_case(
        run, "deep_diag", DEEP, binary, enabled=True, diagnostic=True)

    camera_data = scene()["camera"]
    plane_y = fixture(SHALLOW)["water"]["planeHeight"]
    mask = pool_mask(deep_on.shape, 20.0, plane_y, camera_data)
    if int(mask.sum()) < 100000:
        raise RuntimeError(f"water mask is too small: {int(mask.sum())}")

    metrics = {
        "mask_pixels": int(mask.sum()),
        "shallow_changed": changed(shallow_on, shallow_off, mask),
        "deep_changed": changed(deep_on, deep_off, mask),
        "shallow_luma": mean_luma(shallow_on, mask),
        "deep_luma": mean_luma(deep_on, mask),
        "shallow_delta": mean_delta(shallow_on, shallow_off, mask),
        "deep_delta": mean_delta(deep_on, deep_off, mask),
        "zero_max": float(np.abs(zero - deep_off).max()),
        "missing_max": float(np.abs(missing - deep_off).max()),
        "repeat_max": float(np.abs(repeat - deep_on).max()),
        "shallow_diag_r": float(shallow_diag[:, :, 0][mask].mean()),
        "deep_diag_r": float(deep_diag[:, :, 0][mask].mean()),
        "shallow_diag_g": float(shallow_diag[:, :, 1][mask].mean()),
        "deep_diag_g": float(deep_diag[:, :, 1][mask].mean()),
    }
    failures = []
    try:
        require_range("shallow changed", metrics["shallow_changed"],
                      minimum=CHANGED_MIN)
        require_range("deep changed", metrics["deep_changed"],
                      minimum=CHANGED_MIN)
        require_range("shallow luma", metrics["shallow_luma"],
                      minimum=metrics["deep_luma"] + LUMA_MIN)
        require_range("deep delta", metrics["shallow_delta"],
                      minimum=metrics["deep_delta"] + DELTA_MIN)
        if metrics["zero_max"] != 0.0:
            raise RuntimeError(
                f"density-zero fallback is not exact: {metrics['zero_max']}")
        if metrics["missing_max"] != 0.0:
            raise RuntimeError(
                f"missing-depth fallback is not exact: {metrics['missing_max']}")
        if metrics["repeat_max"] != 0.0:
            raise RuntimeError(
                f"depth-tint repeat is not exact: {metrics['repeat_max']}")
        require_range(
            "diagnostic shallow factor",
            metrics["shallow_diag_r"],
            minimum=metrics["deep_diag_r"] + DIAG_SEPARATION)
        require_range(
            "diagnostic deep column",
            metrics["deep_diag_g"],
            minimum=metrics["shallow_diag_g"] + DIAG_SEPARATION)
    except RuntimeError as error:
        failures.append(str(error))
    (run / "report.json").write_text(json.dumps(metrics, indent=2) + "\n")
    if failures:
        raise RuntimeError("; ".join(failures) + f"; evidence retained at {run}")
    print("WATER_DEPTH_TINT_CHECK: PASS "
          f"shallow={metrics['shallow_luma']:.1f} "
          f"deep={metrics['deep_luma']:.1f} "
          f"delta={metrics['shallow_delta']:.2f}/{metrics['deep_delta']:.2f} "
          "zero/missing/repeat exact")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=audit.BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"WATER_DEPTH_TINT_CHECK: missing binary {args.binary}",
              file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            checks(args.out.resolve(), args.binary.resolve())
    except (OSError, RuntimeError) as error:
        print(f"WATER_DEPTH_TINT_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
