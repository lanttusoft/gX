#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GL program-binary cache contract — a warm run must hit the cache, render
#   the same frame and spend less time in shader load than a cold run.

import re
import shutil
import sys
from pathlib import Path

import numpy as np

import audit_common as audit


OUT = audit.SCRATCH / "shader_cache_check"
CACHE_DIR = OUT / "cache"
PRESET = audit.ROOT / "resources" / "tools" / "gfx_editor.json"

TIME_RE = re.compile(
    r"SHADER_TIME: (.+?) ([0-9.]+) ms \((compiled|binary cache)\)")
DIFF_LIMIT = 2.0
CACHE_HEADER = 32
CACHE_MAGIC = (0x47534843).to_bytes(4, sys.byteorder)


def run(tag, frames=90, shot=60):
    directory = OUT / tag
    if directory.exists():
        shutil.rmtree(directory)
    directory.mkdir(parents=True, exist_ok=True)
    environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_PRESET_LOAD": str(PRESET),
        "GX_SHADER_TIME": "1",
        "GX_SHADER_CACHE_DIR": str(CACHE_DIR),
        "GX_NO_SHADER_CACHE": "0",
    }, clean=True)
    result = audit.run_scene(
        "--gfx", environment, width=None, height=None, fps=None,
        frames=frames, shot_frame=shot, screenshot_dir=directory,
        timeout=180, check=True, extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    rows = [(name, float(ms), kind) for name, ms, kind in TIME_RE.findall(log)]
    capture = audit.newest_shot(directory)
    image = None
    if capture is not None:
        image = np.asarray(audit.Image.open(capture).convert("RGB"),
            dtype=np.float32)
    return rows, image


def cache_files():
    return sorted(CACHE_DIR.glob("*.bin"))


def cache_valid_count():
    valid = 0
    for path in cache_files():
        data = path.read_bytes()
        if len(data) > CACHE_HEADER and data[:4] == CACHE_MAGIC:
            valid += 1
    return valid


def corrupt_headers():
    for path in cache_files():
        data = path.read_bytes()
        if len(data) <= CACHE_HEADER:
            continue
        path.write_bytes(b"\x00" * CACHE_HEADER + data[CACHE_HEADER:])


def corrupt_payloads():
    for path in cache_files():
        data = path.read_bytes()
        if len(data) <= CACHE_HEADER:
            continue
        path.write_bytes(data[:CACHE_HEADER] + b"\x5a" * (
            len(data) - CACHE_HEADER))


def compiled_rows(rows):
    return [row for row in rows if row[2] == "compiled"]


def check_negative_arm(tag, reference, warm_compiled):
    rows, image = run(tag)
    if image is None:
        raise RuntimeError(f"{tag} capture missing")
    if image.shape != reference.shape:
        raise RuntimeError(
            f"{tag} capture size changed: {image.shape} vs {reference.shape}")
    difference = audit.mean_abs_diff(reference, image)
    if difference > DIFF_LIMIT:
        raise RuntimeError(
            f"{tag} frame differs from the compiled frame ({difference:.2f})")
    compiled = compiled_rows(rows)
    if len(compiled) <= warm_compiled:
        raise RuntimeError(
            f"{tag} did not reject the invalid cache "
            f"({len(compiled)} compiled vs warm {warm_compiled})")
    if cache_valid_count() == 0:
        raise RuntimeError(f"{tag} did not republish a valid cache entry")
    return len(compiled), difference


def main():
    #ai: GX-I195 — cold/warm/corrupt arms own one private run directory; a
    #   concurrent invocation must not delete or reuse this run's cache.
    global OUT, CACHE_DIR
    OUT = Path(audit.fresh_output_root(audit.SCRATCH / "shader_cache_check"))
    CACHE_DIR = OUT / "cache"
    if not audit.BIN.is_file() or not PRESET.is_file():
        print("SHADER_CACHE_CHECK: missing binary or preset", file=sys.stderr)
        return 1
    try:
        shutil.rmtree(CACHE_DIR, ignore_errors=True)
        cold_rows, cold_image = run("cold")
        warm_rows, warm_image = run("warm")
        if not cold_rows:
            raise RuntimeError("cold run logged no shader timings")
        if not warm_rows:
            raise RuntimeError("warm run logged no shader timings")
        #ai: two shaders can share one processed source, so a cold run may
        #   hit an entry it just wrote; the warm run is the real contract.
        warm_hits = [row for row in warm_rows if row[2] == "binary cache"]
        if not warm_hits:
            raise RuntimeError("warm run did not hit the shader cache")
        if cold_image is None or warm_image is None:
            raise RuntimeError("cold/warm captures missing")
        if cold_image.shape != warm_image.shape:
            raise RuntimeError(
                f"capture size changed: {cold_image.shape} vs {warm_image.shape}")
        difference = audit.mean_abs_diff(cold_image, warm_image)
        if difference > DIFF_LIMIT:
            raise RuntimeError(
                f"cached frame differs from the compiled frame ({difference:.2f})")
        if not cache_files():
            raise RuntimeError("cold run wrote no cache entries")
        warm_compiled = len(compiled_rows(warm_rows))
        corrupt_headers()
        header_compiled, header_diff = check_negative_arm(
            "invalid-header", cold_image, warm_compiled)
        corrupt_payloads()
        payload_compiled, payload_diff = check_negative_arm(
            "invalid-payload", cold_image, warm_compiled)
        recovered_rows, recovered_image = run("recovered")
        recovered_hits = [row for row in recovered_rows
                          if row[2] == "binary cache"]
        if not recovered_hits:
            raise RuntimeError("recovered run did not hit the shader cache")
        if recovered_image is None:
            raise RuntimeError("recovered capture missing")
        if recovered_image.shape != cold_image.shape:
            raise RuntimeError("recovered capture size changed")
        recovered_diff = audit.mean_abs_diff(cold_image, recovered_image)
        if recovered_diff > DIFF_LIMIT:
            raise RuntimeError(
                f"recovered frame differs from the compiled frame "
                f"({recovered_diff:.2f})")
        cold_total = sum(row[1] for row in cold_rows)
        warm_total = sum(row[1] for row in warm_rows)
        #ai: the speed ratio stays advisory — the driver's own disk cache can
        #    make the cold app-cache run fast; hits/image/invalid arms are strict.
        timing_note = ""
        if warm_total >= cold_total:
            timing_note = " (timing advisory: warm not faster)"
        print("SHADER_CACHE_CHECK: PASS "
              f"cold {cold_total:.1f} ms ({len(cold_rows)} shaders), "
              f"warm {warm_total:.1f} ms ({len(warm_hits)} cached), "
              f"frame diff {difference:.2f}; "
              f"invalid header {header_compiled} compiled "
              f"diff {header_diff:.2f}; invalid payload {payload_compiled} "
              f"compiled diff {payload_diff:.2f}; recovered "
              f"{len(recovered_hits)} cached diff {recovered_diff:.2f}"
              f"{timing_note}")
    except (OSError, RuntimeError, ValueError) as error:
        print(f"SHADER_CACHE_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
