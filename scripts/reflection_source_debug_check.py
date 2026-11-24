#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I162 reflection source hierarchy/debug gate. Forward tiers are traced
#   and color-coded; SSR has a matching source palette. Debug-off must be
#   byte-identical and each expected tier must move its palette color.
"""Check the reflection source hierarchy trace and debug palette."""

import argparse
import json
from pathlib import Path
import sys
import tempfile

import numpy as np

import audit_common as audit


ROOT = audit.ROOT
BIN = audit.BIN
OUT = audit.SCRATCH / "reflection_source_debug_check"
WIDTH = 1024
HEIGHT = 768
FRAME = 60
PALETTE_MIN = 500
BASE = {
    "GX_T_TAA": "0",
    "GX_T_BLOOM": "0",
    "GX_T_FOG": "0",
    "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
    "GX_T_REFLECTION_TRACE": str(FRAME),
    "GX_NO_SETTINGS_SAVE": "1",
}


def capture(run, tag, scene, environment=None, preset=None):
    directory = run / tag
    directory.mkdir()
    values = dict(BASE)
    values.update(environment or {})
    extra = ("--gfx-editor",)
    if preset is not None:
        path = run / (tag + ".json")
        path.write_text(json.dumps(preset))
        values["GX_GFX_PRESET_LOAD"] = str(path)
        extra = ("--gfx-editor",)
    result = audit.run_scene(
        scene, audit.scene_env(values, clean=True), binary=BIN,
        width=WIDTH, height=HEIGHT, frames=FRAME + 1, shot_frame=FRAME,
        screenshot_dir=directory, timeout=240, check=True,
        extra_args=extra)
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: no screenshot")
    image = audit.load_rgb(shot)
    x, y, width, height = audit.dock_viewport(log, image.shape[1], image.shape[0])
    return image[y:y + height, x:x + width], log


def colors(image):
    red, green, blue = image[:, :, 0], image[:, :, 1], image[:, :, 2]
    return {
        "blue": int(((blue > red + 30) & (blue > green + 20)).sum()),
        "orange": int(((red > green + 30) & (green > blue + 20)).sum()),
        "magenta": int(((red > green + 30) & (blue > green + 30)).sum()),
        "green": int(((green > red + 30) & (green > blue + 20)).sum()),
        "cyan": int(((green > red + 30) & (blue > red + 30)).sum()),
    }


def delta(first, second):
    difference = np.abs(first - second)
    return float(difference.mean()), float(difference.max())


def source_set(log):
    found = set()
    for line in (log or "").splitlines():
        if "REFLECTION_SOURCE:" not in line:
            continue
        marker = "source="
        start = line.find(marker)
        if start < 0:
            continue
        found.add(line[start + len(marker):].split()[0])
    return found


def require_source(label, log, expected):
    found = source_set(log)
    if expected not in found:
        raise RuntimeError(f"{label}: missing source {expected} ({sorted(found)})")
    return found


def require_palette(label, debug, normal, color, minimum=PALETTE_MIN):
    debug_count = colors(debug)[color]
    normal_count = colors(normal)[color]
    if debug_count < normal_count + minimum:
        raise RuntimeError(
            f"{label}: {color} {debug_count} vs baseline {normal_count} "
            f"(need +{minimum})")
    return debug_count - normal_count


def checks(out, binary):
    global BIN
    BIN = binary
    out.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    axis = json.loads((ROOT / "resources/tools/axis_mirrors.json").read_text())
    axis_normal, _ = capture(run, "axis_normal", "--gfx", preset=axis)
    axis_debug, axis_log = capture(
        run, "axis_debug", "--gfx", {"GX_REFLECTION_DEBUG": "1"},
        preset=axis)
    require_source("planar", axis_log, "planar")
    planar_extra = require_palette("planar", axis_debug, axis_normal, "blue")

    show_normal, _ = capture(
        run, "show_normal", "--showcase", {"GX_T_SSR": "0"})
    show_off, _ = capture(
        run, "show_off", "--showcase",
        {"GX_T_SSR": "0", "GX_REFLECTION_DEBUG": "0"})
    off_mean, off_max = delta(show_normal, show_off)
    if off_mean != 0.0 or off_max != 0.0:
        raise RuntimeError(
            f"debug off changed the frame (mean {off_mean:.3f}, max {off_max:.0f})")

    dynamic, dynamic_log = capture(
        run, "dynamic", "--showcase",
        {"GX_T_SSR": "0", "GX_PROBE_GRID": "0",
         "GX_REFLECTION_DEBUG": "1"})
    require_source("dynamic", dynamic_log, "dynamic")
    dynamic_extra = require_palette(
        "dynamic", dynamic, show_normal, "magenta", 5000)

    probe, probe_log = capture(
        run, "probe", "--showcase",
        {"GX_T_SSR": "0", "GX_PROBE_GRID": "1", "GX_PROBE_SIZE": "128",
         "GX_REFLECTION_DEBUG": "1"})
    found = source_set(probe_log)
    if "probeA" not in found and "probeB" not in found:
        raise RuntimeError(f"probe: missing probe tier ({sorted(found)})")
    probe_extra = require_palette("probe", probe, show_normal, "orange", 5000)

    ssr, _ = capture(
        run, "ssr", "--showcase",
        {"GX_T_SSR": "1", "GX_T_SSRDEBUG": "19", "GX_RT_VIEW": "ssr"})
    ssr_colors = colors(ssr)
    if ssr_colors["green"] < 1000 or ssr_colors["cyan"] < 1000:
        raise RuntimeError(f"SSR source palette missing hit/sky {ssr_colors}")

    print("REFLECTION_SOURCE_DEBUG_CHECK: PASS "
          f"planar+{planar_extra} dynamic+{dynamic_extra} "
          f"probe+{probe_extra} "
          f"ssr green={ssr_colors['green']} cyan={ssr_colors['cyan']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"REFLECTION_SOURCE_DEBUG_CHECK: missing binary {args.binary}",
              file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            checks(args.out.resolve(), args.binary.resolve())
    except (OSError, RuntimeError) as error:
        print(f"REFLECTION_SOURCE_DEBUG_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
