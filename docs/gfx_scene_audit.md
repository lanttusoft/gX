# gX — GFX editor scene audit

<!-- //ai: tooling-tier classifier/overlap detector for saved editor scenes. -->

`scripts/gfx_scene_audit.py` is a CPU-only classifier and conservative
overlap detector for scenes saved by the GFX editor. It reads the same preset
JSON the editor writes (File > Save preset, or `GX_GFX_PRESET_SAVE=...` in a
headless run), so any authored editor scene can be inspected without launching
the renderer. The editor also has a native **Scene audit** panel for the live
scene; both use the same classification/finding vocabulary.

## Usage

```bash
python3 scripts/gfx_scene_audit.py --preset resources/tools/gfx_editor.json \
  --out-dir /tmp/opencode/gfx_scene_audit --format both
python3 scripts/gfx_scene_audit.py --scene scene.json --strict
python3 scripts/gfx_scene_audit.py --preset a.json b.json --format json
```

`--strict` exits nonzero only for a high-severity finding (a missing model,
a transparent intersection or a non-finite transform). One input writes
`scene_audit.json` and `scene_audit.md`; several inputs write
`<stem>.audit.json` and `<stem>.audit.md`.

To inspect the live editor scene, save it first:

```bash
DISPLAY=:1 GX_NO_SETTINGS_SAVE=1 GX_SKIP_TESTS=1 GX_FRAMES=3 \
  GX_GFX_PRESET_SAVE=/tmp/opencode/live_editor.json \
  ./build/gX_build --gfx --gfx-editor --screenWidth 1024 --screenHeight 768
python3 scripts/gfx_scene_audit.py --preset /tmp/opencode/live_editor.json
```

`GX_GFX_PRESET_SAVE` saves at frame 3; File > Save preset writes the same
schema. No private assets are needed.

## Live editor panel

Open **Scene → Scene audit** (Advanced UI tier). The panel classifies the live
models/lights/cameras/decals/emitters, reports overlaps/containment/duplicates,
missing bounds, planar/SSR/mirror conflicts and object diagnostics, and offers
**Log audit report**. The live panel computes bounds through
`gX_RendererGFX_Layout_WorldAABB`, so it sees the current transforms without a
save. It does not change the scene.

The same pass is available headlessly for gates and issue reports:

```bash
DISPLAY=:1 GX_NO_SETTINGS_SAVE=1 GX_SKIP_TESTS=1 GX_FRAMES=12   GX_GFX_PRESET_LOAD=resources/tools/gfx_editor.json   GX_GFX_SCENE_AUDIT=1 GX_GFX_SCENE_AUDIT_FRAME=8   ./build/gX_build --gfx --gfx-editor --screenWidth 1024 --screenHeight 768
```

`GX_GFX_SCENE_AUDIT=1` emits `GFX_SCENE_AUDIT_LIVE` and per-finding
`GFX_SCENE_AUDIT_LIVE_FINDING` lines. The default audit frame is 8 so async GLB
loads have settled; override it with `GX_GFX_SCENE_AUDIT_FRAME`. Set
`GX_GFX_SCENE_AUDIT_BOUNDS=1` to log each model's local and world AABB. The
panel is read-only.

## Classification

| Object | Classification |
|---|---|
| model | material classes (`opaque`, `pbr`, `emissive`, `alpha-test`, `blended`, `refractive`, `blend-enabled-opaque`), shadow caster, post-capture, reflection roles |
| light | type (directional/point/spot), brightness, shadow casting |
| camera | position and target |
| decal | size, normal, alpha, texture index, lifetime |
| emitter | active, rate, life, speed, spread |
| water | pool center/half-size, plane height, refraction/depth-tint flags |

Shadow classification follows `gfx_shadow_caster()`: a refractive model at
shader quality >=1, or a blended model with opacity < 0.999, is post-capture
and does not cast an opaque shadow. Reflection roles distinguish planar, SSR,
environment, non-planar, balanced, mirror-pair and exclusion flags; they do
not assume SSR needs a planar capture.

## Findings

| Severity | Kinds |
|---|---|
| high | `missing-model-asset`, `transparent-intersection`, `non-finite-transform` |
| medium | `model-overlap`, `coplanar-surfaces`, `multi-plane-planar`, `mirror-pair-count`, `unknown-model-bounds`, `instance-count-clamped`, `reflection-normal-zero`, `decal-size`, `decal-normal-zero`, `zero-scale` |
| low | `contained-model`, `duplicate-placement`, `planar-receiver-ssr`, `light-enclosed-by-caster`, `camera-inside-model`, `emitter-zero-rate`, `alpha-cutoff-range` |

`multi-plane-planar` now fires only when the distinct receiver planes exceed
the engine's six-plane capture budget; each supported plane is captured
independently and `axis_mirrors.json` is the five-plane regression fixture.

These are authoring diagnostics, not engine admission. A contained prop or a
light inside a lamp shade may be intentional; the tool reports the AABB fact
and leaves the severity policy to review. Existing showcase scenes contain
deliberate surface contacts, so do not run `--strict` on every public preset
without reading the findings.

## Method and limits

- Bounds are conservative world-space AABBs. GLB/glTF node transforms and
  POSITION accessors are applied (parent/child TRS, accessor min/max or
  decoded positions); OBJ vertex bounds are read directly. Other formats have
  no bounds and skip spatial checks.
- Scene placement uses the same `S*R*T` multiply order and field layout as
  `gX_RendererGFX_Layout_WorldAABB` and `gX_RendererGFX_Model_WorldMatrix`.
  A multi-axis synthetic scene pins the result against that engine math.
- AABB overlap is not an OBB or triangle intersection. A rotated mesh can
  report an overlap its triangles do not have. Use the synthetic cube controls
  in the tests for pair logic and treat real-scene findings as leads.
- Skinned models use their bind-pose accessor bounds; the animated pose can
  exceed them.
- Missing optional model fields use the engine defaults: `receiveSSR` true,
  `blendOpacity` 0.5, reflection plane height -1, alpha cutoff 0.5 and
  shader quality 0.
- The report is deterministic: object order and JSON/Markdown rendering are
  stable for the same scene.

## Gates

```bash
make gfx-scene-audit-check
python3 scripts/gfx_scene_audit_check.py
make gfx-scene-live-audit-check
```

`gfx_scene_audit_check.py` audits the real editor preset, asserts a clean
scene (no high findings or warnings, bounded models), checks a synthetic
`model-overlap` medium and a transparent intersection high (including
`--strict` exit 1), proves all six object kinds are classified, and requires
byte-identical JSON/Markdown across runs. It launches no engine and needs no
display. `gfx_scene_live_audit_check.py` drives the editor's live panel/trace:
the real editor scene is clean, a synthetic cube overlap is medium, a blended
intersection is high, and repeat runs are identical. The static tool's matrix
was 131/131 at `1d41ea1`, 1,708.2 s wall / 3,378.1 s gate time (AUDIT_CACHE=0,
no retries); the live-panel slice passed 132/132 at `ad94db2`, 1,702.7 s
wall / 3,367.2 s gate time (AUDIT_CACHE=0, no retries).
