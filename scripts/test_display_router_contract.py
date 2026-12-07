#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I100 CPU display routing/freshness gate. Compiles the shared pure
#   decision header and exercises the admission, producer, Present, alias and
#   scene-copy truth tables without a GPU.

from pathlib import Path
import os
import subprocess
import tempfile
import unittest

from gfx_editor_sources import editor_source_text


ROOT = Path(__file__).resolve().parents[1]
HEADER = ROOT / "src/renderer/gfx/display_router.h"

C_PROGRAM = r"""
#include "display_router.h"
#include <stdio.h>

static int failures;

static void check(int condition, const char *name) {
    if (!condition) {
        printf("FAIL %s\n", name);
        failures++;
    }
}

int main(void) {
    check(gX_RendererGFX_DisplayRouter_Admit(1, 10, 10, 64, 64, 20, 20, 64, 64, 1, 1)
        == GX_DISPLAY_ADMIT_OK, "admit-ok");
    check(gX_RendererGFX_DisplayRouter_Admit(0, 10, 10, 64, 64, 20, 20, 64, 64, 1, 1)
        == GX_DISPLAY_ADMIT_NO_BACKEND, "admit-backend");
    check(gX_RendererGFX_DisplayRouter_Admit(1, 0, 10, 64, 64, 20, 20, 64, 64, 1, 1)
        == GX_DISPLAY_ADMIT_BAD_SOURCE, "admit-source-id");
    check(gX_RendererGFX_DisplayRouter_Admit(1, 10, 10, 0, 64, 20, 20, 64, 64, 1, 1)
        == GX_DISPLAY_ADMIT_BAD_SOURCE, "admit-source-size");
    check(gX_RendererGFX_DisplayRouter_Admit(1, 10, 10, 64, 64, 0, 20, 64, 64, 1, 1)
        == GX_DISPLAY_ADMIT_BAD_DEST, "admit-dest-id");
    check(gX_RendererGFX_DisplayRouter_Admit(1, 10, 10, 64, 64, 20, 20, 0, 64, 1, 1)
        == GX_DISPLAY_ADMIT_BAD_DEST, "admit-dest-size");
    check(gX_RendererGFX_DisplayRouter_Admit(1, 10, 10, 64, 64, 20, 10, 64, 64, 1, 1)
        == GX_DISPLAY_ADMIT_ALIASED, "admit-alias");
    check(gX_RendererGFX_DisplayRouter_Admit(1, 10, 10, 64, 64, 20, 20, 64, 64, 0, 1)
        == GX_DISPLAY_ADMIT_BAD_SHADER, "admit-shader");
    check(gX_RendererGFX_DisplayRouter_Admit(1, 10, 10, 64, 64, 20, 20, 64, 64, 1, 0)
        == GX_DISPLAY_ADMIT_MISSING_UNIFORM, "admit-uniform");

    check(gX_RendererGFX_DisplayRouter_Producer(1, 1) == GX_DISPLAY_PRODUCER_HDR,
        "producer-hdr-first");
    check(gX_RendererGFX_DisplayRouter_Producer(1, 0) == GX_DISPLAY_PRODUCER_HDR,
        "producer-hdr");
    check(gX_RendererGFX_DisplayRouter_Producer(0, 1)
        == GX_DISPLAY_PRODUCER_LDR_UNENCODED, "producer-ldr-unencoded");
    check(gX_RendererGFX_DisplayRouter_Producer(0, 0) == GX_DISPLAY_PRODUCER_NONE,
        "producer-none");

    check(gX_RendererGFX_DisplayRouter_Present(1, 1) == GX_DISPLAY_PRESENT_DISPLAY,
        "present-fresh");
    check(gX_RendererGFX_DisplayRouter_Present(1, 0) == GX_DISPLAY_PRESENT_NONE,
        "present-invalid");
    check(gX_RendererGFX_DisplayRouter_Present(0, 1) == GX_DISPLAY_PRESENT_NONE,
        "present-stale");
    check(gX_RendererGFX_DisplayRouter_Present(0, 0) == GX_DISPLAY_PRESENT_NONE,
        "present-none");

    check(gX_RendererGFX_DisplayRouter_SameImage(5, 5) == 1, "same-image");
    check(gX_RendererGFX_DisplayRouter_SameImage(5, 6) == 0, "different-image");
    check(gX_RendererGFX_DisplayRouter_SameImage(0, 0) == 0, "zero-not-image");
    check(gX_RendererGFX_DisplayRouter_SameImage(0, 5) == 0, "zero-source");

    check(gX_RendererGFX_DisplayRouter_SceneCopy(1, 0, 0) == GX_DISPLAY_SCENE_COPY_SCENE,
        "scene-copy");
    check(gX_RendererGFX_DisplayRouter_SceneCopy(1, 1, 0) == GX_DISPLAY_SCENE_COPY_SSR_SCENE,
        "scene-copy-ssr");
    check(gX_RendererGFX_DisplayRouter_SceneCopy(0, 0, 1)
        == GX_DISPLAY_SCENE_COPY_DIRECT_CALLER, "scene-copy-caller");
    check(gX_RendererGFX_DisplayRouter_SceneCopy(0, 0, 0)
        == GX_DISPLAY_SCENE_COPY_DIRECT_CANVAS, "scene-copy-canvas");

    printf("DISPLAY_ROUTER: %s\n", failures ? "FAIL" : "PASS");
    return failures ? 1 : 0;
}
"""


class DisplayRouterContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.header = HEADER.read_text()
        cls.bloom = (ROOT / "src/renderer/gfx/bloom.c").read_text()
        cls.pipeline = (ROOT / "src/renderer/gfx/gfx_pipeline.c").read_text()
        cls.makefile = (ROOT / "Makefile").read_text()

    def test_header_is_pure(self):
        self.assertNotIn("#include", self.header)
        for name in ("gX_RendererGFX_DisplayRouter_Admit", "gX_RendererGFX_DisplayRouter_Producer",
                     "gX_RendererGFX_DisplayRouter_Present", "gX_RendererGFX_DisplayRouter_SameImage",
                     "gX_RendererGFX_DisplayRouter_SceneCopy"):
            self.assertIn(name, self.header)

    def test_production_uses_the_shared_table(self):
        self.assertIn('#include "display_router.h"', self.bloom)
        self.assertIn("#include \"display_router.h\"", self.pipeline)
        self.assertIn("gX_RendererGFX_DisplayRouter_Admit(", self.bloom)
        self.assertIn("gX_RendererGFX_DisplayRouter_Producer(", self.bloom)
        self.assertIn("gX_RendererGFX_DisplayRouter_Present(", self.pipeline)
        self.assertIn("gX_RendererGFX_DisplayRouter_SceneCopy(", self.pipeline)
        self.assertIn("gX_RendererGFX_DisplayRouter_SameImage(", self.pipeline)

    def test_ldr_route_is_tagged_unencoded(self):
        self.assertIn("GX_DISPLAY_PRODUCER_LDR_UNENCODED", self.header)
        self.assertIn("unencoded=1 exposure=0 transfer=0", self.bloom)
        self.assertIn("legacy linear-UNORM pass-through", self.bloom)
        self.assertNotIn("already display-referred", self.bloom)
        self.assertIn("Direct LDR: legacy unencoded UNORM",
                      editor_source_text())

    def test_truth_table_compiles_and_runs(self):
        compiler = os.environ.get("CC", "cc")
        with tempfile.TemporaryDirectory(prefix="display_router_",
                                         dir="/tmp/opencode") as directory:
            source = Path(directory) / "router_test.c"
            binary = Path(directory) / "router_test"
            source.write_text(C_PROGRAM)
            #ai: copy the header beside the harness; adding the engine include
            #    dir would shadow glibc's <features.h> with the project header.
            (Path(directory) / "display_router.h").write_text(self.header)
            build = subprocess.run(
                [compiler, "-std=c99", "-Wall", "-Wextra", "-Werror",
                 str(source), "-o", str(binary)],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            self.assertEqual(build.returncode, 0, build.stdout)
            run = subprocess.run(
                [str(binary)], stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True)
            self.assertEqual(run.returncode, 0, run.stdout)
            self.assertIn("DISPLAY_ROUTER: PASS", run.stdout)

    def test_gate_is_wired(self):
        self.assertIn("test_display_router_contract.py", self.makefile)


if __name__ == "__main__":
    unittest.main()
