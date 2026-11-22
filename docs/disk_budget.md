<!-- //ai: GX-I123 generated-file retention and budget contract. -->
# Generated-file retention and disk budget

Status: first slice, GX-I123. This is a report-only budget plus per-run
scratch cleanup for the gates that have adopted it. It does not delete old
evidence or user files.

## Why

Gate evidence used to accumulate one full `run_*` tree per invocation under
`${GX_SCRATCH:-/tmp/opencode}`. A 2026-11-21 audit measured 5.7 GB in the
scratch root, led by `glass_refraction_check` (2.8 GB), the console gates and
`cutout_shadow_check`; `build/` added 1.7 GB and the shader cache 30 MB.

## Scratch policy

`scripts/audit_common.py` provides `scratch_run(name, root=..., keep=...)`:

- a passing run removes its own `run_*` directory;
- a failed run keeps it and prints `EVIDENCE: failure evidence kept at ...`;
- `GX_KEEP_EVIDENCE=1` or `--keep-evidence` keeps a passing run too;
- the helper never removes a pre-existing directory it did not create.

`scripts/gate_scratch.py` applies that policy to a single command and is used
by the Makefile for the high-volume gates:

```bash
python3 scripts/gate_scratch.py --name console_shell -- \
  python3 scripts/console_shell_check.py
```

`scripts/audit_summary.py` gives every gate a private `GX_SCRATCH` root and
removes it on success. On failure it keeps the root, prints the path and
records it as `scratch` in the JSON report. `--keep-evidence` retains passing
roots too. Scripts that honor `audit.SCRATCH` inherit the per-gate root
without changes.

The first adopted scripts are `glass_refraction_check.py` and
`cutout_shadow_check.py`; the console/editor gates use the wrapper. Other
gates keep their existing scratch behavior until adopted.

## Report

```bash
make disk-check
python3 scripts/disk_report.py --json reports/disk.json
python3 scripts/disk_report.py --strict   # exit 1 when over budget
```

The report measures:

| Section | Default path | Default budget |
| --- | --- | ---: |
| scratch | `${GX_SCRATCH:-/tmp/opencode}` | 2 GiB |
| build | `build/` | 2 GiB |
| cache | `gx_shader_cache/` | 128 MiB |
| rescue | `${GX_RESCUE_ROOT:-not configured}` | 256 MiB |

Set `GX_RESCUE_ROOT` to include a local rescue copy; it is unset by
default so no machine-specific path is committed. `make disk-check` is
report-only and exits 0 even when a section is over budget. `--strict` is available for a future admission gate. The JSON report
is deterministic apart from the filesystem state it measures.

## Measured result

The 2026-11-21 baseline was 5.7 GB in the scratch root, dominated by repeated
`glass_refraction_check`, console and `cutout_shadow_check` runs. After the
first slice, one full `make check` retained about **56 MiB** in the scratch
root (the logout had cleared the old tree, so this is a fresh-run measurement,
not a deletion claim). A second full run grew the root to about **94 MiB**;
the adopted gates did not grow, and the increase came from the remaining
unadopted gates: `decorative_glass_check` (12.3 MiB), `stained_glass_check`
(11.1 MiB), `transparent_shadow_check` (10.3 MiB), `glass_normal_check`
(9.4 MiB), `cartridge_check` (8.4 MiB) and the water checks. `build/`
remained about 1.6 GiB and the shader cache about 29 MiB; both are report-only
until a cleanup policy is agreed.

## Safety

- No automatic deletion of old evidence, build trees or shader caches.
- No deletion of `resources/settings.json`, presets, worktrees or unknown
  files.
- A failed gate keeps its evidence; a passing gate cleans only its own run.
- `build/` and the rescue copy are measured, not cleaned. A future
  `make disk-clean` must be dry-run-first and use an explicit allowlist.

## Remaining slices

- Adopt the remaining console/editor gates directly on `scratch_run` where
  the wrapper is not enough.
- Capture only the final required arm/frame; keep intermediate frames on
  failure or with `--keep-evidence`.
- Add a measured retained-space target after one full `make check`.
- Decide whether `build/` and shader-cache cleanup belongs in `make clean`,
  `make disk-clean` or a retention policy.
