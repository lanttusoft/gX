#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the GX-I065 render-region ledger: projection,
#   source resolution, mirror+glass placement matrix, invariant rejection and
#   deterministic rendering. The fixture uses existing primitive models.
"""Unit tests for the diagnostic reflection/refraction region ledger."""

import copy
import json
from pathlib import Path
import unittest

import reflection_regions as regions


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "resources" / "tools" / "gfx_reflection_regions.json"


def build(document):
    return regions._build(document, FIXTURE, regions.WIDTH, regions.HEIGHT,
                          regions.TILE)


def roles(region):
    return [layer["role"] for layer in region["layers"]]


class ProjectionTests(unittest.TestCase):
    def test_target_projects_to_center(self):
        document = json.loads(FIXTURE.read_text(encoding="utf-8"))
        camera = regions._camera(document, 1024, 768)
        point = regions._project(camera["target"], camera, 1024, 768)
        self.assertIsNotNone(point)
        self.assertAlmostEqual(point[0], 512.0, places=4)
        self.assertAlmostEqual(point[1], 384.0, places=4)

    def test_point_behind_camera_is_rejected(self):
        document = json.loads(FIXTURE.read_text(encoding="utf-8"))
        camera = regions._camera(document, 1024, 768)
        behind = tuple(camera["position"][axis]
                       - camera["forward"][axis] * 10.0 for axis in range(3))
        self.assertIsNone(regions._project(behind, camera, 1024, 768))

    def test_up_projects_up(self):
        document = json.loads(FIXTURE.read_text(encoding="utf-8"))
        camera = regions._camera(document, 1024, 768)
        point = tuple(camera["target"][axis]
                      + camera["trueUp"][axis] for axis in range(3))
        projected = regions._project(point, camera, 1024, 768)
        self.assertLess(projected[1], 384.0)


class SourceTests(unittest.TestCase):
    def test_sources_follow_layers(self):
        self.assertEqual(regions._region_sources(
            [{"role": "mirror"}]), ["planar"])
        self.assertEqual(regions._region_sources(
            [{"role": "glass"}, {"role": "mirror"}]),
            ["planar", "refraction"])
        self.assertEqual(regions._region_sources(
            [{"role": "glass"}]), ["environment", "refraction"])
        self.assertEqual(regions._region_sources(
            [{"role": "glass"}, {"role": "opaque"}]),
            ["refraction", "scene"])


class FixtureTests(unittest.TestCase):
    def setUp(self):
        self.document = json.loads(FIXTURE.read_text(encoding="utf-8"))

    def test_partial_offset_has_three_regions(self):
        report = build(self.document)
        self.assertTrue(report["invariants"]["ok"],
                        report["invariants"]["errors"])
        self.assertEqual(len(report["regions"]), 3)
        keys = sorted(tuple(roles(region)) for region in report["regions"])
        self.assertEqual(keys, [
            ("glass",), ("glass", "mirror"), ("mirror",)])
        region_by_roles = {tuple(roles(region)): region
                           for region in report["regions"]}
        self.assertEqual(region_by_roles[("mirror",)]["sources"], ["planar"])
        self.assertEqual(region_by_roles[("glass", "mirror")]["sources"],
                         ["planar", "refraction"])
        self.assertEqual(region_by_roles[("glass",)]["sources"],
                         ["environment", "refraction"])
        self.assertGreater(region_by_roles[("mirror",)]["tileCount"], 0)
        self.assertGreater(region_by_roles[("glass", "mirror")]["tileCount"],
                           0)
        self.assertGreater(region_by_roles[("glass",)]["tileCount"], 0)
        summary = report["summary"]
        self.assertEqual(summary["coveredTiles"] + summary["backgroundTiles"]
                         + summary["uncoveredTiles"], summary["tiles"])

    def test_centered_ball_has_no_glass_only_region(self):
        document = copy.deepcopy(self.document)
        document["models"][1]["params"]["pos"][0] = 0.0
        report = build(document)
        keys = sorted(tuple(roles(region)) for region in report["regions"])
        self.assertEqual(keys, [("glass", "mirror"), ("mirror",)])
        self.assertNotIn("glass", [key[0] for key in keys if len(key) == 1])

    def test_offset_ball_has_no_glass_over_mirror_region(self):
        document = copy.deepcopy(self.document)
        document["models"][1]["params"]["pos"][0] = 6.0
        report = build(document)
        keys = sorted(tuple(roles(region)) for region in report["regions"])
        self.assertEqual(keys, [("glass",), ("mirror",)])
        self.assertNotIn(("glass", "mirror"), keys)

    def test_ledger_is_deterministic(self):
        first = build(self.document)
        second = build(self.document)
        self.assertEqual(regions.render_json(first), regions.render_json(second))
        self.assertEqual(regions.render_markdown(first),
                         regions.render_markdown(second))


class InvariantTests(unittest.TestCase):
    def test_planar_source_without_mirror_is_rejected(self):
        report = build(json.loads(FIXTURE.read_text(encoding="utf-8")))
        report["regions"][0]["sources"] = ["planar"]
        report["regions"][0]["layers"][0]["role"] = "glass"
        regions._check(report)
        self.assertFalse(report["invariants"]["ok"])
        self.assertTrue(any("planar source without mirror" in error
                            for error in report["invariants"]["errors"]))

    def test_coverage_break_is_rejected(self):
        report = build(json.loads(FIXTURE.read_text(encoding="utf-8")))
        report["summary"]["uncoveredTiles"] += 1
        regions._check(report)
        self.assertTrue(any("coverage does not partition" in error
                            for error in report["invariants"]["errors"]))


if __name__ == "__main__":
    unittest.main()
