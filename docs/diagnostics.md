<!-- //ai: GX-I120 first slice; local-only quick report. -->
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
2. `--hw-report` for GL caps and the hardware tier;
3. `--test-only` for the offline unit suite;
4. a fixed 1024x768 title smoke with a hidden audit window;
5. coarse OS, CPU, memory, GPU-vendor and audio-device facts.

Example:

```text
GX_DIAGNOSE: quick report written
  JSON: reports/gx-report-...json
  Markdown: reports/gx-report-...md
  Privacy: anonymous default; raw identifiers omitted
```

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

## Schema

`schema: gx.diagnostic_report/1` with top-level sections:

| Section | Contents |
|---|---|
| `engine` | version, channel, revision, dirty flag, build type, compiler basename |
| `machine` | OS family/arch/kernel, CPU core class, memory class |
| `display` | hidden audit window and requested resolution |
| `audio` | device availability |
| `gpu` | vendor class, GL/ES/shader level, caps, limits, tier and reason |
| `runs` | unit-test/title-smoke/hardware-report status, exit code and duration |
| `findings` | quick-mode facts such as below-minimum caps or failed runs |
| `privacy` | mode and the omitted-field declaration |
| `limits` | explicit non-benchmark/non-certification statement |

## Gate

```bash
make gx-diagnose-check
```

The gate runs the unit controls, one real quick report, schema/privacy checks,
and asserts that raw identifiers, hostname and home path are absent by default.

## Planned GX-I120 slices

- Render mode with GPU stage CSV, CPU zones and a per-feature cost matrix.
- Deterministic heuristics, with facts and hypotheses kept separate.
- `pr-notes` draft with reproduction, suspected area and focused gates.
- Never auto-upload, auto-file or auto-edit.
