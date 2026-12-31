#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: known-alpha 3D transparency conformance gate. The lab renders two
#   back-to-front panes with alpha 0.5; front-only/back-only captures supply
#   the base colors, so the over-composite prediction is independent of
#   exposure and material defaults.
"""Check the known-alpha transparency lab against the over-composite law."""

from concurrent.futures import ThreadPoolExecutor
import json
import struct
import sys
from pathlib import Path

import numpy as np

import audit_common as audit


OUT = audit.SCRATCH / "transparency"
FRAME = 15
WIDTH = 1024
HEIGHT = 768
TOL = 4.0
#ai: GX-I349 — bounded nested launch concurrency, matching CapturePool's
#   default worker bound for independent hidden-window probes.
PARALLEL_JOBS = 4
SCENARIO_HOOK_PREFIXES = (
    "GX_BG_", "GX_CUBEMAP_", "GX_CURSOR_", "GX_DEBUG_", "GX_GLASS_",
    "GX_HDRDUMP_", "GX_LOG_", "GX_PHYSICS_", "GX_SCRIPT_", "GX_SKY_",
    "GX_SYNTH_", "GX_TEXTWRITER_", "GX_THEME_", "GX_WATER_", "GX_WAVETABLE_",
)
SCENARIO_HOOK_KEYS = (
    "GX_GL_MESSAGE_EXPORT", "GX_DUMP_SHADER", "GX_MATH_DUMP",
    "GX_PROFILE_TRACE", "GX_PROFILE_TRACE_EVENTS", "GX_THEME",
    "GX_ASSERT_FATAL", "GX_FORCE_BACKEND_FAIL", "GX_FRAME_WATCHDOG_MS",
    "GX_FRAME_WATCHDOG_ABORT", "GX_HIZ_DUMP", "GX_LABEL_DUMP",
    "GX_PROFILE_DUMP", "GX_RAW_OUTPUT", "GX_RUN_TESTS",
    "GX_GLASS_TEST_MOVE", "GX_GTAO",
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
        self._executor.shutdown(wait=True, cancel_futures=cancel)
        self._executor = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close(cancel=exc_type is not None)
        return False


def capture_directory(run, name):
    #ai: GX-I233 P3-1 — every capture lives in the current run child, never in
    #    a fixed directory that could retain previous-run screenshots.
    directory = Path(run) / name
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def capture(run, name, extra):
    directory = capture_directory(run, name)
    env = {
        "GX_SKIP_TESTS": "1",
        "GX_NO_SETTINGS_SAVE": "1",
        "GX_FIXED_DT": "0.0166666667",
    }
    env.update(extra)
    result = audit.run_scene(
        "--transparency-lab", scenario_env(env),
        width=WIDTH, height=HEIGHT, frames=20, fps=60, shot_frame=FRAME,
        screenshot_dir=directory, timeout=180, check=True)
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"no capture for {name}: {result.stdout[-400:]}")
    return audit.load_rgb(shot)


def center_rgb(image):
    height, width = image.shape[:2]
    return np.asarray(image[height // 2 - 4:height // 2 + 4,
                            width // 2 - 4:width // 2 + 4]).mean(axis=(0, 1))


def check_color(label, value, requirement):
    r, g, b = (float(item) for item in value)
    if not requirement(r, g, b):
        raise RuntimeError(f"{label}: center RGB {r:.1f},{g:.1f},{b:.1f}")


#ai: GX-I215 F06 — transparent sort key must match the full SRT world AABB for
#   rotated and negatively scaled panes.
def sort_preset(camera_position, camera_target, models):
    return {
        "name": "Transparent sort AABB witness",
        "state": {
            "shaderQuality": 1, "ENABLE_SSR": False, "ENABLE_SSAO": False,
            "ENABLE_SHADOWS": False, "ENABLE_TAA": False, "ENABLE_WATER": False,
            "ENABLE_MOTION_BLUR": False, "ENABLE_BLOOM": False,
            "ENABLE_REFLECTIONS": False, "ENABLE_PLANAR_REFLECTIONS": False,
            "ENABLE_PROCEDURAL_SKY": False, "ENABLE_SKYBOX": False,
            "ENABLE_VOLUME_FOG": False, "ENABLE_AGX_TONEMAP": False,
            "ENABLE_ACES_TONEMAP": False, "ENABLE_GAMMA_CORRECTION": False,
        },
        "sky": {"color": [0, 0, 0, 255]},
        "camera": {"position": camera_position, "target": camera_target,
                   "up": [0, 1, 0], "fovy": 45, "projection": 0},
        "models": models,
    }


def sort_pane(pos, scale, color, rotation=None):
    return {"path": "resources/model/primitive/cube.glb", "params": {
        "pos": pos, "scale": scale, "rotation": rotation or [0, 0, 0],
        "textVisible": False, "usePBR": True, "doubleSided": True,
        "roughness": 1.0, "albedoTint": color, "emissiveColor": color,
        "emissiveFactor": 1.0, "enableBlending": True, "blendOpacity": 0.5,
        "enableReflections": False, "receiveSSR": False}}


def sort_capture(run, name, preset):
    directory = Path(run) / name
    directory.mkdir()
    source = directory / "input.json"
    source.write_text(json.dumps(preset))
    dump = directory / "hdr.bin"
    hooks = {"GX_FIXED_DT": "0.0166666667", "GX_GFX_PRESET_LOAD": str(source),
             "GX_T_HDRDUMP": "1", "GX_HDRDUMP_FRAME": "13", "GX_HDRDUMP_PATH": str(dump)}
    result = audit.run_scene(
        "--gfx", scenario_env(hooks), width=800, height=600,
        fps=None, frames=14, timeout=180, check=True, extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    data = dump.read_bytes()
    if data[:8] != b"GXHDR1\0\0" or struct.unpack_from("<III", data, 8) != (800, 600, 4):
        raise RuntimeError("Wrong transparent sort HDR capture identity/size")
    array = np.frombuffer(data, "<f4", offset=20).reshape(600, 800, 4)
    if not np.isfinite(array).all():
        raise RuntimeError("Non-finite transparent sort HDR evidence")
    return array


def sort_control_cases():
    camera_mirror = [1.8, 0.0, -6.0]
    target_mirror = [0.2, 0.0, 0.7]
    red = [255, 20, 20, 255]
    green = [20, 255, 20, 255]
    red_behind = sort_pane([0.0, 0.0, 1.0], [1.5, 1.5, 0.05], red)
    green_mirror = sort_pane([0.0, 0.0, 0.4], [-1.5, 1.5, 0.05], green)
    camera_rot = [0.0, 0.0, -6.0]
    target_rot = [0.0, 0.0, 0.0]
    red_plane = sort_pane([0.0, 0.0, -1.45], [2.0, 2.0, 0.05], red)
    green_rotated = sort_pane([0.0, 0.0, 0.0], [3.0, 1.0, 0.05], green,
                              [0.0, 45.0, 0.0])
    return (
        ("mirror", camera_mirror, target_mirror,
         red_behind, green_mirror),
        ("rotated", camera_rot, target_rot,
         red_plane, green_rotated),
    )


def sort_pair_metrics(name, behind_single, front_single, both, metrics):
    mask = (behind_single.max(axis=2) > 0.02) & (front_single.max(axis=2) > 0.02)
    if int(mask.sum()) < 50:
        raise RuntimeError(f"{name} control has insufficient overlap: {int(mask.sum())}")
    b = behind_single[mask].ravel().astype(np.float64)
    f = front_single[mask].ravel().astype(np.float64)
    x = both[mask].ravel().astype(np.float64)
    correct_q = float(np.dot(x - f, b) / np.dot(b, b))
    correct_rms = float(np.sqrt(np.mean((x - f - correct_q * b) ** 2)))
    wrong_q = float(np.dot(x - b, f) / np.dot(f, f))
    wrong_rms = float(np.sqrt(np.mean((x - b - wrong_q * f) ** 2)))
    metrics[name] = {"correct_q": correct_q, "correct_rms": correct_rms,
                     "wrong_q": wrong_q, "wrong_rms": wrong_rms,
                     "overlap_pixels": int(mask.sum())}
    if not (0.05 < correct_q < 0.95) or correct_rms > 0.01 or wrong_rms < 0.05:
        raise RuntimeError(f"{name} transparent order mismatch: {metrics[name]}")


def validate_sort_controls(scenarios, run):
    metrics = {}
    for name, _camera, _target, _behind, _front in sort_control_cases():
        behind_single = scenarios.result(f"{name}_behind")[..., :3]
        front_single = scenarios.result(f"{name}_front")[..., :3]
        both = scenarios.result(f"{name}_both")[..., :3]
        sort_pair_metrics(name, behind_single, front_single, both, metrics)
    (Path(run) / "sort_report.json").write_text(
        json.dumps(metrics, indent=2) + "\n")


#ai: GX-I251 — the 129th transparent model must remain visible when 128
#   transparent models precede it in the model heap.
def check_capacity_images(label, alone, crowded):
    height, width = alone.shape[:2]
    if height < 8 or width < 8:
        raise RuntimeError(f"{label}: capture too small")
    region = (slice(height // 2 - 4, height // 2 + 4),
              slice(width // 2 - 4, width // 2 + 4))
    expected = np.asarray(alone[..., :3], dtype=np.float32)[region].mean(
        axis=(0, 1))
    actual = np.asarray(crowded[..., :3], dtype=np.float32)[region].mean(
        axis=(0, 1))
    if float(expected.max()) < 0.02:
        raise RuntimeError(f"{label}: solo target is not visible: {expected}")
    delta = float(np.abs(actual - expected).max())
    if delta > 0.005:
        raise RuntimeError(
            f"{label}: center RGB {actual} != solo {expected} (delta {delta})")
    return expected, actual


def capacity_case():
    camera = [0.0, 0.0, -6.0]
    target = [0.0, 0.0, 0.0]
    visible = sort_pane([0.0, 0.0, 0.0], [2.0, 2.0, 0.05],
                        [20, 80, 255, 255])
    blockers = [
        sort_pane([900.0 + index * 4.0, 0.0, 0.0], [0.5, 0.5, 0.05],
                  [255, 20, 20, 255])
        for index in range(128)
    ]
    return camera, target, visible, blockers


def validate_capacity(scenarios, run):
    alone = scenarios.result("capacity_alone")[..., :3]
    overflow = scenarios.result("capacity_129")[..., :3]
    expected, actual = check_capacity_images(
        "transparent 129th", alone, overflow)
    (Path(run) / "capacity_report.json").write_text(json.dumps({
        "models": 129,
        "solo_center": [float(value) for value in expected],
        "crowded_center": [float(value) for value in actual],
    }, indent=2) + "\n")


def blend_trace_capture(run, label):
    directory = Path(run) / "blend_trace"
    directory.mkdir(parents=True, exist_ok=True)
    env = scenario_env({
        "GX_SKIP_TESTS": "1",
        "GX_NO_SETTINGS_SAVE": "1",
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_BLEND_INHERIT": "1",
        "GX_T_BLEND_TRACE": "1",
    })
    result = audit.run_scene(
        "--transparency-lab", env, width=WIDTH, height=HEIGHT, frames=20,
        fps=60, shot_frame=FRAME, screenshot_dir=directory, timeout=180,
        check=True)
    log = audit.strip_ansi(result.stdout or "")
    lines = [line for line in log.splitlines()
             if "BLEND_TRACE: label=" + label + " " in line]
    if not lines:
        raise RuntimeError(f"no {label} blend restore trace")
    fields = {}
    for token in lines[-1].split("BLEND_TRACE:", 1)[1].split():
        if "=" not in token:
            continue
        key, value = token.split("=", 1)
        fields[key] = value
    expected = {"label": label, "enabled": "1", "src": "770", "dst": "1",
                "srcA": "771", "dstA": "0", "eq": "32778", "eqA": "32779"}
    if fields != expected:
        raise RuntimeError(
            f"{label} blend restore diverged: {fields} expected {expected}")
    return fields


def submit_tasks(scenarios, run):
    scenarios.submit("front", capture, run, "front",
                     {"GX_T_TRANSPARENCY_ONE": "front"})
    scenarios.submit("back", capture, run, "back",
                     {"GX_T_TRANSPARENCY_ONE": "back"})
    scenarios.submit("both", capture, run, "both", {})
    scenarios.submit("swap", capture, run, "swap",
                     {"GX_T_TRANSPARENCY_SWAP": "1"})
    for name, camera, target, behind, front in sort_control_cases():
        scenarios.submit(
            f"{name}_behind", sort_capture, run, f"{name}_behind",
            sort_preset(camera, target, [behind]))
        scenarios.submit(
            f"{name}_front", sort_capture, run, f"{name}_front",
            sort_preset(camera, target, [front]))
        scenarios.submit(
            f"{name}_both", sort_capture, run, f"{name}_both",
            sort_preset(camera, target, [behind, front]))
    camera, target, visible, blockers = capacity_case()
    scenarios.submit(
        "capacity_alone", sort_capture, run, "capacity_alone",
        sort_preset(camera, target, [visible]))
    scenarios.submit(
        "capacity_129", sort_capture, run, "capacity_129",
        sort_preset(camera, target, blockers + [visible]))
    scenarios.submit("blend_trace", blend_trace_capture, run, "transparent")


def checks(run):
    scenarios = ScenarioPool()
    failed = False
    try:
        submit_tasks(scenarios, run)
        front = scenarios.result("front")
        back = scenarios.result("back")
        both = scenarios.result("both")
        swap = scenarios.result("swap")
        validate_sort_controls(scenarios, run)
        validate_capacity(scenarios, run)
        scenarios.result("blend_trace")
    except BaseException:
        failed = True
        raise
    finally:
        try:
            scenarios.close(cancel=failed)
        except Exception as error:
            message = str(error) or type(error).__name__
            if failed:
                print(f"TRANSPARENCY: FAIL — {message}", file=sys.stderr)
            else:
                raise RuntimeError(message) from error
    return front, back, both, swap


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with audit.scratch_run("transparency", root=OUT) as run:
        front, back, both, swap = checks(run)
    front_c = center_rgb(front)
    back_c = center_rgb(back)
    both_c = center_rgb(both)
    swap_c = center_rgb(swap)

    check_color("front-only", front_c,
                lambda r, g, b: r > 40.0 and g < 5.0 and b < 5.0)
    check_color("back-only", back_c,
                lambda r, g, b: g > 40.0 and r < 5.0 and b < 5.0)
    # front red over back green: red keeps the front contribution, green is
    # attenuated by the front's alpha 0.5.
    check_color("both", both_c,
                lambda r, g, b: abs(r - front_c[0]) <= TOL
                and abs(g - back_c[1] * 0.5) <= TOL and b < 5.0)
    check_color("swap", swap_c,
                lambda r, g, b: abs(g - back_c[1]) <= TOL
                and abs(r - front_c[0] * 0.5) <= TOL and b < 5.0)

    for image in (front, back, both, swap):
        height, width = image.shape[:2]
        for x, y in ((4, 4), (width - 5, 4), (4, height - 5),
                     (width - 5, height - 5)):
            if float(np.max(image[y, x])) > 3.0:
                raise RuntimeError(f"background corner ({x},{y}) is not black")

    if not (both_c[0] > swap_c[0] and swap_c[1] > both_c[1]):
        raise RuntimeError("front/back ordering is not reflected in the composite")
    print(f"TRANSPARENCY: PASS — overlay "
          f"front={front_c[0]:.0f}/{front_c[1]:.0f} "
          f"back={back_c[0]:.0f}/{back_c[1]:.0f} "
          f"both={both_c[0]:.0f}/{both_c[1]:.0f} "
          f"swap={swap_c[0]:.0f}/{swap_c[1]:.0f} "
          f"transformed-sort")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError) as error:
        print(f"TRANSPARENCY: FAIL — {error}", file=sys.stderr)
        sys.exit(1)
