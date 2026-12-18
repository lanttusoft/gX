#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I176 C06 — the planar capture must not leave a BeginTexture scope
#   open across the frame boundary. The buffer audit reports frame_scope_leak
#   for the initial unmatched clear scope; this gate requires zero.
"""Check the planar capture balances its wrapper texture scope."""

import argparse
from pathlib import Path
import re
import sys
import tempfile

import audit_common as audit


OUT = audit.SCRATCH / "planar_scope_check"
TARGET_BEGIN_RE = re.compile(
    r"DRAW_TARGET: begin .* fbo=(\d+) .* vp=(\d+)x(\d+) stack=(\d+)")
TARGET_END_RE = re.compile(
    r"DRAW_TARGET: end .* restore=(\d+) vp=(\d+)x(\d+) stack=(\d+)")
PASS_AUDIT_RE = re.compile(
    r"GFX_BUFFER_AUDIT frame=(\d+) pass=([a-z_]+) op=pass_(begin|end)")
#ai: GX-I224 P2-1 — independent ordered pass stream for runtime audit witness.
PASS_ORDER = (
    "shadow", "reflections", "scene_setup", "planar_owner", "clusters",
    "opaque", "terrain", "velocity", "resolve", "raymarch_depth", "water",
    "labels", "transparent", "oracle_gpu", "ssr_inputs", "ssr", "ssr_vis",
    "scene_copy", "ssr_resolve", "reflection_source", "ssgi", "fog", "bloom",
    "diffraction", "godray", "display", "lensflare", "ssr_comp", "posttarget",
    "depthvis", "present", "scene_mask", "particles", "weather", "splat",
    "motionblur", "dof", "taa", "ssao", "contact", "oracle_preview",
    "overlays", "hud", "palette", "interlace", "rtview",
)
CORE_PASSES = (
    "shadow", "reflections", "scene_setup", "opaque", "velocity", "resolve",
    "water", "labels", "transparent", "ssr_inputs", "ssr", "bloom", "display",
    "present", "overlays", "hud",
)


def validate_pass_stream(lines, require_taa=False):
    frames = {}
    for line in lines:
        match = PASS_AUDIT_RE.search(line)
        if not match:
            continue
        frame = int(match.group(1))
        frames.setdefault(frame, []).append((match.group(3), match.group(2)))
    if not frames:
        raise RuntimeError("buffer audit emitted no pass_begin/pass_end stream")
    complete = []
    for frame in sorted(frames):
        stack = []
        sequence = []
        for operation, name in frames[frame]:
            if name not in PASS_ORDER:
                raise RuntimeError(
                    f"unknown audited pass '{name}' at frame {frame}")
            if operation == "begin":
                if stack:
                    raise RuntimeError(
                        f"nested pass_begin {name} inside {stack[-1]} "
                        f"at frame {frame}")
                stack.append(name)
                sequence.append(name)
            else:
                if not stack or stack[-1] != name:
                    raise RuntimeError(
                        f"unmatched pass_end {name} at frame {frame}: "
                        f"stack={stack}")
                stack.pop()
        if stack:
            raise RuntimeError(
                f"unclosed pass scope(s) {stack} at frame {frame}")
        if not sequence:
            continue
        indices = [PASS_ORDER.index(name) for name in sequence]
        if indices != sorted(indices) or len(set(indices)) != len(indices):
            raise RuntimeError(
                f"pass stream order/duplicate drift at frame {frame}: "
                f"{sequence}")
        complete.append((frame, sequence))
    if len(complete) < 2:
        raise RuntimeError(
            f"too few complete audited frames: {len(complete)}")
    witnesses = [(frame, sequence) for frame, sequence in complete
                 if all(name in sequence for name in CORE_PASSES)]
    if not witnesses:
        raise RuntimeError(
            "no complete frame contains the required core pass order")
    for frame, sequence in witnesses:
        if sequence.index("present") > sequence.index("overlays"):
            raise RuntimeError(
                f"present after overlays at frame {frame}: {sequence}")
        if require_taa and "taa" in sequence:
            if sequence.index("present") > sequence.index("taa"):
                raise RuntimeError(
                    f"present after taa at frame {frame}: {sequence}")
    if require_taa:
        taa_frames = [(frame, sequence) for frame, sequence in witnesses
                      if "taa" in sequence]
        if not taa_frames:
            raise RuntimeError(
                "TAA pass stream witness missing from audited frames")
    return len(complete), witnesses[-1]


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.out.resolve()
    OUT.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=OUT))
    try:
        environment = audit.scene_env({
            "GX_FIXED_DT": "0.0166666667",
            "GX_T_BLOOM": "0",
            "GX_T_TAA": "0",
            "GX_T_FOG": "0",
            "GX_T_SSAO": "0",
            "GX_GFX_BUFFER_AUDIT": "1",
            "GX_DRAW_TARGET_TRACE": "1",
        }, clean=True)
        result = audit.run_scene(
            "--showcase-planar", environment, width=640, height=480,
            frames=31, shot_frame=30, timeout=180, check=True, clean=True)
        log = audit.strip_ansi(result.stdout or "")
        (run / "renderer.log").write_text(log)
        lines = log.splitlines()
        leaks = [line for line in lines if "frame_scope_leak" in line]
        mismatches = [line for line in lines
                      if "op=target_end" in line and "match=0" in line]
        errors = [line for line in lines
                  if "target_scope_underflow" in line
                  or "target_scope_overflow" in line]
        if leaks:
            raise RuntimeError(
                f"planar capture left {len(leaks)} scope leak(s): "
                f"{leaks[0]}")
        if mismatches:
            raise RuntimeError(
                f"planar target identity mismatch: {mismatches[0]}")
        if errors:
            raise RuntimeError(f"planar target scope error: {errors[0]}")
        starts = []
        nested = 0
        for line in lines:
            begin = TARGET_BEGIN_RE.search(line)
            if begin:
                starts.append((int(begin.group(1)),
                               (int(begin.group(2)), int(begin.group(3)))))
                continue
            end = TARGET_END_RE.search(line)
            if not end:
                continue
            depth = int(end.group(4))
            restore = int(end.group(1))
            viewport = (int(end.group(2)), int(end.group(3)))
            if not starts or depth != len(starts) - 1:
                raise RuntimeError(
                    f"unbalanced DRAW_TARGET stack: {line}")
            if depth > 0:
                enclosing = starts[depth - 1]
                if restore != enclosing[0] or viewport != enclosing[1]:
                    raise RuntimeError(
                        f"nested target restore {restore}/{viewport} != "
                        f"{enclosing}: {line}")
                nested += 1
            starts.pop()
        if starts:
            raise RuntimeError(
                f"unclosed DRAW_TARGET scope(s): {starts[-4:]}")
        if nested < 1:
            raise RuntimeError("no nested target restore exercised")
        audited_frames, (witness_frame, witness_passes) = (
            validate_pass_stream(lines))
        taa_run = run / "taa_stream"
        taa_run.mkdir(parents=True, exist_ok=True)
        with audit.settings_preserved():
            taa_environment = audit.scene_env({
                "GX_FIXED_DT": "0.0166666667",
                "GX_T_BLOOM": "1",
                "GX_T_TAA": "1",
                "GX_T_FOG": "0",
                "GX_T_SSAO": "0",
                "GX_T_FXAA": "0",
                "GX_GFX_BUFFER_AUDIT": "1",
            }, clean=True)
            taa_result = audit.run_scene(
                "--showcase-minimal", taa_environment, width=320, height=240,
                fps=60, frames=13, shot_frame=12,
                screenshot_dir=taa_run, timeout=180, check=True)
        taa_log = audit.strip_ansi(taa_result.stdout or "")
        (run / "renderer_taa.log").write_text(taa_log)
        taa_frames, (taa_witness_frame, taa_passes) = validate_pass_stream(
            taa_log.splitlines(), require_taa=True)
        print("PLANAR_SCOPE_CHECK: PASS scope_leaks=0 "
              f"target_mismatch=0 nested_restores={nested} "
              "nested_viewports=yes "
              f"pass_frames={audited_frames} witness={witness_frame}:"
              f"{len(witness_passes)} "
              f"taa_frames={taa_frames} taa_witness={taa_witness_frame}:"
              f"{len(taa_passes)} present_before_taa=yes")
        return 0
    except (OSError, RuntimeError) as error:
        print(f"PLANAR_SCOPE_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
