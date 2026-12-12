#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I206 — display-free controls for the optician trial store, blind
#   mapping, 1/x/2 verdicts, position bias, swapped-order consistency,
#   feature correlation and JSONL export.
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

import optician


class OpticianContract(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(
            prefix="optician_", dir="/tmp/opencode")
        self.root = Path(self.temporary.name)
        self.db_path = self.root / "optician.sqlite"
        self.db = optician.connect(self.db_path)
        self.a = self.root / "a.png"
        self.b = self.root / "b.png"
        Image.new("RGB", (4, 4), (255, 0, 0)).save(self.a)
        Image.new("RGB", (4, 4), (0, 0, 255)).save(self.b)

    def tearDown(self):
        self.db.close()
        self.temporary.cleanup()

    def _pair(self, feature="lens", a_variant="a", b_variant="b"):
        return optician.create_pair(
            self.db, self.a, self.b, feature, a_variant, b_variant,
            {"scene": "unit"}, "unit", "unit", {"lens": "a"}, {"lens": "b"})

    def _rows(self, pair_id):
        return self.db.execute(
            "SELECT * FROM trials WHERE pair_id = ? ORDER BY trial_index",
            (pair_id,)).fetchall()

    def test_blind_balanced_trials_and_views(self):
        pair_id = self._pair()
        rows = optician.create_trials(
            self.db, pair_id, 4, "human:test", "human", 1337)
        self.assertEqual(len(rows), 4)
        self.assertNotIn("order_ab", rows[0])
        orders = [row["order_ab"] for row in self._rows(pair_id)]
        self.assertEqual(orders.count(1), 2)
        self.assertEqual(orders.count(0), 2)
        for row in rows:
            self.assertTrue(Path(row["lens1"]).is_file())
            self.assertTrue(Path(row["lens2"]).is_file())
            self.assertFalse(Path(row["lens1"]).is_symlink())
            self.assertFalse(Path(row["lens2"]).is_symlink())
            self.assertNotEqual(row["lens1"], row["lens2"])

    def test_verdicts_and_report(self):
        pair_id = self._pair()
        optician.create_trials(self.db, pair_id, 4, "human:test", "human", 7)
        rows = self._rows(pair_id)
        for index, row in enumerate(rows):
            order = int(row["order_ab"])
            if index == 0:
                choice = "1" if order == 1 else "2"  # A
            elif index == 1:
                choice = "1" if order == 1 else "2"  # A
            elif index == 2:
                choice = "x"
            else:
                choice = "2" if order == 1 else "1"  # B
            optician.record_trial(self.db, row["id"], choice)
        report = optician.report_pair(self.db, pair_id)
        self.assertEqual(report["a_wins"], 2)
        self.assertEqual(report["b_wins"], 1)
        self.assertEqual(report["no_difference"], 1)
        self.assertAlmostEqual(report["a_preference"], 2 / 3)
        self.assertAlmostEqual(report["no_difference_rate"], 0.25)
        with self.assertRaises(optician.OpticianError):
            optician.record_trial(self.db, rows[0]["id"], "1")
        with self.assertRaises(optician.OpticianError):
            optician.record_trial(self.db, rows[1]["id"], "0")

    def test_position_bias_and_swapped_order(self):
        pair_id = self._pair()
        optician.create_trials(self.db, pair_id, 4, "human:test", "human", 11)
        for row in self._rows(pair_id):
            optician.record_trial(self.db, row["id"], "1")
        report = optician.report_pair(self.db, pair_id)
        self.assertEqual(report["position1"], 4)
        self.assertEqual(report["position2"], 0)
        self.assertEqual(report["position1_rate"], 1.0)
        self.assertTrue(any(not item["consistent"]
                            for item in report["swapped_order"]))

    def test_correlation_and_export(self):
        pair_id = self._pair(feature="taa", a_variant="on", b_variant="off")
        optician.create_trials(self.db, pair_id, 4, "human:test", "human", 3)
        for index, row in enumerate(self._rows(pair_id)):
            order = int(row["order_ab"])
            if index < 3:
                choice = "1" if order == 1 else "2"  # A/on
            else:
                choice = "x"
            optician.record_trial(self.db, row["id"], choice)
        rows = optician.correlate(self.db, "taa")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["a_variant"], "on")
        self.assertEqual(rows[0]["b_variant"], "off")
        self.assertEqual(rows[0]["a_wins"], 3)
        self.assertEqual(rows[0]["no_difference"], 1)
        export = self.root / "trials.jsonl"
        count = optician.export_jsonl(self.db, export)
        self.assertEqual(count, 4)
        lines = export.read_text().splitlines()
        self.assertEqual(len(lines), 4)
        self.assertIn("order_ab", json.loads(lines[0]))

    def test_capture_change_and_copy_immutability(self):
        pair_id = self._pair()
        rows = optician.create_trials(
            self.db, pair_id, 2, "human:test", "human", 5)
        sealed = Path(rows[0]["lens1"]).read_bytes()
        Image.new("RGB", (4, 4), (255, 255, 0)).save(self.a)
        with self.assertRaises(optician.OpticianError):
            optician.create_trials(
                self.db, pair_id, 2, "human:test", "human", 6)
        self.assertEqual(Path(rows[0]["lens1"]).read_bytes(), sealed)

    def test_source_change_during_copy_is_rejected(self):
        pair_id = self._pair()
        original = self.a.read_bytes()
        real_copy = optician.shutil.copy2

        def racy(source, target):
            Path(source).write_bytes(b"changed during copy")
            real_copy(source, target)

        with mock.patch.object(optician.shutil, "copy2", side_effect=racy):
            with self.assertRaises(optician.OpticianError):
                optician.create_trials(
                    self.db, pair_id, 1, "human:test", "human", 5)
        self.a.write_bytes(original)

    def test_null_choice_is_rejected(self):
        pair_id = self._pair()
        rows = optician.create_trials(
            self.db, pair_id, 1, "human:test", "human", 5)
        with self.assertRaises(optician.OpticianError):
            optician.record_trial(self.db, rows[0]["trial_id"], None)

    def test_agent_prompt_hides_mapping(self):
        pair_id = self._pair()
        rows = optician.create_trials(
            self.db, pair_id, 2, "agent:astra", "agent", 5)
        prompt = optician.agent_prompt(
            self.db, pair_id, rows[0]["trial_id"], self.root / "prompt")
        text = prompt.read_text()
        self.assertIn("lens 1", text)
        self.assertIn("lens 2", text)
        self.assertIn('"choice"', text)
        self.assertNotIn("order_ab", text)
        payload = json.loads((self.root / "prompt" / "prompt.json").read_text())
        self.assertEqual(payload["choices"], ["1", "x", "2"])
        self.assertNotIn("order_ab", payload)


if __name__ == "__main__":
    unittest.main()
