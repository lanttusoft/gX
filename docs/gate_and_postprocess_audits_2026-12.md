# Postprocess and gate audits — December 2026

<!-- [ai: three GPT-6.2 Sol read-only audits; maintainer review pending.] -->

Three read-only audits examined the postprocess stack, the sensitivity of the
gate suite, and the gate harness, selection and certification path. They inspected
source, the manifest and retained evidence; they ran no GPU/display gates and
changed no repository files. Measurements quoted below are retained-evidence or
in-memory counterexamples unless marked otherwise.

## 1. Postprocessing / HDR / display

No P0. The healthy raster HDR path has one display transform, and the fixed
cold-optical, HDR-compose, fog-freshness, GTAO-resize and MSAA-depth rows remain
healthy. The P1s are boundary defects:

- **Generic PP presets are not executable transactions.** `schema.c` can
  restore slot metadata without constructing programs, and a canvas refresh
  tears down shaders while recreating only textures.
- **RGB filters overwrite caller alpha and extent.** Motion blur/DOF write
  alpha 1; motion blur also copies at global dimensions. Palette/interlace
  output alpha 1 as well.
- **Rejected stages can still publish.** MB/DOF predicates did not require an
  admitted beauty present, and several stages ignored draw/copy acceptance.
  GTAO history, HDR optics/fog and SSGI reinjection have similar gaps.
- **Shader/uniform admission is per-call, not per-program.** Bloom caches H/V
  locations across programs; AO/GI cache six programs while individual routes
  can admit a subset.
- **Installed PP and the generic chain have different feedback/destination
  ownership.** The panel's enable flag, embedded feedback capture and
  compositor layer input are not one contract.

P2s: AE-only admission/cadence, TAA discontinuities and SSGI history
continuity, MB jitter fallback, FXAA-only/dither ownership, optical depth/blend
semantics, and generic PP feedback/release semantics.

The MB/DOF first hardening slice landed at `9438743`: admitted-beauty gates,
draw acceptance, caller alpha and caller extent. The DOF route/extent and true
motion control landed at `c99f934`. The generic PP preset loader now stages
programs before replacing the live chain: reload restores executable entries,
a rejected candidate leaves the previous chain intact, and the round-trip gate
requires the loaded inversion to transform the frame (measured 0.9 from the
inverted reference versus 123.3 from the identity frame). `postprocess` is the
28th admission gate.

## 2. Gate sensitivity / correctness

No P0. The strongest findings are false-pass paths:

- **Feature matrix single-arm collapse.** The verdict used the minimum black
  fraction of both arms; a half-black OFF image passed. The actual verdict was
  separate from `explain_metrics`. Fixed at `7ba8c76` with one evaluator,
  both-arm black, and blank-negative controls.
- **DOF resolution check could accept full-res images for reduced modes** and
  its “motion” arm changed camera pose while motion blur was off. Fixed at
  `c99f934` with route-extent and same-pose DOF-off controls.
- **Child SKIP could become PASS/cache.** Layered shadows, texture compression
  and model import can print `SKIP` and exit zero. Fixed at `7ba8c76` for the
  dispatcher: explicit SKIP is typed unavailable and is not cached.
- **Shadow coverage gaps.** Far CSM, point-face occupancy and layered-path
  casting lack depth-tagged receiver witnesses.
- **Motion blur lacks direction/source coverage.** The matrix measures unsigned
  change only; an axis swap or wrong tap is not distinguished.
- **Reload and PP rejection gates checked IDs/logs, not consumed pixels.**
  The standard GFX and raymarch reloads now compare rejected arms to a
  no-reload baseline and require the successful swap's ID in the draw-program
  trace.
- **GUI template identity and F1 reachability** were weaker than claimed.
  Every rendered GUI row now requires the forced template's canvas-make
  producer record and matching ID, so a different rendered template cannot
  satisfy the pixel threshold. The guide gate now injects scheduled ImGui F1
  key events, requires the guide to open and then close, and keeps the bounds
  check; F1 also runs before the panel keyboard-capture guard as a global help
  shortcut.

P2s: scene-smoke flat/wrong-content acceptance, AO/GI history with accumulation
disabled, optical/fog/display quality witnesses, texture sidecar identity,
retry/shared OFF capture provenance, and changed-selection omissions.

Proposed hardening family:

- `gfx-post-coverage-check`
- `gfx-post-reject-check` (landed)
- `gfx-pp-transaction-check`
- `gfx-history-reject-check`
- `gfx-shader-interface-readback-check`
- `gfx-shadow-layer-coverage-check`
- `gfx-display-publish-coverage-check`

Each should feed a known-good and a synthetic-bad result through the same
function that decides the gate verdict.

The rejection witness landed first. Frame-scoped hooks reject motion-blur
draw/copy and each DOF CoC/H/V/composite/copy stage; a post-effect final-canvas
dump proves the rejected frame equals the effect-off frame, never the warm
frame or partial scratch, and frame 21 matches a clean effect-on run. The gate
is part of the admission lane, which is now 32 gates.

## 3. Gate harness, modes and certification

No P0. P1s:

- **Certificate verifier can accept cached/mixed/unrelated evidence.** It
  reduces runs to names/statuses and takes provenance separately. Fixed for
  captured command evidence: each entry records commit/tree/dirty/binary, the
  declared command, exit state and log digest; every class declares
  `bound_evidence`; an inline status clears the captured binding. Unbound,
  mismatched, replayed or command-substituted logs cannot satisfy the class.
  Owner assertions remain explicit sign-offs.
- **Admission/release can be narrowed** through `CHECK_GPU_GATES`, exclusions
  and cache-enabled summaries. Named `admission`/`check-fast`/`release` plans
  now fix scope and reject filters, conflicting context and cache; the legacy
  variables are checked mirrors only.
- **Changed-path collection is fragile:** no merge base, staged reversals can
  disappear, Git errors are ignored and renames are mishandled.
- **Broad catch-all matches suppress fail-closed fallback.** Examples:
  `src/tools/imgui` selected only symbol census and Windows packaging;
  `src/rhi/rhi_fbo.c` selected six gates and no general render gate.
- **Run receipts did not bind manifest, scope, cache and dispatch identity.**
  Completed receipts now bind manifest/binary digests, the ordered plan digest,
  git identity, request scope, cache state and per-gate results. Platinum now
  requires the canonical strict, uncached `release` plan receipt; partial,
  cached, relabelled or pooled-coverage receipts are rejected.
- **Timeout/retry was not process-group-safe** and retried semantic failures.
  Per-gate manifest timeouts now apply, the runner kills the whole process
  session, the manifest retry budget is honored, and a retry pass is never
  cached. First/parallel verdicts and the retry reason stay in the receipt.

Mode conclusion:

- Keep `make check` as the fixed standard admission lane.
- Add `check-changed` as a **developer-only** lane.
- Add `check-all` as an additive platinum token only after authenticated
  receipts exist (wired at `949c1a3`).
- `ONLY`/`SKIP`/partial runs never satisfy admission or platinum evidence.

Coverage arithmetic: 226 registrations = 64 quick + 151 full-only + 10 tooling +
1 compute; full selects 212 after three supersessions; full+compute+tooling is
223; the standard admission lane is a 32-gate subset after `gfx-post-reject`,
post coverage, GFX/raymarch reload consumption, the PP transaction and the PP
routing transaction gate.
A true `check-all` must add the focused Make-only steps, not just widen the
manifest tier.

Parameters should be explicit: `BASE`, `TIER`, `JOBS`, `CACHE`, `ONLY`, `SKIP`,
`EVIDENCE`, `TIMEOUT`, `FAIL_FAST`. Strict lanes reject filters and cache; a
cache hit is `CACHED`, not a fresh pass; missing/skipped/blocked work cannot
satisfy an automated certificate token.

## Cross-cutting hardening order

1. Verdict integrity and typed skips (landed `7ba8c76`).
2. Finish MB/DOF coverage, rejection and route witnesses (started `9438743`,
   `c99f934`; rejection witness landed with `gfx-post-reject`).
3. Postprocess transaction/coverage/history hardening gates. The PP preset
   executable-load transaction landed with the `postprocess` admission gate;
   routing/coverage and history witnesses remain open.
4. Robust changed-path planner and `check-changed`.
5. Versioned run receipts, immutable strict plans and certificate binding.
   The changed-path planner and `check-changed` developer lane landed at
   `7891560`; they are explicitly partial and not admission evidence. Versioned
   receipts now bind the manifest, ordered plan, binary, request scope and
   per-gate results (`scripts/gate_receipt.py`); named strict plans now fix
   admission/check-fast/release scope (`plans.toml`) and reject filters/cache.
   `certify.py --receipt` verifies manifest/binary/commit/dirty binding and
   rejects mixed summary/receipt statuses; `--require-receipt-plan` enforces
   named-plan gate coverage. `make check-all` runs `check-cpu` plus the
   212-gate release plan. The first run was 198/212; the remaining lensflare
   and water positives were fixed as fixture contracts. The lane is green at
   `949c1a3`: **212/212** in 2453.3 s wall. `platinum` now requires a PASS
   `release` receipt (`receipt_plan = "release"`).
6. Shadow/temporal/GUI/display identity gates and quality calibration.

## Evidence limits

The audits did not run mutated renderer builds or fresh GPU gates. The matrix
collapse, DOF resolution and certificate counterexamples were measured from
retained images or in-memory fixtures; the production renderer was not shown to
exhibit those synthetic failures. Defects are source-confirmed where stated;
visual impact remains conditional until a focused mutation is run.

## Gate audits — made durable

- Postprocess audit: report-only, no source/default change.
- Gate sensitivity audit: verdict and DOF fixes landed; hardening family open.
- Gate harness audit: mode/parameter and receipt plan recorded; no strict-lane
  change yet.
