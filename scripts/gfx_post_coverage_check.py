#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I197 — odd caller extent, effect coverage and RGBA ownership for the
#   motion-blur and DOF post chain.
#ai: GX-I287 — independent 12-launch reference, explicit palette/interlace
#   fault activation and opt-in 10-launch identical-control reuse pilot.

import argparse
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

import audit_common as audit
import gfx_post_reject_check as reject


WIDTH = 961
HEIGHT = 601
CHANGED_FLOOR = 0.001
ALPHA_TOLERANCE = 1e-3
PIXEL_CUT = 2.0 / 255.0
REJECT_TOLERANCE = 1e-6
COMPARE_TOLERANCE = 1e-6
BLOOM_LOCS_RE = re.compile(
    r"BLOOM_LOCS: h=\((-?\d+),(-?\d+),(-?\d+)\) "
    r"v=\((-?\d+),(-?\d+),(-?\d+)\)")
FINAL_FILTER_COPY_RE = re.compile(
    r"FINAL_FILTER_COPY: filter=(\w+) frame=(\d+) "
    r"rejected=1 injected=([01])")


def require(value, message):
    if not value:
        raise RuntimeError(message)


def judge_coverage(label, off, on, width=WIDTH, height=HEIGHT,
                   effect_floor=reject.EFFECT_FLOOR,
                   changed_floor=CHANGED_FLOOR,
                   alpha_tolerance=ALPHA_TOLERANCE):
    failures = []
    if off.shape != on.shape:
        failures.append(f"{label}: off/on extent differs")
    elif off.shape[:2] != (height, width):
        failures.append(
            f"{label}: extent {off.shape[1]}x{off.shape[0]} != {width}x{height}")
    if failures:
        return failures, {}
    if not (np.isfinite(off).all() and np.isfinite(on).all()):
        failures.append(f"{label}: non-finite capture values")
        return failures, {}
    delta = np.abs(on[..., :3] - off[..., :3])
    effect = float(delta.mean())
    changed = float((delta.max(axis=2) > PIXEL_CUT).mean())
    alpha = float(np.abs(on[..., 3] - off[..., 3]).mean())
    if effect <= effect_floor:
        failures.append(
            f"{label}: effect invisible ({effect:.9f} <= {effect_floor:g})")
    if changed < changed_floor:
        failures.append(
            f"{label}: changed coverage {changed:.6f} < {changed_floor:g}")
    if alpha > alpha_tolerance:
        failures.append(
            f"{label}: caller alpha drift {alpha:.9f} > {alpha_tolerance:g}")
    return failures, {"effect": effect, "changed": changed, "alpha": alpha}


#ai: GX-I287 — a rejected copy must not publish even a sparse partial write,
#   so both mean and maximum RGB/alpha deltas stay inside the old tolerance.
def judge_rejected_copy(label, control, rejected,
                        tolerance=REJECT_TOLERANCE):
    failures = []
    if control.shape != rejected.shape:
        failures.append(f"{label}: rejected extent differs")
        return failures, {}
    if (control.ndim != 3 or control.shape[2] != 4
            or not np.isfinite(control).all()
            or not np.isfinite(rejected).all()):
        failures.append(f"{label}: rejected capture invalid")
        return failures, {}
    delta = np.abs(rejected - control)
    rgb = float(delta[..., :3].mean())
    alpha = float(delta[..., 3].mean())
    rgb_max = float(delta[..., :3].max())
    alpha_max = float(delta[..., 3].max())
    if (rgb > tolerance or alpha > tolerance
            or rgb_max > tolerance or alpha_max > tolerance):
        failures.append(
            f"{label}: rejected copy published rgb={rgb:.9f} "
            f"alpha={alpha:.9f} max={max(rgb_max, alpha_max):.9f}")
    return failures, {
        "rgb": rgb, "alpha": alpha,
        "rgb_max": rgb_max, "alpha_max": alpha_max,
    }


#ai: GX-I287 — prove the injected palette/interlace copy failure was
#   actually observed at the target frame, not silently ignored.
def judge_fault_activation(label, log, filter_name,
                           frame=reject.TARGET_FRAME):
    failures = []
    if not isinstance(log, str) or not log:
        failures.append(f"{label}: injected fault log missing")
        return failures, {}
    matches = [
        match for match in FINAL_FILTER_COPY_RE.finditer(log)
        if match.group(1) == filter_name
    ]
    if not matches:
        failures.append(
            f"{label}: fault activation trace missing for {filter_name}")
        return failures, {}
    target = [match for match in matches if int(match.group(2)) == int(frame)]
    injected = [match for match in target if match.group(3) == "1"]
    if not injected:
        failures.append(
            f"{label}: injected fault activation not observed at "
            f"frame {frame}")
        return failures, {}
    return failures, {
        "records": len(matches), "target_frame": int(frame),
        "injected": len(injected),
    }


class CaptureSession:
    def __init__(self, root):
        self.root = Path(root)
        self.records = {}
        self.order = []
        self.reuses = []
        self.checks = {}

    def capture(self, name, extra):
        require(name not in self.records, f"duplicate capture role {name}")
        record = reject.capture_record(
            self.root, name, extra, width=WIDTH, height=HEIGHT)
        self.records[name] = record
        self.order.append(name)
        return record


def check(session, label, common, flag):
    off = session.capture(f"{label}_off", {**common, flag: "0"})
    on = session.capture(f"{label}_on", common)
    bloom = BLOOM_LOCS_RE.search(on.log)
    require(bloom is not None, f"{label}: bloom location trace missing")
    require(all(int(value) >= 0 for value in bloom.groups()),
            f"{label}: bloom H/V locations incomplete: {bloom.groups()}")
    target = reject.TARGET_FRAME
    failures, metrics = judge_coverage(
        label, off.frames[target], on.frames[target], WIDTH, HEIGHT)
    require(not failures, "; ".join(failures))
    session.checks[label] = metrics
    print(f"  {label}: extent {WIDTH}x{HEIGHT}, effect "
          f"{metrics['effect']:.6f}, changed {metrics['changed']:.4f}, "
          f"alpha {metrics['alpha']:.9f}")
    return off


def validate_reused_control(label, record, *, root, expected_env):
    require(record is not None, f"{label}: reused control missing")
    require(isinstance(record, reject.CaptureRecord),
            f"{label}: reused control record invalid")
    require(Path(record.root) == Path(root),
            f"{label}: reused control is stale (root mismatch)")
    record.validate(
        root=root, expected_env=expected_env, width=WIDTH, height=HEIGHT)
    return record.request_id


def check_rejected_copy(session, label, common, flag, fail_flag,
                        control=None):
    target = reject.TARGET_FRAME
    expected_env = reject.probe_env({**common, flag: "0"})
    reused = control is not None
    if reused:
        validate_reused_control(
            label, control, root=session.root, expected_env=expected_env)
        off = control
    else:
        off = session.capture(f"{label}_reject_off",
                              {**common, flag: "0"})
    failed = session.capture(f"{label}_reject_fail",
                             {**common, fail_flag: "1"})
    activation_failures, activation = judge_fault_activation(
        label, failed.log, label, frame=target)
    require(not activation_failures, "; ".join(activation_failures))
    failures, metrics = judge_rejected_copy(
        label, off.frames[target], failed.frames[target])
    require(not failures, "; ".join(failures))
    session.checks[f"{label}_reject"] = metrics
    if reused:
        session.reuses.append({
            "producer": off.name,
            "consumer": f"{label}_reject",
            "request_id": off.request_id,
            "frame_digest": off.frame_digest,
        })
        print(f"  {label}: reused control {off.name} -> {label}_reject "
              f"request={off.request_id[:12]} "
              f"frames={off.frame_digest[:12]}")
    print(f"  {label}: rejected copy left the caller unchanged "
          f"(rgb {metrics['rgb']:.9f}, alpha {metrics['alpha']:.9f})")
    return {"off": off, "failed": failed, "metrics": metrics,
            "fault": activation}


def run_checks(root, reuse=False):
    session = CaptureSession(root)
    started = time.monotonic()
    check(session, "motionblur",
          {"GX_T_MOTIONBLUR": "1", "GX_CAM_SPIN": "3",
           "GX_T_DOF": "0", "GX_GFX_TRANSPARENT_BG": "1"},
          "GX_T_MOTIONBLUR")
    check(session, "dof",
          {"GX_T_DOF": "1", "GX_T_DOFFOCAL": "1.0",
           "GX_T_DOFRANGE": "0.5", "GX_T_MOTIONBLUR": "0",
           "GX_GFX_TRANSPARENT_BG": "1"},
          "GX_T_DOF")
    palette = {"GX_T_PALETTE_MODE": "1", "GX_T_DITHER_MODE": "0",
               "GX_T_INTERLACE_MODE": "0",
               "GX_GFX_TRANSPARENT_BG": "1"}
    interlace = {"GX_T_INTERLACE_MODE": "1",
                 "GX_T_PALETTE_MODE": "0",
                 "GX_GFX_TRANSPARENT_BG": "1"}
    palette_control = check(session, "palette", palette,
                            "GX_T_PALETTE_MODE")
    interlace_control = check(session, "interlace", interlace,
                              "GX_T_INTERLACE_MODE")
    check_rejected_copy(session, "palette", palette,
                        "GX_T_PALETTE_MODE",
                        "GX_T_PALETTE_BLIT_FAIL",
                        control=palette_control if reuse else None)
    check_rejected_copy(session, "interlace", interlace,
                        "GX_T_INTERLACE_MODE",
                        "GX_T_INTERLACE_BLIT_FAIL",
                        control=interlace_control if reuse else None)
    seconds = time.monotonic() - started
    return {
        "mode": "reuse" if reuse else "reference",
        "launches": len(session.order),
        "seconds": round(seconds, 3),
        "order": list(session.order),
        "records": {name: session.records[name] for name in session.order},
        "reuses": list(session.reuses),
        "checks": dict(session.checks),
    }


def frame_max_delta(first, second):
    if sorted(first.frames) != sorted(second.frames):
        return float("inf")
    maximum = 0.0
    for frame in sorted(first.frames):
        left = first.frames[frame]
        right = second.frames[frame]
        if left.shape != right.shape:
            return float("inf")
        if left.size:
            delta = float(np.max(np.abs(
                left.astype(np.float64) - right.astype(np.float64))))
            maximum = max(maximum, delta)
    return maximum


def compare_runs(reference, reuse):
    failures = []
    detail = {}
    if reference["launches"] != 12:
        failures.append(
            f"reference launches {reference['launches']} != 12")
    if reuse["launches"] != 10:
        failures.append(f"reuse launches {reuse['launches']} != 10")
    expected_links = {
        ("palette_off", "palette_reject"),
        ("interlace_off", "interlace_reject"),
    }
    links = {(item["producer"], item["consumer"])
             for item in reuse["reuses"]}
    if links != expected_links:
        failures.append(f"reuse producer/consumer links mismatch: {links}")
    pairs = (
        ("reference_palette_controls", reference, "palette_off",
         reference, "palette_reject_off"),
        ("reference_interlace_controls", reference, "interlace_off",
         reference, "interlace_reject_off"),
        ("shared_palette_control", reference, "palette_off",
         reuse, "palette_off"),
        ("shared_interlace_control", reference, "interlace_off",
         reuse, "interlace_off"),
        ("palette_rejected_fail", reference, "palette_reject_fail",
         reuse, "palette_reject_fail"),
        ("interlace_rejected_fail", reference, "interlace_reject_fail",
         reuse, "interlace_reject_fail"),
    )
    for label, left_run, left_key, right_run, right_key in pairs:
        left = left_run["records"].get(left_key)
        right = right_run["records"].get(right_key)
        if left is None or right is None:
            failures.append(f"{label}: capture missing")
            continue
        delta = frame_max_delta(left, right)
        detail[label] = {
            "max_abs_delta": delta,
            "same_digest": left.frame_digest == right.frame_digest,
        }
        if delta > COMPARE_TOLERANCE:
            failures.append(
                f"{label}: max delta {delta:.9f} > "
                f"{COMPARE_TOLERANCE:g}")
    return failures, detail


def summarize_run(run):
    return {
        "mode": run["mode"],
        "launches": run["launches"],
        "seconds": run["seconds"],
        "order": run["order"],
        "reuses": run["reuses"],
        "checks": run["checks"],
        "records": {
            name: {
                "request_id": record.request_id,
                "renderer": record.renderer,
                "width": record.width,
                "height": record.height,
                "frames": sorted(record.frames),
                "frame_digest": record.frame_digest,
            }
            for name, record in run["records"].items()
        },
    }


def write_report(path, report):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Post-processing coverage gate with control-reuse pilot")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--reuse-controls", action="store_true",
        help="experimental 10-launch path sharing identical off controls")
    modes.add_argument(
        "--compare-controls", action="store_true",
        help="run independent 12-launch reference and 10-launch reuse paths")
    parser.add_argument(
        "--report", type=Path, default=None,
        help="write a local JSON independent-reference report")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    if not audit.BIN.is_file():
        print(f"POST_COVERAGE: binary missing: {audit.BIN}", file=sys.stderr)
        return 1
    try:
        os.makedirs("/tmp/opencode", exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="gfx_post_coverage_",
                                         dir="/tmp/opencode") as temporary:
            root = Path(temporary)
            if args.compare_controls:
                reference_root = root / "reference"
                reference_root.mkdir()
                reuse_root = root / "reuse"
                reuse_root.mkdir()
                reference = run_checks(reference_root, reuse=False)
                reuse = run_checks(reuse_root, reuse=True)
                failures, comparisons = compare_runs(reference, reuse)
                require(not failures, "; ".join(failures))
                overall = max(
                    (item["max_abs_delta"]
                     for item in comparisons.values()), default=0.0)
                print(
                    f"POST_COVERAGE_COMPARE: reference_launches="
                    f"{reference['launches']} reuse_launches="
                    f"{reuse['launches']} reduction="
                    f"{reference['launches'] - reuse['launches']} "
                    f"max_delta={overall:.9f} "
                    f"reference_seconds={reference['seconds']:.2f} "
                    f"reuse_seconds={reuse['seconds']:.2f}")
                report = {
                    "schema": 1,
                    "mode": "compare",
                    "width": WIDTH,
                    "height": HEIGHT,
                    "reference": summarize_run(reference),
                    "reuse": summarize_run(reuse),
                    "comparisons": comparisons,
                    "failures": [],
                    "pass": True,
                }
            else:
                reuse = bool(args.reuse_controls)
                run = run_checks(root, reuse=reuse)
                print(f"POST_COVERAGE_RUN: mode={run['mode']} "
                      f"launches={run['launches']} "
                      f"reused={len(run['reuses'])}")
                report = {
                    "schema": 1,
                    "mode": run["mode"],
                    "width": WIDTH,
                    "height": HEIGHT,
                    "run": summarize_run(run),
                    "failures": [],
                    "pass": True,
                }
            if args.report is not None:
                write_report(args.report, report)
    except (OSError, ValueError, RuntimeError) as error:
        print(f"POST_COVERAGE: FAIL: {error}", file=sys.stderr)
        return 1
    print("POST_COVERAGE: PASS — motion blur, DOF, palette and interlace cover "
          "the 961x601 caller, preserve alpha and reject a failed copy")
    return 0


if __name__ == "__main__":
    sys.exit(main())
