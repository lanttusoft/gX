#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: physics-entry ripple bridge gate. Boots the real --physics sandbox with
#   the GFX water surface configured over the basin; fluid splash events must
#   feed SpawnFootstepRipple. The no-water control must produce no entries or
#   ripples, and a fixed-dt repeat must be byte-identical.
"""Check physics fluid entries feed the bounded GFX water surface."""

from concurrent.futures import ThreadPoolExecutor
import argparse
import json
from pathlib import Path
import re
import sys
import tempfile

import numpy as np
from PIL import Image

import audit_common as audit


OUT = audit.SCRATCH / "physics_water_entry_check"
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
#ai: GX-I349 — bounded nested launch concurrency, matching CapturePool's
#   default worker bound for independent hidden-window probes.
PARALLEL_JOBS = 4
SCENARIO_HOOK_PREFIXES = (
    "GX_BG_", "GX_CUBEMAP_", "GX_CURSOR_", "GX_DEBUG_", "GX_DOCK_",
    "GX_GLASS_", "GX_HDRDUMP_", "GX_LED_", "GX_LOG_",
    "GX_MATERIAL_DEBUG_", "GX_PHYSICS_", "GX_SCRIPT_", "GX_SKY_",
    "GX_SSR_", "GX_SYNTH_", "GX_TEXTURE_", "GX_TEXTWRITER_", "GX_THEME_",
    "GX_WATER_", "GX_WAVETABLE_",
)
SCENARIO_HOOK_KEYS = (
    "GX_GL_MESSAGE_EXPORT", "GX_DUMP_SHADER", "GX_MATH_DUMP",
    "GX_PROFILE_TRACE", "GX_PROFILE_TRACE_EVENTS", "GX_THEME",
    "GX_ASSERT_FATAL", "GX_FORCE_BACKEND_FAIL", "GX_FRAME_WATCHDOG_MS",
    "GX_FRAME_WATCHDOG_ABORT", "GX_HIZ_DUMP", "GX_LABEL_DUMP",
    "GX_PROFILE_DUMP", "GX_REFLECTION_DEBUG", "GX_RAW_OUTPUT",
    "GX_RUN_TESTS", "GX_NO_TEXTURE_DDS", "GX_GLASS_TEST_MOVE", "GX_GTAO",
)
CAPTURE_CASES = (
    ("first", True, {}),
    ("second", True, {}),
    ("off", False, {}),
    ("wader", True, {"wader": True}),
    ("wader_repeat", True, {"wader": True}),
)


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
    environment["GX_SKIP_TESTS"] = "1"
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
        executor = self._executor
        interrupted = None
        while True:
            try:
                executor.shutdown(wait=True, cancel_futures=cancel)
            except (KeyboardInterrupt, SystemExit) as error:
                if interrupted is None:
                    interrupted = error
                cancel = True
                continue
            break
        self._executor = None
        if interrupted is not None:
            raise interrupted

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close(cancel=exc_type is not None)
        return False


def capture_case(run, tag, water, binary, wader=False, frames=30):
    directory = run / tag
    directory.mkdir()
    environment = scenario_env({
        "GX_PHYSICS_WATER": "1" if water else "0",
        "GX_PHYSICS_GFX_WATER": "1",
        "GX_WATER_RIPPLE_TRACE": "1",
        "GX_PHYSICS_WATER_TRACE": "1",
        "GX_FIXED_DT": "0.0166666667",
        "GX_NO_SETTINGS_SAVE": "1",
        "GX_AUDIT_WINDOW": "hidden",
    })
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
    (directory / "renderer.log").write_text(log, encoding="utf-8")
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
    physics = (audit.ROOT / "src/scene/physics.c").read_text(
        encoding="utf-8")
    header = (audit.ROOT / "src/renderer/water.h").read_text(
        encoding="utf-8")
    water = (audit.ROOT / "src/renderer/water.c").read_text(
        encoding="utf-8")
    vertex = (audit.ROOT / "resources/shader/water.vert").read_text(
        encoding="utf-8")
    fragment = (audit.ROOT / "resources/shader/water.frag").read_text(
        encoding="utf-8")
    ssr = (audit.ROOT / "resources/shader/gfx_ssr.frag").read_text(
        encoding="utf-8")
    panel = (audit.ROOT / "src/tools/gfx/water_panel.cpp").read_text(
        encoding="utf-8")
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


def capture_cases(run, binary):
    scenarios = None
    failed = False
    submitted = []
    pending_error = None
    results = {}
    try:
        scenarios = ScenarioPool()
        for tag, water, extra in CAPTURE_CASES:
            try:
                scenarios.submit(
                    tag, capture_case, run, tag, water, binary, **extra)
                submitted.append(tag)
            except Exception as error:
                pending_error = error
                break
        for tag in submitted:
            results[tag] = scenarios.result(tag)
        if pending_error is not None:
            raise pending_error
    except BaseException:
        failed = True
        raise
    finally:
        try:
            if scenarios is not None:
                scenarios.close(cancel=failed)
        except Exception as error:
            message = str(error) or type(error).__name__
            if failed:
                print(f"PHYSICS_WATER_ENTRY_CHECK: FAIL — {message}",
                      file=sys.stderr)
            else:
                raise RuntimeError(message) from error
    return results


def checks(out, binary):
    out.mkdir(parents=True, exist_ok=True)
    source_checks()
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    cases = capture_cases(run, binary)
    first_image, first_log = cases["first"]
    second_image, second_log = cases["second"]
    off_image, off_log = cases["off"]
    wader_image, wader_log = cases["wader"]
    wader_repeat_image, wader_repeat_log = cases["wader_repeat"]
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
    (run / "report.json").write_text(
        json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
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
