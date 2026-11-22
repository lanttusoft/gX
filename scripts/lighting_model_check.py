#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu
# This file is part of gX. See LICENSE.

#ai: GX-I126 live five-model teapot matrix. Proves legacy equals Phong, the
#   legacy PBR alias equals explicit PBR, PBR-at-Low equals Phong-at-Low, and
#   every explicit model has teapot coverage with no near-black pixels.

import copy
import json
import re
import sys
from pathlib import Path

import numpy as np

import audit_common as audit


ROOT = audit.ROOT
PRESET = ROOT / "resources" / "tools" / "golden_teapot3.json"
WIDTH = 1024
HEIGHT = 768
FRAME = 30
GL_ERROR = re.compile(
    r"GL_DEBUG \[HIGH\].*GL_INVALID_OPERATION|"
    r"\bGL_INVALID_OPERATION\b")
BLACK_BUDGET = 0.0002


def base_env(preset):
    return audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_TAA": "0",
        "GX_T_BLOOM": "0",
        "GX_T_SSAO": "0",
        "GX_T_SSR": "0",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_EDITOR_DEFAULT_SCENE": "0",
        "GX_GFX_PANEL_SCENE": "0",
        "GX_GFX_PANEL_INSPECTOR": "0",
        "GX_GFX_PANEL_LABS": "0",
        "GX_GFX_PANEL_ASSET": "0",
        "GX_GFX_PANEL_FOOTER": "0",
    }, clean=True)


def variant(source, model, use_pbr=False, quality=None, empty=False):
    document = copy.deepcopy(source)
    if empty:
        document["models"] = document["models"][1:]
    else:
        params = document["models"][0]["params"]
        params["lightingModel"] = model
        params["usePBR"] = use_pbr
    if quality is not None:
        document["state"]["shaderQuality"] = quality
        document["state"]["qualityPreset"] = quality
    document["state"]["ENABLE_TAA"] = False
    document["state"]["ENABLE_MOTION_BLUR"] = False
    document.setdefault("bloom", {})["autoExposure"] = False
    return document


def capture(run, tag, document):
    directory = run / tag
    directory.mkdir()
    preset = run / f"{tag}.json"
    preset.write_text(json.dumps(document))
    result = audit.run_scene(
        "--gfx", base_env(preset), width=WIDTH, height=HEIGHT,
        frames=FRAME + 1, shot_frame=FRAME, screenshot_dir=directory,
        timeout=180, check=True, extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    if GL_ERROR.search(log):
        raise RuntimeError(f"{tag}: GL invalid operation in log")
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: no screenshot")
    return audit.load_rgb(shot)


def delta(first, second, roi):
    difference = np.abs(first[roi] - second[roi])
    return {
        "max": float(difference.max()),
        "mean": float(difference.mean()),
        "fraction": float((difference.max(axis=2) > 2.0).mean()),
    }


def require_exact(label, first, second):
    if not np.array_equal(first, second):
        raise RuntimeError(f"{label}: not exact")


def require_change(label, first, second, roi, mean, fraction):
    measured = delta(first, second, roi)
    if measured["mean"] < mean or measured["fraction"] < fraction:
        raise RuntimeError(f"{label}: too small: {measured}")
    return measured


def checks(out):
    out.mkdir(parents=True, exist_ok=True)
    with audit.scratch_run("lighting_model", root=out) as run:
        source = json.loads(PRESET.read_text())
        cases = {
            "empty": variant(source, -1, empty=True),
            "legacy": variant(source, -1),
            "unlit": variant(source, 0),
            "flat": variant(source, 1),
            "gouraud": variant(source, 2),
            "phong": variant(source, 3),
            "pbr": variant(source, 4),
            "legacy_pbr": variant(source, -1, use_pbr=True),
            "pbr_low": variant(source, 4, quality=0),
            "phong_low": variant(source, 3, quality=0),
        }
        images = {name: capture(run, name, document)
                  for name, document in cases.items()}

        height, width, _ = images["legacy"].shape
        roi = (slice(int(height * 0.2), int(height * 0.8)),
               slice(int(width * 0.2), int(width * 0.8)))
        empty = images["empty"]
        mask = np.max(np.abs(images["legacy"][roi] - empty[roi]),
                      axis=2) > 8.0
        coverage = float(mask.mean())
        if coverage < 0.02:
            raise RuntimeError(f"teapot mask coverage too low ({coverage:.4f})")

        for name in ("legacy", "unlit", "flat", "gouraud", "phong", "pbr"):
            pixels = images[name][roi]
            black = int(((pixels.max(axis=2) < 8) & mask).sum())
            fraction = float(black / max(1, int(mask.sum())))
            if fraction > BLACK_BUDGET:
                raise RuntimeError(
                    f"{name}: near-black teapot pixels ({fraction:.6f})")

        roundtrip_preset = run / "roundtrip_source.json"
        roundtrip_preset.write_text(json.dumps(variant(source, 4)))
        roundtrip_saved = run / "roundtrip_saved.json"
        roundtrip_env = base_env(roundtrip_preset)
        roundtrip_env["GX_GFX_PRESET_SAVE"] = str(roundtrip_saved)
        audit.run_scene("--gfx", roundtrip_env, width=WIDTH, height=HEIGHT,
                        frames=4, fps=None, timeout=180, check=True,
                        extra_args=("--gfx-editor",))
        saved_document = json.loads(roundtrip_saved.read_text())
        saved_body = saved_document.get("body", saved_document)
        saved_params = saved_body["models"][0]["params"]
        if saved_params.get("lightingModel") != 4:
            raise RuntimeError(
                "preset round-trip lost authored lightingModel: "
                f"{saved_params.get('lightingModel')!r}")
        if saved_params.get("usePBR") is not False:
            raise RuntimeError("legacy usePBR alias changed during save")

        require_exact("legacy vs Phong", images["legacy"], images["phong"])
        require_exact("legacy PBR vs explicit PBR",
                      images["legacy_pbr"], images["pbr"])
        require_exact("PBR-Low vs Phong-Low",
                      images["pbr_low"], images["phong_low"])

        unlit = require_change("Unlit vs legacy", images["legacy"],
                               images["unlit"], roi, 1.0, 0.05)
        flat = require_change("Flat vs legacy", images["legacy"],
                              images["flat"], roi, 0.2, 0.02)
        gouraud = require_change("Gouraud vs legacy", images["legacy"],
                                 images["gouraud"], roi, 0.2, 0.02)
        pbr = require_change("PBR vs legacy", images["legacy"],
                             images["pbr"], roi, 1.0, 0.02)

        print(f"mask coverage={coverage:.4f}")
        print(f"Unlit    mean={unlit['mean']:.3f} "
              f"fraction={unlit['fraction']:.4f}")
        print(f"Flat     mean={flat['mean']:.3f} "
              f"fraction={flat['fraction']:.4f}")
        print(f"Gouraud  mean={gouraud['mean']:.3f} "
              f"fraction={gouraud['fraction']:.4f}")
        print(f"PBR      mean={pbr['mean']:.3f} "
              f"fraction={pbr['fraction']:.4f}")
        print("legacy=Phong, legacyPBR=explicitPBR, PBRLow=PhongLow")


def main():
    out = audit.SCRATCH / "lighting_model"
    try:
        checks(out)
    except Exception as exc:
        print(f"LIGHTING-MODEL: FAIL — {exc}")
        return 1
    print("LIGHTING-MODEL: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
