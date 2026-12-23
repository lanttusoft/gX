#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I173 — the planar capture must draw its sky from the mirrored camera.
#   The legacy control uses the main camera and must show ground instead of
#   sky in the same mirror RT, so the gate cannot pass by rendering nothing.
#ai: GX-I176 C11 — the diagnostic presents only a validated current capture,
#   uses the capture's own extent, and falls back to the composite when the
#   capture is stale. Repeat evidence is pixelwise, not an ROI mean.
"""Check that the planar RT sky follows the mirrored camera."""

import argparse
from pathlib import Path
import re
import sys
import tempfile

import numpy as np
from PIL import Image

import audit_common as audit


OUT = audit.SCRATCH / "planar_sky_check"
WIDTH = 960
HEIGHT = 600
FRAME = 30
# Bottom-left sky patch: outside the sun glow and the debug HUD.
ROI = (40, 480, 250, 580)
MIN_EXACT_BLUE = 10.0
MIN_LEGACY_GREEN = 20.0
VIEW_RE = re.compile(
    r"PLANAR_VIEW: plane=(\d+) scene=(\d+) capture=(\d+) generation=(\d+) "
    r"valid=(\d) source=(\d+)x(\d+) dest=(\d+)x(\d+) fbo=(\d+) color=(\d+)")
ROLL_WIDTH = 961
ROLL_HEIGHT = 601
ROLL = 18.0
CUBE = np.array([0.35, 1.0, -0.25])
PLANE_D = 0.075
ORACLE_RE = re.compile(
    r"ORACLEDUMP f=(\d+) mvp=([\d.,\-+eE]+) plane=([\d.\-+eE]+) "
    r"n=\(([\d.\-+eE]+),([\d.\-+eE]+),([\d.\-+eE]+)\) "
    r"cam=\(([\d.\-+eE]+),([\d.\-+eE]+),([\d.\-+eE]+)\) "
    r"tgt=\(([\d.\-+eE]+),([\d.\-+eE]+),([\d.\-+eE]+)\) "
    r"up=\(([\d.\-+eE]+),([\d.\-+eE]+),([\d.\-+eE]+)\) "
    r"fovy=([\d.\-+eE]+) near=([\d.\-+eE]+) far=([\d.\-+eE]+) "
    r"size=(\d+)x(\d+)")
DEPTH_RE = re.compile(
    r"PLANAR_DEPTH_STATS: frame=(\d+) plane=(\d+) tex=(\d+) "
    r"size=(\d+)x(\d+) min=([\d.\-+eE]+) max=([\d.\-+eE]+) "
    r"geometry=(\d+) finite=(\d+) coverage_geometry=(\d+) holes=(\d+)")


def capture(run, tag, legacy=False, fail=False, fail_sky=False, view=True):
    directory = run / tag
    directory.mkdir()
    environment = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_BLOOM": "0",
        "GX_T_TAA": "0",
        "GX_T_FOG": "0",
        "GX_T_SSAO": "0",
        "GX_T_PLANAR_VIEW_TRACE": "1",
    }
    if view:
        # Present the mirror RT instead of the composited scene.
        environment["GX_PLANAR_VIEW"] = "1"
    if legacy:
        environment["GX_T_PLANAR_SKY_LEGACY"] = "1"
    if fail:
        environment["GX_T_PLANAR_CAPTURE_FAIL"] = "0"
    if fail_sky:
        environment["GX_T_PLANAR_SKY_DRAW_REJECT"] = f"0:{FRAME + 1}"
    result = audit.run_scene(
        "--showcase-planar", audit.scene_env(environment, clean=True),
        binary=audit.BIN, width=WIDTH, height=HEIGHT, frames=FRAME + 1,
        shot_frame=FRAME, screenshot_dir=directory, timeout=180, check=True,
        clean=True)
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    if "GL_DEBUG [HIGH]" in log or "[ ERROR" in log:
        raise RuntimeError(f"{tag}: engine/GL error")
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: screenshot missing")
    image = np.asarray(Image.open(shot).convert("RGB"), dtype=np.float64)
    rows = []
    for values in VIEW_RE.findall(log):
        rows.append({
            "plane": int(values[0]),
            "scene": int(values[1]),
            "capture": int(values[2]),
            "generation": int(values[3]),
            "valid": int(values[4]),
            "source": (int(values[5]), int(values[6])),
            "dest": (int(values[7]), int(values[8])),
            "fbo": int(values[9]),
            "color": int(values[10]),
        })
    return image, rows


def sky_mean(image):
    x0, y0, x1, y1 = ROI
    return image[y0:y1, x0:x1].reshape(-1, 3).mean(axis=0)


def pixel_delta(first, second):
    if first.shape != second.shape:
        raise RuntimeError(
            f"capture size mismatch {first.shape} vs {second.shape}")
    delta = np.abs(first - second)
    return float(delta.mean()), float(delta.max()), int(
        (delta.max(axis=2) > 0).sum())


def assert_current(rows, tag, width=WIDTH, height=HEIGHT):
    if not rows:
        raise RuntimeError(f"{tag}: PLANAR_VIEW trace missing")
    current = [row for row in rows if row["scene"] == FRAME]
    if len(current) != 1:
        raise RuntimeError(f"{tag}: frame {FRAME} trace count {len(current)}")
    row = current[0]
    if row["plane"] != 0 or row["valid"] != 1:
        raise RuntimeError(f"{tag}: not a valid plane-0 capture: {row}")
    if row["capture"] != row["scene"]:
        raise RuntimeError(f"{tag}: capture is not current: {row}")
    if row["generation"] == 0:
        raise RuntimeError(f"{tag}: capture generation missing: {row}")
    if row["source"] != (width, height):
        raise RuntimeError(f"{tag}: source extent {row['source']}")
    if row["dest"] != (width, height):
        raise RuntimeError(f"{tag}: dest extent {row['dest']}")
    if row["fbo"] == 0 or row["color"] == 0:
        raise RuntimeError(f"{tag}: capture handles missing: {row}")
    return row


def assert_stale(rows, tag):
    current = [row for row in rows if row["scene"] == FRAME]
    if len(current) != 1:
        raise RuntimeError(f"{tag}: frame {FRAME} trace count {len(current)}")
    row = current[0]
    if row["valid"] != 0:
        raise RuntimeError(f"{tag}: stale capture was presented: {row}")
    if row["capture"] != 0 or row["source"] != (0, 0):
        raise RuntimeError(f"{tag}: stale row still names a capture: {row}")
    return row


def oracle_last(log, tag):
    matches = ORACLE_RE.findall(log)
    if not matches:
        raise RuntimeError(f"{tag}: ORACLEDUMP missing")
    values = matches[-1]
    data = {
        "frame": int(values[0]),
        "mvp": np.array(
            [float(x) for x in values[1].split(",")]).reshape(4, 4),
        "plane": float(values[2]),
        "normal": np.array([float(values[3]), float(values[4]),
                            float(values[5])]),
        "cam": np.array([float(values[6]), float(values[7]),
                         float(values[8])]),
        "tgt": np.array([float(values[9]), float(values[10]),
                         float(values[11])]),
        "up": np.array([float(values[12]), float(values[13]),
                        float(values[14])]),
        "fovy": float(values[15]),
        "near": float(values[16]),
        "far": float(values[17]),
        "width": int(values[18]),
        "height": int(values[19]),
    }
    if data["frame"] != FRAME:
        raise RuntimeError(f"{tag}: oracle frame {data['frame']}")
    if (data["width"], data["height"]) != (ROLL_WIDTH, ROLL_HEIGHT):
        raise RuntimeError(
            f"{tag}: oracle extent {data['width']}x{data['height']}")
    if abs(data["plane"] - PLANE_D) > 1.0e-4:
        raise RuntimeError(f"{tag}: plane distance {data['plane']}")
    if not np.allclose(data["normal"], [0.0, 1.0, 0.0], atol=1.0e-3):
        raise RuntimeError(f"{tag}: plane normal {data['normal']}")
    return data


def depth_last(log, tag):
    matches = DEPTH_RE.findall(log)
    if not matches:
        raise RuntimeError(f"{tag}: planar depth stats missing")
    values = matches[-1]
    data = {
        "frame": int(values[0]),
        "plane": int(values[1]),
        "texture": int(values[2]),
        "width": int(values[3]),
        "height": int(values[4]),
        "minimum": float(values[5]),
        "maximum": float(values[6]),
        "geometry": int(values[7]),
        "finite": int(values[8]),
        "coverage_geometry": int(values[9]),
        "holes": int(values[10]),
    }
    if data["frame"] != FRAME or data["plane"] != 0:
        raise RuntimeError(f"{tag}: stale/foreign depth stats {data}")
    if (data["width"], data["height"]) != (ROLL_WIDTH, ROLL_HEIGHT):
        raise RuntimeError(f"{tag}: depth extent {data['width']}x{data['height']}")
    if data["texture"] == 0 or data["finite"] != ROLL_WIDTH * ROLL_HEIGHT:
        raise RuntimeError(f"{tag}: depth is not a finite plane tuple")
    if not (0.0 <= data["minimum"] <= data["maximum"] <= 1.0):
        raise RuntimeError(f"{tag}: depth range invalid")
    if data["geometry"] <= 0 or data["holes"] > data["coverage_geometry"]:
        raise RuntimeError(f"{tag}: depth geometry/holes invalid")
    return data


def lookat(eye, target, up):
    vz = eye - target
    vz = vz / np.linalg.norm(vz)
    vx = np.cross(up, vz)
    vx = vx / np.linalg.norm(vx)
    vy = np.cross(vz, vx)
    return np.array([
        [vx[0], vy[0], vz[0], 0.0],
        [vx[1], vy[1], vz[1], 0.0],
        [vx[2], vy[2], vz[2], 0.0],
        [-vx @ eye, -vy @ eye, -vz @ eye, 1.0]])


def perspective(fovy, aspect, near, far):
    top = near * np.tan(np.deg2rad(fovy) * 0.5)
    right = top * aspect
    rl, tb, fn = 2.0 * right, 2.0 * top, far - near
    return np.array([
        [2.0 * near / rl, 0.0, 0.0, 0.0],
        [0.0, 2.0 * near / tb, 0.0, 0.0],
        [0.0, 0.0, -(far + near) / fn, -1.0],
        [0.0, 0.0, -2.0 * far * near / fn, 0.0]])


def project(matrix, point, width, height):
    clip = np.append(point, 1.0) @ matrix
    ndc = clip[:3] / clip[3]
    return np.array([(ndc[0] * 0.5 + 0.5) * width,
                     (1.0 - (ndc[1] * 0.5 + 0.5)) * height])


def magenta_mask(image):
    red, green, blue = image[:, :, 0], image[:, :, 1], image[:, :, 2]
    return (red > 150.0) & (green < 110.0) & (blue > 150.0)


def blob(mask, offset=0):
    ys, xs = np.where(mask)
    if len(xs) == 0:
        return None
    return {
        "centroid": np.array([xs.mean(), ys.mean() + offset]),
        "bbox": (int(xs.min()), int(xs.max()), int(ys.min() + offset),
                 int(ys.max() + offset)),
        "count": int(len(xs)),
    }


def magenta_blobs(image):
    mask = magenta_mask(image)
    rows = np.where(mask.any(axis=1))[0]
    if len(rows) < 2:
        return None
    gaps = np.diff(rows)
    cut = rows[int(np.argmax(gaps))] if gaps.max() > 1 else rows[len(rows) // 2]
    direct = blob(mask[:cut + 1, :])
    ghost = blob(mask[cut + 1:, :], cut + 1)
    if not direct or not ghost:
        return None
    if direct["count"] < 100 or ghost["count"] < 100:
        return None
    return direct, ghost


def rolled_capture(run, tag, view):
    directory = run / tag
    directory.mkdir()
    environment = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_BLOOM": "0",
        "GX_T_TAA": "0",
        "GX_T_FOG": "0",
        "GX_T_SSAO": "0",
        "GX_T_PLANAR_VIEW_TRACE": "1",
        "GX_T_PLANAR_DEPTH_STATS": "1",
        "GX_DIAG_CUBE": "1",
        "GX_CUBE_ROT": "0",
        "GX_CAM_YAW": "30",
        "GX_CAM_PITCH": "25",
        "GX_CAM_DIST": "6",
        "GX_CAM_ROLL": f"{ROLL:.1f}",
        "GX_CAM_FOV": "45",
    }
    if view:
        environment["GX_PLANAR_VIEW"] = "1"
    result = audit.run_scene(
        "--showcase-planar", audit.scene_env(environment, clean=True),
        binary=audit.BIN, width=ROLL_WIDTH, height=ROLL_HEIGHT,
        frames=FRAME + 1, shot_frame=FRAME, screenshot_dir=directory,
        timeout=180, check=True, clean=True)
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    if "GL_DEBUG [HIGH]" in log or "[ ERROR" in log:
        raise RuntimeError(f"{tag}: engine/GL error")
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: screenshot missing")
    image = np.asarray(Image.open(shot).convert("RGB"), dtype=np.float64)
    rows = []
    for values in VIEW_RE.findall(log):
        rows.append({
            "plane": int(values[0]),
            "scene": int(values[1]),
            "capture": int(values[2]),
            "generation": int(values[3]),
            "valid": int(values[4]),
            "source": (int(values[5]), int(values[6])),
            "dest": (int(values[7]), int(values[8])),
            "fbo": int(values[9]),
            "color": int(values[10]),
        })
    oracle = oracle_last(log, tag)
    depth = depth_last(log, tag)
    if view:
        assert_current(rows, tag, ROLL_WIDTH, ROLL_HEIGHT)
    elif rows:
        raise RuntimeError(f"{tag}: diagnostic trace was emitted")
    return image, oracle, depth


def rolled_check(run):
    view, oracle, depth = rolled_capture(run, "rolled_view", True)
    repeat, _, _ = rolled_capture(run, "rolled_repeat", True)
    scene, sceneOracle, _ = rolled_capture(run, "rolled_scene", False)
    repeatMean, repeatMax, repeatPixels = pixel_delta(view, repeat)
    if repeatMax != 0 or repeatPixels != 0:
        raise RuntimeError(
            "rolled mirror repeat is not pixelwise exact: "
            f"mean={repeatMean} max={repeatMax} pixels={repeatPixels}")

    predicted = project(oracle["mvp"], CUBE, ROLL_WIDTH, ROLL_HEIGHT)
    mask = magenta_mask(view)
    ys, xs = np.where(mask)
    if len(xs) < 100:
        raise RuntimeError("rolled mirror magenta landmark missing")
    centroid = np.array([xs.mean(), ys.mean()])
    markerError = float(np.hypot(*(predicted - centroid)))
    if markerError > 5.0:
        raise RuntimeError(
            f"rolled mirror landmark off by {markerError:.2f}px: "
            f"pred={predicted.round(2)} measured={centroid.round(2)}")
    if abs(centroid[0] - ROLL_WIDTH * 0.5) < 20.0:
        raise RuntimeError(f"rolled landmark is not off-centre: {centroid}")

    aspect = ROLL_WIDTH / ROLL_HEIGHT
    mainVp = lookat(sceneOracle["cam"], sceneOracle["tgt"],
                    sceneOracle["up"]) @ perspective(
                        sceneOracle["fovy"], aspect, sceneOracle["near"],
                        sceneOracle["far"])
    corners = np.array([
        [CUBE[0] + dx, CUBE[1] + dy, CUBE[2] + dz]
        for dx in (-0.5, 0.5) for dy in (-0.5, 0.5) for dz in (-0.5, 0.5)])
    directHull = np.array([
        project(mainVp, point, ROLL_WIDTH, ROLL_HEIGHT) for point in corners])
    ghostCorners = np.array([
        [CUBE[0] + dx, 2.0 * PLANE_D - (CUBE[1] + dy), CUBE[2] + dz]
        for dx in (-0.5, 0.5) for dy in (-0.5, 0.5) for dz in (-0.5, 0.5)])
    ghostHull = np.array([
        project(mainVp, point, ROLL_WIDTH, ROLL_HEIGHT)
        for point in ghostCorners])
    blobs = magenta_blobs(scene)
    if not blobs:
        raise RuntimeError("rolled scene magenta direct/ghost blobs missing")
    direct, ghost = blobs
    directLeft = abs(directHull[:, 0].min() - direct["bbox"][0])
    ghostLeft = abs(ghostHull[:, 0].min() - ghost["bbox"][0])
    ghostTop = abs(ghostHull[:, 1].min() - ghost["bbox"][2])
    if directLeft > 2.0 or ghostLeft > 2.0 or ghostTop > 3.0:
        raise RuntimeError(
            "rolled scene oracle mismatch: "
            f"direct_left={directLeft:.2f} ghost_left={ghostLeft:.2f} "
            f"ghost_top={ghostTop:.2f}")

    cornersMean = {
        "tl": view[20:120, 20:200].mean(axis=(0, 1)),
        "tr": view[20:120, ROLL_WIDTH - 201:ROLL_WIDTH - 21].mean(axis=(0, 1)),
        "bl": view[ROLL_HEIGHT - 121:ROLL_HEIGHT - 21, 20:200].mean(axis=(0, 1)),
        "br": view[ROLL_HEIGHT - 121:ROLL_HEIGHT - 21,
                   ROLL_WIDTH - 201:ROLL_WIDTH - 21].mean(axis=(0, 1)),
    }
    leftRight = float(np.abs(cornersMean["tl"] - cornersMean["tr"]).max())
    bottomLeftRight = float(
        np.abs(cornersMean["bl"] - cornersMean["br"]).max())
    blue = max(float(value[2] - value[0])
               for value in cornersMean.values())
    if leftRight < 10.0 or bottomLeftRight < 10.0 or blue < 20.0:
        raise RuntimeError(
            "rolled sky is not asymmetric/sky-coloured: "
            f"lr={leftRight:.1f}/{bottomLeftRight:.1f} blue={blue:.1f}")
    return {
        "marker": markerError,
        "direct": directLeft,
        "ghost": ghostLeft,
        "ghost_top": ghostTop,
        "sky": leftRight,
        "sky_bottom": bottomLeftRight,
        "blue": blue,
        "depth": depth,
    }


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.out.resolve()
    OUT.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=OUT))
    try:
        exact, exactRows = capture(run, "exact")
        repeat, repeatRows = capture(run, "exact_repeat")
        legacy, legacyRows = capture(run, "legacy", legacy=True)
        staleView, staleRows = capture(run, "stale_view", fail=True)
        staleBase, staleLogRows = capture(
            run, "stale_normal", fail=True, view=False)
        skyRejectView, skyRejectRows = capture(
            run, "sky_reject_view", fail_sky=True)
        if staleLogRows:
            raise RuntimeError("stale_normal: diagnostic trace was emitted")
        exactRow = assert_current(exactRows, "exact")
        assert_current(repeatRows, "exact_repeat")
        assert_current(legacyRows, "legacy")
        assert_stale(staleRows, "stale_view")

        repeatMean, repeatMax, repeatPixels = pixel_delta(exact, repeat)
        if repeatMax != 0 or repeatPixels != 0:
            raise RuntimeError(
                "mirror repeat is not pixelwise exact: "
                f"mean={repeatMean} max={repeatMax} pixels={repeatPixels}")
        staleMean, staleMax, stalePixels = pixel_delta(staleView, staleBase)
        if staleMax != 0 or stalePixels != 0:
            raise RuntimeError(
                "stale diagnostic did not fall back to the composite: "
                f"mean={staleMean} max={staleMax} pixels={stalePixels}")
        #ai: GX-I285 — rejected requested planar sky invalidates the capture
        #    and falls back to the composite, like the disabled-sky control.
        assert_stale(skyRejectRows, "sky_reject_view")
        skyRejectMean, skyRejectMax, skyRejectPixels = pixel_delta(
            skyRejectView, staleBase)
        if skyRejectMax != 0 or skyRejectPixels != 0:
            raise RuntimeError(
                "sky-reject diagnostic did not fall back to the composite: "
                f"mean={skyRejectMean} max={skyRejectMax} "
                f"pixels={skyRejectPixels}")
        viewMean, viewMax, viewPixels = pixel_delta(exact, staleBase)
        if viewMax < 16 or viewPixels < WIDTH * HEIGHT // 100:
            raise RuntimeError(
                "mirror view is not distinguishable from the composite: "
                f"mean={viewMean} max={viewMax} pixels={viewPixels}")

        exactMean = sky_mean(exact)
        legacyMean = sky_mean(legacy)
        exactBlue = float(exactMean[2] - exactMean[1])
        legacyGreen = float(legacyMean[1] - legacyMean[2])
        if exactBlue < MIN_EXACT_BLUE or exactMean[2] <= exactMean[0]:
            raise RuntimeError(
                "mirrored sky is not sky-coloured: "
                f"mean={exactMean.round(1)} blue-green={exactBlue:.1f}")
        if legacyGreen < MIN_LEGACY_GREEN or legacyMean[1] <= legacyMean[0]:
            raise RuntimeError(
                "legacy main-camera control did not show ground: "
                f"mean={legacyMean.round(1)} green-blue={legacyGreen:.1f}")
        rolled = rolled_check(run)
        print("PLANAR_SKY_CHECK: PASS "
              f"exact_b-g={exactBlue:.1f} "
              f"legacy_g-b={legacyGreen:.1f} "
              f"repeat=pixelwise stale=fallback sky_reject=fallback "
              f"source={exactRow['source'][0]}x{exactRow['source'][1]} "
              f"roll={ROLL:.0f} marker={rolled['marker']:.2f}px "
              f"ghost={rolled['ghost']:.2f}px "
              f"depth={rolled['depth']['width']}x"
              f"{rolled['depth']['height']} "
              f"sky={rolled['sky']:.1f}/{rolled['sky_bottom']:.1f}")
        return 0
    except (OSError, RuntimeError) as error:
        print(f"PLANAR_SKY_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
