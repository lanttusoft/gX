# Gate memory and audit/test unification

Status: manifest + changed-only planner + opt-in shared cache (2026-10-31). The existing
`audit_summary.py` result cache is retained; this document records what it
already does, what it misses, and how the unified gate manifest works.

## Why this exists

Most gate work is deterministic. Re-running an unchanged gate costs time
without adding evidence, but reusing a stale result costs trust. The goal is a
**content-addressed gate memory**: reuse a pass only when every input that can
change its verdict is identical; always re-run failures; make the reason for a
reuse or a re-run inspectable.

## Current state (measured 2026-10-31)

- `audit_summary.py` caches **passing** gate results in
  `build/.audit_cache.json`, keyed by a source-input digest plus the gate
  script. A failed gate is never stored.
- Quick matrix: 20 gates, **236 s** first run at `AUDIT_JOBS=2`; the
  deduplicated full matrix is 84 gates (**1,207 s**). `AUDIT_JOBS=4` is not
  reliably faster on the GTX 1060 (capture contention; 267 s with a
  sequential retry), so 2 remains the default.
- `make check` repeat: **61 s**. It does not use the gate cache; only its
  sub-tools (CMake, Lake/Lean) have their own incremental state.
- `make cache-check` pins the contract: clean run executes, repeat is cached,
  `--no-cache` re-runs.
- `AUDIT_CACHE=0`, `audit_summary.py --no-cache`, `--cache-clear` and
  `make audit-cache-clear` are the escape hatches. `audit_summary.py
  --exclude NAMES` skips explicitly named gates after tier/`--only`
  selection; unknown names and an exclusion that empties the selection are
  rejected. The full `version-gate` path runs `check-cpu` then the complete
  `audit-summary-full`, so the gate matrix and JSON evidence stay complete
  without a `check-gpu` rerun.
- `--explain` and `make audit-cache-show` expose why a gate is fresh or stale.
- `gates.toml` is now the source of truth for the audit gate list, tiers,
  groups, cache policy and shared harness files. `scripts/audit_summary.py`
  loads it and keeps the old hardcoded list only as a fallback. A full run
  skips a quick gate whose `superseded_by` full sibling runs the same script
  with a superset (`matrix-quick`, `gui-quick`, `gui-layout-quick`); the
  `cache` self-test is a `tooling`-tier gate, not an engine gate.
- `scripts/gates.py` adds `list`, `plan`, `run`, `explain` and `cache`;
  `make gates-list`, `gates-plan`, `gates-run` and `gates-check` wrap it.
  `--manifest PATH` applies to execution as well as selection: the runner
  receives the same manifest instead of reloading the default.
- `--changed REF` (or `--files a,b`) maps a Git diff to affected gates through
  declared group inputs and shared harness files. `docs/` changes select no
  audit gates; an unmapped build input conservatively selects all gates. A
  direct `audit_summary.py --only` or `--exclude` with no names is rejected
  (exit 2) rather than reporting a green 0/0 run; the planner's
  no-affected-gates outcome is a separate, intentional no-op.
- Per-gate cache policy is honored: `cache = "never"` bypasses the cache for
  `profile` and `cache`; the rest use content-addressed passes. A failure in
  a parallel batch is retried sequentially **once** after the batch; the first
  parallel verdict and duration stay attached so contention remains visible,
  and a second failure is final rather than a third attempt.
- `AUDIT_CACHE_DIR=/path` opts into a shared cache directory. Entries are
  stored per gate and per content key, merged under a file lock and written
  atomically, so parallel worktrees do not lose passes. The directory is not
  part of a release archive; release/version gates still run clean.

## Cache key contract

A gate result is reusable only when all of these match:

1. **Build inputs** — `src/`, `resources/`, `scripts/`, `cmake/`, top-level
   build files, frozen raylib API headers, selected CMake profile, toolchain
   identity (`build_input_digest`).
2. **Per-gate manifest inputs** — every declaration for that gate in
   `gates.toml`: `[shared].files`, gate `inputs`, group inputs and the gate
   script pattern, hashed into the `inputs` part. Directories are content
   hashed, glob patterns expand deterministically under the repo root, and
   missing files/globs are explicit markers so creation invalidates. Input
   order/duplicates do not change the digest. Tooling gates therefore
   invalidate on `certificates.toml`, `tools.toml`/`docs/tools.md`, `sbom/`,
   `license/`, paper/citation docs and shared manifest files even though
   those paths are outside `[defaults].build_inputs` (GX-I288).
3. **Gate identity** — the gate script content and its arguments
   (`--quick`, `--full`, `--only`, fixture selectors).
4. **Gate environment** — `GX_*`/`AUDIT_*` knobs, display/session, Mesa/NVIDIA
   overrides, locale/timezone, Python import path. Scheduler-only controls
   (`AUDIT_CACHE`, `AUDIT_JOBS`) are excluded.
5. **Hardware/runtime identity** — OS/kernel/arch, Python and NumPy versions,
   stable GPU vendor/renderer/driver strings. Live GPU memory counters are
   deliberately excluded because they change between processes.
6. **Verdict state** — only passes are stored; failures always run again.

`audit_cache.py --show` compares the stored parts and reports
`base/script/env/inputs/hardware changed` (or `inputs unknown` when the gate
is not in the available manifest). `audit_summary.py --explain` also compares
the gate arguments and manifest inputs. `CACHE_VERSION` was bumped for the
`inputs` part, so older cache files are ignored and rebuilt; strict plans and
receipts still run without relying on the cache.

## What should be audited again?

| Situation | Re-run? | Why |
| --- | --- | --- |
| Same inputs, args, environment, hardware; previous pass | No | Nothing that can change the verdict moved. |
| Any source/resource/script/build-profile change | Yes | The gate's subject or harness changed. |
| Gate args changed (`--quick` -> `--full`, different fixture) | Yes | Different assertions or coverage. |
| Display size, `GX_AUDIT_FULLSIZE`, GPU/driver or Mesa/NVIDIA override changed | Yes | Rendering gates can legitimately change verdicts. |
| Previous failure | Yes | Failures are not cached; flakiness stays visible. |
| Timing/performance gate, network fetch, mutating fixture, or nondeterministic seed | Never cache | A pass is not reproducible evidence. |
| Release/version gate | Full clean run | Release evidence must not depend on a local cache. |
| Periodic clean run (nightly/weekly) | Full run | Detects cache drift and environment regressions. |

The last two rows are the safety valve: a cache is an optimization, not a
release certificate.

## Gaps found in the current system

- Gate arguments and gate-relevant environment were not in the key. A change
  from `--quick` to `--full`, a different display size, or a `GX_*` switch
  could reuse a stale pass. Fixed in the first slice.
- The hardware probe originally included live GPU memory, so the key changed
  between processes. Fixed to stable vendor/renderer/driver identity.
- `make check` does not use the gate cache at all. Its deterministic steps
  (unit tests, math pass, scene smokes, static audits) still run every time.
- The gate list lives in at least three places: the Makefile target list and
  inline recipes, `audit_summary.GATES`, and `version_check.TIERS`. They can
  drift; a gate can exist in one path and be absent from another.
- The base digest hashes every file under `scripts/`, so editing one gate
  script invalidates every gate. It is conservative but over-invalidates.
- Build inputs used to be a hardcoded subset outside the manifest.
  Fixed: `audit_cache.build_input_digest()` now follows
  `[defaults].build_inputs` from `gates.toml`, including `patches/`,
  `modules/` and `external/raylib/`; disposable roots without a manifest use
  the same list as a fallback. VCS metadata is excluded from tree hashes.
- Per-gate dependencies used to rely only on the shared roots, so tooling
  inputs outside them could change without invalidating a cached pass.
  Fixed in GX-I288: each gate's complete manifest inputs (`[shared].files`,
  gate/group `inputs`, script and glob/missing markers) enter the `inputs`
  cache part via `inputs_digest()`. Undeclared files still do not enter the
  key; declare them in the manifest if a gate depends on them.
- The planner uses group-level input globs, not per-file dependencies;
  `src/common/` and `resources/tools/` still over-select.
- `make check` still does not use the gate cache, and `version_check.TIERS`
  remains separate from the manifest.
- The shared cache is opt-in and local/CI-managed; there is no central
  service or eviction policy yet.

## Unified gate manifest

`gates.toml` is the source of truth for the audit gates:

```toml
[gate.water]
script = "gfx_water_check.py"
args = []
tier = ["full"]
group = "water"
cache = "content"        # content | never | ttl
timeout = 1200
retries = 1
description = "Water surface, fog and planar reflection contracts."
```

Group inputs live once:

```toml
[groups.water]
inputs = ["src/renderer/", "resources/shader/", "resources/tools/",
          "src/common/"]
```

`cache = "content"` is the default for deterministic gates. `never` is for
timing, network, mutating or nondeterministic gates. `ttl` is reserved for
environment-sensitive gates that should be refreshed periodically.

The runner exposes:

```bash
make gates-list
make gates-plan TIER=full CHANGED=HEAD~1
make gates-run TIER=quick CHANGED=HEAD~1
python3 scripts/gates.py explain water
python3 scripts/gates.py plan --tier full --files src/renderer/water.c
python3 scripts/gates.py cache --show
```

`audit_summary.py` loads the same manifest. `--changed REF` (or `--files`) maps
a Git diff to affected gates through group inputs and shared harness files.
Shared files invalidate every gate; an unmapped build input conservatively
selects all gates; `docs/` changes select none. The manifest test rejects a
missing gate script or unknown group.

## Certificate classes and optionality

`certificates.toml` defines additive evidence classes; the named
`bronze` → `silver` → `gold` → `platinum` → `diamond` ladder is reserved.
Gate coverage resolves from this manifest: `silver` and above require the full
matrix, scoped classes require their named groups, and a missing/skipped
required item produces a `NOT CERTIFIED` artifact. Optionality is therefore
relative to a class, never a global gate flag. `certify-check` validates the
class DAG and gate coverage.

## Capability requirements

A gate may declare:

```toml
mode = "capability"        # required | capability | opt-in | release-only
requires = ["display"]
required_for = ["release"]
```

`gate_capabilities.py` supplies side-effect-free probes (`display`, `gpu`,
`libclang`, `clang-tidy`, `proofs-checkout`, `mathlib`, `lake`, `ode`, `mingw`,
`wine`, `compiler`, `platform`). `audit_summary.py --context
local|check|check-fast|tooling|release` evaluates them before running a gate:

- `required`: missing capability is `BLOCKED`.
- `capability`: missing capability is `SKIP` unless the context is listed in
  `required_for`, or the gate was explicitly selected with `--only`, which is
  `BLOCKED`.
- `opt-in`: `SKIP` unless explicitly selected.
- `release-only`: `SKIP` outside a release context.

`SKIP` and `NOT-APPLICABLE` are not passes; `BLOCKED` fails the summary. Skips
are never cached, and a cached pass is not reused if the capability probe now
fails. `make audit-summary-full` uses `--context release`.

## Explicit supersede edges and redundancy audit

<!-- //ai: tooling-only audit; explicit edges are the only skip evidence. -->
As measured 2026-11-17, the manifest has 150 entries, 137 gates in the full
matrix, and three explicit edges: `matrix-quick` → `matrix`, `gui-quick` →
`gui-matrix`, and `gui-layout-quick` → `gui-layout`. `superseded_by` remains
the only tier-selection skip mechanism; capability `SKIP`/`BLOCKED` statuses
are explicit runner outcomes, recorded and never cached as passes.

`scripts/gate_redundancy_audit.py` is a tooling-only structural audit. It runs
from `make gates-check` and the manifest test discovery in `make check` and
`check-fast`. It enforces:

- every target exists; no self-edge or directed cycle. Cycle detection is the
  GX-I055 three-colour DFS rule and reports the path.
- a superseded gate is quick-tier only; its target is full-tier and not
  quick-tier. A full-tier gate is never removed.
- source and target keep the same script, group and cache policy; the target
  command equals the source command without `--quick`.
- duplicate `script + args` commands are rejected.
- `select_tier` skips exactly the explicit edges in the full tier. The audit
  compares every tier's selection with the declared tiers and fails on any
  hidden skip.

The audit also reports advisory group, shared-script and explicit-input
clusters, plus the gate scripts that `make check` and `check-fast` invoke
directly. Those overlaps are admission layering, not redundancy, and never
cause a skip. A future cross-script `covered_by` edge would still need explicit
semantic evidence and review; the audit proves structural safety, not coverage.

## Shared cache

The cache is local to `build/` by default. To share passes across worktrees or
CI jobs:

```bash
AUDIT_CACHE_DIR=/path/to/gx-audit-cache make audit-summary
AUDIT_CACHE_DIR=/path/to/gx-audit-cache make audit-cache-show
AUDIT_CACHE_DIR=/path/to/gx-audit-cache make audit-cache-clear
```

The cache file is `$AUDIT_CACHE_DIR/.audit_cache.json`; entries are keyed by
gate name and the full content key, and `save()` merges the on-disk entries
before an atomic replace. `AUDIT_CACHE_DIR` is excluded from the gate
environment fingerprint. The shared cache is an optimization, not release
evidence: `AUDIT_CACHE_DIR` must not be used for the
version/release gate.

<!-- [ai: idea=GX-I280] corrupt audit-cache validation and quarantine recovery. -->
## Corrupt-cache recovery

The audit cache is untrusted local state: `load()` validates the complete JSON
document before use. The root must be an object with the current
`CACHE_VERSION`, `gates` must be an object of gate buckets, and every passing
entry must have a matching string key, exact boolean `ok: true`, nonempty
`verdict` and `script`, finite nonnegative `seconds`, optional string `when`,
and (when present) all six typed `parts` (`base`, `script`, `args`, `env`,
`hardware`, `inputs`) whose derived key matches the entry.
Any parse, encoding or schema failure ignores the whole cache and returns an
empty cache; malformed entries can never produce a cached pass or crash
`--show`, `lookup` or `explain`.

A corrupt file is quarantined under the cache lock by atomically renaming it
to the sibling `.audit_cache.json.corrupt` file (latest corrupt copy only;
an existing backup is replaced) before the next save writes a fresh valid
cache. Warnings are printed as `AUDIT_CACHE: ...`; `make audit-cache-show`
reports an empty cache after recovery and `make audit-cache-clear` removes
the cache, lock, quarantine and temporary files. A version mismatch is
ignored and replaced without quarantine. Missing files are clean; unreadable
cache paths and cache write failures are reported as warnings instead of
failing a gate run because the cache is only an optimization. Release and
version gates still run without relying on the cache.

## Rollout

1. **Cache correctness** (this slice): args, gate environment, stable hardware
   identity, `--explain`, public `cache-check` fixture.
2. **Manifest for audit gates** — done: `gates.toml`, `list`/`plan`/`run`/
   `explain`, and `audit_summary.py` loads the manifest.
3. **Per-gate dependencies** — done in GX-I288: shared harness, gate/group
   inputs, script and glob/missing markers are in the cache key; undeclared
   files remain outside by contract. Proof inputs stay outside unless
   declared.
4. **`make check` memory** — pending: cache the deterministic, non-GPU steps
   first (unit tests, math, static audits). Keep Lean/Lake's own build cache
   and never cache release packaging or save/overwrite probes.
5. **Changed-only and shared cache** — `--changed`/`--files` and the opt-in
   `AUDIT_CACHE_DIR` shared cache are in; a central CI cache/eviction policy
   remains future work.

## Risks and mitigations

- **Stale pass** — pass-only storage, explicit environment/hardware parts,
  `--explain`, `CACHE_VERSION` bumps, periodic clean runs.
- **False confidence** — a cached pass is evidence for the same inputs, not a
  release certificate; release/version gates always run clean.
- **Cache poisoning** — the cache lives under `build/` and is never part of a
  release archive; shared caches should be opt-in and content-addressed.
- **Maintenance burden** — the manifest must stay small and generated Make
  targets should remain stable for humans and CI.
- **Environment drift** — hardware identity is best-effort; if no stable GPU
  probe is available, rendering gates should fall back to `cache = "never"` or
  a short TTL rather than claiming a portable pass.

## Non-goals

- Caching failures or hiding flaky gates.
- Replacing CMake/Ninja or Lake's incremental builds.
- Treating a local cache as a substitute for the release gate matrix.
- Hashing secrets or the entire process environment.

## References

- `scripts/audit_cache.py` — key, cache file, `--show`, corrupt-cache recovery.
- `scripts/audit_summary.py` — gate list, scheduler, `--explain`.
- `scripts/gate_redundancy_audit.py` — explicit-edge and redundancy audit.
- `scripts/test_gate_redundancy_audit.py` — edge, duplicate and overlap controls.
- `scripts/audit_cache_check.py` — clean/repeat/no-cache contract.
- `scripts/test_audit_cache.py` — input, args, environment, explain and
  corrupt-cache recovery tests.
- `scripts/test_audit_summary.py` — cache policy and end-to-end cache recovery
  tests.
- `docs/architecture.md` — audit runner context.
