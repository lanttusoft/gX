#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I116 K1 — display-independent kernel admission. The cluster-off
#   executable must link and pass --test-only with no DISPLAY/WAYLAND_DISPLAY,
#   and its compilation database must contain no renderer/scene sources.
#   This is a CPU/link contract, not a NULL-window visual smoke.

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import unit_result


ROOT = Path(__file__).resolve().parents[1]
MARKER = unit_result.ZERO_ERRORS_MARKER


def main():
    build = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("build/kernel")
    if not build.is_absolute():
        build = ROOT / build
    binary = build / "gX_build"
    database = build / "compile_commands.json"
    if not binary.is_file():
        print(f"KERNEL_CPU_CHECK: FAIL: missing executable {binary}",
              file=sys.stderr)
        return 1
    if not database.is_file():
        print(f"KERNEL_CPU_CHECK: FAIL: missing {database}", file=sys.stderr)
        return 1

    entries = json.loads(database.read_text())
    cluster = []
    for entry in entries:
        path = str(entry.get("file", "")).replace("\\", "/")
        if "/src/renderer/" in path or "/src/scene/" in path:
            cluster.append(path)
    if cluster:
        print("KERNEL_CPU_CHECK: FAIL: cluster sources in kernel database",
              file=sys.stderr)
        for path in sorted(set(cluster))[:10]:
            print(f"  {path}", file=sys.stderr)
        return 1

    scratch = Path(os.environ.get(
        "GX_SCRATCH", Path(tempfile.gettempdir()) / "opencode"))
    scratch.mkdir(parents=True, exist_ok=True)
    log = scratch / "gx_test_only_kernel.log"
    environment = dict(os.environ)
    for key in ("DISPLAY", "WAYLAND_DISPLAY", "GX_RUN_TESTS", "GX_MATH_DUMP"):
        environment.pop(key, None)
    environment["GX_NO_SETTINGS_SAVE"] = "1"
    environment["GX_SKIP_TESTS"] = "0"
    environment["GX_SCRATCH"] = str(scratch)
    result = subprocess.run([str(binary), "--test-only"],
                            cwd=ROOT, env=environment, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            timeout=600)
    log_text = result.stdout or ""
    log.write_text(log_text)
    error = unit_result.validate(result.returncode, log_text,
                                 require_suite=True,
                                 label="kernel --test-only")
    if error:
        print(f"KERNEL_CPU_CHECK: FAIL: {error}, log {log}",
              file=sys.stderr)
        print(log_text[-4000:], file=sys.stderr)
        return 1
    print(f"KERNEL_CPU_CHECK: PASS — {len(entries)} TUs, no cluster sources, "
          f"zero-error --test-only without a display")
    return 0


if __name__ == "__main__":
    sys.exit(main())
