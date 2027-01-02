# gX documentation index

Start here:

- [Getting started — the first five minutes](getting_started.md) — build, pick
  a front door, settings/saves, help and headless captures.
- [gX readme](../readme.txt) — what gX is, build, license and controls.
- [Contributing](../CONTRIBUTING.md), [support](../SUPPORT.md), [security policy](../SECURITY.md), [license and provenance concerns](../LEGAL.md), [code of conduct](../CODE_OF_CONDUCT.md).
<!-- //ai: public agent entry points. -->
- [Agent guide](../AGENTS.md) — harness-neutral workflow for AI coding
  agents; [AI-assisted contributions](../AI_CONTRIBUTING.md) — the short
  review and provenance checklist.
- [Agent protocol](agent_protocol.md) — dev-only headless JSON query and
  command-file interface (GX-I338 slices 1–5; GX-I339 read-only `resources`
  and `editor.state` queries; GX-I340 command audit; GX-I341 `modules`
  snapshot): offline capabilities, runtime state, settings, logs, resources,
  editor state, module metadata and `audit.recent`, plus atomic JSONL
  responses.
- [Changelog](../CHANGELOG.md) — released versions and current changes.
<!-- [ai: idea=GX-I269] feature lookup entry and missing workflow/audit index links. -->
- [Feature owner index](feature_owner_index.md) — curated feature → source,
  docs, resources, tests and focused gates; start here when you know the
  feature name, not the file.
<!-- //ai: versioned idea/outcome memory, separate from session handoffs. -->
- [Ideas and decisions](ideas.md) — search before proposing work; retains done,
  partial, deferred, declined and superseded ideas with reasons and sources.
- [Speculative ideas — not a roadmap](speculative_ideas.md) — deliberately hard
  concepts such as ENPC, distributed role splits, alternate renderers,
  Vulkan/retro backends, self-modifying code, GR/QM physics labs, NP-hard
  optimization, multi-GPU, 2D/3D fluid, tessellation, neural-network and
  diffusion-model experiments, AAA rendering directions, a stable C ABI,
  formally verified text layout and a GPU differential/conformance lab;
  no plan, no promise and no authorization to implement.
- [gX and the C ABI](c_abi.md) — source compatibility, module ABI and the
  research case for a narrow binary-stable shim.
- [gX proofs](https://github.com/lanttusoft/gx-proofs) — Lean 4 proof sources,
  audit contract and provenance.
- [License](../LICENSE), [third-party notices](../license/NOTICE.md), [generated attributions](../license/ATTRIBUTIONS.md), [provenance source](../license/provenance.json).

## Process and maintenance

- [Worktree and branch tracking](worktree_tracking.md) — shared local inventory,
  workstream notes and explicit review before future cleanup.
- [Agent coordination](agent_coordination.md) — advisory cross-session bus,
  path claims and parallel-write rules.
- [Local repository ecosystem](repo_ecosystem.md) — read-only multi-repo
  discovery, sanitized remote grouping, snapshots, drift and plan-only
  archive/prune linkage.
- [Versioning policy](versioning.md) — official MAJOR/MINOR/PATCH rules,
  `Release-Class` metadata and the change classifier.
- [Release branching: RC, 1.0 and post-1.0](release_branching.md) — proposed
  future contract for `main`/`experimental/<major>`/`release/<major>`,
  readiness-based promotion, RC freeze and post-1.0 pre-alpha/alpha/beta/RC
  flow with target-core phase numbering and optional `_devN` snapshots; current
  stage is middle/late beta, no RC claim, no branches created.
- [Release candidate ledger](release_candidate.md) — the three gates (author
  dogfooding, RC completeness, demand signals) and the completeness rows that
  gate an RC claim.
- [Owner dogfooding — walk v1](dogfooding.md) — five generated owner cards,
  strict severity/disposition rules, a private packet and the gate-1/gold
  assertion handoff. Proxy sessions do not count.
- [Owner dogfooding audit — December 2026](dogfood_audit_2026-12-13.md) —
  read-only process audit, findings and the walk-v1 implementation boundary.
- [Certification classes](certification.md) — bronze/silver/gold/platinum/diamond
  as reserved certificate classes, scoped evidence classes and `NOT CERTIFIED`
  artifacts.
- [Tool registry](tools.md) — generated purpose/owner/gate/docs index for
  scripts and engine tools, with `tools-check` drift and reference validation.
- [Change-impact index](change_impact_index.md) — generated advisory pilot for
  producer/generated-output links, focused tests, gates/capabilities/profiles
  and paired updates (`change-impact-check`; gates stay authoritative).
- [Code lookup index](code_lookup_index.md) — generated searchable alias map
  for gates/scripts/Make targets/tools/plans, fixture locations/purposes and
  duplicate source basenames; [diagnostic hook inventory](hook_inventory.md)
  lists literal hook sources/script/docs references with advisory classes.
- [Scripts index](../scripts/README.md) — stable entry points and the future
  `src/`-mirrored layout for the flat script tree.
- [Publish readiness](publish_readiness.md) — the release operations contract:
  admission evidence, packaging, signing, publish, post-publish verification
  and rollback.
- [Release hardening](release_hardening.md) — reproducible Release builds,
  SPDX SBOM, tracked-file secret scan and deterministic signed archives.
- [Vendor health](vendor_health.md) — vendored dependency manifest, lock
  digests, version/license/SBOM/NOTICE sync and raylib patch integrity.
- [Static analysis and type gates](static_analysis.md) — compiler probes,
  libclang type audit, the clang-tidy diff gate, `.clangd`/compile-database
  setup (`lint` CMake preset), and opt-in hardening/Clang build lanes.
- [Subsystem audits — November 2026](subsystem_audits_2026-11.md) — read-only
  gxmath/common/wrappers/backend audits and their remediation ledger.
<!-- //ai: GX-I169 report-only scoped tech-debt audit. -->
- [Cross-cutting tech-debt audit — December 2026](tech_debt_audit_2026-12.md) —
  scoped P1/P2 inventory; no P0, no code/gate/default change;
  [November scope and method](tech_debt_audit_2026-11.md) retains the original
  GX-I169 framing.
- [Lean size gate](lean_gate.md), [Lean proof audit](lean_proofs.md),
  [proof inventory](proof_inventory.md),
  [Lean headroom audit — 2026-12-13](lean_headroom_audit_2026-12-13.md).
<!-- //ai: GX-I189 report-only code-reuse/lean-size audit. -->
- [Code-reuse and lean-size audit — December 2026](code_reuse_audit_2026-12.md) —
  read-only reuse candidates for payload/BSS headroom; no source, gate, cap or
  default change.
<!-- //ai: GX-I188 report-only C/Lean correspondence audit. -->
- [C ↔ Lean 4 correspondence audit — December 2026](c_lean_correspondence_audit_2026-12.md) — read-only P1/P2 candidates; no P0, no C-refinement claim.
- [Source-lineage audit](source_lineage_audit.md) — citation/self-reuse review
  against a private archive or vendored corpus.
- [AI policy](ai_policy.md) — contribution marking, asset provenance and the
  license stance for AI-assisted contributions.
- [Comment attribution](comment_attribution.md) — optional `//[tag: ...]`
  markers, earned `key=value` fields, placement and report-only audit rules.
- [Peer-review gate](peer_review_gate.md) — three-lens UX/editor review:
  7/10 minimum, 8/10 target, with evidence.
- [Bug injection / mutation pilot](bug_injection.md) — disposable historical
  bug corpus for test-sensitivity checks; opt-in, never release evidence.
- [Evidence and confidence manifest](evidence_manifest.md) — claim-level
  verification ladder, for/against weighting, confidence and volatility;
  reporting only, not a gate.
- [Agent roles and independence](agent_roles.md) — harness-neutral implementer,
  reviewer, tester, verifier, mathematician, counter-example finder, peer
  reviewer and white-hat charters; advisory, not a security boundary.
- [AI usage and limitations](ai_disclosure.md) — what AI assisted with,
  review limits and the as-is disclaimer.

## Engine and platform

- [Active-ragdoll lab — body-first contract](active_ragdoll_lab.md)
<!-- //ai: root ownership/admission contracts for GFX, RHI and the native GUI front-end. -->
- [GFX Root Canon](gfx_root_canon.md) — normative renderer ownership, production and admission contract.
- [RHI Root Contract](rhi_root_contract.md) — normative RHI boundary, resource/state postconditions and validation contract.
- [GUI Root Canon](gui_root_canon.md) — normative native GUI token authority, component recipes, template consistency and front-end admission contract (GX-I323).
- [GFX state machines](gfx_state_machines.md) — finite-state tables for frame freshness, shader reload admission and display publish.
- [gX — Architecture](architecture.md)
- [Platform support](platforms.md) — Linux supported; Windows beta; macOS source-only
- [Windows 10/11 onboarding research — 2026-11-23](windows_onboarding_2026-11.md) — WSL2 cross-build route, implemented local portable-ZIP gate and the GX-I138 path repair.
- [gX — audio subsystem](audio.md)
- [gX — Backend Study (L0: what raylib-only means, and what a second target costs)](backends.md)
- [Battle client/server proposal — 2026-10-05](battle_multiplayer_plan.md)
- [gX — Dynamic modules (.so)](dynamic_modules.md)
- [Engine frontend contract — module-owned scene](engine_frontend_contract.md)
- [Engine/game split and the no-assets terminal frontend](engine_game_split.md)
- [Engine-core archive boundary](engine_library.md)
- [Layered point shadows](layered_shadows.md) — opt-in 4.3 point-shadow
  layering, its exact-image guarantee and measured trade.
- [Scene feature manifest](feature_manifest.md) — the feature table, dependency
  closure, `GX_GFX_PLAN` readout and remaining lazy-target work.
- [GFX feature study — situations and stacks](gfx_feature_study.md) — use-case
  guidance: exact planar/probe/IBL first, SSR/TAA as measured exceptions, with
  per-situation stacks, traps and evidence gates.
- [GFX pipeline contract](gfx_pipeline_contract.md) — stage/space/optionality
  boundaries: preprocessing, frame prepasses, HDR compose, one display
  transform, LDR post, presentation, and the Raw-image path.
- [UI maturity levels](ui_maturity.md) — Basic/Advanced/Expert settings and
  editor surfaces, the shared metadata table, `GX_UI_LEVEL` and the coverage
  gate.
- [gX-240 console profile](console_240p.md) — the fictional “fewer, better
  pixels” console, virtual-screen/present-filter mapping and CRT presets.
- [Compressed texture sidecars](texture_compression.md) — BC7/BC5/BC4 DDS
  sidecars, encoder tooling and the loader fallback policy.
- [gX Kernel](kernel.md)
- [Lean reassessment — 2026-10-03](lean_reassessment.md)
- [Math pass](math_pass.md)
- [gX — Physics](physics.md)
- [gX — Porting Guide](porting.md)
- [gX — Scripting (AngelScript shell)](scripting.md)
- [gX — Tier Model (L0–L3)](tiers.md)

## Rendering

- [Bloom pipeline audit](bloom_audit.md)
- [SSR march resolution](ssr_resolution.md) — Full/Half/Quarter quality option
  and its visual/performance budget.
- [Render-target diet](rt_diet.md) — optional VRAM mode for auxiliary targets.
- [gfx shader inventory](gfx_shader_inventory.md)
- [Graphics patchwork](graphics_patchwork.md) — low-resolution variant matrix and visual gate.
- [Compute shader admission](compute_shaders.md) — version/workgroup/binding,
  C dispatch/fallback contract and offline compile for the three compute assets.
- [Shader program cache](shader_cache.md)
- [GFX visual review](gfx_visual_review.md)
<!-- //ai: report-only monthly snapshot; raw audit evidence remains outside the repository. -->
- [Monthly GFX audit — November 2026](gfx_audit_2026-11.md) — snapshot results and retained findings.
<!-- //ai: GX-I187 read-only December source pass; runtime evidence deferred. -->
- [Monthly GFX audit — December 2026](gfx_audit_2026-12.md) — read-only source pass; five P1 and three P2 candidates, GPU evidence deferred.
- [Monthly GFX audit — December 2026 follow-up](gfx_audit_2026-12_followup.md) — retained 212/212 receipt; **0 P0 / 9 P1 / 12 P2**, with the new lensflare/water false-pass paths fixed.
- [Display, bloom and tonemap audit — 2026-11-18](gfx_display_audit_2026-11.md) — post-slice read-only P1/P2 ledger; no P0.
- [Display invariant and Lean 4 audit — 2026-11-19](gfx_display_invariant_audit_2026-11.md) — display freshness/transform and proof-correspondence source audit.
- [Fog, sky and horizon audit — 2026-11](gfx_fog_audit_2026-11.md) — fog endpoint, sky LUT, TAA signature and follow-up slices.
- [Sky renderer audit — 2026-11](gfx_sky_audit_2026-11.md) — read-only sky renderer and reflected-sky validity audit.
- [Fog and volumetrics audit — 2026-12-12](fog_volumetric_audit_2026-12-12.md) — source review of fog producers/consumers and gate sensitivity.
- [SSR, planar and curved reflection audit — 2026-12-12](ssr_planar_curved_audit_2026-12-12.md) — reflection ownership, fallback and gate-gap source audit.
- [Raymarch terrain/hybrid audit — 2026-11-19](gfx_raymarch_terrain_audit_2026-11.md) — backdrop/raster composition and Bryce-style gap; no P0.
- [Raymarch correctness audit — 2026-11-19](gfx_raymarch_correctness_audit_2026-11.md) — SDF/march/shading correctness, P1 step-vs-hit and permutation issues; no P0.
- [Texture asset lifecycle audit — 2026-11-20](gfx_texture_asset_audit_2026-11.md) — GX-I108 slice-1 review, P1 path bounds and ownership/load-state gaps; no P0.
- [Shader permutation/admission audit — 2026-11-20](gfx_shader_admission_audit_2026-11.md) — permutation, link/interface admission and sampler ownership; no P0.
- [Color imaging systems audit — 2026-11-20](gfx_color_systems_audit_2026-11.md) — color spaces, HDR/LDR, transfer, exposure/grade and capture boundaries; no P0.
- [Physics systems audit — 2026-11-20](physics_systems_audit_2026-11.md) — ODE wrapper, events, poses, shapes, feedback and threading; no P0, wrapper not yet general-purpose.
- [GUI systems audit — 2026-11-20](gui_systems_audit_2026-11.md) — native GUI/editor callbacks, input/focus, layout/draw and persistence; no P0, callback/layout contracts need hardening.
- [GUI quality review — 2026-12-24](gui_audit_2026-12.md) — read-only GPT-6.3 Astra follow-up to GX-I114; 4 high, 12 medium and 3 low quality findings with prior-item dispositions and test ideas (GX-I293); H1–H4 fixed on GX-I294; M1/M2/M4/M6/M7/M11 implemented on GX-I295 branch pending publish.
<!-- [ai: idea=GX-I305] native GUI template audit index link. -->
- [Native GUI template audit — 2026-12-25](gui_template_audit_2026-12.md) — read-only GPT-6.3 Astra review of all native GUI templates, shared builders/callbacks and coverage (GX-I305); 19 source-evidence findings (5 High, 10 Medium, 4 Low), no implementation or gate/default changes.
<!-- [ai: idea=GX-I306] native GUI template visual audit index link. -->
- [Native GUI template visual audit — 2026-12-25](gui_template_visual_audit_2026-12.md) — read-only GPT-6.3 Astra aesthetic review of 18/18 template captures (GX-I306); 14 visual findings (3 High, 7 Medium, 4 Low), no implementation/theme/default/gate changes.
<!-- [ai: idea=GX-I322] GPT-6.3 Astra current-state and low-level GUI audit index links. -->
- [Native GUI current-state audit — 2026-12-26](gui_template_audit_2026-12-26.md) — read-only GPT-6.3 Astra follow-up after GX-I307..GX-I321; R1–R10 verification, Settings refresh direction and diagnostic exclusions, no implementation/default/gate changes.
- [Low-level GUI audit — 2026-12-26](gui_low_level_audit_2026-12-26.md) — read-only GPT-6.3 Astra runtime/source audit; 4 High, 9 Medium and 2 Low findings (LL-01–LL-15) with fixes and tests, no implementation/default/gate changes.
- [gxmath systems audit — 2026-11-20](gxmath_systems_audit_2026-11.md) — matrix/quaternion conventions, FFT, easing, SDF, SIMD and edge domains; no P0, FFT fallback and easing defects.
- [Kernel systems audit — 2026-11-20](kernel_systems_audit_2026-11.md) — cluster-off build/link, lifecycle, settings/RM/audio teardown and gate coverage; no P0, kernel-only build restored.
- [Input, cursor and camera systems audit — 2026-11-21](input_camera_systems_audit_2026-11.md) — channel ownership, focus/capture, bindings, camera modes and picking; no P0, input ownership not exclusive.
- [GFX buffer and pipeline audit — 2026-11-22](gfx_buffer_pipeline_audit_2026-11.md) — effect enablement, stale-buffer ownership, pass order and formal-verification candidates; 0 P0 / 13 P1 / 14 P2.
- [Lighting systems audit — 2026-11-24](lighting_systems_audit_2026-11.md) — sun/point/spot transport, shadows, Forward+ grid, material response and gate coverage; 0 P0 / 5 P1 / 8 P2.
- [Shadow systems audit — 2026-11-26](shadow_systems_audit_2026-11.md) — CSM/point/spot/cookie/fog producers, admission, caster/bias and gate gaps; high debt, no P0.
<!-- [ai: idea=GX-I366] follow-up lighting/shadows correctness and performance audit. -->
- [Lighting and shadows audit — 2027-01-02](lighting_shadows_audit_2027-01-02.md) — read-only GPT-6.3 Astra review of sun/CSM, point/spot casters and transport, cookies, editor controls and performance; 0 P0 / 4 P1 / 9 P2 / 1 P3, stencil volumes narrow research candidate only.
- [RHI boundary audit — 2026-11-25](rhi_boundary_audit_2026-11.md) — GL façade vs single owner, sampler/FBO/state/shader-cache debt and the first bridge fixtures; no P0.
- [Reflection-pack debt audit — 2026-11-26](reflection_debt_audit_2026-11.md) — planar/SSR source-vs-receiver ownership, capture lifetime and gate gaps; high debt, no P0.
- [Offscreen capture camera ownership audit — 2026-11-27](capture_camera_audit_2026-11.md) — mirrored-sky fix confirmed; P1 screen-space capture inputs, tagged SSR/plane and dynamic-cube origin debt; no P0.
- [OBJ n-gon and sync-shape loading audit — 2026-11-27](obj_loading_audit_2026-11.md) — fixed-array P0 fixed; emitted shape ranges, overlong-line guard, regressions and remaining P1/P2 loader debt.
- [Planar-to-SSR fallback audit — 2026-11-25](planar_ssr_fallback_audit_2026-11.md) — masked one-terminal-hit fallback, capture depth vs ownership and committed-route source map; ownership slice landed.
- [Reflection and normal-map contract](reflection_normal_contract.md) — geometric vs shading normal, planar/SSR/IBL spaces and detail-normal rules.
<!-- //ai: scoped report-only follow-up; raw memory/gate evidence stays external. -->
- [GFX memory and gate follow-up — November 2026](gfx_memory_gate_audit_2026-11.md) — runtime findings and gate sensitivity.
- [“Good enough” audit — reflections](good_enough_audit.md)
- [Light Culling Upgrade — Research Note (v0.5.0 prep)](light_culling_research.md)
- [Static lightmaps](lightmap_baking.md)
- [Prepared static maps — dynamic preview](source_map_viewing.md) — GLB
  lighting label, light budget, sun/atmosphere recipe and viewer limits.
- [Probe box-projection contract](probe_box_contract.md)
- [Raymarch](raymarch.md)
- [SDF node matrix tutorial](raymarch_sdf_matrix_tutorial.md) — click-by-click
  graph recipes, repeat rules and common failures.
- [Reflection alignment contract](reflection_alignment.md) — planar/SSR/env
  ownership, shared frame/plane/jitter and the numeric gate.
- [gX Reflection Pack](reflection_pack.md)
- [Reflection hardening audit — December 2026](reflection_hardening_audit_2026-12.md)
  — 0 P0 / 6 P1 / 5 P2 against the as-built contract; SSR secondary march,
  source-map id 8, pair/cube/planar rejection and refractive ownership.
- [Reflection audit — November 2026](reflection_audit_2026-11.md) — path
  agreement, freshness, material response and proposed gates.
- [Reflection/refraction render regions](reflection_regions.md) — diagnostic
  tile-region ledger and mirror+glass invariants (GX-I065).
- [Rendering backlog](rendering_backlog.md)
- [Sky render tests](sky_render_tests.md)
- [SSR coverage and optional second camera](ssr_coverage_contract.md)
- [SSR edge-ray classification audit — 2026-09-23](ssr_edge_ray_2026-09-23.md)
- [Textwriter render tests](textwriter_render_tests.md)
- [gX Visual Direction](visual_direction.md)

## GUI, tools and editors

- [Offline bug reports](bug_reporting.md)
- [Color-code palette-density study](color_code_palette.md) — 4/8/16-colour
  capacity and noise-margin comparison.
- [Screen color-code backlog](color_code_backlog.md) — detection, capacity and
  camera-walk items that remain open.
- [Color-code hardware capture checklist](color_code_hardware.md) — real
  CRT/console/camera validation steps.
- [Screen color-code format](color_code_format.md) — bounded 16-colour/4-bit
  and opt-in 8-colour/3-bit and 4-colour/2-bit encoder/decoder for screen-only
  hardware diagnostics (per-palette calibration, metadata,
  SECDED plus interleaved XOR-parity or RS(18,16) erasure recovery, CRC32, RLE,
  automatic dark-background detection; tint/white-balance and synthetic camera
  tests) plus the standalone `--color-code` / simulated-CRT `--color-code-tv`
  presentation modes and bounded multi-frame reassembly.
- [gX debug colors — magic-color registry](debug_colors.md)
- [gX — editors and tooling surfaces](editors.md)
- [Editor framework proposal](editor_framework.md) — command registry, shared
  picker, documents, panel registry and input ownership (GX-I043).
- [ImGui UI component layer](imgui_ui_framework.md) — typed property rows,
  sections, forms, tiers and the `GX_T_UI_TRACE` geometry contract (GX-I193).
- [GFX editor size/consistency audit — December 2026](gfx_editor_size_audit_2026-12.md)
  — measured payload/BSS recovery, P1 UI fixes, typed-layer contracts and the
  fixture/panel split plan (GX-I194).
- [GFX editor rework](gfx_editor_rework.md) — hierarchy, identity, showcase and
  accessibility phases.
- [GFX editor Basic mode](gfx_basic_mode.md) — task contract, reflection mode
  mapping, Look/Quality separation and the acceptance tour.
- [Feature → GFX editor correspondence](gfx_feature_editor_map.md) — static
  join from the renderer feature table to editor controls and UI tiers.
- [GFX editor scene audit](gfx_scene_audit.md) — CPU-only object classifier and
  conservative overlap/authoring detector for saved editor scenes.
- [GFX preset envelope and external presets](presets.md) — v1/v2 dual-read,
  header/comments, asset roots and the external-path guard.
- [gX v0.2 Front-End Design Specification](frontend_design.md)
- [GUI Root Canon](gui_root_canon.md) — consistent theme plan, token/component recipes, template conformance and front-end admission rules (GX-I323).
- [GUI Template Audit (v0.1.40)](gui_audit.md)
- [gX GUI Audit - 2026-09-12 (v0.6.32)](gui_audit_2026-09.md)
- [gX GUI Audit v2 — 2026-08-30 (v0.4.0)](gui_audit_v2.md)
- [GUI testing](gui_testing.md)
- [Scene image samples](scene_sampling.md) — deterministic `/samples`
  capture set for aesthetic review (including GPT-6.3 Astra inspection)
  with manifest, index and contact sheet (GX-I314).
- [Scene sample review — 2026-12-26](scene_samples_review_2026-12-26.md) —
  read-only GPT-6.3 Astra aesthetic review of the generated `/samples`
  set; advisory visual findings only (GX-I314).
- [GUI visual backlog](gui_visual_backlog.md)
- [gX — Guest Assets](guest_assets.md)
- [Materials/textures/models - open threads (2026-09-10)](materials_next.md)
- [Theme editor tutorial](theme_editor_tutorial.md)
- [THEMLAB — live design preview](themlab.md)
- [gX — tooling scope](tooling_scope.md)
- [Temporal capture and animated output](temporal_capture.md) — partial
  timeline/PNG/GIF and optional external-video capture tooling (GX-I205).
- [Pass bundles and quad views](pass_bundles.md) — partial compositor
  evidence/authoring output layer (GX-I207).
- [Preference harness](preference_harness.md) — partial blind pairwise
  preference-trial evidence harness (GX-I206).
- [gX — UI audit (layout, discoverability, ease of use)](ui_audit.md)
- [gX — UI battle-scene audit (HUD review)](ui_battle_audit.md)
- [Research papers — citing and attribution contract](papers/README.md) —
  rasterizer-oracle and terrain G-buffer notes, their references and lineage.
- [Citations and external sources](citations.md) — the DOI/URL ledger used by
  the papers, the claim it supports and the citation-not-license policy.
- [UI diff](ui_diff.md)
- [gX — UI title-scene audit (front-end flows)](ui_title_audit.md)

## Accessibility

- [Accessibility controls](accessibility.md)
- [Visual accessibility audit (low vision focus)](accessibility_visual.md)
- [Analog reduced-motion behavior](analog_reduced_motion.md)
- [Analog row-scanline FFT](analog_row_fft.md) — CPU luma-filter oracle, GL 4.3
  compute lab and shared chroma stage for the analog scene, with parity
  evidence.
- [Colour-independence audit](colour_independence_audit.md)

## Validation and reference

- [gX — API Reference](api_reference.md)
- [Asset provenance intake reports](asset_clearance.md)
- [Attribution audit — code and systems](attribution_audit.md)
- [gX debugging](debugging.md)
- [Bug classes](bug_classes.md) — P0 external/correctness, P1 admission, P2 hardening and unknown; impact-boundary, evidence and admission rules.
- [Check pipeline measurement](check_pipeline.md) — read-only `check-plan` inventory and `check-profile` timing tools; no gate removal.
- [Generated-file retention and disk budget](disk_budget.md) — per-run gate
  scratch cleanup, failure evidence retention and report-only budgets.
- [Local diagnostics report](diagnostics.md) — local-only quick machine and
  engine report, anonymous default, explicit identifier opt-in and no upload.
- [Gate memory and audit/test unification](gate_memory.md)
<!-- //ai: GX-I195 report-only determinism audit; slice 1 fixed. -->
- [Gate determinism audit — December 2026](gate_determinism_audit_2026-12.md) —
  read-only input/provenance audit; the `consolePRISM1` cartridge drift is
  fixed, launch-boundary and cache-key gaps remain (GX-I195).
<!-- //ai: GX-I197/I198/I199 report-only audits; remediation tracked. -->
- [Release-matrix triage — December 2026](release_matrix_triage_2026-12.md)
  — first `check-all` 198/212; tooling, mirror, matrix, lensflare, water and
  bijection fixes; latest full run **212/212** at `949c1a3`, now the platinum
  release receipt requirement.
- [Postprocess and gate audits — December 2026](gate_and_postprocess_audits_2026-12.md)
  — read-only postprocess, gate-sensitivity and gate-harness audits; no P0,
  hardening queue and mode/parameter plan recorded.
- [gX error handling](error_handling.md)
- [gX error hints — every error carries its recipe](error_hints.md)
- [Hardware requirements](hardware.md)
- [gX — Minimum Hardware Study (measured floor on a reference class)](minimum_hardware.md)

The audit gate matrix is defined in `gates.toml`; each gate documents its own contract in its script header. The cache-key contract, manifest and `--changed` planner are described in [gate_memory.md](gate_memory.md).

## Scratch paths

Audit and benchmark scripts write disposable evidence under
`${GX_SCRATCH:-/tmp/opencode}`. Documents that quote a path below that root
describe a session-local capture, not a shipped resource; set `GX_SCRATCH` to
relocate the scratch tree on another machine. Gates that use
`audit.scratch_run` remove their own run on success; failed runs stay for
debugging. See [generated-file retention](disk_budget.md).
