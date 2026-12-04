#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: P1-8 — exercise the actual CPU cluster radius policy. Zero/linear-only/
#   constant/negative/non-finite branches must produce the same classification
#   consumed by the tile grid and the compute projection.
"""Check cluster radius classification against the attenuation policy."""

import argparse
import json
import math
import re
import sys
from pathlib import Path

import audit_common as audit


ROOT = audit.ROOT
PRESET = ROOT / "resources" / "tools" / "gfx_editor.json"
OUT = audit.SCRATCH / "cluster_radius_check"
WIDTH = 640
HEIGHT = 480
FRAME = 8
TRACE_RE = re.compile(
    r"CLUSTER_RADIUS: frame=(\d+) slot=(\d+) kind=(\d) distance=(\S+) "
    r"coverage=(\d) brightness=(\S+) k0=(\S+) k1=(\S+) k2=(\S+)")


def fixture():
    document = json.loads(PRESET.read_text())
    template = json.loads(json.dumps(document["lights"][0]))
    lights = []
    cases = (
        (0.001, 1.0, 0.0, 0.35),     # zero target
        (0.04, 0.1, 1.0, 0.0),       # linear-only finite
        (0.04, 0.1, 0.0, 0.0),       # constant above epsilon
        (0.04, 0.1, 0.0, -0.1),      # negative quadratic
        (0.04, 0.1, -0.1, 0.35),     # negative linear
        (0.04, 0.1, 0.0, 0.35),      # overridden to non-finite
    )
    for index, (brightness, k0, k1, k2) in enumerate(cases):
        light = json.loads(json.dumps(template))
        light.update({
            "pos": [0.0, 1.0, 0.0],
            "type": 1,
            "brightness": brightness,
            "attenConst": k0,
            "attenLinear": k1,
            "attenQuad": k2,
            "castShadows": False,
            "shadowRange": 0.0,
            "cookieEnabled": False,
        })
        light["color"] = [80 + index * 25, 200 - index * 20, 120, 255]
        lights.append(light)
    document["lights"] = lights
    document["models"] = document["models"][:1]
    document["state"].update({
        "ENABLE_CLUSTERED": True,
        "ENABLE_LED_CLUSTER": False,
        "ENABLE_SHADOWS": False,
        "ENABLE_POINT_SHADOWS": False,
        "ENABLE_ENV_AMBIENT": False,
        "ENABLE_SSR": False,
        "ENABLE_SSAO": False,
        "ENABLE_BLOOM": False,
        "ENABLE_TAA": False,
        "ENABLE_FXAA": False,
        "ENABLE_FOG": False,
        "ENABLE_VOLUME_FOG": False,
        "ENABLE_PARTICLES": False,
    })
    document["camera"] = {
        "position": [9.0, 5.0, 14.0], "target": [0.0, 1.0, 0.0],
        "up": [0.0, 1.0, 0.0], "fovy": 45.0, "projection": 0,
    }
    document["cameras"] = [{"name": "Camera 1", "description": "",
                            "view": document["camera"]}]
    return document


def capture(root):
    preset = root / "cluster_radius.json"
    preset.write_text(json.dumps(fixture()))
    environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_FRAMES": str(FRAME),
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_T_CLUSTER_RADIUS_TRACE": "1",
        "GX_T_CLUSTER_NONFINITE_SLOT": "5",
        "GX_NO_COMPUTE": "1",
        "GX_T_HUD": "0",
        "GX_NO_SETTINGS_SAVE": "1",
    }, clean=True)
    result = audit.run_scene(
        "--gfx", environment, width=WIDTH, height=HEIGHT, fps=None,
        frames=FRAME, shot_frame=None, screenshot_dir=None, timeout=180,
        check=True, extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (root / "renderer.log").write_text(log)
    return log


def parse(log):
    rows = {}
    for match in TRACE_RE.finditer(log):
        frame, slot, kind, distance, coverage, brightness, k0, k1, k2 = \
            match.groups()
        rows[int(slot)] = {
            "frame": int(frame),
            "kind": int(kind),
            "distance": float(distance),
            "coverage": int(coverage),
            "brightness": float(brightness),
            "k0": float(k0),
            "k1": float(k1),
            "k2": float(k2),
        }
    return rows


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def check(rows):
    require(len(rows) >= 6, f"only {len(rows)} radius rows")
    zero = rows[0]
    require(zero["kind"] == 0 and zero["distance"] == 0.0,
            f"zero branch wrong ({zero})")
    require(zero["coverage"] == 0, f"zero branch covered tiles ({zero})")

    linear = rows[1]
    require(linear["kind"] == 1 and math.isfinite(linear["distance"]),
            f"linear branch not finite ({linear})")
    require(abs(linear["distance"] - 9.9) < 0.01,
            f"linear radius {linear['distance']} != 9.9 ({linear})")
    require(linear["coverage"] in (1, 2),
            f"linear branch had no tile coverage ({linear})")

    for slot, label in ((2, "constant"), (3, "negative quad"),
                        (4, "negative linear"), (5, "non-finite")):
        row = rows[slot]
        require(row["kind"] == 2,
                f"{label} branch not unbounded ({row})")
        require(row["coverage"] == 2,
                f"{label} branch did not cover all tiles ({row})")
    require(math.isnan(rows[5]["k2"]),
            f"non-finite probe did not reach policy ({rows[5]})")
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    try:
        with audit.settings_preserved():
            rows = check(parse(capture(out)))
    except (OSError, RuntimeError, ValueError) as error:
        print(f"CLUSTER_RADIUS_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    print("CLUSTER_RADIUS_CHECK: PASS "
          f"zero={rows[0]['kind']} linear={rows[1]['distance']:.3f} "
          f"constant/negatives/non-finite=unbounded")
    return 0


if __name__ == "__main__":
    sys.exit(main())
