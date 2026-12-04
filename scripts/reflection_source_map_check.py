#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I165 unified reflection source-map gate. The resolve pass must classify
#   planar, probe, dynamic-cube and SSR owners numerically, while enabling the
#   debug map alone leaves the beauty image byte-identical.
"""Check the unified per-pixel reflection source map."""

import argparse
import json
from pathlib import Path
import re
import struct
import sys
import tempfile

import numpy as np

import audit_common as audit


ROOT = audit.ROOT
BIN = audit.BIN
OUT = audit.SCRATCH / "reflection_source_map_check"
LAB = ROOT / "resources/tools/gfx_reflection_lab.json"
AXIS = ROOT / "resources/tools/axis_mirrors.json"
FALLBACK = ROOT / "resources/tools/axis_mirrors_ssr.json"
WIDTH = 1024
HEIGHT = 768
FRAME = 60
MIN_AXIS_PLANAR = 100000
MIN_PROBE = 100000
MIN_DYNAMIC = 100000
MIN_SSR = 10000
MIN_SSR_PLANAR = 100000
MIN_FALLBACK = 10000
STATS = re.compile(
    r"REFLECTION_SOURCE_MAP: frame=(\d+) none=(\d+) planar=(\d+) "
    r"ssr=(\d+) probeA=(\d+) probeB=(\d+) dynamic=(\d+) sky=(\d+) "
    r"ibl=(\d+) fallback=(\d+)")
BASE = {
    "GX_T_TAA": "0",
    "GX_T_BLOOM": "0",
    "GX_T_FOG": "0",
    "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
    "GX_NO_SETTINGS_SAVE": "1",
}


def lab_fixture(ssr):
    data = json.loads(LAB.read_text())
    data["state"].update({
        "ENABLE_SSR": bool(ssr),
        "SSR_HDR": True,
        "ENABLE_REFLECTIONS": False,
        "ENABLE_PLANAR_REFLECTIONS": True,
        "ENABLE_BLOOM": False,
        "ENABLE_TAA": False,
        "ENABLE_FOG": False,
    })
    for model in data["models"]:
        model["params"].update({
            "enableReflections": False,
            "receiveSSR": True,
            "usePBR": True,
            "metalness": 1.0,
            "roughness": 0.05,
            "albedoTint": [230, 30, 30, 255],
        })
    return data


def capture(run, tag, *, scene="--gfx", document=None, environment=None):
    directory = run / tag
    directory.mkdir()
    values = dict(BASE)
    values.update(environment or {})
    if document is not None:
        path = run / (tag + ".json")
        path.write_text(json.dumps(document))
        values["GX_GFX_PRESET_LOAD"] = str(path)
    result = audit.run_scene(
        scene, audit.scene_env(values, clean=True), binary=BIN,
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
    #ai: the editor overlay sits in the lower viewport; exclude it so the
    #    beauty invariant tests the rendered scene, not transient HUD text.
    height = max(1, height - min(130, height // 4))
    return image[y:y + height, x:x + width], log


def source_stats(log, tag):
    matches = STATS.findall(log)
    if not matches:
        raise RuntimeError(f"{tag}: reflection source stats missing")
    values = matches[-1]
    if int(values[0]) != FRAME:
        raise RuntimeError(f"{tag}: stats frame {values[0]} != {FRAME}")
    keys = ("none", "planar", "ssr", "probeA", "probeB", "dynamic",
            "sky", "ibl", "fallback")
    return {key: int(value) for key, value in zip(keys, values[1:])}


def read_rt(path):
    data = path.read_bytes()
    if len(data) < 20 or data[:8] != b"GXRTF32\0":
        raise RuntimeError(f"{path}: invalid RT dump header")
    width, height, channels = struct.unpack_from("<III", data, 8)
    values = np.frombuffer(data, dtype="<f4", offset=20)
    if width == 0 or height == 0 or channels != 4 \
            or values.size != width * height * channels:
        raise RuntimeError(f"{path}: invalid RT dump dimensions")
    return values.reshape((height, width, channels))


def fallback_bit_count(directory):
    dumps = sorted(directory.glob("*.gxrt"))
    if not dumps:
        raise RuntimeError("fallback debug: no RT dump")
    pixels = read_rt(dumps[-1])
    if not np.isfinite(pixels).all():
        raise RuntimeError("fallback debug: non-finite pixels")
    return int((pixels[:, :, 2] > 0.5).sum())


def bind_state(log, tag):
    lines = [line for line in log.splitlines() if "SSR_MATERIAL_BIND:" in line]
    if not lines:
        raise RuntimeError(f"{tag}: material bind trace missing")
    line = lines[-1]
    has = re.search(r"has=(\d+)", line)
    f0 = re.search(r"f0=(\d+)", line)
    if not has or not f0:
        raise RuntimeError(f"{tag}: malformed material bind trace")
    return int(has.group(1)), int(f0.group(1))


def same_image(first, second, label):
    if first.shape != second.shape:
        raise RuntimeError(f"{label}: shape {first.shape} != {second.shape}")
    difference = np.abs(first - second)
    if float(difference.max()) == 0.0:
        return 0.0
    raise RuntimeError(
        f"{label}: beauty changed (mean {difference.mean():.6f}, "
        f"max {difference.max():.3f}, "
        f"{(difference.max(axis=2) > 0).mean():.6f} pixels)")


def checks(out, binary):
    global BIN
    BIN = binary
    out.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))

    axis_doc = json.loads(AXIS.read_text())
    _, axis_log = capture(
        run, "axis", document=axis_doc,
        environment={
            "GX_T_REFLECTION_SOURCE_MAP": "1",
            "GX_T_REFLECTION_SOURCE_STATS": "1",
        })
    axis = source_stats(axis_log, "axis")
    if axis["planar"] < MIN_AXIS_PLANAR:
        raise RuntimeError(
            f"axis: planar source too weak ({axis['planar']})")
    if axis["ssr"] != 0:
        raise RuntimeError(f"axis: SSR source without SSR ({axis['ssr']})")

    fallback_doc = json.loads(FALLBACK.read_text())
    fallback_doc["state"].update({
        "ENABLE_SSR": True,
        "SSR_HDR": True,
        "ENABLE_REFLECTIONS": False,
        "ENABLE_BLOOM": False,
        "ENABLE_TAA": False,
        "ENABLE_FOG": False,
    })
    _, fallback_log = capture(
        run, "fallback", document=fallback_doc,
        environment={
            "GX_T_REFLECTION_SOURCE_MAP": "1",
            "GX_T_REFLECTION_SOURCE_STATS": "1",
            "GX_T_REFLECTION_F0": "1",
            "GX_T_PLANAR_SSR_FALLBACK": "1",
            "GX_T_SSR_RES": "1",
        })
    fallback = source_stats(fallback_log, "fallback")
    if fallback["ssr"] == 0:
        raise RuntimeError("fallback: ordinary SSR source disappeared")
    if fallback["fallback"] != 0:
        raise RuntimeError(
            "fallback: source map inferred ID 8 from confidence/owner")
    debug_dir = run / "fallback_debug_rt"
    debug_dir.mkdir()
    capture(
        run, "fallback_debug", document=fallback_doc,
        environment={
            "GX_T_SSRDEBUG": "35",
            "GX_RT_VIEW": "ssr",
            "GX_RT_DUMP_DIR": str(debug_dir),
            "GX_RT_DUMP_FRAME": str(FRAME),
            "GX_RT_DUMP_COUNT": "1",
            "GX_T_REFLECTION_F0": "1",
            "GX_T_PLANAR_SSR_FALLBACK": "1",
            "GX_T_SSR_RES": "1",
        })
    committed = fallback_bit_count(debug_dir)
    if committed < MIN_FALLBACK:
        raise RuntimeError(
            f"fallback: committed bit too weak ({committed})")

    _, probe_log = capture(
        run, "probe", scene="--showcase",
        environment={
            "GX_T_SSR": "0",
            "GX_PROBE_GRID": "1",
            "GX_PROBE_SIZE": "128",
            "GX_T_REFLECTION_SOURCE_MAP": "1",
            "GX_T_REFLECTION_SOURCE_STATS": "1",
        })
    probe = source_stats(probe_log, "probe")
    if probe["probeA"] < MIN_PROBE:
        raise RuntimeError(
            f"probe: probe-A source too weak ({probe['probeA']})")
    if probe["ssr"] != 0:
        raise RuntimeError(f"probe: SSR source without SSR ({probe['ssr']})")

    _, dynamic_log = capture(
        run, "dynamic", scene="--showcase",
        environment={
            "GX_T_SSR": "0",
            "GX_PROBE_GRID": "0",
            "GX_T_REFLECTION_SOURCE_MAP": "1",
            "GX_T_REFLECTION_SOURCE_STATS": "1",
        })
    dynamic = source_stats(dynamic_log, "dynamic")
    if dynamic["dynamic"] < MIN_DYNAMIC:
        raise RuntimeError(
            f"dynamic: cube source too weak ({dynamic['dynamic']})")
    if dynamic["probeA"] != 0:
        raise RuntimeError(
            f"dynamic: probe-A source without probes ({dynamic['probeA']})")

    document = lab_fixture(True)
    _, ssr_log = capture(
        run, "ssr", document=document,
        environment={
            "GX_T_REFLECTION_SOURCE_MAP": "1",
            "GX_T_REFLECTION_SOURCE_STATS": "1",
            "GX_T_REFLECTION_MATERIAL_TRACE": "1",
        })
    ssr = source_stats(ssr_log, "ssr")
    if ssr["ssr"] < MIN_SSR:
        raise RuntimeError(f"ssr: SSR source too weak ({ssr['ssr']})")
    if ssr["planar"] < MIN_SSR_PLANAR:
        raise RuntimeError(f"ssr: planar source too weak ({ssr['planar']})")
    has, f0 = bind_state(ssr_log, "ssr")
    if has != 0 or f0 != 0:
        raise RuntimeError(
            f"ssr: map-only material bind leaked (has={has}, f0={f0})")

    base, _ = capture(run, "beauty_base", document=document)
    mapped, _ = capture(
        run, "beauty_map", document=document,
        environment={"GX_T_REFLECTION_SOURCE_MAP": "1"})
    map_mean = same_image(base, mapped, "SSR map-only")

    f0_base, _ = capture(
        run, "f0_base", document=document,
        environment={"GX_T_REFLECTION_F0": "1"})
    f0_map, f0_log = capture(
        run, "f0_map", document=document,
        environment={
            "GX_T_REFLECTION_F0": "1",
            "GX_T_REFLECTION_SOURCE_MAP": "1",
            "GX_T_REFLECTION_MATERIAL_TRACE": "1",
        })
    f0_mean = same_image(f0_base, f0_map, "F0 map-only")
    has, f0 = bind_state(f0_log, "f0_map")
    if has != 1 or f0 != 1:
        raise RuntimeError(
            f"f0: material bind not admitted (has={has}, f0={f0})")

    off_document = lab_fixture(False)
    off_base, _ = capture(run, "off_base", document=off_document)
    off_map, _ = capture(
        run, "off_map", document=off_document,
        environment={"GX_T_REFLECTION_SOURCE_MAP": "1"})
    off_mean = same_image(off_base, off_map, "SSR-off map-only")

    print("REFLECTION_SOURCE_MAP_CHECK: PASS "
          f"axis={axis['planar']} probe={probe['probeA']} "
          f"dynamic={dynamic['dynamic']} ssr={ssr['ssr']} "
          f"committed={committed} "
          f"beauty={map_mean:.6f}/{f0_mean:.6f}/{off_mean:.6f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"REFLECTION_SOURCE_MAP_CHECK: missing binary {args.binary}",
              file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            checks(args.out.resolve(), args.binary.resolve())
    except (OSError, RuntimeError) as error:
        print(f"REFLECTION_SOURCE_MAP_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
