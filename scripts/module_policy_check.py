#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

# [ai: idea=GX-I273] native-module trust-policy check (Astra hardening A1):
#   static source/package policy plus optional Linux runtime probes for
#   ordinary startup, explicit --module/GX_MODULE opt-in, disabled optional
#   feature warning, incompatible ABI, missing explicit module and clean
#   package contents. Native module code is operator-trusted; ABI handshake is
#   not trust or sandboxing. No gate matrix or certification claim.
"""Verify the native-module trust and clean-package policy."""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

import windows_portable


ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "build" / "gX_build"
MODULE = ROOT / "build" / "labs" / "gx_devcube.so"
AUTOLOAD_GUARD = "#if defined(GX_MODULE_AUTOLOAD) && GX_MODULE_AUTOLOAD"
ALLOWED_MODULES = frozenset({"modules/module_exports.txt"})
ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
BAD_ABI_SOURCE = (
    "#include <stdint.h>\n"
    "uint32_t gX_Module_ABI(void) { return 999u; }\n"
    "int32_t gX_Module_Entry(void *host) { (void)host; return 0; }\n"
)


def read(relative, root=ROOT):
    return (Path(root) / relative).read_text(encoding="utf-8",
                                             errors="replace")


def tracked_files(root=ROOT):
    result = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True)
    return sorted(name for name in result.stdout.decode(
        "utf-8", "surrogateescape").split("\0") if name)


def guarded_by_autoload(text, needle):
    stack = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#if"):
            stack.append("GX_MODULE_AUTOLOAD" in stripped
                         and "defined" in stripped)
        elif stripped.startswith("#else"):
            continue
        elif stripped.startswith("#endif"):
            if stack:
                stack.pop()
        if needle in line and any(stack):
            return True
    return False


def static_findings(root=ROOT, tracked=None):
    root = Path(root)
    findings = []
    cmake = read("CMakeLists.txt", root)
    if not re.search(
            r"(?m)^option\(GX_MODULE_AUTOLOAD\b[^\n]*\bOFF\)$", cmake):
        findings.append(
            "CMake option GX_MODULE_AUTOLOAD must exist and default OFF")
    if ('if(GX_MODULE_AUTOLOAD AND NOT GX_PROFILE STREQUAL '
            '"development")') not in cmake:
        findings.append(
            "GX_MODULE_AUTOLOAD must require GX_PROFILE=development")
    if "GX_MODULE_AUTOLOAD=1" not in cmake:
        findings.append("GX_MODULE_AUTOLOAD target definition missing")
    module = read("src/module/module.c", root)
    if not guarded_by_autoload(module, "static gX_I32 "
                               "gX_Module_LoadDirectory"):
        findings.append(
            "modules/ directory loader must be compiled only under "
            "GX_MODULE_AUTOLOAD")
    if not guarded_by_autoload(module,
                               'gX_Module_LoadDirectory("modules")'):
        findings.append(
            "implicit modules/ scan must be guarded by GX_MODULE_AUTOLOAD")
    if module.count('gX_Module_LoadDirectory("modules")') != 1:
        findings.append(
            "expected exactly one implicit modules/ scan call site")
    for token, label in (
            ('getenv("GX_MODULE")', "GX_MODULE explicit fallback"),
            ("arguments.hasModule", "--module explicit path"),
            ("gX_Module_Load(arguments.modulePath)",
             "--module loader invocation"),
            ("GX_MODULE_ABI_VERSION", "ABI version handshake"),
            ('"gX_Module_Entry"', "entry symbol resolution"),
            ('"gX_Module_ABI"', "module ABI symbol resolution")):
        if token not in module:
            findings.append(f"module loader is missing {label} ({token})")
    docs = read("docs/dynamic_modules.md", root)
    for token in ("GX_MODULE_AUTOLOAD", "GX_PROFILE=development",
                  "explicit `--module", "not sandboxed", "operator"):
        if token not in docs:
            findings.append(
                f"docs/dynamic_modules.md is missing policy token {token!r}")
    tracked = tracked_files(root) if tracked is None else sorted(tracked)
    modules_paths = [path for path in tracked
                     if path.startswith("modules/")]
    extra_modules = sorted(set(modules_paths) - ALLOWED_MODULES)
    if extra_modules:
        findings.append(
            "tracked files under modules/ must be metadata only: "
            + ", ".join(extra_modules[:5]))
    native = sorted(
        path for path in tracked
        if Path(path).suffix.lower() in (".so", ".dll", ".dylib"))
    if native:
        findings.append(
            "tracked native module binaries are not allowed: "
            + ", ".join(native[:5]))
    for name in ("gx_devcube.dll", "gx_shell.dll"):
        if name in windows_portable.EXE_FILES:
            findings.append(f"clean package must not stage {name}")
        if name in windows_portable.PACKAGE_REQUIRED:
            findings.append(f"clean package must not require {name}")
    allowed = windows_portable.native_policy_violations(
        ["gX_build.exe", "libwinpthread-1.dll", "resources/tools/gfx_editor.json"])
    if allowed:
        findings.append("clean native allowlist rejected valid package files")
    rejected = windows_portable.native_policy_violations(
        ["gx_devcube.dll", "modules/gx_shell.so", "gX_build.exe"])
    if rejected != ["gx_devcube.dll", "modules/gx_shell.so"]:
        findings.append(
            "native package policy did not reject module binaries")
    return findings


def clean_probe_env(display, shot_dir, extra=None):
    environment = {
        key: value for key, value in os.environ.items()
        if not key.startswith("GX_")
    }
    environment.update({
        "DISPLAY": display,
        "TZ": "UTC",
        "LC_ALL": "C",
        "LANG": "C",
        "GX_SKIP_TESTS": "1",
        "GX_NO_SETTINGS_SAVE": "1",
        "GX_AUDIT_WINDOW": "hidden",
        "GX_EDITOR_DEFAULT_SCENE": "0",
        "GX_FRAMES": "5",
        "GX_SCREENSHOT_DIR": str(shot_dir),
        "GX_SHADER_CACHE_DIR": str(Path(shot_dir) / "shader_cache"),
    })
    for key, value in (extra or {}).items():
        if value is not None:
            environment[key] = str(value)
    return environment


def run_probe(command, cwd, environment, timeout=120):
    try:
        result = subprocess.run(
            command, cwd=str(cwd), env=environment, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=timeout, check=False)
        return result.returncode, ANSI_RE.sub("", result.stdout or "")
    except subprocess.TimeoutExpired as error:
        return 124, f"probe timed out\nerror={error}"
    except OSError as error:
        return 127, str(error)


def find_compiler():
    for name in ("cc", "gcc"):
        path = shutil.which(name)
        if path:
            return path
    return ""


def compile_bad_abi(compiler, directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    source = directory / "bad_abi.c"
    output = directory / "bad_abi.so"
    source.write_text(BAD_ABI_SOURCE, encoding="utf-8")
    result = subprocess.run(
        [compiler, "-shared", "-fPIC", str(source), "-o", str(output)],
        text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        timeout=60, check=False)
    if result.returncode != 0 or not output.is_file():
        raise RuntimeError(
            f"bad-ABI probe module compile failed: {result.stdout.strip()}")
    return output


def runtime_findings(binary=BIN, module=MODULE, display=None,
                     runner=run_probe, compiler=None, compile_bad=compile_bad_abi):
    binary = Path(binary)
    module = Path(module)
    if sys.platform != "linux":
        return ["runtime module probes are Linux-only"]
    if not binary.is_file():
        return [f"runtime binary missing: {binary} (run make first)"]
    if not module.is_file():
        return [f"runtime module missing: {module} (build default target first)"]
    display = display or os.environ.get("DISPLAY") or ":1"
    findings = []
    scratch = Path(os.environ.get("GX_SCRATCH") or tempfile.gettempdir())
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
            prefix="gx-module-policy-", dir=str(scratch)) as directory:
        root = Path(directory)
        shots = root / "shots"
        shots.mkdir()
        resources = root / "resources"
        try:
            resources.symlink_to(ROOT / "resources", target_is_directory=True)
        except OSError as error:
            return [f"cannot prepare isolated resource root: {error}"]
        decoy_dir = root / "modules"
        decoy_dir.mkdir()
        shutil.copy2(module, decoy_dir / module.name)
        base = [str(binary), "--gfx", "--screenWidth", "320",
                "--screenHeight", "240"]

        code, log = runner(base, root, clean_probe_env(display, shots))
        if code != 0:
            findings.append(f"ordinary startup failed (exit {code})")
        for marker in ("DEVCUBE: entry", "MODULE: loaded",
                       "auto-loaded from modules/"):
            if marker in log:
                findings.append(
                    f"ordinary startup implicitly loaded modules/: {marker}")

        explicit = base + ["--module", str(module)]
        code, log = runner(explicit, root, clean_probe_env(display, shots))
        if code != 0 or "MODULE: loaded" not in log \
                or "DEVCUBE: entry" not in log:
            findings.append(
                "explicit --module opt-in did not load the module cleanly")

        env_module = clean_probe_env(
            display, shots, extra={"GX_MODULE": str(module)})
        code, log = runner(base, root, env_module)
        if code != 0 or "MODULE: loaded" not in log \
                or "DEVCUBE: entry" not in log:
            findings.append(
                "explicit GX_MODULE opt-in did not load the module cleanly")

        bad_compiler = compiler if compiler is not None else find_compiler()
        try:
            bad = compile_bad(bad_compiler, root / "bad-abi")
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            findings.append(str(error))
        else:
            code, log = runner(
                base + ["--module", str(bad)], root,
                clean_probe_env(display, shots))
            if code == 0 or "ABI 999" not in log \
                    or "MODULE:" not in log:
                findings.append(
                    "incompatible module ABI was not rejected at load")

        missing = root / "missing_module.so"
        code, log = runner(
            base + ["--module", str(missing)], root,
            clean_probe_env(display, shots))
        if code == 0 or "MODULE: load" not in log \
                or "failed" not in log:
            findings.append(
                "missing explicit module did not fail the boot loudly")

        script = root / "probe.as"
        script.write_text("void main() {}\n", encoding="utf-8")
        code, log = runner(
            base + ["--script", str(script)], root,
            clean_probe_env(display, shots))
        if code != 0 or "needs a module" not in log \
                or "MODULE: loaded" in log:
            findings.append(
                "disabled optional scripting feature was not a clean warning "
                "without module load")
    return findings


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", action="store_true",
                        help="also run Linux display-backed loader probes")
    parser.add_argument("--binary", type=Path, default=BIN)
    parser.add_argument("--module", type=Path, default=MODULE)
    parser.add_argument("--display", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        findings = static_findings()
        if args.runtime:
            findings.extend(runtime_findings(
                args.binary, args.module, args.display))
        result = {
            "schema": 1,
            "kind": "module-trust-policy",
            "policy_only": True,
            "runtime": bool(args.runtime),
            "findings": findings,
            "passed": not findings,
        }
        if args.json:
            print(json.dumps(result, indent=2, sort_keys=True))
        elif findings:
            for finding in findings:
                print(f"MODULE_POLICY_CHECK: FAIL — {finding}",
                      file=sys.stderr)
        else:
            surface = "static + runtime" if args.runtime else "static"
            print(f"MODULE_POLICY_CHECK: PASS — {surface} native-module "
                  "trust policy, explicit opt-in and clean package contents")
        return 0 if not findings else 1
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"MODULE_POLICY_CHECK: FAIL — {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
