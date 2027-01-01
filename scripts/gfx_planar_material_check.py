#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#opencode: render a textured emitter into the planar capture and compare it with
#   the same object excluded from capture; this pins raw-path material bindings.

import copy
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image

import audit_common as audit


ROOT = audit.ROOT
BIN = audit.BIN
SOURCE_PRESET = ROOT / "resources" / "tools" / "gfx_editor.json"
#ai: the axis-mirror art preset is the multi-plane stress fixture.
AXIS_PRESET = ROOT / "resources" / "tools" / "axis_mirrors.json"
BOUNCE_DEPTH_RE = re.compile(
    r"PLANAR_BOUNCE_DEPTH: frame=(\d+) plane=(\d+) color=(\d+) "
    r"depth=(\d+) first=(\d+) size=(\d+)x(\d+) complete=(\d+)")
BIND_DEPTH_RE = re.compile(
    r"PLANAR_BIND_DEPTH: frame=(\d+) plane=(\d+) pair=(\d+) "
    r"bounce=(\d+) color=(\d+) depth=(\d+) first=(\d+) legacy=(\d+)")
RAW_FILL_RE = re.compile(
    r"PLANAR_RAW_FILL: "
    r"frame=(?P<frame>\d+) "
    r"kind=(?P<kind>pair|bounce) "
    r"capture_plane=(?P<capture_plane>-?\d+) "
    r"source=(?P<source>-?\d+) "
    r"capture_plane_id=(?P<capture_plane_id>-?\d+) "
    r'path="(?P<path>[^"]*)" '
    r"missing=(?P<missing>\d+) "
    r"strength=(?P<strength>-?\d+\.\d+) "
    r"planar=(?P<planar>-?\d+) "
    r"nonplanar=(?P<nonplanar>-?\d+) "
    r"owner_gate=(?P<owner_gate>-?\d+) "
    r"owner_map=(?P<owner_map>-?\d+) "
    r"owner_id=(?P<owner_id>-?\d+) "
    r"owner_pass=(?P<owner_pass>-?\d+) "
    r"owner_curved=(?P<owner_curved>-?\d+) "
    r"ssr_material=(?P<ssr_material>-?\d+) "
    r"ssr_normal=(?P<ssr_normal>-?\d+) "
    r"curved_weight=(?P<curved_weight>-?\d+) "
    r"skinning=(?P<skinning>-?\d+) "
    r"has_depth=(?P<has_depth>-?\d+) "
    r"depth_tex=(?P<depth_tex>\d+) "
    r"depth_w=(?P<depth_w>\d+) "
    r"depth_h=(?P<depth_h>\d+) "
    r"depth_expected=(?P<depth_expected>\d+) "
    r"depth_unit=(?P<depth_unit>-?\d+) "
    r"wave=(?P<wave>-?\d+\.\d+) "
    r"probe_blend=(?P<probe_blend>-?\d+\.\d+) "
    r"cube_tex=(?P<cube_tex>\d+) "
    r"cube_expected=(?P<cube_expected>\d+) "
    r"cube_unit=(?P<cube_unit>-?\d+) "
    r"cube_unit_b=(?P<cube_unit_b>-?\d+) "
    r"sky_a=(?P<sky_a>-?\d+) "
    r"sky_b=(?P<sky_b>-?\d+) "
    r"cube_pos=(?P<cube_x>-?\d+\.\d+),(?P<cube_y>-?\d+\.\d+),"
    r"(?P<cube_z>-?\d+\.\d+) "
    r"cube_pos_b=(?P<cube_bx>-?\d+\.\d+),(?P<cube_by>-?\d+\.\d+),"
    r"(?P<cube_bz>-?\d+\.\d+) "
    r"cube_size=(?P<size_x>-?\d+\.\d+),(?P<size_y>-?\d+\.\d+),"
    r"(?P<size_z>-?\d+\.\d+) "
    r"reflection_source=(?P<reflection_source>-?\d+) "
    r"mirror_fill=(?P<mirror_fill>-?\d+)")
RAW_DEPTH_TABLE_RE = re.compile(
    r"^PLANAR_RAW_DEPTH_TABLE: frame=(?P<frame>\d+) "
    r"plane=(?P<plane>-?\d+) tex=(?P<tex>\d+) "
    r"size=(?P<width>\d+)x(?P<height>\d+)$")
RAW_INT_FIELDS = (
    "frame", "capture_plane", "source", "capture_plane_id", "missing",
    "planar", "nonplanar", "owner_gate", "owner_map", "owner_id",
    "owner_pass", "owner_curved", "ssr_material", "ssr_normal",
    "curved_weight", "skinning", "has_depth", "depth_tex", "depth_w",
    "depth_h", "depth_expected", "depth_unit", "cube_tex",
    "cube_expected", "cube_unit", "cube_unit_b", "sky_a", "sky_b",
    "reflection_source", "mirror_fill")


#opencode: use the standard material map asset and a fixed horizontal mirror fixture.
def make_fixture(path, exclude_source, glass=False, sky=False):
    fixture = json.loads(SOURCE_PRESET.read_text())
    fixture["models"] = [copy.deepcopy(fixture["models"][1]),
                         copy.deepcopy(fixture["models"][1])]
    plane, source = fixture["models"]
    plane["params"].update({
        "pos": [0.0, 0.0, 0.0],
        "scale": [8.0, 0.1, 8.0],
        "rotation": [0.0, 0.0, 0.0],
        "planarReflection": True,
        "enableReflections": False,
        "receiveSSR": False,
        "reflectionNormal": [0.0, 1.0, 0.0],
        "reflectionPlaneHeight": 0.05,
        "albedo": 1.0,
        "albedoTint": [255, 255, 255, 255],
        "usePBR": True,
        "metalness": 1.0,
        "roughness": 0.02,
    })
    source["params"].update({
        "pos": [0.0, 1.2, 0.0],
        "scale": [0.8, 0.8, 0.8],
        "rotation": [0.0, 25.0, 0.0],
        "planarReflection": False,
        "enableReflections": False,
        "receiveSSR": False,
        "albedo": 1.0,
        "albedoTint": [255, 255, 255, 255],
        "usePBR": False,
        #ai: authored flag must be enabled for the supplied cutout/emissive map override.
        "hasEmissiveMap": True,
        "emissiveFactor": 2.0,
        "emissiveColor": [255, 255, 255, 255],
        "excludeFromPlanarCapture": exclude_source,
        "materialOverrides": [{
            "material": "Material",
            "emissiveColor": [255, 255, 255, 255],
            "emissive": 2.0,
            "albedo": [255, 255, 255, 255],
            "roughness": 0.8,
            "metalness": 0.0,
            "albedoMap": "misc/testcard.png",
            "emissiveMap": "misc/testcard.png",
        }],
    })
    if glass:
        source["params"].update({
            "enableBlending": True,
            "blendOpacity": 0.35,
            "enableRefraction": True,
            "refractiveIndex": 1.5,
            "enableReflections": True,
            "albedoTint": [255, 255, 255, 255],
            "metalness": 0.1,
            "roughness": 0.2,
        })
    fixture["lights"] = []
    fixture["camera"] = {
        "position": [4.0, 4.0, 6.0],
        "target": [0.0, 0.2, 0.0],
        "up": [0.0, 1.0, 0.0],
        "fovy": 45.0,
        "projection": 0,
    }
    fixture["state"].update({
        "ENABLE_REFLECTIONS": False,
        "ENABLE_PLANAR_REFLECTIONS": True,
        "ENABLE_SSR": False,
        "ENABLE_SSR_AUXVIEW": False,
        "ENABLE_SSAO": False,
        "ENABLE_BLOOM": False,
        "ENABLE_FXAA": False,
        "ENABLE_TAA": False,
        "ENABLE_SKYBOX": False,
        "ENABLE_PROCEDURAL_SKY": sky,
        "ENABLE_SHADOWS": False,
        "ENABLE_POINT_SHADOWS": False,
        "ENABLE_COOKIES": False,
        "ENABLE_PARTICLES": False,
        "ENABLE_VOLUME_FOG": False,
        "ENABLE_FOG": False,
        "ENABLE_MAP_ALBEDO": True,
    })
    path.write_text(json.dumps(fixture, indent=2) + "\n")


#ai: reflected-hit motion fixture. A static mirror receives a fast orbiting
#   green cube; the receiver's own velocity is zero while its reflected image
#   moves every frame. TAA-on must not accumulate that image as a trail.
def make_taa_fixture(path, taa):
    fixture = json.loads(SOURCE_PRESET.read_text())
    plane = copy.deepcopy(fixture["models"][1])
    source = copy.deepcopy(fixture["models"][1])
    plane["params"].update({
        "pos": [0.0, 0.0, 0.0],
        "scale": [8.0, 0.1, 8.0],
        "rotation": [0.0, 0.0, 0.0],
        "planarReflection": True,
        "enableReflections": False,
        "receiveSSR": False,
        "reflectionNormal": [0.0, 1.0, 0.0],
        "reflectionPlaneHeight": 0.05,
        "albedo": 1.0,
        "albedoTint": [255, 255, 255, 255],
        "usePBR": True,
        "metalness": 1.0,
        "roughness": 0.02,
        "materialOverrides": [],
    })
    source["params"].update({
        "pos": [2.0, 1.2, 0.0],
        "scale": [0.55, 0.55, 0.55],
        "rotation": [0.0, 25.0, 0.0],
        "planarReflection": False,
        "enableReflections": False,
        "receiveSSR": False,
        "albedo": 1.0,
        "albedoTint": [0, 255, 0, 255],
        "usePBR": False,
        "emissiveFactor": 6.0,
        "emissiveColor": [0, 255, 0, 255],
        "materialOverrides": [],
        "orbitEnabled": True,
        "orbitPaused": False,
        "orbitLoop": True,
        "orbitPlane": 1,
        "orbitCenter": [0.0, 1.2, 0.0],
        "orbitRadius": 2.0,
        "orbitSpeed": 720.0,
        "orbitPhase": 0.0,
        "orbitElapsed": 0.0,
        "pathMode": 0,
        "excludeFromPlanarCapture": False,
    })
    fixture["models"] = [plane, source]
    fixture["lights"] = []
    fixture["camera"] = {
        "position": [4.0, 4.0, 6.0],
        "target": [0.0, 0.2, 0.0],
        "up": [0.0, 1.0, 0.0],
        "fovy": 45.0,
        "projection": 0,
    }
    fixture["state"].update({
        "ENABLE_REFLECTIONS": False,
        "ENABLE_PLANAR_REFLECTIONS": True,
        "ENABLE_SSR": False,
        "ENABLE_SSR_AUXVIEW": False,
        "ENABLE_SSAO": False,
        "ENABLE_BLOOM": False,
        "ENABLE_FXAA": False,
        "ENABLE_TAA": bool(taa),
        "ENABLE_SKYBOX": False,
        "ENABLE_PROCEDURAL_SKY": False,
        "ENABLE_SHADOWS": False,
        "ENABLE_POINT_SHADOWS": False,
        "ENABLE_COOKIES": False,
        "ENABLE_PARTICLES": False,
        "ENABLE_VOLUME_FOG": False,
        "ENABLE_FOG": False,
        "ENABLE_MAP_ALBEDO": True,
        "ENABLE_GAMMA_CORRECTION": True,
        "ENABLE_ACES_TONEMAP": False,
        "ENABLE_AGX_TONEMAP": False,
        "exposure": 1.0,
    })
    fixture["sky"]["color"] = [0, 0, 0, 255]
    path.write_text(json.dumps(fixture, indent=2) + "\n")


def make_injected_fixture(path):
    make_fixture(path, False)
    fixture = json.loads(path.read_text())
    fixture["textures"] = [{"path": "resources/texture/misc/testcard.png"}]
    source = fixture["models"][1]
    source["textureID"] = [0] + [-1] * 7
    source["texturePurpose"] = [5] + [-1] * 7
    path.write_text(json.dumps(fixture, indent=2) + "\n")


#ai: GX-I364 — nested pair fill fixture with unequal slab strengths.
def make_nested_pair_fixture(path):
    fixture = json.loads(SOURCE_PRESET.read_text())
    base = copy.deepcopy(fixture["models"][1])
    base["params"]["materialOverrides"] = []
    def slab(pos, normal, distance, tag, strength):
        model = copy.deepcopy(base)
        model["params"].update({
            "pos": pos,
            "scale": [0.06, 1.6, 2.4],
            "rotation": [0.0, 0.0, 0.0],
            "planarReflection": True,
            "mirrorPair": tag,
            "planarReflectionStrength": strength,
            "enableReflections": False,
            "receiveSSR": False,
            "reflectionNormal": normal,
            "reflectionPlaneHeight": distance,
            "usePBR": True,
            "metalness": 1.0,
            "roughness": 0.02,
            "albedo": 1.0,
            "albedoTint": [255, 255, 255, 255],
            "emissiveColor": [0, 0, 0, 255],
            "emissiveFactor": 0.0,
            "useTextures": False,
        })
        return model
    first = slab([-2.0, 1.0, 0.0], [1.0, 0.0, 0.0], -2.0, 1, 0.4)
    second = slab([2.0, 1.0, 0.0], [-1.0, 0.0, 0.0], -2.0, 2, 0.8)
    source = copy.deepcopy(base)
    source["params"].update({
        "pos": [0.8, 1.0, 0.0],
        "scale": [0.12, 0.5, 0.12],
        "rotation": [0.0, 0.0, 0.0],
        "planarReflection": False,
        "mirrorPair": 0,
        "planarReflectionStrength": 0.0,
        "enableReflections": False,
        "receiveSSR": False,
        "usePBR": True,
        "metalness": 0.0,
        "roughness": 0.5,
        "albedo": 0.1,
        "albedoTint": [255, 255, 255, 255],
        "emissiveColor": [255, 170, 55, 255],
        "emissiveFactor": 2.5,
        "useTextures": False,
    })
    fixture["models"] = [first, second, source]
    fixture["lights"] = []
    fixture["camera"] = {
        "position": [0.0, 1.8, 0.0],
        "target": [-2.0, 1.0, 0.0],
        "up": [0.0, 1.0, 0.0],
        "fovy": 45.0,
        "projection": 0,
    }
    fixture["cameras"] = [{
        "name": "Camera 1", "description": "", "view": fixture["camera"]}]
    fixture["textures"] = []
    fixture["state"].update({
        "ENABLE_REFLECTIONS": False,
        "ENABLE_PLANAR_REFLECTIONS": True,
        "ENABLE_SSR": False,
        "ENABLE_SSR_AUXVIEW": False,
        "ENABLE_SSAO": False,
        "ENABLE_BLOOM": False,
        "ENABLE_FXAA": False,
        "ENABLE_TAA": False,
        "ENABLE_SKYBOX": False,
        "ENABLE_PROCEDURAL_SKY": False,
        "ENABLE_SHADOWS": False,
        "ENABLE_POINT_SHADOWS": False,
        "ENABLE_COOKIES": False,
        "ENABLE_PARTICLES": False,
        "ENABLE_FOG": False,
        "ENABLE_VOLUME_FOG": False,
        "ENABLE_MAP_ALBEDO": False,
    })
    path.write_text(json.dumps(fixture, indent=2) + "\n")


def nested_scene_region(image):
    height, width = image.shape[:2]
    return image[int(height * 0.18):int(height * 0.82),
                 int(width * 0.22):int(width * 0.76)]


def parse_nested_raw_trace(log, tag):
    records = []
    for raw_line in log.splitlines():
        marker = raw_line.find("PLANAR_RAW_FILL")
        if marker < 0:
            continue
        record = raw_line[marker:].strip()
        match = RAW_FILL_RE.fullmatch(record)
        if not match:
            raise RuntimeError(
                f"{tag}: malformed raw fill trace record: {record}")
        row = {name: int(match.group(name)) for name in RAW_INT_FIELDS}
        row["kind"] = match.group("kind")
        row["path"] = match.group("path")
        row["strength"] = float(match.group("strength"))
        row["wave"] = float(match.group("wave"))
        row["probe_blend"] = float(match.group("probe_blend"))
        row["cube_pos"] = (float(match.group("cube_x")),
                           float(match.group("cube_y")),
                           float(match.group("cube_z")))
        row["cube_pos_b"] = (float(match.group("cube_bx")),
                             float(match.group("cube_by")),
                             float(match.group("cube_bz")))
        row["cube_size"] = (float(match.group("size_x")),
                            float(match.group("size_y")),
                            float(match.group("size_z")))
        records.append(row)
    if not records:
        raise RuntimeError(f"{tag}: raw fill state trace missing")
    rows = [row for row in records if row["frame"] == 300]
    if not rows:
        raise RuntimeError(f"{tag}: frame-300 raw fill trace missing")
    seen = set()
    for row in rows:
        key = (row["kind"], row["capture_plane"], row["source"])
        if key in seen:
            raise RuntimeError(f"{tag}: duplicate raw fill record {key}")
        seen.add(key)
    return rows


def parse_nested_depth_table(log, tag):
    rows = []
    for raw_line in log.splitlines():
        marker = raw_line.find("PLANAR_RAW_DEPTH_TABLE")
        if marker < 0:
            continue
        record = raw_line[marker:].strip()
        match = RAW_DEPTH_TABLE_RE.fullmatch(record)
        if not match:
            raise RuntimeError(
                f"{tag}: malformed depth table record: {record}")
        rows.append({name: int(match.group(name))
                     for name in ("frame", "plane", "tex", "width", "height")})
    frame_rows = [row for row in rows if row["frame"] == 300]
    if not frame_rows:
        raise RuntimeError(f"{tag}: frame-300 depth table missing")
    table = {}
    for row in frame_rows:
        plane = row["plane"]
        if plane in table:
            raise RuntimeError(f"{tag}: duplicate depth table plane {plane}")
        if row["tex"] == 0 or row["width"] == 0 or row["height"] == 0:
            raise RuntimeError(f"{tag}: invalid depth table row {row}")
        table[plane] = row
    return table


def validate_nested_row(tag, row):
    if not row["path"]:
        raise RuntimeError(f"{tag}: raw fill path missing")
    if row["missing"] != 0:
        raise RuntimeError(f"{tag}: raw fill uniform locations missing {row}")
    if row["planar"] != 1 or row["nonplanar"] != 0:
        raise RuntimeError(
            f"{tag}: raw fill planar mode state invalid "
            f"(planar={row['planar']} nonplanar={row['nonplanar']})")
    if any(row[name] != 0 for name in
           ("owner_gate", "owner_map", "owner_id", "owner_pass",
            "owner_curved", "ssr_material", "ssr_normal", "curved_weight",
            "skinning")):
        raise RuntimeError(f"{tag}: raw fill inherited pass/owner state {row}")
    if not (0.0 < row["strength"] <= 1.0):
        raise RuntimeError(f"{tag}: raw fill strength invalid {row}")
    if row["depth_unit"] != 27:
        raise RuntimeError(f"{tag}: raw fill depth sampler unit invalid {row}")
    if abs(row["wave"]) > 0.000001:
        raise RuntimeError(f"{tag}: raw fill inherited wave amplitude {row}")
    if abs(row["probe_blend"]) > 0.000001:
        raise RuntimeError(f"{tag}: raw fill inherited probe blend {row}")
    if any(abs(value) > 0.0005
           for value in (*row["cube_pos"], *row["cube_pos_b"])):
        raise RuntimeError(f"{tag}: raw fill cube center not reset {row}")
    expected_size = (50.0, 12.0, 50.0)
    if any(abs(value - expected) > 0.0005
           for value, expected in zip(row["cube_size"], expected_size)):
        raise RuntimeError(f"{tag}: raw fill cube size not reset {row}")
    if (row["cube_expected"] == 0
            or row["cube_tex"] != row["cube_expected"]
            or row["cube_unit"] != 9 or row["cube_unit_b"] != 9):
        raise RuntimeError(f"{tag}: raw fill fallback cubemap invalid {row}")
    if row["sky_a"] != 0 or row["sky_b"] != 0:
        raise RuntimeError(f"{tag}: raw fill inherited sky-only flag {row}")
    if row["reflection_source"] != 1 or row["mirror_fill"] != 1:
        raise RuntimeError(f"{tag}: raw fill source/mirror state invalid {row}")


def validate_nested_pair_rows(tag, rows):
    if len(rows) != 2:
        raise RuntimeError(f"{tag}: expected 2 pair raw fills, got {len(rows)}")
    mapping = []
    for row in rows:
        validate_nested_row(tag, row)
        if row["kind"] != "pair" or row["capture_plane_id"] != -1:
            raise RuntimeError(f"{tag}: unexpected pair kind {row}")
        if row["has_depth"] != 0 or row["depth_tex"] != 0:
            raise RuntimeError(f"{tag}: pair raw fill has depth state {row}")
        if (row["depth_w"] != 0 or row["depth_h"] != 0
                or row["depth_expected"] != 0):
            raise RuntimeError(f"{tag}: pair raw fill depth size set {row}")
        mapping.append((row["capture_plane"], row["source"],
                        round(row["strength"], 3)))
    if sorted(mapping) != [(0, 0, 0.8), (1, 1, 0.4)]:
        raise RuntimeError(f"{tag}: pair raw fill mapping mismatch {mapping}")


def validate_nested_axis_rows(tag, rows, depth_table):
    if len(rows) != 4:
        raise RuntimeError(f"{tag}: expected 4 bounce raw fills, got {len(rows)}")
    expected = {0: 0.2, 2: 0.2, 3: 0.19, 4: 0.19}
    seen = {}
    depth_textures = set()
    for row in rows:
        validate_nested_row(tag, row)
        if row["kind"] != "bounce" or row["capture_plane"] != 1:
            raise RuntimeError(f"{tag}: unexpected bounce raw fill {row}")
        source = row["source"]
        if source not in expected or source in seen:
            raise RuntimeError(f"{tag}: bounce source mismatch {row}")
        seen[source] = row
        if abs(row["strength"] - expected[source]) > 0.0001:
            raise RuntimeError(f"{tag}: bounce strength mismatch {row}")
        if row["capture_plane_id"] != source:
            raise RuntimeError(f"{tag}: capture plane/source mismatch {row}")
        if row["has_depth"] != 1 or row["depth_expected"] == 0:
            raise RuntimeError(f"{tag}: bounce depth state missing {row}")
        if row["depth_tex"] != row["depth_expected"]:
            raise RuntimeError(f"{tag}: bounce depth binding mismatch {row}")
        table_row = depth_table.get(source)
        if table_row is None:
            raise RuntimeError(f"{tag}: source depth table missing {source}")
        if row["depth_tex"] != table_row["tex"]:
            raise RuntimeError(
                f"{tag}: bounce depth not indexed capture {source}: "
                f"{row} table={table_row}")
        if (row["depth_w"] != table_row["width"]
                or row["depth_h"] != table_row["height"]
                or row["depth_w"] != 1536 or row["depth_h"] != 1016):
            raise RuntimeError(f"{tag}: bounce depth size mismatch {row}")
        if row["depth_tex"] in depth_textures:
            raise RuntimeError(f"{tag}: bounce depth texture reused {row}")
        depth_textures.add(row["depth_tex"])
    if sorted(seen) != [0, 2, 3, 4]:
        raise RuntimeError(f"{tag}: bounce source planes incomplete {sorted(seen)}")


def nested_region_delta(left, right):
    delta = np.abs(nested_scene_region(left).astype(np.int16)
                   - nested_scene_region(right).astype(np.int16))
    return (int((delta.max(axis=2) > 2).sum()), float(delta.mean()),
            int(delta.max()))


def require_nested_match(tag, left, right):
    changed, _, maximum = nested_region_delta(left, right)
    if changed != 0 or maximum > 2:
        raise RuntimeError(
            f"{tag}: nested planar raw fill changed state "
            f"(changed={changed} max={maximum})")
    return maximum


def require_nested_visible(tag, left, right, minimum=1000):
    changed, _, maximum = nested_region_delta(left, right)
    if changed < minimum or maximum <= 2:
        raise RuntimeError(
            f"{tag}: nested control not visible "
            f"(changed={changed} max={maximum})")
    return changed


#opencode: capture one fixture with the editor's supported deterministic screenshot path.
def capture_run(temp_root, name, preset, extra_env=None):
    directory = temp_root / name
    directory.mkdir(parents=True, exist_ok=True)
    environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_PRESET_LOAD": str(preset),
    }, clean=True)
    if extra_env:
        environment.update(extra_env)
    try:
        with audit.settings_clean():
            result = audit.run_scene(
                "--gfx", environment, width=1536, height=1016, fps=None,
                shot_frame=300, screenshot_dir=directory, timeout=120,
                check=False, extra_args=("--gfx-editor",))
    except subprocess.TimeoutExpired as error:
        output = error.stdout or ""
        if isinstance(output, bytes):
            output = output.decode(errors="replace")
        raise RuntimeError(f"{name}: timed out\n{output[-3000:]}") from error
    if result.returncode != 0:
        raise RuntimeError(f"{name}: process failed ({result.returncode})\n{result.stdout[-3000:]}")
    if "ORACLEDUMP f=" not in result.stdout:
        raise RuntimeError(f"{name}: planar capture did not run\n{result.stdout[-3000:]}")
    screenshots = list(directory.glob("gXss_*.png"))
    if not screenshots:
        raise RuntimeError(f"{name}: screenshot missing\n{result.stdout[-3000:]}")
    screenshot = max(screenshots, key=lambda path: path.stat().st_mtime)
    image = np.asarray(Image.open(screenshot).convert("RGB"), dtype=np.int16)
    return image, audit.strip_ansi(result.stdout or "")


def capture(temp_root, name, preset):
    image, _ = capture_run(temp_root, name, preset)
    return image


#opencode: fixed mirror window shared by the opaque, glass and sky probes.
def mirror_region(image):
    height, width = image.shape[:2]
    return (slice(int(height * 0.495), int(height * 0.84)),
            slice(int(width * 0.47), int(width * 0.73)))


def green_pixels(image):
    part = image[mirror_region(image)]
    green = part[:, :, 1]
    red = part[:, :, 0]
    blue = part[:, :, 2]
    return int(((green > 150) & (green > red * 1.35)
                & (green > blue * 1.1)).sum())


#ai: parse the per-plane capture trace into a stable plane -> target map.
def axis_planes(log):
    pattern = re.compile(
        r"PLANAR: plane=(\d+)/(\d+) "
        r"n=\(([-\d.]+),([-\d.]+),([-\d.]+)\) d=([-\d.]+) tex=(\d+)")
    planes = {}
    for match in pattern.finditer(log):
        index = int(match.group(1))
        planes[index] = {
            "count": int(match.group(2)),
            "normal": tuple(round(float(match.group(offset)), 3)
                            for offset in (3, 4, 5)),
            "distance": round(float(match.group(6)), 3),
            "texture": int(match.group(7)),
        }
    return planes


#opencode: confirm the capture contains visible per-material texture color that vanishes when excluded.
def main():
    if not BIN.is_file():
        print(f"GFX_PLANAR_MATERIAL_CHECK: binary missing: {BIN}", file=sys.stderr)
        return 1
    try:
        os.makedirs("/tmp/opencode", exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="gfx_planar_material_",
                                         dir="/tmp/opencode") as temporary:
            temp_root = Path(temporary)
            included_preset = temp_root / "included.json"
            excluded_preset = temp_root / "excluded.json"
            glass_sky_preset = temp_root / "glass_sky.json"
            make_fixture(included_preset, False)
            make_fixture(excluded_preset, True)
            make_fixture(glass_sky_preset, False, glass=True, sky=True)
            included = capture(temp_root, "included", included_preset)
            excluded = capture(temp_root, "excluded", excluded_preset)
            injected_preset = temp_root / "injected.json"
            make_injected_fixture(injected_preset)
            injected_resident = capture(temp_root, "injected_resident",
                                        injected_preset)
            injected_zero, injected_zero_log = capture_run(
                temp_root, "injected_zero", injected_preset,
                {"GX_T_TEXTURE_ZERO_ID_PATH":
                 "resources/texture/misc/testcard.png"})
            if "TEXTURE_ZERO_ID: path=resources/texture/misc/testcard.png" \
                    not in injected_zero_log:
                raise RuntimeError(
                    "zero-ID injected texture hook did not activate")
            if (injected_resident.ndim != 3
                    or injected_resident.shape != included.shape):
                raise RuntimeError(
                    "injected fixture screenshot shape mismatch: "
                    f"{injected_resident.shape} vs {included.shape}")
            if not np.array_equal(injected_zero, injected_resident):
                delta = np.abs(injected_zero.astype(np.int16)
                               - injected_resident.astype(np.int16))
                raise RuntimeError(
                    "zero-ID injected map changed planar fallback: "
                    f"mean={delta.mean():.3f}")
            if green_pixels(injected_resident) < 5000:
                raise RuntimeError(
                    "injected fixture lost its native material map: "
                    f"green={green_pixels(injected_resident)}")
            if (included.ndim != 3 or included.shape[2] != 3
                    or excluded.shape != included.shape):
                raise RuntimeError(
                    f"unexpected screenshot sizes: {included.shape} vs {excluded.shape}")
            region = mirror_region(included)
            included_region = included[region]
            excluded_region = excluded[region]
            included_green = green_pixels(included)
            excluded_green = green_pixels(excluded)
            delta = np.abs(included_region - excluded_region)
            changed = float((delta > 10).any(axis=2).mean())
            if included_green < 5000 or included_green < excluded_green * 8:
                raise RuntimeError(
                    "textured planar capture color missing: "
                    f"green pixels={included_green}, excluded={excluded_green}")
            if float(delta.mean()) < 5.0 or changed < 0.05:
                raise RuntimeError(
                    f"excluding the source did not remove its reflection: "
                    f"mean={delta.mean():.3f}, changed={changed:.2%}")
            glass_sky = capture(temp_root, "glass_sky", glass_sky_preset)
            glass_green = green_pixels(glass_sky)
            if glass_green < 5000:
                raise RuntimeError(
                    "glass/sky source missing from planar capture: "
                    f"green pixels={glass_green}")
            #ai: resizing the colour RT must recreate the planar depth texture;
            #   a stale depth attachment leaves the FBO incomplete and the
            #   reflection blank (or the SSR validity mask reading old depth).
            resized, resize_log = capture_run(
                temp_root, "resized", included_preset,
                {"GX_RESIZE_TEST": "1024x768",
                 "GX_RESIZE_TEST_FRAME": "200"})
            depth_sizes = re.findall(
                r"PLANAR: depth resize (\d+)x(\d+)", resize_log)
            complete = re.findall(
                r"PLANAR: fbo=\d+ tex=\d+ complete=(\d+)", resize_log)
            if [int(value) for value in depth_sizes[-1]] != [1024, 768]:
                raise RuntimeError(
                    f"planar depth did not follow resize: {depth_sizes}")
            if len(depth_sizes) < 2:
                raise RuntimeError(
                    f"planar depth allocated once, not resized: {depth_sizes}")
            if not complete or complete[-1] != "1":
                raise RuntimeError(
                    f"planar FBO incomplete after resize: {complete}")
            resized_green = green_pixels(resized)
            if resized_green < 5000:
                raise RuntimeError(
                    "planar reflection missing after resize: "
                    f"green pixels={resized_green}")
            #ai: multi-plane stress art — five distinct mirrors must each get
            #   their own capture target, and the result must differ from the
            #   single-plane fallback.
            axis_multi, axis_log = capture_run(
                temp_root, "axis_multi", AXIS_PRESET,
                {"GX_PLANAR_MAX": "6"})
            axis_single, axis_single_log = capture_run(
                temp_root, "axis_single", AXIS_PRESET,
                {"GX_PLANAR_MAX": "1"})
            planes = axis_planes(axis_log)
            if sorted(planes) != [0, 1, 2, 3, 4]:
                raise RuntimeError(
                    f"axis mirrors did not capture five planes: {sorted(planes)}")
            textures = {entry["texture"] for entry in planes.values()}
            normals = {entry["normal"] for entry in planes.values()}
            if len(textures) != 5 or len(normals) != 5:
                raise RuntimeError(
                    "axis mirrors reused a plane target/normal: "
                    f"textures={sorted(textures)}, normals={sorted(normals)}")
            if "plane=1/" in axis_single_log:
                raise RuntimeError(
                    "GX_PLANAR_MAX=1 still captured a second plane")
            if "5 unique planes exceed the 1-plane budget" not in axis_single_log:
                raise RuntimeError(
                    "single-plane fallback did not report the multi-plane overflow")
            axis_delta = np.abs(axis_multi - axis_single)
            axis_changed = float((axis_delta.max(axis=2) > 10).mean())
            if float(axis_delta.mean()) < 2.5 or axis_changed < 0.05:
                raise RuntimeError(
                    "multi-plane capture did not change the axis-mirror art: "
                    f"mean={axis_delta.mean():.3f}, changed={axis_changed:.2%}")
            #ai: opt-in second bounce — the floor target must change when it
            #   samples the other mirrors' immutable first-bounce images.
            axis_bounce, axis_bounce_log = capture_run(
                temp_root, "axis_bounce2", AXIS_PRESET,
                {"GX_PLANAR_MAX": "6", "GX_PLANAR_BOUNCES": "2",
                 "GX_T_PLANAR_BOUNCE_TRACE": "1",
                 "GX_T_PLANAR_BIND_TRACE": "1"})
            if "PLANAR: bounce plane=1/5" not in axis_bounce_log:
                raise RuntimeError(
                    "two-bounce planar pass did not capture the floor plane")
            if "PLANAR: bounce" in axis_log:
                raise RuntimeError(
                    "default planar pass unexpectedly rendered a second bounce")
            bounce_delta = np.abs(axis_bounce - axis_multi)
            bounce_changed = float((bounce_delta.max(axis=2) > 2).mean())
            if float(bounce_delta.mean()) < 0.75 or bounce_changed < 0.05:
                raise RuntimeError(
                    "two-bounce planar pass did not change the floor image: "
                    f"mean={bounce_delta.mean():.3f}, changed={bounce_changed:.2%}")
            #ai: GX-I176 C02 — the floor must bind the bounce's private D24,
            #   not the first-bounce depth that the capture loop also uses.
            bounce_depth_rows = BOUNCE_DEPTH_RE.findall(axis_bounce_log)
            bind_depth_rows = [row for row in BIND_DEPTH_RE.findall(
                axis_bounce_log) if row[3] == "1"]
            if not bounce_depth_rows or not bind_depth_rows:
                raise RuntimeError("bounce depth trace missing")
            bounce_depth = bounce_depth_rows[-1]
            bind_depth = bind_depth_rows[-1]
            if bounce_depth[3] == bounce_depth[4]:
                raise RuntimeError(
                    f"bounce reused first-bounce depth: {bounce_depth}")
            if bind_depth[5] != bounce_depth[3] or bind_depth[6] != bounce_depth[4]:
                raise RuntimeError(
                    f"bounce bind depth mismatch: bounce={bounce_depth} "
                    f"bind={bind_depth}")
            if bind_depth[7] != "0":
                raise RuntimeError(
                    f"default bounce accidentally used the legacy depth: {bind_depth}")
            axis_bounce_legacy, axis_bounce_legacy_log = capture_run(
                temp_root, "axis_bounce2_legacy", AXIS_PRESET,
                {"GX_PLANAR_MAX": "6", "GX_PLANAR_BOUNCES": "2",
                 "GX_T_PLANAR_BOUNCE_LEGACY": "1",
                 "GX_T_PLANAR_BOUNCE_TRACE": "1",
                 "GX_T_PLANAR_BIND_TRACE": "1"})
            legacy_bind_rows = [row for row in BIND_DEPTH_RE.findall(
                axis_bounce_legacy_log) if row[3] == "1"]
            if not legacy_bind_rows:
                raise RuntimeError("legacy bounce bind trace missing")
            legacy_bind = legacy_bind_rows[-1]
            if legacy_bind[5] != legacy_bind[6] or legacy_bind[7] != "1":
                raise RuntimeError(
                    f"legacy bounce did not bind first-bounce depth: {legacy_bind}")
            if not np.array_equal(axis_bounce_legacy, axis_multi):
                raise RuntimeError(
                    "legacy bounce depth did not reproduce the one-bounce floor")
            axis_bounce_repeat, _ = capture_run(
                temp_root, "axis_bounce2_repeat", AXIS_PRESET,
                {"GX_PLANAR_MAX": "6", "GX_PLANAR_BOUNCES": "2"})
            if not np.array_equal(axis_bounce, axis_bounce_repeat):
                raise RuntimeError("two-bounce planar pass is not deterministic")
            axis_bounce_fail, _ = capture_run(
                temp_root, "axis_bounce2_fail", AXIS_PRESET,
                {"GX_PLANAR_MAX": "6", "GX_PLANAR_BOUNCES": "2",
                 "GX_PLANAR_BOUNCE_FAIL": "1"})
            if not np.array_equal(axis_bounce_fail, axis_multi):
                raise RuntimeError(
                    "failed two-bounce target did not fall back to the "
                    "one-bounce image")
            nested_pair_preset = temp_root / "nested_pair.json"
            make_nested_pair_fixture(nested_pair_preset)
            nested_pair_base, nested_pair_log = capture_run(
                temp_root, "nested_pair_base", nested_pair_preset,
                {"GX_MIRROR_ENERGY": "1.0",
                 "GX_T_PLANAR_RAW_TRACE": "1"})
            validate_nested_pair_rows(
                "nested_pair_base",
                parse_nested_raw_trace(nested_pair_log, "nested_pair_base"))
            nested_pair_off, _ = capture_run(
                temp_root, "nested_pair_off", nested_pair_preset,
                {"GX_MIRROR_ENERGY": "0.0"})
            pair_control = require_nested_visible(
                "pair history control", nested_pair_base, nested_pair_off)
            nested_max = 0
            for poison in ("strength0", "strength1", "owner", "depth",
                           "fallback"):
                nested_pair, nested_pair_log = capture_run(
                    temp_root, f"nested_pair_{poison}", nested_pair_preset,
                    {"GX_MIRROR_ENERGY": "1.0",
                     "GX_T_PLANAR_RAW_POISON": poison,
                     "GX_T_PLANAR_RAW_TRACE": "1"})
                validate_nested_pair_rows(
                    f"nested_pair_{poison}",
                    parse_nested_raw_trace(
                        nested_pair_log, f"nested_pair_{poison}"))
                nested_max = max(nested_max, require_nested_match(
                    f"pair {poison}", nested_pair_base, nested_pair))
            axis_control = require_nested_visible(
                "axis two-bounce control", axis_bounce, axis_multi)
            for poison in ("strength0", "strength1", "owner", "depth",
                           "fallback"):
                nested_axis, nested_axis_log = capture_run(
                    temp_root, f"nested_axis_{poison}", AXIS_PRESET,
                    {"GX_PLANAR_MAX": "6", "GX_PLANAR_BOUNCES": "2",
                     "GX_T_PLANAR_RAW_POISON": poison,
                     "GX_T_PLANAR_RAW_TRACE": "1"})
                validate_nested_axis_rows(
                    f"nested_axis_{poison}",
                    parse_nested_raw_trace(
                        nested_axis_log, f"nested_axis_{poison}"),
                    parse_nested_depth_table(
                        nested_axis_log, f"nested_axis_{poison}"))
                nested_max = max(nested_max, require_nested_match(
                    f"axis {poison}", axis_bounce, nested_axis))
            nested_axis_nodepth, _ = capture_run(
                temp_root, "nested_axis_nodepth", AXIS_PRESET,
                {"GX_PLANAR_MAX": "6", "GX_PLANAR_BOUNCES": "2",
                 "GX_T_PLANAR_RAW_NO_DEPTH": "1"})
            depth_control = require_nested_visible(
                "axis raw depth control", axis_bounce, nested_axis_nodepth)
            #ai: reflected-hit TAA — a static mirror must not accumulate the
            #   moving image it samples. TAA-on should match the fresh TAA-off
            #   mirror instead of leaving an orbit trail.
            taa_off_preset = temp_root / "taa_off.json"
            taa_on_preset = temp_root / "taa_on.json"
            make_taa_fixture(taa_off_preset, False)
            make_taa_fixture(taa_on_preset, True)
            taa_off, _ = capture_run(temp_root, "taa_off", taa_off_preset)
            taa_on, taa_on_log = capture_run(
                temp_root, "taa_on", taa_on_preset,
                {"GX_TAA_FEATURE_TRACE": "1"})
            off_green = green_pixels(taa_off)
            on_green = green_pixels(taa_on)
            region = mirror_region(taa_off)
            taa_delta = np.abs(taa_off[region].astype(np.int16)
                               - taa_on[region].astype(np.int16))
            taa_changed = float((taa_delta > 10).any(axis=2).mean())
            if "TAA_FEATURE_TRACE" not in taa_on_log:
                raise RuntimeError(
                    "reflected-hit fixture did not expose the TAA feature signature")
            if "planes=1" not in taa_on_log:
                raise RuntimeError(
                    "TAA feature signature did not record the planar layout")
            if on_green > off_green * 1.20 + 500:
                raise RuntimeError(
                    "moving reflection left a TAA history trail: "
                    f"green on={on_green}, off={off_green}")
            if float(taa_delta.mean()) > 1.0 or taa_changed > 0.01:
                raise RuntimeError(
                    "reactive planar TAA did not match the fresh frame: "
                    f"mean={taa_delta.mean():.3f}, changed={taa_changed:.2%}")
            print("GFX_PLANAR_MATERIAL_CHECK: textured material preserved in planar capture")
            print(f"  green pixels: {included_green} included, {excluded_green} excluded")
            print(f"  capture difference: mean={delta.mean():.3f}, changed={changed:.2%}")
            print(f"  glass + procedural sky: green pixels={glass_green}")
            print(f"  planar resize: {depth_sizes} complete={complete}")
            print(f"  resized reflection: green pixels={resized_green}")
            print(f"  axis mirrors: planes={sorted(planes)} textures={len(textures)}")
            print(f"  axis multi-vs-single: mean={axis_delta.mean():.3f}, "
                  f"changed={axis_changed:.2%}")
            print(f"  axis two-bounce floor: mean={bounce_delta.mean():.3f}, "
                  f"changed={bounce_changed:.2%} "
                  f"depth={bounce_depth[3]}/{bounce_depth[4]} "
                  f"legacy={legacy_bind[5]}/{legacy_bind[6]}")
            print(f"  planar nested raw state: max={nested_max} "
                  f"controls={pair_control}/{axis_control}/{depth_control}")
            print(f"  planar TAA reflected-hit: green on={on_green} off={off_green}, "
                  f"delta mean={taa_delta.mean():.3f}, changed={taa_changed:.2%}")
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"GFX_PLANAR_MATERIAL_CHECK: FAIL: {error}", file=sys.stderr)
        return 1
    print("GFX_PLANAR_MATERIAL_CHECK: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
