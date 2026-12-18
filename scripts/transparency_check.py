#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: known-alpha 3D transparency conformance gate. The lab renders two
#   back-to-front panes with alpha 0.5; front-only/back-only captures supply
#   the base colors, so the over-composite prediction is independent of
#   exposure and material defaults.
"""Check the known-alpha transparency lab against the over-composite law."""

import sys
import tempfile
from pathlib import Path

import numpy as np

import audit_common as audit


OUT = audit.SCRATCH / "transparency"
FRAME = 15
WIDTH = 1024
HEIGHT = 768
TOL = 4.0


def capture_directory(run, name):
    #ai: GX-I233 P3-1 — every capture lives in the current run child, never in
    #    a fixed directory that could retain previous-run screenshots.
    directory = Path(run) / name
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def capture(run, name, extra):
    directory = capture_directory(run, name)
    env = {
        "GX_SKIP_TESTS": "1",
        "GX_NO_SETTINGS_SAVE": "1",
        "GX_FIXED_DT": "0.0166666667",
    }
    env.update(extra)
    result = audit.run_scene(
        "--transparency-lab", audit.scene_env(env, clean=True),
        width=WIDTH, height=HEIGHT, frames=20, fps=60, shot_frame=FRAME,
        screenshot_dir=directory, timeout=180, check=True)
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"no capture for {name}: {result.stdout[-400:]}")
    return audit.load_rgb(shot)


def center_rgb(image):
    height, width = image.shape[:2]
    return np.asarray(image[height // 2 - 4:height // 2 + 4,
                            width // 2 - 4:width // 2 + 4]).mean(axis=(0, 1))


def check_color(label, value, requirement):
    r, g, b = (float(item) for item in value)
    if not requirement(r, g, b):
        raise RuntimeError(f"{label}: center RGB {r:.1f},{g:.1f},{b:.1f}")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with audit.scratch_run("transparency", root=OUT) as run, \
            tempfile.TemporaryDirectory(prefix="gx-transparency-",
                                        dir="/tmp/opencode"):
        front = capture(run, "front", {"GX_T_TRANSPARENCY_ONE": "front"})
        back = capture(run, "back", {"GX_T_TRANSPARENCY_ONE": "back"})
        both = capture(run, "both", {})
        swap = capture(run, "swap", {"GX_T_TRANSPARENCY_SWAP": "1"})
    front_c = center_rgb(front)
    back_c = center_rgb(back)
    both_c = center_rgb(both)
    swap_c = center_rgb(swap)

    check_color("front-only", front_c,
                lambda r, g, b: r > 40.0 and g < 5.0 and b < 5.0)
    check_color("back-only", back_c,
                lambda r, g, b: g > 40.0 and r < 5.0 and b < 5.0)
    # front red over back green: red keeps the front contribution, green is
    # attenuated by the front's alpha 0.5.
    check_color("both", both_c,
                lambda r, g, b: abs(r - front_c[0]) <= TOL
                and abs(g - back_c[1] * 0.5) <= TOL and b < 5.0)
    check_color("swap", swap_c,
                lambda r, g, b: abs(g - back_c[1]) <= TOL
                and abs(r - front_c[0] * 0.5) <= TOL and b < 5.0)

    for image in (front, back, both, swap):
        height, width = image.shape[:2]
        for x, y in ((4, 4), (width - 5, 4), (4, height - 5),
                     (width - 5, height - 5)):
            if float(np.max(image[y, x])) > 3.0:
                raise RuntimeError(f"background corner ({x},{y}) is not black")

    if not (both_c[0] > swap_c[0] and swap_c[1] > both_c[1]):
        raise RuntimeError("front/back ordering is not reflected in the composite")
    print(f"TRANSPARENCY: PASS — overlay "
          f"front={front_c[0]:.0f}/{front_c[1]:.0f} "
          f"back={back_c[0]:.0f}/{back_c[1]:.0f} "
          f"both={both_c[0]:.0f}/{both_c[1]:.0f} "
          f"swap={swap_c[0]:.0f}/{swap_c[1]:.0f}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError) as error:
        print(f"TRANSPARENCY: FAIL — {error}", file=sys.stderr)
        sys.exit(1)
