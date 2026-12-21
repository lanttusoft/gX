#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

# [ai: idea=GX-I271] display-free controls for report-only verification advice:
#   surface classification, stage decisions, capability/context cautions,
#   progressive commands and CLI JSON/human output.
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest

import verify_advice


ROOT = Path(__file__).resolve().parents[1]


def fixture_manifest():
    def gate(name, group, inputs, requires=()):
        return {
            "name": name, "script": name + "_check.py", "args": [],
            "tiers": ("quick",), "group": group, "cache": "content",
            "timeout": 10, "retries": 0, "solo": False,
            "description": "", "superseded_by": "",
            "inputs": list(inputs), "mode": "required",
            "requires": list(requires), "required_for": [],
        }
    return {
        "path": Path("gates.toml"),
        "gates": [
            gate("render", "render", ["src/renderer/"], ["display"]),
            gate("scripts", "tooling", ["scripts/"]),
            gate("common", "tooling", ["src/common/"], ["compiler"]),
        ],
        "groups": {"render": {"inputs": []}, "tooling": {"inputs": []}},
        "shared": ["gates.toml"],
        "defaults": {"build_inputs": ["CMakeLists.txt"]},
    }


def available_caps(**overrides):
    names = ("display", "compiler", "proofs-checkout", "lake")
    caps = {
        name: {"name": name, "available": True, "detail": "available"}
        for name in names
    }
    for name, value in overrides.items():
        caps[name] = {"name": name, "available": value,
                      "detail": "missing" if not value else "available"}
    return caps


def context_for(paths, mode="files", untracked="not-applicable"):
    if mode == "changed":
        return {
            "mode": "changed", "reference": "origin/main",
            "head": "b" * 40, "base": "a" * 40,
            "path_count": len(paths), "paths": list(paths),
            "untracked_policy": untracked,
        }
    if mode == "files":
        return {
            "mode": "files", "files": list(paths),
            "path_count": len(paths),
            "untracked_policy": "not-applicable",
        }
    return {"mode": "tier", "path_count": 0,
            "untracked_policy": "not-applicable"}


def run_advice(paths, stage="commit", capabilities=None, context=None):
    capabilities = available_caps() if capabilities is None else capabilities
    return verify_advice.advise(
        fixture_manifest(), list(paths),
        context or context_for(paths), stage=stage,
        capabilities=capabilities)


class VerifyAdviceTests(unittest.TestCase):
    def test_surface_classification(self):
        self.assertEqual(verify_advice.classify_paths(["docs/README.md"]),
                         ["docs"])
        self.assertEqual(verify_advice.classify_paths(["AGENTS.md"]),
                         ["docs"])
        self.assertEqual(verify_advice.classify_paths(
            ["scripts/test_verify_advice.py"]), ["tests"])
        self.assertEqual(verify_advice.classify_paths(
            ["src/renderer/gfx/schema.c"]),
            ["presets-schema", "renderer-rhi"])
        self.assertEqual(verify_advice.classify_paths(
            ["src/renderer/gfx/taa.c"]), ["renderer-rhi"])
        self.assertEqual(verify_advice.classify_paths(
            ["resources/tools/gfx_editor.json"]),
            ["presets-schema", "resources"])
        self.assertEqual(verify_advice.classify_paths(
            ["resources/shader/gfx_ssr.frag"]),
            ["resources", "shaders"])
        self.assertEqual(verify_advice.classify_paths(["CMakeLists.txt"]),
                         ["build-compiler"])
        self.assertEqual(verify_advice.classify_paths(["gates.toml"]),
                         ["verification-infrastructure"])
        self.assertEqual(verify_advice.classify_paths(["build-mingw.sh"]),
                         ["platform-packaging"])
        self.assertEqual(verify_advice.classify_paths(["license/NOTICE.md"]),
                         ["release-metadata"])
        self.assertEqual(verify_advice.classify_paths(["scripts/foo.py"]),
                         ["scripts"])

    def test_stage_and_surface_decisions(self):
        noop = run_advice([])
        self.assertEqual(noop["decision"], "no-op")
        self.assertEqual(noop["commands"], [])
        docs = run_advice(["docs/README.md"])
        self.assertEqual(docs["decision"], "docs-review")
        self.assertIn("comment_audit_check.py", " ".join(docs["commands"]))
        self.assertTrue(any("docs-only" in item for item in docs["cautions"]))
        tests = run_advice(["scripts/test_verify_advice.py"])
        self.assertEqual(tests["decision"], "focused")
        self.assertIn(
            "python3 -m unittest discover -s scripts -p "
            "test_verify_advice.py", tests["commands"])
        self.assertIn("make check-fast", tests["commands"])
        self.assertIn("make check-fast", tests["escalation"])
        renderer = run_advice(["src/renderer/gfx/taa.c"])
        self.assertEqual(renderer["decision"], "integration")
        self.assertIn("./build.sh", renderer["commands"])
        self.assertIn("./build/gX_build --test-only", renderer["commands"])
        self.assertIn("make check-fast", renderer["commands"])
        self.assertTrue(any("gates.py run --tier quick" in item
                            for item in renderer["commands"]))
        self.assertTrue(any("check-changed is not a cheap preview" in item
                            for item in renderer["cautions"]))
        admission = run_advice(["src/renderer/gfx/taa.c"], stage="push")
        self.assertEqual(admission["decision"], "admission")
        self.assertIn("make check", admission["commands"])
        self.assertFalse(admission["capability_status"]["missing_prerequisites"])
        missing = run_advice(
            ["src/renderer/gfx/taa.c"], stage="push",
            capabilities=available_caps(display=False, **{
                "proofs-checkout": False, "lake": False}))
        self.assertEqual(missing["decision"], "admission")
        self.assertTrue(missing["capability_status"]["blocked"])
        self.assertTrue(missing["capability_status"]["missing_prerequisites"])
        self.assertTrue(any("predicted BLOCKED" in item
                            for item in missing["cautions"]))
        self.assertTrue(any("do not claim make check/check-all" in item
                            for item in missing["cautions"]))
        published = run_advice(["src/renderer/gfx/taa.c"], stage="published")
        self.assertEqual(published["decision"], "full-matrix")
        self.assertIn("make check-all", published["commands"])
        self.assertTrue(any("receipt-check" in item
                            for item in published["commands"]))
        self.assertTrue(any("matrix evidence, not certification" in item
                            for item in published["cautions"]))
        release = run_advice(["src/renderer/gfx/taa.c"], stage="release")
        self.assertEqual(release["decision"], "full-matrix")
        self.assertTrue(any("certification class evidence" in item
                            for item in release["cautions"]))

    def test_context_and_surface_cautions(self):
        shared = run_advice(["gates.toml"])
        self.assertEqual(shared["decision"], "integration")
        self.assertEqual(shared["context"]["expansion"], "shared harness")
        self.assertEqual(shared["selected_count"], 3)
        self.assertIn("make gates-check", shared["commands"])
        self.assertIn("make check-plan-check", shared["commands"])
        self.assertTrue(any("verification infrastructure changed" in item
                            for item in shared["cautions"]))
        self.assertTrue(any("selection expanded conservatively" in item
                            for item in shared["cautions"]))
        context = context_for(["src/renderer/gfx/taa.c"], mode="changed",
                              untracked="excluded")
        context["note"] = "HEAD compares staged/worktree changes only"
        scoped = run_advice(["src/renderer/gfx/taa.c"], context=context)
        self.assertTrue(any("HEAD compares" in item
                            for item in scoped["cautions"]))
        self.assertTrue(any("untracked paths are excluded" in item
                            for item in scoped["cautions"]))
        build = run_advice(["CMakeLists.txt"])
        self.assertEqual(build["decision"], "integration")
        self.assertEqual(build["context"]["expansion"], "unmapped build input")
        self.assertIn("make compiler-check", build["commands"])
        self.assertIn("make clang-check", build["commands"])
        self.assertIn("make check-kernel-cpu", build["commands"])
        self.assertTrue(any("compiler/CMake change" in item
                            for item in build["cautions"]))
        preset = run_advice(["resources/tools/gfx_editor.json"])
        self.assertIn("make provenance-check", preset["commands"])
        self.assertIn("make gfx-preset-external-check", preset["commands"])
        self.assertTrue(any("resource/shader change" in item
                            for item in preset["cautions"]))
        schema = run_advice(["src/renderer/gfx/schema.c"])
        self.assertIn("presets-schema", schema["surfaces"])
        self.assertIn("make gfx-preset-overwrite-check", schema["commands"])

    def test_cli_json_human_and_missing_manifest(self):
        output = io.StringIO()
        with redirect_stdout(output):
            code = verify_advice.main([
                "--files", "docs/README.md", "--stage", "commit", "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(output.getvalue())
        self.assertTrue(payload["report_only"])
        self.assertEqual(payload["decision"], "docs-review")
        output = io.StringIO()
        with redirect_stdout(output):
            code = verify_advice.main(["--files", "docs/README.md"])
        self.assertEqual(code, 0)
        text = output.getvalue()
        self.assertIn("VERIFY_ADVICE: report only", text)
        self.assertIn("decision   docs-review", text)
        error = io.StringIO()
        with redirect_stderr(error):
            code = verify_advice.main([
                "--manifest", "/tmp/opencode/missing-advice-manifest.toml"])
        self.assertEqual(code, 2)
        self.assertIn("manifest missing", error.getvalue())

    def test_makefile_docs_and_manifest_contracts(self):
        makefile = (ROOT / "Makefile").read_text()
        self.assertRegex(
            makefile,
            r"(?m)^verify-advice:\n\t@?python3 scripts/verify_advice\.py ")
        self.assertNotRegex(makefile, r"(?m)^verify-advice:[^\n]+\n")
        pipeline = (ROOT / "docs/check_pipeline.md").read_text()
        for token in ("Verification advice", "verify_advice.py",
                      "VERIFY_ADVICE", "lean-bump-advice"):
            self.assertIn(token, pipeline)
        self.assertIn("verify_advice.py",
                      (ROOT / "scripts/README.md").read_text())
        self.assertIn("verify-advice", (ROOT / "AGENTS.md").read_text())
        self.assertIn("test_verify_advice.py",
                      (ROOT / "scripts/fixtures/check_cpu_tests.txt").read_text())


if __name__ == "__main__":
    unittest.main()
