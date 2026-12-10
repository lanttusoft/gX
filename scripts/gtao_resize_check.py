#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: G05 — the cached GTAO alias must not survive a resize. The first opaque
#   bind after resize uses the current blur map; later binds return to a
#   current accumulation target, never a stale handle.

import re
import sys

import audit_common as audit


BASE = {
    "GX_FIXED_DT": "0.0166666667",
    "GX_FRAMES": "60",
    "GX_T_SSAO": "1",
    "GX_T_TAA": "1",
    "GX_T_BLOOM": "1",
    "GX_T_SSR": "0",
    "GX_T_FOG": "0",
    "GX_T_MSAA": "0",
    "GX_T_FXAA": "0",
    "GX_T_HUD": "0",
    "GX_RESIZE_TEST": "641x479",
    "GX_RESIZE_TEST_FRAME": "30",
    "GX_T_SSAO_BIND_TRACE": "1",
    "GX_T_GTAO_ACCEPT_TRACE": "1",
    "GX_T_GTAO_ACCUM_REJECT_FRAME": "40",
    "GX_T_GTAO_ACCUM_GL_FAIL_FRAME": "42",
    "GX_T_GTAO_BLUR_REJECT_FRAME": "45",
    "GX_T_GTAO_GATHER_REJECT_FRAME": "50",
}

GTAO_ACCEPT_RE = re.compile(
    r"GTAO_ACCEPT frame=(\d+) gather=(\d) blur=(\d) accum=(\d) "
    r"commit=(\d) final=(\w+)")
GTAO_LOCS_RE = re.compile(
    r"GTAO_LOCS: cached=(\d) depth=(-?\d+) inv=(-?\d+) proj=(-?\d+) "
    r"res=(-?\d+) radius=(-?\d+)")


def require(value, message):
    if not value:
        raise RuntimeError(message)


def main():
    if not audit.BIN.is_file():
        print(f"GTAO_RESIZE: binary missing: {audit.BIN}", file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            result = audit.run_scene(
                "--showcase", audit.scene_env(BASE, clean=True),
                width=800, height=600, fps=60, frames=60, timeout=240)
        log = audit.strip_ansi(result.stdout or "")
        require(result.returncode == 0,
                f"scene failed ({result.returncode})\n{log[-3000:]}")
        resize = re.search(r"MAIN: resize test -> \d+x\d+ at frame (\d+)", log)
        require(resize is not None, "resize event missing")
        resize_frame = int(resize.group(1))
        binds = [
            (int(frame), int(tex), source, int(final), int(blur),
             int(accum_a), int(accum_b))
            for frame, tex, source, final, blur, accum_a, accum_b in re.findall(
                r"SSAO_BIND frame=(\d+) tex=(\d+) source=(\w+) final=(\d+) "
                r"blur=(\d+) accumA=(\d+) accumB=(\d+)", log)
        ]
        require(bool(binds), "SSAO bind trace missing")
        before = [bind for bind in binds if bind[0] < resize_frame]
        require(any(bind[2] == "gtao" for bind in before),
                "GTAO alias was not warm before resize")
        after = [bind for bind in binds if bind[0] >= resize_frame]
        require(bool(after), "no opaque bind after resize")
        first = after[0]
        require(first[2] == "blur" and first[1] == first[4] and first[3] == 0,
                f"first post-resize bind was not the current blur map: {first}")
        for bind in after:
            if bind[2] == "gtao":
                require(bind[1] in (bind[5], bind[6]),
                        f"post-resize GTAO bind used a stale handle: {bind}")
        recovery = next((bind for bind in after
                         if bind[0] >= resize_frame + 3
                         and bind[2] == "gtao"), None)
        require(recovery is not None,
                "GTAO did not return to a current accumulation target")

        accepts = {
            int(frame): (int(gather), int(blur), int(accum), int(commit),
                         final)
            for frame, gather, blur, accum, commit, final in
            GTAO_ACCEPT_RE.findall(log)
        }
        require(bool(accepts), "GTAO acceptance trace missing")
        accum_reject = accepts.get(40)
        require(accum_reject is not None and accum_reject[2] == 0
                and accum_reject[3] == 0 and accum_reject[4] == "blur",
                f"rejected GTAO accumulation was committed: {accum_reject}")
        accum_recover = accepts.get(41)
        require(accum_recover is not None and accum_recover[2] == 1
                and accum_recover[3] == 1,
                f"GTAO accumulation did not recover: {accum_recover}")
        gl_fail = accepts.get(42)
        require(gl_fail is not None and gl_fail[2] == 0
                and gl_fail[3] == 0 and gl_fail[4] == "blur",
                f"GTAO GL-error accumulation was committed: {gl_fail}")
        gl_recover = accepts.get(43)
        require(gl_recover is not None and gl_recover[2] == 1
                and gl_recover[3] == 1,
                f"GTAO accumulation did not recover from a GL error: "
                f"{gl_recover}")
        blur_reject = accepts.get(45)
        require(blur_reject is not None and blur_reject[1] == 0
                and blur_reject[2] == 0 and blur_reject[3] == 0
                and blur_reject[4] == "neutral",
                f"rejected GTAO blur was committed: {blur_reject}")
        gather_reject = accepts.get(50)
        require(gather_reject is not None and gather_reject[0] == 0
                and gather_reject[1] == 0 and gather_reject[2] == 0
                and gather_reject[3] == 0
                and gather_reject[4] == "neutral",
                f"rejected GTAO gather was committed: {gather_reject}")
        gather_recover = accepts.get(51)
        require(gather_recover is not None and gather_recover[0] == 1
                and gather_recover[1] == 1 and gather_recover[2] == 1
                and gather_recover[3] == 1,
                f"GTAO gather did not recover: {gather_recover}")
        print(f"  resize frame={resize_frame}: first bind=blur, "
              f"recovery frame={recovery[0]} tex={recovery[1]} "
              f"accum reject=40/41, GL fail=42/43, blur reject=45, "
              f"gather reject=50/51")

        #ai: GX-I197 — hold the unrelated SSGI program unavailable; GTAO must
        #    still cache its own locations and run.
        subset = dict(BASE)
        for key in ("GX_RESIZE_TEST", "GX_RESIZE_TEST_FRAME",
                    "GX_T_GTAO_ACCUM_REJECT_FRAME",
                    "GX_T_GTAO_BLUR_REJECT_FRAME",
                    "GX_T_GTAO_GATHER_REJECT_FRAME"):
            subset.pop(key, None)
        subset.update({
            "GX_FRAMES": "30",
            "GX_T_SSGI_SHADER_FAIL": "1",
            "GX_T_SSAO_LOCS_TRACE": "1",
        })
        with audit.settings_preserved():
            result = audit.run_scene(
                "--showcase", audit.scene_env(subset, clean=True),
                width=800, height=600, fps=60, frames=30, timeout=240)
        subset_log = audit.strip_ansi(result.stdout or "")
        require(result.returncode == 0,
                f"SSGI-unavailable run failed ({result.returncode})")
        locs = GTAO_LOCS_RE.search(subset_log)
        require(locs is not None and locs.group(1) == "1",
                "GTAO locations were not cached without the SSGI program")
        require(all(int(value) >= 0 for value in locs.groups()[1:]),
                f"GTAO locations incomplete without SSGI: {locs.groups()}")
        require(re.search(
            r"GTAO_ACCEPT frame=20 gather=1 blur=1 accum=1 commit=1",
            subset_log) is not None,
            "GTAO did not run with the SSGI program unavailable")
        require("SSGI_HELD: loaded=0" in subset_log,
                "SSGI was not actually held out")
    except (OSError, ValueError, RuntimeError) as error:
        print(f"GTAO_RESIZE: FAIL: {error}", file=sys.stderr)
        return 1
    print("GTAO_RESIZE: PASS — stale alias dropped and current target restored")
    return 0


if __name__ == "__main__":
    sys.exit(main())
