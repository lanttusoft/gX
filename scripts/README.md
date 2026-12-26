# gX scripts

<!-- //ai: navigation index for the flat script tree; no mass move yet. -->

This directory is still mostly flat (more than 800 Python files at this
revision). This page is the working index; a future layout will mirror `src/`
domains. No mass move has happened.

<!-- [ai: idea=GX-I269] point at authoritative lookup surfaces for alias-heavy gate names. -->
For gate lookup, `scripts/gates.py list/explain`, `gates.toml`,
`docs/tools.md` and the Makefile targets are authoritative; script, target and
manifest names do not always map one-to-one (for example `profile_check.py` is
run by `make gfx-profile-check`, while `check-profile` profiles verification
lanes rather than the engine profiler).
[`docs/feature_owner_index.md`](../docs/feature_owner_index.md) collects
the curated feature-level rows.

## Stable entry points

Keep these at the top level or provide a compatibility shim if the tree is
ever reorganized:

- `audit_common.py` — shared gate/capture helpers; imported by many gates.
- `gate_scratch.py` — run one gate with isolated scratch and cleanup.
- `scene_image_sampler.py` — deterministic `/samples` scene/template image
  capture for aesthetic review, with manifest, index and contact sheet.
- `gates.py` — gate manifest/plan/run CLI.
- `env_preview.py` — build-free local capability/gate-prerequisite preview
  (`make env-preview`; report-only, no installs).
- `change_impact.py` — advisory change-impact lookup from `change_impact.toml`
  (producer/generated output, focused tests, gates/capabilities/profiles and
  paired updates; report-only, `make change-impact`).
- `code_lookup.py` — searchable gate/script/Make-target/tool/plan alias map,
  literal hook references, fixture index and duplicate source basenames
  (generated `docs/code_lookup_index.md` and `docs/hook_inventory.md`).
- `unit_result.py` — strict native `--test-only` real-suite validator
  (rejects the Release stub; used by Make recipes and evidence wrappers).
- `hardened_lane.py` — aggregate opt-in compiler hardening, sanitizer, Clang
  and TSan evidence orchestrator (`make check-hardened`; PASS/FAIL/SKIPPED/
  UNAVAILABLE summary, no new certification claim).
- `module_policy_check.py` — native-module trust policy audit: default builds
  load only explicit `--module`/`GX_MODULE` paths, `GX_MODULE_AUTOLOAD` is a
  development-only CMake opt-in, clean packages reject module binaries, and
  runtime probes distinguish explicit load/ABI/missing failures from
  unavailable optional features.
- `persistence_failure_check.py` — compiles and runs a native harness for
  `gX_Platform_WriteFileAtomic`/`gX_Platform_ReplaceFile`: injected
  open/write/flush/close/replace failures, durable and non-durable writes,
  previous-content preservation, empty writes, temp cleanup and concurrent
  writers (`make persistence-failure-check`).
<!-- [ai: idea=GX-I276] vendor manifest/tree/patch health audit. -->
- `vendor_health_check.py` — verifies `vendor.toml`/`vendor.lock.json`:
  pinned header versions, salted tree digests and scope coverage for raylib,
  AngelScript, glad GLES, Dear ImGui and rlImGui, SBOM/NOTICE sync, and
  declared raylib patch hashes/applied state (`make vendor-health-check`).
<!-- [ai: idea=GX-I275] external-content admission probe. -->
- `external_content_check.py` — audits the shared `gX_Admission_*` contract
  used by GFX presets, path overrides and glTF sidecars, and compiles a native
  harness for scheme/traversal rejection, pseudo-root refusal, root
  containment, symlink escapes, regular/directory admission and size caps
  (`make external-content-check`).
- `api_definition_check.py` — declared-vs-defined public API baseline across
  executable and engine-core objects (C++ symbols demangled).
- `smoke_run.py` — bounded scene-smoke runner that retains failure logs under
  scratch and prints a bounded tail/replay command.
- `verify_advice.py` — report-only verification ladder advice
  (`make verify-advice`; combines plan context, touched surfaces and local
  capability probes; never builds/runs gates/edits files).
- `gate_importance.py` — report-only gate importance/relevance inventory
  (`make gate-importance`; joins plans, certificates, capabilities, selection
  reasons and receipt timings with advisory `gate_importance.toml`; never
  alters selection, cache, plans, receipts or certificates).
- `tool_index.py` — validate `tools.toml` and generate `docs/tools.md`.
- `repo_ecosystem.py` — local multi-repo inventory and ledger.
- `worktree_inventory.py` — per-repository branch/worktree inventory.
- `release.py`, `sbom.py`, `secret_scan.py`, `certify.py` — release/evidence
  entry points.
- `dogfood.py` — generate/validate the private owner walk forms, feedback
  trees and campaign report; on-demand only, never a release prerequisite.

## Current naming convention

- `test_*.py` — unit/contract tests, discovered by `unittest`.
- `*_check.py` — runtime or source gates, usually referenced by
  `gates.toml`/`Makefile`.
- `gfx_*`, `rhi_*`, `ssr_*`, `reflection_*`, `oracle_*`, `shadow_*`,
  `light*`, `fog_*`, `water*`, `terrain*`, `sky_*`, `bloom_*`, `taa_*`,
  `dof_*` — renderer/GFX probes and gates.
- `gui_*`, `ui_*`, `editor_*`, `dock_*`, `layout_*`, `theme_*`, `cursor_*`
  — editor/GUI.
- `physics_*`, `audio_*`, `synth_*`, `scene_*`, `asset_*`, `preset_*`
  — subsystem checks.
- `release_*`, `proof_*`, `lean_*`, `sbom_*`, `secret_*`, `certify_*`
  — release/proof tooling.

## Target layout (future)

```text
scripts/
  README.md
  lib/            shared helpers and stable CLIs
  gates/
    renderer/gfx/
    renderer/postprocess/
    rhi/
    tools/editor/
    ...
  tests/
  audits/         one-off probes and evidence generators
  fixtures/
  release/
  tools/
```

Rules for new files:

- Put the file under the `src/` seam that owns the contract.
- Cross-cutting tooling goes in `lib/` or `gates/` root, not an arbitrary
  subsystem.
- Keep the stable entry points above at the root until the migration is
  deliberate.
- Update `gates.toml`, `Makefile`, `tools.toml` and `docs/tools.md` in the
  same change as any move.

A local census maps the current files to proposed paths; it is not committed
and is not cleanup authorization.
