#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I121 comment audit — parse the approved attribution tags, classify
#   unmarked/body comments for review, flag private material in comments and
#   list third-party source/license claims. Report-only except private
#   material, which is a gate candidate. No network or source edits.

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "gx.comment_audit/1"
C_SUFFIXES = {".c", ".h", ".cc", ".cpp", ".cxx", ".hpp",
              ".frag", ".vert", ".geom", ".comp", ".glsl"}
HASH_SUFFIXES = {".py", ".sh", ".bash", ".toml", ".yaml", ".yml"}
MD_SUFFIXES = {".md", ".html", ".htm"}
SKIP_DIRS = {".git", "build", "__pycache__", ".cache", "reports", "bugs"}

NEW_TAG_RE = re.compile(r"^\[([A-Za-z0-9_.-]+)(?::(.*))?\]$")
LEGACY_TAG_RE = re.compile(r"^(?://\s*)?(ai|opencode)\s*:\s*(.*)$",
                           re.IGNORECASE)
THIRD_PARTY_RE = re.compile(
    r"\b(?:ported from|based on|copyright|MIT|BSD|CC0|gist\.github|"
    r"https?://)\b", re.IGNORECASE)
LICENSE_REF_RE = re.compile(r"\blicense/|\bNOTICE\b|\bSPDX\b|\bGPL\b",
                            re.IGNORECASE)
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ALLOWED_KEYS = {"tool", "model", "date", "idea", "issue", "reason", "at"}

try:
    import secret_scan
except ImportError:  # pragma: no cover - direct script execution
    sys.path.insert(0, str(ROOT / "scripts"))
    import secret_scan


def strip_delimiters(text):
    text = text.strip()
    if text.startswith("/*"):
        text = text[2:]
    if text.endswith("*/"):
        text = text[:-2]
    if text.startswith("//"):
        text = text[2:]
    if text.startswith("#"):
        text = text[1:]
    if text.startswith("<!--"):
        text = text[4:]
    if text.endswith("-->"):
        text = text[:-3]
    return text.strip()


def comment_first_line(text):
    for line in text.splitlines():
        value = line.strip().lstrip("*").strip()
        if value:
            return value
    return ""


def split_fields(text):
    parts = []
    current = []
    quote = None
    escaped = False
    for char in text:
        if escaped:
            current.append(char)
            escaped = False
            continue
        if char == "\\" and quote:
            current.append(char)
            escaped = True
            continue
        if quote:
            current.append(char)
            if char == quote:
                quote = None
            continue
        if char in ("'", '"'):
            quote = char
            current.append(char)
            continue
        if char == ",":
            parts.append("".join(current).strip())
            current = []
            continue
        current.append(char)
    if current:
        parts.append("".join(current).strip())
    return [part for part in parts if part]


def unquote(value):
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


def parse_tag(text):
    line = comment_first_line(strip_delimiters(text))
    if not line:
        return None
    match = NEW_TAG_RE.match(line)
    legacy = False
    if match:
        tag = match.group(1)
        body = match.group(2) or ""
    else:
        match = LEGACY_TAG_RE.match(line)
        if not match:
            return None
        tag = match.group(1).lower()
        body = match.group(2) or ""
        legacy = True
    fields = {}
    issues = []
    if body:
        if legacy:
            fields["reason"] = body.strip()
        elif "=" not in body and tag.lower() not in ("ai", "opencode"):
            return None
        else:
            for part in split_fields(body):
                if "=" not in part:
                    issues.append("field-without-key")
                    continue
                key, value = part.split("=", 1)
                key = key.strip()
                value = unquote(value.strip())
                if not key:
                    issues.append("empty-key")
                    continue
                if key in fields:
                    issues.append(f"duplicate-{key}")
                if key not in ALLOWED_KEYS:
                    issues.append(f"unknown-{key}")
                if key == "date" and not DATE_RE.match(value):
                    issues.append("bad-date")
                if key == "reason" and not (
                        part.split("=", 1)[1].strip().startswith(("'", '"'))):
                    issues.append("unquoted-reason")
                fields[key] = value
            if len(fields) > 3:
                issues.append("field-budget")
    if not legacy and tag.lower() == "gx":
        return None
    if legacy and tag == "opencode":
        tag = "ai"
    return {
        "tag": tag,
        "legacy": legacy,
        "fields": fields,
        "issues": issues,
    }


def c_comments(text):
    comments = []
    index = 0
    line = 1
    brace = 0
    line_has_code = False
    length = len(text)
    while index < length:
        char = text[index]
        if char == "\n":
            line += 1
            line_has_code = False
            index += 1
            continue
        if char == "/" and index + 1 < length and text[index + 1] == "/":
            start_line = line
            index += 2
            start = index
            while index < length and text[index] != "\n":
                index += 1
            raw = text[start:index]
            comments.append({
                "start_line": start_line,
                "end_line": line,
                "text": raw,
                "style": "line",
                "inline": line_has_code,
                "brace_depth": brace,
            })
            continue
        if char == "/" and index + 1 < length and text[index + 1] == "*":
            start_line = line
            inline = line_has_code
            index += 2
            start = index
            while index < length:
                if text[index] == "*" and index + 1 < length and text[index + 1] == "/":
                    break
                if text[index] == "\n":
                    line += 1
                index += 1
            raw = text[start:index]
            if index < length:
                index += 2
            comments.append({
                "start_line": start_line,
                "end_line": line,
                "text": raw,
                "style": "block",
                "inline": inline,
                "brace_depth": brace,
            })
            continue
        if char in ("'", '"'):
            quote = char
            index += 1
            while index < length:
                if text[index] == "\\":
                    index += 2
                    continue
                if text[index] == quote:
                    index += 1
                    break
                if text[index] == "\n":
                    line += 1
                index += 1
            line_has_code = True
            continue
        if char == "{":
            brace += 1
            line_has_code = True
            index += 1
            continue
        if char == "}":
            brace = max(0, brace - 1)
            line_has_code = True
            index += 1
            continue
        if not char.isspace():
            line_has_code = True
        index += 1
    return comments


def hash_comments(text):
    comments = []
    for number, line in enumerate(text.splitlines(), 1):
        index = line.find("#")
        if index < 0:
            continue
        comments.append({
            "start_line": number,
            "end_line": number,
            "text": line[index + 1:],
            "style": "line",
            "inline": bool(line[:index].strip()),
            "brace_depth": 0,
        })
    return comments


def markdown_code_mask(text):
    mask = bytearray(len(text))
    offset = 0
    fenced = False
    for line in text.splitlines(True):
        stripped = line.lstrip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            fenced = not fenced
            for index in range(offset, offset + len(line)):
                mask[index] = 1
        elif fenced:
            for index in range(offset, offset + len(line)):
                mask[index] = 1
        offset += len(line)
    for match in re.finditer(r"`[^`\n]*`", text):
        for index in range(match.start(), match.end()):
            mask[index] = 1
    return mask


def markdown_comments(text):
    comments = []
    mask = markdown_code_mask(text)
    for match in re.finditer(r"<!--(.*?)-->", text, re.S):
        if mask[match.start()]:
            continue
        start = text.count("\n", 0, match.start()) + 1
        end = start + match.group(1).count("\n")
        comments.append({
            "start_line": start,
            "end_line": end,
            "text": match.group(1),
            "style": "block",
            "inline": False,
            "brace_depth": 0,
        })
    return comments


def scope_for(comment):
    if comment["inline"]:
        return "inline"
    if comment["brace_depth"] > 0:
        return "nested"
    return "header"


def collect_files(paths):
    files = []
    for raw in paths:
        path = Path(raw)
        if not path.is_absolute():
            path = ROOT / path
        if path.is_file():
            files.append(path)
            continue
        if not path.is_dir():
            continue
        for candidate in path.rglob("*"):
            if not candidate.is_file():
                continue
            if set(candidate.relative_to(ROOT).parts[:-1]) & SKIP_DIRS:
                continue
            suffix = candidate.suffix.lower()
            if (suffix in C_SUFFIXES or suffix in HASH_SUFFIXES
                    or suffix in MD_SUFFIXES):
                files.append(candidate)
    return sorted(set(files))


def tracked_files():
    try:
        result = subprocess.run(
            ["git", "-C", str(ROOT), "ls-files", "-z",
             "--cached", "--others", "--exclude-standard"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True)
        names = [name for name in result.stdout.decode().split("\0") if name]
    except (OSError, subprocess.SubprocessError):
        return collect_files(["resources/shader"])
    files = []
    for name in names:
        suffix = Path(name).suffix.lower()
        if (suffix in C_SUFFIXES or suffix in HASH_SUFFIXES
                or suffix in MD_SUFFIXES):
            files.append(ROOT / name)
    return files


def audit_file(path):
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    suffix = path.suffix.lower()
    if suffix in C_SUFFIXES:
        comments = c_comments(text)
    elif suffix in HASH_SUFFIXES:
        comments = hash_comments(text)
    else:
        comments = markdown_comments(text)
    try:
        relative = path.relative_to(ROOT).as_posix()
    except ValueError:
        relative = path.name
    secrets = secret_scan.scan_text(text)
    secret_by_line = {}
    for line, rule in secrets:
        secret_by_line.setdefault(line, []).append(rule)
    result = {
        "file": relative,
        "comments": [],
        "private": [],
        "third_party": [],
        "malformed": [],
    }
    for comment in comments:
        tag = parse_tag(comment["text"])
        scope = scope_for(comment)
        entry = {
            "line": comment["start_line"],
            "end_line": comment["end_line"],
            "scope": scope,
            "tag": tag,
            "text": comment_first_line(comment["text"])[:240],
        }
        result["comments"].append(entry)
        if tag and tag["issues"]:
            result["malformed"].append({
                "file": relative,
                "line": comment["start_line"],
                "tag": tag["tag"],
                "issues": tag["issues"],
            })
        for line in range(comment["start_line"], comment["end_line"] + 1):
            for rule in secret_by_line.get(line, []):
                result["private"].append({
                    "file": relative,
                    "line": line,
                    "rule": rule,
                })
        body = strip_delimiters(comment["text"])
        if THIRD_PARTY_RE.search(body) and not LICENSE_REF_RE.search(body):
            result["third_party"].append({
                "file": relative,
                "line": comment["start_line"],
                "text": comment_first_line(body)[:240],
            })
    return result


def audit(paths, all_files=False):
    files = tracked_files() if all_files else collect_files(paths)
    results = []
    total_comments = 0
    tagged = 0
    unmarked = 0
    nested_unmarked = 0
    tag_counts = {}
    private = []
    third_party = []
    malformed = []
    for path in files:
        result = audit_file(path)
        if result is None:
            continue
        results.append(result)
        for comment in result["comments"]:
            total_comments += 1
            tag = comment["tag"]
            if tag:
                tagged += 1
                tag_counts[tag["tag"]] = tag_counts.get(tag["tag"], 0) + 1
            else:
                unmarked += 1
                if comment["scope"] == "nested":
                    nested_unmarked += 1
        private.extend(result["private"])
        third_party.extend(result["third_party"])
        malformed.extend(result["malformed"])
    return {
        "schema": SCHEMA,
        "files": len(results),
        "comments": total_comments,
        "tagged": tagged,
        "unmarked": unmarked,
        "nested_unmarked": nested_unmarked,
        "tag_counts": tag_counts,
        "private": private,
        "third_party": third_party,
        "malformed": malformed,
        "details": results,
    }


def is_rationale_comment(text):
    value = text.strip()
    if len(value) < 12:
        return False
    if re.fullmatch(r"[-=_*/\s]+", value):
        return False
    if re.match(r"^[-=_*]", value):
        return False
    if ";" in value or "{" in value or "}" in value:
        return False
    if re.match(r"^(?:uniform|layout|const|float|vec[234]|mat[234]|"
                r"int|bool|void|if|for|while|return|#)\b", value):
        return False
    return True


def human_text(report):
    lines = []
    for result in report["details"]:
        for comment in result["comments"]:
            if comment["tag"] or comment["scope"] == "inline":
                continue
            if not is_rationale_comment(comment["text"]):
                continue
            lines.append(
                f"{result['file']}:{comment['line']} "
                f"[{comment['scope']}] {comment['text']}")
    return "\n".join(lines) + ("\n" if lines else "")


def main():
    parser = argparse.ArgumentParser(
        description="Report-only comment attribution/private-material audit.")
    parser.add_argument("paths", nargs="*", default=["resources/shader"],
                        help="files or directories (default: resources/shader)")
    parser.add_argument("--all", action="store_true",
                        help="scan tracked source/Markdown files instead")
    parser.add_argument("--json", type=Path,
                        help="write the full JSON report")
    parser.add_argument("--human", type=Path,
                        help="write unmarked non-inline comments")
    parser.add_argument("--strict", action="store_true",
                        help="exit 1 when private material is found")
    arguments = parser.parse_args()
    paths = arguments.paths or ["resources/shader"]
    report = audit(paths, arguments.all)
    if arguments.json:
        arguments.json.parent.mkdir(parents=True, exist_ok=True)
        arguments.json.write_text(json.dumps(report, indent=2) + "\n",
                                  encoding="utf-8")
    if arguments.human:
        arguments.human.parent.mkdir(parents=True, exist_ok=True)
        arguments.human.write_text(human_text(report), encoding="utf-8")
    print(f"COMMENT_AUDIT: {report['files']} files, {report['comments']} "
          f"comments, {report['tagged']} tagged, {report['unmarked']} "
          f"unmarked ({report['nested_unmarked']} nested)")
    print(f"  private material: {len(report['private'])}")
    print(f"  third-party claims without a license reference: "
          f"{len(report['third_party'])}")
    print(f"  malformed tags: {len(report['malformed'])}")
    if arguments.strict and report["private"]:
        for finding in report["private"]:
            print(f"COMMENT_AUDIT: FAIL — {finding['file']}:"
                  f"{finding['line']} {finding['rule']}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
