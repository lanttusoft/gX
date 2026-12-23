#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

# [ai: idea=GX-I281] display-free controls for the report-only gate
#   importance/relevance inventory, metadata validation, selection flags,
#   receipt joins and policy-neutral behavior.

from contextlib import redirect_stderr, redirect_stdout
import datetime
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

import gate_importance
import gate_manifest
import gate_plan
import gate_receipt
import gates


ROOT = Path(__file__).resolve().parents[1]


GATES_TOML = """\
schema_version = 1

[defaults]
timeout = 30
cache = "content"
build_inputs = ["CMakeLists.txt"]

[groups.render]
inputs = ["src/renderer/"]

[groups.gui]
inputs = ["src/gui/"]

[shared]
files = ["shared.txt"]

[gate.quick-render]
script = "render.py"
args = ["--quick"]
tier = ["quick"]
group = "render"
inputs = ["src/renderer/quick.c"]

[gate.full-render]
script = "render.py"
args = []
tier = ["full"]
group = "render"
mode = "capability"
requires = ["display"]
required_for = ["release"]
inputs = ["src/renderer/full.c"]

[gate.gui-check]
script = "gui.py"
args = []
tier = ["quick"]
group = "gui"
inputs = ["src/gui/"]
"""

PLANS_TOML = """\
schema_version = 1

[plan.quick]
description = "quick fixture"
context = "local"
strict = true
cache = false
gates = ["quick-render", "gui-check"]

[plan.release]
description = "release fixture"
context = "release"
strict = true
cache = false
selection = "full"
"""

CERTIFICATES_TOML = """\
schema_version = 1

[class.base]
description = "base"
provenance = []

[class.bronze]
extends = "base"
description = "bronze"

[class.silver]
extends = "bronze"
description = "silver"
gate_tier = "full"

[class.gold]
extends = "silver"
description = "gold"

[class.platinum]
extends = "gold"
description = "platinum"
receipt_plan = "release"

[class.diamond]
extends = "platinum"
description = "diamond"

[class.quick]
extends = "base"
description = "quick"
gate_tier = "quick"

[class.render]
extends = "base"
description = "render"
gate_tier = "full"
gate_groups = ["render"]
"""

IMPORTANCE_TOML = """\
schema_version = 1

[gate.quick-render]
importance = "I1"
review_status = "proposed"
owner = "renderer"
subjects = ["render"]
failure_classes = ["draw"]

[gate.full-render]
importance = "I0"
review_status = "proposed"
owner = "renderer"
subjects = ["render"]
failure_classes = ["trust"]
"""


def write_fixture(root, importance_text=IMPORTANCE_TOML):
    (root / "gates.toml").write_text(GATES_TOML, encoding="utf-8")
    (root / "plans.toml").write_text(PLANS_TOML, encoding="utf-8")
    (root / "certificates.toml").write_text(
        CERTIFICATES_TOML, encoding="utf-8")
    (root / "gate_importance.toml").write_text(
        importance_text, encoding="utf-8")
    return root


def fixture_report(root, paths, tier="quick", receipt=None):
    manifest = gate_manifest.load(root / "gates.toml")
    importance = gate_importance.load_importance(
        root / "gate_importance.toml")
    arguments = SimpleNamespace(
        tier=tier, changed=None, files=",".join(paths),
        no_untracked=False)
    changed, context = gates.plan_input(arguments)
    return gate_importance.build_report(
        manifest, importance, root / "plans.toml",
        root / "certificates.toml",
        receipt if receipt is not None else root / "missing-receipt.json",
        tier, changed, context, arguments)


def write_receipt(root, manifest_path, seconds):
    binary = root / "gX_build"
    binary.write_bytes(b"binary")
    rows = [{
        "gate": "quick-render",
        "status": "PASS",
        "ok": True,
        "seconds": seconds,
        "cached": False,
        "retried": False,
        "timed_out": False,
    }]
    moment = datetime.datetime(2026, 12, 23, tzinfo=datetime.timezone.utc)
    receipt = gate_receipt.build(
        root=root, manifest_path=manifest_path,
        gate_ids=["quick-render"], gates=rows,
        request={"mode": "plan", "plan": "quick", "strict": True,
                 "cache": False, "only": None, "exclude": [], "jobs": 1},
        context="local", started=moment, finished=moment,
        wall_seconds=2.0, gate_seconds=seconds, binary_path=binary,
        settings_seed="unset", hardware="fixture", published_env={},
        plan_name="quick")
    path = root / "receipt.json"
    path.write_text(json.dumps(receipt), encoding="utf-8")
    return path


class CurrentRepositoryTests(unittest.TestCase):
    def test_current_manifest_counts_and_policy_neutrality(self):
        manifest = gate_manifest.load()
        importance = gate_importance.load_importance()
        with tempfile.TemporaryDirectory() as directory:
            report = gate_importance.build_report(
                manifest, importance,
                receipt_path=Path(directory) / "missing.json")
        self.assertTrue(report["report_only"])
        self.assertTrue(report["advisory"])
        self.assertFalse(report["changes_selection"])
        self.assertEqual(len(report["gates"]), 241)
        self.assertEqual(report["plans"]["counts"], {
            "admission": 32, "check-fast": 3, "release": 212,
        })
        self.assertEqual(report["importance_metadata"]["classified"], 72)
        self.assertEqual(report["importance_metadata"]["unclassified"], 169)
        self.assertEqual(report["importance_metadata"]["by_importance"], {
            "I0": 8, "I1": 35, "I2": 23, "I3": 6, "unclassified": 169,
        })
        self.assertEqual(
            report["importance_metadata"]["by_review_status"],
            {"proposed": 72, "reviewed": 0, "unclassified": 169})
        self.assertEqual(report["groups"]["counts"], {
            "render": 155, "gui": 40, "water": 11, "audio": 2,
            "tooling": 23, "physics": 1, "console": 9, "scripting": 0,
        })
        self.assertEqual(sum(report["groups"]["counts"].values()), 241)
        self.assertEqual(report["capabilities"]["required_counts"], {
            "display": 72, "libclang": 1, "clang-tidy": 1, "mingw": 1,
        })
        self.assertIn("gfx-draw-acceptance",
                      report["capabilities"]["required_by"]["display"])
        self.assertIn("matrix", report["capabilities"]["mode_capability"])
        self.assertEqual(
            len(report["capabilities"]["required_for"]["release"]), 8)
        expected = gate_manifest.plan(manifest, "quick", None)
        self.assertEqual(report["selection"]["gates"], expected)
        self.assertEqual(report["selection"]["selected_count"], len(expected))
        rows = {row["name"]: row for row in report["gates"]}
        self.assertEqual(rows["cache"]["importance"], "I0")
        self.assertIn("admission", rows["console-shell"]["plans"])
        self.assertIn("release", rows["console-shell"]["plans"])
        self.assertEqual(rows["console-shell"]["importance"], "I1")
        self.assertIn("renderer-beta",
                      rows["gfx-draw-acceptance"]["certificate_classes"])
        self.assertIn("src/renderer/",
                      rows["gfx-draw-acceptance"]["inputs"])
        self.assertEqual(rows["bloom"]["importance"], "unclassified")
        for row in report["gates"]:
            if "admission" in row["plans"]:
                self.assertIsNotNone(row["metadata"], row["name"])
            if row["superseded_by"]:
                target = rows[row["superseded_by"]]
                self.assertIsNotNone(row["metadata"], row["name"])
                self.assertIsNotNone(target["metadata"], target["name"])
        self.assertEqual(report["receipt"]["status"], "missing")

    def test_metadata_labels_never_change_selection_or_manifests(self):
        manifest = gate_manifest.load()
        importance = gate_importance.load_importance()
        changed = ["src/renderer/gfx/taa.c"]
        arguments = SimpleNamespace(
            tier="quick", changed=None, files=",".join(changed),
            no_untracked=False)
        paths, context = gates.plan_input(arguments)
        expected = gate_manifest.plan(manifest, "quick", paths)
        before = gate_importance.build_report(
            manifest, importance, tier="quick", changed=paths,
            input_context=context, arguments=arguments)
        mutated = {"path": importance["path"], "gates": {
            name: dict(value, importance="I3")
            for name, value in importance["gates"].items()}}
        after = gate_importance.build_report(
            manifest, mutated, tier="quick", changed=paths,
            input_context=context, arguments=arguments)
        self.assertEqual(before["selection"]["gates"], expected)
        self.assertEqual(after["selection"]["gates"], expected)
        self.assertEqual(before["plans"]["membership"],
                         after["plans"]["membership"])
        self.assertEqual(before["certificates"]["membership"],
                         after["certificates"]["membership"])
        self.assertTrue(after["selection"]["full_only_references"])
        labels = {item["gate"]: item["importance"]
                  for item in after["selection"]["full_only_references"]}
        self.assertEqual(labels.get("gfx-draw-acceptance"), "I3")


class FixtureReportTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = write_fixture(Path(self.temporary.name))

    def test_selection_input_shared_and_unmapped_flags(self):
        direct = fixture_report(self.root, ["src/renderer/quick.c"])
        self.assertEqual(
            [item["gate"] for item in direct["selection"]["gates"]],
            ["quick-render"])
        self.assertEqual(
            direct["selection"]["gates"][0]["reason"],
            "input: src/renderer/quick.c")
        self.assertEqual(direct["selection"]["full_only_references"], [{
            "gate": "full-render",
            "matched_path": "src/renderer/quick.c",
            "tier": ["full"],
            "importance": "I0",
        }])
        self.assertEqual(direct["plans"]["membership"]["quick-render"],
                         ["quick", "release"])
        self.assertEqual(direct["plans"]["membership"]["full-render"],
                         ["release"])
        self.assertIn("render", direct["certificates"]["membership"][
            "full-render"])
        self.assertEqual(direct["groups"]["counts"],
                         {"render": 2, "gui": 1})
        self.assertEqual(direct["capabilities"]["required_counts"],
                         {"display": 1})
        self.assertEqual(direct["capabilities"]["mode_capability"],
                         ["full-render"])
        self.assertEqual(direct["capabilities"]["required_for"],
                         {"release": ["full-render"]})
        shared = fixture_report(self.root, ["shared.txt"])
        self.assertEqual(shared["selection"]["context"]["expansion"],
                         "shared harness")
        self.assertEqual(set(shared["selection"]["flags"]["shared_harness"]),
                         {"quick-render", "gui-check"})
        self.assertEqual(shared["selection"]["flags"]["unmapped_build_input"],
                         [])
        unmapped = fixture_report(self.root, ["CMakeLists.txt"])
        self.assertEqual(unmapped["selection"]["context"]["expansion"],
                         "unmapped build input")
        self.assertEqual(
            set(unmapped["selection"]["flags"]["unmapped_build_input"]),
            {"quick-render", "gui-check"})
        full = fixture_report(self.root, ["src/renderer/full.c"], tier="full")
        names = {item["gate"] for item in full["selection"]["gates"]}
        self.assertIn("full-render", names)
        self.assertEqual(full["selection"]["full_only_references"], [])
        empty = fixture_report(self.root, ["docs/README.md"])
        self.assertEqual(empty["selection"]["gates"], [])
        self.assertEqual(empty["selection"]["context"]["empty_reason"],
                         "provided files matched no gate inputs")

    def test_metadata_validation_is_fail_closed(self):
        cases = (
            ("unknown gate", '[gate.missing]\nimportance="I0"\n'
                             'review_status="proposed"\nowner="x"\n'),
            ("bad level", '[gate.quick-render]\nimportance="I9"\n'
                          'review_status="proposed"\nowner="x"\n'),
            ("bad status", '[gate.quick-render]\nimportance="I1"\n'
                           'review_status="approved"\nowner="x"\n'),
            ("missing owner", '[gate.quick-render]\nimportance="I1"\n'
                              'review_status="proposed"\n'),
            ("unknown field", '[gate.quick-render]\nimportance="I1"\n'
                              'review_status="proposed"\nowner="x"\n'
                              'priority=1\n'),
            ("bad cadence", '[gate.quick-render]\nimportance="I1"\n'
                            'review_status="proposed"\nowner="x"\n'
                            'cadence=["daily"]\n'),
        )
        for label, text in cases:
            with self.subTest(label=label):
                path = self.root / "bad-importance.toml"
                path.write_text("schema_version = 1\n\n" + text,
                                encoding="utf-8")
                if label == "unknown gate":
                    with self.assertRaisesRegex(ValueError, "unknown gate"):
                        gate_importance.build_report(
                            gate_manifest.load(self.root / "gates.toml"),
                            gate_importance.load_importance(path),
                            self.root / "plans.toml",
                            self.root / "certificates.toml",
                            self.root / "missing.json")
                else:
                    with self.assertRaises(ValueError):
                        gate_importance.load_importance(path)
        bad_schema = self.root / "bad-schema.toml"
        bad_schema.write_text("schema_version = 2\n[gate]\n")
        with self.assertRaises(ValueError):
            gate_importance.load_importance(bad_schema)
        with self.assertRaises(RuntimeError):
            gate_importance.load_importance(self.root / "absent.toml")

    def test_receipt_join_missing_and_invalid_are_explicit(self):
        receipt = write_receipt(
            self.root, self.root / "gates.toml", 1.25)
        report = fixture_report(
            self.root, ["src/renderer/quick.c"], receipt=receipt)
        self.assertEqual(report["receipt"]["status"], "ok")
        self.assertEqual(report["receipt"]["matched"], 1)
        self.assertEqual(report["receipt"]["unmatched"], [])
        row = next(row for row in report["gates"]
                   if row["name"] == "quick-render")
        self.assertEqual(row["timing"]["seconds"], 1.25)
        self.assertFalse(row["timing"]["retried"])
        bad = self.root / "bad-receipt.json"
        bad.write_text("{broken", encoding="utf-8")
        invalid = fixture_report(
            self.root, ["src/renderer/quick.c"], receipt=bad)
        self.assertEqual(invalid["receipt"]["status"], "invalid")
        missing = fixture_report(
            self.root, ["src/renderer/quick.c"],
            receipt=self.root / "absent.json")
        self.assertEqual(missing["receipt"]["status"], "missing")

    def test_cli_human_json_and_docs_wiring(self):
        output = io.StringIO()
        with redirect_stdout(output):
            code = gate_importance.main([
                "--manifest", str(self.root / "gates.toml"),
                "--plans", str(self.root / "plans.toml"),
                "--certificates", str(self.root / "certificates.toml"),
                "--importance", str(self.root / "gate_importance.toml"),
                "--receipt", str(self.root / "missing.json"),
                "--files", "src/renderer/quick.c", "--tier", "quick",
                "--json"])
        self.assertEqual(code, 0)
        report = json.loads(output.getvalue())
        self.assertTrue(report["report_only"])
        self.assertEqual(report["selection"]["selected_count"], 1)
        output = io.StringIO()
        with redirect_stdout(output):
            code = gate_importance.main([
                "--manifest", str(self.root / "gates.toml"),
                "--plans", str(self.root / "plans.toml"),
                "--certificates", str(self.root / "certificates.toml"),
                "--importance", str(self.root / "gate_importance.toml"),
                "--receipt", str(self.root / "missing.json"),
                "--files", "shared.txt", "--tier", "quick"])
        self.assertEqual(code, 0)
        text = output.getvalue()
        self.assertIn("GATE_IMPORTANCE: report only", text)
        self.assertIn("shared harness", text)
        self.assertIn("policy: advisory only", text)
        error = io.StringIO()
        with redirect_stderr(error):
            code = gate_importance.main([
                "--manifest", str(self.root / "missing.toml")])
        self.assertEqual(code, 2)
        self.assertIn("GATE_IMPORTANCE: FAIL", error.getvalue())
        makefile = (ROOT / "Makefile").read_text()
        self.assertRegex(makefile, r"(?m)^gate-importance:\n\t@?python3 "
                                   r"scripts/gate_importance\.py")
        tools = (ROOT / "tools.toml").read_text()
        self.assertIn("[tool.gate-importance]", tools)
        self.assertIn("gate_importance.py", (ROOT / "scripts/README.md").read_text())
        self.assertIn("gate_importance.py",
                      (ROOT / "docs/check_pipeline.md").read_text())
        self.assertIn("test_gate_importance.py",
                      (ROOT / "scripts/fixtures/check_cpu_tests.txt").read_text())


if __name__ == "__main__":
    unittest.main()
