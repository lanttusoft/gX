# UI maturity levels

Settings and editor surfaces have three presentation levels:

- **Basic** — console-style surface: the controls a player needs.
- **Advanced** — PC-style surface: the practical control set and usual
  audit/working level.
- **Expert** — every persisted value with its type, current value,
  recommended range/unit, and a live override.

The levels are a **knowledge ladder**, not just a row-count filter:

- **Basic — intent, and the out-of-box experience.** A new settings file
  starts here. The user says “make this a mirror”, “add a light” or “make it
  look better”. Renderer vocabulary (SSR, probe, planar matrix, jitter,
  dependency closure) stays hidden. One control per outcome.
- **Advanced — practical feature set (where most users move next).** The user
  knows the effect names and expects their main tuning: shadows, SSR, TAA,
  bloom, reflection modes, material maps, quality. Expose the feature, not
  every implementation detail.
- **Expert — every persisted value.** All flags, dependencies, target/pass
  ownership, raw ranges, debug views and per-material overrides. This is for
  diagnosing or authoring the engine, not normal scene work.

A feature may appear in Basic only as a single outcome-level control; its raw
toggle and tuning belong in Advanced or Expert. If Basic needs a renderer
concept to explain a control, the control is wrong. Basic is not “Advanced
with fewer rows”, it is a different task level.

New installs start in **Basic** (the fresh-install default). An existing
persisted `uiLevel` is never overwritten on upgrade. Headless audit fixtures
pin **Advanced** unless a gate explicitly exercises first-run behavior; a gate
that tests the out-of-box experience must run with no level override and a
missing settings file.

## Local detail levels

A single global level is too coarse once a user knows one area well. The
first **per-domain override** slice is implemented for Materials, Lights and
Render:

- The global `uiLevel` remains the default/out-of-box preset.
- A domain may override it (`inherit`, Basic, Advanced or Expert). `inherit`
  is the default and preserves existing behaviour.
- The effective level for a control is `domain override ?? global level`.
- Domains are panel/task scopes, not individual controls: Materials, Lights,
  Render, Scene, Camera, Document. Per-control toggles would fragment the UI
  and make gates combinatorial; per-domain is the useful persistence boundary.
- A small **Detail** selector in the domain panel header sets the override.
  The global selector remains in the inspector header and Accessibility menu.
- The GFX editor trace gains a domain field so a gate can prove that, for
  example, global Basic + Materials Expert shows material internals while
  Lights stays Basic.
- `GX_UI_LEVEL_MATERIALS` / `GX_UI_LEVEL_LIGHTS` / `GX_UI_LEVEL_RENDER` are
  the headless overrides, analogous to `GX_UI_LEVEL`. Persisted overrides are
  `uiLevelMaterials`, `uiLevelLights` and `uiLevelRender` (`-1`/inherit,
  default) and load with ordinary settings.
- The implemented gate `gfx-ui-domains-check` covers global Basic + Materials
  Expert, global Basic + Lights Expert, global Basic + Render Expert,
  inheritance from the global level, a settings file carrying local overrides,
  and an engine save round-trip that writes the domain fields back to the
  isolated settings file.

This keeps the out-of-box experience Basic while letting an expert open only
the domain they are working in. It also matches the feature→editor map: a
feature belongs to a domain, and the map can report its effective tier per
domain.

### Implemented first per-domain slice

Materials and Lights were the first pair because they are the highest-density,
most-used authoring panels; Render followed because it owns the effect and
quality surface:

- Domain ids: `MATERIALS`, `LIGHTS`, then `RENDER`, `SCENE`, `CAMERA`,
  `DOCUMENT`.
- Persist one override per domain (`-1`/inherit, 0/1/2). Missing fields in an
  older settings file resolve to inherit, so upgrades keep the global level.
- Effective level: `GX_UI_LEVEL_<DOMAIN>` override if valid, else the
  persisted domain override if valid, else the global `uiLevel`.
- Add `gX_Settings_UILevelForDomain(domain)` and
  `gX_Settings_UILevelAllowsDomain(domain, minimum)`. Existing
  `gX_Settings_UILevelAllows()` remains the global check for code that is not
  domain-owned yet.
- Add `gfx_ui_domain_section(domain, name, minimum)` for the editor. Extend
  the trace to `GFX_UI_SECTION: level=... domain=... name=... min=...
  visible=...`.
- Put a small **Detail** combo in the Materials and Lights panel headers:
  `Global (level)`, `Basic`, `Advanced`, `Expert`. The global selector stays
  in the inspector header/Accessibility menu.
- Gate: `gfx-ui-domains-check` runs global Basic with Materials Expert and
  Lights Basic, the inverse pair, an inherited Advanced case, and a settings
  file with local overrides. The native settings tests pin inheritance and
  domain isolation.
- Remaining: exercise the panel **Detail** selector through virtual input
  (presence is pinned statically), evaluate Scene/Camera/Document, and add
  per-domain control density. Do not add per-control overrides.

## Cognitive load and widget volume

The levels are also a **widget-volume budget**. Hiding a feature is not enough
if the remaining panel is a wall of sliders; too many widgets cause scanning
cost and headache even when every control is individually understandable.

- **Basic** is a task surface, not a dense mini-Advanced. Prefer one control
  per outcome, presets/cards over numeric sliders, and only the controls that
  are relevant to the current selection/mode. A Basic section that needs a
  scrollbar or more than roughly 5–7 visible controls is still Advanced.
- **Advanced** exposes feature-level controls and their main tuning, but keeps
  sections collapsed until needed and does not dump raw implementation ranges.
  A panel is still a task group, not an inventory.
- **Expert** may be dense: every persisted value, raw range, dependency and
  diagnostic is expected there.

Progressive disclosure is part of the contract:

- dependent controls appear only when their parent mode is active;
- irrelevant controls are hidden, not merely disabled, where hiding does not
  make the layout jump;
- one preset/selector is preferred over N sliders when the intermediate values
  are not meaningful to the user;
- a Basic panel with a new concept or a new slider needs an owner review, not
  just a tier label.

The hierarchy gate now enforces the explicit Basic section budget: a Basic
section with more than seven controls fails `gfx-layout-analyzer`. The same
report lists dense sections (>12 controls), dense panels (>40) and untiered
dense sections, while runtime visible-control tracing and per-domain density
remain follow-ups. Current snapshot: 0 Basic budget violations, 5 dense
sections and 3 dense panels (all Advanced/Expert or untiered advisory).

The level is persisted as `settings.uiLevel` and selected in the native
Settings panel (top row), under **Tools → Accessibility → UI level**, or in
the GFX inspector header. `GX_UI_LEVEL=basic|advanced|expert` (or `0..2`)
overrides the effective level for a headless run without rewriting the
persisted setting.

## Metadata

`src/settings.c` owns one settings manifest (`gX_Settings_FieldInfo`): key,
label, type (`bool`/`i32`/`u32`/`f32`), struct offset, level, min/max,
recommended value and unit. The Expert list renders directly from it in the
Accessibility menu (`Expert values`), so a new persisted scalar field needs
one metadata row to appear there.

Current native filtering:

- Basic keeps display, audio, theme, sensitivity/invert, reduce-motion and
  the actions.
- Advanced adds tool scale/navigation and camera FOV.
- Expert shows the full native panel; the typed value table lives in the
  Accessibility menu because the native GUI template is fixed-layout.

## GFX editor

`src/tools/gfx/gfx_editor.cpp` gates whole labs and the fine-tuning sections
with `gx_ui_section()` / `gx_ui_lab()`. A level change closes labs above the
active tier; the `GX_GFX_PANEL_LABS` hook is filtered by the same gate.

The Basic **task contract** — what a user must be able to finish without
leaving Basic, the four-mode reflection selector, and the Look/Quality split —
is defined in [GFX editor Basic mode](gfx_basic_mode.md). The current Basic
gate pins visibility and layout; the scripted task tour is still proposed.
The static [feature → editor map](gfx_feature_editor_map.md) reports which
renderer features are reachable at each tier, so the knowledge ladder can be
reviewed without reading the editor source.

| Surface | Basic | Advanced | Expert |
| --- | --- | --- | --- |
| Labs | Models, Sky, World, FX, Lights, Render | + Water, Particles, Refl | + Ray, Debug |
| Scene renderer | viewport helpers, stats | + texture tools, profiler | + GL level, watches |
| Render lab | Features, Quality, Look, SSAO | + toggles, shader quality, kernel | + advanced shader tuning, SSGI, aux RT/layered shadows |
| Look | exposure, model, maps, culling, tone map | + detail, rim/env/cookies, clustering | — |
| Bloom | enable, threshold, knee, intensity | + shape controls | + auto exposure |
| Effects | fog | + volumes, godrays, lens flare, diffraction | — |
| Lights | lights, shadows | + CSM | — |
| Models | model list, transforms, material | + per-material overrides | + map tuning |
| Raymarch | scene panel, render modes, textures | — | + advanced tracing |

## Audit override

`GX_UI_LEVEL` is read by `gX_Settings_UILevelEffective()`; every filtering
site uses that accessor instead of `settings.uiLevel` directly. With
`GX_UI_TRACE=1`, the GFX editor logs one `GFX_UI_LAB` / `GFX_UI_SECTION` row
per surface and level (`level=`, `name=`, `min=`, `visible=`).
`GX_UI_SCALE=1.0..1.75` pins the tool text scale in the same audit-only way
without rewriting `settings.toolUiScale`; `GX_GFX_LAYOUT_TRACE=1` then reports
the `GFX_LAYOUT` fit row used by the narrow-layout gate.

## Gate

- `--test-only` pins the settings manifest: at least the core scalar rows
  exist, every offset is inside `gX_Settings`, levels are valid,
  min <= recommended <= max, and the level parser/gate accepts both names and
  numeric spellings.
- `editor-host-check` opens the GFX editor at all three levels with every lab
  forced and verifies every traced row against its declared minimum, the
  complete lab set, and the Basic/Advanced/Expert section matrix.
- The editor-host gate also pins the menu open path.
- `gfx-editor-layout-check` pins the scene/preset/lab rows and footer fit at
  1024x768 and 1600x900 across 100/125/150/175% scale, and fails if
  `resources/settings.json` changes. `gui-layout-175-check` (and the
  `gui-layout-175` manifest gate) pins the common EscapeMenu/GuiTester/
  Settings text fit at 175% **tool UI (ImGui) scale only**; its layout trace
  must carry matching forced-template/build identity and required rows.
- <!-- [ai: idea=GX-I295, reason="native resolution sweep replaces tool-only metric claims"] -->
  `gui-text-metric` (manifest gate `gui-text-metric`) runs the Theme Lab
  layout dump at four **native resolutions** (640x480, 768x576, 896x672,
  1024x768) and fails when a draw-truth `textRect` is missing, empty or
  escapes the `selectionRect`, when native metrics stay constant across the
  claimed sweep, or when the trace is malformed. `GX_UI_SCALE`/`--scale`
  remains tool-only.

## Follow-up

- Move the remaining settings rows/sections onto metadata-driven rendering
  and add a UI-level screenshot gate.
- Apply the same lab/section table to the markup, sky and background
  editors; the shared helper is already in `src/settings.c`.
