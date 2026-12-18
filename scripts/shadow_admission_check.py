#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: L05 shadow current-write admission gate. A warm producer is suppressed and
#   the consumer must fall back to lit transport, not sample the retained map;
#   a CSM-shaped light without array storage must upload the single-map VP/count.
"""Check that forward shadows require current-frame production."""

import argparse
import json
from pathlib import Path
import sys
import tempfile

import numpy as np

import audit_common as audit
import transparent_shadow_check as fixture_source


ROOT = audit.ROOT
BIN = audit.BIN
OUT = audit.SCRATCH / "shadow_admission_check"
WIDTH = 1024
HEIGHT = 768
FRAME = 40
SKIP_FROM = 20
SHADOW_DELTA = 15.0
ROI_TOP = 0.30
ROI_BOTTOM = 0.95
ROI_X0 = 0.05
ROI_X1 = 0.95
MIN_SHADOW_PX = 800
MAX_MATCH_MEAN = 0.5
MAX_MATCH_FRACTION = 0.01


def fixture(point, shadows, cascades=2):
    document = fixture_source.fixture(False, shadows, point)
    document["csm"]["cascadeCount"] = cascades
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
        "GX_T_SHADOW_ADMIT_TRACE": "1",
        "GX_T_FOG_SHADOW_TRACE": "1",
    }
    values.update(environment or {})
    result = audit.run_scene(
        "--gfx", audit.scene_env(values, clean=True), binary=BIN,
        width=WIDTH, height=HEIGHT, frames=FRAME + 1, shot_frame=FRAME,
        screenshot_dir=directory, timeout=180, check=True,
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


def shadow_pixels(lit, shadowed):
    delta = lit.mean(axis=2) - shadowed.mean(axis=2)
    return int(((delta > SHADOW_DELTA) & roi(lit)).sum())


def delta(first, second):
    mask = roi(first)
    difference = np.abs(first - second)
    return (float(difference[mask].mean()),
            float((difference.max(axis=2) > 2.0)[mask].mean()))


def admission(log):
    lines = [line for line in log.splitlines() if "SHADOW_ADMIT:" in line]
    if not lines:
        raise RuntimeError("no SHADOW_ADMIT trace")
    fields = {}
    for token in lines[-1].split("SHADOW_ADMIT:", 1)[1].split():
        key, value = token.split("=", 1)
        fields[key] = int(value)
    return fields


def require_current(label, log, sun=None, cascades=None, point=None,
                    requested=None, surface=None, slots=None):
    fields = admission(log)
    for key, expected in (("sun", sun), ("cascades", cascades),
                          ("point", point), ("requested", requested),
                          ("surface", surface), ("slots", slots)):
        if expected is not None and fields.get(key) != expected:
            raise RuntimeError(
                f"{label}: {key}={fields.get(key)} expected {expected} "
                f"({fields})")
    return fields


def fog_admission(log):
    lines = [line for line in log.splitlines() if "FOG_SHADOW:" in line]
    if not lines:
        raise RuntimeError("no FOG_SHADOW trace")
    fields = {}
    for token in lines[-1].split("FOG_SHADOW:", 1)[1].split():
        if "=" not in token or token.startswith("tile0="):
            continue
        key, value = token.split("=", 1)
        try:
            fields[key] = int(value)
        except ValueError:
            fields[key] = float(value)
    return fields


def require_fog(label, log, csm=None, tiles=None, source=None,
                valid_far_max=None):
    fields = fog_admission(log)
    for key, expected in (("csm", csm), ("tiles", tiles),
                          ("source", source)):
        if expected is not None and fields.get(key) != expected:
            raise RuntimeError(
                f"{label}: fog {key}={fields.get(key)} expected {expected} "
                f"({fields})")
    if valid_far_max is not None and fields.get("valid_far", 0.0) > valid_far_max:
        raise RuntimeError(
            f"{label}: fog valid_far={fields.get('valid_far')} above "
            f"{valid_far_max} ({fields})")
    return fields


def point_pair_fixture():
    document = fixture(True, True)
    second = json.loads(json.dumps(document["lights"][0]))
    second["pos"] = [-3.0, 4.0, -3.0]
    second["color"] = [255, 220, 180, 255]
    document["lights"].append(second)
    return document


def cutout_point_pair_fixture():
    document = point_pair_fixture()
    document["models"][1]["params"].update(enableAlphaTest=True,
                                           alphaCutoff=0.1)
    return document


def layered_point_pair_fixture():
    document = fixture_source.fixture(False, True, True, layered=True)
    second = json.loads(json.dumps(document["lights"][0]))
    second["pos"] = [-3.0, 4.0, -3.0]
    second["color"] = [255, 220, 180, 255]
    document["lights"].append(second)
    return document


def with_volume_fog(document):
    document["state"]["ENABLE_VOLUME_FOG"] = True
    return document


#ai: GX-I215 — far-CSM depth-only admission and native layer readback witness.
def pbr_fixture(shadows, cascades, splits):
    document = fixture(False, shadows, cascades)
    document["state"]["shaderQuality"] = 1
    for entry in document["models"]:
        entry["params"]["usePBR"] = True
        entry["params"]["lightingModel"] = 4
    for index, value in enumerate(splits):
        document["csm"][f"distance{index}"] = value
    return document


def require_csm_dump(directory, frame, cascades):
    hashes = set()
    for layer in range(1, cascades):
        path = directory / f"csm_layer{layer}_{frame:06d}.gxrt"
        if not path.is_file():
            raise RuntimeError(f"missing CSM depth dump for layer {layer}")
        payload = path.read_bytes()
        if payload[:8] != b"GXRTF32\x00":
            raise RuntimeError("bad CSM depth dump magic")
        width, height, channels = (int(v) for v in
                                   np.frombuffer(payload[8:20], "<u4"))
        values = np.frombuffer(payload[20:], "<f4")
        if (width, height, channels) != (1024, 1024, 1):
            raise RuntimeError(
                f"layer {layer} bad dump extent {width}x{height}x{channels}")
        if values.size != width * height or not np.isfinite(values).all():
            raise RuntimeError(f"layer {layer} invalid depth payload")
        if float(values.min()) < 0.0 or float(values.max()) > 1.0:
            raise RuntimeError(f"layer {layer} depth outside [0,1]")
        nonclear = int((values < 0.999999).sum())
        if nonclear < 1000:
            raise RuntimeError(
                f"layer {layer} depth readback has too little geometry "
                f"({nonclear} px)")
        hashes.add(values.tobytes())
    if len(hashes) != cascades - 1:
        raise RuntimeError("CSM layers contain duplicate depth images")


def require_match(label, first, second, allowed_mean=MAX_MATCH_MEAN,
                  allowed_fraction=MAX_MATCH_FRACTION):
    mean, fraction = delta(first, second)
    if mean > allowed_mean or fraction > allowed_fraction:
        raise RuntimeError(
            f"{label}: images differ by mean {mean:.3f} "
            f"(allowed {allowed_mean}) and {fraction:.3%} pixels "
            f"(allowed {allowed_fraction:.1%})")
    return mean, fraction


def require_shadow(label, lit, shadowed, minimum=MIN_SHADOW_PX):
    count = shadow_pixels(lit, shadowed)
    if count < minimum:
        raise RuntimeError(f"{label}: shadow too small ({count} px)")
    return count


def checks(out, binary):
    global BIN
    BIN = binary
    out.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    sun_on, sun_on_log = capture(run, "sun_single_on",
                                 fixture(False, True, 1))
    sun_off, _ = capture(run, "sun_off", fixture(False, False, 1))
    sun_count = require_shadow("single-map sun", sun_off, sun_on)
    require_current("single-map sun", sun_on_log, sun=1, cascades=1,
                    requested=1)

    sun_skip, sun_skip_log = capture(
        run, "sun_skip", fixture(False, True, 1),
        {"GX_T_SHADOW_SKIP_SUN": str(SKIP_FROM)})
    require_current("sun skip", sun_skip_log, sun=0, cascades=0,
                    requested=1)
    require_match("sun skip fallback", sun_skip, sun_off)

    sun_zero_vao, sun_zero_vao_log = capture(
        run, "sun_zero_vao", fixture(False, True, 1),
        {"GX_T_MODEL_ZERO_VAO_FRAME": "20:41"})
    require_current("sun zero vao", sun_zero_vao_log, sun=0, cascades=0,
                    requested=1)
    require_match("sun zero vao fallback", sun_zero_vao, sun_off)
    if "SUN_SHADOW_BUILD:" not in sun_zero_vao_log:
        raise RuntimeError("sun zero vao: no producer trace")
    sun_zero_vao_recover, sun_zero_vao_recover_log = capture(
        run, "sun_zero_vao_recover", fixture(False, True, 1),
        {"GX_T_MODEL_ZERO_VAO_FRAME": "20:30"})
    require_current("sun zero vao recover", sun_zero_vao_recover_log,
                    sun=1, cascades=1, requested=1)
    require_match("sun zero vao recover", sun_zero_vao_recover, sun_on)

    csm_on, csm_on_log = capture(run, "sun_csm_on",
                                 fixture(False, True, 4))
    require_current("csm four", csm_on_log, sun=1, cascades=4,
                    requested=4)
    require_shadow("csm four", sun_off, csm_on)

    csm_missing, csm_missing_log = capture(
        run, "sun_csm_missing", fixture(False, True, 4),
        {"GX_T_CSM_STORAGE": "0"})
    require_current("csm missing storage", csm_missing_log, sun=1,
                    cascades=1, requested=4)
    require_match("csm single-map fallback", csm_missing, sun_on)

    #ai: GX-I215 — PBR/CSM receivers must render and sample far layers. The
    #    old color-only target guard skipped every depth-only cascade >= 1.
    far_off, _ = capture(
        run, "sun_far_off",
        pbr_fixture(False, 2, (2.0, 30.0, 60.0, 100.0)))
    far_on, far_on_log = capture(
        run, "sun_far_on",
        pbr_fixture(True, 2, (2.0, 30.0, 60.0, 100.0)))
    require_current("csm far two", far_on_log, sun=1, cascades=2,
                    requested=2)
    far_count = require_shadow("csm far two", far_off, far_on)
    layer_counts = {}
    dump_dir = None
    for layer, splits in (
        (1, (2.0, 30.0, 60.0, 100.0)),
        (2, (2.0, 3.0, 30.0, 100.0)),
        (3, (2.0, 3.0, 4.0, 100.0)),
    ):
        environment = None
        if layer == 3:
            dump_dir = run / "csm_depth_dump"
            dump_dir.mkdir()
            environment = {
                "GX_T_CSM_DEPTH_DUMP": str(dump_dir),
                "GX_T_CSM_DEPTH_DUMP_FRAME": str(FRAME),
            }
        image, log = capture(
            run, f"sun_far_layer{layer}", pbr_fixture(True, 4, splits),
            environment)
        require_current(f"csm layer {layer}", log, sun=1, cascades=4,
                        requested=4)
        layer_counts[layer] = require_shadow(
            f"csm layer {layer}", far_off, image)
        if layer == 3:
            if "CSM_DEPTH_DUMP: frame=40 layer=1" not in log:
                raise RuntimeError("CSM depth dump did not execute")
    require_csm_dump(dump_dir, FRAME, 4)

    point_on, point_on_log = capture(run, "point_on",
                                     fixture(True, True))
    point_off, _ = capture(run, "point_off", fixture(True, False))
    point_count = require_shadow("point", point_off, point_on)
    require_current("point", point_on_log, point=1)

    point_skip, point_skip_log = capture(
        run, "point_skip", fixture(True, True),
        {"GX_T_SHADOW_SKIP_POINT": str(SKIP_FROM)})
    require_current("point skip", point_skip_log, point=0)
    require_match("point skip fallback", point_skip, point_off)

    point_cap256, point_cap256_log = capture(
        run, "point_cap256", fixture(True, True),
        {"GX_T_POINT_SHADOW_MAX_LAYERS": "256"})
    if ("POINT_SHADOW_LIMIT: max_layers=256 admitted_lights=42 "
            "engine_lights=64") not in point_cap256_log:
        raise RuntimeError("point cap256: limit admission trace missing")
    if ("point shadow array created: 512x512 layers=252") not in point_cap256_log:
        raise RuntimeError("point cap256: array was not clamped to 42 lights")
    require_current("point cap256", point_cap256_log, point=1)
    require_shadow("point cap256", point_off, point_cap256)

    point_cap6, point_cap6_log = capture(
        run, "point_cap6", fixture(True, True),
        {"GX_T_POINT_SHADOW_MAX_LAYERS": "6"})
    if ("POINT_SHADOW_LIMIT: max_layers=6 admitted_lights=1 "
            "engine_lights=64") not in point_cap6_log:
        raise RuntimeError("point cap6: limit admission trace missing")
    if ("point shadow array created: 512x512 layers=6 tex=") not in point_cap6_log:
        raise RuntimeError("point cap6: six layers did not admit one light")
    require_current("point cap6", point_cap6_log, point=1)
    require_shadow("point cap6", point_off, point_cap6)

    point_cap5, point_cap5_log = capture(
        run, "point_cap5", fixture(True, True),
        {"GX_T_POINT_SHADOW_MAX_LAYERS": "5"})
    if ("POINT_SHADOW_LIMIT: max_layers=5 admitted_lights=0 "
            "engine_lights=64") not in point_cap5_log:
        raise RuntimeError("point cap5: unsupported limit trace missing")
    if "point shadow array created:" in point_cap5_log:
        raise RuntimeError("point cap5: allocated without a complete light")
    require_current("point cap5", point_cap5_log, point=0)
    require_match("point cap5 fallback", point_cap5, point_off)

    point_retry, point_retry_log = capture(
        run, "point_retry", fixture(True, True),
        {"GX_T_POINT_SHADOW_MAX_LAYERS": "256",
         "GX_T_POINT_SHADOW_PLACEHOLDER_FIRST": "1",
         "GX_T_POINT_SHADOW_STORAGE_FAIL_ONCE": "1",
         "GX_T_POINT_SHADOW_FBO_FAIL_ONCE": "1"})
    storage_fail = ("POINT_SHADOW: candidate rejected reason=storage "
                    "layers=252 size=512 keeping=placeholder")
    fbo_fail = ("POINT_SHADOW: candidate rejected reason=fbo "
                "layers=252 size=512 keeping=placeholder")
    for marker in ("point shadow placeholder created: 8x8 layers=1",
                   storage_fail, fbo_fail,
                   "point shadow array created: 512x512 layers=252"):
        if marker not in point_retry_log:
            raise RuntimeError(f"point retry: missing marker {marker!r}")
    if not (point_retry_log.index("point shadow placeholder created:")
            < point_retry_log.index(storage_fail)
            < point_retry_log.index(fbo_fail)
            < point_retry_log.index(
                "point shadow array created: 512x512 layers=252")):
        raise RuntimeError("point retry: candidate order did not preserve placeholder")
    require_current("point retry", point_retry_log, point=1)
    require_shadow("point retry", point_off, point_retry)

    #ai: P1-4 — reject the far cascade and publish only the accepted prefix;
    #    the surface shader and fog copies must both see the same prefix.
    fog = {"GX_T_FOG": "1", "GX_T_SHADOW_BUILD_TRACE": "1"}
    sun_off_fog, _ = capture(run, "sun_off_fog",
                             with_volume_fog(fixture(False, False, 4)), fog)
    sun_fail_far, sun_fail_far_log = capture(
        run, "sun_fail_far", with_volume_fog(fixture(False, True, 4)),
        {**fog, "GX_T_SHADOW_FAIL_SUN_LAYER": "2"})
    require_current("sun fail far", sun_fail_far_log, sun=1, cascades=2,
                    surface=2, requested=4)
    require_fog("sun fail far", sun_fail_far_log, csm=2, source=2,
                valid_far_max=100.0)
    require_shadow("sun fail far prefix", sun_off_fog, sun_fail_far)

    sun_fail_first, sun_fail_first_log = capture(
        run, "sun_fail_first", with_volume_fog(fixture(False, True, 4)),
        {**fog, "GX_T_SHADOW_FAIL_SUN_LAYER": "0"})
    require_current("sun fail first", sun_fail_first_log, sun=0, cascades=0,
                    surface=0, requested=4)
    require_fog("sun fail first", sun_fail_first_log, csm=0, source=0)
    require_match("sun fail first fallback", sun_fail_first, sun_off_fog)
    if "SUN_SHADOW_BUILD:" not in sun_fail_far_log:
        raise RuntimeError("sun fail far: no producer trace")
    if "accepted=0 admitted=2" not in sun_fail_far_log:
        raise RuntimeError("sun fail far: producer did not publish prefix 2")
    if "accepted=0 admitted=0" not in sun_fail_first_log:
        raise RuntimeError("sun fail first: producer published a failed map")

    #ai: P1-4 — one failed face invalidates its slot while the neighboring
    #    valid slot stays admitted (positive control).
    pair_on, pair_on_log = capture(
        run, "point_pair_on", with_volume_fog(point_pair_fixture()), fog)
    require_current("point pair", pair_on_log, point=2, slots=3)
    require_fog("point pair", pair_on_log, tiles=2)
    pair_fail, pair_fail_log = capture(
        run, "point_pair_fail", with_volume_fog(point_pair_fixture()),
        {**fog, "GX_T_SHADOW_FAIL_POINT_SLOT": "0",
         "GX_T_SHADOW_FAIL_POINT_FACE": "3"})
    require_current("point pair fail", pair_fail_log, point=1, slots=2)
    require_fog("point pair fail", pair_fail_log, tiles=1)
    if "POINT_SHADOW_BUILD:" not in pair_fail_log:
        raise RuntimeError("point pair fail: no producer trace")
    if "slot=0" not in pair_fail_log or "accepted=0" not in pair_fail_log:
        raise RuntimeError("point pair fail: failed slot was published")

    #ai: GX-I215 F05 — checked attachments leave old complete layers bound;
    #   the producer must reject the affected slot/prefix and recover exactly.
    sun_on_fog, sun_on_fog_log = capture(
        run, "sun_on_fog", with_volume_fog(fixture(False, True, 4)), fog)
    require_current("sun on fog", sun_on_fog_log, sun=1, cascades=4,
                    surface=4, requested=4)
    require_fog("sun on fog", sun_on_fog_log, csm=4, source=4)
    sun_bad_attach, sun_bad_attach_log = capture(
        run, "sun_bad_attach", with_volume_fog(fixture(False, True, 4)),
        {**fog, "GX_T_SHADOW_BAD_SUN_ATTACH": "2:20:41"})
    require_current("sun bad attach", sun_bad_attach_log, sun=1,
                    cascades=2, surface=2, requested=4)
    require_fog("sun bad attach", sun_bad_attach_log, csm=2, source=2,
                valid_far_max=100.0)
    require_match("sun bad attach prefix", sun_bad_attach, sun_fail_far)
    if "accepted=0 admitted=2" not in sun_bad_attach_log:
        raise RuntimeError("sun bad attach: producer published rejected layer")
    sun_bad_attach_recover, sun_bad_attach_recover_log = capture(
        run, "sun_bad_attach_recover", with_volume_fog(fixture(False, True, 4)),
        {**fog, "GX_T_SHADOW_BAD_SUN_ATTACH": "2:20:30"})
    require_current("sun bad attach recovery", sun_bad_attach_recover_log,
                    sun=1, cascades=4, surface=4, requested=4)
    require_fog("sun bad attach recovery", sun_bad_attach_recover_log,
                csm=4, source=4)
    require_match("sun bad attach recovery", sun_bad_attach_recover,
                  sun_on_fog)

    sun_raw_reject, sun_raw_reject_log = capture(
        run, "sun_raw_reject", fixture(False, True, 1),
        {"GX_T_SHADOW_REJECT_SUN_RAW": "0:20:41"})
    require_current("sun raw reject", sun_raw_reject_log, sun=0,
                    cascades=0, requested=1)
    require_match("sun raw reject fallback", sun_raw_reject, sun_off)
    sun_raw_recover, sun_raw_recover_log = capture(
        run, "sun_raw_recover", fixture(False, True, 1),
        {"GX_T_SHADOW_REJECT_SUN_RAW": "0:20:30"})
    require_current("sun raw recovery", sun_raw_recover_log, sun=1,
                    cascades=1, requested=1)
    require_match("sun raw recovery", sun_raw_recover, sun_on)

    point_bad_attach, point_bad_attach_log = capture(
        run, "point_bad_attach", with_volume_fog(point_pair_fixture()),
        {**fog, "GX_T_SHADOW_BAD_POINT_ATTACH": "3:20:41"})
    require_current("point bad attach", point_bad_attach_log, point=1,
                    slots=2)
    require_fog("point bad attach", point_bad_attach_log, tiles=1)
    if ("POINT_SHADOW_BUILD:" not in point_bad_attach_log
            or "slot=0" not in point_bad_attach_log
            or "accepted=0" not in point_bad_attach_log):
        raise RuntimeError("point bad attach: failed slot was published")
    require_match("point bad attach prefix", point_bad_attach, pair_fail)
    point_bad_attach_recover, point_bad_attach_recover_log = capture(
        run, "point_bad_attach_recover",
        with_volume_fog(point_pair_fixture()),
        {**fog, "GX_T_SHADOW_BAD_POINT_ATTACH": "3:20:30"})
    require_current("point bad attach recovery",
                    point_bad_attach_recover_log, point=2, slots=3)
    require_fog("point bad attach recovery",
                point_bad_attach_recover_log, tiles=2)
    require_match("point bad attach recovery", point_bad_attach_recover,
                  pair_on)

    cutout_pair_on, cutout_pair_on_log = capture(
        run, "point_cutout_on", with_volume_fog(cutout_point_pair_fixture()),
        fog)
    require_current("point cutout on", cutout_pair_on_log, point=2, slots=3)
    point_raw, point_raw_log = capture(
        run, "point_cutout_raw_reject",
        with_volume_fog(cutout_point_pair_fixture()),
        {**fog, "GX_T_SHADOW_REJECT_POINT_RAW": "3:20:41"})
    require_current("point cutout raw reject", point_raw_log, point=1,
                    slots=2)
    require_fog("point cutout raw reject", point_raw_log, tiles=1)
    if ("POINT_SHADOW_BUILD:" not in point_raw_log
            or "slot=0" not in point_raw_log
            or "accepted=0" not in point_raw_log):
        raise RuntimeError("point cutout raw reject: failed slot was published")
    require_match("point cutout raw reject prefix", point_raw, pair_fail)
    point_raw_recover, point_raw_recover_log = capture(
        run, "point_cutout_raw_recover",
        with_volume_fog(cutout_point_pair_fixture()),
        {**fog, "GX_T_SHADOW_REJECT_POINT_RAW": "3:20:30"})
    require_current("point cutout raw recovery", point_raw_recover_log,
                    point=2, slots=3)
    require_match("point cutout raw recovery", point_raw_recover,
                  cutout_pair_on)

    layered_env = {"GX_GL43_CONTEXT": "1", "GX_LAYERED_SHADOWS": "1"}
    layered_on, layered_on_log = capture(
        run, "point_layered_on",
        with_volume_fog(layered_point_pair_fixture()),
        {**fog, **layered_env})
    if "LAYERED_SHADOWS: active" not in layered_on_log:
        raise RuntimeError("layered point shadows did not activate")
    require_current("point layered on", layered_on_log, point=2, slots=3)
    require_fog("point layered on", layered_on_log, tiles=2)
    layered_raw, layered_raw_log = capture(
        run, "point_layered_raw_reject",
        with_volume_fog(layered_point_pair_fixture()),
        {**fog, **layered_env, "GX_T_SHADOW_REJECT_LAYERED_RAW": "0:20:41"})
    require_current("point layered raw reject", layered_raw_log, point=1,
                    slots=2)
    require_fog("point layered raw reject", layered_raw_log, tiles=1)
    if ("POINT_SHADOW_BUILD:" not in layered_raw_log
            or "layered=1 accepted=0" not in layered_raw_log):
        raise RuntimeError("layered raw reject: failed slot was published")
    require_match("layered raw reject prefix", layered_raw, pair_fail)
    layered_attach, layered_attach_log = capture(
        run, "point_layered_bad_attach",
        with_volume_fog(layered_point_pair_fixture()),
        {**fog, **layered_env,
         "GX_T_SHADOW_BAD_LAYERED_ATTACH": "0:20:41"})
    require_current("point layered bad attach", layered_attach_log, point=1,
                    slots=2)
    require_match("layered bad attach prefix", layered_attach, layered_raw)
    layered_recover, layered_recover_log = capture(
        run, "point_layered_recover",
        with_volume_fog(layered_point_pair_fixture()),
        {**fog, **layered_env, "GX_T_SHADOW_REJECT_LAYERED_RAW": "0:20:30"})
    require_current("point layered recovery", layered_recover_log, point=2,
                    slots=3)
    require_match("point layered recovery", layered_recover, layered_on)

    print("SHADOW_ADMISSION_CHECK: PASS "
          f"sun shadow={sun_count} px skip={delta(sun_skip, sun_off)[0]:.3f} "
          f"csm-missing={delta(csm_missing, sun_on)[0]:.3f} "
          f"csm-far={far_count} px "
          f"csm-layers={layer_counts[1]}/{layer_counts[2]}/{layer_counts[3]} "
          f"point shadow={point_count} px "
          f"skip={delta(point_skip, point_off)[0]:.3f} "
          f"prefix={delta(sun_fail_far, sun_off_fog)[0]:.3f} "
          f"fail-first={delta(sun_fail_first, sun_off_fog)[0]:.3f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"SHADOW_ADMISSION_CHECK: missing binary {args.binary}",
              file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            checks(args.out.resolve(), args.binary.resolve())
    except (OSError, RuntimeError) as error:
        print(f"SHADOW_ADMISSION_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
