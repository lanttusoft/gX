#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: the public-domain teapot export has POSITION/NORMAL but no TEXCOORD_0, so
#   an injected normal map samples a single texel and cannot show detail.
#   Add a deterministic spherical TEXCOORD_0 to the existing mesh; topology,
#   positions and normals are untouched. The pole axis is selectable because
#   this asset is node-rotated from local Z height to world Y.
"""Add or rotate spherical UVs in resources/model/teapot.glb."""

import argparse
import json
import math
from pathlib import Path
import struct
import sys

import numpy as np


ROOT = Path(__file__).resolve().parents[1]
TEAPOT = ROOT / "resources" / "model" / "teapot.glb"


def load(path):
    raw = path.read_bytes()
    magic, version, length = struct.unpack_from("<III", raw, 0)
    if magic != 0x46546C67 or version != 2 or length != len(raw):
        raise ValueError(f"{path}: invalid GLB header")
    offset = 12
    document = None
    binary = b""
    while offset < length:
        chunk_length, chunk_type = struct.unpack_from("<II", raw, offset)
        start = offset + 8
        offset = start + chunk_length
        chunk = raw[start:offset]
        if chunk_type == 0x4E4F534A:
            document = json.loads(chunk.decode("utf-8"))
        elif chunk_type == 0x004E4942:
            binary = chunk
    if document is None:
        raise ValueError(f"{path}: JSON chunk missing")
    return document, binary


def write(path, document, binary):
    encoded = json.dumps(document, separators=(",", ":")).encode("utf-8")
    encoded += b" " * ((4 - len(encoded) % 4) % 4)
    binary += b"\x00" * ((4 - len(binary) % 4) % 4)
    total = 12 + 8 + len(encoded) + 8 + len(binary)
    output = bytearray()
    output += struct.pack("<III", 0x46546C67, 2, total)
    output += struct.pack("<II", len(encoded), 0x4E4F534A) + encoded
    output += struct.pack("<II", len(binary), 0x004E4942) + binary
    path.write_bytes(output)


def read_positions(document, binary):
    primitive = document["meshes"][0]["primitives"][0]
    accessor = document["accessors"][primitive["attributes"]["POSITION"]]
    if accessor.get("componentType") != 5126 or accessor.get("type") != "VEC3":
        raise ValueError("teapot POSITION is not float VEC3")
    view = document["bufferViews"][accessor["bufferView"]]
    count = int(accessor["count"])
    stride = int(view.get("byteStride", 12))
    offset = int(view.get("byteOffset", 0)) + int(
        accessor.get("byteOffset", 0))
    return primitive, np.ndarray(
        (count, 3), dtype="<f4", buffer=binary, offset=offset,
        strides=(stride, 4)).astype(np.float64)


def spherical_uv(positions, pole_axis="y", pole_center=None):
    center = (positions.min(axis=0) + positions.max(axis=0)) * 0.5
    #ai: the projection center can follow an authored pole (for the teapot,
    #    the lid handle at local x=y=0) instead of the bbox center, which is
    #    pulled sideways by the spout.
    if pole_center is not None:
        if pole_axis == "z":
            center[0], center[1] = pole_center
        elif pole_axis == "x":
            center[1], center[2] = pole_center
        else:
            center[0], center[2] = pole_center
    relative = positions - center
    radius = np.linalg.norm(relative, axis=1)
    radius[radius < 1.0e-8] = 1.0
    if pole_axis == "z":
        u = 0.5 + np.arctan2(relative[:, 1], relative[:, 0]) / (2.0 * math.pi)
        pole = relative[:, 2]
    elif pole_axis == "x":
        u = 0.5 + np.arctan2(relative[:, 2], relative[:, 1]) / (2.0 * math.pi)
        pole = relative[:, 0]
    else:
        u = 0.5 + np.arctan2(relative[:, 2], relative[:, 0]) / (2.0 * math.pi)
        pole = relative[:, 1]
    v = 0.5 - np.arcsin(np.clip(pole / radius, -1.0, 1.0)) / math.pi
    return np.stack((u, v), axis=1).astype("<f4")


def check(document, binary):
    primitive = document["meshes"][0]["primitives"][0]
    index = primitive["attributes"].get("TEXCOORD_0")
    if index is None:
        raise ValueError("teapot has no TEXCOORD_0")
    accessor = document["accessors"][index]
    if accessor.get("componentType") != 5126 or accessor.get("type") != "VEC2":
        raise ValueError("teapot TEXCOORD_0 is not float VEC2")
    view = document["bufferViews"][accessor["bufferView"]]
    count = int(accessor["count"])
    offset = int(view.get("byteOffset", 0)) + int(
        accessor.get("byteOffset", 0))
    values = np.ndarray(
        (count, 2), dtype="<f4", buffer=binary, offset=offset,
        strides=(int(view.get("byteStride", 8)), 4))
    if count != document["accessors"][
            primitive["attributes"]["POSITION"]]["count"]:
        raise ValueError("teapot UV count does not match POSITION count")
    if not np.all(np.isfinite(values)):
        raise ValueError("teapot UVs contain non-finite values")
    return values


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--replace", action="store_true",
                        help="rewrite an existing TEXCOORD_0")
    parser.add_argument("--pole-axis", choices=("x", "y", "z"), default="y")
    parser.add_argument("--pole-center", type=float, nargs=2, default=None,
                        metavar=("A", "B"),
                        help="override the two coordinates perpendicular to the "
                             "pole axis; z uses (x,y), x uses (y,z), y uses (x,z)")
    parser.add_argument("--path", type=Path, default=TEAPOT)
    args = parser.parse_args()
    document, binary = load(args.path)
    if args.check:
        values = check(document, binary)
        print(f"TEAPOT_UV: PASS count={len(values)} "
              f"u=[{values[:, 0].min():.6f},{values[:, 0].max():.6f}] "
              f"v=[{values[:, 1].min():.6f},{values[:, 1].max():.6f}]")
        return 0
    primitive, positions = read_positions(document, binary)
    if "TEXCOORD_0" in primitive["attributes"]:
        if not args.replace:
            values = check(document, binary)
            print(f"TEAPOT_UV: already present count={len(values)}")
            return 0
        accessor_index = primitive["attributes"]["TEXCOORD_0"]
        accessor = document["accessors"][accessor_index]
        if accessor.get("componentType") != 5126 or accessor.get("type") != "VEC2":
            raise ValueError("teapot TEXCOORD_0 is not float VEC2")
        view = document["bufferViews"][accessor["bufferView"]]
        if view.get("buffer", 0) != 0:
            raise ValueError("teapot TEXCOORD_0 is not in the embedded buffer")
        count = int(accessor["count"])
        if count != len(positions):
            raise ValueError("teapot UV count does not match positions")
        stride = int(view.get("byteStride", 8))
        if stride < 8:
            raise ValueError("teapot TEXCOORD_0 stride is too small")
        offset = int(view.get("byteOffset", 0)) + int(
            accessor.get("byteOffset", 0))
        uv = spherical_uv(positions, args.pole_axis, args.pole_center)
        data = bytearray(binary)
        for index, value in enumerate(uv):
            struct.pack_into("<ff", data, offset + index * stride,
                             float(value[0]), float(value[1]))
        accessor["min"] = [float(uv[:, 0].min()), float(uv[:, 1].min())]
        accessor["max"] = [float(uv[:, 0].max()), float(uv[:, 1].max())]
        write(args.path, document, bytes(data))
        values = check(document, bytes(data))
        print(f"TEAPOT_UV: rotated pole={args.pole_axis} "
              f"center={args.pole_center} count={len(values)}")
        return 0
    uv = spherical_uv(positions, args.pole_axis, args.pole_center)
    if len(binary) % 4:
        binary += b"\x00" * (4 - len(binary) % 4)
    uv_offset = len(binary)
    uv_bytes = uv.tobytes()
    binary += uv_bytes
    views = document.setdefault("bufferViews", [])
    views.append({
        "buffer": 0, "byteOffset": uv_offset,
        "byteLength": len(uv_bytes), "target": 34962,
    })
    accessors = document.setdefault("accessors", [])
    accessor = len(accessors)
    accessors.append({
        "bufferView": len(views) - 1,
        "componentType": 5126,
        "count": len(uv),
        "type": "VEC2",
        "min": [float(uv[:, 0].min()), float(uv[:, 1].min())],
        "max": [float(uv[:, 0].max()), float(uv[:, 1].max())],
    })
    primitive["attributes"]["TEXCOORD_0"] = accessor
    document["buffers"][0]["byteLength"] = len(binary)
    write(args.path, document, binary)
    values = check(document, binary)
    print(f"TEAPOT_UV: added pole={args.pole_axis} "
          f"center={args.pole_center} count={len(values)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
