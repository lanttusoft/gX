# GFX editor rework

<!-- //ai: isolated editor-rework plan; branch editor/rework-2026-10-28. -->

Status: Phases 1–5 complete (2026-10-30) on `release/v0.19`. Internal
re-review meets the 8.0 release target in all three lenses. The same rework
features (suites, split Scene/Create/Renderer hierarchy, showcase default,
plum/lavender/amber palette, accessibility scale/focus and eleven summonable
renderer labs) are present on the current `feature/console-240p` line. The
beta ships the editor as a **technical preview**; this is not a claim of
release-grade certification beyond the recorded internal review. The F1/Help
guide was added in the 2026-11-08 onboarding slice. The original isolated
`v0.18.1` worktree note is retained as history.

The current public beta ships the GFX editor as a **technical preview**. This
rework is the path from “dense internal tool” to the release-grade primary
surface. It does not add new renderer features or a modelling/painting app.

## Baseline findings

Three independent reviews scored the current editor:

- workflow/UX: 5/10
- product/credibility: 5/10
- accessibility: 4/10

Consensus blockers:

1. Left pane mixes scene tree, renderer settings, creation tools, models,
   lights and cameras; labels/tabs clip.
2. Inspector is crowded; selected-object properties compete with global
   presets/history/snapshots.
3. Editor uses default blue-gray ImGui styling while the title is purple/amber.
4. Default scene reads as a primitive test scene, not a renderer showcase.
5. Small, low-contrast labels and no clear keyboard-focus state.

## Non-goals

- New renderer or physics features.
- Asset creation/modelling/painting.
- A second UI framework or a web frontend.
- Changing scene/preset schemas without a migration note.

## Phase 1 — hierarchy and layout

- Left pane: separate **Scene** (objects/groups), **Create** (models, text,
  primitives, lights, cameras) and **Renderer** settings; expandable sections.
- Right pane: selected-object inspector first; global presets/history/
  snapshots in distinct collapsible groups or a secondary tab.
- Stop label/tab clipping at 1600x900 and 1024x768; make all tabs reachable.
- Keep the central 3D viewport dominant.

Acceptance: no clipped labels/tabs in the standard captures; selection of
models/lights/cameras is explicit; creation actions are not mixed into the
object tree.

Phase 1 status (2026-10-28):

- Left pane is split into **Scene**, **Create**, **Renderer** and **Document**
  collapsible groups; the raymarch/postprocess panels moved under Renderer.
- The scene tree is selection-only; imports, typed paths, primitives, 3D text,
  lights, cameras and prefabs live in Create.
- The inspector is selection-first, with presets/history under a separate
  Document group; renderer labs remain in scrollable tabs.
- **Empty scene**: `resources/tools/empty.json` and the preset bar's **Empty**
  button load a no-content diagnostic scene (sky + camera, no models, lights,
  cameras or effects).
- Captures at 1024x768, 1600x900 and 1920x1080 were reviewed from the
  rework branch.
- Remaining Phase 1 debt: the 1024x768 left pane still scrolls for lower
  sections (expected). The long preset path and narrow labels/tabs are fixed
  by the 2026-11-08 narrow-layout slice below.

## Phase 2 — identity and interaction states

- Derive an ImGui palette from the title’s plum surfaces, lavender borders and
  amber focus.
- Shared idle/hover/selected/focus treatment; focus must not be color-only.
- Gradient-backed widget prototype: `src/tools/imgui/imgui_gx_widgets.h` adds
  `GradientButton`/`GradientAccent` through the ImGui draw list while keeping
  the standard button ID, hover, pressed and focus path. It is used for the
  Create and Save actions; extend it into token-driven primary/secondary/
  destructive variants without editing the vendored ImGui tree.
- Clarify preset save/load, free-camera exit, drag-plane choice and undo/
  snapshot actions with nearby labels or grouped controls.
- Keep the viewport help card, but reduce its competition with the scene.

Acceptance: editor and title look like one product; keyboard focus visible in
live captures; no hover-only critical action.

Phase 2 status (2026-10-28):

- A scoped plum/lavender/amber ImGui palette applies only while the default
  theme is active; high-contrast, color-vision and Aero themes keep their
  existing accessible palettes.
- Primary Create/Save actions use the gradient widget prototype; the
  Selection band carries a plum-to-amber accent.
- Focus is shape-plus-colour: focused gradient actions gain a thicker border,
  and the navigation highlight is amber.
- Remaining Phase 2 debt: tokenize the palette from the title theme, cover
  every hover/selected/disabled state, and add a non-colour focus marker to
  standard ImGui controls.

First gate pass (2026-10-28): workflow/UX **7.2 (B-)**, product/credibility
**6.6 (C)**, accessibility **6.1 (C-)**. Phase 3 (showcase scene) and Phase 4
(accessibility/scaling) closed those gaps before the final review.

## Phase 3 — showcase scene

- Replace the primitive test scene with a composed default: deliberate camera,
  model grouping, readable lighting, shadows/reflection evidence, no cropped
  placeholder objects.
- Keep load time and 4 GB constraints in mind.
- Provide a second minimal “test scene” for diagnostics, not the default.

Acceptance: a screenshot alone communicates what the renderer can do.

Phase 3 status (2026-10-28):

- Added `resources/tools/gfx_showcase.json` as the editor default. It composes
  a matte checker floor, reflective stage disc, pedestal, teapot, sphere,
  torus, icosahedron and cone, with warm/cool/rim lights and a deliberate
  camera.
- `--gfx-editor` loads the showcase only when no explicit
  `GX_GFX_PRESET_LOAD` is present. Audit helpers set
  `GX_EDITOR_DEFAULT_SCENE=0`, so gates keep the deterministic demo scene and
  their calibrated coordinates.
- `resources/tools/gfx_editor.json` remains the minimal diagnostic scene.
- Captures at 1024x768, 1600x900 and 1920x1080 are recorded under the release
  folder as `gfx-editor-phase3-*.png`.
- Remaining Phase 3 debt: verify shadow readability on the matte floor, and
  add a deliberate no-selection default state.

## Phase 4 — accessibility and scaling

- Minimum readable UI text at 1024x768 and 1920x1080; expose text/UI scale.
- High-contrast labels and disabled states.
- Responsive/collapsible side panels at narrower widths.
- Verify keyboard traversal and focus at 1600x900 and 1920x1080.

Acceptance: 27-inch 1920x1080 at 2 ft is usable with default scale; all
interactive labels meet the agreed minimum.

Phase 4 status (2026-10-30):

- Default tool UI scale is **125%** (13 px base -> ~16 px); the Accessibility
  menu exposes 100–175%, keyboard navigation and a 125% reset.
- Disabled controls use `DisabledAlpha` 0.75 and a brighter disabled text
  colour; keyboard navigation keeps the shared nav cursor visible.
- Side panels scale with text, cap at 28% (scene) / 38% (inspector) below
  1440 px, and the dock's left margin follows the scene panel.
- **View > Focus viewport** hides both panels and centers the stage; the
  `GX_EDITOR_FOCUS_VIEWPORT=1` capture hook exercises the same state.
- Preset path/Browse and the Create action row now fit at the capped widths.
- Captures: `gfx-editor-phase4-{1024,1600,1920,focus,keyboard}-2026-10-30.png`.
  The keyboard capture uses three Tab presses through `GX_AI_INPUT` and shows
  the amber focus ring on the Default preset; 150/175% captures are also
  reviewed.
- Remaining debt: peer-review lenses. The 150/175% scale and narrow-footer
  follow-up is now pinned by `gfx-editor-layout-check`; the 1024 footer keeps
  only the state line plus one short hint.

Phase 5 status (2026-10-30, re-review):

- Internal three-lens re-review after the accessibility polish:
  workflow/UX **8.0 (A-)**, product/credibility **8.0 (A-)**,
  accessibility **8.2 (A-)**.
- Merge gate (7.0) and release-line target (8.0) both pass; no high/medium
  open blocker.
- Residual low-severity debt: overlay layout at 1024 and tab-strip overflow at
  the narrow inspector — closed by the 2026-11-08 narrow-layout slice below.
- The editor is release-grade for the v0.19 **technical preview**.

### Narrow-layout polish (2026-11-08)

- The scene header shortens to **Pick models/lights** and the selection row to
  **Frame** / **Free camera** when the full labels would clip; hover tooltips
  keep the long names discoverable.
- The preset path stacks **Browse** beneath the field when the inline row
  would cut the filename; the default showcase path is fully visible at 1024.
- The renderer-lab launcher wraps by measured width, including all eleven
  Expert labs; no tab is clipped.
- The shortcut footer is minimal below a 420 px stage (state line plus one
  hint) and yields entirely below the existing safe-width floor. At 150/175%
  scale the panels leave no safe stage for it, so it stays hidden.
- `GX_UI_SCALE=<1.0..1.75>` pins the audit scale without touching the saved
  settings; `GX_GFX_LAYOUT_TRACE=1` emits the `GFX_LAYOUT` fit row.
- `make gfx-editor-layout-check` covers 1024x768 and 1600x900 at 100/125%
  plus 150/175% Expert, and fails on any clipped row or settings write.

## Camera markers

<!-- //ai: viewport-authored camera positions, frustums and drag handles. -->

**View → Camera markers** (also **Renderer → Debug → Viewport**) draws every
authored scene camera as a labelled world-space frustum. Clicking a marker
selects that camera; dragging its position handle reframes the camera, and the
selected camera's target handle remains draggable. The overlay is editor-only,
is skipped for render captures, and is controlled by the schema flag
`SHOW_CAMERA_MARKERS` (off by default).

## Renderer panels

<!-- //ai: the renderer tabs are separate summonable windows. -->

The eleven task labs — **Models**, **Sky**, **World**, **FX**, **Lights**,
**Render**, **Water**, **Ray**, **Particles**, **Refl** and **Debug** — are
separate panels rather than tabs inside the inspector. They open from
**GFX → Renderer panels** in the host menu, from **View → Renderer panels**
in the editor menu, or from the compact launcher at the top of the inspector.
The inspector keeps selection and the document/preset controls.

- Panels are floating windows; they do not change the docked viewport inset.
  The first open places the window left of the inspector and later positions
  are remembered per suite in the ImGui layout file (cascade by open order).
- The visibility mask is bit-packed in panel order: Models `1`, Sky `2`,
  World `4`, FX `8`, Lights `16`, Render `32`, Water `64`, Ray `128`,
  Particles `256`, Refl `512`, Debug `1024`.
  `GX_GFX_PANEL_LABS=<mask>` pins it for captures; `GFX_DOCK` reports
  `labs=<mask>`.
- Suites store the mask as an optional fifth field:
  `name|editor|scene|inspector|labs`. Two-, three- and four-field files stay
  valid (missing labs default closed). Built-in **GFX** opens Models;
  **GFX Focus** opens none.
- `GX_GFX_REFLECT_FOCUS=1` keeps the Models panel open (Surface sub-tab
  selected) so the reflection UI fixture still traces its controls;
  `GX_RAYMARCH_EDITOR_INSPECT` opens the Ray panel.

`scripts/editor_host_check.py` pins the summon/close path, the suite mask and
the unchanged dock geometry.

## RHI state panel

<!-- [ai: GX-I171 debugger surface in the Expert Debug lab.] -->

The Expert **Debug** lab opens with an **RHI state** section. It shows the
backend and GL/GLSL version, caps feature flags, whether the current thread
owns the GL context, the read-only split-FBO/program/VAO/viewport/texture/
attachment snapshot, the message-ring count and the active debug group. Buttons
dump caps, live state or the buffer owner registry to the normal log, and
checkboxes drive `GX_VALIDATE`, strict mode, sampler checks, compute preflight
and call tracing. Sampler/compute checks require validation; strict mode skips
rejected draws and dispatches. The section is debug-only and compiled out of
`GX_LEAN_RELEASE`; `editor_host_check.py` runs the Expert Debug lab and rejects
foreign-thread calls or pending GL errors.

Presets can live outside the shipped tree: `GX_GFX_PRESET_DIR=<dir>` overrides
the preset browser root (default `resources/tools`), and
`GX_GFX_PRESET_SCAN=1` scans it at open and logs
`GFX_PRESET_DIR: dir=<dir> presets=<n>` for headless checks. The preset path
defaults to `<dir>/untitled.json` for saving; `GX_GFX_PRESET_LOAD` wins when
set. Guest asset roots remain `GX_ASSETS` / `--assets`.

## Reflection modes and material layers

The per-model reflection mode is a small state machine:

| State | `planarReflection` | `nonPlanarReflection` | `receiveSSR` | `enableReflections` |
| --- | --- | --- | --- | --- |
| Off | 0 | 0 | 0 | 0 |
| Environment | 0 | 0 | 0 | 1 |
| Planar + SSR | 1 | 0 | 1 | 0 |
| Planar only | 1 | 0 | 0 | 0 |
| Curved + SSR | 1 | 1 | 1 | 0 |
| Curved only | 1 | 1 | 0 | 0 |
| SSR only | 0 | 0 | 1 | 0 |
| Environment + SSR | 0 | 0 | 1 | 1 |

- Entering a planar/curved state fits the plane and enables the global
  capture gate; leaving planar states clears the per-model flags. The fit
  uses the camera-facing support face for solid slabs, not the mid-plane.
  `reflection_systems_lab.json` is the systems fixture; launch it with
  `GX_T_REFLECTION_F0=1` for coloured metal reflections. Curved mode takes
  the exact ray/AABB environment fallback, the producer's capture origin and
  the author's SSR receiver choice; `GX_T_CURVED_LEGACY_BOX=1` is the
  diagnostic legacy control only. SSR-only and
  Environment + SSR do not create a planar capture; `planar SSR fallback`
  (`ENABLE_SSR_AUXVIEW`) is the only optional bridge.
- **Make planar mirror** pushes a polished material layer; switching back to
  Off or Environment pops that layer, restoring the material fields it
  replaced. The plane/transform are not part of the layer.
- `planarReflectionStrength` (Surface, 0..1, default 1) blends the surface's
  own shading with the planar image; `1` is the exact mirror the gates pin.
- The full material stack (base → preset → per-material override →
  reflection layer) is the next step; the current snapshot is the minimal
  enter/exit behaviour for a single mirror layer.
- `resources/tools/gfx_reflection_lab.json` is the reflection lab scene: a
  metal sphere over a planar checker floor. `make reflection-lab-check`
  asserts the strength ladder (off/0.5/1) and that a marker behind the plane
  is culled from the mirror.
- `gfx-reflection-ui-check` drives Planar only, Off and SSR only, including
  save/reload. `make reflection-independence-check` proves SSR-only creates no
  planar capture and that SSR/planar add independently on the public lab.

## Proposed — layout hierarchy analyzer and Basic mode

<!-- //ai: user-proposed editor UX tooling; ledger entries GX-I062/GX-I063. -->

Two follow-ups build on the existing layout-dump v2 and `gfx_ui_section`
tiers without adding a second toolkit:

- **Layout/hierarchy analyzer (GX-I062) — implemented static slice.**
  `scripts/gfx_layout_analyzer.py` parses the editor source into panel →
  section → control trees, resolves `gfx_ui_section` tiers and panel guards,
  and writes deterministic JSON/Markdown. Current inventory: 63 panels, 39
  sections, 797 controls, depth 5, basic/advanced/expert 27/352/165; findings
  include 3 duplicate labels, 1 ambiguous panel label, 34 shared control labels,
  6 long labels and 3 text-only empty sections. `make
  gfx-layout-analyzer-check` runs 7 display-free tests plus the structural
  gate. Runtime layout-dump geometry/visibility and an owner-reviewed findings
  baseline are the next slice. Full matrix PASS — 129/129 at `5e7328f`,
  2,048.6 s wall / 4,038.4 s gate time, no retries. This is an analysis tool,
  not a new dock.
- **Basic mode (GX-I063) — curated surface implemented; task contract
  proposed in [GFX editor Basic mode](gfx_basic_mode.md).** Per-domain detail
  overrides (GX-I074) are the next granularity step: keep the out-of-box Basic
  default, but let Materials or Lights override to Advanced/Expert locally.
  GX-I075 adds the widget-volume budget: Basic must stay a task surface, not a
  compressed Expert table. The remaining
  advanced panels are tier-gated (texture slots, animation, rig, motion paths,
  snapshots, 3D text, diagnostics, reflect, features, export, postprocess,
  polisher, raymarch, particles). Basic keeps Models, Sky, World, FX, Lights
  and Render; Water/Particles/Refl/Ray/Debug are hidden. The inspector shows a
  Basic hint. `make gfx-basic-mode-check` renders all basic labs at 100% and
  175%, rejects any advanced/expert visible surface, requires the essential
  labs plus bloom/look/ssao/quality sections, checks the 1024x768 layout
  (stage 377/184 px) and the static 27-control basic inventory; seven
  display-free tests cover the trace and layout controls. Full matrix PASS —
  130/130 at `16fbc0b`, 2,053.9 s wall / 4,064.3 s gate time (AUDIT_CACHE=0,
  no retries); Lean payload 3,991,099 B / BSS 2,691,360 B. A scripted task
  tour, runtime geometry merge and owner review of the exact task list remain.
- **Scene object classifier/overlap detector (GX-I064) — implemented tooling
  slice.** `scripts/gfx_scene_audit.py` reads a saved editor preset (or a
  `GX_GFX_PRESET_SAVE` headless dump), classifies models/lights/cameras/
  decals/emitters/water and material/shadow/reflection roles, builds
  conservative world AABBs from GLB/glTF node transforms and OBJ vertices,
  and reports overlaps, containment, duplicates, missing assets, multi-plane
  planar, planar+SSR and mirror-pair conflicts. The Advanced-tier **Scene
  audit** panel audits the open scene without saving, and `GX_GFX_SCENE_AUDIT=1`
  emits a headless live trace. `make gfx-scene-audit-check` runs 27
  display-free tests plus CLI known-answer/determinism checks;
  `make gfx-scene-live-audit-check` drives the real editor scene plus synthetic
  overlap/transparent scenes. Remaining: exact OBB/triangle checks and an
  owner-reviewed severity policy. Full matrix PASS — 132/132 at `ad94db2`,
  1,702.7 s wall / 3,367.2 s gate time (AUDIT_CACHE=0, no retries); Lean
  payload 3,998,267 B / BSS 2,691,360 B.

- **Preset envelope and external presets (GX-I066) — dual-read slice.**
  v1 flat presets still write; v2 `header` + optional `comments` + `body`
  presets read through the existing schema. External **Load path** and the
  fixed picker Open/double-click/Enter delivery resolve relative assets through
  the header `assetRoot`, preset directory and ancestors using a `gX_Path`
  override. URL/special-path/size guards reject unsafe presets and asset roots;
  v2 comments are read-only until the v2 writer and migration. `make
  gfx-preset-external-check` covers the external tree, comments, picker and
  rejection cases.

These are tooling-tier slices; thresholds and the Basic task list still need
owner review.

## Peer-review gate

The reusable contract is [`peer_review_gate.md`](peer_review_gate.md). For this
rework the minimum merge score is **7.0/10 (B-) in workflow/UX,
product/credibility and accessibility**, with no high-severity blocker; the
target is **8.0/10 (A-)** in all three. Scores are evidence-based and kept
separate, not averaged; `scripts/peer_review_grade.py` maps raw scores to the
S/A–F bands and checks the gate.

## Phase 5 — verification and peer review

- Captures: 1024x768, 1600x900, 1920x1080; editor with no selection, model,
  light, camera, transform, preset and history states.
- Interaction: add/duplicate/remove model, select light, save/load preset,
  enter/exit free camera, undo/redo, snapshot/restore.
- Re-run the three peer-review lenses after Phases 1–4 using
  [`peer_review_gate.md`](peer_review_gate.md). Merge gate: every lens at
  least 7.0/10 (B-) and no high-severity blocker; target 8.0/10 (A-) for
  release-line merge.
- Do not declare it the main delivery until the scores and blockers improve.

## Release hygiene

- The v0.19 editor is a technical preview, not a claim that the editor is the
  release-grade primary surface.
- The v0.18.x tags and assets remain immutable.
- Capture evidence is kept with the release audit record; private author data
  and bundles stay out of the public tree.
