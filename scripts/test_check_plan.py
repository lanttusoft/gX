#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I184 — deterministic controls for the check-recipe parser, recursive
#   make expansion, duplicate keys and check/check-fast overlap.
import unittest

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

    def test_ignores_recipe_comments(self):
        recipes = check_plan.parse_recipes(
            "check:\n\t# [comment]\n\t@echo ok\n")
        self.assertEqual(recipes["check"], ["echo ok"])


if __name__ == "__main__":
    unittest.main()
