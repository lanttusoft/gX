#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I071 capability probes for optional gates. A probe returns
#   (available, detail); probes are side-effect free and never install or
#   download dependencies. gate_manifest validates names, audit_summary turns
#   an unavailable capability into SKIP or BLOCKED according to the gate's
#   mode/required_for.
"""Capability probes for gX gates and certificate classes."""

import ctypes.util
import os
import platform
import shutil
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def _display():
    value = os.environ.get("DISPLAY", "")
    return bool(value), f"DISPLAY={value or '<unset>'}"


def _glxinfo():
    binary = shutil.which("glxinfo")
    return bool(binary), f"glxinfo={binary or '<missing>'}"


def _gpu():
    available, detail = _display()
    if not available:
        return False, detail
    binary = shutil.which("glxinfo")
    if not binary:
        return False, "glxinfo not found; cannot confirm a GL context"
    try:
        result = subprocess.run([binary, "-B"], stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True,
                                timeout=8, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, f"glxinfo failed: {error}"
    if result.returncode != 0:
        return False, "glxinfo -B returned nonzero"
    return True, "glxinfo -B succeeded"


def _libclang():
    try:
        import clang.cindex  # noqa: F401
    except Exception as error:  # pragma: no cover - environment-dependent
        return False, f"python clang bindings unavailable: {error}"
    return True, "python clang bindings available"


def _clang_tidy():
    tidy = shutil.which("clang-tidy")
    diff = shutil.which("clang-tidy-diff") or shutil.which("clang-tidy-diff.py")
    if not tidy:
        return False, "clang-tidy not found"
    if not diff:
        return False, "clang-tidy-diff not found"
    return True, f"clang-tidy={tidy}; diff={diff}"


def _proofs_checkout():
    path = ROOT.parent / "proofs"
    return path.is_dir(), f"proofs={path}"


def _mathlib():
    path = ROOT.parent / "proofs" / ".lake" / "packages" / "mathlib"
    return path.is_dir(), f"mathlib={path}"


def _lake():
    binary = shutil.which("lake")
    return bool(binary), f"lake={binary or '<missing>'}"


def _ode():
    library = ctypes.util.find_library("ode")
    return bool(library), f"libode={library or '<missing>'}"


def _mingw():
    binary = shutil.which("x86_64-w64-mingw32-gcc")
    return bool(binary), f"mingw={binary or '<missing>'}"


def _wine():
    binary = shutil.which("wine")
    return bool(binary), f"wine={binary or '<missing>'}"


def _compiler():
    binary = os.environ.get("CC") or shutil.which("cc") or shutil.which("gcc")
    return bool(binary), f"compiler={binary or '<missing>'}"


def _platform():
    return True, f"{platform.system().lower()}-{platform.machine().lower()}"


PROBES = {
    "compiler": _compiler,
    "display": _display,
    "glxinfo": _glxinfo,
    "gpu": _gpu,
    "libclang": _libclang,
    "clang-tidy": _clang_tidy,
    "proofs-checkout": _proofs_checkout,
    "mathlib": _mathlib,
    "lake": _lake,
    "ode": _ode,
    "mingw": _mingw,
    "wine": _wine,
    "platform": _platform,
}


def probe(name, probes=None):
    table = PROBES if probes is None else probes
    func = table.get(name)
    if func is None:
        raise ValueError(f"unknown capability probe: {name}")
    try:
        available, detail = func()
    except Exception as error:  # fail closed, never crash the runner
        return {"name": name, "available": False,
                "detail": f"probe error: {error}"}
    return {"name": name, "available": bool(available),
            "detail": str(detail)}


def probe_all(names, probes=None):
    return [probe(name, probes) for name in names]


def describe(probes=None):
    table = PROBES if probes is None else probes
    return sorted(table)
