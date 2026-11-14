# Citations and external sources

<!-- //ai: central citation ledger seeded from docs/papers; GX-I038 use case. -->

Status: **citation ledger**, not a bibliography of copied code and not a
license inventory. A row records where an idea or claim came from, what it is
used for and how it may be discussed. The papers remain revision-specific
research notes, not peer-reviewed publications.

## Policy

- **A citation is not a license.** The rights to reuse code, shaders, figures,
  datasets or assets come from their license or permission, recorded in
  [`license/NOTICE.md`](../license/NOTICE.md) and
  [`license/provenance.json`](../license/provenance.json). A DOI here does not
  make a non-redistributable source shippable.
- Prefer the primary source: the paper, standard, vendor specification or
  author's own publication. Mark practitioner notes and secondary summaries as
  such rather than presenting them as peer-reviewed results.
- Link, do not copy. This ledger stores bibliographic metadata and short
  descriptions only. Do not paste copyrighted text, figures or tables.
- Quotes, if a paper needs one, stay short, attributed and clearly marked; the
  quotation policy is the same as [`docs/papers/README.md`](papers/README.md).
- Record the access date and the exact claim supported. A citation attached to
  a different claim is not evidence for the new one.
- The gate is `make paper-attribution-check`; it checks DOI syntax, paper
  sections, the AI marker, lineage links and ledger coverage. It does not fetch
  the network, validate the claim or replace a human/license review.
- Link rot is a maintenance issue: re-check a source before relying on it in a
  new paper or release note.

## Register

| Work | Identifier | Kind | Used by | Claim supported | Rights / quotation | Accessed |
| --- | --- | --- | --- | --- | --- | --- |
| Robert L. Cook and Kenneth E. Torrance, “A Reflectance Model for Computer Graphics,” *ACM Transactions on Graphics* 1(1):7–24, 1982 | <https://doi.org/10.1145/357290.357293> | primary | Paper 1, Paper 2 | Microfacet BRDF baseline used by the renderer/oracle comparison | Citation only; no text or figures copied; ACM terms | 2026-11-14 |
| Bruce Walter, Stephen R. Marschner, Hongsong Li and Kenneth E. Torrance, “Microfacet Models for Refraction through Rough Surfaces,” *EGSR 2007*, pp. 195–206 | <https://doi.org/10.2312/EGWR/EGSR07/195-206> | primary | Paper 1, Paper 2 | GGX distribution and the microfacet formulation used by gX | Citation only; no text or figures copied; Eurographics terms | 2026-11-14 |
| Christophe Schlick, “An Inexpensive BRDF Model for Physically-based Rendering,” *Computer Graphics Forum* 13(3):233–246, 1994 | <https://doi.org/10.1111/1467-8659.1330233> | primary | Paper 1, Paper 2 | Schlick Fresnel/geometry approximation used by the renderer | Citation only; no text or figures copied; Wiley terms | 2026-11-14 |
| Brian Karis, “High-Quality Temporal Supersampling,” *SIGGRAPH 2014 Advances in Real-Time Rendering in Games* course | <https://advances.realtimerendering.com/s2014/index.html> | primary (course notes) | Paper 1, Paper 2 | TAA history/variance-clipping context and velocity-buffer context | Citation only; course-note terms; no slides or figures copied | 2026-11-14 |
| J. H. Halton, “On the efficiency of certain quasi-random sequences of points in evaluating multi-dimensional integrals,” *Numerische Mathematik* 2:84–90, 1960 | <https://doi.org/10.1007/BF01386213> | primary | Paper 1 | Halton(2,3) jitter sequence used by the TAA/oracle path | Citation only; no text or figures copied; Springer terms | 2026-11-14 |
| Eric Veach, “Robust Monte Carlo Methods for Light Transport Simulation,” PhD thesis, Stanford University, 1997 | <https://graphics.stanford.edu/papers/veach_thesis/> | primary | Paper 1 | Monte Carlo light-transport and multiple-importance-sampling background | Citation only; thesis terms; no text or figures copied | 2026-11-14 |
| Takafumi Saito and Tokiichiro Takahashi, “Comprehensible Rendering of 3-D Shapes,” *ACM SIGGRAPH Computer Graphics* 24(4):197–206, 1990 | <https://doi.org/10.1145/97880.97901> | primary | Paper 2 | G-buffer/deferred-style separation of geometry attributes from shading | Citation only; no text or figures copied; ACM terms | 2026-11-14 |
| Inigo Quilez, “Raymarching Distance Fields” | <https://iquilezles.org/articles/raymarchingdf/> | practitioner reference | Paper 2 | Signed-distance raymarching formulation used as background | Citation only; author/article terms; no code copied | 2026-11-14 |

## Maintenance

- Add a row when a paper or release note makes a new external claim with a
  source; reuse an existing row when the source and claim are the same.
- Keep private or access-restricted metadata out of this public tree. Record
  only what is needed to find and evaluate the public source.
- The paper gate does not verify that a DOI resolves. The access date is the
  last manual check; re-check links when the paper or release is updated.
