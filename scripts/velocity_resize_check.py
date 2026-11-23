#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: G09 — repeated virtual resizes must unload the old velocity FBO/color/
#   depth tuple before loading the next one; one live tuple and a stable
#   RT_MEMORY total, not a per-resize allocation leak.

import re
import sys

import audit_common as audit


BASE = {
    "GX_FIXED_DT": "0.0166666667",
    "GX_FRAMES": "80",
    "GX_T_TAA": "1",
    "GX_T_BLOOM": "1",
    "GX_T_SSR": "0",
    "GX_T_SSAO": "0",
    "GX_T_FOG": "0",
    "GX_T_MSAA": "0",
    "GX_T_FXAA": "0",
    "GX_T_HUD": "0",
    "GX_RESIZE_STRESS": "641x479,643x481",
    "GX_RESIZE_STRESS_FRAME": "20",
    "GX_RESIZE_STRESS_EVERY": "2",
    "GX_RT_MEMORY": "1",
    "GX_T_VELOCITY_RESIZE_TRACE": "1",
}


def require(value, message):
    if not value:
        raise RuntimeError(message)


def main():
    if not audit.BIN.is_file():
        print(f"VELOCITY_RESIZE: binary missing: {audit.BIN}",
              file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            result = audit.run_scene(
                "--showcase", audit.scene_env(BASE, clean=True),
                width=800, height=600, fps=60, frames=80, timeout=240)
        log = audit.strip_ansi(result.stdout or "")
        require(result.returncode == 0,
                f"scene failed ({result.returncode})\n{log[-3000:]}")
        stress = re.findall(
            r"MAIN: resize stress -> (\d+)x(\d+) at frame (\d+) step=(\d+)",
            log)
        states = re.findall(
            r"VELOCITY_STATE frame=(\d+) size=(\d+)x(\d+) fbo=(\d+) "
            r"color=(\d+) depth=(\d+) vram=(\d+) total=(\d+) loaded=(\d+)",
            log)
        require(len(stress) == 20,
                f"expected 20 resize-stress steps, got {len(stress)}")
        by_frame = {int(state[0]): state for state in states}
        totals = []
        for width, height, frame, step in stress:
            state = by_frame.get(int(frame))
            require(state is not None,
                    f"missing velocity state for stress frame {frame}")
            _, size_w, size_h, fbo, color, depth, vram, total, loaded = state
            require(loaded == "1", f"velocity unloaded at frame {frame}")
            require(int(fbo) > 0 and int(color) > 0 and int(depth) > 0,
                    f"velocity tuple incomplete at frame {frame}")
            require((int(size_w), int(size_h)) == (int(width), int(height)),
                    f"velocity size mismatch at frame {frame}")
            require(int(vram) == int(width) * int(height) * 12,
                    f"velocity vram mismatch at frame {frame}")
            totals.append(int(total))
        require(len(totals) == 20, "missing velocity totals")
        spread = max(totals[-8:]) - min(totals[-8:])
        require(spread <= 1_000_000,
                f"velocity resize leaked render-target memory: "
                f"last-8 total spread {spread} bytes")
        print(f"  resize stress: 20 steps, one live velocity tuple, "
              f"total spread {spread / (1024.0 * 1024.0):.3f} MB")
    except (OSError, ValueError, RuntimeError) as error:
        print(f"VELOCITY_RESIZE: FAIL: {error}", file=sys.stderr)
        return 1
    print("VELOCITY_RESIZE: PASS — old velocity handles unloaded across "
          "repeated resizes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
