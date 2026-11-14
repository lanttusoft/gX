# Research papers — style and attribution contract

<!-- //ai: citation and attribution contract for docs/papers. -->

Status: **research notes**, not peer-reviewed publications. Each paper is a
tree-specific engineering report; its measurements and gate results belong to
the engine revision described in the paper, not to every later revision.

## Required sections

Every paper should carry, in this order or equivalent:

1. **Status/date** — what was measured, on which tree or engine version; note
   that results are revision-specific.
2. **Thesis**
3. **Design / evidence / gates**
4. **Non-goals**
5. **References** — author, title, venue/year, DOI where one exists, and a
   stable URL otherwise; state what each reference is used for.
6. **Code and asset lineage** — adapted code, shaders, assets and their
   licenses; link [`license/NOTICE.md`](../../license/NOTICE.md) and
   [`license/provenance.json`](../../license/provenance.json).
7. **AI assistance** — a `<!-- //ai: ... -->` marker near the top and a short
   statement of what AI assisted with, who owns the claims and what was not
   independently reviewed.
8. **Reproduction** — the focused gate commands and capture conditions.

## Citation rules

- Prefer the primary source (paper, standard, vendor specification) over a
  tutorial or blog.
- Use a DOI URL (`https://doi.org/...`) when the work has one. For course
  notes, theses and articles without a DOI, use a stable author/project URL.
- Cite only what the paper actually uses. A bibliography entry is not a claim
  that the code was copied; code lineage is a separate section.
- Do not add private gameX paths, story material or access-restricted notes to
  the public tree.
- When a claim is measured in this tree, cite the gate and the tree revision,
  not a general authority.

## Code lineage

Public algorithms and formulations are cited. Adapted code, shaders or assets
need the same treatment as any other resource: a compatible license, a
`license/NOTICE.md` entry and (for assets) a `license/provenance.json` entry.
A citation does not replace a license.

## AI assistance

AI-assisted drafting is allowed under [`docs/ai_policy.md`](../ai_policy.md).
The marker is required; the author of record owns the claims, the license and
the review. “AI-assisted” does not mean “verified” — the gates and the
author's review are the evidence.

## Papers

- [Paper 1 — The Rasterizer's Oracle](paper_1_oracle.md)
- [Paper 2 — Terrain belongs in the G-buffer](paper_2_gbuffer_terrain.md)

## Citation ledger

Every DOI used by a paper must also appear in
[`docs/citations.md`](../citations.md), with the work, primary/secondary kind,
the claim it supports, the rights/quotation note and the access date. The
ledger is a finding aid, not a license: redistribution rights are recorded in
[`license/NOTICE.md`](../../license/NOTICE.md) and
[`license/provenance.json`](../../license/provenance.json).

`make paper-attribution-check` enforces the mechanical contract: required
sections, the `Status` and `//ai` markers, DOI syntax, ledger coverage, paper
index links and the lineage links. It does not fetch the network or validate
the truth of a claim.
