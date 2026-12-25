<!-- //ai: GX-I120 first slice; local-only quick report. -->
<!-- [ai: idea=GX-I301, reason="renderer class and startup failure diagnostics"] -->
# Local diagnostics report

Status: first slice (quick mode), GX-I120. Local-only by contract: no
telemetry, no upload, no background collection and no stable machine ID.

## Quick report

```bash
python3 scripts/gx_diagnose.py --out reports/
```

The report writes one JSON file and a human-readable Markdown summary under
`reports/` (gitignored). It runs:

1. the engine version/revision/build identity;
2. `--hw-report` for GL caps, renderer class (software vs hardware string),
   the hardware tier and its branch reason;
3. `--test-only` for the offline unit suite, validated through
   `scripts/unit_result.py` (`require_suite=True`) before log truncation;
4. a fixed 1024x768 title smoke with a hidden audit window;
5. coarse OS, CPU, memory, GPU-vendor and audio-device facts.

When the launch fails before `--hw-report` can print a hardware block, `gpu`
stays `status=unavailable` and carries a coarse `startup_failure` class
derived from the engine log (`no_display`, `context_failed`,
`glfw_init_failed` or `forced_failure`). The report never substitutes a
hardware guess for missing caps; the unavailable hypothesis lists the
matching next checks and still recommends `--test-only` for CPU-only work.
When a working context identifies a software rasterizer (for example
llvmpipe), `gpu.renderer_class=software` adds a `software_renderer` finding
and `H_SOFTWARE_RENDERER` hypothesis so timings are not mistaken for
hardware-GPU evidence. When `GX_VIRTUAL_GPU` / `GX_VIRTUAL_VRAM_MB` clamped
caps or budget, `gpu.virtual_gpu`/`virtual_vram_mb` add a `simulated_gpu`
finding and `H_VIRTUAL_GPU` hypothesis; the attempt is never hardware
compatibility or FPS evidence. Quick-report subprocesses strip ambient `GX_*`
hooks (including virtual-GPU and low-GPU preview hooks) so inherited
development settings cannot contaminate the report; the parser still accepts
the virtual-GPU lines from archived logs and unit fixtures.

Example:

```text
GX_DIAGNOSE: quick report written
  JSON: reports/gx-report-...json
  Markdown: reports/gx-report-...md
  Privacy: anonymous default; raw identifiers omitted
```

## Unit-suite result integrity

<!-- [ai: idea=GX-I279] strict diagnostic unit witness and sanitized reason. -->
The quick report validates the complete captured `--test-only` output through
`scripts/unit_result.py` with `require_suite=True` before the log preview is
bounded to `MAX_LOG_BYTES`. Passing requires exit 0, `TEST_ONLY: 0 errors` and
the real-suite witness `PLATFORM PATH tests: all passed`; the Lean Release
test stub (`TESTS: not built into this release`), a bare zero-error summary
or a missing marker is recorded as `fail`, not `pass`. A timeout or launch
error remains `error`.

`runs.unit_tests` keeps only `status`, `exit_code`, numeric `errors` and
`duration_ms`; non-pass results add one sanitized failure reason code
(`exit_nonzero`, `missing_zero_errors`, `release_stub`, `missing_suite`,
`timeout`, `execution_error` or `nonzero_errors`). Raw logs, paths and
environment data are never written to the report.

## Privacy

Default mode is **anonymous**, meaning no direct identifiers are collected:

- no hostname, username, home path or environment dump;
- no IP/MAC address, serial or process list;
- no screenshots or full logs;
- no stable machine fingerprint; the report ID is random;
- CPU model and raw GPU vendor/renderer/driver strings are omitted;
- reports are local files, never uploaded.

`--include-identifiers` is an explicit opt-in for deep driver/CPU analysis. It
adds raw CPU model, GPU vendor/renderer/version/GLSL and exact memory size.
Review the file before sharing it.

The report is evidence, not a support certification. Quick mode is not a
benchmark and does not measure frame time.

## Compare two reports

```bash
python3 scripts/gx_diagnose.py compare before.json after.json \
  --out reports/compare
```

Comparison checks the report schema, revision, dirty state and run recipe
before classifying differences:

| Status | Meaning |
|---|---|
| `comparable` | same revision/dirty state, same recipe |
| `comparable_with_caveat` | both worktrees dirty; code identity is not proven |
| `not_comparable` | revision, mode, dirty state or recipe differs |

Differences are classified as `environment`, `configuration`, `regression`,
`improvement`, `unexplained` or `not_comparable`. Findings only call a
regression when the reports are comparable; environment differences are
reported as candidates, not root causes. Quick mode does not compare timing,
so durations are never treated as performance evidence.

Example:

```text
GX_DIAGNOSE: compare comparable — 3 differences, 1 regressions, 1 environment
  caveats: both worktrees are dirty; code identity is not proven
```

## Render feature matrix

```bash
python3 scripts/gx_diagnose.py render --out reports/ \
  --frames 90 --repeats 2 --features ssao,ssr,bloom
```

Render mode runs the fixed `--showcase` scene at 1024x768 with all matrix
features off, then enables one feature at a time. It requests the existing
`--gfx-profile` stage CSV, discards warm-up rows, repeats the baseline and
each feature run, and reports:

- baseline total p50/p95;
- per-feature p50 delta, percent delta, top positive stage and noise range;
- `high`/`medium`/`low` confidence, or `unverified` for a single repeat;
- dependency notes, for example SSAO also enables the default SSGI path.

It never claims a certified benchmark. A high-confidence delta means
“observed on this host under this recipe”; it is not a root-cause proof. GPU
timestamps must be available; otherwise the matrix is reported `unavailable`.

## Hypotheses

Facts and hypotheses are separate. A hypothesis carries a stable rule ID,
confidence, conclusion, `because` evidence and `next` checks. It never
overwrites a measured fact.

| Rule | Fires when | Confidence |
|---|---|---|
| `H_GPU_REPORT_UNAVAILABLE` | hardware caps block incomplete; includes `startup_failure` class when known | high |
| `H_SOFTWARE_RENDERER` | `gpu.renderer_class=software` (renderer-string heuristic) | high |
| `H_VIRTUAL_GPU` | `gpu.virtual_gpu` present (diagnostic virtual caps/VRAM) | high |
| `H_HARDWARE_BELOW_MINIMUM` | detected tier is below-minimum | high |
| `H_UNIT_TEST_FAILURE` | unit suite did not finish cleanly | high |
| `H_STARTUP_SMOKE_FAILURE` | title smoke did not exit cleanly | high |
| `H_AUDIO_UNAVAILABLE` | audio device did not initialize | high |
| `H_DIRTY_WORKTREE` | report/comparison comes from dirty source | high |
| `H_GPU_PROFILE_UNAVAILABLE` | render mode has no timestamp rows | high |
| `H_FEATURE_COST` | feature delta is positive and high/medium confidence | as measured |
| `H_NOT_COMPARABLE` | revision/dirty/recipe identity differs | high |
| `H_ENVIRONMENT_CAUSE` | regression plus a cap/OS/CPU difference | medium |
| `H_UNEXPLAINED_REGRESSION` | regression without an environment difference | medium |
| `H_UNEXPLAINED_DIFFERENCE` | non-run difference with the same recipe | low |

No rule may claim a hardware cause without cap evidence, and
`H_ENVIRONMENT_CAUSE` is deliberately medium: correlation is not a root-cause
proof. Suggestions are read-only commands or settings, never automatic edits.

## PR notes

```bash
python3 scripts/gx_diagnose.py pr-notes before.json after.json \
  --out reports/PR_NOTES.md
```

This drafts a local Markdown review packet from the comparison: report IDs,
observed differences, hypotheses, reproduction commands, verification
checklist and contribution checklist. It never edits source, calls GitHub or
submits anything. The author reviews it, trims private context, runs the
focused gate and `make check-fast`, and opens the PR manually.

The draft is evidence, not a proven root cause; maintainer approval remains
required.

## Schema

`schema: gx.diagnostic_report/1` with top-level sections:

| Section | Contents |
|---|---|
| `engine` | version, channel, revision, dirty flag, build type, compiler basename |
| `machine` | OS family/arch/kernel, CPU core class, memory class |
| `display` | hidden audit window and requested resolution |
| `audio` | device availability |
| `gpu` | renderer class (software/hardware heuristic), optional virtual-GPU profile/VRAM budget, vendor class, GL/ES/shader level, caps, limits, tier and branch reason; startup-failure class when caps are unavailable |
| `recipe` | mode, scene/resolution, frames/repeats, settings isolation and network contract |
| `runs` | quick tests/smoke (unit status, numeric errors, duration and sanitized failure reason) or render hardware/feature-matrix status |
| `feature_matrix` | render mode: baseline, per-feature deltas, top stage, noise and confidence |
| `findings` | facts such as below-minimum caps, software renderer, simulated virtual GPU, failed runs or observed feature hotspots |
| `hypotheses` | deterministic rule ID, confidence, because evidence and next checks |
| `privacy` | mode and the omitted-field declaration |
| `limits` | explicit non-benchmark/non-certification statement |

## Gate

```bash
make gx-diagnose-check
```

The gate runs the unit controls, one real quick report with strict unit-witness
validation, one small render feature matrix, compare
same/regression/not-comparable controls, schema/privacy checks, and asserts
that raw identifiers, hostname and home path are absent by default.

## Planned GX-I120 slices

- CPU-zone correlation alongside the GPU feature matrix.
- Shader-failure heuristics when a captured log is explicitly supplied.
- Never auto-upload, auto-file or auto-edit.
