# gX low-level GUI audit — 2026-12-26

<!-- [ai: idea=GX-I322, model=openai/gpt-6.3-astra, date=2026-12-26] Read-only low-level GUI runtime audit after GX-I303..GX-I321; source findings only, no implementation/default/gate/plan/receipt/Lean changes. -->

**Status:** Read-only GPT-6.3 Astra source audit at `8633a19f` on branch
`fix/gui-guitester-witness`. No source file, build, gate or runtime session was
changed by the reviewer. All triggers below are source-derived and await
runtime reproduction. Severity ordering: **4 High, 9 Medium, 2 Low; no Critical
finding established.**

**Remediation:** High findings LL-01–LL-04 are fixed on stacked branch
`fix/gui-low-level-highs` (GX-I326, pending publish): bounded wrap/ellipsis
terminators, escaped literal slider labels with a single numeric conversion,
scroll-registry invalidation on canvas unload plus GUI-unload reset, and safe
ScrollableList construction when element allocation fails. Low LL-15 is fixed
on stacked branch `fix/gui-audit-polish` (GX-I327, pending publish) with
tolerance-aware three-row ScrollableList sizing plus headless and live tests.
Medium LL-12 is fixed on stacked branch `fix/gui-css-reload` (GX-I343, pending
publish): each CSS resolve restores authored base fields before reapplying the
cascade, so reloaded sheets, removed declarations and cleared inline styles
cannot leave stale visibility, layer, geometry, layout, text, angle or shader
index values; headless `CSS RELOAD tests` cover hidden → block → removed with
picking and inline removal. LL-07, LL-08 and LL-10
are fixed on stacked branch `fix/gui-low-level-mediums` (GX-I328, pending
publish): UTF-8 backward navigation returns the lead-byte index, commit
callbacks run after external-buffer sync, and slider/list key navigation
revalidates canvas activity plus focus admission. LL-13 is fixed on stacked
branch `fix/gui-sdf-unload-order` (GX-I332, pending publish): the shared SDF
widget program is released after canvas element teardown so element clears
cannot lazily recreate it during GUI unload. LL-14 is fixed on stacked branch
`fix/gui-escape-fade` (GX-I333, pending publish): EscapeMenu fade-out continues
across updates until alpha reaches zero, and renderer-direct ordering draws the
menu from its canvas DRAW flag during the fade. Medium LL-11 is fixed on
stacked branch `fix/gui-review-followups` (GX-I334, pending publish): model
glass pass zero uses the shared target stack and balances target begin/end for
buffered and direct canvases; that slice also applies the fade-in alpha reset,
closing UPDATE/modal release, renderer-direct ping seed, queued gallery
open/close, rebuilt EXTRAS focus slot and tall multiline Message containment
follow-ups. Medium LL-05/LL-06/LL-09 are fixed on stacked branch
`fix/gui-low-level-interaction` (GX-I335, pending publish): sliders map
pointer coordinates into the owning buffered canvas and read current track
bounds, Settings compares persisted fields with the saved baseline so direct
edits mark dirty, and scrollbar drag identity survives geometry rebuilds while
release/unload cancel it. Medium LL-12 is fixed on stacked branch
`fix/gui-css-reload` (GX-I343, pending publish): CSS resolves restore authored
base fields before reapplying the cascade and removing declarations, with
headless reload/picking regression coverage.
<!-- [ai: idea=GX-I326, reason="record LL-01..LL-04 High remediation status on branch"] -->
<!-- [ai: idea=GX-I327, reason="record LL-15 three-row list remediation on branch"] -->
<!-- [ai: idea=GX-I328, reason="record LL-07/LL-08/LL-10 remediation on branch"] -->
<!-- [ai: idea=GX-I332, reason="record LL-13 SDF unload-order remediation on branch"] -->
<!-- [ai: idea=GX-I333, reason="record LL-14 EscapeMenu fade-out remediation on branch"] -->
<!-- [ai: idea=GX-I334, reason="record LL-11 and review follow-ups remediation on branch"] -->
<!-- [ai: idea=GX-I335, reason="record LL-05/LL-06/LL-09 remediation on branch"] -->
<!-- [ai: idea=GX-I343, reason="record LL-12 CSS base-restore remediation on branch"] -->

**Scope:** `src/gui/` core and element modules, shared builders and widgets,
rendering/order/matrix boundaries, ownership and heap lifetime across partial
rebuilds, Settings/bind/save/reset integration, gallery and title routes,
markup/CSS reloads, editor/ImGui boundaries and test/gate blind spots.

## 1. High findings

### LL-01 — Wrapped and ellipsized text can lose its terminator or overflow (fixed GX-I326)

- **Evidence:** `src/gui/element/text.c:107–115,176–178,208,340–357`
- **Mechanism:** Newline insertion overwrites the existing terminator before
  checking remaining capacity. A full preceding line and another emission can
  leave no terminator. Wrapped-line truncation also appends three dots without
  checking remaining space in the parent buffer, so a short final line near
  capacity can overflow.
- **Minimal fix:** Reserve space for the terminator before every append; bound
  ellipsis emission by remaining destination capacity.
- **Test idea:** ASan/canary-backed wrap tests with capacities 1–8, explicit
  newlines, CJK and 255-byte multi-line inputs.

### LL-02 — Slider labels are interpolated as variadic format strings (fixed GX-I326)

- **Evidence:** `src/gui/builder_widgets.c:485–492`;
  `src/gui/element/data.c:343–346`;
  `src/common/utils/pointercast.c:149–153`;
  `src/backend/raylib/raylib_wrappers.c:218`
- **Mechanism:** The builder embeds the literal label into `data->format`,
  which is later interpreted by `vsnprintf` with one numeric argument. A label
  containing `%` conversions or a stray percent can cause argument mismatch and
  undefined behavior. Current Settings labels are safe; the public builder API
  remains affected.
- **Minimal fix:** Format the numeric value separately, then concatenate the
  literal label with bounded operations.
- **Test idea:** Slider labels containing `%s`/`%d`-looking text, percent signs
  and maximum-length labels; verify rendered text and no format warnings.

### LL-03 — Scroll-list registry outlives canvas destruction (fixed GX-I326)

- **Evidence:** `src/gui/gui.c:1020–1026,936–945`; `src/gui/canvas.c:128–166`;
  `src/gui/builder_widgets.c:59–64,1175–1203`
- **Mechanism:** Clear/remove-element invalidates entries, but direct canvas
  unload does not unregister lists. Reusing the canvas address can make an
  obsolete registry entry pass liveness checks and dereference an expired
  caller-owned `scrollPtr`.
- **Minimal fix:** Invalidate entries on canvas unload and reset the registry
  on GUI unload; associate entries with canvas generation.
- **Test idea:** Register a list, unload its canvas, reuse the slot for
  unrelated content, inject wheel input and assert no old entry survives.

### LL-04 — Composite ScrollableList construction dereferences NULL on allocation failure (fixed GX-I326)

- **Evidence:** `src/gui/builder.c:154–158`;
  `src/gui/builder_widgets.c:1014–1016,1058–1063,1068–1070,1092–1096,1101–1103`
- **Mechanism:** `Element_Begin` returns with `currentElement=NULL` when
  allocation fails, and ScrollableList immediately dereferences it at multiple
  construction stages. A nearly full canvas can crash midway through widget
  creation.
- **Minimal fix:** Check every allocation and abort construction safely;
  preferably preflight the composite's required slots.
- **Test idea:** Build the list with zero through five remaining slots and
  injected allocation failures.

## 2. Medium findings

### LL-05 — Scrollbar drag capture is lost on rebuild (fixed GX-I335)

- **Evidence:** `src/gui/builder_widgets.c:930–941,1157–1160,1241–1262`;
  `src/gui/update.c:205–213,1076–1081`
- **Mechanism:** Drag changes offset and requests refresh; next-frame refresh
  deletes the dragging entry and reconstruction initializes `dragging=false`,
  while the held mouse no longer supplies `PRESSED`. ThemLab’s list loses
  capture after the first scroll change.
- **Minimal fix:** Preserve active drag identity across same-list rebuilds
  while replacing geometry; cancel on genuine teardown.
- **Test idea:** Hold through three movement/refresh cycles, then release.

### LL-06 — Slider value calculation ignores canvas transforms (fixed GX-I335)

- **Evidence:** `src/gui/update.c:357–368`;
  `src/gui/element/data.c:221–246`; `src/gui/builder_widgets.c:478–484`
- **Mechanism:** Picking inverse-transforms the cursor, but slider processing
  compares game-space coordinates against buffer-space bounds. Offset, zoom or
  rotation produces wrong values even when the slider hit is correct; track
  bounds are also baked at construction.
- **Minimal fix:** Supply the module with resolved canvas-local coordinates and
  current track bounds.
- **Test idea:** Map a 25% track point through `ToScreenPoint`, press it and
  assert 25% under rotation and nonuniform scaling.

### LL-07 — UTF-8 backward navigation can split codepoints (fixed GX-I328)

- **Evidence:** `src/gui/element/textinput.c:183–189,374–387,489–493`
- **Mechanism:** `PrevSeqStart` skips continuation bytes but returns the
  position after the lead byte. Backspacing `é` leaves its lead byte behind;
  Left can place the cursor inside a character.
- **Minimal fix:** Return the validated lead-byte index.
- **Test idea:** Left, Backspace and undo over two-, three- and four-byte
  characters embedded between ASCII characters.

### LL-08 — Commit callback observes stale external text (fixed GX-I328)

- **Evidence:** `src/gui/element/textinput.c:510–535`;
  `src/main_tests.c:8739–8748`
- **Mechanism:** Last printable batch updates internal text before Enter, but
  the callback runs before external-buffer synchronization. Consumers reading
  their bound buffer miss same-frame edits. GX-I321’s direct-callback witness
  cannot detect this.
- **Minimal fix:** Synchronize the external buffer before invoking the commit
  callback.
- **Test idea:** Queue a character and Enter together, recording the external
  string inside the callback.

### LL-09 — Native Settings edits bypass dirty tracking (fixed GX-I335)

- **Evidence:** `src/gui/templates/settings.c:245–257,271–277`;
  `src/gui/element/data.c:408–417`; `src/gui/update.c:455–462`;
  `src/gui/binding.c:218–223`; `src/settings.c:817–857`
- **Mechanism:** Volume, sensitivity and similar controls write directly into
  Settings. Unlike Apply, Reset and theme changes, those edits do not set
  `dirtyFlag`; after a successful save, changing only a slider and pressing
  Back bypasses the unsaved-changes warning.
- **Minimal fix:** Track actual persisted-field changes against the saved
  baseline.
- **Test idea:** Save, change one slider through mouse and keyboard separately,
  press Back and verify the warning; unchanged widgets must remain clean.

### LL-10 — Focused slider/list navigation bypasses admission (fixed GX-I328)

- **Evidence:** `src/gui/update.c:622–623,650–684,693–696`;
  `src/gui/builder_widgets.c:1289–1297`
- **Mechanism:** Directional slider adjustment and list navigation dereference
  focused slots without the eligibility check used by Confirm. Disabling,
  hiding or edit-locking a focused widget can still mutate its bound state.
- **Minimal fix:** Revalidate canvas activity and `Focus_Admitted` before
  specialized navigation.
- **Test idea:** Focus each widget, disable or edit-lock it, inject arrows and
  PageDown, and assert values remain unchanged.

### LL-11 — Glass rendering leaks the render-target scope on direct canvases (fixed GX-I334)

- **Evidence:** `src/gui/element/model.c:142–148,179–188,204–214`;
  `src/wrappers/drawing.c:462–497`
- **Mechanism:** With glass enabled and ping loaded, pass zero begins a ping
  target. Its matching end depends on `canvas->buffer.rt.id > 0`. A fresh
  direct canvas has zero there, leaving ping bound while pass one samples it
  and subsequent draws continue.
- **Minimal fix:** Balance every successful target begin independently of
  canvas FBO identity; use the existing target stack.
- **Test idea:** Direct glass fixture followed by a sentinel primitive; assert
  target depth, framebuffer, viewport and sentinel pixels.

### LL-12 — CSS reload leaves removed declarations active (fixed GX-I343)

- **Evidence:** `src/gui/css.c:239–248,722–732,891–943`
- **Mechanism:** The cascade mutates live element fields without restoring
  authored base values. Removing `display:none` or changing it to `block`
  leaves `visible=0`; removed layer and geometry declarations can persist
  similarly.
- **Minimal fix:** Restore authored values before resolving changed sheets, or
  transactionally rebuild affected canvases.
- **Test idea:** Reload hidden → block → declaration removed and check
  visibility, picking, layer and width.
- **Fix (GX-I343):** `gX_GUI_CSS_ResolveCanvas` restores the per-element fields
  touched by the previous cascade from an authored base snapshot before
  applying declarations again. Removed declarations, reloaded sheets and
  cleared inline styles therefore revert to authored values. Headless
  `CSS RELOAD tests` drive the mtime reload path through hidden → block →
  declaration removed and check visibility, picking, layer, width, layout/text
  restoration and inline-style removal.

### LL-13 — SDF shader can be recreated during GUI shutdown (fixed GX-I332)

- **Evidence:** `src/gui/gui.c:929,936–945`;
  `src/gui/element/element.c:89–96,151–155,183`; `src/gui/widgetsdf.c:233–256`
- **Mechanism:** GUI unload releases the SDF shader before unloading elements.
  Element clear reapplies defaults, calls SDF attach and lazily recompiles when
  the backend and theme remain enabled; the recreated shader survives unload.
- **Minimal fix:** Release SDF after element teardown or suppress resource
  attachment during clear.
- **Test idea:** Repeated SDF-enabled load/unload with shader allocation and
  deletion counters.

## 3. Low findings

### LL-14 — EscapeMenu fade-out lasts one update (fixed GX-I333, follow-ups GX-I334)

- **Evidence:** `src/gui/update.c:963–983`
- **Mechanism:** The falling edge decrements alpha once, then
  `prevShowMenu=false` forces hiding on the next update. Renderer-direct
  ordering also drops the menu once `SHOW_MENU` clears (`src/gui/gui.c:1855–1859`).
- **Minimal fix:** Track a closing state independently until alpha reaches
  zero.
- **Test idea:** Sample opacity and draw admission across a 150 ms close.
- **Follow-up (GX-I334):** Reapply fade-in alpha after canvas rebuilds, release
  UPDATE/modal as soon as closing starts while DRAW fades to zero, and seed the
  renderer-direct ping pass from the menu's DRAW admission so fade-out blur
  does not sample stale scene content.

### LL-15 — ThemLab three-row list computes two rows (fixed GX-I327)

- **Evidence:** `src/gui/templates/themlab.c:264–267`;
  `src/gui/config.h:163`; `src/gui/builder_widgets.c:991–993`
- **Mechanism:** Binary32 `1.8f / 0.6f` rounds just below three; truncation
  yields two. Scroll range and thumb geometry inherit the error. (Same finding
  as R8 in the current-state audit.)
- **Minimal fix:** Use tolerance-aware floor or explicit row count.
- **Test idea:** Assert three visible rows and maximum offset five for the
  eight-item fixture.

## 4. Verified strengths

- Stable layer ordering and reverse picking, buffered bounds and ordinary clip
  admission are present (`canvas.c:335–355`; `update.c:364–392`).
- Shader/scissor boundaries flush both drawing queues; immediate SDF surfaces
  inherit scissor (`wrappers/drawing.c:583–590,642–669`;
  `widgetsdf.c:344–351`).
- Callback payload size rejection and dispatch-time ownership resolution are
  implemented (`binding.c:125–144`; `element/data.c:449–458`).
- Modal return-focus generation checks, GuiEditor target generation checks,
  deferred dialog/lab teardown and staged markup replacement are present. No
  reason was found to reopen those specific earlier findings.
- Element clear resets the `KEEP_HEAP` bits before unload; an apparent
  partial-refresh module-heap leak was not established.

## 5. Coverage gaps

Existing wrap tests exercise single-line capacity; scroll tests cover
invalidation and modal cancellation; GuiTester checks callback counters
directly. Highest-value additions are **multi-frame rebuild interaction tests,
real text dispatch, sanitizer-backed boundary tests and live framebuffer/state
witnesses**. Docked direct SDF coordinates, model/shape ordering, transition
interruption, registry exhaustion and editor capture across scene reloads still
need runtime verification.

<!-- [ai: idea=GX-I344, reason="record first low-level audit coverage-gap slice"] -->
**GX-I344 coverage follow-up (branch `test/gui-audit-coverage`):** headless
`GUI AUDIT COVERAGE tests` now pin transition interruption and replacement
(mid-out and mid-middle clear restores transition-owned tint/transform,
cross-style replacement resets offset/angle, callback fires with the visual
midpoint, normal/reduced-motion completion resets participating canvases while
opted-out canvases keep sentinel state), scroll geometry registry saturation
through the shared registration path (16 slots, 17th rejected, existing-key
updates, two-canvas reclamation, overlapping thumb/wheel selection orders by
canvas stacking then registration with hidden-upper fallback and active-capture
cancellation),
and model/shape element-type draw order, slot identity and reverse picking with
hidden/disabled fallback (ordering/picking metadata path, not rendered module
output). Docked direct SDF coordinates, live framebuffer/state witnesses and
editor capture across scene reloads remain runtime coverage gaps.

<!-- [ai: idea=GX-I345, reason="record native text dispatch and scripted input parity coverage"] -->
**GX-I345 native text dispatch follow-up (branch `fix/gui-native-text-dispatch`):**
the live `native-text-dispatch` row drives `GX_AI_INPUT` through the real input
char queue, click-to-focus and GUI update path into GuiTester's `tiText` field:
ordinary typed characters commit `Hello! HI`, scripted Ctrl+A selects all and
the next printable key replaces the buffer with `X` (committing once with the
synced external buffer), and a printable key sent before focus is dropped
rather than replayed when the field is clicked later. `src/input.c` now
propagates the scripted Ctrl modifier to native key state for the action frame
without leaking it into the following printable action, and key-only virtual
input no longer lets stale virtual mouse coordinates overwrite native/scripted
mouse positions; the scripting virtual-input merge resets and copies the new
fields, callback-slot `GUIClick` writes carry their override through shared
slots, `GUIKey` clears stale mouse/ctrl flags when no click is pending, and
`Deactivate` drops pending clicks/keys while preserving the explicit held-key
bitmap. `INPUT tests` pin those transient virtual-input state transitions,
held-key preservation and next-frame modifier release; `scripting_check`
covers a state-isolated markup callback clicking a second spatially distinct
control then queuing `GUIKey`.

<!-- [ai: idea=GX-I346, reason="record docked direct SDF coordinate mapping fix and framebuffer witness"] -->
**GX-I346 docked direct SDF coordinates follow-up (branch `fix/gui-docked-sdf`):**
the live `direct-sdf-docked` row captures a docked direct GuiTester canvas in
flat and SDF modes and verifies four off-center swatches keep their mapped
interior colors, border/edge treatment, clean exteriors, direct-canvas
unbuffered trace, cursor-light falloff and a pronounced themed corner/border
scale while a themed cursor light follows the mapped pointer. `src/gui/widgetsdf.c`
now maps immediate direct-canvas SDF boxes, corner radius, border width and
cursor-light span from logical game coordinates into framebuffer pixels using
the live viewport and maps cursor light through the shared input viewport,
while buffered canvases keep buffer-space coordinates. The pre-existing
asymmetric top-inset viewport/input Y-origin mismatch found during review is
fixed on `fix/gui-viewport-origin` (GX-I347 below). Remaining runtime coverage
gaps: editor capture across scene reloads and broader live framebuffer/state
witnesses beyond the docked direct SDF row.

<!-- [ai: idea=GX-I347, reason="record viewport/input Y-origin reconciliation and asymmetric viewport witnesses"] -->
**GX-I347 viewport/input Y-origin follow-up (branch `fix/gui-viewport-origin`):**
`gX_Drawing_Viewport_GLRect` converts a top-down GUI viewport box into
bottom-left GL/scissor/blit pixels with signed arithmetic;
`gX_Drawing_SetViewport` now writes the converted Y into `drawinfo` and
`glViewport` using the live target height, while `gui.viewportBox`,
`ScreenToGame`/`GameToScreen` and raw RHI viewport semantics keep their
existing spaces. Renderer-direct present blits reuse the same conversion with
a nonnegative guard, and the added `GX_GUI_TEST_TOP_INSET` development hook
drives the live asymmetric witness. Dock admission now accounts for available
height after the top inset; cramped fallback checks both width and height; and
docked viewport fitting no longer forces the minimum scale out of bounds
before fallback runs. Direct SDF resolution and box reconstruction share the
same live framebuffer extents so cursor lighting cannot drift during resize
settlement. Headless `GUI VIEWPORT ORIGIN tests` pin identity,
symmetric/asymmetric/fractional conversion, resize, top-inset viewport/pointer
roundtrip, docked inset and height-constrained fallback; the live
`asymmetric-viewport-gui` row verifies docked 80px top-inset direct/buffered
flat+SDF swatches at mapped centers, old displaced position misses, SDF edge
witness and an undocked direct-flat horizontal top-half clip/pick; the
`editor_host_check` hosted GFX menu check uses a fresh extent-checked capture
and measures native pause-panel pixel bands against traced top-down viewport
geometry. Remaining runtime coverage gaps: broader live framebuffer/state
witnesses beyond the docked direct SDF and reload witnesses.

<!-- [ai: idea=GX-I348, reason="record editor capture and preview ownership across canvas rebuilds"] -->
**GX-I348 editor capture and preview ownership follow-up (branch
`fix/gui-editor-reload-capture`):** `tools_sync_target_canvas` binds editor
gesture, solo, selection, history and preview transform state to a live
`USED` target canvas slot and its build generation. On replacement it cancels
drag/resize/pan/property gestures, requires a fresh press/release for new
gestures, clears selection, painted selection, pending operations and
undo/redo history, drops solo stashes without writing their old DRAW mask into
replacement slots, recaptures the replacement base transform, resets preview
zoom/pan, re-establishes edit locking, and invalidates unrelated
markup/save/overwrite authority. Loss of an established target (including
`gX_GUI_Remove_Canvas` and reused slots) invalidates authority immediately;
a displaced dirty document is reported with a toast and its dirty/history
state is cleared with the discarded replacement policy. Solo stashes record
their owner generation, restore requires a valid resolved owner, and
retarget/close preview restoration requires a matching generation. Explicit
File > Reload canvas is confirmed by the GUI refresh pass:
`gX_Tools_Editor_NotifyCanvasRefresh` records the build that actually ran;
preflight rejection and scene clear/make cancel the request immediately while
a transition-deferred refresh keeps it without a frame timeout, and a document
edit during that deferred interval cancels the pending reload instead of
letting it later discard the edit. An explicit authored-document reload requires a MARKUP
dispatch from the captured document path, a matching pre-refresh base
generation, and source confirmation for the resulting build generation;
mismatched or non-markup builds reject the reload and revoke the in-place
destination, while runtime placeholder scene-template reloads keep their
separate non-authored semantics. A first
save that establishes authored identity cancels any pending deferred reload so
its newly captured destination cannot inherit a source-unrestricted build. The editor keeps pending reload intent
separate from `canvas->refresh`: the update pass checks
`gX_Tools_Editor_RefreshRequested`, which requires a live `USED` slot whose
current generation equals the reload base generation before admitting
editor-generated work. Cancelling an editor reload (edit, close or retarget)
never clears an independent engine refresh request, and a queued editor reload
leaves no shared `canvas->refresh` bit behind (the global `gui.refresh` pass
trigger may still schedule one harmless pass). Opening an empty target grants
no unconditional write authority: an authored file locks in-place save
(`CanSave`, `SaveRequest`, `SaveSnapshot`) until an actual build notification
confirms the markup template, while runtime scene opening uses an explicit
placeholder intent whose broader contract is the first successful template
build (any template id, including markup/empty dispatch) independently of any
suggested scratch file's existence. Rejected/mismatched builds and edits
revoke the destination; intentionally empty authored files already built on
the markup template establish immediately and remain the legitimate
empty-document save control. Deferred authored startup binds readiness to a
markup-template dispatch whose registered source path matches the pending
path, validates the recorded generation against the live canvas before
attachment, and retires readiness on clear or competing notifications, so
unrelated readable content cannot adopt the authored path before or after
notification. Fallback recovery is limited to the identified playground
target and uses the transactional registered-markup replace path, removing
placeholder rows instead of appending authored elements; the public replace
helper rejects removed/inactive canvas slots before staging. Deferred startup
requests cancel on terminal close or explicit new runtime opening, and
runtime open validates the live canvas before capturing a tools session
(rolling back a newly captured session on failure). While deferred startup is
waiting, the editor renders only a waiting/close surface so panels,
shortcuts and mutations remain unavailable. Deferred automation hooks wait for
established document readiness, use live `USED` slot counts, and allow
intentionally empty established markup saves. Save/overwrite authority is epoch-scoped: editor
panel IDs include `s_documentEpoch`, active editor-panel text input is
deactivated while foreign active widgets are preserved, editor modals are
closed, and overwrite confirmation is bound to its captured destination and
document epoch.
Headless `EDITOR RELOAD CAPTURE tests` cover active pan/drag replacement,
fresh pan and resize/drag/undo recovery, equal- and shorter-slot solo masks,
replacement base transform, property/painted/pending invalidation, missing
targets and recycled slots (including same-generation reattachment), rejected
reload followed by replacement at +1/+2/+5 frames, deferred successful
reloads beyond four frames and real transition-deferred refresh cancellation
without discarding edits, refresh ownership (engine refresh pending before or
during deferral survives editor cancellation; close/retarget leave no editor
refresh behind), scene clear/make before refresh, an actual production
refresh-pass invocation plus real registered-markup refresh success and
preflight-rejection integration with template-state restore, delayed initial
build/save-lock and revoked-authority cases, intentionally empty authored-file
save positive control, displaced dirty documents, a valid authored-file
positive save control, pre-sync generation checks, deferred-open cancellation
on close/new open, runtime-open failure staying inactive/session-free,
runtime placeholder scratch-state parity, unrelated readable deferred content
rejection both before and after notification, source-path mismatch rejection,
transactional fallback with two-element and empty-authored roundtrips,
waiting-frame control gating with injected shortcut input and panel-absence
checks, stale reload pre-validation against direct/recycled replacements,
explicit reload source-mismatch and non-markup revocation, first-save
deferred-reload cancellation, removed-slot replace rejection,
deferred automation readiness, stale save-path InputText / foreign input /
genuine overwrite modal epoch isolation, direct replacement before
close/retarget, and exact restoration of viewport insets, transition state,
editor settings and markup template registry membership. The development hooks
`GX_TOOLS_TEST_REPLACE_FRAME` and `GX_TOOLS_TEST_REPLACE_HIDE` drive
`editor-input-check`: `reload-pan` proves frame-ordered reset, cancellation
and one fresh pan commit after a held pan; `reload-solo` uses a deliberately
hidden replacement slot (`slot=0`, visible-region positive control), proves a
pre-replacement solo pixel difference, and requires masked-vs-clean reload
mean absolute RGB difference below the 0.75 gate tolerance after the stale
solo stash is discarded. Headless coverage uses synthetic clear/make ordering;
GX-I350 below adds the runtime scene-response pixel witness.

<!-- [ai: idea=GX-I350, reason="record runtime scene-response editor replacement pixel witness"] -->
**GX-I350 runtime scene-response pixel witness (branch
`test/gui-scene-response-witness`):** the development-only
`GX_TOOLS_TEST_SCENE_RESPONSE_FRAME` hook in `src/tools/tools.c` calls
`gX_MainData_Switch(gX_SCENE_TITLE)` once at the requested frame while the GUI
editor is active, so the live gate exercises the real main-loop scene response
(`GUITRACE: respond`, `gX_GUI_Respond`, `clearAll`, and `make`) instead of
synthetic editor notifications. The live `editor-input-check` `scene-response`
row opens the editor on the playground markup, switches to TitleGX through that
runtime path, pins its capture at frame 130 with `GX_SHOT_READY_FRAMES=160`,
and compares the clean response, a hidden-slot visual positive control
(`GX_TOOLS_TEST_REPLACE_HIDE=0`), and a stale run carrying pre-switch zoom
`1.50`, solo masking, and a held middle-button pan across the switch. It
requires a pre-request pan acquisition, an ordered response → TitleGX build →
hidden mask → generation-mismatched stale stash drop → view reset → replaced
canvas trace with `pan=1 drag=0 solo=1 reload=0 first=0 save=0`, matching
dropped/replacement generations, no post-response pan acquisition or commit,
and the stale-vs-clean mean absolute RGB difference staying below `0.75` while
the hidden control is clearly visible. `run_markup` builds its environment
inside the private settings context so the isolated settings path reaches the
subprocess, and clean scene environments now strip ambient `GX_TOOLS_*` and
`GX_EDITOR_*` hooks. A temporary mutation removing the solo owner-generation
check fails both `scene-response` (`pixel_delta=17.723`, matching its hidden
control) and `reload-solo`.

<!-- [ai: idea=GX-I351, reason="record model-glass canvas clip restoration and clipped direct/buffered pixel witness"] -->
**GX-I351 model-glass canvas clip restoration (branch
`fix/gui-glass-clip-restore`):** `gX_Drawing_ClearBG` scopes and clears the
target but unconditionally disables the scissor test. Model-glass pass zero
redirects into `gui.ping` and calls it, so pass one and later elements painted
outside `canvas->clipRect` although picking still rejected the clipped half.
`src/gui/element/model.c` now saves the incoming `SCISSOR_TEST` enable and
`SCISSOR_BOX` before the glass target begin and restores them immediately after
`EndTexture`, before pass one, for both direct and buffered canvases. The live
`gui-interaction-check` `glass-clip-restore` row cuts GuiTester's `plain` CSS
swatch in half with `GX_GUI_TEST_CLIP`, pins capture at frame 70 with
`GX_SHOT_READY_FRAMES=120`, validates `(9,9,3)` sample patches, and compares
unclipped/clipped direct glass-off/on and clipped buffered glass-off/on
captures: the inside blue swatch paint remains visible, the outside half stays
non-blue and matches the glass-off control within mean RGB delta `2.0`, direct
frame-70 glass adds exactly one balanced target scope whose ends return
`stack=0`, and buffered frame-70 glass adds one ordered nested depth-2 scope
restoring with `bindMatch=1 vpMatch=1 matrixMatch=1`. Pre-fix reproduction and
a mutation removing the scissor-enable restore both fail `direct-clip-on` with
leaked outside RGB `(0,150,220)`; after the fix both direct and buffered
clipped runs keep outside `(92,17,112)` with outside delta `0.000` and pass.

<!-- [ai: idea=GX-I352, reason="record multipass shader loop target-scope leak and live loop witness"] -->
**GX-I352 multipass shader loop target scope (branch
`fix/gui-shader-loop-scope`):** buffered multipass shader elements began the
intermediate `gui.pong`/`gui.ping` target, ended it, then redundantly reopened
`canvas->buffer.rt` before the final pass. Each iteration leaked an extra
target scope, unbalancing begin/end counts, overflowing the scope stack and
corrupting later frame drawing. `src/gui/element/shader.c` now relies on nested
`EndTexture` target restoration and leaves the enclosing canvas/screen target
active for the next pass and draw. `src/gui/templates/guitester.c` adds the
development-only `GX_GUI_TEST_SHADER_LOOPS` probe on its pure-green shader row,
accepting only exact `1`/`2` values and retaining the one-loop default for
invalid input. The live `gui-interaction-check` `shader-loop-scope` row
compares buffered one- and two-loop captures pinned at frame 30 with
`GX_SHOT_READY_FRAMES=60` (plus an invalid `3` run that must match one-loop):
both keep the green shader centre and following blue/green CSS swatches,
whole-frame mean delta `0.000`, whole-run begin/end balance with no stack
overflow or failed restore fields, and frame-30 buffered targets show exactly
one ordered extra nested scope (`stack=2` begin to `stack=1` restore with
`bindMatch=1 vpMatch=1 matrixMatch=1`) while top-level ends return `stack=0`.
Pre-fix reproduction and a mutation restoring the redundant reopen fail `loops
2: target scopes unbalanced begin=299 end=269`; the fixed row passes.

<!-- [ai: idea=GX-I353, reason="record shader clipRect final-pass fix and clipped direct/buffered witness"] -->
**GX-I353 shader clipRect final pass (branch `fix/gui-shader-clip`):**
`gX_GUI_Element_Shader_Draw_Shader` unconditionally disabled `SCISSOR_TEST`
around the quad to protect against stale renderer state, so shader output
ignored `canvas->clipRect` in direct and buffered canvases while later flat
elements stayed clipped. `src/gui/element/shader.c` now preserves an active
scissor on the final pass when the canvas clip is active, while retaining the
disable/restore guard for intermediate ping/pong targets and unclipped or
stale states. The live `gui-interaction-check` `shader-clip` row clips
GuiTester's green shader row to its left half at pinned frame 30 with
`GX_SHOT_READY_FRAMES=60` and compares direct/buffered full, clipped,
clip-elsewhere control, and two-loop clipped captures using bounds- and
shape-checked `(9,9,3)` patches: the full row is green inside/outside, controls
show non-green background, and clipped runs keep inside green while outside
stays non-green and matches the control within delta `2.0`. Target tracing
also requires balanced whole-run scopes, ordered frame-30 depths, and one
additional balanced nested restore scope in the two-loop clipped run relative
to the one-loop clipped run. Pre-fix reproduction fails `buffered-control:
clipped control still painted green outside shader clip`; the fixed row
passes.

<!-- [ai: idea=GX-I354, reason="record buffered canvas transform composite and picking witness"] -->
**GX-I354 canvas transform composite/picking witness (branch
`test/gui-canvas-transform-witness`):** `src/gui/update.c` adds the
development-only `GX_GUI_TEST_CANVAS_TRANSFORM=canvas,ox,oy,sx,sy,angle`
probe inside `#ifndef GX_LEAN_RELEASE` guards with an exact six-field
`strtol`/`strtof` parse rejecting index overflow, non-finite values, trailing
junk and zero scales, setting only the existing
`canvasOffset`/`canvasScale`/`canvasAngle` fields without changing composite
or hit-test code. The live `gui-interaction-check` `canvas-transform` row pins
identity and transformed GuiTester captures at frame 30
(`GX_SHOT_READY_FRAMES=60`) and applies offset `(-50,40)`, nonuniform scale
`(1.2,0.8)` and `25°` rotation. Four bounds/shape-checked `(9,9,3)` color
samples (green block, blue block, near-right-edge blue sample at 5.85 grid,
and the plain CSS swatch) must move to their mapped affine positions, no
longer match their expected colours at the old sample positions, and stay
correct in the identity control; invalid zero-scale, trailing-junk,
overflowing-index and non-finite specs must match the identity frame within
mean RGB delta `0.75`. Click-traced cases require the initial unchecked
canvas-2 checkbox element and matching click canvas/element identity: identity
centre click and transformed mapped near-edge click (4.94 grid x) each emit
exactly one checkbox click and end checked, the old untransformed point emits
zero checkbox clicks and stays unchecked, and an old-then-mapped sequence
emits exactly one checkbox click and ends checked. This pins composite pixels
against inverse-transform picking in `gX_GUI_Canvas_ToBufferPoint`.

<!-- [ai: idea=GX-I355, reason="record batch shape paint ordering and inherited cull fix with live shape witness"] -->
**GX-I355 batch shape paint ordering and culling (branch
`fix/gui-shape-paint-order`):** `gX_GUI_Element_Shape_Draw` drew non-shader
shape primitives immediately through the RHI batch while element backgrounds
and text stayed queued in the native raylib batch; without a flush the
deferred native rect overpainted circles, lines, triangles, points and
beziers. The same switch also inherited the 3D cull-face state, so
triangle/point quad geometries could be culled. `src/gui/element/shape.c` now
calls `gX_Drawing_Flush()` before each immediate batch primitive (point, line,
bezier, circle, triangle) to drain queued native draws in element order, and
disables/restores cull face around the batch switch like the existing shader
shape path. `src/gui/templates/guitester.c` adds the development-only
`GX_GUI_TEST_SHAPES_OFF=1` probe (exact `1`; other values keep the default)
inside `#ifndef GX_LEAN_RELEASE` to skip GuiTester row-4b shapes for a negative
control. The live `gui-interaction-check` `shape-paint` row captures default,
shape-off and invalid `2` runs at pinned frame 30
(`GX_SHOT_READY_FRAMES=60`): bounds/shape-checked `(9,9,3)` patches and
region counts require the yellow circle sample, magenta triangle centroid,
cyan line (`>=20` pixels), red point (`>=1`) and visible-left-of-panel green
bezier (`>=10`) in both default and invalid `2` frames, while the shape-off
control matches the authored `(40,40,40)` background at both patches and has
zero line/point/bezier pixels; invalid `2` also matches the default frame
within mean RGB delta `0.75`. Temporary mutation to the original
unflushed shape path fails `default circle patch missing expected color:
[40,40,40]`; a mutation keeping flush but removing the cull-face guard fails
`default triangle patch missing expected color: [40,40,40]`; the fixed row
passes (`GUI_INTERACTION_CHECK` 38/38).

<!-- [ai: idea=GX-I356, reason="record 3D native-queue flush fix and live model/shape occlusion/picking witness"] -->
**GX-I356 model/shape occlusion and picking live witness (branch
`test/gui-occlusion-witness`):** while adding overlapping shape/model
controls, the model probe cube did not appear inside its GUI element rect.
`gX_Drawing_Begin3D` called `gX_Batch_Flush()` but not
`raylib_Drawing_Flush()`, so the element background still queued in the native
raylib batch was flushed at the next boundary over the immediate 3D model
draw, hiding the cube (the old raylib BeginMode3D drained that batch first).
`src/wrappers/drawing.c` now drains `raylib_Drawing_Flush()` before batch
flush and RHI 3D setup. `src/gui/templates/guitester.c` adds the
development-only
`GX_GUI_TEST_OCCLUSION=shape|shape-hidden|shape-disabled|model|model-hidden|model-disabled`
probe (exact modes; other values ignored; compiled out of `GX_LEAN_RELEASE`),
which appends an overlapping clickable `OCC-SHAPE-BTN` or `OCC-MODEL-BTN`
control and a same-rect shape circle or cube model element on top; model mode
uses `paramTranslate` so the cube projects into the probe rect without moving
the shared canvas camera. The live
`gui-interaction-check` `occlusion-picking` row captures baseline, invalid
`bogus`, visible and hidden shape/model frames at pinned frame 30
(`GX_SHOT_READY_FRAMES=60`), requires baseline/invalid parity within delta
`0.75`, visible shape center patch yellow `(255,200,0)` and gray fill
`(40,40,40)`, hidden shape lacking yellow and showing blue button fill,
visible model center patch cube `(204,204,204)` and dark-blue fill
`(10,20,40)`, hidden model lacking cube pixels and showing button fill; click
traces require zero events for visible shape/model (blocked) and exactly one
canvas/element/detail-matched button click for hidden and disabled
shape/model fallback. Temporary mutation removing the Begin3D
`raylib_Drawing_Flush()` fails `model visible center missing cube pixels:
[10, 20, 40]`; the fixed row passes (`GUI_INTERACTION_CHECK` 39/39).

<!-- [ai: idea=GX-I357, reason="record live renderer-direct dialog OK callback dispatch and restore witness"] -->
**GX-I357 renderer-direct dialog OK dispatch live witness (branch
`test/gui-dialog-ok-witness`):** `src/gui/update.c` gives the development-only
`GX_GUI_TEST_DIALOG=gfx` probe dialog a traced OK callback
(`gX_GUI_TestDialogOnOk`, compiled out of `GX_LEAN_RELEASE`) that increments a
per-process counter and emits `dialog-probe-ok` with detail `count=N`; the
cancel callback remains NULL. The live `gui-interaction-check`
`renderer-direct-dialog` row now also drives Resume-then-OK: background Resume
click must stay blocked, the OK button must receive exactly one
canvas/element-matched click, no `dialog-cancel` may fire, exactly one
`dialog-probe-ok` event must arrive on canvas 8 with detail `count=1`, and the
ordered sequence must be `dialog-open` -> click OK -> `dialog-ok` ->
`modal-close` (menu) -> `dialog-probe-ok` (callback after deferred close). The
row also captures OK-closed, Cancel-closed and menu-only baseline frames with
`GX_SHOT_READY_FRAMES=240`, pinned at frame 240 after the same pointer-away
move; both capture logs must contain their complete close sequence (with
canvas/element-matched click), and both closed frames must match each other
within whole-frame mean delta `<=0.5` and dialog-centre delta `<=1.5` and the
menu-only baseline within `<=2.0` / `<=4.0` (allowing the post-close focus
highlight), alongside the existing dialog-open vs menu pixel delta check.
Existing live Cancel flow stays green; mutation changing the probe event name
fails `renderer dialog OK dispatch wrong` (`clicks=[...] callbacks=[]`), and
the fixed row passes.

<!-- [ai: idea=GX-I360, reason="record text-input field clipping, focus scroll and live pixel witness"] -->
**GX-I360 text-input clipping live witness (branch `fix/gui-textinput-clip`):**
`gX_GUI_Element_TextInput_Draw` previously queued selection, text and cursor
draws with no scissor, so a long value spilled past the field into neighboring
controls (the source comment called width overflow inherent). The draw now
clips to the element rect intersected with `canvas->clipRect`, restores the
enclosing canvas clip after the field scissor (or disables it when the canvas
has no clip), clamps padding for narrow fields so the caret fits, and
horizontally scrolls focused text so the caret remains inside the content
width. `src/gui/templates/guitester.c` adds the development-only
`GX_GUI_TEST_TEXT_LONG=1` probe (exact `1`; other values ignored, compiled out
of `GX_LEAN_RELEASE`) that seeds `tiText` with a long unfocused value. The
live `gui-interaction-check` `textinput-clip` row clicks `tiText`, types
twelve `W`s via `GX_AI_INPUT` (1.10–1.98s), and captures at pinned frame 125
(`GX_SHOT_READY_FRAMES=140`): click-only and long-focused frames must have
identical pixels outside the `115x24` field (max delta `<=2.0`, zero
over-threshold pixels) and change at least 40 pixels inside; a single
right-edge caret column must span a contiguous white run of at least 16 rows
(proving horizontal scroll). A field-clipped typed run must keep later
elements (`x>=700`: wrap, SDF text, glass panel) matching a tiny-clip
move-only control within max delta `2.0`; the clipped field must remain
visible (interior mean delta `>=5.0`). An enclosing clip
(`2,400,300,624,468`) containing the field and later glass/SDF elements must
keep pixels outside that clip matching the tiny-clip control (max `<=2.0`)
while the later glass and SDF regions differ from that tiny-clip control
(mean `>=5.0`, proving the reference actually contains them) and still match
the unclipped long frame (mean delta `<=2.0`), proving the enclosing canvas
clip is restored rather than left at the field rect. A partial-field
intersection clip (left half) with `GX_GUI_TEST_TEXT_LONG=1` must match the
tiny-clip control outside the half-field intersection (max `<=2.0`), remain
visible inside (mean `>=5.0`), and differ glyph-wise from the same partial
clip without the long probe (at least 20 changed pixels); invalid
`GX_GUI_TEST_TEXT_LONG=2` must match the default field ROI directly (mean
`<=0.75`, max `<=2.0`). Temporary mutations fail as expected: removing the
field scissor gives outside max `237.0`/26 over-threshold pixels; removing
enclosing restore leaks later elements outside the canvas clip (max `248.0`);
disabling horizontal scroll leaves only a `7`-row white caret run instead of
`20`. The fixed row passes (`GUI_INTERACTION_CHECK` 40/40).

<!-- [ai: idea=GX-I361, reason="record pointer caret placement, drag selection and persistent focus scroll witness"] -->
**GX-I361 text-input pointer caret and drag selection (branch `fix/gui-textinput-caret`):**
`gX_GUI_Element_TextInput_Update` previously only handled keyboard editing
while pointer clicks merely focused the field, leaving the caret at its
previous position (often the end) and offering no mouse caret placement or
drag selection (the November systems audit recorded this limitation). Layout
metrics (font, scaled size, spacing, padding, caret width, horizontal scroll)
are now shared between drawing and pointer hit testing; focused text keeps a
persistent `scrollX` adjusted minimally to keep the caret visible, and
clicking/dragging in buffer space (through `gX_GUI_Canvas_ToBufferPoint`,
excluding tool capture and outgoing transitions) maps the pointer X through
the current scroll offset and measured UTF-8 codepoint boundaries to a caret
byte index. Initial press requires the current occlusion canvas/element owner
so an overlay/clipped click cannot move an underlying field's caret; click
sets the caret and selection anchor (Shift-click extends from the existing
anchor); holding the button extends selection from the press anchor even
outside the field; pointer movement is tracked by `mouseLastX` so a
stationary held click at a scrolled edge cannot remap through a changed
scroll offset and select text without movement; release samples the final
release coordinate and keeps the selection for replacement. Password fields
map masked `*` positions back to source codepoint byte indices;
unfocused/SetText paths reset scroll and pointer drag state, while blocked
paths reset pointer drag state. Scroll clamping also limits `scrollX` to the
remaining displayed text width so shrinking text cannot leave nonempty text
scrolled out of view. The live `gui-interaction-check` `textinput-caret` row
drives `GX_AI_INPUT` clicks at interior/start/end field offsets with Enter
commits (`HXello`, `AHXello`, `AHXelloY`); drag selections left-to-right
(180 ms release endpoint), right-to-left and partial (`Q`, `Z`, `Zlo`); a
scrolled long-text case (`GX_GUI_TEST_TEXT_LONG=1`): click, End, drag the
visible scrolled suffix and Backspace must leave `Long field value clips`;
a shrink case: click, End, five Ctrl+Backspace deletions, click left edge and
type `X` must commit `XLong ` (the view clamps back to the text start); and a
scrolled edge-click case: click, End, stationary click in the left padding
and Backspace must remove only the single preceding character (`Long field
value clis inside it`). Mutations fail as expected: pointer handling disabled
(`HelloX`, `HelloXA`, `HelloXAY`); ignoring `scrollX` in hit mapping (`value
clips inside it`); scroll-width clamp disabled (`Long X` instead of `XLong `); final release
sampling disabled (`Qo` instead of `Q`); stationary-drag guard disabled
(`Long field vas inside it` on the edge click). Fixed row passes
(`GUI_INTERACTION_CHECK` 41/41).

<!-- [ai: idea=GX-I362, reason="record canvas clipRect focus admission and scroll-list input gating"] -->
**GX-I362 clipRect focus admission and scroll-list input (branch `fix/gui-clip-focus-scroll`):**
Pointer picking and flat/direct/SDF paint already honored canvas `clipRect`,
but keyboard focus and scroll-list wheel/thumb paths did not. Shared canvas
predicates `gX_GUI_Canvas_ClipContainsPoint` / `gX_GUI_Canvas_ClipOverlapsRect`
now require positive area and treat enabled clips as half-open, matching the
painted scissor. `gX_GUI_Focus_Admitted` rejects an element with no positive
overlap with an enabled clip (and zero-area elements under a clip), so
Tab/arrow/D-pad cycles, `Focus_First`, `Focus_Set`, modal focus restore,
slider/list keyboard checks and keyboard confirm activation skip fully clipped
controls while partially visible controls remain admitted. Layout resolution
runs before pending-focus restoration and `gX_GUI_Update_PruneClippedFocus`, so
CSS/flex movement cannot leave stale focus on a newly clipped child; pruning
clears stale focus (also preventing clipped text-input/native activation
consumption). `gX_GUI_ScrollList_UpdateWheel` / `UpdateDrag` now require the
buffer-space pointer inside the shared positive-area half-open clip predicate
and positive clip overlap for both the list rect and thumb candidate (as does
picking for element candidates), so clipped-away or zero-overlap touching
targets do not scroll, capture or pick while unclipped and clipped-visible
targets do. Headless `GUI CORE FOCUS MODAL` checks clip admission (zero
overlap excluded, zero-area element excluded, 1px partial overlap admitted,
zero-height intersecting clip rejected, backward cycle wrap skips clipped
rows) and stale clipped-focus pruning including partial-focus retention; `GUI
CORE CLIP` adds right-edge half-open and touching-edge zero-overlap picking
checks; `GUI CORE SCROLL` checks clipped-away/visible wheel and thumb
press/release plus zero-height, right-edge, touching-clip and inside-clip
cases. The live `gui-interaction-check` `clip-focus-scroll` row
clips GuiTester canvas 2 to `tiText`, clicks it and cycles ten Tabs: focus must
wrap through title controls and never enter clipped canvas-2 controls; it then
clips ThemLab canvas 2 away from/over the list and verifies unclipped and
clipped-visible wheel/drag scroll to `new game/load game/settings` or
`extras/credits/quit`, while clipped-away wheel/drag stay at
`continue/new game/load game`. Mutations fail as expected: removing focus clip
admission fails unit `GUI CORE FOCUS FAIL: clip admission accepted clipped
element` plus live `clip focus cycle entered clipped canvas-2 control`;
removing scroll-list clip hit checks fails `GUI CORE SCROLL FAIL: clipped-away
wheel moved (3)` (9 unit errors including touching cases) plus live
clipped-away wheel rows; reverting `ClipContainsPoint` to inclusive edge checks
fails right-edge unit checks (`GUI CORE CLIP FAIL: buffered clip right edge`,
`GUI CORE SCROLL FAIL: right-edge clip wheel moved (3)`, `right-edge thumb
captured (1)`, `touching-clip thumb captured (1)`), and removing
candidate/scroll overlap checks fails touching-edge unit checks (`GUI CORE CLIP
FAIL: buffered touch clip left edge`, `GUI CORE SCROLL FAIL: touching-clip
wheel moved (3)`). Fixed row passes (`GUI_INTERACTION_CHECK` 42/42).

<!-- [ai: idea=GX-I363, reason="record measured UTF-8-safe single/wrapped ellipsis and literal-reference live witness"] -->
**GX-I363 measured UTF-8-safe text ellipsis (branch `fix/gui-text-ellipsis`):**
`gX_GUI_Element_Text_Prepare` previously truncated overflowing single-line
labels by slicing bytes with `(rect.width - 8) / avgCharW`, which could split
UTF-8 sequences and let measured content exceed `rect.width`, while wrapped
text ellipsized only the last line through byte-based `Ellipsize`.
`gX_GUI_Element_Text_EllipsizeFit` now chooses the longest measured UTF-8
codepoint-boundary prefix plus `"..."` at or under `maxWidth` (empty output
when even `"..."` does not fit; negative invalid/argument sentinel; capacity
canaries), `gX_GUI_Element_Text_EllipsizeWrapped` fits every overwide line
while preserving blank/interior/trailing lines, and
`gX_GUI_Element_Text_Ellipsize` backs capacity-clamped prefixes off to a
UTF-8 boundary. `Text_Prepare` routes `wrap` output and hard-newline text
through per-line fitting (preserving `layout.wraps` for authored newlines),
recomputes multiline horizontal fit from the maximum individually measured
line width instead of raylib's aggregate width/byte-count mix, and accepts an
empty successful wrapped result for whitespace-only input without falling back
to a visible ellipsis. Upstream `gX_GUI_Element_Text_WrapEx` preserves
leading/interior/trailing empty lines, clears pending whitespace across hard
newlines, backs capacity-clamped copies off to complete UTF-8 codepoints,
stops immediately on capacity truncation (prefix-preserving), handles
oversized segments with a largest-complete-UTF-8-prefix copy, and reports
truncation; `Wrap` keeps its return contract and `WrapText` propagates the
flag. Headless `GUI WRAP` and `GUI TEXT ELLIPSIS` tests cover mixed
narrow/wide measurement, 3-byte UTF-8 cuts, bare/too-narrow ellipsis, output
capacities/canaries, `Ellipsize` boundary backoff, wrapped/hard-newline fits,
whitespace-adjacent newlines, leading spaces with 255-byte words, oversized
255/256/257-byte and multibyte-capacity segments, whitespace-only empty wrap,
and a 255-byte CJK `WrapEx` -> `EllipsizeWrapped` end-to-end case; `GUI TEXT
LAYOUT` expects a truncated measured fit inside the rect, derives shrink/wrap
fixture widths from natural text, and checks overwide-word truncation and
whitespace-only wrapped labels. `src/gui/templates/guitester.c` adds the
development-only `GX_GUI_TEST_TEXT_ELLIPSIS=1` probe (exact `1`, compiled out
of `GX_LEAN_RELEASE`) with mixed-width/UTF-8 single-line, three-line wrapped
and hard-newline elements plus same-size literal expected-output references
(flat opaque dark fill, white text, null-guarded builder fields). The live
`gui-interaction-check` `text-ellipsis` row requires `truncated=1`,
`overflow=0`, expected `wraps` flags, measured `textfit` within rect and at
least half the width, full in-bounds element rects, exact full-crop pixel
equality (max delta `<=2.0`) between each probe and its literal reference,
white glyph pixels and per-line white row runs (1/3/2), no probe pixels
immediately outside the six rects vs default, and invalid `2`/unset absence
plus element-trace and pixel parity. Mutations fail as expected: restoring old
average byte truncation fails live `text ellipsis single overflowed its rect`;
ellipsizing only the last wrapped line fails headless wrap cases and live
`wrapped overflowed its rect`; dropping one ellipsis dot fails 11 headless
checks and live `single rendered text differs from expected reference (max
225.0)`. Five GPT-6.3 Astra read-only review rounds (final no remaining
P0-P3) fixed an expired stack `fit` buffer in wrapped fitting, stale layout
assertions and fixed-width wrap/shrink fixtures, upstream wrap UTF-8 splits,
prefix-preservation and pending-whitespace/newline bugs, oversized-segment and
whitespace-only wrap edge cases, hard-newline routing, multiline aggregate
measurement, live output-proof gaps, nullable builder dereferences and
full-rect pixel-bound checks. Fixed row passes (`GUI_INTERACTION_CHECK`
43/43).
