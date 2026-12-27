# gX — Feature owner index

<!-- [ai: idea=GX-I269] curated feature-to-owner lookup; generated inventories remain authoritative. -->

This is a curated starting point for finding the code, docs, resources, tests
and focused gates for a named engine feature. It is orientation, not an
exhaustive symbol list or an API contract: subsystem docs, headers, the root
[`CMakeLists.txt`](../CMakeLists.txt) and [`gates.toml`](../gates.toml) remain
authoritative.

For gate details, run `python3 scripts/gates.py explain <gate>` or inspect
`gates.toml` and the Makefile target. For generated inventories, see
[`docs/tools.md`](tools.md), [`docs/gfx_shader_inventory.md`](gfx_shader_inventory.md),
[`docs/gfx_feature_editor_map.md`](gfx_feature_editor_map.md) and the
source-level `scripts/symbol_census.py`.

## Rendering

| Feature / search terms | Implementation and entry | Docs / contracts | Resources | Tests and focused gates |
|---|---|---|---|---|
| **SSR** (screen-space reflections) | `src/renderer/gfx/ssr.h`; `gX_RendererGFX_Draw_SSR` in `src/renderer/gfx/draw.{h,c}`; `Pass_Run_Ssr` in `src/renderer/gfx/gfx_pipeline.c`; Hi-Z helpers in `draw.c`/`ssr.h` | [`ssr_resolution.md`](ssr_resolution.md), [`reflection_pack.md`](reflection_pack.md), [`gfx_root_canon.md`](gfx_root_canon.md) | `resources/shader/gfx_ssr.frag` (plus temporal/aux shaders) | `make ssr-resolution-check`, `make ssr-hiz-route-check`, `make planar-ssr-fallback-check`; `gates.toml` gates such as `ssr-resolution`, `ssr-hiz-route`, `ssr-aux-pair` |
| **TAA** (temporal anti-aliasing) | `src/renderer/gfx/taa.{h,c}`, `temporal_history.{h,c}`; dispatch in `gfx_pipeline.c` | [`gfx_pipeline_contract.md`](gfx_pipeline_contract.md), [`reflection_normal_contract.md`](reflection_normal_contract.md) | `resources/shader/gfx_taa_resolve.frag` | `gX_Tests_TAA` in `src/main_tests.c`; `scripts/test_planar_taa_contract.py`, `test_taa_video_check_contract.py`; `make taa-resolve-acceptance-check`; `gates.toml` `taa-resolve-acceptance`, `taa-video` |
| **Bloom** | `src/renderer/gfx/bloom.{h,c}`; `Pass_Run_Bloom` in `gfx_pipeline.c` | [`bloom_audit.md`](bloom_audit.md), [`gfx_pipeline_contract.md`](gfx_pipeline_contract.md) | `resources/shader/gfx_bloom_{extract,blur_h,blur_v,composite}.frag` | `make bloom-audit`; `scripts/test_bloom_intensity.py`; `gates.toml` gate `bloom` |
| **DOF** (depth of field) | `src/renderer/gfx/dof.{h,c}`; dispatch in `gfx_pipeline.c` | [`gfx_pipeline_contract.md`](gfx_pipeline_contract.md), [`gfx_root_canon.md`](gfx_root_canon.md) | `resources/shader/gfx_dof_{coc,blur,composite}.frag` | `scripts/test_dof_resolution_contract.py`; `make dof-resolution-check`; `gates.toml` gate `dof-resolution` |
| **Water** (surface, buoyancy, wading) | `src/renderer/water.{h,c}`; `gX_RendererGFX_Draw_Water` in `src/renderer/gfx/draw.c`; `src/physics/fluid.{h,c}` and scene bridge in `src/scene/physics.c` | [`api_reference.md`](api_reference.md), [`physics.md`](physics.md), [`gfx_root_canon.md`](gfx_root_canon.md) | `resources/shader/water.vert`, `water.frag` | `make water-check`; `scripts/test_gfx_water_reflection_contract.py`, `test_water_*`; `gates.toml` gates `water`, `water-authoring`, `water-refraction`, `water-wade`, `physics-water-entry` |
| **gX-240 / 240p console** | Virtual-screen state/filter across `src/gui/binding.c`, `src/gui/console_state.c`, `src/settings.c`, `src/renderer/renderer.c`, `src/gui/gui.c` | [`console_240p.md`](console_240p.md) | — | `make console-check`; contract tests `scripts/test_console_shell_check.py`, `scripts/test_console_osd_check.py`, `scripts/test_console_playback_check.py`, `scripts/test_console_ssaa_check.py`; `gates.toml` gates `console-shell`, `console-osd`, `console-playback`, `console-ssaa`, `console-prism`, `console-ray1`, `console-particle`, `console-grain`, `console-cartridge` |

## Tooling, scripting and infrastructure

<!-- [ai: idea=GX-I338] agent protocol slices 4–5 add the local socket/named-pipe transport and optional gx_shell script provider docs and tests. -->
<!-- [ai: idea=GX-I339] read-only resources and editor.state observe queries and tools availability metadata. -->
<!-- [ai: idea=GX-I340] bounded structured command audit ring and audit.recent query. -->
<!-- [ai: idea=GX-I341] read-only runtime modules query and module slot introspection. -->
| Feature / search terms | Implementation and entry | Docs / contracts | Resources | Tests and focused gates |
|---|---|---|---|---|
| **Agent communication protocol** (GX-I338 slices 1–5 + Astra hardening; GX-I339, GX-I340 and GX-I341 follow-ups) | `src/tools/agent/agent_protocol.{h,c}` (GX-I339 read-only `resources` and `editor.state` queries, `tools[].available`, pure read-only host state via `gX_EditorHost_IsOpenState`/`ActiveState` in `src/tools/editor_host.{h,cpp}`; GX-I340 bounded 32-entry in-memory command audit ring with `audit.recent`, per-request transport/client/capability/provider/readOnly/ok/error records and `max_audit_entries`; GX-I341 read-only runtime `modules` query over dev-only module info accessors; slice 5 provider ABI types/constants, static `script.load`, dynamic `script.<suffix>`, author/channel-only policy, strict recursive JSON validation, canonical raw/serialized 32 KiB result cap, bounded out-of-place path redaction, provider metadata/watchdog mapping); `--agent-query`/`--agent-file`/`--agent-out`/`--agent-stdio`/`--agent-socket`/`--agent-capability` in `src/main_parse.c` and `src/main.c`; unload persistence guard in `src/main_unload.c`; per-frame channel update in `src/main_loop.c`; scene support check in `src/scene/scene.{h,c}`; local Unix-socket/named-pipe transport, sibling-lock startup serialization, multi-client main-thread executor, per-client bounds/isolation and main-thread log-tap event queueing in `src/tools/agent/agent_protocol.{h,c}`; optional `gX_Module_AgentProvider` resolution (first structurally valid active slot in load order, skipping absent/old/invalid declarations) and dev-only `gX_Module_GetAgentProvider` in `src/module/module.{h,c}`; provider export in `src/module/gx_shell.c`; `src/scripting/provider.cpp` (module-only `AgentCmd_*` discovery/validation, shared function/type rejection, compile-only load with deferred global initializers/lazy init/quarantine/hook removal, provider-owned slots, transactional hot reload with root re-admission, unique module names/ownership separation, nested-hook/per-line-wall-clock watchdog with aborting callbacks and engine context callbacks for bounded destructor/global-cleanup contexts + `GX_T_AGENT_PROVIDER_TIMEOUT_MS`/`GX_T_AGENT_PROVIDER_MAX_LINES`, post-cleanup shell-state restore, auto-GC-disabled cleanup guard on provider reload/shutdown, hook-exception propagation, UTF-8-safe describe, full-basename collision comparison, basename/generic provider logs); `src/scripting.cpp` and `src/scripting/script.{h,cpp}` (`AddScript` failure cleanup, unique `gx_script_<serial>` module names, ordinary reload restart semantics vs compile-only provider reload, agent-mode automatic state-save skip for slice-5+ shell); `src/scripting/hooks.{h,cpp}` (`Hook_RemoveAll(NULL)` removes all; script-module hooks including delegates removed before and after discard; guard-aware hook suspension/exception handling); `src/common/admission.c` (POSIX/Windows root containment and junction-aware realpath); `src/common/marshal/json_impl.{h,c}` (unpaired-surrogate/embedded-NUL-key parsing and strict tree checks); log tap/console stream/rolling history in `src/common/log.{h,c}` | [`agent_protocol.md`](agent_protocol.md), [`scripting.md`](scripting.md), [`dynamic_modules.md`](dynamic_modules.md), [`c_abi.md`](c_abi.md), [`api_reference.md`](api_reference.md) | — | `gX_Tests_AgentProtocol` in `src/main_tests.c` (including local invalid-endpoint checks, GX-I339 read-only resources and editor.state snapshots, early defer and safe absolute-resource-name redaction, GX-I340 command audit fields/privacy/ring wrap), `gX_Tests_JSON` (lone-surrogate/NUL-key parse rejects) and `gX_Tests_CommonReuse` (POSIX backslash containment); `scripts/cli_contract_check.py` (offline queries/batches, capability metadata, GX-I339 `resources`/`editor.state` descriptors and `tools[].available`, GX-I340 `audit.recent` descriptor/limits/fresh-empty/in-batch audit, GX-I341 `modules` descriptor, `script.load` unavailable descriptor, early capabilities excluding script commands, provider limits, color-code conflict, `--agent-socket` help/conflicts/endpoint parsing); `scripts/debug_check.py` (runtime agent protocol with one-shot pending-default resources, inactive/active `--gfx-editor` gfx and `--wavetable-editor` editor state including host-open/host-active distinction, empty default `modules` snapshot and file/stdio/socket command audit entries with hidden-args check, live stdio channel with default resource load, editor state and module snapshot, local Unix-socket multi-client leg covering metadata, multi-client isolation, stale/live/security probes, EOF/reconnect, malformed validation, actions/no-save, CRLF boundaries and fairness; malformed/boundary/EOF/broken-stdout/theme-routing, boot-test capability, default no-provider/absent-provider legs with observe denial, runtime query/file `channel_required` and strict JSON surrogate/escaped-backslash raw cases); `scripts/scripting_check.py` provider leg (temp `GX_SCRIPT_DIR`/`GX_SCRIPT_SCAN=0`/`GX_SCRIPT_STATE` sentinel and clean `SETTINGS_SEED`; module provider available with zero dynamic commands before load; GX-I340 provider/dynamic-command audit entries; GX-I341 loaded `gx_shell` module metadata and hook flags; load/idempotency; compile-only deferred global initializers and `main()` not run including rejected scripts; lazy global init under watchdog/state guard, suspended-init timeout/quarantine, failed-init hook removal and reload recovery; `AgentCmd_` echo/metadata/forced policy; observe restrictions including namespace denial; path rejection matrix, shared-declaration rejection, compile/validation errors and failed-add cleanup (compile error then valid rewrite); 8/9-script and 16/17-command capacities; long UTF-8 basename boundary and long distinct basenames; spin/Sleep/nested-hook/exception-hook/destructor-loop and global-destructor reload/shutdown bounds; line-budget vs wall-clock env overrides with early-interruption marker; raw/canonical 32 KiB result boundaries via a real local Unix socket plus same-process peer liveness; strict JSON result surrogate/NUL-key/NUL-value/escaped-backslash cases; exception recovery and Quit/Fail/destructor isolation with clean exit; transactional hot reload rejecting compile/validation/admission replacements while keeping old module/commands and hooks, recovering on valid edits, and removing delegate/teardown hooks; deferred cyclic garbage across rejected loads; settings in-memory/no-save checks; no automatic script-state save with explicit `ScriptSaveState()` still writing); `make cli-check`, `make debug-check`, `make check-scripting`; `scripts/module_exports.py --check` stays green (optional provider export does not change the host export list) |
| **Developer console / AngelScript shell** (distinct from the 240p console) | `src/console/console.c`, `console_exec.cpp`, `console_panel.cpp`; optional `gx_shell` target with `GX_USE_ANGELSCRIPT=ON`; module host in `src/module/`; optional agent script provider in `src/scripting/provider.cpp` and `gX_Module_AgentProvider` export in `src/module/gx_shell.c`; unique AngelScript module names and script-module hook removal in `src/scripting/script.{h,cpp}`/`hooks.{h,cpp}` | [`scripting.md`](scripting.md), [`dynamic_modules.md`](dynamic_modules.md), [`api_reference.md`](api_reference.md) | `resources/script/` (incl. `demo/ident_broadcast.as`, `demo/stage_compositor.as`) | `make check-scripting`; `scripts/scripting_check.py` (incl. agent script provider leg) |
| **Rigid-body physics & simulation** | `src/wrappers/physics.{h,c}`, `src/physics/{physics,ragdoll,em,thermal,fluid,elements}.{h,c}`, `src/scene/physics.{h,c}` | [`physics.md`](physics.md), [`api_reference.md`](api_reference.md) | — | `src/physics/physics_tests.c` (`gX_Tests_Physics*`), `src/scene/physics_tests.c` (`gX_Tests_ScenePhysics`), runner in `src/main_tests.c`; `make physics-editor-check`; `gates.toml` `physics-water-entry`, `water-wade`, `water-pool` |
| **GFX editor & authoring panels** | `src/tools/tools.c`, `src/tools/editor_host.cpp`, `src/tools/gfx/gfx_editor.cpp`, `gfx_editor_ui.{h,cpp}`, leaf panels (`*_panel.cpp` with matching headers; water/glass share `src/tools/gfx/surface_panels.h`); public `gX_Tools_*` API in `src/tools/` headers | [`editors.md`](editors.md), [`gfx_feature_editor_map.md`](gfx_feature_editor_map.md), [`editor_framework.md`](editor_framework.md), [`imgui_ui_framework.md`](imgui_ui_framework.md), [`presets.md`](presets.md) | `resources/tools/gfx_editor.json` (plus shipped presets) | `scripts/test_gfx_editor_ui_split.py`, `test_gfx_editor_imgui_contract.py`, `test_editor_host_check.py`, `test_gfx_feature_editor_map.py`; `make editor-system-check`, `make editor-host-check`, `make editor-input-check`, `make gfx-editor-layout-check`, `make gfx-feature-editor-map-check`, `make gfx-bug-report-check` |
| **Logging** | `src/common/log.{h,c}`; frame scopes in `src/main_loop.c`; Scene log filter in `src/tools/gfx/debug_panel.cpp` | [`debugging.md`](debugging.md), [`api_reference.md`](api_reference.md) | — | `scripts/test_logging_contract.py`, `test_log_level_audit.py`, `scripts/debug_check.py`; `make logging-check`, `make debug-check` |
| **Runtime profiler** (distinct from verification-lane `check-profile`) | `src/common/profiler.{h,c}`; frame checkpoints in `src/main_loop.c`; Scene Profiler tree in `src/tools/gfx/debug_panel.cpp` | [`debugging.md`](debugging.md), [`api_reference.md`](api_reference.md) | — | `gX_Tests_Profiler` in `src/main_tests.c`; `scripts/test_profiler_hierarchy.py`, `scripts/profile_check.py`; `make gfx-profile-check` (`gates.toml` gate `profile`) |
| **Presets & schemas** | `src/common/schema.h`, `src/common/marshal/schema_json.c`, `src/renderer/gfx/schema.{h,c}`, `src/renderer/{background,postprocess,raymarch}/schema.c` | [`presets.md`](presets.md), [`api_reference.md`](api_reference.md), [`gfx_root_canon.md`](gfx_root_canon.md) | `resources/tools/*.json` | `scripts/test_material_schema_contract.py`, `test_gfx_preset_external_check.py`, `test_gfx_preset_overwrite_contract.py`; `make gfx-preset-external-check`, `make gfx-preset-overwrite-check` |
| **Dynamic modules & ABI** | `src/module/module.{h,c}`, `src/module/gx_shell.c`, `src/module/devcube.c`; curated export list `modules/module_exports.txt`; optional module-exported `gX_Module_AgentProvider` symbol resolved per slot, dev-only `gX_Module_GetAgentProvider` accessor returns the first structurally valid active slot in load order (skips absent/old/invalid declarations), and provider snapshot identity handling (no host-struct/ABI-version/export-list change); dev-only read-only `gX_Module_InfoCount`/`InfoName`/`InfoFlags` and `GX_MODULE_MAX`/`GX_MODULE_FLAG_*` inspect active slots by pointer checks only | [`dynamic_modules.md`](dynamic_modules.md), [`c_abi.md`](c_abi.md), [`api_reference.md`](api_reference.md) | `resources/script/` | `make check-scripting`, `make module-exports`; `scripts/mingw_module_check.py`, `scripts/module_exports.py` |
| **Audio, SFX, synth** | `src/audio.c`, `src/audio/sfx.c`, `src/audio/synth.c`, `src/wrappers/audio.c`; synth/sfx tests in `src/audio/` | [`audio.md`](audio.md), [`api_reference.md`](api_reference.md) | `resources/audio/presets/`, `resources/audio/wavetable/` | `src/audio/sfx_tests.c` (`gX_Tests_AudioSFX`), `scripts/test_audio_synth_contract.py`; `--test-only` runner in `src/main_tests.c` |
| **gxmath** | `src/gxmath/` (vectors, matrices, quaternions, easing, SDF, FFT, calculus, physics) | [`math_pass.md`](math_pass.md), [`api_reference.md`](api_reference.md) | — | `scripts/math_pass.py`, `scripts/test_math_pass.py`, `scripts/test_math_boundary_contract.py`, `scripts/test_math_boundary_native.py`; `make math-check` |

## Search tips

- **Duplicate basenames are common.** Search with a qualified path or symbol:
  `shader.h` exists in seven directories, `schema.c` in five, `physics.c` in
  four. Examples above use repository-relative paths where ownership matters.
- **SSR has no `ssr.c`.** `src/renderer/gfx/ssr.h` holds helpers/contracts and
  `gX_RendererGFX_SSR_CacheLocs` is a known-missing declaration; the main draw
  is `gX_RendererGFX_Draw_SSR` in `draw.c`, dispatched by `Pass_Run_Ssr` in
  `gfx_pipeline.c`.
- **Private editor helpers use lower-case names.** `gfx_editor_*` leaf panels
  usually have matching `*_panel.cpp`/`.h` files; the water and glass leaves
  share `src/tools/gfx/surface_panels.h`; public tool entry points use
  `gX_Tools_*`.
- **Debug hooks are literal environment names.** Search
  `getenv("GX_...")` in `src/` and the exact name in `scripts/`; the same hook
  often has gate-only, failure-injection and diagnostic uses. User-facing
  hooks are documented in [`debugging.md`](debugging.md) and subsystem docs;
  not every internal hook is a supported setting.

## Registering code, tests and docs

- **C/C++ sources:** add the header and implementation under the owning
  subsystem and register translation units in the root
  [`CMakeLists.txt`](../CMakeLists.txt) (`GX_SOURCES` and conditional profile
  lists). `src/CMakeLists.txt` is a partial legacy list not consumed by the
  root build; do not edit it for new files.
- **Public API / enums:** update [`api_reference.md`](api_reference.md);
  follow the naming and `String()` conventions in [`AGENTS.md`](../AGENTS.md)
  and [`static_analysis.md`](static_analysis.md); verify declared-vs-defined
  coverage across executable and engine-core objects with
  `make api-definition-check`.
- **Shaders and resources:** add files under `resources/`; after shader
  changes run `python3 scripts/gen_shader_inventory.py --write` and check with
  `--check`. Every new non-code asset needs a `license/provenance.json` entry
  and the clearance rules in [`ai_policy.md`](ai_policy.md).
- **C unit tests:** keep subsystem tests beside their owner where possible and
  register them in the normal `gX_Tests` runner in `src/main_tests.c` (the
  `#ifdef GX_LEAN_RELEASE` block near the top is only the Release stub, not
  the test list). Lean Release intentionally excludes the unit suite; see
  [`lean_gate.md`](lean_gate.md).
- **Python contract/runtime tests:** name them `test_*.py` under `scripts/`;
  wire CPU-only tests into `scripts/fixtures/check_cpu_tests.txt`. Behavioural
  gates are declared in `gates.toml` and normally exposed through Makefile
  targets; use `scripts/gates.py explain <gate>` and the naming guidance in
  [`../scripts/README.md`](../scripts/README.md).
- **Docs:** add the contract under `docs/`, link it from [`README.md`](README.md)
  (or this index) and record durable decisions/ideas in [`ideas.md`](ideas.md).

## Existing inventories and entry maps

- [`architecture.md`](architecture.md) — execution entry points, layer order
  and frame draw order.
- [`api_reference.md`](api_reference.md) — public `gX_*` family index.
- [`tools.md`](tools.md) — generated script/engine-tool registry.
- [`change_impact_index.md`](change_impact_index.md) — generated advisory
  change-impact/pilot paired-update index.
- [`code_lookup_index.md`](code_lookup_index.md) — generated gate/script/Make
  alias, fixture and duplicate-source-basename lookup; [`hook_inventory.md`](hook_inventory.md)
  lists literal hook references with advisory classes.
- [`gfx_shader_inventory.md`](gfx_shader_inventory.md) — generated shader
  classification and references.
- [`gfx_feature_editor_map.md`](gfx_feature_editor_map.md) — renderer feature
  to editor-control correspondence.
- [`physics.md`](physics.md) — physics layer/file ownership table.
- [`../scripts/README.md`](../scripts/README.md) — script naming and stable
  entry points.
