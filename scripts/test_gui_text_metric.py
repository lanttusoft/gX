#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: synthetic controls for the native GUI text-metric gate; no engine launch.
import unittest

import gui_text_metric_check as metric
import layout_report
from test_layout_report import synthetic_v2_dump


def text_scene(measure_w, measure_h=10.0):
    return {
        "scene": "themlab",
        "schema": 2,
        "text_count": 1,
        "text_elements": [{
            "canvas": "Main",
            "element": "fits",
            "index": 0,
            "text_rect": [0.0, 0.0, measure_w, measure_h],
            "selection_rect": [0.0, 0.0, measure_w, measure_h],
            "text_metrics": {
                "measureW": measure_w,
                "measureH": measure_h,
            },
        }],
        "text_mismatches": [],
    }


def sample(size, scene, requested=None, actual=None):
    requested = requested or tuple(int(v) for v in size.split("x"))
    actual = actual or requested
    return {
        "scene": "themlab",
        "size": size,
        "requested": requested,
        "actual": actual,
        "signature": metric.metric_signature(scene),
    }


class SizeTests(unittest.TestCase):
    def test_default_sizes_are_native_resolutions(self):
        self.assertEqual(metric.DEFAULT_SIZES,
                         ("640x480", "768x576", "896x672", "1024x768"))
        self.assertEqual(metric.parse_sizes(",".join(metric.DEFAULT_SIZES)),
                         [(640, 480), (768, 576), (896, 672), (1024, 768)])

    def test_parse_sizes_dedupes_and_validates(self):
        self.assertEqual(metric.parse_sizes("800x600, 1024x768,800x600"),
                         [(800, 600), (1024, 768)])
        for value in ("", "800", "800x0", "0x600", "abc"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                metric.parse_sizes(value)


class FindingTests(unittest.TestCase):
    def test_clean_scene_has_no_findings(self):
        scene = layout_report.analyze_dump(synthetic_v2_dump(), "title")
        scene["text_elements"] = [item for item in scene["text_elements"]
                                  if item["element"] == "fits"]
        scene["text_mismatches"] = []
        scene["text_count"] = 1
        self.assertEqual(metric.scene_findings(scene), [])
        self.assertIsNotNone(metric.metric_signature(scene))

    def test_missing_text_rect_is_reported(self):
        scene = {
            "scene": "title", "schema": 2, "text_count": 1,
            "text_elements": [{"element": "label", "text_rect": None,
                               "selection_rect": [0, 0, 10, 10],
                               "text_metrics": {"measureW": 4, "measureH": 2}}],
            "text_mismatches": [],
        }
        issues = metric.scene_findings(scene)
        self.assertTrue(any("missing textRect" in item for item in issues))

    def test_missing_or_invalid_text_metrics_are_reported(self):
        scene = text_scene(4.0)
        self.assertEqual(metric.scene_findings(scene), [])
        scene["text_elements"][0]["text_metrics"] = None
        issues = metric.scene_findings(scene)
        self.assertTrue(any("missing textMetrics" in item for item in issues))
        self.assertIsNone(metric.metric_signature(scene))
        scene["text_elements"][0]["text_metrics"] = {
            "measureW": 0.0, "measureH": 2.0}
        issues = metric.scene_findings(scene)
        self.assertTrue(any("invalid textMetrics" in item for item in issues))

    def test_escape_and_empty_rects_are_reported(self):
        scene = {
            "scene": "title", "schema": 2, "text_count": 2,
            "text_elements": [
                {"element": "empty", "text_rect": [0, 0, 0, 0],
                 "selection_rect": [0, 0, 10, 10],
                 "text_metrics": {"measureW": 1, "measureH": 1}},
                {"element": "fits", "text_rect": [0, 0, 4, 4],
                 "selection_rect": [0, 0, 10, 10],
                 "text_metrics": {"measureW": 4, "measureH": 4}},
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


class CoverageTests(unittest.TestCase):
    def test_changing_native_metrics_pass(self):
        samples = [
            sample("640x480", text_scene(100.0, 8.0)),
            sample("768x576", text_scene(120.0, 9.6)),
            sample("896x672", text_scene(140.0, 11.2)),
            sample("1024x768", text_scene(160.0, 12.8)),
        ]
        self.assertEqual(metric.coverage_findings(samples), [])

    def test_constant_native_metrics_fail(self):
        samples = [
            sample("1024x768", text_scene(160.0, 12.8)),
            sample("1280x960", text_scene(160.0, 12.8)),
        ]
        issues = metric.coverage_findings(samples)
        self.assertTrue(any("stayed constant" in item for item in issues))

    def test_clamped_resolution_or_single_size_fails(self):
        clamped = [
            sample("1024x768", text_scene(100.0, 8.0)),
            sample("1280x960", text_scene(120.0, 9.6),
                   requested=(1280, 960), actual=(1024, 768)),
        ]
        issues = metric.coverage_findings(clamped)
        self.assertTrue(any("clamped" in item for item in issues))
        single = metric.coverage_findings([
            sample("1024x768", text_scene(100.0, 8.0))])
        self.assertTrue(any("at least two" in item for item in single))

    def test_missing_metrics_fail_coverage(self):
        samples = [{
            "scene": "themlab", "size": "1024x768",
            "requested": (1024, 768), "actual": (1024, 768),
            "signature": None,
        }]
        issues = metric.coverage_findings(samples)
        self.assertTrue(any("missing positive" in item for item in issues))


if __name__ == "__main__":
    unittest.main()
