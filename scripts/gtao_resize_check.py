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
}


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
        print(f"  resize frame={resize_frame}: first bind=blur, "
              f"recovery frame={recovery[0]} tex={recovery[1]}")
    except (OSError, ValueError, RuntimeError) as error:
        print(f"GTAO_RESIZE: FAIL: {error}", file=sys.stderr)
        return 1
    print("GTAO_RESIZE: PASS — stale alias dropped and current target restored")
    return 0


if __name__ == "__main__":
    sys.exit(main())
