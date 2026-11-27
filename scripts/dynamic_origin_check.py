#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I176 C03 — dynamic-cube consumers must use the producer's recorded
#   capture origin only with a current completed face set; the legacy
#   per-receiver origin is a control, and a warm-skipped cube fails closed.
"""Check dynamic-cube capture origin ownership and warm-skip fallback."""

import argparse
import re
from pathlib import Path
import sys
import tempfile

import numpy as np

import audit_common as audit


OUT = audit.SCRATCH / "dynamic_origin_check"
WIDTH = 640
HEIGHT = 480
FRAME = 40
CAP_RE = re.compile(
    r"DYNAMIC_CAPTURE: frame=(\d+) pos=\(([-0-9.]+),([-0-9.]+),([-0-9.]+)\) "
    r"ok=(\d) skyOnly=(\d)")
ORG_RE = re.compile(
    r"DYNAMIC_ORIGIN: frame=(\d+) model=.*? current=(\d) legacy=(\d) "
    r"recorded=\(([-0-9.]+),([-0-9.]+),([-0-9.]+)\) "
    r"used=\(([-0-9.]+),([-0-9.]+),([-0-9.]+)\)")


def capture(run, tag, legacy=False, skip=False):
    directory = run / tag
    directory.mkdir()
    environment = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_MIRROR_PAIR": "1",
        "GX_DYNAMIC_ORIGIN_TRACE": "1",
        "GX_T_VIEW_SHAKE": "1",
        "GX_T_VIEW_SHAKE_AMP": "0.2",
        "GX_T_VIEW_SHAKE_ANGLE": "0",
        "GX_T_VIEW_SHAKE_TIME": "0.5",
        "GX_T_VIEW_SHAKE_SEED": "7",
        "GX_T_TAA": "0",
        "GX_T_BLOOM": "0",
        "GX_T_FOG": "0",
        "GX_T_SSAO": "0",
    }
    if legacy:
        environment["GX_T_DYNAMIC_LEGACY_ORIGIN"] = "1"
    if skip:
        environment["GX_T_CUBEMAP_SKIP_FROM"] = "25"
    result = audit.run_scene(
        "--showcase-minimal", audit.scene_env(environment, clean=True),
        width=WIDTH, height=HEIGHT, frames=FRAME + 1, shot_frame=FRAME,
        screenshot_dir=directory, timeout=180, check=True, clean=True)
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: screenshot missing")
    return audit.load_rgb(shot), log


def close(a, b, tol=0.01):
    return all(abs(a[i] - b[i]) <= tol for i in range(3))


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.out.resolve()
    OUT.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=OUT))
    try:
        with audit.settings_clean():
            current, current_log = capture(run, "current")
            repeat, repeat_log = capture(run, "current_repeat")
            legacy, legacy_log = capture(run, "legacy", legacy=True)
            skip, skip_log = capture(run, "skip", skip=True)

        caps = CAP_RE.findall(current_log)
        orgs = ORG_RE.findall(current_log)
        if not caps or not orgs:
            raise RuntimeError("current trace missing")
        cap = caps[-1]
        if cap[4] != "1":
            raise RuntimeError(f"current capture not ok: {cap}")
        recorded = tuple(float(value) for value in cap[1:4])
        latest = [row for row in orgs if int(row[0]) == int(cap[0])]
        if not latest or any(row[1] != "1" or row[2] != "0" for row in latest):
            raise RuntimeError(f"current consumer state wrong: {latest[-3:]}")
        for row in latest:
            used = tuple(float(value) for value in row[6:9])
            if not close(used, recorded):
                raise RuntimeError(
                    f"current consumer used={used} recorded={recorded}")

        legacy_orgs = [row for row in ORG_RE.findall(legacy_log)
                       if int(row[0]) == FRAME]
        if not legacy_orgs or any(row[1] != "1" or row[2] != "1"
                                 for row in legacy_orgs):
            raise RuntimeError("legacy origin trace missing")
        legacy_used = {tuple(round(float(value), 3) for value in row[6:9])
                       for row in legacy_orgs}
        if len(legacy_used) < 2 or any(close(row, recorded)
                for row in legacy_used):
            raise RuntimeError(
                f"legacy did not split receiver origins: {legacy_used}")

        skip_caps = [row for row in CAP_RE.findall(skip_log)
                     if int(row[0]) > 25 and row[4] == "1"]
        skip_orgs = [row for row in ORG_RE.findall(skip_log)
                     if int(row[0]) == FRAME]
        if skip_caps:
            raise RuntimeError(f"warm-skip still captured a cube: {skip_caps}")
        if not skip_orgs or any(row[1] != "0" for row in skip_orgs):
            raise RuntimeError("warm-skip did not fail closed")

        delta = np.abs(current - legacy)
        mean = float(delta.mean())
        fraction = float((delta.max(axis=2) > 2.0).mean())
        if mean < 0.5 or fraction < 0.01:
            raise RuntimeError(
                f"origin change too small: mean={mean:.4f} "
                f"fraction={fraction:.4f}")
        repeat_delta = float(np.abs(current - repeat).mean())
        if repeat_delta > 0.01:
            raise RuntimeError(f"current origin not deterministic: {repeat_delta:.4f}")
        print("DYNAMIC_ORIGIN_CHECK: PASS "
              f"recorded={recorded} legacy={sorted(legacy_used)} "
              f"mean={mean:.3f} fraction={fraction:.4f} "
              f"skip=closed repeat={repeat_delta:.4f}")
        return 0
    except (OSError, RuntimeError) as error:
        print(f"DYNAMIC_ORIGIN_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
