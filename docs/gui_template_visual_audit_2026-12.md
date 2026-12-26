# gX native GUI template visual audit — 2026-12-25

<!-- [ai: idea=GX-I306, model=openai/gpt-6.3-astra, date=2026-12-25] Read-only aesthetic review of native GUI template captures for owner triage. -->

**Status:** Read-only visual review; draft for owner triage. A2 remediation on stacked branch `fix/gui-themlab-clarity` (GX-I309, pending publish): ThemLab tab content uses the sunken surface/text pair, numeric readouts sit on a quiet sunken panel with paired text, progress percentages use a stable dark overlay plate, and swatch/hero labels choose readable dark/light ink while surface chips use their paired a11y text tokens. A1 remediation on stacked branch `fix/gui-editor-list` (GX-I310, pending publish): GuiEditor gives the toolbar title and row text consistent insets and vertical centering, shows live index/name/kind rows with a dimensions fallback for unnamed decorative elements, and pages through the live list with readable pager controls. A3 remediation on stacked branch `fix/gui-viewport-fixtures` (GX-I311, pending publish): ViewportGrid places VIEW 1-4 camera identifiers on compact dark backplates with consistent tile insets, renders unavailable tiles as explicit dark "renderer preview unavailable" identities instead of blank white rectangles, and preserves the live texture path when textures are loaded. A7/A13 remediation on stacked branch `fix/gui-overlay-composition` (GX-I312, pending publish): Message uses a compact content-sized sunken notification panel with reserved close column and bounded wrapped copy over an opaque surface; Dialog uses wrapped title/body text with deliberate spacing and auto-shrunk action labels inside bounded buttons, keeping the question readable before the actions. A4, A5 and A10 partial remediation on stacked branch `fix/gui-typography-tokens` (GX-I317, pending publish): sliders use shared control-label scale on a paired sunken surface, EscapeMenu actions fit with side padding at a smaller action scale, the heading is optically centered, close glyphs share overlay body scale/centering with Message, and the keyboard hint uses caption scale; A6 shared slider rail/fill/thumb and the Settings card/header/binding refresh landed on stacked branch `feature/gui-settings-refresh` (GX-I324, pending publish): sliders draw a persistent muted rail, accent fill and outlined thumb; Settings groups controls into Display/Audio/UI Theme and Accessibility/Controls cards with an accent header, right-aligned level selector, override-effective subtitle, Basic Advanced-options card, gold Save primary and one grouped Keyboard Bindings card; template audit polish on stacked branch `fix/gui-audit-polish` (GX-I327, pending publish) reverses the `gX_Circle_Draw` fan winding so ordinary 2D circles and the ThemLab spinner render, centers the ThemLab hero label, shows three ThemLab list rows, aligns ShaderLab's lower row to the centered 0.80/3.00/5.20 columns, and vertically centers regular and console EscapeMenu hints. A8, A11, A12 and A14 remediation on stacked branch `fix/gui-visual-polish` (GX-I318, pending publish): MaterialsLab and ShaderLab cards put their name/cue on a stable sunken caption strip below each sample, both galleries center their three-card row and align header/footer edges to the shared grid, the TitleGX footer hint is centered vertically with a clear gap before utility links and `spacing=1`, its small version line drops the offset shadow, and DebugDisplay separates aligned label/value columns with overlay/sunken surface and text tokens. A9 remediation on stacked branch `fix/gui-spacing-rhythm` (GX-I319, pending publish): Settings uses a symmetric 0.8-7.2 content grid, aligns the level row, action row, binding rows and footer to that grid with equal gaps and even section spacing, and centers the version line against Back; ThemLab centers its header, aligns left controls to 0.15-4.55 with equal gaps, moves the text input beside the checkbox/toggle, widens the stepper to its 2.2 minimum so its increment button no longer meets the progress bar, and aligns right preview controls to the 5.2-7.7 inner grid. <!-- [ai: idea=GX-I309, reason="record A2 contrast remediation on branch"] --> <!-- [ai: idea=GX-I310, reason="record A1 editor list remediation on branch"] --> <!-- [ai: idea=GX-I311, reason="record A3 viewport grid labels remediation on branch"] --> <!-- [ai: idea=GX-I312, reason="record A7/A13 overlay composition remediation on branch"] --> <!-- [ai: idea=GX-I317, reason="record A4/A5/partial A6/A10 typography remediation on branch"] --> <!-- [ai: idea=GX-I318, reason="record A8/A11/A12/A14 visual polish remediation on branch"] --> <!-- [ai: idea=GX-I319, reason="record A9 spacing rhythm remediation on branch"] --> <!-- [ai: idea=GX-I324, reason="record A6 slider and Settings refresh remediation on branch"] --> <!-- [ai: idea=GX-I327, reason="record R1 spinner winding and template audit polish remediation on branch"] --> Current-state audit R7/R10 polish on stacked branch `fix/gui-current-audit-polish` (GX-I329, pending publish): GuiEditor sidebars use opaque paired `surfaceSunken` surfaces so title controls no longer bleed through, and TitleGX view ids, navigation helper and extras tool callbacks share metadata. <!-- [ai: idea=GX-I329, reason="record R7 sidebar opacity and R10 title metadata remediation on branch"] --> Current-state audit R5 polish on stacked branch `fix/gui-message-layout` (GX-I330, pending publish): Message anchors a compact toast at the top over a subtle backdrop dim and sizes its height from actual wrapped-line analysis with explicit newline coverage. <!-- [ai: idea=GX-I330, reason="record R5 Message anchoring/dim and actual-line height remediation on branch"] --> Current-state audit R6/T12 polish on stacked branch `fix/gui-lab-ownership` (GX-I331, pending publish): tools gallery closure routes through the validated MaterialsLab/ShaderLab/ThemeLab owner and gallery close restores focus to the originating EXTRAS card after the title rebuild. <!-- [ai: idea=GX-I331, reason="record R6/T12 gallery ownership and EXTRAS focus restore remediation on branch"] -->

**Revision:** `d515c9d9` — `feature/gui-template-visual-audit`, stacked on GX-I305/GX-I304.

**Reviewer:** GPT-6.3 Astra.

**Evidence:** 18/18 native GUI template matrix rows passed; all 18 individual captures and the title baseline visually inspected.

## 1. Verdict

gX has a recognizable visual identity: a purple starfield, an RGB-separated pixel wordmark, widely spaced bitmap lettering, dark indigo surfaces and restrained bevels. The title screen communicates that identity particularly well. The material and shader galleries demonstrate that the same vocabulary can support attractive technical presentations.

The largest opportunity is **readability and hierarchy on dense surfaces**. Settings gives numeric values considerably more visual weight than the sections they belong to. EscapeMenu pushes its longest action against the button edges. GuiEditor and ThemLab contain important labels that are difficult to distinguish from their surroundings. Several surfaces use the same outlined rectangle for headings, instructions, values and actions.

**Strongest templates:** TitleGX for identity and composition; MaterialsLab for presenting surface differences; Dialog for foreground separation and a clear primary action.

**Weakest presented surfaces:** GuiEditor for list readability and alignment; Settings for competing typographic scales and control density; ThemLab for inconsistent foreground contrast. ViewportGrid has the largest evidence gap: its captured tiles are entirely white.

Diagnostic fixtures are assessed separately. Their saturated colors, deliberate overlap and minimal composition serve legitimate purposes.

| Severity | Findings | Meaning in this review |
|---|---:|---|
| High | 3 | Important information or visual distinctions are substantially obscured in the captured state. |
| Medium | 7 | A visible hierarchy, readability, spacing or presentation problem affects a significant region. |
| Low | 4 | Contained polish opportunity or diagnostic presentation improvement. |
| **Total** | **14** | Visual findings only; independent of GX-I305 severity counts. |

A matrix pass establishes the documented capture expectation. It does not establish aesthetic quality, accessibility conformance or interaction quality.

## 2. Scope, evidence and method

### Screenshot evidence

The following existing artifacts were inspected read-only:

- `/tmp/opencode/gx306_visual_review/gui_contact_sheet.png`
- `/tmp/opencode/gx306_visual_review/visual_review.json`
- `/tmp/opencode/gx306_matrix/run-aa0esb1o/gui_matrix.md`
- `baseline.png` and all 18 template PNGs in that matrix directory.

The contact sheet provided the cross-template comparison. Individual PNGs supplied the evidence for alignment, copy, glyphs, color relationships and surface detail. The review manifest is advisory and its cards were marked `UNREVIEWED`; this report does not assign or modify manifest grades.

The matrix records 17 rendered-and-identity passes and one expected-blank pass for Scene. Its RGB delta is a rendering witness. It is not a text contrast measurement.

### Source evidence

The review also considered:

- `src/gui/templates/` — template composition, labels, fixed geometry and intended fixture roles.
- `resources/style/theme.json` and `src/gui/style.c` — base colors, typography, accessibility pairs, shadows and outlines.
- [GUI visual backlog](gui_visual_backlog.md) — existing effects, contrast constraints and previous adoption decisions.
- [UI maturity levels](ui_maturity.md) — expected distinction between Basic, Advanced and Expert presentation.
- [GUI testing](gui_testing.md) — capture expectations and existing visual coverage.
- [GX-I305 native GUI template audit](gui_template_audit_2026-12.md) — functional findings and source ownership.

**Screenshot** below means visible in the supplied images. **Source** identifies a source-derived observation or qualification. Recommendations are design proposals for owner consideration.

### Limitations

The supplied evidence represents the default 1024×768 presentation, a single captured theme and one time phase per template. Many diagnostic templates are composed over the title baseline. That backdrop can exaggerate interference compared with their normal scene.

No additional captures, builds, tests, gates or display sessions were run. There were no contrast measurements, interaction trials or runtime motion observations. The review cannot establish animation timing, responsiveness, focus traversal, live shader execution or accessibility compliance.

## 3. Visual inventory

| Template | Purpose / impression | Hierarchy and layout | Typography | Color and theme | Strength | Primary issue → visual direction |
|---|---|---|---|---|---|---|
| TitleGX | Engine front door; retro arcade identity | Centered mark, six actions, footer | Spaced bitmap capitals | Purple, RGB, gold, plum | Memorable and orderly | Small, crowded footer → separate instructions and utility actions |
| Settings | Player configuration | Two columns with stacked sections and bottom actions | Small labels beside oversized values | Indigo, steel blue, cyan | Clear section rules | Values overpower navigation → establish a consistent control scale |
| EscapeMenu | Pause and quick audio | Centered action stack above four audio rows | Large display capitals | Dark glass, white, blue | Foreground reads immediately | Long text nearly touches frame → restore inner padding |
| GuiTester | Widget and rendering stress fixture | Dense overlapping specimens | Deliberately varied sizes | Primary colors and gradients | Wide diagnostic variety | Some specimens obscure others → identify intentional intersections |
| GuiEditor | Native canvas inspection | Toolbar, list, target, inspector | Tiny edge-aligned labels | Dark purple and gray outlines | Familiar three-region structure | Repeated indistinct rows → improve row text placement and hierarchy |
| ThemLab | Theme and widget preview | Gallery left, blueprint preview right | Many unrelated sizes | Indigo, cyan, green, olive, red | Broad visual vocabulary | Poor foreground separation in samples → use appropriate on-surface colors |
| MaterialsLab | Material comparison | Three upper and two lower cards | Small centered captions | Blue, violet, teal, silver | Surface differences read well | Uneven horizontal balance → center shared card grid |
| ShaderLab | Backdrop effects comparison | Six cards in two rows | White labels over detailed samples | Cyan checks, green and blue | Strong comparative format | Captions compete with patterns → protect text bands |
| Dialog | Confirmation | Dim backdrop, framed panel, primary action | Clear heading; small question | Dark violet and muted blue | Strong modal separation | Excess space around short copy → tighten vertical composition |
| Message | Toast / notification | Large centered translucent rectangle | One small line and an X | Near-black purple, cyan edge | Recognizable dismissal affordance | Empty area and underlying menu compete → size to message content |
| DebugDisplay | Compact telemetry | Small upper-left panel | Uniform small capitals | White and muted lavender | Low obstruction | Weak label/value distinction → align values |
| SDFT | Surface comparison fixture | Three descending rectangles | No specimen labels | Red, blue, magenta | Easy region identification | Technique identity requires source → pair with external legend |
| Example | Legacy color swatches | Eight bottom cells | Underlying footer visible | Saturated palette | Clear color sequence | Footer contaminates samples → provide isolated comparison context |
| Demo | Surface and text sample | Red upper rectangle | Black text at upper edge | Saturated red | Simple reproduction | Text begins at border → clarify whether edge placement is intentional |
| Demo2 | Primitive geometry example | Two separated left-side shapes | None | Blue and green | Easy to inspect | No significant aesthetic issue for fixture purpose |
| Scene | Transparent canvas contract | No added composition | Inherited baseline | Inherited baseline | Expected transparency | Preserve unchanged |
| ViewportGrid | Four-camera display | Even 2×2 tiles and header | Small header; tile labels indistinguishable | White fields and dark gutters | Clear geometry | No visible camera identity → protect labels and review populated views |
| SynthVisKeyboard | Musical visualization | Full-width lower keyboard | No visible key labels | Pale keys and charcoal accidentals | Immediately recognizable silhouette | Active-state presentation unverified → inspect in actual scene |

## 4. Prioritized findings

| ID | Severity | Evidence | Visual mechanism and impact | Concrete aesthetic change | Visual verification idea |
|---|---|---|---|---|---|
| A1 | **High** | Screenshot — `guieditor.png`; Source — `guieditor.c:255–324` | The left rail shows fourteen nearly identical `UNKNOWN` rows. Small text sits against the top and left outlines, while most of each row is empty. The toolbar title also begins at the window edge. Scanning the list is difficult. | Inset and vertically center row text; separate index, name and type visually; give the toolbar a consistent left inset. Coordinate meaningful row content with GX-I305 T7. | Compare populated, mixed-type and empty selections at native resolution. Distinct names and indices should remain easy to scan without touching the rules. |
| A2 | **High** | Screenshot — `themlab.png`; Source — `themlab.c:162–225,282–326` | The dark text in the `[TOKENS CONTENT]` panel nearly disappears against charcoal. The lattice readout is subdued against the grid; the green progress bar's light percentage is difficult to read. A theme demonstration should make these distinctions especially clear. | Pair each foreground with its actual surface; give progress text a stable contrasting treatment across filled and unfilled regions. Put numeric token readouts on a quiet background. | Review every gallery state over dark, light and patterned regions, especially 0%, partial and full progress. |
| A3 | **High** | Screenshot — `viewportgrid.png`; Source — `templates.c:134–173` | Four white rectangles occupy almost the entire screen. The header and gutters survive, but the captured image provides no visible per-camera identity. Source specifies white tile labels directly over the textures. | Place camera identifiers on compact dark backplates with consistent insets. Give an unavailable-view presentation a visually explicit identity if that state is intended. | Compare white, dark and detailed camera imagery. All four identifiers should remain legible. Confirm the capture context separately before attributing the white tiles to rendering. |
| A4 | Medium | Screenshot — `settings.png`; Source — `settings.c:176–290`, `docs/ui_maturity.md` | `VOLUME: 1.000`, `TOOL UI: 1.250`, `SENS: 3.000` and `FOV: 90.000` dominate the page. Section titles, maturity choices and actions are substantially smaller. Basic reads like a numerical inspector. | Use a shared control-label size, distinguish value from label, and present user-appropriate precision and units. Keep the larger display treatment for the page heading or selected value. | Compare Basic with representative Advanced and Expert pages. The section, control and value hierarchy should be evident before reading individual numbers. |
| A5 | Medium | Screenshot — `escapemenu.png`; Source — `templates.c:389–491` | `BACK TO TITLE` almost spans its complete button. `PAUSE` begins at the left outline of its smaller framed box, and the X is very small relative to nearby lettering. The action stack feels oversized next to the audio group. | Set the action font against the longest label with equal minimum side padding. Center the heading optically and give close glyphs a common size and baseline. | Compare the longest action, shortest action, title and X at default and enlarged presentation. Check both edges of each label. |
| A6 | Medium | Screenshot — `settings.png`, `escapemenu.png`, `themlab.png` | Large solid blue numeric strips resemble readouts. At full values there is little visible evidence of a track or adjustment point. Buttons, toggles and sliders share much of their silhouette. | Give adjustable ranges a persistent rail, boundary marker or thumb. Preserve a clear value label and distinguish toggle state from range position. | Compare minimum, midpoint and maximum settings in grayscale and color. The kind of control should remain identifiable in each state. |
| A7 | Medium | Screenshot — `message.png`; Source — `templates.c:646–683` | The short `MESSAGE` occupies a small corner of a roughly 640×288 panel. The title logo and three menu actions remain visible through the otherwise empty body. The result resembles an unfilled dialog. | Use a compact notification composition for short text, with a reserved close column and a bounded multiline expansion. Increase local opacity behind copy where needed. | Compare one-line and multiline notifications over a title and a busy scene. Inspect panel occupancy, background interference and X clearance. See GX-I305 T10 for geometry. |
| A8 | Medium | Screenshot — `shaderlab.png`, `materialslab.png` | Fine white captions run directly across bright checker cells, highlights and posterized edges. `FROST`, `GLASS` and their descriptions lose continuity over the lighter samples. | Provide a narrow stable caption strip or local dark scrim. Leave most of each sample unobstructed. Reuse the treatment in both galleries. | Inspect each caption over the brightest and most detailed sample regions, including other effect phases if available. |
| A9 | Medium | Screenshot — `settings.png`, `themlab.png` | Some groups have generous blank intervals while adjacent controls nearly share borders. Settings' bottom action row has uneven outer margins; ThemLab's stepper, progress meter and text field compete within a single band. | Establish common panel insets, equal inter-control gaps and a larger inter-section gap. Align the bottom action group to the content columns. | Overlay alignment guides on both captures. Check the rightmost controls, footer and the narrowest gaps at each supported scale. |
| A10 | Medium | Screenshot — `escapemenu.png`, `dialog.png`, `message.png`, `settings.png` | Framed headings and instructions such as `PAUSE` and `ESC TO CLOSE` share much of the visual treatment of actions. The close glyphs in Message and EscapeMenu differ markedly in scale and placement. | Define distinct treatments for headings, keyboard hints, dismiss buttons and primary actions. Use one close-glyph box and optical center across overlays. | Compare all overlays side by side, including their resting and focused appearances when available. Ask reviewers to identify actionable regions from appearance alone. |
| A11 | Low | Screenshot — `titlegx.png` | The footer's tracked instruction line runs close to `HELP`, and its baseline differs from the adjacent utility buttons. The version line's offset shadow is conspicuous at small size. | Separate instruction and utility groups, align their visual centers and reconsider the small-text shadow offset against the glyph size. | Inspect the footer and wordmark caption at native size and reduced display size. Preserve the title's existing overall silhouette. |
| A12 | Low | Screenshot — `materialslab.png`, `shaderlab.png` | Both three-card upper rows leave appreciably more space to the right than to the left. The centered footer and MaterialsLab lower pair emphasize the offset. | Center the three-column group as a unit or consistently align the heading, description and cards to one shared edge. | Compare outer gutters and centerlines across both galleries, including the final two-card row. |
| A13 | Low | Screenshot — `dialog.png`; Source — `templates.c:717–793` | The small question sits immediately under the divider, followed by a large void before `OK`. The action visually outweighs the wording of the decision. | Give the question a clearer body-text size and intentional spacing above and below. Retain the strong dimmed backdrop. | Compare short and wrapped prompts with one- and two-action compositions. Check that the question remains the first content read after the heading. |
| A14 | Low | Screenshot — `debugdisplay.png` | Upper-left telemetry is compact, but labels and values form a single uniformly tracked string; value starts vary by row. | Align values to a shared column and use a modest foreground distinction between labels and data. Maintain the small footprint. | Compare short and long scene names and representative multi-digit counters against varied backgrounds. |

## 5. Cross-template visual system

### Theme tokens and contrast

The existing palette is capable of supporting a coherent interface. The title's gold emphasis, dark secondary buttons and plum exit action form a particularly useful reference for semantic hierarchy.

**Source:** `resources/style/theme.json` defines core text, button and focus colors alongside the more specialized style families. `src/gui/style.c:647–667` checks five accessibility surface/text pairs and the focus ring against the canvas. These checks cover named pairings. Actual compositions also include gradients, translucent panels, patterned backgrounds and locally selected colors.

**Screenshot:** ThemLab's token panel and progress text, ShaderLab's light checks and ViewportGrid's white fields illustrate the difference between selecting a foreground token and ensuring that it remains readable over the resulting pixels.

Use the existing on-surface pairs wherever applicable. For variable imagery, reserve a predictable text background. Preserve independent evidence for special effects as described in [GUI visual backlog](gui_visual_backlog.md). No captured contrast ratio or WCAG pass/fail is claimed here.

### Typography and copy

The bitmap face is a major part of gX's identity. It works best in short, centered actions with sufficient horizontal space. Its strong tracking and angular glyphs become harder to scan in dense numeric values and long technical captions.

A small set of explicit visual roles would address most of the observed variation:

| Role | Suggested visual character |
|---|---|
| Page / modal heading | Distinct size and clear surrounding space |
| Section heading | Consistent secondary weight, aligned with its controls |
| Action | Short copy, optically centered, guaranteed inner padding |
| Control label and value | Shared baseline; value distinguishable without dominating the section |
| Caption / technical readout | Compact spacing, protected background and sufficient glyph size |
| Shortcut / help hint | Visually subordinate, clearly differentiated from a button |

Keep precision meaningful to the audience. Basic Settings should communicate outcomes; technical precision can remain available where it supports the Advanced and Expert contracts.

### Spacing and grid rhythm

TitleGX demonstrates a reliable rhythm: one central axis, repeated action widths and predictable gaps. Carry that discipline into Settings, editor rows and the galleries.

Priorities are common inner insets, consistent vertical text alignment, a visible difference between row spacing and section spacing, and margins calculated for the complete group. Avoid reducing glyph size solely to fit an overfilled row.

### Depth, glass and shadows

The understated gradients on TitleGX help distinguish actions from the starfield. Dialog's darkened surrounding area provides the cleanest foreground separation in the capture set.

EscapeMenu's blurred backdrop creates depth, though the underlying footer remains visually busy. Message leaves considerably more underlying content recognizable inside its panel. MaterialsLab uses shadows and highlight bands effectively to distinguish surface responses; those effects deserve room away from small captions.

The [visual backlog](gui_visual_backlog.md) records shipped gradient, text-shadow, glass and cursor-light work, including previous title glass experiments. Preserve those decisions unless new evidence supports revisiting them. The immediate opportunity is to regulate how effects interact with text and panel boundaries.

### Accessibility and scale

The smallest metadata, toolbar labels and technical captions warrant review at reduced output sizes. Large tracked actions warrant separate review under enlargement. Both failure directions are plausible; only the default captures were inspected.

Where selection or state relies on color, retain a second cue such as a marker, outline, label or position. Settings already demonstrates this principle with parenthesized selection markers and `ON`/`OFF` copy, although the markers are visually small.

### Identity and consistency

Two related visual modes are already present:

- **Player-facing:** purple atmosphere, gold emphasis, dark actions and expressive pixel lettering.
- **Tool-facing:** indigo work surfaces, cyan accents, section rules and denser information.

Both can remain distinct. Shared typography roles, close controls, focus treatment, navigation hierarchy and spacing would make transitions between them feel deliberate. Diagnostic fixtures should retain the colors and geometry required by their reproduction contracts.

## 6. Per-template notes

### TitleGX

The strongest complete composition. The RGB mark has generous space above the centered menu; the warm `OPEN GFX` button creates an immediate starting point. `QUIT` is differentiated subtly. Preserve this hierarchy. The version shadow and footer spacing are the most useful polish targets (A11).

The still provides no evidence about the motion of the stars, logo or menu transitions.

### Settings

The dark interior panel and thin section rules provide a sound structure. The greatest imbalance is between small navigation text and very large numerical strips. The lower-right controls appear tightly stacked while the middle-right area is comparatively empty. Address A4, A6 and A9 together.

GX-I305 T2, T3, T6, T9 and T14 cover separate functional and control concerns. Those findings should remain independently tracked.

### EscapeMenu

The dimmed glass backdrop distinguishes pause from the underlying title. The three actions are immediately recognizable, but `BACK TO TITLE` leaves almost no horizontal breathing room. The four identically filled audio rows resemble a compact table of readings. The boxed instruction at the bottom competes with the action stack (A5, A6, A10).

### GuiTester

The saturated blocks, gradients, oversized text and overlapping controls are useful stress material. The right edge cuts through large letter specimens, and lower specimens intersect other content. Preserve any intentional overflow and clipping cases.

For diagnosis, distinguish intentional intersections from accidental obstruction through a specimen map or accompanying reference. A visually tidy redesign would sacrifice useful stress conditions.

### GuiEditor

The central target remains recognizable between the two rails. The left list is the chief visual weakness: tiny top-aligned labels, repeated `UNKNOWN` copy and heavy surrounding outlines. The right-side `NO SELECTION` indication is subdued in a large empty area.

Improve text position and row hierarchy before adding further decoration. The functional availability of rows and selections belongs to GX-I305 T5, T7 and T8.

### ThemLab

The split between a widget gallery and blueprint preview is a good organizing idea. The right-side miniature menu demonstrates how a limited palette can unify a group of actions. On the left, the dark tab-content text and pale progress percentage weaken the credibility of the theme preview.

The bright magenta checker is visually conspicuous. Treat it as a specimen until the intended resource appearance is established. The screenshot alone cannot distinguish a deliberate checker from a fallback. See A2 and A9; GX-I305 T4 separately covers Apply semantics.

### MaterialsLab

The flat blue, grainy chalk, glossy plastic, teal glass and brushed metal surfaces are easy to compare. The two-row composition and subdued background give the samples priority. The top row's horizontal offset and close-fitting technical captions are the main polish opportunities (A8, A12).

This is a good reference for future technical galleries.

### ShaderLab

The repeated checker pattern and more varied lower row make the effects visibly distinguishable. Several caption strokes blend into the samples. A stable caption region would preserve the visual experiment while making its name and explanation easier to read (A8).

The still cannot establish distortion motion, sampling correctness or the behavior of different time phases.

### Dialog

The dark scrim, framed panel and blue primary action establish a clear foreground. `CONFIRM` is correctly separated from the body by a rule. The small default prompt and large empty center leave the bottom action disproportionately prominent (A13).

The generic prompt is a captured fallback. No conclusion about production confirmation wording follows from it.

### Message

The cyan upper and left accents provide a recognizable notification detail. The short message leaves a large transparent body through which the underlying title menu remains recognizable. A compact, content-sized presentation would distinguish it more clearly from Dialog (A7). Reserve a consistent region for the X (A10).

### DebugDisplay

The upper-left panel is appropriately restrained and leaves the title composition largely unobstructed. The small telemetry rows could be scanned more easily with aligned values (A14). The displayed `FPS 0` is a captured value; this review draws no performance conclusion.

### SDFT

The three red, blue and magenta regions are easy to locate. Their diagonal arrangement overlaps different parts of the title background. Source identifies the plain and shader-backed specimens (`templates.c:202–233`).

Preserve exact geometry where it is part of the reproduction. An external region legend would help reviewers interpret the differences without changing the pixels under test.

### Example

Eight colored swatches form a legible bottom-row sequence. The underlying title instructions and utility buttons remain visible across the swatches. This is useful evidence of compositing, though it complicates isolated color comparison.

Keep the legacy example's primary purpose. Use a neutral comparison context when assessing the swatches themselves.

### Demo

The red sample and black `TESTING TEXT` are immediately visible. The text begins very close to the upper-left frame. Confirm whether this edge relationship is an intentional text-origin demonstration before changing it.

Literal primary colors and placeholder copy are appropriate to this fixture.

### Demo2

A blue rectangle and smaller green square are separated clearly along the left side. Their geometry and color are easy to inspect. No additional visual treatment is warranted for a primitive example.

### Scene

The individual capture matches the title baseline visually. The matrix reports an expected-blank pass with zero RGB delta. This is the intended transparent canvas contract described in [GUI testing](gui_testing.md). Preserve it.

### ViewportGrid

The header and even dark gutters produce an effective four-way skeleton. All four tile interiors appear white; individual camera labels cannot be distinguished. The grid's intended visual purpose therefore remains unverified in this evidence (A3).

Source shows renderer-owned textures and white overlay labels. A populated scene is needed to evaluate actual camera composition, texture appearance and label visibility.

### SynthVisKeyboard

The full-width pale keyboard and dark accidentals produce a strong, recognizable silhouette. Thin purple separations connect it to the captured backdrop. The keyboard covers the title footer because of the matrix composition.

Review active notes, simultaneous notes and the surrounding scene separately. The still cannot establish pressed-state clarity, note timing or audio correspondence.

## 7. Coverage gaps and open questions

The following evidence would help owner triage; these are review suggestions only.

| Missing evidence | Question it would answer |
|---|---|
| Default, high-contrast, color-safe and Aero presentations | Do foreground choices and hierarchy survive palette changes? |
| Smaller and larger outputs, wide aspect ratios and UI-scale extremes | Which labels, rows and margins remain readable? |
| Hover, keyboard focus, controller focus, disabled and pressed states | Can users distinguish default emphasis, selection and actionable controls? |
| Slider minimum, middle and maximum states | Does the range remain identifiable at its endpoints? |
| Short and long notifications, populated inspectors and realistic confirmation prompts | Does content receive appropriate space without obscuring adjacent controls? |
| Settings Advanced, Expert and binding pages | Does the maturity ladder have a coherent visual hierarchy? |
| Live four-camera imagery and active SynthVis notes | How well do overlay labels and state cues survive real scene content? |
| Motion sequences with ordinary and reduced-motion preferences | Are transitions, blur changes and moving effects comfortable and easy to follow? |
| Representative text-band and composited-background contrast evidence | Which apparent readability risks require token or surface changes? |

### Assumptions for owner confirmation

- The title's pixel typography and RGB-separated mark are intentional parts of the engine identity.
- Diagnostic fixtures may deliberately overlap, crop or expose primitive colors.
- The captured title underlay is a matrix composition aid and may differ from normal use.
- The white ViewportGrid tiles, `UNKNOWN` editor labels and checker specimen warrant contextual confirmation before assigning a rendering or resource cause.
- Existing effects and prior adoption decisions remain in force unless the owner explicitly revisits them.

### Suggested triage order

1. **A1–A3:** restore visibility of essential editor, theme-preview and camera information.
2. **A4–A6:** establish a consistent control scale, text fit and range affordance.
3. **A7–A10:** improve overlay composition, caption protection and shared spacing.
4. **A11–A14:** refine the title footer, gallery balance, dialog composition and telemetry.

## 8. Boundary

GX-I306 is a **read-only aesthetic and visual report for owner triage**. It complements the [GX-I305 functional audit](gui_template_audit_2026-12.md). Its findings do not establish new functional defects, measured accessibility failures or runtime performance regressions.

No repository files or scratch artifacts were created, edited, renamed or deleted during this review. No implementation, default, theme, preset, quality-policy, gate-matrix, plan, receipt, Lean or certificate changes were made. No captures were regenerated and no builds, tests, gates or display sessions were launched.
