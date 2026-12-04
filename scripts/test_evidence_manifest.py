#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I036/GX-I039 evidence-manifest contract tests. Covers weighted
#   for/against confidence, volatility, null versus passive/active zero,
#   independence/freshness discounting and validation failures.
import json
from pathlib import Path
import tempfile
import unittest

import evidence_manifest as em


def item(level, direction, weight, independent=True, fresh=True,
         artifact="scripts/test_evidence_manifest.py"):
    return {
        "level": level,
        "direction": direction,
        "weight": weight,
        "artifact": artifact,
        "independent": independent,
        "fresh": fresh,
    }


def claim(evidence, assessed=True, **extra):
    value = {
        "id": "claim",
        "claim": "synthetic claim",
        "assessed": assessed,
        "evidence": evidence,
    }
    value.update(extra)
    return value


class EvidenceManifestTests(unittest.TestCase):
    def test_passive_zero(self):
        result = em.compute_claim(claim([]))
        self.assertEqual(result["status"], "passive-zero")
        self.assertEqual(result["confidence"], 0.0)
        self.assertEqual(result["volatility"], 0.0)

    def test_null_unassessed(self):
        result = em.compute_claim(claim([], assessed=False))
        self.assertEqual(result["status"], "not-assessed")
        self.assertIsNone(result["confidence"])
        self.assertIsNone(result["volatility"])

    def test_active_zero(self):
        result = em.compute_claim(claim([
            item("formal", "for", 60),
            item("formal", "against", 60),
        ]))
        self.assertEqual(result["status"], "active-zero")
        self.assertEqual(result["confidence"], 0.0)
        self.assertEqual(result["volatility"], 100.0)

    def test_weighted_confidence(self):
        result = em.compute_claim(claim([
            item("formal", "for", 80),
            item("formal", "against", 20),
        ]))
        self.assertEqual(result["confidence"], 60.0)
        self.assertEqual(result["volatility"], 40.0)

    def test_dependent_and_stale_discount(self):
        result = em.compute_claim(claim([
            item("formal", "for", 80, independent=False),
            item("formal", "against", 40),
        ]))
        self.assertEqual(result["for_weight"], 40.0)
        self.assertEqual(result["against_weight"], 40.0)
        self.assertEqual(result["confidence"], 0.0)
        self.assertEqual(result["volatility"], 100.0)

    def test_fresh_discount(self):
        result = em.compute_claim(claim([
            item("formal", "for", 80, fresh=False),
            item("formal", "against", 40),
        ]))
        self.assertEqual(result["for_weight"], 40.0)
        self.assertEqual(result["confidence"], 0.0)
        self.assertEqual(result["volatility"], 100.0)

    def test_many_weak_claims_are_capped(self):
        result = em.compute_claim(claim(
            [item("claimed", "for", 10) for _ in range(10)]
            + [item("formal", "against", 100)]))
        self.assertEqual(result["for_weight"], 10.0)
        self.assertEqual(result["against_weight"], 100.0)
        self.assertEqual(result["confidence"], -81.8)
        self.assertNotEqual(result["status"], "active-zero")

    def test_active_zero_requires_mass(self):
        result = em.compute_claim(claim([
            item("claimed", "for", 10),
            item("claimed", "against", 10),
        ]))
        self.assertEqual(result["status"], "balanced-low")
        self.assertEqual(result["total_weight"], 20.0)

    def test_neutral_only(self):
        result = em.compute_claim(claim([
            item("unit", "neutral", 50),
        ]))
        self.assertEqual(result["status"], "neutral-only")
        self.assertEqual(result["neutral_weight"], 50.0)
        self.assertEqual(result["confidence"], 0.0)

    def test_level_type_rejected(self):
        data = {"schema": 1, "claims": [claim([
            item([], "for", 10),
        ])]}
        with self.assertRaises(ValueError):
            em.validate_manifest(data)

    def test_active_floor_exact(self):
        result = em.compute_claim(claim([
            item("gate", "for", 25),
            item("gate", "against", 25),
        ]))
        self.assertEqual(result["status"], "active-zero")
        self.assertEqual(result["total_weight"], 50.0)

    def test_multilevel_aggregate_cap(self):
        result = em.compute_claim(claim([
            item("unit", "for", 55),
            item("unit", "for", 55),
        ]))
        self.assertEqual(result["for_weight"], 55.0)

    def test_schema_bool_rejected(self):
        data = {"schema": True, "claims": [claim([])]}
        with self.assertRaises(ValueError):
            em.validate_manifest(data)

    def test_base_recorded_in_markdown(self):
        report = {
            "schema": 1,
            "base": "deadbeef",
            "claims": [em.compute_claim(claim([]))],
        }
        self.assertIn("Base: `deadbeef`", em.render_markdown(report))

    def test_level_cap_rejected(self):
        data = {"schema": 1, "claims": [claim([
            item("unit", "for", 80),
        ])]}
        with self.assertRaises(ValueError):
            em.validate_manifest(data)

    def test_duplicate_id_rejected(self):
        data = {"schema": 1, "claims": [claim([]), claim([])]}
        with self.assertRaises(ValueError):
            em.validate_manifest(data)

    def test_unassessed_evidence_rejected(self):
        data = {"schema": 1, "claims": [claim([
            item("unit", "for", 10),
        ], assessed=False)]}
        with self.assertRaises(ValueError):
            em.validate_manifest(data)

    def test_manual_confidence_rejected(self):
        data = {"schema": 1, "claims": [claim([], confidence=50)]}
        with self.assertRaises(ValueError):
            em.validate_manifest(data)

    def test_link_check_resolves_existing_path(self):
        data = {"claims": [claim([item("unit", "for", 10)])]}
        links = em.check_links(data, "scripts/evidence_manifest.example.json")
        self.assertEqual(len(links["resolved"]), 1)
        self.assertEqual(links["missing"], [])

    def test_link_check_reports_missing_external_and_label(self):
        data = {"claims": [claim([
            item("unit", "for", 10, artifact="docs/does-not-exist.md"),
            item("external", "for", 10, artifact="https://example.com/evidence"),
            item("gate", "for", 10, artifact="make check"),
        ])]}
        links = em.check_links(data, "scripts/evidence_manifest.example.json")
        self.assertEqual(len(links["missing"]), 1)
        self.assertEqual(len(links["external"]), 1)
        self.assertEqual(len(links["labels"]), 1)

    def test_cli_check_links_rejects_missing_artifact(self):
        data = {"claims": [claim([
            item("unit", "for", 10, artifact="docs/does-not-exist.md"),
        ])]}
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "manifest.json"
            path.write_text(json.dumps(data))
            result = em.main(["--manifest", str(path),
                              "--check", "--check-links"])
        self.assertEqual(result, 1)

    def test_markdown_has_claim_and_nulls(self):
        report = {
            "schema": 1,
            "claims": [
                em.compute_claim(claim([])),
                em.compute_claim(claim([], assessed=False)),
            ],
        }
        text = em.render_markdown(report)
        self.assertIn("`claim`", text)
        self.assertIn("passive-zero", text)
        self.assertIn("not-assessed", text)


if __name__ == "__main__":
    unittest.main()
