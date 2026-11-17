#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I070 tool-registry controls: curated entries, path/doc/gate validation,
#   search, strict gate-script coverage and generated-index drift.
"""Unit tests for scripts/tool_index.py."""

import json
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

import gate_manifest
import tool_index


class ToolIndexTests(unittest.TestCase):
    def setUp(self):
        self.manifest = gate_manifest.load()

    def test_real_manifest_validates(self):
        tools = tool_index.load_tools()
        self.assertGreaterEqual(len(tools), 15)
        self.assertEqual(tool_index.validate(tools, self.manifest), [])
        self.assertIn("symbol-census", tools)
        self.assertIn("tools-check", {
            gate["name"] for gate in self.manifest["gates"]})

    def test_markdown_is_deterministic_and_links_docs(self):
        tools = tool_index.load_tools()
        first = tool_index.render_markdown(tools)
        second = tool_index.render_markdown(tools)
        self.assertEqual(first, second)
        self.assertIn("# gX tools", first)
        self.assertIn("`symbol-census`", first)
        self.assertIn("[certification.md](certification.md)", first)
        self.assertIn("Total: %d tools." % len(tools), first)

    def test_search_and_kind_filters(self):
        tools = tool_index.load_tools()
        self.assertEqual(list(tool_index.search_tools(tools, "symbol")),
                         ["symbol-census"])
        evidence = tool_index.search_tools(tools, "", "evidence")
        self.assertIn("certify", evidence)
        self.assertIn("evidence-capture", evidence)
        self.assertNotIn("symbol-census", evidence)

    def test_cli_check_and_json(self):
        check = subprocess.run(
            [sys.executable, str(tool_index.__file__), "--check"],
            cwd=tool_index.ROOT, text=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT)
        self.assertEqual(check.returncode, 0, check.stdout)
        self.assertIn("TOOL_INDEX: PASS", check.stdout)
        query = subprocess.run(
            [sys.executable, str(tool_index.__file__), "--json",
             "--search", "symbol"],
            cwd=tool_index.ROOT, text=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT)
        self.assertEqual(query.returncode, 0, query.stdout)
        data = json.loads(query.stdout)
        self.assertEqual(list(data["tools"]), ["symbol-census"])

    def write_tool(self, root, body):
        path = Path(root) / "tools.toml"
        path.write_text(textwrap.dedent("""\
            schema_version = 1

            [tool.demo]
            """) + body, encoding="utf-8")
        return path

    def test_unknown_gate_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = self.write_tool(temporary, '''\
path = "scripts/tool_index.py"
purpose = "demo"
kind = "analysis"
gate = "not-a-gate"
docs = ["docs/README.md"]
status = "stable"
owner = "tooling"
''')
            tools = tool_index.load_tools(path)
            errors = tool_index.validate(tools, self.manifest)
            self.assertTrue(any("unknown gate" in error for error in errors))

    def test_missing_path_and_doc_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = self.write_tool(temporary, '''\
path = "scripts/missing.py"
purpose = "demo"
kind = "analysis"
gate = ""
docs = ["docs/missing.md"]
status = "stable"
owner = "tooling"
''')
            tools = tool_index.load_tools(path)
            errors = tool_index.validate(tools, self.manifest)
            self.assertTrue(any("path missing" in error for error in errors))
            self.assertTrue(any("docs missing" in error for error in errors))

    def test_duplicate_path_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "tools.toml"
            path.write_text(textwrap.dedent('''\
                schema_version = 1

                [tool.a]
                path = "scripts/tool_index.py"
                purpose = "a"
                kind = "analysis"
                gate = ""
                docs = ["docs/README.md"]
                status = "stable"
                owner = "tooling"

                [tool.b]
                path = "scripts/tool_index.py"
                purpose = "b"
                kind = "analysis"
                gate = ""
                docs = ["docs/README.md"]
                status = "stable"
                owner = "tooling"
                '''), encoding="utf-8")
            tools = tool_index.load_tools(path)
            errors = tool_index.validate(tools, self.manifest)
            self.assertTrue(any("duplicate path" in error for error in errors))

    def test_strict_reports_unregistered_gate_script(self):
        tools = {"demo": {
            "name": "demo", "path": "scripts/tool_index.py",
            "purpose": "demo", "kind": "analysis", "gate": "",
            "docs": ["docs/README.md"], "status": "stable",
            "owner": "tooling", "ideas": [],
        }}
        manifest = {"gates": [{"name": "missing", "script": "missing.py"}]}
        errors = tool_index.validate(tools, manifest, strict=True)
        self.assertTrue(any("gate script unregistered" in error
                            for error in errors), errors)


if __name__ == "__main__":
    unittest.main()
