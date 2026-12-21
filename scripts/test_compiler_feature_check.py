#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

# [ai: idea=GX-I268] display-free controls for configured-toolchain binding,
#   language modes, warning enforcement and probed Release flags.

import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import compiler_feature_check as check


ROOT = Path(__file__).resolve().parents[1]


def valid_report(compiler="GNU"):
    c_flags = list(check.REQUIRED_FLAGS) + [
        "-Wimplicit-fallthrough", "-Werror=implicit-fallthrough"]
    if compiler == "GNU":
        c_flags.append("-Werror=bool-compare")
        cxx_flags = [
            "-Werror=bool-compare", "-Werror=bool-operation",
            "-Werror=int-to-pointer-cast"]
    else:
        c_flags.append("-Werror=tautological-constant-out-of-range-compare")
        cxx_flags = [
            "-Werror=bool-operation", "-Werror=pointer-to-int-cast",
            "-Werror=int-to-pointer-cast"]
    values = {
        "compiler_id": compiler,
        "compiler_version": "test",
        "compiler_cxx_id": compiler,
        "compiler_cxx_version": "test",
        "werror_bool_compare": "1" if compiler == "GNU" else "0",
        "quality_common": "1",
        "quality_gnu": "1" if compiler == "GNU" else "0",
        "tautological": "0" if compiler == "GNU" else "1",
        "compiler_path": "/opt/toolchain/bin/gcc",
        "compiler_cxx_path": "/opt/toolchain/bin/g++",
        "compiler_target": "",
        "compiler_cxx_target": "",
        "compiler_sysroot": "",
        "c_language_mode": "gnu11",
        "cxx_language_mode": "c++11",
        "release_os_tier": "Os",
        "release_tiny_tier": "Oz",
        "c_flags": ";".join(c_flags),
        "cxx_flags": ";".join(cxx_flags),
    }
    for feature in check.REQUIRED:
        values[feature] = "1"
    return values


def fake_probe(compiler, flags, source, suffix):
    if "common/types/primary.h" in source or "__cplusplus" in source:
        return 0, ""
    if any(flag.startswith("-Werror=") for flag in flags):
        warning = next(flag.split("=", 1)[1] for flag in flags
                       if flag.startswith("-Werror="))
        return 1, "error: probe failed [-Werror=%s]" % warning
    return 0, ""


class CompilerFeatureCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.makefile = (ROOT / "Makefile").read_text()
        cls.manifest = (ROOT / "scripts/fixtures/check_cpu_tests.txt").read_text()
        cls.cmakelists = (ROOT / "CMakeLists.txt").read_text()
        cls.flags_cmake = (ROOT / "cmake/CompilerFlags.cmake").read_text()
        cls.features_cmake = (ROOT / "cmake/CompilerFeatures.cmake").read_text()
        cls.script = (ROOT / "scripts/compiler_feature_check.py").read_text()
        cls.macros = (ROOT / "src/common/macros.h").read_text()
        cls.readme = (ROOT / "readme.txt").read_text()

    def test_parse_report_and_configured_toolchain(self):
        with tempfile.TemporaryDirectory(dir="/tmp/opencode") as directory:
            report = Path(directory) / "report.txt"
            report.write_text("compiler_id=GNU\ncompiler_path=/x/gcc\n"
                              "empty=\n", encoding="utf-8")
            values = check.parse_report(report)
        self.assertEqual(values["compiler_path"], "/x/gcc")
        self.assertEqual(values["empty"], "")
        path, flags = check.configured_probe(values)
        self.assertEqual(path, "/x/gcc")
        self.assertEqual(flags, [])
        values.update({
            "compiler_id": "Clang",
            "compiler_target": "aarch64-linux-gnu",
            "compiler_sysroot": "/sysroot",
        })
        path, flags = check.configured_probe(values)
        self.assertEqual(path, "/x/gcc")
        self.assertEqual(flags, ["--target=aarch64-linux-gnu",
                                 "--sysroot=/sysroot"])
        values["compiler_id"] = "GNU"
        _, flags = check.configured_probe(values)
        self.assertEqual(flags, ["--sysroot=/sysroot"])
        with self.assertRaisesRegex(ValueError, "compiler_cxx_path"):
            check.configured_probe({"compiler_id": "GNU"}, cxx=True)
        self.assertEqual(check.language_mode_flag(
            {"c_language_mode": "gnu11"}), "-std=gnu11")
        self.assertEqual(check.language_mode_flag(
            {"cxx_language_mode": "c++11"}, cxx=True), "-std=c++11")

    def test_binding_uses_report_compiler_not_environment(self):
        seen = []

        def recording_probe(compiler, flags, source, suffix):
            seen.append(compiler)
            return fake_probe(compiler, flags, source, suffix)

        environment = {"CC": "/wrong/env/gcc", "CXX": "/wrong/env/g++"}
        with mock.patch.dict(os.environ, environment):
            failures = check.collect_failures(
                valid_report(), probe=recording_probe)
        self.assertEqual(failures, [])
        self.assertIn("/opt/toolchain/bin/gcc", seen)
        self.assertIn("/opt/toolchain/bin/g++", seen)
        self.assertNotIn("/wrong/env/gcc", seen)
        self.assertNotIn("/wrong/env/g++", seen)

    def test_collect_accepts_gnu_and_clang_reports(self):
        self.assertEqual(check.collect_failures(
            valid_report("GNU"), probe=fake_probe), [])
        self.assertEqual(check.collect_failures(
            valid_report("Clang"), probe=fake_probe), [])

    def test_collect_rejects_wrong_toolchain_mode_and_tier(self):
        missing = valid_report()
        del missing["compiler_path"]
        failures = check.collect_failures(missing, probe=fake_probe)
        self.assertTrue(any("missing configured compiler path" in item
                            for item in failures))
        wrong_mode = valid_report()
        wrong_mode["c_language_mode"] = "gnu99"
        failures = check.collect_failures(wrong_mode, probe=fake_probe)
        self.assertTrue(any("C language mode" in item for item in failures))
        wrong_cxx_mode = valid_report()
        wrong_cxx_mode["cxx_language_mode"] = "c++98"
        failures = check.collect_failures(wrong_cxx_mode, probe=fake_probe)
        self.assertTrue(any("C++ language mode" in item for item in failures))
        no_tier = valid_report()
        no_tier["release_os_tier"] = "none"
        no_tier["release_tiny_tier"] = "none"
        failures = check.collect_failures(no_tier, probe=fake_probe)
        self.assertTrue(any("Release -Os size tier" in item
                            for item in failures))
        self.assertTrue(any("Release -Oz/-Os size tier" in item
                            for item in failures))
        no_cxx = valid_report()
        no_cxx["cxx_flags"] = "-Werror=bool-operation"
        failures = check.collect_failures(no_cxx, probe=fake_probe)
        self.assertTrue(any("C++ target is missing flag" in item
                            for item in failures))

    def test_enforcement_error_contract(self):
        self.assertIsNone(check.enforcement_error(
            "cc", ["-std=gnu11"], "bool-operation", "src", ".c",
            probe=lambda compiler, flags, source, suffix: (
                (0, "") if not any(flag.startswith("-Werror=")
                                   for flag in flags)
                else (1, "error: bad [-Werror=bool-operation]"))))
        self.assertIn("not an error", check.enforcement_error(
            "cc", ["-std=gnu11"], "bool-operation", "src", ".c",
            probe=lambda *args: (0, "")))
        self.assertIn("invalid option", check.enforcement_error(
            "cc", ["-std=gnu11"], "bool-operation", "src", ".c",
            probe=lambda compiler, flags, source, suffix: (
                (0, "") if not any(flag.startswith("-Werror=")
                                   for flag in flags)
                else (1, "error: unknown warning option"))))
        self.assertIn("not promoted", check.enforcement_error(
            "cc", ["-std=gnu11"], "bool-operation", "src", ".c",
            probe=lambda compiler, flags, source, suffix: (
                (0, "") if not any(flag.startswith("-Werror=")
                                   for flag in flags)
                else (1, "error: no tag"))))
        self.assertIsNone(check.enforcement_error(
            "c++", ["-std=c++11"], "pointer-to-int-cast", "src", ".cpp",
            probe=lambda compiler, flags, source, suffix: (
                (1, "error: cast loses information"))))

    def test_cmake_and_source_contracts(self):
        self.assertIn("cmake_minimum_required(VERSION 3.25)",
                      self.cmakelists)
        self.assertNotIn("cmake_minimum_required(VERSION 3.10)",
                         self.cmakelists)
        self.assertIn("CMake >= 3.25", self.readme)
        self.assertIn("${GX_RELEASE_OS_OPTION}", self.cmakelists)
        self.assertIn("${GX_RELEASE_TINY_OPTION}", self.cmakelists)
        self.assertNotIn('COMPILE_OPTIONS "$<$<CONFIG:Release>:-Os>"',
                         self.cmakelists)
        self.assertNotIn('COMPILE_OPTIONS "$<$<CONFIG:Release>:-Oz>"',
                         self.cmakelists)
        mode_position = self.flags_cmake.index('set(GX_C_LANGUAGE_MODE "gnu11")')
        include_position = self.flags_cmake.index("include(CompilerFeatures)")
        self.assertLess(mode_position, include_position)
        for needle in (
                "GX_HAVE_FUNCTION_SECTIONS_C", "GX_HAVE_GC_SECTIONS_C",
                "GX_HAVE_FILE_PREFIX_MAP_C"):
            self.assertIn(needle, self.flags_cmake)
        for needle in (
                'check_c_compiler_flag("-Os"', 'check_c_compiler_flag("-Oz"',
                "ffile-prefix-map", "Wl,--gc-sections",
                "GX_RELEASE_OS_TIER", "GX_RELEASE_TINY_TIER",
                "compiler_path=${CMAKE_C_COMPILER}",
                "compiler_cxx_path=${CMAKE_CXX_COMPILER}",
                "compiler_target=${CMAKE_C_COMPILER_TARGET}",
                "compiler_sysroot=${CMAKE_SYSROOT}",
                "c_language_mode=${GX_C_LANGUAGE_MODE}",
                "release_tiny_tier=${GX_RELEASE_TINY_TIER}"):
            self.assertIn(needle, self.features_cmake)
        self.assertNotIn('os.environ.get("CC"', self.script)
        self.assertIn("compiler_path", self.script)
        self.assertIn("C_WARNING_FIXTURES", self.script)
        self.assertIn("CXX_WARNING_FIXTURES", self.script)
        self.assertIn("--cc", self.script)

    def test_clang_safe_size_tier_attributes(self):
        self.assertIn("__has_attribute(noinline)", self.macros)
        self.assertIn("__has_attribute(optimize)", self.macros)
        self.assertIn("defined(__GNUC__) && !defined(__clang__)",
                      self.macros)
        self.assertIn('GX_OPTIMIZE_OS __attribute__((optimize("Os")))',
                      self.macros)
        for relative in (
                "src/rhi/rhi_caps.c", "src/renderer/gfx/shader.c",
                "src/renderer/gfx/light.c", "src/renderer/gfx/model.c"):
            text = (ROOT / relative).read_text()
            self.assertNotIn('__attribute__((noinline, optimize("Os")))',
                             text)
        for relative in (
                "src/renderer/gfx/animation.c", "src/renderer/gfx/glb_loader.c",
                "src/tools/gfx/gfx_editor.cpp"):
            text = (ROOT / relative).read_text()
            self.assertIn(
                '#if defined(__GNUC__) && !defined(__clang__)\n'
                '#pragma GCC optimize("Os")', text)
        model = (ROOT / "src/renderer/gfx/model.c").read_text()
        self.assertIn("#define GX_MODEL_SIZE_TIER GX_OPTIMIZE_OS", model)

    def test_manifest_wires_contract(self):
        self.assertIn("test_compiler_feature_check.py", self.manifest)


if __name__ == "__main__":
    unittest.main()
