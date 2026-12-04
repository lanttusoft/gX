# Evidence and confidence manifest

<!-- //ai: GX-I036/GX-I039 claim-level evidence and confidence contract. -->

Status: opt-in pilot (2026-11-10). This is a reporting layer over existing
evidence, not a new gate, proof source or release authority.

## Purpose

A claim is useful only when its evidence is named. The manifest records:

- the claim and its scope;
- each evidence item, its verification level, direction, weight, source,
  independence and freshness;
- derived **confidence** and **volatility**;
- an optional **significance** score, kept separate from confidence.

It indexes existing evidence such as gate logs, proof inventory entries,
`gates.toml` families, evidence stamps, visual captures and external sources.
It does not replace them, and a high confidence never promotes a claim past a
failing gate or proof.

## Claims are not evidence levels

The verification levels are **evidence kinds**, not logical implications. A
`formal` item is strong evidence for the model it proves; it does not
automatically prove a `gate` claim about the C implementation, a different
hardware scope or a weaker statement with a different quantifier.

Explicit claim-to-claim implications would be a separate graph. The canonical
example is **strong Goldbach ⇒ weak Goldbach**: if every even `n > 2` is the
sum of two primes, then every odd `n > 5` is the sum of three primes, because
`n − 3` is even and greater than 2. The edge needs its own argument, and scope
matters: a finite strong-Goldbach check up to `N` supports weak Goldbach only
up to `N + 3`, not the unbounded claim. Evidence for weak Goldbach never
upgrades strong Goldbach. gX does not implement this graph today; the idea is
recorded as GX-I055 in [`ideas.md`](ideas.md).

The complement is a **cycle check**: the implication graph must be a directed
acyclic graph. A self-edge or any cycle (`A ⇒ B ⇒ C ⇒ A`) is circular
reasoning, not support, even if every node has evidence attached. The future
`--check` path should reject unknown targets, duplicate claim IDs, self-edges
and cycles, and should report the actual cycle path. Independent corroboration
belongs in separate evidence items; it must not be encoded as mutual
implication.

## Validation graphs and oracles

A second graph records **validation dependencies**: which artifact is used as
the reference for which other artifact. It must also be acyclic. The safe shape
is:

```text
analytic / published spec / known-answer constant
        -> CPU oracle
        -> GPU output
```

Not:

```text
CPU oracle -> GPU output -> CPU oracle
```

A CPU oracle may validate GPU output, but GPU output must not validate the CPU
oracle. Every oracle chain must terminate in an independent ground; a chain
that closes on itself is circular reasoning even when the two sides agree.
Shared fixtures or shared code are correlation, not a cycle, but they must be
marked dependent and discounted. A CPU implementation that mirrors the shader
source is a differential/source-correspondence model, not an independent
oracle: it can catch divergence but shares the formula assumptions. Model that
as a diamond (`formula -> CPU model -> GPU`, `formula -> GPU`), not a cycle,
and discount the correlation. The `independent` flag alone does not replace an
acyclic grounding check.

## Modal claims

“Can” and “must” are different claims. A single successful configuration is a
**possibility** witness:

```text
◇ P   P holds in at least one declared world
```

A complete result over every world in the declared set can support:

```text
□ P   P holds in every declared world
```

One pass never proves `□ P`; a complete matrix proves it only relative to the
declared hardware/driver/OS/configuration set. The accessibility relation must
be stated before using a named modal system:

- **K** — no frame conditions; safest default with an explicit world set.
- **T** — reflexive: `□P -> P` because the actual world is accessible.
- **S4** — reflexive and transitive; useful for version/driver chains.
- **S5** — equivalence; every world sees every other; a strong claim.
- **D** — serial; deontic “obligation implies permission,” not a hardware fact.

Do not infer `∀x □P(x)` from `□∀x P(x)` or the reverse; world quantifiers and
object quantifiers do not commute. Modality organizes claims; it does not
replace gates, licenses or the evidence manifest. This is recorded as GX-I057
in [`ideas.md`](ideas.md); no modal checker is implemented.

## Verification levels

The level caps the weight an item may claim:

| Level | Cap | Meaning |
| --- | ---: | --- |
| `claimed` | 10 | assertion only |
| `implemented` | 25 | code exists but is not yet verified |
| `compiles` | 35 | build/compile evidence |
| `unit` | 55 | unit or contract test |
| `external` | 60 | primary external source, DOI/arXiv/URL |
| `gate` | 70 | focused gate or scene smoke |
| `visual` | 75 | reviewed screenshot or capture |
| `reproducible` | 85 | deterministic/reproducible artifact |
| `formal` | 100 | kernel-checked proof plus statement-fidelity audit |

A weight must not exceed its level cap. Lower weights are allowed.

## Direction and weight

Each item is `for`, `against` or `neutral`.

- Raw weights are summed per direction for transparency.
- Effective weight discounts dependent/correlated sources (`×0.5`) and stale
  inputs (`×0.5`). The report shows both raw and effective weights.
- **Aggregate cap:** effective weights are summed per level and direction, then
  capped at that level's weight cap. Ten `claimed` items cannot exceed the
  `claimed` cap of 10, so they cannot outweigh one `formal` item of 100.
- Counts show breadth; weights show strength.
- Neutral items are counted and their effective weight is reported, but they
  do not enter the formula.

## Derived confidence and volatility

Let `F` and `A` be the effective for/against weights.

```text
confidence = 100 × (F − A) / (F + A)     # signed −100…+100
volatility = 100 × 2 × min(F, A) / (F + A)  # 0…100
```

Special states:

| State | Meaning |
| --- | --- |
| `not-assessed` | confidence `null`, volatility `null`; no assessment made |
| `passive-zero` | assessed, no effective for/against **or neutral** weight; confidence 0, volatility 0 |
| `neutral-only` | assessed, only neutral evidence; confidence 0, volatility 0, neutral weight reported |
| `balanced-low` | `F ≈ A` but total weight below the 50-point active-zero floor |
| `active-zero` | `F ≈ A` and total weight at least 50; confidence 0, high volatility |
| `positive` / `negative` | net weighted support / opposition |

`null` is not passive 0. A claim explicitly assessed as having no evidence is
passive 0; a claim nobody has assessed is null. Neutral evidence is not the
same as no evidence. Active zero requires a minimum total weight, so two tiny
opposing items do not masquerade as substantial contention. The summary table
reports total and neutral weight so confidence can be read with its mass.

## Schematic

```json
{
  "schema": 1,
  "claims": [
    {
      "id": "example",
      "claim": "What is being claimed",
      "assessed": true,
      "significance": 40,
      "evidence": [
        {
          "level": "gate",
          "direction": "for",
          "weight": 60,
          "artifact": "build/evidence/gate.log",
          "independent": true,
          "fresh": true,
          "note": "named gate result"
        }
      ]
    }
  ]
}
```

Derived `confidence` and `volatility` must **not** be stored in the manifest;
the tool computes them. `assessed: false` requires an empty evidence list.

## Usage

```bash
python3 scripts/evidence_manifest.py --check --manifest path.json
python3 scripts/evidence_manifest.py --check --check-links --manifest path.json
python3 scripts/evidence_manifest.py --manifest path.json          # Markdown
python3 scripts/evidence_manifest.py --json --manifest path.json   # JSON
make evidence-manifest-check
```

`make evidence-manifest-check` validates the example manifest, checks its local
artifact paths, and runs the contract tests.

## Link validation

`--check-links` resolves path-like artifacts against the repository root, then
the manifest directory. Missing local paths fail the check. External URLs,
DOIs, arXiv identifiers and free-form labels are reported as external/label
entries but are not fetched or upgraded to gate evidence. The check validates
links, not freshness: a present file can still be stale, and a `fresh` flag
remains a manual claim.

## Limits

- Confidence is a report for attention and review, not a merge/release
  decision or a substitute for a failing gate.
- Weights are assigned by a person/agent and need review; the tool validates
  range/caps, not honesty.
- Significance (impact/priority) is a separate 0–100 axis. Do not conflate it
  with confidence.
- Evidence links can rot; local path existence is checked, but external/visual
  items and file freshness still need revalidation.
- The manifest does not prove absence of unknown counter-evidence.
