#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#opencode: live-only normal/height/parallax material-map A/B gate. Captures run
#   through audit_common (hidden window, parallel pool, settings safety).

import copy
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

import audit_common as audit


ROOT = audit.ROOT
BIN = audit.BIN
OUT = Path("/tmp/opencode/material_maps")
RAW = OUT / "raw"
DETAIL_PRESET = ROOT / "resources/tools/gx_logo_brushed_plate.json"


def request(map_mode="flat", parallax_mode=None):
    environment = audit.scene_env({
        "GX_T_TAA": "0",
        "GX_T_FOG": "0",
        "GX_T_SSR": "0",
        "GX_T_SSAO": "0",
        "GX_T_BLOOM": "0",
        "GX_T_MATERIAL_MAPS": map_mode,
    }, clean=True)
    if parallax_mode is not None:
        environment["GX_T_PARALLAX_MODE"] = str(parallax_mode)
    return environment


def image(path):
    return audit.load_rgb(path)


def delta(a, b):
    diff = np.abs(a - b)
    return float(diff.mean()), float((diff > 2.0).any(axis=2).mean())


def main():
    requests = {
        "flat": ("--ledrow", request()),
        "normal": ("--ledrow", request("normal")),
        "parallax0": ("--ledrow", request("parallax", 0)),
        "parallax2": ("--ledrow", request("parallax", 2)),
    }
    pool = audit.CapturePool(jobs=4, raw_dir=RAW)
    shots = pool.capture_all(requests, shot_frame=180)
    missing = sorted(set(requests) - set(shots))
    if missing:
        raise RuntimeError(f"material-map captures missing: {missing}")
    frames = {name: image(path) for name, path in shots.items()}
    shapes = {frame.shape for frame in frames.values()}
    if len(shapes) != 1:
        raise RuntimeError(f"material-map capture size mismatch: {sorted(shapes)}")
    normal_delta = delta(frames["flat"], frames["normal"])
    parallax_delta = delta(frames["normal"], frames["parallax2"])
    mode_delta = delta(frames["parallax0"], frames["parallax2"])
    print("             mean delta  frac >2")
    print(f"normal       {normal_delta[0]:10.3f}  {normal_delta[1]:7.4f}")
    print(f"parallax     {parallax_delta[0]:10.3f}  {parallax_delta[1]:7.4f}")
    print(f"mode 0 -> 2  {mode_delta[0]:10.3f}  {mode_delta[1]:7.4f}")
    if normal_delta[0] < 0.10 or normal_delta[1] < 0.001:
        raise RuntimeError("normal map produced no measurable shading change")
    if parallax_delta[0] < 0.10 or parallax_delta[1] < 0.001:
        raise RuntimeError("parallax produced no measurable image change")
    if mode_delta[0] < 0.02 or mode_delta[1] < 0.0002:
        raise RuntimeError("parallax quality modes are indistinguishable")

    #ai: logo/detail overlay A/B — the same preset with the detail layers
    #    detached must leave the base brushed surface, so a nonzero delta pins
    #    both normal blending and parallax-height mixing on a real model.
    detail = json.loads(DETAIL_PRESET.read_text())
    OUT.mkdir(parents=True, exist_ok=True)

    def detail_variant(name, normal_on, height_on, keep_injected=False,
                       normal_mix=None):
        document = copy.deepcopy(detail)
        params = document["models"][0]["params"]
        params["hasDetailNormalMap"] = normal_on
        params["hasDetailHeightMap"] = height_on
        if normal_mix is not None:
            params["detailNormalMix"] = normal_mix
        if not normal_on and not keep_injected:
            params["injectedDetailNormalMapID"] = -1
        if not height_on and not keep_injected:
            params["injectedDetailHeightMapID"] = -1
        path = OUT / f"detail_{name}.json"
        path.write_text(json.dumps(document, indent=2) + "\n")
        return path

    def detail_env(path):
        #ai: the exact off/off-kept and mix A/Bs need one stable frame. With
        #    real dt and auto-exposure the extra injected textures changed the
        #    startup/adaptation trajectory and shifted the whole image by one
        #    code, which is a capture artifact rather than a detail-map leak.
        return audit.scene_env({
            "GX_T_TAA": "0",
            "GX_FIXED_DT": "0.0166666667",
            "GX_T_BLOOMAE": "0",
            "GX_GFX_PRESET_LOAD": str(path),
            "GX_GFX_PANEL_SCENE": "0",
            "GX_GFX_PANEL_INSPECTOR": "0",
            "GX_GFX_PANEL_LABS": "0",
            "GX_GFX_PANEL_ASSET": "0",
            "GX_GFX_PANEL_FOOTER": "0",
        }, clean=True)

    detail_requests = {
        "detail_off": ("--gfx", detail_env(detail_variant("off", False, False)),
                       ("--gfx-editor",)),
        "detail_normal": ("--gfx", detail_env(detail_variant("normal", True, False)),
                          ("--gfx-editor",)),
        "detail_height": ("--gfx", detail_env(detail_variant("height", False, True)),
                          ("--gfx-editor",)),
        "detail_both": ("--gfx", detail_env(detail_variant("both", True, True)),
                        ("--gfx-editor",)),
        #ai: injected IDs remain bound while the authoring flags are off; the
        #    forced-on draw path would make this differ from detail_off.
        "detail_off_kept": ("--gfx",
                            detail_env(detail_variant("off_kept", False, False,
                                                      keep_injected=True)),
                            ("--gfx-editor",)),
        "detail_mix0": ("--gfx",
                        detail_env(detail_variant("mix0", True, False,
                                                  normal_mix=0.0)),
                        ("--gfx-editor",)),
        "detail_mix1": ("--gfx",
                        detail_env(detail_variant("mix1", True, False,
                                                  normal_mix=1.0)),
                        ("--gfx-editor",)),
    }
    detail_shots = pool.capture_all(detail_requests, shot_frame=60)
    missing = sorted(set(detail_requests) - set(detail_shots))
    if missing:
        raise RuntimeError(f"detail-map captures missing: {missing}")
    detail_base = image(detail_shots["detail_off"])
    detail_results = {
        "normal": delta(detail_base, image(detail_shots["detail_normal"])),
        "height": delta(detail_base, image(detail_shots["detail_height"])),
        "both": delta(detail_base, image(detail_shots["detail_both"])),
    }
    for name in ("normal", "height", "both"):
        mean, frac = detail_results[name]
        print(f"logo {name:8s} {mean:10.3f}  {frac:7.4f}")
        if mean < 0.05 or frac < 0.0005:
            raise RuntimeError(f"detail {name} produced no measurable image change")
    kept = image(detail_shots["detail_off_kept"])
    kept_delta = delta(detail_base, kept)
    print(f"logo off-kept {kept_delta[0]:10.3f}  {kept_delta[1]:7.4f}")
    if kept_delta[0] != 0.0 or kept_delta[1] != 0.0:
        raise RuntimeError(
            "injected detail maps ignored the authored disable flags")
    mix0_delta = delta(detail_base, image(detail_shots["detail_mix0"]))
    mix1_delta = delta(image(detail_shots["detail_normal"]),
                       image(detail_shots["detail_mix1"]))
    print(f"logo mix0      {mix0_delta[0]:10.3f}  {mix0_delta[1]:7.4f}")
    print(f"logo mix1      {mix1_delta[0]:10.3f}  {mix1_delta[1]:7.4f}")
    if mix0_delta[0] != 0.0 or mix0_delta[1] != 0.0:
        raise RuntimeError("detailNormalMix=0 did not isolate the base normal")
    if mix1_delta[0] != 0.0 or mix1_delta[1] != 0.0:
        raise RuntimeError("detailNormalMix=1 did not match the detail layer")
    print("MATERIAL-MAPS: PASS")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"MATERIAL-MAPS: FAIL — {exc}")
        sys.exit(1)
