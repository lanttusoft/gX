#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: deterministic single-panel stained-glass mesh. A full-0..1 UV quad lets
#   the cellular color/normal fixtures reach the whole pane; no random seed,
#   model or third-party sample is involved.
"""Generate the full-UV stained-glass panel test mesh."""

import argparse
import json
from pathlib import Path
import struct


DEFAULT_OUT = (Path(__file__).resolve().parents[1] / "resources" / "model" /
               "probe" / "stained_glass_panel.glb")
WIDTH = 1.6
HEIGHT = 2.4
GENERATOR = "gX stained-glass panel"


def _pack_floats(values):
    return struct.pack("<%df" % len(values), *values)


def _pack_indices(values):
    return struct.pack("<%dH" % len(values), *values)


def build():
    half = WIDTH * 0.5
    positions = [
        -half, 0.0, 0.0,
        half, 0.0, 0.0,
        half, HEIGHT, 0.0,
        -half, HEIGHT, 0.0,
    ]
    normals = [0.0, 0.0, 1.0] * 4
    tangents = [1.0, 0.0, 0.0, 1.0] * 4
    texcoords = [0.0, 0.0, 1.0, 0.0, 1.0, 1.0, 0.0, 1.0]
    indices = [0, 1, 2, 0, 2, 3]
    chunks = (
        (_pack_floats(positions), 34962),
        (_pack_floats(normals), 34962),
        (_pack_floats(texcoords), 34962),
        (_pack_floats(tangents), 34962),
        (_pack_indices(indices), 34963),
    )
    binary = bytearray()
    buffer_views = []
    accessors = []
    for payload, target in chunks:
        offset = len(binary)
        binary.extend(payload)
        while len(binary) % 4:
            binary.append(0)
        buffer_views.append({
            "buffer": 0,
            "byteLength": len(payload),
            "byteOffset": offset,
            "target": target,
        })
    accessors.append({
        "bufferView": 0,
        "componentType": 5126,
        "count": 4,
        "max": [half, HEIGHT, 0.0],
        "min": [-half, 0.0, 0.0],
        "type": "VEC3",
    })
    accessors.append({
        "bufferView": 1,
        "componentType": 5126,
        "count": 4,
        "type": "VEC3",
    })
    accessors.append({
        "bufferView": 2,
        "componentType": 5126,
        "count": 4,
        "type": "VEC2",
    })
    accessors.append({
        "bufferView": 3,
        "componentType": 5126,
        "count": 4,
        "type": "VEC4",
    })
    accessors.append({
        "bufferView": 4,
        "componentType": 5123,
        "count": 6,
        "type": "SCALAR",
    })
    document = {
        "asset": {"generator": GENERATOR, "version": "2.0"},
        "scene": 0,
        "scenes": [{"name": "StainedGlassPanel", "nodes": [0]}],
        "nodes": [{"mesh": 0, "name": "StainedGlassPanel"}],
        "materials": [{
            "doubleSided": True,
            "name": "StainedGlass",
            "pbrMetallicRoughness": {
                "baseColorFactor": [1.0, 1.0, 1.0, 1.0],
                "metallicFactor": 0.0,
                "roughnessFactor": 0.12,
            },
        }],
        "meshes": [{
            "name": "StainedGlassPanel",
            "primitives": [{
                "attributes": {
                    "POSITION": 0,
                    "NORMAL": 1,
                    "TEXCOORD_0": 2,
                    "TANGENT": 3,
                },
                "indices": 4,
                "material": 0,
            }],
        }],
        "accessors": accessors,
        "bufferViews": buffer_views,
        "buffers": [{"byteLength": len(binary)}],
    }
    return document, bytes(binary)


def encode(document, binary):
    json_chunk = json.dumps(document, separators=(",", ":")).encode("utf-8")
    while len(json_chunk) % 4:
        json_chunk += b" "
    while len(binary) % 4:
        binary += b"\x00"
    total = 12 + 8 + len(json_chunk) + 8 + len(binary)
    out = bytearray(struct.pack("<III", 0x46546C67, 2, total))
    out.extend(struct.pack("<II", len(json_chunk), 0x4E4F534A))
    out.extend(json_chunk)
    out.extend(struct.pack("<II", len(binary), 0x004E4942))
    out.extend(binary)
    return bytes(out)


def save(path=DEFAULT_OUT):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(encode(*build()))
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    path = save(args.out)
    print(f"STAINED_GLASS_PANEL: wrote {path} "
          f"({WIDTH}x{HEIGHT}, full 0..1 UV)")


if __name__ == "__main__":
    main()
