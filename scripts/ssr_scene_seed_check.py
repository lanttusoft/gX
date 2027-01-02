#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: G06 scene-copy seed gate. A failed scratch copy must not admit SSR
#   composites into retained ssrScene/bloom.scene; a magenta seed must never
#   reach the presented image, and a successful copy must still publish the
#   scratch it actually wrote.
"""Check that SSR composites require a current scene-copy seed."""

import argparse
from pathlib import Path
import re
import sys
import tempfile

import numpy as np

import audit_common as audit


ROOT = audit.ROOT
BIN = audit.BIN
OUT = audit.SCRATCH / "ssr_scene_seed_check"
SCENE = "--showcase-y2k"
WIDTH = 1024
HEIGHT = 768
FRAME = 100
MAX_MATCH_MEAN = 0.2
MAX_MATCH_FRACTION = 0.002
MIN_DIFF_MEAN = 1.0
MAX_MAGENTA_EXTRA = 8
COPY_RE = re.compile(
    r"frame=(\d+) route=(\d+) seeded=(\d+) fail=(\d) draw=(-?\d+)")
SEED_RE = re.compile(r"frame=(\d+) ssr=([01]) scene=([01])")
SEED_CHECK_RE = re.compile(
    r"frame=(\d+) target=(ssr|scene) ok=([01]) "
    r"r=([-+0-9.eE]+) g=([-+0-9.eE]+) b=([-+0-9.eE]+) "
    r"a=([-+0-9.eE]+) restored=([01])")
BASE = {
    "GX_T_SSR": "1",
    "GX_T_TAA": "0",
    "GX_T_HUD": "0",
    "GX_NO_AE": "1",
    "GX_CONSOLE_SSAA": "0",
    "GX_CONSOLE_PRISM": "0",
    "GX_CONSOLE_GRAIN": "0",
    "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
    "GX_T_SCENE_COPY_TRACE": "1",
}


def capture(run, tag, environment):
    directory = run / tag
    directory.mkdir()
    result = audit.run_scene(
        SCENE, {**BASE, **environment}, binary=BIN, width=WIDTH,
        height=HEIGHT, frames=FRAME + 21, shot_frame=FRAME,
        screenshot_dir=directory, timeout=240, check=True)
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: no screenshot")
    return audit.load_rgb(shot), log


def delta(first, second):
    difference = np.abs(first - second)
    return (float(difference.mean()),
            float((difference.max(axis=2) > 2.0).mean()))


def require_match(label, first, second):
    mean, fraction = delta(first, second)
    if mean > MAX_MATCH_MEAN or fraction > MAX_MATCH_FRACTION:
        raise RuntimeError(
            f"{label}: images differ by mean {mean:.3f} "
            f"(allowed {MAX_MATCH_MEAN}) and {fraction:.3%} pixels "
            f"(allowed {MAX_MATCH_FRACTION:.1%})")
    return mean


def require_difference(label, first, second):
    mean, _ = delta(first, second)
    if mean < MIN_DIFF_MEAN:
        raise RuntimeError(f"{label}: response too small ({mean:.3f})")
    return mean


def magenta(image):
    red, green, blue = image[:, :, 0], image[:, :, 1], image[:, :, 2]
    return int(((red > 150) & (blue > 150) & (green < 80)).sum())


def strict_records(log, marker, regex, label):
    records = []
    for line in (log or "").splitlines():
        if marker not in line:
            continue
        text = line.split(marker, 1)[1].strip()
        match = regex.fullmatch(text)
        if not match:
            raise RuntimeError(f"{label}: malformed {marker} {text!r}")
        records.append(match.groups())
    return records


def parse_copy_records(log):
    records = {}
    for row in strict_records(log, "SCENE_COPY:", COPY_RE, "scene copy"):
        frame = int(row[0])
        if frame in records:
            raise RuntimeError(f"scene copy: duplicate frame {frame}")
        records[frame] = row
    return records


def parse_seed_records(log):
    seeds = {}
    for row in strict_records(log, "SCENE_COPY_SEED:", SEED_RE, "scene seed"):
        frame = int(row[0])
        if frame in seeds:
            raise RuntimeError(f"scene seed: duplicate frame {frame}")
        seeds[frame] = row
    check_rows = {}
    for row in strict_records(
            log, "SCENE_COPY_SEED_CHECK:", SEED_CHECK_RE, "scene seed check"):
        key = (int(row[0]), row[1])
        if key in check_rows:
            raise RuntimeError(f"scene seed check: duplicate {key}")
        check_rows[key] = row
    return seeds, check_rows


def require_copy(label, log, route, seeded, fail, draw, frame=FRAME):
    records = parse_copy_records(log)
    row = records.get(frame)
    if row is None:
        raise RuntimeError(f"{label}: missing SCENE_COPY trace for {frame}")
    current, actual_route, actual_seeded, actual_fail, actual_draw = row
    if (int(actual_route), int(actual_seeded), int(actual_fail),
            int(actual_draw)) != (route, seeded, fail, draw):
        raise RuntimeError(
            f"{label}: route={actual_route} seeded={actual_seeded} "
            f"fail={actual_fail} draw={actual_draw} "
            f"expected {route}/{seeded}/{fail}/{draw}")


def require_seed(label, log, ssr, scene, frame=FRAME):
    seeds, check_rows = parse_seed_records(log)
    row = seeds.get(frame)
    if row is None:
        raise RuntimeError(f"{label}: missing SCENE_COPY_SEED trace for {frame}")
    current, actual_ssr, actual_scene = row
    if (int(actual_ssr), int(actual_scene)) != (ssr, scene):
        raise RuntimeError(
            f"{label}: ssr={actual_ssr} scene={actual_scene} "
            f"expected {ssr}/{scene}")
    expected_targets = []
    if ssr:
        expected_targets.append("ssr")
    if scene:
        expected_targets.append("scene")
    for target in expected_targets:
        row = check_rows.get((frame, target))
        if row is None:
            raise RuntimeError(
                f"{label}: missing {target} seed check at frame {frame}")
        current, _, ok, red, green, blue, alpha, restored = row
        values = tuple(float(value)
                       for value in (red, green, blue, alpha))
        if int(ok) != 1 or int(restored) != 1 \
                or not all(np.isfinite(values)) or not (
                values[0] > 0.9 and values[1] < 0.1
                and values[2] > 0.9 and values[3] > 0.9):
            raise RuntimeError(
                f"{label}: {target} seed check failed {row}")


def checks(out, binary):
    global BIN
    BIN = binary
    out.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    hdr_on, hdr_on_log = capture(run, "hdr_on", {"GX_SSR_HDR": "1"})
    require_copy("hdr on", hdr_on_log, route=2, seeded=2, fail=0,
                 draw=1)
    hdr_draw_fail, hdr_draw_fail_log = capture(
        run, "hdr_draw_fail",
        {"GX_SSR_HDR": "1", "GX_T_SCENE_COPY_DRAW_FAIL": "1"})
    require_copy("hdr draw fail", hdr_draw_fail_log, route=2, seeded=0,
                 fail=0, draw=0)
    hdr_batch_reject, hdr_batch_reject_log = capture(
        run, "hdr_batch_reject",
        {"GX_SSR_HDR": "1", "GX_T_SCENE_COPY_BATCH_REJECT": "1"})
    require_copy("hdr batch reject", hdr_batch_reject_log, route=2,
                 seeded=0, fail=0, draw=0)
    hdr_frame_reject, hdr_frame_reject_log = capture(
        run, "hdr_batch_reject_frame",
        {"GX_SSR_HDR": "1",
         "GX_T_SCENE_COPY_BATCH_REJECT_FRAME": "50"})
    require_copy("hdr frame reject warm", hdr_frame_reject_log,
                 route=2, seeded=2, fail=0, draw=1, frame=49)
    require_copy("hdr frame reject", hdr_frame_reject_log,
                 route=2, seeded=0, fail=0, draw=0, frame=50)
    require_copy("hdr frame reject recover", hdr_frame_reject_log,
                 route=2, seeded=2, fail=0, draw=1, frame=51)
    hdr_seed, hdr_seed_log = capture(run, "hdr_fail_seed", {
        "GX_SSR_HDR": "1", "GX_T_SCENE_COPY_FAIL": "1",
        "GX_T_SCENE_COPY_SEED": "ssr"})
    require_copy("hdr fail seed", hdr_seed_log, route=4, seeded=0, fail=1,
                 draw=-1)
    require_seed("hdr fail seed", hdr_seed_log, ssr=1, scene=0)
    hdr_plain, hdr_plain_log = capture(run, "hdr_fail_plain", {
        "GX_SSR_HDR": "1", "GX_T_SCENE_COPY_FAIL": "1"})
    require_copy("hdr fail plain", hdr_plain_log, route=4, seeded=0,
                 fail=1, draw=-1)

    leg_on, leg_on_log = capture(run, "leg_on", {"GX_SSR_HDR": "0"})
    require_copy("legacy on", leg_on_log, route=1, seeded=1, fail=0,
                 draw=1)
    leg_draw_fail, leg_draw_fail_log = capture(
        run, "leg_draw_fail",
        {"GX_SSR_HDR": "0", "GX_T_SCENE_COPY_DRAW_FAIL": "1"})
    require_copy("legacy draw fail", leg_draw_fail_log, route=1, seeded=0,
                 fail=0, draw=0)
    leg_batch_reject, leg_batch_reject_log = capture(
        run, "leg_batch_reject",
        {"GX_SSR_HDR": "0", "GX_T_SCENE_COPY_BATCH_REJECT": "1"})
    require_copy("legacy batch reject", leg_batch_reject_log, route=1,
                 seeded=0, fail=0, draw=0)
    leg_seed, leg_seed_log = capture(run, "leg_fail_seed", {
        "GX_SSR_HDR": "0", "GX_T_SCENE_COPY_FAIL": "1",
        "GX_T_SCENE_COPY_SEED": "scene"})
    require_copy("legacy fail seed", leg_seed_log, route=4, seeded=0,
                 fail=1, draw=-1)
    require_seed("legacy fail seed", leg_seed_log, ssr=0, scene=1)
    leg_plain, leg_plain_log = capture(run, "leg_fail_plain", {
        "GX_SSR_HDR": "0", "GX_T_SCENE_COPY_FAIL": "1"})
    require_copy("legacy fail plain", leg_plain_log, route=4, seeded=0,
                 fail=1, draw=-1)

    hdr_base = magenta(hdr_on)
    leg_base = magenta(leg_on)
    if magenta(hdr_seed) > hdr_base + MAX_MAGENTA_EXTRA:
        raise RuntimeError(
            f"hdr seed leaked: magenta {magenta(hdr_seed)} > "
            f"{hdr_base + MAX_MAGENTA_EXTRA}")
    if magenta(leg_seed) > leg_base + MAX_MAGENTA_EXTRA:
        raise RuntimeError(
            f"legacy seed leaked: magenta {magenta(leg_seed)} > "
            f"{leg_base + MAX_MAGENTA_EXTRA}")
    hdr_match = require_match("hdr seeded vs plain", hdr_seed, hdr_plain)
    leg_match = require_match("legacy seeded vs plain", leg_seed, leg_plain)
    hdr_draw_match = require_match("hdr draw fail vs plain", hdr_draw_fail,
                                   hdr_plain)
    leg_draw_match = require_match("legacy draw fail vs plain", leg_draw_fail,
                                   leg_plain)
    hdr_frame_match = require_match(
        "hdr frame reject recovered vs plain", hdr_frame_reject, hdr_on)
    hdr_batch_match = require_match("hdr batch reject vs draw fail",
                                    hdr_batch_reject, hdr_draw_fail)
    leg_batch_match = require_match("legacy batch reject vs draw fail",
                                    leg_batch_reject, leg_draw_fail)
    hdr_delta = require_difference("hdr SSR contribution", hdr_on, hdr_seed)
    leg_delta = require_difference("legacy SSR contribution", leg_on, leg_seed)

    print("SSR_SCENE_SEED_CHECK: PASS "
          f"hdr fail-vs-plain={hdr_match:.3f} delta={hdr_delta:.3f} "
          f"legacy fail-vs-plain={leg_match:.3f} delta={leg_delta:.3f} "
          f"draw-fail={hdr_draw_match:.3f}/{leg_draw_match:.3f} "
          f"batch={hdr_batch_match:.3f}/{leg_batch_match:.3f} "
          f"frame-batch=1/0/1 match={hdr_frame_match:.3f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"SSR_SCENE_SEED_CHECK: missing binary {args.binary}",
              file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            checks(args.out.resolve(), args.binary.resolve())
    except (OSError, RuntimeError) as error:
        print(f"SSR_SCENE_SEED_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
