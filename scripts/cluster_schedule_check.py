#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: L01 — the Forward+ tile grid must be built before the opaque consumer,
#   not left one frame behind. The live pass dump and cluster trace are the
#   evidence; this gate does not judge lighting appearance.

import re
import sys

import audit_common as audit


BASE = {
    "GX_FIXED_DT": "0.0166666667",
    "GX_FRAMES": "8",
    "GX_T_HUD": "0",
    "GX_PASS_DUMP": "1",
    "GX_T_CLUSTER_TRACE": "1",
}


def require(value, message):
    if not value:
        raise RuntimeError(message)


def main():
    if not audit.BIN.is_file():
        print(f"CLUSTER_SCHEDULE: binary missing: {audit.BIN}",
              file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            result = audit.run_scene(
                "--showcase", audit.scene_env(BASE, clean=True),
                width=640, height=480, fps=60, frames=8, timeout=120)
        log = audit.strip_ansi(result.stdout or "")
        require(result.returncode == 0,
                f"scene failed ({result.returncode})\n{log[-3000:]}")
        passes = {name: int(index) for index, name in re.findall(
            r"PASS (\d+) (\w+)", log)}
        require("clusters" in passes and "opaque" in passes,
                "pass dump missing clusters/opaque")
        require(passes["clusters"] < passes["opaque"],
                f"clusters pass {passes['clusters']} runs after opaque "
                f"{passes['opaque']}")
        builds = [
            (int(frame), int(tiles_x), int(tiles_y), int(span))
            for frame, tiles_x, tiles_y, span in re.findall(
                r"CLUSTERS: build frame=(\d+) tiles=(\d+)x(\d+) span=(\d+)",
                log)
        ]
        require(bool(builds), "cluster build trace missing")
        require(all(tx > 0 and ty > 0 and span > 0
                    for _, tx, ty, span in builds),
                "cluster build had empty tiles/span")
        first = builds[0]
        require(first[0] >= 2, "cluster build did not run in the first draw")
        print(f"  pass order: clusters={passes['clusters']} "
              f"< opaque={passes['opaque']}; first build={first}")
    except (OSError, ValueError, RuntimeError) as error:
        print(f"CLUSTER_SCHEDULE: FAIL: {error}", file=sys.stderr)
        return 1
    print("CLUSTER_SCHEDULE: PASS — current tile grid feeds the opaque draw")
    return 0


if __name__ == "__main__":
    sys.exit(main())
