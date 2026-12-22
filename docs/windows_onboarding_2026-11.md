<!-- //ai: read-only Windows onboarding research plus the GX-I138 cross-build repair; no native Windows hardware run. -->
# Windows 10/11 onboarding — research and current route

Date: 2026-11-23. Scope: make the documented Windows beta usable by a new
user without changing the release model. This is a research note, not a
support or release claim. Windows remains a beta tier; Linux x86_64 remains
the supported tier.

## Bottom line

- There are **no prebuilt Windows binaries**. Public releases are signed
  source tarballs only; the latest public one is `v0.46.0`, older than `main`.
- The documented Windows route is a **Linux-host MinGW-w64 cross-build**:
  build in WSL2 (or Linux), copy the `.exe`, its DLLs and `resources/` to
  Windows, then run natively.
- The cross-build was **broken on `main`** before this slice: `realpath()`
  was introduced into shared path code and is POSIX-only under MinGW. The
  same calls also risked a `PATH_MAX` write into 1024-byte buffers.
- `GX-I138` fixes the portability/capacity issue. `./build-mingw.sh` and
  `make mingw-check` (Wine unit suite + devcube module smoke) now pass.
- A **local portable ZIP and layout/Wine gate** are implemented as
  `GX-I139`: `make windows-portable` and `make windows-portable-check`.
  There is still no published asset, installer, code signing, Windows CI or
  native Windows hardware matrix.

## New-user route today (Windows 10/11)

1. Windows 10 2004+ or Windows 11, 64-bit, virtualization enabled.
2. Install WSL2 + Ubuntu:
   ```powershell
   wsl --install -d Ubuntu
   ```
3. In Ubuntu:
   ```bash
   sudo apt update
   sudo apt install -y build-essential cmake ninja-build git mingw-w64
   git clone https://github.com/lanttusoft/gX.git
   cd gX
   ./build-mingw.sh
   ```
4. Copy to Windows, keeping the resource root beside the exe (the clean route
   copies only the exe and MinGW runtime, not the development lab module):
   ```text
   C:\gX\
     gX_build.exe
     libwinpthread-1.dll
     resources\
   ```
   ```bash
   mkdir -p /mnt/c/gX
   cp build/mingw/gX_build.exe build/mingw/libwinpthread-1.dll /mnt/c/gX/
   cp -r resources /mnt/c/gX/resources
   ```
5. Run:
   ```powershell
   C:\gX\gX_build.exe --title
   ```
   Other entry points: `--gfx`, `--showcase-y2k`, `--console-shell`.

`build-mingw.sh` is a **Linux-host cross script**, not a Windows batch file.
It currently builds Debug and does not produce a release ZIP.

## What was broken

`5cb623f` (GX-I066 external preset loading) added `realpath()` in
`src/common/path.c` and `src/renderer/gfx/schema.c`:

- MinGW has no POSIX `realpath`, so `./build-mingw.sh` failed with an
  implicit-declaration error.
- POSIX `realpath(path, out)` may write up to `PATH_MAX`; several schema
  callers pass 1024-byte buffers. That is an overflow risk independent of
  Windows.
- `_fullpath` alone accepts non-existent paths, unlike `realpath`; callers
  rely on canonicalization failing for missing paths.

## GX-I138 fix

- Added `gX_Platform_RealPath()` in `src/common/platform.c`.
  - Allocates the platform result (`realpath(path, NULL)` /
    `_fullpath(NULL, path, 0)`), checks the caller capacity, copies and
    frees.
  - On Windows, checks existence with `stat()` before `_fullpath` so
    missing paths still fail.
  - POSIX feature-test macros stay in the C file, not in headers included
    by C++ translation units.
- Replaced raw `realpath` in `src/common/path.c` and
  `src/renderer/gfx/schema.c`.
- Added a `--test-only` capacity/existence test and
  `test_platform_path_contract.py`.
- Validated with `./build.sh`, `--test-only`, `./build-mingw.sh` and
  `make mingw-check`.

Windows output is approximately:

```text
gX_build.exe          31 MB (Debug)
libwinpthread-1.dll   60 KB
resources/            19 MB
```

`gx_devcube.dll` remains a separate development/lab build output for the
isolated module smoke and is not part of the clean portable package.

A portable ZIP would therefore be roughly 50 MB uncompressed before
compression, and the exe is currently Debug-only.

## Native Windows build options

| Option | Status | Notes |
|---|---|---|
| **WSL2 + Linux cross-build** | **Documented beta path; now builds and passes Wine tests** | Shortest reliable route. Still requires WSL2 and a Linux toolchain. |
| **Native MSYS2/MinGW-w64** | **Not documented or tested** | Same compiler family as the cross-build; CMake already has Win32 link/import-library branches. Needs a native configure wrapper, DLL/resource staging and a real Windows run. |
| **Visual Studio/MSVC** | **Not recommended** | GCC-oriented flags, POSIX shims, `__atomic`, MinGW module ABI and warning policy make this a porting project, not a packaging task. |
| **Windows 11 WSLg Linux build** | **Not the Windows beta target** | Runs the Linux build through WSLg; GPU/GL behavior is WSLg-dependent. Windows 10 has no WSLg by default. |

## Packaging options

### A. Portable Windows ZIP — implemented locally (GX-I139)

```bash
make windows-portable
# build/windows-portable/gX-v<version>-debug-windows-x86_64.zip
# build/windows-portable/gX-v<version>-debug-windows-x86_64.zip.sha256

make windows-portable-check
```

The package contains:

```text
gX_build.exe
libwinpthread-1.dll
resources/
README-WINDOWS.txt
LICENSE
license/NOTICE.md
sbom/gX.spdx.json
```

It is built from the documented cross-build and **committed** resources,
licenses and SBOM; local user settings, untracked presets and native module
DLLs are excluded. Update 2026-12-22 (`GX-I273`): the clean package excludes
`gx_devcube.dll` and `gx_shell.dll`; the native-binary allowlist rejects
module binaries, and the default loader never scans `modules/` implicitly.
The allowlist matches exact root-level package paths only, so a nested copy
of an allowed filename is rejected too.
Update 2026-12-22 (`GX-I278`): packaging validates the output target before
writing — fresh directories, empty directories and previously owned outputs
carrying the package owner marker are accepted; symlink paths, repository
ancestors/`.git`, existing non-directories and non-empty unowned directories
are refused with their contents preserved. Required MinGW binaries are
preflighted before any replacement, the package is built and validated in a
private temporary directory, and publication swaps in the staged tree with
backup rollback. Existing unmarked `build/windows-portable` outputs from
older revisions must be removed or moved deliberately before reuse.
`PACKAGE-MANIFEST.json` records sizes/hashes and `BUILD-INFO.txt` records the
commit and dirty state. The ZIP is a local artifact, not a published release
asset. It is an unsigned Debug beta; SmartScreen may warn. No installer,
registry writes or auto-update.

The local gate reports 317 files / 295 resources, a ~26.2 MB ZIP, and a
passing extracted `--test-only` under Wine after the clean-package module
exclusion (`GX-I273`). The artifact name is
`gX-v<version>-debug-windows-x86_64.zip`; a future Release package should
drop the `-debug` suffix and add signing/release evidence.

### B. Native MSYS2 build + ZIP

Add a `build-windows-msys2.sh`/PowerShell wrapper and a short guide, then
test on real Windows 10/11 hardware. Keep the cross-build as the release
path until the native build passes the same unit/module smoke and a GFX
scene capture.

### C. Installer, signing and CI (later)

Installer, code-signing certificate/reputation, update channel and Windows
CI are separate release-engineering decisions. GitHub Actions is
intentionally disabled; the local release process remains authoritative.

## Implemented gates for GX-I139

- **Static:** `test_platform_path_contract.py` keeps canonicalization in
  `platform.c`, capacity/existence checked and out of raw callers.
- **Package contract:** `test_windows_portable_contract.py` pins committed
  assets only, user-settings/preset exclusion, manifest/licenses/SBOM and the
  extracted `--test-only` smoke.
- **Portable layout:** `windows-portable-check` builds the cross target,
  stages and ZIPs the package, validates every manifest hash and runs the
  extracted `--test-only` under Wine when available.
- **Real Windows:** native 10/11 x64 smoke for `--title`, `--gfx`,
  `--showcase-y2k`, `--console-shell`, `--test-only`, module and scripting,
  with GPU/driver recorded. Wine is not a substitute for this row.

## Open questions and risks

- Is a portable unsigned ZIP acceptable as the first Windows beta asset, or
  does the project stay source-only until signing/installer exists?
- Should the first package be built from the cross-build or wait for a
  native MSYS2 path?
- Windows path semantics: `_fullpath` does not resolve reparse
  points/junctions like POSIX `realpath`; the POSIX traversal/symlink
  contract is not automatically a Windows security claim.
- GPU/driver variability for OpenGL 3.3+, audio backend behavior, long
  paths/UTF-8 and SmartScreen reputation remain unverified on real Windows.
- Release policy: adding binary assets changes the current source-only
  posture and needs maintainer approval, third-party notice/SBOM checks and
  a GPL source offer.

## Not verified

No native Windows 10/11 machine, real GPU/driver, installer, code signing
or native MSYS2 build was tested for this note. The portable ZIP was staged
and validated locally, and its extracted `--test-only` suite ran under Wine
on Linux. The ZIP is not published. Full `make check` did not complete green
on the research host because of repeated X11 `BadRRCrtc` display flakes in
different gates; the affected gates pass standalone, and the focused
package, check-fast, gates-check, sanitize and kernel checks pass. Support
claims remain with the maintainer.
