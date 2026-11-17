#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the external-preset gate: fixture generation,
#   v2 header/body/comments shape, trace parsing and picker delivery.
"""Unit tests for the external GFX preset gate."""

import json
from pathlib import Path
import tempfile
import unittest

import gfx_preset_external_check as check


SUMMARY = (
    "GFX_SCENE_AUDIT_LIVE: status=clean models=1 lights=1 cameras=0 "
    "decals=0 emitters=0 findings=0 high=0 medium=0 low=0 overlaps=0 "
    "contained=0 duplicates=0 coplanar=0 transparent=0 shadow=1 post=0 "
    "planar=0 ssr=1 environment=0 unbounded=0 truncated=0")
SCHEMA = "GFX_PRESET: schema=v2 assetRoot=/tmp/repo comments=2"
DELIVER = "EDITOR_PICKER: deliver id=gfx.preset path=resources/tools/aero.json"


class FixtureTests(unittest.TestCase):
    def test_v2_fixture_has_header_body_and_comments(self):
        with tempfile.TemporaryDirectory() as temp:
            repo = Path(temp) / "repo"
            _, v2, bad_root = check.write_presets(repo)
            document = json.loads(v2.read_text(encoding="utf-8"))
            self.assertEqual(document["version"], 2)
            self.assertEqual(document["header"]["tool"], "gfx-editor")
            self.assertEqual(len(document["comments"]), 2)
            self.assertEqual(document["body"]["models"][0]["path"],
                             "resources/model/cube.glb")
            self.assertTrue((repo / "resources" / "model" / "cube.glb").is_file())
            bad = json.loads(bad_root.read_text(encoding="utf-8"))
            self.assertEqual(bad["header"]["assetRoot"], "/proc")

    def test_v1_fixture_stays_flat(self):
        with tempfile.TemporaryDirectory() as temp:
            v1, _, _ = check.write_presets(Path(temp) / "repo")
            document = json.loads(v1.read_text(encoding="utf-8"))
            self.assertNotIn("body", document)
            self.assertIn("models", document)
            self.assertNotIn("comments", document)


class ParseTests(unittest.TestCase):
    def test_summary_and_schema_are_parsed(self):
        summary = check.parse_summary("\n".join((SUMMARY, SCHEMA)), "test")
        self.assertEqual(summary, {"status": "clean", "models": 1,
                                   "lights": 1, "unbounded": 0})
        self.assertEqual(check.SCHEMA_RE.findall(SCHEMA),
                         [("v2", "/tmp/repo", "2")])

    def test_missing_summary_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "summary missing"):
            check.parse_summary("nothing", "test")

    def test_delivery_regex_accepts_multiple_lines(self):
        matches = check.DELIVER_RE.findall("noise\n" + DELIVER + "\nmore")
        self.assertEqual(matches, [("gfx.preset",
                                    "resources/tools/aero.json")])


if __name__ == "__main__":
    unittest.main()
