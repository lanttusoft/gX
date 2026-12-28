#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#opencode: scripting shell gate — behavior probes over the module build
#   (build/scripting: exe + gx_shell.so). Verifies the module contract (export
#   list drift, explicit/GX_MODULE load, handshake, missing-module failures)
#   plus the shell itself: load/compile/execute, cross-frame Sleep/Yield,
#   shell asserts + exit codes, the state KV, Vec3, named hooks with
#   scene_enter/scene_exit wiring, mtime hot-reload, console, tour APIs and
#   the markup companion-script lazy-load.
#
#   The default build never loads modules by itself; probes pass GX_MODULE (the
#   Makefile target builds build/scripting first — see check-scripting).

import json
import os
import re
import select
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import audit_common as audit


ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "build" / "scripting" / "gX_build"
MODULE = ROOT / "build" / "scripting" / "gx_shell.so"
EXE_OBJDIR = ROOT / "build" / "scripting" / "CMakeFiles" / "gX_build.dir"
ENGINE_OBJDIR = ROOT / "build" / "scripting" / "CMakeFiles" / "gx_engine_core.dir"
SCRATCH = audit.SCRATCH
DISPLAY = os.environ.get("DISPLAY", ":1")
TIMEOUT = 120

PASS_RE = re.compile(r"\[SHELL\] PASS:")
FAIL_RE = re.compile(r"\[SHELL\] FAIL:")
#ai: GX-I290 — scripting probes own a clean empty settings seed, not the
#   ignored local resources/settings.json fixture.
SETTINGS_SEED = None


def clean_env(**extra):
    environment = {k: v for k, v in os.environ.items() if not k.startswith("GX_")}
    environment["DISPLAY"] = DISPLAY
    environment["GX_NO_SETTINGS_SAVE"] = "1"
    if SETTINGS_SEED is not None:
        environment["GX_SETTINGS_PATH"] = str(SETTINGS_SEED)
    #ai: audit windows stay unmapped and skip the unit suite; the editor
    #   surface is what this gate measures.
    environment["GX_AUDIT_WINDOW"] = "hidden"
    environment["GX_SKIP_TESTS"] = "1"
    #ai: synth output stays muted in gates — the engine path still runs
    #   (voices/scope/mixer), but no sound is emitted; probes assert the
    #   mute state and the off-by-default contract explicitly.
    environment["GX_SYNTH_MUTE"] = "1"
    #ai: the OPX/PAD engines are muted the same way in gates (their probes
    #   assert the mute state and the off-by-default contract explicitly).
    environment["GX_OPX_MUTE"] = "1"
    environment["GX_PAD_MUTE"] = "1"
    #probes drive their own scripts; the resources/script boot scan stays off
    #   unless a probe explicitly enables it.
    environment["GX_SCRIPT_SCAN"] = "0"
    #opencode: dynamic module — the shell lives in gx_shell.so now; probes load
    #   it through GX_MODULE unless they explicitly override ("" disables).
    environment["GX_MODULE"] = str(MODULE)
    environment.update(extra)
    return environment


def run_script(script_path, frames=200, timeout=TIMEOUT):
    result = subprocess.run(
        [str(BIN), "--script", str(script_path)],
        cwd=str(ROOT), env=clean_env(GX_FRAMES=str(frames)),
        capture_output=True, text=True, timeout=timeout)
    return result.returncode, audit.strip_ansi(result.stdout + result.stderr)


def check(name, condition, detail, failures):
    if condition:
        print(f"  PASS {name}")
        return
    print(f"  FAIL {name}: {detail}")
    failures.append(name)


#ai: GX-I338 slice 5 — minimal JSONL stdio driver for the optional script
#   provider probes (author + observe live channels).
class AgentProviderChannel:
    def __init__(self, env, capability=None, label="agent", extra_args=()):
        command = [str(BIN), "--gfx", "--agent-stdio"]
        if capability:
            command += ["--agent-capability", capability]
        command += list(extra_args)
        self.label = label
        self.counter = 0
        self.buffer = b""
        self.proc = subprocess.Popen(
            command, cwd=str(ROOT), env=env, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            self.ready = self._read_line(30)
        except Exception:
            self.close()
            raise

    def _read_line(self, timeout):
        deadline = time.monotonic() + timeout
        fd = self.proc.stdout.fileno()
        while True:
            if b"\n" in self.buffer:
                raw, self.buffer = self.buffer.split(b"\n", 1)
                if raw.strip():
                    try:
                        return json.loads(raw.decode("utf-8"))
                    except (UnicodeDecodeError, json.JSONDecodeError) as error:
                        raise RuntimeError(
                            f"{self.label} channel invalid JSONL: "
                            f"{raw[:200]!r}") from error
                continue
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError(f"{self.label} channel read timeout")
            ready, _, _ = select.select([fd], [], [], remaining)
            if not ready:
                raise RuntimeError(f"{self.label} channel read timeout")
            chunk = os.read(fd, 65536)
            if not chunk:
                raise RuntimeError(f"{self.label} channel closed stdout")
            self.buffer += chunk

    def request(self, command, args=None, timeout=20):
        self.counter += 1
        request_id = f"{self.label}-{self.counter}"
        document = {"schema": 1, "id": request_id, "command": command}
        if args is not None:
            document["args"] = args
        try:
            self.proc.stdin.write(
                (json.dumps(document, separators=(",", ":")) + "\n")
                .encode("utf-8"))
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError) as error:
            raise RuntimeError(
                f"{self.label} channel write failed: {error}") from error
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError(
                    f"{self.label} response timeout for {command}")
            document = self._read_line(remaining)
            if document.get("type") == "response" \
                    and document.get("id") == request_id:
                return document

    def shutdown(self, timeout=15):
        response = self.request("shutdown", timeout=timeout)
        try:
            returncode = self.proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired as error:
            raise RuntimeError(
                f"{self.label} did not exit after shutdown") from error
        return response, returncode

    def close(self):
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()
        for stream in (self.proc.stdin, self.proc.stdout):
            if stream is None:
                continue
            try:
                stream.close()
            except (OSError, ValueError):
                pass


def _provider_error_check(author, failures, name, command, args, code,
                          timeout=20):
    try:
        response = author.request(command, args, timeout=timeout)
    except RuntimeError as error:
        check(name, False, str(error), failures)
        return None
    condition = (response.get("type") == "response"
                 and response.get("ok") is False
                 and response.get("error", {}).get("code") == code)
    check(name, condition, f"expected {code}, got {response}", failures)
    return response


#ai: GX-I338 slice 5 audit fixes — isolated provider fixture/session helpers.
#   Every probe gets a clean settings seed derived from SETTINGS_SEED, its own
#   script root, a state sentinel and removed GX_NO_SETTINGS_SAVE so agent-mode
#   no-auto-save behavior is what is actually measured.
def _provider_settings_seed(workdir, name):
    data = SETTINGS_SEED.read_bytes() if SETTINGS_SEED is not None else b"{}\n"
    path = workdir / name
    path.write_bytes(data)
    return path, data


def _provider_state_sentinel(workdir, name):
    data = b'[{"name":"provider_sentinel","type":"i","value":7}]\n'
    path = workdir / name
    path.write_bytes(data)
    return path, data


def _provider_env(workdir, root, state_path, settings_path, extra=None):
    environment = clean_env(
        GX_FIXED_DT="0.0166666667",
        GX_LOG_CONSOLE="0",
        GX_SCRIPT_DIR=str(root),
        GX_SCRIPT_SCAN="0",
        GX_SCRIPT_MOD_DIR=str(workdir / "provider_no_mods"),
        GX_SCRIPT_STATE=str(state_path),
        GX_SETTINGS_PATH=str(settings_path),
    )
    environment.pop("GX_NO_SETTINGS_SAVE", None)
    if extra:
        environment.update(extra)
    return environment


def _open_provider_channel(workdir, root, capability="author", label="author",
                           extra_env=None):
    stem = f"{root.name}_{label}"
    state_path, state_bytes = _provider_state_sentinel(
        workdir, f"{stem}_state.json")
    settings_path, settings_bytes = _provider_settings_seed(
        workdir, f"{stem}_settings.json")
    environment = _provider_env(workdir, root, state_path, settings_path,
                                extra_env)
    channel = AgentProviderChannel(environment, capability=capability,
                                   label=label)
    return (channel, environment, state_path, state_bytes,
            settings_path, settings_bytes)


def _provider_assert_untouched(failures, name, path, expected):
    actual = path.read_bytes()
    check(name, actual == expected,
          f"{path.name} changed: {actual[:80]!r}", failures)


def _provider_state_ok(channel, failures, name):
    try:
        response = channel.request("state")
    except RuntimeError as error:
        check(name, False, str(error), failures)
        return False
    scene = (response.get("result") or {}).get("scene", {})
    condition = (response.get("ok") is True
                 and isinstance(scene, dict)
                 and isinstance(scene.get("index"), int))
    check(name, condition, f"state={response}", failures)
    return condition


def _provider_load_script(channel, path):
    return channel.request("script.load", {"path": path})


def _provider_load_ok(channel, failures, name, path):
    response = _provider_load_script(channel, path)
    result = response.get("result", {})
    condition = (response.get("ok") is True
                 and result.get("loaded") is True
                 and result.get("alreadyLoaded") is False
                 and result.get("path") == path
                 and result.get("provider") == "script")
    check(name, condition, f"response={response}", failures)
    return response


def _provider_shutdown(channel, failures, name, timeout=15):
    try:
        response, returncode = channel.shutdown(timeout=timeout)
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        check(name, False, str(error), failures)
        return False
    condition = (response.get("ok") is True
                 and response.get("result", {}).get("shutdown") is True
                 and returncode == 0)
    check(name, condition, f"rc={returncode} response={response}", failures)
    return condition


def _provider_dynamic_names(channel):
    response = channel.request("commands")
    names = []
    for entry in (response.get("result") or []):
        name = entry.get("name") or ""
        if name.startswith("script.") and name != "script.load":
            names.append(name)
    return names


def _provider_frame(channel):
    response = channel.request("state", timeout=20)
    if response.get("ok") is not True:
        raise RuntimeError(f"state failed while waiting: {response}")
    frame = response.get("result", {}).get("frame")
    if not isinstance(frame, int):
        raise RuntimeError(f"state frame missing: {response}")
    return frame


def _provider_wait_frames(channel, frames=40, timeout=25):
    start = _provider_frame(channel)
    deadline = time.monotonic() + timeout
    while True:
        if _provider_frame(channel) >= start + frames:
            return
        if time.monotonic() >= deadline:
            raise RuntimeError(
                f"provider frame wait timeout after {frames} frames")
        time.sleep(0.02)


def _provider_wait_result(channel, command, args, expected, timeout=12):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = channel.request(command, args, timeout=10)
        if last.get("ok") is True and last.get("result") == expected:
            return last
        time.sleep(0.05)
    return last


class ProviderSocketChannel:
    #ai: GX-I338 slice 5 audit fixes — minimal Unix-socket JSONL driver for the
    #   large-result provider probe (stays connected across a 32 KiB reply).
    def __init__(self, endpoint, timeout=20, proc=None):
        deadline = time.monotonic() + timeout
        last_error = None
        self.sock = None
        while True:
            if proc is not None and proc.poll() is not None:
                raise RuntimeError(
                    f"provider socket server exited {proc.returncode}")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError(
                    f"provider socket connect timeout: {last_error}")
            candidate = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            candidate.settimeout(min(1.0, remaining))
            try:
                candidate.connect(str(endpoint))
            except OSError as error:
                last_error = error
                candidate.close()
                time.sleep(0.02)
                continue
            candidate.settimeout(10.0)
            self.sock = candidate
            break
        self.buffer = b""

    def read_line(self, timeout=20):
        deadline = time.monotonic() + timeout
        while True:
            if b"\n" in self.buffer:
                raw, self.buffer = self.buffer.split(b"\n", 1)
                if raw.strip():
                    try:
                        return json.loads(raw.decode("utf-8"))
                    except (UnicodeDecodeError, json.JSONDecodeError) as error:
                        raise RuntimeError(
                            f"provider socket invalid JSONL: "
                            f"{raw[:200]!r}") from error
                continue
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError("provider socket read timeout")
            ready, _, _ = select.select([self.sock], [], [], remaining)
            if not ready:
                raise RuntimeError("provider socket read timeout")
            chunk = self.sock.recv(65536)
            if not chunk:
                raise RuntimeError("provider socket closed")
            self.buffer += chunk

    def request(self, request_id, command, args=None, timeout=20):
        document = {"schema": 1, "id": request_id, "command": command}
        if args is not None:
            document["args"] = args
        self.sock.sendall(
            (json.dumps(document, separators=(",", ":")) + "\n")
            .encode("utf-8"))
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError(
                    f"provider socket response timeout for {command}")
            document = self.read_line(remaining)
            if document.get("type") == "response" \
                    and document.get("id") == request_id:
                return document

    def close(self):
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None


def probe_module(workdir, failures):
    #opencode: Route A ABI — the checked-in export list must match a fresh
    #   generation from the module's undefined symbols (regenerate with
    #   `make module-exports`; the list is append-only within the ABI major).
    list_check = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "module_exports.py"), "--check",
         "--objects", str(ENGINE_OBJDIR),
         str(EXE_OBJDIR), str(MODULE)],
        cwd=str(ROOT), capture_output=True, text=True, timeout=TIMEOUT)
    check("module: export list current (Route A ABI)",
          list_check.returncode == 0 and "OK" in list_check.stdout,
          (list_check.stdout + list_check.stderr).strip()[:140], failures)

    script = workdir / "module_probe.as"
    script.write_text(
        "void main()\n"
        "{\n"
        "    Print(\"module probe ran\");\n"
        "    Quit(0);\n"
        "}\n")

    #explicit --module load: entry handshake + scripting entry both run
    result = subprocess.run(
        [str(BIN), "--module", str(MODULE), "--script", str(script)],
        cwd=str(ROOT), env=clean_env(GX_FRAMES="90"),
        capture_output=True, text=True, timeout=TIMEOUT)
    log = audit.strip_ansi(result.stdout + result.stderr)
    check("module: explicit load + handshake",
          result.returncode == 0 and "GX_SHELL: entry" in log
          and "MODULE: loaded" in log and "module probe ran" in log,
          f"exit {result.returncode}", failures)

    #a missing explicit module fails the boot loudly (dlopen error logged)
    result = subprocess.run(
        [str(BIN), "--module", str(workdir / "missing_module.so")],
        cwd=str(ROOT), env=clean_env(GX_FRAMES="30"),
        capture_output=True, text=True, timeout=TIMEOUT)
    log = audit.strip_ansi(result.stdout + result.stderr)
    check("module: missing path fails the boot loudly",
          result.returncode != 0 and "MODULE: load" in log
          and "failed" in log,
          f"exit {result.returncode}", failures)

    #--script without a module: warned and ignored, clean exit
    result = subprocess.run(
        [str(BIN), "--script", str(script)],
        cwd=str(ROOT), env=clean_env(GX_MODULE="", GX_FRAMES="30"),
        capture_output=True, text=True, timeout=TIMEOUT)
    log = audit.strip_ansi(result.stdout + result.stderr)
    check("module: --script without a module warns and is ignored",
          result.returncode == 0 and "needs a module" in log,
          f"exit {result.returncode}", failures)


def probe_pack(workdir, failures):
    script = workdir / "shell_pack.as"
    script.write_text(
        "void main()\n"
        "{\n"
        "    Print(\"shell lives\");\n"
        "    AssertTrue(1 + 1 == 2, \"math works\");\n"
        "    AssertEqual(3, 3, \"int equality\");\n"
        "    AssertFloat(0.1f + 0.2f, 0.3f, 0.0001f, \"float close\");\n"
        "    Vec3 v = Vec3_Create(1.0f, 2.0f, 3.0f);\n"
        "    AssertFloat(v.Length(), Sqrt(14.0f), 0.001f, \"vec length\");\n"
        "    ScriptSetInt(\"smoke\", 42);\n"
        "    AssertEqual(ScriptGetInt(\"smoke\", 0), 42, \"state kv\");\n"
        "    Hook(\"smoke_hook\", OnSmoke);\n"
        "    TriggerHook(\"smoke_hook\");\n"
        "    Quit(0);\n"
        "}\n"
        "void OnSmoke()\n"
        "{\n"
        "    AssertTrue(true, \"hook fired\");\n"
        "}\n")
    code, log = run_script(script)
    check("pack: exit 0", code == 0, f"exit {code}", failures)
    check("pack: all asserts pass (6)",
          len(PASS_RE.findall(log)) == 6 and not FAIL_RE.search(log),
          f"{len(PASS_RE.findall(log))} pass lines, fail={bool(FAIL_RE.search(log))}",
          failures)
    check("pack: hook fired", "hook fired" in log, "hook line missing", failures)


def probe_fail(workdir, failures):
    script = workdir / "shell_fail.as"
    script.write_text(
        "void main()\n"
        "{\n"
        "    AssertTrue(false, \"intentional failure\");\n"
        "    AssertEqual(1, 2, \"int mismatch\");\n"
        "}\n")
    code, log = run_script(script)
    check("fail: exit non-zero", code != 0, f"exit {code}", failures)
    check("fail: FAIL lines recorded", len(FAIL_RE.findall(log)) == 2,
          f"{len(FAIL_RE.findall(log))} fail lines", failures)


def probe_sleep(workdir, failures):
    script = workdir / "shell_sleep.as"
    script.write_text(
        "int tick = 0;\n"
        "void main()\n"
        "{\n"
        "    while (tick < 3)\n"
        "    {\n"
        "        Print(\"tick\");\n"
        "        tick = tick + 1;\n"
        "        Sleep(120.0f);\n"
        "    }\n"
        "    Print(\"tocks done\");\n"
        "    Quit(0);\n"
        "}\n")
    code, log = run_script(script)
    ticks = log.count("[Script] tick")
    check("sleep: exit 0", code == 0, f"exit {code}", failures)
    check("sleep: 3 cross-frame ticks then completion",
          ticks == 3 and "tocks done" in log,
          f"{ticks} ticks, done={'tocks done' in log}", failures)


def probe_scene_hooks(workdir, failures):
    script = workdir / "scene_hooks.as"
    script.write_text(
        "void main()\n"
        "{\n"
        "    Hook(\"scene_enter\", OnEnter);\n"
        "    Hook(\"scene_exit\", OnExit);\n"
        "    SwitchScene(SCENE_TITLE);\n"
        "    Sleep(300.0f);\n"
        "    Quit(0);\n"
        "}\n"
        "void OnEnter() { Print(\"scene enter fired\"); }\n"
        "void OnExit()  { Print(\"scene exit fired\"); }\n")
    code, log = run_script(script)
    enter = log.find("scene enter fired")
    exit_at = log.find("scene exit fired")
    check("scene: exit 0", code == 0, f"exit {code}", failures)
    check("scene: exit fires before enter", 0 <= exit_at < enter,
          f"enter@{enter} exit@{exit_at}", failures)


def probe_hot_reload(workdir, failures):
    script = workdir / "hotreload.as"
    script.write_text(
        "void main()\n"
        "{\n"
        "    while (true)\n"
        "    {\n"
        "        Print(\"alive v1\");\n"
        "        Sleep(250.0f);\n"
        "    }\n"
        "}\n")
    log_path = workdir / "hotreload.log"
    with open(log_path, "w") as stream:
        process = subprocess.Popen(
            [str(BIN), "--script", str(script)],
            cwd=str(ROOT), env=clean_env(GX_FRAMES="600"),
            stdout=stream, stderr=subprocess.STDOUT)
        try:
            time.sleep(2.5)
            script.write_text(script.read_text().replace("alive v1", "alive v2"))
            os.utime(script)
            time.sleep(4.0)
        finally:
            try:
                process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)
    log = audit.strip_ansi(log_path.read_text())
    reload_at = log.find("hot-reload")
    v2_at = log.find("alive v2", reload_at if reload_at >= 0 else 0)
    check("reload: change picked up", reload_at >= 0, "no hot-reload line", failures)
    check("reload: script resumes after rebuild", v2_at > reload_at and reload_at >= 0,
          "no 'alive v2' after the reload", failures)


def probe_scan(workdir, failures):
    scanDir = workdir / "scan_src"
    scanDir.mkdir()
    (scanDir / "a.as").write_text('void main() { Print("scan a ran"); }\n')
    (scanDir / "b.as").write_text('void main() { Print("scan b ran"); }\n')
    (scanDir / "ignored.txt").write_text("not a script\n")

    result = subprocess.run(
        [str(BIN)], cwd=str(ROOT),
        env=clean_env(GX_FRAMES="30", GX_SCRIPT_DIR=str(scanDir),
                      GX_SCRIPT_SCAN="1"),
        capture_output=True, text=True, timeout=TIMEOUT)
    log = audit.strip_ansi(result.stdout + result.stderr)
    check("scan: boot dir loads both scripts",
          "scan a ran" in log and "scan b ran" in log and "ignored.txt" not in log,
          "missing boot-scan output", failures)

    result = subprocess.run(
        [str(BIN)], cwd=str(ROOT),
        env=clean_env(GX_FRAMES="30", GX_SCRIPT_DIR=str(scanDir)),
        capture_output=True, text=True, timeout=TIMEOUT)
    log = audit.strip_ansi(result.stdout + result.stderr)
    check("scan: GX_SCRIPT_SCAN=0 opts out",
          "scan a ran" not in log and "scan b ran" not in log,
          "scripts ran despite opt-out", failures)


def probe_mod_scan(workdir, failures):
    modRoot = workdir / "mod_root"
    modScripts = modRoot / "mymod" / "script"
    modScripts.mkdir(parents=True)
    (modScripts / "mod.as").write_text('void main() { Print("mod ran"); }\n')

    result = subprocess.run(
        [str(BIN)], cwd=str(ROOT),
        env=clean_env(GX_FRAMES="30", GX_SCRIPT_MOD_DIR=str(modRoot)),
        capture_output=True, text=True, timeout=TIMEOUT)
    log = audit.strip_ansi(result.stdout + result.stderr)
    check("mod: custom-root scan loads mod script", "mod ran" in log,
          "mod script did not run", failures)


def probe_dom_click(workdir, failures):
    handler = workdir / "dom_handler.as"
    handler.write_text(
        "void OnClick()\n"
        "{\n"
        "    ScriptSetInt(\"onclick_fired\", ScriptGetInt(\"onclick_fired\", 0) + 1);\n"
        "    int target = GUIFindElement(2, \"target\");\n"
        "    AssertTrue(target >= 0, \"callback target found\");\n"
        "    GUIClickElement(2, target);\n"
        "    GUIKey(65);\n"
        "}\n"
        "void OnTarget()\n"
        "{\n"
        "    ScriptSetInt(\"target_fired\", ScriptGetInt(\"target_fired\", 0) + 1);\n"
        "    if (IsKeyPressed(65)) ScriptSetInt(\"key_fired\", ScriptGetInt(\"key_fired\", 0) + 1);\n"
        "}\n")
    script = workdir / "dom_click.as"
    script.write_text(
        "void main()\n"
        "{\n"
        "    int elem = -1;\n"
        "    int tries = 0;\n"
        "    while (elem < 0 && tries < 200)\n"
        "    {\n"
        "        elem = GUIFindElement(2, \"hello\");\n"
        "        tries = tries + 1;\n"
        "        Sleep(16.0f);\n"
        "    }\n"
        "    AssertTrue(elem >= 0, \"markup element found\");\n"
        "    AssertTrue(GUIGetElementText(2, elem) == \"SCRIPT SMOKE\", \"element text\");\n"
        "    ScriptSetInt(\"onclick_fired\", 0);\n"
        "    ScriptSetInt(\"target_fired\", 0);\n"
        "    ScriptSetInt(\"key_fired\", 0);\n"
        "    GUIClickElement(2, elem);\n"
        "    Sleep(300.0f);\n"
        "    AssertEqual(ScriptGetInt(\"onclick_fired\", 0), 1, \"onclick handler ran\");\n"
        "    AssertEqual(ScriptGetInt(\"target_fired\", 0), 1, \"callback click landed\");\n"
        "    AssertEqual(ScriptGetInt(\"key_fired\", 0), 1, \"callback key landed\");\n"
        "    Quit(0);\n"
        "}\n")
    markup = workdir / "dom_markup.json"
    markup.write_text(
        "{\n"
        "  \"name\": \"dom_probe\",\n"
        "  \"description\": \"scripting DOM click probe\",\n"
        "  \"css\": \"\",\n"
        f"  \"script\": \"{handler}\",\n"
        "  \"templateID\": 0,\n"
        "  \"elements\": [\n"
        "    {\n"
        "      \"type\": \"button\",\n"
        "      \"name\": \"hello\",\n"
        "      \"class\": \"\", \"style\": \"\",\n"
        "      \"gx\": 2.8, \"gy\": 3.4, \"gw\": 2.4, \"gh\": 0.5,\n"
        "      \"color\": [50, 40, 80, 180],\n"
        "      \"text\": \"SCRIPT SMOKE\",\n"
        "      \"fontSize\": 0, \"texture\": \"\", \"shader\": \"\",\n"
        "      \"display\": \"block\", \"layer\": 0, \"visible\": true,\n"
        "      \"centerX\": false, \"centerY\": false,\n"
        "      \"onclick\": \"OnClick\",\n"
        "      \"children\": []\n"
        "    },\n"
        "    {\n"
        "      \"type\": \"button\",\n"
        "      \"name\": \"target\",\n"
        "      \"class\": \"\", \"style\": \"\",\n"
        "      \"gx\": 2.8, \"gy\": 4.5, \"gw\": 2.4, \"gh\": 0.5,\n"
        "      \"color\": [40, 80, 60, 180],\n"
        "      \"text\": \"CALLBACK TARGET\",\n"
        "      \"fontSize\": 0, \"texture\": \"\", \"shader\": \"\",\n"
        "      \"display\": \"block\", \"layer\": 0, \"visible\": true,\n"
        "      \"centerX\": false, \"centerY\": false,\n"
        "      \"onclick\": \"OnTarget\",\n"
        "      \"children\": []\n"
        "    }\n"
        "  ]\n"
        "}\n")
    result = subprocess.run(
        [str(BIN), "--script", str(script)],
        cwd=str(ROOT),
        env=clean_env(GX_FRAMES="300", GX_GUI_MARKUP=str(markup),
                      GX_SCRIPT_STATE="0"),
        capture_output=True, text=True, timeout=TIMEOUT)
    log = audit.strip_ansi(result.stdout + result.stderr)
    check("dom: click reaches markup onclick and callback click",
          result.returncode == 0
          and "onclick handler ran (1 == 1)" in log
          and "callback click landed (1 == 1)" in log
          and "callback key landed (1 == 1)" in log,
          f"exit {result.returncode}", failures)


def probe_debugger(workdir, failures):
    scanDir = workdir / "dbg_src"
    scanDir.mkdir()
    (scanDir / "worker.as").write_text(
        "void main()\n"
        "{\n"
        "    while (true)\n"
        "    {\n"
        "        ScriptSetInt(\"worker_step\", ScriptGetInt(\"worker_step\", 0) + 1);\n"
        "        Sleep(50.0f);\n"
        "    }\n"
        "}\n")
    (scanDir / "driver.as").write_text(
        "void main()\n"
        "{\n"
        "    int worker = -1;\n"
        "    int i;\n"
        "    for (i = 0; i < ScriptCount(); i++)\n"
        "    {\n"
        "        string p = ScriptGetPath(i);\n"
        "        if (p.findFirst(\"worker.as\") >= 0) worker = i;\n"
        "    }\n"
        "    AssertTrue(worker >= 0, \"worker found\");\n"
        "    DebugToggleBreakpoint(worker, 5);\n"
        "    DebugToggleBreakpoint(worker, 6);\n"
        "    Sleep(300.0f);\n"
        "    AssertTrue(DebugIsPaused(worker), \"worker paused at breakpoint\");\n"
        "    int line = DebugGetLine(worker);\n"
        "    AssertTrue(line == 5 || line == 6, \"paused on a breakpoint line\");\n"
        "    DebugClearBreakpoints(worker);\n"
        "    DebugContinue(worker);\n"
        "    int before = ScriptGetInt(\"worker_step\", 0);\n"
        "    Sleep(300.0f);\n"
        "    AssertTrue(ScriptGetInt(\"worker_step\", 0) > before, \"worker advanced after continue\");\n"
        "    Quit(0);\n"
        "}\n")
    result = subprocess.run(
        [str(BIN)], cwd=str(ROOT),
        env=clean_env(GX_FRAMES="300", GX_SCRIPT_DIR=str(scanDir),
                      GX_SCRIPT_SCAN="1"),
        capture_output=True, text=True, timeout=TIMEOUT)
    log = audit.strip_ansi(result.stdout + result.stderr)
    check("debugger: breakpoint pauses the worker", result.returncode == 0
          and "worker paused at breakpoint" in log and "paused on a breakpoint line" in log,
          f"exit {result.returncode}", failures)
    check("debugger: continue resumes the worker",
          "worker advanced after continue" in log, "worker did not advance",
          failures)


def probe_state_persistence(workdir, failures):
    statePath = workdir / "state_probe.json"
    saveScript = workdir / "state_save.as"
    saveScript.write_text(
        "void main()\n"
        "{\n"
        "    ScriptSetInt(\"persist_me\", 7);\n"
        "    ScriptSetFloat(\"persist_f\", 2.5f);\n"
        "    ScriptSetString(\"persist_str\", \"hello state\");\n"
        "    Quit(0);\n"
        "}\n")
    checkScript = workdir / "state_check.as"
    checkScript.write_text(
        "void main()\n"
        "{\n"
        "    AssertEqual(ScriptGetInt(\"persist_me\", 0), 7, \"int persisted\");\n"
        "    AssertFloat(ScriptGetFloat(\"persist_f\", 0.0f), 2.5f, 0.001f, \"float persisted\");\n"
        "    AssertTrue(ScriptGetString(\"persist_str\") == \"hello state\", \"string persisted\");\n"
        "    Quit(0);\n"
        "}\n")
    environment = clean_env(GX_FRAMES="60", GX_SCRIPT_STATE=str(statePath))
    first = subprocess.run([str(BIN), "--script", str(saveScript)], cwd=str(ROOT),
                           env=environment, capture_output=True, text=True,
                           timeout=TIMEOUT)
    check("state: save run writes the file", first.returncode == 0 and statePath.is_file(),
          f"exit {first.returncode}, file={statePath.is_file()}", failures)
    second = subprocess.run([str(BIN), "--script", str(checkScript)], cwd=str(ROOT),
                            env=environment, capture_output=True, text=True,
                            timeout=TIMEOUT)
    log = audit.strip_ansi(second.stdout + second.stderr)
    check("state: fresh process reloads all three types",
          second.returncode == 0 and "int persisted" in log
          and "float persisted" in log and "string persisted" in log,
          f"exit {second.returncode}", failures)


def probe_script_panel(workdir, failures):
    result = subprocess.run(
        [str(BIN), "--script-editor"], cwd=str(ROOT),
        env=clean_env(GX_FRAMES="30"),
        capture_output=True, text=True, timeout=TIMEOUT)
    log = audit.strip_ansi(result.stdout + result.stderr)
    check("panel: --script-editor opens and exits clean",
          result.returncode == 0 and "scripting debugger opened" in log,
          f"exit {result.returncode}", failures)


def probe_console_exec(workdir, failures):
    batch = "\n".join([
        "/echo console-alive",
        "/stats",
        "/scripts",
        "/state",
        "/ls resources/script",
    ])
    result = subprocess.run(
        [str(BIN)], cwd=str(ROOT),
        env=clean_env(GX_FRAMES="30", GX_CONSOLE_EXEC=batch),
        capture_output=True, text=True, timeout=TIMEOUT)
    log = audit.strip_ansi(result.stdout + result.stderr)
    markers = ["console-alive", "=== Engine stats ===", "=== Scripts (",
               "=== Script state:", "=== Directory: resources/script"]
    missing = [m for m in markers if m not in log]
    check("console: GX_CONSOLE_EXEC runs built-ins",
          result.returncode == 0 and not missing,
          f"exit {result.returncode}, missing {missing}", failures)


def probe_console_script(workdir, failures):
    statePath = workdir / "console_state.json"
    environment = clean_env(GX_FRAMES="30", GX_SCRIPT_STATE=str(statePath),
                            GX_CONSOLE_EXEC='ScriptSetInt("console_ran", 1)')
    first = subprocess.run([str(BIN)], cwd=str(ROOT), env=environment,
                           capture_output=True, text=True, timeout=TIMEOUT)
    checkScript = workdir / "console_check.as"
    checkScript.write_text(
        "void main()\n"
        "{\n"
        "    AssertEqual(ScriptGetInt(\"console_ran\", 0), 1, \"console one-liner set state\");\n"
        "    Quit(0);\n"
        "}\n")
    second = subprocess.run(
        [str(BIN), "--script", str(checkScript)], cwd=str(ROOT),
        env=clean_env(GX_FRAMES="60", GX_SCRIPT_STATE=str(statePath)),
        capture_output=True, text=True, timeout=TIMEOUT)
    log = audit.strip_ansi(second.stdout + second.stderr)
    check("console: one-liner runs through the script engine",
          first.returncode == 0 and second.returncode == 0
          and "console one-liner set state (1 == 1)" in log,
          f"exit {first.returncode}/{second.returncode}", failures)

    bad = subprocess.run(
        [str(BIN)], cwd=str(ROOT),
        env=clean_env(GX_FRAMES="30", GX_CONSOLE_EXEC="this is not valid;)"),
        capture_output=True, text=True, timeout=TIMEOUT)
    badLog = audit.strip_ansi(bad.stdout + bad.stderr)
    check("console: script errors are reported, not fatal",
          bad.returncode == 0 and "Script error" in badLog,
          f"exit {bad.returncode}", failures)


def probe_console_panel(workdir, failures):
    result = subprocess.run(
        [str(BIN), "--console"], cwd=str(ROOT),
        env=clean_env(GX_FRAMES="30"),
        capture_output=True, text=True, timeout=TIMEOUT)
    log = audit.strip_ansi(result.stdout + result.stderr)
    check("console: --console opens over a scene and exits clean",
          result.returncode == 0 and "ImGui loaded" in log,
          f"exit {result.returncode}", failures)


def probe_tour_apis(workdir, failures):
    script = workdir / "tour_probe.as"
    presetPath = workdir / "bg_probe.json"
    script.write_text(
        "void main()\n"
        "{\n"
        "    Camera_SetPos(Vec3_Create(1.0f, 2.0f, 3.0f));\n"
        "    Camera_SetTarget(Vec3_Create(0.0f, 1.0f, 0.0f));\n"
        "    Camera_SetFov(60.0f);\n"
        "    Vec3 p = Camera_GetPos();\n"
        "    AssertFloat(p.x, 1.0f, 0.001f, \"camera pos\");\n"
        "    AssertFloat(Camera_GetFov(), 60.0f, 0.001f, \"camera fov\");\n"
        "    Camera_Keyframe_Clear();\n"
        "    Camera_Keyframe_Add(0.0f, Vec3_Create(5.0f, 2.0f, 5.0f), Vec3_Create(0.0f, 0.0f, 0.0f), 45.0f);\n"
        "    Camera_Keyframe_Add(0.4f, Vec3_Create(-5.0f, 2.0f, 5.0f), Vec3_Create(0.0f, 0.0f, 0.0f), 45.0f);\n"
        "    Camera_Keyframe_Start();\n"
        "    AssertTrue(Camera_Keyframe_IsRunning(), \"rail running\");\n"
        "    Sleep(700.0f);\n"
        "    AssertTrue(!Camera_Keyframe_IsRunning(), \"rail finished\");\n"
        "    Vec3 endPos = Camera_GetPos();\n"
        "    AssertFloat(endPos.x, -5.0f, 0.05f, \"rail end pos\");\n"
        "    Gfx_Flag_Set(\"bloom\", true);\n"
        "    AssertTrue(Gfx_Flag_Get(\"bloom\"), \"gfx flag round-trip\");\n"
        "    Gfx_Flag_Set(\"bloom\", false);\n"
        "    Gfx_SetFogNear(1.5f);\n"
        "    Gfx_SetFogFar(40.0f);\n"
        "    Gfx_SetFogColor(10, 20, 30, 255);\n"
        "    Gfx_SetSunDir(0.3f, -1.0f, 0.2f);\n"
        "    Gfx_SetSunBrightness(1.2f);\n"
        "    Gfx_SetBloomIntensity(0.7f);\n"
        "    Gfx_SetSSAOStrength(1.1f);\n"
        "    Gfx_SetCascadeCount(3);\n"
        "    int m = Model_Add(\"resources/model/button.glb\");\n"
        "    AssertTrue(m >= 0, \"model added\");\n"
        "    if (m >= 0) {\n"
        "        Model_SetPos(m, Vec3_Create(0.0f, 0.0f, 0.0f));\n"
        "        Model_SetScale(m, Vec3_Create(1.0f, 1.0f, 1.0f));\n"
        "        Model_SetTint(m, 200, 120, 60, 255);\n"
        "        Model_SetPBR(m, 0.5f, 0.25f, 0.3f);\n"
        "        Model_Remove(m);\n"
        "    }\n"
        "    int l = Light_Add();\n"
        "    AssertTrue(l >= 0, \"light added\");\n"
        "    if (l >= 0) {\n"
        "        Light_SetPos(l, Vec3_Create(1.0f, 2.0f, 3.0f));\n"
        "        Light_SetColor(l, 255, 200, 150, 255);\n"
        "        Light_SetBrightness(l, 2.0f);\n"
        "        Light_Remove(l);\n"
        "    }\n"
        "    Sound_Beep(440.0f, 40, 0.2f);\n"
        "    Music_SetVolume(0.5f);\n"
        "    Background_SetScale(2.5f);\n"
        "    AssertFloat(Background_GetScale(), 2.5f, 0.001f, \"bg scale\");\n"
        "    Background_SetRotate(0.75f);\n"
        "    AssertFloat(Background_GetRotate(), 0.75f, 0.001f, \"bg rotate\");\n"
        "    Background_SetMatrixBlend(0.5f);\n"
        "    AssertFloat(Background_GetMatrixBlend(), 0.5f, 0.001f, \"bg matrix blend\");\n"
        "    Background_SetPaletteMode(2);\n"
        "    AssertEqual(Background_GetPaletteMode(), 2, \"bg palette mode\");\n"
        "    Background_SetScaleVel(0.0f);\n"
        "    Background_SetScaleAccel(0.0f);\n"
        "    Background_SetScaleOrigin(0.5f, 0.5f);\n"
        "    Background_SetScaleOriginVel(0.0f, 0.0f);\n"
        "    Background_SetRotateVel(0.0f);\n"
        "    Background_SetRotateAccel(0.0f);\n"
        "    Background_SetRotateOrigin(0.5f, 0.5f);\n"
        "    Background_SetRotateOriginVel(0.0f, 0.0f);\n"
        "    Background_SetTranslate(0.1f, -0.2f);\n"
        "    Background_SetTranslateVel(0.0f, 0.0f);\n"
        "    Background_SetTranslateAccel(0.0f, 0.0f);\n"
        "    Background_SetStretch(1.0f, 1.0f, 1.0f, 1.0f);\n"
        "    Background_SetStretchVel(0.0f, 0.0f, 0.0f, 0.0f);\n"
        "    Background_SetPerspective(0.0f, 0.0f);\n"
        "    Background_SetPerspectiveVel(0.0f, 0.0f);\n"
        "    Background_SetAffine(0.0f, 0.0f);\n"
        "    Background_SetAffineVel(0.0f, 0.0f);\n"
        "    Background_SetMatrixA(1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1);\n"
        "    Background_SetMatrixB(1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1);\n"
        "    Background_SetWarp(0.1f, 0.2f, 0.3f);\n"
        "    Background_SetWarpVel(0.0f, 0.0f, 0.0f);\n"
        "    Background_SetWarpExp(2.0f);\n"
        "    Background_SetWaveAmplitude(1.0f, 2.0f, 3.0f, 4.0f);\n"
        "    Background_SetWaveFrequency(0.1f, 0.2f, 0.3f, 0.4f);\n"
        "    Background_SetWaveSpeed(0.01f, 0.02f, 0.03f, 0.04f);\n"
        "    Background_SetWavePhase(0.0f, 0.0f, 0.0f, 0.0f);\n"
        "    Background_SetWaveRegularwave(0.0f, 0.0f, 0.0f, 0.0f);\n"
        "    Background_SetWaveInterlaced(0.0f, 0.0f, 0.0f, 0.0f);\n"
        "    Background_SetWaveInterlacedMultiplier(1.0f, 1.0f, 1.0f, 1.0f);\n"
        "    Background_SetHdmaAmplitude(0, 0.01f);\n"
        "    Background_SetHdmaFrequency(0, 1.0f);\n"
        "    Background_SetHdmaSpeed(0, 0.1f);\n"
        "    Background_SetHdmaPhase(0, 0.0f);\n"
        "    Background_SetHdmaOffset(0, 0.0f, 0.0f);\n"
        "    Background_SetNoiseMode(BG_NOISE_FRACTAL);\n"
        "    Background_SetNoiseScale(1.0f);\n"
        "    Background_SetNoiseSpeed(0.0f);\n"
        "    Background_SetNoiseOctaves(4);\n"
        "    Background_SetNoiseLacunarity(2.0f);\n"
        "    Background_SetNoiseGain(0.5f);\n"
        "    for (int i = 0; i < 2; i++) {\n"
        "        Background_SetSinusoidAmplitude(i, 0.1f, 0.2f, 0.3f, 0.4f);\n"
        "        Background_SetSinusoidFrequency(i, 0.1f, 0.2f, 0.3f, 0.4f);\n"
        "        Background_SetSinusoidPhase(i, 0.0f, 0.0f, 0.0f, 0.0f);\n"
        "        Background_SetSinusoidSpeed(i, 0.01f, 0.02f, 0.03f, 0.04f);\n"
        "        Background_SetSinusoidRegularwave(i, 0.0f, 0.0f, 0.0f, 0.0f);\n"
        "        Background_SetSinusoidInterlaced(i, 0.0f, 0.0f, 0.0f, 0.0f);\n"
        "        Background_SetSinusoidInterlacedMultiplier(i, 1.0f, 1.0f, 1.0f, 1.0f);\n"
        "        Background_SetSinusoidDcOffset(i, 0.0f, 0.0f, 0.0f, 0.0f);\n"
        "        Background_SetSinusoidLinear(i, 0.0f, 0.0f, 0.0f, 0.0f);\n"
        "        Background_SetSinusoidQuadratic(i, 0.0f, 0.0f, 0.0f, 0.0f);\n"
        "        Background_SetSinusoidExponent(i, 1.0f);\n"
        "        Background_SetSinusoidAttenuation(i, 0.0f);\n"
        "        Background_SetSinusoidCenter(i, 0.5f, 0.5f);\n"
        "    }\n"
        "    Background_SetPaletteSize(256.0f);\n"
        "    Background_SetPaletteAmount(16.0f);\n"
        "    Background_SetPaletteSpeed(0.1f);\n"
        "    Background_SetPaletteFrequency(1.0f);\n"
        "    Background_SetPaletteColor1(0.1f, 0.2f, 0.3f, 1.0f);\n"
        "    Background_SetPaletteColor2(0.4f, 0.5f, 0.6f, 1.0f);\n"
        "    Background_SetPaletteColor(0, 1.0f, 0.0f, 0.0f, 1.0f);\n"
        "    Background_SetPaletteBgBoundary(0.1f);\n"
        "    Background_SetPaletteFgBoundary(0.9f);\n"
        "    Background_SetPaletteBgColor(0.0f, 0.0f, 0.0f, 1.0f);\n"
        "    Background_SetPaletteFgColor(1.0f, 1.0f, 1.0f, 1.0f);\n"
        "    Background_SetPaletteRowCount(16);\n"
        "    Background_SetPaletteBlendMode(0);\n"
        "    Background_SetPaletteColorMath(0);\n"
        "    Background_SetPaletteColorMathMask(1.0f, 1.0f, 1.0f);\n"
        "    Background_SetBoundaryXY(-1.0f, 1.0f, -1.0f, 1.0f);\n"
        "    Background_SetBoundaryZ(0.0f, 10.0f);\n"
        "    Background_SetModulo(1.0f, 1.0f);\n"
        "    Background_SetParamEnable(true);\n"
        "    Background_SetWarpEnable(true);\n"
        "    Background_SetWaveEnable(true);\n"
        "    Background_SetPaletteEnable(true);\n"
        "    Background_SetBoundaryEnable(true);\n"
        "    Background_SetBoundaryXYEnable(true);\n"
        "    Background_SetBoundaryZEnable(true);\n"
        "    Background_SetModuloEnable(false);\n"
        "    Background_SetUseTransformMatrix(false);\n"
        "    Background_SetUseDirectMatrix(false);\n"
        "    Background_SetHdmaEnable(false);\n"
        "    Background_SetBattleProjection(false);\n"
        "    Background_React(BG_REACT_FLASH, 0.5f, 120.0f);\n"
        "    Background_SetTexture(\"resources/texture/texture.png\");\n"
        "    int bgWaited = 0;\n"
        "    while (!Background_IsTextureReady() && bgWaited < 120) {\n"
        "        Sleep(50.0f);\n"
        "        bgWaited++;\n"
        "    }\n"
        "    AssertTrue(Background_IsTextureReady(), \"bg texture ready\");\n"
        "    Background_SavePreset(\"" + str(presetPath) + "\");\n"
        "    Background_Transition(\"" + str(presetPath) + "\", 250.0f, BG_TRANS_LINEAR);\n"
        "    AssertTrue(Background_IsTransitionActive(), \"bg transition active\");\n"
        "    Sleep(600.0f);\n"
        "    AssertTrue(!Background_IsTransitionActive(), \"bg transition done\");\n"
        "    Background_TransitionStop();\n"
        "    Background_LoadDefault();\n"
        "    AssertFloat(Background_GetScale(), 1.0f, 0.001f, \"bg default load\");\n"
        "    Background_LoadPreset(\"" + str(presetPath) + "\");\n"
        "    Background_LoadBuiltIn(BG_PRESET_TITLE);\n"
        "    Quit(0);\n"
        "}\n")
    result = subprocess.run(
        [str(BIN), "--script", str(script)], cwd=str(ROOT),
        env=clean_env(GX_FRAMES="300"),
        capture_output=True, text=True, timeout=TIMEOUT)
    log = audit.strip_ansi(result.stdout + result.stderr)
    check("tour: camera + rail + gfx + models/lights + audio + background",
          result.returncode == 0 and "rail end pos" in log
          and "gfx flag round-trip" in log and "model added" in log
          and "light added" in log and "bg scale" in log
          and "bg transition done" in log and "bg default load" in log,
          f"exit {result.returncode}", failures)


def probe_synth_apis(workdir, failures):
    script = workdir / "synth_probe.as"
    presetPath = workdir / "synth_probe_preset.json"
    script.write_text(
        "void main()\n"
        "{\n"
        "    AssertEqual(Synth_GetVoiceCount(), 8, \"synth voice count\");\n"
        "    AssertTrue(Synth_IsMuted(), \"synth muted for gates\");\n"
        "    Synth_SetMuted(false);\n"
        "    AssertTrue(!Synth_IsMuted(), \"synth mute toggle\");\n"
        "    Synth_SetMuted(true);\n"
        "    Synth_SetDefaultWaveform(SYNTH_WAVE_SQUARE);\n"
        "    Synth_SetDefaultADSR(0.01f, 0.05f, 0.6f, 0.08f);\n"
        "    Synth_SetDefaultFilter(SYNTH_FILTER_LOWPASS, 0.5f, 0.2f);\n"
        "    Synth_SetDefaultLFO(5.0f, 0.1f, SYNTH_WAVE_SINE, SYNTH_LFO_AMP);\n"
        "    Synth_SetDefaultFM(SYNTH_FM_SIMPLE, 2.0f, 0.3f, 1.0f, 0.0f, 0.0f);\n"
        "    Synth_SetDefaultPulseWidth(0.5f);\n"
        "    Synth_SetDefaultPortamento(0.0f);\n"
        "    Synth_SetMasterVolume(0.5f);\n"
        "    Synth_SetDelay(0.2f, 0.3f, 0.2f, 0.5f);\n"
        "    Synth_SetDelayEnable(true);\n"
        "    int v = Synth_NoteOn(440.0f, 0.6f);\n"
        "    AssertTrue(v >= 0, \"synth note on\");\n"
        "    AssertTrue(Synth_VoiceActive(v), \"synth voice active\");\n"
        "    Synth_SetPan(v, -1.0f);\n"
        "    Synth_SetADSR(v, 0.01f, 0.05f, 0.5f, 0.08f);\n"
        "    Synth_SetFilter(v, SYNTH_FILTER_LOWPASS, 0.4f, 0.3f);\n"
        "    Synth_SetLFO(v, SYNTH_LFO_AMP, 5.0f, 0.2f, SYNTH_WAVE_SINE);\n"
        "    Synth_SetFM(v, SYNTH_FM_SIMPLE, 2.0f, 0.4f, 1.0f, 0.0f, 0.0f);\n"
        "    Synth_SetPulseWidth(v, 0.25f);\n"
        "    Synth_SetPortamento(v, 0.05f);\n"
        "    Synth_ApplyDefaultsToActive();\n"
        "    Sleep(300.0f);\n"
        "    bool hadDevice = Synth_IsAttached();\n"
        "    if (hadDevice) {\n"
        "        AssertTrue(Synth_ScopeCount() > 0, \"synth scope fed\");\n"
        "    } else {\n"
        "        Print(\"synth: no audio device, mixer assertions skipped\");\n"
        "    }\n"
        "    Synth_NoteOff(v);\n"
        "    Synth_SetDelayEnable(false);\n"
        "    Synth_AllNotesOff();\n"
        "    Sleep(1700.0f);\n"
        "    if (hadDevice) {\n"
        "        AssertTrue(!Synth_IsAttached(), \"synth mixer detached idle\");\n"
        "    }\n"
        "    Synth_Arp_SetMode(SYNTH_ARP_UP);\n"
        "    Synth_Arp_SetRate(0.05f);\n"
        "    Synth_Arp_SetGate(0.5f);\n"
        "    Synth_Arp_NoteOn(330.0f, 0.5f);\n"
        "    Synth_Arp_NoteOn(440.0f, 0.5f);\n"
        "    Sleep(200.0f);\n"
        "    Synth_Arp_NoteOff(330.0f);\n"
        "    Synth_Arp_AllNotesOff();\n"
        "    Synth_Seq_SetBPM(240.0f);\n"
        "    Synth_Seq_SetLength(0, 4);\n"
        "    Synth_Seq_SetStep(0, 0, 330.0f, 0.5f, 0.9f);\n"
        "    Synth_Seq_SetStep(0, 1, 440.0f, 0.5f, 0.9f);\n"
        "    Synth_Seq_Play();\n"
        "    Sleep(200.0f);\n"
        "    Synth_Seq_Stop();\n"
        "    Synth_SetDefaultFilter(SYNTH_FILTER_HIGHPASS, 0.7f, 0.1f);\n"
        "    AssertTrue(Synth_Patch_SaveToBank(0, \"probe\") == 0, \"synth patch save\");\n"
        "    AssertTrue(Synth_PatchCount() >= 1, \"synth patch count\");\n"
        "    Synth_Patch_LoadFromBank(0, 0);\n"
        "    int v2 = Synth_NoteOnPatch(660.0f, 0.5f, 0);\n"
        "    AssertTrue(v2 >= 0, \"synth patch note\");\n"
        "    AssertFloat(Synth_VoiceFilterCutoff(v2), 0.7f, 0.03f, \"synth patch cutoff applied\");\n"
        "    Synth_AllNotesOff();\n"
        "    Synth_WavetableGenerate(0, SYNTH_WAVE_SAWTOOTH);\n"
        "    Synth_SetWavetableIndex(0);\n"
        "    AssertTrue(Synth_WavetableCount() >= 1, \"synth wavetable loaded\");\n"
        "    AssertEqual(Synth_WavetableSize(0), 2048, \"synth wavetable size\");\n"
        "    AssertFloat(Synth_WavetableSample(0, 1024), 0.5f, 0.02f, \"synth wavetable sample\");\n"
        "    AssertTrue(Synth_WavetableLoad(0, \"resources/audio/wavetable/warm_saw.f32\") == 0, \"synth wavetable file load\");\n"
        "    AssertEqual(Synth_WavetableSize(0), 1024, \"synth wavetable file size\");\n"
        "    float warm128 = Synth_WavetableSample(0, 128);\n"
        "    AssertTrue(Synth_WavetableLoad(0, \"resources/audio/wavetable/organ.f32\") == 0, \"synth wavetable organ load\");\n"
        "    float organ128 = Synth_WavetableSample(0, 128);\n"
        "    AssertTrue(warm128 + 0.05f < organ128 || organ128 + 0.05f < warm128, \"synth wavetable tables differ\");\n"
        "    AssertTrue(Synth_WavetableLoad(0, \"resources/audio/wavetable/missing.f32\") == 1, \"synth wavetable bad path\");\n"
        "    int v3 = Synth_NoteOn(330.0f, 0.5f);\n"
        "    AssertTrue(v3 >= 0, \"synth wavetable note\");\n"
        "    Synth_AllNotesOff();\n"
        "    float scope = Synth_ScopeAt(0);\n"
        "    // preset file round trip: distinctive state, save, mutate, load\n"
        "    Synth_SetDefaultFilter(SYNTH_FILTER_LOWPASS, 0.85f, 0.15f);\n"
        "    Synth_SetMasterVolume(0.33f);\n"
        "    AssertTrue(Synth_Preset_Save(\"" + str(presetPath) + "\") == 0, \"synth preset save\");\n"
        "    Synth_SetDefaultFilter(SYNTH_FILTER_BANDPASS, 0.2f, 0.9f);\n"
        "    Synth_SetMasterVolume(0.9f);\n"
        "    AssertTrue(Synth_Preset_Load(\"" + str(presetPath) + "\") == 0, \"synth preset load\");\n"
        "    AssertFloat(Synth_GetDefaultFilterCutoff(), 0.85f, 0.03f, \"synth preset cutoff restored\");\n"
        "    AssertEqual(Synth_GetDefaultFilterMode(), SYNTH_FILTER_LOWPASS, \"synth preset mode restored\");\n"
        "    AssertFloat(Synth_GetMasterVolume(), 0.33f, 0.03f, \"synth preset volume restored\");\n"
        "    Quit(0);\n"
        "}\n")
    result = subprocess.run(
        [str(BIN), "--script", str(script)], cwd=str(ROOT),
        env=clean_env(GX_FRAMES="400"),
        capture_output=True, text=True, timeout=TIMEOUT)
    log = audit.strip_ansi(result.stdout + result.stderr)
    check("tour: synth notes/arp/sequencer/patch/preset",
          result.returncode == 0 and "synth voice count" in log
          and "synth muted for gates" in log and "synth mute toggle" in log
          and "synth note on" in log and "synth voice active" in log
          and "synth patch note" in log and "synth wavetable note" in log
          and "synth patch cutoff applied" in log
          and "synth wavetable sample" in log
          and "synth wavetable size" in log
          and "synth wavetable file load" in log
          and "synth wavetable file size" in log
          and "synth wavetable tables differ" in log
          and "synth wavetable bad path" in log
          and "synth preset cutoff restored" in log
          and "synth preset mode restored" in log
          and "synth preset volume restored" in log,
          f"exit {result.returncode}", failures)


#ai: OPX/PAD engines — notes, operator/layer edits, mute contract, lazy mixer
#   attach/detach (device-gated like the synth probe) and the preset schema
#   round trip. Both engines are muted by default; the probe asserts that and
#   toggles explicitly.
def probe_opx_pad_apis(workdir, failures):
    script = workdir / "opx_pad_probe.as"
    opxPreset = workdir / "opx_probe_preset.json"
    padPreset = workdir / "pad_probe_preset.json"
    script.write_text(
        "void main()\n"
        "{\n"
        "    AssertEqual(Opx_AlgorithmCount(), 8, \"opx algorithm count\");\n"
        "    AssertTrue(Opx_AlgorithmName(OPX_ALG_EP) == \"EP\", \"opx algorithm name\");\n"
        "    AssertTrue(Opx_IsMuted(), \"opx muted for gates\");\n"
        "    Opx_SetMuted(false);\n"
        "    AssertTrue(!Opx_IsMuted(), \"opx mute toggle\");\n"
        "    Opx_SetMuted(true);\n"
        "    Opx_SetDefaultAlgorithm(OPX_ALG_COMPLEX);\n"
        "    AssertEqual(Opx_GetDefaultAlgorithm(), OPX_ALG_COMPLEX, \"opx algorithm set\");\n"
        "    Opx_SetDefaultOperator(0, 2.0f, 0.4f);\n"
        "    AssertFloat(Opx_GetOperatorRatio(0), 2.0f, 0.01f, \"opx operator ratio\");\n"
        "    Opx_SetDefaultOperatorEnabled(0, true);\n"
        "    AssertTrue(Opx_GetOperatorEnabled(0), \"opx operator enabled\");\n"
        "    Opx_SetDefaultOperatorADSR(0, 0.01f, 0.1f, 0.7f, 0.2f);\n"
        "    Opx_SetDefaultOperatorDetune(0, 10.0f);\n"
        "    Opx_SetDefaultOperatorFeedback(0, 0.3f);\n"
        "    int v = Opx_NoteOn(440.0f, 0.7f, OPX_ALG_EP);\n"
        "    AssertTrue(v >= 0, \"opx note on\");\n"
        "    AssertTrue(Opx_VoiceActive(v), \"opx voice active\");\n"
        "    Opx_SetOperator(v, 1, 3.0f, 0.5f);\n"
        "    Opx_SetOperatorEnabled(v, 1, true);\n"
        "    Opx_SetOperatorADSR(v, 1, 0.01f, 0.1f, 0.8f, 0.05f);\n"
        "    Opx_SetOperatorDetune(v, 1, -5.0f);\n"
        "    Opx_SetOperatorFeedback(v, 1, 0.1f);\n"
        "    Opx_SetPan(v, -0.5f);\n"
        "    Sleep(150.0f);\n"
        "    bool opxDevice = Opx_IsAttached();\n"
        "    if (opxDevice) Print(\"opx: device attach seen\");\n"
        "    Opx_AllNotesOff();\n"
        "    Sleep(1700.0f);\n"
        "    if (opxDevice) AssertTrue(!Opx_IsAttached(), \"opx mixer detached idle\");\n"
        "    Opx_SetDefaultOperator(0, 2.5f, 0.6f);\n"
        "    Opx_SetDefaultAlgorithm(OPX_ALG_CASCADE);\n"
        "    AssertTrue(Opx_Preset_Save(\"" + str(opxPreset) + "\") == 0, \"opx preset save\");\n"
        "    Opx_SetDefaultOperator(0, 1.0f, 0.1f);\n"
        "    Opx_SetDefaultAlgorithm(OPX_ALG_ALL_CARRIER);\n"
        "    AssertTrue(Opx_Preset_Load(\"" + str(opxPreset) + "\") == 0, \"opx preset load\");\n"
        "    AssertFloat(Opx_GetOperatorRatio(0), 2.5f, 0.01f, \"opx preset ratio restored\");\n"
        "    AssertFloat(Opx_GetOperatorLevel(0), 0.6f, 0.01f, \"opx preset level restored\");\n"
        "    AssertEqual(Opx_GetDefaultAlgorithm(), OPX_ALG_CASCADE, \"opx preset algorithm restored\");\n"
        "    AssertTrue(Pad_IsMuted(), \"pad muted for gates\");\n"
        "    Pad_SetMuted(false);\n"
        "    AssertTrue(!Pad_IsMuted(), \"pad mute toggle\");\n"
        "    Pad_SetMuted(true);\n"
        "    AssertEqual(Pad_GetLayerWaveform(1), PAD_WAVE_TRI, \"pad default layer waveform\");\n"
        "    Pad_SetDefaultLayer(1, PAD_WAVE_TRI, 25.0f, 0.6f, -0.5f, 0.2f, 10.0f);\n"
        "    AssertFloat(Pad_GetLayerLevel(1), 0.6f, 0.01f, \"pad layer level\");\n"
        "    AssertFloat(Pad_GetLayerPan(1), -0.5f, 0.01f, \"pad layer pan\");\n"
        "    Pad_SetDefaultADSR(1.0f, 1.5f, 0.8f, 0.05f);\n"
        "    Pad_SetDefaultFilter(PAD_FILTER_LP, 0.08f, 0.2f);\n"
        "    Pad_SetDefaultFilterLFO(0.2f, 0.4f);\n"
        "    Pad_SetChorus(true, 0.6f, 0.6f, 0.5f, 0.25f);\n"
        "    Pad_SetWidth(0.9f);\n"
        "    Pad_SetMasterVolume(0.45f);\n"
        "    int pv = Pad_NoteOn(220.0f, 0.8f);\n"
        "    AssertTrue(pv >= 0, \"pad note on\");\n"
        "    AssertTrue(Pad_VoiceActive(pv), \"pad voice active\");\n"
        "    Pad_SetLayer(pv, 0, PAD_WAVE_SAW, -9.0f, 0.5f, -0.6f, 0.1f, 6.0f);\n"
        "    Pad_SetADSR(pv, 0.5f, 1.0f, 0.8f, 0.05f);\n"
        "    Pad_SetFilter(pv, PAD_FILTER_LP, 0.06f, 0.3f);\n"
        "    Pad_SetFilterLFO(pv, 0.15f, 0.3f);\n"
        "    Pad_SetVoicePan(pv, 0.2f);\n"
        "    Sleep(150.0f);\n"
        "    bool padDevice = Pad_IsAttached();\n"
        "    if (padDevice) Print(\"pad: device attach seen\");\n"
        "    Pad_NoteOff(pv);\n"
        "    Pad_AllNotesOff();\n"
        "    Sleep(1700.0f);\n"
        "    if (padDevice) AssertTrue(!Pad_IsAttached(), \"pad mixer detached idle\");\n"
        "    Pad_SetMasterVolume(0.37f);\n"
        "    Pad_SetWidth(0.75f);\n"
        "    AssertTrue(Pad_Preset_Save(\"" + str(padPreset) + "\") == 0, \"pad preset save\");\n"
        "    Pad_SetMasterVolume(0.9f);\n"
        "    Pad_SetWidth(0.1f);\n"
        "    AssertTrue(Pad_Preset_Load(\"" + str(padPreset) + "\") == 0, \"pad preset load\");\n"
        "    AssertFloat(Pad_GetMasterVolume(), 0.37f, 0.01f, \"pad preset volume restored\");\n"
        "    AssertFloat(Pad_GetWidth(), 0.75f, 0.01f, \"pad preset width restored\");\n"
        "    Audio_SetMasterFilter(true, AUDIO_FILTER_LP, 0.35f, 0.2f);\n"
        "    AssertTrue(Audio_GetMasterFilterEnabled(), \"master filter enabled\");\n"
        "    AssertEqual(Audio_GetMasterFilterMode(), AUDIO_FILTER_LP, \"master filter mode\");\n"
        "    AssertFloat(Audio_GetMasterFilterCutoff(), 0.35f, 0.01f, \"master filter cutoff\");\n"
        "    AssertFloat(Audio_GetMasterFilterResonance(), 0.2f, 0.01f, \"master filter resonance\");\n"
        "    Audio_SetMasterFilter(false, AUDIO_FILTER_LP, 0.8f, 0.0f);\n"
        "    AssertTrue(!Audio_GetMasterFilterEnabled(), \"master filter disabled\");\n"
        "    Quit(0);\n"
        "}\n")
    result = subprocess.run(
        [str(BIN), "--script", str(script)], cwd=str(ROOT),
        env=clean_env(GX_FRAMES="400"),
        capture_output=True, text=True, timeout=TIMEOUT)
    log = audit.strip_ansi(result.stdout + result.stderr)
    check("tour: opx/pad notes/edits/presets",
          result.returncode == 0 and "opx algorithm count" in log
          and "opx algorithm name" in log
          and "opx muted for gates" in log and "opx mute toggle" in log
          and "opx algorithm set" in log and "opx operator ratio" in log
          and "opx operator enabled" in log and "opx note on" in log
          and "opx voice active" in log
          and "opx preset ratio restored" in log
          and "opx preset level restored" in log
          and "opx preset algorithm restored" in log
          and "pad muted for gates" in log and "pad mute toggle" in log
          and "pad default layer waveform" in log and "pad layer level" in log
          and "pad layer pan" in log and "pad note on" in log
          and "pad voice active" in log
          and "pad preset volume restored" in log
          and "pad preset width restored" in log
          and "master filter enabled" in log
          and "master filter mode" in log
          and "master filter cutoff" in log
          and "master filter resonance" in log
          and "master filter disabled" in log,
          f"exit {result.returncode}", failures)


#ai: OPX/PAD demo — the self-test covers the combined script surface (notes,
#   mute, per-voice edits, toggles, algorithm switch, preset round trips);
#   the interactive boot smoke runs one frame-capped session like the synth
#   demo does.
def probe_opx_pad_demo(workdir, failures):
    presetBase = workdir / "opx_pad_demo"
    seed = workdir / "opx_pad_selftest_seed.as"
    seed.write_text(
        "void main()\n"
        "{\n"
        "    ScriptSetInt(\"opx_pad_selftest\", 1);\n"
        "    ScriptSetString(\"opx_pad_preset_path\", \"%s\");\n"
        "    Quit(0);\n"
        "}\n" % presetBase)
    statePath = workdir / "opx_pad_state.json"
    env = clean_env(GX_FRAMES="60", GX_SCRIPT_STATE=str(statePath))
    first = subprocess.run([str(BIN), "--script", str(seed)], cwd=str(ROOT),
                           env=env, capture_output=True, text=True, timeout=TIMEOUT)
    demo = subprocess.run(
        [str(BIN), "--script", "resources/script/audio/opx_pad_demo.as"],
        cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=TIMEOUT)
    log = audit.strip_ansi(demo.stdout + demo.stderr)
    check("opx/pad demo: self-test (notes/edits/mute/toggles/presets)",
          first.returncode == 0 and demo.returncode == 0
          and "opx/pad demo: selftest ok" in log
          and "opx/pad demo: algorithm count" in log
          and "opx/pad demo: opx muted by default" in log
          and "opx/pad demo: pad muted by default" in log
          and "opx/pad demo: mute toggle" in log
          and "opx/pad demo: opx note on" in log
          and "opx/pad demo: opx voice active" in log
          and "opx/pad demo: pad note on" in log
          and "opx/pad demo: pad voice active" in log
          and "opx/pad demo: chorus toggle" in log
          and "opx/pad demo: width toggle" in log
          and "opx/pad demo: algorithm switch" in log
          and "opx/pad demo: opx preset ratio restored" in log
          and "opx/pad demo: opx preset algorithm restored" in log
          and "opx/pad demo: pad preset layer restored" in log
          and "opx/pad demo: pad preset width restored" in log
          and (presetBase.parent / "opx_pad_demo_opx.json").is_file()
          and (presetBase.parent / "opx_pad_demo_pad.json").is_file(),
          f"exit {demo.returncode}", failures)

    play = subprocess.run(
        [str(BIN), "--script", "resources/script/audio/opx_pad_demo.as"],
        cwd=str(ROOT),
        env=clean_env(GX_FRAMES="60",
                      GX_SCRIPT_STATE=str(workdir / "opx_pad_play_state.json")),
        capture_output=True, text=True, timeout=TIMEOUT)
    check("opx/pad demo: interactive boot smoke (frames cap)",
          play.returncode == 0,
          f"exit {play.returncode}", failures)


def probe_opx_bell_demo(workdir, failures):
    presetBase = workdir / "opx_bell_demo"
    seed = workdir / "opx_bell_selftest_seed.as"
    seed.write_text(
        "void main()\n"
        "{\n"
        "    ScriptSetInt(\"opx_bell_selftest\", 1);\n"
        "    ScriptSetString(\"opx_bell_preset_path\", \"%s\");\n"
        "    Quit(0);\n"
        "}\n" % presetBase)
    statePath = workdir / "opx_bell_state.json"
    env = clean_env(GX_FRAMES="60", GX_SCRIPT_STATE=str(statePath))
    first = subprocess.run([str(BIN), "--script", str(seed)], cwd=str(ROOT),
                           env=env, capture_output=True, text=True, timeout=TIMEOUT)
    demo = subprocess.run(
        [str(BIN), "--script", "resources/script/audio/opx_bell_demo.as"],
        cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=TIMEOUT)
    log = audit.strip_ansi(demo.stdout + demo.stderr)
    check("opx/bell demo: self-test (patch/notes/mute/preset round-trip)",
          first.returncode == 0 and demo.returncode == 0
          and "opx/bell demo: selftest ok" in log
          and "opx/bell demo: muted by default" in log
          and "opx/bell demo: mute toggle" in log
          and "opx/bell demo: bell algorithm" in log
          and "opx/bell demo: prime carrier enabled" in log
          and "opx/bell demo: hum carrier enabled" in log
          and "opx/bell demo: hum ratio 0.5" in log
          and "opx/bell demo: note on" in log
          and "opx/bell demo: voice active" in log
          and "opx/bell demo: preset save" in log
          and "opx/bell demo: preset load" in log
          and "opx/bell demo: preset ratio restored" in log
          and (presetBase.parent / "opx_bell_demo_roundtrip.json").is_file(),
          f"exit {demo.returncode}", failures)

    play = subprocess.run(
        [str(BIN), "--script", "resources/script/audio/opx_bell_demo.as"],
        cwd=str(ROOT),
        env=clean_env(GX_FRAMES="60",
                      GX_SCRIPT_STATE=str(workdir / "opx_bell_play_state.json")),
        capture_output=True, text=True, timeout=TIMEOUT)
    check("opx/bell demo: interactive boot smoke (frames cap)",
          play.returncode == 0,
          f"exit {play.returncode}", failures)


def probe_ident_demo(workdir, failures):
    #ai: GX-I291 — non-GFX broadcast ident demo. The self-test exercises the
    #   Background look + texture, TextWriter custom font/charset paths,
    #   Overlay paint list, all three audio engines and a screenshot capture;
    #   the second run is the interactive boot smoke.
    presetPath = workdir / "ident_broadcast_bg.json"
    shotDir = workdir / "ident_shots"
    shotDir.mkdir()
    seed = workdir / "ident_selftest_seed.as"
    seed.write_text(
        "void main()\n"
        "{\n"
        "    ScriptSetInt(\"ident_selftest\", 1);\n"
        "    ScriptSetInt(\"ident_capture\", 1);\n"
        "    ScriptSetString(\"ident_preset_path\", \"%s\");\n"
        "    Quit(0);\n"
        "}\n" % presetPath)
    statePath = workdir / "ident_state.json"
    env = clean_env(GX_FRAMES="600", GX_SCRIPT_STATE=str(statePath),
                    GX_SCREENSHOT_DIR=str(shotDir))
    first = subprocess.run([str(BIN), "--script", str(seed)], cwd=str(ROOT),
                           env=env, capture_output=True, text=True, timeout=TIMEOUT)
    demo = subprocess.run(
        [str(BIN), "--script", "resources/script/demo/ident_broadcast.as"],
        cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=TIMEOUT)
    log = audit.strip_ansi(demo.stdout + demo.stderr)
    markers = [
        "ident demo: default font loaded",
        "ident demo: text measure",
        "ident demo: tagged text measure",
        "ident demo: testcard texture ready",
        "ident demo: background look",
        "ident demo: missing font rejected",
        "ident demo: charset font loaded",
        "ident demo: charset font measure",
        "ident demo: tagged draws queued",
        "ident demo: overlay queued",
        "ident demo: card select",
        "ident demo: card look applied",
        "ident demo: opx bell patch",
        "ident demo: pad cue",
        "ident demo: opx cue",
        "ident demo: synth cue",
        "ident demo: opx muted by default",
        "ident demo: pad muted by default",
        "ident demo: synth muted by default",
        "ident demo: sound toggle",
        "ident demo: sound mute restored",
        "ident demo: backdrop cycle",
        "ident demo: preset scale restored",
        "ident demo: preset mode restored",
        "ident demo: capture requested",
        "ident demo: selftest ok",
    ]
    missing = [m for m in markers if m not in log]
    shots = sorted(shotDir.glob("*.png"))
    check("ident demo: self-test (background/fonts/audio/capture)",
          first.returncode == 0 and demo.returncode == 0
          and not missing and presetPath.is_file()
          and any(p.stat().st_size > 1000 for p in shots),
          f"exit {demo.returncode}, missing={missing}, "
          f"preset={presetPath.is_file()}, shots={len(shots)}", failures)

    play = subprocess.run(
        [str(BIN), "--script", "resources/script/demo/ident_broadcast.as"],
        cwd=str(ROOT),
        env=clean_env(GX_FRAMES="60",
                      GX_SCRIPT_STATE=str(workdir / "ident_play_state.json")),
        capture_output=True, text=True, timeout=TIMEOUT)
    plog = audit.strip_ansi(play.stdout + play.stderr)
    check("ident demo: interactive boot smoke (frames cap)",
          play.returncode == 0 and "failed to add" not in plog
          and "Build() failed" not in plog and "Script error" not in plog,
          f"exit {play.returncode}", failures)


def probe_stage_demo(workdir, failures):
    #ai: GX-I292 — stage compositor demo. Self-test exercises the new
    #   SCENE_RENDERER_STAGE composite, model appearance bindings, embedded
    #   PostProcess chain, post-PP draws and Synth cue; second run is the
    #   interactive boot smoke.
    shotDir = workdir / "stage_shots"
    shotDir.mkdir()
    seed = workdir / "stage_selftest_seed.as"
    seed.write_text(
        "void main()\n"
        "{\n"
        "    ScriptSetInt(\"stage_selftest\", 1);\n"
        "    ScriptSetInt(\"stage_capture\", 1);\n"
        "    Quit(0);\n"
        "}\n")
    statePath = workdir / "stage_state.json"
    env = clean_env(GX_FRAMES="700", GX_SCRIPT_STATE=str(statePath),
                    GX_SCREENSHOT_DIR=str(shotDir))
    first = subprocess.run([str(BIN), "--script", str(seed)], cwd=str(ROOT),
                           env=env, capture_output=True, text=True, timeout=TIMEOUT)
    demo = subprocess.run(
        [str(BIN), "--script", "resources/script/demo/stage_compositor.as"],
        cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=TIMEOUT)
    log = audit.strip_ansi(demo.stdout + demo.stderr)
    markers = [
        "stage demo: testcard texture ready",
        "stage demo: background look",
        "stage demo: stage models added",
        "stage demo: orbit models added",
        "stage demo: stage lights added",
        "stage demo: titlecard stage offstage",
        "stage demo: pp standby on titlecard",
        "stage demo: act select",
        "stage demo: stage visible",
        "stage demo: pp off on stage act",
        "stage demo: pp enabled on lens act",
        "stage demo: pp chain count",
        "stage demo: pp toggle off",
        "stage demo: pp toggle on",
        "stage demo: tagged draws queued",
        "stage demo: overlay queued",
        "stage demo: synth muted by default",
        "stage demo: sound toggle",
        "stage demo: sound mute restored",
        "stage demo: synth cue",
        "stage demo: capture requested",
        "stage demo: selftest ok",
    ]
    missing = [m for m in markers if m not in log]
    shots = sorted(shotDir.glob("*.png"))
    check("stage demo: self-test (compositor/pp/models/audio/capture)",
          first.returncode == 0 and demo.returncode == 0
          and not missing
          and any(p.stat().st_size > 1000 for p in shots),
          f"exit {demo.returncode}, missing={missing}, shots={len(shots)}",
          failures)

    play = subprocess.run(
        [str(BIN), "--script", "resources/script/demo/stage_compositor.as"],
        cwd=str(ROOT),
        env=clean_env(GX_FRAMES="120",
                      GX_SCRIPT_STATE=str(workdir / "stage_play_state.json")),
        capture_output=True, text=True, timeout=TIMEOUT)
    plog = audit.strip_ansi(play.stdout + play.stderr)
    check("stage demo: interactive boot smoke (frames cap)",
          play.returncode == 0 and "failed to add" not in plog
          and "Build() failed" not in plog and "Script error" not in plog,
          f"exit {play.returncode}", failures)


def probe_camera_rail(workdir, failures):
    #opencode: the rail is shell-owned (module-side); this probe covers the
    #   script API persistence + the module-drawn editor open path. The guard
    #   target directory exists so a broken guard would actually write there
    #   and the "not created" assert would catch it.
    guardDir = workdir / "resources" / "tools" / "camera"
    guardDir.mkdir(parents=True, exist_ok=True)
    guardPath = guardDir / "guard.json"
    railPath = workdir / "camera_rail_probe.json"
    script = workdir / "camera_rail_probe.as"
    script.write_text(
        "void main()\n"
        "{\n"
        "    Camera_Keyframe_Clear();\n"
        "    Camera_SetPos(Vec3(1.0f, 2.0f, 3.0f));\n"
        "    Camera_SetTarget(Vec3(0.0f, 0.0f, 0.0f));\n"
        "    Camera_SetFov(60.0f);\n"
        "    Camera_Rail_AddGrab(2.0f);\n"
        "    Camera_SetPos(Vec3(4.0f, 5.0f, 6.0f));\n"
        "    Camera_Rail_AddGrab(3.0f);\n"
        "    AssertEqual(Camera_Rail_Count(), 2, \"rail count after grabs\");\n"
        "    AssertTrue(Camera_Rail_Save(\"" + str(railPath) + "\") == 0, \"rail saved\");\n"
        "    Camera_Keyframe_Clear();\n"
        "    AssertEqual(Camera_Rail_Count(), 0, \"rail cleared\");\n"
        "    AssertTrue(Camera_Rail_Load(\"" + str(railPath) + "\") == 0, \"rail loaded\");\n"
        "    AssertEqual(Camera_Rail_Count(), 2, \"rail count after load\");\n"
        "    AssertTrue(Camera_Rail_Save(\"" + str(guardPath) + "\") == 1, \"shipped preset refused\");\n"
        "    Quit(0);\n"
        "}\n")
    result = subprocess.run(
        [str(BIN), "--script", str(script)], cwd=str(ROOT),
        env=clean_env(GX_FRAMES="300"),
        capture_output=True, text=True, timeout=TIMEOUT)
    log = audit.strip_ansi(result.stdout + result.stderr)
    check("tour: camera rail grab/save/load round trip + guard",
          result.returncode == 0
          and "rail count after grabs" in log
          and "rail saved" in log
          and "rail count after load" in log
          and "shipped preset refused" in log
          and railPath.is_file()
          and "camera_rail" in railPath.read_text()
          and not guardPath.exists(),
          f"exit {result.returncode}", failures)

    #opencode: the editor is a module-drawn panel — the exe opener only sets
    #   the flag the gx_shell tools-draw hook reads.
    result = subprocess.run(
        [str(BIN), "--screenWidth", "1024", "--screenHeight", "768"],
        cwd=str(ROOT), env=clean_env(GX_FRAMES="40", GX_TOOLS_OPEN="rail"),
        capture_output=True, text=True, timeout=TIMEOUT)
    log = audit.strip_ansi(result.stdout + result.stderr)
    check("module: rail editor opens (GX_TOOLS_OPEN=rail)",
          result.returncode == 0 and "Tools: rail editor opened at runtime" in log,
          f"exit {result.returncode}", failures)


def probe_tour_demo(workdir, failures):
    #opencode: the shipped rail tour demo — loads the sample rail, plays it,
    #   exits when the rail finishes (dogfoods Camera_Rail_Load + the rail
    #   editor's format end to end).
    result = subprocess.run(
        [str(BIN), "--script", "resources/script/tour/tour_demo.as"], cwd=str(ROOT),
        env=clean_env(GX_FRAMES="3000"),
        capture_output=True, text=True, timeout=240)
    log = audit.strip_ansi(result.stdout + result.stderr)
    check("tour: rail demo (load/play/finish)",
          result.returncode == 0
          and "tour demo: rail loaded" in log
          and "tour demo: rail keyframes" in log
          and "tour demo: rail finished" in log,
          f"exit {result.returncode}", failures)


def probe_textwriter_apis(workdir, failures):
    script = workdir / "textwriter_probe.as"
    choicesPath = workdir / "tw_choices.txt"
    choicesPath.write_text(
        "intro\n"
        "<choice><option line='3'>Alpha</option><option line='2'>Beta</option></choice>\n"
        "beta target\n"
        "alpha target\n")
    script.write_text(
        "void main()\n"
        "{\n"
        "    SwitchScene(SCENE_RENDERER_TEXTWRITER);\n"
        "    Sleep(250.0f);\n"
        "    AssertTrue(TextWriter_IsLoaded(), \"tw file auto-loaded\");\n"
        "    AssertTrue(TextWriter_GetLineCount() > 0, \"tw line count\");\n"
        "    TextWriter_JumpLine(2);\n"
        "    AssertEqual(TextWriter_GetLine(), 2, \"tw jump line\");\n"
        "    TextWriter_NextLine();\n"
        "    AssertEqual(TextWriter_GetLine(), 3, \"tw next line\");\n"
        "    AssertTrue(TextWriter_GetLineText(0) != \"\", \"tw line text\");\n"
        "    TextWriter_LoadFileTXT(\"" + str(choicesPath) + "\");\n"
        "    AssertTrue(TextWriter_IsLoaded(), \"tw choice file loaded\");\n"
        "    TextWriter_NextLine();\n"
        "    AssertTrue(TextWriter_HasChoices(), \"tw choices present\");\n"
        "    AssertEqual(TextWriter_GetChoiceCount(), 2, \"tw choice count\");\n"
        "    AssertTrue(TextWriter_GetChoiceText(0) == \"Alpha\", \"tw choice text zero\");\n"
        "    AssertEqual(TextWriter_SelectChoice(1), 0, \"tw choice select\");\n"
        "    AssertEqual(TextWriter_GetLine(), 2, \"tw choice jump\");\n"
        "    AssertTrue(!TextWriter_HasChoices(), \"tw choice cleared\");\n"
        "    TextWriter_SetReveal(0.0f);\n"
        "    AssertFloat(TextWriter_GetReveal(), 0.0f, 0.001f, \"tw reveal set\");\n"
        "    TextWriter_SetRevealSpeed(0.5f);\n"
        "    AssertFloat(TextWriter_GetRevealSpeed(), 0.5f, 0.001f, \"tw reveal speed\");\n"
        "    Sleep(250.0f);\n"
        "    AssertTrue(TextWriter_GetReveal() > 0.0f, \"tw reveal advances\");\n"
        "    TextWriter_SetReveal(99999.0f);\n"
        "    AssertTrue(TextWriter_IsRevealComplete(), \"tw reveal complete\");\n"
        "    TextWriter_SetFont(\"resources/font/KenneyMiniSquareMono.ttf\");\n"
        "    AssertTrue(TextWriter_HasFont(), \"tw font loaded\");\n"
        "    AssertTrue(TextWriter_MeasureText(\"Hello\", 32.0f) > 0.0f, \"tw measure text\");\n"
        "    AssertTrue(TextWriter_MeasureTagged(\"<red>Red</> text\", 32.0f) > 0.0f, \"tw measure tagged\");\n"
        "    TextWriter_SetColor(255, 255, 255, 255);\n"
        "    TextWriter_DrawTagged(\"<red>Red</> and <b>bold</>\", 40.0f, 40.0f, 24.0f);\n"
        "    AssertEqual(TextWriter_GetDrawCount(), 1, \"tw draw queued\");\n"
        "    TextWriter_DrawTagged(\"second\", 40.0f, 80.0f, 24.0f);\n"
        "    AssertEqual(TextWriter_GetDrawCount(), 2, \"tw draw count\");\n"
        "    Sleep(150.0f);\n"
        "    TextWriter_ClearDraws();\n"
        "    AssertEqual(TextWriter_GetDrawCount(), 0, \"tw draws cleared\");\n"
        "    TextWriter_ResetFont();\n"
        "    AssertTrue(!TextWriter_HasFont(), \"tw font reset\");\n"
        "    TextWriter_SetFontWithCharset(\"resources/font/EuropeanTeletext.ttf\", \"ABC漢字£\");\n"
        "    AssertTrue(TextWriter_HasFont(), \"tw charset font loaded\");\n"
        "    AssertTrue(TextWriter_MeasureText(\"ABC漢字\", 32.0f) > 0.0f, \"tw charset measure\");\n"
        "    AssertFloat(TextWriter_MeasureTagged(\"<size v='32' />£\", 32.0f), TextWriter_MeasureText(\"£\", 32.0f), 0.001f, \"tw charset tagged width\");\n"
        "    TextWriter_ResetFont();\n"
        "    AssertTrue(!TextWriter_HasFont(), \"tw charset reset\");\n"
        "    TextWriter_SetFont(\"resources/font/definitely_missing.ttf\");\n"
        "    AssertTrue(!TextWriter_HasFont(), \"tw missing font rejected\");\n"
        "    TextWriter_ResetFont();\n"
        "    TextWriter_UnloadFile();\n"
        "    AssertTrue(!TextWriter_IsLoaded(), \"tw file unloaded\");\n"
        "    Quit(0);\n"
        "}\n")
    result = subprocess.run(
        [str(BIN), "--script", str(script)], cwd=str(ROOT),
        env=clean_env(GX_FRAMES="300"),
        capture_output=True, text=True, timeout=TIMEOUT)
    log = audit.strip_ansi(result.stdout + result.stderr)
    check("tour: textwriter file/lines/reveal/fonts/choices/tagged draw",
          result.returncode == 0 and "tw file auto-loaded" in log
          and "tw jump line" in log and "tw reveal advances" in log
          and "tw choices present" in log and "tw choice count" in log
          and "tw choice select" in log and "tw choice jump" in log
          and "tw choice cleared" in log
          and "tw measure tagged" in log and "tw draw queued" in log
          and "tw draws cleared" in log and "tw file unloaded" in log
          and "tw charset font loaded" in log
          and "tw charset measure" in log
          and "tw charset tagged width" in log
          and "tw charset reset" in log
          and "tw missing font rejected" in log,
          f"exit {result.returncode}", failures)


def probe_overlay_apis(workdir, failures):
    script = workdir / "overlay_probe.as"
    script.write_text(
        "void main()\n"
        "{\n"
        "    Overlay_Clear();\n"
        "    AssertEqual(Overlay_Count(), 0, \"overlay empty\");\n"
        "    AssertTrue(Overlay_Width() > 0.0f && Overlay_Height() > 0.0f, \"overlay size\");\n"
        "    AssertTrue(Overlay_TextWidth(\"Hello\", 24.0f) > 0.0f, \"overlay measure\");\n"
        "    Overlay_SetColor(255, 255, 255, 255);\n"
        "    Overlay_Text(40.0f, 30.0f, 24.0f, \"probe\");\n"
        "    Overlay_Rect(40.0f, 80.0f, 120.0f, 40.0f);\n"
        "    Overlay_RectBorder(200.0f, 80.0f, 120.0f, 40.0f);\n"
        "    Overlay_Bar(40.0f, 140.0f, 200.0f, 16.0f, 0.5f);\n"
        "    Overlay_Line(40.0f, 180.0f, 240.0f, 220.0f);\n"
        "    Overlay_Circle(300.0f, 200.0f, 24.0f);\n"
        "    Overlay_Triangle(340.0f, 240.0f, 380.0f, 180.0f, 420.0f, 240.0f);\n"
        "    AssertEqual(Overlay_Count(), 7, \"overlay count\");\n"
        "    Sleep(200.0f);\n"
        "    Overlay_Clear();\n"
        "    AssertEqual(Overlay_Count(), 0, \"overlay cleared\");\n"
        "    Quit(0);\n"
        "}\n")
    result = subprocess.run(
        [str(BIN), "--script", str(script)], cwd=str(ROOT),
        env=clean_env(GX_FRAMES="120"),
        capture_output=True, text=True, timeout=TIMEOUT)
    log = audit.strip_ansi(result.stdout + result.stderr)
    check("tour: overlay paint list (text/rect/bar/shapes)",
          result.returncode == 0 and "overlay size" in log
          and "overlay measure" in log and "overlay count" in log
          and "overlay cleared" in log,
          f"exit {result.returncode}", failures)


def probe_raymarch_apis(workdir, failures):
    script = workdir / "raymarch_probe.as"
    presetPath = workdir / "rm_probe.json"
    script.write_text(
        "void main()\n"
        "{\n"
        "    Raymarch_SetTerrainOffset(1.0f, -2.0f, 3.0f);\n"
        "    Raymarch_SetTerrainScale(1.0f, 1.0f, 1.0f);\n"
        "    Raymarch_SetTerrainSeed(7);\n"
        "    Raymarch_SetTerrainColor(120, 200, 120, 255);\n"
        "    Raymarch_SetTerrainColorSteep(100, 90, 80, 255);\n"
        "    Raymarch_SetTerrainColorBeach(230, 210, 160, 255);\n"
        "    Raymarch_SetTerrainParams(6.0f, 0.002f, 3.0f, 0.0f);\n"
        "    Raymarch_SetWaterOffset(0.0f, -5.0f, 0.0f);\n"
        "    Raymarch_SetWaterScale(1.0f, 1.0f, 1.0f);\n"
        "    Raymarch_SetWaterSpeed(0.1f, 0.0f, 0.05f);\n"
        "    Raymarch_SetWaterColor(40, 90, 160, 255);\n"
        "    Raymarch_SetWaterRipple(1.0f, 0.5f, 0.5f, 0.2f);\n"
        "    Raymarch_SetWaterWhirlpool(0.0f, 0.0f, 0.0f, 0.0f);\n"
        "    Raymarch_SetFogNear(10.0f);\n"
        "    Raymarch_SetFogFar(300.0f);\n"
        "    Raymarch_SetFogColor(200, 210, 230, 255);\n"
        "    Raymarch_SetSunBrightness(1.5f);\n"
        "    Raymarch_SetSunSize(30.0f);\n"
        "    Raymarch_SetSunDir(0.3f, -0.4f, 0.2f);\n"
        "    Raymarch_SetSunColor(255, 240, 200, 255);\n"
        "    Raymarch_SetBounces(2);\n"
        "    Raymarch_SetSteps(64);\n"
        "    Raymarch_SetStepsPerBounce(0);\n"
        "    Raymarch_SetNear(0.1f);\n"
        "    Raymarch_SetFar(400.0f);\n"
        "    Raymarch_SetEpsilon(0.001f);\n"
        "    Raymarch_SetStepMax(4.0f);\n"
        "    Raymarch_SetDistTotal(0.0f);\n"
        "    Raymarch_SetRenderScale(0.75f);\n"
        "    Raymarch_SetFlagTerrain(true);\n"
        "    Raymarch_SetFlagWater(true);\n"
        "    Raymarch_SetFlagFog(true);\n"
        "    Raymarch_SetFlagSky(true);\n"
        "    Raymarch_SetFlagAO(true);\n"
        "    Raymarch_SetFlagObjects(true);\n"
        "    Raymarch_SetFlagLights(true);\n"
        "    Raymarch_SetFlagSunShadows(false);\n"
        "    Raymarch_SetFlagObjectGlow(false);\n"
        "    Raymarch_SetFlagLightShadows(false);\n"
        "    Raymarch_SetFlagLightGlow(false);\n"
        "    Raymarch_SetFlagLightIllumination(true);\n"
        "    Raymarch_SetFlagFrag(false);\n"
        "    Raymarch_SetFlagTerrainGrid(false);\n"
        "    Raymarch_SetFlagSampleSign(false);\n"
        "    Raymarch_SetFlagSampleLastStep(false);\n"
        "    Raymarch_SetFlagProceduralSky(false);\n"
        "    Raymarch_SetFlagClouds(false);\n"
        "    Raymarch_SetFlagProxy(false);\n"
        "    Raymarch_SetFlagVolumetricFog(false);\n"
        "    Raymarch_SetObjectAmount(2);\n"
        "    Raymarch_SetObjectType(0, 1);\n"
        "    Raymarch_SetObjectPos(0, 0.0f, 2.0f, 0.0f);\n"
        "    Raymarch_SetObjectColor(0, 0.8f, 0.3f, 0.2f, 1.0f);\n"
        "    Raymarch_SetObjectParams(0, 1.0f, 0.5f, 0.0f, 0.0f);\n"
        "    Raymarch_SetObjectScale(0, 1.5f, 1.5f, 1.5f);\n"
        "    Raymarch_SetObjectRotate(0, 0.0f, 45.0f, 0.0f);\n"
        "    Raymarch_SetObjectType(1, 2);\n"
        "    Raymarch_RemoveObject(1);\n"
        "    Raymarch_SetLightAmount(1);\n"
        "    Raymarch_SetLightPos(0, 2.0f, 3.0f, -1.0f);\n"
        "    Raymarch_SetLightColor(0, 1.0f, 0.4f, 0.2f, 1.0f);\n"
        "    Raymarch_SetLightBrightness(0, 2.0f);\n"
        "    Raymarch_SetAmbientColor(30, 30, 40, 255);\n"
        "    Raymarch_SetNullColor(0, 0, 0, 0);\n"
        "    Raymarch_SetTime(0.0f);\n"
        "    Raymarch_SetUseInternalTime(true);\n"
        "    Raymarch_SetUseInternalCamera(false);\n"
        "    Raymarch_LoadBuiltIn(RM_PRESET_ISLAND);\n"
        "    Raymarch_LoadBuiltIn(RM_PRESET_WATER);\n"
        "    Raymarch_LoadBuiltIn(RM_PRESET_DESERT);\n"
        "    Raymarch_LoadDefault();\n"
        "    Raymarch_LoadRandom();\n"
        "    Raymarch_SavePreset(\"" + str(presetPath) + "\");\n"
        "    Raymarch_LoadPreset(\"" + str(presetPath) + "\");\n"
        "    AssertTrue(true, \"raymarch api ok\");\n"
        "    Quit(0);\n"
        "}\n")
    result = subprocess.run(
        [str(BIN), "--script", str(script)], cwd=str(ROOT),
        env=clean_env(GX_FRAMES="120"),
        capture_output=True, text=True, timeout=TIMEOUT)
    log = audit.strip_ansi(result.stdout + result.stderr)
    check("tour: raymarch params/flags/objects/presets",
          result.returncode == 0 and "raymarch api ok" in log
          and presetPath.is_file(),
          f"exit {result.returncode}, preset={presetPath.is_file()}", failures)


def probe_pp_apis(workdir, failures):
    script = workdir / "pp_probe.as"
    script.write_text(
        "void main()\n"
        "{\n"
        "    Sleep(250.0f);\n"
        "    PostProcess_SetEnabled(true);\n"
        "    AssertTrue(PostProcess_IsEnabled(), \"pp enabled\");\n"
        "    PostProcess_PushShader(PP_VIGNETTE);\n"
        "    PostProcess_PushShader(PP_PIXELATION);\n"
        "    Sleep(80.0f);\n"
        "    AssertEqual(PostProcess_GetShaderCount(), 2, \"pp chain push\");\n"
        "    PostProcess_MoveShader(1, -1);\n"
        "    PostProcess_ReloadShader(0);\n"
        "    PostProcess_RemoveShader(0);\n"
        "    Sleep(80.0f);\n"
        "    AssertEqual(PostProcess_GetShaderCount(), 1, \"pp chain remove\");\n"
        "    PostProcess_PopShader();\n"
        "    Sleep(80.0f);\n"
        "    AssertEqual(PostProcess_GetShaderCount(), 0, \"pp chain pop\");\n"
        "    PostProcess_ClearShaders();\n"
        "    AssertEqual(PostProcess_GetShaderCount(), 0, \"pp chain clear\");\n"
        "    PostProcess_LoadPreset(PP_PRESET_VIGNETTE);\n"
        "    AssertTrue(true, \"pp preset loaded\");\n"
        "    PostProcess_SetFeedback(true);\n"
        "    PostProcess_SetFeedbackDecay(0.5f);\n"
        "    PostProcess_SetFeedbackBlend(PP_BLEND_ADDITIVE);\n"
        "    PostProcess_SetInject(true);\n"
        "    PostProcess_SetInjectAmount(1);\n"
        "    PostProcess_SetInjectTexture(0, \"resources/texture/gx.png\");\n"
        "    PostProcess_SetInjectCanvas(true);\n"
        "    PostProcess_SetInjectCanvasBlend(PP_BLEND_ALPHA);\n"
        "    PostProcess_SetInjectCanvasTint(255, 255, 255, 255);\n"
        "    PostProcess_ClearInjectTexture(0);\n"
        "    Sleep(200.0f);\n"
        "    PostProcess_Stop();\n"
        "    AssertTrue(!PostProcess_IsEnabled(), \"pp stopped\");\n"
        "    Quit(0);\n"
        "}\n")
    result = subprocess.run(
        [str(BIN), "--script", str(script)], cwd=str(ROOT),
        env=clean_env(GX_FRAMES="200"),
        capture_output=True, text=True, timeout=TIMEOUT)
    log = audit.strip_ansi(result.stdout + result.stderr)
    check("tour: postprocess chain/feedback/inject/presets",
          result.returncode == 0 and "pp enabled" in log
          and "pp chain push" in log and "pp chain clear" in log
          and "pp preset loaded" in log and "pp stopped" in log,
          f"exit {result.returncode}", failures)


def probe_synth_demo(workdir, failures):
    presetPath = workdir / "synth_demo_preset.json"
    seed = workdir / "synth_selftest_seed.as"
    seed.write_text(
        "void main()\n"
        "{\n"
        "    ScriptSetInt(\"synth_selftest\", 1);\n"
        "    ScriptSetString(\"synth_preset_path\", \"%s\");\n"
        "    Quit(0);\n"
        "}\n" % presetPath)
    statePath = workdir / "synth_state.json"
    env = clean_env(GX_FRAMES="60", GX_SCRIPT_STATE=str(statePath))
    first = subprocess.run([str(BIN), "--script", str(seed)], cwd=str(ROOT),
                           env=env, capture_output=True, text=True, timeout=TIMEOUT)
    demo = subprocess.run([str(BIN), "--script", "resources/script/synth/synth.as"],
                          cwd=str(ROOT), env=env, capture_output=True, text=True,
                          timeout=TIMEOUT)
    log = audit.strip_ansi(demo.stdout + demo.stderr)
    check("synth demo: self-test (notes/hit-tests/mute)",
          first.returncode == 0 and demo.returncode == 0
          and "synth demo: selftest ok" in log
          and "synth demo: mute toggle" in log
          and "synth demo: white hit test" in log
          and "synth demo: arp run" in log,
          f"exit {demo.returncode}", failures)
    check("synth demo: wavetable readback + patch/preset round trip",
          demo.returncode == 0
          and "synth demo: wavetable saw mid" in log
          and "synth demo: wavetable waveform active" in log
          and "synth demo: wavetable file loaded" in log
          and "synth demo: wavetable file size" in log
          and "synth demo: file table replaces generated data" in log
          and "synth demo: wavetable bad path reported" in log
          and "synth demo: patch bank round-trip" in log
          and "synth demo: preset cutoff restored" in log
          and "synth demo: preset engine state restored" in log
          and presetPath.is_file(),
          f"exit {demo.returncode}", failures)

    play = subprocess.run([str(BIN), "--script", "resources/script/synth/synth.as"],
                          cwd=str(ROOT),
                          env=clean_env(GX_FRAMES="60",
                                        GX_SCRIPT_STATE=str(workdir / "synth_play_state.json")),
                          capture_output=True, text=True, timeout=TIMEOUT)
    plog = audit.strip_ansi(play.stdout + play.stderr)
    check("synth demo: interactive boot smoke (frames cap)",
          play.returncode == 0 and "failed to add" not in plog
          and "Build() failed" not in plog,
          f"exit {play.returncode}", failures)


def probe_markup_bridge(workdir, failures):
    handler = workdir / "click_handler.as"
    handler.write_text(
        "void OnClick()\n"
        "{\n"
        "    AssertTrue(true, \"onclick fired\");\n"
        "}\n")
    markup = workdir / "script_smoke.json"
    markup.write_text(
        "{\n"
        "  \"name\": \"script_smoke\",\n"
        "  \"description\": \"scripting markup bridge probe\",\n"
        "  \"css\": \"\",\n"
        f"  \"script\": \"{handler}\",\n"
        "  \"templateID\": 0,\n"
        "  \"elements\": [\n"
        "    {\n"
        "      \"type\": \"button\",\n"
        "      \"name\": \"hello\",\n"
        "      \"class\": \"\", \"style\": \"\",\n"
        "      \"gx\": 2.8, \"gy\": 3.4, \"gw\": 2.4, \"gh\": 0.5,\n"
        "      \"color\": [50, 40, 80, 180],\n"
        "      \"text\": \"SCRIPT SMOKE\",\n"
        "      \"fontSize\": 0, \"texture\": \"\", \"shader\": \"\",\n"
        "      \"display\": \"block\", \"layer\": 0, \"visible\": true,\n"
        "      \"centerX\": false, \"centerY\": false,\n"
        "      \"onclick\": \"OnClick\",\n"
        "      \"children\": []\n"
        "    }\n"
        "  ]\n"
        "}\n")
    result = subprocess.run(
        [str(BIN), "--tools", str(markup)],
        cwd=str(ROOT), env=clean_env(GX_FRAMES="30"),
        capture_output=True, text=True, timeout=TIMEOUT)
    log = audit.strip_ansi(result.stdout + result.stderr)
    check("markup: companion script lazy-loaded",
          f"added script '{handler}'" in log,
          "no lazy-load line", failures)


#ai: GX-I338 slice 5 — optional AngelScript agent provider probes over the
#   module build: compile-only load/idempotency, path and script rejection,
#   metadata/forced policy, invalid result, watchdog/Sleep/Yield timeout,
#   Quit/Fail isolation, observe denial, liveness and no settings/state save.
#[ai: idea=GX-I339] asserts loaded-module tools availability metadata.
#[ai: idea=GX-I340] checks command audit records for provider scripts.
#[ai: idea=GX-I341] checks loaded gx_shell module metadata in modules query.
def probe_agent_provider(workdir, failures):
    root = workdir / "provider_root"
    root.mkdir()
    (root / "provider.as").write_text(
        'void main()\n'
        '{\n'
        '    ScriptSetInt("provider_main_ran", 1);\n'
        '}\n'
        '\n'
        'string AgentCmd_echo(const string &in argsJson)\n'
        '{\n'
        '    return argsJson;\n'
        '}\n'
        '\n'
        'string AgentCmd_is_main(const string &in argsJson)\n'
        '{\n'
        '    if (ScriptGetInt("provider_main_ran", 0) != 0)\n'
        '    {\n'
        '        return "true";\n'
        '    }\n'
        '    return "false";\n'
        '}\n'
        '\n'
        'string AgentCmd_bad(const string &in argsJson)\n'
        '{\n'
        '    return "not json";\n'
        '}\n'
        '\n'
        'string AgentCmd_mutate(const string &in argsJson)\n'
        '{\n'
        '    ScriptSetInt("provider_mutated_kv", 42);\n'
        '    return "true";\n'
        '}\n'
        '\n'
        'string AgentCmd_spin(const string &in argsJson)\n'
        '{\n'
        '    int spins = 0;\n'
        '    while (spins >= 0)\n'
        '    {\n'
        '        spins = spins + 1;\n'
        '    }\n'
        '    return "true";\n'
        '}\n'
        '\n'
        'string AgentCmd_sleep(const string &in argsJson)\n'
        '{\n'
        '    Sleep(50.0f);\n'
        '    return "true";\n'
        '}\n'
        '\n'
        'string AgentCmd_yield(const string &in argsJson)\n'
        '{\n'
        '    Yield();\n'
        '    return "true";\n'
        '}\n'
        '\n'
        'string AgentCmd_quit(const string &in argsJson)\n'
        '{\n'
        '    Quit(7);\n'
        '    return "true";\n'
        '}\n'
        '\n'
        'string AgentCmd_fail(const string &in argsJson)\n'
        '{\n'
        '    Fail("provider fail isolation probe");\n'
        '    return "true";\n'
        '}\n')

    outside = workdir / "provider_outside.as"
    outside.write_text(
        'string AgentCmd_outside(const string &in argsJson)\n'
        '{\n'
        '    return "true";\n'
        '}\n')
    symlink_path = root / "link_escape.as"
    symlink_ok = True
    try:
        os.symlink(str(outside), str(symlink_path))
    except (AttributeError, NotImplementedError, OSError):
        symlink_ok = False
    (root / "not_script.txt").write_text(
        'string AgentCmd_wrong_extension(const string &in argsJson)\n'
        '{\n'
        '    return "true";\n'
        '}\n')
    (root / "compile_error.as").write_text(
        'string AgentCmd_broken(const string &in argsJson)\n'
        '{\n'
        '    this is not valid AngelScript;\n'
        '}\n')
    (root / "bad_signature.as").write_text(
        'string AgentCmd_good(const string &in argsJson)\n'
        '{\n'
        '    return "true";\n'
        '}\n'
        'void AgentCmd_wrong(const string &in argsJson)\n'
        '{\n'
        '}\n')
    (root / "no_command.as").write_text(
        'string helper(const string &in argsJson)\n'
        '{\n'
        '    return "true";\n'
        '}\n')
    (root / "dup_echo.as").write_text(
        'string AgentCmd_echo(const string &in argsJson)\n'
        '{\n'
        '    return "true";\n'
        '}\n')
    (root / "reserved_load.as").write_text(
        'string AgentCmd_load(const string &in argsJson)\n'
        '{\n'
        '    return "true";\n'
        '}\n')
    (root / "bad_name.as").write_text(
        'string AgentCmd_Bad(const string &in argsJson)\n'
        '{\n'
        '    return "true";\n'
        '}\n')
    (root / "sub").mkdir()
    (root / "sub" / "provider.as").write_text(
        'string AgentCmd_other(const string &in argsJson)\n'
        '{\n'
        '    return "true";\n'
        '}\n')
    (root / "extra.as").write_text(
        'string AgentCmd_extra(const string &in argsJson)\n'
        '{\n'
        '    return "true";\n'
        '}\n')

    state_path, state_bytes = _provider_state_sentinel(
        workdir, "provider_state.json")
    settings_path, settings_bytes = _provider_settings_seed(
        workdir, "provider_settings.json")

    def provider_env():
        environment = clean_env(
            GX_FIXED_DT="0.0166666667",
            GX_LOG_CONSOLE="0",
            GX_SCRIPT_DIR=str(root),
            GX_SCRIPT_SCAN="0",
            GX_SCRIPT_MOD_DIR=str(workdir / "provider_no_mods"),
            GX_SCRIPT_STATE=str(state_path),
            GX_SETTINGS_PATH=str(settings_path),
        )
        environment.pop("GX_NO_SETTINGS_SAVE", None)
        return environment

    expected_dynamic = [
        "script.bad", "script.echo", "script.fail", "script.is_main",
        "script.mutate", "script.quit", "script.sleep", "script.spin",
        "script.yield",
    ]
    author = None
    observe = None
    try:
        author = AgentProviderChannel(provider_env(), capability="author",
                                      label="author")
        observe = AgentProviderChannel(provider_env(), capability="observe",
                                       label="observe")

        ready = author.ready
        check("provider: author channel ready (module provider)",
              ready.get("type") == "ready"
              and ready.get("schema") == 1
              and ready.get("capability") == "author"
              and ready.get("writable") is True
              and ready.get("transport") == "stdio-jsonl"
              and ready.get("providerAvailable") is True,
              f"ready={ready}", failures)
        observe_ready = observe.ready
        check("provider: observe channel ready (observe grant)",
              observe_ready.get("type") == "ready"
              and observe_ready.get("schema") == 1
              and observe_ready.get("capability") == "observe"
              and observe_ready.get("writable") is False
              and observe_ready.get("transport") == "stdio-jsonl"
              and observe_ready.get("providerAvailable") is True,
              f"ready={observe_ready}", failures)

        response = author.request("settings.set",
                                  {"key": "uiLevel", "value": 1})
        check("provider: clean settings.set changes in-process value",
              response.get("ok") is True
              and response.get("result", {}).get("value") == 1
              and response.get("result", {}).get("dirty") is True,
              f"response={response}", failures)
        response = author.request("settings.values")
        check("provider: clean settings.values reflects settings.set",
              response.get("ok") is True
              and response.get("result", {}).get("uiLevel") == 1,
              f"response={response}", failures)

        response = author.request("capabilities")
        result = response.get("result", {})
        provider = result.get("provider", {})
        limits = result.get("limits", {})
        check("provider: capabilities report available provider",
              response.get("ok") is True
              and provider.get("name") == "script"
              and provider.get("available") is True
              and provider.get("commands") == []
              and provider.get("maxCommands") == 16
              and provider.get("maxScripts") == 8
              and provider.get("maxResultBytes") == 32768,
              f"capabilities={response}", failures)
        check("provider: limits expose provider bounds",
              limits.get("max_provider_commands") == 16
              and limits.get("max_provider_scripts") == 8
              and limits.get("max_provider_result_bytes") == 32768,
              f"limits={limits}", failures)
        available_cmds = result.get("commands", [])
        check("provider: capabilities list script.load initially",
              "script.load" in available_cmds
              and not any(name.startswith("script.")
                          and name != "script.load"
                          for name in available_cmds),
              f"commands={available_cmds}", failures)

        response = author.request("tools")
        tool_entries = {entry.get("id"): entry
                        for entry in (response.get("result") or [])}
        check("provider: tools availability reflects loaded gx_shell",
              response.get("ok") is True
              and tool_entries.get("rail", {}).get("available") is True
              and tool_entries.get("script", {}).get("available") is True
              and tool_entries.get("editor", {}).get("available") is True,
              f"tools={tool_entries}", failures)

        response = author.request("modules")
        modules_result = response.get("result") or {}
        module_entries = modules_result.get("modules") or []
        shell_modules = [entry for entry in module_entries
                         if entry.get("name") == MODULE.name]
        check("provider: modules reports loaded gx_shell capabilities",
              response.get("ok") is True
              and modules_result.get("loaded", 0) >= 1
              and modules_result.get("max") == 8
              and len(module_entries) == modules_result.get("loaded")
              and modules_result.get("toolsAvailable") is True
              and modules_result.get("providerAvailable") is True
              and len(shell_modules) == 1
              and shell_modules[0].get("index", -1) >= 0
              and all(shell_modules[0].get(key) is True
                      for key in ("update", "draw", "sceneEnter",
                                  "sceneExit", "shutdown", "exitCode",
                                  "markupClick", "markupEnsure",
                                  "toolsDraw", "overlayOpen", "overlayDraw",
                                  "agentProvider"))
              and all("/" not in (entry.get("name") or "")
                      and "\\" not in (entry.get("name") or "")
                      for entry in module_entries),
              f"modules={response}", failures)

        response = author.request("commands")
        entries = response.get("result") or []
        by_name = {entry.get("name"): entry for entry in entries}
        load_desc = by_name.get("script.load", {})
        check("provider: commands script.load forced descriptor",
              response.get("ok") is True
              and load_desc.get("requiresRuntime") is True
              and load_desc.get("channelOnly") is True
              and load_desc.get("readOnly") is False
              and load_desc.get("requiredCapability") == "author"
              and load_desc.get("provider") == "script"
              and load_desc.get("available") is True,
              f"script.load={load_desc}", failures)
        hello_desc = by_name.get("hello", {})
        check("provider: commands builtin provider metadata",
              hello_desc.get("provider") == "builtin"
              and hello_desc.get("available") is True
              and all(entry.get("provider") in ("builtin", "script")
                      and isinstance(entry.get("available"), bool)
                      for entry in entries),
              f"hello={hello_desc}", failures)
        check("provider: no dynamic commands before load",
              all((entry.get("name") or "") == "script.load"
                  or not (entry.get("name") or "").startswith("script.")
                  for entry in entries),
              f"names={[entry.get('name') for entry in entries]}",
              failures)
        _provider_error_check(
            author, failures,
            "provider: dynamic command unknown before load",
            "script.echo", {}, "unknown_command")
        _provider_error_check(
            observe, failures, "provider: observe script.load denied",
            "script.load", {"path": "provider.as"}, "capability_denied")
        response = observe.request("script.echo", {})
        check("provider: observe dynamic script namespace denied",
              response.get("type") == "response"
              and response.get("ok") is False
              and response.get("error", {}).get("code")
                  == "capability_denied",
              f"response={response}", failures)

        response = author.request("script.load", {"path": "provider.as"})
        result = response.get("result", {})
        check("provider: script.load succeeds (loaded, not duplicate)",
              response.get("ok") is True
              and result.get("loaded") is True
              and result.get("alreadyLoaded") is False
              and result.get("path") == "provider.as"
              and result.get("provider") == "script",
              f"response={response}", failures)
        response = author.request("audit.recent")
        audit_entries = (response.get("result") or {}).get("entries") or []
        load_audit = [entry for entry in audit_entries
                      if entry.get("command") == "script.load"]
        check("provider: audit records script.load provider entry",
              response.get("ok") is True
              and bool(load_audit)
              and load_audit[-1].get("provider") == "script"
              and load_audit[-1].get("readOnly") is False
              and load_audit[-1].get("capability") == "author"
              and load_audit[-1].get("ok") is True
              and load_audit[-1].get("error") == "",
              f"audit={response}", failures)
        time.sleep(0.15)
        response = author.request("script.is_main", {})
        check("provider: main() did not run on load",
              response.get("ok") is True
              and response.get("result") is False,
              f"response={response}", failures)
        response = author.request("script.load", {"path": "provider.as"})
        result = response.get("result", {})
        check("provider: duplicate script.load is idempotent",
              response.get("ok") is True
              and result.get("loaded") is True
              and result.get("alreadyLoaded") is True
              and result.get("path") == "provider.as"
              and result.get("provider") == "script",
              f"response={response}", failures)
        echo_args = {"value": 7, "name": "x"}
        response = author.request("script.echo", echo_args)
        check("provider: echo returns args object",
              response.get("ok") is True
              and response.get("result") == echo_args,
              f"response={response}", failures)
        response = author.request("audit.recent")
        audit_entries = (response.get("result") or {}).get("entries") or []
        echo_audit = [entry for entry in audit_entries
                      if entry.get("command") == "script.echo"]
        check("provider: audit records dynamic script command",
              response.get("ok") is True
              and bool(echo_audit)
              and echo_audit[-1].get("provider") == "script"
              and echo_audit[-1].get("readOnly") is False
              and echo_audit[-1].get("ok") is True,
              f"audit={response}", failures)
        response = author.request("script.echo")
        check("provider: echo omitted args reaches script as {}",
              response.get("ok") is True
              and response.get("result") == {},
              f"response={response}", failures)
        response = author.request("script.mutate", {})
        check("provider: script KV mutation succeeds",
              response.get("ok") is True
              and response.get("result") is True,
              f"response={response}", failures)

        response = author.request("commands")
        entries = response.get("result") or []
        dynamic_entries = [
            entry for entry in entries
            if (entry.get("name") or "").startswith("script.")
            and entry.get("name") != "script.load"
        ]
        dynamic_names = [entry.get("name") for entry in dynamic_entries]
        check("provider: dynamic descriptors sorted and appended",
              dynamic_names == expected_dynamic
              and [entry.get("name")
                   for entry in entries[-len(expected_dynamic):]]
                  == expected_dynamic,
              f"dynamic={dynamic_names}", failures)
        check("provider: dynamic descriptors force author channel policy",
              all(entry.get("requiresRuntime") is True
                  and entry.get("channelOnly") is True
                  and entry.get("readOnly") is False
                  and entry.get("requiredCapability") == "author"
                  and entry.get("provider") == "script"
                  and entry.get("available") is True
                  and isinstance(entry.get("description"), str)
                  and entry.get("description") != ""
                  for entry in dynamic_entries),
              f"dynamic={dynamic_entries}", failures)
        by_name = {entry.get("name"): entry for entry in entries}
        load_desc = by_name.get("script.load", {})
        check("provider: script.load available descriptor after load",
              load_desc.get("available") is True
              and load_desc.get("provider") == "script"
              and load_desc.get("requiresRuntime") is True
              and load_desc.get("channelOnly") is True
              and load_desc.get("readOnly") is False
              and load_desc.get("requiredCapability") == "author",
              f"script.load={load_desc}", failures)
        response = author.request("capabilities")
        result = response.get("result", {})
        provider = result.get("provider", {})
        limits = result.get("limits", {})
        available_cmds = result.get("commands", [])
        check("provider: capabilities provider commands after load",
              response.get("ok") is True
              and provider.get("name") == "script"
              and provider.get("available") is True
              and provider.get("commands") == expected_dynamic
              and provider.get("maxCommands") == 16
              and provider.get("maxScripts") == 8
              and provider.get("maxResultBytes") == 32768
              and limits.get("max_provider_commands") == 16
              and limits.get("max_provider_scripts") == 8
              and limits.get("max_provider_result_bytes") == 32768,
              f"provider={provider} limits={limits}", failures)
        check("provider: capabilities include script.load + dynamic names",
              "script.load" in available_cmds
              and all(name in available_cmds for name in expected_dynamic)
              and len(available_cmds) == len(set(available_cmds)),
              f"commands={available_cmds}", failures)

        _provider_error_check(
            author, failures, "provider: script.load missing args rejected",
            "script.load", None, "invalid_argument")
        _provider_error_check(
            author, failures, "provider: script.load empty path rejected",
            "script.load", {"path": ""}, "invalid_argument")
        _provider_error_check(
            author, failures, "provider: script.load non-string path rejected",
            "script.load", {"path": 7}, "invalid_argument")
        _provider_error_check(
            author, failures, "provider: script.load traversal rejected",
            "script.load", {"path": "../provider_outside.as"},
            "invalid_argument")
        _provider_error_check(
            author, failures, "provider: script.load absolute path rejected",
            "script.load", {"path": str(root / "provider.as")},
            "invalid_argument")
        _provider_error_check(
            author, failures, "provider: script.load scheme rejected",
            "script.load", {"path": "file://provider.as"},
            "invalid_argument")
        if symlink_ok:
            _provider_error_check(
                author, failures,
                "provider: script.load symlink escape rejected",
                "script.load", {"path": "link_escape.as"},
                "invalid_argument")
        _provider_error_check(
            author, failures, "provider: script.load wrong extension rejected",
            "script.load", {"path": "not_script.txt"}, "invalid_argument")
        _provider_error_check(
            author, failures, "provider: script.load missing file rejected",
            "script.load", {"path": "missing.as"}, "invalid_file")
        _provider_error_check(
            author, failures, "provider: script.load compile failure rejected",
            "script.load", {"path": "compile_error.as"}, "provider_error")
        _provider_error_check(
            author, failures,
            "provider: script.load invalid signature rejected",
            "script.load", {"path": "bad_signature.as"}, "provider_error")
        _provider_error_check(
            author, failures, "provider: script.load no command rejected",
            "script.load", {"path": "no_command.as"}, "provider_error")
        _provider_error_check(
            author, failures,
            "provider: script.load duplicate command rejected",
            "script.load", {"path": "dup_echo.as"}, "provider_error")
        _provider_error_check(
            author, failures, "provider: script.load reserved load rejected",
            "script.load", {"path": "reserved_load.as"}, "provider_error")
        _provider_error_check(
            author, failures, "provider: script.load invalid suffix rejected",
            "script.load", {"path": "bad_name.as"}, "provider_error")
        _provider_error_check(
            author, failures,
            "provider: script.load basename collision rejected",
            "script.load", {"path": "sub/provider.as"}, "provider_error")

        response = author.request("script.echo", {"after": "rejections"})
        check("provider: echo works after rejected loads",
              response.get("ok") is True
              and response.get("result") == {"after": "rejections"},
              f"response={response}", failures)
        response = author.request("commands")
        names = [entry.get("name")
                 for entry in (response.get("result") or [])]
        dynamic_names = [name for name in names
                         if (name or "").startswith("script.")
                         and name != "script.load"]
        check("provider: rejected loads add no commands",
              dynamic_names == expected_dynamic,
              f"dynamic={dynamic_names}", failures)

        response = author.request("script.load", {"path": "extra.as"})
        result = response.get("result", {})
        check("provider: valid second script loads after rejections",
              response.get("ok") is True
              and result.get("loaded") is True
              and result.get("alreadyLoaded") is False
              and result.get("path") == "extra.as"
              and result.get("provider") == "script",
              f"response={response}", failures)
        response = author.request("script.extra", {})
        check("provider: second script command invocable",
              response.get("ok") is True
              and response.get("result") is True,
              f"response={response}", failures)
        expected_with_extra = sorted(expected_dynamic + ["script.extra"])
        response = author.request("commands")
        names = [entry.get("name")
                 for entry in (response.get("result") or [])]
        dynamic_names = [name for name in names
                         if (name or "").startswith("script.")
                         and name != "script.load"]
        check("provider: second script extends sorted command catalog",
              dynamic_names == expected_with_extra,
              f"dynamic={dynamic_names}", failures)
        capabilities = author.request("capabilities").get("result", {})
        check("provider: capabilities include second script command",
              capabilities.get("provider", {}).get("commands")
                  == expected_with_extra
              and all(name in capabilities.get("commands", [])
                      for name in expected_with_extra),
              f"provider={capabilities.get('provider')}", failures)

        response = author.request("script.bad", {})
        error = response.get("error", {})
        check("provider: invalid JSON result returns invalid_result",
              response.get("ok") is False
              and error.get("code") == "invalid_result",
              f"response={response}", failures)
        check("provider: invalid_result detail sanitized",
              isinstance(error.get("message"), str)
              and len(error.get("message", "")) <= 512
              and str(root) not in error.get("message", ""),
              f"error={error}", failures)
        response = author.request("script.echo", {"after": "bad"})
        check("provider: echo works after invalid_result",
              response.get("ok") is True
              and response.get("result") == {"after": "bad"},
              f"response={response}", failures)

        start = time.monotonic()
        response = author.request("script.spin", {}, timeout=15)
        elapsed = time.monotonic() - start
        check("provider: infinite loop returns provider_timeout promptly",
              response.get("ok") is False
              and response.get("error", {}).get("code")
                  == "provider_timeout"
              and elapsed < 8.0,
              f"elapsed={elapsed:.2f}s response={response}", failures)
        response = author.request("script.echo", {"after": "spin"})
        check("provider: engine responsive after watchdog timeout",
              response.get("ok") is True
              and response.get("result") == {"after": "spin"},
              f"response={response}", failures)

        for suffix in ("sleep", "yield"):
            start = time.monotonic()
            response = author.request(f"script.{suffix}", {}, timeout=15)
            elapsed = time.monotonic() - start
            check(f"provider: {suffix} handler returns provider_timeout",
                  response.get("ok") is False
                  and response.get("error", {}).get("code")
                      == "provider_timeout"
                  and elapsed < 8.0,
                  f"elapsed={elapsed:.2f}s response={response}", failures)
        response = author.request("script.echo", {"after": "suspend"})
        check("provider: echo works after Sleep/Yield timeouts",
              response.get("ok") is True
              and response.get("result") == {"after": "suspend"},
              f"response={response}", failures)

        for suffix in ("quit", "fail"):
            response = author.request(f"script.{suffix}", {}, timeout=15)
            check(f"provider: {suffix} handler isolated from process",
                  response.get("ok") is True
                  and response.get("result") is True,
                  f"response={response}", failures)
            state_response = author.request("state")
            scene = state_response.get("result", {}).get("scene", {})
            check(f"provider: engine alive after script.{suffix}",
                  state_response.get("ok") is True
                  and isinstance(scene, dict)
                  and isinstance(scene.get("index"), int),
                  f"state={state_response}", failures)
            observe_response = observe.request("hello")
            check(f"provider: other client alive after script.{suffix}",
                  observe_response.get("ok") is True
                  and observe_response.get("result", {}).get("protocol")
                      == "gX-agent",
                  f"hello={observe_response}", failures)
        response = author.request("script.is_main", {})
        check("provider: main() still did not run after invocations",
              response.get("ok") is True
              and response.get("result") is False,
              f"response={response}", failures)

        response, returncode = author.shutdown()
        check("provider: author shutdown response and exit 0",
              response.get("ok") is True
              and response.get("result", {}).get("shutdown") is True
              and returncode == 0,
              f"rc={returncode} response={response}", failures)
        check("provider: script state sentinel unchanged after author exit",
              state_path.read_bytes() == state_bytes,
              f"state={state_path.read_bytes()[:80]!r}", failures)
        observe_response = observe.request("hello")
        check("provider: observe client survives author exit",
              observe_response.get("ok") is True
              and observe_response.get("result", {}).get("protocol")
                  == "gX-agent",
              f"hello={observe_response}", failures)
        response, returncode = observe.shutdown()
        check("provider: observe shutdown response and exit 0",
              response.get("ok") is True
              and response.get("result", {}).get("shutdown") is True
              and returncode == 0,
              f"rc={returncode} response={response}", failures)
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        check("provider: live channel probe aborted", False, str(error),
              failures)
    finally:
        if author is not None:
            author.close()
        if observe is not None:
            observe.close()

    check("provider: settings file unchanged on agent unload",
          settings_path.read_bytes() == settings_bytes,
          "agent mode persisted settings", failures)
    check("provider: script state sentinel unchanged on agent unload",
          state_path.read_bytes() == state_bytes,
          "agent mode persisted script state", failures)

    try:
        query_out = workdir / "provider_query.jsonl"
        query_run = subprocess.run([
            str(BIN), "--gfx", "--agent-query", "script.load",
            "--agent-capability", "author", "--agent-out", str(query_out),
            "--logLevel", "none",
        ], cwd=str(ROOT), env=provider_env(), text=True, capture_output=True,
            timeout=60)
        query_docs = [json.loads(line) for line in
                      query_out.read_text(encoding="utf-8").splitlines()
                      if line.strip()] if query_out.is_file() else []
        check("provider: author query script.load stays channel_required",
              query_run.returncode != 0 and len(query_docs) == 1
              and query_docs[0].get("ok") is False
              and query_docs[0].get("error", {}).get("code")
                  == "channel_required",
              f"rc={query_run.returncode} docs={query_docs}", failures)

        batch = workdir / "provider_batch.json"
        batch.write_text(json.dumps({
            "schema": 1,
            "commands": [{
                "id": "load", "command": "script.load",
                "args": {"path": "provider.as"},
            }],
        }), encoding="utf-8")
        file_out = workdir / "provider_file.jsonl"
        file_run = subprocess.run([
            str(BIN), "--gfx", "--agent-file", str(batch),
            "--agent-capability", "author", "--agent-out", str(file_out),
            "--logLevel", "none",
        ], cwd=str(ROOT), env=provider_env(), text=True, capture_output=True,
            timeout=60)
        file_docs = [json.loads(line) for line in
                     file_out.read_text(encoding="utf-8").splitlines()
                     if line.strip()] if file_out.is_file() else []
        check("provider: author file script.load stays channel_required",
              file_run.returncode != 0 and len(file_docs) == 1
              and file_docs[0].get("ok") is False
              and file_docs[0].get("error", {}).get("code")
                  == "channel_required",
              f"rc={file_run.returncode} docs={file_docs}", failures)
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        check("provider: query/file restriction probe aborted", False,
              str(error), failures)


def probe_agent_provider_explicit_state(workdir, failures):
    #ai: GX-I338 slice 5 audit fixes — explicit ScriptSaveState() still writes
    #   the KV file in agent mode even though unload auto-save is skipped.
    root = workdir / "provider_save_root"
    root.mkdir()
    (root / "save.as").write_text(
        'string AgentCmd_save(const string &in argsJson)\n'
        '{\n'
        '    ScriptSetInt("provider_explicit_saved", 42);\n'
        '    ScriptSaveState();\n'
        '    return "true";\n'
        '}\n')
    state_path = workdir / "provider_explicit_state.json"
    settings_path, settings_bytes = _provider_settings_seed(
        workdir, "provider_explicit_settings.json")
    environment = _provider_env(workdir, root, state_path, settings_path)
    channel = None
    try:
        channel = AgentProviderChannel(environment, capability="author",
                                       label="save")
        _provider_load_ok(channel, failures,
                          "provider save: load explicit-save script",
                          "save.as")
        response = channel.request("script.save", {})
        check("provider save: explicit ScriptSaveState command succeeds",
              response.get("ok") is True
              and response.get("result") is True,
              f"response={response}", failures)
        _provider_shutdown(channel, failures,
                           "provider save: shutdown response and exit 0")
        saved = None
        if state_path.is_file():
            try:
                saved = json.loads(state_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                saved = None
        entry = None
        if isinstance(saved, list):
            entry = next(
                (item for item in saved
                 if isinstance(item, dict)
                 and item.get("name") == "provider_explicit_saved"),
                None)
        check("provider save: explicit ScriptSaveState writes KV file",
              isinstance(entry, dict)
              and entry.get("type") == "i"
              and entry.get("value") == 42,
              f"state={saved}", failures)
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        check("provider save: live session aborted", False, str(error),
              failures)
    finally:
        if channel is not None:
            channel.close()
    _provider_assert_untouched(
        failures, "provider save: clean settings seed unchanged",
        settings_path, settings_bytes)


def probe_agent_provider_global_init(workdir, failures):
    #ai: GX-I338 slice 5 audit fixes — compile-only provider compilation defers
    #   global initializers; rejected loads never run them, first invoke runs
    #   them lazily under watchdog/state isolation.
    root = workdir / "provider_global_root"
    root.mkdir()
    (root / "observer.as").write_text(
        'string AgentCmd_flags(const string &in argsJson)\n'
        '{\n'
        '    int quitFlag = ScriptGetInt("provider_global_init_quit", 0);\n'
        '    int badFlag = ScriptGetInt("provider_global_bad_init", 0);\n'
        '    if (quitFlag != 0 && badFlag != 0)\n'
        '    {\n'
        '        return "\\"both\\"";\n'
        '    }\n'
        '    if (quitFlag != 0)\n'
        '    {\n'
        '        return "\\"quit\\"";\n'
        '    }\n'
        '    if (badFlag != 0)\n'
        '    {\n'
        '        return "\\"bad\\"";\n'
        '    }\n'
        '    return "\\"none\\"";\n'
        '}\n')
    (root / "global_effect.as").write_text(
        'int ProviderGlobalEffectInit()\n'
        '{\n'
        '    ScriptSetInt("provider_global_init_quit", 1);\n'
        '    Quit(7);\n'
        '    return 1;\n'
        '}\n'
        'int gProviderGlobalEffectInit = ProviderGlobalEffectInit();\n'
        '\n'
        'string AgentCmd_probe(const string &in argsJson)\n'
        '{\n'
        '    return "true";\n'
        '}\n')
    (root / "global_bad.as").write_text(
        'int ProviderGlobalBadInit()\n'
        '{\n'
        '    ScriptSetInt("provider_global_bad_init", 1);\n'
        '    Quit(7);\n'
        '    return 1;\n'
        '}\n'
        'int gProviderGlobalBadInit = ProviderGlobalBadInit();\n'
        '\n'
        'void AgentCmd_wrong(const string &in argsJson)\n'
        '{\n'
        '}\n')
    (root / "global_spin.as").write_text(
        'int ProviderGlobalSpinInit()\n'
        '{\n'
        '    int spins = 0;\n'
        '    while (spins >= 0)\n'
        '    {\n'
        '        spins = spins + 1;\n'
        '    }\n'
        '    return 1;\n'
        '}\n'
        'int gProviderGlobalSpinInit = ProviderGlobalSpinInit();\n'
        '\n'
        'string AgentCmd_spin(const string &in argsJson)\n'
        '{\n'
        '    return "true";\n'
        '}\n')
    channel = None
    try:
        (channel, _environment, state_path, state_bytes,
         settings_path, settings_bytes) = _open_provider_channel(
            workdir, root, "author", "global")
        _provider_load_ok(channel, failures,
                          "provider global: load observer script",
                          "observer.as")
        response = channel.request("script.flags", {})
        check("provider global: flags start clear",
              response.get("ok") is True
              and response.get("result") == "none",
              f"response={response}", failures)

        _provider_error_check(
            channel, failures,
            "provider global: rejected script does not run initializer",
            "script.load", {"path": "global_bad.as"}, "provider_error")
        response = channel.request("script.flags", {})
        check("provider global: rejected initializer left no side effect",
              response.get("ok") is True
              and response.get("result") == "none",
              f"response={response}", failures)
        _provider_state_ok(channel, failures,
                           "provider global: engine alive after rejected init")

        _provider_load_ok(channel, failures,
                          "provider global: load valid effect script",
                          "global_effect.as")
        response = channel.request("script.flags", {})
        check("provider global: initializer deferred on load",
              response.get("ok") is True
              and response.get("result") == "none",
              f"response={response}", failures)
        response = channel.request("script.probe", {})
        check("provider global: first invoke succeeds after Quit initializer",
              response.get("ok") is True
              and response.get("result") is True,
              f"response={response}", failures)
        response = channel.request("script.flags", {})
        check("provider global: first invoke ran initializer lazily",
              response.get("ok") is True
              and response.get("result") == "quit",
              f"response={response}", failures)
        _provider_state_ok(channel, failures,
                           "provider global: engine alive after Quit init")

        _provider_load_ok(channel, failures,
                          "provider global: load spinning initializer script",
                          "global_spin.as")
        start = time.monotonic()
        response = channel.request("script.spin", {}, timeout=15)
        elapsed = time.monotonic() - start
        check("provider global: spinning initializer returns provider_timeout",
              response.get("ok") is False
              and response.get("error", {}).get("code")
                  == "provider_timeout"
              and elapsed < 8.0,
              f"elapsed={elapsed:.2f}s response={response}", failures)
        _provider_state_ok(channel, failures,
                           "provider global: engine alive after spin init")
        response = channel.request("script.flags", {})
        check("provider global: flags survive spin initializer timeout",
              response.get("ok") is True
              and response.get("result") == "quit",
              f"response={response}", failures)
        _provider_shutdown(channel, failures,
                           "provider global: shutdown response and exit 0")
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        check("provider global: live session aborted", False, str(error),
              failures)
        state_path = settings_path = None
        state_bytes = settings_bytes = b""
    finally:
        if channel is not None:
            channel.close()
    if state_path is not None and settings_path is not None:
        _provider_assert_untouched(
            failures, "provider global: settings unchanged",
            settings_path, settings_bytes)
        _provider_assert_untouched(
            failures, "provider global: state sentinel unchanged",
            state_path, state_bytes)


def probe_agent_provider_nested_hooks(workdir, failures):
    #ai: GX-I338 slice 5 audit fixes — watchdog covers nested hook execution;
    #   hook infinite loops and Suspend/Sleep/Yield return provider_timeout
    #   promptly while the engine and a second client stay responsive.
    root = workdir / "provider_hooks_root"
    root.mkdir()
    (root / "hooks.as").write_text(
        'void ProviderNestedSpin()\n'
        '{\n'
        '    int spins = 0;\n'
        '    while (spins >= 0)\n'
        '    {\n'
        '        spins = spins + 1;\n'
        '    }\n'
        '}\n'
        '\n'
        'void ProviderNestedSleep()\n'
        '{\n'
        '    Sleep(50.0f);\n'
        '}\n'
        '\n'
        'void ProviderNestedYield()\n'
        '{\n'
        '    Yield();\n'
        '}\n'
        '\n'
        'string AgentCmd_echo(const string &in argsJson)\n'
        '{\n'
        '    return argsJson;\n'
        '}\n'
        '\n'
        'string AgentCmd_hook_spin(const string &in argsJson)\n'
        '{\n'
        '    Hook("provider_nested_spin", ProviderNestedSpin);\n'
        '    TriggerHook("provider_nested_spin");\n'
        '    return "true";\n'
        '}\n'
        '\n'
        'string AgentCmd_hook_sleep(const string &in argsJson)\n'
        '{\n'
        '    Hook("provider_nested_sleep", ProviderNestedSleep);\n'
        '    TriggerHook("provider_nested_sleep");\n'
        '    return "true";\n'
        '}\n'
        '\n'
        'string AgentCmd_hook_yield(const string &in argsJson)\n'
        '{\n'
        '    Hook("provider_nested_yield", ProviderNestedYield);\n'
        '    TriggerHook("provider_nested_yield");\n'
        '    return "true";\n'
        '}\n')
    author = None
    observe = None
    try:
        (author, author_env, state_path, state_bytes,
         settings_path, settings_bytes) = _open_provider_channel(
            workdir, root, "author", "hooks")
        observe = AgentProviderChannel(author_env, capability="observe",
                                       label="hooks_observe")
        ready = author.ready
        check("provider hooks: author ready with provider",
              ready.get("type") == "ready"
              and ready.get("capability") == "author"
              and ready.get("providerAvailable") is True,
              f"ready={ready}", failures)
        check("provider hooks: other client ready",
              observe.ready.get("type") == "ready"
              and observe.ready.get("capability") == "observe",
              f"ready={observe.ready}", failures)
        _provider_load_ok(author, failures,
                          "provider hooks: load hook fixture", "hooks.as")
        expected = ["script.echo", "script.hook_sleep", "script.hook_spin",
                    "script.hook_yield"]
        check("provider hooks: dynamic catalog sorted",
              _provider_dynamic_names(author) == expected,
              f"dynamic={_provider_dynamic_names(author)}", failures)
        for suffix in ("spin", "sleep", "yield"):
            start = time.monotonic()
            response = author.request(f"script.hook_{suffix}", {}, timeout=15)
            elapsed = time.monotonic() - start
            check(f"provider hooks: nested {suffix} returns provider_timeout",
                  response.get("ok") is False
                  and response.get("error", {}).get("code")
                      == "provider_timeout"
                  and elapsed < 8.0,
                  f"elapsed={elapsed:.2f}s response={response}", failures)
            response = author.request("script.echo",
                                      {"after": f"hook_{suffix}"})
            check(f"provider hooks: echo works after nested {suffix} timeout",
                  response.get("ok") is True
                  and response.get("result") == {"after": f"hook_{suffix}"},
                  f"response={response}", failures)
            _provider_state_ok(
                author, failures,
                f"provider hooks: engine responsive after nested {suffix}")
            try:
                obs_response = observe.request("hello")
            except RuntimeError as error:
                check(f"provider hooks: other client responsive after {suffix}",
                      False, str(error), failures)
            else:
                check(f"provider hooks: other client responsive after {suffix}",
                      obs_response.get("ok") is True
                      and obs_response.get("result", {}).get("protocol")
                          == "gX-agent",
                      f"hello={obs_response}", failures)
        _provider_shutdown(author, failures,
                           "provider hooks: author shutdown exit 0")
        try:
            obs_response = observe.request("hello")
        except RuntimeError as error:
            check("provider hooks: observe survives author exit",
                  False, str(error), failures)
        else:
            check("provider hooks: observe survives author exit",
                  obs_response.get("ok") is True,
                  f"hello={obs_response}", failures)
        _provider_shutdown(observe, failures,
                           "provider hooks: observe shutdown exit 0")
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        check("provider hooks: live session aborted", False, str(error),
              failures)
        state_path = settings_path = None
        state_bytes = settings_bytes = b""
    finally:
        if author is not None:
            author.close()
        if observe is not None:
            observe.close()
    if state_path is not None and settings_path is not None:
        _provider_assert_untouched(
            failures, "provider hooks: settings unchanged",
            settings_path, settings_bytes)
        _provider_assert_untouched(
            failures, "provider hooks: state sentinel unchanged",
            state_path, state_bytes)


def probe_agent_provider_destructors(workdir, failures):
    #ai: GX-I338 slice 5 audit fixes — context release runs local destructors
    #   before shell state is restored, so Quit/Fail in destructors on Yield or
    #   exception cannot stop the loop, force exit code or poison shutdown.
    root = workdir / "provider_dtor_root"
    root.mkdir()
    (root / "dtors.as").write_text(
        'class ProviderQuitGuard\n'
        '{\n'
        '    ProviderQuitGuard()\n'
        '    {\n'
        '    }\n'
        '    ~ProviderQuitGuard()\n'
        '    {\n'
        '        int count = ScriptGetInt("provider_dtor_count", 0);\n'
        '        ScriptSetInt("provider_dtor_count", count + 1);\n'
        '        Quit(7);\n'
        '    }\n'
        '}\n'
        '\n'
        'class ProviderFailGuard\n'
        '{\n'
        '    ProviderFailGuard()\n'
        '    {\n'
        '    }\n'
        '    ~ProviderFailGuard()\n'
        '    {\n'
        '        int count = ScriptGetInt("provider_dtor_count", 0);\n'
        '        ScriptSetInt("provider_dtor_count", count + 1);\n'
        '        Fail("provider destructor fail isolation");\n'
        '    }\n'
        '}\n'
        '\n'
        'int ProviderDtorZero()\n'
        '{\n'
        '    return 0;\n'
        '}\n'
        '\n'
        'string AgentCmd_quit_yield(const string &in argsJson)\n'
        '{\n'
        '    ProviderQuitGuard guard;\n'
        '    Yield();\n'
        '    return "true";\n'
        '}\n'
        '\n'
        'string AgentCmd_fail_yield(const string &in argsJson)\n'
        '{\n'
        '    ProviderFailGuard guard;\n'
        '    Yield();\n'
        '    return "true";\n'
        '}\n'
        '\n'
        'string AgentCmd_quit_exception(const string &in argsJson)\n'
        '{\n'
        '    ProviderQuitGuard guard;\n'
        '    int zero = ProviderDtorZero();\n'
        '    int boom = 10 / zero;\n'
        '    if (boom == 0)\n'
        '    {\n'
        '        return "false";\n'
        '    }\n'
        '    return "true";\n'
        '}\n'
        '\n'
        'string AgentCmd_fail_exception(const string &in argsJson)\n'
        '{\n'
        '    ProviderFailGuard guard;\n'
        '    int zero = ProviderDtorZero();\n'
        '    int boom = 10 / zero;\n'
        '    if (boom == 0)\n'
        '    {\n'
        '        return "false";\n'
        '    }\n'
        '    return "true";\n'
        '}\n'
        '\n'
        'string AgentCmd_count(const string &in argsJson)\n'
        '{\n'
        '    int count = ScriptGetInt("provider_dtor_count", 0);\n'
        '    if (count <= 0)\n'
        '    {\n'
        '        return "0";\n'
        '    }\n'
        '    if (count == 1)\n'
        '    {\n'
        '        return "1";\n'
        '    }\n'
        '    if (count == 2)\n'
        '    {\n'
        '        return "2";\n'
        '    }\n'
        '    if (count == 3)\n'
        '    {\n'
        '        return "3";\n'
        '    }\n'
        '    return "4";\n'
        '}\n')
    channel = None
    try:
        (channel, _environment, state_path, state_bytes,
         settings_path, settings_bytes) = _open_provider_channel(
            workdir, root, "author", "dtors")
        _provider_load_ok(channel, failures,
                          "provider dtor: load destructor fixture",
                          "dtors.as")
        cases = (
            ("quit_yield", "provider_timeout"),
            ("fail_yield", "provider_timeout"),
            ("quit_exception", "provider_error"),
            ("fail_exception", "provider_error"),
        )
        for index, (suffix, code) in enumerate(cases, start=1):
            _provider_error_check(
                channel, failures,
                f"provider dtor: {suffix} returns {code}",
                f"script.{suffix}", {}, code)
            response = channel.request("script.count", {})
            check(f"provider dtor: {suffix} ran destructor once",
                  response.get("ok") is True
                  and response.get("result") == index,
                  f"expected {index}, got {response}", failures)
            _provider_state_ok(
                channel, failures,
                f"provider dtor: engine alive after {suffix}")
        _provider_shutdown(
            channel, failures,
            "provider dtor: process exits 0 after destructor Quit/Fail")
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        check("provider dtor: live session aborted", False, str(error),
              failures)
        state_path = settings_path = None
        state_bytes = settings_bytes = b""
    finally:
        if channel is not None:
            channel.close()
    if state_path is not None and settings_path is not None:
        _provider_assert_untouched(
            failures, "provider dtor: settings unchanged",
            settings_path, settings_bytes)
        _provider_assert_untouched(
            failures, "provider dtor: state sentinel unchanged",
            state_path, state_bytes)


def probe_agent_provider_retry_cleanup(workdir, failures):
    #ai: GX-I338 slice 5 audit fixes — failed provider adds roll back their
    #   slot/module; repeated compile/signature rejections at the same path can
    #   be rewritten to a valid script and loaded.
    root = workdir / "provider_retry_root"
    root.mkdir()
    retry_path = root / "retry.as"
    compile_error = (
        'string AgentCmd_retry(const string &in argsJson)\n'
        '{\n'
        '    this is not valid AngelScript;\n'
        '}\n')
    bad_signature = (
        'void AgentCmd_retry(const string &in argsJson)\n'
        '{\n'
        '}\n')
    valid = (
        'string AgentCmd_retry(const string &in argsJson)\n'
        '{\n'
        '    return "\\"recovered\\"";\n'
        '}\n')
    channel = None
    try:
        (channel, _environment, state_path, state_bytes,
         settings_path, settings_bytes) = _open_provider_channel(
            workdir, root, "author", "retry")
        attempts = (
            ("compile failure", compile_error),
            ("signature failure", bad_signature),
            ("repeated compile failure", compile_error),
        )
        for label, source in attempts:
            retry_path.write_text(source, encoding="utf-8")
            _provider_error_check(
                channel, failures,
                f"provider retry: {label} rejected",
                "script.load", {"path": "retry.as"}, "provider_error")
            _provider_error_check(
                channel, failures,
                f"provider retry: no leaked command after {label}",
                "script.retry", {}, "unknown_command")
        retry_path.write_text(valid, encoding="utf-8")
        _provider_load_ok(channel, failures,
                          "provider retry: rewritten script loads after rejects",
                          "retry.as")
        response = channel.request("script.retry", {})
        check("provider retry: recovered command invocable",
              response.get("ok") is True
              and response.get("result") == "recovered",
              f"response={response}", failures)
        check("provider retry: catalog contains only recovered command",
              _provider_dynamic_names(channel) == ["script.retry"],
              f"dynamic={_provider_dynamic_names(channel)}", failures)
        _provider_shutdown(channel, failures,
                           "provider retry: shutdown response and exit 0")
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        check("provider retry: live session aborted", False, str(error),
              failures)
        state_path = settings_path = None
        state_bytes = settings_bytes = b""
    finally:
        if channel is not None:
            channel.close()
    if state_path is not None and settings_path is not None:
        _provider_assert_untouched(
            failures, "provider retry: settings unchanged",
            settings_path, settings_bytes)
        _provider_assert_untouched(
            failures, "provider retry: state sentinel unchanged",
            state_path, state_bytes)


def probe_agent_provider_script_capacity(workdir, failures):
    #ai: GX-I338 slice 5 audit fixes — exactly 8 provider scripts accepted and
    #   the 9th rejected in an isolated session/root.
    root = workdir / "provider_script_cap_root"
    root.mkdir()
    for index in range(9):
        (root / f"cap{index}.as").write_text(
            f'string AgentCmd_cap{index}(const string &in argsJson)\n'
            '{\n'
            f'    return "\\"cap{index}\\"";\n'
            '}\n')
    channel = None
    try:
        (channel, _environment, state_path, state_bytes,
         settings_path, settings_bytes) = _open_provider_channel(
            workdir, root, "author", "script_cap")
        responses = []
        for index in range(8):
            responses.append(_provider_load_script(channel, f"cap{index}.as"))
        check("provider scripts: exact 8 scripts load",
              all(response.get("ok") is True
                  and response.get("result", {}).get("loaded") is True
                  and response.get("result", {}).get("alreadyLoaded") is False
                  for response in responses),
              f"responses={responses}", failures)
        response = _provider_load_script(channel, "cap0.as")
        check("provider scripts: duplicate at capacity is idempotent",
              response.get("ok") is True
              and response.get("result", {}).get("alreadyLoaded") is True,
              f"response={response}", failures)
        _provider_error_check(
            channel, failures,
            "provider scripts: 9th script rejected",
            "script.load", {"path": "cap8.as"}, "provider_error")
        expected = sorted(f"script.cap{index}" for index in range(8))
        check("provider scripts: catalog has exactly 8 commands",
              _provider_dynamic_names(channel) == expected,
              f"dynamic={_provider_dynamic_names(channel)}", failures)
        response = channel.request("script.cap0", {})
        check("provider scripts: loaded command invocable",
              response.get("ok") is True
              and response.get("result") == "cap0",
              f"response={response}", failures)
        _provider_shutdown(channel, failures,
                           "provider scripts: shutdown response and exit 0")
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        check("provider scripts: live session aborted", False, str(error),
              failures)
        state_path = settings_path = None
        state_bytes = settings_bytes = b""
    finally:
        if channel is not None:
            channel.close()
    if state_path is not None and settings_path is not None:
        _provider_assert_untouched(
            failures, "provider scripts: settings unchanged",
            settings_path, settings_bytes)
        _provider_assert_untouched(
            failures, "provider scripts: state sentinel unchanged",
            state_path, state_bytes)


def probe_agent_provider_command_capacity(workdir, failures):
    #ai: GX-I338 slice 5 audit fixes — exactly 16 provider commands accepted
    #   across scripts and the 17th rejected in an isolated session/root.
    root = workdir / "provider_command_cap_root"
    root.mkdir()

    def command_source(prefix, count):
        parts = []
        for index in range(count):
            parts.append(
                f'string AgentCmd_{prefix}{index}(const string &in argsJson)\n'
                '{\n'
                '    return "true";\n'
                '}\n')
        return "\n".join(parts)

    (root / "cmds16.as").write_text(command_source("c", 16),
                                    encoding="utf-8")
    (root / "cmds17.as").write_text(
        'string AgentCmd_extra(const string &in argsJson)\n'
        '{\n'
        '    return "true";\n'
        '}\n', encoding="utf-8")
    channel = None
    try:
        (channel, _environment, state_path, state_bytes,
         settings_path, settings_bytes) = _open_provider_channel(
            workdir, root, "author", "command_cap")
        _provider_load_ok(channel, failures,
                          "provider commands: exact 16 commands accepted",
                          "cmds16.as")
        expected = sorted(f"script.c{index}" for index in range(16))
        check("provider commands: catalog has 16 commands",
              _provider_dynamic_names(channel) == expected,
              f"dynamic={_provider_dynamic_names(channel)}", failures)
        for suffix in ("c0", "c15"):
            response = channel.request(f"script.{suffix}", {})
            check(f"provider commands: boundary command {suffix} invocable",
                  response.get("ok") is True
                  and response.get("result") is True,
                  f"response={response}", failures)
        _provider_error_check(
            channel, failures,
            "provider commands: 17th command rejected",
            "script.load", {"path": "cmds17.as"}, "provider_error")
        check("provider commands: rejected script adds no command",
              _provider_dynamic_names(channel) == expected,
              f"dynamic={_provider_dynamic_names(channel)}", failures)
        response = channel.request("script.c15", {})
        check("provider commands: existing commands survive over-cap reject",
              response.get("ok") is True
              and response.get("result") is True,
              f"response={response}", failures)
        _provider_shutdown(channel, failures,
                           "provider commands: shutdown response and exit 0")
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        check("provider commands: live session aborted", False, str(error),
              failures)
        state_path = settings_path = None
        state_bytes = settings_bytes = b""
    finally:
        if channel is not None:
            channel.close()
    if state_path is not None and settings_path is not None:
        _provider_assert_untouched(
            failures, "provider commands: settings unchanged",
            settings_path, settings_bytes)
        _provider_assert_untouched(
            failures, "provider commands: state sentinel unchanged",
            state_path, state_bytes)


def probe_agent_provider_utf8_description(workdir, failures):
    #ai: GX-I338 slice 5 audit fixes — long multibyte basenames produce valid
    #   UTF-8 descriptions on codepoint boundaries and never suppress later
    #   provider commands in the catalog snapshot.
    root = workdir / "u8"
    root.mkdir()
    long_name = ("a" * 139) + "\u00e9" + "z.as"
    (root / long_name).write_text(
        'string AgentCmd_long(const string &in argsJson)\n'
        '{\n'
        '    return "\\"long\\"";\n'
        '}\n', encoding="utf-8")
    (root / "later.as").write_text(
        'string AgentCmd_later(const string &in argsJson)\n'
        '{\n'
        '    return "\\"later\\"";\n'
        '}\n', encoding="utf-8")
    common_prefix = "b" * 70
    name_one = common_prefix + "_one.as"
    name_two = common_prefix + "_two.as"
    (root / name_one).write_text(
        'string AgentCmd_short_one(const string &in argsJson)\n'
        '{\n'
        '    return "\\"one\\"";\n'
        '}\n', encoding="utf-8")
    (root / name_two).write_text(
        'string AgentCmd_short_two(const string &in argsJson)\n'
        '{\n'
        '    return "\\"two\\"";\n'
        '}\n', encoding="utf-8")
    channel = None
    try:
        (channel, _environment, state_path, state_bytes,
         settings_path, settings_bytes) = _open_provider_channel(
            workdir, root, "author", "utf8")
        response = _provider_load_script(channel, long_name)
        check("provider utf8: long multibyte basename loads",
              response.get("ok") is True
              and response.get("result", {}).get("loaded") is True
              and response.get("result", {}).get("path") == long_name,
              f"response={response}", failures)
        response = channel.request("commands")
        entries = response.get("result") or []
        long_entry = next(
            (entry for entry in entries
             if entry.get("name") == "script.long"), {})
        description = long_entry.get("description", "")
        description_len = (len(description.encode("utf-8"))
                           if isinstance(description, str) else -1)
        check("provider utf8: long basename descriptor has valid UTF-8",
              response.get("ok") is True
              and isinstance(description, str)
              and description.startswith("Script command from ")
              and description_len > 0 and description_len <= 160
              and "\ufffd" not in description,
              f"entry={long_entry} bytes={description_len}", failures)
        _provider_load_ok(channel, failures,
                          "provider utf8: load later script",
                          "later.as")
        response = channel.request("commands")
        entries = response.get("result") or []
        by_name = {entry.get("name"): entry for entry in entries}
        long_desc = by_name.get("script.long", {}).get("description", "")
        check("provider utf8: later script command appears in catalog",
              response.get("ok") is True
              and "script.later" in by_name
              and isinstance(long_desc, str)
              and long_desc.startswith("Script command from "),
              f"names={sorted(by_name)}", failures)
        response = channel.request("script.later", {})
        check("provider utf8: later command invocable",
              response.get("ok") is True
              and response.get("result") == "later",
              f"response={response}", failures)
        response = channel.request("script.long", {})
        check("provider utf8: long-basename command invocable",
              response.get("ok") is True
              and response.get("result") == "long",
              f"response={response}", failures)
        _provider_load_ok(channel, failures,
                          "provider utf8: long distinct basename one loads",
                          name_one)
        _provider_load_ok(channel, failures,
                          "provider utf8: long distinct basename two loads",
                          name_two)
        response = channel.request("script.short_one", {})
        check("provider utf8: first distinct long basename invocable",
              response.get("ok") is True
              and response.get("result") == "one",
              f"response={response}", failures)
        response = channel.request("script.short_two", {})
        check("provider utf8: second distinct long basename invocable",
              response.get("ok") is True
              and response.get("result") == "two",
              f"response={response}", failures)
        _provider_shutdown(channel, failures,
                           "provider utf8: shutdown response and exit 0")
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        check("provider utf8: live session aborted", False, str(error),
              failures)
        state_path = settings_path = None
        state_bytes = settings_bytes = b""
    finally:
        if channel is not None:
            channel.close()
    if state_path is not None and settings_path is not None:
        _provider_assert_untouched(
            failures, "provider utf8: settings unchanged",
            settings_path, settings_bytes)
        _provider_assert_untouched(
            failures, "provider utf8: state sentinel unchanged",
            state_path, state_bytes)


def probe_agent_provider_results(workdir, failures):
    #ai: GX-I338 slice 5 audit fixes — canonical 32 KiB result boundaries
    #   (raw, slash expansion, decimal expansion), strict JSON/surrogate/NUL-key
    #   validation and exception recovery over a live stdio channel.
    root = workdir / "provider_results_root"
    root.mkdir()
    results_source = r'''string ProviderRepeat(string unit, int count)
{
    string block = unit;
    string result = "";
    int remaining = count;
    while (remaining > 0)
    {
        if ((remaining % 2) == 1)
        {
            result += block;
        }
        remaining = remaining / 2;
        if (remaining > 0)
        {
            string doubled = block + block;
            block = doubled;
        }
    }
    return result;
}

string AgentCmd_echo(const string &in argsJson)
{
    return argsJson;
}

string AgentCmd_result(const string &in argsJson)
{
    if (argsJson.findFirst("slash_boundary") >= 0)
    {
        return "{\"s\":\"" + ProviderRepeat("/", 16380) + "\"}";
    }
    if (argsJson.findFirst("slash_over") >= 0)
    {
        return "{\"s\":\"/" + ProviderRepeat("a", 32759) + "\"}";
    }
    if (argsJson.findFirst("decimal_boundary") >= 0)
    {
        return "{\"n\":0.1,\"p\":\"" + ProviderRepeat("a", 32736) + "\"}";
    }
    if (argsJson.findFirst("decimal_over") >= 0)
    {
        return "{\"n\":0.1,\"p\":\"" + ProviderRepeat("a", 32737) + "\"}";
    }
    if (argsJson.findFirst("raw_over") >= 0)
    {
        return "{\"s\":\"" + ProviderRepeat("a", 32761) + "\"}";
    }
    if (argsJson.findFirst("ok") >= 0)
    {
        return "{\"s\":\"" + ProviderRepeat("a", 32760) + "\"}";
    }
    return "{\"n\":0.1,\"ok\":true}";
}

int ProviderResultsZero()
{
    return 0;
}

string AgentCmd_exception(const string &in argsJson)
{
    int zero = ProviderResultsZero();
    int boom = 10 / zero;
    if (boom == 0)
    {
        return "false";
    }
    return "true";
}

string AgentCmd_bad_json(const string &in argsJson)
{
    return "not json";
}

string AgentCmd_null_result(const string &in argsJson)
{
    return "null";
}

string AgentCmd_bad_surrogate(const string &in argsJson)
{
    return "{\"v\":\"\\ud800\"}";
}

string AgentCmd_nul_key(const string &in argsJson)
{
    return "{\"bad\\u0000key\":1}";
}

string AgentCmd_nul_value(const string &in argsJson)
{
    return "{\"bad\":\"a\\u0000b\"}";
}

string AgentCmd_surrogate_ok(const string &in argsJson)
{
    return "{\"v\":\"\\ud83d\\ude00\"}";
}

string AgentCmd_backslash_ok(const string &in argsJson)
{
    return "{\"p\":\"a\\\\b\"}";
}
'''
    (root / "results.as").write_text(results_source, encoding="utf-8")
    channel = None
    try:
        (channel, _environment, state_path, state_bytes,
         settings_path, settings_bytes) = _open_provider_channel(
            workdir, root, "author", "results")
        _provider_load_ok(channel, failures,
                          "provider results: load results fixture",
                          "results.as")
        response = channel.request("script.result", {"case": "ok"})
        result = response.get("result", {})
        check("provider results: canonical 32768 bytes accepted",
              response.get("ok") is True
              and isinstance(result, dict)
              and isinstance(result.get("s"), str)
              and len(result.get("s", "")) == 32760
              and result.get("s") == ("a" * 32760),
              f"ok={response.get('ok')} result_keys={list(result)} "
              f"len={len(result.get('s', ''))}", failures)
        _provider_error_check(
            channel, failures,
            "provider results: raw 32769 bytes rejected result_too_large",
            "script.result", {"case": "raw_over"}, "result_too_large")
        response = channel.request("script.result",
                                   {"case": "slash_boundary"})
        result = response.get("result", {})
        check("provider results: slash boundary canonical 32768 accepted",
              response.get("ok") is True
              and isinstance(result, dict)
              and result.get("s") == ("/" * 16380),
              f"response_ok={response.get('ok')}", failures)
        _provider_error_check(
            channel, failures,
            "provider results: slash expansion canonical 32769 rejected",
            "script.result", {"case": "slash_over"}, "result_too_large")
        response = channel.request("script.result",
                                   {"case": "decimal_boundary"})
        result = response.get("result", {})
        check("provider results: decimal boundary canonical 32768 accepted",
              response.get("ok") is True
              and isinstance(result, dict)
              and abs(result.get("n", 0.0) - 0.1) < 1e-12
              and result.get("p") == ("a" * 32736),
              f"response_ok={response.get('ok')} "
              f"p_len={len(result.get('p', ''))} n={result.get('n')}",
              failures)
        _provider_error_check(
            channel, failures,
            "provider results: decimal expansion canonical 32769 rejected",
            "script.result", {"case": "decimal_over"}, "result_too_large")
        response = channel.request("script.result", {"case": "fit"})
        result = response.get("result", {})
        check("provider results: decimal fit accepted",
              response.get("ok") is True
              and isinstance(result, dict)
              and result.get("ok") is True
              and abs(result.get("n", 0.0) - 0.1) < 1e-12,
              f"response={response}", failures)
        _provider_state_ok(channel, failures,
                           "provider results: engine alive after boundaries")

        response = channel.request("script.exception", {})
        error = response.get("error", {})
        check("provider results: exception returns provider_error",
              response.get("ok") is False
              and error.get("code") == "provider_error",
              f"response={response}", failures)
        check("provider results: exception detail sanitized",
              isinstance(error.get("message"), str)
              and len(error.get("message", "")) <= 512
              and str(root) not in error.get("message", ""),
              f"error={error}", failures)
        response = channel.request("script.echo", {"after": "exception"})
        check("provider results: echo works after exception",
              response.get("ok") is True
              and response.get("result") == {"after": "exception"},
              f"response={response}", failures)

        for suffix in ("bad_json", "null_result", "bad_surrogate",
                       "nul_key", "nul_value"):
            _provider_error_check(
                channel, failures,
                f"provider results: {suffix} rejected invalid_result",
                f"script.{suffix}", {}, "invalid_result")
        response = channel.request("script.surrogate_ok", {})
        check("provider results: valid surrogate pair accepted as UTF-8",
              response.get("ok") is True
              and response.get("result") == {"v": "\U0001F600"},
              f"response={response}", failures)
        response = channel.request("script.backslash_ok", {})
        check("provider results: literal escaped backslash accepted",
              response.get("ok") is True
              and response.get("result") == {"p": "a\\b"},
              f"response={response}", failures)
        response = channel.request("script.echo", {"after": "strict-json"})
        check("provider results: echo works after strict result failures",
              response.get("ok") is True
              and response.get("result") == {"after": "strict-json"},
              f"response={response}", failures)
        _provider_shutdown(channel, failures,
                           "provider results: shutdown response and exit 0")
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        check("provider results: live session aborted", False, str(error),
              failures)
        state_path = settings_path = None
        state_bytes = settings_bytes = b""
    finally:
        if channel is not None:
            channel.close()
    if state_path is not None and settings_path is not None:
        _provider_assert_untouched(
            failures, "provider results: settings unchanged",
            settings_path, settings_bytes)
        _provider_assert_untouched(
            failures, "provider results: state sentinel unchanged",
            state_path, state_bytes)


def probe_agent_provider_socket(workdir, failures):
    #ai: GX-I338 slice 5 audit fixes — real local Unix-socket provider probe:
    #   a canonical 32768-byte result line stays under the 64 KiB outbox, the
    #   client is not dropped, a slash-expanded rejection follows, and state
    #   still answers afterwards.
    if os.name != "posix":
        print("  SKIP provider socket: unix-socket probe (non-POSIX)")
        return
    root = workdir / "provider_socket_root"
    root.mkdir()
    socket_source = r'''string ProviderSocketRepeat(string unit, int count)
{
    string block = unit;
    string result = "";
    int remaining = count;
    while (remaining > 0)
    {
        if ((remaining % 2) == 1)
        {
            result += block;
        }
        remaining = remaining / 2;
        if (remaining > 0)
        {
            string doubled = block + block;
            block = doubled;
        }
    }
    return result;
}

string AgentCmd_boundary(const string &in argsJson)
{
    return "{\"s\":\"" + ProviderSocketRepeat("a", 32760) + "\"}";
}

string AgentCmd_slash_over(const string &in argsJson)
{
    return "{\"s\":\"/" + ProviderSocketRepeat("a", 32759) + "\"}";
}

string AgentCmd_spin(const string &in argsJson)
{
    int spins = 0;
    while (spins >= 0)
    {
        spins = spins + 1;
    }
    return "true";
}

void ProviderSocketHookSpin()
{
    int spins = 0;
    while (spins >= 0)
    {
        spins = spins + 1;
    }
}

string AgentCmd_hook_spin(const string &in argsJson)
{
    Hook("provider_socket_hook_spin", ProviderSocketHookSpin);
    TriggerHook("provider_socket_hook_spin");
    return "true";
}
'''
    (root / "socket_result.as").write_text(socket_source, encoding="utf-8")
    state_path, state_bytes = _provider_state_sentinel(
        workdir, "provider_socket_state.json")
    settings_path, settings_bytes = _provider_settings_seed(
        workdir, "provider_socket_settings.json")
    environment = _provider_env(workdir, root, state_path, settings_path)
    endpoint = workdir / "provider_agent.sock"
    proc = None
    client = None
    peer = None
    try:
        proc = subprocess.Popen(
            [str(BIN), "--gfx", "--targetFPS", "30",
             "--agent-socket", str(endpoint),
             "--agent-capability", "author"],
            cwd=str(ROOT), env=environment, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        client = ProviderSocketChannel(endpoint, timeout=30, proc=proc)
        ready = client.read_line(20)
        peer = ProviderSocketChannel(endpoint, timeout=20, proc=proc)
        peer_ready = peer.read_line(20)
        check("provider socket: second client ready in same process",
              peer_ready.get("type") == "ready"
              and peer_ready.get("transport") == "unix-socket",
              f"ready={peer_ready}", failures)
        check("provider socket: ready line reports provider and socket",
              ready.get("type") == "ready"
              and ready.get("schema") == 1
              and ready.get("capability") == "author"
              and ready.get("writable") is True
              and ready.get("transport") == "unix-socket"
              and ready.get("providerAvailable") is True,
              f"ready={ready}", failures)
        response = client.request("load", "script.load",
                                  {"path": "socket_result.as"})
        check("provider socket: script.load succeeds",
              response.get("ok") is True
              and response.get("result", {}).get("loaded") is True,
              f"response={response}", failures)
        response = client.request("boundary", "script.boundary", {})
        result = response.get("result", {})
        check("provider socket: 32768-byte result response stays connected",
              response.get("ok") is True
              and isinstance(result, dict)
              and result.get("s") == ("a" * 32760),
              f"ok={response.get('ok')} len={len(result.get('s', ''))}",
              failures)
        response = client.request("slash_over", "script.slash_over", {})
        check("provider socket: slash expansion rejected after big result",
              response.get("ok") is False
              and response.get("error", {}).get("code")
                  == "result_too_large",
              f"response={response}", failures)
        response = client.request("state", "state", {})
        scene = response.get("result", {}).get("scene", {})
        check("provider socket: subsequent state works after large line",
              response.get("ok") is True
              and isinstance(scene, dict)
              and isinstance(scene.get("index"), int),
              f"response={response}", failures)
        start = time.monotonic()
        response = client.request("hook_spin", "script.hook_spin", {},
                                  timeout=15)
        elapsed = time.monotonic() - start
        check("provider socket: nested hook spin returns provider_timeout",
              response.get("ok") is False
              and response.get("error", {}).get("code")
                  == "provider_timeout"
              and elapsed < 8.0,
              f"elapsed={elapsed:.2f}s response={response}", failures)
        response = peer.request("peer_state", "state", {}, timeout=15)
        scene = response.get("result", {}).get("scene", {})
        check("provider socket: peer client alive in same process",
              response.get("ok") is True
              and isinstance(scene, dict)
              and isinstance(scene.get("index"), int),
              f"response={response}", failures)
        peer.close()
        peer = None
        response = client.request("shutdown", "shutdown", {})
        check("provider socket: shutdown response",
              response.get("ok") is True
              and response.get("result", {}).get("shutdown") is True,
              f"response={response}", failures)
        try:
            returncode = proc.wait(timeout=15)
        except subprocess.TimeoutExpired as error:
            raise RuntimeError(
                "provider socket server did not exit after shutdown") from error
        check("provider socket: server exits 0", returncode == 0,
              f"rc={returncode}", failures)
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        check("provider socket: live session aborted", False, str(error),
              failures)
    finally:
        if peer is not None:
            peer.close()
        if client is not None:
            client.close()
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait()
    _provider_assert_untouched(
        failures, "provider socket: settings unchanged",
        settings_path, settings_bytes)
    _provider_assert_untouched(
        failures, "provider socket: state sentinel unchanged",
        state_path, state_bytes)


def probe_agent_provider_hot_reload(workdir, failures):
    #ai: GX-I338 slice 5 audit fixes — transactional provider hot reload:
    #   valid R1->R2 swap, invalid/compile/symlink-escape/oversize rejections
    #   keep previous valid module/commands, valid R3 recovers, main never runs
    #   and old module hooks are removed.
    root = workdir / "provider_reload_root"
    root.mkdir()
    reload_path = root / "reload.as"
    r1_source = r'''void main()
{
    ScriptSetInt("provider_reload_main_ran", 1);
}

void OnOldHook()
{
    ScriptSetInt("provider_old_hook_ran", 1);
}

string AgentCmd_version(const string &in argsJson)
{
    return "\"r1\"";
}

string AgentCmd_main_ran(const string &in argsJson)
{
    if (ScriptGetInt("provider_reload_main_ran", 0) != 0)
    {
        return "true";
    }
    return "false";
}

string AgentCmd_register_old(const string &in argsJson)
{
    Hook("provider_old_hook", OnOldHook);
    return "true";
}

string AgentCmd_trigger_old(const string &in argsJson)
{
    ScriptSetInt("provider_old_hook_ran", 0);
    TriggerHook("provider_old_hook");
    if (ScriptGetInt("provider_old_hook_ran", 0) != 0)
    {
        return "true";
    }
    return "false";
}
'''
    r2_source = r'''void main()
{
    ScriptSetInt("provider_reload_main_ran", 1);
}

void OnNewHook()
{
    ScriptSetInt("provider_new_hook_ran", 1);
}

string AgentCmd_version(const string &in argsJson)
{
    return "\"r2\"";
}

string AgentCmd_main_ran(const string &in argsJson)
{
    if (ScriptGetInt("provider_reload_main_ran", 0) != 0)
    {
        return "true";
    }
    return "false";
}

string AgentCmd_register_new(const string &in argsJson)
{
    Hook("provider_new_hook", OnNewHook);
    return "true";
}

string AgentCmd_trigger_new(const string &in argsJson)
{
    ScriptSetInt("provider_new_hook_ran", 0);
    TriggerHook("provider_new_hook");
    if (ScriptGetInt("provider_new_hook_ran", 0) != 0)
    {
        return "true";
    }
    return "false";
}

string AgentCmd_trigger_old(const string &in argsJson)
{
    ScriptSetInt("provider_old_hook_ran", 0);
    TriggerHook("provider_old_hook");
    if (ScriptGetInt("provider_old_hook_ran", 0) != 0)
    {
        return "true";
    }
    return "false";
}
'''
    r3_source = r'''void main()
{
    ScriptSetInt("provider_reload_main_ran", 1);
}

string AgentCmd_version(const string &in argsJson)
{
    return "\"r3\"";
}

string AgentCmd_main_ran(const string &in argsJson)
{
    if (ScriptGetInt("provider_reload_main_ran", 0) != 0)
    {
        return "true";
    }
    return "false";
}
'''
    outside_source = (
        'string AgentCmd_version(const string &in argsJson)\n'
        '{\n'
        '    return "\\"escape\\"";\n'
        '}\n')
    invalid_source = (r2_source
                      + '\nvoid AgentCmd_wrong(const string &in argsJson)\n'
                        '{\n'
                        '}\n')
    compile_error_source = "this is not valid AngelScript;\n"
    oversize_source = ("//" + ("x" * 300000) + "\n" + r3_source)
    stamp = int(time.time())

    def replace_reload_source(source=None, symlink_target=None):
        nonlocal stamp
        stamp += 2
        temp = root / f".reload_tmp_{stamp}"
        if symlink_target is not None:
            os.symlink(str(symlink_target), str(temp))
            os.utime(symlink_target, (stamp, stamp))
        else:
            temp.write_text(source, encoding="utf-8")
            os.utime(temp, (stamp, stamp))
        os.replace(str(temp), str(reload_path))

    channel = None
    try:
        (channel, _environment, state_path, state_bytes,
         settings_path, settings_bytes) = _open_provider_channel(
            workdir, root, "author", "reload")
        reload_path.write_text(r1_source, encoding="utf-8")
        os.utime(reload_path, (stamp, stamp))
        stamp += 2
        _provider_load_ok(channel, failures,
                          "provider reload: load R1 script", "reload.as")
        response = channel.request("script.version", {})
        check("provider reload: R1 version reported",
              response.get("ok") is True
              and response.get("result") == "r1",
              f"response={response}", failures)
        response = channel.request("script.main_ran", {})
        check("provider reload: R1 main did not run",
              response.get("ok") is True
              and response.get("result") is False,
              f"response={response}", failures)
        response = channel.request("script.register_old", {})
        check("provider reload: old hook registered",
              response.get("ok") is True
              and response.get("result") is True,
              f"response={response}", failures)
        response = channel.request("script.trigger_old", {})
        check("provider reload: old hook fires before reload",
              response.get("ok") is True
              and response.get("result") is True,
              f"response={response}", failures)

        replace_reload_source(r2_source)
        response = _provider_wait_result(
            channel, "script.version", {}, "r2", timeout=20)
        check("provider reload: valid R2 edit swaps module",
              response is not None and response.get("ok") is True
              and response.get("result") == "r2",
              f"last={response}", failures)
        response = channel.request("script.main_ran", {})
        check("provider reload: R2 main did not run",
              response.get("ok") is True
              and response.get("result") is False,
              f"response={response}", failures)
        response = channel.request("script.trigger_old", {})
        check("provider reload: old module hook removed on reload",
              response.get("ok") is True
              and response.get("result") is False,
              f"response={response}", failures)
        response = channel.request("script.register_new", {})
        check("provider reload: new hook registered",
              response.get("ok") is True
              and response.get("result") is True,
              f"response={response}", failures)
        response = channel.request("script.trigger_new", {})
        check("provider reload: new hook fires after reload",
              response.get("ok") is True
              and response.get("result") is True,
              f"response={response}", failures)
        expected_r2 = sorted([
            "script.main_ran", "script.register_new", "script.trigger_new",
            "script.trigger_old", "script.version",
        ])
        dynamic_names = _provider_dynamic_names(channel)
        check("provider reload: R2 catalog replaces R1 commands",
              dynamic_names == expected_r2,
              f"dynamic={dynamic_names}", failures)

        replace_reload_source(invalid_source)
        _provider_wait_frames(channel, 40)
        response = channel.request("script.version", {})
        check("provider reload: invalid AgentCmd_wrong keeps R2",
              response.get("ok") is True
              and response.get("result") == "r2",
              f"response={response}", failures)
        dynamic_names = _provider_dynamic_names(channel)
        check("provider reload: invalid candidate adds no wrong command",
              "script.wrong" not in dynamic_names
              and dynamic_names == expected_r2,
              f"dynamic={dynamic_names}", failures)
        _provider_error_check(
            channel, failures,
            "provider reload: invalid candidate not dispatchable",
            "script.wrong", {}, "unknown_command")
        response = channel.request("script.trigger_new", {})
        check("provider reload: R2 hook still works after rejected reload",
              response.get("ok") is True
              and response.get("result") is True,
              f"response={response}", failures)

        replace_reload_source(compile_error_source)
        _provider_wait_frames(channel, 40)
        response = channel.request("script.version", {})
        check("provider reload: compile error keeps R2",
              response.get("ok") is True
              and response.get("result") == "r2",
              f"response={response}", failures)
        response = channel.request("script.trigger_new", {})
        check("provider reload: R2 hook works after compile error",
              response.get("ok") is True
              and response.get("result") is True,
              f"response={response}", failures)

        outside = workdir / "provider_reload_outside.as"
        outside.write_text(outside_source, encoding="utf-8")
        replace_reload_source(symlink_target=outside)
        _provider_wait_frames(channel, 40)
        response = channel.request("script.version", {})
        check("provider reload: symlink escape keeps R2",
              response.get("ok") is True
              and response.get("result") == "r2",
              f"response={response}", failures)

        replace_reload_source(oversize_source)
        _provider_wait_frames(channel, 40)
        response = channel.request("script.version", {})
        check("provider reload: oversize replacement keeps R2",
              response.get("ok") is True
              and response.get("result") == "r2",
              f"response={response}", failures)
        _provider_state_ok(channel, failures,
                           "provider reload: engine alive after rejected edits")

        replace_reload_source(r3_source)
        response = _provider_wait_result(
            channel, "script.version", {}, "r3", timeout=20)
        check("provider reload: valid R3 recovers after rejected edits",
              response is not None and response.get("ok") is True
              and response.get("result") == "r3",
              f"last={response}", failures)
        response = channel.request("script.main_ran", {})
        check("provider reload: R3 main did not run",
              response.get("ok") is True
              and response.get("result") is False,
              f"response={response}", failures)
        check("provider reload: R3 catalog replaces R2 commands",
              _provider_dynamic_names(channel)
                  == ["script.main_ran", "script.version"],
              f"dynamic={_provider_dynamic_names(channel)}", failures)
        _provider_error_check(
            channel, failures,
            "provider reload: R2 hook command gone after R3",
            "script.trigger_old", {}, "unknown_command")
        _provider_shutdown(channel, failures,
                           "provider reload: shutdown response and exit 0")
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        check("provider reload: live session aborted", False, str(error),
              failures)
        state_path = settings_path = None
        state_bytes = settings_bytes = b""
    finally:
        if channel is not None:
            channel.close()
    if state_path is not None and settings_path is not None:
        _provider_assert_untouched(
            failures, "provider reload: settings unchanged",
            settings_path, settings_bytes)
        _provider_assert_untouched(
            failures, "provider reload: state sentinel unchanged",
            state_path, state_bytes)


def probe_agent_provider_timeout_overrides(workdir, failures):
    #ai: GX-I338 slice 5 audit fixes — dev timeout env overrides let tests
    #   exercise line budget and wall clock independently.
    source = (
        'string AgentCmd_echo(const string &in argsJson)\n'
        '{\n'
        '    return argsJson;\n'
        '}\n'
        '\n'
        'string AgentCmd_loop(const string &in argsJson)\n'
        '{\n'
        '    int sum = 0;\n'
        '    int index = 0;\n'
        '    while (index < 5000)\n'
        '    {\n'
        '        sum = sum + index;\n'
        '        index = index + 1;\n'
        '    }\n'
        '    if (sum == -1)\n'
        '    {\n'
        '        return "false";\n'
        '    }\n'
        '    return "\\"done\\"";\n'
        '}\n'
        '\n'
        'string AgentCmd_work(const string &in argsJson)\n'
        '{\n'
        '    int sum = 0;\n'
        '    int index = 0;\n'
        '    while (index < 1000000)\n'
        '    {\n'
        '        sum = sum + index;\n'
        '        index = index + 1;\n'
        '    }\n'
        '    ScriptSetInt("provider_work_completed", 1);\n'
        '    if (sum == -1)\n'
        '    {\n'
        '        return "false";\n'
        '    }\n'
        '    return "\\"done\\"";\n'
        '}\n'
        '\n'
        'string AgentCmd_work_done(const string &in argsJson)\n'
        '{\n'
        '    if (ScriptGetInt("provider_work_completed", 0) != 0)\n'
        '    {\n'
        '        return "true";\n'
        '    }\n'
        '    return "false";\n'
        '}\n')

    def run_case(name, root_name, command, env_extra, probe_name):
        root = workdir / root_name
        root.mkdir()
        (root / "timeout.as").write_text(source, encoding="utf-8")
        channel = None
        try:
            (channel, _environment, state_path, state_bytes,
             settings_path, settings_bytes) = _open_provider_channel(
                workdir, root, "author", name, extra_env=env_extra)
            _provider_load_ok(channel, failures,
                              f"provider timeout env: {probe_name} fixture loads",
                              "timeout.as")
            start = time.monotonic()
            response = channel.request(command, {}, timeout=15)
            elapsed = time.monotonic() - start
            check(f"provider timeout env: {probe_name} returns provider_timeout",
                  response.get("ok") is False
                  and response.get("error", {}).get("code")
                      == "provider_timeout"
                  and elapsed < 3.0,
                  f"elapsed={elapsed:.2f}s response={response}", failures)
            response = channel.request("script.echo",
                                       {"after": probe_name})
            check(f"provider timeout env: {probe_name} engine responsive",
                  response.get("ok") is True
                  and response.get("result") == {"after": probe_name},
                  f"response={response}", failures)
            if probe_name == "wall clock":
                response = channel.request("script.work_done", {}, timeout=10)
                check("provider timeout env: wall clock aborted work early",
                      response.get("ok") is True
                      and response.get("result") is False,
                      f"response={response}", failures)
            _provider_state_ok(
                channel, failures,
                f"provider timeout env: {probe_name} state responsive")
            _provider_shutdown(
                channel, failures,
                f"provider timeout env: {probe_name} shutdown exits 0")
        except (RuntimeError, OSError, subprocess.SubprocessError) as error:
            check(f"provider timeout env: {probe_name} session aborted",
                  False, str(error), failures)
            state_path = settings_path = None
            state_bytes = settings_bytes = b""
        finally:
            if channel is not None:
                channel.close()
        if state_path is not None and settings_path is not None:
            _provider_assert_untouched(
                failures, f"provider timeout env: {probe_name} settings unchanged",
                settings_path, settings_bytes)
            _provider_assert_untouched(
                failures,
                f"provider timeout env: {probe_name} state sentinel unchanged",
                state_path, state_bytes)

    run_case(
        "timeout_lines", "provider_timeout_lines_root", "script.loop",
        {"GX_T_AGENT_PROVIDER_MAX_LINES": "1000",
         "GX_T_AGENT_PROVIDER_TIMEOUT_MS": "5000"},
        "line budget")
    run_case(
        "timeout_wall", "provider_timeout_wall_root", "script.work",
        {"GX_T_AGENT_PROVIDER_MAX_LINES": "20000000",
         "GX_T_AGENT_PROVIDER_TIMEOUT_MS": "5"},
        "wall clock")


def probe_agent_provider_audit2(workdir, failures):
    #ai: GX-I338 slice 5 second-audit regressions — failed-init quarantine/
    #   hook removal/suspend status/shared rejection, bounded destructor loops,
    #   hook exception propagation, delegate/teardown ownership removal and
    #   rejected-load isolation from deferred cyclic garbage.
    def replace_source(path, text, stamp_box):
        stamp_box[0] += 2
        temp = path.parent / (path.name + f".tmp{stamp_box[0]}")
        temp.write_text(text, encoding="utf-8")
        os.utime(temp, (stamp_box[0], stamp_box[0]))
        os.replace(str(temp), str(path))

    init_root = workdir / "provider_audit2_init_root"
    init_root.mkdir()
    (init_root / "observer.as").write_text(
        r'''string AgentCmd_bad_hook_ran(const string &in argsJson)
{
    if (ScriptGetInt("provider_bad_hook_ran", 0) != 0)
    {
        return "true";
    }
    return "false";
}

string AgentCmd_bad_init_runs(const string &in argsJson)
{
    if (ScriptGetInt("provider_bad_init_runs", 0) == 1)
    {
        return "1";
    }
    return "other";
}

string AgentCmd_once_runs(const string &in argsJson)
{
    if (ScriptGetInt("provider_once_runs", 0) == 0)
    {
        return "0";
    }
    return "ran";
}

string AgentCmd_suspend_init_runs(const string &in argsJson)
{
    if (ScriptGetInt("provider_suspend_init_runs", 0) == 1)
    {
        return "1";
    }
    return "other";
}

string AgentCmd_trigger_bad(const string &in argsJson)
{
    TriggerHook("provider_bad_hook");
    return "true";
}
''', encoding="utf-8")
    bad_init_path = init_root / "bad_hook_init.as"
    bad_init_path.write_text(
        r'''void ProviderBadHook()
{
    ScriptSetInt("provider_bad_hook_ran", 1);
}

int ProviderBadHookInit()
{
    ScriptSetInt("provider_bad_init_runs",
        ScriptGetInt("provider_bad_init_runs", 0) + 1);
    Hook("provider_bad_hook", ProviderBadHook);
    int zero = 0;
    return 10 / zero;
}

int gProviderBadInit = ProviderBadHookInit();

string AgentCmd_once(const string &in argsJson)
{
    ScriptSetInt("provider_once_runs",
        ScriptGetInt("provider_once_runs", 0) + 1);
    return "true";
}
''', encoding="utf-8")
    suspend_init_path = init_root / "suspend_init.as"
    suspend_init_path.write_text(
        r'''int ProviderSuspendInit()
{
    ScriptSetInt("provider_suspend_init_runs",
        ScriptGetInt("provider_suspend_init_runs", 0) + 1);
    Sleep(50.0f);
    return 1;
}

int gProviderSuspendInit = ProviderSuspendInit();

string AgentCmd_go(const string &in argsJson)
{
    return "true";
}
''', encoding="utf-8")
    (init_root / "shared_cmd.as").write_text(
        r'''shared string AgentCmd_shared(const string &in argsJson)
{
    return "true";
}
''', encoding="utf-8")
    (init_root / "shared_helper.as").write_text(
        r'''shared string ProviderSharedHelper()
{
    return "x";
}

string AgentCmd_helper(const string &in argsJson)
{
    return ProviderSharedHelper();
}
''', encoding="utf-8")
    channel = None
    stamp_box = [int(time.time())]
    try:
        (channel, _environment, state_path, state_bytes,
         settings_path, settings_bytes) = _open_provider_channel(
            workdir, init_root, "author", "audit2_init")
        _provider_load_ok(channel, failures,
                          "provider audit2: load observer script",
                          "observer.as")
        _provider_load_ok(channel, failures,
                          "provider audit2: load failing-init script",
                          "bad_hook_init.as")
        _provider_error_check(
            channel, failures,
            "provider audit2: failed global init returns provider_error",
            "script.once", {}, "provider_error")
        response = channel.request("script.trigger_bad", {})
        check("provider audit2: trigger rejected hook call safe",
              response.get("ok") is True,
              f"response={response}", failures)
        response = channel.request("script.bad_hook_ran", {})
        check("provider audit2: failed-init hook removed",
              response.get("ok") is True
              and response.get("result") is False,
              f"response={response}", failures)
        response = channel.request("script.once_runs", {})
        check("provider audit2: failed init ran body not once command",
              response.get("ok") is True
              and response.get("result") == 0,
              f"response={response}", failures)
        _provider_error_check(
            channel, failures,
            "provider audit2: failed-init script stays quarantined",
            "script.once", {}, "provider_error")
        response = channel.request("script.bad_init_runs", {})
        check("provider audit2: failed init did not rerun on retry",
              response.get("ok") is True
              and response.get("result") == 1,
              f"response={response}", failures)
        replace_source(
            bad_init_path,
            'string AgentCmd_once(const string &in argsJson)\n'
            '{\n'
            '    return "true";\n'
            '}\n', stamp_box)
        response = _provider_wait_result(
            channel, "script.once", {}, True, timeout=12)
        check("provider audit2: reload recovers failed global init",
              response is not None and response.get("ok") is True
              and response.get("result") is True,
              f"response={response}", failures)

        _provider_load_ok(channel, failures,
                          "provider audit2: load suspend-init script",
                          "suspend_init.as")
        _provider_error_check(
            channel, failures,
            "provider audit2: suspended global init returns timeout",
            "script.go", {}, "provider_timeout")
        _provider_error_check(
            channel, failures,
            "provider audit2: suspended init quarantines script",
            "script.go", {}, "provider_error")
        response = channel.request("script.suspend_init_runs", {})
        check("provider audit2: suspended init ran exactly once",
              response.get("ok") is True
              and response.get("result") == 1,
              f"response={response}", failures)
        replace_source(
            suspend_init_path,
            'string AgentCmd_recovered(const string &in argsJson)\n'
            '{\n'
            '    return "true";\n'
            '}\n', stamp_box)
        response = _provider_wait_result(
            channel, "script.recovered", {}, True, timeout=12)
        check("provider audit2: reload recovers suspended init script",
              response is not None and response.get("ok") is True
              and response.get("result") is True,
              f"response={response}", failures)

        _provider_error_check(
            channel, failures,
            "provider audit2: shared AgentCmd rejected",
            "script.load", {"path": "shared_cmd.as"}, "provider_error")
        _provider_error_check(
            channel, failures,
            "provider audit2: shared helper rejected",
            "script.load", {"path": "shared_helper.as"}, "provider_error")
        dynamic_names = _provider_dynamic_names(channel)
        check("provider audit2: shared declarations add no commands",
              "script.shared" not in dynamic_names
              and "script.helper" not in dynamic_names,
              f"dynamic={dynamic_names}", failures)
        _provider_shutdown(
            channel, failures,
            "provider audit2: init-failure session shutdown exits 0")
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        check("provider audit2: init-failure session aborted", False,
              str(error), failures)
        state_path = settings_path = None
        state_bytes = settings_bytes = b""
    finally:
        if channel is not None:
            channel.close()
    if state_path is not None and settings_path is not None:
        _provider_assert_untouched(
            failures, "provider audit2: init-failure settings unchanged",
            settings_path, settings_bytes)
        _provider_assert_untouched(
            failures, "provider audit2: init-failure state unchanged",
            state_path, state_bytes)

    dtor_root = workdir / "provider_audit2_dtor_root"
    dtor_root.mkdir()
    (dtor_root / "loopdtor.as").write_text(
        r'''class LoopDtor
{
    LoopDtor()
    {
    }

    ~LoopDtor()
    {
        int count = ScriptGetInt("provider_loop_dtor_runs", 0) + 1;
        ScriptSetInt("provider_loop_dtor_runs", count);
        int spins = 0;
        while (spins >= 0)
        {
            spins = spins + 1;
        }
    }
}

void ProviderDtorHookSpin()
{
    int spins = 0;
    while (spins >= 0)
    {
        spins = spins + 1;
    }
}

class DtorHookGuard
{
    DtorHookGuard()
    {
    }

    ~DtorHookGuard()
    {
        Hook("provider_dtor_loop_hook", ProviderDtorHookSpin);
        TriggerHook("provider_dtor_loop_hook");
    }
}

class YieldDtor
{
    YieldDtor()
    {
    }

    ~YieldDtor()
    {
        while (true)
        {
            Yield();
        }
    }
}

string AgentCmd_local_return(const string &in argsJson)
{
    LoopDtor guard;
    return "true";
}

string AgentCmd_local_yield(const string &in argsJson)
{
    LoopDtor guard;
    Yield();
    return "true";
}

string AgentCmd_local_exception(const string &in argsJson)
{
    LoopDtor guard;
    int zero = 0;
    int boom = 1 / zero;
    return "true";
}

string AgentCmd_dtor_hook(const string &in argsJson)
{
    DtorHookGuard guard;
    return "true";
}

string AgentCmd_yield_dtor(const string &in argsJson)
{
    YieldDtor guard;
    return "true";
}

string AgentCmd_count(const string &in argsJson)
{
    int count = ScriptGetInt("provider_loop_dtor_runs", 0);
    if (count == 0)
    {
        return "0";
    }
    if (count == 1)
    {
        return "1";
    }
    if (count == 2)
    {
        return "2";
    }
    if (count == 3)
    {
        return "3";
    }
    return "4";
}
''', encoding="utf-8")
    channel = None
    try:
        (channel, _environment, state_path, state_bytes,
         settings_path, settings_bytes) = _open_provider_channel(
            workdir, dtor_root, "author", "audit2_dtor")
        _provider_load_ok(channel, failures,
                          "provider audit2: load destructor-loop fixture",
                          "loopdtor.as")
        for index, suffix in enumerate(("return", "yield", "exception"),
                                       start=1):
            start = time.monotonic()
            response = channel.request(
                f"script.local_{suffix}", {}, timeout=15)
            elapsed = time.monotonic() - start
            check(f"provider audit2: destructor loop on {suffix} bounded",
                  response.get("ok") is False
                  and response.get("error", {}).get("code")
                      in ("provider_timeout", "provider_error")
                  and elapsed < 8.0,
                  f"elapsed={elapsed:.2f}s response={response}", failures)
            response = channel.request("script.count", {})
            check(f"provider audit2: destructor loop {suffix} ran once",
                  response.get("ok") is True
                  and response.get("result") == index,
                  f"expected {index}, response={response}", failures)
            _provider_state_ok(
                channel, failures,
                f"provider audit2: engine alive after destructor {suffix}")
        start = time.monotonic()
        response = channel.request("script.dtor_hook", {}, timeout=15)
        elapsed = time.monotonic() - start
        check("provider audit2: destructor hook timeout bounded",
              response.get("ok") is False
              and response.get("error", {}).get("code")
                  in ("provider_timeout", "provider_error")
              and elapsed < 8.0,
              f"elapsed={elapsed:.2f}s response={response}", failures)
        _provider_state_ok(
            channel, failures,
            "provider audit2: engine alive after destructor hook timeout")
        start = time.monotonic()
        response = channel.request("script.yield_dtor", {}, timeout=15)
        elapsed = time.monotonic() - start
        check("provider audit2: yielding destructor loop bounded",
              response.get("ok") is False
              and response.get("error", {}).get("code")
                  in ("provider_timeout", "provider_error")
              and elapsed < 8.0,
              f"elapsed={elapsed:.2f}s response={response}", failures)
        _provider_state_ok(
            channel, failures,
            "provider audit2: engine alive after yielding destructor")
        _provider_shutdown(
            channel, failures,
            "provider audit2: destructor-loop shutdown exits 0")
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        check("provider audit2: destructor-loop session aborted", False,
              str(error), failures)
        state_path = settings_path = None
        state_bytes = settings_bytes = b""
    finally:
        if channel is not None:
            channel.close()
    if state_path is not None and settings_path is not None:
        _provider_assert_untouched(
            failures, "provider audit2: destructor-loop settings unchanged",
            settings_path, settings_bytes)
        _provider_assert_untouched(
            failures, "provider audit2: destructor-loop state unchanged",
            state_path, state_bytes)

    hook_root = workdir / "provider_audit2_hook_root"
    hook_root.mkdir()
    (hook_root / "observer.as").write_text(
        r'''string AgentCmd_trigger_delegate(const string &in argsJson)
{
    TriggerHook("provider_delegate_hook");
    return "true";
}

string AgentCmd_trigger_teardown(const string &in argsJson)
{
    TriggerHook("provider_teardown_hook");
    return "true";
}

string AgentCmd_trigger_global_teardown(const string &in argsJson)
{
    TriggerHook("provider_global_teardown_hook");
    return "true";
}

string AgentCmd_trigger_marker(const string &in argsJson)
{
    TriggerHook("provider_marker_hook");
    return "true";
}

string AgentCmd_delegate_ran(const string &in argsJson)
{
    if (ScriptGetInt("provider_delegate_ran", 0) != 0)
    {
        return "true";
    }
    return "false";
}

string AgentCmd_teardown_ran(const string &in argsJson)
{
    if (ScriptGetInt("provider_teardown_ran", 0) != 0)
    {
        return "true";
    }
    return "false";
}

string AgentCmd_throw_ran(const string &in argsJson)
{
    if (ScriptGetInt("provider_throw_ran", 0) != 0)
    {
        return "true";
    }
    return "false";
}

string AgentCmd_marker_ran(const string &in argsJson)
{
    if (ScriptGetInt("provider_marker_ran", 0) != 0)
    {
        return "true";
    }
    return "false";
}

string AgentCmd_clear_flags(const string &in argsJson)
{
    ScriptSetInt("provider_delegate_ran", 0);
    ScriptSetInt("provider_teardown_ran", 0);
    ScriptSetInt("provider_throw_ran", 0);
    ScriptSetInt("provider_marker_ran", 0);
    return "true";
}
''', encoding="utf-8")
    (hook_root / "hook_bad.as").write_text(
        r'''void ProviderThrowingHook()
{
    ScriptSetInt("provider_throw_ran", 1);
    int zero = 0;
    int boom = 1 / zero;
}

void ProviderMarkerHook()
{
    ScriptSetInt("provider_marker_ran", 1);
}

string AgentCmd_install_throw(const string &in argsJson)
{
    Hook("provider_throw_hook", ProviderThrowingHook);
    Hook("provider_marker_hook", ProviderMarkerHook);
    return "true";
}

string AgentCmd_trigger_both(const string &in argsJson)
{
    TriggerHook("provider_throw_hook");
    TriggerHook("provider_marker_hook");
    return "true";
}

string AgentCmd_recover_marker(const string &in argsJson)
{
    TriggerHook("provider_marker_hook");
    return "true";
}
''', encoding="utf-8")
    owner_path = hook_root / "owner.as"
    owner_path.write_text(
        r'''class DelegateOwner
{
    DelegateOwner()
    {
    }

    void OnDelegate()
    {
        ScriptSetInt("provider_delegate_ran", 1);
    }
}

void ProviderTeardownHook()
{
    ScriptSetInt("provider_teardown_ran", 1);
}

class TeardownOwner
{
    TeardownOwner()
    {
    }

    ~TeardownOwner()
    {
        Hook("provider_teardown_hook", ProviderTeardownHook);
    }
}

class GlobalTeardownOwner
{
    GlobalTeardownOwner()
    {
    }

    ~GlobalTeardownOwner()
    {
        Hook("provider_global_teardown_hook", ProviderTeardownHook);
    }
}

GlobalTeardownOwner gProviderTeardownOwner;

string AgentCmd_install_delegate(const string &in argsJson)
{
    DelegateOwner@ owner = DelegateOwner();
    HOOKCALLBACK@ callback = HOOKCALLBACK(owner.OnDelegate);
    Hook("provider_delegate_hook", callback);
    return "true";
}

string AgentCmd_arm_teardown(const string &in argsJson)
{
    TeardownOwner owner;
    return "true";
}
''', encoding="utf-8")
    channel = None
    stamp_box = [int(time.time())]
    try:
        (channel, _environment, state_path, state_bytes,
         settings_path, settings_bytes) = _open_provider_channel(
            workdir, hook_root, "author", "audit2_hooks")
        _provider_load_ok(channel, failures,
                          "provider audit2: load hook observer",
                          "observer.as")
        _provider_load_ok(channel, failures,
                          "provider audit2: load throwing hook fixture",
                          "hook_bad.as")
        response = channel.request("script.install_throw", {})
        check("provider audit2: throwing hooks installed",
              response.get("ok") is True
              and response.get("result") is True,
              f"response={response}", failures)
        _provider_error_check(
            channel, failures,
            "provider audit2: throwing hook returns provider_error",
            "script.trigger_both", {}, "provider_error")
        response = channel.request("script.throw_ran", {})
        check("provider audit2: throwing hook ran before exception",
              response.get("ok") is True
              and response.get("result") is True,
              f"response={response}", failures)
        response = channel.request("script.marker_ran", {})
        check("provider audit2: hook after throwing hook did not run",
              response.get("ok") is True
              and response.get("result") is False,
              f"response={response}", failures)
        response = channel.request("script.recover_marker", {})
        check("provider audit2: marker hook still callable after error",
              response.get("ok") is True
              and response.get("result") is True,
              f"response={response}", failures)
        response = channel.request("script.marker_ran", {})
        check("provider audit2: marker hook ran after recovery",
              response.get("ok") is True
              and response.get("result") is True,
              f"response={response}", failures)

        _provider_load_ok(channel, failures,
                          "provider audit2: load hook-owner fixture",
                          "owner.as")
        response = channel.request("script.install_delegate", {})
        check("provider audit2: delegate hook installed",
              response.get("ok") is True,
              f"response={response}", failures)
        response = channel.request("script.arm_teardown", {})
        check("provider audit2: local destructor hook armed",
              response.get("ok") is True,
              f"response={response}", failures)
        channel.request("script.clear_flags", {})
        channel.request("script.trigger_delegate", {})
        response = channel.request("script.delegate_ran", {})
        check("provider audit2: delegate hook fires before reload",
              response.get("ok") is True
              and response.get("result") is True,
              f"response={response}", failures)
        channel.request("script.trigger_teardown", {})
        response = channel.request("script.teardown_ran", {})
        check("provider audit2: local teardown hook fires before reload",
              response.get("ok") is True
              and response.get("result") is True,
              f"response={response}", failures)

        channel.request("script.clear_flags", {})
        replace_source(
            owner_path,
            'string AgentCmd_ping(const string &in argsJson)\n'
            '{\n'
            '    return "true";\n'
            '}\n', stamp_box)
        response = _provider_wait_result(
            channel, "script.ping", {}, True, timeout=12)
        check("provider audit2: hook-owner reload completes",
              response is not None and response.get("ok") is True
              and response.get("result") is True,
              f"response={response}", failures)
        channel.request("script.clear_flags", {})
        channel.request("script.trigger_delegate", {})
        response = channel.request("script.delegate_ran", {})
        check("provider audit2: delegate hook removed on reload",
              response.get("ok") is True
              and response.get("result") is False,
              f"response={response}", failures)
        channel.request("script.trigger_teardown", {})
        response = channel.request("script.teardown_ran", {})
        check("provider audit2: teardown hook removed on reload",
              response.get("ok") is True
              and response.get("result") is False,
              f"response={response}", failures)
        channel.request("script.trigger_global_teardown", {})
        response = channel.request("script.teardown_ran", {})
        check("provider audit2: destructor-registered hook removed",
              response.get("ok") is True
              and response.get("result") is False,
              f"response={response}", failures)
        _provider_shutdown(
            channel, failures,
            "provider audit2: hook-ownership session shutdown exits 0")
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        check("provider audit2: hook-ownership session aborted", False,
              str(error), failures)
        state_path = settings_path = None
        state_bytes = settings_bytes = b""
    finally:
        if channel is not None:
            channel.close()
    if state_path is not None and settings_path is not None:
        _provider_assert_untouched(
            failures, "provider audit2: hook-ownership settings unchanged",
            settings_path, settings_bytes)
        _provider_assert_untouched(
            failures, "provider audit2: hook-ownership state unchanged",
            state_path, state_bytes)

    global_dtor_source = (
        'class GlobalLoopDtor\n'
        '{\n'
        '    GlobalLoopDtor()\n'
        '    {\n'
        '    }\n'
        '\n'
        '    ~GlobalLoopDtor()\n'
        '    {\n'
        '        int spins = 0;\n'
        '        while (spins >= 0)\n'
        '        {\n'
        '            spins = spins + 1;\n'
        '        }\n'
        '    }\n'
        '}\n'
        '\n'
        'GlobalLoopDtor gGlobalLoopDtor;\n'
        '\n'
        'string AgentCmd_ping(const string &in argsJson)\n'
        '{\n'
        '    return "true";\n'
        '}\n')
    global_root = workdir / "provider_audit2_global_root"
    global_root.mkdir()
    global_path = global_root / "global_loop.as"
    global_path.write_text(global_dtor_source, encoding="utf-8")
    channel = None
    stamp_box = [int(time.time())]
    try:
        (channel, _environment, state_path, state_bytes,
         settings_path, settings_bytes) = _open_provider_channel(
            workdir, global_root, "author", "audit2_global")
        _provider_load_ok(channel, failures,
                          "provider audit2: load global-destructor fixture",
                          "global_loop.as")
        response = channel.request("script.ping", {})
        check("provider audit2: global destructor initialized",
              response.get("ok") is True
              and response.get("result") is True,
              f"response={response}", failures)
        replace_source(
            global_path,
            'string AgentCmd_after(const string &in argsJson)\n'
            '{\n'
            '    return "true";\n'
            '}\n', stamp_box)
        response = _provider_wait_result(
            channel, "script.after", {}, True, timeout=12)
        check("provider audit2: reload bounds global destructor loop",
              response is not None and response.get("ok") is True
              and response.get("result") is True,
              f"response={response}", failures)
        _provider_state_ok(
            channel, failures,
            "provider audit2: engine alive after global destructor reload")
        _provider_shutdown(
            channel, failures,
            "provider audit2: global-destructor reload shutdown exits 0")
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        check("provider audit2: global-destructor reload aborted", False,
              str(error), failures)
        state_path = settings_path = None
        state_bytes = settings_bytes = b""
    finally:
        if channel is not None:
            channel.close()
    if state_path is not None and settings_path is not None:
        _provider_assert_untouched(
            failures, "provider audit2: global-destructor settings unchanged",
            settings_path, settings_bytes)
        _provider_assert_untouched(
            failures, "provider audit2: global-destructor state unchanged",
            state_path, state_bytes)

    shutdown_root = workdir / "provider_audit2_shutdown_root"
    shutdown_root.mkdir()
    (shutdown_root / "global_shutdown.as").write_text(
        global_dtor_source, encoding="utf-8")
    channel = None
    try:
        (channel, _environment, state_path, state_bytes,
         settings_path, settings_bytes) = _open_provider_channel(
            workdir, shutdown_root, "author", "audit2_shutdown")
        _provider_load_ok(channel, failures,
                          "provider audit2: load shutdown-destructor fixture",
                          "global_shutdown.as")
        response = channel.request("script.ping", {})
        check("provider audit2: shutdown global destructor initialized",
              response.get("ok") is True
              and response.get("result") is True,
              f"response={response}", failures)
        start = time.monotonic()
        ok = _provider_shutdown(
            channel, failures,
            "provider audit2: shutdown bounds global destructor loop",
            timeout=8)
        elapsed = time.monotonic() - start
        check("provider audit2: shutdown with destructor loop is prompt",
              ok and elapsed < 8.0,
              f"elapsed={elapsed:.2f}s", failures)
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        check("provider audit2: shutdown-destructor session aborted", False,
              str(error), failures)
        state_path = settings_path = None
        state_bytes = settings_bytes = b""
    finally:
        if channel is not None:
            channel.close()
    if state_path is not None and settings_path is not None:
        _provider_assert_untouched(
            failures, "provider audit2: shutdown-destructor settings unchanged",
            settings_path, settings_bytes)
        _provider_assert_untouched(
            failures, "provider audit2: shutdown-destructor state unchanged",
            state_path, state_bytes)

    gc_root = workdir / "provider_audit2_gc_root"
    gc_root.mkdir()
    (gc_root / "observer.as").write_text(
        r'''string AgentCmd_dtor_runs(const string &in argsJson)
{
    int count = ScriptGetInt("provider_cycle_dtor_runs", 0);
    if (count == 0)
    {
        return "0";
    }
    if (count == 1)
    {
        return "1";
    }
    return "many";
}
''', encoding="utf-8")
    (gc_root / "cycle.as").write_text(
        r'''class CycleNode
{
    CycleNode@ next;
    CycleNode()
    {
    }

    ~CycleNode()
    {
        ScriptSetInt("provider_cycle_dtor_runs",
            ScriptGetInt("provider_cycle_dtor_runs", 0) + 1);
        Quit(7);
    }
}

string AgentCmd_make_cycle(const string &in argsJson)
{
    CycleNode@ a = CycleNode();
    CycleNode@ b = CycleNode();
    @a.next = b;
    @b.next = a;
    CycleNode@ c = CycleNode();
    CycleNode@ d = CycleNode();
    @c.next = d;
    @d.next = c;
    return "true";
}
''', encoding="utf-8")
    (gc_root / "broken.as").write_text("this is not valid;\n", encoding="utf-8")
    channel = None
    try:
        (channel, _environment, state_path, state_bytes,
         settings_path, settings_bytes) = _open_provider_channel(
            workdir, gc_root, "author", "audit2_gc")
        _provider_load_ok(channel, failures,
                          "provider audit2: load gc observer",
                          "observer.as")
        _provider_load_ok(channel, failures,
                          "provider audit2: load cyclic fixture",
                          "cycle.as")
        response = channel.request("script.make_cycle", {})
        check("provider audit2: cyclic objects created",
              response.get("ok") is True
              and response.get("result") is True,
              f"response={response}", failures)
        response = channel.request("script.dtor_runs", {})
        check("provider audit2: cyclic destructors still deferred",
              response.get("ok") is True
              and response.get("result") == 0,
              f"response={response}", failures)
        _provider_error_check(
            channel, failures,
            "provider audit2: rejected load leaves deferred garbage alone",
            "script.load", {"path": "broken.as"}, "provider_error")
        response = channel.request("script.dtor_runs", {})
        check("provider audit2: rejected load ran no deferred destructor",
              response.get("ok") is True
              and response.get("result") == 0,
              f"response={response}", failures)
        _provider_state_ok(
            channel, failures,
            "provider audit2: engine alive after rejected load with garbage")
        _provider_shutdown(
            channel, failures,
            "provider audit2: gc-isolation shutdown exits 0")
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        check("provider audit2: gc-isolation session aborted", False,
              str(error), failures)
        state_path = settings_path = None
        state_bytes = settings_bytes = b""
    finally:
        if channel is not None:
            channel.close()
    if state_path is not None and settings_path is not None:
        _provider_assert_untouched(
            failures, "provider audit2: gc-isolation settings unchanged",
            settings_path, settings_bytes)
        _provider_assert_untouched(
            failures, "provider audit2: gc-isolation state unchanged",
            state_path, state_bytes)


def main():
    global SETTINGS_SEED
    if not BIN.is_file():
        print("SCRIPTING_CHECK: missing build/scripting/gX_build — run "
              "make check-scripting", file=sys.stderr)
        return 1

    SCRATCH.mkdir(parents=True, exist_ok=True)
    failures = []
    print("SCRIPTING_CHECK: opt-in shell probes")
    with tempfile.TemporaryDirectory(prefix="scripting_check_",
                                     dir=str(SCRATCH)) as temporary:
        workdir = Path(temporary)
        SETTINGS_SEED = workdir / "settings.json"
        SETTINGS_SEED.write_text("{}\n", encoding="utf-8")
        probe_module(workdir, failures)
        probe_pack(workdir, failures)
        probe_fail(workdir, failures)
        probe_sleep(workdir, failures)
        probe_scene_hooks(workdir, failures)
        probe_hot_reload(workdir, failures)
        probe_scan(workdir, failures)
        probe_mod_scan(workdir, failures)
        probe_dom_click(workdir, failures)
        probe_debugger(workdir, failures)
        probe_state_persistence(workdir, failures)
        probe_script_panel(workdir, failures)
        probe_console_exec(workdir, failures)
        probe_console_script(workdir, failures)
        probe_console_panel(workdir, failures)
        probe_tour_apis(workdir, failures)
        probe_camera_rail(workdir, failures)
        probe_tour_demo(workdir, failures)
        probe_synth_apis(workdir, failures)
        probe_opx_pad_apis(workdir, failures)
        probe_textwriter_apis(workdir, failures)
        probe_overlay_apis(workdir, failures)
        probe_raymarch_apis(workdir, failures)
        probe_pp_apis(workdir, failures)
        probe_synth_demo(workdir, failures)
        probe_opx_pad_demo(workdir, failures)
        probe_opx_bell_demo(workdir, failures)
        probe_ident_demo(workdir, failures)
        probe_stage_demo(workdir, failures)
        probe_markup_bridge(workdir, failures)
        probe_agent_provider(workdir, failures)
        probe_agent_provider_explicit_state(workdir, failures)
        probe_agent_provider_global_init(workdir, failures)
        probe_agent_provider_nested_hooks(workdir, failures)
        probe_agent_provider_destructors(workdir, failures)
        probe_agent_provider_retry_cleanup(workdir, failures)
        probe_agent_provider_script_capacity(workdir, failures)
        probe_agent_provider_command_capacity(workdir, failures)
        probe_agent_provider_utf8_description(workdir, failures)
        probe_agent_provider_results(workdir, failures)
        probe_agent_provider_socket(workdir, failures)
        probe_agent_provider_hot_reload(workdir, failures)
        probe_agent_provider_timeout_overrides(workdir, failures)
        probe_agent_provider_audit2(workdir, failures)

    if failures:
        print(f"SCRIPTING_CHECK: FAIL ({len(failures)}): {', '.join(failures)}")
        return 1
    print("SCRIPTING_CHECK: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
