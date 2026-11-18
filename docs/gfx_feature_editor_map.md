# Feature → GFX editor correspondence

<!-- //ai: static join between the renderer feature table and the editor surface; tier coverage is the product question. -->

Status: implemented local tool slice (2026-11-17). The analyzer is read-only
and display-free. `gfx-feature-editor-map` is a quick gui gate in
`check`/`check-fast`, and the tool is registered in `tools.toml`.

## Why

gX already has two useful inventories:

- [`features.c`](../src/renderer/gfx/features.c) — the renderer feature table:
  id, label, state predicate, dependencies, cost, passes and targets.
- [`gfx_layout_analyzer.py`](../scripts/gfx_layout_analyzer.py) — the GFX
  editor panel/section/control tree with Basic/Advanced/Expert tiers.

Neither answers the product question: **where can a user actually reach this
feature, and at which knowledge level?** A feature can be implemented, present
in the scene schema, and still have no editor control, only a generic
read-only row, or only an Expert/debug path.

This tool joins the two inventories into one deterministic map.

## Sources

- `src/renderer/gfx/features.c` — feature enum, predicate functions, feature
  table and dependency bits.
- `src/renderer/gfx/schema.c` — renderer state fields and preset keys.
- `src/tools/gfx/gfx_editor.cpp` — panels, sections, controls, tiers and
  direct `gfx->state.ENABLE_*` references.
- `gfx_layout_analyzer.py` — the existing comment/string-aware hierarchy
  parser. The new tool imports it rather than maintaining a second parser.

## Output

For each feature:

- id, label, state field, preset key and owning domain (Materials, Lights,
  Render, ...);
- context-only marker when the predicate is not a simple scene flag;
- dependencies and cost/passes/targets;
- generic Features-panel availability;
- direct editor references with panel, section, control label, kind and tier;
- Basic/Advanced/Expert availability;
- dedicated vs generic-only status.

The editor hierarchy now records the domain on domain-gated sections and
controls, so the map's Domain column and the per-domain detail model use the
same source.

Tier availability is cumulative in the product sense:

- **Basic** requires an explicit Basic control (or an explicitly Basic
  section). A generic Advanced feature row is not Basic exposure.
- **Advanced** includes Basic plus Advanced surfaces; Advanced is the default
  and the practical product surface.
- **Expert** includes everything available at Advanced plus any Expert-only
  surfaces. Expert is where every persisted detail and internal belongs.

The tool reports **availability**, not visual correctness or runtime
visibility. The Basic/editor-host/layout gates remain the runtime authority.

## Findings

The first repository run (2026-11-17) reports:

- 22 features, 18 with a dedicated editor reference; the effect features map
  to the Render domain, with context features generic-only;
- 4 generic-only context features (raymarch, pause menu backdrop, battle
  scene, GFX demo scene);
- 3 Basic-exposed features (SSAO/GTAO, bloom, SSR entry points);
- 22 Advanced/Expert-available through the generic Features panel;
- 0 Expert-only feature controls;
- 77 renderer schema states not in the feature table.

The 77 unmapped schema states are expected at this stage: the feature table
covers the effect closure, while the schema also contains quality, debug,
material and authoring fields. They are informational; the gate does not
reject them. The 0 Expert-only controls is a useful product signal: Expert
currently inherits the Advanced feature panel rather than adding a full
per-feature diagnostic surface.

The tool also exposes two real categories worth reviewing:

- **Untiered controls**: a feature with a direct editor reference in a panel
  that has no `gfx_ui_section` tier is reported as `UNSPECIFIED`, not Basic.
  This is how a feature can silently remain visible in Basic without an
  explicit decision.
- **Shared state**: SSGI and SSAO share `ENABLE_SSAO`; the map reports the
  shared field so a UI change to one is not mistaken for an independent flag.

## Usage

```bash
python3 scripts/gfx_feature_editor_map.py                 # Markdown table
python3 scripts/gfx_feature_editor_map.py --json out.json # machine map
python3 scripts/gfx_feature_editor_map.py --check         # admission check
python3 scripts/gfx_feature_editor_map.py --search fog
make gfx-feature-editor-map-check                          # tests + check
```

`--check` fails on a missing/empty feature table, duplicate feature ids, a
feature state missing from the scene schema, a missing generic Features panel,
or editor hierarchy parse errors. It intentionally does not fail on
generic-only or unmapped schema states; those are product decisions, not
parser errors.

## Relation to existing ideas

- GX-I062 — GFX editor layout/hierarchy analyzer (the parser reused here).
- GX-I063 — GFX editor Basic mode (the tier contract this map measures).
- GX-I068 — project codebase analyzer/hierarchy (the eventual consumer).
- GX-I069 — symbol census (functions/types, not UI reachability).
- GX-I070 — tool registry (this tool's metadata entry).

## Next slices

1. Register the tool and gate, then run it in `check`/`check-fast`.
2. Add a finding for an untiered feature control that is visible in Basic.
3. Extend the Domain column to effective availability under per-domain
   overrides (the current column reports the source domain), plus control
   density (widgets per feature/domain) so Basic cannot become a dense
   mini-Advanced.
4. Cross-check the map against `GX_UI_TRACE` lab/section/domain visibility so
   the static tier and the runtime surface cannot drift apart.
5. Add a per-feature “expected tier” policy (for example: effects default to
   Advanced, debug/ownership rows to Expert) and fail on deviations that were
   not reviewed.
6. Feed the map into the GX-I068 hierarchy view and a future editor tool
   finder.
