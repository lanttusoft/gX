#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GTO-derived specular occlusion gate — formula/reference controls plus a
#   deterministic forced-AO A/B on the showcase. The force hook isolates the
#   shader term from the scene's GTAO mask; the live scene remains advisory.
"""Check the PBR specular-occlusion term and its shader/renderer wiring."""

import math
import sys
import tempfile
from pathlib import Path

import numpy as np

import audit_common as audit


ROOT = audit.ROOT
OUT = Path("/tmp/opencode/gfx_specular_occlusion")
FRAME = 40
WIDTH = 1024
HEIGHT = 768


def specular_ao(ao, ndotv, roughness):
    """Python reference for the GLSL gX_SpecularOcclusion function."""
    exponent = 2.0 ** (-16.0 * max(0.0, min(1.0, roughness)) - 1.0)
    value = (max(ndotv + ao, 0.0) ** exponent) - 1.0 + ao
    return max(0.0, min(1.0, value))


def source_checks():
    shader_path = ROOT / "resources/shader/standard.frag"
    shader = shader_path.read_text(encoding="utf-8")
    required_shader = (
        "float gX_SpecularOcclusion",
        "uniform float specularOcclusion",
        "uniform float specularOcclusionForceAO",
        "diffuseIBL * ssaoFactor",
        "specularIBL * specularAOMix",
    )
    missing = [item for item in required_shader if item not in shader]
    if missing:
        raise RuntimeError(f"standard.frag missing specular-occlusion surface: {missing}")

    ssr_path = ROOT / "resources/shader/gfx_ssr.frag"
    ssr = ssr_path.read_text(encoding="utf-8")
    required_ssr = (
        "float gX_SpecularOcclusion",
        "uniform sampler2D ssaoMap",
        "uniform int enableSpecularOcclusion",
        "uniform float specularOcclusion",
        "accColor *= mix(1.0, specAO",
    )
    missing = [item for item in required_ssr if item not in ssr]
    if missing:
        raise RuntimeError(f"gfx_ssr.frag missing specular-occlusion surface: {missing}")

    renderer_path = ROOT / "src/renderer/gfx/shader.c"
    renderer = renderer_path.read_text(encoding="utf-8")
    required_renderer = (
        "GX_T_SPECOCCL",
        "GX_T_SPECOCCL_FORWARD",
        "GX_T_SPECOCCL_FORCE_AO",
        "specularOcclusionLoc",
        "specularOcclusionForceAOLoc",
    )
    missing = [item for item in required_renderer if item not in renderer]
    if missing:
        raise RuntimeError(f"shader.c missing specular-occlusion wiring: {missing}")

    draw_path = ROOT / "src/renderer/gfx/draw.c"
    draw = draw_path.read_text(encoding="utf-8")
    required_draw = (
        "gfx->ssr.enableSpecularOcclusionLoc",
        "gfx->ssr.ssaoMapLoc",
        "GX_T_SPECOCCL",
        "GX_T_SPECOCCL_SSR",
    )
    missing = [item for item in required_draw if item not in draw]
    if missing:
        raise RuntimeError(f"draw.c missing SSR specular-occlusion wiring: {missing}")


def formula_checks():
    if abs(specular_ao(1.0, 1.0, 0.5) - 1.0) > 1e-6:
        raise RuntimeError("AO=1 must produce specular occlusion 1")
    if abs(specular_ao(0.0, 0.5, 0.5)) > 1e-6:
        raise RuntimeError("AO=0 must produce specular occlusion 0")
    if specular_ao(0.2, 1.0, 0.03) <= 0.2:
        raise RuntimeError("glossy, face-on specular must be less occluded than full AO")
    if abs(specular_ao(0.2, 0.5, 1.0) - 0.2) > 0.01:
        raise RuntimeError("rough specular must converge to full AO")
    for ao in (0.0, 0.2, 0.5, 1.0):
        for ndotv in (0.0, 0.25, 0.5, 1.0):
            for roughness in (0.0, 0.03, 0.2, 0.5, 1.0):
                value = specular_ao(ao, ndotv, roughness)
                if not math.isfinite(value) or value < 0.0 or value > 1.0:
                    raise RuntimeError(
                        f"specular occlusion out of range: ao={ao} nv={ndotv} "
                        f"rough={roughness} -> {value}")


def capture(strength, directory, ssr=False):
    env = {
        "GX_SKIP_TESTS": "1",
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_SSAO": "1",
        "GX_T_SPECOCCL": strength,
        "GX_T_SPECOCCL_FORCE_AO": "0.2",
        "GX_T_SSR": "1" if ssr else "0",
        "GX_T_TAA": "0",
        "GX_T_BLOOM": "0",
        "GX_T_FOG": "0",
    }
    result = audit.run_scene(
        "--showcase", audit.scene_env(env, clean=True),
        width=WIDTH, height=HEIGHT, frames=45, fps=60, shot_frame=FRAME,
        screenshot_dir=directory, timeout=180, check=True)
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"no capture for strength {strength}: {result.stdout[-400:]}")
    return audit.load_rgb(shot)


def live_ab(ssr=False):
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="gx-spec-ao-", dir="/tmp/opencode") as tmp:
        base = Path(tmp)
        off_dir = base / "off"
        on_dir = base / "on"
        off_dir.mkdir()
        on_dir.mkdir()
        off = capture("0", off_dir, ssr=ssr)
        on = capture("1", on_dir, ssr=ssr)
    if off.shape != on.shape:
        raise RuntimeError(f"capture size mismatch: {off.shape} vs {on.shape}")
    diff = np.abs(off - on)
    mean = float(diff.mean())
    max_diff = float(diff.max())
    frac = float((diff.mean(axis=2) > 2.0).mean())
    return off, on, mean, max_diff, frac


def live_forward_ab():
    off, on, mean, max_diff, frac = live_ab(ssr=False)
    if mean < 0.005:
        raise RuntimeError(f"forward specular-occlusion A/B mean too small: {mean:.5f}")
    if max_diff < 4.0:
        raise RuntimeError(f"forward specular-occlusion A/B max too small: {max_diff:.2f}")
    if frac < 0.0005:
        raise RuntimeError(f"forward specular-occlusion A/B affected fraction too small: {frac:.6f}")
    return mean, max_diff, frac


def live_ssr_ab():
    off, on, mean, max_diff, frac = live_ab(ssr=True)
    if mean < 0.5:
        raise RuntimeError(f"SSR specular-occlusion A/B mean too small: {mean:.5f}")
    if max_diff < 8.0:
        raise RuntimeError(f"SSR specular-occlusion A/B max too small: {max_diff:.2f}")
    if frac < 0.005:
        raise RuntimeError(f"SSR specular-occlusion A/B affected fraction too small: {frac:.6f}")
    if audit.mean_luma(on) >= audit.mean_luma(off) - 1.0:
        raise RuntimeError("SSR specular occlusion did not attenuate the forced-AO reflection")
    return mean, max_diff, frac


def main():
    try:
        source_checks()
        formula_checks()
        forward = live_forward_ab()
        ssr = live_ssr_ab()
    except (OSError, RuntimeError) as error:
        print(f"SPECULAR_OCCLUSION: FAIL — {error}", file=sys.stderr)
        return 1
    print(f"SPECULAR_OCCLUSION: PASS — formula/reference + forward A/B "
          f"mean={forward[0]:.5f} max={forward[1]:.1f} affected={forward[2]:.5f} "
          f"+ SSR A/B mean={ssr[0]:.5f} max={ssr[1]:.1f} affected={ssr[2]:.5f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
