#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I206 — batch wrapper for the blind optician. One spec creates several
#   sealed pairs/trials, an offline HTML 1/x/2 viewer, per-trial agent prompts
#   and an identical-pair control; JSON responses are recorded into the same
#   SQLite store and summarized with position-bias/control statistics. The
#   shuffle seed and control classification stay in the operator store, never
#   in the published batch manifest. Preference evidence only; no default
#   change.
"""Create, record and summarize a blind optician batch."""

import argparse
import hashlib
import html
import json
import os
from pathlib import Path
import secrets
import shlex
import shutil
import sqlite3
import sys
import uuid
from urllib.parse import quote

import optician


SCHEMA_VERSION = 1
BATCH_FILE = "batch.json"
SUMMARY_FILE = "summary.json"
RECORDED_FILE = "recorded.json"
OWNER_FILE = ".optician_batch"
INVENTORY_PREFIX = "batch_inventory:"
CONTROL_IDENTICAL = "identical"
GENERATOR = "optician_batch"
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


def _integer(value):
    return isinstance(value, int) and not isinstance(value, bool)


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
    if not _integer(trials) or trials < 1 or trials > 64:
        raise BatchError("trials_per_pair must be 1..64")
    evaluator = spec.get("evaluator", "human:local")
    if not isinstance(evaluator, str) or not evaluator:
        raise BatchError("evaluator must be a non-empty string")
    mode = spec.get("mode", "human")
    if mode not in ("human", "agent", "synthetic"):
        raise BatchError("mode must be human, agent or synthetic")
    seed = spec.get("seed")
    if seed is None:
        seed = secrets.randbits(63)
    if not _integer(seed) or seed < 0:
        raise BatchError("seed must be a non-negative integer")
    view_mode = spec.get("view_mode", "side-by-side")
    if not isinstance(view_mode, str) or not view_mode:
        raise BatchError("view_mode must be a non-empty string")
    normalized = []
    seen = set()
    for index, pair in enumerate(pairs):
        if not isinstance(pair, dict):
            raise BatchError(f"pair {index} must be an object")
        a = pair.get("a")
        b = pair.get("b")
        if not isinstance(a, str) or not isinstance(b, str):
            raise BatchError(f"pair {index} needs a and b paths")
        a_path = Path(a).resolve()
        b_path = Path(b).resolve()
        for label, path in (("a", a_path), ("b", b_path)):
            if not path.is_file():
                raise BatchError(f"pair {index} {label} is missing: {path}")
        context = pair.get("context", {})
        if not isinstance(context, dict):
            raise BatchError(f"pair {index} context must be an object")
        control = pair.get("control")
        context_control = context.get("control")
        if control and context_control and control != context_control:
            raise BatchError(f"pair {index}: conflicting control declarations")
        control = control or context_control
        if control not in (None, CONTROL_IDENTICAL):
            raise BatchError(f"pair {index}: unsupported control {control!r}")
        if control == CONTROL_IDENTICAL:
            if optician.sha256_file(a_path) != optician.sha256_file(b_path):
                raise BatchError(
                    f"pair {index}: identical control media differ")
        for key in ("a_variant", "b_variant", "a_scene", "b_scene"):
            value = pair.get(key)
            if value is not None and not isinstance(value, str):
                raise BatchError(f"pair {index}: {key} must be text")
        for key in ("a_features", "b_features"):
            value = pair.get(key, {})
            if not isinstance(value, dict):
                raise BatchError(f"pair {index}: {key} must be an object")
        try:
            context_hash = canonical_hash(context)
        except (TypeError, ValueError) as error:
            raise BatchError(
                f"pair {index} context is not JSON-serializable") from error
        signature = (
            str(a_path), str(b_path), control, context_hash,
            pair.get("a_variant"), pair.get("b_variant"))
        if signature in seen:
            raise BatchError(f"pair {index} duplicates an earlier pair")
        seen.add(signature)
        normalized.append({
            "a": str(a_path),
            "b": str(b_path),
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
        "view_mode": view_mode,
        "pairs": normalized,
    }


def _owned_batch(out):
    marker = Path(out) / BATCH_FILE
    owner = Path(out) / OWNER_FILE
    if marker.is_symlink() or owner.is_symlink() \
            or not marker.is_file() or not owner.is_file():
        return False
    try:
        payload = json.loads(marker.read_text())
        owner_payload = json.loads(owner.read_text())
    except (OSError, json.JSONDecodeError):
        return False
    if not isinstance(payload, dict) or not isinstance(owner_payload, dict):
        return False
    batch_id = payload.get("batch_id")
    owner_id = owner_payload.get("batch_id")
    return payload.get("generator") == GENERATOR \
        and payload.get("schema_version") == SCHEMA_VERSION \
        and owner_payload.get("generator") == GENERATOR \
        and isinstance(batch_id, str) and bool(batch_id) \
        and batch_id == owner_id


def _database_path(database):
    row = database.execute("PRAGMA database_list").fetchone()
    if row is None or not row[2]:
        raise BatchError("batch requires a file-backed SQLite database")
    return Path(row[2]).resolve()


def prepare_output(database, spec, out, force):
    raw = Path(out)
    if raw.is_symlink():
        raise BatchError("refusing to use a symlinked batch directory")
    out = raw.resolve()
    database_path = _database_path(database)
    if out == database_path or database_path.is_relative_to(out):
        raise BatchError("batch output would contain the optician database")
    for pair in spec["pairs"]:
        for key in ("a", "b"):
            source = Path(pair[key]).resolve()
            if source == out or source.is_relative_to(out):
                raise BatchError(
                    f"batch output would contain input capture {source}")
    if out.exists():
        if not out.is_dir():
            raise BatchError(f"{out} is not a directory")
        if any(out.iterdir()):
            if not force:
                raise BatchError(f"{out} is not empty; use --force")
            if not _owned_batch(out):
                raise BatchError(
                    f"refusing to replace unrecognized directory {out}")
            shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)
    return out


def _media_tag(path):
    source = quote(Path(path).as_posix(), safe="/")
    if path.suffix.lower() in VIDEO_SUFFIXES:
        return (
            '<video controls loop muted playsinline preload="metadata">'
            f'<source src="{html.escape(source)}"></video>'
        )
    return (
        f'<img loading="lazy" src="{html.escape(source)}" alt="trial lens">'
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
let responses = {{}};
try {{
  responses = JSON.parse(localStorage.getItem(KEY) || "{{}}") || {{}};
  if (typeof responses !== "object" || Array.isArray(responses)) responses = {{}};
}} catch (error) {{ responses = {{}}; }}
function save() {{ try {{ localStorage.setItem(KEY, JSON.stringify(responses)); }} catch (error) {{}} }}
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
  save();
  render();
}}));
document.getElementById("clear").onclick = () => {{ responses = {{}}; save(); render(); }};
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


def _load_inventory(database, batch_id):
    row = database.execute(
        "SELECT value FROM meta WHERE key = ?",
        (INVENTORY_PREFIX + batch_id,)).fetchone()
    if row is None:
        raise BatchError(f"missing batch inventory for {batch_id}")
    try:
        inventory = json.loads(row["value"])
    except (TypeError, json.JSONDecodeError) as error:
        raise BatchError(f"invalid batch inventory for {batch_id}") from error
    if not isinstance(inventory, dict) \
            or inventory.get("schema_version") != SCHEMA_VERSION \
            or inventory.get("batch_id") != batch_id:
        raise BatchError(f"invalid batch inventory for {batch_id}")
    return inventory


def _validate_manifest(batch, inventory):
    if not isinstance(batch, dict) or batch.get("batch_id") != inventory["batch_id"]:
        raise BatchError("batch manifest does not match the operator inventory")
    for key in ("feature", "evaluator", "mode", "view_mode"):
        if batch.get(key) != inventory.get(key):
            raise BatchError(f"batch manifest {key} differs from the inventory")
    pairs = {}
    for pair in inventory.get("pairs") or []:
        if not isinstance(pair, dict) or not isinstance(pair.get("pair_id"), str):
            raise BatchError("invalid inventory pair")
        pairs[pair["pair_id"]] = pair
    trials = {}
    for trial in inventory.get("trials") or []:
        if not isinstance(trial, dict) or not isinstance(trial.get("trial_id"), str) \
                or trial.get("pair_id") not in pairs:
            raise BatchError("invalid inventory trial")
        if trial["trial_id"] in trials:
            raise BatchError("duplicate inventory trial")
        trials[trial["trial_id"]] = trial
    manifest_pairs = set()
    for pair in batch.get("pairs") or []:
        if not isinstance(pair, dict) or not isinstance(pair.get("pair_id"), str):
            raise BatchError("invalid batch pair")
        if pair["pair_id"] in manifest_pairs:
            raise BatchError("duplicate batch pair")
        manifest_pairs.add(pair["pair_id"])
    manifest_trials = {}
    for trial in batch.get("trials") or []:
        if not isinstance(trial, dict):
            raise BatchError("invalid batch trial")
        trial_id = trial.get("trial_id")
        pair_id = trial.get("pair_id")
        if not isinstance(trial_id, str) or pair_id not in manifest_pairs:
            raise BatchError("invalid batch trial")
        if trial_id in manifest_trials:
            raise BatchError("duplicate batch trial")
        manifest_trials[trial_id] = pair_id
    if manifest_pairs != set(pairs) or set(manifest_trials) != set(trials):
        raise BatchError("batch manifest is incomplete or has foreign trials")
    for trial_id, pair_id in manifest_trials.items():
        if trials[trial_id]["pair_id"] != pair_id:
            raise BatchError("batch manifest trial membership differs")
    return pairs, trials


def create_batch(database, spec, out, force=False):
    spec = validate_spec(spec)
    out = prepare_output(database, spec, out, force)
    database_path = _database_path(database)
    batch_id = "batch_" + uuid.uuid4().hex[:12]
    database.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
        (f"batch_seed:{batch_id}", str(spec["seed"])))
    pair_records = []
    inventory_pairs = []
    inventory_trials = []
    trial_records = []
    for index, pair in enumerate(spec["pairs"]):
        context = dict(pair["context"])
        context.update({"batch": batch_id, "pair_index": index})
        if pair["control"]:
            context["control"] = pair["control"]
        pair_id = optician.create_pair(
            database, pair["a"], pair["b"], spec["feature"],
            pair["a_variant"], pair["b_variant"], context,
            pair["a_scene"], pair["b_scene"],
            pair["a_features"], pair["b_features"])
        if pair["control"] == CONTROL_IDENTICAL:
            sealed = database.execute(
                "SELECT a.sha256 AS a_sha, b.sha256 AS b_sha "
                "FROM pairs p JOIN captures a ON a.id = p.a_capture "
                "JOIN captures b ON b.id = p.b_capture WHERE p.id = ?",
                (pair_id,)).fetchone()
            if sealed is None or sealed["a_sha"] != sealed["b_sha"]:
                database.execute("DELETE FROM pairs WHERE id = ?", (pair_id,))
                database.commit()
                raise BatchError(
                    f"pair {index}: identical control changed before sealing")
        rows = optician.create_trials(
            database, pair_id, spec["trials_per_pair"], spec["evaluator"],
            spec["mode"], spec["seed"] + index, spec["view_mode"])
        pair_records.append({"pair_id": pair_id})
        inventory_pairs.append({
            "pair_id": pair_id,
            "control": pair["control"],
        })
        for row in rows:
            inventory_trials.append({
                "trial_id": row["trial_id"],
                "pair_id": pair_id,
            })
            trial_records.append({
                "trial_id": row["trial_id"],
                "pair_id": pair_id,
                "lens1": row["lens1"],
                "lens2": row["lens2"],
                "choices": list(row["choices"]),
                "view_mode": row["view_mode"],
            })
    batch = {
        "generator": GENERATOR,
        "schema_version": SCHEMA_VERSION,
        "batch_id": batch_id,
        "feature": spec["feature"],
        "evaluator": spec["evaluator"],
        "mode": spec["mode"],
        "view_mode": spec["view_mode"],
        "created": optician.utc_now(),
        "pairs": pair_records,
        "trials": trial_records,
    }
    inventory = {
        "schema_version": SCHEMA_VERSION,
        "batch_id": batch_id,
        "feature": spec["feature"],
        "evaluator": spec["evaluator"],
        "mode": spec["mode"],
        "view_mode": spec["view_mode"],
        "pairs": inventory_pairs,
        "trials": inventory_trials,
    }
    database.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
        (INVENTORY_PREFIX + batch_id, json.dumps(inventory)))
    database.commit()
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
    (out / OWNER_FILE).write_text(json.dumps({
        "generator": GENERATOR,
        "batch_id": batch_id,
    }, indent=2) + "\n")
    (out / "README.md").write_text(f"""# Optician batch {batch_id}

Open `index.html`, compare lens 1 and lens 2 for each trial, choose `1`, `x`
or `2`, then download `responses.json`.

Record the answers into the store:

```bash
python3 scripts/optician_batch.py --db {shlex.quote(str(database_path))} \\
  record --batch {shlex.quote(str(out / BATCH_FILE))} \\
  --responses {shlex.quote(str(out / 'responses.json'))}
python3 scripts/optician_batch.py --db {shlex.quote(str(database_path))} \\
  summary --batch {shlex.quote(str(out / BATCH_FILE))}
```

The viewer never shows the sealed A/B order. `x` is a real outcome, not a tie.
""")
    return batch


def load_batch(path):
    batch = load_json(path)
    if not isinstance(batch, dict) \
            or batch.get("generator") != GENERATOR \
            or batch.get("schema_version") != SCHEMA_VERSION:
        raise BatchError("unsupported batch manifest")
    if not isinstance(batch.get("pairs"), list) or not batch["pairs"]:
        raise BatchError("batch has no pairs")
    if not isinstance(batch.get("trials"), list) or not batch["trials"]:
        raise BatchError("batch has no trials")
    return batch


def record_batch(database, batch, responses):
    if isinstance(responses, dict):
        responses = responses.get("responses")
    if not isinstance(responses, list):
        raise BatchError("responses must be a list")
    inventory = _load_inventory(database, batch["batch_id"])
    pairs, trials = _validate_manifest(batch, inventory)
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
        if item.get("choice") is None:
            raise BatchError(f"response {index}: choice is required")
        choice = optician.normalize_choice(item["choice"])
        confidence = item.get("confidence")
        if confidence is not None and (
                not isinstance(confidence, (int, float))
                or isinstance(confidence, bool)
                or not 0.0 <= confidence <= 1.0):
            raise BatchError(
                f"response {index}: confidence must be 0..1")
        reason = item.get("reason")
        if reason is not None and not isinstance(reason, str):
            raise BatchError(f"response {index}: reason must be text")
        row = database.execute(
            "SELECT t.choice, t.pair_id, p.context "
            "FROM trials t JOIN pairs p ON p.id = t.pair_id "
            "WHERE t.id = ?", (trial_id,)).fetchone()
        if row is None:
            raise BatchError(f"response {index}: missing trial {trial_id}")
        context = json.loads(row["context"] or "{}")
        if context.get("batch") != batch["batch_id"]:
            raise BatchError(
                f"response {index}: trial belongs to another batch")
        if row["pair_id"] not in pairs \
                or trials[trial_id]["pair_id"] != row["pair_id"]:
            raise BatchError(f"response {index}: trial membership mismatch")
        if row["choice"] is not None:
            raise BatchError(f"trial {trial_id} is already recorded")
        normalized.append((trial_id, choice, confidence, reason))
    recorded = optician.utc_now()
    try:
        database.execute("BEGIN IMMEDIATE")
        for trial_id, choice, confidence, reason in normalized:
            cursor = database.execute(
                "UPDATE trials SET choice = ?, confidence = ?, reason = ?, "
                "recorded = ? WHERE id = ? AND choice IS NULL",
                (choice, confidence, reason, recorded, trial_id))
            if cursor.rowcount != 1:
                raise BatchError(
                    f"trial {trial_id} changed while recording")
        database.commit()
    except Exception:
        database.rollback()
        raise
    return len(normalized)


def _aggregate(reports):
    a_wins = sum(report["a_wins"] for report in reports)
    b_wins = sum(report["b_wins"] for report in reports)
    indifferent = sum(report["no_difference"] for report in reports)
    decided = a_wins + b_wins
    total = decided + indifferent
    position1 = sum(report["position1"] for report in reports)
    position2 = sum(report["position2"] for report in reports)
    return {
        "a_wins": a_wins,
        "b_wins": b_wins,
        "no_difference": indifferent,
        "decided": decided,
        "a_preference": (a_wins / decided if decided else None),
        "a_wilson95": (optician.wilson(a_wins, decided) if decided else None),
        "no_difference_rate": (indifferent / total if total else None),
        "position1": position1,
        "position2": position2,
        "position1_rate": (position1 / (position1 + position2)
                           if position1 + position2 else None),
    }


def summarize(database, batch):
    inventory = _load_inventory(database, batch["batch_id"])
    pairs, trials = _validate_manifest(batch, inventory)
    reports = []
    for pair_id, pair in pairs.items():
        row = database.execute(
            "SELECT context FROM pairs WHERE id = ?", (pair_id,)).fetchone()
        if row is None:
            raise BatchError(f"missing batch pair {pair_id}")
        context = json.loads(row["context"] or "{}")
        if context.get("batch") != batch["batch_id"]:
            raise BatchError(f"pair {pair_id} belongs to another batch")
        trial_ids = [trial_id for trial_id, trial in trials.items()
                     if trial["pair_id"] == pair_id]
        report = optician.report_pair(database, pair_id, trial_ids)
        report["control"] = pair.get("control")
        report["pair_id"] = pair_id
        reports.append(report)
    controls = [report for report in reports if report["control"]]
    normal = [report for report in reports if not report["control"]]
    swapped = []
    for report in reports:
        for item in report["swapped_order"]:
            row = dict(item)
            row["pair_id"] = report["pair_id"]
            row["control"] = report["control"]
            swapped.append(row)
    return {
        "schema_version": SCHEMA_VERSION,
        "batch_id": inventory["batch_id"],
        "feature": inventory["feature"],
        "evaluator": inventory["evaluator"],
        "mode": inventory["mode"],
        "pairs": len(reports),
        "trials": len(batch["trials"]),
        "recorded": sum(report["recorded"] for report in reports),
        "unrecorded": sum(report["unrecorded"] for report in reports),
        "reports": reports,
        "noncontrol": _aggregate(normal),
        "controls": [_aggregate([report]) for report in controls],
        "control_aggregate": _aggregate(controls),
        "swapped_order": swapped,
    }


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
              f"position1={data['position1']} position2={data['position2']} "
              f"x_rate={data['no_difference_rate']}")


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
    database = None
    try:
        database = optician.connect(args.db)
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
            TypeError, KeyError, json.JSONDecodeError,
            sqlite3.Error) as error:
        print(f"OPTICIAN_BATCH: FAIL — {error}", file=sys.stderr)
        return 1
    finally:
        if database is not None:
            database.close()


if __name__ == "__main__":
    sys.exit(main())
