#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: load-capacity benchmark. Adds deterministic simple cubes, local lights,
#   planar mirrors or high-poly models and reports frame statistics and the
#   interpolated load where target/half-target FPS budgets are crossed.
"""Advisory capacity benchmark for renderer object and effect loads."""

import argparse
import csv
import json
import math
import struct
import subprocess
import sys
import time
from pathlib import Path

import audit_common as audit
import gfx_benchmark as bench

ROOT = audit.ROOT
DEFAULT_BIN = ROOT / "build" / "gX_build"
DEFAULT_OUT = Path("/tmp/opencode/gfx_capacity_benchmark")
CUBE_PATH = ROOT / "resources" / "model" / "primitive" / "cube.glb"
EMPTY_PRESET = ROOT / "resources" / "tools" / "empty.json"
GPU_DRAIN = 16
ENGINE_LIMITS = {"lights": 32, "mirrors": 6}
DEFAULT_LEVELS = {
    "lights": [0, 4, 8, 16, 24, 32],
    "cubes": [0, 16, 32, 64, 128, 256, 512, 1024],
    "mirrors": [0, 1, 2, 3, 4, 5, 6],
    "highpoly": [0, 1, 2, 4, 8, 16, 32, 64, 128, 256, 512],
}


def base_document():
    doc = json.loads(EMPTY_PRESET.read_text())
    doc["name"] = "Capacity benchmark"
    doc["description"] = "Generated load-scaling fixture"
    doc["models"] = []
    doc["lights"] = []
    doc["textures"] = []
    doc["cameras"] = []
    doc["camera"] = {
        "position": [0.0, 2.0, -8.0],
        "target": [0.0, 0.0, 0.0],
        "up": [0.0, 1.0, 0.0],
        "fovy": 45.0,
        "projection": 0,
    }
    state = doc.setdefault("state", {})
    state.update({
        "ENABLE_LIGHTING_AMBIENT": True,
        "ENABLE_LIGHTING_DIFFUSE": True,
        "ENABLE_LIGHTING_SPECULAR": True,
        "ENABLE_MAP_ALBEDO": True,
        "ENABLE_MAP_NORMAL": True,
        "ENABLE_FLAT": False,
        "ENABLE_GOURAUD": False,
        "ENABLE_PHONG": True,
        "ENABLE_FOG": False,
        "ENABLE_SHADOWS": False,
        "ENABLE_POINT_SHADOWS": False,
        "ENABLE_LAYERED_SHADOWS": False,
        "ENABLE_COOKIES": False,
        "ENABLE_REFLECTIONS": False,
        "ENABLE_PLANAR_REFLECTIONS": False,
        "ENABLE_SKYBOX": False,
        "ENABLE_PROCEDURAL_SKY": False,
        "ENABLE_SSR": False,
        "ENABLE_SSR_AUXVIEW": False,
        "ENABLE_SSAO": False,
        "ENABLE_ENV_AMBIENT": False,
        "ENABLE_BLOOM": False,
        "ENABLE_TAA": False,
        "ENABLE_FXAA": False,
        "ENABLE_MOTION_BLUR": False,
        "ENABLE_DOF": False,
        "ENABLE_WATER": False,
        "ENABLE_DECALS": False,
        "ENABLE_PARTICLES": False,
        "ENABLE_VOLUME_FOG": False,
        "ENABLE_LENS_FLARE": False,
        "ENABLE_GODRAYS": False,
        "ENABLE_SPLAT": False,
        "ENABLE_SNOWFALL": False,
        "ENABLE_RAIN": False,
        "ENABLE_FOGSPRITE": False,
        "ENABLE_GEO_DEMO": False,
        "ENABLE_CLUSTERED": True,
        "ENABLE_LED_CLUSTER": False,
        "ENABLE_FRUSTUM_CULLING": False,
        "ENABLE_OCCLUSION_CULLING": False,
        "shaderQuality": 0,
        "textureFilter": 1,
        "msaaLevel": 0,
        "exposure": 1.0,
    })
    doc["sun"] = {
        "type": 0,
        "dir": [1.0, -1.0, 1.0],
        "color": [255, 255, 255, 255],
        "brightness": 1.0,
        "diffuseFactor": 1.0,
        "specularFactor": 1.0,
        "castShadows": False,
    }
    doc["sky"] = {"color": [16, 18, 24, 255], "strength": 0.25}
    return doc


def cube_model(pos, scale, rotations=(0.0, 0.0, 0.0), **params):
    values = {
        "pos": list(pos),
        "scale": list(scale),
        "rotation": list(rotations),
        "textVisible": False,
        "usePBR": False,
    }
    values.update(params)
    return {"path": str(CUBE_PATH), "params": values}


def grid_positions(count, radius_x=2.7, radius_y=1.8, z=0.0):
    if count <= 0:
        return []
    cols = int(math.ceil(math.sqrt(count)))
    rows = int(math.ceil(count / cols))
    dx = (2.0 * radius_x / (cols - 1)) if cols > 1 else 0.0
    dy = (2.0 * radius_y / (rows - 1)) if rows > 1 else 0.0
    positions = []
    for index in range(count):
        col = index % cols
        row = index // cols
        x = -radius_x + col * dx
        y = -radius_y + row * dy
        positions.append((x, y, z))
    return positions


def light_entry(index, position):
    mode_palette = [(255, 80, 60), (80, 255, 120), (80, 140, 255),
                    (255, 200, 70), (220, 90, 255), (90, 240, 255)]
    color = mode_palette[index % len(mode_palette)]
    return {
        "type": 1,
        "sun": False,
        "pos": list(position),
        "dir": [0.0, -1.0, 0.0],
        "fov": 60.0,
        "color": list(color) + [255],
        "diffuseTint": list(color) + [255],
        "specularTint": list(color) + [255],
        "brightness": 1.2,
        "diffuseFactor": 1.0,
        "specularFactor": 1.0,
        "attenConst": 1.0,
        "attenLinear": 0.09,
        "attenQuad": 0.032,
        "castShadows": False,
        "shadowSize": 512,
        "shadowFov": 90.0,
        "shadowFar": 50.0,
        "shadowRange": 0.0,
        "cookieEnabled": False,
    }


def write_highpoly_glb(path, grid):
    if grid < 2:
        raise RuntimeError("high-poly grid must be at least 2")
    positions = []
    normals = []
    for row in range(grid + 1):
        for col in range(grid + 1):
            x = -2.0 + 4.0 * col / grid
            y = -2.0 + 4.0 * row / grid
            positions.extend((x, y, 0.0))
            normals.extend((0.0, 0.0, -1.0))
    indices = []
    stride = grid + 1
    for row in range(grid):
        for col in range(grid):
            a = row * stride + col
            b = a + 1
            c = a + stride
            d = c + 1
            indices.extend((a, c, b, b, c, d))
    if max(indices) > 0xFFFF:
        raise RuntimeError("high-poly fixture exceeds 16-bit index limit")
    pos_bytes = struct.pack("<%df" % len(positions), *positions)
    norm_bytes = struct.pack("<%df" % len(normals), *normals)
    idx_bytes = struct.pack("<%dH" % len(indices), *indices)
    chunks = []
    offset = 0
    views = []
    for raw, target in ((pos_bytes, 34962), (norm_bytes, 34962),
                        (idx_bytes, 34963)):
        views.append({"buffer": 0, "byteOffset": offset,
                      "byteLength": len(raw), "target": target})
        chunks.append(raw)
        offset += len(raw)
        pad = (-offset) % 4
        if pad:
            chunks.append(b"\0" * pad)
            offset += pad
    binary = b"".join(chunks)
    accessors = [
        {"bufferView": 0, "componentType": 5126, "count": len(positions) // 3,
         "type": "VEC3", "min": [-2.0, -2.0, 0.0], "max": [2.0, 2.0, 0.0]},
        {"bufferView": 1, "componentType": 5126, "count": len(normals) // 3,
         "type": "VEC3"},
        {"bufferView": 2, "componentType": 5123, "count": len(indices),
         "type": "SCALAR"},
    ]
    doc = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [{
            "attributes": {"POSITION": 0, "NORMAL": 1},
            "indices": 2, "material": 0}]}],
        "materials": [{
            "name": "capacity_highpoly",
            "doubleSided": True,
            "pbrMetallicRoughness": {
                "baseColorFactor": [0.75, 0.75, 0.75, 1.0],
                "metallicFactor": 0.0,
                "roughnessFactor": 0.8,
            },
        }],
        "buffers": [{"byteLength": len(binary)}],
        "bufferViews": views,
        "accessors": accessors,
    }
    json_bytes = json.dumps(doc, separators=(",", ":")).encode("utf-8")
    json_bytes += b" " * ((-len(json_bytes)) % 4)
    binary += b"\0" * ((-len(binary)) % 4)
    total = 12 + 8 + len(json_bytes) + 8 + len(binary)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        struct.pack("<4sII", b"glTF", 2, total)
        + struct.pack("<II", len(json_bytes), 0x4E4F534A) + json_bytes
        + struct.pack("<II", len(binary), 0x004E4942) + binary)


def grid_cell(count, radius_x, radius_y):
    if count <= 0:
        return 2.0 * radius_x, 2.0 * radius_y
    cols = max(1, int(math.ceil(math.sqrt(count))))
    rows = max(1, int(math.ceil(count / cols)))
    cell_x = (2.0 * radius_x / (cols - 1)) if cols > 1 else 2.0 * radius_x
    cell_y = (2.0 * radius_y / (rows - 1)) if rows > 1 else 2.0 * radius_y
    return cell_x, cell_y


def build_document(mode, level, assets, highpoly_grid):
    doc = base_document()
    if mode == "lights":
        doc["models"] = [
            cube_model((0.0, -0.5, 2.0), (8.0, 5.0, 0.1)),
            cube_model((0.0, 0.0, 0.0), (0.6, 0.6, 0.6)),
        ]
        positions = grid_positions(level, radius_x=2.6, radius_y=1.5, z=-1.0)
        doc["lights"] = [light_entry(i, pos) for i, pos in enumerate(positions)]
        if level:
            doc["state"]["ENABLE_LIGHTING_AMBIENT"] = False
    elif mode == "cubes":
        cell_x, cell_y = grid_cell(level, 3.0, 2.0)
        scale = min(0.28, max(0.05, 0.75 * min(cell_x, cell_y)))
        doc["models"] = [
            cube_model(pos, (scale, scale, scale))
            for pos in grid_positions(level, radius_x=3.0, radius_y=2.0, z=0.0)
        ]
    elif mode == "mirrors":
        doc["models"] = [
            cube_model((0.0, -0.7, 0.0), (0.5, 0.5, 0.5)),
            cube_model((1.2, 0.2, 0.5), (0.4, 0.4, 0.4)),
            cube_model((-1.1, 0.0, 0.2), (0.45, 0.45, 0.45)),
            cube_model((0.2, 0.7, 0.8), (0.35, 0.35, 0.35)),
        ]
        for index in range(level):
            height = -1.0 - index * 0.18
            doc["models"].append(cube_model(
                (0.0, height, 0.0), (4.8, 0.02, 4.8),
                planarReflection=True,
                reflectionNormal=[0.0, 1.0, 0.0],
                reflectionPlaneHeight=height,
                receiveSSR=False))
        if level:
            doc["state"]["ENABLE_PLANAR_REFLECTIONS"] = True
    elif mode == "highpoly":
        cell_x, cell_y = grid_cell(level, 2.8, 2.0)
        scale = min(0.6, max(0.03, 0.85 * min(cell_x, cell_y) / 4.0))
        positions = grid_positions(level, radius_x=2.8, radius_y=2.0, z=0.0)
        doc["models"] = [
            {"path": str(assets), "params": {
                "pos": list(pos), "scale": [scale, scale, scale],
                "rotation": [0.0, 0.0, 0.0], "textVisible": False,
                "usePBR": False}}
            for pos in positions
        ]
    else:
        raise RuntimeError("unknown capacity mode: %s" % mode)
    return doc


def run_one(binary, preset, mode, level, repeat, args, output):
    directory = output / mode / ("load-%04d" % level) / ("repeat-%02d" % repeat)
    directory.mkdir(parents=True, exist_ok=True)
    cpu_path = directory / "cpu.csv"
    gpu_path = directory / "gpu.csv"
    log_path = directory / "run.log"
    for path in (cpu_path, gpu_path, log_path):
        if path.exists():
            path.unlink()
    total_frames = args.warmup + args.frames + GPU_DRAIN
    env = audit.scene_env({
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_FIXED_DT": "%.12f" % (1.0 / args.target_fps),
        "GX_BENCHMARK_CPU_CSV": str(cpu_path),
        "GX_BENCHMARK_UNCAPPED": "1",
        "GX_BENCHMARK_NO_FLUSH": "1",
        "GX_TOOLS_CLOSE_AT": "8",
        "GX_T_HUD": "0",
        "GX_NO_SETTINGS_SAVE": "1",
    }, clean=True)
    result = audit.run_scene(
        "--gfx", env, binary=str(binary), width=args.width,
        height=args.height, fps=None, frames=total_frames,
        timeout=args.timeout, check=False,
        extra_args=("--gfx-editor", "--gfx-profile=" + str(gpu_path)))
    (log_path).write_text(audit.strip_ansi(result.stdout or ""))
    if result.returncode != 0:
        raise RuntimeError("%s load %d repeat %d exited %d\n%s" % (
            mode, level, repeat, result.returncode,
            (audit.strip_ansi(result.stdout or ""))[-2000:]))
    cpu = bench.read_cpu_window(str(cpu_path), args.warmup, args.frames)
    gpu, stages, metadata = bench.read_gpu_profile(
        str(gpu_path), args.warmup, args.frames)
    return cpu, gpu, stages, metadata


def summarize_row(mode, level, repeat_data):
    cpu = [value for data in repeat_data for value in data[0]]
    gpu = [value for data in repeat_data for value in data[1]]
    stages = {}
    for data in repeat_data:
        for name, values in data[2].items():
            stages.setdefault(name, []).extend(values)
    per_repeat = []
    for cpu_values, gpu_values, _, _ in repeat_data:
        per_repeat.append({
            "cpu": bench.statistics(cpu_values),
            "gpu": bench.statistics(gpu_values),
        })
    return {
        "mode": mode,
        "load": level,
        "repeats": len(repeat_data),
        "cpu": bench.statistics(cpu),
        "gpu": bench.statistics(gpu),
        "fps_median": 1000.0 / bench.statistics(gpu)["median_ms"],
        "fps_p95": 1000.0 / bench.statistics(gpu)["p95_ms"],
        "gpu_stages": {
            name: bench.statistics(values)
            for name, values in stages.items()
        },
        "per_repeat": per_repeat,
    }


def capacity_for(rows, budget_ms, source, metric):
    ordered = sorted(rows, key=lambda row: row["load"])
    last_pass = None
    first_fail = None
    for row in ordered:
        value = row[source][metric]
        if value <= budget_ms:
            last_pass = (row["load"], value)
        else:
            first_fail = (row["load"], value)
            break
    if first_fail is None:
        if last_pass is None:
            return {"status": "no-pass", "capacity": None,
                    "tested_max": ordered[-1]["load"] if ordered else None}
        return {"status": "capped", "capacity": last_pass[0],
                "tested_max": ordered[-1]["load"]}
    if last_pass is None:
        return {"status": "below-first", "capacity": 0,
                "first_fail": first_fail[0]}
    pass_load, pass_ms = last_pass
    fail_load, fail_ms = first_fail
    if fail_ms <= pass_ms:
        estimate = pass_load
    else:
        estimate = pass_load + (budget_ms - pass_ms) / (fail_ms - pass_ms) * (
            fail_load - pass_load)
    return {
        "status": "bracketed",
        "capacity": round(estimate, 3),
        "last_pass": pass_load,
        "first_fail": fail_load,
        "last_pass_ms": pass_ms,
        "first_fail_ms": fail_ms,
    }


def parse_levels(raw):
    if raw is None:
        return {key: list(value) for key, value in DEFAULT_LEVELS.items()}
    try:
        parsed = json.loads(raw)
    except ValueError as error:
        raise RuntimeError("--levels must be JSON object") from error
    if not isinstance(parsed, dict):
        raise RuntimeError("--levels must be a JSON object")
    result = {key: list(value) for key, value in DEFAULT_LEVELS.items()}
    for key, values in parsed.items():
        if key not in result:
            raise RuntimeError("unknown level mode: %s" % key)
        result[key] = sorted({int(value) for value in values
                              if int(value) >= 0})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default=str(DEFAULT_OUT))
    parser.add_argument("--binary", default=str(DEFAULT_BIN))
    parser.add_argument("--modes", default="lights,cubes,mirrors,highpoly")
    parser.add_argument("--levels", default=None,
                        help="JSON object overriding levels per mode")
    parser.add_argument("--width", type=int, default=1024)
    parser.add_argument("--height", type=int, default=768)
    parser.add_argument("--target-fps", type=float, default=60.0)
    parser.add_argument("--warmup", type=int, default=20)
    parser.add_argument("--frames", type=int, default=30)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--highpoly-grid", type=int, default=80)
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--check", action="store_true",
                        help="reject invalid timing rows but do not gate FPS")
    args = parser.parse_args()
    if args.quick:
        args.warmup = min(args.warmup, 8)
        args.frames = min(args.frames, 16)
        args.repeats = 1
    binary = Path(args.binary).resolve()
    if not binary.is_file():
        print("GFX_CAPACITY_BENCHMARK: missing binary %s" % binary,
              file=sys.stderr)
        return 1
    if (args.warmup < 0 or args.frames <= 0 or args.repeats <= 0
            or args.width <= 0 or args.height <= 0 or args.target_fps <= 0):
        print("GFX_CAPACITY_BENCHMARK: invalid dimension/frame parameters",
              file=sys.stderr)
        return 1
    modes = [item.strip() for item in args.modes.split(",") if item.strip()]
    unknown = [mode for mode in modes if mode not in DEFAULT_LEVELS]
    if unknown or not modes:
        print("GFX_CAPACITY_BENCHMARK: unknown mode(s): %s" %
              ", ".join(unknown), file=sys.stderr)
        return 1
    try:
        levels = parse_levels(args.levels)
    except RuntimeError as error:
        print("GFX_CAPACITY_BENCHMARK: %s" % error, file=sys.stderr)
        return 1
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    assets = output / "assets" / "capacity_highpoly.glb"
    if "highpoly" in modes:
        write_highpoly_glb(assets, args.highpoly_grid)
    budgets = {
        "target_fps": args.target_fps,
        "target_frame_ms": 1000.0 / args.target_fps,
        "half_fps": args.target_fps * 0.5,
        "half_frame_ms": 2000.0 / args.target_fps,
    }
    preset = output / "capacity_base.json"
    report = {
        "schema": 1,
        "advisory": True,
        "binary": str(binary),
        "resolution": [args.width, args.height],
        "warmup": args.warmup,
        "measured_frames": args.frames,
        "repeats": args.repeats,
        "budgets": budgets,
        "highpoly_grid": args.highpoly_grid,
        "highpoly_triangles": args.highpoly_grid * args.highpoly_grid * 2,
        "engine_limits": ENGINE_LIMITS,
        "rows": {},
        "capacities": {},
    }
    started = time.perf_counter()
    for mode in modes:
        rows = []
        for level in levels[mode]:
            doc = build_document(mode, level, assets, args.highpoly_grid)
            preset.write_text(json.dumps(doc))
            repeat_data = []
            for repeat in range(args.repeats):
                repeat_data.append(run_one(
                    binary, preset, mode, level, repeat, args, output))
            row = summarize_row(mode, level, repeat_data)
            rows.append(row)
            print("%-8s load=%-4d CPU p50=%.3f p95=%.3f | "
                  "GPU p50=%.3f p95=%.3f ms (%.1f/%.1f fps)" % (
                      mode, level, row["cpu"]["median_ms"],
                      row["cpu"]["p95_ms"], row["gpu"]["median_ms"],
                      row["gpu"]["p95_ms"], row["fps_median"],
                      row["fps_p95"]))
        report["rows"][mode] = rows
        report["capacities"][mode] = {}
        for source in ("gpu", "cpu"):
            for metric in ("median_ms", "p95_ms"):
                key = "%s_%s" % (source, metric)
                report["capacities"][mode][key] = {
                    "target": capacity_for(rows,
                        budgets["target_frame_ms"], source, metric),
                    "half": capacity_for(rows,
                        budgets["half_frame_ms"], source, metric),
                }
                target = report["capacities"][mode][key]["target"]
                half = report["capacities"][mode][key]["half"]
                print("  %s: target=%s half=%s" % (
                    key, target.get("capacity"), half.get("capacity")))
    if args.check:
        expected = args.frames * args.repeats
        for mode in modes:
            for row in report["rows"][mode]:
                if row["cpu"]["count"] != expected or row["gpu"]["count"] != expected:
                    raise RuntimeError("capacity row count mismatch: %s %d" % (
                        mode, row["load"]))
    report["wall_seconds"] = round(time.perf_counter() - started, 2)
    (output / "report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n")
    lines = [
        "# GFX capacity benchmark",
        "",
        "Advisory timing only (%dx%d, target %.1f fps, %d repeat(s))." % (
            args.width, args.height, args.target_fps, args.repeats),
        "",
        "Engine/suite limits: lights=%d, planar mirrors=%d. `capped` means "
        "the tested maximum stayed inside budget." % (
            ENGINE_LIMITS["lights"], ENGINE_LIMITS["mirrors"]),
        "",
    ]
    for mode in modes:
        cap = report["capacities"][mode]
        lines.append("## %s" % mode)
        lines.append("")
        lines.append("| load | CPU p50 ms | CPU p95 ms | GPU p50 ms | GPU p95 ms | FPS p50 | FPS p95 |")
        lines.append("|---:|---:|---:|---:|---:|---:|---:|")
        for row in report["rows"][mode]:
            lines.append("| %d | %.3f | %.3f | %.3f | %.3f | %.1f | %.1f |" % (
                row["load"], row["cpu"]["median_ms"], row["cpu"]["p95_ms"],
                row["gpu"]["median_ms"], row["gpu"]["p95_ms"],
                row["fps_median"], row["fps_p95"]))
        lines.append("")
        lines.append("| metric | target capacity | half-target capacity |")
        lines.append("|---|---:|---:|")
        for key in ("gpu_median_ms", "gpu_p95_ms", "cpu_median_ms",
                    "cpu_p95_ms"):
            target = cap[key]["target"]
            half = cap[key]["half"]
            lines.append("| %s | %s | %s |" % (
                key, target.get("capacity"), half.get("capacity")))
        lines.append("")
        lines.append("Capacities: `%s`" % json.dumps(cap, sort_keys=True))
        lines.append("")
    (output / "summary.md").write_text("\n".join(lines) + "\n")
    print("GFX_CAPACITY_BENCHMARK: ADVISORY")
    print("  report: %s" % (output / "report.json"))
    print("  summary: %s" % (output / "summary.md"))
    print("  wall: %.2fs" % report["wall_seconds"])
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as error:
        print("GFX_CAPACITY_BENCHMARK: FAIL — %s" % error, file=sys.stderr)
        sys.exit(1)
