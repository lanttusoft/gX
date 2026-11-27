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
TUPLE_RE = re.compile(
    r"SSR_AUX_TUPLE: pair=(\d) n=\(([-0-9.]+),([-0-9.]+),([-0-9.]+)\) d=([-0-9.]+)")
TRACE_RE = re.compile(r"SSR_AUX planes=(\d+) enabled=(\d+) filled=(\d+)")
GL_ERROR = re.compile(
    r"GL_DEBUG \[HIGH\].*GL_INVALID_OPERATION|"
    r"\bGL_INVALID_OPERATION\b")


def capture(run, tag, legacy):
    directory = run / tag
    directory.mkdir()
    environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_MIRROR_PAIR": "1",
        "GX_T_SSR": "1",
        "GX_T_SSRAUX": "1",
        "GX_PLANAR_AUX": "1",
        "GX_SSR_AUX_TRACE": "1",
        "GX_T_TAA": "0",
        "GX_T_BLOOM": "0",
        "GX_T_FOG": "0",
        "GX_T_SSAO": "0",
    }, clean=True)
    if legacy:
        environment["GX_T_SSR_AUX_PAIR_LEGACY"] = "1"
    result = audit.run_scene(
        "--showcase-minimal", environment, width=WIDTH, height=HEIGHT,
        frames=FRAME + 1, shot_frame=FRAME, screenshot_dir=directory,
        timeout=180, check=True)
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
    return audit.load_rgb(shot), (pair, normal, distance), aux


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
        exact, exact_tuple, exact_aux = capture(run, "exact", False)
        legacy, legacy_tuple, legacy_aux = capture(run, "legacy", True)
        if exact_tuple[0] != 1 or exact_aux != (0, 1, 1):
            raise RuntimeError(
                f"pair aux exact trace {exact_tuple} {exact_aux}")
        if not close(exact_tuple[1], (1.0, 0.0, 0.0)) \
                or abs(exact_tuple[2] + 2.0) > 0.01:
            raise RuntimeError(f"pair aux exact tuple {exact_tuple}")
        if legacy_tuple[0] != 1 or not close(legacy_tuple[1],
                (-1.0, 0.0, 0.0)) or abs(legacy_tuple[2] + 2.0) > 0.01:
            raise RuntimeError(f"pair aux legacy tuple {legacy_tuple}")
        delta = np.abs(exact - legacy)
        mean = float(delta.mean())
        fraction = float((delta.max(axis=2) > 2.0).mean())
        if mean < 0.5 or fraction < 0.01:
            raise RuntimeError(
                f"pair aux tuple did not change the image: "
                f"mean={mean:.4f} fraction={fraction:.4f}")
        print("SSR_AUX_PAIR_CHECK: PASS "
              f"exact_n={exact_tuple[1]} d={exact_tuple[2]:.3f} "
              f"legacy_n={legacy_tuple[1]} "
              f"mean={mean:.3f} fraction={fraction:.4f}")
        return 0
    except (OSError, RuntimeError) as error:
        print(f"SSR_AUX_PAIR_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
