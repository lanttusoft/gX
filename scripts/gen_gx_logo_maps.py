#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: derive a raised gX-logo height mask and tangent-space normal map from the
#   project-owned transparent logo. Deterministic resize + central-difference
#   normal bake; no third-party font or image sample.

from pathlib import Path
import os

import numpy as np
from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "resources/texture/gx_title.png"
OUTPUT = Path(os.environ.get("GX_LOGO_MAP_OUT", ROOT / "resources/texture"))
HEIGHT = OUTPUT / "gx_logo_height.png"
NORMAL = OUTPUT / "gx_logo_normal.png"
SIZE = 512
STRENGTH = 3.0


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    source = Image.open(SOURCE).convert("RGBA")
    alpha = source.getchannel("A").resize((SIZE, SIZE), Image.Resampling.LANCZOS)
    height = np.asarray(alpha, dtype=np.float32) / 255.0
    #ai: a slight plateau keeps the logo body raised while the bevel lives at
    #    its silhouette; this avoids a completely flat normal field.
    height = np.clip(height * 1.15 - 0.15, 0.0, 1.0)
    gy, gx = np.gradient(height)
    nx = -gx * STRENGTH
    ny = -gy * STRENGTH
    nz = np.ones_like(height)
    length = np.sqrt(nx * nx + ny * ny + nz * nz)
    nx /= length
    ny /= length
    nz /= length
    normal = np.stack((
        (nx * 0.5 + 0.5) * 255.0,
        (ny * 0.5 + 0.5) * 255.0,
        (nz * 0.5 + 0.5) * 255.0,
    ), axis=2)
    Image.fromarray(np.asarray(alpha, dtype=np.uint8), "L").save(HEIGHT)
    Image.fromarray(np.clip(normal, 0, 255).astype(np.uint8), "RGB").save(NORMAL)
    print(f"GX_LOGO_MAPS: height={HEIGHT.name} normal={NORMAL.name} "
          f"size={SIZE} height=[{height.min():.3f},{height.max():.3f}]")


if __name__ == "__main__":
    main()
