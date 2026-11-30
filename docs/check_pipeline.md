# Check pipeline measurement

<!-- [ai: GX-I184 check-plan/check-profile first slice.] -->

`make check` is still the admission target; these tools are report-only and do
not remove, cache or reorder gates.

## Inventory

```bash
make check-plan
make check-plan CHECK_PLAN_JSON=build/check-plan.json
```

`check-plan` parses the Makefile recipes, expands recursive `make -s` targets,
joins continuations and reports:

- direct, expanded and unique command counts;
- duplicate test/script invocations (echo headers and recursive make wrappers
  are excluded);
- exact commands shared by `check` and `check-fast`;
- scripts that are both invoked directly and declared in `gates.toml`.

The default report inspects both lanes. `--target check` or
`--target check-fast` narrows it.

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

The canonical `check-plan` inventory (2026-11-30) is:

- `check`: 241 direct recipe commands, 340 after expanding recursive
  sub-targets, 323 unique semantic keys and 9 duplicate test invocations.
- `check-fast`: 217 direct, 313 expanded and 313 unique; it shares 131 direct
  command lines with `check` (173 expanded).
- Nine CPU tests are invoked both directly and through a sub-target.
- `wrap-check-full` ran `make check` and `audit-summary-full`, duplicating
  GPU gates.

The earlier line-based manual count (246/219) did not join continuations or
skip recipe comments; `check-plan` is the canonical number.

The report is intentionally conservative: `gate_scratch.py` gate runs are
keyed by `--name`, and display headers/echo lines are not treated as work.
Coverage parity is required before any target split or command removal.
