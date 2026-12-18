#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I207 — one-run AOV wiring witness. A single debug run dumps resolved
#   color, shading normal, resolved depth and velocity for the same frames; the
#   gate validates all 8 frames, converts the .gxrt floats to PNGs and composes
#   a real 2×2 color/normal/depth/text pass grid. No engine payload change.
"""Capture color/normal/depth/velocity in one run and compose a pass grid."""

import argparse
import json
from pathlib import Path
import re
import struct
import sys
import tempfile

import numpy as np
from PIL import Image

import audit_common as audit
import pass_bundle


WIDTH = 640
HEIGHT = 480
FRAMES = 8
START = 8
DT = 1.0 / 30.0
CELL_WIDTH = 640
CELL_HEIGHT = 480
MIN_COLOR_STD = 0.02
MIN_NORMAL_STD = 0.02
MIN_DEPTH_STD = 1.0e-3
DUMP_PATTERN = re.compile(
    r"RT_DUMP: (\S+) frame=(\d+) (\d+)x(\d+) channels=(\d+)")


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def scene_environment(dump_dir, skip_velocity=None, extra=None):
    environment = {
        "GX_FIXED_DT": f"{DT:.10f}",
        "GX_CAM_SPIN": "4",
        "GX_T_SSR": "1",
        "GX_SSR_NORMALS": "1",
        "GX_T_AOV_DUMP": "1",
        "GX_RT_DUMP_DIR": str(dump_dir),
        "GX_RT_DUMP_FRAME": str(START),
        "GX_RT_DUMP_COUNT": str(FRAMES),
        "GX_T_BLOOM": "0",
        "GX_T_TAA": "0",
        "GX_T_FXAA": "0",
        "GX_T_FOG": "0",
        "GX_T_SHADOWS": "0",
        "GX_T_POINT_SHADOWS": "0",
        "GX_T_SSAO": "0",
        "GX_T_HUD": "0",
        "GX_T_PARTICLES": "0",
        "GX_T_ENVAMBIENT": "0",
        "GX_AUDIT_WINDOW": "hidden",
        "GX_NO_SETTINGS_SAVE": "1",
        "GX_SKIP_TESTS": "1",
        "GX_EDITOR_DEFAULT_SCENE": "0",
    }
    if skip_velocity is not None:
        environment["GX_T_VELOCITY_SKIP_FROM"] = str(skip_velocity)
    if extra:
        environment.update(extra)
    return audit.scene_env(environment, clean=True)


def capture_probe(directory, extra, frames=2):
    directory.mkdir(parents=True, exist_ok=True)
    environment = scene_environment(directory, extra=extra)
    result = audit.run_scene(
        "--showcase-minimal", environment, width=WIDTH, height=HEIGHT,
        fps=None, frames=START + frames + 2, timeout=240, check=False)
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log, encoding="utf-8")
    require(result.returncode == 0,
            f"AOV probe exited {result.returncode}")
    lowered = log.lower()
    require("gl_invalid" not in lowered and "compile failed" not in lowered
            and "link failed" not in lowered,
            "AOV probe reported a GL/shader error")
    dumps = {}
    for match in DUMP_PATTERN.finditer(log):
        name, frame, width, height, channels = match.groups()
        dumps[(name, int(frame))] = (int(width), int(height), int(channels))
    return log, dumps


def capture(directory, require_velocity=True, skip_velocity=None):
    directory.mkdir(parents=True, exist_ok=True)
    result = audit.run_scene(
        "--showcase-minimal", scene_environment(directory, skip_velocity),
        width=WIDTH, height=HEIGHT, fps=None, frames=START + FRAMES + 2,
        timeout=240, check=False)
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log, encoding="utf-8")
    require(result.returncode == 0,
            f"AOV capture exited {result.returncode}")
    lowered = log.lower()
    require("gl_invalid" not in lowered and "compile failed" not in lowered
            and "link failed" not in lowered,
            "AOV capture reported a GL/shader error")
    dumps = {}
    for match in DUMP_PATTERN.finditer(log):
        name, frame, width, height, channels = match.groups()
        dumps[(name, int(frame))] = (int(width), int(height), int(channels))
    expected = {
        "aov_color": 4,
        "aov_normal": 4,
        "aov_depth": 1,
        "aov_velocity": 4,
    }
    if not require_velocity:
        del expected["aov_velocity"]
    expected_keys = {
        (name, frame)
        for name in expected
        for frame in range(START, START + FRAMES)
    }
    require(set(dumps) == expected_keys,
            f"AOV dump inventory differs: "
            f"missing={sorted(expected_keys - set(dumps))[:4]} "
            f"extra={sorted(set(dumps) - expected_keys)[:4]}")
    for frame in range(START, START + FRAMES):
        for name, channels in expected.items():
            key = (name, frame)
            require(key in dumps, f"missing {name} dump for frame {frame}")
            require(dumps[key] == (WIDTH, HEIGHT, channels),
                    f"{name} frame {frame} has extent/channels "
                    f"{dumps[key]}, expected {(WIDTH, HEIGHT, channels)}")
    return dumps


def frame_stats(pixels, label):
    finite = np.isfinite(pixels)
    require(bool(finite.all()), f"{label} contains non-finite samples")
    channels = pixels.shape[2]
    std = float(pixels[:, :, :min(channels, 3)].std())
    return {
        "min": float(pixels.min()),
        "max": float(pixels.max()),
        "std": std,
    }


def validate_frame(directory, frame):
    color_path = directory / f"aov_color_{frame:06d}.gxrt"
    normal_path = directory / f"aov_normal_{frame:06d}.gxrt"
    depth_path = directory / f"aov_depth_{frame:06d}.gxrt"
    velocity_path = directory / f"aov_velocity_{frame:06d}.gxrt"
    color = pass_bundle.read_gxrt(color_path)
    normal = pass_bundle.read_gxrt(normal_path)
    depth = pass_bundle.read_gxrt(depth_path)
    velocity = pass_bundle.read_gxrt(velocity_path)
    require(color.shape == (HEIGHT, WIDTH, 4),
            f"color frame {frame} extent {color.shape}")
    require(normal.shape == (HEIGHT, WIDTH, 4),
            f"normal frame {frame} extent {normal.shape}")
    require(depth.shape == (HEIGHT, WIDTH, 1),
            f"depth frame {frame} extent {depth.shape}")
    require(velocity.shape == (HEIGHT, WIDTH, 4),
            f"velocity frame {frame} extent {velocity.shape}")
    color_stats = frame_stats(color, f"color frame {frame}")
    normal_stats = frame_stats(normal, f"normal frame {frame}")
    depth_stats = frame_stats(depth, f"depth frame {frame}")
    velocity_stats = frame_stats(velocity[:, :, :2], f"velocity frame {frame}")
    velocity_spatial = [float(velocity[:, :, channel].std())
                        for channel in range(2)]
    velocity_stats["spatial_std"] = velocity_spatial
    require(color_stats["std"] >= MIN_COLOR_STD,
            f"color frame {frame} is flat (std {color_stats['std']:.3f})")
    require(color_stats["max"] > 1.0,
            f"color frame {frame} is not linear HDR "
            f"(max {color_stats['max']:.3f})")
    require(normal_stats["std"] >= MIN_NORMAL_STD,
            f"normal frame {frame} is flat (std {normal_stats['std']:.3f})")
    require(normal_stats["min"] >= 0.0 and normal_stats["max"] <= 1.0,
            f"normal frame {frame} is outside the encoded 0..1 range")
    require(depth_stats["std"] >= MIN_DEPTH_STD,
            f"depth frame {frame} is flat (std {depth_stats['std']:.3f})")
    require(max(velocity_spatial) >= 1.0e-3,
            f"velocity frame {frame} is spatially flat "
            f"({velocity_spatial})")
    return {
        "frame": frame,
        "color": color_stats,
        "normal": normal_stats,
        "depth": depth_stats,
        "velocity": velocity_stats,
    }


def compose_grid(directory, output, frame_number):
    passes = {
        "linear_color": directory / f"aov_color_{frame_number:06d}.gxrt",
        "normal": directory / f"aov_normal_{frame_number:06d}.gxrt",
        "depth": directory / f"aov_depth_{frame_number:06d}.gxrt",
    }
    cells = ["linear_color", "normal", "depth", "text"]
    frame = {
        "frame": frame_number,
        "source": "engine AOV dumps (same run)",
        "camera": {"source": "GX_T_AOV_DUMP color/normal/depth/velocity"},
    }
    image = pass_bundle.compose_frame(
        passes, cells, 2, 2, CELL_WIDTH, CELL_HEIGHT, "contain", frame,
        True, pass_bundle.load_font(20), 20)
    output.parent.mkdir(parents=True, exist_ok=True)
    image.save(output)
    layout = pass_bundle.layout_document(
        2, 2, cells, CELL_WIDTH, CELL_HEIGHT, "contain",
        {name: str(path) for name, path in passes.items()}, str(output))
    output.with_suffix(".json").write_text(json.dumps(layout, indent=2) + "\n")
    return image, layout


def validate_grid(image, layout):
    require(image.size == (2 * CELL_WIDTH, 2 * CELL_HEIGHT),
            f"grid extent {image.size} is not 1280x960")
    require(layout["width"] == 2 * CELL_WIDTH
            and layout["height"] == 2 * CELL_HEIGHT,
            "layout extent disagrees with the grid")
    regions = {
        "color": (0, 0, CELL_WIDTH, CELL_HEIGHT),
        "normal": (CELL_WIDTH, 0, 2 * CELL_WIDTH, CELL_HEIGHT),
        "depth": (0, CELL_HEIGHT, CELL_WIDTH, 2 * CELL_HEIGHT),
    }
    stats = {}
    for name, box in regions.items():
        pixels = np.asarray(
            image.crop(box).crop((40, 60, CELL_WIDTH - 40,
                                  CELL_HEIGHT - 40)), dtype=np.float32)
        std = float(pixels.std())
        require(std >= 1.0, f"grid {name} cell is flat (std {std:.3f})")
        stats[name] = std
    text = np.asarray(
        image.crop((CELL_WIDTH, CELL_HEIGHT, 2 * CELL_WIDTH,
                    2 * CELL_HEIGHT)), dtype=np.float32)
    require(float(text.max()) > 128.0, "grid text cell is empty")
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path,
                        default=audit.SCRATCH / "aov_bundle_check")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    try:
        with audit.settings_clean():
            run = Path(tempfile.mkdtemp(prefix="run_", dir=args.out))
            dumps = capture(run)
            frames = [validate_frame(run, frame)
                      for frame in range(START, START + FRAMES)]
            skip = capture(run / "velocity_skip", require_velocity=False,
                           skip_velocity=START)
            for frame in range(START, START + FRAMES):
                require(("aov_velocity", frame) not in skip,
                        f"skipped velocity dump survived at frame {frame}")
            for label, extra in (
                    ("normal_skip", {"GX_T_NORMAL_PASS_SKIP_FRAME": str(START)}),
                    ("normal_fail", {"GX_T_NORMAL_PASS_FAIL_FRAME": str(START)}),
                    ("normal_zero_vao",
                     {"GX_T_MODEL_ZERO_VAO_FRAME": str(START)}),
                    ("normal_raymarch",
                     {"GX_GFX_RAYMARCH_DEPTH": "2",
                      "GX_RAYMARCH_DEPTH_TEST": "front",
                      "GX_T_RAYMARCH_NORMAL_REJECT_FRAME": str(START)})):
                probe_log, probe_dumps = capture_probe(run / label, {
                    **extra,
                    "GX_T_SSR_NORMAL_TRACE": "1",
                    "GX_RT_DUMP_FRAME": str(START),
                    "GX_RT_DUMP_COUNT": "2",
                })
                require(("aov_normal", START) not in probe_dumps,
                        f"{label}: stale normal AOV dump at rejected frame")
                require(("aov_normal", START + 1) in probe_dumps,
                        f"{label}: normal AOV dump did not recover")
                require(("aov_color", START) in probe_dumps
                        and ("aov_depth", START) in probe_dumps,
                        f"{label}: non-normal AOV dumps vanished")
                require(f"SSR_NORMAL_PASS: frame={START} accepted=0"
                        in probe_log,
                        f"{label}: rejected normal pass not traced")
                require(f"SSR_NORMAL_PASS: frame={START + 1} accepted=1"
                        in probe_log,
                        f"{label}: recovered normal pass not traced")
                require(f"SSR_NORMAL_BIND: frame={START} fresh=0 bound=0"
                        in probe_log,
                        f"{label}: stale normal sampler was admitted")
                require(f"SSR_NORMAL_BIND: frame={START + 1} fresh=1 bound=1"
                        in probe_log,
                        f"{label}: recovered normal sampler was not admitted")
            normal_view_log, normal_view_dumps = capture_probe(
                run / "normal_view", {
                    "GX_RT_VIEW": "normal",
                    "GX_T_NORMAL_PASS_FAIL_FRAME": str(START),
                    "GX_T_SSR_NORMAL_TRACE": "1",
                    "GX_RT_DUMP_FRAME": str(START),
                    "GX_RT_DUMP_COUNT": "2",
                })
            require(("normal", START) not in normal_view_dumps,
                    "rejected normal inspector published a retained dump")
            require(("normal", START + 1) in normal_view_dumps,
                    "recovered normal inspector did not publish")
            require(("aov_normal", START) not in normal_view_dumps,
                    "rejected normal inspector leaked an AOV dump")
            for view in ("velocity", "velocityStatic"):
                view_log, view_dumps = capture_probe(
                    run / f"{view}_view", {
                        "GX_RT_VIEW": view,
                        "GX_T_VELOCITY_SKIP_FROM": str(START + 1),
                        "GX_RT_DUMP_FRAME": str(START),
                        "GX_RT_DUMP_COUNT": "2",
                    })
                require((view, START) in view_dumps,
                        f"{view} inspector omitted the current frame")
                require((view, START + 1) not in view_dumps,
                        f"{view} inspector exposed a skipped retained frame")
            velocity_path = run / f"aov_velocity_{START:06d}.gxrt"
            velocity_original = velocity_path.read_bytes()
            uniform = np.zeros((HEIGHT, WIDTH, 4), dtype="<f4")
            uniform[..., 0] = 0.01
            uniform[..., 3] = 1.0
            header = struct.pack("<8sIII", b"GXRTF32\x00",
                                 WIDTH, HEIGHT, 4)
            try:
                velocity_path.write_bytes(header + uniform.tobytes())
                try:
                    validate_frame(run, START)
                except RuntimeError:
                    negatives = 1
                else:
                    raise RuntimeError(
                        "uniform velocity was accepted")
            finally:
                velocity_path.write_bytes(velocity_original)
            image, layout = compose_grid(run, run / "aov_grid.png", START)
            grid = validate_grid(image, layout)
            report = {
                "scene": "--showcase-minimal",
                "width": WIDTH,
                "height": HEIGHT,
                "start_frame": START,
                "frame_count": FRAMES,
                "dump_count": len(dumps),
                "frames": frames,
                "grid": {
                    "path": str(run / "aov_grid.png"),
                    "cells": ["linear_color", "normal", "depth", "text"],
                    "extent": [image.width, image.height],
                    "region_std": grid,
                },
                "layout": str(run / "aov_grid.json"),
            }
            (run / "aov_bundle.json").write_text(
                json.dumps(report, indent=2) + "\n")
            color = frames[0]["color"]
            normal = frames[0]["normal"]
            depth = frames[0]["depth"]
            velocity = frames[0]["velocity"]
            print(
                "AOV_BUNDLE_CHECK: PASS "
                f"frames={FRAMES} dumps={len(dumps)} "
                f"color_std={color['std']:.2f} "
                f"normal_std={normal['std']:.2f} "
                f"depth_std={depth['std']:.4f} "
                f"velocity_std={max(velocity['spatial_std']):.5f} "
                f"velocity_skip=absent normal_skip=absent normal_fail=absent "
                f"normal_zero_vao=absent normal_raymarch=absent "
                f"normal_view=current velocity_view=current "
                f"negatives={negatives} "
                f"grid={image.width}x{image.height} "
                f"grid_std={grid['color']:.2f}/{grid['normal']:.2f}/"
                f"{grid['depth']:.2f} "
                f"out={run / 'aov_grid.png'}")
        return 0
    except (OSError, RuntimeError, ValueError,
            pass_bundle.PassBundleError) as error:
        print(f"AOV_BUNDLE_CHECK: FAIL — {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
