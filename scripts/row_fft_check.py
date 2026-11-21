#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I122 CPU row-FFT lab gate — the visible analog mode must route, run
#   the CPU luma filter, match an independent NumPy oracle including the
#   shared chroma stage, and pass the row KAT. The GPU compute parity lane is
#   row_fft_compute_check.py.

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

import audit_common as audit


ROOT = audit.ROOT
BIN = audit.BIN
TESTCARD = ROOT / "resources" / "texture" / "misc" / "testcard.png"
TIMEOUT = 180


def clean_env(**extra):
    environment = {k: v for k, v in os.environ.items() if not k.startswith("GX_")}
    environment["DISPLAY"] = os.environ.get("DISPLAY", ":1")
    environment["GX_NO_SETTINGS_SAVE"] = "1"
    environment["GX_AUDIT_WINDOW"] = "hidden"
    environment["GX_SKIP_TESTS"] = "1"
    environment["GX_AUDIO_MUTE"] = "1"
    environment["GX_FRAMES"] = "60"
    environment.update(extra)
    return environment


def run(args, env):
    return subprocess.run([str(BIN), *args], cwd=str(ROOT), env=env,
                          capture_output=True, text=True, timeout=TIMEOUT)


#ai: independent NumPy oracle for the same row contract. It keeps I/Q from
#   the source, filters luma only, then applies the shared chroma bandwidth,
#   delay and ghost stage. This catches a filter/reconstruction mistake that a
#   CPU-vs-GPU comparison would share.
LUMA_CUTOFF = 0.32
CHROMA_CUTOFF = 0.35
CHROMA_DELAY = 2
CHROMA_GHOST = 0.25
CHROMA_RADIUS = int((1.0 - CHROMA_CUTOFF) * 4.0 + 0.5)


def blur_chroma(channel, radius):
    if radius <= 0:
        return channel.copy()
    _, width = channel.shape
    padded = np.pad(channel, ((0, 0), (radius, radius)), mode="edge")
    total = np.zeros_like(channel)
    for offset in range(radius * 2 + 1):
        total += padded[:, offset:offset + width]
    return total / float(radius * 2 + 1)


def reference_capture(source):
    height, width, _ = source.shape
    fft_size = 1
    while fft_size < width:
        fft_size <<= 1
    frequencies = np.minimum(np.arange(fft_size),
                             fft_size - np.arange(fft_size))
    response = 1.0 / (1.0 + ((frequencies / (fft_size / 2.0))
                             / LUMA_CUTOFF) ** 4)
    rgb = source.astype(np.float64) / 255.0
    luma = 0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]
    filtered = np.empty_like(luma)
    for y in range(height):
        spectrum = np.fft.fft(np.pad(luma[y], (0, fft_size - width)))
        filtered[y] = np.real(np.fft.ifft(spectrum * response))[:width]

    i = 0.596 * rgb[:, :, 0] - 0.274 * rgb[:, :, 1] - 0.322 * rgb[:, :, 2]
    q = 0.211 * rgb[:, :, 0] - 0.523 * rgb[:, :, 1] + 0.312 * rgb[:, :, 2]
    i = blur_chroma(i, CHROMA_RADIUS)
    q = blur_chroma(q, CHROMA_RADIUS)
    delay = np.clip(np.arange(width) - CHROMA_DELAY, 0, width - 1)
    i = (1.0 - CHROMA_GHOST) * i + CHROMA_GHOST * i[:, delay]
    q = (1.0 - CHROMA_GHOST) * q + CHROMA_GHOST * q[:, delay]

    output = np.empty_like(rgb)
    output[:, :, 0] = filtered + 0.956 * i + 0.621 * q
    output[:, :, 1] = filtered - 0.272 * i - 0.647 * q
    output[:, :, 2] = filtered - 1.106 * i + 1.703 * q
    return np.clip(np.floor(output * 255.0 + 0.5), 0, 255).astype(np.uint8)


def main():
    failures = []
    with tempfile.TemporaryDirectory(
            prefix="row_fft_check_", dir="/tmp/opencode") as temp:
        shots = Path(temp) / "shots"
        shots.mkdir()
        result = run(["--analog", "--analog-mode", "fft",
                      "--screenWidth", "640", "--screenHeight", "480",
                      "--ai-screenshot-final"],
                     clean_env(GX_FRAMES="60", GX_SHOT_FRAME="50",
                               GX_SCREENSHOT_DIR=str(shots)))
        log = audit.strip_ansi(result.stdout + result.stderr)
        if result.returncode != 0:
            failures.append(f"analog FFT run exited {result.returncode}")
        if "ANALOG: mode set from CLI to Row FFT (CPU/GPU)" not in log:
            failures.append("row FFT mode did not route from the CLI")
        if "ANALOG: row FFT luma filter 640x480 (CPU fallback)" not in log:
            failures.append("row FFT CPU fallback did not run")
        if "(GPU compute)" in log:
            failures.append("default build unexpectedly used the GPU path")
        if re.search(r"ANALOG_ROW_FFT:.*(FAIL|not independent|not attenuated)",
                     log):
            failures.append("row FFT KAT failure in the scene log")
        shot = audit.newest_shot(shots)
        if shot is None:
            failures.append("row FFT capture produced no screenshot")
        else:
            first = audit.load_rgb(shot)
            raw = audit.load_rgb(TESTCARD)
            if first.shape != raw.shape:
                failures.append("row FFT capture size differs from the testcard")
            else:
                delta = np.abs(first - raw)
                if delta.mean() < 0.1 or (delta.max(axis=2) > 2).mean() < 0.01:
                    failures.append("row FFT capture looks like the raw input")
                reference = reference_capture(raw)
                error = np.abs(first.astype(np.int16)
                               - reference.astype(np.int16))
                if (error.mean() > 0.05 or error.max() > 2
                        or (error.max(axis=2) > 0).mean() > 0.02):
                    failures.append(
                        "CPU capture differs from the NumPy oracle "
                        f"(mean={error.mean():.4f} max={error.max()})")

        tests = run(["--test-only"], clean_env())
        test_log = audit.strip_ansi(tests.stdout + tests.stderr)
        if tests.returncode != 0:
            failures.append(f"--test-only exited {tests.returncode}")
        if "ANALOG_ROW_FFT tests: all passed" not in test_log:
            failures.append("row FFT CPU KAT did not pass")

    if failures:
        for failure in failures:
            print(f"ROW_FFT_CHECK: FAIL — {failure}")
        return 1
    print("ROW_FFT_CHECK: PASS (CLI mode, CPU luma+chroma, NumPy oracle, "
          "capture, row KAT)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
