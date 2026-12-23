# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# gX — Makefile (convenience wrapper around build.sh)
#   make          — build Debug
#   make check    — full CI: build → tests → scene smoke → lean gate
#   make check-kernel — kernel-only CI: cluster-off build → tests → boot
#   make proofs   — Lean specs (../proofs, blocking in check)
#   make proofs-full — Mathlib-tier gfx specs (opt-in, needs cache)
#   make reflect-check — GPU reflection fidelity gates (needs DISPLAY=:1)
#   make gfx-check — GPU feature matrix (needs DISPLAY=:1)
#   make gfx-scene-smoke — every standalone scene boots non-empty, no errors (needs DISPLAY=:1)
#   make bloom-audit — stage-by-stage bloom pipeline gate (needs DISPLAY=:1)
#   make gui-check — GUI template capture matrix (needs DISPLAY=:1)
#   make gui-interaction-check — scripted GUI interaction matrix (needs DISPLAY=:1)
#   make gui-theme-check — shipped GUI themes: load/contrast/pixels (needs DISPLAY=:1)
#   make gui-layout-check — text-fit layout pass over every template (needs DISPLAY=:1)
#   make gui-shadow-check — themed text shadows: bitmap/SDF/off/layout (needs DISPLAY=:1)
#   make gui-depth-check — SDF gradient modes + horizon/metallic profiles (needs DISPLAY=:1)
#   make gui-glass-check — Aero glass: blur/tint/rim + flat fallback (needs DISPLAY=:1)
#   make gui-cursor-light-check — cursor highlight follows/off/deterministic (needs DISPLAY=:1)
#   make gui-pause-blur-check — pause backdrop = current frame blur+dim (needs DISPLAY=:1)
#   make gui-effect-contrast-check — AA text over glass/flat panels (needs DISPLAY=:1)
#   make gui-benchmark — advisory GUI frame-cost artifact (needs DISPLAY=:1)
#   make gui-scoreboard — GUI coverage/correctness/visual/cost summary
#   make gfx-quick — five-row GPU feature smoke matrix
#   make check-fast — incremental build, unit/contracts, short scene smokes
#   make gfx-check-fast — alias for the curated fast feature matrix
#   make gfx-grid-check — opt-in GUI × GFX viewport-grid capture smoke
#   make release  — build Release

BUILD_TYPE ?= Debug
#opencode: gate parallelism for the audit summaries (2 = light on the desktop).
AUDIT_JOBS ?= 2
CPU_TEST_JOBS ?= 4
AUDIT_EXCLUDE ?=
AUDIT_SUMMARY_JSON ?= certificates/audit-summary.json

#ai: opt-in math soak size; admission remains at the script default (64).
MATH_SOAK_PROBES ?= 1024

#ai: GX-I018 observational evidence sidecars; set paths to write them.
PROOF_EVIDENCE ?=
GATE_EVIDENCE ?=

#opencode: GPU audit targets run with an unmapped window (GX_AUDIT_WINDOW=hidden):
#   nothing appears on the desktop, no focus steal, no pointer grab, and the
#   captures are pixel-identical to visible runs. Override for interactive
#   debugging with `make GX_AUDIT_WINDOW=1 <gate>` (unfocused + off-screen) or
#   `make GX_AUDIT_WINDOW= <gate>` (normal window). Timing targets
#   (benchmarks, scoreboards, warmup) clear the variable themselves: skipping
#   presentation would skew measured wall cost.
export GX_AUDIT_WINDOW ?= hidden

.PHONY: reflection-lab-check shader-cache-check reflection-systems-lab-check planar-face-fit-check sky-ground-band-check planar-sky-check obj-ngon-check obj-async-check obj-alloc-check capture-screen-space-check planar-scope-check rhi-fake-gl-check rhi-gl33-check rhi-compute-check rhi-gles-check planar-ssr-fallback-check
.PHONY: cubemap-state-check sky-fog-freshness-check taa-resolve-acceptance-check ibl-pair-acceptance-check cluster-radius-check jitter-boundary-check cube-projection-check all check check-cpu check-fast check-kernel check-kernel-cpu release clean lean reflect-check reflect-check-fast ssr-normal-check dither-check palette-check interlace-check dof-resolution-check snow-check snowfall-check rain-check fogsprite-check probe-check splat-check mirror-check materials-check gfx-check gfx-check-fast gfx-scene-smoke gui-check gui-check-fast gui-scoreboard gui-visual-review gui-interaction-check gui-theme-check gui-layout-check gui-shadow-check gui-depth-check gui-glass-check gui-cursor-light-check gui-pause-blur-check gui-effect-contrast-check gui-benchmark gui-benchmark-check gfx-benchmark gfx-benchmark-check gfx-benchmark-release gfx-benchmark-reference-check raymarch-benchmark raymarch-benchmark-check gfx-visual-review gfx-patchwork-check gfx-quick gfx-grid-check gfx-snapshot-check gfx-picker-check gfx-light-picker-check gfx-motion-path-check dock-layout-check gfx-label-font-check gfx-animation-check bloom-audit bloom-audit-quick audit-summary audit-summary-full gfx-preset-overwrite-check gfx-art-picker-check gfx-art-blending-check gfx-mirror-alignment-check gfx-reflection-ui-check gfx-material-asset-check gfx-asset-roots-check gfx-bijection-check gfx-skin-bones-check gfx-camera-render-check ssr-resolution-check gfx-rt-diet-check provenance-check gfx-gl-level-ui-check gfx-prefab-check gfx-aero-check gfx-primitive-check gfx-texture-check texture-filter-asset-check wavetable-editor-check synth-lab-check gx-diagnose-check comment-audit-check shader-inventory-check compute-shader-check row-fft-check row-fft-compute-check textwriter-editor-check textwriter-render-check sky-render-check analog-reduced-check colour-independence-check physics-editor-check gfx-export-check gfx-battle-check gfx-background-check gfx-pp-check gfx-raymarch-check gfx-raymarch-features-check error-handling-check error-check gfx-profile-check debug-check cache-check gfx-decal-bake-check version-check version-gate gfx-planar-material-check planar-owner-check planar-owner-gate-check planar-capture-check reflection-limit-check reflection-ssr-supplement-check gfx-feature-editor-map-check gfx-ui-domains-check gfx-light-check gfx-art-light-check gfx-art-reflection-check gfx-shadow-check gfx-light-shadow-check material-maps-check lightmap-check lightmap-visual-review temporal-check temporal-check-fast view-effect-check lighting-model-check ssr-hiz-route-check ssr-aux-plane-check ssr-aux-pair-check dynamic-origin-check warmup-check water-check horizon-check scoreboard fog-sky-check fog-light-check wireframe-check particle-velocity-check compute-feature-check gl-level-check glsl130-check gl-legacy-native-check image-stats-check oracle-surface-detail-check oracle-path-check oracle-bounce-check oracle-hdr-check oracle-gpu-check oracle-gpu-multibounce-check oracle-gpu-reflection-check oracle-gpu-reference-check oracle-preset-reference-check compiler-check type-audit-check lint-check cppcheck-check sanitize-check tsan-check coverage-check fuzz-json size-report perf-stat gl-audit math-check proofs proofs-full hw-report-check sense-check symbol-census-check symbol-census-update-baseline certify certify-check tools-check editor-host-check editor-input-check cursor-check

all:
	bash build.sh $(BUILD_TYPE)

check: all
	@echo "== [gX CI] CPU lane =="
	$(MAKE) -s check-cpu
	@echo "== [gX CI] gate lane =="
	$(MAKE) -s check-gpu

#ai: GX-I199 — full evidence lane; platinum requires its completed receipt.
.PHONY: check-all
check-all: all
	@echo "== [gX CI] full evidence lane =="
	$(MAKE) -s check-cpu
	DISPLAY=$${DISPLAY:-:1} python3 scripts/audit_summary.py --plan release --jobs $(AUDIT_JOBS) --receipt "$(CHECK_ALL_RECEIPT)" --plan-name check-all

check-cpu: all
	#ai: GX-I252 — fail closed on stale shader inventory before expensive checks.
	python3 scripts/gen_shader_inventory.py --check
	$(MAKE) -s check-cpu-tests-parallel
	$(MAKE) -s check-plan-check
	#ai: GX-I184 — check recipe inventory/expansion controls are display-free.
	#ai: explicit supersede edges are a DAG; advisory clusters never skip gates.
	#ai: GX-I040 — release orchestration is dry-run-first.
	#ai: M4 — one retry, with first-verdict provenance.
	#ai: GX-I178 — RAM-backed tooling paths and no-op saves.
	python3 scripts/test_ssd_wear_contract.py
	#ai: GX-I171 — shader cache key/header/location negative arms.
	#ai: GX-I177 — recursive asset scans skip symlink loops.
	python3 scripts/test_asset_symlink_loop_contract.py
	#ai: GX-I175 — bounded OBJ n-gons and emitted shape ranges.
	python3 scripts/test_obj_ngon_contract.py
	#ai: GX-I175 — async OBJ threshold, geometry-only worker, terminal failure.
	python3 scripts/test_obj_async_contract.py
	#ai: console layout/focus gates must reject missing telemetry and broken controls.
	#ai: H3 — GUI capture helpers must reject a failing engine exit.
	#ai: M6 — pause-panel opacity is pinned against the theme and render.
	#ai: 175% text-fit gate reports template clipping but ignores the debug HUD.
	#ai: M5 — the plain-launch hint gate checks drawn pixels.
	#ai: GX-I173 — box helper/curved exact-flag source contract must stay wired.
	#ai: local inventory must preserve notes and never confuse worktree identities.
	#ai: collection archives are deterministic and prune-plan never executes cleanup.
	#ai: ecosystem discovery is read-only, sanitizes remotes and preserves the local ledger.
	#ai: mutation harness result classification and manifest checks are display-free.
	#ai: evidence/confidence formulas must keep null, passive 0 and active 0 distinct.
	#ai: routine logs stay TRACE and the threshold is never reused as a severity.
	python3 scripts/log_level_audit.py
	@if [ ! -d ../proofs ]; then \
	  echo "gX public source beta: full 'make check' needs the proof tree (../proofs)."; \
	  echo "Use 'make check-fast' for the public source-beta CI."; \
	  exit 2; \
	fi
	#ai: procedural uploads and bundled raylib destruction must own the same VBO table.
	python3 scripts/test_raylib_mesh_upload.py
	#ai: cookie image formats must match RGBA client uploads and stay within atlas cells.
	python3 scripts/test_gfx_cookie_upload.py
	#ai: pass identities, unchanged draw order, complete GPU query sets and strict source-frame windows.
	python3 scripts/test_gfx_profile.py
	#ai: gX_I1 is bool: AST fixtures pin sentinel/counter/return/compare detection.
	python3 scripts/test_type_audit.py
	#ai: startup save-guard probes must preserve the exact inherited environment, including allocation-failure controls.
	python3 scripts/test_harness_guard_lifetime.py
	#ai: heap textures must receive initial and deferred sampler policy.
	#ai: owned fixed-camera reflection fixture geometry and diagnostic negative controls.
	python3 scripts/test_ssr_gap_check.py
	#ai: optional shading-normal precision must preserve zero components and occlusion controls.
	python3 scripts/test_ssr_normal_precision.py
	#ai: color-filter support must not be mistaken for point-ray visibility.
	python3 scripts/test_ssr_boundary_footprint.py
	@echo "== [gX CI] unit tests =="
# [ai: idea=GX-I270] reject the Release stub and require the real-suite marker.
	@status=0; mkdir -p "$${GX_SCRATCH:-/tmp/opencode}"; \
	  log=$$(mktemp "$${GX_SCRATCH:-/tmp/opencode}/gx_test_only_XXXXXX.log") || exit 1; \
	  ./build/gX_build --test-only > "$$log" 2>&1 || status=$$?; \
	  cat "$$log"; \
	  if python3 scripts/unit_result.py --status "$$status" --log "$$log" --label "native unit tests"; then rm -f "$$log"; else echo "UNIT_RESULT: log retained at $$log"; exit 1; fi
	#ai: public CLI contract — help succeeds, typos fail closed, first-run documented.
	python3 scripts/cli_contract_check.py
	#ai: native allocation rollback and bounded file-backed JSON admission controls.
	$(MAKE) -s runtime-input-check
	#ai: GX-I116 K2 — forced backend failure must exit before commit/persistence.
	python3 scripts/startup_failure_check.py
	#ai: GX-I116 K1 — cluster-off executable must build, link and run CPU tests.
	$(MAKE) -s check-kernel-cpu
	#ai: archive policy preview and isolated tagged-export negative controls.
	$(MAKE) -s packaging-export-check
	#ai: clean-checkout default dependencies and strict bloom-intensity metric negatives.
	$(MAKE) -s clean-defaults-check
	@echo "== [gX CI] static-lightmap contract =="
	python3 scripts/lightmap_check.py
	@echo "== [gX CI] teapot topology and normals =="
	$(MAKE) -s teapot-normals-check
	@echo "== [gX CI] reflection regions =="
	$(MAKE) -s reflection-regions-check
	@echo "== [gX CI] external presets =="
	$(MAKE) -s gfx-preset-external-check
	@echo "== [gX CI] feature -> editor map =="
	$(MAKE) -s gfx-feature-editor-map-check
	@echo "== [gX CI] per-domain detail =="
	$(MAKE) -s gfx-ui-domains-check
	@echo "== [gX CI] codebase symbol census =="
	$(MAKE) -s symbol-census-check
	@echo "== [gX CI] certificate classes =="
	$(MAKE) -s certify-check
	@echo "== [gX CI] tool registry =="
	$(MAKE) -s tools-check
	#ai: ambient-only Phong shading must preserve albedo texture variation.
	python3 scripts/test_phong_ambient_albedo.py
	#ai: a double-clicked filepath name must exclude its trailing period.
	python3 scripts/test_imgui_word_selection.py
	#ai: GX-I117 I2 — native keyboard/text/camera share one admission snapshot.
	python3 scripts/test_native_input_admission_contract.py
	#ai: GX-I117 I4 — rays/picks stay in logical game pixels.
	python3 scripts/test_pointer_units_contract.py
	#ai: normal-map shading spaces stay tangent for lights, world for IBL.
	python3 scripts/test_normal_map_spaces.py
	#ai: IBL convolution faces share the cubemap V axis and -Z look direction.
	python3 scripts/test_ibl_face_mapping.py
	#ai: GX-I176 C05 — BRDF LUT roughness follows native V.
	python3 scripts/test_ibl_brdf_roughness_contract.py
	#ai: gold stays a measured metal with its normal map and environment.
	python3 scripts/test_gold_material.py
	#ai: logo detail normal/height layers mix over independent base maps.
	python3 scripts/test_detail_maps.py
	#ai: planar TAA owns jitter, per-plane history and reflected-hit reactivity.
	python3 scripts/test_planar_taa_contract.py
	#ai: GX-I173 — the planar RT sky stays on the mirrored camera.
	python3 scripts/test_planar_sky_contract.py
	#ai: GX-I176 C01 — capture screen-space inputs stay isolated.
	python3 scripts/test_capture_screen_space_contract.py
	#ai: GX-I176 C06 — planar wrapper scope stays balanced.
	python3 scripts/test_planar_scope_contract.py
	#ai: GX-I176 C07 — cubemap/IBL capture state ownership.
	#ai: GX-I176 C08 — sky LUT wrap/token and fog view freshness.
	#ai: GX-I176 C09 — shared jitter and planar sky aspect.
	#ai: GX-I176 C10 — canonical point-shadow FOV and face-sized cubemap captures.
	#ai: GX-I127 render camera is separate; consumers and UI are pinned.
	#ai: GX-I126 canonical model enum plus legacy compatibility resolver.
	#ai: GX-I130 Hi-Z scratch reduction plus fixed-camera SSR route attribution.
	#ai: GX-I131 one-plane SSR aux guard and multi-plane fallback ownership.
	#ai: GX-I176 C02 — tagged pair aux tuple stays A-owned.
	python3 scripts/test_ssr_aux_pair_contract.py
	#ai: GX-I176 C03 — dynamic cube origin ownership.
	python3 scripts/test_dynamic_origin_contract.py
	#ai: SSR/TAA stay explicit exceptions in shipped presets and the showcase.
	python3 scripts/test_gfx_feature_posture.py
	#ai: 3D label spacing and shadow opacity contract.
	python3 scripts/test_text_label_contract.py
	#ai: anisotropic filtering and GLB material-map filter propagation.
	python3 scripts/test_texture_filter_contract.py
	#ai: GX-I171 — RHI state round-trip, borrowed shader and fixture contract.
	python3 scripts/test_rhi_boundary_contract.py
	#ai: bloom compose stays HDR-only; tonemap and Raw are separate.
	python3 scripts/test_display_contract.py
	#ai: display targets/programs are admitted before Present; no raw fallback.
	python3 scripts/test_display_routing_contract.py
	#ai: Raw is a reversible effective mask; exposure has one owner.
	python3 scripts/test_display_effective_mask.py
	#ai: G02 — MSAA depth resolve format, post-resolve dump and far fallback.
	python3 scripts/test_msaa_depth_resolve_contract.py
	#ai: G09 — velocity resize unloads the old FBO/color/depth tuple.
	python3 scripts/test_velocity_resize_contract.py
	#ai: G05 — GTAO alias drops on resize and carries a diet generation.
	python3 scripts/test_gtao_resize_contract.py
	#ai: PBR night IBL source must be current and respect ENABLE_SKYBOX.
	python3 scripts/test_pbr_night_contract.py
	#ai: L02/L03 cluster dimension and point-shadow slot admission.
	python3 scripts/test_light_bounds_contract.py
	#ai: GX-I240 GLB animation accessor decode and interpolation witness.
	python3 scripts/test_glb_animation_decode.py
	#ai: L01 Forward+ tile grid feeds the current opaque draw.
	python3 scripts/test_light_cluster_schedule_contract.py
	#ai: GX-I112 C2b — HDR SSR is linear, before display and bloom-independent.
	python3 scripts/test_ssr_hdr_contract.py
	#ai: GX-I112 C2c — optical effects declare HDR or display-domain placement.
	python3 scripts/test_optical_hdr_contract.py
	#ai: GX-I136 offscreen sun must not paint a lens flare; god rays clamp.
	python3 scripts/test_lensflare_cull_contract.py
	#ai: GX-I200 — water gate measures the mirrored object, not the sky route.
	python3 scripts/test_gfx_water_reflection_contract.py
	#ai: GX-I138 portable path canonicalization and capacity contract.
	python3 scripts/test_platform_path_contract.py
	#ai: GX-I139 portable Windows beta package contract.
	python3 scripts/test_windows_portable_contract.py
	#ai: raster and ray preview share one display transform; TAA owns one target.
	python3 scripts/test_display_shared_tonemap.py
	#ai: P2 output ownership, dither ownership and meter validity.
	python3 scripts/test_display_output_ownership.py
	#ai: pure display admission/producer/Present/scene-copy truth table.
	python3 scripts/test_display_router_contract.py
	#ai: flat-sky fog endpoint applies exposure before the blend.
	python3 scripts/test_fog_sky_contract.py
	#ai: reflection fog LUT pitch matches the sky and carries a freshness stamp.
	python3 scripts/test_fog_lut_contract.py
	#ai: live fog/sky edits invalidate TAA history before jitter selection.
	python3 scripts/test_fog_history_contract.py
	#ai: GX-I112 C2a — volume fog is generated and composited in linear HDR.
	python3 scripts/test_fog_hdr_contract.py
	#ai: GX-I135 fog/contact world reconstruction needs w=1 before inverse view.
	python3 scripts/test_fog_reconstruction_contract.py
	#ai: sky LUT must be produced, and GFX water uses the unshifted yaw.
	python3 scripts/test_sky_lut_contract.py
	#ai: requested 30/60/120/240 Hz matrix stays covered by both temporal suites.
	#ai: GX-I108 texture identity, dedup and explicit lifetime contract.
	#ai: GX-I111 raymarch vegetation/noise permutation dependency contract.
	#ai: GX-I176 C04 — hybrid SDF camera/source ownership.
	#ai: GX-I112 color/data map interpretation and exact IEC sRGB KAT.
	#ai: GX-I112 C4 zero albedo is black, not an absence sentinel.
	#ai: top-face tint replaces colors and reloads on editor changes.
	python3 scripts/test_top_tint_contract.py
	#ai: refraction owns its pixels; glass carries its transmission tint.
	python3 scripts/test_refraction_contract.py
	#ai: UV-less meshes get spherical UVs before tangent generation.
	python3 scripts/test_uv_generation.py
	#ai: planar ownership resets, source precedence and tag bounds are pinned.
	python3 scripts/test_planar_ownership_contract.py
	#ai: uncached file materials must not inherit another material's emission.
	python3 scripts/test_emissive_material_fallback.py
	#ai: full-source alpha routes preserve MASK/BLEND isolation beyond the metadata cache.
	python3 scripts/test_alpha_material_fallback.py
	#ai: cutout shadow mask/fixture/GLB controls are display-free.
	#ai: decorative-glass texture-slot and comparison controls are display-free.
	#ai: stained-glass panel/material-slot controls are display-free.
	#ai: reflection independence fixture/flags and metric controls are display-free.
	#ai: GFX editor hierarchy parser/finding controls are display-free.
	#ai: GX-I069 lexical symbol census controls are display-free.
	#ai: GX-I071 certificate class ladder, scoped coverage and artifact controls.
	#ai: Basic-mode visible-surface/layout controls are display-free.
	#ai: GFX editor scene classifier/overlap controls are display-free.
	#ai: teapot topology is closed genus 1; hard normals stay at authored junctions.
	#ai: LED cluster LOD keeps authored lights and splits shadows/cookies.
	#ai: reflections keep geometric-plane and shading-normal spaces separate.
	#ai: reflection/refraction region ledger controls are display-free.
	#ai: external preset parser/fixture controls are display-free.
	#ai: live Scene Audit trace parser/fixture controls are display-free.
	#ai: display-transform and gamma controls stay independent of bloom.
	python3 scripts/test_gfx_tonemap_controls.py
	#ai: conservative mesh bounds and per-model cache lifetime (owned native controls).
	python3 scripts/gfx_mesh_culling_check.py --native-only
	#ai: standalone screen-code presentation smoke — exact size + palette bands.
	DISPLAY=$${DISPLAY:-:1} python3 scripts/color_code_present_check.py
	@echo "== [gX CI] scene smoke (title + gfx + y2k, 60 frames each) =="
	#opencode: the unit suite already ran above; scene smokes skip it (a test
	#   fault must not read as a scene regression, and each spawn saves ~2 s).
	# [ai: idea=GX-I270] retain failure logs and print replay commands.
	DISPLAY=$${DISPLAY:-:1} python3 scripts/smoke_run.py --name scene_title_ci --timeout 60 --env GX_SKIP_TESTS=1 --env GX_FRAMES=60 --env GX_NO_SETTINGS_SAVE=1 -- ./build/gX_build --screenWidth 1024 --screenHeight 768 --title
	DISPLAY=$${DISPLAY:-:1} python3 scripts/smoke_run.py --name scene_gfx_ci --timeout 60 --env GX_SKIP_TESTS=1 --env GX_FRAMES=60 --env GX_NO_SETTINGS_SAVE=1 -- ./build/gX_build --screenWidth 1024 --screenHeight 768 --gfx
	#opencode: opt-in Y2K showcase smoke — crash-free only, defaults unchanged.
	DISPLAY=$${DISPLAY:-:1} python3 scripts/smoke_run.py --name scene_showcase_y2k_ci --timeout 60 --env GX_SKIP_TESTS=1 --env GX_FRAMES=60 --env GX_NO_SETTINGS_SAVE=1 -- ./build/gX_build --screenWidth 1024 --screenHeight 768 --showcase-y2k
	@echo "== [gX CI] resource + copyright audit =="
	bash scripts/audit_resources.sh
	python3 scripts/script_license_audit.py --strict
	@echo "== [gX CI] secret scan + SBOM =="
	python3 scripts/secret_scan.py
	python3 scripts/sbom.py --check
	$(MAKE) -s asset-clearance-check
	$(MAKE) -s paper-attribution-check
	$(MAKE) -s compiler-check
	@echo "== [gX CI] hardware report =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/hw_report_check.py
	@echo "== [gX CI] error-handling audit =="
	python3 scripts/error_handling_audit.py --strict
	@echo "== [gX CI] common-sense guard =="
	python3 scripts/common_sense_check.py
	@echo "== [gX CI] lean gate (Release payload + bss) =="
	$(MAKE) -s lean
	@echo "== [gX CI] math pass (gxmath corpus vs SymPy oracle) =="
	python3 scripts/math_pass.py
	#ai: seeded randomized differential probes across algebraic, SDF, physics and conversion families.
	python3 scripts/math_random_check.py
	#ai: invariant checks that do not reuse the differential formula oracle.
	python3 scripts/math_property_check.py
	#ai: GX-I115 M1 — forced FFT fallback, shifted complex impulse and signed sine.
	#ai: exact stored-float residual bounds with separate measured CPU uncertainty.
	$(MAKE) -s reprojection-residual-check
	#ai: depth/UV/jitter input sensitivity with conditional simulated quantization.
	$(MAKE) -s depth-input-check
	#ai: source-grounded planar camera/UV geometry and asymmetric convention witnesses.
	$(MAKE) -s planar-geometry-check
	#ai: native reflected vs rebuilt camera orientation and conditional winding witnesses.
	$(MAKE) -s reflection-handedness-check
	#ai: near clipping before perspective divide and mixed-w winding negative controls.
	$(MAKE) -s projection-clipping-check
	#ai: canonical cubemap geometry and asymmetric negative-X correspondence.
	$(MAKE) -s cubemap-geometry-check
	#ai: radial point-shadow depth, strict comparisons and error-margin witnesses.
	$(MAKE) -s point-shadow-depth-check
	#ai: source-order cascade boundaries and conditional fade/projection witnesses.
	$(MAKE) -s csm-contract-check
	#ai: source-grounded GTAO native/scalar proof witnesses.
	$(MAKE) -s gtao-contract-check
	#ai: SSGI normalized fallback and tangent predicate correspondence.
	$(MAKE) -s ssgi-contract-check
	$(MAKE) -s postprocess-contract-check
	#ai: offline COLLADA import uses the owned fixture and assimp when available.
	$(MAKE) -s model-import-check
	#ai: offline editor reports write only on explicit submit; preserve user files.
	$(MAKE) -s gfx-bug-report-check
	@echo "== [gX CI] proofs (Lean specs, ../proofs) =="
	$(MAKE) -s proofs
	@echo "== [gX CI] OK =="

#ai: every project script carries SPDX/copyright metadata.
.PHONY: script-license-check
script-license-check:
	python3 scripts/script_license_audit.py --strict

#ai: isolated runtime hardening regressions; no display or engine launch needed.
.PHONY: runtime-input-check
runtime-input-check:
	python3 scripts/runtime_input_check.py

#ai: GX-I116 K2 — mandatory backend failure must not commit or rewrite settings.
.PHONY: startup-failure-check
startup-failure-check: all
	python3 scripts/startup_failure_check.py

#ai: public source exports omit the private packaging policy tooling; skip it
#    there and run the full check in the proof-bearing release staging tree.
.PHONY: packaging-export-check
packaging-export-check:
	@if [ ! -f scripts/packaging_check.py ]; then \
	  echo "packaging tooling absent (public source export) — skipped"; \
	else \
	  python3 scripts/test_packaging_check.py && \
	  python3 scripts/packaging_check.py --worktree-attributes && \
	  python3 scripts/packaging_check.py --worktree-attributes --layout release; \
	fi

#ai: source dependency contracts and headless spatial/brightness/boundedness rejection controls.
.PHONY: clean-defaults-check
clean-defaults-check:
	python3 scripts/clean_defaults_check.py
	python3 scripts/test_bloom_intensity.py

#ai: hardware capability report gate — GL strings/flags/limits + tier
#   classification (cross-checked against the same rules) + the headless
#   classifier unit tests.
hw-report-check:
	@echo "== [gX CI] hardware report =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/hw_report_check.py

#opencode: fast inner-loop counterpart to check; preserves the full check
#   target and its Release-size, resource/copyright, and Lean admission gates.

#ai: GX-I199 — developer-only changed-feature lane; never admission evidence.
.PHONY: check-changed
check-changed: all
	@echo "== [gX dev] changed-feature gate lane =="
	$(MAKE) -s check-cpu
	python3 scripts/gates.py plan --tier "$${TIER:-quick}" --changed "$${BASE:-HEAD}" $(if $(filter 1,$(CHECK_CHANGED_UNTRACKED)),,--no-untracked)
	python3 scripts/gates.py run --tier "$${TIER:-quick}" --changed "$${BASE:-HEAD}" --jobs "$${AUDIT_JOBS:-1}" $(if $(filter 0,$(CHECK_CHANGED_CACHE)),--no-cache) $(if $(GATE_EVIDENCE),--evidence "$(GATE_EVIDENCE)",) $(if $(filter 1,$(CHECK_CHANGED_UNTRACKED)),,--no-untracked)

# [ai: idea=GX-I270] build-free previews; neither target builds or runs gates.
.PHONY: plan-changed env-preview verify-advice
plan-changed:
	@python3 scripts/gates.py plan --tier "$${TIER:-quick}" --changed "$${BASE:-HEAD}" $(if $(filter 1,$(CHECK_CHANGED_UNTRACKED)),,--no-untracked) $(if $(filter 1,$(PLAN_JSON)),--json,)

env-preview:
	@python3 scripts/env_preview.py --context "$${CONTEXT:-local}" $(if $(filter 1,$(ENV_JSON)),--json,)

# [ai: idea=GX-I271] report-only verification advice (no build/gates/files).
verify-advice:
	@python3 scripts/verify_advice.py --stage "$${STAGE:-commit}" --tier "$${TIER:-quick}" --base "$${BASE:-HEAD}" $(if $(filter 1,$(CHECK_CHANGED_UNTRACKED)),,--no-untracked) $(if $(filter 1,$(ADVICE_JSON)),--json,)

# [ai: idea=GX-I281] report-only gate importance/relevance inventory.
.PHONY: gate-importance
gate-importance:
	@python3 scripts/gate_importance.py --tier "$${TIER:-quick}" $(if $(PATHS),--files "$(PATHS)",) $(if $(CHANGED),--changed "$(CHANGED)",) $(if $(RECEIPT),--receipt "$(RECEIPT)",) $(if $(filter 1,$(CHECK_CHANGED_UNTRACKED)),,--no-untracked) $(if $(filter 1,$(IMPORTANCE_JSON)),--json,)

# [ai: idea=GX-I270] advisory change-impact lookup (no build/gates/files).
change-impact:
	@python3 scripts/change_impact.py $(if $(PATHS),--files "$(PATHS)",--base "$${BASE:-HEAD}" $(if $(filter 1,$(CHECK_CHANGED_UNTRACKED)),,--no-untracked)) $(if $(filter 1,$(IMPACT_JSON)),--json,)

change-impact-check:
	@echo "== [gX CI] change-impact index =="
	python3 -m unittest discover -s scripts -p test_change_impact.py
	python3 scripts/change_impact.py --check

# [ai: idea=GX-I269] report-only code/alias/hook lookup (no build/gates/files).
code-lookup:
	@python3 scripts/code_lookup.py $(if $(LOOKUP_GATE),--gate "$(LOOKUP_GATE)",) $(if $(LOOKUP_HOOK),--hook "$(LOOKUP_HOOK)",) $(if $(LOOKUP_PATH),--path "$(LOOKUP_PATH)",) $(if $(LOOKUP_QUERY),--search "$(LOOKUP_QUERY)",) $(if $(filter 1,$(LOOKUP_JSON)),--json,)

code-lookup-check:
	@echo "== [gX CI] code lookup index =="
	python3 -m unittest discover -s scripts -p test_code_lookup.py
	python3 scripts/code_lookup.py --check

check-fast: all
	#ai: GX-I252 — fail closed on stale shader inventory before the fast lane.
	python3 scripts/gen_shader_inventory.py --check
	python3 -m unittest discover -s scripts -p test_check_cpu_runner.py
	python3 -m unittest discover -s scripts -p test_gate_telemetry.py
	python3 -m unittest discover -s scripts -p test_isolation_matrix.py
	python3 -m unittest discover -s scripts -p test_reflection_normal_contract.py
	$(MAKE) -s check-plan-check
	$(MAKE) -s check-fast-gpu
	python3 -m unittest discover -s scripts -p test_empty_scene.py
	python3 -m unittest discover -s scripts -p test_bug_replay.py
	python3 -m unittest discover -s scripts -p test_version_suggest.py
	python3 -m unittest discover -s scripts -p test_gate_manifest.py
	#ai: GX-I184 — check recipe inventory/expansion controls are display-free.
	python3 -m unittest discover -s scripts -p test_check_plan.py
	#ai: GX-I253 — lane profiler grouping, metadata and shell-proxy controls.
	python3 -m unittest discover -s scripts -p test_check_profile.py
	#ai: GX-I254 — opt-in gate-internal process profiler and scratch wrappers.
	python3 -m unittest discover -s scripts -p test_gate_profile.py
	#ai: GX-I255 — deterministic editor-input frame-budget controls.
	python3 -m unittest discover -s scripts -p test_editor_input_frames.py
	#ai: GX-I256 — editor-host combined workspace/tab trace parser controls.
	python3 -m unittest discover -s scripts -p test_editor_host_check.py
	#ai: GX-I257 — GUI editor state-probe frame budget controls.
	python3 -m unittest discover -s scripts -p test_gui_editor_frames.py
	#ai: GX-I258 — GFX editor layout per-hook frame budget controls.
	python3 -m unittest discover -s scripts -p test_gfx_editor_layout_frames.py
	#ai: explicit supersede edges are a DAG; advisory clusters never skip gates.
	python3 -m unittest discover -s scripts -p test_gate_redundancy_audit.py
	#ai: GX-I040 — release orchestration is dry-run-first.
	python3 -m unittest discover -s scripts -p test_release.py
	python3 -m unittest discover -s scripts -p test_release_archive.py
	#ai: M4 — one retry, with first-verdict provenance.
	python3 -m unittest discover -s scripts -p test_audit_summary.py
	python3 -m unittest discover -s scripts -p test_audit_common.py
	python3 -m unittest discover -s scripts -p test_gate_scratch.py
	python3 -m unittest discover -s scripts -p test_disk_report.py
	#ai: GX-I178 — RAM-backed tooling paths and no-op saves.
	python3 -m unittest discover -s scripts -p test_audit_cache.py
	python3 scripts/test_ssd_wear_contract.py
	#ai: GX-I171 — shader cache key/header/location negative arms.
	python3 -m unittest discover -s scripts -p test_shader_cache_contract.py
	python3 -m unittest discover -s scripts -p test_model_import.py
	#ai: GX-I177 — recursive asset scans skip symlink loops.
	python3 scripts/test_asset_symlink_loop_contract.py
	#ai: GX-I175 — bounded OBJ n-gons and emitted shape ranges.
	python3 scripts/test_obj_ngon_contract.py
	#ai: GX-I175 — async OBJ threshold, geometry-only worker, terminal failure.
	python3 scripts/test_obj_async_contract.py
	python3 -m unittest discover -s scripts -p test_cylinder_normals.py
	#ai: display-free rejection controls for console layout and controller traversal.
	python3 -m unittest discover -s scripts -p test_console_shell_check.py
	#ai: H3 — GUI capture helpers must reject a failing engine exit.
	python3 -m unittest discover -s scripts -p test_gui_capture_exit.py
	#ai: M6 — pause-panel opacity is pinned against the theme and render.
	python3 -m unittest discover -s scripts -p test_gui_pause_blur.py
	#ai: 175% text-fit gate reports template clipping but ignores the debug HUD.
	python3 -m unittest discover -s scripts -p test_gui_layout_check.py
	#ai: M5 — the plain-launch hint gate checks drawn pixels.
	python3 -m unittest discover -s scripts -p test_title_flow_check.py
	python3 -m unittest discover -s scripts -p test_console_osd_check.py
	python3 -m unittest discover -s scripts -p test_console_playback_check.py
	python3 -m unittest discover -s scripts -p test_console_ssaa_check.py
	python3 -m unittest discover -s scripts -p test_console_prism_check.py
	python3 -m unittest discover -s scripts -p test_console_ray1_check.py
	python3 -m unittest discover -s scripts -p test_console_particle_check.py
	python3 -m unittest discover -s scripts -p test_console_ssaa4x_probe.py
	python3 -m unittest discover -s scripts -p test_console_grain_check.py
	python3 -m unittest discover -s scripts -p test_reflection_alignment_check.py
	python3 -m unittest discover -s scripts -p test_probe_nonplanar_reference.py
	#ai: GX-I173 — box helper/curved exact-flag source contract must stay wired.
	python3 -m unittest discover -s scripts -p test_probe_box_contract.py
	python3 -m unittest discover -s scripts -p test_evidence_stamp.py
	#ai: a double-clicked filepath name must exclude its trailing period.
	python3 scripts/test_imgui_word_selection.py
	#ai: GX-I117 I2 — native keyboard/text/camera share one admission snapshot.
	python3 scripts/test_native_input_admission_contract.py
	#ai: GX-I117 I4 — rays/picks stay in logical game pixels.
	python3 scripts/test_pointer_units_contract.py
	#ai: normal-map shading spaces stay tangent for lights, world for IBL.
	python3 scripts/test_normal_map_spaces.py
	#ai: IBL convolution faces share the cubemap V axis and -Z look direction.
	python3 scripts/test_ibl_face_mapping.py
	#ai: GX-I176 C05 — BRDF LUT roughness follows native V.
	python3 scripts/test_ibl_brdf_roughness_contract.py
	#ai: gold stays a measured metal with its normal map and environment.
	python3 scripts/test_gold_material.py
	#ai: logo detail normal/height layers mix over independent base maps.
	python3 scripts/test_detail_maps.py
	#ai: planar TAA owns jitter, per-plane history and reflected-hit reactivity.
	python3 scripts/test_planar_taa_contract.py
	#ai: GX-I173 — the planar RT sky stays on the mirrored camera.
	python3 scripts/test_planar_sky_contract.py
	#ai: GX-I176 C01 — capture screen-space inputs stay isolated.
	python3 scripts/test_capture_screen_space_contract.py
	#ai: GX-I176 C06 — planar wrapper scope stays balanced.
	python3 scripts/test_planar_scope_contract.py
	#ai: GX-I176 C07 — cubemap/IBL capture state ownership.
	python3 -m unittest discover -s scripts -p test_cubemap_state_contract.py
	#ai: GX-I176 C08 — sky LUT wrap/token and fog view freshness.
	python3 -m unittest discover -s scripts -p test_sky_fog_freshness_contract.py
	#ai: GX-I176 C09 — shared jitter and planar sky aspect.
	python3 -m unittest discover -s scripts -p test_jitter_boundary_contract.py
	#ai: GX-I176 C10 — canonical point-shadow FOV and face-sized cubemap captures.
	python3 -m unittest discover -s scripts -p test_cube_projection_contract.py
	#ai: GX-I127 render camera is separate; consumers and UI are pinned.
	python3 -m unittest discover -s scripts -p test_view_effect_contract.py
	#ai: GX-I126 canonical model enum plus legacy compatibility resolver.
	python3 -m unittest discover -s scripts -p test_lighting_model_contract.py
	#ai: GX-I130 Hi-Z scratch reduction plus fixed-camera SSR route attribution.
	python3 -m unittest discover -s scripts -p test_ssr_hiz_route_contract.py
	#ai: GX-I131 one-plane SSR aux guard and multi-plane fallback ownership.
	python3 -m unittest discover -s scripts -p test_ssr_aux_plane_contract.py
	#ai: GX-I176 C02 — tagged pair aux tuple stays A-owned.
	python3 scripts/test_ssr_aux_pair_contract.py
	#ai: GX-I176 C03 — dynamic cube origin ownership.
	python3 scripts/test_dynamic_origin_contract.py
	#ai: SSR/TAA stay explicit exceptions in shipped presets and the showcase.
	python3 scripts/test_gfx_feature_posture.py
	#ai: 3D label spacing and shadow opacity contract.
	python3 scripts/test_text_label_contract.py
	#ai: anisotropic filtering and GLB material-map filter propagation.
	python3 scripts/test_texture_filter_contract.py
	#ai: GX-I171 — RHI state round-trip, borrowed shader and fixture contract.
	python3 scripts/test_rhi_boundary_contract.py
	#ai: bloom compose stays HDR-only; tonemap and Raw are separate.
	python3 scripts/test_display_contract.py
	#ai: display targets/programs are admitted before Present; no raw fallback.
	python3 scripts/test_display_routing_contract.py
	#ai: Raw is a reversible effective mask; exposure has one owner.
	python3 scripts/test_display_effective_mask.py
	#ai: G02 — MSAA depth resolve format, post-resolve dump and far fallback.
	python3 scripts/test_msaa_depth_resolve_contract.py
	#ai: G09 — velocity resize unloads the old FBO/color/depth tuple.
	python3 scripts/test_velocity_resize_contract.py
	#ai: G05 — GTAO alias drops on resize and carries a diet generation.
	python3 scripts/test_gtao_resize_contract.py
	#ai: PBR night IBL source must be current and respect ENABLE_SKYBOX.
	python3 scripts/test_pbr_night_contract.py
	#ai: L02/L03 cluster dimension and point-shadow slot admission.
	python3 scripts/test_light_bounds_contract.py
	#ai: GX-I240 GLB animation accessor decode and interpolation witness.
	python3 scripts/test_glb_animation_decode.py
	#ai: L01 Forward+ tile grid feeds the current opaque draw.
	python3 scripts/test_light_cluster_schedule_contract.py
	#ai: GX-I112 C2b — HDR SSR is linear, before display and bloom-independent.
	python3 scripts/test_ssr_hdr_contract.py
	#ai: GX-I112 C2c — optical effects declare HDR or display-domain placement.
	python3 scripts/test_optical_hdr_contract.py
	#ai: GX-I136 offscreen sun must not paint a lens flare; god rays clamp.
	python3 scripts/test_lensflare_cull_contract.py
	#ai: GX-I200 — water gate measures the mirrored object, not the sky route.
	python3 scripts/test_gfx_water_reflection_contract.py
	#ai: GX-I138 portable path canonicalization and capacity contract.
	python3 scripts/test_platform_path_contract.py
	#ai: GX-I139 portable Windows beta package contract.
	python3 scripts/test_windows_portable_contract.py
	#ai: raster and ray preview share one display transform; TAA owns one target.
	python3 scripts/test_display_shared_tonemap.py
	#ai: P2 output ownership, dither ownership and meter validity.
	python3 scripts/test_display_output_ownership.py
	#ai: pure display admission/producer/Present/scene-copy truth table.
	python3 scripts/test_display_router_contract.py
	#ai: flat-sky fog endpoint applies exposure before the blend.
	python3 scripts/test_fog_sky_contract.py
	#ai: reflection fog LUT pitch matches the sky and carries a freshness stamp.
	python3 scripts/test_fog_lut_contract.py
	#ai: live fog/sky edits invalidate TAA history before jitter selection.
	python3 scripts/test_fog_history_contract.py
	#ai: GX-I112 C2a — volume fog is generated and composited in linear HDR.
	python3 scripts/test_fog_hdr_contract.py
	#ai: GX-I135 fog/contact world reconstruction needs w=1 before inverse view.
	python3 scripts/test_fog_reconstruction_contract.py
	#ai: sky LUT must be produced, and GFX water uses the unshifted yaw.
	python3 scripts/test_sky_lut_contract.py
	#ai: requested 30/60/120/240 Hz matrix stays covered by both temporal suites.
	python3 -m unittest discover -s scripts -p test_fps_matrix.py
	#ai: GX-I108 texture identity, dedup and explicit lifetime contract.
	python3 -m unittest discover -s scripts -p test_texture_registry.py
	#ai: GX-I111 raymarch vegetation/noise permutation dependency contract.
	python3 -m unittest discover -s scripts -p test_raymarch_shader_dependencies.py
	#ai: GX-I176 C04 — hybrid SDF camera/source ownership.
	python3 -m unittest discover -s scripts -p test_hybrid_camera_contract.py
	#ai: GX-I112 color/data map interpretation and exact IEC sRGB KAT.
	python3 -m unittest discover -s scripts -p test_color_decode_contract.py
	#ai: GX-I112 C4 zero albedo is black, not an absence sentinel.
	python3 -m unittest discover -s scripts -p test_albedo_black_contract.py
	#ai: top-face tint replaces colors and reloads on editor changes.
	python3 scripts/test_top_tint_contract.py
	#ai: refraction owns its pixels; glass carries its transmission tint.
	python3 scripts/test_refraction_contract.py
	#ai: UV-less meshes get spherical UVs before tangent generation.
	python3 scripts/test_uv_generation.py
	#ai: planar ownership resets, source precedence and tag bounds are pinned.
	python3 scripts/test_planar_ownership_contract.py
	#ai: procedural mesh upload/unload capacity is tested without a GL context.
	python3 scripts/test_raylib_mesh_upload.py
	#ai: inventory regressions use owned disposable repositories, not real worktrees.
	python3 -m unittest discover -s scripts -p test_worktree_inventory.py
	#ai: collection archives are deterministic and prune-plan never executes cleanup.
	python3 -m unittest discover -s scripts -p test_worktree_collection.py
	#ai: ecosystem discovery is read-only, sanitizes remotes and preserves the local ledger.
	python3 -m unittest discover -s scripts -p test_repo_ecosystem.py
	python3 -m unittest discover -s scripts -p test_agent_bus.py
	#ai: mutation harness result classification and manifest checks are display-free.
	python3 -m unittest discover -s scripts -p test_bug_injection_check.py
	#ai: evidence/confidence formulas must keep null, passive 0 and active 0 distinct.
	python3 -m unittest discover -s scripts -p test_evidence_manifest.py
	#ai: routine logs stay TRACE and the threshold is never reused as a severity.
	python3 scripts/log_level_audit.py
	python3 -m unittest discover -s scripts -p test_log_level_audit.py
	@echo "== [gX fast] unit tests =="
#ai: H1 — require the process exit and a real-suite witness; the shared
#   validator rejects the Release stub instead of trusting the summary alone.
	@status=0; mkdir -p "$${GX_SCRATCH:-/tmp/opencode}"; \
	  log=$$(mktemp "$${GX_SCRATCH:-/tmp/opencode}/gx_test_only_fast_XXXXXX.log") || exit 1; \
	  ./build/gX_build --test-only > "$$log" 2>&1 || status=$$?; \
	  cat "$$log"; \
	  if python3 scripts/unit_result.py --status "$$status" --log "$$log" --label "native unit tests (fast)"; then rm -f "$$log"; else echo "UNIT_RESULT: log retained at $$log"; exit 1; fi
	@echo "== [gX fast] CLI contract =="
	python3 scripts/cli_contract_check.py
	#ai: GX-I116 K2 — forced backend failure must exit before commit/persistence.
	python3 scripts/startup_failure_check.py
	@echo "== [gX fast] attribution =="
	python3 scripts/attribution_audit.py --strict
	python3 scripts/script_license_audit.py --strict
	$(MAKE) -s paper-attribution-check
	@echo "== [gX fast] compressed texture sidecars =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name texture_assets -- python3 scripts/texture_assets_check.py
	@echo "== [gX fast] glTF color decode vs data maps =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name gfx_color_decode -- python3 scripts/gfx_color_decode_check.py
	@echo "== [gX fast] secret scan + SBOM =="
	python3 -m unittest discover -s scripts -p test_secret_scan.py
	python3 -m unittest discover -s scripts -p test_sbom.py
	python3 scripts/secret_scan.py
	python3 scripts/sbom.py --check
	@echo "== [gX fast] static-lightmap contract =="
	python3 scripts/lightmap_check.py
	@echo "== [gX fast] short scene smoke (title + gfx + y2k, 24 frames each) =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/smoke_run.py --name scene_title_fast --timeout 45 --env GX_SKIP_TESTS=1 --env GX_FRAMES=24 --env GX_NO_SETTINGS_SAVE=1 -- ./build/gX_build --screenWidth 1024 --screenHeight 768 --title
	DISPLAY=$${DISPLAY:-:1} python3 scripts/smoke_run.py --name scene_gfx_fast --timeout 45 --env GX_SKIP_TESTS=1 --env GX_FRAMES=24 --env GX_NO_SETTINGS_SAVE=1 -- ./build/gX_build --screenWidth 1024 --screenHeight 768 --gfx
	DISPLAY=$${DISPLAY:-:1} python3 scripts/smoke_run.py --name scene_showcase_y2k_fast --timeout 45 --env GX_SKIP_TESTS=1 --env GX_FRAMES=24 --env GX_NO_SETTINGS_SAVE=1 -- ./build/gX_build --screenWidth 1024 --screenHeight 768 --showcase-y2k
	@echo "== [gX fast] GFX/raymarch embedded preset =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_raymarch_embed_check.py
	@echo "== [gX fast] math pass (gxmath corpus vs SymPy oracle) =="
	python3 -m unittest discover -s scripts -p test_math_pass.py
	python3 scripts/math_pass.py
	python3 -m unittest discover -s scripts -p test_math_random_check.py
	python3 scripts/math_random_check.py
	python3 -m unittest discover -s scripts -p test_math_property_check.py
	python3 scripts/math_property_check.py
	#ai: GX-I188 — degenerate calculus strides, vector epsilon and FFT size bounds.
	python3 -m unittest discover -s scripts -p test_math_boundary_contract.py
	python3 -m unittest discover -s scripts -p test_math_boundary_native.py
	#ai: GX-I188 — live synth overwrite ring and TPT filter contract.
	python3 -m unittest discover -s scripts -p test_audio_synth_contract.py
	#ai: GX-I188 — named proof guards also run in the fast lane.
	$(MAKE) -s proof-guards-check
	#ai: GX-I115 M1 — forced FFT fallback, shifted complex impulse and signed sine.
	python3 -m unittest discover -s scripts -p test_fourier_fallback_native.py
	@echo "== [gX fast] devcube lab module =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_devcube_check.py
	@echo "== [gX fast] editor host toolbar =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name editor_host -- python3 scripts/editor_host_check.py
	@echo "== [gX fast] GUI editor usability =="
	python3 scripts/gate_scratch.py --name gui_editor -- python3 scripts/gui_editor_check.py
	@echo "== [gX fast] editor input arbitration =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/editor_input_check.py
	@echo "== [gX fast] GUI layout at 175% =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gui_layout_check.py --quick \
		--scale 1.75 --output /tmp/opencode/gui_layout_175
	@echo "== [gX fast] GUI text metric at 100/125/150/175% =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gui_text_metric_check.py
	@echo "== [gX fast] specular occlusion =="
	$(MAKE) -s gfx-specular-occlusion-check
	@echo "== [gX fast] transparency conformance =="
	$(MAKE) -s transparency-check
	@echo "== [gX fast] generated material fixtures =="
	$(MAKE) -s material-fixtures-check
	@echo "== [gX fast] glass refraction capture order =="
	$(MAKE) -s glass-refraction-check
	@echo "== [gX fast] transparent shadow policy =="
	$(MAKE) -s transparent-shadow-check
	@echo "== [gX fast] alpha-tested cutout shadows =="
	$(MAKE) -s cutout-shadow-check
	@echo "== [gX fast] generated water fixtures =="
	$(MAKE) -s water-fixture-check
	@echo "== [gX fast] shallow-pool footstep ripples =="
	$(MAKE) -s water-footstep-check
	@echo "== [gX fast] bounded shallow pool =="
	$(MAKE) -s water-pool-check
	@echo "== [gX fast] depth shallow tint =="
	$(MAKE) -s water-depth-tint-check
	@echo "== [gX fast] physics water entry =="
	$(MAKE) -s physics-water-entry-check
	@echo "== [gX fast] wading source =="
	$(MAKE) -s water-wade-check
	@echo "== [gX fast] generated glass normals =="
	$(MAKE) -s glass-normal-check
	@echo "== [gX fast] cellular decorative glass =="
	$(MAKE) -s decorative-glass-check
	@echo "== [gX fast] backlit stained glass =="
	$(MAKE) -s stained-glass-check
	@echo "== [gX fast] reflection independence =="
	$(MAKE) -s reflection-independence-check
	@echo "== [gX fast] off-screen reflection witness =="
	$(MAKE) -s offscreen-reflection-check
	@echo "== [gX fast] light culling specular =="
	$(MAKE) -s light-culling-specular-check
	@echo "== [gX fast] GFX editor hierarchy =="
	$(MAKE) -s gfx-layout-analyzer-check
	@echo "== [gX fast] feature -> editor map =="
	$(MAKE) -s gfx-feature-editor-map-check
	@echo "== [gX fast] per-domain detail =="
	$(MAKE) -s gfx-ui-domains-check
	@echo "== [gX fast] codebase symbol census =="
	$(MAKE) -s symbol-census-check
	@echo "== [gX fast] certificate classes =="
	$(MAKE) -s certify-check
	@echo "== [gX fast] tool registry =="
	$(MAKE) -s tools-check
	@echo "== [gX fast] GFX editor Basic mode =="
	$(MAKE) -s gfx-basic-mode-check
	@echo "== [gX fast] GFX editor scene audit =="
	$(MAKE) -s gfx-scene-audit-check
	@echo "== [gX fast] teapot topology and normals =="
	$(MAKE) -s teapot-normals-check
	@echo "== [gX fast] LED cluster LOD =="
	$(MAKE) -s led-cluster-check
	@echo "== [gX fast] reflection regions =="
	$(MAKE) -s reflection-regions-check
	@echo "== [gX fast] external presets =="
	$(MAKE) -s gfx-preset-external-check
	@echo "== [gX fast] GFX editor live scene audit =="
	$(MAKE) -s gfx-scene-live-audit-check
	@echo "== [gX fast] GFX editor guide =="
	python3 scripts/gfx_editor_guide_check.py
	@echo "== [gX fast] GFX editor layout =="
	python3 scripts/gfx_editor_layout_check.py
	@echo "== [gX fast] cursor state machine =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/cursor_check.py
	@echo "== [gX fast] OK =="

#ai: GX-I035 mutation pilot — disposable HEAD archive, historical reverse
#   patches or targeted mutations, expected gate/test failure per entry.
.PHONY: bug-injection-check
bug-injection-check:
	@echo "== [gX] historical bug injection =="
	python3 scripts/bug_injection_check.py

#ai: GX-I036/GX-I039 claim-level evidence manifest — validate the example
#   contract and derived confidence/volatility states.
.PHONY: evidence-manifest-check
evidence-manifest-check:
	@echo "== [gX] evidence manifest =="
	python3 -m unittest discover -s scripts -p test_evidence_manifest.py
	python3 scripts/evidence_manifest.py --check --check-links \
		--manifest scripts/evidence_manifest.example.json

#ai: devcube lab-module gate — 60 Hz phase plus the explicit native overlay.
.PHONY: devcube-check
devcube-check: all
	@echo "== [gX] devcube lab module =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_devcube_check.py

#ai: module-owned frontend probe — build the game-side level module, then run
#   the real engine host with the generic MODULE scene. Opt-in (the game target
#   is not part of the engine release payload).
.PHONY: level-module-check
level-module-check: all
	@echo "== [gX] module-owned level scene probe =="
	cmake -S ../game -B ../game/build
	cmake --build ../game/build --target gx_level -j$$(nproc)
	python3 scripts/level_module_check.py build/gX_build \
		build/labs/gx_level.so ../game/tests/fixtures/level.json

#ai: top-down editor model/C-validator gate (no display or Tk needed).
.PHONY: level-editor-check
level-editor-check:
	@echo "== [gX] game level editor checks =="
	cmake -S ../game -B ../game/build
	cmake --build ../game/build --target gx_book -j$$(nproc)
	ctest --test-dir ../game/build --output-on-failure \
		-R 'level-editor-model|level-check|level-invalid'
	GX_BOOK_BIN=../game/build/gx_book python3 ../game/editor/level_editor.py \
		--check ../game/tests/fixtures/level.json

#ai: dialogue graph/state editor model and start-node gate (no display/Tk).
.PHONY: dialogue-editor-check
dialogue-editor-check:
	@echo "== [gX] game dialogue editor checks =="
	cmake -S ../game -B ../game/build
	cmake --build ../game/build --target gx_book -j$$(nproc)
	ctest --test-dir ../game/build --output-on-failure \
		-R 'dialogue-editor-model|start-node|content-check|content-invalid'
	GX_BOOK_BIN=../game/build/gx_book python3 ../game/editor/dialogue_editor.py \
		--check ../game/data/dialogue/chapter1.json

#opencode: kernel-only CI — renderer/scene sources out (atomic pair),
#   then unit tests + a short NULL boot (exit 0, clean unload). Separate
#   from check (own build dir, own cost); run before tagging kernel work.
#   The boot step needs a display (run under Xvfb headless).
check-kernel: check-kernel-cpu
	@echo "== [gX kernel] NULL boot (30 frames, clean unload) =="
	GX_FRAMES=30 GX_NO_SETTINGS_SAVE=1 ./build/kernel/gX_build --ai-screenshot-final >/dev/null 2>&1
	@echo "== [gX kernel] OK =="

#ai: GX-I116 K1 — display-independent kernel admission. The cluster-off
#   executable must compile, link and pass --test-only with no display env;
#   compile_commands.json must contain no renderer/scene sources.
.PHONY: check-kernel-cpu
check-kernel-cpu:
	@echo "== [gX kernel] CPU-only build + tests (renderer-off, ODE on) =="
	cmake -B build/kernel -DGX_ENABLE_RENDERER=OFF -DGX_USE_ODE=ON \
		-DCMAKE_BUILD_TYPE=Debug -DGX_COMPUTE=OFF \
		-DCMAKE_EXPORT_COMPILE_COMMANDS=ON
	cmake --build build/kernel --target gX_build -j$$(nproc)
	python3 scripts/kernel_cpu_check.py build/kernel
	@echo "== [gX kernel] CPU-only build + tests (scene-off, ODE off) =="
	cmake -B build/kernel-scene-off -DGX_ENABLE_SCENE=OFF -DGX_USE_ODE=OFF \
		-DCMAKE_BUILD_TYPE=Debug -DGX_COMPUTE=OFF \
		-DCMAKE_EXPORT_COMPILE_COMMANDS=ON
	cmake --build build/kernel-scene-off --target gX_build -j$$(nproc)
	python3 scripts/kernel_cpu_check.py build/kernel-scene-off

#opencode: scripting shell gate — the shell builds as the gx_shell dynamic
#   module now (docs/dynamic_modules.md); probes load it through GX_MODULE and
#   cover load/execute, Sleep, asserts + exit codes, hooks, hot-reload,
#   scan modes, DOM click, debugger, state, console, the tour APIs and markup.
#   See docs/scripting.md and scripts/scripting_check.py.
.PHONY: check-scripting
check-scripting:
	cmake -B build/scripting -DGX_USE_ANGELSCRIPT=ON -DCMAKE_BUILD_TYPE=Debug
	cmake --build build/scripting -j$$(nproc)
	@echo "== [gX scripting] host + shell module probes =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/scripting_check.py
	@echo "== [gX scripting] OK =="

#ai: dynamic module exports — regenerate the Route A ABI surface from the
#   gx_shell module's undefined symbols (Release profile) and relink the exe
#   with the refreshed dynamic list (make check-scripting pins drift).
.PHONY: module-exports
module-exports:
	cmake -B build/modules -DGX_USE_ANGELSCRIPT=ON -DCMAKE_BUILD_TYPE=Release
	cmake --build build/modules -j$$(nproc)
	python3 scripts/module_exports.py \
		--objects build/modules/CMakeFiles/gx_engine_core.dir \
		--out modules/module_exports.txt \
		build/modules/CMakeFiles/gX_build.dir \
		build/modules/gx_shell.so build/modules/labs/gx_devcube.so
	cmake -B build/modules -DGX_USE_ANGELSCRIPT=ON -DCMAKE_BUILD_TYPE=Release
	cmake --build build/modules -j$$(nproc)

#ai: GX-I273 — native-module trust policy: static source/package checks plus
#   Linux display-backed loader probes (no auto-scan, explicit opt-in, ABI).
.PHONY: module-policy-check
module-policy-check: all
	DISPLAY=$${DISPLAY:-:1} python3 scripts/module_policy_check.py --runtime

# [ai: idea=GX-I274] display-free atomic-write failure-injection probes.
.PHONY: persistence-failure-check
persistence-failure-check: all
	python3 scripts/persistence_failure_check.py

# [ai: idea=GX-I275] shared external-content admission policy probes.
.PHONY: external-content-check
external-content-check:
	python3 scripts/external_content_check.py

# [ai: idea=GX-I276] vendored dependency manifest, integrity and patch health.
.PHONY: vendor-health-check
vendor-health-check:
	python3 scripts/vendor_health_check.py --check

#opencode: v0.1.36 — reflection fidelity gates (Phase C). Requires a live
#   GPU display (DISPLAY=:1); admitted by `make check` and the full gate tier.
reflect-check: all
	@echo "== [gX CI] reflection suite (SSR + planar + cubemap gates) =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/reflect_suite.py

#opencode: one-angle SSR/planar smoke; full reflection admission remains
#   `reflect-check` and still runs every angle and cubemap/consumer audit.
reflect-check-fast: all
	@echo "== [gX fast] reflection smoke (one SSR + planar angle) =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/reflect_suite.py --quick

#opencode: opt-in SSR normal-buffer encoding/coverage and A/B diagnostic lane.
#   It never changes the production normals-off default or reflection grades.
ssr-normal-check: all
	@echo "== [gX review] SSR normal-buffer diagnostics =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/ssr_normal_check.py

#opencode: opt-in deterministic dither mode check. Production's legacy IGN
#   dither remains the default; this target exercises off/Bayer/noise modes.
dither-check: all
	@echo "== [gX review] deterministic dither modes =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/dither_check.py

#opencode: opt-in 16/256-color post-tonemap quantizer check. Dither is
#   explicitly toggled to verify it remains independent from palette selection.
palette-check: all
	@echo "== [gX review] deterministic palette modes =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/palette_check.py

#opencode: opt-in horizontal/vertical/dot interlace check with deterministic
#   phase, strength, cadence, and repeatability assertions.
interlace-check: all
	@echo "== [gX review] deterministic interlace modes =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/interlace_check.py

#opencode: opt-in full/half/quarter DOF focus-rack and repeatability check.
dof-resolution-check: all
	@echo "== [gX review] reduced-resolution DOF =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/dof_resolution_check.py

#opencode: opt-in bounded snow decals: coverage, melt, height, slope, distance.
snow-check: all
	@echo "== [gX review] deterministic snow fixture =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/snow_check.py

#opencode: opt-in CPU falling snow: seed, rate, wind, distance, accumulation.
snowfall-check: all
	@echo "== [gX review] deterministic CPU snowfall =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/snowfall_check.py

#opencode: opt-in CPU rain streaks: seed, rate, wind, distance.
rain-check: all
	@echo "== [gX review] deterministic CPU rain =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/rain_check.py

#opencode: opt-in CPU fog sprites: seed, count, wind, opacity, distance.
fogsprite-check: all
	@echo "== [gX review] deterministic CPU fog sprites =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/fogsprite_check.py

#opencode: opt-in reflection-map probe grid: bake, blend, refresh cadence.
probe-check: all
	@echo "== [gX review] deterministic probe grid =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/probe_check.py

#opencode: opt-in gaussian splat cloud: seed, count, distance LOD.
splat-check: all
	@echo "== [gX review] deterministic splat cloud =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/splat_check.py

#opencode: legacy alias; the old sidecar script was removed.
materials-check: material-maps-check

#opencode: opt-in two-mirror feedback: settle, buildup, churn, repeat.
mirror-check: all
	@echo "== [gX review] deterministic mirror pair =="
	python3 -m unittest discover -s scripts -p test_mirror_history_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/mirror_check.py

#opencode: GFX effect verification matrix. Requires a live GPU display and is
#   intentionally separate from headless `make check` because it captures each
#   isolated effect at the showcase resolution.
gfx-check: all
	python3 scripts/test_gfx_feature_matrix.py
	@echo "== [gX CI] GFX feature matrix =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_feature_matrix.py

#opencode: scene boot smoke — every standalone scene flag boots, renders a
#   non-empty frame and logs no ERROR!/FATAL! lines. The deep per-feature
#   gates own the pipeline; this is the boot floor for the secondary demos.
gfx-scene-smoke: all
	@echo "== [gX CI] GFX scene smoke =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_scene_smoke.py

#opencode: GUI counterpart to gfx-check. The script pairs a title baseline
#   against every GUI template and fails unexpected blank/render states.
#   GPU captures remain separate from headless make check.
gui-check: all
	@echo "== [gX CI] GUI template matrix =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gui_audit.py

#opencode: fast representative GUI matrix for the common menu, settings, and
#   widget surfaces; the full gui-check still covers every registered template.
gui-check-fast: all
	@echo "== [gX fast] GUI template smoke matrix =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gui_audit.py --quick

#opencode: advisory GUI visual-review contact sheet from the most recent
#   gui-check capture matrix; optional grades feed the GUI scoreboard.
gui-visual-review:
	@echo "== [gX review] GUI template contact sheet =="
	python3 scripts/gui_visual_review.py

#opencode: GUI analogue of the GFX scoreboard. Full run combines headless
#   assertions, the template capture matrix, visual grades, and median timing.
gui-scoreboard: all
	@echo "== [gX CI] GUI system scoreboard =="
	GX_AUDIT_WINDOW= DISPLAY=$${DISPLAY:-:1} python3 scripts/gui_scoreboard.py

#opencode: scripted GUI interaction gate — drives real canvas paths through
#   GX_AI_INPUT and asserts the GX_GUI_TRACE readout (clicks, title views,
#   modal/dialog scope, widget rebuilds).
gui-interaction-check: all
	@echo "== [gX CI] GUI interaction matrix =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gui_interaction_check.py

#opencode: layout pass — every template's text must fit its element box
#   (draw-truth bounds from the GX_GUI_TRACE element map). Intentional
#   oversized demos are allowlisted inside the script with a rationale.
cursor-check: all
	@echo "== [gX CI] cursor state machine =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/cursor_check.py

#ai: GX-I188 — make target for the gates.toml title-flow proof gate pointer.
.PHONY: title-flow
title-flow: all
	@echo "== [gX CI] title flow =="
	python3 -m unittest discover -s scripts -p test_title_flow_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/title_flow_check.py

editor-host-check: all
	@echo "== [gX CI] editor host toolbar =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name editor_host -- python3 scripts/editor_host_check.py
	@echo "== [gX CI] GUI editor usability =="
	python3 scripts/gate_scratch.py --name gui_editor -- python3 scripts/gui_editor_check.py
	@echo "== [gX CI] GFX editor guide =="
	python3 scripts/gfx_editor_guide_check.py
	@echo "== [gX CI] GFX editor layout =="
	python3 scripts/gfx_editor_layout_check.py

gui-layout-check: all
	@echo "== [gX CI] GUI layout pass (text fits its box) =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gui_layout_check.py

#ai: permanent 175% text-fit gate for the common templates; the full pass
#   above stays at 100% while this pins the high-scale reflow.
gui-layout-175-check: all
	@echo "== [gX CI] GUI layout pass at 175% =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gui_layout_check.py --quick \
		--scale 1.75 --output /tmp/opencode/gui_layout_175

#ai: text/highlight geometry at 100/125/150/175% — layout-dump v2 textRect
#   must exist and stay inside the selectionRect the editor highlights.
.PHONY: gui-text-metric
gui-text-metric: all
	@echo "== [gX CI] GUI text metric =="
	python3 -m unittest discover -s scripts -p test_gui_text_metric.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gui_text_metric_check.py

#ai: PBR specular occlusion — formula/reference controls plus a forced-AO A/B
#   that proves the GTAO term reaches the IBL split. No screenshot pass claim.
.PHONY: gfx-specular-occlusion-check
gfx-specular-occlusion-check: all
	@echo "== [gX CI] specular occlusion =="
	python3 -m unittest discover -s scripts -p test_gfx_specular_occlusion.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name gfx_specular_occlusion -- python3 scripts/gfx_specular_occlusion_check.py

#ai: known-alpha 3D transparency conformance — two panes over a black clear,
#   front/back-only controls, and the alpha-over composite prediction.
.PHONY: transparency-check
transparency-check: all
	@echo "== [gX CI] transparency conformance =="
	python3 -m unittest discover -s scripts -p test_transparency_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name transparency -- python3 scripts/transparency_check.py

#ai: deterministic generated material fixtures — manifest/dimensions, canonical
#   flat normal, ramp orientation, unit-length normals, wrapped seams, bounded
#   water/glass amplitudes and byte-identical regeneration.
.PHONY: material-fixtures-check
material-fixtures-check: all
	@echo "== [gX CI] generated material fixtures =="
	python3 -m unittest discover -s scripts -p test_material_fixture_check.py
	python3 scripts/material_fixture_check.py

#ai: glass/refraction capture order — shared predicate truth table, source
#   wiring, full-opacity moved/resized vs fresh HDR identity and an effect A/B.
.PHONY: glass-refraction-check
glass-refraction-check: all
	@echo "== [gX CI] glass refraction capture order =="
	python3 -m unittest discover -s scripts -p test_glass_refraction_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/glass_refraction_check.py

#ai: transparent-shadow policy — post-capture refractive/blended models must
#   not cast opaque sun or point shadows; opaque caster control stays live.
.PHONY: transparent-shadow-check
transparent-shadow-check: all
	@echo "== [gX CI] transparent shadow policy =="
	python3 -m unittest discover -s scripts -p test_transparent_shadow_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name transparent_shadow -- python3 scripts/transparent_shadow_check.py

#ai: L05 shadow current-write admission — a suppressed producer must fall back
#   to lit transport, and a CSM-shaped light without array storage must upload
#   the actual single-map VP/count.
.PHONY: shadow-admission-check
shadow-admission-check: all
	@echo "== [gX CI] shadow current-write admission =="
	python3 -m unittest discover -s scripts -p test_shadow_admission_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name shadow_admission -- python3 scripts/shadow_admission_check.py

#ai: GX-I171 — CPU fake-GL ownership/failure and strict GL 3.3 round-trip.
.PHONY: rhi-fake-gl-check
rhi-fake-gl-check: all
	@echo "== [gX CI] RHI fake-GL ownership =="
	python3 scripts/test_rhi_boundary_contract.py
	python3 scripts/gate_scratch.py --name rhi_fake_gl -- python3 scripts/rhi_fake_gl_check.py

.PHONY: rhi-gl33-check
rhi-gl33-check: all
	@echo "== [gX CI] RHI GL 3.3 round-trip =="
	python3 scripts/test_rhi_boundary_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name rhi_gl33 -- python3 scripts/rhi_gl33_check.py

.PHONY: rhi-compute-check
rhi-compute-check: all
	@echo "== [gX CI] RHI GL 4.3 compute ownership =="
	python3 scripts/test_rhi_boundary_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name rhi_compute -- python3 scripts/rhi_compute_check.py
.PHONY: rhi-gles-check
rhi-gles-check:
	@echo "== [gX CI] RHI GLES 3.x loader/context =="
	python3 scripts/test_rhi_boundary_contract.py
	python3 scripts/gate_scratch.py --name rhi_gles -- python3 scripts/rhi_gles_check.py

#ai: GX-I174 — terrain must consume the validated sun/CSM tuple.
.PHONY: terrain-shadow-check
terrain-shadow-check: all
	@echo "== [gX CI] terrain shadow tuple =="
	python3 scripts/test_shadow_terrain_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name terrain_shadow -- python3 scripts/terrain_shadow_check.py

#ai: driver-safe sun-depth alpha cutout — fractal foliage cards, opaque/cutoff
#   controls, exact repeat and no GL_INVALID_OPERATION burst.
.PHONY: cutout-shadow-check
cutout-shadow-check: all
	@echo "== [gX CI] alpha-tested cutout shadows =="
	python3 -m unittest discover -s scripts -p test_cutout_shadow_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/cutout_shadow_check.py

#ai: live generated water normal fixtures — scroll, map identity, zero strength
#   and deterministic repeat.
.PHONY: water-fixture-check
water-fixture-check: all
	@echo "== [gX CI] generated water fixtures =="
	python3 -m unittest discover -s scripts -p test_water_fixture_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name water_fixture -- python3 scripts/water_fixture_check.py

#ai: shallow-pool footstep ripples — flat surface, normal-only height scale,
#   deterministic footstep source and SSR height consistency.
.PHONY: water-footstep-check
water-footstep-check: all
	@echo "== [gX CI] shallow-pool footstep ripples =="
	python3 -m unittest discover -s scripts -p test_water_footstep_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name water_footstep -- python3 scripts/water_footstep_check.py

#ai: bounded shallow-pool surface — authored extent, edge fade and SSR footprint.
.PHONY: water-pool-check
water-pool-check: all
	@echo "== [gX CI] bounded shallow pool =="
	python3 -m unittest discover -s scripts -p test_water_pool_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name water_pool -- python3 scripts/water_pool_check.py

#ai: depth-based shallow tint — scene-depth factor, legacy fallbacks and A/B.
.PHONY: water-depth-tint-check
water-depth-tint-check: all
	@echo "== [gX CI] depth shallow tint =="
	python3 -m unittest discover -s scripts -p test_water_depth_tint_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name water_depth_tint -- python3 scripts/water_depth_tint_check.py

#ai: real physics fluid entries feed the bounded GFX pool surface.
.PHONY: physics-water-entry-check
physics-water-entry-check: all
	@echo "== [gX CI] physics water entry =="
	python3 -m unittest discover -s scripts -p test_physics_water_entry_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name physics_water_entry -- python3 scripts/physics_water_entry_check.py

#ai: reusable wading source — distance cadence, alternating feet and bounds.
.PHONY: water-wade-check
water-wade-check: all
	@echo "== [gX CI] wading source =="
	python3 -m unittest discover -s scripts -p test_water_wade_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name water_wade -- python3 scripts/water_wade_check.py

#ai: live generated glass normal fixtures — injected map, distinct maps, no-map
#   control and deterministic repeat.
.PHONY: glass-normal-check
glass-normal-check: all
	@echo "== [gX CI] generated glass normals =="
	python3 -m unittest discover -s scripts -p test_glass_normal_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name glass_normal -- python3 scripts/glass_normal_check.py

#ai: cellular decorative glass — tileable palette/lead fixture plus a live
#   color/normal A/B on the refractive sphere with an exact repeat.
.PHONY: decorative-glass-check
decorative-glass-check: all
	@echo "== [gX CI] cellular decorative glass =="
	python3 -m unittest discover -s scripts -p test_decorative_glass_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name decorative_glass -- python3 scripts/decorative_glass_check.py

#ai: backlit stained-glass panel — full-UV panel, emissive color map, normal
#   bevels, warm backlight and exact repeat.
.PHONY: stained-glass-check
stained-glass-check: all
	@echo "== [gX CI] backlit stained glass =="
	python3 -m unittest discover -s scripts -p test_stained_glass_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name stained_glass -- python3 scripts/stained_glass_check.py

#ai: registered reflection independence — SSR-only must not create a planar
#   capture and both effects must add independently on the public lab.
.PHONY: reflection-independence-check
reflection-independence-check: all
	@echo "== [gX CI] reflection independence =="
	python3 -m unittest discover -s scripts -p test_reflection_independence_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name reflection_independence -- python3 scripts/reflection_independence_check.py

#ai: GX-I108 first slice — canonical texture identity and explicit lifetime.
.PHONY: texture-registry-check
texture-registry-check: all
	@echo "== [gX CI] texture registry =="
	python3 -m unittest discover -s scripts -p test_texture_registry.py
	@status=0; mkdir -p "$${GX_SCRATCH:-/tmp/opencode}"; \
	  log=$$(mktemp "$${GX_SCRATCH:-/tmp/opencode}/gx_test_only_texture_XXXXXX.log") || exit 1; \
	  ./build/gX_build --test-only > "$$log" 2>&1 || status=$$?; \
	  cat "$$log"; \
	  if python3 scripts/unit_result.py --status "$$status" --log "$$log" --label "texture-registry unit tests"; then rm -f "$$log"; else echo "UNIT_RESULT: log retained at $$log"; exit 1; fi

#ai: GX-I104 — cubemap sees a cube behind the camera; SSR cannot.
.PHONY: offscreen-reflection-check
offscreen-reflection-check: all
	@echo "== [gX CI] off-screen reflection witness =="
	python3 -m unittest discover -s scripts -p test_offscreen_reflection_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name offscreen_reflection -- python3 scripts/offscreen_reflection_check.py

#ai: GX-I176 C07 — cubemap/IBL capture state isolation.
.PHONY: cubemap-state-check
cubemap-state-check: all
	python3 scripts/test_cubemap_state_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name cubemap_state -- python3 scripts/cubemap_state_check.py

#ai: GX-I176 C08 — sky/fog LUT wrap and per-view/sky token freshness.
.PHONY: sky-fog-freshness-check
sky-fog-freshness-check: all
	python3 scripts/test_sky_fog_freshness_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name sky_fog_freshness -- python3 scripts/sky_fog_freshness_check.py

#ai: GX-I176 C09 — shared active jitter and planar sky aspect.
.PHONY: jitter-boundary-check
jitter-boundary-check: all
	python3 scripts/test_jitter_boundary_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name jitter_boundary -- python3 scripts/jitter_boundary_check.py

#ai: GX-I176 C10 — canonical point-shadow FOV and face-sized cubemap captures.
.PHONY: cube-projection-check
cube-projection-check: all
	python3 scripts/test_cube_projection_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name cube_projection -- python3 scripts/cube_projection_check.py

#ai: PBR light culling must retain a behind-camera light whose sphere still
#    reaches visible geometry; the highlight is the visible witness.
.PHONY: light-culling-specular-check
light-culling-specular-check: all
	@echo "== [gX CI] light culling specular =="
	python3 -m unittest discover -s scripts -p test_light_culling_specular_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name light_culling_specular -- python3 scripts/light_culling_specular_check.py

#ai: static GFX editor hierarchy/UX analyzer — panel/section/control tree,
#   tier coverage, label findings and structural thresholds.
.PHONY: gfx-layout-analyzer-check
gfx-layout-analyzer-check:
	@echo "== [gX CI] GFX editor hierarchy =="
	python3 -m unittest discover -s scripts -p test_gfx_layout_analyzer.py
	python3 scripts/gfx_layout_analyzer.py --check --budget --out-dir /tmp/opencode/gfx_layout_analyzer

#ai: GX-I073 — static feature table -> editor controls/schema/UI tier map.
.PHONY: gfx-feature-editor-map-check
gfx-feature-editor-map-check:
	@echo "== [gX CI] feature -> editor map =="
	python3 -m unittest discover -s scripts -p test_gfx_feature_editor_map.py
	python3 scripts/gfx_feature_editor_map.py --check

#ai: GX-I074 — Materials/Lights local detail overrides, inherit and load.
.PHONY: gfx-ui-domains-check
gfx-ui-domains-check:
	@echo "== [gX CI] per-domain detail =="
	python3 -m unittest discover -s scripts -p test_gfx_ui_domains_check.py

#ai: Basic-mode surface — essential labs/sections, no advanced leakage, and
#   100/175% layout fit.
.PHONY: gfx-basic-mode-check
gfx-basic-mode-check:
	@echo "== [gX CI] GFX editor Basic mode =="
	python3 -m unittest discover -s scripts -p test_gfx_basic_mode_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name gfx_basic_mode -- python3 scripts/gfx_basic_mode_check.py

#ai: CPU-only scene object classifier/overlap detector for saved editor scenes.
.PHONY: gfx-scene-audit-check
gfx-scene-audit-check:
	@echo "== [gX CI] GFX editor scene audit =="
	python3 -m unittest discover -s scripts -p test_gfx_scene_audit.py
	python3 scripts/gate_scratch.py --name gfx_scene_audit -- python3 scripts/gfx_scene_audit_check.py

#ai: teapot topology/normals — closed genus 1, hard normals only at the lid
#   rim/knob, handle/spout roots and spout lip.
.PHONY: teapot-normals-check
teapot-normals-check:
	@echo "== [gX CI] teapot topology and normals =="
	python3 -m unittest discover -s scripts -p test_teapot_normals.py

#ai: primitive cylinder — smooth radial sides, flat axial caps, hard rim split.
.PHONY: cylinder-normals-check
cylinder-normals-check:
	@echo "== [gX CI] primitive cylinder normals =="
	python3 -m unittest discover -s scripts -p test_cylinder_normals.py
	python3 scripts/smooth_cylinder_normals.py --asset resources/model/primitive/cylinder.glb

#ai: external preset dual-read and asset-root gate.
.PHONY: gfx-preset-external-check
gfx-preset-external-check:
	@echo "== [gX CI] external presets =="
	python3 -m unittest discover -s scripts -p test_gfx_preset_external_check.py

#ai: diagnostic reflection/refraction tile-region ledger (GX-I065).
.PHONY: reflection-regions-check
reflection-regions-check:
	@echo "== [gX CI] reflection regions =="
	python3 -m unittest discover -s scripts -p test_reflection_regions.py

#ai: live editor Scene Audit panel/headless trace — no preset save required.
.PHONY: gfx-scene-live-audit-check
gfx-scene-live-audit-check:
	@echo "== [gX CI] GFX editor live scene audit =="
	python3 -m unittest discover -s scripts -p test_gfx_scene_live_audit_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name gfx_scene_live_audit -- python3 scripts/gfx_scene_live_audit_check.py

#opencode: text-shadow gate — themed tokens reach bitmap + SDF drawing,
#   zeroed tokens disable cleanly, and text still fits with shadows forced.
gui-shadow-check: all
	@echo "== [gX CI] GUI text shadows =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gui_shadow_check.py

#opencode: gradient-depth gate — authored gradients survive the SDF path and
#   the horizon/metallic profiles land at their token positions.
gui-depth-check: all
	@echo "== [gX CI] GUI gradient depth =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gui_depth_check.py

#opencode: Aero-glass gate — backdrop blur, tint, rim, the GX_GUI_GLASS=0
#   flat fallback, and determinism.
gui-glass-check: all
	@echo "== [gX CI] GUI Aero glass =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gui_glass_check.py

#ai: layout-dump CLI contract; data source for the deferred UI diff/layout tools.
.PHONY: layout-dump-check
layout-dump-check: all
	@echo "== [gX CI] structured layout dump =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/layout_dump_check.py

#ai: textual layout-dump diff; no display or scene capture.
.PHONY: ui-diff-check
ui-diff-check:
	python3 -m unittest discover -s scripts -p test_ui_diff.py

#ai: HUD-over-scene contrast probe: unit math + live title/battle captures.
.PHONY: gui-hud-contrast-check
gui-hud-contrast-check:
	python3 -m unittest discover -s scripts -p test_gui_hud_contrast.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gui_hud_contrast_check.py \
		--baseline scripts/gui_hud_contrast_baseline.json

#ai: shipped-theme state/surface contrast matrix (known failures baselined).
.PHONY: gui-state-contrast-check
gui-state-contrast-check:
	python3 scripts/gui_state_contrast_check.py --baseline scripts/gui_state_contrast_baseline.json

#ai: layout report/resolution analysis tests (synthetic dumps; no scene launch).
.PHONY: layout-report-check layout-sweep-check
layout-report-check:
	python3 -m unittest discover -s scripts -p test_layout_report.py
layout-sweep-check:
	python3 -m unittest discover -s scripts -p test_layout_sweep.py

#ai: generic front-end review tools — no display/scene/AI probe required.
.PHONY: frontend-image-check frontend-static-check
frontend-image-check:
	python3 -m unittest discover -s scripts -p test_image_tools.py
frontend-static-check:
	mkdir -p /tmp/opencode
	python3 scripts/color_inventory.py --json /tmp/opencode/frontend_colors.json
	python3 scripts/style_lint.py --json /tmp/opencode/frontend_style.json
	python3 scripts/font_inventory.py --json /tmp/opencode/frontend_fonts.json
	python3 scripts/font_preview_sheet.py --out /tmp/opencode/frontend_fonts.png

#opencode: cursor-light gate — the SDF highlight follows the synthesized
#   cursor, strength 0 stays off, and repeat runs are deterministic.
gui-cursor-light-check: all
	@echo "== [gX CI] GUI cursor light =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gui_cursor_light_check.py

#opencode: pause-blur gate — the EscapeMenu backdrop over a renderer scene
#   must match the current frame's blur+dim model (stale ping and an unloaded
#   blur program both fail).
gui-pause-blur-check: all
	@echo "== [gX CI] GUI pause blur =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gui_pause_blur_check.py

#opencode: effect-contrast gate — text over the production glass panel (Aero
#   pause menu) and the default flat panel must keep WCAG 2.2 AA, with the
#   cursor light on and off.
gui-effect-contrast-check: all
	@echo "== [gX CI] GUI effect contrast =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gui_effect_contrast_check.py

#opencode: shipped-theme gate — every theme file must load through the
#   GX_GUI_THEME hook, keep its WCAG 2.2 AA On- pairs, and render; the
#   high-contrast theme is proven to change pixels against the default.
gui-theme-check: all
	@echo "== [gX CI] GUI shipped themes =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gui_theme_check.py

#opencode: advisory GUI template run-cost benchmark artifact (median of fixed samples).
gui-benchmark: all
	@echo "== [gX review] GUI benchmark =="
	GX_AUDIT_WINDOW= DISPLAY=$${DISPLAY:-:1} python3 scripts/gui_benchmark.py

#opencode: portable GUI benchmark artifact check — rows/samples/medians are
#   validated; host-specific timing budgets stay out of the gate.
gui-benchmark-check: all
	@echo "== [gX CI] GUI benchmark artifacts =="
	GX_AUDIT_WINDOW= DISPLAY=$${DISPLAY:-:1} python3 scripts/gui_benchmark.py --check

#opencode: deterministic 1024x768@60 CPU/GPU benchmark report. Advisory until
#   a machine/driver baseline is pinned; does not enter make check.
gfx-benchmark: all
	@echo "== [gX review] deterministic GFX benchmark =="
	GX_AUDIT_WINDOW= DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_benchmark.py

#ai: deterministic raymarch cost report — CPU frame time (engine CSV) plus the
#   module's own GPU timers (--raymarch-profile) across render-scale quality
#   rows and one-feature-off rows. Advisory; no host thresholds.
raymarch-benchmark: all
	@echo "== [gX review] deterministic raymarch benchmark =="
	GX_AUDIT_WINDOW= DISPLAY=$${DISPLAY:-:1} python3 scripts/raymarch_benchmark.py

#ai: raymarch benchmark artifact check — row/sample completeness, positive
#   timings, and the resolution-scaling trend (0.25 -> 1.00).
raymarch-benchmark-check: all
	@echo "== [gX CI] raymarch benchmark artifact =="
	GX_AUDIT_WINDOW= DISPLAY=$${DISPLAY:-:1} python3 scripts/raymarch_benchmark.py --check

#opencode: benchmark artifact completeness check. It validates that both CPU
#   and GPU timing streams were captured, but does not impose a host-specific
#   performance threshold yet.
gfx-benchmark-check: all
	@echo "== [gX CI] deterministic GFX benchmark artifacts =="
	GX_AUDIT_WINDOW= DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_benchmark.py --check

#opencode: Release-build benchmark for pinning a machine/driver baseline. This
#   remains advisory and writes outside the repository by default.
gfx-benchmark-release: release
	@echo "== [gX review] Release GFX benchmark =="
	GX_AUDIT_WINDOW= DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_benchmark.py --binary build/release/gX_build --output /tmp/opencode/gfx_benchmark_release

#opencode: opt-in host-pinned Release benchmark gate. It is separate from the
#   portable artifact check because the budgets describe one GPU/driver pair.
gfx-benchmark-reference-check: release
	@echo "== [gX review] pinned Release GFX benchmark =="
	GX_AUDIT_WINDOW= DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_benchmark.py --binary build/release/gX_build --output /tmp/opencode/gfx_benchmark_reference_check --reference docs/gfx_benchmark_reference.json --check

#opencode: advisory visual-review contact sheets from the latest fixed captures.
#   Run after gfx-check; this target never gates CI and does not recapture.
gfx-visual-review:
	@echo "== [gX review] GFX visual contact sheets =="
	python3 scripts/gfx_visual_review.py

#ai: small-resolution patchwork A/B; fast visual and limit scans.
.PHONY: gfx-patchwork-check
gfx-patchwork-check: all
	@echo "== [gX CI] graphics patchwork =="
	python3 -m unittest discover -s scripts -p test_gfx_patchwork_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_patchwork_check.py --scene showcase \
		--size 320x320 --crop-size 96 --scale 4 --cols 3 --env GX_T_HUD=0 \
		--variant baseline: --variant no-bloom:GX_T_BLOOM=0 \
		--variant no-ssao:GX_T_SSAO=0 --require-change --min-delta 0.1

#opencode: short graphics smoke matrix; the full gfx-check remains unchanged.
gfx-quick: all
	python3 scripts/test_gfx_feature_matrix.py
	@echo "== [gX CI] GFX quick feature matrix =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_feature_matrix.py --quick

#opencode: explicit fast-mode name for the established five-row matrix.
gfx-check-fast: gfx-quick

#opencode: opt-in phase-1 GUI × GFX dashboard pin. Captures the seeded grid
#   twice and validates its four view tiles plus bounded frame-to-frame drift.
gfx-grid-check: all
	@echo "== [gX CI] GUI × GFX viewport-grid smoke =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_grid_check.py

#opencode: save/load/apply persistence pin for reusable material surface assets.
gfx-material-asset-check: all
	@echo "== [gX CI] reusable GFX material asset round-trip =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_material_asset_check.py

#opencode: opt-in live-only editor snapshot round-trip; it mutates and restores
#   one frame of model/camera/renderer state and never writes a preset.
gfx-snapshot-check: all
	@echo "== [gX CI] GFX editor snapshot smoke =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_snapshot_check.py

#opencode: deterministic viewport picking and Blender-style transform gestures
#   through the existing GX_AI_INPUT virtual-input + ImGui bridge.
gfx-picker-check: all
	@echo "== [gX CI] GFX editor viewport picker =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_picker_check.py

#opencode: click and drag the original-art light markers through GX_AI_INPUT.
gfx-light-picker-check: all
	@echo "== [gX CI] GFX editor light marker picking and drag =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_light_picker_check.py
#opencode: docked-editor layout pin — the scene must fit between the scene
#   panel and the inspector (letterboxed), not render behind the panel.
dock-layout-check: all
	@echo "== [gX CI] dock layout pin (scene fits the visible area) =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_dock_layout_check.py
#opencode: scene-export pin (OBJ counts + baked fixture placement).
gfx-export-check: all
	@echo "== [gX CI] scene export =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_export_check.py

#ai: offline COLLADA -> GLB conversion (assimp); the engine stays raylib-only.
.PHONY: model-import
model-import:
	@test -n "$(SRC)" || (echo "usage: make model-import SRC=path/to/model.dae [OUT=...]"; exit 2)
	python3 scripts/model_import.py "$(SRC)" $(if $(OUT),--output "$(OUT)",)

#ai: model-import gate — owned COLLADA fixture, texture copy and editor render.
.PHONY: model-import-check
model-import-check: all
	@echo "== [gX CI] model import =="
	python3 -m unittest discover -s scripts -p test_model_import.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_model_import_check.py

#opencode: decal-bake pin (top-down albedo + ORM, channels exact).
gfx-decal-bake-check: all
	@echo "== [gX CI] decal bake =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_decal_bake_check.py

#ai: Windows scripting-shell cross-build + Wine script smoke.
.PHONY: mingw-scripting-check
mingw-scripting-check:
	./build-mingw-scripting.sh
	@if command -v wine >/dev/null 2>&1; then \
		DISPLAY=$${DISPLAY:-:1} python3 scripts/mingw_scripting_check.py; \
	else \
		echo "mingw-scripting-check: wine not found — cross-build only"; \
	fi

#ai: GX-I139 portable Windows beta ZIP (local artifact; no publication).
.PHONY: windows-portable windows-portable-check
windows-portable:
	./build-mingw.sh
	python3 scripts/windows_portable.py --output build/windows-portable
windows-portable-check:
	python3 scripts/windows_portable_check.py --build

#ai: Windows cross-build + Wine unit-test smoke (needs mingw-w64; wine is
#   optional — the cross-build still runs without it).
.PHONY: mingw-check
mingw-check:
	./build-mingw.sh
	python3 scripts/mingw_runtime_check.py

#ai: reflection lab — planar strength ladder + behind-plane culling.
reflection-lab-check: all
	@echo "== [gX CI] reflection lab =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_reflection_lab_check.py

#ai: shader program-cache pin (cold vs warm timing + identical frame).
shader-cache-check: all
	@echo "== [gX CI] shader program cache =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/shader_cache_check.py

#opencode: audit-cache pin (clean run, cached repeat, --no-cache re-run).
cache-check: all
	@echo "== [gX CI] audit cache =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/audit_cache_check.py

#opencode: drop the cached gate results (the next summary re-runs everything).
.PHONY: audit-cache-clear audit-cache-show
audit-cache-clear:
	python3 scripts/audit_cache.py --clear

#opencode: inspect cache freshness with the same display identity as the gates.
audit-cache-show:
	DISPLAY=$${DISPLAY:-:1} python3 scripts/audit_cache.py --show

#ai: declared-vs-defined public API baseline (AUD-03). Default fails only on
#    new declarations; --strict asks for the full known list to be clean.
#ai: GX-I269 — clean-build object coverage spans executable and engine-core targets.
.PHONY: api-definition-check
api-definition-check: all
	python3 -m unittest discover -s scripts -p test_api_definition_check.py
	python3 scripts/api_definition_check.py

#opencode: debugger pin (crash registers/stack + variable watches).
debug-check: all
	@echo "== [gX CI] debugger traces =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/debug_check.py

#opencode: profiler pin (phases + zones, frame budget sanity).
gfx-profile-check: all
	@echo "== [gX CI] profiler =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/profile_check.py

#opencode: static silent-failure scan (allowlist lives in the script).
error-handling-check:
	python3 scripts/error_handling_audit.py --strict

#ai: common-sense regression guard — new declared-but-undefined functions,
#   unused GX_ defines, missing doc paths or parsed-but-unused arguments
#   fields fail; accepted findings live in .sense_baseline.json (--update
#   rewrites it deliberately).
sense-check:
	@echo "== [gX CI] common-sense guard =="
	python3 scripts/common_sense_check.py

#opencode: bad-input error-path pin (missing + corrupt preset).
error-check: all
	@echo "== [gX CI] error paths =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/error_check.py

#opencode: raymarch shader-feature pin (matrix + defines + gfx integration).
gfx-raymarch-features-check: all
	@echo "== [gX CI] raymarch shader features =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_raymarch_features.py

#ai: battle scene pin — the native 2D presentation over the BATTLE palette
#   backdrop: preset marker, non-empty frame, HUD header band, live palette
#   override, animation.
gfx-battle-check: all
	@echo "== [gX CI] battle scene =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_battle_check.py

#ai: background polisher pin — runtime defaults drive the backdrop (A/B),
#   the explicit default renders identically, and the panel/tests pass.
gfx-background-check: all
	@echo "== [gX CI] background polisher =="
	python3 scripts/test_param_json_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_background_check.py

#ai: postprocess chain pin — --pp renders, presets change the frame (A/B),
#   bad shaders report the error code, and the editor panel draws.
#ai: asymmetric native-size routing/empty-chain GPU witnesses accompany the scene gate.
gfx-pp-check: all
	@echo "== [gX CI] postprocess chain =="
	python3 scripts/test_param_json_contract.py
	python3 -m unittest discover -s scripts -p test_gfx_pp_transaction_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_pp_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/pp_routing_check.py

#ai: display transform + Raw operator. Raw must bypass post exactly, keep
#   in-processing effects solo-able, and keep the all-off LDR path live.
.PHONY: gfx-display-raw-check
gfx-display-raw-check: all
	@echo "== [gX CI] display transform and Raw =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_display_raw_check.py

#ai: GX-I093 LED cluster LOD — eight close point lights become one shade light.
.PHONY: led-cluster-check
led-cluster-check: all
	@echo "== [gX CI] LED cluster LOD =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/led_cluster_check.py

#ai: label placement/history, water height preservation and production ImGui ID/edit isolation.
.PHONY: diffraction-check
diffraction-check:
	@echo "== [gX CI] diffraction shape =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/diffraction_shape_check.py

#ai: fixed Y2K cartridge profile — presentation, Max quality, textures, spikes.
.PHONY: agent-bus-check
agent-bus-check:
	@echo "== [gX CI] agent bus =="
	python3 -m unittest discover -s scripts -p test_agent_bus.py

.PHONY: logging-check
logging-check:
	@echo "== [gX CI] logging levels =="
	python3 scripts/log_level_audit.py
	python3 -m unittest discover -s scripts -p test_log_level_audit.py

.PHONY: cli-check
cli-check: all
	@echo "== [gX CI] CLI contract =="
	python3 scripts/cli_contract_check.py

.PHONY: reflection-alignment-check
reflection-alignment-check: all
	@echo "== [gX CI] reflection alignment =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/reflection_alignment_check.py

.PHONY: ssr-prebloom-check
ssr-prebloom-check: all
	@echo "== [gX CI] SSR pre-bloom resolve =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name ssr_prebloom -- python3 scripts/ssr_prebloom_check.py

#ai: G06 — SSR composites require this frame's scene-copy seed.
.PHONY: ssr-scene-seed-check
ssr-scene-seed-check: all
	@echo "== [gX CI] SSR scene-copy seed =="
	python3 -m unittest discover -s scripts -p test_ssr_scene_seed_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name ssr_scene_seed -- python3 scripts/ssr_scene_seed_check.py

#ai: G04 — HDR scene mips are pre-fog SSR input; post-SSR consumers use LOD 0.
.PHONY: hdr-mip-freshness-check
hdr-mip-freshness-check: all
	@echo "== [gX CI] HDR mip freshness =="
	python3 -m unittest discover -s scripts -p test_hdr_mip_freshness_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name hdr_mip_freshness -- python3 scripts/hdr_mip_freshness_check.py

#ai: GX-I162 — forward source tiers are traced and debug-color-coded.
.PHONY: reflection-source-debug-check
reflection-source-debug-check: all
	@echo "== [gX CI] reflection source trace/debug =="
	python3 -m unittest discover -s scripts -p test_reflection_source_debug_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name reflection_source_debug -- python3 scripts/reflection_source_debug_check.py

#ai: GX-I156 — opt-in receiver F0 response for forward and SSR reflections.
.PHONY: reflection-f0-identity-check
reflection-f0-identity-check: all
	@echo "== [gX CI] reflection F0 identity =="
	python3 -m unittest discover -s scripts -p test_reflection_f0_identity_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name reflection_f0_identity -- python3 scripts/reflection_f0_identity_check.py

#ai: GX-I164/GX-I156 — SSR consumes the receiver F0/source prepass and corrected response.
.PHONY: ssr-reflection-f0-check
ssr-reflection-f0-check: all
	@echo "== [gX CI] SSR reflection F0 =="
	python3 -m unittest discover -s scripts -p test_ssr_reflection_f0_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name ssr_reflection_f0 -- python3 scripts/ssr_reflection_f0_check.py

#ai: GX-I165 — unified per-pixel reflection source map.
.PHONY: reflection-source-map-check
reflection-source-map-check: all
	@echo "== [gX CI] reflection source map =="
	python3 -m unittest discover -s scripts -p test_reflection_source_map_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name reflection_source_map -- python3 scripts/reflection_source_map_check.py

#ai: GX-I155 — receiver-local SSR probe fallback.
.PHONY: ssr-probe-fallback-check
ssr-probe-fallback-check: all
	@echo "== [gX CI] SSR probe fallback =="
	python3 -m unittest discover -s scripts -p test_ssr_probe_fallback_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name ssr_probe_fallback -- python3 scripts/ssr_probe_fallback_check.py

#ai: GX-I156 — planar capture exposure ownership.
.PHONY: reflection-capture-exposure-check
reflection-capture-exposure-check: all
	@echo "== [gX CI] reflection capture exposure =="
	python3 -m unittest discover -s scripts -p test_reflection_capture_exposure_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name reflection_capture_exposure -- python3 scripts/reflection_capture_exposure_check.py

.PHONY: optical-hdr-check
optical-hdr-check: all
	@echo "== [gX CI] optical HDR placement =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name optical_hdr -- python3 scripts/optical_hdr_check.py

.PHONY: cartridge-check
cartridge-check: all
	@echo "== [gX CI] Y2K cartridge =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name cartridge -- python3 scripts/cartridge_check.py

#ai: gX-240 shell boot view, video route and cartridge select.
.PHONY: console-check
console-check: all
	@echo "== [gX CI] console shell =="
	python3 -m unittest discover -s scripts -p test_console_shell_check.py
	python3 -m unittest discover -s scripts -p test_console_osd_check.py
	python3 -m unittest discover -s scripts -p test_console_playback_check.py
	python3 -m unittest discover -s scripts -p test_console_ssaa_check.py
	python3 -m unittest discover -s scripts -p test_console_prism_check.py
	python3 -m unittest discover -s scripts -p test_console_ray1_check.py
	python3 -m unittest discover -s scripts -p test_console_particle_check.py
	python3 -m unittest discover -s scripts -p test_console_ssaa4x_probe.py
	python3 -m unittest discover -s scripts -p test_console_grain_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name console_shell -- python3 scripts/console_shell_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name console_osd -- python3 scripts/console_osd_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name console_playback -- python3 scripts/console_playback_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name console_ssaa -- python3 scripts/console_ssaa_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name console_prism -- python3 scripts/console_prism_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name console_ray1 -- python3 scripts/console_ray1_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name console_particle -- python3 scripts/console_particle_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name console_grain -- python3 scripts/console_grain_check.py

#ai: one-off GX-I008 4x SSAA probe; never part of the admission matrix.
.PHONY: ssaa4x-probe
ssaa4x-probe: all
	@echo "== [gX review] 4x SSAA probe =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/console_ssaa4x_probe.py

.PHONY: gfx-authoring-check lensflare-check

#ai: half-resolution godray source must not replay stale SSR mip levels.
.PHONY: godray-check
godray-check:
	DISPLAY=$${DISPLAY:-:1} python3 scripts/godray_freshness_check.py

#ai: native camera-follow/wrap regression before the existing weather pixel gates.
.PHONY: weather-follow-check
weather-follow-check: all
	python3 -m unittest discover -s scripts -p test_weather_editor_persistence.py
	python3 scripts/weather_godray_contract_check.py
	python3 scripts/weather_follow_check.py
	python3 scripts/weather_vertical_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/weather_follow_gpu_check.py --vertical

#ai: production GLSL shape regression on asymmetric synthetic inputs (PyOpenGL/libglfw).
lensflare-check:
	DISPLAY=$${DISPLAY:-:1} python3 scripts/lensflare_shape_check.py

gfx-authoring-check: all
	python3 scripts/label_anchor_check.py
	python3 scripts/label_top_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_authoring_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/label_style_check.py

#ai: G02 — llvmpipe MSAA depth resolve, matching formats and far-clear fallback.
.PHONY: msaa-depth-resolve-check
msaa-depth-resolve-check: all
	python3 scripts/test_msaa_depth_resolve_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/msaa_depth_resolve_check.py

#ai: GX-I108 — witness real linked-program sampler units.
.PHONY: program-sampler-check
program-sampler-check: all
	@echo "== [gX CI] linked-program sampler units =="
	python3 scripts/program_sampler_check.py

#ai: P1-2 — rejected fullscreen draws must not publish or promote.
.PHONY: gfx-draw-acceptance-check
gfx-draw-acceptance-check: all
	python3 scripts/test_gfx_draw_acceptance_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_draw_acceptance_check.py

#ai: GX-I198 — rejected MB/DOF stages must retain the pre-effect canvas.
.PHONY: gfx-post-reject-check
gfx-post-reject-check: all
	python3 -m unittest discover -s scripts -p test_gfx_post_reject_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_post_reject_check.py

#ai: GX-I197 — odd caller extent, effect coverage and caller alpha.
.PHONY: gfx-post-coverage-check
gfx-post-coverage-check: all
	python3 -m unittest discover -s scripts -p test_gfx_post_coverage_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_post_coverage_check.py

#ai: G09 — repeated virtual resizes keep one live velocity tuple.
.PHONY: velocity-resize-check
velocity-resize-check: all
	python3 scripts/test_velocity_resize_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/velocity_resize_check.py

#ai: G07 — velocity consumers require this frame's producer write; a retained
#   warm map is not current data.
.PHONY: velocity-admission-check
velocity-admission-check: all
	@echo "== [gX CI] velocity current-write admission =="
	python3 -m unittest discover -s scripts -p test_velocity_admission_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name velocity_admission -- python3 scripts/velocity_admission_check.py

#ai: G05 — GTAO alias is dropped on resize and restored only from current data.
.PHONY: gtao-resize-check
gtao-resize-check: all
	python3 scripts/test_gtao_resize_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gtao_resize_check.py

#ai: PBR night preset must rebuild IBL from the current environment source.
.PHONY: pbr-night-check
pbr-night-check: all
	python3 scripts/test_pbr_night_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/pbr_night_check.py

#ai: L02/L03 CPU admission for tile storage and point-shadow slots.
.PHONY: light-bounds-check
light-bounds-check: all
	python3 scripts/test_light_bounds_contract.py
	python3 scripts/light_bounds_check.py

#ai: GX-I240 CPU accessor-aware GLB animation decode witness.
.PHONY: glb-animation-check
glb-animation-check:
	python3 scripts/test_glb_animation_decode.py

#ai: L01 live pass order and current tile-grid span.
.PHONY: cluster-schedule-check
cluster-schedule-check: all
	python3 scripts/test_light_cluster_schedule_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/cluster_schedule_check.py

#opencode: raymarch revival pin (preset schema round-trip + scene frame).
#ai: focused hybrid visibility oracle retains raw captures, logs and reproduction commands.
.PHONY: gfx-raymarch-depth-check
gfx-raymarch-depth-check: all
	python3 scripts/test_gfx_raymarch_depth_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_raymarch_depth_check.py

#ai: exported HDR depth oracle is separate from post-effects visibility.
.PHONY: gfx-raymarch-shared-depth-check
gfx-raymarch-shared-depth-check: all
	python3 scripts/test_gfx_raymarch_depth_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_raymarch_depth_check.py --shared

#ai: deterministic shared-depth budget — one SDF sphere against raster only.
.PHONY: gfx-raymarch-shared-bench gfx-raymarch-shared-bench-check
gfx-raymarch-shared-bench: all
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_raymarch_shared_bench.py

gfx-raymarch-shared-bench-check: all
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_raymarch_shared_bench.py --check

#ai: primary SDF normals and authored roughness in the shared GFX buffers.
.PHONY: gfx-raymarch-surface-check
gfx-raymarch-surface-check: all
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_raymarch_surface_check.py

#ai: GX-I176 C04 — hybrid SDF uses the host render camera and source extent.
.PHONY: hybrid-camera-check
hybrid-camera-check: all
	python3 scripts/test_hybrid_camera_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name hybrid_camera -- python3 scripts/hybrid_camera_check.py

#ai: attributed hybrid SSR hits/misses, distinct from surface-buffer wiring.
.PHONY: gfx-raymarch-reflection-check
gfx-raymarch-reflection-check: all
	python3 scripts/test_gfx_raymarch_reflection_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_raymarch_reflection_check.py

gfx-raymarch-check: all
	@echo "== [gX CI] raymarch preset schema + scene =="
	python3 scripts/test_gfx_raymarch_check.py
	python3 scripts/test_raymarch_editor_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_raymarch_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_raymarch_embed_check.py

#ai: a GFX preset must carry the active raymarch module state; this is the
#   headless load/save round-trip for the embedded "raymarch" section.
.PHONY: gfx-raymarch-embed-check
gfx-raymarch-embed-check: all
	@echo "== [gX CI] GFX/raymarch embedded preset =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_raymarch_embed_check.py

#opencode: texture-utility pin (generate + bake + ORM pack, channel exact).
gfx-texture-check: all
	@echo "== [gX CI] texture utilities =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_texture_check.py

#ai: GX-I166 — anisotropic 2D asset filter must publish linear min/mag.
texture-filter-asset-check: all
	@echo "== [gX CI] asset texture filter =="
	python3 scripts/test_texture_filter_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name texture_filter_asset -- python3 scripts/texture_filter_asset_check.py

#opencode: wavetable editor — both open paths (GX_TOOLS_OPEN + CLI flag)
#   render and exit clean; the save/load + harness-guard data path runs in
#   --test-only (synth unit tests).
wavetable-editor-check: all
	@echo "== [gX CI] wavetable editor open paths =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/wavetable_editor_check.py

#ai: GX-I119 synth lab — playable LMMS rows, tuning and patch round trip.
synth-lab-check: all
	@echo "== [gX CI] synth lab =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/synth_lab_check.py

#ai: GX-I120 quick diagnostic report — local-only, anonymous default.
gx-diagnose-check: all
	@echo "== [gX CI] local diagnostic report =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gx_diagnose_check.py

#ai: GX-I121 comment attribution and private-material audit.
comment-audit-check:
	@echo "== [gX CI] comment attribution audit =="
	python3 scripts/comment_audit_check.py

#ai: GX-I121 shader inventory — generated index and stage/include facts.
shader-inventory-check:
	@echo "== [gX CI] shader inventory =="
	python3 scripts/shader_inventory_check.py

#ai: GX-I121 compute admission — bindings, dispatch and offline compile.
compute-shader-check:
	@echo "== [gX CI] compute shader admission =="
	python3 scripts/compute_shader_check.py

#ai: GX-I122 CPU row-FFT analog lab.
row-fft-check:
	@echo "== [gX CI] analog row FFT =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/row_fft_check.py

#ai: GX-I122 GL 4.3 compute row FFT and CPU/GPU parity.
row-fft-compute-check:
	@echo "== [gX CI] analog row FFT compute lab =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/row_fft_compute_check.py

#opencode: textwriter editor — both open paths render and exit clean, and the
#   CLI path routes to the auto-loading textwriter scene; the save/load +
#   harness-guard data path runs in --test-only (textwriter parser tests).
textwriter-editor-check: all
	@echo "== [gX CI] textwriter editor open paths =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/textwriter_editor_check.py

#ai: renderer-level textwriter tag/reveal/choice matrix; synthetic tests plus
#   fixed GPU captures. Parser/editor gates remain the data-path authorities.
textwriter-render-check: all
	@echo "== [gX CI] textwriter render matrix =="
	python3 -m unittest discover -s scripts -p test_textwriter_render_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name textwriter_render -- python3 scripts/textwriter_render_check.py

#opencode: background editor — both open paths with scene routing, the panel
#   draw trace, and the shipped sample preset staying loadable.
background-editor-check: all
	@echo "== [gX CI] background editor open paths + sample preset =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/background_editor_check.py

#opencode: sky editor — both open paths with scene routing and the panel
#   draw trace; the preset round trip + shipped sample run in --test-only.
sky-editor-check: all
	@echo "== [gX CI] sky editor open paths =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/sky_editor_check.py

#ai: renderer-level sky state/repeat matrix; synthetic tests plus fixed GPU
#   captures. Preset/clock, precision and horizon gates stay authoritative.
sky-render-check: all
	@echo "== [gX CI] sky render matrix =="
	python3 -m unittest discover -s scripts -p test_sky_render_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name sky_render -- python3 scripts/sky_render_check.py

#ai: Reduce Motion removes the analog CRT/VHS/static glitch path; the clean
#   input must stay static while the normal path remains animated.
analog-reduced-check: all
	@echo "== [gX CI] analog reduced-motion =="
	python3 -m unittest discover -s scripts -p test_analog_reduced_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name analog_reduced -- python3 scripts/analog_reduced_check.py

#ai: colour-independence cue guard plus diagnostic colour-vision simulations.
colour-independence-check: all
	@echo "== [gX CI] colour-independence review =="
	python3 -m unittest discover -s scripts -p test_colour_independence_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name colour_independence -- python3 scripts/colour_independence_check.py

#opencode: UI audit — tool wiring matrix + panel conventions (+ captures with
#   --capture DIR for the vision review recorded in docs/ui_audit.md).
ui-audit: all
	@echo "== [gX CI] UI audit (wiring + conventions) =="
	python3 scripts/ui_audit.py

#ai: GUI editor usability — open/save, first-run tour, structural edits,
#   undo and the shipped-markup harness guard.
.PHONY: gui-editor-check
gui-editor-check: all
	@echo "== [gX CI] GUI editor usability =="
	python3 scripts/gate_scratch.py --name gui_editor -- python3 scripts/gui_editor_check.py

#ai: v0.44.1 — cross-editor lifecycle/toolbars/lab cleanup gate.
.PHONY: editor-system-check
editor-system-check: all
	@echo "== [gX CI] editor system lifecycle =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/editor_system_check.py

#ai: editor input arbitration — panel clicks/arrows must not leak into the
#   native GUI; canvas wheel/pan gestures are viewport-only.
.PHONY: editor-input-check
editor-input-check: all
	@echo "== [gX CI] editor input arbitration =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/editor_input_check.py

#ai: GFX editor onboarding — F1/Help guide opens on the GFX stage.
.PHONY: gfx-editor-guide-check
gfx-editor-guide-check: all
	@echo "== [gX CI] GFX editor guide =="
	python3 scripts/gfx_editor_guide_check.py

#ai: GFX editor narrow layout — scene/preset/lab rows and the footer at
#   1024/1600 and 100/125/175% scale.
.PHONY: gfx-editor-layout-check
gfx-editor-layout-check: all
	@echo "== [gX CI] GFX editor layout =="
	python3 scripts/gfx_editor_layout_check.py

#ai: physics editor — both open paths render and exit clean, and both route
#   to the physics sandbox scene; the tuning round trip + live apply pins run
#   in --test-only (scene tests).
physics-editor-check: all
	@echo "== [gX CI] physics editor open paths =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/physics_editor_check.py

#opencode: blockout primitive pin (GenMesh* traces + visible frame change).
gfx-primitive-check: all
	@echo "== [gX CI] blockout primitives =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_primitive_check.py

#opencode: Frutiger Aero showcase pin (contract, bright frame, theme applied).
gfx-aero-check: all
	@echo "== [gX CI] Frutiger Aero showcase and theme =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_aero_check.py

#opencode: prefab capture/place pin (radius bundle, offsets, file shape).
gfx-prefab-check: all
	@echo "== [gX CI] prefab capture and placement =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_prefab_check.py

#opencode: GL-level request/readout pin (330 clamps compute, 430+GL43 enables).
gfx-gl-level-ui-check: all
	@echo "== [gX CI] GL level request and readout =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_gl_level_ui_check.py

#opencode: version format/consistency (docs/versioning.md) and the tiered gate.
version-check:
	@echo "== [gX] version consistency =="
	python3 scripts/version_check.py --consistency
	python3 -m unittest discover -s scripts -p test_version_suggest.py
	python3 -m unittest discover -s scripts -p test_gate_manifest.py

#opencode: advisory class suggestion from the actual diff and CHANGELOG.
version-suggest:
	@echo "== [gX] version suggestion =="
	python3 scripts/version_suggest.py --from "$${FROM:-$$(git describe --tags --abbrev=0 2>/dev/null)}" --to "$${TO:-HEAD}"

#ai: GX-I040 — release status/plan wrappers; execution stays explicit.
.PHONY: release-status release-plan
release-status:
	python3 scripts/release.py status

release-plan:
	python3 scripts/release.py plan $(if $(VERSION),--version $(VERSION),) \
		$(if $(CLASS),--class $(CLASS),) $(if $(FULL),--full,)

version-gate:
	@from="$${FROM:-$$(git describe --tags --abbrev=0 2>/dev/null)}"; \
	to="$${TO:-$$(python3 scripts/version_check.py --readme)}"; \
	declared=$$(python3 scripts/version_check.py --class); \
	echo "== [gX] version gate: $$from -> $$to ($$declared) =="; \
	python3 scripts/version_suggest.py --from "$$from" --to HEAD --check "$$declared" || exit 1; \
	tier=$$(python3 scripts/version_check.py --gate-from "$$from" --gate-to "$$to" --tier-only); \
	echo "== [gX] tier: $$tier =="; \
	case "$$tier" in \
	  full) AUDIT_CACHE=0 $(MAKE) check-cpu && AUDIT_CACHE=0 $(MAKE) audit-summary-full ;; \
	  fast) $(MAKE) check-fast ;; \
	  minimal) ./build/gX_build --test-only >/dev/null && python3 scripts/provenance_audit.py --strict ;; \
	  *) echo "no version change; nothing to run" ;; \
	esac

#ai: code/system attribution audit — NOTICE credits, source markers, dep licenses.
.PHONY: attribution-check
attribution-check:
	python3 scripts/attribution_audit.py --strict

#ai: research-paper attribution gate — sections, status/AI markers, DOI syntax,
#   paper-index links and citation-ledger coverage. Docs-only; no network fetch.
.PHONY: paper-attribution-check
paper-attribution-check:
	@echo "== [gX CI] research-paper attribution =="
	python3 -m unittest discover -s scripts -p test_paper_attribution.py
	python3 scripts/paper_attribution_check.py --strict

#opencode: resource provenance manifest audit (generates license/ATTRIBUTIONS.md).
provenance-check:
	@echo "== [gX CI] resource provenance =="
	python3 scripts/provenance_audit.py --strict

#ai: hash-bound provenance intake report safety and output-shape tests.
.PHONY: asset-clearance-check
asset-clearance-check:
	python3 -m unittest discover -s scripts -p test_asset_clearance.py

#opencode: browse-only asset root discovery pin (GX_ASSETS + settings roots).
gfx-asset-roots-check: all
	@echo "== [gX CI] asset root discovery (browse-only guest roots) =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_asset_roots_check.py

#opencode: bijection gate — save/load fixed point and effect toggle residue.
gfx-bijection-check: all
	@echo "== [gX CI] bijection round trips (fixed point + toggle residue) =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_bijection_check.py

#opencode: >64-bone skinning upload and deformation pin (80-joint probe).
gfx-skin-bones-check: all
	@echo "== [gX CI] skin bone cap (80-joint upload in main + depth) =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_skin_bones_check.py

#opencode: scene-camera render-to-image pin (size, identity, section round trip).
.PHONY: pbr-check ibl-pair-acceptance-check
pbr-check: all
	@echo "== [gX CI] PBR quality, IBL, material and shadow gate =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/pbr_check.py

#ai: P1-7 — one-sided IBL refresh failure must keep the old pair and release
#   each pending candidate once.
ibl-pair-acceptance-check: all
	@echo "== [gX CI] IBL pair atomic acceptance =="
	python3 -m unittest discover -s scripts -p test_ibl_pair_acceptance_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/ibl_pair_acceptance_check.py

gfx-camera-render-check: all
	@echo "== [gX CI] camera render (PNG size, camera identity, preset section) =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_camera_render_check.py

#opencode: authored model motion paths — circle tracking and one-shot pause.
gfx-motion-path-check: all
	@echo "== [gX CI] GFX model motion path =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_motion_path_check.py

#opencode: custom label fonts — shipped font renders, bad path falls back.
gfx-label-font-check: all
	@echo "== [gX CI] GFX label fonts =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_label_font_check.py

#opencode: GLB clip playback — skinned pose bends, loop wraps, one-shot clamps.
gfx-animation-check: all
	@echo "== [gX CI] GFX animation playback =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_animation_check.py

#opencode: stage-by-stage bloom audit — extract threshold/knee, blur spread,
#   composite intensity/chain, auto-exposure, emissive probe, MSAA interaction.
bloom-audit: all
	@echo "== [gX CI] bloom pipeline audit =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/bloom_audit.py

#opencode: curated bloom smoke (isolation + intensity ramp + emissive probe).
bloom-audit-quick: all
	@echo "== [gX fast] bloom pipeline smoke =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/bloom_audit.py --quick

#opencode: aggregate GPU audit summary — quick effect gates, one table.
check-plan:
	python3 scripts/check_plan.py $(if $(CHECK_PLAN_JSON),--json $(CHECK_PLAN_JSON))

check-plan-check:
	python3 scripts/check_plan.py --check

CHECK_GPU_GATES ?= console-cartridge,console-shell,console-osd,console-playback,console-ssaa,console-prism,console-ray1,console-particle,console-grain,gfx-editor-guide,gfx-editor-layout,gfx-scene-audit,gfx-scene-audit-live,texture-assets,gfx-color-decode,diffraction,reflection-alignment,reflection-suite,ssr-prebloom,optical-hdr,display-raw,fog-sky,led-cluster,reflection-regions,gfx-post-reject,gfx-post-coverage,gfx-shader-reload,raymarch-reload,postprocess,pp-routing,gfx-preset-external,gfx-ui-domains

check-gpu: all
	@echo "== [gX CI] GPU gate lane =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/audit_summary.py --plan admission --jobs $(AUDIT_JOBS) --receipt "$(CHECK_RECEIPT)" --plan-name check-gpu

CHECK_FAST_GPU_GATES ?= reflection-regions,gfx-preset-external,gfx-ui-domains

#ai: GX-I199 — completed run receipts bind manifest, plan, binary and results.
CHECK_RECEIPT ?= build/receipts/check-gpu.json
CHECK_FAST_RECEIPT ?= build/receipts/check-fast-gpu.json
AUDIT_RECEIPT ?= build/receipts/audit-summary.json
RELEASE_RECEIPT ?= build/receipts/release.json
CHECK_ALL_RECEIPT ?= build/receipts/check-all.json

check-fast-gpu: all
	@echo "== [gX fast] GPU gate lane =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/audit_summary.py --plan check-fast --jobs $(AUDIT_JOBS) --receipt "$(CHECK_FAST_RECEIPT)" --plan-name check-fast-gpu

check-cpu-tests-parallel:
	python3 scripts/check_cpu_runner.py --jobs $(CPU_TEST_JOBS)

check-profile:
	#ai: GX-I253 — record lane job counts and binary/git profile identity.
	python3 scripts/check_profile.py --target "$(CHECK_TARGET)" --json "$(CHECK_PROFILE_JSON)" --log "$(CHECK_PROFILE_LOG)" --jobs "$(AUDIT_JOBS)" --cpu-jobs "$(CPU_TEST_JOBS)"

.PHONY: check-plan check-plan-check check-cpu-tests-parallel check-gpu check-fast-gpu check-profile
CHECK_TARGET ?= check
CHECK_PROFILE_JSON ?= build/check-profile.json
CHECK_PROFILE_LOG ?= build/check-profile.jsonl

audit-summary: all
	@echo "== [gX CI] GPU audit summary (quick) =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/audit_summary.py --jobs $(AUDIT_JOBS) --receipt "$(AUDIT_RECEIPT)" --plan-name audit-summary

#opencode: full GPU audit summary — adds the editor/preset gates.
audit-summary-full: all
	@echo "== [gX CI] GPU audit summary (full) =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/audit_summary.py --plan release --jobs $(AUDIT_JOBS) --json $(AUDIT_SUMMARY_JSON) --receipt "$(RELEASE_RECEIPT)" --plan-name release

#opencode: gate manifest contract and changed-only planner.
#ai: GX-I199 — verify the completed summary receipt before citing its run.
#ai: GX-I199 — plan membership and strictness are checked without running gates.
.PHONY: gate-plan-check
gate-plan-check:
	python3 scripts/gate_plan.py check
	python3 -m unittest discover -s scripts -p test_gate_plan.py

.PHONY: receipt-check
RECEIPT ?= $(CHECK_RECEIPT)
receipt-check:
	@echo "== [gX CI] gate receipt =="
	python3 scripts/gate_receipt.py "$(RECEIPT)"

.PHONY: gates-check gates-list gates-plan gates-run evidence-check
gates-check:
	@echo "== [gX CI] gate manifest =="
	$(MAKE) -s gate-plan-check
	python3 -m unittest discover -s scripts -p test_gate_manifest.py
	#ai: gate redundancy audit — explicit edges only; advisory overlap is not a skip.
	python3 -m unittest discover -s scripts -p test_gate_redundancy_audit.py
	python3 scripts/gate_redundancy_audit.py --check

#ai: GX-I018 stamp/freshness controls; no timestamp enters the repository.
evidence-check:
	@echo "== [gX CI] evidence stamps =="
	python3 -m unittest discover -s scripts -p test_evidence_stamp.py
	python3 scripts/evidence_stamp.py self-test

gates-list:
	python3 scripts/gates.py list --tier "$${TIER:-all}"

gates-plan:
	python3 scripts/gates.py plan --tier "$${TIER:-quick}" --changed "$${CHANGED:-HEAD}"

gates-run: all
	python3 scripts/gates.py run --tier "$${TIER:-quick}" --changed "$${CHANGED:-HEAD}" --jobs "$${AUDIT_JOBS:-1}" $(if $(GATE_EVIDENCE),--evidence $(GATE_EVIDENCE),)

#opencode: existing scene presets require an explicit Cancel/Overwrite choice.
gfx-preset-overwrite-check: all
	@echo "== [gX CI] GFX preset overwrite guard =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_preset_overwrite_check.py

#opencode: nearest-hit overlap regression against the preserved original-art scene.
gfx-art-picker-check: all
	@echo "== [gX CI] GFX original-art overlapping-model picker =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_art_picker_check.py

#opencode: full-opacity blend regression using temporary original-art presets.
gfx-art-blending-check: all
	@echo "== [gX CI] GFX original-art full-opacity blending =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_art_blending_check.py

#opencode: virtual-input regression for stale planar-reflection warning and alignment.
gfx-mirror-alignment-check: all
	@echo "== [gX CI] GFX mirror-plane alignment warning and action =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_mirror_alignment_check.py

#opencode: drive planar-only and model-follow reflection authoring through the editor UI.
gfx-reflection-ui-check: all
	@echo "== [gX CI] GFX planar-only and model-follow editor round-trip =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_reflection_ui_check.py

#opencode: PBR/Phong direct-light accumulation, back-face isolation, and heap-slot reuse.
gfx-light-check: all
	@echo "== [gX CI] GFX multi-light and heap-slot behavior =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_light_check.py

#opencode: original-art editor regression for point-shadow ownership on light
#   removal and reuse; interactions are driven through GX_AI_INPUT.
gfx-art-light-check: all
	@echo "== [gX CI] GFX original-art light removal and slot reuse =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_art_light_check.py

#opencode: original-art reflection-mode independence using temporary presets.
gfx-art-reflection-check: all
	@echo "== [gX CI] GFX original-art environment, SSR, and planar independence =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_art_reflection_check.py

#opencode: textured material-map fidelity through the raw planar-reflection capture path.
gfx-planar-material-check: all
	@echo "== [gX CI] GFX textured model materials in planar captures =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_planar_material_check.py

#ai: GX-I173 — independent sky/ground transition control for the curved band.
sky-ground-band-check: all
	@echo "== [gX CI] sky/ground band =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name sky_ground_band -- python3 scripts/sky_ground_band_check.py

#ai: GX-I175 — sync OBJ n-gon parsing and emitted shape split.
obj-ngon-check: all
	@echo "== [gX CI] OBJ n-gon sync load =="
	python3 scripts/test_obj_ngon_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name obj_ngon -- python3 scripts/obj_ngon_check.py

#ai: GX-I175 — async OBJ threshold, geometry-only worker, terminal failure.
obj-async-check: all
	@echo "== [gX CI] OBJ async load =="
	python3 scripts/test_obj_async_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name obj_async -- python3 scripts/obj_async_check.py

#ai: GX-I175 — every sync OBJ builder allocation must unwind without geometry.
obj-alloc-check: all
	@echo "== [gX CI] OBJ builder allocation failures =="
	python3 scripts/test_obj_alloc_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name obj_alloc -- python3 scripts/obj_alloc_check.py

#ai: GX-I168 — flattened solids fit the visible support face, not mid-plane.
.PHONY: planar-face-fit-check
planar-face-fit-check: all
	@echo "== [gX CI] planar face fit =="
	python3 scripts/test_planar_face_fit_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name planar_face_fit -- python3 scripts/planar_face_fit_check.py

#ai: GX-I168 — visible planar receiver/plane ownership prepass.
planar-owner-check: all
	@echo "== [gX CI] planar ownership probe =="
	python3 -m unittest discover -s scripts -p test_planar_owner_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name planar_owner -- python3 scripts/planar_owner_check.py

#ai: GX-I168 phase 1 — owner-mask beauty/SSR receiver gate.
planar-owner-gate-check: all
	@echo "== [gX CI] planar owner beauty gate =="
	python3 scripts/test_planar_owner_gate_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name planar_owner_gate -- python3 scripts/planar_owner_gate_check.py

#ai: GX-I173 — the mirror RT sky must use the mirrored camera.
planar-sky-check: all
	@echo "== [gX CI] planar sky camera =="
	python3 scripts/test_planar_sky_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name planar_sky -- python3 scripts/planar_sky_check.py

#ai: GX-I176 C01 — capture geometry must not read main-view screen-space inputs.
capture-screen-space-check: all
	@echo "== [gX CI] capture screen-space isolation =="
	python3 scripts/test_capture_screen_space_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name capture_screen_space -- python3 scripts/capture_screen_space_check.py

#ai: GX-I205 — temporal timeline + GIF delay witness.
.PHONY: temporal-capture-check
temporal-capture-check: all
	@echo "== [gX CI] temporal capture =="
	python3 -m unittest discover -s scripts -p test_temporal_capture_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name temporal_capture -- python3 scripts/temporal_capture_check.py

#ai: GX-I206 — optician preference store and statistics.
.PHONY: optician-check
optician-check:
	@echo "== [gX CI] optician preference store =="
	python3 -m unittest discover -s scripts -p test_optician_contract.py
	python3 scripts/optician_check.py

#ai: GX-I206 — batch viewer, identical control and summary.
.PHONY: optician-batch-check
optician-batch-check:
	@echo "== [gX CI] optician batch =="
	python3 -m unittest discover -s scripts -p test_optician_batch_contract.py
	python3 scripts/optician_batch_check.py

#ai: GX-I205/GX-I206 — TAA on/off video pair + optician prompt.
.PHONY: taa-video-check
taa-video-check: all
	@echo "== [gX CI] TAA video pair =="
	python3 -m unittest discover -s scripts -p test_taa_video_check_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name taa_video -- python3 scripts/taa_video_check.py

#ai: GX-I207 — M×N pass-grid compositor.
.PHONY: pass-bundle-check
pass-bundle-check:
	@echo "== [gX CI] pass-grid compositor =="
	python3 -m unittest discover -s scripts -p test_pass_bundle_contract.py
	python3 scripts/pass_bundle_check.py

#ai: GX-I207 — one-run color/normal/depth AOV wiring into a real pass grid.
.PHONY: aov-bundle-check
aov-bundle-check: all
	@echo "== [gX CI] AOV pass grid =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name aov_bundle -- python3 scripts/aov_bundle_check.py

#ai: GX-I207 — real AOV timeline: capture metadata + color/normal/depth grid.
.PHONY: aov-timeline-check
aov-timeline-check: all
	@echo "== [gX CI] AOV timeline =="
	python3 -m unittest discover -s scripts -p test_aov_timeline_contract.py
	python3 -m unittest discover -s scripts -p test_temporal_capture_contract.py
	python3 -m unittest discover -s scripts -p test_pass_bundle_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name aov_timeline -- python3 scripts/aov_timeline_check.py

#ai: GX-I176 C06 — planar capture wrapper scope must balance every frame.
planar-scope-check: all
	@echo "== [gX CI] planar capture scope =="
	python3 scripts/test_planar_scope_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name planar_scope -- python3 scripts/planar_scope_check.py

#ai: GX-I168 phase 2 — validated per-plane capture tuple gate.
planar-capture-check: all
	@echo "== [gX CI] planar capture tuple =="
	python3 scripts/test_planar_capture_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name planar_capture -- python3 scripts/planar_capture_check.py

#ai: GX-I201 — single-bounce planar capture inclusion limit.
.PHONY: reflection-limit-check
reflection-limit-check: all
	@echo "== [gX CI] reflection limit =="
	python3 -m unittest discover -s scripts -p test_reflection_limit_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name reflection_limit -- python3 scripts/reflection_limit_check.py

#ai: GX-I201 — SSR supplement of a planar reflection on visible content.
.PHONY: reflection-ssr-supplement-check
reflection-ssr-supplement-check: all
	@echo "== [gX CI] reflection SSR supplement =="
	python3 -m unittest discover -s scripts -p test_reflection_ssr_supplement_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name reflection_ssr_supplement -- python3 scripts/reflection_ssr_supplement_check.py

#ai: GX-I201 — single-plane SSR defer with aux off/on.
.PHONY: reflection-ssr-defer-check
reflection-ssr-defer-check: all
	@echo "== [gX CI] reflection SSR defer =="
	python3 -m unittest discover -s scripts -p test_reflection_ssr_defer_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name reflection_ssr_defer -- python3 scripts/reflection_ssr_defer_check.py

#ai: GX-I202 — tagged pair exclusivity and incomplete-pair aux.
.PHONY: reflection-pair-mixed-check
reflection-pair-mixed-check: all
	@echo "== [gX CI] reflection pair mixed =="
	python3 -m unittest discover -s scripts -p test_reflection_pair_mixed_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name reflection_pair_mixed -- python3 scripts/reflection_pair_mixed_check.py

#ai: GX-I202 — mirror history invalidates across a preset/scene swap.
.PHONY: mirror-scene-swap-check
mirror-scene-swap-check: all
	@echo "== [gX CI] mirror scene swap =="
	python3 -m unittest discover -s scripts -p test_mirror_scene_swap_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name mirror_scene_swap -- python3 scripts/mirror_scene_swap_check.py

#ai: GX-I201 — fill-only and dual-role reflection source composition.
.PHONY: reflection-source-roles-check
reflection-source-roles-check: all
	@echo "== [gX CI] reflection source roles =="
	python3 -m unittest discover -s scripts -p test_reflection_source_roles_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name reflection_source_roles -- python3 scripts/reflection_source_roles_check.py

#ai: GX-I201 — secondary SSR march and pre-SSR color provenance.
.PHONY: reflection-secondary-march-check
reflection-secondary-march-check: all
	@echo "== [gX CI] reflection secondary march =="
	python3 -m unittest discover -s scripts -p test_reflection_secondary_march_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name reflection_secondary_march -- python3 scripts/reflection_secondary_march_check.py

#ai: GX-I173 phase 3 — opt-in planar-to-planar terminal fallback.
planar-ssr-fallback-check: all
	@echo "== [gX CI] planar SSR fallback =="
	python3 scripts/test_planar_ssr_fallback_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name planar_ssr_fallback -- python3 scripts/planar_ssr_fallback_check.py

#ai: GX-I173 — reflection-system lab fixture (planar/SSR/env/rough balls).
reflection-systems-lab-check: all
	@echo "== [gX CI] reflection systems lab =="
	python3 scripts/test_reflection_capture_reset_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name reflection_systems_lab -- python3 scripts/reflection_systems_lab_check.py

#opencode: four-axis point-shadow placement and bias/acne sensitivity on private fixtures.
gfx-shadow-check: all
	@echo "== [gX CI] GFX point-shadow direction and acne behavior =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_shadow_check.py

#opencode: combined direct-light slot-reuse and point-shadow regression suite.
gfx-light-shadow-check: all
	@echo "== [gX CI] GFX light and shadow suites =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_light_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_shadow_check.py

#ai: GX-I131 one-plane SSR aux ownership; multi-plane falls back to env.
ssr-aux-plane-check: all
	@echo "== [gX CI] SSR aux plane ownership =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/ssr_aux_plane_check.py

#ai: GX-I176 C03 — dynamic cube consumers use the producer's recorded eye.
dynamic-origin-check: all
	@echo "== [gX CI] dynamic cube origin =="
	python3 scripts/test_dynamic_origin_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name dynamic_origin -- python3 scripts/dynamic_origin_check.py

#ai: GX-I176 C02 — tagged pair aux bind must use one current A tuple.
ssr-aux-pair-check: all
	@echo "== [gX CI] SSR aux pair tuple =="
	python3 scripts/test_ssr_aux_pair_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name ssr_aux_pair -- python3 scripts/ssr_aux_pair_check.py

#ai: GX-I130 Hi-Z min-chain known answer plus SSR route attribution.
ssr-hiz-route-check: all
	@echo "== [gX CI] SSR Hi-Z and route attribution =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/ssr_hiz_route_check.py

#ai: GX-I126 five-model teapot matrix and legacy compatibility witnesses.
lighting-model-check: all
	@echo "== [gX CI] lighting model hierarchy =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/lighting_model_check.py

#ai: GX-I127 view-space shake gate — render-only view, fixed gameplay/shadows.
view-effect-check: all
	@echo "== [gX CI] view-space shake gate =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/view_effect_check.py

#opencode: opt-in normal/height/parallax material-map A/B gate. This is live
#   GPU-only because it validates raster shading and UV displacement visually.
material-maps-check: all
	@echo "== [gX CI] material-map normal/parallax gate =="
	python3 -m unittest discover -s scripts -p test_material_schema_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/material_maps_check.py

#ai: GX-I112 C1 — opt-in glTF base/emissive decode with data-map control.
.PHONY: gfx-color-decode-check
gfx-color-decode-check: all
	@echo "== [gX CI] glTF color decode vs data maps =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name gfx_color_decode -- python3 scripts/gfx_color_decode_check.py

#ai: pixel-level ambient Phong albedo regression uses a temporary owned checker GLB.
.PHONY: phong-ambient-check
phong-ambient-check: all
	@echo "== [gX CI] ambient-only Phong albedo regression =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/phong_ambient_check.py

#opencode: offline static-lightmap contract and baker smoke check. It does not
#   require a display and deliberately rejects assets without TEXCOORD_1.
lightmap-check:
	@echo "== [gX CI] static-lightmap contract =="
	python3 scripts/lightmap_check.py

#opencode: advisory live A/B review of the static-lightmap fixture. It captures
#   the additive RGBA8 path on/off and never gates visual quality or make check.
lightmap-visual-review: all
	@echo "== [gX review] static-lightmap A/B capture =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/lightmap_visual_review.py

#opencode: temporal stability gate — consecutive-frame drift within one
#   GX_BURST run (shimmer-class regressions). TAA blend trace and Y2K
#   static/motion rows run at 30/60/120/240 Hz. Requires a live GPU display.
temporal-check: all
	@echo "== [gX CI] temporal stability gate =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_temporal_check.py

#opencode: temporal subset retains deterministic 12-frame bursts but runs
#   representative static and forced-fallback motion cases only.
temporal-check-fast: all
	@echo "== [gX fast] temporal stability subset =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_temporal_check.py --quick

#ai: P1-8 — cluster radius classification must match the proved attenuation
#   policy for finite, zero and unbounded light branches.
cluster-radius-check: all
	@echo "== [gX CI] cluster radius policy =="
	python3 -m unittest discover -s scripts -p test_cluster_radius_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/cluster_radius_check.py

#ai: P1-6 — rejected TAA resolves and same-frame second views must not
#   publish history; rejected fog LUT draws must not publish their tuple.
taa-resolve-acceptance-check: all
	@echo "== [gX CI] TAA resolve acceptance =="
	python3 -m unittest discover -s scripts -p test_taa_fog_acceptance_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/taa_resolve_acceptance_check.py

#opencode: SSGI camera-cut temporal lag gate (history vs current gather).
.PHONY: ssgi-cut-check
ssgi-cut-check: all
	@echo "== [gX CI] SSGI camera-cut temporal lag =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/ssgi_cut_check.py

#opencode: equirect sky azimuth response (sun-side peak + Rayleigh anti-lobe).
.PHONY: sky-azimuth-check
sky-azimuth-check: all
	@echo "== [gX CI] sky azimuth response =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/sky_azimuth_check.py

#opencode: public thin-axis SSR reflection gate.
.PHONY: ssr-thin-check
ssr-thin-check: all
	@echo "== [gX CI] thin-axis SSR reflection =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/ssr_thin_check.py

#opencode: first-frame warmup pin (startup envelope: content by frame 7,
#   one shape, settled by frame 12). Requires a live GPU display.
warmup-check: all
	@echo "== [gX CI] first-frame warmup pin =="
	GX_AUDIT_WINDOW= DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_warmup_check.py

#opencode: water object-reflection pin (SSR on/off over --showcase-water,
#   exposure locked). Requires a live GPU display.
#ai: standalone water CI retains the reflection gate and adds owned authoring fixtures.
#ai: extracted surface panels retain native input and model-local field isolation.
.PHONY: gfx-mesh-culling-check
gfx-mesh-culling-check:
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_mesh_culling_check.py

.PHONY: gfx-surface-panels-check
gfx-surface-panels-check:
	python3 scripts/gfx_surface_panels_check.py

.PHONY: water-ci-check
water-ci-check: all
	python3 scripts/test_gfx_water_reflection_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_water_authoring_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/water_scroll_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_water_check.py

water-check: all
	@echo "== [gX CI] water object-reflection pin =="
	python3 scripts/test_gfx_water_reflection_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_water_check.py

#ai: G08 — water samples only current sky sources; allocated faces are not fresh.
.PHONY: water-sky-freshness-check
water-sky-freshness-check: all
	@echo "== [gX CI] water sky-source freshness =="
	python3 -m unittest discover -s scripts -p test_water_sky_freshness_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name water_sky_freshness -- python3 scripts/water_sky_freshness_check.py

.PHONY: water-refraction-check
water-refraction-check: all
	@echo "== [gX CI] water refraction runtime controls =="
	python3 -m unittest discover -s scripts -p test_water_refraction_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/water_refraction_check.py

#ai: standalone screen-code presentation smoke (normally part of make check).
.PHONY: color-code-check
color-code-check: all
	@echo "== [gX CI] color-code presentation =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/color_code_present_check.py

#opencode: palette-density study; advisory, not an admission gate.
.PHONY: color-code-palette-check
color-code-palette-check:
	@echo "== [gX review] color-code palette density =="
	python3 scripts/color_code_palette_experiment.py --check

#opencode: shipped empty scene structure (no models/lights/cameras).
.PHONY: empty-scene-check
empty-scene-check:
	python3 -m unittest discover -s scripts -p test_empty_scene.py

#opencode: feature scoreboard (completeness/correctness/hardness).
#   Full run includes median timing plus the matrix + bloom audit + reflect
#   suite (~30 min); use
#   scripts/gfx_scoreboard.py --only <rows> for a fast subset.
scoreboard: all
	@echo "== [gX CI] feature scoreboard =="
	GX_AUDIT_WINDOW= DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_scoreboard.py

#opencode: fog/sky horizon pin (mirror seam + night murk, exposure
#   locked). Requires a live GPU display.
horizon-check: all
	@echo "== [gX CI] fog/sky horizon pin =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_horizon_check.py

#opencode: flat-sky fog endpoint witness (HDR + true LDR, nonunit surface
#   exposure, matchVoidColor; legacy after-fog gain is the negative control).
.PHONY: fog-sky-check
fog-sky-check: all
	@echo "== [gX CI] flat-sky fog endpoint =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/fog_sky_check.py

#opencode: fog+light joint verification matrix (fog/light coupling, not
#   isolated effects). Requires a live GPU display like gfx-check.
fog-light-check: all
	@echo "== [gX CI] fog+light joint matrix =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/fog_light_check.py

#opencode: GFX fog-volume default visibility, tint and scene-fog matching.
.PHONY: fog-volume-check
fog-volume-check: all
	@echo "== [gX CI] fog volume visibility/tint =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/fog_volume_check.py

#ai: G25 fog shadow-copy admission — stale or rejected copies must publish an
#   unshadowed march, and a multi-to-single transition must reset count/VP.
.PHONY: fog-shadow-admission-check
fog-shadow-admission-check: all
	@echo "== [gX CI] fog shadow-copy admission =="
	python3 -m unittest discover -s scripts -p test_fog_shadow_admission_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name fog_shadow_admission -- python3 scripts/fog_shadow_admission_check.py

#opencode: opt-in uniform-type attribution (names wrong-type uploads).
.PHONY: uniform-trace-check
uniform-trace-check: all
	@echo "== [gX CI] uniform type trace =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/uniform_trace_check.py

#opencode: bug-report replay merge path (no private report or GPU needed).
.PHONY: bug-replay-check
bug-replay-check:
	python3 -m unittest discover -s scripts -p test_bug_replay.py
	python3 -m unittest discover -s scripts -p test_version_suggest.py
	python3 -m unittest discover -s scripts -p test_gate_manifest.py

#opencode: wireframe placement pin — difference gates pass garbage, only
#   a bbox gate catches misplacement. Requires a live GPU display.
wireframe-check: all
	@echo "== [gX CI] wireframe placement pin =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/wireframe_check.py

#opencode: optional GL4.3 compute particle velocity regression pin; leaves the
#   normal GL33 build untouched and requires a live compute-capable display.
particle-velocity-check:
	@echo "== [gX CI] GL4.3 particle velocity pin =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/particle_velocity_check.py

#opencode: optional GL4.3 Forward+ GPU/CPU parity + 64-light ceiling pin;
#   builds an isolated GL33 uniform reference and requires a live display.
compute-feature-check:
	@echo "== [gX CI] Forward+ parity + 64-light ceiling pin =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/compute_feature_check.py

#opencode: opt-in GL compatibility policy matrix. It builds isolated GL33 and
#   GL43 binaries, checks selected-level flags, and visually isolates the
#   GL3.1 instancing and GL3.2 geometry/MSAA capability fixtures.
gl-level-check:
	@echo "== [gX CI] GL-level policy matrix =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gl_level_check.py

#opencode: hosted GLSL 1.30 dialect probe. This preserves GL33 production and
# deliberately does not claim native GL3.0 context certification.
glsl130-check: all
	@echo "== [gX CI] hosted GLSL 1.30 compatibility probe =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/glsl130_check.py

#opencode: native desktop GL 3.0/3.1/3.2 certification. Requires the opt-in
# raylib context hook (patches/raylib-gx-gl30-context.patch applied + rebuild)
# and a Mesa GLX vendor; fails loudly with the recipe when either is missing.
gl-legacy-native-check: all
	@echo "== [gX CI] native GL 3.x certification =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gl_legacy_native_check.py

#ai: finite-state model for the GFX freshness/reload/display transitions.
.PHONY: gfx-state-machine-check
gfx-state-machine-check:
	@echo "== [gX CI] GFX state machines =="
	python3 scripts/gfx_state_machine_check.py

#ai: GX-I111 — core GFX candidate reload keeps the last-good standard program.
.PHONY: gfx-shader-reload-check
gfx-shader-reload-check: all
	@echo "== [gX CI] core GFX shader reload transaction =="
	python3 scripts/gfx_shader_reload_check.py

#ai: GX-I111 — candidate reload keeps the last-good raymarch program.
.PHONY: raymarch-reload-check
raymarch-reload-check: all
	@echo "== [gX CI] raymarch reload transaction =="
	python3 scripts/raymarch_reload_check.py

#ai: display-free image statistics module and known-answer controls.
.PHONY: image-stats-check
image-stats-check:
	@echo "== [gX CI] image statistics =="
	python3 -m unittest discover -s scripts -p test_image_stats.py

#ai: P2/oracle — first CPU/raster primary surface-detail comparator.
.PHONY: oracle-surface-detail-check
oracle-surface-detail-check: all
	@echo "== [gX CI] oracle surface detail =="
	python3 -m unittest discover -s scripts -p test_oracle_surface_detail_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name oracle_surface_detail -- python3 scripts/oracle_surface_detail_check.py

#opencode: opt-in Paper 1 M1 cosine-hemisphere/direct-light transport oracle.
#   Uses the deterministic reflectrow roughness ladder; not part of make check.
oracle-path-check: all
	@echo "== [gX CI] Paper 1 M1 path oracle =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/oracle_path_check.py

#opencode: opt-in Paper 1 M2 CPU two-bounce reference transport gate.
#   This is offline and does not require DISPLAY or a renderer build.
oracle-bounce-check:
	@echo "== [gX CI] Paper 1 M2 CPU bounce oracle =="
	python3 scripts/oracle_bounce_check.py

#opencode: opt-in Paper 1 M2/M3/M4 raster/CPU linear-HDR parity gate. The
#   matte, direct-GGX, environment-bounce, and pre-tonemap fixtures are
#   isolated from production.
#ai: GX-I190 slice 2a — opt-in reflection source class + accepted SSR hit
#   record; mode 36 is a separately identified overwrite debug arm.
.PHONY: oracle-reflection-detail-check
oracle-reflection-detail-check: all
	@echo "== [gX CI] oracle reflection detail =="
	python3 -m unittest discover -s scripts -p test_oracle_reflection_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/oracle_reflection_detail_check.py

#ai: GX-I190 slice 2b — opt-in glass interface record against an analytic
#   sphere, with a rejected pre-glass copy arm that must produce no record.
.PHONY: oracle-glass-detail-check
oracle-glass-detail-check: all
	@echo "== [gX CI] oracle glass detail =="
	python3 -m unittest discover -s scripts -p test_oracle_glass_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/oracle_glass_detail_check.py

oracle-hdr-check: all
	@echo "== [gX CI] Paper 1 M2/M3/M4 raster HDR parity oracle =="
	python3 -m unittest discover -s scripts -p test_oracle_hdr_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/oracle_hdr_check.py

#opencode: opt-in Paper 1 M5 GL4.3 compute surface-bounce parity gate.
#   Requires a live GL4.3+ display; GL33 production contexts are rejected.
oracle-gpu-check: all
	@echo "== [gX CI] Paper 1 M5 GPU surface-bounce parity oracle =="
	python3 -m unittest discover -s scripts -p test_oracle_hdr_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/oracle_gpu_check.py

#opencode: opt-in Paper 1 M6 GL4.3 two-secondary parity gate.
#   Requires a live GL4.3+ display; M5 one-secondary parity must pass first.
oracle-gpu-multibounce-check: all
	@echo "== [gX CI] Paper 1 M6 GPU two-secondary parity oracle =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/oracle_gpu_multibounce_check.py

#opencode: opt-in Paper 1 M8 GL4.3 perfect-reflection parity gate.
#   Requires a live GL4.3+ display; M5/M6 transport remains unchanged.
oracle-gpu-reflection-check: all
	@echo "== [gX CI] Paper 1 M8 GPU reflection parity oracle =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/oracle_gpu_reflection_check.py

#ai: GX-I167 — CPU/GPU parity for the standalone perfect-mirror reference.
oracle-gpu-reference-check: all
	@echo "== [gX CI] oracle GPU reference parity =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/oracle_gpu_reference_check.py

#ai: GX-I167 — perfect-mirror reference for a loaded GFX preset. This is an
#   oracle target outside gates.toml because it needs a live GL4.3 context.
oracle-preset-reference-check: all
	@echo "== [gX CI] oracle preset reflection reference =="
	python3 -m unittest discover -s scripts -p test_oracle_preset_reference_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name oracle_preset_reference -- python3 scripts/oracle_preset_reference.py

#ai: SSR full/half/quarter resolution visual budget + full-res determinism.
.PHONY: ssr-resolution-check
ssr-resolution-check: all
	#ai: the gate writes its capture evidence under the harness scratch dir.
	DISPLAY=$${DISPLAY:-:1} python3 scripts/ssr_resolution_check.py

#ai: source lineage/citation audit; set GX_LINEAGE_ARCHIVE for the private tree.
.PHONY: lineage-audit
lineage-audit:
	python3 scripts/source_lineage_audit.py \
	  $${GX_LINEAGE_ARCHIVE:+--archive $$GX_LINEAGE_ARCHIVE} \
	  --compare external/raylib/src --strict

#ai: committed compressed sidecars — image budget + storage gate.
.PHONY: texture-assets-check
texture-assets-check: all
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name texture_assets -- python3 scripts/texture_assets_check.py

#ai: E6 compressed texture sidecars — encode, probe and PSNR/VRAM gate.
.PHONY: texture-compression-check
texture-compression-check: all
	DISPLAY=$${DISPLAY:-:1} python3 scripts/texture_compression_check.py

#ai: opt-in 4.3 layered point shadows — exact image + activation log.
.PHONY: layered-shadows-check
layered-shadows-check: all
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_layered_shadows_check.py

#ai: optional render-target diet: image budget + measured VRAM reduction.
.PHONY: gfx-rt-diet-check
gfx-rt-diet-check: all
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_rt_diet_check.py

#opencode: static GL/RHI state audit; --strict is intentionally opt-in until
#   legacy terrain raw-state paths are migrated to the RHI.
gl-audit:
	python3 scripts/gl_state_audit.py

#ai: compiler capability probes + the alias type contract (see docs/static_analysis.md).
.PHONY: compiler-check
compiler-check: all
	python3 scripts/compiler_feature_check.py

#ai: opt-in optimized hardening build + ELF mitigation inspection.
#   RelWithDebInfo keeps GX_LEAN_RELEASE off so --test-only runs the real
#   unit suite while GX_HARDEN still applies the optimized ELF protections.
.PHONY: hardening-check
hardening-check:
	cmake -B build/harden -DCMAKE_BUILD_TYPE=RelWithDebInfo -DGX_HARDEN=ON -DCMAKE_EXPORT_COMPILE_COMMANDS=ON .
	cmake --build build/harden -j"$$(nproc)"
	python3 scripts/hardening_check.py --binary build/harden/gX_build --compile-db build/harden/compile_commands.json --cache build/harden/CMakeCache.txt --test

#ai: Clang build/type-contract/smoke lane; GCC stays the release reference.
.PHONY: clang-check
clang-check:
	cmake -B build/clang -DCMAKE_BUILD_TYPE=Debug -DGX_HARDEN=OFF -DCMAKE_C_COMPILER=clang -DCMAKE_CXX_COMPILER=clang++ -DGX_COMPUTE=OFF .
	cmake --build build/clang -j"$$(nproc)"
	python3 scripts/compiler_feature_check.py --report build/clang/generated/compiler_features.txt
# [ai: idea=GX-I272] require real-suite output and per-run scratch logs.
	@status=0; mkdir -p "$${GX_SCRATCH:-/tmp/opencode}"; \
	  log=$$(mktemp "$${GX_SCRATCH:-/tmp/opencode}/gx_test_only_clang_XXXXXX.log") || exit 1; \
	  ./build/clang/gX_build --test-only > "$$log" 2>&1 || status=$$?; \
	  cat "$$log"; \
	  if python3 scripts/unit_result.py --status "$$status" --log "$$log" --label "clang unit tests"; then rm -f "$$log"; else echo "UNIT_RESULT: log retained at $$log"; exit 1; fi

#ai: libclang AST type audit; tooling tier (clang bindings required).
.PHONY: type-audit-check
type-audit-check:
	cmake -B build/lint -DCMAKE_BUILD_TYPE=Debug -DCMAKE_EXPORT_COMPILE_COMMANDS=ON . >/dev/null
	python3 scripts/type_audit.py --strict

#ai: GX-I069 lexical symbol census — deterministic inventory, public API
#   baseline and changed-file deltas. No engine build or GPU.
.PHONY: symbol-census-check symbol-census-update-baseline
symbol-census-check:
	@echo "== [gX CI] codebase symbol census =="
	python3 -m unittest discover -s scripts -p test_symbol_census.py
	python3 scripts/symbol_census.py --check --baseline scripts/fixtures/symbol_census_baseline.json --format markdown --out-dir /tmp/opencode/symbol_census

symbol-census-update-baseline:
	python3 scripts/symbol_census.py --update-baseline scripts/fixtures/symbol_census_baseline.json

#ai: GX-I071 certificate classes — reserved ladder, scoped gate coverage and
#   immutable CERTIFIED / NOT CERTIFIED artifacts. No gate logic is duplicated.
.PHONY: certify certify-check
certify-check:
	@echo "== [gX CI] certificate classes =="
	python3 -m unittest discover -s scripts -p test_certify.py
	python3 -m unittest discover -s scripts -p test_gate_capabilities.py
	python3 -m unittest discover -s scripts -p test_evidence_capture.py
	python3 scripts/certify.py --check

certify:
	@test -n "$(CLASS)" || (echo "certify: CLASS=... required" >&2; exit 2)
	python3 scripts/certify.py --class "$(CLASS)" $${AUDIT_JSON:+--audit-json "$$AUDIT_JSON"} $${EVIDENCE_JSON:+--evidence-json "$$EVIDENCE_JSON"}

#ai: GX-I211 owner walk v1 — private generated forms and display-free checks.
#   These are on-demand owner tools: never prerequisites of all/check*/certify.
.PHONY: dogfood-new dogfood-check dogfood-test dogfood-matrix dogfood-feedback dogfood-report
dogfood-new:
	@test -n "$(SESSION)" || (echo "dogfood-new: SESSION=S1..S5 required" >&2; exit 2)
	@test -n "$(OWNER)" || (echo "dogfood-new: OWNER=alias required" >&2; exit 2)
	@test -n "$(ROLE)" || (echo "dogfood-new: ROLE=owner|ai-proxy|observer required" >&2; exit 2)
	python3 scripts/dogfood.py new --session "$(SESSION)" --owner "$(OWNER)" --role "$(ROLE)" $(if $(AREA),--area "$(AREA)") $(if $(CAMPAIGN),--campaign "$(CAMPAIGN)") $(if $(OUT),--out "$(OUT)") $(if $(INTERACTIVE),--interactive)

dogfood-check:
	@if [ -n "$(FORM)" ] && [ -n "$(DOGFOOD_DIR)" ]; then \
	  echo "dogfood-check: use FORM=... or DOGFOOD_DIR=..., not both" >&2; \
	  exit 2; \
	fi
	@if [ -z "$(FORM)" ] && [ -z "$(DOGFOOD_DIR)" ]; then \
	  echo "dogfood-check: FORM=... or DOGFOOD_DIR=... required" >&2; \
	  exit 2; \
	fi
	@if [ -n "$(FORM)" ]; then \
	  python3 scripts/dogfood.py validate --require-pass "$(FORM)"; \
	else \
	  python3 scripts/dogfood.py summary --dir "$(DOGFOOD_DIR)" \
	    $(if $(OWNER),--owner "$(OWNER)") --require-ready; \
	fi

dogfood-test:
	env -u DISPLAY -u WAYLAND_DISPLAY python3 -B -m unittest discover -s scripts -p test_dogfood.py

dogfood-matrix:
	python3 scripts/dogfood.py matrix --check-doc

dogfood-feedback:
	@test -n "$(SESSION)" || (echo "dogfood-feedback: SESSION=S1..S5 required" >&2; exit 2)
	@test -n "$(OWNER)" || (echo "dogfood-feedback: OWNER=alias required" >&2; exit 2)
	python3 scripts/dogfood.py feedback new --session "$(SESSION)" --owner "$(OWNER)" --role "$(if $(ROLE),$(ROLE),owner)" $(if $(CAMPAIGN),--campaign "$(CAMPAIGN)") $(if $(OUT),--out "$(OUT)")

dogfood-report:
	@test -n "$(DOGFOOD_DIR)" || (echo "dogfood-report: DOGFOOD_DIR=... required" >&2; exit 2)
	python3 scripts/dogfood.py report --dir "$(DOGFOOD_DIR)" $(if $(OWNER),--owner "$(OWNER)") $(if $(REVIEW),--review "$(REVIEW)") $(if $(OUT),--out "$(OUT)") $(if $(FORCE),--force)

#ai: GX-I070 curated tool metadata, purpose/owner/docs and generated index.
.PHONY: tools-check
tools-check:
	@echo "== [gX CI] tool registry =="
	python3 -m unittest discover -s scripts -p test_tool_index.py
	python3 scripts/tool_index.py --check

#ai: GX-I123 report-only generated-file budget; no deletion.
.PHONY: disk-check ssd-wear-check
ssd-wear-check:
	python3 scripts/test_ssd_wear_contract.py
	python3 -m unittest discover -s scripts -p test_audit_cache.py
	python3 -m unittest discover -s scripts -p test_audit_common.py
	python3 -m unittest discover -s scripts -p test_disk_report.py
	python3 -m unittest discover -s scripts -p test_gate_scratch.py

disk-check:
	@echo "== [gX tooling] generated-file disk budget =="
	python3 scripts/disk_report.py

#ai: clang-tidy diff gate; tooling tier (clang-tidy + clang-tidy-diff required).
.PHONY: lint-check
lint-check:
	python3 scripts/lint_check.py

#ai: ASan+UBSan headless suite; opt-in runtime, separate build tree.
.PHONY: sanitize-check
sanitize-check:
	cmake -B build/sanitize -DCMAKE_BUILD_TYPE=Debug -DGX_SANITIZE=ON .
	cmake --build build/sanitize -j$$(nproc)
	#ai: exercise the actual mesh wrapper and native destructor with ASan/UBSan.
	GX_MESH_UPLOAD_SANITIZE=1 python3 scripts/test_raylib_mesh_upload.py
	#ai: generated-model owner and allocation-failure rollback under LSan.
	python3 scripts/test_generated_model_lifecycle.py
# [ai: idea=GX-I272] require real-suite output and per-run scratch logs.
	@status=0; mkdir -p "$${GX_SCRATCH:-/tmp/opencode}"; \
	  log=$$(mktemp "$${GX_SCRATCH:-/tmp/opencode}/gx_test_only_sanitize_XXXXXX.log") || exit 1; \
	  ASAN_OPTIONS=detect_leaks=0:abort_on_error=1 UBSAN_OPTIONS=halt_on_error=1 ./build/sanitize/gX_build --test-only > "$$log" 2>&1 || status=$$?; \
	  cat "$$log"; \
	  if python3 scripts/unit_result.py --status "$$status" --log "$$log" --label "sanitize unit tests"; then rm -f "$$log"; else echo "UNIT_RESULT: log retained at $$log"; exit 1; fi

#ai: ThreadSanitizer headless suite; separate build tree.
.PHONY: tsan-check
tsan-check:
	cmake -B build/tsan -DCMAKE_BUILD_TYPE=Debug -DGX_TSAN=ON .
	cmake --build build/tsan -j$$(nproc)
# [ai: idea=GX-I272] require real-suite output and per-run scratch logs.
	@status=0; mkdir -p "$${GX_SCRATCH:-/tmp/opencode}"; \
	  log=$$(mktemp "$${GX_SCRATCH:-/tmp/opencode}/gx_test_only_tsan_XXXXXX.log") || exit 1; \
	  TSAN_OPTIONS=halt_on_error=1:second_deadlock_stack=1 ./build/tsan/gX_build --test-only > "$$log" 2>&1 || status=$$?; \
	  cat "$$log"; \
	  if python3 scripts/unit_result.py --status "$$status" --log "$$log" --label "tsan unit tests"; then rm -f "$$log"; else echo "UNIT_RESULT: log retained at $$log"; exit 1; fi

# [ai: idea=GX-I272] aggregate opt-in hardened evidence lane (no display/GPU requirement).
.PHONY: check-hardened
check-hardened:
	python3 scripts/hardened_lane.py --run

#ai: libFuzzer + ASan JSON parser smoke (time-boxed, tooling only).
.PHONY: fuzz-json
fuzz-json:
	python3 scripts/fuzz_json.py --seconds 60

#ai: cppcheck project audit (errors block; 0-error baseline).
.PHONY: cppcheck-check
cppcheck-check:
	python3 scripts/cppcheck_check.py --strict

#ai: tracked-file credential/private-path scan (quick, no external tool).
.PHONY: secret-scan
secret-scan:
	python3 scripts/secret_scan.py

#ai: SPDX 2.3 SBOM — write or check the committed document.
.PHONY: sbom sbom-check
sbom:
	python3 scripts/sbom.py --write
sbom-check:
	python3 scripts/sbom.py --check

#ai: two clean Release builds from the same commit must match byte-for-byte.
.PHONY: reproducible-check
reproducible-check:
	python3 scripts/reproducible_build_check.py

#ai: deterministic source archive + sha256 sidecar; owner adds --sign.
.PHONY: release-archive-check
release-archive-check:
	python3 scripts/release_archive.py --check --allow-dirty

#ai: Release payload attribution (bloaty sections; run make lean first).
.PHONY: size-report
size-report:
	@test -x build/release/gX_build || (echo "size-report: run 'make lean' first"; exit 1)
	bloaty -d sections build/release/gX_build

#ai: CPU counter snapshot for the headless suite (perf stat; advisory).
.PHONY: perf-stat
perf-stat:
	perf stat -e task-clock,cycles,instructions,branches,branch-misses,cache-misses ./build/gX_build --test-only

#ai: gcov coverage suite + line summary; separate build tree.
.PHONY: coverage-check
coverage-check:
	cmake -B build/coverage -DCMAKE_BUILD_TYPE=Debug -DGX_COVERAGE=ON -DCMAKE_EXPORT_COMPILE_COMMANDS=ON .
	cmake --build build/coverage -j$$(nproc)
	./build/coverage/gX_build --test-only
	python3 scripts/coverage_report.py build/coverage
	@if command -v gcovr >/dev/null 2>&1; then \
	  gcovr --root . --filter 'src/' --exclude 'src/tools/imgui/' --exclude 'src/external/' \
	    --html-details build/coverage/coverage.html build/coverage; \
	fi

#ai: advisory GFX audit for texture, uniform, and skinning integration contracts.
.PHONY: gfx-obvious-audit
gfx-obvious-audit:
	python3 -m unittest discover -s scripts -p test_gfx_obvious_audit.py
	python3 scripts/gfx_obvious_audit.py

#opencode: layout gate — auto-seat CPU verdict + scene capture triptych.
#   Requires a live GPU display (DISPLAY=:1); NOT part of headless check.
layout-check: all
	@echo "== [gX CI] layout gate (auto-seat + captures) =="
	DISPLAY=$${DISPLAY:-:1} python3 scripts/layout_check.py

#opencode: Release build lives under build/ per repo policy (was build-release).
lean:
	cmake -B build/release . -DCMAKE_BUILD_TYPE=Release \
		-DGX_ENABLE_RENDERER=ON -DGX_ENABLE_SCENE=ON -DGX_COMPUTE=OFF \
		-DGX_GLES=OFF -DGX_SANITIZE=OFF -DGX_TSAN=OFF -DGX_COVERAGE=OFF \
		-DGX_HARDEN=OFF -DGX_USE_ANGELSCRIPT=OFF
	cmake --build build/release -j$$(nproc)
	bash scripts/lean_gate.sh build/release/gX_build

#ai: repeatable section/symbol attribution for a built Release payload.
#ai: GX-I203 — report-only lean bump advice; never edits caps or baseline.
.PHONY: lean-bump-advice
lean-bump-advice: release
	python3 -m unittest discover -s scripts -p test_lean_bump_advice.py
	python3 scripts/lean_bump_advice.py --binary build/release/gX_build --tier "$${TIER:-unknown}" --change "$${CHANGE:-the current change}" --semantic

#ai: GX-I204 — report-only profile/capability inventory and Default identity.
.PHONY: lean-profile-check
lean-profile-check:
	@echo "== [gX CI] lean profile identity =="
	python3 -m unittest discover -s scripts -p test_lean_profile_check.py
	python3 scripts/lean_profile_check.py --profile default

#ai: GX-I204 — explicit Core profile build; payload report only, no sub-cap.
.PHONY: core
core:
	cmake -B build/core . -DCMAKE_BUILD_TYPE=Release -DGX_PROFILE=core \
		-DGX_ENABLE_RENDERER=ON -DGX_ENABLE_SCENE=ON -DGX_COMPUTE=OFF \
		-DGX_GLES=OFF -DGX_SANITIZE=OFF -DGX_TSAN=OFF -DGX_COVERAGE=OFF \
		-DGX_HARDEN=OFF -DGX_USE_ANGELSCRIPT=OFF
	cmake --build build/core -j$$(nproc)
	python3 scripts/lean_profile_check.py --profile core --build-dir build/core
	bash scripts/lean_gate.sh build/core/gX_build --json

#ai: GX-I204 — Core guard pilot: presenter absent, family rejected, --gfx boots.
.PHONY: core-guard-check
core-guard-check:
	@echo "== [gX CI] Core profile guard =="
	python3 -m unittest discover -s scripts -p test_core_guard_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/core_guard_check.py

.PHONY: payload-audit payload-audit-semantic
payload-audit: release
	python3 -m unittest discover -s scripts -p test_payload_audit.py
	python3 scripts/payload_audit.py --binary build/release/gX_build

payload-audit-semantic: release
	python3 -m unittest discover -s scripts -p test_payload_audit.py
	python3 scripts/payload_audit.py --binary build/release/gX_build --semantic

#ai: GX-I188 — six named guard contracts for proof IMPORTANCE entries.
.PHONY: proof-guards-check
proof-guards-check:
	python3 -m unittest discover -s scripts -p test_window_resize_contract.py
	python3 -m unittest discover -s scripts -p test_gfx_camera_render_contract.py
	python3 -m unittest discover -s scripts -p test_gfx_preset_overwrite_contract.py
	python3 -m unittest discover -s scripts -p test_gfx_light_shadow_slots_contract.py
	python3 -m unittest discover -s scripts -p test_gfx_light_attenuation_contract.py
	python3 -m unittest discover -s scripts -p test_water_height_contract.py

#opencode: math pass — the numeric sibling of the proofs: the engine's
#   gxmath corpus (GX_MATH_DUMP=1) is recomputed by scripts/math_pass.py
#   with an independent SymPy oracle. Blocking in check.
math-check: all
	@echo "== [gX CI] math pass (gxmath corpus vs SymPy oracle) =="
	#ai: pin color quantization order and basic unit formulas to the Lean models.
	python3 -m unittest discover -s scripts -p test_color_units_contract.py
	#ai: preserve sky-frame signs, observer parameters and the native handedness convention.
	python3 -m unittest discover -s scripts -p test_sky_contract.py
	#ai: pin cylindrical/spherical axis order and polar-inclination semantics.
	python3 -m unittest discover -s scripts -p test_coordinates_contract.py
	#ai: GX-I188 — signed-zero/pole canonicalization and acos/asinf clamps.
	python3 -m unittest discover -s scripts -p test_coordinates_pole_native.py
	#ai: Simpson source guards and bounded native cubic/edge-branch probes.
	python3 -m unittest discover -s scripts -p 'test_simpson_*.py'
	#ai: quaternion/vector/matrix convention witnesses and bounded native rotation probes.
	python3 -m unittest discover -s scripts -p 'test_quaternion_rotation_*.py'
	#ai: GX-I188 pin multiply/transpose/translate order and the raw upload flag.
	python3 -m unittest discover -s scripts -p test_matrix_correspondence_contract.py
	#ai: P1-12 narrow NormalMatrix credit and pin the inverse-transpose path.
	python3 -m unittest discover -s scripts -p test_normal_matrix_contract.py
	#ai: GX-I188 — degenerate calculus strides, vector epsilon and FFT size bounds.
	python3 -m unittest discover -s scripts -p test_math_boundary_contract.py
	python3 -m unittest discover -s scripts -p test_math_boundary_native.py
	#ai: GX-I115 M1 — forced FFT fallback, shifted complex impulse and signed sine.
	python3 -m unittest discover -s scripts -p test_fourier_fallback_native.py
	python3 -m unittest discover -s scripts -p test_math_pass.py
	python3 scripts/math_pass.py
	python3 -m unittest discover -s scripts -p test_math_random_check.py
	python3 scripts/math_random_check.py
	python3 -m unittest discover -s scripts -p test_math_property_check.py
	python3 scripts/math_property_check.py

#ai: P2 — rejected SSGI chains must not publish a final alias.
.PHONY: ssgi-acceptance-check
ssgi-acceptance-check: all
	@echo "== [gX CI] SSGI final acceptance =="
	python3 -m unittest discover -s scripts -p test_ssgi_final_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/ssgi_acceptance_check.py

#ai: P2 — contact map accepts only the previous frame's accepted production.
.PHONY: contact-freshness-check
contact-freshness-check: all
	@echo "== [gX CI] contact map freshness =="
	python3 -m unittest discover -s scripts -p test_contact_freshness_contract.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py --name contact_freshness -- python3 scripts/contact_freshness_check.py

#ai: P1-12 — inverse-transpose normal path witness and narrowed guard credit.
.PHONY: normal-matrix-check
normal-matrix-check: all
	@echo "== [gX CI] normal matrix inverse-transpose =="
	python3 -m unittest discover -s scripts -p test_normal_matrix_contract.py
	python3 scripts/normal_matrix_check.py

#ai: GX-I188 — live audio ring/filter contract; external proof models stay stale.
.PHONY: audio-synth-contract-check
audio-synth-contract-check:
	@echo "== [gX CI] audio synth ring/filter contract =="
	python3 -m unittest discover -s scripts -p test_audio_synth_contract.py

#ai: seeded randomized differential probes across algebraic, SDF, physics and conversion families.
.PHONY: math-random-check
math-random-check: all
	@echo "== [gX CI] randomized math differential =="
	python3 -m unittest discover -s scripts -p test_math_random_check.py
	python3 scripts/math_random_check.py

#ai: invariant identities over the seeded dump, independent of the formula oracle.
.PHONY: math-property-check
math-property-check: all
	@echo "== [gX CI] math invariant check =="
	python3 -m unittest discover -s scripts -p test_math_property_check.py
	python3 scripts/math_property_check.py

#ai: opt-in high-count soak; admission keeps the 64-probe default.
.PHONY: math-soak-check
math-soak-check: all
	@echo "== [gX CI] math soak ($(MATH_SOAK_PROBES) probes/family) =="
	python3 -m unittest discover -s scripts -p test_math_random_check.py
	python3 scripts/math_random_check.py --probes $(MATH_SOAK_PROBES)
	python3 scripts/math_property_check.py --probes $(MATH_SOAK_PROBES)

#ai: opt-in gate self-test; disposable copy + single-line mutations must turn math gates red.
.PHONY: math-mutation-check
math-mutation-check:
	python3 scripts/math_mutation_check.py

#ai: headless native fixtures vs exact residual/reprojection oracle; GPU accuracy remains outside this gate.
.PHONY: reprojection-residual-check
reprojection-residual-check: all
	python3 -m unittest discover -s scripts -p test_reprojection_residual_check.py
	python3 scripts/reprojection_residual_check.py

#ai: native perspective near/mid/far fixtures; not a GPU texture quantization certificate.
.PHONY: depth-input-check
depth-input-check: all
	python3 -m unittest discover -s scripts -p test_depth_input_check.py
	python3 scripts/depth_input_check.py

#ai: exact planar theory plus native IEEE witnesses, not a universal GPU guarantee.
.PHONY: planar-geometry-check
planar-geometry-check: all
	python3 -m unittest discover -s scripts -p test_planar_geometry_check.py
	python3 scripts/planar_geometry_check.py

#ai: conditional reflected-camera frame checks; do not imply an unconditional culling change.
.PHONY: reflection-handedness-check
reflection-handedness-check: all
	python3 -m unittest discover -s scripts -p test_reflection_handedness_check.py
	python3 scripts/reflection_handedness_check.py

#ai: exact near-plane theory/native projection witnesses; not a replacement GPU clipper.
.PHONY: projection-clipping-check
projection-clipping-check: all
	python3 -m unittest discover -s scripts -p test_projection_clipping_check.py
	python3 scripts/projection_clipping_check.py

#ai: native six-face capture and reference tap rerouting witnesses.
.PHONY: cubemap-geometry-check
cubemap-geometry-check: all
	python3 -m unittest discover -s scripts -p test_cubemap_geometry_check.py
	python3 scripts/cubemap_geometry_check.py

#ai: scalar native witnesses; texture/GPU precision remains an explicit obligation.
.PHONY: point-shadow-depth-check
point-shadow-depth-check: all
	python3 -m unittest discover -s scripts -p test_point_shadow_depth_check.py
	python3 scripts/point_shadow_depth_check.py

#ai: native/reference fixtures do not GPU cascade coverage.
.PHONY: csm-contract-check
csm-contract-check: all
	python3 -m unittest discover -s scripts -p test_csm_contract_check.py
	python3 scripts/csm_contract_check.py

#ai: shader-visible flat-slab artifact regression; separate GPU gate, not headless admission.
.PHONY: gtao-stripe-check
gtao-stripe-check: all
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gtao_stripe_check.py

#ai: partial-orbit GTAO temporal freshness gate on the gX-owned reflectrow proxy.
.PHONY: gtao-orbit-check
gtao-orbit-check: all
	python3 -m unittest discover -s scripts -p test_gtao_orbit_check.py
	python3 -m unittest discover -s scripts -p test_gtao_contract_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gtao_orbit_check.py

#ai: headless native reconstruction and scalar/source correspondence guards.
.PHONY: gtao-contract-check
gtao-contract-check: all
	python3 -m unittest discover -s scripts -p test_gtao_contract_check.py
	python3 scripts/gtao_contract_check.py

#ai: scalar/native checks admitted; isolated stripe/bounce GPU gate remains separate.
.PHONY: ssgi-contract-check ssgi-stripe-check
ssgi-contract-check: all
	python3 -m unittest discover -s scripts -p test_ssgi_contract_check.py
	python3 scripts/ssgi_contract_check.py
ssgi-stripe-check: all
	DISPLAY=$${DISPLAY:-:1} python3 scripts/ssgi_stripe_check.py

#ai: source-extracted dimension policies; exact counterexamples are not GPU certification.
.PHONY: postprocess-contract-check
postprocess-contract-check:
	python3 -m unittest discover -s scripts -p test_postprocess_contract_check.py
	python3 scripts/postprocess_contract_check.py

#ai: Debug opt-in writer/UI fixtures with explicit report submissions.
.PHONY: gfx-bug-report-check
gfx-bug-report-check: all
	python3 -m unittest discover -s scripts -p test_bug_status.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_bug_report_check.py

#ai: empirical live-allocation probes; no production format changes.
.PHONY: gpu-depth-precision-check
gpu-depth-precision-check: all
	python3 -m unittest discover -s scripts -p test_gfx_depth_precision_check.py
	DISPLAY=$${DISPLAY:-:1} python3 scripts/gfx_depth_precision_check.py

#opencode: proofs gate — Lean specs in ../proofs (core-only, no Mathlib).
#   Blocking in check. Distinct from `lean` (binary-size gate) on purpose.
proofs:
	@if [ ! -d ../proofs ]; then \
	  echo "proofs: not included in the public source beta (maintained separately)." >&2; \
	  exit 1; \
	fi
	command -v lake >/dev/null || (echo "proofs: 'lake' not found (install elan + Lean 4.27.0)" >&2 && exit 1)
	python3 -m unittest discover -s scripts -p test_proof_pin_check.py
	python3 scripts/proof_pin_check.py
	cd ../proofs && timeout 600 lake build GxProofs
	#ai: keep the generated proof catalog in sync with the source modules.
	python3 -m unittest discover -s scripts -p test_proof_inventory.py
	python3 scripts/proof_inventory.py --check
	#ai: GX-I188 validate source/guard/gate pointers and report known gaps.
	python3 -m unittest discover -s scripts -p test_proof_guard_check.py
	python3 scripts/proof_guard_check.py --check
	#ai: proof-certificate gate selection/verdict/hash controls.
	python3 -m unittest discover -s scripts -p test_proof_certify.py
	#ai: source-drift guards for kernel/RHI/temporal contracts.
	python3 -m unittest discover -s scripts -p test_proof_source_contract.py
	#ai: reject orphaned modules and compiler-trust/placeholder axioms in the blocking tier.
	python3 -m unittest discover -s scripts -p test_proof_audit.py
	#ai: source-ground reflection freshness/resource/missing-mask branch contracts.
	python3 -m unittest discover -s scripts -p test_reflection_contract.py
	#ai: pin the selected SSR auxiliary-route clauses used by the coverage proofs.
	python3 -m unittest discover -s scripts -p test_ssr_coverage_contract.py
	$(MAKE) -s proof-guards-check
	python3 scripts/proof_audit.py --no-build $(if $(PROOF_EVIDENCE),--evidence $(PROOF_EVIDENCE),)

#ai: regenerate or check the generated proof catalog.
.PHONY: proof-inventory proof-inventory-check
proof-inventory:
	python3 scripts/proof_inventory.py
proof-inventory-check:
	python3 scripts/proof_inventory.py --check

#ai: proof-certificate artifact; catalog/kernel/guarded tiers, not an admission gate.
PROOF_CERT_TIER ?= kernel
.PHONY: proof-certify
proof-certify:
	python3 scripts/proof_certify.py --tier $(PROOF_CERT_TIER)

#opencode: proofs-full — Mathlib tiers (GxProofsGfx + GxMath,
#   incl. salvaged gameX specs). Opt-in, never in check: without
#   Users only pay for the cache when explicitly requesting this gate.
#ai: an explicitly requested proof gate must not report a successful skip.
proofs-full:
	@if [ ! -d ../proofs ]; then \
	  echo "proofs-full: not included in the public source beta (maintained separately)." >&2; \
	  exit 1; \
	fi
	command -v lake >/dev/null || (echo "proofs-full: 'lake' not found (install elan + Lean 4.27.0)" >&2 && exit 1)
	python3 -m unittest discover -s scripts -p test_proof_pin_check.py
	python3 scripts/proof_pin_check.py
	if [ ! -d ../proofs/.lake/packages/mathlib ]; then \
	  echo "proofs-full: failed (no Mathlib cache; run 'lake update' in proofs/)" >&2; exit 1; \
	else \
	  cd ../proofs && lake build GxProofs GxProofsGfx GxMath && \
	    python3 scripts/proof_audit.py --full --no-build $(if $(PROOF_EVIDENCE),--evidence $(PROOF_EVIDENCE),); \
	fi
	#ai: keep the generated proof catalog in sync with the source modules.
	python3 scripts/proof_inventory.py --check
	#ai: pin the source-grounded cofactor contract without a SymPy dependency in the proof gate.
	python3 -m unittest discover -s scripts -p test_inverse_contract.py
	#ai: GX-I188 pin the matrix operations the inverse checker does not cover.
	python3 -m unittest discover -s scripts -p test_matrix_correspondence_contract.py
	#ai: source-drift witnesses for channel truncation and exact-real unit conversions.
	python3 -m unittest discover -s scripts -p test_color_units_contract.py
	#ai: source-drift witnesses for the Cartesian sky-frame proof model.
	python3 -m unittest discover -s scripts -p test_sky_contract.py
	#ai: source-drift witnesses for branch-aware cylindrical/spherical coordinates.
	python3 -m unittest discover -s scripts -p test_coordinates_contract.py
	#ai: source-drift witnesses for exact-real Simpson endpoint and parity contracts.
	python3 -m unittest discover -s scripts -p test_simpson_contract.py
	#ai: pin the exact quaternion rotation and matrix-transform convention.
	python3 -m unittest discover -s scripts -p test_quaternion_rotation_contract.py
	$(MAKE) -s proof-guards-check

release:
	$(MAKE) BUILD_TYPE=Release all

clean:
	rm -rf build
