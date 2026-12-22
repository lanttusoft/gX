#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

# [ai: idea=GX-I269] display-free controls for the code lookup index:
#   gate/script/target/plan aliases, hook references/classification,
#   fixture purposes, duplicate source basenames, drift checks and CLI output.
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest

import code_lookup


ROOT = Path(__file__).resolve().parents[1]


class CodeLookupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = code_lookup.build_index()

    def test_generated_docs_are_current_and_counts_consistent(self):
        counts = self.index["counts"]
        self.assertEqual(counts["gates"], len(self.index["gates"]))
        self.assertGreaterEqual(counts["gates"], 200)
        self.assertEqual(counts["plans"], 3)
        self.assertGreaterEqual(counts["hooks"], 900)
        self.assertEqual(counts["fixtures"], len(code_lookup.FIXTURE_PURPOSES))
        self.assertGreaterEqual(counts["duplicate_basenames"], 50)
        self.assertEqual(
            (ROOT / "docs/code_lookup_index.md").read_text(encoding="utf-8"),
            code_lookup.render_document(self.index))
        self.assertEqual(
            (ROOT / "docs/hook_inventory.md").read_text(encoding="utf-8"),
            code_lookup.render_hook_document(self.index))

    def test_gate_aliases_join_manifest_registry_and_makefile(self):
        bloom = code_lookup.find_gate(self.index, "bloom")
        self.assertEqual(bloom["script"], "scripts/bloom_audit.py")
        self.assertIn("bloom-audit", bloom["make_targets"])
        self.assertIn("bloom-audit-quick", bloom["make_targets"])
        self.assertNotIn("check-fast", bloom["make_targets"])
        preset = code_lookup.find_gate(self.index, "gfx-preset-external")
        self.assertIn("gfx-preset-external-check", preset["make_targets"])
        self.assertIn("preset-external", preset["tools"])
        self.assertIn("admission", preset["plans"])
        tool_gate = code_lookup.find_gate(self.index, "tools-check")
        self.assertIn("tool-index", tool_gate["tools"])
        self.assertIn("tools-check", tool_gate["make_targets"])

    def test_aggregate_targets_are_direct_non_lane_scripts(self):
        aggregate = {item["target"]: item["scripts"]
                     for item in self.index["aggregate_targets"]}
        self.assertIn("water-check", aggregate)
        self.assertIn("scripts/gfx_water_check.py",
                      aggregate["water-check"])
        self.assertIn("scripts/test_gfx_water_reflection_contract.py",
                      aggregate["water-check"])
        self.assertFalse(any(target in code_lookup.LANE_TARGETS
                             for target in aggregate))
        for scripts in aggregate.values():
            self.assertNotIn("scripts/gate_scratch.py", scripts)
        preset = code_lookup.find_gate(self.index, "gfx-preset-external")
        self.assertIn("gfx-preset-external-check", preset["make_targets"])

    def test_hook_references_and_advisory_classification(self):
        hook = code_lookup.find_hook(self.index, "GX_T_SSR_MARCH_TRACE")
        self.assertEqual(hook["classification"], "diagnostic")
        self.assertIn("src/renderer/gfx/draw.c",
                      [item["path"] for item in hook["sources"]])
        self.assertIn("scripts/ssr_hiz_route_check.py", hook["scripts"])
        failure = code_lookup.find_hook(
            self.index, "GX_T_BLOOM_COMPOSE_FAIL_FRAME")
        self.assertEqual(failure["classification"], "failure-injection")
        self.assertIn("src/renderer/gfx/bloom.c",
                      [item["path"] for item in failure["sources"]])
        self.assertEqual(
            code_lookup.classify_hook("GX_T_FOO_FAIL", ["s.py"], []),
            "failure-injection")
        self.assertEqual(
            code_lookup.classify_hook("GX_T_FOO_TRACE", [], []),
            "diagnostic")
        self.assertEqual(
            code_lookup.classify_hook("GX_FOO", ["s.py"], []),
            "gate-only")
        self.assertEqual(
            code_lookup.classify_hook("GX_FOO", [], ["docs/a.md"]),
            "documented")
        self.assertEqual(
            code_lookup.classify_hook("GX_FOO", [], []),
            "internal-unreferenced")

    def test_fixture_and_duplicate_path_queries(self):
        fixture_paths = {item["path"] for item in self.index["fixtures"]}
        tracked_fixtures = {
            path for path in self.index["tracked"]
            if path.startswith("scripts/fixtures/")}
        self.assertEqual(fixture_paths, tracked_fixtures)
        self.assertTrue(all(item["purpose"].strip()
                            for item in self.index["fixtures"]))
        with self.assertRaises(ValueError):
            code_lookup.fixture_entries(
                ROOT, ["scripts/fixtures/new.bin"],
                {"scripts/fixtures/old.bin": "old"})
        duplicates = {item["basename"]: item["paths"]
                      for item in self.index["duplicates"]}
        self.assertIn("schema.c", duplicates)
        self.assertEqual(len(duplicates["schema.c"]), 5)
        self.assertIn("src/renderer/gfx/schema.c", duplicates["schema.c"])
        result = code_lookup.path_matches(self.index, "schema.c")
        self.assertEqual(result["count"], 5)
        self.assertTrue(all(item["duplicate_basename"]
                            for item in result["matches"]))
        self.assertEqual(
            [item["path"] for item in code_lookup.path_matches(
                self.index, "verify_advice.py")["matches"]],
            ["scripts/verify_advice.py"])

    def test_search_and_cli_json_human_drift(self):
        search = code_lookup.search_index(self.index, "console")
        self.assertIn("console-shell", search["gates"])
        self.assertTrue(search["hooks"])
        self.assertIn("console-check", search["targets"])
        output = io.StringIO()
        with redirect_stdout(output):
            code = code_lookup.main(["--gate", "bloom", "--json"])
        self.assertEqual(code, 0)
        gate = json.loads(output.getvalue())
        self.assertEqual(gate["name"], "bloom")
        self.assertIn("bloom-audit", gate["make_targets"])
        output = io.StringIO()
        with redirect_stdout(output):
            code = code_lookup.main(["--hook", "GX_T_SSR_MARCH_TRACE"])
        self.assertEqual(code, 0)
        self.assertIn("HOOK GX_T_SSR_MARCH_TRACE classification=diagnostic",
                      output.getvalue())
        error = io.StringIO()
        with redirect_stderr(error):
            code = code_lookup.main(["--gate", "no-such-gate"])
        self.assertEqual(code, 1)
        self.assertIn("unknown gate", error.getvalue())
        with tempfile.TemporaryDirectory() as directory:
            doc = Path(directory) / "index.md"
            hooks = Path(directory) / "hooks.md"
            output = io.StringIO()
            with redirect_stdout(output):
                code = code_lookup.main([
                    "--doc", str(doc), "--hooks-doc", str(hooks), "--write"])
            self.assertEqual(code, 0)
            self.assertIn("CODE_LOOKUP: wrote", output.getvalue())
            self.assertTrue(doc.is_file() and hooks.is_file())
            output = io.StringIO()
            with redirect_stdout(output):
                code = code_lookup.main([
                    "--doc", str(doc), "--hooks-doc", str(hooks), "--check"])
            self.assertEqual(code, 0)
            self.assertIn("CODE_LOOKUP: PASS", output.getvalue())
            hooks.write_text("stale\n", encoding="utf-8")
            error = io.StringIO()
            with redirect_stderr(error):
                code = code_lookup.main([
                    "--doc", str(doc), "--hooks-doc", str(hooks), "--check"])
            self.assertEqual(code, 1)
            self.assertIn("is stale; run --write", error.getvalue())

    def test_makefile_docs_and_manifest_contracts(self):
        makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
        self.assertRegex(
            makefile,
            r"(?m)^code-lookup:\n\t@python3 scripts/code_lookup\.py ")
        self.assertRegex(
            makefile,
            r"(?m)^code-lookup-check:\n\t@echo .*\n"
            r"\tpython3 -m unittest discover -s scripts -p "
            r"test_code_lookup\.py\n\tpython3 scripts/code_lookup\.py --check\n")
        pipeline = (ROOT / "docs/check_pipeline.md").read_text(
            encoding="utf-8")
        for token in ("Code lookup index", "code_lookup.py",
                      "code-lookup-check", "code_lookup_index.md",
                      "hook_inventory.md"):
            self.assertIn(token, pipeline)
        self.assertIn("code_lookup.py",
                      (ROOT / "scripts/README.md").read_text(
                          encoding="utf-8"))
        self.assertIn("code-lookup",
                      (ROOT / "AGENTS.md").read_text(encoding="utf-8"))
        self.assertIn("code_lookup_index.md",
                      (ROOT / "docs/README.md").read_text(encoding="utf-8"))
        self.assertIn("code_lookup_index.md",
                      (ROOT / "docs/feature_owner_index.md").read_text(
                          encoding="utf-8"))
        self.assertIn("[tool.code-lookup]",
                      (ROOT / "tools.toml").read_text(encoding="utf-8"))
        self.assertIn("code-lookup",
                      (ROOT / "docs/tools.md").read_text(encoding="utf-8"))
        self.assertIn("test_code_lookup.py",
                      (ROOT / "scripts/fixtures/check_cpu_tests.txt").read_text(
                          encoding="utf-8"))
        index_doc = (ROOT / "docs/code_lookup_index.md").read_text(
            encoding="utf-8")
        self.assertIn("Location classes", index_doc)
        self.assertIn("hook_inventory.md", index_doc)
        hooks_doc = (ROOT / "docs/hook_inventory.md").read_text(
            encoding="utf-8")
        self.assertIn("not make any hook a", hooks_doc)


if __name__ == "__main__":
    unittest.main()
