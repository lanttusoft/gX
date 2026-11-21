<!-- //ai: proposal from the 2026-11-21 RC-period discussion; no branches created. -->
# Release branching: the RC, 1.0 and post-1.0 contract

Status: **proposed**, not in force. This document defines how `main`,
`experimental/<major>` and `release/<major>` relate across the RC period, the
1.0 stable contract and post-1.0 major versions. It does not create branches,
tags or release claims. The version rules remain in
[`versioning.md`](versioning.md), the RC
evidence ledger in [`release_candidate.md`](release_candidate.md), and
packaging in [`release_hardening.md`](release_hardening.md).

**Current stage (2026-11-21): middle/late beta.** RC is not claimed and should
not be described as reached. The RC phase starts only when the RC ledger and
full-admission evidence say so; this document describes the future transition,
not the current support claim.

## Contract phases

| Phase | `main` | `release/<major>` | `experimental/<major>` | Release promise |
| --- | --- | --- | --- | --- |
| Beta (current) | Current beta line; usable with documented issues | n/a until an RC cut | Next-major work, pre-alpha prototypes and unfinished/parked features | Beta only; no stable compatibility promise, no RC claim |
| RC | The release-candidate line; feature freeze | Optional short-lived RC cut from `main` | Continues next-major and parked work without inheriting the freeze | RC evidence only until every RC row and owner sign-off pass |
| 1.0 | The first stable public contract; `1.x` fixes | n/a at launch; optional `release/1.x` later | `experimental/2.0` (or later) for the next incompatible contract | Stable API/ABI/save/CLI contract and patch releases |
| Post-1.0 (pre-alpha) | Current stable major remains untouched | Not cut | `experimental/<major>` (or a short-lived work branch) holds prototypes, research spikes and new ideas without an accepted target version | Current major stays stable; pre-alpha work is unsupported and may be discarded |
| Post-1.0 (alpha) | Current stable major (for example `1.x`) | Not cut yet | `experimental/2.0` carries the next-major feature work and alpha tags | Stable current major; next major is explicitly experimental |
| Post-1.0 (beta/RC) | Current stable major remains untouched | `release/2.0` is cut for beta/RC; fixes and evidence only | Continues exploratory/parked work; no release promise | Current major stays stable while 2.0 is a candidate |
| Post-1.0 (2.0 stable) | Merge `release/2.0`; `main` becomes `2.x` | Optional `release/1.x` maintenance only by owner decision | `experimental/3.0` or parked work | SemVer compatibility for `2.x`; `1.x` maintenance only by owner decision |

`1.0` is not a date. It is the first stable public contract and is entered only
after the RC criteria below are satisfied. `2.0`, `3.0` and later are new
incompatible contracts; they do not start from a fixed calendar either.

## Branch roles

| Branch | Role | Allowed changes |
| --- | --- | --- |
| `main` | Current beta line → RC line → 1.0 stable → current post-1.0 stable | Fixes, diagnostics, docs and tooling, and bounded features that still satisfy the admission contract. During an RC freeze, fixes and release evidence only. After 1.0, stable releases only; no alpha/beta/RC tags on `main`. |
| `experimental/<major>` | Pre-alpha/alpha/integration line for the next major contract (for example `experimental/2.0`) and for unfinished/parked features | Prototypes and research spikes, breaking API/ABI/save/CLI work, the feature set for that major, and incomplete alpha-stage features that are not ready for `main`. May be unstable; not a release branch. |
| `release/<major>` | Short-lived beta/RC freeze line for the next major | Cut from `experimental/<major>` when the major enters beta. Feature/API/format freeze; fixes, migration docs and RC evidence only. Merged to `main` when the major is stable. |
| `fix/<topic>` or `work/<topic>` | Short-lived work branch | One scoped change, based on `main` or the relevant `experimental/<major>`; merged through the same gates. |

`main` is always the line a user can build and run with the documented beta
support boundary. `experimental/<major>` is where incompatible next-major work
is allowed to accumulate; it must not be advertised as a supported release
until promotion.

An `rc/<version>` branch is optional and should be short-lived. If used, it is
cut from `main` for release evidence only; fixes land on `main` and are
cherry-picked to the RC branch, never the reverse.

### Unfinished and parked features

`experimental/<major>` is also the default home for unfinished features:
pre-alpha prototypes, alpha-stage editors, renderers, tools or systems that are
not ready for the stable line, including features nobody is actively working on
right now.

- A new idea, prototype or research spike starts in experimental (or a
  short-lived work branch) before it has an accepted target major and scope. It
  may change direction, stall or be discarded; it is not advertised and does
  not imply a future release.
- A parked feature keeps its idea/ledger ID, current state, remaining work and
  revisit condition. Parking is not deletion; it must remain discoverable.
- Experimental may contain incomplete code, but it must still build and pass a
  declared smoke/test subset. A prototype that cannot build yet stays on its
  own work branch until it can. Full admission is required for promotion, and
  for changes that touch shared kernel/renderer/GUI surfaces.
- `main` must not advertise an unfinished feature as supported. Moving an
  alpha feature off `main` is a migration slice with its own notes, not a
  cleanup deletion.
- Alpha features are not “almost done” by implication: only the promotion
  criteria decide when they leave experimental.

## Promotion: experimental to main

Promotion is by readiness, not by date or feature count. A next-major line may
merge to `main` only when all of these hold:

1. **Scope is complete for that major.** The advertised feature manifest is
   implemented or explicitly deferred with a revisit condition. Unfinished or
   parked alpha features stay on experimental; no placeholder may be described
   as finished.
2. **No open P0 or P1 findings** in the relevant audits and ledgers. P2s may
   remain when documented, bounded and not hidden by the release notes.
3. **Admission is green at the promotion commit**: full `make check`, focused
   gates for the touched surfaces, sanitizer/kernel/type/lint lanes as
   applicable, reproducible Release build and deterministic archive.
4. **Compatibility is decided and tested**: version class is `major`, and the
   save, preset, schema, CLI, module ABI, proof pin and resource/provenance
   changes have migration notes or an explicit compatibility break.
5. **Documentation, API reference, changelog, SBOM, license and provenance** are updated
   for the new surface. New enums have their `String()` implementation; new
   public families are indexed in [`api_reference.md`](api_reference.md).
6. **RC evidence is current.** The rows in
   [`release_candidate.md`](release_candidate.md) that gate an RC claim are
   satisfied: repeated full admission, stability soak, hardware coverage or an
   accepted gap, author dogfooding, demand signals and operations sign-off.
7. **The owner signs off.** Agents may prepare evidence, branches and notes;
   the maintainer decides promotion, tags and publication.

A promotion that fails a criterion stays on `experimental/<major>`. A partial
feature can be split into an opt-in slice on `main` only when it is documented
as opt-in, does not change the stable default, and has its own gate.

## RC freeze on main

When the evidence supports it and the owner declares `main` an RC line (not
the current stage):

- New features, broad refactors, default visual changes and schema/ABI breaks
  are paused.
- Accepted changes are fixes, diagnostics, documentation, release metadata and
  narrowly scoped evidence repairs. Each needs the focused gate that proves
  the fix and the normal admission.
- `experimental/<major>` may continue next-major work. It does not inherit the
  RC freeze.
- A fix from `experimental/<major>` may be cherry-picked to `main` when it is
  independent of the new major contract, applies cleanly and keeps the RC
  gates green. New behavior is never backported as a “fix”.
- The RC branch/line records the exact commit, gate run, archive hash and
  hardware/display evidence. Tags are annotated, signed and created by the
  owner on the release commit only.

“Very usable with only small issues” is necessary but not sufficient for an
RC: the evidence rows, not the adjective, decide the claim. A release may ship
with documented small issues; it may not ship while an RC-blocking row is
open.

Passing the RC criteria and owner sign-off promotes the RC line to **1.0**.
That promotion establishes the first stable contract; it does not make
`experimental/2.0` stable, and it does not retroactively promise compatibility
for the beta line.

## Post-1.0 pre-alpha, alpha, beta and RC

After 1.0, `main` is stable-only. A future major runs this sequence:

1. **Pre-alpha** — a new idea, prototype or research spike lives on
   `experimental/<major>` (or a short-lived work branch) before a target major
   and scope are accepted. It may change direction or be discarded, is not
   advertised, and normally has no release tag. Experimental stays buildable; a
   spike that cannot build yet stays on its own branch until it can.
2. **Alpha** — `experimental/<major>` holds the feature set. Scope and API may
   change, defaults may be unstable, and the line is explicitly not supported.
   Alpha tags live on experimental.
3. **Beta** — when the major's scope is feature-complete, cut
   `release/<major>` from experimental. API/ABI/save/CLI/format changes freeze
   except for fixes; migration notes, docs and the full test plan start. Beta
   tags live on `release/<major>`, never on `main`. `main` stays the previous
   stable major and keeps receiving fixes.
4. **RC** — `release/<major>` accepts fixes, diagnostics, docs and release
   evidence only. The RC ledger and full admission must pass before promotion.
   RC tags live on the release branch, never on `main`.
5. **Stable** — the owner promotes `release/<major>` to `main`, tags the stable
   release and updates the support/version mirrors. `main` becomes the new
   major; the old major is maintenance-only by owner decision.

A backward-compatible MINOR release normally lands on `main` after 1.0. If a
MINOR is large enough to need alpha/beta/RC, it uses a short-lived
`release/<major.minor>` line with the same rules; `main` remains the prior
stable release until promotion. PATCH fixes land on the current stable line
and may be cherry-picked to maintenance branches.

This keeps two promises separate: `main` is always a supported stable release
after 1.0, while experimental/release lines may contain unfinished or candidate
work without weakening that promise.

### Version numbering in the prerelease phases

Keep the numeric core equal to the target stable release and advance only the
phase counter: `v2.0.0_alpha1`, `v2.0.0_alpha2`, `v2.0.0_beta1`,
`v2.0.0_rc1`, then stable `v2.0.0`. Alpha/beta/RC tags live on their
experimental/release branch; stable tags live on `main`. Pre-alpha is not a
release phase and normally has no tag; if a snapshot must be named, use the one
canonical marker `_devN` (`v2.0.0_dev1`) on experimental only. Do not add
parallel `_exp`, `_indev`, `_research` or `_prealpha` spellings for the same
state; phase sorting and admission tooling must stay deterministic. Do not bump
PATCH for ordinary prerelease fixes, and do not switch to SemVer hyphen
suffixes as part of the branching change. The full rules and the tooling
exception for phase-aware admission are in
[`versioning.md`](versioning.md#post-10-prerelease-numbering-proposed).

## Major-version criteria

`MAJOR` is a compatibility and architecture decision, not a schedule:

- `1.0.0` is the first stable public contract.
- While the project is `0.x`, a breaking change ships as a **MINOR** bump and
  is flagged in the changelog, per [`versioning.md`](versioning.md).
- `2.0`, `3.0` and later are reserved for incompatible public API/ABI, save or
  format changes, removed documented features, or a deliberate new contract
  tier. A large but backward-compatible feature set is still `MINOR`.
- A possible `2.0`/`3.0` theme is proposed in `experimental/<major>` and
  promoted by the criteria above; it is not promised by a version number in
  advance.

## Backports and maintenance

- Fixes flow from `experimental/<major>` to `main` only by explicit
  cherry-pick with a focused test; features flow only by promotion.
- `main` keeps the current stable line (the RC, then `1.x`, then the promoted
  major) buildable while the next major is in experimental.
- When `experimental/2.0` is promoted, `main` becomes the `2.x` stable line.
  The `1.x` line is then maintenance-only; if it still needs correctness or
  security fixes, the owner decides whether to maintain a `release/1.x`
  branch. Do not create parallel long-lived stable branches by default.
- Worktrees and branches are recorded in
  [`worktree_tracking.md`](worktree_tracking.md). Unknown branches/worktrees
  are not cleanup permission.

## Open decisions

- One `experimental/<major>` branch per major, or a single `experimental` line
  with major tags?
- Whether each parked alpha feature gets its own branch or lives directly on
  experimental with an idea/ledger entry.
- How to mark parked features in the editor/docs/feature manifest so they are
  discoverable without being advertised as supported.
- Whether RC evidence lives on `main` or on a short-lived `rc/<version>` branch.
- Whether a `release/1.x` maintenance branch is created at 1.0 or only when
  2.0 is promoted.
- How much of the full matrix runs on experimental pushes versus promotion
  candidates (local gates remain authoritative; GitHub Actions stays off).
- Whether a small opt-in feature may still land on an RC line when it has no
  default change and a complete gate.

## First implementation slice

Docs only: adopt this proposal, add the ledger row and make the promotion
checklist reviewable. A later tooling slice may add a `release-branch-check`
that verifies the version class, current RC rows, full-admission marker and
clean archive before a promotion, plus a parked-feature index that keeps
experimental work discoverable. It must not create branches or tags itself.
