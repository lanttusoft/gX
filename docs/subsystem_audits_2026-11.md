# gX — Subsystem audits, November 2026

<!-- //ai: read-only subagent audits and remediation ledger. -->

Status: **audit + first remediation + attribution/matrix pass** (2026-11-17).
Four read-only subagents (GPT-6 Luna) reviewed `gxmath`, `common`, `wrappers`
and `backend` with correctness, contract, secret/privacy, attribution and
gate-coverage lenses. No engine/GPU builds were run by the auditors; findings
were reproduced or fixed in the implementation tree under the normal admission
gates.

## Fixed in this pass

- **gxmath — antiparallel vector-to-vector rotation.** The old cross-product
  construction returned a zero quaternion for opposite vectors. Unit inputs are
  normalized; a stable perpendicular half-turn is returned for the antiparallel
  case; zero-length inputs return identity. Native parallel, antiparallel,
  non-unit and zero-vector tests were added.
- **common — JSON numeric bounds and control characters.** `get_int`/
  `get_int64` now clamp out-of-range doubles instead of invoking undefined
  floating-to-integer conversions, and unescaped bytes below `0x20` are rejected
  by the parser instead of being accepted inconsistently with other JSON
  implementations.
- **common — schema string capacity.** `char[1]` scalar/array destinations now
  terminate safely instead of writing past the buffer.
- **common/wrappers/backend — preset asset-root containment.** Relative `..`
  traversal and symlink escapes are rejected against the canonical asset root;
  the resolver returns a tri-state so model/texture/cubemap/image/font/async
  loaders fail closed instead of falling back outside the root. Absolute paths
  remain an explicit trusted-input escape hatch. The override root is protected
  by a mutex.
- **wrappers — async model slot table.** Slot allocation, lookup and cleanup are
  mutex-protected; long async paths are rejected instead of truncated.
- **wrappers — height-grid overflow.** Sample-count multiplication is checked
  before allocation and indices are rejected above the 16-bit range.
- **wrappers — SDF font failure.** Invalid path/size and texture-upload failure
  now free glyphs/recs and return an empty font.
- **wrappers — path override coverage.** Raw/animated image loaders now use the
  same override resolution as ordinary images.
- **backend — render-target allocation rollback.** FBO/texture allocation
  failures disable and delete the framebuffer instead of returning a live,
  bound target.
- **common/types + GUI — matrix storage contract.** Clarified the logical
  row-major `m` index versus the physical column-major field order, documented
  the `&matrix.m0` + GL_TRUE upload, and fixed the GUI texture `USE_MATRIX`
  path to pass the physical layout to `gX_RHI_Matrix_Mult` instead of the
  logical `gX_Matrix_To_F32a16` array. Native layout witnesses cover the
  logical array, the physical offset and the RHI stack input.
- **attribution — gxmath, raymath and CPU SDF.** Corrected the gxmath
  copyright holder to lanttu; made the renamed/modified raymath v1.5
  derivative and retained zlib/libpng notice explicit in `gxmath.h` and
  `license/NOTICE.md`; added Inigo Quilez MIT formulation credit to the CPU
  SDF twins in `src/gxmath/sdf.{h,c}`. `attribution-check` now pins
  `gxmath.h`, `sdf.h` and `common/types/matrix.h`.
- **attribution** markers were added to the changed wrapper/path/picker blocks.

## Remaining findings

- **gxmath:** singular `gX_Matrix_Invert` behavior is unspecified (finite input,
  non-finite output); output-pointer preconditions for `ToAxisAngle` are
  undocumented. Decide checked API vs documented precondition.
- **common:** logging mutates shared sinks/state without synchronization; decide
  main-thread-only contract or add a lock. Add JSON bound/control regression
  seeds to the runtime probe.
- **wrappers:** DDS header reads use casted pointers and 32-bit size arithmetic;
  raw string append lacks a destination-capacity contract; conversion boundary
  shallow-copies backend structs and relies on ABI-identical layouts. Add
  alignment/overflow/ABI assertions or conversion tests.
- **wrappers:** cubemap path resolution has no guest fallback on failure; define
  whether external cubemaps use the same fallback policy as textures.
- **backend:** add a fault-injection test for the render-target allocation
  rollback and a focused test for preset-root containment (the external-preset
  gate now covers traversal/symlink).
- **coverage:** no focused async-slot concurrency stress or TSan lane yet.

## Evidence

- `./build/gX_build --test-only`: 0 errors, including the new quaternion cases.
- `make runtime-input-check`: PASS (JSON boundaries and preset controls).
- `make gfx-preset-external-check`: PASS (v1/v2, comments, asset root,
  picker accept, traversal/symlink and unsafe-path rejection).
- `python3 scripts/editor_input_check.py`: PASS (palette double-click now
  delivers the command).
- `make check`: PASS (exit 0) after the audit fixes, including the Lean proof
  audit (60 modules, 1,347 theorem declarations, standard axioms only).
- Full matrix: PASS — **136/136** at `6e2005a`, 1,759.4 s wall / 3,479.8 s gate time (AUDIT_CACHE=0, no retries); `symbol-census` 4.4 s and `certify-check` 0.2 s. The preceding `8bd78d7` slice passed **135/135** (1,743.9 s wall / 3,448.3 s gate time).

No secret values or private paths were reproduced in this report; auditors were
instructed to cite locations only.
