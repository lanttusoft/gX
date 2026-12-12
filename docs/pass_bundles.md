# Pass bundles and quad views

<!-- [ai: GX-I207] proposed; no renderer/default change. -->

Status: **proposed**. This is an evidence/authoring output layer, not a new
default renderer pass and not an AOV editor.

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
the fit policy (`contain`/`cover`/`stretch`, default `contain`) and each pass's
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

## First slice

1. Python compositor over existing pass PNGs (or synthetic fixtures):
   `color`, `normal`, `depth`, `text` → `quad.png`, `quad.gif`, `quad.mp4`.
2. Text panel drawn from the bundle manifest; verify labels and values.
3. CPU contract: region placement, no cross-region bleed, exact quad extent,
   text values, GIF/MP4 cadence.
4. Wire the engine's existing debug RT dumps into the bundle; add a display
   witness when the pass set is current-frame.
5. Then optional velocity/roughness/owner passes and split/wipe variants.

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
