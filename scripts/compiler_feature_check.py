#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: compiler capability gate — the build probes flags/features in
#   cmake/CompilerFeatures.cmake; this asserts the required set is present
#   instead of silently falling back, binds the type/warning probes to the
#   configured toolchain recorded in the report, and independently compiles
#   the alias size/bool-identity contract.
# [ai: idea=GX-I268] also verifies GNU11/C++11 modes, C/C++ warning enforcement
#   with negative fixtures, and the probed Release size tiers.
"""Check the configured compiler's capabilities and type contract.

Reads `build/generated/compiler_features.txt` (written by CMake) and compiles
a small probe that includes `src/common/types/primary.h`. Exits non-zero when
a required feature is missing, the compiler is unsupported, the configured
C/C++ driver/mode is not recorded, warning errors are not enforced, a type-size
/ `gX_I1` bool identity assertion fails, or no Release size tier is available.
"""

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REPORT = ROOT / "build" / "generated" / "compiler_features.txt"
SUPPORTED_IDS = {"GNU", "Clang", "AppleClang"}
REQUIRED = (
    "c11_static_assert",
    "c11_thread_local",
    "c11_generic",
    "c11_atomics",
    "gnuc_atomic",
    "stdatomic",
    "builtin_expect",
    "werror_bool_operation",
    "werror_pointer_to_int",
    "werror_int_to_pointer",
    "quality_common",
    "attr_format",
    "attr_visibility",
    "builtin_popcount",
    "builtin_return_address",
    "noreturn",
)
REQUIRED_FLAGS = (
    "-Werror=bool-operation",
    "-Werror=pointer-to-int-cast",
    "-Werror=int-to-pointer-cast",
    "-Wformat=2",
    "-Wundef",
    "-Werror=format",
    "-fno-common",
)
CXX_REQUIRED_FLAGS = (
    "-Werror=bool-operation",
    "-Werror=int-to-pointer-cast",
)
EXPECTED_C_MODE = "gnu11"
EXPECTED_CXX_MODE = "c++11"
UNKNOWN_OPTION_MARKERS = (
    "unknown warning option",
    "unrecognized command-line option",
    "unknown argument",
    "unsupported option",
)

PROBE = r"""
#include "common/types/primary.h"
#if !defined(__STDC_VERSION__) || __STDC_VERSION__ < 201112L
#error "C11 language mode required"
#endif
_Static_assert(sizeof(gX_I1) == 1, "gX_I1 size");
_Static_assert(sizeof(gX_I8) == 1, "gX_I8 size");
_Static_assert(sizeof(gX_I16) == 2, "gX_I16 size");
_Static_assert(sizeof(gX_I32) == 4, "gX_I32 size");
_Static_assert(sizeof(gX_I64) == 8, "gX_I64 size");
_Static_assert(sizeof(gX_F32) == 4, "gX_F32 size");
_Static_assert(sizeof(gX_F64) == 8, "gX_F64 size");
_Static_assert(_Generic((gX_I1)0, _Bool: 1, default: 0), "gX_I1 is not bool");
int main(void) { return 0; }
"""

PROBE_CXX = r"""
#if !defined(__cplusplus) || __cplusplus < 201103L
#error "C++11 language mode required"
#endif
static_assert(sizeof(bool) == 1, "bool size");
int main() { return 0; }
"""

C_WARNING_FIXTURES = {
    "bool-operation":
        "int gx_probe_bool_op(_Bool b) { return ~b; }\n",
    "bool-compare":
        "int gx_probe_bool_cmp(_Bool b) { return b == 2; }\n",
    "pointer-to-int-cast":
        "int gx_probe_ptr_int(void *p) { return (int)p; }\n",
    "int-to-pointer-cast":
        "void *gx_probe_int_ptr(int x) { return (void *)x; }\n",
    "format":
        '#include <stdio.h>\n'
        'int gx_probe_format(void) { return printf("%d", "x"); }\n',
    "tautological-constant-out-of-range-compare":
        "int gx_probe_taut(int x) { return x == (1LL << 40); }\n",
}

CXX_WARNING_FIXTURES = {
    "bool-operation":
        "bool gx_probe_bool_op(bool b) { return ~b; }\n",
    "bool-compare":
        "int gx_probe_bool_cmp(bool b) { return b == 2; }\n",
    "int-to-pointer-cast":
        "void *gx_probe_int_ptr(int x) { return (void *)x; }\n",
    "pointer-to-int-cast":
        "int gx_probe_ptr_int(void *p) { return (int)p; }\n",
}


def parse_report(path):
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    return values


def probe_environment():
    environment = dict(os.environ)
    environment["LC_ALL"] = "C"
    environment["LANG"] = "C"
    return environment


def run_probe(compiler, flags, source, suffix):
    scratch = os.environ.get("GX_SCRATCH", "/tmp/opencode")
    with tempfile.TemporaryDirectory(prefix="gx_type_probe_",
                                     dir=scratch) as directory:
        path = Path(directory) / ("probe" + suffix)
        path.write_text(source, encoding="utf-8")
        result = subprocess.run(
            [compiler] + list(flags) + ["-fsyntax-only", str(path)],
            capture_output=True, text=True, check=False,
            env=probe_environment())
        return result.returncode, (result.stderr or "").strip()


def configured_probe(values, cxx=False, override=None):
    key = "compiler_cxx_path" if cxx else "compiler_path"
    path = (override if override else values.get(key, "")).strip()
    if not path:
        raise ValueError("report missing configured compiler path: %s" % key)
    flags = []
    cid = values.get("compiler_cxx_id" if cxx else "compiler_id", "")
    target_key = "compiler_cxx_target" if cxx else "compiler_target"
    target = values.get(target_key, "").strip()
    if target and cid in ("Clang", "AppleClang"):
        flags.append("--target=" + target)
    sysroot = values.get("compiler_sysroot", "").strip()
    if sysroot:
        flags.append("--sysroot=" + sysroot)
    return path, flags


def language_mode_flag(values, cxx=False):
    key = "cxx_language_mode" if cxx else "c_language_mode"
    mode = values.get(key, "").strip()
    if not mode:
        raise ValueError("report missing language mode: %s" % key)
    return "-std=" + mode


def positive_probe_error(compiler, flags, source, suffix, probe=None):
    runner = probe or run_probe
    returncode, stderr = runner(compiler, flags, source, suffix)
    if returncode != 0:
        return stderr or ("probe exited %d" % returncode)
    return None


def enforcement_error(compiler, base_flags, warning, source, suffix,
                      probe=None):
    runner = probe or run_probe
    baseline_rc, _ = runner(compiler, base_flags, source, suffix)
    flagged_rc, flagged_err = runner(
        compiler, list(base_flags) + ["-Werror=" + warning], source, suffix)
    if flagged_rc == 0:
        return "warning %s is not an error" % warning
    lowered = flagged_err.lower()
    if any(marker in lowered for marker in UNKNOWN_OPTION_MARKERS):
        return "warning %s probe reported an invalid option" % warning
    if "error:" not in lowered:
        return "warning %s probe did not emit a compiler error" % warning
    if baseline_rc == 0 and "werror" not in lowered:
        return "warning %s was not promoted by -Werror" % warning
    return None


def collect_failures(values, cc_override=None, cxx_override=None, probe=None):
    compiler = values.get("compiler_id", "")
    failures = []
    if compiler not in SUPPORTED_IDS:
        failures.append("unsupported compiler id '%s' (supported: %s)" % (
            compiler, ", ".join(sorted(SUPPORTED_IDS))))
    cxx_compiler = values.get("compiler_cxx_id", "")
    if cxx_compiler not in SUPPORTED_IDS:
        failures.append("unsupported C++ compiler id '%s' (supported: %s)" % (
            cxx_compiler, ", ".join(sorted(SUPPORTED_IDS))))
    for feature in REQUIRED:
        if values.get(feature) != "1":
            failures.append("missing compiler feature: %s" % feature)
    if compiler == "GNU":
        if values.get("werror_bool_compare") != "1":
            failures.append("missing GNU bool-compare error")
        if values.get("quality_gnu") != "1":
            failures.append("missing GNU quality warnings")
    elif values.get("tautological") != "1":
        failures.append("missing Clang tautological comparison error")

    enabled_flags = set(values.get("c_flags", "").split(";")) - {""}
    if ("-Wimplicit-fallthrough=5" not in enabled_flags
            and "-Wimplicit-fallthrough" not in enabled_flags):
        failures.append("gX target is missing implicit-fallthrough warnings")
    required_flags = list(REQUIRED_FLAGS)
    if compiler == "GNU":
        required_flags.append("-Werror=bool-compare")
    else:
        required_flags.append(
            "-Werror=tautological-constant-out-of-range-compare")
    for flag in required_flags:
        if flag not in enabled_flags:
            failures.append("gX target is missing flag: %s" % flag)

    cxx_flags = set(values.get("cxx_flags", "").split(";")) - {""}
    for flag in CXX_REQUIRED_FLAGS:
        if flag not in cxx_flags:
            failures.append("gX C++ target is missing flag: %s" % flag)

    c_mode = values.get("c_language_mode", "")
    if c_mode != EXPECTED_C_MODE:
        failures.append("configured C language mode '%s' is not %s" % (
            c_mode or "?", EXPECTED_C_MODE))
    cxx_mode = values.get("cxx_language_mode", "")
    if cxx_mode != EXPECTED_CXX_MODE:
        failures.append("configured C++ language mode '%s' is not %s" % (
            cxx_mode or "?", EXPECTED_CXX_MODE))

    if values.get("release_os_tier") != "Os":
        failures.append("Release -Os size tier is unavailable")
    if values.get("release_tiny_tier") not in ("Oz", "Os"):
        failures.append("Release -Oz/-Os size tier is unavailable")

    cc_path = cc_flags = None
    cxx_path = cxx_flags_base = None
    try:
        cc_path, cc_flags = configured_probe(values, False, cc_override)
    except ValueError as error:
        failures.append(str(error))
    try:
        cxx_path, cxx_flags_base = configured_probe(values, True, cxx_override)
    except ValueError as error:
        failures.append(str(error))

    if cc_path and c_mode == EXPECTED_C_MODE:
        runner = probe or run_probe
        returncode, stderr = runner(
            cc_path, cc_flags + ["-std=" + c_mode, "-I", str(ROOT / "src")],
            PROBE, ".c")
        if returncode != 0:
            failures.append("type probe failed: %s" % (stderr or "exit %d"
                                                       % returncode))
    if cxx_path and cxx_mode == EXPECTED_CXX_MODE:
        error = positive_probe_error(
            cxx_path, cxx_flags_base + ["-std=" + cxx_mode], PROBE_CXX,
            ".cpp", probe=probe)
        if error:
            failures.append("C++ language probe failed: %s" % error)

    if cc_path and c_mode == EXPECTED_C_MODE:
        base_flags = cc_flags + ["-std=" + c_mode]
        required_warnings = [
            flag.split("=", 1)[1] for flag in required_flags
            if flag.startswith("-Werror=")]
        for warning in required_warnings:
            source = C_WARNING_FIXTURES.get(warning)
            if source is None:
                failures.append(
                    "missing C warning enforcement fixture: %s" % warning)
                continue
            error = enforcement_error(
                cc_path, base_flags, warning, source, ".c", probe=probe)
            if error:
                failures.append("C warning %s: %s" % (warning, error))
    if cxx_path and cxx_mode == EXPECTED_CXX_MODE:
        base_flags = cxx_flags_base + ["-std=" + cxx_mode]
        for flag in sorted(cxx_flags):
            if not flag.startswith("-Werror="):
                continue
            warning = flag.split("=", 1)[1]
            source = CXX_WARNING_FIXTURES.get(warning)
            if source is None:
                failures.append(
                    "missing C++ warning enforcement fixture: %s" % warning)
                continue
            error = enforcement_error(
                cxx_path, base_flags, warning, source, ".cpp", probe=probe)
            if error:
                failures.append("C++ warning %s: %s" % (warning, error))
    return failures


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--cc", default=None,
                        help="override the report's configured C compiler")
    parser.add_argument("--cxx", default=None,
                        help="override the report's configured C++ compiler")
    args = parser.parse_args(argv)

    if not args.report.is_file():
        print("COMPILER_CHECK: FAIL — %s missing; configure the build first"
              % args.report)
        return 2
    values = parse_report(args.report)
    failures = collect_failures(values, args.cc, args.cxx)

    print("COMPILER_CHECK: compiler=%s %s (%s)" % (
        values.get("compiler_id", "?") or "?",
        values.get("compiler_version", "?") or "?", args.report))
    if failures:
        for failure in failures:
            print("  FAIL %s" % failure)
        print("COMPILER_CHECK: FAIL")
        return 1
    optional = [
        name for name in ("sanitize_address", "sanitize_undefined", "fno_common",
                          "lto", "coverage", "stack_protector", "has_include",
                          "alignas", "function_sections", "data_sections",
                          "file_prefix_map", "gc_sections")
        if values.get(name) == "1"
    ]
    print("COMPILER_CHECK: PASS — C11 atomics/thread-local/_Generic, GNU atomics, "
          "quality warning errors and target flags are enabled")
    print("  toolchain: c=%s cxx=%s modes=%s/%s" % (
        values.get("compiler_path", "?"), values.get("compiler_cxx_path", "?"),
        values.get("c_language_mode", "?"),
        values.get("cxx_language_mode", "?")))
    print("  release tiers: os=%s tiny=%s sections=%s gc_sections=%s "
          "prefix_map=%s" % (
              values.get("release_os_tier", "?"),
              values.get("release_tiny_tier", "?"),
              values.get("function_sections", "?") + "/" +
              values.get("data_sections", "?"),
              values.get("gc_sections", "?"),
              values.get("file_prefix_map", "?")))
    print("  optional capabilities: %s" % (", ".join(optional) or "none"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
