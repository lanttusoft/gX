#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I122 GL 4.3 compute lane — build the opt-in compute binary, run the
#   row-FFT analog mode on both paths, require the compute compile/ready
#   markers, and compare the CPU oracle capture with the GPU compose capture.
#   The raw testcard must differ from both, proving the filter actually ran.

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

import audit_common as audit


ROOT = audit.ROOT
CPU_BIN = audit.BIN
GPU_BUILD = ROOT / "build" / "compute"
GPU_BIN = GPU_BUILD / "gX_build"
TESTCARD = ROOT / "resources" / "texture" / "misc" / "testcard.png"
TIMEOUT = 300


def clean_env(**extra):
    environment = {k: v for k, v in os.environ.items()
                   if not k.startswith("GX_")}
    environment["DISPLAY"] = os.environ.get("DISPLAY", ":1")
    environment["GX_NO_SETTINGS_SAVE"] = "1"
    environment["GX_AUDIT_WINDOW"] = "hidden"
    environment["GX_SKIP_TESTS"] = "1"
    environment["GX_AUDIO_MUTE"] = "1"
    environment["GX_FRAMES"] = "30"
    environment["GX_SHOT_FRAME"] = "20"
    environment.update(extra)
    return environment


def checked(command, timeout=TIMEOUT):
    result = subprocess.run(command, cwd=str(ROOT), text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            timeout=timeout)
    if result.returncode != 0:
        print(result.stdout[-4000:], end="")
        raise RuntimeError("command failed: " + " ".join(command))
    return result.stdout


def capture(binary, shots, extra_env):
    result = subprocess.run(
        [str(binary), "--analog", "--analog-mode", "fft",
         "--screenWidth", "640", "--screenHeight", "480",
         "--ai-screenshot-final"],
        cwd=str(ROOT), env=clean_env(GX_SCREENSHOT_DIR=str(shots),
                                     **extra_env),
        capture_output=True, text=True, timeout=TIMEOUT)
    log = audit.strip_ansi(result.stdout + result.stderr)
    if result.returncode != 0:
        print(log[-4000:], end="")
        raise RuntimeError(f"{binary} exited {result.returncode}")
    shot = audit.newest_shot(shots)
    if shot is None:
        raise RuntimeError(f"{binary} produced no screenshot")
    return log, shot


def metrics(first_path, second_path):
    first = audit.load_rgb(first_path)
    second = audit.load_rgb(second_path)
    if first.shape != second.shape:
        raise RuntimeError("screenshot size mismatch")
    delta = np.abs(first - second)
    return (float(delta.mean()), int(delta.max()),
            float((delta.max(axis=2) > 2).mean()))


def main():
    failures = []
    try:
        checked(["cmake", "-B", str(GPU_BUILD), str(ROOT),
                 "-DCMAKE_BUILD_TYPE=Debug", "-DGX_COMPUTE=ON"])
        checked(["cmake", "--build", str(GPU_BUILD), "--target", "gX_build",
                 "-j" + str(os.cpu_count() or 1)])
        if not CPU_BIN.is_file() or not GPU_BIN.is_file():
            raise RuntimeError("default or compute binary missing")

        with tempfile.TemporaryDirectory(
                prefix="row_fft_compute_", dir="/tmp/opencode") as temp:
            root = Path(temp)
            cpu_shots = root / "cpu"
            gpu_shots = root / "gpu"
            cpu_shots.mkdir()
            gpu_shots.mkdir()

            cpu_log, cpu_shot = capture(CPU_BIN, cpu_shots,
                                        {"GX_NO_COMPUTE": "0"})
            if "ANALOG: row FFT luma filter 640x480 (CPU fallback)" not in cpu_log:
                failures.append("default build did not report the CPU fallback")
            if "compute compile OK" in cpu_log:
                failures.append("default build unexpectedly compiled compute")

            gpu_log, gpu_shot = capture(GPU_BIN, gpu_shots,
                                        {"GX_NO_COMPUTE": "0"})
            if not re.search(
                    r"RHI_SHADER: 'row_fft_lab' compute compile OK", gpu_log):
                failures.append("compute row-FFT shader did not compile")
            if "ANALOG_ROW_FFT: GPU row FFT ready (640x480, fft 1024)" not in gpu_log:
                failures.append("GPU row-FFT state did not become ready")
            if "ANALOG: row FFT luma filter 640x480 (GPU compute)" not in gpu_log:
                failures.append("compute build did not report the GPU path")
            if "(CPU fallback)" in gpu_log:
                failures.append("compute build silently used the CPU fallback")

            if not failures:
                mean_delta, max_delta, changed = metrics(cpu_shot, gpu_shot)
                raw_mean, _, raw_changed = metrics(TESTCARD, cpu_shot)
                raw_gpu_mean, _, raw_gpu_changed = metrics(TESTCARD, gpu_shot)
                if mean_delta > 0.05 or max_delta > 2 or changed > 0.02:
                    failures.append(
                        "CPU/GPU parity exceeded tolerance "
                        f"(mean={mean_delta:.4f} max={max_delta} "
                        f"changed={changed:.4f})")
                if raw_mean < 0.1 or raw_changed < 0.01:
                    failures.append("CPU capture did not differ from the raw input")
                if raw_gpu_mean < 0.1 or raw_gpu_changed < 0.01:
                    failures.append("GPU capture did not differ from the raw input")
            else:
                mean_delta = max_delta = changed = 0.0
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        failures = [str(error)]

    if failures:
        for failure in failures:
            print(f"ROW_FFT_COMPUTE_CHECK: FAIL — {failure}")
        return 1
    print("ROW_FFT_COMPUTE_CHECK: PASS "
          f"(compute compile/ready, GPU path, CPU/GPU parity "
          f"mean={mean_delta:.4f} max={max_delta} changed={changed:.4f})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
