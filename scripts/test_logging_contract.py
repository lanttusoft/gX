#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

# [ai: idea=GX-I264] display-free source/contract controls for logging
# scopes, extended JSONL, sink controls, rotation, counters, error reports
# and the Scene-panel log filter.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class LoggingContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.header = (ROOT / "src/common/log.h").read_text()
        cls.source = (ROOT / "src/common/log.c").read_text()
        cls.platform = (ROOT / "src/common/platform.c").read_text()
        cls.debug = (ROOT / "src/common/debug.c").read_text()
        cls.loop = (ROOT / "src/main_loop.c").read_text()
        cls.json_marshal = (ROOT / "src/common/marshal/json.c").read_text()
        cls.error = (ROOT / "src/common/error.c").read_text()
        cls.profiler = (ROOT / "src/common/profiler.c").read_text()
        cls.panel = (ROOT / "src/tools/gfx/debug_panel.cpp").read_text()
        cls.gate = (ROOT / "scripts/debug_check.py").read_text()
        cls.docs = (ROOT / "docs/debugging.md").read_text()
        cls.api = (ROOT / "docs/api_reference.md").read_text()
        cls.cmake = (ROOT / "CMakeLists.txt").read_text()
        cls.manifest = (ROOT / "scripts/fixtures/check_cpu_tests.txt").read_text()

    def test_header_exposes_logging_extension_api(self):
        for token in (
                "typedef struct gX_LogStats", "emitted", "filtered",
                "deduped", "truncated", "ringOverwritten", "sinkErrors",
                "rotations", "gX_Log_MessageAt", "gX_Log_ScopeBegin",
                "gX_Log_ScopeEnd", "gX_Log_SetFrame", "gX_Log_GetStats",
                "gX_Log_PrintSummary", "gX_Log_ErrorWriteReport"):
            self.assertIn(token, self.header)

    def test_p0_correctness_fixes_are_ordered_and_bounded(self):
        formatted = self.source[self.source.index(
            "static gX_I0 gX_Log_PrintFormatted"):]
        self.assertLess(
            formatted.index("gX_Log_ApplyModuleLevels();"),
            formatted.index("effectiveLevel = gX_LogState.globalLevel"))
        for token in (
                "GX_LOG_RING_MAX_LINES 4096",
                "gX_Platform_EnvUnsigned",
                "if (isFatal) exit(EXIT_FAILURE)",
                "if (logTypePrint == gX_LOG_FATAL) exit(EXIT_FAILURE)",
                "gX_LogDedupLastModule", "gX_LogDedupLastType",
                "gX_LogState.maxStackDepth == 0",
                "sizeof(gX_LogState.functionStack"):
            self.assertIn(token, self.source)
        for token in ("gX_Platform_ParseUnsigned",
                      "gX_Platform_EnvUnsigned", "strtoull"):
            self.assertIn(token, self.platform)
        self.assertNotIn("atoi(ring)", self.source)
        self.assertNotIn("atoi((const char *)ring)", self.source)

    def test_extended_jsonl_legacy_json_and_error_report(self):
        for token in (
                "GX_LOG_JSONL", r'\"schema\":1', r'\"seq\":',
                r'\"elapsed_us\":', r'\"thread\":', r'\"section\":',
                r'\"event\":', r'\"fields\":', r'\"source\":',
                r'\"line\":', r'\"func\":', r'\"truncated\":',
                r'{\"ts\":\"%s\",\"level\":\"%s\",\"module\":\"%s\",',
                r'\"msg\":\"%s\"}', "getenv(\"GX_LOG_JSON\")",
                "GX_LOG_ERROR_REPORT", "gX_Error_Get", "last_error",
                "gX_Log_ErrorWriteReport"):
            self.assertIn(token, self.source)
        self.assertIn("gX_Log_ErrorWriteReport", self.header)

    def test_followup_events_noise_and_tail_order(self):
        for token in (
                'gX_Log_ScopeBegin("json", "document", detail);',
                'gX_Log_ScopeBegin("json", "field", detail);',
                '"JSON_DOCUMENT: %s %s fields=%u"',
                'gX_JSON_DocumentEvent("load", "ok"',
                'gX_JSON_DocumentEvent("save"',
                'gX_Log_MessageAt(gX_LOG_MODULE_COMMON, gX_LOG_TRACE',
                '"JSON: %s type=%s value=%s"',
                "action=load status=missing fields=0"):
            self.assertIn(token, self.json_marshal)
        self.assertNotIn("<0x%lx>", self.json_marshal)
        for token in (
                "gX_Error_Slot.code = GX_ERR_ASSERT;",
                'gX_Log_ScopeBegin("error", "assert", fields);',
                "GX_ASSERT: %s at %s:%d (%s) code=%d name=%s",
                "gX_Error_Name(GX_ERR_ASSERT)"):
            self.assertIn(token, self.error)
        self.assertLess(
            self.error.index("gX_Error_Slot.code = GX_ERR_ASSERT;"),
            self.error.index('gX_Log_ScopeBegin("error", "assert"'))
        self.assertLess(
            self.error.index('gX_Log_ScopeBegin("error", "assert"'),
            self.error.index('"GX_ASSERT: %s at %s:%d (%s)'))
        for token in (
                'gX_Log_ScopeBegin("profiler", "overrun", fields);',
                'gX_Log_ScopeBegin("profiler", "dump", fields);',
                "gX_Log_ScopeEnd();"):
            self.assertIn(token, self.profiler)
        self.assertLess(self.profiler.index("gX_Log_RingDump();"),
                        self.profiler.index("gX_Profiler_Dump();"))
        for token in ("json.document", "json.field", "error.assert",
                      "profiler.overrun", "profiler.dump"):
            self.assertIn(token, self.docs)

    def test_sinks_rotation_summary_and_counters(self):
        for token in (
                "GX_LOG_FILE_MAX_BYTES", "GX_LOG_FILE_KEEP",
                "GX_LOG_FILE_LEVEL", "GX_LOG_CONSOLE_LEVEL",
                "GX_LOG_SUMMARY",
                "GX_LOG_SUMMARY", "log_summary",
                "GX_LOG_SUMMARY: ",
                "ring_overwritten=%llu sink_errors=%llu \"",
                "gX_Log_RotateFile", "atexit(gX_Log_CloseFile)",
                "gX_LogStatsState.ringOverwritten",
                "gX_LogStatsState.sinkErrors", "gX_LogStatsState.rotations"):
            self.assertIn(token, self.source)

    def test_main_loop_scopes_and_frame_are_wired(self):
        for token in (
                "gX_Log_SetFrame(maindata.frameCount);",
                "gX_Log_ScopeBegin(\"update\", \"frame\", NULL);",
                "gX_Log_ScopeEnd();",
                "gX_Log_ScopeBegin(\"draw\", \"frame\", NULL);"):
            self.assertIn(token, self.loop)
        self.assertIn("GX_LOG_TEST_EVENT", self.debug)
        self.assertIn("#ifndef GX_LEAN_RELEASE", self.debug)

    def test_scene_log_filter_ui_and_docs(self):
        for token in (
                "#include \"../../common/msg.h\"",
                "Log filter", "##logfilter", "logLevelNames",
                "gX_Msg_Output_Query", "TextWrapped",
                "no matching log history"):
            self.assertIn(token, self.panel)
        for token in (
                "GX_LOG_JSONL", "GX_LOG_FILE_LEVEL", "GX_LOG_CONSOLE_LEVEL",
                "GX_LOG_FILE_MAX_BYTES", "GX_LOG_FILE_KEEP",
                "GX_LOG_SUMMARY", "GX_LOG_ERROR_REPORT",
                "gX_Log_ScopeBegin", "gX_Log_MessageAt",
                "gX_Log_ErrorWriteReport", "Log filter",
                "json.document", "json.field", "error.assert",
                "profiler.overrun", "profiler.dump"):
            self.assertIn(token, self.docs)
        for token in ("gX_Log_MessageAt", "gX_Log_ScopeBegin/End",
                      "gX_Log_GetStats", "gX_Log_ErrorWriteReport"):
            self.assertIn(token, self.api)

    def test_gate_covers_new_modes_and_preserves_legacy_keys(self):
        for token in (
                "GX_LOG_JSONL", "GX_LOG_ERROR_REPORT", "GX_LOG_SUMMARY",
                "GX_LOG_FILE_MAX_BYTES", "GX_LOG_FILE_KEEP",
                "GX_LOG_FILE_LEVEL", "extended JSONL keys wrong",
                "error report fields wrong", "log summary counters bad",
                "log rotation generations wrong",
                "GX_LOG_FILE_LEVEL did not filter INFO",
                "first-record GX_LOG_MODULE_LEVELS override leaked",
                "GX_LOG_RING\": \"999999999\""):
            self.assertIn(token, self.gate)
        self.assertIn(
            'if set(doc) != {"ts", "level", "module", "msg"}:', self.gate)
        self.assertIn("src/common/log.c", self.cmake)
        self.assertIn("test_logging_contract.py", self.manifest)


if __name__ == "__main__":
    unittest.main()
