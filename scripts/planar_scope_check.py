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
import sys
import tempfile

import audit_common as audit


OUT = audit.SCRATCH / "planar_scope_check"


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
        }, clean=True)
        result = audit.run_scene(
            "--showcase-planar", environment, width=640, height=480,
            frames=31, shot_frame=30, timeout=180, check=True, clean=True)
        log = audit.strip_ansi(result.stdout or "")
        (run / "renderer.log").write_text(log)
        leaks = [line for line in log.splitlines()
                 if "frame_scope_leak" in line]
        if leaks:
            raise RuntimeError(
                f"planar capture left {len(leaks)} scope leak(s): "
                f"{leaks[0]}")
        print("PLANAR_SCOPE_CHECK: PASS scope_leaks=0")
        return 0
    except (OSError, RuntimeError) as error:
        print(f"PLANAR_SCOPE_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
