# Code-reuse and lean-size audit — December 2026

<!-- //ai: GX-I189 report-only code-reuse/lean-size audit; no source, gate, threshold or default change in this report. -->

**Status: draft, read-only.** Snapshot: `883bb30` Release/lean binary after
the GX-I187/GX-I188 P1-1/P1-2 fixes. Payload **4,192,111 B** against
**4,194,304 B** (+2,193 B), BSS **2,704,128 B** against **2,705,000 B**
(+872 B). The worktree contained user-owned modified / untracked files; they
were not treated as repository content.

**Method:** `size`, `nm --size-sort`, `scripts/payload_audit.py --binary`,
an exact normalized 8-line clone scan over first-party `src/**/*.c`, and a
read-only `openai/gpt-6.2-sol` audit of gX-owned tool/editor UI. Symbol sizes
below are retained-size estimates; none is a post-refactor measurement.

**Verdict:** no P0 and no current payload failure after the lean guards. Four
low-risk P1 reuse slices can recover an estimated **5–6 KiB** of payload plus
**~1.5 KiB** of BSS, enough to restore a useful reserve. The first slice alone
(the shared V2 preset codec) is estimated at **2.3–2.6 KiB**, roughly the
current headroom.

## P1 — recommended first slices

| # | Finding | Evidence | Estimated recovery | Contract to pin |
| --- | --- | --- | ---: | --- |
| 1 | Background and Postprocess keep two identical V2 preset codecs. | `src/renderer/background/schema.c:138-218`; `src/renderer/postprocess/schema.c:132-205`. Both macros expand against the same `gX_RenBG_ParamV2`. Retained symbols: `write_V2_param` **1,175 B**, `pp_write_V2_param` **1,175 B**, `read_V2_param` **1,465 B**, `pp_read_V2_param` **1,465 B**. | **2.3–2.6 KiB payload** | Share `gX_RendererSchema_WriteParamV2` / `ReadParamV2` from one `schema_json.c`. Preserve field order (`constant`, `defaultvalue`, `velocity`, `acceleration`, `oscillators/osc[0..1]`), missing-field fallback, and both oscillators. `gfx-background-check`, `gfx-pp-check`, plus a `--test-only` legacy round trip. |
| 2 | Five editors repeat the same bounded JSON-file scan. | `src/tools/background/background_editor.cpp:80`; `src/tools/sky/sky_editor.cpp:90`; `src/tools/physics/physics_editor.cpp:302`; `src/tools/textwriter/textwriter_editor.cpp:81`; `src/tools/synth/wavetable_editor.cpp:89`. Each retains a **211 B** list/filter/truncate loop. | **0.7–0.8 KiB payload** | Add one `gX_File_Directory_ListFiltered` helper. Preserve enumeration order, cap-before-filter behavior, exact `.json` suffix, 127-byte truncation and empty/error results. The five editor gates pin the surfaces; add a focused scan fixture. |
| 3 | The GFX preset picker keeps a temporary item array in BSS. | `src/tools/gfx/gfx_editor.cpp:1538` keeps `static gX_EditorPickerItem items[GX_GFX_PRESET_MAX]` (96 × 16 B). `src/tools/editor/editor_picker.cpp:126-157` copies paths/labels synchronously; `src/tools/editor/editor_palette.cpp:41-69` already uses a stack array. | **~1.5 KiB BSS** (negligible payload) | Move the GFX array to the stack. Keep the synchronous-copy contract and deferred accept. `gfx-editor-layout-check`, `gfx-preset-external-check`, `editor-input-check`. |
| 4 | MaterialsLab and ShaderLab duplicate native builder chrome. | `src/gui/templates/materialslab.c:34,50,91`; `src/gui/templates/shaderlab.c:33,53,97`. The shadow and Back symbols alone duplicate **352 B**; the two **529 B** card bodies differ mainly in fragment shader and uniforms. | **0.3 KiB** for shadow/Back; **0.6–0.8 KiB** with shared cards | Share shadow/Back first. Preserve shader/uniform values, element order, text placement, focus clear and title refresh. `editor-system-check`, `gui-layout-check`, and both-lab captures including Back. |

## P2 — later, lower-risk slices

| # | Finding | Evidence | Estimated recovery | Contract to pin |
| --- | --- | --- | ---: | --- |
| 5 | Standalone preset lists repeat the child/select/path-join loop. | Background `:146`, Sky `:210`, Physics `:586`, Textwriter `:179`, Wavetable `:280` (files above). | **0.25–0.55 KiB** | Share list drawing/selection; leave load/save/refresh with the caller. Preserve widget IDs, child sizes, immediate load-on-select, status. Five editor gates plus a 175% row-click. |
| 6 | JSON tuple primitives beyond V2 are duplicated. | `background/schema.c:55-132`; `postprocess/schema.c:53-128`; GFX editor camera/material readers at `gfx_editor.cpp:1117,1188,1575-1603`. Two V4 readers retain **217 B** each. | **0.2–0.5 KiB** | Share matching writers/readers only; GFX camera/material readers enforce exact lengths and validation the preset readers do not. `gfx-background-check`, `gfx-pp-check`, `gfx-camera-render-check`, `gfx-material-asset-check`. |
| 7 | Three renderer shader loaders are exact copies. | `src/renderer/gfx/particle.c:62`, `splat.c:62`, `weather.c:60`; each retains a **182 B** identical fopen/seek/malloc/read/NUL routine. Oracle/CSS/shader-compiler variants have different contracts and stay separate. | **0.3–0.35 KiB** | Add one `gX_File_ReadText` with ownership/termination/fallback preserved. `splat-check`, `particle-velocity-check`, snowfall/rain/fog-sprite gates. |
| 8 | Checkbox/undo plumbing repeats temp/copy-back blocks. | `gfx_editor.cpp:9605-9621,10817-10847`; `physics_editor.cpp:379` already has an adapter; history push duplicates a **108 B** body at `gfx_editor.cpp:3519,3705`. | **0.2–0.7 KiB** | Bind direct `gX_I1` fields where safe; keep setters/side effects explicit. Preserve UI tiers, IDs and persisted values. `gfx-ui-domains-check`, `gfx-feature-editor-map-check`, `gfx-editor-layout-check`; undo needs `gfx-snapshot-check`. |

## Lower-confidence / maintenance-only

- **Blend save/restore:** 12+ sites hand-save `BLEND_SRC/DST/EQUATION` before a
  local override. A lightweight `gX_RHI_BlendState` push/pop could recover an
  estimated 0.5–1 KiB, but the sites differ on alpha/equation and enable state;
  measure before recommending.
- **Fullscreen helper adoption:** `fullscreen_pass.c` exists and is used by
  eight sites, while ~18 files still hand-roll BeginTexture/BeginShader/quad/
  End. The helper is out-of-line, so simple call-site replacement may not
  shrink the binary. Report-only until measured.
- **Color-code bilinear math** in `color_code_tv.c` and `color_code_tests.c` is
  duplicated, but the test TU is dropped by `--gc-sections` in lean; no linked
  saving. Maintenance-only.
- **Motion Path panels** (`gfx_editor.cpp:10989,11170`) look similar but differ
  in point-light eligibility, tiers and focus hooks. Merging whole panels is
  higher risk and not recommended without both-object coverage.

## Confirmed clean / already reused

- `gfx_ui_section`, UI tier/scale helpers, schema descriptors and the
  `gX_File_Directory` list already centralize the common UI/data shapes.
- No retained dead editor panel was verified; grid/bounds/skeleton/marker
  controls repeat but are all reachable entry points, so deletion recovers
  **0 B**.
- Vendored Dear ImGui and raylib are out of scope: they are compiled with
  their own size settings and are not ours to rewrite. The audit targets
  gX-owned call sites only.
- No source, gate, threshold, default or removal behavior changes in this
  report.

## Recommended order

1. Shared V2 preset codec (largest, lowest-risk payload recovery).
2. Bounded editor file scan (small helper, five call sites).
3. GFX picker stack array (BSS headroom, no behavior change).
4. Lab shadow/Back chrome, then shared cards only if captures stay exact.
5. P2 slices measured one at a time; keep every slice separate and signed,
   with `make lean` before/after and the named gates.

## Implemented slice — shared param codec (2026-12-04)

The first slice landed: Scalar/V2/V3/V4/Color JSON add-get and the
Background/Postprocess param writers/readers now live once in
`src/renderer/param_json.c` and `param_json.h`. Both schema files alias to
the shared codec. A native round trip covers V2 with both oscillators and a
missing-field fallback; the source contract pins the shared field names and
alias wiring.

Measured lean before/after:

- payload **4,192,111 -> 4,185,583 B** (**6,528 B recovered**)
- headroom **2,193 -> 8,721 B**
- BSS unchanged at **2,704,128 B** (+872 B)

`--test-only`, `gfx-background-check` and `gfx-pp-check` pass. The remaining
P1/P2 candidates in the table above are still open.

### Shared bounded editor file scan (2026-12-04)

The five standalone preset scans (plus the optional Camera Rail copy) now call
`gX_File_Directory_ListSuffix`. The helper preserves listing order, exact-case
suffix matching, capacity truncation and the 127-byte NUL name cap. Five editor
gates pass; `test_file_directory_contract.py` pins the shared call sites.

Measured lean after the slice:

- payload **4,185,583 -> 4,185,135 B** (**448 B recovered**)
- headroom **8,721 -> 9,169 B**
- BSS unchanged at **2,704,128 B** (+872 B)

The smaller-than-estimated saving reflects linker folding of the previous
copies; it remains a net win and removes six duplicate loops.

### Shared tool UI list and status (2026-12-04)

The five standalone editors plus Camera Rail now share
`gX_Tools_UI_PresetList` (child/empty/selectable draw) and
`gX_Tools_UI_Status` (bounded `vsnprintf`). Path joins, load calls,
Refresh/Reload and status text stay with each editor, so the inline-list
workflow is unchanged.

Measured lean after the slice:

- payload **4,185,135 -> 4,184,687 B** (**448 B recovered**)
- headroom **9,169 -> 9,617 B**
- BSS unchanged at **2,704,128 B** (+872 B)

Five editor gates and `test_tools_ui_contract.py` pass.

### GFX picker stack scratch (2026-12-04)

`gfx_preset_picker_open` now keeps its 96-entry `gX_EditorPickerItem`
array on the stack. `gX_EditorPicker_Open` copies every path/label
synchronously, matching the existing command-palette pattern.

Measured BSS after the slice:

- BSS **2,704,128 -> 2,702,560 B** (**1,568 B recovered**)
- BSS headroom **872 -> 2,440 B**
- payload unchanged at **4,184,687 B** (+9,617 B)

`gfx-preset-external-check`, `gfx-editor-layout-check`,
`editor-input-check` and `gfx-editor-guide-check` pass.

### Shared text read (2026-12-04)

`gX_File_ReadText` replaces the three identical weather/particle/splat
fopen/seek/malloc/read/NUL helpers. Oracle, CSS and shader-compiler readers
keep their distinct contracts.

Measured lean after the slice:

- payload **4,184,687 -> 4,184,559 B** (**128 B recovered**)
- headroom **9,617 -> 9,745 B**
- BSS unchanged at **2,702,560 B** (+2,440 B)

The helper overhead consumed most of the three-copy saving, but the duplicate
read implementations are gone. `splat-check`, `particle-velocity-check`,
`snow-check`, `rain-check` and `fogsprite-check` pass.

### Shared lab shadow/Back chrome (2026-12-04)

ShaderLab and MaterialsLab now share `gX_GUI_Template_Lab_Shadow` and
`gX_GUI_Template_Lab_Back` from `src/gui/templates/lab_common.c`. The card
bodies remain separate because their fragment shaders and uniforms differ.

Measured lean after the slice:

- payload **4,184,559 -> 4,184,239 B** (**320 B recovered**)
- headroom **9,745 -> 10,065 B**
- BSS unchanged at **2,702,560 B** (+2,440 B)

MaterialsLab/ShaderLab open preview, close/reopen and title-return arms pass.
The gate's legacy-suite arm used editor index 8 (Rail) instead of 9 (GFX),
so the saved mask was never applied; the fixture was corrected and
`editor-system-check` now passes all panels arms.
