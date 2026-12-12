#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I207 — AOV timeline gate. One temporal capture run writes beauty PNGs,
#   real sim/wall/dt/camera metadata and same-frame color/normal/depth GXRT
#   dumps; pass_bundle then composes a real 2×2 grid sequence with the recorded
#   cadence. Diagnostic tier; no engine payload change.
"""Capture a real AOV timeline and compose its pass-grid GIF/MP4."""

import argparse
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

import numpy as np
from PIL import Image

import audit_common as audit
import pass_bundle
import temporal_capture as capture


FRAMES = 8
START = 8
SPIN = 4.0
FPS = 30.0
WIDTH = 640
HEIGHT = 480
CELL_WIDTH = 480
CELL_HEIGHT = 360
FONT_SIZE = 14
CELLS = "linear_color,normal,depth,text"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def capture_arguments(out):
    return SimpleNamespace(
        out=out, force=True, frames=FRAMES, start=START, every=1, loop=0,
        scene="--showcase-minimal", spin=SPIN, yaw=None, pitch=None,
        dist=None, fps=FPS, width=WIDTH, height=HEIGHT,
        binary=capture.DEFAULT_BIN, timeout=240, no_gif=True, video=False,
        taa=False, aov=True)


def sequence_arguments(manifest, out):
    return SimpleNamespace(
        grid="2x2", cells=CELLS, out=out, cell_width=CELL_WIDTH,
        cell_height=CELL_HEIGHT, fit="contain", manifest=manifest,
        font_size=FONT_SIZE, no_labels=False, no_video=False,
        pass_dir=None, color_dir=None, normal_dir=None, depth_dir=None)


def require_stat(pixels, label):
    require(bool(np.isfinite(pixels).all()),
            f"{label} contains non-finite samples")
    return {
        "min": float(pixels.min()),
        "max": float(pixels.max()),
        "std": float(pixels[:, :, :min(3, pixels.shape[2])].std()),
    }


def validate_passes(out, manifest):
    names = manifest.get("passes", {}).get("names")
    require(names == ["linear_color", "normal", "depth"],
            f"unexpected pass names {names}")
    frames = manifest["frames"]
    for frame in frames:
        passes = frame.get("passes")
        require(isinstance(passes, dict), "frame is missing its pass map")
        require(set(passes) == set(names), "frame pass map is incomplete")
    first = frames[0]
    color = pass_bundle.read_gxrt(out / first["passes"]["linear_color"])
    normal = pass_bundle.read_gxrt(out / first["passes"]["normal"])
    depth = pass_bundle.read_gxrt(out / first["passes"]["depth"])
    require(color.shape == (HEIGHT, WIDTH, 4),
            f"color extent {color.shape}")
    require(normal.shape == (HEIGHT, WIDTH, 4),
            f"normal extent {normal.shape}")
    require(depth.shape == (HEIGHT, WIDTH, 1),
            f"depth extent {depth.shape}")
    color_stats = require_stat(color, "color")
    normal_stats = require_stat(normal, "normal")
    depth_stats = require_stat(depth, "depth")
    require(color_stats["max"] > 1.0,
            f"color is not linear HDR (max {color_stats['max']:.3f})")
    require(color_stats["std"] >= 0.02,
            f"color is flat (std {color_stats['std']:.3f})")
    require(normal_stats["min"] >= 0.0 and normal_stats["max"] <= 1.0,
            "normal is outside the encoded 0..1 range")
    require(normal_stats["std"] >= 0.02,
            f"normal is flat (std {normal_stats['std']:.3f})")
    require(depth_stats["max"] - depth_stats["min"] >= 1.0e-3,
            f"depth range {depth_stats['max'] - depth_stats['min']:.6f}")
    return {
        "names": names,
        "files": len(frames) * len(names),
        "color": color_stats,
        "normal": normal_stats,
        "depth": depth_stats,
    }


def validate_timeline(manifest, grid):
    require(grid["frame_count"] == FRAMES,
            f"grid frame count {grid['frame_count']}")
    require(grid["width"] == 2 * CELL_WIDTH
            and grid["height"] == 2 * CELL_HEIGHT,
            f"grid extent {grid['width']}x{grid['height']}")
    require(grid.get("passes", {}).get("source") == "gxrt",
            "grid lost the AOV pass metadata")
    for index, (source, composed) in enumerate(
            zip(manifest["frames"], grid["frames"])):
        for key in ("frame", "sim_time", "wall_time", "dt", "camera"):
            require(composed.get(key) == source.get(key),
                    f"grid frame {index} changed {key}")
        require(composed.get("passes") == source.get("passes"),
                f"grid frame {index} changed its pass map")


def validate_grid_image(path):
    with Image.open(path) as image:
        require(image.size == (2 * CELL_WIDTH, 2 * CELL_HEIGHT),
                f"grid image extent {image.size}")
        regions = {
            "linear_color": (0, 0, CELL_WIDTH, CELL_HEIGHT),
            "normal": (CELL_WIDTH, 0, 2 * CELL_WIDTH, CELL_HEIGHT),
            "depth": (0, CELL_HEIGHT, CELL_WIDTH, 2 * CELL_HEIGHT),
        }
        stats = {}
        for name, box in regions.items():
            pixels = np.asarray(
                image.crop(box).crop((24, 40, CELL_WIDTH - 24,
                                      CELL_HEIGHT - 24)),
                dtype=np.float32)
            std = float(pixels.std())
            require(std >= 1.0, f"grid {name} cell is flat (std {std:.3f})")
            stats[name] = std
        text = np.asarray(
            image.crop((CELL_WIDTH, CELL_HEIGHT, 2 * CELL_WIDTH,
                        2 * CELL_HEIGHT)), dtype=np.float32)
        require(float(text.max()) > 128.0, "grid text cell is empty")
    return stats


def validate_video(grid_out, grid, grid_manifest):
    video = grid.get("video") or {}
    if "skipped" in video:
        return "skipped"
    path = Path(grid_out) / video["path"]
    require(path.is_file(), f"missing video {path}")
    capture.validate_video(path, grid_manifest, capture.probe_video(path))
    require(video.get("frame_count") == FRAMES,
            f"video frames {video.get('frame_count')}")
    return str(video["frame_count"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path,
                        default=audit.SCRATCH / "aov_timeline_check")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    try:
        with audit.settings_clean():
            run = Path(tempfile.mkdtemp(prefix="run_", dir=args.out))
            capture_out = run / "capture"
            out, manifest, validation, _summary = capture.run_capture(
                capture_arguments(capture_out))
            require(validation["camera_moved"] > 0,
                    "AOV timeline camera did not move")
            passes = validate_passes(out, manifest)
            grid_out = run / "grid"
            pass_bundle.sequence(sequence_arguments(
                out / "capture.json", grid_out))
            grid = json.loads((grid_out / "grid.json").read_text())
            validate_timeline(manifest, grid)
            validate_grid_image(grid_out / grid["frames"][0]["path"])
            require(grid["gif"]["delays_cs"] == [3] * FRAMES,
                    f"GIF delays {grid['gif']['delays_cs']}")
            grid_manifest = {
                "width": grid["width"],
                "height": grid["height"],
                "frame_count": grid["frame_count"],
                "loop": int(grid["gif"]["loop"]),
                "frames": grid["frames"],
            }
            capture.validate_gif(grid_out, grid_manifest, grid["gif"])
            video = validate_video(grid_out, grid, grid_manifest)
            print(
                "AOV_TIMELINE_CHECK: PASS "
                f"frames={validation['frame_count']} "
                f"moved={validation['camera_moved']} "
                f"passes={passes['files']} "
                f"grid={grid['width']}x{grid['height']} "
                f"gif={grid['gif']['frame_count']} video={video} "
                f"color_std={passes['color']['std']:.2f} "
                f"normal_std={passes['normal']['std']:.2f} "
                f"depth_std={passes['depth']['std']:.4f} "
                f"out={grid_out / grid['frames'][0]['path']}")
        return 0
    except (OSError, RuntimeError, ValueError,
            capture.CaptureError, pass_bundle.PassBundleError) as error:
        print(f"AOV_TIMELINE_CHECK: FAIL — {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
