#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#opencode: Paper 1 M2/M3/M4 — deterministic raster/CPU linear-HDR parity gate.
#   The renderer's opt-in matte, GGX, and environment-bounce fixtures evaluate
#   the same direct-light contracts as oracle_cpu_path.py. This compares the
#   pre-tonemap RGBA16F scene target, not an 8-bit screenshot.

import os
from pathlib import Path
import struct
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import oracle_cpu_path as oracle  # noqa: E402
import oracle_surface_detail_check as detail  # noqa: E402
import audit_common as audit  # noqa: E402

OUT = "/tmp/opencode/oracle_hdr"
WIDTH = 48
HEIGHT = 32
FRAME = 40
EXPOSURE = 0.80
TIMEOUT = 120


def capture(name, fixture, enabled=True):
    target = os.path.join(OUT, name + ".bin")
    if os.path.exists(target):
        os.remove(target)
    env = audit.scene_env({
        "GX_T_HDRDUMP": "1",
        "GX_HDRDUMP_FRAME": str(FRAME),
        "GX_HDRDUMP_PATH": target,
        "GX_T_ORACLE_MATTE": ("1" if fixture in ("matte", "bounce")
                              else "0") if enabled else "0",
        "GX_T_ORACLE_GGX": ("1" if fixture == "ggx" else "0")
        if enabled else "0",
        "GX_T_ORACLE_BOUNCE": ("1" if fixture == "bounce" else "0")
        if enabled else "0",
        "GX_T_BLOOM": "1",
        "GX_T_BLOOMINT": "0",
        "GX_T_SSAO": "0",
        "GX_T_SHADOWS": "0",
        "GX_T_POINT_SHADOWS": "0",
        "GX_T_SSR": "0",
        "GX_T_REFL": "0",
        "GX_T_TAA": "0",
        "GX_T_FOG": "0",
        "GX_T_GODRAY": "0",
        "GX_T_PARTICLES": "0",
        "GX_T_COOKIES": "0",
        "GX_T_DOF": "0",
        "GX_T_MOTIONBLUR": "0",
        "GX_T_FXAA": "0",
        "GX_T_LENSFLARE": "0",
        "GX_T_ENVAMBIENT": "0",
        "GX_T_SKY": "0",
        "GX_T_INSTANCING": "0",
        "GX_T_FRUSTUM": "0",
    }, clean=True)
    #opencode: the HDR dump hook writes the artifact; GX_FRAMES bounds the run
    #   at the dump frame so no screenshot flag is needed.
    result = audit.run_scene("--reflectrow", env, width=WIDTH, height=HEIGHT,
                             fps=None, frames=FRAME, timeout=TIMEOUT,
                             check=False, extra_args=("--preset", "2"))
    log = audit.strip_ansi(result.stdout or "")
    (Path(OUT) / (name + ".log")).write_text(log, encoding="utf-8")
    if result.returncode != 0:
        raise RuntimeError(f"HDR capture exited {result.returncode}")
    audit.require_hdr_dump(log, target, FRAME, WIDTH, HEIGHT)
    with open(target, "rb") as stream:
        magic, width, height, channels = struct.unpack("<8sIII", stream.read(20))
        payload = np.frombuffer(stream.read(), dtype="<f4")
    if magic != b"GXHDR1\x00\x00" or (width, height, channels) != (WIDTH, HEIGHT, 4):
        raise RuntimeError("invalid HDR dump header")
    expected = width * height * channels
    if payload.size != expected:
        raise RuntimeError("invalid HDR dump payload size")
    return payload.reshape(height, width, channels).copy()


def main():
    global OUT
    OUT = (os.path.abspath(sys.argv[1]) if len(sys.argv) > 1
           else str(audit.fresh_capture_root("oracle_hdr")))
    os.makedirs(OUT, exist_ok=True)

    matte_bvh, matte_materials = oracle.make_scene(matte_fixture=True)
    ggx_bvh, ggx_materials = oracle.make_scene(matte_fixture=False)
    bounce_bvh, bounce_materials = oracle.make_scene(matte_fixture=True)
    fixtures = (
        ("M2 matte", "matte", matte_bvh, matte_materials,
         oracle.render(matte_bvh, matte_materials, WIDTH, HEIGHT, 1, 0,
                       shadows=False)),
        ("M3 GGX", "ggx", ggx_bvh, ggx_materials,
         oracle.render_ggx(ggx_bvh, ggx_materials, WIDTH, HEIGHT)),
        ("M4 bounce", "bounce", bounce_bvh, bounce_materials,
         oracle.render_environment_bounce(
             bounce_bvh, bounce_materials, WIDTH, HEIGHT)),
    )
    failures = []
    captures = {}
    print("oracle-hdr M2/M3/M4")
    with audit.settings_preserved():
        for label, fixture, bvh, materials, cpu in fixtures:
            first = capture(fixture + "_first", fixture)
            repeat = capture(fixture + "_repeat", fixture)
            off = capture(fixture + "_oracle_off", fixture, enabled=False)
            captures[fixture] = (first, repeat)
            if not np.isfinite(first).all() or not np.isfinite(repeat).all():
                failures.append(label + " raster HDR readback is non-finite")
                continue
            cpu *= EXPOSURE
            cpu_aov = oracle.surface_aovs(bvh, WIDTH, HEIGHT)
            rough_table = np.asarray(
                [material[2] for material in materials], dtype=np.float64)
            triangle = cpu_aov["triangle_index"]
            cpu_roughness = np.zeros((HEIGHT, WIDTH), dtype=np.float64)
            covered = cpu_aov["coverage"] & (triangle >= 0)
            cpu_roughness[covered] = rough_table[triangle[covered]]

            # glReadPixels is bottom-left origin; oracle images are top-left origin.
            gpu = first[::-1, :, :3]
            alpha = first[::-1, :, 3]
            mask = alpha < 0.99
            if int(mask.sum()) < 100:
                failures.append(label + " HDR readback has too few geometry pixels")
                continue
            coverage = detail.coverage_gate(
                cpu_aov["coverage"], mask, mask,
                np.zeros_like(cpu_aov["coverage"]))
            if coverage["depth_unexplained_count"]:
                failures.append(
                    f"{label} raster alpha misses "
                    f"{coverage['depth_unexplained_count']} CPU pixel(s) "
                    "outside the silhouette collar")
            mask &= cpu_aov["coverage"]
            if int(mask.sum()) < 100:
                failures.append(
                    f"{label} common CPU/raster geometry support "
                    f"{int(mask.sum())} < 100")
                continue

            off_gpu = off[::-1, :, :3]
            activation = float(np.abs(off_gpu[mask] - gpu[mask]).mean())
            print("  %s oracle-off activation %.6f" % (label, activation))
            if activation < 0.001:
                failures.append(
                    label + " oracle-off arm did not change the image")

            delta = np.abs(cpu[mask] - gpu[mask])
            mae = float(delta.mean())
            p95 = float(np.percentile(delta, 95))
            maximum = float(delta.max())
            channel_max = delta.max(axis=0)
            repeat_error = float(np.abs(first - repeat).max())
            max_limit = 0.10 if label == "M3 GGX" else (
                0.03 if label == "M4 bounce" else 0.02)
            print("  %s geometry pixels %d" % (label, int(mask.sum())))
            print("  %s linear HDR MAE %.6f" % (label, mae))
            print("  %s linear HDR P95 %.6f" % (label, p95))
            print("  %s linear HDR max %.6f" % (label, maximum))
            print("  %s channel max %.6f/%.6f/%.6f"
                  % (label, channel_max[0], channel_max[1], channel_max[2]))
            print("  %s repeat max error %.6f" % (label, repeat_error))
            if float(channel_max.max()) > max_limit:
                failures.append(
                    label + " per-channel linear-HDR maximum exceeds "
                    f"{max_limit:.2f}")
            collar = detail.coverage_collar(
                cpu_aov["coverage"], np.zeros_like(cpu_aov["coverage"]))
            if label == "M3 GGX":
                #opencode: sharp low-roughness GGX peaks are intentionally judged
                #   by band P95 rather than one subpixel firefly. The max
                #   ceiling still catches unbounded lobes; the band gates catch
                #   broad roughness/material drift.
                if mae > 0.002:
                    failures.append(label + " CPU/raster linear-HDR MAE exceeds 0.002")
                if maximum > 0.10:
                    failures.append(label + " CPU/raster linear-HDR maximum exceeds 0.10")
                common = cpu_aov["coverage"] & mask
                if common.any():
                    alpha_p95 = float(np.percentile(
                        np.abs(alpha[common] - cpu_roughness[common]), 95))
                    print("  %s alpha/roughness P95 %.6f"
                          % (label, alpha_p95))
                    if alpha_p95 > 0.10:
                        failures.append(
                            label + " alpha/roughness P95 exceeds 0.10")
            elif label == "M4 bounce":
                #opencode: M4 is a fixed one-secondary cosine sample into the
                #   analytic environment. The direct matte row is the activation
                #   baseline; requiring positive secondary energy proves the hook
                #   did not silently fall through to the direct-only branch.
                matte_gpu = captures["matte"][0][::-1, :, :3]
                bounce_gpu = first[::-1, :, :3]
                direct_cpu = oracle.render(
                    bounce_bvh, bounce_materials, WIDTH, HEIGHT, 1, 0,
                    shadows=False) * EXPOSURE
                secondary_cpu = cpu - direct_cpu
                secondary_gpu = bounce_gpu - matte_gpu
                secondary_delta = np.abs(secondary_cpu[mask] - secondary_gpu[mask])
                secondary_mae = float(secondary_delta.mean())
                secondary_energy_cpu = float(secondary_cpu[mask].mean())
                secondary_energy_gpu = float(secondary_gpu[mask].mean())
                print("  %s secondary MAE %.6f" % (label, secondary_mae))
                print("  %s secondary energy CPU %.6f GPU %.6f"
                      % (label, secondary_energy_cpu, secondary_energy_gpu))
                if mae > 0.005 or p95 > 0.010 or maximum > 0.03:
                    failures.append(label + " CPU/raster linear-HDR error exceeds gate")
                if secondary_mae > 0.005:
                    failures.append(label + " secondary transport MAE exceeds 0.005")
                if secondary_energy_cpu <= 0.001 or secondary_energy_gpu <= 0.001:
                    failures.append(label + " secondary transport did not activate")
            else:
                if mae > 0.01:
                    failures.append(label + " CPU/raster linear-HDR MAE exceeds 0.01")
                if maximum > 0.02:
                    failures.append(label + " CPU/raster linear-HDR maximum exceeds 0.02")

            #ai: bands are defined by CPU material roughness, not the render's
            #    alpha, so changed alpha cannot remove a failing material row.
            bands = ((0.00, 0.03), (0.03, 0.20), (0.20, 0.60), (0.60, 1.01))
            band_mae_limit = 0.002 if label == "M3 GGX" else 0.010
            band_p95_limit = 0.005 if label == "M3 GGX" else 0.010
            for low, high in bands:
                cpu_band = cpu_aov["coverage"] & (
                    cpu_roughness >= low) & (cpu_roughness < high)
                if not cpu_band.any():
                    continue
                missing = cpu_band & ~collar & ~mask
                if missing.any():
                    failures.append(
                        "%s roughness band %.2f-%.2f hides %d CPU pixel(s)"
                        % (label, low, high, int(missing.sum())))
                band = mask & cpu_band
                if not band.any():
                    failures.append("%s roughness band %.2f-%.2f is empty"
                                    % (label, low, high))
                    continue
                band_delta = np.abs(cpu[band] - gpu[band])
                band_mae = float(band_delta.mean())
                band_p95 = float(np.percentile(band_delta, 95))
                band_max = float(band_delta.max())
                print("  %s band %.2f-%.2f MAE %.6f P95 %.6f max %.6f"
                      % (label, low, high, band_mae, band_p95, band_max))
                if (band_mae > band_mae_limit
                        or band_p95 > band_p95_limit
                        or band_max > 0.06):
                    failures.append(
                        "%s roughness band %.2f-%.2f exceeds error gate"
                        % (label, low, high))
            if repeat_error != 0.0:
                failures.append(label + " raster HDR capture is not deterministic")
    if failures:
        for failure in failures:
            print("FAIL: " + failure, file=sys.stderr)
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
