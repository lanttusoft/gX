#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I171 — compile a hidden GL 4.3 compute fixture against the engine RHI
#   and require valid dispatch plus unbound/undersized SSBO and unbound-image
#   rejection, with a clean GL error queue.
"""Build and run the strict GL 4.3 compute ownership fixture."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import audit_common as audit


ROOT = audit.ROOT
FIXTURE = ROOT / "scripts" / "fixtures" / "rhi_compute"
OUT = audit.SCRATCH / "rhi_compute_check"
ENGINE_LIB = ROOT / "build" / "libgx_engine_core.a"
RAYLIB_LIB = ROOT / "build" / "raylib_build" / "raylib" / "libraylib.a"


def build(binary, log):
    compiler = os.environ.get("CC", "cc")
    command = [
        compiler, "-std=gnu11", "-O1", "-g", "-Wall", "-Wextra",
        "-Wno-unused-parameter", "-ffunction-sections", "-fdata-sections",
        "-I" + str(ROOT / "external" / "raylib" / "src"),
        "-I" + str(ROOT / "external" / "raylib" / "src" / "external"),
        "-I" + str(ROOT / "src"),
        str(FIXTURE / "main.c"),
        "-Wl,--gc-sections",
        str(ENGINE_LIB), str(RAYLIB_LIB),
        "-lglfw", "-lGL", "-lX11", "-lm", "-ldl", "-lpthread",
        "-o", str(binary),
    ]
    log.write_text(" ".join(command) + "\n")
    result = subprocess.run(command, capture_output=True, text=True)
    log.write_text(log.read_text() + (result.stdout or "") + (result.stderr or ""))
    if result.returncode != 0:
        raise RuntimeError(f"fixture link failed ({result.returncode})")


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.out.resolve()
    OUT.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=OUT))
    binary = run / "rhi_compute"

    if not ENGINE_LIB.exists() or not RAYLIB_LIB.exists():
        print("RHI_COMPUTE_CHECK: FAIL — build the engine archive first",
            file=sys.stderr)
        return 1

    environment = dict(os.environ)
    environment.setdefault("DISPLAY", ":1")
    try:
        build(binary, run / "build.log")
        result = subprocess.run([str(binary)], capture_output=True, text=True,
            timeout=120, env=environment)
        log = (result.stdout or "") + (result.stderr or "")
        (run / "run.log").write_text(log)
        if result.returncode != 0:
            raise RuntimeError(f"fixture exited {result.returncode}")
        if "RHI_COMPUTE_CHECK: context=" not in log:
            raise RuntimeError("compute context line missing")
        if "RHI_VALIDATE: compute 'DispatchCompute' SSBO 'DataBlock' binding=0 has no buffer" not in log:
            raise RuntimeError("unbound SSBO witness missing")
        if "size=4 < required=16" not in log:
            raise RuntimeError("undersized SSBO witness missing")
        if "image 'outImage[0]' unit=0 is unbound" not in log:
            raise RuntimeError("unbound image witness missing")
        if "RHI_BUFFER label=compute_buffers" not in log:
            raise RuntimeError("compute buffer dump missing")
        if "label=compute_ssbo" not in log:
            raise RuntimeError("compute SSBO owner label missing")
        if "RHI_LABELS: PASS texture buffer vao fbo renderbuffer query " \
                "fallback group-depth" not in log:
            raise RuntimeError("object label/group marker witness missing")
        if "RHI_COMPUTE_CHECK: PASS" not in log:
            raise RuntimeError("fixture did not report PASS")
        print("RHI_COMPUTE_CHECK: PASS compute-ssbo compute-image "
              "object-labels group-markers readback unbound undersized "
              "skipped clean-queue")
        return 0
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"RHI_COMPUTE_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
