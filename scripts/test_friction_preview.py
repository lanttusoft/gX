#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

# [ai: idea=GX-I270] display-free controls for the build-free changed-plan
#   context and local capability preview.
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace

import env_preview
import gate_capabilities
import gate_manifest
import gates


ROOT = Path(__file__).resolve().parents[1]


def fake_probes(available):
    return {
        name: (lambda name=name: (name in available, "fake " + name))
        for name in gate_capabilities.describe()
    }


def small_manifest():
    return {
        "path": Path("gates.toml"),
        "gates": [
            {
                "name": "display-required", "script": "x.py", "args": [],
                "tiers": ("quick",), "group": "render", "cache": "content",
                "timeout": 10, "retries": 0, "solo": False,
                "description": "", "superseded_by": "",
                "inputs": ["src/renderer/"], "mode": "required",
                "requires": ["display"], "required_for": [],
            },
            {
                "name": "display-release", "script": "y.py", "args": [],
                "tiers": ("quick",), "group": "render", "cache": "content",
                "timeout": 10, "retries": 0, "solo": False,
                "description": "", "superseded_by": "",
                "inputs": ["src/renderer/"], "mode": "capability",
                "requires": ["display"], "required_for": ["release"],
            },
            {
                "name": "display-opt-in", "script": "z.py", "args": [],
                "tiers": ("quick",), "group": "render", "cache": "content",
                "timeout": 10, "retries": 0, "solo": False,
                "description": "", "superseded_by": "",
                "inputs": ["src/renderer/"], "mode": "opt-in",
                "requires": ["display"], "required_for": [],
            },
            {
                "name": "compiler-release", "script": "w.py", "args": [],
                "tiers": ("quick",), "group": "tooling", "cache": "content",
                "timeout": 10, "retries": 0, "solo": False,
                "description": "", "superseded_by": "",
                "inputs": ["docs/"], "mode": "release-only",
                "requires": ["compiler"], "required_for": [],
            },
            {
                "name": "plain", "script": "p.py", "args": [],
                "tiers": ("quick",), "group": "tooling", "cache": "content",
                "timeout": 10, "retries": 0, "solo": False,
                "description": "", "superseded_by": "",
                "inputs": ["docs/"], "mode": "required",
                "requires": [], "required_for": [],
            },
        ],
        "groups": {"render": {"inputs": []}, "tooling": {"inputs": []}},
        "shared": ["gates.toml"],
        "defaults": {"build_inputs": ["CMakeLists.txt"]},
    }


class FrictionPreviewTests(unittest.TestCase):
    def test_changed_context_reports_base_paths_and_untracked_policy(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            def git(*arguments):
                subprocess.run(["git", "-C", str(root), *arguments],
                               check=True, capture_output=True, text=True)
            git("init", "-q")
            git("config", "user.email", "test@example.com")
            git("config", "user.name", "gX test")
            git("config", "commit.gpgsign", "false")
            (root / "a.txt").write_text("base\n", encoding="utf-8")
            git("add", "a.txt")
            git("commit", "-qm", "base")
            base = subprocess.check_output(
                ["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()
            (root / "a.txt").write_text("changed\n", encoding="utf-8")
            git("add", "a.txt")
            git("commit", "-qm", "change")
            (root / "new.txt").write_text("untracked\n", encoding="utf-8")
            head_only = gate_manifest.changed_context(
                "HEAD", include_untracked=False, root=root)
            self.assertTrue(head_only["scope_only"])
            self.assertEqual(head_only["head"], head_only["base"])
            self.assertEqual(head_only["paths"], [])
            with_base = gate_manifest.changed_context(
                base, include_untracked=True, root=root)
            self.assertFalse(with_base["scope_only"])
            self.assertEqual(with_base["base"], base)
            self.assertEqual(with_base["paths"], ["a.txt", "new.txt"])
            without_untracked = gate_manifest.changed_paths(
                base, include_untracked=False, root=root)
            self.assertEqual(without_untracked, ["a.txt"])

    def test_plan_input_context_and_head_note(self):
        arguments = SimpleNamespace(
            files=None, changed="HEAD", no_untracked=True)
        original = gate_manifest.changed_context
        gate_manifest.changed_context = lambda *a, **k: {
            "reference": "HEAD", "head": "a" * 40, "base": "b" * 40,
            "scope_only": True, "include_untracked": False,
            "paths": ["src/renderer/gfx/draw.c"]}
        try:
            changed, context = gates.plan_input(arguments)
        finally:
            gate_manifest.changed_context = original
        self.assertEqual(changed, ["src/renderer/gfx/draw.c"])
        self.assertEqual(context["mode"], "changed")
        self.assertEqual(context["untracked_policy"], "excluded")
        self.assertIn("HEAD compares staged/worktree", context["note"])
        files_args = SimpleNamespace(
            files="src/a.c, docs/b.md", changed=None, no_untracked=False)
        changed, context = gates.plan_input(files_args)
        self.assertEqual(changed, ["src/a.c", "docs/b.md"])
        self.assertEqual(context["mode"], "files")
        self.assertEqual(context["path_count"], 2)
        with self.assertRaisesRegex(RuntimeError, "either --files or --changed"):
            gates.plan_input(SimpleNamespace(
                files="a", changed="HEAD", no_untracked=True))

    def test_command_plan_json_and_human_context(self):
        manifest = small_manifest()
        args = SimpleNamespace(
            tier="quick", json=True, changed="HEAD", files=None,
            no_untracked=True)
        original = gates.plan_input
        gates.plan_input = lambda path: (
            ["src/renderer/a.c"], {
                "mode": "changed", "reference": "HEAD",
                "head": "a" * 40, "base": "b" * 40, "path_count": 1,
                "paths": ["src/renderer/a.c"], "untracked_policy": "excluded",
                "note": "HEAD compares staged/worktree changes only"})
        try:
            output = io.StringIO()
            with redirect_stdout(output):
                code = gates.command_plan(manifest, args)
            payload = json.loads(output.getvalue())
            self.assertEqual(code, 0)
            self.assertEqual(payload["context"]["selected_count"], 3)
            self.assertEqual(payload["context"]["requires"], ["display"])
            self.assertEqual(payload["context"]["untracked_policy"], "excluded")
            args.json = False
            output = io.StringIO()
            with redirect_stdout(output):
                code = gates.command_plan(manifest, args)
            human = output.getvalue()
            self.assertEqual(code, 0)
            self.assertIn("GATES: context tier=quick mode=changed", human)
            self.assertIn("untracked=excluded", human)
            self.assertIn("GATES: note: HEAD compares", human)
            gates.plan_input = lambda path: ([], {
                "mode": "changed", "reference": "HEAD",
                "head": "a" * 40, "base": "a" * 40, "path_count": 0,
                "paths": [], "untracked_policy": "excluded"})
            output = io.StringIO()
            with redirect_stdout(output):
                gates.command_plan(manifest, args)
            self.assertIn("GATES: no affected gates", output.getvalue())
            self.assertIn("reason=no changed paths", output.getvalue())
        finally:
            gates.plan_input = original

    def test_env_preview_status_and_report(self):
        manifest = small_manifest()
        report = env_preview.build_report(
            manifest, probes=fake_probes({"compiler"}), context="local")
        self.assertEqual(report["status_counts"],
                         {"PASS": 1, "SKIP": 3, "BLOCKED": 1})
        rows = {row["capability"]: row for row in report["requirements"]}
        self.assertEqual(rows["display"]["gate_count"], 3)
        self.assertEqual(rows["display"]["blocked_count"], 1)
        self.assertEqual(rows["display"]["skip_count"], 2)
        self.assertEqual(rows["compiler"]["skip_count"], 1)
        release = env_preview.build_report(
            manifest, probes=fake_probes({"compiler"}), context="release")
        self.assertEqual(release["status_counts"],
                         {"PASS": 2, "SKIP": 1, "BLOCKED": 2})
        text = env_preview.format_report(report)
        self.assertIn("ENV_PREVIEW: context=local", text)
        self.assertIn("local gate preview: PASS=1 SKIP=3 BLOCKED=1", text)
        self.assertIn("skip semantics:", text)

    def test_env_preview_cli_json_and_missing_manifest(self):
        manifest = small_manifest()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "gates.toml"
            path.write_text("", encoding="utf-8")
            original_load = env_preview.gate_manifest.load
            original_report = env_preview.build_report
            env_preview.gate_manifest.load = lambda value: manifest
            env_preview.build_report = lambda value, context="local": {
                "schema": 1, "context": context, "manifest": "gates.toml",
                "gate_count": 0, "capabilities": [], "requirements": [],
                "status_counts": {"PASS": 0, "SKIP": 0, "BLOCKED": 0},
                "skip_semantics": "demo", "report_only": True}
            try:
                output = io.StringIO()
                with redirect_stdout(output):
                    code = env_preview.main(["--manifest", str(path), "--json"])
                self.assertEqual(code, 0)
                self.assertEqual(json.loads(output.getvalue())["schema"], 1)
                output = io.StringIO()
                with redirect_stdout(output):
                    code = env_preview.main(["--manifest", str(path)])
                self.assertEqual(code, 0)
                self.assertIn("ENV_PREVIEW: context=local", output.getvalue())
            finally:
                env_preview.gate_manifest.load = original_load
                env_preview.build_report = original_report
        output = io.StringIO()
        with redirect_stdout(output):
            code = env_preview.main(["--manifest",
                                     "/tmp/opencode/definitely-missing.toml"])
        self.assertEqual(code, 2)

    def test_cpu_manifest_and_preview_targets(self):
        makefile = (ROOT / "Makefile").read_text()
        self.assertIn("test_friction_preview.py",
                      (ROOT / "scripts/fixtures/check_cpu_tests.txt").read_text())
        self.assertRegex(
            makefile,
            r"(?m)^plan-changed:\n\t@?python3 scripts/gates\.py plan ")
        self.assertNotRegex(makefile, r"(?m)^plan-changed:[^\n]+\n")
        self.assertRegex(
            makefile,
            r"(?m)^env-preview:\n\t@?python3 scripts/env_preview\.py ")
        pipeline = (ROOT / "docs/check_pipeline.md").read_text()
        for token in ("plan-changed", "env-preview", "32-gate"):
            self.assertIn(token, pipeline)
        self.assertNotIn("30-gate", pipeline)
        agents = (ROOT / "AGENTS.md").read_text()
        self.assertIn("Agent quick contract", agents)
        contributing = (ROOT / "CONTRIBUTING.md").read_text()
        self.assertIn("//[ai: ...]", contributing)


if __name__ == "__main__":
    unittest.main()
