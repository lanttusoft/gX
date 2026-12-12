# Preference harness (optician)

<!-- [ai: GX-I206] first slice; preference evidence only, never a default
     change or a quality certificate. -->

Status: **partial** (first slice and batch viewer implemented 2026-12-12).
The optician records blind pairwise preference trials and exposes
statistics/correlations over the trial store. It does not replace the numeric
gates, the oracle, or human review.

## Why

An image diff answers "what changed"; a preference trial answers "which is
better for this task." The optician uses a three-way answer:

- `1`: prefer lens 1;
- `x`: no meaningful difference;
- `2`: prefer lens 2.

`x` is a first-class outcome, not a tie and not a discarded vote. The mapping
from 1/2 to the actual A/B variant stays sealed until the verdict is recorded.

## Store

`scripts/optician.py` uses SQLite (stdlib) plus JSONL export. The first slice
stores:

- `captures`: path, SHA-256, kind, extent, duration, PTS hash, scene and
  feature JSON;
- `pairs`: A/B captures, feature label, A/B variant labels, context JSON;
- `trials`: pair, trial index, sealed `order_ab`, evaluator, mode, view mode,
  session, view directory, choice, confidence, reason, latency, timestamps.

Each trial gets a private `views/<trial>/lens1.*` and `lens2.*` independent
copy so the evaluator does not see the original A/B names and later source
changes cannot alter sealed evidence. The DB keeps the mapping. Source hashes
are rechecked before sealing and the stored capture path must still match.

## Commands

```bash
python3 scripts/optician.py --db build/optician/optician.sqlite \
  pair --a on.mp4 --b off.mp4 --feature taa \
  --a-variant on --b-variant off --context '{"scene":"showcase"}'

python3 scripts/optician.py --db build/optician/optician.sqlite \
  trials --pair pair_... --n 8 --evaluator agent:astra --mode agent --seed 1337

python3 scripts/optician.py --db build/optician/optician.sqlite \
  record --trial trial_... --choice x --confidence 0.8 --reason "indistinguishable"

python3 scripts/optician.py --db build/optician/optician.sqlite \
  report --pair pair_... --json

python3 scripts/optician.py --db build/optician/optician.sqlite \
  correlate --feature taa --group-by evaluator --json

python3 scripts/optician.py --db build/optician/optician.sqlite \
  export --out trials.jsonl

python3 scripts/optician.py --db build/optician/optician.sqlite \
  agent-prompt --pair pair_... --trial trial_... --out prompt/
```

`agent-prompt` writes a prompt and JSON schema with only the lens paths and
the allowed `1/x/2` choices; it never includes `order_ab`.

## Batch workflow

`scripts/optician_batch.py` wraps the store for a multi-pair session. A spec
creates a normal pair plus an identical-pair control:

```json
{
  "feature": "taa",
  "trials_per_pair": 4,
  "evaluator": "human:local",
  "mode": "human",
  "pairs": [
    {"a": "taa_on.mp4", "b": "taa_off.mp4",
     "a_variant": "on", "b_variant": "off",
     "context": {"scene": "showcase"}},
    {"a": "taa_on.mp4", "b": "taa_on.mp4",
     "control": "identical",
     "context": {"scene": "showcase"}}
  ]
}
```

```bash
python3 scripts/optician_batch.py --db build/optician/optician.sqlite \
  create --spec batch.json --out build/optician/batch_taa

python3 scripts/optician_batch.py --db build/optician/optician.sqlite \
  record --batch build/optician/batch_taa/batch.json --responses responses.json

python3 scripts/optician_batch.py --db build/optician/optician.sqlite \
  summary --batch build/optician/batch_taa/batch.json
```

`create` writes `index.html`, an offline 1/x/2 viewer with lens 1/lens 2
media and a `responses.json` download; the page never exposes `order_ab`, the
A/B variant labels, the control classification, the seed, pair/trial indices
or the original capture paths. The default shuffle seed is private random
data stored only in the operator DB; a user-supplied seed is also kept out of
the published manifest. It also writes per-trial `agent_prompt` files and
`agent_index.json`. The viewer stores answers in localStorage until the
response file is downloaded; the media live under the DB `views/` tree, so
open the batch in place or copy that tree too.

`record` requires an explicit non-null `1`/`x`/`2`, validates the whole
response set first and applies it in one SQLite transaction, so an invalid
later answer cannot leave earlier verdicts committed. The exact pair/trial
inventory is stored in SQLite; a manifest with missing or extra trials is
rejected rather than summarized. Partial answers are allowed and reported as
`unrecorded`; `--force` only replaces a directory with the regular
`.optician_batch` owner marker and matching manifest, never a symlinked
marker. `summary` reads pair/control membership and labels from the operator
DB, not the editable manifest, and separates normal pairs from the
identical-pair control. `make optician-batch-check` is the display-free gate.

## Statistics

Per pair:

- A/B/no-difference counts;
- A preference rate excluding `x`, with a Wilson 95% interval;
- no-difference rate;
- position-1/position-2 counts and rates by order;
- swapped-order consistency per evaluator/session.

Across pairs:

- feature/variant preference rates with Wilson intervals;
- grouping by evaluator, mode or scene context;
- batch summaries separating normal pairs from an identical-pair control;
- JSONL export for external analysis.

These are descriptive statistics. A correlation is observational unless the
feature assignment or trial order was randomized. Multiple feature scans need
multiple-comparison control; small samples stay inconclusive.

## TAA video first use

`make taa-video-check` captures the same 8-frame moving camera with TAA on and
off, validates both timelines/videos, requires matching camera poses and a
measurable TAA image change, then publishes a blind optician pair and an Astra
prompt. The model/human verdict is recorded with `record`; `report` unblinds
it. The existing `temporal-check` remains the numeric TAA stability gate.

## First real trial (2026-12-12)

Pair `pair_5effe2138ed2` compared TAA on/off from the 8-frame moving-camera
capture. Astra evaluated both orders:

- trial 1 (`order_ab=1`, lens 1 = TAA on): chose `1`, confidence `0.84`;
- trial 2 (`order_ab=0`, lens 1 = TAA off): chose `1`, confidence `0.84`.

The report is `a=1`, `b=1`, `x=0`, `position1=2`, `position2=0`,
`position1_rate=1.0`, swapped-order consistency `false`. The model preferred
position 1 in both orders, so the pair is **inconclusive** and the TAA
preference is not claimed. This is the harness working as intended: a
single-order result would have looked like a TAA win.

Next: run a randomized batch with the identical-pair control, a human
dogfooder and a different scene/model; the control separates position bias
from a real TAA preference.

## Guardrails

- Both variants must share camera, frame, extent, duration, PTS and display
  transform.
- No single trial changes a preset or default; use repeated, randomized
  trials and report uncertainty.
- Record capture provenance, hashes, evaluator/model identity and the sealed
  mapping. Human evaluator IDs should be pseudonymous. Source captures are
  hash-checked before sealing and copied, not hardlinked, into the view.
- Do not distribute the spec or operator DB with the evaluator bundle when a
  supplied seed could replay the order; the default seed is private. The DB
  also holds the exact batch inventory and control classification.
- Do not use the harness to certify aesthetic quality or to compare different
  content/cameras.
- The store lives under `build/`; the harness is Python-only and adds no
  engine payload.

## Open questions

- Optional in-engine overlay after the local HTML viewer.
- Evaluator identity and model-variant granularity.
- Mixed-effects or Bayesian aggregation once the trial volume justifies it.
- Pre-registered feature scans and held-out scenes for causal claims.
- Whether video trials need a synchronized wipe/flicker view in addition to
  side-by-side.
