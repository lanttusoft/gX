# Check pipeline measurement

<!-- [ai: GX-I184 check-plan/check-profile first slice.] -->

`make check` is still the admission target; these tools are report-only and do
not remove, cache or reorder gates.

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

The default report inspects both lanes. `--target check` or
`--target check-fast` narrows it. `--check` (the `check-plan-check`
target) fails on duplicate test invocations and verifies the nine
GX-I184 dedup-owned tests are still reachable through their sub-targets.

## Timing

```bash
make check-profile CHECK_TARGET=check
make check-profile CHECK_TARGET=check-fast \
  CHECK_PROFILE_JSON=build/check-fast-profile.json \
  CHECK_PROFILE_LOG=build/check-fast-profile.jsonl
```

`check-profile` runs the selected lane through `scripts/check_shell.py`, a
drop-in `/bin/sh` proxy that writes one JSONL timing record per recipe command.
The summary marks nested `make` totals; `leaf_seconds` excludes them so totals
are not double-counted. A full `make check` profile is intentionally explicit
because it repeats the admission run.

## Current measured baseline

The canonical `check-plan` inventory (after the GX-I184 lane slice,
2026-11-30) is:

- `check`: a 4-command wrapper (`check-cpu` then `check-gpu`), 291 after
  expanding recursive sub-targets and 283 unique semantic keys.
- `check-cpu`: 202 direct recipe commands, 285 expanded, 277 unique and 0
  duplicate test invocations.
- `check-fast`: 219 direct, 315 expanded and 315 unique; it shares 128 direct
  command lines with `check-cpu` (163 expanded).
- Nine CPU tests that were invoked directly and through a sub-target run only
  through their owning sub-targets; `check-plan-check` pins that map.
- `check-gpu` runs 26 console/editor/scene/texture/color, reflection,
  diffraction, display-transform, fog and LED gates through
  `audit_summary.py --only ... --context check --no-cache --jobs 2`.
  The measured lane run was 478.7 s wall for 918.8 s of gate work
  (26/26 passed). `check` is now only the two-lane wrapper; `check-cpu`
  keeps the unit/static/kernel/proof commands in their original order.
- `check-cpu-tests-parallel` is an opt-in runner for the 101 CPU unittest
  processes in `check-cpu`. It keeps one process per test but runs them
  concurrently: measured 44.9 s serial, 23.0 s at two jobs and 11.9 s at four.
  It is not part of admission yet; the next step is a coverage manifest before
  replacing the direct `unittest` lines.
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
