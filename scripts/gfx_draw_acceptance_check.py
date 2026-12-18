#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: P1-2 — a rejected fullscreen draw must never publish or promote its
#   destination. The tonemap rejection clears the presented surface; a
#   rejected FXAA draw retains the pre-FXAA display source.

import json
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
#ai: GX-I195 — accept only the current producer's frame/extent record.
DUMP_RE = re.compile(r"RT_DUMP: present frame=(\d+) (\d+)x(\d+) channels=4")
PRESENT_COPY_RE = re.compile(
    r"PRESENT_COPY: frame=(\d+) src=(\d+) dst=(\d+) read=(\d+) draw=(\d+) "
    r"size=(\d+)x(\d+) selectors=(\d) scissor_inherited=(\d) "
    r"scissor_disabled=(\d) accepted=(\d) sentinel=(\d)")
PRESENT_SENTINEL_RE = re.compile(
    r"PRESENT_SENTINEL: frame=(\d+) mode=(\d) cacheRead=(\d+) "
    r"cacheDraw=(\d+) actualRead=(\d+) actualDraw=(\d+)")
PRESENT_SCISSOR_RE = re.compile(
    r"PRESENT_SCISSOR: frame=(\d+) was=(\d) restored=(\d) "
    r"box=(-?\d+),(-?\d+),(-?\d+),(-?\d+)")
ODD_WIDTH = 961
ODD_HEIGHT = 601
BASE = {
    "GX_FIXED_DT": "0.0166666667",
    "GX_FRAMES": "30",
    "GX_T_MSAA": "0",
    "GX_T_BLOOM": "1",
    "GX_T_SSR": "0",
    "GX_T_SSAO": "0",
    "GX_T_FOG": "0",
    "GX_T_TAA": "0",
    "GX_T_HUD": "0",
    "GX_T_DITHER_MODE": "0",
    "GX_T_PRESENT_DUMP": "1",
    "GX_T_DISPLAY_ROUTE_TRACE": "1",
    "GX_RT_DUMP_FRAME": "20",
    "GX_RT_DUMP_COUNT": "1",
}


def require(value, message):
    if not value:
        raise RuntimeError(message)


def read_present(path):
    data = path.read_bytes()
    magic, width, height, channels = struct.unpack_from("<8sIII", data, 0)
    require(magic == b"GXRTF32\0" and channels == 4,
            f"invalid present dump header: {path}")
    values = np.frombuffer(data, dtype="<f4", offset=20)
    require(values.size == width * height * 4,
            f"invalid present dump payload: {path}")
    image = values.reshape(height, width, 4)
    require(np.isfinite(image).all(), f"non-finite present dump: {path}")
    return image


def capture(root, name, extra=None, require_dump=True):
    directory = root / name
    directory.mkdir(parents=True, exist_ok=True)
    with audit.settings_preserved():
        environment = audit.scene_env({
            **SOFTWARE,
            **BASE,
            "GX_RT_DUMP_DIR": str(directory),
            **(extra or {}),
        }, clean=True)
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
    dumps = sorted(directory.glob("present_*.gxrt"))
    if require_dump:
        records = DUMP_RE.findall(log)
        require(bool(records),
                f"{name}: present dump producer record missing")
        frame, width, height = records[-1]
        require(int(frame) == 20 and (int(width), int(height)) == (640, 480),
                f"{name}: present dump record drifted "
                f"(frame={frame}, {width}x{height})")
        require(len(dumps) == 1,
                f"{name}: expected one current present dump, got {len(dumps)}")
        return log, read_present(dumps[0])
    return log, None


def mean_abs_rgb(first, second):
    return float(np.abs(first[..., :3] - second[..., :3]).mean())


def require_route(label, log):
    #ai: P1-5 — the display reject arm must have both producers loaded and
    #    still choose HDR. A missing LDR target would make the check vacuous.
    needle = "DISPLAY_ROUTE: hdr=1 ldr=1 producer=1"
    require(needle in log, f"{label}: HDR/LDR route missing ({needle})")


def check_normal(root):
    log, present = capture(root, "normal", {"GX_T_FXAA": "0"})
    require(np.abs(present[..., :3]).mean() > 0.001,
            "normal present is empty")
    require(float(present[..., :3].std()) > 0.01,
            "normal present is uniform")
    require("DISPLAY_PASS" in log,
            "normal display pass did not publish")
    require_route("normal", log)
    print("  normal: HDR route published with LDR loaded")
    return present


def check_display_reject(root):
    log, present = capture(root, "display_reject", {
        "GX_T_FXAA": "0",
        "GX_T_DISPLAY_DRAW_REJECT": "1",
    })
    require_route("display reject", log)
    require(np.all(present[..., :3] == 0.0),
            "rejected tonemap published a non-cleared surface")
    require("DISPLAY: tonemap draw rejected" in log,
            "rejected tonemap was not reported")
    require("presenting a cleared surface" in log,
            "rejected tonemap did not route Present to the clear")
    require("DISPLAY_PASS" not in log,
            "rejected tonemap still reported a display pass")
    print("  display reject: cleared, no display pass")


def check_display_gl_fail(root):
    log, present = capture(root, "display_gl_fail", {
        "GX_T_FXAA": "0",
        "GX_T_DISPLAY_GL_FAIL": "1",
    })
    require(np.all(present[..., :3] == 0.0),
            "GL-rejected display draw published a non-cleared surface")
    require("DISPLAY_PASS" not in log,
            "GL-rejected display draw still published freshness")
    require("DISPLAY: tonemap draw rejected" in log,
            "GL-rejected display draw was not reported")
    match = re.search(
        r"DISPLAY_DRAW: .*gl=0x([0-9a-fA-F]+) accepted=0", log)
    require(match is not None,
            "GL-rejected display draw did not trace the verified failure")
    require(int(match.group(1), 16) != 0,
            "GL-rejected display draw reported a clean error queue")
    print("  display GL reject: actual draw rejected, surface cleared")


def check_fxaa(root, normal):
    log, normal_fxaa = capture(root, "fxaa_normal", {"GX_T_FXAA": "1"})
    require(np.abs(normal_fxaa[..., :3]).mean() > 0.001,
            "FXAA present is empty")
    require(mean_abs_rgb(normal_fxaa, normal) > 1e-4,
            "FXAA arm is indistinguishable from no-FXAA")

    log, rejected = capture(root, "fxaa_reject", {
        "GX_T_FXAA": "1",
        "GX_T_FXAA_DRAW_REJECT": "1",
    })
    require(np.abs(rejected[..., :3]).mean() > 0.001,
            "rejected FXAA present is empty")
    require(mean_abs_rgb(rejected, normal) < 1e-6,
            "rejected FXAA promoted the unwritten scratch")
    require("DISPLAY: FXAA draw rejected" in log,
            "rejected FXAA was not reported")
    print("  FXAA: rejected draw retains the pre-FXAA source")


def capture_scene_fail(root):
    directory = root / "scene_target_fail"
    directory.mkdir(parents=True, exist_ok=True)
    with audit.settings_preserved():
        environment = audit.scene_env({
            **SOFTWARE,
            **BASE,
            "GX_RT_DUMP_DIR": str(directory),
            "GX_T_FXAA": "0",
            "GX_T_SCENE_TARGET_FAIL_FRAME": "20",
            "GX_T_SCENE_TARGET_TRACE": "1",
            "GX_T_PRESENT_TRACE": "1",
            "GX_RT_DUMP_FRAME": "20",
            "GX_RT_DUMP_COUNT": "1",
        }, clean=True)
        result = audit.run_scene(
            "--showcase-minimal", environment, width=640, height=480,
            fps=60, frames=30, shot_frame=20, screenshot_dir=directory,
            timeout=180)
    require(result.returncode == 0,
            f"scene target fail: process failed ({result.returncode})\n"
            f"{result.stdout[-3000:]}")
    log = audit.strip_ansi(result.stdout or "")
    dumps = sorted(directory.glob("present_*.gxrt"))
    require(bool(dumps), "scene target fail: present dump missing")
    return log, read_present(dumps[-1])


def check_readback(root):
    _, clean = capture(root, "readback_clean", {"GX_T_FXAA": "0"})
    log, poisoned = capture(root, "readback_poison", {
        "GX_T_FXAA": "0",
        "GX_T_READBACK_PACK_POISON": "1",
        "GX_T_READBACK_TRACE": "1",
    })
    require(mean_abs_rgb(clean, poisoned) < 1e-6,
            "inherited pack state changed the present readback")
    require("READBACK:" in log and "accepted=1" in log,
            "pack-scoped readback was not accepted")
    fail_log, _ = capture(root, "readback_fail", {
        "GX_T_FXAA": "0",
        "GX_T_READBACK_FAIL_FRAME": "20",
        "GX_T_READBACK_TRACE": "1",
        "GX_RT_DUMP_FRAME": "20",
        "GX_RT_DUMP_COUNT": "1",
    }, require_dump=False)
    require("READBACK:" in fail_log and "accepted=0" in fail_log,
            "forced readback failure was not reported")
    require("RT_DUMP: present frame=20" not in fail_log,
            "failed readback still published a dump marker")
    require(not (root / "readback_fail" / "present_000020.gxrt").exists(),
            "failed readback still wrote a dump file")
    print("  readback: pack state scoped, forced failure publishes no dump")


def check_scene_target(root):
    log, present = capture_scene_fail(root)
    require(np.all(present[..., :3] == 0.0),
            "missing scene target presented a non-cleared surface")
    require("SCENE_TARGET: frame=20 ldr=1 hdr=1 forced=1 target=0 "
            "accepted=0" in log,
            "forced scene-target rejection was not reported")
    require("MSAA_RESOLVE: frame=20 skipped=1 accepted=0" in log,
            "missing scene target was still resolved as fresh")
    require("RENDER_SCENE: frame=20 skipped=1 target=0" in log,
            "scene draw did not reject the missing target")
    require("gl_invalid" not in log.lower(),
            "scene-target rejection reported a GL error")
    print("  scene target reject: no FBO-0 scene draw, present cleared")


def capture_present_fail(root, extra=None):
    directory = root / ("present_reject" if not extra
                        else "present_clear_fail")
    directory.mkdir(parents=True, exist_ok=True)
    with audit.settings_preserved():
        environment = audit.scene_env({
            **SOFTWARE,
            **BASE,
            "GX_RT_DUMP_DIR": str(directory),
            "GX_T_FXAA": "0",
            "GX_T_PRESENT_BLIT_FAIL_FRAME": "20",
            "GX_T_PRESENT_TRACE": "1",
            "GX_RT_DUMP_FRAME": "19",
            "GX_RT_DUMP_COUNT": "2",
            **(extra or {}),
        }, clean=True)
        result = audit.run_scene(
            "--showcase-minimal", environment, width=640, height=480,
            fps=60, frames=30, shot_frame=20, screenshot_dir=directory,
            timeout=180)
    require(result.returncode == 0,
            f"present reject: process failed ({result.returncode})\n"
            f"{result.stdout[-3000:]}")
    log = audit.strip_ansi(result.stdout or "")
    frames = {
        int(path.stem.split("_")[-1]): read_present(path)
        for path in sorted(directory.glob("present_*.gxrt"))
    }
    require(19 in frames and 20 in frames,
            "present reject: warm/failed dump pair missing")
    return log, frames


def check_present(root):
    log, frames = capture_present_fail(root)
    warm = frames[19]
    failed = frames[20]
    require(float(np.abs(warm[..., :3]).mean()) > 0.001,
            "present reject: warm frame 19 is empty")
    require(np.all(failed[..., :3] == 0.0),
            "failed present blit left the warm image on the output")
    require("PRESENT: frame=19 source=" in log
            and "route=blit" in log,
            "present reject: warm blit was not accepted")
    require("PRESENT: frame=20 source=" in log
            and "accepted=1 route=clear" in log,
            "failed present blit did not publish a verified clear")
    require("PRESENT_STATE: frame=20 displayFresh=1 outcome=2 route=clear"
            in log,
            "verified clear did not retain accepted display state")
    fail_log, fail_frames = capture_present_fail(
        root, {"GX_T_PRESENT_CLEAR_FAIL": "1"})
    require(float(np.abs(fail_frames[19][..., :3]).mean()) > 0.001,
            "present clear-fail: warm frame 19 is empty")
    require(np.all(fail_frames[20][..., :3] == 0.0),
            "failed present clear left the warm destination image")
    require("PRESENT: frame=20 source=" in fail_log
            and "accepted=0 route=none" in fail_log,
            "failed present clear did not report failure")
    require("PRESENT_STATE: frame=20 displayFresh=0 outcome=3 route=none"
            in fail_log,
            "failed present clear left displayFresh or outcome admitted")
    print("  present reject: warm frame 19, failed frame 20 verified clear; "
          "failed clear invalidates displayFresh on cleared destination")


def capture_present_odd(root, name, extra=None):
    directory = root / name
    directory.mkdir(parents=True, exist_ok=True)
    with audit.settings_preserved():
        environment = audit.scene_env({
            **SOFTWARE,
            **BASE,
            "GX_RT_DUMP_DIR": str(directory),
            "GX_T_FXAA": "0",
            "GX_T_PRESENT_TRACE": "1",
            "GX_T_PRESENT_CALLER_TARGET": f"{ODD_WIDTH}x{ODD_HEIGHT}",
            **(extra or {}),
        }, clean=True)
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
    records = DUMP_RE.findall(log)
    require(bool(records), f"{name}: present dump producer record missing")
    frames = {
        int(path.stem.split("_")[-1]): read_present(path)
        for path in sorted(directory.glob("present_*.gxrt"))
    }
    for frame, width, height in records:
        require((int(width), int(height)) == (ODD_WIDTH, ODD_HEIGHT),
                f"{name}: odd present record drifted "
                f"(frame={frame}, {width}x{height})")
    for image in frames.values():
        require(image.shape == (ODD_HEIGHT, ODD_WIDTH, 4),
                f"{name}: present dump shape drifted: {image.shape}")
    return log, frames


def present_copy(log, frame):
    matches = [match for match in PRESENT_COPY_RE.findall(log)
               if int(match[0]) == frame]
    require(len(matches) == 1,
            f"present copy trace for frame {frame} missing/duplicated")
    keys = ("frame", "src", "dst", "read", "draw", "width", "height",
            "selectors", "scissor_inherited", "scissor_disabled", "accepted",
            "sentinel")
    return {key: int(value) for key, value in zip(keys, matches[0])}


def present_sentinel(log, frame):
    matches = [match for match in PRESENT_SENTINEL_RE.findall(log)
               if int(match[0]) == frame]
    require(len(matches) == 1,
            f"present sentinel trace for frame {frame} missing/duplicated")
    keys = ("frame", "mode", "cacheRead", "cacheDraw", "actualRead",
            "actualDraw")
    return {key: int(value) for key, value in zip(keys, matches[0])}


def check_present_odd(root):
    base_log, base_frames = capture_present_odd(
        root, "present_odd_baseline")
    require(20 in base_frames, "odd present baseline dump missing")
    base = base_frames[20]
    require_route("odd present", base_log)
    require(float(np.abs(base[..., :3]).mean()) > 0.001,
            "odd present baseline is empty")
    require(float(base[..., :3].std()) > 0.01,
            "odd present baseline is uniform")
    regions = {
        "top-left": base[:16, :16, :3],
        "top-right": base[:16, -16:, :3],
        "bottom-left": base[-16:, :16, :3],
        "bottom-right": base[-16:, -16:, :3],
        "top-border": base[:4, :, :3],
        "bottom-border": base[-4:, :, :3],
        "left-border": base[:, :4, :3],
        "right-border": base[:, -4:, :3],
        "interior": base[280:340, 450:510, :3],
    }
    for label, region in regions.items():
        require(float(np.abs(region).mean()) > 1e-4,
                f"odd present baseline {label} is empty")
        require(float(region.std()) > 1e-4,
                f"odd present baseline {label} is flat")
    base_copy = present_copy(base_log, 20)
    require(base_copy["width"] == ODD_WIDTH
            and base_copy["height"] == ODD_HEIGHT,
            f"odd present baseline copy size drifted: {base_copy}")
    require(base_copy["accepted"] == 1 and base_copy["selectors"] == 1
            and base_copy["scissor_disabled"] == 1
            and base_copy["scissor_inherited"] == 0
            and base_copy["sentinel"] == 0,
            f"odd present baseline copy not clean: {base_copy}")
    require(base_copy["read"] == base_copy["src"]
            and base_copy["draw"] == base_copy["dst"],
            f"odd present baseline read/draw bindings wrong: {base_copy}")

    scissor_log, scissor_frames = capture_present_odd(
        root, "present_odd_scissor", {
            "GX_T_PRESENT_INHERIT_SCISSOR_FRAME": "20",
        })
    require(20 in scissor_frames, "odd present scissor dump missing")
    scissor = scissor_frames[20]
    require(mean_abs_rgb(scissor, base) < 1e-6,
            "restricted scissor clipped the present copy")
    scissor_copy = present_copy(scissor_log, 20)
    require(scissor_copy["scissor_inherited"] == 1
            and scissor_copy["scissor_disabled"] == 1
            and scissor_copy["accepted"] == 1
            and scissor_copy["read"] == scissor_copy["src"]
            and scissor_copy["draw"] == scissor_copy["dst"],
            f"inherited scissor was not scoped off: {scissor_copy}")
    restored = PRESENT_SCISSOR_RE.findall(scissor_log)
    require(restored and restored[-1][0] == "20"
            and restored[-1][1] == "0" and restored[-1][2] == "1",
            f"inherited scissor state was not restored: {restored}")

    for mode in (1, 2):
        sentinel_log, sentinel_frames = capture_present_odd(
            root, f"present_odd_sentinel{mode}", {
                "GX_T_PRESENT_SENTINEL_FRAME": "20",
                "GX_T_PRESENT_SENTINEL_MODE": str(mode),
            })
        require(20 in sentinel_frames,
                f"odd present sentinel{mode} dump missing")
        sentinel_image = sentinel_frames[20]
        require(mean_abs_rgb(sentinel_image, base) < 1e-6,
                f"stale FBO tracker mode {mode} changed the present copy")
        sentinel = present_sentinel(sentinel_log, 20)
        copy = present_copy(sentinel_log, 20)
        require(sentinel["mode"] == mode
                and sentinel["cacheRead"] == copy["src"]
                and sentinel["cacheDraw"] == copy["dst"]
                and sentinel["actualRead"] != copy["src"]
                and sentinel["actualRead"] != copy["dst"],
                f"sentinel injection mode {mode} was not distinct: "
                f"{sentinel} copy={copy}")
        if mode == 1:
            require(sentinel["actualDraw"] == copy["dst"],
                    f"read-only sentinel disturbed the draw binding: {sentinel}")
        else:
            require(sentinel["actualDraw"] != copy["dst"]
                    and sentinel["actualDraw"] != sentinel["actualRead"],
                    f"sentinel injection mode {mode} did not keep read/draw "
                    f"distinct: {sentinel}")
        require(copy["sentinel"] == mode and copy["accepted"] == 1
                and copy["read"] == copy["src"]
                and copy["draw"] == copy["dst"],
                f"stale read/draw sentinels were not rebound: {copy}")

    recover_log, recover_frames = capture_present_odd(
        root, "present_odd_recover", {
            "GX_T_PRESENT_BLIT_FAIL_FRAME": "19",
            "GX_T_PRESENT_INHERIT_SCISSOR_FRAME": "20",
            "GX_RT_DUMP_FRAME": "19",
            "GX_RT_DUMP_COUNT": "2",
        })
    require(19 in recover_frames and 20 in recover_frames,
            "odd present recovery dump pair missing")
    require(np.all(recover_frames[19][..., :3] == 0.0),
            "failed odd present copy left warm pixels")
    require("PRESENT: frame=19 source=" in recover_log
            and "route=clear" in recover_log,
            "failed odd present copy did not publish a verified clear")
    require(mean_abs_rgb(recover_frames[20], base) < 1e-6,
            "odd present recovery did not restore the full image")
    require("PRESENT: frame=20 source=" in recover_log
            and "route=blit" in recover_log,
            "odd present recovery copy was not accepted")
    print("  present copy: 961x601 odd caller target, restricted scissor, "
          "distinct read/draw sentinels, recovery")


def check_bloom(root):
    _, bloom_off = capture(root, "bloom_off", {
        "GX_T_FXAA": "0", "GX_T_BLOOM": "0"})
    _, bloom_normal = capture(root, "bloom_normal", {"GX_T_FXAA": "0"})
    log, rejected = capture(root, "bloom_compose_reject", {
        "GX_T_FXAA": "0",
        "GX_T_BLOOM": "1",
        "GX_T_BLOOM_COMPOSE_TRACE": "1",
        "GX_T_BLOOM_COMPOSE_FAIL_FRAME": "20",
        "GX_T_DISPLAY_PASS_TRACE": "1",
    })
    require(mean_abs_rgb(bloom_normal, bloom_off) > 1e-5,
            "bloom arm is indistinguishable from bloom-off")
    require("BLOOM_COMPOSE: frame=20 accepted=0 passes=1" in log,
            "rejected bloom compose was not reported")
    target = re.search(
        r"BLOOM_COMPOSE_TARGET: frame=20 target=(\d+) scene=(\d+) "
        r"composite=(\d+) published=0", log)
    require(target is not None,
            "rejected bloom compose did not publish a target decision")
    target_id, scene_id, composite_id = target.groups()
    require(target_id == scene_id and target_id != composite_id,
            "rejected bloom compose used retained HDR scratch")
    require(f"DISPLAY_SOURCE: frame=20 source={target_id}" in log,
            "display did not consume the fallback scene target")
    print(f"  bloom compose reject: display source={target_id} "
          f"(bloom scratch={composite_id})")


def sky_preset(image_sky, msaa):
    document = json.loads((audit.ROOT / "resources" / "tools" /
                           "gfx_editor.json").read_text())
    cube = next(model for model in document["models"]
                if model.get("path", "").endswith("primitive/cube.glb"))
    model = json.loads(json.dumps(cube))
    model["params"].update({
        "pos": [0.0, 0.0, 0.0], "scale": [0.6, 0.6, 0.6],
        "rotation": [0.0, 25.0, 0.0], "textVisible": False,
        "albedoTint": [32, 48, 64, 255], "enableReflections": False,
        "receiveSSR": False,
    })
    document["models"] = [model]
    document["lights"] = []
    document["camera"] = {
        "position": [0.0, 2.0, -6.0], "target": [0.0, 1.0, 2.0],
        "up": [0.0, 1.0, 0.0], "fovy": 45.0, "projection": 0,
    }
    document["state"].update({
        "ENABLE_PROCEDURAL_SKY": True,
        "ENABLE_SKYBOX": bool(image_sky),
        "msaaLevel": msaa,
        "ENABLE_SSR": False, "ENABLE_REFLECTIONS": False,
        "ENABLE_PLANAR_REFLECTIONS": False, "ENABLE_SSAO": False,
        "ENABLE_BLOOM": False, "ENABLE_TAA": False, "ENABLE_FXAA": False,
        "ENABLE_SHADOWS": False, "ENABLE_POINT_SHADOWS": False,
        "ENABLE_FOG": False, "ENABLE_VOLUME_FOG": False,
        "ENABLE_MOTION_BLUR": False, "ENABLE_DOF": False,
        "ENABLE_GODRAYS": False, "ENABLE_LENS_FLARE": False,
        "ENABLE_PARTICLES": False, "ENABLE_WATER": False,
        "ENABLE_AGX_TONEMAP": False, "ENABLE_ACES_TONEMAP": False,
        "ENABLE_GAMMA_CORRECTION": False,
    })
    document["sky"]["visibleImageSky"] = bool(image_sky)
    if image_sky:
        document["sky"]["skyboxPath"] = "resources/texture/skybox/skybox1.png"
    return document


def sky_capture(run, tag, preset, env):
    directory = run / tag
    directory.mkdir(parents=True, exist_ok=True)
    source = run / (tag + ".json")
    source.write_text(json.dumps(preset))
    dump = directory / "hdr.bin"
    hooks = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_PRESET_LOAD": str(source),
        "GX_T_TAA": "0", "GX_T_SSR": "0", "GX_T_SSAO": "0",
        "GX_T_BLOOM": "0", "GX_T_FXAA": "0",
        "GX_T_SCENE_TARGET_TRACE": "1",
        "GX_T_HDRDUMP": "1", "GX_HDRDUMP_FRAME": "13",
        "GX_HDRDUMP_PATH": str(dump),
        **env,
    }
    result = audit.run_scene(
        "--gfx", audit.scene_env(hooks, clean=True), binary=audit.BIN,
        width=640, height=480, fps=None, frames=14, timeout=180, check=True,
        extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    data = dump.read_bytes()
    if data[:8] != b"GXHDR1\0\0":
        raise RuntimeError(f"{tag}: bad HDR dump header")
    width, height, channels = struct.unpack_from("<III", data, 8)
    image = np.frombuffer(data, "<f4", offset=20).reshape(
        height, width, channels)
    require(np.isfinite(image).all(), f"{tag}: non-finite HDR sky dump")
    return image, log


def check_sky_fallback(root):
    baselines = {}
    for image_sky in (False, True):
        for msaa in (0, 4):
            tag = f"sky_{'image' if image_sky else 'procedural'}_m{msaa}"
            preset = sky_preset(image_sky, msaa)
            base, base_log = sky_capture(root, tag + "_base", preset, {})
            baselines[(image_sky, msaa)] = base
            failed, fail_log = sky_capture(root, tag + "_ldr_fail", preset, {
                "GX_T_LDR_TARGET_FAIL_FRAME": "13"})
            require("SCENE_TARGET: frame=13 ldr=1 hdr=1" in base_log
                    and "accepted=1" in base_log,
                    f"{tag}: baseline scene target missing")
            if image_sky:
                require("skybox load failed" not in base_log,
                        f"{tag}: visible image skybox did not load")
            require("SCENE_TARGET: frame=13 ldr=0 hdr=1" in fail_log
                    and "accepted=1" in fail_log,
                    f"{tag}: LDR-failure scene target was not accepted")
            sky = base[:base.shape[0] * 55 // 100, :, :3]
            failed_sky = failed[:failed.shape[0] * 55 // 100, :, :3]
            base_std = float(sky.std())
            fail_std = float(failed_sky.std())
            require(base_std > 0.01,
                    f"{tag}: baseline sky region is flat ({base_std})")
            require(fail_std > 0.01,
                    f"{tag}: LDR-failure sky region was erased ({fail_std})")
            mean_delta = float(np.abs(sky - failed_sky).mean())
            require(mean_delta < max(0.05, base_std * 0.75),
                    f"{tag}: LDR failure changed sky content ({mean_delta:.3f},"
                    f" base std {base_std:.3f})")
    image_delta = float(np.abs(
        baselines[(True, 0)][..., :3] - baselines[(False, 0)][..., :3]).mean())
    require(image_delta > 0.01,
            f"visible image sky matched procedural sky ({image_delta:.4f})")
    print("  sky fallback: LDR-fail retains procedural/image sky at MSAA 0/4")


def main():
    if not audit.BIN.is_file():
        print(f"DRAW_ACCEPTANCE: binary missing: {audit.BIN}",
              file=sys.stderr)
        return 1
    try:
        os.makedirs("/tmp/opencode", exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="gfx_draw_acceptance_",
                                         dir="/tmp/opencode") as temporary:
            root = Path(temporary)
            normal = check_normal(root)
            check_display_reject(root)
            check_display_gl_fail(root)
            check_fxaa(root, normal)
            check_bloom(root)
            check_present(root)
            check_present_odd(root)
            check_scene_target(root)
            check_readback(root)
            check_sky_fallback(root)
    except (OSError, ValueError, RuntimeError) as error:
        print(f"DRAW_ACCEPTANCE: FAIL: {error}", file=sys.stderr)
        return 1
    print("DRAW_ACCEPTANCE: PASS — rejected tonemap clears, GL-rejected "
          "display draw is rejected and cleared, rejected FXAA retains the "
          "valid display source, rejected bloom compose falls back to the "
          "uncomposed scene, rejected present publishes a verified clear, "
          "odd present copy scopes scissor and rebinds stale read/draw "
          "sentinels with recovery, missing scene targets never draw to "
          "FBO 0, readback scopes pack state and fails closed, and LDR-seed "
          "failure retains procedural/image sky at MSAA 0/4")
    return 0


if __name__ == "__main__":
    sys.exit(main())
