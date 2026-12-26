# gX native GUI template audit — December 2026

<!-- [ai: idea=GX-I305, model=openai/gpt-6.3-astra, date=2026-12-25] Read-only native GUI template review for owner triage. -->

**Status:** Read-only GPT-6.3 Astra review at `9aeb8524`, branch `feature/gui-template-audit`, 2026-12-25. Source evidence only; no runtime verification. Remediation: T1 and T5 fixed plus T12 partial on stacked branch `fix/gui-template-safety` (GX-I307); T2 and T3 fixed on stacked branch `fix/gui-settings-bindings` (GX-I308): binding-page Reset Keys resets keyboard bindings only, native Confirm activation and Cancel/Menu back/pause handling consume captured bindings, with Escape retained as the documented recovery key; T4 fixed on stacked branch `fix/gui-themlab-clarity` (GX-I309): ThemLab sample buttons report preview-only state, APPLY is now the TOAST demo, the miniature title menu is inert, and the real reset dialog is preserved; T7 fixed on stacked branch `fix/gui-editor-list` (GX-I310): the list shows only live target elements with 12-row paging and readable index/name/kind rows (dimensions fallback), the scale field is labeled Scale X and edits params.scale.x, and geometry slider bounds derive from the target canvas dimensions; T11 fixed on stacked branch `fix/gui-viewport-fixtures` (GX-I311): EscapeMenu establishes its full-screen canvasBox before constructing the builder, the pause macro drops unreachable console branches, and the Example macro prologue derives grid dimensions from the canvasBox; T10 fixed on stacked branch `fix/gui-overlay-composition` (GX-I312): Message sizes to its content with a reserved close column, bounded wrapped text and opaque sunken surface, while Dialog sizes to wrapped title/body text and shrinks action labels inside bounded buttons; T6, T14 and T15 fixed on stacked branch `fix/gui-settings-lifecycle` (GX-I315): settings exits from title and pause report unsaved changes, Save reports success/failure with retry before clearing dirty, Reset refreshes both hosts and idle sliders follow external values, and Escape cancels binding capture with a visible cancel hint while commit/cancel restore the originating slot focus. T8 and T13 fixed on stacked branch `fix/gui-input-parity` (GX-I316): the GuiEditor sync timer compares baked readouts and rebuilds only changed state while queuing restoration of the focused editor control, and D-pad directions are normalized with keyboard arrows so horizontal input adjusts focused sliders, vertical input navigates scroll lists, and in-place widget refreshes preserve focused controls. T9 and T17 fixed on stacked branch `fix/gui-typography-tokens` (GX-I317): Settings binding labels stop before the key column with auto-shrink and paired panel text tokens, binding capture contexts are short-lived builder locals, dialog/message/ThemLab/label colors use theme tokens, Settings labels and help demo summary are clarified, the redundant Settings element-end call is removed, and the version contract is preserved. T19 fixed on stacked branch `fix/gui-registry-hardening` (GX-I320): template and element-template registries reject invalid IDs, null handlers and empty names, reject duplicate IDs keeping the first handler deterministic, bound full capacity, dispatch defensively rejects missing handlers, and built-in initializers are one-time idempotent. T16 fixed across stacked branches `fix/gui-typography-tokens` (GX-I317, Settings bind contexts are short-lived stack locals) and `fix/gui-guitester-witness` (GX-I321: GuiTester's sample button writes nonzero state, the unused commit-message buffer is removed, and button/commit witnesses are readable through template getters with headless coverage). Pending publish. <!-- [ai: idea=GX-I308, reason="record T2/T3 binding remediation on branch"] --> <!-- [ai: idea=GX-I309, reason="record T4 ThemLab sample remediation on branch"] --> <!-- [ai: idea=GX-I310, reason="record T7 GuiEditor list remediation on branch"] --> <!-- [ai: idea=GX-I311, reason="record T11 canvas fixture remediation on branch"] --> <!-- [ai: idea=GX-I312, reason="record T10 overlay composition remediation on branch"] --> <!-- [ai: idea=GX-I315, reason="record T6/T14/T15 settings lifecycle remediation on branch"] --> <!-- [ai: idea=GX-I316, reason="record T8/T13 editor sync and directional parity remediation on branch"] --> <!-- [ai: idea=GX-I317, reason="record T9/T17 typography token and copy remediation on branch"] --> <!-- [ai: idea=GX-I320, reason="record T19 registry hardening on branch"] --> <!-- [ai: idea=GX-I321, reason="record T16 GuiTester witness remediation on branch"] -->

## 1. Verdict

The native GUI has a workable beta foundation: shared widget builders, explicit callbacks, theme tokens, generation-checked editor selections, deferred dialog closure and an established screenshot matrix. The principal concerns are callback lifetime, controls whose advertised actions differ from their implementation, and inconsistent interaction across input devices.

**19 findings: 5 High, 10 Medium, 4 Low.**

| Ownership | High | Medium | Low |
|---|---:|---:|---:|
| Template-local and template-specific callbacks | 4 | 6 | 3 |
| Template infrastructure and engine core | 1 | 4 | 1 |
| **Total** | **5** | **10** | **4** |

The highest-priority finding is the synchronous destruction of the MaterialsLab/ShaderLab Back button's own callback storage. The existing deferred dialog-close implementation provides a useful precedent. Settings also exposes a global reset from its keyboard-only page and offers keyboard mappings that native menu navigation does not consume.

The review does not justify a general GUI rewrite. The findings support small, separately reviewable changes with explicit interaction witnesses.

## 2. Scope and method

Reviewed all 18 native canvas registrations in `src/gui/templates/template_registry.c:95–124`, the six element registrations in `src/gui/templates/element_template_registry.c:66–73`, their builders, supporting macros and relevant callback, input, canvas, data and settings paths.

The renderer-enabled registry contains 18 templates; SynthVisKeyboard is conditional. ViewportGrid remains registered outside that conditional, with its implementation guarded separately. Dynamic MARKUP registration is identified as a related boundary.

Contract and historical context:

- `docs/ui_maturity.md:3–32,43–64` — presentation levels, fresh-install Basic and domain overrides.
- `docs/editors.md:24–29,350–371,390–425` — editor ownership, preview-only labs, scale and input contracts.
- `docs/gui_testing.md:6–25,270–325,419–455` — template, interaction, layout and effect coverage.
- `docs/gui_audit_2026-12.md:25–51,57–76` and `docs/gui_systems_audit_2026-11.md:18–31,38–51,73–87` — earlier engine findings and evidence boundaries.
- `docs/ideas.md:465–466` — GX-I305 scope.

Inspection used repository source, gate definitions, test code and documentation. No repository files were written. No builds, tests, gates, screenshot captures, display sessions or asset changes were performed.

**Evidence notation:** Every finding below is **Source**. Geometry observations are calculations from authored coordinates. Risks involving runtime appearance, timing, memory lifetime or input sequences require reproduction. No measured contrast, frame cost, crash rate or pass result is claimed.

**Severity:** High covers dangerous or broken behavior and materially misleading actions. Medium covers interaction, accessibility, layout, state consistency and coverage. Low covers copy, maintenance and documentation.

## 3. Template inventory

**M** = registered-template capture matrix (`gui-matrix`); **L** = template layout audit (`gui-layout`); **Q** = quick subset. These indicate intended coverage in the source, without asserting a successful run. Additional named checks are identified where relevant.

| Template | Files and lines | Purpose / audience | Notable structure | Gate / view coverage |
|---|---|---|---|---|
| TitleGX | `src/gui/templates/titlegx.c:58–125,310–1139` | Player and tool entry point | Full/play/demos variants; eight view IDs; anchored menu; scene, tool and console callbacks | M, L; `title-flow`, `gui-interaction`, console and editor routes |
| Settings | `src/gui/templates/settings.c:59–296` | Player preferences and keyboard mapping | Two-column panel, maturity radios, conditional controls, 21 two-slot binding rows | M, L, Q; title Back, toggle, shadow and cursor-light probes |
| EscapeMenu | `src/gui/templates/templates.c:247–556` | Pause, mixer and cartridge controls | Blur, dim, panel, standard/console branches, modal actions | M, L, Q; Resume, pause blur, effect contrast, console checks |
| GuiTester | `src/gui/templates/guitester.c:27–445` | Widget and rendering regression fixture | Shapes, gradients, shaders, model, CSS, inputs, wrap and fonts | M, L, Q; checkbox, clipping, depth and glass probes |
| GuiEditor | `src/gui/templates/guieditor.c:57–443` | Native inspection and editing fixture | Target list, generation handles, inspector, sliders, sync timer | M, L; CPU identity tests. Separate ImGui editor gate |
| ThemLab | `src/gui/templates/themlab.c:41–352` | Theme designer preview and widget gallery | Stateful widgets, miniature menu, blueprint preview, tokens and reset dialog | M, L; theme, text metrics and paired editor lifecycle |
| MaterialsLab | `src/gui/templates/materialslab.c:35–177` | Material-response demonstration | Five shader cards, shadows and Back | M, L; interactive Back lifetime needs dedicated coverage |
| ShaderLab | `src/gui/templates/shaderlab.c:37–190` | Backdrop-effect demonstration | Six shader cards, shadows and Back | M, L; interactive Back lifetime needs dedicated coverage |
| Dialog | `src/gui/templates/templates.c:698–798` | Modal confirmation and alert | Dimmer, title, body, optional Cancel and OK | M, L; CPU dispatch, quit cancellation, renderer-direct interaction |
| Message | `src/gui/templates/templates.c:640–687` | Transient notification | Grid panel, baked toast string and dismiss button | M, L; toast replacement helper coverage |
| DebugDisplay | `src/gui/templates/templates.c:567–632` | Developer HUD | Fixed panel, live FPS, scene, resolution and canvas rows | M, L; live refresh behavior needs dedicated checks |
| SDFT | `src/gui/templates/templates.c:202–233` | Shader reproduction fixture | Fixed plain, GUI-surface and SDF rectangles | M, L; effect-specific witnesses desirable |
| Example | `src/gui/templates/templates.c:180–193` | Legacy macro/API demonstration | Eight translucent color swatches | M, L |
| Demo | `src/gui/templates/templates.c:52–75` | Basic builder demonstration | Surface shader and text rectangle | M, L |
| Demo2 | `src/gui/templates/templates.c:82–97` | Basic rectangle demonstration | Two fixed colored rectangles | M, L |
| Scene | `src/gui/templates/templates.c:105–112` | Transparent scene host | Empty builder canvas | M, L; explicitly expected blank |
| ViewportGrid | `src/gui/templates/templates.c:118–173` | Renderer viewport demonstration | Shared renderer textures in a calculated 2×2 grid | M, L; live camera/texture validation separate |
| SynthVisKeyboard | `src/gui/templates/synthvis.c:35–63` | Synth visualizer scene | Fourteen white and ten black key rectangles | M, L in renderer builds; live key-state coverage separate |
| Element templates | `src/gui/templates/element.c:35–117`, `src/gui/templates/element_template_registry.c:44–73` | Native widget authors | Button, Slider, CheckBox, DropDown, Radio, Button_Standard | Indirect widget and fixture coverage |
| MARKUP | `src/gui/markup.h:41`, `src/gui/markup.c:754–793` | Authored GUI content | Dynamic registration, staged markup construction | Markup/GUI editor tests; outside the 18 native-template rows |

## 4. Prioritized findings

### 4.1 Template-local findings and template-specific callbacks

| ID | Severity | Evidence | Mechanism and impact | Smallest change | Test idea |
|---|---|---|---|---|---|
| T1 | **High** | Source — `src/gui/templates/materialslab.c:160–173`, `src/gui/templates/shaderlab.c:172–186`, `src/gui/templates/lab_common.c:52–67`, `src/gui/canvas.c:187–193,274–291`, `src/gui/element/element.c:145–160`, `src/gui/element/data.c:434–470` | Both Back buttons synchronously clear canvas 2 from their own data callback. Clearing unloads the element's data heap; dispatch subsequently writes `data->execute.done`. This is a source-visible use-after-free path, analogous to the earlier dialog issue. | Queue lab closure and drain after canvas dispatch, validating that the requested lab still owns the canvas. Share the lifecycle with the tools close path where appropriate. | Invoke each real Back data module under a memory sanitizer; verify storage remains valid through dispatch, title returns and repeated open/close works. |
| T2 | **High** | Source — `src/gui/templates/settings.c:115–142`, `src/settings.c:507–554,810–813` | **Defaults** on KEYBOARD BINDINGS raises the global reset flag. The reset changes audio, display, tool paths, UI level, theme, camera, accessibility and tour state alongside bindings. The binding page gives no indication of this scope or confirmation. | Give the binding page a binding-only reset operation, or explicitly disclose and confirm a global reset before execution. | Seed nondefault values in unrelated domains, activate binding Defaults, and assert only the approved fields change. Include cancellation. |
| T3 | **High** | Source — `src/gui/templates/settings.c:60–65,115–132`, `src/settings.c:374–377`, `src/input.c:91–119,283,1387–1419`, `src/gui/update.c:947–958`, `src/gui/element/element.c:377–390` | Confirm, Cancel and Menu are presented as editable keyboard actions. Native activation still reads Enter/Space directly and menu handling reads `input.menuKey`, initialized to Escape. Capturing a persistent binding does not update those paths. Users can save mappings that do not change the advertised native interaction. | Identify the intended binding scope. Route native actions through the approved mapping with an explicit recovery key, or label/omit unsupported native mappings. | Remap each action, reopen the relevant screen and exercise both replacement and original keys. Verify persistence and an accessible recovery path. |
| T4 | **High** | Source — `src/gui/templates/themlab.c:48,77–83,127–139,177–180,217–230`, `src/gui/builder_widgets.c:311–326`, `docs/editors.md:26` | APPLY reports **Applied!** while its only operation is a toast. PLAY, BACK and QUIT all write zero to the same already-zero gallery variable. The miniature menu also creates focusable buttons without actions. These demonstrations can be confused with real navigation and theme changes, especially beside the theme editor. | Label the section as sample interactions; rename APPLY to a toast demonstration and make decorative controls inert or give them observable preview-only results. Preserve the real reset dialog. | Traverse the gallery without a mouse. Each focus stop should produce an identifiable result; no sample should claim a committed theme change or actual navigation. |
| T6 | Medium | Source — `src/gui/templates/settings.c:135–142,176–179,253–282`, `src/gui/binding.c:218–238,268–289`, `src/settings.c:681–698,832–839` | Dirty-state feedback depends on entry route. Title Back returns before checking `dirtyFlag`; pause Back shows an unsaved warning after leaving the Save controls. The caller also ignores the Save result. The UI offers no consistent success/failure witness. | Centralize Settings exit feedback and report the existing save result. Preserve the current persistence policy. | Exercise mouse, Escape and pad Back from both hosts with clean, dirty and failed-save states; verify truthful feedback and a reachable retry. |
| T7 | Medium | Source — `src/gui/templates/guieditor.c:255–259,303–324,338,416–439` | The native editor shows at most 14 raw slots, with no paging or `USED` filtering in the list. Later elements are inaccessible through that list. The label `scale` edits only `params.scale.x`; slider bounds use the editor canvas dimensions. | List live elements, expose paging or scrolling, label the field `Scale X`, and derive geometry ranges from the target canvas. | Inspect a target with more than 14 elements, a removed slot, unequal canvas dimensions and asymmetric scale. Reach the final live element and verify the edited axis. |
| T8 | Medium | Source — `src/gui/templates/guieditor.c:146–158,288–296`, `src/gui/update.c:195–223,878–890` | Once a selection exists, the repeating 0.35-second timer requests an editor rebuild whenever mouse buttons are up. The refresh invalidates focus; the timer does not request restoration of the active editor control. Keyboard editing can lose its position even without a target change. | Refresh only changed readouts or preserve the active field and restore it after a necessary rebuild. | Select an element, focus a slider, wait through several timer periods and send repeated keyboard adjustments. Verify the same field remains focused. |
| T9 | Medium | Source — `src/gui/templates/settings.c:74–111,115–132`, `src/gui/templates/templates.c:646–683,717–793`, `src/gui/templates/themlab.c:103–112,317–336` | Settings binding labels, toast/dialog surfaces and several foregrounds use literal colors. ThemLab applies `textOnCanvas` to multiple surface roles. Theme changes cannot independently control all these foreground/background pairs. Binding labels also occupy 1.6 grid units while the first button begins at +1.35. | Use existing appropriate text/surface tokens where feasible; allocate nonintersecting label and key rectangles and fit long key names. | Check default, high-contrast and color-safe themes with long key names, capture state, focused/disabled controls and a dimmed background. Measure rendered pairs before claiming contrast. |
| T10 | Medium | Source — `src/gui/templates/templates.c:662–683,735–793`, `src/gui/gui.c:251–267` | Message text occupies x=1.7–6.3 and y=2.8–5.2; its X button occupies x=5.6–6.1 and y=2.7–3.2. The rectangles intersect. Dialog title, body and action text use fixed boxes without explicit wrapping or shrinking in the template. Bounded string storage alone does not ensure readable content. | Reserve a close-button gutter; use bounded wrapping and an explicit long-text policy for dialog title/body and action labels. | Construct near-capacity strings, multiline text and long unbroken words at narrow and wide aspect ratios. Check rendered text bounds against controls. |
| T11 | Medium | Source — `src/gui/templates/templates.c:318–328,389–427,428–491`, `src/gui/builder.c:96–110,180–208`, `src/gui/templates/macros.h:136–150` | EscapeMenu creates its builder before overwriting `canvasBox` with screen dimensions. Example's macro prologue reads global screen dimensions directly. Both can diverge from an existing reduced canvas. The pause macro also retains console geometry branches despite being invoked only in the non-console branch. | Establish the intended canvas dimensions before constructing the builder. Keep the macro fixture consistent with its canvas and remove unreachable pause branches. | Build on a smaller offset canvas and compare panel, close-button and hit rectangles with the final canvas box; repeat after resizing. |
| T12 | Medium | Source — `src/gui/templates/titlegx.c:310–319`, `src/gui/templates/lab_common.c:52–67`, `src/tools/tools.c:155–186,647–657`, `src/gui/binding.c:218–238` | MaterialsLab and ShaderLab replace the title through canvas 2 while their Back callback independently manages audit state, clears the canvas and clears focus. The tools close path owns a similar but different sequence. Generic title Back operates on title view state rather than explicitly closing these galleries. | Give gallery entry/exit a single deferred ownership path and explicitly define Escape, East and return focus. | Open each gallery from EXTRAS; test button, Enter, Escape, East and repeated opening. Assert one active gallery, one return destination and usable focus. |
| T16 | Low | Source — `src/gui/templates/guitester.c:27–56,237–242,393–398`, `src/gui/templates/settings.c:67,109–110,128–131`, `src/gui/binding.c:124–143` | GuiTester's commit-message buffer is written and reset without an identified reader; its sample button writes zero to zero. Settings retains an entire static context array even though `OnClick_Context` copies each payload synchronously. | Give test state an observable assertion or remove unused storage. Supply a short-lived bind context to the copying API. | Confirm callback payloads survive partial rebuilds and the fixture can distinguish button activation and text commitment. |
| T17 | Low | Source — `src/gui/templates/titlegx.c:468–495,831–840,905`, `src/gui/templates/settings.c:219–223,242–245,280–290`, `src/gui/templates/themlab.c:170,277–279`, `scripts/version_check.py:241` | Help's demo summary omits Physics Sandbox. `Sens`, `Tool Nav`, `blue` and `THEM LAB` are terse or inconsistent with the public labels. Settings includes an extra no-op Element_End. Version text is repeated, although the version script checks it. | Clarify labels with short scoped wording or tooltips, align the demo summary, and remove the redundant end call. Keep the existing version contract. | Compare help entries with available destinations and check updated labels at the compact layout floor. |
| T18 | Low | Source — `src/gui/templates/titlegx.c:58–69,677–744,916–1071`, `src/gui/binding.c:189,277,295–369`, `src/gui/templates/materialslab.c:99–173`, `src/gui/templates/shaderlab.c:104–186` | Title view IDs are duplicated as numeric callback arguments. EXTRAS carries a numeric selector plus a long callback chain. Menu and gallery chrome repeat substantial builder sequences, increasing the chance of mismatched labels, routing and state. | Share title view constants and store callbacks alongside card labels. Extract only repeated gallery chrome that already has identical behavior. | Assert each visible card's intended callback, disabled cases, all variant counts and unchanged focus order. |

### 4.2 Template infrastructure and engine-core findings

| ID | Severity | Evidence | Mechanism and impact | Smallest change | Test idea |
|---|---|---|---|---|---|
| T5 | **High** | Source — `src/gui/templates/guieditor.c:197–244,427–439`, `src/gui/builder_widgets.c:464–475`, `src/gui/update.c:437–462,1014–1030`, `src/gui/element/data.c:431–434` | Normal editor slider dispatch resolves a generation-checked field handle. Keyboard adjustment directly reads and writes cached `data->dst.ptr` before ordinary canvas data dispatch. A rebuilt or reused target can therefore bypass the editor's stale-handle guard. | Resolve the destination through the same checked path before every keyboard adjustment; reject missing, stale or inadmissible destinations before dereference. | Focus an editor slider, invalidate or reuse its target slot, then inject Left, Right and Page keys before the next data update. Verify no stale write and no modification of the replacement element. |
| T13 | Medium | Source — `src/gui/update.c:963–982,1014–1056`, `src/gui/templates/element.c:43–47`, `src/gui/builder_widgets.c:447–475` | Left/Right and Page keys adjust focused sliders. D-pad Left/Right bypass that branch and cycle focus instead. List navigation likewise receives keyboard values before D-pad input is read. A pad can reach controls whose keyboard editing semantics it cannot reproduce. | Normalize directional input before widget-specific handling. Preserve Up/Down or another documented escape from an adjustable control. | Drive equivalent keyboard and pad sequences through Settings volume, pause mixer and ThemLab list; compare value, selection and focus transitions. |
| T14 | Medium | Source — `src/gui/builder_widgets.c:464–487`, `src/gui/element/data.c:221–228,272–311,427–463`, `src/settings.c:507–554,805–824`, `src/gui/templates/settings.c:253–265` | Sliders initialize a track register from the bound value and execute their write path every update. Settings Reset changes values without an unconditional Settings rebuild. An unchanged theme can leave the prior slider register and baked labels active, capable of restoring stale values. | Refresh affected Settings hosts after reset and synchronize inactive slider presentation with external changes. Keep writes tied to authorized interaction where possible. | Change volume, sensitivity and FOV, reset without changing theme, then observe several idle frames and reopen Settings. Check both backing values and visible labels. |
| T15 | Medium | Source — `src/gui/templates/settings.c:124–131`, `src/gui/binding.c:201–215,241–265`, `src/input.c:709–728,1357,1387–1419`, `src/gui/update.c:878–890` | Key capture consumes the first pressed key, including Escape, before ordinary menu cancellation. The UI says only PRESS KEY. Capture clears focus and requests first focus, without restoring the captured row. Accidental remapping and repeated traversal are foreseeable. | Define and display a capture-cancel gesture, preserve an explicit way to bind reserved keys if supported, and restore the originating slot. | Start capture near the end of the second column. Test Escape, replacement, cancellation, duplicate keys and pad Back; verify binding and focus after each path. |
| T19 | Low | Source — `src/gui/templates/template_registry.c:53–77,95–123`, `src/gui/templates/element_template_registry.c:41–72`, `src/gui/gui.c:905–906`, `src/gui/markup.c:790–793` | Registries append until capacity and dispatch the first matching ID. Initializers do not reset counts, and registration does not reject duplicate IDs or null functions. Repeated initialization or registration can consume capacity and obscure ownership. | Define duplicate-registration behavior, validate function pointers and make built-in initialization idempotent. | Initialize twice; register duplicate, null and unknown entries; assert stable counts, deterministic dispatch and bounded failure. |

## 5. Per-template notes

### TitleGX

`src/gui/templates/titlegx.c:58–125,136–181,310–381,912–1135`

- The main menu uses a centered anchored column, a running vertical cursor, density variants and an optional entrance cascade. Reduced-motion handling is present. OPEN GFX and RUN DEMO belong to different variants.
- The eight views are menu, saves, extras, credits, settings, demos, console and help. Embedded Settings restores the TitleGX template identity after construction, preserving later Back routing.
- Engine save slot 1 explicitly opens the renderer showcase; reserved slots are disabled (`titlegx.c:401–426`). Console save slots have separate real load callbacks (`titlegx.c:268–305`). These are intentionally different contracts.
- Console cartridge and video entries have explicit state, including disabled empty and unavailable options (`titlegx.c:594–650`). The EXTRAS grid distinguishes unavailable module tools (`titlegx.c:679–744`).
- The six main-menu rows and footer form an insertion-order navigation sequence. The two-column EXTRAS grid uses the same general focus mechanism; directional movement is not spatial.
- `gX_Widget_OnClick_ComingSoon` remains defined in `src/gui/binding.c:762–768`. No registered template invocation was found. It should not be counted as a visible coming-soon control.
- Main concerns: T3, T12, T17 and T18. Include reduced variants, console saves and unavailable tools in future view-level checks.

### Settings

`src/gui/templates/settings.c:59–296`, `src/gui/binding.c:180–290`

- Main controls cover display, accessibility, audio, theme, controls, keyboard mappings and the Defaults/Apply/Save/Back actions. Basic hides Tool Nav, Tool UI and FOV. Advanced and Expert share the visible native control set in this template.
- Expert's broader engine/editor contract should be documented separately from what this compact panel exposes. `docs/ui_maturity.md:21–32` describes an extensive Expert surface; the template has no Expert-only branch.
- Opening from the title and opening from pause use different canvases. Refresh explicitly handles both hosts. Binding context payloads are copied into element-owned storage.
- The binding page is dense: two columns of up to eleven rows, two slots per action, fixed 11-unit font settings and compact key buttons. Construction order visits both slots of a row before moving down the column.
- Live theme, motion and mixer behavior coexist with Apply and Save (`src/settings.c:805–839`). Their distinct scopes merit concise explanation.
- Main concerns: T2, T3, T6, T9, T14 and T15.

### EscapeMenu

`src/gui/templates/templates.c:247–556`, `src/gui/update.c:740–796`

- The conventional pause menu has Resume, Settings, Back to Title, four mixer sliders and X. The overlay uses a blur shader, dim token, panel token and optional glass treatment. Reduced motion controls the fade.
- The cartridge branch uses a centered console layout with save/load, video mode, PRISM, grain, shell exit and playback controls. It explicitly disables unavailable video effects.
- Empty Load Slot 1 remains actionable and produces an EMPTY OSD response (`src/gui/binding.c:540–545`). That is an explainable interaction, distinct from the inert reserved title slots.
- Resume and pause controls deliberately avoid the legacy Button_Standard scene-switch wiring. The interaction test records this intent in `scripts/gui_interaction_check.py:409–423`.
- Main concerns: T11, T13 and T14. Verify uninterrupted mixer adjustment and repeated console-state refresh with pad navigation.

### GuiTester

`src/gui/templates/guitester.c:27–73,77–180,237–258,293–445`

- This is a diagnostic fixture. Literal colors, fixed demonstrations and deliberately oversized 96 px text have legitimate test purposes.
- It exercises ordinary widgets, custom drawing, textures, models, CSS precedence, text entry, password masking, wrapping and bitmap/SDF comparison.
- Text input uses a persistent buffer and commit callback; the password field has separate internal storage. The observed commitment message is not surfaced by this template.
- Avoid replacing diagnostic colors or enlarging fixture rectangles merely to improve aesthetic scores. Preserve the intentional font exceptions identified in `docs/gui_testing.md:322–325`.
- Main concern: T16. Add positive state witnesses alongside existing visual and checkbox coverage.

### GuiEditor

`src/gui/templates/guieditor.c:57–139,146–244,246–443`

- The native editor selects a target using `GX_GUI_EDITOR_TARGET`, defaulting to canvas 0. It exposes rebuild, element selection, visibility, color cycling, position, size and horizontal scale.
- The selection record checks canvas, slot, `USED`, ID and generation. Slider callbacks store a copied field handle and resolve it against the current target. These are sound ownership patterns for normal data dispatch.
- The editor uses a fixed list and inspector around a central overlay; the wireframe copies the selected rectangle directly. A transformed or differently sized target requires a coordinate-mapping check.
- The color cycle has a single static palette index shared across selections (`guieditor.c:169–180`). The selection and editor canvas are also singleton state. Multiple simultaneous native editor instances should not be assumed supported.
- The title's GUI EDITOR action opens the ImGui runtime editor (`src/gui/binding.c:617–621`, `src/tools/tools.c:571–587`). Its markup, undo and save gate does not establish native inspector correctness.
- Main concerns: T5, T7 and T8.

### ThemLab

`src/gui/templates/themlab.c:41–100,119–150,153–231,233–352`

- The left section is a widget gallery; the right previews blueprint styling, token values, surface chips and a miniature title menu. The blueprint toggle changes shader inputs on rebuild.
- The reset dialog has a meaningful preview-local effect. Its confirmed callback resets gallery state and requests a rebuild.
- The list and tab labels simulate application content. Labels such as `export`, `load game` and `quit` should be visibly situated within a demonstration context.
- The template clears every element description at the end of construction (`themlab.c:341–349`). This suppresses default captions but would also remove future intentional accessibility hints.
- Runtime Theme Lab is paired with the theme editor (`src/tools/tools.c:610–645`). Real close behavior belongs to that owner; the gallery's sample BACK button is a separate issue.
- Main concerns: T4, T9, T13 and T16.

### MaterialsLab and ShaderLab

`src/gui/templates/materialslab.c:35–177`, `src/gui/templates/shaderlab.c:37–190`, `src/gui/templates/lab_common.c:33–68`

- MaterialsLab presents five surface responses; ShaderLab presents six backdrop effects. Both are preview-only, consistent with `docs/editors.md:26`.
- Explicit card positions and fixed shader parameters are appropriate for side-by-side comparison. They share shadow construction and the Back callback.
- Both place their Back control at grid `(3.0, 7.28, 2.0, 0.46)`. Cards and captions use fixed, repeated builder structures. Test caption legibility against rendered card content, particularly translucent and bright effects.
- The Back-only interaction makes callback lifetime and return navigation the most important behavioral checks. The shared teardown differs from the tools lifecycle, which additionally queues the title rebuild (`src/tools/tools.c:166–185`).
- Main concerns: T1, T12 and T18.

### Dialog

`src/gui/templates/templates.c:698–798`, `src/gui/gui.c:241–344`, `src/gui/update.c:1085–1088`

- The modal has two forms: a single acknowledgment or Cancel followed by affirmative action. Cancel is constructed first in the two-button form, supporting conservative first-focus behavior.
- Button callbacks request closure. Pending closure is drained after canvas updates; the callback storage remains alive during dispatch. This directly addresses the previously documented dialog lifetime issue.
- Escape and gamepad East have dedicated cancellation paths (`src/input.c:1402–1405`, `src/gui/update.c:984–990`). Quit confirmation performs the destructive action only through its confirmation callback (`src/gui/binding.c:770–781`).
- Title, body, dimmer and button colors are predominantly literal. The affirmative button is always red in two-button mode, even when the action is non-destructive.
- Main concerns: T9 and T10. Preserve the deferred-close ownership contract in any visual changes.

### Message

`src/gui/templates/templates.c:640–687`, `src/gui/update.c:718–738,813–834`

- Message builds a notification from `toastMessage`, with a fallback string and an X callback. Update consumes a left-button press anywhere before the underlying canvas update and dismisses automatically after the configured interval.
- Visible text replacement requests a rebuild. The presence of X alongside click-anywhere dismissal is redundant for mouse input; X still provides a focusable action.
- A notification should not unexpectedly take navigation away from the underlying interface. Verify focus behavior while a toast appears and disappears over a modal.
- Main concerns: T9 and T10. The earlier stale-visible-toast issue has a refresh mechanism at this HEAD.

### DebugDisplay

`src/gui/templates/templates.c:567–632`, `src/gui/update.c:798–810`

- Four diagnostic rows display FPS, scene, screen dimensions and canvas count. The panel is fixed at `(8,8,280,132)` with separately scaled and shrinkable text.
- The canvas is requested for refresh every visible frame. That keeps statistics current but rebuilds static panel geometry alongside dynamic text. No performance cost was measured.
- On cramped logical canvases the fixed panel can occupy substantial space. Validate readability and whether the passive HUD affects picking beneath it.
- A future optimization should depend on measured cost and retain live values.

### SDFT

`src/gui/templates/templates.c:202–233`

- Three fixed rectangles compare plain fill, `guisurface.frag` and `sdfmag.frag`. The rightmost rectangle ends at x=736; the bottom edge reaches y=436.
- These coordinates define a reproduction fixture. A smaller logical canvas may crop it. Specify the fixture's intended minimum size before interpreting clipping as an engine regression.
- A nonblank screenshot alone cannot distinguish successful shader execution from fallback drawing. A separate region or shader witness would improve diagnostic value.

### Example, Demo, Demo2 and Scene

`src/gui/templates/templates.c:52–112,180–193`

- **Example** retains the legacy macro path and creates eight bottom-row color swatches. Its screen-based division differs from the canvas-based builder.
- **Demo** displays a surface shader and `testing text`; **Demo2** displays two ordinary rectangles. Fixed coordinates and literal colors suit these examples.
- **Scene** intentionally builds no elements. Both capture and layout scripts explicitly recognize this blank contract (`scripts/gui_audit.py:20`, `scripts/gui_layout_check.py:37–40`).
- None requires interactive navigation. Treat placeholder text and colors in these diagnostic examples separately from player-facing copy.
- Main concern: T11 for the legacy coordinate path.

### ViewportGrid

`src/gui/templates/templates.c:118–173`

- The builder computes tile dimensions from the canvas, with an 8-unit margin and 28-unit header. It obtains renderer-owned textures and overlays white labels.
- Tile creation depends on a live `renderer.gfx.data`. A header and background can still be drawn without four live viewport textures. The template does not validate each texture before attaching it.
- The tile formula becomes nonpositive below 24 units of width or 52 units of height. These are arithmetic limits, not observed supported window sizes.
- A meaningful live-scene check should establish four valid textures, four distinct camera views, resize behavior and legible labels over variable content.

### SynthVisKeyboard

`src/gui/templates/synthvis.c:35–63`, `src/scene/synthvis.c:79–89,163–193`

- White and black key placement comes from shared scene geometry. Pressed arrays determine color when the template is built, and the scene queues the keyboard template.
- The native keys are visual elements without widget callbacks or focus stops. Input and sound belong to the scene. The separately documented Synth Lab editor has its own interaction surface (`docs/editors.md:29`).
- Verify held, released and simultaneous keys against the scene arrays. A capture forced over the title cannot establish live note correspondence.
- Consider a non-color pressed-state cue if the visualizer is intended to teach keyboard use.

## 6. Shared builder, registry and input observations

### Element ownership and rebinding

`src/gui/templates/element.c:35–117`, `src/gui/binding.c:73–143`, `src/gui/builder_widgets.c:57–96`

The ordinary element templates establish interaction flags. Widget builders supply data modules, ownership, values and callbacks. `gX_GUI_OnClick_Context` copies bounded payloads into the owning element, and data dispatch obtains that payload at call time (`src/gui/element/data.c:438–449`). This prevents the old global packed-argument pool from aliasing across partial rebuilds.

The legacy Button_Standard additionally creates attributes and data modules targeting `maindata.masterIndex` and `maindata.masterIndexSwitch` (`src/gui/templates/element.c:107–115`, `src/gui/templates/macros/macros_data.h:121–127`). Retain a clear distinction between this legacy behavior and ordinary callback-owned buttons. No direct Button_Standard invocation was identified in the reviewed native canvas builders.

The generic `Widget_Button` writes an integer target state (`src/gui/builder_widgets.c:311–326`). A label cannot establish meaningful behavior by itself. This distinction explains the sample-button findings.

### Geometry and theme

`src/gui/builder.c:96–115,167–208`

The standard builder uses fractional eighths of the canvas box, falling back to screen dimensions when the box is unavailable. `RectGrid` supports container-relative, fill and negative-edge positioning. Ordinary absolute `Rect` values remain in logical canvas coordinates.

Most templates use manually authored grid positions. This makes their geometry predictable but does not provide automatic breakpoint reflow. Text sizes, margins, shader parameters and fixed fixtures need independent checks. Tool UI scaling and native canvas dimensions are separate inputs; `gates.toml:257–263` explicitly qualifies the 175% layout gate as a tool-scale pass.

Theme coverage is strongest in title, pause and shared widgets. Fixed diagnostic colors are purposeful. Interactive binding rows, notifications and modal actions warrant more attention than fixture swatches.

### Focus and modal safety

`src/gui/update.c:466–481,878–890,946–1058`, `src/gui/element/element.c:377–390`

Focus traversal counts admitted candidates across active canvases in canvas/element order. Keyboard activation checks eligibility, edit lock and transition state. Hover, focusability and clickability are separate flags.

This supports straightforward vertical menus. Dense two-column pages and simulated menus need a deliberate insertion order. A focusable preview with no observable action is materially different from a passive decorative sample.

Existing deferred dialog closure is a good ownership precedent. The lab callback still violates that principle. Keyboard adjustment of dynamic slider destinations is a second, independent lifetime concern.

### Registries and macros

The template and element registries are separate. The canvas template enum, registration table and audit discovery mechanism must remain consistent. `scripts/gui_audit.py:29–35` and `scripts/gui_layout_check.py:69–75` discover template names from the enum rather than enumerating the runtime registration table.

The macro headers retain broad module declarations, resource pointers, attribute/data wiring and initialization helpers (`src/gui/templates/macros.h:35–46,53–167`). Their remaining native uses are concentrated in Example and Button_Standard. No evidence here warrants removing the macro family wholesale.

## 7. Coverage and remaining evidence gaps

| Existing evidence surface | What the source establishes | Remaining question |
|---|---|---|
| `scripts/gui_audit.py:20–48,116–138` | Enum-derived capture selection, expected-transparent Scene and quick subset | Does each populated template render its intended content, rather than only a distinguishable background? |
| `scripts/gui_layout_check.py:34–40,69–96,152–155,257` | Forced template identity, minimum row and geometry checks | Are binding capture, long modal strings, subviews, transformed targets and narrow docks covered? |
| `scripts/gui_interaction_check.py:261–274,297–405,409–455,479–579,596–604` | Title routes, quit cancellation, pause Resume, renderer-direct modal blocking, GuiTester controls and Settings toggle | Missing positive witnesses for binding scope, reset isolation, native inspector adjustment and gallery teardown |
| `scripts/title_flow_check.py:42–73` | Scripted menu navigation and return views | Variant-specific routes, unavailable cards and precise return focus |
| `src/main_tests.c:1082–1089,4540–4558,4769–4852,6068–6154` | Binding capture, title Back, real dialog dispatch and editor field generation contracts | Does keyboard slider dispatch use the checked field resolution? Does a captured key alter native navigation? |
| `docs/gui_testing.md:376–409,419–455` | Documented depth/glass, pause blur, effect contrast and transparent-template contracts | Long text and interactive-state contrast on notification, binding and dialog surfaces |
| `docs/editors.md:390–425`, `scripts/editor_system_check.py:374` | Paired Theme Lab editor lifecycle and title return intent | MaterialsLab and ShaderLab's independent native Back callbacks require their own exercise |
| `gates.toml:237–273,412–420,491–513` | Separation of quick, matrix, interaction, theme, layout and tool-scale checks | Explicit native canvas-size and active-host variants for the affected templates |

The December audit recorded weaknesses in earlier layout evidence and renderer-direct modal presentation. This HEAD contains follow-up mechanisms, including template-row validation and renderer-direct dialog handling (`scripts/gui_layout_check.py:152–155`, `src/gui/gui.c:1966`, `scripts/gui_interaction_check.py:430–455`). Those earlier findings should not be carried forward as unchanged failures.

### Suggested evidence for owner triage

1. **Callback lifetime:** real MaterialsLab and ShaderLab Back dispatch, plus invalidated native editor slider adjustment.
2. **Settings integrity:** keyboard-only reset isolation, native action remapping, capture cancellation, save failure and reset-versus-slider synchronization.
3. **Input parity:** keyboard and pad traversal through the same slider, list, gallery and modal sequences.
4. **Readability:** long binding names, long notification/dialog content, approved theme presets and independently varied native canvas dimensions.
5. **Fixture meaning:** commit/button witnesses in GuiTester, four live ViewportGrid textures and pressed/released SynthVis keys.

These are proposed checks for review. They do not alter the existing gate matrix.

## 8. Open questions and assumptions

- **Binding scope:** Are Confirm, Cancel and Menu intended to control native frontend navigation, scene actions only, or both? Current labels do not establish that distinction.
- **Reset policy:** Should keyboard-page Defaults reset only bindings? The current action reaches the global settings reset.
- **Native editor support:** Is GUIEDITOR a supported interactive inspector or a retained development fixture? Its scope affects the priority of paging and synchronization work; stale-destination safety remains relevant in either case.
- **Gallery intent:** Are simulated buttons supposed to demonstrate focus and activation? If so, preview-specific feedback would clarify their purpose without creating a real data path.
- **Minimum logical dimensions:** Which canvas sizes must fixed diagnostic fixtures support? Tool-scale-only evidence cannot answer this.
- **Theme contract:** Which surface/token pairs are guaranteed for dynamic text, disabled controls and translucent backgrounds? Rendered contrast must be measured before asserting compliance.
- **Registry lifecycle:** Is repeated initialization supported in production, or only possible through tests and reload tooling? T19 is a defensive maintenance proposal.
- **Runtime confirmation:** T1 and T5 are source-derived lifetime hazards. The review did not execute either path or establish that a crash occurs on a particular build.

## 9. Boundary

GX-I305 is a **read-only report for owner triage**. No implementation, repository edits, defaults, presets, quality policy, gate matrix, plans, receipts, Lean budgets, proofs or certificates were changed. No runtime or screenshot evidence was generated.

All proposed changes and verification slices require owner review and authorization.
