# Versioning

Status: **official policy** (2026-10-31). This document is the contract for gX
version numbers, release classes and validation gates.

## Format

Versions use `vMAJOR.MINOR.PATCH[_W]`:

- `MAJOR.MINOR.PATCH` is the SemVer core.
- `_W` is a variant, development or pre-release suffix (`_W`, `_dev1`,
  `_alpha1`, `_beta2`, `_rc1`, `_hotfix`); it keeps the numeric core. The gate
  tier depends on the suffix: candidate phases use candidate admission,
  `_devN` uses the declared smoke subset, and a plain variant uses the minimal
  tier.
- Tags are annotated and signed. The tag target is the release commit.
- `readme.txt` is the canonical version. `README.md`, the latest
  `CHANGELOG.md` section, `src/common/data.c`, `src/gui/templates/titlegx.c`
  and `src/gui/templates/settings.c` mirror it.

`make version-check` enforces the mirrors and the tag relationship.

## Post-1.0 prerelease numbering (proposed)

Status: proposed for the first post-1.0 major; not in force yet. It keeps the
existing `vMAJOR.MINOR.PATCH[_W]` tag syntax and tooling rather than switching
to SemVer hyphen pre-releases in the same change.

The numeric core is the **target stable version**. Pre-alpha snapshots, alpha,
beta and RC move only the phase counter:

| Stage | Example tag | Numeric core | Branch |
| --- | --- | --- | --- |
| Pre-alpha (optional snapshot) | `v2.0.0_dev1` | `2.0.0` | `experimental/2.0` |
| Alpha | `v2.0.0_alpha1` | `2.0.0` | `experimental/2.0` |
| Beta | `v2.0.0_beta1` | `2.0.0` | `release/2.0` |
| RC | `v2.0.0_rc1` | `2.0.0` | `release/2.0` |
| Stable | `v2.0.0` | `2.0.0` | `main` |
| Patch | `v2.0.1` | `2.0.1` | current stable line |
| Minor prerelease | `v2.1.0_rc1` | `2.1.0` | `release/2.1` |
| Next major | `v3.0.0_alpha1` | `3.0.0` | `experimental/3.0` |

Rules:

- Counters are `dev1`, ..., `alpha1`, `alpha2`, ..., `beta1`, ..., `rc1`, ...
  with no dot or hyphen, matching the current `_W` parser. Never reuse or
  decrement a counter.
- Phase order is **pre-alpha/dev < alpha < beta < rc < stable**. A later phase
  starts a new counter at 1; the release tooling must sort by phase before
  counter, not by tag text.
- Pre-alpha is not a release phase and normally has no tag. It covers
  prototypes and research spikes before a target major and scope are accepted;
  it may be discarded and never satisfies an RC row. If a snapshot must be
  named, use `_devN` on experimental only and record it as an internal marker,
  not a supported release. Do not introduce parallel `_exp`, `_indev`,
  `_research` or `_prealpha` spellings for the same state.
- Do not bump `PATCH` for ordinary fixes inside a pre-alpha/alpha/beta/RC cycle.
  Fixes advance the phase counter until the stable core ships.
- If the scope changes from a major to a minor (or the reverse), retarget the
  numeric core and restart the phase counter; record why in the changelog.
- Pre-release tags are annotated and signed on their experimental/release
  branch. Stable tags are on `main`. No post-1.0 dev/alpha/beta/RC tag is
  created on `main`.
- `readme.txt`, `README.md`, the changelog header, runtime/UI strings and SBOM
  carry the full suffix during a prerelease, with the matching DEV/ALPHA/BETA/
  RC phase label rather than always “BETA”. A `_devN` snapshot is labelled
  development/internal, not pre-alpha or release-candidate quality.
- `Release-Class` records the **target class** (`major` for `2.0.0`,
  `minor` for `2.1.0`, `patch` for a patch target). Alpha/beta/RC candidates
  use the full candidate admission, not the current minimal `_W` variant tier;
  a stable promotion from RC uses the target class and full admission.
  `_devN` snapshots are internal markers: run the declared smoke subset, do
  not treat them as candidate admission or as an RC prerequisite.
  `version_check.py`/`release.py` need a phase-aware exception for suffix-only
  increments and for stripping the suffix at stable promotion.
- Ordinary post-1.0 patches are stable versions (`2.0.1`), not `_hotfix`
  suffixes. `_hotfixN` is reserved for re-spinning the same numeric fix when a
  new patch number would misrepresent the change.

## Change classes

| Class | Bump | Rule |
| --- | --- | --- |
| `major` | MAJOR | Incompatible public API/ABI, save/format, CLI or contract change; removal of a documented feature. While gX is `0.x`, a breaking change is released as a **MINOR** bump and flagged in the changelog; `1.0.0` is reserved for the first stable contract. |
| `minor` | MINOR | Backward-compatible new public API, format, mode, capacity, CLI flag or user-facing capability. |
| `patch` | PATCH | Backward-compatible fix, diagnostic, documentation, tooling, build or performance change with no new public contract. |
| `variant` | `_W` | Pre-release/variant of the same code baseline; no numeric bump. |

Over-bumping is allowed. Under-bumping is not: a release whose actual changes
are MINOR must not ship as PATCH.

### gX-specific rules

- New opt-in color-code palette/ECC/capacity modes, new public `gX_*`
  functions, new CLI flags and new save/format fields are MINOR.
- New user-facing features, including diagnostic presets and editor
  conveniences, are MINOR. Docs, scripts, tests and build changes are PATCH.
  v0.24.1 (empty scene) was released as PATCH under the pre-policy
  small-diagnostic rule; under this policy it would be MINOR.
- A bug fix that changes observable behavior is PATCH unless it adds a new
  public capability.
- When in doubt, bump higher and explain the decision in the changelog.

## Release-Class metadata

The latest `CHANGELOG.md` section declares the intended class directly below
the version header:

```markdown
## [0.26.0] - 2026-10-31

Release-Class: minor

### Added
...
```

`make version-check` validates that the declaration matches the numeric bump
relative to the previous tag. Historical releases before 0.26.0 are exempt
from the check, but the recent sections carry the metadata for reference.

## Classifier

`scripts/version_suggest.py` inspects the actual change rather than trusting
the number:

- `git diff` file additions, public header declarations and CLI flags;
- commit subjects (`feat:`, `fix:`, `docs:`, `BREAKING CHANGE:`);
- the current `CHANGELOG.md` section categories (`Added`, `Changed`, `Fixed`,
  `Removed`, `Deprecated`, `Security`).

```bash
make version-suggest                 # latest tag -> HEAD
make version-suggest FROM=v0.25.0 TO=HEAD
python3 scripts/version_suggest.py --from v0.25.0 --to HEAD --json
```

In a source archive without git history, the classifier falls back to the
current `CHANGELOG.md` section. The output is advisory. `--check` rejects an
under-bump:

```bash
python3 scripts/version_suggest.py --from v0.25.0 --to HEAD --check minor
```

`make version-gate` runs the classifier with the declared class before the
numeric tier, so a PATCH declaration cannot hide a MINOR change.

## Gates

| Class | Tier | Commands |
| --- | --- | --- |
| `major` / `minor` | full | `make check-cpu` + complete `make audit-summary-full` |
| `patch` | fast | `make check-fast` |
| `variant` | minimal | `./build/gX_build --test-only` + `python3 scripts/provenance_audit.py --strict` |

The public beta may have known baseline reds in the full audit matrix. A
release candidate may be held with documented targeted evidence, but it must
not claim silver or gold while the public baseline is red. The release
handoff records the exact gates that ran.

```bash
make version-check
make version-suggest FROM=v0.25.0 TO=HEAD
FROM=v0.25.0 TO=v0.26.0 make version-gate
```

## Release steps

1. Choose the class from the actual change and record it as `Release-Class`.
2. Update `readme.txt`, `README.md`, `CHANGELOG.md`, the runtime string and
   both UI labels.
3. Run `make version-check` and the class-appropriate gate.
4. Package the source archive, record its SHA-256, scan it and smoke-test a
   clean extraction.
5. The owner signs and pushes the annotated tag, publishes the prerelease and
   runs the post-publish smoke.
6. Update the private release ledger with tag object, target commit, asset
   SHA-256 and post-publish result.

### Standardized orchestrator

`scripts/release.py` (GX-I040) makes the mechanical steps consistent without
taking publication out of the owner's hands:

```bash
make release-status
make release-plan VERSION=0.44.2 CLASS=patch
python3 scripts/release.py prepare --version 0.44.2 --class patch --apply
python3 scripts/release.py admit --version 0.44.2 --run
python3 scripts/release.py package --version 0.44.2 --run
python3 scripts/release.py bundle --version 0.44.2 \
  --evidence-dir "$GX_RELEASE_EVIDENCE" --write
python3 scripts/release.py owner --version 0.44.2 \
  --notes /path/to/github-release.md
```

`prepare` and all execution stages default to dry-run; `--apply`/`--run`/`--write`
perform the local work. `admit` records any permitted sequential retries in its
state. `owner` only prints the signed-tag/push/archive-sign/publish commands;
the agent must not run them without explicit owner action.

## History

- `v0.24.0` — MINOR: opt-in color-code ECC and clutter detection.
- `v0.24.1` — PATCH: empty-scene diagnostic preset; historical exception,
  now MINOR under this policy.
- `v0.25.0` — MINOR: opt-in 8-colour/3-bit color-code mode.
- `v0.26.0` — MINOR: multi-frame payload cap raised to 56 KiB.
- `v0.26.1` — PATCH: gate manifest and changed-only planner.
- `v0.26.2` — PATCH: GTAO/SSGI fast-motion history rejection.
- `v0.26.3` — PATCH: sky/SSR diagnostics and shared audit cache.
