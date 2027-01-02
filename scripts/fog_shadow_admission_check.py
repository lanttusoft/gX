#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: G25 fog shadow-copy admission gate. A stale or rejected copy must publish
#   an unshadowed march; a multi-to-single cascade transition must reset the
#   count/VP, and point tiles appear only after a current producer write.
"""Check that fog samples only current, successful shadow copies."""

import argparse
import json
from pathlib import Path
import re
import sys
import tempfile

import numpy as np

import audit_common as audit
import transparent_shadow_check as fixture_source


ROOT = audit.ROOT
BIN = audit.BIN
OUT = audit.SCRATCH / "fog_shadow_admission_check"
WIDTH = 1024
HEIGHT = 768
FRAME = 90
TRANSITION_FRAME = 40
SKIP_FROM = 40
ROI_TOP = 0.20
ROI_BOTTOM = 0.95
ROI_X0 = 0.05
ROI_X1 = 0.95
MIN_DIFF_MEAN = 1.0
MIN_DIFF_FRACTION = 0.25
MAX_MATCH_MEAN = 0.2
MAX_MATCH_FRACTION = 0.002
FOG_EFFECT_MIN_MEAN = 0.001
FOG_EFFECT_MIN_CHANGED = 500
FOG_EFFECT_MIN_MAX = 2
FOG_FALLBACK_MAX_MEAN = 0.001
FOG_FALLBACK_MAX_CHANGED = 0.001
#[ai: idea=GX-I366] range/far shadow-only fields in the fog admission trace.
TRACE_RE = re.compile(
    r"FOG_SHADOW: frame=(\d+) csm=(-?\d+) source=(-?\d+) "
    r"requested=(-?\d+) valid_far=([-\d.]+) tiles=(\d+) "
    r"tile0=\(([-\d.]+),([-\d.]+),([-\d.]+),([-\d.]+)\) "
    r"tileRange0=([-\d.]+)")
ATLAS_RE = re.compile(
    r"PTSHADOW: atlas init src=(\d+) max=(\d+) tile=(\d+) "
    r"size=(\d+)x(\d+)")
ATLAS_REJECT_RE = re.compile(
    r"PTSHADOW: atlas init rejected reason=([a-z]+) src=(\d+) "
    r"max=(\d+) tile=(\d+)")


def fixture(point=False, shadows=True, cascades=2):
    document = fixture_source.fixture(False, shadows, point)
    document["csm"]["cascadeCount"] = cascades
    document["state"].update({
        "ENABLE_VOLUME_FOG": True,
        "ENABLE_FOG": False,
    })
    document["fogVolume"].update({
        "density": 0.02,
        "heightFalloff": 1.2,
        "scattering": 1.0,
        "hgAsymmetry": 0.85,
    })
    return document


def sun_off():
    document = fixture(cascades=2)
    document["state"]["ENABLE_SHADOWS"] = False
    document["sun"]["castShadows"] = False
    return document


def point_off():
    document = fixture(point=True)
    document["state"]["ENABLE_POINT_SHADOWS"] = False
    document["lights"][0]["castShadows"] = False
    return document


def capture(run, tag, document, environment=None):
    directory = run / tag
    directory.mkdir()
    preset = run / (tag + ".json")
    preset.write_text(json.dumps(document))
    values = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_DOCK_TRACE": "1",
        "GX_AI_INPUT": "0.2 key 295 1",
        "GX_T_TAA": "0",
        "GX_T_SSR": "0",
        "GX_T_SSAO": "0",
        "GX_T_BLOOM": "0",
        "GX_T_FOG": "0",
        "GX_NO_SETTINGS_SAVE": "1",
        "GX_T_FOG_SHADOW_TRACE": "1",
    }
    values.update(environment or {})
    result = audit.run_scene(
        "--gfx", audit.scene_env(values, clean=True), binary=BIN,
        width=WIDTH, height=HEIGHT, frames=FRAME + 1, shot_frame=FRAME,
        screenshot_dir=directory, timeout=240, check=True,
        extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: no screenshot")
    image = audit.load_rgb(shot)
    x, y, width, height = audit.dock_viewport(log, image.shape[1], image.shape[0])
    return image[y:y + height, x:x + width], log


def roi(image):
    height, width = image.shape[:2]
    mask = np.zeros((height, width), dtype=bool)
    mask[int(height * ROI_TOP):int(height * ROI_BOTTOM),
         int(width * ROI_X0):int(width * ROI_X1)] = True
    return mask


def delta(first, second):
    mask = roi(first)
    difference = np.abs(first - second)
    return (float(difference[mask].mean()),
            float((difference.max(axis=2) > 2.0)[mask].mean()))


def require_match(label, first, second):
    mean, fraction = delta(first, second)
    if mean > MAX_MATCH_MEAN or fraction > MAX_MATCH_FRACTION:
        raise RuntimeError(
            f"{label}: images differ by mean {mean:.3f} "
            f"(allowed {MAX_MATCH_MEAN}) and {fraction:.3%} pixels "
            f"(allowed {MAX_MATCH_FRACTION:.1%})")
    return mean, fraction


def require_difference(label, first, second):
    mean, fraction = delta(first, second)
    if mean < MIN_DIFF_MEAN or fraction < MIN_DIFF_FRACTION:
        raise RuntimeError(
            f"{label}: shadow response too small (mean {mean:.3f}, "
            f"{fraction:.3%} pixels)")
    return mean, fraction


#[ai: idea=GX-I366] fog range fallback must stay below the positive fog-shadow signal.
def require_fog_fallback(label, first, second):
    mask = roi(first)
    difference = np.abs(first.astype(np.int32) - second.astype(np.int32))
    pixels = difference.max(axis=2)[mask]
    mean = float(difference[mask].mean())
    changed = float((pixels > 0).mean())
    maximum = int(pixels.max()) if pixels.size else 0
    if mean > FOG_FALLBACK_MAX_MEAN or changed > FOG_FALLBACK_MAX_CHANGED:
        raise RuntimeError(
            f"{label}: fog range fallback differs (mean {mean:.6f}, "
            f"changed {changed:.6%}, max {maximum})")
    return mean, changed, maximum


#[ai: idea=GX-I366] fog-only point-shadow effect control with a small signal floor.
def require_fog_effect(label, first, second):
    mask = roi(first)
    difference = np.abs(first.astype(np.int32) - second.astype(np.int32))
    pixels = difference.max(axis=2)[mask]
    mean = float(difference[mask].mean())
    changed = int((pixels > 0).sum())
    maximum = int(pixels.max()) if pixels.size else 0
    if (mean < FOG_EFFECT_MIN_MEAN or changed < FOG_EFFECT_MIN_CHANGED
            or maximum < FOG_EFFECT_MIN_MAX):
        raise RuntimeError(
            f"{label}: fog shadow response too small (mean {mean:.4f}, "
            f"changed {changed} px, max {maximum})")
    return mean, changed, maximum


def admission(log):
    matches = TRACE_RE.findall(log or "")
    if not matches:
        raise RuntimeError("no FOG_SHADOW trace")
    frame, csm, source, requested, valid_far, tiles, u0, far, layer, has, \
        tile_range = matches[-1]
    return {
        "frame": int(frame),
        "csm": int(csm),
        "source": int(source),
        "requested": int(requested),
        "valid_far": float(valid_far),
        "tiles": int(tiles),
        "tile_u0": float(u0),
        "tile_far": float(far),
        "tile_layer": float(layer),
        "tile_has": float(has),
        "tile_range": float(tile_range),
    }


def require_admission(label, log, **expected):
    fields = admission(log)
    if fields["frame"] != FRAME:
        raise RuntimeError(f"{label}: stale trace frame {fields['frame']}")
    for key, value in expected.items():
        if abs(float(fields[key]) - float(value)) > 0.001:
            raise RuntimeError(
                f"{label}: {key}={fields[key]} expected {value} ({fields})")
    return fields


#[ai: idea=GX-I247, reason="atlas fit and transactional init witnesses"]
def atlas_init(log):
    matches = ATLAS_RE.findall(log or "")
    if not matches:
        raise RuntimeError("no PTSHADOW atlas init trace")
    src, max_texture, tile, width, height = (
        int(value) for value in matches[-1])
    if max_texture <= 0 or tile <= 0:
        raise RuntimeError(
            f"invalid point atlas tx extent src={src} max={max_texture} "
            f"tile={tile}")
    if width != 6 * 4 * tile or height != tile:
        raise RuntimeError(
            f"point atlas size {width}x{height} does not match tile {tile}")
    if width > max_texture or height > max_texture:
        raise RuntimeError(
            f"point atlas {width}x{height} exceeds maxTextureSize "
            f"{max_texture}")
    expected = min(src, max_texture // 24)
    if tile != expected:
        raise RuntimeError(
            f"point atlas tile {tile} != fitted {expected} "
            f"(src={src}, max={max_texture})")
    return {
        "src": src,
        "max_texture": max_texture,
        "tile": tile,
        "width": width,
        "height": height,
    }


def require_atlas_retry(label, log, reason):
    match = ATLAS_REJECT_RE.search(log or "")
    if not match:
        raise RuntimeError(f"{label}: no PTSHADOW atlas init rejection trace")
    if match.group(1) != reason:
        raise RuntimeError(
            f"{label}: rejected reason={match.group(1)} expected {reason}")
    init_at = (log or "").find("PTSHADOW: atlas init src=")
    if init_at < 0 or match.start() >= init_at:
        raise RuntimeError(f"{label}: rejection did not precede successful init")
    return atlas_init(log)


#[ai: idea=GX-I366] live fog point-range fallback and positive range/difference controls.
def checks(out, binary):
    global BIN
    BIN = binary
    out.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    csm_two, csm_two_log = capture(run, "csm_two", fixture(cascades=2))
    csm_two_fields = require_admission(
        "csm two", csm_two_log, csm=2, requested=2, tiles=0)
    csm_one, csm_one_log = capture(run, "csm_one", fixture(cascades=1))
    csm_one_fields = require_admission(
        "csm one", csm_one_log, csm=1, requested=1, tiles=0)
    csm_three, csm_three_log = capture(
        run, "csm_three", fixture(cascades=3))
    csm_three_fields = require_admission(
        "csm three", csm_three_log, csm=3, requested=3, tiles=0)
    if csm_two_fields["valid_far"] < 100.0:
        raise RuntimeError(
            f"csm two: valid_far={csm_two_fields['valid_far']} is too short")
    if csm_one_fields["valid_far"] < 100.0:
        raise RuntimeError(
            f"csm one: valid_far={csm_one_fields['valid_far']} is too short")

    transition, transition_log = capture(
        run, "csm_transition", fixture(cascades=2),
        {"GX_T_CSM_TRANSITION": f"{TRANSITION_FRAME}:1"})
    require_admission("csm transition", transition_log, csm=1, requested=1)
    require_match("multi-to-single reset", transition, csm_one)

    missing, missing_log = capture(
        run, "csm_missing", fixture(cascades=4),
        {"GX_T_CSM_STORAGE": "0"})
    require_admission("csm missing storage", missing_log, csm=1, requested=4)
    require_match("single-map source", missing, csm_one)

    off, off_log = capture(run, "sun_off", sun_off())
    require_admission("sun off", off_log, csm=0, requested=2, valid_far=0)
    require_difference("sun shadows", csm_two, off)

    skip, skip_log = capture(
        run, "sun_skip", fixture(cascades=2),
        {"GX_T_SHADOW_SKIP_SUN": str(SKIP_FROM)})
    require_admission("sun skip", skip_log, csm=0, requested=2)
    require_match("sun skip fallback", skip, off)

    fail, fail_log = capture(
        run, "csm_copy_fail", fixture(cascades=2),
        {"GX_T_FOG_CSM_COPY_FAIL": "1"})
    fail_fields = require_admission(
        "csm copy fail", fail_log, csm=1, requested=2)
    if not (0.0 < fail_fields["valid_far"] < csm_two_fields["valid_far"]):
        raise RuntimeError(
            "csm copy fail: valid_far does not stop at the admitted split "
            f"({fail_fields['valid_far']} vs {csm_two_fields['valid_far']})")

    attach_fail, attach_fail_log = capture(
        run, "csm_attach_fail", fixture(cascades=3),
        {"GX_T_FOG_CSM_ATTACH_FAIL": "2",
         "GX_T_FOG_CSM_COPY_TRACE": "1"})
    attach_fields = require_admission(
        "csm attach fail", attach_fail_log, requested=3)
    if attach_fields["csm"] != 2:
        raise RuntimeError(
            f"csm attach fail: admitted {attach_fields['csm']} cascades, "
            "expected the prefix before the rejected attach")
    if not (0.0 < attach_fields["valid_far"] < csm_three_fields["valid_far"]):
        raise RuntimeError(
            "csm attach fail: valid_far does not stop at the rejected layer "
            f"({attach_fields['valid_far']} vs "
            f"{csm_three_fields['valid_far']})")
    if "FOG_CSM_COPY: cascade=2 attach_failed=1" not in attach_fail_log:
        raise RuntimeError("csm attach fail: rejection trace missing")

    point_on, point_on_log = capture(run, "point_on", fixture(point=True))
    require_admission("point on", point_on_log, tiles=1, requested=2,
                      tile_far=30.0, tile_layer=0.0, tile_has=1.0,
                      tile_range=0.0)
    default_atlas = atlas_init(point_on_log)
    point_off_image, point_off_log = capture(run, "point_off", point_off())
    require_admission("point off", point_off_log, tiles=0)
    require_difference("point shadows", point_on, point_off_image)
    point_fog_off, point_fog_off_log = capture(
        run, "point_fog_off", fixture(point=True),
        {"GX_T_FOGPTSHADOW": "0"})
    require_admission("point fog off", point_fog_off_log, tiles=0)
    fog_shadows = require_fog_effect(
        "point fog shadows", point_on, point_fog_off)
    point_range_on_doc = fixture(point=True)
    point_range_on_doc["lights"][0]["shadowRange"] = 25.0
    point_range_on_image, point_range_on_log = capture(
        run, "point_range_on", point_range_on_doc)
    require_admission("point range on", point_range_on_log, tiles=1,
                      requested=2, tile_far=30.0, tile_layer=0.0,
                      tile_has=1.0, tile_range=25.0)
    range_positive = require_fog_effect(
        "point range positive", point_range_on_image, point_fog_off)
    require_match("point range positive", point_range_on_image, point_on)
    point_range_doc = fixture(point=True)
    point_range_doc["lights"][0]["shadowRange"] = 0.01
    point_range_image, point_range_log = capture(
        run, "point_range", point_range_doc)
    require_admission("point range", point_range_log, tiles=1, requested=2,
                      tile_far=30.0, tile_layer=0.0, tile_has=1.0,
                      tile_range=0.01)
    range_fallback = require_fog_fallback(
        "point range fallback", point_range_image, point_off_image)

    point_cap, point_cap_log = capture(
        run, "point_cap8192", fixture(point=True),
        {"GX_T_FOG_PT_ATLAS_MAX_TEX": "8192"})
    require_admission("point cap8192", point_cap_log, tiles=1, requested=2,
                      tile_far=30.0, tile_layer=0.0, tile_has=1.0)
    cap_atlas = atlas_init(point_cap_log)
    if cap_atlas["max_texture"] > 8192:
        raise RuntimeError(
            f"point cap8192: maxTextureSize {cap_atlas['max_texture']} "
            "did not fit 8192")
    if default_atlas["max_texture"] >= 12288 and cap_atlas["tile"] != 341:
        raise RuntimeError(
            f"point cap8192: tile {cap_atlas['tile']} != 341 "
            f"(default max={default_atlas['max_texture']})")
    require_difference("point cap8192", point_cap, point_off_image)

    point_cap_fail, point_cap_fail_log = capture(
        run, "point_cap23", fixture(point=True),
        {"GX_T_FOG_PT_ATLAS_MAX_TEX": "23"})
    require_admission("point cap23 fallback", point_cap_fail_log, tiles=0)
    if "PTSHADOW: atlas init rejected reason=capacity" not in \
            point_cap_fail_log:
        raise RuntimeError("point cap23: capacity rejection trace missing")
    if "PTSHADOW: atlas init src=" in point_cap_fail_log:
        raise RuntimeError("point cap23: atlas initialized above texture cap")
    require_match("point cap23 fallback", point_cap_fail, point_fog_off)

    retry_arms = (
        ("storage", "GX_T_FOG_PT_ATLAS_STORAGE_FAIL_ONCE", "1", "storage"),
        ("fbo_atlas", "GX_T_FOG_PT_ATLAS_FBO_FAIL_ONCE", "1", "fbo"),
        ("fbo_source", "GX_T_FOG_PT_ATLAS_FBO_FAIL_ONCE", "2", "fbo"),
        ("incomplete", "GX_T_FOG_PT_ATLAS_INCOMPLETE_FAIL_ONCE", "1",
         "incomplete"),
    )
    for tag, hook, value, reason in retry_arms:
        retry_image, retry_log = capture(
            run, f"point_init_{tag}", fixture(point=True), {hook: value})
        require_admission(
            f"point init retry {tag}", retry_log, tiles=1, requested=2,
            tile_far=30.0, tile_layer=0.0, tile_has=1.0)
        require_atlas_retry(f"point init retry {tag}", retry_log, reason)
        require_match(f"point init retry {tag}", retry_image, point_on)

    point_skip, point_skip_log = capture(
        run, "point_skip", fixture(point=True),
        {"GX_T_SHADOW_SKIP_POINT": str(SKIP_FROM)})
    require_admission("point skip", point_skip_log, tiles=0)
    require_match("point skip fallback", point_skip, point_off_image)

    point_fail, point_fail_log = capture(
        run, "point_copy_fail", fixture(point=True),
        {"GX_T_FOG_PT_COPY_FAIL": "0"})
    require_admission("point copy fail", point_fail_log, tiles=0)

    point_face_fail, point_face_log = capture(
        run, "point_face_fail", fixture(point=True),
        {"GX_T_FOG_PT_COPY_FACE_FAIL": "3",
         "GX_T_FOG_PT_COPY_TRACE": "1"})
    require_admission("point face fail", point_face_log, tiles=0)
    require_match("point face fail fallback", point_face_fail, point_fail)

    point_attach_fail, point_attach_log = capture(
        run, "point_attach_fail", fixture(point=True),
        {"GX_T_FOG_PT_ATTACH_FAIL": "3",
         "GX_T_FOG_PT_COPY_TRACE": "1"})
    require_admission("point attach fail", point_attach_log, tiles=0)
    require_match("point attach fail fallback", point_attach_fail, point_fail)

    print("FOG_SHADOW_ADMISSION_CHECK: PASS "
          f"csm transition={delta(transition, csm_one)[0]:.3f} "
          f"missing={delta(missing, csm_one)[0]:.3f} "
          f"sun skip={delta(skip, off)[0]:.3f} "
          f"point skip={delta(point_skip, point_off_image)[0]:.3f} "
          f"fog shadows={fog_shadows[0]:.4f}/{fog_shadows[1]}px/"
          f"{fog_shadows[2]}max "
          f"range on={range_positive[0]:.4f}/{range_positive[1]}px/"
          f"{range_positive[2]}max "
          f"range fallback mean={range_fallback[0]:.4f} "
          f"changed={range_fallback[1] * 100:.4f}% "
          f"max={range_fallback[2]}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"FOG_SHADOW_ADMISSION_CHECK: missing binary {args.binary}",
              file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            checks(args.out.resolve(), args.binary.resolve())
    except (OSError, RuntimeError) as error:
        print(f"FOG_SHADOW_ADMISSION_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
