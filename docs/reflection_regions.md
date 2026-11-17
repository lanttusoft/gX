# gX — Reflection/refraction render regions (GX-I065)

<!-- //ai: diagnostic tile-region ledger; no renderer default change. -->

Status: **diagnostic phase 1 implemented** (2026-11-17). Not a raymarch
renderer, not a pass scheduler, and not a replacement for the
reflection/refraction shaders. It is a screen-space ledger that groups tiles by
their ordered visible layer stack and source chain so planar reflections and
glass refraction can be tested together and checked against invariants.

## Model

A **virtual-ray set is a render region**: a screen-space tile mask whose tiles
share one visibility/transport state. A region records:

- the ordered layer stack, for example `[glass, mirror]`;
- the sources the stack requires (`planar`, `refraction`, `environment`,
  `scene`);
- the tile coverage, capture state and future transport envelopes (IOR,
  Fresnel, bounce budget, TIR).

A region is not one ray and not one pixel. `scripts/reflection_regions.py`
projects conservative AABBs of the visible models into tile centers, resolves
the stack by camera depth, and groups equal stacks.

## Mirror + glass ball

The checked-in fixture `resources/tools/gfx_reflection_regions.json` uses a
vertical mirror slab and a smaller glass sphere in front:

| Placement | Regions | Sources |
|---|---|---|
| centred | `M`, `G|M` | planar; refraction + planar |
| partially offset | `M`, `G|M`, `G` | planar; refraction + planar; refraction + environment |
| fully offset | `M`, `G` | planar; refraction + environment |

The gate creates the centred/offset variants from the same fixture, so the
camera and geometry stay deterministic.

## Usage

```bash
python3 scripts/reflection_regions.py \
  --preset resources/tools/gfx_reflection_regions.json \
  --out-dir /tmp/opencode/reflection_regions --format both

python3 scripts/reflection_regions.py --preset scene.json --strict
```

Options: `--width`, `--height`, `--tile` (default 1024×768, 32 px tiles),
`--format json|markdown|both`, `--strict` (nonzero on an invariant failure).
The output is `regions.json` and `regions.md`.

Source rules:

- mirror layer → `planar`;
- glass/refractive layer → `refraction`;
- glass over no solid → `environment`;
- opaque layer behind glass → `scene`.

Opaque-only tiles are reported as background; tiles with no layer are
uncovered. The tool is diagnostic and does not select passes.

## Invariants

- tile coverage partitions the viewport (covered + background + uncovered);
- planar source requires a mirror layer;
- refraction/environment require a glass layer;
- scene source requires an opaque layer;
- layer depth order is monotonic;
- source lists have no duplicates;
- deterministic JSON/Markdown for the same scene and camera.

## Gate

```bash
make reflection-regions-check
python3 scripts/reflection_regions_check.py
```

`reflection_regions_check.py` pins the placement matrix (3/2/2 regions), the
source chains, tile partition and byte-identical repeat. `make
reflection-regions-check` runs the 10 display-free unit tests first. It is
CPU-only and needs no display.

## Limits

- CPU AABB projection is conservative, not an exact sphere/plane silhouette.
- No per-pixel ray state, IOR/Fresnel/bounce evaluation, TIR or capture
  freshness yet.
- No editor overlay/panel or exact GPU object-ID/stencil masks yet.

## Roadmap

1. CPU ledger + mirror/glass matrix (this slice).
2. Editor preset/overlay/table and `GX_GFX_REFLECTION_LEDGER=1` dump.
3. GPU object-ID/stencil coverage, capture-generation/freshness fields.
4. Cornell-box fixture (red/green walls, mirror, glass sphere, area light) for
   combined planar + refraction + fallback coverage.
5. Transport envelopes and an authoritative/capture-ownership mode once the
   diagnostic ledger matches the renderer.

Related: GX-I061 (reflection ray/box known-answer), GX-I052 (transparency),
[reflection audit](reflection_audit_2026-11.md).
