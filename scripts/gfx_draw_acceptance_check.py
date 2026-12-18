#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: P1-2 — a rejected fullscreen draw must never publish or promote its
#   destination. The tonemap rejection clears the presented surface; a
#   rejected FXAA draw retains the pre-FXAA display source.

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
            check_scene_target(root)
            check_readback(root)
    except (OSError, ValueError, RuntimeError) as error:
        print(f"DRAW_ACCEPTANCE: FAIL: {error}", file=sys.stderr)
        return 1
    print("DRAW_ACCEPTANCE: PASS — rejected tonemap clears, GL-rejected "
          "display draw is rejected and cleared, rejected FXAA retains the "
          "valid display source, rejected bloom compose falls back to the "
          "uncomposed scene, rejected present publishes a verified clear, "
          "missing scene targets never draw to FBO 0, readback scopes pack "
          "state and fails closed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
