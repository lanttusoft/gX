#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I168 — visible planar receiver/plane ownership gate. The opt-in
#   prepass must publish distinct authored plane ids with on-plane confidence,
#   leave beauty byte-identical, and follow the authored planar flag.
"""Check the opt-in visible planar ownership prepass."""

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
OUT = audit.SCRATCH / "planar_owner_check"
PRESET = ROOT / "resources/tools/axis_mirrors_ssr.json"
WIDTH = 1024
HEIGHT = 768
FRAME = 30
MIN_OWNER_PIXELS = 1000
MIN_TOTAL_OWNER = 100000
MIN_ONPLANE = 100000
MIN_FLAG_DROP = 1000
MIN_DEPTH_GEOMETRY = 1000
MIN_COVERAGE_HOLES = 100
STATS_RE = re.compile(
    r"PLANAR_OWNER_STATS: frame=(\d+) size=(\d+)x(\d+) "
    r"ids=([\d,]+) onplane=([\d,]+)")
DEPTH_RE = re.compile(
    r"PLANAR_DEPTH_STATS: frame=(\d+) plane=(\d+) tex=(\d+) "
    r"size=(\d+)x(\d+) min=([-0-9.]+) max=([-0-9.]+) "
    r"geometry=(\d+) finite=(\d+) coverage_geometry=(\d+) holes=(\d+) "
    r"color=([-0-9.]+),([-0-9.]+),([-0-9.]+)")


def fixture(planar_off=False, single_plane=False):
    data = json.loads(PRESET.read_text())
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
    if planar_off:
        data["models"][0]["params"]["planarReflection"] = False
    if single_plane:
        for index in (0, 2, 3, 4):
            data["models"][index]["params"]["planarReflection"] = False
    return data


def read_hdr(path):
    data = Path(path).read_bytes()
    if len(data) < 20 or data[:8] != b"GXHDR1\x00\x00":
        raise RuntimeError("invalid HDR header")
    width, height, channels = struct.unpack_from("<III", data, 8)
    if (width, height, channels) != (WIDTH, HEIGHT, 4) \
            or len(data) != 20 + width * height * 16:
        raise RuntimeError("invalid HDR extent/payload")
    image = np.frombuffer(data, dtype="<f4", offset=20).reshape(
        height, width, channels)[::-1].copy()
    if not np.isfinite(image).all():
        raise RuntimeError("nonfinite HDR pixels")
    return image


def capture(run, tag, document, owner=True, coverage=True, extra_env=None):
    directory = run / tag
    directory.mkdir()
    preset = run / (tag + ".json")
    preset.write_text(json.dumps(document))
    hdr = directory / "scene.hdr"
    environment = {
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_GL43_CONTEXT": "1",
        "GX_T_PLANAR_OWNER": "1" if owner else "0",
        "GX_T_PLANAR_OWNER_STATS": "1" if owner else "0",
        "GX_T_PLANAR_OWNER_TRACE": "1" if owner else "0",
        "GX_T_PLANAR_DEPTH_STATS": "1" if owner else "0",
        "GX_T_PLANAR_COVERAGE": "1" if coverage else "0",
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
    if extra_env:
        environment.update(extra_env)
    result = audit.run_scene(
        "--gfx", audit.scene_env(environment, clean=True), binary=BIN,
        width=WIDTH, height=HEIGHT, frames=FRAME + 1, shot_frame=FRAME,
        timeout=240, check=True, extra_args=("--gfx-editor",), clean=True)
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    if "Preset loaded" not in log:
        raise RuntimeError(f"{tag}: preset did not load")
    if not hdr.is_file():
        raise RuntimeError(f"{tag}: HDR dump missing")
    return read_hdr(hdr), log


def stats(log, tag):
    matches = STATS_RE.findall(log)
    if not matches:
        raise RuntimeError(f"{tag}: owner stats missing")
    frame, width, height, ids, onplane = matches[-1]
    if int(frame) < FRAME or int(width) != WIDTH or int(height) != HEIGHT:
        raise RuntimeError(
            f"{tag}: owner stats extent/frame mismatch "
            f"({frame} {width}x{height})")
    values = [int(value) for value in ids.split(",")]
    planes = [0] + [int(value) for value in onplane.split(",")]
    if len(values) != 7 or len(planes) != 7:
        raise RuntimeError(f"{tag}: owner stats shape mismatch")
    return {"ids": values, "onplane": planes}


def depth_stats(log, tag, min_planes=5):
    matches = DEPTH_RE.findall(log)
    if not matches:
        raise RuntimeError(f"{tag}: planar depth stats missing")
    last_frame = max(int(match[0]) for match in matches)
    planes = {}
    for match in matches:
        if int(match[0]) != last_frame:
            continue
        plane = int(match[1])
        texture = int(match[2])
        width = int(match[3])
        height = int(match[4])
        minimum = float(match[5])
        maximum = float(match[6])
        geometry = int(match[7])
        finite = int(match[8])
        coverage_geometry = int(match[9])
        holes = int(match[10])
        color = (float(match[11]), float(match[12]), float(match[13]))
        if width != WIDTH or height != HEIGHT:
            raise RuntimeError(f"{tag}: plane {plane} depth extent mismatch")
        if texture == 0:
            raise RuntimeError(f"{tag}: plane {plane} depth texture missing")
        if finite != WIDTH * HEIGHT:
            raise RuntimeError(f"{tag}: plane {plane} depth is not finite")
        if not (0.0 <= minimum <= maximum <= 1.0):
            raise RuntimeError(f"{tag}: plane {plane} depth range invalid")
        if geometry < 0 or geometry > finite:
            raise RuntimeError(f"{tag}: plane {plane} geometry count invalid")
        if coverage_geometry < 0 or coverage_geometry > finite:
            raise RuntimeError(f"{tag}: plane {plane} coverage count invalid")
        if holes < 0 or holes > coverage_geometry:
            raise RuntimeError(f"{tag}: plane {plane} hole count invalid")
        if not all(np.isfinite(value) for value in color):
            raise RuntimeError(f"{tag}: plane {plane} color mean nonfinite")
        planes[plane] = (minimum, maximum, geometry, coverage_geometry,
                         holes, color)
    if len(planes) < min_planes:
        raise RuntimeError(
            f"{tag}: fewer than {min_planes} depth planes ({len(planes)})")
    return planes


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.out
    OUT.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=OUT))
    document = fixture()

    owner, owner_log = capture(run, "owner", document, owner=True)
    repeat, repeat_log = capture(run, "owner_repeat", document, owner=True)
    raster, raster_log = capture(run, "owner_off", document, owner=False,
        coverage=False)
    flag_off, flag_log = capture(
        run, "flag_off", fixture(planar_off=True), owner=True)
    ssr_document = fixture()
    ssr_document["state"]["ENABLE_SSR"] = True
    ssr_owner, _ = capture(run, "ssr_owner", ssr_document, owner=True)
    ssr_off, _ = capture(run, "ssr_off", ssr_document, owner=False,
        coverage=False)

    first = stats(owner_log, "owner")
    second = stats(repeat_log, "owner_repeat")
    off = stats(flag_log, "flag_off")
    depth = depth_stats(owner_log, "owner")
    depth_repeat = depth_stats(repeat_log, "owner_repeat")
    if depth != depth_repeat:
        raise RuntimeError("planar depth stats are not deterministic")
    depth_geometry = sum(value[2] for value in depth.values())
    coverage_holes = sum(value[4] for value in depth.values())
    if depth_geometry < MIN_DEPTH_GEOMETRY:
        raise RuntimeError(f"planar depth geometry too small ({depth_geometry})")
    if coverage_holes < MIN_COVERAGE_HOLES:
        raise RuntimeError(
            f"planar coverage holes too small ({coverage_holes})")
    single_plane, single_log = capture(
        run, "single_plane", fixture(single_plane=True), owner=True,
        coverage=True)
    single_depth = depth_stats(single_log, "single_plane", min_planes=1)
    single_holes = sum(value[4] for value in single_depth.values())
    if single_holes != 0:
        raise RuntimeError(
            f"single-plane coverage control has {single_holes} holes")
    if "PLANAR_OWNER_STATS:" in raster_log:
        raise RuntimeError("owner-off control emitted owner stats")
    if "PLANAR_OWNER_TRACE:" in raster_log:
        raise RuntimeError("owner-off control emitted owner trace")

    ids = first["ids"]
    onplane = first["onplane"]
    total = sum(ids)
    owners = sum(ids[1:])
    onplane_total = sum(onplane[1:])
    if total != WIDTH * HEIGHT:
        raise RuntimeError(f"owner id total {total} != {WIDTH * HEIGHT}")
    if owners < MIN_TOTAL_OWNER:
        raise RuntimeError(f"owner coverage too small ({owners})")
    if onplane_total < MIN_ONPLANE:
        raise RuntimeError(f"on-plane coverage too small ({onplane_total})")
    for plane in range(1, 7):
        if ids[plane] and ids[plane] < MIN_OWNER_PIXELS:
            raise RuntimeError(f"plane {plane} coverage too small ({ids[plane]})")
        if onplane[plane] != ids[plane]:
            raise RuntimeError(
                f"plane {plane} on-plane count {onplane[plane]} != {ids[plane]}")
    if len([value for value in ids[1:] if value >= MIN_OWNER_PIXELS]) < 5:
        raise RuntimeError("fewer than five visible planar receiver ids")
    if ids != second["ids"] or onplane != second["onplane"]:
        raise RuntimeError("owner stats are not deterministic")
    if not np.array_equal(owner, repeat):
        raise RuntimeError("owner HDR is not deterministic")
    if not np.array_equal(owner, raster):
        raise RuntimeError("owner prepass changed the beauty HDR")
    if not np.array_equal(ssr_owner, ssr_off):
        raise RuntimeError("owner prepass changed the SSR-on beauty HDR")

    off_owners = sum(off["ids"][1:])
    drop = owners - off_owners
    if drop < MIN_FLAG_DROP:
        raise RuntimeError(
            f"planar flag control did not reduce owners ({drop})")

    print("PLANAR_OWNER_CHECK: PASS "
          f"ids={','.join(str(value) for value in ids)} "
          f"onplane={','.join(str(value) for value in onplane[1:])} "
          f"depth_planes={len(depth)} depth_geometry={depth_geometry} "
          f"coverage_holes={coverage_holes} single_holes={single_holes} "
          f"flag_drop={drop} beauty=identity ssr=identity repeat=identity")
    return 0


if __name__ == "__main__":
    sys.exit(main())
