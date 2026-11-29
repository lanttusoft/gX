#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I171 — CPU fake-GL ownership/failure fixture. The target registry,
#   unit eviction, name reuse and FBO create/delete bookkeeping must hold
#   without a display or driver, and injected allocation/incomplete failures
#   must not publish a partial tuple.
"""Build and run the CPU fake-GL RHI ownership fixture."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import audit_common as audit


ROOT = audit.ROOT
FIXTURE = ROOT / "scripts" / "fixtures" / "rhi_fake_gl"
OUT = audit.SCRATCH / "rhi_fake_gl_check"
SOURCES = (
    ROOT / "src" / "rhi" / "rhi_tex.c",
    ROOT / "src" / "rhi" / "rhi_fbo.c",
    FIXTURE / "fake_gl.c",
    FIXTURE / "harness.c",
)


def build(binary, log):
    compiler = os.environ.get("CC", "cc")
    command = [
        compiler, "-std=gnu11", "-O1", "-g", "-Wall", "-Wextra",
        "-Wno-unused-parameter", "-Wno-unused-function",
        "-Werror=implicit-function-declaration",
        "-DGAME_BACKEND_GX",
        "-I" + str(FIXTURE),
        "-I" + str(ROOT / "src"),
        *[str(source) for source in SOURCES],
        "-o", str(binary),
    ]
    log.write_text(" ".join(command) + "\n")
    result = subprocess.run(command, capture_output=True, text=True)
    log.write_text(log.read_text() + (result.stdout or "") + (result.stderr or ""))
    if result.returncode != 0:
        raise RuntimeError(f"fixture compile failed ({result.returncode})")


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.out.resolve()
    OUT.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=OUT))
    binary = run / "rhi_fake_gl"

    try:
        build(binary, run / "build.log")
        result = subprocess.run([str(binary)], capture_output=True, text=True,
            timeout=60)
        (run / "run.log").write_text((result.stdout or "")
            + (result.stderr or ""))
        if result.returncode != 0:
            raise RuntimeError(f"fixture exited {result.returncode}")
        if "RHI_FAKE_GL_CHECK: PASS" not in (result.stdout or ""):
            raise RuntimeError("fixture did not report PASS")
        print("RHI_FAKE_GL_CHECK: PASS target-registry unit-eviction "
              "name-reuse fbo-create fbo-failure split-bind "
              "transactional-array-depth formatted-rt-teardown "
              "mutable-mip-storage")
        return 0
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"RHI_FAKE_GL_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
