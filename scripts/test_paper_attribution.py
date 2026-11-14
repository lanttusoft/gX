#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: negative controls for the paper-attribution gate: missing sections, AI
#   marker, DOI ledger coverage, README index and private-path leaks.

import tempfile
import unittest
from pathlib import Path

import paper_attribution_check as gate


PAPER = """# Test paper

<!-- //ai: test paper -->

Status: **research note** (test tree). Not peer-reviewed; revision-specific.

## Thesis

A test.

## References

- A. Author. “A Test Work.” 2026. <https://doi.org/10.1234/test.2026> — test.

## Code and asset lineage

Uses [license/NOTICE.md](../../license/NOTICE.md) and
[license/provenance.json](../../license/provenance.json).

## AI assistance

AI-assisted drafting.

## Reproduction

`make test`.
"""

LEDGER = """# Citations

<!-- //ai: test ledger -->

## Policy

A citation is not a license.

## Register

| Work | Identifier | Kind | Used by | Claim | Rights | Accessed |
| --- | --- | --- | --- | --- | --- | --- |
| Test work | <https://doi.org/10.1234/test.2026> | primary | paper | test | citation only | 2026-11-14 |
"""

README = """# Papers

## Papers

- [Test paper](paper_test.md)
"""


class PaperAttributionTests(unittest.TestCase):
    def make_tree(self, paper=PAPER, ledger=LEDGER, readme=README):
        directory = tempfile.TemporaryDirectory()
        root = Path(directory.name)
        (root / "docs" / "papers").mkdir(parents=True)
        (root / "license").mkdir()
        (root / "license" / "NOTICE.md").write_text("notices\n")
        (root / "license" / "provenance.json").write_text("{}\n")
        (root / "docs" / "papers" / "paper_test.md").write_text(paper)
        (root / "docs" / "papers" / "README.md").write_text(readme)
        (root / "docs" / "citations.md").write_text(ledger)
        self.addCleanup(directory.cleanup)
        return root

    def test_valid_tree_passes(self):
        issues, papers, dois = gate.audit(self.make_tree())
        self.assertEqual(issues, [])
        self.assertEqual((papers, dois), (1, 1))

    def test_missing_section_is_reported(self):
        root = self.make_tree(paper=PAPER.replace("## AI assistance", "## Notes"))
        issues, _, _ = gate.audit(root)
        self.assertTrue(any("missing ## AI assistance" in item for item in issues))

    def test_missing_ai_marker_is_reported(self):
        root = self.make_tree(paper=PAPER.replace("<!-- //ai: test paper -->", ""))
        issues, _, _ = gate.audit(root)
        self.assertTrue(any("missing //ai marker" in item for item in issues))

    def test_doi_must_be_in_ledger(self):
        ledger = LEDGER.replace("10.1234/test.2026", "10.1234/other.2026")
        root = self.make_tree(ledger=ledger)
        issues, _, _ = gate.audit(root)
        self.assertTrue(any("DOI is missing from docs/citations.md" in item
                            for item in issues))

    def test_paper_must_be_linked_from_readme(self):
        root = self.make_tree(readme="# Papers\n")
        issues, _, _ = gate.audit(root)
        self.assertTrue(any("not linked from docs/papers/README.md" in item
                            for item in issues))

    def test_malformed_doi_is_reported(self):
        root = self.make_tree(paper=PAPER.replace("10.1234/test.2026",
                                                  "not-a-doi"))
        issues, _, _ = gate.audit(root)
        self.assertTrue(any("malformed DOI URL" in item for item in issues))

    def test_private_path_is_reported(self):
        root = self.make_tree(paper=PAPER + "\nSee /home/private/notes.\n")
        issues, _, _ = gate.audit(root)
        self.assertTrue(any("private filesystem path" in item for item in issues))


if __name__ == "__main__":
    unittest.main()
