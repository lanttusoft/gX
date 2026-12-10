#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I071 certificate-class controls: reserved ladder, additive resolution,
#   scoped gate groups, missing-evidence verdicts and deterministic artifacts.
"""Unit tests for scripts/certify.py."""

import datetime
import json
import tempfile
import unittest
from pathlib import Path

import certify
import gate_receipt


ROOT = certify.ROOT


class CertifyTests(unittest.TestCase):
    def test_reserved_ladder(self):
        classes = certify.load_classes()
        self.assertEqual(certify.class_chain(classes, "silver"),
                         ["base", "bronze", "silver"])
        self.assertEqual(certify.class_chain(classes, "diamond"),
                         ["base", "bronze", "silver", "gold",
                          "platinum", "diamond"])
        self.assertEqual(classes["diamond"]["issue"], "owner-only")
        self.assertIn("proofs-full", certify.resolve_class(classes, "silver")["evidence"])
        self.assertIn("make-check", certify.resolve_class(classes, "silver")["evidence"])

    #ai: GX-I199/GX-I200 — platinum consumes the full release receipt.
    def test_platinum_requires_release_receipt(self):
        classes = certify.load_classes()
        platinum = certify.resolve_class(classes, "platinum")
        self.assertEqual(platinum["receipt_plan"], "release")
        self.assertEqual(len(certify.expand_gates(platinum)), 212)
        for name in ("make-check", "math-check", "proofs-full",
                     "version-check", "reproducible-build", "release-archive",
                     "dogfood-walk"):
            self.assertIn(name, platinum["bound_evidence"])

    def test_tiers_select_different_gate_coverage(self):
        classes = certify.load_classes()
        bronze = certify.resolve_class(classes, "bronze")
        silver = certify.resolve_class(classes, "silver")
        self.assertEqual(certify.expand_gates(bronze), [])
        #ai: GX-I168/GX-I171/GX-I173/GX-I174/GX-I175 — terrain-shadow,
        #    rhi-gl33, planar-ssr-fallback, reflection-systems-lab,
        #    planar-face-fit, planar-owner-gate, sky-ground-band, planar-sky,
        #    obj-ngon, capture-screen-space, planar-scope, ssr-aux-pair,
        #    dynamic-origin, hybrid-camera, cubemap-state,
        #    sky-fog-freshness, jitter-boundary, cube-projection, obj-async,
        #    obj-alloc, taa-resolve-acceptance, ibl-pair-acceptance,
        #    cluster-radius, normal-matrix, ssgi-acceptance and
        #    contact-freshness join the full tier; rhi-compute and rhi-gles
        #    join it too.
        #ai: GX-I108/GX-I111 — the sampler witness, raymarch reload and core
        #    GFX reload transactions join the full tier. GX-I198 adds the
        #    motion-blur/DOF rejection witness.
        self.assertEqual(len(certify.expand_gates(silver)), 212)

    def test_scoped_classes_keep_their_groups(self):
        classes = certify.load_classes()
        renderer = certify.expand_gates(certify.resolve_class(classes, "renderer-beta"))
        editor = certify.expand_gates(certify.resolve_class(classes, "editor-beta"))
        self.assertTrue(renderer)
        self.assertTrue(editor)
        self.assertTrue(all(gate["group"] in ("render", "water")
                            for gate in renderer))
        self.assertTrue(all(gate["group"] == "gui" for gate in editor))
        #ai: GX-I176 C10 — the renderer class is 140 gates; keep a tight
        #    ceiling instead of silently letting the class sprawl. P1/P2
        #    acceptance gates raise the reviewed ceiling to 147; the
        #    GX-I108 sampler witness raises it to 148, the GX-I111 raymarch
        #    reload to 149, the core GFX reload to 150, the GX-I198
        #    postprocess rejection witness to 151 and the PP routing
        #    transaction to 152 and post coverage to 153. The GFX reload
        #    consumption witness was already in the renderer class.
        self.assertLess(len(renderer), 153)
        self.assertLess(len(editor), 135)

    def test_child_cannot_weaken_gate_tier(self):
        resolved = {"gate_tier": "full"}
        with self.assertRaisesRegex(ValueError, "cannot replace inherited gate_tier"):
            certify.merge_requirement(resolved, {"gate_tier": "quick"},
                                      "gate_tier", "gold")

    def test_child_cannot_replace_receipt_plan(self):
        resolved = {"receipt_plan": "check-all"}
        with self.assertRaisesRegex(ValueError, "cannot replace inherited receipt_plan"):
            certify.merge_requirement(
                resolved, {"receipt_plan": "other"}, "receipt_plan", "gold")

    def test_cycle_is_rejected(self):
        manifest = """
schema_version = 1
[class.base]
[class.bronze]
extends = "base"
[class.silver]
extends = "bronze"
[class.gold]
extends = "silver"
[class.platinum]
extends = "gold"
[class.diamond]
extends = "platinum"
[class.cycle-a]
extends = "cycle-b"
[class.cycle-b]
extends = "cycle-a"
"""
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "certificates.toml"
            path.write_text(manifest, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "cycle"):
                certify.load_classes(path)

    def test_missing_gate_produces_not_certified(self):
        resolved = {
            "class": "test",
            "class_chain": ["base", "test"],
            "description": "",
            "provenance": [],
            "evidence": ["e1"],
            "gates": [],
            "gate_groups": [],
            "gate_tier": "",
            "issue": "auto",
        }
        gates = [{"name": "g1", "group": "x"}]
        provenance = {
            "commit": "abc", "tree_hash": "def", "binary": "bin",
            "binary_hash": "123", "clean_tree": True,
            "environment": {"platform": "test"},
        }
        record = certify.certificate(resolved, gates, provenance,
                                     {}, {"e1": "PASS"}, utc="2026-01-01T00:00:00Z")
        self.assertEqual(record["verdict"], "NOT CERTIFIED")
        self.assertIn("g1", record["missing"])

    def test_failed_gate_produces_failure(self):
        resolved = {
            "class": "test", "class_chain": ["base", "test"],
            "description": "", "provenance": [], "evidence": [],
            "gates": [], "gate_groups": [], "gate_tier": "", "issue": "auto",
        }
        gates = [{"name": "g1", "group": "x"}]
        provenance = {
            "commit": "abc", "tree_hash": "def", "binary": "bin",
            "binary_hash": "123", "clean_tree": True,
            "environment": {"platform": "test"},
        }
        record = certify.certificate(resolved, gates, provenance,
                                     {"g1": "FAIL"}, {}, utc="2026-01-01T00:00:00Z")
        self.assertEqual(record["verdict"], "NOT CERTIFIED")
        self.assertIn("g1", record["failures"])

    def test_certified_artifact_is_deterministic(self):
        resolved = {
            "class": "test", "class_chain": ["base", "test"],
            "description": "", "provenance": ["binary_hash", "clean_tree"],
            "evidence": ["e1"], "gates": [], "gate_groups": [],
            "gate_tier": "", "issue": "auto",
        }
        gates = [{"name": "g1", "group": "x"}]
        provenance = {
            "commit": "abc", "tree_hash": "def", "binary": "bin",
            "binary_hash": "123", "clean_tree": True,
            "environment": {"platform": "test"},
        }
        first = certify.certificate(resolved, gates, provenance,
                                    {"g1": "PASS"}, {"e1": "PASS"},
                                    utc="2026-01-01T00:00:00Z")
        second = certify.certificate(resolved, gates, provenance,
                                     {"g1": "PASS"}, {"e1": "PASS"},
                                     utc="2026-01-01T00:00:00Z")
        self.assertEqual(first["verdict"], "CERTIFIED")
        self.assertEqual(json.dumps(first, sort_keys=True),
                         json.dumps(second, sort_keys=True))

    def test_owner_only_class_requires_signoff(self):
        classes = certify.load_classes()
        resolved = certify.resolve_class(classes, "diamond")
        gates = certify.expand_gates(resolved)
        provenance = {
            "commit": "abc", "tree_hash": "def", "binary": "bin",
            "binary_hash": "123", "clean_tree": True,
            "environment": {"platform": "test"},
        }
        evidence = {name: "PASS" for name in resolved["evidence"]
                    if name != "owner-signoff"}
        record = certify.certificate(resolved, gates, provenance,
                                     {}, evidence, utc="2026-01-01T00:00:00Z")
        self.assertEqual(record["verdict"], "NOT CERTIFIED")
        self.assertIn("owner-signoff", record["missing"])

    def test_audit_and_evidence_loaders(self):
        with tempfile.TemporaryDirectory() as temporary:
            audit = Path(temporary) / "audit.json"
            audit.write_text(json.dumps({
                "gates": [{"gate": "g1", "ok": True},
                          {"gate": "g2", "status": "SKIP"}]}),
                encoding="utf-8")
            statuses = certify.load_audit(audit)
            self.assertEqual(statuses, {"g1": "PASS", "g2": "SKIP"})
            evidence = Path(temporary) / "evidence.json"
            evidence.write_text(json.dumps({
                "evidence": [{"name": "proofs-full", "status": "PASS",
                              "binding": {"commit": "abc"}}]}),
                encoding="utf-8")
            found, digest, bindings = certify.load_evidence_file(evidence)
            self.assertEqual(found, {"proofs-full": "PASS"})
            self.assertEqual(bindings, {"proofs-full": {"commit": "abc"}})
            self.assertEqual(len(digest), 64)

    #ai: GX-I199 — bound evidence must match the certificate provenance.
    def test_bound_evidence_must_match_provenance(self):
        resolved = {
            "class": "test", "class_chain": ["base", "test"],
            "description": "", "provenance": ["binary_hash", "clean_tree"],
            "evidence": ["e1"], "gates": [], "gate_groups": [],
            "gate_tier": "", "bound_evidence": ["e1"], "issue": "auto",
        }
        provenance = {
            "commit": "abc", "tree_hash": "def", "binary": "bin",
            "binary_hash": "123", "clean_tree": True,
            "environment": {"platform": "test"},
        }
        record = certify.certificate(resolved, [], provenance, {},
                                     {"e1": "PASS"},
                                     utc="2026-01-01T00:00:00Z")
        self.assertEqual(record["verdict"], "NOT CERTIFIED")
        self.assertIn("evidence-binding:e1", record["missing"])
        binding = {"commit": "abc", "tree_hash": "def",
                   "tracked_dirty": False, "binary_sha256": "123"}
        record = certify.certificate(
            resolved, [], provenance, {}, {"e1": "PASS"},
            utc="2026-01-01T00:00:00Z",
            evidence_bindings={"e1": binding})
        self.assertEqual(record["verdict"], "CERTIFIED")
        for key, value, failure in (
                ("commit", "other", "evidence-commit:e1"),
                ("tree_hash", "other", "evidence-tree:e1"),
                ("tracked_dirty", True, "evidence-dirty:e1"),
                ("binary_sha256", "0" * 64, "evidence-binary:e1")):
            bad = dict(binding)
            bad[key] = value
            record = certify.certificate(
                resolved, [], provenance, {}, {"e1": "PASS"},
                utc="2026-01-01T00:00:00Z",
                evidence_bindings={"e1": bad})
            self.assertIn(failure, record["failures"])

    #ai: GX-I199 — an unbound later status must not inherit an earlier binding.
    def test_status_only_override_clears_binding(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = root / "a.json"
            second = root / "b.json"
            first.write_text(json.dumps({"evidence": [
                {"name": "e1", "status": "FAIL",
                 "binding": {"commit": "abc"}}]}), encoding="utf-8")
            second.write_text(json.dumps({"evidence": [
                {"name": "e1", "status": "PASS"}]}), encoding="utf-8")
            items, _, bindings = certify.load_evidence_files([first, second])
            self.assertEqual(items["e1"], "PASS")
            self.assertIsNone(bindings["e1"])

    def test_output_path_is_sanitized(self):
        record = {
            "utc": "2026-01-01T00:00:00Z",
            "commit": "abcdef1234567890",
            "class": "silver",
        }
        path = certify.output_path(record, ROOT / "certificates")
        self.assertTrue(str(path).endswith("20260101T000000Z-abcdef123456-silver.json"))


#ai: GX-I199 — a certificate must not accept a receipt from another manifest,
#   binary, commit or dirty tree, nor mixed summary/receipt verdicts.
class ReceiptBindingTests(unittest.TestCase):
    def make_receipt(self, statuses=("PASS",), plan_name="release", dirty=False):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        manifest = root / "gates.toml"
        manifest.write_text("[defaults]\ntimeout = 10\n", encoding="utf-8")
        binary = root / "gX_build"
        binary.write_bytes(b"binary")
        gates = [
            {"gate": f"gate{index}", "ok": status == "PASS", "status": status,
             "seconds": 0.1, "verdict": status}
            for index, status in enumerate(statuses)
        ]
        started = datetime.datetime(2026, 12, 9, 12, 0, 0,
                                    tzinfo=datetime.timezone.utc)
        data = gate_receipt.build(
            root=root,
            manifest_path=manifest,
            gate_ids=[gate["gate"] for gate in gates],
            gates=gates,
            request={"mode": "plan", "plan": plan_name, "strict": True,
                     "only": None, "exclude": [], "jobs": 2,
                     "cache": False, "timeout": 10.0},
            context="release",
            started=started,
            finished=started + datetime.timedelta(seconds=1),
            wall_seconds=1.0,
            gate_seconds=0.1 * len(gates),
            binary_path=binary,
            settings_seed="unset",
            hardware="hardware",
            published_env={},
            plan_name=plan_name,
            run_id="receipt-test",
        )
        data["git"]["head"] = "deadbeef"
        data["git"]["tracked_dirty"] = dirty
        path = root / "receipt.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        provenance = {
            "commit": "deadbeef",
            "binary_hash": certify.sha256_file(binary),
            "clean_tree": True,
        }
        return path, data, manifest, provenance

    def test_valid_receipt_merges_statuses(self):
        path, _, manifest, provenance = self.make_receipt()
        statuses, metadata, raw = certify.load_receipts(
            [path], certify.sha256_file(manifest), provenance)
        self.assertEqual(statuses, {"gate0": "PASS"})
        self.assertEqual(metadata[0]["plan_name"], "release")
        self.assertEqual(raw[0]["plan"]["gate_ids"], ["gate0"])

    def test_manifest_mismatch_is_rejected(self):
        path, _, _, provenance = self.make_receipt()
        with self.assertRaisesRegex(ValueError, "manifest"):
            certify.load_receipts([path], "0" * 64, provenance)

    def test_binary_mismatch_is_rejected(self):
        path, _, manifest, provenance = self.make_receipt()
        provenance["binary_hash"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "binary"):
            certify.load_receipts(
                [path], certify.sha256_file(manifest), provenance)

    def test_commit_mismatch_is_rejected(self):
        path, _, manifest, provenance = self.make_receipt()
        provenance["commit"] = "other"
        with self.assertRaisesRegex(ValueError, "commit"):
            certify.load_receipts(
                [path], certify.sha256_file(manifest), provenance)

    def test_dirty_receipt_is_rejected_for_clean_tree(self):
        path, _, manifest, provenance = self.make_receipt(dirty=True)
        with self.assertRaisesRegex(ValueError, "dirty"):
            certify.load_receipts(
                [path], certify.sha256_file(manifest), provenance)

    def test_summary_conflict_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "conflict"):
            certify.merge_receipt_statuses(
                {"gate0": "FAIL"}, {"gate0": "PASS"})

    def test_receipt_plan_must_cover_every_gate(self):
        _, data, _, _ = self.make_receipt()
        record = {
            "gate_results": [{"name": "gate0", "status": "PASS"}],
            "missing": [], "failures": [], "verdict": "CERTIFIED",
        }
        certify.apply_receipt_requirement(record, [data], "release")
        self.assertEqual(record["verdict"], "CERTIFIED")
        record = {
            "gate_results": [{"name": "gate0", "status": "PASS"}],
            "missing": [], "failures": [], "verdict": "CERTIFIED",
        }
        certify.apply_receipt_requirement(record, [data], "admission")
        self.assertIn("receipt-plan:admission", record["missing"])
        self.assertEqual(record["verdict"], "NOT CERTIFIED")

    def test_receipt_plan_missing_gate_is_reported(self):
        _, data, _, _ = self.make_receipt()
        record = {
            "gate_results": [{"name": "other", "status": "PASS"}],
            "missing": [], "failures": [], "verdict": "CERTIFIED",
        }
        certify.apply_receipt_requirement(record, [data], "release")
        self.assertIn("receipt:other", record["missing"])
        self.assertEqual(record["verdict"], "NOT CERTIFIED")

if __name__ == "__main__":
    unittest.main()
