#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: deterministic 3D foliage test fixture. Three crossed quads share a
#   vertical pivot and map the full 0..1 albedo UV range, so a fractal cutout
#   mask reaches every card (the primitive cube's atlas UVs only sample
#   sub-rects). No random seed, model or third-party sample is involved.
"""Generate the procedural crossed-card foliage mesh used by cutout tests."""

import argparse
import json
from pathlib import Path
import struct


DEFAULT_OUT = (Path(__file__).resolve().parents[1] / "resources" / "model" /
               "probe" / "foliage_cards.glb")
CARD_COUNT = 3
CARD_WIDTH = 1.6
CARD_HEIGHT = 2.4
# cos/sin of 0, 60 and 120 degrees; constants keep regeneration byte-stable.
ANGLES = (
    (1.0, 0.0),
    (-0.5, 0.8660254037844386),
    (-0.5, -0.8660254037844386),
)
GENERATOR = "gX procedural foliage cards"


def _vertices():
    positions = []
    normals = []
    tangents = []
    texcoords = []
    indices = []
    half = CARD_WIDTH * 0.5
    corners = (
        (-half, 0.0, 0.0),
        (half, 0.0, 0.0),
        (half, CARD_HEIGHT, 0.0),
        (-half, CARD_HEIGHT, 0.0),
    )
    uvs = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))
    for card, (cosine, sine) in enumerate(ANGLES):
        base = card * 4
        for (x, y, z), (u, v) in zip(corners, uvs):
            positions.extend((cosine * x + sine * z, y, -sine * x + cosine * z))
            normals.extend((sine, 0.0, cosine))
            tangents.extend((cosine, 0.0, -sine, 1.0))
            texcoords.extend((u, v))
        indices.extend((base, base + 1, base + 2,
                        base, base + 2, base + 3))
    return positions, normals, tangents, texcoords, indices


def _pack_floats(values):
    return struct.pack("<%df" % len(values), *values)


def _pack_indices(values):
    return struct.pack("<%dH" % len(values), *values)


def build():
    positions, normals, tangents, texcoords, indices = _vertices()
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
    count = len(positions) // 3
    accessors.append({
        "bufferView": 0,
        "componentType": 5126,
        "count": count,
        "max": [max(positions[0::3]), max(positions[1::3]), max(positions[2::3])],
        "min": [min(positions[0::3]), min(positions[1::3]), min(positions[2::3])],
        "type": "VEC3",
    })
    accessors.append({
        "bufferView": 1,
        "componentType": 5126,
        "count": count,
        "type": "VEC3",
    })
    accessors.append({
        "bufferView": 2,
        "componentType": 5126,
        "count": len(texcoords) // 2,
        "type": "VEC2",
    })
    accessors.append({
        "bufferView": 3,
        "componentType": 5126,
        "count": count,
        "type": "VEC4",
    })
    accessors.append({
        "bufferView": 4,
        "componentType": 5123,
        "count": len(indices),
        "type": "SCALAR",
    })
    document = {
        "asset": {"generator": GENERATOR, "version": "2.0"},
        "scene": 0,
        "scenes": [{"name": "FoliageCards", "nodes": [0]}],
        "nodes": [{"mesh": 0, "name": "FoliageCards"}],
        "materials": [{
            "doubleSided": True,
            "name": "FoliageCard",
            "pbrMetallicRoughness": {
                "baseColorFactor": [1.0, 1.0, 1.0, 1.0],
                "metallicFactor": 0.0,
                "roughnessFactor": 0.9,
            },
        }],
        "meshes": [{
            "name": "FoliageCards",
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
    print(f"FOLIAGE_CARDS: wrote {path} ({CARD_COUNT} cards, "
          f"{CARD_WIDTH}x{CARD_HEIGHT})")


if __name__ == "__main__":
    main()
