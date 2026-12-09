#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I197 — odd caller extent, effect coverage and RGBA ownership for the
#   motion-blur and DOF post chain.

import os
import sys
import tempfile
from pathlib import Path

import numpy as np

import audit_common as audit
import gfx_post_reject_check as reject


WIDTH = 961
HEIGHT = 601
CHANGED_FLOOR = 0.001
ALPHA_TOLERANCE = 1e-3
PIXEL_CUT = 2.0 / 255.0


def require(value, message):
    if not value:
        raise RuntimeError(message)


def judge_coverage(label, off, on, width=WIDTH, height=HEIGHT,
                   effect_floor=reject.EFFECT_FLOOR,
                   changed_floor=CHANGED_FLOOR,
                   alpha_tolerance=ALPHA_TOLERANCE):
    failures = []
    if off.shape != on.shape:
        failures.append(f"{label}: off/on extent differs")
    elif off.shape[:2] != (height, width):
        failures.append(
            f"{label}: extent {off.shape[1]}x{off.shape[0]} != {width}x{height}")
    if failures:
        return failures, {}
    delta = np.abs(on[..., :3] - off[..., :3])
    effect = float(delta.mean())
    changed = float((delta.max(axis=2) > PIXEL_CUT).mean())
    alpha = float(np.abs(on[..., 3] - off[..., 3]).mean())
    if effect <= effect_floor:
        failures.append(
            f"{label}: effect invisible ({effect:.9f} <= {effect_floor:g})")
    if changed < changed_floor:
        failures.append(
            f"{label}: changed coverage {changed:.6f} < {changed_floor:g}")
    if alpha > alpha_tolerance:
        failures.append(
            f"{label}: caller alpha drift {alpha:.9f} > {alpha_tolerance:g}")
    return failures, {"effect": effect, "changed": changed, "alpha": alpha}


def check(root, label, common, flag):
    _, off = reject.capture(root, f"{label}_off",
                            {**common, flag: "0"},
                            width=WIDTH, height=HEIGHT)
    _, on = reject.capture(root, f"{label}_on", common,
                           width=WIDTH, height=HEIGHT)
    target = reject.TARGET_FRAME
    failures, metrics = judge_coverage(
        label, off[target], on[target], WIDTH, HEIGHT)
    require(not failures, "; ".join(failures))
    print(f"  {label}: extent {WIDTH}x{HEIGHT}, effect "
          f"{metrics['effect']:.6f}, changed {metrics['changed']:.4f}, "
          f"alpha {metrics['alpha']:.9f}")


def main():
    if not audit.BIN.is_file():
        print(f"POST_COVERAGE: binary missing: {audit.BIN}", file=sys.stderr)
        return 1
    try:
        os.makedirs("/tmp/opencode", exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="gfx_post_coverage_",
                                         dir="/tmp/opencode") as temporary:
            root = Path(temporary)
            check(root, "motionblur",
                  {"GX_T_MOTIONBLUR": "1", "GX_CAM_SPIN": "3",
                   "GX_T_DOF": "0", "GX_GFX_TRANSPARENT_BG": "1"},
                  "GX_T_MOTIONBLUR")
            check(root, "dof",
                  {"GX_T_DOF": "1", "GX_T_DOFFOCAL": "1.0",
                   "GX_T_DOFRANGE": "0.5", "GX_T_MOTIONBLUR": "0",
                   "GX_GFX_TRANSPARENT_BG": "1"},
                  "GX_T_DOF")
    except (OSError, ValueError, RuntimeError) as error:
        print(f"POST_COVERAGE: FAIL: {error}", file=sys.stderr)
        return 1
    print("POST_COVERAGE: PASS — motion blur and DOF cover the 961x601 "
          "caller, preserve alpha and change a bounded interior region")
    return 0


if __name__ == "__main__":
    sys.exit(main())
