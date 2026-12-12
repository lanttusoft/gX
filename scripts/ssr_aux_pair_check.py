#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I176 C02 — tagged pair SSR aux must bind one current A tuple, not
#   A's color/VP with B's plane coefficients. The legacy hook keeps the old
#   mixed binding as the negative control.
"""Check the tagged A/B SSR aux plane tuple."""

import argparse
import re
from pathlib import Path
import sys
import tempfile

import numpy as np

import audit_common as audit


OUT = audit.SCRATCH / "ssr_aux_pair_check"
WIDTH = 1024
HEIGHT = 768
FRAME = 30
MOVE_FRAME = 14
TUPLE_RE = re.compile(
    r"SSR_AUX_TUPLE: pair=(\d) n=\(([-0-9.]+),([-0-9.]+),([-0-9.]+)\) d=([-0-9.]+)")
TRACE_RE = re.compile(
    r"SSR_AUX planes=(\d+) enabled=(\d+) filled=(\d+) valid=(\d+)")
MOVE_RE = re.compile(r"MIRROR_PAIR_MOVE: frame=(\d+)")
RECEIVER_RE = re.compile(
    r"SSR_RECEIVER: frame=(\d+) path=(\S+) receive=(\d+) own=(\d+) "
    r"active=(\d+)")
CLEAR_RE = re.compile(
    r"MIRROR: history cleared \((plane/continuity|camera/size/exposure) "
    r"change\) frame=(\d+)")
GL_ERROR = re.compile(
    r"GL_DEBUG \[HIGH\].*GL_INVALID_OPERATION|"
    r"\bGL_INVALID_OPERATION\b")


def capture(run, tag, legacy, move=False, history_legacy=False,
            resize=False):
    directory = run / tag
    directory.mkdir()
    frame = 40 if resize else (MOVE_FRAME if move else FRAME)
    environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_MIRROR_PAIR": "1",
        "GX_T_SSR": "1",
        "GX_T_SSRAUX": "1",
        "GX_PLANAR_AUX": "1",
        "GX_SSR_AUX_TRACE": "1",
        "GX_T_SSR_RECEIVER_TRACE": "1",
        "GX_T_TAA": "0",
        "GX_T_BLOOM": "0",
        "GX_T_FOG": "0",
        "GX_T_SSAO": "0",
    }, clean=True)
    if legacy:
        environment["GX_T_SSR_AUX_PAIR_LEGACY"] = "1"
    if move:
        environment["GX_T_MIRROR_PAIR_MOVE"] = "1"
    if history_legacy:
        environment["GX_T_MIRROR_PAIR_HISTORY_LEGACY"] = "1"
    if resize:
        environment["GX_RESIZE_TEST"] = "641x479"
        environment["GX_RESIZE_TEST_FRAME"] = "30"
    result = audit.run_scene(
        "--showcase-minimal", environment, width=WIDTH, height=HEIGHT,
        frames=70 if resize else max(FRAME + 1, frame + 2),
        shot_frame=frame, screenshot_dir=directory, timeout=180, check=True)
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    if GL_ERROR.search(log):
        raise RuntimeError(f"{tag}: GL invalid operation")
    tuples = TUPLE_RE.findall(log)
    traces = TRACE_RE.findall(log)
    if not tuples or not traces:
        raise RuntimeError(f"{tag}: SSR_AUX_TUPLE trace missing")
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: no screenshot")
    pair = int(tuples[-1][0])
    normal = tuple(float(value) for value in tuples[-1][1:4])
    distance = float(tuples[-1][4])
    aux = tuple(int(value) for value in traces[-1])
    return audit.load_rgb(shot), (pair, normal, distance), aux, log


def close(actual, expected):
    return all(abs(actual[i] - expected[i]) <= 0.01 for i in range(3))


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.out.resolve()
    OUT.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=OUT))
    try:
        exact, exact_tuple, exact_aux, exact_log = capture(
            run, "exact", False)
        legacy, legacy_tuple, legacy_aux, legacy_log = capture(
            run, "legacy", True)
        if exact_tuple[0] != 1 or exact_aux != (0, 1, 1, 1):
            raise RuntimeError(
                f"pair aux exact trace {exact_tuple} {exact_aux}")
        if not close(exact_tuple[1], (1.0, 0.0, 0.0)) \
                or abs(exact_tuple[2] + 2.0) > 0.01:
            raise RuntimeError(f"pair aux exact tuple {exact_tuple}")
        if legacy_tuple[0] != 1 or not close(legacy_tuple[1],
                (-1.0, 0.0, 0.0)) or abs(legacy_tuple[2] + 2.0) > 0.01:
            raise RuntimeError(f"pair aux legacy tuple {legacy_tuple}")
        pair_receivers = [row for row in RECEIVER_RE.findall(exact_log)
                          if int(row[0]) == FRAME]
        owned_pair = [row for row in pair_receivers
                      if int(row[2]) == 0 and int(row[3]) == 1
                      and int(row[4]) == 1]
        if len(owned_pair) < 2:
            raise RuntimeError(
                f"tagged pair did not suppress SSR on both receivers: "
                f"{pair_receivers}")
        delta = np.abs(exact - legacy)
        mean = float(delta.mean())
        fraction = float((delta.max(axis=2) > 2.0).mean())
        if mean < 0.5 or fraction < 0.01:
            raise RuntimeError(
                f"pair aux tuple did not change the image: "
                f"mean={mean:.4f} fraction={fraction:.4f}")

        moved, moved_tuple, moved_aux, moved_log = capture(
            run, "move_exact", False, move=True)
        stale, stale_tuple, stale_aux, stale_log = capture(
            run, "move_legacy", True, move=True, history_legacy=True)
        if not MOVE_RE.search(moved_log) or not MOVE_RE.search(stale_log):
            raise RuntimeError("pair move hook did not run")
        exact_clears = [int(match[1]) for match in CLEAR_RE.findall(moved_log)
                        if match[0] == "plane/continuity"]
        stale_clears = [int(match[1]) for match in CLEAR_RE.findall(stale_log)
                        if match[0] == "plane/continuity"]
        if not exact_clears or max(exact_clears) < 12:
            raise RuntimeError(
                f"current pair did not clear history after the move: "
                f"{exact_clears}")
        if any(frame >= 12 for frame in stale_clears):
            raise RuntimeError(
                f"legacy history control cleared unexpectedly: {stale_clears}")
        move_delta = np.abs(moved - stale)
        move_mean = float(move_delta.mean())
        move_fraction = float((move_delta.max(axis=2) > 2.0).mean())
        if move_mean < 0.05 or move_fraction < 0.002:
            raise RuntimeError(
                f"pair plane move did not expose stale history: "
                f"mean={move_mean:.4f} fraction={move_fraction:.4f}")

        odd, odd_tuple, odd_aux, odd_log = capture(
            run, "odd_resize", False, resize=True)
        if odd_aux[1] != 0 or odd_aux[3] != 0:
            raise RuntimeError(
                f"incomplete pair still supplied SSR aux: {odd_aux}")
        if not odd_aux[0] == 0:
            raise RuntimeError(
                f"odd resize left a regular plane count: {odd_aux}")
        print("SSR_AUX_PAIR_CHECK: PASS "
              f"exact_n={exact_tuple[1]} d={exact_tuple[2]:.3f} "
              f"legacy_n={legacy_tuple[1]} "
              f"pair_ssr={len(owned_pair)} "
              f"mean={mean:.3f} fraction={fraction:.4f} "
              f"move={move_mean:.3f}/{move_fraction:.4f} "
              f"history=clear/stale odd_aux={odd_aux}")
        return 0
    except (OSError, RuntimeError) as error:
        print(f"SSR_AUX_PAIR_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
