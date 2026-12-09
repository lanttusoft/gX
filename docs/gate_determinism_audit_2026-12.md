# Gate determinism audit — December 2026

<!-- [ai: GPT-6.2 Sol read-only audit; maintainer review pending.] -->

Read-only audit of the gate harness and the visual oracles it feeds. The
audit inspected source, the Makefile/gate manifest and retained evidence,
recomputed image metrics from the commit-time PNGs, and probed environment
construction with a mocked subprocess. It ran no GPU/display gates and
changed no repository files.

## Result

No P0 and no same-input product nondeterminism were established. The
confirmed finding is gate input drift: one matrix gate measured a product
feature through an undeclared user setting. Three further P1s are
source-confirmed harness gaps (launch-boundary cleaning, retry/replay scope,
cache-key coverage). The two long-standing Makefile-only visual failures
remain unproven as environmental: the retained evidence does not separate
fixture sensitivity from a real regression.

## P1 findings

### D1 — `console-cartridge` measured diffraction through PRISM-1

Status: fixed (see [Fix log](#fix-log)).

`scripts/cartridge_check.py` pins TAA off and diffraction explicitly, but
copied the worktree settings file through `audit.settings_preserved()`.
`consolePRISM1` is an ignored user setting; PRISM applies RGB565/Bayer
quantization and scanline/triad gains downstream of the console resolve
(`src/settings.c:610-630`, `src/renderer/renderer.c:806-850`,
`resources/shader/gfx_prism1.frag:43-67`). That intentionally changes which
diffraction pixels cross the gate's per-pixel cut.

Measured on 1024x768, 120 frames, shot 100, TAA off, fixed dt:

| Settings | `GX_CONSOLE_PRISM` | Mean delta | Max | Changed > 8 | Verdict |
|---|---|---|---|---|---|
| user (`consolePRISM1=1`) | 1 | 0.1076 | 65 | 0.136693% | FAIL (floor 0.2%) |
| user | 0 | 0.1343 | 72 | 0.222397% | PASS |
| clean | 1 | 0.1076 | 65 | 0.136693% | FAIL |
| clean | 0 | 0.1343 | 72 | 0.222397% | PASS |

The four actual failing gate pairs, including the sequential retry and the
run with the Reflect split stashed, decoded to identical images: 1,074 px /
0.136566%, mean 0.107686, max 64. Diffraction was present in both arms; the
gate was not measuring a disabled effect.

The smallest fix is the private console fixture plus explicit env pins at
the final launch boundary. Keep every floor. `console-prism` already owns
the PRISM-1 route; if diffraction under PRISM or SSAA becomes a requirement,
add a named arm rather than widening this threshold.

### D2 — the shared launch path can undo `clean=True`

Status: fixed for the environment boundary; capture provenance and scratch
isolation remain.

`scripts/audit_common.py:78-85,245-281,284-299` has two cleaning layers.
`scene_env(clean=True)` strips ambient hooks, but many probes then pass the
result to `run_scene(...)`, whose default `clean=False` calls `scene_env`
again. That second call starts from the ambient environment, so any key the
first pass removed is reintroduced. A mocked-child probe regained
`GX_CONSOLE_PRISM`, `GX_SHOT_FRAME` and other stripped hooks. With final
`clean=True`, the prefix filter still let `GX_CARTRIDGE_DIFFRACTION`,
`GX_RT_DUMP_FRAME`, `GX_GFX_PRESET_LOAD` and `GALLIUM_DRIVER` survive.

`scripts/console_ssaa_check.py:65-77` only sets `GX_CONSOLE_SSAA=1` in the
positive arm, so a contaminated baseline can compare SSAA against SSAA.
`scripts/gfx_shader_reload_check.py:35-49` and
`scripts/raymarch_reload_check.py:31-47` use the two-step form.

Fix direction: construct the child environment once from a small host
allowlist plus explicit arm inputs; make a prebuilt `scene_env` authoritative
when passed to `run_scene`; clean at the final boundary; set SSAA `0`/`1` in
the performance arms; assert the effective render extents in both.

Fixed (`192fb2c`): `scene_env()` returns a marked, complete
`SceneEnvironment`, and `run_scene()` uses it as-is instead of merging ambient
state again. The strip list now includes `GX_CARTRIDGE_`, `GX_RT_`,
`GX_GFX_PRESET_` and `GX_BENCHMARK_`. `console_ssaa_check.py` pins SSAA,
PRISM and grain to `0` in the baseline and toggles only SSAA in the positive
arm. Display-free tests cover the re-merge bug, the hook families and both
arms; the SSAA, core shader-reload and raymarch-reload gates pass with
deliberately poisoned ambient hooks. Effective-extent assertions and backend
provenance remain open.

### D3 — matrix retry/replay and scratch scope

Status: fixed.

`scripts/gfx_feature_matrix.py` captures the first pass inside a private
default-settings scope, but size/verdict retries run after that scope exits,
and replay commands are built outside it. Both entry points write fixed
filenames under `/tmp/opencode/fmatrix`; a concurrent run can replace them.
The verdict accepts a path that exists even when `capture_results` reports a
miss. `gui-matrix`/`gui-quick` share a fixed publication root
(`scripts/gui_audit.py`), and `temporal` can delete another run's bursts
(`scripts/gfx_temporal_check.py`).

Fix direction: one private run directory per invocation below `GX_SCRATCH`;
consume only current-run successful captures; keep the same fixture for
capture, retry and replay; retry a matched A/B when the control could have
drifted.

Fixed (`9185f4a`): every invocation creates its own `run-*` directory under
the requested output root, so a concurrent run cannot replace another run's
captures or controls. Captures, size/verdict retries and replay commands all
name the same deliberately missing `settings.json` fixture inside that run
directory; the report records the run directory and the missing seed. A
stale artifact from an earlier run can no longer satisfy a missing capture.
The quick matrix and full matrix pass.

Extended (`a2c1bb2`): `gui_audit.py` and `gfx_temporal_check.py` use the
shared `audit.fresh_output_root()` helper, so the GUI report and temporal
bursts are private per invocation and temporal can no longer delete another
run's label directories. The GUI matrix (18/18) and temporal gate pass; the
full matrix remains green. Per-run evidence is retained under the disposable
scratch roots; pruning/retention remains under the disk-budget workstream.

### D4 — cached summaries do not key the effective capture

Status: fixed.

`scripts/gfx_feature_matrix.py` accepts ambient `GX_SHOT_FRAME`, while
`scripts/audit_cache.py:52-65,209-218` excludes it from the environment
digest. A `GX_SHOT_FRAME` change or `GALLIUM_DRIVER` change did not change
the digest in the probe. An alternate `GX_SETTINGS_PATH` hashes the pathname,
not its contents. `scripts/audit_summary.py` keys before child setup, and its
JSON omits the resolved arm inputs.

The default local settings file is incidentally hashed through `resources/`,
so this did not cause the cartridge failure. The full `check-gpu` lane also
uses `--no-cache`. Fix direction: key reuse on a resolved input record
(settings content, effective overrides, seed, frame, backend identity); bypass
result caching when those inputs cannot be resolved.

Fixed (`dce6635`): `GX_SHOT_FRAME` is part of the environment digest again;
an external `GX_SETTINGS_PATH` contributes its bytes, or a missing sentinel;
and `GALLIUM_DRIVER`/`VK_ICD_FILENAMES` join the backend identity.
`GX_SCREENSHOT_DIR` stays ignored so per-run artifact paths do not churn the
cache. `CACHE_VERSION` is 6, and display-free tests pin frame, settings
content, backend and screenshot-path behavior.

Extended (`9aff17f`): every audit-summary gate record now carries
`settings_seed` (content hash, `default` or `missing`), `hardware`,
`resolved_env` (the non-secret allowlist, with `GX_SETTINGS_PATH_SHA256`
beside the path), and `cache_key`/`env_digest` for cached gates. A stored
verdict is now traceable to the effective capture inputs without publishing
the full process environment. The full matrix remains green.

### D5 — camera-render and primitive gate calibration

Status: fixed.

`docs/gfx_editor_size_audit_2026-12.md` records camera reference mean 6.533
and other-camera mean 24.737, a 3.79x contrast against a required 4x;
primitive mean 0.900 against a 1.0 floor while generation/trace checks
passed. `scripts/gfx_camera_render_check.py` compares different capture
paths with an acknowledged overlay/temporal mismatch.
`scripts/gfx_primitive_check.py` compares whole frames under copied
settings. The retained report does not establish either failure as purely
environmental.

Diagnosed on 2026-12-08 by rerunning both gates with
`audit.settings_preserved` replaced in-process by
`audit.engine_default_settings`; the user settings file was untouched. Both
failures reproduced with the same values, so neither is user-settings drift.

- Primitive: the hook still adds three primitives (cube 24, sphere 432,
  torus 432 vertices) and the frame visibly contains the new torus and cube.
  On the 1024x768 viewport crop the mean delta is 0.8999, max 103, and 1.366%
  of pixels change by more than 10. The 1.0 mean floor divides by large
  unchanged panel areas; this is metric sensitivity, not a missing
  primitive.
- Camera render: the absolute bands pass (reference mean 6.533 <= 10,
  outliers 0.040 <= 0.12), but the other camera is 24.737 and the matching
  view is 3.786x closer, just under the 4.0 contrast rule. This is marginal
  calibration, not an absolute mismatch.

Fix direction: match the camera sample stage, frame and scene ROI, retaining
both positive and wrong-camera controls. For primitives, pin the fixture and
measure the traced scene ROI (or a changed-pixel fraction) with a calibrated
floor, retaining the generation checks. Verify the controls still fail before
revisiting either threshold; do not widen the 4.0 contrast or 1.0 mean floor
without that evidence.

Fixed (`29d4925`): the camera reference now hides the shortcut footer along
with the side panels, matching the overlay-free render. The reference mean
drops from 6.533 to 4.37 while the other camera stays at 24.737, a 5.66x
contrast; the 4x rule and both absolute bands are unchanged. The primitive
gate captures the focus-mode scene crop and replaces the panel-diluted mean
with a changed-pixel floor (0.5% above a 10-level cut) plus a visible-max
control (32): measured 1.04% changed and max 103, with all three primitive
generation traces retained. Display-free contracts pin the synthetic no-op,
a visible patch, a sub-visible patch and the scene stage; both focused gates
and the full matrix pass.

## P2 findings

- GUI pixel/layout gates inherit settings and apply absolute ROIs without
  verifying the actual framebuffer size: `scripts/gui_theme_check.py`
  (2.0 theme delta, no fixed timestep), `scripts/gui_audit.py` (historical
  17/18 time-phase flake, already pins dt),
  `scripts/gui_effect_contrast_check.py` (AA 4.5 on absolute ROIs),
  `scripts/gfx_dock_layout_check.py` (absolute geometry and luma bands),
  `scripts/gfx_scene_smoke.py` (luma floors without a settings fixture; fixed
  `3421e83`). Hidden windows still undergo monitor-fit (`src/main_load.c`),
  and ImGui has a framebuffer scale (`src/tools/imgui/rlImGui.cpp`). Pin
  settings, logical size, dt and declared UI scale; verify the framebuffer
  before applying a fixed ROI.
  Fixed (`ef69654`): `gui_theme_check`, `gfx_dock_layout_check`, `gui_audit`,
  `gui_effect_contrast_check` and `gfx_scene_smoke` all build their complete
  child environment inside `engine_default_settings`. Focused results: theme
  PASS with a 41.76 high-contrast delta, dock scene 956x632 at 400,192,
  effect contrast 6/6 with an exact repeat, GUI matrix 18/18, scene smoke
  11/11. Fractional framebuffer/DPI verification and trace-derived ROIs
  remain open.
- `scripts/taa_resolve_acceptance_check.py` is a frame/state oracle, while
  `scripts/gfx_draw_acceptance_check.py` also checks `<1e-6` parity and
  selects dumps by filename. Require the current producer's exact
  frame/path/extent for each dump; keep the rejection arms. Fixed
  (`59cced5`): draw acceptance requires the
  `RT_DUMP: present frame=20 640x480 channels=4` record and exactly one
  current dump; the rejection arm still proves no marker or file is
  published. The TAA resolve oracle remains trace-based.
- Engine RNG defaults to wall time (`src/common/random.c:38-52`). The matrix
  seed is only for Python camera vantages, and neither the matrix base env
  nor `scripts/gfx_battle_check.py` supplies an engine seed. `temporal`
  already pins seed 1337 and fixed dt. Pin engine and effect seeds
  separately. Fixed (`719c078`): matrix captures, retries and replay commands
  pass `--seed 1337`, and every battle capture does the same. The quick
  matrix, battle gate and full matrix pass; per-effect seeds remain
  independent.
- Ordinary captures inherit a shared shader cache. `shader-cache`
  intentionally sequences cold/warm/corrupt/recovered runs, but its fixed
  root can collide with another invocation. Disable app shader caching for
  ordinary correctness arms or give each run a private declared cache.
  Fixed (`a043686`) for the dedicated gate: it creates a private run
  directory under its scratch base before the cold/warm/invalid/recovered
  arms, so a concurrent invocation cannot delete or reuse its cache.
  Measured cold 116.4 ms, warm 109.0 ms, frame diff 0.00, all invalidation
  and recovery arms pass. Ordinary captures still use the shared default
  cache; per-gate private caches remain open.
- Product watches use second-resolution mtimes and retry timing
  (`src/common/shader_compiler.c`). Console timestamps are real local time
  and can appear in slot labels (`src/gui/console_state.c:127-135`); PNG
  selection uses mtime. Pin `TZ`/locale for parsed evidence, normalize
  intentional timestamps and use captured-frame markers. Fixed (`5a5336a`):
  `scene_env()` forces `TZ=UTC`, `LC_ALL=C` and `LANG=C` in the child
  environment, with a contract test that overrides the ambient locale.
  Captured-frame markers and PNG mtime selection remain open.
- Bounded preset listings take backend enumeration order
  (`src/wrappers/file.c`); GFX sorts several visible lists after collection.
  No verdict was reproduced that depends on enumeration order. Use named
  assets or sort before truncation where order matters.

## Where explicit arms belong

- Console output: keep cartridge diffraction on the 320x240 Soft, Max,
  4x MSAA, TAA/PRISM/grain/SSAA-off fixture. Keep PRISM's scanline band
  1.15-1.9, RGB565 level bounds and exact repeat on its sharp fixture. Grain
  owns its flat-field gain and frame-animation control; SSAA owns
  320x240 vs 640x480->320x240, visible delta and high-frequency ratio. Add a
  named diffraction-under-PRISM/SSAA arm only if that becomes a requirement.
- TAA, quality and filtering: `gfx_temporal_check.py` already separates
  static, spin, Y2K, frame rate and velocity fallback; retain those budgets.
  Keep the provoked DOF fixture (0.0024 at default focal range vs 0.0319 at
  the tested range against a 0.005 floor). Keep filter-preset policy
  coverage and hold quality fixed in a separate filter-only arm.
- UI scale and performance: keep 100/125/150/175% text-fit arms and bind
  contrast ROIs to the declared scale. Keep PRISM/SSAA timing separate from
  deterministic pixel checks; run timing arms serially with matched warmup
  and alternating A/B order.

## Minimal determinism contract

1. Declare inputs per arm: scene, argv, binary/build identity, fixture ID and
   SHA-256 of exact settings seed bytes (or an explicit `missing` sentinel),
   effective key settings and an applied non-secret environment allowlist.
   Never publish raw user settings or the full environment.
2. Prove capture identity: engine/effect seeds, fixed timestep, requested and
   actual rendered frame, readiness mode, capture stage, extent and pixel
   hash. A requested frame number alone is insufficient; the capture path
   reads a previously presented frame and can defer or take a wall-clock
   escape.
3. Record the backend and isolate writable state: actual renderer/driver/API,
   hidden/onscreen mode, logical window, framebuffer, monitor bounds, DPI,
   app shader-cache mode, driver-cache policy and reload policy. Use fresh
   scratch per run, attempt and arm; share save/cache state only between
   explicitly ordered steps of one test.
4. Use one input record for execution, replay and caching. Pin the fixture
   once and reuse it across both arms and retries. Keep both attempt verdicts
   and artifact identities. Exact pixel repeats apply within the declared
   backend/profile; cross-driver acceptance keeps its numerical or
   route-specific assertions.

## Recommended slices

1. Fix `console-cartridge` locally. Keep the floors; verify the pinned
   fixture with PRISM enabled in the user file and with conflicting ambient
   hooks. Reuse the recorded failure and the existing console-fixture
   precedent.
2. Fix the launch boundary and capture provenance. The environment boundary
   is fixed (`192fb2c`); continue with matrix retry/replay and scratch
   isolation, then TAA/draw acceptance and the console performance baselines.
   Apply the same launch contract to focused Make targets and matrix dispatch.
3. Add a CPU-only contract test to the existing CPU runner. Mock the engine
   subprocess; poison ambient hooks, settings paths, prior artifacts and
   cache state. Assert matched resolved A/B/retry inputs, distinct run
   directories, failure on missing or wrong-frame artifacts, and cache
   invalidation when settings content, seed, frame or backend changes.
   Include a synthetic no-op A/B that must fail the current cartridge metric.
   This tests the harness without standing in for GPU validation.
4. Migrate high-risk visual fixtures first: camera-render, primitive, GUI
   contrast and fixed-ROI gates; address filename ordering, save labels and
   locale where they enter a verdict.

## Fix log

- `d3fe033`: `SETTINGS_EFFECTIVE` producer record and cartridge fixture
  verification; full matrix 26/26 in 480.7 s; Lean 4,186,543 B.
- `0748a6e`: bloom composite grading probes disable Neutral display via
  `GX_T_NEUTRAL`; bloom-audit uses strict export and passes 22/22 checks;
  full matrix 26/26 in 482.1 s; Lean 4,186,159 B.
- `a7fb358`: strict export for dof-resolution, fog-light, fogsprite, rain,
  snow, snowfall, splat and wireframe; full matrix 26/26 in 479.3 s.
- `2a3b995`: palette/dither/interlace/probe/mirror strict export; dither
  fixture enables FXAA and pins strength 4.0; full matrix 26/26 in 483.0 s.
- `c93b231`: GUI matrix uses strict screenshot export provenance; 18/18
  rows pass; full matrix 26/26 in 485.6 s.
- `164af04`: screenshot export provenance and strict matrix consumption;
  quick and full matrices pass (26/26, 483.9 s); Lean payload 4,186,127 B
  (8,177 B headroom).
- `df7eb2b`: contrast gate pins 1024x768/125% geometry and rejects mismatched
  captures; 6/6 rows pass; full matrix 26/26 in 479.3 s.
- `b92b1d4`: shader-cache gate strips/pins `GX_NO_SHADER_CACHE`; poisoned
  run passes; full matrix 26/26 in 489.7 s.
- `0b8ac9a`: matrix captures/retries use clean SceneEnvironment objects;
  wider hook strips; quick and full matrices pass (26/26, 496.6 s).
- `98bc56f`: battle and draw-acceptance environments are built inside the
  settings scope. Full matrix 26/26 with one `console-osd` first-attempt
  failure and a passing sequential retry (537.2 s), recorded as a retry.
- `a95f536`: honest dispatcher/cache provenance labels, literal published
  env allowlist, cache-hit identity and settings hash; full matrix 26/26 in
  479.5 s.
- `070724f`: completed-run pointers and report-driven GUI/GFX review
  consumers; GUI 18 cards, GFX 15 cards, full matrix 26/26 in 483.4 s.
- `a043686`: shader-cache gate uses a private run directory; cold/warm/
  invalid/recovered arms isolated; full matrix 26/26 in 485.1 s.
- `ef69654`: theme, dock-layout, GUI matrix and effect-contrast gates use
  `engine_default_settings`; all focused gates pass; full matrix 26/26 in
  484.9 s.
- `3421e83`: scene smoke builds its environment inside
  `engine_default_settings`; 11/11 PASS, full matrix 26/26 in 495.8 s.
- `59cced5`: draw acceptance requires the current present-dump producer
  record and exactly one dump; focused gate and full matrix pass (26/26,
  493.3 s).
- `719c078`: matrix captures/retries/replays and battle captures pass
  `--seed 1337`; quick matrix, battle and full matrix pass (26/26, 480.2 s).
- `5a5336a`: audit children force `TZ=UTC`, `LC_ALL=C`, `LANG=C`; contract
  test pins the override; full matrix 26/26 in 495.1 s.
- `29d4925`: camera reference hides the shortcut footer (reference 4.37,
  other 24.74, 5.66x); primitives measure the focus-mode scene crop by
  changed pixels (1.04%, max 103). Both focused gates and the full matrix
  pass (26/26, 500.5 s).
- D5 diagnostic (2026-12-08): both gates reproduce with engine-default
  settings; primitives change 1.37% of viewport pixels but average 0.900 over
  panel-heavy crops; the camera gate passes both absolute bands but misses
  the 4x contrast at 3.786x. No threshold changed.
- `9aff17f`: summary records carry settings seed, hardware, the resolved
  environment allowlist and cache key/env digest; full matrix 26/26 in
  497.8 s.
- `a2c1bb2`: GUI matrix and temporal gate use private run directories via
  `audit.fresh_output_root()`; GUI 18/18, temporal PASS, full matrix 26/26 in
  490.2 s.
- `9185f4a`: matrix runs use private `run-*` directories; captures, retries
  and replay commands share one missing settings fixture; the report records
  the run and seed; quick and full matrices pass (26/26, 485.2 s).
- `dce6635`: gate cache keys the capture frame, external settings content and
  backend overrides; the screenshot directory stays ignored; `CACHE_VERSION`
  is 6. Full matrix 26/26 in 499.9 s.
- `192fb2c`: `scene_env()` returns a complete `SceneEnvironment`;
  `run_scene()` no longer re-merges ambient hooks; the strip list covers
  cartridge/capture/preset/benchmark hooks; `console-ssaa` pins both arms.
  Full matrix 26/26 in 486.7 s.
- `754e4ec`: `console-cartridge` now uses `audit.console_settings()` and pins
  `GX_CONSOLE_PRISM`, `GX_CONSOLE_GRAIN` and `GX_CONSOLE_SSAA` to `0` at the
  launch boundary. All diffraction floors are unchanged; a failure now
  prints the changed-pixel percentage. Verified with the local user settings
  and with an ambient `GX_CONSOLE_PRISM=1` hook. Full matrix restored to
  26/26 in 484.9 s.

## Follow-up audit — 2026-12-08

Two read-only GPT-6.2 Sol audits at `8c7efee` reviewed the private-run
evidence handoff and the remaining determinism risks. They found no new
same-input renderer nondeterminism, but did find two P1 harness issues.

### F1 — private runs broke the review handoff (fixed `070724f`)

The GUI scoreboard and both visual reviewers still read the base output
directory, while the producers now write `run-*/gui_matrix.md` or
`run-*/report.json`. GUI review also expected `baseline.png` at the run root
although the baseline stayed in `raw/`, and the GFX filename scan omitted
shared `_control_*` captures.

Fixed: the GUI and GFX matrix producers publish atomic
`latest.json`/`latest-full.json`/`latest-quick.json` pointers and copy the
GUI baseline beside the templates. The scoreboard consumes the child's exact
`GUI_MATRIX_REPORT`, and both reviewers resolve the completed run and read
its report. GFX cards use the report's `off_capture`/`on_capture` paths.
Integration produced 18 GUI cards and 15 GFX cards, including shared
controls; the full matrix remains green.

### F2 — summary provenance describes the dispatcher, not the engine (partially fixed `a95f536`)

`audit_summary.py` records the parent environment, settings seed, locale and
seed as if they were the engine's effective inputs; a cache hit returns
almost none of those fields; `resolved_environment()` publishes raw values
for whole `GX_`/`AUDIT_` prefixes; and host hardware probing does not prove
which backend a gate actually selected. The fact that `GX_SETTINGS_PATH` is
unset does not mean the engine used defaults, because it may read
`resources/settings.json`.

Fixed (`a95f536`): summary fields are now `parent_settings_seed`,
`host_hardware`, `published_env`, `provenance_source` and
`dispatcher_env_digest`; `settings_seed_digest` distinguishes `unset` from
`missing`; `published_environment` uses a literal safe allowlist and only a
settings hash; cache hits retain the key, digest, hardware and original
`when`. A dispatcher miss→hit probe produced the expected `dispatcher` and
`cache` records. The settings producer record landed at `d3fe033`:
`SETTINGS_EFFECTIVE` records source, extents, UI scale/level, theme, console
toggles and filter, and the cartridge gate verifies its private fixture.
Backend effective provenance and external resource/display-profile
fingerprinting remain open.

### Remaining P2 after the follow-up

- Frame identity can still drift without a failed launch: the capture reads
  the previously presented frame, may defer, and has a wall-clock escape.
  Fixed (`164af04`): `gX_TakeScreenShot` returns success, `SCREENSHOT_FILE`
  records the written extent, and `SCREENSHOT_EXPORT` records
  requested/rendered frame, stage, path, extent, acceptance and readiness.
  The feature matrix consumes it strictly and rejects missing, rejected,
  deferred, wrong-size or wrong-path exports. The GUI matrix now does the
  same (`c93b231`); palette/dither/interlace/probe/mirror now use strict export too (`2a3b995`), and the dither gate enables FXAA with strength 4.0 so its modes are measurable. Eight more pooled gates use strict export
  (`a7fb358`): dof-resolution, fog-light, fogsprite, rain, snow, snowfall,
  splat and wireframe. Material-maps stays non-strict because its detail
  captures legitimately defer to model readiness. Bloom-audit’s composite
  vignette/saturation/contrast probes were inert because Neutral display
  deliberately skips grading. A `GX_T_NEUTRAL` debug hook now disables
  Neutral for those probes (exposure keeps it), and bloom-audit uses strict
  export too (`0748a6e`); all 22 checks pass. Material-maps remains the only
  non-strict pool because its detail captures defer to model readiness.
- `gui_effect_contrast_check` now pins the logical 1024x768 capture and 125%
  UI scale and rejects a wrong extent, out-of-bounds cursor or ROI before
  slicing (`df7eb2b`); all 6/6 rows pass. Fractional framebuffer/DPI coverage
  remains open.
- Matrix captures and retries now use clean `SceneEnvironment` objects
  (`0b8ac9a`), and the strip list covers `GX_TRANSITION_`, `GX_GFX_`,
  `GX_PP_`, `GX_DRAW_` and `GX_SHOT_READY_FRAMES`. Fixed-dt remains open
  because the matrix floors were calibrated without it; add it only with a
  fresh calibration. Battle and draw acceptance already build inside the
  settings scope (`98bc56f`).
- The dedicated shader-cache gate can be disabled by ambient
  `GX_NO_SHADER_CACHE=1`. Fixed (`b92b1d4`): the hook is stripped from the
  child environment and the gate pins it to `0`; a poisoned run passes.
  Ordinary per-gate private caches remain open.
- Cache v6 still does not key monitor geometry/DPI or external resource
  bytes, and the opt-in PNG pool fingerprint has the same gap.
- Private GUI/matrix/temporal roots are outside dispatcher scratch cleanup;
  retention is a policy decision. GUI layout at 175% still has a fixed
  output collision.
- Preset enumeration can drift only at the bounded-capacity edge; no audited
  verdict depended on it. Treat source sorting as a product choice.

Coverage note: the 26-gate admission lane does not include the feature/GUI
matrix, temporal, shader-cache, theme, dock, contrast, scene-smoke,
draw/TAA acceptance, camera or primitive oracles. Camera and primitive are
registered in `gates.toml`, so “Makefile-only” is stale for them; promoting
a focused oracle into admission remains a maintainer decision.

## Evidence

- Retained PRISM isolation captures:
  `.git/gx-workstreams/rescue-20261208T160608Z-cartridge-prism-determinism/`.
- Retained matrix failure and baseline reproductions:
  `.git/gx-workstreams/rescue-20261208T160141Z-reflect-panel/`.
- Retained cartridge gate PNGs: `/tmp/opencode/run_j1m8ezps`,
  `/tmp/opencode/run_81x_yj53`.
- D5 clean-settings diagnostics and primitive captures:
  `.git/gx-workstreams/rescue-20261208T174207Z-d5-diagnostic/`.
- D5 calibrated gate logs: `/tmp/opencode/camera-render-calibrated.log`,
  `/tmp/opencode/primitive-calibrated.log`.
