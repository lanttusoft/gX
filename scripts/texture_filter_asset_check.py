#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I166/GX-I171 — anisotropic 2D asset filter runtime witness. The
#   rendered min/mag must be linear after the RHI path; raylib's 2D anisotropic
#   branch set only the anisotropy limit and left the loader's nearest sampler.
#   The transition arm replays filter/bias steps on the same live objects so a
#   downgrade also clears the anisotropy limit and a bias-only change reaches
#   loaded render targets.
"""Check anisotropic asset filtering and same-object sampler transitions."""

import argparse
import json
from pathlib import Path
import re
import sys
import tempfile

import audit_common as audit


ROOT = audit.ROOT
BIN = audit.BIN
OUT = audit.SCRATCH / "texture_filter_asset_check"
PRESET = ROOT / "resources/tools/gfx_editor.json"
TEXTURE = "resources/texture/test/decorative_glass_color.png"
WIDTH = 640
HEIGHT = 480
FRAME = 8
GL_LINEAR = 9729
GL_LINEAR_MIPMAP_LINEAR = 9987
GL_NEAREST = 9728
FILTER_RE = re.compile(
    r"TEXTURE_FILTER: path=(\S+) id=(\d+) frame=(\d+) filter=(\d+) "
    r"min=(\d+) mag=(\d+) aniso=(\d+) bias=(-?\d+\.\d+)")
RT_RE = re.compile(
    r"RT_FILTER: rt=(\S+) frame=(\d+) id=(\d+) filter=(\d+) "
    r"min=(\d+) mag=(\d+) aniso=(\d+) bias=(-?\d+\.\d+)")
STEP_RE = re.compile(r"TEXTURE_FILTER_STEP: filter=(\d+) at=(\d+)")
BIAS_STEP_RE = re.compile(r"TEXTURE_BIAS_STEP: bias=(-?\d+\.\d+) at=(\d+)")


def fixture(filter_mode):
    data = json.loads(PRESET.read_text())
    data["textures"] = [{"path": TEXTURE}]
    data["state"].update({
        "textureFilter": filter_mode,
        "qualityPreset": 3 if filter_mode == 5 else 1,
        "shaderQuality": 2,
        "ENABLE_SSR": False,
        "ENABLE_REFLECTIONS": False,
        "ENABLE_BLOOM": False,
        "ENABLE_TAA": False,
        "ENABLE_FOG": False,
        "ENABLE_SSAO": False,
        "ENABLE_SHADOWS": False,
        "ENABLE_POINT_SHADOWS": False,
    })
    model = data["models"][0]
    model["textureID"][0] = 0
    model["texturePurpose"][0] = 0
    model["params"]["useTextures"] = True
    model["params"]["hasAlbedoMap"] = True
    model["params"]["albedoMapScale"] = [10.0, 10.0]
    return data


def render(run, tag, filter_mode, extra_env=None, frames=FRAME + 1,
           shot_frame=FRAME):
    directory = run / tag
    directory.mkdir()
    preset = run / (tag + ".json")
    preset.write_text(json.dumps(fixture(filter_mode)))
    environment = {
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_GL43_CONTEXT": "1",
        "GX_T_TEXTURE_FILTER_TRACE": "1",
        "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
        "GX_T_BLOOM": "0",
        "GX_T_TAA": "0",
        "GX_T_FOG": "0",
        "GX_T_SSAO": "0",
        "GX_T_SHADOWS": "0",
        "GX_T_POINT_SHADOWS": "0",
    }
    if extra_env:
        environment.update(extra_env)
    result = audit.run_scene(
        "--gfx", audit.scene_env(environment, clean=True), binary=BIN,
        width=WIDTH, height=HEIGHT, frames=frames, shot_frame=shot_frame,
        timeout=300, check=True, extra_args=("--gfx-editor",), clean=True)
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    if "Preset loaded" not in log:
        raise RuntimeError(f"{tag}: preset did not load")
    return log


def capture(run, tag, filter_mode):
    log = render(run, tag, filter_mode)
    rows = [match for match in FILTER_RE.findall(log)
            if match[0].endswith("decorative_glass_color.png")]
    if not rows:
        raise RuntimeError(f"{tag}: asset filter trace missing")
    path, texture_id, frame, filter_value, minimum, maximum, anisotropy, bias = rows[-1]
    return {
        "path": path,
        "id": int(texture_id),
        "frame": int(frame),
        "filter": int(filter_value),
        "min": int(minimum),
        "mag": int(maximum),
        "aniso": int(anisotropy),
        "bias": float(bias),
    }


def transition_capture(run):
    log = render(
        run, "transitions", 5,
        extra_env={
            "GX_T_TEXTURE_FILTER_STEPS": "5@4,2@6,0@8,5@10",
            "GX_T_TEXTURE_FILTER_BIAS_STEPS": "0.5@12,-0.5@14",
        },
        frames=18, shot_frame=17)
    asset_rows = [match for match in FILTER_RE.findall(log)
                  if match[0].endswith("decorative_glass_color.png")]
    rt_rows = [match for match in RT_RE.findall(log)
               if match[0] == "bloom.scene"]
    filter_steps = [(int(value), int(at))
                    for value, at in STEP_RE.findall(log)]
    bias_steps = [(float(value), int(at))
                  for value, at in BIAS_STEP_RE.findall(log)]
    if len(filter_steps) != 4:
        raise RuntimeError(
            f"transitions: expected 4 filter steps, got {filter_steps}")
    if len(bias_steps) != 2:
        raise RuntimeError(
            f"transitions: expected 2 bias steps, got {bias_steps}")
    if not rt_rows:
        raise RuntimeError("transitions: no render-target filter trace")

    transitions = []
    for expected_filter, at in filter_steps:
        candidates = [row for row in asset_rows
                      if at <= int(row[2]) <= at + 1
                      and int(row[3]) == expected_filter]
        if not candidates:
            raise RuntimeError(
                f"transitions: filter {expected_filter} at frame {at} "
                "has no asset trace")
        row = candidates[0]
        transitions.append({
            "filter": int(row[3]),
            "min": int(row[4]),
            "mag": int(row[5]),
            "aniso": int(row[6]),
            "frame": int(row[2]),
            "id": int(row[1]),
        })

    bias_transitions = []
    for expected_bias, at in bias_steps:
        candidates = [row for row in rt_rows
                      if at <= int(row[1]) <= at + 1
                      and abs(float(row[7]) - expected_bias) < 0.0001]
        if not candidates:
            raise RuntimeError(
                f"transitions: bias {expected_bias} at frame {at} "
                "did not replay to the render target")
        row = candidates[0]
        bias_transitions.append({
            "bias": float(row[7]),
            "filter": int(row[3]),
            "aniso": int(row[6]),
            "frame": int(row[1]),
        })

    return transitions, bias_transitions


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.out
    OUT.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=OUT))

    anisotropic = capture(run, "anisotropic", 5)
    repeat = capture(run, "anisotropic_repeat", 5)
    trilinear = capture(run, "trilinear", 2)
    transitions, bias_transitions = transition_capture(run)

    if anisotropic["filter"] != 5:
        raise RuntimeError(
            f"anisotropic filter id {anisotropic['filter']} != 5")
    if anisotropic["min"] not in (GL_LINEAR, GL_LINEAR_MIPMAP_LINEAR):
        raise RuntimeError(
            f"anisotropic min filter {anisotropic['min']} is not linear")
    if anisotropic["mag"] != GL_LINEAR:
        raise RuntimeError(
            f"anisotropic mag filter {anisotropic['mag']} is not linear")
    if anisotropic["aniso"] != 16:
        raise RuntimeError(
            f"anisotropic limit {anisotropic['aniso']} != 16")
    if anisotropic != repeat:
        raise RuntimeError("anisotropic filter trace is not deterministic")
    if trilinear["filter"] != 2:
        raise RuntimeError(f"trilinear filter id {trilinear['filter']} != 2")
    if trilinear["min"] not in (GL_LINEAR, GL_LINEAR_MIPMAP_LINEAR) \
            or trilinear["mag"] != GL_LINEAR:
        raise RuntimeError(
            f"trilinear min/mag {trilinear['min']}/{trilinear['mag']} "
            "is not linear")

    linear = (GL_LINEAR, GL_LINEAR_MIPMAP_LINEAR)
    expected = [
        (5, linear, (GL_LINEAR,), 16),
        (2, linear, (GL_LINEAR,), 1),
        (0, (GL_NEAREST,), (GL_NEAREST,), 1),
        (5, linear, (GL_LINEAR,), 16),
    ]
    for (want_filter, want_min, want_mag, want_aniso), got in zip(
            expected, transitions):
        if (got["filter"] != want_filter
                or got["min"] not in want_min
                or got["mag"] not in want_mag
                or got["aniso"] != want_aniso):
            raise RuntimeError(
                "transitions: expected filter/min/mag/aniso "
                f"{want_filter}/{want_min}/{want_mag}/{want_aniso}, "
                f"got {got['filter']}/{got['min']}/{got['mag']}/"
                f"{got['aniso']} at frame {got['frame']}")
    ids = {row["id"] for row in transitions}
    if len(ids) != 1:
        raise RuntimeError(f"transitions: object changed across steps: {ids}")

    for want_bias, got in zip((0.5, -0.5), bias_transitions):
        if abs(got["bias"] - want_bias) > 0.0001:
            raise RuntimeError(
                f"transitions: render-target bias {got['bias']} != "
                f"{want_bias} at frame {got['frame']}")
        if got["filter"] != 5 or got["aniso"] != 16:
            raise RuntimeError(
                "transitions: bias-only replay changed filter/aniso to "
                f"{got['filter']}/{got['aniso']}")

    print("TEXTURE_FILTER_ASSET_CHECK: PASS "
          f"aniso=filter{anisotropic['filter']}/"
          f"min{anisotropic['min']}/mag{anisotropic['mag']}/"
          f"limit{anisotropic['aniso']} "
          f"trilinear=min{trilinear['min']}/mag{trilinear['mag']} "
          "transitions=5/16->2/1->0/1->5/16 "
          "bias-replay=0.5,-0.5 repeat=exact")
    return 0


if __name__ == "__main__":
    sys.exit(main())
