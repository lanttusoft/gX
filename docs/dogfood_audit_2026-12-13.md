# Owner dogfooding audit — December 2026

<!-- [ai: GX-I211 read-only process audit and walk-v1 design; maintainer review
     and owner sign-off required. No owner observations or certificate claims.] -->

Status: **audit complete; walk v1 implemented in documentation and tooling.** This report
records the dogfooding-system audit requested on 2026-12-13, before the first
standardized owner packet. It is not a session log, a certificate, a release
decision or evidence that a walk passed.

## Scope

- **Subject:** the RC ledger's author-dogfooding gate and the gold
  `dogfood-walk` owner assertion at public `main` `6b3860c` (2026-12-13).
- **Reviewer:** read-only audit by `openai/gpt-6.3-astra#xhigh`; the acceptance
  test is whether the owner can run and review five sessions without private
  tooling or memory.
- **Boundary:** source, docs, Git state, receipts and existing certificate
  artifacts were inspected. No GUI session, GPU gate, build, certificate
  issuance, tag or publication was performed by the audit.

## Verdict

The certificate verifier was adequate to **record** an explicit owner decision,
but the dogfooding process was not adequate to **establish repeatable
completion**. The RC gate required five recorded public-tree sessions, yet did
not define a qualifying outcome, a reusable checklist, a severity rubric, or a
rule for failed attempts. Gold accepted an unchecked status token. A clean Git
checkout was not sufficient to prove public-only runtime inputs, and a
persistence test could silently change shipped files or do nothing.

## Findings

1. **Undefined completion (high).** Five opens and quits, five copies of one
   task, or five failed attempts fit a literal reading of the old count. Gold
   had no link to the RC count. Walk v1 now requires five distinct, complete,
   passing owner cards; the same packet supports both the gold assertion and
   RC gate 1.
2. **No reusable checklist (high).** Proxy walks had produced concrete defects,
   but there was no owner-facing task list, expected result, friction record or
   recovery check. Walk v1 adds a versioned 28-area matrix and generates one
   fillable Markdown form per attempt.
3. **Clean checkout is not public-only runtime (high).** Asset roots, guest
   models, modules, settings, saves, editor state and shader caches can survive
   a clean Git status. The preflight now requires an isolated checkout, fresh
   runtime state, reviewed `GX_*` names and new scratch editor/save directories.
4. **Persistence testing can mutate or silently skip (high).** Editor defaults
   can target shipped files, and a global save guard can suppress the write a
   persistence check is supposed to prove. The standard uses only new scratch
   targets, leaves save suppression unset, reopens the file to verify, and
   checks clean status before and after.
5. **Evidence drift (high).** `evidence_capture.py` rewrites a bundle by name;
   extending an issued silver bundle changed its file digest even though the
   recorded commands and filtered content were reproducible. The standard now
   requires immutable per-class bundles, disjoint log directories and no
   in-place extension of an issued class's inputs.
6. **Status, binding and identity are different (high).** `dogfood-walk` is an
   unbound owner assertion; an inline PASS could not substitute for a command
   binding, but it also carried no signer or packet link. Walk v1 adds a
   private packet digest, a separate `review.json` and a `gold-check`
   diagnostic; the tool never writes the assertion.
7. **No severity, retry or expiry rule (high).** The walk now uses the existing
   impact vocabulary with B/H/M/L/N/UNKNOWN, preserves failed attempts, forbids
   accepting a failed required check, and reopens the candidate on a fix or
   new binary.
8. **Route and record drift (medium).** Help/parser text, title variants, fixed
   window behavior and historical audit baselines can mislead a tester. The
   standard treats these as observations, not automatic failures, and marks an
   unestablished capability `needs owner check`.
9. **Operations sequencing (medium).** Publish readiness starts after the
   ledger holds, while the ledger requires completed operations. The standard
   distinguishes preflight preparation from the final owner go/no-go and keeps
   the private packet separate from the public record.

## Walk v1 decisions

- **Five owner sessions, not five arbitrary runs:** S1 arrive/return, S2
  configure, S3 author, S4 edit, S5 console. Each card includes X1 feel and X2
  readability/escape; E6 gamepad scope is mandatory but may be `PARKED`.
- **Generated forms:** `scripts/dogfood.py new` writes Markdown with a strict
  YAML/JSON front-matter subset, pre-filled identity/environment, canonical
  steps and a finding block. It refuses overwrite, tracked destinations,
  symlink components and unsafe paths.
- **Strict validation:** `validate` checks the matrix digest, exact step text,
  every required area, concrete observations, friction links, finding
  dispositions, severity/verdict consistency, chronology, clean identity and
  live commit/tree/binary. A valid FAIL is retained but never credited.
- **Campaign summary:** `summary` reads every form, counts only distinct owner
  PASS cards, distinguishes proxy/observer forms, reports unresolved findings
  and emits a packet digest. It returns `HOLD`,
  `READY_FOR_OWNER_REVIEW` or `GATE1_ATTESTED`.
- **Owner review:** `review.json` is a separate private worksheet with the
  packet digest, credited attempts, finding dispositions, scope gaps, reviewer
  independence, conflicts, owner decision and signature. The owner supplies
  the single `dogfood-walk=PASS` through the certificate path.
- **No gate change:** the 212-gate release matrix and gate order are unchanged.
  `make dogfood-*` targets are on-demand; none is a prerequisite of `all`,
  `check`, `check-fast`, `check-all` or `certify`.

## What remains

- Owner dry-read of the generated cards and one unassisted session to confirm
  the wording and scratch-path instructions before committing to five.
- The actual five-session packet with findings and dispositions.
- If the tooling commit becomes the gold candidate, a fresh clean 212 lane and
  a disjoint six-command evidence capture at that HEAD; do not reuse the
  `6b3860c` certificate inputs.
- Optional: an independent review of the checker's contract and any disputed
  severity classification. No physical CRT, gamepad or multi-vendor claim is
  implied by a parked E6.

## References

- [Owner dogfooding — walk v1](dogfooding.md)
- [`scripts/dogfood_matrix.toml`](../scripts/dogfood_matrix.toml)
- [`scripts/dogfood.py`](../scripts/dogfood.py)
- [`scripts/test_dogfood.py`](../scripts/test_dogfood.py)
- [Release candidate ledger](release_candidate.md)
- [Certification classes](certification.md)
