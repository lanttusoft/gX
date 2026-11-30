#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the tooling-only gate redundancy audit. The
#   tests pin the explicit-edge DAG rules, duplicate-command rejection,
#   full-tier removal guard, tier selection invariants and advisory parsing.

import json
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

import gate_manifest
import gate_redundancy_audit as audit


def gate(name, script="check_gate.py", args=None, tiers=("quick",),
         group="render", cache="content", superseded_by="", inputs=None):
    return {
        "name": name,
        "script": script,
        "args": list(args or []),
        "tiers": tuple(tiers),
        "group": group,
        "cache": cache,
        "timeout": 1200,
        "retries": 1,
        "description": "",
        "superseded_by": superseded_by,
        "inputs": list(inputs or []),
    }


def manifest(gates, groups=None):
    return {
        "path": Path("gates.toml"),
        "gates": list(gates),
        "groups": groups or {
            "render": {"inputs": ["src/renderer/"]},
            "gui": {"inputs": ["src/gui/"]},
        },
        "shared": [],
        "defaults": {},
    }


def errors_for(document):
    return audit.audit_manifest(document)["errors"]


class CurrentManifestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = gate_manifest.load()
        if cls.manifest is None:
            raise AssertionError("gates.toml is missing")

    def test_current_manifest_has_no_hard_findings(self):
        report = audit.audit_manifest(self.manifest)
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["counts"]["gates"],
                         len(self.manifest["gates"]))
        self.assertEqual(
            report["counts"]["full_matrix"],
            len(gate_manifest.select_tier(self.manifest, "full")))
        self.assertGreaterEqual(report["counts"]["supersede_edges"], 3)

    def test_known_supersede_edges(self):
        report = audit.audit_manifest(self.manifest)
        edges = {(edge["source"], edge["target"])
                 for edge in report["edges"]}
        self.assertEqual(edges, {
            ("matrix-quick", "matrix"),
            ("gui-quick", "gui-matrix"),
            ("gui-layout-quick", "gui-layout"),
        })

    def test_quick_tier_keeps_superseded_aliases(self):
        quick = {gate["name"] for gate in gate_manifest.select_tier(
            self.manifest, "quick")}
        full = {gate["name"] for gate in gate_manifest.select_tier(
            self.manifest, "full")}
        for name in ("matrix-quick", "gui-quick", "gui-layout-quick"):
            self.assertIn(name, quick)
            self.assertNotIn(name, full)

    def test_advisory_clusters_are_not_skips(self):
        report = audit.build_report(self.manifest)
        self.assertTrue(report["advisory"]["group_clusters"])
        self.assertTrue(report["advisory"]["script_clusters"])
        self.assertTrue(report["advisory"]["explicit_input_clusters"])
        scripts = {item["script"] for item in
                   report["advisory"]["script_clusters"]}
        self.assertIn("gfx_feature_matrix.py", scripts)
        self.assertIn("gui_audit.py", scripts)
        self.assertIn("gui_layout_check.py", scripts)

    def test_operational_overlap_is_reported(self):
        overlap = audit.operational_overlap(self.manifest)
        self.assertEqual(overlap["check"]["gate_script_count"], 0)
        self.assertEqual(overlap["check-cpu"]["gate_script_count"], 3)
        self.assertEqual(overlap["check-fast"]["gate_script_count"], 13)
        self.assertNotIn("gfx_color_decode_check.py",
                         overlap["check"]["gate_scripts"])
        self.assertIn("gfx_color_decode_check.py",
                      overlap["check-fast"]["gate_scripts"])
        self.assertIn("cli_contract_check.py",
                      overlap["check-cpu"]["gate_scripts"])
        self.assertNotIn("gfx_scene_audit_check.py",
                         overlap["check"]["gate_scripts"])
        self.assertNotIn("gfx_scene_live_audit_check.py",
                         overlap["check"]["gate_scripts"])
        self.assertIn("gui_layout_check.py",
                      overlap["check-fast"]["gate_scripts"])


class EdgeValidationTests(unittest.TestCase):
    def test_valid_alias_is_accepted(self):
        document = manifest([
            gate("quick-x", args=["--quick"], superseded_by="full-x"),
            gate("full-x", tiers=("full",), args=[]),
        ])
        self.assertEqual(errors_for(document), [])

    def test_unknown_target_is_rejected(self):
        document = manifest([
            gate("quick-x", args=["--quick"], superseded_by="missing"),
        ])
        errors = errors_for(document)
        self.assertTrue(any("unknown gate missing" in error
                            for error in errors), errors)

    def test_non_string_target_is_rejected(self):
        document = manifest([
            gate("quick-x", args=["--quick"], superseded_by=7),
            gate("list-x", args=["--quick"], superseded_by=["other"]),
        ])
        errors = errors_for(document)
        self.assertEqual(
            sum("must be a gate name" in error for error in errors), 2,
            errors)

    def test_self_edge_is_rejected(self):
        document = manifest([
            gate("quick-x", args=["--quick"], superseded_by="quick-x"),
        ])
        errors = errors_for(document)
        self.assertTrue(any("self-edge" in error for error in errors), errors)

    def test_cycle_is_rejected_with_path(self):
        document = manifest([
            gate("quick-x", args=["--quick"], superseded_by="quick-y"),
            gate("quick-y", args=["--quick"], superseded_by="quick-x"),
        ])
        errors = errors_for(document)
        cycles = [error for error in errors if "cycle:" in error]
        self.assertTrue(cycles, errors)
        self.assertIn("quick-x", cycles[0])
        self.assertIn("quick-y", cycles[0])

    def test_full_tier_removal_is_rejected(self):
        document = manifest([
            gate("full-x", tiers=("full",), args=["--quick"],
                 superseded_by="full-y"),
            gate("full-y", tiers=("full",), args=[]),
        ])
        errors = errors_for(document)
        self.assertTrue(any("full-tier gate cannot be superseded" in error
                            for error in errors), errors)

    def test_target_must_be_full_and_not_quick(self):
        document = manifest([
            gate("quick-x", args=["--quick"], superseded_by="quick-y"),
            gate("quick-y", args=[]),
        ])
        errors = errors_for(document)
        self.assertTrue(any("must be full-tier" in error for error in errors),
                        errors)
        document = manifest([
            gate("quick-x", args=["--quick"], superseded_by="both-x"),
            gate("both-x", tiers=("quick", "full"), args=[]),
        ])
        errors = errors_for(document)
        self.assertTrue(any("must not be quick-tier" in error
                            for error in errors), errors)

    def test_target_cannot_be_superseded(self):
        document = manifest([
            gate("quick-x", args=["--quick"], superseded_by="full-x"),
            gate("full-x", tiers=("full",), args=[],
                 superseded_by="full-z"),
            gate("full-z", tiers=("full",), args=[]),
        ])
        errors = errors_for(document)
        self.assertTrue(any("is itself superseded" in error
                            for error in errors), errors)

    def test_group_cache_script_and_args_must_match(self):
        cases = [
            (gate("full-x", tiers=("full",), args=[], group="gui"),
             "group changed"),
            (gate("full-x", tiers=("full",), args=[], cache="never"),
             "cache changed"),
            (gate("full-x", tiers=("full",), args=[],
                  script="other_gate.py"), "script changed"),
            (gate("full-x", tiers=("full",), args=["--full"]),
             "target args"),
        ]
        for target, expected in cases:
            with self.subTest(expected=expected):
                document = manifest([
                    gate("quick-x", args=["--quick"],
                         superseded_by="full-x"),
                    target,
                ])
                errors = errors_for(document)
                self.assertTrue(any(expected in error for error in errors),
                                errors)

    def test_quick_gate_must_carry_quick_flag(self):
        document = manifest([
            gate("quick-x", args=[], superseded_by="full-x"),
            gate("full-x", tiers=("full",), args=[]),
        ])
        errors = errors_for(document)
        self.assertTrue(any("lacks --quick" in error for error in errors),
                        errors)


class DuplicateAndSelectionTests(unittest.TestCase):
    def test_duplicate_command_is_rejected(self):
        document = manifest([
            gate("first", args=["--quick"]),
            gate("second", args=["--quick"]),
        ])
        errors = errors_for(document)
        self.assertTrue(any("duplicate command" in error for error in errors),
                        errors)

    def test_unknown_tier_is_rejected(self):
        document = manifest([gate("odd", tiers=("weekly",))])
        errors = errors_for(document)
        self.assertTrue(any("unknown tier" in error for error in errors),
                        errors)

    def test_only_explicit_edges_skip_in_full_tier(self):
        document = manifest([
            gate("quick-x", args=["--quick"], superseded_by="full-x"),
            gate("full-x", tiers=("full",), args=[]),
            gate("full-y", tiers=("full",), args=[],
                 script="other_gate.py"),
        ])
        self.assertEqual(errors_for(document), [])
        quick = {gate["name"] for gate in gate_manifest.select_tier(
            document, "quick")}
        full = {gate["name"] for gate in gate_manifest.select_tier(
            document, "full")}
        self.assertEqual(quick, {"quick-x"})
        self.assertEqual(full, {"full-x", "full-y"})

    def test_no_edge_means_no_skip(self):
        document = manifest([
            gate("quick-x", args=["--quick"]),
            gate("full-x", tiers=("full",), args=[]),
        ])
        self.assertEqual(errors_for(document), [])
        full = {gate["name"] for gate in gate_manifest.select_tier(
            document, "full")}
        self.assertEqual(full, {"quick-x", "full-x"})


class MakefileParsingTests(unittest.TestCase):
    def test_target_scripts_ignore_comments_and_other_targets(self):
        text = textwrap.dedent("""\
            check:
            \t#ai: scripts/ignored.py
            \tpython3 scripts/first.py --flag
            \tpython3 scripts/second.py
            \t$(MAKE) -s nested-check

            other:
            \tpython3 scripts/other.py
            """)
        self.assertEqual(audit.target_scripts(text, "check"),
                         ["first.py", "second.py"])
        self.assertEqual(audit.target_nested_targets(text, "check"),
                         ["nested-check"])
        self.assertEqual(audit.target_scripts(text, "other"), ["other.py"])

    def test_target_scripts_join_continuations(self):
        text = textwrap.dedent("""\
            check:
            \tpython3 scripts/long.py \\
            \t\t--flag
            """)
        self.assertEqual(audit.target_scripts(text, "check"), ["long.py"])

    def test_missing_target_is_empty(self):
        self.assertEqual(audit.target_scripts("check:\n\ttrue\n", "run"),
                         [])


class CliTests(unittest.TestCase):
    def run_audit(self, manifest_path):
        return subprocess.run(
            [sys.executable,
             str(gate_manifest.ROOT / "scripts" /
                 "gate_redundancy_audit.py"),
             "--manifest", str(manifest_path), "--json"],
            cwd=gate_manifest.ROOT, text=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, timeout=30)

    def test_current_manifest_cli_passes(self):
        result = self.run_audit(gate_manifest.MANIFEST_PATH)
        self.assertEqual(result.returncode, 0, result.stdout)
        report = json.loads(result.stdout)
        self.assertEqual(report["errors"], [])
        self.assertGreaterEqual(report["counts"]["supersede_edges"], 3)

    def test_bad_manifest_cli_fails(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "bad.toml"
            path.write_text(textwrap.dedent("""\
                [defaults]
                timeout = 30

                [groups.render]
                inputs = ["src/renderer/"]

                [gate.quick-x]
                script = "check_gate.py"
                args = ["--quick"]
                tier = "quick"
                group = "render"
                superseded_by = "missing"

                [gate.full-x]
                script = "check_gate.py"
                args = []
                tier = "full"
                group = "render"
                """), encoding="utf-8")
            result = self.run_audit(path)
        self.assertEqual(result.returncode, 1, result.stdout)
        report = json.loads(result.stdout)
        self.assertTrue(any("unknown gate missing" in error
                            for error in report["errors"]), report)


if __name__ == "__main__":
    unittest.main()
