#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I206 — display-free controls for the optician batch: sealed creation,
#   offline HTML without A/B/order leakage, balanced trials, identical-pair
#   control, response recording, summary statistics and negative cases.
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

import optician
import optician_batch


ROOT = Path(__file__).resolve().parents[1]
GATES = ROOT / "gates.toml"
MAKEFILE = ROOT / "Makefile"
DOC = ROOT / "docs/preference_harness.md"


class OpticianBatchContract(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(
            prefix="optician_batch_", dir="/tmp/opencode")
        self.root = Path(self.temporary.name)
        self.db_path = self.root / "optician.sqlite"
        self.db = optician.connect(self.db_path)
        self.a = self.root / "a.png"
        self.b = self.root / "b.png"
        self.same = self.root / "same.png"
        Image.new("RGB", (8, 8), (220, 30, 30)).save(self.a)
        Image.new("RGB", (8, 8), (30, 30, 220)).save(self.b)
        Image.new("RGB", (8, 8), (30, 180, 30)).save(self.same)

    def tearDown(self):
        self.db.close()
        self.temporary.cleanup()

    def spec(self, control=True):
        pairs = [{
            "a": str(self.a), "b": str(self.b),
            "a_variant": "on", "b_variant": "off",
            "context": {"scene": "unit", "fps": 30},
        }]
        if control:
            pairs.append({
                "a": str(self.same), "b": str(self.same),
                "a_variant": "same", "b_variant": "same",
                "control": "identical",
                "context": {"scene": "unit", "fps": 30},
            })
        return {
            "feature": "taa",
            "trials_per_pair": 4,
            "evaluator": "synthetic:unit",
            "mode": "synthetic",
            "seed": 7,
            "pairs": pairs,
        }

    def test_create_is_sealed_and_balanced(self):
        out = self.root / "batch"
        batch = optician_batch.create_batch(self.db, self.spec(), out)
        self.assertEqual(len(batch["pairs"]), 2)
        self.assertEqual(len(batch["trials"]), 8)
        controls = []
        for pair in batch["pairs"]:
            row = self.db.execute(
                "SELECT context FROM pairs WHERE id = ?",
                (pair["pair_id"],)).fetchone()
            controls.append(json.loads(row["context"]).get("control"))
        self.assertEqual(controls, [None, "identical"])
        text = (out / "batch.json").read_text()
        for token in ("order_ab", "a_variant", "b_variant", "seed",
                      "pair_index", "control", str(self.a), str(self.b)):
            self.assertNotIn(token, text)
        page = (out / "index.html").read_text()
        for token in ("order_ab", "a_variant", "b_variant",
                      str(self.a), str(self.b)):
            self.assertNotIn(token, page)
        for trial in batch["trials"]:
            self.assertIn(trial["trial_id"], page)
            self.assertTrue(Path(trial["lens1"]).is_file())
            self.assertTrue(Path(trial["lens2"]).is_file())
            self.assertFalse(Path(trial["lens1"]).is_symlink())
            self.assertFalse(Path(trial["lens2"]).is_symlink())
            self.assertTrue(
                (out / "prompts" / trial["trial_id"] / "prompt.md").is_file())
        for pair in batch["pairs"]:
            orders = [row["order_ab"] for row in self.db.execute(
                "SELECT order_ab FROM trials WHERE pair_id = ?",
                (pair["pair_id"],)).fetchall()]
            self.assertEqual(orders.count(1), 2)
            self.assertEqual(orders.count(0), 2)
        self.assertTrue((out / "responses.example.json").is_file())
        self.assertTrue((out / "agent_index.json").is_file())
        self.assertTrue((out / "README.md").is_file())

    def responses(self, batch):
        result = []
        for trial in batch["trials"]:
            row = self.db.execute(
                "SELECT t.order_ab, p.context FROM trials t "
                "JOIN pairs p ON p.id = t.pair_id WHERE t.id = ?",
                (trial["trial_id"],)).fetchone()
            order = row[0]
            control = json.loads(row[1]).get("control")
            if control == "identical":
                choice = "x"
            else:
                choice = "1" if order == 1 else "2"
            result.append({
                "trial_id": trial["trial_id"],
                "choice": choice,
                "confidence": 0.9,
                "reason": "synthetic",
            })
        return {"responses": result}

    def test_record_and_summary(self):
        out = self.root / "batch"
        batch = optician_batch.create_batch(self.db, self.spec(), out)
        count = optician_batch.record_batch(
            self.db, batch, self.responses(batch))
        self.assertEqual(count, 8)
        summary = optician_batch.summarize(self.db, batch)
        self.assertEqual(summary["recorded"], 8)
        self.assertEqual(summary["unrecorded"], 0)
        self.assertEqual(summary["noncontrol"]["a_wins"], 4)
        self.assertEqual(summary["noncontrol"]["b_wins"], 0)
        self.assertEqual(summary["noncontrol"]["a_preference"], 1.0)
        self.assertEqual(summary["noncontrol"]["position1"], 2)
        self.assertEqual(summary["noncontrol"]["position2"], 2)
        self.assertEqual(summary["control_aggregate"]["no_difference"], 4)
        self.assertEqual(summary["controls"][0]["a_wins"], 0)
        self.assertEqual(len(summary["swapped_order"]), 2)
        self.assertTrue(all(item["consistent"]
                            for item in summary["swapped_order"]))
        written = out / "summary.json"
        written.write_text(json.dumps(summary, indent=2) + "\n")
        self.assertEqual(json.loads(written.read_text())["batch_id"],
                         batch["batch_id"])

    def test_record_preflight_and_manifest_membership(self):
        out = self.root / "batch"
        batch = optician_batch.create_batch(self.db, self.spec(), out)
        trials = [trial["trial_id"] for trial in batch["trials"]]
        responses = [
            {"trial_id": trials[0], "choice": "1"},
            {"trial_id": trials[1], "choice": "1", "confidence": 2.0},
        ]
        with self.assertRaises(optician_batch.BatchError):
            optician_batch.record_batch(self.db, batch, responses)
        for trial_id in trials[:2]:
            choice = self.db.execute(
                "SELECT choice FROM trials WHERE id = ?", (trial_id,)
            ).fetchone()[0]
            self.assertIsNone(choice)
        with self.assertRaises(optician_batch.BatchError):
            optician_batch.record_batch(
                self.db, batch, [{"trial_id": trials[0], "choice": None}])

        duplicate = json.loads((out / "batch.json").read_text())
        duplicate["pairs"].append(duplicate["pairs"][0])
        with self.assertRaises(optician_batch.BatchError):
            optician_batch.record_batch(self.db, duplicate, [])
        foreign = json.loads((out / "batch.json").read_text())
        foreign["trials"][0]["trial_id"] = "trial_missing"
        with self.assertRaises(optician_batch.BatchError):
            optician_batch.record_batch(
                self.db, foreign,
                [{"trial_id": "trial_missing", "choice": "1"}])

    def test_inventory_is_authoritative(self):
        out = self.root / "batch"
        batch = optician_batch.create_batch(self.db, self.spec(), out)
        pair_id = batch["pairs"][0]["pair_id"]
        extra = optician.create_trials(
            self.db, pair_id, 2, "synthetic:unit", "synthetic", 99)
        summary = optician_batch.summarize(self.db, batch)
        self.assertEqual(summary["unrecorded"], 8)
        self.assertNotIn(extra[0]["trial_id"], [
            trial["trial_id"] for trial in batch["trials"]
        ])
        truncated = json.loads((out / "batch.json").read_text())
        truncated["trials"] = truncated["trials"][:-1]
        with self.assertRaises(optician_batch.BatchError):
            optician_batch.record_batch(self.db, truncated, [])
        expanded = json.loads((out / "batch.json").read_text())
        expanded["trials"].append({
            "trial_id": extra[0]["trial_id"],
            "pair_id": pair_id,
        })
        with self.assertRaises(optician_batch.BatchError):
            optician_batch.summarize(self.db, expanded)

    def test_force_and_output_safety(self):
        with self.assertRaises(optician_batch.BatchError):
            optician_batch.create_batch(
                self.db, self.spec(), self.root)
        link = self.root / "batch_link"
        link.symlink_to(self.root / "batch")
        with self.assertRaises(optician_batch.BatchError):
            optician_batch.create_batch(self.db, self.spec(), link)
        unowned = self.root / "unowned"
        unowned.mkdir()
        (unowned / "sentinel").write_text("keep")
        with self.assertRaises(optician_batch.BatchError):
            optician_batch.create_batch(
                self.db, self.spec(), unowned, force=True)
        self.assertTrue((unowned / "sentinel").is_file())

        valid = self.root / "valid"
        optician_batch.create_batch(self.db, self.spec(), valid)
        linked = self.root / "linked"
        linked.mkdir()
        (linked / "sentinel").write_text("keep")
        (linked / "batch.json").symlink_to(valid / "batch.json")
        (linked / ".optician_batch").write_text(
            (valid / ".optician_batch").read_text())
        with self.assertRaises(optician_batch.BatchError):
            optician_batch.create_batch(
                self.db, self.spec(), linked, force=True)
        self.assertTrue((linked / "sentinel").is_file())

        owner_link = self.root / "owner_link"
        owner_link.mkdir()
        (owner_link / "sentinel").write_text("keep")
        (owner_link / "batch.json").write_text(
            (valid / "batch.json").read_text())
        (owner_link / ".optician_batch").symlink_to(
            valid / ".optician_batch")
        with self.assertRaises(optician_batch.BatchError):
            optician_batch.create_batch(
                self.db, self.spec(), owner_link, force=True)
        self.assertTrue((owner_link / "sentinel").is_file())

        idless = self.root / "idless"
        idless.mkdir()
        (idless / "sentinel").write_text("keep")
        manifest = json.loads((valid / "batch.json").read_text())
        owner = json.loads((valid / ".optician_batch").read_text())
        del manifest["batch_id"]
        del owner["batch_id"]
        (idless / "batch.json").write_text(json.dumps(manifest))
        (idless / ".optician_batch").write_text(json.dumps(owner))
        with self.assertRaises(optician_batch.BatchError):
            optician_batch.create_batch(
                self.db, self.spec(), idless, force=True)
        self.assertTrue((idless / "sentinel").is_file())

    def test_identical_control_mutation_before_registration(self):
        same_a = self.root / "same_a.png"
        same_b = self.root / "same_b.png"
        payload = (30, 180, 30)
        Image.new("RGB", (8, 8), payload).save(same_a)
        Image.new("RGB", (8, 8), payload).save(same_b)
        spec = {
            "feature": "taa", "trials_per_pair": 2,
            "evaluator": "synthetic:unit", "mode": "synthetic", "seed": 7,
            "pairs": [{
                "a": str(same_a), "b": str(same_b),
                "control": "identical", "context": {"scene": "unit"},
            }],
        }
        real_create = optician.create_pair

        def racy(database, a, b, *args, **kwargs):
            Image.new("RGB", (8, 8), (255, 255, 0)).save(a)
            return real_create(database, a, b, *args, **kwargs)

        with mock.patch.object(optician, "create_pair", side_effect=racy):
            with self.assertRaises(optician_batch.BatchError):
                optician_batch.create_batch(
                    self.db, spec, self.root / "mutation")
        pairs = self.db.execute("SELECT COUNT(*) FROM pairs").fetchone()[0]
        self.assertEqual(pairs, 0)

    def test_negative_cases(self):
        bad = self.spec(control=False)
        bad["pairs"].append({
            "a": str(self.a), "b": str(self.b),
            "control": "identical", "context": {"scene": "unit"},
        })
        with self.assertRaises(optician_batch.BatchError):
            optician_batch.create_batch(self.db, bad, self.root / "bad")

        out = self.root / "batch"
        batch = optician_batch.create_batch(self.db, self.spec(), out)
        trial = batch["trials"][0]["trial_id"]
        with self.assertRaises(optician_batch.BatchError):
            optician_batch.record_batch(
                self.db, batch, [{"trial_id": "trial_missing", "choice": "1"}])
        with self.assertRaises(optician_batch.BatchError):
            optician_batch.record_batch(
                self.db, batch, [{"trial_id": trial, "choice": "1"},
                                 {"trial_id": trial, "choice": "2"}])
        optician_batch.record_batch(
            self.db, batch, [{"trial_id": trial, "choice": "1"}])
        with self.assertRaises(optician_batch.BatchError):
            optician_batch.record_batch(
                self.db, batch, [{"trial_id": trial, "choice": "2"}])
        try:
            (out / "index.html").write_text("existing")
            optician_batch.create_batch(self.db, self.spec(), out)
        except optician_batch.BatchError:
            pass
        else:
            raise AssertionError("non-empty batch directory was reused")

    def test_gate_and_docs_registered(self):
        self.assertIn("[gate.optician-batch]", GATES.read_text())
        self.assertIn("optician-batch-check", MAKEFILE.read_text())
        doc = DOC.read_text()
        self.assertIn("optician_batch.py", doc)
        self.assertIn("identical", doc.lower())


if __name__ == "__main__":
    unittest.main()
