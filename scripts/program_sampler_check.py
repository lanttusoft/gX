#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I108 — witness real linked-program sampler units for the combined
#   standard/water/SSR fixture instead of trusting the engine slot table.
"""Check active sampler units in the standard, water and SSR programs."""

import argparse
import json
import re
import sys
import tempfile
from pathlib import Path

from PIL import Image

import audit_common as audit
import water_refraction_check
from gfx_authoring_check import label_fixture
from terrain_material_blend_check import owned_fixture


OUT = audit.SCRATCH / "program_sampler_check"
TRACE_RE = re.compile(
    r"PROGRAM_SAMPLER: label=(\S+) program=(\d+) name=(\S+) unit=(-?\d+) "
    r"type=0x([0-9a-f]+)")
REQUIRED = {
    "standard.frag": ("albedoMap", "shadowMap", "lightmapMap"),
    "water.frag": ("skyBox", "normalMap", "waterSceneColor",
                   "waterSceneDepth"),
    "gfx_ssr.frag": ("depthMap", "colorMap", "hizMap"),
}
MAX_UNIT = 31
SAMPLER_2D = 0x8B5E
SAMPLER_CUBE = 0x8B60
SAMPLER_2D_ARRAY = 0x8DC1
SAMPLER_2D_UINT = 0x8DD2
REQUIRED_TYPES = {
    "standard.frag": {
        "albedoMap": SAMPLER_2D,
        "shadowMap": SAMPLER_2D,
        "lightmapMap": SAMPLER_2D,
    },
    "water.frag": {
        "skyBox": SAMPLER_CUBE,
        "normalMap": SAMPLER_2D,
        "waterSceneColor": SAMPLER_2D,
        "waterSceneDepth": SAMPLER_2D,
    },
    "gfx_ssr.frag": {
        "depthMap": SAMPLER_2D,
        "colorMap": SAMPLER_2D,
        "hizMap": SAMPLER_2D,
    },
}
EXPECTED_TYPES = {
    "standard.frag": {
        "albedoMap": SAMPLER_2D,
        "shadowMap": SAMPLER_2D,
        "lightmapMap": SAMPLER_2D,
        "csmShadowMapArray": SAMPLER_2D_ARRAY,
        "pointShadowMaps": SAMPLER_2D_ARRAY,
        "cubeMap": SAMPLER_CUBE,
        "lightGridTex": SAMPLER_2D_UINT,
        "terrainAlbedoMap": SAMPLER_2D,
        "terrainDetailMap": SAMPLER_2D,
    },
    "water.frag": {
        "skyBox": SAMPLER_CUBE,
        "skyTex2D": SAMPLER_2D,
        "normalMap": SAMPLER_2D,
        "waterSceneColor": SAMPLER_2D,
        "waterSceneDepth": SAMPLER_2D,
    },
    "gfx_ssr.frag": {
        "depthMap": SAMPLER_2D,
        "colorMap": SAMPLER_2D,
        "hizMap": SAMPLER_2D,
        "envMap": SAMPLER_CUBE,
    },
}
TERRAIN_UNITS = {
    "terrainDetailMap": 25,
    "terrainAlbedoMap": 28,
    "lightGridTex": 29,
}
# Keep the detail sampler off the Forward+ grid unit in the standard program.
# The last dump per program is taken after a full frame of draws, so these
# are the units the renderer actually bound, not the linker defaults.
EXPECTED_UNITS = {
    "standard.frag": {
        "csmShadowMapArray": 10,
        "pointShadowMaps": 20,
        "cubeMap": 9,
        "shadowMap": 8,
        "lightGridTex": 29,
    },
    "water.frag": {
        "normalMap": 1,
        "skyBox": 7,
        "skyTex2D": 9,
    },
    "gfx_ssr.frag": {
        "depthMap": 3,
        "colorMap": 4,
        "hizMap": 22,
        "envMap": 24,
    },
}


def capture(run, cluster_off=False):
    preset = water_refraction_check.scene()
    preset["state"].update({
        "ENABLE_WATER": True,
        "ENABLE_SSR": True,
        "ENABLE_SSR_AUXVIEW": False,
        "ENABLE_BLOOM": False,
        "ENABLE_TAA": False,
        "ENABLE_SSAO": False,
        "ENABLE_SHADOWS": True,
    })
    source = run / "input.json"
    source.write_text(json.dumps(preset))
    environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_PRESET_LOAD": str(source),
        "GX_T_SAMPLER_AUDIT": "1",
        "GX_T_BLOOM": "0",
        "GX_T_TAA": "0",
        "GX_T_SSAO": "0",
        **({"GX_NO_CLUSTER": "1"} if cluster_off else {}),
    }, clean=True)
    result = audit.run_scene(
        "--gfx", environment, width=640, height=480, fps=None, frames=12,
        timeout=180, check=True, extra_args=("--gfx-editor",))
    return audit.strip_ansi(result.stdout or "")


def terrain_capture(run):
    model = run / "terrain.glb"
    secondary = run / "secondary.png"
    detail = run / "detail.png"
    Image.new("RGB", (8, 8), (0, 0, 255)).save(secondary)
    Image.new("RGB", (8, 8), (64, 64, 64)).save(detail)
    owned_fixture(model)
    entries = [
        {"material": "owned_panel_" + str(panel), "terrainBlend": True,
         "terrainAlbedoMap": str(secondary), "terrainDetailScale": 0.1,
         "terrainDetailMap": str(detail)}
        for panel in (0, 1)
    ]
    model.with_suffix(".materials.json").write_text(
        json.dumps({"materials": entries}))
    preset = label_fixture()
    preset["state"].update({
        "ENABLE_SHADOWS": False,
        "ENABLE_LIGHTING_AMBIENT": True,
        "ENABLE_LIGHTING_DIFFUSE": True,
        "ENABLE_LIGHTING_SPECULAR": False,
        "ENABLE_MAP_ALBEDO": True,
        "ENABLE_CLUSTERED": True,
        "shaderQuality": 1,
    })
    preset["sun"] = {"dir": [0, 0, 1], "color": [255, 255, 255, 255],
                     "brightness": 2.0, "diffuseFactor": 1.0,
                     "specularFactor": 0.0}
    preset["camera"] = {"position": [0, 0, -8], "target": [0, 0, 0],
                        "up": [0, 1, 0], "fovy": 45, "projection": 0}
    preset["models"] = [{
        "path": str(model),
        "params": {"pos": [0, 0, 0], "scale": [1, 1, 1],
                   "textVisible": False, "usePBR": False,
                   "hasAlbedoMap": True,
                   "albedoTint": [255, 255, 255, 255],
                   "specularColor": [0, 0, 0, 255]},
    }]
    source = run / "terrain.json"
    source.write_text(json.dumps(preset))
    environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_PRESET_LOAD": str(source),
        "GX_T_SAMPLER_AUDIT": "1",
        # The preset loads after the startup shaders, so dump once the
        # clustered terrain-blend model has drawn.
        "GX_T_SAMPLER_AUDIT_FRAME": "6",
    }, clean=True)
    result = audit.run_scene(
        "--gfx", environment, width=640, height=480, fps=None, frames=12,
        timeout=180, check=True, extra_args=("--gfx-editor",))
    return audit.strip_ansi(result.stdout or "")


def parse(log):
    # Each contiguous program dump is a snapshot. Keep distinct program IDs
    # (even with the same filename) separate and replace an older snapshot of
    # the same (label, program) with its latest event.
    events = []
    current_key = None
    current = None
    for label, program, name, unit, kind in TRACE_RE.findall(log):
        key = (Path(label).name, int(program))
        if key != current_key:
            current = {}
            events.append((key, current))
            current_key = key
        current[name] = (int(unit), int(kind, 16))
    snapshots = {}
    for key, samplers in events:
        snapshots[key] = dict(samplers)
    return snapshots


def validate_snapshot(label, program, samplers, required=(),
                      expected_units=None, expected_types=None):
    missing = [name for name in required if name not in samplers]
    if missing:
        raise RuntimeError(
            f"{label} program {program}: missing samplers {missing}")
    by_unit = {}
    for name, (unit, kind) in samplers.items():
        if unit < 0 or unit > MAX_UNIT:
            raise RuntimeError(
                f"{label} program {program}: sampler units out of range "
                f"[({name}, {unit})]")
        by_unit.setdefault(unit, set()).add(kind)
    conflicts = {unit: sorted(kinds)
                 for unit, kinds in by_unit.items() if len(kinds) > 1}
    if conflicts:
        raise RuntimeError(
            f"{label} program {program}: mixed sampler types on unit(s) "
            f"{conflicts}")
    for name, kind in (expected_types or {}).items():
        if name in samplers and samplers[name][1] != kind:
            raise RuntimeError(
                f"{label} program {program}: sampler {name} type "
                f"0x{samplers[name][1]:x} != 0x{kind:x}")
    for name, unit in (expected_units or {}).items():
        actual = samplers.get(name)
        if actual is None or actual[0] != unit:
            raise RuntimeError(
                f"{label} program {program}: {name} unit "
                f"{actual[0] if actual is not None else None} != {unit}")


def validate_label(snapshots, label, required=(), expected_units=None,
                   expected_types=None):
    matches = [(program, samplers)
               for (name, program), samplers in snapshots.items()
               if name == label]
    if not matches:
        raise RuntimeError(f"{label}: no linked-program sampler trace")
    for program, samplers in sorted(matches):
        validate_snapshot(label, program, samplers, required,
                          expected_units, expected_types)
    return matches


def validate_label_any(snapshots, label, required=(), expected_units=None,
                       expected_types=None):
    matches = [(program, samplers)
               for (name, program), samplers in snapshots.items()
               if name == label]
    if not matches:
        raise RuntimeError(f"{label}: no linked-program sampler trace")
    for program, samplers in sorted(matches):
        validate_snapshot(label, program, samplers, (),
                          None, expected_types)
    valid = []
    for program, samplers in sorted(matches):
        try:
            validate_snapshot(label, program, samplers, required,
                              expected_units, expected_types)
        except RuntimeError:
            continue
        valid.append((program, samplers))
    if not valid:
        raise RuntimeError(
            f"{label}: no snapshot satisfies the required interface")
    return valid


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    try:
        log = capture(run)
        (run / "renderer.log").write_text(log)
        programs = parse(log)
        terrain_log = terrain_capture(run)
        (run / "terrain.log").write_text(terrain_log)
        terrain_programs = parse(terrain_log)
        cluster_log = capture(run, cluster_off=True)
        (run / "cluster_off.log").write_text(cluster_log)
        cluster_programs = parse(cluster_log)
        total = 0
        for label, required in REQUIRED.items():
            matches = validate_label(
                programs, label, required, EXPECTED_UNITS.get(label),
                EXPECTED_TYPES.get(label))
            total += sum(len(samplers) for _program, samplers in matches)
        terrain_matches = validate_label_any(
            terrain_programs, "standard.frag",
            ("terrainDetailMap", "terrainAlbedoMap", "lightGridTex"),
            TERRAIN_UNITS, EXPECTED_TYPES["standard.frag"])
        terrain = {name: unit for name, (unit, _kind)
                   in sorted(terrain_matches)[-1][1].items()}
        if terrain["terrainDetailMap"] == terrain["lightGridTex"]:
            raise RuntimeError("terrain detail shares the Forward+ grid unit")
        validate_label_any(
            cluster_programs, "standard.frag", ("lightGridTex",),
            {"lightGridTex": 29}, EXPECTED_TYPES["standard.frag"])
        labels = sorted({label for label, _program in programs})
        print("PROGRAM_SAMPLER: PASS "
              f"programs={labels} samplers={total} "
              f"maxUnit={MAX_UNIT}")
        print("PROGRAM_SAMPLER_TERRAIN: PASS "
              f"detail={terrain['terrainDetailMap']} "
              f"albedo={terrain['terrainAlbedoMap']} "
              f"grid={terrain['lightGridTex']}")
        print("PROGRAM_SAMPLER_CLUSTER_OFF: PASS grid=29")
        return 0
    except (OSError, RuntimeError, ValueError) as error:
        print(f"PROGRAM_SAMPLER: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
