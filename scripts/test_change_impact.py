#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

# [ai: idea=GX-I270] display-free controls for the advisory change-impact
#   index: manifest validation, pilot lookups, paired-update triggering,
#   generated-doc drift and CLI JSON/human output.
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import textwrap
import unittest

import change_impact
import gate_manifest


ROOT = Path(__file__).resolve().parents[1]


class ChangeImpactTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = change_impact.load_manifest()
        cls.gates = gate_manifest.load()
        cls.profiles = change_impact.load_profiles()

    def test_real_manifest_validates_and_docs_are_current(self):
        ids = [entry["id"] for entry in self.manifest["entries"]]
        self.assertEqual(ids, ["renderer-schema", "shader-inventory",
                               "tool-registry"])
        self.assertEqual(change_impact.validate(self.manifest), [])
        rendered = change_impact.render_markdown(
            self.manifest, self.gates, self.profiles)
        doc = (ROOT / "docs/change_impact_index.md").read_text(
            encoding="utf-8")
        self.assertEqual(doc, rendered)
        self.assertIn("generated from change_impact.toml", doc)
        self.assertIn("Advisory pilot index", doc)
        self.assertIn("Total: 3 impact entries.", doc)
        output = io.StringIO()
        with redirect_stdout(output):
            code = change_impact.main(["--check"])
        self.assertEqual(code, 0)
        self.assertIn("CHANGE_IMPACT: PASS", output.getvalue())

    def test_pilot_lookups_resolve_metadata_and_paired_updates(self):
        shader = change_impact.query(
            self.manifest, ["resources/shader/gfx_ssr.frag"],
            gate_data=self.gates, profiles_data=self.profiles)
        self.assertEqual(shader["matched_count"], 1)
        item = shader["matched"][0]
        self.assertEqual(item["id"], "shader-inventory")
        self.assertEqual(item["tool"], "shader-inventory")
        self.assertEqual(item["producer"], "scripts/gen_shader_inventory.py")
        self.assertEqual(item["outputs"], ["docs/gfx_shader_inventory.md"])
        self.assertIn("--write", item["regen"])
        self.assertIn("make shader-inventory-check", item["checks"])
        self.assertIn("scripts/test_shader_inventory.py", item["tests"])
        self.assertEqual(item["gates"], ["shader-inventory"])
        self.assertEqual(item["gate_capabilities"], [])
        self.assertEqual(item["profiles"], ["core", "default", "development"])
        self.assertEqual(item["profile_capabilities"], ["runtime-core"])
        self.assertEqual(len(item["paired"]), 1)
        self.assertIn("license/provenance.json",
                      item["paired"][0]["requires"])
        self.assertIn("make provenance-check",
                      item["paired"][0]["commands"])
        self.assertTrue(any("advisory mapping only" in caution
                            for caution in shader["cautions"]))
        schema = change_impact.query(
            self.manifest, ["src/renderer/gfx/schema.c"],
            gate_data=self.gates, profiles_data=self.profiles)
        item = schema["matched"][0]
        self.assertEqual(item["id"], "renderer-schema")
        self.assertIn("scripts/test_material_schema_contract.py",
                      item["tests"])
        self.assertEqual(
            item["gates"],
            ["gfx-preset-external", "preset-overwrite",
             "gfx-feature-editor-map"])
        self.assertEqual(item["profiles"], ["core", "default", "development"])
        self.assertEqual(item["profile_capabilities"], ["runtime-core"])
        self.assertEqual(len(item["paired"]), 1)
        self.assertIn("docs/presets.md", item["paired"][0]["requires"])
        tooling = change_impact.query(
            self.manifest, ["tools.toml"],
            gate_data=self.gates, profiles_data=self.profiles)
        item = tooling["matched"][0]
        self.assertEqual(item["id"], "tool-registry")
        self.assertEqual(item["tool"], "tool-index")
        self.assertEqual(item["outputs"], ["docs/tools.md"])
        self.assertEqual(item["gates"], ["tools-check"])
        self.assertEqual(item["profiles"], [])
        self.assertEqual(item["profile_capabilities"], [])
        self.assertEqual(len(item["paired"]), 1)
        self.assertIn("python3 scripts/tool_index.py --write",
                      item["paired"][0]["commands"])

    def test_gate_capabilities_resolve_from_manifest(self):
        gate_data = {"gates": [{
            "name": "demo", "script": "demo.py", "args": [],
            "tiers": ("quick",), "group": "tooling", "cache": "content",
            "timeout": 10, "retries": 0, "solo": False,
            "description": "", "superseded_by": "", "inputs": [],
            "mode": "required", "requires": ["display"],
            "required_for": [],
        }]}
        manifest = {"entries": [{
            "id": "demo", "purpose": "demo",
            "paths": ["scripts/tool_index.py"], "tool": "", "producer": "",
            "regen": "", "outputs": [], "checks": ["true"], "tests": [],
            "gates": ["demo"], "paired": [],
        }]}
        result = change_impact.query(
            manifest, ["scripts/tool_index.py"], gate_data=gate_data,
            profiles_data=self.profiles)
        item = result["matched"][0]
        self.assertEqual(item["gate_capabilities"], ["display"])
        self.assertEqual(item["gate_details"][0]["requires"], ["display"])

    def test_paired_updates_trigger_only_on_matching_paths(self):
        generated = change_impact.query(
            self.manifest, ["docs/gfx_shader_inventory.md"],
            gate_data=self.gates, profiles_data=self.profiles)
        item = generated["matched"][0]
        self.assertEqual(item["id"], "shader-inventory")
        self.assertEqual(item["paired"], [])
        gate_change = change_impact.query(
            self.manifest, ["gates.toml"],
            gate_data=self.gates, profiles_data=self.profiles)
        item = gate_change["matched"][0]
        self.assertEqual(item["id"], "tool-registry")
        self.assertEqual(len(item["paired"]), 1)
        self.assertIn("make tools-check", item["paired"][0]["commands"])
        combined = change_impact.query(
            self.manifest, ["resources/shader/gfx_ssr.frag", "tools.toml"],
            gate_data=self.gates, profiles_data=self.profiles)
        self.assertEqual([entry["id"] for entry in combined["matched"]],
                         ["shader-inventory", "tool-registry"])
        none = change_impact.query(
            self.manifest, ["docs/README.md"],
            gate_data=self.gates, profiles_data=self.profiles)
        self.assertEqual(none["matched_count"], 0)
        self.assertTrue(any("pilot index is partial" in caution
                            for caution in none["cautions"]))

    def test_validation_rejects_bad_entries(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "change_impact.toml"
            path.write_text(textwrap.dedent("""\
                schema_version = 1

                [impact.bad]
                purpose = "bad"
                paths = ["missing/**"]
                tool = "missing-tool"
                producer = "scripts/missing.py"
                regen = "echo"
                outputs = ["docs/missing.md"]
                checks = []
                tests = ["scripts/not-a-test.txt"]
                gates = ["missing-gate"]

                [[impact.bad.paired]]
                paths = ["../bad"]
                requires = ["docs/missing.md"]
                """), encoding="utf-8")
            manifest = change_impact.load_manifest(path)
            errors = change_impact.validate(manifest)
        joined = "\n".join(errors)
        self.assertIn("path pattern matches no tracked file", joined)
        self.assertIn("producer: file missing", joined)
        self.assertIn("output: file missing", joined)
        self.assertIn("test path must be scripts/test_*.py", joined)
        self.assertIn("unknown gate: missing-gate", joined)
        self.assertIn("unknown tool: missing-tool", joined)
        self.assertIn("invalid path pattern ../bad", joined)

    def test_write_check_drift_and_missing_inputs(self):
        with tempfile.TemporaryDirectory() as temporary:
            doc = Path(temporary) / "change_impact_index.md"
            output = io.StringIO()
            with redirect_stdout(output):
                code = change_impact.main(["--doc", str(doc), "--write"])
            self.assertEqual(code, 0)
            self.assertIn("CHANGE_IMPACT: wrote", output.getvalue())
            self.assertTrue(doc.is_file())
            output = io.StringIO()
            with redirect_stdout(output):
                code = change_impact.main(["--doc", str(doc), "--check"])
            self.assertEqual(code, 0)
            self.assertIn("CHANGE_IMPACT: PASS", output.getvalue())
            doc.write_text(doc.read_text(encoding="utf-8") + "stale\n",
                           encoding="utf-8")
            error = io.StringIO()
            with redirect_stderr(error):
                code = change_impact.main(["--doc", str(doc), "--check"])
            self.assertEqual(code, 1)
            self.assertIn("is stale; run --write", error.getvalue())
            missing = Path(temporary) / "missing-index.md"
            error = io.StringIO()
            with redirect_stderr(error):
                code = change_impact.main(["--doc", str(missing), "--check"])
            self.assertEqual(code, 1)
            self.assertIn("missing", error.getvalue())
            error = io.StringIO()
            with redirect_stderr(error):
                code = change_impact.main([
                    "--manifest", str(Path(temporary) / "missing.toml")])
            self.assertEqual(code, 2)
            self.assertIn("manifest missing", error.getvalue())

    def test_cli_json_human_and_no_match_output(self):
        output = io.StringIO()
        with redirect_stdout(output):
            code = change_impact.main([
                "--files", "src/renderer/gfx/schema.c", "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(output.getvalue())
        self.assertTrue(payload["report_only"])
        self.assertEqual(payload["matched_count"], 1)
        self.assertEqual(payload["context"]["mode"], "files")
        output = io.StringIO()
        with redirect_stdout(output):
            code = change_impact.main([
                "--files", "resources/shader/gfx_ssr.frag"])
        self.assertEqual(code, 0)
        text = output.getvalue()
        self.assertIn("CHANGE_IMPACT: advisory only", text)
        self.assertIn("matched    1 of 3 impact entries", text)
        self.assertIn("shader-inventory: matched resources/shader/gfx_ssr.frag",
                      text)
        self.assertIn("producer scripts/gen_shader_inventory.py", text)
        self.assertIn("caution: advisory mapping only", text)
        output = io.StringIO()
        with redirect_stdout(output):
            code = change_impact.main(["--files", "docs/README.md"])
        self.assertEqual(code, 0)
        text = output.getvalue()
        self.assertIn("matched    0 of 3 impact entries", text)
        self.assertIn("no indexed impact entry matched", text)

    def test_makefile_docs_and_manifest_contracts(self):
        makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
        self.assertRegex(
            makefile,
            r"(?m)^change-impact:\n\t@python3 scripts/change_impact\.py ")
        self.assertRegex(
            makefile,
            r"(?m)^change-impact-check:\n\t@echo .*\n\tpython3 -m unittest "
            r"discover -s scripts -p test_change_impact\.py\n"
            r"\tpython3 scripts/change_impact\.py --check\n")
        pipeline = (ROOT / "docs/check_pipeline.md").read_text(
            encoding="utf-8")
        for token in ("Change-impact index", "change_impact.py",
                      "change-impact-check", "change_impact.toml",
                      "change-impact-index"):
            self.assertIn(token, pipeline)
        self.assertIn("change_impact.py",
                      (ROOT / "scripts/README.md").read_text(
                          encoding="utf-8"))
        self.assertIn("change-impact", (ROOT / "AGENTS.md").read_text(
            encoding="utf-8"))
        self.assertIn("change_impact_index.md",
                      (ROOT / "docs/README.md").read_text(encoding="utf-8"))
        self.assertIn("change_impact_index.md",
                      (ROOT / "docs/feature_owner_index.md").read_text(
                          encoding="utf-8"))
        self.assertIn("test_change_impact.py",
                      (ROOT / "scripts/fixtures/check_cpu_tests.txt").read_text(
                          encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
