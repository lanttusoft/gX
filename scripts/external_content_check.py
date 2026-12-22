#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

# [ai: idea=GX-I275] external-content admission audit (Astra hardening A2):
#   static checks that presets, path overrides and glTF sidecars use the shared
#   admission module, plus a native harness over admission.c/platform.c for
#   schemes, traversal, pseudo-roots, symlink escapes, regular files and caps.
"""Audit shared external-content admission rules and run native probes."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
HARNESS_SOURCE = r'''
#include "common/admission.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int errors = 0;

static void check(int condition, const char *label)
{
    if (!condition) {
        printf("FAIL: %s\n", label);
        errors++;
    }
}

static int join_path(char *out, size_t size, const char *left,
    const char *right)
{
    int written = snprintf(out, size, "%s/%s", left, right);
    return written > 0 && (size_t)written < size;
}

int main(int argc, char **argv)
{
    if (argc != 2) {
        printf("FAIL: usage: harness <work-directory>\n");
        return 2;
    }
    char root[1024], outside[1024], path[2048], out[2048];
    if (!join_path(root, sizeof(root), argv[1], "root")
        || !join_path(outside, sizeof(outside), argv[1], "outside")) {
        printf("FAIL: work directory path too long\n");
        return 2;
    }

    check(gX_Admission_HasScheme("https://example/a.png"),
        "reject https scheme");
    check(gX_Admission_HasScheme("data:image/png;base64,AAAA"),
        "reject data scheme");
    check(gX_Admission_HasScheme("file:/tmp/a.png"), "reject file scheme");
    check(!gX_Admission_HasScheme("C:\\work\\a.png"),
        "drive path is not a scheme");
    check(!gX_Admission_HasScheme("resources/a.png"),
        "relative path is not a scheme");

    check(gX_Admission_IsAbsoluteLocal("/tmp/a.png"),
        "posix absolute");
    check(gX_Admission_IsAbsoluteLocal("C:\\work\\a.png"),
        "windows absolute");
    check(gX_Admission_IsAbsoluteLocal("C:/work/a.png"),
        "windows forward absolute");
    check(!gX_Admission_IsAbsoluteLocal("relative/a.png"),
        "relative is not absolute");
    check(!gX_Admission_IsAbsoluteLocal(""), "empty is not absolute");

    check(gX_Admission_IsForbiddenRoot("/proc"), "reject /proc root");
    check(gX_Admission_IsForbiddenRoot("/proc/self/status"),
        "reject /proc child");
    check(gX_Admission_IsForbiddenRoot("/sys/class"),
        "reject /sys child");
    check(gX_Admission_IsForbiddenRoot("/dev/null"), "reject /dev child");
    check(!gX_Admission_IsForbiddenRoot("/proc2/file"),
        "boundary sibling not forbidden");
    check(!gX_Admission_IsForbiddenRoot("/tmp/dev/file"),
        "nested dev name not forbidden");

    check(gX_Admission_HasTraversal("../asset.png"),
        "leading traversal");
    check(gX_Admission_HasTraversal("a/../b.png"),
        "middle traversal");
    check(gX_Admission_HasTraversal("a\\..\\b.png"),
        "backslash traversal");
    check(!gX_Admission_HasTraversal("..hidden.png"),
        "dot-prefixed name is safe");
    check(!gX_Admission_HasTraversal("a/..b/c"), "embedded dots safe");

    check(gX_Admission_IsRelativeLocal("asset.bin"),
        "relative local file");
    check(gX_Admission_IsRelativeLocal("sub/nested.bin"),
        "relative local nested");
    check(!gX_Admission_IsRelativeLocal("../escape.bin"),
        "relative rejects traversal");
    check(!gX_Admission_IsRelativeLocal("/abs.bin"),
        "relative rejects slash absolute");
    check(!gX_Admission_IsRelativeLocal("\\abs.bin"),
        "relative rejects backslash absolute");
    check(!gX_Admission_IsRelativeLocal("C:/abs.bin"),
        "relative rejects drive absolute");
    check(!gX_Admission_IsRelativeLocal("http://host/a.bin"),
        "relative rejects url");
    check(!gX_Admission_IsRelativeLocal("data:text/plain,x"),
        "relative rejects data");
    check(!gX_Admission_IsRelativeLocal("stream:a.bin"),
        "relative rejects colon");
    check(!gX_Admission_IsRelativeLocal(""), "relative rejects empty");

    check(gX_Admission_WithinRoot("/tmp/a/model.png", "/tmp/a"),
        "within root");
    check(gX_Admission_WithinRoot("/tmp/a", "/tmp/a/"),
        "root itself");
    check(!gX_Admission_WithinRoot("/tmp/ab/model.png", "/tmp/a"),
        "sibling prefix rejected");
    check(gX_Admission_WithinRoot("/etc/file", "/"),
        "filesystem root");
    check(gX_Admission_WithinRoot("C:\\work\\file.png", "C:\\work"),
        "windows separators");
    check(gX_Admission_WithinRoot("C:\\work\\file.png", "C:\\"),
        "windows drive root");
    check(!gX_Admission_WithinRoot("C:\\workshop\\file.png", "C:\\work"),
        "windows sibling prefix rejected");
    check(!gX_Admission_WithinRoot(NULL, "/tmp"),
        "null candidate rejected");
    check(!gX_Admission_WithinRoot("/tmp/a", ""),
        "empty root rejected");

    if (!join_path(path, sizeof(path), root, "asset.bin")
        || !join_path(out, sizeof(out), root, "dir")) {
        printf("FAIL: fixture path construction\n");
        return 2;
    }
    check(gX_Admission_RegularFile(path, 10, out, sizeof(out)),
        "regular file admitted at exact cap");
    check(strstr(out, "/root/asset.bin") != NULL,
        "resolved regular file path");
    check(!gX_Admission_RegularFile(path, 5, out, sizeof(out)),
        "regular file rejected over cap");
    check(!gX_Admission_RegularFile("/proc/self/status", 0,
        out, sizeof(out)), "forbidden regular file rejected");
    check(!gX_Admission_RegularFile("https://example/a.bin", 0,
        out, sizeof(out)), "scheme regular file rejected");
    if (!join_path(path, sizeof(path), root, "dir")) return 2;
    check(!gX_Admission_RegularFile(path, 0, out, sizeof(out)),
        "directory rejected by regular file admission");
    check(gX_Admission_Directory(path, out, sizeof(out)),
        "directory admitted");
    check(!gX_Admission_Directory("/proc", out, sizeof(out)),
        "forbidden directory rejected");
    check(!gX_Admission_Directory("/proc/self", out, sizeof(out)),
        "forbidden directory child rejected");
    if (!join_path(path, sizeof(path), root, "asset.bin")) return 2;
    check(!gX_Admission_Directory(path, out, sizeof(out)),
        "regular file rejected by directory admission");

    gX_I32 result = gX_Admission_InRoot(root, "asset.bin", 10,
        out, sizeof(out));
    check(result == GX_ADMISSION_ACCEPTED, "in-root accepted");
    check(strstr(out, "/root/asset.bin") != NULL,
        "in-root resolved output");
    check(gX_Admission_InRoot(root, "sub/nested.bin", 0,
        out, sizeof(out)) == GX_ADMISSION_ACCEPTED,
        "in-root nested accepted");
    check(gX_Admission_InRoot(root, "missing.bin", 0,
        out, sizeof(out)) == GX_ADMISSION_ABSENT,
        "in-root missing is absent");
    check(gX_Admission_InRoot(root, "../outside/secret.bin", 0,
        out, sizeof(out)) == GX_ADMISSION_REJECTED,
        "in-root traversal rejected");
    check(gX_Admission_InRoot(root, "a\\..\\..\\outside\\secret.bin", 0,
        out, sizeof(out)) == GX_ADMISSION_REJECTED,
        "in-root backslash traversal rejected");
    check(gX_Admission_InRoot(root, "/etc/passwd", 0,
        out, sizeof(out)) == GX_ADMISSION_REJECTED,
        "in-root absolute rejected");
    check(gX_Admission_InRoot(root, "C:/outside.bin", 0,
        out, sizeof(out)) == GX_ADMISSION_REJECTED,
        "in-root drive rejected");
    check(gX_Admission_InRoot(root, "http://example/a.bin", 0,
        out, sizeof(out)) == GX_ADMISSION_REJECTED,
        "in-root scheme rejected");
#ifndef _WIN32
    check(gX_Admission_InRoot(root, "escape.bin", 0,
        out, sizeof(out)) == GX_ADMISSION_REJECTED,
        "in-root symlink escape rejected");
    check(gX_Admission_InRoot(root, "linkdir/secret.bin", 0,
        out, sizeof(out)) == GX_ADMISSION_REJECTED,
        "in-root symlinked directory escape rejected");
#endif
    check(gX_Admission_InRoot(root, "dir", 0,
        out, sizeof(out)) == GX_ADMISSION_REJECTED,
        "in-root directory target rejected");
    check(gX_Admission_InRoot(root, "asset.bin", 5,
        out, sizeof(out)) == GX_ADMISSION_REJECTED,
        "in-root size cap rejected");
    check(gX_Admission_InRoot(root, "asset.bin", 10,
        out, 4) == GX_ADMISSION_REJECTED,
        "in-root tiny output buffer rejected");
    check(gX_Admission_InRoot("/proc", "self/status", 0,
        out, sizeof(out)) == GX_ADMISSION_REJECTED,
        "in-root forbidden root rejected");
    if (!join_path(path, sizeof(path), root, "asset.bin")) return 2;
    check(gX_Admission_InRoot(path, "other.bin", 0,
        out, sizeof(out)) == GX_ADMISSION_REJECTED,
        "in-root non-directory root rejected");

    printf("EXTERNAL_CONTENT_HARNESS: %s errors=%d\n",
        errors ? "FAIL" : "PASS", errors);
    return errors ? 1 : 0;
}
'''


def static_findings(root=ROOT):
    root = Path(root)
    findings = []

    def read(relative):
        path = root / relative
        if not path.is_file():
            findings.append(f"missing {relative}")
            return ""
        return path.read_text(encoding="utf-8")

    admission_h = read("src/common/admission.h")
    admission_c = read("src/common/admission.c")
    schema = read("src/renderer/gfx/schema.c")
    path_c = read("src/common/path.c")
    glb = read("src/renderer/gfx/glb_loader.c")
    cmake = read("CMakeLists.txt")

    for token in (
            "gX_Admission_HasScheme", "gX_Admission_IsAbsoluteLocal",
            "gX_Admission_IsForbiddenRoot", "gX_Admission_HasTraversal",
            "gX_Admission_IsRelativeLocal", "gX_Admission_WithinRoot",
            "gX_Admission_RegularFile", "gX_Admission_Directory",
            "gX_Admission_InRoot"):
        if token not in admission_h:
            findings.append(f"admission.h missing declaration {token}")
    for token in (
            "gX_Platform_RealPath", "S_ISREG", "S_ISDIR",
            "errno == ENOENT || errno == ENOTDIR",
            "/proc", "/sys", "/dev", "GX_ADMISSION_REJECTED",
            "GX_ADMISSION_ABSENT", "GX_ADMISSION_ACCEPTED"):
        if token not in admission_c:
            findings.append(f"admission.c missing contract token {token}")
    for token in (
            "gX_Admission_RegularFile", "gX_Admission_Directory",
            "gX_Admission_IsRelativeLocal", "gX_Admission_IsAbsoluteLocal"):
        if token not in schema:
            findings.append(f"schema.c does not use {token}")
    for token in (
            "gfx_preset_url", "gfx_preset_forbidden_path",
            "gfx_preset_regular_file", "gfx_preset_dir_real"):
        if token in schema:
            findings.append(f"schema.c retains duplicate helper {token}")
    for token in (
            "gX_Admission_Directory", "gX_Admission_InRoot",
            "gX_Admission_WithinRoot", "gX_Admission_HasTraversal",
            "gX_Admission_IsRelativeLocal", "gX_Admission_IsAbsoluteLocal"):
        if token not in path_c:
            findings.append(f"path.c does not use {token}")
    if "path_has_traversal" in path_c:
        findings.append("path.c retains duplicate traversal helper")
    if "gX_Admission_InRoot" not in glb:
        findings.append("glb_loader.c does not use gX_Admission_InRoot")
    for token in ("glb_image_uri_lexically_safe", "glb_path_within_root"):
        if token in glb:
            findings.append(f"glb_loader.c retains duplicate helper {token}")
    if "src/common/admission.c" not in cmake:
        findings.append("CMakeLists.txt does not build src/common/admission.c")
    return findings


def find_compiler():
    for name in ("cc", "gcc"):
        found = shutil.which(name)
        if found:
            return found
    return ""


def run_runtime(compiler=None):
    compiler = compiler or find_compiler()
    if not compiler:
        return 2, "external_content_check: C compiler (cc/gcc) not found"
    with tempfile.TemporaryDirectory(prefix="gx_admission_") as directory:
        work = Path(directory)
        root = work / "root"
        outside = work / "outside"
        (root / "sub").mkdir(parents=True)
        (root / "dir").mkdir()
        outside.mkdir()
        (root / "asset.bin").write_text("1234567890", encoding="utf-8")
        (root / "sub" / "nested.bin").write_text("ok", encoding="utf-8")
        (outside / "secret.bin").write_text("secret", encoding="utf-8")
        if not sys.platform.startswith("win"):
            (root / "escape.bin").symlink_to(outside / "secret.bin")
            (root / "linkdir").symlink_to(outside, target_is_directory=True)
        source = work / "harness.c"
        binary = work / "harness"
        source.write_text(HARNESS_SOURCE, encoding="utf-8")
        compile_result = subprocess.run(
            [compiler, "-std=gnu11", "-Wall", "-Wextra",
             "-I", str(ROOT / "src"), str(source),
             str(ROOT / "src" / "common" / "admission.c"),
             str(ROOT / "src" / "common" / "platform.c"),
             "-o", str(binary)],
            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=120, check=False)
        if compile_result.returncode != 0:
            return compile_result.returncode, (
                "external_content_check: harness compile failed\n"
                + compile_result.stdout)
        run = subprocess.run([str(binary), str(work)], text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=120, check=False)
        return run.returncode, run.stdout or ""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--static", action="store_true",
                        help="static source policy only")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--cc", default=None)
    args = parser.parse_args(argv)
    source_findings = static_findings()
    findings = list(source_findings)
    runtime_code = 0
    runtime_output = ""
    if not args.static:
        try:
            runtime_code, runtime_output = run_runtime(args.cc)
        except (OSError, subprocess.SubprocessError) as error:
            runtime_code, runtime_output = 2, str(error)
        if runtime_code != 0:
            findings.append(f"runtime harness failed (exit {runtime_code})")
    passed = not findings
    payload = {
        "passed": passed,
        "static": not source_findings,
        "runtime": not args.static and runtime_code == 0,
        "findings": findings,
        "runtime_output": runtime_output.strip(),
    }
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    elif passed:
        print("EXTERNAL_CONTENT_CHECK: PASS — shared admission contract used "
              "by presets, path overrides and glTF sidecars; native probes "
              "cover schemes, traversal, pseudo-roots, symlink escapes, "
              "regular/directory checks and size caps")
    else:
        print("EXTERNAL_CONTENT_CHECK: FAIL")
        for finding in findings:
            print(f"  - {finding}")
        if runtime_output.strip():
            print(runtime_output.strip())
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
