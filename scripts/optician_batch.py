#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I206 — batch wrapper for the blind optician. One spec creates several
#   sealed pairs/trials, an offline HTML 1/x/2 viewer, per-trial agent prompts
#   and an identical-pair control; JSON responses are recorded into the same
#   SQLite store and summarized with position-bias/control statistics. It is
#   preference evidence only and never changes a default.
"""Create, record and summarize a blind optician batch."""

import argparse
import hashlib
import html
import json
import os
from pathlib import Path
import shutil
import sys
import uuid

import optician


SCHEMA_VERSION = 1
BATCH_FILE = "batch.json"
SUMMARY_FILE = "summary.json"
RECORDED_FILE = "recorded.json"
CONTROL_IDENTICAL = "identical"
VIDEO_SUFFIXES = optician.VIDEO_SUFFIXES


class BatchError(RuntimeError):
    pass


def load_json(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, json.JSONDecodeError) as error:
        raise BatchError(f"invalid {path}: {error}") from error


def canonical_hash(payload):
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def validate_spec(spec):
    if not isinstance(spec, dict):
        raise BatchError("spec must be an object")
    feature = spec.get("feature")
    if not isinstance(feature, str) or not feature:
        raise BatchError("feature is required")
    pairs = spec.get("pairs")
    if not isinstance(pairs, list) or not pairs:
        raise BatchError("pairs must be a non-empty list")
    trials = spec.get("trials_per_pair", 4)
    if not isinstance(trials, int) or trials < 1 or trials > 64:
        raise BatchError("trials_per_pair must be 1..64")
    evaluator = spec.get("evaluator", "human:local")
    mode = spec.get("mode", "human")
    if mode not in ("human", "agent", "synthetic"):
        raise BatchError("mode must be human, agent or synthetic")
    seed = spec.get("seed", 1337)
    if not isinstance(seed, int):
        raise BatchError("seed must be an integer")
    normalized = []
    for index, pair in enumerate(pairs):
        if not isinstance(pair, dict):
            raise BatchError(f"pair {index} must be an object")
        a = pair.get("a")
        b = pair.get("b")
        if not isinstance(a, str) or not isinstance(b, str):
            raise BatchError(f"pair {index} needs a and b paths")
        context = pair.get("context", {})
        if not isinstance(context, dict):
            raise BatchError(f"pair {index} context must be an object")
        control = pair.get("control") or context.get("control")
        if control not in (None, CONTROL_IDENTICAL):
            raise BatchError(f"pair {index}: unsupported control {control!r}")
        if control == CONTROL_IDENTICAL:
            if optician.sha256_file(a) != optician.sha256_file(b):
                raise BatchError(
                    f"pair {index}: identical control media differ")
        normalized.append({
            "a": a,
            "b": b,
            "a_variant": pair.get("a_variant"),
            "b_variant": pair.get("b_variant"),
            "a_scene": pair.get("a_scene"),
            "b_scene": pair.get("b_scene"),
            "a_features": pair.get("a_features", {}),
            "b_features": pair.get("b_features", {}),
            "context": context,
            "control": control,
        })
    return {
        "feature": feature,
        "trials_per_pair": trials,
        "evaluator": evaluator,
        "mode": mode,
        "seed": seed,
        "view_mode": spec.get("view_mode", "side-by-side"),
        "pairs": normalized,
    }


def _media_tag(path):
    path = Path(path)
    if path.suffix.lower() in VIDEO_SUFFIXES:
        return (
            '<video controls loop muted playsinline preload="metadata">'
            f'<source src="{html.escape(path.as_posix())}"></video>'
        )
    return (
        f'<img loading="lazy" src="{html.escape(path.as_posix())}" '
        'alt="trial lens">'
    )


def _relative(path, root):
    return Path(os.path.relpath(Path(path).resolve(), Path(root).resolve()))


def write_html(out, batch):
    cards = []
    for index, trial in enumerate(batch["trials"]):
        lens1 = _relative(trial["lens1"], out)
        lens2 = _relative(trial["lens2"], out)
        cards.append(f"""
<article class="trial" data-trial="{html.escape(trial['trial_id'])}">
  <h2>Trial {index + 1}</h2>
  <div class="row">
    <figure>{_media_tag(lens1)}<figcaption>lens 1</figcaption></figure>
    <figure>{_media_tag(lens2)}<figcaption>lens 2</figcaption></figure>
  </div>
  <div class="choices">
    <button data-trial="{html.escape(trial['trial_id'])}" data-choice="1">1 — prefer lens 1</button>
    <button data-trial="{html.escape(trial['trial_id'])}" data-choice="x">x — no meaningful difference</button>
    <button data-trial="{html.escape(trial['trial_id'])}" data-choice="2">2 — prefer lens 2</button>
  </div>
  <p class="status">not recorded</p>
</article>""")
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>gX optician batch {html.escape(batch['batch_id'])}</title>
<style>
body {{ font: 15px/1.45 system-ui, sans-serif; margin: 24px; background: #17181c; color: #eceae4; }}
.trial {{ border: 1px solid #3a3c44; border-radius: 10px; padding: 14px; margin: 18px 0; background: #202228; }}
.row {{ display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }}
figure {{ margin: 0; }} video, img {{ width: 100%; background: #000; border-radius: 6px; }}
figcaption {{ color: #b8b5ac; font-size: 13px; }}
.choices {{ display: flex; gap: 8px; flex-wrap: wrap; margin-top: 10px; }}
button {{ padding: 8px 12px; border-radius: 6px; border: 1px solid #555862; background: #2b2e36; color: #fff; cursor: pointer; }}
button.selected {{ background: #d5a84b; color: #1b1a17; border-color: #d5a84b; }}
.status {{ color: #9f9c93; font-size: 13px; }}
.toolbar {{ position: sticky; top: 0; background: #17181c; padding: 10px 0; z-index: 2; }}
</style></head><body>
<h1>gX optician batch</h1>
<p>Compare each pair. Answers are local until you download the responses file.</p>
<div class="toolbar"><button id="download">Download responses.json</button>
<button id="clear">Clear answers</button> <span id="progress"></span></div>
{''.join(cards)}
<script>
const BATCH = {json.dumps(batch['batch_id'])};
const KEY = "optician_batch_" + BATCH;
let responses = JSON.parse(localStorage.getItem(KEY) || "{{}}");
function render() {{
  document.querySelectorAll("button[data-trial]").forEach((button) => {{
    button.classList.toggle("selected", responses[button.dataset.trial] === button.dataset.choice);
  }});
  document.querySelectorAll("article[data-trial]").forEach((article) => {{
    const value = responses[article.dataset.trial];
    article.querySelector(".status").textContent = value ? "selected: " + value : "not recorded";
  }});
  document.getElementById("progress").textContent =
    Object.keys(responses).length + " / " + document.querySelectorAll("article[data-trial]").length + " trials";
}}
document.querySelectorAll("button[data-trial]").forEach((button) => button.addEventListener("click", () => {{
  responses[button.dataset.trial] = button.dataset.choice;
  localStorage.setItem(KEY, JSON.stringify(responses));
  render();
}}));
document.getElementById("clear").onclick = () => {{ responses = {{}}; localStorage.removeItem(KEY); render(); }};
document.getElementById("download").onclick = () => {{
  const payload = {{responses: Object.entries(responses).map(([trial_id, choice]) => ({{trial_id, choice}}))}};
  const blob = new Blob([JSON.stringify(payload, null, 2) + "\\n"], {{type: "application/json"}});
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = "responses.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}};
render();
</script></body></html>
"""
    (out / "index.html").write_text(page)


def create_batch(database, spec, out, force=False):
    spec = validate_spec(spec)
    out = Path(out).resolve()
    if out.exists() and any(out.iterdir()):
        if not force:
            raise BatchError(f"{out} is not empty; use --force")
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)
    batch_id = "batch_" + uuid.uuid4().hex[:12]
    pair_records = []
    trial_records = []
    for index, pair in enumerate(spec["pairs"]):
        context = dict(pair["context"])
        context.update({"batch": batch_id, "pair_index": index})
        if pair["control"]:
            context["control"] = pair["control"]
        pair_id = optician.create_pair(
            database, pair["a"], pair["b"], spec["feature"],
            pair["a_variant"], pair["b_variant"], context,
            pair.get("a_scene"), pair.get("b_scene"),
            pair.get("a_features"), pair.get("b_features"))
        rows = optician.create_trials(
            database, pair_id, spec["trials_per_pair"], spec["evaluator"],
            spec["mode"], spec["seed"] + index, spec["view_mode"])
        pair_records.append({
            "pair_id": pair_id,
            "index": index,
            "control": pair["control"],
            "context": context,
            "trials": len(rows),
        })
        for row in rows:
            trial_records.append({
                "trial_id": row["trial_id"],
                "pair_id": pair_id,
                "pair_index": index,
                "index": row["index"],
                "lens1": row["lens1"],
                "lens2": row["lens2"],
                "choices": list(row["choices"]),
                "view_mode": row["view_mode"],
            })
    batch = {
        "schema_version": SCHEMA_VERSION,
        "batch_id": batch_id,
        "feature": spec["feature"],
        "evaluator": spec["evaluator"],
        "mode": spec["mode"],
        "seed": spec["seed"],
        "spec_sha256": canonical_hash(spec),
        "created": optician.utc_now(),
        "pairs": pair_records,
        "trials": trial_records,
    }
    (out / BATCH_FILE).write_text(json.dumps(batch, indent=2) + "\n")
    write_html(out, batch)
    prompt_index = {}
    for trial in trial_records:
        prompt_dir = out / "prompts" / trial["trial_id"]
        optician.agent_prompt(
            database, trial["pair_id"], trial["trial_id"], prompt_dir)
        prompt_index[trial["trial_id"]] = str(prompt_dir / "prompt.md")
    (out / "agent_index.json").write_text(json.dumps({
        "batch_id": batch_id,
        "feature": spec["feature"],
        "prompts": prompt_index,
        "choices": list(optician.CHOICES),
    }, indent=2) + "\n")
    (out / "responses.example.json").write_text(json.dumps({
        "responses": [
            {"trial_id": trial["trial_id"], "choice": "1|x|2",
             "confidence": 0.0, "reason": ""}
            for trial in trial_records
        ]
    }, indent=2) + "\n")
    (out / "README.md").write_text(f"""# Optician batch {batch_id}

Open `index.html`, compare lens 1 and lens 2 for each trial, choose `1`, `x`
or `2`, then download `responses.json`.

Record the answers into the store:

```bash
python3 scripts/optician_batch.py --db {database.execute("PRAGMA database_list").fetchone()[2]} \\
  record --batch {out / BATCH_FILE} --responses responses.json
python3 scripts/optician_batch.py --db {database.execute("PRAGMA database_list").fetchone()[2]} \\
  summary --batch {out / BATCH_FILE}
```

The viewer never shows the sealed A/B order. `x` is a real outcome, not a tie.
""")
    return batch


def load_batch(path):
    batch = load_json(path)
    if batch.get("schema_version") != SCHEMA_VERSION:
        raise BatchError("unsupported batch schema")
    if not isinstance(batch.get("trials"), list) or not batch["trials"]:
        raise BatchError("batch has no trials")
    return batch


def record_batch(database, batch, responses):
    if isinstance(responses, dict):
        responses = responses.get("responses")
    if not isinstance(responses, list):
        raise BatchError("responses must be a list")
    trials = {row["trial_id"] for row in batch["trials"]}
    seen = set()
    normalized = []
    for index, item in enumerate(responses):
        if not isinstance(item, dict):
            raise BatchError(f"response {index} must be an object")
        trial_id = item.get("trial_id")
        if trial_id not in trials:
            raise BatchError(f"response {index}: unknown trial {trial_id}")
        if trial_id in seen:
            raise BatchError(f"response {index}: duplicate trial {trial_id}")
        seen.add(trial_id)
        choice = optician.normalize_choice(item.get("choice"))
        row = database.execute(
            "SELECT choice FROM trials WHERE id = ?", (trial_id,)).fetchone()
        if row is None:
            raise BatchError(f"response {index}: missing trial {trial_id}")
        if row["choice"] is not None:
            raise BatchError(f"trial {trial_id} is already recorded")
        confidence = item.get("confidence")
        if confidence is not None and not isinstance(
                confidence, (int, float)):
            raise BatchError(f"response {index}: confidence must be numeric")
        reason = item.get("reason")
        if reason is not None and not isinstance(reason, str):
            raise BatchError(f"response {index}: reason must be text")
        normalized.append((trial_id, choice, confidence, reason))
    for trial_id, choice, confidence, reason in normalized:
        optician.record_trial(
            database, trial_id, choice, confidence, reason)
    return len(normalized)


def _aggregate(reports):
    a_wins = sum(report["a_wins"] for report in reports)
    b_wins = sum(report["b_wins"] for report in reports)
    indifferent = sum(report["no_difference"] for report in reports)
    decided = a_wins + b_wins
    total = decided + indifferent
    return {
        "a_wins": a_wins,
        "b_wins": b_wins,
        "no_difference": indifferent,
        "decided": decided,
        "a_preference": (a_wins / decided if decided else None),
        "a_wilson95": (optician.wilson(a_wins, decided) if decided else None),
        "no_difference_rate": (indifferent / total if total else None),
        "position1": sum(report["position1"] for report in reports),
        "position2": sum(report["position2"] for report in reports),
    }


def summarize(database, batch):
    reports = []
    for pair in batch["pairs"]:
        report = optician.report_pair(database, pair["pair_id"])
        report["control"] = pair.get("control")
        report["pair_index"] = pair["index"]
        reports.append(report)
    controls = [report for report in reports if report["control"]]
    normal = [report for report in reports if not report["control"]]
    result = {
        "schema_version": SCHEMA_VERSION,
        "batch_id": batch["batch_id"],
        "feature": batch["feature"],
        "evaluator": batch["evaluator"],
        "mode": batch["mode"],
        "pairs": len(reports),
        "trials": len(batch["trials"]),
        "recorded": sum(report["recorded"] for report in reports),
        "unrecorded": sum(report["unrecorded"] for report in reports),
        "reports": reports,
        "noncontrol": _aggregate(normal),
        "controls": [_aggregate([report]) for report in controls],
        "control_aggregate": _aggregate(controls),
        "swapped_order": [
            item for report in reports for item in report["swapped_order"]
        ],
    }
    return result


def print_summary(result, as_json):
    if as_json:
        print(json.dumps(result, indent=2))
        return
    print(f"OPTICIAN_BATCH: batch={result['batch_id']} "
          f"pairs={result['pairs']} trials={result['trials']} "
          f"recorded={result['recorded']} unrecorded={result['unrecorded']}")
    for label, data in (("noncontrol", result["noncontrol"]),
                        ("control", result["control_aggregate"])):
        if data["decided"] + data["no_difference"] == 0:
            continue
        interval = data["a_wilson95"]
        print(f"  {label}: a={data['a_wins']} b={data['b_wins']} "
              f"x={data['no_difference']} "
              f"preference={data['a_preference']} "
              f"wilson95={interval} "
              f"position1={data['position1']} position2={data['position2']}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=optician.DEFAULT_DB)
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create")
    create.add_argument("--spec", type=Path, required=True)
    create.add_argument("--out", type=Path, required=True)
    create.add_argument("--force", action="store_true")
    record = sub.add_parser("record")
    record.add_argument("--batch", type=Path, required=True)
    record.add_argument("--responses", type=Path, required=True)
    summary = sub.add_parser("summary")
    summary.add_argument("--batch", type=Path, required=True)
    summary.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    database = optician.connect(args.db)
    try:
        if args.command == "create":
            batch = create_batch(
                database, load_json(args.spec), args.out, args.force)
            print(json.dumps({
                "batch_id": batch["batch_id"],
                "pairs": len(batch["pairs"]),
                "trials": len(batch["trials"]),
                "html": str(Path(args.out) / "index.html"),
            }, indent=2))
        elif args.command == "record":
            batch = load_batch(args.batch)
            responses = load_json(args.responses)
            count = record_batch(database, batch, responses)
            recorded = {
                "batch_id": batch["batch_id"],
                "recorded": count,
                "at": optician.utc_now(),
            }
            (Path(args.batch).parent / RECORDED_FILE).write_text(
                json.dumps(recorded, indent=2) + "\n")
            print(json.dumps(recorded, indent=2))
        else:
            batch = load_batch(args.batch)
            result = summarize(database, batch)
            (Path(args.batch).parent / SUMMARY_FILE).write_text(
                json.dumps(result, indent=2) + "\n")
            print_summary(result, args.json)
        return 0
    except (BatchError, optician.OpticianError, OSError, ValueError,
            json.JSONDecodeError) as error:
        print(f"OPTICIAN_BATCH: FAIL — {error}", file=sys.stderr)
        return 1
    finally:
        database.close()


if __name__ == "__main__":
    sys.exit(main())
