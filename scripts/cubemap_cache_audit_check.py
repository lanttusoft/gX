#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I212 — runtime witnesses for audit fixes: same-path cookie reload,
#   diagnostic presence bypass with callback counts, and rejected-face recovery.
"""Exercise dynamic-cubemap cache invalidation, bypasses and face recovery."""

import argparse
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile

import numpy as np
from PIL import Image

import audit_common as audit


OUT = audit.SCRATCH / "cubemap_cache_audit_check"
EMPTY = audit.ROOT / "resources" / "tools" / "empty.json"
WIDTH = 320
HEIGHT = 240
FRAMES = 14
SHOT = 12
RELOAD_FRAME = 8
REJECT_FRAME = 4
CACHE_RE = re.compile(
    r"CUBEMAP_CACHE: frame=(\d+) reused=(\d) eligible=(\d) ok=(\d) "
    r"callbacks=(\d+)")
FACE_AUDIT_RE = re.compile(r"CUBEMAP_FACE_AUDIT face=(\d+)")
COOKIE_RE = re.compile(
    r"COOKIE_RELOAD_TEST: frame=(\d+) path=(\S+) replaced=(\d)")


def document(cookie_path, procedural_sky=False, local_model=True):
    doc = json.loads(EMPTY.read_text())
    doc["state"].update({
        "ENABLE_LIGHTING_AMBIENT": False,
        "ENABLE_LIGHTING_DIFFUSE": True,
        "ENABLE_LIGHTING_SPECULAR": True,
        "ENABLE_MAP_ALBEDO": False,
        "ENABLE_MAP_NORMAL": False,
        "ENABLE_PHONG": True,
        "ENABLE_FOG": False,
        "ENABLE_SHADOWS": False,
        "ENABLE_REFLECTIONS": True,
        "ENABLE_SKYBOX": False,
        "ENABLE_PROCEDURAL_SKY": bool(procedural_sky),
        "ENABLE_POINT_SHADOWS": False,
        "ENABLE_COOKIES": True,
        "ENABLE_BLOOM": False,
        "ENABLE_SSR": False,
        "ENABLE_MOTION_BLUR": False,
        "ENABLE_DOF": False,
        "ENABLE_TAA": False,
        "ENABLE_SSAO": False,
        "ENABLE_FXAA": False,
        "ENABLE_CLUSTERED": False,
        "ENABLE_ACES_TONEMAP": False,
        "ENABLE_AGX_TONEMAP": False,
        "ENABLE_GAMMA_CORRECTION": False,
        "ENABLE_ENV_AMBIENT": False,
        "ENABLE_WATER": False,
        "ENABLE_PARTICLES": False,
        "ENABLE_VOLUME_FOG": False,
        "ENABLE_GODRAYS": False,
        "ENABLE_LENS_FLARE": False,
        "shaderQuality": 0,
        "textureFilter": 1,
        "msaaLevel": 0,
        "qualityPreset": 0,
    })
    doc["models"] = [
        {"path": "resources/model/primitive/cube.glb", "params": {
            "pos": [1.8, 0.0, 0.0], "scale": [1.2, 1.2, 1.2],
            "rotation": [0.0, 0.0, 0.0], "usePBR": False,
            "shininess": 128.0, "albedo": 0.7,
            "hasAlbedoMap": False, "hasNormalMap": False,
            "hasMetalnessMap": False, "hasRoughnessMap": False,
            "hasAoMap": False, "hasHeightMap": False, "hasEmissiveMap": False,
            "enableReflections": True, "balancedReflection": False,
            "receiveSSR": False, "planarReflection": False,
            "reflectionNormal": [0.0, 1.0, 0.0],
            "reflectionPlaneHeight": 0.0,
        }},
    ]
    if local_model:
        doc["models"].append(
            {"path": "resources/model/primitive/cube.glb", "params": {
                "pos": [0.0, 0.0, 0.0], "scale": [0.9, 0.9, 0.9],
                "rotation": [0.0, 0.0, 0.0], "usePBR": False,
                "shininess": 64.0, "albedo": 0.9,
                "hasAlbedoMap": False, "hasNormalMap": False,
                "hasMetalnessMap": False, "hasRoughnessMap": False,
                "hasAoMap": False, "hasHeightMap": False,
                "hasEmissiveMap": False,
                "enableReflections": False, "receiveSSR": False,
                "planarReflection": False,
            }})
    doc["lights"] = [{
        "type": 2, "sun": False, "pos": [0.0, 2.0, 2.2],
        "dir": [0.0, -0.6, -0.8], "fov": 70.0,
        "color": [255, 255, 255, 255],
        "diffuseTint": [255, 255, 255, 255],
        "specularTint": [255, 255, 255, 255],
        "brightness": 8.0, "diffuseFactor": 1.0, "specularFactor": 1.0,
        "attenConst": 1.0, "attenLinear": 0.0, "attenQuad": 0.05,
        "castShadows": False, "shadowSize": 512, "shadowFov": 90.0,
        "shadowFar": 50.0, "shadowRange": 0.0,
        "cookieEnabled": True, "cookiePath": str(cookie_path),
    }]
    doc["sun"] = {
        "type": 0, "dir": [1.0, -1.0, 1.0], "color": [0, 0, 0, 255],
        "brightness": 0.0, "castShadows": False,
    }
    doc["sky"] = {"color": [0, 0, 0, 255], "strength": 0.15,
                  "visibleImageSky": False}
    doc["camera"] = {
        "position": [0.0, 2.0, -8.0], "target": [0.0, 0.0, 0.0],
        "up": [0.0, 1.0, 0.0], "fovy": 45.0, "projection": 0,
    }
    return doc


def run_case(run, tag, white_cookie, black_cookie, extra=None,
             frames=FRAMES, shot=SHOT, procedural_sky=False,
             local_model=True, binary=audit.BIN, preexisting_temp=None):
    directory = run / tag
    directory.mkdir()
    cookie = directory / "cookie.png"
    shutil.copyfile(white_cookie, cookie)
    if preexisting_temp is not None:
        (directory / "cookie.png.tmp").write_bytes(preexisting_temp)
    preset = directory / "preset.json"
    preset.write_text(json.dumps(document(cookie, procedural_sky,
                                          local_model)))
    environment = {
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_GFX_PANEL_SCENE": "0",
        "GX_GFX_PANEL_INSPECTOR": "0",
        "GX_GFX_PANEL_LABS": "0",
        "GX_GFX_PANEL_ASSET": "0",
        "GX_GFX_PANEL_FOOTER": "0",
        "GX_LAYOUT_NORESEAT": "1",
        "GX_T_HUD": "0",
        "GX_NO_SETTINGS_SAVE": "1",
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_CUBEMAP_REUSE_TRACE": "1",
    }
    if extra:
        environment.update(extra)
    result = audit.run_scene(
        "--gfx-editor", audit.scene_env(environment, clean=True),
        binary=str(binary),
        width=WIDTH, height=HEIGHT, frames=frames, shot_frame=shot,
        screenshot_dir=directory, timeout=120, check=False)
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    if result.returncode != 0:
        raise RuntimeError(f"{tag}: engine exited {result.returncode}")
    shot_path = audit.newest_shot(directory)
    if shot_path is None:
        raise RuntimeError(f"{tag}: screenshot missing")
    return audit.load_rgb(shot_path), log


def cache_rows(log):
    rows = []
    for match in CACHE_RE.findall(log):
        rows.append({
            "frame": int(match[0]),
            "reused": int(match[1]),
            "eligible": int(match[2]),
            "ok": int(match[3]),
            "callbacks": int(match[4]),
        })
    if not rows:
        raise RuntimeError("CUBEMAP_CACHE trace missing")
    return rows


def delta(first, second):
    diff = np.abs(first - second)
    return {
        "mean": float(diff.mean()),
        "max": float(diff.max()),
        "changed_2": int((diff.max(axis=2) > 2.0).sum()),
    }


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def checks(out, binary):
    white_cookie = out / "cookie_white.png"
    black_cookie = out / "cookie_black.png"
    Image.new("L", (256, 256), 255).save(white_cookie)
    Image.new("L", (256, 256), 0).save(black_cookie)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    root = str(out)
    allowed_root = out / "allowed_root"
    allowed_root.mkdir(exist_ok=True)
    allowed_cookie = allowed_root / "black.png"
    shutil.copyfile(black_cookie, allowed_cookie)

    def fixture(*args, **kwargs):
        return run_case(*args, binary=binary, **kwargs)

    with audit.settings_clean():
        base_img, base_log = fixture(
            run, "base", white_cookie, black_cookie)
        off_img, off_log = fixture(
            run, "reuse_off", white_cookie, black_cookie,
            {"GX_T_CUBEMAP_REUSE": "0"})
        reload_on_img, reload_on_log = fixture(
            run, "reload_on", white_cookie, black_cookie,
            {"GX_T_COOKIE_RELOAD_TEST":
             f"{RELOAD_FRAME}:{black_cookie}:{root}"},
            preexisting_temp=b"preserve-existing-temp")
        reload_off_img, reload_off_log = fixture(
            run, "reload_off", white_cookie, black_cookie,
            {"GX_T_CUBEMAP_REUSE": "0",
             "GX_T_COOKIE_RELOAD_TEST":
             f"{RELOAD_FRAME}:{black_cookie}:{root}"})
        reload_missing_img, reload_missing_log = fixture(
            run, "reload_missing", white_cookie, black_cookie,
            {"GX_T_COOKIE_RELOAD_TEST":
             f"{RELOAD_FRAME}:{out / 'missing_cookie.png'}:{root}"})
        reload_outside_img, reload_outside_log = fixture(
            run, "reload_outside", white_cookie, black_cookie,
            {"GX_T_COOKIE_RELOAD_TEST":
             f"{RELOAD_FRAME}:{allowed_cookie}:{allowed_root}"})
        diagnostic_runs = []
        for hook, frame in (
            ("GX_CUBEMAP_FACE_DEBUG", 9),
            ("GX_T_CAPTURE_SCREEN_SPACE_LEGACY", 9),
            ("GX_T_CAPTURE_SCREEN_SPACE_TRACE", 9),
        ):
            for value in ("0", "", "1"):
                diagnostics = (hook == "GX_CUBEMAP_FACE_DEBUG"
                               or hook == "GX_T_CAPTURE_SCREEN_SPACE_LEGACY")
                if not diagnostics and value != "0":
                    continue
                environment = ({hook: value}
                               if value else {hook: ""})
                _, log = fixture(
                    run, f"diag_{hook}_{'empty' if value == '' else value}",
                    white_cookie, black_cookie, environment,
                    frames=frame, shot=frame)
                diagnostic_runs.append((hook, value, log))
        sky_clean_img, _ = fixture(
            run, "sky_clean", white_cookie, black_cookie,
            procedural_sky=True)
        sky_reject_img, sky_reject_log = fixture(
            run, "sky_reject", white_cookie, black_cookie,
            {"GX_T_CUBEMAP_FACE_SKY_REJECT": str(REJECT_FRAME)},
            procedural_sky=True)
        raw_reject_img, raw_reject_log = fixture(
            run, "raw_reject", white_cookie, black_cookie,
            {"GX_T_CUBEMAP_FACE_RAW_REJECT": str(REJECT_FRAME)})
        #ai: GX-I283 — model-level rejection before RHI submission must also
        #    fail every cube face and recover without changing the next shot.
        model_reject_img, model_reject_log = fixture(
            run, "model_reject", white_cookie, black_cookie,
            {"GX_T_MODEL_ZERO_VAO_ANY_FRAME": str(REJECT_FRAME)})
        zero_clean_img, _ = fixture(
            run, "zero_clean", white_cookie, black_cookie,
            frames=REJECT_FRAME + 1, shot=REJECT_FRAME, local_model=False)
        zero_reject_img, zero_reject_log = fixture(
            run, "zero_reject", white_cookie, black_cookie,
            {"GX_T_CUBEMAP_FACE_RAW_REJECT": str(REJECT_FRAME)},
            frames=REJECT_FRAME + 1, shot=REJECT_FRAME, local_model=False)

    base_rows = cache_rows(base_log)
    off_rows = cache_rows(off_log)
    require(any(row["reused"] == 1 and row["callbacks"] == 0
                for row in base_rows),
            "baseline static camera did not reuse the cube")
    require(any(row["reused"] == 0 and row["callbacks"] == 6
                for row in base_rows),
            "baseline never captured six face callbacks")
    require(all(row["reused"] == 0 and row["eligible"] == 0
                for row in off_rows),
            "GX_T_CUBEMAP_REUSE=0 did not disable reuse")
    require(delta(base_img, off_img)["max"] == 0.0,
            "reuse changed the baseline image")

    reload_rows = cache_rows(reload_on_log)
    cookie_matches = COOKIE_RE.findall(reload_on_log)
    require(len(cookie_matches) == 1
            and int(cookie_matches[0][0]) == RELOAD_FRAME
            and int(cookie_matches[0][2]) == 1,
            "same-path cookie reload trace missing or not replaced")
    after_reload = [row for row in reload_rows
                    if row["frame"] > RELOAD_FRAME]
    require(after_reload and after_reload[0]["reused"] == 0
            and after_reload[0]["callbacks"] == 6,
            "same-path cookie reload did not invalidate the cached cube")
    require(any(row["reused"] == 1 for row in after_reload),
            "cube cache did not recover after cookie reload")
    require(delta(reload_on_img, reload_off_img)["max"] == 0.0,
            "cookie reload reuse image differs from reuse-off")
    require(delta(base_img, reload_on_img)["changed_2"] >= 100,
            "cookie reload did not change the image")
    require(all(row["reused"] == 0 and row["eligible"] == 0
                and row["callbacks"] == 6
                for row in cache_rows(reload_off_log)),
            "cookie reload reuse-off control unexpectedly reused")
    missing_matches = COOKIE_RE.findall(reload_missing_log)
    require(len(missing_matches) == 1
            and int(missing_matches[0][2]) == 0,
            "failed cookie replacement was not rejected")
    require((run / "reload_missing" / "cookie.png").read_bytes()
            == white_cookie.read_bytes(),
            "failed cookie replacement modified the original asset")
    require(delta(base_img, reload_missing_img)["max"] == 0.0,
            "failed cookie replacement changed the rendered image")
    missing_rows = [row for row in cache_rows(reload_missing_log)
                    if row["frame"] > RELOAD_FRAME]
    require(any(row["reused"] == 1 for row in missing_rows),
            "failed cookie replacement invalidated the cache")
    require((run / "reload_on" / "cookie.png.tmp").read_bytes()
            == b"preserve-existing-temp",
            "cookie replacement touched an existing temporary file")
    outside_matches = COOKIE_RE.findall(reload_outside_log)
    require(len(outside_matches) == 1
            and int(outside_matches[0][2]) == 0,
            "out-of-root cookie replacement was not rejected")
    require((run / "reload_outside" / "cookie.png").read_bytes()
            == white_cookie.read_bytes(),
            "out-of-root cookie replacement modified the original asset")
    require(delta(base_img, reload_outside_img)["max"] == 0.0,
            "out-of-root cookie replacement changed the rendered image")

    for hook, value, log in diagnostic_runs:
        rows = cache_rows(log)
        require(all(row["reused"] == 0 and row["eligible"] == 0
                    for row in rows),
                f"{hook}={value!r} still reused the cube")
        if hook == "GX_CUBEMAP_FACE_DEBUG":
            audits = FACE_AUDIT_RE.findall(log)
            require(len(audits) == 6 * len(rows),
                    f"{hook}={value!r} face audits {len(audits)} != "
                    f"6*{len(rows)}")
            require(all(row["callbacks"] == 0 for row in rows),
                    f"{hook}={value!r} unexpectedly invoked face callbacks")
        else:
            require(len(rows) >= 4 and all(row["callbacks"] == 6
                                           for row in rows),
                    f"{hook}={value!r} skipped face callbacks on reuse")

    for tag, log, image in (
        ("sky", sky_reject_log, sky_reject_img),
        ("raw", raw_reject_log, raw_reject_img),
    ):
        rows = cache_rows(log)
        reject_rows = [row for row in rows if row["frame"] == REJECT_FRAME]
        require(reject_rows and reject_rows[0]["ok"] == 0
                and reject_rows[0]["callbacks"] == 1,
                f"{tag} rejection frame not rejected once: {reject_rows}")
        recovered = [row for row in rows if row["frame"] > REJECT_FRAME]
        require(recovered and all(row["ok"] == 1 for row in recovered),
                f"{tag} rejection did not recover")
        require(any(row["reused"] == 1 for row in recovered),
                f"{tag} rejection did not return to reuse")
        reference = sky_clean_img if tag == "sky" else base_img
        require(delta(reference, image)["max"] == 0.0,
                f"{tag} rejection recovery image differs from clean control")
    model_rows = cache_rows(model_reject_log)
    model_reject_rows = [row for row in model_rows
                         if row["frame"] == REJECT_FRAME]
    require(model_reject_rows and model_reject_rows[0]["ok"] == 0
            and model_reject_rows[0]["callbacks"] == 1,
            f"model rejection frame not rejected once: {model_reject_rows}")
    model_recovered = [row for row in model_rows
                       if row["frame"] > REJECT_FRAME]
    require(model_recovered and all(row["ok"] == 1
                                    for row in model_recovered),
            "model rejection did not recover")
    require(any(row["reused"] == 1 for row in model_recovered),
            "model rejection did not return to reuse")
    require(delta(base_img, model_reject_img)["max"] == 0.0,
            "model rejection recovery image differs from clean control")
    zero_rows = cache_rows(zero_reject_log)
    injected_zero = [row for row in zero_rows
                     if row["frame"] == REJECT_FRAME]
    require(len(injected_zero) == 1 and injected_zero[0]["ok"] == 1
            and injected_zero[0]["callbacks"] == 6,
            "zero-eligible raw reject fixture did not complete its "
            "six-callback capture on the injected frame")
    require(delta(zero_clean_img, zero_reject_img)["max"] == 0.0,
            "one-shot raw reject escaped zero-eligible capture")

    metrics = {
        "baseline_rows": len(base_rows),
        "baseline_reused": sum(row["reused"] for row in base_rows),
        "cookie_reload": {
            "on_frame": RELOAD_FRAME,
            "reuse_off_max": delta(reload_on_img, reload_off_img)["max"],
            "changed_pixels_vs_base":
                delta(base_img, reload_on_img)["changed_2"],
            "failed_preserved_max": delta(base_img, reload_missing_img)["max"],
            "outside_preserved_max":
                delta(base_img, reload_outside_img)["max"],
        },
        "diagnostic_variants": len(diagnostic_runs),
        "rejections": {
            "sky_frame": REJECT_FRAME,
            "raw_frame": REJECT_FRAME,
            "model_frame": REJECT_FRAME,
            "sky_recovered_max": delta(sky_clean_img, sky_reject_img)["max"],
            "raw_recovered_max": delta(base_img, raw_reject_img)["max"],
            "model_recovered_max":
                delta(base_img, model_reject_img)["max"],
            "zero_eligible_max": delta(zero_clean_img, zero_reject_img)["max"],
        },
    }
    (run / "report.json").write_text(json.dumps(metrics, indent=2) + "\n")
    print("CUBEMAP_CACHE_AUDIT_CHECK: PASS "
          f"reuse={metrics['baseline_reused']} "
          f"cookie_px={metrics['cookie_reload']['changed_pixels_vs_base']} "
          f"diagnostics={metrics['diagnostic_variants']} "
          f"reject_sky={metrics['rejections']['sky_frame']} "
          f"reject_raw={metrics['rejections']['raw_frame']} "
          f"reject_model={metrics['rejections']['model_frame']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--binary", type=Path, default=audit.BIN)
    args = parser.parse_args()
    target = args.out.resolve()
    target.mkdir(parents=True, exist_ok=True)
    try:
        checks(target, args.binary.resolve())
    except (OSError, RuntimeError) as error:
        print(f"CUBEMAP_CACHE_AUDIT_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
