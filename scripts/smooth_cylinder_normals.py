#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: repair the primitive cylinder's side normals/tangents. The shipped GLB
#   uses face normals on the 64 side triangles, so the side is flat-shaded.
#   Keep the cap normals axial and the rim vertices split; rewrite only the
#   side normals to radial and the side tangents to circumferential.

import argparse
import json
import os
import struct
import sys
from pathlib import Path

import numpy as np


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ASSET = ROOT / "resources" / "model" / "primitive" / "cylinder.glb"
GLB_MAGIC = 0x46546C67
JSON_CHUNK = 0x4E4F534A
BIN_CHUNK = 0x004E4942
COMPONENT = {5126: ("<f4", 4), 5123: ("<u2", 2), 5125: ("<u4", 4)}
TYPE_COUNT = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}


def read_glb(path):
    data = bytearray(Path(path).read_bytes())
    if len(data) < 12:
        raise ValueError("GLB is too short")
    magic, version, length = struct.unpack_from("<III", data, 0)
    if magic != GLB_MAGIC or version != 2 or length != len(data):
        raise ValueError("not a valid GLB 2.0 file")
    document = None
    bin_offset = None
    bin_length = 0
    offset = 12
    while offset + 8 <= len(data):
        chunk_length, chunk_type = struct.unpack_from("<II", data, offset)
        offset += 8
        if offset + chunk_length > len(data):
            raise ValueError("truncated GLB chunk")
        if chunk_type == JSON_CHUNK:
            document = json.loads(data[offset:offset + chunk_length])
        elif chunk_type == BIN_CHUNK:
            bin_offset = offset
            bin_length = chunk_length
        offset += chunk_length
    if document is None or bin_offset is None:
        raise ValueError("GLB has no JSON or BIN chunk")
    return data, document, bin_offset, bin_length


def accessor(data, document, bin_offset, index):
    accessor_info = document["accessors"][index]
    view = document["bufferViews"][accessor_info["bufferView"]]
    dtype, size = COMPONENT[accessor_info["componentType"]]
    count = TYPE_COUNT[accessor_info["type"]]
    stride = view.get("byteStride", size * count)
    start = (bin_offset + view.get("byteOffset", 0)
             + accessor_info.get("byteOffset", 0))
    values = np.ndarray(
        (accessor_info["count"], count), dtype=dtype, buffer=data,
        offset=start, strides=(stride, size))
    return values, start, stride


def unit_radial(position):
    radial = np.array([position[0], 0.0, position[2]], dtype=np.float64)
    length = float(np.linalg.norm(radial))
    if length < 1.0e-8:
        raise ValueError("side vertex has no radial direction")
    return radial / length


def desired_side_tangent(position):
    radial = unit_radial(position)
    return np.array([-radial[2], 0.0, radial[0]], dtype=np.float64)


def rewrite(data, document, bin_offset):
    primitive = document["meshes"][0]["primitives"][0]
    attributes = primitive["attributes"]
    positions, _, _ = accessor(data, document, bin_offset,
                               attributes["POSITION"])
    normals, normal_start, normal_stride = accessor(
        data, document, bin_offset, attributes["NORMAL"])
    tangents, tangent_start, tangent_stride = accessor(
        data, document, bin_offset, attributes["TANGENT"])
    caps = 0
    sides = 0
    for index in range(len(positions)):
        position = positions[index].astype(np.float64)
        normal = normals[index].astype(np.float64)
        is_cap = abs(normal[1]) > 0.9
        if is_cap:
            axis = 1.0 if position[1] >= 0.0 else -1.0
            new_normal = np.array([0.0, axis, 0.0], dtype=np.float64)
            new_tangent = np.array([1.0, 0.0, 0.0], dtype=np.float64)
            caps += 1
        else:
            new_normal = unit_radial(position)
            new_tangent = desired_side_tangent(position)
            sides += 1
        normals[index] = new_normal.astype(normals.dtype)
        tangents[index, 0:3] = new_tangent.astype(tangents.dtype)
    return caps, sides, normals, tangents, positions


def verify(caps, sides, normals, tangents, positions):
    if caps <= 0 or sides <= 0:
        raise ValueError("cylinder has no cap or side vertices")
    cap_normals = normals[np.abs(normals[:, 1]) > 0.9]
    side_mask = np.abs(normals[:, 1]) <= 0.9
    side_normals = normals[side_mask]
    side_positions = positions[side_mask].astype(np.float64)
    if not np.all(np.abs(cap_normals[:, 0:3:2]) < 1.0e-5):
        raise ValueError("cap normals are not axial")
    if not np.all(np.abs(cap_normals[:, 1]) > 0.9999):
        raise ValueError("cap normals are not axial")
    radial = np.stack((
        side_positions[:, 0], np.zeros(len(side_positions)),
        side_positions[:, 2]), axis=1)
    radial_lengths = np.linalg.norm(radial, axis=1)
    if not np.all(radial_lengths > 1.0e-8):
        raise ValueError("side vertex has no radial direction")
    radial /= radial_lengths[:, None]
    if float(np.max(np.abs(side_normals - radial))) > 1.0e-4:
        raise ValueError("side normals are not radial")
    dots = np.sum(side_normals * tangents[side_mask, 0:3], axis=1)
    if float(np.max(np.abs(dots))) > 1.0e-4:
        raise ValueError("side tangents are not perpendicular to normals")
    desired = np.stack((-radial[:, 2], np.zeros(len(radial)),
                        radial[:, 0]), axis=1)
    alignment = np.sum(tangents[side_mask, 0:3] * desired, axis=1)
    if float(np.min(alignment)) < 0.9999:
        raise ValueError("side tangents are not circumferential")


def run(path, write, quiet=False):
    data, document, bin_offset, bin_length = read_glb(path)
    before = bytes(data[bin_offset:bin_offset + bin_length])
    caps, sides, normals, tangents, positions = rewrite(
        data, document, bin_offset)
    verify(caps, sides, normals, tangents, positions)
    after = bytes(data[bin_offset:bin_offset + bin_length])
    changed = before != after
    if write:
        if changed:
            temporary = path.with_name(path.name + ".tmp")
            temporary.write_bytes(data)
            os.replace(temporary, path)
        if not quiet:
            print(f"GX_CYLINDER_NORMALS: {'wrote' if changed else 'already smooth'} "
                  f"caps={caps} sides={sides} path={path}")
    else:
        if changed:
            print("GX_CYLINDER_NORMALS: FAIL — side normals/tangents need repair",
                  file=sys.stderr)
            return 1
        if not quiet:
            print(f"GX_CYLINDER_NORMALS: PASS caps={caps} sides={sides} "
                  f"path={path}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--asset", type=Path, default=DEFAULT_ASSET)
    parser.add_argument("--write", action="store_true",
                        help="rewrite the GLB instead of checking it")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)
    try:
        return run(args.asset, args.write, args.quiet)
    except (OSError, ValueError, KeyError, IndexError, struct.error) as error:
        print(f"GX_CYLINDER_NORMALS: FAIL — {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
