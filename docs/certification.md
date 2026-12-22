# gX certification classes

<!-- //ai: GX-I071 certificate classes; named tiers are reserved classes. -->

Status: first slice (2026-11-17); **bronze and silver issued**. A **class** is a reusable evidence template;
an issued **certificate** is one immutable instance at a commit and
environment. The named release tiers are reserved classes, not separate code
paths. Requirements are additive: a child class may add gates or evidence,
never remove a parent requirement.

Gate receipts are emitted as evidence and named admission/check-fast/release
plans fix scope. `certify.py --receipt` verifies a completed receipt and binds
its manifest, binary, commit and dirty state to the certificate; overlapping
summary/receipt statuses must agree. `--require-receipt-plan NAME` requires a
named plan's receipts to cover every class gate. `make check-all` is the
212-gate release lane, and `platinum` now requires a PASS `release` receipt
(`receipt_plan = "release"`). The lane is green at `949c1a3`: **212/212** in
2453.3 s wall. Platinum issuance still requires a clean tree and the
gold/platinum evidence.

Captured command evidence is commit-bound: `evidence_capture.py` records the
git commit, tree, tracked-dirty state, binary hash, exact command, exit state
and log digest, and classes declare `bound_evidence`. The verifier treats an
unbound or incomplete entry as missing and a mismatched commit/tree/dirty/
binary/command/log as a failure; an inline status clears the captured binding.
Owner assertions (`rc-ledger-complete`, `hardware-coverage`,
`operations-signoff`, `dogfood-walk`, `owner-signoff`) remain explicit
sign-offs, not captured command logs. The `dogfood-walk` assertion summarizes
the five distinct owner sessions defined by [the owner walk](dogfooding.md);
`scripts/dogfood.py` generates and validates the private packet, but never
writes a certificate or injects the status. Each credited session also carries
a valid `S*-feedback.md` feedback tree, and the review carries the campaign
feedback summary; both stay private.

`--commit` must match the checked-out HEAD and `--tree-hash` must belong to the
commit. A platinum receipt must be the canonical, strict, uncached `release`
plan expansion for the `release` context; partial, cached, relabelled or pooled
receipts do not satisfy it. Strict receipt acceptance validates exact boolean
flags and finite durations, unique plan-ordered gate IDs, zero cached
rows/count and dispatcher provenance with no cache key, integer return code 0,
`timed_out = false`, and complete retry provenance (positive budget, first
verdict, bounded first duration and recognized retry kind); receipt context
must match policy and any request context must agree. A clean-tree requirement
also fails closed when `tracked_dirty` is missing or null.

## The ladder

| Class | Extends | Adds | Full matrix? |
|---|---|---|---|
| `bronze` | `base` | `make check` evidence | No |
| `silver` | `bronze` | full gate matrix, `proofs-full`, `math-check` | Yes |
| `gold` | `silver` | version check, reproducible/archive packaging, five-session owner dogfood packet | Yes |
| `platinum` | `gold` | RC-ledger completeness, hardware coverage, operations sign-off, release receipt | Yes |
| `diamond` | `platinum` | external audit, long soak, cross-platform coverage, owner sign-off | Yes, owner-only |

The `base` class requires provenance: commit, tree hash, binary hash,
environment and a clean tree. A certificate is not `CERTIFIED` without them.

## Scoped classes

Scoped classes are siblings of the ladder, not lower tiers:

| Class | Scope |
|---|---|
| `renderer-beta` | full gates in the `render` and `water` groups plus `check-fast` |
| `editor-beta` | full gates in the `gui` group plus `check-fast` |
| `tooling` | tooling-tier gates plus symbol-census and attribution evidence |
| `security` | secret scan, SBOM, provenance, attribution and hardening evidence |

A scoped class must not claim engine-wide silver/gold coverage.

## Commands

```bash
python3 scripts/certify.py --check
python3 scripts/certify.py --list
python3 scripts/certify.py --class silver \
  --audit-json /tmp/opencode/audit-summary.json \
  --evidence-json /tmp/opencode/evidence.json

EVIDENCE=/tmp/opencode/evidence.json
python3 scripts/evidence_capture.py --name make-check \
  --out "$EVIDENCE" -- make check
python3 scripts/evidence_capture.py --name math-check \
  --out "$EVIDENCE" -- make math-check
python3 scripts/evidence_capture.py --name proofs-full \
  --out "$EVIDENCE" -- make proofs-full
AUDIT_JSON=/tmp/opencode/audit-summary.json \
  EVIDENCE_JSON="$EVIDENCE" \
  make certify CLASS=silver
```

Evidence bundles captured before the commit/tree binding (including the
historical `certificates/evidence.json` entries) are unbound and cannot
satisfy a current certificate; recapture them into a fresh bundle. Do not
extend an issued class's bundle in place: freeze a disjoint bundle (and its
log directory) per final candidate, or pass a separate `--evidence-json` for
additional evidence. `evidence_capture.py` rewrites by name, so the original
file digest is not a stable historical snapshot. For a release receipt, prefer
`--require-receipt-plan release` with a strict, uncached `make check-all`
receipt.

`audit_summary.py --context release` turns a required capability skip into
`BLOCKED`. `audit-summary-full` uses that context and writes the machine-readable
matrix to `certificates/audit-summary.json` by default (`AUDIT_SUMMARY_JSON` overrides
the path). A skip is not a pass and is never cached as one.

The certificate is written under `certificates/` unless `--out` or
`--no-write` is used. `CERTIFIED` requires every required gate and evidence
item to be `PASS`; any missing item, `FAIL`, `SKIP` or `BLOCKED` produces a
`NOT CERTIFIED` artifact with the reasons. `NOT CERTIFIED` artifacts are
written too; gaps are evidence, not something to hide.

## Evidence format

`--audit-json` accepts the `audit_summary.py --json` shape:

```json
{"gates": [{"gate": "symbol-census", "ok": true}]}
```

`--evidence-json` accepts a bundle:

```json
{"schema": 1, "evidence": [
  {"name": "proofs-full", "status": "PASS", "path": "..."},
  {"name": "make-check", "status": "PASS", "path": "..."}
]}
```

Inline `--evidence name=status` is available for local checks. Evidence names
are opaque in this first slice; a missing or misspelled name makes the
certificate `NOT CERTIFIED` rather than passing silently.

## Issued certificates

| Date | Class | Commit | Verdict | Evidence |
|---|---|---|---|---|
| 2026-11-17 | `bronze` | `2a4f6c07845d` | `CERTIFIED` | captured `make-check` PASS; local artifact SHA-256 `f347861ba0e7f440b736ce46261c989721b4d205854cfe21e8ef039e3b8b3363` |
| 2026-11-17 | `silver` | `d3196cde562a` | `CERTIFIED` | `make-check`, `math-check`, `proofs-full` PASS; 136/136 release-context matrix; local artifact SHA-256 `7eb97746c24626db8333ab2b62629e6558b2918e2541a6bfba2650b744713c14` |
| 2026-12-10 | `silver` | `965445a8f4cc` | `CERTIFIED` | Clean 212/212 release receipt (2449.5 s, `tracked_dirty=false`); bound `make-check`, `math-check`, `proofs-full`; local artifact SHA-256 `8a2a720a6a22f61586a75accd85e3395a22775c4b128f4486e3b7b59bac6ebfe`. Gold is missing only `dogfood-walk`; platinum is missing `dogfood-walk`, `hardware-coverage`, `operations-signoff` and `rc-ledger-complete`. |
| 2026-12-13 | `silver` | `6b3860c07ffc` | `CERTIFIED` | Clean 212/212 release receipt (2543.7 s, 0 retries, `tracked_dirty=false`, four solo gates first-attempt); bound `make-check`, `math-check`, `proofs-full`; local artifact SHA-256 `4c4411c71aa7648fa0fad788897faa936fc9d7a761c4a3f04ecb8393231fb485`. Gold is held pending the five-session owner walk; platinum remains missing the owner evidence. |

The artifact is local evidence under the ignored `certificates/` tree; the
certificate hash and the capture command are the durable record.

## Rules

- The ladder is data in `certificates.toml`; `gates.toml` remains the execution
  source of truth for gate commands, tiers, groups and inputs.
- The full matrix is a class requirement (`gate_tier = "full"` on `silver` and
  above), not a global gate flag.
- A capability skip is missing evidence for a class that requires it. A
  release-scoped class cannot paper over it.
- `diamond` is owner-only and remains aspirational until its criteria are
  written and reviewed.
- A certificate is bound to its commit, tree, binary and environment. Cached
  passes are not release evidence.
- The owner dogfood packet is five distinct owner sessions under `walk-v1`;
  AI-proxy or observer sessions give zero credit. Each credited session needs
  a valid feedback tree, and the review needs the campaign feedback summary.
  Keep the forms, feedback, report and review private under ignored
  `certificates/dogfood/` or outside the checkout.
- A fix changes the candidate: retain old attempts, replay the affected card,
  repeat all five for the new identity, and recapture the full matrix and bound
  evidence before issuing against the replacement.
- This layer records claims; it does not replace the RC ledger in
  [`release_candidate.md`](release_candidate.md), the evidence manifest, or the
  gate memory rules in [`gate_memory.md`](gate_memory.md).
