#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I205/GX-I206 — TAA-on/off moving-camera video pair. The gate proves
#   both timelines/videos are valid, the camera poses match, and TAA changes
#   the image; it publishes a blind optician pair and an Astra prompt. It does
#   not record a preference verdict itself.
"""Build and validate a TAA on/off video pair for the optician."""

import argparse
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

import numpy as np
from PIL import Image

import audit_common as audit
import optician
import temporal_capture as capture


OUT = audit.SCRATCH / "taa_video_check"
FRAMES = 8
START = 8
SPIN = 4.0
FPS = 30.0
WIDTH = 640
HEIGHT = 480
MIN_CHANGED = 1000
MIN_MEAN = 0.01
MIN_MAX = 1.0


def arguments(out, taa):
    return SimpleNamespace(
        out=out, force=True, frames=FRAMES, start=START, every=1, loop=0,
        scene="--showcase", spin=SPIN, yaw=None, pitch=None, dist=None,
        fps=FPS, width=WIDTH, height=HEIGHT, binary=capture.DEFAULT_BIN,
        timeout=240, no_gif=False, video=True, taa=taa, aov=False)


def compare_frames(on_out, on_manifest, off_out, off_manifest):
    if on_manifest["frame_count"] != off_manifest["frame_count"]:
        raise RuntimeError("TAA pair frame counts differ")
    on_cameras = [frame["camera"] for frame in on_manifest["frames"]]
    off_cameras = [frame["camera"] for frame in off_manifest["frames"]]
    if on_cameras != off_cameras:
        raise RuntimeError("TAA pair camera poses differ")
    means = []
    changed = []
    maximum = []
    for on_frame, off_frame in zip(
            on_manifest["frames"], off_manifest["frames"]):
        with Image.open(Path(on_out) / on_frame["path"]) as image:
            first = np.asarray(image.convert("RGB"), dtype=np.float32)
        with Image.open(Path(off_out) / off_frame["path"]) as image:
            second = np.asarray(image.convert("RGB"), dtype=np.float32)
        if first.shape != second.shape:
            raise RuntimeError("TAA pair frame extents differ")
        delta = np.abs(first - second)
        means.append(float(delta.mean()))
        changed.append(int((delta.max(axis=2) > 2.0).sum()))
        maximum.append(float(delta.max()))
    return (float(np.mean(means)), int(sum(changed)),
            float(max(maximum)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    try:
        with audit.settings_clean():
            run = Path(tempfile.mkdtemp(prefix="run_", dir=args.out))
            on_out, on_manifest, on_validation, on_summary = \
                capture.run_capture(arguments(run / "taa_on", True))
            off_out, off_manifest, off_validation, off_summary = \
                capture.run_capture(arguments(run / "taa_off", False))
            if not on_summary["request"]["taa"] \
                    or off_summary["request"]["taa"]:
                raise RuntimeError("capture request TAA state mismatch")
            for label, summary in (("on", on_summary), ("off", off_summary)):
                if "skipped" in summary.get("video", {}):
                    raise RuntimeError(
                        f"{label}: ffmpeg video unavailable: "
                        f"{summary['video']['skipped']}")
            mean, changed, maximum = compare_frames(
                on_out, on_manifest, off_out, off_manifest)
            if changed < MIN_CHANGED or mean < MIN_MEAN \
                    or maximum < MIN_MAX:
                raise RuntimeError(
                    "TAA pair did not change the image: "
                    f"mean={mean:.6f} changed={changed} max={maximum:.3f}")
            database = optician.connect(run / "optician.sqlite")
            pair = optician.create_pair(
                database, on_out / "animation.mp4",
                off_out / "animation.mp4", "taa", "on", "off",
                {"scene": "--showcase", "fps": FPS, "spin": SPIN,
                 "frames": FRAMES, "width": WIDTH, "height": HEIGHT},
                "--showcase", "--showcase",
                {"taa": 1, "fps": FPS}, {"taa": 0, "fps": FPS})
            trials = optician.create_trials(
                database, pair, 2, "agent:astra", "agent", 1337)
            prompt = optician.agent_prompt(
                database, pair, trials[0]["trial_id"], run / "astra")
            database.close()
            print(
                "TAA_VIDEO_CHECK: PASS "
                f"frames={on_validation['frame_count']} "
                f"mean={mean:.6f} changed={changed} max={maximum:.3f} "
                f"pair={pair} prompt={prompt} run={run}")
        return 0
    except (OSError, RuntimeError, ValueError,
            optician.OpticianError) as error:
        print(f"TAA_VIDEO_CHECK: FAIL — {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
