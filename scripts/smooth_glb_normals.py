#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: deterministic GLB seam-normal repair. Duplicated positions are grouped by
#   exact position; groups whose normals differ by at most the crease threshold
#   are averaged and normalized. Intended hard edges (larger spread) keep their
#   split normals. UVs/topology are not changed; only NORMAL floats are written.
"""Average duplicated-position normals in a GLB without changing topology."""

import argparse
import json
from pathlib import Path
import struct
import sys

import numpy as np


def _load(path):
    raw = bytearray(path.read_bytes())
    magic, version, length = struct.unpack_from("<III", raw, 0)
    if magic != 0x46546C67 or version != 2 or length != len(raw):
        raise ValueError(f"{path}: invalid GLB header")
    offset = 12
    document = None
    binary_start = None
    binary_length = 0
    while offset < length:
        chunk_length, chunk_type = struct.unpack_from("<II", raw, offset)
        data_start = offset + 8
        offset = data_start + chunk_length
        if chunk_type == 0x4E4F534A:
            document = json.loads(bytes(raw[data_start:data_start
                                           + chunk_length]).decode("utf-8"))
        elif chunk_type == 0x004E4942:
            binary_start = data_start
            binary_length = chunk_length
    if document is None or binary_start is None:
        raise ValueError(f"{path}: GLB JSON/BIN chunk missing")
    return raw, document, binary_start, binary_length


def _accessor(document, index, names):
    accessors = document.get("accessors", [])
    if not isinstance(index, int) or index < 0 or index >= len(accessors):
        raise ValueError(f"accessor {index} is missing")
    accessor = accessors[index]
    if accessor.get("componentType") != 5126 or accessor.get("type") != "VEC3":
        raise ValueError(f"accessor {index} is not a float VEC3")
    view_index = accessor.get("bufferView")
    views = document.get("bufferViews", [])
    if not isinstance(view_index, int) or not 0 <= view_index < len(views):
        raise ValueError(f"accessor {index} has no buffer view")
    view = views[view_index]
    if view.get("buffer", 0) != 0:
        raise ValueError(f"accessor {index} is not in the embedded GLB buffer")
    count = int(accessor.get("count", 0))
    stride = int(view.get("byteStride", 12))
    offset = int(view.get("byteOffset", 0)) + int(
        accessor.get("byteOffset", 0))
    if count <= 0 or stride < 12:
        raise ValueError(f"accessor {index} has an invalid layout")
    return {
        "index": index,
        "count": count,
        "stride": stride,
        "offset": offset,
    }


def _read_values(raw, binary_start, layout):
    return np.ndarray(
        shape=(layout["count"], 3), dtype="<f4", buffer=raw,
        offset=binary_start + layout["offset"],
        strides=(layout["stride"], 4)).astype(np.float64)


def _normalize(vector):
    length = float(np.linalg.norm(vector))
    if length <= 1.0e-12:
        return None
    return vector / length


def repair(path, output, threshold):
    raw, document, binary_start, _binary_length = _load(path)
    meshes = document.get("meshes", [])
    if not meshes:
        raise ValueError(f"{path}: no meshes")
    normal_layouts = []
    position_layouts = []
    for mesh in meshes:
        for primitive in mesh.get("primitives", []):
            attributes = primitive.get("attributes", {})
            if "NORMAL" not in attributes or "POSITION" not in attributes:
                continue
            normal_layouts.append(_accessor(document, attributes["NORMAL"],
                                            ("NORMAL",)))
            position_layouts.append(_accessor(document, attributes["POSITION"],
                                              ("POSITION",)))
    if not normal_layouts:
        raise ValueError(f"{path}: no NORMAL accessors")
    if len(normal_layouts) != len(position_layouts):
        raise ValueError(f"{path}: mixed primitive accessors are unsupported")
    groups_changed = 0
    vertices_changed = 0
    for position_layout, normal_layout in zip(position_layouts,
                                              normal_layouts):
        if position_layout["count"] != normal_layout["count"]:
            raise ValueError(f"{path}: position/normal counts differ")
        positions = _read_values(raw, binary_start, position_layout)
        normals = _read_values(raw, binary_start, normal_layout)
        keys = positions.astype(np.float32)
        _unique, inverse, counts = np.unique(
            keys, axis=0, return_inverse=True, return_counts=True)
        for group_index in range(len(counts)):
            if counts[group_index] < 2:
                continue
            selection = np.where(inverse == group_index)[0]
            group = normals[selection]
            dot = np.clip(group @ group.T, -1.0, 1.0)
            spread = float(np.degrees(np.arccos(dot.min())))
            if spread > threshold:
                continue
            average = _normalize(group.sum(axis=0))
            if average is None:
                continue
            for vertex in selection:
                normals[vertex] = average
            groups_changed += 1
            vertices_changed += len(selection)
        for vertex in range(normal_layout["count"]):
            base = (binary_start + normal_layout["offset"]
                    + vertex * normal_layout["stride"])
            for component in range(3):
                struct.pack_into("<f", raw, base + component * 4,
                                 float(normals[vertex][component]))
    target = Path(output) if output else path
    target.write_bytes(raw)
    print("SMOOTH_GLB_NORMALS: "
          f"{target} groups={groups_changed} vertices={vertices_changed} "
          f"threshold={threshold:g}deg")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--threshold", type=float, default=45.0,
                        help="maximum normal spread to average (degrees)")
    args = parser.parse_args()
    try:
        repair(args.path, args.output, args.threshold)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"SMOOTH_GLB_NORMALS: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
