#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I201 — reflectionSource and planarReflection are independent roles.
#   The LED-row floor is fill-only: it must define the SSR auxiliary plane.
#   The Y2K floor is dual-role: with SSR/aux off it must still get a regular
#   forward planar capture instead of being skipped as a source.
"""Check fill-only and dual-role reflection source composition."""

import argparse
import json
import re
from pathlib import Path
import struct
import sys

import numpy as np

import audit_common as audit


OUT = audit.SCRATCH / "reflection_source_roles_check"
AXIS = audit.ROOT / "resources/tools/axis_mirrors_ssr.json"
WIDTH = 640
HEIGHT = 480
FRAME = 30
TUPLE_RE = re.compile(
    r"SSR_AUX_TUPLE: pair=(\d) n=\(([-0-9.]+),([-0-9.]+),([-0-9.]+)\) "
    r"d=([-0-9.]+)")
BIND_RE = re.compile(
    r"PLANAR_BIND: path=(\S+) plane=(-?\d+) capture=(\d+) pair=(\d+) "
    r"bounce=(\d+) active=(\d+)")
GLB_BLEND_RE = re.compile(
    r"MATERIAL_UNIFORM_TRACE: path=(\S+) mesh=(\d+) native=(\d+) "
    r"source=(-?\d+) needBlend=(\d+) opacity=([0-9.]+) "
    r"receiveSSR=(\d+) planar=(\d+)")


def capture(run, tag, scene, ssr):
    directory = run / tag
    directory.mkdir()
    environment = {
        "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
        "GX_NO_AE": "1",
        "GX_T_SSR": "1" if ssr else "0",
        "GX_T_SSRAUX": "1" if ssr else "0",
        "GX_SSR_AUX_TRACE": "1",
        "GX_T_PLANAR_CAPTURE_TRACE": "1",
        "GX_T_SSR_RECEIVER_TRACE": "1",
        "GX_T_BLOOM": "0",
        "GX_T_TAA": "0",
        "GX_T_FOG": "0",
        "GX_T_SSAO": "0",
        "GX_T_SHADOWS": "0",
    }
    result = audit.run_scene(
        scene, audit.scene_env(environment, clean=True),
        width=WIDTH, height=HEIGHT, frames=FRAME + 1, shot_frame=FRAME,
        timeout=300, check=False)
    log = audit.strip_ansi(result.stdout or "")
    (run / (tag + ".log")).write_text(log)
    if result.returncode != 0:
        raise RuntimeError(f"{tag}: exit {result.returncode}")
    if "GL_DEBUG [HIGH]" in log or "[ ERROR ]" in log:
        raise RuntimeError(f"{tag}: engine/GL error")
    return log


def close(actual, expected):
    return all(abs(actual[index] - expected[index]) <= 0.01
               for index in range(3))


def read_ssr_dump(path):
    data = path.read_bytes()
    if len(data) < 20 or data[:8] != b"GXRTF32\0":
        raise RuntimeError(f"{path}: invalid SSR dump header")
    width, height, channels = struct.unpack_from("<III", data, 8)
    values = np.frombuffer(data, dtype="<f4", offset=20)
    if width == 0 or height == 0 or channels != 4 \
            or values.size != width * height * channels:
        raise RuntimeError(f"{path}: invalid SSR dump dimensions")
    pixels = values.reshape((height, width, channels))
    if not np.isfinite(pixels).all():
        raise RuntimeError(f"{path}: non-finite SSR dump payload")
    return pixels


def capture_preset(run, tag, document, extra, ssr_dump=False,
                   frames=FRAME + 1, shot_frame=FRAME):
    directory = run / tag
    directory.mkdir()
    preset = run / (tag + ".json")
    preset.write_text(json.dumps(document))
    environment = {
        "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
        "GX_NO_AE": "1",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_T_HUD": "0",
        "GX_T_SSR": "1",
        "GX_T_SSRAUX": "1",
        "GX_T_BLOOM": "0",
        "GX_T_TAA": "0",
        "GX_T_FOG": "0",
        "GX_T_SSAO": "0",
        "GX_T_SHADOWS": "0",
        **extra,
    }
    if ssr_dump:
        environment.update({
            "GX_RT_VIEW": "ssr",
            "GX_RT_DUMP_DIR": str(directory),
            "GX_RT_DUMP_FRAME": str(FRAME),
            "GX_RT_DUMP_COUNT": "1",
        })
    result = audit.run_scene(
        "--gfx", audit.scene_env(environment, clean=True),
        width=WIDTH, height=HEIGHT, frames=frames, shot_frame=shot_frame,
        screenshot_dir=directory, timeout=300, check=False,
        extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    if result.returncode != 0:
        raise RuntimeError(f"{tag}: exit {result.returncode}")
    if "GL_DEBUG [HIGH]" in log or "[ ERROR ]" in log:
        raise RuntimeError(f"{tag}: engine/GL error")
    if ssr_dump:
        dump = directory / f"ssr_{FRAME:06d}.gxrt"
        if not dump.is_file():
            raise RuntimeError(f"{tag}: SSR dump missing")
        return read_ssr_dump(dump)
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: no screenshot")
    return audit.load_rgb(shot)


def checks(run):
    fill_log = capture(run, "fill_only", "--ledrow", True)
    tuples = TUPLE_RE.findall(fill_log)
    if not tuples:
        raise RuntimeError("fill-only source did not publish SSR aux")
    pair, nx, ny, nz, distance = tuples[-1]
    normal = (float(nx), float(ny), float(nz))
    if int(pair) != 0 or not close(normal, (0.0, 1.0, 0.0)) \
            or abs(float(distance) - 0.075) > 0.01:
        raise RuntimeError(
            f"fill-only source plane wrong: pair={pair} n={normal} "
            f"d={distance}")

    dual_log = capture(run, "dual_role", "--showcase-y2k", False)
    binds = BIND_RE.findall(dual_log)
    active = [row for row in binds
              if int(row[3]) == 0 and int(row[2]) == 1
              and int(row[5]) == 1]
    if not active:
        raise RuntimeError(
            f"dual-role source lost its regular planar capture: {binds}")
    #ai: GX-I209 P1-2 — a mixed GLB keeps model-level blending off, so the
    #    per-primitive BLEND materials must opt out of SSR/planar themselves.
    blend_doc = {
        "name": "GLB blend receiver lab",
        "description": "mixed opaque and BLEND primitives",
        "state": {
            "ENABLE_SSR": True, "ENABLE_SSR_AUXVIEW": True,
            "ENABLE_PLANAR_REFLECTIONS": True, "ENABLE_REFLECTIONS": False,
            "ENABLE_TAA": False, "ENABLE_BLOOM": False, "ENABLE_FOG": False,
            "ENABLE_SSAO": False, "ENABLE_SHADOWS": False,
            "ENABLE_ENV_AMBIENT": False, "ENABLE_PROCEDURAL_SKY": False,
        },
        "models": [{
            "path": "resources/model/props/tubetech_vt.glb",
            "params": {
                "pos": [0.0, 1.2, 0.0], "scale": [2.0, 2.0, 2.0],
                "rotation": [0.0, 0.0, 0.0], "planarReflection": True,
                "receiveSSR": True, "enableReflections": False,
                "reflectionNormal": [0.0, 1.0, 0.0],
                "reflectionPlaneHeight": -1.2, "usePBR": True,
                "metalness": 0.5, "roughness": 0.3,
                "albedoTint": [255, 255, 255, 255],
            },
        }],
        "lights": [], "textures": [],
        "camera": {"position": [4.0, 4.0, 6.0],
                   "target": [0.0, 1.0, 0.0],
                   "up": [0.0, 1.0, 0.0], "fovy": 45.0,
                   "projection": 0},
    }
    capture_preset(run, "glb_blend", blend_doc,
                   {"GX_MATERIAL_UNIFORM_TRACE": "1",
                    "GX_SSR_NORMALS": "1",
                    "GX_T_REFLECTION_F0": "1",
                    "GX_T_REFLECTION_PREPASS_TRACE": "1"},
                   frames=61, shot_frame=60)
    blend_log = (run / "glb_blend" / "renderer.log").read_text()
    blend_rows = GLB_BLEND_RE.findall(blend_log)
    if not any(int(row[4]) == 1 for row in blend_rows) \
            or not any(int(row[4]) == 0 for row in blend_rows):
        raise RuntimeError("GLB blend fixture did not expose both modes")
    for row in blend_rows:
        need_blend = int(row[4])
        receive = int(row[6])
        planar = int(row[7])
        if need_blend and (receive != 0 or planar != 0):
            raise RuntimeError(
                f"GLB BLEND primitive kept SSR/planar: {row}")
        if not need_blend and (receive != 1 or planar != 1):
            raise RuntimeError(
                f"GLB opaque primitive lost SSR/planar: {row}")
    #ai: GX-I284 — mixed GLB BLEND primitives must also stay out of the
    #    SSR normal/material data prepasses (not only forward receivers).
    for pass_name in ("normal", "material"):
        if f"REFLECTION_PREPASS_EXCLUDE:" not in blend_log \
                or f"pass={pass_name}" not in blend_log:
            raise RuntimeError(
                f"GLB BLEND primitive entered the {pass_name} prepass")

    #ai: GX-I209 P1-1 — a fill-only/planar-flagged source with forward planar
    #    off must not set the SSR defer owner. The disabled arm is byte-
    #    identical with GX_T_DEFER=0; the forward-planar arm still defers.
    defer_doc = json.loads(AXIS.read_text())
    defer_doc["state"].update({
        "ENABLE_SSR": True,
        "ENABLE_SSR_AUXVIEW": True,
        "ENABLE_PLANAR_REFLECTIONS": False,
        "ENABLE_REFLECTIONS": False,
        "ENABLE_TAA": False,
        "ENABLE_BLOOM": False,
        "ENABLE_FOG": False,
        "ENABLE_SSAO": False,
        "ENABLE_SHADOWS": False,
    })
    for model in defer_doc.get("models", []):
        model.get("params", {})["receiveSSR"] = True
    #ai: make the large floor plane 0 so the defer witness tests the aux
    #    plane that actually owns the visible receiver.
    if len(defer_doc.get("models", [])) > 1:
        floor = defer_doc["models"].pop(1)
        defer_doc["models"].insert(0, floor)
    off_extra = {"GX_T_PLANAR_OWNER": "1",
                 "GX_T_PLANAR_OWNER_GATE": "1"}
    off_default = capture_preset(run, "defer_off_default", defer_doc,
                                 off_extra, ssr_dump=True)
    off_forced = capture_preset(run, "defer_off_forced", defer_doc,
                                {**off_extra, "GX_T_DEFER": "0"},
                                ssr_dump=True)
    off_delta = float(np.abs(off_default[:, :, 3]
                             - off_forced[:, :, 3]).max())
    if off_delta != 0.0:
        raise RuntimeError(
            f"forward-off planar source still deferred SSR ({off_delta})")
    #ai: the positive defer path is covered by reflection-ssr-defer-check
    #    with the owner gate; this arm pins the no-forward-planar negative.
    print(
        "REFLECTION_SOURCE_ROLES_CHECK: PASS "
        f"fill_aux_n={normal} d={float(distance):.3f} "
        f"dual_active={len(active)} blend_prims={len(blend_rows)} "
        f"defer_off={off_delta:.6f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    try:
        with audit.settings_clean():
            with audit.scratch_run(
                    "reflection_source_roles_check",
                    root=args.out.resolve()) as run:
                checks(run)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"REFLECTION_SOURCE_ROLES_CHECK: FAIL — {error}",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
