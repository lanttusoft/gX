# gX GFX feature study — situations and stacks

<!-- //ai: use-case study; starting stacks and interaction traps, not a certification. -->

Status: study (2026-11-18). This is a decision aid for choosing a renderer
stack for a scene. It is not a quality certificate, a benchmark, or a promise
that any combination is production-safe. Measured claims stay in the linked
gate/report; cost is the qualitative class from
[`feature_manifest.md`](feature_manifest.md) unless a measured report is named.

Related inventories:

- [`feature_manifest.md`](feature_manifest.md) — what each feature owns and its
  dependency/cost class.
- [`gfx_feature_editor_map.md`](gfx_feature_editor_map.md) — where a feature is
  exposed in Basic/Advanced/Expert.
- [`reflection_pack.md`](reflection_pack.md) — reflection techniques and their
  known fidelity limits.
- [`rendering_backlog.md`](rendering_backlog.md) and
  [`ideas.md`](ideas.md) — measured gaps and open experiments.

## How to read this

A **recommended stack** is a starting point, not a preset mandate. “Avoid” means
a known interaction trap or unsupported composition, not a forbidden feature.
The **Evidence** column names the gate or fixture that should be consulted
before changing the row. If a row has no live gate, treat it as an authoring
hypothesis and record a new idea rather than presenting it as measured.

## Default posture: exact first, SSR/TAA as exceptions

SSR and TAA are not default quality switches. They are **situational tools**:
use them when the problem they solve is present and measured, not because a
quality preset has a slot for them.

| Feature | Default posture | Use when | Keep off / avoid when |
| --- | --- | --- | --- |
| **Planar reflection** | First choice for authored flat receivers | A floor, wall or mirror has a known plane and exact ownership matters | The receiver is curved, there is no stable plane, or the plane budget is exhausted |
| **Probe / IBL** | Default environment path | PBR metal, off-screen/curved reflections, or SSR misses | The scene has no meaningful environment and a local mirror is the subject |
| **SSR** | Off unless justified | An irregular receiver needs local parallax that probes/planar cannot provide, and the environment fallback and ownership rules are verified | A flat planar receiver already owns the reflection; the surface is transparent/refractive; multi-plane exact ownership would be violated; a screenshot-only gain does not justify the cost |
| **MSAA / FXAA / SSAA** | Default anti-aliasing choices | Edges need cleanup without temporal history | The 240p grid/console profile intends hard pixels and a specific composite |
| **TAA** | Off unless justified | The camera is slow, geometry is stable, velocity/motion vectors are valid, and convergence is measured | Fast motion, moving reflections without reactive history, 240p/pixel-grid presentation, or no velocity buffer |

The authoring rule is:

1. exact geometry/plane reflection where a plane exists;
2. probe/IBL environment where it does not;
3. SSR only as the irregular-receiver fallback;
4. TAA only as a stabilization pass for a shot that can converge.

**Shipped defaults (2026-11-18):** `gfx_editor`, `gfx_materials`, `art2`,
`aero`, `gfx_showcase` and `gfx_y2k` start with SSR off; `gfx_y2k` also starts
with TAA off. The live `--showcase` enables SSR only for its metal/irregular
receivers and leaves diffuse props out of the receiver set; `--showcase-y2k`
keeps it off. TAA is off by default in the showcase. `R`/`T` and
`GX_T_SSR`/`GX_T_TAA` remain explicit overrides. The reflection labs
(`gfx_reflection_lab`, `axis_mirrors_ssr`, `rgb_balls`) retain SSR so the
technique remains demonstrable. `test_gfx_feature_posture.py` pins the
preset/showcase/engine defaults.

The situation matrix below follows that order. A row that names SSR or TAA is
naming a qualified fallback, not a requirement.

## Situation matrix

| Situation | Recommended stack | Prerequisites | Avoid / caveat | Evidence |
| --- | --- | --- | --- | --- |
| **Studio / product turntable** | PBR with a measured metal response, IBL/procedural-sky environment, one key + one fill, planar ground reflection (SSR only for irregular receivers), normal/detail maps, restrained bloom, TAA only for a slow, stable camera | `ENABLE_ENV_AMBIENT`, a loaded sky/IBL source, a receiver plane or SSR-capable surface | Metal without environment light is black regardless of tint; SSR on rough/curved metal needs the env fallback; TAA cannot invent detail in a moving reflection without the reactive path | `pbr-check`, `material-maps-check`, `golden_teapot3.json`, `gx_logo_brushed_plate.json` |
| **Mirror hall / architectural interior** | Per-plane planar capture, exact planar ownership on receivers, env/probe fallback at grazing angles, optional reactive TAA, optional two-bounce for one floor | Planar receivers with authored normals/plane heights; `GFX_PLANAR_MAX` budget | Multi-plane receivers suppress the single-plane SSR composite; plane joins/moves invalidate history; two-bounce is one receiver and projective | `gfx-planar-material-check`, `axis_mirrors.json`, `mirror-check`, `temporal-check` |
| **Outdoor landscape / lake** | Procedural sky + IBL, CSM shadows, water with planar ownership first and SSR only for the irregular water case, height/volume fog, TAA only for a stable camera, optional god rays | Sun/sky authored; water bounds; fog mode chosen intentionally | `matchVoidColor` cannot match a procedural sky exactly; water and refractive surfaces do not receive the opaque-depth SSR composite; TAA sky needs the far-depth bypass | `sky-render-check`, `water-check`, `water-depth-tint-check`, `water-pool-check`, `fog-light-check`, `fog-volume` |
| **Retro 240p / cartridge** | 320x240 presentation, palette/dither, low-res textures, exact planar floor, bloom and diffraction used deliberately, TAA off in the console profile | gX-240 presentation path and cartridge profile | The pixel grid is the point; TAA/SSR stacks can erase it; bloom is not a substitute for material contrast | `console-shell-check`, `console-osd-check`, `console-ssaa`, `console-prism`, `--cartridge-y2k` |
| **Low-end / VRAM-constrained** | RT diet, lower MSAA, probe/env reflections, PBR-lite or Phong where appropriate, no SSR/TAA/SSGI unless measured | GL 3.3-safe targets; `ENABLE_RT_DIET`; smaller shadow maps | RT diet quantizes AO/SSGI/bloom on sharp specular edges; disabling TAA changes edge quality, not just cost | `gfx-rt-diet-check`, `glsl130-check`, `gfx-benchmark`, [`minimum_hardware.md`](minimum_hardware.md) |
| **LED / accent lighting** | Emissive LED points plus localized bloom: high extract threshold, modest blur/intensity, contrast with a darker fixture; close decorative point lights may use `ENABLE_LED_CLUSTER` so N lamps shade as one while authored lights stay editable | Authored emissive color/strength; bloom threshold/intensity set for the effect, not the whole frame; cluster only same-color, unshadowed, cookie-free point lights | Low threshold, wide blur or high intensity lifts the whole frame and makes the LED read as haze; light clustering does not merge emissive geometry or its bloom halos | `bloom-audit` emissive probe, `--ledrow`, `led-cluster-check`, `gfx-check-fast` bloom row |
| **Y2K / stylized showcase** | Emissive materials, glass/refraction, planar mirror floor, controlled bloom, rim light, fog, optional diffraction spikes | Authored preset; exact planar path for the mirror; tone-map/exposure discipline | SSR-free mirror is intentional in the console profile; piling bloom on emissives washes out the silhouette; glass owns its pixels through the forward path | `gfx_y2k.json`, `--showcase-y2k`, `glass-refraction-check`, `temporal-check` |
| **Glass / refraction display** | Forward refraction with color transmission, alpha blending, planar/env fallback around the glass, simple background contrast | `enableRefraction`, `refractiveIndex`, `colorTransmission`, optional `enableBlending` | Refractive and alpha-blended surfaces do not receive the opaque-depth SSR composite; depth/velocity ownership is the forward path's | `glass-refraction-check`, `axis_mirrors_ssr_glass.json`, `test_refraction_contract.py` |
| **Technical visualization / debug** | Depth/SSR/normal visualizers, plan/feature traces, scene audit, oracle modes, deterministic fixtures | Audit hooks and a copy of the scene; no beauty-default assumption | Diagnostic output is not an image-quality result; visualizers may bypass production composition | `gfx-scene-audit-check`, `oracle-path-check`, `oracle-hdr-check`, `feature-plan` |
| **Gameplay / physics sandbox** | Bounded water surface, ripple/footstep sources, simple collision materials, planar/SSR only when water is the subject | `--physics` scene, pool bounds, deterministic fixed dt for evidence | Water/refraction ownership differs from opaque models; ripple pools are bounded; heavy mirror stacks compete with simulation time | `physics-water-entry-check`, `water-footstep-check`, `water-wade-check` |
| **Title / frontend** | GUI palette/background layers, minimal 3D, intentional typography, no reflection stack by default | Frontend/title layout; UI theme | Logos/watermarks and UI clutter are outside the visual direction; title readability is the gate, not renderer feature count | `title-flow`, `gui-*`, [`frontend_design.md`](frontend_design.md) |

## Feature families and when they earn their cost

### Geometry and materials

- **PBR** — use for measured metals, coated surfaces and studio work. Phong is
  still appropriate for stylized or low-end surfaces where the metal response
  is not the subject.
- **Normal / height / detail maps** — use when the silhouette stays simple but
  the surface needs scale. Detail normal/height layers are for a molded mark
  over an independent brushed base; atlas faces need explicit scale/offset.
- **Parallax** — use on near-flat surfaces with a meaningful height map. The
  mode is per model; mode 2 adds self-shadow cost.
- **Terrain material blend** — use for authored macro variation, not as a
  substitute for geometry or lighting.
- **Decals** — use for local surface storytelling; baked decals are the
  cheaper path when the surface and camera are static.
- **Skinning / instancing** — use for character/rigid repetition. The
  instanced path is a separate render path; do not assume every per-model
  material feature follows it.

### Lighting

- **Sun + CSM** — the default outdoor key. Use point/spot shadows only where
  the local contact matters; the point-shadow array is a real budget.
- **Cookies** — use for motivated light shapes (windows, foliage, signage).
- **IBL / probes** — required for PBR metal and the fallback when screen-space
  reflection misses. A metal without an environment is black.
- **Emissive** — use for signage/neon; it is not a replacement for a light
  unless the scene is intentionally unlit.

### Reflections

- **Planar** — exact for authored flat receivers; the best choice for mirror
  halls and product floors. Costs one capture per unique plane, plus optional
  bounce.
- **SSR** — good for curved or irregular receivers where a plane does not
  exist; needs the environment fallback and correct ownership on transparent
  surfaces.
- **Probe / dynamic cubemap** — the fallback and the direct env path; not a
  substitute for a mirror when a mirror is the subject.
- **Two-bounce planar** — an opt-in approximation for one receiver; do not
  describe it as exact nesting.

### Atmosphere and post

- **Fog / volume fog** — use for depth separation and scale. Flat fog cannot
  reproduce a procedural-sky background by copying the clear color; the
  sky-aware policy is still open (GX-I086).
- **Bloom** — fake, thresholded bloom is appropriate for localized accents:
  LED points, neon tubes, small emissive fixtures. Keep the threshold high and
  the footprint small; if the whole scene lifts, the threshold/intensity/blur
  is wrong. Measured on the controlled showcase A/B (bloom 0 vs 6, all other
  effects off): global mean RGB shift `0.55/0.48/0.49`, 3.1% of pixels above
  Lab ΔE 2, 0% above ΔE 10, no clipping. Bloom is a local highlight lift, not a
  global grade.
- **God rays / lens flare / diffraction** — motivated camera effects; they
  should not be the only source of contrast.
- **TAA** — use for slow cameras and stable geometry. It is not a fix for
  moving reflected content, animated SDF history or a jittered/non-jittered
  mismatch; those need reactive history or explicit reset.
- **Motion blur / DOF / SSAO / GTAO / SSGI** — use when the scene has the
  corresponding motion/depth/contact problem. They compose; they do not all
  need to be on.

## Interaction traps

1. **Planar vs SSR ownership.** In a multi-plane scene, exact planar wins on
   planar receivers and the single-plane SSR composite is suppressed there.
   Single-plane scenes keep the additive SSR+planar contract.
2. **TAA and mirrors.** The mirror capture is unjittered against the stored
   mirror VP; moving reflected content is marked reactive so TAA does not
   accumulate a stale receiver image. This is a receiver-wide bypass, not
   exact reflected-hit velocity (GX-I088).
3. **Refraction and SSR.** Refractive/alpha-blended surfaces own their pixels;
   do not expect the opaque-depth SSR composite to paint them.
4. **Metal and IBL.** A PBR metal needs environment light; the environment
   fallback is part of the material, not an optional decoration.
5. **Detail maps and UVs.** A detail mark lives in base UV space. Atlas faces
   need scale/offset; a UV-less mesh needs generated UVs or the map samples one
   texel.
6. **Planar budget.** Six unique planes are the current budget; extra
   receivers are not captured (no plane-0 fallback) and log a warning.
7. **RT diet.** It is a VRAM trade, not a free quality toggle; sharp specular
   edges show quantization first.
8. **Console profile.** The 240p grid is intentional. TAA, SSR and high-res
   accumulation can destroy the look the profile is trying to preserve.

## Recipes

### Studio product shot

1. Start from `resources/tools/golden_teapot3.json` or
   `resources/tools/gx_logo_brushed_plate.json`.
2. Confirm `ENABLE_ENV_AMBIENT` and a procedural-sky/skybox source.
3. Use planar for a flat floor; SSR only if the receiver is curved.
4. Keep bloom restrained; use the normal/detail maps for surface scale.
5. Verify with `pbr-check` and `material-maps-check`.

### Mirror hall

1. Start from `resources/tools/axis_mirrors.json`.
2. Keep `GFX_PLANAR_MAX` at the authored budget; extra planes warn.
3. Use exact planar on flat receivers; leave SSR off on those receivers.
4. Enable reactive TAA only after checking `gfx-planar-material-check` and
   `temporal-check`.
5. Use two-bounce only when one floor is the subject; it is not a general
   multi-plane bounce.

### Lake / outdoor

1. Start from `--lake` for the forest-ringed water testbed.
2. Author sun/sky first; then choose fog mode and water ownership.
3. Keep water/refraction out of the opaque SSR composite path.
4. Verify `water-check`, `water-depth-tint-check`, `fog-light-check` and
   `sky-render-check`.

### Retro cartridge

1. Start from `--cartridge-y2k`.
2. Keep TAA off; use the intended SSAA/FXAA and 320x240 output.
3. Use the planar floor and SSR-free mirror contract.
4. Verify `console-shell-check`, `console-osd-check` and the cartridge rows.

### LED accent bloom

1. Start from `--ledrow` or a dark fixture with authored emissive LEDs.
2. Set a high bloom threshold (so only the LEDs extract), a small blur and an
   intensity that leaves the background/fixture unchanged.
3. Verify with the `bloom-audit` emissive probe and the `gfx-check-fast` bloom
   row; keep the changed-pixel footprint localized, not full-frame.
4. Do not combine low thresholds with high intensity or auto-exposure hunting.

### Low-end

1. Turn on `ENABLE_RT_DIET` and lower MSAA/shadow sizes.
2. Prefer probes/env over SSR/TAA/SSGI.
3. Use Phong or PBR-lite where the measured metal response is not the subject.
4. Verify `gfx-rt-diet-check`, `glsl130-check` and the reference benchmark.

## Open experiments

- Per-situation editor templates (Studio / Mirror hall / Lake / Retro /
  Low-end) with a visible cost/dependency summary (GX-I089).
- Basic quality templates: make “new scene” explicitly start with SSR/TAA off
  while keeping the opt-in lab rows (GX-I090 follow-up).
- Exact reflected-hit velocity/dual-source motion instead of the current
  receiver-wide reactive bypass (GX-I088).
- Per-plane SSR aux/depth and receiver F0/albedo response (GX-I081).
- Flat-sky fog endpoint (fixed 2026-11-19, `fog-sky-check`) and a
  direction-aware horizon blend for procedural/image skies (GX-I086).
- Triplanar/atlas authoring helper for detail maps (GX-I087).
- Measured cost bands per situation on the reference class, replacing the
  qualitative cost classes in this study.

## Non-claims

This study does not certify a feature combination, a frame rate, a GPU class,
or a release. Local gates are authoritative; do not infer a quality result
from a screenshot. No tag, push or release decision is implied by this file.
