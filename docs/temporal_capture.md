# Temporal capture and animated output (proposed)

<!-- [ai: GX-I205] proposal only; no implementation is authorized by this
     document. -->

Status: **partial** (first slice implemented 2026-12-11). This is a
capture/tooling surface, not a renderer default change and not a video editor.
The timeline, PNG sequence, GIF, optional external-`ffmpeg` video and
same-frame color/normal/depth AOV passes are implemented; the tour
rail/keyframe source and the remaining temporal sidecars are still proposed.

## Why

A screenshot is a single presented frame. Animated effects and moving camera
setups need the **timeline**: simulation time, wall time, frame delta, camera
pose and the declared capture source for every frame. Encoding a folder of
unrelated stills at a fixed delay loses that information.

The existing pieces are a starting point:

- `gX_Text_ScreenshotEx` / `gX_TakeScreenShot` save single PNGs;
- `--ai-screenshot-final` / `--ai-screenshot-after`, `GX_BURST` and
  `GX_SCREENSHOT_DIR` drive deterministic/burst still capture;
- `SCREENSHOT_EXPORT` records the requested/rendered frame, stage, path and
  extent (GX-I195);
- `scripts/motionblur_spin_gif.py` assembles burst PNGs into GIFs with Pillow
  for a motion-blur diagnostic. It is a prototype, not a general capture
  contract.

## Capture record

A capture session writes into a temporary run directory and publishes the
manifest last:

```text
capture/<run>/
  capture.json
  frames/000000.png
  animation.gif
  (optional) video.mp4 / video.webm
```

`capture.json` (schema version 1) carries:

- `mode`: `fixed` or `interactive`;
- `source`: the declared presented target/FBO and its provenance;
- `width`, `height`, `frame_count`, `loop`;
- `camera`: the setup identity, keyframes/waypoints/orbit parameters and
  per-frame sampled poses;
- `frames[]`: `index`, `sim_time`, `wall_time`, `dt`, `path`, `width`,
  `height`, `camera` (`position`, `target`, `up`, `fovy`, `projection`),
  exposure and an optional scene/state hash.

The exact `dt` values stay in JSON. GIF uses per-frame centisecond delays;
video uses the recorded timestamps as VFR input. A missing, stale, duplicate
or wrong-extent frame fails the session rather than producing a partial GIF or
video. In `fixed` mode `wall_time` advances with the fixed tick; it is timeline
time, not a monotonic OS clock. With `every > 1`, `dt` is the interval between
captured samples (the engine tick times the stride), not the skipped-frame
tick.

## Camera setups

Camera motion is a first-class capture input:

- static camera;
- existing deterministic spin/orbit hooks (`GX_CAM_SPIN`, yaw/pitch/distance);
- the tour camera rail/keyframes (`gX_TourCamera_Rail*`), or a future GFX
  camera path that reuses the same keyframe model;
- interactive/free-camera recording, where the actual pose is sampled each
  frame.

In `fixed` mode the camera path is evaluated from the recorded setup at fixed
`dt`; in `interactive` mode the actual pose is recorded. Reusing the tour rail
avoids a second camera-path system. The per-frame pose is both the playback
data and the reproducibility oracle.

## Outputs

- **PNG sequence**: the lossless source of truth, same declared capture source
  and provenance as stills.
- **GIF**: per-frame delay from `dt`, loop count, palette/dither policy. GIF's
  10 ms delay granularity is documented; the exact timing remains in the
  manifest.
- **Video**: a helper script drives external `ffmpeg` from the manifest with
  VFR timestamps. No codec library is linked into the engine. If `ffmpeg` is
  absent the gate records a skip, not a pass.

## First slices

1. Capture session + manifest + numbered PNGs + GIF from a deterministic
   spin/orbit camera; gate decodes the GIF independently.
2. Tour rail/keyframe camera source with sampled-pose verification.
3. `ffmpeg` video helper with VFR timestamps and a skip-recorded gate.
4. Optional temporal sidecars. Color/normal/depth/velocity are implemented;
   TAA history, audio and object transforms remain proposed. Bounded, opt-in,
   never default.

## Gates

- CPU GIF encoder known-answer test: LZW, palette, per-frame delay, loop
  count, truncation rejection and no partial output.
- Display temporal-capture gate: deterministic color-cycle plus camera move;
  manifest timing and sampled poses match the CPU path oracle; exact repeat;
  decode the GIF and compare frame count, dimensions, delays and loop.
- Negative controls: missing/stale/duplicate frame, wrong extent,
  non-monotonic time and a camera path that does not match the manifest.
- Video gate only when `ffmpeg` is present; the skip reason is recorded.

Pillow is a gate-only decoder dependency; it is not linked into the engine.

## Lean/profile

The capture controller and GIF writer are optional-authoring tooling. Measure
their payload before admitting them to Default; exclude them from Core if the
boundary is not justified. The `ffmpeg` helper adds no engine payload.

## Non-goals

- video editing, compositing or streaming;
- in-engine audio muxing or a general media pipeline;
- codec libraries in the lean binary;
- screen-recording the editor UI or minimized/iconified capture (the
  backbuffer limitation);
- changing screenshot defaults or output paths without a separate decision.

## Open questions

- GIF palette/dither policy and whether an engine-owned writer is worth the
  bytes versus a gate-only encoder.
- Target cadence(s): 12/15/24/30 fps, or only the recorded timeline.
- Maximum capture length and disk budget; stream frames instead of buffering.
- Whether motion-vector/depth sidecars share the frame sequence or use a
  separate binary container.
- Windows/macOS `ffmpeg` discovery and the exact skip/error contract.
- Promotion path from this proposal to a `GX-I205` implementation slice.

## Implemented first slice (2026-12-11)

The debug build (`#ifndef GX_LEAN_RELEASE`) now has a temporal capture path in
`src/main_update.c`:

- `GX_TEMPORAL_CAPTURE=<dir>` starts a session; `GX_CAPTURE_FRAMES`,
  `GX_CAPTURE_EVERY`, `GX_CAPTURE_START` and `GX_CAPTURE_LOOP` bound it.
- `capture.json` is written last with `schema_version`, mode, source, extent,
  frame count, start/every, loop, the showcase-orbit camera setup and one
  record per frame: `index`, `frame`, `sim_time`, `wall_time`, `dt`, relative
  PNG path, extent and the actual `camera.render3D` pose/`fovy`/projection.
- Frames are numbered PNGs under `frames/`; a failed export publishes an
  error record and closes the manifest instead of pretending success.
- The path is compiled out of Lean Release, so the 4 MiB payload is unchanged.

`scripts/temporal_capture.py` runs a deterministic camera move, validates the
manifest and PNG extents, and writes `animation.gif` plus
`capture.summary.json`. GIF delays are `round(dt * 100)` centiseconds
(minimum 2, maximum 65535); the exact `dt` stays in the manifest. `--taa`
enables TAA for the run and records `request.taa` in the summary. Pillow is a
tool/gate dependency, not an engine dependency.

`make temporal-capture-check` (diagnostic gate `temporal-capture`) captures six
frames at 640x480 with `GX_CAM_SPIN=4`, checks the timeline and GIF, repeats
pixel-exact, and rejects missing, non-monotonic, duplicate and wrong-extent
frames. With `ffmpeg`/`ffprobe` present it also builds an MP4 from the
recorded durations and checks the decoded frame count, extent, duration and
per-frame PTS. Uniform `dt` uses image2 at the recorded rate; variable `dt`
uses the high-timebase concat/VFR path. The per-frame PTS check is deliberate:
an early concat implementation silently fell back to 25 fps and passed the
old duration-only check. First result:
`frames=6 moved=5 gif=6 video=6 repeat=exact negatives=4`; gate matrix 233
total / 212 full-matrix.

**Consumer check (2026-12-12):** OpenCode v2.5.0 passed the 8-frame MP4 and
`capture.json` to GPT-6.3 Astra. Astra read the video, matched all eight camera
poses, and caught the 25 fps cadence bug. After the fix it re-confirmed
`30 fps`, `33.333 ms` intervals, `266.667 ms` duration and `120°/s` camera
rotation. This is cross-harness validation, not a gX gate.

**AOV passes (`--aov`):** `scripts/temporal_capture.py --aov` keeps the beauty
PNG sequence and adds same-frame color/normal/depth/velocity passes to
`capture.json`. The debug engine path (`GX_T_AOV_DUMP`, compiled out of Lean)
dumps the resolved HDR scene color, raw depth, the SSR shading normal and a
current-frame velocity map as native float `GXRTF32` files without changing
the presented canvas; velocity uses `gX_RendererGFX_Velocity_Current()` and is
absent rather than retained when the producer skips the frame; `GX_RT_DUMP_FRAME`, `GX_RT_DUMP_COUNT` and `GX_RT_DUMP_EVERY` bound the
same start/every grid as the capture. `GX_T_POSTFX_DUMP` writes the final postfx canvas for the same
frames only when the presentation outcome is `GX_GFX_PRESENT_BEAUTY`;
`attach_passes` converts that dump into the timeline PNG and sets
`source`/`beauty_source` to `postfx`, so the beauty image is the captured
frame rather than the previously presented backbuffer. Each frame record gains
a `passes` map and the manifest gains `passes.names/channels/encoding/rendering`.
`pass_bundle.py sequence` reads those paths directly and composes a 2×3
`linear_color,normal,depth,velocity,text,blank` grid with the recorded
sim/wall/`dt` and camera pose; the 2×2 color/normal/depth/text grid remains the
default and velocity is optional. Bundle schema v1 accepts both the original
three-pass set and the four-pass set. Velocity RG is raw current-minus-previous
UV displacement; the compositor's `x20` map is display-only, and with
`every > 1` the value still spans the preceding rendered frame, not the
captured sample interval. It always runs the pass-bundle validator;
legacy manifests with no pass maps remain supported, while a frame pass map or
a `postfx` beauty declaration without bundle metadata is rejected. `validate_capture` (including
`--validate-only`) compares every beauty PNG against its postfx dump, so a
stale/wrong PNG cannot pass standalone validation. `--aov` forces
`GX_T_SSR=1` and `GX_SSR_NORMALS=1`; the manifest records that rendering
configuration, so the beauty image is not an SSR-off capture.

`make aov-timeline-check` captures eight frames at 640x480/30 fps, validates
all 32 AOV dumps plus the postfx dumps, ties every beauty PNG pixel-exactly
to its postfx frame, requires per-channel postfx spatial variation and
consecutive change, checks that consecutive AOV passes actually change,
composes a 1440x720 2×3 grid GIF/MP4 with 3 cs delays, validates the decoded
video, rejects frozen/uniform velocity and runs a stride-2 capture (`frames=4`,
`every=2`) to prove exact frame selection and sample `dt`. It freezes one
normal frame, one velocity frame, one uniform-velocity field, one postfx/PNG
pair and one uniform-color postfx/PNG pair as negative controls.
Capture requests are bounded to `start >= 1`, `1..600` frames and `1..60`
stride. No
engine payload change; the dump code is inside `#ifndef GX_LEAN_RELEASE`.
`GXRTF32` v1 is native-endian (currently little-endian hosts), so cross-host
files need an explicit byte-order decision.

**TAA video pair:** `make taa-video-check` captures the same 8-frame moving
camera with TAA on and off, validates both timelines/videos and matching camera
poses, requires a measurable TAA change (first run: mean `1.0022`, `315,320`
changed pixels, max `92`), and publishes a blind optician pair plus an Astra
prompt. The preference verdict is recorded through
[`preference_harness.md`](preference_harness.md); the existing `temporal-check`
remains the numeric TAA stability gate. The first Astra pair chose lens 1 in
both orders (TAA on in trial 1, TAA off in trial 2), so the report flags
position bias and the TAA preference is inconclusive. A later visual audit of
the same pair saw mild TAA smoothing with no convincing global shift or ghost
trail; that is evidence of an observable effect, not a preference verdict or a
numerical reprojection proof.

Still open: the tour rail/keyframe camera source, TAA/audio sidecars, and the
non-AOV backbuffer's one-frame presentation convention. The AOV path replaces
the backbuffer PNG with the current postfx frame.
