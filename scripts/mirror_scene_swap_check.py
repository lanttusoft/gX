#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I202 — scene/preset replacement must invalidate mirror pair history.
#   Two presets share the camera and facing pair but use red/green emissive
#   markers; the reload arm must log a history clear and must not carry the
#   previous red marker into the new green scene's mirrors.
"""Check mirror history invalidation across a preset swap."""

import argparse
import copy
import json
import re
from pathlib import Path
import sys

import numpy as np

import audit_common as audit
import reflection_pair_mixed_check as pair


OUT = audit.SCRATCH / "mirror_scene_swap_check"
WIDTH = 640
HEIGHT = 480
RELOAD_FRAME = 30
SHOT_FRAME = 35
CLEAR_RE = re.compile(r"MIRROR: history cleared .* frame=(\d+)")


def marker(value):
    data = pair.fixture(False)
    marker_model = copy.deepcopy(data["models"][-1])
    marker_model["params"].update({
        "pos": [0.0, 1.4, 0.0],
        "scale": [0.45, 0.45, 0.45],
        "usePBR": True,
        "metalness": 0.0,
        "roughness": 1.0,
        "emissiveColor": [value[0], value[1], value[2], 255],
        "emissiveFactor": 3.0,
        "albedoTint": [0, 0, 0, 255],
    })
    data["models"].append(marker_model)
    return data


def capture(run, tag, reload=False):
    directory = run / tag
    directory.mkdir()
    first = run / (tag + "_a.json")
    second = run / (tag + "_b.json")
    first.write_text(json.dumps(marker((255, 0, 0))))
    second.write_text(json.dumps(marker((0, 255, 0))))
    environment = {
        "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
        "GX_NO_AE": "1",
        "GX_GFX_PRESET_LOAD": str(second if not reload else first),
        "GX_EDITOR_DEFAULT_SCENE": "0",
        "GX_T_MIRROR_HISTORY_TRACE": "1",
        "GX_T_PLANAR_CAPTURE_TRACE": "1",
        "GX_T_SSR": "0",
        "GX_T_SSRAUX": "0",
        "GX_T_BLOOM": "0",
        "GX_T_TAA": "0",
        "GX_T_FOG": "0",
        "GX_T_SSAO": "0",
        "GX_T_SHADOWS": "0",
    }
    if reload:
        environment["GX_GFX_PRESET_RELOAD"] = str(second)
        environment["GX_GFX_PRESET_RELOAD_FRAME"] = str(RELOAD_FRAME)
    result = audit.run_scene(
        "--gfx", audit.scene_env(environment, clean=True),
        width=WIDTH, height=HEIGHT, frames=SHOT_FRAME + 5,
        shot_frame=SHOT_FRAME, screenshot_dir=directory, timeout=240,
        check=False, extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    if result.returncode != 0:
        raise RuntimeError(f"{tag}: exit {result.returncode}")
    if "Preset loaded" not in log:
        raise RuntimeError(f"{tag}: preset did not load")
    if "GL_DEBUG [HIGH]" in log or "[ ERROR ]" in log:
        raise RuntimeError(f"{tag}: engine/GL error")
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: no screenshot")
    image = audit.load_rgb(shot)
    if not np.isfinite(image).all():
        raise RuntimeError(f"{tag}: non-finite image")
    return image, log


def red_mean(image):
    return float(image[..., 0].mean())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    try:
        with audit.settings_clean():
            with audit.scratch_run(
                    "mirror_scene_swap_check",
                    root=args.out.resolve()) as run:
                cold, cold_log = capture(run, "cold")
                swapped, swap_log = capture(run, "swap", reload=True)
                clears = [int(frame) for frame in CLEAR_RE.findall(swap_log)]
                if not any(frame >= RELOAD_FRAME for frame in clears):
                    raise RuntimeError(
                        f"preset swap did not clear mirror history: {clears}")
                cold_red = red_mean(cold)
                swap_red = red_mean(swapped)
                if swap_red > cold_red + 8.0:
                    raise RuntimeError(
                        f"previous red marker leaked into the new mirrors: "
                        f"cold_red={cold_red:.3f} swap_red={swap_red:.3f}")
                print(
                    "MIRROR_SCENE_SWAP_CHECK: PASS "
                    f"clear={max(clears)} cold_red={cold_red:.3f} "
                    f"swap_red={swap_red:.3f}")
        return 0
    except (OSError, RuntimeError, ValueError) as error:
        print(f"MIRROR_SCENE_SWAP_CHECK: FAIL — {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
