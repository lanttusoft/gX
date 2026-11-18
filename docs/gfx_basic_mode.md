# GFX editor Basic mode — task contract

<!-- //ai: task-oriented Basic-mode contract; the visibility tier exists, the task tour and explicit reflection mode do not. -->

Status: partial (2026-11-17). The Basic visibility tier, layout gate, curated
labs and the four-mode Basic reflection selector are implemented. This
document defines what Basic is for, what a user must be able to finish without
leaving it, and what stays Advanced or Expert. The scripted task tour and the
explicit reflection-mode enum remain. It does not change the default UI level. Related: [UI maturity levels](ui_maturity.md),
[GFX editor rework](gfx_editor_rework.md),
[reflection alignment](reflection_alignment.md).

## Definition

**Basic is the out-of-box experience and the shortest path to a finished
scene without knowing the renderer.** A new settings file starts in Basic. A
user can create or open a scene, place and pose objects, assign materials,
choose one reflection behaviour, light it, choose a look, preview, save and
reload. Basic does not require understanding passes, render targets, shader
quality, probe ownership, mirror planes or temporal jitter.

Existing users keep their persisted level. Headless audit runs default to
Advanced unless a gate explicitly tests the first-run surface.

Basic is the **global** default, not a lock. Materials, Lights and Render now
have a local **Detail** override: a user can raise one work area to Advanced or
Expert while the rest of the scene stays Basic. The override inherits the
global level by default, is persisted separately (`uiLevelMaterials` /
`uiLevelLights` / `uiLevelRender`) and is covered by `gfx-ui-domains-check`,
including an isolated save round-trip. Scene/Camera/Document, per-domain
density and a direct selector interaction gate remain.

This follows the knowledge ladder in [UI maturity levels](ui_maturity.md):
Basic expresses intent, Advanced exposes the practical feature set (and is the
default for most users), Expert exposes every persisted value and internal.
Basic is not a reduced Advanced and must not teach renderer vocabulary to
finish a scene.

Basic is a task contract, not merely “Advanced with more rows hidden”, and
not a dense mini-Advanced. The levels are also a widget-volume budget: too
many sliders and widgets cause scanning cost and headache even when each
control is individually clear. Prefer one outcome per control, presets/cards
over numeric sliders, and hide controls that are irrelevant to the current
selection/mode. A Basic section that needs a scrollbar or more than roughly
5–7 visible controls belongs in Advanced. The hierarchy gate enforces this
for explicit Basic sections (more than seven controls fails), while runtime
visible-control tracing is still a follow-up.

Every Basic control should answer one of these questions:

- What is in my scene, and where is it?
- What does it look like?
- How is it lit?
- How does it reflect?
- How good should the frame look on this machine?
- How do I keep it?

If a control does not answer one of those questions, it belongs in Advanced or
Expert.

## Required task loop

A new user must be able to complete this loop without leaving Basic:

1. create or open a scene;
2. add a model, select it, move/rotate/scale it, frame it;
3. duplicate or remove an object;
4. apply a material preset and adjust a small number of material values;
5. choose one reflection behaviour for the object;
6. add or select a light and change colour/brightness/shadows;
7. choose a look and a quality level;
8. preview the result;
9. save, reload, and get the same scene back.

Undo/redo, dirty-state handling and a clear “what changed” status are part of
the loop, not extras.

## Basic surface

| Task | Basic | Advanced / Expert |
| --- | --- | --- |
| Scene | new/open/save/save as/reload, recent presets, example scene, dirty prompt | schema files, v2 envelope, comments, export |
| Objects | add from curated browser, select, duplicate, remove, transform, frame | model list diagnostics, prefabs, sources, bounds, snapshots |
| Materials | curated cards + colour/metalness/roughness/emission/opacity | per-material overrides, texture slots, map tuning, UVs, parallax |
| Reflection | None / Environment / Planar / Screen-space | eight-mode matrix, curved variants, planar strength/normal, mirror pair, aux fallback, capture exclusions |
| Lights | add/select/remove, type, colour, brightness, shadows on/off | CSM, cookies, point-shadow tuning, 3-point studio controls |
| Look | Simple / Lit / Lit + shadows / HDR + bloom | every feature toggle, godrays, volumetrics, lens flare, diffraction |
| Quality | texture/AA quality preset with plain-language names | shader quality, mip bias, RT diet, MSAA internals, occlusion culling |
| Camera | frame selected, front/top/side, orbit/pan/zoom hints | camera markers, authored cameras, animation, motion paths |
| Document | save/reload round-trip, missing-asset and conflict warnings | scene audit, export, postprocess, raymarch, debug views |

### Scene and objects

The existing scene list, Create panel, Duplicate/Remove and Frame actions are
the right primitives. Basic should present them as one task flow:

- one obvious **Add model** action that opens the curated asset browser;
- selection in the viewport or list, with the same selection in the
  inspector;
- move/rotate/scale, reset transform, duplicate, delete, frame selected;
- undo/redo with a visible history step;
- no raw model path entry unless the asset browser is unavailable.

### Materials

Basic keeps the material browser as a card grid. It should expose only the
values a user can reason about without a shader reference:

- colour/albedo tint;
- metalness;
- roughness;
- emission colour and strength;
- opacity/blend for glass-like presets.

Texture slots, map factors, UV transforms, parallax modes, per-material
override stacks and shader-specific flags stay Advanced/Expert. Applying a
Basic material preset must be reversible and must not silently overwrite the
hidden Advanced fields beyond the preset’s documented layer.

### Reflection

Basic must not expose the current eight-mode matrix. The engine contract is
**one owner per surface** with a fallback, not additive reflection layers
([reflection alignment](reflection_alignment.md)). The proposed Basic mapping:

| Basic mode | Engine behaviour | Fallback |
| --- | --- | --- |
| None | no reflection on this material | none |
| Environment | probe/IBL reflection | none |
| Planar mirror | exact planar capture; auto-fit the plane | environment at RT edges |
| Screen-space | SSR with environment on a miss | environment |

Keep the existing eight modes in Advanced: Planar + SSR, Curved + SSR,
Curved only, SSR only, Environment + SSR, plus plane normal, planar strength,
mirror pair and capture exclusion. Do not offer “Planar + SSR” in Basic: if a
scene needs both, they belong on different surfaces, not on one pixel.

Basic reflection actions must also:

- enable the required global capture gate when a mode needs it;
- auto-fit the planar plane from the selected mesh;
- capture up to six distinct planar receiver planes; warn above the budget;
- warn when a model is both planar and an SSR receiver;
- warn when a `reflectionSource` has no planar receiver;
- show “inactive” with a one-click fix when the global feature is off;
- keep the mode in an explicit enum, not three independent booleans.

The four-mode selector is implemented in the Surface panel. It maps None,
Environment, Planar mirror and Screen-space to engine modes 0, 1, 3 and 6; the
eight-mode matrix is Advanced-only. Screen-space is SSR-only so the direct
environment reflection is not added on top; SSR supplies its own environment
fallback on a miss. The explicit enum is still the next
implementation step: `gfx_model_reflection_mode()` reconstructs the mode from
`enableReflections`, `planarReflection`, `nonPlanarReflection` and
`receiveSSR`, which the reflection contract warns against. Until the enum
lands, selecting a Basic mode from an Advanced combination is an explicit user
action and is reversible.

### Look and quality are different controls

The existing `qualityPreset` 0–3 changes texture filtering, shader quality,
MSAA and culling. It is not an overall effects tier and must not be labelled
as one.

- **Quality** in Basic should use plain names for the existing preset
  (Low/Medium/High/Ultra) and a one-line description of what changes.
- **Look** should be a separate authored bundle using the existing feature
  templates: Simple, Lit, Lit + shadows, HDR + bloom.
- `Full` is not a Basic quality level. GX-I007 records the decision against
  forcing every effect; Basic must not silently enable SSR, TAA, DOF or
  volumetrics through a quality switch.

If a single “overall quality” switch is required later, it needs its own
documented bundle, a visible change list and a gate showing that it preserves
the authored feature mask where the contract requires it.

### Document and preservation

Basic save/load must be a complete scene round trip. Hidden Advanced/Expert
fields are still persisted and must not be zeroed merely because they are not
visible. Loading a Basic-only preset must not erase reflection, animation,
material-override or renderer fields authored in Advanced.

The existing save/reload path, dirty-state prompt and preset picker are the
base. Basic needs a prominent Save action, recent/example scenes and a clear
statement of what will be overwritten.

## Guardrails

Basic shows only actionable, high-severity warnings:

- missing or unreadable asset;
- zero or non-finite transform;
- more than six distinct planar receiver planes;
- planar + SSR on the same surface;
- reflection source without a receiver;
- no light in the scene;
- a requested feature unsupported by the current GL capability.

Where possible each warning gets one fix action. The full scene audit,
diagnostics and raw render-target views remain Advanced.

## Non-goals

Basic does not include:

- shader editing, postprocess chains, RT diet or GL-level controls;
- texture-slot assignment, map tuning, UV/parallax authoring;
- animation, rig, motion paths, snapshots or 3D text;
- eight-way reflection combinations, mirror pairs, planar normal/strength,
  SSR aux routing or capture-exclusion internals;
- raymarch, particle, water, reflection or debug labs;
- export, packaging or certificate/release operations;
- a dense inventory of every material/light/render value: Basic is a task
  surface, not a compressed Expert table.

## Acceptance

The Basic gate should become a **scripted task tour**, not only a visibility
and layout check. Proposed steps:

1. open the editor at `GX_UI_LEVEL=basic`;
2. create a scene and add two models from the curated browser;
3. select one, move/rotate/scale it, frame it, duplicate and remove one;
4. apply a material preset and adjust one exposed slider;
5. set one surface to Planar and another to Environment;
6. add a light, change colour/brightness, toggle shadows;
7. switch Look and Quality;
8. save, reload and compare the scene state and rendered result;
9. repeat at 100% and 175% scale.

The gate must verify:

- no Advanced/Expert lab or section is visible;
- the Basic surface stays within a reviewed widget/control budget and does not
  become a scrollbar-heavy mini-Advanced;
- the four-mode Basic reflection selector is present and the eight-mode
  matrix trace is absent;
- the essential Basic labs and sections still fit at both scales;
- the task trace is deterministic and contains no GL errors;
- the reflection plan reports the expected ownership (planar receiver does
  not also receive SSR);
- save/reload preserves hidden Advanced fields;
- the Basic control inventory stays small enough to review.

## Current state and remaining work

The visibility slice is implemented and pinned by
`scripts/gfx_basic_mode_check.py`: six Basic labs, advanced labs hidden, 28
explicit Basic controls, a 100%/175% layout check, a Basic reflection case
that requires the four-mode selector and rejects the Advanced matrix trace,
and a first-run case that runs with no level override and no settings file and
requires the effective level to be Basic. The remaining work is:

1. this task contract, accepted by the owner;
2. an explicit per-model reflection mode enum (the Basic selector currently
   maps to the existing boolean-derived modes);
3. Basic Look/Quality separation with plain-language names;
4. per-domain detail overrides for Materials and Lights, then Render/Scene/
   Camera if the model holds;
5. the scripted task tour and save/reload preservation check;
6. runtime layout geometry merged with the static hierarchy inventory;
7. owner review of the exact task list and control budget.

The out-of-box default is Basic for a new settings file; the first-run gate
and the audit Advanced default are part of this contract.
