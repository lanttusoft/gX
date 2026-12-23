#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I184 — deterministic controls for the check-recipe parser, recursive
#   make expansion, duplicate keys and check/check-fast overlap.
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


if __name__ == "__main__":
    unittest.main()
