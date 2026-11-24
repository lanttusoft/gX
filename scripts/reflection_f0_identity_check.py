#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I156 forward reflection F0 identity gate. A red metal receiver must
#   tint its cubemap reflection (higher R/G), a planar dielectric/metal arm
#   must dim under F0, and a no-reflection control must remain effectively
#   unchanged. This is an opt-in contract slice, not a default promotion.
"""Check the opt-in receiver F0 response for direct reflections."""

import argparse
import json
from pathlib import Path
import sys
import tempfile

import numpy as np

import audit_common as audit


ROOT = audit.ROOT
BIN = audit.BIN
OUT = audit.SCRATCH / "reflection_f0_identity_check"
TEMPLATE = ROOT / "resources/tools/gfx_reflection_lab.json"
WIDTH = 1024
HEIGHT = 768
FRAME = 60
MIN_DYNAMIC_PIXELS = 1000
MIN_PLANAR_PIXELS = 10000
MIN_TINT_SHIFT = 0.10
MIN_PLANAR_DIM = 5.0
MAX_CONTROL_MEAN = 0.05
MAX_CONTROL_FRACTION = 0.001
BASE = {
    "GX_T_TAA": "0",
    "GX_T_BLOOM": "0",
    "GX_T_FOG": "0",
    "GX_T_SSR": "0",
    "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
    "GX_T_REFLECTION_TRACE": str(FRAME),
    "GX_NO_SETTINGS_SAVE": "1",
}


def fixture(reflective):
    data = json.loads(TEMPLATE.read_text())
    data["state"].update({
        "ENABLE_SSR": False,
        "ENABLE_REFLECTIONS": bool(reflective),
        "ENABLE_PLANAR_REFLECTIONS": bool(reflective),
        "ENABLE_BLOOM": False,
        "ENABLE_TAA": False,
        "ENABLE_FOG": False,
    })
    sphere = data["models"][1]["params"]
    sphere.update({
        "metalness": 1.0,
        "roughness": 0.05,
        "enableReflections": True,
        "receiveSSR": False,
        "albedoTint": [230, 30, 30, 255],
    })
    if not reflective:
        for model in data["models"]:
            model["params"]["enableReflections"] = False
            model["params"]["planarReflection"] = False
    return data


def capture(run, tag, document, environment=None):
    directory = run / tag
    directory.mkdir()
    path = run / (tag + ".json")
    path.write_text(json.dumps(document))
    values = {**BASE, "GX_GFX_PRESET_LOAD": str(path)}
    values.update(environment or {})
    result = audit.run_scene(
        "--gfx", audit.scene_env(values, clean=True), binary=BIN,
        width=WIDTH, height=HEIGHT, frames=FRAME + 1, shot_frame=FRAME,
        screenshot_dir=directory, timeout=240, check=True,
        extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: no screenshot")
    image = audit.load_rgb(shot)
    x, y, width, height = audit.dock_viewport(log, image.shape[1], image.shape[0])
    return image[y:y + height, x:x + width], log


def masks(image):
    red, green, blue = image[:, :, 0], image[:, :, 1], image[:, :, 2]
    return {
        "dynamic": (red > green + 30) & (blue > green + 30),
        "planar": (blue > red + 30) & (blue > green + 20),
    }


def mean_rgb(image, mask):
    if int(mask.sum()) == 0:
        raise RuntimeError("empty source mask")
    values = image[mask].mean(axis=0)
    return float(values[0]), float(values[1]), float(values[2])


def delta(first, second):
    difference = np.abs(first - second)
    return (float(difference.mean()),
            float((difference.max(axis=2) > 2).mean()),
            float(difference.max()))


def checks(out, binary):
    global BIN
    BIN = binary
    out.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    document = fixture(True)
    base, base_log = capture(run, "base", document,
                             {"GX_T_REFLECTION_F0": "0"})
    f0, _ = capture(run, "f0", document,
                    {"GX_T_REFLECTION_F0": "1"})
    debug, _ = capture(run, "debug", document,
                       {"GX_T_REFLECTION_F0": "0",
                        "GX_REFLECTION_DEBUG": "1"})
    masks_by_source = masks(debug)
    dynamic = masks_by_source["dynamic"]
    planar = masks_by_source["planar"]
    if int(dynamic.sum()) < MIN_DYNAMIC_PIXELS:
        raise RuntimeError(f"dynamic source mask too small ({int(dynamic.sum())})")
    if int(planar.sum()) < MIN_PLANAR_PIXELS:
        raise RuntimeError(f"planar source mask too small ({int(planar.sum())})")

    base_dynamic = mean_rgb(base, dynamic)
    f0_dynamic = mean_rgb(f0, dynamic)
    base_ratio = base_dynamic[0] / max(base_dynamic[1], 1e-3)
    f0_ratio = f0_dynamic[0] / max(f0_dynamic[1], 1e-3)
    if f0_ratio < base_ratio + MIN_TINT_SHIFT:
        raise RuntimeError(
            f"dynamic metal tint did not respond (R/G {base_ratio:.3f} -> "
            f"{f0_ratio:.3f})")

    base_luma = sum(mean_rgb(base, planar)) / 3.0
    f0_luma = sum(mean_rgb(f0, planar)) / 3.0
    if f0_luma > base_luma - MIN_PLANAR_DIM:
        raise RuntimeError(
            f"planar F0 arm did not dim (luma {base_luma:.3f} -> "
            f"{f0_luma:.3f})")

    control = fixture(False)
    control_base, _ = capture(run, "control_base", control,
                              {"GX_T_REFLECTION_F0": "0"})
    control_f0, _ = capture(run, "control_f0", control,
                            {"GX_T_REFLECTION_F0": "1"})
    control_mean, control_fraction, control_max = delta(control_base, control_f0)
    if control_mean > MAX_CONTROL_MEAN or control_fraction > MAX_CONTROL_FRACTION:
        raise RuntimeError(
            f"no-reflection control changed (mean {control_mean:.4f}, "
            f"fraction {control_fraction:.4%}, max {control_max:.0f})")

    print("REFLECTION_F0_IDENTITY_CHECK: PASS "
          f"dynamic R/G {base_ratio:.3f}->{f0_ratio:.3f} "
          f"planar luma {base_luma:.2f}->{f0_luma:.2f} "
          f"control mean={control_mean:.4f} max={control_max:.0f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"REFLECTION_F0_IDENTITY_CHECK: missing binary {args.binary}",
              file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            checks(args.out.resolve(), args.binary.resolve())
    except (OSError, RuntimeError) as error:
        print(f"REFLECTION_F0_IDENTITY_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
