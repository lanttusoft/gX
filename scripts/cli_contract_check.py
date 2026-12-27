#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: public CLI contract — help is success, unknown/missing options fail
#   closed, and the fresh-install rule is discoverable in help and the
#   getting-started page. Display-free; the failures happen before boot.

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import audit_common as audit


TIMEOUT = 120
DEBUG_LINES = ("parsing arguments...", "args: case", "-> option", "done.")


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def run(args):
    environment = dict(os.environ)
    environment.update({
        "GX_NO_SETTINGS_SAVE": "1",
        "GX_SKIP_TESTS": "1",
        "GX_AUDIT_WINDOW": "hidden",
    })
    return subprocess.run([str(audit.BIN), *args], cwd=audit.ROOT,
        env=environment, text=True, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, timeout=TIMEOUT)


def require_parse_failure(args, label, needles=(), alternatives=()):
    result = run(args)
    text = audit.strip_ansi(result.stdout or "")
    require(result.returncode != 0, f"{label} exited 0")
    require("gX_Scene: switched" not in text,
        f"{label} still booted the engine")
    for needle in needles:
        require(needle in text,
            f"{label} message did not mention {needle!r}: "
            f"{text[-300:]!r}")
    if alternatives:
        require(any(needle in text for needle in alternatives),
            f"{label} message was unclear: {text[-300:]!r}")
    return text


#[ai: idea=GX-I339] read-only query descriptors and tools availability coverage.
#[ai: idea=GX-I340] command audit descriptor, fresh query and batch audit checks.
#[ai: idea=GX-I341] module query descriptor coverage.
def main():
    if not audit.BIN.is_file():
        print("CLI_CONTRACT: missing binary", file=sys.stderr)
        return 1
    try:
        help_run = run(["--help"])
        require(help_run.returncode == 0,
            f"--help exited {help_run.returncode}, expected 0")
        help_text = audit.strip_ansi(help_run.stdout or "")
        require("Usage:" in help_text, "--help did not print usage")
        require("--title" in help_text and "--gfx" in help_text,
            "--help did not list the front-door scene flags")
        require("resources/settings.json" in help_text,
            "--help did not explain the fresh-install rule")
        require("--logLevel" in help_text and "warning" in help_text
            and "--log-level" in help_text,
            "--help did not document named warning log levels")
        require("--agent-query" in help_text and "--agent-file" in help_text
            and "--agent-stdio" in help_text
            and "--agent-socket" in help_text
            and "--agent-capability" in help_text,
            "--help did not document the dev-only agent protocol flags")
        require("unix" in help_text.lower() and "pipe" in help_text.lower(),
            "--help did not document --agent-socket endpoint semantics")
        for line in DEBUG_LINES:
            require(line not in help_text,
                f"--help leaked parser debug line: {line!r}")

        bad_run = run(["--definitely-not-a-flag"])
        bad_text = audit.strip_ansi(bad_run.stdout or "")
        require(bad_run.returncode != 0,
            "unknown option exited 0; a typo must fail closed")
        require("unknown option" in bad_text and "run --help" in bad_text,
            f"unknown option message was not actionable: {bad_text[-300:]!r}")
        require("gX_Scene: switched" not in bad_text,
            "unknown option still booted the engine")

        missing_run = run(["--screenWidth"])
        missing_text = audit.strip_ansi(missing_run.stdout or "")
        require(missing_run.returncode != 0,
            "missing option argument exited 0")
        require("missing argument" in missing_text
            or "unknown option" in missing_text,
            f"missing option argument message was unclear: {missing_text[-300:]!r}")

        #ai: required_argument must not swallow the next flag as a markup path.
        tools_missing = run(["--tools", "--screenWidth", "1024"])
        tools_text = audit.strip_ansi(tools_missing.stdout or "")
        require(tools_missing.returncode != 0,
            "missing --tools value exited 0")
        require("--tools" in tools_text and "markup path" in tools_text,
            f"--tools missing-value message was unclear: {tools_text[-300:]!r}")
        require("gX_Scene: switched" not in tools_text,
            "missing --tools value still booted the engine")

        bad_level = run(["--logLevel", "banana"])
        bad_level_text = audit.strip_ansi(bad_level.stdout or "")
        require(bad_level.returncode != 0,
            "invalid --logLevel exited 0")
        require("--logLevel" in bad_level_text
            and "warning" in bad_level_text,
            f"invalid --logLevel message was not actionable: "
            f"{bad_level_text[-300:]!r}")
        require("gX_Scene: switched" not in bad_level_text,
            "invalid --logLevel still booted the engine")

        alias_help = run(["--log-level", "warning", "--help"])
        require(alias_help.returncode == 0,
            "--log-level alias did not accept a named level")
        numeric_help = run(["--logLevel", "9", "--help"])
        require(numeric_help.returncode == 0,
            "--logLevel no longer accepts numeric enum values")

        warning_run = run(["--logLevel", "warning", "--test-only"])
        warning_text = audit.strip_ansi(warning_run.stdout or "")
        require(warning_run.returncode == 0,
            f"warning-level test-only run exited {warning_run.returncode}")
        for level in ("[ TRACE", "[TRACE2", "[ DEBUG", "[ INFO ",
                      "[NOTICE", "[GREEN ", "[MAGENTA"):
            require(level not in warning_text,
                f"warning level leaked {level!r} output")
        require("[ WARN " in warning_text or "[ERROR!" in warning_text,
            "warning level suppressed its own warning/error output")

        with tempfile.TemporaryDirectory(prefix="gx_cli_agent_",
                                         dir="/tmp/opencode") as temporary:
            work = Path(temporary)
            hello_out = work / "hello.jsonl"
            hello_run = run(["--logLevel", "none", "--agent-query", "hello",
                "--agent-out", str(hello_out)])
            require(hello_run.returncode == 0,
                f"agent-query hello exited {hello_run.returncode}")
            hello_docs = [json.loads(line) for line in
                          hello_out.read_text(encoding="utf-8").splitlines()]
            require(len(hello_docs) == 1
                and hello_docs[0].get("schema") == 1
                and hello_docs[0].get("id") == "query"
                and hello_docs[0].get("command") == "hello"
                and hello_docs[0].get("ok") is True
                and hello_docs[0].get("result", {}).get("protocol")
                    == "gX-agent"
                and hello_docs[0].get("result", {}).get("engine", {}).get(
                    "version"),
                "agent-query hello response malformed")

            scenes_out = work / "scenes.jsonl"
            scenes_run = run(["--logLevel", "none", "--agent-query", "scenes",
                "--agent-out", str(scenes_out)])
            require(scenes_run.returncode == 0,
                f"agent-query scenes exited {scenes_run.returncode}")
            scenes_docs = [json.loads(line) for line in
                           scenes_out.read_text(encoding="utf-8").splitlines()]
            require(scenes_docs and scenes_docs[0].get("ok") is True
                and len(scenes_docs[0].get("result", [])) >= 10,
                "agent-query scenes response malformed")

            caps_out = work / "capabilities.jsonl"
            caps_run = run(["--logLevel", "none", "--agent-query",
                "capabilities", "--agent-capability", "author",
                "--agent-out", str(caps_out)])
            require(caps_run.returncode == 0,
                f"agent-query capabilities exited {caps_run.returncode}")
            caps_docs = [json.loads(line) for line in
                         caps_out.read_text(encoding="utf-8").splitlines()]
            caps_result = caps_docs[0].get("result", {}) if caps_docs else {}
            caps_limits = caps_result.get("limits", {})
            caps_provider = caps_result.get("provider", {})
            require(caps_docs and caps_docs[0].get("ok") is True
                and caps_result.get("read_only") is True
                and caps_result.get("writable") is False
                and caps_result.get("transport") == "cli-query"
                and caps_limits.get("max_line_bytes") == 8192
                and caps_limits.get("max_requests_per_frame") == 8
                and caps_limits.get("max_audit_entries") == 32,
                "agent capability metadata did not reflect query transport")
            require(caps_provider.get("name") == "script"
                and caps_provider.get("available") is False
                and caps_provider.get("commands") == []
                and caps_provider.get("maxCommands") == 16
                and caps_provider.get("maxScripts") == 8
                and caps_provider.get("maxResultBytes") == 32768,
                f"agent provider metadata malformed: {caps_provider}")
            require(caps_limits.get("max_provider_commands") == 16
                and caps_limits.get("max_provider_scripts") == 8
                and caps_limits.get("max_provider_result_bytes") == 32768,
                f"agent provider limits malformed: {caps_limits}")
            caps_commands = caps_result.get("commands", [])
            require("resources" in caps_commands
                and "editor.state" in caps_commands
                and "modules" in caps_commands
                and "audit.recent" in caps_commands,
                "read-only resource/editor/module/audit queries missing from "
                f"capabilities: {caps_commands}")
            require("script.load" not in caps_commands
                and not any(str(name).startswith("script.")
                            for name in caps_commands),
                "unavailable script commands leaked into capabilities: "
                f"{caps_commands}")

            commands_out = work / "commands.jsonl"
            commands_run = run(["--logLevel", "none", "--agent-query",
                "commands", "--agent-out", str(commands_out)])
            require(commands_run.returncode == 0,
                f"agent-query commands exited {commands_run.returncode}")
            command_docs = [json.loads(line) for line in
                            commands_out.read_text(encoding="utf-8").splitlines()]
            commands = command_docs[0].get("result", []) \
                if command_docs else []
            by_name = {entry.get("name"): entry for entry in commands}
            require(by_name.get("scene.switch", {}).get("channelOnly") is True
                and by_name.get("scene.switch", {}).get("readOnly") is False
                and by_name.get("scene.switch", {}).get("requiredCapability")
                    == "author"
                and by_name.get("hello", {}).get("readOnly") is True,
                "agent command descriptors malformed")
            load_descriptor = by_name.get("script.load", {})
            require(
                load_descriptor.get("requiresRuntime") is True
                and load_descriptor.get("channelOnly") is True
                and load_descriptor.get("readOnly") is False
                and load_descriptor.get("requiredCapability") == "author"
                and load_descriptor.get("provider") == "script"
                and load_descriptor.get("available") is False,
                f"script.load descriptor malformed: {load_descriptor}")
            require(
                all(entry.get("provider") in ("builtin", "script")
                    and isinstance(entry.get("available"), bool)
                    for entry in commands)
                and by_name.get("hello", {}).get("provider") == "builtin"
                and by_name.get("hello", {}).get("available") is True
                and by_name.get("scene.switch", {}).get("provider") == "builtin"
                and by_name.get("scene.switch", {}).get("available") is True
                and not any(str(entry.get("name") or "").startswith("script.")
                            and entry.get("name") != "script.load"
                            for entry in commands),
                "builtin/dynamic command provider metadata malformed")
            for name in ("resources", "editor.state", "modules"):
                descriptor = by_name.get(name, {})
                require(
                    descriptor.get("requiresRuntime") is True
                    and descriptor.get("channelOnly") is False
                    and descriptor.get("readOnly") is True
                    and descriptor.get("requiredCapability") == "observe"
                    and descriptor.get("provider") == "builtin"
                    and descriptor.get("available") is True,
                    f"{name} descriptor malformed: {descriptor}")
            audit_descriptor = by_name.get("audit.recent", {})
            require(
                audit_descriptor.get("requiresRuntime") is False
                and audit_descriptor.get("channelOnly") is False
                and audit_descriptor.get("readOnly") is True
                and audit_descriptor.get("requiredCapability") == "observe"
                and audit_descriptor.get("provider") == "builtin"
                and audit_descriptor.get("available") is True,
                f"audit.recent descriptor malformed: {audit_descriptor}")

            audit_out = work / "audit.jsonl"
            audit_run = run(["--logLevel", "none", "--agent-query",
                "audit.recent", "--agent-out", str(audit_out)])
            require(audit_run.returncode == 0,
                f"agent-query audit.recent exited {audit_run.returncode}")
            audit_docs = [json.loads(line) for line in
                          audit_out.read_text(encoding="utf-8").splitlines()]
            audit_result = audit_docs[0].get("result", {}) \
                if audit_docs else {}
            require(audit_docs and audit_docs[0].get("ok") is True
                and audit_result.get("capacity") == 32
                and audit_result.get("count") == 0
                and audit_result.get("entries") == [],
                f"fresh agent audit.recent malformed: {audit_result}")

            tools_out = work / "tools.jsonl"
            tools_run = run(["--logLevel", "none", "--agent-query", "tools",
                "--agent-out", str(tools_out)])
            require(tools_run.returncode == 0,
                f"agent-query tools exited {tools_run.returncode}")
            tool_docs = [json.loads(line) for line in
                         tools_out.read_text(encoding="utf-8").splitlines()]
            tools = tool_docs[0].get("result", []) if tool_docs else []
            tools_by_id = {entry.get("id"): entry for entry in tools}
            require(len(tools) >= 14
                and all(isinstance(entry.get("available"), bool)
                        for entry in tools)
                and tools_by_id.get("editor", {}).get("available") is True
                and tools_by_id.get("rail", {}).get("available") is False
                and tools_by_id.get("script", {}).get("available") is False,
                f"agent tools availability metadata malformed: {tools}")

            bad_out = work / "bad.jsonl"
            bad_run = run(["--logLevel", "none", "--agent-query", "bogus",
                "--agent-out", str(bad_out)])
            require(bad_run.returncode != 0,
                "agent-query bogus exited 0")
            bad_docs = [json.loads(line) for line in
                        bad_out.read_text(encoding="utf-8").splitlines()]
            require(bad_docs and bad_docs[0].get("ok") is False
                and bad_docs[0].get("error", {}).get("code")
                    == "unknown_command",
                "agent-query unknown command response malformed")

            batch = work / "commands.json"
            batch.write_text(json.dumps({"schema": 1, "commands": [
                {"id": "a", "command": "hello"},
                {"id": "b", "command": "settings.schema"},
                {"id": "c", "command": "audit.recent"},
            ]}), encoding="utf-8")
            batch_out = work / "batch.jsonl"
            batch_run = run(["--logLevel", "none", "--agent-file", str(batch),
                "--agent-out", str(batch_out)])
            require(batch_run.returncode == 0,
                f"agent-file batch exited {batch_run.returncode}")
            batch_docs = [json.loads(line) for line in
                          batch_out.read_text(encoding="utf-8").splitlines()]
            batch_audit = batch_docs[2].get("result", {}) \
                if len(batch_docs) > 2 else {}
            batch_entries = batch_audit.get("entries", [])
            require([doc.get("id") for doc in batch_docs]
                    == ["a", "b", "c"]
                and all(doc.get("ok") is True for doc in batch_docs)
                and isinstance(batch_docs[1].get("result"), list)
                and len(batch_docs[1]["result"]) >= 20
                and batch_audit.get("capacity") == 32
                and batch_audit.get("count") == 2
                and [entry.get("command") for entry in batch_entries]
                    == ["hello", "settings.schema"]
                and [entry.get("id") for entry in batch_entries]
                    == ["a", "b"]
                and all(entry.get("transport") == "cli-command-file"
                        and entry.get("client") == 0
                        and entry.get("capability") == "observe"
                        and entry.get("provider") == "builtin"
                        and entry.get("readOnly") is True
                        and entry.get("ok") is True
                        and entry.get("error") == ""
                        for entry in batch_entries),
                "agent-file batch responses or audit malformed")

            missing_out = work / "missing.jsonl"
            missing_run = run(["--logLevel", "none", "--agent-file",
                str(work / "missing.json"), "--agent-out", str(missing_out)])
            require(missing_run.returncode != 0,
                "missing agent command file exited 0")
            missing_docs = [json.loads(line) for line in
                            missing_out.read_text(encoding="utf-8").splitlines()]
            require(missing_docs
                and missing_docs[0].get("error", {}).get("code")
                    == "invalid_file",
                "missing agent file response malformed")

            #ai: GX-I338 slice 4 — --agent-socket parses display-free and
            #   shares the dev-only agent mode conflicts/validation.
            socket_endpoint = str(work / "agent.sock")
            socket_conflicts = (
                ("--agent-stdio", ["--agent-socket", socket_endpoint,
                                   "--agent-stdio"]),
                ("--agent-query", ["--agent-socket", socket_endpoint,
                                   "--agent-query", "hello"]),
                ("--agent-file", ["--agent-socket", socket_endpoint,
                                  "--agent-file", str(batch)]),
                ("--agent-out", ["--agent-socket", socket_endpoint,
                                 "--agent-out", str(work / "socket.jsonl")]),
            )
            for flag, args in socket_conflicts:
                text = require_parse_failure(
                    args, f"socket/{flag}",
                    alternatives=("--agent-socket", flag))
                require("cannot be combined" in text
                    or "mutually exclusive" in text,
                    f"socket/{flag} conflict message was unclear: "
                    f"{text[-300:]!r}")
            require_parse_failure(
                ["--agent-socket", socket_endpoint, "--color-code", "test"],
                "socket/color-code", ("color-code",))
            require_parse_failure(
                ["--agent-socket", socket_endpoint, "--test-only"],
                "socket/test-only", ("test-only",))
            require_parse_failure(
                ["--agent-socket", socket_endpoint,
                 "--agent-capability", "banana"],
                "socket/bad-capability", ("observe or author",))
            socket_cap_test = require_parse_failure(
                ["--agent-socket", socket_endpoint,
                 "--agent-capability", "author", "--test-only"],
                "socket/capability+test-only")
            require("requires an agent mode" not in socket_cap_test,
                "socket capability still reported a missing agent mode: "
                f"{socket_cap_test[-300:]!r}")
            require("test-only" in socket_cap_test
                and "cannot be combined" in socket_cap_test,
                "socket capability/test-only conflict was unclear: "
                f"{socket_cap_test[-300:]!r}")
            missing_socket = require_parse_failure(
                ["--agent-socket"], "missing --agent-socket value")
            require("missing argument" in missing_socket
                or "unknown option" in missing_socket
                or "--agent-socket" in missing_socket,
                "missing --agent-socket value message was unclear: "
                f"{missing_socket[-300:]!r}")
            require_parse_failure(
                ["--agent-socket", ""], "empty --agent-socket endpoint",
                alternatives=("--agent-socket", "endpoint", "path"))
            require_parse_failure(
                ["--agent-socket", "--screenWidth", "1024"],
                "flag-like --agent-socket endpoint",
                alternatives=("--agent-socket", "endpoint",
                              "missing argument"))

        conflict = run(["--agent-query", "hello", "--agent-file", "x.json"])
        require(conflict.returncode != 0,
            "conflicting agent query/file flags exited 0")
        require("mutually exclusive" in audit.strip_ansi(
            conflict.stdout or ""),
            "conflicting agent flags did not fail with a clear message")
        stdio_conflict = run(["--agent-stdio", "--agent-query", "hello"])
        require(stdio_conflict.returncode != 0,
            "conflicting agent stdio/query flags exited 0")
        require("--agent-stdio" in audit.strip_ansi(
            stdio_conflict.stdout or ""),
            "agent stdio conflict did not name the flag")
        bad_capability = run(["--agent-query", "hello",
            "--agent-capability", "banana"])
        require(bad_capability.returncode != 0,
            "invalid agent capability exited 0")
        require("observe or author" in audit.strip_ansi(
            bad_capability.stdout or ""),
            "invalid agent capability message unclear")
        missing_mode = run(["--agent-capability", "author"])
        require(missing_mode.returncode != 0,
            "agent capability without mode exited 0")
        color_conflict = run(["--agent-query", "hello",
            "--color-code", "test"])
        require(color_conflict.returncode != 0,
            "agent query with color-code presentation exited 0")
        require("color-code" in audit.strip_ansi(
            color_conflict.stdout or ""),
            "agent/color-code conflict message unclear")

        page = audit.ROOT / "docs" / "getting_started.md"
        require(page.is_file(), "docs/getting_started.md is missing")
        page_text = page.read_text(encoding="utf-8")
        require("fresh tree" in page_text and "--title" in page_text,
            "getting-started page does not explain the first-run choice")
    except (OSError, subprocess.SubprocessError, RuntimeError) as error:
        print(f"CLI_CONTRACT: FAIL — {error}", file=sys.stderr)
        return 1
    print("CLI_CONTRACT: PASS help exits 0, unknown/missing "
        "options fail closed, named warning log level filters "
        "lower levels, first-run rule documented, offline agent "
        "queries/command files structured, agent-socket parse "
        "conflicts/validation checks passed; transport/"
        "capability/provider metadata and color-code conflict checked")
    return 0


if __name__ == "__main__":
    sys.exit(main())
