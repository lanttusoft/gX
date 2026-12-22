#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

# [ai: idea=GX-I272] display-free contract controls for hardened-lane
#   orchestration: real-suite marker validation, Release-stub rejection,
#   explicit FAIL/SKIPPED/UNAVAILABLE/INCOMPLETE verdicts, tool preflight,
#   plan/JSON/summary output and Makefile/docs wiring.
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest

import hardened_lane


ROOT = Path(__file__).resolve().parents[1]
TIMESTAMP = "2026-12-22T00:00:00Z"


def stage_named(name):
    return next(stage for stage in hardened_lane.STAGES
                if stage["name"] == name)


def passing_output(stage):
    if stage["require_suite"]:
        return (
            "UNIT_RESULT: PASS — real unit suite marker present\n"
            "TEST_ONLY: 0 errors\n"
            "PLATFORM PATH tests: all passed\n")
    if stage["name"] == "compiler":
        return "COMPILER_CHECK: PASS — probes and effective flags\n"
    return "HARDENING_CHECK: PASS — ELF protections and real unit suite\n"


def make_runner(responses=None, calls=None):
    responses = responses or {}

    def runner(command):
        if calls is not None:
            calls.append(command)
        target = command[-1]
        stage = next(item for item in hardened_lane.STAGES
                     if item["target"] == target)
        if target in responses:
            return responses[target](stage) if callable(
                responses[target]) else responses[target]
        return 0, passing_output(stage)

    return runner


def make_preflight(unavailable=None, calls=None):
    unavailable = unavailable or {}

    def preflight(stage):
        if calls is not None:
            calls.append(stage["name"])
        return unavailable.get(stage["name"], "")

    return preflight


def run_lane(responses=None, unavailable=None, skipped=(),
             runner_calls=None, preflight_calls=None):
    return hardened_lane.run_lane(
        runner=make_runner(responses, runner_calls),
        preflight=make_preflight(unavailable, preflight_calls),
        tools={"cc": "cc test", "clang": "clang test"},
        skipped=skipped, clock=lambda: 0.0, timestamp=TIMESTAMP)


class HardenedLaneTests(unittest.TestCase):
    def test_stage_metadata_and_plan(self):
        names = hardened_lane.stage_names()
        self.assertEqual(
            names,
            ["compiler", "hardening", "sanitize", "clang", "tsan"])
        build_dirs = [stage["build_dir"] for stage in hardened_lane.STAGES]
        self.assertEqual(len(build_dirs), len(set(build_dirs)))
        self.assertIn("build/harden", build_dirs)
        self.assertIn("build/sanitize", build_dirs)
        self.assertIn("build/clang", build_dirs)
        self.assertIn("build/tsan", build_dirs)
        for name in ("sanitize", "clang", "tsan"):
            self.assertTrue(stage_named(name)["require_suite"])
        self.assertTrue(stage_named("hardening")["skip_markers"])
        output = io.StringIO()
        with redirect_stdout(output):
            code = hardened_lane.main(["--plan"])
        self.assertEqual(code, 0)
        text = output.getvalue()
        self.assertIn("HARDENED_LANE PLAN", text)
        self.assertIn("make -s hardening-check", text)
        self.assertIn("GX_HARDEN=ON", text)
        output = io.StringIO()
        with redirect_stdout(output):
            code = hardened_lane.main(["--plan", "--json"])
        self.assertEqual(code, 0)
        plan = json.loads(output.getvalue())
        self.assertEqual(plan["mode"], "plan")
        self.assertEqual([item["name"] for item in plan["stages"]], names)
        self.assertIn("UNIT_RESULT: PASS", plan["stages"][2]["marker"])
        error = io.StringIO()
        with redirect_stderr(error):
            code = hardened_lane.main([
                "--plan", "--summary", "/tmp/opencode/no-write.json"])
        self.assertEqual(code, 2)
        self.assertIn("--summary requires --run", error.getvalue())

    def test_all_stages_pass_without_fabricating_release_claim(self):
        runner_calls = []
        preflight_calls = []
        summary = run_lane(runner_calls=runner_calls,
                           preflight_calls=preflight_calls)
        self.assertEqual(summary["verdict"], "PASS")
        self.assertEqual(summary["exit_code"], 0)
        self.assertEqual(summary["counts"],
                         {"PASS": 5, "FAIL": 0, "SKIPPED": 0,
                          "UNAVAILABLE": 0})
        self.assertTrue(summary["engineering_only"])
        self.assertFalse(summary["certification"])
        self.assertEqual(len(runner_calls), 5)
        self.assertEqual(len(preflight_calls), 5)
        self.assertTrue(all(stage["status"] == "PASS"
                            for stage in summary["stages"]))
        self.assertTrue(any("not release certification" in caution
                            for caution in summary["cautions"]))
        text = hardened_lane.format_summary(summary)
        self.assertIn("HARDENED_LANE: engineering evidence only", text)
        self.assertIn("verdict  PASS", text)
        self.assertIn("hardening", text)

    def test_release_stub_and_failed_subprocess_fail_closed(self):
        stub = (
            "TEST_ONLY: 0 errors\n"
            "TESTS: not built into this release\n"
            "PLATFORM PATH tests: all passed\n"
            "UNIT_RESULT: PASS — synthetic forged marker\n")
        summary = run_lane(responses={"sanitize-check": (0, stub)})
        sanitize = next(stage for stage in summary["stages"]
                        if stage["name"] == "sanitize")
        self.assertEqual(summary["verdict"], "FAIL")
        self.assertEqual(summary["exit_code"], 1)
        self.assertEqual(sanitize["status"], "FAIL")
        self.assertIn("Release test stub", sanitize["reason"])
        self.assertIn("TESTS: not built", sanitize["output_tail"])
        summary = run_lane(responses={
            "clang-check": (1, passing_output(stage_named("clang")))})
        clang = next(stage for stage in summary["stages"]
                     if stage["name"] == "clang")
        self.assertEqual(clang["status"], "FAIL")
        self.assertIn("command exited 1", clang["reason"])
        self.assertEqual(summary["verdict"], "FAIL")
        summary = run_lane(responses={
            "compiler-check": (0, "COMPILER_CHECK: FAIL — probe mismatch\n")})
        compiler = next(stage for stage in summary["stages"]
                        if stage["name"] == "compiler")
        self.assertEqual(compiler["status"], "FAIL")
        self.assertIn("expected marker missing", compiler["reason"])
        self.assertEqual(summary["verdict"], "FAIL")

    def test_unavailable_skip_and_skip_marker_make_incomplete(self):
        runner_calls = []
        preflight_calls = []
        summary = run_lane(
            unavailable={"hardening": "missing prerequisite tool: readelf"},
            skipped=("tsan",), runner_calls=runner_calls,
            preflight_calls=preflight_calls)
        self.assertEqual(summary["verdict"], "INCOMPLETE")
        self.assertEqual(summary["exit_code"], 1)
        self.assertEqual(summary["counts"],
                         {"PASS": 3, "FAIL": 0, "SKIPPED": 1,
                          "UNAVAILABLE": 1})
        hardening = next(stage for stage in summary["stages"]
                         if stage["name"] == "hardening")
        tsan = next(stage for stage in summary["stages"]
                    if stage["name"] == "tsan")
        self.assertEqual(hardening["status"], "UNAVAILABLE")
        self.assertIn("readelf", hardening["reason"])
        self.assertEqual(tsan["status"], "SKIPPED")
        self.assertIn("explicitly skipped", tsan["reason"])
        self.assertNotIn(["make", "-s", "hardening-check"], runner_calls)
        self.assertNotIn(["make", "-s", "tsan-check"], runner_calls)
        self.assertNotIn("tsan", preflight_calls)
        summary = run_lane(responses={
            "hardening-check": (
                0, "HARDENING_CHECK: SKIP — ELF checks are Linux-only\n")})
        hardening = next(stage for stage in summary["stages"]
                         if stage["name"] == "hardening")
        self.assertEqual(hardening["status"], "SKIPPED")
        self.assertEqual(summary["verdict"], "INCOMPLETE")
        self.assertEqual(summary["exit_code"], 1)

    def test_preflight_tools_and_compiler_probes(self):
        hardening = stage_named("hardening")
        reason = hardened_lane.preflight_stage(
            hardening,
            which=lambda name: None if name == "readelf" else "/bin/true",
            probe=lambda flags: "")
        self.assertIn("missing prerequisite tool: readelf", reason)
        sanitize = stage_named("sanitize")
        reason = hardened_lane.preflight_stage(
            sanitize, which=lambda name: "/bin/true",
            probe=lambda flags: (
                "C compiler does not support/link "
                "-fsanitize=address,undefined"))
        self.assertIn("does not support/link", reason)
        self.assertEqual(hardened_lane.preflight_stage(
            sanitize, which=lambda name: "/bin/true",
            probe=lambda flags: ""), "")
        tools = hardened_lane.collect_tools(
            which=lambda name: "/bin/true" if name in ("cc", "cmake")
            else None, version=lambda path: "tool version 1")
        self.assertEqual(tools["cc"], "tool version 1")
        self.assertEqual(tools["cmake"], "tool version 1")
        self.assertEqual(tools["readelf"], "unavailable")
        host = hardened_lane.host_info()
        self.assertIn("platform", host)
        self.assertIn("machine", host)
        self.assertIn("python", host)

    def test_cli_run_json_summary_and_unknown_skip(self):
        runner_calls = []
        with tempfile.TemporaryDirectory() as directory:
            summary_path = Path(directory) / "hardened-summary.json"
            output = io.StringIO()
            responses = {"tsan-check": (
                0, "TEST_ONLY: 0 errors\n"
                   "PLATFORM PATH tests: all passed\n"
                   "TSAN output without UNIT_RESULT marker\n")}
            with redirect_stdout(output):
                code = hardened_lane.main(
                    ["--run", "--json", "--summary", str(summary_path)],
                    runner=make_runner(responses, runner_calls),
                    preflight=make_preflight(), tools={"cc": "cc test"},
                    clock=lambda: 0.0, timestamp=TIMESTAMP)
            self.assertEqual(code, 1)
            payload = json.loads(output.getvalue())
            self.assertEqual(payload["verdict"], "FAIL")
            tsan = next(stage for stage in payload["stages"]
                        if stage["name"] == "tsan")
            self.assertIn("expected marker missing", tsan["reason"])
            self.assertIn("TSAN output", tsan["output_tail"])
            saved = json.loads(summary_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["verdict"], "FAIL")
            self.assertEqual(len(runner_calls), 5)
        output = io.StringIO()
        with redirect_stdout(output):
            code = hardened_lane.main(
                ["--run"], runner=make_runner(), preflight=make_preflight(),
                tools={"cc": "cc test"}, clock=lambda: 0.0,
                timestamp=TIMESTAMP)
        self.assertEqual(code, 0)
        self.assertIn("HARDENED_LANE: engineering evidence only",
                      output.getvalue())
        self.assertIn("verdict  PASS", output.getvalue())
        error = io.StringIO()
        calls = []
        with redirect_stderr(error):
            code = hardened_lane.main(
                ["--run", "--skip", "bogus"],
                runner=make_runner(calls=calls),
                preflight=make_preflight(), tools={})
        self.assertEqual(code, 2)
        self.assertIn("unknown stage", error.getvalue())
        self.assertEqual(calls, [])

    def test_makefile_docs_registry_and_manifest_contracts(self):
        makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
        self.assertRegex(
            makefile,
            r"(?m)^\.PHONY: check-hardened\ncheck-hardened:\n"
            r"\tpython3 scripts/hardened_lane\.py --run$")
        for name in ("clang", "sanitize", "tsan"):
            start = makefile.index(f"{name}-check:\n")
            end = makefile.find("\n\n", start)
            recipe = makefile[start:end if end != -1 else None]
            self.assertIn("scripts/unit_result.py", recipe, name)
            self.assertIn(f"gx_test_only_{name}_XXXXXX.log", recipe, name)
            self.assertIn("--test-only", recipe, name)
            self.assertIn("UNIT_RESULT: log retained", recipe, name)
        self.assertNotIn("hardened_lane.py", makefile[
            makefile.index("check-fast: all"):makefile.index("check-fast: all")
            + 2000])
        static = (ROOT / "docs/static_analysis.md").read_text(
            encoding="utf-8")
        for token in ("Hardened verification lane", "check-hardened",
                      "hardened_lane.py", "HARDENED_LANE", "INCOMPLETE",
                      "SKIPPED", "UNAVAILABLE",
                      "not release certification"):
            self.assertIn(token, static)
        self.assertIn("hardened_lane.py",
                      (ROOT / "scripts/README.md").read_text(encoding="utf-8"))
        self.assertIn("[tool.hardened-lane]",
                      (ROOT / "tools.toml").read_text(encoding="utf-8"))
        self.assertIn("hardened-lane",
                      (ROOT / "docs/tools.md").read_text(encoding="utf-8"))
        self.assertIn(
            "test_hardened_lane.py",
            (ROOT / "scripts/fixtures/check_cpu_tests.txt").read_text(
                encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
