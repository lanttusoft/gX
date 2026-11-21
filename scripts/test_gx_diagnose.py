#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I120 quick-report controls — hardware parsing, coarse classes,
#   run-result verdicts, findings and the anonymous default. These are local
#   unit tests; the gate adds one real report run.

import json
import unittest

import gx_diagnose


HW_REPORT = '''HW_REPORT: vendor="NVIDIA Corporation" renderer="NVIDIA GeForce GTX 1060/PCIe/SSE2" version="3.3.0 NVIDIA 580.196.07" glsl="3.30 NVIDIA via Cg compiler"
HW_REPORT: gl=3.3 es=0 shader=330
HW_REPORT: flags compute=1 ssbo=1 bindless=1 tess=1 fbo=1
HW_REPORT: limits texture_units=192 texture_size=32768 color_attachments=8 uniform_components=4096
HW_REPORT: tier=recommended reason="full feature set"
'''


class QuickReportTests(unittest.TestCase):
    def test_hardware_parser_keeps_raw_strings_opt_in(self):
        anonymous = gx_diagnose.parse_hardware_report(HW_REPORT, False)
        self.assertEqual(anonymous["status"], "pass")
        self.assertEqual(anonymous["vendor_class"], "nvidia")
        self.assertEqual(anonymous["tier"], "recommended")
        self.assertEqual(anonymous["limits"]["texture_units"], 192)
        self.assertNotIn("vendor", anonymous)
        self.assertNotIn("renderer", anonymous)
        named = gx_diagnose.parse_hardware_report(HW_REPORT, True)
        self.assertEqual(named["renderer"],
                         "NVIDIA GeForce GTX 1060/PCIe/SSE2")
        self.assertIn("glsl", named)

    def test_machine_classes(self):
        self.assertEqual(gx_diagnose.cores_class(2), "1-2")
        self.assertEqual(gx_diagnose.cores_class(12), "9-16")
        self.assertEqual(gx_diagnose.cores_class(None), "unknown")
        self.assertEqual(gx_diagnose.ram_class(4.0), "<8 GiB")
        self.assertEqual(gx_diagnose.ram_class(16.0), "16-31 GiB")
        self.assertEqual(gx_diagnose.ram_class(None), "unknown")

    def test_audio_and_run_results(self):
        self.assertTrue(gx_diagnose.audio_info(
            "[BACKEND] AUDIO: Device initialized successfully")["available"])
        self.assertFalse(gx_diagnose.audio_info(
            "AUDIO: Loading skipped")["available"])
        self.assertIsNone(gx_diagnose.audio_info("no audio line")["available"])
        self.assertEqual(gx_diagnose.test_result({
            "exit_code": 0, "log": "TEST_ONLY: 0 errors — exiting",
            "duration_ms": 1})["status"], "pass")
        self.assertEqual(gx_diagnose.test_result({
            "exit_code": 1, "log": "TEST_ONLY: 2 errors — exiting",
            "duration_ms": 1})["status"], "fail")
        self.assertEqual(gx_diagnose.smoke_result({
            "exit_code": 0, "duration_ms": 1})["status"], "pass")
        self.assertEqual(gx_diagnose.smoke_result({
            "exit_code": 1, "duration_ms": 1})["status"], "fail")

    def test_anonymous_document_omits_raw_identifiers(self):
        hardware = gx_diagnose.parse_hardware_report(HW_REPORT, False)
        document = gx_diagnose.make_document(
            {"version": "0.46.0", "channel": "beta", "label": "v0.46.0",
             "revision": "abc", "dirty": False, "build_type": "Debug",
             "compiler": "cc"},
            hardware, {"available": True},
            {"status": "pass", "exit_code": 0, "errors": 0,
             "duration_ms": 1},
            {"status": "pass", "exit_code": 0, "duration_ms": 1},
            False)
        encoded = json.dumps(document)
        self.assertEqual(document["privacy"]["mode"], "anonymous")
        self.assertIn("hostname", document["privacy"]["omitted"])
        self.assertNotIn("NVIDIA", encoded)
        self.assertNotIn("GeForce", encoded)
        self.assertNotIn("580.196.07", encoded)
        self.assertEqual(document["findings"], [])

    def test_below_minimum_and_failed_runs_are_findings(self):
        hardware = {"status": "pass", "tier": "below-minimum"}
        tests = {"status": "fail", "exit_code": 1, "errors": 1,
                 "duration_ms": 1}
        smoke = {"status": "fail", "exit_code": 1, "duration_ms": 1}
        kinds = {item["kind"] for item in
                 gx_diagnose.build_findings(
                     hardware, {"available": False}, tests, smoke)}
        self.assertIn("hardware_below_minimum", kinds)
        self.assertIn("unit_tests_failed", kinds)
        self.assertIn("title_smoke_failed", kinds)
        self.assertIn("audio_device_unavailable", kinds)


if __name__ == "__main__":
    unittest.main()
