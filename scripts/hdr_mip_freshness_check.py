#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: G04 HDR mip freshness gate. Legacy SSR generates scene mips before fog;
#   post-SSR consumers must use explicit level 0, the mipmap filter must be
#   restored after the march, and the scene target must expose a real chain.
"""Check that HDR scene mips are an SSR-internal pre-fog resource."""

import argparse
from pathlib import Path
import re
import sys
import tempfile

import numpy as np

import audit_common as audit


ROOT = audit.ROOT
BIN = audit.BIN
OUT = audit.SCRATCH / "hdr_mip_freshness_check"
WIDTH = 1024
HEIGHT = 768
FRAME = 100
MAX_STALE_MEAN = 0.05
MIN_SSR_MEAN = 1.0
MIN_MAX_LEVEL = 2
BASE = {
    "GX_T_SSR": "1",
    "GX_SSR_HDR": "0",
    "GX_T_BLOOM": "1",
    "GX_T_FOG": "1",
    "GX_FOG_DENSITY": "0.03",
    "GX_T_TAA": "0",
    "GX_T_SSAO": "0",
    "GX_T_FXAA": "0",
    "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
    "GX_T_HDR_MIP_TRACE": "1",
    "GX_NO_SETTINGS_SAVE": "1",
}
TRACE_RE = re.compile(
    r"HDR_MIPS: frame=(\d+) phase=(\w+) ssr=(\d) tex=(\d+) token=(\d+) "
    r"min=0x([0-9a-f]+) maxLevel=(-?\d+)")
POST_RE = re.compile(
    r"HDR_MIPS: frame=(\d+) phase=post_ssr filter=(\w+) token=(\d+)")
GEN_RE = re.compile(
    r"HDR_MIPS_GEN: frame=(\d+) tex=(\d+) maxLevel=(-?\d+) "
    r"rejected=(\d) accepted=(\d) token=(\d+)")


def capture(run, tag, environment=None):
    directory = run / tag
    directory.mkdir()
    result = audit.run_scene(
        "--showcase", {**BASE, **(environment or {})}, binary=BIN,
        width=WIDTH, height=HEIGHT, frames=FRAME + 21, shot_frame=FRAME,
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
            float((difference.max(axis=2) > 2.0).mean()),
            float(difference.max()))


def admission(log, label):
    matches = TRACE_RE.findall(log or "")
    if not matches:
        raise RuntimeError(f"{label}: missing HDR_MIPS inputs trace")
    frame, phase, ssr, tex, token, min_filter, max_level = matches[-1]
    if int(frame) != FRAME or phase != "inputs":
        raise RuntimeError(f"{label}: stale inputs trace {matches[-1]}")
    return {
        "frame": int(frame),
        "ssr": int(ssr),
        "tex": int(tex),
        "token": int(token),
        "min": int(min_filter, 16),
        "maxLevel": int(max_level),
    }


def generation(log, label):
    matches = GEN_RE.findall(log or "")
    if not matches:
        raise RuntimeError(f"{label}: missing HDR_MIPS_GEN trace")
    frame, tex, max_level, rejected, accepted, token = matches[-1]
    if int(frame) != FRAME:
        raise RuntimeError(f"{label}: stale HDR_MIPS_GEN trace {matches[-1]}")
    return {
        "frame": int(frame),
        "tex": int(tex),
        "maxLevel": int(max_level),
        "rejected": int(rejected),
        "accepted": int(accepted),
        "token": int(token),
    }


def post_admission(log, label):
    matches = POST_RE.findall(log or "")
    if not matches:
        raise RuntimeError(f"{label}: missing HDR_MIPS post_ssr trace")
    frame, filter_name, token = matches[-1]
    if int(frame) != FRAME:
        raise RuntimeError(f"{label}: stale post_ssr trace {matches[-1]}")
    return {"frame": int(frame), "filter": filter_name,
            "token": int(token)}


def checks(out, binary):
    global BIN
    BIN = binary
    out.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    fixed, fixed_log = capture(run, "fixed")
    fixed_inputs = admission(fixed_log, "fixed")
    fixed_post = post_admission(fixed_log, "fixed")
    fixed_gen = generation(fixed_log, "fixed")
    if fixed_inputs["ssr"] != 1 or fixed_inputs["token"] != FRAME:
        raise RuntimeError(f"fixed: missing current SSR mip token {fixed_inputs}")
    if fixed_inputs["maxLevel"] < MIN_MAX_LEVEL:
        raise RuntimeError(
            f"fixed: scene mips disabled (maxLevel={fixed_inputs['maxLevel']})")
    if fixed_gen["accepted"] != 1 or fixed_gen["rejected"] != 0 \
            or fixed_gen["token"] != FRAME:
        raise RuntimeError(f"fixed: mip generation not admitted {fixed_gen}")
    if fixed_post["filter"] != "linear" or fixed_post["token"] != 0:
        raise RuntimeError(f"fixed: filter not restored {fixed_post}")

    reject, reject_log = capture(run, "reject", {
        "GX_T_HDR_MIP_FAIL_FRAME": str(FRAME),
    })
    reject_inputs = admission(reject_log, "reject")
    reject_post = post_admission(reject_log, "reject")
    reject_gen = generation(reject_log, "reject")
    if reject_gen["accepted"] != 0 or reject_gen["rejected"] != 1 \
            or reject_gen["token"] != 0:
        raise RuntimeError(f"reject: mip generation was published {reject_gen}")
    if reject_inputs["token"] != 0 or reject_inputs["min"] != 0x2601:
        raise RuntimeError(
            f"reject: did not fall back to base level {reject_inputs}")
    if reject_post["token"] != 0:
        raise RuntimeError(f"reject: post_ssr token survived {reject_post}")

    stale, stale_log = capture(run, "stale", {"GX_T_HDR_MIP_RESTORE": "0"})
    stale_inputs = admission(stale_log, "stale")
    stale_post = post_admission(stale_log, "stale")
    if stale_inputs["maxLevel"] < MIN_MAX_LEVEL:
        raise RuntimeError(
            f"stale: scene mips disabled (maxLevel={stale_inputs['maxLevel']})")
    if stale_post["filter"] != "mipmap" or stale_post["token"] != FRAME:
        raise RuntimeError(f"stale: hook did not retain mipmap {stale_post}")

    off, off_log = capture(run, "nossr", {"GX_T_SSR": "0"})
    off_inputs = admission(off_log, "nossr")
    if off_inputs["ssr"] != 0 or off_inputs["token"] != 0:
        raise RuntimeError(f"nossr: mip token survived SSR off {off_inputs}")
    if off_inputs["min"] != 0x2601:
        raise RuntimeError(f"nossr: min filter is not linear {off_inputs}")

    stale_delta = delta(fixed, stale)
    if stale_delta[0] > MAX_STALE_MEAN or stale_delta[2] > 1.0:
        raise RuntimeError(
            f"post-SSR consumer sampled stale mips: mean {stale_delta[0]:.3f}, "
            f"max {stale_delta[2]:.0f}")
    ssr_delta = delta(fixed, off)
    if ssr_delta[0] < MIN_SSR_MEAN:
        raise RuntimeError(
            f"SSR contribution too small ({ssr_delta[0]:.3f})")
    print("HDR_MIP_FRESHNESS_CHECK: PASS "
          f"stale-filter mean={stale_delta[0]:.4f} "
          f"ssr mean={ssr_delta[0]:.3f} maxLevel={fixed_inputs['maxLevel']} "
          f"reject-gen={reject_gen['token']}/{reject_inputs['min']:#x}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"HDR_MIP_FRESHNESS_CHECK: missing binary {args.binary}",
              file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            checks(args.out.resolve(), args.binary.resolve())
    except (OSError, RuntimeError) as error:
        print(f"HDR_MIP_FRESHNESS_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
