#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I164/GX-I156 SSR receiver-F0 gate. The opt-in material prepass must
#   tint an SSR-only red metal receiver, the corrected F0 response must reach
#   beauty (not just the debug map), and the SSR-off control stays unchanged.
"""Check the SSR receiver-F0 material prepass."""

import argparse
import json
from pathlib import Path
import sys
import tempfile

import numpy as np

import audit_common as audit


ROOT = audit.ROOT
BIN = audit.BIN
OUT = audit.SCRATCH / "ssr_reflection_f0_check"
TEMPLATE = ROOT / "resources/tools/gfx_reflection_lab.json"
WIDTH = 1024
HEIGHT = 768
FRAME = 60
MIN_RED_BOUND = 20000
MAX_RED_UNBOUND = 10000
MIN_RED_DELTA = 10000
MIN_BEAUTY_RATIO_SHIFT = 0.02
MIN_BEAUTY_MEAN = 0.5
MIN_BEAUTY_PIXELS = 1000
MAX_CONTROL_MEAN = 0.05
BASE = {
    "GX_T_TAA": "0",
    "GX_T_BLOOM": "0",
    "GX_T_FOG": "0",
    "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
    "GX_NO_SETTINGS_SAVE": "1",
    "GX_T_REFLECTION_MATERIAL_TRACE": "1",
}


def fixture(ssr):
    data = json.loads(TEMPLATE.read_text())
    data["state"].update({
        "ENABLE_SSR": bool(ssr),
        "SSR_HDR": True,
        "ENABLE_REFLECTIONS": False,
        "ENABLE_PLANAR_REFLECTIONS": False,
        "ENABLE_BLOOM": False,
        "ENABLE_TAA": False,
        "ENABLE_FOG": False,
    })
    for model in data["models"]:
        params = model["params"]
        params["enableReflections"] = False
        params["planarReflection"] = False
        params["receiveSSR"] = True
        params["usePBR"] = True
        params["metalness"] = 1.0
        params["roughness"] = 0.05
        params["albedoTint"] = [230, 30, 30, 255]
    sphere = data["models"][1]["params"]
    sphere.update({
        "usePBR": True,
        "metalness": 1.0,
        "roughness": 0.05,
        "receiveSSR": True,
        "albedoTint": [230, 30, 30, 255],
    })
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


def green_mask(image):
    red, green, blue = image[:, :, 0], image[:, :, 1], image[:, :, 2]
    return (green > red + 30) & (green > blue + 20)


def red_pixels(image):
    red, green, blue = image[:, :, 0], image[:, :, 1], image[:, :, 2]
    return int(((red > green + 30) & (red > blue + 30)).sum())


def mean_rgb(image, mask):
    if int(mask.sum()) == 0:
        raise RuntimeError("empty SSR source mask")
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
    f0, f0_log = capture(run, "f0", document,
                         {"GX_T_REFLECTION_F0": "1"})
    if "SSR_MATERIAL:" not in f0_log:
        raise RuntimeError("material prepass trace missing")
    if "enabled=1" not in [line for line in f0_log.splitlines()
                           if "SSR_MATERIAL:" in line][-1]:
        raise RuntimeError("material prepass did not enable")

    debug, _ = capture(run, "source_mask", document, {
        "GX_T_REFLECTION_F0": "1", "GX_T_SSRDEBUG": "19",
        "GX_RT_VIEW": "ssr"})
    mask = green_mask(debug)
    if int(mask.sum()) < MIN_BEAUTY_PIXELS:
        raise RuntimeError(f"SSR source mask too small ({int(mask.sum())})")
    base_r, base_g, _ = mean_rgb(base, mask)
    f0_r, f0_g, _ = mean_rgb(f0, mask)
    base_ratio = base_r / max(base_g, 1e-3)
    f0_ratio = f0_r / max(f0_g, 1e-3)
    beauty = np.abs(base[mask] - f0[mask])
    beauty_mean = float(beauty.mean())
    beauty_pixels = int((beauty.max(axis=1) > 2).sum())
    if f0_ratio < base_ratio + MIN_BEAUTY_RATIO_SHIFT:
        raise RuntimeError(
            f"SSR beauty F0 response did not tint (R/G {base_ratio:.3f} -> "
            f"{f0_ratio:.3f})")
    if beauty_mean < MIN_BEAUTY_MEAN or beauty_pixels < MIN_BEAUTY_PIXELS:
        raise RuntimeError(
            f"SSR beauty F0 response too weak (mean {beauty_mean:.3f}, "
            f"pixels {beauty_pixels})")
    #ai: GX-I285 — rejected material producer must not publish current F0.
    _f0_rejected, f0_rejected_log = capture(run, "f0_rejected", document, {
        "GX_T_REFLECTION_F0": "1",
        "GX_T_MODEL_ZERO_VAO_MATERIAL_FRAME": str(FRAME),
    })
    if not any("SSR_MATERIAL:" in line and "accepted=0" in line
               for line in f0_rejected_log.splitlines()):
        raise RuntimeError("material producer rejection trace missing")
    if not any("SSR_MATERIAL_BIND:" in line and "has=0" in line
               and "f0=0" in line
               for line in f0_rejected_log.splitlines()):
        raise RuntimeError("material consumer admitted rejected F0 pass")

    bound_map, bound_log = capture(run, "f0_map", document, {
        "GX_T_REFLECTION_F0": "1", "GX_T_SSRDEBUG": "34",
        "GX_RT_VIEW": "ssr"})
    unbound_map, _ = capture(run, "f0_map_unbound", document, {
        "GX_T_REFLECTION_F0": "1", "GX_T_REFLECTION_MATERIAL_BIND": "0",
        "GX_T_SSRDEBUG": "34", "GX_RT_VIEW": "ssr"})
    red_bound = red_pixels(bound_map)
    red_unbound = red_pixels(unbound_map)
    if red_bound < MIN_RED_BOUND:
        raise RuntimeError(f"bound material map too weak ({red_bound})")
    if red_unbound > MAX_RED_UNBOUND:
        raise RuntimeError(f"unbound material map still tinted ({red_unbound})")
    if red_bound < red_unbound + MIN_RED_DELTA:
        raise RuntimeError(
            f"material binding did not drive F0 ({red_bound} vs {red_unbound})")

    control = fixture(False)
    control_base, _ = capture(run, "control_base", control,
                              {"GX_T_REFLECTION_F0": "0"})
    control_f0, _ = capture(run, "control_f0", control,
                            {"GX_T_REFLECTION_F0": "1"})
    control_mean, _, control_max = delta(control_base, control_f0)
    if control_mean > MAX_CONTROL_MEAN:
        raise RuntimeError(
            f"SSR-off control changed (mean {control_mean:.4f}, "
            f"max {control_max:.0f})")

    print("SSR_REFLECTION_F0_CHECK: PASS "
          f"bound={red_bound} unbound={red_unbound} "
          f"beauty_rg={base_ratio:.3f}->{f0_ratio:.3f} "
          f"beauty={beauty_mean:.3f}/{beauty_pixels} "
          f"control={control_mean:.4f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"SSR_REFLECTION_F0_CHECK: missing binary {args.binary}",
              file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            checks(args.out.resolve(), args.binary.resolve())
    except (OSError, RuntimeError) as error:
        print(f"SSR_REFLECTION_F0_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
