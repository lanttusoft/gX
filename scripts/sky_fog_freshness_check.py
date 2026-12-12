#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I176 C08 — equirect LUT wrap, sky texture/token freshness and the
#   fog view token are witnessed by a live sky edit and a camera move.
"""Check sky LUT wrap/token and fog view freshness."""

import argparse
import json
from pathlib import Path
import re
import sys
import tempfile

import audit_common as audit
import gfx_water_authoring_check as water_fixture


OUT = audit.SCRATCH / "sky_fog_freshness_check"
WIDTH = 1024
HEIGHT = 768
WATER_FRAME = 12
WATER_RECOVERY = 13
FOG_FRAME = 12
FOG_RECOVERY = 14
WATER_RE = re.compile(
    r"WATER_SKY: frame=(\d+) route=(\w+) .*lutFresh=(\d) lutAge=(\d+)")
WRAP_RE = re.compile(r"EQUIRECT_WRAP: tex=(\d+) s=(\d+) t=(\d+)")
FOG_FRESH_RE = re.compile(
    r"FOG_LUT: fresh frame=(\d+) .*result=(\d)")
FOG_PRODUCED_RE = re.compile(
    r"FOG_LUT: produced frame=(\d+) .*current=(\d)")
FOG_ACCEPT_RE = re.compile(
    r"FOG_LUT: produced frame=(\d+) accepted=(\d)")
FOG_GEN_RE = re.compile(
    r"FOG_GEN_ACCEPT: frame=(\d+) accepted=(\d)")


def water_document():
    data = water_fixture.fixture()
    data["state"].update({
        "ENABLE_WATER": True,
        "ENABLE_REFLECTIONS": False,
        "ENABLE_PLANAR_REFLECTIONS": False,
        "ENABLE_SSR": True,
        "ENABLE_SSAO": False,
        "ENABLE_BLOOM": False,
        "ENABLE_TAA": False,
        "ENABLE_FOG": False,
        "ENABLE_PROCEDURAL_SKY": True,
    })
    data["camera"] = {"position": [0, 2, -10], "target": [0, 0, 0],
                      "up": [0, 1, 0], "fovy": 45, "projection": 0}
    return data


def water_run(run, tag, legacy=False, edit=True):
    preset = run / (tag + ".json")
    preset.write_text(json.dumps(water_document()))
    environment = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_NO_SETTINGS_SAVE": "1",
        "GX_T_WATER_SKY_TRACE": "1",
        "GX_EQUIRECT_WRAP_TRACE": "1",
    }
    if edit:
        environment["GX_T_SKY_EDIT_FRAME"] = str(WATER_FRAME)
    if legacy:
        environment["GX_T_SKY_LUT_TOKEN_LEGACY"] = "1"
    result = audit.run_scene(
        "--gfx", audit.scene_env(environment, clean=True),
        width=WIDTH, height=HEIGHT, frames=WATER_RECOVERY + 2,
        timeout=180, check=True, clean=True, extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (run / (tag + ".log")).write_text(log)
    routes = {}
    for frame, route, _fresh, _age in WATER_RE.findall(log):
        routes.setdefault(int(frame), set()).add(route)
    wraps = [(int(texture), int(s), int(t))
             for texture, s, t in WRAP_RE.findall(log)]
    return routes, wraps


def skybox_failure_run(run):
    document = water_document()
    document["state"].update({"ENABLE_SKYBOX": True})
    document["sky"].update({
        "visibleImageSky": True,
        "skyboxPath": "texture/skybox/missing_gate_asset.png",
    })
    preset = run / "skybox_failure.json"
    preset.write_text(json.dumps(document))
    environment = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_NO_SETTINGS_SAVE": "1",
        "GX_T_SKY_IDENTITY_TRACE": "1",
    }
    result = audit.run_scene(
        "--gfx", audit.scene_env(environment, clean=True),
        width=320, height=240, frames=8, timeout=120, check=True,
        extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (run / "skybox_failure.log").write_text(log)
    attempts = log.count("TEXTURE: skybox load failed")
    if attempts != 1:
        raise RuntimeError(
            f"failed skybox was attempted {attempts} times, expected 1")
    return attempts


def fog_run(run, tag, extra=None):
    environment = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_FOG": "1",
        "GX_FOG_DENSITY": "0.02",
        "GX_T_SSR": "1",
        "GX_T_ENVAMBIENT": "1",
        "GX_T_FOG_LUT_TRACE": "1",
        "GX_T_FOG_GEN_TRACE": "1",
        "GX_T_FOG_VIEW_EDIT_FRAME": str(FOG_FRAME),
        "GX_T_BLOOM": "0",
        "GX_T_TAA": "0",
        "GX_T_SSAO": "0",
    }
    environment.update(extra or {})
    result = audit.run_scene(
        "--showcase-minimal", audit.scene_env(environment, clean=True),
        width=640, height=480, frames=FOG_RECOVERY + 2,
        timeout=240, check=True, clean=True)
    log = audit.strip_ansi(result.stdout or "")
    (run / (tag + ".log")).write_text(log)
    fresh = {int(frame): int(value)
             for frame, value in FOG_FRESH_RE.findall(log)}
    produced = {int(frame): int(value)
                for frame, value in FOG_PRODUCED_RE.findall(log)}
    accepts = {}
    for frame, accepted in FOG_ACCEPT_RE.findall(log):
        accepts.setdefault(int(frame), []).append(int(accepted))
    gen = {int(frame): int(accepted)
           for frame, accepted in FOG_GEN_RE.findall(log)}
    return fresh, produced, accepts, gen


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
            current, current_wrap = water_run(run, "water_current")
            legacy, legacy_wrap = water_run(run, "water_legacy", legacy=True)
            static, static_wrap = water_run(run, "water_static", edit=False)
            fog_fresh, fog_produced, fog_accepts, fog_gen = fog_run(
                run, "fog_current")
            skybox_attempts = skybox_failure_run(run)
        fog_reject_fresh, fog_reject_produced, fog_reject_accepts, \
            fog_reject_gen = fog_run(
                run, "fog_reject",
                {"GX_T_FOG_LUT_DRAW_REJECT": str(FOG_FRAME)})
        fog_two_fresh, fog_two_produced, fog_two_accepts, fog_two_gen = fog_run(
            run, "fog_two_view",
            {"GX_T_FOG_LUT_SECOND_VIEW_REJECT": str(FOG_FRAME)})
        fog_gen_reject_fresh, fog_gen_reject_produced, \
            fog_gen_reject_accepts, fog_gen_reject_gen = fog_run(
                run, "fog_gen_reject",
                {"GX_T_FOG_GEN_DRAW_REJECT_FRAME": str(FOG_FRAME)})
        fog_gen_glfail_fresh, fog_gen_glfail_produced, \
            fog_gen_glfail_accepts, fog_gen_glfail_gen = fog_run(
                run, "fog_gen_glfail",
                {"GX_T_FOG_GEN_GL_FAIL_FRAME": str(FOG_FRAME)})
        sky_reject_fresh, sky_reject_produced, sky_reject_accepts, \
            sky_reject_gen = fog_run(
                run, "sky_lut_reject",
                {"GX_T_SKY_LUT_DRAW_REJECT": str(FOG_FRAME)})
        fog_interface_fresh, fog_interface_produced, \
            fog_interface_accepts, fog_interface_gen = fog_run(
                run, "fog_interface",
                {"GX_T_SHADER_FORCE_RELOAD": "gfx_fog_vol_gen.frag",
                 "GX_T_SHADER_INTERFACE_OMIT": "lutMode"})
        fog_interface_log = (run / "fog_interface.log").read_text()

        if not current_wrap or not legacy_wrap or not static_wrap:
            raise RuntimeError("equirect wrap trace missing")
        for wraps in (current_wrap, legacy_wrap, static_wrap):
            if any(s != 10497 or t != 33071 for _tex, s, t in wraps):
                raise RuntimeError(f"equirect wrap not repeat/clamp: {wraps}")
        if not current.get(WATER_FRAME) or "lut" in current[WATER_FRAME]:
            raise RuntimeError(
                f"sky edit did not reject the age-one LUT: {current}")
        if legacy.get(WATER_FRAME) != {"lut"}:
            raise RuntimeError(
                f"legacy token did not accept the age-one LUT: {legacy}")
        if static.get(WATER_FRAME) != {"lut"}:
            raise RuntimeError(f"static LUT freshness changed: {static}")
        if "lut" not in current.get(WATER_RECOVERY, set()):
            raise RuntimeError(
                f"sky LUT did not recover after production: {current}")

        if fog_fresh.get(FOG_FRAME) != 0:
            raise RuntimeError(
                f"fog LUT accepted a stale view: {fog_fresh}")
        if fog_fresh.get(FOG_RECOVERY) != 1:
            raise RuntimeError(
                f"fog LUT did not recover after production: {fog_fresh}")
        if fog_produced.get(FOG_FRAME) != 1:
            raise RuntimeError(
                f"fog LUT producer did not publish current view: {fog_produced}")
        if fog_accepts.get(FOG_FRAME) != [1]:
            raise RuntimeError(
                f"fog LUT normal production not accepted: {fog_accepts}")
        if fog_reject_accepts.get(FOG_FRAME) != [0]:
            raise RuntimeError(
                f"fog LUT reject not observed: {fog_reject_accepts}")
        if fog_reject_fresh.get(FOG_FRAME) != 0:
            raise RuntimeError(
                f"fog LUT reject left a fresh tuple: {fog_reject_fresh}")
        if fog_reject_produced.get(FOG_FRAME) != 0:
            raise RuntimeError(
                f"fog LUT reject left current=1: {fog_reject_produced}")
        if fog_reject_fresh.get(FOG_RECOVERY) != 1:
            raise RuntimeError(
                f"fog LUT did not recover after reject: {fog_reject_fresh}")
        if fog_two_accepts.get(FOG_FRAME) != [1, 0]:
            raise RuntimeError(
                f"fog second-view reject not observed: {fog_two_accepts}")
        if fog_two_fresh.get(FOG_FRAME) != 0:
            raise RuntimeError(
                f"first fog view authorized a rejected second: {fog_two_fresh}")
        if fog_two_produced.get(FOG_FRAME) != 0:
            raise RuntimeError(
                f"first fog view left current=1 after reject: {fog_two_produced}")
        if fog_two_fresh.get(FOG_RECOVERY) != 1:
            raise RuntimeError(
                f"fog LUT did not recover after second-view reject: "
                f"{fog_two_fresh}")
        if fog_gen.get(FOG_FRAME) != 1:
            raise RuntimeError(
                f"main fog generation was not accepted: {fog_gen}")
        if fog_reject_gen.get(FOG_FRAME) != 1:
            raise RuntimeError(
                f"LUT reject changed main fog generation: "
                f"{fog_reject_gen}")
        if fog_gen_reject_gen.get(FOG_FRAME) != 0:
            raise RuntimeError(
                f"main fog rejected generation was still published: "
                f"{fog_gen_reject_gen}")
        if fog_gen_reject_gen.get(FOG_RECOVERY) != 1:
            raise RuntimeError(
                f"main fog generation did not recover after reject: "
                f"{fog_gen_reject_gen}")
        if fog_gen_glfail_gen.get(FOG_FRAME) != 0:
            raise RuntimeError(
                f"main fog accepted a GL-error generation: "
                f"{fog_gen_glfail_gen}")
        if fog_gen_glfail_gen.get(FOG_RECOVERY) != 1:
            raise RuntimeError(
                f"main fog generation did not recover after a GL error: "
                f"{fog_gen_glfail_gen}")
        #ai: GX-I133 F01 — a rejected sky base must not publish a fog LUT,
        #    while the independent main fog pass still succeeds.
        if sky_reject_fresh.get(FOG_FRAME, 0) != 0:
            raise RuntimeError(
                f"rejected sky base left a fresh fog LUT: {sky_reject_fresh}")
        if sky_reject_produced.get(FOG_FRAME, 0) != 0:
            raise RuntimeError(
                f"rejected sky base published a current fog LUT: "
                f"{sky_reject_produced}")
        if sky_reject_accepts.get(FOG_FRAME):
            raise RuntimeError(
                f"rejected sky base reached LUT production: "
                f"{sky_reject_accepts}")
        if sky_reject_gen.get(FOG_FRAME) != 1:
            raise RuntimeError(
                f"rejected sky base changed main fog generation: "
                f"{sky_reject_gen}")
        if sky_reject_fresh.get(FOG_RECOVERY) != 1:
            raise RuntimeError(
                f"fog LUT did not recover after sky reject: "
                f"{sky_reject_fresh}")
        #ai: GX-I133 F03 — a candidate missing an essential gen uniform must
        #    keep the live program; the current generation still succeeds.
        if ("GFX_SHADER_INTERFACE: rejected" not in fog_interface_log
                or "gfx_fog_vol_gen.frag" not in fog_interface_log):
            raise RuntimeError("fog interface reject trace missing")
        if fog_interface_gen.get(FOG_FRAME) != 1:
            raise RuntimeError(
                f"fog interface reject stopped generation: "
                f"{fog_interface_gen}")
        if fog_interface_gen.get(FOG_RECOVERY) != 1:
            raise RuntimeError(
                f"fog interface reject did not recover: "
                f"{fog_interface_gen}")

        print("SKY_FOG_FRESHNESS_CHECK: PASS "
              f"wrap=repeat/clamp "
              f"sky={sorted(current[WATER_FRAME])}->"
              f"{sorted(current[WATER_RECOVERY])} "
              f"legacy={sorted(legacy[WATER_FRAME])} "
              f"fog={fog_fresh[FOG_FRAME]}->{fog_fresh[FOG_RECOVERY]} "
              f"reject={fog_reject_fresh[FOG_FRAME]}->"
              f"{fog_reject_fresh[FOG_RECOVERY]} "
              f"gen={fog_gen.get(FOG_FRAME)}->"
              f"{fog_gen_reject_gen.get(FOG_FRAME)} "
              f"glfail={fog_gen_glfail_gen.get(FOG_FRAME)}->"
              f"{fog_gen_glfail_gen.get(FOG_RECOVERY)} "
              f"sky_reject={sky_reject_fresh.get(FOG_FRAME, 0)}->"
              f"{sky_reject_fresh.get(FOG_RECOVERY)} "
              f"interface={fog_interface_gen.get(FOG_FRAME)}->"
              f"{fog_interface_gen.get(FOG_RECOVERY)} "
              f"skybox_attempts={skybox_attempts}")
        return 0
    except (OSError, RuntimeError, ValueError) as error:
        print(f"SKY_FOG_FRESHNESS_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
