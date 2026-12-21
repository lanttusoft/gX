#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

# [ai: idea=GX-I189] display-free source/contract controls for shared
# common/ path, platform, JSON-escape, message-query and log-level helpers.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class CommonReuseContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path_h = (ROOT / "src/common/path.h").read_text()
        cls.path_c = (ROOT / "src/common/path.c").read_text()
        cls.platform_h = (ROOT / "src/common/platform.h").read_text()
        cls.platform_c = (ROOT / "src/common/platform.c").read_text()
        cls.msg_h = (ROOT / "src/common/msg.h").read_text()
        cls.msg_c = (ROOT / "src/common/msg.c").read_text()
        cls.json_h = (ROOT / "src/common/json_escape.h").read_text()
        cls.json_c = (ROOT / "src/common/json_escape.c").read_text()
        cls.log_h = (ROOT / "src/common/log.h").read_text()
        cls.log_c = (ROOT / "src/common/log.c").read_text()
        cls.debug_panel = (ROOT / "src/tools/gfx/debug_panel.cpp").read_text()
        cls.main_parse = (ROOT / "src/main_parse.c").read_text()
        cls.main_tests = (ROOT / "src/main_tests.c").read_text()
        cls.rhi_debug = (ROOT / "src/rhi/rhi_debug.c").read_text()
        cls.layout_debug = (ROOT / "src/ui/layout_debug.c").read_text()
        cls.profiler = (ROOT / "src/common/profiler.c").read_text()
        cls.glb_writer = (ROOT / "src/renderer/gfx/glb_writer.c").read_text()
        cls.gfx_editor = (ROOT / "src/tools/gfx/gfx_editor.cpp").read_text()
        cls.api = (ROOT / "docs/api_reference.md").read_text()
        cls.cmake = (ROOT / "CMakeLists.txt").read_text()
        cls.manifest = (ROOT / "scripts/fixtures/check_cpu_tests.txt").read_text()

    def test_path_helpers_are_shared_and_used(self):
        for token in (
                "gX_Path_Basename", "gX_Path_Extension",
                "gX_Path_WithinRoot", "gX_Path_Join"):
            self.assertIn(token, self.path_h)
            self.assertIn(token, self.path_c)
        self.assertIn("gX_Path_Basename", self.log_c)
        self.assertIn("gX_Path_Extension", self.glb_writer)
        self.assertIn("gX_Path_Basename", self.gfx_editor)
        self.assertNotIn("gfx_model_basename", self.gfx_editor)

    def test_platform_time_and_checked_parse_helpers(self):
        for token in (
                "gX_Platform_MonotonicNs", "gX_Platform_MonotonicMs",
                "gX_Platform_MonotonicSeconds", "gX_Platform_ParseUnsigned",
                "gX_Platform_EnvUnsigned"):
            self.assertIn(token, self.platform_h)
            self.assertIn(token, self.platform_c)
        for token in (
                "gX_Platform_MonotonicSeconds()",
                "gX_Platform_MonotonicMs()", "gX_Platform_MonotonicNs()"):
            found = any(token in (ROOT / rel).read_text() for rel in (
                "src/wrappers/wrappers.c", "src/renderer/clock.c",
                "src/rhi/rhi_event_log.c", "src/wrappers/shader.c",
                "src/gui/style.c", "src/gui/element/timer.c",
                "src/input.c", "src/common/shader_compiler.c",
                "src/module/devcube.c", "src/common/profiler.c"))
            self.assertTrue(found, token)
        self.assertIn("gX_Platform_EnvUnsigned", self.log_c)
        self.assertIn("gX_Log_LevelParse", self.main_parse)
        self.assertNotIn("static gX_I32 gX_Parse_LogLevel", self.main_parse)

    def test_message_ring_query_is_shared_and_tested(self):
        for token in ("gX_Msg_Output_Query", "gX_Msg_Output_Match"):
            self.assertIn(token, self.msg_h)
        self.assertIn("gX_Msg_Output_Query", self.msg_c)
        self.assertIn("gX_Msg_Output_Query", self.debug_panel)
        self.assertNotIn("msg.output.history", self.debug_panel)
        self.assertIn("gX_Msg_Output_Query(&output", self.msg_c)

    def test_json_escape_is_shared_bounded_and_reused(self):
        for token in ("gX_JSON_Escape", "gX_JSON_EscapeFile"):
            self.assertIn(token, self.json_h)
            self.assertIn(token, self.json_c)
        for token in ("gX_JSON_Utf8Length", "truncated",
                      "\\u%04x"):
            self.assertIn(token, self.json_c)
        self.assertIn("gX_JSON_Escape", self.log_c)
        self.assertIn("gX_JSON_EscapeFile", self.rhi_debug)
        self.assertIn("gX_JSON_EscapeFile", self.layout_debug)
        self.assertIn("gX_JSON_EscapeFile", self.profiler)
        self.assertNotIn("gX_Log_JsonEscape", self.log_c)
        self.assertNotIn("gX_Debug_JsonEscape", self.rhi_debug)
        self.assertNotIn("strrchr((const char *)glbw_basename", self.glb_writer)

    def test_docs_manifest_and_debug_tests_are_wired(self):
        for token in (
                "gX_Path_Basename", "gX_Path_Extension",
                "gX_Platform_MonotonicNs", "gX_Platform_ParseUnsigned",
                "gX_Msg_Output_Query", "gX_JSON_Escape",
                "gX_JSON_EscapeFile", "gX_Log_LevelParse"):
            self.assertIn(token, self.api)
        start = self.cmake.index("src/scene/battle_runtime.c src/gui/style.c")
        os_end = self.cmake.index(
            'COMPILE_OPTIONS "$<$<CONFIG:Release>:-Os>")', start)
        os_block = self.cmake[start:os_end]
        for token in (
                "src/common/json_escape.c", "src/common/path.c",
                "src/common/platform.c", "src/common/msg.c",
                "src/common/enum.c", "src/common/color_code.c",
                "src/gui/css.c", "src/settings.c",
                "src/renderer/background/schema.c",
                "src/renderer/postprocess/schema.c"):
            self.assertIn(token, os_block)
        self.assertIn("test_common_reuse.py", self.manifest)
        self.assertIn("gX_Tests_CommonReuse", self.main_tests)
        self.assertIn("gX_Tests_CommonReuse();", self.main_tests)


if __name__ == "__main__":
    unittest.main()
