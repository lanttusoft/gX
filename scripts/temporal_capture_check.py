#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I205 — temporal capture gate. A deterministic camera move must produce
#   a timeline whose sim/wall time, dt, frame indices and camera poses match the
#   PNG sequence; the GIF must decode with the recorded per-frame delays; a
#   repeat must be pixel-exact; missing/non-monotonic/duplicate frames must be
#   rejected.
"""Check temporal capture, GIF timing and negative controls."""

import argparse
import copy
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

from PIL import Image

import audit_common as audit
import temporal_capture as capture


OUT = audit.SCRATCH / "temporal_capture_check"
FRAMES = 6
START = 8
SPIN = 4.0
FPS = 30.0
WIDTH = 640
HEIGHT = 480


def arguments(out, video=False):
    return SimpleNamespace(
        out=out, force=True, frames=FRAMES, start=START, every=1, loop=0,
        scene="--showcase", spin=SPIN, yaw=None, pitch=None, dist=None,
        fps=FPS, width=WIDTH, height=HEIGHT, binary=capture.DEFAULT_BIN,
        timeout=180, no_gif=False, video=video, taa=False, aov=False)


def pixels(path):
    with Image.open(path) as image:
        return image.convert("RGB").tobytes()


def expect_failure(label, manifest, out):
    try:
        capture.validate_capture(out, manifest)
    except capture.CaptureError:
        return 1
    raise RuntimeError(f"negative control accepted: {label}")


def checks(root):
    first = root / "first"
    second = root / "second"
    out1, manifest1, validation1, summary1 = capture.run_capture(
        arguments(first, video=True))
    out2, manifest2, validation2, summary2 = capture.run_capture(
        arguments(second))
    if validation1["frame_count"] != FRAMES:
        raise RuntimeError(
            f"frame count {validation1['frame_count']} != {FRAMES}")
    if manifest1["mode"] != "fixed" or manifest1["source"] != "backbuffer":
        raise RuntimeError(
            f"unexpected mode/source {manifest1['mode']}/{manifest1['source']}")
    expected_frames = [START + index for index in range(FRAMES)]
    if [frame["frame"] for frame in manifest1["frames"]] != expected_frames:
        raise RuntimeError("frame indices do not match the start/every grid")
    if validation1["camera_moved"] <= 0:
        raise RuntimeError("moving camera produced no pose change")
    for frame in manifest1["frames"]:
        if abs(frame["dt"] - 1.0 / FPS) > 1e-9:
            raise RuntimeError(f"frame {frame['index']}: dt {frame['dt']}")
    if summary1["delays_cs"] != [3] * FRAMES:
        raise RuntimeError(f"GIF delays {summary1['delays_cs']}")
    capture.validate_gif(out1, manifest1, summary1)
    video = summary1.get("video", {})
    if "skipped" in video:
        video_label = "skipped"
    else:
        path = out1 / video["path"]
        if not path.is_file():
            raise RuntimeError(f"missing video {path}")
        stream = capture.probe_video(path)
        capture.validate_video(path, manifest1, stream)
        if video.get("frame_count") != FRAMES:
            raise RuntimeError(f"video frames {video.get('frame_count')}")
        video_label = str(video["frame_count"])
    for first_frame, second_frame in zip(
            manifest1["frames"], manifest2["frames"]):
        if first_frame["sim_time"] != second_frame["sim_time"] \
                or first_frame["camera"] != second_frame["camera"]:
            raise RuntimeError("repeat timeline drift")
        if pixels(out1 / first_frame["path"]) != \
                pixels(out2 / second_frame["path"]):
            raise RuntimeError(
                f"repeat pixels drift at frame {first_frame['index']}")
    negatives = 0
    working = copy.deepcopy(manifest1)
    working["frames"][-1]["path"] = "frames/missing.png"
    negatives += expect_failure("missing frame", working, first)
    working = copy.deepcopy(manifest1)
    working["frames"][-1]["sim_time"] = -1.0
    negatives += expect_failure("non-monotonic sim time", working, first)
    working = copy.deepcopy(manifest1)
    working["frames"][1]["index"] = 0
    negatives += expect_failure("duplicate index", working, first)
    working = copy.deepcopy(manifest1)
    working["frames"][0]["width"] = WIDTH + 1
    negatives += expect_failure("wrong extent", working, first)
    print(
        "TEMPORAL_CAPTURE_CHECK: PASS "
        f"frames={validation1['frame_count']} "
        f"moved={validation1['camera_moved']} "
        f"gif={summary1['frame_count']} video={video_label} "
        f"repeat=exact negatives={negatives}")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    try:
        with audit.settings_clean():
            with tempfile.TemporaryDirectory(
                    prefix="temporal_", dir=args.out) as temporary:
                return checks(Path(temporary))
    except (OSError, RuntimeError, ValueError) as error:
        print(f"TEMPORAL_CAPTURE_CHECK: FAIL — {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
