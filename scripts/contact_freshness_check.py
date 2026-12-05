#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: P2 — contact shadows are a late producer consumed by the next frame's
#    forward pass. The consumer must accept exactly the previous frame's
#    accepted map, never a loaded-but-unwritten or rejected map. A resize
#    clears the stamp and recovers on the next accepted production.
"""Check contact-map producer acceptance, consumer freshness and resize."""
import argparse
import json
import re
import sys
from pathlib import Path

import audit_common as audit


OUT = audit.SCRATCH / "contact_freshness_check"
WIDTH = 640
HEIGHT = 480
FRAME = 48
REJECT_FRAME = 10
RESIZE_FRAME = 44
RESIZE_TO = "320x240"
OLD_MAP = (320, 240)
NEW_MAP = (160, 120)
APPLY_RE = re.compile(
    r"CONTACT_APPLY: frame=(\d+) apply=(\d) mapFrame=(\d+) loaded=(\d)")
FINAL_RE = re.compile(
    r"CONTACT_FINAL: frame=(\d+) accepted=(\d) size=(\d+)x(\d+) "
    r"mapFrame=(\d+) tex=(\d+)")
RESIZE_RE = re.compile(
    r"CONTACT_RESIZE: frame=(\d+) size=(\d+)x(\d+) mapFrame=(\d+)")


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def parse(log):
    applies = {}
    finals = {}
    resizes = {}
    for match in APPLY_RE.finditer(log):
        frame, apply, map_frame, loaded = (int(value)
                                           for value in match.groups())
        applies[frame] = {
            "apply": apply, "mapFrame": map_frame, "loaded": loaded}
    for match in FINAL_RE.finditer(log):
        frame, accepted, width, height, map_frame, tex = (
            int(value) for value in match.groups())
        finals[frame] = {
            "accepted": accepted, "size": (width, height),
            "mapFrame": map_frame, "tex": tex}
    for match in RESIZE_RE.finditer(log):
        frame, width, height, map_frame = (
            int(value) for value in match.groups())
        resizes[frame] = {
            "size": (width, height), "mapFrame": map_frame}
    return {"applies": applies, "finals": finals, "resizes": resizes}


def validate(traces):
    applies = traces["applies"]
    finals = traces["finals"]
    resizes = traces["resizes"]
    require(bool(applies), "no CONTACT_APPLY trace")
    require(bool(finals), "no CONTACT_FINAL trace")
    positive = sorted(frame for frame, row in applies.items()
                      if row["apply"] == 1)
    require(bool(positive), "contact consumer never applied a fresh map")
    first = positive[0]
    require(applies[first]["mapFrame"] == first - 1,
            f"frame {first}: first apply did not use the previous map")
    require(first - 1 in finals and finals[first - 1]["accepted"] == 1
            and finals[first - 1]["mapFrame"] == first - 1,
            f"frame {first - 1}: no accepted production for the first apply")
    earlier = [frame for frame in applies if frame < first]
    require(bool(earlier), "no pre-production consumer frame was traced")
    require(any(applies[frame]["apply"] == 0 for frame in earlier),
            "pre-production consumer did not reject the unfilled map")

    require(REJECT_FRAME in finals,
            f"frame {REJECT_FRAME}: producer trace missing")
    rejected = finals[REJECT_FRAME]
    require(rejected["accepted"] == 0 and rejected["mapFrame"] == 0,
            f"frame {REJECT_FRAME}: rejected producer stamped the map "
            f"({rejected})")
    after = REJECT_FRAME + 1
    require(after in applies, f"frame {after}: consumer trace missing")
    require(applies[after]["apply"] == 0
            and applies[after]["mapFrame"] == 0
            and applies[after]["loaded"] == 1,
            f"frame {after}: loaded rejected map was applied "
            f"({applies[after]})")
    require(after in finals and finals[after]["accepted"] == 1
            and finals[after]["mapFrame"] == after,
            f"frame {after}: producer did not recover")
    recovered = after + 1
    require(recovered in applies
            and applies[recovered]["apply"] == 1
            and applies[recovered]["mapFrame"] == after,
            f"frame {recovered}: consumer did not recover "
            f"({applies.get(recovered)})")

    require(RESIZE_FRAME in resizes,
            f"frame {RESIZE_FRAME}: resize trace missing")
    resized = resizes[RESIZE_FRAME]
    require(resized["size"] == NEW_MAP and resized["mapFrame"] == 0,
            f"frame {RESIZE_FRAME}: resize did not invalidate "
            f"({resized})")
    require(RESIZE_FRAME - 1 in finals
            and finals[RESIZE_FRAME - 1]["size"] == OLD_MAP,
            "pre-resize contact map did not have the old extent")
    require(RESIZE_FRAME in applies
            and applies[RESIZE_FRAME]["apply"] == 0,
            f"frame {RESIZE_FRAME}: resize frame consumed a map")
    require(RESIZE_FRAME in finals
            and finals[RESIZE_FRAME]["accepted"] == 1
            and finals[RESIZE_FRAME]["size"] == NEW_MAP
            and finals[RESIZE_FRAME]["mapFrame"] == RESIZE_FRAME,
            f"frame {RESIZE_FRAME}: producer did not publish at the new size")
    require(RESIZE_FRAME + 1 in applies
            and applies[RESIZE_FRAME + 1]["apply"] == 1
            and applies[RESIZE_FRAME + 1]["mapFrame"] == RESIZE_FRAME,
            f"frame {RESIZE_FRAME + 1}: consumer did not recover after resize")

    for frame, row in finals.items():
        if row["accepted"] == 1:
            require(row["mapFrame"] == frame,
                    f"frame {frame}: accepted production has wrong stamp")
        else:
            require(row["mapFrame"] == 0,
                    f"frame {frame}: rejected production kept a stamp")
    for frame, row in applies.items():
        if row["apply"] == 1:
            require(row["mapFrame"] == frame - 1,
                    f"frame {frame}: applied a non-previous map")
    return {
        "first_apply": first,
        "reject_frame": REJECT_FRAME,
        "resize_frame": RESIZE_FRAME,
        "frames": sorted(finals),
    }


def capture(directory):
    directory.mkdir(parents=True, exist_ok=True)
    environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_FRAMES": str(FRAME),
        "GX_T_MSAA": "0",
        "GX_T_CONTACT": "1",
        "GX_T_CONTACTAPPLY": "1",
        "GX_T_CONTACT_TRACE": "1",
        "GX_T_CONTACT_DRAW_REJECT": str(REJECT_FRAME),
        "GX_RESIZE_TEST": RESIZE_TO,
        "GX_RESIZE_TEST_FRAME": str(RESIZE_FRAME),
        "GX_T_SSAO": "0",
        "GX_T_SSGI": "0",
        "GX_T_SSR": "0",
        "GX_T_TAA": "0",
        "GX_T_FXAA": "0",
        "GX_T_FOG": "0",
        "GX_T_SHADOWS": "0",
        "GX_T_POINT_SHADOWS": "0",
        "GX_T_PARTICLES": "0",
        "GX_T_GODRAY": "0",
        "GX_T_DOF": "0",
        "GX_T_MOTIONBLUR": "0",
        "GX_T_LENSFLARE": "0",
        "GX_T_COOKIES": "0",
        "GX_T_DECALS": "0",
        "GX_T_ENVAMBIENT": "0",
        "GX_T_HUD": "0",
    }, clean=True)
    result = audit.run_scene(
        "--showcase-minimal", environment, width=WIDTH, height=HEIGHT,
        fps=60, frames=FRAME, timeout=180, check=False)
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log, encoding="utf-8")
    require(result.returncode == 0,
            f"renderer exited {result.returncode}")
    lowered = log.lower()
    require("gl_invalid" not in lowered and "compile failed" not in lowered
            and "link failed" not in lowered,
            "renderer reported a GL/shader error")
    return log


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--keep-evidence", action="store_true")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    try:
        with audit.settings_preserved():
            with audit.scratch_run(
                    "contact_freshness_check", root=out,
                    keep=args.keep_evidence) as run:
                log = capture(run)
                traces = parse(log)
                report = validate(traces)
                report["pass"] = True
                report["thresholds"] = {
                    "reject_frame": REJECT_FRAME,
                    "resize_frame": RESIZE_FRAME,
                    "old_map": OLD_MAP,
                    "new_map": NEW_MAP,
                }
                (run / "report.json").write_text(
                    json.dumps(report, indent=2) + "\n", encoding="utf-8")
    except (OSError, RuntimeError) as error:
        print(f"CONTACT_FRESHNESS: FAIL - {error}", file=sys.stderr)
        return 1
    print("CONTACT_FRESHNESS: PASS loaded/rejected maps never applied; "
          "producer recovery and resize recovery are current")
    return 0


if __name__ == "__main__":
    sys.exit(main())
