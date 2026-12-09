#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I198 — reduced DOF modes must prove their actual route extents.
import unittest

import dof_resolution_check as gate


FULL = "DOFAUDIT rt coc=1024x768 blur=1024x768 ping=1024x768"
HALF = ("DOFAUDIT rt coc=1024x768 blur=512x384 ping=512x384\n"
        "DOFAUDIT composite=1024x768")
QUARTER = ("DOFAUDIT rt coc=1024x768 blur=256x192 ping=256x192\n"
           "DOFAUDIT composite=1024x768")


class DofRouteContract(unittest.TestCase):
    def test_expected_routes(self):
        full = gate.route_metrics(FULL, "full")
        self.assertEqual(full["blur"], [1024, 768])
        self.assertIsNone(full["composite"])
        half = gate.route_metrics(HALF, "half")
        self.assertEqual(half["blur"], [512, 384])
        self.assertEqual(half["composite"], [1024, 768])
        quarter = gate.route_metrics(QUARTER, "quarter")
        self.assertEqual(quarter["blur"], [256, 192])
        self.assertEqual(quarter["composite"], [1024, 768])

    def test_full_resolution_blur_for_reduced_mode_fails(self):
        with self.assertRaises(RuntimeError):
            gate.route_metrics(FULL, "half")
        with self.assertRaises(RuntimeError):
            gate.route_metrics(FULL + "\nDOFAUDIT composite=1024x768", "full")

    def test_missing_route_fails(self):
        with self.assertRaises(RuntimeError):
            gate.route_metrics("", "quarter")
        with self.assertRaises(RuntimeError):
            gate.route_metrics("DOFAUDIT rt coc=1024x768 blur=256x192 "
                               "ping=256x192", "quarter")


if __name__ == "__main__":
    unittest.main()
