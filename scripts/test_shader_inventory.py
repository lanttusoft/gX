#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I121 shader-inventory controls — stage/version/include/role parsing,
#   computed workgroups and the committed generated index.

import contextlib
import copy
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import gen_shader_inventory as inventory
import shader_inventory_check as check


class ShaderInventoryTests(unittest.TestCase):
    def test_compute_stage_and_workgroup(self):
        entry = inventory.parse_shader(
            inventory.SHADER_DIR / "light_cull.comp")
        self.assertEqual(entry["stage"], "compute")
        self.assertEqual(entry["version"], "430")
        self.assertEqual(entry["local_size"], [1, 1, 1])
        self.assertTrue(entry["main"])

    def test_compute_glsl_is_classified(self):
        entry = inventory.parse_shader(
            inventory.SHADER_DIR / "gfx_particle_update.glsl")
        self.assertEqual(entry["stage"], "compute (glsl)")
        self.assertEqual(entry["version"], "430")
        self.assertIsNotNone(entry["local_size"])

    def test_families_and_license_references(self):
        self.assertEqual(inventory.family_for("common/noise.glsl"), "common")
        self.assertEqual(inventory.family_for("postprocess/blur.frag"),
                         "postprocess")
        self.assertEqual(inventory.family_for("analog.frag"), "analog")
        self.assertEqual(inventory.family_for("gfx_ssr.frag"), "gfx")
        self.assertEqual(inventory.family_for("vhs_tape.frag"), "analog")
        gtao = inventory.parse_shader(
            inventory.SHADER_DIR / "gfx_gtao.frag")
        self.assertIn("license/three/LICENSE", gtao["license_refs"])
        self.assertFalse(gtao["third_party_review"])

    def test_fragment_include_and_role(self):
        entry = inventory.parse_shader(
            inventory.SHADER_DIR / "vhs_format.frag")
        self.assertEqual(entry["stage"], "fragment (include)")
        self.assertIsNone(entry["version"])
        self.assertIn("VHS format", entry["role"])
        noise = inventory.parse_shader(
            inventory.SHADER_DIR / "common" / "noise.glsl")
        self.assertEqual(noise["stage"], "include")
        self.assertIn("shared noise", noise["role"])

    def test_tracked_corpus_command_ignores_untracked_files(self):
        with patch.object(inventory.subprocess, "run") as run:
            run.return_value = SimpleNamespace(stdout=b"src/main.c\0")
            names = inventory.tracked_names()
        self.assertEqual(names, ["src/main.c"])
        command = run.call_args.args[0]
        self.assertIn("--cached", command)
        self.assertNotIn("--others", command)

    def test_inventory_is_consistent(self):
        report = inventory.build_inventory()
        self.assertGreaterEqual(report["files"], 150)
        self.assertGreater(report["stages"].get("fragment", 0), 50)
        self.assertGreater(report["stages"].get("vertex", 0), 5)
        self.assertGreater(report["stages"].get("compute", 0), 0)
        self.assertEqual(report["missing_versions"], [])
        self.assertEqual(report["unresolved_includes"], [])
        self.assertEqual(sum(report["families"].values()), report["files"])
        refs = {(item["file"], item["reference"])
                for item in report["license_refs"]}
        for expected in (
                ("common/noise.glsl", "license/ashima/LICENSE"),
                ("common/sdf_basic.glsl", "license/iq/LICENSE"),
                ("gfx_gtao.frag", "license/three/LICENSE"),
                ("gfx_fxaa.frag", "license/fxaa/LICENSE")):
            self.assertIn(expected, refs)
        files = {entry["file"] for entry in report["entries"]}
        for name in ("light_cull.comp", "oracle_gpu.comp",
                     "gfx_particle_update.glsl"):
            self.assertIn(name, files)
        self.assertIn("gX shader inventory", inventory.render_inventory(report))

    def run_fixture_check(self, *arguments):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with patch.object(sys, "argv",
                          ["gen_shader_inventory.py", *arguments]), \
                contextlib.redirect_stdout(stdout), \
                contextlib.redirect_stderr(stderr):
            status = inventory.main()
        return status, stdout.getvalue(), stderr.getvalue()

    #ai: GX-I252 — freshness preflight rejects stale generated docs, stale
    #   source references, comment-only drift and deleted shaders without
    #   rewriting the checked inventory.
    def test_freshness_fixtures_never_regenerate(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shaders = root / "resources" / "shader"
            shaders.mkdir(parents=True)
            docs = root / "docs"
            docs.mkdir()
            source = root / "src"
            source.mkdir()
            first = shaders / "unit.vert"
            second = shaders / "other.frag"
            first.write_text("#version 330\nvoid main(){}\n")
            second.write_text("#version 330\nvoid main(){}\n")
            main_source = source / "main.c"
            main_source.write_text('const char *name = "unit.vert";\n')
            output = docs / "gfx_shader_inventory.md"
            with patch.object(inventory, "ROOT", root), \
                    patch.object(inventory, "SHADER_DIR", shaders), \
                    patch.object(inventory, "OUT", output):
                def refresh():
                    output.write_text(inventory.render_inventory(
                        inventory.build_inventory()), encoding="utf-8")

                refresh()
                status, stdout, stderr = self.run_fixture_check("--check")
                self.assertEqual(status, 0, stderr)
                self.assertIn("SHADER_INVENTORY: PASS", stdout)

                report_path = root / "report.json"
                status, stdout, stderr = self.run_fixture_check(
                    "--check", "--json", str(report_path))
                self.assertEqual(status, 0, stderr)
                self.assertEqual(
                    json.loads(report_path.read_text())["schema"],
                    inventory.SCHEMA)

                stale_doc = output.read_text() + "stale\n"
                output.write_text(stale_doc)
                status, _stdout, stderr = self.run_fixture_check("--check")
                self.assertEqual(status, 1)
                self.assertIn("STALE", stderr)
                self.assertEqual(output.read_text(), stale_doc)

                refresh()
                main_source.write_text('const char *name = "other.frag";\n')
                status, _stdout, stderr = self.run_fixture_check("--check")
                self.assertEqual(status, 1)
                self.assertIn("STALE", stderr)

                refresh()
                main_source.write_text(
                    'const char *name = "other.frag";\n// unit.vert\n')
                status, _stdout, stderr = self.run_fixture_check("--check")
                self.assertEqual(status, 1)
                self.assertIn("STALE", stderr)

                refresh()
                second.unlink()
                status, _stdout, stderr = self.run_fixture_check("--check")
                self.assertEqual(status, 1)
                self.assertIn("STALE", stderr)

    #ai: GX-I252 — the full inventory gate gets freshness and JSON from one
    #   generator invocation and never retries or regenerates a stale index.
    def test_check_script_uses_one_generator_pass(self):
        calls = []

        def fake_run(arguments, timeout=180):
            calls.append(list(arguments))
            report = Path(arguments[arguments.index("--json") + 1])
            report.write_text(json.dumps({"files": 1}), encoding="utf-8")
            return SimpleNamespace(returncode=0,
                                   stdout="SHADER_INVENTORY: PASS")

        with tempfile.TemporaryDirectory() as directory:
            report_path = Path(directory) / "inventory.json"
            with patch.object(check, "run", side_effect=fake_run):
                data = check.generate_report(report_path)
        self.assertEqual(data, {"files": 1})
        self.assertEqual(len(calls), 1)
        self.assertIn("--check", calls[0])
        self.assertIn("--json", calls[0])
        self.assertNotIn("--write", calls[0])

        calls.clear()

        def stale_run(arguments, timeout=180):
            calls.append(list(arguments))
            return SimpleNamespace(
                returncode=1,
                stdout="SHADER_INVENTORY: STALE — run --write")

        with tempfile.TemporaryDirectory() as directory:
            report_path = Path(directory) / "inventory.json"
            with patch.object(check, "run", side_effect=stale_run):
                with self.assertRaisesRegex(RuntimeError, "STALE"):
                    check.generate_report(report_path)
        self.assertEqual(len(calls), 1)
        self.assertIn("--check", calls[0])
        self.assertIn("--json", calls[0])

    #ai: GX-I252 — freshness preflight runs before the first expensive lane work.
    def test_check_lanes_run_inventory_preflight_first(self):
        root = Path(__file__).resolve().parent.parent
        makefile = (root / "Makefile").read_text(encoding="utf-8")

        def recipe(target):
            lines = []
            inside = False
            for line in makefile.splitlines():
                if inside:
                    if line.startswith("\t"):
                        lines.append(line)
                        continue
                    if not line.strip() or line.lstrip().startswith("#"):
                        continue
                    break
                if line.startswith(target + ":"):
                    inside = True
            return "\n".join(lines)

        preflight = "python3 scripts/gen_shader_inventory.py --check"
        for target, first_work in (
                ("check-cpu", "$(MAKE) -s check-cpu-tests-parallel"),
                ("check-fast",
                 "python3 -m unittest discover -s scripts -p test_check_cpu_runner.py")):
            block = recipe(target)
            self.assertIn(preflight, block)
            self.assertIn(first_work, block)
            self.assertLess(block.index(preflight), block.index(first_work))

    def test_validate_report_rejects_negative_fixtures(self):
        base = {
            "schema": "gx.shader_inventory/1",
            "files": 150,
            "families": {"gfx": 150},
            "missing_versions": [],
            "unresolved_includes": [],
            "license_refs": [
                {"file": "common/noise.glsl",
                 "reference": "license/ashima/LICENSE"},
                {"file": "common/sdf_basic.glsl",
                 "reference": "license/iq/LICENSE"},
                {"file": "gfx_gtao.frag",
                 "reference": "license/three/LICENSE"},
                {"file": "gfx_fxaa.frag",
                 "reference": "license/fxaa/LICENSE"},
            ],
            "entries": [
                {"file": "light_cull.comp", "version": "430"},
                {"file": "oracle_gpu.comp", "version": "430"},
                {"file": "gfx_particle_update.glsl", "version": "430"},
            ],
        }
        check.validate_report(base)
        cases = []
        for key, value in (
                ("schema", "wrong"), ("files", 149),
                ("missing_versions", ["x.frag"]),
                ("unresolved_includes", [{"file": "x", "include": "y"}]),
                ("families", {"gfx": 149})):
            item = copy.deepcopy(base)
            item[key] = value
            cases.append(item)
        item = copy.deepcopy(base)
        item["license_refs"] = item["license_refs"][1:]
        cases.append(item)
        item = copy.deepcopy(base)
        item["entries"][0]["version"] = "330"
        cases.append(item)
        for item in cases:
            with self.assertRaises(RuntimeError):
                check.validate_report(item)


if __name__ == "__main__":
    unittest.main()
