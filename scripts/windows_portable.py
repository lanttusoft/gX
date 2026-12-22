#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu
# This file is part of gX. See LICENSE.

#ai: GX-I139 portable Windows beta package. Stage only tracked resources and
#   the MinGW cross-build outputs, add a manifest/licenses/SBOM, and write a
#   deterministic-entry ZIP plus a SHA-256 sidecar. No release publication.

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MINGW = ROOT / "build" / "mingw"
VERSION_RE = re.compile(r"^v([0-9]+\.[0-9]+\.[0-9]+)", re.MULTILINE)
EXE_FILES = ("gX_build.exe", "libwinpthread-1.dll")
NATIVE_SUFFIXES = (".so", ".dll", ".dylib", ".exe")
ALLOWED_NATIVE_BINARIES = frozenset(EXE_FILES)
OWNER_MARKER_NAME = ".gx-windows-portable-owner"
OWNER_MARKER_TEXT = "gX portable Windows package output\n"
PACKAGE_REQUIRED = (
    "gX_build.exe", "libwinpthread-1.dll",
    "resources", "README-WINDOWS.txt", "BUILD-INFO.txt",
    "PACKAGE-MANIFEST.json", "LICENSE", "license/NOTICE.md",
    "license/ATTRIBUTIONS.md", "sbom/gX.spdx.json",
)
TRACKED_ROOTS = ("resources", "license", "sbom")
ROOT_FILES = ("LICENSE", "readme.txt")
FORBIDDEN_SUFFIXES = (".save", ".log", ".tmp")
FORBIDDEN_NAMES = {
    ".git",
    "build",
    "gx_shader_cache",
    "settings.json",
    "wineprefix",
    "axis_mirrors_ssr_stainedglass.json",
    "golden_teapot2.json",
}
WINDOWS_README = """\
gX {version} - Windows x86_64 Debug portable beta
================================================

This is a Debug MinGW-w64 cross-build of gX, packaged for a local Windows
beta smoke. It is not a release-grade or signed installer.

Requirements
------------
- 64-bit Windows 10 version 2004+ or Windows 11.
- A GPU/driver with OpenGL 3.3+.
- Keep the resources/ directory next to gX_build.exe.

Run
---
  gX_build.exe --title
  gX_build.exe --gfx
  gX_build.exe --showcase-y2k
  gX_build.exe --console-shell
  gX_build.exe --help

A fresh directory without settings or saves opens the GFX demo by default;
use --title for the front end.

Package contents
----------------
  gX_build.exe
  libwinpthread-1.dll
  resources/
  license/
  sbom/gX.spdx.json
  BUILD-INFO.txt
  PACKAGE-MANIFEST.json

License and source
------------------
gX is GPL-3.0-or-later. The exact source commit for this package is recorded
in BUILD-INFO.txt; the repository is https://github.com/lanttusoft/gX.
Public releases provide signed source archives.
Third-party notices are in license/NOTICE.md; attribution details are in
license/ATTRIBUTIONS.md; the SPDX inventory is sbom/gX.spdx.json.

Known Windows beta limits
-------------------------
- The executable is unsigned; SmartScreen may warn.
- Full audit gates remain Linux-only.
- RenderDoc in-process hook and crash dumps are Linux-only.
- The clean portable package contains no dynamic module binaries
  (gx_devcube.dll and gx_shell.dll are development/lab outputs loaded only
  explicitly; they are not included in this package).
- Native Windows build tooling is not documented; this package comes from
  the Linux-host MinGW cross-build.
"""


def _run_git(*args):
    result = subprocess.run(["git", "-C", str(ROOT), *args],
                            stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT,
                            text=True, check=True)
    return result.stdout.strip()


def version():
    match = VERSION_RE.search((ROOT / "readme.txt").read_text())
    return match.group(1) if match else "0.0.0"


def commit():
    return _run_git("rev-parse", "HEAD")


def commit_date():
    return _run_git("log", "-1", "--format=%cI")


def dirty():
    return bool(_run_git("status", "--porcelain"))


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _package_path(relative):
    text = os.fspath(relative).replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text


def native_policy_violations(paths):
    violations = []
    for relative in paths:
        normalized = _package_path(relative)
        if normalized in ALLOWED_NATIVE_BINARIES:
            continue
        if Path(normalized).suffix.lower() in NATIVE_SUFFIXES:
            violations.append(Path(relative).as_posix())
    return sorted(set(violations))


def _require_binaries():
    for name in EXE_FILES:
        source = MINGW / name
        if not source.is_file():
            raise RuntimeError(
                f"missing {source}; run ./build-mingw.sh first")


def _prepare_output(output):
    raw = Path(output)
    if raw.is_symlink():
        raise RuntimeError(f"refusing symlink output path: {raw}")
    absolute = Path(os.path.abspath(os.fspath(raw)))
    physical = Path(os.path.realpath(os.fspath(raw)))
    if absolute != physical:
        raise RuntimeError(f"refusing symlink output path: {raw}")
    root = ROOT.resolve()
    if absolute == root or absolute in root.parents:
        raise RuntimeError(f"refusing unsafe output directory: {absolute}")
    if absolute.parent == absolute:
        raise RuntimeError(f"refusing filesystem root output: {absolute}")
    git_dir = root / ".git"
    if absolute == git_dir or git_dir in absolute.parents:
        raise RuntimeError(f"refusing repository metadata output: {absolute}")
    if absolute.exists():
        if not absolute.is_dir():
            raise RuntimeError(
                f"refusing existing non-directory output: {absolute}")
        entries = list(absolute.iterdir())
        if entries:
            marker = absolute / OWNER_MARKER_NAME
            owned = (not marker.is_symlink() and marker.is_file()
                     and marker.read_text(
                         encoding="utf-8", errors="replace")
                     == OWNER_MARKER_TEXT)
            if not owned:
                raise RuntimeError(
                    "refusing non-empty unowned output directory: "
                    f"{absolute} (remove it deliberately or choose a fresh "
                    "--output path)")
    return absolute


def _publish_staged(staging, output):
    backup = None
    if output.exists():
        backup = Path(tempfile.mkdtemp(
            prefix=f".{output.name}.gx-backup-", dir=output.parent))
        backup.rmdir()
        output.rename(backup)
    try:
        staging.rename(output)
    except OSError:
        if backup is not None and backup.exists() and not output.exists():
            backup.rename(output)
            backup = None
        raise
    if backup is not None and backup.exists():
        shutil.rmtree(backup, ignore_errors=True)


def _copy_file(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)


def _write_manifest(package_dir, package_name, package_version):
    files = []
    for path in sorted(package_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(package_dir).as_posix()
        if rel == "PACKAGE-MANIFEST.json":
            continue
        files.append({
            "path": rel,
            "size": path.stat().st_size,
            "sha256": sha256(path),
        })
    manifest = {
        "format": 1,
        "package": package_name,
        "version": package_version,
        "commit": commit(),
        "dirty": dirty(),
        "build_type": "Debug",
        "files": files,
    }
    (package_dir / "PACKAGE-MANIFEST.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return manifest


def _build_package_tree(staging, package_name, package_version):
    package_dir = staging / package_name
    package_dir.mkdir(parents=True)

    for name in EXE_FILES:
        source = MINGW / name
        _copy_file(source, package_dir / name)

    #ai: package committed assets, not the working tree; this excludes local
    #    user presets/logo tweaks and any uncommitted resource edits.
    archive = subprocess.run(
        ["git", "-C", str(ROOT), "archive", "--format=tar", "HEAD", "--",
         *TRACKED_ROOTS, *ROOT_FILES],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=True)
    with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as tar:
        for member in tar.getmembers():
            if not member.isfile():
                continue
            data = tar.extractfile(member)
            if data is None:
                raise RuntimeError(f"cannot read archived {member.name}")
            destination = package_dir / member.name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(data.read())

    (package_dir / "README-WINDOWS.txt").write_text(
        WINDOWS_README.format(version=package_version))
    (package_dir / "BUILD-INFO.txt").write_text(
        f"package: {package_name}\n"
        f"version: {package_version}\n"
        f"commit: {commit()}\n"
        f"commit_date: {commit_date()}\n"
        f"worktree_dirty: {1 if dirty() else 0}\n"
        f"build_type: Debug\n"
        f"toolchain: MinGW-w64 cross-build\n")

    manifest = _write_manifest(package_dir, package_name, package_version)
    zip_path = staging / f"{package_name}.zip"
    with zipfile.ZipFile(zip_path, "w", allowZip64=True) as archive:
        for path in sorted(package_dir.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(package_dir).as_posix()
            info = zipfile.ZipInfo(f"{package_name}/{rel}",
                                   date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 0
            info.external_attr = 0
            archive.writestr(info, path.read_bytes(),
                             compress_type=zipfile.ZIP_DEFLATED,
                             compresslevel=9)
    digest = sha256(zip_path)
    sidecar = zip_path.with_name(zip_path.name + ".sha256")
    sidecar.write_text(f"{digest}  {zip_path.name}\n")
    return {
        "package_dir": package_dir,
        "package_name": package_name,
        "version": package_version,
        "zip": zip_path,
        "sha256": digest,
        "sidecar": sidecar,
        "files": len(manifest["files"]),
        "size": zip_path.stat().st_size,
    }


def package(output):
    _require_binaries()
    output = _prepare_output(output)
    package_version = version()
    package_name = f"gX-v{package_version}-debug-windows-x86_64"
    output.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(
        prefix=f".{output.name}.gx-stage-", dir=output.parent))
    try:
        staged = _build_package_tree(staging, package_name, package_version)
        validate_tree(staged["package_dir"])
        (staging / OWNER_MARKER_NAME).write_text(
            OWNER_MARKER_TEXT, encoding="utf-8")
        _publish_staged(staging, output)
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
    result = dict(staged)
    result["package_dir"] = output / package_name
    result["zip"] = output / Path(staged["zip"]).name
    result["sidecar"] = output / Path(staged["sidecar"]).name
    return result


def validate_tree(package_dir):
    package_dir = Path(package_dir)
    for relative in PACKAGE_REQUIRED:
        if not (package_dir / relative).exists():
            raise RuntimeError(f"package is missing {relative}")

    manifest_path = package_dir / "PACKAGE-MANIFEST.json"
    manifest = json.loads(manifest_path.read_text())
    if manifest.get("format") != 1:
        raise RuntimeError("package manifest format is not 1")
    if manifest.get("build_type") != "Debug":
        raise RuntimeError("package is not the expected Debug beta build")
    files = {entry["path"]: entry for entry in manifest.get("files", [])}
    actual = set()
    for path in sorted(package_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(package_dir).as_posix()
        if rel == "PACKAGE-MANIFEST.json":
            continue
        actual.add(rel)
        entry = files.get(rel)
        if entry is None:
            raise RuntimeError(f"unmanifested package file: {rel}")
        if entry["size"] != path.stat().st_size:
            raise RuntimeError(f"size mismatch: {rel}")
        if entry["sha256"] != sha256(path):
            raise RuntimeError(f"hash mismatch: {rel}")
    if actual != set(files):
        raise RuntimeError("package manifest file set does not match disk")
    violations = native_policy_violations(actual)
    if violations:
        raise RuntimeError(
            "clean package forbids native module binaries: "
            + ", ".join(violations))

    for path in package_dir.rglob("*"):
        rel = path.relative_to(package_dir).as_posix()
        if path.name in FORBIDDEN_NAMES or path.name.startswith(".git"):
            raise RuntimeError(f"forbidden package path: {rel}")
        if path.is_file() and path.suffix in FORBIDDEN_SUFFIXES:
            raise RuntimeError(f"forbidden package file: {rel}")
    if (package_dir / "resources/settings.json").exists():
        raise RuntimeError("user settings leaked into the package")
    resource_count = sum(1 for path in (package_dir / "resources").rglob("*")
                         if path.is_file())
    if resource_count < 200:
        raise RuntimeError(
            f"resource tree is unexpectedly small: {resource_count} files")

    readme = (package_dir / "README-WINDOWS.txt").read_text()
    for needle in ("OpenGL 3.3+", "GPL-3.0-or-later", "SmartScreen",
                   "resources/", "--title"):
        if needle not in readme:
            raise RuntimeError(f"README-WINDOWS.txt is missing {needle!r}")
    build_info = (package_dir / "BUILD-INFO.txt").read_text()
    if "commit:" not in build_info or "build_type: Debug" not in build_info:
        raise RuntimeError("BUILD-INFO.txt is incomplete")
    return {"files": len(files), "resources": resource_count}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Stage a portable Windows beta ZIP")
    parser.add_argument("--output", default=str(ROOT / "build" / "windows-portable"))
    args = parser.parse_args(argv)
    try:
        result = package(Path(args.output))
        validate_tree(result["package_dir"])
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"WINDOWS_PORTABLE: FAIL - {error}", file=sys.stderr)
        return 1
    print(f"WINDOWS_PORTABLE: {result['zip']}")
    print(f"  files={result['files']} size={result['size']} "
          f"sha256={result['sha256']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
