#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#opencode: deterministic two-mirror feedback check. It validates pair
#   response, settle convergence (energy bound), the energy-decay mechanism
#   (1.0 vs 0.9 must differ), camera-motion invalidation, and exact
#   repeatability. Note: post-convergence residuals fall below LDR
#   quantization, so the black-rebuild fallback is evidenced by the clear
#   log + settle arm rather than an early-vs-late pixel delta.

import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image

import audit_common as audit


OUT = audit.SCRATCH / "mirror_check"
RAW = OUT / "raw"
SEED_ARGS = ("--seed", "424242")


def request(pair, frame, spin, energy):
    return audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_FRAMES": str(frame + 60),
        "GX_MIRROR_PAIR": "1" if pair else "0",
        "GX_MIRROR_ENERGY": str(energy),
        "GX_T_BLOOM": "0",
        #ai: GX-I176 C02 — the settle arm compares two static frames; auto
        #    exposure adaptation made that difference brightness, not history.
        "GX_T_BLOOMAE": "0",
        "GX_T_SSAO": "0",
        "GX_T_SSR": "0",
        "GX_T_SSRAUX": "0",
        "GX_T_COOKIES": "0",
        "GX_T_ENVAMBIENT": "0",
        "GX_T_TAA": "0",
        "GX_T_FXAA": "0",
        "GX_T_SHADOWS": "0",
        "GX_T_POINT_SHADOWS": "0",
        "GX_T_MOTIONBLUR": "0",
        "GX_T_PARTICLES": "0",
        "GX_T_LENSFLARE": "0",
        "GX_T_GODRAY": "0",
        "GX_T_DOF": "0",
        "GX_T_SNOW": "0",
        "GX_T_SNOWFALL": "0",
        "GX_T_RAIN": "0",
        "GX_T_FOGSPRITE": "0",
        "GX_T_SPLAT": "0",
        "GX_T_FOG": "1",
        "GX_FOG_DENSITY": "0",
        "GX_CAM_YAW": "45",
        "GX_CAM_PITCH": "20",
        "GX_CAM_DIST": "12",
        "GX_CAM_SPIN": str(spin),
    }, clean=True)


def pixels(path):
    value = np.asarray(Image.open(path).convert("RGB"), dtype=np.float32)
    if not np.isfinite(value).all():
        raise RuntimeError("non-finite pixels in %s" % path)
    return value


def difference(first, second):
    delta = np.abs(first[96:] - second[96:])
    return {
        "mean_abs_channel": float(delta.mean()),
        "fraction_over_2": float((delta.mean(axis=2) > 2.0).mean()),
        "max_channel": float(delta.max()),
    }


BIND_RE = re.compile(
    r"PLANAR_BIND: path=(\S+) plane=(-?\d+) capture=(\d+) pair=(\d+) "
    r"bounce=(\d+) active=(\d+)")
HISTORY_RE = re.compile(
    r"MIRROR_HISTORY: frame=(\d+) capture=(\d+) model=(\d+) "
    r"other=(\d+) tex=(\d+)")
GL_ERROR = re.compile(
    r"GL_DEBUG \[HIGH\].*GL_INVALID_OPERATION|"
    r"\bGL_INVALID_OPERATION\b")


def history_trace(tag, swap=False, extra=None):
    environment = request(True, 40, 0, 0.9)
    environment["GX_T_MIRROR_HISTORY_TRACE"] = "1"
    if swap:
        environment["GX_T_MIRROR_HISTORY_SWAP"] = "1"
    if extra:
        environment.update(extra)
    result = audit.run_scene(
        "--showcase-minimal", environment, width=1024, height=768,
        frames=70, shot_frame=40, timeout=180, check=True)
    log = audit.strip_ansi(result.stdout or "")
    (OUT / (tag + ".log")).write_text(log)
    if GL_ERROR.search(log):
        raise RuntimeError(f"{tag}: GL invalid operation")
    rows = HISTORY_RE.findall(log)
    if not rows:
        raise RuntimeError(f"{tag}: no MIRROR_HISTORY trace")
    return rows


def history_mapping(rows):
    mapping = {(int(row[1]), int(row[2]), int(row[3])) for row in rows}
    textures = {int(row[3]): int(row[4]) for row in rows}
    if len(set(textures.values())) != 2:
        raise RuntimeError(
            f"history sides alias one texture: {sorted(textures.items())}")
    return mapping


def pair_trace(tag, resize=None):
    environment = request(True, 40, 0, 0.9)
    environment["GX_T_PLANAR_CAPTURE_TRACE"] = "1"
    if resize:
        environment["GX_RESIZE_TEST"] = resize
        environment["GX_RESIZE_TEST_FRAME"] = "30"
    result = audit.run_scene(
        "--showcase-minimal", environment, width=1024, height=768,
        frames=70, shot_frame=40, timeout=180, check=True)
    log = audit.strip_ansi(result.stdout or "")
    (OUT / (tag + ".log")).write_text(log)
    if GL_ERROR.search(log):
        raise RuntimeError(f"{tag}: GL invalid operation")
    if resize:
        marker = f"MAIN: resize test -> {resize} at frame 30"
        if marker not in log:
            raise RuntimeError(f"{tag}: resize marker missing")
        log = log.split(marker, 1)[1]
    rows = BIND_RE.findall(log)
    if not rows:
        raise RuntimeError(f"{tag}: no PLANAR_BIND trace")
    return rows


def main():
    if not audit.BIN.is_file():
        raise RuntimeError("missing build binary: %s" % audit.BIN)
    OUT.mkdir(parents=True, exist_ok=True)

    requests_180 = {
        "off": ("--showcase-minimal", request(False, 180, 0, 0.9), SEED_ARGS),
        "pair": ("--showcase-minimal", request(True, 180, 0, 0.9), SEED_ARGS),
        "pair_repeat": ("--showcase-minimal", request(True, 180, 0, 0.9), SEED_ARGS),
        "pair_full_energy": ("--showcase-minimal", request(True, 180, 0, 1.0), SEED_ARGS),
        "pair_spin": ("--showcase-minimal", request(True, 180, 3, 0.9), SEED_ARGS),
    }
    requests_120 = {
        "pair_settled": ("--showcase-minimal", request(True, 120, 0, 0.9), SEED_ARGS),
    }
    pool = audit.CapturePool(jobs=4, raw_dir=RAW, strict_export=True)
    shots = pool.capture_all(requests_180, shot_frame=180)
    shots.update(pool.capture_all(requests_120, shot_frame=120))
    requests = {**requests_180, **requests_120}
    missing = sorted(set(requests) - set(shots))
    if missing:
        raise RuntimeError("missing mirror_check captures: %s" % missing)
    captures = {name: str(path) for name, path in shots.items()}
    values = {name: pixels(path) for name, path in captures.items()}

    #ai: GX-I201 — a warm pair must stop binding when an odd resize makes the
    #    half-res B side aspect-invalid. Even size is the positive control.
    even_rows = pair_trace("pair_trace_even")
    odd_rows = pair_trace("pair_trace_odd", "641x479")
    even_pair = any(row[3] == "1" for row in even_rows)
    odd_pair = any(row[3] == "1" for row in odd_rows)
    pair_current = even_pair and not odd_pair
    #ai: GX-I201 — the counterpart must sample its own side's prior capture:
    #    A view -> B slab -> histA; B view -> A slab -> histB. The swap hook is
    #    a mutation control and must produce the exchanged mapping.
    history_map = history_mapping(history_trace("pair_history"))
    swap_map = history_mapping(history_trace("pair_history_swap", swap=True))
    expected_history = {(0, 2, 0), (1, 1, 1)}
    expected_swap = {(0, 2, 1), (1, 1, 0)}
    if history_map != expected_history:
        raise RuntimeError(
            f"pair history mapping wrong: {sorted(history_map)}")
    if swap_map != expected_swap:
        raise RuntimeError(
            f"pair history swap control wrong: {sorted(swap_map)}")
    #ai: GX-I209 P1-4 — a rejected feedback copy must clear both histories;
    #    frame 41 cannot bind the pair and frame 42 must recover.
    reject_frames = {}
    for plane in (0, 1):
        tag = f"pair_history_reject_{plane}"
        rows = history_trace(tag, extra={
            "GX_T_MIRROR_FEEDBACK_REJECT": f"{plane}@40"})
        frames = {int(row[0]) for row in rows}
        log = (OUT / (tag + ".log")).read_text()
        if "history cleared (feedback rejected) frame=40" not in log:
            raise RuntimeError(f"{tag}: rejection trace missing")
        #ai: pass order clears the rejected pair, then frame 41 captures and
        #    commits a fresh pair before the forward bind. Recovery therefore
        #    lands at 41, not 42; the cleared old content is never sampled.
        recovered = {(int(row[1]), int(row[2]), int(row[3]))
                     for row in rows if int(row[0]) == 41}
        if recovered != expected_history:
            raise RuntimeError(
                f"{tag}: frame 41 did not recover the pair mapping: "
                f"{sorted(recovered)}")
        if 42 not in frames:
            raise RuntimeError(f"{tag}: history did not continue at frame 42")
        reject_frames[plane] = sorted(frames)

    comparisons = {
        "response": difference(values["off"], values["pair"]),
        "settle": difference(values["pair_settled"], values["pair"]),
        "energy": difference(values["pair"], values["pair_full_energy"]),
        "churn": difference(values["pair"], values["pair_spin"]),
        "repeat": difference(values["pair"], values["pair_repeat"]),
    }
    report = {
        "schema": 1,
        "fixture": "showcase-minimal-mirror-pair",
        "resolution": [1024, 768],
        "seed": 424242,
        "mirror": {"energy": 0.90, "depth_budget": 1, "planes": 2,
                   "pair_current": {"even": even_pair, "odd": odd_pair},
                   "history": {"map": sorted(history_map),
                               "swap": sorted(swap_map),
                               "reject": reject_frames}},
        "captures": captures,
        "comparisons": comparisons,
        "budgets": {
            "min_response_fraction_over_2": 0.05,
            "max_settle_mean_abs_channel": 0.5,
            "min_energy_mean_abs_channel": 0.05,
            "min_churn_mean_abs_channel": 1.0,
            "max_repeat_channel": 0.0,
            "max_pair_mean": 200.0,
        },
        "pass": True,
    }
    if comparisons["response"]["fraction_over_2"] < report["budgets"]["min_response_fraction_over_2"]:
        report["pass"] = False
    if comparisons["settle"]["mean_abs_channel"] > report["budgets"]["max_settle_mean_abs_channel"]:
        report["pass"] = False
    if comparisons["energy"]["mean_abs_channel"] < report["budgets"]["min_energy_mean_abs_channel"]:
        report["pass"] = False
    if comparisons["churn"]["mean_abs_channel"] < report["budgets"]["min_churn_mean_abs_channel"]:
        report["pass"] = False
    if comparisons["repeat"]["max_channel"] > report["budgets"]["max_repeat_channel"]:
        report["pass"] = False
    if float(values["pair"][96:].mean()) > report["budgets"]["max_pair_mean"]:
        report["pass"] = False
    if not pair_current:
        report["pass"] = False
    with open(OUT / "report.json", "w", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2)
        stream.write("\n")
    print("MIRROR-CHECK: %s" % ("PASS" if report["pass"] else "FAIL"))
    for name in ("response", "settle", "energy", "churn"):
        print("  %-18s mean %.3f frac>2 %.4f max %.1f" % (
            name, comparisons[name]["mean_abs_channel"],
            comparisons[name]["fraction_over_2"], comparisons[name]["max_channel"]))
    print("  repeat max %.1f" % comparisons["repeat"]["max_channel"])
    print("  pair_current even=%d odd=%d" % (even_pair, odd_pair))
    print("  history A->histA/B->histB=%s swap=%s" % (
        sorted(history_map), sorted(swap_map)))
    print("  history reject A=%s B=%s" % (
        reject_frames[0], reject_frames[1]))
    print("  report: %s" % (OUT / "report.json"))
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        print("MIRROR-CHECK: FAIL — %s" % error)
        sys.exit(1)
