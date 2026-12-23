#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I184 — deterministic controls for the check-recipe parser, recursive
#   make expansion, duplicate keys and check/check-fast overlap.
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import check_plan


FIXTURE = """\
all:
\t@echo all

check:
\tpython3 -m unittest discover -s scripts -p test_a.py
\t$(MAKE) -s sub
\tpython3 scripts/foo.py

check-fast:
\tpython3 -m unittest discover -s scripts -p test_a.py
\tpython3 scripts/foo.py

sub:
\tpython3 -m unittest discover -s scripts -p test_a.py
\tpython3 scripts/bar.py
"""


class CheckPlanTests(unittest.TestCase):
    def test_parse_and_expand(self):
        recipes = check_plan.parse_recipes(FIXTURE)
        self.assertEqual(len(recipes["check"]), 3)
        check = check_plan.count_target("check", recipes)
        self.assertEqual(check["direct"], 3)
        self.assertEqual(check["expanded"], 5)
        self.assertEqual(check["unique"], 4)
        self.assertEqual(check["repeats"], 1)
        self.assertEqual(check["duplicates"],
                         {"test:test_a.py": 2})

    def test_shared_and_comments(self):
        recipes = check_plan.parse_recipes(FIXTURE)
        report = check_plan.report(recipes, ["check", "check-fast"])
        self.assertEqual(report["shared_direct"], 2)
        self.assertEqual(report["shared_commands"], 2)
        self.assertEqual(report["targets"]["check-fast"]["expanded"], 2)

    def test_duplicate_tests_gate(self):
        recipes = check_plan.parse_recipes(FIXTURE)
        result = check_plan.report(recipes, ["check", "check-fast"])
        self.assertEqual(check_plan.duplicate_tests(result),
                         ["check: 2x test:test_a.py"])

    def test_required_dedup_test_missing_is_flagged(self):
        recipes = check_plan.parse_recipes(
            "check:\n\tpython3 -m unittest discover -s scripts -p test_a.py\n"
            "check-fast:\n\tpython3 -m unittest discover -s scripts -p test_a.py\n")
        result = check_plan.report(recipes, ["check", "check-fast"])
        self.assertEqual(
            check_plan.duplicate_tests(result, required=("test_c.py",)),
            ["dedup test missing from check: test:test_c.py"])

    def test_current_lane_map_is_consistent(self):
        recipes = check_plan.parse_recipes(check_plan.MAKEFILE.read_text())
        result = check_plan.report(recipes, ["check", "check-fast"])
        self.assertEqual(check_plan.lane_problems(result), [])

    def test_cpu_manifest_is_unique_and_not_in_check(self):
        recipes = check_plan.parse_recipes(check_plan.MAKEFILE.read_text())
        result = check_plan.report(recipes, ["check"])
        self.assertGreaterEqual(len(check_plan.cpu_manifest_tests()), 70)
        self.assertEqual(check_plan.cpu_manifest_problems(result), [])

    def test_cpu_manifest_duplicate_with_check_is_flagged(self):
        with tempfile.TemporaryDirectory() as temporary:
            manifest = Path(temporary) / "manifest.txt"
            manifest.write_text(
                "python3 -m unittest discover -s scripts -p test_check_plan.py\n")
            recipes = check_plan.parse_recipes(
                "check:\n\tpython3 -m unittest discover -s scripts "
                "-p test_check_plan.py\n")
            result = check_plan.report(recipes, ["check"])
            self.assertIn(
                "check: CPU manifest duplicates test:test_check_plan.py",
                check_plan.cpu_manifest_problems(result, manifest))

    def test_fast_manifest_is_exact_audited_subset(self):
        recipes = check_plan.parse_recipes(check_plan.MAKEFILE.read_text())
        result = check_plan.report(recipes, ["check", "check-fast"])
        self.assertEqual(check_plan.fast_manifest_problems(result), [])
        fast = check_plan.fast_manifest_tests()
        cpu = check_plan.cpu_manifest_tests()
        self.assertEqual(len(fast), 70)
        self.assertEqual(len(fast), len(set(fast)))
        self.assertTrue(set(fast) <= set(cpu))
        direct = result["targets"]["check-fast"]["direct_commands"]
        direct_names = set()
        for command in direct:
            match = check_plan.UNITTEST.search(command)
            if match:
                direct_names.add(match.group(1))
        self.assertEqual(len(direct_names), 3)
        self.assertFalse(set(fast) & direct_names)
        runners = [command for command in direct
                   if "scripts/check_cpu_runner.py" in command]
        self.assertEqual(len(runners), 1)
        self.assertIn("--manifest scripts/fixtures/check_fast_tests.txt",
                      runners[0])
        self.assertIn("--jobs $(CPU_TEST_JOBS)", runners[0])

    def test_fast_manifest_problems_fail_closed(self):
        command_a = ("python3 -m unittest discover -s scripts "
                     "-p test_check_plan.py")
        command_b = ("python3 -m unittest discover -s scripts "
                     "-p test_check_cpu_runner.py")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fast = root / "fast.txt"
            cpu = root / "cpu.txt"
            runner = (
                "python3 scripts/check_cpu_runner.py --manifest "
                f"{fast} --jobs $(CPU_TEST_JOBS)")
            fast.write_text(command_a + "\n" + command_b + "\n")
            cpu.write_text(command_a + "\n")
            result = {"targets": {"check-fast": {
                "direct_commands": [runner, command_a]}}}
            problems = check_plan.fast_manifest_problems(result, fast, cpu)
            self.assertIn(
                "fast manifest command not in CPU manifest: "
                "test_check_cpu_runner.py", problems)
            self.assertIn(
                "check-fast: runner test also invoked directly: "
                "test_check_plan.py", problems)
            fast.write_text(command_a + "\n")
            cpu.write_text(command_a + "\n" + command_b + "\n")
            result = {"targets": {"check-fast": {
                "direct_commands": [command_b]}}}
            problems = check_plan.fast_manifest_problems(result, fast, cpu)
            self.assertIn(
                "check-fast: expected one check_cpu_runner.py invocation, "
                "found 0", problems)
            self.assertIn(
                "check-fast: CPU-matching test missing from fast manifest: "
                "test_check_cpu_runner.py", problems)
            bad_runner = runner.replace("--jobs $(CPU_TEST_JOBS)", "--jobs 1")
            result = {"targets": {"check-fast": {
                "direct_commands": [bad_runner]}}}
            problems = check_plan.fast_manifest_problems(result, fast, cpu)
            self.assertIn(
                "check-fast: runner invocation must use "
                "--jobs $(CPU_TEST_JOBS)", problems)

    def test_clean_fixture_has_no_duplicate_tests(self):
        recipes = check_plan.parse_recipes(
            "check:\n\tpython3 -m unittest discover -s scripts -p test_a.py\n"
            "check-fast:\n\tpython3 -m unittest discover -s scripts -p test_a.py\n")
        result = check_plan.report(recipes, ["check", "check-fast"])
        self.assertEqual(check_plan.duplicate_tests(result), [])

    def test_ignores_recipe_comments(self):
        recipes = check_plan.parse_recipes(
            "check:\n\t# [comment]\n\t@echo ok\n")
        self.assertEqual(recipes["check"], ["echo ok"])


#ai: GX-I289 — one default build per aggregate invocation; standalone gates
#   retain their build prerequisite and direct wrappers remain reliable.
class BuildWrapperTests(unittest.TestCase):
    EXPECTED_SUPPRESSED = {
        "check": {"check-cpu", "check-gpu"},
        "check-cpu": {
            "compiler-check", "reprojection-residual-check",
            "depth-input-check", "planar-geometry-check",
            "reflection-handedness-check", "projection-clipping-check",
            "cubemap-geometry-check", "point-shadow-depth-check",
            "csm-contract-check", "gtao-contract-check",
            "ssgi-contract-check", "model-import-check",
            "gfx-bug-report-check",
        },
        "check-fast": {
            "check-fast-gpu", "gfx-specular-occlusion-check",
            "transparency-check", "material-fixtures-check",
            "glass-refraction-check", "transparent-shadow-check",
            "cutout-shadow-check", "water-fixture-check",
            "water-footstep-check", "water-pool-check",
            "water-depth-tint-check", "physics-water-entry-check",
            "water-wade-check", "glass-normal-check",
            "decorative-glass-check", "stained-glass-check",
            "reflection-independence-check", "offscreen-reflection-check",
            "light-culling-specular-check", "led-cluster-check",
        },
        "check-all": {"check-cpu"},
        "check-changed": {"check-cpu"},
    }

    def suppressed(self, text):
        recipes = check_plan.parse_recipes(text)
        dependencies = check_plan.parse_dependencies(text)
        result = {}
        for target in check_plan.BUILD_OWNER_TARGETS:
            names = set()
            for command in recipes.get(target, []):
                for match in check_plan.MAKE_CALL.finditer(command):
                    child = match.group(1)
                    if ("all" in dependencies.get(child, [])
                            and "--old-file=all" in command):
                        names.add(child)
            result[target] = names
        return result

    def test_makefile_suppresses_only_audited_build_wrappers(self):
        text = check_plan.MAKEFILE.read_text()
        recipes = check_plan.parse_recipes(text)
        dependencies = check_plan.parse_dependencies(text)
        self.assertEqual(self.suppressed(text), self.EXPECTED_SUPPRESSED)
        self.assertEqual(
            sum(len(items) for items in self.EXPECTED_SUPPRESSED.values()),
            37)
        self.assertEqual(
            check_plan.build_wrapper_problems(recipes, dependencies), [])
        for target in check_plan.BUILD_OWNER_TARGETS:
            self.assertIn("all", dependencies[target])

    def test_missing_suppression_is_flagged(self):
        text = check_plan.MAKEFILE.read_text().replace(
            "$(MAKE) -s led-cluster-check --old-file=all",
            "$(MAKE) -s led-cluster-check")
        problems = check_plan.build_wrapper_problems(
            check_plan.parse_recipes(text),
            check_plan.parse_dependencies(text))
        self.assertIn(
            "check-fast: recursive build target led-cluster-check "
            "lacks --old-file=all", problems)

    def test_removed_standalone_build_prerequisite_is_flagged(self):
        text = check_plan.MAKEFILE.read_text().replace(
            "led-cluster-check: all", "led-cluster-check:")
        problems = check_plan.build_wrapper_problems(
            check_plan.parse_recipes(text),
            check_plan.parse_dependencies(text))
        self.assertIn(
            "check-fast: unexpected --old-file=all on non-build target "
            "led-cluster-check", problems)

    def test_dependency_parser_ignores_variables_and_recipes(self):
        dependencies = check_plan.parse_dependencies(
            "VAR := value\n"
            "all:\n"
            "\t@echo target: not-a-dependency\n"
            "child: all # comment\n")
        self.assertEqual(dependencies, {"all": [], "child": ["all"]})

    MAKE_FIXTURE = """\
.PHONY: all aggregate child standalone
all:
\t@printf 'BUILD\\n' >> build.log
\t@if [ "$(FAIL_ALL)" = "1" ]; then exit 7; fi
aggregate: all
\t@$(MAKE) -s child {suppression}
child: all
\t@echo CHILD
standalone: all
\t@echo STANDALONE
"""

    def run_make(self, root, *arguments, extra_env=None):
        make = shutil.which("make")
        if make is None:
            self.skipTest("GNU make is required for the build wrapper fixture")
        environment = dict(os.environ)
        for name in ("MAKEFLAGS", "MFLAGS", "MAKELEVEL"):
            environment.pop(name, None)
        if extra_env:
            environment.update(extra_env)
        return subprocess.run(
            [make, "-s", "-C", str(root), *arguments],
            cwd=root, env=environment, text=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, timeout=30)

    def fixture(self, root, *, suppress=True, fail_all=False):
        directory = Path(root)
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "Makefile").write_text(
            self.MAKE_FIXTURE.format(
                suppression="--old-file=all" if suppress else ""),
            encoding="utf-8")
        return directory

    def builds(self, root):
        log = Path(root) / "build.log"
        return (log.read_text(encoding="utf-8").splitlines()
                if log.exists() else [])

    def test_fixture_one_build_per_invocation_and_standalone_builds(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.fixture(directory)
            for arguments in (("aggregate",), ("-j4", "aggregate")):
                result = self.run_make(root, *arguments)
                self.assertEqual(result.returncode, 0, result.stdout)
                self.assertIn("CHILD", result.stdout)
                self.assertEqual(self.builds(root), ["BUILD"])
                os.unlink(root / "build.log")
            result = self.run_make(root, "standalone")
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn("STANDALONE", result.stdout)
            self.assertEqual(self.builds(root), ["BUILD"])

    def test_fixture_without_suppression_rebuilds_child(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.fixture(directory, suppress=False)
            result = self.run_make(root, "aggregate")
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertEqual(self.builds(root), ["BUILD", "BUILD"])

    def test_fixture_failed_parent_build_never_runs_child(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.fixture(directory)
            result = self.run_make(root, "FAIL_ALL=1", "aggregate")
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("CHILD", result.stdout)
            self.assertEqual(self.builds(root), ["BUILD"])


if __name__ == "__main__":
    unittest.main()
