#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: G02 — MSAA must publish a current depth resolve. The scene and
#   multisample depths share a 24-bit format, llvmpipe resolves them without a
#   format-mismatch blit, and a forced failure falls back to a known far clear.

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


def capture(root, name, extra=None):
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
            fps=60, frames=30, shot_frame=20, screenshot_dir=directory,
            timeout=180)
    require(result.returncode == 0,
            f"{name}: process failed ({result.returncode})\n"
            f"{result.stdout[-3000:]}")
    log = audit.strip_ansi(result.stdout or "")
    require("Renderer: llvmpipe" in log,
            f"{name}: llvmpipe renderer was not selected")
    dumps = sorted(directory.glob("msaa_resolved_depth_*.gxrt"))
    require(bool(dumps), f"{name}: post-resolve depth dump missing")
    return log, read_depth(dumps[-1])


def check_resolved(root):
    log, depth = capture(root, "resolved")
    match = re.search(
        r"MSAA_DEPTH: resolved=(\d) fallback=(\S+) "
        r"scene=(\d+)/(\d+) msaa=(\d+)/(\d+)", log)
    require(match is not None, "depth resolve trace missing")
    resolved, fallback = int(match.group(1)), match.group(2)
    scene_id, scene_format, msaa_id, msaa_format = map(
        int, match.groups()[2:])
    require(scene_id > 0 and msaa_id > 0 and scene_id != msaa_id,
            "scene/MSAA depth handles were not distinct")
    require(scene_format > 0 and scene_format == msaa_format,
            f"depth formats differ: scene={scene_format} msaa={msaa_format}")
    require(resolved == 1 and fallback == "none",
            f"depth resolve did not succeed: resolved={resolved} "
            f"fallback={fallback}")
    require("color=1" in log,
            "color resolve did not report success")
    require("in glBlitFramebuffer" not in log,
            "depth resolve emitted a glBlitFramebuffer GL error")
    require(depth.min() < 0.99 and depth.max() >= 0.999,
            f"resolved depth wedge missing: min={depth.min():.6f} "
            f"max={depth.max():.6f}")
    require(len(np.unique(depth)) > 10,
            "resolved depth is uniform (retained or cleared)")
    print(f"  resolved: formats={scene_format}/{msaa_format} "
          f"min={depth.min():.6f} max={depth.max():.6f} "
          f"unique={len(np.unique(depth))}")


def check_fallback(root):
    log, depth = capture(root, "forced_fail",
                         {"GX_T_MSAA_DEPTH_FAIL": "1"})
    require("MSAA_DEPTH: resolved=0 fallback=clear_far" in log,
            "forced depth-resolve failure did not report the clear fallback")
    require(np.all(depth == 1.0),
            f"fallback depth is not a known far clear: "
            f"min={depth.min():.6f} max={depth.max():.6f}")
    print("  forced failure: known far clear, no retained depth")


def check_color_failure(root):
    log, depth = capture(root, "forced_color_fail",
                         {"GX_T_MSAA_COLOR_FAIL": "1"})
    require("MSAA_COLOR: color resolve failed" in log,
            "forced color failure was not reported")
    require("MSAA_DEPTH: resolved=0 fallback=clear_far" in log
            and "color=0" in log,
            "color failure did not fall back to a known depth clear")
    require(np.all(depth == 1.0),
            f"color-failure depth is not a known far clear: "
            f"min={depth.min():.6f} max={depth.max():.6f}")
    print("  forced color failure: known far clear, scene color untouched")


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
    except (OSError, ValueError, RuntimeError) as error:
        print(f"MSAA_DEPTH_RESOLVE: FAIL: {error}", file=sys.stderr)
        return 1
    print("MSAA_DEPTH_RESOLVE: PASS — llvmpipe 4x depth resolve, "
          "matching formats, known far fallback and color-failure arm")
    return 0


if __name__ == "__main__":
    sys.exit(main())
