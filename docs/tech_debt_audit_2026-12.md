# Cross-cutting tech-debt audit — December 2026

<!-- //ai: GX-I169 report-only scoped tech-debt audit; no code, gate, threshold or default change. -->

**Status: draft, read-only.** Audited `8bcef49` with tracked-source searches,
Git object reads and read-only Python comparisons. No build, test, proof,
capture or GPU/display gate was run. The worktree already contained
user-owned modified/untracked files; they were not treated as repository
content.

**Verdict:** no new P0. Four P1 findings affect gate evidence or release
artifacts, and five P2 findings cover reference/ownership drift. Renderer
correctness and C↔Lean correspondence are out of scope and remain tracked by
GX-I187/GX-I188/GX-I171.

## P1 — admission and release evidence

| # | Finding | Evidence and impact | Smallest follow-up |
| --- | --- | --- | --- |
| 1 | Checked shader inventory is stale and can depend on untracked files. | `docs/gfx_shader_inventory.md:89-90`, `scripts/fixtures/rhi_gles/main.c:65-67`, `scripts/gen_shader_inventory.py:141-148`. `python3 scripts/shader_inventory_check.py` currently exits 1 with `SHADER_INVENTORY: STALE`. Regeneration changes both velocity rows; a simulated untracked source mention also changes the output because the generator includes `git ls-files --others`. | **GX-I121:** regenerate the two rows and make the checked index use a defined tracked/archive input set. Add an in-memory test that an untracked mention cannot change the checked output. |
| 2 | A missing default manifest silently downgrades the audit matrix. | `scripts/audit_summary.py:33,139-151,165-175,284-297`; `docs/gate_memory.md:165`. The fallback has 93 entries versus 212 in `gates.toml`, omits 119 names, drops capability metadata, and marks every fallback entry content-cacheable, including manifest `never` entries. A missing explicit `--manifest` errors; a missing default one does not. | **GX-I169:** require the default manifest too. Add a missing-default-manifest test that exits nonzero before dispatching any gate. |
| 3 | Release archive names and prefixes can describe a different version from the payload. | `scripts/release_archive.py:36-55,101-129,142-161`; `docs/release_hardening.md:109-111`. `--commit` selects archive bytes, but `version_label()` reads the current `readme.txt`. At HEAD that is `0.46.0`; `v0.45.0:readme.txt` is `0.45.0`, so the helper would name/prefix the older payload as `gX-v0.46.0`. `--check` never compares the archived readme version with the label. | **GX-I040:** derive the label from the selected ref and assert payload/version/prefix agreement in a two-ref fixture. |
| 4 | The standalone bloom audit's ACES-vs-AgX arm sets a hook with no reader. | `scripts/bloom_audit.py:104-105,115-117,292-304`; `docs/architecture.md:339`; `gates.toml:104-110`. `tonemap_aces` sends `GX_NO_AGX=1`, which has no tracked C reader. The arm compares that capture against the same base request and never establishes either named operator. The matrix `bloom` entry is `--quick` and excludes this arm. | **GX-I107/GX-I169:** remove the obsolete override documentation and have the arm explicitly select both operators. Add a CPU request contract and require the selected-operator trace before scoring the image comparison. |

## P2 — ownership, reference drift and maintenance

| # | Finding | Evidence and impact | Smallest follow-up |
| --- | --- | --- | --- |
| 1 | Three gate input patterns match no tracked path. | `gates.toml:99,1482,1493`; `scripts/test_gate_manifest.py:26-43`. the `scripts` `audit_` prefix and the `gfx.c`/`gfx.h` entries in `src/renderer/gfx` have no tracked matches; the latter two have real counterparts one directory up, already covered by `src/renderer`, so no shadow-gate selection miss was established. | **GX-I169:** validate exact inputs and require each glob to match a tracked path, with explicit exceptions for generated inputs. |
| 2 | Gate hook spelling and diagnostic ownership drift. | `scripts/view_effect_check.py:52-64,81-89`; `src/renderer/gfx/showcase.c:490`; `src/renderer/gfx/load.c:348-368`. The view-effect gate sends unread `GX_T_MOTION_BLUR`; the only `GX_T_MOTIONBLUR` reader is in showcase code. Nine diffraction tuning readers have no tracked script/doc consumer and are parsed in the normal load path. | **GX-I169:** check gate-supplied literal hooks against reader names and scene applicability. Give diffraction knobs one diagnostic owner and classify which are supported. |
| 3 | Standalone tools and one live guide lack a discoverable owner. | `scripts/balanced_reflection_check.py:15-41`, `scripts/material_debug_check.py:19-72`, `scripts/gfx_probe.py:6-11`, `scripts/smooth_glb_normals.py:6-10`, `docs/graphics_patchwork.md:5,48-50`. The first two are unregistered regression probes for live controls; the latter two are standalone analysis/authoring utilities with no inbound reference. The patchwork guide documents a live Make target but is absent from `docs/README.md` and the tool registry. | **GX-I070/GX-I169:** record each as a maintained gate, an ad-hoc tool, or a retirement candidate; link the guide. Keep the registry's curated scope explicit. |
| 4 | API reference advertises identifiers that cannot be found as written. | `docs/api_reference.md:585,630,898,909-910`; `src/audio/pad.c:321`; `src/tools/tools.h:63-64`. `gX_PAD_MUTE` is actually `GX_PAD_MUTE`; `gX_Tools_EditorSystem_Tick` is `tools_editor_system_tick`; no tracked `gX_Camera_ShakeStart` or `gX_ENABLE_GFXAI` exists. The declaration audit cannot catch doc-only names. | **GX-I169:** correct names and validate exact API identifiers/environment keys in the reference, with explicit exemptions for family patterns and historical examples. |
| 5 | CPU admission list has a dead regeneration instruction and sits outside the duplicate-test check. | `scripts/fixtures/check_cpu_tests.txt:1`, `scripts/check_cpu_runner.py:89-109`, `scripts/check_plan.py:68-79,205-221`, `Makefile:2125-2126`. The header names nonexistent `--write-manifest`; the planner sees the runner invocation but never expands its list into tests. All 73 entries resolve and none duplicate expanded Make recipes at HEAD, but a future cross-list duplicate would evade the current check. | **GX-I184:** label the manifest as curated and have `check-plan-check` consume the runner's existing manifest parser when checking test ownership. |

## Already tracked — do not duplicate

- **GX-I187:** MSAA/Hi-Z/shadow/display publication and true-LDR evidence.
  The bloom finding above is the missing hook in a separate standalone audit.
- **GX-I188:** C↔Lean model and guard correspondence, including known
  proof-pointer warnings. No proof-strength or correspondence finding is
  reopened here.
- **GX-I171:** RHI state/lifetime and shader-cache ownership, plus the GLES
  gate boundary. The GLES fixture matters here only as input to a stale
  generated index.
- **GX-I133/GX-I148:** buffer/pass freshness and lighting admission. The
  shadow input typos are manifest maintenance; they do not reopen lighting
  behavior.
- **GX-I173/GX-I174:** planar/SSR diagnostic and ownership debt, and dead
  shadow shader paths. This report does not relist those paths as new orphans.

## Confirmed clean

- `tool_index.py --check` passed: **28 tools**, generated index current.
- All **212** matrix script paths resolved; `check_plan.py --check` passed
  within its existing coverage, and the separate CPU-manifest join found zero
  duplicates at HEAD.
- SBOM regeneration matched the tracked SPDX file byte-for-byte.
- The shader scan found **169 sources**, zero unresolved includes and zero
  textual orphan candidates. Textual reachability is not runtime use.
- No broken relative Markdown file links or first-party, idea-less
  `TODO`/`FIXME` markers were confirmed in scanned documentation, source and tooling.
- Proof lock and documentation module counts agree internally.

## Residual coverage

Live worktree inventory freshness, the external proof checkout/tag, archive
byte reproducibility, and runtime reachability were outside this pass.
`arena.glb` and three brushed AO/metalness/roughness maps remain
disposition candidates rather than proven dead resources because asset
browsing can still reach them.

No source, gate, threshold or default change is made by this report.

## Follow-up controls (2026-12-03)

- **P1-1 fixed:** `gen_shader_inventory.py` now scans tracked files only, the
  checked index was regenerated, and `shader-inventory-check` passes. A
  command-level control asserts the corpus query uses `--cached` and not
  `--others`.
- **P1-2 fixed:** `audit_summary.py` now requires a manifest even when
  `--manifest` is omitted; a missing default errors before gate dispatch.
  Tests cover the default-missing and explicit-missing cases.
- **P1-3 fixed:** archive labels now come from the selected commit's
  readme, and `--check` rejects a payload whose archived version does not
  match the label. A two-ref unit fixture covers the mismatch.
- **P1-4 fixed code-side:** `GX_TONEMAP_OP=aces|agx` now selects the display
  operator, and the bloom request set captures both explicitly. The image arm
  remains deferred until the display isolation clears.
- **P2-1 fixed:** `gates.toml` now uses the audit-script prefix and the actual
  `src/renderer/gfx.c`/`gfx.h` paths; a manifest test requires every declared
  input/group/shared/build pattern to match a tracked path.
- **P2-3 mostly fixed:** the standalone reflection/material/probe/GLB tools and
  the patchwork gate are registered in `tools.toml`; the guide is linked from
  `docs/README.md`. Hook-spelling/scene-applicability review remains open.
- **P2-4 fixed:** API-reference names now point at `GX_PAD_MUTE`,
  `tools_editor_system_tick` and the camera view-request surface; the stale
  AI build-flag name is removed.
- **P2-5 fixed:** the CPU manifest header is curated rather than claiming a
  nonexistent writer, and `check-plan-check` now consumes the manifest parser
  and fails if a manifest test also appears in the expanded `check` lane.
