#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I112 C1 focused GPU witness. The color fixture must darken when the
#   opt-in glTF sRGB decode is enabled; the same-byte normal-map fixture must
#   stay byte-identical and emit no decode record. Scene-linear HDR dumps keep
#   the test independent of the display transform.

import json
import re
import struct
import sys
import tempfile
from pathlib import Path

import numpy as np

import audit_common as audit
from gfx_authoring_check import label_fixture
from glb_material_maps_check import fixture


ROOT = audit.ROOT
OUT = Path("/tmp/opencode/gfx_color_decode")
WIDTH = 800
HEIGHT = 600
FRAME = 29
DECODE_RE = re.compile(r"GLTF_COLOR_DECODE: map=(\w+) src=(\d+) dst=(\d+)")


def preset_for(model, decode, normal_only):
    preset = label_fixture()
    preset['sky'].update(color=[255, 255, 255, 255], strength=1.0)
    preset['state'].update(
        ENABLE_SHADOWS=False,
        ENABLE_LIGHTING_AMBIENT=True,
        ENABLE_LIGHTING_DIFFUSE=True,
        ENABLE_LIGHTING_SPECULAR=False,
        ENABLE_MAP_ALBEDO=not normal_only,
        ENABLE_MAP_NORMAL=normal_only,
        shaderQuality=1,
    )
    preset['sun'] = {
        'dir': [0, 0, 1],
        'color': [255, 255, 255, 255],
        'brightness': 2.0,
        'diffuseFactor': 1.0,
        'specularFactor': 0.0,
    }
    preset['camera'] = {
        'position': [0, 0, -8],
        'target': [0, 0, 0],
        'up': [0, 1, 0],
        'fovy': 45,
        'projection': 0,
    }
    params = {
        'pos': [0, 0, 0],
        'scale': [1, 1, 1],
        'textVisible': False,
        'usePBR': True,
        'hasAlbedoMap': not normal_only,
        'hasNormalMap': normal_only,
        'albedoTint': [255, 255, 255, 255],
        'specularColor': [0, 0, 0, 255] if not normal_only
            else [255, 255, 255, 255],
        'gltfColorDecode': decode,
    }
    preset['models'] = [{'path': str(model), 'params': params}]
    preset['textures'] = []
    return preset


def render(model, decode, normal_only, tag, folder):
    folder.mkdir(parents=True, exist_ok=True)
    source = folder / "input.json"
    source.write_text(json.dumps(preset_for(model, decode, normal_only)))
    dump = folder / "hdr.bin"
    environment = audit.scene_env({
        "GX_GFX_PRESET_LOAD": str(source),
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_HDRDUMP": "1",
        "GX_HDRDUMP_FRAME": str(FRAME),
        "GX_HDRDUMP_PATH": str(dump),
    }, clean=True)
    result = audit.run_scene(
        "--gfx", environment, width=WIDTH, height=HEIGHT, frames=FRAME + 1,
        fps=None, extra_args=("--gfx-editor",), check=True)
    log = audit.strip_ansi(result.stdout or "")
    data = dump.read_bytes()
    if data[:8] != b"GXHDR1\0\0":
        raise RuntimeError(f"{tag}: missing GXHDR1 dump")
    width, height, channels = struct.unpack_from("<III", data, 8)
    if (width, height, channels) != (WIDTH, HEIGHT, 4):
        raise RuntimeError(f"{tag}: dump header {width}x{height}x{channels}")
    rgba = np.frombuffer(data, "<f4", offset=20).reshape(
        HEIGHT, WIDTH, 4)
    if not np.isfinite(rgba).all():
        raise RuntimeError(f"{tag}: non-finite HDR pixels")
    decoded = [(match.group(1), int(match.group(2)))
               for match in DECODE_RE.finditer(log)]
    return rgba, decoded, log


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    failures = []
    with tempfile.TemporaryDirectory(prefix="gfx_color_decode_",
                                     dir="/tmp/opencode") as temporary:
        work = Path(temporary)
        color_model = work / "color.glb"
        data_model = work / "data.glb"
        fixture(color_model, albedo_gray=(128, 128, 128))
        fixture(data_model, surface_case='normal')
        color_off, color_off_decoded, _ = render(
            color_model, False, False, "color_off", work)
        color_on, color_on_decoded, _ = render(
            color_model, True, False, "color_on", work)
        color_repeat, color_repeat_decoded, _ = render(
            color_model, True, False, "color_on_repeat", work)
        data_off, data_off_decoded, _ = render(
            data_model, False, True, "data_off", work)
        data_on, data_on_decoded, _ = render(
            data_model, True, True, "data_on", work)
        data_repeat, data_repeat_decoded, _ = render(
            data_model, True, True, "data_on_repeat", work)

    color_delta = np.abs(color_on[..., :3] - color_off[..., :3])
    color_mean = float(color_delta.mean())
    color_changed = float((color_delta.max(axis=2) > 1.0e-5).mean())
    color_off_mean = float(np.mean(color_off[..., :3]))
    color_on_mean = float(np.mean(color_on[..., :3]))
    data_delta = np.abs(data_on[..., :3] - data_off[..., :3])
    data_max = float(data_delta.max())

    report = {
        "color_mean_abs_delta": color_mean,
        "color_changed_fraction": color_changed,
        "color_off_mean": color_off_mean,
        "color_on_mean": color_on_mean,
        "data_max_abs_delta": data_max,
        "color_off_decoded": color_off_decoded,
        "color_on_decoded": color_on_decoded,
        "data_off_decoded": data_off_decoded,
        "data_on_decoded": data_on_decoded,
        "color_repeat_exact": bool(np.array_equal(color_on, color_repeat)),
        "data_repeat_exact": bool(np.array_equal(data_on, data_repeat)),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n")

    if color_mean < 0.002 or color_changed < 0.01:
        failures.append(
            f"color decode produced no measurable change ({color_mean:.6f}, "
            f"{color_changed:.4f})")
    if color_on_mean >= color_off_mean:
        failures.append(
            f"color decode did not darken the mid-gray fixture "
            f"({color_off_mean:.6f} -> {color_on_mean:.6f})")
    if len(color_off_decoded) != 0:
        failures.append(
            f"decode-off color arm decoded {color_off_decoded}")
    if len(color_on_decoded) != 3 or any(
            role != "ALBEDO" for role, _ in color_on_decoded):
        failures.append(
            f"color arm decoded wrong maps: {color_on_decoded}")
    if len(data_off_decoded) != 0:
        failures.append(f"decode-off data arm decoded {data_off_decoded}")
    if len(data_on_decoded) != 0:
        failures.append(f"data arm decoded color maps: {data_on_decoded}")
    if data_max > 1.0e-6:
        failures.append(
            f"data-only fixture changed with color decode (max {data_max})")
    if not np.array_equal(color_on, color_repeat):
        failures.append("color decode repeat is not deterministic")
    if not np.array_equal(data_on, data_repeat):
        failures.append("data-only repeat is not deterministic")
    if color_repeat_decoded != color_on_decoded:
        failures.append("color decode repeat selected different maps")
    if data_repeat_decoded != data_on_decoded:
        failures.append("data-only repeat selected different maps")

    print("GLTF_COLOR_DECODE: color mean=%.6f changed=%.4f "
          "scene mean %.6f -> %.6f" % (
              color_mean, color_changed, color_off_mean, color_on_mean))
    print("GLTF_COLOR_DECODE: data max=%.9f decoded=%d" % (
        data_max, len(data_on_decoded)))
    if failures:
        for failure in failures:
            print("  FAIL " + failure)
        print("GFX_COLOR_DECODE_CHECK: FAIL")
        return 1
    print("GFX_COLOR_DECODE_CHECK: PASS — glTF color decodes; data maps stay raw")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError) as error:
        print("GFX_COLOR_DECODE_CHECK: FAIL — %s" % error)
        sys.exit(1)
