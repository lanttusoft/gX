#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I262 advisory GFX performance audit harness. Loads external user
#   presets through scratch v2 variants, compares authored/minimal/maximal
#   state stacks on the same geometry and reports uncapped throughput plus
#   the maximum virtual resolution holding a frame budget.
"""Advisory local GFX performance audit for external scene/map presets."""

import argparse
import copy
import hashlib
import json
import math
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import audit_common as audit
import gfx_benchmark as bench


SCHEMA = "gx.gfx-performance-audit.v1"
PROFILE_NAMES = ("authored", "minimal", "maximal")
DEFAULT_RESOLUTIONS = "1024x768,1280x720,1920x1080"
DEFAULT_BINARY = audit.ROOT / "build" / "release" / "gX_build"
DEFAULT_OUTPUT = Path("/tmp/opencode/gfx_performance_audit")
DEFAULT_WARMUP = 60
DEFAULT_FRAMES = 180
DEFAULT_REPEATS = 3
DEFAULT_SEED = 424242
DEFAULT_TIMEOUT = 300.0
DEFAULT_BUDGET_FPS = 60.0
DEFAULT_SIMULATION_FPS = 60.0
DEFAULT_BUDGET_PERCENTILE = "p99"
DEFAULT_BUDGET_STREAM = "bottleneck"
DEFAULT_SEARCH_MIN = "640x360"
DEFAULT_SEARCH_MAX = "3840x2160"
DEFAULT_SEARCH_STEP = 160
DEFAULT_VIEWS = "all"
WINDOW_WIDTH = 1024
WINDOW_HEIGHT = 768
CLOSE_AT_FRAME = 8
MIN_VIRTUAL_EXTENT = 64
MAX_VIRTUAL_EXTENT = 4096
PRESET_MAX_BYTES = 16 * 1024 * 1024
PROFILE_DEFINITION = "gfx_perf_audit.profiles.v1"
PERCENTILE_KEYS = {"p50": "median_ms", "p95": "p95_ms", "p99": "p99_ms"}
ASSET_EXTENSIONS = {
    ".glb", ".gltf", ".obj", ".iqm", ".vox", ".m3d", ".dae",
    ".png", ".jpg", ".jpeg", ".bmp", ".tga", ".dds", ".ktx", ".ktx2",
    ".hdr", ".ttf", ".otf",
}
MODEL_EXTENSIONS = {".glb", ".gltf", ".obj", ".iqm", ".vox", ".m3d", ".dae"}
FONT_EXTENSIONS = {".ttf", ".otf"}
PATH_ALIASES = {
    "model": ("model", "models"),
    "texture": ("texture", "textures"),
    "font": ("font", "fonts"),
}
FORBIDDEN_ROOTS = ("/proc", "/sys", "/dev")

DEBUG_OFF = {
    "SHOW_DEPTH_VISUALIZER": False,
    "depthVisSource": 0,
    "SHOW_SSR_VISUALIZER": False,
    "ssrDebugMode": 0,
    "ENABLE_RAW_OUTPUT": False,
    "SHOW_POSITION": False,
    "SHOW_TEXCOORD": False,
    "SHOW_TEXCOORD2": False,
    "SHOW_NORMAL": False,
    "SHOW_COLOR": False,
    "SHOW_TANGENT": False,
    "SHOW_GRID": False,
    "SHOW_GIZMO": False,
    "SHOW_BOUNDING_BOX": False,
    "SHOW_SKELETON": False,
    "SHOW_LIGHT_MARKERS": False,
    "SHOW_CAMERA_MARKERS": False,
    "ENABLE_WIREFRAME": False,
}

MINIMAL_STATE = {
    **DEBUG_OFF,
    "qualityPreset": 0,
    "shaderQuality": 0,
    "msaaLevel": 0,
    "textureFilter": 1,
    "mipmapBias": 0.0,
    "ENABLE_SHADOWS": False,
    "ENABLE_POINT_SHADOWS": False,
    "ENABLE_LAYERED_SHADOWS": False,
    "ENABLE_COOKIES": False,
    "ENABLE_FOG": False,
    "ENABLE_VOLUME_FOG": False,
    "ENABLE_REFLECTIONS": False,
    "ENABLE_PLANAR_REFLECTIONS": False,
    "ENABLE_SSR": False,
    "ENABLE_SSR_AUXVIEW": False,
    "SSR_HDR": True,
    "ENABLE_SSAO": False,
    "ENABLE_BLOOM": False,
    "ENABLE_TAA": False,
    "ENABLE_FXAA": False,
    "ENABLE_MOTION_BLUR": False,
    "ENABLE_DOF": False,
    "ENABLE_GODRAYS": False,
    "ENABLE_LENS_FLARE": False,
    "ENABLE_DIFFRACTION": False,
    "ENABLE_ENV_AMBIENT": False,
    "ENABLE_RIM": False,
}

MAXIMAL_STATE = {
    **DEBUG_OFF,
    "qualityPreset": 3,
    "shaderQuality": 2,
    "msaaLevel": 4,
    "textureFilter": 5,
    "mipmapBias": -0.5,
    "ENABLE_SHADOWS": True,
    "ENABLE_POINT_SHADOWS": True,
    "ENABLE_LAYERED_SHADOWS": True,
    "ENABLE_COOKIES": True,
    "ENABLE_FOG": True,
    "ENABLE_VOLUME_FOG": True,
    "ENABLE_REFLECTIONS": True,
    "ENABLE_PLANAR_REFLECTIONS": True,
    "ENABLE_SSR": True,
    "ENABLE_SSR_AUXVIEW": True,
    "SSR_HDR": True,
    "ENABLE_SSAO": True,
    "ENABLE_BLOOM": True,
    "ENABLE_TAA": True,
    "ENABLE_FXAA": True,
    "ENABLE_MOTION_BLUR": True,
    "ENABLE_DOF": True,
    "ENABLE_GODRAYS": True,
    "ENABLE_LENS_FLARE": True,
    "ENABLE_DIFFRACTION": True,
    "ENABLE_ENV_AMBIENT": True,
    "ENABLE_RIM": True,
}

PROFILE_OVERRIDES = {
    "authored": {},
    "minimal": MINIMAL_STATE,
    "maximal": MAXIMAL_STATE,
}

LOG_PRESET_LOAD_RE = re.compile(
    r"Loading preset \(new schema\) from (.+?)\s*$", re.MULTILINE)
LOG_PRESET_SCHEMA_RE = re.compile(
    r"GFX_PRESET: schema=(v1|v2) assetRoot=(.*?) comments=(\d+)")
LOG_EDITOR_CLOSE_RE = re.compile(r"EDITOR_SYSTEM: closed frame=(\d+)")
LOG_WINDOW_RE = re.compile(
    r"MAIN: virtual=(\d+)x(\d+) window=(\d+)x(\d+) render=(\d+)x(\d+) "
    r"filter=(\d+)")
LOG_RT_MEMORY_RE = re.compile(
    r"RT_MEMORY: \+([0-9.]+) MB \((\d+)x(\d+) fmt=0x([0-9a-fA-F]+) "
    r"depth=(\d+)\) total ([0-9.]+) MB")
LOG_CAPACITY_RE = re.compile(
    r"GFX_CAPACITY_AUDIT: frame=(\d+) preset=(.*?) models=(\d+) "
    r"loaded=(\d+) lights=(\d+) activeLights=(\d+) planar=(\d+)")
LOG_HW_FIRST_RE = re.compile(
    r'HW_REPORT: vendor="([^"]*)" renderer="([^"]*)" version="([^"]*)" '
    r'glsl="([^"]*)"')
LOG_HW_GL_RE = re.compile(
    r"HW_REPORT: gl=(\S+) es=(\d+) shader=(\d+)")
LOG_HW_TIER_RE = re.compile(
    r'HW_REPORT: tier=(\w+)(?: reason="([^"]*)")?')
LOG_MODEL_LOADED_RE = re.compile(r"Model loaded in (\d+) ms: ")
LOG_ASYNC_DONE_RE = re.compile(r"Model async load completed:")
LOG_TIME_RE = re.compile(
    r"^\s*<(\d{1,2}):(\d{2}):(\d{2})(?:\.(\d+))?>")

FAILURE_PATTERNS = (
    "GFX_PRESET: Preset load failed",
    "GFX_PRESET: Load failed",
    "GFX_PRESET: unsafe or unreadable",
    "GFX_PRESET: cannot read",
    "GFX_PRESET: cannot determine an asset root",
    "GFX_PRESET: rejected assetRoot",
    "GFX_PRESET: embedded raymarch section is invalid",
    "GFX_PRESET: source-light overrides unsupported",
    "GFX_PRESET: legacy light overrides exceed",
    "Model load FAILED",
    "Model rejected",
    "Model async load FAILED",
    "Texture load failed",
    "Preset load failed",
)


class CaptureError(RuntimeError):
    """A single capture is invalid; it is reported, not treated as FPS."""


def _finite_number(value):
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value))


def _safe_label(text, fallback="item", limit=48):
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(text or "")).strip("._-")
    if not cleaned:
        cleaned = fallback
    return cleaned[:limit]


def split_preset_arg(item):
    if "=" in item:
        candidate, path = item.split("=", 1)
        if (candidate and "/" not in candidate and "\\" not in candidate
                and not candidate.startswith(".")):
            return candidate, path
    return Path(item).stem, item


def parse_profiles(raw):
    names = [name.strip() for name in str(raw).split(",") if name.strip()]
    if not names:
        raise RuntimeError("--profiles must select at least one profile")
    unknown = [name for name in names if name not in PROFILE_NAMES]
    if unknown:
        raise RuntimeError("unknown profile(s): " + ", ".join(unknown))
    return list(dict.fromkeys(names))


def parse_resolution_token(token):
    text = str(token).strip().lower().replace(",", "x")
    match = re.fullmatch(r"(\d+)x(\d+)", text)
    if not match:
        raise RuntimeError("resolution must be WIDTHxHEIGHT: %s" % token)
    width, height = int(match.group(1)), int(match.group(2))
    validate_extent(width, height, "resolution")
    return (width, height)


def validate_extent(width, height, label):
    if (isinstance(width, bool) or isinstance(height, bool)
            or not isinstance(width, int) or not isinstance(height, int)
            or width < MIN_VIRTUAL_EXTENT or height < MIN_VIRTUAL_EXTENT
            or width > MAX_VIRTUAL_EXTENT or height > MAX_VIRTUAL_EXTENT):
        raise RuntimeError(
            "%s must be integers in %d..%d: %sx%s" % (
                label, MIN_VIRTUAL_EXTENT, MAX_VIRTUAL_EXTENT,
                width, height))


def parse_resolutions(raw):
    tokens = [token.strip() for token in str(raw).split(",")
              if token.strip()]
    if not tokens:
        raise RuntimeError("--resolutions must not be empty")
    result = []
    for token in tokens:
        resolution = parse_resolution_token(token)
        if resolution in result:
            raise RuntimeError("duplicate resolution: %dx%d" % resolution)
        result.append(resolution)
    return result


def build_search_ladder(minimum, maximum, step):
    if (isinstance(step, bool) or not isinstance(step, int) or step <= 0):
        raise RuntimeError("--search-step must be a positive integer")
    if minimum[0] > maximum[0]:
        raise RuntimeError("--search-min must not exceed --search-max")
    if minimum[0] * maximum[1] != maximum[0] * minimum[1]:
        raise RuntimeError("--search-min and --search-max must share an aspect ratio")
    if minimum[0] == maximum[0]:
        return [minimum]
    ladder = []
    width = minimum[0]
    while width <= maximum[0]:
        numerator = width * minimum[1]
        if numerator % minimum[0] != 0:
            raise RuntimeError(
                "--search-step produces a non-integer aspect height at width %d; "
                "choose aligned resolutions" % width)
        height = numerator // minimum[0]
        validate_extent(width, height, "search resolution")
        ladder.append((width, height))
        width += step
    if not ladder or ladder[-1] != maximum:
        raise RuntimeError(
            "--search-step must land exactly on --search-max %dx%d" % maximum)
    return ladder


def parse_views(raw, views):
    if raw is None:
        return list(views)
    token = str(raw).strip()
    if not token or token.lower() == "all":
        return list(views)
    if token.lower() == "first":
        return [views[0]]
    selected = []
    labels = [entry["label"] for entry in views]
    for part in (item.strip() for item in token.split(",") if item.strip()):
        entry = None
        if part.startswith("#") and part[1:].isdigit():
            index = int(part[1:])
            if 0 <= index < len(views):
                entry = views[index]
        elif part in labels:
            entry = views[labels.index(part)]
        if entry is None:
            raise RuntimeError("unknown view selector: %s" % part)
        if entry not in selected:
            selected.append(entry)
    if not selected:
        raise RuntimeError("--views selected no views")
    return selected


def forbidden_path(path):
    return any(path == root or path.startswith(root + "/")
               for root in FORBIDDEN_ROOTS)


def resolve_preset_file(raw):
    if not raw or "://" in raw or raw.startswith("data:"):
        raise RuntimeError("preset path must be a local file: %s" % raw)
    path = os.path.realpath(os.path.abspath(os.path.expanduser(raw)))
    if forbidden_path(path):
        raise RuntimeError("preset path is forbidden: %s" % path)
    if not os.path.isfile(path):
        raise RuntimeError("missing preset file: %s" % path)
    if os.path.getsize(path) > PRESET_MAX_BYTES:
        raise RuntimeError("preset exceeds 16 MiB cap: %s" % path)
    if Path(path).suffix.lower() != ".json":
        raise RuntimeError("preset must be a regular .json file: %s" % path)
    return path


def preset_parts(document):
    if "body" in document:
        body = document.get("body")
        if not isinstance(body, dict):
            raise RuntimeError("v2 preset body must be a JSON object")
        header = document.get("header")
        if not isinstance(header, dict):
            header = {}
        return body, True, header
    return document, False, {}


def _looks_asset_value(value):
    if not isinstance(value, str):
        return False
    text = value.strip()
    if (not text or len(text) > 1024 or "://" in text
            or text.startswith("data:") or any(ch.isspace() for ch in text)):
        return False
    return Path(text).suffix.lower() in ASSET_EXTENSIONS


def _classify_extension(path):
    extension = Path(path).suffix.lower()
    if extension in MODEL_EXTENSIONS:
        return "model"
    if extension in FONT_EXTENSIONS:
        return "font"
    return "texture"


def _sample_value(obj, key):
    if not isinstance(obj, dict):
        return None
    value = obj.get(key)
    if not _looks_asset_value(value):
        return None
    if os.path.isabs(value) or "://" in value:
        return None
    return value


def _sample_array(body, key, child_key):
    entries = body.get(key)
    if not isinstance(entries, list):
        return None
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        value = _sample_value(entry, child_key)
        if value:
            return value
    return None


def sample_asset(body):
    for key, child in (("models", "path"), ("textures", "path"),
                       ("lights", "cookiePath")):
        value = _sample_array(body, key, child)
        if value:
            return value
    for object_key, child in (("water", "normalMapPath"),
                              ("detail", "mapPath"),
                              ("sky", "skyboxPath"),
                              ("sky", "skyboxModelPath")):
        value = _sample_value(body.get(object_key), child)
        if value:
            return value
    models = body.get("models")
    if isinstance(models, list):
        for entry in models:
            params = entry.get("params") if isinstance(entry, dict) else None
            if not isinstance(params, dict):
                continue
            value = _sample_value(params, "textFontPath")
            if value:
                return value
            overrides = params.get("materialOverrides")
            if not isinstance(overrides, list):
                continue
            for override in overrides:
                for key in ("albedoMap", "emissiveMap",
                            "terrainAlbedoMap", "terrainDetailMap"):
                    value = _sample_value(override, key)
                    if value:
                        return value
    return None


def infer_asset_root(document, preset_path):
    body, is_v2, header = preset_parts(document)
    preset_dir = os.path.dirname(os.path.realpath(preset_path))
    if is_v2 and isinstance(header.get("assetRoot"), str):
        root = header["assetRoot"]
        if root:
            candidate = (root if os.path.isabs(root)
                         else os.path.join(preset_dir, root))
            resolved = os.path.realpath(candidate)
            if os.path.isdir(resolved) and not forbidden_path(resolved):
                return resolved
    sample = sample_asset(body)
    ancestor = preset_dir
    if sample:
        for _ in range(16):
            candidate = os.path.join(ancestor, sample)
            if os.path.isfile(candidate) and not forbidden_path(
                    os.path.realpath(candidate)):
                return os.path.realpath(ancestor)
            parent = os.path.dirname(ancestor)
            if parent == ancestor or not parent:
                break
            ancestor = parent
    resolved = os.path.realpath(preset_dir)
    if not os.path.isdir(resolved) or forbidden_path(resolved):
        raise RuntimeError("preset directory is not a valid local directory")
    return resolved


def _path_has_traversal(text):
    return any(part == ".." for part in str(text).replace("\\", "/").split("/"))


def _within_root(candidate, root):
    try:
        return os.path.commonpath([candidate, root]) == root
    except ValueError:
        return False


def resolve_asset_path(raw, kind, asset_root):
    if not isinstance(raw, str) or not raw.strip():
        return None
    text = raw.strip().replace("\\", "/")
    if "://" in text or text.startswith("data:"):
        return None
    if os.path.isabs(text):
        resolved = os.path.realpath(text)
        return resolved if os.path.isfile(resolved) else None
    if _path_has_traversal(text):
        return None
    root = os.path.realpath(asset_root)
    aliases = PATH_ALIASES.get(kind, (kind,))
    for alias in aliases:
        candidate = os.path.realpath(os.path.join(root, alias, text))
        if _within_root(candidate, root) and os.path.isfile(candidate):
            return candidate
    candidate = os.path.realpath(os.path.join(root, text))
    if _within_root(candidate, root) and os.path.isfile(candidate):
        return candidate
    search_dirs = (audit.ROOT, audit.ROOT / "custom",
                   audit.ROOT.parent / "resources", audit.ROOT / "resources")
    for directory in search_dirs:
        for alias in aliases:
            candidate = os.path.realpath(
                os.path.join(str(directory), alias, text))
            if os.path.isfile(candidate):
                return candidate
        candidate = os.path.realpath(os.path.join(str(directory), text))
        if os.path.isfile(candidate):
            return candidate
    return None


def collect_asset_refs(body):
    references = []

    def visit(value, role):
        if isinstance(value, dict):
            for key, child in value.items():
                child_role = "%s.%s" % (role, key) if role else str(key)
                if isinstance(child, str):
                    if key in ("name", "description", "comments", "text",
                               "material", "emissiveMaterial", "label"):
                        continue
                    if _looks_asset_value(child):
                        references.append({
                            "role": child_role,
                            "kind": _classify_extension(child),
                            "raw": child.strip(),
                        })
                elif isinstance(child, (dict, list)):
                    visit(child, child_role)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                visit(child, "%s[%d]" % (role, index))

    visit(body, "")
    return references


def hash_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        while True:
            chunk = stream.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest(), os.path.getsize(path)


def _read_glb_document(path):
    with open(path, "rb") as stream:
        header = stream.read(12)
        if len(header) != 12:
            raise ValueError("short GLB header")
        magic, version, length = struct.unpack("<4sII", header)
        if magic != b"glTF" or version != 2 or length <= 12:
            raise ValueError("invalid GLB header")
        if length > os.path.getsize(path):
            raise ValueError("GLB length exceeds file size")
        while stream.tell() < length:
            chunk_header = stream.read(8)
            if len(chunk_header) != 8:
                raise ValueError("truncated GLB chunk header")
            chunk_length, chunk_type = struct.unpack("<II", chunk_header)
            if chunk_length > PRESET_MAX_BYTES * 8:
                raise ValueError("unreasonable GLB chunk length")
            if chunk_type == 0x4E4F534A:
                data = stream.read(chunk_length)
                if len(data) != chunk_length:
                    raise ValueError("truncated GLB JSON chunk")
                return json.loads(data.decode("utf-8"))
            stream.seek(chunk_length, os.SEEK_CUR)
    raise ValueError("GLB JSON chunk missing")


def summarize_gltf_document(document):
    accessors = document.get("accessors", [])
    counters = {
        "meshes": len(document.get("meshes", [])),
        "nodes": len(document.get("nodes", [])),
        "materials": len(document.get("materials", [])),
        "textures": len(document.get("textures", [])),
        "images": len(document.get("images", [])),
        "animations": len(document.get("animations", [])),
        "skins": len(document.get("skins", [])),
    }
    primitives = 0
    uv2_primitives = 0
    triangles = 0
    vertices = 0
    for mesh in document.get("meshes", []):
        if not isinstance(mesh, dict):
            continue
        for primitive in mesh.get("primitives", []):
            if not isinstance(primitive, dict):
                continue
            if primitive.get("mode", 4) != 4:
                continue
            primitives += 1
            attributes = primitive.get("attributes", {})
            if not isinstance(attributes, dict):
                attributes = {}
            if "TEXCOORD_1" in attributes:
                uv2_primitives += 1
            position = attributes.get("POSITION")
            if isinstance(position, int) and 0 <= position < len(accessors):
                vertices += int(accessors[position].get("count", 0) or 0)
            indices = primitive.get("indices")
            if isinstance(indices, int) and 0 <= indices < len(accessors):
                triangles += int(accessors[indices].get("count", 0) or 0) // 3
            elif isinstance(position, int) and 0 <= position < len(accessors):
                triangles += int(accessors[position].get("count", 0) or 0) // 3
    lights = []
    extensions = document.get("extensions")
    if isinstance(extensions, dict):
        punctual = extensions.get("KHR_lights_punctual")
        if isinstance(punctual, dict) and isinstance(punctual.get("lights"),
                                                    list):
            lights = [entry for entry in punctual["lights"]
                      if isinstance(entry, dict)]
    counters.update({
        "primitives": primitives,
        "uv2_primitives": uv2_primitives,
        "triangles": triangles,
        "vertices": vertices,
        "light_definitions": len(lights),
        "directional_lights": sum(
            1 for entry in lights if entry.get("type") == "directional"),
        "point_lights": sum(
            1 for entry in lights if entry.get("type") == "point"),
        "spot_lights": sum(
            1 for entry in lights if entry.get("type") == "spot"),
        "extensions_used": sorted(
            str(item) for item in document.get("extensionsUsed", [])),
        "has_uv2": primitives > 0 and uv2_primitives == primitives,
        "has_animations": counters["animations"] > 0,
        "has_skins": counters["skins"] > 0,
    })
    return counters


def summarize_model_asset(path):
    extension = Path(path).suffix.lower()
    if extension in (".glb", ".gltf"):
        if extension == ".glb":
            document = _read_glb_document(path)
        else:
            if os.path.getsize(path) > PRESET_MAX_BYTES * 8:
                raise ValueError("glTF JSON exceeds parser bound")
            document = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(document, dict):
            raise ValueError("glTF root is not an object")
        summary = summarize_gltf_document(document)
        summary["format"] = "glb" if extension == ".glb" else "gltf"
        return summary
    if extension == ".obj":
        vertices = 0
        triangles = 0
        with open(path, "r", encoding="utf-8", errors="replace") as stream:
            for line in stream:
                parts = line.split()
                if not parts:
                    continue
                if parts[0] == "v":
                    vertices += 1
                elif parts[0] == "f" and len(parts) >= 4:
                    triangles += len(parts) - 3
        return {
            "format": "obj",
            "meshes": 1,
            "nodes": 1,
            "materials": 0,
            "textures": 0,
            "images": 0,
            "animations": 0,
            "skins": 0,
            "primitives": 1,
            "uv2_primitives": 0,
            "triangles": triangles,
            "vertices": vertices,
            "light_definitions": 0,
            "directional_lights": 0,
            "point_lights": 0,
            "spot_lights": 0,
            "extensions_used": [],
            "has_uv2": False,
            "has_animations": False,
            "has_skins": False,
        }
    return None


def collect_map_stats(body, asset_root):
    references = collect_asset_refs(body)
    missing = []
    files = {}
    model_entries = body.get("models")
    if not isinstance(model_entries, list):
        model_entries = []
    direct_model_paths = []
    for index, entry in enumerate(model_entries):
        if not isinstance(entry, dict):
            missing.append({"role": "models[%d]" % index, "kind": "model",
                            "extension": "", "raw": ""})
            direct_model_paths.append(None)
            continue
        raw = entry.get("path")
        resolved = resolve_asset_path(raw, "model", asset_root)
        direct_model_paths.append(resolved)
        if resolved is None:
            missing.append({
                "role": "models[%d].path" % index,
                "kind": "model",
                "extension": Path(str(raw or "")).suffix.lower(),
                "raw": raw if isinstance(raw, str) else "",
            })
    for reference in references:
        resolved = resolve_asset_path(
            reference["raw"], reference["kind"], asset_root)
        if resolved is None:
            if (reference["kind"] == "model"
                    and reference["role"].startswith("models[")
                    and reference["role"].endswith(".path")):
                continue
            missing.append({
                "kind": reference["kind"],
                "role": reference["role"],
                "extension": Path(reference["raw"]).suffix.lower(),
                "raw": reference["raw"],
            })
            continue
        entry = files.get(resolved)
        if entry is None:
            sha256, size = hash_file(resolved)
            summary = None
            if reference["kind"] == "model":
                try:
                    summary = summarize_model_asset(resolved)
                except (OSError, ValueError, KeyError, struct.error,
                        json.JSONDecodeError):
                    summary = None
            entry = {
                "kind": reference["kind"],
                "format": Path(resolved).suffix.lower().lstrip("."),
                "sha256": sha256,
                "bytes": size,
                "summary": summary,
                "roles": [],
            }
            files[resolved] = entry
        if reference["role"] not in entry["roles"]:
            entry["roles"].append(reference["role"])
    for resolved in direct_model_paths:
        if resolved is None:
            continue
        entry = files.get(resolved)
        if entry is None:
            entry = files[resolved] = {
                "kind": "model",
                "format": Path(resolved).suffix.lower().lstrip("."),
                "sha256": hash_file(resolved)[0],
                "bytes": os.path.getsize(resolved),
                "summary": None,
                "roles": [],
            }
        summary = entry["summary"]
        if summary is None and entry["kind"] == "model":
            try:
                summary = summarize_model_asset(resolved)
                entry["summary"] = summary
            except (OSError, ValueError, KeyError, struct.error,
                    json.JSONDecodeError):
                summary = None
    models = []
    for index, entry in enumerate(model_entries):
        if not isinstance(entry, dict):
            continue
        resolved = direct_model_paths[index] if index < len(
            direct_model_paths) else None
        file_entry = files.get(resolved) if resolved else None
        summary = file_entry.get("summary") if file_entry else None
        params = entry.get("params") if isinstance(entry.get("params"),
                                                    dict) else {}
        raw_instances = params.get("instanceCount", 0)
        instances = (int(raw_instances)
                     if isinstance(raw_instances, int)
                     and not isinstance(raw_instances, bool)
                     and raw_instances > 1 else 1)
        models.append({
            "index": index,
            "asset_sha256": file_entry["sha256"] if file_entry else None,
            "format": file_entry["format"] if file_entry else None,
            "instances": instances,
            "triangles": summary.get("triangles") if summary else None,
            "vertices": summary.get("vertices") if summary else None,
            "meshes": summary.get("meshes") if summary else None,
            "light_definitions": summary.get("light_definitions")
            if summary else None,
            "directional_lights": summary.get("directional_lights", 0)
            if summary else 0,
            "point_lights": summary.get("point_lights", 0)
            if summary else 0,
            "spot_lights": summary.get("spot_lights", 0)
            if summary else 0,
            "has_uv2": summary.get("has_uv2") if summary else None,
            "static_lightmap_configured": bool(
                params.get("hasLightmap") and isinstance(
                    params.get("lightmapID"), int)
                and not isinstance(params.get("lightmapID"), bool)
                and params.get("lightmapID") >= 0),
            "has_animations": summary.get("has_animations")
            if summary else None,
            "has_skins": summary.get("has_skins") if summary else None,
        })
    geometry_complete = all(
        model["triangles"] is not None for model in models)
    triangles = (sum((model["triangles"] or 0) * model["instances"]
                     for model in models) if geometry_complete else None)
    vertices = (sum((model["vertices"] or 0) * model["instances"]
                    for model in models) if geometry_complete else None)
    meshes = (sum((model["meshes"] or 0) * model["instances"]
                  for model in models) if geometry_complete else None)
    total_primitives = 0
    uv2_primitives = 0
    for resolved in direct_model_paths:
        entry = files.get(resolved) if resolved else None
        summary = entry.get("summary") if entry else None
        if not summary:
            continue
        total_primitives += summary.get("primitives", 0)
        uv2_primitives += summary.get("uv2_primitives", 0)
    light_defs = sum(model["light_definitions"] or 0
                     for model in models)
    lights = body.get("lights") if isinstance(body.get("lights"), list) else []
    cameras = body.get("cameras") if isinstance(body.get("cameras"),
                                                list) else []
    textures = body.get("textures") if isinstance(body.get("textures"),
                                                  list) else []
    asset_entries = []
    for resolved in sorted(files, key=lambda item: (
            files[item]["sha256"], files[item]["bytes"], item)):
        entry = files[resolved]
        asset_entries.append({
            "kind": entry["kind"],
            "format": entry["format"],
            "sha256": entry["sha256"],
            "bytes": entry["bytes"],
            "summary": entry["summary"] if entry["kind"] == "model"
            else None,
        })
    manifest_digest = hashlib.sha256(json.dumps(
        [(entry["sha256"], entry["bytes"], entry["kind"])
         for entry in asset_entries], separators=(",", ":")).encode(
             "utf-8")).hexdigest()
    stats = {
        "models": len(model_entries),
        "unique_model_assets": len({
            entry["sha256"] for entry in asset_entries
            if entry["kind"] == "model"}),
        "meshes": meshes,
        "triangles": triangles,
        "vertices": vertices,
        "geometry_complete": geometry_complete,
        "lights": len(lights),
        "cameras": len(cameras),
        "textures": len(textures),
        "decals": len(body.get("decals", [])) if isinstance(
            body.get("decals"), list) else 0,
        "emitters": len(body.get("particles", {}).get("emitters", []))
        if isinstance(body.get("particles"), dict)
        and isinstance(body.get("particles", {}).get("emitters"), list)
        else 0,
        "glb_light_definitions": light_defs,
        "directional_lights": sum(
            model["directional_lights"] for model in models),
        "point_lights": sum(model["point_lights"] for model in models),
        "spot_lights": sum(model["spot_lights"] for model in models),
        "uv2_coverage": {
            "primitives": total_primitives,
            "with_uv2": uv2_primitives,
            "all_uv2": total_primitives > 0
            and uv2_primitives == total_primitives,
        },
        "static_lightmap_configured_models": sum(
            1 for model in models if model["static_lightmap_configured"]),
        "asset_count": len(asset_entries),
        "asset_bytes": sum(entry["bytes"] for entry in asset_entries),
        "asset_manifest_sha256": manifest_digest,
        "assets": asset_entries,
        "models_detail": models,
        "missing_assets": [{
            "role": item["role"], "kind": item["kind"],
            "extension": item["extension"],
        } for item in missing],
        "missing_asset_count": len(missing),
    }
    return stats, missing


def _normalize_camera_view(view):
    if not isinstance(view, dict):
        return None
    position = view.get("position")
    target = view.get("target")
    up = view.get("up")
    for vector in (position, target, up):
        if vector is None:
            continue
        if (not isinstance(vector, list) or len(vector) < 3
                or not all(_finite_number(value) for value in vector[:3])):
            return None
    if position is None or target is None:
        return None
    fovy = view.get("fovy")
    if fovy is not None and (not _finite_number(fovy) or fovy <= 0.0):
        return None
    projection = view.get("projection")
    if projection is not None and (isinstance(projection, bool)
                                   or not isinstance(projection, int)):
        return None
    return copy.deepcopy(view)


def _camera_key(view):
    if view is None:
        return None
    return json.dumps({
        key: view.get(key) for key in (
            "position", "target", "up", "fovy", "projection")
    }, sort_keys=True)


def extract_views(document):
    body, _is_v2, _header = preset_parts(document)
    entries = []
    cameras = body.get("cameras")
    if isinstance(cameras, list):
        for index, entry in enumerate(cameras):
            if not isinstance(entry, dict):
                continue
            view = _normalize_camera_view(entry.get("view"))
            if view is None:
                continue
            label = entry.get("name")
            if not isinstance(label, str) or not label.strip():
                label = "camera-%d" % index
            entries.append({"label": str(label).strip(), "camera": view,
                            "source": "cameras[%d]" % index})
    default_view = _normalize_camera_view(body.get("camera"))
    if default_view is not None:
        key = _camera_key(default_view)
        if not any(_camera_key(entry["camera"]) == key for entry in entries):
            entries.insert(0, {"label": "default", "camera": default_view,
                               "source": "camera"})
    if not entries:
        entries.append({"label": "engine-default", "camera": None,
                        "source": "none"})
    used = {}
    for entry in entries:
        base = _safe_label(entry["label"], "view")
        count = used.get(base, 0) + 1
        used[base] = count
        entry["label"] = base if count == 1 else "%s-%d" % (base, count)
        entry["file_label"] = _safe_label(entry["label"], "view")
    return entries


def apply_profile(document, profile, asset_root, view):
    if profile not in PROFILE_OVERRIDES:
        raise RuntimeError("unknown profile: %s" % profile)
    body, is_v2, header = preset_parts(document)
    body_copy = copy.deepcopy(body)
    state = body_copy.get("state")
    if not isinstance(state, dict):
        state = {}
        body_copy["state"] = state
    state.update(copy.deepcopy(PROFILE_OVERRIDES[profile]))
    camera = view.get("camera") if isinstance(view, dict) else None
    if camera is not None:
        body_copy["camera"] = copy.deepcopy(camera)
    if is_v2:
        variant = copy.deepcopy(document)
        variant["body"] = body_copy
        variant_header = variant.get("header")
        if not isinstance(variant_header, dict):
            variant_header = {}
            variant["header"] = variant_header
        variant_header["assetRoot"] = asset_root
        return variant
    variant_header = {
        "name": body_copy.get("name") if isinstance(
            body_copy.get("name"), str) else "",
        "description": body_copy.get("description") if isinstance(
            body_copy.get("description"), str) else "",
        "assetRoot": asset_root,
    }
    return {
        "format": "gx.preset",
        "version": 2,
        "header": variant_header,
        "body": body_copy,
    }


def write_variant(document, profile, asset_root, view, path):
    variant = apply_profile(document, profile, asset_root, view)
    path = Path(path)
    if len(str(path.resolve())) >= 256:
        raise RuntimeError(
            "scratch variant path exceeds editor 255-byte limit: %s" % path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(variant, separators=(",", ":")) + "\n",
                    encoding="utf-8")
    return variant


def read_preset_spec(item, index):
    label, raw_path = split_preset_arg(item)
    label = _safe_label(label, "workload_%d" % index)
    source_path = resolve_preset_file(raw_path)
    data = Path(source_path).read_bytes()
    try:
        document = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise RuntimeError("preset is not valid UTF-8 JSON: %s" % error)
    if not isinstance(document, dict):
        raise RuntimeError("preset root must be a JSON object")
    body, is_v2, _header = preset_parts(document)
    model_entries = body.get("models")
    model_count = len(model_entries) if isinstance(model_entries, list) else 0
    asset_root = infer_asset_root(document, source_path)
    stats, missing = collect_map_stats(body, asset_root)
    if missing:
        roles = ", ".join(
            "%s (%s)" % (item["role"], item["kind"]) for item in missing[:4])
        if len(missing) > 4:
            roles += ", ... (%d total)" % len(missing)
        raise RuntimeError(
            "preset %s has missing referenced asset(s): %s" % (
                label, roles))
    views = extract_views(document)
    return {
        "label": label,
        "source_path": source_path,
        "preset_sha256": hashlib.sha256(data).hexdigest(),
        "preset_bytes": len(data),
        "format": "v2" if is_v2 else "v1",
        "document": document,
        "asset_root": asset_root,
        "map_stats": stats,
        "model_entries": model_count,
        "views": views,
    }


def parse_preset_specs(items):
    specs = []
    labels = set()
    for index, item in enumerate(items):
        spec = read_preset_spec(item, index)
        if spec["label"] in labels:
            raise RuntimeError("duplicate preset label: %s" % spec["label"])
        labels.add(spec["label"])
        specs.append(spec)
    return specs


def parse_positive_int(value, name):
    if (isinstance(value, bool) or not isinstance(value, int) or value <= 0):
        raise RuntimeError("%s must be a positive integer" % name)
    return value


def validate_arguments(args):
    if not getattr(args, "preset", None):
        raise RuntimeError("at least one --preset LABEL=PATH is required")
    profiles = parse_profiles(args.profiles)
    resolutions = parse_resolutions(args.resolutions)
    if (isinstance(args.warmup, bool) or args.warmup < CLOSE_AT_FRAME):
        raise RuntimeError(
            "--warmup must be >= %d so the editor closes before measurement"
            % CLOSE_AT_FRAME)
    parse_positive_int(args.frames, "frames")
    parse_positive_int(args.repeats, "repeats")
    if not _finite_number(args.timeout) or args.timeout <= 0.0:
        raise RuntimeError("timeout must be finite and positive")
    if not _finite_number(args.budget_fps) or args.budget_fps <= 0.0:
        raise RuntimeError("budget-fps must be finite and positive")
    if (not _finite_number(args.simulation_fps)
            or args.simulation_fps <= 0.0):
        raise RuntimeError("simulation-fps must be finite and positive")
    if args.budget_percentile not in PERCENTILE_KEYS:
        raise RuntimeError("budget-percentile must be p50, p95 or p99")
    if args.budget_stream not in ("bottleneck", "cpu", "gpu"):
        raise RuntimeError("budget-stream must be bottleneck, cpu or gpu")
    if isinstance(args.seed, bool) or not isinstance(args.seed, int):
        raise RuntimeError("seed must be an integer")
    ladder = None
    if args.search_resolution:
        minimum = parse_resolution_token(args.search_min)
        maximum = parse_resolution_token(args.search_max)
        parse_positive_int(args.search_step, "search-step")
        ladder = build_search_ladder(minimum, maximum, args.search_step)
    if args.run:
        binary = Path(args.binary).expanduser().resolve()
        if not binary.is_file() or not os.access(str(binary), os.X_OK):
            raise RuntimeError(
                "missing executable benchmark binary: %s "
                "(build with 'make release')" % binary)
    return profiles, resolutions, ladder


def build_search_ladder_from_args(args):
    return build_search_ladder(
        parse_resolution_token(args.search_min),
        parse_resolution_token(args.search_max), args.search_step)


def build_engine_environment(variant_path, cpu_path, gpu_path,
                             settings_path, shader_cache, args,
                             resolution):
    width, height = resolution
    total_frames = args.warmup + args.frames + bench.GPU_DRAIN_FRAMES
    environment = dict(audit.scene_env({
        "GX_SHADER_CACHE_DIR": str(shader_cache),
        "GX_AUDIT_WINDOW": "hidden",
        "GX_NO_SETTINGS_SAVE": "1",
        "GX_SETTINGS_PATH": str(settings_path),
        "GX_GFX_PRESET_LOAD": str(variant_path),
        "GX_FIXED_DT": "%.12f" % (1.0 / args.simulation_fps),
        "GX_BENCHMARK_CPU_CSV": str(cpu_path),
        "GX_BENCHMARK_UNCAPPED": "1",
        "GX_BENCHMARK_NO_FLUSH": "1",
        "GX_TOOLS_CLOSE_AT": str(CLOSE_AT_FRAME),
        "GX_T_HUD": "0",
        "GX_FRAMES": str(total_frames),
        "GX_WINDOW_TRACE": "1",
        "GX_RT_MEMORY": "1",
        "GX_HW_REPORT": "1",
        "GX_GFX_CAPACITY_AUDIT": "1",
    }, clean=True))
    environment.pop("GX_AUDIT_ONSCREEN", None)
    environment["GX_AUDIT_WINDOW"] = "hidden"
    environment["GX_GFX_PRESET_LOAD"] = str(variant_path)
    environment["GX_BENCHMARK_CPU_CSV"] = str(cpu_path)
    environment["GX_FIXED_DT"] = "%.12f" % (1.0 / args.simulation_fps)
    environment["GX_TOOLS_CLOSE_AT"] = str(CLOSE_AT_FRAME)
    environment["GX_FRAMES"] = str(total_frames)
    return environment


def build_engine_command(binary, gpu_path, args, resolution):
    width, height = resolution
    return [
        str(binary),
        "--gfx",
        "--gfx-editor",
        "--seed", str(args.seed),
        "--screenWidth", str(WINDOW_WIDTH),
        "--screenHeight", str(WINDOW_HEIGHT),
        "--virtualWidth", str(width),
        "--virtualHeight", str(height),
        "--gfx-profile=" + str(gpu_path),
    ]


def _sample_rss_bytes(pid):
    try:
        with open("/proc/%d/status" % pid, "r", encoding="utf-8") as stream:
            for line in stream:
                if line.startswith("VmRSS:"):
                    parts = line.split()
                    if len(parts) >= 2:
                        return int(parts[1]) * 1024
    except (OSError, ValueError):
        return None
    return None


def run_engine(binary, environment, command, log_path, timeout):
    log_path.parent.mkdir(parents=True, exist_ok=True)
    peak_rss = None
    rss_samples = 0
    started = time.perf_counter()
    deadline = started + timeout
    with open(log_path, "w", encoding="utf-8", errors="replace") as log:
        process = subprocess.Popen(
            command, cwd=str(audit.ROOT), env=environment,
            stdout=log, stderr=subprocess.STDOUT)
        while process.poll() is None:
            sample = _sample_rss_bytes(process.pid)
            if sample is not None:
                rss_samples += 1
                peak_rss = sample if peak_rss is None else max(peak_rss, sample)
            if time.perf_counter() >= deadline:
                process.kill()
                process.wait()
                log.flush()
                raise CaptureError("engine timed out after %.1f s" % timeout)
            time.sleep(0.05)
        returncode = process.returncode
    wall_seconds = time.perf_counter() - started
    return {
        "returncode": returncode,
        "wall_seconds": wall_seconds,
        "peak_rss_bytes": peak_rss,
        "rss_samples": rss_samples,
    }


def read_cpu_rows(path):
    rows = {}
    with open(path, newline="", encoding="utf-8") as stream:
        reader = None
        for line in stream:
            line = line.strip()
            if not line:
                continue
            if reader is None:
                if line == "frame,cpu_ms":
                    reader = True
                continue
            parts = line.split(",")
            if len(parts) < 2:
                raise RuntimeError("malformed CPU row")
            try:
                frame = int(parts[0])
                value = float(parts[1])
            except ValueError as error:
                raise RuntimeError("invalid CPU row") from error
            if frame in rows or not math.isfinite(value) or value < 0.0:
                raise RuntimeError("duplicate CPU frame or invalid CPU timing")
            rows[frame] = value
    return rows


def read_log_time(line):
    match = LOG_TIME_RE.match(line)
    if not match:
        return None
    hour, minute, second = (int(match.group(1)), int(match.group(2)),
                            int(match.group(3)))
    fraction = match.group(4) or ""
    nanoseconds = int((fraction + "000000000")[:9]) if fraction else 0
    return hour * 3600 + minute * 60 + second + nanoseconds / 1e9


def parse_capture_log(log_text, variant_path, asset_root, resolution,
                      args, expected_models):
    clean = audit.strip_ansi(log_text or "")
    lines = clean.splitlines()
    width, height = resolution
    load_matches = list(LOG_PRESET_LOAD_RE.finditer(clean))
    if len(load_matches) != 1:
        raise CaptureError(
            "expected 1 preset load marker, found %d" % len(load_matches))
    load_match = load_matches[0]
    logged_path = load_match.group(1).strip()
    if os.path.realpath(logged_path) != os.path.realpath(str(variant_path)):
        raise CaptureError("preset load marker path mismatch")
    schema_matches = list(LOG_PRESET_SCHEMA_RE.finditer(clean))
    if len(schema_matches) != 1:
        raise CaptureError(
            "expected 1 preset schema marker, found %d" % len(schema_matches))
    schema, root_text, comments = schema_matches[0].groups()
    if schema != "v2":
        raise CaptureError("scratch variant did not load as v2")
    if os.path.realpath(root_text.strip()) != os.path.realpath(asset_root):
        raise CaptureError("preset asset root mismatch")
    loaded_count = clean.count("GFX_PRESET: Preset loaded")
    if loaded_count != 1:
        raise CaptureError(
            "expected 1 'Preset loaded' marker, found %d" % loaded_count)
    load_line_index = clean[:load_match.start()].count("\n")
    post_lines = lines[load_line_index:]
    post_text = "\n".join(post_lines)
    for pattern in FAILURE_PATTERNS:
        if pattern in post_text:
            raise CaptureError("engine reported failure marker: %s" % pattern)
    close_matches = list(LOG_EDITOR_CLOSE_RE.finditer(clean))
    if len(close_matches) != 1:
        raise CaptureError(
            "expected 1 editor close marker, found %d" % len(close_matches))
    close_frame = int(close_matches[0].group(1))
    if close_frame > args.warmup:
        raise CaptureError(
            "editor closed at frame %d after warmup %d" % (
                close_frame, args.warmup))
    window_matches = list(LOG_WINDOW_RE.finditer(clean))
    if not window_matches:
        raise CaptureError("window/render extent trace missing")
    virtual_w, virtual_h, window_w, window_h, render_w, render_h, filt = (
        int(value) for value in window_matches[-1].groups())
    if (virtual_w, virtual_h) != (width, height) or (
            render_w, render_h) != (width, height):
        raise CaptureError(
            "effective render extent %dx%d (virtual %dx%d) != requested %dx%d"
            % (render_w, render_h, virtual_w, virtual_h, width, height))
    capacity_matches = list(LOG_CAPACITY_RE.finditer(clean))
    capacity_audit = None
    if len(capacity_matches) > 1:
        raise CaptureError("capacity audit trace repeated")
    if capacity_matches:
        (frame_text, preset_text, models, registered, lights, active,
         planar) = capacity_matches[0].groups()
        frame = int(frame_text)
        if os.path.realpath(preset_text.strip()) != os.path.realpath(
                str(variant_path)):
            raise CaptureError("capacity audit preset path mismatch")
        if frame > args.warmup:
            raise CaptureError(
                "capacity audit frame %d is after warmup %d" % (
                    frame, args.warmup))
        if int(models) != int(registered):
            raise CaptureError(
                "partial model load: %s of %s loaded" % (registered, models))
        capacity_audit = {
            "frame": frame,
            "models": int(models),
            "loaded": int(registered),
            "lights": int(lights),
            "active_lights": int(active),
            "planar": int(planar),
        }
    model_loads = [int(match.group(1))
                   for match in LOG_MODEL_LOADED_RE.finditer(post_text)]
    async_completed = len(LOG_ASYNC_DONE_RE.findall(post_text))
    loaded_models = len(model_loads) + async_completed
    if loaded_models != expected_models:
        raise CaptureError(
            "loaded model events %d != preset model entries %d" % (
                loaded_models, expected_models))
    time_load = read_log_time(lines[load_line_index]) if load_line_index < len(
        lines) else None
    end_index = None
    for index in range(load_line_index, len(lines)):
        if "GFX_PRESET: Preset loaded" in lines[index]:
            end_index = index
            break
    time_end = read_log_time(lines[end_index]) if end_index is not None else None
    load_interval_ms = None
    if time_load is not None and time_end is not None:
        delta = time_end - time_load
        if delta < 0.0:
            if delta > -2.0:
                delta = None
            else:
                delta += 86400.0
        if delta is not None:
            load_interval_ms = delta * 1000.0
    rt_allocations = []
    for match in LOG_RT_MEMORY_RE.finditer(clean):
        added_mb, map_w, map_h, fmt, depth, total_mb = match.groups()
        rt_allocations.append({
            "added_bytes": int(round(float(added_mb) * 1024 * 1024)),
            "width": int(map_w),
            "height": int(map_h),
            "format": fmt,
            "depth": int(depth) > 0,
            "total_bytes": int(round(float(total_mb) * 1024 * 1024)),
        })
    memory = {
        "render_target_peak_bytes": max(
            (entry["total_bytes"] for entry in rt_allocations), default=None),
        "render_target_final_logged_bytes": (
            rt_allocations[-1]["total_bytes"] if rt_allocations else None),
        "render_target_allocations": len(rt_allocations),
        "largest_allocation_bytes": max(
            (entry["added_bytes"] for entry in rt_allocations), default=None),
    }
    hardware = None
    hw_first = LOG_HW_FIRST_RE.search(clean)
    hw_gl = LOG_HW_GL_RE.search(clean)
    hw_tier = LOG_HW_TIER_RE.search(clean)
    if hw_first:
        hardware = {
            "vendor": hw_first.group(1),
            "renderer": hw_first.group(2),
            "version": hw_first.group(3),
            "glsl": hw_first.group(4),
        }
        if hw_gl:
            hardware["gl"] = hw_gl.group(1)
            hardware["es"] = bool(int(hw_gl.group(2)))
            hardware["shader"] = int(hw_gl.group(3))
        if hw_tier:
            hardware["tier"] = hw_tier.group(1)
            hardware["tier_reason"] = hw_tier.group(2) or ""
    observations = {
        "pbr_quality_raised": "PBR model requires MEDIUM quality" in post_text,
        "pbr_quality_raise_count": post_text.count(
            "PBR model requires MEDIUM quality"),
        "quality_cascade": None,
        "msaa_change": None,
    }
    for line in post_lines:
        if "qualityPreset=" in line and "cascaded to" in line:
            observations["quality_cascade"] = line.strip()
        if "msaaLevel changed from" in line:
            observations["msaa_change"] = line.strip()
    return {
        "schema": schema,
        "comments": int(comments),
        "asset_root_verified": True,
        "preset_load": {
            "log_interval_ms": load_interval_ms,
            "model_load_events": len(model_loads),
            "model_async_completed": async_completed,
            "model_load_ms_total": sum(model_loads),
            "model_load_ms_max": max(model_loads) if model_loads else None,
            "model_load_ms": model_loads,
        },
        "window": {
            "virtual": [virtual_w, virtual_h],
            "window": [window_w, window_h],
            "render": [render_w, render_h],
            "filter": filt,
        },
        "editor_close_frame": close_frame,
        "memory": memory,
        "hardware": hardware,
        "capacity_audit": capacity_audit,
        "observations": observations,
    }


def _fps_from_ms(value):
    if not _finite_number(value) or value <= 0.0:
        return None
    return 1000.0 / value


def fps_metrics(cpu_stats, gpu_stats, bottleneck_stats):
    def entry(stats):
        if not stats:
            return {"median_fps": None, "low1_fps": None}
        return {
            "median_fps": _fps_from_ms(stats["median_ms"]),
            "low1_fps": _fps_from_ms(stats["p99_ms"]),
        }

    return {
        "cpu": entry(cpu_stats),
        "gpu": entry(gpu_stats),
        "bottleneck": entry(bottleneck_stats),
        "median_fps": entry(bottleneck_stats)["median_fps"],
        "low1_fps": entry(bottleneck_stats)["low1_fps"],
    }


def build_budget(cpu_stats, gpu_stats, bottleneck_stats, budget_ms,
                 percentile, stream):
    key = PERCENTILE_KEYS[percentile]
    streams = {}
    for name, stats in (("cpu", cpu_stats), ("gpu", gpu_stats),
                        ("bottleneck", bottleneck_stats)):
        value = stats.get(key) if stats else None
        streams[name] = {
            "metric_ms": value,
            "pass": (value <= budget_ms) if value is not None else None,
        }
    selected = streams[stream]["metric_ms"]
    pass_value = (selected <= budget_ms) if selected is not None else False
    cpu_value = streams["cpu"]["metric_ms"]
    gpu_value = streams["gpu"]["metric_ms"]
    limiting = "bottleneck"
    if cpu_value is not None and gpu_value is not None:
        if cpu_value > gpu_value:
            limiting = "cpu"
        elif gpu_value > cpu_value:
            limiting = "gpu"
        else:
            limiting = "tie"
    return {
        "stream": stream,
        "percentile": percentile,
        "budget_ms": budget_ms,
        "selected_ms": selected,
        "pass": pass_value,
        "margin_ms": (budget_ms - selected) if selected is not None else None,
        "limiting_stream": limiting,
        "streams": streams,
    }


def summarize_repeat(cpu_values, gpu_values, bottleneck_values,
                     gpu_stages, gpu_identity, loaded, args):
    cpu_stats = bench.statistics(cpu_values)
    gpu_stats = bench.statistics(gpu_values)
    bottleneck_stats = bench.statistics(bottleneck_values)
    stage_stats = {
        name: bench.statistics(values)
        for name, values in gpu_stages.items()
    }
    return {
        "cpu": cpu_stats,
        "gpu": gpu_stats,
        "bottleneck": bottleneck_stats,
        "gpu_stages": stage_stats,
        "gpu_identity": gpu_identity,
        "fps": fps_metrics(cpu_stats, gpu_stats, bottleneck_stats),
    }


def summarize_condition(cpu_values, gpu_values, bottleneck_values,
                        stage_values, repeat_records, load_records,
                        memory_records, args):
    cpu_stats = bench.statistics(cpu_values)
    gpu_stats = bench.statistics(gpu_values)
    bottleneck_stats = bench.statistics(bottleneck_values)
    gpu_stages = {
        name: bench.statistics(values)
        for name, values in stage_values.items()
    }
    budget_ms = 1000.0 / args.budget_fps
    budget = build_budget(cpu_stats, gpu_stats, bottleneck_stats, budget_ms,
                          args.budget_percentile, args.budget_stream)
    first_load = load_records[0] if load_records else None
    first_memory = memory_records[0] if memory_records else None
    atoms = [value for record in load_records
             for value in [record["frame_hitches"]["warmup_max_cpu_ms"]] if
             value is not None]
    return {
        "valid": True,
        "invalid_reason": None,
        "cpu": cpu_stats,
        "gpu": gpu_stats,
        "bottleneck": bottleneck_stats,
        "gpu_stages": gpu_stages,
        "fps": fps_metrics(cpu_stats, gpu_stats, bottleneck_stats),
        "budget": budget,
        "load": first_load["load"] if first_load else None,
        "preset_load": first_load["preset_load"] if first_load else None,
        "memory": first_memory["memory"] if first_memory else None,
        "frame_hitches": first_load["frame_hitches"] if first_load else None,
        "observations": first_load["observations"] if first_load else None,
        "window": first_load["window"] if first_load else None,
        "hardware": first_load["hardware"] if first_load else None,
        "capacity_audit": first_load["capacity_audit"] if first_load else None,
        "warmup_max_cpu_ms": max(atoms) if atoms else None,
        "repeats": repeat_records,
    }


def invalid_condition(resolution, reason, evidence=None):
    return {
        "valid": False,
        "invalid_reason": str(reason),
        "resolution": list(resolution),
        "evidence": evidence or {},
    }


def _relative_evidence(path, output):
    try:
        return str(Path(path).resolve().relative_to(Path(output).resolve()))
    except ValueError:
        return Path(path).name


def measure_condition(workload, view, profile, variant_path,
                      resolution, cache, args, binary, output, work_dir,
                      shader_cache, settings_path):
    key = resolution
    if key in cache:
        return cache[key]
    width, height = resolution
    total_frames = args.warmup + args.frames + bench.GPU_DRAIN_FRAMES
    cpu_values = []
    gpu_values = []
    bottleneck_values = []
    stage_values = {}
    repeat_records = []
    load_records = []
    memory_records = []
    evidence = {}
    failure = None
    for repeat in range(1, args.repeats + 1):
        directory = Path(output) / "raw" / (
            _safe_label(workload["label"]) + "-" +
            workload["preset_sha256"][:8]) / _safe_label(view["label"]) \
            / profile / ("%dx%d" % resolution) / ("repeat-%02d" % repeat)
        directory.mkdir(parents=True, exist_ok=True)
        cpu_path = directory / "cpu.csv"
        gpu_path = directory / "gpu.csv"
        log_path = directory / "run.log"
        for path in (cpu_path, gpu_path, log_path):
            if path.exists():
                path.unlink()
        environment = build_engine_environment(
            variant_path, cpu_path, gpu_path, settings_path, shader_cache,
            args, resolution)
        command = build_engine_command(binary, gpu_path, args, resolution)
        evidence = {
            "cpu_csv": _relative_evidence(cpu_path, output),
            "gpu_csv": _relative_evidence(gpu_path, output),
            "log": _relative_evidence(log_path, output),
        }
        print("  [%s/%s/%s %dx%d] repeat %d/%d" % (
            workload["label"], view["label"], profile, width, height,
            repeat, args.repeats), flush=True)
        try:
            result = run_engine(binary, environment, command, log_path,
                                args.timeout)
            log_text = log_path.read_text(encoding="utf-8", errors="replace")
            if result["returncode"] != 0:
                raise CaptureError(
                    "engine exited %d (see raw log)" % result["returncode"])
            parsed = parse_capture_log(
                log_text, variant_path, workload["asset_root"], resolution,
                args, workload["model_entries"])
            cpu_window = bench.read_cpu_window(
                str(cpu_path), args.warmup, args.frames)
            gpu_window, stages, gpu_identity = bench.read_gpu_profile(
                str(gpu_path), args.warmup, args.frames)
            expected_frames = list(
                range(args.warmup + 1, args.warmup + args.frames + 1))
            if gpu_identity["frame_ids"] != expected_frames:
                raise CaptureError("GPU source frames do not match window")
            if len(cpu_window) != args.frames or len(gpu_window) != args.frames:
                raise CaptureError("timing stream length mismatch")
            bottleneck = [max(cpu, gpu) for cpu, gpu in zip(
                cpu_window, gpu_window)]
            all_cpu = read_cpu_rows(cpu_path)
            warmup_rows = {
                frame: value for frame, value in all_cpu.items()
                if 1 <= frame <= args.warmup
            }
            warmup_max_frame = None
            warmup_max = None
            if warmup_rows:
                warmup_max_frame = max(
                    warmup_rows, key=lambda frame: warmup_rows[frame])
                warmup_max = warmup_rows[warmup_max_frame]
            median_cpu = bench.statistics(cpu_window)["median_ms"]
            hitch_count = sum(1 for value in cpu_window
                              if value > 2.0 * median_cpu)
            load_info = {
                "repeat": repeat,
                "load": {
                    "log_interval_ms": parsed["preset_load"]["log_interval_ms"],
                    "model_load_ms_total": parsed["preset_load"][
                        "model_load_ms_total"],
                    "model_load_ms_max": parsed["preset_load"][
                        "model_load_ms_max"],
                    "model_load_events": parsed["preset_load"][
                        "model_load_events"],
                    "model_async_completed": parsed["preset_load"][
                        "model_async_completed"],
                },
                "preset_load": parsed["preset_load"],
                "frame_hitches": {
                    "load_frame_cpu_ms": all_cpu.get(3),
                    "warmup_max_cpu_ms": warmup_max,
                    "warmup_max_cpu_frame": warmup_max_frame,
                    "measured_over_2x_median": hitch_count,
                },
                "observations": parsed["observations"],
                "window": parsed["window"],
                "hardware": parsed["hardware"],
                "capacity_audit": parsed["capacity_audit"],
            }
            repeat_record = summarize_repeat(
                cpu_window, gpu_window, bottleneck, stages, gpu_identity,
                parsed, args)
            repeat_record.update({
                "repeat": repeat,
                "wall_seconds": result["wall_seconds"],
                "peak_rss_bytes": result["peak_rss_bytes"],
                "rss_samples": result["rss_samples"],
                "preset_load": parsed["preset_load"],
                "window": parsed["window"],
                "editor_close_frame": parsed["editor_close_frame"],
                "capacity_audit": parsed["capacity_audit"],
                "observations": parsed["observations"],
                "load": load_info["load"],
                "frame_hitches": load_info["frame_hitches"],
                "memory": parsed["memory"],
                "evidence": dict(evidence),
            })
            (directory / "repeat.json").write_text(
                json.dumps(repeat_record, indent=2, sort_keys=True) + "\n",
                encoding="utf-8")
        except (CaptureError, OSError, RuntimeError, ValueError,
                subprocess.SubprocessError) as error:
            failure = str(error)
            invalid = invalid_condition(resolution, failure, evidence)
            cache[key] = invalid
            return invalid
        cpu_values.extend(cpu_window)
        gpu_values.extend(gpu_window)
        bottleneck_values.extend(bottleneck)
        for name, values in stages.items():
            stage_values.setdefault(name, []).extend(values)
        repeat_records.append(repeat_record)
        load_records.append({
            "load": load_info["load"],
            "preset_load": load_info["preset_load"],
            "frame_hitches": load_info["frame_hitches"],
            "observations": load_info["observations"],
            "window": load_info["window"],
            "hardware": load_info["hardware"],
            "capacity_audit": load_info["capacity_audit"],
        })
        memory_records.append({"memory": parsed["memory"]})
    condition = summarize_condition(
        cpu_values, gpu_values, bottleneck_values, stage_values,
        repeat_records, load_records, memory_records, args)
    condition["resolution"] = list(resolution)
    condition["requested"] = list(resolution)
    condition["actual_render"] = list(
        load_records[0]["window"]["render"]) if load_records else None
    condition["evidence"] = evidence
    cache[key] = condition
    return condition


def resolution_capacity(ladder, cached, measure, budget_ms, budget_stream,
                        budget_percentile):
    points = {}

    def point_for(index):
        resolution = ladder[index]
        if resolution not in points:
            record = cached.get(resolution)
            if record is None:
                record = measure(resolution)
                cached[resolution] = record
            if not isinstance(record, dict) or not record.get("valid"):
                points[resolution] = {
                    "resolution": list(resolution),
                    "metric_ms": None,
                    "pass": None,
                    "invalid": True,
                }
            else:
                stats = record.get(budget_stream) or {}
                value = stats.get(PERCENTILE_KEYS[budget_percentile])
                if not _finite_number(value) or value < 0.0:
                    points[resolution] = {
                        "resolution": list(resolution),
                        "metric_ms": None,
                        "pass": None,
                        "invalid": True,
                    }
                else:
                    points[resolution] = {
                        "resolution": list(resolution),
                        "metric_ms": value,
                        "pass": value <= budget_ms,
                    }
        return points[resolution]

    def nonmonotonic():
        seen_failure = False
        for resolution in ladder:
            entry = points.get(resolution)
            if not entry or entry["pass"] is None:
                continue
            if entry["pass"] is False:
                seen_failure = True
            elif entry["pass"] is True and seen_failure:
                return True
        return False

    def ordered_points():
        return [points[resolution] for resolution in ladder
                if resolution in points]

    def finish(status, extra=None):
        result = {
            "status": status,
            "budget_stream": budget_stream,
            "budget_percentile": budget_percentile,
            "budget_ms": budget_ms,
            "assumption": "monotonic frame time over the measured aspect ladder",
            "ladder_min": list(ladder[0]),
            "ladder_max": list(ladder[-1]),
            "invalid_points": sum(
                1 for entry in points.values() if entry.get("invalid")),
            "points": ordered_points(),
        }
        if extra:
            result.update(extra)
        return result

    n = len(ladder)
    for index in range(n):
        if ladder[index] in cached:
            point_for(index)
    first = point_for(0)
    last = point_for(n - 1)
    if first.get("invalid") or last.get("invalid"):
        return finish("inconclusive", {
            "reason": "search endpoint capture invalid",
        })
    if nonmonotonic():
        ordered = ordered_points()
        passing = [entry for entry in ordered if entry["pass"] is True]
        failing = [entry for entry in ordered if entry["pass"] is False]
        return finish("nonmonotonic", {
            "highest_pass": passing[-1] if passing else None,
            "first_fail": failing[0] if failing else None,
            "reason": "measured points have a later pass after a failure",
        })
    measured = ordered_points()
    if not any(entry["pass"] is True for entry in measured):
        return finish("below-first", {
            "highest_pass": None,
            "first_fail": next(
                (entry for entry in measured if entry["pass"] is False),
                None),
        })
    if last["pass"] is True:
        if all(entry["pass"] is True for entry in measured):
            return finish("capped", {
                "highest_pass": last,
                "first_fail": None,
                "tested_max": list(ladder[-1]),
            })
    if first["pass"] is False:
        return finish("nonmonotonic", {
            "highest_pass": next(
                (entry for entry in measured if entry["pass"] is True), None),
            "first_fail": first,
        })
    pass_index = max(
        index for index in range(n)
        if ladder[index] in points and points[ladder[index]]["pass"] is True)
    fail_indices = [index for index in range(n)
                    if ladder[index] in points
                    and points[ladder[index]]["pass"] is False]
    if not fail_indices:
        return finish("inconclusive", {
            "reason": "no failing point despite maximum failing sanity check",
        })
    fail_index = min(fail_indices)
    if fail_index <= pass_index:
        if nonmonotonic():
            return finish("nonmonotonic", {
                "highest_pass": points[ladder[pass_index]],
                "first_fail": points[ladder[fail_index]],
            })
        return finish("inconclusive", {
            "reason": "could not bracket a passing and failing point",
        })
    while fail_index - pass_index > 1:
        middle = (pass_index + fail_index) // 2
        entry = point_for(middle)
        if entry.get("invalid"):
            return finish("inconclusive", {
                "reason": "search capture invalid at %dx%d" % ladder[middle],
                "highest_pass": points[ladder[pass_index]],
                "first_fail": points[ladder[fail_index]],
            })
        if nonmonotonic():
            ordered = ordered_points()
            passing = [item for item in ordered if item["pass"] is True]
            failing = [item for item in ordered if item["pass"] is False]
            return finish("nonmonotonic", {
                "highest_pass": passing[-1] if passing else None,
                "first_fail": failing[0] if failing else None,
            })
        if entry["pass"] is True:
            pass_index = middle
        else:
            fail_index = middle
    return finish("bracketed", {
        "highest_pass": points[ladder[pass_index]],
        "first_fail": points[ladder[fail_index]],
    })


def host_information():
    cpu_model = ""
    total_ram = None
    try:
        with open("/proc/cpuinfo", "r", encoding="utf-8") as stream:
            for line in stream:
                if line.lower().startswith("model name"):
                    cpu_model = line.split(":", 1)[1].strip()
                    break
    except OSError:
        pass
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as stream:
            for line in stream:
                if line.startswith("MemTotal:"):
                    total_ram = int(line.split()[1]) * 1024
                    break
    except (OSError, ValueError, IndexError):
        pass
    return {
        "os": platform.system(),
        "kernel": platform.release(),
        "architecture": platform.machine(),
        "cpu_model": cpu_model or None,
        "memory_total_bytes": total_ram,
    }


def git_information():
    try:
        revision = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=str(audit.ROOT),
            capture_output=True, text=True, timeout=10)
        status = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"],
            cwd=str(audit.ROOT), capture_output=True, text=True, timeout=10)
        return {
            "revision": revision.stdout.strip()
            if revision.returncode == 0 else None,
            "dirty_tracked": bool(status.stdout.strip())
            if status.returncode == 0 else None,
        }
    except (OSError, subprocess.SubprocessError):
        return {"revision": None, "dirty_tracked": None}


def binary_information(path, include_hash=True):
    path = Path(path).expanduser().resolve()
    info = {"name": path.name}
    if path.is_file():
        info["bytes"] = path.stat().st_size
        if include_hash:
            info["sha256"] = hash_file(path)[0]
    else:
        info["bytes"] = None
        info["sha256"] = None
    return info


def make_plan(args, specs, profiles, resolutions, ladder):
    lines = ["GFX-PERFORMANCE-AUDIT: PLAN (advisory; pass --run to execute)"]
    lines.append("  binary: %s" % Path(args.binary).expanduser().resolve())
    lines.append("  profiles: %s" % ", ".join(profiles))
    lines.append("  standard resolutions: %s" % ", ".join(
        "%dx%d" % resolution for resolution in resolutions))
    if args.search_resolution:
        lines.append("  resolution search: %dx%d..%dx%d step %d (%d ladder points)" % (
            ladder[0][0], ladder[0][1], ladder[-1][0], ladder[-1][1],
            args.search_step, len(ladder)))
    else:
        lines.append("  resolution search: disabled")
    lines.append("  budget: %.3f ms (%s %s <= %.3f fps)" % (
        1000.0 / args.budget_fps, args.budget_percentile,
        args.budget_stream, args.budget_fps))
    lines.append("  timing: warmup=%d frames=%d repeats=%d simulation_fps=%.3f seed=%d" % (
        args.warmup, args.frames, args.repeats, args.simulation_fps,
        args.seed))
    total_frames = args.warmup + args.frames + bench.GPU_DRAIN_FRAMES
    standard_count = 0
    search_extra_max = 0
    for spec in specs:
        views = parse_views(args.views, spec["views"])
        lines.append("  workload %s: preset_sha256=%s format=%s models=%d triangles=%s lights=%d assets=%d bytes=%d" % (
            spec["label"], spec["preset_sha256"][:16], spec["format"],
            spec["map_stats"]["models"], spec["map_stats"]["triangles"],
            spec["map_stats"]["lights"], spec["map_stats"]["asset_count"],
            spec["map_stats"]["asset_bytes"]))
        lines.append("    views: %s" % ", ".join(entry["label"] for entry in views))
        standard_count += len(views) * len(profiles) * len(resolutions)
        if args.search_resolution:
            #ai: endpoints plus standard resolutions on the ladder may be
            #   cached; a conservative upper bound is one measure per ladder
            #   point per profile/view.
            search_extra_max += len(views) * len(profiles) * len(ladder)
    lines.append("  planned captures: %d standard + up to %d search = <= %d" % (
        standard_count, search_extra_max, standard_count + search_extra_max))
    lines.append("  total engine frames: <= %d (each capture %d frames)" % (
        (standard_count + search_extra_max) * args.repeats * total_frames,
        total_frames))
    lines.append("  note: reports redact external preset paths; raw logs "
                 "remain local under the output directory")
    return "\n".join(lines)


def build_report(args, specs, profiles, resolutions, ladder, runs, binary):
    report = {
        "schema": SCHEMA,
        "advisory": True,
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "protocol": {
            "profile_definition": PROFILE_DEFINITION,
            "binary": binary_information(binary),
            "git": git_information(),
            "resolution_mode": "virtual-target-hidden-window",
            "window": [WINDOW_WIDTH, WINDOW_HEIGHT],
            "resolution_search": {
                "enabled": bool(args.search_resolution),
                "ladder": [[width, height] for width, height in ladder]
                if ladder else [],
                "min": args.search_min if args.search_resolution else None,
                "max": args.search_max if args.search_resolution else None,
                "step": args.search_step if args.search_resolution else None,
            },
            "budget": {
                "fps": args.budget_fps,
                "ms": 1000.0 / args.budget_fps,
                "percentile": args.budget_percentile,
                "stream": args.budget_stream,
            },
            "simulation_fps": args.simulation_fps,
            "fixed_dt": 1.0 / args.simulation_fps,
            "warmup_frames": args.warmup,
            "measured_frames": args.frames,
            "repeats": args.repeats,
            "gpu_drain_frames": bench.GPU_DRAIN_FRAMES,
            "seed": args.seed,
            "timeout_seconds": args.timeout,
            "editor_close_frame": CLOSE_AT_FRAME,
            "settings": "private missing settings path",
            "shader_cache": "private run-local directory",
            "environment_contract": [
                "GX_AUDIT_WINDOW=hidden", "GX_NO_SETTINGS_SAVE=1",
                "GX_BENCHMARK_UNCAPPED=1", "GX_BENCHMARK_NO_FLUSH=1",
                "GX_FIXED_DT=1/simulation_fps", "GX_TOOLS_CLOSE_AT=8",
                "GX_T_HUD=0", "GX_RT_MEMORY=1", "GX_WINDOW_TRACE=1",
                "GX_HW_REPORT=1", "GX_GFX_PRESET_LOAD=<scratch-v2-variant>",
            ],
        },
        "host": host_information(),
        "workloads": [],
        "summary": [],
        "limits": [
            "Advisory local timing report; not a gate, certificate or "
            "cross-driver guarantee.",
            "Prepared static map dynamic preview: prepared GLB/GLTF rendered "
            "through the GFX pipeline, not BSP/PVS, Source entity/shader "
            "runtime or Source visual parity.",
            "Median FPS and 1% low are throughput equivalents from measured "
            "frame times, with bottleneck=max(cpu_ms,gpu_ms); they are not "
            "displayed/vsync FPS.",
            "Resolution sweep measures virtual scene render targets while a "
            "hidden native window remains at %dx%d; visible full-size-window "
            "presentation can differ." % (WINDOW_WIDTH, WINDOW_HEIGHT),
            "Maximal is a synthetic compatible high-cost effect stack; "
            "minimal disables optional effects while preserving authored "
            "geometry and content flags. PBR presets may be auto-raised to "
            "MEDIUM by the engine in the minimal profile.",
            "Render-target memory is structural tracking from RT_MEMORY log "
            "records, not total GPU VRAM; process RSS is sampled peak; GPU "
            "memory usage is not measured.",
            "Raw logs under raw/ may contain local asset paths; share "
            "report.json/report.md only after review.",
        ],
    }
    hardware_first = None
    all_valid = True
    invalid_search = 0
    standard_set = {tuple(resolution) for resolution in resolutions}
    for spec, run in zip(specs, runs):
        workload_entry = {
            "label": spec["label"],
            "preset_sha256": spec["preset_sha256"],
            "preset_bytes": spec["preset_bytes"],
            "format": spec["format"],
            "contract": "prepared-static-glb-dynamic-preview",
            "map_stats": spec["map_stats"],
            "views": [],
        }
        for view in run["views"]:
            view_entry = {
                "label": view["label"],
                "source": view["source"],
                "camera": view["camera"],
                "profiles": [],
            }
            for profile in run["profiles"][view["label"]]:
                profile_entry = {
                    "name": profile["name"],
                    "profile_definition": PROFILE_DEFINITION,
                    "state_overrides": copy.deepcopy(
                        PROFILE_OVERRIDES[profile["name"]]),
                    "resolution_results": [],
                    "resolution_capacity": None,
                }
                for resolution in resolutions:
                    condition = profile["conditions"].get(resolution)
                    if condition is None:
                        condition = invalid_condition(
                            resolution, "capture was not executed")
                    record = copy.deepcopy(condition)
                    if record.get("valid"):
                        record["requested"] = list(resolution)
                        if hardware_first is None and record.get("hardware"):
                            hardware_first = copy.deepcopy(
                                record.get("hardware"))
                        report["summary"].append({
                            "workload": spec["label"],
                            "view": view["label"],
                            "profile": profile["name"],
                            "resolution": list(resolution),
                            "valid": True,
                            "median_fps": record["fps"]["median_fps"],
                            "low1_fps": record["fps"]["low1_fps"],
                            "cpu_p50_ms": record["cpu"]["median_ms"],
                            "cpu_p95_ms": record["cpu"]["p95_ms"],
                            "cpu_p99_ms": record["cpu"]["p99_ms"],
                            "gpu_p50_ms": record["gpu"]["median_ms"],
                            "gpu_p95_ms": record["gpu"]["p95_ms"],
                            "gpu_p99_ms": record["gpu"]["p99_ms"],
                            "bottleneck_p50_ms": record["bottleneck"][
                                "median_ms"],
                            "bottleneck_p99_ms": record["bottleneck"]["p99_ms"],
                            "budget_pass": record["budget"]["pass"],
                            "budget_selected_ms": record["budget"][
                                "selected_ms"],
                        })
                    else:
                        all_valid = False
                        report["summary"].append({
                            "workload": spec["label"],
                            "view": view["label"],
                            "profile": profile["name"],
                            "resolution": list(resolution),
                            "valid": False,
                            "invalid_reason": record.get("invalid_reason"),
                        })
                    profile_entry["resolution_results"].append({
                        "resolution": list(resolution),
                        **{key: value for key, value in record.items()
                           if key not in ("resolution",)},
                    })
                profile_entry["resolution_capacity"] = profile["capacities"].get(
                    profile["name"])
                capacity = profile_entry["resolution_capacity"] or {}
                invalid_search += sum(
                    1 for point in capacity.get("points", [])
                    if point.get("invalid")
                    and tuple(point["resolution"]) not in standard_set)
                view_entry["profiles"].append(profile_entry)
            workload_entry["views"].append(view_entry)
        report["workloads"].append(workload_entry)
    if hardware_first is not None:
        report["host"]["gpu"] = hardware_first
    standard_invalid = sum(
        1 for item in report["summary"] if not item.get("valid"))
    report["all_captures_valid"] = all_valid and invalid_search == 0
    report["invalid_search_capture_count"] = invalid_search
    report["invalid_capture_count"] = standard_invalid + invalid_search
    return report


def _ms_text(value):
    return "n/a" if value is None else "%.3f" % value


def _fps_text(value):
    return "n/a" if value is None else "%.1f" % value


def render_markdown(report):
    protocol = report["protocol"]
    host = report["host"]
    lines = [
        "# gX GFX performance audit",
        "",
        "Advisory local timing report — not a gate or certificate.",
        "Prepared static map **dynamic preview** (not BSP/PVS or Source "
        "visual parity).",
        "",
        "## Protocol",
        "",
        "- Binary: `%s` sha256 `%s`" % (
            protocol["binary"].get("name"),
            (protocol["binary"].get("sha256") or "n/a")[:16]),
        "- Host: %s %s; CPU %s; GPU %s (%s)" % (
            host.get("os"), host.get("kernel"), host.get("cpu_model") or "n/a",
            (host.get("gpu") or {}).get("renderer", "n/a"),
            (host.get("gpu") or {}).get("tier", "n/a")),
        "- Budget: %.3f ms (%s %s <= %.3f fps); simulation %.3f fps; "
        "warmup %d; frames %d; repeats %d; seed %d" % (
            protocol["budget"]["ms"], protocol["budget"]["percentile"],
            protocol["budget"]["stream"], protocol["budget"]["fps"],
            protocol["simulation_fps"], protocol["warmup_frames"],
            protocol["measured_frames"], protocol["repeats"],
            protocol["seed"]),
        "- Capture: hidden native %dx%d window + virtual scene target; "
        "16 drain frames; editor closed at frame %d." % (
            protocol["window"][0], protocol["window"][1],
            protocol["editor_close_frame"]),
        "- Resolution search: %s" % (
            "ladder %dx%d..%dx%d step %d" % (
                protocol["resolution_search"]["ladder"][0][0],
                protocol["resolution_search"]["ladder"][0][1],
                protocol["resolution_search"]["ladder"][-1][0],
                protocol["resolution_search"]["ladder"][-1][1],
                protocol["resolution_search"]["step"])
            if protocol["resolution_search"]["enabled"] else "disabled"),
        "",
    ]
    if not report.get("all_captures_valid", True):
        lines.append("**%d capture(s) were invalid; see results and raw logs.**" % (
            report.get("invalid_capture_count", 0)))
        lines.append("")
    search_enabled = protocol["resolution_search"]["enabled"]
    for workload in report["workloads"]:
        stats = workload["map_stats"]
        lines.extend([
            "## Workload `%s`" % workload["label"],
            "",
            "- Preset sha256 `%s` (%d bytes, %s, out of %d assets / %d bytes)" % (
                workload["preset_sha256"][:16], workload["preset_bytes"],
                workload["format"], stats["asset_count"],
                stats["asset_bytes"]),
            "- Models: %d entries / %d unique assets; triangles %s; vertices "
            "%s; meshes %s; lights %d; cameras %d; GLB light definitions %d" % (
                stats["models"], stats["unique_model_assets"],
                stats["triangles"], stats["vertices"], stats["meshes"],
                stats["lights"], stats["cameras"],
                stats["glb_light_definitions"]),
            "- UV2 coverage: %d/%d primitives; static lightmap configured "
            "models: %d" % (
                stats["uv2_coverage"]["with_uv2"],
                stats["uv2_coverage"]["primitives"],
                stats["static_lightmap_configured_models"]),
            "",
        ])
        for view in workload["views"]:
            lines.append("### View `%s`" % view["label"])
            lines.append("")
            for profile in view["profiles"]:
                lines.append("#### Profile `%s`" % profile["name"])
                lines.append("")
                lines.append("| Resolution | CPU p50/p95/p99 ms | GPU "
                             "p50/p95/p99 ms | Bottleneck p50/p99 ms | "
                             "Median FPS | 1% low | Budget |")
                lines.append("| --- | --- | --- | --- | --- | --- | --- |")
                first_valid = None
                for result in profile["resolution_results"]:
                    if not result.get("valid"):
                        lines.append("| %dx%d | invalid: %s | | | | | |" % (
                            result["resolution"][0], result["resolution"][1],
                            result.get("invalid_reason", "unknown")))
                        continue
                    first_valid = first_valid or result
                    cpu, gpu = result["cpu"], result["gpu"]
                    bottleneck = result["bottleneck"]
                    budget = result["budget"]
                    lines.append(
                        "| %dx%d | %.3f / %.3f / %.3f | %.3f / %.3f / %.3f | "
                        "%.3f / %.3f | %s | %s | %s (%.3f ms %s) |" % (
                            result["resolution"][0],
                            result["resolution"][1],
                            cpu["median_ms"], cpu["p95_ms"], cpu["p99_ms"],
                            gpu["median_ms"], gpu["p95_ms"], gpu["p99_ms"],
                            bottleneck["median_ms"], bottleneck["p99_ms"],
                            _fps_text(result["fps"]["median_fps"]),
                            _fps_text(result["fps"]["low1_fps"]),
                            "PASS" if budget["pass"] else "FAIL",
                            budget["selected_ms"], budget["stream"]))
                lines.append("")
                valid_rows = [result for result in profile[
                    "resolution_results"] if result.get("valid")]
                if valid_rows:
                    fastest = min(valid_rows, key=lambda item: item[
                        "bottleneck"]["median_ms"])
                    lines.append(
                        "- Peak standard-resolution throughput: %s median FPS "
                        "(%s 1%% low) at %dx%d." % (
                            _fps_text(fastest["fps"]["median_fps"]),
                            _fps_text(fastest["fps"]["low1_fps"]),
                            fastest["resolution"][0],
                            fastest["resolution"][1]))
                capacity = profile.get("resolution_capacity") or {}
                status = capacity.get("status", "n/a")
                if capacity.get("highest_pass"):
                    highest = capacity["highest_pass"]
                    highest_text = "%dx%d (%.3f ms)" % (
                        highest["resolution"][0], highest["resolution"][1],
                        highest["metric_ms"])
                else:
                    highest_text = "none"
                if capacity.get("first_fail"):
                    first_fail = capacity["first_fail"]
                    first_fail_text = "%dx%d (%.3f ms)" % (
                        first_fail["resolution"][0],
                        first_fail["resolution"][1], first_fail["metric_ms"])
                else:
                    first_fail_text = "none"
                lines.append(
                    "- Resolution capacity: %s" % (
                        "**%s** — %s %s <= %.3f ms; highest pass %s; "
                        "first fail %s." % (
                            status,
                            capacity.get("budget_stream", protocol["budget"][
                                "stream"]),
                            capacity.get("budget_percentile", protocol[
                                "budget"]["percentile"]),
                            capacity.get("budget_ms", protocol["budget"]["ms"]),
                            highest_text, first_fail_text)
                        if search_enabled else "disabled"))
                if capacity.get("reason"):
                    lines.append("  - reason: %s" % capacity["reason"])
                if search_enabled and capacity.get("points"):
                    point_parts = []
                    for point in capacity["points"]:
                        if point.get("metric_ms") is None:
                            status_text = "INVALID"
                        else:
                            status_text = "%.3f ms" % point["metric_ms"]
                        point_parts.append("%dx%d %s %s" % (
                            point["resolution"][0],
                            point["resolution"][1],
                            "PASS" if point.get("pass") is True else
                            ("FAIL" if point.get("pass") is False else
                             "INVALID"),
                            status_text))
                    lines.append("  - search points: %s" % ", ".join(
                        point_parts))
                if first_valid:
                    memory = first_valid.get("memory") or {}
                    load = first_valid.get("load") or {}
                    lines.append(
                        "- First resolution capture: RT peak %s MiB, RSS peak "
                        "%s MiB, load interval %s ms, warmup max CPU %s ms; "
                        "observations: PBR quality raised=%s." % (
                            "n/a" if memory.get(
                                "render_target_peak_bytes") is None
                            else "%.1f" % (memory[
                                "render_target_peak_bytes"] / (1024.0 * 1024.0)),
                            "n/a" if first_valid["repeats"][0].get(
                                "peak_rss_bytes") is None
                            else "%.1f" % (first_valid["repeats"][0][
                                "peak_rss_bytes"] / (1024.0 * 1024.0)),
                            _ms_text(load.get("log_interval_ms")),
                            _ms_text((first_valid.get("frame_hitches") or {}).get(
                                "warmup_max_cpu_ms")),
                            (first_valid.get("observations") or {}).get(
                                "pbr_quality_raised", False)))
                lines.append("")
    lines.extend([
        "## Limits",
        "",
    ])
    for item in report["limits"]:
        lines.append("- %s" % item)
    lines.append("")
    return "\n".join(lines)


def run_audit(args, parser):
    profiles, resolutions, ladder = validate_arguments(args)
    specs = parse_preset_specs(args.preset)
    if len(specs) != len(set(spec["label"] for spec in specs)):
        raise RuntimeError("duplicate preset label")
    if not args.run:
        print(make_plan(args, specs, profiles, resolutions, ladder))
        return 0
    binary = Path(args.binary).expanduser().resolve()
    output = Path(args.output).expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    work_root = Path("/tmp/opencode")
    work_root.mkdir(parents=True, exist_ok=True)
    work_dir = Path(tempfile.mkdtemp(prefix="gx_perf_", dir=str(work_root)))
    shader_cache = work_dir / "cache"
    shader_cache.mkdir(parents=True, exist_ok=True)
    settings_path = work_dir / "private_missing_settings.json"
    if settings_path.exists():
        settings_path.unlink()
    print("GFX-PERFORMANCE-AUDIT: RUN (advisory, %d workload(s))" % len(specs))
    print("  binary: %s" % binary)
    print("  output: %s" % output)
    runs = []
    all_valid = True
    completed = False
    try:
        for workload_index, workload in enumerate(specs):
            selected_views = parse_views(args.views, workload["views"])
            workload_run = {"views": [], "profiles": {}}
            for view_index, view in enumerate(selected_views):
                view_run = {"label": view["label"], "source": view["source"],
                            "camera": view["camera"], "profiles": []}
                for profile in profiles:
                    variant_path = work_dir / (
                        "w%03d-v%03d-%s.json" % (
                            workload_index, view_index, profile))
                    write_variant(
                        workload["document"], profile, workload["asset_root"],
                        view, variant_path)
                    cache = {}
                    conditions = {}
                    for resolution in resolutions:
                        conditions[resolution] = measure_condition(
                            workload, view, profile, variant_path, resolution,
                            cache, args, binary, output, work_dir,
                            shader_cache, settings_path)
                    capacities = {}
                    if args.search_resolution and ladder:
                        budget_ms = 1000.0 / args.budget_fps
                        capacities[profile] = resolution_capacity(
                            ladder, dict(cache),
                            lambda resolution: measure_condition(
                                workload, view, profile, variant_path,
                                resolution, cache, args, binary, output,
                                work_dir, shader_cache, settings_path),
                            budget_ms, args.budget_stream,
                            args.budget_percentile)
                    profile_run = {
                        "name": profile,
                        "conditions": conditions,
                        "capacities": capacities,
                    }
                    view_run["profiles"].append(profile_run)
                    workload_run["profiles"].setdefault(view["label"], [])
                    workload_run["profiles"][view["label"]].append(profile_run)
                workload_run["views"].append(view_run)
            runs.append(workload_run)
        report = build_report(args, specs, profiles, resolutions, ladder,
                              runs, binary)
        all_valid = report["all_captures_valid"]
        report_path = output / "report.json"
        markdown_path = output / "report.md"
        report_path.write_text(
            json.dumps(report, indent=2, sort_keys=False) + "\n",
            encoding="utf-8")
        markdown_path.write_text(render_markdown(report), encoding="utf-8")
        completed = True
        print("GFX-PERFORMANCE-AUDIT: %s" % (
            "ADVISORY COMPLETE" if all_valid else
            "ADVISORY COMPLETE WITH INVALID CAPTURES"))
        print("  report: %s" % report_path)
        print("  markdown: %s" % markdown_path)
        if not all_valid:
            print("  invalid captures: %d (see report.json / raw logs)" % (
                report["invalid_capture_count"]))
        return 0 if all_valid else 1
    finally:
        keep_work = bool(getattr(args, "keep_work", False)) or not completed \
            or not all_valid
        if keep_work:
            print("  scratch variants kept: %s" % work_dir)
        else:
            shutil.rmtree(work_dir, ignore_errors=True)


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--preset", action="append", default=[],
        help="external map/scene preset as LABEL=PATH (repeatable; plans "
             "redact paths from reports)")
    parser.add_argument(
        "--profiles", default=",".join(PROFILE_NAMES),
        help="comma-separated profile subset of authored,minimal,maximal")
    parser.add_argument(
        "--resolutions", default=DEFAULT_RESOLUTIONS,
        help="comma-separated standard resolutions WIDTHxHEIGHT")
    parser.add_argument(
        "--views", default=DEFAULT_VIEWS,
        help="all, first, or comma-separated view labels/#index")
    parser.add_argument(
        "--search-resolution", action=argparse.BooleanOptionalAction,
        default=True, help="sweep aspect-preserving virtual resolutions")
    parser.add_argument("--search-min", default=DEFAULT_SEARCH_MIN)
    parser.add_argument("--search-max", default=DEFAULT_SEARCH_MAX)
    parser.add_argument("--search-step", type=int, default=DEFAULT_SEARCH_STEP)
    parser.add_argument("--budget-fps", type=float, default=DEFAULT_BUDGET_FPS)
    parser.add_argument(
        "--simulation-fps", type=float, default=DEFAULT_SIMULATION_FPS)
    parser.add_argument(
        "--budget-percentile", choices=("p50", "p95", "p99"),
        default=DEFAULT_BUDGET_PERCENTILE)
    parser.add_argument(
        "--budget-stream", choices=("bottleneck", "cpu", "gpu"),
        default=DEFAULT_BUDGET_STREAM)
    parser.add_argument("--warmup", type=int, default=DEFAULT_WARMUP)
    parser.add_argument("--frames", type=int, default=DEFAULT_FRAMES)
    parser.add_argument("--repeats", type=int, default=DEFAULT_REPEATS)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    parser.add_argument("--binary", default=str(DEFAULT_BINARY))
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--quick", action="store_true",
                        help="short warmup/frames and one repeat")
    parser.add_argument("--keep-work", action="store_true",
                        help="keep scratch preset variants after a valid run")
    parser.add_argument("--run", action="store_true",
                        help="execute captures; without it only prints a plan")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.quick:
        args.warmup = max(CLOSE_AT_FRAME, min(args.warmup, 24))
        args.frames = min(args.frames, 40)
        args.repeats = 1
    try:
        return run_audit(args, parser)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        print("GFX-PERFORMANCE-AUDIT: FAIL — %s" % error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
