#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: P1-6 — a rejected TAA resolve must not copy beauty/history, advance
#   parity/index or move lastResolveFrame. A second view in the same frame
#   must invalidate history even when the first view committed. A Present
#   clear/failure is not scene history either.
"""Check TAA resolve publication is accepted before history advances."""

import argparse
import re
import sys
from pathlib import Path

import audit_common as audit

PRESENT_STATE_RE = re.compile(
    r"PRESENT_STATE: frame=(\d+) displayFresh=(\d) outcome=(\d) "
    r"route=([\w-]+)")


OUT = audit.SCRATCH / "taa_resolve_acceptance_check"
WIDTH = 640
HEIGHT = 480
FRAME = 24
REJECT_FRAME = 20
RESOLVE_RE = re.compile(
    r"TAA_RESOLVE: frame=(\d+) accepted=(\d) reason=([\w-]+) index=(\d+) "
    r"parity=(\d) last=(\d+) history=(\d) clear=(\d)")


def capture(tag, extra):
    environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_FRAMES": str(FRAME),
        "GX_T_TAA": "1",
        "GX_T_TAA_RESOLVE_TRACE": "1",
        "GX_T_BLOOM": "0",
        "GX_T_SSAO": "0",
        "GX_T_SSR": "0",
        "GX_T_FOG": "0",
        "GX_T_PARTICLES": "0",
        **(extra or {}),
    }, clean=True)
    result = audit.run_scene(
        "--showcase-minimal", environment, width=WIDTH, height=HEIGHT,
        fps=None, frames=FRAME, shot_frame=None, screenshot_dir=None,
        timeout=180, check=True)
    log = audit.strip_ansi(result.stdout or "")
    rows = {}
    for match in RESOLVE_RE.finditer(log):
        frame, accepted, reason, index, parity, last, history, clear = \
            match.groups()
        rows.setdefault(int(frame), []).append({
            "accepted": int(accepted),
            "reason": reason,
            "index": int(index),
            "parity": int(parity),
            "last": int(last),
            "history": int(history),
            "clear": int(clear),
        })
    return rows, log


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def last(rows, frame, tag):
    require(frame in rows and rows[frame], f"{tag}: frame {frame} trace missing")
    return rows[frame][-1]


def check_single_reject(rows):
    before = last(rows, REJECT_FRAME - 1, "single")
    rejected = last(rows, REJECT_FRAME, "single")
    after = last(rows, REJECT_FRAME + 1, "single")
    require(before["accepted"] == 1, "single: warm resolve was not accepted")
    require(rejected["accepted"] == 0 and rejected["reason"] == "draw",
            f"single: rejection not observed ({rejected})")
    require(len(rows[REJECT_FRAME]) == 1,
            "single: unexpected second resolve in the reject frame")
    for key in ("index", "parity", "last"):
        require(rejected[key] == before[key],
                f"single: rejected resolve changed {key} "
                f"({rejected[key]} != {before[key]})")
    require(rejected["history"] == 0 and rejected["clear"] == 1,
            f"single: rejected resolve kept history ({rejected})")
    require(after["accepted"] == 1 and after["history"] == 1
            and after["clear"] == 0,
            f"single: recovery did not commit clean history ({after})")
    require(after["index"] == before["index"] + 1,
            f"single: recovery index {after['index']} != "
            f"{before['index'] + 1}")
    require(after["parity"] != before["parity"],
            "single: recovery did not flip parity once")
    require(after["last"] == REJECT_FRAME + 1,
            f"single: recovery stamp {after['last']} != {REJECT_FRAME + 1}")


def check_second_view_reject(rows):
    before = last(rows, REJECT_FRAME - 1, "second")
    frame_rows = rows.get(REJECT_FRAME, [])
    require(len(frame_rows) >= 2,
            f"second: expected two resolves, got {frame_rows}")
    committed = frame_rows[0]
    rejected = frame_rows[-1]
    require(committed["accepted"] == 1,
            f"second: first view did not commit ({committed})")
    require(rejected["accepted"] == 0
            and rejected["reason"] == "second_view",
            f"second: second-view rejection not observed ({rejected})")
    require(rejected["history"] == 0 and rejected["clear"] == 1,
            f"second: first-view stamp authorized the failed view ({rejected})")
    require(rejected["index"] <= committed["index"],
            f"second: rejected view advanced the sample index ({rejected})")
    after = last(rows, REJECT_FRAME + 1, "second")
    require(after["accepted"] == 1 and after["history"] == 1
            and after["clear"] == 0,
            f"second: recovery did not commit clean history ({after})")
    require(after["index"] == 1,
            f"second: recovery index {after['index']} != 1")
    require(before["accepted"] == 1,
            "second: warm resolve before the two-view frame was not accepted")


def check_present_reject(rows, reason):
    before = last(rows, REJECT_FRAME - 1, "present")
    rejected = last(rows, REJECT_FRAME, "present")
    after = last(rows, REJECT_FRAME + 1, "present")
    require(before["accepted"] == 1,
            "present: warm resolve was not accepted")
    require(rejected["accepted"] == 0 and rejected["reason"] == reason,
            f"present: {reason} rejection not observed ({rejected})")
    require(len(rows[REJECT_FRAME]) == 1,
            "present: unexpected second resolve in the reject frame")
    for key in ("index", "parity", "last"):
        require(rejected[key] == before[key],
                f"present: rejected resolve changed {key} "
                f"({rejected[key]} != {before[key]})")
    require(rejected["history"] == 0 and rejected["clear"] == 1,
            f"present: rejected resolve kept history ({rejected})")
    require(after["accepted"] == 1 and after["history"] == 1
            and after["clear"] == 0,
            f"present: recovery did not commit clean history ({after})")
    require(after["index"] == before["index"] + 1,
            f"present: recovery index {after['index']} != "
            f"{before['index'] + 1}")
    require(after["parity"] != before["parity"],
            "present: recovery did not flip parity once")
    require(after["last"] == REJECT_FRAME + 1,
            f"present: recovery stamp {after['last']} != {REJECT_FRAME + 1}")


def require_present_state(log, frame, display_fresh, outcome, route):
    match = [m for m in PRESENT_STATE_RE.findall(log)
             if int(m[0]) == frame]
    require(bool(match),
            f"present state trace for frame {frame} missing")
    _, fresh, got_outcome, got_route = match[-1]
    require(int(fresh) == display_fresh and int(got_outcome) == outcome
            and got_route == route,
            f"present state frame {frame} was "
            f"fresh={fresh} outcome={got_outcome} route={got_route}, "
            f"expected {display_fresh}/{outcome}/{route}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    try:
        with audit.settings_preserved():
            single, single_log = capture(
                "single", {"GX_T_TAA_DRAW_REJECT": str(REJECT_FRAME)})
            (out / "single.log").write_text(single_log)
            check_single_reject(single)

            second, second_log = capture(
                "second", {"GX_T_TAA_SECOND_VIEW_REJECT": str(REJECT_FRAME)})
            (out / "second.log").write_text(second_log)
            check_second_view_reject(second)

            present, present_log = capture("present_clear", {
                "GX_T_PRESENT_BLIT_FAIL_FRAME": str(REJECT_FRAME),
                "GX_T_PRESENT_TRACE": "1"})
            (out / "present_clear.log").write_text(present_log)
            check_present_reject(present, "present-clear")
            require_present_state(present_log, REJECT_FRAME, 1, 2, "clear")

            present_fail, present_fail_log = capture("present_fail", {
                "GX_T_PRESENT_BLIT_FAIL_FRAME": str(REJECT_FRAME),
                "GX_T_PRESENT_CLEAR_FAIL": "1",
                "GX_T_PRESENT_TRACE": "1"})
            (out / "present_fail.log").write_text(present_fail_log)
            check_present_reject(present_fail, "present-fail")
            require_present_state(present_fail_log, REJECT_FRAME, 0, 3,
                                  "none")
    except (OSError, RuntimeError) as error:
        print(f"TAA_RESOLVE_ACCEPTANCE: FAIL — {error}", file=sys.stderr)
        return 1
    print("TAA_RESOLVE_ACCEPTANCE: PASS "
          f"reject frame {REJECT_FRAME} unchanged; second-view reject "
          "invalidates first history; present clear/fail reject history "
          "and failed clear invalidates displayFresh; frame 21 recovers")
    return 0


if __name__ == "__main__":
    sys.exit(main())
