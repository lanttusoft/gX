#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GTO-derived specular occlusion gate — formula/reference controls plus a
#   deterministic forced-AO A/B on the showcase. The force hook isolates the
#   shader term from the scene's GTAO mask; the live scene remains advisory.
"""Check the PBR specular-occlusion term and its shader/renderer wiring."""

from concurrent.futures import ThreadPoolExecutor, wait as wait_for_futures
import math
import sys
import tempfile
from pathlib import Path

import numpy as np

import audit_common as audit


ROOT = audit.ROOT
OUT = audit.SCRATCH / "gfx_specular_occlusion"
FRAME = 40
WIDTH = 1024
HEIGHT = 768
#ai: GX-I349 — bounded nested launch concurrency, matching CapturePool's
#   default worker bound for independent hidden-window probes.
PARALLEL_JOBS = 4
SCENARIO_HOOK_PREFIXES = (
    "GX_BG_", "GX_CUBEMAP_", "GX_CURSOR_", "GX_DEBUG_", "GX_DOCK_",
    "GX_GLASS_", "GX_HDRDUMP_", "GX_LED_", "GX_LOG_",
    "GX_MATERIAL_DEBUG_", "GX_PHYSICS_", "GX_SCRIPT_", "GX_SKY_",
    "GX_SSR_", "GX_SYNTH_", "GX_TEXTURE_", "GX_TEXTWRITER_", "GX_THEME_",
    "GX_WATER_", "GX_WAVETABLE_",
)
SCENARIO_HOOK_KEYS = (
    "GX_GL_MESSAGE_EXPORT", "GX_DUMP_SHADER", "GX_MATH_DUMP",
    "GX_PROFILE_TRACE", "GX_PROFILE_TRACE_EVENTS", "GX_THEME",
    "GX_ASSERT_FATAL", "GX_FORCE_BACKEND_FAIL", "GX_FRAME_WATCHDOG_MS",
    "GX_FRAME_WATCHDOG_ABORT", "GX_HIZ_DUMP", "GX_LABEL_DUMP",
    "GX_PROFILE_DUMP", "GX_REFLECTION_DEBUG", "GX_RAW_OUTPUT",
    "GX_RUN_TESTS", "GX_NO_TEXTURE_DDS", "GX_GLASS_TEST_MOVE", "GX_GTAO",
)
CAPTURE_CASES = (
    ("forward_off", "0", False),
    ("forward_on", "1", False),
    ("ssr_off", "0", True),
    ("ssr_on", "1", True),
)


def strip_scenario_hooks(environment):
    for key in list(environment):
        if (key.startswith(SCENARIO_HOOK_PREFIXES)
                or key in SCENARIO_HOOK_KEYS
                or (key.startswith("GX_") and key.endswith("_DUMP"))):
            environment.pop(key, None)


def scenario_env(overrides=None):
    environment = audit.scene_env({}, clean=True)
    strip_scenario_hooks(environment)
    environment["GX_SCRIPT_STATE"] = "0"
    environment["GX_SKIP_TESTS"] = "1"
    for key, value in (overrides or {}).items():
        if value is not None:
            environment[key] = str(value)
    return environment


class ScenarioPool:
    def __init__(self, jobs=PARALLEL_JOBS):
        self.jobs = max(1, int(jobs))
        self._executor = ThreadPoolExecutor(max_workers=self.jobs)
        self._futures = {}

    def submit(self, key, function, *args, **kwargs):
        if key in self._futures:
            raise ValueError(f"duplicate scenario key: {key}")
        self._futures[key] = self._executor.submit(
            function, *args, **kwargs)

    def result(self, key):
        if key not in self._futures:
            raise KeyError(f"unknown scenario key: {key}")
        return self._futures[key].result()

    def close(self, cancel=False):
        if self._executor is None:
            return
        executor = self._executor
        interrupted = None
        while True:
            try:
                if cancel:
                    for future in self._futures.values():
                        future.cancel()
                pending = [
                    future for future in self._futures.values()
                    if not future.cancelled() and not future.done()
                ]
                if pending:
                    wait_for_futures(pending)
                    continue
                executor.shutdown(wait=True, cancel_futures=cancel)
                break
            except (KeyboardInterrupt, SystemExit) as error:
                if interrupted is None:
                    interrupted = error
                cancel = True
        self._executor = None
        if interrupted is not None:
            raise interrupted

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close(cancel=exc_type is not None)
        return False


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
    env = scenario_env({
        "GX_SKIP_TESTS": "1",
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_SSAO": "1",
        "GX_T_SPECOCCL": strength,
        "GX_T_SPECOCCL_FORCE_AO": "0.2",
        "GX_T_SSR": "1" if ssr else "0",
        "GX_T_TAA": "0",
        "GX_T_BLOOM": "0",
        "GX_T_FOG": "0",
    })
    result = audit.run_scene(
        "--showcase", env,
        width=WIDTH, height=HEIGHT, frames=45, fps=60, shot_frame=FRAME,
        screenshot_dir=directory, timeout=180, check=True)
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(
            f"no capture for strength {strength}: {result.stdout[-400:]}")
    return audit.load_rgb(shot)


def capture_case(base, tag, strength, ssr):
    directory = base / tag
    directory.mkdir(parents=True, exist_ok=True)
    return capture(strength, directory, ssr=ssr)


def ab_metrics(off, on):
    if off.shape != on.shape:
        raise RuntimeError(
            f"capture size mismatch: {off.shape} vs {on.shape}")
    diff = np.abs(off - on)
    mean = float(diff.mean())
    max_diff = float(diff.max())
    frac = float((diff.mean(axis=2) > 2.0).mean())
    return off, on, mean, max_diff, frac


def validate_forward_pair(off, on):
    off, on, mean, max_diff, frac = ab_metrics(off, on)
    if mean < 0.005:
        raise RuntimeError(
            f"forward specular-occlusion A/B mean too small: {mean:.5f}")
    if max_diff < 4.0:
        raise RuntimeError(
            f"forward specular-occlusion A/B max too small: {max_diff:.2f}")
    if frac < 0.0005:
        raise RuntimeError(
            "forward specular-occlusion A/B affected fraction too small: "
            f"{frac:.6f}")
    return mean, max_diff, frac


def validate_ssr_pair(off, on):
    off, on, mean, max_diff, frac = ab_metrics(off, on)
    if mean < 0.5:
        raise RuntimeError(
            f"SSR specular-occlusion A/B mean too small: {mean:.5f}")
    if max_diff < 8.0:
        raise RuntimeError(
            f"SSR specular-occlusion A/B max too small: {max_diff:.2f}")
    if frac < 0.005:
        raise RuntimeError(
            "SSR specular-occlusion A/B affected fraction too small: "
            f"{frac:.6f}")
    if audit.mean_luma(on) >= audit.mean_luma(off) - 1.0:
        raise RuntimeError(
            "SSR specular occlusion did not attenuate the forced-AO reflection")
    return mean, max_diff, frac


def live_forward_ab():
    with tempfile.TemporaryDirectory(
            prefix="gx-spec-ao-", dir="/tmp/opencode") as tmp:
        base = Path(tmp)
        off_dir = base / "off"
        on_dir = base / "on"
        off_dir.mkdir()
        on_dir.mkdir()
        off = capture("0", off_dir, ssr=False)
        on = capture("1", on_dir, ssr=False)
    return validate_forward_pair(off, on)


def live_ssr_ab():
    with tempfile.TemporaryDirectory(
            prefix="gx-spec-ao-", dir="/tmp/opencode") as tmp:
        base = Path(tmp)
        off_dir = base / "off"
        on_dir = base / "on"
        off_dir.mkdir()
        on_dir.mkdir()
        off = capture("0", off_dir, ssr=True)
        on = capture("1", on_dir, ssr=True)
    return validate_ssr_pair(off, on)


def run_live_cases(base, pool):
    submitted = []
    pending_error = None
    for tag, strength, ssr in CAPTURE_CASES:
        try:
            pool.submit(tag, capture_case, base, tag, strength, ssr)
            submitted.append(tag)
        except Exception as error:
            pending_error = error
            break

    def resolve(tag):
        if tag not in submitted:
            raise pending_error
        return pool.result(tag)

    forward = validate_forward_pair(
        resolve("forward_off"), resolve("forward_on"))
    ssr = validate_ssr_pair(resolve("ssr_off"), resolve("ssr_on"))
    return forward, ssr


def live_parallel():
    temp = tempfile.TemporaryDirectory(
        prefix="gx-spec-ao-", dir="/tmp/opencode")
    base = Path(temp.name)
    pool = None
    failed = False
    try:
        pool = ScenarioPool()
        return run_live_cases(base, pool)
    except BaseException:
        failed = True
        raise
    finally:
        secondary = []
        try:
            if pool is not None:
                pool.close(cancel=failed)
        except Exception as error:
            secondary.append(error)
        finally:
            try:
                temp.cleanup()
            except Exception as error:
                secondary.append(error)
        if secondary:
            if failed:
                for error in secondary:
                    message = str(error) or type(error).__name__
                    print(f"SPECULAR_OCCLUSION: FAIL — {message}",
                          file=sys.stderr)
            else:
                error = secondary[0]
                message = str(error) or type(error).__name__
                raise RuntimeError(message) from error


def main():
    try:
        source_checks()
        formula_checks()
        forward, ssr = live_parallel()
    except (OSError, RuntimeError) as error:
        print(f"SPECULAR_OCCLUSION: FAIL — {error}", file=sys.stderr)
        return 1
    print(f"SPECULAR_OCCLUSION: PASS — formula/reference + forward A/B "
          f"mean={forward[0]:.5f} max={forward[1]:.1f} affected={forward[2]:.5f} "
          f"+ SSR A/B mean={ssr[0]:.5f} max={ssr[1]:.1f} affected={ssr[2]:.5f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
