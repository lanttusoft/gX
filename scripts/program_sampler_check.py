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
    # A program can be dumped more than once (load then post-frame); keep the
    # last observation so the witness reflects the bound units, not defaults.
    latest = {}
    for label, program, name, unit, kind in TRACE_RE.findall(log):
        latest[(Path(label).name, int(program), name)] = (
            int(unit), int(kind, 16))
    programs = {}
    for (label, _program, name), (unit, kind) in latest.items():
        programs.setdefault(label, []).append((name, unit, kind))
    return programs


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
        for label, required in REQUIRED.items():
            if label not in programs:
                raise RuntimeError(f"{label}: no linked-program sampler trace")
            names = {name for name, _unit, _type in programs[label]}
            missing = [name for name in required if name not in names]
            if missing:
                raise RuntimeError(f"{label}: missing samplers {missing}")
            bad = [(name, unit) for name, unit, _type in programs[label]
                   if unit < 0 or unit > MAX_UNIT]
            if bad:
                raise RuntimeError(f"{label}: sampler units out of range {bad}")
            actual = {name: unit for name, unit, _type in programs[label]}
            for name, unit in EXPECTED_UNITS.get(label, {}).items():
                if actual.get(name) != unit:
                    raise RuntimeError(
                        f"{label}: {name} unit {actual.get(name)} != {unit}")
        terrain = {name: unit for name, unit, _type
                   in terrain_programs.get("standard.frag", [])}
        for name, unit in TERRAIN_UNITS.items():
            if terrain.get(name) != unit:
                raise RuntimeError(
                    f"terrain standard: {name} unit {terrain.get(name)} != {unit}")
        if terrain["terrainDetailMap"] == terrain["lightGridTex"]:
            raise RuntimeError("terrain detail shares the Forward+ grid unit")
        if terrain["terrainDetailMap"] < 0 or terrain["terrainDetailMap"] > MAX_UNIT:
            raise RuntimeError(
                f"terrain detail unit out of range {terrain['terrainDetailMap']}")
        cluster = {name: unit for name, unit, _type
                   in cluster_programs.get("standard.frag", [])}
        if cluster.get("lightGridTex") != 29:
            raise RuntimeError(
                "cluster-off standard lightGridTex unit "
                f"{cluster.get('lightGridTex')} != 29")
        total = sum(len(entries) for entries in programs.values())
        print("PROGRAM_SAMPLER: PASS "
              f"programs={sorted(programs)} samplers={total} "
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
