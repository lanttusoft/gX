<!-- [ai: idea=GX-I323, reason="normative GUI/theme root contract and front-end consistency plan"] -->
# gX GUI Root Canon

Status: **normative in-repo front-end and theme contract; partially
implemented.** This document defines who owns GUI visual and interaction
decisions, which token and component recipes every native template shares, and
what evidence admits a front-end change. It is not a formal proof, a release
receipt or a certification claim. An implementation gap does not relax the
rule; record the gap instead of silently redefining the contract around a
fallback or historical layout.

**Revision:** `537da442`, 2026-12-26, stacked on the remediation through
GX-I321. Dated evidence:
[December template audit](gui_template_audit_2026-12.md),
[visual audit](gui_template_visual_audit_2026-12.md),
[current-state audit](gui_template_audit_2026-12-26.md) and
[low-level runtime audit](gui_low_level_audit_2026-12-26.md).

## 1. Scope and precedence

This is the root contract for the native canvas GUI and its shared front-end
theme. It owns cross-template invariants: token roles, hierarchy, composition
rhythm, component appearance and admission requirements. Specialist documents
own their details:

| Document | Authority |
|---|---|
| [Front-end design specification](frontend_design.md) | Historical art direction and opt-in surface/effect rationale; its dated motifs remain historical notes |
| [Visual backlog](gui_visual_backlog.md) | Shipped gradient, text-shadow, outline, SDF depth, glass and cursor-light tokens and their gate constraints |
| [Accessibility](accessibility.md) and [visual accessibility audit](accessibility_visual.md) | Contrast floors, reduced motion, scaling constraints, focus visibility and known limits |
| [GUI testing](gui_testing.md) | Capture, trace, interaction and theme gate contracts |
| [Theme editor tutorial](theme_editor_tutorial.md) | Runtime token editing, baseline and dirty-guard behavior |
| [Template audit](gui_template_audit_2026-12.md) and [visual audit](gui_template_visual_audit_2026-12.md) | Dated 2026-12-25 findings; superseded status is tracked in [ideas](ideas.md) |
| [Current-state audit](gui_template_audit_2026-12-26.md) and [low-level audit](gui_low_level_audit_2026-12-26.md) | Dated 2026-12-26 findings R1–R10 and LL-01–LL-15 |

For a conflict about front-end ownership or consistency, this document takes
precedence. For a detailed rendering effect, transition or contrast
measurement, use the specialist contract. Dated audits are evidence, not a
live defect list; check [ideas](ideas.md) and current source before carrying a
finding forward.

**Evidence notation:** *implemented* means the named path contains the
mechanism; *partial* identifies a narrower implementation or outstanding
boundary; neither means every theme, scale, driver or failure was tested unless
qualified. Source anchors are relative to `src/gui/` unless stated otherwise.

## 2. Canonical owners

| Decision | Authoritative owner | Consumers may not substitute |
|---|---|---|
| Token names, defaults and semantics | `resources/style/theme.json`, companion `theme_high_contrast.json`/`theme_color_vision.json`/`theme_blueprint.json`/`theme_aero.json` under `resources/style/`, C fallbacks and schema terms in `style.c`, and the `gX_GUI_Style_*` APIs | A template-local color, font size or theme copy |
| Widget appearance and behavior | `builder_widgets.c` builders and the element-template registry | A per-template button, slider, toggle or list reimplementation when the shared builder can express it |
| Element rendering and draw order | `element/element.c`, `element/*` modules and `canvas.c` draw/composite order | Template-local z-order assumptions, immediate draws interleaved with deferred batches, or raw rounded-rect workarounds |
| Layout rhythm and composition recipes | This canon plus template-local grid placement | Ad-hoc margins copied from another template without preserving the role recipe |
| Interaction, focus, modal and binding semantics | `update.c`, `binding.c`, `respond.c`, `element/data.c` and input routing | Template-local focus flags or backend mutation of persisted fields without dirty/lifecycle handling |
| Navigation and return identity | The owning template plus `binding.c` route tables | Duplicate numeric view IDs or independent teardown sequences |
| Fixture and diagnostic exceptions | `scripts/style_lint.py` allowlist plus documented fixture contract | Normalizing a diagnostic specimen into production styling |
| Front-end admission evidence | The gates and focused tests in §9 | A screenshot that looks right alone, or an undocumented raw literal |

## 3. Token authority and theme plan

### 3.1 Token groups and roles

The default palette ships in `resources/style/theme.json`; opt-in variants are
`theme_high_contrast.json`, `theme_color_vision.json`, `theme_blueprint.json`
and `theme_aero.json`. `style.c` resets C defaults before applying JSON so a
sparse theme inherits every missing group. Existing groups own these roles:

| Role | Authoritative tokens | Rules |
|---|---|---|
| Canvas and base ink | `a11y.surfaceCanvas`/`textOnCanvas`, core text tokens | Whole-canvas backdrops and default readable ink; templates never paint a raw background literal |
| Panel and card surfaces | `title2.savePanelBg` (modal shell), `escape.panelBg`, `a11y.surfaceOverlay`/`surfaceRaised`/`surfaceSunken` | Use a paired `textOn*` token. Cards and inset controls choose one surface role per region; do not alternate surfaces arbitrarily within a group |
| Structural accent | `blueprint.accentColor`, `latticeColor`, `inkColor`, `latticeAlpha`, `latticeCell` | Accents identify headers, focus/selection, slider fill and blueprint lattice. Ink is used for contrast against accent fills, not body copy on dark panels |
| Semantic actions | `title2.*` menu/action pairs, `escape.buttonBg`/`closeBg`, `backBg`/`backText`, `buttonText` | Primary action receives the strongest accent treatment; secondary actions stay quieter; Back keeps its dedicated pair |
| Overlays and hints | `escape.dimOverlay`, `escape.panelBg`, `escape.titleText`, `escape.hintText`, `a11y.surfaceSunken` + `textOnSunken` | Hints sit on a stable dark backing; modal dims use the shared overlay token |
| Status and telemetry | `shared.hpGreen`, `alertRed`, `accentGold`, `accentCyan`, `panelDark`, `textDim` | Status color always carries a text/shape cue; telemetry pairs label/value tokens rather than using one uniform string |
| Typography and effects | `core.*Size`, `a11y.typeLineHeight`, `textShadow`, `textOutline`, `surfaceDepth`, `glass`, `cursorLight` | Effects are opt-in theme tokens; default theme keeps flat surfaces, no glow and no cursor light. Motion follows `a11y.motion*` and reduced-motion snap |

### 3.2 Theme principles

1. **Tokens before literals.** Production templates, shared builders and shared
   overlay/helper code use theme tokens, paired accessibility tokens or named
   color macros. Raw RGBA literals are permitted only in documented diagnostic
   fixtures, authored lab specimens and CSS-cascade demonstrations covered by
   `scripts/style_lint.py`.
2. **Pair by surface, not by trend.** A foreground token must be chosen for the
   surface the text actually sits on. When imagery or a shader varies behind
   text, place the text on a stable dark plate/caption strip or resolve
   contrast by luminance; never select ink against a different surface than the
   one painted.
3. **Hierarchy is semantic.** Selected/accent, primary, secondary, destructive,
   disabled and focused states keep distinct treatments across templates. Color
   never carries state alone: add the explicit marker (`*`/`(` etc.), label,
   position or outline.
4. **Defaults stay intentional.** The default theme is flat blueprint-indigo
   with restrained button gradients. Glass, metallic depth, cursor light, text
   shadow/outline softness and alternative palettes are opt-in theme choices,
   changed only with explicit owner approval.
5. **Token additions are contracts.** Adding or renaming a token requires:
   C default in `style.c`, schema term, `theme.json` default, relevant opt-in
   theme values, paired contrast use where text-bearing, no silent default
   visual change and focused gate evidence. Tokens with no real consumer are
   not kept as hypothetical palette entries.
6. **Theme variants preserve roles.** High-contrast maximizes separation and may
   opt into text outline; color-vision keeps luminance/cue distinctions; the
   blueprint palette swaps title/gallery identity while keeping structural
   roles; Aero demonstrates opt-in glass/depth/cursor light. Every variant must
   pass the same layout, contrast and interaction contracts.

### 3.3 Refreshing Settings and future surfaces

The Settings visual refresh and follow-up template work apply this canon using
existing tokens first: cards on quiet paired surfaces, accent header markers,
compact segmented level selector, shared slider rail/thumb from the widget
builder, aligned action/footer groups and a single binding card. New tokens are
not required merely to restyle a layout.

## 4. Typography and information hierarchy

| Role | Scale / treatment | Rules |
|---|---|---|
| Page or modal heading | `title2`/`escape` heading tokens, roughly 20–24px or `bodySize * 1.5` in overlays | One per surface; centered or left-aligned consistently within the surface. No unrelated competing display line |
| Wordmark / identity | Title font (`titlegx_MenuUseTitleFont`) | Reserved for TitleGX identity/help headers and ThemLab mockup; never for dense controls or values |
| Card/section heading | Small uppercase pixel label around 13–14px with accent marker/rule | One rhythm inside cards; no full-width bright rule competing with the panel frame |
| Primary/action label | `buttonText`/paired action token, shared `smallSize`, auto-shrink where fixed | Must fit with usable side padding; longest label sets the family scale |
| Control label and value | Shared `gui.style.smallSize` on paired control surface | Values must not overpower labels; label/value share a baseline or aligned column |
| Technical value / telemetry | Small scale, distinct value column/token | Meaningful precision; avoid three-digit noise when a unit/compact form is clearer and compatible with preserved contracts |
| Caption / cue / hint | 10–12px, paired `textOnSunken`/overlay token | Hints and captions stay subordinate and sit on a quiet backing; no bare faint text over variable imagery |
| Close glyph | One shared box/scale (`bodySize` on overlays) centered optically | Overlays share close placement and clearance from copy |

Fixed boxes must declare `autoShrink` where text may vary by theme/copy; no
component may depend on the historical 32px default text size. Line-height
follows `a11y.typeLineHeight`. Text wrapping/truncation must reserve terminator
space and measure actual wrapped lines; LL-01 is fixed (GX-I326) and Message
height/wrapping is measured from actual lines (GX-I330).

## 5. Grid, spacing and geometry

- **Authored grid:** Native templates compose on the 8×8 grid in a logical
  1024×768 reference space; `canvasBox` and builder dimensions own aspect fit.
  Buffered/direct canvases and logical RHI projection must agree for text,
  shapes and picking.
- **Panel frame:** Settings/modal shell uses the centered `.5,.5,7.0,7.2` panel
  with content inset `.8–7.2` (symmetric `.3` inset from the shell). The same
  inset applies to headers, cards and action rows.
- **Column grid:** Two 3.0-unit columns at `.8` and `.4.2` with a `.4` gutter
  (content width 6.4). Controls inside cards use a `.15` card inset, giving
  inner width 2.7; all rows in a card share that inset.
- **Vertical rhythm:** Use about `.10–.12` between related controls, `.14–.18`
  between cards/sections and `.14–.18` before the action/footer group. Do not
  leave adjacent outlined controls with near-zero gaps or large dead regions
  inside a single group.
- **Footer:** Main actions share the `.8–7.2` edges with equal inter-button
  gaps; Back and the version line share a footer row with centered vertical
  alignment. Binding-page actions and hint follow the same edges.
- **Geometry rules:** Controls keep full-row hit targets even when visual
  decoration (slider rail/thumb) occupies only part of the rect. Rounded corner
  radius follows theme `cornerRadius` (small, uniform); avoid pill shapes.
  Insets/travel account for thumb width at endpoints. Rightmost controls must
  not cross panel/card edges.

## 6. Component recipes

### 6.1 Panel and card

A modal shell uses `title2.savePanelBg` and the shared dim overlay. Inside it,
group related settings in cards on a quiet paired surface (`surfaceOverlay` or
`surfaceSunken`) with a compact accent marker and card heading. Cards replace
full-width white section rules where they already separate groups. Card content
uses the common inset and does not rely on outlines alone to show grouping.

### 6.2 Header and level selector

Page headers use a left accent bar plus heading, with a compact right-aligned
segmented level selector where presentation level applies. Selected segments
use the accent fill plus explicit marker; focused selection remains visually
distinct from chosen state. When an environment/editor override changes the
effective level, show the override/effective state without rewriting the
stored preference (R2).

### 6.3 Actions

Preserve the action families and their feedback contracts: Defaults/Reset Keys,
Key Bindings, Apply, Save, Back, overlay primary/cancel/destructive buttons.
Save receives the strongest accent, Apply/Key Bindings secondary, Defaults
neutral, Back its own token. Every fixed label uses auto-shrink and sufficient
inner padding. Save/reset/exit feedback and retry behavior remain observable;
destructive actions retain clear wording and keyboard/pad focus semantics.

### 6.4 Sliders and range controls

Sliders are interactive controls, not read-only numeric strips. Every slider
uses the shared builder recipe:

- paired sunken surface/text tokens and shared control-label scale;
- a persistent muted rail along the lower band (about 2–3px), accent-filled
  fraction and small bright rectangular thumb (about 8–10px) with a dark
  outline, or an equivalent visible treatment that survives every theme;
- endpoint travel inset by half the thumb width; identical pointer mapping for
  drag/click and keyboard/pad adjustment;
- full-row hit target, visible focus ring, meaningful value text and clear
  min/mid/max identification in grayscale.

Step/range controls share the same label/value alignment and rail/track
vocabulary where adjusted. The shared rail/fill/thumb (GX-I324) and the
ordinary 2D circle/spinner winding fix (GX-I327) are captured in live rows;
new ordinary 2D shape paths still require culling-aware winding and capture
checks.

### 6.5 Toggles, radios, steppers, dropdowns and lists

Shared builders own these appearances: paired surface/text tokens, explicit
`ON`/`OFF` or parenthesized markers, auto-shrink labels, and consistent focus
handling. Lists/tabs use paired surfaces, centered inset row text, three-row
visibility where specified (tolerance-aware row count, R8/LL-15), and preserved
drag/scroll capture across rebuilds (LL-05). Composite construction must bail
safely on allocation failure (LL-04), and registry entries must not outlive
their canvas (LL-03).

### 6.6 Overlays

- **EscapeMenu:** dim/glass panel per theme; centered heading at heading scale;
  action labels fit with side padding; close glyph uses shared overlay scale;
  keyboard hint is caption-scale on a quiet backing and vertically centered in
  its chip (R9); close fade-out runs across updates until alpha reaches zero
  before hiding, and renderer-direct draw sends the menu while its DRAW flag is
  set (GX-I333).
- **Dialog:** dimmed backdrop, opaque framed panel, wrapped title/body with
  deliberate spacing, bounded auto-shrunk actions; heading is the first content
  read after opening.
- **Message/toast:** compact content-sized panel top-anchored over a subtle
  backdrop dim with reserved close column, bounded wrapping/height measured
  from actual lines, opaque readable surface and an anchored layout that keeps
  competing title/menu controls quiet (R5, GX-I330). Toast replacement
  refreshes visible text.
- All overlays share one close-glyph box/optical center and clear
  Escape/East/Close routing and return focus. Gallery close (Back, Escape/East
  or tools closure) routes through the validated MaterialsLab/ShaderLab/ThemeLab
  owner and restores the originating EXTRAS card focus after the title rebuild
  (GX-I331).

### 6.7 Binding rows

Two eleven-row columns retain both key slots. Labels and key buttons share the
common card inset; labels are vertically centered and stop before the key
column; key labels auto-shrink; capture state is emphasized; Escape recovery
copy remains present; Reset Keys, Save, Back and the hint chip align to the
content edges.

### 6.8 Telemetry and diagnostics

Telemetry uses aligned label/value columns on a dark token panel with modest
foreground distinction (A14). Diagnostic fixtures intentionally differ:
GuiTester’s oversized type, gradients, overlaps and clipping specimens;
Example/Demo/Demo2/SDFT primitive surfaces; Scene’s transparent fixture;
ViewportGrid’s explicit unavailable tile identities; SynthVisKeyboard’s
performance overlay; and ThemLab’s specimen checker are preserved as fixtures,
not normalized into production templates.

## 7. Template conformance plan

| Template(s) | Role | Current canon status |
|---|---|---|
| TitleGX, Dialog, DebugDisplay, MaterialsLab | Player/overlay/technical surfaces | Conforming for audited items (A11, A13, A14, A8/A12 top row; GX-I334 rebuilt EXTRAS slot focus restore); preserve |
| Settings | Configuration modal + keyboard bindings | Refreshed on `feature/gui-settings-refresh` (GX-I324, pending publish): cards/header/level selector/shared slider rails+thumbs/binding card/effective-level override subtitle; direct-edit dirty baseline tracked (GX-I335, pending publish) |
| EscapeMenu | Pause overlay | Shared overlay hierarchy, sliders, hint centering and multi-frame close fade fixed (GX-I317/GX-I324/GX-I327/GX-I333/GX-I334); preserve |
| Message | Notification overlay | Top-anchored compact panel, backdrop dim, actual-line height and tall multiline containment fixed (GX-I312/GX-I330/GX-I334); preserve |
| ShaderLab | Effect gallery | Caption strips/top row (GX-I318) and centered lower-row columns (GX-I327) fixed; preserve |
| ThemLab | Live theme preview | Contrast, sliders, hero label, three-row list and visible spinner fixed (GX-I309/GX-I324/GX-I327); preserve |
| GuiEditor | Native canvas inspector | Rows/paging/sync and opaque paired sidebar surfaces fixed (GX-I310/GX-I316/GX-I329); preserve |
| GuiTester, Example, Demo, Demo2, SDFT, Scene, ViewportGrid, SynthVisKeyboard | Fixtures | Diagnostic contracts preserved; fix only shared runtime defects that affect them |

<!-- [ai: idea=GX-I327, reason="record R1 spinner winding and R3/R4/R8/R9 template conformance status in canon table"] -->

## 8. Front-end consistency rules

1. Shared components are implemented once in `builder_widgets.c`/element
   modules; templates supply content, layout and semantic tokens, not new
   widget glyph recipes.
2. New surfaces state their surface role, paired text token and spacing recipe
   before code. Copy states the user-visible outcome; avoid unexplained
   abbreviations and duplicate numeric labels.
3. Every interactive control is operable by mouse, keyboard and D-pad through
   shared admission/routing; focused disabled/hidden/locked controls receive no
   input (LL-10). Touch/hover/press/focus/disabled states remain legible in all
   shipped themes.
4. Layout changes preserve bounded boxes, text-fit evidence and dynamic
   visibility levels. No visual fix may silently alter persisted settings,
   default values, quality policy, presets, gates, plans, receipts or Lean
   budgets without explicit owner approval.
5. Rendering work respects buffer/direct/RHI projection, scissor/clip and
   deferred/immediate draw ordering. Slider rail/thumb and 2D shapes must be
   visible in captured canvases, not only in a direct backend path.
6. Fixture exceptions stay documented and allowlisted; production files do not
   inherit fixture literals.

## 9. Admission and verification

A front-end change is not complete until its affected gates pass:

- **Visual/layout:** `gui-layout-check` (text fit across templates),
  `gui-check` (template captures/identity), `gui-theme-check` (shipped themes
  contrast + pixels), plus effect gates when touching those tokens:
  `gui-shadow-check`, `gui-depth-check`, `gui-glass-check`,
  `gui-cursor-light-check`, `gui-pause-blur-check`,
  `gui-effect-contrast-check`, `gui-state-contrast-check`.
- **Interaction:** `gui-interaction-check` rows for affected template flows;
  `editor-input-check`, `gui-editor-check`, `editor-system-check` and
  `editor-host-check` when editor/host paths are involved.
- **Runtime correctness:** headless `--test-only` coverage for lifecycle,
  ownership, bounds, focus, text wrap/input and registry invariants;
  `sanitize-check`, `check-kernel-cpu`, `lean` and `static` suites for code
  slices.
- **Static evidence:** `scripts/comment_audit_check.py`,
  `scripts/code_lookup.py --write/--check`, API/symbol/sense/script-license,
  gates/version/plan/tools, `secret-scan`, `sbom-check`, plus
  `frontend-static-check` / `color_inventory.py` / `style_lint.py` /
  `font_inventory.py` when auditing palette or typography drift.
- **Evidence discipline:** preserve captures/logs privately in the dated
  workstream artifact directory; record exact commands/results in `ideas.md`;
  never claim a gate not run, and never describe a beta as certified.

Style-lint and inventory scripts remain advisory unless the owner approves a
strict gate change. New front-end slices should add focused tests (headless or
live `gui_interaction_check` rows) for every invariant they claim.

## 10. Open gaps and follow-up slices

1. **Shared slider affordance / 2D shape visibility (R1/A6):** shared slider
   rail/fill/thumb landed on `feature/gui-settings-refresh` (GX-I324, pending
   publish) and the ordinary 2D circle/spinner winding is fixed on
   `fix/gui-audit-polish` (GX-I327, pending publish); the ThemLab spinner is
   visible in the live capture. Any new ordinary 2D shape path still needs
   winding/culling verification.
2. **Settings full visual refresh:** cards, accent header, right-aligned level
   selector with override subtitle (R2), shared slider rail/thumb, Basic
   Advanced-options card, gold Save primary and grouped binding card landed on
   `feature/gui-settings-refresh` (GX-I324, pending publish); direct-edit dirty
   tracking (LL-09) is fixed on `fix/gui-low-level-interaction` (GX-I335,
   pending publish).
<!-- [ai: idea=GX-I324, reason="record Settings refresh and slider affordance progress in canon gaps"] -->
<!-- [ai: idea=GX-I335, reason="record Settings dirty tracking and slider/scroll interaction fixes in canon gaps"] -->
3. **Template polish:** ShaderLab lower row (R4), ThemLab hero label and
   three-row list (R3/R8/LL-15), EscapeMenu hint centering (R9) and the 2D
   circle/spinner visibility fix (R1) landed on `fix/gui-audit-polish` (GX-I327,
   pending publish); GuiEditor opaque paired sidebar surfaces (R7) landed on
   `fix/gui-current-audit-polish` (GX-I329, pending publish); Message
   top-anchoring, backdrop dim and actual-line height estimator (R5) landed on
   `fix/gui-message-layout` (GX-I330, pending publish).
4. **Ownership/navigation:** title view IDs, navigation helper and extras tool
   callback metadata were shared on `fix/gui-current-audit-polish` (GX-I329,
   pending publish); gallery close ownership for MaterialsLab, ShaderLab and
   ThemeLab plus EXTRAS card focus restoration landed on `fix/gui-lab-ownership`
   (GX-I331, pending publish). All current-state audit R1–R10 items are
   implemented on stacked branches pending owner publish approval.
<!-- [ai: idea=GX-I329, reason="record R7 sidebar opacity and R10/T18 title metadata progress in canon gaps"] -->
<!-- [ai: idea=GX-I330, reason="record R5 Message anchoring/dim and actual-line height in canon gaps"] -->
<!-- [ai: idea=GX-I331, reason="record R6/T12 gallery ownership and EXTRAS focus restore in canon gaps"] -->
5. **Low-level audit remediation:** High LL-01–LL-04 are fixed on stacked
   branch `fix/gui-low-level-highs` (GX-I326, pending publish), Low LL-15 is
   fixed on `fix/gui-audit-polish` (GX-I327, pending publish), Medium
   LL-07/LL-08/LL-10 are fixed on `fix/gui-low-level-mediums` (GX-I328, pending
   publish), Medium LL-13 is fixed on `fix/gui-sdf-unload-order` (GX-I332,
   pending publish), Low LL-14 is fixed on `fix/gui-escape-fade` (GX-I333,
   pending publish), and Medium LL-11 plus LL-14/GX-I330/GX-I331 review
   follow-ups are fixed on `fix/gui-review-followups` (GX-I334, pending
   publish); Medium LL-05/LL-06/LL-09 are fixed on
   `fix/gui-low-level-interaction` (GX-I335, pending publish); Medium LL-12 is
   fixed on `fix/gui-css-reload` (GX-I343, pending publish), restoring authored
   base fields before each CSS resolve so reloaded/removed declarations cannot
   stick, with headless reload/picking tests.
<!-- [ai: idea=GX-I326, reason="record High LL-01..LL-04 remediation in canon gaps"] -->
<!-- [ai: idea=GX-I327, reason="record R1/R3/R4/R8/R9 and LL-15 remediation in canon gaps"] -->
<!-- [ai: idea=GX-I328, reason="record LL-07/LL-08/LL-10 remediation in canon gaps"] -->
<!-- [ai: idea=GX-I332, reason="record LL-13 SDF unload-order remediation in canon gaps"] -->
<!-- [ai: idea=GX-I333, reason="record LL-14 EscapeMenu fade-out remediation in canon gaps"] -->
<!-- [ai: idea=GX-I334, reason="record LL-11 glass scope and review follow-ups in canon gaps"] -->
<!-- [ai: idea=GX-I335, reason="record LL-05/LL-06/LL-09 remediation in canon gaps"] -->
<!-- [ai: idea=GX-I343, reason="record LL-12 CSS base-restore remediation in canon gaps"] -->
6. **Low-level coverage follow-up:** GX-I344 adds headless transition
   interruption/clock/opted-out coverage, shared-path scroll-registry
   saturation/overlap capture tests and model/shape draw-order/picking metadata
   coverage on `test/gui-audit-coverage`; the slice also restores interrupted
   transition visuals and keeps one topmost scroll thumb capture. Docked direct
   SDF coordinates, live framebuffer/state witnesses and editor capture across
   scene reloads remain runtime verification gaps.
<!-- [ai: idea=GX-I344, reason="record low-level audit coverage-gap slice in canon gaps"] -->
7. **Native text dispatch follow-up:** GX-I345 adds the live
   `native-text-dispatch` interaction row on `fix/gui-native-text-dispatch`
   covering typed `GX_AI_INPUT` keys through click focus, commit sync, scripted
   Ctrl+A replacement and unfocused-input discard; production input fixes
   propagate scripted Ctrl to native key state for the action frame and stop
   key-only virtual input from clobbering mouse coordinates.
<!-- [ai: idea=GX-I345, reason="record native text dispatch follow-up in canon gaps"] -->
8. **Docked direct SDF coordinates:** GX-I346 maps immediate direct-canvas SDF
   boxes, corner radius, border width and cursor-light span into framebuffer
   pixels using the live viewport, maps cursor light through the shared input
   viewport, keeps buffered canvases in buffer coordinates, and adds the live
   `direct-sdf-docked` framebuffer witness (including direct override, cursor
   falloff and pronounced radius/border scaling).
<!-- [ai: idea=GX-I346, reason="record docked direct SDF coordinate remediation in canon gaps"] -->
9. **Viewport Y-origin reconciliation:** GX-I347 converts the top-down GUI
   viewport box to bottom-left GL/scissor pixels through
   `gX_Drawing_Viewport_GLRect`; `gX_Drawing_SetViewport` writes the converted
   Y into `drawinfo`/`glViewport`, renderer-direct present blits reuse the
   same conversion, and the top-down `viewportBox`/pointer mapping contract is
   preserved. Dock admission and cramped fallback include available height
   after the top inset, docked fitting stays in bounds before fallback, and
   direct SDF uses the same live framebuffer extents. Headless `GUI VIEWPORT
   ORIGIN tests`, the live `asymmetric-viewport-gui` row (docked 80px top inset
   across direct/buffered flat+SDF swatches plus an undocked direct-flat
   horizontal clip/pick) and the fresh-capture hosted GFX native pause-panel
   pixel witness cover the shared boundary.
<!-- [ai: idea=GX-I347, reason="record viewport/input Y-origin remediation in canon gaps"] -->
10. **Editor capture across canvas replacement:** GX-I348 binds editor
    gesture, solo, selection, history and preview transform state to a live
    `USED` target slot and its build generation. Replacement cancels stale
    pan/drag/property gestures, drops old solo masks without writing
    replacement DRAW flags, resets preview view and recaptures the new base
    transform, clears selection/history/pending operations, re-establishes
    edit locking, reports displaced dirty state, and invalidates unrelated
    save/overwrite authority; missing/recycled slots and stale ImGui
    text/overwrite modals are isolated by slot checks and document epochs.
    File > Reload canvas preserves same-document save identity only after the
    GUI refresh pass confirms the build; authored reloads require a MARKUP
    dispatch from the captured document path, a matching pre-refresh base
    generation, and source confirmation for the resulting build generation
    (mismatch/non-markup revokes authority; runtime scene-template reloads
    remain separate), and a first save establishing authored identity cancels
    pending deferred reload intent. Rejected, deferred, edited-during-deferral and scene
    clear/make cases are ordered without a frame timeout.
    Initial attachment locks in-place saving until the expected build is
    confirmed and revokes it on rejection/edits; intentionally empty authored
    files built on the markup template save normally. Deferred authored
    startup requires a markup build from the matching registered source path
    and validates its recorded generation against the live canvas before
    attachment; clear/competing notifications discard readiness, runtime
    placeholders use explicit first-successful-template-build intent, fallback
    recovery is a playground-only transactional swap that rejects removed
    slots, and waiting frames gate editor controls behind a waiting/close
    surface. Deferred-open requests
    cancel on terminal close/new opening, failed runtime opens stay inactive
    and session-free, and editor reload intent never clears an independent
    engine refresh flag. Headless `EDITOR RELOAD CAPTURE tests` and live
    `editor-input-check` `reload-pan`/`reload-solo` rows (including a
    hidden-slot positive control within the 0.75 RGB mean tolerance) cover the
    lifecycle. The runtime scene-response pixel witness is covered by GX-I350
    below.
<!-- [ai: idea=GX-I348, reason="record editor capture and preview ownership remediation in canon gaps"] -->
11. **Runtime scene-response replacement witness:** GX-I350 adds the
    development-only `GX_TOOLS_TEST_SCENE_RESPONSE_FRAME` hook, which switches
    the live scene to TitleGX through `gX_MainData_Switch` while the editor is
    open. The `editor-input-check` `scene-response` row compares the clean
    response, a hidden-slot positive control, and a stale zoom/solo/held-pan
    run at pinned capture frame 130, requiring ordered TitleGX response/build,
    mask, generation-matched stash drop, view reset and replacement traces,
    `save=0` destination clearing, no post-response pan acquisition or commit,
    and stale-vs-clean RGB delta below `0.75`; removing the solo generation
    guard makes it fail at the hidden-control delta.
<!-- [ai: idea=GX-I350, reason="record runtime scene-response replacement witness in canon gaps"] -->
12. **Model-glass canvas clip restoration:** GX-I351 saves the incoming
    `SCISSOR_TEST` enable and `SCISSOR_BOX` around model-glass pass zero's
    `gui.ping` target, restoring them after `EndTexture` before pass one so
    direct and buffered canvases keep painting inside `clipRect`. The live
    `gui-interaction-check` `glass-clip-restore` row cuts a GuiTester CSS
    swatch in half and verifies inside blue paint, non-blue outside paint
    matching the glass-off control within delta `2.0`, one balanced frame-70
    direct target scope returning `stack=0`, and one ordered frame-70 buffered
    nested restoration; the pre-fix reproduction and scissor-restore mutation
    leak the blue swatch outside the clip.
<!-- [ai: idea=GX-I351, reason="record model-glass scissor restoration in canon gaps"] -->
13. **Multipass shader target scopes:** GX-I352 removes the redundant
    `canvas->buffer.rt` reopen after each intermediate shader ping/pong target
    in `src/gui/element/shader.c`, relying on nested `EndTexture` restoration
    instead of leaking a target scope per pass. The live
    `gui-interaction-check` `shader-loop-scope` row uses the development-only
    `GX_GUI_TEST_SHADER_LOOPS` probe (exact `1`/`2` only; invalid keeps the
    default) to compare buffered one- and two-loop captures with matching
    shader/CSS pixels, frame delta `0.000`, balanced target counts, no stack
    overflow, and one ordered extra frame-30 nested restore scope returning
    cleanly; an invalid `3` control matches one-loop.
<!-- [ai: idea=GX-I352, reason="record multipass shader loop target-scope remediation in canon gaps"] -->
14. **Shader clipRect final pass:** GX-I353 preserves an active canvas scissor
    on the final shader quad while retaining the stale-state disable/restore
    guard for intermediate ping/pong passes and unclipped frames. The live
    `gui-interaction-check` `shader-clip` row clips the green shader row in
    direct, buffered and two-loop runs against clip-elsewhere controls,
    requiring green inside, non-green control background, matching clipped
    outside patches within delta `2.0`, balanced target scopes and one extra
    balanced nested restore scope for the two-loop clipped run.
<!-- [ai: idea=GX-I353, reason="record shader clipRect final-pass remediation in canon gaps"] -->
<!-- [ai: idea=GX-I354, reason="record canvas transform composite and picking witness in canon gaps"] -->
15. **Canvas transform composite and picking witness:** GX-I354 adds the
    development-only `GX_GUI_TEST_CANVAS_TRANSFORM=canvas,ox,oy,sx,sy,angle`
    probe (exact `strtol`/`strtof` parse rejecting index overflow, non-finite
    values, trailing junk and zero scales; invalid specs ignored) and the live
    `gui-interaction-check` `canvas-transform` row. With offset `(-50,40)`,
    nonuniform scale `(1.2,0.8)` and `25°` rotation on buffered GuiTester at
    pinned frame 30 (`GX_SHOT_READY_FRAMES=60`), four `(9,9,3)` color samples
    (green/blue blocks, near-right-edge blue sample and `plain` swatch) must
    move to their mapped affine positions and no longer match at old sample
    positions against identity, invalid controls must match identity within
    delta `0.75`, and click traces must show exactly one canvas/element-matched
    checkbox toggle for identity-centre and mapped near-edge clicks, zero for
    the old point, and one for an old-then-mapped sequence.
<!-- [ai: idea=GX-I355, reason="record batch shape paint ordering and inherited cull fix in canon gaps"] -->
16. **Batch shape paint ordering and culling:** GX-I355 flushes queued native
    draws with `gX_Drawing_Flush()` before each immediate RHI batch shape
    primitive in `src/gui/element/shape.c` and disables/restores cull face
    around the batch switch so element backgrounds cannot overpaint shapes and
    triangle/point geometry survives inherited 3D culling. The live
    `gui-interaction-check` `shape-paint` row captures GuiTester row 4b at
    pinned frame 30 with default, `GX_GUI_TEST_SHAPES_OFF=1` and invalid `2`
    runs: yellow circle and magenta triangle patches plus cyan line, red point
    and green bezier counts must appear in default and invalid frames; the
    shape-off control must match the authored `(40,40,40)` background patches
    and show zero line/point/bezier pixels; invalid must also match default
    within delta `0.75`.
<!-- [ai: idea=GX-I356, reason="record 3D native-queue flush and model/shape occlusion witness in canon gaps"] -->
17. **Model/shape occlusion and picking witness:** GX-I356 drains queued
    native raylib draws at the start of `gX_Drawing_Begin3D` before batch flush
    and RHI 3D setup, so GUI model elements and other immediate 3D draws are
    not overpainted by their queued element backgrounds. The development-only
    `GX_GUI_TEST_OCCLUSION` probe and live `occlusion-picking` row capture
    visible/hidden shape circle and cube model elements overlapping a clickable
    button at pinned frame 30: visible top paint blocks clicks, hidden and
    disabled top elements fall back to exactly one button click, shape/model
    patches verify yellow circle, cube `(204,204,204)` and authored
    backgrounds, and invalid mode matches baseline within delta `0.75`.
<!-- [ai: idea=GX-I357, reason="record renderer-direct dialog OK callback dispatch witness in canon gaps"] -->
18. **Renderer-direct dialog OK dispatch:** GX-I357 adds a development-only
    traced OK callback to the `GX_GUI_TEST_DIALOG=gfx` probe dialog and extends
    the live `renderer-direct-dialog` row with Resume-then-OK: background
    Resume stays blocked, one canvas/element-matched OK click leads to
    `dialog-ok`, menu `modal-close`, and one `dialog-probe-ok` callback event
    (`count=1`), with no `dialog-cancel`; pinned frame-240 OK-closed,
    Cancel-closed and menu-only baseline captures verify their close sequences
    and match within mean `0.5` / centre `1.5` (closed pair) and `2.0` / `4.0`
    (menu baseline, allowing the post-close focus highlight), alongside the
    dialog-open vs menu pixel check.
<!-- [ai: idea=GX-I360, reason="record text-input field clipping and canvas clip restoration witness in canon gaps"] -->
19. **Text-input field clipping and focus scroll:** GX-I360 clips text-input
    selection/text/cursor drawing to the element rect intersected with the
    canvas clip, restores the enclosing canvas clip after the nested field
    scissor, clamps padding for narrow fields so the caret fits, and scrolls
    focused text horizontally so the caret remains inside the field. The live
    `textinput-clip` row types a long value through `GX_AI_INPUT` into
    GuiTester `tiText` and requires no changed pixels outside the field,
    a single right-edge white caret column (scroll proof), later elements
    matching a tiny-clip control (canvas clip restored), enclosed glass/SDF
    elements differing from that control and matching the unclipped frame
    inside a larger enclosing canvas clip, and a partial-field clip
    intersection with `GX_GUI_TEST_TEXT_LONG=1` staying inside the
    intersection with a glyph-level change; disabling field clip, restore or
    scroll fails the row.
<!-- [ai: idea=GX-I361, reason="record text-input pointer caret placement, drag selection and persistent focus scroll in canon gaps"] -->
20. **Text-input pointer caret and drag selection:** GX-I361 maps pointer
    clicks and drags through canvas transforms, the shared draw layout and
    persistent horizontal focus scroll to UTF-8 byte boundaries; initial
    press requires current occlusion ownership, click and Shift-click anchors,
    drag extension outside the field, movement-gated and final
    release-coordinate sampling, masked password positions, selection
    replacement and scroll clamps for shrinking text join keyboard editing.
    The live `textinput-caret` row exercises interior/start/end click commits,
    bidirectional/partial and release-endpoint drag replacement, scrolled
    long-text suffix deletion, shrink clamp and stationary scrolled edge
    clicks; disabling pointer handling, scroll-aware mapping, scroll clamp,
    release sampling or the stationary guard fails the row.
<!-- [ai: idea=GX-I362, reason="record canvas clipRect focus admission and scroll-list input gating in canon gaps"] -->
21. **ClipRect focus and scroll-list admission:** GX-I362 rejects fully
    clipped elements from keyboard focus admission and cycles, prunes stale
    clipped focus, and requires wheel/thumb-press pointers inside an enabled
    half-open positive-area canvas clipRect plus positive overlap on candidate
    list/thumb and picking rects; layouts resolve before pending-focus restore
    and pruning. The live
    `clip-focus-scroll` row verifies clipped-away GuiTester controls are
    skipped during Tab cycling and ThemLab wheel/thumb runs stay put when
    clipped away while visible and unclipped runs scroll; headless `GUI CORE
    FOCUS MODAL`, `GUI CORE CLIP` and `GUI CORE SCROLL` pin admission,
    zero-area/edge rejection, partial overlap, pruning and wheel/thumb hits.
<!-- [ai: idea=GX-I363, reason="record measured UTF-8-safe ellipsis and literal-reference live witness in canon gaps"] -->
22. **Measured UTF-8-safe ellipsis:** GX-I363 replaces byte/average text
    truncation with measured codepoint-boundary fitting inside the rect for
    single-line, wrapped and hard-newline text; wrapped fitting covers every
    overwide line, multiline width uses the maximum individual line measure,
    and upstream wrapping preserves blank lines and pending-whitespace/newline
    boundaries while backing UTF-8 capacity clamps to complete codepoints,
    truncating as a prefix and reporting capacity loss. The live
    `text-ellipsis` row enables `GX_GUI_TEST_TEXT_ELLIPSIS=1` (exact `1`,
    Lean-guarded) to compare mixed-width/UTF-8 single, three-line wrapped and
    hard-newline probes against same-size literal expected-output references,
    requiring truncated/inside-rect measures, per-line glyph row runs, no
    exterior pixel escape and invalid-env parity; headless `GUI WRAP`, `GUI
    TEXT ELLIPSIS` and `GUI TEXT LAYOUT` tests pin fitting boundaries,
    capacities, whitespace/newline cases, oversized segments and layout
    fixtures.

The [ideas ledger](ideas.md) tracks slice authorization, verification and
remaining decisions. This canon does not authorize publishing, default/theme
changes or gate-matrix changes.
