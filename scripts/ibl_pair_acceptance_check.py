#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: P1-7 — the irradiance/prefilter pair commits together. A missing second
#   candidate or a rejected late mip leaves the old pair active and releases
#   each pending name once.
"""Check IBL pair atomic publication under one-sided failures."""

import argparse
import re
import sys
from pathlib import Path

import audit_common as audit


OUT = audit.SCRATCH / "ibl_pair_acceptance_check"
WIDTH = 640
HEIGHT = 480
FRAME = 36
REFRESH_FRAME = 30
PAIR_RE = re.compile(
    r"IBL_PAIR: frame=(\d+) commit=(\d) active_irr=(\d+) active_pre=(\d+) "
    r"old_irr=(\d+) old_pre=(\d+) candidate_irr=(\d+) candidate_pre=(\d+) "
    r"released=(\d+) refresh=(\d)")


def capture(tag, extra):
    environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_FRAMES": str(FRAME),
        "GX_T_ENVAMBIENT": "1",
        "GX_IBL_PAIR_TRACE": "1",
        "GX_IBL_STATE_TRACE": "1",
        "GX_T_IBL_FORCE_REFRESH": str(REFRESH_FRAME),
        "GX_T_SSR": "0",
        "GX_T_BLOOM": "0",
        "GX_T_TAA": "0",
        "GX_T_SSAO": "0",
        "GX_T_PARTICLES": "0",
        **(extra or {}),
    }, clean=True)
    result = audit.run_scene(
        "--showcase-minimal", environment, width=WIDTH, height=HEIGHT,
        fps=None, frames=FRAME, shot_frame=None, screenshot_dir=None,
        timeout=240, check=True)
    log = audit.strip_ansi(result.stdout or "")
    rows = []
    for match in PAIR_RE.finditer(log):
        frame, commit, active_irr, active_pre, old_irr, old_pre, \
            candidate_irr, candidate_pre, released, refresh = match.groups()
        rows.append({
            "frame": int(frame),
            "commit": int(commit),
            "active_irr": int(active_irr),
            "active_pre": int(active_pre),
            "old_irr": int(old_irr),
            "old_pre": int(old_pre),
            "candidate_irr": int(candidate_irr),
            "candidate_pre": int(candidate_pre),
            "released": int(released),
            "refresh": int(refresh),
        })
    return rows, log


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def initial_pair(rows, tag):
    for row in rows:
        if row["commit"] == 1 and row["refresh"] == 0:
            return row
    raise RuntimeError(f"{tag}: initial pair trace missing")


def refresh_rows(rows, commit):
    return [row for row in rows if row["frame"] == REFRESH_FRAME
            and row["commit"] == commit]


def check_state(log):
    matches = re.findall(
        r"IBL_STATE: draw=(\d+)/(\d+) read=(\d+)/(\d+) "
        r"fbo=(\d) seamless=(\d)", log)
    require(bool(matches), "state: IBL_STATE trace missing")
    for draw_before, draw_after, read_before, read_after, fbo, seamless in matches:
        require(draw_before == draw_after,
                f"state: draw selector {draw_before}->{draw_after}")
        require(read_before == read_after,
                f"state: read selector {read_before}->{read_after}")
        require(fbo == "1", "state: draw FBO was not restored")
        require(seamless == "1", "state: seamless cap was not restored")


def check_success(rows):
    initial = initial_pair(rows, "success")
    commits = refresh_rows(rows, 1)
    require(len(commits) == 1,
            f"success: expected one refresh commit, got {commits}")
    row = commits[0]
    require(row["active_irr"] != initial["active_irr"]
            and row["active_pre"] != initial["active_pre"],
            f"success: pair did not swap ({row})")
    require(row["old_irr"] == initial["active_irr"]
            and row["old_pre"] == initial["active_pre"],
            f"success: old pair mismatch ({row})")
    require(row["released"] == 0,
            f"success: commit released a pending name ({row})")
    require(not [item for item in rows if item["commit"] == 0],
            "success: unexpected pair failure")


def check_failure(rows, tag, expected_released, candidate_pre_zero):
    initial = initial_pair(rows, tag)
    failures = refresh_rows(rows, 0)
    require(len(failures) == 1,
            f"{tag}: expected one refresh failure, got {failures}")
    row = failures[0]
    require(row["active_irr"] == initial["active_irr"]
            and row["active_pre"] == initial["active_pre"],
            f"{tag}: active pair changed after failure ({row})")
    require(row["old_irr"] == initial["active_irr"]
            and row["old_pre"] == initial["active_pre"],
            f"{tag}: old tuple mismatch ({row})")
    require(row["released"] == expected_released,
            f"{tag}: released {row['released']} candidates, expected "
            f"{expected_released}")
    if candidate_pre_zero:
        require(row["candidate_pre"] == 0,
                f"{tag}: missing prefilter candidate not recorded ({row})")
    require(not [item for item in rows
                 if item["frame"] >= REFRESH_FRAME and item["commit"] == 1],
            f"{tag}: a later commit authorized the failed pair")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    try:
        with audit.settings_preserved():
            success, success_log = capture("success", {})
            (out / "success.log").write_text(success_log)
            check_success(success)
            check_state(success_log)

            skip, skip_log = capture(
                "skip", {"GX_T_IBL_SKIP_PREFILTER": str(REFRESH_FRAME)})
            (out / "skip.log").write_text(skip_log)
            check_failure(skip, "skip", 1, True)

            mip, mip_log = capture("mip", {
                "GX_T_IBL_FAIL_FRAME": str(REFRESH_FRAME),
                "GX_T_IBL_FAIL_MIP": "2",
            })
            (out / "mip.log").write_text(mip_log)
            check_failure(mip, "mip", 2, False)
            require("IBL prefilter draw rejected" in mip_log,
                    "mip: rejected late draw was not reported")
    except (OSError, RuntimeError) as error:
        print(f"IBL_PAIR_ACCEPTANCE: FAIL — {error}", file=sys.stderr)
        return 1
    print("IBL_PAIR_ACCEPTANCE: PASS refresh swaps both names; missing "
          "prefilter and rejected late mip keep the old pair and release "
          "each candidate once")
    return 0


if __name__ == "__main__":
    sys.exit(main())
