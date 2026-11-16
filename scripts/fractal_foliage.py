#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: deterministic fractal foliage generator. The Barnsley-fern IFS is driven
#   by a fixed xorshift stream, so the alpha mask is reproducible without a
#   random seed, model or third-party sample. The mask/colour helpers are
#   reusable for future leaf, frond and foliage cutout textures.
"""Generate a deterministic IFS fern cutout texture."""

import argparse
from pathlib import Path

import numpy as np
from PIL import Image


SIZE = 64
DEFAULT_OUT = (Path(__file__).resolve().parents[1] / "resources" /
               "texture" / "test" / "foliage_cutout.png")
DEFAULT_SEED = 0x6A09E667
DEFAULT_POINTS = 180000


class _XorShift32:
    def __init__(self, seed):
        self.state = seed & 0xFFFFFFFF
        if self.state == 0:
            self.state = 0x6A09E667

    def next(self):
        value = self.state
        value ^= (value << 13) & 0xFFFFFFFF
        value ^= value >> 17
        value ^= (value << 5) & 0xFFFFFFFF
        self.state = value & 0xFFFFFFFF
        return self.state

    def unit(self):
        return (self.next() & 0xFFFFFF) / float(0x1000000)


def fern_mask(size=SIZE, points=DEFAULT_POINTS, seed=DEFAULT_SEED):
    """Return a binary fern alpha mask at the requested square size."""
    if size <= 0:
        raise ValueError("size must be positive")
    if points <= 0:
        raise ValueError("points must be positive")
    rng = _XorShift32(seed)
    mask = np.zeros((size, size), dtype=bool)
    x = 0.0
    y = 0.0
    # Barnsley fern bounds, padded slightly so the tips never clip.
    min_x, max_x = -2.25, 2.70
    min_y, max_y = -0.05, 10.05
    for _ in range(points):
        roll = rng.unit()
        if roll < 0.01:
            nx = 0.0
            ny = 0.16 * y
        elif roll < 0.86:
            nx = 0.85 * x + 0.04 * y
            ny = -0.04 * x + 0.85 * y + 1.6
        elif roll < 0.93:
            nx = 0.20 * x - 0.26 * y
            ny = 0.23 * x + 0.22 * y + 1.6
        else:
            nx = -0.15 * x + 0.28 * y
            ny = 0.26 * x + 0.24 * y + 0.44
        x, y = nx, ny
        px = int((x - min_x) / (max_x - min_x) * (size - 1))
        py = int((max_y - y) / (max_y - min_y) * (size - 1))
        if 0 <= px < size and 0 <= py < size:
            mask[py, px] = True
    # One-pixel dilation keeps the fronds readable when the texture is
    # magnified by a shadow receiver without filling the inter-frond holes.
    grown = mask.copy()
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            grown |= np.roll(np.roll(mask, dy, axis=0), dx, axis=1)
    return grown


def foliage_rgba(size=SIZE, points=DEFAULT_POINTS, seed=DEFAULT_SEED):
    """Return a deterministic RGBA fern cutout with fractal alpha holes."""
    mask = fern_mask(size, points, seed)
    yy, xx = np.indices((size, size), dtype=np.float64)
    height = 1.0 - yy / max(size - 1, 1)
    lateral = xx / max(size - 1, 1)
    shade = np.clip(0.55 + 0.30 * height + 0.08 * lateral, 0.0, 1.0)
    # A darker central vein reads as a leaf/frond silhouette.
    vein = np.exp(-((lateral - 0.5) / 0.035) ** 2) * mask
    data = np.empty((size, size, 4), dtype=np.uint8)
    data[..., 0] = np.clip(28.0 + 42.0 * shade - 18.0 * vein, 0, 255).astype(np.uint8)
    data[..., 1] = np.clip(92.0 + 96.0 * shade - 36.0 * vein, 0, 255).astype(np.uint8)
    data[..., 2] = np.clip(34.0 + 38.0 * shade - 18.0 * vein, 0, 255).astype(np.uint8)
    data[..., 3] = np.where(mask, 255, 0).astype(np.uint8)
    alpha = data[..., 3]
    if not ((alpha == 0).any() and (alpha == 255).any()):
        raise RuntimeError("fractal foliage mask has no alpha holes")
    return data


def save(path=DEFAULT_OUT, size=SIZE, points=DEFAULT_POINTS, seed=DEFAULT_SEED):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(foliage_rgba(size, points, seed), "RGBA").save(path)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--size", type=int, default=SIZE)
    parser.add_argument("--points", type=int, default=DEFAULT_POINTS)
    parser.add_argument("--seed", type=lambda value: int(value, 0),
                        default=DEFAULT_SEED)
    args = parser.parse_args()
    path = save(args.out, args.size, args.points, args.seed)
    print(f"FRACTAL_FOLIAGE: wrote {path} ({args.size}x{args.size})")


if __name__ == "__main__":
    main()
