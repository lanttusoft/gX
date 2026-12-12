#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I207 — display-free pass-grid smoke test. Composes a 2×2 and a 1×4
#   synthetic bundle, checks the output extents and layout manifest, and
#   exercises the text cell.
"""Run a synthetic M×N pass-grid composition."""

import json
import tempfile
from pathlib import Path
import sys

from PIL import Image

import pass_bundle


OUT = Path("/tmp/opencode/pass_bundle_check")


def write_pass(root, name, color):
    path = root / (name + ".png")
    Image.new("RGB", (16, 16), color).save(path)
    return path


def run(root, tag, grid, cells, out, width, height):
    color = write_pass(root, tag + "_color", (255, 0, 0))
    normal = write_pass(root, tag + "_normal", (0, 255, 0))
    depth = write_pass(root, tag + "_depth", (0, 0, 255))
    result = pass_bundle.main([
        "compose", "--grid", grid, "--cells", cells,
        "--color", str(color), "--normal", str(normal),
        "--depth", str(depth), "--out", str(out),
        "--cell-width", str(width), "--cell-height", str(height),
        "--no-labels"])
    if result != 0:
        raise RuntimeError(f"{tag}: compose failed")
    with Image.open(out) as image:
        if image.size != (width * int(grid.split("x")[1]),
                          height * int(grid.split("x")[0])):
            raise RuntimeError(f"{tag}: output size {image.size}")
    layout = json.loads(out.with_suffix(".json").read_text())
    if layout["rows"] * layout["columns"] != len(cells.split(",")):
        raise RuntimeError(f"{tag}: layout cell count")
    return layout


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="run_", dir=OUT) as temporary:
        root = Path(temporary)
        quad = run(root, "quad", "2x2", "color,normal,depth,text",
                   root / "quad.png", 32, 32)
        row = run(root, "row", "1x4", "color,normal,depth,text",
                  root / "row.png", 16, 16)
        if quad["cells"][3]["kind"] != "text" \
                or row["cells"][0]["name"] != "color":
            raise RuntimeError("layout kind/name mismatch")
        print(
            "PASS_BUNDLE_CHECK: PASS grids=2x2,1x4 "
            f"quad={quad['width']}x{quad['height']} "
            f"row={row['width']}x{row['height']}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError,
            pass_bundle.PassBundleError) as error:
        print(f"PASS_BUNDLE_CHECK: FAIL — {error}", file=sys.stderr)
        sys.exit(1)
