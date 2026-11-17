#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I065 diagnostic tile-region ledger for reflection/refraction scenes.
#   Reads a GFX editor preset, projects the visible mirror/glass/opaque layers
#   into screen-space tiles, groups tiles by ordered layer stack and source
#   chain, and checks coverage/source/order invariants. CPU-only; it does not
#   drive a pass, launch the renderer or change shaders.
"""Build and check a diagnostic reflection/refraction render-region ledger."""

import argparse
import json
import math
from pathlib import Path
import sys

import gfx_scene_audit as scene_audit


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PRESET = ROOT / "resources" / "tools" / "gfx_reflection_regions.json"
DEFAULT_OUT = Path("/tmp/opencode/reflection_regions")
WIDTH = 1024
HEIGHT = 768
TILE = 32
NEAR = 0.1


def _sub(first, second):
    return (first[0] - second[0], first[1] - second[1],
            first[2] - second[2])


def _dot(first, second):
    return (first[0] * second[0] + first[1] * second[1]
            + first[2] * second[2])


def _cross(first, second):
    return (first[1] * second[2] - first[2] * second[1],
            first[2] * second[0] - first[0] * second[2],
            first[0] * second[1] - first[1] * second[0])


def _normalize(vector):
    length = math.sqrt(_dot(vector, vector))
    if length <= 1.0e-12:
        return (0.0, 0.0, 0.0)
    return (vector[0] / length, vector[1] / length, vector[2] / length)


def _camera(document, width, height):
    body = document.get("body")
    if not isinstance(body, dict):
        body = document
    camera = body.get("camera")
    if not isinstance(camera, dict):
        cameras = body.get("cameras")
        if isinstance(cameras, list) and cameras:
            camera = cameras[0]
    if not isinstance(camera, dict):
        raise ValueError("no camera in the scene")
    position = tuple(float(value) for value in camera.get(
        "position", [0.0, 0.0, 0.0]))
    target = tuple(float(value) for value in camera.get(
        "target", [0.0, 0.0, 0.0]))
    up = tuple(float(value) for value in camera.get(
        "up", [0.0, 1.0, 0.0]))
    forward = _normalize(_sub(target, position))
    right = _normalize(_cross(forward, up))
    if _dot(right, right) <= 1.0e-12:
        right = (1.0, 0.0, 0.0)
    true_up = _cross(right, forward)
    fovy = float(camera.get("fovy", 45.0))
    return {
        "position": position,
        "target": target,
        "up": up,
        "forward": forward,
        "right": right,
        "trueUp": true_up,
        "fovy": fovy,
        "aspect": float(width) / float(height),
    }


def _project(point, camera, width, height):
    relative = _sub(point, camera["position"])
    depth = _dot(camera["forward"], relative)
    if depth <= NEAR:
        return None
    tangent = math.tan(math.radians(camera["fovy"]) * 0.5)
    x = _dot(camera["right"], relative) / (depth * tangent
                                           * camera["aspect"])
    y = _dot(camera["trueUp"], relative) / (depth * tangent)
    return ((x * 0.5 + 0.5) * width,
            (1.0 - (y * 0.5 + 0.5)) * height,
            depth)


def _project_aabb(low, high, camera, width, height):
    points = []
    for x in (low[0], high[0]):
        for y in (low[1], high[1]):
            for z in (low[2], high[2]):
                point = _project((x, y, z), camera, width, height)
                if point is None:
                    return None
                points.append(point)
    min_x = max(0.0, min(point[0] for point in points))
    max_x = min(float(width), max(point[0] for point in points))
    min_y = max(0.0, min(point[1] for point in points))
    max_y = min(float(height), max(point[1] for point in points))
    if max_x <= min_x or max_y <= min_y:
        return None
    return (min_x, min_y, max_x, max_y)


def _layers(document, source, width, height):
    report = scene_audit.audit(document, source, source.parent)
    camera = _camera(document, width, height)
    layers = []
    for item in report["objects"]:
        if item["kind"] != "model" or not item["bounds_valid"]:
            continue
        classes = item["material_classes"]
        roles = item["reflection_roles"]
        if "planar-receiver" in roles:
            role = "mirror"
        elif "refractive" in classes or "blended" in classes:
            role = "glass"
        else:
            role = "opaque"
        if "planar-receiver" not in roles and "refractive" not in classes \
                and "blended" not in classes:
            # Opaque layers only matter when they sit behind a glass/mirror
            # layer; keep them for the stack/source resolution.
            role = "opaque"
        low = item["aabb_min"]
        high = item["aabb_max"]
        center = tuple((low[index] + high[index]) * 0.5
                       for index in range(3))
        depth = _dot(camera["forward"], _sub(center, camera["position"]))
        if depth <= NEAR:
            continue
        rect = _project_aabb(low, high, camera, width, height)
        if rect is None:
            continue
        layers.append({
            "index": len(layers),
            "label": item["label"],
            "path": item["path"],
            "role": role,
            "depth": depth,
            "rect": rect,
            "sources": (
                ["planar"] if role == "mirror"
                else ["refraction"] if role == "glass"
                else ["scene"]),
        })
    return layers, camera


def _region_sources(stack):
    sources = set()
    has_glass = any(layer["role"] == "glass" for layer in stack)
    has_solid_behind = False
    for layer in stack:
        if layer["role"] == "mirror":
            sources.add("planar")
            has_solid_behind = True
        elif layer["role"] == "opaque":
            sources.add("scene")
            has_solid_behind = True
        elif layer["role"] == "glass":
            sources.add("refraction")
    if has_glass and not has_solid_behind:
        sources.add("environment")
    return sorted(sources)


def _inside(point_x, point_y, rect):
    return (rect[0] <= point_x < rect[2]
            and rect[1] <= point_y < rect[3])


def _build(document, source, width, height, tile):
    layers, camera = _layers(document, source, width, height)
    tiles_x = (width + tile - 1) // tile
    tiles_y = (height + tile - 1) // tile
    regions = {}
    covered = 0
    uncovered = 0
    background = 0
    for ty in range(tiles_y):
        for tx in range(tiles_x):
            center_x = (tx + 0.5) * tile
            center_y = (ty + 0.5) * tile
            stack = [layer for layer in layers
                     if _inside(center_x, center_y, layer["rect"])]
            stack.sort(key=lambda layer: layer["depth"])
            if not any(layer["role"] in ("mirror", "glass")
                       for layer in stack):
                if stack:
                    background += 1
                else:
                    uncovered += 1
                continue
            key = tuple((layer["index"], layer["role"]) for layer in stack)
            region = regions.get(key)
            if region is None:
                region = {
                    "id": "",
                    "layers": [{
                        "index": layer["index"],
                        "label": layer["label"],
                        "path": layer["path"],
                        "role": layer["role"],
                        "depth": round(layer["depth"], 4),
                        "rect": [round(value, 3) for value in layer["rect"]],
                    } for layer in stack],
                    "sources": _region_sources(stack),
                    "tiles": [],
                }
                regions[key] = region
            region["tiles"].append(ty * tiles_x + tx)
            covered += 1
    ordered = sorted(regions.values(), key=lambda region: region["tiles"][0])
    for index, region in enumerate(ordered):
        region["id"] = f"R{index}"
        region["tileCount"] = len(region["tiles"])
    return {
        "schema": 1,
        "source": str(source),
        "screen": {
            "width": width,
            "height": height,
            "tile": tile,
            "tilesX": tiles_x,
            "tilesY": tiles_y,
            "tiles": tiles_x * tiles_y,
        },
        "camera": {
            "position": list(camera["position"]),
            "target": list(camera["target"]),
            "fovy": camera["fovy"],
        },
        "layers": layers,
        "regions": ordered,
        "summary": {
            "layers": len(layers),
            "regions": len(ordered),
            "coveredTiles": covered,
            "backgroundTiles": background,
            "uncoveredTiles": uncovered,
            "tiles": tiles_x * tiles_y,
        },
        "invariants": {"ok": True, "errors": []},
    }


def _check(report):
    errors = []
    screen = report["screen"]
    tiles = screen["tiles"]
    covered = 0
    seen = set()
    for region in report["regions"]:
        roles = [layer["role"] for layer in region["layers"]]
        sources = region["sources"]
        if not region["tiles"]:
            errors.append(f"{region['id']}: empty region")
        for tile in region["tiles"]:
            if tile in seen:
                errors.append(f"{region['id']}: duplicate tile {tile}")
            seen.add(tile)
        covered += len(region["tiles"])
        if "planar" in sources and "mirror" not in roles:
            errors.append(f"{region['id']}: planar source without mirror layer")
        if "refraction" in sources and "glass" not in roles:
            errors.append(f"{region['id']}: refraction without glass layer")
        if "scene" in sources and "opaque" not in roles:
            errors.append(f"{region['id']}: scene source without opaque layer")
        if "environment" in sources and "glass" not in roles:
            errors.append(f"{region['id']}: environment without glass layer")
        if len(sources) != len(set(sources)):
            errors.append(f"{region['id']}: duplicate source")
        depths = [layer["depth"] for layer in region["layers"]]
        if depths != sorted(depths):
            errors.append(f"{region['id']}: layer depth order")
    if covered + report["summary"]["uncoveredTiles"] \
            + report["summary"]["backgroundTiles"] != tiles:
        errors.append("coverage does not partition the tile grid")
    report["invariants"] = {"ok": not errors, "errors": errors}
    return report


def render_json(report):
    return json.dumps(report, indent=2, sort_keys=True) + "\n"


def render_markdown(report):
    summary = report["summary"]
    lines = [
        "# Reflection/refraction render regions",
        "",
        f"Source: `{report['source']}`",
        "",
        "| Metric | Value |",
        "|---|---:|",
        f"| Screen | {report['screen']['width']}x"
        f"{report['screen']['height']} @ {report['screen']['tile']} px |",
        f"| Layers | {summary['layers']} |",
        f"| Regions | {summary['regions']} |",
        f"| Covered/background/uncovered tiles | {summary['coveredTiles']}/"
        f"{summary['backgroundTiles']}/{summary['uncoveredTiles']} |",
        f"| Invariants | {'PASS' if report['invariants']['ok'] else 'FAIL'} |",
        "",
        "## Regions",
        "",
        "| Region | Layers | Sources | Tiles |",
        "|---|---|---|---:|",
    ]
    for region in report["regions"]:
        layers = " > ".join(
            f"{layer['role']}[{layer['label'].split(':')[0]}]"
            for layer in region["layers"])
        lines.append(
            f"| {region['id']} | {layers} | "
            f"{', '.join(region['sources'])} | {region['tileCount']} |")
    if report["invariants"]["errors"]:
        lines.extend(["", "## Invariant errors", ""])
        lines.extend(f"- {error}" for error in report["invariants"]["errors"])
    lines.extend([
        "",
        "## Limits",
        "",
        "- CPU projection of conservative AABBs into tile centers; not an "
        "exact per-pixel coverage or raymarch result.",
        "- A tile is background when it has opaque layers but no mirror/glass "
        "layer; uncovered when no layer projects to it.",
    ])
    return "\n".join(lines).rstrip() + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preset", type=Path, default=DEFAULT_PRESET)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--width", type=int, default=WIDTH)
    parser.add_argument("--height", type=int, default=HEIGHT)
    parser.add_argument("--tile", type=int, default=TILE)
    parser.add_argument("--format", choices=("json", "markdown", "both"),
                        default="both")
    parser.add_argument("--strict", action="store_true",
                        help="exit nonzero when a ledger invariant fails")
    args = parser.parse_args()
    try:
        document = json.loads(args.preset.read_text(encoding="utf-8"))
        report = _build(document, args.preset, args.width, args.height,
                        args.tile)
        _check(report)
        args.out_dir.mkdir(parents=True, exist_ok=True)
        if args.format in ("json", "both"):
            (args.out_dir / "regions.json").write_text(
                render_json(report), encoding="utf-8")
        if args.format in ("markdown", "both"):
            (args.out_dir / "regions.md").write_text(
                render_markdown(report), encoding="utf-8")
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"REFLECTION_REGIONS: FAIL — {error}", file=sys.stderr)
        return 1
    summary = report["summary"]
    print("REFLECTION_REGIONS: "
          f"{summary['regions']} regions, {summary['layers']} layers, "
          f"tiles {summary['coveredTiles']}/{summary['backgroundTiles']}/"
          f"{summary['uncoveredTiles']}, invariants "
          f"{'PASS' if report['invariants']['ok'] else 'FAIL'}")
    if args.strict and not report["invariants"]["ok"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
