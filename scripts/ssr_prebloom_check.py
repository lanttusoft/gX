#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I112 C2b HDR SSR resolve gate. HDR resolves before display independently
#   of bloom; the legacy post-display composite remains selectable. SSR-off
#   frames must stay identical across the mode switch. This is a behavior/no-
#   regression gate, not a visual-quality claim.

import sys

import numpy as np

import audit_common as audit


OUT = audit.SCRATCH / "ssr_prebloom_check"
SCENE = "--showcase-y2k"
BASE = {
    #ai: pre-bloom is an SSR-path contract; enable SSR explicitly instead of
    #    relying on the authored showcase default.
    "GX_T_SSR": "1",
    "GX_T_TAA": "0",
    "GX_T_HUD": "0",
    "GX_CONSOLE_SSAA": "0",
    "GX_CONSOLE_PRISM": "0",
    "GX_CONSOLE_GRAIN": "0",
    "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
}


def capture(tag, extra):
    directory = OUT / tag
    directory.mkdir(parents=True, exist_ok=True)
    for old in directory.glob("*.png"):
        old.unlink()
    result = audit.run_scene(SCENE, {**BASE, **extra}, width=1024, height=768,
        frames=200, shot_frame=180, screenshot_dir=directory, timeout=180,
        check=False)
    log = audit.strip_ansi(result.stdout or "")
    shot = audit.newest_shot(directory)
    if result.returncode != 0 or shot is None:
        raise RuntimeError(f"{tag}: exit {result.returncode}, shot={shot}")
    if "[ ERROR ]" in log or "GL_DEBUG [HIGH]" in log:
        raise RuntimeError(f"{tag}: engine/GL error in log")
    return audit.load_rgb(shot)


def main():
    if not audit.BIN.is_file():
        print("SSR_HDR: missing binary", file=sys.stderr)
        return 1
    try:
        legacy = capture("legacy", {"GX_SSR_HDR": "0"})
        hdr = capture("hdr", {"GX_SSR_HDR": "1"})
        for name, image in (("legacy", legacy), ("hdr", hdr)):
            if image.mean() < 5.0 or image.std() < 8.0:
                raise RuntimeError(f"{name}: blank/flat frame")
        delta = np.abs(hdr - legacy)
        if delta.mean() <= 0.5:
            raise RuntimeError(
                f"HDR SSR did not change the frame ({delta.mean():.3f})")

        hdr_nobloom = capture("hdr_nobloom", {
            "GX_SSR_HDR": "1", "GX_T_BLOOM": "0"})
        nossr_nobloom = capture("nossr_nobloom", {
            "GX_T_SSR": "0", "GX_SSR_HDR": "1", "GX_T_BLOOM": "0"})
        for name, image in (("hdr_nobloom", hdr_nobloom),
                            ("nossr_nobloom", nossr_nobloom)):
            if image.mean() < 5.0 or image.std() < 8.0:
                raise RuntimeError(f"{name}: blank/flat frame")
        nobloom_delta = np.abs(hdr_nobloom - nossr_nobloom)
        if nobloom_delta.mean() <= 0.5:
            raise RuntimeError(
                "HDR SSR did not resolve without bloom "
                f"({nobloom_delta.mean():.3f})")

        off_legacy = capture("nossr_legacy", {"GX_T_SSR": "0",
            "GX_SSR_HDR": "0"})
        off_hdr = capture("nossr_hdr", {"GX_T_SSR": "0",
            "GX_SSR_HDR": "1"})
        off_delta = np.abs(off_hdr - off_legacy)
        if off_delta.max() > 1:
            raise RuntimeError(
                "SSR-off frame changed with GX_SSR_HDR "
                f"(max {off_delta.max():.0f})")
    except (OSError, RuntimeError, ValueError) as error:
        print(f"SSR_HDR: FAIL — {error}", file=sys.stderr)
        return 1
    print(f"SSR_HDR: PASS hdr/legacy valid, delta {delta.mean():.3f}; "
        f"bloom-off delta {nobloom_delta.mean():.3f}; SSR-off frames identical")
    return 0


if __name__ == "__main__":
    sys.exit(main())
