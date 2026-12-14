#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I211 owner dogfooding standard — generated forms, strict private
#   validation, campaign summary and the gold/RC gate-1 bridge. v2 feedback
#   uses two exit questions bound to a signed main form's attempt/hash; v1
#   feedback remains readable for historical campaigns. The release matrix is
#   untouched; this tool never launches the engine or issues a certificate.
"""Generate and validate private owner dogfooding forms.

The source of truth is ``scripts/dogfood_matrix.toml``. Forms are Markdown
with a constrained YAML front-matter subset; every value is also valid JSON.
The tool is display-free: it reads Git and the built binary, and never runs
the engine or a gate.
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python < 3.11
    tomllib = None


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MATRIX = ROOT / "scripts" / "dogfood_matrix.toml"
DEFAULT_DOC = ROOT / "docs" / "dogfooding.md"
DEFAULT_BINARY = "build/gX_build"
SCHEMA_VERSION = 1
POLICY = "walk-v1"
SESSIONS = ("S1", "S2", "S3", "S4", "S5")
ROLES = ("owner", "ai-proxy", "observer")
ASSISTANCE = ("none", "ai-notes", "human-notes", "assisted-drive", "proxy")
VERDICTS = ("PASS", "FAIL")
RESULTS = ("PASS", "FAIL", "NOT_RUN", "PARKED")
SEVERITIES = ("B", "H", "M", "L", "N", "UNKNOWN")
BOUNDARIES = ("P0-external", "P0-correctness", "P1", "P2", "note", "unknown")
DISPOSITIONS = ("open", "accepted", "tracked", "note", "invalid-setup",
                "verified-fix")
SCOPES = ("required", "conditional", "cross", "extra")
IMPACTS = ("B", "H", "M", "L", "N")
GENERIC_OBSERVATIONS = {
    "ok", "okay", "works", "worked", "as expected", "fine", "good", "pass",
    "passed", "no issues", "none", "n/a",
}
SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
AREA_RE = re.compile(r"^([A-Z][0-9]+)\.([0-9]+)$")
UTC_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
GIT_RE = re.compile(r"^[0-9a-f]{40}$")
HEADING_RE = re.compile(r"^## ([A-Z][0-9]+) \u2014 (.+)$")
STEP_RE = re.compile(r"^- \[([ xX])\] ([A-Z][0-9]+)\.([0-9]+) (.*)$")
FIELD_RE = re.compile(r"^([A-Za-z][A-Za-z ]+):\s*(.*)$")

FRONT_MATTER_FIELDS = (
    "schema", "policy", "matrix_sha256", "campaign", "session", "attempt",
    "areas", "role", "owner", "assistance", "assistance_detail", "commit",
    "tree", "binary", "binary_sha256", "build", "clean_start", "clean_end",
    "identity_rechecked", "os", "arch", "gpu", "driver", "display", "inputs",
    "audio", "gamepad", "public_only", "runtime_state", "overrides",
    "generated_utc", "start_utc", "end_utc", "duration_s", "verdict",
    "signed_by", "signed_utc", "retest_of",
)
AREA_FIELDS = ("Route", "Expected", "Watch", "Launch", "Actions", "Observed",
               "Friction", "Result")
FINDING_FIELDS = ("Severity", "Boundary", "Repro", "Expected", "Actual",
                  "Frequency", "Impact", "Workaround", "Disposition", "Owner",
                  "Reference", "Revisit", "Verification")
FEEDBACK_FRONT_MATTER_FIELDS = (
    "schema", "policy", "matrix_sha256", "campaign", "session", "owner", "role",
    "assistance", "assistance_detail", "commit", "tree", "binary",
    "binary_sha256", "generated_utc", "signed_by", "signed_utc",
)
FEEDBACK_HEADING_RE = re.compile(
    r"^(#{2,}) ([A-Z][0-9]+(?:\.[0-9]+)*) \u2014 (.+)$")

#ai: X2/dogfood v2 — two exit questions per session instead of replaying every
#   main-form step. The main form keeps the objective evidence; feedback asks
#   only what the owner had to guess/feel and which cue to keep or change.
FEEDBACK_SCHEMA_VERSION = 2
FEEDBACK_QUESTIONS = {
    "S1": (
        "What, if anything, made you hesitate before leaving a scene?",
        "Which single cue would you keep or change for a first-time visitor?",
    ),
    "S2": (
        "Which setting, if any, left you guessing when it would take effect?",
        "Which one piece of feedback would most help you trust a settings change?",
    ),
    "S3": (
        "At which decision, if any, were you unsure what work you might lose?",
        "Which one cue would you keep or change to make editing feel safer?",
    ),
    "S4": (
        "Where, if anywhere, did you lose track of what you were editing?",
        "Which one cue would best distinguish the working copy from the original?",
    ),
    "S5": (
        "When, if ever, were you unsure which state you would return to?",
        "Which one signal would you rely on most before resuming a cartridge?",
    ),
}
FEEDBACK_V2_FRONT_MATTER_FIELDS = (
    "schema", "policy", "feedback_schema", "matrix_sha256", "campaign",
    "session", "attempt", "owner", "role", "assistance",
    "assistance_detail", "commit", "tree", "binary", "binary_sha256",
    "main_sha256", "generated_utc", "signed_by", "signed_utc",
)
FEEDBACK_V2_HEADING_RE = re.compile(
    r"^(#{2,}) (Q[12](?:\.[0-9]+)*) \u2014 (.+)$")


class DogfoodError(Exception):
    """A user-facing form, matrix or filesystem error."""


def utc_now():
    return datetime.now(timezone.utc).replace(microsecond=0)


def format_utc(value):
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_utc(value, field):
    if not isinstance(value, str) or not UTC_RE.match(value):
        raise DogfoodError(f"{field} must be a UTC timestamp like 2026-12-13T14:00:00Z")
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(
        tzinfo=timezone.utc)


def sha256_bytes(value):
    return hashlib.sha256(value).hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def git(root, *args):
    result = subprocess.run(
        ["git", "-C", str(root), *args],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        timeout=30)
    if result.returncode:
        raise DogfoodError(result.stderr.strip() or f"git {args[0]} failed")
    return result.stdout.strip()


def load_matrix(path=DEFAULT_MATRIX):
    path = Path(path)
    if tomllib is None:
        raise DogfoodError("Python 3.11+ is required for the dogfood matrix")
    if not path.is_file():
        raise DogfoodError(f"matrix missing: {path}")
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise DogfoodError(f"matrix parse failed: {error}") from error
    data["_path"] = str(path)
    validate_matrix(data)
    return data


def validate_matrix(data):
    if data.get("schema_version") != SCHEMA_VERSION:
        raise DogfoodError(f"matrix schema_version must be {SCHEMA_VERSION}")
    if data.get("policy") != POLICY:
        raise DogfoodError(f"matrix policy must be {POLICY}")
    sessions = data.get("session")
    areas = data.get("area")
    if not isinstance(sessions, list) or not isinstance(areas, list):
        raise DogfoodError("matrix must contain [[session]] and [[area]]")
    session_ids = [item.get("id") for item in sessions]
    if session_ids != list(SESSIONS):
        raise DogfoodError(f"matrix sessions must be {', '.join(SESSIONS)}")
    area_map = {}
    for area in areas:
        if not isinstance(area, dict):
            raise DogfoodError("each area must be a table")
        area_id = area.get("id")
        if not isinstance(area_id, str) or not re.fullmatch(r"[A-Z][0-9]+",
                                                           area_id):
            raise DogfoodError(f"invalid area id: {area_id!r}")
        if area_id in area_map:
            raise DogfoodError(f"duplicate area id: {area_id}")
        area_map[area_id] = area
        for field in ("session", "title", "scope", "route", "expected",
                      "watch", "impact", "source"):
            if not isinstance(area.get(field), str) or not area[field].strip():
                raise DogfoodError(f"{area_id}: missing {field}")
        if area["scope"] not in SCOPES:
            raise DogfoodError(f"{area_id}: invalid scope {area['scope']!r}")
        if area["impact"] not in IMPACTS:
            raise DogfoodError(f"{area_id}: invalid impact {area['impact']!r}")
        if area["session"] not in SESSIONS + ("ALL",):
            raise DogfoodError(f"{area_id}: invalid session {area['session']!r}")
        steps = area.get("steps")
        if (not isinstance(steps, list) or not steps
                or not all(isinstance(step, str) and step.strip()
                           for step in steps)):
            raise DogfoodError(f"{area_id}: steps must be a nonempty string list")
        if len(set(steps)) != len(steps):
            raise DogfoodError(f"{area_id}: duplicate step text")
    assigned = {}
    for session in sessions:
        session_id = session["id"]
        for field in ("title", "goal", "time_guide"):
            if not isinstance(session.get(field), str) or not session[field].strip():
                raise DogfoodError(f"{session_id}: missing {field}")
        ids = session.get("areas")
        if not isinstance(ids, list) or not ids:
            raise DogfoodError(f"{session_id}: areas must be a nonempty list")
        if len(set(ids)) != len(ids):
            raise DogfoodError(f"{session_id}: duplicate area assignment")
        for area_id in ids:
            if area_id not in area_map:
                raise DogfoodError(f"{session_id}: unknown area {area_id}")
            area = area_map[area_id]
            if area["scope"] == "cross":
                continue
            if area["session"] != session_id:
                raise DogfoodError(
                    f"{area_id}: assigned to {session_id} but declares "
                    f"{area['session']}")
            if area_id in assigned:
                raise DogfoodError(f"{area_id}: assigned to more than one session")
            assigned[area_id] = session_id
    for area_id, area in area_map.items():
        if area["scope"] == "cross":
            for session in sessions:
                if area_id not in session["areas"]:
                    raise DogfoodError(
                        f"{session['id']}: cross-check {area_id} missing")
            continue
        if area_id not in assigned:
            raise DogfoodError(f"{area_id}: not assigned to a session")
    if "E6" not in {area_id for area_id in assigned if assigned[area_id] == "S5"}:
        raise DogfoodError("E6 must be assigned to S5")
    for session in sessions:
        if "X1" not in session["areas"] or "X2" not in session["areas"]:
            raise DogfoodError(f"{session['id']}: X1/X2 are required")
    return True


def session_by_id(matrix, session_id):
    for session in matrix["session"]:
        if session["id"] == session_id:
            return session
    raise DogfoodError(f"unknown session: {session_id}")


def area_by_id(matrix, area_id):
    for area in matrix["area"]:
        if area["id"] == area_id:
            return area
    raise DogfoodError(f"unknown area: {area_id}")


def matrix_digest(path=DEFAULT_MATRIX):
    return sha256_file(path)


def collect_identity(root=ROOT, binary=DEFAULT_BINARY):
    root = Path(root)
    binary_path = Path(binary)
    if not binary_path.is_absolute():
        binary_path = root / binary_path
    if not binary_path.is_file():
        raise DogfoodError(
            f"binary not found: {binary_path} (build it or pass --binary)")
    return {
        "commit": git(root, "rev-parse", "HEAD"),
        "tree": git(root, "rev-parse", "HEAD^{tree}"),
        "clean": git(root, "status", "--porcelain", "--untracked-files=all") == "",
        "binary": str(binary).replace(os.sep, "/"),
        "binary_sha256": sha256_file(binary_path),
    }


def system_info():
    return {
        "os": f"{platform.system()} {platform.release()}".strip(),
        "arch": platform.machine() or "unknown",
        "display": (
            "wayland" if os.environ.get("WAYLAND_DISPLAY")
            else "x11" if os.environ.get("DISPLAY") else ""),
    }


def campaign_id(identity):
    return f"{identity['commit'][:12]}-{identity['binary_sha256'][:12]}-v1"


def render_front_matter(values, fields=FRONT_MATTER_FIELDS):
    lines = ["---"]
    for field in fields:
        if field not in values:
            raise DogfoodError(f"front matter missing {field}")
        value = values[field]
        if isinstance(value, bool):
            text = "true" if value else "false"
        elif value is None:
            text = "null"
        elif isinstance(value, int):
            text = str(value)
        else:
            text = json.dumps(value, ensure_ascii=False)
        lines.append(f"{field}: {text}")
    lines.append("---")
    return "\n".join(lines)


def render_form(matrix, session_id, owner, role, attempt, identity,
                campaign, generated, matrix_sha, binary):
    session = session_by_id(matrix, session_id)
    area_ids = list(session["areas"])
    values = {
        "schema": SCHEMA_VERSION,
        "policy": POLICY,
        "matrix_sha256": matrix_sha,
        "campaign": campaign,
        "session": session_id,
        "attempt": attempt,
        "areas": area_ids,
        "role": role,
        "owner": owner,
        "assistance": "none",
        "assistance_detail": "none",
        "commit": identity["commit"],
        "tree": identity["tree"],
        "binary": identity["binary"],
        "binary_sha256": identity["binary_sha256"],
        "build": "",
        "clean_start": identity["clean"],
        "clean_end": None,
        "identity_rechecked": None,
        "os": system_info()["os"],
        "arch": system_info()["arch"],
        "gpu": "",
        "driver": "",
        "display": system_info()["display"],
        "inputs": "",
        "audio": "",
        "gamepad": "",
        "public_only": None,
        "runtime_state": "",
        "overrides": [],
        "generated_utc": format_utc(generated),
        "start_utc": "",
        "end_utc": "",
        "duration_s": None,
        "verdict": "",
        "signed_by": "",
        "signed_utc": "",
        "retest_of": [],
    }
    lines = [render_front_matter(values), ""]
    lines.append(f"# {session_id} \u2014 {session['title']}")
    lines.append("")
    lines.append("<!-- Generated by scripts/dogfood.py from "
                 "scripts/dogfood_matrix.toml.")
    lines.append("     Fill only the operator lines. Keep the generated step text "
                 "unchanged.")
    lines.append("     Use NONE for a friction-free row; link findings by ID. -->")
    lines.append("")
    for area_id in area_ids:
        area = area_by_id(matrix, area_id)
        lines.append(f"## {area_id} \u2014 {area['title']}")
        lines.append(f"Route: {area['route']}")
        for index, step in enumerate(area["steps"], 1):
            lines.append(f"- [ ] {area_id}.{index} {step}")
        lines.append(f"Expected: {area['expected']}")
        lines.append(f"Watch: {area['watch']}")
        lines.append("Launch:")
        lines.append("Actions:")
        lines.append("Observed:")
        lines.append("Friction:")
        lines.append("Result:")
        lines.append("")
    lines.append("<!-- Copy this block only when there is friction. Use a unique "
                 "ID.")
    lines.append("### Finding S1-01-A1-01")
    for field in FINDING_FIELDS:
        lines.append(f"{field}:")
    lines.append("-->")
    return "\n".join(lines) + "\n"


FEEDBACK_STATUSES = ("resolved", "vague", "unresolved", "indeterminate")


def feedback_area_question(area):
    return f"{area['title']}: how did it go overall?"


def feedback_step_question(step):
    return f"{step} What did you observe?"


def render_feedback_form(matrix, session_id, owner, role, identity, campaign,
                         generated, matrix_sha, binary):
    session = session_by_id(matrix, session_id)
    values = {
        "schema": SCHEMA_VERSION,
        "policy": POLICY,
        "matrix_sha256": matrix_sha,
        "campaign": campaign,
        "session": session_id,
        "owner": owner,
        "role": role,
        "assistance": "none",
        "assistance_detail": "none",
        "commit": identity["commit"],
        "tree": identity["tree"],
        "binary": identity["binary"],
        "binary_sha256": identity["binary_sha256"],
        "generated_utc": format_utc(generated),
        "signed_by": "",
        "signed_utc": "",
    }
    lines = [render_front_matter(values, FEEDBACK_FRONT_MATTER_FIELDS), ""]
    lines.append(f"# {session_id} feedback \u2014 {session['title']}")
    lines.append("")
    lines.append("<!-- Generated by scripts/dogfood.py feedback new from")
    lines.append("     scripts/dogfood_matrix.toml. Answer each seeded question.")
    lines.append("     Status blank or resolved means the answer is clear.")
    lines.append("     If the answer is vague, unresolved or indeterminate, set")
    lines.append("     Status to that word and add a child question with one more")
    lines.append("     heading level and one more ID segment, for example:")
    lines.append("     #### A1.1.1 \u2014 Why was the hint hard to find?")
    lines.append("     Status:")
    lines.append("     Answer:")
    lines.append("     A resolved node must not have child questions. -->")
    lines.append("")
    for area_id in session["areas"]:
        area = area_by_id(matrix, area_id)
        lines.append(f"## {area_id} \u2014 {feedback_area_question(area)}")
        lines.append("Rating:")
        lines.append("Answer:")
        lines.append("Status:")
        lines.append("")
        for index, step in enumerate(area["steps"], 1):
            lines.append(f"### {area_id}.{index} \u2014 "
                         f"{feedback_step_question(step)}")
            lines.append("Rating:")
            lines.append("Answer:")
            lines.append("Status:")
            lines.append("")
    return "\n".join(lines) + "\n"


def parse_feedback_body(body, matrix, session_id):
    session = session_by_id(matrix, session_id)
    text = strip_html_comments(body)
    lines = text.splitlines()
    raw_nodes = []
    current = None
    current_lines = []

    def finish():
        nonlocal current, current_lines
        if current is None:
            return
        fields = {}
        field = None
        for raw in current_lines:
            stripped = raw.strip()
            if not stripped:
                continue
            match = FIELD_RE.match(stripped)
            if match and match.group(1) in ("Rating", "Answer", "Status"):
                field = match.group(1)
                fields[field] = match.group(2).strip()
                continue
            if field:
                fields[field] = (fields[field] + " " + stripped).strip()
                continue
            raise DogfoodError(
                f"{current['id']}: unexpected feedback text: {stripped!r}")
        current["fields"] = fields
        raw_nodes.append(current)
        current = None
        current_lines = []

    for line in lines:
        match = FEEDBACK_HEADING_RE.match(line.rstrip())
        if match:
            finish()
            current = {"id": match.group(2), "level": len(match.group(1)),
                       "question": match.group(3).strip()}
            current_lines = []
            continue
        if current is not None:
            current_lines.append(line)
    finish()
    if not raw_nodes:
        raise DogfoodError("feedback has no questions")

    expected_areas = list(session["areas"])
    seen = set()
    area_nodes = []
    by_area = {}
    stack = []
    for node in raw_nodes:
        node_id = node["id"]
        if node_id in seen:
            raise DogfoodError(f"duplicate feedback id: {node_id}")
        seen.add(node_id)
        level = node["level"]
        question = node["question"]
        while stack and stack[-1]["level"] >= level:
            stack.pop()
        if level == 2:
            if node_id not in expected_areas:
                raise DogfoodError(f"{node_id}: not an area in {session_id}")
            area = area_by_id(matrix, node_id)
            if question != feedback_area_question(area):
                raise DogfoodError(
                    f"{node_id}: generated area question was edited")
            node["parent"] = None
            node["children"] = []
            area_nodes.append(node)
            by_area[node_id] = []
            stack = [node]
        elif level == 3:
            if not stack or stack[-1]["level"] != 2:
                raise DogfoodError(f"{node_id}: step is not under an area")
            parent = stack[-1]
            area = area_by_id(matrix, parent["id"])
            expected_ids = [
                f"{parent['id']}.{index}"
                for index in range(1, len(area["steps"]) + 1)]
            if node_id not in expected_ids:
                raise DogfoodError(f"{node_id}: not a step in {parent['id']}")
            index = int(node_id.rsplit(".", 1)[1]) - 1
            if question != feedback_step_question(area["steps"][index]):
                raise DogfoodError(
                    f"{node_id}: generated step question was edited")
            node["parent"] = parent["id"]
            node["children"] = []
            parent["children"].append(node)
            by_area[parent["id"]].append(node)
            stack = [parent, node]
        else:
            if not stack or stack[-1]["level"] != level - 1:
                raise DogfoodError(
                    f"{node_id}: child must be one heading level below "
                    f"its parent")
            parent = stack[-1]
            prefix = parent["id"] + "."
            if not node_id.startswith(prefix):
                raise DogfoodError(
                    f"{node_id}: child id must extend {parent['id']}")
            tail = node_id[len(prefix):]
            if not tail.isdigit():
                raise DogfoodError(
                    f"{node_id}: child id must end in digits")
            if not question:
                raise DogfoodError(f"{node_id}: child question is empty")
            node["parent"] = parent["id"]
            node["children"] = []
            parent["children"].append(node)
            stack.append(node)
    if [node["id"] for node in area_nodes] != expected_areas:
        raise DogfoodError(
            "feedback area questions must be exactly "
            + ", ".join(expected_areas))
    for area_id in expected_areas:
        area = area_by_id(matrix, area_id)
        expected_ids = [
            f"{area_id}.{index}"
            for index in range(1, len(area["steps"]) + 1)]
        actual = [node["id"] for node in by_area.get(area_id, [])]
        if actual != expected_ids:
            raise DogfoodError(
                f"{area_id}: feedback step questions must be "
                + ", ".join(expected_ids))
    for node in raw_nodes:
        fields = node["fields"]
        rating = fields.get("Rating", "").strip()
        if rating:
            try:
                value = int(rating)
            except ValueError as error:
                raise DogfoodError(
                    f"{node['id']}: Rating must be 1-5") from error
            if not 1 <= value <= 5:
                raise DogfoodError(f"{node['id']}: Rating must be 1-5")
            node["rating"] = value
        else:
            node["rating"] = None
        status = fields.get("Status", "").strip().lower() or "resolved"
        if status not in FEEDBACK_STATUSES:
            raise DogfoodError(
                f"{node['id']}: Status must be resolved/vague/unresolved/"
                f"indeterminate")
        node["status"] = status
        node["answer"] = fields.get("Answer", "").strip()
    return raw_nodes


def feedback_questions(session_id):
    try:
        return FEEDBACK_QUESTIONS[session_id]
    except KeyError as error:
        raise DogfoodError(f"unknown feedback session: {session_id}") from error


def render_feedback_form_v2(matrix, session_id, owner, role, identity,
                            campaign, attempt, main_sha256, generated,
                            matrix_sha, binary):
    session = session_by_id(matrix, session_id)
    questions = feedback_questions(session_id)
    values = {
        "schema": SCHEMA_VERSION,
        "policy": POLICY,
        "feedback_schema": FEEDBACK_SCHEMA_VERSION,
        "matrix_sha256": matrix_sha,
        "campaign": campaign,
        "session": session_id,
        "attempt": attempt,
        "owner": owner,
        "role": role,
        "assistance": "none",
        "assistance_detail": "none",
        "commit": identity["commit"],
        "tree": identity["tree"],
        "binary": identity["binary"],
        "binary_sha256": identity["binary_sha256"],
        "main_sha256": main_sha256,
        "generated_utc": format_utc(generated),
        "signed_by": "",
        "signed_utc": "",
    }
    lines = [render_front_matter(values, FEEDBACK_V2_FRONT_MATTER_FIELDS), ""]
    lines.append(f"# {session_id} feedback \u2014 {session['title']}")
    lines.append("")
    lines.append(f"Read-only binding: campaign {campaign}; owner {owner}; "
                 f"attempt {attempt}; main SHA-256 {main_sha256}.")
    lines.append("")
    lines.append("<!-- Two exit questions. Keep the objective evidence on the")
    lines.append("     main form; answer only what the form cannot record.")
    lines.append("     A clear answer needs no Status. If an answer is vague,")
    lines.append("     unresolved or indeterminate, add Status and one child")
    lines.append("     question under it, for example:")
    lines.append("     Status: vague")
    lines.append("     ### Q1.1 \u2014 What did you expect instead?")
    lines.append("     Answer:")
    lines.append("     A resolved node must not have child questions. -->")
    lines.append("")
    for index, question in enumerate(questions, 1):
        lines.append(f"## Q{index} \u2014 {question}")
        lines.append("Answer:")
        lines.append("")
    return "\n".join(lines) + "\n"


def parse_feedback_body_v2(body, session_id):
    questions = feedback_questions(session_id)
    text = strip_html_comments(body)
    lines = text.splitlines()
    raw_nodes = []
    current = None
    current_lines = []

    def finish():
        nonlocal current, current_lines
        if current is None:
            return
        fields = {}
        field = None
        for raw in current_lines:
            stripped = raw.strip()
            if not stripped:
                continue
            match = FIELD_RE.match(stripped)
            if match and match.group(1) in ("Rating", "Answer", "Status"):
                field = match.group(1)
                fields[field] = match.group(2).strip()
                continue
            if field:
                fields[field] = (fields[field] + " " + stripped).strip()
                continue
            raise DogfoodError(
                f"{current['id']}: unexpected feedback text: {stripped!r}")
        current["fields"] = fields
        raw_nodes.append(current)
        current = None
        current_lines = []

    for line in lines:
        match = FEEDBACK_V2_HEADING_RE.match(line.rstrip())
        if match:
            finish()
            current = {"id": match.group(2), "level": len(match.group(1)),
                       "question": match.group(3).strip()}
            current_lines = []
            continue
        if current is not None:
            current_lines.append(line)
    finish()
    if not raw_nodes:
        raise DogfoodError("feedback has no questions")

    roots = []
    stack = []
    for node in raw_nodes:
        node_id = node["id"]
        level = node["level"]
        while stack and stack[-1]["level"] >= level:
            stack.pop()
        if level == 2:
            if node_id not in ("Q1", "Q2"):
                raise DogfoodError(
                    f"{node_id}: feedback roots must be Q1 and Q2")
            index = int(node_id[1]) - 1
            if node["question"] != questions[index]:
                raise DogfoodError(
                    f"{node_id}: generated feedback question was edited")
            node["parent"] = None
            node["children"] = []
            roots.append(node)
            stack = [node]
        else:
            if not stack or stack[-1]["level"] != level - 1:
                raise DogfoodError(
                    f"{node_id}: child must be one heading level below "
                    f"its parent")
            parent = stack[-1]
            prefix = parent["id"] + "."
            if not node_id.startswith(prefix):
                raise DogfoodError(
                    f"{node_id}: child id must extend {parent['id']}")
            tail = node_id[len(prefix):]
            if not tail.isdigit():
                raise DogfoodError(
                    f"{node_id}: child id must end in digits")
            if not node["question"]:
                raise DogfoodError(f"{node_id}: child question is empty")
            node["parent"] = parent["id"]
            node["children"] = []
            parent["children"].append(node)
            stack.append(node)
    if [node["id"] for node in roots] != ["Q1", "Q2"]:
        raise DogfoodError("feedback questions must be exactly Q1 then Q2")
    for node in raw_nodes:
        fields = node["fields"]
        rating = fields.get("Rating", "").strip()
        if rating:
            try:
                value = int(rating)
            except ValueError as error:
                raise DogfoodError(
                    f"{node['id']}: Rating must be 1-5") from error
            if not 1 <= value <= 5:
                raise DogfoodError(f"{node['id']}: Rating must be 1-5")
            node["rating"] = value
        else:
            node["rating"] = None
        status = fields.get("Status", "").strip().lower() or "resolved"
        if status not in FEEDBACK_STATUSES:
            raise DogfoodError(
                f"{node['id']}: Status must be resolved/vague/unresolved/"
                f"indeterminate")
        node["status"] = status
        node["answer"] = fields.get("Answer", "").strip()
    return raw_nodes


def validate_feedback_form_v2(path, matrix, root=ROOT, historical=False):
    path = Path(path)
    result = {
        "path": str(path),
        "sha256": "",
        "session": "",
        "owner": "",
        "role": "",
        "attempt": None,
        "main_sha256": "",
        "status": "INVALID",
        "errors": [],
        "warnings": [],
        "nodes": [],
        "values": {},
    }
    try:
        raw = path.read_bytes()
        result["sha256"] = sha256_bytes(raw)
        text = raw.decode("utf-8")
        values, body = parse_front_matter(text)
    except (OSError, UnicodeDecodeError, DogfoodError) as error:
        result["errors"].append(str(error))
        return result
    result["values"] = values
    result["session"] = values.get("session", "")
    result["owner"] = values.get("owner", "")
    result["role"] = values.get("role", "")
    result["attempt"] = values.get("attempt")
    result["main_sha256"] = values.get("main_sha256", "")

    def fail(message):
        result["errors"].append(message)

    unknown = sorted(set(values) - set(FEEDBACK_V2_FRONT_MATTER_FIELDS))
    if unknown:
        fail(f"unknown feedback front-matter keys: {', '.join(unknown)}")
    for field in FEEDBACK_V2_FRONT_MATTER_FIELDS:
        if field not in values:
            fail(f"missing feedback front-matter key: {field}")
    if result["errors"]:
        return result
    if values["schema"] != SCHEMA_VERSION:
        fail(f"feedback schema must be {SCHEMA_VERSION}")
    if values["policy"] != POLICY:
        fail(f"feedback policy must be {POLICY}")
    if values["feedback_schema"] != FEEDBACK_SCHEMA_VERSION:
        fail(f"feedback_schema must be {FEEDBACK_SCHEMA_VERSION}")
    if not isinstance(values["matrix_sha256"], str) or not SHA_RE.match(
            values["matrix_sha256"]):
        fail("feedback matrix_sha256 must be a lowercase SHA-256")
    if values["matrix_sha256"] != matrix_digest(matrix["_path"]):
        fail("feedback matrix_sha256 does not match the current matrix")
    if not isinstance(values["campaign"], str) or not SLUG_RE.match(
            values["campaign"]):
        fail("feedback campaign must be a short slug")
    if values["session"] not in SESSIONS:
        fail("feedback session must be S1-S5")
        return result
    if not isinstance(values["attempt"], int) or isinstance(
            values["attempt"], bool) or values["attempt"] <= 0:
        fail("feedback attempt must be a positive integer")
    if not isinstance(values["owner"], str) or not SLUG_RE.match(
            values["owner"]):
        fail("feedback owner must be a short alias")
    if values["role"] not in ROLES:
        fail(f"feedback role must be one of {', '.join(ROLES)}")
    if values["assistance"] not in ASSISTANCE:
        fail(f"feedback assistance must be one of {', '.join(ASSISTANCE)}")
    if not isinstance(values["assistance_detail"], str) or not values[
            "assistance_detail"].strip():
        fail("feedback assistance_detail must be nonempty")
    if not isinstance(values["commit"], str) or not GIT_RE.match(
            values["commit"]):
        fail("feedback commit must be a full Git object id")
    if not isinstance(values["tree"], str) or not GIT_RE.match(values["tree"]):
        fail("feedback tree must be a full Git object id")
    if not isinstance(values["binary"], str) or not values["binary"].strip():
        fail("feedback binary must be a relative path")
    if not isinstance(values["binary_sha256"], str) or not SHA_RE.match(
            values["binary_sha256"]):
        fail("feedback binary_sha256 must be a lowercase SHA-256")
    if not isinstance(values["main_sha256"], str) or not SHA_RE.match(
            values["main_sha256"]):
        fail("feedback main_sha256 must be a lowercase SHA-256")
    for field in ("generated_utc", "signed_by", "signed_utc"):
        if not isinstance(values[field], str):
            fail(f"feedback {field} must be a string")
    if result["errors"]:
        return result

    try:
        nodes = parse_feedback_body_v2(body, values["session"])
    except DogfoodError as error:
        fail(str(error))
        return result
    result["nodes"] = nodes
    incomplete = False
    for node in nodes:
        if not node["answer"]:
            incomplete = True
            fail(f"{node['id']}: answer is empty")
        if node["status"] == "resolved" and node["children"]:
            fail(f"{node['id']}: resolved node has child questions; mark it "
                 f"vague/unresolved/indeterminate or remove the children")
        if node["status"] != "resolved" and not node["children"]:
            incomplete = True
            fail(f"{node['id']}: {node['status']} answer needs a child "
                 f"question or must be resolved")
    if values["role"] != "owner" or values["assistance"] in (
            "assisted-drive", "proxy"):
        incomplete = True
        fail("feedback must be owner-driven; proxy/assisted-drive does not "
             "satisfy the review")
    if values["signed_by"] != values["owner"]:
        incomplete = True
        fail("feedback signed_by must equal owner")
    if not values["signed_utc"]:
        incomplete = True
        fail("feedback signed_utc is required")
    else:
        try:
            generated = parse_utc(values["generated_utc"], "generated_utc")
            signed = parse_utc(values["signed_utc"], "signed_utc")
            if signed < generated:
                incomplete = True
                fail("feedback signed_utc predates generated_utc")
        except DogfoodError as error:
            fail(str(error))
    if historical:
        result["status"] = "INVALID" if result["errors"] else (
            "INCOMPLETE" if incomplete else "VALID")
        return result
    try:
        live = collect_identity(root, values["binary"])
    except DogfoodError as error:
        result["status"] = "STALE"
        result["errors"].append(str(error))
        return result
    if live["commit"] != values["commit"]:
        result["status"] = "STALE"
        fail(f"feedback commit mismatch: form {values['commit'][:12]} vs "
             f"HEAD {live['commit'][:12]}")
    if live["tree"] != values["tree"]:
        result["status"] = "STALE"
        fail("feedback tree mismatch")
    if live["binary_sha256"] != values["binary_sha256"]:
        result["status"] = "STALE"
        fail("feedback binary SHA-256 mismatch")
    if result["status"] == "STALE":
        return result
    if result["errors"]:
        result["status"] = "INCOMPLETE" if incomplete else "INVALID"
        return result
    result["status"] = "INCOMPLETE" if incomplete else "VALID"
    return result


def validate_feedback_form(path, matrix, root=ROOT, historical=False):
    path = Path(path)
    result = {
        "path": str(path),
        "sha256": "",
        "session": "",
        "owner": "",
        "role": "",
        "status": "INVALID",
        "errors": [],
        "warnings": [],
        "nodes": [],
        "values": {},
    }
    try:
        raw = path.read_bytes()
        result["sha256"] = sha256_bytes(raw)
        text = raw.decode("utf-8")
        values, body = parse_front_matter(text)
    except (OSError, UnicodeDecodeError, DogfoodError) as error:
        result["errors"].append(str(error))
        return result
    if values.get("feedback_schema") == FEEDBACK_SCHEMA_VERSION:
        return validate_feedback_form_v2(path, matrix, root=root,
                                         historical=historical)
    result["values"] = values
    result["session"] = values.get("session", "")
    result["owner"] = values.get("owner", "")
    result["role"] = values.get("role", "")

    def fail(message):
        result["errors"].append(message)

    unknown = sorted(set(values) - set(FEEDBACK_FRONT_MATTER_FIELDS))
    if unknown:
        fail(f"unknown feedback front-matter keys: {', '.join(unknown)}")
    for field in FEEDBACK_FRONT_MATTER_FIELDS:
        if field not in values:
            fail(f"missing feedback front-matter key: {field}")
    if result["errors"]:
        return result
    if values["schema"] != SCHEMA_VERSION:
        fail(f"feedback schema must be {SCHEMA_VERSION}")
    if values["policy"] != POLICY:
        fail(f"feedback policy must be {POLICY}")
    if not isinstance(values["matrix_sha256"], str) or not SHA_RE.match(
            values["matrix_sha256"]):
        fail("feedback matrix_sha256 must be a lowercase SHA-256")
    if values["matrix_sha256"] != matrix_digest(matrix["_path"]):
        fail("feedback matrix_sha256 does not match the current matrix")
    if not isinstance(values["campaign"], str) or not SLUG_RE.match(
            values["campaign"]):
        fail("feedback campaign must be a short slug")
    if values["session"] not in SESSIONS:
        fail("feedback session must be S1-S5")
        return result
    if not isinstance(values["owner"], str) or not SLUG_RE.match(
            values["owner"]):
        fail("feedback owner must be a short alias")
    if values["role"] not in ROLES:
        fail(f"feedback role must be one of {', '.join(ROLES)}")
    if values["assistance"] not in ASSISTANCE:
        fail(f"feedback assistance must be one of {', '.join(ASSISTANCE)}")
    if not isinstance(values["assistance_detail"], str) or not values[
            "assistance_detail"].strip():
        fail("feedback assistance_detail must be nonempty")
    if not isinstance(values["commit"], str) or not GIT_RE.match(
            values["commit"]):
        fail("feedback commit must be a full Git object id")
    if not isinstance(values["tree"], str) or not GIT_RE.match(values["tree"]):
        fail("feedback tree must be a full Git object id")
    if not isinstance(values["binary"], str) or not values["binary"].strip():
        fail("feedback binary must be a relative path")
    if not isinstance(values["binary_sha256"], str) or not SHA_RE.match(
            values["binary_sha256"]):
        fail("feedback binary_sha256 must be a lowercase SHA-256")
    for field in ("generated_utc", "signed_by", "signed_utc"):
        if not isinstance(values[field], str):
            fail(f"feedback {field} must be a string")
    if result["errors"]:
        return result

    try:
        nodes = parse_feedback_body(body, matrix, values["session"])
    except DogfoodError as error:
        fail(str(error))
        return result
    result["nodes"] = nodes
    incomplete = False
    for node in nodes:
        if not node["answer"]:
            incomplete = True
            fail(f"{node['id']}: answer is empty")
        if (node["status"] == "resolved" and node["children"]
                and node["level"] >= 3):
            fail(f"{node['id']}: resolved node has child questions; mark it "
                 f"vague/unresolved/indeterminate or remove the children")
        if node["status"] != "resolved" and not node["children"]:
            incomplete = True
            fail(f"{node['id']}: {node['status']} answer needs a child "
                 f"question or must be resolved")
    if values["role"] != "owner" or values["assistance"] in (
            "assisted-drive", "proxy"):
        incomplete = True
        fail("feedback must be owner-driven; proxy/assisted-drive does not "
             "satisfy the review")
    if values["signed_by"] != values["owner"]:
        incomplete = True
        fail("feedback signed_by must equal owner")
    if not values["signed_utc"]:
        incomplete = True
        fail("feedback signed_utc is required")
    else:
        try:
            generated = parse_utc(values["generated_utc"], "generated_utc")
            signed = parse_utc(values["signed_utc"], "signed_utc")
            if signed < generated:
                incomplete = True
                fail("feedback signed_utc predates generated_utc")
        except DogfoodError as error:
            fail(str(error))
    if historical:
        result["status"] = "INVALID" if result["errors"] else (
            "INCOMPLETE" if incomplete else "VALID")
        return result
    try:
        live = collect_identity(root, values["binary"])
    except DogfoodError as error:
        result["status"] = "STALE"
        result["errors"].append(str(error))
        return result
    if live["commit"] != values["commit"]:
        result["status"] = "STALE"
        fail(f"feedback commit mismatch: form {values['commit'][:12]} vs "
             f"HEAD {live['commit'][:12]}")
    if live["tree"] != values["tree"]:
        result["status"] = "STALE"
        fail("feedback tree mismatch")
    if live["binary_sha256"] != values["binary_sha256"]:
        result["status"] = "STALE"
        fail("feedback binary SHA-256 mismatch")
    if result["status"] == "STALE":
        return result
    if result["errors"]:
        result["status"] = "INCOMPLETE" if incomplete else "INVALID"
        return result
    result["status"] = "INCOMPLETE" if incomplete else "VALID"
    return result


def feedback_new_command(args):
    matrix = load_matrix(args.matrix)
    if not args.from_form:
        raise DogfoodError(
            "feedback new requires --from-form <signed main form>")
    main_path = Path(args.from_form)
    if not main_path.is_file():
        raise DogfoodError(f"main form missing: {main_path}")
    try:
        main_values, _ = parse_front_matter(
            main_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, DogfoodError) as error:
        raise DogfoodError(f"main form unreadable: {error}") from error
    required = ("campaign", "session", "attempt", "owner", "role", "commit",
                "tree", "binary", "binary_sha256")
    missing = [field for field in required if field not in main_values]
    if missing:
        raise DogfoodError(
            f"main form is missing: {', '.join(missing)}")
    session = main_values["session"]
    if session not in SESSIONS:
        raise DogfoodError("main form session must be S1-S5")
    owner = main_values["owner"]
    role = main_values["role"]
    campaign = main_values["campaign"]
    attempt = main_values["attempt"]
    if not isinstance(owner, str) or not SLUG_RE.match(owner):
        raise DogfoodError("main form owner must be a short alias")
    if role not in ROLES:
        raise DogfoodError(f"main form role must be one of {', '.join(ROLES)}")
    if not isinstance(campaign, str) or not SLUG_RE.match(campaign):
        raise DogfoodError("main form campaign must be a short slug")
    if not isinstance(attempt, int) or isinstance(attempt, bool) or attempt <= 0:
        raise DogfoodError("main form attempt must be a positive integer")
    if main_values.get("signed_by") != owner or not main_values.get(
            "signed_utc"):
        raise DogfoodError("main form must be signed before feedback")
    if args.session and args.session != session:
        raise DogfoodError("--session does not match the main form")
    if args.owner and args.owner != owner:
        raise DogfoodError("--owner does not match the main form")
    if args.role and args.role != role:
        raise DogfoodError("--role does not match the main form")
    if args.campaign and args.campaign != campaign:
        raise DogfoodError("--campaign does not match the main form")
    live = collect_identity(args.root, main_values["binary"])
    for key in ("commit", "tree", "binary_sha256"):
        if live[key] != main_values[key]:
            raise DogfoodError(
                f"main form {key} does not match the current checkout/binary")
    main_sha256 = sha256_file(main_path)
    generated = utc_now()
    text = render_feedback_form_v2(
        matrix, session, owner, role, live, campaign, attempt, main_sha256,
        generated, matrix_digest(args.matrix), main_values["binary"])
    if args.out:
        out = check_output_path(args.root, args.out, explicit=True)
    else:
        out = check_output_path(
            args.root,
            Path("certificates") / "dogfood" / campaign /
            f"{session}-{attempt:02d}-feedback.md",
            explicit=True)
    written = exclusive_write(out, text)
    print(f"DOGFOOD FEEDBACK: wrote {written}")
    print(f"DOGFOOD FEEDBACK: {session} attempt {attempt}, campaign {campaign}")
    print("DOGFOOD FEEDBACK: answer Q1/Q2; add one child only when an answer "
          "is vague/unresolved/indeterminate.")
    if args.json:
        print(json.dumps({
            "path": str(written),
            "campaign": campaign,
            "session": session,
            "attempt": attempt,
            "main_sha256": main_sha256,
            "matrix_sha256": matrix_digest(args.matrix),
        }, indent=2, sort_keys=True))
    return 0


def feedback_validate_command(args):
    matrix = load_matrix(args.matrix)
    result = validate_feedback_form(args.form, matrix, root=args.root,
                                    historical=args.historical)
    if args.json:
        print(json.dumps({
            "status": result["status"],
            "session": result["session"],
            "owner": result["owner"],
            "questions": len(result["nodes"]),
            "errors": result["errors"],
        }, indent=2, sort_keys=True))
        return 0 if result["status"] == "VALID" else 1
    print(f"DOGFOOD FEEDBACK: {result['status']} "
          f"{result['role'].upper() or 'UNKNOWN'} {result['session'] or '?'}")
    print(f"path: {result['path']}")
    print(f"questions: {len(result['nodes'])}")
    if result["errors"]:
        print("errors:")
        for error in result["errors"]:
            print(f"  - {error}")
    return 0 if result["status"] == "VALID" else 1


def feedback_command(args):
    if args.feedback_command == "new":
        return feedback_new_command(args)
    if args.feedback_command == "validate":
        return feedback_validate_command(args)
    raise DogfoodError("unknown feedback command")


def reject_symlink_components(path):
    current = path
    while True:
        if current.is_symlink():
            raise DogfoodError(f"symlink component is not allowed: {current}")
        if current.parent == current:
            break
        current = current.parent


def check_output_path(root, out, explicit):
    root = Path(root).resolve()
    out = Path(out)
    if not out.is_absolute():
        out = root / out
    reject_symlink_components(out)
    resolved = out.resolve()
    inside = resolved == root or root in resolved.parents
    if inside and explicit:
        relative = resolved.relative_to(root)
        ignored = subprocess.run(
            ["git", "-C", str(root), "check-ignore", "-q", "--",
             str(relative)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if ignored.returncode != 0:
            raise DogfoodError(
                f"output must be under an ignored path: {relative}")
        tracked = subprocess.run(
            ["git", "-C", str(root), "ls-files", "--error-unmatch", "--",
             str(relative)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if tracked.returncode == 0:
            raise DogfoodError(f"refusing to write a tracked file: {relative}")
    return out


def exclusive_write(path, text):
    path = Path(path)
    reject_symlink_components(path)
    if path.exists():
        raise DogfoodError(f"refusing to overwrite existing file: {path}")
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    try:
        handle = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                         0o600)
    except FileExistsError as error:
        raise DogfoodError(f"refusing to overwrite existing file: {path}") from error
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as output:
            output.write(text)
    except Exception:
        try:
            path.unlink()
        except OSError:
            pass
        raise
    return path


def prompt_metadata(values):
    if not sys.stdin.isatty():
        raise DogfoodError("--interactive requires a terminal")
    prompts = (
        ("gpu", "GPU model"),
        ("driver", "Driver version"),
        ("display", "Display (protocol, resolution, refresh, OS scale)"),
        ("inputs", "Input devices used"),
        ("audio", "Audio (available/absent)"),
        ("gamepad", "Gamepad (parked/approved-present)"),
        ("runtime_state", "Runtime state (fresh/returning, settings/save)"),
    )
    print("Fill the runtime metadata, or press Enter to leave a draft field.")
    for key, label in prompts:
        try:
            answer = input(f"{label}: ").strip()
        except EOFError as error:
            raise DogfoodError("interactive input ended; form not written") from error
        if answer:
            values[key] = answer
    return values


def new_command(args):
    matrix = load_matrix(args.matrix)
    session_id = args.session
    if not session_id and args.area:
        parents = {area_by_id(matrix, area)["session"] for area in args.area}
        if len(parents) != 1 or "ALL" in parents:
            raise DogfoodError("--area needs an unambiguous parent session")
        session_id = next(iter(parents))
    if session_id not in SESSIONS:
        raise DogfoodError(f"--session must be one of {', '.join(SESSIONS)}")
    session = session_by_id(matrix, session_id)
    if args.area:
        unknown = [area for area in args.area if area not in session["areas"]]
        if unknown:
            raise DogfoodError(
                f"area(s) not in {session_id}: {', '.join(unknown)}")
    if args.attempt < 1:
        raise DogfoodError("--attempt must be positive")
    if args.role not in ROLES:
        raise DogfoodError(f"--role must be one of {', '.join(ROLES)}")
    if not SLUG_RE.match(args.owner):
        raise DogfoodError("--owner must be a short alias")
    identity = collect_identity(args.root, args.binary)
    campaign = args.campaign or campaign_id(identity)
    if not SLUG_RE.match(campaign):
        raise DogfoodError("--campaign must be a short slug")
    generated = utc_now()
    form_values = None
    if args.interactive:
        form_values = {
            "gpu": "", "driver": "", "display": system_info()["display"],
            "inputs": "", "audio": "", "gamepad": "", "runtime_state": "",
        }
        form_values = prompt_metadata(form_values)
    text = render_form(
        matrix, session_id, args.owner, args.role, args.attempt, identity,
        campaign, generated, matrix_digest(args.matrix), args.binary)
    if form_values:
        text = apply_metadata(text, form_values)
    if args.out:
        out = check_output_path(args.root, args.out, explicit=True)
    else:
        out = check_output_path(
            args.root,
            Path("certificates") / "dogfood" / campaign /
            f"{session_id}-{args.attempt:02d}.md",
            explicit=True)
    written = exclusive_write(out, text)
    print(f"DOGFOOD: wrote {written}")
    print(f"DOGFOOD: session {session_id}, areas "
          f"{', '.join(session['areas'])}, campaign {campaign}")
    print("DOGFOOD: fill the operator lines, sign, then run "
          f"`python3 scripts/dogfood.py validate {written}`")
    if args.json:
        print(json.dumps({
            "path": str(written),
            "campaign": campaign,
            "session": session_id,
            "attempt": args.attempt,
            "areas": list(session["areas"]),
            "matrix_sha256": matrix_digest(args.matrix),
        }, indent=2, sort_keys=True))
    return 0


def apply_metadata(text, values):
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise DogfoodError("generated form has no front matter")
    end = None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            end = index
            break
    if end is None:
        raise DogfoodError("generated form has no front-matter close")
    for index in range(1, end):
        if ":" not in lines[index]:
            continue
        key, _ = lines[index].split(":", 1)
        key = key.strip()
        if key in values:
            lines[index] = f"{key}: {json.dumps(values[key], ensure_ascii=False)}"
    return "\n".join(lines) + "\n"


def parse_front_matter(text):
    lines = text.replace("\r\n", "\n").replace("\r", "\n").splitlines()
    if not lines or lines[0].strip() != "---":
        raise DogfoodError("form must start with a front-matter fence")
    end = None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            end = index
            break
    if end is None:
        raise DogfoodError("front matter is not closed")
    values = {}
    for line in lines[1:end]:
        if not line.strip():
            continue
        if line.lstrip().startswith("#"):
            raise DogfoodError("front-matter comments are not supported")
        if ":" not in line:
            raise DogfoodError(f"front-matter line is not key: value: {line!r}")
        key, raw = line.split(":", 1)
        key = key.strip()
        raw = raw.strip()
        if key in values:
            raise DogfoodError(f"duplicate front-matter key: {key}")
        try:
            value = json.loads(
                raw,
                parse_constant=lambda token: (_ for _ in ()).throw(
                    ValueError(f"non-finite value {token}")))
        except (json.JSONDecodeError, ValueError) as error:
            raise DogfoodError(
                f"front-matter value is not finite JSON: {key}: "
                f"{raw!r}") from error
        values[key] = value
    body = "\n".join(lines[end + 1:])
    return values, body


def strip_html_comments(text):
    return re.sub(r"<!--.*?-->", "", text, flags=re.S)


def parse_body(body, matrix, session_id):
    session = session_by_id(matrix, session_id)
    expected_ids = list(session["areas"])
    body = strip_html_comments(body)
    lines = body.splitlines()
    sections = {}
    order = []
    current_id = None
    current_lines = []
    for line in lines:
        match = HEADING_RE.match(line.rstrip())
        if match:
            if current_id is not None:
                sections[current_id] = current_lines
            current_id = match.group(1)
            order.append(current_id)
            current_lines = []
            continue
        if current_id is not None:
            current_lines.append(line)
    if current_id is not None:
        sections[current_id] = current_lines
    if order != expected_ids:
        raise DogfoodError(
            f"area headings must be exactly {', '.join(expected_ids)}; "
            f"found {', '.join(order) or 'none'}")
    parsed = {}
    for area_id in expected_ids:
        parsed[area_id] = parse_area_block(area_id, sections[area_id], matrix)
    return parsed


def parse_area_block(area_id, lines, matrix):
    area = area_by_id(matrix, area_id)
    steps = []
    fields = {}
    findings = []
    current_field = None
    current_finding = None
    finding_fields = {}

    def flush_finding():
        nonlocal current_finding, finding_fields
        if current_finding is not None:
            findings.append({"id": current_finding, "fields": finding_fields})
        current_finding = None
        finding_fields = {}

    for raw_line in lines:
        stripped = raw_line.strip()
        if not stripped:
            continue
        if stripped.startswith("### Finding "):
            flush_finding()
            current_finding = stripped[len("### Finding "):].strip()
            if not current_finding:
                raise DogfoodError(f"{area_id}: empty finding id")
            finding_fields = {}
            current_field = None
            continue
        step_match = STEP_RE.match(stripped)
        if step_match:
            if current_finding is not None:
                raise DogfoodError(f"{area_id}: finding block contains a step")
            steps.append({
                "area": step_match.group(2),
                "number": int(step_match.group(3)),
                "text": step_match.group(4),
                "checked": step_match.group(1).lower() == "x",
            })
            current_field = None
            continue
        field_match = FIELD_RE.match(stripped)
        if field_match and (
                field_match.group(1) in AREA_FIELDS
                or (current_finding is not None
                    and field_match.group(1) in FINDING_FIELDS)):
            name = field_match.group(1)
            value = field_match.group(2).strip()
            if current_finding is not None:
                finding_fields[name] = value
            else:
                fields[name] = value
            current_field = name
            continue
        if current_field is None:
            raise DogfoodError(f"{area_id}: unexpected text: {stripped!r}")
        target = finding_fields if current_finding is not None else fields
        target[current_field] = (target[current_field] + " " + stripped).strip()
    flush_finding()
    if len(steps) != len(area["steps"]):
        raise DogfoodError(
            f"{area_id}: expected {len(area['steps'])} steps, found {len(steps)}")
    for index, (step, expected) in enumerate(zip(steps, area["steps"]), 1):
        if step["area"] != area_id or step["number"] != index:
            raise DogfoodError(f"{area_id}: step {index} has the wrong id")
        if step["text"] != expected:
            raise DogfoodError(
                f"{area_id}.{index}: generated step text was edited")
    for field in ("Route", "Expected", "Watch"):
        if fields.get(field, "") != area[field.lower()]:
            raise DogfoodError(f"{area_id}: generated {field} was edited")
    for field in ("Launch", "Actions", "Observed", "Friction", "Result"):
        if field not in fields:
            fields[field] = ""
    return {"steps": steps, "fields": fields, "findings": findings}


def check_finding(area_id, finding):
    fields = finding["fields"]
    for field in FINDING_FIELDS:
        if field not in fields:
            raise DogfoodError(
                f"{area_id}/{finding['id']}: missing finding field {field}")
    severity = fields["Severity"].strip().upper()
    boundary = fields["Boundary"].strip()
    disposition = fields["Disposition"].strip().lower()
    if severity not in SEVERITIES:
        raise DogfoodError(
            f"{area_id}/{finding['id']}: invalid Severity {severity!r}")
    if boundary not in BOUNDARIES:
        raise DogfoodError(
            f"{area_id}/{finding['id']}: invalid Boundary {boundary!r}")
    if disposition not in DISPOSITIONS:
        raise DogfoodError(
            f"{area_id}/{finding['id']}: invalid Disposition {disposition!r}")
    for field in ("Repro", "Expected", "Actual", "Frequency", "Impact",
                  "Owner", "Reference", "Revisit", "Verification"):
        if not fields[field].strip():
            raise DogfoodError(
                f"{area_id}/{finding['id']}: empty {field}")
    return {
        "id": finding["id"],
        "area": area_id,
        "severity": severity,
        "boundary": boundary,
        "disposition": disposition,
        "fields": fields,
    }


def concrete_observation(value):
    text = value.strip()
    if not text:
        return False
    lowered = re.sub(r"[.!?,;:\s]+$", "", text.lower())
    return lowered not in GENERIC_OBSERVATIONS


def friction_ids(value):
    text = value.strip()
    if not text:
        return None
    if text.upper() == "NONE":
        return []
    return [item.strip() for item in text.split(",") if item.strip()]


def validate_form(path, matrix, root=ROOT, historical=False):
    path = Path(path)
    result = {
        "path": str(path),
        "sha256": "",
        "session": "",
        "attempt": 0,
        "role": "",
        "owner": "",
        "verdict": "",
        "status": "INVALID",
        "credited": False,
        "errors": [],
        "structural_errors": [],
        "incomplete_errors": [],
        "warnings": [],
        "findings": [],
        "areas": {},
        "values": {},
        "packet": {},
    }
    try:
        raw = path.read_bytes()
        result["sha256"] = sha256_bytes(raw)
        text = raw.decode("utf-8")
        values, body = parse_front_matter(text)
    except (OSError, UnicodeDecodeError, DogfoodError) as error:
        result["errors"].append(str(error))
        return result
    result["values"] = values
    result["session"] = values.get("session", "")
    result["attempt"] = values.get("attempt", 0)
    result["role"] = values.get("role", "")
    result["owner"] = values.get("owner", "")
    result["verdict"] = values.get("verdict", "")

    def fail(message, incomplete=False):
        result["errors"].append(message)
        if incomplete:
            result["incomplete_errors"].append(message)
        else:
            result["structural_errors"].append(message)

    unknown = sorted(set(values) - set(FRONT_MATTER_FIELDS))
    if unknown:
        fail(f"unknown front-matter keys: {', '.join(unknown)}")
    for field in FRONT_MATTER_FIELDS:
        if field not in values:
            fail(f"missing front-matter key: {field}")
    if result["structural_errors"]:
        return result
    if values["schema"] != SCHEMA_VERSION:
        fail(f"schema must be {SCHEMA_VERSION}")
    if values["policy"] != POLICY:
        fail(f"policy must be {POLICY}")
    if not isinstance(values["matrix_sha256"], str) or not SHA_RE.match(
            values["matrix_sha256"]):
        fail("matrix_sha256 must be a lowercase SHA-256")
    if values["matrix_sha256"] != matrix_digest(matrix["_path"]):
        fail("matrix_sha256 does not match the current matrix")
    if not isinstance(values["campaign"], str) or not SLUG_RE.match(
            values["campaign"]):
        fail("campaign must be a short slug")
    if values["session"] not in SESSIONS:
        fail("session must be S1-S5")
        return result
    session = session_by_id(matrix, values["session"])
    if not isinstance(values["attempt"], int) or isinstance(
            values["attempt"], bool) or values["attempt"] < 1:
        fail("attempt must be a positive integer")
    if values["role"] not in ROLES:
        fail(f"role must be one of {', '.join(ROLES)}")
    if not isinstance(values["owner"], str) or not SLUG_RE.match(
            values["owner"]):
        fail("owner must be a short alias")
    if values["assistance"] not in ASSISTANCE:
        fail(f"assistance must be one of {', '.join(ASSISTANCE)}")
    if not isinstance(values["assistance_detail"], str) or not values[
            "assistance_detail"].strip():
        fail("assistance_detail must be nonempty", incomplete=True)
    if not isinstance(values["commit"], str) or not GIT_RE.match(
            values["commit"]):
        fail("commit must be a full Git object id")
    if not isinstance(values["tree"], str) or not GIT_RE.match(values["tree"]):
        fail("tree must be a full Git object id")
    if not isinstance(values["binary"], str) or not values["binary"].strip():
        fail("binary must be a relative executable path")
    if not isinstance(values["binary_sha256"], str) or not SHA_RE.match(
            values["binary_sha256"]):
        fail("binary_sha256 must be a lowercase SHA-256")
    if not isinstance(values["build"], str):
        fail("build must be a string")
    for field in ("clean_start", "clean_end", "identity_rechecked"):
        if values[field] not in (True, False, None):
            fail(f"{field} must be a boolean or null")
    for field in ("os", "arch"):
        if not isinstance(values[field], str) or not values[field].strip():
            fail(f"{field} must be nonempty", incomplete=True)
    for field in ("gpu", "driver", "display", "inputs", "audio", "gamepad"):
        if not isinstance(values[field], str):
            fail(f"{field} must be a string")
    if values["public_only"] not in (True, False, None):
        fail("public_only must be a boolean or null")
    if not isinstance(values["runtime_state"], str):
        fail("runtime_state must be a string")
    if not isinstance(values["overrides"], list) or not all(
            isinstance(item, str) for item in values["overrides"]):
        fail("overrides must be a string array")
    for field in ("generated_utc", "start_utc", "end_utc", "signed_utc"):
        if not isinstance(values[field], str):
            fail(f"{field} must be a string")
    if not isinstance(values["retest_of"], list) or not all(
            isinstance(item, str) for item in values["retest_of"]):
        fail("retest_of must be a string array")
    if values["verdict"] not in VERDICTS:
        if values["verdict"] == "":
            fail("verdict is not set yet", incomplete=True)
        else:
            fail("verdict must be PASS or FAIL")
    if not isinstance(values["signed_by"], str):
        fail("signed_by must be a string")
        return result
    expected_areas = list(session["areas"])
    if values["areas"] != expected_areas:
        fail(f"areas must be exactly {', '.join(expected_areas)}")
    if result["structural_errors"]:
        return result

    try:
        parsed = parse_body(body, matrix, values["session"])
    except DogfoodError as error:
        fail(str(error))
        return result

    total_findings = []
    complete = True
    for area_id in expected_areas:
        area = area_by_id(matrix, area_id)
        block = parsed[area_id]
        fields = block["fields"]
        raw_findings = [check_finding(area_id, finding)
                        for finding in block["findings"]]
        ids = [finding["id"] for finding in raw_findings]
        if len(set(ids)) != len(ids):
            fail(f"{area_id}: duplicate finding ids")
        refs = friction_ids(fields["Friction"])
        if refs is None:
            complete = False
            fail(f"{area_id}: Friction is blank (use NONE)", incomplete=True)
            refs = []
        if len(set(refs)) != len(refs):
            fail(f"{area_id}: duplicate finding reference")
        if set(refs) != set(ids):
            fail(f"{area_id}: Friction references must match finding blocks "
                 f"({', '.join(refs) or 'none'} vs {', '.join(ids) or 'none'})")
        for finding in raw_findings:
            if not finding["id"].startswith(f"{values['session']}-"):
                fail(f"{area_id}: finding {finding['id']} must start with "
                     f"{values['session']}-")
        result["findings"].extend(raw_findings)
        total_findings.extend(raw_findings)
        outcome = fields["Result"].strip().upper()
        if outcome not in RESULTS:
            complete = False
            fail(f"{area_id}: Result must be PASS/FAIL/NOT_RUN/PARKED",
                 incomplete=True)
            outcome = ""
        if outcome == "PASS":
            if not all(step["checked"] for step in block["steps"]):
                complete = False
                fail(f"{area_id}: PASS requires every step checked",
                     incomplete=True)
            if not concrete_observation(fields["Observed"]):
                complete = False
                fail(f"{area_id}: Observed must be a concrete result, not blank "
                     f"or generic", incomplete=True)
            for finding in raw_findings:
                if finding["severity"] in ("B", "H", "UNKNOWN"):
                    fail(f"{area_id}: {finding['id']} is "
                         f"{finding['severity']} and cannot PASS")
                if finding["boundary"] in ("P0-external", "P0-correctness",
                                           "P1"):
                    fail(f"{area_id}: {finding['id']} is {finding['boundary']} "
                         f"and cannot PASS")
                if finding["disposition"] == "open":
                    fail(f"{area_id}: {finding['id']} is still open")
                if (finding["severity"] == "M"
                        and finding["disposition"] in ("accepted", "tracked")
                        and (not finding["fields"]["Workaround"].strip()
                             or finding["fields"]["Workaround"].strip().lower()
                             in ("none", "n/a")
                             or not finding["fields"]["Revisit"].strip())):
                    fail(f"{area_id}: {finding['id']} needs a tested workaround "
                         f"and revisit trigger before acceptance")
        elif outcome == "FAIL":
            if not any(step["checked"] for step in block["steps"]) and not raw_findings:
                fail(f"{area_id}: FAIL needs an executed step or a finding",
                     incomplete=True)
            if not concrete_observation(fields["Observed"]):
                complete = False
                fail(f"{area_id}: FAIL needs a concrete observation",
                     incomplete=True)
            if not raw_findings:
                fail(f"{area_id}: FAIL needs at least one finding block",
                     incomplete=True)
        elif outcome == "NOT_RUN":
            if values["verdict"] != "FAIL":
                fail(f"{area_id}: NOT_RUN is only valid in a stopped FAIL session")
            if not fields["Observed"].strip():
                complete = False
                fail(f"{area_id}: NOT_RUN needs a stop reason in Observed",
                     incomplete=True)
        elif outcome == "PARKED":
            if area_id != "E6":
                fail(f"{area_id}: only E6 may be PARKED")
            if not fields["Observed"].strip():
                complete = False
                fail(f"{area_id}: PARKED needs a reason in Observed",
                     incomplete=True)
        result["areas"][area_id] = {
            "result": outcome,
            "checked": sum(1 for step in block["steps"] if step["checked"]),
            "steps": len(block["steps"]),
            "findings": ids,
        }

    if values["role"] == "owner":
        if values["assistance"] in ("assisted-drive", "proxy"):
            result["warnings"].append(
                "owner form declares assisted/proxy driving; it cannot be credited")
        if values["signed_by"] != values["owner"]:
            complete = False
            fail("signed_by must equal owner on an owner form",
                 incomplete=True)
    elif values["signed_by"] != values["owner"]:
        complete = False
        fail("signed_by must equal owner", incomplete=True)

    if values["verdict"] == "PASS":
        bad = [area_id for area_id, info in result["areas"].items()
               if info["result"] not in ("PASS", "PARKED")]
        if bad:
            fail(f"PASS session has non-PASS areas: {', '.join(bad)}")
        for finding in total_findings:
            if finding["severity"] in ("B", "H", "UNKNOWN"):
                fail(f"PASS session contains {finding['severity']} finding "
                     f"{finding['id']}")
            if finding["boundary"] in ("P0-external", "P0-correctness", "P1"):
                fail(f"PASS session contains {finding['boundary']} finding "
                     f"{finding['id']}")
            if finding["disposition"] == "open":
                fail(f"PASS session contains open finding {finding['id']}")
        if values["role"] == "owner":
            if values["assistance"] in ("assisted-drive", "proxy"):
                fail("assisted/proxy driving cannot be credited as an owner PASS")
    elif values["verdict"] == "FAIL":
        failed = [area_id for area_id, info in result["areas"].items()
                  if info["result"] in ("FAIL", "NOT_RUN")]
        if not failed and not any(
                finding["severity"] in ("B", "H", "UNKNOWN")
                or finding["boundary"] in ("P0-external", "P0-correctness",
                                           "P1")
                for finding in total_findings):
            fail("FAIL session has no failed area or serious finding")

    for field in ("clean_start", "clean_end", "identity_rechecked"):
        if values[field] is not True:
            complete = False
            fail(f"{field} must be true before a form can be credited",
                 incomplete=True)
    if values["public_only"] is not True:
        complete = False
        fail("public_only must be true before a form can be credited",
             incomplete=True)
    if values["role"] == "owner" and values["assistance"] in (
            "assisted-drive", "proxy"):
        result["credited"] = False
    if not values["start_utc"] or not values["end_utc"] or not values[
            "signed_utc"]:
        complete = False
        fail("start_utc, end_utc and signed_utc are required",
             incomplete=True)
    else:
        try:
            generated = parse_utc(values["generated_utc"], "generated_utc")
            start = parse_utc(values["start_utc"], "start_utc")
            end = parse_utc(values["end_utc"], "end_utc")
            signed = parse_utc(values["signed_utc"], "signed_utc")
            if not (generated <= start < end <= signed):
                fail("timestamps must satisfy generated <= start < end <= signed")
            if not isinstance(values["duration_s"], int) or isinstance(
                    values["duration_s"], bool) or values["duration_s"] <= 0:
                complete = False
                fail("duration_s must be a positive integer", incomplete=True)
            elif abs(values["duration_s"] - int((end - start).total_seconds())) > 5:
                fail("duration_s must match end_utc - start_utc",
                     incomplete=True)
        except DogfoodError as error:
            fail(str(error))
    for field in ("gpu", "driver", "display", "inputs", "audio", "gamepad"):
        if not values[field].strip():
            complete = False
            fail(f"{field} must be recorded before a form can be credited",
                 incomplete=True)
    if not values["build"].strip():
        complete = False
        fail("build must describe the build/profile", incomplete=True)
    if not values["runtime_state"].strip():
        complete = False
        fail("runtime_state must describe settings/save/cache state",
             incomplete=True)
    if values["session"] == "S5":
        e6 = result["areas"].get("E6", {})
        if e6.get("result") == "PASS" and values["gamepad"] != "approved-present":
            fail("E6 PASS requires gamepad=approved-present")
        if e6.get("result") == "PARKED" and values["gamepad"] not in (
                "parked", "not tested", "absent"):
            fail("E6 PARKED requires gamepad=parked/absent")
    if values["session"] == "S1":
        state = values["runtime_state"].strip().lower()
        if not any(token in state for token in
                   ("fresh", "absent", "first run")):
            fail("S1 runtime_state must record fresh/absent settings and "
                 "save", incomplete=True)

    if historical:
        if result["structural_errors"]:
            result["status"] = "INVALID"
        elif result["incomplete_errors"]:
            result["status"] = "INCOMPLETE"
        else:
            result["status"] = "VALID"
        result["credited"] = False
        return result

    try:
        live = collect_identity(root, values["binary"])
    except DogfoodError as error:
        result["status"] = "STALE"
        result["errors"].append(str(error))
        return result
    if live["commit"] != values["commit"]:
        result["status"] = "STALE"
        result["errors"].append(
            f"commit mismatch: form {values['commit'][:12]} vs HEAD "
            f"{live['commit'][:12]}")
    if live["tree"] != values["tree"]:
        result["status"] = "STALE"
        result["errors"].append("tree mismatch")
    if live["binary_sha256"] != values["binary_sha256"]:
        result["status"] = "STALE"
        result["errors"].append("binary SHA-256 mismatch")
    if result["errors"]:
        if result["status"] == "STALE":
            return result
        if result["structural_errors"]:
            result["status"] = "INVALID"
        elif result["incomplete_errors"]:
            result["status"] = "INCOMPLETE"
        else:
            result["status"] = "INVALID"
        return result
    if not complete:
        result["status"] = "INCOMPLETE"
        return result
    result["status"] = "VALID"
    result["credited"] = (
        values["role"] == "owner"
        and values["verdict"] == "PASS"
        and values["assistance"] not in ("assisted-drive", "proxy")
        and values["signed_by"] == values["owner"]
        and values["clean_start"] is True
        and values["clean_end"] is True
        and values["identity_rechecked"] is True
        and values["public_only"] is True
    )
    return result


def canonical_packet(forms, matrix_sha, campaign, commit, tree, binary_sha,
                     feedback=None):
    entries = []
    for result in sorted(forms, key=lambda item: (
            item["values"].get("session", ""),
            item["values"].get("attempt", 0),
            item["path"])):
        values = result["values"]
        entries.append({
            "id": f"{values.get('session', '?')}-{values.get('attempt', 0):02d}",
            "sha256": result["sha256"],
        })
    payload = {
        "policy": POLICY,
        "matrix_sha256": matrix_sha,
        "campaign": campaign,
        "commit": commit,
        "tree": tree,
        "binary_sha256": binary_sha,
        "forms": entries,
    }
    #ai: v2 feedback bytes are part of the packet digest; v1 packets keep
    #   their historical main-only digest.
    if feedback:
        payload["feedback"] = sorted(
            feedback, key=lambda item: (
                item["session"], item["attempt"], item["sha256"]))
    encoded = json.dumps(payload, sort_keys=True,
                         separators=(",", ":")).encode("utf-8")
    return sha256_bytes(encoded), payload


def summarize(directory, matrix, root=ROOT, owner="", review_path=None,
              historical=False):
    directory = Path(directory)
    if not directory.is_dir():
        raise DogfoodError(f"campaign directory missing: {directory}")
    paths = sorted(
        path for path in directory.glob("*.md")
        if path.is_file() and not path.name.endswith("-feedback.md"))
    if not paths:
        raise DogfoodError(f"no forms in campaign directory: {directory}")
    results = [validate_form(path, matrix, root=root, historical=historical)
               for path in paths]
    identity_forms = [item for item in results
                      if item["values"].get("commit")]
    if not identity_forms:
        raise DogfoodError("no readable forms in campaign directory")
    identities = {
        (item["values"].get("commit"), item["values"].get("tree"),
         item["values"].get("binary_sha256")) for item in identity_forms}
    lead = identity_forms[0]["values"]
    summary = {
        "directory": str(directory),
        "forms": results,
        "campaign": lead.get("campaign", ""),
        "commit": lead.get("commit", ""),
        "tree": lead.get("tree", ""),
        "binary_sha256": lead.get("binary_sha256", ""),
        "credited": {},
        "missing": [],
        "failed": [],
        "invalid": [],
        "incomplete": [],
        "proxy": 0,
        "observer": 0,
        "owner_forms": 0,
        "feedback": {},
        "findings": [],
        "severity_counts": {severity: 0 for severity in SEVERITIES},
        "disposition_counts": {disposition: 0 for disposition in DISPOSITIONS},
        "status": "HOLD",
        "packet_sha256": "",
        "packet": {},
    }
    if len(identities) != 1:
        summary["status"] = "HOLD"
        summary["invalid"].append("mixed commit/tree/binary identity")
    campaigns = {item["values"].get("campaign")
                 for item in identity_forms}
    if len(campaigns) != 1:
        summary["invalid"].append("mixed campaign identity")
    form_by_key = {}
    for item in results:
        session = item["values"].get("session")
        attempt = item["values"].get("attempt")
        if session in SESSIONS and isinstance(attempt, int):
            form_by_key[(session, attempt)] = item
    by_session = {session: [] for session in SESSIONS}
    latest_seen = {}
    seen_attempts = set()
    for item in results:
        session = item["values"].get("session")
        attempt = item["values"].get("attempt")
        if session in SESSIONS and isinstance(attempt, int):
            key = (session, attempt)
            if key in seen_attempts:
                summary["invalid"].append(
                    f"{session}-{attempt:02d}: duplicate attempt number")
            seen_attempts.add(key)
            latest_seen[session] = max(latest_seen.get(session, 0), attempt)
        if item["status"] == "VALID":
            if session in by_session:
                by_session[session].append(item)
        elif item["status"] == "INVALID":
            summary["invalid"].append(f"{Path(item['path']).name}: invalid")
        else:
            summary["incomplete"].append(f"{Path(item['path']).name}: "
                                         f"{item['status'].lower()}")
        if item["role"] == "ai-proxy":
            summary["proxy"] += 1
        if item["role"] == "observer":
            summary["observer"] += 1
        if item["role"] == "owner":
            summary["owner_forms"] += 1
        summary["findings"].extend(item["findings"])
    for session in SESSIONS:
        attempts = by_session[session]
        if not attempts:
            summary["missing"].append(session)
            continue
        attempts.sort(key=lambda item: item["values"]["attempt"])
        latest = attempts[-1]
        if latest_seen.get(session, 0) > latest["values"]["attempt"]:
            if latest["verdict"] == "FAIL":
                summary["failed"].append(session)
            else:
                summary["missing"].append(session)
                summary["incomplete"].append(
                    f"{session}: newer attempt is not a valid PASS")
            continue
        if latest["credited"]:
            summary["credited"][session] = (
                f"{session}-{latest['values']['attempt']:02d}")
        elif latest["verdict"] == "FAIL":
            summary["failed"].append(session)
        else:
            summary["missing"].append(session)
    for session in summary["failed"]:
        if session in summary["missing"]:
            summary["missing"].remove(session)
    credited_owners = set()
    for session in summary["credited"]:
        attempt = int(summary["credited"][session].rsplit("-", 1)[1])
        form = form_by_key.get((session, attempt))
        if form:
            credited_owners.add(form["values"].get("owner"))
    if len(credited_owners) > 1:
        summary["invalid"].append("credited forms have mixed owners")
    for finding in summary["findings"]:
        summary["severity_counts"][finding["severity"]] += 1
        summary["disposition_counts"][finding["disposition"]] += 1
    feedback_by_session = {}
    v2_by_key = {}
    v1_by_session = {}
    v2_entries = []
    for path in sorted(directory.glob("*-feedback.md")):
        result = validate_feedback_form(path, matrix, root=root,
                                        historical=historical)
        session = result.get("session")
        if session not in SESSIONS:
            continue
        if result["values"].get("feedback_schema") == FEEDBACK_SCHEMA_VERSION:
            key = (session, result.get("attempt"))
            if key in v2_by_key:
                for duplicate in (v2_by_key[key], result):
                    duplicate["status"] = "INVALID"
                    duplicate["errors"].append(
                        "duplicate feedback tree for session/attempt")
                summary["invalid"].append(
                    f"{Path(result['path']).name}: duplicate feedback tree")
                continue
            v2_by_key[key] = result
            form = form_by_key.get(key)
            binding_errors = []
            if not form:
                binding_errors.append("feedback has no matching main attempt")
            else:
                if result.get("main_sha256") != form["sha256"]:
                    binding_errors.append(
                        "feedback main_sha256 does not match the main form")
                for field in ("owner", "campaign", "role", "commit", "tree",
                              "binary", "binary_sha256"):
                    if result["values"].get(field) != form["values"].get(field):
                        binding_errors.append(
                            f"feedback {field} does not match the main form")
            if binding_errors:
                result["status"] = "INVALID"
                result["errors"].extend(binding_errors)
                summary["invalid"].append(
                    f"{Path(result['path']).name}: feedback binding")
            v2_entries.append({
                "session": session,
                "attempt": result.get("attempt") or 0,
                "sha256": result["sha256"],
                "main_sha256": result.get("main_sha256", ""),
            })
        else:
            if session in v1_by_session:
                for duplicate in (v1_by_session[session], result):
                    duplicate["status"] = "INVALID"
                    duplicate["errors"].append(
                        "duplicate v1 feedback tree for session")
                summary["invalid"].append(
                    f"{Path(result['path']).name}: duplicate feedback tree")
                continue
            v1_by_session[session] = result
    for session in SESSIONS:
        if session in v1_by_session and any(
                key[0] == session for key in v2_by_key):
            summary["invalid"].append(
                f"{session}: mixed v1/v2 feedback trees")
        credited = summary["credited"].get(session)
        chosen = None
        if credited:
            attempt = int(credited.rsplit("-", 1)[1])
            chosen = v2_by_key.get((session, attempt))
        if chosen is None:
            keys = sorted(key for key in v2_by_key if key[0] == session)
            if keys:
                chosen = v2_by_key[keys[-1]]
        if chosen is None:
            chosen = v1_by_session.get(session)
        if chosen:
            feedback_by_session[session] = chosen
    summary["feedback"] = feedback_by_session
    unresolved = []
    for finding in summary["findings"]:
        if finding["disposition"] == "open":
            unresolved.append(finding["id"])
        elif (finding["severity"] in ("B", "H", "UNKNOWN")
              or finding["boundary"] in ("P0-external", "P0-correctness",
                                         "P1")):
            if finding["disposition"] not in ("verified-fix", "invalid-setup"):
                unresolved.append(finding["id"])
    summary["unresolved"] = sorted(set(unresolved))
    summary["packet_sha256"], summary["packet"] = canonical_packet(
        results, matrix_digest(matrix["_path"]), summary["campaign"],
        summary["commit"], summary["tree"], summary["binary_sha256"],
        feedback=v2_entries)
    ready = (
        len(summary["credited"]) == len(SESSIONS)
        and not summary["missing"]
        and not summary["failed"]
        and not summary["invalid"]
        and not summary["unresolved"]
        and len(identities) == 1
    )
    if ready:
        summary["status"] = "READY_FOR_OWNER_REVIEW"
    if ready and review_path:
        review_errors = check_review(review_path, summary, owner)
        summary["review_errors"] = review_errors
        if not review_errors:
            summary["status"] = "GATE1_ATTESTED"
    return summary


def default_feedback():
    return {
        "overall": 0,
        "confidence": 0,
        "highlights": "",
        "blockers": "",
        "themes": [],
        "recommendations": [],
        "next_actions": [],
    }


def feedback_errors(feedback):
    errors = []
    if not isinstance(feedback, dict):
        return ["review feedback must be an object"]
    for field in ("overall", "confidence"):
        value = feedback.get(field)
        if (not isinstance(value, int) or isinstance(value, bool)
                or not 1 <= value <= 5):
            errors.append(f"review feedback {field} must be 1-5")
    for field in ("highlights", "blockers"):
        if not isinstance(feedback.get(field), str) or not feedback[field].strip():
            errors.append(f"review feedback {field} is empty")
    for field in ("themes", "recommendations", "next_actions"):
        value = feedback.get(field)
        if not isinstance(value, list) or not all(
                isinstance(item, str) and item.strip() for item in value):
            errors.append(f"review feedback {field} must be a string array")
    return errors


def check_review(path, summary, owner=""):
    errors = []
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        return [f"review unreadable: {error}"]
    for field in ("schema", "policy", "campaign", "commit", "tree",
                  "binary_sha256", "packet_sha256", "credited_attempts",
                  "dispositions", "scope_gaps", "reviewer", "independent",
                  "conflicts", "owner", "decision", "signed_utc", "feedback"):
        if field not in data:
            errors.append(f"review missing {field}")
    if errors:
        return errors
    errors.extend(feedback_errors(data["feedback"]))
    if data["schema"] != SCHEMA_VERSION:
        errors.append("review schema mismatch")
    if data["policy"] != POLICY:
        errors.append("review policy mismatch")
    for field in ("campaign", "commit", "tree", "binary_sha256",
                  "packet_sha256"):
        if data[field] != summary.get(field):
            errors.append(f"review {field} mismatch")
    if data["decision"] != "PASS":
        errors.append("review decision is not PASS")
    if owner and data["owner"] != owner:
        errors.append("review owner does not match --owner")
    credited_forms = {}
    for session in SESSIONS:
        credited = summary["credited"].get(session)
        if not credited:
            continue
        try:
            attempt = int(credited.rsplit("-", 1)[1])
        except (ValueError, IndexError):
            errors.append(f"credited attempt is malformed for {session}")
            continue
        form = next((item for item in summary["forms"]
                     if item["values"].get("session") == session
                     and item["values"].get("attempt") == attempt), None)
        if not form:
            errors.append(f"credited form is missing for {session}")
            continue
        credited_forms[session] = form
        if form["values"].get("owner") != data["owner"]:
            errors.append(
                f"credited form owner does not match review for {session}")
        if form["values"].get("campaign") != summary["campaign"]:
            errors.append(
                f"credited form campaign does not match summary for {session}")
        feedback = summary["feedback"].get(session)
        if (feedback and feedback["values"].get("feedback_schema")
                == FEEDBACK_SCHEMA_VERSION):
            values = feedback["values"]
            if values.get("attempt") != attempt:
                errors.append(
                    f"feedback attempt does not match credit for {session}")
            if values.get("main_sha256") != form["sha256"]:
                errors.append(
                    f"feedback main hash does not match credited form for "
                    f"{session}")
            if values.get("owner") != data["owner"]:
                errors.append(
                    f"feedback owner does not match review for {session}")
            if values.get("campaign") != summary["campaign"]:
                errors.append(
                    f"feedback campaign does not match summary for {session}")
    if not isinstance(data["reviewer"], str) or not data["reviewer"].strip():
        errors.append("review reviewer is empty")
    if data["independent"] not in (True, False):
        errors.append("review independent must be boolean")
    if not isinstance(data["conflicts"], str):
        errors.append("review conflicts must be a string")
    if not isinstance(data["scope_gaps"], list) or not all(
            isinstance(item, str) for item in data["scope_gaps"]):
        errors.append("review scope_gaps must be a string array")
    try:
        signed = parse_utc(data["signed_utc"], "review signed_utc")
        signatures = [
            parse_utc(item["values"]["signed_utc"], "form signed_utc")
            for item in summary["forms"] if item["status"] == "VALID"]
        signatures.extend(
            parse_utc(item["values"]["signed_utc"], "feedback signed_utc")
            for item in summary["feedback"].values()
            if item["status"] == "VALID")
        if signatures and signed < max(signatures):
            errors.append(
                "review signed_utc predates a main/feedback signature")
    except (DogfoodError, ValueError) as error:
        errors.append(str(error))
    credited = data["credited_attempts"]
    if not isinstance(credited, dict):
        errors.append("review credited_attempts must be an object")
    else:
        for session in SESSIONS:
            if credited.get(session) != summary["credited"].get(session):
                errors.append(f"review credited_attempts mismatch for {session}")
    dispositions = data["dispositions"]
    if not isinstance(dispositions, list):
        errors.append("review dispositions must be a list")
    else:
        covered = {}
        for item in dispositions:
            if not isinstance(item, dict) or "id" not in item:
                errors.append("review disposition needs an id")
                continue
            covered[item["id"]] = item
        for finding in summary["findings"]:
            if finding["id"] not in covered:
                errors.append(f"review missing disposition for {finding['id']}")
                continue
            decision = covered[finding["id"]].get("decision", "")
            if not decision:
                errors.append(f"review disposition {finding['id']} is blank")
            elif finding["severity"] in ("B", "H", "UNKNOWN") or finding[
                    "boundary"] in ("P0-external", "P0-correctness", "P1"):
                if decision not in ("verified-fix", "invalid-setup"):
                    errors.append(
                        f"review disposition {finding['id']} must be "
                        f"verified-fix or invalid-setup")
    for session in summary["credited"]:
        feedback = summary.get("feedback", {}).get(session)
        if not feedback:
            errors.append(f"review missing feedback for {session}")
        elif feedback["status"] != "VALID":
            errors.append(
                f"review feedback for {session} is {feedback['status']}")
    return errors


def review_template(summary, owner):
    dispositions = []
    for finding in summary["findings"]:
        dispositions.append({
            "id": finding["id"],
            "severity": finding["severity"],
            "decision": "",
            "rationale": "",
            "reference": "",
            "revisit": "",
        })
    return {
        "schema": SCHEMA_VERSION,
        "policy": POLICY,
        "campaign": summary["campaign"],
        "commit": summary["commit"],
        "tree": summary["tree"],
        "binary_sha256": summary["binary_sha256"],
        "packet_sha256": summary["packet_sha256"],
        "credited_attempts": dict(summary["credited"]),
        "dispositions": dispositions,
        "scope_gaps": [],
        "feedback": default_feedback(),
        "reviewer": "",
        "independent": False,
        "conflicts": "none",
        "owner": owner,
        "decision": "",
        "signed_utc": "",
    }


def load_review(path):
    if not path:
        return {}
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def latest_valid_forms(summary):
    latest = {}
    for item in summary["forms"]:
        if item["status"] != "VALID":
            continue
        session = item["values"].get("session")
        attempt = item["values"].get("attempt")
        if session in SESSIONS and isinstance(attempt, int):
            if (session not in latest
                    or attempt > latest[session]["values"]["attempt"]):
                latest[session] = item
    return latest


def render_feedback_nodes(nodes, lines, indent=0):
    for node in nodes:
        rating = (f" (rating {node['rating']}/5)"
                  if node.get("rating") else "")
        status = ("" if node["status"] == "resolved"
                  else f" [{node['status']}]")
        prefix = "  " * indent
        lines.append(f"{prefix}- {node['id']} — {node['question']}"
                     f"{rating}{status}")
        lines.append(f"{prefix}  Answer: {node['answer']}")
        if node.get("children"):
            render_feedback_nodes(node["children"], lines, indent + 1)


def render_report(summary, review):
    latest = latest_valid_forms(summary)
    feedback = review.get("feedback", {}) if isinstance(review, dict) else {}
    lines = [f"# Dogfooding report — {summary['campaign'] or 'campaign'}", ""]
    lines.append(f"- Commit: `{summary['commit']}`")
    lines.append(f"- Binary SHA-256: `{summary['binary_sha256']}`")
    lines.append(f"- Status: **{summary['status']}**")
    lines.append(f"- Packet SHA-256: `{summary['packet_sha256']}`")
    lines.append(f"- Credited: {len(summary['credited'])}/{len(SESSIONS)}")
    if summary["failed"]:
        lines.append(f"- Failed: {', '.join(summary['failed'])}")
    if summary["missing"]:
        lines.append(f"- Missing: {', '.join(summary['missing'])}")
    lines.append("")
    lines.append("## Executive feedback")
    lines.append("")
    if feedback:
        lines.append(f"- Overall: {feedback.get('overall', '?')}/5")
        lines.append(f"- Confidence: {feedback.get('confidence', '?')}/5")
        lines.append(f"- Highlights: {feedback.get('highlights', '')}")
        lines.append(f"- Blockers: {feedback.get('blockers', '')}")
        for key in ("themes", "recommendations", "next_actions"):
            values = feedback.get(key, [])
            lines.append(f"- {key.replace('_', ' ').title()}: "
                         + ("; ".join(values) if values else "none"))
    else:
        lines.append("No campaign feedback block was found in the review.")
    lines.append("")
    lines.append("## Sessions")
    lines.append("")
    lines.append("| Session | Verdict | Areas | Findings | Feedback |")
    lines.append("|---|---|---|---|---|")
    for session in SESSIONS:
        form = latest.get(session)
        verdict = form["verdict"] if form else "missing"
        areas = form["areas"] if form else {}
        passed = sum(1 for info in areas.values()
                     if info["result"] in ("PASS", "PARKED"))
        findings = len(form["findings"]) if form else 0
        fb = summary["feedback"].get(session)
        fb_status = fb["status"] if fb else "missing"
        lines.append(f"| {session} | {verdict} | "
                     f"{passed}/{len(areas) if areas else 0} | "
                     f"{findings} | {fb_status} |")
    lines.append("")
    for session in SESSIONS:
        form = latest.get(session)
        if not form:
            continue
        lines.append(f"### {session} — {form['verdict']}")
        lines.append("")
        fb = summary["feedback"].get(session)
        if fb:
            if fb["status"] != "VALID":
                lines.append(f"Feedback: {fb['status']}")
                for error in fb["errors"]:
                    lines.append(f"- {error}")
            if fb["nodes"]:
                render_feedback_nodes([node for node in fb["nodes"]
                                       if node["level"] == 2], lines)
        else:
            lines.append("Feedback: missing")
        lines.append("")
        if form["findings"]:
            lines.append("| Finding | Severity | Disposition | Impact |")
            lines.append("|---|---|---|---|")
            for finding in form["findings"]:
                lines.append(
                    f"| {finding['id']} | {finding['severity']} | "
                    f"{finding['disposition']} | "
                    f"{finding['fields'].get('Impact', '')} |")
            lines.append("")
    lines.append("## Findings")
    lines.append("")
    if summary["findings"]:
        lines.append("| Finding | Area | Severity | Boundary | "
                     "Disposition | Impact |")
        lines.append("|---|---|---|---|---|---|")
        for finding in summary["findings"]:
            lines.append(
                f"| {finding['id']} | {finding['area']} | "
                f"{finding['severity']} | {finding['boundary']} | "
                f"{finding['disposition']} | "
                f"{finding['fields'].get('Impact', '')} |")
    else:
        lines.append("No findings.")
    lines.append("")
    if review:
        lines.append("## Review")
        lines.append("")
        lines.append(f"- Decision: {review.get('decision', '')}")
        lines.append(f"- Reviewer: {review.get('reviewer', '')}")
        lines.append(f"- Independent: {review.get('independent', '')}")
        lines.append(f"- Conflicts: {review.get('conflicts', '')}")
        if review.get("scope_gaps"):
            lines.append("- Scope gaps: " + "; ".join(review["scope_gaps"]))
        if summary.get("review_errors"):
            lines.append("- Review errors: "
                         + "; ".join(summary["review_errors"]))
        lines.append("")
    lines.append("---")
    lines.append("Private owner dogfooding report. Not a public release claim.")
    return "\n".join(lines) + "\n"


def check_report_output(directory, out, review=None):
    directory = Path(directory).resolve()
    out = Path(out).resolve()
    if out == directory or directory in out.parents:
        raise DogfoodError(
            "report output must be outside the campaign scan directory")
    if review and out == Path(review).resolve():
        raise DogfoodError("report output must not overwrite the review")
    return out


def report_command(args):
    matrix = load_matrix(args.matrix)
    summary = summarize(args.dir, matrix, root=args.root, owner=args.owner,
                        review_path=args.review)
    review = load_review(args.review)
    if args.json:
        feedback = review.get("feedback", {}) if review else {}
        print(json.dumps({
            "campaign": summary["campaign"],
            "commit": summary["commit"],
            "binary_sha256": summary["binary_sha256"],
            "status": summary["status"],
            "credited": summary["credited"],
            "failed": summary["failed"],
            "missing": summary["missing"],
            "packet_sha256": summary["packet_sha256"],
            "feedback_overall": feedback.get("overall"),
            "feedback_confidence": feedback.get("confidence"),
            "feedback": {
                session: {
                    "status": item["status"],
                    "questions": len(item["nodes"]),
                } for session, item in summary["feedback"].items()
            },
            "review_errors": summary.get("review_errors", []),
        }, indent=2, sort_keys=True))
        return 0
    report = render_report(summary, review)
    if args.out:
        out = check_report_output(args.dir, args.out, args.review)
        out = check_output_path(args.root, out, explicit=True)
        if args.force and out.exists():
            out.write_text(report, encoding="utf-8")
            os.chmod(out, 0o600)
        else:
            exclusive_write(out, report)
        print(f"DOGFOOD_REPORT: wrote {out}")
    else:
        print(report, end="")
    return 0


def doc_block(matrix):
    lines = [
        "<!-- dogfood-matrix:begin -->",
        "### Session cards",
        "",
        "| Session | Goal | Required IDs | Working time |",
        "|---|---|---|---|",
    ]
    for session in matrix["session"]:
        lines.append(
            f"| {session['id']} | {session['goal']} | "
            f"{', '.join(session['areas'])} | {session['time_guide']} |")
    lines += [
        "",
        "### Area checklist",
        "",
        "| ID | Session | Area | Route | Expected result | Impact |",
        "|---|---|---|---|---|---|",
    ]
    for area in matrix["area"]:
        lines.append(
            f"| {area['id']} | {area['session']} | {area['title']} | "
            f"{area['route']} | {area['expected']} | {area['impact']} |")
    lines.append("<!-- dogfood-matrix:end -->")
    return "\n".join(lines)


def matrix_command(args):
    matrix = load_matrix(args.matrix)
    matrix["_path"] = str(Path(args.matrix))
    if args.check_doc:
        doc = Path(args.doc)
        if not doc.is_file():
            raise DogfoodError(f"doc missing: {doc}")
        text = doc.read_text(encoding="utf-8")
        start = text.find("<!-- dogfood-matrix:begin -->")
        end = text.find("<!-- dogfood-matrix:end -->")
        if start < 0 or end < 0 or end < start:
            raise DogfoodError("doc is missing the dogfood-matrix markers")
        current = text[start:end + len("<!-- dogfood-matrix:end -->")]
        expected = doc_block(matrix)
        if current.strip() != expected.strip():
            raise DogfoodError("docs/dogfooding.md matrix block is stale; "
                               "run `python3 scripts/dogfood.py matrix`")
        print("DOGFOOD_MATRIX: PASS — docs block is current")
        return 0
    if args.json:
        print(json.dumps(matrix, indent=2, sort_keys=True))
        return 0
    print(doc_block(matrix))
    return 0


def print_validation(result, require_pass=False):
    label = {
        "VALID": "VALID",
        "INCOMPLETE": "INCOMPLETE",
        "STALE": "STALE",
        "INVALID": "INVALID",
    }.get(result["status"], result["status"])
    role = result["role"] or "unknown"
    verdict = result["verdict"] or "unfinished"
    print(f"DOGFOOD VALIDATE: {label} {role.upper()} {verdict}")
    print(f"path: {result['path']}")
    print(f"session: {result['session'] or '?'} attempt "
          f"{result['attempt'] or '?'}")
    if result["areas"]:
        passed = sum(1 for info in result["areas"].values()
                     if info["result"] in ("PASS", "PARKED"))
        print(f"areas: {passed}/{len(result['areas'])} pass/parked; "
              f"findings: {len(result['findings'])}")
    if result["errors"]:
        print("errors:")
        for error in result["errors"]:
            print(f"  - {error}")
    if result["warnings"]:
        print("warnings:")
        for warning in result["warnings"]:
            print(f"  - {warning}")
    code = 0 if result["status"] == "VALID" else 1
    if require_pass and result["verdict"] != "PASS":
        code = 1
    return code


def validate_command(args):
    matrix = load_matrix(args.matrix)
    matrix["_path"] = str(Path(args.matrix))
    result = validate_form(args.form, matrix, root=args.root,
                           historical=args.historical)
    if args.json:
        print(json.dumps({
            "status": result["status"],
            "verdict": result["verdict"],
            "credited": result["credited"],
            "session": result["session"],
            "attempt": result["attempt"],
            "errors": result["errors"],
            "warnings": result["warnings"],
            "findings": [finding["id"] for finding in result["findings"]],
            "areas": result["areas"],
        }, indent=2, sort_keys=True))
        code = 0 if result["status"] == "VALID" else 1
        if args.require_pass and result["verdict"] != "PASS":
            code = 1
        return code
    return print_validation(result, require_pass=args.require_pass)


def summary_command(args):
    matrix = load_matrix(args.matrix)
    matrix["_path"] = str(Path(args.matrix))
    summary = summarize(args.dir, matrix, root=args.root, owner=args.owner,
                        review_path=args.review, historical=args.historical)
    if args.json:
        print(json.dumps({
            "status": summary["status"],
            "campaign": summary["campaign"],
            "commit": summary["commit"],
            "binary_sha256": summary["binary_sha256"],
            "credited": summary["credited"],
            "missing": summary["missing"],
            "failed": summary["failed"],
            "invalid": summary["invalid"],
            "incomplete": summary["incomplete"],
            "unresolved": summary["unresolved"],
            "proxy_forms": summary["proxy"],
            "observer_forms": summary["observer"],
            "owner_forms": summary["owner_forms"],
            "severity_counts": summary["severity_counts"],
            "disposition_counts": summary["disposition_counts"],
            "findings": [finding["id"] for finding in summary["findings"]],
            "packet_sha256": summary["packet_sha256"],
            "feedback": {
                session: {
                    "status": item["status"],
                    "questions": len(item["nodes"]),
                    "errors": item["errors"],
                } for session, item in summary["feedback"].items()
            },
            "review_errors": summary.get("review_errors", []),
        }, indent=2, sort_keys=True))
        return 0 if summary["status"] in (
            "READY_FOR_OWNER_REVIEW", "GATE1_ATTESTED") else 1
    print(f"DOGFOOD SUMMARY: {summary['status']}")
    print(f"campaign: {summary['campaign']}")
    print(f"commit: {summary['commit'][:12] if summary['commit'] else '?'}")
    print(f"credited: {len(summary['credited'])}/{len(SESSIONS)} "
          f"({', '.join(summary['credited']) or 'none'})")
    if summary["missing"]:
        print(f"missing: {', '.join(summary['missing'])}")
    if summary["failed"]:
        print(f"failed: {', '.join(summary['failed'])}")
    if summary["invalid"]:
        print(f"invalid: {', '.join(summary['invalid'])}")
    if summary["incomplete"]:
        print(f"incomplete: {', '.join(summary['incomplete'])}")
    if summary["unresolved"]:
        print(f"unresolved findings: {', '.join(summary['unresolved'])}")
    if summary["proxy"]:
        print(f"proxy forms (not credited): {summary['proxy']}")
    if summary["observer"]:
        print(f"observer forms (not credited): {summary['observer']}")
    counted = {key: value for key, value in summary["severity_counts"].items()
               if value}
    if counted:
        print("findings by severity: "
              + ", ".join(f"{key} {value}" for key, value in counted.items()))
    counted = {key: value for key, value in summary["disposition_counts"].items()
               if value}
    if counted:
        print("findings by disposition: "
              + ", ".join(f"{key} {value}" for key, value in counted.items()))
    feedback_states = []
    for session in SESSIONS:
        item = summary["feedback"].get(session)
        feedback_states.append(
            f"{session} {item['status'].lower() if item else 'missing'}")
    print("feedback: " + ", ".join(feedback_states))
    print(f"packet_sha256: {summary['packet_sha256']}")
    if summary.get("review_errors"):
        print("review errors:")
        for error in summary["review_errors"]:
            print(f"  - {error}")
    if args.review_template:
        template = review_template(summary, args.owner)
        written = exclusive_write(
            check_output_path(args.root, args.review_template, explicit=True),
            json.dumps(template, indent=2, sort_keys=True) + "\n")
        print(f"review template: {written}")
    ready = summary["status"] in ("READY_FOR_OWNER_REVIEW", "GATE1_ATTESTED")
    if args.require_ready and not ready:
        return 1
    if args.require_attested and summary["status"] != "GATE1_ATTESTED":
        return 1
    return 0


def gold_check_command(args):
    import gate_receipt

    matrix = load_matrix(args.matrix)
    matrix["_path"] = str(Path(args.matrix))
    summary = summarize(args.dir, matrix, root=args.root, owner=args.owner,
                        review_path=args.review)
    reasons = []
    if summary["status"] != "GATE1_ATTESTED":
        reasons.append(f"walk status is {summary['status']}, not GATE1_ATTESTED")
    try:
        receipt = gate_receipt.load(args.receipt)
        gate_receipt.verify(receipt)
    except (OSError, ValueError) as error:
        reasons.append(f"receipt invalid: {error}")
        receipt = {}
    if receipt:
        counts = receipt.get("counts", {})
        request = receipt.get("request", {})
        git_info = receipt.get("git", {})
        binary = receipt.get("binary", {})
        if counts.get("total") != 212:
            reasons.append("receipt does not cover the 212-gate release matrix")
        if counts.get("failed") or counts.get("skipped") or counts.get("blocked"):
            reasons.append("receipt has failed/skipped/blocked gates")
        if counts.get("cached", 0):
            reasons.append("receipt contains cached gates")
        if receipt.get("outcome") != "PASS":
            reasons.append("receipt outcome is not PASS")
        if receipt.get("context") != "release":
            reasons.append("receipt context is not release")
        if request.get("mode") != "plan" or request.get("plan") != "release":
            reasons.append("receipt is not a release-plan receipt")
        if request.get("strict") is not True:
            reasons.append("receipt is not strict")
        if request.get("cache") is not False:
            reasons.append("receipt is not uncached")
        if request.get("only") is not None or request.get("exclude"):
            reasons.append("receipt has a gate filter")
        if git_info.get("head") != summary["commit"]:
            reasons.append("receipt HEAD does not match the walk")
        if git_info.get("tracked_dirty") is not False:
            reasons.append("receipt tree is not clean")
        if binary.get("sha256") != summary["binary_sha256"]:
            reasons.append("receipt binary does not match the walk")
    if args.json:
        print(json.dumps({
            "status": "SUPPORTED_FOR_OWNER_ASSERTION" if not reasons else "HOLD",
            "reasons": reasons,
            "walk": summary["status"],
            "packet_sha256": summary["packet_sha256"],
        }, indent=2, sort_keys=True))
    else:
        print("DOGFOOD GOLD-CHECK: "
              + ("SUPPORTED_FOR_OWNER_ASSERTION" if not reasons else "HOLD"))
        for reason in reasons:
            print(f"  - {reason}")
        print(f"packet_sha256: {summary['packet_sha256']}")
    return 0 if not reasons else 1


def build_parser():
    parser = argparse.ArgumentParser(
        description="Generate and validate private gX owner dogfood forms.")
    parser.add_argument("--matrix", type=Path, default=DEFAULT_MATRIX,
                        help="matrix TOML (default: scripts/dogfood_matrix.toml)")
    parser.add_argument("--root", type=Path, default=ROOT,
                        help="repository root (default: this checkout)")
    subparsers = parser.add_subparsers(dest="command", required=True)

    new = subparsers.add_parser("new", help="generate one session form")
    new.add_argument("--session", choices=SESSIONS)
    new.add_argument("--area", action="append", default=[],
                     help="highlight an area; the whole card is still generated")
    new.add_argument("--owner", required=True)
    new.add_argument("--role", required=True, choices=ROLES)
    new.add_argument("--attempt", type=int, default=1)
    new.add_argument("--campaign")
    new.add_argument("--out", type=Path)
    new.add_argument("--binary", default=DEFAULT_BINARY)
    new.add_argument("--interactive", action="store_true")
    new.add_argument("--json", action="store_true")
    new.set_defaults(func=new_command)

    validate = subparsers.add_parser("validate", help="validate one form")
    validate.add_argument("form", type=Path)
    validate.add_argument("--historical", action="store_true")
    validate.add_argument("--require-pass", action="store_true")
    validate.add_argument("--json", action="store_true")
    validate.set_defaults(func=validate_command)

    feedback = subparsers.add_parser(
        "feedback", help="generate or validate per-session feedback")
    feedback_sub = feedback.add_subparsers(dest="feedback_command",
                                           required=True)
    fb_new = feedback_sub.add_parser(
        "new", help="generate v2 feedback from a signed main form")
    fb_new.add_argument("--from-form", type=Path, required=True)
    fb_new.add_argument("--session", choices=SESSIONS)
    fb_new.add_argument("--owner")
    fb_new.add_argument("--role", choices=ROLES)
    fb_new.add_argument("--campaign")
    fb_new.add_argument("--out", type=Path)
    fb_new.add_argument("--json", action="store_true")
    fb_validate = feedback_sub.add_parser("validate",
                                          help="validate one feedback form")
    fb_validate.add_argument("form", type=Path)
    fb_validate.add_argument("--historical", action="store_true")
    fb_validate.add_argument("--json", action="store_true")
    feedback.set_defaults(func=feedback_command)

    report = subparsers.add_parser(
        "report", help="render a private how-it-went report")
    report.add_argument("--dir", type=Path, required=True)
    report.add_argument("--owner", default="")
    report.add_argument("--review", type=Path)
    report.add_argument("--out", type=Path)
    report.add_argument("--force", action="store_true")
    report.add_argument("--json", action="store_true")
    report.set_defaults(func=report_command)

    summary = subparsers.add_parser("summary", help="summarize a campaign")
    summary.add_argument("--dir", type=Path, required=True)
    summary.add_argument("--owner", default="")
    summary.add_argument("--review", type=Path)
    summary.add_argument("--review-template", type=Path)
    summary.add_argument("--historical", action="store_true")
    summary.add_argument("--require-ready", action="store_true")
    summary.add_argument("--require-attested", action="store_true")
    summary.add_argument("--json", action="store_true")
    summary.set_defaults(func=summary_command)

    matrix = subparsers.add_parser("matrix", help="print the versioned matrix")
    matrix.add_argument("--doc", type=Path, default=DEFAULT_DOC)
    matrix.add_argument("--check-doc", action="store_true")
    matrix.add_argument("--json", action="store_true")
    matrix.set_defaults(func=matrix_command)

    gold = subparsers.add_parser("gold-check",
                                 help="check the walk/receipt prerequisite")
    gold.add_argument("--dir", type=Path, required=True)
    gold.add_argument("--owner", required=True)
    gold.add_argument("--receipt", type=Path, required=True)
    gold.add_argument("--review", type=Path, required=True)
    gold.add_argument("--json", action="store_true")
    gold.set_defaults(func=gold_check_command)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except DogfoodError as error:
        print(f"DOGFOOD: {error}", file=sys.stderr)
        return 2
    except (OSError, ValueError) as error:
        print(f"DOGFOOD: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
