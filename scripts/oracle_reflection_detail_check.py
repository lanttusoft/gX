#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I190 slice 2a — opt-in reflection source-class and accepted SSR hit
#    record. Uses the separately identified SSR debug overwrite arm (mode 36)
#    and the frame-addressed reflection_source RT dump, not beauty output.
"""Compare reflection source classes and accepted SSR hit records."""

import argparse
import json
import math
from pathlib import Path
import sys

import numpy as np

import audit_common as audit
import oracle_cpu_path as oracle
from gfx_buffer_audit import read_dump


WIDTH = 48
HEIGHT = 32
FRAME = 40
NEAR = 0.1
FAR = 1000.0
MIN_HITS = 10
MIN_SKY = 10
MIN_SSR_SOURCE = 50
DEPTH_P95_REL = 5.0e-3
DEPTH_MAX_REL = 1.0e-1
DEPTH_OUTLIER_REL = 1.0e-2
DEPTH_OUTLIER_FRACTION = 0.10
VALID_STATES = (0, 1, 2, 3)
VALID_SOURCES = set(range(9))


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def scene_environment(directory, view, extra=None):
    environment = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_MSAA": "0",
        "GX_T_TAA": "0",
        "GX_T_FXAA": "0",
        "GX_T_BLOOM": "1",
        "GX_T_BLOOMINT": "0",
        "GX_T_SSAO": "0",
        "GX_T_SSGI": "0",
        "GX_T_SHADOWS": "0",
        "GX_T_POINT_SHADOWS": "0",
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
        "GX_T_SSR": "1",
        "GX_T_SSR_RES": "1",
        "GX_RT_VIEW": view,
        "GX_RT_DUMP_DIR": str(directory),
        "GX_RT_DUMP_FRAME": str(FRAME),
        "GX_RT_DUMP_COUNT": "1",
    }
    environment.update(extra or {})
    return audit.scene_env(environment, clean=True)


def capture(directory, view, extra=None):
    directory.mkdir(parents=True, exist_ok=True)
    result = audit.run_scene(
        "--reflectrow", scene_environment(directory, view, extra),
        width=WIDTH, height=HEIGHT, fps=None, frames=FRAME + 2,
        timeout=180, check=False, extra_args=("--preset", "2"))
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log, encoding="utf-8")
    require(result.returncode == 0,
            f"{view} capture exited {result.returncode}")
    lowered = log.lower()
    require("gl_invalid" not in lowered and "compile failed" not in lowered
            and "link failed" not in lowered,
            f"{view} capture reported a GL/shader error")
    require(f"RT_DUMP: {view} frame={FRAME} {WIDTH}x{HEIGHT} channels=4"
            in log, f"{view} RT dump was not produced")
    path = directory / f"{view}_{FRAME:06d}.gxrt"
    require(path.is_file(), f"{view} RT dump file is missing")
    raw = read_dump(path)[::-1]
    require(raw.shape == (HEIGHT, WIDTH, 4),
            f"{view} dump has an unexpected extent")
    require(np.isfinite(raw).all(), f"{view} dump contains non-finite samples")
    return raw, log


def capture_rejected_source(directory):
    directory.mkdir(parents=True, exist_ok=True)
    environment = scene_environment(directory, "reflection_source", {
        "GX_T_REFLECTION_SOURCE_MAP": "1",
        "GX_T_REFLECTION_SOURCE_STATS": "1",
        "GX_T_REFLECTION_SOURCE_TRACE": "1",
        "GX_T_REFLECTION_SOURCE_FAIL_FRAME": str(FRAME),
    })
    result = audit.run_scene(
        "--reflectrow", environment, width=WIDTH, height=HEIGHT, fps=None,
        frames=FRAME + 2, timeout=180, check=False,
        extra_args=("--preset", "2"))
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log, encoding="utf-8")
    require(result.returncode == 0,
            f"rejected source capture exited {result.returncode}")
    require(f"REFLECTION_SOURCE: frame={FRAME} accepted=0" in log,
            "source-map rejection trace missing")
    require("RT_DUMP: reflection_source" not in log,
            "rejected source map was dumped")
    require(not (directory / f"reflection_source_{FRAME:06d}.gxrt").exists(),
            "rejected source-map file exists")


def decode_hit_record(raw):
    state = np.rint(raw[:, :, 3]).astype(np.int32)
    return {
        "u": raw[:, :, 0],
        "v": raw[:, :, 1],
        "view_z": raw[:, :, 2] * FAR,
        "state": state,
    }


def validate_hit_record(record):
    failures = []
    state = record["state"]
    unknown = sorted(set(int(value) for value in np.unique(state))
                     - set(VALID_STATES))
    if unknown:
        failures.append(f"unknown SSR hit state(s) {unknown}")
    geometry = state == 1
    fallback = state == 3
    valid_uv = (record["u"] >= 0.0) & (record["u"] <= 1.0) \
        & (record["v"] >= 0.0) & (record["v"] <= 1.0)
    if np.any(geometry & ~valid_uv):
        failures.append("geometry hit UV outside [0,1]")
    if np.any((geometry | fallback) & ~(record["view_z"] > 0.0)):
        failures.append("geometry hit has non-positive sampled view-Z")
    if int(geometry.sum()) < MIN_HITS:
        failures.append(
            f"geometry hit support {int(geometry.sum())} < {MIN_HITS}")
    if int((state == 2).sum()) < MIN_SKY:
        failures.append(
            f"sky/miss support {int((state == 2).sum())} < {MIN_SKY}")
    return failures


def validate_source_map(raw):
    failures = []
    values = np.rint(raw * 255.0).astype(np.int32)
    source = values[:, :, 0]
    confidence = values[:, :, 1] / 255.0
    forward = values[:, :, 2]
    alpha = values[:, :, 3]
    unknown = sorted(set(int(value) for value in np.unique(source))
                     - VALID_SOURCES)
    if unknown:
        failures.append(f"unknown reflection source class(es) {unknown}")
    if np.any(alpha != 255):
        failures.append("reflection source map alpha is not 1")
    ssr = source == 2
    if np.any(ssr & ~(confidence > 0.01)):
        failures.append("SSR source class has no confidence")
    if np.any((~ssr) & (source != forward)):
        failures.append("forward source class does not match B route")
    if int(ssr.sum()) < MIN_SSR_SOURCE:
        failures.append(
            f"SSR source support {int(ssr.sum())} < {MIN_SSR_SOURCE}")
    if int((~ssr).sum()) == 0:
        failures.append("forward source support is empty")
    return failures, {
        "ssr": int(ssr.sum()),
        "forward": int((~ssr).sum()),
        "max_confidence": float(confidence.max()),
    }


def depth_error(record, aov):
    geometry = record["state"] == 1
    errors = []
    for y, x in np.argwhere(geometry):
        u = float(record["u"][y, x])
        v = float(record["v"][y, x])
        col = min(WIDTH - 1, max(0, int(math.floor(u * WIDTH))))
        row = min(HEIGHT - 1, max(0, int(round((1.0 - v) * (HEIGHT - 1)))))
        if not aov["coverage"][row, col]:
            continue
        expected = float(aov["depth_view"][row, col])
        actual = float(record["view_z"][y, x])
        errors.append(abs(actual - expected) / max(abs(expected), NEAR))
    if not errors:
        return None, None, 0, 0
    return (float(np.percentile(errors, 95)), float(max(errors)),
            len(errors), int(sum(error > DEPTH_OUTLIER_REL
                                 for error in errors)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep-evidence", action="store_true")
    args = parser.parse_args()
    failures = []
    try:
        with audit.settings_preserved():
            with audit.scratch_run(
                    "oracle_reflection_detail_check",
                    keep=args.keep_evidence) as run:
                hit_first, _ = capture(
                    run / "hit_first", "ssr", {"GX_T_SSRDEBUG": "36"})
                hit_repeat, _ = capture(
                    run / "hit_repeat", "ssr", {"GX_T_SSRDEBUG": "36"})
                source_first, source_log = capture(
                    run / "source_first", "reflection_source", {
                        "GX_T_REFLECTION_SOURCE_MAP": "1",
                        "GX_T_REFLECTION_SOURCE_STATS": "1",
                        "GX_T_REFLECTION_SOURCE_TRACE": "1",
                    })
                source_repeat, _ = capture(
                    run / "source_repeat", "reflection_source", {
                        "GX_T_REFLECTION_SOURCE_MAP": "1",
                        "GX_T_REFLECTION_SOURCE_STATS": "1",
                        "GX_T_REFLECTION_SOURCE_TRACE": "1",
                    })
                capture_rejected_source(run / "source_reject")
                if not np.array_equal(hit_first, hit_repeat):
                    failures.append("SSR hit record repeat is not exact")
                if not np.array_equal(source_first, source_repeat):
                    failures.append("reflection source repeat is not exact")

                record = decode_hit_record(hit_first)
                failures.extend(validate_hit_record(record))
                bvh, _ = oracle.make_scene(matte_fixture=False)
                aov = oracle.surface_aovs(bvh, WIDTH, HEIGHT)
                p95, maximum, compared, outliers = depth_error(record, aov)
                outlier_limit = max(3, int(
                    math.ceil(compared * DEPTH_OUTLIER_FRACTION)))
                if p95 is None:
                    failures.append("no geometry hit has a CPU depth sample")
                elif (p95 > DEPTH_P95_REL or maximum > DEPTH_MAX_REL
                      or outliers > outlier_limit):
                    failures.append(
                        f"sampled hit depth relative P95 {p95:.6g} / "
                        f"max {maximum:.6g} / outliers {outliers} exceeds "
                        f"{DEPTH_P95_REL:.6g} / {DEPTH_MAX_REL:.6g} / "
                        f"{outlier_limit}")

                source_failures, source_stats = validate_source_map(
                    source_first)
                failures.extend(source_failures)
                if "REFLECTION_SOURCE_MAP:" not in source_log:
                    failures.append("reflection source stats trace missing")
                if f"REFLECTION_SOURCE: frame={FRAME} accepted=1" not in source_log:
                    failures.append("reflection source acceptance trace missing")

                report = {
                    "fixture": "--reflectrow --preset 2",
                    "extent": [WIDTH, HEIGHT],
                    "frame": FRAME,
                    "state_counts": {
                        str(value): int((record["state"] == value).sum())
                        for value in VALID_STATES
                    },
                    "depth_compared": compared,
                    "depth_p95_relative": p95,
                    "depth_max_relative": maximum,
                    "depth_outliers": outliers,
                    "depth_outlier_limit": outlier_limit,
                    "source": source_stats,
                    "pass": not failures,
                    "failures": failures,
                }
                (run / "report.json").write_text(
                    json.dumps(report, indent=2, allow_nan=False) + "\n",
                    encoding="utf-8")
                print(
                    "ORACLE_REFLECTION_DETAIL "
                    f"states={report['state_counts']} "
                    f"depth_p95_rel={p95} depth_max_rel={maximum} "
                    f"depth_outliers={outliers}/{outlier_limit} "
                    f"source_ssr={source_stats['ssr']} "
                    f"pass={not failures}")
                if failures:
                    for failure in failures:
                        print(f"  FAIL {failure}", file=sys.stderr)
                    raise RuntimeError(
                        "oracle reflection detail thresholds failed")
    except (OSError, RuntimeError) as error:
        print(f"ORACLE_REFLECTION_DETAIL: FAIL - {error}", file=sys.stderr)
        return 1
    print("ORACLE_REFLECTION_DETAIL: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
