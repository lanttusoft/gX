#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: PBR night/environment source gate. A dark preset with the image skybox
#   disabled must regenerate IBL from the current dynamic cubemap, not the
#   default/day skybox asset; a point light must still produce a positive
#   PBR response.

import json
import os
from pathlib import Path
import re
import sys
import tempfile

import numpy as np

import audit_common as audit


ROOT = audit.ROOT
SOURCE_PRESET = ROOT / "resources" / "tools" / "golden_teapot3.json"
ROI = (190, 380, 350, 650)  # y0, y1, x0, x1 at 800x600


def require(value, message):
    if not value:
        raise RuntimeError(message)


def make_fixture(path, lit):
    document = json.loads(SOURCE_PRESET.read_text())
    document["models"] = [document["models"][0]]
    params = document["models"][0]["params"]
    params.update({
        "lightingModel": 4,
        "usePBR": True,
        "textVisible": False,
        "emissiveFactor": 0.0,
        "hasEmissiveMap": False,
        "enableReflections": False,
        "planarReflection": False,
    })
    document["lights"] = [] if not lit else [{
        "pos": [2.5, 3.0, 2.0],
        "dir": [-1.0, -1.0, -1.0],
        "color": [255, 255, 255, 255],
        "brightness": 8.0,
        "type": 1,
        "castShadows": False,
        "attenConst": 1.0,
        "attenLinear": 0.09,
        "attenQuad": 0.032,
        "shadowSize": 512,
    }]
    document["sun"]["brightness"] = 0.0
    document["sun"]["castShadows"] = False
    document["state"].update({
        "ENABLE_PROCEDURAL_SKY": False,
        "ENABLE_SKYBOX": False,
        "ENABLE_ENV_AMBIENT": True,
        "ENABLE_REFLECTIONS": True,
        "ENABLE_PLANAR_REFLECTIONS": False,
        "ENABLE_SSR": False,
        "ENABLE_SSAO": False,
        "ENABLE_FOG": False,
        "ENABLE_BLOOM": False,
        "ENABLE_TAA": False,
        "ENABLE_MSAA": False,
        "ENABLE_RIM": False,
        "ENABLE_LIGHTING_AMBIENT": False,
        "ENABLE_LIGHTING_DIFFUSE": True,
        "ENABLE_LIGHTING_SPECULAR": True,
        "ENABLE_NEUTRAL_DISPLAY": True,
        "ENABLE_RAW_OUTPUT": False,
        "exposure": 1.0,
    })
    document["sky"].update({
        "strength": 0.0,
        "color": [0, 0, 0, 255],
        "sunIntensity": 0.0,
    })
    document["bloom"]["autoExposure"] = False
    document["bloom"]["exposure"] = 1.0
    path.write_text(json.dumps(document, indent=2) + "\n")


def capture(root, name, lit):
    directory = root / name
    directory.mkdir(parents=True, exist_ok=True)
    preset = root / f"{name}.json"
    make_fixture(preset, lit)
    environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_IBL_SOURCE_TRACE": "1",
        "GX_GFX_PANEL_SCENE": "0",
        "GX_GFX_PANEL_INSPECTOR": "0",
        "GX_GFX_PANEL_LABS": "0",
        "GX_GFX_PANEL_ASSET": "0",
        "GX_GFX_PANEL_FOOTER": "0",
        "GX_T_HUD": "0",
        "GX_NO_AE": "1",
    }, clean=True)
    with audit.settings_preserved():
        result = audit.run_scene(
            "--gfx", environment, width=800, height=600, fps=60, frames=45,
            shot_frame=35, screenshot_dir=directory, timeout=240,
            extra_args=("--gfx-editor",))
    require(result.returncode == 0,
            f"{name}: process failed ({result.returncode})\n"
            f"{result.stdout[-3000:]}")
    log = audit.strip_ansi(result.stdout or "")
    shot = audit.newest_shot(directory)
    require(shot is not None, f"{name}: screenshot missing")
    image = audit.load_rgb(shot)
    return log, image


def source_after_preset(log):
    marker = log.find("GFX_PRESET: Preset loaded")
    require(marker >= 0, "preset load marker missing")
    return [
        (int(frame), source, int(tex))
        for frame, source, tex in re.findall(
            r"IBL_SOURCE frame=(\d+) source=(\w+) tex=(\d+)",
            log[marker:])
    ]


def roi(image):
    y0, y1, x0, x1 = ROI
    return image[y0:y1, x0:x1]


def main():
    if not audit.BIN.is_file():
        print(f"PBR_NIGHT: binary missing: {audit.BIN}", file=sys.stderr)
        return 1
    try:
        os.makedirs("/tmp/opencode", exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="pbr_night_",
                                         dir="/tmp/opencode") as temporary:
            root = Path(temporary)
            dark_log, dark_image = capture(root, "dark", False)
            lit_log, lit_image = capture(root, "lit", True)
            dark_sources = source_after_preset(dark_log)
            lit_sources = source_after_preset(lit_log)
            require(any(source == "dynamic" and tex > 0
                        for _, source, tex in dark_sources),
                    "dark preset did not regenerate IBL from the dynamic cube")
            require(not any(source == "image"
                            for _, source, _ in dark_sources),
                    "disabled image skybox still supplied the dark PBR IBL")
            require(any(source == "dynamic" and tex > 0
                        for _, source, tex in lit_sources),
                    "lit preset did not use the dynamic cube")
            dark_roi = roi(dark_image)
            lit_roi = roi(lit_image)
            dark_mean = float(dark_roi.mean())
            lit_max = float(lit_roi.max())
            dark_max = float(dark_roi.max())
            require(dark_mean < 60.0,
                    f"dark PBR teapot is still environment-lit: {dark_mean:.2f}")
            require(lit_max > dark_max + 20.0,
                    f"point light did not produce a PBR response: "
                    f"dark max={dark_max:.1f} lit max={lit_max:.1f}")
            print(f"  dark IBL source=dynamic, roi_mean={dark_mean:.2f}")
            print(f"  lit response: dark_max={dark_max:.1f} "
                  f"lit_max={lit_max:.1f}")
    except (OSError, ValueError, RuntimeError) as error:
        print(f"PBR_NIGHT: FAIL: {error}", file=sys.stderr)
        return 1
    print("PBR_NIGHT: PASS — preset/env IBL source is current; PBR still "
          "responds to a point light")
    return 0


if __name__ == "__main__":
    sys.exit(main())
