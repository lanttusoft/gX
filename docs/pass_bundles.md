# Pass bundles and quad views

<!-- [ai: GX-I207] proposed; no renderer/default change. -->

Status: **partial** (first compositor slice implemented 2026-12-12). This is
an evidence/authoring output layer, not a new default renderer pass and not an
AOV editor.

## Pass bundle

A pass bundle is one frame's set of synchronized buffers from the same camera
and simulation time:

- beauty/color;
- world or view normal;
- depth (raw and/or linearized);
- velocity/motion vectors;
- roughness/metalness, albedo, emission;
- owner/object IDs;
- shadow, fog or other masks when the frame produces them.

Each pass gets a manifest entry: name, relative path, format, extent, channel
mapping, color space, depth linearization, frame index, PTS and provenance.
The bundle manifest is versioned and references the same `capture.json`
timeline as the still/GIF/video pipeline.

## M×N pass grid

The composite is an M×N grid; the 2×2 quad is the default preset:

```text
+----------------+----------------+
| color          | normal         |
+----------------+----------------+
| depth          | text           |
+----------------+----------------+
```

The layout grammar is row-major, one cell per entry:

```text
--grid 2x2 --cells color,normal,depth,text
--grid 1x4 --cells color,normal,depth,text
--grid 3x3 --cells color,normal,depth,text,blank,blank,blank,blank,blank
```

A cell is a pass name, `text` (a generated manifest panel) or `blank` (a
neutral cell). The layout manifest records rows, columns, the cell map, labels,
the fit policy (`contain`/`stretch`, default `contain`) and each pass's
encoding. Cell spans/merges are a later extension; the first slice keeps every
cell independent.

- Each cell is the same frame/camera/time, fitted to the cell aspect without
  changing the underlying data.
- A thin divider and a small label identify each cell; labels must not cover
  the evidence region.
- The text cell carries frame index, simulation/wall time, `dt`, camera
  position/target, pass labels and the pass encoding (color space, depth
  range). It is generated from the manifest, not typed by hand.
- The grid is produced per frame; the same frame sequence becomes a contact
  sheet, GIF and MP4 with the recorded cadence. A single still is a
  one-frame bundle.

For vision agents, one quad attachment carries color, geometry and timing in
a single media item, within the prompt attachment limit. Separate pass
attachments remain available when a task needs full resolution.

## Implemented first slice (2026-12-12)

`scripts/pass_bundle.py` composes a grid from per-pass PNGs:

```bash
python3 scripts/pass_bundle.py compose --grid 2x2 \
  --cells color,normal,depth,text \
  --color color.png --normal normal.png --depth depth.png \
  --manifest capture.json --out grid.png

python3 scripts/pass_bundle.py sequence --grid 2x2 \
  --cells color,normal,depth,text --manifest capture.json \
  --color-dir color --normal-dir normal --depth-dir depth \
  --out grid_run
```

`compose` writes `grid.png` and `grid.json`; `sequence` writes numbered grid
frames plus `animation.gif`/`animation.mp4` using the temporal-capture cadence.
Cells are row-major pass/`text`/`blank` names; the text cell is generated from
the manifest (frame, sim/wall time, `dt`, camera, grid and pass encodings).
Static `.gxrt` dumps are accepted directly and converted per pass. `--fit
contain|stretch`, `--cell-width/height`, labels and `--no-labels` are
supported; cell spans/merges are still open. `make pass-bundle-check` verifies
a synthetic 2×2 and 1×4 grid with exact extents and layout names/kinds.

## Engine AOV wiring (2026-12-12)

One debug run dumps all four passes from the same frames with the existing
frame-addressed hooks:

```text
GX_T_AOV_DUMP=1 GX_T_SSR=1 GX_SSR_NORMALS=1
GX_RT_DUMP_DIR=<run> GX_RT_DUMP_FRAME=8 GX_RT_DUMP_COUNT=8
```

The older `GX_RT_VIEW=normal` + MSAA resolve dump recipe remains diagnostic
coverage for `msaa_depth_resolve_check.py` and `oracle_surface_detail_check.py`;
it is not the AOV bundle source. Velocity is admitted only when the producer's
`gX_RendererGFX_Velocity_Current()` predicate says the map was written for the
current frame and previous VP. `GX_T_VELOCITY_SKIP_FROM` is the negative
control: the AOV dump must be absent, not retained.

`make aov-bundle-check` runs `--showcase-minimal` at 640x480 with a fixed
`dt=1/30`, requires the exact 32-dump inventory, validates finite HDR color,
encoded `0..1` normals, non-flat depth and per-channel spatially varying RG
velocity, then composes the real 2×2 grid. Color is tonemapped for display,
normals are written as stored, depth is min/max normalized (near=white) and
velocity maps signed RG through `x20 + 0.5` for legibility; the raw floats
remain in the `.gxrt` source. The `RT_DUMP:` log lines for each frame are the
same-frame witness. The text cell omits sim/wall/`dt` when the dump source does
not carry them rather than printing fabricated values.

## AOV timeline (2026-12-12)

`temporal_capture.py --aov` now writes the passes into the same run and
manifest as the beauty timeline. The capture manifest gains a top-level
`passes` block (`source: gxrt`, names, channel counts, encodings, forced SSR
rendering) and each frame gains a `passes` map with relative
`aov_color`/`aov_normal`/`aov_depth`/`aov_velocity` paths. The final postfx
canvas is dumped for the same frame only after a successful beauty
presentation, then converted
into the timeline PNG, so the beauty image and the AOVs share a rendered frame.
`pass_bundle.py sequence` prefers those per-frame paths, carries the recorded
`sim_time`, `wall_time`, `dt` and camera pose into `grid.json`, and writes the
grid GIF/MP4 with the recorded cadence. It always validates the bundle: pass
paths, canonical stems, channel counts, frame suffixes, frame cadence,
`source`/`beauty_source`, forced rendering metadata and the exact dump
inventory. `validate_capture` also compares every beauty PNG against its
postfx dump, so `--validate-only` cannot accept a stale or mismatched PNG. A
missing, extra, frozen or mismatched pass fails. Bundle schema v1 accepts the
original three-pass `linear_color,normal,depth` inventory and the current
four-pass inventory with `velocity`; new captures always write four. Legacy
manifests with no pass maps remain supported.

`make aov-timeline-check` proves the end-to-end path: 8 frames at 640x480 and
30 fps, 32 AOV dumps plus 8 postfx dumps, a 1440x720
`linear_color,normal,depth,velocity,text,blank` grid, GIF delays of 3 cs, and
a decoded MP4 with the same 8 frames/duration. It checks per-channel postfx spatial/temporal
freshness, consecutive AOV deltas, a stride-2 capture, frozen-normal,
frozen-velocity and uniform-velocity negatives, a frozen postfx/PNG negative
and a uniform postfx/PNG negative. This is a real multi-frame timeline, not a
still bundle. The 2×2 color/normal/depth/text grid remains the default;
velocity is an optional cell in the 2×3 gate grid.

**Visual audit (2026-12-12):** GPT-6.3 Astra read the eight-frame 2×3 grid and
the TAA pair. Layout, cell isolation, pass alignment, normal/depth mapping,
text values and temporal progression passed. Caveats: the velocity `x20`
display saturates roughly 38.6% of red and 7.1% of green samples; the GIF is
0.240 s versus the MP4's 0.266667 s because of 3 cs quantization; linear-color
is darker than the postfx capture; and TAA shows visible smoothing, not a
numerical reprojection proof.

Still open: the interactive display witness, cell spans, and the optional
roughness/owner passes.

## Guardrails

- All passes must be current-frame and from the same camera/time; stale or
  mismatched buffers fail the bundle.
- Record color space, depth encoding and channel mapping; never silently
  compare display-referred color with linear data.
- Keep the text panel legible at the target resolution; no tiny unreadable
  annotations.
- The compositor is Python/tooling; no codec library is linked into the
  engine. A future in-engine viewer is optional-authoring and measured
  against the Lean cap.
- No private assets, no PII in text panels, no automatic default change.
