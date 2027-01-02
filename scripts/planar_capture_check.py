#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I168 phase 2 — a regular planar receiver samples only a validated
#   current capture tuple. The diagnostic fail hook invalidates one plane and
#   the gate proves the receiver goes inactive instead of aliasing plane 0.
"""Check validated per-plane planar capture admission."""

import argparse
import copy
import json
import re
import sys
import tempfile
from pathlib import Path

import numpy as np

import audit_common as audit
import planar_owner_check as owner


OUT = audit.SCRATCH / "planar_capture_check"
FRAME = owner.FRAME
BIND_RE = re.compile(
    r"PLANAR_BIND: path=(\S+) plane=(-?\d+) capture=(\d+) pair=(\d+) "
    r"bounce=(\d+) active=(\d+)")
MIN_CHANGED_PIXELS = 1000
FLOOR_MIN_RED = 50
FLOOR_VALID_MAX_DELTA = 30
FLOOR_MIN_DELTA = 40
RESIZE_RE = re.compile(
    r"PLANAR_DEPTH_STATS: frame=(\d+) plane=(\d+) tex=(\d+) "
    r"size=(\d+)x(\d+)")
RESIZE_TRACE = re.compile(
    r"MAIN: resize stress -> (\d+)x(\d+) at frame (\d+) step=(\d+)")


def parse_rows(log):
    rows = []
    for match in BIND_RE.findall(log):
        rows.append({
            "path": match[0],
            "plane": int(match[1]),
            "capture": int(match[2]),
            "pair": int(match[3]),
            "bounce": int(match[4]),
            "active": int(match[5]),
        })
    return rows


def capture(run, tag, fail_plane=None, extra_env=None):
    extra = {"GX_T_PLANAR_CAPTURE_TRACE": "1"}
    if fail_plane is not None:
        extra["GX_T_PLANAR_CAPTURE_FAIL"] = str(fail_plane)
    if extra_env:
        extra.update(extra_env)
    image, log = owner.capture(
        run, tag, owner.fixture(), owner=True, coverage=False,
        extra_env=extra)
    rows = parse_rows(log)
    if not rows:
        raise RuntimeError(f"{tag}: no PLANAR_BIND trace")
    return image, rows


def resize_capture(run):
    directory = run / "resize"
    directory.mkdir()
    preset = run / "resize.json"
    preset.write_text(json.dumps(owner.fixture()))
    environment = audit.scene_env({
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_GL43_CONTEXT": "1",
        "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
        "GX_RESIZE_STRESS": "1024x768,641x479",
        "GX_RESIZE_STRESS_FRAME": "10",
        "GX_RESIZE_STRESS_EVERY": "2",
        "GX_T_PLANAR_OWNER": "1",
        "GX_T_PLANAR_CAPTURE_TRACE": "1",
        "GX_T_PLANAR_DEPTH_STATS": "1",
        "GX_T_BLOOM": "0",
        "GX_T_TAA": "0",
        "GX_T_FOG": "0",
        "GX_T_SSAO": "0",
        "GX_T_SHADOWS": "0",
    }, clean=True)
    result = audit.run_scene(
        "--gfx", environment, binary=audit.BIN, width=1024, height=768,
        frames=44, shot_frame=43, timeout=300, check=True,
        extra_args=("--gfx-editor",), clean=True)
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    if "Preset loaded" not in log:
        raise RuntimeError("resize: preset did not load")
    if "GL_DEBUG [HIGH]" in log or "[ ERROR" in log:
        raise RuntimeError("resize: engine/GL error")
    stats = RESIZE_RE.findall(log)
    if not stats:
        raise RuntimeError("resize: no planar depth stats")
    last = max(int(row[0]) for row in stats)
    planes = {}
    for frame, plane, texture, width, height in stats:
        if int(frame) != last:
            continue
        planes[int(plane)] = (int(texture), int(width), int(height))
    if len(planes) < 5:
        raise RuntimeError(f"resize: only {len(planes)} planar planes")
    extents = {(width, height) for _, width, height in planes.values()}
    if len(extents) != 1:
        raise RuntimeError(f"resize: mixed plane extents {extents}")
    if any(texture == 0 for texture, _, _ in planes.values()):
        raise RuntimeError("resize: plane depth texture missing")
    rows = [row for row in parse_rows(log)
            if row["capture"] == 1 and row["active"] == 1]
    if len({row["plane"] for row in rows}) < 5:
        raise RuntimeError("resize: a receiver went inactive")
    trace = RESIZE_TRACE.findall(log)
    if not trace:
        raise RuntimeError("resize: no resize stress trace")
    width, height = extents.pop()
    return width, height


def active_planes(rows):
    return {row["plane"] for row in rows if row["active"] == 1}


def floor_fixture(ssr):
    data = json.loads(owner.PRESET.read_text())
    floor = copy.deepcopy(data["models"][1])
    floor["params"].update({
        "planarReflection": True,
        "receiveSSR": True,
        "enableReflections": False,
        "usePBR": True,
        "metalness": 1.0,
        "roughness": 0.02,
        "albedo": 1.0,
        "albedoTint": [255, 255, 255, 255],
        "emissiveColor": [0, 0, 0, 255],
        "emissiveFactor": 0.0,
        "reflectionNormal": [0.0, 1.0, 0.0],
        "reflectionPlaneHeight": 0.1,
        "planarReflectionStrength": 1.0,
    })
    wall = copy.deepcopy(data["models"][3])
    wall["params"].update({
        "planarReflection": True,
        "receiveSSR": False,
        "enableReflections": False,
        "usePBR": True,
        "metalness": 1.0,
        "roughness": 0.02,
        "albedoTint": [255, 255, 255, 255],
        "reflectionNormal": [0.0, 0.0, -1.0],
        "reflectionPlaneHeight": -5.0,
        "planarReflectionStrength": 1.0,
    })
    cube = copy.deepcopy(data["models"][6])
    cube["path"] = "resources/model/primitive/cube.glb"
    cube["useTextures"] = False
    cube["params"].update({
        "pos": [0.0, 1.5, 0.0],
        "scale": [1.5, 1.5, 1.5],
        "rotation": [0.0, 0.0, 0.0],
        "usePBR": False,
        "metalness": 0.0,
        "roughness": 1.0,
        "albedo": 1.0,
        "albedoTint": [255, 0, 0, 255],
        "emissiveColor": [255, 0, 0, 255],
        "emissiveFactor": 8.0,
        "receiveSSR": False,
        "enableReflections": False,
        "planarReflection": False,
    })
    data["name"] = "Planar SSR survival lab"
    data["description"] = (
        "Mirror floor reflects a red cube. The back wall keeps a second plane "
        "so the floor's own failed capture must not cost it SSR.")
    data["state"].update({
        "ENABLE_SSR": bool(ssr),
        "ENABLE_PLANAR_REFLECTIONS": True,
        "ENABLE_REFLECTIONS": False,
        "ENABLE_ENV_AMBIENT": False,
        "ENABLE_TAA": False,
        "ENABLE_BLOOM": False,
        "ENABLE_FOG": False,
        "ENABLE_SSAO": False,
        "ENABLE_SHADOWS": False,
        "ENABLE_POINT_SHADOWS": False,
        "msaaLevel": 0,
    })
    camera = {
        "position": [0.0, 3.0, -8.0],
        "target": [0.0, 0.5, 0.0],
        "up": [0.0, 1.0, 0.0],
        "fovy": 45.0,
        "projection": 0,
    }
    data["camera"] = camera
    data["cameras"] = [{"name": "Camera 1", "description": "", "view": camera}]
    data["models"] = [floor, wall, cube]
    data["lights"] = []
    data["textures"] = []
    return data


def floor_red(image):
    height = image.shape[0]
    sub = image[int(height * 0.55):, :, :3]
    red = ((sub[..., 0] > 0.2)
           & (sub[..., 0] > 2.0 * sub[..., 1])
           & (sub[..., 0] > 2.0 * sub[..., 2]))
    return int(red.sum())


def capture_floor(run, tag, ssr, fail):
    extra = {
        "GX_T_SSR": "1" if ssr else "0",
        "GX_T_SSRENV": "0",
        "GX_T_SSR_RES": "1",
    }
    if ssr:
        extra["GX_HDRDUMP_RT"] = "ssr"
    if fail:
        extra["GX_T_PLANAR_CAPTURE_FAIL"] = "0"
    image, log = owner.capture(
        run, tag, floor_fixture(ssr), owner=True, coverage=False,
        extra_env=extra)
    return floor_red(image)


def inspector_capture(run, tag, fail_plane, view="planar0"):
    extra = {
        "GX_RT_VIEW": view,
        "GX_RT_DUMP_DIR": str(run / tag),
        "GX_RT_DUMP_FRAME": str(FRAME),
        "GX_RT_DUMP_COUNT": "1",
    }
    if fail_plane is not None:
        extra["GX_T_PLANAR_CAPTURE_FAIL"] = str(fail_plane)
    owner.capture(run, tag, owner.fixture(), owner=True, coverage=False,
        extra_env=extra)
    return sorted((run / tag).glob(f"{view}_{FRAME:06d}.gxrt"))


def changed(left, right):
    delta = np.abs(left[..., :3] - right[..., :3])
    return int((delta.max(axis=2) > 0.001).sum()), float(delta.max())


#ai: GX-I364 — showcase debug view 8 must draw only a current validated plane 0.
SHOWCASE_VIEW_SIZE = (640, 480)
SHOWCASE_VIEW_CROP_Y = 120


def showcase_view_capture(run, tag, view, fail_plane0=False):
    directory = run / tag
    directory.mkdir()
    environment = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_SSR": "1",
        "GX_T_TAA": "0",
        "GX_T_FXAA": "0",
        "GX_T_SSAO": "0",
        "GX_T_BLOOM": "0",
        "GX_NO_AE": "1",
        "GX_T_HUD": "1",
    }
    if fail_plane0:
        environment["GX_T_PLANAR_CAPTURE_FAIL"] = "0"
    result = audit.run_scene(
        "--showcase-planar", audit.scene_env(environment, clean=True),
        width=SHOWCASE_VIEW_SIZE[0], height=SHOWCASE_VIEW_SIZE[1],
        frames=24, shot_frame=23, screenshot_dir=directory, timeout=120,
        check=True, extra_args=("--debug-view", str(view)))
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: screenshot missing")
    return audit.load_rgb(shot)[SHOWCASE_VIEW_CROP_Y:]


def check_showcase_planar_view(run):
    root = run / "showcase-planar-view"
    root.mkdir()
    valid_view = showcase_view_capture(root, "valid_view8", 8)
    valid_base = showcase_view_capture(root, "valid_view0", 0)
    fail_view = showcase_view_capture(root, "fail_view8", 8,
                                      fail_plane0=True)
    fail_base = showcase_view_capture(root, "fail_view0", 0,
                                      fail_plane0=True)
    valid_delta = np.abs(valid_view - valid_base)
    valid_mean = float(valid_delta.mean())
    valid_changed = float((valid_delta.max(axis=2) > 0).mean())
    if valid_mean < 1.0 or valid_changed < 0.05:
        raise RuntimeError(
            "showcase view 8 did not draw validated plane 0 "
            f"(mean={valid_mean:.3f} changed={valid_changed:.3f})")
    if not np.array_equal(fail_view, fail_base):
        raise RuntimeError(
            "showcase view 8 drew a failed or stale planar capture")
    fail_delta = np.abs(fail_view - valid_view)
    if float(fail_delta.mean()) < 1.0:
        raise RuntimeError(
            "showcase view 8 fail control did not change the image")
    return {"valid_mean": valid_mean, "valid_changed": valid_changed}


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.out
    OUT.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=OUT))

    base, base_rows = capture(run, "base")
    fail1, fail1_rows = capture(run, "fail1", 1)
    fail0, fail0_rows = capture(run, "fail0", 0)

    base_active = active_planes(base_rows)
    if not {0, 1, 2, 3, 4}.issubset(base_active):
        raise RuntimeError(
            f"base capture did not bind all five planes: {sorted(base_active)}")
    fail1_active = active_planes(fail1_rows)
    if 1 in fail1_active:
        raise RuntimeError("plane 1 stayed active after its capture failed")
    if not fail1_rows or not any(
            row["plane"] == 1 and row["capture"] == 0 and row["active"] == 0
            for row in fail1_rows):
        raise RuntimeError("plane 1 failure was not observed in the trace")
    if fail1_active != base_active - {1}:
        raise RuntimeError(
            f"plane 1 failure changed other receivers: {sorted(fail1_active)}")
    #ai: GX-I209 P1-3 — a rejected raw mesh draw must not leave a partial
    #    capture marked current. Reject every plane-1 draw and require the
    #    same fail-closed receiver behavior as a rejected lookup.
    raw_fail1, raw_fail1_log = owner.capture(run, "raw_fail1",
        owner.fixture(), owner=True, coverage=False,
        extra_env={"GX_T_PLANAR_CAPTURE_TRACE": "1",
                   "GX_T_PLANAR_RAW_REJECT": "1"})
    raw_fail1_rows = parse_rows(raw_fail1_log)
    if not raw_fail1_rows:
        raise RuntimeError("raw_fail1: no PLANAR_BIND trace")
    raw_fail1_active = active_planes(raw_fail1_rows)
    if 1 in raw_fail1_active:
        raise RuntimeError(
            "plane 1 stayed active after its raw draw was rejected")
    if not any(row["plane"] == 1 and row["capture"] == 0
               and row["active"] == 0 for row in raw_fail1_rows):
        raise RuntimeError(
            "raw plane 1 rejection was not observed in the trace")
    if raw_fail1_active != base_active - {1}:
        raise RuntimeError(
            f"raw plane 1 rejection changed other receivers: "
            f"{sorted(raw_fail1_active)}")
    if "raw draw rejected" not in raw_fail1_log:
        raise RuntimeError("raw plane 1 rejection trace missing")
    raw_fail1_pixels, raw_fail1_max = changed(base, raw_fail1)
    if raw_fail1_pixels < MIN_CHANGED_PIXELS or raw_fail1_max <= 0.0:
        raise RuntimeError("raw plane 1 rejection did not change the image")
    #ai: GX-I283 — zero-VAO mesh omission must fail the regular planar capture
    #    exactly like a rejected raw draw, not publish a partial image.
    zero_fail1, zero_fail1_log = owner.capture(run, "zero_fail1",
        owner.fixture(), owner=True, coverage=False,
        extra_env={"GX_T_PLANAR_CAPTURE_TRACE": "1",
                   "GX_T_PLANAR_ZERO_VAO": "1"})
    zero_fail1_rows = parse_rows(zero_fail1_log)
    if not zero_fail1_rows:
        raise RuntimeError("zero_fail1: no PLANAR_BIND trace")
    zero_fail1_active = active_planes(zero_fail1_rows)
    if 1 in zero_fail1_active:
        raise RuntimeError(
            "plane 1 stayed active after its zero-VAO mesh was skipped")
    if not any(row["plane"] == 1 and row["capture"] == 0
               and row["active"] == 0 for row in zero_fail1_rows):
        raise RuntimeError(
            "zero-VAO plane 1 rejection was not observed in the trace")
    if zero_fail1_active != base_active - {1}:
        raise RuntimeError(
            f"zero-VAO plane 1 rejection changed other receivers: "
            f"{sorted(zero_fail1_active)}")
    if "not marked fresh" not in zero_fail1_log:
        raise RuntimeError("zero-VAO plane 1 rejection trace missing")
    zero_fail1_pixels, zero_fail1_max = changed(base, zero_fail1)
    if zero_fail1_pixels < MIN_CHANGED_PIXELS or zero_fail1_max <= 0.0:
        raise RuntimeError("zero-VAO plane 1 rejection did not change the image")
    fail0_active = active_planes(fail0_rows)
    if 0 in fail0_active:
        raise RuntimeError("plane 0 stayed active after its capture failed")

    inspector_images = {}
    for view in ("planar", "planar0"):
        valid_inspector = inspector_capture(
            run, f"inspector_valid_{view}", None, view)
        if len(valid_inspector) != 1:
            raise RuntimeError(
                f"planar inspector {view} did not publish a valid plane 0 "
                f"dump ({len(valid_inspector)} files)")
        failed_inspector = inspector_capture(
            run, f"inspector_fail0_{view}", 0, view)
        if failed_inspector:
            raise RuntimeError(
                f"failed planar capture was still inspectable for {view} "
                f"({len(failed_inspector)} files)")
        inspector_images[view] = valid_inspector[0].read_bytes()
    if inspector_images["planar"] != inspector_images["planar0"]:
        raise RuntimeError(
            "generic planar inspector payload differs from numbered planar0")
    if fail0_active != base_active - {0}:
        raise RuntimeError(
            f"plane 0 failure changed other receivers: {sorted(fail0_active)}")

    fail1_pixels, fail1_max = changed(base, fail1)
    fail0_pixels, fail0_max = changed(base, fail0)
    if fail1_pixels < MIN_CHANGED_PIXELS or fail1_max <= 0.0:
        raise RuntimeError("plane 1 failure did not change the image")
    if fail0_pixels < MIN_CHANGED_PIXELS or fail0_max <= 0.0:
        raise RuntimeError("plane 0 failure did not change the image")

    floor_valid_on = capture_floor(run, "floor_valid_on", True, False)
    floor_valid_off = capture_floor(run, "floor_valid_off", False, False)
    floor_fail_on = capture_floor(run, "floor_fail_on", True, True)
    floor_fail_off = capture_floor(run, "floor_fail_off", False, True)
    if floor_valid_on < FLOOR_MIN_RED or floor_valid_off < FLOOR_MIN_RED:
        raise RuntimeError(
            f"valid floor planar reflection missing "
            f"({floor_valid_on}/{floor_valid_off} red)")
    valid_delta = abs(floor_valid_on - floor_valid_off)
    if valid_delta > FLOOR_VALID_MAX_DELTA:
        raise RuntimeError(
            f"valid planar floor leaked SSR ({floor_valid_on} vs "
            f"{floor_valid_off})")
    if floor_fail_on - floor_fail_off < FLOOR_MIN_DELTA:
        raise RuntimeError(
            f"rejected floor SSR delta too small "
            f"({floor_fail_on} - {floor_fail_off})")

    resize_w, resize_h = resize_capture(run)

    same, same_log = owner.capture(
        run, "same_size", owner.fixture(), owner=True, coverage=False,
        extra_env={
            "GX_T_PLANAR_CAPTURE_TRACE": "1",
            "GX_RESIZE_TEST": "1024x768",
            "GX_RESIZE_TEST_FRAME": "20",
        })
    same_depth = owner.depth_stats(same_log, "same_size")
    if len(same_depth) < 5:
        raise RuntimeError("same-size reload lost a plane")
    same_active = active_planes(parse_rows(same_log))
    if not {0, 1, 2, 3, 4}.issubset(same_active):
        raise RuntimeError("same-size reload deactivated a receiver")
    if not np.array_equal(same, base):
        raise RuntimeError("same-size reload changed the beauty frame")

    reloaded, reload_log = owner.capture(
        run, "same_reload", owner.fixture(), owner=True, coverage=False,
        extra_env={
            "GX_T_PLANAR_CAPTURE_TRACE": "1",
            "GX_GFX_PRESET_RELOAD": str(run / "same_reload.json"),
            "GX_GFX_PRESET_RELOAD_FRAME": "20",
        })
    if "GFX_PRESET: reload at frame 20" not in reload_log:
        raise RuntimeError("preset reload hook did not fire")
    owner.depth_stats(reload_log, "same_reload")
    reload_active = active_planes(parse_rows(reload_log))
    if not {0, 1, 2, 3, 4}.issubset(reload_active):
        raise RuntimeError("preset reload deactivated a receiver")
    if not np.array_equal(reloaded, base):
        raise RuntimeError("preset reload changed the beauty frame")
    showcase_view = check_showcase_planar_view(run)

    print("PLANAR_CAPTURE_CHECK: PASS "
          f"base_planes={len(base_active)} "
          f"fail1_planes={len(fail1_active)} fail1_pixels={fail1_pixels} "
          f"raw_fail1_planes={len(raw_fail1_active)} "
          f"raw_fail1_pixels={raw_fail1_pixels} "
          f"zero_fail1_planes={len(zero_fail1_active)} "
          f"zero_fail1_pixels={zero_fail1_pixels} "
          f"fail0_planes={len(fail0_active)} fail0_pixels={fail0_pixels} "
          f"inspector=planar+planar0=1/0 "
          f"floor_red=valid {floor_valid_on}/{floor_valid_off} "
          f"failed {floor_fail_on}/{floor_fail_off} "
          f"resize={resize_w}x{resize_h} same_size=identity "
          "same_reload=identity "
          f"showcase_view8={showcase_view['valid_mean']:.3f}/"
          f"{showcase_view['valid_changed']:.3f}/closed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
