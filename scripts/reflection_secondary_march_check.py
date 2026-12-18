#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I201 secondary-march provenance witness. The shipped SSR path takes one
#   primary screen-space hit plus one optional secondary march. The secondary
#   sample must come from the pre-SSR scene color, not the resolved SSR target,
#   and an off-screen marker must not be reconstructed. Bounce-0 and
#   marker-off-screen are controls.
"""Check the secondary SSR march and its pre-SSR color provenance."""

import argparse
import copy
import json
import struct
import sys
from pathlib import Path

import numpy as np

import audit_common as audit


OUT = audit.SCRATCH / "reflection_secondary_march_check"
WIDTH = 640
HEIGHT = 480
FRAME = 30
MIN_BOUNCE_PIXELS = 10000
#ai: GX-I209 P1-5 — the corrected incoming-segment direction has a smaller
#    but valid screen-space secondary set; measured 691 hits, 631 changed,
#    72 red and 629 provenance pixels. Keep margin and pin the legacy A/B.
MIN_SECONDARY_HITS = 500
MIN_CHANGED_PIXELS = 500
MIN_CHANGED_MEAN = 0.05
MIN_RED_PIXELS = 50
MAX_RED_CONTROL = 10
MIN_PROVENANCE_PIXELS = 500
MAX_PRE_MEDIAN = 0.01
MIN_SSR_MEDIAN = 0.10
MIN_PRE_CLOSER = 0.99
BIN = audit.BIN


def rgb(value):
    return [int(value[0]), int(value[1]), int(value[2]), 255]


def fixture(marker_visible=True):
    source = json.loads(
        (audit.ROOT / "resources/tools/axis_mirrors_ssr.json").read_text())
    floor = copy.deepcopy(source["models"][1])
    floor["params"].update({
        "pos": [0.0, 0.0, 0.0],
        "scale": [40.0, 40.0, 40.0],
        "rotation": [0.0, 0.0, 0.0],
        "planarReflection": False,
        "receiveSSR": True,
        "enableReflections": False,
        "usePBR": True,
        "metalness": 1.0,
        "roughness": 0.02,
        "albedo": 1.0,
        "albedoTint": rgb((255, 255, 255)),
        "emissiveColor": rgb((0, 0, 0)),
        "emissiveFactor": 0.0,
    })
    sphere = copy.deepcopy(source["models"][6])
    sphere["params"].update({
        "pos": [0.0, 1.5, 0.0],
        "scale": [1.5, 1.5, 1.5],
        "rotation": [0.0, 0.0, 0.0],
        "usePBR": True,
        "metalness": 1.0,
        "roughness": 0.02,
        "albedo": 1.0,
        "albedoTint": rgb((200, 200, 200)),
        "emissiveColor": rgb((0, 0, 0)),
        "emissiveFactor": 0.0,
        "receiveSSR": True,
        "enableReflections": False,
        "planarReflection": False,
        "nonPlanarReflection": False,
    })
    metal = copy.deepcopy(source["models"][5])
    metal["path"] = "resources/model/primitive/cube.glb"
    metal["useTextures"] = False
    metal["params"].update({
        "pos": [0.0, 1.5, 4.0],
        "scale": [2.0, 2.0, 2.0],
        "rotation": [0.0, 0.0, 0.0],
        "usePBR": True,
        "metalness": 1.0,
        "roughness": 0.02,
        "albedo": 1.0,
        "albedoTint": rgb((180, 180, 180)),
        "emissiveColor": rgb((0, 0, 0)),
        "emissiveFactor": 0.0,
        "receiveSSR": True,
        "enableReflections": False,
        "planarReflection": False,
        "nonPlanarReflection": False,
    })
    marker = copy.deepcopy(source["models"][5])
    marker["path"] = "resources/model/primitive/cube.glb"
    marker["useTextures"] = False
    marker["params"].update({
        "pos": [1.2 if marker_visible else 20.0, 1.5, 2.0],
        "scale": [1.0, 1.0, 1.0],
        "rotation": [0.0, 0.0, 0.0],
        "usePBR": False,
        "metalness": 0.0,
        "roughness": 1.0,
        "albedo": 1.0,
        "albedoTint": rgb((255, 0, 0)),
        "emissiveColor": rgb((255, 0, 0)),
        "emissiveFactor": 8.0,
        "receiveSSR": False,
        "enableReflections": False,
        "planarReflection": False,
        "nonPlanarReflection": False,
    })
    data = copy.deepcopy(source)
    data["name"] = "SSR secondary-march lab"
    data["description"] = (
        "A metal floor reflects a metal cube and a red marker. The secondary "
        "march must sample the pre-SSR scene and must not reconstruct the "
        "off-screen marker.")
    data["state"].update({
        "ENABLE_SSR": True,
        "SSR_HDR": True,
        "ENABLE_PLANAR_REFLECTIONS": False,
        "ENABLE_REFLECTIONS": False,
        "ENABLE_ENV_AMBIENT": False,
        "ENABLE_TAA": False,
        "ENABLE_BLOOM": False,
        "ENABLE_FOG": False,
        "ENABLE_SHADOWS": False,
        "ENABLE_POINT_SHADOWS": False,
        "ENABLE_SSAO": False,
        "ENABLE_VOLUME_FOG": False,
        "ENABLE_GODRAYS": False,
        "ENABLE_LENS_FLARE": False,
        "ENABLE_DIFFRACTION": False,
        "ENABLE_MOTION_BLUR": False,
        "ENABLE_DOF": False,
        "ENABLE_FXAA": False,
        "msaaLevel": 0,
    })
    data["ssr"].update({
        "resolutionDivisor": 1,
        "maxBounces": 1,
    })
    camera = {
        "position": [0.0, 3.0, -8.0],
        "target": [0.0, 1.5, 0.0],
        "up": [0.0, 1.0, 0.0],
        "fovy": 45.0,
        "projection": 0,
    }
    data["camera"] = camera
    data["cameras"] = [{"name": "Camera 1", "description": "", "view": camera}]
    data["models"] = [floor, sphere, metal, marker]
    data["lights"] = []
    data["textures"] = []
    return data


def read_rt(path):
    data = path.read_bytes()
    if len(data) < 20 or data[:8] != b"GXRTF32\0":
        raise RuntimeError(f"{path}: invalid RT dump header")
    width, height, channels = struct.unpack_from("<III", data, 8)
    values = np.frombuffer(data, dtype="<f4", offset=20)
    if width == 0 or height == 0 or channels != 4 \
            or values.size != width * height * channels:
        raise RuntimeError(f"{path}: invalid RT dump dimensions")
    pixels = values.reshape((height, width, channels))
    if not np.isfinite(pixels).all():
        raise RuntimeError(f"{path}: non-finite RT payload")
    return pixels


def read_hdr(path):
    data = path.read_bytes()
    if len(data) < 20 or data[:8] != b"GXHDR1\0\0":
        raise RuntimeError(f"{path}: invalid HDR dump header")
    width, height, channels = struct.unpack_from("<III", data, 8)
    values = np.frombuffer(data, dtype="<f4", offset=20)
    if (width, height, channels) != (WIDTH, HEIGHT, 4) \
            or values.size != width * height * channels:
        raise RuntimeError(f"{path}: invalid HDR dump dimensions")
    pixels = values.reshape((height, width, channels))
    if not np.isfinite(pixels).all():
        raise RuntimeError(f"{path}: non-finite HDR payload")
    return pixels


def capture(run, tag, *, bounces, debug=None, hdr=None, marker_visible=True,
            legacy=False):
    directory = run / tag
    directory.mkdir()
    preset = run / (tag + ".json")
    preset.write_text(json.dumps(fixture(marker_visible)))
    environment = {
        "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
        "GX_NO_AE": "1",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_EDITOR_DEFAULT_SCENE": "0",
        "GX_T_SSRENV": "0",
        "GX_T_SSR_RES": "1",
        "GX_SSR_BOUNCES": str(bounces),
        "GX_RT_VIEW": "ssr",
        "GX_RT_DUMP_DIR": str(directory),
        "GX_RT_DUMP_FRAME": str(FRAME),
    }
    if legacy:
        environment["GX_T_SSR_SECONDARY_LEGACY"] = "1"
    if debug is not None:
        environment["GX_T_SSRDEBUG"] = str(debug)
    if hdr is not None:
        environment.update({
            "GX_T_HDRDUMP": "1",
            "GX_HDRDUMP_FRAME": str(FRAME),
            "GX_HDRDUMP_PATH": str(directory / "hdr.bin"),
        })
        if hdr == "ssr":
            environment["GX_HDRDUMP_RT"] = "ssr"
    result = audit.run_scene(
        "--gfx", audit.scene_env(environment, clean=True), binary=BIN,
        width=WIDTH, height=HEIGHT, frames=FRAME + 10, shot_frame=FRAME,
        timeout=240, check=False, extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (run / (tag + ".log")).write_text(log)
    if result.returncode != 0:
        raise RuntimeError(f"{tag}: exit {result.returncode}")
    if "Preset loaded" not in log:
        raise RuntimeError(f"{tag}: preset did not load")
    if "GL_DEBUG [HIGH]" in log or "[ ERROR ]" in log:
        raise RuntimeError(f"{tag}: engine/GL error")
    if hdr is not None:
        return read_hdr(directory / "hdr.bin")
    files = sorted(directory.glob(f"ssr_{FRAME:06d}.gxrt"))
    if len(files) != 1:
        raise RuntimeError(
            f"{tag}: SSR dump missing/stale ({len(files)} files)")
    return read_rt(files[0])


def require_finite_values(values, label):
    if not np.isfinite(values).all():
        raise RuntimeError(f"{label} contains non-finite samples")


def require_finite_metric(value, label):
    if not np.isfinite(value):
        raise RuntimeError(f"{label} is non-finite")


def red_mask(pixels):
    require_finite_values(pixels, "red mask payload")
    return ((pixels[..., 0] > 0.2)
            & (pixels[..., 0] > 2.0 * pixels[..., 1])
            & (pixels[..., 0] > 2.0 * pixels[..., 2]))


def secondary_mask(debug_pixels):
    require_finite_values(debug_pixels, "secondary mask payload")
    return ((debug_pixels[..., 1] > 0.5)
            & (debug_pixels[..., 0] < 0.2)
            & (debug_pixels[..., 2] < 0.2))


def checks(run):
    bounce1 = secondary_mask(capture(run, "bounce1", bounces=1, debug=10))
    bounce0 = secondary_mask(capture(run, "bounce0", bounces=0, debug=10))
    if int(bounce1.sum()) < MIN_BOUNCE_PIXELS:
        raise RuntimeError(
            f"secondary march missing ({int(bounce1.sum())} pixels)")
    if int(bounce0.sum()) != 0:
        raise RuntimeError(
            f"bounce-0 control still has secondary pixels "
            f"({int(bounce0.sum())})")

    uv = capture(run, "secondary_uv", bounces=1, debug=37)
    require_finite_values(uv, "secondary UV payload")
    second = uv[..., 3] > 0.5
    if int(second.sum()) < MIN_SECONDARY_HITS:
        raise RuntimeError(
            f"secondary geometry hits missing ({int(second.sum())})")
    if np.any(uv[second, 0] < 0.0) or np.any(uv[second, 0] > 1.0) \
            or np.any(uv[second, 1] < 0.0) or np.any(uv[second, 1] > 1.0):
        raise RuntimeError("secondary hit UV outside the screen")
    #ai: GX-I209 P1-5 — the legacy eye-ray direction must produce a
    #    materially different secondary hit set; the corrected default is
    #    the incoming-segment continuation.
    legacy_uv = capture(run, "secondary_uv_legacy", bounces=1,
                        debug=37, legacy=True)
    require_finite_values(legacy_uv, "legacy secondary UV payload")
    legacy_second = legacy_uv[..., 3] > 0.5
    if np.array_equal(legacy_uv, uv):
        raise RuntimeError("legacy secondary direction is byte-identical")
    if int(legacy_second.sum()) <= int(second.sum()) * 2:
        raise RuntimeError(
            f"legacy secondary direction did not change the hit set "
            f"({int(legacy_second.sum())} vs {int(second.sum())})")

    sample = capture(run, "secondary_color", bounces=1, debug=38)
    pre = capture(run, "pre_ssr", bounces=1, hdr="pre")
    resolved = capture(run, "resolved_ssr", bounces=1, hdr="ssr")
    require_finite_values(sample, "secondary color payload")
    require_finite_values(pre, "pre-SSR color payload")
    require_finite_values(resolved, "resolved SSR payload")
    u = uv[..., 0]
    v = uv[..., 1]
    xi = np.clip((u * WIDTH).astype(int), 0, WIDTH - 1)
    yi = np.clip((v * HEIGHT).astype(int), 0, HEIGHT - 1)
    pre_color = pre[yi, xi, :3]
    ssr_color = resolved[yi, xi, :3]
    sampled = sample[..., :3]
    pre_error = np.abs(sampled - pre_color).max(axis=2)
    ssr_error = np.abs(sampled - ssr_color).max(axis=2)
    comparable = second & (np.abs(pre_color - ssr_color).max(axis=2) > 0.05)
    if int(comparable.sum()) < MIN_PROVENANCE_PIXELS:
        raise RuntimeError(
            f"pre-SSR/SSR difference too small ({int(comparable.sum())})")
    pre_median = float(np.median(pre_error[comparable]))
    ssr_median = float(np.median(ssr_error[comparable]))
    require_finite_metric(pre_median, "pre-SSR median error")
    require_finite_metric(ssr_median, "resolved SSR median error")
    closer = int((pre_error[comparable] < ssr_error[comparable]).sum())
    total = int(comparable.sum())
    if pre_median > MAX_PRE_MEDIAN:
        raise RuntimeError(
            f"secondary sample is not the pre-SSR color "
            f"(median {pre_median:.6f})")
    if ssr_median < MIN_SSR_MEDIAN:
        raise RuntimeError(
            f"resolved SSR color is not distinguishable "
            f"(median {ssr_median:.6f})")
    if closer < int(total * MIN_PRE_CLOSER):
        raise RuntimeError(
            f"secondary sample follows the resolved SSR color "
            f"({closer}/{total} closer to pre-SSR)")

    color_on = capture(run, "color_on", bounces=1)
    color_off = capture(run, "color_off", bounces=0)
    require_finite_values(color_on, "secondary color-on payload")
    require_finite_values(color_off, "secondary color-off payload")
    delta = color_on[..., :3] - color_off[..., :3]
    changed = second & (np.abs(delta).max(axis=2) > 0.01)
    if int(changed.sum()) < MIN_CHANGED_PIXELS:
        raise RuntimeError(
            f"secondary radiance too weak ({int(changed.sum())})")
    changed_mean = float(np.abs(delta[changed]).mean())
    require_finite_metric(changed_mean, "secondary radiance delta")
    if changed_mean < MIN_CHANGED_MEAN:
        raise RuntimeError(
            f"secondary radiance delta too small ({changed_mean:.6f})")
    red_on = int((red_mask(color_on) & second).sum())
    marker_off = capture(
        run, "marker_off", bounces=1, marker_visible=False)
    red_off = int((red_mask(marker_off) & second).sum())
    if red_on < MIN_RED_PIXELS:
        raise RuntimeError(
            f"secondary marker color missing ({red_on})")
    if red_off > MAX_RED_CONTROL:
        raise RuntimeError(
            f"off-screen marker was reconstructed ({red_off})")

    print("REFLECTION_SECONDARY_MARCH_CHECK: PASS "
          f"bounce1={int(bounce1.sum())} bounce0={int(bounce0.sum())} "
          f"hits={int(second.sum())} legacy_hits={int(legacy_second.sum())} "
          f"changed={int(changed.sum())} "
          f"mean={changed_mean:.4f} red={red_on}/{red_off} "
          f"provenance={closer}/{total} "
          f"pre={pre_median:.6f} ssr={ssr_median:.6f}")
    return 0


def main():
    global BIN
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--binary", type=Path, default=BIN)
    args = parser.parse_args()
    BIN = args.binary.resolve()
    if not BIN.is_file():
        print(f"REFLECTION_SECONDARY_MARCH_CHECK: missing binary {BIN}",
              file=sys.stderr)
        return 1
    try:
        with audit.settings_clean():
            with audit.scratch_run(
                    "reflection_secondary_march_check",
                    root=args.out.resolve()) as run:
                checks(run)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"REFLECTION_SECONDARY_MARCH_CHECK: FAIL — {error}",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
