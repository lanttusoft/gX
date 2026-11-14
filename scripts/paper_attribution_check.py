#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: research-paper attribution gate — required sections, status/AI markers,
#   DOI syntax, ledger coverage and paper-index links. Docs-only; it does not
#   judge the truth of a citation or replace a license/provenance review.
"""Validate the docs/papers attribution contract and its citation ledger.

A paper is a revision-specific research note, not a peer-reviewed publication.
The gate enforces the mechanical parts of docs/papers/README.md: the required
sections, a status line that says the note is not peer-reviewed, the AI marker,
the license/provenance lineage links, DOI syntax and a matching entry in
docs/citations.md. It never fetches the network and never treats a citation as
a redistribution license.
"""

import argparse
import re
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PAPERS = ROOT / "docs" / "papers"
LEDGER = ROOT / "docs" / "citations.md"
README = PAPERS / "README.md"

REQUIRED_SECTIONS = (
    "## References",
    "## Code and asset lineage",
    "## AI assistance",
    "## Reproduction",
)
REQUIRED_LINEAGE = ("license/NOTICE.md", "license/provenance.json")
DOI_RE = re.compile(r"https://doi\.org/\S+")
DOI_VALID_RE = re.compile(r"https://doi\.org/10\.\d{4,9}/\S+")
AI_MARKER_RE = re.compile(r"<!--\s*//ai:")
STATUS_RE = re.compile(r"^Status:(.*?)(?:\n\s*\n|\Z)", re.M | re.S)
PRIVATE_PATH_RE = re.compile(r"(?:file://|(?:^|[\s(])(?:/mnt/|/home/|[A-Za-z]:\\\\))")
DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")


def _section(text, heading):
    start = text.find(heading)
    if start < 0:
        return ""
    start += len(heading)
    end = text.find("\n## ", start)
    return text[start:] if end < 0 else text[start:end]


def _paper_names(root):
    papers_dir = root / "docs" / "papers"
    return sorted(path for path in papers_dir.glob("paper_*.md") if path.is_file())


def _doi_urls(text):
    return [match.group(0).rstrip(".,;:)]}>\"'`")
            for match in DOI_RE.finditer(text)]


def audit(root=ROOT):
    """Return (issues, paper_count, doi_count) for a repository root."""
    root = Path(root)
    papers_dir = root / "docs" / "papers"
    ledger_path = root / "docs" / "citations.md"
    readme_path = papers_dir / "README.md"
    issues = []

    if not papers_dir.is_dir():
        return ["docs/papers is missing"], 0, 0
    if not ledger_path.is_file():
        return ["docs/citations.md is missing"], 0, 0
    if not readme_path.is_file():
        return ["docs/papers/README.md is missing"], 0, 0
    for relative in REQUIRED_LINEAGE:
        if not (root / relative).is_file():
            issues.append(f"missing lineage target: {relative}")

    ledger = ledger_path.read_text(encoding="utf-8", errors="replace")
    ledger_dois = _doi_urls(ledger)
    ledger_valid = {url for url in ledger_dois if DOI_VALID_RE.fullmatch(url)}
    if "## Register" not in ledger:
        issues.append("docs/citations.md: missing ## Register section")
    if "citation is not a license" not in ledger.lower():
        issues.append("docs/citations.md: missing the citation/license policy statement")
    if len(ledger_dois) != len(set(ledger_dois)):
        issues.append("docs/citations.md: duplicate DOI entry")
    for line in ledger.splitlines():
        if "https://doi.org/" not in line:
            continue
        if not re.search(r"\|\s*(?:primary|secondary|practitioner)"
                         r"(?:\s*\([^|]*\))?\s*\|", line, re.I):
            issues.append("docs/citations.md: DOI row lacks primary/secondary kind")
        if not DATE_RE.search(line):
            issues.append("docs/citations.md: DOI row lacks an access date")
        for url in _doi_urls(line):
            if not DOI_VALID_RE.fullmatch(url):
                issues.append(f"docs/citations.md: malformed DOI URL {url}")

    readme = readme_path.read_text(encoding="utf-8", errors="replace")
    paper_paths = _paper_names(root)
    if not paper_paths:
        issues.append("docs/papers: no paper_*.md files")
    doi_total = 0
    ledger_set = ledger_valid
    for paper in paper_paths:
        text = paper.read_text(encoding="utf-8", errors="replace")
        label = paper.relative_to(root)
        if f"]({paper.name})" not in readme:
            issues.append(f"{label}: not linked from docs/papers/README.md")
        for heading in REQUIRED_SECTIONS:
            if heading not in text:
                issues.append(f"{label}: missing {heading}")
        status = STATUS_RE.search(text)
        if not status:
            issues.append(f"{label}: missing Status line")
        elif not re.search(r"not\s+peer-reviewed", status.group(1), re.I):
            issues.append(f"{label}: Status must say the note is not peer-reviewed")
        if not AI_MARKER_RE.search(text[:1500]):
            issues.append(f"{label}: missing //ai marker near the top")
        references = _section(text, "## References")
        if not re.search(r"^\s*(?:[-*]|\d+\.)\s+\S", references, re.M):
            issues.append(f"{label}: References section has no entries")
        lineage = _section(text, "## Code and asset lineage")
        for target in REQUIRED_LINEAGE:
            if target not in lineage:
                issues.append(f"{label}: lineage section does not link {target}")
        reproduction = _section(text, "## Reproduction")
        if not re.search(r"\b(?:make|python3|\./build/)\b", reproduction):
            issues.append(f"{label}: Reproduction section has no runnable command")
        if PRIVATE_PATH_RE.search(text):
            issues.append(f"{label}: contains a private filesystem path")
        for url in _doi_urls(text):
            doi_total += 1
            if not DOI_VALID_RE.fullmatch(url):
                issues.append(f"{label}: malformed DOI URL {url}")
            elif url not in ledger_set:
                issues.append(f"{label}: DOI is missing from docs/citations.md: {url}")
    return issues, len(paper_paths), doi_total


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strict", action="store_true",
                        help="exit 1 on any attribution issue")
    args = parser.parse_args()
    issues, papers, dois = audit()
    if issues:
        print(f"PAPER_ATTRIBUTION: {len(issues)} issue(s)")
        for issue in issues:
            print(f"  [PAPER] {issue}")
        return 1 if args.strict else 0
    print(f"PAPER_ATTRIBUTION: PASS — {papers} paper(s), {dois} DOI link(s); "
          "sections, AI marker, lineage, index and ledger coverage clean")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError) as error:
        print(f"PAPER_ATTRIBUTION: FAIL — {error}", file=sys.stderr)
        sys.exit(1)
