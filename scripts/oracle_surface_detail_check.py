#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: P2/oracle — first raster-vs-CPU surface-detail comparator. It compares
#    deterministic primary-hit coverage, linear view depth and shading normal
#    on the pinned reflectrow fixture, with the existing frame-addressed RT
#    dumps. Color remains a separate supplementary oracle lane.
"""Compare raster primary surface AOVs against the CPU oracle."""

import argparse
import json
import math
from pathlib import Path
import sys

import numpy as np

import audit_common as audit
import image_stats as stats
import oracle_cpu_path as oracle
from gfx_buffer_audit import read_dump


WIDTH = 48
HEIGHT = 32
FRAME = 40
NEAR = 0.1
FAR = 1000.0
MIN_INTERIOR = 100
MIN_BACKGROUND = 32
DEPTH_BOUNDS = (0.0, 30.0)
COVERAGE_COLLAR_RADIUS = 1
DEPTH_P95_REL = 5.0e-4
DEPTH_MAX_REL = 2.0e-3
NORMAL_P95_DEG = 0.25
NORMAL_MAX_DEG = 1.0


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def scene_environment(dump_dir):
    return audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_MSAA": "0",
        "GX_T_MSAA_DEPTH_DUMP": "1",
        "GX_RT_VIEW": "normal",
        "GX_RT_DUMP_DIR": str(dump_dir),
        "GX_RT_DUMP_FRAME": str(FRAME),
        "GX_RT_DUMP_COUNT": "1",
        "GX_T_SSR": "1",
        "GX_SSR_NORMALS": "1",
        "GX_T_SSR_RES": "1",
        "GX_T_BLOOM": "1",
        "GX_T_BLOOMINT": "0",
        "GX_T_SSAO": "0",
        "GX_SSGI": "0",
        "GX_T_SHADOWS": "0",
        "GX_T_POINT_SHADOWS": "0",
        "GX_T_TAA": "0",
        "GX_T_FXAA": "0",
        "GX_T_FOG": "0",
        "GX_T_GODRAY": "0",
        "GX_T_PARTICLES": "0",
        "GX_T_COOKIES": "0",
        "GX_T_DOF": "0",
        "GX_T_MOTIONBLUR": "0",
        "GX_T_LENSFLARE": "0",
        "GX_T_ENVAMBIENT": "0",
        "GX_T_SKY": "0",
        "GX_T_DECALS": "0",
        "GX_T_INSTANCING": "0",
        "GX_T_FRUSTUM": "0",
        "GX_T_HUD": "0",
    }, clean=True)


def capture(directory):
    directory.mkdir(parents=True, exist_ok=True)
    environment = scene_environment(directory)
    result = audit.run_scene(
        "--reflectrow", environment, width=WIDTH, height=HEIGHT, fps=None,
        frames=FRAME + 2, timeout=180, check=False,
        extra_args=("--preset", "2"))
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log, encoding="utf-8")
    require(result.returncode == 0,
            f"raster capture exited {result.returncode}")
    lowered = log.lower()
    require("gl_invalid" not in lowered and "compile failed" not in lowered
            and "link failed" not in lowered,
            "raster capture reported a GL/shader error")
    require(f"RT_DUMP: normal frame={FRAME} {WIDTH}x{HEIGHT} channels=4"
            in log, "normal RT dump was not produced")
    require(f"RT_DUMP: msaa_resolved_depth frame={FRAME} "
            f"{WIDTH}x{HEIGHT} channels=1" in log,
            "resolved scene depth dump was not produced")
    normal = read_dump(directory / f"normal_{FRAME:06d}.gxrt")[::-1]
    depth = read_dump(
        directory / f"msaa_resolved_depth_{FRAME:06d}.gxrt")[::-1, :, 0]
    require(normal.shape == (HEIGHT, WIDTH, 4),
            "normal dump has an unexpected extent")
    require(depth.shape == (HEIGHT, WIDTH),
            "depth dump has an unexpected extent")
    require(np.isfinite(normal).all() and np.isfinite(depth).all(),
            "raster AOV dump contains non-finite samples")
    return {"directory": directory, "normal": normal, "depth": depth,
            "log": log}


def linear_depth(device_depth):
    #opencode: standard GL perspective inverse: near*far/(far - z*(far-near)).
    return FAR * NEAR / (FAR - device_depth * (FAR - NEAR))


def decode_normals(raw):
    coverage = raw[:, :, 3] > 0.5
    normals = raw[:, :, :3] * 2.0 - 1.0
    length = np.linalg.norm(normals, axis=2)
    valid = coverage & (length > 0.5)
    normals[valid] /= length[valid, None]
    return valid, normals


def erode(mask, radius=1):
    result = np.asarray(mask, dtype=bool).copy()
    for _ in range(radius):
        padded = np.pad(result, 1, constant_values=False)
        result = (padded[1:-1, 1:-1] & padded[:-2, 1:-1]
                  & padded[2:, 1:-1] & padded[1:-1, :-2]
                  & padded[1:-1, 2:])
    return result


def dilate(mask, radius=1):
    result = np.asarray(mask, dtype=bool).copy()
    for _ in range(radius):
        padded = np.pad(result, 1, constant_values=False)
        result = (padded[1:-1, 1:-1] | padded[:-2, 1:-1]
                  | padded[2:, 1:-1] | padded[1:-1, :-2]
                  | padded[1:-1, 2:])
    return result


def discontinuity(cpu):
    depth = cpu["depth_view"]
    normals = cpu["normal"]
    coverage = cpu["coverage"]
    jumps = np.zeros_like(coverage)
    for axis in (0, 1):
        if axis == 0:
            valid = coverage[1:, :] & coverage[:-1, :]
            delta = np.abs(depth[1:, :] - depth[:-1, :])
            scale = np.maximum(np.minimum(depth[1:, :], depth[:-1, :]), NEAR)
            depth_jump = delta / scale > 0.1
            dot = np.sum(normals[1:, :] * normals[:-1, :], axis=2)
            normal_jump = dot < math.cos(math.radians(30.0))
            jumps[1:, :] |= valid & (depth_jump | normal_jump)
        else:
            valid = coverage[:, 1:] & coverage[:, :-1]
            delta = np.abs(depth[:, 1:] - depth[:, :-1])
            scale = np.maximum(np.minimum(depth[:, 1:], depth[:, :-1]), NEAR)
            depth_jump = delta / scale > 0.1
            dot = np.sum(normals[:, 1:] * normals[:, :-1], axis=2)
            normal_jump = dot < math.cos(math.radians(30.0))
            jumps[:, 1:] |= valid & (depth_jump | normal_jump)
    return dilate(jumps, 1)


def coverage_collar(cpu_coverage, boundary):
    #ai: only CPU-derived silhouette and discontinuity pixels may disagree;
    #    everything else must match exactly.
    inner = erode(cpu_coverage, COVERAGE_COLLAR_RADIUS)
    outer = dilate(cpu_coverage, COVERAGE_COLLAR_RADIUS)
    return (outer & ~inner) | boundary


def coverage_gate(cpu_coverage, depth_coverage, normal_coverage, boundary):
    allowed = coverage_collar(cpu_coverage, boundary)
    depth_xor = cpu_coverage ^ depth_coverage
    normal_xor = cpu_coverage ^ normal_coverage
    depth_unexplained = depth_xor & ~allowed
    normal_unexplained = normal_xor & ~allowed
    return {
        "collar": allowed,
        "depth_xor": depth_xor,
        "normal_xor": normal_xor,
        "depth_unexplained": depth_unexplained,
        "normal_unexplained": normal_unexplained,
        "depth_unexplained_count": int(depth_unexplained.sum()),
        "normal_unexplained_count": int(normal_unexplained.sum()),
        "interior_count": int((erode(cpu_coverage, 1) & ~boundary).sum()),
    }


def angular_error(reference, actual, mask):
    first = np.clip(np.sum(reference[mask] * actual[mask], axis=1), -1.0, 1.0)
    cross = np.cross(reference[mask], actual[mask])
    return np.degrees(np.arctan2(
        np.linalg.norm(cross, axis=1), first))


def compare_arrays(first, repeat):
    return {
        "depth_exact": bool(np.array_equal(first["depth"], repeat["depth"])),
        "normal_exact": bool(np.array_equal(first["normal"], repeat["normal"])),
        "depth_max_abs": float(
            np.abs(first["depth"] - repeat["depth"]).max()),
        "normal_max_abs": float(
            np.abs(first["normal"] - repeat["normal"]).max()),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep-evidence", action="store_true",
                        help="retain a passing run directory")
    args = parser.parse_args()
    failures = []
    try:
        with audit.settings_preserved():
            with audit.scratch_run(
                    "oracle_surface_detail_check",
                    keep=args.keep_evidence) as run:
                first = capture(run / "capture")
                repeat = capture(run / "repeat")
                determinism = compare_arrays(first, repeat)
                if not determinism["depth_exact"]:
                    failures.append("raster depth repeat is not exact")
                if not determinism["normal_exact"]:
                    failures.append("raster normal repeat is not exact")

                bvh, _ = oracle.make_scene(matte_fixture=True)
                cpu = oracle.surface_aovs(bvh, WIDTH, HEIGHT)
                cpu_coverage = cpu["coverage"]
                raster_depth_coverage = first["depth"] < 1.0
                normal_coverage, raster_normals = decode_normals(
                    first["normal"])
                raster_depth = linear_depth(first["depth"])
                background = int((~cpu_coverage
                                  & ~raster_depth_coverage).sum())
                if background < MIN_BACKGROUND:
                    failures.append(
                        f"background support {background} < {MIN_BACKGROUND}")

                depth_coverage = stats.coverage_stats(
                    cpu_coverage, raster_depth_coverage)
                normal_coverage_stats = stats.coverage_stats(
                    cpu_coverage, normal_coverage)
                for name, coverage in (
                        ("depth", depth_coverage),
                        ("normal", normal_coverage_stats)):
                    if not coverage["available"]:
                        failures.append(f"{name} coverage is unavailable")
                    elif coverage["xor_over_union"] is None:
                        failures.append(f"{name} coverage union is empty")

                boundary = discontinuity(cpu)
                coverage = coverage_gate(
                    cpu_coverage, raster_depth_coverage, normal_coverage,
                    boundary)
                if coverage["depth_unexplained_count"]:
                    failures.append(
                        "depth has "
                        f"{coverage['depth_unexplained_count']} unexplained "
                        "coverage XOR pixel(s) outside the CPU collar")
                if coverage["normal_unexplained_count"]:
                    failures.append(
                        "normal has "
                        f"{coverage['normal_unexplained_count']} unexplained "
                        "coverage XOR pixel(s) outside the CPU collar")

                depth_common = cpu_coverage & raster_depth_coverage
                normal_common = cpu_coverage & normal_coverage
                depth_roi = erode(depth_common, 1) & ~boundary
                normal_roi = erode(normal_common, 1) & ~boundary
                if int(depth_roi.sum()) < MIN_INTERIOR:
                    failures.append(
                        f"depth interior support {int(depth_roi.sum())}"
                        f" < {MIN_INTERIOR}")
                if int(normal_roi.sum()) < MIN_INTERIOR:
                    failures.append(
                        f"normal interior support {int(normal_roi.sum())}"
                        f" < {MIN_INTERIOR}")

                depth_delta = cpu["depth_view"] - raster_depth
                depth_relative = np.abs(depth_delta) / np.maximum(
                    np.abs(cpu["depth_view"]), NEAR)
                depth_report = stats.compare(
                    cpu["depth_view"][:, :, None],
                    raster_depth[:, :, None],
                    spec=stats.ImageSpec(
                        domain="scene-units",
                        histogram_bounds=DEPTH_BOUNDS),
                    mask=depth_roi, thresholds=(1.0e-3, 1.0e-2))
                relative_report = stats.summarize(
                    depth_relative[:, :, None],
                    spec=stats.ImageSpec(
                        domain="relative-depth",
                        histogram_bounds=(0.0, 1.0)),
                    mask=depth_roi)
                if depth_relative[depth_roi].size:
                    relative_p95 = float(np.percentile(
                        depth_relative[depth_roi], 95))
                    relative_max = float(depth_relative[depth_roi].max())
                else:
                    relative_p95 = relative_max = None
                if relative_p95 is None or relative_p95 > DEPTH_P95_REL:
                    failures.append(
                        f"depth relative P95 {relative_p95} > {DEPTH_P95_REL}")
                if relative_max is None or relative_max > DEPTH_MAX_REL:
                    failures.append(
                        f"depth relative max {relative_max} > {DEPTH_MAX_REL}")

                angle = np.zeros((HEIGHT, WIDTH), dtype=np.float64)
                if normal_roi.any():
                    angle[normal_roi] = angular_error(
                        cpu["normal"], raster_normals, normal_roi)
                angle_report = stats.summarize(
                    angle[:, :, None],
                    spec=stats.ImageSpec(
                        domain="degrees", histogram_bounds=(0.0, 180.0)),
                    mask=normal_roi)
                if normal_roi.any():
                    angle_p95 = float(np.percentile(angle[normal_roi], 95))
                    angle_max = float(angle[normal_roi].max())
                else:
                    angle_p95 = angle_max = None
                if angle_p95 is None or angle_p95 > NORMAL_P95_DEG:
                    failures.append(
                        f"normal P95 {angle_p95} > {NORMAL_P95_DEG}")
                if angle_max is None or angle_max > NORMAL_MAX_DEG:
                    failures.append(
                        f"normal max {angle_max} > {NORMAL_MAX_DEG}")

                report = {
                    "fixture": "--reflectrow --preset 2",
                    "extent": [WIDTH, HEIGHT],
                    "frame": FRAME,
                    "near": NEAR,
                    "far": FAR,
                    "background_pixels": background,
                    "determinism": determinism,
                    "depth_coverage": depth_coverage,
                    "normal_coverage": normal_coverage_stats,
                    "coverage_gate": {
                        "collar_radius": COVERAGE_COLLAR_RADIUS,
                        "interior_pixels": coverage["interior_count"],
                        "depth_unexplained": coverage[
                            "depth_unexplained_count"],
                        "normal_unexplained": coverage[
                            "normal_unexplained_count"],
                    },
                    "depth_roi": int(depth_roi.sum()),
                    "normal_roi": int(normal_roi.sum()),
                    "depth_compare": depth_report,
                    "depth_relative": relative_report,
                    "normal_angle": angle_report,
                    "thresholds": {
                        "coverage_unexplained_xor": 0,
                        "depth_p95_relative": DEPTH_P95_REL,
                        "depth_max_relative": DEPTH_MAX_REL,
                        "normal_p95_degrees": NORMAL_P95_DEG,
                        "normal_max_degrees": NORMAL_MAX_DEG,
                    },
                    "pass": not failures,
                    "failures": failures,
                }
                (run / "report.json").write_text(
                    json.dumps(report, indent=2, allow_nan=False) + "\n",
                    encoding="utf-8")
                stats.write_artifacts(
                    run / "evidence", report=report,
                    actual=cpu["depth_view"][:, :, None],
                    reference=raster_depth[:, :, None],
                    spec=stats.ImageSpec(
                        domain="scene-units",
                        histogram_bounds=DEPTH_BOUNDS),
                    masks={
                        "cpu_coverage": cpu_coverage,
                        "raster_depth_coverage": raster_depth_coverage,
                        "raster_normal_coverage": normal_coverage,
                        "depth_roi": depth_roi,
                        "normal_roi": normal_roi,
                        "coverage_collar": coverage["collar"],
                        "depth_xor": coverage["depth_xor"],
                        "normal_xor": coverage["normal_xor"],
                        "depth_unexplained": coverage["depth_unexplained"],
                        "normal_unexplained": coverage["normal_unexplained"],
                    },
                    maps={
                        "depth_relative": depth_relative,
                        "normal_angle": angle,
                    },
                    gains={
                        "amp": 0.01,
                        "signed": 0.01,
                        "heatmap": 0.01,
                        "depth_relative": 0.01,
                        "normal_angle": 5.0,
                    })
                def number(value, digits=8):
                    return "n/a" if value is None else f"{value:.{digits}f}"

                print(
                    "ORACLE_SURFACE_DETAIL "
                    f"coverage_depth={number(depth_coverage['xor_over_union'], 6)} "
                    f"coverage_normal={number(normal_coverage_stats['xor_over_union'], 6)} "
                    f"depth_p95_rel={number(relative_p95)} "
                    f"depth_max_rel={number(relative_max)} "
                    f"normal_p95_deg={number(angle_p95, 6)} "
                    f"normal_max_deg={number(angle_max, 6)} "
                    f"roi={int(depth_roi.sum())}/{int(normal_roi.sum())} "
                    f"pass={not failures}")
                if failures:
                    for failure in failures:
                        print(f"  FAIL {failure}", file=sys.stderr)
                    raise RuntimeError(
                        "oracle surface detail thresholds failed")
    except (OSError, RuntimeError) as error:
        print(f"ORACLE_SURFACE_DETAIL: FAIL - {error}", file=sys.stderr)
        return 1
    print("ORACLE_SURFACE_DETAIL: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
