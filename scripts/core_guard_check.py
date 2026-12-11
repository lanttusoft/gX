#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I204 — Core guard pilot. The Core artifact drops the screen-code
#   presenter, rejects the --color-code family before backend init, keeps the
#   shared codec, and still boots a retained --gfx scene. The Default artifact
#   keeps the presenter. This is a manual profile witness, not a release gate.
"""Check the Core profile boundary for the --color-code presenter."""

import argparse
import os
import subprocess
import sys
from pathlib import Path

import audit_common as audit


ROOT = audit.ROOT
DEFAULT = ROOT / "build/release/gX_build"
CORE = ROOT / "build/core/gX_build"
REJECT = "not available in the Core profile"
PRESENTER = "gX_ColorCode_Present"
CODEC_SYMBOLS = ("gX_ColorCode_EncodeChunk", "gX_ColorCode_EncodeMulti")
CODEC_OBJECTS = (
    "build/core/CMakeFiles/gx_engine_core.dir/src/common/color_code.c.o",
    "build/core/CMakeFiles/gx_engine_core.dir/src/common/color_code_tv.c.o",
    "build/core/CMakeFiles/gx_engine_core.dir/src/common/color_code_detect.c.o",
)


def nm_symbols(binary):
    result = subprocess.run(
        ["nm", str(binary)], capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"nm failed on {binary}")
    symbols = set()
    for line in result.stdout.splitlines():
        fields = line.split()
        if len(fields) >= 3:
            symbols.add(fields[-1])
    return symbols


def check_symbols(default, core):
    default_symbols = nm_symbols(default)
    core_symbols = nm_symbols(core)
    if PRESENTER not in default_symbols:
        raise RuntimeError("Default artifact lost the screen-code presenter")
    if PRESENTER in core_symbols:
        raise RuntimeError("Core artifact still contains the presenter")
    codec_symbols = sum(1 for symbol in CODEC_SYMBOLS
                        if symbol in core_symbols)
    return len(default_symbols), len(core_symbols), codec_symbols


def check_compile_inputs(default, core):
    default_obj = (ROOT / "build/release/CMakeFiles/gX_build.dir/src/tools/"
                   "color_code_present.c.o")
    core_obj = (ROOT / "build/core/CMakeFiles/gX_build.dir/src/tools/"
                "color_code_present.c.o")
    if not default_obj.is_file():
        raise RuntimeError("Default presenter object is missing")
    if core_obj.exists():
        raise RuntimeError("Core still compiles the presenter object")
    codec_bytes = 0
    for relative in CODEC_OBJECTS:
        path = ROOT / relative
        if not path.is_file():
            raise RuntimeError(
                f"Core lost the shared codec object {relative}")
        codec_bytes += path.stat().st_size
    return default_obj.stat().st_size, codec_bytes


def run(command, environment, timeout):
    return subprocess.run(
        command, cwd=ROOT, env=environment, capture_output=True, text=True,
        timeout=timeout, check=False)


def check_reject(core):
    environment = dict(os.environ)
    environment.update({"GX_NO_SETTINGS_SAVE": "1",
                        "GX_AUDIT_WINDOW": "hidden"})
    result = run([str(core), "--color-code", "test"], environment, 20)
    output = (result.stdout or "") + (result.stderr or "")
    if result.returncode == 0:
        raise RuntimeError("Core accepted --color-code")
    if REJECT not in output:
        raise RuntimeError(
            f"Core rejection message missing: {output[-300:]}")
    if "InitWindow" in output or "[BACKEND]" in output:
        raise RuntimeError(
            "Core initialized the backend before rejecting --color-code")
    return result.returncode


def check_retained(core):
    environment = dict(os.environ)
    environment.update({
        "GX_FIXED_DT": "0.0166666667",
        "GX_FRAMES": "2",
        "GX_AUDIT_WINDOW": "hidden",
        "GX_NO_SETTINGS_SAVE": "1",
        "GX_SKIP_TESTS": "1",
        "GX_EDITOR_DEFAULT_SCENE": "0",
    })
    result = run([str(core), "--gfx"], environment, 120)
    output = (result.stdout or "") + (result.stderr or "")
    if result.returncode != 0:
        raise RuntimeError(
            f"Core --gfx failed ({result.returncode}): {output[-500:]}")
    if "[BACKEND]" not in output:
        raise RuntimeError("Core --gfx did not initialize the backend")
    if "Unloading done" not in output:
        raise RuntimeError("Core --gfx did not complete the frame loop")
    return len(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--default", type=Path, default=DEFAULT)
    parser.add_argument("--core", type=Path, default=CORE)
    args = parser.parse_args()
    default = args.default.resolve()
    core = args.core.resolve()
    for path in (default, core):
        if not path.is_file():
            print(
                f"CORE_GUARD_CHECK: FAIL — missing {path}; "
                "run make lean and make core", file=sys.stderr)
            return 1
    try:
        default_symbols, core_symbols, codec_symbols = check_symbols(
            default, core)
        object_bytes, codec_bytes = check_compile_inputs(default, core)
        reject_rc = check_reject(core)
        gfx_bytes = check_retained(core)
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        print(f"CORE_GUARD_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    print(
        "CORE_GUARD_CHECK: PASS "
        f"default_symbols={default_symbols} core_symbols={core_symbols} "
        f"codec_symbols={codec_symbols} "
        f"presenter_obj={object_bytes}B codec_obj={codec_bytes}B "
        f"reject_rc={reject_rc} gfx_bytes={gfx_bytes}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
