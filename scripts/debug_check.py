#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#opencode: debugger gate. Two legs:
#   1. crash trace — a deliberate fault (GX_DEBUG_CRASH_TEST) must exit with
#      128+SIGSEGV and print the header, the register block, a stack with
#      frames and the addr2line recipe;
#   2. variable trace — a built-in watch (GX_DEBUG_WATCH_TEST) must register
#      and report strictly increasing frameCount changes.

import json
import os
import re
import select
import tempfile
import time
from pathlib import Path
import subprocess
import sys

import audit_common as audit


ROOT = audit.ROOT
BIN = audit.BIN
SIGSEGV_EXIT = 128 + 11
SIGABRT_EXIT = 128 + 6
RIP_RE = re.compile(r"RIP=([0-9a-f]{8,})")
STACK_RE = re.compile(r"STACK \((\d+) frames\)")
WATCH_RE = re.compile(r"GX_WATCH: frameCount=(\d+) changed")


class _AgentChannel:
    """Small JSONL driver for live --agent-stdio edge tests."""

    def __init__(self, extra_args=(), env=None, stderr=subprocess.PIPE):
        self.proc = subprocess.Popen(
            [str(BIN), "--gfx", "--agent-stdio", *extra_args],
            cwd=ROOT, env=env, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=stderr)
        self.buffer = b""

    def read_line(self, timeout=20):
        deadline = time.monotonic() + timeout
        fd = self.proc.stdout.fileno()
        while True:
            if b"\n" in self.buffer:
                raw, self.buffer = self.buffer.split(b"\n", 1)
                if not raw.strip():
                    continue
                try:
                    return json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as error:
                    raise RuntimeError(
                        f"agent channel stdout is not JSONL: {raw[:200]!r}"
                    ) from error
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError("agent channel read timeout")
            ready, _, _ = select.select([fd], [], [], remaining)
            if not ready:
                raise RuntimeError("agent channel read timeout")
            chunk = os.read(fd, 65536)
            if not chunk:
                raise RuntimeError("agent channel closed stdout")
            self.buffer += chunk

    def send_bytes(self, data):
        self.proc.stdin.write(data)
        self.proc.stdin.flush()

    def send(self, document):
        self.send_bytes((json.dumps(document) + "\n").encode("utf-8"))

    def finish(self):
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()
        for stream in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            if stream is None:
                continue
            try:
                stream.close()
            except (OSError, ValueError):
                pass


def _agent_expect_error(session, payload, code, timeout=20):
    session.send_bytes(payload if isinstance(payload, bytes)
                       else (json.dumps(payload) + "\n").encode("utf-8"))
    doc = session.read_line(timeout)
    if doc.get("type") != "response" or doc.get("ok") is not False \
            or doc.get("error", {}).get("code") != code:
        raise RuntimeError(
            f"agent malformed request expected {code}: {doc}")
    return doc


def crash_leg():
    environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_FRAMES": "30",
        "GX_DEBUG_CRASH_TEST": "10",
    }, clean=True)
    with audit.settings_preserved():
        result = subprocess.run(
            [str(BIN), "--gfx"], cwd=ROOT, env=environment, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    output = audit.strip_ansi(result.stdout or "")
    if result.returncode != SIGSEGV_EXIT:
        raise RuntimeError(
            f"crash exit {result.returncode} != {SIGSEGV_EXIT}")
    if "Caught signal 11" not in output:
        raise RuntimeError("crash header missing")
    if not RIP_RE.search(output):
        raise RuntimeError("register block missing")
    stack = STACK_RE.search(output)
    if not stack or int(stack.group(1)) < 3:
        raise RuntimeError(f"stack too short: {stack}")
    if "addr2line" not in output:
        raise RuntimeError("addr2line recipe missing")
    stack_text = output.split("STACK (", 1)[-1]
    if "gX_Debug_Update" not in stack_text:
        raise RuntimeError("crash stack has no symbol names")
    tail = re.search(r"LOG TAIL \((\d+) lines\):\n((?:  .*\n){3,})", output)
    if not tail:
        raise RuntimeError("crash context log ring missing")
    if int(tail.group(1)) < 3:
        raise RuntimeError(f"log ring too short: {tail.group(1)}")
    return int(stack.group(1))


def watchdog_leg():
    #opencode: GX_FRAME_WATCHDOG_MS=1 is below any real frame, so every frame
    #   flags: the overrun logs, then the log tail before the zone dump. The
    #   abort variant must crash with the full context.
    with tempfile.TemporaryDirectory(prefix="watch_events_",
                                     dir="/tmp/opencode") as temporary:
        jsonl_path = Path(temporary) / "watchdog.jsonl"
        environment = audit.scene_env({
            "GX_FIXED_DT": "0.0166666667",
            "GX_FRAMES": "40",
            "GX_FRAME_WATCHDOG_MS": "1",
            "GX_LOG_JSONL": "1",
            "GX_LOG_FILE": str(jsonl_path),
        }, clean=True)
        with audit.settings_preserved():
            result = audit.run_scene("--gfx", environment, width=None,
                height=None, fps=None, frames=40, timeout=120, check=True)
        output = audit.strip_ansi(result.stdout or "")
        if "GX_WATCHDOG: frame" not in output:
            raise RuntimeError("watchdog did not flag the overrun")
        if "zone dump follows" not in output:
            raise RuntimeError("watchdog dump missing")
        if "GX_PROFILE: frame=" not in output:
            raise RuntimeError("watchdog did not dump the profiler")
        if "LOG TAIL" not in output:
            raise RuntimeError("watchdog lost the log tail")
        dump_at = output.find("GX_PROFILE: frame=")
        tail_at = output.find("LOG TAIL")
        if dump_at < 0 or tail_at < 0 or tail_at > dump_at:
            raise RuntimeError("watchdog dumped profiler before the log tail")
        tail_lines = []
        for line in output[tail_at:].splitlines()[1:]:
            if not line.startswith("  "):
                break
            tail_lines.append(line)
        if not any("GX_WATCHDOG: frame" in line for line in tail_lines):
            raise RuntimeError("watchdog log tail lost the overrun evidence")
        docs = [json.loads(line) for line in
                jsonl_path.read_text(encoding="utf-8").splitlines()]
        overrun = [doc for doc in docs
                   if doc["section"] == "profiler"
                   and doc["event"] == "overrun"]
        dumped = [doc for doc in docs
                  if doc["section"] == "profiler"
                  and doc["event"] == "dump"]
        if not overrun or overrun[0]["level"] != "WARNING" \
                or "GX_WATCHDOG: frame" not in overrun[0]["msg"]:
            raise RuntimeError("profiler.overrun event missing")
        if not dumped or dumped[0]["level"] != "INFO" \
                or "GX_PROFILE: frame=" not in dumped[0]["msg"]:
            raise RuntimeError("profiler.dump event missing")
    fatal = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_FRAMES": "40",
        "GX_FRAME_WATCHDOG_MS": "1",
        "GX_FRAME_WATCHDOG_ABORT": "1",
    }, clean=True)
    with audit.settings_preserved():
        result = subprocess.run([str(BIN), "--gfx"], cwd=ROOT, env=fatal,
            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=120)
    if result.returncode != SIGABRT_EXIT:
        raise RuntimeError(
            f"watchdog abort exit {result.returncode} != {SIGABRT_EXIT}")
    fatal_output = audit.strip_ansi(result.stdout or "")
    if "Caught signal 6" not in fatal_output:
        raise RuntimeError("watchdog abort produced no crash dump")
    return True


def assert_leg():
    #opencode: GX_ASSERT must log the expression/file/line/function, set the
    #   error slot (name=assert) before logging and, under GX_ASSERT_FATAL=1,
    #   abort so the crash handler captures the full trace.
    with tempfile.TemporaryDirectory(prefix="assert_events_",
                                     dir="/tmp/opencode") as temporary:
        jsonl_path = Path(temporary) / "assert.jsonl"
        report_path = Path(temporary) / "assert-error.json"
        environment = audit.scene_env({
            "GX_FIXED_DT": "0.0166666667",
            "GX_FRAMES": "20",
            "GX_DEBUG_ASSERT_TEST": "5",
            "GX_LOG_JSONL": "1",
            "GX_LOG_FILE": str(jsonl_path),
            "GX_LOG_ERROR_REPORT": str(report_path),
        }, clean=True)
        with audit.settings_preserved():
            result = audit.run_scene("--gfx", environment, width=None,
                height=None, fps=None, frames=20, timeout=120, check=True)
        output = audit.strip_ansi(result.stdout or "")
        if "GX_ASSERT: 1 == 2 at " not in output:
            raise RuntimeError("assert message missing")
        if "name=assert" not in output:
            raise RuntimeError("assert error slot missing")
        docs = [json.loads(line) for line in
                jsonl_path.read_text(encoding="utf-8").splitlines()]
        events = [doc for doc in docs
                  if doc["section"] == "error" and doc["event"] == "assert"]
        if not events or events[0]["level"] != "ERROR" \
                or "GX_ASSERT: 1 == 2 at " not in events[0]["msg"] \
                or "name=assert" not in events[0]["msg"] \
                or not events[0]["source"].endswith("error.c"):
            raise RuntimeError("error.assert event missing or malformed")
        report = json.loads(report_path.read_text(encoding="utf-8"))
        last_error = report.get("last_error", {})
        if last_error.get("code") != 10 \
                or "assert failed: 1 == 2" not in last_error.get("message", "") \
                or not last_error.get("file", "").endswith("debug.c"):
            raise RuntimeError(
                f"assert error report association wrong: {last_error}")
    fatal = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_FRAMES": "20",
        "GX_DEBUG_ASSERT_TEST": "5",
        "GX_ASSERT_FATAL": "1",
    }, clean=True)
    with audit.settings_preserved():
        result = subprocess.run([str(BIN), "--gfx"], cwd=ROOT, env=fatal,
            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=120)
    if result.returncode != SIGABRT_EXIT:
        raise RuntimeError(
            f"fatal assert exit {result.returncode} != {SIGABRT_EXIT}")
    fatal_output = audit.strip_ansi(result.stdout or "")
    if "Caught signal 6" not in fatal_output:
        raise RuntimeError("fatal assert produced no crash dump")
    if "LOG TAIL" not in fatal_output:
        raise RuntimeError("fatal assert crash lost the log tail")
    return True


def log_leg():
    #opencode: GX_LOG_FILE mirrors every line (no ANSI escapes) and
    #   GX_LOG_DEDUP collapses identical repeats; the repeat hook emits five
    #   identical lines that must become one line plus a "repeated" note.
    with tempfile.TemporaryDirectory(prefix="log_check_",
                                     dir="/tmp/opencode") as temporary:
        log_path = Path(temporary) / "run.log"
        environment = audit.scene_env({
            "GX_FIXED_DT": "0.0166666667",
            "GX_FRAMES": "30",
            "GX_LOG_FILE": str(log_path),
            "GX_LOG_DEDUP": "1",
            "GX_LOG_TEST_REPEAT": "5",
        }, clean=True)
        with audit.settings_preserved():
            audit.run_scene("--gfx", environment, width=None, height=None,
                fps=None, frames=30, timeout=120, check=True)
        if not log_path.is_file():
            raise RuntimeError("log file missing")
        text = log_path.read_text()
        if "\x1b[" in text:
            raise RuntimeError("log file contains ANSI escapes")
        if "ENV:" not in text:
            raise RuntimeError("log file missing the run's first lines")
        if len(text.splitlines()) < 50:
            raise RuntimeError("log file transcript too short")
        if "GX_LOG: last message repeated" not in text:
            raise RuntimeError("dedup did not collapse the repeats")
        if text.count("GX_LOG_TEST: repeat") != 1:
            raise RuntimeError("dedup left raw repeats in the file")
    #ai: GX-I178 — opt-in full buffering must still flush on normal exit.
    with tempfile.TemporaryDirectory(prefix="log_buffered_",
                                     dir="/tmp/opencode") as temporary:
        buffered_path = Path(temporary) / "run.log"
        buffered_env = audit.scene_env({
            "GX_FIXED_DT": "0.0166666667",
            "GX_FRAMES": "8",
            "GX_LOG_FILE": str(buffered_path),
            "GX_LOG_FILE_BUFFERED": "1",
        }, clean=True)
        with audit.settings_preserved():
            audit.run_scene("--gfx", buffered_env, width=None, height=None,
                fps=None, frames=8, timeout=120, check=True)
        buffered_text = buffered_path.read_text() if buffered_path.is_file() else ""
        if "ENV:" not in buffered_text or len(buffered_text.splitlines()) < 10:
            raise RuntimeError("buffered transcript did not flush on exit")
    #opencode: per-module levels — gfx=error silences every [GFX] line
    filtered = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_FRAMES": "20",
        "GX_LOG_MODULE_LEVELS": "gfx=error",
    }, clean=True)
    with audit.settings_preserved():
        result = audit.run_scene("--gfx", filtered, width=None, height=None,
            fps=None, frames=20, timeout=120, check=True)
    if "[GFX]" in audit.strip_ansi(result.stdout or ""):
        raise RuntimeError("GX_LOG_MODULE_LEVELS did not silence GFX")
    #ai: GX-I264 — first-record module override and bounded ring setting
    first_override = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_FRAMES": "15",
        "GX_LOG_MODULE_LEVELS": "common=error",
        "GX_LOG_TEST_EVENT": "1",
        "GX_LOG_RING": "999999999",
    }, clean=True)
    with audit.settings_preserved():
        result = audit.run_scene("--gfx", first_override, width=None,
            height=None, fps=None, frames=15, timeout=120, check=True)
    override_out = audit.strip_ansi(result.stdout or "")
    if "GX_LOG_TEST_FRAME: update" in override_out \
            or "GX_LOG_TEST_EVENT: scoped" in override_out:
        raise RuntimeError("first-record GX_LOG_MODULE_LEVELS override leaked")
    #opencode: trace sub-levels — TRACE2 detail hidden at trace (5), shown at
    #   trace2 (4); they used to be mapped to TRACE before filtering
    counts = {}
    for level in ("5", "4"):
        trace_env = audit.scene_env({
            "GX_FIXED_DT": "0.0166666667",
            "GX_FRAMES": "20",
        }, clean=True)
        with audit.settings_preserved():
            result = subprocess.run(
                [str(BIN), "--gfx", "--logLevel", level], cwd=ROOT,
                env=trace_env, text=True, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, timeout=120)
        counts[level] = audit.strip_ansi(result.stdout or "").count("DRAW: model")
    if counts["5"] != 0 or counts["4"] == 0:
        raise RuntimeError(f"trace levels not separated: {counts}")
    #opencode: JSON mode — every emitted line parses with the four keys
    with tempfile.TemporaryDirectory(prefix="log_json_",
                                     dir="/tmp/opencode") as temporary:
        json_path = Path(temporary) / "run.jsonl"
        json_env = audit.scene_env({
            "GX_FIXED_DT": "0.0166666667",
            "GX_FRAMES": "20",
            "GX_LOG_JSON": "1",
            "GX_LOG_FILE": str(json_path),
            "GX_LOG_SUMMARY": "1",
        }, clean=True)
        with audit.settings_preserved():
            audit.run_scene("--gfx", json_env, width=None, height=None,
                fps=None, frames=20, timeout=120, check=True)
        lines = json_path.read_text().splitlines()
        parsed = 0
        summary_seen = 0
        for line in lines:
            try:
                doc = json.loads(line)
            except ValueError:
                continue
            if set(doc) != {"ts", "level", "module", "msg"}:
                raise RuntimeError(f"JSON keys wrong: {sorted(doc)}")
            if doc["msg"].startswith("GX_LOG_SUMMARY:"):
                summary_seen += 1
            parsed += 1
        if parsed < 100 or parsed < len(lines) * 0.9:
            raise RuntimeError(f"JSON lines: {parsed}/{len(lines)} parsed")
        if summary_seen != 1:
            raise RuntimeError("legacy JSON summary missing or malformed")
    #ai: GX-I264 — extended JSONL, scopes/site fields, structured error report
    with tempfile.TemporaryDirectory(prefix="log_jsonl_",
                                     dir="/tmp/opencode") as temporary:
        jsonl_path = Path(temporary) / "extended.jsonl"
        report_path = Path(temporary) / "error.json"
        jsonl_env = audit.scene_env({
            "GX_FIXED_DT": "0.0166666667",
            "GX_FRAMES": "20",
            "GX_LOG_JSONL": "1",
            "GX_LOG_FILE": str(jsonl_path),
            "GX_LOG_CONSOLE": "0",
            "GX_LOG_TEST_EVENT": "1",
            "GX_LOG_ERROR_REPORT": str(report_path),
            "GX_LOG_SUMMARY": "1",
        }, clean=True)
        with audit.settings_preserved():
            audit.run_scene("--gfx", jsonl_env, width=None, height=None,
                fps=None, frames=20, timeout=120, check=True)
        docs = []
        for line in jsonl_path.read_text().splitlines():
            docs.append(json.loads(line))
        if len(docs) < 50:
            raise RuntimeError(f"too few extended JSONL records: {len(docs)}")
        expected_keys = {
            "schema", "seq", "ts", "elapsed_us", "frame", "thread",
            "level", "module", "section", "event", "fields", "source",
            "line", "func", "truncated", "msg"}
        last_seq = 0
        frame_log = None
        scoped = None
        summary_doc = None
        for doc in docs:
            if set(doc) != expected_keys:
                raise RuntimeError(
                    f"extended JSONL keys wrong: {sorted(doc)}")
            if doc["schema"] != 1 or doc["seq"] <= last_seq:
                raise RuntimeError("extended JSONL schema/sequence invalid")
            last_seq = doc["seq"]
            if doc["frame"] < 0 or doc["thread"] < 1:
                raise RuntimeError("extended JSONL frame/thread invalid")
            if doc["msg"] == "GX_LOG_TEST_FRAME: update":
                frame_log = doc
            if doc["msg"] == "GX_LOG_TEST_EVENT: scoped":
                scoped = doc
            if doc["event"] == "log_summary":
                summary_doc = doc
        if not frame_log or frame_log["section"] != "update" \
                or frame_log["event"] != "frame" or frame_log["frame"] < 1:
            raise RuntimeError("extended JSONL frame scope missing")
        if not summary_doc or not summary_doc["msg"].startswith(
                "GX_LOG_SUMMARY:"):
            raise RuntimeError("extended JSONL summary missing")
        if not scoped or scoped["section"] != "test" \
                or scoped["event"] != "event" \
                or scoped["fields"] != "kind=unit" \
                or not scoped["source"].endswith("debug.c") \
                or scoped["line"] <= 0 or not scoped["func"]:
            raise RuntimeError("extended JSONL call-site/scope fields bad")
        if not [doc for doc in docs if doc["section"] == "json"
                and doc["event"] == "document"]:
            raise RuntimeError("extended JSONL missing json.document event")
        scene_events = [doc for doc in docs if doc["section"] == "scene"
                        and doc["event"] == "switch"]
        if len(scene_events) != 1 \
                or scene_events[0]["level"] != "NOTICE" \
                or "from=" not in scene_events[0]["fields"] \
                or "to=" not in scene_events[0]["fields"] \
                or not scene_events[0]["source"].endswith("scene.c"):
            raise RuntimeError(
                "scene.switch runtime event missing or repeated")
        if any(doc["section"] == "json" and doc["event"] == "field"
               for doc in docs) or any(doc["msg"].startswith("JSON:")
               for doc in docs):
            raise RuntimeError("default debug JSONL leaked trace JSON fields")
        if not report_path.is_file():
            raise RuntimeError("error report file missing")
        report = json.loads(report_path.read_text())
        if "GX_LOG_TEST_ERROR" not in report.get("message", "") \
                or report.get("level") != "ERROR" \
                or report.get("error", {}).get("code") is None \
                or report.get("last_error", {}).get("code") != 6 \
                or not report.get("last_error", {}).get("file", "").endswith(
                    "debug.c"):
            raise RuntimeError(f"error report fields wrong: {report}")
    #ai: GX-I265 — per-field marshal events are trace-only and pointer-free.
    with tempfile.TemporaryDirectory(prefix="log_json_fields_",
                                     dir="/tmp/opencode") as temporary:
        field_path = Path(temporary) / "fields.jsonl"
        field_env = audit.scene_env({
            "GX_FIXED_DT": "0.0166666667",
            "GX_FRAMES": "5",
            "GX_LOG_JSONL": "1",
            "GX_LOG_FILE": str(field_path),
            "GX_LOG_CONSOLE": "0",
            "GX_LOG_MODULE_LEVELS": "common=trace",
        }, clean=True)
        with audit.settings_preserved():
            audit.run_scene("--gfx", field_env, width=None, height=None,
                fps=None, frames=5, timeout=120, check=True)
        field_docs = [json.loads(line) for line in
                      field_path.read_text(encoding="utf-8").splitlines()]
        field_events = [doc for doc in field_docs
                        if doc["section"] == "json"
                        and doc["event"] == "field"]
        if not field_events:
            raise RuntimeError("trace JSON field events missing")
        for doc in field_events:
            if doc["level"] != "TRACE" \
                    or not doc["fields"].startswith("key="):
                raise RuntimeError("JSON field event level/fields wrong")
            if "<0x" in doc["msg"]:
                raise RuntimeError("JSON field event leaked a raw address")
    #ai: GX-I264 — counters/summary, rotation, independent sink filter
    with tempfile.TemporaryDirectory(prefix="log_summary_",
                                     dir="/tmp/opencode") as temporary:
        summary_path = Path(temporary) / "summary.log"
        summary_env = audit.scene_env({
            "GX_FIXED_DT": "0.0166666667",
            "GX_FRAMES": "15",
            "GX_LOG_FILE": str(summary_path),
            "GX_LOG_CONSOLE": "0",
            "GX_LOG_DEDUP": "1",
            "GX_LOG_TEST_REPEAT": "5",
            "GX_LOG_SUMMARY": "1",
        }, clean=True)
        with audit.settings_preserved():
            audit.run_scene("--gfx", summary_env, width=None, height=None,
                fps=None, frames=15, timeout=120, check=True)
        summary_text = summary_path.read_text()
        summary_matches = re.findall(
            r"GX_LOG_SUMMARY: emitted=(\d+) filtered=(\d+) deduped=(\d+) "
            r"truncated=(\d+) ring_overwritten=(\d+) sink_errors=(\d+) "
            r"rotations=(\d+)", summary_text)
        if len(summary_matches) != 1:
            raise RuntimeError("log summary missing or duplicated")
        emitted, filtered, deduped, truncated, _, sink_errors, _ = (
            int(value) for value in summary_matches[0])
        if emitted < 50 or deduped < 4 or sink_errors != 0:
            raise RuntimeError(
                f"log summary counters bad: {summary_matches[0]}")
    with tempfile.TemporaryDirectory(prefix="log_rotate_",
                                     dir="/tmp/opencode") as temporary:
        rotate_path = Path(temporary) / "rotate.log"
        rotate_env = audit.scene_env({
            "GX_FIXED_DT": "0.0166666667",
            "GX_FRAMES": "25",
            "GX_LOG_FILE": str(rotate_path),
            "GX_LOG_CONSOLE": "0",
            "GX_LOG_FILE_MAX_BYTES": "1024",
            "GX_LOG_FILE_KEEP": "2",
            "GX_LOG_TEST_REPEAT": "5",
            "GX_LOG_SUMMARY": "1",
        }, clean=True)
        with audit.settings_preserved():
            audit.run_scene("--gfx", rotate_env, width=None, height=None,
                fps=None, frames=25, timeout=120, check=True)
        rotated_one = rotate_path.with_name(rotate_path.name + ".1")
        rotated_two = rotate_path.with_name(rotate_path.name + ".2")
        rotated_three = rotate_path.with_name(rotate_path.name + ".3")
        if not rotate_path.is_file() or not rotated_one.is_file() \
                or not rotated_two.is_file() or rotated_three.exists():
            raise RuntimeError("log rotation generations wrong")
        rotate_text = rotate_path.read_text()
        match = re.search(r"rotations=(\d+)", rotate_text)
        if not match or int(match.group(1)) < 1:
            raise RuntimeError("log rotation counter did not advance")
    with tempfile.TemporaryDirectory(prefix="log_filter_",
                                     dir="/tmp/opencode") as temporary:
        filter_path = Path(temporary) / "filtered.log"
        filter_env = audit.scene_env({
            "GX_FIXED_DT": "0.0166666667",
            "GX_FRAMES": "15",
            "GX_LOG_FILE": str(filter_path),
            "GX_LOG_CONSOLE": "0",
            "GX_LOG_FILE_LEVEL": "warning",
            "GX_LOG_TEST_REPEAT": "5",
        }, clean=True)
        with audit.settings_preserved():
            audit.run_scene("--gfx", filter_env, width=None, height=None,
                fps=None, frames=15, timeout=120, check=True)
        filter_text = filter_path.read_text() if filter_path.is_file() else ""
        if "GX_LOG_TEST: repeat" in filter_text or "[ INFO ]" in filter_text:
            raise RuntimeError("GX_LOG_FILE_LEVEL did not filter INFO")
    return True


def mem_leg():
    #opencode: GX_MEM_DEBUG=1 must dump the allocator accounting at exit:
    #   the totals balance (allocs - frees == live) and the peaks dominate.
    environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_FRAMES": "30",
        "GX_MEM_DEBUG": "1",
    }, clean=True)
    with audit.settings_preserved():
        result = audit.run_scene("--gfx", environment, width=None,
            height=None, fps=None, frames=30, timeout=120, check=True)
    output = audit.strip_ansi(result.stdout or "")
    summary = re.search(
        r"GX_MEM: live=(\d+) bytes=(\d+) peak=(\d+) peak_bytes=(\d+) "
        r"allocs=(\d+) frees=(\d+) leaks=(\d+) leak_bytes=(\d+)", output)
    if not summary:
        raise RuntimeError("memory summary missing")
    live, live_bytes, peak, peak_bytes, allocs, frees, leaks, leak_bytes = (
        int(value) for value in summary.groups())
    if allocs < 50 or frees < 40:
        raise RuntimeError(f"too few allocations tracked: {allocs}/{frees}")
    if allocs - frees != live:
        raise RuntimeError(
            f"accounting does not balance: {allocs}-{frees} != {live}")
    if peak < live or peak_bytes < live_bytes:
        raise RuntimeError(
            f"peaks below live: {peak}/{peak_bytes} < {live}/{live_bytes}")
    if peak_bytes < 1000000:
        raise RuntimeError(f"peak bytes implausibly low: {peak_bytes}")
    if leaks > 64:
        raise RuntimeError(f"too many live allocations at exit: {leaks}")
    #opencode: leak entries must carry an allocation site (symbol+offset for
    #   exported callers, base-relative +0x… for static ones)
    if "GX_MEM: leak" in output and not re.search(
            r"site=(\+0x[0-9a-f]+|[A-Za-z_][\w:]*\+0x[0-9a-f]+)", output):
        raise RuntimeError("leak entries carry no allocation site")
    return live, live_bytes, leaks, leak_bytes


def watch_leg():
    environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_FRAMES": "40",
        "GX_DEBUG_WATCH_TEST": "1",
    }, clean=True)
    with audit.settings_preserved():
        result = audit.run_scene("--gfx", environment, width=None,
            height=None, fps=None, frames=40, timeout=120, check=True)
    output = audit.strip_ansi(result.stdout or "")
    if "GX_WATCH: frameCount registered" not in output:
        raise RuntimeError("watch registration missing")
    values = [int(value) for value in WATCH_RE.findall(output)]
    if len(values) < 3:
        raise RuntimeError(f"too few watch samples: {values}")
    if values != sorted(values) or len(set(values)) != len(values):
        raise RuntimeError(f"watch values not strictly increasing: {values}")
    #opencode: threshold variant — a "> N" condition logs exactly one rising
    #   edge (not every change) and the crossing value satisfies the bound.
    threshold_env = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_FRAMES": "40",
        "GX_DEBUG_WATCH_TEST": "1",
        "GX_DEBUG_WATCH_TEST_THRESHOLD": "20",
    }, clean=True)
    with audit.settings_preserved():
        result = audit.run_scene("--gfx", threshold_env, width=None,
            height=None, fps=None, frames=40, timeout=120, check=True)
    threshold_output = audit.strip_ansi(result.stdout or "")
    crossed = re.findall(r"GX_WATCH: frameCount=(\d+) crossed >20",
        threshold_output)
    if len(crossed) != 1:
        raise RuntimeError(f"threshold watch lines: {crossed}")
    if int(crossed[0]) <= 20:
        raise RuntimeError(f"threshold crossing value {crossed[0]} <= 20")
    return len(values)


def backtrace_leg():
    environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_FRAMES": "20",
        "GX_DEBUG_BACKTRACE": "10",
    }, clean=True)
    with audit.settings_preserved():
        result = audit.run_scene("--gfx", environment, width=None,
            height=None, fps=None, frames=20, timeout=120, check=True)
    output = audit.strip_ansi(result.stdout or "")
    if "STACK (" not in output:
        raise RuntimeError("on-demand backtrace missing")
    stack_text = output.split("STACK (", 1)[-1]
    if "gX_" not in stack_text:
        raise RuntimeError("on-demand backtrace has no symbols")
    return True


def runtime_diagnostics_leg():
    #ai: GX-I336 — runtime diagnostic events carry stable section/event/fields;
    #   missing settings is INFO, scene switch is transition-only, and audio
    #   wavetable load levels distinguish success, trailing bytes and failures.
    with tempfile.TemporaryDirectory(prefix="runtime_diag_",
                                     dir="/tmp/opencode") as temporary:
        work = Path(temporary)
        jsonl_path = work / "run.jsonl"
        environment = audit.scene_env({
            "GX_FIXED_DT": "0.0166666667",
            "GX_FRAMES": "10",
            "GX_LOG_JSONL": "1",
            "GX_LOG_FILE": str(jsonl_path),
            "GX_LOG_CONSOLE": "0",
            "GX_SETTINGS_PATH": str(work / "missing-settings.json"),
            "GX_NO_SETTINGS_SAVE": "1",
        }, clean=True)
        audit.run_scene("--gfx", environment, width=None, height=None,
            fps=None, frames=10, timeout=120, check=True)
        docs = [json.loads(line) for line in
                jsonl_path.read_text(encoding="utf-8").splitlines()]
        fallback = [doc for doc in docs if doc["section"] == "settings"
                    and doc["event"] == "load_fallback"]
        if len(fallback) != 1 or fallback[0]["level"] != "INFO" \
                or "reason=missing" not in fallback[0]["fields"] \
                or "source=defaults" not in fallback[0]["fields"] \
                or not fallback[0]["source"].endswith("settings.c"):
            raise RuntimeError(
                "settings.load_fallback runtime event missing")
        scene_events = [doc for doc in docs if doc["section"] == "scene"
                        and doc["event"] == "switch"]
        if len(scene_events) != 1 or scene_events[0]["level"] != "NOTICE":
            raise RuntimeError("scene.switch runtime transition bad")
    with tempfile.TemporaryDirectory(prefix="runtime_audio_",
                                     dir="/tmp/opencode") as temporary:
        jsonl_path = Path(temporary) / "tests.jsonl"
        environment = audit.scene_env({
            "GX_FIXED_DT": "0.0166666667",
            "GX_LOG_JSONL": "1",
            "GX_LOG_FILE": str(jsonl_path),
            "GX_LOG_CONSOLE": "0",
        }, clean=True)
        result = subprocess.run([str(BIN), "--test-only"], cwd=ROOT,
            env=environment, text=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, timeout=120)
        if result.returncode != 0:
            raise RuntimeError(
                f"test-only failed for audio diagnostics: "
                f"{result.returncode}")
        docs = [json.loads(line) for line in
                jsonl_path.read_text(encoding="utf-8").splitlines()]
        audio = [doc for doc in docs if doc["section"] == "audio"
                 and doc["event"] == "wavetable_load"]
        levels = {doc["level"] for doc in audio}
        if not {"NOTICE", "WARNING", "ERROR"}.issubset(levels):
            raise RuntimeError(
                f"audio.wavetable_load levels missing: {sorted(levels)}")
        if not any("trailing=1" in doc["fields"]
                   and "reason=trailing-bytes" in doc["fields"]
                   for doc in audio if doc["level"] == "WARNING"):
            raise RuntimeError("audio.wavetable_load trailing warning missing")
        if not any("reason=open" in doc["fields"]
                   for doc in audio if doc["level"] == "ERROR"):
            raise RuntimeError("audio.wavetable_load open error missing")
    return True


def agent_protocol_leg():
    #ai: GX-I338 — runtime agent command file executes read-only state
    #   queries after load and returns one JSONL response per command.
    with tempfile.TemporaryDirectory(prefix="agent_protocol_",
                                     dir="/tmp/opencode") as temporary:
        work = Path(temporary)
        output = work / "responses.jsonl"
        commands = work / "commands.json"
        commands.write_text(json.dumps({
            "schema": 1,
            "commands": [
                {"id": "hello", "command": "hello"},
                {"id": "state", "command": "state"},
                {"id": "settings", "command": "settings.values"},
                {"id": "logs", "command": "logs.recent"},
                {"id": "error", "command": "error.last"},
            ],
        }), encoding="utf-8")
        environment = audit.scene_env({
            "GX_FIXED_DT": "0.0166666667",
            "GX_LOG_CONSOLE": "0",
        }, clean=True)
        audit.run_scene("--gfx", environment, width=None, height=None,
            fps=None, frames=5, timeout=120, check=True,
            extra_args=("--agent-file", str(commands), "--agent-out",
                        str(output), "--logLevel", "none"))
        docs = [json.loads(line) for line in
                output.read_text(encoding="utf-8").splitlines()]
        ids = [doc.get("id") for doc in docs]
        if ids != ["hello", "state", "settings", "logs", "error"]:
            raise RuntimeError(f"agent protocol response ids wrong: {ids}")
        if not all(doc.get("schema") == 1 and doc.get("ok") is True
                   for doc in docs):
            raise RuntimeError("agent protocol response envelope wrong")
        state = docs[1].get("result", {})
        if state.get("scene", {}).get("index") != 13 \
                or "window" not in state:
            raise RuntimeError("agent protocol state snapshot wrong")
        settings_values = docs[2].get("result", {})
        if "uiLevel" not in settings_values \
                or "masterVolume" not in settings_values:
            raise RuntimeError("agent protocol settings.values missing")
        if not isinstance(docs[3].get("result", {}).get("lines"), list):
            raise RuntimeError("agent protocol logs.recent missing")
        if "present" not in docs[4].get("result", {}):
            raise RuntimeError("agent protocol error.last missing")
    return True


def agent_channel_leg():
    #ai: GX-I338 slice 2 — live stdio channel: ready line, JSONL requests,
    #   subscribe event stream from the log tap, unsubscribe and shutdown.
    environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_LOG_CONSOLE": "0",
        "GX_LOG_TEST_EVENT": "1",
    }, clean=True)
    proc = subprocess.Popen([str(BIN), "--gfx", "--agent-stdio"],
        cwd=ROOT, env=environment, stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    buffer = b""

    def read_line(timeout):
        nonlocal buffer
        deadline = time.monotonic() + timeout
        fd = proc.stdout.fileno()
        while True:
            if b"\n" in buffer:
                raw, buffer = buffer.split(b"\n", 1)
                if raw.strip():
                    return json.loads(raw.decode("utf-8"))
                continue
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError("agent channel read timeout")
            ready, _, _ = select.select([fd], [], [], remaining)
            if not ready:
                raise RuntimeError("agent channel read timeout")
            chunk = os.read(fd, 4096)
            if not chunk:
                raise RuntimeError("agent channel closed stdout")
            buffer += chunk

    def send(document):
        proc.stdin.write((json.dumps(document) + "\n").encode("utf-8"))
        proc.stdin.flush()

    try:
        ready = read_line(20)
        if ready.get("type") != "ready" or ready.get("schema") != 1 \
                or ready.get("events") is not True \
                or ready.get("capability") != "observe" \
                or ready.get("writable") is not False:
            raise RuntimeError(f"agent channel ready line wrong: {ready}")
        send({"schema": 1, "id": "sub", "command": "subscribe",
              "args": {"level": "error"}})
        send({"schema": 1, "id": "state", "command": "state"})
        send({"schema": 1, "id": "bad", "command": "missing"})
        send({"schema": 1, "id": "deny", "command": "settings.set",
              "args": {"key": "uiLevel", "value": 1}})
        responses = {}
        event = None
        deadline = time.monotonic() + 20
        while (not {"sub", "state", "bad", "deny"}.issubset(responses)
               or event is None) and time.monotonic() < deadline:
            doc = read_line(max(0.1, deadline - time.monotonic()))
            if doc.get("type") == "response":
                responses[doc.get("id")] = doc
            elif doc.get("type") == "event":
                inner = doc.get("event", {})
                if inner.get("section") == "test" \
                        and inner.get("event") == "error":
                    event = inner
        if not responses.get("sub", {}).get("ok") \
                or responses["sub"].get("result", {}).get("subscribed") is not True:
            raise RuntimeError("agent channel subscribe response wrong")
        if not responses.get("state", {}).get("ok") \
                or responses["state"].get("result", {}).get("scene", {}).get(
                    "index") != 13:
            raise RuntimeError("agent channel state response wrong")
        if responses.get("bad", {}).get("ok") is not False \
                or responses["bad"].get("error", {}).get("code") \
                    != "unknown_command":
            raise RuntimeError("agent channel unknown command response wrong")
        if responses.get("deny", {}).get("ok") is not False \
                or responses["deny"].get("error", {}).get("code") \
                    != "capability_denied":
            raise RuntimeError("agent channel observe capability gate wrong")
        if not event or event.get("level") != "ERROR" \
                or event.get("fields") != "kind=failure" \
                or "GX_LOG_TEST_ERROR" not in event.get("msg", ""):
            raise RuntimeError(f"agent channel log event wrong: {event}")
        send({"schema": 1, "id": "unsub", "command": "unsubscribe"})
        send({"schema": 1, "id": "bye", "command": "shutdown"})
        seen = set()
        deadline = time.monotonic() + 10
        while "bye" not in seen and time.monotonic() < deadline:
            doc = read_line(max(0.1, deadline - time.monotonic()))
            if doc.get("type") == "response":
                seen.add(doc.get("id"))
        if "unsub" not in seen or "bye" not in seen:
            raise RuntimeError("agent channel unsubscribe/shutdown missing")
        returncode = proc.wait(timeout=10)
        if returncode != 0:
            raise RuntimeError(
                f"agent channel exited {returncode} on shutdown")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            try:
                stream.close()
            except OSError:
                pass
    return True


def agent_channel_action_leg():
    #ai: GX-I338 — author capability enables typed channel-only actions:
    #   settings.set, scene.switch, pending/busy and same-scene rules, and
    #   agent modes never auto-persist settings on unload.
    fd, settings_name = tempfile.mkstemp(
        prefix="agent_action_settings_", suffix=".json", dir="/tmp/opencode")
    os.close(fd)
    settings_file = Path(settings_name)
    original_settings = (ROOT / "resources" / "settings.json").read_bytes()
    settings_file.write_bytes(original_settings)
    environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_LOG_CONSOLE": "0",
    }, clean=True)
    environment.pop("GX_NO_SETTINGS_SAVE", None)
    environment["GX_SETTINGS_PATH"] = str(settings_file)
    proc = subprocess.Popen([str(BIN), "--gfx", "--agent-stdio",
        "--agent-capability", "author"], cwd=ROOT, env=environment,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE)
    buffer = b""

    def read_line(timeout):
        nonlocal buffer
        deadline = time.monotonic() + timeout
        fd_in = proc.stdout.fileno()
        while True:
            if b"\n" in buffer:
                raw, buffer = buffer.split(b"\n", 1)
                if raw.strip():
                    return json.loads(raw.decode("utf-8"))
                continue
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError("agent action channel read timeout")
            ready, _, _ = select.select([fd_in], [], [], remaining)
            if not ready:
                raise RuntimeError("agent action channel read timeout")
            chunk = os.read(fd_in, 4096)
            if not chunk:
                raise RuntimeError("agent action channel closed stdout")
            buffer += chunk

    def send(document):
        proc.stdin.write((json.dumps(document) + "\n").encode("utf-8"))
        proc.stdin.flush()

    try:
        ready = read_line(20)
        if ready.get("type") != "ready" \
                or ready.get("capability") != "author" \
                or ready.get("writable") is not True:
            raise RuntimeError(f"agent author ready line wrong: {ready}")
        boot_pending = True
        for attempt in range(40):
            boot_id = f"boot{attempt}"
            send({"schema": 1, "id": boot_id, "command": "state"})
            boot_doc = None
            deadline_boot = time.monotonic() + 5
            while boot_doc is None and time.monotonic() < deadline_boot:
                candidate = read_line(
                    max(0.1, deadline_boot - time.monotonic()))
                if candidate.get("id") == boot_id:
                    boot_doc = candidate
            if not boot_doc or boot_doc.get("ok") is not True:
                raise RuntimeError(
                    f"agent boot state poll failed: {boot_doc}")
            boot_pending = boot_doc.get("result", {}).get(
                "scene", {}).get("pending")
            if boot_pending is False:
                break
            time.sleep(0.05)
        if boot_pending is not False:
            raise RuntimeError("agent boot scene switch never settled")
        send({"schema": 1, "id": "sub", "command": "subscribe",
              "args": {"level": "notice"}})
        send({"schema": 1, "id": "set", "command": "settings.set",
              "args": {"key": "uiLevel", "value": 1}})
        send({"schema": 1, "id": "vals", "command": "settings.values"})
        switch = {"schema": 1, "id": "switch", "command": "scene.switch",
                  "args": {"name": "TITLE"}}
        pending_state = {"schema": 1, "id": "pending_state",
                         "command": "state"}
        same_pending = {"schema": 1, "id": "same_pending",
                        "command": "scene.switch",
                        "args": {"name": "TITLE"}}
        busy = {"schema": 1, "id": "switch_busy", "command": "scene.switch",
                "args": {"name": "RENDERER_BACKGROUND"}}
        caps = {"schema": 1, "id": "caps", "command": "capabilities"}
        proc.stdin.write(("".join(json.dumps(doc) + "\n" for doc in
                                  (switch, pending_state, same_pending,
                                   busy, caps))).encode("utf-8"))
        proc.stdin.flush()
        responses = {}
        switched = False
        deadline = time.monotonic() + 20
        expected = {"sub", "set", "vals", "switch", "pending_state",
                    "same_pending", "switch_busy", "caps"}
        while (not expected.issubset(responses) or not switched) \
                and time.monotonic() < deadline:
            doc = read_line(max(0.1, deadline - time.monotonic()))
            if doc.get("type") == "response":
                responses[doc.get("id")] = doc
            elif doc.get("type") == "event":
                inner = doc.get("event", {})
                if inner.get("section") == "scene" \
                        and inner.get("event") == "switch" \
                        and "to=1" in inner.get("fields", ""):
                    switched = True
        if responses.get("set", {}).get("ok") is not True \
                or responses["set"].get("result", {}).get("value") != 1:
            raise RuntimeError("agent settings.set response wrong")
        if responses.get("vals", {}).get("result", {}).get(
                "uiLevel") != 1:
            raise RuntimeError("agent settings.set not visible in values")
        if responses.get("switch", {}).get("ok") is not True \
                or responses["switch"].get("result", {}).get(
                    "index") != 1:
            raise RuntimeError("agent scene.switch response wrong")
        pending_scene = responses.get("pending_state", {}).get(
            "result", {}).get("scene", {})
        if pending_scene.get("index") != 1 \
                or pending_scene.get("pending") is not True:
            raise RuntimeError(
                f"agent pending state not exposed: {pending_scene}")
        same_pending_result = responses.get("same_pending", {}).get(
            "result", {})
        if responses.get("same_pending", {}).get("ok") is not True \
                or same_pending_result.get("requested") is not False \
                or same_pending_result.get("pending") is not True \
                or same_pending_result.get("alreadyPending") is not True:
            raise RuntimeError(
                f"agent same pending scene response wrong: "
                f"{responses.get('same_pending')}")
        if responses.get("switch_busy", {}).get("ok") is not False \
                or responses["switch_busy"].get("error", {}).get(
                    "code") != "busy":
            raise RuntimeError(
                f"agent pending scene.switch overwrite not rejected: "
                f"{responses.get('switch_busy')}")
        caps_result = responses.get("caps", {}).get("result", {})
        if responses.get("caps", {}).get("ok") is not True \
                or caps_result.get("read_only") is not False \
                or caps_result.get("writable") is not True \
                or caps_result.get("transport") != "stdio-jsonl":
            raise RuntimeError(
                f"agent channel capability metadata wrong: "
                f"{responses.get('caps')}")
        if not switched:
            raise RuntimeError("agent scene.switch event missing")
        extras = {
            "same": {"schema": 1, "id": "same", "command": "scene.switch",
                     "args": {"name": "TITLE"}},
            "badscene": {"schema": 1, "id": "badscene",
                         "command": "scene.switch",
                         "args": {"name": "WORLD"}},
            "badname": {"schema": 1, "id": "badname",
                        "command": "scene.switch",
                        "args": {"name": None}},
            "badrange": {"schema": 1, "id": "badrange",
                         "command": "settings.set",
                         "args": {"key": "musicVolume", "value": 1.5}},
            "badtype": {"schema": 1, "id": "badtype",
                        "command": "settings.set",
                        "args": {"key": "uiLevel", "value": "one"}},
            "badkey": {"schema": 1, "id": "badkey",
                       "command": "settings.set",
                       "args": {"key": "noSuchKey", "value": 1}},
        }
        for document in extras.values():
            send(document)
        send({"schema": 1, "id": "state", "command": "state"})
        send({"schema": 1, "id": "vals_after", "command": "settings.values"})
        send({"schema": 1, "id": "bye", "command": "shutdown"})
        tail = {}
        deadline = time.monotonic() + 15
        expected_tail = set(extras) | {"state", "vals_after", "bye"}
        while not expected_tail.issubset(tail) \
                and time.monotonic() < deadline:
            doc = read_line(max(0.1, deadline - time.monotonic()))
            if doc.get("type") == "response":
                tail[doc.get("id")] = doc
        if not expected_tail.issubset(tail):
            raise RuntimeError(
                f"agent action tail responses missing: {sorted(tail)}")
        same = tail["same"]
        if same.get("ok") is not True \
                or same.get("result", {}).get("requested") is not False \
                or same.get("result", {}).get("pending") is not False \
                or same.get("result", {}).get("alreadyActive") is not True:
            raise RuntimeError(f"agent same-scene switch response wrong: {same}")
        for key in ("badscene", "badname", "badrange", "badtype", "badkey"):
            if tail[key].get("ok") is not False \
                    or tail[key].get("error", {}).get(
                        "code") != "invalid_argument":
                raise RuntimeError(
                    f"agent negative action {key} not rejected: {tail[key]}")
        state_response = tail.get("state")
        scene_state = (state_response or {}).get("result", {}).get(
            "scene", {})
        if state_response is None \
                or state_response.get("ok") is not True \
                or scene_state.get("index") != 1 \
                or scene_state.get("pending") is not False:
            raise RuntimeError(
                f"agent state after scene.switch wrong: {state_response}")
        after_values = tail.get("vals_after", {}).get("result", {})
        if after_values.get("uiLevel") != 1 \
                or after_values.get("musicVolume") == 1.5:
            raise RuntimeError(
                "agent rejected settings.set still changed values")
        returncode = proc.wait(timeout=10)
        if returncode != 0:
            raise RuntimeError(
                f"agent action channel exited {returncode}")
        if settings_file.read_bytes() != original_settings:
            raise RuntimeError(
                "agent action mode persisted settings on unload")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            try:
                stream.close()
            except (OSError, ValueError):
                pass
        try:
            settings_file.unlink()
        except OSError:
            pass
    return True


def agent_channel_edges_leg():
    #ai: GX-I338 — malformed/null/NUL request rejection, numeric subscribe
    #   levels, fragmented input, exact 8192-byte line boundary, oversize
    #   recovery, EOF final line, broken stdout exit and stderr log routing.
    environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_LOG_CONSOLE": "0",
    }, clean=True)
    session = _AgentChannel(env=environment)
    try:
        ready = session.read_line(20)
        if ready.get("type") != "ready" \
                or ready.get("capability") != "observe" \
                or ready.get("writable") is not False:
            raise RuntimeError(f"agent edge ready line wrong: {ready}")
        checks = [
            (b'{"schema":1,"id":"shutdown_null","command":"shutdown",'
             b'"args":null}\n', "invalid_argument"),
            (b'{"schema":1,"id":"shutdown_arr","command":"shutdown",'
             b'"args":[]}\n', "invalid_argument"),
            (b'{"schema":1,"id":"unsub_null","command":"unsubscribe",'
             b'"args":null}\n', "invalid_argument"),
            (b'{"schema":1,"id":"sub_bad","command":"subscribe",'
             b'"args":{"level":"banana"}}\n', "invalid_argument"),
            (b'{"schema":1,"id":"raw_nul","command":"hello",'
             b'"args":{"x":"a\x00b"}}\n', "invalid_json"),
            (b'{"schema":1,"id":"esc_nul","command":"hello\\u0000x"}\n',
             "invalid_json"),
            (b"{bad\n", "invalid_json"),
            (b'{"schema":null,"id":"ns","command":"hello"}\n',
             "invalid_schema"),
            (b'{"schema":1,"id":"nc","command":null}\n', "invalid_schema"),
            (b'{"schema":1,"id":"na","command":"hello","args":[]}\n',
             "invalid_argument"),
        ]
        for payload, code in checks:
            _agent_expect_error(session, payload, code)
        session.send({"schema": 1, "id": "sub_num", "command": "subscribe",
                      "args": {"level": 10}})
        sub = session.read_line(20)
        if sub.get("ok") is not True \
                or sub.get("result", {}).get("level") != "ERROR" \
                or sub.get("result", {}).get("levelNumber") != 10:
            raise RuntimeError(f"numeric subscribe level rejected: {sub}")
        session.send({"schema": 1, "id": "unsub_ok",
                      "command": "unsubscribe"})
        unsub = session.read_line(20)
        if unsub.get("ok") is not True \
                or unsub.get("result", {}).get("subscribed") is not False:
            raise RuntimeError(f"unsubscribe response wrong: {unsub}")

        frag = json.dumps({"schema": 1, "id": "frag",
                           "command": "hello"}).encode("utf-8")
        for chunk in (frag[:7], frag[7:19], frag[19:]):
            session.send_bytes(chunk)
            time.sleep(0.05)
        session.send_bytes(b"\n")
        frag_response = session.read_line(20)
        if frag_response.get("id") != "frag" \
                or frag_response.get("ok") is not True:
            raise RuntimeError(
                f"fragmented agent request failed: {frag_response}")

        max_line = json.dumps({"schema": 1, "id": "max8192",
                               "command": "hello"},
                              separators=(",", ":")).encode("utf-8")
        max_line += b" " * (8192 - len(max_line))
        if len(max_line) != 8192:
            raise RuntimeError("test fixture wrong 8192-byte line")
        session.send_bytes(max_line + b"\n")
        max_response = session.read_line(20)
        if max_response.get("id") != "max8192" \
                or max_response.get("ok") is not True:
            raise RuntimeError(
                f"exact 8192-byte request rejected: {max_response}")
        too_long = json.dumps({"schema": 1, "id": "too_long",
                               "command": "hello"},
                              separators=(",", ":")).encode("utf-8")
        too_long += b" " * (8193 - len(too_long))
        _agent_expect_error(session, too_long + b"\n", "line_too_long")
        session.send({"schema": 1, "id": "recover", "command": "state"})
        recover = session.read_line(20)
        if recover.get("id") != "recover" \
                or recover.get("ok") is not True \
                or recover.get("result", {}).get("scene", {}).get(
                    "index") != 13:
            raise RuntimeError(
                f"agent channel did not recover after oversize: {recover}")
        session.send({"schema": 1, "id": "bye", "command": "shutdown"})
        bye = session.read_line(20)
        if bye.get("id") != "bye" or bye.get("ok") is not True:
            raise RuntimeError(f"agent edge shutdown response wrong: {bye}")
        returncode = session.proc.wait(timeout=10)
        if returncode != 0:
            raise RuntimeError(
                f"agent edge channel exited {returncode}")
    finally:
        session.finish()

    eof_session = _AgentChannel(env=environment)
    try:
        if eof_session.read_line(20).get("type") != "ready":
            raise RuntimeError("agent EOF session missing ready line")
        eof_session.send_bytes(
            b'{"schema":1,"id":"eof_final","command":"hello"}')
        eof_session.proc.stdin.close()
        returncode = eof_session.proc.wait(timeout=10)
        raw = eof_session.buffer + eof_session.proc.stdout.read()
        docs = [json.loads(line.decode("utf-8"))
                for line in raw.splitlines() if line.strip()]
        if returncode != 0 or len(docs) != 1 \
                or docs[0].get("id") != "eof_final" \
                or docs[0].get("ok") is not True:
            raise RuntimeError(
                f"agent EOF final line failed: rc={returncode} docs={docs}")
    finally:
        eof_session.finish()

    broken = _AgentChannel(env=environment, stderr=subprocess.DEVNULL)
    try:
        if broken.read_line(20).get("type") != "ready":
            raise RuntimeError("agent broken-stdout session missing ready line")
        broken.proc.stdout.close()
        try:
            broken.send_bytes(
                b'{"schema":1,"id":"fail_write","command":"hello"}\n')
        except (BrokenPipeError, OSError):
            pass
        try:
            returncode = broken.proc.wait(timeout=10)
        except subprocess.TimeoutExpired as error:
            raise RuntimeError(
                "agent channel hung after stdout reader closed") from error
        if returncode != 1:
            raise RuntimeError(
                f"agent broken stdout exited {returncode}, expected 1")
    finally:
        broken.finish()

    with tempfile.TemporaryDirectory(prefix="agent_console_",
                                     dir="/tmp/opencode") as temporary:
        stderr_path = Path(temporary) / "stderr.log"
        console_env = audit.scene_env({
            "GX_FIXED_DT": "0.0166666667",
            "GX_LOG_CONSOLE": "1",
        }, clean=True)
        with stderr_path.open("wb") as err_stream:
            console = _AgentChannel(
                extra_args=("--logLevel", "info", "--theme",
                            "resources/style/theme.json"),
                env=console_env, stderr=err_stream)
            try:
                ready = console.read_line(20)
                if ready.get("type") != "ready":
                    raise RuntimeError(
                        f"agent console ready line wrong: {ready}")
                console.send({"schema": 1, "id": "bye",
                              "command": "shutdown"})
                bye = console.read_line(20)
                if bye.get("id") != "bye" or bye.get("ok") is not True:
                    raise RuntimeError(
                        f"agent console shutdown wrong: {bye}")
                returncode = console.proc.wait(timeout=10)
                if returncode != 0:
                    raise RuntimeError(
                        f"agent console channel exited {returncode}")
                tail = console.buffer + console.proc.stdout.read()
                for raw_line in tail.splitlines():
                    if raw_line.strip():
                        json.loads(raw_line.decode("utf-8"))
            finally:
                console.finish()
        stderr_text = stderr_path.read_text(
            encoding="utf-8", errors="replace")
        if "Style: theme preset" not in stderr_text:
            raise RuntimeError(
                "pre-ready theme log was not routed to stderr")
    return True


def agent_boot_tests_capability_leg():
    #ai: GX-I338 — an explicit author grant survives GX_RUN_TESTS=1 boot
    #   tests (unit tests reset capability state while running). The runtime
    #   command file reports effective capability metadata in its response.
    with tempfile.TemporaryDirectory(prefix="agent_boot_tests_",
                                     dir="/tmp/opencode") as temporary:
        work = Path(temporary)
        commands = work / "commands.json"
        output = work / "responses.jsonl"
        commands.write_text(json.dumps({
            "schema": 1,
            "commands": [
                {"id": "state", "command": "state"},
                {"id": "caps", "command": "capabilities"},
            ],
        }), encoding="utf-8")
        environment = audit.scene_env({
            "GX_FIXED_DT": "0.0166666667",
            "GX_LOG_CONSOLE": "0",
            "GX_RUN_TESTS": "1",
            "GX_SKIP_TESTS": "0",
        }, clean=True)
        result = subprocess.run(
            [str(BIN), "--gfx", "--agent-file", str(commands),
             "--agent-out", str(output), "--agent-capability", "author"],
            cwd=ROOT, env=environment, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, timeout=120)
        if result.returncode != 0:
            raise RuntimeError(
                f"agent boot-tests run exited {result.returncode}")
        docs = [json.loads(line) for line in
                output.read_text(encoding="utf-8").splitlines()]
        caps = next((doc for doc in docs if doc.get("id") == "caps"), None)
        result_obj = (caps or {}).get("result", {})
        if caps is None or caps.get("ok") is not True \
                or result_obj.get("capability") != "author" \
                or result_obj.get("writable") is not False \
                or result_obj.get("transport") != "cli-command-file":
            raise RuntimeError(
                f"agent author grant lost after boot tests: {caps}")
    return True

def main():
    if not BIN.is_file():
        print("DEBUG_CHECK: missing binary", file=sys.stderr)
        return 1
    try:
        frames = crash_leg()
        samples = watch_leg()
        backtrace_leg()
        live, live_bytes, leaks, leak_bytes = mem_leg()
        assert_leg()
        watchdog_leg()
        log_leg()
        runtime_diagnostics_leg()
        agent_protocol_leg()
        agent_channel_leg()
        agent_channel_action_leg()
        agent_channel_edges_leg()
        agent_boot_tests_capability_leg()
    except (OSError, RuntimeError, ValueError) as error:
        print(f"DEBUG_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    print(f"DEBUG_CHECK: PASS crash trace ({frames} frames, registers, "
          f"symbols, recipe) + variable trace ({samples} increasing samples) "
          f"+ on-demand backtrace + allocator accounting (live {live}/"
          f"{live_bytes} B, leaks {leaks}/{leak_bytes} B) + assert "
          f"macro (message, error slot, fatal abort) + frame watchdog "
          f"(overrun, zone dump, abort) + log system (file sink, dedup, "
          f"module levels, trace sub-levels, JSON, runtime diagnostics, "
          f"agent protocol, stdio channel/actions/edges/boot-tests)")
    return 0

if __name__ == "__main__":
    sys.exit(main())
