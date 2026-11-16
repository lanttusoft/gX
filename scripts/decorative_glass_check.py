#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: live cellular decorative-glass A/B. The refractive sphere receives the
#   generated color map through the injected albedo slot and the normal map
#   through the texture heap; the control and cross-comparisons prove both
#   maps reach the surface without a generic refraction change.
"""Check cellular decorative-glass color/normal maps through the live renderer."""

import argparse
import copy
import json
from pathlib import Path
import sys
import tempfile

import numpy as np

import audit_common as audit
from glass_refraction_check import fixture as glass_fixture
from water_refraction_check import capture


OUT = Path("/tmp/opencode/decorative_glass_check")
COLOR = "resources/texture/test/decorative_glass_color.png"
NORMAL = "resources/texture/test/decorative_glass_normal.png"


def fixture(color_path, normal_path):
    document, index = glass_fixture()
    document = copy.deepcopy(document)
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
    })
    model = document["models"][index]
    model["useTextures"] = True
    model["textureID"] = [-1] * 8
    model["texturePurpose"] = [-1] * 8
    textures = []
    if color_path:
        textures.append({"path": color_path})
        model["textureID"][0] = len(textures) - 1
        model["texturePurpose"][0] = 0
    if normal_path:
        textures.append({"path": normal_path})
        model["params"]["injectedNormalMapID"] = len(textures) - 1
    else:
        model["params"]["injectedNormalMapID"] = -1
    document["textures"] = textures
    model["params"].update({
        "normalMapFactor": 1.0,
        "normalMapScale": [6.0, 6.0],
    })
    return document


def capture_case(run, tag, color_path, normal_path, binary):
    document = fixture(color_path, normal_path)
    image, log = capture(run, tag, document, binary, {
        "GX_AI_INPUT": "0.2 key 295 1",
    })
    (run / f"{tag}.log").write_text(log)
    return image


def compare(first, second):
    if first.shape != second.shape:
        raise RuntimeError(
            f"glass capture size mismatch: {first.shape} vs {second.shape}")
    delta = np.abs(first - second)
    return {
        "max": float(delta.max()),
        "mean": float(delta.mean()),
        "changed_2": int((delta.max(axis=2) > 2.0).sum()),
    }


def require_change(label, metrics, changed):
    if metrics["max"] < 1.0 or metrics["changed_2"] < changed:
        raise RuntimeError(f"{label}: glass map effect too small: {metrics}")


def require_exact(label, metrics):
    if metrics["max"] != 0.0 or metrics["changed_2"] != 0:
        raise RuntimeError(f"{label}: repeat is not exact: {metrics}")


def checks(out, binary):
    out.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    cases = {
        "none": capture_case(run, "none", None, None, binary),
        "color": capture_case(run, "color", COLOR, None, binary),
        "normal": capture_case(run, "normal", None, NORMAL, binary),
        "both": capture_case(run, "both", COLOR, NORMAL, binary),
        "repeat": capture_case(run, "repeat", COLOR, NORMAL, binary),
    }
    metrics = {
        "color_vs_none": compare(cases["color"], cases["none"]),
        "normal_vs_none": compare(cases["normal"], cases["none"]),
        "both_vs_color": compare(cases["both"], cases["color"]),
        "both_vs_normal": compare(cases["both"], cases["normal"]),
        "repeat": compare(cases["both"], cases["repeat"]),
    }
    failures = []
    try:
        require_change("color_vs_none", metrics["color_vs_none"], 1000)
        require_change("normal_vs_none", metrics["normal_vs_none"], 1000)
        require_change("both_vs_color", metrics["both_vs_color"], 1000)
        require_change("both_vs_normal", metrics["both_vs_normal"], 1000)
        require_exact("repeat", metrics["repeat"])
    except RuntimeError as error:
        failures.append(str(error))
    (run / "report.json").write_text(json.dumps(metrics, indent=2) + "\n")
    if failures:
        raise RuntimeError("; ".join(failures) + f"; evidence retained at {run}")
    print("DECORATIVE_GLASS_CHECK: PASS "
          f"color={metrics['color_vs_none']['changed_2']} px "
          f"normal={metrics['normal_vs_none']['changed_2']} px "
          f"both-vs-color={metrics['both_vs_color']['changed_2']} px "
          f"both-vs-normal={metrics['both_vs_normal']['changed_2']} px "
          "repeat exact")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=audit.BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"DECORATIVE_GLASS_CHECK: missing binary {args.binary}",
              file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            checks(args.out.resolve(), args.binary.resolve())
    except (OSError, RuntimeError) as error:
        print(f"DECORATIVE_GLASS_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
