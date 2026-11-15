#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: live glass normal-fixture A/B. The refractive sphere compares the injected
#   generated normal maps against a no-map control; distinct smudge/imperfection
#   maps and an exact repeat keep the result from being a generic refraction
#   change.
"""Check generated glass normals through the live refractive renderer."""

import argparse
import copy
import json
from pathlib import Path
import sys
import tempfile

import numpy as np

import audit_common as audit
from glass_refraction_check import fixture as glass_fixture
from water_refraction_check import capture


OUT = Path("/tmp/opencode/glass_normal_check")
SMUDGE = "resources/texture/test/glass_smudge_normal.png"
IMPERFECTION = "resources/texture/test/glass_imperfection_normal.png"


def fixture(normal_path):
    document, index = glass_fixture()
    document = copy.deepcopy(document)
    document["state"].update({
        "ENABLE_SHADOWS": False,
        "ENABLE_POINT_SHADOWS": False,
        "ENABLE_REFLECTIONS": False,
        "ENABLE_SSR": False,
        "ENABLE_SSAO": False,
        "ENABLE_BLOOM": False,
        "ENABLE_FXAA": False,
        "ENABLE_TAA": False,
        "ENABLE_AGX_TONEMAP": False,
    })
    if normal_path:
        document["textures"] = [{"path": normal_path}]
        injected = 0
    else:
        document["textures"] = []
        injected = -1
    document["models"][index]["params"].update({
        "injectedNormalMapID": injected,
        "normalMapFactor": 1.0,
        "normalMapScale": [6.0, 6.0],
    })
    return document


def capture_case(run, tag, normal_path, binary):
    document = fixture(normal_path)
    source = run / f"{tag}.json"
    source.write_text(json.dumps(document))
    image, log = capture(run, tag, document, binary, {
        "GX_GFX_PRESET_LOAD": str(source),
        "GX_AI_INPUT": "0.2 key 295 1",
    })
    (run / f"{tag}.log").write_text(log)
    return image


def compare(first, second):
    if first.shape != second.shape:
        raise RuntimeError(f"glass capture size mismatch: {first.shape} vs {second.shape}")
    delta = np.abs(first - second)
    return {
        "max": float(delta.max()),
        "mean": float(delta.mean()),
        "changed_2": int((delta.max(axis=2) > 2.0).sum()),
    }


def require_change(label, metrics, changed):
    if metrics["max"] < 1.0 or metrics["changed_2"] < changed:
        raise RuntimeError(f"{label}: glass normal effect too small: {metrics}")


def require_exact(label, metrics):
    if metrics["max"] != 0.0 or metrics["changed_2"] != 0:
        raise RuntimeError(f"{label}: repeat is not exact: {metrics}")


def checks(out, binary):
    out.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    no_map = capture_case(run, "no_map", None, binary)
    smudge = capture_case(run, "smudge", SMUDGE, binary)
    imperfection = capture_case(run, "imperfection", IMPERFECTION, binary)
    repeat = capture_case(run, "smudge_repeat", SMUDGE, binary)
    metrics = {
        "smudge_vs_none": compare(smudge, no_map),
        "imperfection_vs_none": compare(imperfection, no_map),
        "smudge_vs_imperfection": compare(smudge, imperfection),
        "repeat": compare(smudge, repeat),
    }
    failures = []
    try:
        require_change("smudge_vs_none", metrics["smudge_vs_none"], 1000)
        require_change("imperfection_vs_none", metrics["imperfection_vs_none"], 1000)
        require_change("smudge_vs_imperfection", metrics["smudge_vs_imperfection"], 500)
        require_exact("repeat", metrics["repeat"])
    except RuntimeError as error:
        failures.append(str(error))
    (run / "report.json").write_text(json.dumps(metrics, indent=2) + "\n")
    if failures:
        raise RuntimeError("; ".join(failures) + f"; evidence retained at {run}")
    print("GLASS_NORMAL_CHECK: PASS "
          f"smudge={metrics['smudge_vs_none']['changed_2']} px "
          f"imperfection={metrics['imperfection_vs_none']['changed_2']} px "
          f"map-delta={metrics['smudge_vs_imperfection']['changed_2']} px "
          "repeat exact")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=audit.BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"GLASS_NORMAL_CHECK: missing binary {args.binary}", file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            checks(args.out.resolve(), args.binary.resolve())
    except (OSError, RuntimeError) as error:
        print(f"GLASS_NORMAL_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
