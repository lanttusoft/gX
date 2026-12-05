#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I167 — CPU/GPU parity for the standalone ideal-mirror reference.
#   The fixture has no authored planar flags, so both arms use metalness >=
#   0.5 as the mirror predicate (GX_T_ORACLE_GPU_REFERENCE_ALL=1).

import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import oracle_cpu_path as oracle  # noqa: E402
import oracle_gpu_check as gpu_check  # noqa: E402
import audit_common as audit  # noqa: E402


OUT = "/tmp/opencode/oracle_gpu_reference"
BOUNCES = 2


def main():
    global OUT
    OUT = (os.path.abspath(sys.argv[1]) if len(sys.argv) > 1
           else str(audit.fresh_capture_root("oracle_gpu_reference")))
    gpu_check.OUT = OUT
    os.makedirs(OUT, exist_ok=True)
    bvh, materials = oracle.make_scene(matte_fixture=False)
    cpu = oracle.render_gpu_reference(
        bvh, materials, gpu_check.WIDTH, gpu_check.HEIGHT,
        bounces=BOUNCES) * gpu_check.EXPOSURE
    first = gpu_check.capture(
        "reference_first", bounces=BOUNCES, reference=True)
    repeat = gpu_check.capture(
        "reference_repeat", bounces=BOUNCES, reference=True)
    off = gpu_check.capture(
        "reference_oracle_off", bounces=BOUNCES, reference=True,
        enabled=False)
    gpu = first[::-1, :, :3]
    #ai: the M9 reference replaces the full HDR scene; its alpha is not a
    #    geometry mask, so activation uses CPU primary coverage.
    cpu_aov = oracle.surface_aovs(bvh, gpu_check.WIDTH, gpu_check.HEIGHT)
    mask = cpu_aov["coverage"]
    activation = gpu_check.activation_delta(first, off, mask)
    print("  oracle-off activation %.6f" % activation)
    delta = np.abs(cpu - gpu)
    mae = float(delta.mean())
    p95 = float(np.percentile(delta, 95))
    maximum = float(delta.max())
    repeat_error = float(np.abs(first - repeat).max())
    print("oracle-gpu reference")
    print("  linear HDR MAE %.6f" % mae)
    print("  linear HDR P95 %.6f" % p95)
    print("  linear HDR max %.6f" % maximum)
    print("  repeat max error %.6f" % repeat_error)
    failures = []
    if mae > 0.008:
        failures.append("GPU/CPU linear-HDR MAE exceeds 0.008")
    if p95 > 0.016:
        failures.append("GPU/CPU linear-HDR P95 exceeds 0.016")
    if maximum > 0.05:
        failures.append("GPU/CPU linear-HDR maximum exceeds 0.05")
    if repeat_error != 0.0:
        failures.append("GPU HDR capture is not deterministic")
    if activation is None or activation < 0.001:
        failures.append("oracle-off arm did not change the image")
    if failures:
        for failure in failures:
            print("FAIL: " + failure, file=sys.stderr)
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
