#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I171 P0 — headless GLES 3.2 loader/context gate. EGL surfaceless
#   plus Mesa software; no X11/Wayland window and no host display contact.
"""Build and run the headless ES 3.2 RHI fixture on EGL surfaceless."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile

import audit_common as audit


ROOT = audit.ROOT
BUILD = ROOT / "build" / "gles"
ENGINE_LIB = BUILD / "libgx_engine_core.a"
RAYLIB_LIB = BUILD / "raylib_build" / "raylib" / "libraylib.a"
FIXTURE = ROOT / "scripts" / "fixtures" / "rhi_gles"
OUT = audit.SCRATCH / "rhi_gles_check"


def run(command, log, timeout, env=None):
    result = subprocess.run(command, cwd=ROOT, env=env, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            timeout=timeout)
    with log.open("a") as handle:
        handle.write(result.stdout or "")
        handle.write(result.stderr or "")
    return result.returncode, audit.strip_ansi(result.stdout or "")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="run_", dir=OUT))
    log = run_dir / "gles.log"
    log.write_text("")
    try:
        code, _ = run(["cmake", "-S", str(ROOT), "-B", str(BUILD),
                       "-DGX_GLES=ON", "-DGX_COMPUTE=OFF",
                       "-DGX_ENABLE_RENDERER=ON", "-DGX_ENABLE_SCENE=ON",
                       "-DGX_USE_ANGELSCRIPT=OFF",
                       "-DCMAKE_BUILD_TYPE=Debug"], log, 600)
        if code != 0:
            raise RuntimeError("GLES configure failed")
        code, _ = run(["cmake", "--build", str(BUILD), "-j",
                       str(os.cpu_count() or 2)], log, 900)
        if code != 0:
            raise RuntimeError("GLES build failed")
        if not ENGINE_LIB.is_file():
            raise RuntimeError("GLES engine archive missing")

        binary = run_dir / "rhi_gles"
        compile_command = [
            os.environ.get("CC", "cc"), "-std=gnu11", "-O1", "-g",
            "-Wall", "-Wextra", "-Wno-unused-parameter",
            "-ffunction-sections", "-fdata-sections",
            "-DGX_GLES=1", "-DGLAD_GLES2_USE_SYSTEM_EGL=1",
            "-D_GNU_SOURCE",
            "-I" + str(ROOT / "external" / "glad_gles32" / "include"),
            "-I" + str(ROOT / "external" / "raylib" / "src"),
            "-I" + str(ROOT / "external" / "raylib" / "src" / "external"),
            "-I" + str(ROOT / "src"),
            str(FIXTURE / "main.c"),
            "-Wl,--gc-sections", str(ENGINE_LIB), str(RAYLIB_LIB),
            "-lglfw", "-lX11", "-lEGL", "-lGLESv2", "-lm", "-ldl", "-lpthread",
            "-o", str(binary),
        ]
        code, _ = run(compile_command, log, 600)
        if code != 0:
            raise RuntimeError("GLES fixture build failed")

        environment = {}
        for key, value in os.environ.items():
            if key.startswith("GX_") or key in (
                    "DISPLAY", "WAYLAND_DISPLAY", "XDG_SESSION_TYPE",
                    "XDG_RUNTIME_DIR", "EGL_PLATFORM",
                    "EGL_VENDOR_LIBRARY_FILENAMES",
                    "__GLX_VENDOR_LIBRARY_NAME"):
                continue
            environment[key] = value
        mesaVendor = Path("/usr/share/glvnd/egl_vendor.d/50_mesa.json")
        if not mesaVendor.is_file():
            raise RuntimeError("Mesa EGL vendor file missing")
        environment.update({
            "EGL_PLATFORM": "surfaceless",
            "__EGL_VENDOR_LIBRARY_FILENAMES": str(mesaVendor),
            "LIBGL_ALWAYS_SOFTWARE": "1",
            "GALLIUM_DRIVER": "llvmpipe",
            "MESA_LOADER_DRIVER_OVERRIDE": "llvmpipe",
        })
        code, output = run([str(binary)], run_dir / "run.log", 120,
                           environment)
        if code != 0:
            raise RuntimeError(f"GLES fixture exited {code}")
        if "OpenGL ES 3.2" not in output:
            raise RuntimeError("fixture did not report ES 3.2")
        if "renderer=llvmpipe" not in output:
            raise RuntimeError("fixture did not use llvmpipe")
        if "RHI_GLES_CHECK: PASS" not in output:
            raise RuntimeError("fixture did not report PASS")
        print("RHI_GLES_CHECK: PASS context=ES3.2 loader=glad-gles32 "
              "renderer=llvmpipe texture-fbo-shader-readback")
        return 0
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"RHI_GLES_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run_dir}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
