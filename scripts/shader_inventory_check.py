#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I121 shader-inventory gate — unit controls, generated-index check and
#   consistency of stage/version/include classification. No shader execution.

import json
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "gen_shader_inventory.py"


def run(args, timeout=180):
    return subprocess.run(args, cwd=str(ROOT), text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          timeout=timeout)


def main():
    try:
        tests = run([sys.executable, "-m", "unittest", "discover",
                     "-s", "scripts", "-p", "test_shader_inventory.py"], 120)
        if tests.returncode != 0:
            raise RuntimeError(f"unit controls failed\n{tests.stdout[-2000:]}")
        check = run([sys.executable, str(SCRIPT), "--check"], 180)
        if check.returncode != 0:
            raise RuntimeError(check.stdout[-2000:] or "index is stale")
        with tempfile.TemporaryDirectory(
                prefix="shader_inventory_check_", dir="/tmp/opencode") as temp:
            report_path = Path(temp) / "inventory.json"
            report = run([sys.executable, str(SCRIPT), "--json",
                          str(report_path)], 180)
            if report.returncode != 0 or not report_path.is_file():
                raise RuntimeError("inventory JSON did not generate")
            data = json.loads(report_path.read_text(encoding="utf-8"))
            if data.get("schema") != "gx.shader_inventory/1":
                raise RuntimeError("wrong inventory schema")
            if data.get("files", 0) < 150:
                raise RuntimeError("too few shader files")
            if data.get("missing_versions"):
                raise RuntimeError("standalone shaders without #version")
            if data.get("unresolved_includes"):
                raise RuntimeError("unresolved shader includes")
            entries = {entry["file"]: entry for entry in data["entries"]}
            for name in ("light_cull.comp", "oracle_gpu.comp",
                         "gfx_particle_update.glsl"):
                if name not in entries or entries[name]["version"] != "430":
                    raise RuntimeError(f"compute asset not admitted: {name}")
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        print(f"SHADER_INVENTORY_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    print("SHADER_INVENTORY_CHECK: PASS (unit controls, index current, "
          "stage/version/include classification, compute assets)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
