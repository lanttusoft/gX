#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: G02 — MSAA must publish a current depth resolve. The scene and
#   multisample depths share a 24-bit format, llvmpipe resolves them without a
#   format-mismatch blit, and a forced failure falls back to a known far clear.
#ai: P1-1 — a failed color resolve must clear the scene and invalidate the
#   frame; neither the resolved source nor Present may reuse the warm image.

import os
from pathlib import Path
import re
import struct
import sys
import tempfile

import numpy as np

import audit_common as audit


SOFTWARE = {
    "GALLIUM_DRIVER": "llvmpipe",
    "LIBGL_ALWAYS_SOFTWARE": "1",
    "__GLX_VENDOR_LIBRARY_NAME": "mesa",
}
BASE = {
    "GX_FIXED_DT": "0.0166666667",
    "GX_FRAMES": "30",
    "GX_T_MSAA": "4",
    "GX_T_BLOOM": "1",
    "GX_T_SSR": "0",
    "GX_T_SSAO": "0",
    "GX_T_FOG": "0",
    "GX_T_TAA": "0",
    "GX_T_FXAA": "0",
    "GX_T_HUD": "0",
    "GX_T_MSAA_DEPTH_TRACE": "1",
    "GX_T_MSAA_DEPTH_DUMP": "1",
    "GX_T_MSAA_COLOR_DUMP": "1",
    "GX_T_MSAA_PRESENT_DUMP": "1",
    "GX_RT_DUMP_FRAME": "20",
    "GX_RT_DUMP_COUNT": "1",
}


def require(value, message):
    if not value:
        raise RuntimeError(message)


def read_depth(path):
    data = path.read_bytes()
    magic, width, height, channels = struct.unpack_from("<8sIII", data, 0)
    require(magic == b"GXRTF32\0" and channels == 1,
            f"invalid depth dump header: {path}")
    values = np.frombuffer(data, dtype="<f4", offset=20)
    require(values.size == width * height,
            f"invalid depth dump payload: {path}")
    image = values.reshape(height, width)
    require(np.isfinite(image).all(), f"non-finite resolved depth: {path}")
    return image


def read_color(path):
    data = path.read_bytes()
    magic, width, height, channels = struct.unpack_from("<8sIII", data, 0)
    require(magic == b"GXRTF32\0" and channels == 4,
            f"invalid color dump header: {path}")
    values = np.frombuffer(data, dtype="<f4", offset=20)
    require(values.size == width * height * 4,
            f"invalid color dump payload: {path}")
    image = values.reshape(height, width, 4)
    require(np.isfinite(image).all(), f"non-finite color dump: {path}")
    return image


def capture(root, name, extra=None, shot_frame=20):
    directory = root / name
    directory.mkdir(parents=True, exist_ok=True)
    environment = audit.scene_env({
        **SOFTWARE,
        **BASE,
        "GX_RT_DUMP_DIR": str(directory),
        **(extra or {}),
    }, clean=True)
    with audit.settings_preserved():
        result = audit.run_scene(
            "--showcase-minimal", environment, width=640, height=480,
            fps=60, frames=30, shot_frame=shot_frame, screenshot_dir=directory,
            timeout=180)
    require(result.returncode == 0,
            f"{name}: process failed ({result.returncode})\n"
            f"{result.stdout[-3000:]}")
    log = audit.strip_ansi(result.stdout or "")
    require("Renderer: llvmpipe" in log,
            f"{name}: llvmpipe renderer was not selected")
    depth = sorted(directory.glob("msaa_resolved_depth_*.gxrt"))
    color = sorted(directory.glob("msaa_resolved_color_*.gxrt"))
    present = sorted(directory.glob("msaa_present_*.gxrt"))
    require(bool(depth), f"{name}: post-resolve depth dump missing")
    require(bool(color), f"{name}: post-resolve color dump missing")
    require(bool(present), f"{name}: post-present dump missing")
    return (log, [read_depth(path) for path in depth],
            [read_color(path) for path in color],
            [read_color(path) for path in present])


def shot_black_fraction(directory):
    shot = audit.newest_shot(directory)
    require(shot is not None, f"{directory}: screenshot missing")
    return audit.black_fraction(audit.load_rgb(shot))


def check_resolved(root):
    log, depths, colors, presents = capture(root, "resolved")
    depth = depths[-1]
    color = colors[-1]
    present = presents[-1]
    match = re.search(
        r"MSAA_DEPTH: resolved=(\d) cleared=(\d) fallback=(\S+) "
        r"scene=(\d+)/(\d+) msaa=(\d+)/(\d+)", log)
    require(match is not None, "depth resolve trace missing")
    resolved, cleared = int(match.group(1)), int(match.group(2))
    fallback = match.group(3)
    scene_id, scene_format, msaa_id, msaa_format = map(
        int, match.groups()[3:])
    require(scene_id > 0 and msaa_id > 0 and scene_id != msaa_id,
            "scene/MSAA depth handles were not distinct")
    require(scene_format > 0 and scene_format == msaa_format,
            f"depth formats differ: scene={scene_format} msaa={msaa_format}")
    require(resolved == 1 and cleared == 0 and fallback == "none",
            f"depth resolve did not succeed: resolved={resolved} "
            f"cleared={cleared} fallback={fallback}")
    require("color=1" in log,
            "color resolve did not report success")
    require("in glBlitFramebuffer" not in log,
            "depth resolve emitted a glBlitFramebuffer GL error")
    require(depth.min() < 0.99 and depth.max() >= 0.999,
            f"resolved depth wedge missing: min={depth.min():.6f} "
            f"max={depth.max():.6f}")
    require(len(np.unique(depth)) > 10,
            "resolved depth is uniform (retained or cleared)")
    require(np.abs(color[..., :3]).mean() > 0.001,
            "resolved color is empty")
    require(np.abs(present[..., :3]).mean() > 0.001,
            "presented frame is empty")
    require("frame not presented" not in log,
            "valid scene was not presented")
    print(f"  resolved: formats={scene_format}/{msaa_format} "
          f"min={depth.min():.6f} max={depth.max():.6f} "
          f"unique={len(np.unique(depth))}")


def check_fallback(root):
    log, depths, colors, presents = capture(
        root, "forced_fail", {"GX_T_MSAA_DEPTH_FAIL": "1"})
    depth = depths[-1]
    require("MSAA_DEPTH: resolved=0 cleared=1 fallback=clear_far" in log,
            "forced depth-resolve failure did not report the clear fallback")
    require(np.all(depth == 1.0),
            f"fallback depth is not a known far clear: "
            f"min={depth.min():.6f} max={depth.max():.6f}")
    require(np.abs(colors[-1][..., :3]).mean() > 0.001,
            "depth-only failure did not retain the resolved color")
    require(np.abs(presents[-1][..., :3]).mean() > 0.001,
            "depth-only failure did not present the resolved color")
    require("presenting a cleared surface" not in log,
            "depth-only failure cleared a valid frame")
    print("  forced failure: known far clear, color still admitted")


def check_color_failure(root):
    name = "forced_color_fail"
    log, depths, colors, presents = capture(
        root, name, {"GX_T_MSAA_COLOR_FAIL": "1"})
    require("MSAA_COLOR: color resolve failed" in log,
            "forced color failure was not reported")
    require("scene color cleared" in log,
            "forced color failure did not clear the scene")
    require(re.search(
        r"MSAA_DEPTH: resolved=0 cleared=1 fallback=clear_far[^\n]*color=0", log),
        "color failure did not fall back to a known depth clear")
    require(np.all(depths[-1] == 1.0),
            f"color-failure depth is not a known far clear: "
            f"min={depths[-1].min():.6f} max={depths[-1].max():.6f}")
    require(np.all(colors[-1][..., :3] == 0.0),
            "color failure retained scene color")
    require(np.all(colors[-1][..., 3] == 1.0),
            "color failure did not publish the known clear alpha")
    require(np.all(presents[-1][..., :3] == 0.0),
            "color failure presented a non-cleared frame")
    require(shot_black_fraction(root / name) > 0.98,
            "color-failure screenshot is not a cleared surface")
    print("  forced color failure: scene invalidated, clear presented")


def check_cut_reference(root):
    name = "cut_reference"
    log, depths, colors, presents = capture(root, name, {
        "GX_CAM_CUT_FRAME": "20",
        "GX_CAM_CUT_YAW": "180",
        "GX_RT_DUMP_FRAME": "19",
        "GX_RT_DUMP_COUNT": "3",
    }, shot_frame=22)
    require(len(colors) >= 3 and len(presents) >= 3,
            "cut reference dumps were not all written")
    require(np.abs(colors[0][..., :3] - colors[1][..., :3]).mean() > 0.01,
            "camera cut did not produce a distinct scene B")
    require(np.abs(presents[1][..., :3]).std() > 0.01,
            "reference presentation is uniform")
    require(np.abs(presents[2][..., :3]).mean() > 0.001,
            "reference recovery frame is empty")
    print("  cut reference: scene B and recovery resolved/presented")
    return (colors[1], presents[1], colors[2], presents[2])


def check_color_failure_after_warm(root, ref_color, ref_present,
                                   ref_recovery_color, ref_recovery_present):
    name = "color_fail_after_warm"
    log, depths, colors, presents = capture(root, name, {
        "GX_CAM_CUT_FRAME": "20",
        "GX_CAM_CUT_YAW": "180",
        "GX_T_MSAA_COLOR_FAIL_FRAME": "20",
        "GX_RT_DUMP_FRAME": "19",
        "GX_RT_DUMP_COUNT": "3",
    }, shot_frame=22)
    require(len(colors) >= 3 and len(presents) >= 3,
            "warm/failed/recovery dumps were not all written")
    warm, failed, recovered = colors[0], colors[1], colors[2]
    require(np.abs(warm[..., :3]).mean() > 0.001,
            "warm scene A is empty")
    require(np.abs(warm[..., :3] - failed[..., :3]).mean() > 0.01,
            "failed frame retained warm scene A")
    require(np.abs(failed[..., :3] - ref_color[..., :3]).mean() > 0.01,
            "failed frame equals the no-failure scene B")
    require(np.abs(presents[1][..., :3] - ref_present[..., :3]).mean() > 0.01,
            "Present equals the no-failure scene B on a failed resolve")
    require(np.all(failed[..., :3] == 0.0),
            "failed resolve did not clear the resolved scene")
    require(re.search(
        r"MSAA_DEPTH: resolved=0 cleared=1 fallback=clear_far[^\n]*color=0", log),
        "failed color frame did not clear depth")
    require(np.all(depths[1] == 1.0),
            "failed color frame did not publish the far depth clear")
    require(np.abs(presents[0][..., :3]).mean() > 0.001,
            "warm frame was not presented")
    require(np.abs(presents[0][..., :3] - presents[1][..., :3]).mean() > 0.01,
            "Present retained warm scene A")
    require(np.all(presents[1][..., :3] == 0.0),
            "Present did not clear the invalid frame")
    require(np.abs(recovered[..., :3] - ref_recovery_color[..., :3]).mean()
            < 1e-5,
            "resolve did not recover to the reference frame 21")
    require(np.abs(presents[2][..., :3] - ref_recovery_present[..., :3]).mean()
            < 0.01,
            "Present did not recover close to the reference frame 21")
    require("frame not presented" in log
            and "presenting a cleared surface" in log,
            "invalid frame was not routed to the display clear")
    traces = [line for line in log.splitlines()
              if "MSAA_DEPTH: resolved=" in line]
    require(traces and "resolved=1" in traces[-1] and "color=1" in traces[-1],
            "resolve did not recover after the one-shot failure")
    require(shot_black_fraction(root / name) < 0.5,
            "frame after the one-shot failure was not presented")
    print("  warm A / failed B: rejected, then recovered next frame")


def check_color_failure_depth_consumers(root):
    name = "color_fail_depth_consumers"
    log, depths, colors, presents = capture(root, name, {
        "GX_T_CONTACT": "1",
        "GX_T_CONTACT_TRACE": "1",
        "GX_T_SSAO": "1",
        "GX_T_GTAO_ACCEPT_TRACE": "1",
        "GX_GFX_TRANSPARENT_BG": "1",
        "GX_T_SCENE_MASK_TRACE": "1",
        "GX_CAM_CUT_FRAME": "20",
        "GX_CAM_CUT_YAW": "180",
        "GX_T_MSAA_COLOR_FAIL_FRAME": "20",
        "GX_RT_DUMP_FRAME": "19",
        "GX_RT_DUMP_COUNT": "3",
    }, shot_frame=22)
    require(len(colors) >= 3 and len(presents) >= 3,
            "depth-consumer failure dumps were not all written")
    require("GTAO_ACCEPT frame=19 gather=1 blur=1" in log,
            "SSAO was not admitted on the warm frame")
    require("CONTACT_FINAL: frame=19 accepted=1" in log,
            "contact was not admitted on the warm frame")
    require("SCENE_MASK_READY: frame=19 admitted=1" in log,
            "scene mask was not admitted on the warm frame")
    require("GTAO_ACCEPT frame=20 " not in log,
            "SSAO consumed depth-only freshness on a failed color resolve")
    require("CONTACT_FINAL: frame=20 " not in log,
            "contact shadow consumed depth-only freshness on a failed color resolve")
    require(re.search(
        r"SCENE_MASK_READY: frame=20 admitted=0 color=0 depth=1", log),
        "scene mask consumed depth-only freshness on a failed color resolve")
    require("GTAO_ACCEPT frame=21 gather=1 blur=1" in log,
            "SSAO did not recover after the color-failure frame")
    require("CONTACT_FINAL: frame=21 accepted=1" in log,
            "contact did not recover after the color-failure frame")
    require("SCENE_MASK_READY: frame=21 admitted=1" in log,
            "scene mask did not recover after the color-failure frame")
    require(np.all(depths[1] == 1.0),
            "failed color frame did not retain the known far depth clear")
    require(np.all(presents[1][..., :3] == 0.0),
            "failed color frame presented stale depth-consumer output")
    print("  color failure: SSAO/contact/scene-mask skipped while depth admitted, recovery exact")


def check_stale_source_not_presented(root):
    name = "stale_source"
    log, depths, colors, presents = capture(root, name, {
        "GX_CAM_CUT_FRAME": "20",
        "GX_CAM_CUT_YAW": "180",
        "GX_T_MSAA_COLOR_FAIL_FRAME": "20",
        "GX_T_MSAA_COLOR_CLEAR_FAIL": "1",
        "GX_T_SCENE_COPY_TRACE": "1",
        "GX_RT_DUMP_FRAME": "19",
        "GX_RT_DUMP_COUNT": "2",
    }, shot_frame=21)
    require(len(colors) >= 2 and len(presents) >= 2,
            "warm/stale dumps were not both written")
    warm, stale = colors[0], colors[-1]
    require(np.abs(warm[..., :3]).mean() > 0.001,
            "warm scene A is empty")
    require(np.abs(warm[..., :3] - stale[..., :3]).mean() < 1e-6,
            "clear-failure control did not retain warm scene A")
    require(np.all(presents[-1][..., :3] == 0.0),
            "Present admitted the retained scene A")
    require("known clear failed; scene invalidated" in log,
            "clear failure was not reported as an invalid scene")
    require("presenting a cleared surface" in log,
            "clear failure did not route Present to the clear")
    require("SCENE_COPY: frame=19" in log,
            "scene-copy trace was not active on the warm frame")
    require("SCENE_COPY: frame=20" not in log,
            "invalid scene was still copied into a current scratch")
    print("  clear failure: retained A not copied or presented")


def check_depth_failure_after_warm(root, ref_color, ref_present):
    name = "depth_fail_after_warm"
    log, depths, colors, presents = capture(root, name, {
        "GX_CAM_CUT_FRAME": "20",
        "GX_CAM_CUT_YAW": "180",
        "GX_T_MSAA_DEPTH_FAIL_FRAME": "20",
        "GX_RT_DUMP_FRAME": "19",
        "GX_RT_DUMP_COUNT": "2",
    }, shot_frame=21)
    require(len(colors) >= 2 and len(presents) >= 2,
            "warm/failed dumps were not both written")
    warm, admitted = colors[0], colors[-1]
    require(np.abs(warm[..., :3]).mean() > 0.001,
            "warm scene A is empty")
    require(np.abs(admitted[..., :3]).mean() > 0.001,
            "depth-only failure rejected scene B color")
    require(np.abs(warm[..., :3] - admitted[..., :3]).mean() > 0.01,
            "depth-only failure did not admit scene B")
    require(np.abs(admitted[..., :3] - ref_color[..., :3]).mean() < 1e-5,
            "depth-only failure did not match the no-failure scene B")
    require(re.search(
        r"MSAA_DEPTH: resolved=0 cleared=1 fallback=clear_far[^\n]*color=1", log),
        "depth-only failure did not keep color acceptance")
    require(np.all(depths[-1] == 1.0),
            "depth-only failure did not publish the far depth clear")
    require(np.abs(presents[-1][..., :3]).mean() > 0.001,
            "depth-only failure cleared a valid frame")
    require(np.abs(presents[-1][..., :3] - ref_present[..., :3]).mean() < 1e-4,
            "Present did not match the no-failure scene B")
    require(np.abs(presents[0][..., :3] - presents[-1][..., :3]).mean() > 0.01,
            "Present did not admit scene B under depth-only failure")
    require("presenting a cleared surface" not in log,
            "depth-only failure was not presented")
    require(shot_black_fraction(root / name) < 0.5,
            "depth-only failure screenshot is unexpectedly black")
    print("  depth-only failure: scene B color still admitted")


def check_depth_failure_depth_consumers(root):
    log, depths, colors, presents = capture(root, "depth_fail_consumers", {
        "GX_CAM_CUT_FRAME": "20",
        "GX_CAM_CUT_YAW": "180",
        "GX_T_MSAA_DEPTH_FAIL_FRAME": "20",
        "GX_T_CONTACT": "1",
        "GX_T_CONTACT_TRACE": "1",
        "GX_T_SSAO": "1",
        "GX_T_GTAO_ACCEPT_TRACE": "1",
        "GX_GFX_TRANSPARENT_BG": "1",
        "GX_T_SCENE_MASK_TRACE": "1",
        "GX_RT_DUMP_FRAME": "20",
        "GX_RT_DUMP_COUNT": "1",
    }, shot_frame=20)
    require("GTAO_ACCEPT frame=20 gather=1 blur=1" in log,
            "depth-only failure suppressed SSAO with fresh color")
    require("CONTACT_FINAL: frame=20 accepted=1" in log,
            "depth-only failure suppressed contact with fresh color")
    require("SCENE_MASK_READY: frame=20 admitted=1 color=1 depth=1" in log,
            "depth-only failure suppressed the scene mask with fresh color")
    require(np.all(depths[-1] == 1.0),
            "depth-only consumer arm did not retain the far depth clear")
    require(np.abs(presents[-1][..., :3]).mean() > 0.001,
            "depth-only consumer arm cleared a valid frame")
    print("  depth-only failure: SSAO/contact/scene-mask still admitted")


def main():
    if not audit.BIN.is_file():
        print(f"MSAA_DEPTH_RESOLVE: binary missing: {audit.BIN}",
              file=sys.stderr)
        return 1
    try:
        os.makedirs("/tmp/opencode", exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="msaa_depth_resolve_",
                                         dir="/tmp/opencode") as temporary:
            root = Path(temporary)
            check_resolved(root)
            check_fallback(root)
            check_color_failure(root)
            (ref_color, ref_present,
             ref_recovery_color, ref_recovery_present) = check_cut_reference(root)
            check_color_failure_after_warm(
                root, ref_color, ref_present,
                ref_recovery_color, ref_recovery_present)
            check_stale_source_not_presented(root)
            check_color_failure_depth_consumers(root)
            check_depth_failure_after_warm(root, ref_color, ref_present)
            check_depth_failure_depth_consumers(root)
    except (OSError, ValueError, RuntimeError) as error:
        print(f"MSAA_DEPTH_RESOLVE: FAIL: {error}", file=sys.stderr)
        return 1
    print("MSAA_DEPTH_RESOLVE: PASS — llvmpipe 4x depth resolve, "
          "matching formats, known far fallback, failed color invalidated "
          "and rejected by both the resolved source and Present")
    return 0


if __name__ == "__main__":
    sys.exit(main())
