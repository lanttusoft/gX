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


STATE_KEYS = ("frame", "width", "height", "fbo", "color", "depth", "vram",
              "total", "loaded", "gen", "retired", "retired_gen",
              "retired_fbo", "retired_color", "retired_depth", "retired_vram",
              "name_reuse")
STATE_RE = re.compile(
    r"VELOCITY_STATE frame=(\d+) size=(\d+)x(\d+) fbo=(\d+) color=(\d+) "
    r"depth=(\d+) vram=(\d+) total=(\d+) loaded=(\d+) gen=(\d+) "
    r"retired=(\d+) retired_gen=(\d+) retired_fbo=(\d+) "
    r"retired_color=(\d+) retired_depth=(\d+) retired_vram=(\d+) "
    r"name_reuse=(\d+)")


def parse_states(log):
    states = []
    for match in STATE_RE.finditer(log):
        values = [int(item) for item in match.groups()]
        states.append(dict(zip(STATE_KEYS, values)))
    return states


def expected_reuse_mask(retired, current):
    mask = 0
    if retired["fbo"] and current["fbo"] == retired["fbo"]:
        mask |= 1
    if retired["color"] and current["color"] == retired["color"]:
        mask |= 2
    if retired["depth"] and current["depth"] == retired["depth"]:
        mask |= 4
    return mask


def check_lifecycle(states, stress):
    require(len(states) > 0, "missing velocity lifecycle states")
    by_frame = {}
    for state in states:
        frame = state["frame"]
        require(frame not in by_frame,
                f"duplicate velocity state at frame {frame}")
        by_frame[frame] = state
        require(state["loaded"] == 1, f"velocity unloaded at frame {frame}")
        require(state["fbo"] > 0 and state["color"] > 0
                and state["depth"] > 0,
                f"velocity tuple incomplete at frame {frame}")
        require(state["width"] > 0 and state["height"] > 0,
                f"velocity extent invalid at frame {frame}")
        require(state["vram"] == state["width"] * state["height"] * 12,
                f"velocity vram mismatch at frame {frame}")
        require(state["retired"] <= state["gen"],
                f"velocity retirement outranks load at frame {frame}")
    ordered = sorted(states, key=lambda state: state["frame"])
    require(ordered[0]["retired"] == 0,
            "velocity starts with retired allocations")

    stress_events = [(int(width), int(height), int(frame), int(step))
                     for width, height, frame, step in stress]
    stress_frames = set()
    reuse_steps = 0
    reuse_components = 0
    for width, height, frame, step in stress_events:
        require(frame not in stress_frames,
                f"duplicate velocity stress frame {frame}")
        stress_frames.add(frame)
        current = by_frame.get(frame)
        previous = by_frame.get(frame - 1)
        require(current is not None,
                f"missing velocity state for stress frame {frame}")
        require(previous is not None,
                f"missing velocity pre-resize state for frame {frame}")
        require((current["width"], current["height"]) == (width, height),
                f"velocity size mismatch at frame {frame}")
        require(current["retired"] == previous["retired"] + 1,
                f"stress step {step} did not retire exactly one tuple")
        require(current["gen"] == previous["gen"] + 1,
                f"stress step {step} did not load one new generation")
        require(current["retired_gen"] == previous["gen"],
                f"stress step {step} retired wrong generation")
        require((current["retired_fbo"], current["retired_color"],
                 current["retired_depth"])
                == (previous["fbo"], previous["color"], previous["depth"]),
                f"stress step {step} retired wrong handle tuple")
        require(current["retired_vram"] == previous["vram"],
                f"stress step {step} retired wrong vram accounting")
        expected = expected_reuse_mask(previous, current)
        require(current["name_reuse"] == expected,
                f"stress step {step} name-reuse accounting mismatch: "
                f"{current['name_reuse']} != {expected}")
        if expected:
            reuse_steps += 1
            reuse_components += bin(expected).count("1")

    for index in range(1, len(ordered)):
        previous = ordered[index - 1]
        current = ordered[index]
        if current["frame"] in stress_frames:
            continue
        require(current["gen"] == previous["gen"]
                and current["retired"] == previous["retired"],
                f"unexpected velocity lifecycle event at frame "
                f"{current['frame']}")
        require((current["retired_gen"], current["retired_fbo"],
                 current["retired_color"], current["retired_depth"],
                 current["retired_vram"], current["name_reuse"])
                == (previous["retired_gen"], previous["retired_fbo"],
                    previous["retired_color"], previous["retired_depth"],
                    previous["retired_vram"], previous["name_reuse"]),
                f"retirement state changed without resize at frame "
                f"{current['frame']}")

    last = ordered[-1]
    require(last["retired"] == len(stress_events),
            f"velocity retired {last['retired']} tuples for "
            f"{len(stress_events)} resizes")
    require(last["gen"] == ordered[0]["gen"] + len(stress_events),
            "velocity load generations do not match resize count")
    return {"retired": last["retired"],
            "loads": last["gen"] - ordered[0]["gen"],
            "reuse_steps": reuse_steps,
            "reuse_components": reuse_components}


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
        require(len(stress) == 20,
                f"expected 20 resize-stress steps, got {len(stress)}")
        states = parse_states(log)
        lifecycle = check_lifecycle(states, stress)
        by_frame = {state["frame"]: state for state in states}
        totals = []
        for width, height, frame, step in stress:
            state = by_frame.get(int(frame))
            require(state is not None,
                    f"missing velocity state for stress frame {frame}")
            require((state["width"], state["height"])
                    == (int(width), int(height)),
                    f"velocity size mismatch at frame {frame}")
            require(state["vram"] == int(width) * int(height) * 12,
                    f"velocity vram mismatch at frame {frame}")
            totals.append(state["total"])
        require(len(totals) == 20, "missing velocity totals")
        spread = max(totals[-8:]) - min(totals[-8:])
        require(spread <= 1_000_000,
                f"velocity resize leaked render-target memory: "
                f"last-8 total spread {spread} bytes")
        print(f"  resize stress: 20 steps, one live velocity tuple, "
              f"retired={lifecycle['retired']} loads={lifecycle['loads']} "
              f"name_reuse_steps={lifecycle['reuse_steps']} "
              f"reuse_components={lifecycle['reuse_components']}, "
              f"total spread {spread / (1024.0 * 1024.0):.3f} MB")
    except (OSError, ValueError, RuntimeError) as error:
        print(f"VELOCITY_RESIZE: FAIL: {error}", file=sys.stderr)
        return 1
    print("VELOCITY_RESIZE: PASS — old velocity handles unloaded and "
          "accounted across repeated resizes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
