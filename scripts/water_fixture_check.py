#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: live validation for the generated water normal fixtures. Scroll must
#   change the water, ripple and wave maps must differ, zero normal strength
#   must match the no-map control exactly, and a repeated capture must be
#   byte-identical.
"""Check generated water normals through the live water renderer."""

import argparse
import copy
import json
from pathlib import Path
import sys
import tempfile

import numpy as np

import audit_common as audit
from water_refraction_check import capture, scene


OUT = Path("/tmp/opencode/water_fixture_check")
RIPPLE = "resources/texture/test/water_ripple_normal.png"
WAVE = "resources/texture/test/water_wave_normal.png"
SCROLL = [0.12, 0.08]
STRENGTH = 1.0


def fixture(normal_path, scroll, strength):
    document = copy.deepcopy(scene())
    document["state"].update({
        "ENABLE_SHADOWS": False,
        "ENABLE_POINT_SHADOWS": False,
        "ENABLE_REFLECTIONS": False,
        "ENABLE_SSR": False,
        "ENABLE_SSAO": False,
        "ENABLE_BLOOM": False,
        "ENABLE_FXAA": False,
        "ENABLE_TAA": False,
        "ENABLE_AGX_TONEMAP": False,
        "ENABLE_WATER": True,
    })
    document["water"].update({
        "normalMapPath": normal_path,
        "normalMapStrength": strength,
        "normalMapScale": [6.0, 6.0],
        "normalMapScroll": scroll,
        "proceduralNormalStrength": 0.0,
        "proceduralNormalScale": 1.0,
        "automaticRipples": False,
        "waveCount": 0,
        "waveAmplitudes": [0.0] * 6,
        "waveSteepness": [0.0] * 6,
    })
    return document


def capture_case(run, tag, normal_path, scroll, strength, binary):
    document = fixture(normal_path, scroll, strength)
    source = run / f"{tag}.json"
    source.write_text(json.dumps(document))
    image, log = capture(run, tag, document, binary, {
        "GX_GFX_PRESET_LOAD": str(source),
        "GX_AI_INPUT": "0.2 key 295 1",
    })
    (run / f"{tag}.log").write_text(log)
    return image


def compare(first, second):
    if first.shape != second.shape:
        raise RuntimeError(f"water capture size mismatch: {first.shape} vs {second.shape}")
    delta = np.abs(first - second)
    return {
        "max": float(delta.max()),
        "mean": float(delta.mean()),
        "changed": int((delta.max(axis=2) > 0.0).sum()),
    }


def require_change(label, metrics):
    if metrics["max"] < 1.0 or metrics["changed"] < 1000:
        raise RuntimeError(f"{label}: map/scroll change too small: {metrics}")


def require_exact(label, metrics):
    if metrics["max"] != 0.0 or metrics["changed"] != 0:
        raise RuntimeError(f"{label}: control is not exact: {metrics}")


def checks(out, binary):
    out.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    cases = {
        "ripple_stop": (RIPPLE, [0.0, 0.0], STRENGTH),
        "ripple_move": (RIPPLE, SCROLL, STRENGTH),
        "ripple_repeat": (RIPPLE, SCROLL, STRENGTH),
        "ripple_zero": (RIPPLE, SCROLL, 0.0),
        "wave_move": (WAVE, SCROLL, STRENGTH),
        "none_move": ("", SCROLL, STRENGTH),
    }
    images = {
        tag: capture_case(run, tag, *case, binary)
        for tag, case in cases.items()
    }
    metrics = {
        "scroll": compare(images["ripple_move"], images["ripple_stop"]),
        "map_identity": compare(images["ripple_move"], images["wave_move"]),
        "map_vs_none": compare(images["ripple_move"], images["none_move"]),
        "zero_vs_none": compare(images["ripple_zero"], images["none_move"]),
        "repeat": compare(images["ripple_move"], images["ripple_repeat"]),
    }
    failures = []
    for label in ("scroll", "map_identity", "map_vs_none"):
        try:
            require_change(label, metrics[label])
        except RuntimeError as error:
            failures.append(str(error))
    for label in ("zero_vs_none", "repeat"):
        try:
            require_exact(label, metrics[label])
        except RuntimeError as error:
            failures.append(str(error))
    (run / "report.json").write_text(json.dumps(metrics, indent=2) + "\n")
    if failures:
        raise RuntimeError("; ".join(failures) + f"; evidence retained at {run}")
    print("WATER_FIXTURE_CHECK: PASS "
          f"scroll={metrics['scroll']['changed']} px "
          f"map-delta={metrics['map_identity']['changed']} px "
          f"zero/repeat exact")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=audit.BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"WATER_FIXTURE_CHECK: missing binary {args.binary}", file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            checks(args.out.resolve(), args.binary.resolve())
    except (OSError, RuntimeError) as error:
        print(f"WATER_FIXTURE_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
