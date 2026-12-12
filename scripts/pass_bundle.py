#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I207 — first pass-grid slice. Compose an M×N grid from per-pass PNGs
#   (2×2 color/normal/depth/text default), with a layout manifest, optional
#   labels and manifest-driven text cell. Single frames and capture sequences
#   share the temporal-capture cadence for GIF/MP4. Python/tooling only.
"""Compose pass bundles into an M×N grid still or sequence."""

import argparse
import json
from pathlib import Path
import struct
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import temporal_capture as capture


SCHEMA_VERSION = 1
GXRT_MAGIC = b"GXRTF32\x00"
ENCODINGS = {
    "color": "sRGB beauty",
    "linear_color": "linear HDR (tonemapped)",
    "normal": "encoded RGB 0..1",
    "depth": "min/max normalized (near=white)",
    "velocity": "UV motion (RG, display x20)",
    "roughness": "0..1",
    "metalness": "0..1",
    "albedo": "sRGB",
    "emission": "sRGB",
}


class PassBundleError(RuntimeError):
    pass


def parse_grid(text):
    try:
        rows, columns = (int(part) for part in text.lower().split("x", 1))
    except (ValueError, TypeError) as error:
        raise PassBundleError(f"grid must be MxN (got {text!r})") from error
    if rows < 1 or columns < 1 or rows * columns > 64:
        raise PassBundleError(f"grid {rows}x{columns} is out of bounds")
    return rows, columns


def parse_cells(text, rows, columns):
    cells = [item.strip() for item in text.split(",")]
    if len(cells) != rows * columns:
        raise PassBundleError(
            f"{len(cells)} cells for a {rows}x{columns} grid")
    for cell in cells:
        if not cell:
            raise PassBundleError("empty cell name")
    return cells


def cell_rect(index, rows, columns, cell_width, cell_height):
    row, column = divmod(index, columns)
    if row >= rows:
        raise PassBundleError(f"cell {index} outside {rows}x{columns}")
    return (column * cell_width, row * cell_height,
            cell_width, cell_height)


def pass_paths(args):
    passes = {}
    for item in args.pass_arg or ():
        if "=" not in item:
            raise PassBundleError(f"--pass needs NAME=PATH (got {item!r})")
        name, path = item.split("=", 1)
        passes[name] = Path(path)
    for name in ("color", "normal", "depth"):
        path = getattr(args, name, None)
        if path is not None:
            passes[name] = Path(path)
    return passes


def pass_dirs(args):
    directories = {}
    for item in args.pass_dir or ():
        if "=" not in item:
            raise PassBundleError(f"--pass-dir needs NAME=DIR (got {item!r})")
        name, path = item.split("=", 1)
        directories[name] = Path(path)
    for name in ("color", "normal", "depth"):
        path = getattr(args, name + "_dir", None)
        if path is not None:
            directories[name] = Path(path)
    return directories


def find_pass_frame(directory, index, fallback=None):
    if directory is not None:
        for candidate in (directory / "frames" / f"{index:06d}.png",
                          directory / f"{index:06d}.png"):
            if candidate.is_file():
                return candidate
    if fallback is not None and Path(fallback).is_file():
        return Path(fallback)
    raise PassBundleError(f"missing pass frame {index} in {directory}")


def read_gxrt(path):
    raw = Path(path).read_bytes()
    if len(raw) < 20 or raw[:8] != GXRT_MAGIC:
        raise PassBundleError(f"{path}: invalid GXRT header")
    width, height, channels = struct.unpack_from("<III", raw, 8)
    if width == 0 or height == 0 or channels == 0:
        raise PassBundleError(f"{path}: invalid GXRT extent")
    need = 20 + width * height * channels * 4
    if len(raw) != need:
        raise PassBundleError(f"{path}: {len(raw)} bytes, expected {need}")
    values = np.frombuffer(raw, dtype="<f4", offset=20)
    pixels = values.reshape(height, width, channels)[::-1]
    if not np.isfinite(pixels).all():
        raise PassBundleError(f"{path}: non-finite GXRT sample")
    return pixels


def gxrt_to_image(path, pass_name):
    pixels = read_gxrt(path)
    channels = pixels.shape[2]
    if pass_name in ("color", "linear_color", "albedo", "emission"):
        if channels < 3:
            raise PassBundleError(f"{path}: color pass needs 3 channels")
        linear = np.clip(pixels[..., :3], 0.0, None)
        mapped = linear / (1.0 + linear)
        mapped = np.power(mapped, 1.0 / 2.2)
        return Image.fromarray(
            (np.clip(mapped, 0.0, 1.0) * 255.0).astype(np.uint8), "RGB")
    if pass_name == "normal":
        if channels < 3:
            raise PassBundleError(f"{path}: normal pass needs 3 channels")
        mapped = np.clip(pixels[..., :3], 0.0, 1.0)
        return Image.fromarray((mapped * 255.0).astype(np.uint8), "RGB")
    if pass_name == "depth":
        depth = pixels[..., 0]
        low = float(depth.min())
        high = float(depth.max())
        if high - low < 1.0e-6:
            gray = np.full(depth.shape, 128, dtype=np.uint8)
        else:
            normalized = (depth - low) / (high - low)
            gray = ((1.0 - normalized) * 255.0).astype(np.uint8)
        return Image.fromarray(gray, "L").convert("RGB")
    if pass_name == "velocity":
        if channels < 2:
            raise PassBundleError(f"{path}: velocity pass needs RG")
        motion = np.clip(pixels[..., :2] * 20.0 + 0.5, 0.0, 1.0)
        rgb = np.zeros((pixels.shape[0], pixels.shape[1], 3),
                       dtype=np.float32)
        rgb[..., 0] = motion[..., 0]
        rgb[..., 1] = motion[..., 1]
        rgb[..., 2] = 0.5
        return Image.fromarray((rgb * 255.0).astype(np.uint8), "RGB")
    if channels >= 3:
        mapped = np.clip(pixels[..., :3], 0.0, 1.0)
        return Image.fromarray((mapped * 255.0).astype(np.uint8), "RGB")
    gray = np.clip(pixels[..., 0], 0.0, 1.0)
    return Image.fromarray((gray * 255.0).astype(np.uint8), "L").convert("RGB")


def load_pass_image(path, pass_name):
    if Path(path).suffix.lower() == ".gxrt":
        return gxrt_to_image(path, pass_name)
    try:
        with Image.open(path) as image:
            return image.convert("RGB")
    except OSError as error:
        raise PassBundleError(f"unreadable pass image {path}: {error}") from error


def load_image(path):
    return load_pass_image(path, "")


def fit_image(image, cell_width, cell_height, fit):
    if fit == "stretch":
        return image.resize((cell_width, cell_height))
    scale = min(cell_width / image.width, cell_height / image.height)
    width = max(1, int(round(image.width * scale)))
    height = max(1, int(round(image.height * scale)))
    resized = image.resize((width, height))
    cell = Image.new("RGB", (cell_width, cell_height), (0, 0, 0))
    cell.paste(resized, ((cell_width - width) // 2,
                         (cell_height - height) // 2))
    return cell


def load_font(size):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def draw_label(image, text, font):
    if not text:
        return
    draw = ImageDraw.Draw(image)
    box = draw.textbbox((0, 0), text, font=font)
    width = box[2] - box[0]
    height = box[3] - box[1]
    draw.rectangle((0, 0, width + 8, height + 6), fill=(0, 0, 0))
    draw.text((4, 2), text, fill=(255, 255, 255), font=font)


def text_lines(frame, rows, columns, cells):
    camera = frame.get("camera") or {}
    lines = [f"frame {frame.get('frame', frame.get('index', 0))}"]
    if frame.get("sim_time") is not None:
        lines.append(f"sim {float(frame['sim_time']):.6f} s")
    if frame.get("wall_time") is not None:
        lines.append(f"wall {float(frame['wall_time']):.6f} s")
    if frame.get("dt") is not None:
        lines.append(f"dt {float(frame['dt']):.6f} s")
    if frame.get("source"):
        lines.append(f"source {frame['source']}")
    position = camera.get("position")
    target = camera.get("target")
    if isinstance(position, list) and len(position) == 3:
        lines.append("cam (%.3f, %.3f, %.3f)" % tuple(position))
    if isinstance(target, list) and len(target) == 3:
        lines.append("tgt (%.3f, %.3f, %.3f)" % tuple(target))
    if camera.get("fovy") is not None:
        lines.append(f"fov {float(camera['fovy']):.1f}")
    if camera.get("source"):
        lines.append(f"camera {camera['source']}")
    lines.append(f"grid {rows}x{columns}")
    for cell in cells:
        if cell in ENCODINGS:
            lines.append(f"{cell}: {ENCODINGS[cell]}")
    return lines


def render_text_cell(width, height, lines, font, font_size):
    cell = Image.new("RGB", (width, height), (0, 0, 0))
    draw = ImageDraw.Draw(cell)
    y = 6
    for line in lines:
        box = draw.textbbox((0, 0), line, font=font)
        if y + (box[3] - box[1]) + 4 > height:
            break
        draw.text((6, y), line, fill=(255, 255, 255), font=font)
        y += (box[3] - box[1]) + 4
    return cell


def compose_frame(passes, cells, rows, columns, cell_width, cell_height,
                  fit, frame, labels, font, font_size):
    grid = Image.new("RGB", (columns * cell_width, rows * cell_height),
                     (0, 0, 0))
    for index, name in enumerate(cells):
        if name == "text":
            cell = render_text_cell(
                cell_width, cell_height,
                text_lines(frame, rows, columns, cells), font, font_size)
            label = "timeline"
        elif name == "blank":
            cell = Image.new("RGB", (cell_width, cell_height), (24, 24, 24))
            label = "blank"
        else:
            if name not in passes:
                raise PassBundleError(f"no source for pass {name}")
            cell = fit_image(load_pass_image(passes[name], name),
                             cell_width, cell_height, fit)
            label = name
        if labels and name != "text":
            draw_label(cell, label, font)
        x, y, _, _ = cell_rect(index, rows, columns, cell_width, cell_height)
        grid.paste(cell, (x, y))
    draw = ImageDraw.Draw(grid)
    for column in range(1, columns):
        x = column * cell_width
        draw.line((x, 0, x, grid.height), fill=(48, 48, 48), width=2)
    for row in range(1, rows):
        y = row * cell_height
        draw.line((0, y, grid.width, y), fill=(48, 48, 48), width=2)
    return grid


def layout_document(rows, columns, cells, cell_width, cell_height, fit,
                    passes, output):
    return {
        "schema_version": SCHEMA_VERSION,
        "rows": rows,
        "columns": columns,
        "cell_width": cell_width,
        "cell_height": cell_height,
        "fit": fit,
        "output": output,
        "width": columns * cell_width,
        "height": rows * cell_height,
        "cells": [
            {
                "row": index // columns,
                "column": index % columns,
                "kind": ("text" if cell == "text"
                         else "blank" if cell == "blank" else "pass"),
                "name": cell,
                "label": ("timeline" if cell == "text"
                          else "blank" if cell == "blank" else cell),
                "encoding": ENCODINGS.get(cell),
                "source": str(passes.get(cell, "")),
            }
            for index, cell in enumerate(cells)
        ],
    }


def _passes_for_frame(frame, pass_dirs_map, color_fallback, root=None):
    passes = {}
    frame_passes = frame.get("passes")
    if isinstance(frame_passes, dict) and root is not None:
        for name, relative in frame_passes.items():
            if not isinstance(relative, str) or not relative:
                raise PassBundleError(f"frame {frame.get('index')}: "
                                      f"empty pass path for {name}")
            if Path(relative).is_absolute() \
                    or ".." in Path(relative).parts:
                raise PassBundleError(f"frame {frame.get('index')}: "
                                      f"pass {name} escapes the root")
            path = Path(root) / relative
            if not path.is_file():
                raise PassBundleError(f"frame {frame.get('index')}: "
                                      f"missing pass {name} at {path}")
            passes[name] = path
    for name, directory in pass_dirs_map.items():
        if name in passes:
            continue
        passes[name] = find_pass_frame(directory, frame["index"],
                                       color_fallback if name == "color"
                                       else None)
    if "color" not in passes and color_fallback is not None:
        passes["color"] = color_fallback
    return passes


def compose(args):
    rows, columns = parse_grid(args.grid)
    cells = parse_cells(args.cells, rows, columns)
    passes = pass_paths(args)
    font = load_font(args.font_size)
    frame = {}
    if args.manifest:
        manifest = json.loads(Path(args.manifest).read_text())
        frames = manifest.get("frames") or []
        frame = frames[0] if frames else {}
    image = compose_frame(
        passes, cells, rows, columns, args.cell_width, args.cell_height,
        args.fit, frame, not args.no_labels, font, args.font_size)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    image.save(args.out)
    layout = layout_document(
        rows, columns, cells, args.cell_width, args.cell_height, args.fit,
        passes, str(args.out))
    args.out.with_suffix(".json").write_text(json.dumps(layout, indent=2) + "\n")
    print(f"PASS_BUNDLE: PASS grid={rows}x{columns} out={args.out}")


def sequence(args):
    rows, columns = parse_grid(args.grid)
    cells = parse_cells(args.cells, rows, columns)
    directories = pass_dirs(args)
    if not args.manifest:
        raise PassBundleError("sequence requires --manifest capture.json")
    manifest = json.loads(Path(args.manifest).read_text())
    frames = manifest.get("frames") or []
    if not frames:
        raise PassBundleError("manifest has no frames")
    manifest_dir = Path(args.manifest).resolve().parent
    capture.validate_pass_bundle(manifest_dir, manifest)
    args.out.mkdir(parents=True, exist_ok=True)
    frame_dir = args.out / "frames"
    frame_dir.mkdir(parents=True, exist_ok=True)
    font = load_font(args.font_size)
    grid_frames = []
    for index, frame in enumerate(frames):
        color_fallback = manifest_dir / frame["path"]
        passes = _passes_for_frame(frame, directories, color_fallback,
                                   manifest_dir)
        image = compose_frame(
            passes, cells, rows, columns, args.cell_width, args.cell_height,
            args.fit, frame, not args.no_labels, font, args.font_size)
        image.save(frame_dir / f"{index:06d}.png")
        grid_frames.append({
            "index": index,
            "frame": frame.get("frame", index),
            "sim_time": float(frame.get("sim_time", 0.0)),
            "wall_time": float(frame.get("wall_time", 0.0)),
            "dt": float(frame.get("dt", 1.0 / 30.0)),
            "path": f"frames/{index:06d}.png",
            "width": image.width,
            "height": image.height,
            "camera": frame.get("camera") or {},
            "passes": frame.get("passes") or {},
        })
    grid_manifest = {
        "schema_version": 1,
        "mode": "fixed",
        "source": "pass-grid",
        "width": columns * args.cell_width,
        "height": rows * args.cell_height,
        "frame_count": len(grid_frames),
        "every": 1,
        "start_frame": 0,
        "loop": 0,
        "camera": {},
        "frames": grid_frames,
    }
    validation = {
        "frame_count": len(grid_frames),
        "delays_cs": capture.frame_delays_cs(grid_frames),
    }
    gif_summary = capture.build_gif(args.out, grid_manifest, validation)
    video = None
    if not args.no_video:
        video = capture.build_video(args.out, grid_manifest)
    layout = layout_document(
        rows, columns, cells, args.cell_width, args.cell_height, args.fit,
        {name: str(path) for name, path in directories.items()},
        str(args.out))
    layout["frame_count"] = len(grid_frames)
    layout["frames"] = grid_frames
    layout["passes"] = manifest.get("passes")
    layout["source_manifest"] = str(args.manifest)
    layout["source_base"] = str(manifest_dir)
    layout["gif"] = gif_summary
    layout["video"] = video
    (args.out / "grid.json").write_text(json.dumps(layout, indent=2) + "\n")
    print(
        f"PASS_BUNDLE: PASS grid={rows}x{columns} frames={len(grid_frames)} "
        f"gif={gif_summary['path']} "
        f"video={video.get('frame_count', 'skipped') if video else 'off'} "
        f"out={args.out}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("compose", "sequence"):
        command = sub.add_parser(name)
        command.add_argument("--grid", required=True)
        command.add_argument("--cells", required=True)
        command.add_argument("--out", type=Path, required=True)
        command.add_argument("--cell-width", type=int, default=640)
        command.add_argument("--cell-height", type=int, default=480)
        command.add_argument("--fit", choices=("contain", "stretch"),
                             default="contain")
        command.add_argument("--manifest", type=Path)
        command.add_argument("--font-size", type=int, default=18)
        command.add_argument("--no-labels", action="store_true")
        command.add_argument("--no-video", action="store_true")
        if name == "compose":
            command.add_argument("--pass", dest="pass_arg", action="append")
            command.add_argument("--color", type=Path)
            command.add_argument("--normal", type=Path)
            command.add_argument("--depth", type=Path)
        else:
            command.add_argument("--pass-dir", dest="pass_dir",
                                 action="append")
            command.add_argument("--color-dir", type=Path)
            command.add_argument("--normal-dir", type=Path)
            command.add_argument("--depth-dir", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "compose":
            compose(args)
        else:
            sequence(args)
        return 0
    except (OSError, ValueError, json.JSONDecodeError,
            PassBundleError, capture.CaptureError) as error:
        print(f"PASS_BUNDLE: FAIL — {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
