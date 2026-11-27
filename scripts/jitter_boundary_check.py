#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I176 C09 — water, AO and contact must consume the active jittered
#   projection; the planar sky must use the scene render extent, not a
#   different RT aspect.
"""Check projection/jitter ownership at composition boundaries."""

import argparse
import json
from pathlib import Path
import re
import sys
import tempfile

import audit_common as audit
import gfx_water_authoring_check as water_fixture


OUT = audit.SCRATCH / "jitter_boundary_check"
WIDTH = 961
HEIGHT = 601
JITTER_RE = re.compile(
    r"JITTER_BOUNDARY: path=(\w+) jitter=\(([-0-9.]+),([-0-9.]+)\) "
    r"legacy=(\d) applied=(\d)")
EXTENT_RE = re.compile(
    r"PLANAR_SKY_EXTENT: frame=(\d+) target=(\d+)x(\d+) render=(\d+)x(\d+)")


def document():
    data = water_fixture.fixture()
    data["state"].update({
        "ENABLE_WATER": True,
        "ENABLE_REFLECTIONS": False,
        "ENABLE_PLANAR_REFLECTIONS": False,
        "ENABLE_SSR": True,
        "ENABLE_SSAO": True,
        "ENABLE_BLOOM": False,
        "ENABLE_TAA": True,
        "ENABLE_FOG": False,
        "ENABLE_PROCEDURAL_SKY": True,
    })
    data["camera"] = {"position": [0, 2, -10], "target": [0, 0, 0],
                      "up": [0, 1, 0], "fovy": 45, "projection": 0}
    return data


def jitter_run(run, tag, extra=None):
    preset = run / (tag + ".json")
    preset.write_text(json.dumps(document()))
    environment = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_NO_SETTINGS_SAVE": "1",
        "GX_T_JITTER_BOUNDARY_TRACE": "1",
        "GX_T_CONTACT": "1",
        "GX_T_SSAO": "1",
        "GX_T_TAA": "1",
    }
    environment.update(extra or {})
    result = audit.run_scene(
        "--gfx", audit.scene_env(environment, clean=True),
        width=WIDTH, height=HEIGHT, frames=12, timeout=180,
        check=True, clean=True, extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (run / (tag + ".log")).write_text(log)
    rows = {}
    for path, x, y, legacy, applied in JITTER_RE.findall(log):
        rows[path] = (float(x), float(y), int(legacy), int(applied))
    return rows, log


def close(first, second, tolerance=1e-6):
    return (abs(first[0] - second[0]) <= tolerance
            and abs(first[1] - second[1]) <= tolerance)


def nonzero(value):
    return abs(value[0]) > 1e-7 or abs(value[1]) > 1e-7


def planar_run(run):
    environment = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_PLANAR_SKY_EXTENT_TRACE": "1",
        "GX_T_BLOOM": "0",
        "GX_T_TAA": "0",
        "GX_T_FOG": "0",
        "GX_T_SSAO": "0",
    }
    result = audit.run_scene(
        "--showcase-planar", audit.scene_env(environment, clean=True),
        width=WIDTH, height=HEIGHT, frames=9, timeout=180,
        check=True, clean=True)
    log = audit.strip_ansi(result.stdout or "")
    (run / "planar.log").write_text(log)
    rows = EXTENT_RE.findall(log)
    if len(rows) < 3:
        raise RuntimeError(f"planar sky extent trace missing: {len(rows)}")
    for frame, tw, th, rw, rh in rows:
        if (int(tw), int(th)) != (int(rw), int(rh)):
            raise RuntimeError(
                f"planar sky extent mismatch frame={frame}: "
                f"{tw}x{th} vs {rw}x{rh}")
        if (int(tw), int(th)) != (WIDTH, HEIGHT):
            raise RuntimeError(
                f"planar sky extent not the scene extent: {tw}x{th}")
    return rows


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.out.resolve()
    OUT.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=OUT))
    try:
        with audit.settings_clean():
            current, _ = jitter_run(run, "current")
            water_legacy, _ = jitter_run(
                run, "water_legacy", {"GX_T_WATER_LEGACY_JITTER": "1"})
            ao_legacy, _ = jitter_run(
                run, "ao_legacy", {"GX_T_AO_LEGACY_JITTER": "1"})
            planar = planar_run(run)

        required = ("water", "ssgi", "gtao", "contact")
        missing = [path for path in required if path not in current]
        if missing:
            raise RuntimeError(f"missing jitter paths: {missing}")
        reference = current["water"]
        for path in required:
            value = current[path]
            if not nonzero(value) or value[3] != 1:
                raise RuntimeError(f"{path} did not consume active jitter: {value}")
            if not close(value, reference):
                raise RuntimeError(
                    f"{path} jitter {value} != water {reference}")
        if water_legacy["water"][3] != 0 \
                or water_legacy["water"][2] != 1:
            raise RuntimeError(f"water legacy control wrong: {water_legacy}")
        if any(water_legacy[path][3] != 1
               for path in ("ssgi", "gtao", "contact")):
            raise RuntimeError(f"water legacy changed AO paths: {water_legacy}")
        for path in ("ssgi", "gtao", "contact"):
            if ao_legacy[path][3] != 0 or ao_legacy[path][2] != 1:
                raise RuntimeError(
                    f"AO legacy control still jittered {path}: {ao_legacy[path]}")
        if ao_legacy["water"][3] != 1:
            raise RuntimeError(f"AO legacy changed water jitter: {ao_legacy}")

        print("JITTER_BOUNDARY_CHECK: PASS "
              f"jitter=({reference[0]:.6f},{reference[1]:.6f}) "
              f"paths={sorted(required)} applied=1/1 legacy=water0/ao0 "
              f"planar={planar[-1][1]}x{planar[-1][2]}")
        return 0
    except (OSError, RuntimeError, ValueError) as error:
        print(f"JITTER_BOUNDARY_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
