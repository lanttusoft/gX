#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: physics-entry ripple bridge gate. Boots the real --physics sandbox with
#   the GFX water surface configured over the basin; fluid splash events must
#   feed SpawnFootstepRipple. The no-water control must produce no entries or
#   ripples, and a fixed-dt repeat must be byte-identical.
"""Check physics fluid entries feed the bounded GFX water surface."""

import argparse
import json
from pathlib import Path
import re
import sys
import tempfile

import numpy as np
from PIL import Image

import audit_common as audit


OUT = Path("/tmp/opencode/physics_water_entry_check")
PHYSICS_RE = re.compile(
    r"PHYSICS_WATER_TRACE: entries=(\d+) ripples=(\d+) half=([0-9.]+) "
    r"center=([-0-9.]+),([-0-9.]+)")
WATER_RE = re.compile(
    r"WATER_RIPPLE_TRACE: count=(\d+) heightScale=([0-9.]+) "
    r"heightAbsSum=([0-9.]+)")
WADER_RE = re.compile(
    r"PHYSICS_WADER_TRACE: steps=(\d+) left=(\d+) right=(\d+) "
    r"rejected=(\d+) x=([-0-9.]+) z=([-0-9.]+) yaw=([-0-9.]+) "
    r"model=(\d+)")


def capture_case(run, tag, water, binary, wader=False, frames=30):
    directory = run / tag
    directory.mkdir()
    environment = {
        "GX_PHYSICS_WATER": "1" if water else "0",
        "GX_PHYSICS_GFX_WATER": "1",
        "GX_WATER_RIPPLE_TRACE": "1",
        "GX_PHYSICS_WATER_TRACE": "1",
        "GX_FIXED_DT": "0.0166666667",
        "GX_NO_SETTINGS_SAVE": "1",
        "GX_AUDIT_WINDOW": "hidden",
    }
    if wader:
        environment.update({
            "GX_PHYSICS_WADER": "1",
            "GX_PHYSICS_WADER_TRACE": "1",
            "GX_AI_INPUT": "0.2 pad 0 dpad-up 2000",
        })
        frames = 120
    result = audit.run_scene(
        "--physics", environment, binary=binary, width=1024, height=768,
        frames=frames, shot_frame=frames, screenshot_dir=directory,
        timeout=180, check=True, clean=True)
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: missing screenshot")
    image = np.asarray(Image.open(shot).convert("RGB"), dtype=np.float32)
    return image, log


def parse_physics(log):
    match = PHYSICS_RE.search(log)
    if not match:
        raise RuntimeError("missing PHYSICS_WATER_TRACE")
    return {
        "entries": int(match.group(1)),
        "ripples": int(match.group(2)),
        "half": float(match.group(3)),
        "center_x": float(match.group(4)),
        "center_z": float(match.group(5)),
    }


def parse_water(log):
    match = WATER_RE.search(log)
    if not match:
        return None
    return {
        "count": int(match.group(1)),
        "height_scale": float(match.group(2)),
        "height_abs_sum": float(match.group(3)),
    }


def parse_wader(log):
    matches = WADER_RE.findall(log)
    if not matches:
        raise RuntimeError("missing PHYSICS_WADER_TRACE")
    match = matches[-1]
    return {
        "steps": int(match[0]),
        "left": int(match[1]),
        "right": int(match[2]),
        "rejected": int(match[3]),
        "x": float(match[4]),
        "z": float(match[5]),
        "yaw": float(match[6]),
        "model": int(match[7]),
    }


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def source_checks():
    physics = (audit.ROOT / "src/scene/physics.c").read_text()
    header = (audit.ROOT / "src/renderer/water.h").read_text()
    water = (audit.ROOT / "src/renderer/water.c").read_text()
    vertex = (audit.ROOT / "resources/shader/water.vert").read_text()
    fragment = (audit.ROOT / "resources/shader/water.frag").read_text()
    ssr = (audit.ROOT / "resources/shader/gfx_ssr.frag").read_text()
    panel = (audit.ROOT / "src/tools/gfx/water_panel.cpp").read_text()
    required = (
        (physics, "gfx->water.poolCenter"),
        (physics, "gfx->water.poolHalfSize"),
        (physics, "gX_RendererWater_SpawnFootstepRipple"),
        (physics, "GX_PHYSICS_WATER_TRACE"),
        (physics, "GX_PHYSICS_GFX_WATER"),
        (physics, "GX_PHYSICS_WADER"),
        (physics, "PHYSICS_WADER_TRACE"),
        (physics, "gX_RendererWater_WadeSource_Update"),
        (physics, "input.binds[gX_BIND_MOVE_FORWARD]"),
        (physics, "gX_Mesh_GenCylinder"),
        (physics, "gX_Mesh_GenSphere"),
        (physics, "waderBodyModel"),
        (physics, "waderHeadModel"),
        (header, "gX_RendererWater_WadeSource_Update"),
        (header, "gX_F32v2 poolCenter"),
        (header, "GX_WATER_POOL_HALF_SIZE_DEFAULT"),
        (water, "shader_poolCenterLoc"),
        (water, "water->poolCenter"),
        (vertex, "uniform vec2 poolCenter"),
        (fragment, "uniform vec2 poolCenter"),
        (ssr, "uniform vec2 waterCenter"),
        (panel, "pool center"),
    )
    missing = [item for source, item in required if item not in source]
    if missing:
        raise RuntimeError(f"physics water-entry wiring missing: {missing}")


def checks(out, binary):
    out.mkdir(parents=True, exist_ok=True)
    source_checks()
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    first_image, first_log = capture_case(run, "first", True, binary)
    second_image, second_log = capture_case(run, "second", True, binary)
    off_image, off_log = capture_case(run, "off", False, binary)
    wader_image, wader_log = capture_case(
        run, "wader", True, binary, wader=True)
    wader_repeat_image, wader_repeat_log = capture_case(
        run, "wader_repeat", True, binary, wader=True)
    first = parse_physics(first_log)
    second = parse_physics(second_log)
    off = parse_physics(off_log)
    first_water = parse_water(first_log)
    second_water = parse_water(second_log)
    off_water = parse_water(off_log)
    wader = parse_wader(wader_log)
    wader_repeat = parse_wader(wader_repeat_log)

    require(first["entries"] > 0,
            f"physics water-on produced no fluid entries: {first}")
    require(first["ripples"] > 0,
            f"physics water-on produced no ripples: {first}")
    require(first["ripples"] <= 16,
            f"ripple pool exceeded its 16-slot cap: {first}")
    require(first_water is not None and first_water["count"] > 0,
            "water-on missing a live ripple trace")
    require(first_water["count"] == first["ripples"],
            "scene and water ripple counts disagree: "
            f"{first_water} vs {first}")
    require(abs(first["half"] - 2.95) < 0.001
            and abs(first["center_x"] - 6.4) < 0.001
            and abs(first["center_z"] + 2.4) < 0.001,
            f"physics pool surface is not configured over the basin: {first}")
    require(off["entries"] == 0 and off["ripples"] == 0,
            f"water-off control produced fluid entries/ripples: {off}")
    require(off_water is None or off_water["count"] == 0,
            f"water-off control has a live ripple trace: {off_water}")
    require(first == second,
            f"physics water trace is not deterministic: {first} vs {second}")
    require(first_water == second_water,
            "water ripple trace is not deterministic: "
            f"{first_water} vs {second_water}")
    require(np.array_equal(first_image, second_image),
            "physics water capture is not byte-identical")
    require(not np.array_equal(first_image, off_image),
            "water-on/off captures are identical")
    require(wader["steps"] >= 2,
            f"wader demo produced too few steps: {wader}")
    require(wader["z"] > -4.2,
            f"wader demo did not move into the pool: {wader}")
    require(abs(wader["left"] - wader["right"]) <= 1,
            f"wader demo feet did not alternate: {wader}")
    require(wader["rejected"] == 0,
            f"wader demo stepped outside the pool: {wader}")
    require(wader["model"] == 1,
            f"wader demo avatar is missing: {wader}")
    require(wader == wader_repeat,
            f"wader demo trace is not deterministic: "
            f"{wader} vs {wader_repeat}")
    require(np.array_equal(wader_image, wader_repeat_image),
            "wader demo capture is not byte-identical")

    metrics = {
        "entries": first["entries"],
        "ripples": first["ripples"],
        "water_count": first_water["count"],
        "half": first["half"],
        "center_x": first["center_x"],
        "center_z": first["center_z"],
        "off_entries": off["entries"],
        "off_ripples": off["ripples"],
        "wader": wader,
        "repeat_exact": True,
    }
    (run / "report.json").write_text(json.dumps(metrics, indent=2) + "\n")
    print("PHYSICS_WATER_ENTRY_CHECK: PASS "
          f"entries={metrics['entries']} ripples={metrics['ripples']} "
          f"half={metrics['half']:.2f} "
          f"center={metrics['center_x']:.1f},{metrics['center_z']:.1f} "
          f"wader-steps={wader['steps']} "
          f"wader=({wader['x']:.1f},{wader['z']:.1f}) "
          "repeat exact off=0")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=audit.BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"PHYSICS_WATER_ENTRY_CHECK: missing binary {args.binary}",
              file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            checks(args.out.resolve(), args.binary.resolve())
    except (OSError, RuntimeError) as error:
        print(f"PHYSICS_WATER_ENTRY_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
