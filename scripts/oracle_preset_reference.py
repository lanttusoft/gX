#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I167 — ideal-mirror oracle reference for a loaded GFX preset.
#   The reference replaces the full-resolution HDR scene; planar receivers
#   become ideal mirrors so mirror-in-mirror content is visible. This is a
#   visibility reference for planar capture holes and the later planar->SSR
#   fallback, not production color/coverage parity or a reflection path.
"""Capture and gate the opt-in oracle preset reflection reference."""

import argparse
import json
from pathlib import Path
import struct
import sys
import tempfile

import numpy as np
from PIL import Image

import audit_common as audit


ROOT = audit.ROOT
BIN = audit.BIN
OUT = audit.SCRATCH / "oracle_preset_reference"
PRESET = ROOT / "resources/tools/axis_mirrors_ssr.json"
WIDTH = 1024
HEIGHT = 768
FRAME = 60
MIN_MIRROR_COVERAGE = 0.50
MIN_BOUNCE_CHANGED = 0.05
MIN_MOVED_CHANGED = 0.02
MIN_REFERENCE_DELTA = 0.01
MIN_FLAG_CHANGED = 0.02
BOUNCE_DELTA = 0.01
MOVED_DELTA = 0.005
FLAG_DELTA = 0.01


def fixture(floor_planar=True, floor_metalness=0.5):
    #opencode: strip consumers that would overwrite the oracle image after
    #   the pass, so the HDR dump is the reference alone.
    data = json.loads(PRESET.read_text())
    data["models"][1]["params"]["planarReflection"] = floor_planar
    data["models"][1]["params"]["metalness"] = floor_metalness
    data["state"].update({
        "ENABLE_SSR": False,
        "ENABLE_REFLECTIONS": False,
        "ENABLE_BLOOM": False,
        "ENABLE_TAA": False,
        "ENABLE_FOG": False,
        "ENABLE_SSAO": False,
        "ENABLE_SHADOWS": False,
        "ENABLE_POINT_SHADOWS": False,
    })
    return data


def read_hdr(path):
    with open(path, "rb") as stream:
        magic, width, height, channels = struct.unpack("<8sIII",
            stream.read(20))
        payload = np.frombuffer(stream.read(), dtype="<f4")
    if magic != b"GXHDR1\x00\x00":
        raise RuntimeError(f"{path}: invalid HDR magic {magic!r}")
    if (width, height, channels) != (WIDTH, HEIGHT, 4):
        raise RuntimeError(
            f"{path}: unexpected extent {width}x{height}x{channels}")
    if payload.size != width * height * channels:
        raise RuntimeError(f"{path}: truncated HDR payload")
    #opencode: HDR dumps are bottom-up; flip once for image-space checks.
    image = payload.reshape(height, width, channels)[::-1].copy()
    if not np.isfinite(image).all():
        raise RuntimeError(f"{path}: nonfinite HDR pixels")
    return image


def capture(run, tag, document, reference=True, only=False, bounces=4,
            all_mirrors=False):
    directory = run / tag
    directory.mkdir()
    preset = run / (tag + ".json")
    preset.write_text(json.dumps(document))
    hdr = directory / "scene.hdr"
    environment = {
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_GL43_CONTEXT": "1",
        "GX_T_ORACLE_GPU_REFERENCE": "1" if reference else "0",
        "GX_T_ORACLE_GPU_REFERENCE_ONLY": "1" if only else "0",
        "GX_T_ORACLE_GPU_REFERENCE_ALL": "1" if all_mirrors else "0",
        "GX_T_ORACLE_GPU_REFERENCE_BOUNCES": str(bounces),
        "GX_T_ORACLE_GPU_REFERENCE_TRACE": "1" if reference else "0",
        "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
        "GX_T_HDRDUMP": "1",
        "GX_HDRDUMP_FRAME": str(FRAME),
        "GX_HDRDUMP_PATH": str(hdr),
        "GX_T_BLOOM": "0",
        "GX_T_TAA": "0",
        "GX_T_FOG": "0",
        "GX_T_SSAO": "0",
        "GX_T_SHADOWS": "0",
        "GX_T_POINT_SHADOWS": "0",
        "GX_T_ENVAMBIENT": "0",
        "GX_T_SKY": "0",
    }
    result = audit.run_scene(
        "--gfx", audit.scene_env(environment, clean=True), binary=BIN,
        width=WIDTH, height=HEIGHT, frames=FRAME + 1, shot_frame=FRAME,
        timeout=300, check=True, extra_args=("--gfx-editor",),
        clean=True)
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    if reference and "compute compile OK" not in log:
        raise RuntimeError(f"{tag}: GL4.3 oracle compute did not compile")
    if reference and "ORACLE_REFERENCE:" not in log:
        raise RuntimeError(f"{tag}: oracle reference dispatch trace missing")
    if "Preset loaded" not in log:
        raise RuntimeError(f"{tag}: preset did not load")
    if not hdr.is_file():
        raise RuntimeError(f"{tag}: HDR dump missing")
    return read_hdr(hdr), log


def display_png(hdr, path):
    #opencode: a readable diagnostic image; the HDR dump stays authoritative.
    rgb = np.maximum(hdr[:, :, :3], 0.0) * 0.8
    aces = np.clip((rgb * (2.51 * rgb + 0.03))
        / (rgb * (2.43 * rgb + 0.59) + 0.14), 0.0, 1.0)
    image = (np.power(aces, 1.0 / 2.2) * 255.0).astype(np.uint8)
    Image.fromarray(image).save(path)


def changed_fraction(first, second, cut):
    delta = np.abs(first[..., :3] - second[..., :3]).mean(axis=2)
    return float((delta > cut).mean()), float(delta.mean())


def main():
    global OUT
    parser = argparse.ArgumentParser(
        description="Capture the oracle preset reflection reference.")
    parser.add_argument("--out", type=Path, default=None,
                        help="output directory (default: audit scratch)")
    args = parser.parse_args()
    if args.out is not None:
        OUT = args.out
    OUT.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=OUT))
    document = fixture()

    beauty, _ = capture(run, "reference_a", document)
    repeat, _ = capture(run, "reference_b", document)
    only_four, _ = capture(run, "reflection_only_four", document,
        only=True, bounces=4)
    only_two, _ = capture(run, "reflection_only_two", document,
        only=True, bounces=2)
    only_one, _ = capture(run, "reflection_only_one", document,
        only=True, bounces=1)
    raster, _ = capture(run, "raster", document, reference=False)

    moved_document = json.loads(json.dumps(document))
    for index in (5, 6):
        moved_document["models"][index]["params"]["pos"][1] += 100.0
    moved, _ = capture(run, "reflection_only_moved", moved_document,
        only=True, bounces=4)

    flag_on_document = fixture(floor_planar=True, floor_metalness=0.0)
    flag_off_document = fixture(floor_planar=False, floor_metalness=0.0)
    flag_on, _ = capture(run, "planar_flag_on", flag_on_document,
        only=True, bounces=4)
    flag_off, _ = capture(run, "planar_flag_off", flag_off_document,
        only=True, bounces=4)

    repeat_error = float(np.abs(beauty - repeat).max())
    reference_delta, reference_mean = changed_fraction(beauty, raster, 0.005)
    bounce_changed, bounce_mean = changed_fraction(only_one, only_two,
        BOUNCE_DELTA)
    moved_changed, moved_mean = changed_fraction(only_four, moved, MOVED_DELTA)
    flag_changed, flag_mean = changed_fraction(flag_on, flag_off, FLAG_DELTA)
    coverage = float((only_four[..., :3].mean(axis=2) > 0.01).mean())

    display_png(beauty, OUT / "reference_beauty.png")
    display_png(only_four, OUT / "reference_only.png")
    display_png(only_one, OUT / "reference_bounces1.png")
    display_png(flag_on, OUT / "planar_flag_on.png")
    display_png(flag_off, OUT / "planar_flag_off.png")

    print("oracle preset reference")
    print("  repeat max error %.6f" % repeat_error)
    print("  reference vs raster changed %.4f (mean %.6f)"
        % (reference_delta, reference_mean))
    print("  mirror coverage %.4f" % coverage)
    print("  bounce 1->2 changed %.4f (mean %.6f)"
        % (bounce_changed, bounce_mean))
    print("  moved objects changed %.4f (mean %.6f)"
        % (moved_changed, moved_mean))
    print("  planar flag changed %.4f (mean %.6f)"
        % (flag_changed, flag_mean))
    print("  images %s" % OUT)

    failures = []
    if repeat_error != 0.0:
        failures.append("reference capture is not deterministic")
    if reference_delta < MIN_REFERENCE_DELTA:
        failures.append("reference did not replace the raster scene")
    if coverage < MIN_MIRROR_COVERAGE:
        failures.append("mirror coverage too small")
    if bounce_changed < MIN_BOUNCE_CHANGED:
        failures.append("second mirror bounce did not change the reference")
    if moved_changed < MIN_MOVED_CHANGED:
        failures.append("reference did not contain reflected scene objects")
    if flag_changed < MIN_FLAG_CHANGED:
        failures.append("planar flag did not change the reflection-only image")
    if failures:
        for failure in failures:
            print("FAIL: " + failure, file=sys.stderr)
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
