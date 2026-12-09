#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I199 — named plans must be valid, ordered, strict and cache-free.

import tempfile
import textwrap
import unittest
from pathlib import Path

import gate_manifest
import gate_plan


class PlanContractTests(unittest.TestCase):
    def test_repository_plans_expand(self):
        plans = gate_plan.load()
        manifest = gate_manifest.load()
        self.assertTrue(gate_plan.verify(plans, manifest))
        admission = gate_plan.expand(plans["plans"]["admission"], manifest)
        fast = gate_plan.expand(plans["plans"]["check-fast"], manifest)
        release = gate_plan.expand(plans["plans"]["release"], manifest)
        self.assertEqual(len(admission), 30)
        self.assertEqual(len(fast), 3)
        self.assertEqual(len(release), 212)
        self.assertEqual(len(admission), len(set(admission)))
        self.assertTrue(set(admission) <= {gate["name"]
                                            for gate in manifest["gates"]})

    def test_unknown_gate_is_rejected_on_expand(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "plans.toml"
            path.write_text(textwrap.dedent("""\
                schema_version = 1

                [plan.bad]
                context = "check"
                gates = ["missing-gate"]
                """), encoding="utf-8")
            plans = gate_plan.load(path)
            with self.assertRaisesRegex(ValueError, "unknown gate"):
                gate_plan.expand(plans["plans"]["bad"],
                                 gate_manifest.load())

    def test_duplicate_gate_is_rejected_on_load(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "plans.toml"
            path.write_text(textwrap.dedent("""\
                schema_version = 1

                [plan.bad]
                context = "check"
                gates = ["a", "a"]
                """), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicate"):
                gate_plan.load(path)

    def test_strict_plan_cannot_enable_cache(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "plans.toml"
            path.write_text(textwrap.dedent("""\
                schema_version = 1

                [plan.bad]
                context = "check"
                strict = true
                cache = true
                gates = ["a"]
                """), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "cache"):
                gate_plan.load(path)

    def test_gates_and_selection_are_exclusive(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "plans.toml"
            path.write_text(textwrap.dedent("""\
                schema_version = 1

                [plan.bad]
                context = "check"
                gates = ["a"]
                selection = "full"
                """), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "exactly one"):
                gate_plan.load(path)


if __name__ == "__main__":
    unittest.main()
