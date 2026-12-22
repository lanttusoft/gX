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
        self.root = Path(self.temporary.name)
        root = self.root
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

    def strict_receipt(self, retry=False):
        gate = {
            "gate": "alpha", "ok": True, "status": "PASS",
            "seconds": 1.5 if retry else 1.0,
            "verdict": ("ALPHA: PASS (sequential retry)" if retry
                        else "ALPHA: PASS"),
            "timeout": 10.0, "timed_out": False, "retry_budget": 1,
            "returncode": 0, "provenance_source": "dispatcher",
        }
        if retry:
            gate.update({
                "retried": True, "first_verdict": "ALPHA: FAIL",
                "first_seconds": 0.5,
                "parallel_verdict": "ALPHA: FAIL",
                "retry_kind": "parallel-failure",
            })
        started = datetime.datetime(2026, 12, 9, 12, 0, 0,
                                    tzinfo=datetime.timezone.utc)
        return gate_receipt.build(
            root=self.root, manifest_path=self.manifest,
            gate_ids=["alpha"], gates=[gate],
            request={"mode": "plan", "plan": "unit", "strict": True,
                     "only": None, "exclude": [], "jobs": 1,
                     "cache": False, "timeout": 10.0},
            context="release", started=started,
            finished=started + datetime.timedelta(seconds=2),
            wall_seconds=2.0, gate_seconds=1.5 if retry else 1.0,
            binary_path=self.binary, settings_seed="unset",
            hardware="hardware", published_env={}, plan_name="unit",
            run_id="strict-test")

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

    def test_structural_result_types_and_duplicates_fail(self):
        receipt = copy.deepcopy(self.receipt)
        receipt["gates"][0]["ok"] = 1
        with self.assertRaisesRegex(ValueError, "boolean"):
            gate_receipt.verify(receipt)
        receipt = copy.deepcopy(self.receipt)
        receipt["gates"][0] = []
        with self.assertRaisesRegex(ValueError, "row"):
            gate_receipt.verify(receipt)
        receipt = copy.deepcopy(self.receipt)
        receipt["plan"]["gate_ids"] = ["alpha", "alpha"]
        receipt["plan"]["digest"] = gate_receipt.plan_digest(
            receipt["manifest"]["sha256"], ["alpha", "alpha"])
        receipt["gates"][1] = copy.deepcopy(receipt["gates"][0])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            gate_receipt.verify(receipt)
        for value in (float("nan"), float("inf"), -0.1, True, None):
            receipt = copy.deepcopy(self.receipt)
            receipt["gates"][0]["seconds"] = value
            with self.assertRaisesRegex(ValueError, "duration"):
                gate_receipt.verify(receipt)
        receipt = copy.deepcopy(self.receipt)
        receipt["gates"][0]["cached"] = 1
        with self.assertRaisesRegex(ValueError, "flag"):
            gate_receipt.verify(receipt)
        receipt = copy.deepcopy(self.receipt)
        receipt["wall_seconds"] = float("nan")
        with self.assertRaisesRegex(ValueError, "wall_seconds"):
            gate_receipt.verify(receipt)

    def test_strict_result_accepts_clean_and_retry_pass(self):
        strict = self.strict_receipt()
        self.assertTrue(gate_receipt.verify_strict(strict))
        retry = self.strict_receipt(retry=True)
        self.assertTrue(gate_receipt.verify_strict(retry))

    def test_strict_result_rejects_cached_and_execution_drift(self):
        strict = self.strict_receipt()
        cached = copy.deepcopy(strict)
        cached["gates"][0]["cached"] = True
        cached["counts"]["cached"] = 1
        with self.assertRaisesRegex(ValueError, "cached"):
            gate_receipt.verify_strict(cached)
        cache_source = copy.deepcopy(strict)
        cache_source["gates"][0]["provenance_source"] = "cache"
        with self.assertRaisesRegex(ValueError, "provenance"):
            gate_receipt.verify_strict(cache_source)
        cache_key = copy.deepcopy(strict)
        cache_key["gates"][0]["cache_key"] = "deadbeef"
        with self.assertRaisesRegex(ValueError, "cache key"):
            gate_receipt.verify_strict(cache_key)
        returncode = copy.deepcopy(strict)
        returncode["gates"][0]["returncode"] = 1
        with self.assertRaisesRegex(ValueError, "returncode"):
            gate_receipt.verify_strict(returncode)
        timeout = copy.deepcopy(strict)
        timeout["gates"][0]["timed_out"] = True
        with self.assertRaisesRegex(ValueError, "timed out"):
            gate_receipt.verify_strict(timeout)
        nonpass = self.strict_receipt()
        nonpass["gates"][0].update({
            "status": "SKIP", "ok": True, "entered_none": False,
        })
        nonpass["gates"][0].pop("entered_none")
        nonpass["counts"].update({
            "passed": 0, "skipped": 1,
        })
        with self.assertRaisesRegex(ValueError, "not PASS"):
            gate_receipt.verify_strict(nonpass)

    def test_strict_result_rejects_invalid_retry_provenance(self):
        retry = self.strict_receipt(retry=True)
        for field, value, error in (
                ("retry_budget", 0, "retry budget"),
                ("retry_budget", True, "retry budget"),
                ("first_verdict", "", "first verdict"),
                ("first_seconds", 2.0, "first duration"),
                ("first_seconds", float("nan"), "first duration"),
                ("retry_kind", "guess", "retry kind"),
                ("parallel_verdict", "", "parallel verdict")):
            bad = copy.deepcopy(retry)
            bad["gates"][0][field] = value
            with self.assertRaisesRegex(ValueError, error):
                gate_receipt.verify_strict(bad)


if __name__ == "__main__":
    unittest.main()
