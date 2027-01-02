#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I174 — terrain must consume the validated sun/CSM tuple, not the
#   requested flags. A warm producer or missing array storage changes the
#   tuple and must disable or single-map the terrain receiver.
"""Check terrain shadow tuple admission."""

import argparse
import math
import re
from pathlib import Path
import sys
import tempfile

import audit_common as audit
import shadow_admission_check as shadow


OUT = audit.SCRATCH / "terrain_shadow_check"
TRACE_RE = re.compile(
    r"TERRAIN_SHADOW: frame=(\d+) valid=(\d+) cascades=(\d+) "
    r"requested=(\d+) map=(\d+) array=(\d+)")
CSM_RE = re.compile(
    r"TERRAIN_CSM: frame=(\d+) cascades=(-?\d+) valid_far=(\S+) "
    r"split0=(\S+) split1=(\S+) split2=(\S+) vp1m0=(\S+) "
    r"vp2m0=(\S+) vp3m0=(\S+)")
FRAME = 40
SKIP_FROM = 20


def capture(run, tag, environment=None):
    values = {
        "GX_T_TERRAINDEPTH": "0.6",
        "GX_T_TERRAIN_SHADOW_TRACE": "1",
    }
    values.update(environment or {})
    _, log = shadow.capture(run, tag, shadow.fixture(False, True, 4),
        values)
    rows = TRACE_RE.findall(log)
    if not rows:
        raise RuntimeError(f"{tag}: no TERRAIN_SHADOW trace")
    row = rows[-1]
    csm_rows = CSM_RE.findall(log)
    if not csm_rows:
        raise RuntimeError(f"{tag}: no TERRAIN_CSM trace")

    def finite(text, label):
        try:
            value = float(text)
        except ValueError:
            raise RuntimeError(f"{tag}: malformed TERRAIN_CSM {label}")
        if not math.isfinite(value):
            raise RuntimeError(f"{tag}: nonfinite TERRAIN_CSM {label}")
        return value

    history = []
    for csm in csm_rows:
        values = [finite(csm[i], name) for i, name in enumerate(
            ("valid_far", "split0", "split1", "split2",
             "vp1m0", "vp2m0", "vp3m0"), start=2)]
        history.append({
            "frame": int(csm[0]),
            "cascades": int(csm[1]),
            "valid_far": values[0],
            "splits": tuple(values[1:4]),
            "vp1m0": values[4],
            "vp2m0": values[5],
            "vp3m0": values[6],
        })
    return {
        "frame": int(row[0]),
        "valid": int(row[1]),
        "cascades": int(row[2]),
        "requested": int(row[3]),
        "map": int(row[4]),
        "array": int(row[5]),
        "csm": history[-1],
        "csm_frames": {item["frame"]: item for item in history},
    }


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=audit.BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.out.resolve()
    OUT.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=OUT))

    try:
        #[ai: idea=GX-I366] partial-prefix and transition uniform readback controls.
        csm = capture(run, "csm")
        if csm["valid"] != 1 or csm["cascades"] != 4 \
                or csm["requested"] != 4 or csm["map"] == 0 \
                or csm["array"] == 0:
            raise RuntimeError(f"csm tuple mismatch: {csm}")
        if csm["csm"]["cascades"] != 4 \
                or csm["csm"]["valid_far"] < 1.0e9 \
                or any(abs(a - b) > 1.0e-4 for a, b in zip(
                    csm["csm"]["splits"], (10.0, 30.0, 60.0))) \
                or abs(csm["csm"]["vp1m0"]) <= 1.0e-6 \
                or abs(csm["csm"]["vp3m0"]) <= 1.0e-6:
            raise RuntimeError(f"csm uniform upload mismatch: {csm['csm']}")

        skipped = capture(run, "skipped",
            {"GX_T_SHADOW_SKIP_SUN": str(SKIP_FROM)})
        if skipped["valid"] != 0 or skipped["cascades"] != 0:
            raise RuntimeError(f"warm skip was sampled: {skipped}")
        if skipped["requested"] != 4:
            raise RuntimeError(f"warm-skip requested state changed: {skipped}")
        if skipped["csm"]["cascades"] != 0:
            raise RuntimeError(f"warm-skip uniform not cleared: {skipped}")

        single = capture(run, "single", {"GX_T_CSM_STORAGE": "0"})
        if single["valid"] != 1 or single["cascades"] != 1 \
                or single["array"] != 0 or single["map"] == 0:
            raise RuntimeError(f"single-map fallback mismatch: {single}")
        if single["requested"] != 4:
            raise RuntimeError(f"single-map requested state changed: {single}")
        if single["csm"]["cascades"] != 1 \
                or single["csm"]["valid_far"] < 1.0e9 \
                or abs(single["csm"]["vp1m0"]) > 1.0e-6 \
                or abs(single["csm"]["vp3m0"]) > 1.0e-6:
            raise RuntimeError(
                f"single-map uniform upload mismatch: {single['csm']}")

        partial = capture(run, "partial",
            {"GX_T_SHADOW_FAIL_SUN_LAYER": "2"})
        if partial["valid"] != 1 or partial["cascades"] != 2 \
                or partial["requested"] != 4:
            raise RuntimeError(f"partial prefix tuple mismatch: {partial}")
        if partial["csm"]["cascades"] != 2 \
                or abs(partial["csm"]["valid_far"] - 30.0) > 1.0e-3 \
                or any(abs(a - b) > 1.0e-4 for a, b in zip(
                    partial["csm"]["splits"], (10.0, 30.0, 30.0))) \
                or abs(partial["csm"]["vp1m0"]) <= 1.0e-6 \
                or abs(partial["csm"]["vp3m0"]) > 1.0e-6:
            raise RuntimeError(
                f"partial prefix uniform upload mismatch: "
                f"{partial['csm']}")

        transition = capture(run, "transition",
            {"GX_T_CSM_TRANSITION": "20:2"})
        if transition["valid"] != 1 or transition["cascades"] != 2 \
                or transition["requested"] != 2:
            raise RuntimeError(
                f"transition tuple mismatch: {transition}")
        pre = transition["csm_frames"].get(19)
        post = transition["csm_frames"].get(40)
        if pre is None or pre["cascades"] != 4 \
                or pre["valid_far"] < 1.0e9 \
                or abs(pre["vp3m0"]) <= 1.0e-6:
            raise RuntimeError(
                f"transition pre-state missing four-cascade VP3: {pre}")
        if post is None or post["cascades"] != 2 \
                or post["valid_far"] < 1.0e9 \
                or any(abs(a - b) > 1.0e-4 for a, b in zip(
                    post["splits"], (10.0, 30.0, 60.0))) \
                or abs(post["vp1m0"]) <= 1.0e-6 \
                or abs(post["vp2m0"]) > 1.0e-6 \
                or abs(post["vp3m0"]) > 1.0e-6:
            raise RuntimeError(
                f"transition stale VP not cleared: {post}")

        print("TERRAIN_SHADOW_CHECK: PASS "
              f"csm={csm['cascades']} map={csm['map']} array={csm['array']} "
              f"skip=off single={single['cascades']} "
              f"partial={partial['cascades']} "
              f"valid_far={partial['csm']['valid_far']:.0f} "
              f"transition={transition['cascades']}")
        return 0
    except (OSError, RuntimeError) as error:
        print(f"TERRAIN_SHADOW_CHECK: FAIL — {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
