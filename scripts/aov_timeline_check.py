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
import struct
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
CELL_ROWS = 2
CELL_COLUMNS = 3
GRID_WIDTH = CELL_COLUMNS * CELL_WIDTH
GRID_HEIGHT = CELL_ROWS * CELL_HEIGHT
FONT_SIZE = 14
CELLS = "linear_color,normal,depth,velocity,text,blank"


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
        grid="2x3", cells=CELLS, out=out, cell_width=CELL_WIDTH,
        cell_height=CELL_HEIGHT, fit="contain", manifest=manifest,
        font_size=FONT_SIZE, no_labels=False, no_video=False,
        pass_dir=None, color_dir=None, normal_dir=None, depth_dir=None)


def channel_stats(pixels, label):
    require(bool(np.isfinite(pixels).all()),
            f"{label} contains non-finite samples")
    rgb = pixels[:, :, :3]
    return {
        "min": float(rgb.min()),
        "max": float(rgb.max()),
        "channel_std": [float(rgb[:, :, index].std())
                        for index in range(3)],
    }


def validate_passes(out, manifest):
    names, files = capture.validate_pass_bundle(out, manifest)
    require(names == ["linear_color", "normal", "depth", "velocity"],
            f"unexpected pass names {names}")
    require(files == FRAMES * 4, f"pass file count {files}")
    require(manifest.get("source") == "postfx"
            and manifest.get("beauty_source") == "postfx",
            "AOV beauty is not sourced from the current postfx target")
    previous = None
    previous_postfx = None
    first = None
    for frame in manifest["frames"]:
        postfx = pass_bundle.gxrt_to_image(
            out / f"passes/postfx_{frame['frame']:06d}.gxrt", "postfx")
        postfx_pixels = np.asarray(postfx.convert("RGB"), dtype=np.float32)
        spatial = [float(postfx_pixels[:, :, channel].std())
                   for channel in range(3)]
        require(max(spatial) >= 1.0,
                f"frame {frame['frame']}: postfx is spatially flat "
                f"{spatial}")
        if previous_postfx is not None:
            postfx_delta = float(np.abs(
                postfx_pixels - previous_postfx).mean())
            require(postfx_delta >= 1.0e-3,
                    f"frame {frame['frame']}: postfx did not change "
                    f"({postfx_delta:.6f})")
        previous_postfx = postfx_pixels
        with Image.open(out / frame["path"]) as saved:
            require(saved.size == postfx.size,
                    f"frame {frame['frame']}: beauty extent changed")
            difference = float(np.abs(
                np.asarray(saved.convert("RGB"), dtype=np.float32)
                - postfx_pixels).mean())
            require(difference == 0.0,
                    f"frame {frame['frame']}: beauty PNG is not the "
                    f"postfx frame (delta {difference:.6f})")
        postfx.close()
        color = pass_bundle.read_gxrt(
            out / frame["passes"]["linear_color"])
        normal = pass_bundle.read_gxrt(
            out / frame["passes"]["normal"])
        depth = pass_bundle.read_gxrt(
            out / frame["passes"]["depth"])[:, :, 0]
        velocity = pass_bundle.read_gxrt(
            out / frame["passes"]["velocity"])[:, :, :2]
        velocity_spatial = [float(velocity[:, :, channel].std())
                            for channel in range(2)]
        require(color.shape == (HEIGHT, WIDTH, 4),
                f"color extent {color.shape}")
        require(normal.shape == (HEIGHT, WIDTH, 4),
                f"normal extent {normal.shape}")
        require(depth.shape == (HEIGHT, WIDTH),
                f"depth extent {depth.shape}")
        color_stats = channel_stats(color, "color")
        normal_stats = channel_stats(normal, "normal")
        require(color_stats["max"] > 1.0,
                f"frame {frame['frame']}: color is not linear HDR "
                f"(max {color_stats['max']:.3f})")
        require(min(color_stats["channel_std"]) >= 0.01,
                f"frame {frame['frame']}: color channel is flat "
                f"{color_stats['channel_std']}")
        require(normal_stats["min"] >= 0.0 and normal_stats["max"] <= 1.0,
                f"frame {frame['frame']}: normal is outside 0..1")
        require(min(normal_stats["channel_std"]) >= 0.01,
                f"frame {frame['frame']}: normal channel is flat "
                f"{normal_stats['channel_std']}")
        depth_range = float(depth.max() - depth.min())
        require(depth_range >= 1.0e-3,
                f"frame {frame['frame']}: depth range {depth_range:.6f}")
        require(float(depth.std()) >= 1.0e-4,
                f"frame {frame['frame']}: depth is flat")
        require(bool(np.isfinite(velocity).all()),
                f"frame {frame['frame']}: velocity is non-finite")
        velocity_std = max(velocity_spatial)
        require(velocity_std >= 1.0e-3,
                f"frame {frame['frame']}: velocity is spatially flat "
                f"({velocity_spatial})")
        if previous is not None:
            color_delta = float(np.abs(
                color[:, :, :3] - previous[0][:, :, :3]).mean())
            normal_delta = float(np.abs(
                normal[:, :, :3] - previous[1][:, :, :3]).mean())
            depth_delta = float(np.abs(depth - previous[2]).mean())
            velocity_delta = float(np.abs(velocity - previous[3]).mean())
            require(color_delta >= 1.0e-3,
                    f"frame {frame['frame']}: color did not change "
                    f"({color_delta:.6f})")
            require(normal_delta >= 5.0e-4,
                    f"frame {frame['frame']}: normal did not change "
                    f"({normal_delta:.6f})")
            require(depth_delta >= 1.0e-6,
                    f"frame {frame['frame']}: depth did not change "
                    f"({depth_delta:.8f})")
            require(velocity_delta >= 1.0e-5,
                    f"frame {frame['frame']}: velocity did not change "
                    f"({velocity_delta:.8f})")
        previous = (color, normal, depth, velocity)
        if first is None:
            first = (color_stats, normal_stats, depth_range, velocity_std)
    return {
        "names": names,
        "files": files,
        "color": first[0],
        "normal": first[1],
        "depth_range": first[2],
        "velocity_std": first[3],
    }


def validate_timeline(manifest, grid):
    require(grid["frame_count"] == FRAMES,
            f"grid frame count {grid['frame_count']}")
    require(grid["width"] == GRID_WIDTH
            and grid["height"] == GRID_HEIGHT,
            f"grid extent {grid['width']}x{grid['height']}")
    require(grid.get("passes", {}).get("source") == "gxrt",
            "grid lost the AOV pass metadata")
    expected_frames = [START + index for index in range(FRAMES)]
    actual_frames = [frame.get("frame") for frame in manifest["frames"]]
    require(actual_frames == expected_frames,
            f"frame grid {actual_frames} != {expected_frames}")
    for index, source in enumerate(manifest["frames"]):
        expected_sim = source["frame"] / FPS
        require(abs(source["sim_time"] - expected_sim) <= 1.0e-6,
                f"frame {index}: sim {source['sim_time']} != "
                f"{expected_sim}")
        require(abs(source["dt"] - 1.0 / FPS) <= 1.0e-9,
                f"frame {index}: dt {source['dt']}")
    for index, (source, composed) in enumerate(
            zip(manifest["frames"], grid["frames"])):
        for key in ("frame", "sim_time", "wall_time", "dt", "camera"):
            require(composed.get(key) == source.get(key),
                    f"grid frame {index} changed {key}")
        require(composed.get("passes") == source.get("passes"),
                f"grid frame {index} changed its pass map")


def validate_grid_image(path):
    with Image.open(path) as image:
        require(image.size == (GRID_WIDTH, GRID_HEIGHT),
                f"grid image extent {image.size}")
        regions = {
            "linear_color": (0, 0, CELL_WIDTH, CELL_HEIGHT),
            "normal": (CELL_WIDTH, 0, 2 * CELL_WIDTH, CELL_HEIGHT),
            "depth": (2 * CELL_WIDTH, 0, 3 * CELL_WIDTH, CELL_HEIGHT),
            "velocity": (0, CELL_HEIGHT, CELL_WIDTH, 2 * CELL_HEIGHT),
        }
        stats = {}
        for name, box in regions.items():
            pixels = np.asarray(
                image.crop(box).crop((24, 40, CELL_WIDTH - 24,
                                      CELL_HEIGHT - 24)),
                dtype=np.float32)
            if name == "velocity":
                spatial = [float(pixels[:, :, channel].std())
                           for channel in range(3)]
                std = max(spatial)
                require(std >= 1.0,
                        f"grid velocity cell is spatially flat {spatial}")
            else:
                std = float(pixels.std())
                require(std >= 1.0,
                        f"grid {name} cell is flat (std {std:.3f})")
            stats[name] = std
        text = np.asarray(
            image.crop((CELL_WIDTH, CELL_HEIGHT, 2 * CELL_WIDTH,
                        2 * CELL_HEIGHT)), dtype=np.float32)
        require(float(text.max()) > 128.0, "grid text cell is empty")
        blank = np.asarray(
            image.crop((2 * CELL_WIDTH + 40, CELL_HEIGHT + 40,
                        3 * CELL_WIDTH - 24, 2 * CELL_HEIGHT - 24)),
            dtype=np.float32)
        require(float(blank.max()) < 64.0, "grid blank cell is not neutral")
    return stats


def expect_failure(label, function):
    try:
        function()
    except (RuntimeError, capture.CaptureError,
            pass_bundle.PassBundleError):
        return 1
    raise RuntimeError(f"negative control accepted: {label}")


def validate_frozen_control(out, manifest):
    previous = manifest["frames"][0]["frame"]
    current = manifest["frames"][1]["frame"]
    source = out / f"passes/aov_normal_{current:06d}.gxrt"
    frozen = out / f"passes/aov_normal_{previous:06d}.gxrt"
    original = source.read_bytes()
    try:
        source.write_bytes(frozen.read_bytes())
        return expect_failure(
            "frozen normal", lambda: validate_passes(out, manifest))
    finally:
        source.write_bytes(original)


def validate_frozen_postfx(out, manifest):
    previous = manifest["frames"][0]
    current = manifest["frames"][1]
    source = out / f"passes/postfx_{current['frame']:06d}.gxrt"
    frozen = out / f"passes/postfx_{previous['frame']:06d}.gxrt"
    image_path = out / current["path"]
    postfx_original = source.read_bytes()
    png_original = image_path.read_bytes()
    try:
        source.write_bytes(frozen.read_bytes())
        image = pass_bundle.gxrt_to_image(source, "postfx")
        image.save(image_path)
        image.close()
        return expect_failure(
            "frozen postfx", lambda: validate_passes(out, manifest))
    finally:
        source.write_bytes(postfx_original)
        image_path.write_bytes(png_original)


def validate_uniform_postfx(out, manifest):
    frame = manifest["frames"][0]
    postfx = out / f"passes/postfx_{frame['frame']:06d}.gxrt"
    image_path = out / frame["path"]
    postfx_original = postfx.read_bytes()
    png_original = image_path.read_bytes()
    pixels = np.zeros((HEIGHT, WIDTH, 4), dtype="<f4")
    pixels[..., 0] = 1.0
    pixels[..., 3] = 1.0
    header = struct.pack("<8sIII", b"GXRTF32\x00",
                         WIDTH, HEIGHT, 4)
    try:
        postfx.write_bytes(header + pixels.tobytes())
        image = pass_bundle.gxrt_to_image(postfx, "postfx")
        image.save(image_path)
        image.close()
        return expect_failure(
            "uniform postfx", lambda: validate_passes(out, manifest))
    finally:
        postfx.write_bytes(postfx_original)
        image_path.write_bytes(png_original)


def validate_frozen_velocity(out, manifest):
    previous = manifest["frames"][0]
    current = manifest["frames"][1]
    source = out / f"passes/aov_velocity_{current['frame']:06d}.gxrt"
    frozen = out / f"passes/aov_velocity_{previous['frame']:06d}.gxrt"
    original = source.read_bytes()
    try:
        source.write_bytes(frozen.read_bytes())
        return expect_failure(
            "frozen velocity", lambda: validate_passes(out, manifest))
    finally:
        source.write_bytes(original)


def validate_uniform_velocity(out, manifest):
    frame = manifest["frames"][0]
    velocity = out / f"passes/aov_velocity_{frame['frame']:06d}.gxrt"
    original = velocity.read_bytes()
    pixels = np.zeros((HEIGHT, WIDTH, 4), dtype="<f4")
    pixels[..., 0] = 0.01
    pixels[..., 3] = 1.0
    header = struct.pack("<8sIII", b"GXRTF32\x00",
                         WIDTH, HEIGHT, 4)
    try:
        velocity.write_bytes(header + pixels.tobytes())
        return expect_failure(
            "uniform velocity", lambda: validate_passes(out, manifest))
    finally:
        velocity.write_bytes(original)


def validate_stride(run):
    stride_args = capture_arguments(run / "stride")
    stride_args.frames = 4
    stride_args.every = 2
    out, manifest, validation, _summary = capture.run_capture(stride_args)
    frames = [frame["frame"] for frame in manifest["frames"]]
    expected = [START + index * 2 for index in range(4)]
    require(frames == expected, f"stride frames {frames} != {expected}")
    for frame in manifest["frames"]:
        require(abs(frame["dt"] - 2.0 / FPS) <= 1.0e-9,
                f"stride dt {frame['dt']}")
    require(validation["pass_files"] == 16,
            f"stride pass files {validation['pass_files']}")
    dumps = len(list((out / "passes").glob("*.gxrt")))
    require(dumps == 20, f"stride dump count {dumps}")
    return len(frames)


def validate_video(grid_out, grid, grid_manifest):
    video = grid.get("video") or {}
    if "skipped" in video:
        require(video["skipped"] == "ffmpeg/ffprobe not found",
                f"video failed: {video['skipped']}")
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
            for frame in grid["frames"]:
                validate_grid_image(grid_out / frame["path"])
            require(grid["gif"]["delays_cs"] == [3] * FRAMES,
                    f"GIF delays {grid['gif']['delays_cs']}")
            grid_manifest = {
                "width": grid["width"],
                "height": grid["height"],
                "frame_count": grid["frame_count"],
                "loop": int(grid["gif"]["loop"]),
                "frames": grid["frames"],
            }
            durations = capture.validate_gif(
                grid_out, grid_manifest, grid["gif"])
            require(durations == [30] * FRAMES,
                    f"decoded GIF durations {durations}")
            video = validate_video(grid_out, grid, grid_manifest)
            negatives = validate_frozen_control(out, manifest)
            negatives += validate_frozen_postfx(out, manifest)
            negatives += validate_uniform_postfx(out, manifest)
            negatives += validate_frozen_velocity(out, manifest)
            negatives += validate_uniform_velocity(out, manifest)
            stride = validate_stride(run)
            print(
                "AOV_TIMELINE_CHECK: PASS "
                f"frames={validation['frame_count']} "
                f"moved={validation['camera_moved']} "
                f"passes={passes['files']} "
                f"grid={grid['width']}x{grid['height']} "
                f"gif={grid['gif']['frame_count']} video={video} "
                f"stride={stride} negatives={negatives} "
                f"color_std={min(passes['color']['channel_std']):.2f} "
                f"normal_std={min(passes['normal']['channel_std']):.2f} "
                f"depth_range={passes['depth_range']:.4f} "
                f"velocity_std={passes['velocity_std']:.5f} "
                f"out={grid_out / grid['frames'][0]['path']}")
        return 0
    except (OSError, RuntimeError, ValueError,
            capture.CaptureError, pass_bundle.PassBundleError) as error:
        print(f"AOV_TIMELINE_CHECK: FAIL — {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
