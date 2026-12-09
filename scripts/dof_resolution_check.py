#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#opencode: deterministic reduced-resolution DOF check. It compares full,
#   half, and quarter blur paths over a small focus rack and repeat capture.

import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image

import audit_common as audit


OUT = audit.SCRATCH / "dof_resolution_check"
RAW = OUT / "raw"
SEED_ARGS = ("--seed", "424242")
RESOLUTIONS = {"full": "0", "half": "1", "quarter": "2"}
FOCUS_RACK = ("5.4", "5.8", "7.4")
ROUTE_RE = re.compile(
    r"DOFAUDIT rt coc=(\d+)x(\d+) blur=(\d+)x(\d+) ping=(\d+)x(\d+)")
COMPOSITE_RE = re.compile(r"DOFAUDIT composite=(\d+)x(\d+)")


def route_metrics(log, resolution):
    matches = ROUTE_RE.findall(log)
    if not matches:
        raise RuntimeError(f"{resolution}: DOF route trace missing")
    coc_w, coc_h, blur_w, blur_h, ping_w, ping_h = (
        int(value) for value in matches[-1])
    scale = {"full": 1, "half": 2, "quarter": 4}[resolution]
    expected_blur = (1024 // scale, 768 // scale)
    if (coc_w, coc_h) != (1024, 768):
        raise RuntimeError(f"{resolution}: CoC extent {coc_w}x{coc_h}")
    if (blur_w, blur_h) != expected_blur or (ping_w, ping_h) != expected_blur:
        raise RuntimeError(
            f"{resolution}: blur route {blur_w}x{blur_h}/{ping_w}x{ping_h} "
            f"!= {expected_blur[0]}x{expected_blur[1]}")
    composite = COMPOSITE_RE.findall(log)
    if resolution == "full":
        if composite:
            raise RuntimeError(f"full: unexpected composite route {composite[-1]}")
    else:
        if not composite or tuple(int(v) for v in composite[-1]) != (1024, 768):
            raise RuntimeError(
                f"{resolution}: composite route {composite[-1:] or 'missing'}")
    return {"coc": [coc_w, coc_h], "blur": [blur_w, blur_h],
            "ping": [ping_w, ping_h], "composite": [1024, 768]
            if composite else None}


def request(resolution, focal, spin="0", dof=True):
    return audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_FRAMES": "120",
        "GX_T_DOF": "1" if dof else "0",
        "GX_T_DOF_RES": resolution,
        "GX_T_DOFFOCAL": focal,
        "GX_T_DOFRANGE": "1.0",
        "GX_T_TAA": "0",
        "GX_T_FXAA": "0",
        "GX_T_BLOOM": "1",
        "GX_T_BLOOMINT": "1.0",
        "GX_T_SSAO": "0",
        "GX_T_SSR": "0",
        "GX_T_SHADOWS": "1",
        "GX_T_MOTIONBLUR": "0",
        "GX_T_PARTICLES": "0",
        "GX_T_LENSFLARE": "0",
        "GX_T_GODRAY": "0",
        "GX_T_FOG": "0",
        "GX_T_PALETTE_MODE": "0",
        "GX_T_DITHER_MODE": "0",
        "GX_T_INTERLACE_MODE": "0",
        "GX_DOF_FIXTURE": "1",
        "GX_CAM_YAW": "45",
        "GX_CAM_PITCH": "25",
        "GX_CAM_DIST": "6",
        "GX_CAM_SPIN": spin,
    }, clean=True)


def image(path):
    pixels = np.asarray(Image.open(path).convert("RGB"), dtype=np.float32)
    if not np.isfinite(pixels).all():
        raise RuntimeError("non-finite pixels in %s" % path)
    return pixels


def luma(pixels):
    return np.dot(pixels, np.asarray([0.299, 0.587, 0.114], dtype=np.float32))


def difference(first, second, roi=None):
    if roi is None:
        first = first[96:]
        second = second[96:]
    else:
        x0, y0, x1, y1 = roi
        first = first[y0:y1, x0:x1]
        second = second[y0:y1, x0:x1]
    delta = np.abs(first - second)
    return {
        "mean_abs_channel": float(delta.mean()),
        "max_channel": float(delta.max()),
    }


def edge_energy(pixels):
    values = luma(pixels[96:])
    edges = np.concatenate((
        np.abs(values[:, 1:] - values[:, :-1]).reshape(-1),
        np.abs(values[1:, :] - values[:-1, :]).reshape(-1),
    ))
    return float(edges.mean())


def main():
    if not audit.BIN.is_file():
        raise RuntimeError("missing build binary: %s" % audit.BIN)
    OUT.mkdir(parents=True, exist_ok=True)

    requests = {}
    for resolution, mode in RESOLUTIONS.items():
        for focal in FOCUS_RACK:
            label = "%s_focus_%s" % (resolution, focal.replace(".", "_"))
            requests[label] = ("--showcase-minimal", request(mode, focal), SEED_ARGS)
    requests["quarter_motion"] = ("--showcase-minimal",
        request(RESOLUTIONS["quarter"], FOCUS_RACK[1], spin="1.5"), SEED_ARGS)
    requests["quarter_motion_off"] = ("--showcase-minimal",
        request(RESOLUTIONS["quarter"], FOCUS_RACK[1], spin="1.5",
                dof=False), SEED_ARGS)
    requests["quarter_repeat"] = ("--showcase-minimal",
        request(RESOLUTIONS["quarter"], FOCUS_RACK[1]), SEED_ARGS)
    pool = audit.CapturePool(jobs=4, raw_dir=RAW, strict_export=True)
    shots = pool.capture_all(requests, shot_frame=120)
    missing = sorted(set(requests) - set(shots))
    if missing:
        raise RuntimeError("missing DOF captures: %s" % missing)
    captures = {name: str(path) for name, path in shots.items()}
    pixels = {label: image(path) for label, path in shots.items()}
    for label, value in pixels.items():
        if value.shape[:2] != (768, 1024):
            raise RuntimeError(f"{label}: capture {value.shape[1]}x{value.shape[0]}")
    focus_roi = [150, 96, 800, 500]
    if not (0 <= focus_roi[0] < focus_roi[2] <= 1024
            and 0 <= focus_roi[1] < focus_roi[3] <= 768):
        raise RuntimeError(f"focus ROI outside capture: {focus_roi}")
    route = {}
    for resolution in RESOLUTIONS:
        directory = OUT / f"route_{resolution}"
        directory.mkdir(parents=True, exist_ok=True)
        result = audit.run_scene("--showcase-minimal",
            request(RESOLUTIONS[resolution], FOCUS_RACK[1]),
            width=1024, height=768, fps=60, frames=120, shot_frame=120,
            screenshot_dir=directory, timeout=120, check=True,
            extra_args=SEED_ARGS)
        route[resolution] = route_metrics(
            audit.strip_ansi(result.stdout or ""), resolution)
    report = {
        "schema": 1,
        "fixture": "showcase-minimal-focus-rack",
        "resolution": [1024, 768],
        "seed": 424242,
        "focus_rack": [float(value) for value in FOCUS_RACK],
        "motion": {"spin_degrees_per_frame": 1.5, "frames": 120},
        "captures": captures,
        "route": route,
        "edge_energy": {
            label: edge_energy(value) for label, value in pixels.items()
        },
        "comparisons": {},
        "advisory_budgets": {
            "max_reduced_mean_abs_channel": 12.0,
            "min_focus_response_mean_abs_channel": 0.10,
            "focus_roi": [150, 96, 800, 500],
            "min_reduced_edge_energy_ratio": 0.55,
            "max_reduced_edge_energy_ratio": 1.15,
        },
        "pass": True,
    }
    for resolution in ("half", "quarter"):
        for focal in FOCUS_RACK:
            suffix = focal.replace(".", "_")
            reduced = "%s_focus_%s" % (resolution, suffix)
            full = "full_focus_%s" % suffix
            report["comparisons"]["full_to_%s" % reduced] = difference(
                pixels[full], pixels[reduced])
            if (report["comparisons"]["full_to_%s" % reduced]["mean_abs_channel"]
                    > report["advisory_budgets"]["max_reduced_mean_abs_channel"]):
                report["pass"] = False
            full_edges = report["edge_energy"][full]
            reduced_edges = report["edge_energy"][reduced]
            edge_ratio = reduced_edges / max(full_edges, 0.001)
            report["comparisons"]["edge_ratio_%s" % reduced] = edge_ratio
            if (edge_ratio < report["advisory_budgets"]["min_reduced_edge_energy_ratio"]
                    or edge_ratio > report["advisory_budgets"]["max_reduced_edge_energy_ratio"]):
                report["pass"] = False
    near_suffix = FOCUS_RACK[0].replace(".", "_")
    far_suffix = FOCUS_RACK[-1].replace(".", "_")
    for resolution in RESOLUTIONS:
        near = "%s_focus_%s" % (resolution, near_suffix)
        far = "%s_focus_%s" % (resolution, far_suffix)
        response = difference(
            pixels[near], pixels[far], report["advisory_budgets"]["focus_roi"])
        report["comparisons"]["focus_response_%s" % resolution] = response
        if response["mean_abs_channel"] < report["advisory_budgets"]["min_focus_response_mean_abs_channel"]:
            report["pass"] = False
    repeat_suffix = FOCUS_RACK[1].replace(".", "_")
    repeat = difference(pixels["quarter_focus_%s" % repeat_suffix], pixels["quarter_repeat"])
    report["comparisons"]["quarter_repeat"] = repeat
    if repeat["max_channel"] > 0.0:
        report["pass"] = False
    motion = difference(pixels["quarter_motion_off"], pixels["quarter_motion"])
    report["comparisons"]["quarter_motion"] = motion
    if motion["mean_abs_channel"] < 0.25:
        report["pass"] = False
    with open(OUT / "report.json", "w", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2)
        stream.write("\n")
    print("DOF-RESOLUTION-CHECK: %s" % ("PASS" if report["pass"] else "FAIL"))
    for resolution in RESOLUTIONS:
        response = report["comparisons"]["focus_response_%s" % resolution]
        print("  %-7s focus response %.3f" % (resolution, response["mean_abs_channel"]))
    print("  quarter repeat max %.1f" % report["comparisons"]["quarter_repeat"]["max_channel"])
    print("  quarter motion response %.3f" % report["comparisons"]["quarter_motion"]["mean_abs_channel"])
    print("  report: %s" % (OUT / "report.json"))
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        print("DOF-RESOLUTION-CHECK: FAIL — %s" % error)
        sys.exit(1)
