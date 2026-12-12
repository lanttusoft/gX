#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I206 — display-free synthetic optician smoke test. It exercises the
#   sealed pair/trial path, 1/x/2 verdicts, report, correlation and JSONL
#   export without a renderer or a human evaluator.
"""Run a synthetic optician pair and print a compact pass line."""

import json
import tempfile
from pathlib import Path
import sys

from PIL import Image

import optician


OUT = Path("/tmp/opencode/optician_check")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="run_", dir=OUT) as temporary:
        root = Path(temporary)
        a = root / "lens_a.png"
        b = root / "lens_b.png"
        Image.new("RGB", (4, 4), (255, 0, 0)).save(a)
        Image.new("RGB", (4, 4), (0, 0, 255)).save(b)
        database = optician.connect(root / "optician.sqlite")
        pair = optician.create_pair(
            database, a, b, "taa", "on", "off",
            {"scene": "synthetic", "fps": 30}, "synthetic", "synthetic",
            {"taa": 1}, {"taa": 0})
        trials = optician.create_trials(
            database, pair, 4, "synthetic:unit", "synthetic", 1337)
        for index, row in enumerate(trials):
            stored = database.execute(
                "SELECT order_ab FROM trials WHERE id = ?",
                (row["trial_id"],)).fetchone()
            order = int(stored["order_ab"])
            if index < 2:
                choice = "1" if order == 1 else "2"
            elif index == 2:
                choice = "x"
            else:
                choice = "2" if order == 1 else "1"
            optician.record_trial(database, row["trial_id"], choice)
        report = optician.report_pair(database, pair)
        correlated = optician.correlate(database, "taa")
        export = root / "trials.jsonl"
        exported = optician.export_jsonl(database, export)
        prompt = optician.agent_prompt(
            database, pair, trials[0]["trial_id"], root / "prompt")
        if report["a_wins"] != 2 or report["b_wins"] != 1 \
                or report["no_difference"] != 1:
            raise RuntimeError(f"report counts wrong: {report}")
        if not correlated or correlated[0]["a_variant"] != "on":
            raise RuntimeError(f"correlation wrong: {correlated}")
        if exported != 4 or not prompt.is_file():
            raise RuntimeError("export/prompt missing")
        if "order_ab" in prompt.read_text():
            raise RuntimeError("agent prompt leaked the sealed mapping")
        print(
            "OPTICIAN_CHECK: PASS "
            f"pair={pair} a={report['a_wins']} b={report['b_wins']} "
            f"x={report['no_difference']} correlated={len(correlated)} "
            f"exported={exported}")
        database.close()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError, optician.OpticianError) as error:
        print(f"OPTICIAN_CHECK: FAIL — {error}", file=sys.stderr)
        sys.exit(1)
