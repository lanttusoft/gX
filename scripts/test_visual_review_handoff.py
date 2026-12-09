#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I195 — private run directories must still hand exact evidence to the
#   scoreboard and both visual reviewers.
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

import audit_common
import gfx_visual_review
import gui_scoreboard
import gui_visual_review


def write_image(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (2, 2), (10, 20, 30)).save(path)


class GuiHandoffTests(unittest.TestCase):
    def test_pointer_resolves_gui_run_and_review(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            run = base / "run-a"
            run.mkdir()
            write_image(run / "baseline.png")
            write_image(run / "scene.png")
            report = run / "gui_matrix.md"
            report.write_text(
                "| Template | Result | Mean RGB delta |\n"
                "|---|---|---:|\n"
                "| SCENE | PASS rendered | 1.0000 |\n",
                encoding="utf-8")
            audit_common.publish_run_pointer(
                base, run, report, "full", 1, 0)
            self.assertEqual(
                gui_visual_review.resolve_matrix_dir(base), str(run))
            cards = gui_visual_review.collect_cards(str(run))
            self.assertEqual([item["label"] for item in cards], ["SCENE"])
            self.assertEqual(
                gui_scoreboard.read_matrix_report(report, {"SCENE"}),
                {"SCENE": "PASS rendered"})
            self.assertEqual(
                gui_scoreboard.latest_matrix_run(base),
                (str(run), str(report)))

    def test_gui_matrix_uses_strict_export(self):
        source = (Path(__file__).resolve().parents[1]
                  / "scripts/gui_audit.py").read_text()
        self.assertIn("strict_export=True", source)

    def test_legacy_run_falls_back_to_raw_baseline(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)
            write_image(run / "raw" / "baseline.png")
            write_image(run / "scene.png")
            (run / "gui_matrix.md").write_text(
                "| SCENE | PASS rendered | 1.0 |\n", encoding="utf-8")
            cards = gui_visual_review.collect_cards(str(run))
            self.assertEqual(cards[0]["label"], "SCENE")


class GfxHandoffTests(unittest.TestCase):
    def test_report_rows_include_shared_controls(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            run = base / "run-a"
            run.mkdir()
            images = {}
            for name in ("bloom_off", "bloom_on"):
                path = run / (name + ".png")
                write_image(path)
                images[name] = str(path)
            report = run / "report.json"
            report.write_text(json.dumps({
                "verdict": "PASS",
                "rows": [{
                    "name": "bloom",
                    "off_capture": images["bloom_off"],
                    "on_capture": images["bloom_on"],
                }],
            }), encoding="utf-8")
            audit_common.publish_run_pointer(
                base, run, report, "full", 1, 0)
            self.assertEqual(
                gfx_visual_review.resolve_matrix_dir(base), str(run))
            cards = gfx_visual_review.collect_matrix(str(run))
            self.assertEqual([item["id"] for item in cards],
                             ["matrix:bloom"])
            self.assertEqual(
                [image["label"] for image in cards[0]["images"]],
                ["off", "on"])


if __name__ == "__main__":
    unittest.main()
