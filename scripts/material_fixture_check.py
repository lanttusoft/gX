#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: deterministic material-fixture gate. The maps are pure generated data, so
#   the contract is structural: exact manifest, 64x64 RGBA, grayscale height,
#   canonical flat normal, unit-length normals, wrapped normal seams,
#   bounded water/glass amplitudes and byte-identical regeneration.
"""Validate the generated height/normal fixtures and their determinism."""

import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

import cellular_glass
import gen_material_fixtures as fixtures


FIXTURE_DIR = fixtures.DEFAULT_OUT
SIZE = fixtures.SIZE
README = "README.md"
EXPECTED = {
    f"{name}_{kind}.png"
    for name, _, _ in fixtures.FIXTURES
    for kind in ("height", "normal")
} | {
    fixtures.CUTOUT,
    cellular_glass.COLOR,
    cellular_glass.HEIGHT,
    cellular_glass.NORMAL,
}
TILEABLE = {name for name, _, _ in fixtures.FIXTURES if name != "ramp"}
TILEABLE.add("decorative_glass")
FAMILY_BOUNDS = {
    # low, high, max height span, max lateral normal component
    "water": (0.25, 0.75, 0.40, 0.12),
    "glass": (0.40, 0.60, 0.15, 0.03),
}


def load_rgba(path, size=SIZE):
    if not path.is_file():
        raise RuntimeError(f"missing fixture: {path.name}")
    with Image.open(path) as image:
        if image.format != "PNG":
            raise RuntimeError(f"{path.name}: expected PNG, got {image.format}")
        if image.mode != "RGBA":
            raise RuntimeError(f"{path.name}: expected RGBA, got {image.mode}")
        data = np.asarray(image, dtype=np.uint8).copy()
    if data.shape != (size, size, 4):
        raise RuntimeError(f"{path.name}: expected {size}x{size} RGBA, "
                           f"got {data.shape}")
    return data


def check_gray_alpha(data, label):
    if not (np.array_equal(data[..., 0], data[..., 1])
            and np.array_equal(data[..., 0], data[..., 2])):
        raise RuntimeError(f"{label}: height map is not grayscale")
    if not np.all(data[..., 3] == 255):
        raise RuntimeError(f"{label}: height map alpha is not opaque")


def check_normal_pair(name, gray, normal, strength):
    decoded = normal[..., :3].astype(np.float64) / 127.5 - 1.0
    length = np.linalg.norm(decoded, axis=-1)
    error = float(np.abs(length - 1.0).max())
    if error > 0.01:
        raise RuntimeError(f"{name}: normal unit-length error {error:.4f}")
    if float(decoded[..., 2].min()) <= 0.5:
        raise RuntimeError(f"{name}: normal leaves the +Z hemisphere")

    height = gray.astype(np.float64) / 255.0
    expected = fixtures.normal_pixels(
        fixtures.normal_from_height(height, strength))
    delta = np.abs(normal[..., :3].astype(np.int16)
                   - expected.astype(np.int16))
    if int(delta.max()) > 1:
        raise RuntimeError(f"{name}: stored normal does not match a wrapped "
                           f"central-difference bake (max delta "
                           f"{int(delta.max())})")


def check_family_bounds(name, gray, normal):
    for family, (low, high, span, lateral) in FAMILY_BOUNDS.items():
        if not name.startswith(family):
            continue
        values = gray.astype(np.float64) / 255.0
        actual_low = float(values.min())
        actual_high = float(values.max())
        if actual_low < low or actual_high > high:
            raise RuntimeError(
                f"{name}: height range {actual_low:.3f}..{actual_high:.3f} "
                f"outside {low:.2f}..{high:.2f}")
        if actual_high - actual_low > span:
            raise RuntimeError(
                f"{name}: height span {actual_high - actual_low:.3f} "
                f"exceeds {span:.2f}")
        if abs(float(values.mean()) - 0.5) > 0.05:
            raise RuntimeError(f"{name}: height is not centered near 0.5")
        decoded = normal[..., :2].astype(np.float64) / 127.5 - 1.0
        actual_lateral = float(np.abs(decoded).max())
        if actual_lateral > lateral:
            raise RuntimeError(
                f"{name}: normal lateral amplitude {actual_lateral:.3f} "
                f"exceeds {lateral:.2f}")


def check_pair(directory, name, strength, size=SIZE):
    height_path = directory / f"{name}_height.png"
    normal_path = directory / f"{name}_normal.png"
    height_data = load_rgba(height_path, size)
    normal_data = load_rgba(normal_path, size)
    check_gray_alpha(height_data, height_path.name)
    if not np.all(normal_data[..., 3] == 255):
        raise RuntimeError(f"{normal_path.name}: normal map alpha is not opaque")

    gray = height_data[..., 0]
    if name != "flat" and float(gray.astype(np.float64).std()) < 0.25:
        raise RuntimeError(f"{height_path.name}: height histogram is flat")
    if name == "flat":
        if not np.all(gray == 128):
            raise RuntimeError("flat_height.png: expected constant 128")
        if not np.all(normal_data == (128, 128, 255, 255)):
            raise RuntimeError("flat_normal.png: expected canonical "
                               "128,128,255 RGBA")
    if name == "ramp":
        if not np.array_equal(gray, np.tile(gray[0], (SIZE, 1))):
            raise RuntimeError("ramp_height.png: rows are not constant")
        if int(gray[0, 0]) != 0 or int(gray[0, -1]) != 255:
            raise RuntimeError("ramp_height.png: expected 0..255 across x")
        if not np.all(np.diff(gray[0].astype(np.int16)) > 0):
            raise RuntimeError("ramp_height.png: x is not increasing")
        decoded = normal_data[..., :3].astype(np.float64) / 127.5 - 1.0
        if float(np.median(decoded[1:-1, 1:-1, 0])) >= 0.0:
            raise RuntimeError("ramp_normal.png: orientation is not +X")

    if name in TILEABLE:
        dx = np.abs(gray[:, 0].astype(np.int16)
                    - gray[:, -1].astype(np.int16))
        dy = np.abs(gray[0, :].astype(np.int16)
                    - gray[-1, :].astype(np.int16))
        seam = max(int(dx.max()), int(dy.max()))
        interior = max(
            int(np.abs(np.diff(gray.astype(np.int16), axis=1)).max()),
            int(np.abs(np.diff(gray.astype(np.int16), axis=0)).max()))
        if seam > interior + 1:
            raise RuntimeError(
                f"{name}_height.png: wrapped seam {seam} exceeds interior "
                f"step {interior}")

    check_normal_pair(name, gray, normal_data, strength)
    check_family_bounds(name, gray, normal_data)


def check_foliage_cutout(directory):
    #ai: fractal fern cutout — binary alpha with real gaps, foliage colour and
    #   enough silhouette transitions to exercise an alpha-tested shadow.
    data = load_rgba(Path(directory) / fixtures.CUTOUT)
    alpha = data[..., 3]
    transparent = float((alpha == 0).mean())
    opaque = float((alpha == 255).mean())
    if transparent < 0.05 or opaque < 0.05:
        raise RuntimeError(f"{fixtures.CUTOUT}: alpha has no useful holes")
    if not np.array_equal(np.unique(alpha), np.array([0, 255])):
        raise RuntimeError(f"{fixtures.CUTOUT}: alpha is not binary")
    transitions = int(
        (np.abs(np.diff(alpha.astype(np.int16), axis=1)) > 0).sum()
        + (np.abs(np.diff(alpha.astype(np.int16), axis=0)) > 0).sum())
    if transitions < 40:
        raise RuntimeError(
            f"{fixtures.CUTOUT}: silhouette is too simple ({transitions})")
    rgb = data[..., :3].astype(np.float64)
    mean = rgb.reshape(-1, 3).mean(axis=0)
    if mean[1] <= mean[0] + 30.0 or mean[1] <= mean[2] + 30.0:
        raise RuntimeError(f"{fixtures.CUTOUT}: colour is not foliage green")


def check_decorative_glass_color(directory):
    #ai: decorative stained-glass cells — palette coverage, dark lead lines and
    #   enough colour variation to be visible through a refractive surface.
    data = load_rgba(Path(directory) / cellular_glass.COLOR,
                     cellular_glass.SIZE)
    if not np.all(data[..., 3] == 255):
        raise RuntimeError(f"{cellular_glass.COLOR}: alpha is not opaque")
    rgb = data[..., :3].astype(np.float64)
    unique = len(np.unique(data[..., :3].reshape(-1, 3), axis=0))
    if unique < 256:
        raise RuntimeError(
            f"{cellular_glass.COLOR}: only {unique} unique colours")
    dark = float((rgb.mean(axis=2) < 80.0).mean())
    if not 0.02 <= dark <= 0.45:
        raise RuntimeError(
            f"{cellular_glass.COLOR}: dark lead fraction {dark:.3f} "
            "outside 0.02..0.45")
    flat = rgb.reshape(-1, 3)
    covered = 0
    for color in cellular_glass.PALETTE:
        distance = np.linalg.norm(flat - np.asarray(color, dtype=np.float64),
                                  axis=1)
        if int((distance < 30.0).sum()) >= 32:
            covered += 1
    if covered < 6:
        raise RuntimeError(
            f"{cellular_glass.COLOR}: only {covered} palette colours covered")
    if float(rgb.std()) < 20.0:
        raise RuntimeError(f"{cellular_glass.COLOR}: colour variation is flat")


def validate(directory):
    directory = Path(directory)
    if not directory.is_dir():
        raise RuntimeError(f"fixture directory missing: {directory}")
    actual = {path.name for path in directory.iterdir() if path.is_file()}
    missing = sorted(EXPECTED - actual)
    extra = sorted(actual - EXPECTED - {README})
    if missing:
        raise RuntimeError(f"missing fixtures: {', '.join(missing)}")
    if extra:
        raise RuntimeError(f"unexpected fixtures: {', '.join(extra)}")
    for name, _, strength in fixtures.FIXTURES:
        check_pair(directory, name, strength)
    check_foliage_cutout(directory)
    check_pair(directory, "decorative_glass",
               cellular_glass.NORMAL_STRENGTH, cellular_glass.SIZE)
    check_decorative_glass_color(directory)
    return len(EXPECTED)


def check_regeneration(directory):
    directory = Path(directory)
    with tempfile.TemporaryDirectory(
            prefix="gx-material-fixtures-", dir="/tmp/opencode") as temporary:
        fresh = Path(temporary)
        fixtures.generate(fresh)
        stale = []
        for name in sorted(EXPECTED):
            shipped = directory / name
            generated = fresh / name
            if (not shipped.is_file()
                    or shipped.read_bytes() != generated.read_bytes()):
                stale.append(name)
        if stale:
            raise RuntimeError(
                "fixtures differ from a fresh generator run: "
                + ", ".join(stale)
                + "; run python3 scripts/gen_material_fixtures.py")


def main():
    try:
        validate(FIXTURE_DIR)
        check_regeneration(FIXTURE_DIR)
    except (OSError, RuntimeError) as error:
        print(f"MATERIAL_FIXTURES: FAIL — {error}", file=sys.stderr)
        return 1
    print(f"MATERIAL_FIXTURES: PASS — {len(fixtures.FIXTURES) * 2} maps "
          f"({len(fixtures.FIXTURES)} height + {len(fixtures.FIXTURES)} normal) "
          f"+ {fixtures.CUTOUT} + 3 decorative-glass maps; "
          "flat/ramp/histogram/normal-unit/wrapped-seam/water-glass-bounds/"
          "fractal-cutout/cellular-palette/byte-deterministic")
    return 0


if __name__ == "__main__":
    sys.exit(main())
