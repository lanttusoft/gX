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

`glass_refraction_check.py` and `cutout_shadow_check.py` use the helper
directly; the console/editor, glass, water, cartridge, optical, reflection,
SSR-prebloom and texture-asset gates use the wrapper. The full `make check`
path is covered. Other scripts with fixed roots outside that path still need
adoption.

## Report

```bash
make disk-check
python3 scripts/disk_report.py --json reports/disk.json
python3 scripts/disk_report.py --strict   # exit 1 when over budget
```

The report measures:

| Section | Default path | Default budget |
| --- | --- | ---: |
| scratch | `${GX_SCRATCH:-tmpfs-preferred}` | 2 GiB |
| build | `build/` | 2 GiB |
| cache | `${GX_SHADER_CACHE_DIR:-tmpfs gx-cache/shader}` | 128 MiB |
| rescue | `${GX_RESCUE_ROOT:-not configured}` | 256 MiB |

Set `GX_RESCUE_ROOT` to include a local rescue copy; it is unset by
default so no machine-specific path is committed. `gx_paths` prefers a
RAM-backed scratch/cache root when one is available; set `GX_SCRATCH`,
`GX_CACHE_ROOT` or `GX_SHADER_CACHE_DIR` to pin a different location. The
application default for the GL program cache remains `gx_shader_cache/` under
the working directory when no override is set. `make disk-check` is
report-only and exits 0 even when a section is over budget. `--strict` is available for a future admission gate. The JSON report
is deterministic apart from the filesystem state it measures.

## Measured result

The 2026-11-21 baseline was 5.7 GB in the scratch root, dominated by repeated
`glass_refraction_check`, console and `cutout_shadow_check` runs. The first
pass retained about 56 MiB after one full `make check`; a second pre-pass run
grew to about 94 MiB from the remaining unadopted gates. After the second
pass moved the remaining hardcoded roots to `audit.SCRATCH` and wrapped those
gates, a fresh-`GX_SCRATCH` full `make check` retained **280 KiB**, consisting
only of `gx_test_only.log` and `gx_test_only_kernel.log`; no gate evidence
directories remained. A third pass moved the remaining 36 gate scripts to
`audit.SCRATCH` and wrapped the opt-in render checks; a fresh full check
retained **476 KiB**, with only the test logs and a small `fog_sky_check`
directory. The old pre-slice `/tmp/opencode` tree still contains
about 94 MiB of historical evidence and was not deleted. `build/` remained
about 1.6 GiB and the shader cache about 29 MiB; both are report-only until a
cleanup policy is agreed.

<!-- [ai: idea=GX-I270] per-run native unit logs clean up on success and retain on failure. -->
Native unit-test recipes (`check-cpu`, `check-fast` and texture-registry) now
create per-run `gx_test_only_*` mktemp logs under scratch and remove them on
success; a failure retains its log and prints the path. A fresh passing run
therefore does not reuse or leave the shared `gx_test_only.log` name; the
kernel wrapper log remains separate.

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


## Write-wear controls

`make ssd-wear-check` pins the tooling write-wear pass:

- Gate scratch and the shared shader cache prefer tmpfs on Linux and remain
  overridable with `GX_SCRATCH`, `GX_CACHE_ROOT` and `GX_SHADER_CACHE_DIR`.
- Identical JSON saves are a no-op: the serializer compares the existing file
  before creating a temp file or renaming.
- The audit result cache and editor layout persist only when content changed;
  the audit lock file is opened without truncation.
- The native `--test-only` JSON round-trip keeps the same inode across an
  identical save.
- `build.sh` hashes its configure inputs and skips a no-op CMake reconfigure;
  a second unchanged build writes zero files under `build/`.

`GX_LOG_FILE_BUFFERED=1` is the opt-in full-buffer mode for high-volume
transcripts; warnings/errors and normal exit flush it.
