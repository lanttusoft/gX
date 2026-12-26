# Scene image samples

<!-- [ai: idea=GX-I314] deterministic /samples image set for aesthetic review, including GPT-6.3 Astra inspection. -->

`scripts/scene_image_sampler.py` captures a deterministic multi-scene image
set for aesthetic analysis. It is a read-only visual evidence tool: it does
not change engine defaults, presets, quality policy, the gate matrix, plans,
receipts or Lean budgets, and its output is private scratch/evidence rather
than a shipped resource or promotional asset claim.

The sample set is designed to be examined by a visual reviewer such as
GPT-6.3 Astra: each run writes native-resolution PNGs in `samples/`, a
machine-readable `manifest.json` with hashes and capture metadata, a
human-readable `index.md` table, and a labelled `contact_sheet.png` overview.

## Usage

```bash
# Default full matrix under /tmp/opencode/samples/run-<id>/
DISPLAY=:1 python3 scripts/scene_image_sampler.py

# Focused subset (ids or categories: scene, gui-template)
DISPLAY=:1 python3 scripts/scene_image_sampler.py \
  --only title,gfx-showcase,gfx-editor

# Custom theme / UI scale / resolution
DISPLAY=:1 python3 scripts/scene_image_sampler.py \
  --theme resources/style/theme_high_contrast.json \
  --ui-level basic --ui-scale 1.25 --width 1024 --height 768

# Display-free artifact/filter self-test
python3 scripts/scene_image_sampler.py --self-test
```

Options:

- `--output DIR` / `--out DIR` (default `/tmp/opencode/samples`): run root;
  each invocation creates a fresh `run-<id>` directory and updates
  `RUN_ROOT/latest.json` to point at it.
- `--only` / `--skip`: comma-separated sample ids or categories
  (`scene`, `gui-template`).
- `--width`, `--height` (default `1024x768`), `--fps` (60), `--frame` (120).
- `--theme PATH`: optional theme JSON path passed as `GX_GUI_THEME`.
- `--ui-level basic|advanced|expert` (default `advanced`).
- `--ui-scale 1.0..1.75`: optional native UI scale (`GX_UI_SCALE`).
- `--jobs` (4), `--timeout` (120 seconds per capture).
- `--self-test`: pure artifact, filter and manifest checks without a display.

## Output layout

```text
RUN_ROOT/
  latest.json                  pointer to the newest run and its index.md
  run-<id>/
    samples/<id>.png           native-resolution deterministic captures
    manifest.json              schema=1, kind=gx-scene-image-samples
    index.md                   sample table and review notes
    contact_sheet.png          labelled overview grid
```

`manifest.json` records the binary path/sha256/size, git commit/tree and
tracked-dirty state, capture fixture settings, and per-sample id, label,
category, group, expected state, description, scene flag, view-specific
environment overrides, relative image path, sha256, byte size, dimensions,
mean luma and `all_black` flag. No settings file is read from or written to
the user's `resources/settings.json`.

The contact sheet is grouped into sections (scenes, overlays, editors, native
GUI templates, diagnostic/fixture templates), and `index.md` links each PNG
and labels its group/expected state so presentational captures and diagnostic
or placeholder samples are not confused:

- `presentation` — main scene/showcase presentation;
- `overlay` — pause, message, dialog or debug overlay;
- `editor` — editor host/panel presentation;
- `template-preview` — native template preview;
- `diagnostic-fixture` / `diagnostic-stress` / `fallback-preview` —
  diagnostic, stress or unavailable-preview fixtures;
- `expected-blank` — intentionally blank host template (`SCENE`).

## Default view matrix

Scene and overlay views (`category: scene`):

| Id | Capture |
|---|---|
| `title` | TitleGX main menu over the title scene (`--title`) |
| `title-escape-menu` | EscapeMenu pause overlay over the GFX showcase (`--gfx` + `GX_GUI_SHOW_MENU=1`) |
| `gfx-showcase` | GFX renderer showcase (`--gfx`) |
| `gfx-editor` | GFX editor panels over the live showcase (`GX_TOOLS_OPEN=gfx`) |
| `gui-editor` | Native GUI editor host over the title (`GX_TOOLS_OPEN=editor`) |
| `background` | Procedural background renderer (`--background`) |
| `raymarch` | Raymarch terrain/cloud scene (`--raymarch`) |
| `battle` | Battle scene with default HUD (`--battle`) |

Native GUI template views (`category: gui-template`) force every registered
template named by `gX_GUI_TEMPLATE` in `src/gui/enum.h` onto canvas 2 over
`--title` via `GX_GUI_TEMPLATE_FORCE`: `EXAMPLE`, `DEMO`, `DEMO2`, `SCENE`,
`MESSAGE`, `DIALOG`, `ESCAPEMENU`, `DEBUGDISPLAY`, `SETTINGS`, `TITLEGX`,
`SDFT`, `GUITESTER`, `GUIEDITOR`, `THEMLAB`, `MATERIALSLAB`, `SHADERLAB`,
`VIEWPORTGRID`, `SYNTHVIS_KEYBOARD`. `gui-template-scene` is an intentionally
blank host template and must not be treated as a renderer failure.

## Determinism

Every capture runs with the same fixture controls:

- engine defaults from a private missing settings path (`engine_default_settings`),
  with `GX_NO_SETTINGS_SAVE=1`;
- hidden audit window (`GX_AUDIT_WINDOW=hidden`) unless the caller opts into
  `GX_AUDIT_ONSCREEN=1`, fixed `GX_FIXED_DT=0.0166666667`, 60 target fps and
  screenshot frame 120 (about two seconds of fixed-dt simulation);
- `GX_SKIP_TESTS=1`, `GX_TOUR=0`, UTC timezone and `C` locale;
- a synthetic parked pointer at `(2, 2)` (`GX_AI_INPUT`) so ambient desktop
  hover cannot alter menu/template highlights;
- clean hooked environment (ambient `GX_GUI_*`, `GX_TOOLS_*` etc. stripped
  per run), with explicit view overrides;
- `GX_DOCK_DISABLE=1` on the editor host views so the capture stays at the
  requested 1024x768 instead of the docked 1365x768 window width;
- theme, UI level and UI scale recorded in the manifest and index.

## Review handoff

For a GPT-6.3 Astra or human review, point the reviewer at the run's
`samples/` directory, `manifest.json`, `index.md` and `contact_sheet.png`.
Review lenses suggested in the index are composition and hierarchy,
typography/readability, color/contrast, layout balance, scene/renderer
coverage, and consistency across overlays, editors and templates. Sample
output is advisory aesthetic evidence only; it does not fail a gate, certify a
build, authorize publish or replace the dedicated GUI/GFX gates.
