#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I178 — prefer RAM-backed paths for disposable gate scratch and shader
#   cache state; every choice remains overridable through the environment.
"""Shared scratch/cache path selection for gX tooling."""

import os
import shutil
import sys
import tempfile
from pathlib import Path


LINUX_TMPFS_MAGIC = 0x01021994


def _is_tmpfs(path):
    # Python's statvfs_result does not expose f_type on every build; read the
    # Linux mount table instead and fall back to the classic magic check.
    candidate = os.path.realpath(str(path)).rstrip("/") or "/"
    try:
        with open("/proc/mounts", "r", encoding="utf-8",
                  errors="replace") as mounts:
            for line in mounts:
                fields = line.split()
                if len(fields) < 3 or fields[2] != "tmpfs":
                    continue
                mount = fields[1].replace("\\040", " ").rstrip("/") or "/"
                if candidate == mount or candidate.startswith(mount + "/"):
                    return True
    except OSError:
        pass
    try:
        return os.statvfs(str(path)).f_type == LINUX_TMPFS_MAGIC
    except (AttributeError, OSError, ValueError):
        return False


def _usable(path, minimum_free=512 * 1024 * 1024):
    try:
        path = Path(path)
        if not path.is_dir() or not os.access(str(path), os.W_OK):
            return False
        return shutil.disk_usage(str(path)).free >= minimum_free
    except OSError:
        return False


def _suffix():
    getuid = getattr(os, "getuid", None)
    return f"-{getuid()}" if getuid else ""


def scratch_root():
    """Disposable gate scratch, preferring a RAM-backed filesystem."""
    configured = os.environ.get("GX_SCRATCH")
    if configured:
        return Path(configured)
    if sys.platform.startswith("linux"):
        # Keep the historical /tmp/opencode path when /tmp is already tmpfs.
        if _is_tmpfs("/tmp"):
            return Path("/tmp/opencode")
        shm = Path("/dev/shm")
        if _usable(shm):
            return shm / f"gx-audit{_suffix()}"
    return Path(tempfile.gettempdir()) / "opencode"


def cache_root():
    """Persistent-enough tooling cache, preferring RAM."""
    configured = os.environ.get("GX_CACHE_ROOT")
    if configured:
        return Path(configured)
    if sys.platform.startswith("linux"):
        if _is_tmpfs("/tmp"):
            return Path("/tmp") / f"gx-cache{_suffix()}"
        shm = Path("/dev/shm")
        if _usable(shm):
            return shm / f"gx-cache{_suffix()}"
    return Path(tempfile.gettempdir()) / f"gx-cache{_suffix()}"


def shader_cache():
    """GL program-binary cache; gates use this instead of the repo tree."""
    configured = os.environ.get("GX_SHADER_CACHE_DIR")
    if configured:
        return Path(configured)
    return cache_root() / "shader"
