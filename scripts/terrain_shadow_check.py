#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I174 — terrain must consume the validated sun/CSM tuple, not the
#   requested flags. A warm producer or missing array storage changes the
#   tuple and must disable or single-map the terrain receiver.
"""Check terrain shadow tuple admission."""

import argparse
import re
from pathlib import Path
import sys
import tempfile

import audit_common as audit
import shadow_admission_check as shadow


OUT = audit.SCRATCH / "terrain_shadow_check"
TRACE_RE = re.compile(
    r"TERRAIN_SHADOW: frame=(\d+) valid=(\d+) cascades=(\d+) "
    r"requested=(\d+) map=(\d+) array=(\d+)")
FRAME = 40
SKIP_FROM = 20


def capture(run, tag, environment=None):
    values = {
        "GX_T_TERRAINDEPTH": "0.6",
        "GX_T_TERRAIN_SHADOW_TRACE": "1",
    }
    values.update(environment or {})
    _, log = shadow.capture(run, tag, shadow.fixture(False, True, 4),
        values)
    rows = TRACE_RE.findall(log)
    if not rows:
        raise RuntimeError(f"{tag}: no TERRAIN_SHADOW trace")
    row = rows[-1]
    return {
        "frame": int(row[0]),
        "valid": int(row[1]),
        "cascades": int(row[2]),
        "requested": int(row[3]),
        "map": int(row[4]),
        "array": int(row[5]),
    }


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=audit.BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.out.resolve()
    OUT.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=OUT))

    try:
        csm = capture(run, "csm")
        if csm["valid"] != 1 or csm["cascades"] != 4 \
                or csm["requested"] != 4 or csm["map"] == 0 \
                or csm["array"] == 0:
            raise RuntimeError(f"csm tuple mismatch: {csm}")

        skipped = capture(run, "skipped",
            {"GX_T_SHADOW_SKIP_SUN": str(SKIP_FROM)})
        if skipped["valid"] != 0 or skipped["cascades"] != 0:
            raise RuntimeError(f"warm skip was sampled: {skipped}")
        if skipped["requested"] != 4:
            raise RuntimeError(f"warm-skip requested state changed: {skipped}")

        single = capture(run, "single", {"GX_T_CSM_STORAGE": "0"})
        if single["valid"] != 1 or single["cascades"] != 1 \
                or single["array"] != 0 or single["map"] == 0:
            raise RuntimeError(f"single-map fallback mismatch: {single}")
        if single["requested"] != 4:
            raise RuntimeError(f"single-map requested state changed: {single}")

        print("TERRAIN_SHADOW_CHECK: PASS "
              f"csm={csm['cascades']} map={csm['map']} array={csm['array']} "
              f"skip=off single={single['cascades']}")
        return 0
    except (OSError, RuntimeError) as error:
        print(f"TERRAIN_SHADOW_CHECK: FAIL — {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
