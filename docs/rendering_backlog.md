# Rendering backlog

Proposed rendering work. Items are exploratory until they have a deterministic
fixture, an opt-in switch, and a dedicated validation target. Production GL33
defaults remain unchanged during investigation.

## Priority order

### Experimental GFX/raymarch visibility

The opt-in `GX_GFX_RAYMARCH_DEPTH=1` prototype compares primary SDF view-axis
depth with current HDR raster depth, after GFX effects. It uses the same external
perspective camera at full output resolution. The focused
`make gfx-raymarch-depth-check` retains analytic overlap metrics, captures,
logs and replays; see [Raymarch](raymarch.md) for limitations.

Mode `2` now prototypes HDR color plus projected depth after MSAA resolve,
before water and effect inputs. The shared-depth gate adds native float readback
and a depth-only DOF consumer/control probe. This is not full deferred integration:
SDF primary world normals now join the existing opt-in SSR normal buffer, and
explicit object roughness rides HDR alpha. Full material buffers and motion
vectors are absent; SSR quality and temporal effects are not certified.
Shared material buffers, transparent ordering, secondary
ray raster sampling and cross-renderer shadows remain separate future phases.

### P0 — Performance benchmark system

Build the measurement foundation before adding expensive visual paths.

- Default baseline: **1024×768 at 60 FPS**.
- Fixed timestep, camera, scene seed, and warm-up interval.
- Capture CPU frame time, GPU frame time when available, percentile frame
  times, pass timings, resolution, backend/context, and enabled feature flags.
- Provide repeatable baseline and feature-comparison reports, not only a single
  average FPS number.
- Keep benchmark runs separate from correctness gates until variance and driver
  coverage are understood.

Suggested targets: `make gfx-benchmark` for a report and
`make gfx-benchmark-check` for bounded regression checks.

Initial foundation: `scripts/gfx_benchmark.py` runs the default
`--showcase-minimal` scene at 1024×768 with a fixed 1/60 timestep and seed
424242, discards a warm-up window, records CPU frame timings from the main loop,
and combines them with the existing `--gfx-profile` GPU pass CSV. It runs three
repeats by default and reports production-default, isolated-control, SSR, SSAO,
bloom, and TAA rows. Feature rows use the feature-matrix all-off contract so
their p95 deltas are attributable to one opt-in path. Use `--rows` to select
additional rows such as `motionblur`, and `make gfx-benchmark-release` to run
the same suite against the Release binary. The check target validates both
streams and their row counts; host-specific performance thresholds remain
deferred from portable CI. The checked-in GTX 1060-class reference can be
run explicitly with `make gfx-benchmark-reference-check`; its p95 budgets are
host-pinned and are not part of the default admission gate.

<!-- //ai: native timing repair preserves source-frame ownership rather than replaying cached timer values. -->
The GFX CSV now retains `frame,draw,readback_frame` followed by interval times.
`ssr_ms` covers the actual SSR draw, `ssr_inputs_ms` covers its preparation;
`pre_ssr_ms`, `pre_bloom_ms` and `post_ms` expose the remaining ordered regions.
`opaque_ms` retains its coarse scene-setup-through-water region. A per-renderer
16-slot timestamp ring publishes only complete matched sets without flush/finish;
overflow or incomplete shutdown tails remain missing and are logged. Renderer
unload owns query/file cleanup. Profiling resources are allocated only for an
explicit `--gfx-profile` request; graphics quality and pass execution order do
not change. Same-frame viewport draws have distinct `draw` IDs.

Benchmark schema 3 selects CPU/GPU frames `warmup+1 .. warmup+frames`, adds 16
unmeasured simulation frames to drain asynchronous results, and rejects legacy
CSV identity, duplicates, missing source frames and invalid timings. Its
single-draw workload contract rejects multiple draws for a measured frame rather
than silently aggregating viewport tiles. Old pinned reports remain historical;
this repair does not automatically adopt new host performance references or
certify default-scene image identity.

Raymarch profiling: `--raymarch-profile[=path.csv]` writes the module's own
GPU timers per frame (`frame,draw_ms,total_ms,render_scale`) and
`GX_GFX_RAYMARCH_RENDERSCALE=<0.1..1.0>` pins the module render scale headlessly
(the same knob the preset exposes). `scripts/raymarch_benchmark.py`
(`make raymarch-benchmark`) combines that CSV with the engine CPU frame CSV
across quality rows (render scale 0.25 → 1.00) and one-feature-off rows
(terrain/water/objects/fog/grid), three repeats, p50/p95, and writes JSON +
markdown reports. `make raymarch-benchmark-check` validates row/sample
completeness, positive timings, and the resolution-scaling trend (0.25 → 1.00
must grow ≥ 2x); host-specific thresholds stay out of the admission gate. On
an earlier tracing build the default row was ~1.06 ms GPU (terrain ≈ 76% of it,
objects ≈ 40%, water ≈ flat).

The benchmark's aggregate p50/p95 now pool all post-warmup frame samples across
repeats (450 samples with the default 150 frames × 3), not percentiles of three
repeat medians. Each repeat still records its own statistics; artifacts validate
the aggregate sample counts. Older reports' aggregate p95 should not be read as
frame-tail latency.

<!-- [ai: idea=GX-I349] profiler-led cluster grid build measurement. -->
### Measured optimization: Forward+ cluster grid build (2026-12-29)

Profiler and Callgrind runs on the Debug `./build/gX_build --gfx
--screenWidth 1024 --screenHeight 768` with `GX_FIXED_DT=0.0166666667`,
`GX_BENCHMARK_UNCAPPED=1`, `GX_AUDIT_WINDOW=hidden` and
`GX_NO_SETTINGS_SAVE=1` found two full 512 KiB cluster-grid clears per frame
plus two-bank tile writes in `Cluster_BuildCpuGrid`. The slice clears only the
active `tilesX*tilesY` compact span (24 KiB at 1024×768), removes the duplicate
preclear, and ORs each light into its single RG32UI bank over compact rows.
Same-configuration Callgrind `180-minus-60-frame` delta
(`--collect-atstart=no --toggle-collect=gX_Loop`): 8,939,227 -> 7,417,574
Ir/frame (-17.0%), memset 1,076,675 -> 52,689 (-95.1%), and
`Cluster_BuildCpuGrid` plus `Cluster_OrTileRect` 641,211 -> 139,695 (-78.2%).
Timing recipe: 600-frame CPU CSV runs discard the first 60 frames and report
the median of five run medians; `GX_BENCH=1` uses the frame-360 cumulative
average over five runs; `pass:clusters` p50/p95 uses the 32-frame rolling
window sampled at frames 100/200/300 in three 320-frame runs (nine snapshots).
Grid-build median was 93.5 -> 39.9 us/frame, `pass:clusters` p50/p95 medians
were 0.10/0.13 -> 0.03/0.04 ms, and the whole-frame CPU CSV median stayed within
host noise (2.044 -> 2.008 ms median-of-five). Before/after showcase and
cluster-light fixture captures were pixel-identical; the headless active-span
and slot-bank probes live in `scripts/test_light_bounds_contract.py`. No
default, preset or quality policy changed.

<!-- [ai: idea=GX-I349] profiler-led background oscillator shortcut measurement. -->
### Measured optimization: zero-amplitude background oscillators (2026-12-29)

Callgrind on the same Debug `--title` 1024x768 recipe found ~5,900 `sinf`
calls/frame from background parameter updates; the TITLE preset animates only
`transform.translate.velocity`, so every oscillator amplitude is zero while
all scalar/vector/SSE update loops still evaluated trig. The slice skips
`sinf` for zero-amplitude finite lanes in `gX_RenBG_ParamScalar/V2/V3_Update`
and uses an SSE all-zero-row fast path in `gX_RenBG_ParamV4_Update`; non-finite
frequency/phase/time arguments still evaluate so NaN propagation stays
unchanged. Finite zero-amplitude lanes canonicalize their result to `+0.0f`.
Same-configuration Callgrind `180-minus-60-frame` delta
(`--collect-atstart=no --toggle-collect=gX_Loop`): 4,828,340 -> 4,574,958
Ir/frame (-5.25%), with `sinf` work 263,956 -> 1,204 Ir/frame (-99.5%).
Timing recipe: nine snapshots from three 320-frame `GX_PROFILE_DUMP=100` runs
at frames 100/200/300 (32-frame rolling window) gave
`module:background:update` p50/p95 0.08/0.09 -> 0.05/0.07 ms and
`renderer:background` p50 0.12 -> 0.10 ms; five 600-frame CPU CSV runs
discarding frame 1-60 gave median-of-five medians 1.1827 -> 1.1355 ms (host
noise remains; deterministic counters are the primary evidence). Before/after
title, background and palette-mode-7 captures were pixel-identical (max delta
0.0). Headless zero/mixed/negative-time/NaN/overflow coverage lives in
`src/renderer/background/tests.c`; the shortcut contract lives in
`scripts/test_param_json_contract.py`. No default, preset or quality policy
changed.

<!-- [ai: idea=GX-I349] profiler-led model draw env-hook cache measurement. -->
### Measured optimization: model draw diagnostic environment caches (2026-12-30)

Callgrind on the same Debug `--gfx` 1024x768 recipe, run with a shared warm
`GX_SHADER_CACHE_DIR` so one-time driver shader compilation cancels from the
180-minus-60 frame subtraction, found `getenv`, `strncmp`, `strcmp` and
`strlen` work concentrated in per-model draw diagnostics. `model.c` now
snapshots the hot launch-time hooks once into a small compact cache: boolean
and clamped numeric values for oracle, planar, curved, probe, dynamic-origin,
reflection, material-uniform, skin and instanced trace flags; material debug
activation still requires exact `baseColorMap` while its resource/name/index
strings stay live on the enabled diagnostic branch; the six zero-VAO frame
hooks pre-parse into active/range/start/end records. No environment pointers
are retained, and dev-only fields, reads, parser and matcher are guarded by
`GX_LEAN_RELEASE`. Same-configuration Callgrind `180-minus-60-frame` delta
(`--collect-atstart=no --toggle-collect=gX_Loop`): 7,428,527 -> 7,127,442
Ir/frame (-4.05%, -301,085 Ir/frame); `getenv` self 557,869 -> 354,964
(-36.4%), `__strncmp_avx2` 247,744 -> 165,657 (-33.1%), `__strcmp_avx2`
69,255 -> 63,516 and `__strlen_avx2` 13,160 -> 9,652. Nine rolling snapshots
from three 320-frame `GX_PROFILE_DUMP=100` runs gave `gfx:opaque_pass`
p50/p95 0.70/0.94 -> 0.66/0.77 ms and `gfx:sky_and_opaque` 0.71/0.95 ->
0.67/0.77 ms; `section:draw` p50 1.76 -> 1.73 ms. Five interleaved 600-frame
CPU CSV runs (frame 61-600 median, median of five) were 2.0082 -> 1.9896 ms
(host noise remains; deterministic counters are the primary evidence).
Before/after `--gfx` and `--showcase --seed 1` 1024x768 frame-60 captures were
pixel-identical (max delta 0.0). The compiled default/populated/edge/reuse and
frame-matcher probe lives in `scripts/test_lighting_model_contract.py`;
`scripts/test_detail_maps.py` pins the cached instancing trace hook. No
default, preset or quality policy changed.

<!-- [ai: idea=GX-I349] profiler-led cubemap cache signature hashing measurement. -->
### Measured optimization: cubemap cache signature hashing (2026-12-30)

Callgrind on the same Debug `--gfx` 1024x768 recipe with a shared warm shader
cache found ~351k Ir/frame in the dynamic-cubemap cache key helpers:
`gfx_cube_hash_bytes` 236k, `gfx_cube_hash_u32` 86k and `gfx_cube_hash_u64`
26k. `draw.c` now mixes scalar values directly with a 64-bit FNV-style
multiply and fold, hashes byte blocks in 32-byte unrolled words (with the
per-word high-to-low fold restored after review caught a paired bit-63
cancellation), and hashes model parameters as fixed prefix/suffix ranges plus
only active `materialOverrides[0..materialOverrideCount)` entries (capacity
clamped), skipping unused override slots that no renderer or loader path
reads. Same-configuration Callgrind `180-minus-60-frame` delta
(`--collect-atstart=no --toggle-collect=gX_Loop`): 7,131,320 -> 6,895,558
Ir/frame (-3.31%, -235,763 Ir/frame); `gfx_cube_hash_bytes` 236,099 ->
88,596 (-62.5%), `gfx_cube_hash_u32` 86,407 -> 19,632 (-77.3%) and
`gfx_cube_hash_u64` 25,545 -> 3,120 (-87.8%). Nine rolling snapshots from
three 320-frame `GX_PROFILE_DUMP=100` runs gave `gfx:cubemap` p50/p95
0.12/0.14 -> 0.06/0.06 ms and `gfx:reflections` 0.13/0.15 -> 0.06/0.07 ms;
`module:gfx:draw` p50 1.21 -> 1.13 ms. Five interleaved 600-frame CPU CSV runs
(frame 61-600 median, median of five) were 1.9792 -> 1.9818 ms (host noise;
deterministic counters and local zone timings are the evidence). Before/after
`--gfx` and `--showcase --seed 1` 1024x768 frame-60 captures were
pixel-identical (max delta 0.0). The dynamic-cube cache audit still proves
reuse, cookie-reload invalidation, diagnostic bypass and rejection recovery;
native hash sensitivity and bounded-override coverage live in
`scripts/test_reflection_capture_reset_contract.py`. No default, preset,
schema or quality policy changed.

<!-- [ai: idea=GX-I349] profiler-led hot GFX env-hook cache measurement. -->
### Measured optimization: hot GFX diagnostic env caches (2026-12-30)

Callgrind on the same Debug `--gfx` 1024x768 recipe with a shared warm shader
cache left ~595k Ir/frame in `getenv`, `strncmp`, `strcmp` and `strlen`, with
repeated per-frame hook scans/parsing in cubemap cache eligibility, view-effect
shake configuration, feature/raymarch flags and cluster tracing. `draw.c`
caches the cubemap reuse opt-out and diagnostic/oracle hook-presence scan once
per process in `gfx_cube_cache_allowed` (the live star-twinkle check remains
outside the cache); `view_effect.c` caches parsed time/shake fields and the
trace flag in `ViewEffectEnv`; `features.c` caches raymarch, palette, plan-log
and trace flags in `FeatureEnv`; `clusters.c` caches radius/nonfinite-slot,
trace, benchmark and no-compute hooks in `ClusterEnv` with compute and Lean
guards. No environment pointers are retained and no default, preset, schema or
quality policy changed. Same-configuration Callgrind `180-minus-60-frame` delta
(`--collect-atstart=no --toggle-collect=gX_Loop`): 6,896,748 -> 6,770,584
Ir/frame (-1.83%, -126,163 Ir/frame); `getenv` 354,964 -> 273,967 (-22.8%),
`__strncmp_avx2` 158,816 -> 126,802 (-20.2%), `__strcmp_avx2` 69,407 -> 63,412
and `__strlen_avx2` 9,668 -> 8,168. Nine rolling snapshots from three
320-frame `GX_PROFILE_DUMP=100` runs showed `section:draw` p50 1.73 -> 1.74 ms
and `gfx:opaque_pass` p50/p95 0.65/0.68 -> 0.65/0.69 ms (within snapshot
granularity for this small per-frame CPU delta); five interleaved 600-frame
CPU CSV runs (frame 61-600 median, median of five) were 1.9556 -> 1.9645 ms
within host noise. Before/after `--gfx` and `--showcase --seed 1` 1024x768
frame-60 captures were pixel-identical (max delta 0.0). Native cache probes
cover cache reuse, empty/malformed values, compute/Lean guards and live sky
state in `scripts/test_view_effect_contract.py` and
`scripts/test_reflection_capture_reset_contract.py`.

<!-- [ai: idea=GX-I349] profiler-led pipeline/update/shader/terrain/bloom env cache measurement. -->
### Measured optimization: remaining hot GFX diagnostic env caches (2026-12-30)

Callgrind on the same Debug `--gfx` 1024x768 recipe with a shared warm shader
cache still showed repeated per-frame environment scans/parsing in pipeline
present/display setup, update-path hooks, shader defines/uniform upload,
contact/terrain/bloom diagnostics and the low-GPU preview lookup. The slice
caches those launch-time values once per process in compact static records:
`gfx_pipeline.c` (`PipelineEnv`: RT-view spec, contact, sky-pair/scene setup,
mip/scene-copy/reflection-source flags, present/dither/interlace/palette and
dump/display traces), `update.c` (`UpdateEnv`: console/raw/neutral/LED, CSM,
IBL/probe, water/glass and debug traces; stateful filter/bias schedules are
copied into owned strings and freed on replacement/completion), `shader.c`
(`ShaderEnv`: low-sampler/GPU-preview, shadow/SSGI/specular/contact/fog/
sampler-audit/capture flags and compute SSBO fail frame), `load.c`
(`LowGpuPreviewEnv`), `terrain.c` (`TerrainEnv`: independent float/double depth
predicates, noise and shadow-trace flags), `contact.c` (`ContactEnv`) and
`bloom.c` (`BloomEnv`: auto-exposure, tonemap op/trace, dither, display and
compose flags). Live rendered-state checks remain outside the caches, no
environment pointers are retained, and compute/Lean guards are preserved; no
default, preset, schema or quality policy changed. Same-configuration Callgrind
`180-minus-60-frame` delta (`--collect-atstart=no --toggle-collect=gX_Loop`):
6,771,467 -> 6,525,156 Ir/frame (-3.64%, -246,311 Ir/frame); `getenv`
273,795 -> 109,300 (-60.1%, -164,495), `__strncmp_avx2` 123,357 -> 48,916
(-60.3%, -74,440), `__strcmp_avx2` 69,754 -> 68,903 (-851) and
`__strlen_avx2` 8,199 -> 5,480 (-2,719). Nine rolling snapshots from three
320-frame `GX_PROFILE_DUMP=100` runs gave `gfx:opaque_pass` p50/p95 0.68/0.83
-> 0.65/0.69 ms, `module:gfx:draw` 1.24/3.94 -> 1.13/3.74 ms, `pass:present`
0.10/0.17 -> 0.09/0.11 ms and `section:update` 0.24/0.34 -> 0.19/0.21 ms
(`section:draw` p50 1.77 -> 1.77 ms, p95 4.18 -> 3.96 ms). Five interleaved
600-frame CPU CSV runs (frame 61-600 median, median of five) were 1.9954 ->
2.0041 ms within host noise. Before/after `--gfx` and `--showcase --seed 1`
1024x768 frame-60 captures were pixel-identical (max delta 0.0). Native probes
in `scripts/test_view_effect_contract.py` (11 new tests, 22 total) cover
default/init cache reuse and lookup counts, field mappings, empty/malformed/
whitespace/negative/wide numeric edges, isolated flag pairs, owned schedule
copies, pointer-free structs and compute/Lean compile variants.

<!-- [ai: idea=GX-I349] profiler-led remaining runtime diagnostic env cache measurement. -->
### Measured optimization: remaining hot runtime diagnostic env caches (2026-12-30)

Callgrind on the same Debug `--gfx` 1024x768 recipe with a shared warm shader
cache still showed per-frame environment scans in draw-target/GL/clock/oracle/
shader-reload/GLB/renderer/debug/grid/editor-input paths. This slice caches
those launch-time values once per process in compact static records with no
retained environment pointers: `drawing.c` (`DrawingEnv`: draw-target trace
and split-frame parse), `wrappers.c` (`FrameTimeEnv`: parsed `GX_FIXED_DT`
with simulation override priority), `oracle_gpu.c` (`OracleGPUEnv` admission),
`shader_compiler.c` (`ShaderReloadEnv`: owned 256-byte reload filter and
permanently unmatched overlong filters), `glb_loader.c` (`GlbLoaderEnv` under
the existing Lean guard), `draw.c` (`DrawEnv`: hot reflection/cubemap/SSR/
planar/depth/program/glass diagnostic flags, parsed `GX_PLANAR_MAX` out of
GLES builds and shared `gX_RendererGFX_GlassRecordAdmitted` implementation
also consumed by `model.c`), `renderer.c` (`RendererEnv` raymarch/postprocess
hooks), `debug.c` (`DebugEnv` watch/repeat/event/assert hooks),
`viewport_grid.c` (`ViewportGridEnv` parsed grid flag) and `editor_input.c`
(`EditorInputEnv` trace flag). Live rendered-state checks remain outside the
caches and no default, preset, schema or quality policy changed.
Same-configuration Callgrind `180-minus-60-frame` delta
(`--collect-atstart=no --toggle-collect=gX_Loop`): 6,532,470 -> 6,385,502
Ir/frame (-2.25%, -146,967 Ir/frame); `getenv` 109,300 -> 20,594 (-81.2%,
-88,706), `__strncmp_avx2` 50,858 -> 9,246 (-81.8%, -41,612),
`__strcmp_avx2` 69,813 -> 68,860 (-952) and `__strlen_avx2` 5,512 -> 3,722
(-1,790). Nine rolling snapshots from three 320-frame `GX_PROFILE_DUMP=100`
runs were flat within run-to-run noise: `section:draw` p50/p95 1.78/4.12 ->
1.76/4.20 ms, `gfx:opaque_pass` 0.64/0.86 -> 0.65/0.75 ms and
`section:update` 0.19/0.31 -> 0.20/0.25 ms. Five interleaved 600-frame CPU CSV
runs (frame 61-600 median, median of five) were 2.0151 -> 2.0253 ms within
host noise. Before/after `--gfx` and `--showcase --seed 1` 1024x768 frame-60
captures were pixel-identical (max delta 0.0). Compiled native probes in
`scripts/test_view_effect_contract.py` (14 new tests, 36 total) cover cache
reuse/lookup counts, field mappings, numeric/empty/malformed edge values,
GLES and Lean variants, shader reload boundary lengths and shared glass
ownership; `scripts/test_oracle_glass_contract.py` tracks the moved hook.

<!-- [ai: idea=GX-I349] profiler-led zone-name hash lookup measurement. -->
### Measured optimization: profiler zone-name hash lookup (2026-12-30)

Callgrind on the same Debug `--gfx` 1024x768 recipe with a shared warm shader
cache still showed `__strcmp_avx2` 68,218 Ir/frame and `gX_Profiler_Find`
self 40,837 Ir/frame from the linear scan over up to 192 profiler slot names
on every zone lookup. `profiler.c` now lazily allocates a 512-entry heap-backed
open-addressed index (slot index + 1, zero empty) with a bounded 48-byte
FNV-1a name hash while keeping slot creation order, duplicate/truncation
behavior, parent/depth resolution, recursion and rolling stats unchanged. A
cold non-creating lookup stays side-effect-free; names of 48+ bytes use the
old linear path and only disable hashing after a truncated slot is actually
created; allocation failure falls back to linear lookup, `Reset` keeps the
index, and `Shutdown` frees and re-enables it. Static growth is one pointer and
one flag (no BSS table). Same-configuration Callgrind `180-minus-60-frame`
delta (`--collect-atstart=no --toggle-collect=gX_Loop`): 6,380,540.5 ->
6,299,311.2 Ir/frame (-1.27%, -81,229.3 Ir/frame); `__strcmp_avx2` 68,217.8 ->
5,029.0 (-92.6%, -63,188.8); `gX_Profiler_Find` self 40,836.8 -> 4,915.6 plus
`gX_Profiler_NameHash` 15,579.0 and `gX_Profiler_HashReady` 849.6
(`ZoneBegin` 2,819.9 and `PhaseBegin` 969.0 unchanged). Nine rolling snapshots
from three 320-frame `GX_PROFILE_DUMP=100` runs stayed flat within
run-to-run noise (`section:draw` p50/p95 1.77/3.91 -> 1.75/3.98 ms,
`module:gfx:draw` 1.12/3.70 -> 1.10/3.78 ms, `gfx:opaque_pass` 0.65/0.69 ->
0.64/0.69 ms, `section:update` 0.18/0.21 -> 0.18/0.23 ms). Five 600-frame CPU
CSV runs (frame 61-600 median, median of five) were 1.9403 -> 1.9748 ms within
host noise. Before/after `--gfx` and `--showcase --seed 1` 1024x768 frame-60
captures were pixel-identical (max delta 0.0). The native probe in
`scripts/test_profiler_hierarchy.py` (10 tests total, compiled in default and
Lean modes) covers 192-slot lookup comparison bounds, bucket-511 wraparound
collisions, parent/depth, duplicate/truncated 47/48-byte names, cold
non-creating lookup without allocation, overlong no-create and capacity-full
no-disable behavior, allocation-failure fallback, and Shutdown free/re-enable
with repeated calls. No default, preset, schema or quality policy changed.

<!-- [ai: idea=GX-I349] profiler-led full-coverage cluster mask batching measurement. -->
### Measured optimization: full-coverage cluster light masks (2026-12-30)

Callgrind on the same Debug `--gfx` 1024x768 recipe with a shared warm shader
cache still showed `Cluster_OrTileRect` at 138,419 Ir/frame (2.2% of the
frame). All 716 cluster light calls in the profile were full-screen
`coverage == 2` lights, so each light walked all 3,072 active tiles and ORed
the same bit across the grid. `clusters.c` now accumulates full-coverage bits
into low/high bank masks and applies them once over the compact active span
with `Cluster_ApplyAllTiles`; partial lights defer `Cluster_ClearActiveGrid`
until the first partial rect, and a full-coverage-only frame writes both bank
words directly instead of clearing first. Active-span guards, slot 0-63
bank mapping, out-of-range slot rejection, partial-rect OR order, zero-light
clearing, tail preservation and compute-CPU parity are unchanged. Same-
configuration Callgrind `180-minus-60-frame` delta
(`--collect-atstart=no --toggle-collect=gX_Loop`): 6,303,243.3 -> 6,168,461.5
Ir/frame (-2.14%, -134,781.8 Ir/frame); `Cluster_OrTileRect` 138,418.7 -> 0
(no full-grid calls in this profile), new `Cluster_ApplyAllTiles` 36,699.0,
`__memset_avx2_unaligned_erms` 202,780.8 -> 178,322.2 (-24,458.6) and
`Cluster_ClearActiveGrid` self 29.8 -> 0. Nine rolling snapshots from three
320-frame `GX_PROFILE_DUMP=100` runs gave `pass:clusters` p50/p95 0.030/0.040
-> 0.010/0.020 ms; `module:gfx:draw` p50 1.14 -> 1.11 ms and other zones
stayed within run-to-run noise. Five 600-frame CPU CSV runs (frame 61-600
median, median of five) were 1.9733 -> 1.9846 ms within host noise.
Before/after `--gfx` and `--showcase --seed 1` 1024x768 frame-60 captures were
pixel-identical (max delta 0.0). `scripts/test_light_bounds_contract.py`
(13 tests) now extracts and compiles the production builder with deterministic
coverage stubs in default, `GX_COMPUTE` and `GX_COMPUTE`+Lean variants,
comparing against the original clear-plus-rectangle reference across
zero/partial/full/mixed/reused-grid/tail cases; a native probe also covers
all `Cluster_ApplyAllTiles` replace/OR bank branches and guards. No default,
preset, schema or quality policy changed.

<!-- [ai: idea=GX-I349] profiler-led shader program-use cache measurement. -->
### Measured optimization: shader program-use cache and trace guards (2026-12-30)

Callgrind on the same Debug `--gfx` 1024x768 recipe with a shared warm shader
cache found `gX_RHI_Shader_Use` inclusive 2,938,514 Ir/frame (~48% of the
6.17M frame): 1,384 uniform uploads/frame issued `glUseProgram` every time at
~1.9k driver Ir/call even when the same program was already active.
`gl_draw.c::gX_RHI_Shader_Use` now reads live `GL_CURRENT_PROGRAM` before
skipping a repeated bind when validation is disabled, preserving transition
and switch-count semantics, unconditional binds in validation-enabled threads,
RHI `UseProgram` call-trace events, and recovery after raylib batch or direct
GL `glUseProgram` changes; `docs/rhi_root_contract.md` and `rhi.h` document
the engine-managed linked-program/no-transform-feedback lifecycle limit. Hot
uniform wrappers gate `Unitrace_Up` on cached init/on state, and
`gX_Shader_SetValue` skips `gX_UniformTrace_Check` once the lazy
`GX_UNIFORM_TRACE` probe resolves disabled, preserving enabled logging,
mismatch reporting and Shutdown reinitialization. Same-configuration
Callgrind `180-minus-60-frame` delta (`--collect-atstart=no
--toggle-collect=gX_Loop`): 6,175,974.7 -> 3,568,891.1 Ir/frame (-42.21%,
-2,607,083.6 Ir/frame); `gX_RHI_Shader_Use` inclusive 2,938,514 ->
408,309.7 Ir/frame; `gX_UniformTrace_Check` self 32,272.0 -> 0.0;
`Unitrace_Up` self 31,794.2 -> 0.0 and `Unitrace_Check` 16,168.2 -> 250.0;
`gX_Shader_SetValue` 85,377.7 -> 75,630.0. Nine rolling snapshots from three
320-frame `GX_PROFILE_DUMP=100` runs gave `gfx:opaque_pass` p50/p95
0.680/0.870 -> 0.250/0.300 ms, `module:gfx:draw` 1.230/4.120 -> 0.680/3.990
ms, `section:update` 0.220/0.360 -> 0.140/0.190 ms and `pass:present`
0.100/0.190 -> 0.090/0.120 ms (`section:draw` 1.780/4.480 -> 1.810/4.200
ms). Five 600-frame CPU CSV runs (frame 61-600 median, median of five) were
2.0052 -> 1.9725 ms (slight improvement, host noise; profiler zones and
Callgrind are the primary evidence). Before/after `--gfx` and
`--showcase --seed 1` 1024x768 frame-60 captures were pixel-identical (max
delta 0.0). `scripts/test_rhi_boundary_contract.py` grows to 38 tests with
compiled live-program/validation/trace probes plus production uniform-trace
and unitrace guard probes; `rhi_gl33` fixture adds live bind/skip, external
desync recovery, zero-bind, actual `ResetAllCounters` with an active program
and exact trace event IDs, and `scripts/rhi_gl33_check.py` requires the
witness. `uniform_trace_check.py` PASS and a `GX_UNITRACE=1` run emitted
21,796 up and 6,839 location lines. No default, preset, schema or quality
policy changed.

<!-- [ai: idea=GX-I349] notified program-state cache removes per-upload GL queries. -->
### Measured optimization: notified active-program cache (2026-12-30)

After slice 10, `gX_RHI_Shader_Use` inclusive was still 408,308 Ir/frame
(~11.4% of the 3.58M frame) because each repeated uniform upload queried
`glGetIntegerv(GL_CURRENT_PROGRAM)` before skipping. The raylib backend now
installs an active-program observer after window creation:
`rlEnableShader`, `rlDisableShader` and render-batch binds/unbinds route
through `rlUseProgram` and notify `gX_RHI_Shader_NotifyProgramUse`
(`patches/raylib-gx-program-observer.patch`, declared in `vendor.toml` and
`vendor.lock.json`). `gX_RHI_Shader_Use` skips a matching bind from that
notified cache without a GL query while validation is disabled; direct
validation and depth-probe binds notify after their raw `glUseProgram` calls,
and binds establish the cached state. With no observer installed, repeated
requests retain the live `GL_CURRENT_PROGRAM` query fallback; validation-enabled
binds stay unconditional; switch counts, RHI call-trace events, counter-reset
behavior and teardown invalidation are preserved. Backend unload removes the
callback and clears the cache before closing the context.

Same-configuration Debug `--gfx` 1024x768 Callgrind with shared warm shader
cache (`180-minus-60` frame delta, `--collect-atstart=no
--toggle-collect=gX_Loop`): 3,577,600.9 -> 3,285,840.3 Ir/frame (-8.16%,
-291,760.6 Ir/frame); `gX_RHI_Shader_Use` inclusive 408,308.1 -> 122,977.6
Ir/frame (-69.88%, -285,330.5), self 60,538.0 -> 65,482.0 plus
`gX_RHI_Shader_NotifyProgramUse` 1,251.0; `gX_Shader_SetValue` inclusive
606,428 -> 342,084 (-43.59%); unrelated `gX_RHI_GetIntegerv` helper unchanged.
Nine rolling snapshots from three 320-frame `GX_PROFILE_DUMP=100` runs gave
`gfx:opaque_pass` p50/p95 0.260/0.310 -> 0.240/0.340 ms with wider
module/section zones within host/snapshot noise. Five sequential 600-frame CPU
CSV medians were 2.0101 -> 2.0576 ms (host noise), while four interleaved
baseline/after 600-frame pairs were 2.0270 -> 2.0013 ms (within noise).
Before/after `--gfx` and `--showcase --seed 1` frame-60 captures were
pixel-identical (max delta 0.0). `scripts/test_rhi_boundary_contract.py` grows
to 40 tests with compiled notified-cache/state-transition/trace probes plus
source inventory checks for every direct `glUseProgram` seam and notification;
`scripts/fixtures/rhi_gl33/main.c` adds a live GL entry-point-counted observer
witness covering raylib enable/disable, a real `rlglInit` batch flush
bind/unbind, callback removal, validation-enabled binds, reset, and disable
fallback recovery. `scripts/test_vendor_health_check.py` (10 tests) covers the
fourth declared/applied raylib patch, and `rhi_gl33_check.py` requires the
observer and batch-flush witnesses. No default, preset, schema or quality
policy changed.

<!-- [ai: GX-I212 audit-fix capacity validation, labels and status tables] -->
### Advisory load-capacity suite (2026-12-16)

`scripts/gfx_capacity_benchmark.py` adds an advisory load-scaling suite because
the fixed feature rows answer "what does an effect cost?" rather than "how much
can I add before the frame budget breaks?". It builds deterministic presets from
the empty scene for four modes — `lights` (0..32 point lights around a wall),
`cubes` (per-model cube submissions, adaptive grid scale using the `cube.glb`
full ±1 width and centered singleton axes), `mirrors` (0..6 planar mirror
receivers, the engine `GFX_PLANAR_MAX` ceiling) and `highpoly` (generated GLB
grids with 12,800 triangles per model at the default grid 80, adaptive screen
layout). Mirror rows stack parallel planar planes to measure per-plane capture
cost; they are not six independently visible full-screen mirrors. Lights keep
the same lighting state at load 0 and loaded levels. It runs each level for
repeated windows and records CPU and GPU p50/p95/p99/min/max plus per-stage GPU
timings. It reads the existing `GX_BENCHMARK_CPU_CSV` and `--gfx-profile`
frame-matched streams through `scripts/gfx_benchmark.py` helpers, pools
post-warmup frames across repeats, and reports a first-crossing capacity
estimate between the last passing before failure and first failing level for
60 FPS and half-target (30 FPS) budgets. JSON and Markdown reports distinguish
statuses (`bracketed`, `capped`, `below-baseline`, `below-first-load`,
`no-pass`), show status/inequality in table cells, and list later passing
levels as recoveries without changing the first-crossing value; a nonzero
smallest tested load that fails is reported as `< load` rather than a measured
zero-load failure. `GPU-eq FPS` columns are
`1000 / GPU frame time` at p50/p95 ms, not delivered p95 FPS; capacity
thresholds and interpolation use milliseconds.

Input validation requires nonempty arrays of nonnegative exact integers,
enforces the suite limits (32 lights, 6 planar mirrors) and the highpoly grid
range 2..255 before allocation, and requires finite positive target FPS and
timeout. The measured window must start after `GX_TOOLS_CLOSE_AT=8`
(`warmup >= 8`); the engine emits a pre-window capacity audit record with frame,
effective preset path, requested/loaded model counts, light/active-light counts
and planar count, and rejects failed or partial loads while preserving a preset
path and SHA-256 per level. The default grid, levels, warmup/frames/repeats and
output root are configurable; `--quick` shortens timing and uses one repeat.
This is an advisory host report (not a deterministic pixel gate and not a
cross-driver claim); promotion to a gate requires variance/reference
calibration like `gfx_benchmark.py`. See idea ledger GX-I212 for the companion
reflection-reuse and local-light shader slices.

#### 2026-10-01 raymarch review

GTX 1060 6GB-class, GL33, 1024×768, Release, fixed timestep,
45 warmup frames + 150 measured frames × 3 repeats. No overlapping GPU probes.
Before = `049f2be`; after = CPU-side raymarch `-Os`, loader-location caching,
and preset resource cleanup. GLSL, tracing steps, and render-scale defaults are
unchanged. Each table percentile uses 450 post-warmup frame samples.

| render scale | GPU p50 before → after (ms) | GPU p95 before → after (ms) |
| --- | --- | --- |
| default (0.35) | 2.077 → 2.081 | 2.471 → 2.719 |
| 0.25 | 1.284 → 1.283 | 1.615 → 1.566 |
| 0.50 | 3.613 → 3.602 | 3.988 → 4.148 |
| 0.75 | 7.290 → 7.556 | 7.954 → 7.991 |
| 1.00 | 12.061 → 12.225 | 12.700 → 12.783 |

CPU-frame p50: default 2.189 → 2.216 ms, full resolution 12.205 → 12.350 ms.
Median default/full module cost remains close; tail changes and the 0.75-scale
drift are recorded, not treated as proof of an FPS improvement or attributed
solely to compiler flags. These are module GPU timings, not whole-scene FPS.
Terrain remains the largest cost: before-cleanup terrain-off GPU p50 0.577 ms
vs default 2.077 ms. Feature-off deltas overlap; they are not additive budgets.

Release payload shrank 15,200 bytes (3,905,947 → 3,890,747); approved headroom
increased from 629 to 15,829 bytes with unchanged caps/baseline. Reports/raw CSVs:
`/tmp/opencode/raymarch_review/{before,after}/` (session-local, not shipped).

These measurements precede the subsequent water/texture/sky repairs: enabling
water by default, actual secondary water rays, reflected clouds and terrain
detail changes GPU work. Do not treat this historical table as a benchmark of
the repaired scene; it needs a fresh isolated measurement before a performance
claim.

<!-- [ai: idea=GX-I262] advisory minimal/maximal GFX and Source-map preset performance audit. -->
### Advisory GFX performance audit (2026-12-21)

`scripts/gfx_performance_audit.py` is an advisory local harness for comparing
user-supplied map presets across `authored`, `minimal` and `maximal` GFX state
stacks. It is not part of `make check`, does not commit presets or assets, and
keeps external source paths out of `report.json`/`report.md` (raw logs stay
under the local output `raw/` directory). Source-engine maps are prepared
static GLB/GLTF dynamic previews inside user-owned GFX presets, not reflection
source maps, BSP/PVS scenes or Source visual-equivalence evidence.

Presets are passed as `--preset LABEL=PATH`; the default invocation is a
dry-run plan and `--run` authorizes sequential captures. Each run builds
scratch v2 variants under a short private scratch directory, preserving the
original preset bytes and setting an absolute `header.assetRoot` inferred with
the engine's asset-root rules. Profile overrides are a versioned state
allowlist (`gfx_perf_audit.profiles.v1`): geometry, lights, materials, content
flags and cameras are preserved; minimal disables optional shadows, cookies,
fog/volume fog, reflections/planar/SSR, SSAO/SSGI, bloom, AA, motion blur, DOF,
godrays, lens flare, diffraction, environment ambient and rim, with low quality
and no MSAA; maximal enables the compatible high-cost stack at Ultra quality
(16x AF, HIGH shaders, 4x MSAA, shadows, point/layered shadows, cookies,
distance/volume fog, environment/planar/SSR reflections, SSAO/SSGI, bloom, TAA
and FXAA, motion blur, DOF, godrays, lens flare, diffraction, environment
ambient and rim). Debug overlays/visualizers are disabled in both profiles.
PBR presets may be auto-raised to MEDIUM by the engine in minimal; the log's
quality/PBR observations are kept in the report. Prepared presets may hold
authored views in the top-level `camera` and `cameras[]` list; `--views`
defaults to every unique view and writes each selected view into the variant's
`camera`. The harness rejects missing referenced model/texture/font assets
before running and reports lightweight GLB/GLTF JSON geometry stats (models,
unique assets, meshes, triangles, vertices, materials/textures/images, UV2
coverage, KHR light definitions, static-lightmap configuration), asset hashes
and a path-free asset manifest digest.

Release captures use `--gfx --gfx-editor` with a hidden 1024x768 native window
and explicit `--virtualWidth/--virtualHeight`: the scene target resolution is
the requested resolution, up to the engine's 64..4096 clamp, and `GX_WINDOW_TRACE`
must confirm the effective virtual/render extent. The one-shot
`GX_GFX_PRESET_LOAD` hook in `gfx_preset_headless_hooks` is now kept in Lean
Release builds (+256 B payload; Debug ordering unchanged) so the same external
preset path works for the Release performance lane. The harness sets
`GX_FIXED_DT=1/simulation_fps` independently from `--budget-fps`,
`GX_BENCHMARK_UNCAPPED=1`, `GX_TOOLS_CLOSE_AT=8`, a private settings path,
private shader cache, `GX_RT_MEMORY=1` and `GX_HW_REPORT=1`, and requires
`warmup >= 8` plus the editor-close marker before the measured window. Captures
reuse `gfx_benchmark.py` frame-identity readers: 60 warmup (24 with `--quick`),
180 measured frames (40 quick), 3 repeats (1 quick), 16 unmeasured GPU drain
frames, seed 424242. Each capture validates one v2 load marker, asset root,
success load marker, matching model-load event count, editor close and render
extent; CPU, GPU and paired bottleneck (`max(cpu_ms, gpu_ms)`) streams report
p50/p95/p99/min/max plus GPU pass stages. Median FPS and 1% low are
`1000/p50` and `1000/p99` throughput equivalents of the bottleneck proxy, not
displayed/vsync FPS. `--budget-percentile` selects p50/p95/p99 (default p99 for
60 FPS with 1% low) and `--budget-stream` selects bottleneck/cpu/gpu (default
bottleneck); `--search-resolution` performs an aspect-preserving virtual
resolution binary search (default 640x360..3840x2160 step 160) seeded by
standard-resolution captures and reports `capped`, `bracketed`, `below-first`,
`nonmonotonic` or `inconclusive` without interpolating unmeasured sizes.
Reports include load log interval, per-model load times, load-frame and warmup
CPU maxima, hitches over 2x median, structural render-target allocation peak
from `RT_MEMORY` (not total VRAM), optional `/proc` RSS sampling, hardware
report fields and the standard-resolution peak-throughput row.

Display-free coverage lives in `scripts/test_gfx_performance_audit.py` (21
tests: v1/v2 variants, relative asset roots, profiles/content preservation,
views, GLB stats/manifests, log/load validation rejections, environment
isolation, FPS/budget math, binary-search statuses/invalid points, report
redaction and the Lean hook source contract) and runs in the CPU test
manifest. Typical local use:

```bash
python3 -m unittest discover -s scripts -p test_gfx_performance_audit.py
python3 scripts/gfx_performance_audit.py \
  --preset town=/path/to/user-map-preset.json \
  --profiles authored,minimal,maximal --run
```

### P1 — Dithering

Add an opt-in deterministic dither stage with selectable ordered/Bayer and
noise modes. Evaluate it before palette quantization so banding reduction can
be measured independently.

Initial implementation: the shipped interleaved-gradient-noise path remains
mode `1`; `GX_T_DITHER_MODE=0` disables it, `2` selects deterministic 4×4
Bayer, and `3` selects seeded hash noise. `GX_T_DITHER_SEED` fixes the spatial
seed, `GX_T_DITHER_STRENGTH` bounds the LSB amplitude, and
`GX_T_DITHER_ANIMATE=1` opts into frame-varying noise. Run `make dither-check`
for the fixed 1024×768 sky fixture and deterministic-repeat gate.

- Preserve linear/HDR values until the documented quantization point.
- Use a frame-stable seed for screenshot gates and an optional animated seed
  for interactive presentation.
- Compare gradient, sky, fog, and shadow fixtures with banding/error metrics.

### P1 — Limited color palettes

Add opt-in **16-color** and **256-color** output modes, preferably through a
palette/LUT quantizer after tonemapping.

Initial implementation: `GX_T_PALETTE_MODE=1` selects a fixed 16-color EGA
palette and `=2` selects deterministic RGB332 (256-color) quantization. Mode
`0` is the production default. Quantization occurs after tonemapping/gamma;
dither remains independently controlled by `GX_T_DITHER_MODE`. Run
`make palette-check` for color-count, dither-toggle, and repeatability checks.
The benchmark can measure palette cost separately with
`--rows isolated,palette16,palette256 --compare-to isolated`.
It reports non-gating overhead budgets of +2.0 ms CPU/+3.0 ms GPU p95 for
16-color and +2.0 ms CPU/+2.0 ms GPU p95 for RGB332 on the isolated row;
these remain advisory because GPU timing is host/driver-specific.

- Keep palette selection explicit and deterministic.
- Measure color error, banding, and silhouette preservation separately.
- Dithering must be independently switchable so palette quality is not hidden
  by noise.

Dependency: dithering design and the benchmark baseline.

### P1 — Normal-map experiments

Extend normal-map experiments beyond direct PBR shading while keeping the
current SSR-normal path advisory and opt-in.

- Use deterministic flat-plane, curved-object, mirrored-UV, and grazing-light
  fixtures to compare flat, geometric, tangent-space, and detail-normal paths.
- **Detail-layer slice (2026-11-18):** model `injectedDetailNormalMapID` /
  `injectedDetailHeightMapID` now mix an optional logo layer over independent
  base normal/height maps. The detail normal is blended in tangent space and
  the detail height adds to the parallax field, including detail-only use.
  `material-maps-check` pins off/normal/height/both on the brushed gX logo
  plate; static coverage is `test_detail_maps.py`. Remaining work is per-material
  assignment and reflected-hit ownership.
- Verify tangent-frame construction, handedness, UV scale/offset, mip/LOD
  stability, normal-strength limits, and energy/roughness interaction.
- Keep direct shading and screen-space consumers separate: a normal map may
  perturb local lighting without silently changing SSR until the normal-buffer
  graduation criteria are met.
- Continue `GX_SSR_NORMALS=1` and `GX_T_SSR_NORMALMAP=1` as diagnostic hooks
  only; the current non-planar SSR tradeoff remains `HOLD`.
- Add light-sweep, normal-buffer, reflection, and cost metrics with a flat-map
  fallback for missing tangents, unsupported assets, and GL33-safe operation.

Dependencies: tangent-frame validation, the checked-in deterministic material
fixtures below, and the SSR normal-buffer evidence in
`docs/reflection_pack.md`.

<!-- //ai: deterministic material fixture set and regeneration contract. -->
### P1 — Deterministic material fixtures — implemented

`resources/texture/test/` contains ten 64x64 RGBA height/normal pairs generated
by `scripts/gen_material_fixtures.py`:

- shape/orientation controls: `flat`, `ramp`, `checker`, `brick`, `steps`,
  `brushed`;
- water controls: `water_ripple`, `water_wave`;
- glass controls: `glass_smudge`, `glass_imperfection`.

The generator uses fixed coordinates, periods and sinusoids with no random
seed, model or third-party sample. Every normal is baked from the height map
with wrapped central differences; the ramp is the intentional `+X` directional
control and is not a tiling material. Water and glass heights stay centered
near `0.5` with bounded height spans and lateral normal amplitudes so they can
exercise refraction/specular breakup without structural distortion.

`make material-fixtures-check` verifies the exact 20-file manifest, dimensions
and channels, grayscale height data, canonical flat normal `128,128,255`, ramp
orientation, unit-length `+Z` normals, wrapped normal seams, tileable height
seams, water/glass bounds and byte-identical regeneration. It is a quick gate
and runs in `check-fast`.

`make water-fixture-check` exercises the generated water maps through the live
water renderer. It isolates the map with procedural normals, waves and
automatic ripples off, then requires positive scroll movement, different
ripple/wave images, a map-versus-none effect, an exact zero-strength/no-map
control and an exact repeated capture. Reference deltas are about 604k changed
pixels for scroll and 585k between the two maps.

`make glass-normal-check` injects `glass_smudge_normal.png` and
`glass_imperfection_normal.png` into the refractive sphere. Each map must change
the glass against a no-map control (about 24k pixels above a 2/255 delta), the
two maps must differ (about 2.5k pixels), and a repeated capture must be exact.
Optional BC5/BC4 sidecars remain a separate compression task; the fixture
family and its live water/glass A/Bs are covered.

<!-- //ai: cellular decorative-glass fixture and live A/B. -->
### P1 — Cellular decorative glass — implemented (texture-only)

`scripts/cellular_glass.py` generates a 128x128, 6x6 wrapped Worley set:
`decorative_glass_color.png` assigns a fixed eight-colour palette per cell with
dark lead lines and a bevel highlight, `decorative_glass_height.png` contains
the cell dome/groove and a tileable fine ripple, and
`decorative_glass_normal.png` is the wrapped central-difference bake. The
generator uses an integer hash, a fixed palette and no random seed, model or
third-party sample. The material-fixture gate now covers the 24-file set,
including palette coverage, lead fraction and tileable seams/regeneration.

`make decorative-glass-check` injects the color through the model albedo slot
and the normal through the texture heap into the existing refractive sphere.
Against no-map, color changes 6,462 px and normal 32,062 px; the combination
differs from color-only by 30,986 px and from normal-only by 4,669 px; the
repeat is exact. Shadows, point shadows, SSR, TAA, SSAO and bloom stay off.

The backlit panel is implemented as a full-0..1-UV mesh
(`resources/model/probe/stained_glass_panel.glb`, generated by
`scripts/gen_stained_glass_panel.py`). `standard.frag` adds an opt-in
`colorTransmission`/`transmissionTintStrength` path that multiplies the
refracted background by the per-pixel albedo/color map; `schema.c` exposes both
fields and the GFX material inspector has a checkbox/slider. `make
stained-glass-check` uses the color map for albedo+transmission, the normal map
for bevel/refraction breakup, a warm backlight plane and a patterned backdrop:
transmission-off-vs-on 141,070 px in the panel ROI, color 141,070 px, normal
9,862 px, both-vs-color 9,692 px, both-vs-normal 141,070 px, backlight 760,633
px, exact repeat; no GL errors. The remaining work is true lead geometry,
optional roughness/ORM, and authoring controls for cell scale and palette. The
texture-only slice was 126/126 at `150423f`; the panel+transmission matrix is
recorded in the closeout.

### P2 — Dynamic water normal-detail ripples — partial (tier 1 core)

The target use is a **shallow wading pool**: the surface should stay near-flat
while footstep/contact sources produce visible normal rings. The analytic
ripple pool in `water.c` already provides 16 moving sources with
phase/radius/amplitude fade, but `water.vert` also displaced the surface height
from those same amplitudes, so the original system could not separate “visible
normal ripple” from “surface bump.” The plane is a fixed 40x40 quad with
hardcoded ±20 edge foam, and no character/physics footstep source calls the
ripple API; the physics fluid applier has entry events but is not wired to the
visual water.

The tier 1 core now adds `rippleHeightScale` (default 1.0; 0 keeps ripple
normals but removes geometric height), a water-panel control, a small clamped
`gX_RendererWater_SpawnFootstepRipple` with weakest-slot recycling, and SSR
ray-height scale propagation. The bounded-pool slice adds `poolHalfSize`
(default 20 = the legacy 40x40 plane; the 2-unit fade extends outward), water
vertex/fragment and SSR footprint propagation, `gX_RendererWater_Contains`
bounds checks for both ripple spawn paths, and the water-panel control.
`make water-footstep-check` forces flat waves and automatic rain off, then
verifies normal-only change, height-scale delta, zero-height/nonzero-height
traces and exact repeat. `make water-pool-check` projects the plane with the
known camera and checks a bounded outside residual, exact interior invariance,
exact repeat and a rejected outside footstep. The depth-tint slice adds
`depthTintEnabled`/`depthDensity`, using the existing scene-depth capture to
keep shallow water light and move deeper water toward the deep color, with
exact density-zero/missing-depth/repeat fallbacks; `make water-depth-tint-check`
covers shallow/deep planes and the diagnostic factor ordering. The
opt-in physics-entry bridge (`GX_PHYSICS_GFX_WATER=1`/`GX_PHYSICS_WADER=1`)
configures the bounded GFX surface over the `--physics` pool and feeds fluid
surface entries into `SpawnFootstepRipple`;
`make physics-water-entry-check` verifies entries=3/ripples=3, fixed-dt
byte-identical repeat and a water-off zero control. The reusable wading source
adds `gX_RendererWater_WadeSource_*`: distance-driven stride phase, alternating
feet, bounds/recycling and a procedural audio hook; `make water-wade-check`
verifies 5 accepted steps with 2/3 alternation at 30/60/120 fps, an outside
1-accepted/1-rejected control, exact repeat, and audio-hook counts 5/0. The
third-person wader demo (`GX_PHYSICS_WADER=1`) follows a simple visible sphere
avatar over the basin with mouse yaw and pool clamping, and drives the same
source; the physics-entry gate now also requires 3 alternating steps, a present
avatar, no rejections and a byte-identical repeat. Remaining: game-side
controller polish and the optional RTT atlas. Full matrix PASS — 124/124 at `050800a`; the physics-entry gate runs in
15.9 s (wader-steps=3, avatar), the wading gate in 17.7 s (audio=5/0), the
depth-tint gate in 18.8 s, the bounded-pool gate in 13.3 s and the footstep
gate in 9.0 s. No default pipeline change beyond the opt-in fields.

### P1 — Interlacing

Prototype an opt-in display treatment with independently selectable horizontal,
vertical, and dot interlacing patterns.

Initial implementation: `GX_T_INTERLACE_MODE=1` selects horizontal lines, `=2`
selects vertical lines, and `=3` selects a checker/dot pattern. Mode `0` or an
unset variable is the production default. `GX_T_INTERLACE_STRENGTH` controls
attenuation, `GX_T_INTERLACE_PHASE` controls pattern phase, and
`GX_T_INTERLACE_ANIMATE=1` opts into frame-varying phase. Run
`make interlace-check` for cadence, phase, strength-zero, and repeatability
checks; benchmark rows are `interlace_h`, `interlace_v`, and `interlace_dot`.

- Keep the effect after tonemapping and expose `off`, `horizontal`, `vertical`,
  and `dot` modes without changing the production path.
- Measure line/dot cadence, motion stability, luminance error, and readability
  on text, gradients, and high-contrast silhouettes.
- Use a deterministic scanline fixture plus an explicit strength/phase control;
  animated phase is interactive-only until temporal artifacts are characterized.

### P1 — Console PRISM-1 output

The gX-240 console layers an opt-in PRISM-1 treatment over the 320x240 output
after the 2x SSAA resolve (or the standard 240p canvas). It is an RGB565
(5:6:5) quantizer with a fixed 4x4 Bayer threshold, horizontal scanline
attenuation and a subtle RGB phosphor triad; it does not add an NTSC composite
or chroma-bleed path. The native GUI/OSD and window upscale stay outside the
pass. Shell and pause controls toggle it independently of Soft/Sharp/SSAA, and
save states persist `video.prism`.

`scripts/console_prism_check.py` verifies the channel-level counts, scanline
cadence, triad phase, deterministic repeat, product controls, save/load,
Y2K/RAY-1/particle coverage. `GX_CONSOLE_PRISM=0/1` is the
deterministic A/B hook. Keep the effect opt-in and deterministic; do not
conflate it with the generic dither/palette/interlace experiments above.

### P2 — Console film grain (optional)

An opt-in animated monochrome grain runs in the same 320x240 console output
pass as PRISM-1 but has its own toggle, settings field and save-state bit. It
is frame-indexed at 24 Hz, so fixed captures are deterministic; setting
`GX_CONSOLE_GRAIN_ANIMATE=0` freezes the pattern. It composes with Soft/Sharp,
2x SSAA and the particle composite route and never affects the native GUI/OSD.
`GX_CONSOLE_GRAIN=0/1` is the A/B hook; `scripts/console_grain_check.py`
covers flat-field gain, fixed-frame repeat, animation, product controls,
save/load and native fallback. Film grain remains optional, not a required
PRISM-1 property.

### P2 — Interactive low-resolution path-tracing comparison (prototype)

The GFX editor now exposes optional `Raster`, `Ray preview`, and synchronized
`Side by side` modes. Raster remains the default. The late-1990s Bryce/Y2K
style target is already described in
`docs/visual_direction.md`; the path tracer should make the authored geometry,
materials, lighting, and atmosphere easier to compare, not impose a separate
post-process style.

`GX_T_ORACLE_GPU=1` remains the GL 4.3+ compute audit hook. The editor preview
uses a separate RGBA16F target (320 pixels wide at full view; proportional
height, 320×180 at 16:9) and a separate deterministic accumulation image. It
traces primary hits and misses, direct sun/point-light visibility (when the
global shadow toggle and light's cast-shadows option are enabled), and up to
two diffuse secondary rays.
The right side of `Side by side` uses the same vertical field of view as a
center-cropped raster view. Scene geometry/BVH uploads are cached by model,
transform, coarse material, and mesh-buffer signature; progressive samples
reset when the camera, scene signature, lights, exposure, or target dimensions
change. Accumulation is capped at 256 samples.

The prototype is deliberately limited to loaded opaque model meshes, per-mesh
base color and RGBA8 albedo textures (up to 32 distinct maps, each no larger
than 1024×1024), coarse per-model metalness/roughness, one sun, and up to 32
point lights. Other texture formats or larger maps fall back to the material
base color. Terrain, spotlights, emissive and non-albedo material maps,
instancing, transparent materials, deformed vertex buffers,
skybox/procedural atmosphere, fog, reflections, and raster post effects are not
traced. Primary misses use the scene clear color.
The editor reports the GL 4.3 compute/SSBO requirement;
normal GL 3.3 operation and the production default remain raster-only. When
raylib is configured for GL 3.3, `GX_GL43_CONTEXT=1` explicitly requests a
desktop GL 4.3 core context at startup; with the variable unset, raylib's
configured context request is unchanged.

Prototype gates:

- Give the ray preview its own initially 320×180 HDR target and primary-hit,
  primary-miss, direct-light visibility, and environment outputs. Trace opaque
  base-color textures and document unsupported material/effect features rather
  than silently mixing them with raster output.
- Accumulate deterministic samples progressively while the scene is static;
  reset accumulation when camera, geometry, material, or lighting changes.
- Cache triangle/BVH uploads behind scene revisions instead of rebuilding them
  each frame. Keep the raster and preview cameras, framing, exposure, and
  tonemapping matched for an honest split comparison.
- Gate availability on GL 4.3 compute/SSBO support. GL 3.3 and production
   defaults retain the existing raster path.
- Add CPU/GPU parity, convergence/reset, raster-versus-preview capture, and
  low-resolution timing checks on a GL 4.3+ device before enabling the editor
  mode by default. `GX_GL43_CONTEXT=1` created a GL 4.3 context on a
  GTX 1060-class display. Base-color texture sampling, 256-sample convergence,
  explicit reset, camera edits, model transforms, and side-by-side capture were
  verified through `GX_AI_INPUT`; the final `glCopyImageSubData` texture-array
  path was recaptured at 256/256 samples, and the button's baked label is visible
  in the ray view. At 320×212, GPU total-time medians for frames 201–359 were
  4.62 ms in raster mode and 24.51 ms while tracing (19.90 ms incremental).
  This is a machine-specific whole-frame timer comparison, not a portable
  budget.

### P2 — Reduced-resolution depth of field — implemented opt-in

Evaluate half- and quarter-resolution DOF blur/composite paths as an opt-in
performance experiment. `GX_T_DOF_RES=0` retains the full-resolution path;
`=1` selects half-resolution blur and `>=2` selects quarter-resolution blur.
Run `make dof-resolution-check` for the deterministic fixture and use the
`dof_full`, `dof_half`, and `dof_quarter` rows in `gfx_benchmark.py` for timing.

- Preserve full-resolution circle-of-confusion and depth classification where
  needed, then validate foreground/background edges with the depth-aware
  four-tap upsample.
- Compare quality against the current path for thin geometry, transparent
  surfaces, HUD/text, bokeh highlights, and camera motion.
- The fixture covers a thin foreground silhouette, a transparent panel, distant
  emissive bokeh points, and deterministic camera motion; the full-resolution
  path remains the fallback for unsupported or unstable cases.

### P2 — Snow on floor — implemented opt-in decal fixture

Prototype an opt-in snow layer for floor/terrain surfaces. `GX_T_SNOW=1`
enables six bounded floor decals; `GX_SNOW_COVERAGE`, `GX_SNOW_MELT`,
`GX_SNOW_HEIGHT`, and `GX_SNOW_SLOPE` control the deterministic fixture.
Run `make snow-check` for captures and use the `snow` benchmark row for cost.

- Start with a bounded height/decal or material-mask fixture rather than a
  scene-wide weather system.
- Cover accumulation, edge/facing response, shadowing, melt/coverage limits,
  and camera-distance behavior.
- Gate with deterministic winter-floor captures and a cost row in the
  benchmark system; production defaults remain snow-free.

### P2 — Weather systems — falling-snow slice implemented opt-in

Build a proper opt-in weather layer covering rain, falling snow, and fog
particles rather than treating weather as a single screen effect.

Initial slice: CPU falling snow (`GX_T_SNOWFALL=1`, GLSL 330 VBO point
sprites — no compute/SSBO, GL33-safe by design). Deterministic LCG sim is
separate from rendering: `GX_SNOWFALL_SEED/RATE/WIND/WINDZ/SPEED` control
spawn, precipitation count, wind, and fall speed; flakes live in a
camera-relative box with floor collision/respawn and distance LOD.
Accumulation reuses the snow-decal fixture (`GX_T_SNOW=1` runs both).
Run `make snowfall-check` for seed/wind/rate/distance/accumulation captures
and use the `snowfall` rows in `gfx_benchmark.py` and the feature matrix.
Rain streaks and fog sprites remain open following the same CPU-sim pattern.

Second slice: CPU rain streaks (`GX_T_RAIN=1`, GLSL 330 GL line segments
along the wind-slanted fall vector — points cannot stretch). `GX_RAIN_SEED/
RATE/WIND/WINDZ/SPEED` mirror the snowfall contract at a 7 m/s fall speed;
floor collision respawns (splashes deferred). Run `make rain-check` and use
the `rain` benchmark/matrix rows. Fog sprites remain open.

Third slice: CPU fog sprites (`GX_T_FOGSPRITE=1`, camera-facing billboards
as GL triangles — back-to-front sorted, depth-tested, tinted from
`fog.color`). `GX_FOGSPRITE_SEED/COUNT/WIND/OPACITY` control the bank;
distance and height fades bound influence, and a max-delta budget guards
silhouette readability. True depth-texture soft particles are deferred.
Run `make fogsprite-check` and use the `fogsprite` benchmark/matrix rows.

- Separate deterministic weather simulation from rendering: seeded spawn,
  wind, gravity, lifetime, precipitation rate, and camera-relative bounds.
- Make rain and snow depth-/collision-aware where practical, with bounded
  particle counts, distance LOD, and a GL33-safe fallback.
- Treat fog particles as depth-aware sprites or bounded volumes with explicit
  sorting/blending rules; define interaction with lighting, shadows, and the
  existing volumetric fog path.
- Validate with fixed weather seeds, wind changes, accumulation/visibility
  fixtures, silhouette readability, and dedicated benchmark rows for rain,
  snow, and fog.

### P2 — GTAO-derived specular occlusion — implemented

PBR IBL now splits the indirect term into diffuse AO and a view/roughness-aware
specular AO instead of multiplying both by the full GTAO factor:

```text
specularAO = clamp(pow(NdotV + ao, exp2(-16 * roughness - 1)) - 1 + ao, 0, 1)
```

`specularOcclusion` defaults to **0** (legacy behavior); `GX_T_SPECOCCL=1`
opts in, `GX_T_SPECOCCL_FORWARD`/`GX_T_SPECOCCL_SSR` isolate the paths, and
`GX_T_SPECOCCL_FORCE_AO` is the audit-only isolated A/B hook. The same term
attenuates SSR reflection radiance in `gfx_ssr.frag`.
`make gfx-specular-occlusion-check` pins formula/reference values, shader/C
wiring, a forward A/B and an SSR A/B. Default-on was held back by the console
resize parity check: off `0.615`, forward-only `0.615`, SSR-only `2.613`,
both `2.613` (threshold `2.0`); spatial AO `2.605` and SSR strength `0.5`
`1.44`, so the SSR path is the cause. Default-on needs a focused SSR/temporal
parity fix; legacy Phong remains a separate follow-up. No screenshot pass/fail
claim is made beyond the focused gate.

### P2 — Transparency conformance lab — implemented

`--transparency-lab` is a deterministic known-alpha fixture on the proven
minimal showcase path. It renders two back-to-front panes at alpha `0.5` over
a black clear, with `GX_T_TRANSPARENCY_SWAP=1` reversing the front/back colors
and `GX_T_TRANSPARENCY_ONE=front|back` emitting a single-pane control.

`make transparency-check` captures front-only, back-only, both and swapped,
then verifies the over-composite law:

```text
front-only = F
back-only  = B
both       = F + (1 - alpha) * B
```

It also checks channel ordering, black background corners and that the
swapped capture reflects the opposite order. The prediction uses the measured
front/back controls, so exposure, tonemap and material defaults do not enter
the expected value. Glass/refraction capture order is covered by the next
section; intersecting panes, transparent shadows, OIT and temporal/SSR
interactions remain separate slices.

<!-- //ai: glass/refraction capture-order gate and freshness/effect controls. -->
### P2 — Glass/refraction capture-order conformance — implemented

The opaque pass and the transparent admission loop share
`gfx_glass_post_capture()` from `glass_contract.h`. Opacity one removes alpha
blending, not the need for background color captured in the current frame, so
refractive models at any opacity are admitted only after the scene-color copy.
The copy uses `gX_RHI_Blit` (not an alpha-blended texture draw), and
`debugVis.refractionReady` is reset before the transparent phase and set only
after a complete same-size copy; `model.c` samples refraction only when that
phase-local flag is true. The pipeline/draw path invalidates stale readiness
on a missed frame.

`make glass-refraction-check` compiles the exact predicate and asserts a
finite-float truth table at `0.999f` and adjacent representable values, then
checks the shared-predicate wiring, capture readiness and blit route in source.
It runs eight HDR cases over opacity `0.5`/`1.0`, refraction off/on, and
immediate (`frame 13`) and settled (`frame 29`) timing. Each moved-and-resized
capture must match a fresh launch at the same camera and size within
`0.0011` max channel delta. A refraction-on/off A/B must also change at least
1,000 pixels with a max delta above `0.5`, so the freshness pass cannot be
vacuous. Current captures are identical (`max = 0`) and the effect changes
about 58k pixels.

This validates capture order and current-frame freshness, not intersecting
panes, OIT, point-shadow cutout or physical refraction accuracy.

<!-- //ai: transparent-shadow caster policy for sun and point shadow passes. -->
### P2 — Transparent-shadow policy — implemented

The opaque shadow passes now share `gfx_shadow_caster()` with the same
post-capture definition as the visible transparency routing:
`gfx_shadow_caster = !gfx_glass_post_capture`. A refractive model at shader
quality 1, or a model with blending below `0.999`, is excluded from both the
sun and point shadow casters. Opaque models and non-refractive models at
opacity 1 still cast. This removes the previous inconsistency where a
full-opacity refractive model cast an opaque sun shadow while point shadows
included blended glass regardless of opacity.

`make transparent-shadow-check` uses a floor, an opaque caster and a large
refractive glass plane. It captures sun and point shadow on/off pairs with and
without the glass, then compares the shadow masks in a lower floor ROI that
excludes the visible glass band. In the reference run the masks are identical
(sun/point `diff = 0`, base shadow `22,092`/`28,460` px). A mutation control
that forced every model into the caster set produced `193,724`/`134,843` px
of mask difference, so the fixture detects the regression.

<!-- //ai: driver-safe sun-path alpha cutout; point path remains separate. -->
### P2 — Alpha-tested cutout shadows (sun and point paths) — implemented

The sun and point depth programs sample the material albedo on a depth-pass-only unit
(`gX_GFX_TEXUNIT_CUTOUT`), applies the model cutoff and albedo UV scale/offset,
and discards below the cutoff. The texture is the mesh's effective override
albedo or native albedo; disabled models set `cutoutEnabled=0` and never sample
it. Sampler state is never routed through the main program, which was the
earlier 1282 failure mode.

The fixture is a generated three-crossed-card GLB with full 0..1 card UVs
(`scripts/gen_foliage_cards.py`) plus the deterministic IFS fern cutout
(`scripts/fractal_foliage.py`). `make cutout-shadow-check` compares the opaque
(cutoff 0) and cutout (0.5) shadow masks over a floor ROI. Sun: 82,093 ->
54,479 px, 26,214 hole px, ratio 0.664. Point: 221,960 -> 122,620 px, 97,245
hole px, ratio 0.552. Cutoff 1.01 yields 0 shadow px on both paths; identical
captures are exact; no `GL_INVALID_OPERATION`/`0x502` appears. Both the layered
instanced and legacy per-face point paths bind the per-mesh cutout; the legacy
path clears the flag before a non-cutout caster. `editor-host-check`,
`transparent-shadow-check` and `layered-shadows-check` pass. The sun-only slice
was 125/125 at `1e6aeb4`; the point extension is also 125/125 at `3fd2724`
(1,660.4 s wall / 3,278.6 s gate time; `cutout-shadow` 26.8 s). This does not
implement OIT.

### SSR thin geometry — public regression

`scripts/ssr_thin_check.py` reflects a 0.05×1.2×0.05 emissive pole in a public
SSR floor fixture; the included/excluded pair must change the mirror region
(3.1%, 5,039 green pixels). This is the public proxy for the private
`randomshit.json` axis report; the private preset still needs its exact
model/camera content to reproduce.

### P1 — Reflection path agreement and freshness — audit (proposed)

A read-only audit at `c76349e` complements the colored-transmission slice.
Known holds remain: the direct cubemap reflection sign and the local box
projection are legacy defaults (`gXProbeBoxCorrect=1` is the unadmitted
correction); the exact-box/capture-owner candidate is unadmitted. New gaps:
explicit cubemap/planar and SSR contributions are not tinted by the receiver's
metallic F0/albedo; planar capture/MVP is now unjitter-aligned under TAA
(2026-11-18), and reflected-hit reactivity is a conservative whole-receiver
history bypass rather than exact hit velocity; and
reflection passes restore RGB blend factors as RGB+alpha. Multiple unpaired
planar receivers are now captured per unique plane up to six (GX-I076), with
`axis_mirrors.json` as the five-plane fixture. Gate coverage also omits
cross-path agreement, capture freshness/cadence, reflected material response,
pass-state ownership and capability fallback; `probe` refresh is static-scene
vacuous and `probe`/`mirror` targets are not registered in `gates.toml`.

**Implemented independence gate:** `make reflection-independence-check` uses the
public `gfx_reflection_lab.json` to render SSR-only, planar-only, both and
neither. SSR-only/neither create no planar capture; plan-only/both do; the
independent additions and exact repeat are measured (planar 27.25, SSR 3.13,
SSR-add 2.60, planar-add 23.14 mean channel delta). The GFX editor now exposes
SSR-only and Environment + SSR modes. The private original-art check remains
Makefile-only because `art.json` is absent from the public tree. Full matrix
PASS — 128/128 at `1dd8441`, 2,016.5 s wall / 3,974.2 s gate time, no retries.

Next proposed gate: a reflection ray/box known-answer fixture with an
asymmetric six-face cubemap and an independent CPU reflection/ray-AABB oracle,
keeping the corrected path opt-in. Follow with capture freshness, material
response and pass-state gates. Full audit:
[reflection_audit_2026-11.md](reflection_audit_2026-11.md). Defaults unchanged.

### P2 — Reflection/refraction render regions — diagnostic ledger (GX-I065)

A CPU-only, screen-space tile ledger groups tiles by their ordered visible
layer stack and required sources (planar/SSR/probe/env/refraction). The first
fixture is a vertical mirror with a smaller glass ball in front: centred gives
`M` + `G|M`, partially offset adds `G`, fully offset removes `G|M`. The ledger
checks source ownership, layer order, tile partition and determinism; it does
not drive a pass or raymarch. `make reflection-regions-check` covers the
placement matrix and invariants; the remaining slices are the editor
overlay/ledger dump, exact GPU object-ID/stencil coverage, a Cornell-box
combined fixture and transport envelopes (IOR/Fresnel/bounce/TIR). Full audit:
[reflection_regions.md](reflection_regions.md).

### P2 — Reflection map / Gaussian splat

Investigate two bounded reflection representations separately:

1. Reflection-map capture/projection for a cheap environment or local probe
   path.
2. Gaussian-splat reconstruction for an opt-in research fixture.

Initial slice: genuine miniature rasterizer (`GX_T_SPLAT=1`) — perspective-
projected 2D covariance, conic exponent falloff, back-to-front sorted alpha
compositing over a procedural seeded fibonacci-sphere cloud (normal-mapped
colors, no assets). `GX_SPLAT_SEED/COUNT` control the fixture; distance LOD
halves/quarters the count. Memory budget (1024 max): ~40 KB cloud, ~36 KB
projection temps, ~384 KB transient upload — all heap, zero BSS growth.
GL33-safe by construction (plain triangles, GLSL 330). Run `make
splat-check` and use the `splat` benchmark/matrix rows. Verdict so far:
rasterizer proven deterministic and cheap; reconstruction-from-data (.ply
loading, tile rasterizer) stays deferred until a mesh-fidelity use case
needs it — no value demonstrated over planar/SSR/cubemap yet.

Define memory limits, update cadence, blend/occlusion rules, and GL33 fallback
behavior before implementation. Do not introduce a mandatory asset or runtime
dependency until a fixture demonstrates stable value over the existing planar,
SSR, and cubemap paths.

Dependencies: benchmark system and reflection regression fixtures.

Memory budget (128px default): 4 probes × 6 faces × 128² RGBA16F ≈ 3.2 MB
plus 4 × 128² DEPTH24 RBOs ≈ 0.25 MB. Update cadence: bake one probe per
frame from frame 30 until all baked, then static; `GX_PROBE_REFRESH=N`
re-renders one probe every N frames (bit-stable on static scenes, gated by
`make probe-check`). Blend rule: nearest-only by default is off — blending
is on unless `GX_PROBE_BLEND=0`; crossfade 3 m width, second probe on unit
31. Occlusion: probes mute specular/reflections/ambient during capture (no
recursive env). GL33: the bake path is plain forward draws (no compute or
SSBO) — GL33-safe by construction. Run `make probe-check` for the
minimal-scene cubemap fixture and use the `probes` benchmark/matrix rows.

### P3 — Infinite two-mirror temporal feedback — implemented opt-in

Research a bounded ping-pong render-target loop for facing mirrors.
Two loaded planar models tagged **Plane A / Plane B** in the editor's
Model > Surface panel engage the loop; the tags persist as `mirrorPair`.
`GX_MIRROR_PAIR=1` remains the fixture hook that adds two facing slabs plus an
emissive seed bar to the minimal scene; `GX_MIRROR_ENERGY` (default 0.90,
clamped 0..1) bounds feedback energy.

- Recursion budget: 1 stored bounce per mirror (plane 0 reuses the legacy
  full-res planar RT for oracle parity; plane 1 and both histories are
  half-res). Regress depth grows with settled frames, energy-capped.
- Validity is frame-global and conservative: camera VP, render size, or
  exposure change clears both histories (black rebuild fallback); per-pixel
  velocity masking is deferred.
- Blend/occlusion rules: counterparts draw in the facing plane's view
  sampling history with the history MVP; plane-1 documents its gaps
  (unfogged fill, no terrain march, no stats — plane-0-only by design).
- GL33: plain forward draws + one fullscreen multiply (no compute/SSBO).
- Cost: ~2x planar renders (mirror benchmark row: +4.8 ms CPU / +3.4 ms GPU
  at 1024x768 — research-grade, never default-on).
- Run `make mirror-check` (response, settle convergence, energy mechanism,
  camera-motion churn, exact repeat) and use the `mirror` benchmark/matrix
  rows. Known geometric limits: edge-on faces sample thin patches (verified
  numerically); inside-the-pair views correctly show no regress.

- Use an explicit recursion/depth budget and history validity mask; “infinite”
  means visually persistent, never unbounded GPU recursion.
- Add disocclusion, camera-motion, exposure, and resize invalidation rules.
- Provide a black/fallback path for unsupported GL33 configurations.
- Require a temporal stability gate, feedback-energy bound, and frame-time row.

Dependencies: benchmark system, reflection-map ownership, and temporal-history
invalidation infrastructure.

The later GX-I082 two-bounce prototype deliberately does **not** reuse this
temporal feedback loop: it uses immutable same-frame first-bounce captures for
a hard two-bounce cap. Its target owns a private sampleable D24 (the legacy
control binds the first-bounce depth). This tagged A/B path remains the
facing-pair feedback system; per-side plane changes, frame gaps and partial
writes clear both histories, and the stored history MVP is kept separately.

## Shared acceptance rules

- Every item starts behind an environment variable or opt-in preset.
- Production presets and default GL33 behavior remain unchanged.
- New visual paths need deterministic A/B captures and a documented fixture.
- Expensive paths need benchmark evidence at 1024×768@60 before graduation.
- Research representations must have an explicit fallback and resource budget.

## Raymarch revival (2026-09-28)

Decision: raymarch is no longer schema-less in gX. The renderer (866 lines),
the SDF shader library (`common/sdf_basic.glsl`, `sdf_ops.glsl`,
`sdf_deform.glsl`, `noise.glsl`) and the `--raymarch` scene were already
present; the JSON scene schema (`schema2.c` save/load) was a no-op stub. It
now implements the offset-based schema natively (state, parameters, fog, sun,
terrain, water, flags, misc, debug, plus the `objects[8]`/`lights[8]`
bridges) through `gX_Schema_JSON_*`, so raymarch scenes are authorable and
persistable like the background renderer's presets.

- Gate: `make gfx-raymarch-check` (summary row `raymarch`) — a
  save-mutate-reload round trip plus a non-empty scene frame.
- Done since: the harness tests are `--test-only` coverage (`RM_TESTS`), the
  editor's Raymarch panel edits parameters and saves/loads presets, and the
  gate checks the panel too.
- Integration: the module can be forced into any scene (panel checkbox /
  `GX_GFX_RAYMARCH_VIEW`), and `gfx-raymarch-features` verifies each enable
  flag's frame effect plus the `CF_*` defines compile matrix.
- Compositing v1: `GX_GFX_RAYMARCH_COMPOSITE` / the panel's composite toggle
  sets compositor layers (raymarch backdrop, gfx screened over it) — both
  layers visibly contribute.
- Compositing v2 (2026-09-29): `GX_GFX_TRANSPARENT_BG=1` adds a
  transparent-background gfx mode — the `scene_mask` pass writes the layer's
  alpha from the scene depth (geometry 1, sky/far 0, RGB preserved via a
  separate ZERO/ONE blend, no scratch read-back) and the compositor blends the
  gfx layer with true ALPHA, so the raymarch backdrop shows through the gfx
  sky. `GX_GFX_RAYMARCH_COMPOSITE=2` renders the backdrop layer alone (gate
  reference). `gfx-raymarch-features` asserts the sky strip matches the
  backdrop exactly (0.000), the geometry region matches the opaque gfx frame
  (0.000), and the SCREEN path differs (152).
- Visual pass v1: the default scene ships a torus + light, water and sun
  shadows on; the panel edits objects/lights, the debug visualizations and
  live `CF_*` flags (hot reload).
- Gallery + lighting pass: the panel lists saved presets, built-ins and
  randomize; the light path is guarded (attenuation floor, alpha injection)
  and the terrain slope mix uses smooth bands against speckle.
- Speckle: the smoothed-slope color mix cut the terrain neighbour-difference
  metric from 3.9 to 2.7 (calibrated in the visual pass); a deeper look at
  the noise texture's high-frequency content is optional now.

- Volumetric fog + sun shafts (2026-09-29): opt-in height fog with the gfx
  `fog_volume` semantics — density / height falloff / scattering / HG
  asymmetry / color, a 20-step march over the shaded image with the height
  band anchored at eye level − 1.5, 3-tap SDF sun visibility for the shafts,
  and a sky-ambient fill for multiple scattering so the haze brightens the
  horizon instead of only darkening it. `CF_VOLFOG` compiles the path
  (default on; `enableVolumetricFog=0` keeps frames identical), the panel
  gains a **Volumetric fog** section, the schema round-trips a `volfog`
  section, `cloudscape` enables it, and `gfx-raymarch-features` adds a
  `volfog` row (delta 4.7) plus a `volfog-off` define variant.
- Proxy wireframe mode (2026-09-29): `flags.enableProxy` (panel checkbox +
  feature hook `proxy`) stops the SDF march and draws raster line proxies —
  object wireframes at their exact shader transforms, terrain/water grids,
  light/sun markers — for layout work and low-power sessions; the profiler
  still records the cheap frame. `gfx-raymarch-features` gains a `proxy` row
  (delta 78.1).

Resolution: the default `renderScale` dropped 0.5 -> 0.35 (2026-09-28) to cut
the desktop lag of the heavy shader; presets persist it, so quality can be
raised per scene.

- Primitive set v2 (2026-09-29): five new object types join the shader and the
  panel — **menger** (xyz half extents), **capsule** (x half-length, y radius),
  **octahedron** (x size), **rounded box** (xyz half extents, w corner
  radius) and **hex prism** (x radius, y half-height) — with CPU twins in
  gxmath (`gX_F32_SDF_Capsule`/`_Octahedron`/`_RoundBox`/`_HexPrism`, plus the
  existing `_Menger`, floor-mod fold so negative inputs match GLSL `mod`). The
  panel combo lists all 14 types, `Object_Init` ships per-type attribute
  defaults, and a new built-in **primitives** preset renders the set as one
  hero row. Coverage: `gfx-raymarch-check`'s gallery leg asserts the five new
  types each change their frame ROI (row delta 7.4), the math corpus carries
  the new twins vs the oracle (39 values), and `RM_TESTS` pins the shapes.
  `GX_GFX_RAYMARCH_GALLERY=1|2|3` drives the gallery/reference/new-types
  captures (the row checks stay ROI-symmetric because the shader camera basis
  mirrors X; per-type attribution is done by the compacted five-object row).
- Raymarch texturing v2 (2026-09-29): the skybox and tex0..2 are authorable
  end to end. Presets carry a `textures` section (paths, filters, skybox
  layout) and a changed path unloads/requests a reload through
  `gX_RendererRaymarch_Texture_SetPath`/`_Reload`; the editor panel gains a
  **Textures** header (path fields, filter/layout combos, reload buttons,
  48px thumbnails) and the Objects section replaces the raw `texturing` vec4
  with texture/mapping/scale controls plus a preview. The gfx asset browser
  gains two raymarch targets (`RAYMARCH_SKYBOX`, `RAYMARCH_TEX` slot 0..2) so
  textures are picked from the same browser as the rest of the scene, and the
  headless feature hook adds an `objecttexture` row (tex0 triplanar vs off on
  a diffuse-biased torus; frame delta 2.8).
- Volumetric clouds (2026-09-29): an opt-in cloud deck — 3D simplex FBM
  density in a `bottom..top` slab, a 4-sample sun march for self-shadowing,
  forward-scatter phase plus an ambient sky fill, 28 fixed view steps with a
  2% transmittance early-out, composited after fog/sky. `CF_CLOUDS` compiles
  the path (default on, `enableClouds=0` keeps frames identical), the panel
  gains a **Clouds** section, the `cloudscape` built-in turns the deck on, the
  schema round-trips a `clouds` section, and `gfx-raymarch-features` gains a
  `clouds` row (delta 58.0) plus a `clouds-off` define variant.
  Fixing the cloud field uncovered two latent noise bugs in
  `common/noise.glsl`: `gX_Noise_Hash3` returned unsigned values and the
  simplex lacked Ashima's 42x normalization, so the field sat at
  0.5 +/- 0.002 and every coverage threshold collapsed. The fixed field has
  std 0.049 and 80+ distinct levels; the opt-in `CF_FBMNOISE3D` terrain path
  uses the same simplex and is improved by the fix.
