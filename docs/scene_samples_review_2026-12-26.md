# Scene sample review — 2026-12-26 (GPT-6.3 Astra)

<!-- [ai: idea=GX-I314, model=openai/gpt-6.3-astra, date=2026-12-26] Read-only aesthetic review of the generated /samples set; findings are advisory follow-up candidates. -->

Read-only review of the generated `/samples` run (`run-xzlm55ua`, 26 native
1024x768 samples, contact sheet, index and manifest) by
`openai/gpt-6.3-astra`. The 26 sample PNGs are byte-identical to the final
run's `samples/`; the grouped contact sheet, clickable index links and
expected-state metadata were added afterward from this review's layout
feedback. Advisory visual findings only; no repository edits, builds, gates,
defaults, presets or releases were changed by the review.

## 1. Overall verdict

**A useful, visually distinctive baseline for aesthetic review.** I inspected
all 26 native-resolution PNGs, the contact sheet, index and manifest metadata.

The strongest visual identity comes from the purple retro-futuristic title
screen, pixel typography and material demonstrations. The biggest weaknesses
are inconsistent typography scales, editor panels obscuring their working
area, and diagnostic templates competing with the underlying title scene.

The set provides particularly good evidence for UI composition and
consistency. Scene presentation and interactive-state coverage are less
complete.

## 2. Strengths worth preserving

- **`title`** — Strong central composition, generous negative space,
  recognizable RGB-offset logo, restrained starfield and coherent menu spacing.
- **`title-escape-menu`** — Background defocus successfully separates the
  pause interface from the 3D scene.
- **`gui-template-dialog`** — Effective background dimming, clear
  heading/body separation and obvious primary action.
- **`gui-template-materialslab`, `gui-template-shaderlab`** — Consistent card
  dimensions and presentation make surface differences easy to compare.
- **`gfx-editor`** — Clear section dividers, identifiable selection
  highlighting and useful contextual status information.
- **`battle`** — Dramatic red/blue environmental lighting and a recognizable
  central arena silhouette.

## 3. Prioritized visual findings

| Priority | Sample ID(s) | Observation | Small actionable improvement |
|---|---|---|---|
| **High** | `gui-template-guitester` | Multiple controls overlap, large typography runs beyond the right edge, text crosses other widgets, and the bottom circular element is cropped. | Separate test groups into bounded regions or pages. Label deliberately overflowing stress cases explicitly. |
| **High** | `gui-editor`, `gfx-editor` | Side panels leave only approximately 34–38% of the screen width for the visible working area. The GUI editor obscures menu edges and footer instructions; the GFX editor conceals the selected teapot. | Offer a fit-to-visible-area composition or narrower, collapsible inspectors at 1024×768. |
| **High** | `gui-template-settings`, `title-escape-menu`, `gui-template-escapemenu` | Numeric controls use disproportionately large lettering. “BACK TO TITLE” nearly touches both button edges, and the PAUSE heading appears left-shifted inside its frame. | Establish consistent heading, action and value sizes; enforce minimum horizontal padding and center measured text. |
| **Medium** | `gui-template-shaderlab`, `gui-template-materialslab` | Small, widely spaced white captions lose contrast over bright or patterned surfaces, particularly FROST, GLASS and LENS. The three-column rows also have noticeably more space on the right. | Add a subtle caption backing or move captions beneath samples, then center the card group. |
| **Medium** | `gui-template-themlab` | The heading hugs the upper-left frame, the HERO BAND caption is nearly black against dark blue, and the step/progress controls appear crowded together. | Add heading insets, improve caption contrast and separate adjacent control examples. |
| **Medium** | `gui-template-example`, `gui-template-demo`, `gui-template-sdft`, `gui-template-synthvis-keyboard` | Forced template content obscures title branding, navigation or footer instructions. The purpose of several colored rectangles is unclear in isolation. | Provide a neutral demonstration backdrop or suppress unrelated title controls for these samples. |
| **Medium** | `gfx-showcase` | The large cube, clipped cylinder and foreground torus dominate the frame. The teapot overlaps the faceted solid, while the central spotlight illuminates mostly empty floor. | Pull the camera back slightly, separate object silhouettes and place a demonstration object within the spotlight. |
| **Medium** | `raymarch` | Most of the image is uniform blue sky and water. Terrain occupies a narrow horizon band, and the dark rounded object has little visual context. | Use a viewpoint with more visible terrain relief, foreground structure and atmospheric depth. |
| **Medium** | `battle` | The three left-side figures overlap substantially. Dark arena edges merge into the environment, reducing spatial clarity. | Spread the figures slightly and introduce restrained rim lighting along the arena boundary. |
| **Low** | `title`, `gui-template-titlegx` | All primary menu actions have similar visual weight; the captured frame has no unmistakable keyboard-selection indicator. | Add a distinct focus outline, marker or brighter selected fill. |
| **Low** | `gui-template-message` | The small message panel sits across undimmed title content, leaving fragments of the underlying version text visible on either side. | Reuse the dialog's subdued backdrop treatment or position the message as a deliberate notification. |
| **Low** | `background` | Strong saturated geometry and cropped motifs create a busy composition with little quiet space for foreground content. | Consider a lower-intensity variant when used behind interfaces. |

## 4. Rendering observations and coverage gaps

- **`raymarch`** — Visible stair-stepping along the horizon and central object,
  plus an isolated white horizontal mark in the upper-left sky. Worth checking
  against another frame before attributing a cause.
- **`battle`** — Dark horizontal lines and small discontinuities are visible
  across the arena grid and circular marking. A closer capture would help
  distinguish geometry styling from rendering artifacts.
- **`gui-template-escapemenu`** — The blurred underlying footer exhibits a
  conspicuous repeated/ghosted appearance, especially compared with the
  cleaner 3D pause backdrop.
- **`gui-template-viewportgrid`** — All four panes explicitly display
  **RENDERER PREVIEW UNAVAILABLE**. The frame demonstrates the layout and
  fallback state, but provides no evidence of live multi-camera presentation.
- **`battle`** — The indexed description mentions a HUD overlay; no obvious
  HUD is visible in this frame.
- **`gui-template-debugdisplay`** — Displays `FPS 0`; this limits its
  usefulness as a representative populated diagnostic example.
- **`gui-template-scene`** — Expected blank host canvas. Its identical image
  hash to `title` is consistent with the documented intent and is **not** a
  renderer failure.

The matrix would benefit from an additional widescreen resolution,
focused/hovered controls, populated inspector selections, a live viewport-grid
example, and a second frame for animated scenes. Single-frame captures cannot
establish motion quality or temporal stability.

## 5. Sample layout assessment

**The current `/samples` layout is sufficient and convenient.** The contact
sheet makes cross-sample comparison efficient, the native PNGs expose
typography and clipping issues, and the index and manifest provide useful
capture provenance and descriptions.

Three small additions improve future reviews:

1. Clickable PNG links in the Markdown index.
2. An expected-state field distinguishing presentation scenes, diagnostic
   stress tests, placeholders and intentionally blank canvases.
3. Grouped contact-sheet sections for scenes, editors, overlays and diagnostic
   templates.

**Recommended first priority:** address typography sizing and editor viewport
visibility, then isolate diagnostic templates from unrelated title content.
These changes would improve the largest number of samples while preserving the
existing visual identity.
