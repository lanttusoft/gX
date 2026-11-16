#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: deterministic cellular decorative-glass generator. A fixed wrapped Worley
#   lattice drives per-cell palette colour, lead/bevel edge distance, a domed
#   height field and the baked tangent-space normal. The integer hash needs no
#   random seed, model or third-party sample; the output PNGs are AI-generated
#   project data under GPL-3.0-or-later.
"""Generate tileable cellular decorative-glass color/height/normal fixtures."""

import argparse
import math
from pathlib import Path

import numpy as np
from PIL import Image


SIZE = 128
CELLS = 6
SEED = 0x6A09E667
JITTER = 0.62
LEAD_WIDTH = 0.12
DOME_HEIGHT = 0.13
LEAD_DEPTH = 0.30
NORMAL_STRENGTH = 1.8
DEFAULT_OUT = (Path(__file__).resolve().parents[1] / "resources" /
               "texture" / "test")
COLOR = "decorative_glass_color.png"
HEIGHT = "decorative_glass_height.png"
NORMAL = "decorative_glass_normal.png"
PALETTE = (
    (38, 78, 146),
    (30, 124, 124),
    (184, 132, 42),
    (154, 50, 70),
    (46, 124, 68),
    (106, 58, 146),
    (192, 162, 74),
    (70, 104, 126),
)
LEAD_COLOR = np.array((18, 16, 24), dtype=np.float64)


def normal_from_height(height, strength):
    dx = (np.roll(height, -1, axis=1) - np.roll(height, 1, axis=1)) * 0.5
    dy = (np.roll(height, -1, axis=0) - np.roll(height, 1, axis=0)) * 0.5
    nx = -dx * strength
    ny = -dy * strength
    normal = np.stack((nx, ny, np.ones_like(nx)), axis=-1)
    normal /= np.linalg.norm(normal, axis=-1, keepdims=True)
    return normal


def height_pixels(height):
    return np.rint(np.clip(height, 0.0, 1.0) * 255.0).astype(np.uint8)


def normal_pixels(normal):
    rgb = np.rint((np.clip(normal, -1.0, 1.0) * 0.5 + 0.5) * 255.0)
    return np.clip(rgb, 0.0, 255.0).astype(np.uint8)


def _hash2(ix, iy, seed):
    value = (ix * 374761393 + iy * 668265263 + seed * 1442695041) & 0xFFFFFFFF
    value = ((value ^ (value >> 13)) * 1274126177) & 0xFFFFFFFF
    value ^= value >> 16
    return value & 0xFFFFFFFF


def _unit(value):
    return value / 4294967295.0


def cellular_fields(size=SIZE, cells=CELLS, seed=SEED):
    """Return nearest cell id, F1 distance and F2-F1 edge distance."""
    cell_id = np.zeros((size, size), dtype=np.int32)
    edge = np.zeros((size, size), dtype=np.float64)
    radius = np.zeros((size, size), dtype=np.float64)
    for py in range(size):
        y = (py + 0.5) / size
        cy0 = int(math.floor(y * cells))
        for px in range(size):
            x = (px + 0.5) / size
            cx0 = int(math.floor(x * cells))
            first = 1.0e9
            second = 1.0e9
            best_x = 0
            best_y = 0
            for oy in (-1, 0, 1):
                cy = cy0 + oy
                wy = cy % cells
                for ox in (-1, 0, 1):
                    cx = cx0 + ox
                    wx = cx % cells
                    wx_hash = _hash2(wx, wy, seed)
                    wy_hash = _hash2(wx, wy, seed ^ 0x9E3779B9)
                    fx = (cx + 0.5 + (_unit(wx_hash) - 0.5) * JITTER) / cells
                    fy = (cy + 0.5 + (_unit(wy_hash) - 0.5) * JITTER) / cells
                    dx = abs(x - fx)
                    if dx > 0.5:
                        dx = 1.0 - dx
                    dy = abs(y - fy)
                    if dy > 0.5:
                        dy = 1.0 - dy
                    distance = math.sqrt(dx * dx + dy * dy)
                    if distance < first:
                        second = first
                        first = distance
                        best_x = wx
                        best_y = wy
                    elif distance < second:
                        second = distance
            cell_id[py, px] = best_y * cells + best_x
            radius[py, px] = first
            edge[py, px] = second - first
    return cell_id, radius, edge


def height_field(size=SIZE, cells=CELLS, seed=SEED):
    cell_id, radius, edge = cellular_fields(size, cells, seed)
    yy, xx = np.indices((size, size), dtype=np.float64)
    u = (xx + 0.5) / size
    v = (yy + 0.5) / size
    edge_normal = np.clip(edge * cells, 0.0, 1.0)
    lead = np.clip(1.0 - edge_normal / LEAD_WIDTH, 0.0, 1.0)
    dome = np.clip(1.0 - (radius * cells / 0.88) ** 2, 0.0, 1.0)
    ripple = (np.sin(2.0 * np.pi * (u * 12.0 + v * 5.0))
              + np.sin(2.0 * np.pi * (u * 4.0 - v * 13.0))) * 0.006
    height = 0.50 + DOME_HEIGHT * dome - LEAD_DEPTH * lead
    height += ripple * (1.0 - lead)
    return cell_id, np.clip(height, 0.0, 1.0), edge_normal


def color_field(size=SIZE, cells=CELLS, seed=SEED):
    cell_id, height, edge_normal = height_field(size, cells, seed)
    lead = np.clip(1.0 - edge_normal / LEAD_WIDTH, 0.0, 1.0)
    bevel = np.clip(1.0 - np.abs(edge_normal - LEAD_WIDTH * 1.7)
                    / (LEAD_WIDTH * 0.55), 0.0, 1.0)
    palette = np.asarray(PALETTE, dtype=np.float64)
    colors = np.empty((size, size, 3), dtype=np.float64)
    for py in range(size):
        for px in range(size):
            index = int(cell_id[py, px])
            variation = 0.88 + 0.24 * _unit(_hash2(index, index ^ 0x5A, seed))
            base = palette[(index * 5 + index // cells * 3) % len(PALETTE)]
            shade = 0.86 + 0.28 * height[py, px]
            colors[py, px] = base * variation * shade
    colors = colors * (1.0 - lead[..., None]) + LEAD_COLOR * lead[..., None]
    colors += bevel[..., None] * np.array((26.0, 24.0, 20.0))
    data = np.empty((size, size, 4), dtype=np.uint8)
    data[..., :3] = np.clip(np.rint(colors), 0.0, 255.0).astype(np.uint8)
    data[..., 3] = 255
    return data


def save(path=DEFAULT_OUT, size=SIZE, cells=CELLS, seed=SEED):
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    _, height, _ = height_field(size, cells, seed)
    color = color_field(size, cells, seed)
    normal = normal_from_height(height, NORMAL_STRENGTH)
    gray = height_pixels(height)
    height_data = np.empty((size, size, 4), dtype=np.uint8)
    height_data[..., 0] = gray
    height_data[..., 1] = gray
    height_data[..., 2] = gray
    height_data[..., 3] = 255
    normal_data = np.concatenate(
        (normal_pixels(normal),
         np.full((size, size, 1), 255, dtype=np.uint8)), axis=-1)
    Image.fromarray(color, "RGBA").save(path / COLOR)
    Image.fromarray(height_data, "RGBA").save(path / HEIGHT)
    Image.fromarray(normal_data, "RGBA").save(path / NORMAL)
    return path / COLOR, path / HEIGHT, path / NORMAL


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--size", type=int, default=SIZE)
    parser.add_argument("--cells", type=int, default=CELLS)
    parser.add_argument("--seed", type=lambda value: int(value, 0), default=SEED)
    args = parser.parse_args()
    color, height, normal = save(args.out, args.size, args.cells, args.seed)
    print(f"CELLULAR_GLASS: wrote {color.name}, {height.name}, {normal.name} "
          f"({args.size}x{args.size}, {args.cells}x{args.cells} cells)")


if __name__ == "__main__":
    main()
