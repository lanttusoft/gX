#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: wading-source cadence gate. Drives the reusable source over a deterministic
#   inside-pool path at 30/60/120/240 fps; stride phase is distance-driven, so
#   the accepted step count and left/right alternation must agree across rates.
"""Check speed-driven wading cadence, alternation and pool bounds."""

from concurrent.futures import ThreadPoolExecutor
import argparse
import copy
import json
from pathlib import Path
import re
import sys
import tempfile

import audit_common as audit
import water_footstep_check as foot


OUT = audit.SCRATCH / "water_wade_check"
TRACE_RE = re.compile(
    r"WATER_WADE_TRACE: time=([-0-9.]+) x=([-0-9.]+) steps=(\d+) "
    r"left=(\d+) right=(\d+) rejected=(\d+) audio=(\d+) "
    r"phase=([0-9.]+) spawned=(\d+)")
FPS_CASES = (30, 60, 120, 240)
#ai: GX-I349 — bounded nested launch concurrency, matching CapturePool's
#   default worker bound for independent hidden-window probes.
PARALLEL_JOBS = 4
SCENARIO_HOOK_PREFIXES = (
    "GX_BG_", "GX_CUBEMAP_", "GX_DEBUG_", "GX_HDRDUMP_", "GX_LOG_",
    "GX_PHYSICS_", "GX_SKY_", "GX_SYNTH_", "GX_TEXTWRITER_", "GX_THEME_",
    "GX_WATER_", "GX_WAVETABLE_",
)
SCENARIO_HOOK_KEYS = (
    "GX_GL_MESSAGE_EXPORT", "GX_DUMP_SHADER", "GX_MATH_DUMP",
    "GX_PROFILE_TRACE", "GX_PROFILE_TRACE_EVENTS", "GX_THEME",
    "GX_ASSERT_FATAL", "GX_FORCE_BACKEND_FAIL", "GX_FRAME_WATCHDOG_MS",
    "GX_FRAME_WATCHDOG_ABORT", "GX_HIZ_DUMP", "GX_LABEL_DUMP",
    "GX_PROFILE_DUMP", "GX_RAW_OUTPUT",
)
#ai: GX-I349 — submit longest-running traces first; results still resolve in
#   the original wade validation order.
TASKS = (
    ("fps240", 240, -2.0, 2.0, ()),
    ("fps120", 120, -2.0, 2.0, ()),
    ("audio_on", 60, -2.0, 2.0, (("audio", True),)),
    ("repeat_a", 60, -2.0, 2.0, ()),
    ("fps60", 60, -2.0, 2.0, ()),
    ("repeat_b", 60, -2.0, 2.0, ()),
    ("audio_off", 60, -2.0, 2.0, (("audio", False),)),
    ("outside", 30, 5.0, 7.0, ()),
    ("fps30", 30, -2.0, 2.0, ()),
)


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


def strip_scenario_hooks(environment):
    for key in list(environment):
        if (key.startswith(SCENARIO_HOOK_PREFIXES)
                or key in SCENARIO_HOOK_KEYS
                or (key.startswith("GX_") and key.endswith("_DUMP"))):
            environment.pop(key, None)


def scenario_env(overrides=None):
    environment = audit.scene_env({}, clean=True)
    strip_scenario_hooks(environment)
    environment["GX_SCRIPT_STATE"] = "0"
    for key, value in (overrides or {}).items():
        if value is not None:
            environment[key] = str(value)
    return environment


class ScenarioPool:
    def __init__(self, jobs=PARALLEL_JOBS):
        self.jobs = max(1, int(jobs))
        self._executor = ThreadPoolExecutor(max_workers=self.jobs)
        self._futures = {}

    def submit(self, key, function, *args, **kwargs):
        if key in self._futures:
            raise ValueError(f"duplicate scenario key: {key}")
        self._futures[key] = self._executor.submit(
            function, *args, **kwargs)

    def result(self, key):
        if key not in self._futures:
            raise KeyError(f"unknown scenario key: {key}")
        return self._futures[key].result()

    def close(self, cancel=False):
        if self._executor is None:
            return
        self._executor.shutdown(wait=True, cancel_futures=cancel)
        self._executor = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close(cancel=exc_type is not None)
        return False


def run_case(run, tag, fps, start, end, binary, z=0.0, duration=1.0,
             audio=False):
    document = fixture()
    source = run / f"{tag}.json"
    source.write_text(json.dumps(document))
    environment = scenario_env({
        "GX_GFX_PRESET_LOAD": str(source),
        "GX_FIXED_DT": str(1.0 / fps),
        "GX_WATER_WADE_TEST": "1",
        "GX_WATER_WADE_TRACE": "1",
        "GX_WATER_WADE_START": str(start),
        "GX_WATER_WADE_END": str(end),
        "GX_WATER_WADE_Z": str(z),
        "GX_WATER_WADE_DURATION": str(duration),
    })
    if audio:
        environment["GX_WATER_WADE_AUDIO"] = "1"
    result = audit.run_scene(
        "--gfx", environment, binary=binary, width=1024, height=768,
        frames=fps + 2, timeout=120, check=True,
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
    scenarios = ScenarioPool()
    failed = False
    try:
        for tag, fps, start, end, options in TASKS:
            scenarios.submit(
                tag, run_case, run, tag, fps, start, end, binary,
                **dict(options))
        fps_traces = {}
        for fps in FPS_CASES:
            fps_traces[fps] = scenarios.result(f"fps{fps}")
        outside = scenarios.result("outside")
        repeat_a = scenarios.result("repeat_a")
        repeat_b = scenarios.result("repeat_b")
        audio_on = scenarios.result("audio_on")
        audio_off = scenarios.result("audio_off")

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
                    f"inside path stepped outside the pool at {fps} fps: "
                    f"{trace}")
        require(abs(base["left"] - base["right"]) <= 1,
                f"feet did not alternate: {base}")
        require(outside["rejected"] >= 1,
                f"outside path did not reject a footstep: {outside}")
        require(outside["steps"] >= 1,
                f"outside path rejected every in-pool step: {outside}")
        require(repeat_a == repeat_b,
                f"wading trace is not deterministic: {repeat_a} vs {repeat_b}")
        require(audio_on["audio"] == audio_on["steps"]
                and audio_on["audio"] > 0,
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
    except BaseException:
        failed = True
        raise
    finally:
        try:
            scenarios.close(cancel=failed)
        except Exception as error:
            message = str(error) or type(error).__name__
            if failed:
                print(f"WATER_WADE_CHECK: FAIL — {message}", file=sys.stderr)
            else:
                raise RuntimeError(message) from error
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
