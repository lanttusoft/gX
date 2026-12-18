#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I176 C06 — the planar capture must not leave a BeginTexture scope
#   open across the frame boundary. The buffer audit reports frame_scope_leak
#   for the initial unmatched clear scope; this gate requires zero.
"""Check the planar capture balances its wrapper texture scope."""

import argparse
from pathlib import Path
import re
import sys
import tempfile

import audit_common as audit


OUT = audit.SCRATCH / "planar_scope_check"
TARGET_BEGIN_RE = re.compile(
    r"DRAW_TARGET: begin frame=(\d+) fbo=(\d+) color=\d+ depth=\d+ "
    r"vp=(\d+)x(\d+) stack=(\d+) prevFbo=(\d+) prevRead=(\d+) "
    r"prevVp=(\d+)x(\d+)@(-?\d+),(-?\d+)")
TARGET_END_RE = re.compile(
    r"DRAW_TARGET: end frame=(\d+) restore=(\d+) vp=(\d+)x(\d+) "
    r"stack=(\d+) read=(\d+) actualDraw=(\d+) actualRead=(\d+) "
    r"origin=(-?\d+),(-?\d+) bindMatch=(\d) vpMatch=(\d) matrixMatch=(\d)")
TARGET_END_LEGACY_RE = re.compile(
    r"DRAW_TARGET: end frame=(\d+) restore=(\d+) vp=(\d+)x(\d+) "
    r"stack=(\d+)\s*$")
SPLIT_FRAME = 20
ODD_WIDTH = 961
ODD_HEIGHT = 601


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
            "GX_T_BLOOM": "0",
            "GX_T_TAA": "0",
            "GX_T_FOG": "0",
            "GX_T_SSAO": "0",
            "GX_GFX_BUFFER_AUDIT": "1",
            "GX_DRAW_TARGET_TRACE": "1",
            "GX_T_DRAW_TARGET_SPLIT_FRAME": str(SPLIT_FRAME),
        }, clean=True)
        result = audit.run_scene(
            "--showcase-planar", environment, width=ODD_WIDTH,
            height=ODD_HEIGHT, frames=31, shot_frame=30, timeout=180,
            check=True, clean=True)
        log = audit.strip_ansi(result.stdout or "")
        (run / "renderer.log").write_text(log)
        lines = log.splitlines()
        leaks = [line for line in lines if "frame_scope_leak" in line]
        mismatches = [line for line in lines
                      if "op=target_end" in line and "match=0" in line]
        bind_mismatches = [line for line in lines
                           if "bind_mismatch" in line]
        errors = [line for line in lines
                  if "target_scope_underflow" in line
                  or "target_scope_overflow" in line]
        if leaks:
            raise RuntimeError(
                f"planar capture left {len(leaks)} scope leak(s): "
                f"{leaks[0]}")
        if mismatches:
            raise RuntimeError(
                f"planar target identity mismatch: {mismatches[0]}")
        if bind_mismatches:
            raise RuntimeError(
                f"planar buffer-audit bind mismatch: {bind_mismatches[0]}")
        if errors:
            raise RuntimeError(f"planar target scope error: {errors[0]}")
        starts = []
        nested = 0
        split_witness = 0
        for line in lines:
            begin = TARGET_BEGIN_RE.search(line)
            if begin:
                entry = {
                    "frame": int(begin.group(1)),
                    "fbo": int(begin.group(2)),
                    "vp": (int(begin.group(3)), int(begin.group(4))),
                    "stack": int(begin.group(5)),
                    "prevFbo": int(begin.group(6)),
                    "prevRead": int(begin.group(7)),
                    "prevVp": (int(begin.group(8)), int(begin.group(9)),
                               int(begin.group(10)), int(begin.group(11))),
                }
                if entry["stack"] != len(starts) + 1:
                    raise RuntimeError(
                        f"unexpected DRAW_TARGET begin stack: {line}")
                starts.append(entry)
                continue
            end = TARGET_END_RE.search(line)
            if end:
                frame = int(end.group(1))
                restore = int(end.group(2))
                viewport = (int(end.group(3)), int(end.group(4)))
                depth = int(end.group(5))
                read_fbo = int(end.group(6))
                actual_draw = int(end.group(7))
                actual_read = int(end.group(8))
                origin = (int(end.group(9)), int(end.group(10)))
                checks = (int(end.group(11)), int(end.group(12)),
                          int(end.group(13)))
                if not starts or depth != len(starts) - 1:
                    raise RuntimeError(
                        f"unbalanced DRAW_TARGET stack: {line}")
                popped = starts[-1]
                if frame != popped["frame"]:
                    raise RuntimeError(
                        f"end frame {frame} != begin frame {popped['frame']}")
                if depth <= 0:
                    raise RuntimeError(
                        f"unexpected actual-state nested end at depth 0: {line}")
                if restore != popped["prevFbo"] or read_fbo != popped["prevRead"]:
                    raise RuntimeError(
                        f"nested split FBO restore {restore}/{read_fbo} != "
                        f"saved {popped['prevFbo']}/{popped['prevRead']}: "
                        f"{line}")
                if actual_draw != restore or actual_read != read_fbo:
                    raise RuntimeError(
                        f"post-restore GL FBO query {actual_draw}/{actual_read} "
                        f"!= restored {restore}/{read_fbo}: {line}")
                if viewport + origin != popped["prevVp"]:
                    raise RuntimeError(
                        f"nested viewport restore {viewport}@{origin} != "
                        f"saved {popped['prevVp']}: {line}")
                if checks != (1, 1, 1):
                    raise RuntimeError(
                        f"nested restore self-check failed "
                        f"bind/vp/matrix={checks}: {line}")
                if starts[-2]["fbo"] != restore:
                    raise RuntimeError(
                        f"nested restore {restore} != enclosing "
                        f"{starts[-2]['fbo']}: {line}")
                if (frame == SPLIT_FRAME and depth == 1
                        and popped["prevRead"] != popped["prevFbo"]
                        and origin != (0, 0)
                        and popped["vp"][0] % 2 == 1
                        and popped["vp"][1] % 2 == 1):
                    split_witness += 1
                nested += 1
                starts.pop()
                continue
            legacy = TARGET_END_LEGACY_RE.search(line)
            if not legacy:
                continue
            depth = int(legacy.group(5))
            if not starts or depth != len(starts) - 1:
                raise RuntimeError(
                    f"unbalanced DRAW_TARGET stack: {line}")
            if depth > 0:
                raise RuntimeError(
                    f"nested end missing actual-state fields: {line}")
            starts.pop()
        if starts:
            raise RuntimeError(
                f"unclosed DRAW_TARGET scope(s): {starts[-4:]}")
        if nested < 1:
            raise RuntimeError("no nested target restore exercised")
        if split_witness < 1:
            raise RuntimeError(
                "distinct read/draw FBO + nonzero viewport + odd nested "
                "target witness missing")
        print("PLANAR_SCOPE_CHECK: PASS scope_leaks=0 "
              f"target_mismatch=0 bind_mismatch=0 nested_restores={nested} "
              f"nested_viewports=yes split_witness={split_witness} "
              f"odd_target={ODD_WIDTH}x{ODD_HEIGHT}")
        return 0
    except (OSError, RuntimeError) as error:
        print(f"PLANAR_SCOPE_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
