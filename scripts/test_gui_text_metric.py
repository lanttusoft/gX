#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: synthetic controls for the GUI text-metric gate; no engine launch.

import unittest

import gui_text_metric_check as metric
import layout_report
from test_layout_report import synthetic_v2_dump


class ScaleTests(unittest.TestCase):
    def test_default_scales_are_the_four_steps(self):
        self.assertEqual(metric.DEFAULT_SCALES, (1.0, 1.25, 1.5, 1.75))

    def test_parse_scales_dedupes_and_validates(self):
        self.assertEqual(metric.parse_scales("1, 1.25,1,1.5"),
                         [1.0, 1.25, 1.5])
        with self.assertRaises(ValueError):
            metric.parse_scales("0.5")
        with self.assertRaises(ValueError):
            metric.parse_scales("")


class FindingTests(unittest.TestCase):
    def test_clean_scene_has_no_findings(self):
        scene = layout_report.analyze_dump(synthetic_v2_dump(), "title")
        scene["text_elements"] = [item for item in scene["text_elements"]
                                  if item["element"] == "fits"]
        scene["text_mismatches"] = []
        scene["text_count"] = 1
        self.assertEqual(metric.scene_findings(scene), [])

    def test_missing_text_rect_is_reported(self):
        scene = {
            "scene": "title", "schema": 2, "text_count": 1,
            "text_elements": [{"element": "label", "text_rect": None,
                               "selection_rect": [0, 0, 10, 10]}],
            "text_mismatches": [],
        }
        issues = metric.scene_findings(scene)
        self.assertTrue(any("missing textRect" in item for item in issues))

    def test_escape_and_empty_rects_are_reported(self):
        scene = {
            "scene": "title", "schema": 2, "text_count": 2,
            "text_elements": [
                {"element": "empty", "text_rect": [0, 0, 0, 0],
                 "selection_rect": [0, 0, 10, 10]},
                {"element": "fits", "text_rect": [0, 0, 4, 4],
                 "selection_rect": [0, 0, 10, 10]},
            ],
            "text_mismatches": [{"element": "escapes",
                                 "text_rect": [0, 0, 12, 4],
                                 "selection_rect": [0, 0, 10, 10]}],
        }
        issues = metric.scene_findings(scene)
        self.assertTrue(any("empty textRect" in item for item in issues))
        self.assertTrue(any("escapes selectionRect" in item for item in issues))

    def test_old_schema_is_reported(self):
        scene = {"scene": "title", "schema": 1, "text_count": 1,
                 "text_elements": [], "text_mismatches": []}
        self.assertIn("dump schema is not 2", metric.scene_findings(scene))


if __name__ == "__main__":
    unittest.main()
