#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display/raw contract gate — bloom-off still tonemaps, Raw bypasses the
#   optional post chain without mutating authored flags, in-processing effects
#   remain solo-able, and the all-off LDR path does not go blank.

import copy
import json
from pathlib import Path
import sys
import tempfile

import numpy as np

import audit_common as audit


ROOT = audit.ROOT
PRESET = ROOT / "resources" / "tools" / "gfx_editor.json"
WIDTH = 960
HEIGHT = 720
FRAME = 45

POST_FLAGS = (
    "ENABLE_BLOOM", "ENABLE_TAA", "ENABLE_MOTION_BLUR", "ENABLE_DOF",
    "ENABLE_GODRAYS", "ENABLE_LENS_FLARE", "ENABLE_DIFFRACTION",
    "ENABLE_VOLUME_FOG", "ENABLE_FXAA",
)


def base_state(document, raw, post_on, ssr_on):
    state = document["state"]
    state["ENABLE_RAW_OUTPUT"] = bool(raw)
    for flag in POST_FLAGS:
        state[flag] = bool(post_on)
    state["ENABLE_SSR"] = bool(ssr_on)
    state["ENABLE_SSAO"] = False
    state["ENABLE_SSR_AUXVIEW"] = False
    state["ENABLE_PLANAR_REFLECTIONS"] = False
    state["ENABLE_REFLECTIONS"] = False
    state["ENABLE_PARTICLES"] = False
    state["ENABLE_FOG"] = False
    state["ENABLE_SHADOWS"] = False
    state["ENABLE_POINT_SHADOWS"] = False
    return document


def capture(root, tag, document):
    directory = root / tag
    directory.mkdir(exist_ok=True)
    preset = root / f"{tag}.json"
    preset.write_text(json.dumps(document))
    env = audit.scene_env({
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_FIXED_DT": "0.0166666667",
        "GX_NO_AE": "1",
        "GX_TONEMAP_TRACE": "1",
        "GX_T_DISPLAY_ROUTE_TRACE": "1",
        "GX_GFX_PANEL_SCENE": "0",
        "GX_GFX_PANEL_INSPECTOR": "0",
        "GX_GFX_PANEL_LABS": "0",
        "GX_GFX_PANEL_ASSET": "0",
        "GX_GFX_PANEL_FOOTER": "0",
    }, clean=True)
    with audit.settings_preserved():
        result = audit.run_scene(
            "--gfx", env, width=WIDTH, height=HEIGHT, fps=None,
            frames=FRAME, shot_frame=FRAME - 5, screenshot_dir=directory,
            timeout=180, check=True, extra_args=("--gfx-editor",))
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: screenshot missing")
    image = audit.load_rgb(shot)
    log = audit.strip_ansi(result.stdout or "")
    return image, log


def capture_ldr(root, tag):
    #ai: P1-5 — an actual no-HDR arm. Showcase defaults enable HDR features,
    #    so every HDR requester is forced off; the scene then renders into the
    #    linear-UNORM LDR target and the unencoded route must be explicit.
    directory = root / tag
    directory.mkdir(exist_ok=True)
    env = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_NO_AE": "1",
        "GX_TONEMAP_TRACE": "1",
        "GX_T_DISPLAY_ROUTE_TRACE": "1",
        "GX_T_BLOOM": "0",
        "GX_T_SSAO": "0",
        "GX_T_SSR": "0",
        "GX_T_FOG": "0",
        "GX_T_FOGPOINTS": "0",
        "GX_T_REFL": "0",
        "GX_T_TAA": "0",
        "GX_T_FXAA": "0",
    }, clean=True)
    with audit.settings_preserved():
        result = audit.run_scene(
            "--showcase-y2k", env, width=WIDTH, height=HEIGHT, fps=None,
            frames=FRAME, shot_frame=FRAME - 5, screenshot_dir=directory,
            timeout=180, check=True)
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: screenshot missing")
    return audit.load_rgb(shot), audit.strip_ansi(result.stdout or "")


def require_sane(tag, image):
    if float(image.mean()) < 5.0 or float(image.std()) < 5.0:
        raise RuntimeError(f"{tag}: blank/flat frame")
    magenta = ((image[..., 0] > 250) & (image[..., 1] < 10)
               & (image[..., 2] > 250))
    if float(magenta.mean()) > 0.001:
        raise RuntimeError(f"{tag}: magenta sentinel survives")


def require_route(tag, log, hdr, ldr, producer):
    needle = f"DISPLAY_ROUTE: hdr={hdr} ldr={ldr} producer={producer}"
    if needle not in log:
        raise RuntimeError(f"{tag}: route missing ({needle})")


def neutral_bloom_case():
    #ai: Neutral is a display operator, not the Raw look mask. Bloom must still
    #    change the image and the trace must report neutral/aces/agx/raw.
    with tempfile.TemporaryDirectory(prefix="display_neutral_",
                                     dir="/tmp/opencode") as temporary:
        root = Path(temporary)
        shots = {}
        for tag, bloom in (("on", "1"), ("off", "0"), ("repeat", "1")):
            directory = root / tag
            directory.mkdir()
            environment = audit.scene_env({
                "GX_FIXED_DT": "0.0166666667",
                "GX_NO_AE": "1",
                "GX_TONEMAP_TRACE": "1",
                "GX_T_HUD": "0",
                "GX_T_TAA": "0",
                "GX_T_FXAA": "0",
                "GX_T_SSAO": "0",
                "GX_T_SSR": "0",
                "GX_T_REFL": "0",
                "GX_T_BLOOM": bloom,
            }, clean=True)
            result = audit.run_scene(
                "--showcase-y2k", environment, width=800, height=600,
                fps=None, frames=41, shot_frame=40,
                screenshot_dir=directory, timeout=120, check=True)
            log = audit.strip_ansi(result.stdout or "")
            if "DISPLAY: raw=0 neutral=1 aces=0 agx=0" not in log:
                raise RuntimeError(f"neutral trace missing ({tag})")
            shot = audit.newest_shot(directory)
            if shot is None:
                raise RuntimeError(f"neutral bloom capture missing ({tag})")
            shots[tag] = audit.load_rgb(shot)
            require_sane(f"neutral_{tag}", shots[tag])
        delta = np.abs(shots["on"] - shots["off"])
        mean = float(delta.mean())
        changed = int((delta.max(axis=2) > 2).sum())
        if mean < 0.20 or changed < 1000:
            raise RuntimeError(
                f"neutral display disabled bloom: mean={mean:.4f} "
                f"changed={changed}")
        repeat = np.abs(shots["on"] - shots["repeat"])
        if int(repeat.max()) != 0:
            raise RuntimeError("neutral bloom repeat is not exact")
        print(f"neutral bloom: mean={mean:.3f} changed={changed} repeat exact")


def main():
    if not audit.BIN.is_file():
        print("DISPLAY_RAW_CHECK: missing binary", file=sys.stderr)
        return 1
    try:
        source = json.loads(PRESET.read_text())
        with tempfile.TemporaryDirectory(prefix="display_raw_",
                                         dir="/tmp/opencode") as temporary:
            root = Path(temporary)
            filmic_plain = base_state(copy.deepcopy(source), False, False, False)
            raw_on = base_state(copy.deepcopy(source), True, True, False)
            raw_plain = base_state(copy.deepcopy(source), True, False, False)
            raw_ssr = base_state(copy.deepcopy(source), True, False, True)
            normal = base_state(copy.deepcopy(source), False, True, False)

            filmic_plain_img, filmic_plain_log = capture(
                root, "filmic_plain", filmic_plain)
            raw_post, raw_post_log = capture(root, "raw_post", raw_on)
            raw_plain_img, raw_plain_log = capture(root, "raw_plain", raw_plain)
            raw_ssr_img, raw_ssr_log = capture(root, "raw_ssr", raw_ssr)
            normal_img, normal_log = capture(root, "normal", normal)
            true_ldr, true_ldr_log = capture_ldr(root, "true_ldr")

            require_sane("filmic_plain", filmic_plain_img)
            require_sane("raw_post", raw_post)
            require_sane("raw_plain", raw_plain_img)
            require_sane("raw_ssr", raw_ssr_img)
            require_sane("normal", normal_img)
            require_sane("true_ldr", true_ldr)

            if raw_post.shape != raw_plain_img.shape:
                raise RuntimeError("raw capture size mismatch")
            if not np.array_equal(raw_post, raw_plain_img):
                delta = np.abs(raw_post - raw_plain_img)
                raise RuntimeError(
                    "Raw did not bypass post flags: "
                    f"mean={delta.mean():.4f}, max={delta.max():.0f}")
            #ai: P1-5 — isolate the display operator: both arms use the same
            #    fixed exposure and every optional post flag is off; only the
            #    filmic-versus-Raw switch differs.
            operator_delta = float(
                np.abs(filmic_plain_img - raw_plain_img).mean())
            if operator_delta < 0.5:
                raise RuntimeError(
                    "filmic display did not differ from Raw with identical "
                    f"post ({operator_delta:.3f})")
            ssr_delta = float(np.abs(raw_ssr_img - raw_plain_img).mean())
            ssr_changed = float((np.abs(raw_ssr_img - raw_plain_img) > 2.0)
                                .any(axis=2).mean())
            if ssr_delta < 0.02 or ssr_changed < 0.001:
                raise RuntimeError(
                    "in-processing SSR solo did not change the Raw image: "
                    f"mean={ssr_delta:.4f}, changed={ssr_changed:.4%}")

            for tag, log, want in (
                    ("raw_post", raw_post_log, "raw=1"),
                    ("raw_plain", raw_plain_log, "raw=1"),
                    ("filmic_plain", filmic_plain_log, "raw=0"),
                    ("normal", normal_log, "raw=0")):
                if f"DISPLAY: {want}" not in log:
                    raise RuntimeError(
                        f"{tag}: display trace missing {want}")
                require_route(tag, log, 1, 1, 1)

            require_route("true_ldr", true_ldr_log, 0, 1, 2)
            if "unencoded=1 exposure=0 transfer=0" not in true_ldr_log:
                raise RuntimeError("true_ldr: unencoded route trace missing")
            if "DISPLAY: raw=" in true_ldr_log:
                raise RuntimeError("true_ldr: display transform ran without HDR")
            if "DISPLAY_PASS" in true_ldr_log:
                raise RuntimeError("true_ldr: LDR route reported a display pass")
            neutral_bloom_case()
    except (OSError, ValueError, RuntimeError) as error:
        print(f"DISPLAY_RAW_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    print("DISPLAY_RAW_CHECK: PASS raw bypass exact, filmic/raw isolated at "
          "fixed exposure, SSR solo visible, true LDR unencoded route, "
          "neutral bloom live")
    return 0


if __name__ == "__main__":
    sys.exit(main())
