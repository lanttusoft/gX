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

import errno
import json
import os
import re
import select
import shutil
import socket
import stat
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
#[ai: idea=GX-I341] minimal module fixture registering complement callback bits.
GX341_MODULE_FLAGS = ("update", "draw", "sceneEnter", "sceneExit",
                      "shutdown", "exitCode", "markupClick", "markupEnsure",
                      "toolsDraw", "overlayOpen", "overlayDraw",
                      "agentProvider")
GX341_FIXTURE_SOURCE = '''\
#include "module/module.h"
static gX_I32 fixture_exit_code(gX_I0) { return 0; }
static gX_I0 fixture_markup_click(const gX_I8 *a, const gX_I8 *b)
{
    (void)a;
    (void)b;
}
static gX_I0 fixture_markup_ensure(const gX_I8 *a) { (void)a; }
static gX_I0 fixture_tools_draw(gX_I0) { }
static gX_I1 fixture_overlay_open(gX_I0) { return 0; }
static gX_I0 fixture_overlay_draw(gX_I0) { }
gX_U32 gX_Module_ABI(gX_I0) { return GX_MODULE_ABI_VERSION; }
gX_I32 gX_Module_Entry(const gX_Module_Host *host)
{
    if (!host || host->abiVersion != GX_MODULE_ABI_VERSION
        || host->structSize < sizeof(gX_Module_Host)) return 1;
    if (host->RegisterExitCode(fixture_exit_code) != 0) return 1;
    if (host->RegisterMarkupClick(fixture_markup_click) != 0) return 1;
    if (host->RegisterMarkupEnsure(fixture_markup_ensure) != 0) return 1;
    if (host->RegisterToolsDraw(fixture_tools_draw) != 0) return 1;
    if (host->RegisterOverlayOpen(fixture_overlay_open) != 0) return 1;
    if (host->RegisterOverlayDraw(fixture_overlay_draw) != 0) return 1;
    return 0;
}
'''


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


class _AgentSocketClient:
    """Small JSONL driver for live --agent-socket Unix-domain tests."""

    def __init__(self, path, timeout=20, proc=None):
        self.sock = None
        deadline = time.monotonic() + timeout
        last_error = None
        while True:
            if proc is not None and proc.poll() is not None:
                raise RuntimeError(
                    f"agent socket server exited {proc.returncode}")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError(
                    f"agent socket connect timeout: {last_error}")
            candidate = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            candidate.settimeout(min(1.0, remaining))
            try:
                candidate.connect(str(path))
            except OSError as error:
                last_error = error
                candidate.close()
                if time.monotonic() >= deadline:
                    raise RuntimeError(
                        f"agent socket connect timeout: {last_error}"
                    ) from last_error
                time.sleep(0.02)
                continue
            candidate.settimeout(10.0)
            self.sock = candidate
            break
        self.buffer = b""
        self.expected = []
        self.responses = {}
        self.seen_response_ids = set()
        self.events = []
        self.ready_seen = 0
        self.request_counter = 0

    def unique_id(self, prefix):
        self.request_counter += 1
        return f"{prefix}_{self.request_counter}"

    def expect_response(self, ids=(), prefixes=()):
        ids = tuple(ids)
        prefixes = tuple(prefixes)
        if not ids and not prefixes:
            raise RuntimeError(
                "agent socket expectation needs an id or prefix")
        for value in ids + prefixes:
            if not isinstance(value, str) or not value:
                raise RuntimeError(
                    "agent socket expectation must be non-empty text")
        self.expected.append((ids, prefixes))

    def _consume_expectation(self, response_id, document):
        for index, (ids, prefixes) in enumerate(self.expected):
            if response_id in ids \
                    or any(response_id.startswith(prefix)
                           for prefix in prefixes):
                del self.expected[index]
                return
        raise RuntimeError(
            f"agent socket unsolicited response id {response_id!r}: "
            f"{document}")

    def _record(self, document):
        if not isinstance(document, dict):
            raise RuntimeError(
                f"agent socket line is not a JSON object: {document!r}")
        if document.get("schema") != 1:
            raise RuntimeError(
                f"agent socket line schema wrong: {document}")
        kind = document.get("type")
        if kind == "ready":
            if self.ready_seen:
                raise RuntimeError(
                    f"agent socket duplicate ready line: {document}")
            self.ready_seen += 1
            return document
        if kind == "event":
            entry = document.get("event")
            if not isinstance(entry, dict):
                raise RuntimeError(
                    f"agent socket event malformed: {document}")
            self.events.append(entry)
            return document
        if kind != "response":
            raise RuntimeError(
                f"agent socket unexpected line type: {document}")
        response_id = document.get("id")
        if not isinstance(response_id, str) or not response_id:
            raise RuntimeError(
                f"agent socket response id missing: {document}")
        if not isinstance(document.get("command"), str) \
                or not document.get("command"):
            raise RuntimeError(
                f"agent socket response command missing: {document}")
        if not isinstance(document.get("ok"), bool):
            raise RuntimeError(
                f"agent socket response ok not boolean: {document}")
        fallback_id = response_id == "input" \
            or response_id.startswith("req-")
        if response_id in self.responses \
                or (response_id in self.seen_response_ids
                    and not fallback_id):
            raise RuntimeError(
                f"agent socket duplicate response id {response_id!r}: "
                f"{document}")
        self.seen_response_ids.add(response_id)
        self._consume_expectation(response_id, document)
        self.responses[response_id] = document
        return document

    def _read_until(self, deadline):
        while True:
            if b"\n" in self.buffer:
                raw, self.buffer = self.buffer.split(b"\n", 1)
                if not raw.strip():
                    continue
                try:
                    document = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as error:
                    raise RuntimeError(
                        f"agent socket line is not JSONL: {raw[:200]!r}"
                    ) from error
                return self._record(document)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            ready, _, _ = select.select([self.sock], [], [], remaining)
            if not ready:
                return None
            try:
                chunk = self.sock.recv(65536)
            except OSError as error:
                raise RuntimeError(
                    f"agent socket read failed: {error}") from error
            if not chunk:
                raise RuntimeError("agent socket closed")
            self.buffer += chunk

    def read_line(self, timeout=20):
        document = self._read_until(time.monotonic() + timeout)
        if document is None:
            raise RuntimeError("agent socket read timeout")
        return document

    def expect_quiet(self, timeout=0.3):
        if self.buffer:
            raise RuntimeError(
                f"agent socket unexpected buffered bytes: "
                f"{self.buffer[:120]!r}")
        document = self._read_until(time.monotonic() + timeout)
        if document is not None:
            raise RuntimeError(
                f"agent socket unexpected line: {document}")
        if self.buffer:
            raise RuntimeError(
                f"agent socket unexpected trailing bytes: "
                f"{self.buffer[:120]!r}")

    def wait_ids(self, ids, timeout=20):
        wanted = list(ids)
        deadline = time.monotonic() + timeout
        while not all(name in self.responses for name in wanted):
            if time.monotonic() >= deadline:
                missing = [name for name in wanted
                           if name not in self.responses]
                raise RuntimeError(
                    f"agent socket missing responses {missing}")
            if self._read_until(deadline) is None:
                missing = [name for name in wanted
                           if name not in self.responses]
                raise RuntimeError(
                    f"agent socket missing responses {missing}")
        return {name: self.responses.pop(name) for name in wanted}

    def wait_response(self, timeout=20):
        deadline = time.monotonic() + timeout
        while not self.responses:
            if time.monotonic() >= deadline:
                raise RuntimeError("agent socket response timeout")
            if self._read_until(deadline) is None:
                raise RuntimeError("agent socket response timeout")
        response_id = next(iter(self.responses))
        return self.responses.pop(response_id)

    def wait_event(self, predicate, timeout=20, start=0):
        deadline = time.monotonic() + timeout
        while True:
            for event in self.events[start:]:
                if predicate(event):
                    return event
            if time.monotonic() >= deadline:
                raise RuntimeError("agent socket event timeout")
            if self._read_until(deadline) is None:
                raise RuntimeError("agent socket event timeout")

    def send_bytes(self, data):
        if self.sock is None:
            raise RuntimeError("agent socket is not connected")
        try:
            self.sock.sendall(data)
        except OSError as error:
            raise RuntimeError(
                f"agent socket write failed: {error}") from error

    def encode_documents(self, documents):
        documents = list(documents)
        for document in documents:
            if not isinstance(document, dict) \
                    or not isinstance(document.get("id"), str):
                raise RuntimeError(
                    "agent socket pipelined request needs an id")
        payload = "".join(json.dumps(document) + "\n"
            for document in documents)
        for document in documents:
            self.expect_response(ids=(document["id"],))
        return payload.encode("utf-8")

    def send_documents(self, documents):
        self.send_bytes(self.encode_documents(documents))

    def send(self, document):
        if isinstance(document, dict) \
                and isinstance(document.get("id"), str):
            self.expect_response(ids=(document["id"],))
        self.send_bytes((json.dumps(document) + "\n").encode("utf-8"))

    def shutdown_write(self):
        try:
            self.sock.shutdown(socket.SHUT_WR)
        except OSError as error:
            raise RuntimeError(
                f"agent socket half-close failed: {error}") from error

    def expect_closed(self, timeout=10):
        if self.sock is None:
            return
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError("agent socket did not close")
            ready, _, _ = select.select([self.sock], [], [], remaining)
            if not ready:
                raise RuntimeError("agent socket did not close")
            try:
                chunk = self.sock.recv(65536)
            except ConnectionResetError:
                return
            except OSError as error:
                if error.errno in (errno.ECONNRESET, errno.ENOTCONN):
                    return
                raise
            if not chunk:
                return

    def close(self):
        if self.sock is None:
            return
        try:
            self.sock.close()
        except OSError:
            pass


def _agent_fields_tokens(fields):
    if not isinstance(fields, str):
        return set()
    return set(fields.split())


def _agent_socket_ready(client, timeout=20, capability="author"):
    expected_writable = capability == "author"
    ready = client.read_line(timeout)
    if ready.get("type") != "ready" or ready.get("schema") != 1 \
            or ready.get("capability") != capability \
            or ready.get("writable") is not expected_writable \
            or ready.get("transport") != "unix-socket" \
            or ready.get("events") is not True \
            or ready.get("subscribed") is not False:
        raise RuntimeError(f"agent socket ready line wrong: {ready}")
    return ready


def _agent_socket_require_ok(document, request_id, command):
    if document.get("schema") != 1 \
            or document.get("type") != "response" \
            or document.get("id") != request_id \
            or document.get("command") != command \
            or document.get("ok") is not True:
        raise RuntimeError(
            f"agent socket response {request_id!r} wrong: {document}")
    return document


def _agent_socket_check_error(client, code, ids=(), prefixes=(),
                              command=None, timeout=20):
    ids = tuple(ids)
    prefixes = tuple(prefixes)
    document = client.wait_response(timeout)
    response_id = document.get("id", "")
    if response_id not in ids \
            and not any(response_id.startswith(prefix)
                        for prefix in prefixes):
        raise RuntimeError(
            f"agent socket error id {response_id!r} not expected: "
            f"{document}")
    error = document.get("error")
    if document.get("schema") != 1 \
            or document.get("type") != "response" \
            or document.get("ok") is not False \
            or not isinstance(error, dict) \
            or error.get("code") != code:
        raise RuntimeError(
            f"agent socket malformed request expected {code}: {document}")
    if command is not None and document.get("command") != command:
        raise RuntimeError(
            f"agent socket malformed request command expected "
            f"{command!r}: {document}")
    return document


def _agent_socket_expect_error(client, payload, code, ids=(),
                               prefixes=(), command=None, timeout=20):
    client.expect_response(ids=ids, prefixes=prefixes)
    client.send_bytes(payload if isinstance(payload, bytes)
                      else (json.dumps(payload) + "\n").encode("utf-8"))
    return _agent_socket_check_error(client, code, ids, prefixes,
                                     command, timeout)


def _agent_socket_wait_settled(client, timeout=20):
    deadline = time.monotonic() + timeout
    while True:
        request_id = client.unique_id("settle")
        client.send({"schema": 1, "id": request_id, "command": "state"})
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError("agent socket scene switch never settled")
        response = client.wait_ids([request_id], remaining)[request_id]
        _agent_socket_require_ok(response, request_id, "state")
        scene = response.get("result", {}).get("scene", {})
        if scene.get("pending") is False:
            return response
        time.sleep(0.05)


def _agent_socket_spawn(endpoint, capability, environment):
    command = [str(BIN), "--gfx", "--targetFPS", "5",
               "--agent-socket", str(endpoint)]
    if capability:
        command += ["--agent-capability", capability]
    return subprocess.Popen(command, cwd=ROOT, env=environment,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL)


def _agent_socket_startup_failure(endpoint, environment,
                                  extra_args=(), require_status=None):
    command = [str(BIN), "--gfx", "--targetFPS", "5",
               "--agent-socket", str(endpoint), *extra_args]
    try:
        result = subprocess.run(command, cwd=ROOT, env=environment,
            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=60)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(
            f"agent socket startup failure hung for {endpoint}") from error
    if result.returncode <= 0 \
            or (require_status is not None
                and result.returncode != require_status):
        raise RuntimeError(
            f"agent socket startup failure exited {result.returncode} "
            f"for {endpoint}")
    return audit.strip_ansi(result.stdout or "")


def _agent_socket_startup_diagnostic(text):
    lower = (text or "").lower()
    subject = any(word in lower
        for word in ("agent", "socket", "local", "endpoint"))
    channel = any(word in lower
        for word in ("channel", "socket", "endpoint", "local"))
    failure = any(word in lower
        for word in ("fail", "error", "cannot", "unable", "reject",
                     "already", "live", "in use", "denied"))
    return subject and channel and failure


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


#[ai: idea=GX-I339] read-only resource inventory shape and safe names.
def _agent_check_resource_snapshot(result, label, require_defaults=False,
                                   require_pending=False,
                                   require_model=False):
    if not isinstance(result, dict):
        raise RuntimeError(f"{label} resources result is not an object")
    for key in ("defaultsLoadAsap", "defaultsLoaded", "defaultsReload"):
        if not isinstance(result.get(key), bool):
            raise RuntimeError(f"{label} resources.{key} is not boolean")
    if result.get("maxSlots") != 6:
        raise RuntimeError(f"{label} resources.maxSlots wrong: {result}")
    active_slots = result.get("activeSlots")
    if not isinstance(active_slots, int) or active_slots < 0 \
            or active_slots > 6:
        raise RuntimeError(f"{label} resources.activeSlots wrong: {result}")
    if require_defaults and (
            result.get("defaultsLoaded") is not True
            or result.get("defaultsLoadAsap") is not False):
        raise RuntimeError(f"{label} resources defaults not loaded: {result}")
    if require_pending and (
            result.get("defaultsLoadAsap") is not True
            or result.get("defaultsLoaded") is not False):
        raise RuntimeError(
            f"{label} one-shot resources unexpectedly loaded defaults: "
            f"{result}")
    slots = result.get("slots")
    if not isinstance(slots, list) or active_slots != len(slots):
        raise RuntimeError(f"{label} resources slots wrong: {result}")
    seen_slot_indexes = set()
    model_found = False
    model_teapot = False
    for slot in slots:
        if not isinstance(slot, dict) \
                or not isinstance(slot.get("index"), int) \
                or not 0 <= slot.get("index") < 6 \
                or slot.get("index") in seen_slot_indexes \
                or not isinstance(slot.get("type"), int) \
                or not isinstance(slot.get("typeName"), str) \
                or not isinstance(slot.get("name"), str) \
                or not isinstance(slot.get("directory"), str) \
                or not isinstance(slot.get("blockSize"), int) \
                or not isinstance(slot.get("capacity"), int) \
                or slot.get("capacity") <= 0 \
                or not isinstance(slot.get("allocated"), int) \
                or slot.get("allocated") <= 0 \
                or not isinstance(slot.get("used"), int) \
                or not isinstance(slot.get("stale"), int):
            raise RuntimeError(f"{label} resources slot malformed: {slot}")
        seen_slot_indexes.add(slot.get("index"))
        entries = slot.get("entries")
        if not isinstance(entries, list) \
                or slot.get("used") != len(entries):
            raise RuntimeError(
                f"{label} resources entries count wrong: {slot}")
        stale_entries = 0
        for entry in entries:
            if not isinstance(entry, dict) \
                    or not isinstance(entry.get("index"), int) \
                    or not isinstance(entry.get("fileName"), str) \
                    or not isinstance(entry.get("fileName2"), str) \
                    or not isinstance(entry.get("stale"), bool):
                raise RuntimeError(
                    f"{label} resources entry malformed: {entry}")
            if entry["stale"]:
                stale_entries += 1
            for key in ("fileName", "fileName2"):
                name = entry[key]
                if name.startswith(("/", "\\")) \
                        or ":" in name \
                        or any(part == ".."
                               for part in name.replace("\\", "/").split("/")):
                    raise RuntimeError(
                        f"{label} resources leaked unsafe name: {entry}")
        if slot.get("stale") != stale_entries:
            raise RuntimeError(
                f"{label} resources stale count wrong: {slot}")
        if slot.get("name") == "modelheap":
            model_found = True
            if slot.get("typeName") != "STRUCT_MODEL" \
                    or slot.get("directory") != "resources/model/":
                raise RuntimeError(
                    f"{label} model resource slot metadata wrong: {slot}")
            if any(entry.get("fileName") == "teapot.glb"
                   for entry in entries):
                model_teapot = True
    if require_model and (not model_found or not model_teapot):
        raise RuntimeError(
            f"{label} default model resources missing: {result}")
    return model_found


#[ai: idea=GX-I339] editor/tool runtime state and active editor identity.
def _agent_check_editor_state(result, label, active_id="", active_index=None,
                              active_name="", expect_host_open=False):
    if not isinstance(result, dict):
        raise RuntimeError(f"{label} editor.state result is not an object")
    flags = result.get("flags")
    expected_flags = ("editor", "theme", "gfx", "script", "wavetable",
                      "synth", "textwriter", "physics", "rail",
                      "background", "sky")
    if not isinstance(flags, dict) \
            or any(not isinstance(flags.get(key), bool)
                   for key in expected_flags):
        raise RuntimeError(f"{label} editor.state flags malformed: {result}")
    for key in ("runtimeActive", "hostOpen", "hostActive", "sessionValid",
                "escapeAvailable"):
        if not isinstance(result.get(key), bool):
            raise RuntimeError(
                f"{label} editor.state.{key} is not boolean: {result}")
    active = result.get("activeEditor")
    if not isinstance(active, dict) \
            or not isinstance(active.get("index"), int) \
            or not isinstance(active.get("id"), str) \
            or not isinstance(active.get("name"), str):
        raise RuntimeError(
            f"{label} editor.state.activeEditor malformed: {result}")
    modal = result.get("modal")
    if not isinstance(modal, dict) \
            or not isinstance(modal.get("active"), bool) \
            or not isinstance(modal.get("count"), int) \
            or not isinstance(modal.get("top"), str):
        raise RuntimeError(f"{label} editor.state.modal malformed: {modal}")
    if active_id:
        if result.get("runtimeActive") is not True \
                or result.get("hostActive") is not True \
                or active.get("index") != active_index \
                or active.get("id") != active_id \
                or active.get("name") != active_name \
                or flags.get(active_id) is not True \
                or sum(1 for key in expected_flags if flags[key]) != 1 \
                or result.get("sessionValid") is not True:
            raise RuntimeError(
                f"{label} active editor state wrong: {result}")
        if result.get("hostOpen") is not expect_host_open:
            raise RuntimeError(
                f"{label} editor host open mismatch: {result}")
    else:
        if result.get("runtimeActive") is not False \
                or result.get("hostActive") is not False \
                or active.get("index") != -1 \
                or active.get("id") != "" \
                or active.get("name") != "" \
                or any(flags[key] for key in expected_flags) \
                or result.get("hostOpen") is not False \
                or result.get("sessionValid") is not False \
                or modal.get("active") is not False \
                or modal.get("count") != 0 or modal.get("top") != "":
            raise RuntimeError(
                f"{label} inactive editor state wrong: {result}")
    return True


#[ai: idea=GX-I341] validates exact module snapshot names, ordinals and flags.
def _agent_check_module_snapshot(result, label, expected,
                                tools_available=False,
                                provider_available=False):
    top_keys = {"loaded", "max", "toolsAvailable", "providerAvailable",
                "modules"}
    if not isinstance(result, dict) or set(result) != top_keys \
            or result.get("max") != 8:
        raise RuntimeError(f"{label} modules metadata wrong: {result}")
    entries = result.get("modules")
    expected_keys = {"index", "name"} | set(GX341_MODULE_FLAGS)
    if not isinstance(entries, list) \
            or result.get("loaded") != len(entries) \
            or result.get("toolsAvailable") is not tools_available \
            or result.get("providerAvailable") is not provider_available \
            or len(entries) != len(expected):
        raise RuntimeError(f"{label} modules snapshot wrong: {result}")
    for index, (name, true_flags) in enumerate(expected):
        entry = entries[index]
        if not isinstance(entry, dict) or set(entry) != expected_keys \
                or entry.get("index") != index or entry.get("name") != name:
            raise RuntimeError(f"{label} module entry malformed: {entry}")
        for flag in GX341_MODULE_FLAGS:
            want = flag in true_flags
            if entry.get(flag) is not want:
                raise RuntimeError(
                    f"{label} module flag {flag} wrong: {entry}")


#[ai: idea=GX-I339] extends runtime response leg with resources/editor state.
#[ai: idea=GX-I340] adds file-batch command audit and hidden-args coverage.
#[ai: idea=GX-I341] adds runtime modules snapshot coverage.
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
                {"id": "hello", "command": "hello",
                 "args": {"token": "AUDIT_ARGS_SECRET_MUST_NOT_APPEAR"}},
                {"id": "state", "command": "state"},
                {"id": "settings", "command": "settings.values"},
                {"id": "logs", "command": "logs.recent"},
                {"id": "error", "command": "error.last"},
                {"id": "resources", "command": "resources"},
                {"id": "editor", "command": "editor.state"},
                {"id": "modules", "command": "modules"},
                {"id": "audit", "command": "audit.recent"},
            ],
        }), encoding="utf-8")
        environment = audit.scene_env({
            "GX_FIXED_DT": "0.0166666667",
            "GX_LOG_CONSOLE": "0",
            "GX_EDITOR_HOST": "0",
            "GX_EDITOR_WORKSPACE": "",
            "GX_TOOLS_OPEN": "",
            "GX_MODULE": "",
        }, clean=True)
        audit.run_scene("--gfx", environment, width=None, height=None,
            fps=None, frames=5, timeout=120, check=True,
            extra_args=("--agent-file", str(commands), "--agent-out",
                        str(output), "--logLevel", "none"))
        docs = [json.loads(line) for line in
                output.read_text(encoding="utf-8").splitlines()]
        ids = [doc.get("id") for doc in docs]
        if ids != ["hello", "state", "settings", "logs", "error",
                   "resources", "editor", "modules", "audit"]:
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
        _agent_check_resource_snapshot(
            docs[5].get("result", {}), "agent protocol",
            require_pending=True, require_model=False)
        _agent_check_editor_state(
            docs[6].get("result", {}), "agent protocol")
        _agent_check_module_snapshot(
            docs[7].get("result", {}), "agent protocol", [])
        audit_result = docs[8].get("result", {})
        audit_entries = audit_result.get("entries", [])
        expected_commands = ["hello", "state", "settings.values",
                             "logs.recent", "error.last", "resources",
                             "editor.state", "modules"]
        if audit_result.get("capacity") != 32 \
                or audit_result.get("count") != 8 \
                or len(audit_entries) != 8 \
                or [entry.get("command") for entry in audit_entries] \
                    != expected_commands \
                or [entry.get("id") for entry in audit_entries] \
                    != ["hello", "state", "settings", "logs", "error",
                        "resources", "editor", "modules"] \
                or any(entry.get("transport") != "cli-command-file"
                       or entry.get("client") != 0
                       or entry.get("capability") != "observe"
                       or entry.get("provider") != "builtin"
                       or entry.get("readOnly") is not True
                       or entry.get("ok") is not True
                       or entry.get("error") != ""
                       or not isinstance(entry.get("seq"), int)
                       or not isinstance(entry.get("frame"), int)
                       for entry in audit_entries) \
                or "AUDIT_ARGS_SECRET_MUST_NOT_APPEAR" in output.read_text(
                    encoding="utf-8"):
            raise RuntimeError(
                f"agent protocol audit response wrong: {audit_result}")

        active_output = work / "editor_active.jsonl"
        active_environment = audit.scene_env({
            "GX_FIXED_DT": "0.0166666667",
            "GX_LOG_CONSOLE": "0",
            "GX_EDITOR_HOST": "1",
            "GX_EDITOR_WORKSPACE": "",
            "GX_TOOLS_OPEN": "",
        }, clean=True)
        audit.run_scene("--gfx", active_environment, width=None,
            height=None, fps=None, frames=5, timeout=120, check=True,
            extra_args=("--gfx-editor", "--agent-query", "editor.state",
                        "--agent-out", str(active_output),
                        "--logLevel", "none"))
        active_docs = [json.loads(line) for line in
                       active_output.read_text(
                           encoding="utf-8").splitlines()]
        if len(active_docs) != 1 \
                or active_docs[0].get("id") != "query" \
                or active_docs[0].get("command") != "editor.state" \
                or active_docs[0].get("schema") != 1 \
                or active_docs[0].get("ok") is not True:
            raise RuntimeError(
                f"agent active editor response wrong: {active_docs}")
        _agent_check_editor_state(active_docs[0].get("result", {}),
            "agent active editor", active_id="gfx", active_index=2,
            active_name="GFX Editor", expect_host_open=True)

        wavetable_output = work / "editor_wavetable.jsonl"
        wavetable_environment = audit.scene_env({
            "GX_FIXED_DT": "0.0166666667",
            "GX_LOG_CONSOLE": "0",
            "GX_EDITOR_HOST": "0",
            "GX_EDITOR_WORKSPACE": "",
            "GX_TOOLS_OPEN": "",
        }, clean=True)
        audit.run_scene("--gfx", wavetable_environment, width=None,
            height=None, fps=None, frames=5, timeout=120, check=True,
            extra_args=("--wavetable-editor", "--agent-query",
                        "editor.state", "--agent-out",
                        str(wavetable_output), "--logLevel", "none"))
        wavetable_docs = [json.loads(line) for line in
                          wavetable_output.read_text(
                              encoding="utf-8").splitlines()]
        if len(wavetable_docs) != 1 \
                or wavetable_docs[0].get("id") != "query" \
                or wavetable_docs[0].get("command") != "editor.state" \
                or wavetable_docs[0].get("schema") != 1 \
                or wavetable_docs[0].get("ok") is not True:
            raise RuntimeError(
                f"agent wavetable editor response wrong: {wavetable_docs}")
        _agent_check_editor_state(wavetable_docs[0].get("result", {}),
            "agent wavetable editor", active_id="wavetable",
            active_index=4, active_name="Wavetable Editor",
            expect_host_open=False)

        module_output = work / "modules_devcube.jsonl"
        module_environment = audit.scene_env({
            "GX_FIXED_DT": "0.0166666667",
            "GX_LOG_CONSOLE": "0",
            "GX_EDITOR_HOST": "0",
            "GX_EDITOR_WORKSPACE": "",
            "GX_TOOLS_OPEN": "",
            "GX_MODULE": "",
        }, clean=True)
        devcube_path = ROOT / "build" / "labs" / "gx_devcube.so"
        audit.run_scene("--gfx", module_environment, width=None,
            height=None, fps=None, frames=5, timeout=120, check=True,
            extra_args=("--module", str(devcube_path),
                        "--agent-query", "modules", "--agent-out",
                        str(module_output), "--logLevel", "none"))
        module_docs = [json.loads(line) for line in
                       module_output.read_text(
                           encoding="utf-8").splitlines()]
        if len(module_docs) != 1 \
                or module_docs[0].get("id") != "query" \
                or module_docs[0].get("command") != "modules" \
                or module_docs[0].get("schema") != 1 \
                or module_docs[0].get("ok") is not True:
            raise RuntimeError(
                f"agent devcube module response wrong: {module_docs}")
        devcube_true = {"update", "draw", "sceneEnter", "sceneExit",
                        "shutdown"}
        _agent_check_module_snapshot(
            module_docs[0].get("result", {}), "agent devcube",
            [("gx_devcube.so", devcube_true)])

        if os.name == "posix":
            fixture_source = work / "module_flag_fixture.c"
            fixture_dir = work / ("d" * 110) / ("e" * 110)
            fixture_dir.mkdir(parents=True)
            fixture_path = fixture_dir / "module_flag_fixture.so"
            fixture_source.write_text(GX341_FIXTURE_SOURCE, encoding="utf-8")
            compiler = shutil.which("cc") or shutil.which("gcc")
            if not compiler:
                raise RuntimeError("GX-I341 fixture compile needs cc/gcc")
            compile_result = subprocess.run(
                [compiler, "-shared", "-fPIC", "-I", str(ROOT / "src"),
                 str(fixture_source), "-o", str(fixture_path)],
                cwd=str(ROOT), text=True, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, timeout=60, check=False)
            if compile_result.returncode != 0 \
                    or not fixture_path.is_file():
                raise RuntimeError(
                    "GX-I341 fixture module compile failed: "
                    f"{compile_result.stdout.strip()}")
            fixture_true = {"exitCode", "markupClick", "markupEnsure",
                            "toolsDraw", "overlayOpen", "overlayDraw"}
            fixture_output = work / "modules_fixture.jsonl"
            fixture_environment = audit.scene_env({
                "GX_FIXED_DT": "0.0166666667",
                "GX_LOG_CONSOLE": "0",
                "GX_EDITOR_HOST": "0",
                "GX_EDITOR_WORKSPACE": "",
                "GX_TOOLS_OPEN": "",
                "GX_MODULE": str(fixture_path),
            }, clean=True)
            audit.run_scene("--gfx", fixture_environment, width=None,
                height=None, fps=None, frames=5, timeout=120, check=True,
                extra_args=("--agent-query", "modules", "--agent-out",
                            str(fixture_output), "--logLevel", "none"))
            fixture_docs = [json.loads(line) for line in
                            fixture_output.read_text(
                                encoding="utf-8").splitlines()]
            if len(fixture_docs) != 1 \
                    or fixture_docs[0].get("command") != "modules" \
                    or fixture_docs[0].get("ok") is not True:
                raise RuntimeError(
                    f"agent fixture module response wrong: {fixture_docs}")
            _agent_check_module_snapshot(
                fixture_docs[0].get("result", {}), "agent fixture",
                [("module_flag_fixture.so", fixture_true)],
                tools_available=True)

            combined_environment = audit.scene_env({
                "GX_FIXED_DT": "0.0166666667",
                "GX_LOG_CONSOLE": "0",
                "GX_EDITOR_HOST": "0",
                "GX_EDITOR_WORKSPACE": "",
                "GX_TOOLS_OPEN": "",
                "GX_MODULE": f"{devcube_path}:{fixture_path}",
            }, clean=True)
            combined_output = work / "modules_combined.jsonl"
            audit.run_scene("--gfx", combined_environment, width=None,
                height=None, fps=None, frames=5, timeout=120, check=True,
                extra_args=("--agent-query", "modules", "--agent-out",
                            str(combined_output), "--logLevel", "none"))
            combined_docs = [json.loads(line) for line in
                             combined_output.read_text(
                                 encoding="utf-8").splitlines()]
            if len(combined_docs) != 1 \
                    or combined_docs[0].get("command") != "modules" \
                    or combined_docs[0].get("ok") is not True:
                raise RuntimeError(
                    f"agent combined modules response wrong: {combined_docs}")
            _agent_check_module_snapshot(
                combined_docs[0].get("result", {}), "agent combined",
                [("gx_devcube.so", devcube_true),
                 ("module_flag_fixture.so", fixture_true)],
                tools_available=True)
    return True


#[ai: idea=GX-I339] adds live resource/editor state checks to stdio leg.
#[ai: idea=GX-I340] adds stdio channel control/error audit assertions.
def agent_channel_leg():
    #ai: GX-I338 slice 2 — live stdio channel: ready line, JSONL requests,
    #   subscribe event stream from the log tap, unsubscribe and shutdown.
    environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_LOG_CONSOLE": "0",
        "GX_LOG_TEST_EVENT": "1",
        "GX_EDITOR_HOST": "0",
        "GX_EDITOR_WORKSPACE": "",
        "GX_TOOLS_OPEN": "",
        "GX_MODULE": "",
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
        send({"schema": 1, "id": "badsubtype", "command": "subscribe",
              "args": {"level": True}})
        send({"schema": 1, "id": "badsubrange", "command": "subscribe",
              "args": {"level": 999}})
        send({"schema": 1, "id": "state", "command": "state"})
        send({"schema": 1, "id": "resources", "command": "resources"})
        send({"schema": 1, "id": "editor", "command": "editor.state"})
        send({"schema": 1, "id": "modules", "command": "modules"})
        send({"schema": 1, "id": "bad", "command": "missing"})
        send({"schema": 1, "id": "deny", "command": "settings.set",
              "args": {"key": "uiLevel", "value": 1}})
        send({"schema": 1, "id": "audit", "command": "audit.recent"})
        responses = {}
        event = None
        initial_ids = {"sub", "badsubtype", "badsubrange", "state",
                       "resources", "editor", "modules", "bad", "deny",
                       "audit"}
        deadline = time.monotonic() + 20
        while (not initial_ids.issubset(responses)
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
        for bad_id in ("badsubtype", "badsubrange"):
            if responses.get(bad_id, {}).get("ok") is not False \
                    or responses[bad_id].get("error", {}).get("code") \
                        != "invalid_argument":
                raise RuntimeError(
                    f"agent channel invalid subscribe response wrong: "
                    f"{responses.get(bad_id)}")
        if not responses.get("state", {}).get("ok") \
                or responses["state"].get("result", {}).get("scene", {}).get(
                    "index") != 13:
            raise RuntimeError("agent channel state response wrong")
        if not responses.get("resources", {}).get("ok"):
            raise RuntimeError("agent channel resources response wrong")
        _agent_check_resource_snapshot(
            responses["resources"].get("result", {}), "agent channel",
            require_defaults=True, require_model=True)
        if not responses.get("editor", {}).get("ok"):
            raise RuntimeError("agent channel editor response wrong")
        _agent_check_editor_state(
            responses["editor"].get("result", {}), "agent channel")
        if responses.get("modules", {}).get("ok") is not True:
            raise RuntimeError(
                f"agent channel modules response wrong: "
                f"{responses.get('modules')}")
        _agent_check_module_snapshot(
            responses["modules"].get("result", {}), "agent channel", [])
        if responses.get("bad", {}).get("ok") is not False \
                or responses["bad"].get("error", {}).get("code") \
                    != "unknown_command":
            raise RuntimeError("agent channel unknown command response wrong")
        if responses.get("deny", {}).get("ok") is not False \
                or responses["deny"].get("error", {}).get("code") \
                    != "capability_denied":
            raise RuntimeError("agent channel observe capability gate wrong")
        if responses.get("audit", {}).get("ok") is not True:
            raise RuntimeError(
                f"agent channel audit response wrong: "
                f"{responses.get('audit')}")
        audit_entries = responses["audit"].get("result", {}).get("entries", [])
        if responses["audit"].get("result", {}).get("count") != 9 \
                or responses["audit"].get("result", {}).get("capacity") != 32 \
                or [entry.get("id") for entry in audit_entries] \
                    != ["sub", "badsubtype", "badsubrange", "state",
                        "resources", "editor", "modules", "bad", "deny"] \
                or [entry.get("command") for entry in audit_entries] \
                    != ["subscribe", "subscribe", "subscribe", "state",
                        "resources", "editor.state", "modules", "missing",
                        "settings.set"] \
                or [entry.get("ok") for entry in audit_entries] \
                    != [True, False, False, True, True, True, True, False,
                        False] \
                or [entry.get("error") for entry in audit_entries] \
                    != ["", "invalid_argument", "invalid_argument", "",
                        "", "", "", "unknown_command", "capability_denied"] \
                or [entry.get("readOnly") for entry in audit_entries] \
                    != [True, True, True, True, True, True, True, False,
                        False] \
                or any(entry.get("transport") != "stdio-jsonl"
                       or entry.get("client") != 0
                       or entry.get("capability") != "observe"
                       or entry.get("provider") != "builtin"
                       or not isinstance(entry.get("frame"), int)
                       or entry.get("frame") < 1
                       for entry in audit_entries):
            raise RuntimeError(
                f"agent channel audit entries wrong: "
                f"{responses.get('audit')}")
        if not event or event.get("level") != "ERROR" \
                or event.get("fields") != "kind=failure" \
                or "GX_LOG_TEST_ERROR" not in event.get("msg", ""):
            raise RuntimeError(f"agent channel log event wrong: {event}")
        send({"schema": 1, "id": "unsub", "command": "unsubscribe"})
        send({"schema": 1, "id": "audit_after", "command": "audit.recent"})
        post = {}
        deadline = time.monotonic() + 10
        while (not {"unsub", "audit_after"}.issubset(post)
               and time.monotonic() < deadline):
            doc = read_line(max(0.1, deadline - time.monotonic()))
            if doc.get("type") == "response":
                post[doc.get("id")] = doc
        if not post.get("unsub", {}).get("ok") \
                or not post.get("audit_after", {}).get("ok"):
            raise RuntimeError(
                f"agent channel unsubscribe/audit missing: {post}")
        post_result = post["audit_after"].get("result", {})
        post_entries = post_result.get("entries", [])
        last_entry = post_entries[-1] if post_entries else {}
        if post_result.get("count") != 11 \
                or post_result.get("capacity") != 32 \
                or last_entry.get("id") != "unsub" \
                or last_entry.get("command") != "unsubscribe" \
                or last_entry.get("ok") is not True \
                or last_entry.get("error") != "" \
                or last_entry.get("readOnly") is not True \
                or last_entry.get("transport") != "stdio-jsonl" \
                or last_entry.get("client") != 0:
            raise RuntimeError(
                f"agent channel unsubscribe audit wrong: "
                f"{post.get('audit_after')}")
        send({"schema": 1, "id": "bye", "command": "shutdown"})
        bye = None
        deadline = time.monotonic() + 10
        while bye is None and time.monotonic() < deadline:
            doc = read_line(max(0.1, deadline - time.monotonic()))
            if doc.get("type") == "response" and doc.get("id") == "bye":
                bye = doc
        if bye is None or bye.get("ok") is not True:
            raise RuntimeError(
                f"agent channel shutdown response missing: {bye}")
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
                        and "to=1" in _agent_fields_tokens(
                            inner.get("fields")):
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
    #ai: GX-I338 — malformed/null/NUL request rejection, strict JSON surrogate/
    #   key checks, numeric subscribe levels, fragmented input, exact 8192-byte
    #   line boundary, oversize recovery, EOF final line, broken stdout exit and
    #   stderr log routing.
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
            (b'{"schema":1,"id":"esc_nul_arg","command":"hello",'
             b'"args":{"x":"a\\u0000b"}}\n', "invalid_json"),
            (b'{"schema":1,"id":"bad_high_surrogate","command":"hello",'
             b'"args":{"x":"\\ud800"}}\n', "invalid_json"),
            (b'{"schema":1,"id":"bad_low_surrogate","command":"hello",'
             b'"args":{"x":"\\udc00"}}\n', "invalid_json"),
            (b'{"schema":1,"id":"nul_key","command":"hello",'
             b'"args":{"bad\\u0000key":1}}\n', "invalid_json"),
            (b'{"schema":1,"id":"raw_nul_key","command":"hello",'
             b'"args":{"bad\x00key":1}}\n', "invalid_json"),
            (b"{bad\n", "invalid_json"),
            (b'{"schema":null,"id":"ns","command":"hello"}\n',
             "invalid_schema"),
            (b'{"schema":1,"id":"nc","command":null}\n', "invalid_schema"),
            (b'{"schema":1,"id":"na","command":"hello","args":[]}\n',
             "invalid_argument"),
        ]
        for payload, code in checks:
            _agent_expect_error(session, payload, code)
        session.send_bytes(
            b'{"schema":1,"id":"surrogate_\\ud83d\\ude00",'
            b'"command":"hello","args":{"emoji":"\\ud83d\\ude00"}}\n')
        surrogate_doc = session.read_line(20)
        if surrogate_doc.get("id") != "surrogate_\U0001F600" \
                or surrogate_doc.get("ok") is not True:
            raise RuntimeError(
                f"valid surrogate pair request failed: {surrogate_doc}")
        session.send_bytes(
            b'{"schema":1,"id":"literal_\\\\ud800",'
            b'"command":"hello","args":{"path":"a\\\\b"}}\n')
        backslash_doc = session.read_line(20)
        if backslash_doc.get("id") != "literal_\\ud800" \
                or backslash_doc.get("ok") is not True:
            raise RuntimeError(
                f"literal escaped backslash request failed: {backslash_doc}")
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
        max_crlf = json.dumps({"schema": 1, "id": "max8192crlf",
                               "command": "hello"},
                              separators=(",", ":")).encode("utf-8")
        max_crlf += b" " * (8192 - len(max_crlf))
        if len(max_crlf) != 8192:
            raise RuntimeError("test fixture wrong 8192-byte CRLF line")
        session.send_bytes(max_crlf + b"\r")
        time.sleep(0.1)
        session.send_bytes(b"\n")
        crlf_response = session.read_line(20)
        if crlf_response.get("id") != "max8192crlf" \
                or crlf_response.get("ok") is not True:
            raise RuntimeError(
                f"exact 8192-byte CRLF request rejected: {crlf_response}")
        too_long_crlf = json.dumps({"schema": 1, "id": "too_long_crlf",
                                    "command": "hello"},
                                   separators=(",", ":")).encode("utf-8")
        too_long_crlf += b" " * (8193 - len(too_long_crlf))
        session.send_bytes(too_long_crlf + b"\r")
        time.sleep(0.1)
        session.send_bytes(b"\n")
        crlf_error = session.read_line(20)
        if crlf_error.get("type") != "response" \
                or crlf_error.get("ok") is not False \
                or crlf_error.get("error", {}).get("code") \
                    != "line_too_long":
            raise RuntimeError(
                f"8193-byte CRLF request not rejected: {crlf_error}")
        session.send({"schema": 1, "id": "recover_crlf",
                      "command": "state"})
        crlf_recover = session.read_line(20)
        if crlf_recover.get("id") != "recover_crlf" \
                or crlf_recover.get("ok") is not True:
            raise RuntimeError(
                f"agent channel did not recover after CRLF oversize: "
                f"{crlf_recover}")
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


def agent_script_provider_absent_leg():
    #ai: GX-I338 slice 5 — default build without the optional gx_shell script
    #   provider: script commands fail closed with stable codes, metadata
    #   reports an unavailable provider/limits, query/file stays read-only
    #   and live sessions survive.
    environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_LOG_CONSOLE": "0",
        "GX_MODULE": "",
        "GX_SCRIPT_SCAN": "0",
    }, clean=True)
    session = _AgentChannel(extra_args=("--agent-capability", "author"),
                            env=environment)
    try:
        ready = session.read_line(20)
        if ready.get("type") != "ready" \
                or ready.get("capability") != "author" \
                or ready.get("writable") is not True \
                or ready.get("transport") != "stdio-jsonl" \
                or ready.get("providerAvailable") is not False:
            raise RuntimeError(
                f"agent provider absent ready line wrong: {ready}")
        session.send({"schema": 1, "id": "caps", "command": "capabilities"})
        caps = session.read_line(20)
        caps_result = caps.get("result", {})
        caps_provider = caps_result.get("provider", {})
        caps_limits = caps_result.get("limits", {})
        if caps.get("ok") is not True \
                or caps_provider.get("name") != "script" \
                or caps_provider.get("available") is not False \
                or caps_provider.get("commands") != [] \
                or caps_provider.get("maxCommands") != 16 \
                or caps_provider.get("maxScripts") != 8 \
                or caps_provider.get("maxResultBytes") != 32768:
            raise RuntimeError(
                f"agent absent provider metadata wrong: {caps}")
        if caps_limits.get("max_provider_commands") != 16 \
                or caps_limits.get("max_provider_scripts") != 8 \
                or caps_limits.get("max_provider_result_bytes") != 32768:
            raise RuntimeError(
                f"agent absent provider limits wrong: {caps_limits}")
        caps_commands = caps_result.get("commands", [])
        if "script.load" in caps_commands \
                or any(str(name).startswith("script.")
                       for name in caps_commands):
            raise RuntimeError(
                "agent absent provider leaked unavailable script commands: "
                f"{caps_commands}")
        session.send({"schema": 1, "id": "commands", "command": "commands"})
        commands_doc = session.read_line(20)
        commands = commands_doc.get("result", []) \
            if commands_doc.get("ok") is True else []
        by_name = {entry.get("name"): entry for entry in commands}
        load_desc = by_name.get("script.load", {})
        if load_desc.get("requiresRuntime") is not True \
                or load_desc.get("channelOnly") is not True \
                or load_desc.get("readOnly") is not False \
                or load_desc.get("requiredCapability") != "author" \
                or load_desc.get("provider") != "script" \
                or load_desc.get("available") is not False:
            raise RuntimeError(
                f"agent absent script.load descriptor wrong: {load_desc}")
        hello_desc = by_name.get("hello", {})
        if hello_desc.get("provider") != "builtin" \
                or hello_desc.get("available") is not True:
            raise RuntimeError(
                f"agent builtin provider metadata wrong: {hello_desc}")
        if any(str(entry.get("name") or "").startswith("script.")
               and entry.get("name") != "script.load"
               for entry in commands):
            raise RuntimeError(
                f"agent absent provider exposed dynamic commands: {commands}")
        _agent_expect_error(session, {
            "schema": 1, "id": "load", "command": "script.load",
            "args": {"path": "provider.as"},
        }, "provider_unavailable")
        _agent_expect_error(session, {
            "schema": 1, "id": "dynamic", "command": "script.echo",
            "args": {},
        }, "unknown_command")
        session.send({"schema": 1, "id": "state", "command": "state"})
        state_doc = session.read_line(20)
        scene = (state_doc.get("result") or {}).get("scene", {})
        if state_doc.get("ok") is not True \
                or not isinstance(scene, dict) \
                or not isinstance(scene.get("index"), int):
            raise RuntimeError(
                f"agent absent provider session state wrong: {state_doc}")
        session.send({"schema": 1, "id": "bye", "command": "shutdown"})
        bye = session.read_line(20)
        if bye.get("id") != "bye" or bye.get("ok") is not True:
            raise RuntimeError(
                f"agent absent provider shutdown response wrong: {bye}")
        returncode = session.proc.wait(timeout=10)
        if returncode != 0:
            raise RuntimeError(
                f"agent absent provider author exited {returncode}")
    finally:
        session.finish()

    observe = _AgentChannel(env=environment)
    try:
        ready = observe.read_line(20)
        if ready.get("type") != "ready" \
                or ready.get("capability") != "observe" \
                or ready.get("writable") is not False \
                or ready.get("providerAvailable") is not False:
            raise RuntimeError(
                f"agent absent provider observe ready wrong: {ready}")
        _agent_expect_error(observe, {
            "schema": 1, "id": "observe_load", "command": "script.load",
            "args": {"path": "provider.as"},
        }, "capability_denied")
        observe.send({"schema": 1, "id": "hello", "command": "hello"})
        hello = observe.read_line(20)
        if hello.get("ok") is not True \
                or hello.get("result", {}).get("protocol") != "gX-agent":
            raise RuntimeError(
                f"agent absent provider observe session wrong: {hello}")
        observe.send({"schema": 1, "id": "bye", "command": "shutdown"})
        bye = observe.read_line(20)
        if bye.get("id") != "bye" or bye.get("ok") is not True:
            raise RuntimeError(
                f"agent absent provider observe shutdown wrong: {bye}")
        if observe.proc.wait(timeout=10) != 0:
            raise RuntimeError(
                "agent absent provider observe exited nonzero")
    finally:
        observe.finish()

    with tempfile.TemporaryDirectory(prefix="agent_provider_absent_",
                                     dir="/tmp/opencode") as temporary:
        work = Path(temporary)
        query_out = work / "query.jsonl"
        query_run = subprocess.run([
            str(BIN), "--gfx", "--agent-query", "script.load",
            "--agent-capability", "author", "--agent-out", str(query_out),
            "--logLevel", "none",
        ], cwd=ROOT, env=environment, text=True, capture_output=True,
            timeout=120)
        if query_run.returncode == 0:
            raise RuntimeError(
                "agent runtime query script.load succeeded without provider")
        query_docs = [json.loads(line) for line in
                      query_out.read_text(encoding="utf-8").splitlines()
                      if line.strip()]
        if len(query_docs) != 1 \
                or query_docs[0].get("id") != "query" \
                or query_docs[0].get("command") != "script.load" \
                or query_docs[0].get("ok") is not False \
                or query_docs[0].get("error", {}).get("code") \
                    != "channel_required":
            raise RuntimeError(
                f"agent runtime query script.load wrong: {query_docs}")

        batch = work / "batch.json"
        batch.write_text(json.dumps({
            "schema": 1,
            "commands": [
                {"id": "load", "command": "script.load",
                 "args": {"path": "provider.as"}},
            ],
        }), encoding="utf-8")
        file_out = work / "file.jsonl"
        file_run = subprocess.run([
            str(BIN), "--gfx", "--agent-file", str(batch),
            "--agent-capability", "author", "--agent-out", str(file_out),
            "--logLevel", "none",
        ], cwd=ROOT, env=environment, text=True, capture_output=True,
            timeout=120)
        if file_run.returncode == 0:
            raise RuntimeError(
                "agent runtime file script.load succeeded without provider")
        file_docs = [json.loads(line) for line in
                     file_out.read_text(encoding="utf-8").splitlines()
                     if line.strip()]
        if len(file_docs) != 1 \
                or file_docs[0].get("id") != "load" \
                or file_docs[0].get("command") != "script.load" \
                or file_docs[0].get("ok") is not False \
                or file_docs[0].get("error", {}).get("code") \
                    != "channel_required":
            raise RuntimeError(
                f"agent runtime file script.load wrong: {file_docs}")
    return True


#[ai: idea=GX-I340] adds multi-client command audit assertion to socket leg.
def agent_socket_leg():
    #ai: GX-I338 slice 4 — POSIX Unix-socket channel: stale/live endpoint
    #   lifecycle, strict JSONL correlation, per-client framing/subscriptions,
    #   CRLF/discard-tail bounds, fair shared budget, slot reset, security,
    #   observe denials/replacement preservation, EOF/reconnect and shutdown.
    if os.name != "posix":
        return "skip"
    with tempfile.TemporaryDirectory(prefix="agent_socket_",
                                     dir="/tmp/opencode") as temporary:
        work = Path(temporary)
        os.chmod(temporary, 0o700)
        endpoint = work / "agent.sock"
        original_settings = (ROOT / "resources" / "settings.json").read_bytes()
        settings_file = work / "settings.json"
        settings_file.write_bytes(original_settings)
        environment = audit.scene_env({
            "GX_FIXED_DT": "0.0166666667",
            "GX_LOG_CONSOLE": "0",
            "GX_LOG_TEST_EVENT": "1",
        }, clean=True)
        environment.pop("GX_NO_SETTINGS_SAVE", None)
        environment["GX_SETTINGS_PATH"] = str(settings_file)
        failure_environment = dict(environment)
        failure_environment["GX_NO_SETTINGS_SAVE"] = "1"
        stale = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            stale.bind(str(endpoint))
            stale.close()
            os.chmod(endpoint, 0o600)
        except OSError:
            stale.close()
            raise
        proc = _agent_socket_spawn(endpoint, "author", environment)
        clients = []
        try:
            client_a = _AgentSocketClient(endpoint, timeout=30, proc=proc)
            clients.append(client_a)
            client_b = _AgentSocketClient(endpoint, timeout=10, proc=proc)
            clients.append(client_b)
            _agent_socket_ready(client_a, 20)
            _agent_socket_ready(client_b, 20)
            endpoint_stat = endpoint.stat()
            if not endpoint.is_socket() \
                    or endpoint_stat.st_uid != os.geteuid() \
                    or stat.S_IMODE(endpoint_stat.st_mode) != 0o600:
                raise RuntimeError(
                    "agent socket endpoint ownership/mode wrong")

            client_a.send({"schema": 1, "id": "sub_a",
                           "command": "subscribe",
                           "args": {"level": "notice"}})
            client_b.send({"schema": 1, "id": "sub_b",
                           "command": "subscribe",
                           "args": {"level": "error"}})
            sub_a = client_a.wait_ids(["sub_a"], 20)["sub_a"]
            sub_b = client_b.wait_ids(["sub_b"], 20)["sub_b"]
            _agent_socket_require_ok(sub_a, "sub_a", "subscribe")
            _agent_socket_require_ok(sub_b, "sub_b", "subscribe")
            if sub_a.get("result", {}).get("subscribed") is not True \
                    or sub_a.get("result", {}).get("level") != "NOTICE" \
                    or sub_a.get("result", {}).get("levelNumber") != 8:
                raise RuntimeError(
                    f"agent socket notice subscribe wrong: {sub_a}")
            if sub_b.get("result", {}).get("subscribed") is not True \
                    or sub_b.get("result", {}).get("level") != "ERROR" \
                    or sub_b.get("result", {}).get("levelNumber") != 10:
                raise RuntimeError(
                    f"agent socket error subscribe wrong: {sub_b}")
            error_predicate = lambda event: (
                event.get("section") == "test"
                and event.get("event") == "error")
            event_a = client_a.wait_event(error_predicate, 20)
            event_b = client_b.wait_event(error_predicate, 20)
            for label, event in (("A", event_a), ("B", event_b)):
                if event.get("level") != "ERROR" \
                        or event.get("fields") != "kind=failure" \
                        or "GX_LOG_TEST_ERROR" not in event.get("msg", ""):
                    raise RuntimeError(
                        f"agent socket {label} log event wrong: {event}")

            client_a.send({"schema": 1, "id": "caps",
                           "command": "capabilities"})
            caps = client_a.wait_ids(["caps"], 20)["caps"]
            _agent_socket_require_ok(caps, "caps", "capabilities")
            caps_result = caps.get("result", {})
            caps_limits = caps_result.get("limits", {})
            if caps_result.get("transport") != "unix-socket" \
                    or caps_result.get("writable") is not True \
                    or caps_result.get("read_only") is not False \
                    or "unix-socket" not in caps_result.get(
                        "transports", []) \
                    or caps_limits.get("max_clients") != 4 \
                    or caps_limits.get("max_line_bytes") != 8192 \
                    or caps_limits.get("max_requests_per_frame") != 8:
                raise RuntimeError(
                    f"agent socket capability metadata wrong: {caps}")

            fragment = json.dumps({"schema": 1, "id": "frag_a",
                                   "command": "hello"}).encode("utf-8")
            client_a.expect_response(ids=("frag_a",))
            client_a.send_bytes(fragment[:11])
            time.sleep(0.3)
            client_b.send({"schema": 1, "id": "b_state",
                           "command": "state"})
            b_state = client_b.wait_ids(["b_state"], 20)["b_state"]
            _agent_socket_require_ok(b_state, "b_state", "state")
            if b_state.get("result", {}).get(
                    "scene", {}).get("index") != 13:
                raise RuntimeError(
                    f"agent socket B state during A fragment wrong: "
                    f"{b_state}")
            client_a.send_bytes(fragment[11:] + b"\n")
            frag_response = client_a.wait_ids(
                ["frag_a"], 20)["frag_a"]
            _agent_socket_require_ok(frag_response, "frag_a", "hello")

            max_line = json.dumps({"schema": 1, "id": "max8192",
                                   "command": "hello"},
                                  separators=(",", ":")).encode("utf-8")
            max_line += b" " * (8192 - len(max_line))
            if len(max_line) != 8192:
                raise RuntimeError("test fixture wrong 8192-byte line")
            client_a.expect_response(ids=("max8192",))
            client_a.send_bytes(max_line + b"\n")
            max_response = client_a.wait_ids(
                ["max8192"], 20)["max8192"]
            _agent_socket_require_ok(max_response, "max8192", "hello")

            max_crlf = json.dumps({"schema": 1, "id": "max8192crlf",
                                   "command": "hello"},
                                  separators=(",", ":")).encode("utf-8")
            max_crlf += b" " * (8192 - len(max_crlf))
            if len(max_crlf) != 8192:
                raise RuntimeError("test fixture wrong 8192-byte CRLF line")
            client_a.expect_response(ids=("max8192crlf",))
            client_a.send_bytes(max_crlf + b"\r")
            time.sleep(0.3)
            client_a.send_bytes(b"\n")
            crlf_response = client_a.wait_ids(
                ["max8192crlf"], 20)["max8192crlf"]
            _agent_socket_require_ok(
                crlf_response, "max8192crlf", "hello")

            client_a.send({"schema": 1, "id": "bounds_vals_before",
                           "command": "settings.values"})
            before_tail = client_a.wait_ids(
                ["bounds_vals_before"], 20)["bounds_vals_before"]
            _agent_socket_require_ok(
                before_tail, "bounds_vals_before", "settings.values")
            tail_values = before_tail.get("result", {})
            if not isinstance(tail_values, dict):
                raise RuntimeError(
                    f"agent socket values before oversize wrong: "
                    f"{before_tail}")
            tail_value = 0 if tail_values.get("uiLevel") != 0 else 1
            tail_document = {
                "schema": 1, "id": "discard_tail", "command": "settings.set",
                "args": {"key": "uiLevel", "value": tail_value},
            }
            tail_bytes = json.dumps(
                tail_document, separators=(",", ":")).encode("utf-8")
            too_long = json.dumps({"schema": 1, "id": "too_long",
                                   "command": "hello"},
                                  separators=(",", ":")).encode("utf-8")
            too_long += b" " * (8193 - len(too_long))
            if len(too_long) != 8193:
                raise RuntimeError("test fixture wrong 8193-byte line")
            _agent_socket_expect_error(
                client_a, too_long, "line_too_long",
                ids=("input",), prefixes=("req-",),
                command="agent.channel")
            client_a.send_bytes(tail_bytes)
            client_a.send_bytes(b"\n")
            client_a.send({"schema": 1, "id": "bounds_vals_after",
                           "command": "settings.values"})
            after_tail = client_a.wait_ids(
                ["bounds_vals_after"], 20)["bounds_vals_after"]
            _agent_socket_require_ok(
                after_tail, "bounds_vals_after", "settings.values")
            if after_tail.get("result", {}) != tail_values:
                raise RuntimeError(
                    "agent socket oversize discard tail changed settings: "
                    f"{after_tail}")

            too_long_crlf = json.dumps({"schema": 1, "id": "too_long_crlf",
                                        "command": "hello"},
                                       separators=(",", ":")).encode("utf-8")
            too_long_crlf += b" " * (8193 - len(too_long_crlf))
            if len(too_long_crlf) != 8193:
                raise RuntimeError("test fixture wrong 8193-byte CRLF line")
            client_a.expect_response(ids=("input",), prefixes=("req-",))
            client_a.send_bytes(too_long_crlf + b"\r")
            time.sleep(0.3)
            client_a.send_bytes(b"\n")
            _agent_socket_check_error(
                client_a, "line_too_long", ids=("input",),
                prefixes=("req-",), command="agent.channel")
            client_a.send({"schema": 1, "id": "recover_crlf",
                           "command": "state"})
            recover_crlf = client_a.wait_ids(
                ["recover_crlf"], 20)["recover_crlf"]
            _agent_socket_require_ok(
                recover_crlf, "recover_crlf", "state")
            if recover_crlf.get("result", {}).get(
                    "scene", {}).get("index") != 13:
                raise RuntimeError(
                    f"agent socket did not recover after CRLF oversize: "
                    f"{recover_crlf}")
            client_b.send({"schema": 1, "id": "b_after_oversize",
                           "command": "hello"})
            b_after = client_b.wait_ids(
                ["b_after_oversize"], 20)["b_after_oversize"]
            _agent_socket_require_ok(
                b_after, "b_after_oversize", "hello")

            boot_state = _agent_socket_wait_settled(client_a, 20)
            if boot_state.get("result", {}).get(
                    "scene", {}).get("index") != 13:
                raise RuntimeError(
                    f"agent socket initial scene wrong: {boot_state}")
            client_a.send_documents((
                {"schema": 1, "id": "set", "command": "settings.set",
                 "args": {"key": "uiLevel", "value": 1}},
                {"schema": 1, "id": "vals", "command": "settings.values"},
            ))
            action_responses = client_a.wait_ids(["set", "vals"], 20)
            set_doc = action_responses["set"]
            vals_doc = action_responses["vals"]
            _agent_socket_require_ok(set_doc, "set", "settings.set")
            _agent_socket_require_ok(vals_doc, "vals", "settings.values")
            if set_doc.get("result", {}).get("value") != 1 \
                    or set_doc.get("result", {}).get("dirty") is not True:
                raise RuntimeError(
                    f"agent socket settings.set response wrong: {set_doc}")
            if vals_doc.get("result", {}).get("uiLevel") != 1:
                raise RuntimeError(
                    f"agent socket settings.values wrong: {vals_doc}")

            client_a.send({"schema": 1, "id": "audit_mid",
                           "command": "audit.recent"})
            audit_mid = client_a.wait_ids(
                ["audit_mid"], 20)["audit_mid"]
            _agent_socket_require_ok(
                audit_mid, "audit_mid", "audit.recent")
            audit_result = audit_mid.get("result", {})
            audit_entries = audit_result.get("entries", [])
            audit_by_id = {}
            for entry in audit_entries:
                audit_by_id.setdefault(entry.get("id"), entry)
            if audit_result.get("capacity") != 32 \
                    or audit_result.get("count") != len(audit_entries) \
                    or not audit_entries \
                    or [entry.get("id") for entry in audit_entries[-2:]] \
                        != ["set", "vals"] \
                    or any(entry.get("transport") != "unix-socket"
                           for entry in audit_entries) \
                    or audit_by_id.get("sub_a", {}).get("client") != 1 \
                    or audit_by_id.get("sub_b", {}).get("client") != 2 \
                    or audit_by_id.get("set", {}).get("capability") \
                        != "author" \
                    or audit_by_id.get("set", {}).get("readOnly") is not False \
                    or audit_by_id.get("set", {}).get("ok") is not True \
                    or audit_by_id.get("vals", {}).get("readOnly") is not True:
                raise RuntimeError(
                    f"agent socket audit response wrong: {audit_mid}")

            mark_a = len(client_a.events)
            mark_b = len(client_b.events)
            client_a.send({"schema": 1, "id": "switch",
                           "command": "scene.switch",
                           "args": {"name": "TITLE"}})
            switch_doc = client_a.wait_ids(["switch"], 20)["switch"]
            _agent_socket_require_ok(switch_doc, "switch", "scene.switch")
            if switch_doc.get("result", {}).get("index") != 1 \
                    or switch_doc.get("result", {}).get(
                        "requested") is not True \
                    or switch_doc.get("result", {}).get(
                        "pending") is not True:
                raise RuntimeError(
                    f"agent socket scene.switch response wrong: "
                    f"{switch_doc}")
            switch_event_a = client_a.wait_event(
                lambda event: event.get("section") == "scene"
                and event.get("event") == "switch"
                and "to=1" in _agent_fields_tokens(
                    event.get("fields", "")), 20, mark_a)
            if switch_event_a.get("level") != "NOTICE":
                raise RuntimeError(
                    f"agent socket scene.switch event level wrong: "
                    f"{switch_event_a}")
            client_b.send({"schema": 1, "id": "barrier_b1",
                           "command": "hello"})
            barrier_b1 = client_b.wait_ids(
                ["barrier_b1"], 20)["barrier_b1"]
            _agent_socket_require_ok(barrier_b1, "barrier_b1", "hello")
            unexpected = [event for event in client_b.events[mark_b:]
                          if event.get("section") == "scene"
                          and event.get("event") == "switch"]
            if unexpected:
                raise RuntimeError(
                    f"agent socket B error subscription got notice: "
                    f"{unexpected}")
            settled_one = _agent_socket_wait_settled(client_a, 20)
            scene_one = settled_one.get("result", {}).get("scene", {})
            if scene_one.get("index") != 1 \
                    or scene_one.get("pending") is not False:
                raise RuntimeError(
                    f"agent socket scene.switch state wrong: "
                    f"{settled_one}")

            client_a.send_documents((
                {"schema": 1, "id": "neg_state_before", "command": "state"},
                {"schema": 1, "id": "neg_vals_before",
                 "command": "settings.values"},
            ))
            neg_before = client_a.wait_ids(
                ["neg_state_before", "neg_vals_before"], 20)
            _agent_socket_require_ok(
                neg_before["neg_state_before"], "neg_state_before", "state")
            _agent_socket_require_ok(
                neg_before["neg_vals_before"], "neg_vals_before",
                "settings.values")
            neg_state_before = neg_before["neg_state_before"].get(
                "result", {})
            neg_values_before = neg_before["neg_vals_before"].get(
                "result", {})
            if not isinstance(neg_values_before, dict) \
                    or "musicVolume" not in neg_values_before:
                raise RuntimeError(
                    f"agent socket negative baseline wrong: {neg_before}")
            client_a.send_documents((
                {"schema": 1, "id": "same", "command": "scene.switch",
                 "args": {"name": "TITLE"}},
                {"schema": 1, "id": "badscene", "command": "scene.switch",
                 "args": {"name": "WORLD"}},
                {"schema": 1, "id": "badrange", "command": "settings.set",
                 "args": {"key": "musicVolume", "value": 1.5}},
            ))
            neg_responses = client_a.wait_ids(
                ["same", "badscene", "badrange"], 20)
            same = neg_responses["same"]
            _agent_socket_require_ok(same, "same", "scene.switch")
            if same.get("result", {}).get("requested") is not False \
                    or same.get("result", {}).get("pending") is not False \
                    or same.get("result", {}).get(
                        "alreadyActive") is not True:
                raise RuntimeError(
                    f"agent socket same-scene response wrong: {same}")
            for key, command in (("badscene", "scene.switch"),
                                 ("badrange", "settings.set")):
                document = neg_responses[key]
                error = document.get("error")
                if document.get("schema") != 1 \
                        or document.get("type") != "response" \
                        or document.get("id") != key \
                        or document.get("command") != command \
                        or document.get("ok") is not False \
                        or not isinstance(error, dict) \
                        or error.get("code") != "invalid_argument":
                    raise RuntimeError(
                        f"agent socket negative action {key} not rejected: "
                        f"{document}")
            client_a.send_documents((
                {"schema": 1, "id": "neg_state_after", "command": "state"},
                {"schema": 1, "id": "neg_vals_after",
                 "command": "settings.values"},
            ))
            neg_after = client_a.wait_ids(
                ["neg_state_after", "neg_vals_after"], 20)
            _agent_socket_require_ok(
                neg_after["neg_state_after"], "neg_state_after", "state")
            _agent_socket_require_ok(
                neg_after["neg_vals_after"], "neg_vals_after",
                "settings.values")
            neg_state_after = neg_after["neg_state_after"].get("result", {})
            neg_values_after = neg_after["neg_vals_after"].get("result", {})
            if neg_values_after != neg_values_before:
                raise RuntimeError(
                    "agent socket rejected actions changed exact values: "
                    f"{neg_values_before} -> {neg_values_after}")
            if neg_state_after.get("scene") \
                        != neg_state_before.get("scene") \
                    or neg_state_after.get("settingsDirty") \
                        != neg_state_before.get("settingsDirty"):
                raise RuntimeError(
                    "agent socket rejected actions changed exact state: "
                    f"{neg_state_before} -> {neg_state_after}")

            client_b.send({"schema": 1, "id": "sub_b_notice",
                           "command": "subscribe",
                           "args": {"level": "notice"}})
            sub_b_notice = client_b.wait_ids(
                ["sub_b_notice"], 20)["sub_b_notice"]
            _agent_socket_require_ok(
                sub_b_notice, "sub_b_notice", "subscribe")
            client_b.send({"schema": 1, "id": "unsub_b",
                           "command": "unsubscribe"})
            unsub_b = client_b.wait_ids(["unsub_b"], 20)["unsub_b"]
            _agent_socket_require_ok(unsub_b, "unsub_b", "unsubscribe")
            if unsub_b.get("result", {}).get("subscribed") is not False:
                raise RuntimeError(
                    f"agent socket B unsubscribe wrong: {unsub_b}")
            client_b.send({"schema": 1, "id": "barrier_unsub",
                           "command": "hello"})
            _agent_socket_require_ok(
                client_b.wait_ids(["barrier_unsub"], 20)["barrier_unsub"],
                "barrier_unsub", "hello")
            mark_a = len(client_a.events)
            mark_b = len(client_b.events)
            client_a.send({"schema": 1, "id": "switch2",
                           "command": "scene.switch",
                           "args": {"name": "RENDERER_GFX"}})
            switch2 = client_a.wait_ids(["switch2"], 20)["switch2"]
            _agent_socket_require_ok(switch2, "switch2", "scene.switch")
            if switch2.get("result", {}).get("index") != 13 \
                    or switch2.get("result", {}).get(
                        "requested") is not True \
                    or switch2.get("result", {}).get(
                        "pending") is not True:
                raise RuntimeError(
                    f"agent socket second scene.switch wrong: {switch2}")
            client_a.wait_event(
                lambda event: event.get("section") == "scene"
                and event.get("event") == "switch"
                and "to=13" in _agent_fields_tokens(
                    event.get("fields", "")), 20, mark_a)
            client_b.send({"schema": 1, "id": "barrier_b2",
                           "command": "hello"})
            _agent_socket_require_ok(
                client_b.wait_ids(["barrier_b2"], 20)["barrier_b2"],
                "barrier_b2", "hello")
            leaked = client_b.events[mark_b:]
            if leaked:
                raise RuntimeError(
                    f"agent socket unsubscribed B received events: "
                    f"{leaked}")
            settled_two = _agent_socket_wait_settled(client_a, 20)
            scene_two = settled_two.get("result", {}).get("scene", {})
            if scene_two.get("index") != 13 \
                    or scene_two.get("pending") is not False:
                raise RuntimeError(
                    f"agent socket second scene switch state wrong: "
                    f"{settled_two}")

            endpoint_before = endpoint.stat()
            competitor_environment = dict(failure_environment)
            competitor_environment["GX_LOG_CONSOLE"] = "1"
            competitor_text = _agent_socket_startup_failure(
                endpoint, competitor_environment,
                extra_args=("--logLevel", "error",
                            "--agent-capability", "author"),
                require_status=1)
            if not _agent_socket_startup_diagnostic(competitor_text):
                raise RuntimeError(
                    "agent socket live endpoint diagnostic missing: "
                    f"{competitor_text[-300:]!r}")
            if proc.poll() is not None:
                raise RuntimeError(
                    f"agent socket first server exited {proc.returncode} "
                    "after live endpoint rejection")
            endpoint_after = endpoint.stat() if endpoint.exists() else None
            if endpoint_after is None or not endpoint.is_socket() \
                    or (endpoint_after.st_dev, endpoint_after.st_ino) \
                        != (endpoint_before.st_dev, endpoint_before.st_ino):
                raise RuntimeError(
                    "agent socket live endpoint was replaced or removed")
            client_b.send({"schema": 1, "id": "b_after_live",
                           "command": "state"})
            b_after_live = client_b.wait_ids(
                ["b_after_live"], 20)["b_after_live"]
            _agent_socket_require_ok(
                b_after_live, "b_after_live", "state")
            if b_after_live.get("result", {}).get(
                    "scene", {}).get("index") != 13:
                raise RuntimeError(
                    f"agent socket B state after live conflict wrong: "
                    f"{b_after_live}")

            client_a.expect_response(ids=("eof_final",))
            client_a.send_bytes(
                b'{"schema":1,"id":"eof_final","command":"hello"}')
            client_a.shutdown_write()
            eof_response = client_a.wait_ids(
                ["eof_final"], 20)["eof_final"]
            _agent_socket_require_ok(
                eof_response, "eof_final", "hello")
            client_a.expect_closed(10)
            if proc.poll() is not None:
                raise RuntimeError(
                    f"agent socket server exited {proc.returncode} on "
                    "client EOF")
            client_b.send({"schema": 1, "id": "b_after_eof",
                           "command": "state"})
            b_after_eof = client_b.wait_ids(
                ["b_after_eof"], 20)["b_after_eof"]
            _agent_socket_require_ok(
                b_after_eof, "b_after_eof", "state")
            if b_after_eof.get("result", {}).get(
                    "scene", {}).get("index") != 13:
                raise RuntimeError(
                    f"agent socket B state after A EOF wrong: "
                    f"{b_after_eof}")

            client_c = _AgentSocketClient(endpoint, timeout=20, proc=proc)
            clients.append(client_c)
            _agent_socket_ready(client_c, 20)
            client_c.expect_response(ids=("req-1",))
            client_c.send_bytes(b'{"schema":1,"command":"hello"}\n')
            idless = client_c.wait_ids(["req-1"], 20)["req-1"]
            _agent_socket_require_ok(idless, "req-1", "hello")
            if idless.get("result", {}).get("protocol") != "gX-agent":
                raise RuntimeError(
                    f"agent socket reconnected default id wrong: {idless}")
            client_c.send({"schema": 1, "id": "c_state",
                           "command": "state"})
            c_state = client_c.wait_ids(["c_state"], 20)["c_state"]
            _agent_socket_require_ok(c_state, "c_state", "state")
            if c_state.get("result", {}).get(
                    "scene", {}).get("index") != 13:
                raise RuntimeError(
                    f"agent socket reconnect state wrong: {c_state}")
            client_b.send({"schema": 1, "id": "switch_after_eof",
                           "command": "scene.switch",
                           "args": {"name": "TITLE"}})
            switch_after = client_b.wait_ids(
                ["switch_after_eof"], 20)["switch_after_eof"]
            _agent_socket_require_ok(
                switch_after, "switch_after_eof", "scene.switch")
            if switch_after.get("result", {}).get("index") != 1 \
                    or switch_after.get("result", {}).get(
                        "requested") is not True \
                    or switch_after.get("result", {}).get(
                        "pending") is not True:
                raise RuntimeError(
                    f"agent socket reconnect scene.switch wrong: "
                    f"{switch_after}")
            settled_after = _agent_socket_wait_settled(client_b, 20)
            scene_after = settled_after.get("result", {}).get("scene", {})
            if scene_after.get("index") != 1 \
                    or scene_after.get("pending") is not False:
                raise RuntimeError(
                    f"agent socket reconnect switch state wrong: "
                    f"{settled_after}")
            client_c.send({"schema": 1, "id": "c_barrier",
                           "command": "state"})
            c_barrier = client_c.wait_ids(["c_barrier"], 20)["c_barrier"]
            _agent_socket_require_ok(c_barrier, "c_barrier", "state")
            if c_barrier.get("result", {}).get(
                    "scene", {}).get("index") != 1:
                raise RuntimeError(
                    f"agent socket reconnect barrier state wrong: "
                    f"{c_barrier}")
            if client_c.events:
                raise RuntimeError(
                    "agent socket reconnected unsubscribed client got "
                    f"events: {client_c.events}")

            client_d = _AgentSocketClient(endpoint, timeout=20, proc=proc)
            clients.append(client_d)
            _agent_socket_ready(client_d, 20)
            tail_payload = (
                "".join(json.dumps({"schema": 1,
                                    "id": f"closed_hello_{index}",
                                    "command": "hello"}) + "\n"
                        for index in range(10))
                + json.dumps({"schema": 1, "id": "closed_tail",
                              "command": "settings.set",
                              "args": {"key": "uiLevel", "value": 2}})
            ).encode("utf-8")
            client_d.send_bytes(tail_payload)
            client_d.close()
            deadline = time.monotonic() + 5
            while True:
                poll_id = client_b.unique_id("closed_poll")
                client_b.send({"schema": 1, "id": poll_id,
                               "command": "settings.values"})
                poll = client_b.wait_ids([poll_id], 20)[poll_id]
                _agent_socket_require_ok(
                    poll, poll_id, "settings.values")
                if poll.get("result", {}).get("uiLevel") == 2:
                    break
                if time.monotonic() >= deadline:
                    raise RuntimeError(
                        "agent socket final unterminated request after "
                        f"full client disconnect was not applied: {poll}")
                time.sleep(0.05)

            literal_id = "\\u0000"
            client_c.send({"schema": 1, "id": literal_id,
                           "command": "hello"})
            literal = client_c.wait_ids([literal_id], 20)[literal_id]
            _agent_socket_require_ok(literal, literal_id, "hello")
            long_key = "é" * 85
            client_c.send({"schema": 1, "id": "utf8_key",
                           "command": "settings.set",
                           "args": {"key": long_key, "value": 1}})
            utf8_key = client_c.wait_ids(["utf8_key"], 20)["utf8_key"]
            if utf8_key.get("ok") is not False \
                    or utf8_key.get("error", {}).get("code") \
                        != "invalid_argument" \
                    or "unknown settings key" not in utf8_key.get(
                        "error", {}).get("message", ""):
                raise RuntimeError(
                    f"agent socket multibyte key error wrong: {utf8_key}")
            _agent_socket_expect_error(
                client_c,
                b'{"schema":1,"id":"bad_utf8","command":"hello",'
                b'"args":{"x":"\xff"}}\n',
                "invalid_json", ids=("input",), prefixes=("req-",),
                command="agent.channel")
            _agent_socket_expect_error(
                client_c,
                b'{"schema":1,"id":"bad_high_surrogate","command":"hello",'
                b'"args":{"x":"\\ud800"}}\n',
                "invalid_json", ids=("input",), prefixes=("req-",),
                command="agent.channel")
            _agent_socket_expect_error(
                client_c,
                b'{"schema":1,"id":"bad_low_surrogate","command":"hello",'
                b'"args":{"x":"\\udc00"}}\n',
                "invalid_json", ids=("input",), prefixes=("req-",),
                command="agent.channel")
            _agent_socket_expect_error(
                client_c,
                b'{"schema":1,"id":"bad_nul_key","command":"hello",'
                b'"args":{"bad\\u0000key":1}}\n',
                "invalid_json", ids=("input",), prefixes=("req-",),
                command="agent.channel")
            socket_surrogate_id = "socket_surrogate_\U0001F600"
            client_c.expect_response(ids=(socket_surrogate_id,))
            client_c.send_bytes(
                b'{"schema":1,"id":"socket_surrogate_\\ud83d\\ude00",'
                b'"command":"hello","args":{"emoji":"\\ud83d\\ude00"}}\n')
            socket_surrogate = client_c.wait_ids(
                [socket_surrogate_id], 20)[socket_surrogate_id]
            _agent_socket_require_ok(
                socket_surrogate, socket_surrogate_id, "hello")
            socket_backslash_id = "socket_literal_\\ud800"
            client_c.expect_response(ids=(socket_backslash_id,))
            client_c.send_bytes(
                b'{"schema":1,"id":"socket_literal_\\\\ud800",'
                b'"command":"hello","args":{"path":"a\\\\b"}}\n')
            socket_backslash = client_c.wait_ids(
                [socket_backslash_id], 20)[socket_backslash_id]
            _agent_socket_require_ok(
                socket_backslash, socket_backslash_id, "hello")
            client_c.send({"schema": 1, "id": "after_utf8",
                           "command": "hello"})
            after_utf8 = client_c.wait_ids(
                ["after_utf8"], 20)["after_utf8"]
            _agent_socket_require_ok(after_utf8, "after_utf8", "hello")

            bad_shutdowns = (
                (b'{"schema":1,"id":"shutdown_null","command":"shutdown",'
                 b'"args":null}\n', "invalid_argument",
                 ("shutdown_null",), (), "shutdown"),
                (b'{"schema":1,"id":"shutdown_arr","command":"shutdown",'
                 b'"args":[]}\n', "invalid_argument",
                 ("shutdown_arr",), (), "shutdown"),
                (b'{"schema":1,"id":"shutdown_raw_nul","command":"shutdown",'
                 b'"args":{"x":"a\x00b"}}\n', "invalid_json",
                 ("input",), ("req-",), "agent.channel"),
                (b'{"schema":1,"id":"shutdown_esc_nul",'
                 b'"command":"shutdown\\u0000x"}\n', "invalid_json",
                 ("input",), ("req-",), "agent.channel"),
                (b'{"schema":1,"id":"shutdown_bad","command":"shutdown"\n',
                 "invalid_json", ("input",), ("req-",), "agent.channel"),
            )
            for payload, code, ids, prefixes, command in bad_shutdowns:
                _agent_socket_expect_error(
                    client_c, payload, code, ids=ids, prefixes=prefixes,
                    command=command)
                if proc.poll() is not None:
                    raise RuntimeError(
                        f"agent socket exited {proc.returncode} on "
                        "malformed shutdown")
            client_b.send({"schema": 1, "id": "b_after_bad",
                           "command": "state"})
            b_after_bad = client_b.wait_ids(
                ["b_after_bad"], 20)["b_after_bad"]
            _agent_socket_require_ok(
                b_after_bad, "b_after_bad", "state")
            if b_after_bad.get("result", {}).get(
                    "scene", {}).get("index") != 1:
                raise RuntimeError(
                    f"agent socket B state after malformed shutdown wrong: "
                    f"{b_after_bad}")
            client_c.send({"schema": 1, "id": "c_after_bad",
                           "command": "hello"})
            c_after_bad = client_c.wait_ids(
                ["c_after_bad"], 20)["c_after_bad"]
            _agent_socket_require_ok(
                c_after_bad, "c_after_bad", "hello")

            client_b.send({"schema": 1, "id": "bye",
                           "command": "shutdown"})
            bye = client_b.wait_ids(["bye"], 20)["bye"]
            _agent_socket_require_ok(bye, "bye", "shutdown")
            if bye.get("result", {}).get("shutdown") is not True \
                    or bye.get("result", {}).get("frame") is None:
                raise RuntimeError(
                    f"agent socket shutdown response wrong: {bye}")
            returncode = proc.wait(timeout=20)
            if returncode != 0:
                raise RuntimeError(
                    f"agent socket channel exited {returncode}")
            if os.path.lexists(endpoint):
                raise RuntimeError(
                    "agent socket endpoint was not removed at shutdown")
            client_b.expect_closed(10)
            client_c.expect_closed(10)
            if settings_file.read_bytes() != original_settings:
                raise RuntimeError(
                    "agent socket mode persisted settings on unload")
        finally:
            for client in clients:
                client.close()
            if proc.poll() is None:
                proc.kill()
                proc.wait()

        observe_endpoint = work / "observe.sock"
        observe_proc = _agent_socket_spawn(
            observe_endpoint, None, environment)
        observe_clients = []
        try:
            client_o0 = _AgentSocketClient(
                observe_endpoint, timeout=30, proc=observe_proc)
            observe_clients.append(client_o0)
            _agent_socket_ready(client_o0, 20, capability="observe")
            observe_stat = observe_endpoint.stat()
            if not observe_endpoint.is_socket() \
                    or observe_stat.st_uid != os.geteuid() \
                    or stat.S_IMODE(observe_stat.st_mode) != 0o600:
                raise RuntimeError(
                    "agent observe endpoint ownership/mode wrong")
            client_o0.expect_response(ids=("starter_caps",))
            client_o0.send_bytes(
                b'{"schema":1,"id":"starter_caps",'
                b'"command":"capabilities"}\n')
            starter_caps = client_o0.wait_ids(
                ["starter_caps"], 20)["starter_caps"]
            _agent_socket_require_ok(
                starter_caps, "starter_caps", "capabilities")
            client_o0.expect_quiet(0.3)
            if client_o0.events or client_o0.responses \
                    or client_o0.expected:
                raise RuntimeError(
                    "agent socket starter capabilities left extra state")
            observe_caps = starter_caps.get("result", {})
            observe_limits = observe_caps.get("limits", {})
            if observe_caps.get("capability") != "observe" \
                    or observe_caps.get("transport") != "unix-socket" \
                    or observe_caps.get("read_only") is not True \
                    or observe_caps.get("writable") is not False \
                    or "unix-socket" not in observe_caps.get(
                        "transports", []) \
                    or observe_limits.get("max_clients") != 4 \
                    or observe_limits.get("max_line_bytes") != 8192 \
                    or observe_limits.get("max_requests_per_frame") != 8:
                raise RuntimeError(
                    f"agent observe capability metadata wrong: "
                    f"{starter_caps}")
            observe_settled = _agent_socket_wait_settled(client_o0, 20)
            observe_scene = observe_settled.get("result", {}).get(
                "scene", {})
            if observe_scene.get("index") != 13 \
                    or observe_scene.get("pending") is not False:
                raise RuntimeError(
                    f"agent observe initial scene wrong: "
                    f"{observe_settled}")
            client_o0.send_documents((
                {"schema": 1, "id": "obs_state_before", "command": "state"},
                {"schema": 1, "id": "obs_vals_before",
                 "command": "settings.values"},
            ))
            obs_before = client_o0.wait_ids(
                ["obs_state_before", "obs_vals_before"], 20)
            _agent_socket_require_ok(
                obs_before["obs_state_before"], "obs_state_before",
                "state")
            _agent_socket_require_ok(
                obs_before["obs_vals_before"], "obs_vals_before",
                "settings.values")
            obs_state_before = obs_before["obs_state_before"].get(
                "result", {})
            obs_values_before = obs_before["obs_vals_before"].get(
                "result", {})
            if not isinstance(obs_values_before, dict):
                raise RuntimeError(
                    f"agent observe baseline values wrong: {obs_before}")
            obs_scene_before = obs_state_before.get("scene")
            obs_dirty_before = obs_state_before.get("settingsDirty")
            client_o0.send_documents((
                {"schema": 1, "id": "obs_set", "command": "settings.set",
                 "args": {"key": "uiLevel", "value": 1}},
                {"schema": 1, "id": "obs_switch", "command": "scene.switch",
                 "args": {"name": "TITLE"}},
            ))
            obs_denied = client_o0.wait_ids(
                ["obs_set", "obs_switch"], 20)
            for request_id, command in (("obs_set", "settings.set"),
                                        ("obs_switch", "scene.switch")):
                document = obs_denied[request_id]
                error = document.get("error")
                if document.get("schema") != 1 \
                        or document.get("type") != "response" \
                        or document.get("id") != request_id \
                        or document.get("command") != command \
                        or document.get("ok") is not False \
                        or not isinstance(error, dict) \
                        or error.get("code") != "capability_denied":
                    raise RuntimeError(
                        f"agent observe {command} not denied: {document}")
            client_o0.send_documents((
                {"schema": 1, "id": "obs_state_after", "command": "state"},
                {"schema": 1, "id": "obs_vals_after",
                 "command": "settings.values"},
            ))
            obs_after = client_o0.wait_ids(
                ["obs_state_after", "obs_vals_after"], 20)
            _agent_socket_require_ok(
                obs_after["obs_state_after"], "obs_state_after", "state")
            _agent_socket_require_ok(
                obs_after["obs_vals_after"], "obs_vals_after",
                "settings.values")
            obs_state_after = obs_after["obs_state_after"].get(
                "result", {})
            obs_values_after = obs_after["obs_vals_after"].get(
                "result", {})
            if obs_values_after != obs_values_before \
                    or obs_state_after.get("scene") != obs_scene_before \
                    or obs_state_after.get("settingsDirty") \
                        != obs_dirty_before:
                raise RuntimeError(
                    "agent observe denied actions changed state: "
                    f"{obs_before} -> {obs_after}")

            capacity_clients = [client_o0]
            for index in range(1, 4):
                extra = _AgentSocketClient(
                    observe_endpoint, timeout=10, proc=observe_proc)
                observe_clients.append(extra)
                _agent_socket_ready(extra, 20, capability="observe")
                capacity_clients.append(extra)
            for index, client in enumerate(capacity_clients):
                request_id = f"cap_base_{index}"
                client.send({"schema": 1, "id": request_id,
                             "command": "state"})
            for index, client in enumerate(capacity_clients):
                request_id = f"cap_base_{index}"
                baseline = client.wait_ids([request_id], 20)[request_id]
                _agent_socket_require_ok(baseline, request_id, "state")
                if baseline.get("result", {}).get(
                        "scene", {}).get("index") != 13:
                    raise RuntimeError(
                        f"agent socket capacity client {index} state "
                        f"wrong: {baseline}")
            burst_clients = capacity_clients[:3]
            burst_size = 30
            payloads = []
            for index, client in enumerate(burst_clients):
                documents = [{
                    "schema": 1,
                    "id": f"burst_{index}_{sequence}",
                    "command": "state",
                } for sequence in range(burst_size)]
                payloads.append(client.encode_documents(documents))
            for client, payload in zip(burst_clients, payloads):
                client.send_bytes(payload)
            frame_counts = {}
            last_frames = []
            for index, client in enumerate(burst_clients):
                ids = [f"burst_{index}_{sequence}"
                       for sequence in range(burst_size)]
                responses = client.wait_ids(ids, 30)
                client_frames = []
                for request_id in ids:
                    document = _agent_socket_require_ok(
                        responses[request_id], request_id, "state")
                    frame = document.get("result", {}).get("frame")
                    if not isinstance(frame, int):
                        raise RuntimeError(
                            f"agent socket burst response missing frame: "
                            f"{document}")
                    frame_counts[frame] = frame_counts.get(frame, 0) + 1
                    client_frames.append(frame)
                last_frames.append(max(client_frames))
            if max(frame_counts.values()) > 8:
                raise RuntimeError(
                    f"agent socket shared frame budget exceeded: "
                    f"{frame_counts}")
            if max(last_frames) - min(last_frames) > 1:
                raise RuntimeError(
                    f"agent socket shared budget unfair: "
                    f"last frames {last_frames} counts {frame_counts}")

            os.unlink(observe_endpoint)
            sentinel = b"agent-socket-replacement-sentinel\n"
            observe_endpoint.write_bytes(sentinel)
            client_o0.send({"schema": 1, "id": "obs_after_replace",
                            "command": "hello"})
            replace_response = client_o0.wait_ids(
                ["obs_after_replace"], 20)["obs_after_replace"]
            _agent_socket_require_ok(
                replace_response, "obs_after_replace", "hello")
            client_o0.send({"schema": 1, "id": "obs_bye",
                            "command": "shutdown"})
            obs_bye = client_o0.wait_ids(["obs_bye"], 20)["obs_bye"]
            _agent_socket_require_ok(obs_bye, "obs_bye", "shutdown")
            if obs_bye.get("result", {}).get("shutdown") is not True \
                    or obs_bye.get("result", {}).get("frame") is None:
                raise RuntimeError(
                    f"agent observe shutdown response wrong: {obs_bye}")
            obs_rc = observe_proc.wait(timeout=20)
            if obs_rc != 0:
                raise RuntimeError(
                    f"agent observe socket channel exited {obs_rc}")
            if not observe_endpoint.is_file() \
                    or observe_endpoint.is_socket() \
                    or observe_endpoint.read_bytes() != sentinel:
                raise RuntimeError(
                    "agent socket stop altered replacement endpoint file")
            for client in observe_clients:
                client.expect_closed(10)
            if settings_file.read_bytes() != original_settings:
                raise RuntimeError(
                    "agent observe mode persisted settings on unload")
        finally:
            for client in observe_clients:
                client.close()
            if observe_proc.poll() is None:
                observe_proc.kill()
                observe_proc.wait()

        race_endpoint = work / "race.sock"
        race_procs = [
            _agent_socket_spawn(race_endpoint, None, failure_environment)
            for _ in range(2)
        ]
        try:
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline \
                    and not any(p.poll() is not None for p in race_procs):
                time.sleep(0.02)
            time.sleep(0.2)
            alive = [p for p in race_procs if p.poll() is None]
            failed = [p for p in race_procs if p.poll() is not None]
            if len(alive) != 1 or len(failed) != 1 \
                    or failed[0].returncode != 1:
                raise RuntimeError(
                    "agent socket concurrent startup did not elect exactly "
                    f"one server: alive={len(alive)} "
                    f"codes={[p.returncode for p in failed]}")
            race_client = _AgentSocketClient(
                race_endpoint, timeout=10, proc=alive[0])
            try:
                _agent_socket_ready(race_client, 10, capability="observe")
                race_client.send({"schema": 1, "id": "race_bye",
                                  "command": "shutdown"})
                race_bye = race_client.wait_ids(
                    ["race_bye"], 20)["race_bye"]
                _agent_socket_require_ok(
                    race_bye, "race_bye", "shutdown")
                if alive[0].wait(timeout=20) != 0:
                    raise RuntimeError(
                        "agent socket concurrent winner exited nonzero")
                if os.path.lexists(race_endpoint):
                    raise RuntimeError(
                        "agent socket concurrent winner left endpoint")
            finally:
                race_client.close()
        finally:
            for process in race_procs:
                if process.poll() is None:
                    process.kill()
                    process.wait()

        insecure_parent = work / "world_writable_parent"
        insecure_parent.mkdir()
        os.chmod(insecure_parent, 0o777)
        try:
            insecure_endpoint = insecure_parent / "agent.sock"
            _agent_socket_startup_failure(
                insecure_endpoint, failure_environment)
            if not insecure_parent.is_dir() \
                    or stat.S_IMODE(
                        insecure_parent.stat().st_mode) != 0o777 \
                    or os.path.lexists(insecure_endpoint):
                raise RuntimeError(
                    "agent socket insecure parent left an endpoint")
        finally:
            os.chmod(insecure_parent, 0o700)
        regular_endpoint = work / "regular-endpoint.sock"
        regular_bytes = b"agent regular endpoint sentinel\n"
        regular_endpoint.write_bytes(regular_bytes)
        _agent_socket_startup_failure(
            regular_endpoint, failure_environment)
        if not regular_endpoint.is_file() \
                or regular_endpoint.is_socket() \
                or regular_endpoint.read_bytes() != regular_bytes:
            raise RuntimeError(
                "agent socket startup altered regular endpoint file")
        symlink_target = work / "symlink-target.txt"
        symlink_bytes = b"agent symlink target sentinel\n"
        symlink_target.write_bytes(symlink_bytes)
        symlink_endpoint = work / "symlink-endpoint.sock"
        os.symlink(str(symlink_target), str(symlink_endpoint))
        _agent_socket_startup_failure(
            symlink_endpoint, failure_environment)
        if not os.path.islink(symlink_endpoint) \
                or os.readlink(symlink_endpoint) != str(symlink_target) \
                or symlink_target.read_bytes() != symlink_bytes:
            raise RuntimeError(
                "agent socket startup altered symlink endpoint")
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
        agent_script_provider_absent_leg()
        socket_result = agent_socket_leg()
    except (OSError, RuntimeError, ValueError) as error:
        print(f"DEBUG_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    if socket_result == "skip":
        socket_note = "unix-socket channel skipped (non-POSIX)"
    else:
        socket_note = "unix-socket channel"
    print(f"DEBUG_CHECK: PASS crash trace ({frames} frames, registers, "
          f"symbols, recipe) + variable trace ({samples} increasing samples) "
          f"+ on-demand backtrace + allocator accounting (live {live}/"
          f"{live_bytes} B, leaks {leaks}/{leak_bytes} B) + assert "
          f"macro (message, error slot, fatal abort) + frame watchdog "
          f"(overrun, zone dump, abort) + log system (file sink, dedup, "
          f"module levels, trace sub-levels, JSON, runtime diagnostics, "
          f"agent protocol, stdio channel/actions/edges/boot-tests, "
          f"absent script provider, "
          f"{socket_note})")
    return 0

if __name__ == "__main__":
    sys.exit(main())
