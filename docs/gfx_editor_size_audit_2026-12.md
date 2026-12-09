<!-- //ai: GX-I194 report-only GFX editor size/consistency audit and recovery ledger. -->
# GFX editor size and consistency audit — December 2026

Status: **partial** — read-only GPT-6.2 Sol audit at `6793879`, followed by the
first payload/BSS and correctness slices. The editor is still one large
translation unit; the split/parallelization plan is recorded but not executed.

## Why

`src/tools/gfx/gfx_editor.cpp` is the largest gX-owned tool object and still
hand-writes most of its ImGui. The audit looked for three things: measurable
lean payload/BSS recovery, manual-ImGui duplication that a shared component
layer should own, and source-established correctness risks.

## Measured facts

Release object at `6793879`:

- `gfx_editor.cpp.o`: **740,896 B** file, **287,612 B** loaded sections.
- **178,016 B `.text`**, **47,526 B `.rodata*`**, **43,879 B `.bss*`**.
- Largest functions: `gfx_models_panel` 13,995 B, `gX_Tools_Gfx_Draw` 12,094 B,
  `gfx_raymarch_panel` 11,432 B, `gfx_editor_viewport_input` 11,354 B.
- `gfx_preset_headless_hooks` 7,585 B, still linked in Release.
- BSS: `s_modelHistoryCurrent` 7,344 B, `s_modelRevertParams` 7,336 B,
  `s_lightHistoryCurrent` 424 B.
- Source scan: **216 scalar float drags, 181 checkboxes, 51 vec3 drags,
  38 combos, 64 explicit item widths, 8 tooltips, 3 tables** across profiles.

The figures locate duplication and large state; they do not imply that every
call should migrate or that splitting alone recovers bytes.

## Findings and status

### P1

| Finding | Status |
|---|---|
| Release retained mutation fixtures: snapshot smoke 1,968 B; headless dispatcher 7,585 B with live automation inside | Snapshot fixture and its state **fixed** in `045d3cf`; remaining dispatcher arms still to partition |
| PP render-scale changed the stored value but committed the target resize only on a frame where changed and deactivated coincided | **Fixed** in `0e3efaf`: draw first, then commit on `IsItemDeactivatedAfterEdit()` |
| Animation arrows shared IDs with trim drags; `Play`/`Loop` collided across animation and motion-path panels; Fog/Fog Volume/Godrays color and density collided | **Fixed** in `0e3efaf` with stable hidden suffixes and trim IDs |
| Sky Lab cached angles went stale after a Cartesian edit and the `||` slider chain skipped azimuth submission | **Fixed** in `0e3efaf`: derive both angles from live `sun.dir` each frame, submit both, write only on edit, keep the `5–85`/`0–360` domains and `-toSun` convention |
| Typed layer identity/edit gaps: unscoped form/action IDs, a fifth section unwinding the wrong scope, enum packing drops, log clamp without changed, direction mode as a value edit, bool label twice | **Fixed** in `69bbbfc`; contract test pins the invariants |

### P2 recovery candidates

| Candidate | Status / next |
|---|---|
| Model Revert checkpoint 7,336 B BSS | **Fixed** in `045d3cf`: checked lazy allocation, retryable on failure; snapshot gate verifies full and transform-only Revert |
| `s_modelHistoryCurrent` 7,344 B BSS | **Fixed** in `ebbc09b`: checked lazy allocation with guarded dereferences; snapshot/history smoke passes |
| Remaining fixture dispatcher 7,585 B payload; state-script buffers 1,408 B BSS | Camera-drag arm **fixed** in `64b652a` (1,632 B); material-asset/UI-theme/primitive/texture/export/decal-bake/prefab/material-map arms **fixed** in `2a7aff9` (4,320 B). Preset hooks and documented automation remain |
| Sky/typed witness bodies ~3.5–4.5 KB payload, plus the 64-node stack buffer attached even without trace | **Fixed** in `eb8c217`: witness rows, tree attach/walk/detach and their helpers are lean-gated (4,352 B); the Debug sky gate still exercises every witness |
| UI maturity trace cache 2,304 B BSS | **Fixed** in `4052665`: 16 B rows in the split `gfx_editor_ui.cpp` recover 704 B BSS; the reporting contract is unchanged |
| `-Oz` on GFX/property/leaf panels | **Trialed**: `-Oz` changed the `gfx_editor.cpp.o` sections by 12 B (264,700→264,688 B) with no payload change; reverted. Do not retry without a new compiler baseline |
| Optional labs and shared tables | Product-scope decisions; keep lab-mask bit positions stable |
| Hand-written preset path rows in standalone editors | **Started** in `c574470`: shared `gX_Tools_UI_AssetPathRow` used by Background, Sky and Rail; remaining editors migrate through the same contract |

## Split and parallelization plan

The split is for compile/development parallelism and shared-component
consistency, not payload by itself (`--gc-sections` already drops unreferenced
code).

0. `gfx_editor_ui.cpp` — **landed** in `4052665`: UI level/domain gate,
   per-domain selector and first-seen trace cache, with
   `gfx_editor_ui.h`; `scripts/test_gfx_editor_ui_split.py` pins the split.
   `gfx_editor_overlay.cpp` — **landed** in `39fdcc0`: F1 guide and shortcut
   footer, with a caller-owned `GfxOverlayContext`; the module has no GFX
   renderer dependency.
   `gfx_editor_ui.cpp` also owns the editor palette; `gfx_editor_overlay.cpp`
   owns the narrow-layout trace (`866347b`), both with explicit arguments
   instead of editor statics.
1. `gfx_editor_fixtures.cpp` — headless hooks, snapshot/camera/primitive/
   texture `_CHECK` arms; exclude from the Release source list.
2. `gfx_editor_core.cpp` — draw, selection, viewport input, shared helpers.
3. `gfx_editor_models.cpp` — models, history/revert, snapshots, material
   overrides. **Started** in `4e194b5`: the animation timeline/key/pose panel
   moved to `animation_panel.cpp` with rig/selection pointers; `d43fc64`
   moved the rig panel there too. `ed39105` moved the model motion-path
   editor to `model_orbit_panel.cpp`; `3b62fb0` moved the material
   preset/browser and map tuning to `model_material_panel.cpp`; `ed6bcf4`
   moved model surface/reflection authoring to `model_surface_panel.cpp`.
   `58dfad3` moved the material-overrides editor to
   `model_overrides_panel.cpp`. `ae3bc55` moved the scene create panel to
   `scene_create_panel.cpp` and the shared scene stats into the Debug module;
   `fc6deef` moved decal authoring/bake to `decals_panel.cpp`; `ba0b19c`
   moved prefab capture/placement to `scene_prefabs_panel.cpp`; `1bfc5f5`
   moved the postprocess chain editor to `pp_panel.cpp`; `e214b42` moved the
   procedural texture/material-set panel to `texture_panel.cpp`; `49ea19c`
   moved model detail maps and 3D text to `model_text_panel.cpp`; `d67410e`
   moved the live scene audit to `scene_audit.cpp`; `d5ef88a` moved the
   remaining model material/normal section into `model_material_panel.cpp`;
   `248f1f3` moved the model selector/transform inspector to
   `model_inspector_panel.cpp`; `89414f6` moved the Reflect lab to
   `reflect_panel.cpp`.
4. `gfx_editor_lights.cpp` — lights/render labs, CSM, point lights.
   **Landed early** as `lights_panel.cpp` in `391b89f`: heap lights, shadow/
   CSM controls and motion-path authoring behind `GfxLightsPanelContext`.
5. `gfx_editor_sky.cpp` — Sky Lab and direction conversion.
6. `gfx_editor_effects.cpp` — FX/postprocess. **Landed early** as
   `fx_panel.cpp` in `0cba45d`: fog, fog volume, bloom, godrays, lens flare
   and diffraction, with color/hint callbacks and no editor state.
7. `gfx_editor_raymarch.cpp` — Ray lab. **Landed early** as
   `raymarch_panel.cpp` in `c076e5d`: the 11 KB authoring panel plus its
   preset/status state, using the water/glass callback pattern.
8. `gfx_editor_panels.cpp` — shared panel/menu composition. The Debug lab
   landed early as `debug_panel.cpp` in `48ef05a`: renderer debug view and
   RHI panel behind `GfxDebugPanelContext`; the RHI panel keeps its
   Debug-only guard and the shared scene-stats panel stays in the editor.
   The Render lab
   landed early as `render_panel.cpp` in `e680259`: look, SSAO/SSGI, shader
   tuning, feature templates, quality and output toggles, with a caller-owned
   scratch path and editor-service callbacks.

Shared behavior belongs in the existing tools UI layer rather than a second
toolkit: property rows, searchable lists, asset path rows, history/undo,
section/panel headers. Components take caller-owned state and function
pointers; panels keep their editor-specific data. The first component is
`gX_Tools_UI_AssetPathRow` (`c574470`), adopted by Background, Sky and Rail;
the typed row layer and the GFX panels follow the same ownership rule.

## Recovery results so far

- `045d3cf`: payload **4,187,951 B** (6,353 B headroom), BSS **2,695,616 B**
  (9,384 B headroom); 2,112 B payload and 7,328 B BSS recovered.
- `69bbbfc`: typed-layer contracts; payload 4,187,887 B (6,417 B headroom).
- `0e3efaf`: GFX P1 fixes; payload 4,188,239 B (6,065 B headroom), BSS
  2,695,584 B (9,416 B headroom).
- `ebbc09b`: history-current BSS fixed; payload 4,188,495 B (5,809 B
  headroom), BSS 2,688,256 B (16,744 B headroom).
- `64b652a`: camera-drag fixture arm lean-gated; payload 4,186,863 B
  (7,441 B headroom), BSS unchanged at 16,744 B headroom.
- `2a7aff9`: remaining `_CHECK` fixture arms lean-gated; payload 4,182,543 B
  (11,761 B headroom), BSS 2,688,224 B (16,776 B headroom).
- `c574470`: shared `gX_Tools_UI_AssetPathRow` adopted by Background, Sky and
  Rail; payload 4,182,703 B (11,601 B headroom), BSS unchanged. The helper is
  size-neutral after the three migrations but removes hand-written row copies
  and gives the split a tested component seam.
- `eb8c217`: Sky/typed witness leaves lean-gated; payload 4,178,351 B
  (15,953 B headroom), BSS unchanged at 16,776 B headroom.
- `4052665`: first module split (`gfx_editor_ui.cpp`); payload 4,178,511 B
  (15,793 B headroom), BSS 2,687,520 B (17,480 B headroom). The 16 B trace
  rows recover 704 B BSS; the unit boundary costs 160 B payload.
- `39fdcc0`: overlay split (`gfx_editor_overlay.cpp`); payload 4,178,767 B
  (15,537 B headroom), BSS unchanged. The module boundary costs 256 B
  payload; the footer context removes its renderer dependency.
- `866347b`: palette and layout trace moved into their modules; payload
  4,178,831 B (15,473 B headroom), BSS unchanged (+64 B).
- `c076e5d`: raymarch authoring panel split into `raymarch_panel.cpp`;
  payload 4,178,895 B (15,409 B headroom), BSS unchanged (+64 B). The
  editor keeps a callback adapter, so call sites and state ownership are
  unchanged.
- `e680259`: Render lab split into `render_panel.cpp`; payload 4,179,023 B
  (15,281 B headroom), BSS 2,687,552 B (17,448 B headroom). `+128 B` payload
  and `+32 B` BSS from the service pointers; `scripts/gfx_editor_sources.py`
  keeps static contracts over the full split surface.
- `0cba45d`: FX lab split into `fx_panel.cpp`; payload 4,179,055 B
  (15,249 B headroom), BSS 2,687,584 B (17,416 B headroom). `+32 B` payload
  and `+32 B` BSS from the two service pointers.
- `391b89f`: Lights lab split into `lights_panel.cpp`; payload 4,179,407 B
  (14,897 B headroom), BSS 2,687,648 B (17,352 B headroom). `+352 B` payload
  and `+64 B` BSS for the selection/scratch/helper context. Lights picker,
  light and full-matrix gates pass.
- `48ef05a`: Debug lab split into `debug_panel.cpp`; payload 4,179,631 B
  (14,673 B headroom), BSS unchanged. `+224 B` payload for the debug/RHI
  surface; the Release RHI path stays compiled out.
- `4e194b5`: animation panel split into `animation_panel.cpp`; payload
  4,178,863 B (15,441 B headroom), BSS unchanged. The split recovers 768 B by
  keeping the timeline/key code out of the editor TU.
- `ed39105`: model motion-path panel split into `model_orbit_panel.cpp`;
  payload 4,178,991 B (15,313 B headroom), BSS 2,687,680 B (17,320 B
  headroom). `+128 B` payload / `+32 B` BSS for the helper context.
- `d43fc64`: model rig panel moved into `animation_panel.cpp` behind the same
  context; payload 4,179,119 B (15,185 B headroom), BSS 2,687,712 B
  (17,288 B headroom). `+128 B` payload / `+32 B` BSS.
- `3b62fb0`: material preset/browser and map tuning split into
  `model_material_panel.cpp`; payload 4,179,695 B (14,609 B headroom), BSS
  2,687,744 B (17,256 B headroom). `+576 B` payload / `+32 B` BSS for the
  service context; the gold-material contract now reads the moved body.
- `ed6bcf4`: model surface/reflection panel split into
  `model_surface_panel.cpp`; payload 4,180,399 B (13,905 B headroom), BSS
  2,687,840 B (17,160 B headroom). `+704 B` payload / `+96 B` BSS for the
  reflection-service context.
- `58dfad3`: model overrides panel split into `model_overrides_panel.cpp`;
  payload 4,180,879 B (13,425 B headroom), BSS 2,687,968 B (17,032 B
  headroom). `+480 B` payload / `+128 B` BSS for the asset-service context.
- `ae3bc55`: scene create panel and shared scene stats split; payload
  4,182,287 B (12,017 B headroom), BSS 2,688,096 B (16,904 B headroom).
  `+1,408 B` payload / `+128 B` BSS. Batched with focused editor/picker/debug
  gates plus one full matrix.
- `fc6deef`: decals panel split into `decals_panel.cpp`; payload 4,183,183 B
  (11,121 B headroom), BSS 2,688,192 B (16,808 B headroom). `+896 B` payload
  / `+96 B` BSS; the decal-bake gate passes.
- `ba0b19c`: prefab panel split into `scene_prefabs_panel.cpp`; payload
  4,184,271 B (10,033 B headroom), BSS 2,688,320 B (16,680 B headroom).
  `+1,088 B` payload / `+128 B` BSS; the prefab gate passes.
- `1bfc5f5`: postprocess chain panel split into `pp_panel.cpp`; payload
  4,184,303 B (10,001 B headroom), BSS 2,688,288 B (16,712 B headroom).
  Size-neutral (`+32 B` payload / `-32 B` BSS); the PP routing gate passes.
- `e214b42`: texture panel split into `texture_panel.cpp`; payload
  4,184,687 B (9,617 B headroom), BSS 2,688,352 B (16,648 B headroom).
  `+352 B` payload / `+64 B` BSS; the texture utility gate passes.
- `49ea19c`: model detail-map/3D-text sections split into
  `model_text_panel.cpp`; payload 4,184,847 B (9,457 B headroom), BSS
  unchanged. `+160 B` payload; material-map and editor-layout gates pass.
- `d67410e`: live scene audit split into `scene_audit.cpp`; payload
  4,185,295 B (9,009 B headroom), BSS 2,688,416 B (16,584 B headroom).
  `+448 B` payload / `+64 B` BSS; both scene-audit gates pass.
- `d5ef88a`: model material/normal section moved into the material module;
  payload 4,185,519 B (8,785 B headroom), BSS 2,688,480 B (16,520 B
  headroom). `+224 B` payload / `+64 B` BSS; material and editor gates pass.
- `248f1f3`: model inspector split into `model_inspector_panel.cpp`; payload
  4,185,967 B (8,337 B headroom), BSS 2,688,576 B (16,424 B headroom).
  `+448 B` payload / `+96 B` BSS; picker/layout/snapshot gates pass.
- `89414f6`: Reflect lab split into `reflect_panel.cpp`; payload unchanged
  at 4,185,967 B, BSS unchanged. The matrix at this commit was **25/26**
  because `console-cartridge` missed its diffraction pixel count; the same
  failure reproduced with the split stashed, so it was not this module.
- `754e4ec`: cartridge gate pinned to the private console fixture; payload
  unchanged. The miss was `consolePRISM1` input drift, not the Reflect split:
  PRISM on changed 0.137% of pixels, PRISM off 0.222%, against the 0.2%
  floor. Full matrix restored to **26/26** (484.9 s).
- `-Oz` trial: no measurable payload change on `gfx_editor.cpp`; reverted.

## Open gate issue

The two previously failing Makefile-only visual gates were recalibrated on
2026-12-08 (`29d4925`) without widening their admission rules:

- `gfx-camera-render-check`: the reference capture now hides the shortcut
  footer along with the side panels, matching the overlay-free render. The
  reference mean is 4.37 and the other camera is 24.737 (5.66x against the
  unchanged 4x rule); both absolute bands pass.
- `gfx-primitive-check`: the gate now measures the focus-mode scene crop by
  changed pixels (1.04% above the 10-level cut, max 103) against a 0.5% floor
  and a visible-max control, with all three primitive generation traces
  retained.

One Makefile-only focused gate remains:

- `gfx-raymarch-depth-check`: the front/axial visibility oracle reports
  holes 1.0 against a 0.01 cap. Diagnosis on 2026-12-08: the mode-1 debug
  hook does set `RAYMARCH_DEPTH_SET: mode=1`, but GFX marks the compositor
  drawn after its own present, so `gX_Renderer_Draw` skips the compositor
  that owns `gX_RendererRaymarch_DrawHybrid`. The front and miss frames are
  byte-identical; composite mode 2 works (10.79% of pixels changed), and
  the shared-depth mode-2 gate passes every row (holes 0, depth max error
  2.92e-7, 4x MSAA 1.13e-7), so the SDF shader and sampling are sound. This
  was a mode-1 overlay ownership bug, not a panel-split regression or a
  determinism issue. Fixed in `ec62ec2`: readbacks showed the late
  compositor sampled scene depth after it had been cleared to 0.0, so the
  color-only overlay now runs in the GFX depth pass immediately after
  resolve and the late compositor copy is removed. The gate now passes every
  row; shared depth, surface, hybrid camera and reflection also pass.

## Evidence

- Full matrices: `rescue-20261207T135142Z-revert-lean`,
  `rescue-20261207T140718Z-ui-contracts` (not archived under that exact name in
  this report; see the workstream notes), latest P1 matrix
  `20261207T142601Z`.
- Source anchors: `src/tools/gfx/gfx_editor.cpp`,
  `src/tools/imgui/imgui_property.cpp`, `scripts/gfx_snapshot_check.py`,
  `scripts/test_tools_ui_contract.py`.
- The audit was read-only; no build, GPU gate or test ran inside it.
