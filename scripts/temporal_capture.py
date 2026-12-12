#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I205 — first temporal-capture slice. The engine writes numbered PNGs
#   plus capture.json (sim/wall time, dt, declared source, actual camera pose).
#   This tool runs a deterministic camera move, validates the timeline and
#   publishes a GIF whose per-frame delays follow the recorded dt. Pillow is a
#   tool/gate dependency only; the engine links no codec library.
"""Run and validate a deterministic temporal capture, then publish a GIF."""

import argparse
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile

from PIL import Image, ImageChops

import audit_common as audit


ROOT = audit.ROOT
DEFAULT_BIN = ROOT / "build/gX_build"
GIF = "animation.gif"
SUMMARY = "capture.summary.json"
MANIFEST = "capture.json"
GXRT_MAGIC = b"GXRTF32\x00"
AOV_PASSES = {
    "linear_color": ("aov_color", 4),
    "normal": ("aov_normal", 4),
    "depth": ("aov_depth", 1),
    "velocity": ("aov_velocity", 4),
}
AOV_ENCODING = {
    "linear_color": "linear HDR",
    "normal": "encoded RGB 0..1",
    "depth": "raw depth",
    "velocity": "UV motion (RG raw)",
}
AOV_V1_NAMES = ["linear_color", "normal", "depth"]
MIN_DELAY_CS = 2
MAX_DELAY_CS = 65535


class CaptureError(RuntimeError):
    pass


def _finite(value):
    return isinstance(value, (int, float)) and math.isfinite(value)


def _vec3(value):
    return (isinstance(value, list) and len(value) == 3
            and all(_finite(item) for item in value))


def frame_delays_cs(frames):
    delays = []
    for frame in frames:
        dt = float(frame["dt"])
        if dt <= 0.0:
            raise CaptureError(f"frame {frame['index']}: non-positive dt {dt}")
        delays.append(max(MIN_DELAY_CS,
                          min(MAX_DELAY_CS, int(round(dt * 100.0)))))
    return delays


def load_manifest(out):
    path = Path(out) / MANIFEST
    if not path.is_file():
        raise CaptureError(
            f"missing {path}; temporal capture requires the development build")
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as error:
        raise CaptureError(f"invalid {path}: {error}") from error


def validate_gxrt(path, width, height, channels):
    path = Path(path)
    try:
        size = path.stat().st_size
        with path.open("rb") as stream:
            header = stream.read(20)
    except OSError as error:
        raise CaptureError(f"unreadable pass dump {path}: {error}") from error
    if len(header) != 20 or header[:8] != GXRT_MAGIC:
        raise CaptureError(f"{path}: invalid GXRT header")
    sample_width, sample_height, sample_channels = struct.unpack(
        "<III", header[8:])
    if (sample_width, sample_height, sample_channels) != (
            width, height, channels):
        raise CaptureError(
            f"{path}: extent/channels "
            f"{sample_width}x{sample_height}x{sample_channels} != "
            f"{width}x{height}x{channels}")
    expected = 20 + width * height * channels * 4
    if size != expected:
        raise CaptureError(f"{path}: {size} bytes, expected {expected}")


def safe_path(out, relative, label):
    if not isinstance(relative, str) or not relative:
        raise CaptureError(f"{label} path is required")
    if Path(relative).is_absolute() or ".." in Path(relative).parts:
        raise CaptureError(f"{label} path escapes the capture root")
    root = Path(out).resolve()
    path = (Path(out) / relative).resolve()
    try:
        path.relative_to(root)
    except ValueError as error:
        raise CaptureError(f"{label} path escapes the capture root") from error
    return path


def validate_pass_bundle(out, manifest):
    out = Path(out)
    passes = manifest.get("passes")
    frames = manifest.get("frames") or []
    if passes is None:
        for index, frame in enumerate(frames):
            if frame.get("passes") is not None:
                raise CaptureError(
                    f"frame {index}: passes without bundle metadata")
        if manifest.get("source") == "postfx" \
                or manifest.get("beauty_source") == "postfx":
            raise CaptureError("postfx beauty requires pass bundle metadata")
        return [], 0
    if not isinstance(passes, dict):
        raise CaptureError("passes must be an object")
    if passes.get("schema_version") != 1:
        raise CaptureError("passes schema_version must be 1")
    if passes.get("source") != "gxrt":
        raise CaptureError("passes source must be gxrt")
    canonical = list(AOV_PASSES)
    names = passes.get("names")
    if names not in (AOV_V1_NAMES, canonical):
        raise CaptureError(
            f"passes names {names} are not a v1 bundle")
    channels = {name: AOV_PASSES[name][1] for name in names}
    if passes.get("channels") != channels:
        raise CaptureError("passes channels do not match the v1 bundle")
    encoding = {name: AOV_ENCODING[name] for name in names}
    if passes.get("encoding") != encoding:
        raise CaptureError("passes encoding does not match the v1 bundle")
    if passes.get("rendering") != {"ssr": 1, "ssr_normals": 1}:
        raise CaptureError("passes rendering does not match the v1 bundle")
    width = manifest.get("width")
    height = manifest.get("height")
    if not isinstance(width, int) or not isinstance(height, int) \
            or width <= 0 or height <= 0:
        raise CaptureError("passes bundle needs a valid extent")
    count = manifest.get("frame_count")
    start = manifest.get("start_frame")
    every = manifest.get("every")
    if count != len(frames):
        raise CaptureError(
            f"passes frame_count {count} != {len(frames)}")
    if not isinstance(start, int) or start < 0:
        raise CaptureError("passes start_frame is invalid")
    if not isinstance(every, int) or every < 1:
        raise CaptureError("passes every is invalid")
    source = manifest.get("source")
    beauty_source = manifest.get("beauty_source")
    if beauty_source not in (None, "postfx"):
        raise CaptureError(f"unsupported beauty source {beauty_source}")
    if (source == "postfx") != (beauty_source == "postfx"):
        raise CaptureError(
            "source and beauty_source must agree for AOV beauty")
    seen_frames = set()
    expected = set()
    for index, frame in enumerate(frames):
        if frame.get("index") != index:
            raise CaptureError(f"frame {index}: index out of order")
        frame_number = frame.get("frame")
        if not isinstance(frame_number, int):
            raise CaptureError(f"frame {index}: frame number is required")
        if frame_number != start + index * every:
            raise CaptureError(
                f"frame {index}: frame {frame_number} != "
                f"{start + index * every}")
        if frame_number in seen_frames:
            raise CaptureError(f"frame {index}: duplicate frame number")
        seen_frames.add(frame_number)
        frame_passes = frame.get("passes")
        if not isinstance(frame_passes, dict) \
                or set(frame_passes) != set(names):
            raise CaptureError(
                f"frame {index}: pass set does not match the bundle")
        for name in names:
            stem, channel_count = AOV_PASSES[name]
            relative = f"passes/{stem}_{frame_number:06d}.gxrt"
            if frame_passes.get(name) != relative:
                raise CaptureError(
                    f"frame {index}: pass {name} path "
                    f"{frame_passes.get(name)!r} != {relative!r}")
            validate_gxrt(safe_path(out, relative, f"pass {name}"),
                          width, height, channel_count)
            expected.add(relative)
        if beauty_source == "postfx":
            postfx = f"passes/postfx_{frame_number:06d}.gxrt"
            validate_gxrt(safe_path(out, postfx, "postfx"), width, height, 4)
            expected.add(postfx)
    actual = {str(path.relative_to(out))
              for path in (out / "passes").glob("*.gxrt")}
    if actual != expected:
        missing = sorted(expected - actual)
        extra = sorted(actual - expected)
        raise CaptureError(
            f"pass inventory mismatch missing={missing[:4]} "
            f"extra={extra[:4]}")
    return names, len(frames) * len(names)


def validate_beauty_png(out, manifest):
    if manifest.get("beauty_source") != "postfx":
        return 0
    import pass_bundle
    for index, frame in enumerate(manifest.get("frames") or []):
        postfx = safe_path(
            out, f"passes/postfx_{frame['frame']:06d}.gxrt", "postfx")
        expected = pass_bundle.gxrt_to_image(postfx, "postfx")
        saved = safe_path(out, frame.get("path"), "beauty")
        try:
            with Image.open(saved) as image:
                if image.size != expected.size:
                    raise CaptureError(
                        f"frame {index}: beauty extent {image.size} != "
                        f"{expected.size}")
                difference = ImageChops.difference(
                    image.convert("RGB"), expected.convert("RGB"))
                if difference.getbbox() is not None:
                    raise CaptureError(
                        f"frame {index}: beauty PNG is not the postfx frame")
        except OSError as error:
            raise CaptureError(
                f"frame {index}: unreadable beauty PNG: {error}") from error
        finally:
            expected.close()
    return len(manifest["frames"])


def attach_passes(out, manifest):
    out = Path(out)
    import pass_bundle
    names = list(AOV_PASSES)
    channels = {name: spec[1] for name, spec in AOV_PASSES.items()}
    staged = Path(tempfile.mkdtemp(prefix=".staged_", dir=out))
    images = []
    for index, frame in enumerate(manifest["frames"]):
        files = {}
        for name, (stem, channel_count) in AOV_PASSES.items():
            relative = f"passes/{stem}_{frame['frame']:06d}.gxrt"
            validate_gxrt(safe_path(out, relative, f"pass {name}"),
                          manifest["width"], manifest["height"], channel_count)
            files[name] = relative
        frame["passes"] = files
        postfx = f"passes/postfx_{frame['frame']:06d}.gxrt"
        validate_gxrt(safe_path(out, postfx, "postfx"),
                      manifest["width"], manifest["height"], 4)
        image = pass_bundle.gxrt_to_image(
            safe_path(out, postfx, "postfx"), "postfx")
        temporary = staged / f"{index:06d}.png"
        image.save(temporary)
        image.close()
        images.append((temporary, safe_path(out, frame.get("path"), "beauty")))
    manifest["beauty_source"] = "postfx"
    manifest["source"] = "postfx"
    manifest["passes"] = {
        "schema_version": 1,
        "source": "gxrt",
        "names": names,
        "channels": channels,
        "encoding": AOV_ENCODING,
        "rendering": {"ssr": 1, "ssr_normals": 1},
    }
    validate_pass_bundle(out, manifest)
    try:
        for temporary, final in images:
            os.replace(temporary, final)
    finally:
        shutil.rmtree(staged, ignore_errors=True)
    temporary = out / (MANIFEST + ".tmp")
    temporary.write_text(json.dumps(manifest, indent=2) + "\n")
    os.replace(temporary, out / MANIFEST)
    return manifest


def validate_capture(out, manifest):
    out = Path(out)
    if manifest.get("schema_version") != 1:
        raise CaptureError("schema_version must be 1")
    if manifest.get("mode") not in ("fixed", "interactive"):
        raise CaptureError(f"invalid mode {manifest.get('mode')}")
    if not isinstance(manifest.get("source"), str) or not manifest["source"]:
        raise CaptureError("source is required")
    if not isinstance(manifest.get("camera"), dict):
        raise CaptureError("camera setup is required")
    width = manifest.get("width")
    height = manifest.get("height")
    if not isinstance(width, int) or not isinstance(height, int) \
            or width <= 0 or height <= 0:
        raise CaptureError("invalid capture extent")
    frames = manifest.get("frames")
    if not isinstance(frames, list) or not frames:
        raise CaptureError("frames must be a non-empty list")
    count = manifest.get("frame_count")
    every = manifest.get("every")
    start = manifest.get("start_frame")
    loop = manifest.get("loop")
    if count != len(frames):
        raise CaptureError(
            f"frame_count {count} does not match {len(frames)} frames")
    if not isinstance(every, int) or every < 1:
        raise CaptureError("every must be a positive integer")
    if not isinstance(start, int) or start < 0:
        raise CaptureError("start_frame must be non-negative")
    if not isinstance(loop, int) or loop < 0:
        raise CaptureError("loop must be non-negative")
    previous_sim = -math.inf
    previous_wall = -math.inf
    previous_frame = None
    paths = set()
    camera_positions = []
    for index, frame in enumerate(frames):
        if frame.get("index") != index:
            raise CaptureError(f"frame {index}: index out of order")
        expected = start + index * every
        if frame.get("frame") != expected:
            raise CaptureError(
                f"frame {index}: frame {frame.get('frame')} != {expected}")
        if previous_frame is not None and frame["frame"] <= previous_frame:
            raise CaptureError(f"frame {index}: non-monotonic frame index")
        previous_frame = frame["frame"]
        if frame.get("width") != width or frame.get("height") != height:
            raise CaptureError(f"frame {index}: extent mismatch")
        sim = frame.get("sim_time")
        wall = frame.get("wall_time")
        dt = frame.get("dt")
        if not _finite(sim) or not _finite(wall) or not _finite(dt):
            raise CaptureError(f"frame {index}: non-finite timing")
        if sim < previous_sim or wall < previous_wall:
            raise CaptureError(f"frame {index}: non-monotonic time")
        if dt <= 0.0:
            raise CaptureError(f"frame {index}: non-positive dt")
        previous_sim = sim
        previous_wall = wall
        relative = frame.get("path")
        if not isinstance(relative, str) or not relative:
            raise CaptureError(f"frame {index}: path is required")
        if relative.startswith("/") or ".." in Path(relative).parts:
            raise CaptureError(f"frame {index}: path escapes the capture root")
        if relative in paths:
            raise CaptureError(f"frame {index}: duplicate path {relative}")
        paths.add(relative)
        path = out / relative
        if not path.is_file():
            raise CaptureError(f"frame {index}: missing {path}")
        try:
            with Image.open(path) as image:
                if image.size != (width, height):
                    raise CaptureError(
                        f"frame {index}: image {image.size} != "
                        f"{(width, height)}")
        except OSError as error:
            raise CaptureError(f"frame {index}: unreadable image: {error}") from error
        camera = frame.get("camera")
        if not isinstance(camera, dict):
            raise CaptureError(f"frame {index}: camera pose is required")
        for key in ("position", "target", "up"):
            if not _vec3(camera.get(key)):
                raise CaptureError(f"frame {index}: invalid camera {key}")
        if not _finite(camera.get("fovy")) or camera["fovy"] <= 0.0:
            raise CaptureError(f"frame {index}: invalid camera fovy")
        if camera.get("projection") not in (0, 1):
            raise CaptureError(f"frame {index}: invalid camera projection")
        camera_positions.append(tuple(camera["position"]))
    pass_names, pass_files = validate_pass_bundle(out, manifest)
    validate_beauty_png(out, manifest)
    moved = sum(1 for index in range(1, len(camera_positions))
                if camera_positions[index] != camera_positions[0])
    return {
        "frame_count": count,
        "camera_moved": moved,
        "delays_cs": frame_delays_cs(frames),
        "paths": [frame["path"] for frame in frames],
        "passes": pass_names,
        "pass_files": pass_files,
    }


def build_gif(out, manifest, validation):
    out = Path(out)
    frames = manifest["frames"]
    images = []
    try:
        for frame in frames:
            images.append(Image.open(out / frame["path"]).convert("RGB"))
        durations = [delay * 10 for delay in validation["delays_cs"]]
        gif_path = out / GIF
        images[0].save(
            gif_path, save_all=True, append_images=images[1:],
            duration=durations, loop=int(manifest["loop"]),
            disposal=2, optimize=False)
    finally:
        for image in images:
            image.close()
    return {
        "path": GIF,
        "frame_count": validation["frame_count"],
        "delays_cs": validation["delays_cs"],
        "loop": int(manifest["loop"]),
    }


def validate_gif(out, manifest, summary):
    path = Path(out) / GIF
    if not path.is_file():
        raise CaptureError(f"missing {path}")
    with Image.open(path) as gif:
        if gif.size != (manifest["width"], manifest["height"]):
            raise CaptureError(
                f"GIF size {gif.size} != {(manifest['width'], manifest['height'])}")
        if getattr(gif, "n_frames", 1) != manifest["frame_count"]:
            raise CaptureError(
                f"GIF frames {gif.n_frames} != {manifest['frame_count']}")
        if int(gif.info.get("loop", -1)) != int(manifest["loop"]):
            raise CaptureError(
                f"GIF loop {gif.info.get('loop')} != {manifest['loop']}")
        durations = []
        for index in range(gif.n_frames):
            gif.seek(index)
            durations.append(int(gif.info.get("duration", 0)))
    expected = [delay * 10 for delay in summary["delays_cs"]]
    if len(durations) != len(expected) \
            or any(abs(actual - want) > 10
                   for actual, want in zip(durations, expected)):
        raise CaptureError(
            f"GIF durations {durations} != expected {expected}")
    return durations


def ffconcat_text(manifest):
    #ai: GX-I205 — a high image2 timebase is required for the concat demuxer
    #    to honor per-frame durations; the default 25 fps quantizes them.
    lines = ["ffconcat version 1.0"]
    for frame in manifest["frames"]:
        lines.append(f"file '{frame['path']}'")
        lines.append("option framerate 1000")
        lines.append(f"duration {float(frame['dt']):.9f}")
    return "\n".join(lines) + "\n"


def probe_video(path):
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise CaptureError("ffprobe not found")
    result = subprocess.run(
        [ffprobe, "-v", "error", "-select_streams", "v:0", "-count_frames",
         "-show_entries",
         "stream=codec_name,nb_read_frames,width,height,duration",
         "-of", "json", str(path)],
        capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise CaptureError(f"ffprobe failed: {result.stderr[-300:]}")
    streams = json.loads(result.stdout or "{}").get("streams", [])
    if not streams:
        raise CaptureError(f"ffprobe found no video stream in {path}")
    return streams[0]


def probe_frames(path):
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise CaptureError("ffprobe not found")
    result = subprocess.run(
        [ffprobe, "-v", "error", "-select_streams", "v:0",
         "-show_entries", "frame=pts_time,duration_time",
         "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise CaptureError(f"ffprobe frames failed: {result.stderr[-300:]}")
    frames = []
    for line in result.stdout.splitlines():
        fields = line.split(",")
        if len(fields) < 2:
            continue
        try:
            frames.append((float(fields[0]), float(fields[1])))
        except ValueError:
            continue
    return frames


def validate_video(path, manifest, stream):
    if int(stream.get("nb_read_frames", 0)) != manifest["frame_count"]:
        raise CaptureError(
            f"video frames {stream.get('nb_read_frames')} != "
            f"{manifest['frame_count']}")
    if int(stream.get("width", 0)) != manifest["width"] \
            or int(stream.get("height", 0)) != manifest["height"]:
        raise CaptureError(
            f"video extent {stream.get('width')}x{stream.get('height')} "
            f"!= {manifest['width']}x{manifest['height']}")
    duration = float(stream.get("duration", 0.0))
    expected = sum(float(frame["dt"]) for frame in manifest["frames"])
    if duration <= 0.0 or abs(duration - expected) > 0.01:
        raise CaptureError(
            f"video duration {duration:.3f} != expected {expected:.3f}")
    frames = probe_frames(path)
    if len(frames) != manifest["frame_count"]:
        raise CaptureError(
            f"video frame timestamps {len(frames)} != "
            f"{manifest['frame_count']}")
    expected_pts = []
    elapsed = 0.0
    for frame in manifest["frames"]:
        expected_pts.append(elapsed)
        elapsed += float(frame["dt"])
    for index, (pts, _duration) in enumerate(frames):
        if abs(pts - expected_pts[index]) > 0.002:
            raise CaptureError(
                f"video frame {index} pts {pts:.6f} != "
                f"expected {expected_pts[index]:.6f}")


def build_video(out, manifest):
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        return {"path": "animation.mp4",
                "skipped": "ffmpeg/ffprobe not found"}
    out = Path(out)
    video = out / "animation.mp4"
    encoders = subprocess.run(
        [ffmpeg, "-hide_banner", "-encoders"], capture_output=True,
        text=True, check=False).stdout
    codec = "libx264" if "libx264" in encoders else "mpeg4"
    dts = [float(frame["dt"]) for frame in manifest["frames"]]
    uniform = max(dts) - min(dts) <= 1e-9
    if uniform:
        #ai: GX-I205 — image2 at the recorded rate preserves exact cadence.
        fps = 1.0 / dts[0]
        rate = str(int(round(fps))) if abs(fps - round(fps)) < 1e-6 \
            else f"{fps:.9f}"
        command = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                   "-framerate", rate, "-start_number", "0",
                   "-i", str(out / "frames/%06d.png"),
                   "-fps_mode", "cfr", "-pix_fmt", "yuv420p",
                   "-c:v", codec]
    else:
        concat = out / "frames.ffconcat"
        concat.write_text(ffconcat_text(manifest))
        command = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                   "-f", "concat", "-safe", "0", "-i", str(concat),
                   "-fps_mode", "vfr", "-pix_fmt", "yuv420p",
                   "-c:v", codec, "-t", f"{sum(dts):.9f}"]
    if codec == "libx264":
        command += ["-crf", "18", "-preset", "medium"]
    else:
        command += ["-q:v", "3"]
    command += ["-movflags", "+faststart", str(video)]
    result = subprocess.run(
        command, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise CaptureError(f"ffmpeg failed: {result.stderr[-400:]}")
    stream = probe_video(video)
    validate_video(video, manifest, stream)
    return {
        "path": "animation.mp4",
        "codec": stream.get("codec_name"),
        "frame_count": int(stream["nb_read_frames"]),
        "duration": float(stream["duration"]),
        "width": int(stream["width"]),
        "height": int(stream["height"]),
    }


def run_capture(args):
    out = Path(args.out).resolve()
    if args.start < 1:
        raise CaptureError("start must be >= 1")
    if args.frames < 1 or args.frames > 600:
        raise CaptureError("frames must be between 1 and 600")
    if args.every < 1 or args.every > 60:
        raise CaptureError("every must be between 1 and 60")
    if args.fps <= 0.0:
        raise CaptureError("fps must be positive")
    if args.width <= 0 or args.height <= 0:
        raise CaptureError("width/height must be positive")
    if args.loop < 0:
        raise CaptureError("loop must be non-negative")
    if out.exists() and (out / MANIFEST).exists() and not args.force:
        raise CaptureError(
            f"{out / MANIFEST} already exists; use --force to replace it")
    if args.force and out.exists():
        shutil.rmtree(out / "frames", ignore_errors=True)
        if (out / "passes").exists():
            shutil.rmtree(out / "passes")
        for name in (MANIFEST, SUMMARY, GIF):
            (out / name).unlink(missing_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    aov = bool(getattr(args, "aov", False))
    environment = {
        "GX_TEMPORAL_CAPTURE": str(out),
        "GX_CAPTURE_FRAMES": str(args.frames),
        "GX_CAPTURE_EVERY": str(args.every),
        "GX_CAPTURE_LOOP": str(args.loop),
        "GX_FIXED_DT": "%.12f" % (1.0 / float(args.fps)),
        "GX_CAM_SPIN": "%.6f" % args.spin,
        "GX_T_TAA": "1" if args.taa else "0",
        "GX_AUDIT_WINDOW": "hidden",
        "GX_NO_SETTINGS_SAVE": "1",
        "GX_SKIP_TESTS": "1",
        "GX_EDITOR_DEFAULT_SCENE": "0",
    }
    if aov:
        pass_dir = out / "passes"
        if pass_dir.exists() and any(pass_dir.iterdir()):
            raise CaptureError(
                f"{pass_dir} already contains pass dumps; use --force")
        pass_dir.mkdir(parents=True, exist_ok=True)
        environment.update({
            "GX_T_AOV_DUMP": "1",
            "GX_T_SSR": "1",
            "GX_SSR_NORMALS": "1",
            "GX_RT_DUMP_DIR": str(out / "passes"),
            "GX_RT_DUMP_FRAME": str(args.start),
            "GX_RT_DUMP_COUNT": str(args.frames),
            "GX_RT_DUMP_EVERY": str(args.every),
            "GX_T_POSTFX_DUMP": "1",
        })
    if args.yaw is not None:
        environment["GX_CAM_YAW"] = "%.6f" % args.yaw
    if args.pitch is not None:
        environment["GX_CAM_PITCH"] = "%.6f" % args.pitch
    if args.dist is not None:
        environment["GX_CAM_DIST"] = "%.6f" % args.dist
    audit.run_scene(
        args.scene, environment, binary=Path(args.binary),
        width=args.width, height=args.height, frames=None,
        screenshot_dir=out, shot_frame=args.start, screenshot_after=True,
        timeout=args.timeout, check=True, clean=True,
        extra_args=("--disableAudio",))
    manifest = load_manifest(out)
    if aov:
        attach_passes(out, manifest)
    validation = validate_capture(out, manifest)
    summary = {
        "schema_version": 1,
        "frame_count": validation["frame_count"],
        "delays_cs": validation["delays_cs"],
        "loop": int(manifest["loop"]),
        "request": {
            "scene": args.scene,
            "taa": bool(args.taa),
            "aov": aov,
            "fps": args.fps,
            "spin": args.spin,
            "frames": args.frames,
            "start": args.start,
            "every": args.every,
            "width": args.width,
            "height": args.height,
            "loop": args.loop,
        },
    }
    if validation["passes"]:
        summary["passes"] = {
            "names": validation["passes"],
            "files": validation["pass_files"],
            "beauty_source": manifest.get("beauty_source"),
            "rendering": manifest.get("passes", {}).get("rendering"),
        }
    if not args.no_gif:
        summary["gif"] = build_gif(out, manifest, validation)
        validate_gif(out, manifest, summary)
    if args.video:
        summary["video"] = build_video(out, manifest)
    (out / SUMMARY).write_text(json.dumps(summary, indent=2) + "\n")
    return out, manifest, validation, summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--frames", type=int, default=12)
    parser.add_argument("--start", type=int, default=8)
    parser.add_argument("--every", type=int, default=1)
    parser.add_argument("--loop", type=int, default=0)
    parser.add_argument("--scene", default="--showcase")
    parser.add_argument("--spin", type=float, default=4.0)
    parser.add_argument("--taa", action="store_true")
    parser.add_argument("--aov", action="store_true")
    parser.add_argument("--yaw", type=float)
    parser.add_argument("--pitch", type=float)
    parser.add_argument("--dist", type=float)
    parser.add_argument("--fps", type=float, default=30.0)
    parser.add_argument("--width", type=int, default=640)
    parser.add_argument("--height", type=int, default=480)
    parser.add_argument("--binary", type=Path, default=DEFAULT_BIN)
    parser.add_argument("--timeout", type=int, default=240)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--no-gif", action="store_true")
    parser.add_argument("--video", action="store_true")
    parser.add_argument("--validate-only", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.validate_only:
            out = args.out.resolve()
            manifest = load_manifest(out)
            validation = validate_capture(out, manifest)
            summary = None
            if (out / SUMMARY).is_file():
                summary = json.loads((out / SUMMARY).read_text())
                if (out / GIF).is_file() and "gif" in summary:
                    validate_gif(out, manifest, summary)
                if "video" in summary:
                    video = summary["video"]
                    if "skipped" not in video:
                        path = out / video["path"]
                        if not path.is_file():
                            raise CaptureError(f"missing {path}")
                        validate_video(path, manifest, probe_video(path))
            print(
                f"TEMPORAL_CAPTURE: PASS validate-only frames="
                f"{validation['frame_count']} moved={validation['camera_moved']}"
                f" passes={len(validation['passes'])} "
                f"gif={bool(summary and 'gif' in summary)} "
                f"video={bool(summary and 'video' in summary)}")
            return 0
        out, manifest, validation, summary = run_capture(args)
        video = summary.get("video", {}) if summary else {}
        print(
            "TEMPORAL_CAPTURE: PASS "
            f"frames={validation['frame_count']} "
            f"moved={validation['camera_moved']} "
            f"passes={len(validation['passes'])} "
            f"gif={bool(summary and 'gif' in summary)} "
            f"video={video.get('frame_count', 'skipped')} "
            f"out={out}")
        return 0
    except (CaptureError, OSError, RuntimeError, ValueError) as error:
        print(f"TEMPORAL_CAPTURE: FAIL — {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
