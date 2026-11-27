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
    r"DRAW_TARGET: begin .* fbo=(\d+) .* vp=(\d+)x(\d+) stack=(\d+)")
TARGET_END_RE = re.compile(
    r"DRAW_TARGET: end .* restore=(\d+) vp=(\d+)x(\d+) stack=(\d+)")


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
        }, clean=True)
        result = audit.run_scene(
            "--showcase-planar", environment, width=640, height=480,
            frames=31, shot_frame=30, timeout=180, check=True, clean=True)
        log = audit.strip_ansi(result.stdout or "")
        (run / "renderer.log").write_text(log)
        lines = log.splitlines()
        leaks = [line for line in lines if "frame_scope_leak" in line]
        mismatches = [line for line in lines
                      if "op=target_end" in line and "match=0" in line]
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
        if errors:
            raise RuntimeError(f"planar target scope error: {errors[0]}")
        starts = []
        nested = 0
        for line in lines:
            begin = TARGET_BEGIN_RE.search(line)
            if begin:
                starts.append((int(begin.group(1)),
                               (int(begin.group(2)), int(begin.group(3)))))
                continue
            end = TARGET_END_RE.search(line)
            if not end:
                continue
            depth = int(end.group(4))
            restore = int(end.group(1))
            viewport = (int(end.group(2)), int(end.group(3)))
            if not starts or depth != len(starts) - 1:
                raise RuntimeError(
                    f"unbalanced DRAW_TARGET stack: {line}")
            if depth > 0:
                enclosing = starts[depth - 1]
                if restore != enclosing[0] or viewport != enclosing[1]:
                    raise RuntimeError(
                        f"nested target restore {restore}/{viewport} != "
                        f"{enclosing}: {line}")
                nested += 1
            starts.pop()
        if starts:
            raise RuntimeError(
                f"unclosed DRAW_TARGET scope(s): {starts[-4:]}")
        if nested < 1:
            raise RuntimeError("no nested target restore exercised")
        print("PLANAR_SCOPE_CHECK: PASS scope_leaks=0 "
              f"target_mismatch=0 nested_restores={nested} "
              "nested_viewports=yes")
        return 0
    except (OSError, RuntimeError) as error:
        print(f"PLANAR_SCOPE_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
