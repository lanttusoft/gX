# Lean size gate

The [2026-10-03 reassessment](lean_reassessment.md) records measured recovery
options and proposed profile/reserve policies; it does not change these caps.

`scripts/lean_gate.sh` grades the Release **payload** — the sum of `.text`,
`.rodata`, and `.data` — plus max BSS against `.lean_baseline`, with absolute
caps in `.lean_budget.json`. The report includes the remaining byte headroom
for each cap.

Payload replaced whole-file size as the gated metric because file bytes also
include symbol tables, unwind data, and linker page-alignment padding: a
section crossing a 4 KiB page boundary could add several KiB of file size for
about one KiB of code, which repeatedly looked like feature growth. The whole
file size and its overhead over the payload remain in the report as an
advisory line, alongside the code/data split, media fit, and bss footprint
heuristics.

The Release link also compiles with `-ffunction-sections -fdata-sections` and
links with `--gc-sections` (see `cmake/CompilerFlags.cmake`), so unreferenced
code and data never reach the payload. That is why the stored baseline sits
well below the pre-GC measurements; caps are anchored to the current
baseline.

`scripts/lean_gate.sh --update` refreshes measurements only; it does not move
the caps. This keeps a baseline refresh, such as one needed after a toolchain
change, from silently accepting accumulated feature growth. If a reviewed
change needs more capacity, update the relevant cap and its `rationale` in
`.lean_budget.json`. The 4 KiB jitter allowance is used for grading; the
absolute caps remain the blocking limit. Baselines written before the payload
metric lack an `image_bytes` field; the gate derives it from the stored
`text_bytes` + `rodata_bytes` + `data_bytes` until the next `--update`.

## Release-only exclusions

Release builds define `GX_LEAN_RELEASE`: `src/main_tests.c` compiles to a
stub and the other test translation units (`gxmath_tests.c`,
`renderer/background/tests.c`) become unreachable, so `--gc-sections` drops
them (≈78 KB of payload). Development builds keep the full suite for
`make check`; the Release binary reports the missing suite when `--test-only`
is requested. Keep new development-only code inside this guard.

## Bump advice (report-only)

`make lean-bump-advice TIER=core CHANGE="..."` (or
`python3 scripts/lean_bump_advice.py --binary build/release/gX_build --tier ... --semantic`)
reads `.lean_baseline`, `.lean_budget.json` and the current Release artifact,
then prints the payload/BSS headroom, semantic attribution and one decision:

- `fit` — the change fits and the 32 KiB planning reserve is intact;
- `reclaim` — the reserve is low or the growth is unclassified;
- `profile` — optional authoring/diagnostics/test code belongs outside the
  default profile;
- `bump-candidate` — permanent core growth with no automatic reclaim; the tool
  prints a rationale draft.

It never edits caps or the baseline; a bump remains a separate reviewed
change. The 32 KiB reserve is a planning trigger, not a blocking threshold.
The first run on `5c1700b` reported `4,194,191 / 4,194,304` payload
(113 B headroom, `reclaim`) and `2,688,576 / 2,705,000` BSS.

## Profile inventory (evidence-first)

`profiles.toml` is the seed GX-I204 manifest. It names the `default`, `core`
and `development` profiles plus capabilities with `id`, `tier`, `profiles`,
`requires`, `sources`, `cmake_targets`, `entry_points`, `resource_paths` and
`witnesses`. `GX_PROFILE` is a CMake cache value (`default`, `core`,
`development`) and is written into `gx_build_info.h` as
`GX_BUILD_PROFILE`.

`make lean-profile-check` runs the display-free contract tests and validates
the manifest against the tree (paths, targets, entry points, witnesses,
dependency cycles and profile tiers), then checks the Default artifact:

- `CMakeCache.txt` says `GX_PROFILE=default` and `CMAKE_BUILD_TYPE=Release`;
- the build flags carry `-DGX_LEAN_RELEASE=1` and `-DGX_PROFILE="default"`;
- the generated header says `GX_BUILD_PROFILE "default"`;
- the binary contains the header revision and that revision matches HEAD
  (a `-dirty` suffix is accepted for a locally modified tree).

The wrong-profile control builds a synthetic `core` cache/header/flags tree
and requires the checker to reject it. The first Default run reported 9
capabilities (3 core, 5 optional, 1 test), 31 source paths and 6 resource
paths, with the existing 4,194,304 payload / 2,705,000 BSS caps and
`4,194,095` payload (209 B headroom, assessment D). The Core build directory
and sub-cap remain unmeasured; this slice changes no cap, baseline or default.

## Core guard pilot (`--color-code`)

`make core` configures `build/core` with `GX_PROFILE=core`, builds the
Release Core artifact and reports its payload/BSS without grading a sub-cap.
`make core-guard-check` validates the first optional-authoring boundary:

- the Default artifact contains the presenter object and
  `gX_ColorCode_Present`; the Core artifact contains neither;
- Core compiles the shared codec objects (`color_code.c`,
  `color_code_tv.c`, `color_code_detect.c`) into `gx_engine_core`; the final
  link may GC unused codec symbols because no Core consumer references them;
- `--color-code*` is rejected before backend init (`reject_rc=1`);
- Core still boots a retained `--gfx` scene to `Unloading done`.

Measured: Core payload `4,169,359`, BSS `2,687,776`; Default presenter object
`15,992 B`; codec objects `82,616 B`; final Core codec symbols `0` (pre-GC
objects present). No sub-cap, baseline or default change.
