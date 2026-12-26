# gX native GUI current-state audit — 2026-12-26

<!-- [ai: idea=GX-I322, model=openai/gpt-6.3-astra, date=2026-12-26] Read-only current-state audit of native GUI templates after GX-I307..GX-I321 remediation; no implementation, default, gate, plan, receipt or Lean changes. -->

**Status:** Read-only GPT-6.3 Astra follow-up audit at `8633a19f` on branch
`fix/gui-guitester-witness`, based on the stacked remediation through GX-I321.
This report revisits the December source audit
([native GUI template audit](gui_template_audit_2026-12.md), T1–T19) and
visual audit ([template visual audit](gui_template_visual_audit_2026-12.md),
A1–A14). Findings are advisory triage inputs, not live defect claims or
authorization to change defaults or gates.

**Evidence:** 17 native template captures at 1024×768 from the current tree,
the template sources, shared builders and element rendering paths. No builds,
gates, runtime interaction or repository edits were performed by the reviewer.

**Remediation:** On stacked branch `feature/gui-settings-refresh` (GX-I324,
pending publish), the shared slider rail/fill/thumb resolves R1/A6 slider
affordance, R2 effective-level override indication is shown in the Settings
header subtitle while the stored radio stays selected, and the full Settings
cards/header/binding refresh lands.
<!-- [ai: idea=GX-I324, reason="record R1 slider affordance, R2 override and Settings refresh remediation on branch"] -->
On stacked branch `fix/gui-audit-polish` (GX-I327, pending publish), R3 is fixed
by centering the ThemLab hero label inside its band, R4 by aligning the
ShaderLab lower row to the centered 0.80/3.00/5.20 columns, R8/LL-15 by
tolerance-aware three-row list sizing, R9 by vertically centering both
EscapeMenu hints, and R1's ordinary 2D circle/spinner culling by reversing the
`gX_Circle_Draw` triangle-fan winding so the ThemLab spinner renders.
<!-- [ai: idea=GX-I327, reason="record R3/R4/R8/R9 and R1 circle winding remediation on branch"] -->
On stacked branch `fix/gui-current-audit-polish` (GX-I329, pending publish), R7
is fixed by moving both GuiEditor sidebars to the opaque paired
`surfaceSunken` token so title controls no longer bleed through, and R10/T18 by
sharing `TITLEGX_VIEW_*` ids in `binding.h`, routing title navigation through
one focus/view/refresh helper, and storing extras tool callbacks beside their
card metadata. R6/T12 remained open.
<!-- [ai: idea=GX-I329, reason="record R7 sidebar opacity and R10/T18 title metadata remediation on branch"] -->
On stacked branch `fix/gui-message-layout` (GX-I330, pending publish), R5 is
fixed by top-anchoring a compact toast over a subtle backdrop dim, sizing its
height from actual wrapped-line analysis (with an estimate fallback when font
metrics are unavailable) so explicit newlines and narrow layouts stay covered
while keeping the close column and text bounded.
<!-- [ai: idea=GX-I330, reason="record R5 Message anchoring/dim and actual-line height remediation on branch"] -->
On stacked branch `fix/gui-lab-ownership` (GX-I331, pending publish), R6/T12 is
fixed by routing tools gallery closure through the validated
MaterialsLab/ShaderLab/ThemeLab owner, including ThemLab in that owner path,
and restoring focus to the originating EXTRAS card slot after the title
rebuild. All current-state audit items R1–R10 are now addressed on stacked
branches pending publish.
<!-- [ai: idea=GX-I331, reason="record R6/T12 gallery ownership and EXTRAS focus restore remediation on branch"] -->
On stacked branch `fix/gui-review-followups` (GX-I334, pending publish), the
R5 Message panel now shrinks pathological tall multiline text to stay inside
its capped height, and the R6/T12 gallery path cancels queued opens closed
before Make drains and resolves the restored EXTRAS card slot from the rebuilt
title instead of the previous build.
<!-- [ai: idea=GX-I334, reason="record R5/R6 review follow-ups remediation on branch"] -->

## 1. Remediation verification

### Resolved or substantially improved

- **T1–T8:** Deferred gallery teardown with generation validation, binding-only
  reset, mapped native actions, truthful preview buttons, checked slider
  destinations, save/exit feedback, live editor paging and change-sensitive
  refresh are present (`lab_common.c`, `binding.c`, `element/element.c`,
  `update.c`, `guieditor.c`).
- **T11, T13–T17, T19:** Canvas initialization, directional input parity, idle
  slider synchronization, capture cancellation/restoration, fixture witnesses,
  copy improvements and registry validation are implemented. Notable anchors:
  `element/data.c`, `update.c`, `guitester.c`, `template_registry.c`.
- **A1, A3, A5, A8, A11, A13, A14:** Captures show readable editor rows,
  explicit unavailable ViewportGrid identities, improved pause actions, stable
  gallery caption strips, title footer separation, dialog hierarchy and
  aligned telemetry. MaterialsLab is particularly successful.

### Partial or unresolved

- **A4/A6 — sliders are the largest shared visual defect.** Settings,
  EscapeMenu and ThemLab sliders still read as passive numeric strips. The
  builder creates a 24px-radius opaque gold circle
  (`builder_widgets.c`, `config.h`, `style.c`). The strongest source-level
  explanation is triangle winding/backface culling in the ordinary
  `gX_Circle_Draw` path; the shader shape path explicitly disables culling.
  Confirm with a culling-state comparison before treating the cause as proven.
  Restoring the oversized circles unchanged would obscure centered labels and
  protrude beyond slider endpoints.
- **T9/T10:** Binding rectangles and overlay close gutters are improved, but
  pairing and overlay composition remain incomplete. Message now anchors a
  compact top toast over a backdrop dim with height from actual wrapped-line
  analysis (GX-I330), covering explicit newlines and narrow layouts.
- **T12/T18:** Escape/East request deferred lab closure, `tools.c` routes
  gallery closure through the same validated MaterialsLab/ShaderLab/ThemeLab
  owner, and both paths restore the originating EXTRAS card focus after the
  title rebuild on `fix/gui-lab-ownership` (GX-I331, pending publish); numeric
  title view IDs and callback dispatch were shared on
  `fix/gui-current-audit-polish` (GX-I329, pending publish).

## 2. Prioritized findings

| ID | Severity | Surface / evidence | Mechanism and impact | Minimal fix | Verification idea |
|---|---|---|---|---|---|
| R1 / A6 | High | Settings, EscapeMenu, ThemLab; `wrappers/shape.c:138–149`, `element/shape.c:132–143,170–175`, `builder_widgets.c:495–506` | Sliders have no visible rail/thumb and ThemLab’s spinner is missing. Ordinary 2D circle batch triangles are likely culled while the shader shape path disables culling. It is not proven that culling is the sole cause. | Verify/fix circle winding or scope culling; draw a shared persistent rail, accent fill and small outlined thumb; keep the spinner visible. | Capture min/mid/max slider states with culling on/off; verify spinner and pointer mapping. |
| R2 | Medium | Settings; `src/settings.c:139–147`, `templates/settings.c:208–213,246,275` | Settings displays Basic selected from stored preference while Advanced-only controls are visible through the effective environment override. | Indicate active override and effective level while preserving stored preference. | Compare all three levels with and without `GX_UI_LEVEL`. |
| R3 / A2 | Medium | ThemLab; `themlab.c:333–346` | `HERO BAND` text is dark on the grid below its blue band because the ink token is chosen against a different surface. | Center the label inside the hero band and account for translucent/composited alternate tokens. | Toggle blueprint and verify both hero backgrounds. |
| R4 / A12 | Medium | ShaderLab; `shaderlab.c:143–159` | Lower card row starts at x≈45 while the upper row starts at x≈102, leaving uneven outer margins. | Use `.80, 3.00, 5.20` for both rows and their shadows. | Assert matching column edges within 1px. |
| R5 / A7 | Medium | Message; `templates.c` Message layout | Opaque toast cuts across title version/actions and undimmed neighboring controls compete with the notification. | Anchor short notifications above the menu, retain bounded wrapping/close gutter, and consider a subtle backdrop dim. | Short, multiline and replacement toasts over title and gameplay. |
| R6 / T12 | Medium | Gallery entry/exit; `tools.c:166–186`, `lab_common.c`, `binding.c` | Gallery ownership and return focus remain split between tools closure and template Back routing. | Route tools closure through the validated owner and restore the originating card after rebuild. | Repeated Back, Enter, Escape, East and tools closure. |
| R7 / A1 | Medium | GuiEditor; `guieditor.c:511,614` | Underlying TitleGX footer/help/credits bleed through both sidebars (alpha 225). | Use opaque paired sidebar surfaces while preserving the central preview. | Compare bright and dark targets. |
| R8 / A9 | Medium | ThemLab; `themlab.c:267–269`, `builder_widgets.c:992` | List shows two rows plus an empty third slot despite a three-row intent; integer truncation of `1.8f / 0.6f` yields 2. | Use tolerant floor/rounding for visible item count. | Assert three visible rows and final scroll offset. |
| R9 / A10 | Low | EscapeMenu; `templates.c:562–580` | Regular `ESC to close` hint sits high in its chip because Y-centering is applied only to the console hint. | Apply vertical centering to the regular hint too. | Compare regular and console hint placement. |
| R10 / T18 | Low | TitleGX/EXTRAS; `binding.c:301–389`, `titlegx.c:680–745` | Numeric title view IDs and callback chains remain duplicated. | Share view constants and store callbacks alongside card metadata. | Assert destination and focus order for every variant. |

## 3. Settings menu visual refresh direction

Keep the existing modal, control bindings and 8×8 grid. The outer margins are
sound; the weakness is undifferentiated surfaces, oversized precision and
uneven lower-section alignment.

- **Shell/header:** Keep `title2.savePanelBg`, panel `.5,.5,7,7.2` and content
  inset `.8–7.2`. Use a quiet accent rule and vertically centered header.
  Preserve the version/footer.
- **Level selector:** Three equal-width compact segments with small gutters,
  selected accent fill and explicit marker; keep focus distinct from selection
  and surface environment overrides (`R2`).
- **Cards:** Two 3-unit columns at `.8` and `4.2`. Display/Accessibility share
  top and bottom edges; align Audio/Controls headings; stack UI Theme beneath
  Audio. Use quiet `a11y.surfaceSunken`/`surfaceOverlay` card surfaces, inset
  section captions and consistent 10–12px row gaps. Remove redundant rules
  where cards provide separation.
- **Controls:** Shared control-label scale; align slider labels/values and
  reserve each slider’s lower 10–12px for a 3px rail, accent fill and 8–10px
  square thumb. Use identical insertion points and preserve full-row hit
  targets/focus rings. Prefer meaningful readouts (Volume `100%`, Tool UI
  `125%`, Sensitivity `3.00`, FOV `90 deg`, FPS `60`) where compatible with
  existing feedback contracts.
- **Actions:** Preserve Defaults, Key Bindings, Apply, Save and Back. Make Save
  the strongest accent, Apply secondary, Defaults neutral and Back use its
  existing token. Preserve save/reset/exit feedback and retry behavior.
- **Bindings:** Keep the two eleven-row columns and both key slots. Add compact
  primary/alternate headings, vertically center labels, emphasize the
  capturing slot, keep Escape recovery copy and Reset Keys/Save/Back aligned.
- **Budget:** Reuse existing rectangle/text/widget paths; implement rail/thumb
  once in the shared slider path; avoid new assets, shaders, registries or
  per-frame allocations. Keep within the lean payload headroom (about 3.6KB at
  this revision). Size compliance is unverified until implementation.

## 4. Diagnostic exclusions

GuiTester’s deliberately oversized typography, overlapping gradients and
clipping specimens remain intentional; Example/Demo/Demo2/SDFT primitive
overlays, Scene’s sparse fixture, SynthVisKeyboard’s bottom overlay and
ViewportGrid’s explicitly unavailable previews are fixtures. ThemLab’s magenta
checker is a texture specimen pending resource verification. Treat these as
diagnostic surfaces, not candidates for visual normalization.
