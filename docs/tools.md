# gX tools

<!-- //ai: generated from tools.toml by scripts/tool_index.py; do not edit by hand. -->

Curated purpose, ownership and documentation index. Gate commands, tiers
and inputs stay in `gates.toml`.

| Tool | Kind | Purpose | Entry point | Gate | Status | Owner | Docs | Ideas |
|---|---|---|---|---|---|---|---|---|
| `audit-summary` | runner | Run the curated gate set and report one pass/skip/block table with corrupt-cache recovery | `scripts/audit_summary.py` | - | stable | tooling | [gate_memory.md](gate_memory.md) | GX-I280 |
| `balanced-reflection` | gate | Check opt-in balanced reflection mixing against the legacy default | `scripts/balanced_reflection_check.py` | - | ad-hoc | renderer | [reflection_pack.md](reflection_pack.md) | GX-I169 |
| `certify` | evidence | Resolve certificate classes and issue CERTIFIED / NOT CERTIFIED artifacts with strict receipt/evidence checks | `scripts/certify.py` | certify-check | experimental | tooling | [certification.md](certification.md) | GX-I071, GX-I277 |
| `change-impact` | analysis | Validate change_impact.toml and advise paired updates for changed paths | `scripts/change_impact.py` | - | experimental | tooling | [change_impact_index.md](change_impact_index.md), [check_pipeline.md](check_pipeline.md) | GX-I270 |
| `code-lookup` | analysis | Search gate/script/target aliases, hooks, fixtures and qualified source paths | `scripts/code_lookup.py` | - | experimental | tooling | [code_lookup_index.md](code_lookup_index.md), [hook_inventory.md](hook_inventory.md) | GX-I269 |
| `comment-audit` | gate | Parse comment attribution tags, classify unmarked/body comments and gate private material | `scripts/comment_audit.py` | comment-audit | experimental | tooling | [comment_attribution.md](comment_attribution.md) | GX-I121 |
| `compute-shader` | gate | Pin compute shader versions/workgroups/bindings, C dispatch/fallback and offline compile | `scripts/compute_shader_check.py` | compute-shader | experimental | renderer | [compute_shaders.md](compute_shaders.md) | GX-I121 |
| `disk-report` | analysis | Report scratch, build, shader-cache and rescue usage against budgets without deleting | `scripts/disk_report.py` | - | experimental | tooling | [disk_budget.md](disk_budget.md) | GX-I123 |
| `dogfood` | generator | Generate, validate and report private owner dogfood evidence | `scripts/dogfood.py` | - | experimental | tooling | [dogfooding.md](dogfooding.md) | GX-I211 |
| `evidence-capture` | evidence | Capture command exit status and hashed logs into an evidence bundle | `scripts/evidence_capture.py` | - | experimental | tooling | [certification.md](certification.md) | GX-I071 |
| `external-content` | analysis | Audit shared external-content path admission and run native boundary probes | `scripts/external_content_check.py` | - | experimental | tooling | [SECURITY.md](SECURITY.md), [presets.md](presets.md) | GX-I275 |
| `gate-capabilities` | analysis | Probe optional gate capabilities without installing dependencies | `scripts/gate_capabilities.py` | - | experimental | tooling | [gate_memory.md](gate_memory.md) | GX-I071 |
| `gate-importance` | analysis | Report advisory gate importance, relevance, plan/certificate/group/capability membership and receipt timings | `scripts/gate_importance.py` | - | experimental | tooling | [check_pipeline.md](check_pipeline.md) | GX-I281 |
| `gate-manifest` | runner | List, plan, run and explain gates from gates.toml | `scripts/gates.py` | - | stable | tooling | [gate_memory.md](gate_memory.md) | - |
| `gate-scratch` | runner | Run one gate against a per-run GX_SCRATCH and clean it on success | `scripts/gate_scratch.py` | - | experimental | tooling | [disk_budget.md](disk_budget.md) | GX-I123 |
| `gfx-feature-editor-map` | analysis | Map renderer features to GFX editor controls, schema keys and UI tiers | `scripts/gfx_feature_editor_map.py` | gfx-feature-editor-map | experimental | gui | [gfx_feature_editor_map.md](gfx_feature_editor_map.md), [ui_maturity.md](ui_maturity.md) | GX-I073 |
| `gfx-layout-analyzer` | analysis | Inventory GFX editor panels, controls, UX findings and Basic widget budgets | `scripts/gfx_layout_analyzer.py` | gfx-layout-analyzer | stable | gui | [gfx_editor_rework.md](gfx_editor_rework.md) | GX-I062 |
| `gfx-patchwork` | gate | Render a low-resolution variant matrix and tile cropped comparisons | `scripts/gfx_patchwork_check.py` | - | experimental | renderer | [graphics_patchwork.md](graphics_patchwork.md) | GX-I169 |
| `gfx-probe` | analysis | Headless image-analysis toolkit for composites, stats, A/B diffs and block matching | `scripts/gfx_probe.py` | - | ad-hoc | renderer | [graphics_patchwork.md](graphics_patchwork.md) | GX-I169 |
| `gfx-scene-audit` | analysis | Classify scene objects and report conservative overlap/reflection findings | `scripts/gfx_scene_audit.py` | gfx-scene-audit | stable | gui | [gfx_scene_audit.md](gfx_scene_audit.md) | GX-I064 |
| `gfx-ui-domains` | gate | Check Materials/Lights per-domain detail overrides and inheritance | `scripts/gfx_ui_domains_check.py` | gfx-ui-domains | experimental | gui | [ui_maturity.md](ui_maturity.md), [gfx_basic_mode.md](gfx_basic_mode.md) | GX-I074 |
| `gx-diagnose` | analysis | Produce, compare and draft PR notes from local-only anonymous diagnostic reports with strict unit-suite validation | `scripts/gx_diagnose.py` | gx-diagnose | experimental | tooling | [diagnostics.md](diagnostics.md) | GX-I120, GX-I279 |
| `hardened-lane` | analysis | Orchestrate opt-in compiler hardening, sanitizer, Clang and TSan evidence stages | `scripts/hardened_lane.py` | - | experimental | tooling | [static_analysis.md](static_analysis.md) | GX-I272 |
| `lint` | gate | Run the clang-tidy diff gate | `scripts/lint_check.py` | lint | stable | tooling | [static_analysis.md](static_analysis.md) | - |
| `material-debug` | gate | Capture exact resource/material selection in the opt-in albedo-map diagnostic | `scripts/material_debug_check.py` | - | ad-hoc | renderer | [materials_next.md](materials_next.md) | GX-I169 |
| `model-import` | generator | Convert external COLLADA sources offline for the GFX import path | `scripts/model_import.py` | model-import | stable | gui | [tooling_scope.md](tooling_scope.md) | - |
| `module-policy` | analysis | Audit native-module trust policy, explicit loader opt-in and clean package contents | `scripts/module_policy_check.py` | - | experimental | tooling | [dynamic_modules.md](dynamic_modules.md) | GX-I273 |
| `persistence-failure` | analysis | Compile and run atomic-write failure-injection probes for durable saves | `scripts/persistence_failure_check.py` | - | experimental | tooling | [release_hardening.md](release_hardening.md) | GX-I274 |
| `preset-external` | gate | Validate v1/v2 presets, external asset roots and path containment | `scripts/gfx_preset_external_check.py` | gfx-preset-external | stable | gui | [presets.md](presets.md) | GX-I066 |
| `proof-certify` | evidence | Record proof inventory, executed proof gates and reviewed gaps | `scripts/proof_certify.py` | - | stable | proofs | [lean_proofs.md](lean_proofs.md) | GX-I036 |
| `reflection-regions` | analysis | Check reflection tile-region sources, partition and coverage | `scripts/reflection_regions.py` | reflection-regions | experimental | renderer | [reflection_pack.md](reflection_pack.md) | GX-I065 |
| `release` | release | Dry-run-first release status, prepare, admit, package and owner handoff | `scripts/release.py` | - | stable | release | [publish_readiness.md](publish_readiness.md) | GX-I040 |
| `row-fft` | gate | Run the CPU row-FFT analog mode with shared chroma, capture, NumPy oracle and row KAT | `scripts/row_fft_check.py` | row-fft | experimental | renderer | [analog_row_fft.md](analog_row_fft.md) | GX-I122 |
| `row-fft-compute` | gate | Build the GL 4.3 compute row FFT and compare GPU output with the CPU oracle | `scripts/row_fft_compute_check.py` | row-fft-compute | experimental | renderer | [analog_row_fft.md](analog_row_fft.md), [compute_shaders.md](compute_shaders.md) | GX-I122 |
| `sbom` | gate | Generate and verify the SPDX software bill of materials | `scripts/sbom.py` | sbom | stable | security | [release_hardening.md](release_hardening.md) | - |
| `secret-scan` | gate | Scan tracked files for credentials and private material | `scripts/secret_scan.py` | secret-scan | stable | security | [release_hardening.md](release_hardening.md) | - |
| `shader-inventory` | analysis | Classify shader stage/version/includes/references and generate the checked inventory | `scripts/gen_shader_inventory.py` | shader-inventory | experimental | renderer | [gfx_shader_inventory.md](gfx_shader_inventory.md) | GX-I121 |
| `smooth-glb-normals` | generator | Average duplicated-position GLB normals without changing topology or UVs | `scripts/smooth_glb_normals.py` | - | experimental | renderer | [materials_next.md](materials_next.md) | GX-I169 |
| `symbol-census` | analysis | Count and diff codebase symbols with a checked-in public API baseline | `scripts/symbol_census.py` | symbol-census | experimental | tooling | [static_analysis.md](static_analysis.md) | GX-I069 |
| `tool-index` | analysis | Validate tools.toml and generate the searchable docs/tools.md index | `scripts/tool_index.py` | tools-check | experimental | tooling | - | GX-I070 |
| `type-audit` | gate | Audit the gX type contract through libclang's typed AST | `scripts/type_audit.py` | type-audit | stable | tooling | [static_analysis.md](static_analysis.md) | - |
| `vendor-health` | analysis | Audit vendored dependency versions, licenses, SBOM/NOTICE sync, patches and lock digests | `scripts/vendor_health_check.py` | - | experimental | tooling | [vendor_health.md](vendor_health.md) | GX-I276 |

Total: 42 tools.
