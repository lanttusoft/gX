# Temporal capture and animated output (proposed)

<!-- [ai: GX-I205] proposal only; no implementation is authorized by this
     document. -->

Status: **proposed**. This is a capture/tooling idea, not a renderer default
change and not a video editor. It does not change the screenshot path until a
slice is approved and gated.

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
video.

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
4. Optional temporal sidecars: velocity/motion vectors, depth, TAA history,
   audio and object transforms. Bounded, opt-in, never default.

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
