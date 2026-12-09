#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I199 — the receipt verifier must reject mutated plan, completion,
#   count, outcome and identity fields.

import copy
import datetime
import tempfile
import unittest
from pathlib import Path

import gate_receipt


class ReceiptContractTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        self.manifest = root / "gates.toml"
        self.manifest.write_text("[defaults]\ntimeout = 10\n", encoding="utf-8")
        self.binary = root / "gX_build"
        self.binary.write_bytes(b"binary")
        self.gates = [
            {"gate": "alpha", "ok": True, "status": "PASS",
             "seconds": 1.0, "verdict": "ALPHA: PASS"},
            {"gate": "beta", "ok": True, "status": "SKIP",
             "seconds": 0.0, "verdict": "SKIP: optional"},
        ]
        started = datetime.datetime(2026, 12, 9, 12, 0, 0,
                                    tzinfo=datetime.timezone.utc)
        self.receipt = gate_receipt.build(
            root=root,
            manifest_path=self.manifest,
            gate_ids=["alpha", "beta"],
            gates=self.gates,
            request={"mode": "explicit", "only": ["alpha", "beta"],
                     "exclude": [], "jobs": 1, "cache": False,
                     "timeout": 10.0},
            context="local",
            started=started,
            finished=started + datetime.timedelta(seconds=1),
            wall_seconds=1.0,
            gate_seconds=1.0,
            binary_path=self.binary,
            settings_seed="unset",
            hardware="hardware",
            published_env={},
            plan_name="unit",
            run_id="run-test",
        )

    def test_valid_receipt_passes(self):
        self.assertTrue(gate_receipt.verify(self.receipt))
        self.assertEqual(self.receipt["outcome"], "PASS")
        self.assertEqual(self.receipt["counts"]["passed"], 1)
        self.assertEqual(self.receipt["counts"]["skipped"], 1)

    def test_plan_mutation_fails(self):
        receipt = copy.deepcopy(self.receipt)
        receipt["plan"]["gate_ids"] = ["beta", "alpha"]
        with self.assertRaisesRegex(ValueError, "plan"):
            gate_receipt.verify(receipt)

    def test_incomplete_receipt_fails(self):
        receipt = copy.deepcopy(self.receipt)
        receipt["completed"] = False
        with self.assertRaisesRegex(ValueError, "incomplete"):
            gate_receipt.verify(receipt)

    def test_count_mutation_fails(self):
        receipt = copy.deepcopy(self.receipt)
        receipt["counts"]["passed"] = 2
        with self.assertRaisesRegex(ValueError, "counts"):
            gate_receipt.verify(receipt)

    def test_outcome_mutation_fails(self):
        receipt = copy.deepcopy(self.receipt)
        receipt["outcome"] = "FAIL"
        with self.assertRaisesRegex(ValueError, "outcome"):
            gate_receipt.verify(receipt)

    def test_gate_ok_mutation_fails(self):
        receipt = copy.deepcopy(self.receipt)
        receipt["gates"][0]["status"] = "FAIL"
        with self.assertRaisesRegex(ValueError, "ok/status"):
            gate_receipt.verify(receipt)

    def test_missing_binary_digest_fails(self):
        receipt = copy.deepcopy(self.receipt)
        receipt["binary"]["sha256"] = ""
        with self.assertRaisesRegex(ValueError, "binary"):
            gate_receipt.verify(receipt)


if __name__ == "__main__":
    unittest.main()
