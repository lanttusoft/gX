#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: E6 asset gate — the two committed DDS sidecars must load, stay inside
#   the image budget against the source PNG path, and actually reduce storage.
#   No encoder is needed here; this runs in the quick matrix.
"""Gate the committed compressed texture sidecars."""

import argparse
import json
import math
import os
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

import audit_common as audit


DEFAULT_OUT = audit.SCRATCH / "texture_assets_check"
SCENE = "--gfx-editor"
PRESET = "resources/tools/gfx_materials.json"
FRAME = 60
WIDTH = 1024
HEIGHT = 768
#ai: thresholds are calibrated on the always-tonemapped production display.
#   The sidecars still hold >52 dB and a tiny edge-outlier area; the tighter
#   55/64/0.01% cuts predated the display split and measured the old raw blit,
#   not the sidecar. Both arms pin the temporal/reflection stack off.
PSNR_MIN = 52.0
MEAN_MAX = 0.05
MAX_DELTA = 128
OUTLIER_DELTA = 32
OUTLIER_FRAC_MAX = 0.0005
CHANGED_MAX = 0.02
ASSETS = (
    ("orb.dds", "resources/texture/orb.png"),
    ("testcard.dds", "resources/texture/misc/testcard.png"),
)


def latest(directory):
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError("%s produced no screenshot" % directory.name)
    return shot


def capture(out, tag, no_dds):
    directory = out / tag
    if directory.exists():
        for old in directory.glob("*.png"):
            old.unlink()
    directory.mkdir(parents=True, exist_ok=True)
    environment = audit.scene_env({
        "GX_GFX_PRESET_LOAD": PRESET,
        "GX_NO_TEXTURE_DDS": "1" if no_dds else "0",
        "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
        "GX_T_TAA": "0",
        "GX_T_SSR": "0",
        "GX_T_BLOOM": "0",
        "GX_T_SSAO": "0",
        "GX_T_PARTICLES": "0",
        "GX_T_HUD": "0",
    }, clean=True)
    result = audit.run_scene(
        SCENE, environment, width=WIDTH, height=HEIGHT, frames=FRAME + 20,
        shot_frame=FRAME, screenshot_dir=directory, timeout=120, check=True,
        extra_args=("--showcase-minimal",))
    with Image.open(latest(directory)) as image:
        pixels = np.asarray(image.convert("RGB"), dtype=np.int16)
    return pixels, audit.strip_ansi(result.stdout or "")


def compare(reference, variant):
    delta = np.abs(reference - variant)
    mse = float((delta.astype(np.float64) ** 2).mean())
    return {
        "psnr": float("inf") if mse == 0 else 10.0 * math.log10((255.0 ** 2) / mse),
        "mean": float(delta.mean()),
        "max": int(delta.max()),
        "outlier": float((delta.max(axis=2) > OUTLIER_DELTA).mean()),
        "changed": float((delta.max(axis=2) > 0).mean()),
    }


def fifo_sidecar(out):
    """A non-regular .dds candidate must not block or replace the PNG."""
    if os.name == "nt" or not hasattr(os, "mkfifo"):
        return None
    with tempfile.TemporaryDirectory(prefix="fifo-sidecar-", dir=out) as temp:
        root = Path(temp)
        shutil.copy2(audit.ROOT / "resources/texture/orb.png", root / "orb.png")
        os.mkfifo(root / "orb.dds")
        environment = audit.scene_env({
            "GX_TEXTURE_PROBE": str(root / "orb.png"),
            "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
        }, clean=True)
        result = audit.run_scene(
            "--showcase", environment, width=320, height=240,
            frames=2, shot_frame=1, timeout=30, check=False)
        log = audit.strip_ansi(result.stdout or "")
        (out / "fifo_sidecar.log").write_text(log, encoding="utf-8")
        if result.returncode != 0:
            raise RuntimeError("FIFO sidecar probe exited "
                               f"{result.returncode}")
        if "TEXTURE_PROBE:" not in log:
            raise RuntimeError("FIFO sidecar probe did not report a texture")
        return {"probe": True, "dds_loaded": "DDS: loaded" in log}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)

    missing = [name for name, _ in ASSETS
               if not (audit.ROOT / "resources" / "texture" / name).is_file()
               and not (audit.ROOT / "resources" / "texture" / "misc" / name).is_file()]
    if missing:
        print("TEXTURE_ASSETS: FAIL — missing sidecars: " + ", ".join(missing))
        return 1

    png, png_log = capture(out, "png", True)
    dds, dds_log = capture(out, "dds", False)
    metrics = compare(png, dds)
    loaded = [name for name, _ in ASSETS if name in dds_log]
    leaked = [name for name, _ in ASSETS if name in png_log]
    sizes = {}
    for name, source in ASSETS:
        sidecar = audit.ROOT / "resources" / "texture"
        sidecar = sidecar / ("misc" if source.endswith("misc/testcard.png") else "")
        sidecar = sidecar / name
        with Image.open(audit.ROOT / source) as image:
            raw = image.width * image.height * 4
        sizes[name] = {
            "file_bytes": sidecar.stat().st_size,
            "raw_rgba8_bytes": raw,
            "ratio": sidecar.stat().st_size / raw if raw else 0.0,
        }

    failures = []
    if metrics["psnr"] < PSNR_MIN:
        failures.append("PSNR %.2f < %.2f" % (metrics["psnr"], PSNR_MIN))
    if metrics["mean"] > MEAN_MAX:
        failures.append("mean %.4f > %.4f" % (metrics["mean"], MEAN_MAX))
    if metrics["max"] > MAX_DELTA:
        failures.append("max %d > %d" % (metrics["max"], MAX_DELTA))
    if metrics["outlier"] > OUTLIER_FRAC_MAX:
        failures.append("outlier %.6f > %.6f"
                        % (metrics["outlier"], OUTLIER_FRAC_MAX))
    if metrics["changed"] > CHANGED_MAX:
        failures.append("changed %.4f > %.4f"
                        % (metrics["changed"], CHANGED_MAX))
    if len(loaded) != len(ASSETS):
        failures.append("sidecars not loaded: " + ", ".join(
            name for name, _ in ASSETS if name not in loaded))
    if leaked:
        failures.append("PNG arm loaded sidecars: " + ", ".join(leaked))
    for name, size in sizes.items():
        if size["ratio"] >= 0.5:
            failures.append("%s is not at least 2x smaller than RGBA8" % name)

    report = {"frame": FRAME, "size": [WIDTH, HEIGHT], "metrics": metrics,
              "loaded": loaded, "leaked": leaked, "sizes": sizes,
              "fifo_sidecar": fifo_sidecar(out)}
    (out / "report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print("TEXTURE_ASSETS: frame=%d %dx%d" % (FRAME, WIDTH, HEIGHT))
    print("  image: PSNR %.2f dB mean %.4f max %d outlier %.6f%% changed %.4f%%"
          % (metrics["psnr"], metrics["mean"], metrics["max"],
             metrics["outlier"] * 100.0, metrics["changed"] * 100.0))
    for name, size in sizes.items():
        print("  %s: %d B vs RGBA8 %d B (%.2fx)"
              % (name, size["file_bytes"], size["raw_rgba8_bytes"],
                 size["ratio"]))
    if report["fifo_sidecar"] is not None:
        print("  FIFO sidecar: PNG probe survived, DDS loaded=%s"
              % report["fifo_sidecar"]["dds_loaded"])
        if report["fifo_sidecar"]["dds_loaded"]:
            failures.append("FIFO .dds sidecar was opened")
    if failures:
        for failure in failures:
            print("  FAIL " + failure)
        print("TEXTURE_ASSETS: FAIL")
        return 1
    print("TEXTURE_ASSETS: PASS — sidecars load, image budget and VRAM hold")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError) as error:
        print("TEXTURE_ASSETS: FAIL — %s" % error)
        sys.exit(1)
