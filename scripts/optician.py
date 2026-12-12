#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I206 — blind optician preference harness. Lens 1 vs lens 2 with `x`
#   for no meaningful difference. Trials, sealed order, evaluator identity and
#   capture provenance are stored in SQLite; reports expose counts, Wilson
#   intervals, position bias, swapped-order consistency and feature
#   correlations. It records preference evidence, never a default change.
"""Blind 1/x/2 preference trials with statistics and correlation reports."""

import argparse
import hashlib
import json
import math
from pathlib import Path
import random
import shutil
import sqlite3
import subprocess
import sys
import uuid
from datetime import datetime, timezone

from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "build" / "optician" / "optician.sqlite"
CHOICES = ("1", "x", "2")
VIDEO_SUFFIXES = (".mp4", ".webm", ".mov", ".mkv")
SCHEMA_VERSION = 1
Z95 = 1.959963984540054


class OpticianError(RuntimeError):
    pass


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def connect(path):
    path = Path(path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    database = sqlite3.connect(str(path))
    database.row_factory = sqlite3.Row
    database.execute("PRAGMA journal_mode=WAL")
    database.execute("PRAGMA foreign_keys=ON")
    database.executescript(
        """
        CREATE TABLE IF NOT EXISTS meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS captures (
            id TEXT PRIMARY KEY,
            path TEXT NOT NULL,
            sha256 TEXT NOT NULL,
            kind TEXT NOT NULL,
            width INTEGER,
            height INTEGER,
            duration REAL,
            pts_hash TEXT,
            scene TEXT,
            features TEXT,
            created TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS pairs (
            id TEXT PRIMARY KEY,
            a_capture TEXT NOT NULL,
            b_capture TEXT NOT NULL,
            feature TEXT NOT NULL,
            a_variant TEXT,
            b_variant TEXT,
            context TEXT,
            created TEXT NOT NULL,
            FOREIGN KEY(a_capture) REFERENCES captures(id),
            FOREIGN KEY(b_capture) REFERENCES captures(id)
        );
        CREATE TABLE IF NOT EXISTS trials (
            id TEXT PRIMARY KEY,
            pair_id TEXT NOT NULL,
            trial_index INTEGER NOT NULL,
            order_ab INTEGER NOT NULL,
            evaluator TEXT NOT NULL,
            mode TEXT NOT NULL,
            choice TEXT,
            confidence REAL,
            reason TEXT,
            latency_ms INTEGER,
            view_mode TEXT,
            session TEXT,
            view_dir TEXT,
            created TEXT NOT NULL,
            recorded TEXT,
            FOREIGN KEY(pair_id) REFERENCES pairs(id)
        );
        """
    )
    database.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES('schema_version', ?)",
        (str(SCHEMA_VERSION),))
    database.commit()
    return database


def probe_media(path):
    path = Path(path)
    if not path.is_file():
        raise OpticianError(f"missing capture {path}")
    suffix = path.suffix.lower()
    if suffix in VIDEO_SUFFIXES:
        ffprobe = shutil.which("ffprobe")
        if not ffprobe:
            raise OpticianError("ffprobe is required for video pairs")
        result = subprocess.run(
            [ffprobe, "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height,duration,nb_frames",
             "-of", "json", str(path)],
            capture_output=True, text=True, check=False)
        if result.returncode != 0:
            raise OpticianError(
                f"ffprobe failed for {path}: {result.stderr[-300:]}")
        streams = json.loads(result.stdout or "{}").get("streams", [])
        if not streams:
            raise OpticianError(f"no video stream in {path}")
        stream = streams[0]
        frames = subprocess.run(
            [ffprobe, "-v", "error", "-select_streams", "v:0",
             "-show_entries", "frame=pts_time", "-of", "csv=p=0", str(path)],
            capture_output=True, text=True, check=False)
        pts = [line.strip() for line in frames.stdout.splitlines()
               if line.strip()]
        pts_hash = hashlib.sha256("\n".join(pts).encode()).hexdigest()
        return {
            "kind": "video",
            "width": int(stream.get("width", 0)),
            "height": int(stream.get("height", 0)),
            "duration": float(stream.get("duration", 0.0) or 0.0),
            "pts_hash": pts_hash,
        }
    try:
        with Image.open(path) as image:
            width, height = image.size
    except OSError as error:
        raise OpticianError(f"unreadable capture {path}: {error}") from error
    return {"kind": "image", "width": width, "height": height,
            "duration": None, "pts_hash": None}


def capture_id(database, path, scene=None, features=None):
    path = Path(path).resolve()
    digest = sha256_file(path)
    identifier = "cap_" + digest[:16]
    row = database.execute(
        "SELECT id, path, sha256 FROM captures WHERE id = ?",
        (identifier,)).fetchone()
    if row is not None:
        stored = Path(row["path"])
        if not stored.is_file() or sha256_file(stored) != row["sha256"]:
            raise OpticianError(
                f"registered capture changed on disk: {stored}")
        return identifier
    info = probe_media(path)
    database.execute(
        "INSERT INTO captures(id, path, sha256, kind, width, height, "
        "duration, pts_hash, scene, features, created) "
        "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (identifier, str(path), digest, info["kind"], info["width"],
         info["height"], info["duration"], info["pts_hash"], scene,
         json.dumps(features or {}, sort_keys=True), utc_now()))
    return identifier


def create_pair(database, a, b, feature, a_variant=None, b_variant=None,
                context=None, a_scene=None, b_scene=None,
                a_features=None, b_features=None):
    a_id = capture_id(database, a, a_scene, a_features)
    b_id = capture_id(database, b, b_scene, b_features)
    pair_id = "pair_" + uuid.uuid4().hex[:12]
    database.execute(
        "INSERT INTO pairs(id, a_capture, b_capture, feature, a_variant, "
        "b_variant, context, created) VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
        (pair_id, a_id, b_id, feature, a_variant, b_variant,
         json.dumps(context or {}, sort_keys=True), utc_now()))
    database.commit()
    return pair_id


def _view_link(source, target):
    #ai: GX-I206 — copy into a sealed view. Independent copies keep the
    #    original on/off name out of the evaluator view and stay immutable if
    #    the source path is later overwritten.
    shutil.copy2(source, target)


def create_trials(database, pair_id, count, evaluator, mode, seed,
                  view_mode="side-by-side"):
    pair = database.execute(
        "SELECT * FROM pairs WHERE id = ?", (pair_id,)).fetchone()
    if pair is None:
        raise OpticianError(f"unknown pair {pair_id}")
    a = database.execute(
        "SELECT * FROM captures WHERE id = ?", (pair["a_capture"],)).fetchone()
    b = database.execute(
        "SELECT * FROM captures WHERE id = ?", (pair["b_capture"],)).fetchone()
    if a is None or b is None:
        raise OpticianError(f"pair {pair_id} has missing captures")
    for label, capture in (("a", a), ("b", b)):
        source = Path(capture["path"])
        if not source.is_file() \
                or sha256_file(source) != capture["sha256"]:
            raise OpticianError(
                f"pair {pair_id} {label} capture changed before sealing")
    if count < 1:
        raise OpticianError("trial count must be positive")
    rng = random.Random(seed)
    orders = [1, 0] * (count // 2)
    if count % 2:
        orders.append(rng.randint(0, 1))
    rng.shuffle(orders)
    database_path = Path(database.execute(
        "PRAGMA database_list").fetchone()[2]).resolve()
    views_root = database_path.parent / "views" / pair_id
    views_root.mkdir(parents=True, exist_ok=True)
    session = "session_" + uuid.uuid4().hex[:10]
    rows = []
    for index, order_ab in enumerate(orders):
        trial_id = "trial_" + uuid.uuid4().hex[:12]
        view_dir = views_root / trial_id
        view_dir.mkdir(parents=True, exist_ok=True)
        first, second = (a, b) if order_ab else (b, a)
        first_path = view_dir / ("lens1" + Path(first["path"]).suffix)
        second_path = view_dir / ("lens2" + Path(second["path"]).suffix)
        _view_link(first["path"], first_path)
        _view_link(second["path"], second_path)
        if sha256_file(first_path) != first["sha256"] \
                or sha256_file(second_path) != second["sha256"]:
            shutil.rmtree(view_dir, ignore_errors=True)
            raise OpticianError(
                f"pair {pair_id} view copy did not match its capture")
        database.execute(
            "INSERT INTO trials(id, pair_id, trial_index, order_ab, "
            "evaluator, mode, view_mode, session, view_dir, created) "
            "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (trial_id, pair_id, index, order_ab, evaluator, mode,
             view_mode, session, str(view_dir), utc_now()))
        rows.append({
            "trial_id": trial_id,
            "pair_id": pair_id,
            "index": index,
            "lens1": str(first_path),
            "lens2": str(second_path),
            "choices": list(CHOICES),
            "view_mode": view_mode,
        })
    database.commit()
    return rows


def normalize_choice(value):
    if value is None:
        raise OpticianError("choice must be 1, x or 2 (got null)")
    text = str(value).strip().lower()
    if not text:
        raise OpticianError("choice must be 1, x or 2 (got empty)")
    if text in ("1", "lens 1", "lens1"):
        return "1"
    if text in ("2", "lens 2", "lens2"):
        return "2"
    if text in ("x", "same", "none", "equal", "no difference",
                "no-difference", "no_diff"):
        return "x"
    raise OpticianError(f"choice must be 1, x or 2 (got {value!r})")


def record_trial(database, trial_id, choice, confidence=None, reason=None,
                 latency_ms=None):
    trial = database.execute(
        "SELECT * FROM trials WHERE id = ?", (trial_id,)).fetchone()
    if trial is None:
        raise OpticianError(f"unknown trial {trial_id}")
    if trial["choice"] is not None:
        raise OpticianError(f"trial {trial_id} already recorded")
    normalized = normalize_choice(choice)
    if confidence is not None and not (0.0 <= confidence <= 1.0):
        raise OpticianError("confidence must be between 0 and 1")
    if latency_ms is not None and latency_ms < 0:
        raise OpticianError("latency_ms must be non-negative")
    database.execute(
        "UPDATE trials SET choice = ?, confidence = ?, reason = ?, "
        "latency_ms = ?, recorded = ? WHERE id = ?",
        (normalized, confidence, reason, latency_ms, utc_now(), trial_id))
    database.commit()
    return normalized


def wilson(wins, total, z=Z95):
    if total <= 0:
        return None
    p = wins / total
    denominator = 1.0 + z * z / total
    centre = (p + z * z / (2.0 * total)) / denominator
    margin = (z * math.sqrt(
        p * (1.0 - p) / total + z * z / (4.0 * total * total))
        / denominator)
    return (max(0.0, centre - margin), min(1.0, centre + margin))


def report_pair(database, pair_id, trial_ids=None):
    pair = database.execute(
        "SELECT * FROM pairs WHERE id = ?", (pair_id,)).fetchone()
    if pair is None:
        raise OpticianError(f"unknown pair {pair_id}")
    if trial_ids is None:
        trials = database.execute(
            "SELECT * FROM trials WHERE pair_id = ? ORDER BY trial_index",
            (pair_id,)).fetchall()
    else:
        identifiers = list(trial_ids)
        if not identifiers:
            trials = []
        else:
            marks = ",".join("?" for _ in identifiers)
            trials = database.execute(
                f"SELECT * FROM trials WHERE pair_id = ? "
                f"AND id IN ({marks}) ORDER BY trial_index",
                (pair_id, *identifiers)).fetchall()
    a_wins = b_wins = indifferent = unrecorded = 0
    position1 = position2 = 0
    by_order = {0: {"position1": 0, "position2": 0},
                1: {"position1": 0, "position2": 0}}
    physical = {}
    for trial in trials:
        choice = trial["choice"]
        if choice is None:
            unrecorded += 1
            continue
        order = int(trial["order_ab"])
        if choice == "x":
            indifferent += 1
        elif (choice == "1" and order == 1) or (choice == "2" and order == 0):
            a_wins += 1
        else:
            b_wins += 1
        if choice == "1":
            position1 += 1
            by_order[order]["position1"] += 1
        elif choice == "2":
            position2 += 1
            by_order[order]["position2"] += 1
        key = (trial["evaluator"], trial["session"])
        physical.setdefault(key, []).append((order, choice))
    decided = a_wins + b_wins
    rate = (a_wins / decided) if decided else None
    interval = wilson(a_wins, decided) if decided else None
    x_rate = (indifferent / (decided + indifferent)
              if decided + indifferent else None)
    consistency = []
    for (evaluator, session), rows in physical.items():
        by_order_rows = {}
        for order, choice in rows:
            by_order_rows.setdefault(order, []).append(choice)
        if 0 in by_order_rows and 1 in by_order_rows:
            first = by_order_rows[1][0]
            second = by_order_rows[0][0]
            same = (first == second == "x") or (
                first != "x" and second != "x"
                and ((first == "1" and second == "2")
                     or (first == "2" and second == "1")))
            consistency.append({
                "evaluator": evaluator,
                "session": session,
                "consistent": bool(same),
                "order_ab": first,
                "order_ba": second,
            })
    return {
        "pair_id": pair_id,
        "feature": pair["feature"],
        "a_variant": pair["a_variant"],
        "b_variant": pair["b_variant"],
        "recorded": decided + indifferent,
        "unrecorded": unrecorded,
        "a_wins": a_wins,
        "b_wins": b_wins,
        "no_difference": indifferent,
        "a_preference": rate,
        "a_wilson95": interval,
        "no_difference_rate": x_rate,
        "position1": position1,
        "position2": position2,
        "position1_rate": (position1 / (position1 + position2)
                           if position1 + position2 else None),
        "by_order": by_order,
        "swapped_order": consistency,
    }


def correlate(database, feature, group_by="none"):
    rows = database.execute(
        "SELECT p.*, t.* FROM pairs p JOIN trials t ON t.pair_id = p.id "
        "WHERE p.feature = ? AND t.choice IS NOT NULL", (feature,)).fetchall()
    groups = {}
    for row in rows:
        context = json.loads(row["context"] or "{}")
        if group_by == "evaluator":
            key = row["evaluator"]
        elif group_by == "mode":
            key = row["mode"]
        elif group_by == "scene":
            key = str(context.get("scene", "unknown"))
        else:
            key = "all"
        bucket = groups.setdefault(key, {
            "group": key,
            "feature": feature,
            "a_variant": row["a_variant"],
            "b_variant": row["b_variant"],
            "a_wins": 0,
            "b_wins": 0,
            "no_difference": 0,
        })
        choice = row["choice"]
        order = int(row["order_ab"])
        if choice == "x":
            bucket["no_difference"] += 1
        elif (choice == "1" and order == 1) or (choice == "2" and order == 0):
            bucket["a_wins"] += 1
        else:
            bucket["b_wins"] += 1
    result = []
    for bucket in groups.values():
        decided = bucket["a_wins"] + bucket["b_wins"]
        bucket["decided"] = decided
        bucket["a_preference"] = (bucket["a_wins"] / decided
                                  if decided else None)
        bucket["a_wilson95"] = (wilson(bucket["a_wins"], decided)
                                if decided else None)
        total = decided + bucket["no_difference"]
        bucket["no_difference_rate"] = (bucket["no_difference"] / total
                                        if total else None)
        result.append(bucket)
    result.sort(key=lambda item: item["group"])
    return result


def export_jsonl(database, out):
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    rows = database.execute(
        "SELECT t.*, p.feature, p.a_variant, p.b_variant, p.context, "
        "a.path AS a_path, b.path AS b_path "
        "FROM trials t JOIN pairs p ON p.id = t.pair_id "
        "JOIN captures a ON a.id = p.a_capture "
        "JOIN captures b ON b.id = p.b_capture "
        "ORDER BY t.created, t.trial_index").fetchall()
    with out.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(dict(row), sort_keys=True) + "\n")
    return len(rows)


def agent_prompt(database, pair_id, trial_id, out_dir):
    trial = database.execute(
        "SELECT * FROM trials WHERE id = ? AND pair_id = ?",
        (trial_id, pair_id)).fetchone()
    if trial is None:
        raise OpticianError(f"unknown trial {trial_id} for {pair_id}")
    view_dir = Path(trial["view_dir"])
    lens1 = next(view_dir.glob("lens1.*"), None)
    lens2 = next(view_dir.glob("lens2.*"), None)
    if lens1 is None or lens2 is None:
        raise OpticianError(f"trial {trial_id} has no lens views")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    prompt = (
        "# Optician trial\n\n"
        "Compare the two captures and choose one answer:\n\n"
        "- `1`: prefer lens 1\n"
        "- `x`: no meaningful difference\n"
        "- `2`: prefer lens 2\n\n"
        f"- lens 1: `{lens1}`\n"
        f"- lens 2: `{lens2}`\n\n"
        "Use the media, not filenames or ordering. Return JSON:\n\n"
        "```json\n"
        '{"choice": "1" | "x" | "2", "confidence": 0.0, '
        '"reason": "short explanation"}\n'
        "```\n"
    )
    (out_dir / "prompt.md").write_text(prompt)
    (out_dir / "prompt.json").write_text(json.dumps({
        "trial_id": trial_id,
        "pair_id": pair_id,
        "lens1": str(lens1),
        "lens2": str(lens2),
        "choices": list(CHOICES),
        "response_schema": {
            "choice": list(CHOICES),
            "confidence": "0..1",
            "reason": "string",
        },
    }, indent=2) + "\n")
    return out_dir / "prompt.md"


def print_report(report, as_json):
    if as_json:
        print(json.dumps(report, indent=2))
        return
    interval = report["a_wilson95"]
    rate = report["a_preference"]
    print(f"OPTICIAN: pair={report['pair_id']} feature={report['feature']} "
          f"a={report['a_variant']} b={report['b_variant']}")
    print(f"  recorded={report['recorded']} unrecorded={report['unrecorded']} "
          f"a={report['a_wins']} b={report['b_wins']} "
          f"x={report['no_difference']}")
    if rate is not None:
        print(f"  a_preference={rate:.4f} wilson95="
              f"[{interval[0]:.4f}, {interval[1]:.4f}] "
              f"x_rate={report['no_difference_rate']:.4f}")
    print(f"  position1={report['position1']} position2={report['position2']}")
    for row in report["swapped_order"]:
        print(f"  swapped {row['evaluator']}: consistent={row['consistent']}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    sub = parser.add_subparsers(dest="command", required=True)

    pair = sub.add_parser("pair")
    pair.add_argument("--a", type=Path, required=True)
    pair.add_argument("--b", type=Path, required=True)
    pair.add_argument("--feature", required=True)
    pair.add_argument("--a-variant")
    pair.add_argument("--b-variant")
    pair.add_argument("--context", default="{}")
    pair.add_argument("--a-scene")
    pair.add_argument("--b-scene")
    pair.add_argument("--a-features", default="{}")
    pair.add_argument("--b-features", default="{}")

    trials = sub.add_parser("trials")
    trials.add_argument("--pair", required=True)
    trials.add_argument("--n", type=int, default=4)
    trials.add_argument("--evaluator", default="human:local")
    trials.add_argument("--mode", choices=("human", "agent", "synthetic"),
                        default="human")
    trials.add_argument("--seed", type=int, default=1337)
    trials.add_argument("--view-mode", default="side-by-side")

    record = sub.add_parser("record")
    record.add_argument("--trial", required=True)
    record.add_argument("--choice")
    record.add_argument("--confidence", type=float)
    record.add_argument("--reason")
    record.add_argument("--latency-ms", type=int)
    record.add_argument("--from-json", type=Path)

    report = sub.add_parser("report")
    report.add_argument("--pair", required=True)
    report.add_argument("--json", action="store_true")

    correlation = sub.add_parser("correlate")
    correlation.add_argument("--feature", required=True)
    correlation.add_argument("--group-by", default="none",
                             choices=("none", "evaluator", "mode", "scene"))
    correlation.add_argument("--json", action="store_true")

    export = sub.add_parser("export")
    export.add_argument("--out", type=Path, required=True)

    prompt = sub.add_parser("agent-prompt")
    prompt.add_argument("--pair", required=True)
    prompt.add_argument("--trial", required=True)
    prompt.add_argument("--out", type=Path, required=True)

    args = parser.parse_args(argv)
    try:
        database = connect(args.db)
        if args.command == "pair":
            context = json.loads(args.context)
            a_features = json.loads(args.a_features)
            b_features = json.loads(args.b_features)
            pair_id = create_pair(
                database, args.a, args.b, args.feature,
                args.a_variant, args.b_variant, context,
                args.a_scene, args.b_scene, a_features, b_features)
            print(json.dumps({"pair_id": pair_id}, indent=2))
        elif args.command == "trials":
            rows = create_trials(
                database, args.pair, args.n, args.evaluator, args.mode,
                args.seed, args.view_mode)
            for row in rows:
                print(json.dumps(row, sort_keys=True))
        elif args.command == "record":
            if args.from_json:
                payload = json.loads(args.from_json.read_text())
                choice = payload.get("choice")
                confidence = payload.get("confidence")
                reason = payload.get("reason")
                latency = payload.get("latency_ms")
            else:
                if args.choice is None:
                    raise OpticianError("--choice or --from-json is required")
                choice = args.choice
                confidence = args.confidence
                reason = args.reason
                latency = args.latency_ms
            print(record_trial(database, args.trial, choice, confidence,
                               reason, latency))
        elif args.command == "report":
            print_report(report_pair(database, args.pair), args.json)
        elif args.command == "correlate":
            rows = correlate(database, args.feature, args.group_by)
            if args.json:
                print(json.dumps(rows, indent=2))
            else:
                for row in rows:
                    print(json.dumps(row, sort_keys=True))
        elif args.command == "export":
            print(export_jsonl(database, args.out))
        elif args.command == "agent-prompt":
            print(agent_prompt(database, args.pair, args.trial, args.out))
        return 0
    except (OpticianError, OSError, ValueError, json.JSONDecodeError) as error:
        print(f"OPTICIAN: FAIL — {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
