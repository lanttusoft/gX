#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I155 SSR local-probe fallback gate. Per-receiver probe selection and
#   box projection must replace the global env fallback only when enabled,
#   while the default path and SSR-off route stay unchanged.
"""Check the opt-in SSR local-probe fallback."""

import argparse
import json
from pathlib import Path
import re
import sys
import tempfile

import numpy as np

import audit_common as audit


ROOT = audit.ROOT
BIN = audit.BIN
OUT = audit.SCRATCH / "ssr_probe_fallback_check"
LAB = ROOT / "resources/tools/gfx_reflection_lab.json"
WIDTH = 1024
HEIGHT = 768
FRAME = 60
MIN_LEGACY_DELTA = 0.005
MIN_PROBE_DELTA = 0.01
MIN_LEGACY_IMAGE_MEAN = 0.1
MIN_LEGACY_CHANGED = 3000
MIN_IMAGE_MEAN = 1.0
MIN_CHANGED = 10000
MAX_CONTROL_MEAN = 0.1
PROBE_TRACE = re.compile(
    r"SSR_PROBE: frame=(\d+) enabled=(\d+) ready=(\d+) count=(\d+) "
    r"legacy=(\d+)")
SSR_STATS = re.compile(
    r"SSR_MAP_STATS: frame=(\d+) size=(\d+)x(\d+) "
    r"mean=([-0-9.]+),([-0-9.]+),([-0-9.]+),([-0-9.]+)")
SOURCE_STATS = re.compile(
    r"REFLECTION_SOURCE_MAP: frame=(\d+) none=(\d+) planar=(\d+) "
    r"ssr=(\d+) probeA=(\d+) probeB=(\d+) dynamic=(\d+) sky=(\d+) ibl=(\d+)")
BASE = {
    "GX_T_TAA": "0",
    "GX_T_BLOOM": "0",
    "GX_T_FOG": "0",
    "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
    "GX_NO_SETTINGS_SAVE": "1",
    "GX_T_SSR_PROBE_TRACE": "1",
    "GX_T_SSR_MAP_STATS": "1",
}


def fixture(ssr):
    data = json.loads(LAB.read_text())
    data["state"].update({
        "ENABLE_SSR": bool(ssr),
        "SSR_HDR": True,
        "ENABLE_REFLECTIONS": False,
        "ENABLE_PLANAR_REFLECTIONS": False,
        "ENABLE_BLOOM": False,
        "ENABLE_TAA": False,
        "ENABLE_FOG": False,
    })
    for model in data["models"]:
        model["params"].update({
            "enableReflections": False,
            "planarReflection": False,
            "receiveSSR": True,
            "usePBR": True,
            "metalness": 1.0,
            "roughness": 0.05,
            "albedoTint": [230, 30, 30, 255],
        })
    # Probe baking requires a forward consumer; keep the state off so this
    # fixture isolates the SSR fallback rather than forward reflections.
    data["models"][0]["params"]["enableReflections"] = True
    return data


def capture(run, tag, document, environment=None):
    directory = run / tag
    directory.mkdir()
    path = run / (tag + ".json")
    path.write_text(json.dumps(document))
    values = {**BASE, "GX_GFX_PRESET_LOAD": str(path)}
    values.update(environment or {})
    result = audit.run_scene(
        "--gfx", audit.scene_env(values, clean=True), binary=BIN,
        width=WIDTH, height=HEIGHT, frames=FRAME + 1, shot_frame=FRAME,
        screenshot_dir=directory, timeout=240, check=True,
        extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: no screenshot")
    image = audit.load_rgb(shot)
    x, y, width, height = audit.dock_viewport(
        log, image.shape[1], image.shape[0])
    height = max(1, height - min(130, height // 4))
    return image[y:y + height, x:x + width], log


def probe_trace(log, tag):
    matches = PROBE_TRACE.findall(log)
    if not matches:
        raise RuntimeError(f"{tag}: SSR probe trace missing")
    values = matches[-1]
    if int(values[0]) != FRAME:
        raise RuntimeError(f"{tag}: probe trace frame {values[0]} != {FRAME}")
    return {
        "enabled": int(values[1]),
        "ready": int(values[2]),
        "count": int(values[3]),
        "legacy": int(values[4]),
    }


def ssr_mean(log, tag):
    matches = SSR_STATS.findall(log)
    if not matches:
        raise RuntimeError(f"{tag}: SSR map stats missing")
    values = matches[-1]
    if int(values[0]) != FRAME or int(values[1]) != WIDTH or int(values[2]) != HEIGHT:
        raise RuntimeError(f"{tag}: SSR map stats extent/frame mismatch")
    return tuple(float(value) for value in values[3:])


def source_stats(log, tag):
    matches = SOURCE_STATS.findall(log)
    if not matches:
        raise RuntimeError(f"{tag}: reflection source stats missing")
    values = matches[-1]
    if int(values[0]) != FRAME:
        raise RuntimeError(f"{tag}: source stats frame {values[0]} != {FRAME}")
    keys = ("none", "planar", "ssr", "probeA", "probeB", "dynamic",
            "sky", "ibl")
    return {key: int(value) for key, value in zip(keys, values[1:])}


def image_delta(first, second, label):
    if first.shape != second.shape:
        raise RuntimeError(f"{label}: shape {first.shape} != {second.shape}")
    difference = np.abs(first - second)
    return (float(difference.mean()),
            int((difference.max(axis=2) > 2).sum()),
            int(difference.max()))


def close_mean(first, second):
    return max(abs(a - b) for a, b in zip(first, second))


def checks(out, binary):
    global BIN
    BIN = binary
    out.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    document = fixture(True)

    off, off_log = capture(
        run, "off", document,
        {"GX_PROBE_GRID": "1", "GX_T_SSR_PROBE_FALLBACK": "0"})
    on, on_log = capture(
        run, "on", document,
        {"GX_PROBE_GRID": "1", "GX_T_SSR_PROBE_FALLBACK": "1"})
    no_probe, no_probe_log = capture(
        run, "no_probe", document,
        {"GX_PROBE_GRID": "0", "GX_T_SSR_PROBE_FALLBACK": "1"})
    off_no_probe, off_no_probe_log = capture(
        run, "off_no_probe", document,
        {"GX_PROBE_GRID": "0", "GX_T_SSR_PROBE_FALLBACK": "0"})
    repeat, repeat_log = capture(
        run, "repeat", document,
        {"GX_PROBE_GRID": "1", "GX_T_SSR_PROBE_FALLBACK": "1"})

    off_trace = probe_trace(off_log, "off")
    on_trace = probe_trace(on_log, "on")
    no_probe_trace = probe_trace(no_probe_log, "no_probe")
    if off_trace["enabled"] != 0 or off_trace["count"] != 0 \
            or off_trace["legacy"] != 1:
        raise RuntimeError(f"off: legacy probe route not preserved {off_trace}")
    if on_trace["enabled"] != 1 or on_trace["ready"] != 1 \
            or on_trace["count"] != 4 or on_trace["legacy"] != 0:
        raise RuntimeError(f"on: probes not fully bound {on_trace}")
    if no_probe_trace["enabled"] != 1 or no_probe_trace["ready"] != 0 \
            or no_probe_trace["count"] != 0:
        raise RuntimeError(f"no_probe: probes unexpectedly ready {no_probe_trace}")

    off_mean = ssr_mean(off_log, "off")
    on_mean = ssr_mean(on_log, "on")
    no_probe_mean = ssr_mean(no_probe_log, "no_probe")
    off_no_probe_mean = ssr_mean(off_no_probe_log, "off_no_probe")
    repeat_mean = ssr_mean(repeat_log, "repeat")
    mean_delta = close_mean(off_mean, on_mean)
    if mean_delta < MIN_LEGACY_DELTA:
        raise RuntimeError(
            f"per-pixel fallback did not change the legacy SSR map "
            f"({mean_delta:.6f})")
    probe_delta = close_mean(on_mean, no_probe_mean)
    if probe_delta < MIN_PROBE_DELTA:
        raise RuntimeError(
            f"per-pixel probes did not change the no-probe fallback "
            f"({probe_delta:.6f})")
    if close_mean(no_probe_mean, off_no_probe_mean) > 1e-9:
        raise RuntimeError("probe fallback flag changed the no-probe fallback")
    if close_mean(on_mean, repeat_mean) > 1e-9:
        raise RuntimeError("probe fallback is not repeatable")

    image_mean, changed, image_max = image_delta(on, off, "per-pixel vs legacy")
    if image_mean < MIN_LEGACY_IMAGE_MEAN or changed < MIN_LEGACY_CHANGED:
        raise RuntimeError(
            f"per-pixel vs legacy image too weak (mean {image_mean:.3f}, "
            f"changed {changed}, max {image_max})")
    no_probe_image_mean, no_probe_changed, _ = image_delta(
        on, no_probe, "probe vs no-probe")
    if no_probe_image_mean < MIN_IMAGE_MEAN or no_probe_changed < MIN_CHANGED:
        raise RuntimeError(
            f"probe fallback vs no-probe image too weak "
            f"(mean {no_probe_image_mean:.3f}, changed {no_probe_changed})")
    repeat_mean_image, repeat_changed, _ = image_delta(on, repeat, "repeat")
    if repeat_mean_image > MAX_CONTROL_MEAN:
        raise RuntimeError(
            f"probe fallback repeat changed (mean {repeat_mean_image:.4f}, "
            f"pixels {repeat_changed})")

    no_probe_control_mean, no_probe_control_changed, _ = image_delta(
        no_probe, off_no_probe, "no-probe flag control")
    if no_probe_control_mean > MAX_CONTROL_MEAN:
        raise RuntimeError(
            f"probe fallback flag changed the no-probe image (mean "
            f"{no_probe_control_mean:.4f}, pixels {no_probe_control_changed})")

    forward_document = fixture(False)
    forward_on, forward_on_log = capture(
        run, "forward_on", forward_document,
        {"GX_PROBE_GRID": "1", "GX_T_SSR_PROBE_FALLBACK": "1",
         "GX_T_REFLECTION_SOURCE_MAP": "1",
         "GX_T_REFLECTION_SOURCE_STATS": "1"})
    forward_off, forward_off_log = capture(
        run, "forward_off", forward_document,
        {"GX_PROBE_GRID": "1", "GX_T_SSR_PROBE_FALLBACK": "0",
         "GX_T_REFLECTION_SOURCE_MAP": "1",
         "GX_T_REFLECTION_SOURCE_STATS": "1"})
    if "SSR_MAP_STATS: frame=" in forward_on_log:
        raise RuntimeError("SSR-off control still produced an SSR map")
    forward_stats_on = source_stats(forward_on_log, "forward_on")
    forward_stats_off = source_stats(forward_off_log, "forward_off")
    if forward_stats_on != forward_stats_off:
        raise RuntimeError("probe fallback changed the SSR-off source map")
    forward_mean, forward_changed, _ = image_delta(
        forward_on, forward_off, "SSR-off control")
    if forward_mean > MAX_CONTROL_MEAN:
        raise RuntimeError(
            f"SSR-off control changed (mean {forward_mean:.4f}, "
            f"pixels {forward_changed})")

    print("SSR_PROBE_FALLBACK_CHECK: PASS "
          f"legacy_delta={mean_delta:.6f} probe_delta={probe_delta:.6f} "
          f"image={image_mean:.3f}/{changed} "
          f"no_probe={no_probe_image_mean:.3f}/{no_probe_changed} "
          f"repeat={repeat_mean_image:.4f} forward={forward_mean:.4f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"SSR_PROBE_FALLBACK_CHECK: missing binary {args.binary}",
              file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            checks(args.out.resolve(), args.binary.resolve())
    except (OSError, RuntimeError) as error:
        print(f"SSR_PROBE_FALLBACK_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
