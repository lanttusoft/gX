#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I071 capability-probe controls: stable result shape, fail-closed
#   exceptions, injected probe tables and no dependency installation.
"""Unit tests for scripts/gate_capabilities.py."""

import unittest

import gate_capabilities


class CapabilityTests(unittest.TestCase):
    def test_unknown_probe_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "unknown capability"):
            gate_capabilities.probe("definitely-not-a-probe")

    def test_injected_probe_shape(self):
        probes = {"demo": lambda: (True, "available")}
        result = gate_capabilities.probe("demo", probes)
        self.assertEqual(result, {"name": "demo", "available": True,
                                  "detail": "available"})

    def test_exception_fails_closed(self):
        def broken():
            raise RuntimeError("boom")
        result = gate_capabilities.probe("demo", {"demo": broken})
        self.assertFalse(result["available"])
        self.assertIn("boom", result["detail"])

    def test_probe_all_preserves_order(self):
        probes = {"a": lambda: (True, "a"), "b": lambda: (False, "b")}
        results = gate_capabilities.probe_all(["b", "a"], probes)
        self.assertEqual([item["name"] for item in results], ["b", "a"])
        self.assertEqual([item["available"] for item in results],
                         [False, True])

    def test_safe_real_probes(self):
        for name in ("compiler", "display", "platform"):
            with self.subTest(name=name):
                result = gate_capabilities.probe(name)
                self.assertEqual(result["name"], name)
                self.assertIsInstance(result["available"], bool)
                self.assertIsInstance(result["detail"], str)

    def test_describe_lists_registered_probes(self):
        names = gate_capabilities.describe()
        self.assertIn("display", names)
        self.assertIn("libclang", names)
        self.assertEqual(names, sorted(names))


if __name__ == "__main__":
    unittest.main()
