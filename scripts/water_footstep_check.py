#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: shallow-pool footstep ripple gate. The water surface is forced flat
#   (waveCount 0, automatic rain off) and rippleHeightScale decides whether the
#   deterministic footstep field moves geometry; normal rings must remain at 0.
"""Check normal-only and height-scaled footstep ripples on flat water."""

import argparse
import copy
import json
from pathlib import Path
import re
import sys
import tempfile

import numpy as np

import audit_common as audit
from water_refraction_check import capture, scene


OUT = Path("/tmp/opencode/water_footstep_check")
TRACE_RE = re.compile(
    r"WATER_RIPPLE_TRACE: count=(\d+) heightScale=([0-9.]+) "
    r"heightAbsSum=([0-9.]+)")


def fixture(height_scale):
    document = copy.deepcopy(scene())
    document["state"].update({
        "ENABLE_WATER": True,
        "ENABLE_SHADOWS": False,
        "ENABLE_POINT_SHADOWS": False,
        "ENABLE_SSR": True,
        "ENABLE_SSAO": False,
        "ENABLE_BLOOM": False,
        "ENABLE_TAA": False,
        "ENABLE_FXAA": False,
        "ENABLE_AGX_TONEMAP": False,
    })
    document["water"].update({
        "waveCount": 0,
        "waveAmplitudes": [0.0] * 6,
        "waveSteepness": [0.0] * 6,
        "automaticRipples": False,
        "normalMapPath": "",
        "normalMapStrength": 0.0,
        "proceduralNormalStrength": 0.0,
        "normalMapScroll": [0.0, 0.0],
        "rippleHeightScale": height_scale,
    })
    return document


def capture_case(run, tag, height_scale, footsteps, binary):
    document = fixture(height_scale)
    source = run / f"{tag}.json"
    source.write_text(json.dumps(document))
    hooks = {
        "GX_GFX_PRESET_LOAD": str(source),
        "GX_AI_INPUT": "0.2 key 295 1",
    }
    if footsteps:
        hooks.update({
            "GX_WATER_RIPPLE_TEST": "1",
            "GX_WATER_RIPPLE_TRACE": "1",
            "GX_WATER_RIPPLE_TEST_AMP": "0.06",
        })
    image, log = capture(run, tag, document, binary, hooks)
    (run / f"{tag}.log").write_text(log)
    return image, log


def parse_trace(log):
    match = TRACE_RE.search(log)
    if not match:
        raise RuntimeError("missing WATER_RIPPLE_TRACE")
    return {
        "count": int(match.group(1)),
        "height_scale": float(match.group(2)),
        "height_abs_sum": float(match.group(3)),
    }


def compare(first, second):
    if first.shape != second.shape:
        raise RuntimeError(f"capture size mismatch: {first.shape} vs {second.shape}")
    delta = np.abs(first - second)
    return {
        "max": float(delta.max()),
        "mean": float(delta.mean()),
        "changed_2": int((delta.max(axis=2) > 2.0).sum()),
    }


def require_change(label, metrics, changed):
    if metrics["max"] < 1.0 or metrics["changed_2"] < changed:
        raise RuntimeError(f"{label}: ripple change too small: {metrics}")


def require_exact(label, metrics):
    if metrics["max"] != 0.0 or metrics["changed_2"] != 0:
        raise RuntimeError(f"{label}: repeat is not exact: {metrics}")


def require_flat_trace(trace):
    if trace["count"] < 3:
        raise RuntimeError(f"flat trace: expected at least 3 footsteps: {trace}")
    if trace["height_scale"] != 0.0 or trace["height_abs_sum"] > 1e-7:
        raise RuntimeError(f"flat trace: surface height is not flat: {trace}")


def require_height_trace(trace):
    if trace["height_scale"] != 1.0 or trace["height_abs_sum"] < 0.05:
        raise RuntimeError(f"height trace: missing ripple displacement: {trace}")


def source_checks():
    vertex = (audit.ROOT / "resources/shader/water.vert").read_text()
    ssr = (audit.ROOT / "resources/shader/gfx_ssr.frag").read_text()
    water = (audit.ROOT / "src/renderer/water.c").read_text()
    header = (audit.ROOT / "src/renderer/water.h").read_text()
    schema = (audit.ROOT / "src/renderer/gfx/schema.c").read_text()
    required = (
        (vertex, "uniform float rippleHeightScale"),
        (vertex, "rippleAmp[i] * rippleHeightScale"),
        (ssr, "uniform float waterRippleHeightScale"),
        (water, "water->rippleAmp[i] * water->rippleHeightScale"),
        (water, "gX_RendererWater_SpawnFootstepRipple"),
        (header, "SpawnFootstepRipple"),
        (schema, "rippleHeightScale"),
    )
    missing = [item for source, item in required if item not in source]
    if missing:
        raise RuntimeError(f"ripple source wiring missing: {missing}")


def checks(out, binary):
    out.mkdir(parents=True, exist_ok=True)
    source_checks()
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    off, _ = capture_case(run, "off", 0.0, False, binary)
    normal, normal_log = capture_case(run, "normal", 0.0, True, binary)
    height, height_log = capture_case(run, "height", 1.0, True, binary)
    repeat, _ = capture_case(run, "repeat", 0.0, True, binary)
    normal_trace = parse_trace(normal_log)
    height_trace = parse_trace(height_log)
    metrics = {
        "normal_vs_off": compare(normal, off),
        "height_vs_normal": compare(height, normal),
        "repeat": compare(normal, repeat),
    }
    failures = []
    try:
        require_change("normal_vs_off", metrics["normal_vs_off"], 1000)
        require_change("height_vs_normal", metrics["height_vs_normal"], 500)
        require_exact("repeat", metrics["repeat"])
        require_flat_trace(normal_trace)
        require_height_trace(height_trace)
    except RuntimeError as error:
        failures.append(str(error))
    (run / "report.json").write_text(json.dumps(metrics, indent=2) + "\n")
    if failures:
        raise RuntimeError("; ".join(failures) + f"; evidence retained at {run}")
    print("WATER_FOOTSTEP_CHECK: PASS "
          f"normal={metrics['normal_vs_off']['changed_2']} px "
          f"height-delta={metrics['height_vs_normal']['changed_2']} px "
          f"flat={normal_trace['height_abs_sum']:.6f} "
          f"height={height_trace['height_abs_sum']:.3f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=audit.BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"WATER_FOOTSTEP_CHECK: missing binary {args.binary}", file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            checks(args.out.resolve(), args.binary.resolve())
    except (OSError, RuntimeError) as error:
        print(f"WATER_FOOTSTEP_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
