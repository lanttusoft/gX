#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I211 display-free contract tests for the owner dogfood form generator,
#   strict validator, campaign summary, review packet and gold prerequisite.
#   Synthetic forms only; no engine, GUI, GPU, private data or certificate.

import contextlib
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import re
import stat
import tempfile
import unittest
from unittest import mock
from types import SimpleNamespace

import dogfood


IDENTITY = {
    "commit": "a" * 40,
    "tree": "b" * 40,
    "clean": True,
    "binary": "build/gX_build",
    "binary_sha256": "c" * 64,
}
OWNER = "local-author"
MATRIX = dogfood.load_matrix()
MATRIX_SHA = dogfood.matrix_digest(MATRIX["_path"])
GENERATED = datetime(2026, 12, 13, 14, 0, 0, tzinfo=timezone.utc)
START = "2026-12-13T14:01:00Z"
END = "2026-12-13T14:10:00Z"
SIGNED = "2026-12-13T14:11:00Z"


def set_front_matter(text, **updates):
    lines = text.splitlines()
    end = None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            end = index
            break
    if end is None:
        raise AssertionError("front matter not found")
    for index in range(1, end):
        key, _ = lines[index].split(":", 1)
        key = key.strip()
        if key not in updates:
            continue
        value = updates[key]
        if isinstance(value, bool):
            rendered = "true" if value else "false"
        elif value is None:
            rendered = "null"
        elif isinstance(value, int):
            rendered = str(value)
        else:
            rendered = json.dumps(value, ensure_ascii=False)
        lines[index] = f"{key}: {rendered}"
    return "\n".join(lines) + "\n"


def finding_block(finding_id, severity="H", boundary="P1",
                  disposition="open", workaround="none"):
    return (
        f"### Finding {finding_id}\n"
        f"Severity: {severity}\n"
        f"Boundary: {boundary}\n"
        "Repro: Launch the route; perform the recorded action.\n"
        "Expected: The required result is available.\n"
        "Actual: The required result is not available.\n"
        "Frequency: 1/1\n"
        "Impact: The task cannot finish normally.\n"
        f"Workaround: {workaround}\n"
        f"Disposition: {disposition}\n"
        f"Owner: {OWNER}\n"
        "Reference: local-1\n"
        "Revisit: after the fix\n"
        "Verification: n/a\n")


def fill_body(text, session, result="PASS", finding=None, observed=None):
    lines = text.splitlines()
    current = None
    in_comment = False
    output = []
    target = finding.split("-")[2] if finding else None
    inserted = False
    for line in lines:
        stripped = line.strip()
        if in_comment:
            output.append(line)
            if stripped.endswith("-->"):
                in_comment = False
            continue
        if stripped.startswith("<!--"):
            output.append(line)
            if not stripped.endswith("-->"):
                in_comment = True
            continue
        heading = dogfood.HEADING_RE.match(line)
        if heading:
            current = heading.group(1)
            output.append(line)
            continue
        if current == "E6":
            if line.startswith("- [ ] "):
                output.append(line)
                continue
            if line == "Observed:":
                output.append("Observed: PARKED: no approved gamepad hardware.")
                continue
            if line == "Friction:":
                output.append("Friction: NONE")
                continue
            if line == "Result:":
                output.append("Result: PARKED")
                continue
        else:
            if line.startswith("- [ ] "):
                output.append(line.replace("- [ ] ", "- [x] ", 1))
                continue
            if line == "Observed:":
                output.append(
                    "Observed: " + (observed or
                                    "Exercised the route at 1280x720 and saw "
                                    "the expected result."))
                continue
            if line == "Friction:":
                output.append("Friction: " + (
                    finding if finding and current == target else "NONE"))
                continue
            if line == "Result:":
                if result == "FAIL" and current == target:
                    output.append("Result: FAIL")
                else:
                    output.append("Result: PASS")
                if finding and current == target and not inserted:
                    output.append(finding_block(finding))
                    inserted = True
                continue
        output.append(line)
    if result == "FAIL" and finding and not inserted:
        raise AssertionError(f"finding target {target!r} not found")
    return "\n".join(output) + "\n"


def insert_finding(text, area_id, block):
    lines = text.splitlines()
    output = []
    current = None
    for line in lines:
        heading = dogfood.HEADING_RE.match(line)
        if heading:
            current = heading.group(1)
        output.append(line)
        if current == area_id and line.startswith("Result:"):
            output.append(block)
    return "\n".join(output) + "\n"


def complete_form(text, session, role="owner", verdict="PASS",
                  finding=None, observed=None):
    values = {
        "build": "debug build/gX_build",
        "clean_end": True,
        "identity_rechecked": True,
        "gpu": "test GPU",
        "driver": "test driver",
        "display": "x11 1920x1080 60Hz 100%",
        "inputs": "keyboard, mouse",
        "audio": "available",
        "gamepad": "parked" if session == "S5" else "none present",
        "public_only": True,
        "runtime_state": ("fresh settings, no save" if session == "S1"
                          else "returning settings, isolated slots"),
        "start_utc": START,
        "end_utc": END,
        "duration_s": 540,
        "verdict": verdict,
        "signed_by": OWNER,
        "signed_utc": SIGNED,
    }
    text = set_front_matter(text, **values)
    if verdict == "FAIL":
        text = fill_body(text, session, result="FAIL",
                         finding=finding or f"{session}-01-A1-01",
                         observed=observed)
    else:
        text = fill_body(text, session, result="PASS", finding=finding,
                         observed=observed)
    return text


def make_form(directory, session="S1", role="owner", verdict="PASS",
              attempt=1, finding=None, observed=None, name=None):
    text = dogfood.render_form(
        MATRIX, session, OWNER, role, attempt, IDENTITY,
        "campaign-test", GENERATED, MATRIX_SHA, "build/gX_build")
    text = complete_form(text, session, role=role, verdict=verdict,
                         finding=finding, observed=observed)
    path = Path(directory) / (name or f"{session}-{attempt:02d}.md")
    path.write_text(text, encoding="utf-8")
    return path


def make_feedback(directory, session="S1", signed=True):
    text = dogfood.render_feedback_form(
        MATRIX, session, OWNER, "owner", IDENTITY, "campaign-test",
        GENERATED, MATRIX_SHA, "build/gX_build")
    text = text.replace("Answer:", "Answer: Concrete feedback for this node.")
    text = text.replace("Status:", "Status: resolved")
    text = text.replace("Rating:", "Rating: 3")
    if signed:
        text = text.replace('signed_by: ""', f'signed_by: "{OWNER}"')
        text = text.replace('signed_utc: ""',
                            'signed_utc: "2026-12-13T14:20:00Z"')
    path = Path(directory) / f"{session}-feedback.md"
    path.write_text(text, encoding="utf-8")
    return path


def make_feedback_v2(directory, session="S1", attempt=1, signed=True):
    directory = Path(directory)
    main = directory / f"{session}-{attempt:02d}.md"
    if not main.exists():
        main = make_form(directory, session=session, attempt=attempt)
    out = directory / f"{session}-{attempt:02d}-feedback.md"
    args = SimpleNamespace(
        matrix=MATRIX["_path"], root=Path(directory) / "repo",
        from_form=main, session=None, owner=None, role=None, campaign=None,
        out=out, json=False)
    with mock.patch.object(dogfood, "utc_now", return_value=GENERATED), \
            mock.patch.object(dogfood, "collect_identity",
                              return_value=IDENTITY):
        quiet(dogfood.feedback_new_command, args)
    text = out.read_text(encoding="utf-8")
    text = re.sub(r"(?m)^Answer:$",
                  "Answer: Concrete feedback for this question.", text)
    if signed:
        text = text.replace('signed_by: ""', f'signed_by: "{OWNER}"')
        text = text.replace('signed_utc: ""',
                            'signed_utc: "2026-12-13T14:20:00Z"')
    out.write_text(text, encoding="utf-8")
    return out


def valid_feedback():
    return {
        "overall": 3,
        "confidence": 4,
        "highlights": "The title and pause paths worked.",
        "blockers": "Editor exit discoverability.",
        "themes": ["editor exit", "tooltips"],
        "recommendations": ["Make Esc consistent"],
        "next_actions": ["Fix S1-01-X2-01"],
    }


def quiet(call, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return call(*args, **kwargs)


def write_review(path, summary, signed=SIGNED):
    review = dogfood.review_template(summary, OWNER)
    review["feedback"] = valid_feedback()
    review["reviewer"] = OWNER
    review["decision"] = "PASS"
    review["signed_utc"] = signed
    Path(path).write_text(json.dumps(review, indent=2) + "\n",
                          encoding="utf-8")
    return Path(path)


class MatrixTests(unittest.TestCase):
    def test_five_sessions_and_cross_checks(self):
        self.assertEqual([item["id"] for item in MATRIX["session"]],
                         list(dogfood.SESSIONS))
        for session in MATRIX["session"]:
            self.assertIn("X1", session["areas"])
            self.assertIn("X2", session["areas"])
        self.assertIn("E6", dogfood.session_by_id(MATRIX, "S5")["areas"])

    def test_unique_areas_and_steps(self):
        ids = [area["id"] for area in MATRIX["area"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(ids), 28)
        for area in MATRIX["area"]:
            self.assertTrue(area["steps"])
            self.assertEqual(len(area["steps"]), len(set(area["steps"])))

    def test_doc_block_is_deterministic(self):
        block = dogfood.doc_block(MATRIX)
        self.assertIn("<!-- dogfood-matrix:begin -->", block)
        self.assertIn("<!-- dogfood-matrix:end -->", block)
        self.assertIn("| S1 |", block)
        self.assertIn("| X2 |", block)

    def test_repo_doc_block_is_current(self):
        doc = Path(dogfood.DEFAULT_DOC)
        self.assertTrue(doc.is_file())
        text = doc.read_text(encoding="utf-8")
        start = text.index("<!-- dogfood-matrix:begin -->")
        end = text.index("<!-- dogfood-matrix:end -->")
        end += len("<!-- dogfood-matrix:end -->")
        self.assertEqual(text[start:end].strip(),
                         dogfood.doc_block(MATRIX).strip())


class GenerationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir="/tmp/opencode")
        self.addCleanup(self.temp.cleanup)

    def new_args(self, **overrides):
        values = dict(
            matrix=MATRIX["_path"], root=Path(self.temp.name) / "repo",
            session="S1", area=[], owner=OWNER, role="owner", attempt=1,
            campaign="c1", out=Path(self.temp.name) / "S1-01.md",
            binary="build/gX_build", interactive=False, json=False)
        values.update(overrides)
        return SimpleNamespace(**values)

    def test_generated_form_has_canonical_areas_and_steps(self):
        with mock.patch.object(dogfood, "collect_identity",
                               return_value=IDENTITY):
            code = quiet(dogfood.new_command, self.new_args())
        self.assertEqual(code, 0)
        path = Path(self.temp.name) / "S1-01.md"
        self.assertTrue(path.is_file())
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        text = path.read_text(encoding="utf-8")
        values, _ = dogfood.parse_front_matter(text)
        self.assertEqual(values["session"], "S1")
        self.assertEqual(values["areas"], ["A1", "A2", "A3", "A4", "X1", "X2"])
        self.assertEqual(values["matrix_sha256"], MATRIX_SHA)
        self.assertIn("## A1 \u2014 First run", text)
        self.assertIn("- [ ] A1.1 ", text)

    def test_area_does_not_shrink_the_card(self):
        with mock.patch.object(dogfood, "collect_identity",
                               return_value=IDENTITY):
            quiet(dogfood.new_command,
                  self.new_args(area=["C5"], session=None,
                                out=Path(self.temp.name) / "S3-01.md"))
        text = (Path(self.temp.name) / "S3-01.md").read_text(encoding="utf-8")
        values, _ = dogfood.parse_front_matter(text)
        self.assertEqual(values["areas"],
                         ["C1", "C2", "C3", "C4", "C5", "C6", "X1", "X2"])

    def test_cross_area_needs_an_explicit_session(self):
        with mock.patch.object(dogfood, "collect_identity",
                               return_value=IDENTITY):
            with self.assertRaises(dogfood.DogfoodError):
                quiet(dogfood.new_command,
                      self.new_args(area=["X1"], session=None))

    def test_existing_form_is_never_overwritten(self):
        out = Path(self.temp.name) / "S1-01.md"
        out.write_text("keep", encoding="utf-8")
        with mock.patch.object(dogfood, "collect_identity",
                               return_value=IDENTITY):
            with self.assertRaises(dogfood.DogfoodError):
                quiet(dogfood.new_command, self.new_args(out=out))
        self.assertEqual(out.read_text(encoding="utf-8"), "keep")

    def test_symlink_component_is_rejected(self):
        target = Path(self.temp.name) / "target"
        target.mkdir()
        link = Path(self.temp.name) / "link"
        link.symlink_to(target, target_is_directory=True)
        with self.assertRaises(dogfood.DogfoodError):
            dogfood.exclusive_write(link / "form.md", "x")


class ValidationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir="/tmp/opencode")
        self.addCleanup(self.temp.cleanup)

    def validate(self, path, historical=False):
        with mock.patch.object(dogfood, "collect_identity",
                               return_value=IDENTITY):
            return dogfood.validate_form(path, MATRIX, root="/tmp/opencode",
                                         historical=historical)

    def test_valid_owner_pass_is_credited(self):
        path = make_form(self.temp.name)
        result = self.validate(path)
        self.assertEqual(result["status"], "VALID", result["errors"])
        self.assertEqual(result["verdict"], "PASS")
        self.assertTrue(result["credited"])

    def test_fresh_draft_is_incomplete(self):
        text = dogfood.render_form(
            MATRIX, "S1", OWNER, "owner", 1, IDENTITY,
            "campaign-test", GENERATED, MATRIX_SHA, "build/gX_build")
        path = Path(self.temp.name) / "S1-01.md"
        path.write_text(text, encoding="utf-8")
        result = self.validate(path)
        self.assertEqual(result["status"], "INCOMPLETE")
        self.assertTrue(any("verdict is not set" in error
                            for error in result["errors"]))
        self.assertTrue(any("Friction is blank" in error
                            for error in result["errors"]))

    def test_unchecked_step_is_rejected(self):
        path = make_form(self.temp.name)
        text = path.read_text(encoding="utf-8").replace(
            "- [x] A1.1", "- [ ] A1.1", 1)
        path.write_text(text, encoding="utf-8")
        result = self.validate(path)
        self.assertEqual(result["status"], "INCOMPLETE")
        self.assertTrue(any("every step checked" in error
                            for error in result["errors"]))

    def test_generic_observation_is_rejected(self):
        path = make_form(self.temp.name, observed="OK")
        result = self.validate(path)
        self.assertEqual(result["status"], "INCOMPLETE")
        self.assertTrue(any("concrete result" in error
                            for error in result["errors"]))

    def test_edited_step_text_is_rejected(self):
        path = make_form(self.temp.name)
        text = path.read_text(encoding="utf-8").replace(
            "Read the brief hint", "Read the hint", 1)
        path.write_text(text, encoding="utf-8")
        result = self.validate(path)
        self.assertEqual(result["status"], "INVALID")
        self.assertTrue(any("generated step text was edited" in error
                            for error in result["errors"]))

    def test_high_finding_cannot_pass(self):
        path = make_form(self.temp.name, finding="S1-01-A1-01")
        result = self.validate(path)
        self.assertEqual(result["status"], "INVALID")
        self.assertTrue(any("cannot PASS" in error for error in result["errors"]))

    def test_medium_finding_needs_workaround_and_revisit(self):
        path = make_form(self.temp.name)
        text = path.read_text(encoding="utf-8")
        text = text.replace("Friction: NONE", "Friction: S1-01-A1-01", 1)
        block = finding_block("S1-01-A1-01", severity="M", boundary="P2",
                              disposition="accepted", workaround="none")
        text = insert_finding(text, "A1", block)
        path.write_text(text, encoding="utf-8")
        result = self.validate(path)
        self.assertEqual(result["status"], "INVALID")
        self.assertTrue(any("tested workaround" in error
                            for error in result["errors"]))

    def test_failed_session_is_valid_evidence_but_not_credited(self):
        path = make_form(self.temp.name, verdict="FAIL",
                         finding="S1-01-A1-01")
        result = self.validate(path)
        self.assertEqual(result["status"], "VALID", result["errors"])
        self.assertEqual(result["verdict"], "FAIL")
        self.assertFalse(result["credited"])

    def test_s1_returning_state_is_incomplete(self):
        path = make_form(self.temp.name)
        text = set_front_matter(path.read_text(encoding="utf-8"),
                                runtime_state="returning settings")
        path.write_text(text, encoding="utf-8")
        result = self.validate(path)
        self.assertEqual(result["status"], "INCOMPLETE")
        self.assertTrue(any("S1 runtime_state" in error
                            for error in result["errors"]))

    def test_stale_identity_is_not_ready(self):
        path = make_form(self.temp.name)
        other = dict(IDENTITY, commit="d" * 40)
        with mock.patch.object(dogfood, "collect_identity", return_value=other):
            result = dogfood.validate_form(path, MATRIX, root="/tmp/opencode")
        self.assertEqual(result["status"], "STALE")
        self.assertFalse(result["credited"])

    def test_historical_check_validates_structure_without_credit(self):
        path = make_form(self.temp.name)
        with mock.patch.object(dogfood, "collect_identity",
                               side_effect=AssertionError("must not run")):
            result = dogfood.validate_form(path, MATRIX, root="/tmp/opencode",
                                           historical=True)
        self.assertEqual(result["status"], "VALID", result["errors"])
        self.assertFalse(result["credited"])

    def test_crlf_and_colon_in_observation(self):
        path = make_form(self.temp.name,
                         observed="Error: pointer stayed captured; 2/3 tries.")
        text = path.read_text(encoding="utf-8").replace("\n", "\r\n")
        path.write_bytes(text.encode("utf-8"))
        result = self.validate(path)
        self.assertEqual(result["status"], "VALID", result["errors"])

    def test_wrong_matrix_digest_is_rejected(self):
        path = make_form(self.temp.name)
        text = set_front_matter(path.read_text(encoding="utf-8"),
                                matrix_sha256="0" * 64)
        path.write_text(text, encoding="utf-8")
        result = self.validate(path)
        self.assertEqual(result["status"], "INVALID")
        self.assertTrue(any("matrix_sha256" in error
                            for error in result["errors"]))


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir="/tmp/opencode")
        self.addCleanup(self.temp.cleanup)

    def validate(self, path, historical=False):
        with mock.patch.object(dogfood, "collect_identity",
                               return_value=IDENTITY):
            return dogfood.validate_feedback_form(
                path, MATRIX, root="/tmp/opencode", historical=historical)

    def test_generated_feedback_is_incomplete(self):
        text = dogfood.render_feedback_form(
            MATRIX, "S1", OWNER, "owner", IDENTITY, "campaign-test",
            GENERATED, MATRIX_SHA, "build/gX_build")
        path = Path(self.temp.name) / "S1-feedback.md"
        path.write_text(text, encoding="utf-8")
        result = self.validate(path)
        self.assertEqual(result["status"], "INCOMPLETE")
        self.assertEqual(len(result["nodes"]), 24)

    def test_filled_feedback_is_valid(self):
        path = make_feedback(self.temp.name)
        result = self.validate(path)
        self.assertEqual(result["status"], "VALID", result["errors"])

    def test_feedback_new_writes_private_form(self):
        main = make_form(self.temp.name, session="S1")
        out = Path(self.temp.name) / "S1-01-feedback.md"
        args = SimpleNamespace(
            matrix=MATRIX["_path"], root=Path(self.temp.name) / "repo",
            from_form=main, session=None, owner=None, role=None,
            campaign=None, out=out, json=False)
        with mock.patch.object(dogfood, "collect_identity",
                               return_value=IDENTITY):
            quiet(dogfood.feedback_new_command, args)
        self.assertTrue(out.is_file())
        self.assertEqual(stat.S_IMODE(out.stat().st_mode), 0o600)
        text = out.read_text(encoding="utf-8")
        self.assertIn("feedback_schema: 2", text)
        self.assertIn("## Q1 \u2014", text)
        self.assertIn("## Q2 \u2014", text)
        self.assertNotIn("## A1", text)

    def test_resolved_node_cannot_have_child(self):
        path = make_feedback(self.temp.name)
        text = path.read_text(encoding="utf-8")
        marker = "### A1.1 —"
        index = text.index(marker)
        status_index = text.index("Status:", index)
        end = text.index("\n", status_index)
        text = (text[:end + 1] +
                "\n#### A1.1.1 — Why was the hint hard to find?\n"
                "Status: resolved\nAnswer: It was visible but brief.\n" +
                text[end + 1:])
        path.write_text(text, encoding="utf-8")
        result = self.validate(path)
        self.assertEqual(result["status"], "INVALID")
        self.assertTrue(any("resolved node has child questions" in error
                            for error in result["errors"]))

    def test_vague_node_needs_a_child(self):
        path = make_feedback(self.temp.name)
        text = path.read_text(encoding="utf-8")
        start = text.index("### A1.1 —")
        end = text.index("### A1.2 —")
        section = text[start:end].replace("Status: resolved",
                                          "Status: vague")
        text = text[:start] + section + text[end:]
        path.write_text(text, encoding="utf-8")
        result = self.validate(path)
        self.assertEqual(result["status"], "INCOMPLETE")
        self.assertTrue(any("needs a child question" in error
                            for error in result["errors"]))

    def test_nested_child_resolves_vague_parent(self):
        path = make_feedback(self.temp.name)
        text = path.read_text(encoding="utf-8")
        start = text.index("### A1.1 —")
        end = text.index("### A1.2 —")
        section = text[start:end].replace("Status: resolved",
                                          "Status: vague")
        section += ("\n#### A1.1.1 — Why was the hint hard to find?\n"
                    "Rating:\n"
                    "Answer: It was visible but brief.\n"
                    "Status: resolved\n")
        text = text[:start] + section + text[end:]
        path.write_text(text, encoding="utf-8")
        result = self.validate(path)
        self.assertEqual(result["status"], "VALID", result["errors"])
        ids = [node["id"] for node in result["nodes"]]
        self.assertIn("A1.1.1", ids)

    def test_edited_generated_question_is_rejected(self):
        path = make_feedback(self.temp.name)
        text = path.read_text(encoding="utf-8").replace(
            "First run: how did it go overall?", "First run?", 1)
        path.write_text(text, encoding="utf-8")
        result = self.validate(path)
        self.assertEqual(result["status"], "INVALID")
        self.assertTrue(any("generated area question" in error
                            for error in result["errors"]))

    def test_stale_feedback_identity_is_not_valid(self):
        path = make_feedback(self.temp.name)
        other = dict(IDENTITY, commit="d" * 40)
        with mock.patch.object(dogfood, "collect_identity", return_value=other):
            result = dogfood.validate_feedback_form(
                path, MATRIX, root="/tmp/opencode")
        self.assertEqual(result["status"], "STALE")

    def test_v2_filled_feedback_has_two_questions(self):
        path = make_feedback_v2(self.temp.name)
        result = self.validate(path)
        self.assertEqual(result["status"], "VALID", result["errors"])
        self.assertEqual([node["id"] for node in result["nodes"]],
                         ["Q1", "Q2"])
        self.assertEqual(result["attempt"], 1)
        self.assertEqual(len(result["main_sha256"]), 64)

    def test_v2_vague_node_needs_child(self):
        path = make_feedback_v2(self.temp.name)
        text = path.read_text(encoding="utf-8")
        text = text.replace(
            "Answer: Concrete feedback for this question.",
            "Answer: Concrete feedback for this question.\nStatus: vague", 1)
        path.write_text(text, encoding="utf-8")
        result = self.validate(path)
        self.assertEqual(result["status"], "INCOMPLETE")
        self.assertTrue(any("needs a child question" in error
                            for error in result["errors"]))

    def test_v2_resolved_root_cannot_have_child(self):
        path = make_feedback_v2(self.temp.name)
        text = path.read_text(encoding="utf-8")
        text = text.replace(
            "Answer: Concrete feedback for this question.\n\n## Q2",
            "Answer: Concrete feedback for this question.\n\n"
            "### Q1.1 — What did you expect instead?\n"
            "Answer: A clearer destination.\nStatus: resolved\n\n## Q2", 1)
        path.write_text(text, encoding="utf-8")
        result = self.validate(path)
        self.assertEqual(result["status"], "INVALID")
        self.assertTrue(any("resolved node has child questions" in error
                            for error in result["errors"]))

    def test_v2_child_resolves_vague_root(self):
        path = make_feedback_v2(self.temp.name)
        text = path.read_text(encoding="utf-8")
        text = text.replace(
            "Answer: Concrete feedback for this question.\n\n## Q2",
            "Answer: Concrete feedback for this question.\nStatus: vague\n\n"
            "### Q1.1 — What did you expect instead?\n"
            "Answer: A clearer destination.\nStatus: resolved\n\n## Q2", 1)
        path.write_text(text, encoding="utf-8")
        result = self.validate(path)
        self.assertEqual(result["status"], "VALID", result["errors"])
        self.assertIn("Q1.1", [node["id"] for node in result["nodes"]])


class SummaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir="/tmp/opencode")
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name) / "campaign"
        self.directory.mkdir()

    def summary(self, review=None):
        with mock.patch.object(dogfood, "collect_identity",
                               return_value=IDENTITY):
            return dogfood.summarize(self.directory, MATRIX,
                                     root="/tmp/opencode", owner=OWNER,
                                     review_path=review)

    def test_five_owner_sessions_are_ready(self):
        for session in dogfood.SESSIONS:
            make_form(self.directory, session=session)
        result = self.summary()
        self.assertEqual(result["status"], "READY_FOR_OWNER_REVIEW",
                         result["invalid"])
        self.assertEqual(len(result["credited"]), 5)
        self.assertEqual(len(result["packet_sha256"]), 64)

    def test_review_packet_attests_gate_one(self):
        for session in dogfood.SESSIONS:
            make_form(self.directory, session=session)
            make_feedback(self.directory, session=session)
        summary = self.summary()
        review = write_review(Path(self.temp.name) / "review.json", summary,
                              signed="2026-12-13T15:00:00Z")
        result = self.summary(review=review)
        self.assertEqual(result["status"], "GATE1_ATTESTED",
                         result.get("review_errors"))

    def test_review_requires_feedback_file(self):
        for session in dogfood.SESSIONS:
            make_form(self.directory, session=session)
        summary = self.summary()
        review = write_review(Path(self.temp.name) / "review.json", summary,
                              signed="2026-12-13T15:00:00Z")
        result = self.summary(review=review)
        self.assertEqual(result["status"], "READY_FOR_OWNER_REVIEW")
        self.assertTrue(any("missing feedback for S1" in item
                            for item in result.get("review_errors", [])))

    def test_review_requires_campaign_feedback(self):
        for session in dogfood.SESSIONS:
            make_form(self.directory, session=session)
            make_feedback(self.directory, session=session)
        summary = self.summary()
        review = dogfood.review_template(summary, OWNER)
        review["reviewer"] = OWNER
        review["decision"] = "PASS"
        review["signed_utc"] = "2026-12-13T15:00:00Z"
        path = Path(self.temp.name) / "review.json"
        path.write_text(json.dumps(review), encoding="utf-8")
        result = self.summary(review=path)
        self.assertEqual(result["status"], "READY_FOR_OWNER_REVIEW")
        self.assertTrue(any("feedback overall" in item
                            for item in result.get("review_errors", [])))

    def test_summary_reports_feedback(self):
        for session in dogfood.SESSIONS:
            make_form(self.directory, session=session)
            make_feedback(self.directory, session=session)
        result = self.summary()
        self.assertEqual(len(result["feedback"]), 5)
        for session in dogfood.SESSIONS:
            self.assertEqual(result["feedback"][session]["status"], "VALID")

    def test_v2_feedback_binds_to_credited_attempt(self):
        for session in dogfood.SESSIONS:
            make_form(self.directory, session=session)
            make_feedback_v2(self.directory, session=session)
        result = self.summary()
        self.assertEqual(len(result["feedback"]), 5)
        for session in dogfood.SESSIONS:
            self.assertEqual(result["feedback"][session]["status"], "VALID")
            self.assertEqual(result["feedback"][session]["attempt"], 1)
        self.assertEqual(len(result["packet"]["feedback"]), 5)
        review = write_review(Path(self.temp.name) / "review.json", result,
                              signed="2026-12-13T15:00:00Z")
        attested = self.summary(review=review)
        self.assertEqual(attested["status"], "GATE1_ATTESTED",
                         attested.get("review_errors"))

    def test_v2_feedback_main_hash_mismatch_is_invalid(self):
        for session in dogfood.SESSIONS:
            make_form(self.directory, session=session)
            make_feedback_v2(self.directory, session=session)
        feedback = self.directory / "S1-01-feedback.md"
        text = feedback.read_text(encoding="utf-8")
        text = set_front_matter(text, main_sha256="f" * 64)
        feedback.write_text(text, encoding="utf-8")
        result = self.summary()
        self.assertEqual(result["status"], "HOLD")
        self.assertTrue(any("feedback binding" in item
                            for item in result["invalid"]))
        self.assertEqual(result["feedback"]["S1"]["status"], "INVALID")

    def test_v2_duplicate_feedback_tree_is_invalid(self):
        for session in dogfood.SESSIONS:
            make_form(self.directory, session=session)
            make_feedback_v2(self.directory, session=session)
        source = self.directory / "S1-01-feedback.md"
        duplicate = self.directory / "S1-copy-feedback.md"
        duplicate.write_bytes(source.read_bytes())
        result = self.summary()
        self.assertEqual(result["status"], "HOLD")
        self.assertTrue(any("duplicate feedback tree" in item
                            for item in result["invalid"]))

    def test_proxy_form_gives_no_credit(self):
        for session in dogfood.SESSIONS[:-1]:
            make_form(self.directory, session=session)
        make_form(self.directory, session="S5", role="ai-proxy")
        result = self.summary()
        self.assertEqual(result["status"], "HOLD")
        self.assertIn("S5", result["missing"])
        self.assertEqual(result["proxy"], 1)

    def test_later_failure_reopens_the_card(self):
        make_form(self.directory, session="S1", attempt=1)
        make_form(self.directory, session="S1", attempt=2, verdict="FAIL",
                  finding="S1-02-A1-01")
        for session in dogfood.SESSIONS[1:]:
            make_form(self.directory, session=session)
        result = self.summary()
        self.assertEqual(result["status"], "HOLD")
        self.assertIn("S1", result["failed"])

    def test_duplicate_attempt_is_invalid(self):
        for session in dogfood.SESSIONS:
            make_form(self.directory, session=session)
        make_form(self.directory, session="S1", attempt=1,
                  name="S1-01-copy.md")
        result = self.summary()
        self.assertEqual(result["status"], "HOLD")
        self.assertTrue(any("duplicate attempt" in item
                            for item in result["invalid"]))

    def test_four_sessions_are_not_ready(self):
        for session in dogfood.SESSIONS[:-1]:
            make_form(self.directory, session=session)
        result = self.summary()
        self.assertEqual(result["status"], "HOLD")
        self.assertIn("S5", result["missing"])

    def test_newer_incomplete_attempt_holds_the_card(self):
        for session in dogfood.SESSIONS:
            make_form(self.directory, session=session)
        text = dogfood.render_form(
            MATRIX, "S1", OWNER, "owner", 2, IDENTITY,
            "campaign-test", GENERATED, MATRIX_SHA, "build/gX_build")
        (self.directory / "S1-02.md").write_text(text, encoding="utf-8")
        result = self.summary()
        self.assertEqual(result["status"], "HOLD")
        self.assertIn("S1", result["missing"])
        self.assertTrue(any("newer attempt" in item
                            for item in result["incomplete"]))


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir="/tmp/opencode")
        self.addCleanup(self.temp.cleanup)

    def test_matrix_check_doc(self):
        doc = Path(self.temp.name) / "dogfooding.md"
        doc.write_text(dogfood.doc_block(MATRIX) + "\n", encoding="utf-8")
        args = SimpleNamespace(matrix=MATRIX["_path"], doc=doc,
                               check_doc=True, json=False)
        self.assertEqual(quiet(dogfood.matrix_command, args), 0)
        doc.write_text(dogfood.doc_block(MATRIX).replace("| S1 |", "| S9 |"),
                       encoding="utf-8")
        with self.assertRaises(dogfood.DogfoodError):
            quiet(dogfood.matrix_command, args)

    def test_gold_check_requires_matching_receipt_and_review(self):
        directory = Path(self.temp.name) / "campaign"
        directory.mkdir()
        for session in dogfood.SESSIONS:
            make_form(directory, session=session)
            make_feedback(directory, session=session)
        with mock.patch.object(dogfood, "collect_identity",
                               return_value=IDENTITY):
            summary = dogfood.summarize(directory, MATRIX,
                                        root="/tmp/opencode", owner=OWNER)
        review = write_review(Path(self.temp.name) / "review.json", summary,
                              signed="2026-12-13T15:00:00Z")
        receipt = {
            "counts": {"total": 212, "failed": 0, "skipped": 0,
                       "blocked": 0, "cached": 0},
            "request": {"mode": "plan", "plan": "release", "strict": True,
                        "cache": False, "only": None, "exclude": []},
            "git": {"head": IDENTITY["commit"], "tracked_dirty": False},
            "binary": {"sha256": IDENTITY["binary_sha256"]},
            "context": "release",
            "outcome": "PASS",
        }
        args = SimpleNamespace(
            matrix=MATRIX["_path"], root="/tmp/opencode", dir=directory,
            owner=OWNER, review=review,
            receipt=Path(self.temp.name) / "receipt.json", json=False)
        with mock.patch.object(dogfood, "collect_identity",
                               return_value=IDENTITY), \
                mock.patch("gate_receipt.load", return_value=receipt), \
                mock.patch("gate_receipt.verify", return_value=True):
            self.assertEqual(quiet(dogfood.gold_check_command, args), 0)
        receipt["binary"]["sha256"] = "e" * 64
        with mock.patch.object(dogfood, "collect_identity",
                               return_value=IDENTITY), \
                mock.patch("gate_receipt.load", return_value=receipt), \
                mock.patch("gate_receipt.verify", return_value=True):
            self.assertEqual(quiet(dogfood.gold_check_command, args), 1)

    def test_review_mismatch_holds(self):
        directory = Path(self.temp.name) / "campaign"
        directory.mkdir()
        for session in dogfood.SESSIONS:
            make_form(directory, session=session)
            make_feedback(directory, session=session)
        with mock.patch.object(dogfood, "collect_identity",
                               return_value=IDENTITY):
            summary = dogfood.summarize(directory, MATRIX,
                                        root="/tmp/opencode", owner=OWNER)
        review = write_review(Path(self.temp.name) / "review.json", summary,
                              signed="2026-12-13T15:00:00Z")
        data = json.loads(review.read_text(encoding="utf-8"))
        data["packet_sha256"] = "f" * 64
        review.write_text(json.dumps(data), encoding="utf-8")
        with mock.patch.object(dogfood, "collect_identity",
                               return_value=IDENTITY):
            result = dogfood.summarize(directory, MATRIX,
                                       root="/tmp/opencode", owner=OWNER,
                                       review_path=review)
        self.assertEqual(result["status"], "READY_FOR_OWNER_REVIEW")
        self.assertTrue(any("packet" in item
                            for item in result.get("review_errors", [])))

    def test_report_rejects_output_inside_campaign(self):
        directory = Path(self.temp.name) / "campaign"
        directory.mkdir()
        for session in dogfood.SESSIONS:
            make_form(directory, session=session)
        args = SimpleNamespace(
            matrix=MATRIX["_path"], root=Path(self.temp.name) / "repo",
            dir=directory, owner=OWNER, review=None,
            out=directory / "report.md", force=False, json=False)
        with mock.patch.object(dogfood, "collect_identity",
                               return_value=IDENTITY), \
                self.assertRaises(dogfood.DogfoodError):
            dogfood.report_command(args)

    def test_report_renders_feedback_and_findings(self):
        directory = Path(self.temp.name) / "campaign"
        directory.mkdir()
        for session in dogfood.SESSIONS:
            make_form(directory, session=session)
            make_feedback(directory, session=session)
        with mock.patch.object(dogfood, "collect_identity",
                               return_value=IDENTITY):
            summary = dogfood.summarize(directory, MATRIX,
                                        root="/tmp/opencode", owner=OWNER)
        review = write_review(Path(self.temp.name) / "review.json", summary,
                              signed="2026-12-13T15:00:00Z")
        out = Path(self.temp.name) / "report.md"
        args = SimpleNamespace(
            matrix=MATRIX["_path"], root=Path(self.temp.name) / "repo",
            dir=directory, owner=OWNER, review=review, out=out,
            force=False, json=False)
        with mock.patch.object(dogfood, "collect_identity",
                               return_value=IDENTITY):
            quiet(dogfood.report_command, args)
        text = out.read_text(encoding="utf-8")
        self.assertIn("Dogfooding report", text)
        self.assertIn("Executive feedback", text)
        self.assertIn("A1 — First run", text)
        self.assertIn("No findings.", text)
        args.out = None
        args.json = True
        buffer = io.StringIO()
        with mock.patch.object(dogfood, "collect_identity",
                               return_value=IDENTITY), \
                contextlib.redirect_stdout(buffer):
            dogfood.report_command(args)
        data = json.loads(buffer.getvalue())
        self.assertEqual(data["status"], "GATE1_ATTESTED")
        self.assertNotIn("Concrete feedback", buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
