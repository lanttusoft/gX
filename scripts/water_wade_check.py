#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: wading-source cadence gate. Drives the reusable source over a deterministic
#   inside-pool path at 30/60/120/240 fps; stride phase is distance-driven, so
#   the accepted step count and left/right alternation must agree across rates.
"""Check speed-driven wading cadence, alternation and pool bounds."""

import argparse
import copy
import json
from pathlib import Path
import re
import sys
import tempfile

import audit_common as audit
import water_footstep_check as foot


OUT = Path("/tmp/opencode/water_wade_check")
TRACE_RE = re.compile(
    r"WATER_WADE_TRACE: time=([-0-9.]+) x=([-0-9.]+) steps=(\d+) "
    r"left=(\d+) right=(\d+) rejected=(\d+) audio=(\d+) "
    r"phase=([0-9.]+) spawned=(\d+)")
FPS_CASES = (30, 60, 120, 240)


def fixture(pool_half=6.0):
    document = copy.deepcopy(foot.fixture(0.0))
    document["state"]["ENABLE_SSR"] = False
    document["water"].update({
        "poolHalfSize": pool_half,
        "automaticRipples": False,
    })
    return document


def parse_trace(log):
    matches = TRACE_RE.findall(log)
    if not matches:
        raise RuntimeError("missing WATER_WADE_TRACE")
    match = matches[-1]
    return {
        "time": float(match[0]),
        "x": float(match[1]),
        "steps": int(match[2]),
        "left": int(match[3]),
        "right": int(match[4]),
        "rejected": int(match[5]),
        "audio": int(match[6]),
        "phase": float(match[7]),
        "spawned": int(match[8]),
    }


def run_case(run, tag, fps, start, end, binary, z=0.0, duration=1.0,
             audio=False):
    document = fixture()
    source = run / f"{tag}.json"
    source.write_text(json.dumps(document))
    environment = {
        "GX_GFX_PRESET_LOAD": str(source),
        "GX_FIXED_DT": str(1.0 / fps),
        "GX_WATER_WADE_TEST": "1",
        "GX_WATER_WADE_TRACE": "1",
        "GX_WATER_WADE_START": str(start),
        "GX_WATER_WADE_END": str(end),
        "GX_WATER_WADE_Z": str(z),
        "GX_WATER_WADE_DURATION": str(duration),
    }
    if audio:
        environment["GX_WATER_WADE_AUDIO"] = "1"
    result = audit.run_scene(
        "--gfx", environment, binary=binary, width=1024, height=768,
        frames=fps + 2, timeout=120, check=True, clean=True,
        extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (run / f"{tag}.log").write_text(log)
    return parse_trace(log)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def source_checks():
    header = (audit.ROOT / "src/renderer/water.h").read_text()
    water = (audit.ROOT / "src/renderer/water.c").read_text()
    required = (
        (header, "gX_RendererWater_WadeSource"),
        (header, "GX_WATER_WADE_STRIDE_DEFAULT"),
        (header, "gX_RendererWater_WadeSource_Update"),
        (header, "gX_I32 audioSteps"),
        (water, "gX_RendererWater_WadeSource_Update"),
        (water, "GX_WATER_WADE_TEST"),
        (water, "GX_WATER_WADE_AUDIO"),
        (water, "source->audioSteps++"),
        (water, "gX_Audio_Gen_Play"),
        (water, "gX_RendererWater_Contains"),
        (water, "gX_RendererWater_SpawnFootstepRipple"),
    )
    missing = [item for source, item in required if item not in source]
    if missing:
        raise RuntimeError(f"wading-source wiring missing: {missing}")


def checks(out, binary):
    out.mkdir(parents=True, exist_ok=True)
    source_checks()
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    fps_traces = {}
    for fps in FPS_CASES:
        fps_traces[fps] = run_case(
            run, f"fps{fps}", fps, -2.0, 2.0, binary)
    outside = run_case(
        run, "outside", 30, 5.0, 7.0, binary)
    repeat_a = run_case(
        run, "repeat_a", 60, -2.0, 2.0, binary)
    repeat_b = run_case(
        run, "repeat_b", 60, -2.0, 2.0, binary)
    audio_on = run_case(
        run, "audio_on", 60, -2.0, 2.0, binary, audio=True)
    audio_off = run_case(
        run, "audio_off", 60, -2.0, 2.0, binary, audio=False)

    base = fps_traces[FPS_CASES[0]]
    require(base["steps"] >= 4,
            f"inside path produced too few steps: {base}")
    for fps in FPS_CASES[1:]:
        trace = fps_traces[fps]
        require(trace["steps"] == base["steps"],
                f"cadence changed at {fps} fps: {trace} vs {base}")
        require(trace["left"] == base["left"]
                and trace["right"] == base["right"],
                f"foot alternation changed at {fps} fps: {trace} vs {base}")
        require(trace["rejected"] == 0,
                f"inside path stepped outside the pool at {fps} fps: {trace}")
    require(abs(base["left"] - base["right"]) <= 1,
            f"feet did not alternate: {base}")
    require(outside["rejected"] >= 1,
            f"outside path did not reject a footstep: {outside}")
    require(outside["steps"] >= 1,
            f"outside path rejected every in-pool step: {outside}")
    require(repeat_a == repeat_b,
            f"wading trace is not deterministic: {repeat_a} vs {repeat_b}")
    require(audio_on["audio"] == audio_on["steps"] and audio_on["audio"] > 0,
            f"audio hook missed an accepted step: {audio_on}")
    require(audio_off["audio"] == 0,
            f"audio hook fired while disabled: {audio_off}")

    metrics = {
        "fps": {str(fps): fps_traces[fps] for fps in FPS_CASES},
        "outside": outside,
        "audio_on": audio_on,
        "audio_off": audio_off,
        "repeat_exact": True,
    }
    (run / "report.json").write_text(json.dumps(metrics, indent=2) + "\n")
    print("WATER_WADE_CHECK: PASS "
          f"steps={base['steps']} left={base['left']} right={base['right']} "
          f"fps={'/'.join(str(fps) for fps in FPS_CASES)} "
          f"outside={outside['steps']} accepted/"
          f"{outside['rejected']} rejected audio={audio_on['audio']}/"
          f"{audio_off['audio']} repeat exact")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=audit.BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"WATER_WADE_CHECK: missing binary {args.binary}",
              file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            checks(args.out.resolve(), args.binary.resolve())
    except (OSError, RuntimeError) as error:
        print(f"WATER_WADE_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
