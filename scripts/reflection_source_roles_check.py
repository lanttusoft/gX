#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I201 — reflectionSource and planarReflection are independent roles.
#   The LED-row floor is fill-only: it must define the SSR auxiliary plane.
#   The Y2K floor is dual-role: with SSR/aux off it must still get a regular
#   forward planar capture instead of being skipped as a source.
"""Check fill-only and dual-role reflection source composition."""

import argparse
import re
from pathlib import Path
import sys

import audit_common as audit


OUT = audit.SCRATCH / "reflection_source_roles_check"
WIDTH = 640
HEIGHT = 480
FRAME = 30
TUPLE_RE = re.compile(
    r"SSR_AUX_TUPLE: pair=(\d) n=\(([-0-9.]+),([-0-9.]+),([-0-9.]+)\) "
    r"d=([-0-9.]+)")
BIND_RE = re.compile(
    r"PLANAR_BIND: path=(\S+) plane=(-?\d+) capture=(\d+) pair=(\d+) "
    r"bounce=(\d+) active=(\d+)")


def capture(run, tag, scene, ssr):
    directory = run / tag
    directory.mkdir()
    environment = {
        "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
        "GX_NO_AE": "1",
        "GX_T_SSR": "1" if ssr else "0",
        "GX_T_SSRAUX": "1" if ssr else "0",
        "GX_SSR_AUX_TRACE": "1",
        "GX_T_PLANAR_CAPTURE_TRACE": "1",
        "GX_T_SSR_RECEIVER_TRACE": "1",
        "GX_T_BLOOM": "0",
        "GX_T_TAA": "0",
        "GX_T_FOG": "0",
        "GX_T_SSAO": "0",
        "GX_T_SHADOWS": "0",
    }
    result = audit.run_scene(
        scene, audit.scene_env(environment, clean=True),
        width=WIDTH, height=HEIGHT, frames=FRAME + 1, shot_frame=FRAME,
        timeout=300, check=False)
    log = audit.strip_ansi(result.stdout or "")
    (run / (tag + ".log")).write_text(log)
    if result.returncode != 0:
        raise RuntimeError(f"{tag}: exit {result.returncode}")
    if "GL_DEBUG [HIGH]" in log or "[ ERROR ]" in log:
        raise RuntimeError(f"{tag}: engine/GL error")
    return log


def close(actual, expected):
    return all(abs(actual[index] - expected[index]) <= 0.01
               for index in range(3))


def checks(run):
    fill_log = capture(run, "fill_only", "--ledrow", True)
    tuples = TUPLE_RE.findall(fill_log)
    if not tuples:
        raise RuntimeError("fill-only source did not publish SSR aux")
    pair, nx, ny, nz, distance = tuples[-1]
    normal = (float(nx), float(ny), float(nz))
    if int(pair) != 0 or not close(normal, (0.0, 1.0, 0.0)) \
            or abs(float(distance) - 0.075) > 0.01:
        raise RuntimeError(
            f"fill-only source plane wrong: pair={pair} n={normal} "
            f"d={distance}")

    dual_log = capture(run, "dual_role", "--showcase-y2k", False)
    binds = BIND_RE.findall(dual_log)
    active = [row for row in binds
              if int(row[3]) == 0 and int(row[2]) == 1
              and int(row[5]) == 1]
    if not active:
        raise RuntimeError(
            f"dual-role source lost its regular planar capture: {binds}")
    print(
        "REFLECTION_SOURCE_ROLES_CHECK: PASS "
        f"fill_aux_n={normal} d={float(distance):.3f} "
        f"dual_active={len(active)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    try:
        with audit.settings_clean():
            with audit.scratch_run(
                    "reflection_source_roles_check",
                    root=args.out.resolve()) as run:
                checks(run)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"REFLECTION_SOURCE_ROLES_CHECK: FAIL — {error}",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
