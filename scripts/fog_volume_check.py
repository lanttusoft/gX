#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#opencode: GFX fog-volume visibility/tint gate. Pins the default density,
#   in-scatter color, and scene-fog matching against the shipped editor preset.

import json
import os
import re
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

import numpy as np

import audit_common as audit


ROOT = audit.ROOT
BIN = audit.BIN
SOURCE_PRESET = ROOT / "resources" / "tools" / "gfx_editor.json"


def make_fixture(path, *, density, color, match_scene, scene_fog=(255, 255, 255, 255)):
    fixture = json.loads(SOURCE_PRESET.read_text())
    fixture["state"].update({
        "ENABLE_VOLUME_FOG": True,
        "ENABLE_SSR": False,
        "ENABLE_SSAO": False,
        "ENABLE_BLOOM": False,
        "ENABLE_TAA": False,
        "ENABLE_FXAA": False,
        "ENABLE_GODRAYS": False,
        "ENABLE_PARTICLES": False,
        "ENABLE_LENS_FLARE": False,
        "ENABLE_SHADOWS": True,
    })
    fixture["fogVolume"].update({
        "density": density,
        "heightFalloff": 1.2,
        "scattering": 1.0,
        "hgAsymmetry": 0.85,
        "color": list(color),
        "matchSceneFog": match_scene,
    })
    fixture["fog"]["color"] = list(scene_fog)
    path.write_text(json.dumps(fixture, indent=2) + "\n")


def capture(temp_root, name, preset):
    directory = temp_root / name
    directory.mkdir(parents=True, exist_ok=True)
    environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_TONEMAP_TRACE": "1",
    }, clean=True)
    with audit.settings_preserved():
        result = audit.run_scene(
            "--gfx", environment, width=1024, height=768, fps=None,
            shot_frame=120, screenshot_dir=directory, timeout=120,
            extra_args=("--gfx-editor",))
    if result.returncode != 0:
        raise RuntimeError(f"{name}: process failed ({result.returncode})\n"
                           f"{result.stdout[-3000:]}")
    screenshot = audit.newest_shot(directory)
    if screenshot is None:
        raise RuntimeError(f"{name}: screenshot missing\n{result.stdout[-3000:]}")
    return audit.load_rgb(screenshot), audit.strip_ansi(result.stdout or "")


def channel_means(image):
    return tuple(float(image[:, :, channel].mean()) for channel in range(3))


def read_rt(path):
    data = path.read_bytes()
    if len(data) < 20 or data[:8] != b"GXRTF32\0":
        raise RuntimeError(f"invalid RT dump header: {path}")
    width, height, channels = struct.unpack_from("<III", data, 8)
    values = np.frombuffer(data, dtype="<f4", offset=20)
    if (width < 1 or height < 1 or channels not in (1, 4)
            or values.size != width * height * channels):
        raise RuntimeError(f"invalid RT dump payload: {path}")
    return values.reshape(height, width, channels).copy()


#ai: GX-I135 — camera and scene moved together must produce the same fog map;
#   a world reconstruction that scales camera translation by W does not.
def make_translation_fixtures(root):
    base = json.loads(SOURCE_PRESET.read_text())
    base["state"].update({
        "ENABLE_VOLUME_FOG": True,
        "ENABLE_FOG": False,
        "ENABLE_SSR": False,
        "ENABLE_SSAO": False,
        "ENABLE_BLOOM": False,
        "ENABLE_TAA": True,
        "ENABLE_FXAA": False,
        "ENABLE_GODRAYS": False,
        "ENABLE_PARTICLES": False,
        "ENABLE_LENS_FLARE": False,
        "ENABLE_SHADOWS": False,
        "ENABLE_REFLECTIONS": False,
        "ENABLE_PLANAR_REFLECTIONS": False,
        "ENABLE_MOTION_BLUR": False,
        "ENABLE_DOF": False,
        "ENABLE_RAW_OUTPUT": False,
    })
    base["fogVolume"].update({
        "density": 0.02,
        "heightFalloff": 1.2,
        "scattering": 1.0,
        "hgAsymmetry": 0.85,
        "color": [255, 64, 64, 255],
        "matchSceneFog": False,
    })
    base["camera"] = {
        "position": [6.4, 4.0, 8.2],
        "target": [0.0, 0.95, 0.0],
        "up": [0.0, 1.0, 0.0],
        "fovy": 45.0,
        "projection": 0,
    }
    base["lights"] = []
    translated = json.loads(json.dumps(base))
    translated["camera"]["position"][0] += 10.0
    translated["camera"]["target"][0] += 10.0
    for model in translated.get("models", []):
        params = model.setdefault("params", {})
        position = list(params.get("pos", [0.0, 0.0, 0.0]))
        position[0] += 10.0
        params["pos"] = position
    base_path = root / "translation_base.json"
    translated_path = root / "translation_moved.json"
    base_path.write_text(json.dumps(base, indent=2) + "\n")
    translated_path.write_text(json.dumps(translated, indent=2) + "\n")
    return base_path, translated_path


#ai: GX-I143 — inspector freshness fixture: volume fog and SSR on, no TAA.
def make_fresh_fixture(path):
    make_fixture(path, density=0.02, color=(255, 255, 255, 255),
                 match_scene=False)
    fixture = json.loads(path.read_text())
    fixture["state"].update({
        "ENABLE_VOLUME_FOG": True,
        "ENABLE_SSR": True,
        "ENABLE_SSR_AUXVIEW": False,
        "ENABLE_REFLECTIONS": False,
        "ENABLE_PLANAR_REFLECTIONS": False,
        "ENABLE_SSAO": False,
        "ENABLE_BLOOM": False,
        "ENABLE_TAA": False,
        "ENABLE_SHADOWS": False,
    })
    path.write_text(json.dumps(fixture, indent=2) + "\n")


def capture_view(root, name, preset, view, extra=None):
    directory = root / name
    directory.mkdir(parents=True, exist_ok=True)
    environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_RT_VIEW": view,
        "GX_RT_DUMP_DIR": str(directory),
        "GX_RT_DUMP_FRAME": "120",
        "GX_RT_DUMP_COUNT": "1",
        "GX_TONEMAP_TRACE": "1",
        **(extra or {}),
    }, clean=True)
    with audit.settings_preserved():
        result = audit.run_scene(
            "--gfx", environment, width=1024, height=768, fps=None,
            shot_frame=120, screenshot_dir=directory, timeout=120,
            extra_args=("--gfx-editor",))
    if result.returncode != 0:
        raise RuntimeError(f"{name}: process failed ({result.returncode})\n"
                           f"{result.stdout[-3000:]}")
    log = audit.strip_ansi(result.stdout or "")
    return sorted(directory.glob("*.gxrt")), log


#ai: GX-I143 — main fog/LUT inspector freshness and SSR current-LUT admission.
def check_freshness(root):
    fresh = root / "fresh.json"
    make_fresh_fixture(fresh)
    fog_dumps, fog_log = capture_view(root, "fog_fresh", fresh, "fog")
    if not fog_dumps or "RT_VIEW fog fresh=1" not in fog_log:
        raise RuntimeError("fresh main fog inspector dump/trace missing")
    stale_dumps, stale_log = capture_view(
        root, "fog_stale", fresh, "fog",
        {"GX_T_FOG_SKIP_MAIN": "1", "GX_T_FOG_SKIP_PLANAR": "1"})
    if stale_dumps or "RT_VIEW fog fresh=0" not in stale_log:
        raise RuntimeError("never-produced main fog inspector was not suppressed")
    retained_dumps, retained_log = capture_view(
        root, "fog_retained", fresh, "fog",
        {"GX_T_FOG_SKIP_MAIN": "120", "GX_T_FOG_SKIP_PLANAR": "120"})
    if retained_dumps or "RT_VIEW fog fresh=0" not in retained_log:
        raise RuntimeError("retained main fog inspector was not suppressed")

    lut_dumps, lut_log = capture_view(root, "fogLut_fresh", fresh, "fogLut")
    if not lut_dumps or "RT_VIEW fogLut fresh=1" not in lut_log:
        raise RuntimeError("fresh fog LUT inspector dump/trace missing")
    lut_stale_dumps, lut_stale_log = capture_view(
        root, "fogLut_stale", fresh, "fogLut",
        {"GX_T_FOG_SKIP_LUT": "1"})
    if lut_stale_dumps or "RT_VIEW fogLut fresh=0" not in lut_stale_log:
        raise RuntimeError("never-produced fog LUT inspector was not suppressed")
    lut_retained_dumps, lut_retained_log = capture_view(
        root, "fogLut_retained", fresh, "fogLut",
        {"GX_T_FOG_SKIP_LUT": "120"})
    if lut_retained_dumps or "RT_VIEW fogLut fresh=0" not in lut_retained_log:
        raise RuntimeError("retained fog LUT inspector was not suppressed")

    _, ssr_log = capture_view(
        root, "ssr_fog_fresh", fresh, "fog",
        {"GX_SSR_FOG_TRACE": "1"})
    fresh_hits = re.findall(r"SSR_FOG_LUT current=(\d) age=(\d+)", ssr_log)
    if not fresh_hits or fresh_hits[-1] != ("1", "0"):
        raise RuntimeError("SSR did not admit the current fog LUT")
    _, ssr_one_log = capture_view(
        root, "ssr_fog_one", fresh, "fog",
        {"GX_T_FOG_SKIP_LUT": "120", "GX_SSR_FOG_TRACE": "1"})
    one_hits = re.findall(r"SSR_FOG_LUT current=(\d) age=(\d+)", ssr_one_log)
    if not one_hits or one_hits[-1] != ("0", "1"):
        raise RuntimeError("SSR admitted a one-frame-old fog LUT")
    _, ssr_two_log = capture_view(
        root, "ssr_fog_two", fresh, "fog",
        {"GX_T_FOG_SKIP_LUT_FROM": "119", "GX_SSR_FOG_TRACE": "1"})
    two_hits = re.findall(r"SSR_FOG_LUT current=(\d) age=(\d+)", ssr_two_log)
    if not two_hits or two_hits[-1] != ("0", "2"):
        raise RuntimeError("SSR admitted a two-frame-old fog LUT")
    print("  freshness: fog=current/stale, fogLut=current/stale, "
          "SSR=current/stale")


#ai: fog/volume-fog preset fields round-trip, including the enabled toggle.
def check_preset_roundtrip(root):
    source = root / "roundtrip_source.json"
    saved = root / "roundtrip_saved.json"
    make_fixture(source, density=0.003, color=(255, 255, 255, 255),
                 match_scene=True)
    fixture = json.loads(source.read_text())
    fixture["state"]["ENABLE_FOG"] = True
    fixture["fog"].update({
        "near": 5.0, "far": 100.0, "matchVoidColor": True,
        "color": [200, 200, 255, 255],
        "heightDensity": 0.0, "heightBase": 0.0,
    })
    fixture["fogVolume"].update({
        "density": 0.003, "heightFalloff": 1.2, "scattering": 1.0,
        "hgAsymmetry": 0.85, "color": [255, 255, 255, 255],
        "matchSceneFog": True,
    })
    source.write_text(json.dumps(fixture, indent=2) + "\n")
    environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_PRESET_LOAD": str(source),
        "GX_GFX_PRESET_SAVE": str(saved),
    }, clean=True)
    with audit.settings_preserved():
        result = audit.run_scene(
            "--gfx", environment, width=320, height=240, frames=4, fps=None,
            timeout=120, check=False, extra_args=("--gfx-editor",))
    if result.returncode != 0 or not saved.is_file():
        raise RuntimeError(
            f"fog preset round-trip failed (exit {result.returncode})\n"
            f"{audit.strip_ansi(result.stdout or '')[-3000:]}")
    document = json.loads(saved.read_text())
    body = document.get("body", document)
    state = body.get("state", {})
    if not state.get("ENABLE_VOLUME_FOG") or not state.get("ENABLE_FOG"):
        raise RuntimeError(
            "fog preset round-trip lost fog enables: "
            f"ENABLE_FOG={state.get('ENABLE_FOG')!r} "
            f"ENABLE_VOLUME_FOG={state.get('ENABLE_VOLUME_FOG')!r}")
    volume = body.get("fogVolume", {})
    expected_volume = fixture["fogVolume"]
    for key, value in expected_volume.items():
        actual = volume.get(key)
        if isinstance(value, bool):
            if actual != value:
                raise RuntimeError(
                    f"fog preset round-trip changed fogVolume.{key}: "
                    f"{value!r} -> {actual!r}")
        elif isinstance(value, list):
            if (not isinstance(actual, list) or len(actual) != len(value)
                    or any(abs(float(a) - float(b)) > 1e-5
                           for a, b in zip(actual, value))):
                raise RuntimeError(
                    f"fog preset round-trip changed fogVolume.{key}: "
                    f"{value!r} -> {actual!r}")
        elif abs(float(actual) - float(value)) > 1e-5:
            raise RuntimeError(
                f"fog preset round-trip changed fogVolume.{key}: "
                f"{value!r} -> {actual!r}")
    return {"ENABLE_VOLUME_FOG": True, "fogVolume": volume}


#ai: GX-I135 — dump the native main fog map for a translated-camera A/B.
def capture_fog_map(root, name, preset):
    directory = root / name
    directory.mkdir(parents=True, exist_ok=True)
    environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_RT_VIEW": "fog",
        "GX_RT_DUMP_DIR": str(directory),
        "GX_RT_DUMP_FRAME": "120",
        "GX_RT_DUMP_COUNT": "1",
        "GX_TONEMAP_TRACE": "1",
    }, clean=True)
    with audit.settings_preserved():
        result = audit.run_scene(
            "--gfx", environment, width=1024, height=768, fps=None,
            shot_frame=120, screenshot_dir=directory, timeout=120,
            extra_args=("--gfx-editor",))
    if result.returncode != 0:
        raise RuntimeError(f"{name}: process failed ({result.returncode})\n"
                           f"{result.stdout[-3000:]}")
    dumps = list(directory.glob("*.gxrt"))
    if not dumps:
        raise RuntimeError(f"{name}: fog map dump missing\n"
                           f"{result.stdout[-3000:]}")
    return read_rt(dumps[0])



def main():
    if not BIN.is_file():
        print(f"FOG_VOLUME_CHECK: binary missing: {BIN}", file=sys.stderr)
        return 1
    try:
        os.makedirs("/tmp/opencode", exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="fog_volume_",
                                         dir="/tmp/opencode") as temporary:
            root = Path(temporary)
            off = root / "off.json"
            on = root / "on.json"
            red = root / "red.json"
            blue = root / "blue.json"
            match_red = root / "match_red.json"
            no_match_blue = root / "no_match_blue.json"
            make_fixture(off, density=0.0, color=(255, 255, 255, 255),
                         match_scene=False)
            make_fixture(on, density=0.003, color=(255, 255, 255, 255),
                         match_scene=False)
            make_fixture(red, density=0.02, color=(255, 64, 64, 255),
                         match_scene=False)
            make_fixture(blue, density=0.02, color=(64, 64, 255, 255),
                         match_scene=False)
            make_fixture(match_red, density=0.02, color=(64, 64, 255, 255),
                         match_scene=True, scene_fog=(255, 0, 0, 255))
            make_fixture(no_match_blue, density=0.02, color=(64, 64, 255, 255),
                         match_scene=False, scene_fog=(255, 0, 0, 255))

            off_image, off_log = capture(root, "off", off)
            on_image, on_log = capture(root, "on", on)
            red_image, red_log = capture(root, "red", red)
            blue_image, _ = capture(root, "blue", blue)
            match_image, _ = capture(root, "match_red", match_red)
            no_match_image, _ = capture(root, "no_match_blue", no_match_blue)

            translation_base, translation_moved = make_translation_fixtures(root)
            base_map = capture_fog_map(root, "translation_base",
                                       translation_base)
            moved_map = capture_fog_map(root, "translation_moved",
                                        translation_moved)
            if not (np.isfinite(base_map).all()
                    and np.isfinite(moved_map).all()):
                raise RuntimeError("translated fog map is not finite")
            map_delta = np.abs(base_map - moved_map)
            map_mean = float(map_delta.mean())
            map_max = float(map_delta.max())
            map_changed = float((map_delta.max(axis=2) > 1e-4).mean())
            if (map_mean > 0.005 or map_max > 0.25
                    or map_changed > 0.10):
                raise RuntimeError(
                    "fog does not survive a joint camera/scene translation: "
                    f"mean={map_mean:.6f}, max={map_max:.6f}, "
                    f"changed={map_changed:.4f}")

            check_freshness(root)
            check_preset_roundtrip(root)

            for name, log in (("on", on_log), ("red", red_log)):
                if ("FOG: gen linear" not in log
                        or "clamp=0" not in log
                        or "FOG: composite hdr" not in log):
                    raise RuntimeError(
                        f"{name}: fog did not take the linear HDR path")
            visibility = audit.mean_abs_diff(off_image, on_image)
            visible_fraction = audit.diff_frac(off_image, on_image, cut=4.0)
            if visibility < 0.5 or visible_fraction < 0.02:
                raise RuntimeError(
                    "default fog volume is not visible: "
                    f"mean={visibility:.3f}, changed={visible_fraction:.2%}")

            tint_delta = audit.mean_abs_diff(red_image, blue_image)
            red_arm = channel_means(red_image)
            blue_arm = channel_means(blue_image)
            if tint_delta < 0.2:
                raise RuntimeError(
                    f"fog color does not move pixels: mean={tint_delta:.3f}")
            if not (red_arm[0] > blue_arm[0] and blue_arm[2] > red_arm[2]):
                raise RuntimeError(
                    "fog tint direction wrong: "
                    f"red arm={red_arm}, blue arm={blue_arm}")

            match_arm = channel_means(match_image)
            no_match_arm = channel_means(no_match_image)
            if not (match_arm[0] > no_match_arm[0]
                    and match_arm[2] < no_match_arm[2]):
                raise RuntimeError(
                    "scene-fog matching did not override the volume tint: "
                    f"match={match_arm}, no_match={no_match_arm}")

            print("FOG_VOLUME_CHECK: PASS")
            print(f"  default visibility: mean={visibility:.3f}, "
                  f"changed={visible_fraction:.2%}")
            print(f"  tint delta: mean={tint_delta:.3f}")
            print(f"  match scene fog: match={match_arm}, no_match={no_match_arm}")
            print(f"  translation invariance: mean={map_mean:.6f}, "
                  f"max={map_max:.6f}, changed={map_changed:.4f}")
            print("  preset round-trip: ENABLE_FOG/ENABLE_VOLUME_FOG/fogVolume preserved")
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"FOG_VOLUME_CHECK: FAIL: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
