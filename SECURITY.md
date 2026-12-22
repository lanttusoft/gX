# Security policy

gX is a GPLv3 game engine. Security reports are welcome, but this project does
not promise a fixed response time.

## Reporting

Do **not** open a public issue for a suspected vulnerability. Use GitHub's
private vulnerability reporting for this repository when it is enabled, or
contact the maintainer privately through the repository owner account.

Include:

- affected commit/tag and platform;
- minimal reproduction steps;
- whether the issue is reachable in the default build or only in an opt-in
  tool/feature;
- logs with secrets, personal paths and private assets removed.

## Scope

The engine, build scripts, resource loaders, presets and optional system
dependencies are in scope. Third-party content and the author's private
development archive are not published here. Issues in a third-party
dependency should also be reported to that project.

License, provenance, attribution and trademark concerns are **not** security
vulnerabilities; follow [`LEGAL.md`](LEGAL.md) for those.

## External content admission

<!-- [ai: idea=GX-I275] shared local-only admission contract for presets/assets. -->
External presets, resolved asset paths and glTF sidecars pass through the
shared `gX_Admission_*` helpers (`src/common/admission.h`). The contract
accepts local paths only: URI/`data:`/`file:` schemes, POSIX `/proc`/`/sys`/
`/dev` targets, parent traversal in either separator spelling, relative
colon/drive forms, non-regular file targets, symlink escapes from the
configured root and files over caller size caps are rejected. Canonical paths
come from `gX_Platform_RealPath`; glTF sidecar resolution distinguishes
`ENOENT`/`ENOTDIR` from other canonicalization failures and fails closed on the
latter. `make external-content-check` audits this wiring and runs native
boundary probes. This is not a sandbox or TOCTOU guarantee: absolute asset
paths remain an explicit trusted-input escape hatch, and external presets
should still be loaded only from trusted sources.

## Not security boundaries

The local module/Host ABI and the Battle LAN prototype are development
interfaces, not authenticated network security boundaries. Default builds
never implicitly scan `modules/`; explicit `--module`/`GX_MODULE` native code
is trusted operator-supplied executable code and is not sandboxed. The
`GX_MODULE_ABI_VERSION`/struct-size handshake is a compatibility check, not
authentication or isolation, and clean packages ship no module binaries. Do
not expose development modules, tool servers or unauthenticated game sessions
to untrusted networks.
