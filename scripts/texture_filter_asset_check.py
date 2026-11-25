#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I166 — anisotropic 2D asset filter runtime witness. The rendered
#   min/mag must be linear after the RHI path; raylib's 2D anisotropic branch
#   set only the anisotropy limit and left the loader's nearest sampler.
"""Check anisotropic asset filtering publishes linear min/mag."""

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
FILTER_RE = re.compile(
    r"TEXTURE_FILTER: path=(\S+) id=(\d+) filter=(\d+) "
    r"min=(\d+) mag=(\d+) aniso=(\d+)")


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


def capture(run, tag, filter_mode):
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
    result = audit.run_scene(
        "--gfx", audit.scene_env(environment, clean=True), binary=BIN,
        width=WIDTH, height=HEIGHT, frames=FRAME + 1, shot_frame=FRAME,
        timeout=240, check=True, extra_args=("--gfx-editor",), clean=True)
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    if "Preset loaded" not in log:
        raise RuntimeError(f"{tag}: preset did not load")
    rows = [match for match in FILTER_RE.findall(log)
            if match[0].endswith("decorative_glass_color.png")]
    if not rows:
        raise RuntimeError(f"{tag}: asset filter trace missing")
    path, texture_id, filter_value, minimum, maximum, anisotropy = rows[-1]
    return {
        "path": path,
        "id": int(texture_id),
        "filter": int(filter_value),
        "min": int(minimum),
        "mag": int(maximum),
        "aniso": int(anisotropy),
    }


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

    print("TEXTURE_FILTER_ASSET_CHECK: PASS "
          f"aniso=filter{anisotropic['filter']}/"
          f"min{anisotropic['min']}/mag{anisotropic['mag']}/"
          f"limit{anisotropic['aniso']} "
          f"trilinear=min{trilinear['min']}/mag{trilinear['mag']} "
          "repeat=exact")
    return 0


if __name__ == "__main__":
    sys.exit(main())
