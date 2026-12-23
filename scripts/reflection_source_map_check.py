#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I165/GX-I201 unified reflection source-map gate. The resolve pass must
#   classify planar, probe, dynamic-cube and SSR owners numerically, publish
#   only the SSR pass's committed terminal route as id 8, match the SSR palette
#   to that route, and leave the beauty image byte-identical when the map is
#   enabled.
"""Check the unified per-pixel reflection source map."""

import argparse
import json
from pathlib import Path
import re
import struct
import sys
import tempfile

import numpy as np

import audit_common as audit


ROOT = audit.ROOT
BIN = audit.BIN
OUT = audit.SCRATCH / "reflection_source_map_check"
LAB = ROOT / "resources/tools/gfx_reflection_lab.json"
AXIS = ROOT / "resources/tools/axis_mirrors.json"
FALLBACK = ROOT / "resources/tools/axis_mirrors_ssr.json"
WIDTH = 1024
HEIGHT = 768
FRAME = 60
MIN_AXIS_PLANAR = 100000
MIN_PROBE = 100000
MIN_DYNAMIC = 100000
MIN_SSR = 10000
MIN_SSR_PLANAR = 100000
MIN_FALLBACK = 10000
MIN_ROUTE_OVERLAP = 0.98
#ai: the palette and numeric map evaluate the confidence boundary in separate
#    draws; measured 3 borderline pixels at 1024x768 after the Hi-Z promotion.
MAX_PALETTE_BOUNDARY = 16
#ai: GX-I209 — one ESRAM boundary pixel can differ by one 8-bit level between
#    map-only draws; measured 1 pixel/1 level at 1024x768.
MAX_MAP_QUANTIZATION = 1.0
MAX_MAP_QUANTIZED_PIXELS = 4
CONFIDENCE_THRESHOLD = 0.01
CONFIDENCE_QUANTIZATION = 1.0 / 255.0
MAX_PALETTE_LOW_CONFIDENCE = 0
STATS = re.compile(
    r"REFLECTION_SOURCE_MAP: frame=(\d+) none=(\d+) planar=(\d+) "
    r"ssr=(\d+) probeA=(\d+) probeB=(\d+) dynamic=(\d+) sky=(\d+) "
    r"ibl=(\d+) fallback=(\d+)")
BASE = {
    "GX_T_TAA": "0",
    "GX_T_BLOOM": "0",
    "GX_T_FOG": "0",
    "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
    "GX_NO_SETTINGS_SAVE": "1",
}


def lab_fixture(ssr):
    data = json.loads(LAB.read_text())
    data["state"].update({
        "ENABLE_SSR": bool(ssr),
        "SSR_HDR": True,
        "ENABLE_REFLECTIONS": False,
        "ENABLE_PLANAR_REFLECTIONS": True,
        "ENABLE_BLOOM": False,
        "ENABLE_TAA": False,
        "ENABLE_FOG": False,
    })
    for model in data["models"]:
        model["params"].update({
            "enableReflections": False,
            "receiveSSR": True,
            "usePBR": True,
            "metalness": 1.0,
            "roughness": 0.05,
            "albedoTint": [230, 30, 30, 255],
        })
    return data


def capture(run, tag, *, scene="--gfx", document=None, environment=None):
    directory = run / tag
    directory.mkdir()
    values = dict(BASE)
    values.update(environment or {})
    if document is not None:
        path = run / (tag + ".json")
        path.write_text(json.dumps(document))
        values["GX_GFX_PRESET_LOAD"] = str(path)
    result = audit.run_scene(
        scene, audit.scene_env(values, clean=True), binary=BIN,
        width=WIDTH, height=HEIGHT, frames=FRAME + 1, shot_frame=FRAME,
        screenshot_dir=directory, timeout=240, check=True,
        extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: no screenshot")
    image = audit.load_rgb(shot)
    x, y, width, height = audit.dock_viewport(
        log, image.shape[1], image.shape[0])
    #ai: the editor overlay sits in the lower viewport; exclude it so the
    #    beauty invariant tests the rendered scene, not transient HUD text.
    height = max(1, height - min(130, height // 4))
    return image[y:y + height, x:x + width], log


def source_stats(log, tag):
    matches = STATS.findall(log)
    if not matches:
        raise RuntimeError(f"{tag}: reflection source stats missing")
    values = matches[-1]
    if int(values[0]) != FRAME:
        raise RuntimeError(f"{tag}: stats frame {values[0]} != {FRAME}")
    keys = ("none", "planar", "ssr", "probeA", "probeB", "dynamic",
            "sky", "ibl", "fallback")
    return {key: int(value) for key, value in zip(keys, values[1:])}


def visible_set(committed, confidence):
    committed = np.asarray(committed, dtype=bool)
    confidence = np.asarray(confidence, dtype=np.float64)
    if committed.shape != confidence.shape:
        raise RuntimeError("confidence and committed shapes differ")
    if not np.isfinite(confidence).all():
        raise RuntimeError("non-finite confidence")
    return committed & (confidence > CONFIDENCE_THRESHOLD)


def publication_mismatches(committed, confidence, published):
    committed = np.asarray(committed, dtype=bool)
    published = np.asarray(published, dtype=bool)
    confidence = np.asarray(confidence, dtype=np.float64)
    if published.shape != committed.shape:
        raise RuntimeError("published and committed shapes differ")
    visible = visible_set(committed, confidence)
    return {
        "extra": int((published & ~visible).sum()),
        "missing": int((visible & ~published).sum()),
        "outside": int((published & ~committed).sum()),
        "low_confidence": int((published & committed
                               & (confidence <= CONFIDENCE_THRESHOLD)).sum()),
    }


def palette_low_confidence_errors(committed, confidence, palette_red):
    committed = np.asarray(committed, dtype=bool)
    red = np.asarray(palette_red, dtype=bool)
    confidence = np.asarray(confidence, dtype=np.float64)
    if red.shape != committed.shape:
        raise RuntimeError("palette and committed shapes differ")
    visible = visible_set(committed, confidence)
    boundary = committed & (np.abs(confidence - CONFIDENCE_THRESHOLD)
                            <= CONFIDENCE_QUANTIZATION)
    strict_low = committed & ~visible & ~boundary
    return {
        "strict_low": int((red & strict_low).sum()),
        "boundary_extra": int((red & committed & ~visible & boundary).sum()),
    }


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


def fallback_bit_mask(directory):
    dumps = sorted(directory.glob("*.gxrt"))
    if not dumps:
        raise RuntimeError("fallback debug: no RT dump")
    pixels = read_rt(dumps[-1])
    if not np.isfinite(pixels).all():
        raise RuntimeError("fallback debug: non-finite pixels")
    return pixels[:, :, 2] > 0.5


def bind_state(log, tag):
    lines = [line for line in log.splitlines() if "SSR_MATERIAL_BIND:" in line]
    if not lines:
        raise RuntimeError(f"{tag}: material bind trace missing")
    line = lines[-1]
    has = re.search(r"has=(\d+)", line)
    f0 = re.search(r"f0=(\d+)", line)
    if not has or not f0:
        raise RuntimeError(f"{tag}: malformed material bind trace")
    return int(has.group(1)), int(f0.group(1))


def same_image(first, second, label):
    if first.shape != second.shape:
        raise RuntimeError(f"{label}: shape {first.shape} != {second.shape}")
    difference = np.abs(first - second)
    changed = int((difference.max(axis=2) > 0).sum())
    #ai: allow the measured one-pixel/one-level map pass quantization only.
    if float(difference.max()) <= MAX_MAP_QUANTIZATION \
            and changed <= MAX_MAP_QUANTIZED_PIXELS:
        return float(difference.mean())
    raise RuntimeError(
        f"{label}: beauty changed (mean {difference.mean():.6f}, "
        f"max {difference.max():.3f}, {changed} pixels)")


def checks(out, binary):
    global BIN
    BIN = binary
    out.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))

    axis_doc = json.loads(AXIS.read_text())
    _, axis_log = capture(
        run, "axis", document=axis_doc,
        environment={
            "GX_T_REFLECTION_SOURCE_MAP": "1",
            "GX_T_REFLECTION_SOURCE_STATS": "1",
        })
    axis = source_stats(axis_log, "axis")
    if axis["planar"] < MIN_AXIS_PLANAR:
        raise RuntimeError(
            f"axis: planar source too weak ({axis['planar']})")
    if axis["ssr"] != 0:
        raise RuntimeError(f"axis: SSR source without SSR ({axis['ssr']})")

    fallback_doc = json.loads(FALLBACK.read_text())
    fallback_doc["state"].update({
        "ENABLE_SSR": True,
        "SSR_HDR": True,
        "ENABLE_REFLECTIONS": False,
        "ENABLE_BLOOM": False,
        "ENABLE_TAA": False,
        "ENABLE_FOG": False,
    })
    fallback_environment = {
        "GX_T_REFLECTION_SOURCE_MAP": "1",
        "GX_T_REFLECTION_SOURCE_STATS": "1",
        "GX_T_REFLECTION_F0": "1",
        "GX_T_PLANAR_SSR_FALLBACK": "1",
        "GX_T_SSR_RES": "1",
    }
    fallback_image, fallback_log = capture(
        run, "fallback", document=fallback_doc,
        environment=fallback_environment)
    fallback = source_stats(fallback_log, "fallback")
    if fallback["ssr"] == 0:
        raise RuntimeError("fallback: ordinary SSR source disappeared")
    if fallback["fallback"] < MIN_FALLBACK:
        raise RuntimeError(
            f"fallback: committed route not published "
            f"({fallback['fallback']})")
    fallback_base, _ = capture(
        run, "fallback_base", document=fallback_doc,
        environment={
            "GX_T_REFLECTION_F0": "1",
            "GX_T_PLANAR_SSR_FALLBACK": "1",
            "GX_T_SSR_RES": "1",
        })
    fallback_mean = same_image(
        fallback_base, fallback_image, "fallback map-only")

    debug_dir = run / "fallback_debug_rt"
    debug_dir.mkdir()
    capture(
        run, "fallback_debug", document=fallback_doc,
        environment={
            "GX_T_SSRDEBUG": "35",
            "GX_RT_VIEW": "ssr",
            "GX_RT_DUMP_DIR": str(debug_dir),
            "GX_RT_DUMP_FRAME": str(FRAME),
            "GX_RT_DUMP_COUNT": "1",
            "GX_T_REFLECTION_F0": "1",
            "GX_T_PLANAR_SSR_FALLBACK": "1",
            "GX_T_SSR_RES": "1",
        })
    committed = fallback_bit_mask(debug_dir)
    committed_count = int(committed.sum())
    if committed_count < MIN_FALLBACK:
        raise RuntimeError(
            f"fallback: committed bit too weak ({committed_count})")

    source_dir = run / "fallback_source_rt"
    source_dir.mkdir()
    capture(
        run, "fallback_source", document=fallback_doc,
        environment={
            **fallback_environment,
            "GX_RT_VIEW": "reflection_source",
            "GX_RT_DUMP_DIR": str(source_dir),
            "GX_RT_DUMP_FRAME": str(FRAME),
            "GX_RT_DUMP_COUNT": "1",
        })
    source_dumps = sorted(source_dir.glob("*.gxrt"))
    if not source_dumps:
        raise RuntimeError("fallback: source map dump missing")
    source_pixels = read_rt(source_dumps[-1])
    if source_pixels.shape[:2] != committed.shape:
        raise RuntimeError(
            "fallback: source map and committed bit extents differ")
    raw_dir = run / "fallback_raw_confidence"
    capture(
        run, "fallback_raw_confidence", document=fallback_doc,
        environment={
            **fallback_environment,
            "GX_RT_VIEW": "ssr",
            "GX_RT_DUMP_DIR": str(raw_dir),
            "GX_RT_DUMP_FRAME": str(FRAME),
            "GX_RT_DUMP_COUNT": "1",
        })
    raw_dumps = sorted(raw_dir.glob("*.gxrt"))
    if not raw_dumps:
        raise RuntimeError("fallback: raw confidence dump missing")
    raw_pixels = read_rt(raw_dumps[-1])
    if raw_pixels.shape[:2] != committed.shape:
        raise RuntimeError(
            "fallback: raw confidence and committed bit extents differ")
    raw_confidence = np.clip(raw_pixels[:, :, 3], 0.0, 1.0)
    source_confidence = np.clip(source_pixels[:, :, 1], 0.0, 1.0)
    confidence_error = float(
        np.abs(raw_confidence - source_confidence).max())
    if confidence_error > CONFIDENCE_QUANTIZATION + 1.0e-6:
        raise RuntimeError(
            "fallback: source-map confidence disagrees with raw SSR "
            f"confidence ({confidence_error:.6f})")
    source_id = np.rint(
        np.clip(source_pixels[:, :, 0], 0.0, 1.0) * 255.0).astype(int)
    #ai: GX-I286 — compare the published ID 8 set against the independent raw
    #    SSR confidence, not a reconstruction from the quantized source map.
    visible = visible_set(committed, raw_confidence)
    visible_count = int(visible.sum())
    if visible_count < MIN_FALLBACK:
        raise RuntimeError(
            f"fallback: visible committed bit too weak ({visible_count})")
    published = source_id == 8
    if int(published.sum()) < MIN_FALLBACK:
        raise RuntimeError(
            f"fallback: numeric ID 8 too weak ({int(published.sum())})")
    mismatch = publication_mismatches(
        committed, raw_confidence, published)
    if mismatch["outside"]:
        raise RuntimeError(
            f"fallback: {mismatch['outside']} ID 8 pixels outside the committed bit")
    if mismatch["low_confidence"]:
        raise RuntimeError(
            f"fallback: {mismatch['low_confidence']} ID 8 pixels are "
            "subthreshold on committed pixels")
    if mismatch["extra"] or mismatch["missing"]:
        raise RuntimeError(
            "fallback: ID 8 publication disagrees with raw confidence "
            f"(extra={mismatch['extra']} missing={mismatch['missing']})")
    overlap = int((published & visible).sum())
    if overlap < int(visible_count * MIN_ROUTE_OVERLAP):
        raise RuntimeError(
            f"fallback: ID 8 covers only {overlap}/{visible_count} "
            f"visible committed pixels "
            f"(low-confidence committed={committed_count - visible_count})")

    palette_dir = run / "fallback_palette_rt"
    palette_dir.mkdir()
    capture(
        run, "fallback_palette", document=fallback_doc,
        environment={
            "GX_T_SSRDEBUG": "19",
            "GX_RT_VIEW": "ssr",
            "GX_RT_DUMP_DIR": str(palette_dir),
            "GX_RT_DUMP_FRAME": str(FRAME),
            "GX_RT_DUMP_COUNT": "1",
            "GX_T_REFLECTION_F0": "1",
            "GX_T_PLANAR_SSR_FALLBACK": "1",
            "GX_T_SSR_RES": "1",
        })
    palette_dumps = sorted(palette_dir.glob("*.gxrt"))
    if not palette_dumps:
        raise RuntimeError("fallback: palette dump missing")
    palette = read_rt(palette_dumps[-1])
    red = (palette[:, :, 0] > 0.9) & (palette[:, :, 1] < 0.2) \
        & (palette[:, :, 2] < 0.2)
    green = (palette[:, :, 0] < 0.2) & (palette[:, :, 1] > 0.8) \
        & (palette[:, :, 2] < 0.4)
    if int(red.sum()) < MIN_FALLBACK:
        raise RuntimeError(
            f"fallback: palette lost the ID 8 color ({int(red.sum())})")
    if int((red & ~committed).sum()):
        raise RuntimeError(
            "fallback: palette colored non-committed pixels as ID 8")
    palette_low = palette_low_confidence_errors(
        committed, raw_confidence, red)
    if palette_low["strict_low"] > MAX_PALETTE_LOW_CONFIDENCE:
        raise RuntimeError(
            f"fallback: palette colored {palette_low['strict_low']} "
            "low-confidence committed pixels as ID 8")
    palette_outside = int((red & ~published).sum())
    if palette_outside > MAX_PALETTE_BOUNDARY:
        raise RuntimeError(
            f"fallback: palette colored {palette_outside} pixels outside "
            "the published ID 8 set")
    if int((red & published).sum()) < int(
            published.sum() * MIN_ROUTE_OVERLAP):
        raise RuntimeError(
            "fallback: palette does not follow the published ID 8 set")
    if int(green.sum()) < 1000:
        raise RuntimeError(
            f"fallback: ordinary SSR palette disappeared ({int(green.sum())})")

    _, probe_log = capture(
        run, "probe", scene="--showcase",
        environment={
            "GX_T_SSR": "0",
            "GX_PROBE_GRID": "1",
            "GX_PROBE_SIZE": "128",
            "GX_T_REFLECTION_SOURCE_MAP": "1",
            "GX_T_REFLECTION_SOURCE_STATS": "1",
        })
    probe = source_stats(probe_log, "probe")
    if probe["probeA"] < MIN_PROBE:
        raise RuntimeError(
            f"probe: probe-A source too weak ({probe['probeA']})")
    if probe["ssr"] != 0:
        raise RuntimeError(f"probe: SSR source without SSR ({probe['ssr']})")

    _, dynamic_log = capture(
        run, "dynamic", scene="--showcase",
        environment={
            "GX_T_SSR": "0",
            "GX_PROBE_GRID": "0",
            "GX_T_REFLECTION_SOURCE_MAP": "1",
            "GX_T_REFLECTION_SOURCE_STATS": "1",
        })
    dynamic = source_stats(dynamic_log, "dynamic")
    if dynamic["dynamic"] < MIN_DYNAMIC:
        raise RuntimeError(
            f"dynamic: cube source too weak ({dynamic['dynamic']})")
    if dynamic["probeA"] != 0:
        raise RuntimeError(
            f"dynamic: probe-A source without probes ({dynamic['probeA']})")

    document = lab_fixture(True)
    _, ssr_log = capture(
        run, "ssr", document=document,
        environment={
            "GX_T_REFLECTION_SOURCE_MAP": "1",
            "GX_T_REFLECTION_SOURCE_STATS": "1",
            "GX_T_REFLECTION_MATERIAL_TRACE": "1",
            "GX_T_PLANAR_OWNER": "1",
            "GX_T_PLANAR_OWNER_GATE": "1",
        })
    ssr = source_stats(ssr_log, "ssr")
    if ssr["ssr"] < MIN_SSR:
        raise RuntimeError(f"ssr: SSR source too weak ({ssr['ssr']})")
    if ssr["planar"] < MIN_SSR_PLANAR:
        raise RuntimeError(f"ssr: planar source too weak ({ssr['planar']})")
    has, f0 = bind_state(ssr_log, "ssr")
    if has != 0 or f0 != 0:
        raise RuntimeError(
            f"ssr: map-only material bind leaked (has={has}, f0={f0})")

    base, _ = capture(run, "beauty_base", document=document)
    mapped, _ = capture(
        run, "beauty_map", document=document,
        environment={"GX_T_REFLECTION_SOURCE_MAP": "1"})
    map_mean = same_image(base, mapped, "SSR map-only")

    f0_base, _ = capture(
        run, "f0_base", document=document,
        environment={"GX_T_REFLECTION_F0": "1"})
    f0_map, f0_log = capture(
        run, "f0_map", document=document,
        environment={
            "GX_T_REFLECTION_F0": "1",
            "GX_T_REFLECTION_SOURCE_MAP": "1",
            "GX_T_REFLECTION_MATERIAL_TRACE": "1",
        })
    f0_mean = same_image(f0_base, f0_map, "F0 map-only")
    has, f0 = bind_state(f0_log, "f0_map")
    if has != 1 or f0 != 1:
        raise RuntimeError(
            f"f0: material bind not admitted (has={has}, f0={f0})")

    off_document = lab_fixture(False)
    off_base, _ = capture(run, "off_base", document=off_document)
    off_map, _ = capture(
        run, "off_map", document=off_document,
        environment={"GX_T_REFLECTION_SOURCE_MAP": "1"})
    off_mean = same_image(off_base, off_map, "SSR-off map-only")

    print("REFLECTION_SOURCE_MAP_CHECK: PASS "
          f"axis={axis['planar']} probe={probe['probeA']} "
          f"dynamic={dynamic['dynamic']} ssr={ssr['ssr']} "
          f"fallback={fallback['fallback']} "
          f"committed={committed_count} visible={visible_count} "
          f"low_conf={committed_count - visible_count} "
          f"published={int(published.sum())} "
          f"palette_red={int(red.sum())} palette_outside={palette_outside} "
          f"beauty={map_mean:.6f}/{f0_mean:.6f}/{off_mean:.6f}"
          f"/{fallback_mean:.6f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"REFLECTION_SOURCE_MAP_CHECK: missing binary {args.binary}",
              file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            checks(args.out.resolve(), args.binary.resolve())
    except (OSError, RuntimeError) as error:
        print(f"REFLECTION_SOURCE_MAP_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
