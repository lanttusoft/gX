<!-- [ai: GX-I191 SDF matrix tutorial; matches the shipped 8x8 editor panel.] -->
# SDF node matrix — a short tutorial

This is a walkthrough for the **SDF node matrix** in the raymarch editor. The
reference tables remain in [Raymarch](raymarch.md#sdf-operation-node-matrix-first-phase).
This page is the “what do I click, in what order” version.

## The mental model

The matrix is an **8×8 workspace of 64 slots**, not a grid in world space.

- **Object** nodes are leaves. They point at one of the ordinary object slots
  (0–7) in the Objects panel.
- **Operation** nodes combine two nodes: A and B.
- One node is the **output** (`*` marks it).
- `output = -1` bypasses the graph and renders the normal independent-object
  union.
- Unreachable slots cost nothing; the CPU keeps only the reachable program.
- Links may point forward or backward, but the reachable graph must be acyclic
  and fit 32 runtime nodes.

The leaf object keeps its existing position, rotation, scale, material and
textures. The graph changes how those leaves are combined.

## First recipe: two spheres, smooth union

1. Open the GFX scene, then the **Ray** panel.
2. In **Objects**, make object `0` a sphere. Give it a position such as
   `(-1.0, 0.0, 6.0)` and a radius around `0.9`.
3. Make object `1` a second sphere at `(1.0, 0.0, 6.0)`.
4. Open **SDF node matrix**.
5. Select slot `00`. Set **operation** to `object`, then set
   **object slot** to `0`.
6. Select slot `01`. Set **operation** to `object`, **object slot** to `1`.
7. Select slot `02`. Set **operation** to `smooth union`, **input A** to `0`,
   **input B** to `1`.
8. Set **smoothness** to something visible, for example `0.35`.
9. Press **Use selected as output**. Slot `02` gets the `*`.
10. The status line should show `3/32 reachable nodes`. If it shows an error,
    read the message under the matrix; the scene falls back to independent
    objects until the graph is valid.

Drag **smoothness** up and down to see the bridge between the spheres. Smooth
operators smooth geometry; they do **not** blend materials. The winning leaf
material is used.

## Second recipe: cut a hole (portal)

This is the recipe behind the ring/portal look in the showcase screenshots.

1. In **Objects**, make object `0` a torus. Set ring radius and tube radius so
   it reads as a thick ring.
2. Make object `1` a sphere or a flattened box large enough to cover the torus
   hole.
3. In the matrix:
   - slot `00`: `object`, object slot `0` (the torus)
   - slot `01`: `object`, object slot `1` (the cutter)
   - slot `02`: **A minus B**, A=`0`, B=`1`
4. **Use selected as output** on slot `02`.
5. Move the cutter object until the opening is where you want it. The cut
   faces use A's material, so the torus keeps its authored look.

`A minus B` is exactly that order. If the result looks inverted, swap the
inputs; it is not a symmetric difference.

## Third recipe: repeat a pillar

1. Make object `0` a centered sphere or box.
2. Slot `00`: `object`, object slot `0`.
3. Slot `01`: **infinite repeat**, A=`0`.
4. Set **local period** to e.g. `(2.0, 0.0, 0.0)`. A zero period disables that
   axis. This produces a row along local X.
5. **Use selected as output** on slot `01`.

Phase-1 repeat restrictions:

- the input must be an **object node**, not a CSG group;
- only centered **sphere/box** primitives are supported;
- enabled periods must contain the primitive's full local extent;
- **finite repeat** counts copies on each side, so `1` means centers at
  `-1, 0, +1` (three copies), not one copy.

Use **infinite repeat** for an endless row and **finite repeat** when you need
a bounded count.

## Reference: what each control does

| Control | Meaning |
| --- | --- |
| `output (-1: bypass)` | Root node. `-1` renders the ordinary object union. |
| slot buttons | Select the node to edit; `*` marks the output. |
| `operation` | Empty, object, union, A minus B, intersection, smooth variants, infinite/finite repeat. |
| `input A` / `input B` | Node slots, not object slots (except for `object`). |
| `smoothness` | Blend distance for smooth operators. Zero is the ordinary operator. |
| `object slot` | Leaf object index 0–7. |
| `local period` | Repeat spacing per local axis; zero disables the axis. |
| `copies each side` | Finite-repeat count; inclusive, so `1` gives three centers. |
| **Use selected as output** | Makes the selected slot the root. |

## Common failures

| Symptom | Cause / fix |
| --- | --- |
| Scene shows independent objects | `output` is `-1`, the graph has a cycle, or a referenced node is empty. Read the error line. |
| “Empty” node cannot be referenced | Choose `object` or an operation for that slot first. |
| Repeat says it needs a sphere/box | Repeat accepts a centered sphere/box object leaf only. Convert the leaf or use a CSG operation instead. |
| Repeat looks stepped or jumps | Enabled periods are smaller than the primitive extent. Increase the period or shrink the primitive. |
| Cut result looks wrong | `A minus B` is not reversible; swap A/B. |
| Object deletion changed a node | Deleting an object remaps surviving leaf indices; a reference to the deleted object becomes invalid rather than silently retargeting. Re-select the leaf. |
| Save fails | The graph is invalid. Fix the error or set `output = -1`; invalid graphs are refused rather than saved. |

## Saving

- **Raymarch Save/Load** saves the standalone raymarch preset.
- **GFX preset Save** also embeds the active raymarch state as a `raymarch`
  section, so hybrid/GFX authoring keeps the graph, objects, lights, camera and
  textures together. Loading the GFX preset restores that section after the GFX
  fields.

For the full opcode/domain tables and JSON layout, see
[Raymarch — SDF operation/node matrix](raymarch.md#sdf-operation-node-matrix-first-phase).
