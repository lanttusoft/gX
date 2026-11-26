#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I168 phase 2 — a regular planar receiver samples only a validated
#   current capture tuple. The diagnostic fail hook invalidates one plane and
#   the gate proves the receiver goes inactive instead of aliasing plane 0.
"""Check validated per-plane planar capture admission."""

import argparse
import re
import sys
import tempfile
from pathlib import Path

import numpy as np

import audit_common as audit
import planar_owner_check as owner


OUT = audit.SCRATCH / "planar_capture_check"
BIND_RE = re.compile(
    r"PLANAR_BIND: path=(\S+) plane=(-?\d+) capture=(\d+) pair=(\d+) "
    r"bounce=(\d+) active=(\d+)")
MIN_CHANGED_PIXELS = 1000


def parse_rows(log):
    rows = []
    for match in BIND_RE.findall(log):
        rows.append({
            "path": match[0],
            "plane": int(match[1]),
            "capture": int(match[2]),
            "pair": int(match[3]),
            "bounce": int(match[4]),
            "active": int(match[5]),
        })
    return rows


def capture(run, tag, fail_plane=None):
    extra = {"GX_T_PLANAR_CAPTURE_TRACE": "1"}
    if fail_plane is not None:
        extra["GX_T_PLANAR_CAPTURE_FAIL"] = str(fail_plane)
    image, log = owner.capture(
        run, tag, owner.fixture(), owner=True, coverage=False,
        extra_env=extra)
    rows = parse_rows(log)
    if not rows:
        raise RuntimeError(f"{tag}: no PLANAR_BIND trace")
    return image, rows


def active_planes(rows):
    return {row["plane"] for row in rows if row["active"] == 1}


def changed(left, right):
    delta = np.abs(left[..., :3] - right[..., :3])
    return int((delta.max(axis=2) > 0.001).sum()), float(delta.max())


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.out
    OUT.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=OUT))

    base, base_rows = capture(run, "base")
    fail1, fail1_rows = capture(run, "fail1", 1)
    fail0, fail0_rows = capture(run, "fail0", 0)

    base_active = active_planes(base_rows)
    if not {0, 1, 2, 3, 4}.issubset(base_active):
        raise RuntimeError(
            f"base capture did not bind all five planes: {sorted(base_active)}")
    fail1_active = active_planes(fail1_rows)
    if 1 in fail1_active:
        raise RuntimeError("plane 1 stayed active after its capture failed")
    if not fail1_rows or not any(
            row["plane"] == 1 and row["capture"] == 0 and row["active"] == 0
            for row in fail1_rows):
        raise RuntimeError("plane 1 failure was not observed in the trace")
    if fail1_active != base_active - {1}:
        raise RuntimeError(
            f"plane 1 failure changed other receivers: {sorted(fail1_active)}")
    fail0_active = active_planes(fail0_rows)
    if 0 in fail0_active:
        raise RuntimeError("plane 0 stayed active after its capture failed")
    if fail0_active != base_active - {0}:
        raise RuntimeError(
            f"plane 0 failure changed other receivers: {sorted(fail0_active)}")

    fail1_pixels, fail1_max = changed(base, fail1)
    fail0_pixels, fail0_max = changed(base, fail0)
    if fail1_pixels < MIN_CHANGED_PIXELS or fail1_max <= 0.0:
        raise RuntimeError("plane 1 failure did not change the image")
    if fail0_pixels < MIN_CHANGED_PIXELS or fail0_max <= 0.0:
        raise RuntimeError("plane 0 failure did not change the image")

    print("PLANAR_CAPTURE_CHECK: PASS "
          f"base_planes={len(base_active)} "
          f"fail1_planes={len(fail1_active)} fail1_pixels={fail1_pixels} "
          f"fail0_planes={len(fail0_active)} fail0_pixels={fail0_pixels}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
