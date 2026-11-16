#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: deterministic material-fixture generator. Every map is a pure function of
#   pixel coordinates and fixed periods; no random seed, model or third-party
#   sample is involved. The fern cutout uses a fixed xorshift IFS stream and the
#   decorative glass uses a fixed wrapped Worley lattice. The author directed
#   the fixture set; the output PNGs are AI-generated project data under
#   GPL-3.0-or-later.
"""Generate tileable height/normal test fixtures for the gX material gates."""

import argparse
from pathlib import Path

import numpy as np
from PIL import Image

import cellular_glass
import fractal_foliage


SIZE = 64
DEFAULT_OUT = Path(__file__).resolve().parents[1] / "resources" / "texture" / "test"
CUTOUT = "foliage_cutout.png"


def _fract(value):
    return value - np.floor(value)


def _hash(ix, iy, seed):
    return _fract(np.sin(ix * 127.1 + iy * 311.7 + seed * 74.7) * 43758.5453)


def periodic_noise(period_x, period_y, seed):
    """Smooth value noise whose lattice wraps at the given period."""
    x = np.arange(SIZE, dtype=np.float64) * period_x / SIZE
    y = np.arange(SIZE, dtype=np.float64) * period_y / SIZE
    gx, gy = np.meshgrid(x, y)
    x0 = np.floor(gx).astype(np.int64)
    y0 = np.floor(gy).astype(np.int64)
    fx = gx - x0
    fy = gy - y0
    sx = fx * fx * (3.0 - 2.0 * fx)
    sy = fy * fy * (3.0 - 2.0 * fy)
    px = period_x
    py = period_y
    n00 = _hash(x0 % px, y0 % py, seed)
    n10 = _hash((x0 + 1) % px, y0 % py, seed)
    n01 = _hash(x0 % px, (y0 + 1) % py, seed)
    n11 = _hash((x0 + 1) % px, (y0 + 1) % py, seed)
    return (n00 + (n10 - n00) * sx) + ((n01 + (n11 - n01) * sx)
                                      - (n00 + (n10 - n00) * sx)) * sy


def height_flat():
    return np.full((SIZE, SIZE), 0.5)


def height_ramp():
    x = np.arange(SIZE, dtype=np.float64) / (SIZE - 1)
    return np.tile(x, (SIZE, 1))


def height_checker():
    x = np.arange(SIZE)[None, :] // 8
    y = np.arange(SIZE)[:, None] // 8
    return np.where((x + y) % 2, 0.84, 0.16)


def height_brick():
    y = np.arange(SIZE)[:, None]
    x = np.arange(SIZE)[None, :]
    row = y // 8
    shifted = (x + (row % 2) * 8) % 16
    mortar = (y % 8 < 2) | (shifted < 2)
    return np.where(mortar, 0.18, 0.82)


def height_steps():
    tread = np.arange(SIZE)[None, :] // 8
    level = np.minimum(tread, 7 - tread)
    return np.tile(0.2 + 0.15 * level, (SIZE, 1))


def height_brushed():
    return 0.5 + (periodic_noise(2, 24, 11) - 0.5) * 0.72


def height_water_ripple():
    x = np.arange(SIZE)[None, :] / SIZE
    y = np.arange(SIZE)[:, None] / SIZE
    return (0.5 + 0.12 * np.sin(2.0 * np.pi * (3.0 * x + 2.0 * y))
            + 0.06 * np.sin(2.0 * np.pi * (5.0 * x - 3.0 * y)))


def height_water_wave():
    x = np.arange(SIZE)[None, :] / SIZE
    y = np.arange(SIZE)[:, None] / SIZE
    return (0.5 + 0.10 * np.sin(2.0 * np.pi * (2.0 * x + y))
            + 0.05 * np.sin(2.0 * np.pi * (-x + 4.0 * y)))


def height_glass_smudge():
    x = np.arange(SIZE)[None, :] / SIZE
    y = np.arange(SIZE)[:, None] / SIZE
    return (0.5 + 0.030 * np.sin(2.0 * np.pi * (2.0 * x + y))
            + 0.020 * np.sin(2.0 * np.pi * (-3.0 * x + 2.0 * y))
            + 0.010 * np.sin(2.0 * np.pi * (5.0 * x + 4.0 * y)))


def height_glass_imperfection():
    x = np.arange(SIZE)[None, :] / SIZE
    y = np.arange(SIZE)[:, None] / SIZE
    height = np.full((SIZE, SIZE), 0.5)
    for cx, cy, amp, radius in ((0.18, 0.22, 0.018, 0.09),
                                (0.64, 0.51, 0.014, 0.07),
                                (0.82, 0.24, 0.012, 0.06)):
        dx = np.minimum(np.abs(x - cx), 1.0 - np.abs(x - cx))
        dy = np.minimum(np.abs(y - cy), 1.0 - np.abs(y - cy))
        height += amp * np.exp(-(dx * dx + dy * dy) / (radius * radius))
    return height


def normal_from_height(height, strength):
    dx = (np.roll(height, -1, axis=1) - np.roll(height, 1, axis=1)) * 0.5
    dy = (np.roll(height, -1, axis=0) - np.roll(height, 1, axis=0)) * 0.5
    nx = -dx * strength
    ny = -dy * strength
    n = np.stack((nx, ny, np.ones_like(nx)), axis=-1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    return n


def height_pixels(height):
    return np.rint(np.clip(height, 0.0, 1.0) * 255.0).astype(np.uint8)


def normal_pixels(normal):
    rgb = np.rint((np.clip(normal, -1.0, 1.0) * 0.5 + 0.5) * 255.0)
    return np.clip(rgb, 0.0, 255.0).astype(np.uint8)


def save_rgba(path, gray):
    data = np.empty((SIZE, SIZE, 4), dtype=np.uint8)
    data[..., 0] = gray
    data[..., 1] = gray
    data[..., 2] = gray
    data[..., 3] = 255
    Image.fromarray(data, "RGBA").save(path)


def save_normal(path, normal):
    alpha = np.full((SIZE, SIZE, 1), 255, dtype=np.uint8)
    data = np.concatenate((normal_pixels(normal), alpha), axis=-1)
    Image.fromarray(data, "RGBA").save(path)


FIXTURES = (
    ("flat", height_flat, 0.0),
    ("ramp", height_ramp, 2.0),
    ("checker", height_checker, 1.2),
    ("brick", height_brick, 1.5),
    ("steps", height_steps, 1.0),
    ("brushed", height_brushed, 0.9),
    ("water_ripple", height_water_ripple, 0.9),
    ("water_wave", height_water_wave, 0.9),
    ("glass_smudge", height_glass_smudge, 0.35),
    ("glass_imperfection", height_glass_imperfection, 0.35),
)


def generate(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    for name, height_fn, strength in FIXTURES:
        height = np.clip(height_fn(), 0.0, 1.0)
        gray = height_pixels(height)
        save_rgba(out / f"{name}_height.png", gray)
        save_normal(out / f"{name}_normal.png",
                    normal_from_height(height, strength))
    fractal_foliage.save(out / CUTOUT, SIZE)
    cellular_glass.save(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    generate(args.out)
    print(f"MATERIAL_FIXTURES: wrote {len(FIXTURES) * 2} maps + "
          f"{CUTOUT} + decorative glass to {args.out}")


if __name__ == "__main__":
    main()
