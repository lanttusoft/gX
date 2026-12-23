#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#opencode: gate manifest contract tests — completeness, tiers, group inputs,
#   shared harness invalidation and unmapped build inputs.

import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import gate_manifest
import gates


#ai: GX-I199 — changed selection must resolve a real base and preserve
#   staged/worktree/untracked identity, including reversals and renames.
class ChangedPathTests(unittest.TestCase):
    def git(self, root, *arguments):
        result = subprocess.run(
            ["git", "-C", str(root), *arguments],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if result.returncode != 0:
            raise AssertionError(result.stderr or result.stdout)
        return result.stdout

    def repo(self, directory):
        root = Path(directory)
        self.git(root, "init", "-q")
        self.git(root, "config", "user.email", "test@example.com")
        self.git(root, "config", "user.name", "gX test")
        self.git(root, "config", "commit.gpgsign", "false")
        self.git(root, "config", "tag.gpgsign", "false")
        (root / "a.txt").write_text("base\n", encoding="utf-8")
        (root / "b.txt").write_text("base\n", encoding="utf-8")
        self.git(root, "add", "a.txt", "b.txt")
        self.git(root, "commit", "-q", "-m", "base")
        return root

    def test_untracked_is_opt_in_and_staged_worktree_union(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.repo(directory)
            (root / "a.txt").write_text("worktree\n", encoding="utf-8")
            (root / "b.txt").write_text("staged\n", encoding="utf-8")
            self.git(root, "add", "b.txt")
            (root / "new file.txt").write_text("untracked\n", encoding="utf-8")
            tracked = gate_manifest.changed_paths(
                "HEAD", include_untracked=False, root=root)
            self.assertIn("a.txt", tracked)
            self.assertIn("b.txt", tracked)
            self.assertNotIn("new file.txt", tracked)
            all_paths = gate_manifest.changed_paths("HEAD", root=root)
            self.assertIn("new file.txt", all_paths)

    def test_staged_reversal_is_not_lost(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.repo(directory)
            (root / "a.txt").write_text("staged\n", encoding="utf-8")
            self.git(root, "add", "a.txt")
            (root / "a.txt").write_text("base\n", encoding="utf-8")
            paths = gate_manifest.changed_paths(
                "HEAD", include_untracked=False, root=root)
            self.assertIn("a.txt", paths)

    def test_rename_reports_both_sides(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.repo(directory)
            self.git(root, "mv", "a.txt", "renamed.txt")
            paths = gate_manifest.changed_paths(
                "HEAD", include_untracked=False, root=root)
            self.assertIn("a.txt", paths)
            self.assertIn("renamed.txt", paths)

    def test_invalid_ref_is_fatal(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.repo(directory)
            with self.assertRaises(RuntimeError):
                gate_manifest.changed_paths(
                    "not-a-real-ref", root=root)


class ManifestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = gate_manifest.load()
        if cls.manifest is None:
            raise AssertionError("gates.toml is missing")

    def test_manifest_is_complete(self):
        gates = self.manifest["gates"]
        self.assertGreaterEqual(len(gates), 70)
        names = [gate["name"] for gate in gates]
        self.assertEqual(len(names), len(set(names)))
        for gate in gates:
            self.assertTrue((gate_manifest.ROOT / "scripts" /
                             gate["script"]).is_file(), gate["name"])
            self.assertIn(gate["group"], self.manifest["groups"])
            self.assertTrue(gate["tiers"])
            self.assertIn(gate["cache"], gate_manifest.CACHE_POLICIES)
        for group_name, group in self.manifest["groups"].items():
            for pattern in group["inputs"]:
                if pattern.endswith("/"):
                    self.assertTrue(
                        (gate_manifest.ROOT / pattern[:-1]).is_dir(),
                        f"{group_name}: {pattern}")
        for path in self.manifest["shared"]:
            self.assertTrue((gate_manifest.ROOT / path).is_file(), path)

    def test_solo_gates_are_declared(self):
        solo = {gate["name"] for gate in self.manifest["gates"]
                if gate.get("solo")}
        self.assertTrue(
            {"horizon", "transparent-shadow", "shadow-admission",
             "layered-shadows"} <= solo)

    def test_audit_summary_honors_solo_metadata(self):
        source = (gate_manifest.ROOT / "scripts" /
                  "audit_summary.py").read_text()
        for token in ('META[gate[0]].get("solo"',
                      "solo gate(s) run sequentially",
                      '"solo-failure"', '"solo_gates"'):
            self.assertIn(token, source)

    def test_declared_inputs_match_tracked_paths(self):
        tracked = subprocess.check_output(
            ["git", "ls-files"], cwd=gate_manifest.ROOT, text=True).splitlines()
        patterns = set()
        for gate in self.manifest["gates"]:
            patterns.update(gate["inputs"])
        for group in self.manifest["groups"].values():
            patterns.update(group["inputs"])
        patterns.update(self.manifest["shared"])
        patterns.update(self.manifest["defaults"].get("build_inputs", []))
        missing = sorted(
            pattern for pattern in patterns
            if not any(gate_manifest.path_matches(path, pattern)
                       for path in tracked))
        self.assertEqual(missing, [])

    def test_tiers(self):
        quick = gate_manifest.select_tier(self.manifest, "quick")
        full = gate_manifest.select_tier(self.manifest, "full")
        compute = gate_manifest.select_tier(self.manifest, "compute")
        self.assertTrue(all("quick" in gate["tiers"] for gate in quick))
        self.assertTrue(all("quick" in gate["tiers"]
                            or "full" in gate["tiers"] for gate in full))
        self.assertTrue(all("compute" in gate["tiers"] for gate in compute))
        self.assertGreaterEqual(len(full), len(quick))

    def test_full_skips_superseded_quick(self):
        quick = {gate["name"] for gate in gate_manifest.select_tier(
            self.manifest, "quick")}
        full = {gate["name"] for gate in gate_manifest.select_tier(
            self.manifest, "full")}
        for name in ("matrix-quick", "gui-quick", "gui-layout-quick"):
            self.assertIn(name, quick)
            self.assertNotIn(name, full)
        self.assertIn("matrix", full)
        self.assertIn("gui-matrix", full)
        self.assertIn("gui-layout", full)
        tooling = {gate["name"] for gate in gate_manifest.select_tier(
            self.manifest, "tooling")}
        self.assertIn("cache", tooling)
        self.assertNotIn("cache", full)

    def test_path_matching(self):
        self.assertTrue(gate_manifest.path_matches("src/renderer/water.c",
                                                   "src/renderer/"))
        self.assertTrue(gate_manifest.path_matches("src/renderer/water.c",
                                                   "src/**/*.c"))
        self.assertTrue(gate_manifest.path_matches("scripts/gates.py",
                                                   "scripts/gates.py"))
        self.assertFalse(gate_manifest.path_matches("docs/README.md",
                                                    "src/renderer/"))

    def test_render_change_selects_render_gates(self):
        selected = gate_manifest.plan(
            self.manifest, "full", ["src/renderer/water.c"])
        names = {item["gate"] for item in selected}
        self.assertIn("water", names)
        self.assertNotIn("gui-layout-quick", names)

    def test_gui_change_selects_gui_gates(self):
        selected = gate_manifest.plan(
            self.manifest, "quick", ["src/gui/widget.c"])
        names = {item["gate"] for item in selected}
        self.assertIn("gui-layout-quick", names)
        self.assertNotIn("water", names)

    def test_shared_change_selects_all(self):
        selected = gate_manifest.plan(
            self.manifest, "quick", ["gates.toml"])
        names = {item["gate"] for item in selected}
        quick = {gate["name"] for gate in gate_manifest.select_tier(
            self.manifest, "quick")}
        self.assertEqual(names, quick)
        self.assertTrue(all("shared harness" in item["reason"]
                            for item in selected))

    def test_unmapped_build_input_selects_all(self):
        selected = gate_manifest.plan(
            self.manifest, "quick", ["CMakeLists.txt"])
        names = {item["gate"] for item in selected}
        quick = {gate["name"] for gate in gate_manifest.select_tier(
            self.manifest, "quick")}
        self.assertEqual(names, quick)
        self.assertTrue(all("unmapped build input" in item["reason"]
                            for item in selected))

    def test_docs_change_selects_none(self):
        self.assertEqual(gate_manifest.plan(
            self.manifest, "quick", ["docs/README.md"]), [])

    def test_build_wrapper_selects_all(self):
        selected = gate_manifest.plan(
            self.manifest, "quick", ["build.sh"])
        names = {item["gate"] for item in selected}
        quick = {gate["name"] for gate in gate_manifest.select_tier(
            self.manifest, "quick")}
        self.assertEqual(names, quick)
        self.assertTrue(all("unmapped build input" in item["reason"]
                            for item in selected))

    def test_cache_inputs_include_shared_group_and_script(self):
        gate = next(item for item in self.manifest["gates"]
                    if item["name"] == "water")
        inputs = gate_manifest.gate_cache_inputs(self.manifest, gate)
        self.assertIn("gates.toml", inputs)
        self.assertIn("plans.toml", inputs)
        self.assertIn("scripts/gfx_water_check.py", inputs)
        for pattern in gate["inputs"]:
            self.assertIn(pattern, inputs)
        for pattern in self.manifest["groups"][gate["group"]]["inputs"]:
            self.assertIn(pattern, inputs)
        self.assertEqual(len(inputs), len(set(inputs)))

    def test_explain(self):
        gate = gate_manifest.explain(self.manifest, "water")
        self.assertIsNotNone(gate)
        self.assertEqual(gate["command"][0], "python3")
        self.assertIn("scripts/gfx_water_check.py", gate["inputs"])

    def test_as_tuples(self):
        tuples = gate_manifest.as_tuples(self.manifest)
        self.assertEqual(len(tuples), len(self.manifest["gates"]))
        self.assertEqual(len(tuples[0]), 5)


#ai: GX-I071 capability/requirement metadata is additive manifest data.
class CapabilityManifestTests(unittest.TestCase):
    def load(self, extra=""):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "gates.toml"
            path.write_text(textwrap.dedent(f'''\
                [defaults]
                timeout = 30

                [groups.content]
                inputs = ["docs/"]

                [gate.demo]
                script = "certify.py"
                args = []
                tier = "full"
                group = "content"
                {extra}
                '''), encoding="utf-8")
            return gate_manifest.load(path)

    def test_mode_and_capabilities_are_loaded(self):
        manifest = self.load(
            'mode = "capability"\n'
            'requires = ["display"]\n'
            'required_for = ["release"]\n')
        gate = manifest["gates"][0]
        self.assertEqual(gate["mode"], "capability")
        self.assertEqual(gate["requires"], ["display"])
        self.assertEqual(gate["required_for"], ["release"])

    def test_unknown_capability_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "unknown capability"):
            self.load('requires = ["not-a-probe"]\n')

    def test_unknown_mode_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "unknown mode"):
            self.load('mode = "sometimes"\n')

    def test_unknown_context_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "unknown context"):
            self.load('required_for = ["production"]\n')


#ai: M1 — an alternate manifest must reach the runner, not just the planner.
class ManifestCliTests(unittest.TestCase):
    def manifest(self, directory):
        path = Path(directory) / "alternate.toml"
        path.write_text(
            '[defaults]\ntimeout = 30\n\n'
            '[groups.content]\ninputs = ["docs/"]\n\n'
            '[gate.matrix]\n'
            'script = "gates.py"\n'
            'args = ["explain", "definitely-not-a-gate"]\n'
            'tier = "full"\n'
            'group = "content"\n',
            encoding="utf-8")
        return path

    def test_run_passes_manifest_to_summary(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = self.manifest(temporary)
            manifest = gate_manifest.load(path)
            arguments = SimpleNamespace(
                tier="all", files=None, changed=None, jobs=1,
                no_cache=True, evidence=None, manifest=str(path),
                context="local")
            with mock.patch.object(gates.subprocess, "call",
                                   return_value=0) as call:
                self.assertEqual(gates.command_run(manifest, arguments), 0)
            command = call.call_args.args[0]
            self.assertIn("--manifest", command)
            self.assertEqual(command[command.index("--manifest") + 1],
                             str(path.resolve()))
            self.assertIn("--context", command)
            self.assertEqual(command[command.index("--context") + 1], "local")

    def test_run_executes_the_alternate_manifest_script(self):
        binary = gate_manifest.ROOT / "build" / "gX_build"
        if not binary.is_file():
            self.skipTest("engine binary is required for the CLI fixture")
        with tempfile.TemporaryDirectory() as temporary:
            path = self.manifest(temporary)
            result = subprocess.run(
                [sys.executable,
                 str(gate_manifest.ROOT / "scripts" / "gates.py"),
                 "--manifest", str(path), "run", "--tier", "all",
                 "--no-cache"],
                cwd=gate_manifest.ROOT, text=True,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                timeout=60)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("unknown gate definitely-not-a-gate", result.stdout)
        self.assertIn("AUDIT_SUMMARY: FAIL", result.stdout)


if __name__ == "__main__":
    unittest.main()
