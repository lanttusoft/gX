# Wavefront OBJ n-gon and sync-shape loading audit — 2026-11-27

Read-only review by **GPT-6.2 Sol (`openai/gpt-6.2-sol`)** at `1121ef4`,
following a user-reported P0 when loading a 1.8 MB Blender OBJ export. The
asset has six `o` sections, one material, 13,591 positions, 18,217 UVs,
10,256 normals, 12,618 faces, 704 faces above five corners (maximum 47),
and 26,809 triangles / 80,427 draw vertices if every ring is triangulated.
Source and asset inspection only; no engine run, build, sanitizer or GPU test
was part of the review. The implementation and runtime checks below were
performed separately in this tree.

## Verdict

**P0 fixed:** the vendored tinyobj face path used fixed 16-slot arrays for
raw corners, emitted corners and emitted triangle records. Its assertion
admitted at most five corners; a six- or seven-corner face aborted a Debug
build even though the data fit, and larger faces could write past the arrays
when assertions were disabled.

The fix keeps 16 inline slots, grows a per-line heap ring only when needed,
allocates the emitted triangle arrays for oversized faces, frees both with the
command array, and rejects overlong OBJ lines before the fixed copy. The
sync raylib loader now consumes emitted face-record offsets instead of source
polygon offsets, so a triangulated n-gon cannot shift the shape/material
ranges of later objects.

## Findings

| ID | Severity | Finding | Status |
|---|---|---|---|
| OBJ-01 | **P0** | Fixed face arrays and a capacity assertion that accepted at most five corners; six/seven-corner faces aborted Debug and larger faces could exceed the arrays in Release. | **Fixed.** 16 inline slots plus checked heap growth; emitted triangles allocated separately; 6-gon and 47-gon regressions. |
| OBJ-02 | P1 | `parseLine` copied into a 4096-byte buffer after an assertion, so an overlong line was not a checked input bound. | **Fixed:** a line at or above 4096 bytes is checked before the copy; comments/blank records are ignored, while every overlong state/index/face declaration is fatal. Zero indices no longer alias vertex 0, and out-of-range relative/absolute references are rejected by both sync and async paths. |
| OBJ-03 | P1 | Shape offsets counted source polygons while `LoadOBJ` iterated emitted triangles; the terminal boundary used the corner count instead of the face count. | **Fixed.** `tinyobj_shape_t` publishes `emitted_face_offset/length`; the three raylib passes use those ranges and `num_faces` as the terminal boundary. |
| OBJ-04 | P1 | Sync deindexing checks UV/normal absence but not all upper bounds; several allocations and early returns lack staged cleanup; failed `Model` attempts are discarded without an unload. | **Fixed:** sync validates every position/optional index against its stream and rejects empty output before allocating meshes. Every builder and material-map allocation is checked, and parser OOM unwinds commands, attributes, shapes, materials and CWD instead of publishing a partial model. `obj-alloc-check` faults 8 builder, 2 material and all 32 tinyobj allocations in the fixture; every failure returns empty outputs with zero live allocations. |
| OBJ-05 | P1 | Async index/vertex arithmetic can overflow on very large inputs; a terminal async parse failure can leave `loadAsap` set and requeue. | **Fixed for count/upload arithmetic:** a terminal async parse failure clears `loadAsap`, reports once and frees the slot; `gX_Model_ObjCountsValid` bounds triangle-soup counts and 3/2/4-component buffer products. |
| OBJ-06 | P1 | MTL `newmtl`/allocation paths have independent bounds and rollback gaps; the geometry-only worker still reaches MTL I/O. | **Fixed:** the async worker passes `TINYOBJ_FLAG_NO_MTL`; `newmtl` names are bounded by the line; material growth/string duplication failures unwind through `TINYOBJ_ERROR_OUT_OF_MEMORY`; and hash-table creation/growth is checked and transactional. |
| OBJ-07 | P1 | Mesh byte/count sizing narrows to signed/int/`GLsizei`; there is no 65,535-vertex OBJ limit because OBJ meshes are non-indexed triangle soups. | **Fixed:** async and sync paths require `vertexCount <= 0x7FFFFFFF/3` and fit the 3/2/4-component allocations; the sync loader validates every mesh count before allocating buffers. |
| OBJ-08 | P2 | Sync/async material behaviour differs: sync uses sidecar MTL/textures and CWD, async produces one default-material mesh. | **Fixed:** the async worker resolves and parses the sidecar MTL on absolute paths, rewrites the geometry parse's `mtllib` path, and splits triangles into one mesh/material by the parser's material IDs. Each material gets its diffuse color/texture with mipmaps. |
| OBJ-09 | P2 | The 5 MB async threshold is not global; the guest probe is synchronous, and queue admission can leave a stale pending flag. | **Fixed:** the threshold uses the resolved override/guest file size; admission rejection clears the slot and falls back to the sync loader instead of a stale pending flag; and a guest OBJ above the threshold skips the synchronous probe, deferring normalization to the async AABB (`MODEL_ASYNC_SCALE`). |
| OBJ-10 | P1 | The first-corner fan reverses/hides some triangles on concave rings; the reported export had 304 mixed projected-fan rings. | **Fixed:** triangulation now keeps the raw ring and ear-clips concave faces against projected positions, preserving ring winding and falling back to the legacy fan for convex/degenerate rings. The native C-shape contract requires six positive-area triangles summing to the polygon area. |

The Sol report also noted that a first-corner fan reverses some triangles on
concave rings in this export (304 rings with mixed projected fan winding).
The loader now ear-clips concave rings against projected positions and keeps
the legacy fan only for convex/degenerate rings.

**Raw-shape/tuple contract (2026-11-28):** `gX_Model_ObjRawProbe` parses
without triangulation and pins one six-corner face record, six corners and a
one-face emitted range; the C-shape contract also rejects repeated corner
positions and zero/negative triangle areas.

**Post-fix review (GPT-6.2 Astra, 2026-11-27).** The fixed-array P0 is
closed and the 47-corner heap paths / emitted shape ranges are sound. Two
patch-related P1s were fixed in the same slice: (1) a face allocation failure
now sets `COMMAND_ERROR`/`TINYOBJ_ERROR_OUT_OF_MEMORY`, unwinds the parsed
prefix and returns a fatal result instead of silently dropping geometry;
(2) an overlong non-comment record is fatal (comments/blank records remain
safe), and the sync loader validates every referenced index and rejects empty
output before allocating mesh buffers. The gate now also requires
`invalid_index=0/0` and `overlong=0/0` negative arms. All items listed then
are now fixed: builder/material/parser allocation injection, exact
nondegenerate tuple/winding checks, non-triangulated shape ranges, and the
MTL/upload/material parity rows above.

## Implemented slice

- `external/raylib/src/external/tinyobj_loader_c.h`: bounded dynamic face
  storage, overlong-line guard, emitted shape ranges, per-command cleanup.
- `external/raylib/src/rmodels.c`: emitted-range mesh splitting and
  `num_faces` terminal boundary.
- `src/renderer/gfx/scene.c`: guest mesh-count/per-mesh trace
  (`GX_T_GUEST_MESH_TRACE`) for the sync split witness.
- `src/main_tests.c`: six-gon (4 triangles / 12 vertices), 47-gon
  (45 / 135), ordered fan tuple check, overlong-line rejection.
- `scripts/obj_ngon_check.py` and `scripts/test_obj_ngon_contract.py`:
  a generated two-object OBJ through the real sync loader; requires
  `verts=147`, `meshes=2`, mesh 0 `(12,4)`, mesh 1 `(135,45)`.
- `make obj-ngon-check` is a full-tier gate.

## Verification

- `./build/gX_build --test-only` — parser regressions pass.
- `make obj-ngon-check` — `OBJ_NGON_CHECK: PASS verts=147 meshes=2
  mesh0=(12, 4) mesh1=(135, 45) invalid_index=0/0 overlong=0/0`.
- `make obj-async-check` — `OBJ_ASYNC_CHECK: PASS verts=3 meshes=1
  async=1/1 terminal_starts=1 geometry_only=1`; the padded 5.3 MB guest OBJ
  resolves through the guest root, the async worker does not touch
  `missing.mtl`, and an invalid-index terminal parse fails once without
  requeueing.
- `make obj-ngon-check` — `OBJ_NGON_CHECK: PASS ... mtl_long=1 mtl_grow=1`;
  a 5000-char `newmtl` name in a sync sidecar MTL loads without a stack
  overwrite or assertion, and a 10-material MTL with a forced capacity of 4
  exercises checked hash-table growth.
- `--test-only` — `gX_Model_ObjCountsValid` accepts 3/6 and the
  `0x7FFFFFFF/3` boundary, rejects 0/1/2/4/`0x7FFFFFFF`/boundary+1.
- `obj-async-check` forced-admission arm — no async start, trace
  `async admission rejected`, sync fallback loads 3 vertices / 1 mesh.
- `obj-async-check` material arm — async sidecar `red.mtl` yields
  `MODEL_ASYNC_MATERIAL ... count=1 diffuse=(1.000,0.000,0.000) tex=1`
  and the mesh completes; the two-material arm yields `count=2 meshes=2`
  and publishes a two-mesh model.
- `obj-async-check` guest arm — a padded 5.3 MB guest OBJ spawns with
  `auto=1` and zero sync-probed vertices, then the completed async model
  reports `MODEL_ASYNC_SCALE ... scale=0.4000` (`auto_scale=1`).
- `obj-ngon-check` textured arm — the sync probe reports
  `MODEL_TEXTURE_OWN ... count=1` and releases it with
  `MODEL_TEXTURE_UNLOAD: count=1`; the spawned model still loads `(3,1)`.
- `obj-async-check` positive arm — async completion reports
  `MODEL_TEXTURE_OWN ... count=1`, `MODEL_PREP: normals=1 tangents=1`, and a
  deterministic model removal reports `MODEL_TEXTURE_UNLOAD: count=1`.
- `obj-async-check` MTL parity arm — a material with `map_Kd`, `map_Ks`,
  `map_bump` and `disp` reports `textures=4`, owns four textures and unloads
  all four; the sync textured arm owns the same four.
- `obj-async-check` prefix arm — a leading face before `usemtl blue` takes the
  following blue material, publishes one mesh and reports the blue diffuse.
- strengthened gate rows — sync multi-MTL materials `(3,1,0)/(3,1,1)`, async
  split rows with the same material pairing, `MODEL_TEXTURE_ID` IDs distinct
  from the default texture, exact async scales `1.2/0.4`, and terminal
  post-failure state.
- `make obj-alloc-check` — each of the eight sync builder allocation
  positions is injected in turn; every fault reports the injection and
  `OBJ build allocation failed`, keeps `verts=0 meshes=0` and writes no
  `OBJ_ALLOC` success trace, while the overrun position loads `verts=3
  meshes=1` (`calls=8 faults=8 overrun=1`). A two-material control builds
  `verts=6 meshes=2` and 12 builder allocations; failing material 1 or 2
  reports `injected material allocation failure`, cleans the built maps and
  publishes `verts=0 meshes=0` (`material_faults=2`). A valgrind run of the
  last builder fault reports no invalid free/read/write outside NVIDIA driver
  startup noise.
- `obj-async-check` terminal material arms — forced MTL parse and split
  allocation failures report `Model async load FAILED` with the specific
  message, publish `verts=0 meshes=0`, and neither complete nor requeue
  (`mtl_fail=1 split_fail=1`).
- `--test-only` async ownership — two distinct handles are started and
  cancelled, then four more starts and a final start all succeed with distinct
  handles; cancelled slots are reclaimed instead of exhausting the queue.
- `--test-only` concave C-shape — six emitted triangles, every signed area
  positive, area sum 7.0; the legacy fan has a negative triangle.
- `--test-only` zero/negative index — `f 0 1 2` and `f -4 1 2` are rejected
  instead of aliasing vertex 0. Four-corner zero/out-of-range faces fall back
  to the fan and are rejected before any position sampling; empty
  `o`/`g`/`usemtl`/`mtllib` payloads do not scan past the line.
- `--test-only` raw shape/tuple — no-triangulate six-gon gives
  `faces=1 corners=6 shapeLength=1`; the C-shape triangles reject repeated
  corner positions and zero/negative areas.
- Real external asset: `GUEST: spawned ... (verts 80427, meshes 6, scale
  0.1297)`; rendered textured without an assertion or crash.
- `make gates-check` — 210 gates / 197 full-matrix.
- `make certify-check` — 10 classes, reserved ladder intact.

## Async slice (2026-11-28)

- `external/raylib/src/external/tinyobj_loader_c.h`: `TINYOBJ_FLAG_NO_MTL`
  skips the material-file load for geometry-only callers.
- `src/wrappers/model.c`: the async worker passes
  `TINYOBJ_FLAG_TRIANGULATE | TINYOBJ_FLAG_NO_MTL` and resolves guest roots
  before opening the OBJ.
- `src/renderer/gfx/model.c`: the async threshold uses the resolved
  override/guest file size, and a terminal finish with no meshes clears
  `loadAsap` instead of requeueing.
- `scripts/obj_async_check.py`: 5.3 MB padded guest OBJ, valid and invalid
  index arms; `test_obj_async_contract.py` pins the source contract.
- `external/raylib/src/external/tinyobj_loader_c.h`: bounded `newmtl` copy via
  `tinyobj_mtl_dup_field`, checked material growth, checked `my_strdup` and
  `dynamic_fgets` reallocation, and transactional `mtl_oom` cleanup.
- `scripts/obj_ngon_check.py`: 5000-char sidecar `newmtl` arm; the sync load
  still publishes 3 vertices / 1 mesh.
- `src/wrappers/model.c`: `gX_Model_ObjCountsValid` bounds triangle-soup
  counts and upload products; the async start returns success/failure and
  resets a rejected slot.
- `external/raylib/src/rmodels.c`: `OBJCountsFitUpload` validates every sync
  mesh count before buffer allocation.
- `scripts/obj_async_check.py`: forced-admission arm proves sync fallback and
  no stale pending state.
- `external/raylib/src/external/tinyobj_loader_c.h`: checked transactional
  hash-table create/grow, `hash_table_set` failure propagation and
  `GX_T_MTL_HASH_CAPACITY` growth witness.
- Concave triangulation: `parseLine` retains the raw ring (`num_f_raw`);
  the attribute pass resolves it and calls `tinyobj_earclip_face`, with a
  convex/degenerate fan fallback.
- `fixIndex(0)` now returns the invalid sentinel; the zero/negative index
  arms reject before any geometry is published.
- Async material parity: the worker resolves `mtllib` against the resolved
  OBJ path, parses it with an absolute path and rewrites the geometry parse's
  library path; material IDs split triangles into one mesh/material with
  diffuse color/texture and mipmaps.
- `gX_Model_ObjRawProbe`: no-triangulate shape/corner/emitted-range contract;
  exact nondegenerate tuple checks on the C-shape.
- `src/renderer/gfx/model.c`: `gX_RendererGFX_Model_FileSize` exposes the
  resolved override/guest size; `autoScale` normalizes a deferred guest model
  from its AABB after either sync or async load.
- `src/renderer/gfx/scene.c`: a guest OBJ above the 5 MB threshold skips the
  synchronous probe and spawns with `autoScale`, so large foreign content no
  longer blocks the main thread twice.
- `external/raylib/src/rmodels.c`: every sync OBJ base/mesh allocation goes
  through `OBJLoadAlloc`; allocation-failure injection and `OBJLoadDiscardModel`
  unwind partial meshes, arrays, parser state and CWD. `ProcessMaterialsOBJ`
  returns failure and cleans maps when a material map allocation is missing;
  `LoadMaterialDefault` returns an empty material on OOM.
- `external/raylib/src/external/tinyobj_loader_c.h`: every post-parse
  allocation is checked; `obj_oom` unwinds commands, attributes, shapes,
  materials and hash state, and `tinyobj_attrib_free` is idempotent so the
  parser and caller can both unwind.
- `scripts/tinyobj_alloc_probe.c`: custom Malloc/Calloc/Realloc shims fault
  each of the fixture's 32 parser allocations (27 malloc, 1 calloc,
  4 realloc); every run either completes with the expected
  vertex/face/shape/material counts or returns OOM with empty outputs, and a
  live-allocation counter requires zero leaks. Six optional shape-name/earclip
  misses complete normally. The control requires the final MTL line without a
  newline to set the blue diffuse and the preamble map string to be freed.
- `src/common/types/3d.h`, `src/wrappers/model.c`: owned OBJ texture IDs on
  `gX_Model`; sync load collects non-default material textures and async
  single/split loads transfer their diffuse textures. `gX_Model_Unload`
  releases the list once.
- `src/renderer/gfx/model.c`: `gfx_model_prepare_meshes` is shared by sync and
  async loads; async completion regenerates missing UVs/normals/tangents and
  refreshes the normal VBO.
- `src/wrappers/model.c`: async material records carry specular, emission,
  shininess and diffuse/specular/bump/displacement paths; the async apply path
  fills the same raylib map slots as `ProcessMaterialsOBJ` and owns each
  loaded texture. Unassigned triangle runs resolve to the following material
  (or zero) before splitting. Zero-mesh backend results are unloaded before
  guest fallback/failure.
- `scripts/obj_ngon_check.py` / `scripts/obj_async_check.py`: material-ID,
  texture-identity, exact-scale and post-failure assertions.
- `scripts/obj_alloc_check.py` and `scripts/test_obj_alloc_contract.py`:
  inject all eight builder positions, both material positions and all 32
  parser positions, require no published geometry or leaks, and pin the
  cleanup/gate contract.
- `scripts/obj_ngon_check.py` and `scripts/obj_async_check.py`: textured sync
  and async ownership/unload traces, plus a deterministic model-removal arm.

## Post-fix audit (GPT-6.2 Sol xhigh, 2026-11-28)

**Fixed in this slice:** ear clipping validates every resolved position index
before sampling (bad rings fall back to the fan and are rejected by the
loader); empty `o`/`g`/`usemtl`/`mtllib` payloads no longer underflow the name
span; MTL hash probing is linear so collision exhaustion cannot spin; the
sync `LoadModel`/`LoadModelFromMesh` fallbacks, OBJ/default material maps,
raylib/RHI VBO-handle tables and smooth-normal buffers fail closed on OOM; and
async MTL parse/rewrite and split-allocation failures are terminal instead of
silently changing the imported model. A single used material now sources its
diffuse color/texture even when it is not MTL entry zero, and unload clears the
native model before a second unload/reload. Async loads now use unique request
handles: unload/remove cancels the exact request, the worker reclaims an
abandoned result, and a later start reaps completed cancelled slots instead of
exhausting the four-slot queue. The MTL reader now returns a final record
without a trailing newline, distinguishes EOF from read error, and frees
preamble map strings before the first `newmtl`; parser line/command/attribute
products are bounded before allocation; sync uploads are bounded by signed
`INT_MAX` bytes and async uploads by `gX_U32` bytes; worker paths are
canonicalized and truncation is rejected; `GetWorkingDirectory` may be null;
and a failed `LoadFileText` shrink keeps the original buffer. OBJ/MTL
textures are tracked as model-owned IDs: sync loads collect every non-default
material texture, async single/split material passes transfer ownership, and
model unload releases the list exactly once. The small guest probe therefore
releases the textures it loaded for scale measurement. Async meshes now run
the same missing-UV, normal-smoothing and tangent preparation as the sync
loader, followed by a normal VBO refresh.

Async material application now carries the sync MTL map set: albedo, the
raylib specular/metalness slot, normal/bump with shininess, emission and
height/displacement textures. Unassigned face runs join the following material
run (or material zero at the end), matching the sync loader's mesh merge.

**No open audit finding.** The gates now assert sync multi-MTL mesh materials
`(3,1,0)/(3,1,1)`, async split rows, non-default texture identities, exact
async scales `1.2/0.4`, and the terminal failure states. A zero-mesh backend
result is unloaded before guest fallback or failure, so fallback material maps
cannot leak.

## Second post-fix audit (GPT-6.2 Sol xhigh, 2026-11-28)

The final read-only pass over `7e0f606` found no P0 but five P1 and five P2
follow-ups. All are fixed in this slice:

- **Async completion ownership:** `AsyncLoadFinish` moves the completed
  payload out of the shared slot under the queue mutex before uploading, so a
  cancel or a new request cannot reclaim it mid-finish. Cancelled or failed
  requests release the slot through one cleanup path.
- **Async and sync OOM cleanup:** split material-map allocation is checked;
  failed splits unload uploaded meshes, material maps, owned textures and
  arrays through `gX_Model_Unload`. A single-mesh `LoadModelFromMesh` failure
  deletes the already-uploaded VAO/VBOs. Sync material construction allocates
  every map array before loading any texture, so a later failure cannot strand
  earlier VRAM textures. The diffuse map falls back to the MTL color when the
  texture load fails, in both loaders.
- **Count and file-size admission:** tinyobj checks vertex/normal/UV/face
  additions against `UINT_MAX` before incrementing, and `LoadFileText` checks
  `ftell()` before narrowing or adding one.
- **Renderer teardown:** `gX_RendererGFX_Unload` uses the request-aware
  `Model_RemoveAll` path, so pending async handles are cancelled before the
  model heap is destroyed.
- **Mesh-run parity:** the parser records the sync loader's ordered mesh runs
  (object boundaries and material changes) and the async builder copies those
  runs instead of globally bucketing by material. An unassigned face still
  joins the following material at the start of a run, matching `LoadOBJ`.
- **Attribute presence:** missing OBJ normals/UVs are `NULL` or NaN sentinels,
  never a zero-filled UV array or a uniform normal that looks authored.
  Preparation regenerates only missing vertices, keeps authored uniform
  normals, still builds normals on meshes above the tangent cutoff (only
  tangents are skipped), and refreshes/creates the GPU normal, tangent and UV
  buffers.
- **MTL parity:** async selects the last `mtllib`, resolves relative map paths
  from the OBJ directory exactly like the sync CWD loader, rejects truncated
  resolved paths, and uses the same diffuse fallback.
- **Case and index handling:** one case-insensitive `gX_Model_PathIsObj`
  covers `.obj`, `.Obj` and mixed case for ownership and async admission.
  Explicit zero, out-of-range positive and out-of-range negative optional
  indices are rejected; omitted optional indices stay absent in both loaders.

The gates now cover distinct maps and slot sources, sync/async boundary-run
parity, a relative map beside the OBJ with a decoy first `mtllib`, a material
OOM after a texture is owned, preserved authored uniform normals, missing-UV
generation, and Finish/cancel ownership.

Verification:

- `make obj-ngon-check` — `OBJ_NGON_CHECK: PASS verts=147 meshes=2
  mesh0=(12, 4) mesh1=(135, 45) ... texture_owner=4 map_parity=4
  uniform_normal=1 uvgen=1 mesh_materials=0,1`.
- `make obj-async-check` — `OBJ_ASYNC_CHECK: PASS ... material_parity=4
  prefix_parity=1 boundary_parity=1 relative_map=1 uniform_normal=1 uvgen=1
  material_fail=1 queue_fallback=1`.
- `make obj-alloc-check` — `OBJ_ALLOC_CHECK: PASS calls=8 faults=8 overrun=1
  material_faults=2 tinyobj_calls=32`.
- `./build/gX_build --test-only` — `MODEL OBJ parse tests: all passed`,
  `MODEL async ownership tests: all passed`, `TEST_ONLY: 0 errors`.

## Third audit close-out (GPT-6.2 Sol xhigh, 2026-11-28)

A focused audit of `e6752f3` found three P1 and four P2 follow-ups. All are
fixed:

- **UV fallback initialization:** a UV-less mesh now generates every UV pair
  instead of testing uninitialized `malloc` memory; authored pairs are still
  preserved on partially UV-less meshes.
- **Indexed normal generation:** normal generation reads the declared 16-bit
  mesh index format (gX never stores 32-bit indices), so the removed
  large-mesh cutoff cannot overread a GLB index buffer; the position weld
  grows its bucket table with vertex count.
- **Worker logging:** an overlong map path is carried in the request and
  emitted on the main thread during `AsyncLoadFinish`, not logged from the
  parser worker.
- **Normal-array ownership:** an all-NaN normal array is released after a
  successful replacement; the mixed case keeps authored normals and frees
  only the temporary accumulator.
- **Zero/one-material parity:** async dispatches on the recorded mesh-run
  count, not the material count, so object boundaries split even without an
  MTL; the material trace is guarded when no table exists.
- **Draw-ready loaders:** `gX_Model_Load` and `gX_Model_AsyncLoadFinish` call
  `gX_Model_PrepareAttributes` before returning, so public callers receive
  finite UV/normal arrays even without the GFX preparation pass. The GFX path
  reuses the saved generated-normal count for its `MODEL_PREP` witness.
- **Index conversion and paths:** token conversion saturates to the BAD
  sentinel, an explicit `INT_MIN` token is rejected and cannot alias the
  omission sentinel, and sidecar paths recognize both Windows separators and
  drive/UNC absolute forms.

The gate adds a zero-material object-boundary arm, the native tests cover
finite public finalization plus authored-entry preservation, and the texture
parity trace now records the source actually passed to each loaded map slot so
a swapped slot cannot pass on declared paths alone.

Verification:

- `OBJ_NGON_CHECK: PASS ... texture_owner=4 map_parity=4 uniform_normal=1
  uvgen=1 mesh_materials=0,1`.
- `OBJ_ASYNC_CHECK: PASS ... boundary_parity=1 nomtl_parity=1
  relative_map=1 uniform_normal=1 uvgen=1 material_fail=1`.
- `OBJ_ALLOC_CHECK: PASS calls=8 faults=8 overrun=1 material_faults=2
  tinyobj_calls=32`.
- `TEST_ONLY: 0 errors`.

The verification pass then hardened the fixes themselves: the weld uses
unsigned hash arithmetic, finite-guarded clamped quantization and a bounded
64-probe scan;
generated UV/normal math uses double intermediates and finite-only checks;
allocation failures are reported and finite fallbacks are kept; the generated
normal counter accumulates across passes; tinyobj no longer writes MTL
diagnostics from the worker; Windows drive-relative/root-relative paths are
classified explicitly; async map assignment and its trace share one slot
enum; and the native finalization test uses optional indices and `isfinite`.
`OBJ_NGON_CHECK`, `OBJ_ASYNC_CHECK` and `OBJ_ALLOC_CHECK` remain green.

## Scope

No new importer dependency, no renderer/default/preset change, no foreign
asset committed. All OBJ-01..10 rows and all post-fix audit follow-ups are
closed. Full `make check` with the pinned proofs checkout PASS at `9aa9f74`
(60 proof modules, 1,423 declarations; Lean payload 4,191,855 B / BSS
2,702,240 B).
