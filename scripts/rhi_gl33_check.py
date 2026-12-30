#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I171 — strict GL 3.3 sampler/split-FBO/state round-trip fixture. It
#   links the engine RHI/wrapper symbols against a hidden 3.3 core context and
#   checks one live object through anisotropic -> trilinear -> point, a
#   target-aware array transition, and a split-FBO save/restore with an
#   asymmetric blend equation and scissor box.
"""Build and run the strict GL 3.3 RHI round-trip fixture."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import audit_common as audit


ROOT = audit.ROOT
FIXTURE = ROOT / "scripts" / "fixtures" / "rhi_gl33"
OUT = audit.SCRATCH / "rhi_gl33_check"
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


#[ai: idea=GX-I349] require live shader program-use cache and observer witnesses.
def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.out.resolve()
    OUT.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=OUT))
    binary = run / "rhi_gl33"

    if not ENGINE_LIB.exists() or not RAYLIB_LIB.exists():
        print("RHI_GL33_CHECK: FAIL — build the engine archive first",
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
        if "context=3.3" not in log:
            raise RuntimeError("fixture did not receive a strict GL 3.3 context")
        if "GL_STATE_DIFF" in log:
            raise RuntimeError("state snapshot reported a round-trip diff")
        if "RHI_TRACE_FIRST" not in log or "trace_probe" not in log:
            raise RuntimeError("call-trace fixture did not emit its dump")
        if "RHI_BUDGET pass=budget_pass" not in log:
            raise RuntimeError("error-budget pass summary missing")
        if "RHI_BUDGET frame=7" not in log:
            raise RuntimeError("error-budget frame summary missing")
        if "RHI_CAPS label=fixture_caps" not in log:
            raise RuntimeError("capability report missing")
        if "RHI_CAPS hardware gles=0" not in log:
            raise RuntimeError("capability feature report missing")
        if "RHI_CONTEXT label=fixture owner=1" not in log:
            raise RuntimeError("context owner report missing")
        if "non-owner thread" not in log:
            raise RuntimeError("foreign-thread ownership witness missing")
        if "RHI_STATE label=fixture_snapshot" not in log:
            raise RuntimeError("state snapshot dump missing")
        if "RHI_VALIDATE: buffer" not in log:
            raise RuntimeError("buffer validation witness missing")
        if "RHI_VALIDATE: sampler" not in log:
            raise RuntimeError("sampler validation witness missing")
        if "RHI_BUFFER label=ownership_live" not in log:
            raise RuntimeError("live buffer ownership dump missing")
        if "RHI_BUFFER bind target=0x8a11 index=0 buffer=" not in log:
            raise RuntimeError("indexed buffer ownership dump missing")
        if "RHI_BUFFER label=ownership_dump" not in log:
            raise RuntimeError("buffer ownership dump missing")
        if "use after delete" not in log:
            raise RuntimeError("buffer use-after-delete witness missing")
        if "RHI_NAN_INJECT: injected NaN into" not in log:
            raise RuntimeError("typed NaN injection witness missing")
        if "RHI_GL33_CHECK: PASS" not in log:
            raise RuntimeError("fixture did not report PASS")
        if "BLEND_STATE_ROUNDTRIP: PASS inclusive cache-hit" not in log:
            raise RuntimeError("blend snapshot round-trip witness missing")
        if "RHI_SHADER_USE_CACHE: PASS" not in log:
            raise RuntimeError("shader program-use cache witness missing")
        if "RHI_SHADER_PROGRAM_OBSERVER: PASS" not in log:
            raise RuntimeError("shader program observer witness missing")
        if "RAYLIB_BATCH_OBSERVER: PASS" not in log:
            raise RuntimeError("raylib batch observer witness missing")
        print("RHI_GL33_CHECK: PASS 2D/array sampler state "
              "vao/texture-unit/sampler blend-equation scissor split-fbo "
              "nested-pop formatted-rt-unload format-labels mutable-mip-storage "
              "call-trace buffer-validation buffer-ownership caps-report "
              "thread-ownership nan-injection sampler-validation "
              "state-snapshot message-ring error-budget debug-groups "
              "validation-binding strict-validation shader-watch "
              "shader-program-cache shader-program-observer "
              "raylib-batch-observer")
        return 0
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"RHI_GL33_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
