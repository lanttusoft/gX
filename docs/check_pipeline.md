# Check pipeline measurement

<!-- [ai: GX-I184 check-plan/check-profile first slice.] -->

`make check` is still the admission target; these tools are report-only and do
not remove, cache or reorder gates.

## Developer changed lane

```bash
make check-changed BASE=HEAD TIER=quick
make check-changed BASE=origin/main AUDIT_JOBS=2
```

`check-changed` runs the CPU contracts plus the gates affected by paths changed
since an explicit merge base. It is **developer-only and partial**: it is never
admission or platinum evidence. Committed, staged and unstaged paths are
collected separately; untracked files are excluded by default so local presets
and screenshots do not select the render matrix. Set
`CHECK_CHANGED_UNTRACKED=1` to include them, `CHECK_CHANGED_CACHE=0` to force a
fresh gate run, and `GATE_EVIDENCE=...` for an observational stamp. A shared
harness change or an unmapped build input still selects the conservative full
set.

<!-- [ai: idea=GX-I271] report-only verification advice (lean-bump-advice pattern). -->
## Verification advice (report-only)

```bash
make verify-advice STAGE=commit BASE=origin/main
STAGE=push ADVICE_JSON=1 make verify-advice BASE=origin/main
python3 scripts/verify_advice.py --files src/renderer/gfx/taa.c --stage commit --json
```

`verify-advice` (modeled on `lean-bump-advice`) is a report-only decision aid.
It combines the changed-gate planner, `gate_capabilities` probes and the
`gates.py plan` context to classify touched surfaces and print a
`VERIFY_ADVICE: report only` decision report (`no-op`, `docs-review`,
`focused`, `integration`, `admission`, `full-matrix`) with the selected
gates/requirements, recommended and escalation
commands, and cautions (HEAD-only scope, untracked policy, conservative
shared-harness expansion, predicted `BLOCKED`/`SKIP` gates, missing
proof/display prerequisites, verification-infrastructure/real-lane reminders,
and release/certification boundaries). `STAGE` is one of `edit`, `commit`,
`push`, `published`, `release`; `TIER` selects the planner tier; pass an
explicit `BASE` for committed branch work or `--files` for anticipated paths.
It never builds, runs gates, edits files/caps/baselines/receipts. The output is
guidance, not PASS evidence; follow it with `plan-changed`/`env-preview`,
focused gates, `check-fast`, `check` or `check-all` as advised.

<!-- [ai: idea=GX-I281] report-only gate importance/relevance inventory. -->
## Gate importance and relevance (advisory)

```bash
make gate-importance
make gate-importance PATHS=src/renderer/gfx/taa.c TIER=quick
make gate-importance CHANGED=origin/main
IMPORTANCE_JSON=1 make gate-importance RECEIPT=build/receipts/check-all.json
```

`scripts/gate_importance.py` joins the authoritative `gates.toml`,
`plans.toml`, `certificates.toml`, group/capability metadata and an optional
receipt with the separate advisory `gate_importance.toml` (`I0` critical,
`I1` high-value regression, `I2` feature witness, `I3` advisory/specialized;
`proposed` or `reviewed` status). It reports plan, certificate, group and
capability membership plus per-gate inputs, selection reasons, full-only gates
matched by changed paths but excluded by the requested tier, shared-harness
and unmapped-build-input flags, per-gate receipt timings and explicit
unclassified gates. The checked-in metadata is a bounded proposed sample (all
admission-plan gates, top timed gates, supersession pairs and representative
tooling/integrity/never-cache/mutation witnesses); every other gate stays
unclassified until evidence-based review. Gate importance levels are advisory
metadata, not a second selection engine: editing a label or leaving a gate
unclassified never changes gate selection, cache, plans, receipts or
certificates, and the tool never runs gates. Review importance levels with
mutation/coverage/cost evidence rather than pruning by intuition.

<!-- [ai: idea=GX-I270] advisory change-impact index pilot. -->
## Change-impact index (advisory)

```bash
make change-impact PATHS=src/renderer/gfx/schema.c
IMPACT_JSON=1 make change-impact PATHS=resources/shader/gfx_ssr.frag
make change-impact BASE=origin/main
make change-impact-check
```

`scripts/change_impact.py` looks up changed paths in `change_impact.toml` and
prints matched impact entries: matched paths, producer, deliberate regeneration
command, generated outputs, focused tests, curated gates, gate-required
capabilities, build profiles/profile capabilities derived from
`profiles.toml`, and triggered paired-update obligations. It is an advisory
pilot covering shader inventory, renderer `gfx` schema and tool registry; it
never builds, runs gates or commands, edits files, rewrites baselines or
changes selections. `gates.py plan` and `gates.toml` remain authoritative.
`change-impact-check` runs the display-free tests and the generated-doc drift
check; the generated change-impact-index document is
[`docs/change_impact_index.md`](change_impact_index.md).

<!-- [ai: idea=GX-I269] searchable code lookup index: aliases, hooks, fixtures. -->
## Code lookup index (advisory)

```bash
make code-lookup LOOKUP_QUERY=bloom
make code-lookup LOOKUP_HOOK=GX_T_SSR_MARCH_TRACE LOOKUP_JSON=1
python3 scripts/code_lookup.py --gate gfx-preset-external
python3 scripts/code_lookup.py --path schema.c
make code-lookup-check
```

`scripts/code_lookup.py` joins `gates.toml`, `plans.toml`, `tools.toml` and
Makefile targets into a searchable alias table (`docs/code_lookup_index.md`),
including non-lane aggregate targets, checked-in fixture locations/purposes,
duplicate source basenames and literal diagnostic-hook references/classes
(`docs/hook_inventory.md`). Hook classes are heuristic labels, not supported
setting contracts; `gates.toml`, `plans.toml` and execution evidence remain
authoritative. `code-lookup` and `code-lookup-check` are report-only:
`--write` regenerates only the two generated docs, and the display-free tests
are registered in the CPU test manifest.

<!-- [ai: idea=GX-I349] temporal-capture launch consolidation for paired gate states. -->
## Temporal capture launch consolidation

`scripts/transparent_shadow_check.py` pairs each shadow-off/on capture in one
debug-only `GX_TEMPORAL_CAPTURE` launch, extending the GX-I261 cutout-shadow
pilot to the transparent-shadow policy gate. The existing `GX_T_SHADOWS_FROM`
or `GX_T_POINT_SHADOWS_FROM` hook enables shadows after the off frame, and
`GX_T_AUTOEXPOSURE_RESET_FROM` replays cold auto-exposure adaptation before
the on frame. The runner checks the toggle/reset witnesses and temporal
manifest frame list, crops both captures with the producer dock viewport, and
still evaluates every baseline/glass and sun/point/layered assertion. The
default gate remains fresh: no cache, plan, receipt, gate membership or
strictness policy changed.

Measured on the same Debug binary/display: three-run median gate wall time
28.621 -> 20.577 s (-28.11%, -8.044 s), process count 14 -> 8 (12 -> 6
engine launches); stdout log sha256 was byte-identical
(`6ce66acbd844f367b0d09f5b92fa50c19edf038fbf64523a306071c1930ba1d2`) and
all 12 baseline-vs-paired captures were pixel-identical (max delta 0.0,
changed pixels 0).

<!-- [ai: idea=GX-I349] bounded parallel editor-input scenario launches. -->
## Parallel editor-input scenarios

`scripts/editor_input_check.py` submits its 58 independent engine launches
(45 scene `run()` probes and 13 `run_markup()` fixtures) to a bounded
`ThreadPoolExecutor` (`PARALLEL_JOBS = 4`, matching the default `CapturePool`
nested bound) and resolves every result in the original assertion order.
`ScenarioPool` rejects duplicate or unknown keys, and the unit contract pins
the ordered 58-key sequence, normalized launch arguments and negative controls
for changed actions, frames, scene, screenshot and paired replacements. Each
worker creates its own private missing `GX_SETTINGS_PATH` in a per-call
`SceneEnvironment` rather than mutating process-global `os.environ`,
preserving `engine_default_settings()` isolation and `clean=True` ambient-hook
stripping. Ambient editor-specific hooks (`GX_THEME_*`, `GX_SKY_*`,
`GX_WAVETABLE_*`, `GX_SYNTH_*`, `GX_BG_*`, `GX_PHYSICS_*`,
`GX_TEXTWRITER_*`) are stripped before explicit scenario overrides so
inherited save paths cannot race across parallel launches. Read-only reload,
solo and scene-response probes each share one fixture copy within their own
group so displayed-path pixels match the serial gate; save-writing fixtures
use private paths, and originals for saved-markup comparisons are captured
before workers start.

All scenario environments, actions, assertions, metrics, output order/text
and the strict fresh gate/plan/receipt/cache policy remain unchanged; the
check-fast recipe and outer display/GPU scheduler bounds are unchanged, while
this gate itself now issues up to four nested launches instead of one.

Measured on the clean Debug binary at `71b6339a`
(`520462540096b372103f3adc1a5dd4cc6e0a2c4a6f63b4e6fcfa4381d4d8c4f6`,
24,178,504 B)/display: three-run median gate wall time 142.975 -> 36.705 s
(-74.33%, -106.270 s), with the same 58 launches and 45 profile-instrumented
process events (the 13 `run_markup` processes remain direct, as before);
profiled process seconds median 105.404 -> 106.871 (+1.4% contention) show the
wall saving comes from overlap. Baseline logs and two of three parallel logs
were byte-identical
(`089a409ee6ab1bde1fbff5cabf66b31c0e6d7774deea21043b4a06dbc76a1f95`);
one parallel run passed with `reload-solo pixel_delta=0.064` (threshold 0.75)
and all other lines identical. A preserved-root parity run captured all eight
reload-solo and scene-response screenshots pixel-identically (1024x768, max
delta 0.0, 0 changed pixels), and polluted ambient-hook/save runs matched the
baseline log with no ambient files created.

<!-- [ai: idea=GX-I349] bounded parallel editor-host scenario launches. -->
## Parallel editor-host scenarios

`scripts/editor_host_check.py` runs its 28 independent engine scenarios through
a bounded `ThreadPoolExecutor` (`PARALLEL_JOBS = 4`, matching `CapturePool`'s
default nested bound) and resolves results in the original validation and print
order. Each pool worker uses a private per-call `SceneEnvironment` and private
missing `GX_SETTINGS_PATH`, strips ambient editor-specific save/state hooks and
ambient output hooks (`GX_LOG_FILE*`, `GX_GL_MESSAGE_EXPORT`, `GX_DUMP_SHADER`,
`GX_PROFILE_TRACE*`) before explicit overrides, and keeps state, preset, guest
asset, resize and capture paths distinct. The four timing-sensitive
`check_console_max` probes execute synchronously after `scenarios.wait()` drains
the pool so CPU contention cannot distort their relative 320x240 vs 1024x768
budgets; `check_console_resize` returns its metrics to the main thread so all
assertions, output order/text (except live measured `CONSOLE_MAX` values) and
the strict fresh gate/plan/receipt/cache policy remain unchanged.

Measured on the same Debug binary/display: three-run median gate wall time
71.721 -> 29.919 s (-58.28%, -41.802 s), with the same 33 launches and 33
profile-instrumented process events; profiled process seconds median
70.881 -> 73.328 (+3.45% contention) show the wall saving comes from overlap.
Normalized stdout was identical across all three baseline and three parallel
runs (only live `CONSOLE_MAX` millisecond values vary), and all 28 screenshot
tags match; image differences are confined to live top-bar FPS digits and the
temporary preset path text, outside gate assertions. A polluted ambient-hook
run passed with no ambient files created and identical normalized output.

<!-- [ai: idea=GX-I349] bounded parallel GUI-editor scenario launches. -->
## Parallel GUI-editor scenarios

`scripts/gui_editor_check.py` submits its 15 independent engine launches
(open/save, tools-markup, tour/tour-175, add, remove-undo, six disposable
markup action runs, host undo/redo and the shipped-markup guard) to a bounded
`ThreadPoolExecutor` (`PARALLEL_JOBS = 4`, matching `CapturePool`'s default
nested bound) and resolves every result in the original validation and print
order. The dependent `workflow-reopen` launch is submitted only after the
workflow save result and file have been validated. All fixture copies, shot
directories, pre-launch fixture reads (`shipped_hello`, `undo_before`,
`workflow_orig`, `nested_before`) and the guard-probe unlink happen before
workers start. Each worker strips ambient audit hooks plus GUI-editor
save/state and debug hooks (`GX_THEME`, `GX_THEME_*`, `GX_SKY_*`,
`GX_WAVETABLE_*`, `GX_SYNTH_*`, `GX_BG_*`, `GX_PHYSICS_*`,
`GX_TEXTWRITER_*`, `GX_DEBUG_*`, `GX_ASSERT_FATAL`, `GX_FORCE_BACKEND_FAIL`,
`GX_FRAME_WATCHDOG_*`), math dump (`GX_MATH_DUMP`) and output hooks
(`GX_LOG_*`, `GX_HDRDUMP_*`, `GX_GL_MESSAGE_EXPORT`, `GX_DUMP_SHADER`,
`GX_PROFILE_TRACE*`) before explicit scenario overrides, and injects a private
missing `GX_SETTINGS_PATH` per call without mutating `os.environ`. Settings
directory removal failures are reported instead of ignored and preserve any
primary engine/exception failure; nonzero engine exits are validated before
settings cleanup. The pool closes before guard-probe and temporary-root
cleanup; cleanup failures from close, probe unlink and temporary removal are
collected and reported, interrupts/primary exceptions propagate, and PASS is
printed only after cleanup succeeds. All 16 launches, actions, frames,
assertions, thresholds, output text and the strict fresh gate/plan/receipt/
cache policy remain unchanged.

`scripts/test_gui_editor_frames.py` grows 7 -> 24 tests: budgets/witnesses,
bounded pool concurrency/close/cancel/key validation, ambient hook stripping
with explicit overrides preserved, private/concurrent settings and helper
cleanup-failure semantics, main failure/close/unlink/interrupt cleanup order,
a mocked full successful `main()` recording the actual 16-key submission order,
workflow-reopen dependency, and submission-time fixture existence/uniqueness/
copy checks, plus an ordered normalized submission/setup/helper AST digest
and negative controls for launches, fixtures, late preparation, premature
workflow reopen and reversed cleanup order. Thirty-eight mutations fail the
unit suite. Two GPT-6.3 Astra read-only review agents over initial, fix and
final confirmation rounds finished clean with no remaining P0-P3.

Measured on the same clean Debug binary at `1911a213`
(`65150c98781ce8d38d76a8f4040e31b6e435c4e86b17278f2129b6e23c44db6b`,
24,176,912 B)/display: three-run median gate wall time 43.677 -> 12.829 s
(-30.848 s, -70.63%), with the same 16 launches and 16/16
profile-instrumented process events; profiled process seconds median
43.649 -> 44.902 (+2.87% contention) show the wall saving comes from overlap.
Gate stdout sha256
`ae45b57371711784ccafbc776bf9b0b84b39ec7514b38378b19cb92cfd474f04`
was byte-identical across all three baseline, three parallel and a heavily
polluted ambient-hook run (12.897 s), which created no ambient files. A
preserved-root parity run produced 10 byte-identical JSON artifacts and six
1024x768 action screenshots with max delta 0.0 and 0 changed pixels.

<!-- [ai: idea=GX-I349] bounded parallel color-decode scenario launches. -->
## Parallel color-decode scenarios

`scripts/gfx_color_decode_check.py` submits its 19 independent tasks (12 case
tasks covering sRGB mip probe, confinement, map metadata/cycle, model TRS,
preset compaction, preview labels, light promotion/wide/sparse and emissive
roundtrip, plus 7 color/data/factor HDR renders) to a bounded
`ThreadPoolExecutor` (`PARALLEL_JOBS = 4`, matching `CapturePool`'s default
nested bound) in a balanced order and resolves every result in the original
validation order. All 31 engine launches, commands, frame counts, timeouts,
assertions, thresholds and output text remain unchanged. Each `render()` call
writes its own `work/<tag>/input.json` and `hdr.bin` (the three confinement
renders included); all other cases already used unique folders, and the
shared color/data/factor fixture models are generated before workers start.
`scenario_env` wraps `audit.scene_env({}, clean=True)` and applies only the
additional scenario hook filtering (`GX_LOG_*`, `GX_HDRDUMP_*`, `GX_DEBUG_*`,
editor save/state prefixes, `GX_THEME`, explicit dump keys and the
`GX_*_DUMP` suffix) before explicit overrides, preserving `scene_env` defaults
(`GX_UI_LEVEL=advanced`, `GX_EDITOR_DEFAULT_SCENE=0`, etc.) and process
`os.environ`. The pool closes before temporary-root cleanup; close/temporary
cleanup failures are reported while preserving any active primary exception,
and validation/report writing/PASS run only after cleanup succeeds. All 31
launches, assertions, output and the strict fresh gate/plan/receipt/cache
policy remain unchanged.

`scripts/test_color_decode_contract.py` grows 13 -> 27 tests: pool
concurrency/close/cancel/keys, direct and full `scenario_env` hook stripping
with audit defaults and explicit overrides preserved, concurrent render
directories and command kwargs including the factor-only override, a mocked
full successful `main()` recording fixture paths/kwargs, model arguments,
19-task submission order and result order, fixture-before-submit and
cleanup-before-report/PASS order, cleanup failure and primary/double-failure
preservation, validation negative controls for repeat pixels, decoded roles,
factor values and mip metadata, and a normalized source AST manifest digest
with negative controls for frames, timeout, save-frame, fixed-DT and editor
argument changes. Thirty mutations fail the unit suite. Two GPT-6.3 Astra
read-only review agents over initial, fix and final confirmation rounds
finished clean with no remaining P0-P3.

Measured on the same clean Debug binary at `f44be549`
(`d63a07abbec7c57f71b14f5912be16667d1c75486a9e520223b6d5b72d06ad13`,
24,181,688 B)/display: three-run median gate wall time 42.644 -> 11.648 s
(-30.995 s, -72.68%), with the same 31 launches and 31/31
profile-instrumented process events; profiled process seconds median
42.450 -> 44.810 (+5.56% contention) show the wall saving comes from overlap.
Gate stdout sha256
`1d65dda03bc423e074eee2c7f8a70900a124465b0054538e2094666e9bbe35f9`
was byte-identical across all three baseline, three parallel and a heavily
polluted ambient-hook run (11.489 s), which created no ambient files. A
preserved-root parity run produced byte-identical stdout and `report.json`
(`e456d1eeb82bc037b76f9e5ff773bb743e6b2385c925cd5bb1eef5edabe53139`) and
identical final baseline `hdr.bin` vs after `confinement_symlink/hdr.bin`
(7,680,020 B).

<!-- [ai: idea=GX-I349] bounded parallel cutout-shadow pair launches. -->
## Parallel cutout-shadow scenarios

`scripts/cutout_shadow_check.py` submits all 10 independent temporal-capture
pair launches (sun/point x opaque/cutout/discard/albedo/cutout-repeat) to a
bounded `ThreadPoolExecutor` (`PARALLEL_JOBS = 4`, matching `CapturePool`'s
default nested bound) after prebuilding all fixture documents, and resolves
the pairs in the original sun-then-point validation order per mode. All 10
launches, tags, paths, temporal capture frames/toggle/reset hooks, fixtures,
frame counts, timeouts, assertions, thresholds, metrics and output text remain
unchanged. `scenario_env` wraps `audit.scene_env({}, clean=True)` and applies
only additional scenario hook filtering (`GX_LOG_*`, `GX_HDRDUMP_*`,
`GX_DEBUG_*`, editor save/state prefixes, `GX_THEME`, `GX_MATH_DUMP`,
`GX_HIZ_DUMP`, `GX_LABEL_DUMP`, `GX_PROFILE_DUMP`, any `GX_*_DUMP` suffix and
`GX_RAW_OUTPUT`) before explicit overrides, preserving `scene_env` defaults
(`GX_UI_LEVEL=advanced`, `GX_EDITOR_DEFAULT_SCENE=0`, `GX_SKIP_TESTS=1`,
`GX_NO_SETTINGS_SAVE=1`, `GX_AUDIT_WINDOW=hidden`) and process `os.environ`.
The pool closes before report writing/PASS and before `scratch_run` cleanup;
shutdown failures preserve active primary exceptions and report cleanup
errors. All assertions, output and the strict fresh gate/plan/receipt/cache
policy remain unchanged.

`scripts/test_cutout_shadow_check.py` grows 23 -> 33 tests: pool
concurrency/close/cancel/keys/default bound, direct and full `scenario_env`
hook stripping with audit defaults and explicit overrides preserved, ordered
10-key submission/result orchestration with distinct per-key marker images,
exact fixture/model/task argument and metric/mask/validation argument checks,
submission-before-result and sun-validation-before-point-result ordering,
failure cancel-on-shutdown/primary preservation, validation failure
cancellation without report/PASS, and a normalized source AST digest with
function-scoped negative controls for frames, timeout, editor argument,
fixed-DT and capture-every changes. Twenty-seven mutations fail the unit
suite. Two GPT-6.3 Astra read-only review agents over initial, fix and final
confirmation rounds finished clean with no remaining P0-P3.

Measured on the same clean Debug binary at `f44be549`
(`ab47545e96788cf7d9939e95b1d76905285f9e23dcc8a5bc8e4029001d09004e`,
24,179,296 B)/display: three-run median gate wall time 34.893 -> 11.261 s
(-23.632 s, -67.73%), with the same 10 launches and 10/10 profile-instrumented
process events; profiled process seconds median 33.651 -> 35.819 (+6.44%
contention) show the wall saving comes from overlap. Gate stdout sha256
`a3ce1eec433d98b602fdd82e0ad2ce81b5a81058f31a27a36f5d8cace01d140a`
was byte-identical across all three baseline, three parallel and a heavily
polluted ambient-hook run (11.392 s, including `GX_RAW_OUTPUT=1`), which
created no ambient files. A preserved-root parity run produced byte-identical
`report.json`, equal PASS output, the same 10 pair directories, and 20
captured screenshots with max delta 0.0 and 0 changed pixels.

<!-- [ai: idea=GX-I349] bounded parallel GFX editor layout scenarios. -->
## Parallel GFX editor layout scenarios

`scripts/gfx_editor_layout_check.py` submits its 16 independent engine launches
(four narrow/large layout probes, two asset-grid runs, two preset picker runs,
preset document and dirty-close probes, three dirty-mutation probes, two
workspace-switch probes and a 1600x900 layout probe) to a bounded
`ThreadPoolExecutor` (`PARALLEL_JOBS = 4`, matching `CapturePool`'s default
nested bound) and resolves and validates them in the original fixed order. All
16 launches, window sizes, scales, UI levels, frame budgets, flags, arguments,
assertions, thresholds and output text remain unchanged. `scenario_env` copies
`os.environ`, runs `audit.strip_hooks` plus additional scenario hook filtering
(`GX_BG_*`, `GX_CUBEMAP_*`, `GX_DEBUG_*`, `GX_HDRDUMP_*`, `GX_LOG_*`,
`GX_PHYSICS_*`, `GX_SKY_*`, `GX_SYNTH_*`, `GX_TEXTWRITER_*`, `GX_THEME_*`,
`GX_WAVETABLE_*`, listed output/diagnostic keys and any `GX_*_DUMP` suffix)
before injecting hidden-window/audit defaults (`GX_NO_SETTINGS_SAVE=1`,
`GX_SKIP_TESTS=1`, `GX_DOCK_DISABLE=1`, `GX_SCRIPT_STATE=0`) and explicit
per-scenario overrides. The pool closes in `finally` before the final
`resources/settings.json` snapshot; shutdown errors are reported and preserve
primary failures (including propagated base exceptions), and the settings
snapshot still runs during interrupted shutdown. All strict fresh gate/plan/
receipt/cache policy remains unchanged.

`scripts/test_gfx_editor_layout_frames.py` grows 7 -> 21 tests: budgets,
bounded pool concurrency/close/cancel/key validation, base default bound,
direct and full `scenario_env` ambient-hook stripping with explicit overrides
and inherited `GX_SCRIPT_STATE` isolation preserved, ordered 16-key submission
with complete task tuples, submission-before-result and validation-before-close
order, malformed grid/picker/document/close/mutation/switch log negative
controls, task/validation failure cancellation, settings mutation during
result resolution and during close, cleanup error preservation including
empty-message and BaseException paths plus interrupted-shutdown snapshot, and
a normalized source AST digest with function-scoped and module-assignment
negative controls. Thirty-four mutations fail the unit suite. Two GPT-6.3
Astra read-only review agents over initial, fix and final confirmation rounds
finished clean with no remaining P0-P3.

Measured on the same clean Debug binary at `f44be549`
(`007119122e585aa5dd217cd524d3b74683c241fc0df195658bbf9045f5ceecb8`,
24,182,488 B)/display: three-run median gate wall time 31.671 -> 10.035 s
(-21.637 s, -68.32%), with the same 16 launches and 16/16
profile-instrumented process events; profiled process seconds median
31.627 -> 37.852 (+19.68% contention) show the wall saving comes from overlap.
Gate stdout sha256
`7420f2286c432fe921fad06de7720abf7c585aa509262efdb8247a2ad3b498db`
was byte-identical across all three baseline, three parallel and a heavily
polluted ambient-hook run (9.909 s, including `GX_RAW_OUTPUT=1`,
`GX_CUBEMAP_HDR_*` and `GX_SCRIPT_STATE`), which created no ambient files or
`save/script_state.json`. `resources/settings.json` remained unchanged.

<!-- [ai: idea=GX-I349] bounded parallel water-wade scenario launches. -->
## Parallel water-wade scenarios

`scripts/water_wade_check.py` submits all nine independent wade launches
(30/60/120/240 fps inside-pool traces, outside-pool trace, repeat pair and
audio enabled/disabled pair) to a bounded `ThreadPoolExecutor`
(`PARALLEL_JOBS = 4`, matching `CapturePool`'s default nested bound), ordered
longest-first for overlap, and resolves and validates results in the original
launch order. All nine launch tuples, paths/tags, frame counts (`fps + 2`),
fixed-dt/duration/start/end/z values, audio flags, window size,
`--gfx-editor` argument, timeout, assertions, report schema and PASS/FAIL text
remain unchanged. `scenario_env` wraps `audit.scene_env({}, clean=True)`,
strips additional ambient hook prefixes/keys (`GX_BG_*`, `GX_CUBEMAP_*`,
`GX_DEBUG_*`, `GX_HDRDUMP_*`, `GX_LOG_*`, `GX_PHYSICS_*`, `GX_SKY_*`,
`GX_SYNTH_*`, `GX_TEXTWRITER_*`, `GX_THEME_*`, `GX_WATER_*`, `GX_WAVETABLE_*`,
listed output keys and any `GX_*_DUMP` suffix), forces `GX_SCRIPT_STATE=0` and
applies explicit overrides without mutating `os.environ`. `settings_preserved()`
remains around the run; `ScenarioPool` closes in `finally` before
`report.json`/PASS, cancels pending work on failure, reports shutdown errors
while preserving primary exceptions and falls back to the exception type for
empty messages. Strict fresh gate/plan/receipt/cache policy remains unchanged.

`scripts/test_water_wade_check.py` grows 5 -> 20 tests: parallel constants and
exact nine-task manifest/order, pool concurrency/close/cancel/default
bound/key validation, direct and full `scenario_env` ambient-hook stripping
with overrides, `GX_SCRIPT_STATE` isolation and full `os.environ` snapshot
immutability, exact `run_case` fixture/log/env/command/audio arguments and
error propagation, mocked full `checks()` recording all submissions before
ordered results, validation-before-close and report-after-close ordering,
every validation predicate negative control, task/validation cancellation,
cleanup error and empty-message/base-exception preservation, source-wiring
negative control, and a normalized top-level AST source digest (including
imports and the main guard) with function/module-assignment negative controls
including main-guard removal. Forty-three mutations fail the unit suite. Two
GPT-6.3 Astra read-only review agents over initial, fix and final confirmation
rounds finished clean with no remaining P0-P3.

Measured on the same clean Debug binary at `f44be549`
(`596dc7802187463e4d2ac1e880f5c193bb339c41ad1380894566ecca8d98e968`,
24,176,912 B)/display: three-run median gate wall time 25.330 -> 7.481 s
(-17.849 s, -70.46%), with the same 9 launches and 9/9 profile-instrumented
process events; profiled process seconds median 25.295 -> 26.887 (+6.29%
contention) show the wall saving comes from overlap. Gate stdout sha256
`1156ce6339af291e9c5ddf0696b1cd3e9a6679f35bb564064bb3cfcb17f4917e`
was byte-identical across all three baseline, three parallel and a heavily
polluted ambient-hook run (7.414 s, including `GX_RAW_OUTPUT=1`, water,
cubemap and script-state hooks), which created no ambient files,
`save/script_state.json` or `resources/settings.json`. Generated
`report.json` metrics were byte-identical sha256
`8441963d47541fee1920b2efb010abe959ddaa4cbaf516462d11747b599e96b6`
across the baseline, parallel, draft and polluted runs.

<!-- [ai: idea=GX-I349] bounded parallel glass-refraction scenario launches. -->
## Parallel glass-refraction scenarios

`scripts/glass_refraction_check.py` submits all 16 independent engine launches
(2 refraction blit controls, 3 transparent/repair/decal depth arms, 3 decal
roughness captures, and 8 moved/fresh HDR freshness/effect captures) to a
bounded `ThreadPoolExecutor` (`PARALLEL_JOBS = 4`, matching `CapturePool`'s
default nested bound) after the native routing compile/probe, and resolves and
validates results in the original order: blit accept then reject, depth arms,
depth report, decal captures/report (unless `--preset`), then HDR variants and
frames with the r0 fresh controls feeding r1 effect checks. All 16 launch
specs, args/frames/timeouts/dimensions/flags/paths, validation queries,
failure precedence, report writes, PASS/FAIL text and strict fresh gate/plan/
receipt/cache policy remain unchanged. `scenario_env` wraps
`audit.scene_env({}, clean=True)`, strips additional ambient hook
prefixes/keys (`GX_BG_*`, `GX_CUBEMAP_*`, `GX_DEBUG_*`, `GX_GLASS_*`,
`GX_HDRDUMP_*`, `GX_LOG_*`, `GX_PHYSICS_*`, `GX_SCRIPT_*`, `GX_SKY_*`,
`GX_SYNTH_*`, `GX_TEXTWRITER_*`, `GX_THEME_*`, `GX_WATER_*`, `GX_WAVETABLE_*`,
listed output keys including `GX_GLASS_TEST_MOVE`/`GX_GTAO`, and any
`GX_*_DUMP` suffix), forces `GX_SCRIPT_STATE=0` and applies explicit overrides
without mutating `os.environ`. `settings_preserved()` and `scratch_run()`
behavior are unchanged; `ScenarioPool` closes in `finally` before returning,
cancels pending work on failure, reports cleanup errors while preserving
primary exceptions and falls back to exception type for empty messages.

`scripts/test_glass_refraction_check.py` grows 8 -> 26 tests: parallel
constants and exact 16-task manifest, pool concurrency/close/cancel/default
bound/keys, direct/full `scenario_env` ambient hook stripping with overrides,
`GX_SCRIPT_*`/`GX_GLASS_*`/`GX_GTAO` isolation and full `os.environ` snapshot
immutability, capture-helper env/file/args checks, mocked full `checks_run()`
with complete submission/result/validation order, distinct per-variant/frame
HDR controls and distinct decal base/only/repair arrays with independently
computed report metrics, `--preset` decal skip and authored `useGTAO`
retention/forcing for `--keep-ao`, validation negative controls for blit,
depth and decal predicates, HDR freshness/effect bound failures retaining
report metrics, task/validation cancellation, cleanup error/empty-message/
BaseException preservation, source-wiring negative control, and a normalized
top-level AST digest (including imports and main guard) with negative controls.
The test file is added to the CPU admission manifest
(`scripts/fixtures/check_cpu_tests.txt`). Fifty-four mutations fail the unit
suite. Two GPT-6.3 Astra read-only review agents over initial/fix/final
confirmation rounds finished clean with no remaining P0-P3.

Measured on the same clean Debug binary at `f44be549`
(`9821f736c6011be91d437bae89acd936dc5b9bf817322645cf9a68f63a3d2052`,
24,181,688 B)/display: three-run median gate wall time 25.422 -> 7.297 s
(-18.126 s, -71.30%); 18/18 profile events in both modes (compile/native plus
16 engine launches); profiled process seconds median 24.768 -> 27.406
(+10.65% contention) show the wall saving comes from overlap. Gate stdout
sha256
`983aee15e6a3c420c03e67a612ddff6709b4f21dcd57a113829414c62bfe1a3a`
was byte-identical across 3 baseline, 3 parallel and a heavily polluted
ambient-hook run (7.488 s, including `GX_GLASS_TEST_MOVE`, `GX_GTAO`,
`GX_SCRIPT_*`, `GX_WATER_REFRACTION_*`, `GX_RAW_OUTPUT=1` and output hooks),
which created no ambient files or `save/script_state.json`. Preserved-root
base/after runs produced byte-identical `report.json`
(`1297afe517f62c14fa43fc56561a6e50f1f50d67b8aea26599b0c2e293383d45`),
`decal_report.json`
(`eab334204da45906f04a8ca5163b963a2866179e1c280ea6deb87f8b47c55ca1`) and
`depth_report.json`
(`6c9b78d41cbd61377a3d0446c9ec7d4a3d1d36ce3f1b0871e3a34839684c51eb`) plus
identical PASS output.

<!-- [ai: idea=GX-I349] bounded parallel water-depth-tint scenarios. -->
## Parallel water-depth-tint scenarios

`scripts/water_depth_tint_check.py` submits all 9 independent capture cases
(shallow/deep off/on, density-zero, missing-depth, repeat, shallow/deep
diagnostic) to a bounded `ThreadPoolExecutor` (`PARALLEL_JOBS = 4`, matching
`CapturePool`'s default nested bound) and resolves/validates in original order
before the existing mask/metrics/report/FAIL/PASS logic. All 9 tasks (tags,
depths, enabled/density/diagnostic/missing arguments), fixture documents,
duplicate `run/<tag>.json` + `run/<tag>/input.json` writes, `GX_GFX_PRESET_LOAD`
override to `run/<tag>.json`, screenshot dir/frames/dock crop, GL error check,
thresholds (mask >=100000, CHANGED_MIN, LUMA_MIN, DELTA_MIN, DIAG_SEPARATION),
assertions, report schema and PASS/FAIL text remain unchanged. Local `capture()`
replaces the imported water-refraction capture with the same command/crop
behavior while using `scenario_env`: wraps `audit.scene_env({}, clean=True)`,
strips extra ambient hook prefixes/keys (`GX_BG_*`, `GX_CUBEMAP_*`, `GX_DEBUG_*`,
`GX_GLASS_*`, `GX_HDRDUMP_*`, `GX_LOG_*`, `GX_PHYSICS_*`, `GX_SCRIPT_*`,
`GX_SKY_*`, `GX_SYNTH_*`, `GX_TEXTWRITER_*`, `GX_THEME_*`, `GX_WATER_*`,
`GX_WAVETABLE_*`, listed output keys including `GX_GLASS_TEST_MOVE`/`GX_GTAO`,
and any `GX_*_DUMP` suffix), forces `GX_SCRIPT_STATE=0` and applies explicit
overrides without mutating `os.environ`. `settings_preserved()` remains around
the run; `ScenarioPool` closes in `finally` before PASS, cancels pending work on
failure, reports cleanup errors while preserving primary exceptions and falls
back to exception type for empty messages. Strict fresh gate/plan/receipt/cache
policy unchanged; legacy run directories are retained on success/failure as
before.

`scripts/test_water_depth_tint_check.py` grows 6 -> 21 tests: parallel
constants/exact 9-task manifest/CPU-manifest membership, pool
concurrency/close/cancel/default bound/duplicate/unknown keys, direct/full
`scenario_env` stripping with overrides and full `os.environ` immutability,
capture-case env/file/log/crop/GL-error checks and exact run_scene arguments,
mocked full `checks()` submission/result/validation order, metrics/report/PASS
check, every validation predicate negative control, task/validation
cancellation, cleanup error/empty-message/BaseException preservation,
source-wiring negative control, and a normalized top-level AST digest with
negative controls. The test is added to `scripts/fixtures/check_cpu_tests.txt`.
Fifty-four mutations fail the unit suite. Two GPT-6.3 Astra read-only review
agents over initial/fix/final confirmation rounds finished clean with no
remaining P0-P3.

Fresh check-fast profile on published main `bd14a413` (2026-12-31T14:04:32Z-
14:13:19Z, 527 s wall; 362 commands / 297 leaves; retained in
`2026-12-31/gx349-slice21-profile/`) kept `water_depth_tint_check.py` as the
largest remaining gate at 22.20 s (runner nested 22.51 s), ahead of
`transparent_shadow_check.py` 21.06 s, `cursor_check.py` 18.29 s and
`transparency_check.py` 17.96 s.

Measured on the same clean Debug binary at `bd14a413`
(`ac7ecc8f65dc22c4f8ea6c07e54047c26d1eb6d1d8f9b7b2b08c8ee9c989916a`,
24,181,688 B)/display: three-run median gate wall time 21.899 -> 8.023 s
(-13.876 s, -63.36%); 9/9 profile events both; profiled process seconds median
21.375 -> 23.888 (+11.76% contention) show the wall saving comes from overlap.
Gate stdout sha256
`e55333ae7364e914f3139a2d16b31d47e6d8292a06b7d593c8ef02fb4646b400`
was byte-identical across 3 baseline, 3 parallel, 1 polluted ambient-hook run
(8.100 s, including `GX_WATER_DEPTH_TINT_DIAGNOSTIC=1`,
`GX_WATER_REFRACTION_MISSING=1`, `GX_WATER_REFRACTION_PIXELS=1`,
`GX_GLASS_TEST_MOVE=camera`, `GX_SCRIPT_*` and `GX_RAW_OUTPUT=1`) and 2
preserved-root base/after parity runs, which created no ambient files or
`save/script_state.json`. Default-output reports (8 runs) were byte-identical
`bb603c464896dcabb2f90f4267773877420193f6dfd0e539f254e07e6871ae4c`;
preserved-root base/after reports were byte-identical
`c5a9a3f5c7b07e8884c4d98a0df39080ea6f4ad1f8ef9f76bea1cae3ec62f029`
(cross-batch screenshot float variation stayed sub-0.002 in luma/diagnostic
metrics with PASS/thresholds unchanged).

<!-- [ai: idea=GX-I349] bounded parallel transparent-shadow scenario launches. -->
## Parallel transparent-shadow scenarios

`scripts/transparent_shadow_check.py` submits all 6 independent
temporal-capture pair launches (point base/glass, point_layered base/glass and
sun base/glass) to a bounded `ThreadPoolExecutor` (`PARALLEL_JOBS = 4`,
matching `CapturePool`'s default nested bound) after native routing
compile/probe, and resolves/validates them in the original point ->
point_layered -> sun order. All 6 launch specs, tags, fixture arguments,
temporal frames/start/every/toggle/reset hooks, timeout, dimensions,
witness/reset/manifest checks, `GX_GL43_CONTEXT`/`GX_LAYERED_SHADOWS`
set/pop handling, per-arm report writes, combined failure text, PASS text and
strict fresh gate/plan/receipt/cache policy remain unchanged. Layered arms now
require the `LAYERED_SHADOWS: active` witness in both base and glass renderer
logs (tightening the previous base-only witness check). `scenario_env` wraps
`audit.scene_env({}, clean=True)`, strips additional ambient hook
prefixes/keys (`GX_BG_*`, `GX_CUBEMAP_*`, `GX_DEBUG_*`, `GX_GLASS_*`,
`GX_HDRDUMP_*`, `GX_LOG_*`, `GX_PHYSICS_*`, `GX_SCRIPT_*`, `GX_SKY_*`,
`GX_SYNTH_*`, `GX_TEXTWRITER_*`, `GX_THEME_*`, `GX_WATER_*`, `GX_WAVETABLE_*`,
listed output keys including `GX_GLASS_TEST_MOVE`/`GX_GTAO` and any
`GX_*_DUMP` suffix), forces `GX_SCRIPT_STATE=0` and applies explicit overrides
without mutating `os.environ`; non-layered GL43/layered hooks remain popped.
`ScenarioPool` closes in `finally` before PASS, cancels pending work on
failure, reports cleanup errors while preserving primary exceptions and falls
back to exception type for empty messages.

`scripts/test_transparent_shadow_check.py` grows 9 -> 23 tests: temporal-pair
controls, exact 6-task manifest/CPU-manifest membership, pool
concurrency/close/cancel/default bound/duplicate/unknown keys, direct/full
`scenario_env` hook stripping with overrides, `SceneEnvironment` type and
`os.environ` snapshot immutability, distinct per-arm fixture/metrics and
layered base/glass witness failures, mocked full `checks()` submission/result
order, all arm validation negatives, task/validation cancellation, cleanup
error/empty-message/BaseException preservation, source-wiring negative and a
normalized top-level AST digest with negative controls. The test is added to
`scripts/fixtures/check_cpu_tests.txt`. Fifty mutations fail the unit suite.
Two GPT-6.3 Astra read-only review agents over initial/fix/final confirmation
rounds finished clean with no remaining P0-P3.

Measured on the same clean Debug binary at `bd14a413`
(`c18eca6a2c00b14885b976aa2b8b72cd281cf8a9ed41add93e3a20703c9031c7`,
24,183,288 B)/display: three-run median gate wall time 20.350 -> 6.934 s
(-13.416 s, -65.92%); 8/8 profile events both (compile/native + 6 engine
launches); profiled process seconds median 19.791 -> 20.358 (+2.86%
contention) show the wall saving comes from overlap. Gate stdout sha256
`6ce66acbd844f367b0d09f5b92fa50c19edf038fbf64523a306071c1930ba1d2`
was byte-identical across 3 baseline, 3 parallel, a heavily polluted
ambient-hook run (6.961 s, including `GX_GLASS_TEST_MOVE`, `GX_GTAO`,
`GX_SCRIPT_*`, water hooks, `GX_LAYERED_SHADOWS`/`GX_GL43_CONTEXT` and
`GX_RAW_OUTPUT=1`) and 2 preserved-root parity runs, which created no ambient
files or `save/script_state.json`. All 10 generated `report.json` files
(default-output and preserved-root base/after) were byte-identical sha256
`d337635be32c521e2aad01103c2ac4e66881a6bd405a7888a16419e0f83aa660`.

<!-- [ai: idea=GX-I349] bounded parallel cursor state-machine scenario launches. -->
## Parallel cursor scenarios

`scripts/cursor_check.py` submits its five independent cursor state-machine
engine launches (title 40 frames, GFX editor 90, host 220, physics freecam 260,
host over freecam 240) to a bounded `ThreadPoolExecutor`
(`PARALLEL_JOBS = 4`, matching `CapturePool`'s default nested bound) in
longest-first order and resolves and validates them in the original order:
title, GFX editor, host, physics freecam, host over freecam. All five launch
specs, scenes, overrides, frame budgets, window size, fixed timestep,
`GX_NO_SETTINGS_SAVE=1`, timeout, `check=False`, state/priority/close/F9
assertions, error-message precedence and PASS/FAIL text remain unchanged.
`assert_automation_safe()` now also requires at least one applied cursor row
before checking `hidden=0`, closing the zero-apply evidence hole documented as
I13 in `docs/input_camera_systems_audit_2026-11.md`. `scenario_env` wraps
`audit.scene_env({}, clean=True)`, strips additional ambient hook prefixes
(`GX_BG_*`, `GX_CUBEMAP_*`, `GX_CURSOR_*`, `GX_DEBUG_*`, `GX_GLASS_*`,
`GX_HDRDUMP_*`, `GX_LOG_*`, `GX_PHYSICS_*`, `GX_SCRIPT_*`, `GX_SKY_*`,
`GX_SYNTH_*`, `GX_TEXTWRITER_*`, `GX_THEME_*`, `GX_WATER_*`,
`GX_WAVETABLE_*`), listed output/diagnostic keys (`GX_GL_MESSAGE_EXPORT`,
`GX_DUMP_SHADER`, `GX_MATH_DUMP`, `GX_PROFILE_TRACE`,
`GX_PROFILE_TRACE_EVENTS`, `GX_THEME`, `GX_ASSERT_FATAL`,
`GX_FORCE_BACKEND_FAIL`, `GX_FRAME_WATCHDOG_MS`, `GX_FRAME_WATCHDOG_ABORT`,
`GX_HIZ_DUMP`, `GX_LABEL_DUMP`, `GX_PROFILE_DUMP`, `GX_RAW_OUTPUT`,
`GX_GLASS_TEST_MOVE`, `GX_GTAO`) and any `GX_*_DUMP` suffix, forces
`GX_SCRIPT_STATE=0` and applies explicit overrides without mutating
`os.environ`. `ScenarioPool` closes in `finally` before PASS, cancels pending
work on failure, reports shutdown errors while preserving primary exceptions
and falls back to the exception type for empty messages.

`scripts/test_cursor_check.py` adds 16 tests covering cursor state helpers,
automation-safety applied-row/hidden requirements, pool concurrency, bounds,
close/cancel/key validation, direct and full ambient-hook stripping with
`GX_SCRIPT_STATE` and `os.environ` snapshot immutability, exact `run()` args
and ANSI stripping, mocked full submission/result/validation order, every
validation branch and per-run automation-safety negative, cleanup error,
empty-message and BaseException preservation, plus a normalized top-level AST
source digest with negative controls. The Makefile `cursor-check` target now
runs these unit tests before the live gate, and the file is in
`scripts/fixtures/check_cpu_tests.txt`. Forty-five mutations fail the unit
suite. Two GPT-6.3 Astra read-only review agents over initial/fix/final
confirmation rounds finished clean; fixed findings were the missing applied-row
guard, per-run automation-safety negatives, exact cleanup-error assertions,
hook-inventory refresh and focused-target unit test wiring.

Measured on the same clean Debug binary at `bd14a413`
(`3a5073b518ec584e120553315511d85ff0a1cd710fea9d4c0b30d9c73a4abe05`,
24,173,720 B)/display: three-run median gate wall time 18.3524 -> 5.5709 s
(-12.7815 s, -69.64%), 5/5 profile-instrumented launch events in both modes;
profiled process seconds median 18.3340 -> 19.4092 (+5.86% contention) show
the wall saving comes from overlap. Gate stdout sha256
`654c7b5c2f82e80855303d84748727b54cda463a5a7e3d9f261c47ff19950483` was
byte-identical across all three baseline, three parallel and a polluted
ambient-hook run (5.4042 s, including `GX_RAW_OUTPUT=1`, cursor, physics,
editor-host, script-state, glass/GTAO, water and ambient hooks), which created
no ambient files, `save/script_state.json` or `resources/settings.json`.

<!-- [ai: idea=GX-I349] bounded parallel transparency scenario launches. -->
## Parallel transparency scenarios

`scripts/transparency_check.py` submits all 13 independent engine launches to a
bounded `ThreadPoolExecutor` (`PARALLEL_JOBS = 4`, matching `CapturePool`'s
default nested bound): four `--transparency-lab` overlay captures
(front/back/both/swap), six `--gfx --gfx-editor` transparent-sort HDR captures
(mirror and rotated, each behind/front/both), two capacity captures (solo and
129-model crowded), and the blend-trace restore launch. Results are resolved and
validated in the original order: front/back/both/swap, mirror metrics then
rotated metrics and `sort_report.json`, capacity solo/129 comparison and
`capacity_report.json`, then blend restore fields. All 13 launch specs, scene
args, env overrides, fixed timestep, frame counts, shot frame, dimensions,
timeout, `check=True`, HDR identity/size/finite checks, mirror/rotated/capacity
fixture cameras, transforms, model order and 129th-model witness, overlay color
and corner checks, report contents, scratch removal/retention, PASS/FAIL output
and strict fresh gate/plan/receipt/cache policy remain unchanged. `main()`
still runs overlay validation only after `audit.scratch_run` exits.
`scenario_env` wraps `audit.scene_env({}, clean=True)`, strips additional
ambient hook prefixes/keys (`GX_BG_*`, `GX_CUBEMAP_*`, `GX_CURSOR_*`,
`GX_DEBUG_*`, `GX_GLASS_*`, `GX_HDRDUMP_*`, `GX_LOG_*`, `GX_PHYSICS_*`,
`GX_SCRIPT_*`, `GX_SKY_*`, `GX_SYNTH_*`, `GX_TEXTWRITER_*`, `GX_THEME_*`,
`GX_WATER_*`, `GX_WAVETABLE_*`, listed output/run keys including
`GX_RUN_TESTS`/`GX_GLASS_TEST_MOVE`/`GX_GTAO`, and any `GX_*_DUMP` suffix),
forces `GX_SCRIPT_STATE=0` and `GX_SKIP_TESTS=1` without mutating `os.environ`,
then applies explicit overrides. `ScenarioPool` closes in `finally` before
`checks()` returns, cancels pending work on failure, preserves primary
exceptions and reports cleanup errors with empty-message type fallback.

`scripts/test_transparency_check.py` grows 9 -> 28 tests: parallel constants,
pool concurrency/default bound/close/cancel/duplicate/unknown keys,
direct/full ambient-hook stripping with `GX_RUN_TESTS=1`/`GX_SKIP_TESTS=0` and
`os.environ` snapshot immutability, exact capture/sort/blend env/args/ANSI/HDR
identity/dimension/channel/nonfinite checks and missing errors, complete
mirror/rotated/capacity camera/transform/model-order/all-128-blockers/
solo-equals-129th preset assertions, mocked ordered submission/result/validation
with report contents, synthetic overlay `main()` PASS/FAIL/scratch cleanup/
failure-retention tests with `GX_KEEP_EVIDENCE=0` pinned, validation/capacity
worker/partial-submit/report-write failures with cancellation and report
presence, cleanup error/empty-message/BaseException preservation, and a
normalized top-level AST digest with negative controls. The file is added to
`scripts/fixtures/check_cpu_tests.txt`. Seventy-four mutations fail the unit
suite. Two GPT-6.3 Astra read-only review agents over initial/fix/final
confirmation rounds finished clean; fixed findings were forcing
`GX_SKIP_TESTS=1`/stripping `GX_RUN_TESTS`, adding overlay/scratch lifecycle
and failure coverage, completing preset geometry assertions and pinning
`GX_KEEP_EVIDENCE=0` in `main()` tests.

Fresh check-fast profile on published main `277d3a7c`
(2026-12-31T16:01:47Z-16:09:34Z, 467 s wall; 362 commands / 297 leaves;
retained in `2026-12-31/gx349-slice24-profile/`) ranks
`transparency_check.py` 17.31 s as the top remaining unparallelized gate
(ahead of `stained_glass_check.py` 16.54 s and `water_pool_check.py` 15.22 s).

Measured on the same clean Debug binary at `277d3a7c`
(`799716794eeade9426d28db909bd074398b4836062c6de3340acea1f87711e04`,
24,178,504 B)/display: three-run median gate wall time 17.1276 -> 5.5808 s
(-11.5468 s, -67.42%); 13/13 profile events both; profiled process seconds
median 16.8608 -> 18.5052 (+9.75% contention) show the wall saving comes from
overlap. Gate stdout sha256
`1a497fee8874d3601eb99993f8f77eddb4ea852fd39b96c771a0143b5b194ed7` was
byte-identical across 3 baseline, 3 parallel and a polluted ambient-hook run
(5.625 s, including `GX_RUN_TESTS=1`, `GX_SKIP_TESTS=0`, `GX_RAW_OUTPUT=1`,
`GX_T_TRANSPARENCY_ONE=back`, `GX_T_TRANSPARENCY_SWAP=1`, script/cursor/
physics/glass/GTAO/water/ambient hooks), which created no ambient files,
`save/script_state.json` or `resources/settings.json`. Kept baseline/final
runs had all five overlay/blend screenshots pixel-identical (max delta 0),
identical HDR headers and overlap pixel counts, HDR payload max delta
0.001953125, capacity centers within 0.0009765625 and sort metric deltas
within 0.0024, with unchanged PASS thresholds.

<!-- [ai: idea=GX-I349] bounded parallel stained-glass scenario launches. -->
## Parallel stained-glass scenarios

`scripts/stained_glass_check.py` submits all seven independent engine
captures to a bounded `ThreadPoolExecutor` (`PARALLEL_JOBS = 4`, matching
`CapturePool`'s default nested bound) after `source_checks()`: `both`, `off`,
`color`, `normal`, `none`, `dark` and `repeat`, with the exact original fixture
arguments (color/normal maps, backlight and colored transmission). All seven
launches are submitted upfront and results are resolved in the original order.
All capture specs, `--gfx --gfx-editor` args, env overrides, frames
(`FRAME + 1`), shot frame, dimensions, timeout, `check=True`, preset/log file
writes, GL error rejection, newest-shot loading, dock cropping, ROI comparison
metrics, all `require_change`/`require_exact` thresholds, report writes on both
success and failure, `; evidence retained at` failure text, PASS output, run
directory retention and strict fresh gate/plan/receipt/cache policy remain
unchanged. `scenario_env` wraps `audit.scene_env({}, clean=True)`, strips
additional ambient hook prefixes/keys (`GX_BG_*`, `GX_CUBEMAP_*`,
`GX_CURSOR_*`, `GX_DEBUG_*`, `GX_GLASS_*`, `GX_HDRDUMP_*`, `GX_LOG_*`,
`GX_PHYSICS_*`, `GX_SCRIPT_*`, `GX_SKY_*`, `GX_SYNTH_*`, `GX_TEXTWRITER_*`,
`GX_THEME_*`, `GX_WATER_*`, `GX_WAVETABLE_*`, listed output/run keys including
`GX_RUN_TESTS`/`GX_GLASS_TEST_MOVE`/`GX_GTAO`, and any `GX_*_DUMP` suffix),
forces `GX_SCRIPT_STATE=0` and `GX_SKIP_TESTS=1` without mutating
`os.environ`, then applies explicit overrides. `capture_cases` closes the pool
in `finally` before metrics/report/PASS, cancels pending work on failure,
preserves primary exceptions and reports cleanup errors with empty-message
type fallback.

`scripts/test_stained_glass_check.py` grows 12 -> 28 tests: parallel constants/
case manifest, pool concurrency/default bound/close/cancel/duplicate/unknown
keys, direct/full ambient-hook stripping with `GX_RUN_TESTS=1`/
`GX_SKIP_TESTS=0` and `os.environ` immutability, exact capture env/args/crop/
preset/log/GL-error variants/missing-shot errors, exact fixture-order/submit/
result manifest and pool cleanup/error/interrupt semantics, synthetic checks
metrics/report/PASS output and validation-failure report retention, capture/
report-write failure propagation, mixed fixture/submission vs earlier-capture
failure precedence and immediate interrupt propagation, main missing-binary/
error/settings-order controls, and a normalized top-level AST digest with
negative controls. The
existing test file is already in `scripts/fixtures/check_cpu_tests.txt`
(130-test manifest). Sixty-four mutations fail the unit suite. Two GPT-6.3
Astra read-only review agents over initial/fix/final confirmation rounds
finished clean; fixed findings were screenshot-argument assertions, complete
threshold/failure-report coverage, settings cleanup ordering, mixed-failure
precedence and immediate interrupt propagation.

Fresh check-fast profile on published main `43041105`
(2026-12-31T16:46:13Z-16:54:30Z, 497 s wall; 362 commands / 297 leaves;
retained in `2026-12-31/gx349-slice25-profile/`) ranks
`stained_glass_check.py` 17.01 s as the top remaining unparallelized gate
(ahead of `water_pool_check.py` 16.38 s and `texture_assets_check.py`
15.88 s).

Measured on the same clean Debug binary at `43041105`
(`6e21ef361eec048cdc908daaef6dcafce91cf374b709445f1cdafd35e0e64280`,
24,179,296 B)/display: three-run median gate wall time 16.6162 -> 5.5888 s
(-11.0274 s, -66.37%); 7/7 profile events both; profiled process seconds
median 15.9246 -> 17.6536 (+10.86% contention) show the wall saving comes from
overlap. Gate stdout sha256
`6567e1e8d0b16a71577301a7d97389f74f5891164b8686317ad24170a35f14e1` was
byte-identical across 3 baseline, 3 parallel and a polluted ambient-hook run
(5.423 s, including `GX_RUN_TESTS=1`, `GX_SKIP_TESTS=0`, `GX_RAW_OUTPUT=1`,
ambient preset/AI input, script/cursor/physics/glass/GTAO/water/ambient
hooks), which created no ambient files, `save/script_state.json` or
`resources/settings.json`. Kept baseline/final runs produced byte-identical
`report.json` and seven pixel-identical screenshots (max delta 0 for all seven
captures).

<!-- [ai: idea=GX-I349] bounded parallel water-pool scenario launches. -->
## Parallel water-pool scenarios

`scripts/water_pool_check.py` submits all six independent `capture_case`
launches (`default`, `small`, `none`, `repeat`, `steps`, `outside`) upfront to
a bounded `ThreadPoolExecutor` (`PARALLEL_JOBS = 4`, matching `CapturePool`'s
default nested bound) after `source_checks()`, and resolves them in the
original order. A local `capture()` preserves the imported
`water_refraction_check.capture` command, `--gfx --gfx-editor` args, frames 30,
shot frame 30, dimensions, preset/log writes, `GL_INVALID_OPERATION` rejection,
newest-shot load and dock crop while using `scenario_env`. All case specs,
fixtures, hooks (including footstep/outside ripple controls), CPU pool masks,
masked comparisons, outside/inside/core/repeat/footstep thresholds, report write
on success/failure, `; evidence retained at` failure text, PASS output and run
directory retention remain unchanged. `scenario_env` wraps
`audit.scene_env({}, clean=True)`, strips additional ambient hook
prefixes/keys (`GX_BG_*`, `GX_CUBEMAP_*`, `GX_CURSOR_*`, `GX_DEBUG_*`,
`GX_DOCK_*`, `GX_GLASS_*`, `GX_HDRDUMP_*`, `GX_LOG_*`, `GX_PHYSICS_*`,
`GX_SCRIPT_*`, `GX_SKY_*`, `GX_SSR_*`, `GX_SYNTH_*`, `GX_TEXTWRITER_*`,
`GX_THEME_*`, `GX_WATER_*`, `GX_WAVETABLE_*`, listed output/run keys including
`GX_REFLECTION_DEBUG`/`GX_RUN_TESTS`/`GX_GLASS_TEST_MOVE`/`GX_GTAO`, and any
`GX_*_DUMP` suffix),
forces `GX_SCRIPT_STATE=0` and `GX_SKIP_TESTS=1` without mutating
`os.environ`, then applies explicit overrides. `capture_cases` preserves
earlier-capture failure precedence over later submit failures by resolving
previously submitted futures in manifest order, propagates submit interrupts
immediately (capture/fixture exceptions surface in ordered result retrieval),
closes the pool in `finally` before metrics/report/PASS,
cancels pending work on failure, preserves primary exceptions and reports
cleanup errors with empty-message type fallback.

`scripts/test_water_pool_check.py` grows 12 -> 26 tests: parallel constants/case
manifest and CPU-manifest membership, pool concurrency/default bound/close/
cancel/duplicate/unknown keys, direct/full ambient stripping with
`GX_RUN_TESTS=1`/`GX_SKIP_TESTS=0`, hostile `GX_DOCK_*`/`GX_SSR_*`/
`GX_REFLECTION_DEBUG` values and `os.environ` immutability, all-six exact
capture/case hooks/args/preset/log/GL-error/dock-crop checks, exact
submit/result order and cleanup/interrupt/mixed-failure precedence, synthetic metrics/report/
PASS output, all threshold/footstep failure report contents, capture/report-
write failures, main missing-binary/error/settings-order controls, and a
normalized top-level AST digest with negative controls. The file is added to
`scripts/fixtures/check_cpu_tests.txt` (131-test manifest). Sixty-seven mutations
fail the unit suite. Two GPT-6.3 Astra read-only review agents over
initial/fix/final confirmation rounds finished clean; fixed findings were
upstream ambient `GX_DOCK_*`/`GX_SSR_*`/`GX_REFLECTION_DEBUG` isolation,
all-six capture hook/crop assertions, mask routing, cleanup interrupt
coverage and hook-subset isolation per case.

Fresh check-fast profile on published main `485ad8c4`
(2026-12-31T17:34:24Z-17:42:06Z, 462 s wall; 362 commands / 297 leaves;
retained in `2026-12-31/gx349-slice26-profile/`) ranks
`water_pool_check.py` 15.71 s top remaining unparallelized gate (ahead of
`led_cluster_check.py` 15.24 s and `texture_assets_check.py` 14.97 s).

Measured on the same clean Debug binary at `485ad8c4`
(`f16eec1ebb278c29992a192d41eaa90ef0559bdffbb55e60724ed39cb85e05a1`,
24,176,912 B)/display: three-run median gate wall time 15.2593 -> 5.6854 s
(-9.5739 s, -62.74%); 6/6 profile events both; profiled process seconds median
14.6965 -> 15.7896 (+7.44% contention) show the wall saving comes from overlap.
Gate stdout sha256
`651c0109d0fecf9692db2dcc513316be2e2deee3f564a712ab11d227a1869b51` was
byte-identical across 3 baseline, 3 parallel and a polluted ambient-hook run
(5.479 s, including `GX_RUN_TESTS=1`, `GX_SKIP_TESTS=0`, `GX_RAW_OUTPUT=1`,
`GX_DOCK_DISABLE=1`, `GX_SSR_BOUNCES=3`, `GX_SSR_HIZ_LEGACY_FEEDBACK=1`,
`GX_SSR_NORMAL_FALLBACK_DEG=60`, `GX_REFLECTION_DEBUG=1`, ambient water
ripple/preset/AI-input hooks and script/cursor/physics/glass/GTAO/water/ambient
hooks), which created no ambient files,
`save/script_state.json` or `resources/settings.json`. Kept baseline/final
runs produced byte-identical `report.json` and all six cropped capture images
were pixel-identical (max delta 0; raw full PNGs differ only outside the dock
crop).

<!-- [ai: idea=GX-I349] bounded parallel LED-cluster scenario launches. -->
## Parallel LED-cluster scenarios

`scripts/led_cluster_check.py` submits all six independent captures (`one`,
`off`, `color`, `extent`, `cookie`, `repeat`) upfront to a bounded
`ThreadPoolExecutor` (`PARALLEL_JOBS = 4`, matching `CapturePool`'s default
nested bound) and resolves them in the original order before validation.
`CAPTURE_CASES` preserves the exact source/mutation mapping (`off` with
`GX_T_LEDCLUSTER=0`, deep-copied `color`/`extent`/`cookie` mutations, source
and repeat controls), and `capture` preserves `--gfx --gfx-editor` args,
960x720, `fps=None`, frames 60, shot frame 55, timeout 180, `check=True`,
preset path/write, trace parsing (last match), missing-shot/trace errors,
image load/dtype and return values. `audit.settings_preserved()` moves from
per-capture inside `capture` to one outer context around `capture_cases` in
`main` so contexts never mutate `os.environ` concurrently; temp-directory
cleanup, validation predicates/thresholds, PASS/FAIL output and error handling
remain unchanged. `scenario_env` wraps `audit.scene_env({}, clean=True)`,
strips extra ambient hook prefixes/keys (`GX_BG_*`, `GX_CUBEMAP_*`,
`GX_CURSOR_*`, `GX_DEBUG_*`, `GX_DOCK_*`, `GX_GLASS_*`, `GX_HDRDUMP_*`,
`GX_LED_*`, `GX_LOG_*`, `GX_MATERIAL_DEBUG_*`, `GX_PHYSICS_*`,
`GX_SCRIPT_*`, `GX_SKY_*`, `GX_SSR_*`, `GX_SYNTH_*`, `GX_TEXTWRITER_*`,
`GX_THEME_*`, `GX_WATER_*`, `GX_WAVETABLE_*`, listed output/run keys including
`GX_REFLECTION_DEBUG`/`GX_RUN_TESTS`/`GX_GLASS_TEST_MOVE`/`GX_GTAO`, and any
`GX_*_DUMP` suffix), forces `GX_SCRIPT_STATE=0` and `GX_SKIP_TESTS=1` without
mutating `os.environ`, then applies explicit overrides and per-case extra
hooks. `capture_cases` preserves earlier-capture failure precedence over later
mutation/submit failures by resolving previously submitted futures, propagates
submit interrupts immediately (capture/mutation exceptions surface in ordered
retrieval), closes the pool in `finally` before validation/PASS, cancels on
failure, preserves primary exceptions and reports cleanup errors with
empty-message type fallback.

`scripts/test_led_cluster_check.py` adds 17 tests covering fixture mutations
and deepcopy isolation, sanity/trace/image-delta helpers and exact diagnostics,
exact case/mutation/results submission order, parameterized six-case
env/args/preset/pixel/trace parsing and missing-shot/trace errors, pool
concurrency/bounds/close/cancel/key validation and interrupt-resistant shutdown
worker draining, ambient stripping with hostile `GX_MATERIAL_DEBUG_*`/
`GX_DOCK_*`/`GX_SSR_*`/`GX_REFLECTION_DEBUG`/`GX_LED_*` values and env
immutability, failure/cleanup/interrupt precedence, main settings/temp/error
handling and every validation failure plus isolated/boundary predicate passes,
and a normalized top-level AST digest with negative controls. It is wired into
`Makefile` `led-cluster-check` before the renderer invocation and
`scripts/fixtures/check_cpu_tests.txt` (132-test manifest). Seventy-two
mutations fail the unit suite. Two GPT-6.3 Astra read-only review agents over
initial/fix/final confirmation rounds finished clean; fixed findings were
interrupt-resistant worker draining before context exit, complete mutation
deepcopy checks, independent/boundary validation coverage, exact Makefile
recipe assertion and upstream `GX_MATERIAL_DEBUG_*` isolation.

Fresh check-fast profile on published main `a5b5fd07`
(2026-12-31T18:12:38Z-18:19:52Z, 434 s wall; 362 commands / 297 leaves;
retained in `2026-12-31/gx349-slice27-profile/`) ranks
`led_cluster_check.py` 14.73 s top remaining unparallelized gate (ahead of
`texture_assets_check.py` 14.60 s and `water_fixture_check.py` 14.27 s).

Measured on the same clean Debug binary at `a5b5fd07`
(`508697262a492e70a820cf019f4dd24347a69d9be1d3d121ffb4bc91aa2b1d18`,
24,177,704 B)/display: three-run median gate wall time 14.7198 -> 5.3355 s
(-9.3843 s, -63.75%); 6/6 profile events both; profiled process seconds median
14.4366 -> 15.7530 (+9.12% contention) show the wall saving comes from overlap.
Gate stdout sha256
`5a2a42a13c12c1a39a051548cbc3d183154259ed5fc8572a97492228376ae0d5` was
byte-identical across 3 baseline, 3 parallel and a polluted ambient-hook run
(5.192 s, including `GX_RUN_TESTS=1`, `GX_SKIP_TESTS=0`, `GX_RAW_OUTPUT=1`,
`GX_DOCK_DISABLE=1`, `GX_SSR_BOUNCES=3`, `GX_SSR_HIZ_LEGACY_FEEDBACK=1`,
`GX_SSR_NORMAL_FALLBACK_DEG=60`, `GX_REFLECTION_DEBUG=1`,
`GX_MATERIAL_DEBUG_MODE=baseColorMap`, `GX_MATERIAL_DEBUG_RESOURCE`,
`GX_MATERIAL_DEBUG_MATERIAL_INDEX=0`, ambient LED trace/cluster/panel hooks and
water/script/glass/GTAO/ambient hooks), which created no ambient files,
`save/script_state.json` or `resources/settings.json`.
Sequential baseline and parallel final modules produced exact-equal images
(all six 720x1280 float32) and traces for every case.

<!-- [ai: idea=GX-I349] bounded parallel texture-asset probe launches. -->
## Parallel texture-asset scenarios

`scripts/texture_assets_check.py` submits its ten independent launches (PNG
and DDS captures, missing/real fallback probes, normal/rejected mip probes and
four BC1/BC3 format probes) upfront to a bounded `ThreadPoolExecutor`
(`PARALLEL_JOBS = 4`, matching `CapturePool`'s default nested bound), plus the
optional FIFO sidecar probe on POSIX (11 launches). `checks` resolves and
validates results in the original order: captures, sidecar sizes, fallback
pair, mip pair, format probes, optional FIFO; `dds_format_probe` takes a log
fetcher so a per-case validation failure prevents fetching later format logs
while the launches still overlap. Fixture setup and submissions are staged in
original launch order (captures, fallback pair, mip pair, per-case format
files, optional FIFO): ordinary setup/submission exceptions are recorded and
deferred until all earlier scenarios have been resolved and validated, keeping
earlier result/parse/validation failures ahead of later setup or submission
failures, while interruptions propagate immediately. Capture/probe arguments
(`--gfx-editor` 1024x768 frames 80/shot 60/timeout 120/`--showcase-minimal`;
`--showcase` 320x240 or 64x64 frames 2/shot 1/timeout 30 with check flags,
probe paths and `GX_T_DDS_*` hooks), temp directory prefixes/content,
byte-exact DDS fixtures, log writes, report schema/JSON ordering, validation
thresholds/messages, PASS/FAIL output and cleanup remain unchanged;
`fifo_available()` preserves the Windows branch. Temp directories are entered
in an `ExitStack`; `checks` closes the pool then the stack in `finally` before
writing `report.json`/stdout, cancels pending work on failure, preserves
primary exceptions, and reports pool or temp-directory cleanup errors to
stderr with empty-message type fallback; `ScenarioPool.close` drains/cancels
workers before re-raising `KeyboardInterrupt`/`SystemExit`. `scenario_env`
wraps `audit.scene_env({}, clean=True)`, strips extra ambient hook
prefixes/keys (`GX_BG_*`, `GX_CUBEMAP_*`, `GX_CURSOR_*`, `GX_DEBUG_*`,
`GX_DOCK_*`, `GX_GLASS_*`, `GX_HDRDUMP_*`, `GX_LED_*`, `GX_LOG_*`,
`GX_MATERIAL_DEBUG_*`, `GX_PHYSICS_*`, `GX_SCRIPT_*`, `GX_SKY_*`, `GX_SSR_*`,
`GX_SYNTH_*`, `GX_TEXTURE_*`, `GX_TEXTWRITER_*`, `GX_THEME_*`, `GX_WATER_*`,
`GX_WAVETABLE_*`, listed output/run keys including `GX_NO_TEXTURE_DDS`,
`GX_REFLECTION_DEBUG`, `GX_RUN_TESTS`, `GX_GLASS_TEST_MOVE`, `GX_GTAO`, and
any `GX_*_DUMP` suffix), forces `GX_SCRIPT_STATE=0` and `GX_SKIP_TESTS=1`
without mutating `os.environ`, then applies explicit overrides and per-probe
extra hooks.

`scripts/test_texture_assets_check.py` adds 27 tests covering finite/infinite
metrics, capture args/env/cleanup/errors, probe wrappers and environment
immutability, byte-exact DDS fixtures and headers, parser/log write/error
controls, `dds_format_probe` fetch/validation precedence, pool
concurrency/bounds/construction limits/close/cancel/key validation and
interrupt-resistant drain, ambient stripping with hostile
material-debug/SSR/DOCK/LED/DDS hooks, mocked `checks`
success/validation/boundary/cleanup/setup/submission/interrupt behavior
including sequential setup/submit precedence and temp-cleanup secondary error
preservation, isolated rejected-mip failures, FIFO loaded/error arms, `main`
missing-sidecar/dispatch/default-out and script error-handler tests, precise
Makefile recipe/CPU-manifest assertions, UTF-8-stable checked source/AST reads
and a normalized top-level AST digest with negative controls. It is wired into
`Makefile` `texture-assets-check` before the live gate and
`scripts/fixtures/check_cpu_tests.txt` (133-test manifest). 135 mutations fail
the unit suite. Two GPT-6.3 Astra read-only review agents cover the
implementation, tests and docs; follow-up confirmation is recorded in the
slice evidence notes.

Fresh check-fast profile on published main `1c0364c9`
(2026-12-31T18:54:49Z-19:02:21Z, 452 s wall; 363 commands; retained in
`2026-12-31/gx349-slice28-profile/`) ranked `texture_assets_check.py`
15.1688 s narrowly ahead of `water_fixture_check.py` 15.1648 s among remaining
unparallelized gates (ahead of `gui_editor_check.py` 13.3846 s and
`physics_water_entry_check.py` 13.1381 s).

Measured on the same clean Debug binary at `1c0364c9`
(`354757268efb9db2120fcda51ba9d2fde160a46853dccdecc0b5d9905f230a14`,
24,180,096 B)/display: three-run median gate wall time 14.9253 -> 4.2851 s
(-10.6402 s, -71.29%); 11/11 profile events both; profiled process seconds
median 14.7623 -> 15.3418 (+3.93% contention) show the wall saving comes from
overlap. Gate stdout sha256
`34752d151b13c70d46ceffaa7040f7ab90df8e88e61eaa1ca129ea77d78d4a2e` was
byte-identical across 3 baseline, 3 parallel and a polluted ambient-hook run
(including `GX_RUN_TESTS=1`, `GX_SKIP_TESTS=0`, `GX_RAW_OUTPUT=1`,
`GX_DOCK_DISABLE=1`, `GX_SSR_BOUNCES=3`, `GX_SSR_HIZ_LEGACY_FEEDBACK=1`,
`GX_SSR_NORMAL_FALLBACK_DEG=60`, `GX_REFLECTION_DEBUG=1`,
`GX_MATERIAL_DEBUG_MODE=baseColorMap`, `GX_MATERIAL_DEBUG_RESOURCE`,
`GX_MATERIAL_DEBUG_MATERIAL_INDEX=0`,
`GX_TEXTURE_PROBE=/nonexistent/ambient.dds`, `GX_NO_TEXTURE_DDS=1`,
`GX_T_DDS_FORMAT_TRACE=1`, `GX_T_DDS_MIP_FAIL=1`, ambient script-state/log/
LED/water/glass/GTAO hooks), which created no ambient files,
`save/script_state.json` or `resources/settings.json`. Sequential baseline and
parallel final modules produced byte-identical `report.json`
(sha256 `234b6493f91464f216845c4a356ebbba324c825d5a2884f3b333e1e35311f489`)
and PNG screenshots (`d75ffff42b8b70e7ec69a8bb1ba51003cf01495eee6e6e438bd766c7dc7cbc92`
PNG, `a435f63c59a5724ac23745067c4b99f5829f2fc6cae8b9a85357593e5c792962`
DDS); probe logs differ by timestamps, temporary paths, the probe
`GX_SCRIPT_STATE=0` environment entry and resource/model loading durations
while parsed values, report and stdout are identical.

<!-- [ai: idea=GX-I349] bounded parallel water-fixture scenarios. -->
## Parallel water-fixture scenarios

`scripts/water_fixture_check.py` submits all six independent captures
(`ripple_stop`, `ripple_move`, `ripple_repeat`, `ripple_zero`, `wave_move`,
`none_move`) upfront to a bounded `ThreadPoolExecutor` (`PARALLEL_JOBS = 4`,
matching `CapturePool`'s default nested bound) after creating the retained run
directory, and resolves/validates them in the original order. A local
`capture()` preserves the imported `water_refraction_check.capture` command
and behavior (`--gfx --gfx-editor` args, 1024x768, `fps=None`, frames 30, shot
frame 30, `input.json`/preset JSON writes, `renderer.log` write and
`GL_INVALID_OPERATION` rejection, newest-shot load, float32 dock crop and
width/height hook order) while routing through `scenario_env`, writing
fixture/log/report files with explicit UTF-8 (shared
`audit_common.run_scene` pins UTF-8 subprocess decode). All six case
specs, fixture documents, tag `.json`/`.log` writes, `GX_GFX_PRESET_LOAD`/
`GX_AI_INPUT` hooks, metric computation/order, `require_change`/`require_exact`
thresholds/messages, report JSON, evidence-retained failure suffix, PASS output
and retained run directory remain unchanged. `capture_cases` preserves earlier
capture failure precedence over later submit failures by resolving
previously submitted futures in manifest order, propagates submit/result
interrupts immediately, closes the pool in `finally` before metrics/report/
PASS, cancels pending work on failure, preserves primary exceptions and
reports cleanup errors to stderr with empty-message type fallback;
`ScenarioPool.close` drains/cancels workers before re-raising interrupts.
`scenario_env` wraps `audit.scene_env({}, clean=True)`, strips extra ambient
hook prefixes/keys (`GX_BG_*`, `GX_CUBEMAP_*`, `GX_CURSOR_*`, `GX_DEBUG_*`,
`GX_DOCK_*`, `GX_GLASS_*`, `GX_HDRDUMP_*`, `GX_LED_*`, `GX_LOG_*`,
`GX_MATERIAL_DEBUG_*`, `GX_PHYSICS_*`, `GX_SCRIPT_*`, `GX_SKY_*`, `GX_SSR_*`,
`GX_SYNTH_*`, `GX_TEXTURE_*`, `GX_TEXTWRITER_*`, `GX_THEME_*`, `GX_WATER_*`,
`GX_WAVETABLE_*`, listed output/run keys including `GX_NO_TEXTURE_DDS`,
`GX_REFLECTION_DEBUG`, `GX_RUN_TESTS`, `GX_GLASS_TEST_MOVE`, `GX_GTAO`, and
any `GX_*_DUMP` suffix), forces `GX_SCRIPT_STATE=0` and `GX_SKIP_TESTS=1`
without mutating `os.environ`, then applies explicit overrides and per-capture
hooks.

`scripts/test_water_fixture_check.py` grows 5 -> 18 tests covering fixture
isolation and copy semantics, compare shape mismatch/metrics, change/exact
boundaries, pool concurrency/construction limits/close/cancel/keys and
interrupt-resistant drain, ambient stripping with hostile
material-debug/SSR/DOCK/LED/water/texture hooks and env immutability, local
capture exact args/env/default-preset/crop/non-ASCII UTF-8 log/GL
error/existing-dir errors, capture-case fixture/log/hook/error controls,
exact capture-case submission/result order, submit/result/cleanup/interrupt
precedence, checks success with distinct metric changes/means, validation
failures/boundary passes/report/evidence retention, and main missing-binary/
settings-order/relative-path/error controls, plus strict C-locale UTF-8
source/log writes and shared `audit_common.run_scene` UTF-8 decode coverage,
precise Makefile recipe assertions and a normalized top-level AST digest with
negative controls. 108 mutations fail the unit suite with an isolated
bytecode cache (104 detected by non-digest assertions in addition to the AST
digest, 4 digest-only). Two GPT-6.3 Astra read-only review agents cover the
implementation, tests and docs; follow-up confirmation is recorded in the
slice evidence notes.

Fresh check-fast profile on published main `1c0364c9`
(2026-12-31T18:54:49Z-19:02:21Z, 452 s wall; 363 commands; retained in
`2026-12-31/gx349-slice28-profile/`) ranked `water_fixture_check.py`
15.1648 s next among remaining unparallelized gates after slice 28's
`texture_assets_check.py` 15.1688 s (ahead of `gui_editor_check.py`
13.3846 s and `physics_water_entry_check.py` 13.1381 s).

Measured on the same clean Debug binary at stacked slice-28 base `18e665e5`
(`a8379d776e48030bf72c0f16c97a2ccc9db41db53d320b211880aa85954ed947`,
24,179,296 B)/display: three-run median gate wall time 14.4912 -> 5.4427 s
(-9.0485 s, -62.44%); 6/6 profile events both; profiled process seconds median
14.1289 -> 15.8750 (+12.36% contention) show the wall saving comes from
overlap. Gate stdout sha256
`2710932d15840f133936a0f247cc49035b891cb7b83ce55e085554ffa45c4748` was
byte-identical across 3 baseline, 3 parallel and a polluted ambient-hook run
(including `GX_RUN_TESTS=1`, `GX_SKIP_TESTS=0`, `GX_RAW_OUTPUT=1`,
`GX_DOCK_DISABLE=1`, `GX_SSR_BOUNCES=3`, `GX_SSR_HIZ_LEGACY_FEEDBACK=1`,
`GX_SSR_NORMAL_FALLBACK_DEG=60`, `GX_REFLECTION_DEBUG=1`,
`GX_MATERIAL_DEBUG_MODE=baseColorMap`, `GX_MATERIAL_DEBUG_RESOURCE`,
`GX_MATERIAL_DEBUG_MATERIAL_INDEX=0`, `GX_WATER_DEPTH_TINT_DIAGNOSTIC=1`,
`GX_WATER_AMBIENT=1`, `GX_TEXTURE_PROBE=/nonexistent/ambient.dds`,
`GX_NO_TEXTURE_DDS=1`, ambient script-state/log/LED/glass/GTAO hooks), which
created no ambient files, `save/script_state.json` or
`resources/settings.json`. Sequential baseline and parallel final modules
produced byte-identical `report.json`
(sha256 `b109ef773460a744216d6665c557d660ea4bfeabc97ae4bbac646dbbe836979b`),
all six screenshots (`ripple_stop`
`f5947c708ad1caaea77016cb9286aa764156fcf413b24e50862998699500bc74`,
`ripple_move`/`ripple_repeat`
`813590efeb24a6ef791143b8542136dd65798307bbe32747df2478008d099119`,
`ripple_zero`/`none_move`
`e1c4234dc16e5ab415c32d256fb332d65ad3f41825e8aa6f13534f6270d893a5`,
`wave_move`
`ce99f3916ee2f1ab8e0ec68730cad5a3e7ca1781ee548bde6b0ae15896a9bfc2`) and
all six fixture JSON files, with capture logs differing by timestamps, run
paths, the local `GX_SCRIPT_STATE=0` environment entry and load durations.
Strict C locale (`LC_ALL=C PYTHONUTF8=0`) unit suites and the live water-fixture
gate pass with UTF-8 log writes/shared subprocess decode pinned in
`audit_common.run_scene`.

<!-- [ai: idea=GX-I349] bounded parallel physics-water-entry scenarios. -->
## Parallel physics-water-entry scenarios

`scripts/physics_water_entry_check.py` submits all five independent captures
(`first`/`second`/`off` at 30 frames, `wader`/`wader_repeat` at 120 frames)
upfront to a bounded `ThreadPoolExecutor` (`PARALLEL_JOBS = 4`, matching
`CapturePool`'s default nested bound) after `source_checks()` and retained run
directory creation, and resolves/validates them in original order. Local
`capture_case()` preserves the exact `--physics` invocation (`binary`,
1024x768, frames/shot frame 30 or 120, timeout 180, `check=True`,
`clean=True`, screenshot directory), environment overrides
(`GX_PHYSICS_WATER`, `GX_PHYSICS_GFX_WATER`, `GX_WATER_RIPPLE_TRACE`,
`GX_PHYSICS_WATER_TRACE`, `GX_FIXED_DT`, `GX_NO_SETTINGS_SAVE`,
`GX_AUDIT_WINDOW`, and wader `GX_PHYSICS_WADER`/`GX_PHYSICS_WADER_TRACE`/
`GX_AI_INPUT`), renderer.log UTF-8 write, missing-screenshot error and float32
RGB image load while routing through `scenario_env`. `scenario_env` wraps
`audit.scene_env({}, clean=True)`, strips extra ambient hook prefixes/keys
(`GX_BG_*`, `GX_CUBEMAP_*`, `GX_CURSOR_*`, `GX_DEBUG_*`, `GX_DOCK_*`,
`GX_GLASS_*`, `GX_HDRDUMP_*`, `GX_LED_*`, `GX_LOG_*`, `GX_MATERIAL_DEBUG_*`,
`GX_PHYSICS_*`, `GX_SCRIPT_*`, `GX_SKY_*`, `GX_SSR_*`, `GX_SYNTH_*`,
`GX_TEXTURE_*`, `GX_TEXTWRITER_*`, `GX_THEME_*`, `GX_WATER_*`,
`GX_WAVETABLE_*`, listed output/run keys including `GX_NO_TEXTURE_DDS`,
`GX_REFLECTION_DEBUG`, `GX_RUN_TESTS`, `GX_GLASS_TEST_MOVE`, `GX_GTAO`, and
any `GX_*_DUMP` suffix), forces `GX_SCRIPT_STATE=0` and `GX_SKIP_TESTS=1`
without mutating `os.environ`, then applies explicit overrides and wader
hooks; `source_checks` reads its source fixtures as UTF-8. `capture_cases`
preserves earlier capture failure precedence over later submit failures,
propagates submit/result interrupts immediately, closes the pool in `finally`
before parse/validation/report/PASS, cancels pending work on failure,
preserves primary exceptions and reports cleanup errors to stderr with
empty-message type fallback; `ScenarioPool.close` drains/cancels workers
before re-raising interrupts. Paired physics/water/wader trace parsing,
determinism/image/off/wader assertions, metrics, report JSON, PASS output and
retained run directory remain unchanged; the physics capture runs with fixed
UTF-8 subprocess decoding from the published audit-common pin.

`scripts/test_physics_water_entry_check.py` grows 7 -> 23 tests covering
trace parsing (including last-match wader parsing and missing traces),
require and source wiring, pool concurrency/construction limits/close/cancel/
keys and interrupt-resistant drain, ambient stripping with hostile
material-debug/SSR/DOCK/water/physics/texture hooks and env immutability,
capture exact env/args/frames/wader-hook/log/image/existing-dir/
missing-shot/run-error controls, exact capture-case submission/result order,
submit/result/cleanup/interrupt precedence, checks success metrics/report/PASS
with distinct output fields, boundary passes, every validation failure branch,
source/capture error propagation, main missing-binary/settings-order/relative-
path/error controls, strict C-locale non-ASCII UTF-8 log/read checks, precise
Makefile recipe assertions and a normalized top-level AST digest with negative
controls. 94 distinct valid mutations fail the unit suite with an isolated
bytecode cache (92 detected by non-digest assertions in addition to the AST
digest, 2 digest-only); three duplicate mutation definitions are skipped by
normalized AST digest and invalid-syntax mutations are rejected before
execution. Two GPT-6.3 Astra read-only review agents cover the
implementation, tests and docs; follow-up confirmation is recorded in the
slice evidence notes.

Fresh check-fast profile on published main `1c0364c9`
(2026-12-31T18:54:49Z-19:02:21Z, 452 s wall; 363 commands; retained in
`2026-12-31/gx349-slice28-profile/`) ranks `physics_water_entry_check.py`
13.1381 s as the next remaining unparallelized gate after slices 28/29
(texture-assets 15.1688 s and water-fixture 15.1648 s; `gui_editor_check.py`
is already pooled), ahead of `reflection_independence_check.py` 12.4153 s and
`decorative_glass_check.py` 11.44 s.

Measured on the same clean Debug binary at published base `d087c08b`
(`14202b54e3b56bf247b8e59a7f3a1e2bf9417ae17190d276be6461daea5f7024`,
24,184,080 B)/display: three-run median gate wall time 12.4744 -> 5.3511 s
(-7.1233 s, -57.10%); 5/5 profile events both; profiled process seconds median
12.3616 -> 13.2385 (+7.09% contention) show the wall saving comes from
overlap. Gate stdout sha256
`84367b81109b7951c75f54b19e3663f70930645dcbbf7b3a680fa00a92256a71` was
byte-identical across 3 baseline, 3 parallel and a polluted ambient-hook run
(including `GX_RUN_TESTS=1`, `GX_SKIP_TESTS=0`, `GX_RAW_OUTPUT=1`,
`GX_DOCK_DISABLE=1`, `GX_SSR_BOUNCES=3`, `GX_SSR_HIZ_LEGACY_FEEDBACK=1`,
`GX_SSR_NORMAL_FALLBACK_DEG=60`, `GX_REFLECTION_DEBUG=1`,
`GX_MATERIAL_DEBUG_MODE=baseColorMap`, `GX_MATERIAL_DEBUG_RESOURCE`,
`GX_MATERIAL_DEBUG_MATERIAL_INDEX=0`, `GX_WATER_DEPTH_TINT_DIAGNOSTIC=1`,
`GX_WATER_AMBIENT=1`, `GX_PHYSICS_FREECAM=1`, `GX_TEXTURE_PROBE`/
`GX_NO_TEXTURE_DDS`, ambient script-state/log/LED/glass/GTAO hooks), which
created no ambient files, `save/script_state.json` or
`resources/settings.json`. Sequential baseline and parallel final modules
produced byte-identical `report.json`
(sha256 `fb47a94c502775f73f381a67331164943e29af17c9a6bb335eafad5c1f5dd978`)
and all five screenshots (`first`/`second`
`a779a9780bafae3f496098f61eb11e30b5b749d7d38e2f6a6a1e1ec85f4ba72c`,
`off` `6601a75260b80a73df3c8ad0767d73117443a3910d07a8a2245c3cabd862482e`,
`wader`/`wader_repeat`
`912838078491aae18fe498daf29879adc754714d9c195de12fd2d9e9820f0268`),
with renderer logs differing by timestamps, run paths, the local
`GX_SCRIPT_STATE=0` environment entry and load durations; strict C locale
(`LC_ALL=C PYTHONUTF8=0`) unit tests and the live gate pass.

<!-- [ai: idea=GX-I349] bounded parallel reflection-independence scenarios. -->
## Parallel reflection-independence scenarios

`scripts/reflection_independence_check.py` submits all five independent
captures (`neither`, `ssr`, `planar`, `both`, `ssr_repeat`) upfront to a
bounded `ThreadPoolExecutor` (`PARALLEL_JOBS = 4`, matching `CapturePool`'s
default nested bound) after loading the public reflection-lab preset and
creating the retained run directory, then resolves/validates them in original
order. `run_case` computes each deep-copied `variant(source, ssr, planar)` in
its worker while preserving the exact variant flags/model-param mapping. Local
`capture()` preserves the `--gfx --gfx-editor` invocation (1024x768, frames
31, shot frame 30, timeout 180, `check=True`), per-tag preset JSON and
renderer.log UTF-8 writes, environment overrides (`GX_FIXED_DT`,
`GX_GFX_PRESET_LOAD`, `GX_DOCK_TRACE`, `GX_AI_INPUT`, `GX_NO_SETTINGS_SAVE`),
GL-error rejection message, newest-shot load, NaN-safe RGB image load, dock
crop and `has_planar_capture()` return while routing through `scenario_env`.
`scenario_env` wraps `audit.scene_env({}, clean=True)`, strips extra ambient
hook prefixes/keys (`GX_BG_*`, `GX_CUBEMAP_*`, `GX_CURSOR_*`, `GX_DEBUG_*`,
`GX_DOCK_*`, `GX_GLASS_*`, `GX_HDRDUMP_*`, `GX_LED_*`, `GX_LOG_*`,
`GX_MATERIAL_DEBUG_*`, `GX_PHYSICS_*`, `GX_SCRIPT_*`, `GX_SKY_*`, `GX_SSR_*`,
`GX_SYNTH_*`, `GX_TEXTURE_*`, `GX_TEXTWRITER_*`, `GX_THEME_*`, `GX_WATER_*`,
`GX_WAVETABLE_*`, listed output/run keys including `GX_NO_TEXTURE_DDS`,
`GX_REFLECTION_DEBUG`, `GX_RUN_TESTS`, `GX_GLASS_TEST_MOVE`, `GX_GTAO`, and
any `GX_*_DUMP` suffix), forces `GX_SCRIPT_STATE=0` and `GX_SKIP_TESTS=1`
without mutating `os.environ`, then applies explicit overrides.
`capture_cases` preserves earlier capture failure precedence over later
submit failures, propagates submit/result interrupts immediately, closes the
pool in `finally` before metrics/validation/report/PASS, cancels pending work
on failure, preserves primary exceptions and reports cleanup errors to stderr
with empty-message type fallback; `ScenarioPool.close` cancels queued futures
when requested, waits outstanding futures (including after an interrupted
wait), then shuts down workers before re-raising interrupts. Variant
validation, metric thresholds (2.0/0.05 planar arms, 0.2/0.01 SSR-add arms),
exact repeat, failure retention suffix, report JSON, PASS output and retained
run directory remain unchanged.

`scripts/test_reflection_independence_check.py` grows 8 -> 24 tests covering
variant flags/deep-copy isolation and planar-capture detection, compare/repeat/
shape and threshold boundaries, GL-error regex, preset existence, pool
concurrency/construction limits/close/cancel/pending-task cancellation/keys
and interrupt-resistant future-wait/shutdown drain, ambient stripping with
hostile hooks and env immutability, local capture exact env/args/preset/
UTF-8 log/GL/missing-shot/existing-dir/crop controls, run_case variant
arguments, exact capture-case submission/result event order, submit/result/
cleanup/interrupt precedence, checks success
metrics/report/PASS, planar-flag and each threshold failure path, boundary
passes, source/preset read errors, main missing-binary/settings-order/relative-
path/error controls, precise Makefile recipe assertions and a normalized
top-level AST digest with negative controls. 93 distinct valid mutations fail
the unit suite with an isolated bytecode cache (87 detected by non-digest
assertions in addition to the AST digest, 6 digest-only; 11 duplicate mutation
definitions skipped by normalized AST digest). Two GPT-6.3 Astra read-only
review agents cover the implementation, tests and docs; follow-up confirmation
is recorded in the slice evidence notes.

Fresh check-fast profile on published main `1c0364c9`
(2026-12-31T18:54:49Z-19:02:21Z, 452 s wall; 363 commands; retained in
`2026-12-31/gx349-slice28-profile/`) ranks `reflection_independence_check.py`
12.4153 s next remaining unparallelized gate after slices 28-30 (ahead of
`decorative_glass_check.py` 11.44 s and `water_footstep_check.py` 10.75 s).

Measured with the same clean Debug binary built from published base
`25b828cf` (`4c3261b53f08852722df1e8122409c9fe00e1231979eb441e0aa54c3fe3bf648`,
24,184,080 B)/display: three-run median gate wall time 11.6932 -> 5.1460 s
(-6.5472 s, -55.99%); 5/5 profile events both; profiled process seconds median
11.1558 -> 12.7414 (+14.21% contention) show the wall saving comes from
overlap. Across all ten runs (three baseline timed, three parallel timed,
baseline/parallel parity, polluted ambient-hook and strict-C live), gate
stdout sha256
`4157c05bcf000c35f8a09b0082f7e5cfa71a5bef42dbeef8ae5d1e7cf2a5f8a8` was
byte-identical (polluted run included `GX_RUN_TESTS=1`, `GX_SKIP_TESTS=0`,
`GX_RAW_OUTPUT=1`, `GX_DOCK_DISABLE=1`, `GX_SSR_BOUNCES=3`,
`GX_SSR_HIZ_LEGACY_FEEDBACK=1`, `GX_SSR_NORMAL_FALLBACK_DEG=60`,
`GX_REFLECTION_DEBUG=1`, `GX_MATERIAL_DEBUG_MODE=baseColorMap`,
`GX_MATERIAL_DEBUG_RESOURCE`, `GX_MATERIAL_DEBUG_MATERIAL_INDEX=0`,
`GX_WATER_DEPTH_TINT_DIAGNOSTIC=1`, `GX_TEXTURE_PROBE`/`GX_NO_TEXTURE_DDS`,
ambient script-state/log/LED/glass/GTAO hooks, and created no ambient files,
`save/script_state.json` or `resources/settings.json`). All five per-tag
preset JSON fixtures were byte-identical across baseline/parallel/polluted
runs. `ssr`, `planar` and `ssr_repeat` screenshots were byte-identical across
all ten runs (`ssr`/`ssr_repeat`
`9b038c7f35284339662428608dbc770524d6378ef72997ee66f649da0ee5199b`,
`planar`
`3ced1aba5c8132e7986907ba349db8237339753861ba05678fe6856806b8cb39`).
`neither` and `both` each produced two baseline hashes whose images differ by
at most one channel-intensity level (max absolute channel delta 1; `neither`
`15ed704cea9c7b0d117ce8e6bd009d7a4f42fbdd94dce8d235212c94bac4ddc6`/
`f441a14ef0c171827846b2e625740bedeed0c61ea1662d47417380556950bdae`, max 18,593
pixels changed between hashes; `both`
`bdaa325d04f2d288c985a253dd52e24c89ddf92551e148e52bb38966721f1010`/
`c5c0fbab77cf3e2526ac3abf916379be63914d254f3a6678d517aebb91102693`, max 1 pixel).
Every parallel, parity, polluted and strict-C hash was one of these baseline
hashes (the four baseline timed/parity runs themselves produced both variants
for each tag). The one-level difference is consistent with rendering-rounding
variation; the cause was not independently established. Report JSON is
likewise not byte-identical but every value stays within baseline-observed
ranges: `planar_vs_neither` mean 10.228324-10.232990 (span 0.0046663);
`ssr_vs_neither` mean 2.993595-2.994374 (span 0.0007787), `changed_2`
325388-325406 (span 18) and fraction 0.4137522379557292-0.41377512613932294
(span 2.29e-5); `both_vs_planar` mean 0.6463758945465088-0.6463763117790222
(span 4.17e-7); all other metric fields constant; repeat exact (zero); every
run passes the unchanged thresholds. Renderer logs differ by timestamps, run
paths, the local `GX_SCRIPT_STATE=0` environment entry and load durations;
strict C locale (`LC_ALL=C PYTHONUTF8=0`) 24 unit tests and the live gate pass.

<!-- [ai: idea=GX-I349] bounded parallel decorative-glass scenarios. -->
## Parallel decorative-glass scenarios

`scripts/decorative_glass_check.py` submits all five independent captures
(`none`, `color`, `normal`, `both`, `repeat`) upfront to a bounded
`ThreadPoolExecutor` (`PARALLEL_JOBS = 4`, matching `CapturePool`'s default
nested bound) after creating the retained run directory, then resolves and
validates them in original order. Local `capture()` replaces the imported
`water_refraction_check.capture` while preserving the exact `--gfx
--gfx-editor` invocation (1024x768, `fps=None`, frames 30, shot frame 30,
`check=True` default), `input.json` write, renderer.log UTF-8 write,
`GL_INVALID_OPERATION` rejection message, newest-shot RGB float32 load, dock
crop and `(image, log)` return while routing through `scenario_env`.
`scenario_env` wraps `audit.scene_env({}, clean=True)`, strips extra ambient
hook prefixes/keys (`GX_BG_*`, `GX_CUBEMAP_*`, `GX_CURSOR_*`, `GX_DEBUG_*`,
`GX_DOCK_*`, `GX_GLASS_*`, `GX_HDRDUMP_*`, `GX_LED_*`, `GX_LOG_*`,
`GX_MATERIAL_DEBUG_*`, `GX_PHYSICS_*`, `GX_SCRIPT_*`, `GX_SKY_*`, `GX_SSR_*`,
`GX_SYNTH_*`, `GX_TEXTURE_*`, `GX_TEXTWRITER_*`, `GX_THEME_*`, `GX_WATER_*`,
`GX_WAVETABLE_*`, listed output/run keys including `GX_NO_TEXTURE_DDS`,
`GX_REFLECTION_DEBUG`, `GX_RUN_TESTS`, `GX_GLASS_TEST_MOVE`, `GX_GTAO`, and
any `GX_*_DUMP` suffix), forces `GX_SCRIPT_STATE=0` and `GX_SKIP_TESTS=1`
without mutating `os.environ`, then applies fixed-dt, dock-trace, preset-path
and explicit hook overrides. `fixture()` preserves the refractive sphere's
albedo/normal slot wiring, shadow/temporal state flags, injected normal map
and multiscale params. `capture_case()` preserves the fixture document,
`GX_AI_INPUT=0.2 key 295 1` hook and tag.log UTF-8 write. `capture_cases`
preserves earlier capture failure precedence over later submit failures,
propagates submit/result interrupts immediately, closes the pool in `finally`
before metrics/validation/report/PASS, cancels pending work on failure,
preserves primary exceptions and reports cleanup errors to stderr with
empty-message type fallback; `ScenarioPool.close` cancels queued futures when
requested and explicitly waits outstanding futures (including after an
interrupted wait) before executor shutdown, then drains before re-raising
interrupts. Metric keys/thresholds (max 1.0 and changed_2 >= 1000 for the four
map arms), exact repeat, failure suffix, report JSON, PASS output and retained
run directory remain unchanged.

`scripts/test_decorative_glass_check.py` grows 9 -> 27 tests covering fixture
slot wiring/deep-copy isolation/assets and state flags, compare/repeat/shape/
threshold boundaries, pool concurrency/construction limits/close/cancel/
pending-task cancellation/keys and interrupt-resistant future-wait plus
shutdown drain, ambient stripping with hostile hooks and env immutability,
local capture exact env/args/preset JSON/renderer.log UTF-8/GL/missing-shot
inherited failure/crop/existing-dir controls, capture_case fixture/log/hooks/
error behavior, exact submit-submit-submit-submit-submit-result-result-
result-result-result-close event order and cleanup/interrupt precedence,
checks success with four distinct non-additive arm changed counts and means,
real-image repeat-drift rejection, each max/changed threshold failure and
boundary, report JSON/PASS output/failure suffix, capture-error propagation,
main missing-binary/settings-order/relative-path/KeyboardInterrupt/error
controls, precise Makefile recipe assertions and a normalized top-level AST
digest with negative controls. 100 distinct valid mutations fail the unit
suite with an isolated bytecode cache (95 detected by non-digest assertions
in addition to the AST digest, 5 digest-only: four explicit UTF-8 encoding
writes and `main_guard`; 0 duplicate definitions). Strict-C locale tests and
the live gate pass with explicit encodings, but the standard-locale mutation
run does not independently detect every encoding omission. Two GPT-6.3 Astra
read-only review agents cover the implementation, tests and docs; follow-up
confirmation is recorded in the slice evidence notes.

Fresh check-fast profile on published main `1c0364c9`
(2026-12-31T18:54:49Z-19:02:21Z, 452 s; 363 commands; retained in
`2026-12-31/gx349-slice28-profile/`) ranks `decorative_glass_check.py`
11.44 s next remaining unparallelized gate after slices 28-31 (ahead of
`water_footstep_check.py` 10.75 s and `gfx_basic_mode_check.py` 10.48 s).

Measured with the same clean Debug binary built from published base
`28f87dfc` (`383ded30cfd094b4809ef5d23afc3732dc7afe53f0f06fa4022708e094dd0fae`,
24,187,272 B)/display: three-run median gate wall time 10.6925 -> 4.5553 s
(-6.1372 s, -57.40%); 5/5 profile events both; profiled process seconds median
10.3310 -> 11.4504 (+10.84% contention) show the wall saving comes from
overlap. Across all ten runs (three baseline timed, three parallel timed,
baseline/parallel parity, polluted ambient-hook and strict-C live), gate
stdout sha256
`5b642e76264dfd2239b0e1b93851c666d78d596bf23bfc8188a37818eb7ccfb3` was
byte-identical (polluted run included `GX_RUN_TESTS=1`, `GX_SKIP_TESTS=0`,
`GX_RAW_OUTPUT=1`, `GX_DOCK_DISABLE=1`, `GX_SSR_BOUNCES=3`,
`GX_SSR_HIZ_LEGACY_FEEDBACK=1`, `GX_SSR_NORMAL_FALLBACK_DEG=60`,
`GX_REFLECTION_DEBUG=1`, `GX_MATERIAL_DEBUG_MODE=baseColorMap`,
`GX_MATERIAL_DEBUG_RESOURCE`, `GX_MATERIAL_DEBUG_MATERIAL_INDEX=0`,
`GX_WATER_DEPTH_TINT_DIAGNOSTIC=1`, `GX_TEXTURE_PROBE`/`GX_NO_TEXTURE_DDS`,
ambient script-state/log/LED/glass/GTAO hooks, and created no ambient files,
`save/script_state.json` or `resources/settings.json`). All five screenshots
and `report.json` were byte-identical across baseline, parallel, parity,
polluted and strict-C runs; renderer logs differ by timestamps, run paths,
the local `GX_SCRIPT_STATE=0` environment entry and load durations. Strict C
locale (`LC_ALL=C PYTHONUTF8=0`) 27 unit tests and the live gate pass.

<!-- [ai: idea=GX-I349] bounded parallel water-footstep scenarios. -->
## Parallel water-footstep scenarios

`scripts/water_footstep_check.py` submits all four independent captures
(`off`, `normal`, `height`, `repeat`) upfront to a bounded `ThreadPoolExecutor`
(`PARALLEL_JOBS = 4`, matching `CapturePool`'s default nested bound) after
`source_checks()` and creating the retained run directory, then resolves and
validates them in original order. Local `capture()` replaces the imported
`water_refraction_check.capture` while preserving the exact `--gfx
--gfx-editor` invocation (1024x768, `fps=None`, frames 30, shot frame 30,
`check=True` default), `input.json` write, renderer.log UTF-8 write,
`GL_INVALID_OPERATION` rejection message, newest-shot RGB float32 load, dock
crop and `(image, log)` return while routing through `scenario_env`.
`scenario_env` wraps `audit.scene_env({}, clean=True)`, strips extra ambient
hook prefixes/keys (`GX_BG_*`, `GX_CUBEMAP_*`, `GX_CURSOR_*`, `GX_DEBUG_*`,
`GX_DOCK_*`, `GX_GLASS_*`, `GX_HDRDUMP_*`, `GX_LED_*`, `GX_LOG_*`,
`GX_MATERIAL_DEBUG_*`, `GX_PHYSICS_*`, `GX_SCRIPT_*`, `GX_SKY_*`, `GX_SSR_*`,
`GX_SYNTH_*`, `GX_TEXTURE_*`, `GX_TEXTWRITER_*`, `GX_THEME_*`, `GX_WATER_*`,
`GX_WAVETABLE_*`, listed output/run keys including `GX_NO_TEXTURE_DDS`,
`GX_REFLECTION_DEBUG`, `GX_RUN_TESTS`, `GX_GLASS_TEST_MOVE`, `GX_GTAO`, and
any `GX_*_DUMP` suffix), forces `GX_SCRIPT_STATE=0` and `GX_SKIP_TESTS=1`
without mutating `os.environ`, then applies fixed-dt, dock-trace, preset-path
and explicit hook overrides (explicit hooks still override the default preset
path). `fixture()` preserves flat normal detail, SSR/water state and
height-scale wiring; `source_checks()` reads shader/water/schema sources as
UTF-8 before creating a run directory; `capture_case()` preserves fixture
documents, per-tag JSON/tag.log UTF-8 writes and the deterministic footstep
hooks (`GX_WATER_RIPPLE_TEST/TRACE/TEST_AMP`) only on footstep cases.
`capture_cases` preserves earlier capture failure precedence over later submit
failures, propagates submit/result interrupts immediately, closes the pool in
`finally` before metrics/validation/report/PASS, cancels pending work on
failure, preserves primary failures against ordinary cleanup exceptions
(reported to stderr with empty-message type fallback), while cleanup
interrupts propagate after draining; `ScenarioPool.close` cancels queued
futures when requested and explicitly waits outstanding futures (including
after an interrupted wait) before executor shutdown, then drains before
re-raising interrupts. Metrics (`normal_vs_off` changed_2 >= 1000,
`height_vs_normal` >= 500, exact repeat), trace checks, failure suffix,
report JSON, PASS output and retained run directory remain unchanged.

`scripts/test_water_footstep_check.py` grows 6 -> 25 tests covering fixture
flat state/deep-copy isolation, prefixed/multi-trace parsing/contracts/
boundaries, compare/repeat/shape/threshold boundaries, source wiring/UTF-8
reads, pool concurrency/construction limits/close/cancel/pending-task
cancellation/keys and interrupt-resistant future-wait plus shutdown drain,
ambient stripping with hostile hooks and env immutability, local capture
exact env/args/preset JSON/renderer.log UTF-8/hook override/GL/missing-shot
inherited failure/RGBA RGB conversion/crop/existing-dir controls,
capture_case fixture/tag JSON/log/hooks/error behavior, exact
submit-submit-submit-submit-result-result-result-result-close event order
and cleanup/interrupt precedence, checks success with distinct non-additive
arm changed counts/means, real-image repeat-drift rejection, each threshold
failure/boundary, trace failure paths, capture/parse/source errors, main
missing-binary/settings-order/relative-path/KeyboardInterrupt/error
controls, precise Makefile recipe assertions and a normalized top-level AST
digest with negative controls. 131 distinct valid mutations fail the unit
suite with an isolated bytecode cache (125 detected by non-digest assertions
in addition to the AST digest, 6 digest-only: five explicit UTF-8 encoding
writes and `main_guard`; 0 duplicate definitions). Strict-C locale tests and
the live gate pass with explicit encodings, but the standard-locale mutation
run does not independently detect every encoding omission. Two GPT-6.3
Astra read-only review agents cover the implementation, tests and docs;
follow-up confirmation is recorded in the slice evidence notes.

Fresh check-fast profile on published main `1c0364c9`
(2026-12-31T18:54:49Z-19:02:21Z, 452 s; 363 commands; retained in
`2026-12-31/gx349-slice28-profile/`) ranks `water_footstep_check.py` 10.75 s
next remaining unparallelized gate after slices 28-32 (ahead of
`gfx_basic_mode_check.py` 10.48 s).

Measured with the same clean Debug binary built from published base
`31480e9c` (`5157bc8c6ee4ea697777e55c4a171fca762087d6b1760cfbceade0b3618933d1`,
24,181,688 B)/display: three-run median gate wall time 10.4242 -> 3.2329 s
(-7.1913 s, -68.99%); 4/4 profile events both; profiled process seconds median
10.1956 -> 12.2383 (+20.04% contention) show the wall saving comes from
overlap. Across all ten runs (three baseline timed, three parallel timed,
baseline/parallel parity, polluted ambient-hook and strict-C live), gate
stdout sha256
`7e431ed732ca8d2f3f1f6a73f39adef53e58d55c27e8e48d6b662c67ffd1601b` was
byte-identical (polluted run included `GX_RUN_TESTS=1`, `GX_SKIP_TESTS=0`,
`GX_RAW_OUTPUT=1`, `GX_DOCK_DISABLE=1`, `GX_SSR_BOUNCES=3`,
`GX_SSR_HIZ_LEGACY_FEEDBACK=1`, `GX_SSR_NORMAL_FALLBACK_DEG=60`,
`GX_REFLECTION_DEBUG=1`, `GX_MATERIAL_DEBUG_MODE=baseColorMap`,
`GX_MATERIAL_DEBUG_RESOURCE`, `GX_MATERIAL_DEBUG_MATERIAL_INDEX=0`,
`GX_WATER_DEPTH_TINT_DIAGNOSTIC=1`, `GX_TEXTURE_PROBE`/`GX_NO_TEXTURE_DDS`,
ambient script-state/log/LED/glass/GTAO hooks, and created no ambient files,
`save/script_state.json` or `resources/settings.json`). All four screenshots
and `report.json`
(`c0ade6484c3d3136fefed0585bc89addecc7f939ed6c397ca24d23693382d831`) were
byte-identical across all ten runs; renderer logs differ by timestamps, run
paths, the local `GX_SCRIPT_STATE=0` environment entry and load durations.
Strict C locale (`LC_ALL=C PYTHONUTF8=0`) 25 unit tests and the live gate pass.

<!-- [ai: idea=GX-I349] bounded parallel Basic-mode editor launches. -->
## Parallel Basic-mode editor launches

`scripts/gfx_basic_mode_check.py` submits all four independent editor
launches (`basic-100`, `basic-175`, `basic-reflection`, `basic-default`)
upfront to a bounded `ThreadPoolExecutor` (`PARALLEL_JOBS = 4`, matching
`CapturePool`'s default nested bound) after creating the retained output
directory, then resolves/validates them in original order. Local `run()`
preserves the exact `--gfx --gfx-editor --screenWidth 1024 --screenHeight 768`
command, cwd ROOT, timeout 120, merged stderr/stdout, ANSI stripping,
global OUT per-tag log UTF-8 writes, non-zero-exit diagnostics and
`GL_INVALID_OPERATION`/`0x502` rejection while routing the child environment
through `scenario_env`. `scenario_env` wraps `audit.scene_env({}, clean=True)`,
strips extra ambient hook prefixes/keys (`GX_BG_*`, `GX_CUBEMAP_*`,
`GX_CURSOR_*`, `GX_DEBUG_*`, `GX_DOCK_*`, `GX_GLASS_*`, `GX_HDRDUMP_*`,
`GX_LED_*`, `GX_LOG_*`, `GX_MATERIAL_DEBUG_*`, `GX_PHYSICS_*`, `GX_SCRIPT_*`,
`GX_SKY_*`, `GX_SSR_*`, `GX_SYNTH_*`, `GX_TEXTURE_*`, `GX_TEXTWRITER_*`,
`GX_THEME_*`, `GX_WATER_*`, `GX_WAVETABLE_*`, listed output/run keys including
`GX_NO_TEXTURE_DDS`, `GX_REFLECTION_DEBUG`, `GX_RUN_TESTS`,
`GX_GLASS_TEST_MOVE`, `GX_GTAO`, and any `GX_*_DUMP` suffix), forces
`GX_SCRIPT_STATE=0` and `GX_SKIP_TESTS=1` without mutating `os.environ`,
removes the injected `GX_EDITOR_DEFAULT_SCENE=0` opt-out so the original
showcase workload loads, and applies explicit gate overrides
(`GX_AUDIT_WINDOW=hidden`, `GX_NO_SETTINGS_SAVE=1`, `GX_DOCK_DISABLE=1`,
frames 80, scale, panel labs
0x3f, UI/layout traces), forced Basic/default level handling (popping
`GX_UI_LEVEL` for `basic-default`) and per-case reflection hooks. The
four-launch capture runs inside `audit.engine_default_settings()` so every
screen sees the private missing-settings path; `subprocess.run` pins
`encoding="utf-8"` so strict-C locale runs decode Unicode renderer output.
`capture_cases` resolves each submitted result in original order and invokes
the `checks` consume/validation callback immediately before resolving the next
case, preserving the serial base's mixed validation-versus-launch failure
precedence as well as earlier launch failure precedence over later submit
failures; it propagates submit/result interrupts immediately, closes the pool
in `finally`, cancels pending work on failure, preserves primary failures
against ordinary cleanup exceptions (reported to stderr with empty-message
type fallback), while cleanup interrupts propagate after draining; the outer
`ScenarioPool.close` cancels queued futures when requested and explicitly
waits outstanding futures (including after an interrupted wait) before
executor shutdown. Surface/section/reflection/layout/default-level/static
hierarchy validation order, report JSON, failure messages and PASS output
remain unchanged.

`scripts/test_gfx_basic_mode_check.py` grows 9 -> 27 tests covering
lab/section/reflection/layout contracts and trace parsing, static inventory,
pool concurrency/construction limits/close/cancel/pending-task cancellation/
keys and interrupt-resistant future-wait plus shutdown drain, ambient
stripping/env immutability, local run exact env/args/UTF-8 log/errors/timeout,
exact submit/result/close order and failure/cleanup/interrupt precedence,
checks success/report/settings-context ordering, surface/layout/reflection/
default/static failure paths, per-case consume/validation order and mixed
failure precedence, capture/settings/source errors, main
missing-binary/settings/relative-path/KeyboardInterrupt/error controls,
precise Makefile recipe assertions and a normalized top-level AST digest
with negative controls. 111 distinct valid mutations fail the unit suite with
an isolated bytecode cache (108 detected by non-digest assertions in
addition to the AST digest, 3 digest-only: two explicit UTF-8 encoding
writes and `main_guard`; 0 duplicate definitions). Strict-C locale tests and
the live gate pass with explicit encodings, but the standard-locale mutation
run does not independently detect every encoding omission. Two GPT-6.3
Astra read-only review agents cover the implementation, tests and docs;
follow-up confirmation is recorded in the slice evidence notes.

Fresh check-fast profile on published main `1c0364c9`
(2026-12-31T18:54:49Z-19:02:21Z, 452 s; 363 commands; retained in
`2026-12-31/gx349-slice28-profile/`) ranks `gfx_basic_mode_check.py` 10.48 s
next remaining unparallelized gate after slices 28-33.

Measured with the same clean Debug binary built from published base
`ef51b8cd` (`426681cf0e4de90faf41cb19df79f01598b525bf963ed6baeca5d08b4806efcc`,
24,180,096 B)/display: three-run median gate wall time 9.9963 -> 3.8351 s
(-6.1612 s, -61.63%).
The profile hook records no instrumented child events or process seconds for
this gate because `run()` invokes `subprocess.run` directly rather than
`audit.run_scene`; wall time comes from the outer profile. Across all ten runs
(three baseline timed, three parallel timed, baseline/parallel parity,
polluted ambient-hook and strict-C live), gate stdout sha256
`f6cd937db2fa367bb5a9db3ec5da82e5fdb7cd02d53b8278516343300921b097` was
byte-identical (polluted run included `GX_RUN_TESTS=1`, `GX_SKIP_TESTS=0`,
`GX_RAW_OUTPUT=1`, `GX_DOCK_DISABLE=1`, `GX_SSR_BOUNCES=3`,
`GX_SSR_HIZ_LEGACY_FEEDBACK=1`, `GX_SSR_NORMAL_FALLBACK_DEG=60`,
`GX_REFLECTION_DEBUG=1`, `GX_MATERIAL_DEBUG_MODE=baseColorMap`,
`GX_MATERIAL_DEBUG_RESOURCE`, `GX_MATERIAL_DEBUG_MATERIAL_INDEX=0`,
`GX_WATER_DEPTH_TINT_DIAGNOSTIC=1`, `GX_TEXTURE_PROBE`/`GX_NO_TEXTURE_DDS`,
`GX_UI_LEVEL=expert`, `GX_UI_SCALE=2.5`, `GX_GFX_PANEL_LABS=0xff`,
`GX_UI_TRACE=0`, `GX_GFX_LAYOUT_TRACE=0`, ambient script-state/log/LED/
glass/GTAO hooks, and created no ambient files, `save/script_state.json` or
`resources/settings.json`). All ten `report.json` files
(`8f69de028ab5cc5f78177aec18eba2e47205feb350462a18426cebc773e5146b`) were
byte-identical; parity base/final logs load the same showcase workload
(`gfx_showcase`, 966/966/964/966 lines per tag) and differ by timestamps,
private settings paths, environment entries (`GX_SHADER_CACHE_DIR`,
`GX_SCRIPT_STATE=0`) and their ordering, and load durations. Shared suite
guards
`gen_shader_inventory.py --check` and generated shader inventory remained
current. Strict C locale
(`LC_ALL=C PYTHONUTF8=0`) 27 unit tests and the live gate pass.

<!-- [ai: idea=GX-I349] bounded parallel specular-occlusion captures. -->
## Parallel specular-occlusion captures

`scripts/gfx_specular_occlusion_check.py` submits all four independent
showcase captures (`forward_off`, `forward_on`, `ssr_off`, `ssr_on`) upfront
to a bounded `ThreadPoolExecutor` (`PARALLEL_JOBS = 4`, matching
`CapturePool`'s default nested bound) inside one temporary root, then resolves
the forward pair and validates its mean/max/affected thresholds before
resolving and validating the SSR pair, preserving serial mixed
validation-versus-capture failure precedence. Local `capture()` preserves the
exact `--showcase` invocation (1024x768, frames 45, fps 60, shot frame 40,
timeout 180, `check=True`), newest-shot/load_rgb behavior and per-strength
missing-shot diagnostic while routing the child environment through
`scenario_env`. `scenario_env` wraps `audit.scene_env({}, clean=True)`, strips
extra ambient hook prefixes/keys (`GX_BG_*`, `GX_CUBEMAP_*`, `GX_CURSOR_*`,
`GX_DEBUG_*`, `GX_DOCK_*`, `GX_GLASS_*`, `GX_HDRDUMP_*`, `GX_LED_*`,
`GX_LOG_*`, `GX_MATERIAL_DEBUG_*`, `GX_PHYSICS_*`, `GX_SCRIPT_*`, `GX_SKY_*`,
`GX_SSR_*`, `GX_SYNTH_*`, `GX_TEXTURE_*`, `GX_TEXTWRITER_*`, `GX_THEME_*`,
`GX_WATER_*`, `GX_WAVETABLE_*`, listed output/run keys including
`GX_NO_TEXTURE_DDS`, `GX_REFLECTION_DEBUG`, `GX_RUN_TESTS`,
`GX_GLASS_TEST_MOVE`, `GX_GTAO`, and any `GX_*_DUMP` suffix), forces
`GX_SCRIPT_STATE=0`/`GX_SKIP_TESTS=1` without mutating `os.environ`, and
applies the exact fixed-dt/SSAO/forced-AO/SSR/TAA/bloom/fog overrides.
`capture_case()` creates per-tag run directories inside the temporary root;
shared forward/SSR pair validation and serial `live_forward_ab()`/
`live_ssr_ab()` helpers preserve all threshold/attenuation messages.
`run_live_cases()` preserves submit-result-validation order and deferred
submit errors; `live_parallel()` cancels pending work on failure and runs both
pool-close and temporary-directory cleanup so primary failures are preserved
against ordinary cleanup exceptions (reported to stderr as
`SPECULAR_OCCLUSION: FAIL — ...` with empty-message type fallback), while
cleanup interrupts propagate after draining; cleanup errors on success raise
`RuntimeError` after both cleanups run. The pool close cancels queued futures
when requested and waits outstanding futures (including after an interrupted
wait) before shutdown. Formula/source controls, PASS/FAIL output and exit
codes remain unchanged.

`scripts/test_gfx_specular_occlusion.py` grows 6 -> 24 tests covering formula
bounds and source-wiring/read errors, pool concurrency/construction limits/
close/cancel/pending-task cancellation/keys and interrupt-resistant
future-wait plus shutdown drain, ambient stripping with hostile hooks and env
immutability, capture exact env/args/newest/load/missing-shot behavior,
strength/SSR environment overrides across all four combinations, capture_case
directory/args/error behavior, AB metric shape/mean/max/fraction controls,
forward/SSR threshold equality and below-threshold failures, luma attenuation
margins, serial AB helpers,
exact submit/result order and mixed validation/launch/submit/interrupt
precedence, live_parallel pool/temp cleanup/error/interrupt behavior, main
PASS/error/KeyboardInterrupt behavior, precise Makefile recipe assertions and
a normalized top-level AST digest with negative controls. 93 distinct valid
mutations fail the unit suite with an isolated bytecode cache (92 detected by
non-digest test failures or errors in addition to the AST digest, 1
digest-only: `main_guard`; 0 duplicate definitions). Two GPT-6.3 Astra
read-only review agents cover the implementation, tests and docs; follow-up
confirmation is recorded in the slice evidence notes.

Fresh check-fast profile on published main `15a10010`
(2027-01-01T10:19:06Z-10:25:54Z, 408 s; 363 commands; retained in
`2026-12-31/gx349-slice34-profile/`) ranks `gfx_specular_occlusion_check.py`
9.30 s (nested make 9.63 s) top remaining unparallelized gate after slices
28-34 (ahead of `glass_normal_check.py` 9.08 s and
`light_culling_specular_check.py` 9.04 s).

Measured with the same clean Debug binary built from published base
`15a10010` (`7aed35eef4848abe8108e88ebad935927d65a3ad175b0ea1bb638a8e776bc421`,
24,183,288 B)/display: three-run median gate wall time 11.3282 -> 4.5495 s
(-6.7787 s, -59.84%); 4/4 profile events both; profiled process seconds median
11.1118 -> 16.0932 (+44.83% contention) show the wall saving comes from
overlap. Across all ten runs (three baseline timed, three parallel timed,
baseline/parallel parity, polluted ambient-hook and strict-C live), gate
stdout sha256
`cfc486383febac2e42985debd509d3d04cefdc65d692b0e9cd14d06cffd818a1` was
byte-identical (polluted run included `GX_RUN_TESTS=1`, `GX_SKIP_TESTS=0`,
`GX_RAW_OUTPUT=1`, `GX_DOCK_DISABLE=1`, `GX_SSR_BOUNCES=3`,
`GX_SSR_HIZ_LEGACY_FEEDBACK=1`, `GX_SSR_NORMAL_FALLBACK_DEG=60`,
`GX_REFLECTION_DEBUG=1`, `GX_MATERIAL_DEBUG_MODE=baseColorMap`,
`GX_MATERIAL_DEBUG_RESOURCE`, `GX_MATERIAL_DEBUG_MATERIAL_INDEX=0`,
`GX_WATER_DEPTH_TINT_DIAGNOSTIC=1`, `GX_TEXTURE_PROBE`/`GX_NO_TEXTURE_DDS`,
ambient script-state/log/LED/glass/GTAO hooks, and created no ambient files,
`save/script_state.json` or `resources/settings.json`). Strict C locale
unit tests (`LC_ALL=C PYTHONUTF8=0`) 24 tests pass; the live gate passes with
the same locale plus `PYTHONIOENCODING=utf-8` because the inherited PASS line
contains an em dash.

<!-- [ai: idea=GX-I349] bounded parallel glass-normal captures. -->
## Parallel glass-normal scenarios

`scripts/glass_normal_check.py` submits all four independent captures
(`no_map`, `smudge`, `imperfection`, `smudge_repeat`) upfront to a bounded
`ThreadPoolExecutor` (`PARALLEL_JOBS = 4`, matching `CapturePool`'s default
nested bound) after creating the retained run directory, then resolves and
validates them in original order. Local `capture()` replaces the imported
`water_refraction_check.capture` while preserving the exact `--gfx
--gfx-editor` invocation (1024x768, `fps=None`, frames 30, shot frame 30),
`input.json` and renderer.log UTF-8 writes, `GL_INVALID_OPERATION` rejection,
newest-shot RGB float32 load, dock crop and `(image, log)` return via
`scenario_env` wrapping `audit.scene_env({}, clean=True)`, stripping extra
ambient prefixes/keys, forcing `GX_SCRIPT_STATE=0`/`GX_SKIP_TESTS=1` and
removing the injected `GX_EDITOR_DEFAULT_SCENE` opt-out without mutating
`os.environ`, then applying explicit overrides. `fixture()` preserves
refractive-sphere injected-normal-map wiring, state flags and source
deep-copy isolation; `capture_case()` preserves fixture JSON/tag.log UTF-8
writes and hooks. `capture_cases` preserves earlier capture failure precedence
over submit failures, propagates interrupts, closes the pool finally, cancels
pending work and preserves primary failures against ordinary cleanup errors
with empty-message fallback; `ScenarioPool.close` cancels queued futures when
requested and waits outstanding futures (including after interrupted wait)
before shutdown. Metrics/thresholds/report JSON/failure suffix/PASS output and
run retention remain unchanged.

`scripts/test_glass_normal_check.py` grows 6 -> 11 tests covering fixture
map wiring/deep-copy/refractive-count controls, compare/require boundaries
including exact 2.0 pixels and 499/500 map-delta cases, pool concurrency/
construction limits/close/cancel/pending cancellation/keys and
interrupt-resistant future-wait plus shutdown drain, ambient stripping with
hostile hooks/env immutability, local capture exact env/args/binary/dimensions/
screenshot-dir/newest-shot/dock-viewport/UTF-8 log/varying-RGBA RGB float32
crop/GL/existing-dir controls, capture_case fixture/JSON/log/hooks/error
behavior, exact submit tuples/result identities/close order, worker-vs-submit
precedence and submit interrupts, cleanup errors, checks success/report/
threshold failures/real repeat drift/boundaries, main missing-binary/settings/
error controls, precise Makefile recipe assertions and a normalized top-level
AST digest with negative controls. 66 distinct valid mutations fail with
isolated bytecode cache (62 detected by non-digest test failures or errors in
addition to the AST digest, 4 digest-only: three explicit UTF-8 encoding
writes and `main_guard`; 0 duplicates). Two GPT-6.3 Astra read-only review
agents cover the implementation, tests and docs; follow-up confirmation is
recorded in the slice evidence notes.

Fresh profile on published main `15a10010` (`2027-01-01T10:19:06Z`-
`10:25:54Z`, 408 s; retained in `2026-12-31/gx349-slice34-profile/`) ranks
`glass_normal_check.py` 9.08 s next top remaining unparallelized gate after
slice 35.

Measured with the same clean Debug binary built from published base `386590e1`
(`de3831236cb3ab2ce6369399f7874a1c0dc709536ead7e874b7f1f96512efa0e`,
24,178,504 B)/display: three-run median gate wall time 8.4346 -> 2.5019 s
(-5.9327 s, -70.34%); 4/4 profile events both; process seconds median
8.1781 -> 9.0763 (+10.98% contention). Across all ten runs (3 baseline timed,
3 parallel timed, baseline/parallel parity, polluted ambient-hook and strict-C
live), gate stdout sha256
`e021641c5e671275bf6c6eabc1adc28d32d1f5f8f9eaa3cad2f1a56e6ae25932` was
byte-identical (polluted included hostile material/SSR/DOCK/reflection/water/
texture/script/LED/glass/GTAO and default-scene hooks and created no ambient
files/settings/script state). Strict-C locale 11 tests and live gate pass.

<!-- [ai: idea=GX-I287] bounded identical-control reuse pilot. -->
## Control reuse pilot (opt-in)

`scripts/gfx_post_coverage_check.py` keeps the independent 12-launch
reference path as its default gate behavior. Two opt-in CLI modes exercise
the first bounded identical-control reuse pilot:

```bash
python3 scripts/gfx_post_coverage_check.py --reuse-controls
python3 scripts/gfx_post_coverage_check.py --compare-controls \
  --report /tmp/opencode/post-coverage-compare.json
```

`--reuse-controls` runs 10 launches instead of 12: the palette and interlace
healthy off-state captures are reused only by their own rejected-copy arms
(two fewer launches), while both injected rejected-copy launches remain
distinct and all coverage, alpha, partial-write and rejected-copy assertions
run independently. Before reuse, the consumer verifies the producer's exact
request identity (scene, probe environment, extent, frame rate, binary/build
inputs and frame set), fresh run root and capture directory, `llvmpipe`
renderer record, producer dump frames, finite frames, content digest and
mismatched-config rejection; output records the producer role, consumer role,
request id and frame digest without private paths. Palette and interlace
injected copy failures must emit and match the `FINAL_FILTER_COPY` trace at
the target frame with `rejected=1 injected=1`; missing or uninjected traces
fail.

`--compare-controls` runs the independent 12-launch reference and the
10-launch reuse path in separate scratch roots and requires exact (within
`1e-6`) frame agreement between each reference control and its independent
recapture, between the shared controls and the reference controls, and
between the distinct reference/reuse rejected-failure launches. `--report`
writes a local JSON summary with launch counts, wall seconds, producer/
consumer links, request/frame digests and comparison deltas; it is developer
evidence, not an admission or receipt input. Default execution, gate/plan
membership, cache policy and strict receipts are unchanged until comparison
evidence is reviewed and the default is deliberately changed.

## Result states

| State | Meaning |
|---|---|
| `PASS` | the gate/command ran on this revision and its own assertions passed; the summary counts fresh passes only. |
| `SKIP` | explicit unavailable/optional work (including missing optional tools); it is **not** a `PASS` and is counted separately. |
| `BLOCKED` | a required or context-required capability is missing; blocks strict admission/release plans. |
| `CACHED` | a developer content-cache hit; never fresh admission/certificate evidence. |
| `RETRY` | a failed first verdict followed by one recorded retry; both verdicts stay attached to the record/receipt. |
| `no-op` | an empty affected-gate plan selected zero gates; exits 0 but is **not** verification evidence. |

Native `--test-only` recipes (`check-cpu`, `check-fast`, texture registry and
the kernel/light-bounds wrappers) use `scripts/unit_result.py` to require exit
0, `TEST_ONLY: 0 errors` and the real-suite witness
`PLATFORM PATH tests: all passed`, rejecting the Lean Release stub
(`TESTS: not built into this release`). Scene smokes in `check-cpu`/`check-fast`
go through `scripts/smoke_run.py`: success stays quiet and removes its log;
failure retains the log under scratch and prints a bounded tail plus the exact
replay command, timeout and log path.

<!-- [ai: idea=GX-I270] build-free plan/environment previews, report-only. -->
## Build-free previews

```bash
make plan-changed BASE=origin/main TIER=quick
PLAN_JSON=1 make plan-changed BASE=origin/main
make env-preview
ENV_JSON=1 CONTEXT=release make env-preview
```

`plan-changed` calls `scripts/gates.py plan` without the `all`/`check-cpu`
prerequisite. It prints the selected gates and reasons plus a context line with
resolved base/head, changed-path count, untracked policy, selected count and
required capabilities; `PLAN_JSON=1` (`--json`) includes the full path list
and context object. `BASE=HEAD` compares staged/worktree changes only — pass an
explicit base/ref for committed branch work. The CLI `--changed` includes
untracked paths unless `--no-untracked`; the Make targets keep the changed
lane's default of excluding untracked files unless `CHECK_CHANGED_UNTRACKED=1`.
An empty plan prints `GATES: no affected gates` with its reason and is **not**
verification evidence.

`env-preview` uses the existing `gate_capabilities` probes and manifest
metadata to report local capability details, gates requiring each capability,
and local `PASS`/`SKIP`/`BLOCKED` preview counts (required or
context-required missing capability -> `BLOCKED`, optional capability ->
`SKIP`, opt-in/release-only outside request -> `SKIP`). It is report-only: it
never builds, installs tools, runs gates, or writes receipts/cache. Neither
preview changes gate selection, plans, receipts or required gates.

## Full evidence lane

```bash
make check-all
```

`check-all` runs `check-cpu` and the complete `release` plan and writes
`build/receipts/check-all.json`. It is additive to `make check`: admission
stays the smaller `admission` plan. The lane is now the `platinum` receipt
requirement (`receipt_plan = "release"`) and is green at `949c1a3`:
**212/212** in 2453.3 s wall.

<!-- [ai: GX-I252 early shader-inventory freshness preflight and single-pass check.] -->
## Shader-inventory preflight

`check-cpu` (and therefore `check`, `check-changed` and `check-all`) and
`check-fast` run `python3 scripts/gen_shader_inventory.py --check` before
their first test or GPU work. The full `shader-inventory` gate remains in the
release plan; `scripts/shader_inventory_check.py` now runs
`gen_shader_inventory.py --check --json PATH` once so freshness verification
and JSON report validation use the same inventory snapshot. A stale index
stops the lane without regenerating files.

## Named plans

`plans.toml` is the evidence-scope source for named lanes. Each plan fixes an
explicit gate list or a tier selection, the capability context, strictness and
cache policy. `scripts/gate_plan.py check` validates membership, duplicates,
selection exclusivity and strict cache; `make gate-plan-check` runs that plus
the plan contract tests. The summary runner accepts `--plan admission`,
`--plan check-fast` or `--plan release`; strict plans reject `--only`,
`--exclude`, `--full`, a conflicting `--context` and any cache use. Developer
filters remain available only without a plan. `check-plan-check` now verifies
that the Make lanes use the named plans and that the legacy
`CHECK_GPU_GATES`/`CHECK_FAST_GPU_GATES` variables mirror the plan membership.

Current admission is the 32-gate `admission` plan; `release` expands to all
212 non-superseded quick/full gates.

## Runner policy

Each gate uses its manifest `timeout` unless `--timeout` overrides it. The
runner starts every gate in its own process session and kills the whole group
on timeout, so module/engine children do not survive. A sequential retry is
allowed only when the manifest `retries` budget is positive; the retry pass is
never written to the gate cache, so a semantic failure followed by a flaky
pass cannot become reusable evidence. The first verdict, duration, parallel
verdict and retry reason stay attached to the record and receipt.

## Run receipts

Every summary run can emit one versioned receipt (`--receipt PATH`); the
admission and release Make lanes write `build/receipts/check-gpu.json`,
`build/receipts/check-fast-gpu.json` and `build/receipts/release.json`. The
receipt binds:

- manifest path, byte size and SHA-256;
- the ordered gate plan and its manifest-bound digest;
- binary path, byte size and SHA-256;
- git HEAD/branch and tracked-worktree dirtiness;
- request scope (`only`, `exclude`, jobs, cache, timeout), context and plan
  name;
- per-gate status, duration, verdict, cache/provenance and completion;
- settings-seed, hardware and published-environment identity.

The summary JSON embeds the same receipt. Verify a standalone receipt with
`make receipt-check` (or
`python3 scripts/gate_receipt.py build/receipts/check-gpu.json`; add `--strict`
for canonical uncached dispatcher PASS evidence). A certificate can consume
receipts with `certify.py --receipt PATH`; it rejects a receipt from another
manifest, binary, commit or dirty tree, rejects summary/receipt status
conflicts, and requires a recorded clean tree (`tracked_dirty is False`) when
clean provenance is required; missing or null dirty state fails closed.
`--require-receipt-plan NAME` requires that named plan to cover every class
gate. `platinum` requires the `release` plan receipt, so `ONLY`/`SKIP`/cache
runs still cannot satisfy that token.

Strict plan receipts consumed by certificates must also pass
`gate_receipt.verify_strict`: gate IDs are nonempty, unique and ordered like
the plan; flags (`ok`, `cached`, `retried`, `timed_out`) are exact booleans
and durations are finite and nonnegative; every gate row is a `PASS` with
`provenance_source = "dispatcher"`, integer `returncode = 0`,
`timed_out = false`, no cache row/count/cache key; and any recorded retry has
a positive `retry_budget`, nonempty first verdict, finite first duration
bounded by the total gate duration and a recognized retry kind. The receipt
context must match the plan policy, and a supplied request context must agree
with it. Generic `gate_receipt.py` verification remains available for
diagnostic/failed/developer receipts and cached developer runs.

## Inventory

```bash
make check-plan
make check-plan CHECK_PLAN_JSON=build/check-plan.json
make check-plan-check
make check-cpu
make check-cpu-tests-parallel
make check-gpu
```

`check-plan` parses the Makefile recipes, expands recursive `make -s` targets,
joins continuations and reports:

- direct, expanded and unique command counts;
- duplicate test/script invocations (echo headers and recursive make wrappers
  are excluded);
- exact commands shared by `check` and `check-fast`;
- scripts that are both invoked directly and declared in `gates.toml`.

`check-plan-check` also consumes the CPU test manifest
(`scripts/fixtures/check_cpu_tests.txt`) and fails if a manifest test also
appears in the expanded `check` lane. `check-fast` runs its 70 direct unittest
commands shared with the CPU manifest through `scripts/check_cpu_runner.py`
using `scripts/fixtures/check_fast_tests.txt`; the remaining three direct
tests and all sub-target tests keep their original serial recipe positions.
The check verifies the fast manifest is a unique subset of the CPU manifest,
every CPU-matching direct fast test is listed, no fast test also runs directly,
and the single runner invocation uses `--jobs $(CPU_TEST_JOBS)`. Replacing
those 70 serial test lines with the runner invocation preserves the exact
ordered non-test recipe; the fast lane still runs one process per test with
each test's failure visible.

The default report inspects both lanes. `--target check` or
`--target check-fast` narrows it. `--check` (the `check-plan-check`
target) fails on duplicate test invocations and verifies the nine
GX-I184 dedup-owned tests are still reachable through their sub-targets.

<!-- [ai: idea=GX-I289] one default build per aggregate invocation; standalone targets keep all. -->
### Build wrapper ownership

`all` is phony and runs `bash build.sh $(BUILD_TYPE)`. Recursive calls from
`check`, `check-cpu`, `check-fast`, `check-all` and `check-changed` whose
child target has an `all` prerequisite pass GNU Make's invocation-local
`--old-file=all` after the target name (37 audited calls: 2 + 13 + 20 + 1 + 1),
because the owning aggregate already ran the single default build. Standalone
targets keep their `: all` prerequisite and an independent invocation runs the
build wrapper once; no persistent stamp, exported skip flag or `MAKELEVEL`
heuristic is used. `build.sh` configure-cache behavior, alternate build trees,
gate order, strict plans and receipts are unchanged. `check-plan-check`
rejects a missing `--old-file=all` on a build-dependent recursive call and
rejects the option on a non-build target; `test_check_plan.py` includes a
disposable GNU Make fixture proving one build per aggregate (including `-j4`),
standalone builds, detection of a missing suppression, and that a failed
parent build never launches children.

<!-- [ai: GX-I253 lane profile grouping, metadata and shell timestamps.] -->
## Timing

```bash
make check-profile CHECK_TARGET=check
make check-profile CHECK_TARGET=check-fast \
  CHECK_PROFILE_JSON=build/check-fast-profile.json \
  CHECK_PROFILE_LOG=build/check-fast-profile.jsonl
```

`check-profile` runs the selected lane through `scripts/check_shell.py`, a
drop-in `/bin/sh` proxy that writes one JSONL timing record per recipe command
with elapsed time and wall-clock start/end timestamps. The summary marks nested
`make` totals; `leaf_seconds` excludes them so totals are not double-counted.
It also records grouped command categories (`nested_make`, `build`,
`build_internal`, `native_test`, `python_suite`, `direct_display`,
`dispatcher`, `python_script`, `other`), the git revision/branch/dirtiness,
the selected binary path/size/SHA-256, lane job counts and ISO start/finish
timestamps. Recursive `make` invocations include absolute paths such as
`/usr/bin/make`; commands run by CMake-generated Makefiles inside a
`build.sh` wrapper are grouped as `build_internal` through wall-clock interval
containment. Both `nested_make` totals and `build_internal` child details are
excluded from `leaf_seconds` so nested work is not double-counted. Profiling
adds a Python proxy invocation per recorded command; in the fast lane the
instrumentation residual is about 2% of wall time, so compare leaf/category
totals rather than treating profiled wall time as the unprofiled lane cost. A
full `make check` profile is intentionally explicit because it repeats the
admission run.

<!-- [ai: GX-I254 opt-in gate-internal process profile.] -->
## Gate-internal profile

Set `GX_GATE_PROFILE_JSON` for one gate script to record its child process
timings without changing gate output or verdicts:

```bash
GX_GATE_PROFILE_JSON=/tmp/opencode/editor_input-profile.json \
  DISPLAY=:1 python3 scripts/editor_input_check.py
```

`scripts/gate_profile.py` is opt-in and does nothing when the variable is
unset. It records every instrumented subprocess (`audit_common.run_scene`,
layout/editor engine calls and native compile probes) with label, program,
elapsed seconds, offset, return code and error, plus total wall time,
process seconds, wall-minus-process residual seconds and per-label totals.
`gate_scratch.py` passes the variable to the child gate and detaches the
wrapper so the child profile is not overwritten.

When a script uses `audit_common.CapturePool`, the profile payload also
includes `capture_pools`: per-call `requests`, cached/retried/recovered/failed
keys, attempt counts split into `parallel` and `serial-recovery` phases, total
and per-key first-failure causes, and concurrency metadata. The dispatcher
sets `GX_AUDIT_GATE` and `GX_AUDIT_OUTER_JOBS` for each child gate, so a pool
summary records `inner_jobs`, `outer_jobs`, `worker_bound` and
`concurrency_scope` (`outer-and-nested` or `nested-only`), and the top-level
`concurrency` object records the gate/outer jobs even without captures.
Capture retry semantics are unchanged by this diagnostics instrumentation
(parallel attempts plus serial recovery, up to five attempts at the default
`retries=1`); attempts are observational profile data, never gate verdicts or
receipt/cache inputs, and strict receipts remain unchanged. This is a
profiling aid, not a gate or receipt input; gates, plans, cache policy and
receipts are unchanged.

<!-- //ai: GX-I186 gate telemetry wrapper. -->
## Telemetry wrapper

`scripts/gate_telemetry.py` runs an explicit command under a bounded JSONL
timeline and watchdog. It records PSI CPU/memory/IO pressure, `meminfo`,
per-disk throughput, load average and optional GPU state; it writes a summary
and aborts by default on high memory/IO pressure, low available memory, high
GPU temperature or timeout. Use it around a controlled serial gate, not as a
replacement for admission:

```bash
python3 scripts/gate_telemetry.py --out /tmp/opencode/gate.jsonl \
    -- make check-gpu
```

The wrapper does not start display/GPU work on its own. `--no-abort`,
`--no-gpu`, `--seconds` and `--devices` support CPU-only monitoring and
report-only runs. See `docs/debugging.md`.

<!-- //ai: GX-I186 dry-run-first host-freeze isolation matrix. -->
### Isolation matrix

`scripts/isolation_matrix.py` is the dry-run-first companion for the host
freeze isolation plan. It prints six steps and executes nothing by default:

1. external proof/annealer alone (`--proof-command`);
2. gX CPU-only lane (`make check-cpu` by default);
3. one serial display gate (`reflection-regions` by default);
4. `check-gpu` with `AUDIT_JOBS=1`;
5. `check-gpu` with `AUDIT_JOBS=2`;
6. proof and gX together (`--combined-command`).

Only `--run --step N` executes one step, always through
`scripts/gate_telemetry.py`; the matrix is never launched all at once.
Display/GPU steps require `--allow-display`, step 6 also requires
`--allow-combined`, and evidence paths under `/mnt/Data1`, `/mnt/Data3` or
`/mnt/share` are refused. The default evidence root is
`/tmp/opencode/gx-isolation`.

```bash
python3 scripts/isolation_matrix.py
python3 scripts/isolation_matrix.py --run --step 2
python3 scripts/isolation_matrix.py --run --step 3 --allow-display --display :1
```

Step 2 may run while the sdb test is active only if `/mnt/Data1` stays idle;
the default `make check-cpu` includes the gX Lean/proof gates. Use
`--cpu-command` for a narrower CPU-only lane. The planner cannot verify that
the sdb SMART test is complete or that a display is dedicated.

## Current measured baseline

The canonical `check-plan` inventory (after the GX-I184 lane slice,
2026-11-30) is:

- `check`: a 4-command wrapper (`check-cpu` then `check-gpu`), 226 after
  expanding recursive sub-targets and 218 unique semantic keys.
- `check-cpu`: 134 direct recipe commands, 220 expanded, 212 unique and 0
  duplicate test invocations.
- `check-fast`: 170 direct, 272 expanded and 272 unique; its 70 direct
  unittest commands shared with the CPU manifest run through
  `scripts/fixtures/check_fast_tests.txt` and `scripts/check_cpu_runner.py`
  at `CPU_TEST_JOBS`; the remaining three direct tests and sub-target tests
  retain their serial recipe positions.
- Nine CPU tests that were invoked directly and through a sub-target run only
  through their owning sub-targets; `check-plan-check` pins that map.
- `check-gpu` runs 26 console/editor/scene/texture/color, reflection,
  diffraction, display-transform, fog and LED gates through
  `audit_summary.py --only ... --context check --no-cache --jobs 2`.
  The measured lane run was 478.7 s wall for 918.8 s of gate work
  (26/26 passed). `check` is now only the two-lane wrapper; `check-cpu`
  keeps the unit/static/kernel/proof commands in their original order.
- `check-cpu-tests-parallel` runs the checked 74-test manifest
  (`scripts/fixtures/check_cpu_tests.txt`) concurrently through
  `scripts/check_cpu_runner.py`. It keeps one process per test, validates
  every referenced test file, and is now called by `check-cpu`; the measured
  run is 9.9 s at four jobs. The nine dedup-owned and other sub-target tests
  remain in their sub-targets.
- `check-fast-gpu` preserves the three mixed-target display gates
  (`reflection-regions`, `gfx-preset-external`, `gfx-ui-domains`) after
  their unit tests stay in the sub-targets; measured 11.5 s wall for 21.6 s
  of gate work (3/3). `check-plan-check` validates both gate lists against
  `gates.toml` and confirms both lanes are invoked.
- `wrap-check-full` ran `make check` and `audit-summary-full`, duplicating
  GPU gates. The `version-gate` full path now runs `check-cpu` followed by
  the complete `audit-summary-full`: the CPU lane runs once, the full gate
  matrix (including the 26 check-gpu gates) runs once, and the JSON evidence
  stays complete. `audit_summary.py --exclude` remains available for
  targeted local runs.

The earlier line-based manual count (246/219) did not join continuations or
skip recipe comments; `check-plan` is the canonical number.

The report is intentionally conservative: `gate_scratch.py` gate runs are
keyed by `--name`, and display headers/echo lines are not treated as work.
Coverage parity is required before any target split or command removal.
