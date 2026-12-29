# GUI testing

The GUI has four complementary test paths:

- `make check` runs the headless `--test-only` suite, including GUI input,
  dialogs (including real OK/Cancel data dispatch, deferred close lifetime and
  focus restoration), text input, CSS, layout, canvas transforms, dock target
  resize, the WM resize sync and cramped-dock fallback, markup
  callback/visibility/ownership/deep cleanup, and ImGui editor press capture.
- `make gui-check` captures every registered template against a title-scene
  baseline and gates on crashes, missing captures, unexpected blank templates,
  and unexpected rendering from templates expected to be transparent.
- `make gui-check-fast` captures the EscapeMenu, GuiTester, and Settings
  templates for a shorter GPU-backed smoke run.
- `make gui-interaction-check` drives the real canvas GUI through
  `GX_AI_INPUT` and asserts the `GX_GUI_TRACE` interaction readout. It also
  covers renderer-direct dialog pixels, background blocking, Cancel
  restoration and deferred OK callback dispatch/restoration, clipped flat/SDF
  checkbox painting and picking through
  development-only `GX_GUI_TEST_DIALOG=gfx` / `GX_GUI_TEST_CLIP=canvas,x,y,w,h`
  probes, direct-canvas glass target-scope balance through
  `GX_GUI_TEST_MODEL_GLASS=1` / `GX_GUI_TEST_DIRECT_CANVAS=2`, buffered
  canvas offset/nonuniform-scale/rotation composite plus picking through
  `GX_GUI_TEST_CANVAS_TRANSFORM=canvas,ox,oy,sx,sy,angle`, batch shape paint
  order/culling through `GX_GUI_TEST_SHAPES_OFF=1`, and overlapping shape/model
  occlusion/picking through
  `GX_GUI_TEST_OCCLUSION=shape|shape-hidden|shape-disabled|model|model-hidden|model-disabled`
  (default off, compiled out of `GX_LEAN_RELEASE`). It also drives native text dispatch
  (`native-text-dispatch`) through `GX_AI_INPUT` into GuiTester's text field,
  asserting typed insertion, scripted Ctrl+A replacement, commit-buffer sync
  and unfocused-input discard, checks text-input field clipping and canvas
  clip restoration (`textinput-clip`) while typing a long value into
  `tiText`, checks pointer caret placement and drag selection
  (`textinput-caret`), checks measured UTF-8-safe ellipsis against literal
  expected-output references for single-line, wrapped and hard-newline text
  through `GX_GUI_TEST_TEXT_ELLIPSIS=1` (`text-ellipsis`), checks clipRect
  admission for keyboard focus cycles and scroll-list wheel/thumb input
  (`clip-focus-scroll`), compares docked
  direct-canvas SDF against flat
  screenshots for mapped swatch interiors, edges, exteriors and cursor light
  (`direct-sdf-docked`), and checks an asymmetric top-inset viewport across
  direct/buffered flat+SDF swatches and clipped-half paint/pick
  (`asymmetric-viewport-gui`).
- `make gui-layout-check` is the layout pass: every template's text must fit
  its element box (draw-truth bounds from the engine's prepared text path).
- `make gui-shadow-check` forces the themed text shadow on every label
  (`GX_GUI_TEXT_SHADOW=1`) and asserts the bitmap offset direction, the SDF
  path, clean disable via zeroed tokens, the per-size small-text offset pair
  (`offsetXSmall`/`offsetYSmall` below `core.bodySize`), the soft-shadow ring
  (`softness`, 5-tap) on bitmap text and the SDF distance-field blur on the
  SDF demo, and a green layout pass; it also pins the themed text
  outline (`gui.style.textOutline`, 8-way 1px copy) on the bitmap and SDF
  paths and its width-0 pixel-identity.
- `make gui-depth-check` asserts authored gradients survive the SDF surface
  path (vertical, horizontal, four-point corners), that the themed depth
  profiles land at their token positions (the metallic band following the
  authored orientation), and that the per-element depth override
  (`gX_GUI_Builder_SurfaceDepth`) beats the theme mode.
- `make gui-glass-check` asserts the Aero-glass surface blurs/tints its
  backdrop, keeps its silhouette rim, falls back pixel-identically when
  disabled, and stays deterministic.
- `make gui-cursor-light-check` drives the synthesized cursor between two
  surfaces and asserts the highlight follows, strength 0 keeps it off,
  the hovered/pressed glint tightens and brightens locally
  (`GX_GUI_CURSOR_GLINT=0` is the force-off), and repeat runs are
  deterministic.
- `make gui-pause-blur-check` opens the EscapeMenu over a renderer scene and
  asserts the backdrop is the current frame blurred with the shader's own
  kernel plus the theme dim token (a stale ping or an unloaded blur program
  fails), the panel renders, and repeat runs are deterministic.
- `make gui-effect-contrast-check` renders the Aero pause panel and the
  default flat panel and asserts the hint/title/button text bands keep WCAG
  2.2 AA (>= 4.5:1), with the cursor light parked away and on the hint, and
  that the outline token lifts the glass text contrast further.
- `make gui-theme-check` loads every shipped theme through `GX_GUI_THEME` and
  gates theme application, WCAG 2.2 AA On- pairs, and a rendered frame.
- `make gui-visual-review` creates a paired baseline/template contact sheet;
  optional grades and notes persist in its review manifest.
- `make gui-scoreboard` combines system coverage, headless correctness,
  template-matrix correctness, optional visual grades, and median runtime cost.
  Use `python3 scripts/gui_scoreboard.py --only GUITESTER SETTINGS` for a
  timing subset without rerunning the full correctness gates.
- `make gui-benchmark` / `make gui-benchmark-check` write and validate the
  advisory GUI template run-cost artifact (median of repeated wall-clock
  samples; portable shape check, no host-specific budgets).

<!-- [ai: idea=GX-I323, reason="link visual/theme consistency contracts and proposed audit test ideas"] -->
Visual and theme consistency contracts live in the [GUI Root Canon](gui_root_canon.md).
The 2026-12-26 [current-state audit](gui_template_audit_2026-12-26.md) and
[low-level audit](gui_low_level_audit_2026-12-26.md) record proposed
verification ideas (slider min/mid/max captures, wrap boundary fuzzing, slider
format-string checks, rebuild-stable scroll drag, canvas-local slider mapping,
UTF-8 navigation, stale external-buffer commit, direct-edit dirty tracking and
focus admission); they are triage inputs until the corresponding tests land.
Headless `GUI low-level High tests` and `GUI WRAP tests` now cover
capacity-bounded wrap/ellipsis canaries, literal-percent slider labels,
scroll-registry invalidation on canvas unload and ScrollableList
element-capacity failure (GX-I326). <!-- [ai: idea=GX-I326, reason="document High LL-01..LL-04 tests"] -->
Headless `GUI TEXT ELLIPSIS tests` cover measured UTF-8-boundary single-line
fitting, all-line wrapped and hard-newline fitting, blank/trailing line
preservation, whitespace-adjacent newlines, oversized segments, prefix-safe
capacity truncation and mixed-width/CJK end-to-end wrapping; `GUI TEXT LAYOUT`
checks measured fit bounds, derived shrink/wrap widths, overwide-word
truncation and whitespace-only wrapped labels (GX-I363).
<!-- [ai: idea=GX-I363, reason="document measured UTF-8 ellipsis and wrap regression tests"] -->
The `settings-refresh` row checks the accent header/cards, right-aligned level
selector and override subtitle, binding card geometry and pixel-visible slider
rail/fill/thumb; headless `GUI Settings refresh tests` cover header/level
alignment, override and Basic-card modes, card token counts and binding card
state. <!-- [ai: idea=GX-I324, reason="document Settings refresh tests and interaction row"] -->
The `audit-polish` row checks ThemLab's hero label/three-row list and
pixel-visible 2D spinner, ShaderLab's aligned lower-row columns and
EscapeMenu's centered hint; headless `GUI audit polish tests` cover the same
geometry and centering flags (GX-I327).
<!-- [ai: idea=GX-I327, reason="document template audit polish tests and interaction row"] -->
Headless `GUI low-level Medium tests` cover UTF-8 backward navigation and
backspace/undo across 2/3/4-byte characters, commit callbacks observing a
fresh external buffer after same-frame input and Enter, and slider/list
keyboard navigation staying inert for edit-locked, inactive, disabled or
unadmitted focus (GX-I328).
<!-- [ai: idea=GX-I328, reason="document LL-07/LL-08/LL-10 tests"] -->
Headless `GUI current audit polish tests` cover GuiEditor's opaque paired
`surfaceSunken` sidebars (R7), every title view callback destination and
focus-first order, and extras tool-card callback metadata (R10/T18, GX-I329).
<!-- [ai: idea=GX-I329, reason="document R7/R10 current-state audit tests"] -->
Headless `GUI overlay composition tests` now cover Message's top-anchored
compact panel, backdrop dim ordering, actual/newline wrapped-height growth,
pathological tall multiline shrink containment and existing
close-gutter/wrapping bounds (R5, GX-I330/GX-I334).
<!-- [ai: idea=GX-I330, reason="document R5 Message layout tests"] -->
<!-- [ai: idea=GX-I334, reason="document tall multiline Message containment test"] -->
Headless `GUI lab ownership tests` cover validated tools/runtime gallery
closure for MaterialsLab, ShaderLab and ThemeLab, stale generation handling via
the owner, queued open/close cancellation before Make drains, post-rebuild
EXTRAS card slot resolution and focus restoration after the title rebuild
(R6/T12, GX-I331/GX-I334).
<!-- [ai: idea=GX-I331, reason="document R6/T12 gallery ownership/focus tests"] -->
<!-- [ai: idea=GX-I334, reason="document queued lab close and rebuilt EXTRAS slot tests"] -->
Headless `GUI SDF unload order tests` force a loaded SDF widget program,
unload the GUI with a canvas element, and assert element attachment still saw
the program loaded while unload released it afterward (LL-13, GX-I332).
<!-- [ai: idea=GX-I332, reason="document LL-13 SDF unload-order test"] -->
Headless `GUI menu fade tests` drive `gX_GUI_Update` with deterministic frame
time across fade-in alpha preservation after canvas rebuild, three closing
frames that release UPDATE/modal while DRAW persists, hidden cleanup and
reduced-motion snap; `GUI CORE RENDERER DIRECT tests` cover menu draw admission
from the DRAW flag during fade-out (LL-14, GX-I333/GX-I334).
<!-- [ai: idea=GX-I333, reason="document LL-14 EscapeMenu fade-out tests"] -->
<!-- [ai: idea=GX-I334, reason="document fade-in alpha/UPDATE-modal follow-up tests"] -->
The `direct-glass-scope` row compares glass-on/off target trace counts on a
forced direct GuiTester canvas and fails unless glass adds targets while every
begin has its matching end (LL-11, GX-I334).
<!-- [ai: idea=GX-I334, reason="document direct-canvas glass target-scope row"] -->
Headless `GUI slider transform tests` drive a pressed slider through canvas
offset, non-uniform scale and rotation on both initial and shifted rects;
`GUI Settings dirty tracking tests` pin clean unchanged updates plus direct
field and keyboard-slider edits marking `dirtyFlag`; `GUI CORE SCROLL tests`
verify scrollbar drag capture survives clear/reseed rebuild and is cancelled by
release and unload (LL-05/LL-06/LL-09, GX-I335).
<!-- [ai: idea=GX-I335, reason="document LL-05/LL-06/LL-09 interaction tests"] -->
Headless `CSS RELOAD tests` rewrite a temporary stylesheet through
hidden → block → declaration removed, force the mtime reload path and assert
visibility, picking, layer, width, layout/text fields and inline-style removal
return to authored values (LL-12, GX-I343).
<!-- [ai: idea=GX-I343, reason="document LL-12 CSS reload base-restore tests"] -->
Headless `GUI AUDIT COVERAGE tests` pin transition interruption/replacement
and midpoint timing (mid-out/mid-middle clear, cross-style reset, callback vs
visual clock, reduced-motion and opted-out canvas preservation), scroll
registry saturation/shared-registration/reclamation and stacking/registration
scroll thumb/wheel capture with hidden-upper fallback, and model/shape
element-type draw-order metadata with reverse picking/fallback (GX-I344).
<!-- [ai: idea=GX-I344, reason="document low-level audit coverage-gap tests"] -->
The `native-text-dispatch` row clicks GuiTester's `tiText` field under
`GX_AI_INPUT`, types through the real char queue and GUI update, and requires
`text-commit` trace values `Hello! HI` then `X` after scripted Ctrl+A
replacement; a separate unfocused printable key must not replay after refocus.
It pins scripted Ctrl propagation on the shortcut frame and release before
the next printable action, plus the key-only virtual-input path preserving
subsequent native click targeting; headless `INPUT tests` also pin transient
`SetMouse`/`Click`/`SetKey`/`Deactivate` flags, held-key preservation and a
next-frame modifier release, while `scripting_check` covers a callback-slot
click reaching a second spatially distinct control while a queued `GUIKey`
press is also delivered. Same-frame printable-before-commit synchronization remains covered by
the headless `GUI low-level Medium` text fixture (GX-I345).
<!-- [ai: idea=GX-I345, reason="document native text dispatch and scripted input parity row"] -->
The `direct-sdf-docked` row opens the GUI editor to dock the title viewport,
forces GuiTester as a direct canvas, and compares flat and SDF captures; four
off-center swatches must keep saturated mapped centers, matching interiors,
border/edge differences proving the SDF path executed, and clean exteriors;
the log must witness the direct-canvas unbuffered override; a themed cursor
light must follow the mapped pointer with a bounded near/far falloff; and a
pronounced themed corner radius/border width must scale into framebuffer
pixels at the mapped corner and inward edge.
<!-- [ai: idea=GX-I346, reason="document docked direct SDF framebuffer witness row"] -->
<!-- [ai: idea=GX-I347, reason="document asymmetric top-inset viewport and scissor witnesses"] -->
The `asymmetric-viewport-gui` row forces a development-only 80px top inset and
checks a docked GuiTester canvas in direct/buffered flat and SDF variants:
all four swatches must be painted at the mapped top-down viewport centers, the
old displaced position must not keep a swatch, SDF-vs-flat box differences must
still witness the edge/border path while centers match flat, and a separate
undocked direct-flat checkbox with a horizontal top-half clip must keep its
visible half painted/pickable while blocking the clipped half. Headless `GUI
VIEWPORT ORIGIN tests` pin the top-down-to-GL conversion helper, top-inset
viewport/input roundtrip, docked inset bounds and height-constrained dock
fallback; `editor-host-check` also verifies hosted GFX native pause-panel
exterior/interior pixel bands align with the traced top-down viewport below the
host bars (fresh screenshot and extent-checked).

## Snapshot and theme round-trips

<!-- [ai: idea=GX-I304, reason="document shared clip policy, focus/scroll/modal and renderer-direct evidence"] -->

Headless regressions pin persistence and failure behavior:

- the GUI editor snapshot path (canvas -> markup file -> load -> rebuild) must
  preserve named element attributes and extra text children up to the
  128-element canvas limit, including sparse slots; every Properties-edited
  field (text module values, transform, state/render flags, margins, flex,
  tag, corner radius, description) round-trips through presence-gated markup
  fields at fractional grid coordinates; snapshot capture fails cleanly instead
  of truncating; authored CSS/script/nested/callback/display/layout markup
  round-trips through in-place and separate-path saves (root metadata survives
  even when a stylesheet cannot load, container layout and onclick callbacks
  survive build/snapshot/rebuild, nested grandchildren rebuild, and missing
  texture/shader paths stay stable), while unsupported runtime modules,
  multi-text, negative/zero-size geometry and unverifiable/malformed authored
  targets refuse without touching the file; exports to another path keep the
  opened document dirty; every interactive save action shares the overwrite
  request and error dialog; outgoing transitions block focused keyboard/gamepad
  activation and focus navigation while incoming phases stay interactive;
  visible toast replacements request a message refresh; legacy GUI Make
  load/save helpers return nonzero on missing/failing I/O and recover on the
  next valid write;
  focus traversal and activation share `gX_GUI_Focus_Admitted` (a locked or
  hidden canvas cannot stall Tab; a fully clipped element is rejected while a
  partially visible one stays admitted, and stale clipped focus is pruned),
  modal close restores focus only to the same element generation, partial
  canvas rebuilds invalidate only that canvas's scroll geometry, a modal taking
  input ownership cancels an underlying scroll drag, and scroll-list wheel /
  thumb-press hits require the pointer inside an enabled `clipRect`;
  `clipRect` is logical top-left and applies to picking (with buffer bounds
  when buffered), focus admission, scroll-list input and flat/direct/SDF paint
  through the same viewport-mapped scissor (SDF surfaces inherit the canvas
  scissor), while renderer-direct draw includes the active modal above the
  menu; and
  undo/redo history is bound to its canvas and build generation, cancels
  active drags and excludes transient solo visibility from snapshots; markup
  loads reject totals over 128, depth 9, or 33 children and staged template
  reloads keep prior controls on malformed/over-limit files while
  `Layout_Begin` reports push success; the native MaterialsLab/ShaderLab Back
  request queues closure and drains only after canvas dispatch, validating the
  active template and build generation before clearing; `gX_GUI_Handle_Back`
  routes Escape/East through the same request; native GuiEditor keyboard slider
  adjustment resolves its generation-checked field handle before touching the
  destination and rejects stale/missing destinations without writing cached
  pointers; the binding page Reset Keys resets keyboard bindings only (no
  global settings reset or capture left active), native Confirm activation
  and Cancel/Menu back handling read the captured persistent bindings, and
  Escape remains a documented recovery key; ThemLab sample buttons report
  preview-only state, the toast demo does not claim a committed change, the
  miniature title menu is inert, and tab/readout/progress/swatch labels keep
  readable contrast against their actual surfaces; the GuiEditor list shows
  live elements only with deterministic paging, readable index/name/kind
  labels, a Scale X field editing params.scale.x and geometry slider bounds
  taken from the target canvas; EscapeMenu and the legacy Example macro
  derive geometry from the established canvasBox across resize, and
  ViewportGrid labels sit on dark backplates with explicit unavailable-view
  identities; Message sizes to content with a reserved close column and
  bounded wrapped text, while Dialog wraps title/body text and shrinks action
  labels inside bounded buttons across normal and narrow canvas sizes; and
- the theme save/load path must be a byte-identical fixed point, with a reload
  overwriting in-memory token mutations. A failed manual or watcher reload
  keeps the active theme path, tokens, derived CSS, baseline and dirty guard;
  only a successful load commits the new baseline and CSS.

These run inside `make check` (`GUI SNAPSHOT roundtrip tests`,
`STYLE ROUNDTRIP tests`, `GUI RELOAD ISOLATION tests`, `CSS RELOAD tests`,
`GUI AUDIT COVERAGE tests`, `GUI AUDIT RESIDUAL tests`, `GUI CORE FOCUS MODAL tests`,
`GUI CORE CLIP tests`, `GUI CORE SCROLL tests`, `GUI VIEWPORT ORIGIN tests`,
`GUI CORE RENDERER DIRECT tests`, `GUI template safety tests`,
`SETTINGS keyboard binding tests`, `THEMLAB sample/contrast tests`,
`GUI editor list tests`, `GUI canvas fixture tests`,
`GUI overlay composition tests`, `GUI slider transform tests`,
`GUI Settings dirty tracking tests`, `EDITOR HISTORY ISOLATION tests`,
`EDITOR SAVE ISOLATION tests`,
`EDITOR LIFECYCLE tests`, `EDITOR TRANSFORM ALIGNMENT tests`,
`EDITOR RELOAD CAPTURE tests`) and feed the
GUI scoreboard. `EDITOR LIFECYCLE tests` cover dense-heap duplicate growth and
hole reuse with stable slot IDs, layer-order picking, Properties ImGui ID
scope balance and header/field separation, painted-outline snapshot
isolation, and typed Label/Button/Container presets. The GUI editor
directed-workflow gate (`gui-editor-check`) additionally performs a real nudge
→ undo → save (exact original geometry with a save-path witness) and nudge →
undo → redo → save → reopen → compare (all newly persisted Properties fields
included) cycles and dispatches the host
`editor.undo`/`editor.redo`/`editor.save` commands;
`editor-input-check` pins GUI/Theme shortcut suppression behind the report and
palette modals, exact redo geometry preservation through both palettes, and
Theme normal-vs-modal token/dirty restoration (`GX_THEME_PROBE=<token>` logs
`THEME_EDITOR: probe` on value/dirty changes; `GX_THEME_EDIT_FRAME=<frame>`
delays the headless `GX_THEME_EDIT` write past startup settings loading). The transform unit fixture
covers degenerate base scale, screen-space handle hit squares, rotated center
drag, off-grid click snap/redo preservation, element-local scale/rotation
pick and handle mapping, edge-anchored resize snapping, release-frame final
deltas and resize origin clamps without clearing caller history. The input
unit fixture covers MMB pan ownership across panel crossings, current-frame
pointer ownership, press/drag routing and view-transform anchor invariants.
`EDITOR RELOAD CAPTURE tests` pin live-slot and canvas-build ownership across
replacement: active pan/drag cancellation, fresh pan/resize/drag recovery with
one undo/dirty edit, equal- and shorter-slot solo masks not leaking onto
replacement DRAW flags, replacement view-base recapture, property/painted/
pending invalidation, missing canvas and recycled-slot authority/lock
isolation, displaced-dirty reporting, rejected reload followed by replacement
at +1/+2/+5 frames, transition-deferred successful reload beyond four frames,
deferred-edit cancellation under real transition deferral, refresh-request
ownership isolation, scene clear/make ordering, an actual refresh-pass
attribution invocation plus registered-markup refresh/preflight integration
with template-state restore, delayed initial build/save-lock/revocation vs
intentionally empty authored-file save control, valid authored-file save
control and pre-sync guards, deferred-open cancellation and runtime-open
failure coherence, runtime-placeholder scratch parity, deferred authored
startup rejecting unrelated readable content before and after build
notification (including source-path mismatch), transactional fallback with
two-element/empty roundtrips, waiting-frame control gating with injected shortcut/panel witnesses, stale
reload pre-validation against direct/recycled replacement, explicit reload
source-mismatch and non-markup revocation, first-save deferred-reload
cancellation, removed-slot replace rejection, deferred
automation readiness, stale save-path InputText / foreign active input /
genuine overwrite modal epoch isolation, exact viewport/transition/settings
and markup-template registry restoration, and explicit same-document reload
save authority. `editor-input-check`
adds live `reload-pan` and `reload-solo` rows via the development-only
`GX_TOOLS_TEST_REPLACE_FRAME` / `GX_TOOLS_TEST_REPLACE_HIDE` rebuild hooks:
`reload-pan` requires a frame-ordered reset after a positive pre-replacement
pan cancellation and exactly one fresh pan acquisition/commit; `reload-solo`
uses a deliberately hidden replacement slot as a positive visible-region
control, proves a pre-replacement solo pixel difference, and requires the
masked reload's mean absolute RGB pixel difference from the clean reload to
stay below the 0.75 gate tolerance after the stale solo stash is dropped.
<!-- [ai: idea=GX-I350, reason="document the live runtime scene-response editor replacement witness"] -->
The `scene-response` row uses the development-only
`GX_TOOLS_TEST_SCENE_RESPONSE_FRAME` hook to drive a real `gX_MainData_Switch`
to TitleGX while the editor is open. It pins capture at frame 130 with
`GX_SHOT_READY_FRAMES=160` and compares the normal response, the hidden-slot
positive control (`GX_TOOLS_TEST_REPLACE_HIDE=0`), and a stale state run with
zoom `1.50`, solo masking, and a held middle-button pan spanning the switch;
it requires pre-request pan acquisition, ordered response → TitleGX build →
mask → generation-mismatched stash drop → view reset → replacement traces,
`save=0` destination clearing, no post-response pan acquisition or commit, and
stale-vs-clean pixel delta below `0.75`. `run_markup` now passes the isolated
settings path into the child environment, and clean scene environments strip
ambient `GX_TOOLS_*`/`GX_EDITOR_*` hooks.
<!-- [ai: idea=GX-I351, reason="document clipped model-glass scissor restoration witness"] -->
The `glass-clip-restore` row cuts GuiTester's `plain` CSS swatch through its
middle with `GX_GUI_TEST_CLIP` and compares direct and buffered captures with
model glass off/on at pinned frame 70 (`GX_SHOT_READY_FRAMES=120`): the
unclipped swatch is blue on both halves, clipped runs keep only the inside
blue half while the outside half stays non-blue and matches the glass-off
control within mean RGB delta `2.0`, frame-70 direct glass adds one balanced
target scope returning `stack=0`, and frame-70 buffered glass adds one ordered
nested target restore with matching bind/viewport/matrix fields. This pins the
model-glass pass-zero scissor save/restore in `src/gui/element/model.c`.
<!-- [ai: idea=GX-I352, reason="document multipass shader loop target-scope witness"] -->
The `shader-loop-scope` row uses the development-only
`GX_GUI_TEST_SHADER_LOOPS` probe on GuiTester's green shader row (accepting
only exact `1`/`2`; invalid input keeps the one-loop default) to compare
buffered one- and two-loop captures at pinned frame 30
(`GX_SHOT_READY_FRAMES=60`), plus an invalid `3` control: both keep the green
shader centre and following blue/green CSS swatches, whole-frame mean delta
`0.000`, balanced target scopes with no overflow or failed restore fields, and
frame-30 buffered targets show exactly one ordered extra nested scope with
bind/viewport/matrix restore while top-level ends return `stack=0`; the
invalid control matches the one-loop frame.
<!-- [ai: idea=GX-I353, reason="document shader clipRect final-pass witness"] -->
The `shader-clip` row clips GuiTester's green shader row to its left half with
`GX_GUI_TEST_CLIP` at pinned frame 30 (`GX_SHOT_READY_FRAMES=60`) and compares
direct/buffered full, clipped, clip-elsewhere control, and two-loop clipped
captures with bounds/shape-checked `(9,9,3)` patches: the full row is green,
the control background is non-green, and clipped runs keep green inside while
outside stays non-green and matches the control within delta `2.0`. Target
tracing also requires balanced whole-run scopes, ordered frame-30 depths, and
one additional balanced nested restore scope for the two-loop clipped run.
This pins the final-pass scissor preservation in `src/gui/element/shader.c`.

<!-- [ai: idea=GX-I354, reason="document buffered canvas transform composite and picking witness"] -->
The `canvas-transform` row uses the development-only
`GX_GUI_TEST_CANVAS_TRANSFORM=canvas,ox,oy,sx,sy,angle` probe (strict exact
six-field `strtol`/`strtof` parse, finite nonzero scales, no index overflow;
invalid specs ignored) on GuiTester's buffered canvas with offset `(-50,40)`,
nonuniform scale `(1.2,0.8)` and `25°` rotation at pinned frame 30
(`GX_SHOT_READY_FRAMES=60`). It checks bounds/shape-checked `(9,9,3)` patches
for the green/blue blocks, a near-right-edge blue sample and the `plain`
swatch at their mapped affine positions, requiring the old sample positions no
longer match their expected colours. Zero-scale, trailing-junk,
overflowing-index and non-finite controls must match the identity frame within
mean RGB delta `0.75`. Click-traced runs verify initial unchecked checkbox
state and canvas/element-matched click events: identity centre and transformed
mapped near-edge clicks each click once and end checked, the old untransformed
point clicks zero times and stays unchecked, and an old-then-mapped sequence
clicks once and ends checked. This pins composite pixels against
inverse-transform picking in `src/gui/update.c`.

<!-- [ai: idea=GX-I355, reason="document batch shape paint ordering and culling witness"] -->
The `shape-paint` row uses the development-only `GX_GUI_TEST_SHAPES_OFF=1`
probe (exact `1`; other values keep default) on GuiTester row 4b and captures
default, shape-off and invalid `2` runs at pinned frame 30
(`GX_SHOT_READY_FRAMES=60`). Bounds/shape-checked `(9,9,3)` patches and region
counts require the yellow circle sample, magenta triangle centroid, cyan line
`>=20`, red point `>=1` and visible-left-of-panel green bezier `>=10` pixels
in both default and invalid `2` frames; the shape-off control must match the
authored `(40,40,40)` background at both patches and have zero
line/point/bezier pixels; invalid `2` must also match the default frame within
mean RGB delta `0.75`. This pins the native-queue flush and cull-face guard in
`src/gui/element/shape.c`; removing the flush fails the circle patch and
removing the cull guard fails the triangle patch.

<!-- [ai: idea=GX-I356, reason="document model/shape occlusion and picking witness"] -->
The `occlusion-picking` row uses the development-only
`GX_GUI_TEST_OCCLUSION=shape|shape-hidden|shape-disabled|model|model-hidden|model-disabled`
probe (exact modes; other values ignored) on an overlapping clickable button
plus top shape or model element captured at pinned frame 30
(`GX_SHOT_READY_FRAMES=60`). It compares baseline, invalid `bogus`, visible and
hidden shape/model captures: baseline/invalid parity must stay within delta
`0.75`; visible shape requires yellow circle `(255,200,0)` and gray `(40,40,40)`
fill patches while hidden shape lacks yellow and shows blue button fill;
visible model requires cube `(204,204,204)` and dark `(10,20,40)` fill patches
while hidden model lacks cube pixels and shows button fill. Click traces at the
overlap centre require zero click events for visible shape/model and exactly
one canvas/element/detail-matched button click for hidden and disabled
shape/model fallback. This pins the `gX_Drawing_Begin3D` native-queue flush in
`src/wrappers/drawing.c`; removing it fails the model cube patch.

<!-- [ai: idea=GX-I357, reason="document renderer-direct dialog OK callback dispatch witness"] -->
The `renderer-direct-dialog` row also clicks Resume then the dialog OK button
under `--gfx` with `GX_GUI_TEST_DIALOG=gfx` and the development-only traced OK
callback in `src/gui/update.c`: it requires the background Resume click to
stay blocked, exactly one canvas/element-matched OK click, no `dialog-cancel`,
exactly one `dialog-probe-ok` event (`canvas=8`, detail `count=1`) and the
ordered sequence `dialog-open` -> click OK -> `dialog-ok` -> `modal-close`
(menu) -> `dialog-probe-ok` (callback after deferred close). It also captures
OK-closed, Cancel-closed and menu-only baseline frames with
`GX_SHOT_READY_FRAMES=240`, pinned at frame 240 after the same pointer-away
move; both capture logs must contain their complete close sequence, and both
closed frames must match each other within whole-frame mean delta `<=0.5` and
dialog-centre delta `<=1.5` and the menu-only baseline within `<=2.0` / `<=4.0`
(the baseline allows the post-close focus highlight difference), alongside the
existing dialog-open vs menu pixel-delta check.

<!-- [ai: idea=GX-I360, reason="document text-input clipping, focus scroll and live canvas-clip witness"] -->
The `textinput-clip` row clicks GuiTester's `tiText` field and types twelve
`W`s through the native `GX_AI_INPUT` path, capturing at pinned frame 125
(`GX_SHOT_READY_FRAMES=140`). Click-only and long-typed frames must match
pixel-for-pixel outside the `115x24` field (max delta `<=2.0`, zero
over-threshold pixels) and change at least 40 inside pixels; a single
right-edge white caret column must span a contiguous run of at least 16 rows
(proving horizontal focus scroll). A field-clipped typed run must keep later
elements (`x>=700`: wrap, SDF text, glass panel) matching a tiny-clip
move-only control within max `2.0`, and the clipped field interior must stay
visible (mean `>=5.0`). An enclosing clip (`2,400,300,624,468`) must keep
outside pixels matching the tiny-clip control (max `<=2.0`) while later glass
and SDF regions both differ from the tiny-clip control (mean `>=5.0`) and
match the unclipped typed frame (mean delta `<=2.0`), proving restoration to
the enclosing canvas clip rather than the field rect. A left-half
partial-field clip with the development-only `GX_GUI_TEST_TEXT_LONG=1` probe
(exact `1`; invalid `2` matches the default field ROI within mean `0.75` and
max `2.0`) must match the tiny-clip control outside that intersection (max
`<=2.0`), stay visible inside (mean `>=5.0`), and show at least 20 changed
glyph pixels versus the same partial clip without the probe. Temporary
mutations fail as expected: removing the field scissor overflows outside the
field, removing enclosing restore leaks later elements (max `248.0`), and
disabling horizontal scroll leaves a `7`-row caret run instead of `20`. The
fixed row passes (`GUI_INTERACTION_CHECK` 40/40 rows).

<!-- [ai: idea=GX-I361, reason="document pointer caret placement, drag selection and persistent focus scroll witness"] -->
The `textinput-caret` row drives `GX_AI_INPUT` clicks and drags in GuiTester
`tiText`: three clicks (interior after H, left start, right end) followed by
typed characters and Enter must commit `HXello`, `AHXello`, `AHXelloY`;
left-to-right (180 ms drag, requiring the final release coordinate),
right-to-left and partial drags must select and replace to `Q`, `Z` and
`Zlo`; a `GX_GUI_TEST_TEXT_LONG=1` run clicks the field, presses End to
scroll, drags the visible suffix and Backspace to leave `Long field value
clips`; a shrink run (click, End, five Ctrl+Backspace deletions, click left
edge, type `X`) must leave `XLong ` with the view clamped back to the text
start; and a scrolled stationary edge-click run must leave only the single
preceding-character deletion `Long field value clis inside it` (no
movement-independent selection). Mutations fail as expected: disabled
pointer handling (`HelloX...`), ignored `scrollX` hit mapping (`value clips
inside it`), disabled scroll-width clamp (`Long X`), disabled final release
sampling (`Qo`) and disabled stationary
drag guard (`Long field vas inside it`). Initial press also requires current
occlusion canvas/element ownership; unfocused/SetText reset scroll and drag
state while blocked paths reset drag state. The fixed row passes
(`GUI_INTERACTION_CHECK` 41/41 rows).

<!-- [ai: idea=GX-I362, reason="document canvas clipRect focus admission and scroll-list input witness"] -->
The `clip-focus-scroll` row first clips GuiTester canvas 2 to `tiText`, clicks
the field and presses Tab ten times: focus must wrap through title controls
and never enter any other clipped canvas-2 control. It then opens ThemLab and
checks scroll-list wheel and thumb-drag rows both unclipped and under canvas
clips that exclude/include the list/thumb region: unclipped and clipped-visible
runs must scroll to `new game`/`load game`/`settings` or
`extras`/`credits`/`quit`, while clipped-away runs must remain
`continue`/`new game`/`load game`. Shared `gX_GUI_Canvas_ClipContainsPoint` /
`ClipOverlapsRect` require positive area and treat enabled clips as half-open
in picking, focus admission and scroll hits; list/thumb and picking candidates
also require positive clip overlap so touching edges with zero overlap are not
hittable. Headless `GUI CORE FOCUS MODAL` pins zero-overlap rejection,
zero-area element rejection, 1px partial-overlap admission, zero-height/empty
clip rejection, backward cycle skip and stale clipped-focus pruning (partial
focus retained); `GUI CORE CLIP` adds right-edge half-open and touching-edge
zero-overlap picking; `GUI CORE SCROLL` pins clipped-away/visible wheel and
thumb press/release plus zero-height, right-edge, touching-clip and inside-clip
hits. Layout resolution runs before pending-focus restore and clip pruning so
CSS movement cannot leave a newly clipped child active for that frame.
Mutations removing focus clip admission fail unit `GUI CORE FOCUS FAIL` and
live focus leaked ids; removing scroll-list clip checks fails unit `GUI CORE
SCROLL FAIL` and live clipped-away wheel rows; reverting the shared point test
to inclusive edges fails right-edge unit checks; removing candidate/scroll
overlap checks fails touching-edge unit checks. The fixed row passes
(`GUI_INTERACTION_CHECK` 42/42 rows).

<!-- [ai: idea=GX-I363, reason="document measured UTF-8 ellipsis and literal-reference live witness"] -->
The `text-ellipsis` row enables the development-only
`GX_GUI_TEST_TEXT_ELLIPSIS=1` probe (exact `1`; unset and invalid `2` must
leave the canvas trace and pixels unchanged) to add mixed-width single-line,
three-line wrapped and non-wrapped hard-newline elements plus same-size literal
expected-output references. It requires `truncated=1`, `overflow=0`,
`wraps=0/1/0`, measured width within the rect and at least half of it, exact
full-crop pixel equality between each probe and its reference, glyph pixels and
per-line white-row runs (`1/3/2`), full in-bounds rects, and no changed pixels
immediately outside the six rects versus the default frame. Measured fitting
searches UTF-8 codepoint boundaries for the longest prefix plus `"..."` that
fits (empty when even `"..."` does not); wrapped and hard-newline text fit
every overwide line while preserving blank lines; upstream `WrapEx` backs
capacity-clamped copies to complete codepoints, stops on capacity truncation,
handles oversized segments and preserves pending-whitespace/newline rules.
Mutations fail as expected: old average byte truncation fails live single
overflow; last-line-only fitting fails headless wrap cases and live wrapped
overflow; dropping one ellipsis dot fails 11 headless checks and live reference
pixel comparison. The fixed row passes (`GUI_INTERACTION_CHECK` 43/43 rows).

## Generic image review tools

Two display-free helpers cover ad-hoc visual review; both accept PNG (the
capture format) and binary PPM P6, and use only PIL/numpy.

`scripts/snapshot_compare.py` compares two images and exits 0 on pass, 1 on a
visual failure, 2 on usage/input errors. `--tolerance` sets a per-channel
absolute delta that does not count as a difference. By default any changed
pixel fails; bound it with `--max-diff-count` or `--max-diff-fraction`
(count and fraction can be combined). `--max-mean` and `--max-mse` add
optional image-wide error bounds; the summary always reports the count,
fraction, mean absolute RGB error, MSE and maximum channel delta. `--region
x0,y0,x1,y1` applies the whole verdict to a half-open window, so a review can
ignore a known-unstable corner. `--diff out.png` writes a PNG with changed
pixels highlighted red and the unchanged content dimmed; `--json` prints the
machine-readable summary.

```bash
python3 scripts/snapshot_compare.py before.png after.png
python3 scripts/snapshot_compare.py before.png after.png \
  --region 0,0,1280,720 --tolerance 2 --max-diff-count 0 \
  --diff /tmp/opencode/gui_diff.png
```

`scripts/contact_sheet.py` builds a deterministic labeled grid from explicit
PNG/PPM paths or `--dir` (sorted `*.png`/`*.ppm`). All inputs must have the
same pixel dimensions; empty and mixed-size batches fail with exit 2 rather
than being silently resized. `--columns` and `--cell-width` control the grid;
labels are input index plus file name (no timestamps), and `--json` prints the
sheet metadata.

```bash
python3 scripts/contact_sheet.py /tmp/opencode/shots/*.png \
  --out /tmp/opencode/contact.png --columns 4 --cell-width 320
```

`make frontend-image-check` runs the synthetic unit tests; neither tool needs
a display, engine launch, scene name or AI probe.

### GFX editor Basic-mode gate

`scripts/gfx_basic_mode_check.py` renders the editor at `GX_UI_LEVEL=basic`
with all basic labs open, parses the `GFX_UI_LAB`/`GFX_UI_SECTION` visibility
traces and the `GFX_LAYOUT` row, then rejects any advanced/expert surface
visible in Basic. It requires Models/Sky/World/FX/Lights/Render and the
bloom/look/ssao/quality sections, and checks the 1024x768 layout at 100% and
175% scale plus the static basic-control inventory. `make
gfx-basic-mode-check` runs seven display-free tests first.

### GFX editor scene audit

`scripts/gfx_scene_audit.py` is the CPU-only classifier/overlap companion for
saved GFX editor scenes. It reads the editor preset JSON directly, classifies
models/lights/cameras/decals/emitters/water and reports conservative AABB
overlaps, containment, duplicates, missing assets and reflection ownership
findings. `make gfx-scene-audit-check` runs 29 display-free tests plus CLI
known-answer and determinism checks. `make gfx-scene-live-audit-check` drives
the editor's live Scene Audit panel/`GX_GFX_SCENE_AUDIT` trace on the real
scene and synthetic overlap/transparent fixtures. The AABB caveat and the live
workflow are in [gfx_scene_audit.md](gfx_scene_audit.md).

### GFX preset envelope and external presets

`make gfx-preset-external-check` builds an isolated external preset tree and
checks v1/v2 dual-read, v2 comments, `assetRoot`/ancestor resolution, picker
accept delivery and unsafe path rejection. Five display-free fixture/parser
tests run first. See [presets.md](presets.md).

### GFX editor hierarchy analyzer

`scripts/gfx_layout_analyzer.py` is the static companion for the immediate-mode
GFX editor. It parses `gfx_editor.cpp` into panel → section → control trees,
resolves `GX_SETTINGS_UI_BASIC/ADVANCED/EXPERT` tier blocks and panel guards,
and reports counts, depth, tier distribution, duplicate/ambiguous/long labels
and empty sections in JSON/Markdown. It does not replace the runtime
layout-dump report: static source covers hidden/tiered sections, while
layout-dump geometry remains authoritative for clipping, overlap and visibility.

```bash
python3 scripts/gfx_layout_analyzer.py --format both   --out-dir /tmp/opencode/gfx_layout_analyzer
make gfx-layout-analyzer-check
```

## Structured layout report

`scripts/layout_report.py` launches the scene matrix with `--layout-dump` and
reports per-scene canvases, element counts, off-screen rects, same-canvas
overlaps, hierarchy and text elements. It uses **scene flags only** — no AI
probe, `--guiapi` or `--debug-ui`. The default matrix is `title`, `gfx`,
`battle`, `showcase`, `showcase-y2k` and `themlab`; `--only` selects a
comma-separated subset.

The dump is schema v2: each element carries `slot`, `id`, `parent`,
`container`, `tag`, `group`, `layer`, `classes` and `children`; text elements
also carry a screen-space `textRect` and `selectionRect` plus buffer-space
`textMetrics`. `textRect` is the draw-truth glyph box after offset, centering,
wrap, shrink and truncation; `selectionRect` is the rect the editor overlay
highlights. A textRect outside its selectionRect is reported as a
text/highlight mismatch, separately from generic overlaps.

```bash
python3 scripts/layout_report.py --only title,themlab \
  --out /tmp/opencode/layout-report.md
python3 scripts/layout_report.py --only themlab --format json \
  --out /tmp/opencode/themlab-layout.json --frame 8 --width 1280 --height 720 \
  --scale 1.75
```

The report is diagnostic: off-screen rectangles, overlaps and text/highlight
mismatches never make the command fail. Full-screen background elements are
reported as a separate background count (and remain in JSON) so the foreground
overlap table stays useful; containment and untyped-element context is kept on
every row. The dump's `text` field is a boolean flag, not the string content.
Renderer-only scenes can legitimately dump zero GUI canvases and are reported
as such. Tool, scene-run and parse failures return nonzero; findings do not.

<!-- [ai: idea=GX-I295, reason="native resolution sweep and trace validation contract"] -->
The permanent `make gui-text-metric` gate runs the Theme Lab dump at four
native resolutions (640x480, 768x576, 896x672 and 1024x768) and fails if a
textRect is missing/empty, escapes its selectionRect, or if the measured
native text metrics stay constant across the claimed sweep. It uses the same
draw-truth geometry as the text draw path. `GX_UI_SCALE`/`--scale` is the
tool-only ImGui scale and does not serve as a native text-scale input.

At 2026-10-22 on `--title` + `--themlab` at 1024x768 frame 8 the report saw
2 canvases, 83 elements, 0 off-screen, 55 foreground + 81 full-screen
background overlaps and 59 text elements. `make layout-report-check` runs the
synthetic geometry/schema tests only; an actual report needs the built binary
and a display like the other scene tools.

## Interaction gate

`scripts/gui_interaction_check.py` resolves its click targets from the
engine's own element map instead of hardcoding layout math: a discovery run
with `GX_GUI_TRACE=1` dumps every built element with its rect, the gate clicks
the discovered center through `GX_AI_INPUT`, and the assertions come from the
trace event stream. Rows cover the title menu views (LOAD GAME/BACK,
SETTINGS/BACK), the quit confirm dialog (including background clicks staying
blocked while the modal is open), scene-continue dispatch, the escape-menu
Resume action, a GuiTester checkbox toggle, a Settings toggle switch, and
the Settings Key Bindings page's Reset Keys action and Escape-recovery hint,
ThemLab's preview-only sample status, TOAST demo/toast, and inert miniature
title menu, GuiEditor's live list paging to named target controls, the GUI
editor dock's template text alignment on the logical viewport,
ViewportGrid's camera labels/unavailable-tile identity, and the Settings
lifecycle rows (`settings-reset-exit`, `settings-bind-capture`: reset refresh
with unsaved-exit toast, plus Escape capture cancel/focus restore and
replacement commit), plus the GuiEditor live-sync row (`guieditor-live-sync`:
timer rebuilds changed readouts and restores focused slider across repeated
keyboard edits) and directional-parity row (`gui-directional-parity`: D-pad
slider adjustments match keyboard values and D-pad list navigation matches
arrow selection). The docked-text row samples the title control labels in
the captured editor-open viewport and checks their ink center/width against
the trace rect at the docked scale.
<!-- [ai: idea=GX-I313, reason="document the docked editor text alignment row"] -->
<!-- [ai: idea=GX-I315, reason="document settings lifecycle interaction rows"] -->
<!-- [ai: idea=GX-I316, reason="document editor live-sync and directional parity interaction rows"] -->

`GX_GUI_TRACE=1` prints one structured line per event:

```
GUITRACE: click canvas=0 element=12 detail="LOAD GAME"
GUITRACE: title-view canvas=1 element=-1 detail=""
GUITRACE: dialog-open canvas=8 element=-1 detail="Quit"
GUITRACE: modal-close canvas=-1 element=0 detail=""
```

Slider keyboard/pad adjustments also emit `slider-adjust` (`dir=`, `coarse=`,
`value=`) and scroll-list selection moves emit `list-select` (`selected=`,
`scroll=`) events for the parity gate. The `overlay-typography` row checks
EscapeMenu action/hint padding and verifies Settings binding labels do not
overlap their key buttons; headless `GUI typography/token tests` cover the
shared slider scale/surface tokens, overlay heading/close/hint hierarchy,
binding labels, dialog/message/ThemLab token colors and the help demo copy.
The `visual-polish` row checks centered MaterialsLab/ShaderLab card grids
and stable caption strips, TitleGX footer separation/alignment, and
DebugDisplay label/value column alignment; headless `GUI visual polish tests`
cover the same geometry and token propagation, including the unshadowed
version caption. The `spacing-rhythm` row checks Settings action-row
edges/gaps and footer alignment plus ThemLab row/panel insets and stepper
clearance; headless `GUI spacing rhythm tests` cover column insets, action
and footer alignment, binding-page grid, ThemLab row spacing and right-panel
content edges. <!-- [ai: idea=GX-I318, reason="document visual polish tests and interaction row"] --> <!-- [ai: idea=GX-I319, reason="document spacing rhythm tests and interaction row"] -->
Headless `GUI registry hardening tests` cover idempotent template and
element-template initializers, invalid/duplicate registration rejection,
deterministic first-handler dispatch, unknown IDs and bounded capacity.
<!-- [ai: idea=GX-I320, reason="document registry hardening tests"] -->
Headless `GUI GuiTester witness tests` cover the nonzero button state write,
the `tiText` commit callback count across rebuilds and reset clearing both
fixture witnesses. <!-- [ai: idea=GX-I321, reason="document GuiTester witness tests"] -->

Canvas builds also emit the element map (`GUITRACE: canvas-build ...` plus
one `GUITRACE: element ...` line per live element with name, text, rect, and
state flags), which is what keeps the gate calibration template-owned. The
trace is inert unless the environment variable is set. The layout gate also
validates the forced-template record and canvas 2 build before judging fit;
missing/damaged records or wrong templates fail, required rows are enforced
with an explicit blank `SCENE` fixture exemption, and `--scale` is documented
as tool UI (ImGui) only while `--native-scale` drives native resolution.

<!-- //ai: focused console layout/interaction coverage and gate rejection tests. -->
`make console-check` applies the same element-owned click calibration to the
gX-240 shell. It checks shell/save-browser/cartridge-pause text fit, control
bounds and overlap, plus D-pad focus order/wrap at 640x480, 1024x768 and
1280x720. It also exercises held Start, slot-0 isolation, save-browser return
and swallowing a cartridge click on idle wake. The display-free
`scripts/test_console_shell_check.py` tests the gate's rejection paths;
`make check-fast` and `make check` include them. See
[`console_240p.md`](console_240p.md) for the remaining coverage limits.

## Theme gate

`GX_GUI_THEME=<path>` overrides the active theme file for the run without
touching the persisted settings (audit runs still set `GX_NO_SETTINGS_SAVE`).
`scripts/gui_theme_check.py` uses it to load the default, high-contrast,
color-vision, and blueprint themes; each must report the requested path, keep
its contrast pairs at or above 4.5:1, and render a non-blank frame. The
high-contrast theme must additionally change pixels against the default
theme, so a loaded-but-unapplied theme fails the gate.

## Layout pass

`gX_GUI_Element_Text_Analyze` runs the *same* prepared text path as the draw
call (font selection, resolution scale, opt-in shrink, wrap, auto-size,
ellipsis) and returns the drawn bounds plus `wraps`, `truncated`, `overflow`,
and the applied `shrinkScale`. The `GX_GUI_TRACE` element map carries that
verdict per element (`textfit=W,H wraps=N truncated=N overflow=N shrink=S`),
so `scripts/gui_layout_check.py` fails a template when a label clips,
ellipsizes, or spills out of its box, or when the trace evidence is
missing/malformed/wrong-template. Findings that are deliberate (the
GuiTester 96 px font-scale demos) are allowlisted in the script with a
rationale; every other finding is a defect to size, reflow, or shrink. The
`--scale` option is tool UI (ImGui) only; `--native-scale` scales the actual
native resolution for native text geometry.

Shrinking is opt-in, not a global rule: `gX_GUI_Builder_Text_AutoShrink` (or
the text module's `autoShrink` field) reduces the font size until the natural
single-line width fits, floored at
`gX_GUI_TEXT_AUTOSHRINK_MIN_SCALE` (0.6) so unreadably small type still
reports truncation. Compact widget labels (button, checkbox, dropdown, radio,
toggle, stepper, tab, slider row) already opt in; headings and hero text
usually should not, because a deliberate size hierarchy is part of the
design.

## Text shadows

The per-element `TEXT_SHADOW` flag (or `gX_GUI_Builder_Text_Shadow`) draws the
label twice: a themed offset/color copy first, then the text. Tokens live in
`gui.style.textShadow`: `offsetX`/`offsetY` are base-1024 pixels scaled with
the font (a high-resolution run keeps the same relative depth), and `color`
alpha softens the shadow without a blur pass — alpha 0 disables it while the
element flag stays set. The bitmap and SDF draw paths share the same prepared
text, so the shadow follows whichever font renders; the title wordmark and
subtitle opt in as the first production use.

`make gui-shadow-check` drives the gate: zeroed tokens render byte-identical
to the shadow-free baseline, the bitmap shadow's pixels correlate with the
glyph mask shifted by the themed offset (down-right beats every other
direction), the SDF demo changes in its ROI, and the layout pass stays green
with shadows forced on every text. The editor's `TEXT_SHADOW` checkbox still
toggles the flag per element; theme authors control the look through the
tokens.

## Gradient depth

The SDF surface program (`guisurface.frag`) carries the authored gradient
modes — vertical, horizontal, and four-point (TL/BL/BR/TR corner order) — so
elements with `GRADIENT_ENABLE` render their gradients instead of a flat
fill on the SDF path too. On top of that, `gui.style.surfaceDepth` selects a
themed depth profile:

- `mode` 0 keeps the authored gradient (or the derived button ramp); 1 and 2
  apply the depth profiles to every SDF surface, including plain panels for
  which a contrasting top/bottom pair is derived from the fill.
- **horizon** (1): a sky/ground ramp with a soft, hue-preserving reflected
  band at `horizonPos` (surface-height fraction), `horizonSoft` for the band
  width and `horizonGlow` for its strength.
- **metallic** (2): a compressed ramp, an anisotropic highlight band
  (`metalBand`, `metalWidth`, `metalStrength`) and a top-edge rim
  (`metalRim`).

`make gui-depth-check` captures the GuiTester fixture with generated themes:
the authored vertical/horizontal ramps must survive the SDF path, the horizon
and metallic peaks must sit within tolerance of their token positions, the
`GX_GUI_SDF=0` fallback must return to the authored ramp without a band, and
repeat runs must be pixel-identical. Defaults keep `mode` 0, so existing
themes render unchanged.

## Aero glass

`gX_GUI_Builder_Shader_Glass` attaches `glass.frag` to an element: the shader
samples the accumulated backdrop (`gui.ping` — the scene capture plus every
canvas already composited) through a small gaussian blur, tints toward the
element color, and adds an inner silhouette rim and a top gloss. Tokens live
in `gui.style.glass` (`blur`, `tint`, `rim`, `refraction`, `gloss`; lengths
are base-1024 pixels scaled with the window). The element's own translucent
rect still draws first, so the flat fill is the fallback when the shader is
unavailable.

`GX_GUI_GLASS=0` is the force-off switch (same pattern as `GX_GUI_SDF=0`),
and zeroed tokens also skip the shader entirely — both paths must render
pixel-identically to the plain translucent fill. `make gui-glass-check` pins
that fallback, the backdrop variance drop under glass, the rim lift, and
repeat determinism. The GuiTester fixture carries the demo panel; any
template or theme surface can opt in with the builder call.

## Cursor light

`gui.style.cursorLight` adds a soft radial highlight to SDF surfaces that
follows the pointer: `strength` (0 = off, the default), `radius` in base-1024
pixels, and a warm `color`. The cursor is mapped per draw path — canvas
buffer coordinates through the inverse canvas transform for immediate
(text-bearing) surfaces, and window pixels through the viewport mapping for
the end-of-frame queued pass — so the highlight tracks the pointer under
docking and scaling too.

`make gui-cursor-light-check` parks the synthesized cursor over two different
controls with `GX_AI_INPUT` and gates the follow direction, the on/off
contrast at the same position, the strength-0 no-op (only hover state may
differ), and repeat determinism. The effect ships disabled pending the cost
and accessibility review; enabling it is a one-token theme change.

## Pause blur

The EscapeMenu's full-screen blur element samples `gui.ping`. On GUI-composited
scenes `ping` accumulates the background plus earlier canvases; renderer
scenes bypass that pipeline, so the draw path seeds `ping` from the current
`renderer.canvas` before drawing the menu (the 2026-09 audit finding 10 fix).
The blur program is `resources/shader/postprocess/blur.frag` — preloaded into
the shader heap under its full relative name, since the builder's lookup is by
exact heap name (the old `blur.frag` basename silently preloaded nothing and
left the blur element programless).

`make gui-pause-blur-check` captures the same `--gfx` frame with and without
`GX_GUI_SHOW_MENU=1`, models the backdrop as the shader's 19-tap gamma-2.2
kernel (offsets/weights mirrored in the script) followed by the theme's
`escape.dimOverlay` blend, and gates the model fit over the backdrop, the fit
beating a dim-only fit (proves the kernel ran), the panel region, and repeat
determinism. Disabling the seed turns the backdrop near-black; dropping the
blur program turns it dim-only — both fail.

## Effect production adoption

The visual effects are opt-in per theme: the default theme keeps the flat
blueprint look (zeroed glass tokens, cursor-light strength 0, flat depth
mode), and `resources/style/theme_aero.json` opts in with an aqua palette,
glass (blur 10 / tint 0.5 / rim 0.5 / refraction 3.0 / gloss 0.32), the
metallic surface-depth profile and a cool cursor light. The escape-menu panel
is a production glass surface — themes with non-zero glass tokens get a glass
pause panel, everything else keeps the flat fill, and `GX_GUI_GLASS=0` forces
it off. `make gui-effect-contrast-check` pins AA contrast of the pause
panel's hint/title/button bands over glass and over the flat panel, with the
cursor light parked away and on the hint; the GUI benchmark gains
`guitester-glass` and `guitester-cursor` rows for the advisory cost delta.

## Capture matrix

The capture matrix writes screenshots and `gui_matrix.md` under
`/tmp/opencode/gui_audit`. `SCENE` is an intentionally transparent full-screen
canvas. All other registered templates are expected to change the captured
image. Add templates to an explicit expected-blank set only when their
transparent behavior is intentional.

GPU capture/timing launches set `GX_SKIP_TESTS=1` so rendering validation is
independent from the headless `--test-only` gate. Direct `--test-only` runs
always execute the full suite.

<!-- //ai: optional final-boundary hook cleanup for deterministic console probes. -->
`audit_common.run_scene(..., clean=True)` strips ambient audit hooks before
applying the probe's overrides at the subprocess boundary. Passing a previously
cleaned dictionary alone does not remove inherited hooks when an environment
is rebuilt. Console probes opt into this cleanup, including GUI and scripted
input hooks; other callers retain the existing default behavior.

The scoreboard's completeness percentages are a curated coverage estimate,
not implementation progress telemetry. Runtime costs compare the title-scene
baseline against a template forced onto a second canvas at the default frame
cap; they are advisory, include process startup, and near-zero cost means the
template remains within that frame budget. A fresh complete `gui-check` matrix
is reused when available; pass `--refresh-matrix` to `gui_scoreboard.py` to
capture it again.

## Gate matrix

`scripts/audit_summary.py` registers the quick GUI matrix in its default tier
and adds the full GUI matrix, the interaction matrix, and the theme gate to
`--full` (so `make audit-summary-full` and the silver certificate cover them).
Results are cached by input fingerprint like every other gate; set
`AUDIT_CACHE=0` to force fresh runs.

The GPU-backed targets require a working display (by default `:1`) and remain
separate from the portable headless `make check` gate.
