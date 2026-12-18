#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: G07 velocity current-write admission gate. A warm retained velocity map
#   must not feed SSR or TAA after every producer is disabled; a live producer
#   must still admit the buffer.
"""Check that velocity consumers require this frame's producer write."""

import argparse
import json
from pathlib import Path
import re
import sys
import tempfile

import numpy as np

import audit_common as audit


ROOT = audit.ROOT
BIN = audit.BIN
OUT = audit.SCRATCH / "velocity_admission_check"
TEMPLATE = ROOT / "resources" / "tools" / "axis_mirrors_ssr_glass.json"
WIDTH = 1024
HEIGHT = 768
FRAME = 60
TRANSITION = 30
ROI_TOP = 0.10
ROI_BOTTOM = 0.95
ROI_X0 = 0.05
ROI_X1 = 0.95
MAX_MATCH_MEAN = 0.2
MAX_MATCH_FRACTION = 0.002
MAX_RECOVERY_MEAN = 0.2
MAX_RECOVERY_FRACTION = 0.02
SSR_RE = re.compile(
    r"SSR_VELOCITY: frame=(\d+) admitted=(\d) written=(\d+) "
    r"hasPrev=(\d) loaded=(\d)")
TAA_RE = re.compile(
    r"TAA_VELOCITY: frame=(\d+) admitted=(\d) written=(\d+) "
    r"hasPrev=(\d) loaded=(\d)")
DRAW_RE = re.compile(
    r"VELOCITY_DRAW: frame=(\d+) accepted=(\d) written=(\d+) "
    r"hasPrev=(\d) prevModels=(\d+) validate=(\d+) raw=(\d+)")


def fixture(taa):
    document = json.loads(TEMPLATE.read_text())
    document["state"]["ENABLE_TAA"] = bool(taa)
    document["state"]["ENABLE_SSAO"] = False
    document["state"]["ENABLE_MOTION_BLUR"] = False
    document["ssao"]["useSSGI"] = False
    document["ssao"]["useGTAO"] = False
    return document


def capture(run, tag, document, environment=None):
    directory = run / tag
    directory.mkdir()
    preset = run / (tag + ".json")
    preset.write_text(json.dumps(document))
    values = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_DOCK_TRACE": "1",
        "GX_AI_INPUT": "0.2 key 295 1",
        "GX_T_VELOCITY_ADMIT_TRACE": "1",
        "GX_NO_SETTINGS_SAVE": "1",
    }
    values.update(environment or {})
    result = audit.run_scene(
        "--gfx", audit.scene_env(values, clean=True), binary=BIN,
        width=WIDTH, height=HEIGHT, frames=FRAME + 1, shot_frame=FRAME,
        screenshot_dir=directory, timeout=240, check=True,
        extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: no screenshot")
    image = audit.load_rgb(shot)
    x, y, width, height = audit.dock_viewport(log, image.shape[1], image.shape[0])
    return image[y:y + height, x:x + width], log


def delta(first, second):
    height, width = first.shape[:2]
    top, bottom = int(height * ROI_TOP), int(height * ROI_BOTTOM)
    left, right = int(width * ROI_X0), int(width * ROI_X1)
    difference = np.abs(first[top:bottom, left:right]
                        - second[top:bottom, left:right])
    return (float(difference.mean()),
            float((difference.max(axis=2) > 2.0).mean()))


def require_match(label, first, second):
    mean, fraction = delta(first, second)
    if mean > MAX_MATCH_MEAN or fraction > MAX_MATCH_FRACTION:
        raise RuntimeError(
            f"{label}: images differ by mean {mean:.3f} "
            f"(allowed {MAX_MATCH_MEAN}) and {fraction:.3%} pixels "
            f"(allowed {MAX_MATCH_FRACTION:.1%})")
    return mean


def last_match(pattern, log, label):
    matches = pattern.findall(log or "")
    if not matches:
        raise RuntimeError(f"{label}: missing velocity trace")
    frame, admitted, written, has_prev, loaded = matches[-1]
    if int(frame) != FRAME:
        raise RuntimeError(f"{label}: stale trace frame {frame}")
    return {
        "frame": int(frame),
        "admitted": int(admitted),
        "written": int(written),
        "hasPrev": int(has_prev),
        "loaded": int(loaded),
    }


def draw_match(log, frame):
    matches = {int(match[0]): match for match in DRAW_RE.findall(log or "")}
    if frame not in matches:
        raise RuntimeError(f"missing VELOCITY_DRAW trace for frame {frame}")
    _, accepted, written, has_prev, prev_models, validate, raw = matches[frame]
    return {"accepted": int(accepted), "written": int(written),
            "hasPrev": int(has_prev), "prevModels": int(prev_models),
            "validate": int(validate), "raw": int(raw)}


def require_admission(label, fields, admitted):
    if fields["admitted"] != admitted:
        raise RuntimeError(
            f"{label}: admitted={fields['admitted']} expected {admitted} "
            f"({fields})")
    if admitted == 0 and fields["written"] != 0:
        raise RuntimeError(f"{label}: stale write stamp ({fields})")


def checks(out, binary):
    global BIN
    BIN = binary
    out.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    cold, cold_log = capture(run, "cold", fixture(False))
    require_admission("cold SSR", last_match(SSR_RE, cold_log, "cold SSR"), 0)

    warm, warm_log = capture(
        run, "warm", fixture(True),
        {"GX_T_TAA_OFF_FROM": str(TRANSITION)})
    require_admission("warm SSR", last_match(SSR_RE, warm_log, "warm SSR"), 0)
    match = require_match("warm retained map", warm, cold)

    current, current_log = capture(run, "current", fixture(True))
    require_admission("live SSR", last_match(
        SSR_RE, current_log, "live SSR"), 1)

    skipped, skipped_log = capture(
        run, "taa_skip", fixture(True),
        {"GX_T_VELOCITY_SKIP_FROM": str(TRANSITION)})
    require_admission("skipped SSR", last_match(
        SSR_RE, skipped_log, "skipped SSR"), 0)
    require_admission("skipped TAA", last_match(
        TAA_RE, skipped_log, "skipped TAA"), 0)

    zero_vao, zero_log = capture(
        run, "zero_vao", fixture(True),
        {"GX_T_VELOCITY_ZERO_VAO_FRAME": str(FRAME)})
    require_admission("zero-VAO SSR", last_match(
        SSR_RE, zero_log, "zero-VAO SSR"), 0)
    require_admission("zero-VAO TAA", last_match(
        TAA_RE, zero_log, "zero-VAO TAA"), 0)
    zero_trace = draw_match(zero_log, FRAME)
    if (zero_trace["accepted"] != 0 or zero_trace["written"] != 0
            or zero_trace["hasPrev"] != 0 or zero_trace["raw"] < 1):
        raise RuntimeError(
            f"zero-VAO rejection did not invalidate velocity: {zero_trace}")
    if f"VELOCITY_BUILD: frame={FRAME} accepted=0" not in zero_log:
        raise RuntimeError("zero-VAO failure did not trace a rejected build")

    raw_reject, raw_log = capture(
        run, "raw_reject", fixture(True),
        {"GX_T_VELOCITY_REJECT_RAW_FRAME": str(FRAME)})
    require_admission("raw-reject SSR", last_match(
        SSR_RE, raw_log, "raw-reject SSR"), 0)
    raw_trace = draw_match(raw_log, FRAME)
    if (raw_trace["accepted"] != 0 or raw_trace["hasPrev"] != 0
            or raw_trace["raw"] < 1):
        raise RuntimeError(
            f"raw rejection did not invalidate velocity: {raw_trace}")

    recover, recover_log = capture(
        run, "zero_vao_recover", fixture(True),
        {"GX_T_VELOCITY_ZERO_VAO_FRAME": str(TRANSITION)})
    require_admission("recovered SSR", last_match(
        SSR_RE, recover_log, "recovered SSR"), 1)
    require_admission("recovered TAA", last_match(
        TAA_RE, recover_log, "recovered TAA"), 1)
    failed_trace = draw_match(recover_log, TRANSITION)
    first_recovery = draw_match(recover_log, TRANSITION + 1)
    if (failed_trace["accepted"] != 0
            or first_recovery["accepted"] != 1
            or first_recovery["hasPrev"] != 1
            or first_recovery["prevModels"] != 0):
        raise RuntimeError(
            f"recovery reused stale transform continuity: "
            f"failed={failed_trace} next={first_recovery}")
    recovered = draw_match(recover_log, FRAME)
    if recovered["accepted"] != 1 or recovered["written"] != FRAME:
        raise RuntimeError(f"recovered velocity not current: {recovered}")
    recover_delta = delta(recover, current)
    if recover_delta[0] > MAX_RECOVERY_MEAN or recover_delta[1] > MAX_RECOVERY_FRACTION:
        raise RuntimeError(
            f"recovered image differs from baseline: mean={recover_delta[0]:.3f} "
            f"fraction={recover_delta[1]:.3%}")

    print("VELOCITY_ADMISSION_CHECK: PASS "
          f"warm-vs-cold mean={match:.4f} "
          f"cold=0 warm=0 live=1 skipped=0 zero-vao=0 raw=0 recover=1")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"VELOCITY_ADMISSION_CHECK: missing binary {args.binary}",
              file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            checks(args.out.resolve(), args.binary.resolve())
    except (OSError, RuntimeError) as error:
        print(f"VELOCITY_ADMISSION_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
