# Vendor health

<!-- [ai: idea=GX-I276] vendored dependency manifest, lock and patch audit. -->
`vendor.toml` is the human-readable contract for the third-party source trees
vendored directly in this repository. `vendor.lock.json` is the generated
deterministic digest lock. `make vendor-health-check` verifies both locally;
it never fetches upstream code, talks to the network or modifies files.

## Scope

The scoped trees and generated bundles are:

- `external/raylib` — raylib `6.1-dev` (zlib/libpng), including its bundled
  headers and the four gX patches under `patches/raylib-*.patch` (including
  the program-use observer callback seam used by the RHI cache);
- `external/angelscript` — AngelScript `2.38.0` source subset (zlib/libpng);
- `external/glad_gles32` — generated glad `2.0.8` GLES 3.2 loader
  (`(WTFPL OR CC0-1.0) AND Apache-2.0`);
- `src/tools/imgui` — Dear ImGui `1.92.8 WIP` (MIT) and rlImGui (zlib),
  excluding the declared project-owned `imgui_gx*`, `imgui_property*` files.

Every file under the declared scope directories must belong to exactly one
component or to the declared project-owned list. Adapted formulations and
references recorded in `license/NOTICE.md` / the SPDX SBOM (raymath lineage,
shader algorithms, NTSC/CRT, ODE, proof dependencies) stay covered by that
attribution contract rather than tree-hash entries.

## What the check verifies

- `vendor.toml` schema, required fields, paths and declared license files;
- pinned versions parsed from headers/README patterns (raylib, Dear ImGui,
  AngelScript, glad) and `vendor.lock.json` freshness;
- salted SHA-256 tree digests (relative path, length and bytes for every
  vendored file) and patch file digests, so unrecorded edits or missing files
  fail closed;
- SBOM package names, versions and declared licenses in `sbom/gX.spdx.json`;
- required notices in `license/NOTICE.md`;
- every patch under `patches/*.patch` is declared, hashed and reverse-applies
  cleanly to the vendored raylib tree (`git apply --directory=external/raylib
  --reverse --check`);
- no undeclared files in the vendor scope directories.

## Commands

```bash
make vendor-health-check
python3 scripts/vendor_health_check.py --check
python3 scripts/vendor_health_check.py --json
python3 scripts/vendor_health_check.py --write   # deliberate vendor updates
```

`scripts/apply_raylib_patches.sh` (called by `build.sh`) uses the same
repository-root `git apply --directory=external/raylib` addressing, so
already-applied patches are detected instead of being silently skipped from a
subdirectory.

## Updating a vendor

Owner-approved updates should be a dedicated slice: replace/patch the vendored
files, refresh or remove the relevant patch files, update `vendor.toml` and
the SBOM/NOTICE entries, regenerate `vendor.lock.json` with `--write`, update
focused contract tests, and run the full admission lane. Never bump versions
by editing the lock alone.

## Limitations

This is an offline local integrity and provenance check, not a vulnerability
scanner, CVE feed, semantic-version freshness check, license legal review or
upstream authenticity proof. It does not hash adapted reference snippets or
assets; those remain under NOTICE, provenance and citation review. Patch state
checking requires Git and a normal repository checkout; `--no-patch-check`
exists for diagnostics only and is not admission evidence. The lock detects
accidental drift and stale contracts, not a malicious actor with write access
to both code and lock.
