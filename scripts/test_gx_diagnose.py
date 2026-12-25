#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I120 quick-report controls — hardware parsing, coarse classes,
#   run-result verdicts, findings and the anonymous default. These are local
#   unit tests; the gate adds one real report run.

import copy
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest import mock

import gx_diagnose


# [ai: idea=GX-I301, reason="software renderer class in quick report"]
HW_REPORT = '''HW_REPORT: vendor="NVIDIA Corporation" renderer="NVIDIA GeForce GTX 1060/PCIe/SSE2" version="3.3.0 NVIDIA 580.196.07" glsl="3.30 NVIDIA via Cg compiler"
HW_REPORT: gl=3.3 es=0 shader=330
HW_REPORT: flags compute=1 ssbo=1 bindless=1 tess=1 fbo=1
HW_REPORT: limits texture_units=192 texture_size=32768 color_attachments=8 uniform_components=4096
HW_REPORT: renderer_class=hardware
HW_REPORT: tier=recommended reason="full feature set"
'''


class QuickReportTests(unittest.TestCase):
    def test_hardware_parser_keeps_raw_strings_opt_in(self):
        anonymous = gx_diagnose.parse_hardware_report(HW_REPORT, False)
        self.assertEqual(anonymous["status"], "pass")
        self.assertEqual(anonymous["vendor_class"], "nvidia")
        self.assertEqual(anonymous["tier"], "recommended")
        self.assertEqual(anonymous["renderer_class"], "hardware")
        self.assertEqual(anonymous["limits"]["texture_units"], 192)
        self.assertNotIn("vendor", anonymous)
        self.assertNotIn("renderer", anonymous)
        named = gx_diagnose.parse_hardware_report(HW_REPORT, True)
        self.assertEqual(named["renderer"],
                         "NVIDIA GeForce GTX 1060/PCIe/SSE2")
        self.assertIn("glsl", named)

    def test_software_renderer_and_startup_failure_classes(self):
        software = (
            HW_REPORT
            .replace("renderer=\"NVIDIA GeForce GTX 1060/PCIe/SSE2\"",
                     "renderer=\"llvmpipe (LLVM 15.0, 256 bits)\"")
            .replace("renderer_class=hardware", "renderer_class=software"))
        parsed = gx_diagnose.parse_hardware_report(software, False)
        self.assertEqual(parsed["status"], "pass")
        self.assertEqual(parsed["renderer_class"], "software")
        engine = {
            "version": "0.46.0", "channel": "beta", "label": "v0.46.0",
            "revision": "abc", "dirty": False, "build_type": "Debug",
            "compiler": "cc",
        }
        document = gx_diagnose.make_document(
            engine, parsed, {"available": True},
            {"status": "pass", "exit_code": 0, "errors": 0,
             "duration_ms": 1},
            {"status": "pass", "exit_code": 0, "duration_ms": 1}, False)
        self.assertIn("software_renderer",
                      {item["kind"] for item in document["findings"]})
        self.assertIn("H_SOFTWARE_RENDERER",
                      {item["rule"] for item in document["hypotheses"]})
        self.assertNotIn("llvmpipe", json.dumps(document))
        self.assertEqual(
            gx_diagnose.classify_startup_failure(
                "GLFW: Error: 65550 Description: X11: The DISPLAY "
                "environment variable is missing\n"), "no_display")
        self.assertEqual(
            gx_diagnose.classify_startup_failure(
                "PLATFORM: Failed to initialize graphics device\n"),
            "context_failed")
        self.assertEqual(
            gx_diagnose.classify_startup_failure(
                "Backend: forced failure (GX_FORCE_BACKEND_FAIL); "
                "skipping InitWindow\n"
                "MAIN: backend window/context acquisition failed\n"
                "MAIN: check the graphical session and active OpenGL "
                "driver; CPU tests: --test-only\n"), "forced_failure")
        self.assertEqual(
            gx_diagnose.classify_startup_failure(
                "GLFW: Error: 65542 Description: WGL: Failed to initialize "
                "GLFW\n"
                "MAIN: backend window/context acquisition failed\n"),
            "glfw_init_failed")
        self.assertIsNone(gx_diagnose.classify_startup_failure(""))
        missing = gx_diagnose.parse_hardware_report(
            "GLFW: Error: 65550 Description: X11: The DISPLAY environment "
            "variable is missing\n", False)
        self.assertEqual(missing["status"], "unavailable")
        self.assertEqual(missing["startup_failure"], "no_display")
        unavailable = gx_diagnose.make_document(
            engine, missing, {"available": None},
            {"status": "pass", "exit_code": 0, "errors": 0,
             "duration_ms": 1},
            {"status": "fail", "exit_code": 1, "duration_ms": 1}, False)
        hypothesis = next(item for item in unavailable["hypotheses"]
                          if item["rule"] == "H_GPU_REPORT_UNAVAILABLE")
        self.assertIn("gpu.startup_failure=no_display", hypothesis["because"])
        self.assertIn("graphical session", " ".join(hypothesis["next"]))

    def test_virtual_gpu_report_is_flagged_simulated(self):
        virtual = HW_REPORT.replace(
            "HW_REPORT: tier=",
            "HW_REPORT: virtual_gpu=gtx750ti-2gb vram_mb=2048 simulated=1\n"
            "HW_REPORT: tier=")
        parsed = gx_diagnose.parse_hardware_report(virtual, False)
        self.assertEqual(parsed["status"], "pass")
        self.assertEqual(parsed["virtual_gpu"], "gtx750ti-2gb")
        self.assertEqual(parsed["virtual_vram_mb"], 2048)
        document = gx_diagnose.make_document(
            {"version": "0.46.0", "channel": "beta", "label": "v0.46.0",
             "revision": "abc", "dirty": False, "build_type": "Debug",
             "compiler": "cc"},
            parsed, {"available": True},
            {"status": "pass", "exit_code": 0, "errors": 0,
             "duration_ms": 1},
            {"status": "pass", "exit_code": 0, "duration_ms": 1}, False)
        self.assertIn("simulated_gpu",
                      {item["kind"] for item in document["findings"]})
        self.assertIn("H_VIRTUAL_GPU",
                      {item["rule"] for item in document["hypotheses"]})
        self.assertIn("Virtual GPU: gtx750ti-2gb",
                      gx_diagnose.markdown_report(document))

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
        valid = ("PLATFORM PATH tests: all passed\n"
                 "TEST_ONLY: 0 errors — exiting")
        passed = gx_diagnose.test_result({
            "exit_code": 0, "log": valid, "duration_ms": 1})
        self.assertEqual(passed["status"], "pass")
        self.assertEqual(passed["errors"], 0)
        self.assertNotIn("reason", passed)
        failed = gx_diagnose.test_result({
            "exit_code": 1,
            "log": ("PLATFORM PATH tests: all passed\n"
                    "TEST_ONLY: 2 errors — exiting"),
            "duration_ms": 1})
        self.assertEqual(failed["status"], "fail")
        self.assertEqual(failed["errors"], 2)
        self.assertEqual(failed["reason"], "exit_nonzero")
        self.assertEqual(gx_diagnose.smoke_result({
            "exit_code": 0, "duration_ms": 1})["status"], "pass")
        self.assertEqual(gx_diagnose.smoke_result({
            "exit_code": 1, "duration_ms": 1})["status"], "fail")

    def test_unit_result_requires_witness_and_sanitized_reason(self):
        valid = ("PLATFORM PATH tests: all passed\n"
                 "TEST_ONLY: 0 errors — exiting\n")
        stub = ("TESTS: not built into this release (use a Debug build)\n"
                "TEST_ONLY: 0 errors — exiting\n")
        cases = (
            ("release stub", stub, 0, "fail", 0, "release_stub"),
            ("stub masks suite marker",
             stub + "PLATFORM PATH tests: all passed\n",
             0, "fail", 0, "release_stub"),
            ("bare zero", "TEST_ONLY: 0 errors — exiting\n",
             0, "fail", 0, "missing_suite"),
            ("missing zero", "PLATFORM PATH tests: all passed\n",
             0, "fail", None, "missing_zero_errors"),
            ("nonzero exit", valid, 2, "fail", 0, "exit_nonzero"),
            ("leaked output", "/home/private/secret.log\n",
             0, "fail", None, "missing_zero_errors"),
        )
        for label, log, exit_code, status, errors, reason in cases:
            with self.subTest(label=label):
                result = gx_diagnose.test_result({
                    "exit_code": exit_code,
                    "log": log,
                    "duration_ms": 7})
                self.assertEqual(result["status"], status)
                self.assertEqual(result["errors"], errors)
                self.assertEqual(result["reason"], reason)
                self.assertEqual(result["duration_ms"], 7)
                self.assertNotIn("log", result)
                self.assertNotIn("private", json.dumps(result))
        timeout = gx_diagnose.test_result({
            "exit_code": None,
            "log": "",
            "duration_ms": 7,
            "error": "timeout"})
        self.assertEqual(timeout["status"], "error")
        self.assertIsNone(timeout["exit_code"])
        self.assertEqual(timeout["reason"], "timeout")
        launch = gx_diagnose.test_result({
            "exit_code": None,
            "log": "",
            "duration_ms": 7,
            "error": "FileNotFoundError"})
        self.assertEqual(launch["status"], "error")
        self.assertEqual(launch["reason"], "execution_error")

    def test_over_limit_suite_witness_uses_complete_output(self):
        output = ("verbose line\n" * 20
                  + "PLATFORM PATH tests: all passed\n"
                  + "TEST_ONLY: 0 errors — exiting\n")
        completed = SimpleNamespace(returncode=0, stdout=output)
        with mock.patch.object(gx_diagnose, "MAX_LOG_BYTES", 128), \
                mock.patch.object(gx_diagnose.subprocess, "run",
                                  return_value=completed):
            run = gx_diagnose.run_engine(
                ["--test-only"], Path("settings.json"), {}, 30)
        self.assertEqual(len(run["log"]), 128)
        self.assertNotIn("PLATFORM PATH tests", run["log"])
        self.assertNotIn("TEST_ONLY: 0 errors", run["log"])
        result = gx_diagnose.test_result(run)
        self.assertEqual(result["status"], "pass")
        self.assertEqual(result["errors"], 0)
        self.assertNotIn("reason", result)
        self.assertNotIn("complete_log", result)
        truncated_only = {
            key: value for key, value in run.items()
            if key != "complete_log"}
        self.assertEqual(
            gx_diagnose.test_result(truncated_only)["status"], "fail")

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
        self.assertNotIn("H_HARDWARE_BELOW_MINIMUM",
                         {item["rule"]
                          for item in document.get("hypotheses", [])})
        failed = gx_diagnose.make_document(
            {"version": "0.46.0", "channel": "beta", "label": "v0.46.0",
             "revision": "abc", "dirty": False, "build_type": "Debug",
             "compiler": "cc"},
            hardware, {"available": True},
            {"status": "fail", "exit_code": 0, "errors": 0,
             "duration_ms": 1, "reason": "release_stub"},
            {"status": "pass", "exit_code": 0, "duration_ms": 1},
            False)
        encoded_failed = json.dumps(failed)
        self.assertNotIn("private", encoded_failed)
        self.assertNotIn('"log"', encoded_failed)
        self.assertNotIn('"complete_log"', encoded_failed)
        self.assertIn("reason: release_stub",
                      gx_diagnose.markdown_report(failed))

    def test_hypotheses_for_below_minimum_and_dirty(self):
        document = gx_diagnose.make_document(
            {"version": "0.46.0", "channel": "beta", "label": "v0.46.0",
             "revision": "abc", "dirty": True, "build_type": "Debug",
             "compiler": "cc"},
            {"status": "pass", "tier": "below-minimum"},
            {"available": False},
            {"status": "fail", "exit_code": 1, "errors": 1,
             "duration_ms": 1},
            {"status": "fail", "exit_code": 1, "duration_ms": 1},
            False)
        rules = {item["rule"] for item in document["hypotheses"]}
        for rule in ("H_HARDWARE_BELOW_MINIMUM", "H_UNIT_TEST_FAILURE",
                     "H_STARTUP_SMOKE_FAILURE", "H_AUDIO_UNAVAILABLE",
                     "H_DIRTY_WORKTREE"):
            self.assertIn(rule, rules)

    def test_profile_stats_and_feature_delta(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "profile.csv"
            path.write_text(
                "frame,draw,readback_frame,total_ms,ssao_ms\n"
                "1,0,2,10.0,1.0\n"
                "2,1,3,8.0,1.0\n"
                "3,2,4,6.0,2.0\n"
                "4,3,5,4.0,2.0\n", encoding="utf-8")
            stats = gx_diagnose.profile_stats(path, 2)
            self.assertIsNotNone(stats)
            self.assertEqual(stats["stages"]["total"]["p50_ms"], 6.0)
            feature = gx_diagnose.feature_result(
                "ssao", "GX_T_SSAO", [stats], [stats], 2)
            self.assertEqual(feature["status"], "measured")
            self.assertEqual(feature["delta_p50_ms"], 0.0)
            self.assertEqual(feature["confidence"], "none")

    def test_render_document_is_anonymous_by_default(self):
        matrix = {
            "status": "pass",
            "scene": "showcase",
            "resolution": "1024x768",
            "frames": 40,
            "repeats": 2,
            "warmup_frames": 8,
            "notes": {"ssao": "test"},
            "baseline": {"total_p50_ms": 5.0, "total_p95_ms": 6.0},
            "features": [{
                "name": "ssao", "hook": "GX_T_SSAO", "status": "measured",
                "baseline_total_p50_ms": 5.0, "feature_total_p50_ms": 7.0,
                "delta_p50_ms": 2.0, "delta_pct": 40.0, "noise_ms": 0.2,
                "top_stage": "ssgi", "top_stage_delta_ms": 1.8,
                "confidence": "high",
            }],
        }
        document = gx_diagnose.make_render_document(
            {"version": "0.46.0", "channel": "beta", "label": "v0.46.0",
             "revision": "abc", "dirty": False, "build_type": "Debug",
             "compiler": "cc"},
            {"status": "pass", "tier": "recommended"},
            {"available": True}, matrix, False, 40, 2)
        encoded = json.dumps(document)
        self.assertEqual(document["mode"], "render")
        self.assertEqual(document["privacy"]["mode"], "anonymous")
        self.assertNotIn("NVIDIA", encoded)
        self.assertIn("feature_hotspot",
                      {item["kind"] for item in document["findings"]})
        self.assertIn("H_FEATURE_COST",
                      {item["rule"] for item in document["hypotheses"]})

    def _report(self, **overrides):
        report = {
            "schema": gx_diagnose.SCHEMA,
            "mode": "quick",
            "report_id": "baseline",
            "created_utc": "2026-11-21T00:00:00+00:00",
            "privacy": {"mode": "anonymous", "include_identifiers": False},
            "engine": {"version": "0.46.0", "channel": "beta",
                       "revision": "abc", "dirty": False,
                       "build_type": "Debug", "compiler": "cc"},
            "recipe": {"mode": "quick", "resolution": "1024x768"},
            "machine": {"os": {"family": "Linux", "arch": "x86_64",
                               "kernel": "6.0"},
                        "cpu": {"core_class": "5-8"},
                        "memory": {"class": "8-15 GiB"}},
            "display": {"requested": "1024x768"},
            "audio": {"available": True},
            "gpu": {"status": "pass", "tier": "recommended",
                    "vendor_class": "nvidia", "gl": "3.3",
                    "shader_model": 330,
                    "flags": {"compute": 1}, "limits": {"texture_units": 32}},
            "runs": {"unit_tests": {"status": "pass"},
                     "title_smoke": {"status": "pass"}},
            "findings": [],
        }
        for key, value in overrides.items():
            report[key] = value
        return report

    def test_compare_same_report_is_comparable(self):
        baseline = self._report()
        compare = gx_diagnose.compare_reports(baseline, copy.deepcopy(baseline))
        self.assertEqual(compare["comparability"]["status"], "comparable")
        self.assertEqual(compare["differences"], [])
        self.assertEqual(compare["findings"], [])
        self.assertIn("**comparable**",
                      gx_diagnose.markdown_compare(compare))

    def test_dirty_worktree_is_a_caveat(self):
        baseline = self._report()
        baseline["engine"] = dict(baseline["engine"], dirty=True)
        compare = gx_diagnose.compare_reports(baseline,
                                              copy.deepcopy(baseline))
        self.assertEqual(compare["comparability"]["status"],
                         "comparable_with_caveat")
        self.assertIn("dirty_worktree",
                      {item["kind"] for item in compare["findings"]})

    def test_dirty_state_mismatch_is_not_comparable(self):
        baseline = self._report()
        suspect = self._report()
        suspect["report_id"] = "suspect"
        suspect["engine"] = dict(suspect["engine"], dirty=True)
        compare = gx_diagnose.compare_reports(baseline, suspect)
        self.assertEqual(compare["comparability"]["status"],
                         "not_comparable")
        self.assertIn("dirty state differs",
                      compare["comparability"]["reasons"])

    def test_compare_revision_mismatch_is_not_comparable(self):
        baseline = self._report()
        suspect = self._report()
        suspect["report_id"] = "suspect"
        suspect["engine"] = dict(suspect["engine"], revision="def")
        compare = gx_diagnose.compare_reports(baseline, suspect)
        self.assertEqual(compare["comparability"]["status"],
                         "not_comparable")
        kinds = {item["kind"] for item in compare["findings"]}
        self.assertIn("not_comparable", kinds)
        self.assertIn("H_NOT_COMPARABLE",
                      {item["rule"] for item in compare["hypotheses"]})

    def test_compare_regression_and_environment(self):
        baseline = self._report()
        suspect = self._report()
        suspect["report_id"] = "suspect"
        suspect["runs"] = {"unit_tests": {"status": "fail"},
                           "title_smoke": {"status": "pass"}}
        suspect["gpu"] = dict(suspect["gpu"],
                              flags={"compute": 0})
        compare = gx_diagnose.compare_reports(baseline, suspect)
        classifications = {(item["field"], item["classification"])
                           for item in compare["differences"]}
        self.assertIn(("runs.unit_tests.status", "regression"),
                      classifications)
        self.assertIn(("gpu.flags.compute", "environment"),
                      classifications)
        kinds = {item["kind"] for item in compare["findings"]}
        self.assertIn("run_regression", kinds)
        self.assertIn("possible_environment_cause", kinds)
        self.assertIn("H_ENVIRONMENT_CAUSE",
                      {item["rule"] for item in compare["hypotheses"]})

    def test_compare_recipe_mismatch_is_not_comparable(self):
        baseline = self._report()
        suspect = self._report()
        suspect["report_id"] = "suspect"
        suspect["recipe"] = dict(suspect["recipe"], resolution="1280x720")
        compare = gx_diagnose.compare_reports(baseline, suspect)
        self.assertEqual(compare["comparability"]["status"],
                         "not_comparable")
        self.assertIn("run recipe differs",
                      compare["comparability"]["reasons"])

    def test_pr_notes_are_a_review_draft(self):
        baseline = self._report()
        suspect = self._report()
        suspect["report_id"] = "suspect"
        suspect["runs"] = {"unit_tests": {"status": "fail"},
                           "title_smoke": {"status": "pass"}}
        compare = gx_diagnose.compare_reports(baseline, suspect)
        text = gx_diagnose.pr_notes_text(compare)
        for heading in ("## Diagnostic comparison", "## Observed difference",
                        "## Hypotheses", "## Reproduction", "## Verification",
                        "## Contribution"):
            self.assertIn(heading, text)
        self.assertIn("H_UNEXPLAINED_REGRESSION", text)
        self.assertIn("make check-fast", text)
        self.assertNotIn("/mnt/", text)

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
