#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I198 — every rejected motion-blur/DOF stage must leave the pre-effect
#   frame untouched and recover to the clean effect-on frame.

import hashlib
import os
import re
import struct
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

import audit_common as audit


SOFTWARE = {
    "GALLIUM_DRIVER": "llvmpipe",
    "LIBGL_ALWAYS_SOFTWARE": "1",
    "__GLX_VENDOR_LIBRARY_NAME": "mesa",
}
DUMP_RE = re.compile(r"RT_DUMP: postfx frame=(\d+) (\d+)x(\d+) channels=4")
FIRST_FRAME = 19
TARGET_FRAME = 20
BASE = {
    "GX_FIXED_DT": "0.0166666667",
    "GX_FRAMES": str(TARGET_FRAME + 4),
    "GX_T_MSAA": "0",
    "GX_T_BLOOM": "1",
    "GX_T_SSR": "0",
    "GX_T_SSAO": "0",
    "GX_T_FOG": "1",
    "GX_FOG_DENSITY": "0",
    "GX_T_TAA": "0",
    "GX_T_FXAA": "0",
    "GX_T_HUD": "0",
    "GX_T_DITHER_MODE": "0",
    "GX_T_SHADOWS": "1",
    "GX_T_POSTFX_DUMP": "1",
    "GX_T_BLOOM_LOCS_TRACE": "1",
    "GX_RT_DUMP_FRAME": str(FIRST_FRAME),
    "GX_RT_DUMP_COUNT": "3",
}
TOLERANCE = 1e-6
EFFECT_FLOOR = 1e-5
WIDTH = 640
HEIGHT = 480
EXPECTED_FRAMES = (FIRST_FRAME, TARGET_FRAME, TARGET_FRAME + 1)
RENDERER_RE = re.compile(r"Renderer: (\S+)")


def require(value, message):
    if not value:
        raise RuntimeError(message)


def probe_env(extra=None):
    environment = {**SOFTWARE, **BASE}
    for key, value in (extra or {}).items():
        if value is not None:
            environment[str(key)] = str(value)
    return environment


#ai: GX-I287 — captures carry the exact probe request, renderer, frame set
#   and content digest so a consumer can validate identical-control reuse.
@dataclass
class CaptureRecord:
    name: str
    root: Path
    directory: Path
    request_env: dict
    request_id: str
    renderer: str
    width: int
    height: int
    frames: dict
    frame_digest: str
    dump_records: tuple
    log: str

    def validate(self, *, root=None, expected_env=None, width=None,
                 height=None, expected_frames=None):
        expected = tuple(EXPECTED_FRAMES if expected_frames is None
                         else expected_frames)
        target_width = self.width if width is None else int(width)
        target_height = self.height if height is None else int(height)
        require(self.width == target_width and self.height == target_height,
                f"{self.name}: capture extent {self.width}x{self.height} != "
                f"{target_width}x{target_height}")
        require(self.renderer == "llvmpipe",
                f"{self.name}: renderer {self.renderer!r} is not llvmpipe")
        require(bool(self.request_id),
                f"{self.name}: capture request identity missing")
        if root is not None:
            require(Path(self.root) == Path(root),
                    f"{self.name}: capture is not from the current run root")
            require(Path(self.directory).parent == Path(self.root),
                    f"{self.name}: capture directory is outside the run root")
        if expected_env is not None:
            canonical = {str(key): str(value)
                         for key, value in expected_env.items()
                         if value is not None}
            require(self.request_env == canonical,
                    f"{self.name}: reused control config mismatch")
            expected_id = audit.capture_identity(
                "--showcase", canonical, width=target_width,
                height=target_height, fps=60)
            require(self.request_id == expected_id,
                    f"{self.name}: capture request identity mismatch")
        validate_capture_frames(
            self.name, self.frames, width=target_width,
            height=target_height, expected=expected)
        require(self.frame_digest == capture_digest(self.frames, expected),
                f"{self.name}: capture content digest mismatch")
        require(f"Renderer: {self.renderer}" in self.log,
                f"{self.name}: renderer producer record missing")
        parsed = parse_dump_records(self.name, self.log, target_width,
                                    target_height, expected=expected)
        require(tuple(parsed) == tuple(self.dump_records),
                f"{self.name}: producer dump record mismatch")
        return self


def validate_capture_frames(name, frames, *, width, height,
                            expected=EXPECTED_FRAMES):
    require(isinstance(frames, dict), f"{name}: capture frames missing")
    expected = tuple(expected)
    require(tuple(sorted(frames)) == tuple(sorted(expected)),
            f"{name}: expected present frames {list(expected)}, "
            f"got {sorted(frames)}")
    for frame in expected:
        image = frames[frame]
        require(isinstance(image, np.ndarray),
                f"{name}: frame {frame} is not an image")
        require(image.ndim == 3 and image.shape[2] == 4,
                f"{name}: frame {frame} channels != 4")
        require(image.shape[:2] == (height, width),
                f"{name}: frame {frame} extent {image.shape[1]}x"
                f"{image.shape[0]} != {width}x{height}")
        require(np.isfinite(image).all(),
                f"{name}: frame {frame} contains non-finite values")


def capture_digest(frames, expected=EXPECTED_FRAMES):
    digest = hashlib.sha256()
    for frame in tuple(expected):
        image = np.ascontiguousarray(frames[frame], dtype="<f4")
        digest.update(
            f"frame={frame};shape={image.shape};dtype=<f4\0".encode())
        digest.update(image.tobytes())
    return digest.hexdigest()


def parse_dump_records(name, log, width, height,
                       expected=EXPECTED_FRAMES):
    records = tuple(
        (int(frame), int(record_width), int(record_height))
        for frame, record_width, record_height in DUMP_RE.findall(log or ""))
    expected = tuple(expected)
    require(len(records) == len(expected)
            and sorted(record[0] for record in records)
            == sorted(expected),
            f"{name}: producer dump records expected frames "
            f"{list(expected)}, got {list(records)}")
    for frame, record_width, record_height in records:
        require(record_width == width and record_height == height,
                f"{name}: producer dump frame {frame} extent "
                f"{record_width}x{record_height} != {width}x{height}")
    return records


def fresh_capture_directory(root, name):
    root = Path(root)
    require(root.is_dir(), f"{name}: capture root missing: {root}")
    directory = root / name
    try:
        directory.mkdir(parents=False, exist_ok=False)
    except FileExistsError:
        raise RuntimeError(
            f"{name}: capture directory already exists (stale capture)")
    return directory


def capture_record(root, name, extra, width=WIDTH, height=HEIGHT):
    root = Path(root)
    directory = fresh_capture_directory(root, name)
    environment = probe_env(extra)
    request_id = audit.capture_identity(
        "--showcase", environment, width=width, height=height, fps=60)
    with audit.engine_default_settings():
        child_env = audit.scene_env({
            **environment,
            "GX_RT_DUMP_DIR": str(directory),
        }, clean=True)
        result = audit.run_scene(
            "--showcase", child_env, width=width, height=height,
            fps=60, timeout=180)
    require(result.returncode == 0,
            f"{name}: process failed ({result.returncode})\n"
            f"{result.stdout[-3000:]}")
    log = audit.strip_ansi(result.stdout or "")
    match = RENDERER_RE.search(log)
    require(match is not None,
            f"{name}: renderer producer record missing")
    renderer = match.group(1)
    require(renderer == "llvmpipe",
            f"{name}: llvmpipe renderer was not selected ({renderer})")
    records = parse_dump_records(name, log, width, height)
    frames = {
        int(path.stem.split("_")[-1]): read_present(path)
        for path in sorted(directory.glob("postfx_*.gxrt"))
    }
    validate_capture_frames(name, frames, width=width, height=height)
    record = CaptureRecord(
        name=name, root=root, directory=directory, request_env=environment,
        request_id=request_id, renderer=renderer, width=width, height=height,
        frames=frames, frame_digest=capture_digest(frames),
        dump_records=records, log=log)
    record.validate(width=width, height=height)
    return record


def read_present(path):
    data = path.read_bytes()
    require(len(data) >= 20, f"invalid present dump header: {path}")
    magic, width, height, channels = struct.unpack_from("<8sIII", data, 0)
    require(magic == b"GXRTF32\0" and channels == 4,
            f"invalid present dump header: {path}")
    values = np.frombuffer(data, dtype="<f4", offset=20)
    require(values.size == width * height * 4,
            f"invalid present dump payload: {path}")
    image = values.reshape(height, width, 4)
    require(np.isfinite(image).all(), f"non-finite present dump: {path}")
    return image


def mean_abs_rgb(first, second):
    return float(np.abs(first[..., :3] - second[..., :3]).mean())


def capture(root, name, extra, width=WIDTH, height=HEIGHT):
    record = capture_record(root, name, extra, width=width, height=height)
    return record.log, record.frames


def judge_rejection(label, warm, pre_effect, healthy, healthy_next, rejected,
                    recovered, tolerance=TOLERANCE, effect_floor=EFFECT_FLOOR):
    failures = []
    if rejected.shape != pre_effect.shape:
        failures.append(f"{label}: rejected extent differs")
        return failures
    effect = mean_abs_rgb(healthy, pre_effect)
    if effect <= effect_floor:
        failures.append(
            f"{label}: healthy effect invisible ({effect:.9f} <= "
            f"{effect_floor:g})")
    retained = mean_abs_rgb(rejected, pre_effect)
    if retained > tolerance:
        failures.append(
            f"{label}: rejected frame published ({retained:.9f} > "
            f"{tolerance:g})")
    if (mean_abs_rgb(pre_effect, warm) > tolerance
            and mean_abs_rgb(rejected, warm) <= tolerance):
        failures.append(f"{label}: rejected frame retained the warm frame")
    recovered_delta = mean_abs_rgb(recovered, healthy_next)
    if recovered_delta > tolerance:
        failures.append(
            f"{label}: recovery differs from clean effect-on "
            f"({recovered_delta:.9f} > {tolerance:g})")
    return failures


def check_motionblur(root):
    common = {
        "GX_T_MOTIONBLUR": "1",
        "GX_CAM_SPIN": "3",
        "GX_T_DOF": "0",
    }
    _, off = capture(root, "mb_off", {**common, "GX_T_MOTIONBLUR": "0"})
    _, healthy = capture(root, "mb_on", common)
    arms = (
        ("draw", "GX_T_MOTIONBLUR_DRAW_REJECT_FRAME",
         f"MOTIONBLUR: frame={TARGET_FRAME} draw rejected"),
        ("copy", "GX_T_MOTIONBLUR_COPY_REJECT_FRAME",
         f"MOTIONBLUR: frame={TARGET_FRAME} copy rejected"),
    )
    for label, hook, marker in arms:
        log, frames = capture(root, f"mb_reject_{label}",
                              {**common, hook: str(TARGET_FRAME)})
        require(marker in log,
                f"motion blur {label}: rejection was not reported")
        failures = judge_rejection(
            f"motion blur {label}", off[FIRST_FRAME], off[TARGET_FRAME],
            healthy[TARGET_FRAME], healthy[TARGET_FRAME + 1],
            frames[TARGET_FRAME], frames[TARGET_FRAME + 1])
        require(not failures, "; ".join(failures))
        print(f"  motion blur {label}: pre-effect frame retained, "
              f"frame 21 recovered")


def check_dof(root):
    common = {
        "GX_T_DOF": "1",
        "GX_T_DOFFOCAL": "1.0",
        "GX_T_DOFRANGE": "0.5",
        "GX_T_MOTIONBLUR": "0",
    }
    _, off = capture(root, "dof_off", {**common, "GX_T_DOF": "0"})
    _, healthy = capture(root, "dof_on", common)
    arms = (
        ("coc", "GX_T_DOF_COC_REJECT_FRAME",
         f"DOF: frame={TARGET_FRAME} coc rejected"),
        ("blurh", "GX_T_DOF_BLURH_REJECT_FRAME",
         f"DOF: frame={TARGET_FRAME} blurh rejected"),
        ("blurv", "GX_T_DOF_BLURV_REJECT_FRAME",
         f"DOF: frame={TARGET_FRAME} blurv rejected"),
        ("composite", "GX_T_DOF_COMPOSITE_REJECT_FRAME",
         f"DOF: frame={TARGET_FRAME} composite rejected"),
        ("copy", "GX_T_DOF_COPY_REJECT_FRAME",
         f"DOF: frame={TARGET_FRAME} copy rejected"),
    )
    for label, hook, marker in arms:
        log, frames = capture(root, f"dof_reject_{label}",
                              {**common, hook: str(TARGET_FRAME)})
        require(marker in log, f"DOF {label}: rejection was not reported")
        failures = judge_rejection(
            f"DOF {label}", off[FIRST_FRAME], off[TARGET_FRAME],
            healthy[TARGET_FRAME], healthy[TARGET_FRAME + 1],
            frames[TARGET_FRAME], frames[TARGET_FRAME + 1])
        require(not failures, "; ".join(failures))
        print(f"  DOF {label}: pre-effect frame retained, frame 21 recovered")


def main():
    if not audit.BIN.is_file():
        print(f"POST_REJECT: binary missing: {audit.BIN}", file=sys.stderr)
        return 1
    try:
        os.makedirs("/tmp/opencode", exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="gfx_post_reject_",
                                         dir="/tmp/opencode") as temporary:
            root = Path(temporary)
            check_motionblur(root)
            check_dof(root)
    except (OSError, ValueError, RuntimeError) as error:
        print(f"POST_REJECT: FAIL: {error}", file=sys.stderr)
        return 1
    print("POST_REJECT: PASS — rejected motion-blur draw/copy and DOF "
          "CoC/H/V/composite/copy stages retain the pre-effect frame and "
          "recover to the clean effect-on frame")
    return 0


if __name__ == "__main__":
    sys.exit(main())
