# Release-matrix triage — December 2026

<!-- [ai: GX-I200; read-only GPT-6.2 Sol audit plus focused gate fixes.] -->

The first `make check-all` run at the `c439746` state was **198/212** in
2907.2 s. The lane is `check-cpu` plus the 212-gate `release` plan and writes
`build/receipts/check-all.json`. The latest full run at `949c1a3` is
**212/212** in **2453.3 s** wall (4863.1 s gate time, 0 failed, 0 skipped,
0 blocked). The clean run at `965445a` is **212/212** in **2449.5 s** wall
(4855.7 s gate time, 0 failed/skipped/blocked/cached, `tracked_dirty=false`).
`platinum` declares `receipt_plan = "release"`. Silver is **CERTIFIED** with
bound evidence; gold is missing only `dogfood-walk`; platinum is missing
`dogfood-walk`, `hardware-coverage`, `operations-signoff` and
`rc-ledger-complete`.

## Deterministic gate/tooling failures fixed

| Gate | Cause | Fix |
|---|---|---|
| `shader-inventory` | checked index was stale | regenerated `docs/gfx_shader_inventory.md` |
| `gfx-layout-analyzer` | CLI defaulted to `gfx_editor.cpp` only after the panel split | default to the joined panel sources |
| `compute-shader` | contract expected the old particle fallback text | match `Particles: GPU path unavailable — disabled` |
| `rhi-fake-gl` | fake GL lacked sampler entry points | added `glGenSamplers`/`glDeleteSamplers`/`glSamplerParameter*` stubs |
| `error` | missing GLB hit the confinement guard before not-found | use a missing `.obj` to reach the load path |
| `aero` | contract still required SSR after the intentional explicit-exception preset change | removed SSR from the required Aero flags |

## Fixed after the audit

- **`mirror-alignment`** — the gate still asserted the pre-GX-I168 centroid
  distance. The action now targets the camera-facing support face; the
  flattened-cube fixture expects exactly `0.100`. Warning-clear and
  model-follow checks remain.
- **`matrix` fog-sprite/probe rows** — the generic cut-10 metric under-measured
  both. The fog row now uses the dedicated near fixture; both rows use their
  cut-2 metrics and nonzero floors. Focused rows pass at 21.45% and 0.01%.
- **`bijection`** — auto-exposure history, not effect residue, caused the
  0.04-1.25 mean residues. Fixed exposure makes every residue exactly zero.
  TAA's genuine fixed-exposure visibility is 0.198, so only its visibility
  floor moved to 0.15; the 0.02 residue ceiling is unchanged.
- **`matrix` lensflare** — the zero-pixel result was an under-floor fixture
  pose, not a depth-threshold miss. Pitch -15 puts the orbit camera at
  `y=-2.33`; the admitted sun is occluded by the floor at depth `0.99`, so the
  shader correctly paints nothing. An above-floor pose (pitch 10, explicit
  in-front sun `0.7,-0.14,0.7`) reads depth exactly `1.000000` and contributes
  mean `0.466` / `1.48%` at cut 8. The occluded pair reads `0.993415` and
  contributes `0.000`. The shader's `d > 0.999` true-sky test is unchanged;
  `optical-hdr` now owns the positive/occlusion pair and the matrix row uses
  the positive pose.
- **`water`** — the old gate measured SSR on/off, but the water surface does
  not consume SSR (SSR explicitly excludes water pixels); the broad delta was
  the sky-reflection route (LUT vs cubemap). The gate now uses a calm
  single-cube fixture (`GX_T_WATER_FIXTURE=2`, dark sky, still pool) and an
  object-present/object-absent A/B at fixed SSR. The mirrored band reads mean
  `57.55` / `90.2%` changed, while open water reads `0.000/0.011` and sky
  `0.000`. The cube reflection is warm (`RGB 112.6/52.9/25.7`); the fixture is
  repeatable. The old below-torus rectangle was measuring the cube body and
  the sky route, not the water's object reflection.

## Fixed focused, confirmed by the full run

| Gate | Evidence |
|---|---|
| `editor-host` | The user profile had console PRISM/GRAIN/SSAA enabled, which changed the cold-vs-resize presentation. Pinning all three drops parity from 39.5 to **1.007**; target sizes and Present route already matched. |
| `gui-pause-blur` | Blur model 0.28 vs dim-only 0.69; the 0.5 margin exceeded the scene separation. Margin recalibrated to 0.25 with measured 0.41 separation; model and panel checks unchanged. |
| `ssr-aux-plane` | A low camera plus an emissive marker raises the one-plane aux footprint to **0.186 mean / 0.67% / max 82**; the five-plane exactness arm remains `0.000000`. Floor 0.15 / 0.5% still rejects the old 0.0448 / 0.32% failure. |
| `gfx-rt-diet` | Bloom R11G11B10F was the mean-error source. Keeping bloom at RGBA16F gives mean 0.031 / PSNR 63.22 / max 12, with 27.0% env and 20.0% preset VRAM reductions. |

## Independence

The mirror, matrix, bijection, water and aux/diet findings predate the recent
gate-runner, PP-reload and GUI-identity changes. The editor-host resize fixture
does enable DOF and motion blur, so the recent postprocess changes remain in
scope there. No retained evidence ties pause blur to the GUI-identity trace.

## Next order

1. Issue platinum after the owner evidence (`dogfood-walk`,
   `hardware-coverage`, `operations-signoff`, `rc-ledger-complete`) lands on a
   clean tree with the `release` receipt.
2. Keep `check-all` as the release receipt requirement and re-run it after any
   full-tier change.
