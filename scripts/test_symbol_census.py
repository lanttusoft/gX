#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the GX-I069 lexical symbol census: preprocessor
#   continuations, comments/strings, declaration shapes, baseline removal and
#   deterministic rendering.
"""Unit tests for scripts/symbol_census.py."""

import subprocess
import tempfile
import unittest
from pathlib import Path

import symbol_census as census


ROOT = census.ROOT

SYNTHETIC = r'''
#ifndef DEMO_H
#define DEMO_H
//ai: demo marker
#define DEMO_VALUE 1
#define DEMO_ADD(a, b) ((a) + (b))
#define DEMO_MULTI(x) \
    ((x) * 2)
typedef struct Demo {
    int value;
} Demo;
enum DemoMode { DEMO_OFF, DEMO_ON = 3, DEMO_AUTO };
typedef void (*DemoCallback)(int);
extern int gX_DemoExtern;
static int demoStatic;
int demoGlobal = 4;
static inline int demo_inline(int x) { return x + 1; }
int gX_DemoDeclare(int x);
int gX_DemoDefine(int x) {
    const char *fake = "int fake_function(void); enum Fake { A };";
    // int also_fake;
    return x + 1;
}
void (*demoHandlers[2])(int);
extern "C" {
int gX_DemoC(int x);
}
#endif
'''


class CensusTests(unittest.TestCase):
    def test_synthetic_counts(self):
        item = census.analyze_text(SYNTHETIC, "synthetic/demo.h")
        counts = item["counts"]
        self.assertEqual(item["errors"], [])
        self.assertEqual(counts["include_guards"], 1)
        self.assertEqual(counts["macros_object"], 1)
        self.assertEqual(counts["macros_function"], 2)
        self.assertEqual(counts["enums"], 1)
        self.assertEqual(counts["enumerators"], 3)
        self.assertEqual(counts["structs"], 1)
        self.assertEqual(counts["typedefs"], 2)
        self.assertEqual(counts["functions_declared"], 2)
        self.assertEqual(counts["functions_defined"], 2)
        self.assertEqual(counts["functions_static"], 1)
        self.assertEqual(counts["functions_inline"], 1)
        self.assertEqual(counts["globals"], 2)
        self.assertEqual(counts["globals_static"], 1)
        self.assertEqual(counts["extern_decls"], 1)
        self.assertEqual(counts["ai_markers"], 1)
        names = {symbol["name"] for symbol in item["symbols"]}
        self.assertIn("gX_DemoC", names)
        self.assertNotIn("fake_function", names)
        self.assertNotIn("Fake", names)
        self.assertNotIn("also_fake", names)

    def test_function_returning_struct_is_a_function(self):
        text = """
struct Point { int x; int y; };
struct Point make_point(int x, int y);
struct Point make_point(int x, int y) { struct Point p = {x,y}; return p; }
"""
        item = census.analyze_text(text, "synthetic/point.c")
        self.assertEqual(item["counts"]["structs"], 1)
        self.assertEqual(item["counts"]["functions_declared"], 1)
        self.assertEqual(item["counts"]["functions_defined"], 1)
        self.assertIn("make_point", {symbol["name"] for symbol in item["symbols"]})

    def test_macro_continuation_does_not_leak_as_code(self):
        text = """
#define MULTI(x) \\
    ((x) * 2)
typedef struct Demo { int value; } Demo;
"""
        item = census.analyze_text(text, "synthetic/macro.h")
        self.assertEqual(item["counts"]["structs"], 1)
        self.assertEqual(item["counts"]["globals"], 0)

    def test_function_pointer_is_a_variable(self):
        text = """
void (*handlers[2])(int);
int normal(void);
"""
        item = census.analyze_text(text, "synthetic/pointer.c")
        self.assertEqual(item["counts"]["globals"], 1)
        self.assertEqual(item["counts"]["functions_declared"], 1)

    def test_extern_c_block_is_scanned(self):
        item = census.analyze_text(
            'extern "C" {\nint gX_Exported(void);\n}\n',
            "synthetic/api.h")
        self.assertEqual(item["counts"]["functions_declared"], 1)
        self.assertIn("gX_Exported", {symbol["name"] for symbol in item["symbols"]})

    def test_json_and_markdown_are_deterministic(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "src"
            source.mkdir()
            (source / "demo.h").write_text(SYNTHETIC, encoding="utf-8")
            first = census.analyze_repo(root, source)
            second = census.analyze_repo(root, source)
            self.assertEqual(census.render_json(first), census.render_json(second))
            text = census.render_markdown(first)
            self.assertIn("Codebase symbol census", text)
            self.assertIn("demo.h", text)
            self.assertIn("Notes", text)

    def test_baseline_removal_is_reported(self):
        report = {
            "scope": {"include": ["src/"], "exclude": [], "files": 1},
            "totals": {"files": 1, "lines": 1, **{key: 0 for key in census.COUNT_KEYS}},
            "by_subsystem": [],
            "by_file": [],
            "public_api": ["gX_A", "gX_B"],
        }
        baseline = census.baseline_from_report(report)
        report["public_api"] = ["gX_B"]
        findings = census.compare_baseline(report, baseline)
        self.assertTrue(any("gX_A" in finding for finding in findings))

    def test_diff_report_added_and_removed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "src"
            source.mkdir()
            path = source / "demo.c"
            path.write_text("int before(void) { return 1; }\n", encoding="utf-8")
            git = ["git", "-C", str(root)]
            subprocess.run(git + ["init"], check=True, capture_output=True)
            subprocess.run(git + ["add", "src/demo.c"], check=True,
                           capture_output=True)
            #ai: isolate the disposable repo from global commit signing/config.
            subprocess.run(git + ["-c", "user.name=Census",
                                  "-c", "user.email=census@example.invalid",
                                  "-c", "commit.gpgsign=false",
                                  "commit", "-m", "base"], check=True,
                           capture_output=True)
            path.write_text("int after(void) { return 2; }\n", encoding="utf-8")
            diff = census.diff_report(root, source, "HEAD")
            self.assertEqual([item["name"] for item in diff["added"]], ["after"])
            self.assertEqual([item["name"] for item in diff["removed"]], ["before"])

    def test_real_source_floor(self):
        report = census.analyze_repo(ROOT, ROOT / "src")
        self.assertEqual(report["parse_errors"], [])
        self.assertGreaterEqual(report["totals"]["files"], 400)
        self.assertGreaterEqual(report["totals"]["functions"], 3000)
        self.assertGreaterEqual(report["totals"]["types"], 500)
        self.assertGreaterEqual(len(report["public_api"]), 500)


if __name__ == "__main__":
    unittest.main()
