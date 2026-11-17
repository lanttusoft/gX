#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the live editor Scene Audit gate: trace parsing,
#   finding-count rejection and synthetic-scene fixture shape.
"""Unit tests for the live GFX editor Scene Audit gate."""

import json
from pathlib import Path
import tempfile
import unittest

import gfx_scene_live_audit_check as check


SUMMARY = (
    "GFX_SCENE_AUDIT_LIVE: status=issues models=2 lights=0 cameras=0 "
    "decals=0 emitters=0 findings=1 high=0 medium=1 low=0 overlaps=1 "
    "contained=0 duplicates=0 coplanar=0 transparent=0 shadow=2 post=0 "
    "planar=0 ssr=0 environment=0 unbounded=0 truncated=0")
FINDING = (
    "GFX_SCENE_AUDIT_LIVE_FINDING: severity=medium kind=model-overlap "
    "objects=model[0]:cube.glb, model[1]:cube.glb "
    "detail=volume 4.0000 depth 1.000/2.000/2.000 containment=0 coplanar=0")


class ParseTests(unittest.TestCase):
    def test_summary_and_finding_are_parsed(self):
        summary, findings = check.parse("\n".join((SUMMARY, FINDING)))
        self.assertEqual(summary["status"], "issues")
        self.assertEqual(summary["models"], 2)
        self.assertEqual(summary["findings"], 1)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]["kind"], "model-overlap")
        self.assertEqual(findings[0]["severity"], "medium")
        self.assertIn("model[0]:cube.glb", findings[0]["objects"])

    def test_missing_summary_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "summary missing"):
            check.parse(FINDING)

    def test_finding_count_mismatch_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "finding count"):
            check.parse(SUMMARY)

    def test_clean_scene_accepts_zero_findings(self):
        clean = SUMMARY.replace("status=issues", "status=clean") \
            .replace("findings=1", "findings=0") \
            .replace("medium=1", "medium=0") \
            .replace("overlaps=1", "overlaps=0")
        summary, findings = check.parse(clean)
        self.assertEqual(summary["status"], "clean")
        self.assertEqual(findings, [])


class FixtureTests(unittest.TestCase):
    def test_model_defaults_and_overrides(self):
        entry = check.model((1.0, 2.0, 3.0), enableBlending=True,
                            blendOpacity=0.4)
        self.assertEqual(entry["path"], check.CUBE)
        self.assertEqual(entry["params"]["pos"], [1.0, 2.0, 3.0])
        self.assertTrue(entry["params"]["enableBlending"])
        self.assertAlmostEqual(entry["params"]["blendOpacity"], 0.4)

    def test_scene_writer_is_valid_json(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "scene.json"
            check.write_scene(path, [check.model((0.0, 0.0, 0.0))])
            document = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(document["state"]["shaderQuality"], 1)
        self.assertEqual(len(document["models"]), 1)
        self.assertEqual(document["lights"], [])


if __name__ == "__main__":
    unittest.main()
