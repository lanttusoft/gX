#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: known-alpha 3D transparency conformance gate. The lab renders two
#   back-to-front panes with alpha 0.5; front-only/back-only captures supply
#   the base colors, so the over-composite prediction is independent of
#   exposure and material defaults.
"""Check the known-alpha transparency lab against the over-composite law."""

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
        "--transparency-lab", audit.scene_env(env, clean=True),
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
        "--gfx", audit.scene_env(hooks, clean=True), width=800, height=600,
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


def check_sort_pair(run, name, camera, target, behind, front, metrics):
    def render(tag, models):
        return sort_capture(run, f"{name}_{tag}",
                            sort_preset(camera, target, models))[..., :3]
    behind_single = render("behind", [behind])
    front_single = render("front", [front])
    both = render("both", [behind, front])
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


def check_sort_controls(run):
    metrics = {}
    camera_mirror = [1.8, 0.0, -6.0]
    target_mirror = [0.2, 0.0, 0.7]
    red = [255, 20, 20, 255]
    green = [20, 255, 20, 255]
    red_behind = sort_pane([0.0, 0.0, 1.0], [1.5, 1.5, 0.05], red)
    green_mirror = sort_pane([0.0, 0.0, 0.4], [-1.5, 1.5, 0.05], green)
    check_sort_pair(run, "mirror", camera_mirror, target_mirror,
                    red_behind, green_mirror, metrics)
    camera_rot = [0.0, 0.0, -6.0]
    target_rot = [0.0, 0.0, 0.0]
    red_plane = sort_pane([0.0, 0.0, -1.45], [2.0, 2.0, 0.05], red)
    green_rotated = sort_pane([0.0, 0.0, 0.0], [3.0, 1.0, 0.05], green,
                              [0.0, 45.0, 0.0])
    check_sort_pair(run, "rotated", camera_rot, target_rot,
                    red_plane, green_rotated, metrics)
    (Path(run) / "sort_report.json").write_text(json.dumps(metrics, indent=2) + "\n")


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


def check_model_capacity(run):
    camera = [0.0, 0.0, -6.0]
    target = [0.0, 0.0, 0.0]
    visible = sort_pane([0.0, 0.0, 0.0], [2.0, 2.0, 0.05],
                        [20, 80, 255, 255])
    blockers = [
        sort_pane([900.0 + index * 4.0, 0.0, 0.0], [0.5, 0.5, 0.05],
                  [255, 20, 20, 255])
        for index in range(128)
    ]
    alone = sort_capture(run, "capacity_alone",
                         sort_preset(camera, target, [visible]))[..., :3]
    overflow = sort_capture(
        run, "capacity_129",
        sort_preset(camera, target, blockers + [visible]))[..., :3]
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
    env = audit.scene_env({
        "GX_SKIP_TESTS": "1",
        "GX_NO_SETTINGS_SAVE": "1",
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_BLEND_INHERIT": "1",
        "GX_T_BLEND_TRACE": "1",
    }, clean=True)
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


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with audit.scratch_run("transparency", root=OUT) as run:
        front = capture(run, "front", {"GX_T_TRANSPARENCY_ONE": "front"})
        back = capture(run, "back", {"GX_T_TRANSPARENCY_ONE": "back"})
        both = capture(run, "both", {})
        swap = capture(run, "swap", {"GX_T_TRANSPARENCY_SWAP": "1"})
        check_sort_controls(run)
        check_model_capacity(run)
        blend_trace_capture(run, "transparent")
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
