#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: P2 — SSGI's final alias is consumed only when this frame's gather/blur/
#   accumulation chain accepted. A rejected gather must publish no final
#   texture and recover on the next frame.
"""Check SSGI final publication acceptance and recovery."""

import argparse
import re
import sys
from pathlib import Path

import audit_common as audit


OUT = audit.SCRATCH / "ssgi_acceptance_check"
WIDTH = 1024
HEIGHT = 768
FRAME = 45
REJECT_FRAME = 40
FINAL_RE = re.compile(
    r"SSGI_FINAL: frame=(\d+) accepted=(\d)/(\d)/(\d) stage=(\w+) tex=(\d+)")


def capture():
    environment = audit.scene_env({
        "GX_FIXED_DT": "0.016666667",
        "GX_CAM_YAW": "-35",
        "GX_CAM_PITCH": "16",
        "GX_CAM_DIST": "11",
        "GX_T_PARTICLES": "0",
        "GX_T_GODRAY": "0",
        "GX_T_FOG": "0",
        "GX_T_SSAO": "1",
        "GX_GTAO": "0",
        "GX_SSGI": "1",
        "GX_T_SSGI_BOUNCE": "0",
        "GX_T_TAA": "0",
        "GX_T_SSR": "0",
        "GX_T_REFL": "0",
        "GX_T_BLOOM": "0",
        "GX_T_DOF": "0",
        "GX_T_MOTIONBLUR": "0",
        "GX_T_FXAA": "0",
        "GX_T_SHADOWS": "0",
        "GX_T_POINT_SHADOWS": "0",
        "GX_T_COOKIES": "0",
        "GX_T_DECALS": "0",
        "GX_T_LENSFLARE": "0",
        "GX_T_RAIN": "0",
        "GX_T_SNOWFALL": "0",
        "GX_T_SPLAT": "0",
        "GX_T_SSGI_FINAL_TRACE": "1",
        "GX_T_SSGI_DRAW_REJECT": str(REJECT_FRAME),
    }, clean=True)
    result = audit.run_scene(
        "--reflectrow", environment, width=WIDTH, height=HEIGHT, fps=60,
        frames=FRAME, shot_frame=None, screenshot_dir=None, timeout=180,
        check=True)
    log = audit.strip_ansi(result.stdout or "")
    rows = {}
    for match in FINAL_RE.finditer(log):
        frame, gather, blur, accum, stage, tex = match.groups()
        rows[int(frame)] = {
            "accepted": (int(gather), int(blur), int(accum)),
            "stage": stage,
            "tex": int(tex),
        }
    return rows, log


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    try:
        with audit.settings_preserved():
            rows, log = capture()
            (out / "renderer.log").write_text(log)
        for frame in (REJECT_FRAME - 1, REJECT_FRAME + 1):
            require(frame in rows, f"frame {frame}: SSGI_FINAL trace missing")
            require(rows[frame]["accepted"] == (1, 1, 1),
                    f"frame {frame}: warm/recovery chain not accepted "
                    f"({rows[frame]})")
            require(rows[frame]["stage"] == "accum"
                    and rows[frame]["tex"] != 0,
                    f"frame {frame}: final alias not published "
                    f"({rows[frame]})")
        rejected = rows.get(REJECT_FRAME)
        require(rejected is not None,
                f"frame {REJECT_FRAME}: SSGI_FINAL trace missing")
        require(rejected["accepted"] == (0, 0, 0),
                f"frame {REJECT_FRAME}: rejected gather still accepted "
                f"({rejected})")
        require(rejected["stage"] == "none" and rejected["tex"] == 0,
                f"frame {REJECT_FRAME}: stale final alias published "
                f"({rejected})")
    except (OSError, RuntimeError) as error:
        print(f"SSGI_ACCEPTANCE: FAIL — {error}", file=sys.stderr)
        return 1
    print("SSGI_ACCEPTANCE: PASS rejected gather publishes no final alias; "
          "frames 39/41 accept the full chain")
    return 0


if __name__ == "__main__":
    sys.exit(main())
