#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I176 C04 — hybrid SDF passes must share the host render camera and
#   raster source extent/jitter; the old gameplay camera plus target-res
#   mapping is a control, and standalone/cubemap draws keep their camera.
"""Check hybrid SDF camera and source-extent ownership."""

import argparse
import re
import struct
from pathlib import Path
import sys
import tempfile

import numpy as np

import audit_common as audit


OUT = audit.SCRATCH / "hybrid_camera_check"
WIDTH = 640
HEIGHT = 480
FRAME = 20
LOW_SCALE = "0.35"
LOW_WIDTH = int(WIDTH * float(LOW_SCALE) + 0.5)
LOW_HEIGHT = int(HEIGHT * float(LOW_SCALE) + 0.5)
GAMEPLAY = (0.0, 0.0, 8.0)
TRACE_RE = re.compile(
    r"RAYMARCH_HYBRID: frame=(\d+) time=([-0-9.]+) "
    r"mode=(\d+) legacy=(\d+) "
    r"cam=\(([-0-9.]+),([-0-9.]+),([-0-9.]+)\) "
    r"render=\(([-0-9.]+),([-0-9.]+),([-0-9.]+)\) "
    r"gameplay=\(([-0-9.]+),([-0-9.]+),([-0-9.]+)\) "
    r"jitter=\(([-0-9.]+),([-0-9.]+)\) "
    r"source=\(([-0-9.]+),([-0-9.]+)\) "
    r"target=\(([-0-9.]+),([-0-9.]+)\)")


def parse_rows(log):
    rows = []
    for match in TRACE_RE.finditer(log):
        value = match.groups()
        row = {
            "frame": int(value[0]),
            "mode": int(value[2]),
            "legacy": int(value[3]),
            "cam": tuple(float(v) for v in value[4:7]),
            "render": tuple(float(v) for v in value[7:10]),
            "gameplay": tuple(float(v) for v in value[10:13]),
            "jitter": tuple(float(v) for v in value[13:15]),
            "source": tuple(float(v) for v in value[15:17]),
            "target": tuple(float(v) for v in value[17:19]),
        }
        rows.append(row)
    return rows


def read_depth(directory, tag):
    paths = sorted(directory.glob("hybrid_depth_*.gxrt"))
    if not paths:
        raise RuntimeError(f"{tag}: missing hybrid depth dump")
    data = paths[-1].read_bytes()
    magic, width, height, channels = struct.unpack_from("<8sIII", data)
    if (magic != b"GXRTF32\0" or channels != 1
            or len(data) != 20 + width * height * 4):
        raise RuntimeError(f"{tag}: invalid depth dump {paths[-1]}")
    return np.frombuffer(data, dtype="<f4", offset=20).reshape(
        height, width)[::-1]


def oracle(origin):
    """Sphere depth over the raster cube for the fixture camera at origin."""
    origin = np.asarray(origin, dtype=float)
    forward = np.array([0.0, 0.0, -1.0])
    right = np.array([1.0, 0.0, 0.0])
    up = np.array([0.0, 1.0, 0.0])
    y, x = np.mgrid[:HEIGHT, :WIDTH]
    rays = ((x + 0.5 - WIDTH / 2)[..., None] * right
            + (HEIGHT / 2 - y - 0.5)[..., None] * up
            + HEIGHT / (2 * np.tan(np.radians(25))) * forward)
    rays /= np.linalg.norm(rays, axis=2)[..., None]
    center = np.array([0.7, 0.0, 2.5])
    offset = origin - center
    b = (rays * offset).sum(axis=2)
    discriminant = b * b - np.dot(offset, offset) + 1.3 ** 2
    sphere = -b - np.sqrt(np.maximum(discriminant, 0))
    sphere = np.where((discriminant > 0) & (sphere > 0), sphere, np.inf)
    with np.errstate(divide="ignore", invalid="ignore"):
        a, c = (-1 - origin) / rays, (1 - origin) / rays
    enter = np.minimum(a, c).max(axis=2)
    leave = np.maximum(a, c).min(axis=2)
    cube = np.where(leave >= np.maximum(enter, 0), enter, np.inf)
    visible = sphere < cube
    interior = visible.copy()
    for dy in range(-2, 3):
        for dx in range(-2, 3):
            interior &= np.roll(visible, (dy, dx), (0, 1))
    interior[:3] = interior[-3:] = False
    interior[:, :3] = interior[:, -3:] = False
    view = np.minimum(sphere, cube) * (rays * forward).sum(axis=2)
    expected = np.where(np.isfinite(view), 100 / 99.9 - 10 / (99.9 * view), 1.0)
    return interior, expected


def capture(run, tag, *, legacy=False, shake=True, taa=False, scale="1"):
    directory = run / tag
    directory.mkdir()
    environment = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_RAYMARCH_DEPTH": "2",
        "GX_RAYMARCH_DEPTH_TEST": "front",
        "GX_T_RAYMARCH_HYBRID_TRACE": "1",
        "GX_GFX_RAYMARCH_RENDERSCALE": scale,
        "GX_RAYMARCH_TEMPORAL": str(int(taa)),
        "GX_T_TAA": str(int(taa)),
        "GX_T_VIEW_SHAKE": str(int(shake)),
        "GX_T_VIEW_SHAKE_AMP": "0.2",
        "GX_T_VIEW_SHAKE_ANGLE": "0",
        "GX_T_VIEW_SHAKE_TIME": "0.5",
        "GX_T_VIEW_SHAKE_SEED": "7",
        "GX_T_BLOOM": "0",
        "GX_T_FOG": "0",
        "GX_T_SSAO": "0",
        "GX_RT_DUMP_DIR": str(directory),
        "GX_RT_DUMP_FRAME": str(FRAME),
        "GX_RT_DUMP_COUNT": "1",
    }
    if legacy:
        environment["GX_T_RAYMARCH_HYBRID_LEGACY"] = "1"
    result = audit.run_scene(
        "--showcase-minimal", audit.scene_env(environment, clean=True),
        width=WIDTH, height=HEIGHT, frames=FRAME + 11, shot_frame=None,
        screenshot_dir=None, timeout=180, check=True, clean=True)
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    return read_depth(directory, tag), log


def close(a, b, tolerance=0.001):
    return all(abs(a[index] - b[index]) <= tolerance
               for index in range(len(a)))


def distance(a, b):
    return float(np.linalg.norm(np.subtract(a, b)))


def assert_hybrid_rows(rows, tag, legacy, shake=True):
    if not rows:
        raise RuntimeError(f"{tag}: no hybrid trace rows")
    for row in rows:
        if row["legacy"] != int(legacy):
            raise RuntimeError(f"{tag}: wrong legacy state {row}")
        reference = row["gameplay"] if legacy else row["render"]
        if not close(row["cam"], reference):
            raise RuntimeError(
                f"{tag}: cam={row['cam']} does not match "
                f"{'gameplay' if legacy else 'render'}={reference}")
    host = (float(WIDTH), float(HEIGHT))
    for row in rows:
        expected = (0.0, 0.0) if legacy else host
        if not close(row["source"], expected):
            raise RuntimeError(
                f"{tag}: source={row['source']} expected {expected}")
    if shake and not any(distance(row["render"], row["gameplay"]) > 0.05
                         for row in rows):
        raise RuntimeError(f"{tag}: view shake did not separate render/gameplay")
    return rows


def origin_error(depth, origin):
    interior, expected = oracle(origin)
    error = np.abs(depth - expected)[interior]
    if not error.size:
        raise RuntimeError("SDF interior did not project")
    return float(error.max()), interior


def jitter_set(rows, mode):
    return {row["jitter"] for row in rows if row["mode"] == mode}


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.out.resolve()
    OUT.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=OUT))
    try:
        with audit.settings_clean():
            static, static_log = capture(run, "static", shake=False)
            static_legacy, static_legacy_log = capture(
                run, "static_legacy", legacy=True, shake=False)
            current, current_log = capture(run, "current")
            repeat, repeat_log = capture(run, "current_repeat")
            legacy, legacy_log = capture(run, "legacy", legacy=True)
            jitter, jitter_log = capture(
                run, "jitter", taa=True, scale=LOW_SCALE)
            jitter_legacy, jitter_legacy_log = capture(
                run, "jitter_legacy", legacy=True, taa=True,
                scale=LOW_SCALE)

        rows = assert_hybrid_rows(parse_rows(current_log), "current", False)
        assert_hybrid_rows(parse_rows(repeat_log), "current_repeat", False)
        legacy_rows = assert_hybrid_rows(
            parse_rows(legacy_log), "legacy", True)
        static_rows = assert_hybrid_rows(
            parse_rows(static_log), "static", False, shake=False)
        static_legacy_rows = assert_hybrid_rows(
            parse_rows(static_legacy_log), "static_legacy", True,
            shake=False)
        modes = {row["mode"] for row in rows}
        if not {1, 5} <= modes:
            raise RuntimeError(f"current: hybrid modes missing {modes}")
        if any(row["target"] != (float(WIDTH), float(HEIGHT))
               for row in rows):
            raise RuntimeError("current: full-res target mismatch")
        if any(distance(row["render"], row["gameplay"]) > 0.001
               for row in static_rows):
            raise RuntimeError("static: render/gameplay camera drifted")
        if not all(close(row["cam"], row["render"], 0.0002)
                   for row in static_rows):
            raise RuntimeError("static: hybrid camera is not the render camera")
        for row in static_legacy_rows:
            if not close(row["cam"], row["gameplay"]):
                raise RuntimeError("static legacy: hybrid camera changed")

        if not np.array_equal(static, static_legacy):
            raise RuntimeError("static: camera control changed the depth buffer")
        if not np.array_equal(current, repeat):
            raise RuntimeError("current camera is not deterministic")
        changed = np.abs(current - legacy) > 1e-6
        depth_span = float(np.abs(current - legacy).max())
        if int(changed.sum()) < 1000 or depth_span < 0.005:
            raise RuntimeError(
                f"render-camera depth delta too small: "
                f"pixels={int(changed.sum())} max={depth_span:.6f}")

        shot_rows = [row for row in rows if row["frame"] == FRAME]
        origin_row = shot_rows[-1] if shot_rows else rows[-1]
        render_origin = origin_row["render"]
        gameplay_origin = origin_row["gameplay"]
        render_error, _ = origin_error(current, render_origin)
        render_wrong, _ = origin_error(current, gameplay_origin)
        legacy_error, _ = origin_error(legacy, gameplay_origin)
        legacy_wrong, _ = origin_error(legacy, render_origin)
        if render_error > 2e-6 or legacy_error > 2e-6:
            raise RuntimeError(
                f"SDF depth does not match its camera: "
                f"render={render_error:.3e} legacy={legacy_error:.3e}")
        if render_wrong < 1e-3 or legacy_wrong < 1e-3:
            raise RuntimeError(
                f"wrong-camera control is indistinguishable: "
                f"render={render_wrong:.3e} legacy={legacy_wrong:.3e}")

        jitter_rows = parse_rows(jitter_log)
        jitter_legacy_rows = parse_rows(jitter_legacy_log)
        jitter_modes = {row["mode"] for row in jitter_rows}
        if not {1, 4, 5} <= jitter_modes:
            raise RuntimeError(f"jitter: hybrid modes missing {jitter_modes}")
        assert_hybrid_rows(jitter_rows, "jitter", False)
        assert_hybrid_rows(jitter_legacy_rows, "jitter_legacy", True)
        for row in jitter_rows:
            if row["mode"] == 1:
                if row["target"] != (float(LOW_WIDTH), float(LOW_HEIGHT)):
                    raise RuntimeError(
                        f"jitter: mode 1 target {row['target']} is not low-res")
                if row["source"] == row["target"]:
                    raise RuntimeError(
                        "jitter: mode 1 source extent was not the host raster")
        for mode in (1, 4, 5):
            values = jitter_set(jitter_rows, mode)
            if len(values) < 2 or not any(
                    abs(value[0]) > 0.0 or abs(value[1]) > 0.0
                    for value in values):
                raise RuntimeError(
                    f"jitter: mode {mode} did not receive TAA jitter {values}")
        if jitter_set(jitter_rows, 1) != jitter_set(jitter_rows, 4):
            raise RuntimeError("jitter: mode 1/4 jitter mismatch")
        if jitter_set(jitter_rows, 1) != jitter_set(jitter_rows, 5):
            raise RuntimeError("jitter: mode 1/5 jitter mismatch")
        legacy_mode1 = jitter_set(jitter_legacy_rows, 1)
        if any(abs(value[0]) > 0.0 or abs(value[1]) > 0.0
               for value in legacy_mode1):
            raise RuntimeError(
                f"jitter legacy: mode 1 inherited jitter {legacy_mode1}")
        for mode in (4, 5):
            values = jitter_set(jitter_legacy_rows, mode)
            if len(values) < 2 or not any(
                    abs(value[0]) > 0.0 or abs(value[1]) > 0.0
                    for value in values):
                raise RuntimeError(
                    f"jitter legacy: mode {mode} lost control jitter {values}")

        sample = rows[len(rows) // 2]
        print("HYBRID_CAMERA_CHECK: PASS "
              f"render={render_origin} gameplay={gameplay_origin} "
              f"depth={int(changed.sum())}px/{depth_span:.4f} "
              f"sdf_error={render_error:.2e}/{legacy_error:.2e} "
              f"wrong={render_wrong:.3f}/{legacy_wrong:.3f} "
              f"source={int(sample['source'][0])}x{int(sample['source'][1])} "
              f"low_target={LOW_WIDTH}x{LOW_HEIGHT} "
              f"modes={sorted(jitter_modes)} repeat=exact")
        return 0
    except (OSError, RuntimeError) as error:
        print(f"HYBRID_CAMERA_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
