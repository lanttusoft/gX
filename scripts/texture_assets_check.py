#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: E6 asset gate — the two committed DDS sidecars must load, stay inside
#   the image budget against the source PNG path, and actually reduce storage.
#   No encoder is needed here; this runs in the quick matrix.
"""Gate the committed compressed texture sidecars."""

from concurrent.futures import ThreadPoolExecutor
import argparse
import contextlib
import json
import math
import os
import shutil
import struct
import sys
import tempfile
from pathlib import Path

import re

import numpy as np
from PIL import Image

import audit_common as audit


DEFAULT_OUT = audit.SCRATCH / "texture_assets_check"
SCENE = "--gfx-editor"
PRESET = "resources/tools/gfx_materials.json"
FRAME = 60
WIDTH = 1024
HEIGHT = 768
#ai: thresholds are calibrated on the always-tonemapped production display.
#   The sidecars still hold >52 dB and a tiny edge-outlier area; the tighter
#   55/64/0.01% cuts predated the display split and measured the old raw blit,
#   not the sidecar. Both arms pin the temporal/reflection stack off.
PSNR_MIN = 52.0
MEAN_MAX = 0.05
MAX_DELTA = 128
OUTLIER_DELTA = 32
OUTLIER_FRAC_MAX = 0.0005
CHANGED_MAX = 0.02
ASSETS = (
    ("orb.dds", "resources/texture/orb.png"),
    ("testcard.dds", "resources/texture/misc/testcard.png"),
)
DDS_FORMAT_CASES = (
    ("bc1-legacy.dds", b"DXT1", None, b"\0" * 8, 0x83F1),
    ("bc3-legacy.dds", b"DXT5", None, b"\0" * 16, 0x83F3),
    ("bc3-dx10.dds", b"DX10", 77, b"\0" * 16, 0x83F3),
    ("bc3-srgb.dds", b"DX10", 78, b"\0" * 16, 0x8C4F),
)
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
                executor.shutdown(wait=True, cancel_futures=cancel)
            except (KeyboardInterrupt, SystemExit) as error:
                if interrupted is None:
                    interrupted = error
                cancel = True
                continue
            break
        self._executor = None
        if interrupted is not None:
            raise interrupted

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close(cancel=exc_type is not None)
        return False


def latest(directory):
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError("%s produced no screenshot" % directory.name)
    return shot


def capture(out, tag, no_dds):
    directory = out / tag
    if directory.exists():
        for old in directory.glob("*.png"):
            old.unlink()
    directory.mkdir(parents=True, exist_ok=True)
    environment = scenario_env({
        "GX_GFX_PRESET_LOAD": PRESET,
        "GX_NO_TEXTURE_DDS": "1" if no_dds else "0",
        "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
        "GX_T_TAA": "0",
        "GX_T_SSR": "0",
        "GX_T_BLOOM": "0",
        "GX_T_SSAO": "0",
        "GX_T_PARTICLES": "0",
        "GX_T_HUD": "0",
    })
    result = audit.run_scene(
        SCENE, environment, width=WIDTH, height=HEIGHT, frames=FRAME + 20,
        shot_frame=FRAME, screenshot_dir=directory, timeout=120, check=True,
        extra_args=("--showcase-minimal",))
    with Image.open(latest(directory)) as image:
        pixels = np.asarray(image.convert("RGB"), dtype=np.int16)
    return pixels, audit.strip_ansi(result.stdout or "")


def compare(reference, variant):
    delta = np.abs(reference - variant)
    mse = float((delta.astype(np.float64) ** 2).mean())
    return {
        "psnr": float("inf") if mse == 0 else 10.0 * math.log10((255.0 ** 2) / mse),
        "mean": float(delta.mean()),
        "max": int(delta.max()),
        "outlier": float((delta.max(axis=2) > OUTLIER_DELTA).mean()),
        "changed": float((delta.max(axis=2) > 0).mean()),
    }


def probe_env(path, extra=None):
    overrides = {
        "GX_TEXTURE_PROBE": str(path),
        "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
    }
    if extra:
        overrides.update(extra)
    return scenario_env(overrides)


def fallback_run(path):
    result = audit.run_scene(
        "--showcase", probe_env(path), width=320, height=240,
        frames=2, shot_frame=1, timeout=30, check=True)
    return audit.strip_ansi(result.stdout or "")


def dds_mip_run(path, extra):
    result = audit.run_scene(
        "--showcase", probe_env(path, extra), width=64, height=64,
        frames=2, shot_frame=1, timeout=30, check=False)
    return audit.strip_ansi(result.stdout or "")


def dds_format_run(path):
    result = audit.run_scene(
        "--showcase", probe_env(path, {"GX_T_DDS_FORMAT_TRACE": "1"}),
        width=64, height=64, frames=2, shot_frame=1, timeout=30,
        check=False)
    return audit.strip_ansi(result.stdout or "")


def fifo_run(path):
    result = audit.run_scene(
        "--showcase", probe_env(path), width=320, height=240,
        frames=2, shot_frame=1, timeout=30, check=False)
    return result.returncode, audit.strip_ansi(result.stdout or "")


def fallback_probe(out, missing_log, real_log):
    (out / "fallback_missing.log").write_text(missing_log)
    (out / "fallback_real.log").write_text(real_log)
    pattern = (r"TEXTURE_PROBE: path=\S+ id=(\d+) width=(\d+) "
               r"height=(\d+) mips=(\d+) format=0x[0-9a-f]+ fallback=(\d)")
    missing_match = re.search(pattern, missing_log)
    real_match = re.search(pattern, real_log)
    if not missing_match or not real_match:
        raise RuntimeError("texture fallback probe did not report")
    return {
        "missing_id": int(missing_match.group(1)),
        "missing_size": [int(missing_match.group(2)),
                         int(missing_match.group(3))],
        "missing_fallback": int(missing_match.group(5)),
        "real_id": int(real_match.group(1)),
        "real_fallback": int(real_match.group(5)),
    }


def dds_mip_file(root):
    path = root / "odd.dds"
    header = bytearray(128)
    header[0:4] = b"DDS "
    struct.pack_into("<I", header, 4, 124)
    struct.pack_into("<I", header, 8, 0x00081007)
    struct.pack_into("<I", header, 12, 5)
    struct.pack_into("<I", header, 16, 7)
    struct.pack_into("<I", header, 28, 1)
    struct.pack_into("<I", header, 76, 32)
    struct.pack_into("<I", header, 80, 0x4)
    header[84:88] = b"DXT1"
    struct.pack_into("<I", header, 108, 0x1000)
    path.write_bytes(bytes(header) + bytes([0xFF] * 32))
    return path


def dds_mip_probe(out, normal, rejected):
    """A one-level odd DDS must generate and clamp a real 7x5 chain."""
    (out / "dds_mip_normal.log").write_text(normal)
    (out / "dds_mip_rejected.log").write_text(rejected)
    pattern = (r"DDS_MIPS: id=\d+ declared=(\d+) generated=(\d) "
               r"maxLevel=(-?\d+) hint=0x([0-9a-f]+)")
    normal_match = re.search(pattern, normal)
    reject_match = re.search(pattern, rejected)
    if not normal_match or not reject_match:
        raise RuntimeError("DDS mip probe did not report")
    return {
        "declared": int(normal_match.group(1)),
        "generated": int(normal_match.group(2)),
        "max_level": int(normal_match.group(3)),
        "hint": int(normal_match.group(4), 16),
        "rejected_declared": int(reject_match.group(1)),
        "rejected_generated": int(reject_match.group(2)),
        "rejected_max_level": int(reject_match.group(3)),
        "loaded": "DDS: loaded" in normal,
    }


def dds_format_file(root, name, fourcc, dxgi=None, block=b"\0" * 16):
    path = root / name
    header = bytearray(128)
    header[0:4] = b"DDS "
    struct.pack_into("<I", header, 4, 124)
    struct.pack_into("<I", header, 8, 0x00081007)
    struct.pack_into("<I", header, 12, 4)
    struct.pack_into("<I", header, 16, 4)
    struct.pack_into("<I", header, 20, len(block))
    struct.pack_into("<I", header, 28, 1)
    struct.pack_into("<I", header, 76, 32)
    struct.pack_into("<I", header, 80, 0x4)
    header[84:88] = fourcc
    struct.pack_into("<I", header, 108, 0x1000)
    payload = block
    if dxgi is not None:
        payload = struct.pack("<IIIII", dxgi, 3, 0, 1, 0) + block
    path.write_bytes(bytes(header) + payload)
    return path


def dds_format_cases(root):
    return tuple(
        (name, dds_format_file(root, name, fourcc, dxgi, block), expected)
        for name, fourcc, dxgi, block, expected in DDS_FORMAT_CASES)


def dds_format_probe(cases, fetch_log):
    found = {}
    for name, _path, expected in cases:
        log = fetch_log(name)
        match = re.search(
            r"DDS_FORMAT: fourCC=0x([0-9a-f]+) dxgi=(\d+) "
            r"internal=0x([0-9a-f]+)", log)
        if not match:
            raise RuntimeError(f"DDS format trace missing for {name}")
        found[name] = int(match.group(3), 16)
        if found[name] != expected:
            raise RuntimeError(
                f"{name}: internal 0x{found[name]:x} != 0x{expected:x}")
    return found


def fifo_available():
    return os.name != "nt" and hasattr(os, "mkfifo")


def fifo_sidecar(out, result):
    """A non-regular .dds candidate must not block or replace the PNG."""
    returncode, log = result
    (out / "fifo_sidecar.log").write_text(log, encoding="utf-8")
    if returncode != 0:
        raise RuntimeError("FIFO sidecar probe exited "
                           f"{returncode}")
    if "TEXTURE_PROBE:" not in log:
        raise RuntimeError("FIFO sidecar probe did not report a texture")
    return {"probe": True, "dds_loaded": "DDS: loaded" in log}


def checks(out):
    stack = contextlib.ExitStack()
    scenarios = None
    failed = False
    pending_error = None
    pending_stage = None
    submitted = set()
    format_cases = ()
    fifo_path = None

    def record(stage, error):
        nonlocal pending_error, pending_stage
        if pending_error is None:
            pending_error = error
            pending_stage = stage

    def submit_scenario(stage, key, function, *args, **kwargs):
        if pending_error is not None:
            return False
        try:
            scenarios.submit(key, function, *args, **kwargs)
        except Exception as error:
            record(stage, error)
            return False
        submitted.add(key)
        return True

    def raise_pending(stage):
        if pending_stage == stage:
            raise pending_error

    try:
        try:
            scenarios = ScenarioPool()
            submit_scenario("capture", "png", capture, out, "png", True)
            submit_scenario("capture", "dds", capture, out, "dds", False)
            if pending_error is None:
                try:
                    fallback_temp = Path(stack.enter_context(
                        tempfile.TemporaryDirectory(
                            prefix="texture-fallback-", dir=out)))
                    missing_asset = fallback_temp / "missing_asset.png"
                    real_asset = (audit.ROOT / "resources" / "texture" /
                                  "orb.png")
                except Exception as error:
                    record("fallback", error)
                if pending_error is None:
                    submit_scenario("fallback", "fallback_missing",
                                    fallback_run, missing_asset)
                    submit_scenario("fallback", "fallback_real",
                                    fallback_run, real_asset)
            if pending_error is None:
                try:
                    mip_temp = Path(stack.enter_context(
                        tempfile.TemporaryDirectory(
                            prefix="dds-mip-", dir=out)))
                    mip_path = dds_mip_file(mip_temp)
                except Exception as error:
                    record("mip", error)
                if pending_error is None:
                    submit_scenario("mip", "dds_mip_normal", dds_mip_run,
                                    mip_path, {})
                    submit_scenario("mip", "dds_mip_rejected", dds_mip_run,
                                    mip_path, {"GX_T_DDS_MIP_FAIL": "1"})
            if pending_error is None:
                try:
                    format_temp = Path(stack.enter_context(
                        tempfile.TemporaryDirectory(
                            prefix="dds-format-", dir=out)))
                except Exception as error:
                    record("format", error)
                if pending_error is None:
                    for name, fourcc, dxgi, block, expected in (
                            DDS_FORMAT_CASES):
                        try:
                            path = dds_format_file(
                                format_temp, name, fourcc, dxgi, block)
                        except Exception as error:
                            record("format", error)
                            break
                        format_cases += ((name, path, expected),)
                        if not submit_scenario(
                                "format", "dds_format:" + name,
                                dds_format_run, path):
                            break
            if pending_error is None:
                try:
                    if fifo_available():
                        fifo_temp = Path(stack.enter_context(
                            tempfile.TemporaryDirectory(
                                prefix="fifo-sidecar-", dir=out)))
                        shutil.copy2(
                            audit.ROOT / "resources" / "texture" /
                            "orb.png", fifo_temp / "orb.png")
                        os.mkfifo(fifo_temp / "orb.dds")
                        fifo_path = fifo_temp / "orb.png"
                except Exception as error:
                    record("fifo", error)
                    fifo_path = None
                if pending_error is None and fifo_path is not None:
                    submit_scenario("fifo", "fifo", fifo_run, fifo_path)

            if "png" not in submitted:
                raise_pending("capture")
            png, png_log = scenarios.result("png")
            if "dds" not in submitted:
                raise_pending("capture")
            dds, dds_log = scenarios.result("dds")
            metrics = compare(png, dds)
            loaded = [name for name, _ in ASSETS if name in dds_log]
            leaked = [name for name, _ in ASSETS if name in png_log]
            sizes = {}
            for name, source in ASSETS:
                sidecar = audit.ROOT / "resources" / "texture"
                sidecar = sidecar / (
                    "misc" if source.endswith("misc/testcard.png") else "")
                sidecar = sidecar / name
                with Image.open(audit.ROOT / source) as image:
                    raw = image.width * image.height * 4
                sizes[name] = {
                    "file_bytes": sidecar.stat().st_size,
                    "raw_rgba8_bytes": raw,
                    "ratio": sidecar.stat().st_size / raw if raw else 0.0,
                }
            failures = []
            if metrics["psnr"] < PSNR_MIN:
                failures.append("PSNR %.2f < %.2f" % (
                    metrics["psnr"], PSNR_MIN))
            if metrics["mean"] > MEAN_MAX:
                failures.append("mean %.4f > %.4f" % (
                    metrics["mean"], MEAN_MAX))
            if metrics["max"] > MAX_DELTA:
                failures.append("max %d > %d" % (
                    metrics["max"], MAX_DELTA))
            if metrics["outlier"] > OUTLIER_FRAC_MAX:
                failures.append("outlier %.6f > %.6f" % (
                    metrics["outlier"], OUTLIER_FRAC_MAX))
            if metrics["changed"] > CHANGED_MAX:
                failures.append("changed %.4f > %.4f" % (
                    metrics["changed"], CHANGED_MAX))
            if len(loaded) != len(ASSETS):
                failures.append("sidecars not loaded: " + ", ".join(
                    name for name, _ in ASSETS if name not in loaded))
            if leaked:
                failures.append(
                    "PNG arm loaded sidecars: " + ", ".join(leaked))
            for name, size in sizes.items():
                if size["ratio"] >= 0.5:
                    failures.append(
                        "%s is not at least 2x smaller than RGBA8" % name)

            if "fallback_missing" not in submitted:
                raise_pending("fallback")
            missing_log = scenarios.result("fallback_missing")
            if "fallback_real" not in submitted:
                raise_pending("fallback")
            real_log = scenarios.result("fallback_real")
            fallback = fallback_probe(out, missing_log, real_log)
            if (fallback["missing_id"] == 0
                    or fallback["missing_size"] != [4, 4]
                    or fallback["missing_fallback"] != 1
                    or fallback["real_id"] == 0
                    or fallback["real_fallback"] != 0):
                failures.append(
                    f"texture fallback identity failed: {fallback}")

            if "dds_mip_normal" not in submitted:
                raise_pending("mip")
            normal_log = scenarios.result("dds_mip_normal")
            if "dds_mip_rejected" not in submitted:
                raise_pending("mip")
            rejected_log = scenarios.result("dds_mip_rejected")
            dds_mips = dds_mip_probe(out, normal_log, rejected_log)
            submitted_formats = tuple(
                case for case in format_cases
                if "dds_format:" + case[0] in submitted)
            dds_formats = dds_format_probe(
                submitted_formats,
                lambda name: scenarios.result("dds_format:" + name))
            raise_pending("format")
            if (not dds_mips["loaded"] or dds_mips["declared"] != 3
                    or dds_mips["generated"] != 1
                    or dds_mips["max_level"] != 2
                    or dds_mips["hint"] != 0):
                failures.append(f"DDS generated mip arm failed: {dds_mips}")
            if (dds_mips["rejected_declared"] != 1
                    or dds_mips["rejected_generated"] != 0
                    or dds_mips["rejected_max_level"] != 0):
                failures.append(f"DDS mip rejection failed: {dds_mips}")
            raise_pending("fifo")
            fifo_result = None
            if fifo_path is not None:
                fifo_result = fifo_sidecar(
                    out, scenarios.result("fifo"))
            report = {
                "frame": FRAME, "size": [WIDTH, HEIGHT], "metrics": metrics,
                "loaded": loaded, "leaked": leaked, "sizes": sizes,
                "dds_mips": dds_mips, "dds_formats": dds_formats,
                "fallback": fallback, "fifo_sidecar": fifo_result,
            }
        except BaseException:
            failed = True
            raise
        finally:
            try:
                if scenarios is not None:
                    scenarios.close(cancel=failed)
            except Exception as error:
                message = str(error) or type(error).__name__
                if failed:
                    print(f"TEXTURE_ASSETS: FAIL — {message}",
                          file=sys.stderr)
                else:
                    raise RuntimeError(message) from error
        active_stack = stack
        stack = None
        try:
            active_stack.close()
        except Exception as error:
            message = str(error) or type(error).__name__
            raise RuntimeError(message) from error
        (out / "report.json").write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n",
            encoding="utf-8")
        print("TEXTURE_ASSETS: frame=%d %dx%d" % (FRAME, WIDTH, HEIGHT))
        print("  image: PSNR %.2f dB mean %.4f max %d outlier %.6f%% "
              "changed %.4f%%"
              % (metrics["psnr"], metrics["mean"], metrics["max"],
                 metrics["outlier"] * 100.0, metrics["changed"] * 100.0))
        for name, size in sizes.items():
            print("  %s: %d B vs RGBA8 %d B (%.2fx)"
                  % (name, size["file_bytes"], size["raw_rgba8_bytes"],
                     size["ratio"]))
        print("  fallback: missing=%d/%dx%d flag=%d real=%u flag=%d" % (
            fallback["missing_id"], fallback["missing_size"][0],
            fallback["missing_size"][1], fallback["missing_fallback"],
            fallback["real_id"], fallback["real_fallback"]))
        print("  DDS mips: declared=%d generated=%d maxLevel=%d hint=0x%x "
              "rejected=%d/%d/%d" % (
                  dds_mips["declared"], dds_mips["generated"],
                  dds_mips["max_level"], dds_mips["hint"],
                  dds_mips["rejected_declared"],
                  dds_mips["rejected_generated"],
                  dds_mips["rejected_max_level"]))
        print("DDS_FORMATS: bc1=0x%x bc3=0x%x dx10=0x%x srgb=0x%x"
              % (dds_formats["bc1-legacy.dds"], dds_formats["bc3-legacy.dds"],
                 dds_formats["bc3-dx10.dds"], dds_formats["bc3-srgb.dds"]))
        if report["fifo_sidecar"] is not None:
            print("  FIFO sidecar: PNG probe survived, DDS loaded=%s"
                  % report["fifo_sidecar"]["dds_loaded"])
            if report["fifo_sidecar"]["dds_loaded"]:
                failures.append("FIFO .dds sidecar was opened")
        if failures:
            for failure in failures:
                print("  FAIL " + failure)
            print("TEXTURE_ASSETS: FAIL")
            return 1
        print("TEXTURE_ASSETS: PASS — sidecars load, image budget and VRAM hold")
        return 0
    except BaseException:
        if stack is not None:
            active_stack = stack
            stack = None
            try:
                active_stack.close()
            except Exception as error:
                message = str(error) or type(error).__name__
                print(f"TEXTURE_ASSETS: FAIL — {message}",
                      file=sys.stderr)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)

    missing = [name for name, _ in ASSETS
               if not (audit.ROOT / "resources" / "texture" / name).is_file()
               and not (audit.ROOT / "resources" / "texture" / "misc" / name).is_file()]
    if missing:
        print("TEXTURE_ASSETS: FAIL — missing sidecars: " + ", ".join(missing))
        return 1
    return checks(out)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError) as error:
        print("TEXTURE_ASSETS: FAIL — %s" % error)
        sys.exit(1)
