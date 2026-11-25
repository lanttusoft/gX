#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I156 planar capture exposure gate. The opt-in capture owner must keep
#   planar radiance unexposed so the receiver applies state.exposure once; the
#   legacy path still scales as E^2. Native HDR, no display transform.
"""Check planar reflection capture exposure ownership."""

import argparse
import copy
import json
from pathlib import Path
import struct
import sys
import tempfile

import numpy as np

import audit_common as audit
import gfx_planar_material_check as planar


ROOT = audit.ROOT
BIN = audit.BIN
OUT = audit.SCRATCH / "reflection_capture_exposure_check"
WIDTH = 1024
HEIGHT = 768
FRAME = 60
MIN_OFF_RATIO = 8.0
MIN_ON_RATIO = 2.0
MAX_ON_RATIO = 6.0
MAX_ON_FRACTION = 0.55
BASE = {
    "GX_T_TAA": "0",
    "GX_T_BLOOM": "0",
    "GX_T_FOG": "0",
    "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
    "GX_NO_SETTINGS_SAVE": "1",
    "GX_T_HDRDUMP": "1",
    "GX_HDRDUMP_FRAME": str(FRAME),
}


def fixture(template, exposure, include_source):
    document = copy.deepcopy(template)
    document["state"].update({
        "exposure": exposure,
        "ENABLE_PLANAR_REFLECTIONS": True,
        "ENABLE_SSR": False,
        "ENABLE_SSR_AUXVIEW": False,
        "ENABLE_REFLECTIONS": False,
        "ENABLE_BLOOM": False,
        "ENABLE_TAA": False,
        "ENABLE_FOG": False,
        "ENABLE_VOLUME_FOG": False,
        "ENABLE_SSAO": False,
        "ENABLE_PROCEDURAL_SKY": False,
    })
    source = document["models"][1]["params"]
    source["excludeFromPlanarCapture"] = not include_source
    source["emissiveColor"] = [0, 255, 0, 255]
    source["albedoTint"] = [0, 255, 0, 255]
    for override in source.get("materialOverrides", []):
        override["emissiveColor"] = [0, 255, 0, 255]
        override["albedo"] = [0, 255, 0, 255]
    return document


def read_hdr(path):
    data = Path(path).read_bytes()
    if len(data) < 20 or data[:8] != b"GXHDR1\x00\x00":
        raise RuntimeError("invalid HDR header")
    width, height, channels = struct.unpack_from("<III", data, 8)
    if (width, height, channels) != (WIDTH, HEIGHT, 4) \
            or len(data) != 20 + width * height * 16:
        raise RuntimeError("invalid HDR extent/payload")
    image = np.frombuffer(data, dtype="<f4", offset=20).reshape(
        height, width, channels)[::-1]
    if not np.isfinite(image).all():
        raise RuntimeError("nonfinite HDR pixels")
    return image


def capture_hdr(run, tag, document, capture_exposure):
    path = run / (tag + ".json")
    path.write_text(json.dumps(document))
    dump = run / (tag + ".hdr")
    values = {
        **BASE,
        "GX_GFX_PRESET_LOAD": str(path),
        "GX_HDRDUMP_PATH": str(dump),
        "GX_T_REFLECTION_CAPTURE_EXPOSURE":
            "1" if capture_exposure else "0",
    }
    audit.run_scene(
        "--gfx", audit.scene_env(values, clean=True), binary=BIN,
        width=WIDTH, height=HEIGHT, frames=FRAME + 1,
        screenshot_dir=None, timeout=240, check=True,
        extra_args=("--gfx-editor",))
    if not dump.is_file():
        raise RuntimeError(f"{tag}: HDR dump missing")
    return read_hdr(dump)


def reflection_signal(run, template, exposure, capture_exposure):
    included = capture_hdr(
        run, f"e{exposure}_c{int(capture_exposure)}_in",
        fixture(template, exposure, True), capture_exposure)
    excluded = capture_hdr(
        run, f"e{exposure}_c{int(capture_exposure)}_out",
        fixture(template, exposure, False), capture_exposure)
    difference = included - excluded
    return np.maximum(difference[..., 1], 0.0)


def checks(out, binary):
    global BIN
    BIN = binary
    out.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    template_path = run / "template.json"
    planar.make_fixture(template_path, False)
    template = json.loads(template_path.read_text())

    signals = {
        "off_low": reflection_signal(run, template, 0.5, False),
        "off_high": reflection_signal(run, template, 2.0, False),
        "on_low": reflection_signal(run, template, 0.5, True),
        "on_high": reflection_signal(run, template, 2.0, True),
    }
    mask = np.max(np.stack(list(signals.values())), axis=0) > 0.01
    if int(mask.sum()) < 64:
        raise RuntimeError(f"reflection mask too small ({int(mask.sum())})")
    off_low = float(signals["off_low"][mask].mean())
    off_high = float(signals["off_high"][mask].mean())
    on_low = float(signals["on_low"][mask].mean())
    on_high = float(signals["on_high"][mask].mean())
    off_ratio = off_high / off_low
    on_ratio = on_high / on_low
    if off_ratio < MIN_OFF_RATIO:
        raise RuntimeError(
            f"legacy capture did not scale as E^2 ({off_ratio:.2f})")
    if on_ratio < MIN_ON_RATIO or on_ratio > MAX_ON_RATIO:
        raise RuntimeError(
            f"capture exposure did not scale as E ({on_ratio:.2f})")
    if on_ratio > off_ratio * MAX_ON_FRACTION:
        raise RuntimeError(
            f"capture exposure ratio too close to legacy "
            f"({on_ratio:.2f} vs {off_ratio:.2f})")

    print("REFLECTION_CAPTURE_EXPOSURE_CHECK: PASS "
          f"off_ratio={off_ratio:.2f} on_ratio={on_ratio:.2f} "
          f"off=({off_low:.4f},{off_high:.4f}) "
          f"on=({on_low:.4f},{on_high:.4f})")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"REFLECTION_CAPTURE_EXPOSURE_CHECK: missing binary "
              f"{args.binary}", file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            checks(args.out.resolve(), args.binary.resolve())
    except (OSError, RuntimeError) as error:
        print(f"REFLECTION_CAPTURE_EXPOSURE_CHECK: FAIL — {error}",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
