#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I176 C01 — mirror/cube geometry must not read the main view's
#   Forward+ light grid, SSAO or contact map. The trace proves the capture
#   helper runs with main=0 and restores main=1; the main SSAO on/off delta
#   proves the restore, and the planar 3D ROI stays unchanged.
"""Check capture screen-space isolation and main-view restoration."""

import argparse
import copy
import json
import re
from pathlib import Path
import sys
import tempfile

import numpy as np
from PIL import Image

import audit_common as audit


OUT = audit.SCRATCH / "capture_screen_space_check"
WIDTH = 960
HEIGHT = 600
FRAME = 30
ROI = (100, 100, 960, 600)  # x0, y0, x1, y1; excludes the HUD
TRACE_RE = re.compile(
    r"CAPTURE_SCREEN_SPACE: main=(\d) ssao=(\d) contact=(\d) cluster=(\d)")
MIN_MAIN_DELTA = 5.0
MAX_PLANAR_DELTA = 0.01
MAX_PLANAR_PIXEL = 1.0
SHADOW_WIDTH = 800
SHADOW_HEIGHT = 600
SHADOW_FRAME = 25
CUBE_CAPTURE = 20
SHADOW_FRAMES = 30
CACHE_FRAMES = 16
CACHE_SKIP_START = 8
CACHE_SKIP_END = 12
CACHE_RE = re.compile(
    r"CUBEMAP_CACHE: frame=(\d+) reused=(\d) eligible=(\d) ok=(\d) "
    r"callbacks=(\d+)")
UNIFORM_RE = re.compile(
    r"SHADOW_UNIFORMS: frame=(\d+) stage=(\S+) program=(\d+) "
    r"stamps_sun=(\d+) stamps_cascades=(\d+) stamps_point=(\d+) "
    r"enable=(-?\d+) cascades=(-?\d+) near=(\S+) far=(\S+) "
    r"split0=(\S+) split1=(\S+) split2=(\S+) pointFar0=(\S+) "
    r"pointRange0=(\S+)")


def capture(run, tag, ssao, planar, legacy=False, trace=False):
    directory = run / tag
    directory.mkdir()
    environment = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_BLOOM": "0",
        "GX_T_TAA": "0",
        "GX_T_FOG": "0",
        "GX_T_SSAO": "1" if ssao else "0",
    }
    if planar:
        environment["GX_PLANAR_VIEW"] = "1"
    if legacy:
        environment["GX_T_CAPTURE_SCREEN_SPACE_LEGACY"] = "1"
    if trace:
        environment["GX_T_CAPTURE_SCREEN_SPACE_TRACE"] = "1"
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
    return image, log


def roi(image):
    x0, y0, x1, y1 = ROI
    return image[y0:y1, x0:x1]


#ai: GX-I215 — reflection/cubemap captures consume current shadow uniforms,
#   and dynamic-cube reuse keys the admitted sun/point shadow tuple.
def shadow_model(cube, position, scale, tint, extra=None):
    entry = copy.deepcopy(cube)
    entry["params"].update({
        "pos": position,
        "scale": scale,
        "rotation": [0.0, 0.0, 0.0],
        "usePBR": True,
        "lightingModel": 4,
        "albedo": 1.0,
        "albedoTint": tint,
        "metalness": 0.0,
        "roughness": 0.9,
        "emissiveFactor": 0.0,
        "emissiveColor": [0, 0, 0, 255],
        "enableReflections": False,
        "planarReflection": False,
        "nonPlanarReflection": False,
        "receiveSSR": False,
        "enableBlending": False,
        "blendOpacity": 1.0,
        "enableRefraction": False,
        "hasAlbedoMap": False,
        "hasMetalnessMap": False,
        "hasNormalMap": False,
        "hasHeightMap": False,
        "hasRoughnessMap": False,
        "hasAoMap": False,
        "hasEmissiveMap": False,
        "hasGlossMap": False,
    })
    if extra:
        entry["params"].update(extra)
    return entry


def shadow_fixture(kind, shadows):
    template = json.loads(
        (audit.ROOT / "resources/tools/gfx_editor.json").read_text())
    cube = next(entry for entry in template["models"]
                if entry.get("path", "").endswith("primitive/cube.glb"))
    floor = shadow_model(
        cube, [0.0, 0.0, 0.0], [10.0, 0.1, 10.0], [255, 255, 255, 255], {
            "metalness": 1.0, "roughness": 0.05,
            "planarReflection": True, "reflectionNormal": [0.0, 1.0, 0.0],
            "reflectionPlaneHeight": 0.05, "planarReflectionStrength": 1.0,
        })
    wall = shadow_model(
        cube, [0.0, 2.0, -3.0], [4.0, 2.0, 0.05], [220, 220, 220, 255])
    caster = shadow_model(
        cube, [1.0, 2.2, -1.8], [0.5, 0.5, 0.5], [255, 0, 255, 255])
    template["models"] = [floor, wall, caster]
    template["sun"].update({
        "dir": [1.0, -1.0, -1.0],
        "brightness": 3.0 if kind == "sun" else 0.0,
        "castShadows": kind == "sun",
        "color": [255, 255, 255, 255],
    })
    if kind == "point":
        light = copy.deepcopy(template["lights"][0])
        light.update({
            "type": 1, "sun": False, "pos": [2.5, 4.0, 2.0],
            "dir": [0.0, -1.0, 0.0], "fov": 70.0,
            "color": [255, 255, 255, 255],
            "diffuseTint": [255, 255, 255, 255],
            "specularTint": [255, 255, 255, 255],
            "brightness": 6.0, "diffuseFactor": 1.0, "specularFactor": 0.0,
            "attenConst": 1.0, "attenLinear": 0.05, "attenQuad": 0.01,
            "castShadows": True, "shadowSize": 512, "shadowFov": 90.0,
            "shadowFar": 30.0, "shadowRange": 0.0, "cookieEnabled": False,
        })
        template["lights"] = [light]
    else:
        template["lights"] = []
    template["camera"] = {
        "position": [0.0, 3.5, 7.0], "target": [0.0, 1.5, -1.0],
        "up": [0.0, 1.0, 0.0], "fovy": 45.0, "projection": 0,
    }
    template["state"].update({
        "ENABLE_SHADOWS": bool(shadows and kind == "sun"),
        "ENABLE_POINT_SHADOWS": bool(shadows and kind == "point"),
        "ENABLE_LAYERED_SHADOWS": False,
        "ENABLE_REFLECTIONS": False,
        "ENABLE_PLANAR_REFLECTIONS": True,
        "ENABLE_SSR": False,
        "ENABLE_SSAO": False,
        "ENABLE_BLOOM": False,
        "ENABLE_FXAA": False,
        "ENABLE_TAA": False,
        "ENABLE_AGX_TONEMAP": False,
        "ENABLE_SKYBOX": False,
        "ENABLE_PROCEDURAL_SKY": False,
        "ENABLE_COOKIES": False,
        "ENABLE_PARTICLES": False,
        "ENABLE_LIGHTING_AMBIENT": True,
        "ENABLE_LIGHTING_DIFFUSE": True,
        "ENABLE_LIGHTING_SPECULAR": True,
        "ENABLE_ENV_AMBIENT": False,
        "ENABLE_WATER": False,
        "ENABLE_FOG": False,
        "ENABLE_VOLUME_FOG": False,
        "ENABLE_MOTION_BLUR": False,
        "ENABLE_DOF": False,
        "SHOW_LIGHT_MARKERS": False,
        "shaderQuality": 1,
        "msaaLevel": 0,
        "ENABLE_DECALS": False,
        "ENABLE_PHONG": False,
        "ENABLE_GOURAUD": False,
        "ENABLE_FLAT": False,
    })
    template["csm"].update({
        "cascadeCount": 2, "distance0": 2.0, "distance1": 30.0,
        "distance2": 60.0, "distance3": 100.0, "blendScale": 1.0,
    })
    return template


def read_gxrt(path):
    payload = path.read_bytes()
    if payload[:8] != b"GXRTF32\x00":
        raise RuntimeError(f"bad GXRT dump header: {path}")
    width, height, channels = (
        int(v) for v in np.frombuffer(payload[8:20], "<u4"))
    values = np.frombuffer(payload[20:], "<f4")
    if values.size != width * height * channels:
        raise RuntimeError(f"truncated GXRT dump: {path}")
    return values.reshape(height, width, channels)


def shadow_visual_run(run, kind, shadows):
    directory = run / f"shadow_{kind}_{'on' if shadows else 'off'}"
    directory.mkdir(parents=True)
    preset = directory / "input.json"
    preset.write_text(json.dumps(shadow_fixture(kind, shadows)))
    dump_dir = directory / "rt"
    dump_dir.mkdir()
    shots = directory / "shots"
    shots.mkdir()
    environment = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_DOCK_TRACE": "1",
        "GX_AI_INPUT": "0.2 key 295 1",
        "GX_NO_SETTINGS_SAVE": "1",
        "GX_RT_VIEW": "planar",
        "GX_RT_DUMP_DIR": str(dump_dir),
        "GX_RT_DUMP_FRAME": str(SHADOW_FRAME),
        "GX_RT_DUMP_COUNT": "1",
        "GX_CUBEMAP_HDR_PREFIX": str(directory / "cube"),
        "GX_CUBEMAP_HDR_CAPTURE": str(CUBE_CAPTURE),
        "GX_T_SHADOW_UNIFORM_TRACE": "1",
    }
    result = audit.run_scene(
        "--gfx", audit.scene_env(environment, clean=True),
        binary=audit.BIN, width=SHADOW_WIDTH, height=SHADOW_HEIGHT,
        frames=SHADOW_FRAMES, shot_frame=SHADOW_FRAME,
        screenshot_dir=shots, timeout=180, check=True,
        extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    if "GL_DEBUG [HIGH]" in log or "[ ERROR" in log:
        raise RuntimeError(f"shadow {kind} capture reported an engine error")
    return directory, log


def uniform_rows(log, frame, stage):
    rows = []
    for match in UNIFORM_RE.findall(log):
        if int(match[0]) != frame or match[1] != stage:
            continue
        rows.append({
            "program": int(match[2]),
            "stamps_sun": int(match[3]),
            "stamps_cascades": int(match[4]),
            "stamps_point": int(match[5]),
            "enable": int(match[6]),
            "cascades": int(match[7]),
            "split0": float(match[10]),
            "split1": float(match[11]),
            "point_far0": float(match[13]),
        })
    if not rows:
        raise RuntimeError(
            f"missing SHADOW_UNIFORMS frame={frame} stage={stage}")
    return rows


def need(condition, message):
    if not condition:
        raise RuntimeError(message)


def shadow_visual_witness(run, kind):
    on_dir, on_log = shadow_visual_run(run, kind, True)
    off_dir, off_log = shadow_visual_run(run, kind, False)
    on_planar = read_gxrt(
        on_dir / "rt" / f"planar_{SHADOW_FRAME:06d}.gxrt")
    off_planar = read_gxrt(
        off_dir / "rt" / f"planar_{SHADOW_FRAME:06d}.gxrt")
    require_shape = on_planar.shape == off_planar.shape
    need(require_shape, f"{kind}: planar capture shapes differ")
    planar_delta = np.abs(
        on_planar[..., :3] - off_planar[..., :3]).max(axis=2)
    planar_pixels = int((planar_delta > 0.05).sum())
    need(float(planar_delta.max()) > 0.1 and planar_pixels >= 200,
         f"{kind}: planar capture did not receive shadow input "
         f"(max={float(planar_delta.max()):.3f} px={planar_pixels})")
    cube_pixels = 0
    cube_max = 0.0
    for face in range(6):
        on_path = on_dir / f"cube.face{face}.bin"
        off_path = off_dir / f"cube.face{face}.bin"
        need(on_path.is_file() and off_path.is_file(),
             f"{kind}: missing cubemap face dump {face}")
        on_face = np.frombuffer(
            on_path.read_bytes()[20:], "<f4").reshape(512, 512, 4)
        off_face = np.frombuffer(
            off_path.read_bytes()[20:], "<f4").reshape(512, 512, 4)
        delta = np.abs(on_face[..., :3] - off_face[..., :3]).max(axis=2)
        cube_pixels += int((delta > 0.05).sum())
        cube_max = max(cube_max, float(delta.max()))
    need(cube_max > 0.1 and cube_pixels >= 200,
         f"{kind}: cubemap capture did not receive shadow input "
         f"(max={cube_max:.3f} px={cube_pixels})")
    on_rows = uniform_rows(on_log, SHADOW_FRAME, "post-shadow")
    off_rows = uniform_rows(off_log, SHADOW_FRAME, "post-shadow")
    if kind == "sun":
        need(any(row["stamps_sun"] == 1 and row["enable"] == 1
                 and row["cascades"] == 2 and abs(row["split0"] - 2.0) < 1e-3
                 and abs(row["split1"] - 30.0) < 1e-3
                 for row in on_rows),
             f"sun: reflection shadow uniforms are not current ({on_rows})")
        need(all(row["enable"] == 0 and row["stamps_sun"] == 0
                 for row in off_rows),
             f"sun: shadow-off reflection uniforms wrong ({off_rows})")
    else:
        need(any(row["stamps_point"] == 1
                 and abs(row["point_far0"] - 30.0) < 1e-3
                 for row in on_rows),
             f"point: reflection shadow uniforms are not current ({on_rows})")
        need(all(row["stamps_point"] == 0 and row["point_far0"] == 0.0
                 for row in off_rows),
             f"point: shadow-off reflection uniforms wrong ({off_rows})")
    return planar_pixels, cube_pixels


def shadow_cache_run(run, kind):
    directory = run / f"shadow_cache_{kind}"
    directory.mkdir(parents=True)
    preset = directory / "input.json"
    preset.write_text(json.dumps(shadow_fixture(kind, True)))
    hook = "GX_T_SHADOW_SKIP_SUN" if kind == "sun" else "GX_T_SHADOW_SKIP_POINT"
    environment = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_NO_SETTINGS_SAVE": "1",
        "GX_T_CUBEMAP_REUSE_TRACE": "1",
        "GX_T_SHADOW_UNIFORM_TRACE": "1",
        hook: f"{CACHE_SKIP_START}:{CACHE_SKIP_END}",
    }
    result = audit.run_scene(
        "--gfx", audit.scene_env(environment, clean=True),
        binary=audit.BIN, width=640, height=480, frames=CACHE_FRAMES,
        shot_frame=None, timeout=120, check=True,
        extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    rows = {}
    for match in CACHE_RE.findall(log):
        rows[int(match[0])] = {
            "reused": int(match[1]), "eligible": int(match[2]),
            "ok": int(match[3]), "callbacks": int(match[4]),
        }
    need(any(rows.get(frame, {}).get("reused") == 1
             for frame in range(CACHE_SKIP_START - 2, CACHE_SKIP_START)),
         f"{kind}: cube cache never warmed before skip ({rows})")
    for frame in (CACHE_SKIP_START, CACHE_SKIP_END):
        row = rows.get(frame, {})
        need(row.get("reused") == 0 and row.get("ok") == 1
             and row.get("callbacks") == 6,
             f"{kind}: frame {frame} did not recapture on shadow admission "
             f"change ({row})")
    for frame in (CACHE_SKIP_START + 1, CACHE_SKIP_END + 1):
        row = rows.get(frame, {})
        need(row.get("reused") == 1 and row.get("callbacks") == 0,
             f"{kind}: frame {frame} did not resume reuse ({row})")
    skip_rows = uniform_rows(log, CACHE_SKIP_START, "post-shadow")
    resume_rows = uniform_rows(log, CACHE_SKIP_END, "post-shadow")
    if kind == "sun":
        need(all(row["enable"] == 0 and row["stamps_sun"] == 0
                 for row in skip_rows),
             f"sun: skipped frame still published shadow uniforms ({skip_rows})")
        need(any(row["enable"] == 1 and row["stamps_sun"] == 1
                 for row in resume_rows),
             f"sun: resumed frame did not publish shadow uniforms ({resume_rows})")
    else:
        need(all(row["stamps_point"] == 0 and row["point_far0"] == 0.0
                 for row in skip_rows),
             f"point: skipped frame still published shadow uniforms ({skip_rows})")
        need(any(row["stamps_point"] == 1 and row["point_far0"] > 0.0
                 for row in resume_rows),
             f"point: resumed frame did not publish shadow uniforms ({resume_rows})")
    return rows


def shadow_capture_witness(run):
    summary = {}
    for kind in ("sun", "point"):
        planar_px, cube_px = shadow_visual_witness(run, kind)
        cache_rows = shadow_cache_run(run, kind)
        summary[kind] = (planar_px, cube_px, len(cache_rows))
    for log_path in run.glob("shadow_*/*.log"):
        text = log_path.read_text()
        if "GL_DEBUG [HIGH]" in text or "[ ERROR" in text:
            raise RuntimeError(
                f"shadow capture witness reported an engine error: {log_path}")
    return summary


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.out.resolve()
    OUT.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=OUT))
    try:
        planar_off, off_log = capture(run, "planar_off", False, True, trace=True)
        planar_on, on_log = capture(run, "planar_on", True, True, trace=True)
        planar_legacy, legacy_log = capture(run, "planar_legacy", True, True,
            legacy=True, trace=True)
        main_off, _ = capture(run, "main_off", False, False)
        main_on, _ = capture(run, "main_on", True, False)

        off_trace = TRACE_RE.findall(off_log)
        on_trace = TRACE_RE.findall(on_log)
        legacy_trace = TRACE_RE.findall(legacy_log)
        if not off_trace or not any(row[0] == "0" for row in off_trace):
            raise RuntimeError("planar capture did not request main=0")
        if not any(row[0] == "1" for row in off_trace):
            raise RuntimeError("planar capture did not restore main=1")
        if not on_trace or not any(row[0] == "0" for row in on_trace):
            raise RuntimeError("SSAO-on capture did not request main=0")
        if legacy_trace and any(row[0] == "0" for row in legacy_trace):
            raise RuntimeError("legacy control still requested main=0")

        main_delta = float(np.abs(roi(main_on) - roi(main_off)).mean())
        planar_delta_map = np.abs(roi(planar_on) - roi(planar_off))
        planar_delta = float(planar_delta_map.mean())
        planar_pixel = float(planar_delta_map.max())
        planar_legacy_delta = float(np.abs(
            roi(planar_legacy) - roi(planar_off)).mean())
        if main_delta < MIN_MAIN_DELTA:
            raise RuntimeError(
                f"main SSAO delta lost: {main_delta:.3f}")
        if planar_delta > MAX_PLANAR_DELTA or planar_pixel > MAX_PLANAR_PIXEL:
            raise RuntimeError(
                f"planar capture consumed main SSAO: "
                f"mean={planar_delta:.4f} max={planar_pixel:.1f}")
        shadow_summary = shadow_capture_witness(run)
        print("CAPTURE_SCREEN_SPACE_CHECK: PASS "
              f"main_delta={main_delta:.2f} "
              f"planar={planar_delta:.4f}/{planar_pixel:.1f} "
              f"legacy_capture={planar_legacy_delta:.4f} "
              f"trace={len(off_trace)} "
              f"shadow_sun={shadow_summary['sun'][0]}/"
              f"{shadow_summary['sun'][1]} "
              f"shadow_point={shadow_summary['point'][0]}/"
              f"{shadow_summary['point'][1]}")
        return 0
    except (OSError, RuntimeError) as error:
        print(f"CAPTURE_SCREEN_SPACE_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
