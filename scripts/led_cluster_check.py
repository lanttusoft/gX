#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I093 LED cluster LOD gate. Eight close warm point lights collapse to
#   one transient shading light; chromatic/extent splits stay separate, shadow
#   and cookie owners are never merged, and grouping off restores authored
#   shading. The image bound proves the one-light approximation stays close.

import copy
import json
from pathlib import Path
import re
import sys
import tempfile

import numpy as np

import audit_common as audit


ROOT = audit.ROOT
PRESET = ROOT / "resources" / "tools" / "gfx_led_cluster_lab.json"
WIDTH = 960
HEIGHT = 720
FRAME = 60
TRACE_RE = re.compile(
    r"LED_CLUSTER: enabled=(\d+) authored=(\d+) shading=(\d+) "
    r"clusters=(\d+) merged=(\d+) span=(\d+)")


def mutate(document, kind):
    document = copy.deepcopy(document)
    lights = document["lights"]
    if kind == "color":
        for index, light in enumerate(lights):
            light["color"] = ([255, 120, 90, 255] if index < 4
                              else [90, 170, 255, 255])
    elif kind == "extent":
        for index, light in enumerate(lights):
            light["pos"][0] += -3.5 if index < 4 else 3.5
    elif kind == "cookie":
        lights[0]["cookieEnabled"] = True
    return document


def capture(root, tag, document, extra=None):
    directory = root / tag
    directory.mkdir(exist_ok=True)
    preset = root / f"{tag}.json"
    preset.write_text(json.dumps(document))
    environment = audit.scene_env({
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_FIXED_DT": "0.0166666667",
        "GX_LED_CLUSTER_TRACE": "1",
        "GX_GFX_PANEL_SCENE": "0",
        "GX_GFX_PANEL_INSPECTOR": "0",
        "GX_GFX_PANEL_LABS": "0",
        "GX_GFX_PANEL_ASSET": "0",
        "GX_GFX_PANEL_FOOTER": "0",
    }, clean=True)
    if extra:
        environment.update(extra)
    with audit.settings_preserved():
        result = audit.run_scene(
            "--gfx", environment, width=WIDTH, height=HEIGHT, fps=None,
            frames=FRAME, shot_frame=FRAME - 5, screenshot_dir=directory,
            timeout=180, check=True, extra_args=("--gfx-editor",))
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: screenshot missing")
    image = audit.load_rgb(shot)
    log = audit.strip_ansi(result.stdout or "")
    matches = TRACE_RE.findall(log)
    if not matches:
        raise RuntimeError(f"{tag}: LED_CLUSTER trace missing")
    values = [int(value) for value in matches[-1]]
    trace = dict(zip(("enabled", "authored", "shading", "clusters",
                      "merged", "span"), values))
    return image, trace, log


def sane(tag, image):
    if float(image.mean()) < 5.0 or float(image.std()) < 5.0:
        raise RuntimeError(f"{tag}: blank/flat frame")


def require_trace(tag, trace, **expected):
    for key, value in expected.items():
        if trace[key] != value:
            raise RuntimeError(
                f"{tag}: {key} {trace[key]} != {value} ({trace})")


def image_delta(first, second):
    diff = np.abs(first.astype(np.float32) - second.astype(np.float32))
    return float(diff.mean()), float((diff > 10.0).any(axis=2).mean())


def main():
    if not audit.BIN.is_file():
        print("LED_CLUSTER_CHECK: missing binary", file=sys.stderr)
        return 1
    try:
        source = json.loads(PRESET.read_text())
        with tempfile.TemporaryDirectory(prefix="led_cluster_",
                                         dir="/tmp/opencode") as temporary:
            root = Path(temporary)
            one, one_trace, _ = capture(root, "one", source)
            off, off_trace, _ = capture(
                root, "off", source, {"GX_T_LEDCLUSTER": "0"})
            color, color_trace, _ = capture(
                root, "color", mutate(source, "color"))
            extent, extent_trace, _ = capture(
                root, "extent", mutate(source, "extent"))
            cookie, cookie_trace, _ = capture(
                root, "cookie", mutate(source, "cookie"))
            repeat, repeat_trace, _ = capture(root, "repeat", source)

            for tag, image in (("one", one), ("off", off), ("color", color),
                               ("extent", extent), ("cookie", cookie),
                               ("repeat", repeat)):
                sane(tag, image)

            require_trace("one", one_trace, enabled=1, authored=8,
                          shading=1, clusters=1, merged=8)
            require_trace("off", off_trace, enabled=0, authored=8,
                          shading=8, clusters=0, merged=0)
            require_trace("color", color_trace, enabled=1, authored=8,
                          shading=2, clusters=2, merged=8)
            require_trace("extent", extent_trace, enabled=1, authored=8,
                          shading=2, clusters=2, merged=8)
            require_trace("cookie", cookie_trace, enabled=1, authored=8,
                          shading=2, clusters=1, merged=7)
            require_trace("repeat", repeat_trace, enabled=1, authored=8,
                          shading=1, clusters=1, merged=8)

            if one_trace["shading"] > one_trace["authored"]:
                raise RuntimeError("cluster shading count exceeds authored count")
            if not np.array_equal(one, repeat):
                delta = image_delta(one, repeat)
                raise RuntimeError(
                    f"cluster capture is not deterministic: {delta}")

            off_mean, off_changed = image_delta(one, off)
            if not (0.01 <= off_mean <= 3.0) or off_changed > 0.10:
                raise RuntimeError(
                    "one-light approximation is not close: "
                    f"mean={off_mean:.3f}, changed={off_changed:.3%}")

            color_mean, color_changed = image_delta(one, color)
            if color_mean < 0.5 or color_changed < 0.01:
                raise RuntimeError(
                    "chromatic split did not change shading: "
                    f"mean={color_mean:.3f}, changed={color_changed:.3%}")

            extent_mean, extent_changed = image_delta(one, extent)
            if extent_mean < 1.0 or extent_changed < 0.05:
                raise RuntimeError(
                    "extent split did not change shading: "
                    f"mean={extent_mean:.3f}, changed={extent_changed:.3%}")
    except (OSError, ValueError, RuntimeError) as error:
        print(f"LED_CLUSTER_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    print("LED_CLUSTER_CHECK: PASS 8 lights -> 1 shade; color/extent split; "
          "cookie kept; grouping off restores 8; exact repeat")
    return 0


if __name__ == "__main__":
    sys.exit(main())
