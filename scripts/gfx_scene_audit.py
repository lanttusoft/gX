#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: CPU-only GFX scene object classifier and overlap detector. Reads a preset
#   saved by the GFX editor (or any compatible scene JSON), classifies models,
#   lights, cameras, decals, emitters and water by material/shadow/reflection
#   role, computes world AABBs from GLB node transforms and reports overlaps,
#   duplicate/coplanar placements, light/camera containment, missing assets and
#   reflection ownership conflicts. No engine launch or source writes.
"""Classify GFX editor scene objects and report spatial/authoring issues."""

import argparse
import base64
import json
import math
from pathlib import Path
import struct
import sys

import numpy as np


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PRESET = ROOT / "resources" / "tools" / "gfx_editor.json"
DEFAULT_OUT = Path("/tmp/opencode/gfx_scene_audit")
EPS = 1.0e-4
COPLANAR_EPS = 0.01
MAX_DECODED_POSITIONS = 4_000_000
#ai: keep in sync with GFX_PLANAR_MAX in src/renderer/gfx/reflection.h.
MAX_PLANAR_PLANES = 6
_GLB_CACHE = {}

_COMPONENT_DTYPES = {
    5120: np.dtype("<i1"),
    5121: np.dtype("<u1"),
    5122: np.dtype("<i2"),
    5123: np.dtype("<u2"),
    5125: np.dtype("<u4"),
    5126: np.dtype("<f4"),
}
_TYPE_COMPONENTS = {
    "SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4,
    "MAT3": 9, "MAT4": 16,
}


def _json_chunk(data, path):
    magic, version, length = struct.unpack_from("<III", data, 0)
    if magic != 0x46546C67 or version != 2 or length != len(data):
        raise ValueError(f"{path}: invalid GLB header")
    offset = 12
    document = None
    binary = b""
    while offset < length:
        chunk_length, chunk_type = struct.unpack_from("<II", data, offset)
        offset += 8
        chunk = data[offset:offset + chunk_length]
        offset += chunk_length
        if chunk_type == 0x4E4F534A:
            document = json.loads(chunk.decode("utf-8"))
        elif chunk_type == 0x004E4942:
            binary = chunk
    if document is None:
        raise ValueError(f"{path}: missing GLB JSON chunk")
    return document, [binary]


def _buffer_bytes(document, path):
    buffers = []
    for index, entry in enumerate(document.get("buffers", [])):
        uri = entry.get("uri")
        if not uri:
            buffers.append(b"")
            continue
        if uri.startswith("data:"):
            try:
                payload = uri.split(",", 1)[1]
                buffers.append(base64.b64decode(payload))
            except (IndexError, ValueError):
                buffers.append(b"")
            continue
        candidate = (path.parent / uri).resolve()
        try:
            buffers.append(candidate.read_bytes())
        except OSError:
            buffers.append(b"")
    return buffers


def _load_document(path):
    data = path.read_bytes()
    if path.suffix.lower() == ".gltf":
        document = json.loads(data.decode("utf-8"))
        return document, _buffer_bytes(document, path)
    return _json_chunk(data, path)


def _accessor_values(document, buffers, index):
    accessors = document.get("accessors", [])
    if not isinstance(index, int) or index < 0 or index >= len(accessors):
        return None
    accessor = accessors[index]
    components = _TYPE_COMPONENTS.get(accessor.get("type"))
    dtype = _COMPONENT_DTYPES.get(accessor.get("componentType"))
    if components is None or dtype is None:
        return None
    view_index = accessor.get("bufferView")
    if not isinstance(view_index, int):
        return None
    views = document.get("bufferViews", [])
    if view_index < 0 or view_index >= len(views):
        return None
    view = views[view_index]
    buffer_index = view.get("buffer", 0)
    if buffer_index < 0 or buffer_index >= len(buffers):
        return None
    data = buffers[buffer_index]
    if not data:
        return None
    count = int(accessor.get("count", 0))
    if count <= 0:
        return None
    item_size = dtype.itemsize * components
    stride = int(view.get("byteStride", item_size))
    offset = (int(view.get("byteOffset", 0))
              + int(accessor.get("byteOffset", 0)))
    end = offset + stride * (count - 1) + item_size
    if stride < item_size or offset < 0 or end > len(data):
        return None
    try:
        values = np.ndarray(shape=(count, components), dtype=dtype,
                            buffer=data, offset=offset,
                            strides=(stride, dtype.itemsize))
    except (TypeError, ValueError):
        return None
    values = np.asarray(values, dtype=np.float64)
    if accessor.get("normalized") and dtype.kind in "iu":
        maximum = float(np.iinfo(dtype).max)
        values = values / maximum
        if dtype.kind == "i":
            values = np.maximum(values, -1.0)
    return values


def _accessor_bounds(document, buffers, index):
    accessors = document.get("accessors", [])
    if not isinstance(index, int) or index < 0 or index >= len(accessors):
        return None
    accessor = accessors[index]
    low = accessor.get("min")
    high = accessor.get("max")
    if isinstance(low, list) and isinstance(high, list) \
            and len(low) >= 3 and len(high) >= 3:
        return (np.asarray(low[:3], dtype=np.float64),
                np.asarray(high[:3], dtype=np.float64))
    values = _accessor_values(document, buffers, index)
    if values is None or values.size == 0:
        return None
    return values.min(axis=0), values.max(axis=0)


def _quaternion_matrix(rotation, scale):
    x, y, z, w = (float(value) for value in rotation)
    matrix = np.array([
        [1.0 - 2.0 * (y * y + z * z), 2.0 * (x * y - z * w),
         2.0 * (x * z + y * w)],
        [2.0 * (x * y + z * w), 1.0 - 2.0 * (x * x + z * z),
         2.0 * (y * z - x * w)],
        [2.0 * (x * z - y * w), 2.0 * (y * z + x * w),
         1.0 - 2.0 * (x * x + y * y)],
    ], dtype=np.float64)
    return matrix * np.asarray(scale, dtype=np.float64)[None, :]


def _node_local_matrix(node):
    if "matrix" in node and len(node["matrix"]) == 16:
        return np.asarray(node["matrix"], dtype=np.float64).reshape(4, 4).T
    matrix = np.eye(4, dtype=np.float64)
    matrix[:3, :3] = _quaternion_matrix(
        node.get("rotation", [0.0, 0.0, 0.0, 1.0]),
        node.get("scale", [1.0, 1.0, 1.0]))
    matrix[:3, 3] = np.asarray(node.get("translation", [0.0, 0.0, 0.0]),
                               dtype=np.float64)
    return matrix


def _node_world_matrix(index, nodes, parents, cache, visiting):
    if index in cache:
        return cache[index]
    if index in visiting or index < 0 or index >= len(nodes):
        return np.eye(4, dtype=np.float64)
    visiting.add(index)
    local = _node_local_matrix(nodes[index])
    parent = parents.get(index)
    world = local if parent is None or parent < 0 or parent >= len(nodes) \
        else _node_world_matrix(parent, nodes, parents, cache,
                                visiting) @ local
    visiting.remove(index)
    cache[index] = world
    return world


def _glb_summary(path):
    document, buffers = _load_document(path)
    nodes = document.get("nodes", [])
    parents = {}
    for index, node in enumerate(nodes):
        for child in node.get("children", []):
            if isinstance(child, int):
                parents.setdefault(child, index)
    cache = {}
    minimum = None
    maximum = None
    triangles = 0
    meshes = 0
    complete = True
    mesh_nodes = [index for index, node in enumerate(nodes)
                  if isinstance(node.get("mesh"), int)]
    if not mesh_nodes and document.get("meshes"):
        mesh_nodes = [None]
    for node_index in mesh_nodes:
        if node_index is None:
            matrix = np.eye(4, dtype=np.float64)
            mesh_indices = list(range(len(document.get("meshes", []))))
        else:
            matrix = _node_world_matrix(node_index, nodes, parents, cache, set())
            mesh_indices = [nodes[node_index]["mesh"]]
        for mesh_index in mesh_indices:
            if not isinstance(mesh_index, int) \
                    or mesh_index < 0 \
                    or mesh_index >= len(document.get("meshes", [])):
                continue
            meshes += 1
            for primitive in document["meshes"][mesh_index].get(
                    "primitives", []):
                if primitive.get("mode", 4) != 4:
                    continue
                position = primitive.get("attributes", {}).get("POSITION")
                bounds = _accessor_bounds(document, buffers, position)
                if bounds is None:
                    complete = False
                    continue
                values = None
                if not nodes:
                    values = _accessor_values(document, buffers, position)
                elif bounds is not None:
                    values = _accessor_values(document, buffers, position)
                if values is not None and values.shape[0] <= MAX_DECODED_POSITIONS:
                    world = values @ matrix[:3, :3].T + matrix[:3, 3]
                    low = world.min(axis=0)
                    high = world.max(axis=0)
                else:
                    low = np.full(3, np.inf)
                    high = np.full(3, -np.inf)
                    for x in (bounds[0][0], bounds[1][0]):
                        for y in (bounds[0][1], bounds[1][1]):
                            for z in (bounds[0][2], bounds[1][2]):
                                point = matrix @ np.asarray(
                                    (x, y, z, 1.0), dtype=np.float64)
                                low = np.minimum(low, point[:3])
                                high = np.maximum(high, point[:3])
                minimum = low if minimum is None \
                    else np.minimum(minimum, low)
                maximum = high if maximum is None \
                    else np.maximum(maximum, high)
                indices = primitive.get("indices")
                if isinstance(indices, int):
                    accessors = document.get("accessors", [])
                    if 0 <= indices < len(accessors):
                        triangles += int(accessors[indices].get(
                            "count", 0)) // 3
                else:
                    accessors = document.get("accessors", [])
                    if isinstance(position, int) and 0 <= position < len(
                            accessors):
                        triangles += int(accessors[position].get(
                            "count", 0)) // 3
    bounds_valid = minimum is not None and complete
    if minimum is None:
        minimum = np.zeros(3, dtype=np.float64)
        maximum = np.zeros(3, dtype=np.float64)
    return {
        "min": minimum,
        "max": maximum,
        "triangles": triangles,
        "meshes": meshes,
        "nodes": len(nodes),
        "skinned": bool(document.get("skins")),
        "animated": bool(document.get("animations")),
        "bounds_valid": bounds_valid,
    }


def _obj_summary(path):
    minimum = None
    maximum = None
    triangles = 0
    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            parts = line.split()
            if not parts:
                continue
            if parts[0] == "v" and len(parts) >= 4:
                try:
                    point = np.asarray([float(value) for value in parts[1:4]],
                                       dtype=np.float64)
                except ValueError:
                    continue
                minimum = point if minimum is None \
                    else np.minimum(minimum, point)
                maximum = point if maximum is None \
                    else np.maximum(maximum, point)
            elif parts[0] == "f" and len(parts) >= 4:
                triangles += len(parts) - 3
    valid = minimum is not None
    if not valid:
        minimum = np.zeros(3, dtype=np.float64)
        maximum = np.zeros(3, dtype=np.float64)
    return {
        "min": minimum,
        "max": maximum,
        "triangles": triangles,
        "meshes": 1 if valid else 0,
        "nodes": 1,
        "skinned": False,
        "animated": False,
        "bounds_valid": valid,
    }


def _load_model(path):
    key = str(path)
    if key not in _GLB_CACHE:
        suffix = path.suffix.lower()
        if suffix == ".obj":
            _GLB_CACHE[key] = _obj_summary(path)
        elif suffix in (".glb", ".gltf"):
            _GLB_CACHE[key] = _glb_summary(path)
        else:
            raise ValueError(f"{path}: unsupported model format for bounds")
    return _GLB_CACHE[key]


def _load_glb(path):
    return _load_model(path)


#ai: exact gxmath replication for the scene SRT. gX_Matrix fields are
#   declared column-major (m0,m4,m8,m12 first), and Layout_WorldAABB /
#   Model_WorldMatrix build S*R*T with gX_Matrix_Multiply. Keeping the field
#   order here avoids guessing a row/column convention in NumPy.
_GX_FIELD_INDEX = {
    "m0": 0, "m4": 1, "m8": 2, "m12": 3,
    "m1": 4, "m5": 5, "m9": 6, "m13": 7,
    "m2": 8, "m6": 9, "m10": 10, "m14": 11,
    "m3": 12, "m7": 13, "m11": 14, "m15": 15,
}


def _gx_get(matrix, name):
    return matrix[_GX_FIELD_INDEX[name]]


def _gx_scale_matrix(scale):
    return [scale[0], 0.0, 0.0, 0.0,
            0.0, scale[1], 0.0, 0.0,
            0.0, 0.0, scale[2], 0.0,
            0.0, 0.0, 0.0, 1.0]


def _gx_translate_matrix(position):
    return [1.0, 0.0, 0.0, position[0],
            0.0, 1.0, 0.0, position[1],
            0.0, 0.0, 1.0, position[2],
            0.0, 0.0, 0.0, 1.0]


def _gx_rotation_matrix(rotation):
    rx, ry, rz = (math.radians(value) for value in rotation)
    cosx, sinx = math.cos(rx), math.sin(rx)
    cosy, siny = math.cos(ry), math.sin(ry)
    cosz, sinz = math.cos(rz), math.sin(rz)
    result = [0.0] * 16
    result[_GX_FIELD_INDEX["m0"]] = cosz * cosy
    result[_GX_FIELD_INDEX["m1"]] = cosz * siny * sinx - sinz * cosx
    result[_GX_FIELD_INDEX["m2"]] = cosz * siny * cosx + sinz * sinx
    result[_GX_FIELD_INDEX["m4"]] = sinz * cosy
    result[_GX_FIELD_INDEX["m5"]] = sinz * siny * sinx + cosz * cosx
    result[_GX_FIELD_INDEX["m6"]] = sinz * siny * cosx - cosz * sinx
    result[_GX_FIELD_INDEX["m8"]] = -siny
    result[_GX_FIELD_INDEX["m9"]] = cosy * sinx
    result[_GX_FIELD_INDEX["m10"]] = cosy * cosx
    result[_GX_FIELD_INDEX["m15"]] = 1.0
    return result


def _gx_multiply(left, right):
    result = [0.0] * 16
    for row in range(4):
        for col in range(4):
            value = 0.0
            for index in range(4):
                value += _gx_get(left, f"m{row * 4 + index}") \
                    * _gx_get(right, f"m{index * 4 + col}")
            result[_GX_FIELD_INDEX[f"m{row * 4 + col}"]] = value
    return result


def _gx_transform(point, matrix):
    x, y, z = point
    return np.asarray((
        _gx_get(matrix, "m0") * x + _gx_get(matrix, "m4") * y
        + _gx_get(matrix, "m8") * z + _gx_get(matrix, "m12"),
        _gx_get(matrix, "m1") * x + _gx_get(matrix, "m5") * y
        + _gx_get(matrix, "m9") * z + _gx_get(matrix, "m13"),
        _gx_get(matrix, "m2") * x + _gx_get(matrix, "m6") * y
        + _gx_get(matrix, "m10") * z + _gx_get(matrix, "m14"),
    ), dtype=np.float64)


def _world_aabb(local_min, local_max, position, rotation, scale):
    matrix = _gx_multiply(
        _gx_multiply(_gx_scale_matrix(scale),
                     _gx_rotation_matrix(rotation)),
        _gx_translate_matrix(position))
    low = np.asarray(local_min, dtype=np.float64)
    high = np.asarray(local_max, dtype=np.float64)
    corners = []
    for x in (low[0], high[0]):
        for y in (low[1], high[1]):
            for z in (low[2], high[2]):
                corners.append(_gx_transform((x, y, z), matrix))
    corners = np.asarray(corners)
    return corners.min(axis=0), corners.max(axis=0)


def _material_classes(params, quality=1):
    classes = []
    alpha_test = bool(params.get("enableAlphaTest", False))
    blending = bool(params.get("enableBlending", False))
    opacity = float(params.get("blendOpacity", 0.5))
    refractive = bool(params.get("enableRefraction", False))
    if alpha_test:
        classes.append("alpha-test")
    if blending and opacity < 0.999:
        classes.append("blended")
    elif blending:
        classes.append("blend-enabled-opaque")
    if refractive:
        classes.append("refractive")
    if bool(params.get("usePBR", False)):
        classes.append("pbr")
    if float(params.get("emissiveFactor", 0.0)) > 0.0:
        classes.append("emissive")
    if not classes:
        classes.append("opaque")
    post_capture = ((refractive and quality >= 1)
                    or (blending and opacity < 0.999))
    caster = not post_capture
    return classes, caster, post_capture


def _reflection_roles(params):
    roles = []
    if bool(params.get("planarReflection", False)):
        roles.append("planar-receiver")
    if bool(params.get("receiveSSR", True)):
        roles.append("ssr-receiver")
    if bool(params.get("enableReflections", False)):
        roles.append("environment-receiver")
    if bool(params.get("nonPlanarReflection", False)):
        roles.append("non-planar-receiver")
    if bool(params.get("balancedReflection", False)):
        roles.append("balanced-receiver")
    if int(params.get("mirrorPair", 0)) != 0:
        roles.append("mirror-pair")
    if bool(params.get("excludeFromPlanarCapture", False)):
        roles.append("excluded-from-planar-capture")
    if bool(params.get("reflectionPlaneFollowsModel", False)):
        roles.append("plane-follows-model")
    return roles or ["none"]


def _resolve_asset(raw, base_dir):
    text = str(raw).replace("\\", "/")
    if not text:
        return None
    candidate = Path(text)
    if candidate.is_absolute():
        return candidate if candidate.is_file() else None
    for root in (ROOT, base_dir):
        resolved = (root / text).resolve()
        if resolved.is_file():
            return resolved
    return None


def _overlap(first, second):
    first_min = np.asarray(first["aabb_min"], dtype=np.float64)
    first_max = np.asarray(first["aabb_max"], dtype=np.float64)
    second_min = np.asarray(second["aabb_min"], dtype=np.float64)
    second_max = np.asarray(second["aabb_max"], dtype=np.float64)
    low = np.maximum(first_min, second_min)
    high = np.minimum(first_max, second_max)
    extent = np.maximum(high - low, 0.0)
    volume = float(extent[0] * extent[1] * extent[2])
    if volume <= EPS:
        return None
    containment = bool(np.all(first_min <= second_min + EPS)
                       and np.all(first_max >= second_max - EPS))
    containment = containment or bool(
        np.all(second_min <= first_min + EPS)
        and np.all(second_max >= first_max - EPS))
    coplanar = False
    for axis in range(3):
        other = [index for index in range(3) if index != axis]
        gap = min(abs(first_max[axis] - second_min[axis]),
                  abs(second_max[axis] - first_min[axis]))
        if gap <= COPLANAR_EPS and all(
                min(first_max[index], second_max[index])
                - max(first_min[index], second_min[index]) > EPS
                for index in other):
            coplanar = True
    return {
        "volume": volume,
        "depth": extent.tolist(),
        "containment": containment,
        "coplanar": coplanar,
    }


def _same_transform(first, second):
    return (np.allclose(first["position"], second["position"], atol=1e-5)
            and np.allclose(first["scale"], second["scale"], atol=1e-5)
            and np.allclose(first["rotation"], second["rotation"], atol=1e-5))


def _classify_models(document, warnings, base_dir):
    quality = int(document.get("state", {}).get("shaderQuality", 0))
    objects = []
    for index, entry in enumerate(document.get("models", [])):
        params = entry.get("params", {})
        raw_path = str(entry.get("path", ""))
        label = f"model[{index}]:{Path(raw_path.replace(chr(92), '/')).name}"
        position = np.asarray(params.get("pos", [0.0, 0.0, 0.0]),
                              dtype=np.float64)
        scale = np.asarray(params.get("scale", [1.0, 1.0, 1.0]),
                           dtype=np.float64)
        rotation = np.asarray(params.get("rotation", [0.0, 0.0, 0.0]),
                              dtype=np.float64)
        transform_finite = bool(
            np.all(np.isfinite(position)) and np.all(np.isfinite(scale))
            and np.all(np.isfinite(rotation)))
        if not transform_finite:
            position = np.nan_to_num(position, nan=0.0, posinf=0.0,
                                     neginf=0.0)
            scale = np.nan_to_num(scale, nan=1.0, posinf=1.0, neginf=1.0)
            rotation = np.nan_to_num(rotation, nan=0.0, posinf=0.0,
                                     neginf=0.0)
        resolved = _resolve_asset(raw_path, base_dir)
        local = None
        if resolved is None:
            warnings.append(f"{label}: model asset unavailable: {raw_path}")
        else:
            try:
                local = _load_model(resolved)
            except (OSError, ValueError, KeyError, TypeError,
                    struct.error) as error:
                warnings.append(f"{label}: model bounds unavailable: {error}")
        bounds_valid = bool(local and local["bounds_valid"]
                            and transform_finite)
        if local is None:
            local = {"min": np.zeros(3), "max": np.zeros(3),
                     "triangles": 0, "meshes": 0, "nodes": 0,
                     "skinned": False, "animated": False,
                     "bounds_valid": False}
        if bounds_valid:
            low, high = _world_aabb(local["min"], local["max"], position,
                                    rotation, scale)
        else:
            low = high = position
        classes, caster, post_capture = _material_classes(params, quality)
        objects.append({
            "label": label,
            "kind": "model",
            "path": raw_path,
            "asset": str(resolved) if resolved else "",
            "asset_found": resolved is not None,
            "position": position.tolist(),
            "scale": scale.tolist(),
            "rotation": rotation.tolist(),
            "transform_finite": transform_finite,
            "bounds_valid": bounds_valid,
            "aabb_min": low.tolist(),
            "aabb_max": high.tolist(),
            "triangles": local["triangles"],
            "meshes": local["meshes"],
            "nodes": local["nodes"],
            "skinned": local["skinned"],
            "animated": local["animated"],
            "instances": int(params.get("instanceCount", 0)),
            "material_classes": classes,
            "shadow_caster": caster,
            "post_capture": post_capture,
            "reflection_roles": _reflection_roles(params),
            "mirror_pair": int(params.get("mirrorPair", 0)),
            "reflection_plane": {
                "height": float(params.get("reflectionPlaneHeight", -1.0)),
                "normal": [float(value) for value in params.get(
                    "reflectionNormal", [0.0, 1.0, 0.0])],
            },
            "alpha_cutoff": float(params.get("alphaCutoff", 0.5)),
            "alpha_test": bool(params.get("enableAlphaTest", False)),
        })
    return objects


def _light_type(value):
    if isinstance(value, str):
        names = {"directional": 0, "point": 1, "spot": 2}
        return names.get(value.strip().lower(), -1)
    try:
        return int(value)
    except (TypeError, ValueError):
        return -1


def _classify_lights(document):
    objects = []
    for index, entry in enumerate(document.get("lights", [])):
        objects.append({
            "label": f"light[{index}]",
            "kind": "light",
            "type": _light_type(entry.get("type", 0)),
            "position": [float(value) for value in entry.get(
                "pos", [0.0, 0.0, 0.0])],
            "brightness": float(entry.get("brightness", 0.0)),
            "cast_shadows": bool(entry.get("castShadows", False)),
        })
    return objects


def _classify_camera(document):
    camera = document.get("camera")
    if not isinstance(camera, dict):
        return []
    return [{
        "label": "camera[0]",
        "kind": "camera",
        "position": [float(value) for value in camera.get(
            "position", [0.0, 0.0, 0.0])],
        "target": [float(value) for value in camera.get(
            "target", [0.0, 0.0, 0.0])],
    }]


def _classify_decals(document):
    objects = []
    for index, entry in enumerate(document.get("decals", [])):
        objects.append({
            "label": f"decal[{index}]",
            "kind": "decal",
            "position": [float(value) for value in entry.get(
                "pos", [0.0, 0.0, 0.0])],
            "normal": [float(value) for value in entry.get(
                "normal", [0.0, 1.0, 0.0])],
            "size": float(entry.get("size", 0.0)),
            "rotation": float(entry.get("rotation", 0.0)),
            "alpha": float(entry.get("alpha", 1.0)),
            "texture_index": int(entry.get("textureIndex", -1)),
            "snow_layer": bool(entry.get("snowLayer", False)),
            "expire_time": float(entry.get("expireTime", 0.0)),
        })
    return objects


def _classify_emitters(document):
    particles = document.get("particles")
    if not isinstance(particles, dict):
        return []
    objects = []
    for index, entry in enumerate(particles.get("emitters", [])):
        objects.append({
            "label": f"emitter[{index}]",
            "kind": "emitter",
            "position": [float(value) for value in entry.get(
                "pos", [0.0, 0.0, 0.0])],
            "active": bool(entry.get("active", False)),
            "emit_rate": float(entry.get("emitRate", 0.0)),
            "life": float(entry.get("life", 0.0)),
            "speed": float(entry.get("speed", 0.0)),
            "spread": float(entry.get("spread", 0.0)),
        })
    return objects


def _classify_water(document):
    water = document.get("water")
    if not isinstance(water, dict):
        return []
    half = float(water.get("poolHalfSize", 20.0))
    center = water.get("poolCenter", [0.0, 0.0])
    height = float(water.get("planeHeight", 0.0))
    if half <= 0.0:
        return []
    return [{
        "label": "water[0]",
        "kind": "water",
        "position": [float(center[0]), height, float(center[1])],
        "half_size": half,
        "plane_height": height,
        "aabb_min": [float(center[0]) - half, height, float(center[1]) - half],
        "aabb_max": [float(center[0]) + half, height, float(center[1]) + half],
        "refraction": bool(water.get("sceneRefractionEnabled", False)),
        "depth_tint": bool(water.get("depthTintEnabled", False)),
    }]


def _finding(kind, severity, objects, detail):
    return {
        "kind": kind,
        "severity": severity,
        "objects": objects,
        "detail": detail,
    }


def _findings(objects):
    findings = []
    models = [item for item in objects if item["kind"] == "model"]
    spatial = [item for item in models if item["bounds_valid"]]
    for first_index in range(len(spatial)):
        first = spatial[first_index]
        for second_index in range(first_index + 1, len(spatial)):
            second = spatial[second_index]
            overlap = _overlap(first, second)
            if overlap is None:
                continue
            if first["post_capture"] and second["post_capture"]:
                kind, severity = "transparent-intersection", "high"
            elif overlap["containment"]:
                kind, severity = "contained-model", "low"
            elif overlap["coplanar"]:
                kind, severity = "coplanar-surfaces", "medium"
            else:
                kind, severity = "model-overlap", "medium"
            if _same_transform(first, second):
                kind, severity = "duplicate-placement", "low"
            findings.append(_finding(
                kind, severity, [first["label"], second["label"]],
                f"overlap volume {overlap['volume']:.4f} "
                f"depth={overlap['depth'][0]:.3f}/{overlap['depth'][1]:.3f}/"
                f"{overlap['depth'][2]:.3f}, "
                f"containment={overlap['containment']}, "
                f"coplanar={overlap['coplanar']}"))
    for model in models:
        if not model["asset_found"]:
            findings.append(_finding(
                "missing-model-asset", "high", [model["label"]],
                f"model path is not readable: {model['path']}"))
        elif not model["bounds_valid"]:
            findings.append(_finding(
                "unknown-model-bounds", "medium", [model["label"]],
                "model asset has no readable POSITION bounds; overlap checks "
                "skip this model"))
        if not model["transform_finite"]:
            findings.append(_finding(
                "non-finite-transform", "high", [model["label"]],
                "position/scale/rotation contains a non-finite value; the "
                "values are sanitized for the remaining checks"))
        if any(abs(value) <= EPS for value in model["scale"]):
            findings.append(_finding(
                "zero-scale", "medium", [model["label"]],
                "a model scale axis is zero; the object cannot render or "
                "overlap as authored"))
        if model["alpha_test"] \
                and not (0.0 < model["alpha_cutoff"] <= 1.0):
            findings.append(_finding(
                "alpha-cutoff-range", "low", [model["label"]],
                f"alpha test cutoff {model['alpha_cutoff']:.3f} is outside "
                "(0, 1]"))
        if model["instances"] > 64:
            findings.append(_finding(
                "instance-count-clamped", "medium", [model["label"]],
                f"instanceCount {model['instances']} exceeds the shader's "
                "64-instance uniform limit"))
        normal = np.asarray(model["reflection_plane"]["normal"])
        if "planar-receiver" in model["reflection_roles"] \
                and float(np.linalg.norm(normal)) < EPS:
            findings.append(_finding(
                "reflection-normal-zero", "medium", [model["label"]],
                "planar receiver has a zero reflection normal"))
    for model in spatial:
        low = np.asarray(model["aabb_min"])
        high = np.asarray(model["aabb_max"])
        for light in [item for item in objects if item["kind"] == "light"]:
            if light["type"] not in (1, 2) or not light["cast_shadows"]:
                continue
            point = np.asarray(light["position"])
            if np.all(point >= low - EPS) and np.all(point <= high + EPS) \
                    and model["shadow_caster"]:
                findings.append(_finding(
                    "light-enclosed-by-caster", "low",
                    [light["label"], model["label"]],
                    "point/spot light is inside a shadow-casting model AABB; "
                    "the engine skips this caster for that shadow pass"))
        for camera in [item for item in objects if item["kind"] == "camera"]:
            point = np.asarray(camera["position"])
            if np.all(point >= low - EPS) and np.all(point <= high + EPS):
                findings.append(_finding(
                    "camera-inside-model", "low",
                    [camera["label"], model["label"]],
                    "camera position is inside the model AABB"))
    planar = [model for model in models
              if "planar-receiver" in model["reflection_roles"]]
    planes = {(round(model["reflection_plane"]["height"], 4),
               tuple(round(value, 4) for value in
                     model["reflection_plane"]["normal"]))
              for model in planar}
    if len(planes) > MAX_PLANAR_PLANES:
        findings.append(_finding(
            "multi-plane-planar", "medium",
            [model["label"] for model in planar],
            f"{len(planes)} distinct planar planes exceed the engine's "
            f"{MAX_PLANAR_PLANES}-plane capture budget; extra receivers fall "
            "back to plane 0"))
    for model in planar:
        if "ssr-receiver" in model["reflection_roles"]:
            findings.append(_finding(
                "planar-receiver-ssr", "low", [model["label"]],
                "planar receiver also opts into SSR reception; verify the "
                "intended blend, SSR does not require a planar capture"))
    pairs = [model for model in models
             if "mirror-pair" in model["reflection_roles"]]
    pair_tags = sorted(model["mirror_pair"] for model in pairs)
    if pairs and pair_tags != [1, 2]:
        findings.append(_finding(
            "mirror-pair-count", "medium",
            [model["label"] for model in pairs],
            "two-mirror pair requires exactly one A and one B "
            f"receiver (found tags {pair_tags})"))
    for decal in [item for item in objects if item["kind"] == "decal"]:
        if decal["size"] <= 0.0:
            findings.append(_finding(
                "decal-size", "medium", [decal["label"]],
                "decal size must be positive"))
        if float(np.linalg.norm(decal["normal"])) < EPS:
            findings.append(_finding(
                "decal-normal-zero", "medium", [decal["label"]],
                "decal normal is zero-length"))
    for emitter in [item for item in objects if item["kind"] == "emitter"]:
        if emitter["active"] and emitter["emit_rate"] <= 0.0:
            findings.append(_finding(
                "emitter-zero-rate", "low", [emitter["label"]],
                "active emitter has a zero emit rate"))
    return findings


def audit(document, source="<inline>", base_dir=None):
    if not isinstance(document, dict):
        raise ValueError("scene document must be a JSON object")
    if base_dir is None:
        base_dir = ROOT
    header = document.get("header")
    if not isinstance(header, dict):
        header = {}
    body = document.get("body")
    if not isinstance(body, dict):
        body = document
    warnings = []
    objects = (_classify_models(body, warnings, Path(base_dir))
               + _classify_lights(body)
               + _classify_camera(body)
               + _classify_decals(body)
               + _classify_emitters(body)
               + _classify_water(body))
    findings = _findings(objects)
    models = [item for item in objects if item["kind"] == "model"]
    summary = {
        "objects": len(objects),
        "models": len(models),
        "lights": sum(1 for item in objects if item["kind"] == "light"),
        "cameras": sum(1 for item in objects if item["kind"] == "camera"),
        "decals": sum(1 for item in objects if item["kind"] == "decal"),
        "emitters": sum(1 for item in objects if item["kind"] == "emitter"),
        "water": sum(1 for item in objects if item["kind"] == "water"),
        "shadow_casters": sum(1 for item in models if item["shadow_caster"]),
        "post_capture_models": sum(1 for item in models
                                   if item["post_capture"]),
        "planar_receivers": sum(1 for item in models
                                if "planar-receiver" in item[
                                    "reflection_roles"]),
        "ssr_receivers": sum(1 for item in models
                             if "ssr-receiver" in item["reflection_roles"]),
        "unbounded_models": sum(1 for item in models
                                if not item["bounds_valid"]),
        "findings": len(findings),
        "high": sum(1 for item in findings if item["severity"] == "high"),
        "medium": sum(1 for item in findings if item["severity"] == "medium"),
        "low": sum(1 for item in findings if item["severity"] == "low"),
        "warnings": len(warnings),
    }
    return {
        "schema": 1,
        "source": str(source),
        "name": header.get("name", body.get("name", "")),
        "description": header.get("description",
                                   body.get("description", "")),
        "summary": summary,
        "objects": objects,
        "findings": findings,
        "warnings": warnings,
        "limits": {
            "aabb": "conservative world-space AABB, not an exact OBB or "
                    "triangle intersection",
            "model": "GLB/glTF node transforms and POSITION accessors; OBJ "
                     "vertex bounds; other model formats have no bounds",
            "lights": "containment is AABB-based and informational",
        },
    }


def render_json(report):
    return json.dumps(report, indent=2, sort_keys=True) + "\n"


def render_markdown(report):
    summary = report["summary"]
    lines = [
        "# GFX scene audit",
        "",
        f"Source: `{report['source']}`",
        "",
        "| Metric | Value |",
        "|---|---:|",
        f"| Objects | {summary['objects']} |",
        f"| Models | {summary['models']} |",
        f"| Lights | {summary['lights']} |",
        f"| Cameras | {summary['cameras']} |",
        f"| Decals | {summary['decals']} |",
        f"| Emitters | {summary['emitters']} |",
        f"| Water | {summary['water']} |",
        f"| Findings | {summary['findings']} |",
        f"| High/medium/low | {summary['high']}/{summary['medium']}/"
        f"{summary['low']} |",
        f"| Warnings | {summary['warnings']} |",
        "",
        "## Objects",
        "",
        "| Object | Kind | Class / role | Bounds |",
        "|---|---|---|---|",
    ]
    for item in report["objects"]:
        if item["kind"] == "model":
            role = ", ".join(item["material_classes"]
                             + item["reflection_roles"])
            bounds = "ok" if item["bounds_valid"] else "unavailable"
            lines.append(f"| {item['label']} | model | {role} | {bounds} |")
        elif item["kind"] == "light":
            lines.append(f"| {item['label']} | light | type {item['type']} | "
                         "point |")
        elif item["kind"] == "camera":
            lines.append(f"| {item['label']} | camera | view | point |")
        elif item["kind"] == "decal":
            lines.append(f"| {item['label']} | decal | size "
                         f"{item['size']:.2f} | point |")
        elif item["kind"] == "emitter":
            state = "active" if item["active"] else "inactive"
            lines.append(f"| {item['label']} | emitter | {state} | point |")
        elif item["kind"] == "water":
            lines.append(f"| {item['label']} | water | pool | plane |")
    lines.extend(["", f"## Findings ({len(report['findings'])})", ""])
    if not report["findings"]:
        lines.append("None.")
    else:
        lines.extend([
            "| Severity | Kind | Objects | Detail |",
            "|---|---|---|---|",
        ])
        for item in report["findings"]:
            lines.append(
                f"| {item['severity']} | {item['kind']} | "
                f"{', '.join(item['objects'])} | {item['detail']} |")
    if report["warnings"]:
        lines.extend(["", "## Warnings", ""])
        lines.extend(f"- {warning}" for warning in report["warnings"])
    lines.extend(["", "## Limits", ""])
    lines.append("- AABBs are conservative: rotated meshes use the world AABB, "
                 "not an exact OBB/mesh intersection.")
    lines.append("- GLB/glTF node transforms are applied; other model formats "
                 "report unknown bounds and skip overlap checks.")
    lines.append("- Findings are authoring diagnostics; resolve by moving, "
                 "disabling or reclassifying an object.")
    return "\n".join(lines).rstrip() + "\n"


def _output_paths(out_dir, preset, count):
    if count == 1:
        return out_dir / "scene_audit.json", out_dir / "scene_audit.md"
    stem = preset.stem.replace(" ", "_")
    return (out_dir / f"{stem}.audit.json",
            out_dir / f"{stem}.audit.md")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preset", "--scene", dest="preset", type=Path,
                        nargs="+", default=[DEFAULT_PRESET],
                        help="scene/preset JSON saved by the GFX editor")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--format", choices=("markdown", "json", "both"),
                        default="both")
    parser.add_argument("--strict", action="store_true",
                        help="exit nonzero when a high-severity finding exists")
    args = parser.parse_args()
    try:
        args.out_dir.mkdir(parents=True, exist_ok=True)
        reports = []
        for preset in args.preset:
            document = json.loads(preset.read_text(encoding="utf-8"))
            report = audit(document, preset, preset.parent)
            reports.append((preset, report))
            json_path, markdown_path = _output_paths(
                args.out_dir, preset, len(args.preset))
            if args.format in ("json", "both"):
                json_path.write_text(render_json(report), encoding="utf-8")
            if args.format in ("markdown", "both"):
                markdown_path.write_text(render_markdown(report),
                                         encoding="utf-8")
            summary = report["summary"]
            print(f"GFX_SCENE_AUDIT: {preset}: {summary['objects']} objects, "
                  f"{summary['findings']} findings "
                  f"({summary['high']} high/{summary['medium']} medium/"
                  f"{summary['low']} low), {summary['warnings']} warnings")
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"GFX_SCENE_AUDIT: FAIL — {error}", file=sys.stderr)
        return 1
    if args.strict and any(report["summary"]["high"] > 0
                           for _, report in reports):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
