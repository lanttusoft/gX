# gX change-impact index

<!-- [ai: idea=GX-I270] generated from change_impact.toml by scripts/change_impact.py; do not edit by hand. -->

Advisory pilot index for paired updates, producer/generated-output
links, focused tests, gates, gate capabilities, build profiles and
known paired-update obligations. `gates.toml`, `plans.toml` and the
conservative changed-gate planner remain authoritative; this index
never runs commands or rewrites generated files or reviewed
baselines.

## `renderer-schema`

Renderer gfx scene schema tables, persisted preset keys and defaults

- **Matches:** `src/renderer/gfx/schema.c`, `src/renderer/gfx/schema.h`
- **Checks:** `python3 -m unittest discover -s scripts -p test_material_schema_contract.py`, `python3 scripts/gfx_feature_editor_map.py --check`, `make gfx-preset-external-check`
- **Focused tests:** `scripts/test_material_schema_contract.py`, `scripts/test_gfx_preset_external_check.py`, `scripts/test_gfx_preset_overwrite_contract.py`, `scripts/test_gfx_feature_editor_map.py`
- **Gates:** `gfx-preset-external` (quick, required, requires none), `preset-overwrite` (full, required, requires none), `gfx-feature-editor-map` (quick, required, requires none)
- **Gate capabilities:** none
- **Profiles:** `core`, `default`, `development`
- **Profile capabilities:** `runtime-core`
- **Paired updates:**
  - when `src/renderer/gfx/schema.c`, `src/renderer/gfx/schema.h`; requires `docs/presets.md`, `docs/gfx_feature_editor_map.md`; run `python3 scripts/gfx_feature_editor_map.py --check`, `make gfx-preset-overwrite-check`; persisted keys/defaults need matching preset docs; update the feature-to-editor map deliberately when schema keys or feature correspondence change

## `shader-inventory`

Shader sources, inventory generator/check and generated shader inventory

- **Matches:** `resources/shader/**`, `scripts/gen_shader_inventory.py`, `scripts/shader_inventory_check.py`, `scripts/test_shader_inventory.py`, `docs/gfx_shader_inventory.md`
- **Tool:** `shader-inventory`
- **Producer:** `scripts/gen_shader_inventory.py`
- **Regeneration:** `python3 scripts/gen_shader_inventory.py --write`
- **Generated outputs:** `docs/gfx_shader_inventory.md`
- **Checks:** `python3 scripts/gen_shader_inventory.py --check`, `make shader-inventory-check`
- **Focused tests:** `scripts/test_shader_inventory.py`, `scripts/test_compute_shader_check.py`
- **Gates:** `shader-inventory` (full, required, requires none)
- **Gate capabilities:** none
- **Profiles:** `core`, `default`, `development`
- **Profile capabilities:** `runtime-core`
- **Paired updates:**
  - when `resources/shader/**`; requires `license/provenance.json`; run `make provenance-check`; new or changed shader resources still need a matching provenance entry; compute shader changes also need make compute-shader-check

## `tool-registry`

Curated tool registry (tools.toml) and generated searchable tools index

- **Matches:** `tools.toml`, `scripts/tool_index.py`, `scripts/test_tool_index.py`, `docs/tools.md`, `gates.toml`
- **Tool:** `tool-index`
- **Producer:** `scripts/tool_index.py`
- **Regeneration:** `python3 scripts/tool_index.py --write`
- **Generated outputs:** `docs/tools.md`
- **Checks:** `python3 scripts/tool_index.py --check`, `make tools-check`
- **Focused tests:** `scripts/test_tool_index.py`
- **Gates:** `tools-check` (quick, required, requires none)
- **Gate capabilities:** none
- **Profiles:** none
- **Profile capabilities:** none
- **Paired updates:**
  - when `gates.toml`; requires `tools.toml`, `docs/tools.md`; run `make tools-check`; new or changed gate scripts should be registered in tools.toml; --strict reports unregistered scripts
  - when `tools.toml`; requires `docs/tools.md`; run `python3 scripts/tool_index.py --write`; regenerate docs/tools.md and run tools-check after registry metadata changes

Total: 3 impact entries.
