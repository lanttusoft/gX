#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I176 C07 — cubemap/IBL captures must restore the caller FBO,
#   split draw/read bindings, seamless cap and RHI matrices; the sky-only
#   callback must not leave its ortho matrices installed.
"""Check cubemap and IBL capture state isolation."""

import argparse
import re
from pathlib import Path
import sys
import tempfile

import audit_common as audit


OUT = audit.SCRATCH / "cubemap_state_check"
CUBE_RE = re.compile(
    r"CUBEMAP_STATE: path=(\S+) fbo_ok=(\d) seamless_ok=(\d) rhi_ok=(\d)")
IBL_RE = re.compile(
    r"IBL_STATE: draw=(\d+)/(\d+) read=(\d+)/(\d+) fbo=(\d) seamless=(\d)")
GL_ERROR = re.compile(
    r"GL_DEBUG \[HIGH\].*GL_INVALID_OPERATION|"
    r"\bGL_INVALID_OPERATION\b")


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.out.resolve()
    OUT.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=OUT))
    try:
        environment = audit.scene_env({
            "GX_FIXED_DT": "0.0166666667",
            "GX_T_ENVAMBIENT": "1",
            "GX_PROBE_GRID": "1",
            "GX_CUBEMAP_STATE_TRACE": "1",
            "GX_IBL_STATE_TRACE": "1",
            "GX_T_BLOOM": "0",
            "GX_T_TAA": "0",
            "GX_T_FOG": "0",
            "GX_T_SSAO": "0",
        }, clean=True)
        result = audit.run_scene(
            "--showcase-minimal", environment, width=640, height=480,
            frames=60, timeout=240, check=True, clean=True)
        log = audit.strip_ansi(result.stdout or "")
        (run / "renderer.log").write_text(log)
        if GL_ERROR.search(log):
            raise RuntimeError("GL invalid operation during captures")
        if "IBL sky cube captured" not in log:
            raise RuntimeError("IBL sky cube capture did not run")
        if "probe grid:" not in log:
            raise RuntimeError("probe grid capture did not run")
        cubes = CUBE_RE.findall(log)
        if len(cubes) < 6:
            raise RuntimeError(f"too few cubemap captures: {len(cubes)}")
        bad = [row for row in cubes
               if row[1] != "1" or row[2] != "1" or row[3] != "1"]
        if bad:
            raise RuntimeError(f"cubemap state not restored: {bad[0]}")
        ibl = IBL_RE.findall(log)
        if not ibl:
            raise RuntimeError("IBL state trace missing")
        row = ibl[-1]
        if any(row[index] != row[index + 1] for index in (0, 2)):
            raise RuntimeError(f"IBL draw/read binding changed: {row}")
        if row[4] != "1" or row[5] != "1":
            raise RuntimeError(f"IBL caller state not restored: {row}")
        diffs = [line for line in log.splitlines()
                 if "GL_STATE_DIFF cubemap_capture" in line
                 or "GL_STATE_DIFF cubemap_render_capture" in line
                 or "GL_STATE_DIFF ibl_capture" in line]
        if diffs:
            raise RuntimeError(f"capture state diff: {diffs[0]}")
        print("CUBEMAP_STATE_CHECK: PASS "
              f"cubemaps={len(cubes)} ibl=1 "
              f"draw={row[0]}/{row[1]} read={row[2]}/{row[3]} "
              f"fbo={row[4]} seamless={row[5]}")
        return 0
    except (OSError, RuntimeError) as error:
        print(f"CUBEMAP_STATE_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
