#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: audit result cache — fingerprints the build INPUTS, not the linked binary.
#   A normal relink no longer invalidates unchanged gate work, while a source,
#   resource, helper, flag or build-profile change still does. Only passing
#   results are stored; failures always re-run. Bump CACHE_VERSION on any
#   key-format change (old entries are ignored by load()).
#
#   Usage:
#     python3 scripts/audit_cache.py --show
#     python3 scripts/audit_cache.py --clear

import argparse
import contextlib
import hashlib
import json
import math
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

import gate_manifest


ROOT = Path(__file__).resolve().parent.parent
CACHE_VERSION = 7
CACHE_PATH = ROOT / "build" / ".audit_cache.json"
CORRUPT_SUFFIX = ".corrupt"
CACHE_PART_FIELDS = ("base", "script", "args", "env", "hardware", "inputs")

#ai: M3 — fallback when a disposable root has no gates.toml; keep it in sync
#   with [defaults].build_inputs rather than the old hardcoded subset.
FALLBACK_BUILD_INPUTS = (
    "src/", "resources/", "scripts/", "cmake/", "CMakeLists.txt",
    "build.sh", "Makefile", ".gitmodules", "patches/", "modules/",
    "external/raylib/",
)

#ai: process-local memo — audit runs hash hundreds of requests but the inputs
#   do not change during one run. Tests pass use_cache=False.
_INPUT_CACHE = {}
_INPUT_PATTERN_CACHE = {}
_HARDWARE_DIGEST = None

PROFILE_ENV_KEYS = (
    "CC", "CXX", "CFLAGS", "CXXFLAGS", "LDFLAGS", "CPPFLAGS",
    "CMAKE_BUILD_TYPE", "GX_BUILD_TYPE", "GX_USE_ANGELSCRIPT",
)

#ai: gate results may depend on these environment knobs; hash them into the
#   key without hashing unrelated or secret-bearing process state. Scheduler
#   controls (AUDIT_CACHE/AUDIT_JOBS) do not change a gate's verdict.
GATE_ENV_KEYS = (
    "DISPLAY", "WAYLAND_DISPLAY", "XDG_SESSION_TYPE", "TZ", "LANG",
    "LC_ALL", "LC_CTYPE", "PYTHONHASHSEED", "PYTHONPATH", "VIRTUAL_ENV",
    "GALLIUM_DRIVER", "VK_ICD_FILENAMES",
)
GATE_ENV_PREFIXES = (
    "GX_", "AUDIT_", "LIBGL_", "MESA_", "__GLX", "__EGL", "NVIDIA_", "AMD_",
)
GATE_ENV_IGNORE = (
    "AUDIT_CACHE", "AUDIT_CACHE_DIR", "AUDIT_JOBS", "GX_SCREENSHOT_DIR",
)


def cache_path():
    """Return the cache file; AUDIT_CACHE_DIR opts into a shared directory."""
    directory = os.environ.get("AUDIT_CACHE_DIR")
    if directory:
        return Path(directory).expanduser().resolve() / ".audit_cache.json"
    return CACHE_PATH


def _hash_file(digest, path):
    try:
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
    except OSError:
        digest.update(b"<missing>")
    digest.update(b"\0")


def _hash_tree(digest, root, relative):
    """Hash every regular file under root/relative by content and path.

    Content hashing keeps the key stable across checkouts/relinks; the path is
    included so renames still invalidate. Generated Python/compiler caches are
    excluded because they are not build inputs.
    """
    base = root / relative
    if not base.exists():
        digest.update(f"<missing:{relative}>\0".encode())
        return
    if base.is_file():
        digest.update(relative.encode())
        digest.update(b"\0")
        _hash_file(digest, base)
        return
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if ".git" in rel.parts:
            continue
        if "__pycache__" in rel.parts or rel.name.endswith(".pyc"):
            continue
        digest.update(str(rel).encode())
        digest.update(b"\0")
        _hash_file(digest, path)


def _profile_paths(root, binary=None):
    paths = [root / "build" / "CMakeCache.txt"]
    if binary:
        binary_path = Path(binary).resolve()
        for parent in (binary_path.parent, binary_path.parent.parent):
            candidate = parent / "CMakeCache.txt"
            if candidate.is_file() and candidate not in paths:
                paths.append(candidate)
    return paths


def _hash_profile(digest, root, binary=None):
    """Build type/compiler/flags live in CMakeCache.txt (generated, stable)."""
    for profile in _profile_paths(root, binary):
        try:
            rel = profile.relative_to(root)
        except ValueError:
            rel = profile
        digest.update(f"profile:{rel}\0".encode())
        _hash_file(digest, profile)
    for key in PROFILE_ENV_KEYS:
        digest.update(f"env:{key}={os.environ.get(key, '')}\0".encode())
    digest.update(
        f"platform:{platform.system()}:{platform.machine()}\0".encode())


def _build_inputs(root):
    """Manifest-declared build inputs, or the mirrored fallback list."""
    try:
        manifest = gate_manifest.load(root / "gates.toml")
    except (OSError, RuntimeError, ValueError):
        manifest = None
    if manifest:
        declared = manifest["defaults"].get("build_inputs") or []
        if declared:
            return [str(item) for item in declared]
    return list(FALLBACK_BUILD_INPUTS)


def build_input_digest(root=None, binary=None, use_cache=True):
    """Deterministic digest of everything that determines a gate's build.

    The input list comes from gates.toml [defaults].build_inputs so the cache
    and the --changed planner cannot drift. The selected CMake profile (plus a
    custom binary's sibling profile) and toolchain/build environment identity
    are hashed in addition to those declared inputs.
    """
    root = Path(root or ROOT).resolve()
    binary_path = str(Path(binary).resolve()) if binary else ""
    cache_key = (str(root), binary_path)
    if use_cache and cache_key in _INPUT_CACHE:
        return _INPUT_CACHE[cache_key]

    digest = hashlib.sha256()
    digest.update(f"gx-audit-inputs-v{CACHE_VERSION}\0".encode())
    for relative in _build_inputs(root):
        normalized = relative.rstrip("/")
        if not normalized:
            continue
        path = root / normalized
        if relative.endswith("/") or path.is_dir():
            _hash_tree(digest, root, normalized)
        else:
            digest.update(relative.encode())
            digest.update(b"\0")
            _hash_file(digest, path)
    _hash_profile(digest, root, binary if binary else None)

    value = digest.hexdigest()
    if use_cache:
        _INPUT_CACHE[cache_key] = value
    return value


def base_digest():
    """Backward-compatible name used by audit_summary.py."""
    return build_input_digest()


#ai: GX-I288 — hash each gate's declared manifest inputs, including patterns
#   outside [defaults].build_inputs, so cached verdicts cannot outlive their
#   subject or shared harness files. Missing inputs are explicit markers.
def _hash_input_path(digest, path, label):
    if path.is_file():
        digest.update(f"file:{label}\0".encode())
        _hash_file(digest, path)
        return
    if path.is_dir():
        digest.update(f"dir:{label}\0".encode())
        children = sorted(
            (child for child in path.rglob("*") if child.is_file()),
            key=lambda child: child.relative_to(path).as_posix())
        for child in children:
            relative = child.relative_to(path)
            if ".git" in relative.parts:
                continue
            if ("__pycache__" in relative.parts
                    or child.name.endswith(".pyc")):
                continue
            child_label = f"{label}/{relative.as_posix()}"
            digest.update(f"entry:{child_label}\0".encode())
            _hash_file(digest, child)
        return
    digest.update(f"missing:{label}\0".encode())


def _input_pattern_digest(root, pattern):
    digest = hashlib.sha256()
    digest.update(f"pattern:{pattern}\0".encode())
    if not pattern:
        digest.update(b"invalid:<empty>\0")
        return digest.hexdigest()
    if any(character in pattern for character in "*?["):
        try:
            matches = sorted(
                root.glob(pattern), key=lambda path: path.as_posix())
        except (ValueError, NotImplementedError):
            matches = []
        if not matches:
            digest.update(f"missing-glob:{pattern}\0".encode())
            return digest.hexdigest()
        for match in matches:
            try:
                label = match.relative_to(root).as_posix()
            except ValueError:
                label = match.as_posix()
            _hash_input_path(digest, match, f"{pattern}:{label}")
            digest.update(b"\0")
        return digest.hexdigest()
    normalized = pattern.rstrip("/")
    _hash_input_path(digest, root / normalized, normalized or pattern)
    return digest.hexdigest()


def inputs_digest(inputs, root=None, use_cache=True):
    """Deterministic digest of a gate's complete manifest input patterns."""
    root = Path(root or ROOT).resolve()
    patterns = sorted({str(item) for item in (inputs or ())})
    digest = hashlib.sha256()
    digest.update(f"gx-gate-inputs-v{CACHE_VERSION}\0".encode())
    for pattern in patterns:
        cache_key = (str(root), pattern)
        if use_cache and cache_key in _INPUT_PATTERN_CACHE:
            pattern_digest = _INPUT_PATTERN_CACHE[cache_key]
        else:
            pattern_digest = _input_pattern_digest(root, pattern)
            if use_cache:
                _INPUT_PATTERN_CACHE[cache_key] = pattern_digest
        digest.update(pattern.encode("utf-8"))
        digest.update(b"\0")
        digest.update(pattern_digest.encode("ascii"))
        digest.update(b"\0")
    return digest.hexdigest()


def _file_digest(path):
    digest = hashlib.sha256()
    _hash_file(digest, Path(path))
    return digest.hexdigest()


def _probe(command):
    try:
        result = subprocess.run(command, capture_output=True, text=True,
                                timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout.strip()


#ai: GX-I195 — the summary needs the dispatcher's settings seed, not a claim
#   about what the engine may read from resources/settings.json.
def settings_seed_digest(environment=None):
    env = os.environ if environment is None else environment
    settings = env.get("GX_SETTINGS_PATH")
    if not settings:
        return "unset"
    try:
        return hashlib.sha256(Path(settings).read_bytes()).hexdigest()
    except OSError:
        return "missing"


#ai: GX-I195 — literal publication allowlist; never publish whole GX_/AUDIT_
#   prefixes or raw settings/cache paths.
PUBLISHED_ENV_KEYS = (
    "DISPLAY", "WAYLAND_DISPLAY", "XDG_SESSION_TYPE", "TZ", "LANG",
    "LC_ALL", "LC_CTYPE", "PYTHONHASHSEED", "VIRTUAL_ENV", "GALLIUM_DRIVER",
    "VK_ICD_FILENAMES", "GX_SHOT_FRAME", "GX_FIXED_DT", "GX_FRAMES",
    "GX_UI_LEVEL", "GX_AUDIT_WINDOW", "GX_AUDIT_ONSCREEN",
    "GX_CONSOLE_PRISM", "GX_CONSOLE_SSAA", "GX_CONSOLE_GRAIN", "GX_T_TAA",
    "GX_T_MSAA", "GX_GFX_RAYMARCH_DEPTH", "GX_RAYMARCH_DEPTH_TEST",
    "GX_CARTRIDGE_DIFFRACTION",
)


def published_environment(environment=None):
    """Safe, literal subset published beside the dispatcher key."""
    env = os.environ if environment is None else environment
    resolved = {key: env[key] for key in PUBLISHED_ENV_KEYS if key in env}
    if "GX_SETTINGS_PATH" in env:
        resolved["GX_SETTINGS_PATH_SHA256"] = settings_seed_digest(env)
    return resolved


def resolved_environment(environment=None):
    """Backward-compatible alias; use published_environment in new code."""
    return published_environment(environment)


def environment_digest(environment=None):
    """Hash only gate-relevant environment state, never the whole process env."""
    env = os.environ if environment is None else environment
    digest = hashlib.sha256()
    for key in sorted(env):
        if key in GATE_ENV_IGNORE:
            continue
        if key in GATE_ENV_KEYS or key.startswith(GATE_ENV_PREFIXES):
            digest.update(f"{key}={env[key]}\0".encode())
    #ai: GX-I195 — an alternate settings path must key its contents, not just
    #   the pathname, because gates measure the effective configuration.
    settings = env.get("GX_SETTINGS_PATH")
    if settings:
        digest.update(b"GX_SETTINGS_CONTENT\0")
        try:
            digest.update(Path(settings).read_bytes())
        except OSError:
            digest.update(b"<missing>")
    return digest.hexdigest()


def _gpu_identity():
    """Stable GPU/driver identity; live memory counters must not enter the key."""
    probe = _probe(("nvidia-smi", "--query-gpu=name,driver_version",
                    "--format=csv,noheader"))
    if probe:
        return probe
    probe = _probe(("glxinfo", "-B"))
    keep = []
    for line in probe.splitlines():
        if line.startswith(("OpenGL vendor string:", "OpenGL renderer string:",
                            "OpenGL version string:",
                            "OpenGL core profile version string:",
                            "OpenGL core profile shading language version string:")):
            keep.append(line.strip())
    return "\n".join(keep)


def hardware_digest():
    """Best-effort GPU/driver/runtime identity for rendering gate results."""
    global _HARDWARE_DIGEST
    if _HARDWARE_DIGEST is not None:
        return _HARDWARE_DIGEST
    digest = hashlib.sha256()
    digest.update(f"platform:{platform.system()}:{platform.release()}:"
                  f"{platform.machine()}\0".encode())
    digest.update(f"python:{sys.version}\0".encode())
    try:
        import numpy
        digest.update(f"numpy:{numpy.__version__}\0".encode())
    except Exception:
        pass
    probe = _gpu_identity()
    if probe:
        digest.update(b"gpu:\0" + probe.encode() + b"\0")
    _HARDWARE_DIGEST = digest.hexdigest()
    return _HARDWARE_DIGEST


def gate_parts(base, script_path, args=(), environment=None, inputs=(),
               root=None, use_cache=True):
    """Return the independently comparable inputs behind one gate key."""
    return {
        "base": str(base),
        "script": _file_digest(script_path),
        "args": hashlib.sha256(
            json.dumps(list(args), sort_keys=True).encode()).hexdigest(),
        "env": environment_digest(environment),
        "hardware": hardware_digest(),
        "inputs": inputs_digest(inputs, root=root, use_cache=use_cache),
    }


def key_from_parts(parts):
    digest = hashlib.sha256()
    for name in CACHE_PART_FIELDS:
        digest.update(f"{name}:{parts[name]}\0".encode())
    return digest.hexdigest()


def gate_key(base, script_path, args=(), environment=None, inputs=(),
             root=None, use_cache=True):
    return key_from_parts(gate_parts(
        base, script_path, args, environment, inputs=inputs, root=root,
        use_cache=use_cache))


def _gate_entries(cache, name):
    if not isinstance(cache, dict):
        return {}
    gates = cache.get("gates")
    if not isinstance(gates, dict):
        return {}
    entries = gates.get(name, {})
    if isinstance(entries, dict) and "key" in entries and "ok" in entries:
        key = entries.get("key")
        return {key: entries} if _valid_entry(key, entries) else {}
    if not isinstance(entries, dict):
        return {}
    return {key: entry for key, entry in entries.items()
            if _valid_entry(key, entry)}


def explain(cache, name, parts):
    """Return a short reason a gate will run or reuse its cached pass."""
    key = key_from_parts(parts)
    entries = _gate_entries(cache, name)
    entry = entries.get(key)
    if not entry:
        if not entries:
            return "no cached pass"
        entry = max(entries.values(), key=lambda item: item.get("when", ""))
        stored = entry.get("parts") or {}
        for part in CACHE_PART_FIELDS:
            if stored.get(part) != parts.get(part):
                return f"{part} changed"
        return "no cached pass for this key"
    if not entry.get("ok"):
        return "cached entry is not a pass"
    stored = entry.get("parts") or {}
    for part in CACHE_PART_FIELDS:
        if stored.get(part) != parts.get(part):
            return f"{part} changed"
    return "fresh"


def _empty_cache():
    return {"version": CACHE_VERSION, "gates": {}}


# [ai: idea=GX-I280] validate the complete cache schema and quarantine corrupt
#   developer cache files under the lock so the next save rebuilds a valid file.
def _corrupt_path(path):
    return path.with_name(path.name + CORRUPT_SUFFIX)


def _valid_entry(key, entry):
    if not isinstance(key, str) or not key or not isinstance(entry, dict):
        return False
    if entry.get("key") != key or entry.get("ok") is not True:
        return False
    for field in ("verdict", "script"):
        value = entry.get(field)
        if not isinstance(value, str) or not value:
            return False
    seconds = entry.get("seconds")
    if (isinstance(seconds, bool)
            or not isinstance(seconds, (int, float))
            or not math.isfinite(seconds) or seconds < 0):
        return False
    if "when" in entry and not isinstance(entry["when"], str):
        return False
    if "parts" in entry:
        parts = entry["parts"]
        if not isinstance(parts, dict):
            return False
        if set(parts) != set(CACHE_PART_FIELDS):
            return False
        if not all(isinstance(parts[field], str)
                   for field in CACHE_PART_FIELDS):
            return False
        if key_from_parts(parts) != key:
            return False
    return True


def _read_cache(path):
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return _empty_cache(), "missing", ""
    except UnicodeError:
        return _empty_cache(), "corrupt", "invalid UTF-8"
    except OSError as error:
        return _empty_cache(), "unreadable", type(error).__name__
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return _empty_cache(), "corrupt", "invalid JSON"
    if not isinstance(data, dict):
        return _empty_cache(), "corrupt", "invalid root"
    version = data.get("version")
    if isinstance(version, bool) or not isinstance(version, int):
        return _empty_cache(), "corrupt", "invalid version"
    if version != CACHE_VERSION:
        return _empty_cache(), "version", f"version {version}"
    gates = data.get("gates")
    if not isinstance(gates, dict):
        return _empty_cache(), "corrupt", "invalid gates"
    normalized = {}
    for name, entries in gates.items():
        if not isinstance(name, str) or not name:
            return _empty_cache(), "corrupt", "invalid gate name"
        if (isinstance(entries, dict) and "key" in entries
                and "ok" in entries):
            key = entries.get("key")
            if not _valid_entry(key, entries):
                return _empty_cache(), "corrupt", "invalid gate entry"
            normalized[name] = {key: entries}
            continue
        if not isinstance(entries, dict):
            return _empty_cache(), "corrupt", "invalid gate bucket"
        bucket = {}
        for key, entry in entries.items():
            if not _valid_entry(key, entry):
                return _empty_cache(), "corrupt", "invalid gate entry"
            bucket[key] = entry
        normalized[name] = bucket
    return {"version": CACHE_VERSION, "gates": normalized}, "ok", ""


def _status_notice(status, detail):
    if status == "version":
        return f"ignored stale audit cache ({detail})"
    if status == "unreadable":
        return f"ignored unreadable audit cache ({detail})"
    return ""


def _quarantine_corrupt(path, detail):
    backup = _corrupt_path(path)
    try:
        os.replace(path, backup)
    except OSError as error:
        return (f"corrupt audit cache ignored ({detail}); "
                f"quarantine failed ({type(error).__name__})")
    return f"quarantined corrupt audit cache as {backup.name} ({detail})"


def _recover_corrupt(path):
    with _cache_lock(path):
        cache, status, detail = _read_cache(path)
        if status == "ok":
            return cache, ""
        if status == "missing":
            return _empty_cache(), ""
        if status != "corrupt":
            return _empty_cache(), _status_notice(status, detail)
        return _empty_cache(), _quarantine_corrupt(path, detail)


def load_with_status():
    """Return (cache, notice); corrupt files are quarantined and ignored."""
    path = cache_path()
    cache, status, detail = _read_cache(path)
    if status == "ok":
        return cache, ""
    if status == "missing":
        return _empty_cache(), ""
    if status == "corrupt":
        return _recover_corrupt(path)
    return _empty_cache(), _status_notice(status, detail)


def _lock_path(path):
    return path.with_suffix(path.suffix + ".lock")


@contextlib.contextmanager
def _cache_lock(path):
    """Best-effort process lock for shared-cache merge/write."""
    lock_path = _lock_path(path)
    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        import fcntl
        #ai: GX-I178 — opening in append mode locks without truncating/writing.
        with open(lock_path, "a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield
    except (ImportError, OSError):
        yield


def _merge_cache(target, source):
    if not isinstance(target, dict) or not isinstance(source, dict):
        return
    source_gates = source.get("gates")
    if not isinstance(source_gates, dict):
        return
    target["version"] = CACHE_VERSION
    gates = target.setdefault("gates", {})
    if not isinstance(gates, dict):
        gates = {}
        target["gates"] = gates
    for name, entries in source_gates.items():
        if (not isinstance(name, str) or not name
                or not isinstance(entries, dict)):
            continue
        if "key" in entries and "ok" in entries:
            key = entries.get("key")
            if not _valid_entry(key, entries):
                continue
            entries = {key: entries}
        valid = [(key, entry) for key, entry in entries.items()
                 if _valid_entry(key, entry)]
        if not valid:
            continue
        bucket = gates.setdefault(name, {})
        if not isinstance(bucket, dict):
            bucket = {}
            gates[name] = bucket
        for key, entry in valid:
            bucket[key] = entry


def load():
    return load_with_status()[0]


def save(data):
    path = cache_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        return f"cannot write audit cache ({type(error).__name__})"
    notice = ""
    with _cache_lock(path):
        disk, status, detail = _read_cache(path)
        if status == "ok":
            pass
        elif status == "corrupt":
            notice = _quarantine_corrupt(path, detail)
            disk = _empty_cache()
        elif status in ("version", "unreadable"):
            notice = _status_notice(status, detail)
            disk = _empty_cache()
        else:
            disk = _empty_cache()
        _merge_cache(disk, data)
        text = json.dumps(disk, indent=2, sort_keys=True)
        try:
            if path.read_text() == text:
                return notice or None
        except (OSError, UnicodeError):
            pass
        temp = path.with_name(path.name + f".tmp.{os.getpid()}")
        try:
            temp.write_text(text, encoding="utf-8")
            os.replace(temp, path)
        except OSError as error:
            try:
                temp.unlink()
            except OSError:
                pass
            warning = f"write failed ({type(error).__name__})"
            return f"{notice}; {warning}" if notice else warning
    return notice or None


def clear():
    path = cache_path()
    for candidate in (path, _lock_path(path), _corrupt_path(path)):
        try:
            candidate.unlink()
        except OSError:
            pass
    if path.parent.is_dir():
        for temp in path.parent.glob(path.name + ".tmp.*"):
            try:
                temp.unlink()
            except OSError:
                pass


def lookup(cache, name, key):
    entry = _gate_entries(cache, name).get(key)
    if not entry or not entry.get("ok"):
        return None
    return entry


def store(cache, name, key, seconds, verdict, script, parts=None):
    entry = {
        "key": key,
        "ok": True,
        "seconds": round(seconds, 2),
        "verdict": verdict,
        "script": script,
        "when": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    if parts is not None:
        entry["parts"] = parts
    cache.setdefault("gates", {}).setdefault(name, {})[key] = entry


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--show", action="store_true")
    parser.add_argument("--clear", action="store_true")
    arguments = parser.parse_args()
    if arguments.clear:
        clear()
        print("audit cache cleared")
        return 0
    if arguments.show:
        cache, notice = load_with_status()
        if notice:
            print(f"AUDIT_CACHE: {notice}", file=sys.stderr)
        base = base_digest()
        env = environment_digest()
        hardware = hardware_digest()
        manifest = gate_manifest.load()
        gates = cache.get("gates", {})
        manifest_gates = ({gate["name"]: gate for gate in manifest["gates"]}
                          if manifest is not None else {})
        expected_inputs = {}
        print(f"cache: {cache_path()}")
        total = 0
        current = 0
        for name in sorted(gates):
            meta = manifest_gates.get(name)
            if name not in expected_inputs:
                expected_inputs[name] = (
                    inputs_digest(gate_manifest.gate_cache_inputs(manifest, meta))
                    if manifest is not None and meta is not None else None)
            for key, entry in sorted(_gate_entries(cache, name).items()):
                total += 1
                script = ROOT / "scripts" / entry.get("script", "")
                parts = entry.get("parts") or {}
                reason = ""
                if not parts:
                    reason = "no parts"
                elif parts.get("base") != base:
                    reason = "base changed"
                elif (not script.is_file()
                      or parts.get("script") != _file_digest(script)):
                    reason = "script changed"
                elif parts.get("env") != env:
                    reason = "env changed"
                elif expected_inputs[name] is None:
                    reason = "inputs unknown"
                elif parts.get("inputs") != expected_inputs[name]:
                    reason = "inputs changed"
                elif parts.get("hardware") != hardware:
                    reason = "hardware changed"
                fresh = not reason
                current += 1 if fresh else 0
                status = "fresh" if fresh else f"stale ({reason})"
                print(f"  {name:20s} {key[:10]} {status:20s} "
                      f"{entry.get('seconds', 0):6.1f}s  {entry.get('when', '')}")
        print(f"audit cache: {current}/{total} fresh")
        return 0
    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
