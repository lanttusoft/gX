#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I206 — display-free optician batch smoke test. Creates a normal pair
#   and an identical-pair control, records sealed 1/x/2 answers, and checks the
#   HTML/privacy boundary plus summary statistics.
"""Run a synthetic optician batch and print a compact pass line."""

import json
import tempfile
from pathlib import Path
import sys

from PIL import Image

import optician
import optician_batch


OUT = Path("/tmp/opencode/optician_batch_check")


def responses(database, batch):
    result = []
    for trial in batch["trials"]:
        row = database.execute(
            "SELECT t.order_ab, p.context FROM trials t "
            "JOIN pairs p ON p.id = t.pair_id WHERE t.id = ?",
            (trial["trial_id"],)).fetchone()
        order = row[0]
        control = json.loads(row[1]).get("control")
        if control == "identical":
            choice = "x"
        else:
            choice = "1" if order == 1 else "2"
        result.append({"trial_id": trial["trial_id"], "choice": choice})
    return {"responses": result}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="run_", dir=OUT) as temporary:
        root = Path(temporary)
        a = root / "a.png"
        b = root / "b.png"
        same = root / "same.png"
        Image.new("RGB", (8, 8), (220, 30, 30)).save(a)
        Image.new("RGB", (8, 8), (30, 30, 220)).save(b)
        Image.new("RGB", (8, 8), (30, 180, 30)).save(same)
        database = optician.connect(root / "optician.sqlite")
        spec = {
            "feature": "taa",
            "trials_per_pair": 4,
            "evaluator": "synthetic:unit",
            "mode": "synthetic",
            "seed": 7,
            "pairs": [
                {"a": str(a), "b": str(b), "a_variant": "on",
                 "b_variant": "off", "context": {"scene": "unit"}},
                {"a": str(same), "b": str(same), "control": "identical",
                 "context": {"scene": "unit"}},
            ],
        }
        batch = optician_batch.create_batch(database, spec, root / "batch")
        optician_batch.record_batch(
            database, batch, responses(database, batch))
        summary = optician_batch.summarize(database, batch)
        if summary["pairs"] != 2 or summary["trials"] != 8 \
                or summary["recorded"] != 8:
            raise RuntimeError(f"batch counts wrong: {summary}")
        if summary["noncontrol"]["a_wins"] != 4 \
                or summary["noncontrol"]["b_wins"] != 0 \
                or summary["noncontrol"]["a_preference"] != 1.0:
            raise RuntimeError(f"noncontrol report wrong: {summary['noncontrol']}")
        if summary["control_aggregate"]["no_difference"] != 4:
            raise RuntimeError(
                f"control report wrong: {summary['control_aggregate']}")
        page = (root / "batch" / "index.html").read_text()
        if "order_ab" in page or "a_variant" in page:
            raise RuntimeError("viewer leaked the sealed mapping")
        if "responses.json" not in page or "lens 1" not in page:
            raise RuntimeError("viewer is missing the response path")
        (root / "batch" / "summary.json").write_text(
            json.dumps(summary, indent=2) + "\n")
        print(
            "OPTICIAN_BATCH_CHECK: PASS "
            f"pairs={summary['pairs']} trials={summary['trials']} "
            f"controls={len(summary['controls'])} "
            f"a={summary['noncontrol']['a_wins']} "
            f"x={summary['control_aggregate']['no_difference']} "
            f"html={root / 'batch' / 'index.html'}")
        database.close()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError,
            optician.OpticianError, optician_batch.BatchError) as error:
        print(f"OPTICIAN_BATCH_CHECK: FAIL — {error}", file=sys.stderr)
        sys.exit(1)
