# gX — editors and tooling surfaces

<!-- //ai: plan — inventory + conventions + ordered slices (author-approved 2026-10-12). -->
Status: **technical-preview inventory** — the slice list below is author-ordered;
all slices have landed (the physics editor was author-built; the sky editor
closes the list). `tooling_scope.md` is the contract: gX builds engine-native
editing surfaces that drive and validate the engine, not authoring applications.
The GFX editor is the reference surface. Its isolated rework (Phases 1–5:
hierarchy/layout, identity, default showcase, accessibility/scaling and
re-review) is **complete on this line** for the technical preview; the
remaining notes are low-severity layout debt, not missing workflow phases.
See [`gfx_editor_rework.md`](gfx_editor_rework.md).

## What an editor is here

An editor is a small ImGui surface over engine state with a persisted data
path — the GFX editor is the reference: it edits the live renderer scene and
round-trips presets under `resources/tools/`.

| Surface | Source | Edits | Tier | Gate / gap |
|---|---|---|---|---|
| Global editor host | `src/tools/editor_host.cpp` | always-summonable menu bar (`gX/File/Edit/View/<Active Editor>/Window/Help`), editor registry (GUI, theme, sky, background, physics, wavetable, synth, textwriter, rail, GFX; GFX scene/inspector/asset/footer panels and renderer labs (Models/Sky/World/FX/Lights/Render/Water/Ray/Particles/Refl/Debug) come from one bounded panel registry, per-suite masks), workspace tabs, built-in and user-saved suites (`gx_editor_<suite>.ini`, `gx_editor_suites.txt`, `gx_editor_workspace.txt`), console/quit | Alpha/WIP | `editor-host`; GFX panel registry landed, other tool panels pending |
| GFX editor | `src/tools/gfx/gfx_editor.cpp` | renderer scene (models/materials/lights/camera/sky/weather/decals/water/particles/SSAO/SSR/quality) + blockout/texture/export/bake panels | Beta | full audit matrix; rework Phases 1–5 complete; F1/Help guide; `gfx-editor-layout` covers 1024/1600 and 100–175% scale |
| GUI editor | `src/tools/editor/editor.cpp` | markup templates on the GUIPLAYGROUND canvas | Alpha/WIP | `gui-editor` gate; canvas click/drag/resize, tree filter, undo/redo, first-run tour + F1 guide, shipped-markup guard, deferred `--tools` markup open and readable tree labels |
| Theme editor | `src/tools/theme/theme_editor.cpp` | GUI theme tokens (live) | Alpha/WIP | `ui-audit` open path; token-list surface, manual workflow |
| ThemLab / MaterialsLab / ShaderLab | GUI templates | design previews (no data path) | Alpha/WIP | preview only, no data path |
| Script debugger + console | `gx_shell` module panels | scripting shell (CLI/`GX_TOOLS_OPEN` only — module-gated, so no EXTRAS card) | Alpha/WIP | opt-in module build; CLI-only panel |
| Wavetable editor | `src/tools/synth/wavetable_editor.cpp` | synth wavetable slots + `.f32` fixtures | Alpha/WIP | `wavetable-editor`; no undo/redo, freehand drawing is one-way, no tutorial |
| Synth Lab | `src/tools/synth/synth_lab.cpp` | playable demo synth: LMMS lower/upper key rows, two-octave on-screen keyboard, scope, ADSR/filter/LFO/FM/delay/arp, A4 tuning (440 default), transpose/octave, patch load/save | Alpha/WIP | `synth-lab-check`; demo synth only, OPX/PAD tabs and title EXTRAS card pending |
| Textwriter editor | `src/tools/textwriter/textwriter_editor.cpp` | textwriter lines/tags/choices with live scene preview | Alpha/WIP | `textwriter-editor`; no undo/redo, line-list editing, no tutorial |
| Physics editor | `src/tools/physics/physics_editor.cpp` | sandbox/applier tuning (world/content/EM/thermal/fluid) + JSON presets under `resources/tools/physics`; modal free camera (WASD + mouse look, Esc returns — the GFX editor's pattern; `GX_PHYSICS_FREECAM=1` capture hook) | Alpha/WIP | `physics-editor`; no undo, parameter surface, no guided workflow/tutorial |
| Camera rail editor | `src/tools/tour/rail_editor.cpp` (**gx_shell module**) | tour camera keyframes: grabs, t/pos/target/fov/bezier, play, JSON presets | Alpha/WIP | no shipped gate; module-side, no undo/tutorial |
| Background editor | `src/tools/background/background_editor.cpp` (+ shared `bg_panel.cpp`) | background palette/decomposer (shared body), preset files under `resources/tools/background`, the Background polisher entries, reaction pulses | Alpha/WIP | `background-editor`; tuning panel only, authoring loop incomplete, no undo |
| Sky editor | `src/tools/sky/sky_editor.cpp` | sky look parameters + the **ephemeris clock** (scrub/play), preset files, helpers overlay | Alpha/WIP | `sky-editor`; parameter panel, no undo |

### GFX editor guide (2026-11-08)

The reference GFX editor now has a step-by-step **F1/Help > Editor guide**
window covering the stage, selection/transform keys, panel layout, preset
save/load and camera/report routes. `GX_GFX_GUIDE=force` opens it for headless
coverage; `make gfx-editor-guide-check` pins the GFX-stage open and guide
trace. The completed Phase 1–5 rework is documented separately in
[`gfx_editor_rework.md`](gfx_editor_rework.md); this guide is an onboarding
layer.

### GFX editor narrow layout (2026-11-08)

The remaining low-severity Phase 1/4/5 debt is closed for the standard
captures. When the full scene header or selection row would not fit, they
shorten to **Pick models/lights** and **Frame** / **Free camera** with hover
tooltips instead of clipping. The preset path stacks **Browse** beneath
the field when the filename would be cut, so the 1024 inspector shows the
whole `resources/tools/gfx_showcase.json` path. At stage widths under 420 px
the shortcut footer keeps only the state line plus one short hint; at 150/175%
scale it yields the stage entirely.

`make gfx-editor-layout-check` proves the rows and the renderer-lab strip fit
at 1024x768 and 1600x900 for 100/125/150/175% scale (including all eleven
Expert labs) and that `resources/settings.json` is unchanged.
`GX_UI_SCALE=<1.0..1.75>` pins the scale for a headless run, and
`GX_GFX_LAYOUT_TRACE=1` emits the `GFX_LAYOUT` fit row. The left pane still
scrolls for its lower sections at the lean floor; that is expected, not
clipping.

The asset-browser grid keeps long model paths on one line with a trailing
ellipsis and a full-path hover tooltip, so they no longer clip at the cell's
right edge or wrap into the next row. `GX_GFX_ASSET_BROWSER=1` opens the grid
headlessly, and `gfx-editor-layout-check` pins every grid path to its cell
width and one line of text at 100/175%.

### Command palette (2026-11-12)

**Ctrl+P** opens the shared command palette from any scene (except while an
ImGui text field owns the keyboard). It is a thin view over the editor command
registry: type to filter, then Enter or double-click to run. The host registers
toolbar toggle, offline report, and open-GUI/GFX/theme/Theme Lab commands; an
active GFX editor contributes its preset commands. `GX_EDITOR_PALETTE=1`
opens the palette headlessly; `editor-input-check` pins the command list and a
double-click execution. The palette uses the same picker geometry and
ellipsis rules as the preset browser.

### Modal and notification stack (2026-11-13)

The shared picker, offline report and GFX dirty-close prompt now register in a
bounded modal stack (`gX_EditorModal_*`). The top ID is the input owner's modal
reason, so `EDITOR_INPUT: owner=modal reason=gfx.close` is observable rather
than inferred. The host draws short notifications from `gX_EditorNotify_*` in a
non-input, scale-aware corner area; workspace reset, save and dirty-block paths
post through it.

`GX_EDITOR_MODAL_TRACE=1` logs open/close and depth. `editor-input-check` pins
picker/report open and picker close, plus a modal veto of a host close;
`gfx-editor-layout-check` pins the dirty close prompt and workspace switch as
modal and close-guard vetoed; `editor-system-check` pins the notification area
inside 1024×768 at 100/175%.

### Input owner (2026-11-12)

The editor kernel now has one per-frame input owner
(`src/tools/editor/editor_input.{h,c}`): **modal > ImGui > native GUI > game**.
`gX_EditorInput_Update` combines the report, picker, host/tool, ImGui and text
probes in one place; call sites consume `CapturesMouse`, `CapturesKeyboard`
and `CapturesText` instead of recombining them. This covers native GUI mouse
and keyboard capture, gameplay binds, the character queue and the Ctrl+P text
guard. `GX_EDITOR_INPUT_TRACE=1` logs owner/reason transitions, and
`editor-input-check` pins title=game, GFX=imgui/tools, report=modal and
picker=modal. The remaining per-tool direct probes migrate incrementally; the
owner is a facade over the existing evidence, not a second event loop.

### Inter-editor workflow guard and F9 lifecycle (2026-12-24)

[`GX-I297`](ideas.md) high fixes close the editor-to-editor safety gaps found by
the December inter-editor audit:

- **One guarded switch path.** Every runtime `gX_Tools_Open*_Runtime` opener
  now goes through one switch helper. Selecting the already active editor is a
  no-op (dirty Textwriter/Synth/GFX state is not reset); switching to a
  different editor consults the close-guard registry before tearing down the
  outgoing editor, keeps the captured session origin for an approved switch,
  and checks module availability before any teardown. Host menus, workspace
  tabs, palette commands, title EXTRAS buttons, view/window toggles and
  headless env routes all dispatch through the same path.
- **GUI document guard.** The GUI editor tracks unsaved mutations in a new
  `gui.document` close guard, marks dirty on structural edits, property edits,
  drags, nudges, visibility toggles and undo/redo, clears on successful save,
  and vetoes close/switch/retarget/reload until the user saves and retries.
  Style refreshes and external markup reloads skip canvases held by an active
  GUI editor (`editLock`), so a Theme refresh cannot rebuild away edited
  elements or undo history.
- **Modal-safe palette.** The global command palette and shared picker refuse
  to open while another blocking modal owns input. The GFX dirty-close prompt
  reconciles its `gfx.close` modal registration if its popup disappears
  unexpectedly, keeping the preset dirty and the veto recoverable.
- **Theme document identity.** Runtime Theme reopen targets the active style
  path from `gX_GUI_Style_GetThemePath()` rather than always the default file.
  An explicit `gX_Tools_Theme_Open` for a different path must load successfully
  before the displayed destination/baseline changes; a failed explicit load
  preserves the current path, tokens, dirty state and baseline. A save from the
  reopened editor therefore writes the active theme file, not `theme.json`.
- **F9 and workspace lifecycle.** F9 on the title summons the toolbar without
  auto-opening a remembered workspace; persisted selection is restored only
  with `GX_EDITOR_HOST=1` (or explicit `GX_EDITOR_WORKSPACE`). Leaving an open
  toolbar while an editor is active routes through the guarded terminal close
  (saving a dirty veto and revealing the decision) instead of hiding the bar
  under a still-running editor. Switching to `Default` or deleting the active
  workspace ends the captured session and restores the origin scene. A closed
  GUI editor also stops drawing on the GUIPLAYGROUND scene (M7).

Headless controls for the same paths: `GX_EDITOR_SWITCH_EDITOR=<label>` exercises
the host menu switch, `GX_EDITOR_SWITCH_COMMAND=<id>` exercises command/palette
dispatch, `GX_EDITOR_PALETTE=<frame>` can schedule a late palette request after
a modal opens, and `GX_THEME_TEST_SAVE_ACTIVE=1` saves the reopened Theme
destination. `editor-input-check` and `editor-host-check` pin dirty GUI/GFX/
Synth/Textwriter switching, palette refusal over `gfx.close`, Theme path
identity, F9 remembered-workspace/active-close behavior and Default workspace
origin restore; `--test-only` adds `THEME OPEN IDENTITY`.

### Workspace panel registry (2026-11-12)

The editor host now owns a bounded C panel registry
(`src/tools/editor/editor_panels.{h,c}`). The GFX scene, inspector, asset
browser, shortcut footer and all eleven renderer labs are registered once with
an ID, label, group, default visibility and get/set callbacks. The active
editor menu is generated from that table instead of hardcoded flag checks, and
the `GFX`/`GFX Focus` built-ins seed the same masks.

Workspace masks persist in `gx_editor_suites.txt` as
`#v2|<name>|<editor>|<mask>`; legacy `name|editor|scene|inspector|labs` lines
still parse. **View > Reset Layout** restores the workspace's saved mask and
clears its per-suite `gx_editor_<suite>.ini` geometry, so a messy drag can be
undone without losing the workspace's panel choice. The host also exposes the
reset as the `editor.layout.reset` command for menus and the palette.

Headless hooks:

- `GX_EDITOR_STATE_DIR=<dir>` redirects suites, selection and per-suite ini
  files to a scratch directory (no repository writes).
- `GX_EDITOR_PANEL_TOGGLE=<id>[,<id>]` toggles registered panels after the
  pending workspace applies.
- `GX_EDITOR_LAYOUT_RESET=1` runs the same reset path after the toggles.

`editor-system-check` pins the 15-panel registry, the asset-toggle mask
round-trip across two runs, reset clearing the geometry and restoring the saved
mask, legacy suite parsing, and the `editor.layout.reset` command. Switching
or deleting a workspace also consults the GFX close guard: a dirty preset shows
the Save/Discard/Cancel prompt and the current workspace stays active.
`GX_EDITOR_SUITE_SWITCH=<name>` requests a switch headlessly, and
`gfx-editor-layout-check` covers both the dirty block and a clean switch.

### GFX preset picker (2026-11-12)

The inspector's **Load preset** button now opens the shared picker instead of
confirming the path already in the field. **Reload current** keeps the
confirming reload path, and **Browse** opens the same picker. Select a row and
press **Enter**, double-click, or use **Open**; accepting stages the path and
opens the existing replace confirmation. Paths are one-line ellipsized with a
full-path tooltip, and the picker scales with the tool UI (including 175%).

The actions are registered commands — `gfx.preset.load`, `gfx.preset.reload`
and `gfx.preset.save` — so menus, buttons and headless probes dispatch the
same IDs. `GX_GFX_PRESET_PICKER=1` opens the picker headlessly;
`GX_EDITOR_PICKER_TRACE=1` emits its geometry and row fit. `gfx-editor-layout-check`
pins the window inside the display and every row inside its cell at 100/175%.

The preset is also the first document-backed surface (GX-I043): model/light
history edits mark it **modified**, Save/load clear the flag, and the replace
confirmation warns that unsaved changes will be lost. Closing a dirty preset
from the host menu or the GFX editor menu is vetoed by
`gX_Tools_Gfx_CloseGuard` and opens a **Save and close / Discard and close /
Cancel** prompt. `GX_GFX_PRESET_TOUCH=1` and `GX_GFX_PRESET_CLOSE=1` expose the
state and guard to `gfx-editor-layout-check`, which verifies load clears the
flag and a dirty close prompts.

### GUI editor usability (2026-11-08)

The GUI editor's existing direct-manipulation workflow is now explicitly
covered instead of described as missing: click an element on the canvas to
select it, drag to move with the 8px snap/grid/guides, use the eight resize
handles, or nudge with the arrow keys. The left tree has a filter and
add/duplicate/remove; the right properties panel has plain-language tooltips;
Ctrl+Z/Ctrl+Y cover value and structural edits, Ctrl+D duplicates, Ctrl+S
saves, Esc deselects, and F1 opens the guide. First run also shows the
five-step tour. The Remove confirmation states that Undo restores the deleted
element, matching the actual history behavior.

### GUI editor transform, modal and host integration (2026-12-24)

The GUI editor flagships the first active-document host adapters and fixes the
remaining direct-manipulation/modality mismatches:

- **Composite transform parity (M3).** Picking, drag/resize deltas, the snap
  grid, drag guides, selection outline and all eight resize handles now use the
  same `gX_GUI_Canvas_ToBufferPoint`/`ToScreenPoint` center-pivot transform as
  the native canvas composite, including `canvasScale`, `canvasOffset` and
  `canvasAngle`; game->screen viewport conversion stays a separate final step.
  Wheel zoom anchors the buffer point under the cursor using the rotated
  center-pivot mapping instead of scaling from the top-left corner.
- **Modal isolation (M8).** `gX_EditorInput_ModalOwned()` covers foreign
  blocking chrome (the modal stack, picker and offline report) for disabling
  editor panels and document menus; `gX_EditorInput_PopupOwned()` also covers
  any ordinary ImGui popup (menus, combos, color pickers and modal popups) so
  GUI and Theme shortcuts (undo/redo, duplicate, delete, nudge, save, F1) and
  canvas gestures are suppressed without disabling the popup's own widgets.
  Per-widget property/token edits capture one pre-mutation undo snapshot and
  commit it only when a real change occurs, coalescing continuous gestures.
- **Host Save/Undo/Redo adapters (X2).** The active GUI document exports
  `gX_Tools_Editor_CanSave/SaveRequest`, `CanUndo/Undo` and `CanRedo/Redo` to
  the host. Host File > Save and Edit > Undo/Redo and the matching palette
  commands (`editor.save`, `editor.undo`, `editor.redo`) are enabled only when
  the GUI document supports them; Save uses the existing overwrite/refusal
  request and Undo/Redo use the canvas-generation-bound history. The host
  Shortcuts window now builds its shortcut rows from currently enabled
  commands instead of a fixed four-line list. Save As remains a disabled
  placeholder for a later document dialog.
- **Edit workflow and undo order.** Arrow-key nudges push their pre-move undo
  snapshot before mutation (matching add/remove/duplicate), so an actual nudge
  can be undone and redone. `gui-editor-check` now runs a real nudge →
  Ctrl+Z → Ctrl+Y → Ctrl+S → reopen → compare workflow and host
  `editor.undo`/`editor.redo`/`editor.save` dispatch; `editor-input-check`
  pins Ctrl+Z suppression behind both the report and palette modals.
  `--test-only` adds `EDITOR TRANSFORM ALIGNMENT` at 0.5×/1×/2×, pan and
  rotation for center/corner mapping, handle hit positions, zoom anchoring and
  a displayed-center drag. `GX_EDITOR_COMMAND_SEQUENCE=<frame:id;...>` is the
  headless command dispatch hook used by the GUI workflow gate (restricted to
  safe editor document/layout commands).

An independent GPT-6.3 Astra read-only review drove a follow-up hardening pass:
retargeting a canvas now clears the opened markup/save identity so Save cannot
overwrite the original file from a different canvas (host Save stays disabled
until an explicit export path is entered), and the Canvas menu edits a
temporary target index so the dirty guard can reject invalid/dirty retargets.
All eight resize masks match their handles with selected-handle priority;
handle hit-testing uses the displayed screen-space squares, left/top resize
clamps keep the opposite edge anchored and untouched dimensions stable, and a
zero-movement click never snaps or clears redo. Canvas replacement is bound to
a live `USED` target slot and its build generation: stale pan/drag/property
gestures are canceled (fresh press/release required), old solo DRAW masks are
discarded without touching replacement elements, preview zoom/pan resets to
the replacement's own transform, selection/history/pending operations clear,
edit locking is re-established, and unrelated save/overwrite authority is
invalidated; missing or recycled slots clear authority immediately. A
displaced dirty document reports a toast and clears its dirty/history state.
Explicit File > Reload canvas preserves same-document save identity only when
the GUI refresh pass confirms that build and, for authored documents, a MARKUP
dispatch comes from the captured document path, matches the pre-refresh base
generation, and confirms the resulting build generation; mismatched or
non-markup dispatches revoke in-place authority, while runtime scene-template
reloads keep separate semantics. A first save establishing authored identity
also cancels pending deferred reload intent. Rejected reloads that leave the
canvas unchanged keep prior selection/history/solo state and cancel pending
authority; a successful foreign rebuild that fails ownership validation clears
those states during synchronization while revoking authority. Deferred
refreshes remain pending without a frame timeout and a document edit cancels
the pending reload instead of later discarding that edit. Pending editor
reload intent is separate from shared `canvas->refresh` producer state, so
cancelling an editor reload preserves independent engine refreshes and
close/retarget leaves no editor refresh behind. Opening an empty target locks
in-place saving until an actual build notification confirms the expected
markup template (runtime placeholders use explicit intent for the first
successful template build, any template id); rejected builds and edits revoke
the destination, while an intentionally empty authored file already built on
the markup template establishes immediately for legitimate empty-document
saving. Deferred-open requests bind authored attachment to a markup-template
dispatch from the matching registered source path and validate its recorded
generation against the live canvas before attaching; clear/competing
notifications discard readiness. Fallback recovery is restricted to the
playground target and uses transactional markup replacement instead of
appending to placeholders, with inactive/removed target slots rejected before
staging, and a waiting editor exposes only a waiting/close surface. Deferred startup cancels on terminal close or a new runtime opening.
Failed runtime openings validate the canvas before session capture or roll
back a newly captured session. Pending reload intent validates live slot
ownership and the base generation before any refresh work. Save-path widgets are scoped by
document epoch, active editor-panel text input and editor modals are reset
while foreign active widgets are preserved, and overwrite confirmation binds
to its captured destination. `EDITOR RELOAD CAPTURE tests`
and `editor-input-check` `reload-pan`/`reload-solo`/`scene-response` rows pin this lifecycle (the last through a real `GX_TOOLS_TEST_SCENE_RESPONSE_FRAME` TitleGX scene response).
Unbuffered canvases use
identity mapping and refuse view gestures; saved base scale is immutable,
degenerate transforms reject picks/handles, and the editor view transform is
applied in `gX_Tools_Editor_PreDraw()` before native canvas compositing while
preserving non-uniform base scale and rotation. Foreign modals disable panel
editing and document menus; foreign modals and ordinary ImGui popups both
suppress shortcuts/view gestures and cancel active canvas drags. PreDraw view
input resolves
current-frame pointer ownership (`gX_Tools_ImGui_PointerOwnedAt`) against live
ImGui window rects and active items instead of the previous frame's
`WantCaptureMouse`. Property and Theme token widgets snapshot pre-mutation
state per widget only on change, coalescing active drags/popups; Theme reset
actions share one baseline-diff implementation, no-op resets preserve redo,
successful opens clear history only after the replacement succeeds, and group
reset buttons have unique ImGui IDs. The workflow gate checks exact
intermediate undo geometry with a save witness and exact redo/reopen geometry;
`editor-input-check` pins report/palette redo preservation with exact geometry
and Theme normal-vs-modal token/dirty restoration; `--test-only` pins
degenerate base scale, screen-space handles at 0.5×/4×, rotated center drag,
off-grid click snap/redo preservation, resize origin clamps and fixture
history restoration. The GUI and host Edit menus are no longer duplicated
while the host bar is visible.

### GUI editor Properties, serialization and coordinates (2026-12-24)

[`GX-I300`](ideas.md) completes the Properties inspector and closes the
remaining coordinate/persistence review findings on the GUI editor:

- **Authoring surface.** `src/tools/tools_ui_id.h` adds a small RAII
  `ToolsUIIdScope` helper; Properties wraps every section, module row and
  multi-module text block in scoped IDs, removing the
  `CollapsingHeader("text")` / `InputText("text")` collision and similar
  repeated-row collisions. Properties now edits name, description, class,
  style, geometry, color, scale, rotation, visibility, layer, corner radius,
  tag, all editable state/render flags, per-module text fields, box-model
  margins/flex and container layout settings. Elements without text expose an
  **Add text module** action; multi-module elements add/remove modules
  undoably. Label/button presets create default text modules, and the
  Container preset creates its layout module.
- **Persistence contract.** The markup schema gains optional property fields
  (`description`, text color/offset/spacing/line-spacing/wrap/SDF/auto-shrink/
  draw flags, transform scale/angle, state/render bitmasks, margins, flex,
  tag, corner radius) gated by presence flags (`textPresent`,
  `transformPresent`, `statePresent`, `renderPresent`, `colorPresent`,
  `extrasPresent`) so explicit zero/false values and empty text modules
  round-trip while older markup files keep their defaults. `gX_MarkupElement`
  rebuild applies the same values; textures/shaders keep their stable path
  strings. Derived text `length` and `colorOriginal` stay in sync with
  Properties edits. Texture/shader type names rebuild as their real types.
  Rich snapshot round-trip coverage checks fractional/non-8-divisible grid
  coordinates, transparent color, empty text modules, transform, state/render
  flags and all new fields.
- **Save honesty and authored round-trip.** In-place saves resolve paths
  canonically before the overwrite check. Authored markup round-trips through
  the live canvas: root `css`/`script` paths stay on the canvas even when the
  stylesheet cannot load, container children rebuild from layout capture IDs
  with `display`/`justify`/`align`/`gap`/`padding`/`wrap`, container and leaf
  `onclick` handlers recover their script from owner-scoped callback data, and
  single texture/shader paths survive even when the resource is missing.
  Saves to a separate path write the same representable markup snapshot and
  keep the opened document dirty; new document paths are adopted only on a
  successful save, and dirty state clears only for the opened document.
  Genuinely unrepresentable live runtime modules (animations, attributes,
  colors, models, shapes, sounds, timers, text inputs, non-markup callbacks,
  multiple layout/texture/shader modules or multiple stylesheets) refuse an
  in-place save with a visible error without touching the file. Multi-text,
  negative/zero-size, over-128 or invalid nested captures also refuse without
  touching the file; an existing in-place target that cannot be parsed as
  markup is rejected as unverifiable rather than overwritten.
- **Coordinates and history.** Picking follows the canvas draw order and live
  slots; the element tree lists live slots in topmost draw order rather than
  dead heap holes. Editor picking, handles, resizing and overlay follow the
  element-local scale (and texture rotation) around the rect center; resize
  snapping anchors the dragged edge; keyboard nudge moves only the pressed
  axis without snapping the other axis; the release frame applies its final
  delta; MMB pan keeps ownership across ImGui panel crossings; the docked
  right inspector reserves its width through the viewport right inset. Undo
  cancels an active drag and temporarily removes solo visibility before
  capturing/restoring snapshots so transient DRAW masks never enter history.
  Selection overlay geometry is snapshotted before panel mutations so the
  outline always matches the canvas frame that was just painted.
- **Tests.** `--test-only` adds `EDITOR LIFECYCLE tests` and extends snapshot
  round-trip, history isolation, save isolation and transform alignment
  coverage (dense heap growth/hole-reuse duplicate identity, Properties ID
  balance, layer-order pick, solo/drag undo, normalized path/dirty export,
  multi-text/negative refusal, edge snap, release endpoint, local scale/rotation
  pick+handles, pan ownership). `gui-editor-check` verifies saved property
  contract flags and exact reopen persistence across all authored fields.

### GUI editor tour scale (2026-11-09)

The first-run tour card scales with the tool UI at 100–175%; its Back/Next/
Skip row lays out only the buttons that exist, so the first step cannot push
Next off the card. `gui-editor-check` pins the card size and button right
edges at 100% and 175%. Dense title EXTRAS cards keep their maturity
description for pointer hover but do not draw a focus tooltip over the next
grid row. The Settings scale slider is labeled **Tool UI**.

### GUI editor canvas lock (2026-11-12)

The editor canvas starts **locked**: left-drag cannot select, move or resize
elements; the wheel zooms (0.5–4×) and middle-drag pans. The toolbar
**Unlock** toggle enables element gestures and changes to **Lock**; **Fit**
resets the editor-local view. The view is restored when the editor closes, so
the runtime canvas is never left zoomed. Wheel/pan gestures are confined to
the free viewport: scrolling the tree, Properties, host chrome or the report
form never moves the canvas. The toolbar wraps its action row at 100–175%
text scale, and the status strip grows with the scaled text so both stay
inside the left dock.

The editor state model is explicit in the gate: `closed -> open (locked) ->
unlocked -> locked -> close -> closed`, and a reopen starts locked again with
a restored runtime transform. `editor-system-check` pins the default lock,
unlock/lock toggle, zoom state, view reset, toolbar/status overlap at 100%
and 175%, report action-row fit, report open/close/reopen, host open/close,
Theme Lab Back and title return.

Closing the GUI editor must hand native GUI input back. The panel X works at
its real title-bar hit box; the host Window/File close paths keep the host
alive just long enough for the invoking menu to close, then hide it.
`gX_EditorHost_Active` only captures while an editor is active, and ImGui
capture is ignored when no ImGui frame was drawn recently. `editor-input-check`
pins both the X close and host-menu close followed by an OPEN GFX click. The tool/lab Back path is also pinned to not
flash the whole frame to black; scene switches keep the global transition fade.
Materials Lab and Shader Lab native Back buttons and Escape/East close their
preview through the same deferred, canvas-generation-validated teardown, and
`editor-system-check` pins native Back and Escape returns to the title
<!-- [ai: idea=GX-I307, reason="document deferred lab Back/Escape teardown"] -->.

Saves honor the same harness guard as the other editors: a gate-launched run
with `GX_NO_SETTINGS_SAVE=1` refuses to write shipped markup. The headless hooks
(`GX_TOOLS_SELECT`, `GX_TOOLS_FILTER`, `GX_TOOLS_SOLO`, `GX_TOOLS_ADD`,
`GX_TOOLS_REMOVE`, `GX_TOOLS_UNDO`, `GX_TOOLS_REDO`, `GX_TOOLS_SAVE`,
`GX_TOUR=force`) make this testable without a human:

```bash
make gui-editor-check
make editor-system-check
make editor-input-check
```

`editor-system-check` is the cross-editor lifecycle gate: it verifies toolbar
activation for the theme/sky/background/textwriter editors, close/reopen for
every editor and lab, Shift+F10 report opening (with plain F10 still reserved
for the console), and that closing Theme Lab, Materials Lab, Shader Lab or the
theme editor returns to the title, including Materials Lab/Shader Lab native
Back and Escape closure. It also pins toolbar/status overlap at
100%/175%, the theme panel below the host workspace tabs, the report form's
action row at 175%, the report Reset control, report/host/canvas state
transitions and the Theme Lab **Back to title** route and a no-black-flash check for that route.
It runs in the full audit matrix.

`editor-input-check` is the input-arbitration gate. It verifies that a wheel
or middle-drag over an ImGui panel does not zoom or pan the canvas, that the
same gestures do work in the free viewport, that a click on an ImGui form
cannot activate a title button underneath, and that arrow keys during text
entry do not move native GUI focus. ImGui capture is read from the previous
frame's `WantCaptureMouse`/`WantCaptureKeyboard`; the host and report probes
cover the first frame of an overlay. It runs in `check-fast` and the quick
tier. The floating theme editor starts below the host workspace tabs (including
175%) and caps its width so its preview and Back route remain visible; closing
the last runtime editor hides the host workspace strip.

### v0.42.0 dogfooding fixes (2026-11-08)

The published-beta dogfooding pass found three editor route defects, fixed here:
`--tools <markup>` now defers its first open until the markup canvas is built
and reapplies the template once if the clean playground default build races it
(the shipped demo shows `bg`, `hello`, `stripe` and `gradient` instead of a
blank canvas with `UNKNOWN (hidden)` rows), the element tree falls back to
authored text and the generic `element` type instead of bare `UNKNOWN`, and
`--theme-editor <path>` now loads ImGui before opening so its panel is visible
like the `GX_TOOLS_OPEN=theme` runtime route. `gui-editor-check` pins the
deferred open and named demo rows; `editor-host-check` pins the CLI theme
panel. The GFX guide and Y2K OSD/pause-layout fixes are recorded in the
[rework](gfx_editor_rework.md#narrow-layout-polish-2026-11-08) and
[console](console_240p.md#presets) docs.

The v0.42.2 follow-up removes the floating-tool dock gutter: sky, background,
wavetable, textwriter and physics keep the scene full-width and float their
panels, while the GUI/GFX/theme/module editors still dock. `--tools` with no
value now fails closed instead of consuming the next flag, and the GUI
playground switch no longer logs expected renderer/scene/camera failures.
`editor-host-check` pins the floating sky-editor route; `cli-check` pins the
missing-value error.

Tier separates maturity from coverage:

- **alpha/WIP** — a usable preview; the workflow may be incomplete, and gates
  may still exist (the gate column says what is covered).
- **beta** — workflow-complete for its stated use, gate-covered and documented.

The GFX editor is the only beta editor. The tier ships with the tool: the
EXTRAS cards carry the `gX_Tools_Status` description (hover/focus tooltip)
from `src/tools/tools.c`, with `GX_TOOL_TIER_ALPHA/BETA`.

## Conventions (follow these for every new editor)

1. **Placement**: default build, Release `-Os` cold tier (tool UIs favor size;
   see the cold-tier set in `CMakeLists.txt`). Nothing lands on hot paths. The
   vendored Dear ImGui runtime (`src/tools/imgui/*.cpp`) is in the same tier;
   its GX-I017 recovery measured 278,144 B payload in Release, while Debug
   code generation is unchanged.
2. **Runtime**: one exclusive `s_runtime<Name>` flag in `src/tools/tools.c`;
   the opener `gX_Tools_Open<Name>_Runtime` loads ImGui, sets the flag and
   clears the other exclusive tools; `gX_Tools_Close_Runtime` resets every
   flag and calls the editor's shutdown hook; the panel draws from the
   exclusive chain in `src/tools/imgui/imgui_gx.cpp`.
3. **Open paths**: `--<name>-editor` (load time), `GX_TOOLS_OPEN=<name>`
   (automation/captures), and a title EXTRAS card (`titlegx.c` +
   `binding.c` handler). Update the unknown-value hint text when adding one.
4. **Data**: editor files live under `resources/...`; writes into shipped
   paths are refused while `GX_NO_SETTINGS_SAVE` is set (harness guard —
   `gX_RendererGFX_Preset_Save_New` and `gX_Synth_WT_SaveFile` are the
   precedents): gates must never rewrite what they verify.
5. **Gate**: engine-side data paths get unit tests in `--test-only`; the panel
   gets a `make <name>-check` open-path smoke registered in
   `scripts/audit_summary.py` (full tier).
6. **Docs**: this inventory + a tutorial once the editor has a real workflow
   (the theme editor precedent).

## Planned (ordered)

1. **Wavetable editor** *(landed 2026-10-12)* — synth wavetable authoring:
   slot select, generate/normalize, freehand waveform drawing, preview note,
   raw `.f32` load/save with the shipped-fixture guard. Gate:
   `make wavetable-editor-check` (both open paths) plus
   `syn_test_wavetable_save_round_trip` in `--test-only`.
2. **Textwriter editor** *(landed 2026-10-12)* — authors `resources/text/*.txt`
   through the live writer buffer: per-line editing with `>`-preview on the
   textwriter scene, a tag palette (colors/styles/ruby/font/jump/choice
   snippets), add/delete lines, a fixture list, and guarded save/load
   (`gX_TextWriter_SaveFileTXT`; shipped text paths are refused under
   `GX_NO_SETTINGS_SAVE`). Opened by `--textwriter-editor` (routes to the
   scene), `GX_TOOLS_OPEN=textwriter`, or its EXTRAS card. Gate:
   `make textwriter-editor-check` + the saver round-trip/guard tests in
   `--test-only`. EXTRAS is now a two-column grid (up to ten cards).
3. **Camera rail editor** *(landed 2026-10-14)* — tour camera keyframes:
   grabbable from the live camera, per-keyframe t/pos/target/fov/bezier
   editing, reorder/remove, play/stop, and JSON presets. **Placement decision
   (slice time): module-side** — the rail is shell-owned
   (`src/scripting/tour/tour_camera.cpp`), so the panel ships in `gx_shell`
   (`src/tools/tour/rail_editor.cpp`) under this file's module escape hatch:
   the default payload pays nothing, the exe owns only the open
   flag/card/CLI (`--rail-editor`, `GX_TOOLS_OPEN=rail`, EXTRAS card) and the
   module multiplexes its panels off the exe flags in the single tools-draw
   slot. Persistence (`Camera_Rail_Save/Load`, JSON under the tools tree)
   refuses shipped preset paths under `GX_NO_SETTINGS_SAVE`; a sample
   `orbit_sample.json` ships in the camera preset folder. Gate: the scripting
   gate (`make check-scripting`) pins the round trip, the guard and the
   module-drawn open path. EXTRAS now uses all ten grid slots.
4. **Background editor** *(landed 2026-10-14)* — the GFX editor's
   background panel was **extracted into a shared body**
   (`src/tools/background/bg_panel.cpp`, one control surface) that the GFX
   editor still embeds (its `GFX_BG_UI` marker is unchanged) and the new
   standalone editor draws directly. The standalone adds a preset workflow
   with a fixture list under the background preset folder (a sample
   `palette_showcase.json` ships), the **Background polisher** entries with
   per-entry reset, and **reaction pulses** (Pulse/Shake/Flash/Warp). Opened
   by `--background-editor` (routes to the background scene),
   `GX_TOOLS_OPEN=background`, or its EXTRAS card (eleven cards). Gate:
   `make background-editor-check` (both open paths with routing, the panel
   trace, the sample preset staying loadable) plus the existing
   `make gfx-background-check` for the shared GFX-hosted path.
5. **Sky/time-of-day + physics editors** — both landed. **Physics**
   *(landed 2026-10-13, author-built)*: `src/tools/physics/physics_editor.cpp`
   over the sandbox's tuning surface (`gX_ScenePhysics_Tuning` in
   `src/scene/physics.{h,c}`) — world (gravity/quality pin), content
   toggles, EM/magnets, thermal and fluid settings apply live; presets are
   JSON under `resources/tools/physics` (`GX_NO_SETTINGS_SAVE` refuses
   shipped paths; `GX_PHYSICS_PRESET=<json>` seeds a run). Opened by
   `--physics-editor`, `GX_TOOLS_OPEN=physics` or its EXTRAS card (routes
   to the sandbox). Gate: `make physics-editor-check` plus the tuning
   round-trip/live-apply/guard pins in `--test-only`. **Sky editor**
   *(landed 2026-10-14)*: the sky renderer's sun/moon/planet directions come
   from `gamedata.ephemeris`, so the editor drives the **ephemeris clock**
   (scrub/play at a speed, with a sun-elevation readout) plus the look
   parameters (density/hue/glow/contrast/altitude/turbidity/disks/stars/
   moon/helpers). New engine preset IO (`gX_RendererSky_Preset_Save/Load`,
   JSON; shipped paths refused under the guard) captures the look + the
   clock; a sample `sky_sample.json` ships. Opened by `--sky-editor` (routes
   to the sky scene), `GX_TOOLS_OPEN=sky` or its EXTRAS card (twelfth slot —
   the grid is full). Gate: `make sky-editor-check` + the preset round-trip/
   sample/guard pins in `--test-only`.
6. **Toolgun mode** *(landed 2026-10-15)* — a *second interaction mode for
   editors in general*, GMod-style: a crosshair at the screen centre, a
   blocky procedural viewmodel (no assets — a few primitives, a bob/sway and
   a recoil kick), primary/secondary fire act on whatever the crosshair ray
   hits, and the mouse wheel cycles tools. It rides the existing modal free
   camera — the mode *is* the free camera plus the gun, so `Esc` leaves both
   in one step — and lives in the tools framework (`src/tools/toolgun.{h,c}`,
   `gX_Tools_Toolgun_*`: open a tool table, step the input each frame, draw
   the overlay from the host's 2D pass), so every editor that adopts a free
   camera can adopt this with one call. First adopter: the physics sandbox
   (**Toolgun** button or `GX_TOOLS_TOOLGUN=1`), whose aimed actions are the
   `gX_ScenePhysics_Tool*`/`AimAtModel`/pin surface — grab (spring drag on
   the aim ray), remove, and the magneto-style extras: freeze (dynamic/
   kinematic), heat, impulse and pin (ball joint to the static frame; RMB
   releases, `R` releases all, `K` draws them). The sandbox's own mouse
   interaction stands down while the gun owns the buttons (its keys keep
   working). Gate: `make physics-editor-check` (a toolgun leg asserts the
   mode opens, hands the mouse input over and renders a capture) plus the
   headless toolgun/scene suites in `--test-only`. The GFX editor (author
   WIP) adopts the same mode after the physics path proves the surface.

## Placement policy

Editors ship inside the binary by default (identity: `tooling_scope.md`) and
pay the lean gate — a new editor lands cold-tiered with a reviewed bump when
it doesn't fit. The dynamic-module route (`docs/dynamic_modules.md`,
`gx_shell.so` precedent) is the escape hatch for authoring surfaces that
should *not* ship; decide per editor at slice time, not up front.
