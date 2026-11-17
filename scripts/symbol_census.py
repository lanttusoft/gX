#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: read-only codebase symbol census (GX-I069). Lexical tier only in this
#   slice; declaration-grade AST counting is a later libclang tier. No source
#   writes, no engine build, no GPU.
"""Count codebase symbols and emit deterministic JSON/Markdown.

The lexical tier is configuration-independent: it counts every preprocessor
branch and does not expand macros. It is an inventory, not a compiler. Use
scripts/type_audit.py for declaration-grade type checks and
scripts/dead_symbols.py for deletion hints.
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = ROOT / "src"
DEFAULT_BASELINE = ROOT / "scripts" / "fixtures" / "symbol_census_baseline.json"
DEFAULT_EXCLUDES = ("src/external/", "src/tools/imgui/")
SOURCE_SUFFIXES = (".c", ".h", ".cpp", ".hpp")
SCHEMA_VERSION = 1
TYPE_KEYWORDS = ("struct", "union", "class", "enum")
DECL_REJECT = (
    "if", "for", "while", "switch", "case", "return", "else", "do",
    "static_assert", "_Static_assert", "using", "namespace", "template",
    "public", "private", "protected", "friend", "operator",
)
COUNT_KEYS = (
    "enums", "enumerators", "typedefs", "structs", "unions", "classes",
    "macros_object", "macros_function", "include_guards",
    "functions_declared", "functions_defined", "functions_static",
    "functions_inline", "globals", "globals_static", "extern_decls",
    "ai_markers", "opencode_markers",
)


def _blank(text, start, end):
    out = list(text)
    for index in range(start, min(end, len(text))):
        if out[index] != "\n":
            out[index] = " "
    return "".join(out)


def mask_code(text):
    """Blank comments/strings while preserving newlines and offsets."""
    out = list(text)
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        nxt = text[index + 1] if index + 1 < length else ""
        if char == "/" and nxt == "/":
            out[index] = out[index + 1] = " "
            index += 2
            while index < length and text[index] != "\n":
                out[index] = " "
                index += 1
            continue
        if char == "/" and nxt == "*":
            out[index] = out[index + 1] = " "
            index += 2
            while index < length:
                if text[index] == "*" and index + 1 < length and text[index + 1] == "/":
                    out[index] = out[index + 1] = " "
                    index += 2
                    break
                if text[index] != "\n":
                    out[index] = " "
                index += 1
            continue
        if char == "R" and nxt == '"' and (
                index == 0 or not (text[index - 1].isalnum() or text[index - 1] == "_")):
            open_paren = text.find("(", index + 2)
            if open_paren != -1:
                delimiter = text[index + 2:open_paren]
                close = text.find(")" + delimiter + '"', open_paren + 1)
                if close != -1:
                    end = close + len(delimiter) + 2
                    for cursor in range(index, end):
                        if out[cursor] != "\n":
                            out[cursor] = " "
                    index = end
                    continue
        if char in ('"', "'"):
            quote = char
            out[index] = " "
            index += 1
            while index < length:
                if text[index] == "\\":
                    out[index] = " "
                    if index + 1 < length and text[index + 1] != "\n":
                        out[index + 1] = " "
                    index += 2
                    continue
                if text[index] == quote:
                    out[index] = " "
                    index += 1
                    break
                if text[index] != "\n":
                    out[index] = " "
                index += 1
            continue
        index += 1
    return "".join(out)


def strip_preprocessor(masked):
    lines = masked.splitlines(keepends=True)
    out = []
    in_directive = False
    for line in lines:
        if in_directive or line.lstrip().startswith("#"):
            in_directive = line.rstrip().endswith("\\")
            out.append("".join("\n" if char == "\n" else " " for char in line))
        else:
            out.append(line)
    return "".join(out)


def collect_directives(text, masked):
    original = text.splitlines()
    masked_lines = masked.splitlines()
    directives = []
    index = 0
    while index < len(original):
        start = index
        line = original[index]
        directive_line = masked_lines[index] if index < len(masked_lines) else ""
        while line.rstrip().endswith("\\") and index + 1 < len(original):
            line = line.rstrip()[:-1] + original[index + 1]
            directive_line = directive_line.rstrip()[:-1] + (
                masked_lines[index + 1] if index + 1 < len(masked_lines) else "")
            index += 1
        if directive_line.lstrip().startswith("#"):
            directives.append((start + 1, line.strip()))
        index += 1
    return directives


def count_macros(directives):
    counts = {"macros_object": 0, "macros_function": 0, "include_guards": 0}
    guard = None
    for _, directive in directives:
        match = re.match(r"#\s*ifndef\s+([A-Za-z_]\w*)", directive)
        if match:
            guard = match.group(1)
            break
    for _, directive in directives:
        match = re.match(r"#\s*define\s+([A-Za-z_]\w*)(\()?", directive)
        if not match:
            if re.match(r"#\s*pragma\s+once\b", directive):
                counts["include_guards"] += 1
            continue
        name = match.group(1)
        if guard and name == guard:
            counts["include_guards"] += 1
            guard = None
            continue
        if match.group(2):
            counts["macros_function"] += 1
        else:
            counts["macros_object"] += 1
    return counts


def count_markers(text):
    ai = len(re.findall(r"//\s*ai\s*:", text, re.IGNORECASE))
    opencode = len(re.findall(r"//\s*opencode\s*:", text, re.IGNORECASE))
    spdx = 1 if "SPDX-License-Identifier" in "\n".join(
        text.splitlines()[:40]) else 0
    return {"ai_markers": ai, "opencode_markers": opencode, "spdx_files": spdx}


def matching_brace(code, start):
    depth = 0
    index = start
    while index < len(code):
        if code[index] == "{":
            depth += 1
        elif code[index] == "}":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return -1


def split_top_level(code):
    """Yield (header, body, terminator, start, end) at file/namespace scope."""
    segments = []
    start = 0
    index = 0
    paren = 0
    bracket = 0
    while index < len(code):
        char = code[index]
        if char == "(":
            paren += 1
        elif char == ")":
            paren = max(0, paren - 1)
        elif char == "[":
            bracket += 1
        elif char == "]":
            bracket = max(0, bracket - 1)
        elif char == "{" and paren == 0 and bracket == 0:
            close = matching_brace(code, index)
            if close < 0:
                segments.append((code[start:index], None, "unclosed", start, index))
                return segments
            segments.append((code[start:index], code[index + 1:close], "body",
                             start, close + 1))
            index = close + 1
            start = index
            continue
        elif char == ";" and paren == 0 and bracket == 0:
            segments.append((code[start:index + 1], None, "stmt", start, index + 1))
            index += 1
            start = index
            continue
        index += 1
    tail = code[start:]
    if tail.strip():
        segments.append((tail, None, "tail", start, len(code)))
    return segments


def normalize_space(text):
    return re.sub(r"\s+", " ", text).strip()


def split_arguments(text):
    parts = []
    start = 0
    paren = 0
    bracket = 0
    brace = 0
    index = 0
    while index < len(text):
        char = text[index]
        if char == "(":
            paren += 1
        elif char == ")":
            paren = max(0, paren - 1)
        elif char == "[":
            bracket += 1
        elif char == "]":
            bracket = max(0, bracket - 1)
        elif char == "{":
            brace += 1
        elif char == "}":
            brace = max(0, brace - 1)
        elif char == "," and paren == 0 and bracket == 0 and brace == 0:
            parts.append(text[start:index].strip())
            start = index + 1
        index += 1
    tail = text[start:].strip()
    if tail:
        parts.append(tail)
    return parts


def count_enumerators(body):
    count = 0
    for part in split_arguments(body):
        if re.match(r"^[A-Za-z_]\w*\b", part):
            count += 1
    return count


def first_top_level_paren(header):
    index = 0
    bracket = 0
    while index < len(header):
        char = header[index]
        if char == "[":
            bracket += 1
        elif char == "]":
            bracket = max(0, bracket - 1)
        elif char == "(" and bracket == 0:
            return index
        index += 1
    return -1


def looks_like_function(header):
    text = normalize_space(header)
    if not text or text.startswith("typedef "):
        return False
    if looks_like_type_definition(text):
        return False
    if re.match(r"^(%s)\b" % "|".join(DECL_REJECT), text):
        return False
    if "(*" in text or re.search(r"\(\s*\*", text):
        return False
    paren = first_top_level_paren(text)
    if paren < 0:
        return False
    before = text[:paren].strip()
    after = text[paren + 1:]
    if "=" in before:
        return False
    if before.endswith("]"):
        return False
    tokens = re.findall(r"[A-Za-z_]\w*", before)
    if len(tokens) < 2:
        return False
    if not re.search(r"\)\s*$", after[:after.find(")") + 1] if ")" in after else ""):
        return False
    return True


def function_qualifiers(header):
    text = normalize_space(header)
    static = bool(re.search(r"\bstatic\b", text))
    inline = bool(re.search(r"\binline\b", text))
    return static, inline


def function_name(header):
    text = normalize_space(header)
    paren = first_top_level_paren(text)
    if paren < 0:
        return ""
    before = text[:paren].rstrip()
    match = re.search(r"([A-Za-z_]\w*)\s*$", before)
    if match:
        return match.group(1)
    match = re.search(r"([A-Za-z_]\w*)\s*\)?\s*$", before)
    return match.group(1) if match else ""


def looks_like_type_definition(header):
    text = normalize_space(header)
    if first_top_level_paren(text) >= 0:
        return False
    return bool(re.search(r"\b(struct|union|class|enum)\b", text))


def type_kind(header):
    text = normalize_space(header)
    for kind in ("enum", "union", "class", "struct"):
        if re.search(r"\b%s\b" % kind, text):
            return kind
    return ""


def looks_like_variable(stmt):
    text = normalize_space(stmt)
    if not text.endswith(";"):
        return False
    body = text[:-1].strip()
    if not body:
        return False
    if re.match(r"^(typedef|using|namespace|template|extern\s*\"C\")\b", body):
        return False
    if re.match(r"^(%s)\b" % "|".join(DECL_REJECT), body):
        return False
    if re.match(r"^[A-Z][A-Z0-9_]*\s*\(", body):
        return False
    if "(" in body and looks_like_function(body + ";"):
        return False
    if not re.search(r"[A-Za-z_]\w*", body):
        return False
    return True


def symbol_entry(name, kind, rel, line, defined=False, static=False):
    return {
        "name": name,
        "kind": kind,
        "file": rel,
        "line": line,
        "defined": bool(defined),
        "static": bool(static),
    }


def parse_scope(code, rel, counts, symbols, line_base=0, allow_globals=True):
    errors = []
    pending_alias = False
    for header, body, terminator, start, end in split_top_level(code):
        leading = header[:len(header) - len(header.lstrip())]
        line = line_base + 1 + code.count("\n", 0, start) + leading.count("\n")
        text = normalize_space(header)
        if terminator == "unclosed":
            errors.append("%s:%d: unclosed brace" % (rel, line))
            break
        if body is not None:
            if re.match(r"^extern\s*$", text) or text.startswith("namespace "):
                nested = parse_scope(body, rel, counts, symbols,
                                     line_base + code.count("\n", 0, start + 1),
                                     allow_globals)
                errors.extend(nested)
                continue
            if looks_like_type_definition(header):
                kind = type_kind(header)
                if kind == "enum":
                    counts["enums"] += 1
                    counts["enumerators"] += count_enumerators(body)
                    kind_name = "enum"
                elif kind == "union":
                    counts["unions"] += 1
                    kind_name = "union"
                elif kind == "class":
                    counts["classes"] += 1
                    kind_name = "class"
                else:
                    counts["structs"] += 1
                    kind_name = "struct"
                if "typedef" in text.split():
                    counts["typedefs"] += 1
                    pending_alias = True
                name_match = re.search(r"\b%s\s+([A-Za-z_]\w*)" % kind, text)
                if name_match:
                    symbols.append(symbol_entry(name_match.group(1), kind_name,
                                                rel, line, defined=True))
                continue
            if looks_like_function(header):
                name = function_name(header)
                static, inline = function_qualifiers(header)
                counts["functions_defined"] += 1
                if static:
                    counts["functions_static"] += 1
                if inline:
                    counts["functions_inline"] += 1
                if name:
                    symbols.append(symbol_entry(name, "function", rel, line,
                                                defined=True, static=static))
                continue
            if allow_globals and looks_like_variable(header + ";"):
                text_value = normalize_space(header + ";")
                if re.match(r"^extern\b", text_value):
                    counts["extern_decls"] += 1
                elif re.match(r"^static\b", text_value):
                    counts["globals_static"] += 1
                else:
                    counts["globals"] += 1
                continue
            continue
        if pending_alias:
            pending_alias = False
            continue
        if re.match(r"^typedef\b", text) or re.match(r"^using\s+[A-Za-z_]\w*\s*=", text):
            counts["typedefs"] += 1
            continue
        if looks_like_type_definition(header) and text.endswith(";"):
            continue
        if looks_like_function(header):
            name = function_name(header)
            static, inline = function_qualifiers(header)
            counts["functions_declared"] += 1
            if static:
                counts["functions_static"] += 1
            if inline:
                counts["functions_inline"] += 1
            if name:
                symbols.append(symbol_entry(name, "function", rel, line,
                                            defined=False, static=static))
            continue
        if allow_globals and looks_like_variable(header):
            text_value = normalize_space(header)
            if re.match(r"^extern\b", text_value):
                counts["extern_decls"] += 1
            elif re.match(r"^static\b", text_value):
                counts["globals_static"] += 1
            else:
                counts["globals"] += 1
            continue
    return errors


def analyze_text(text, rel):
    counts = {key: 0 for key in COUNT_KEYS}
    masked = mask_code(text)
    code = strip_preprocessor(masked)
    directives = collect_directives(text, masked)
    counts.update(count_macros(directives))
    counts.update(count_markers(text))
    counts.pop("spdx_files", None)
    markers = count_markers(text)
    symbols = []
    errors = parse_scope(code, rel, counts, symbols)
    language = "cxx" if rel.endswith((".cpp", ".hpp")) or rel.startswith("src/tools/") else "c"
    role = "header" if rel.endswith((".h", ".hpp")) else "source"
    return {
        "path": rel,
        "language": language,
        "role": role,
        "lines": len(text.splitlines()),
        "counts": counts,
        "markers": markers,
        "symbols": symbols,
        "errors": errors,
    }


def file_list(root, source, include_external, include_untracked):
    try:
        command = ["git", "-C", str(root), "ls-files"]
        tracked = subprocess.run(command, capture_output=True, text=True, check=True).stdout
        names = tracked.splitlines()
        if include_untracked:
            extra = subprocess.run(
                ["git", "-C", str(root), "ls-files", "--others", "--exclude-standard"],
                capture_output=True, text=True, check=True).stdout.splitlines()
            names.extend(extra)
    except (OSError, subprocess.CalledProcessError):
        names = [str(path.relative_to(root)) for path in source.rglob("*")]
    result = []
    prefix = str(source.relative_to(root)) + "/"
    for name in sorted(set(names)):
        if not name.startswith(prefix):
            continue
        if not name.endswith(SOURCE_SUFFIXES):
            continue
        if not include_external and name.startswith(DEFAULT_EXCLUDES):
            continue
        result.append(name)
    return result


def subsystem_of(rel):
    parts = Path(rel).parts
    if len(parts) < 3:
        return "src"
    return "/".join(parts[1:-1])


def git_revision(root):
    try:
        return subprocess.run(["git", "-C", str(root), "rev-parse", "--short", "HEAD"],
                              capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def analyze_repo(root, source, include_external=False, include_untracked=False,
                 keep_symbols=False):
    files = file_list(root, source, include_external, include_untracked)
    totals = {key: 0 for key in COUNT_KEYS}
    totals.update({"files": 0, "lines": 0, "spdx_files": 0})
    by_file = []
    by_subsystem = {}
    public_api = set()
    all_symbols = []
    parse_errors = []
    for rel in files:
        path = root / rel
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as error:
            parse_errors.append("%s: %s" % (rel, error))
            continue
        item = analyze_text(text, rel)
        totals["files"] += 1
        totals["lines"] += item["lines"]
        totals["spdx_files"] += item["markers"]["spdx_files"]
        for key in COUNT_KEYS:
            totals[key] += item["counts"][key]
        subsystem = subsystem_of(rel)
        aggregate = by_subsystem.setdefault(subsystem, {
            "subsystem": subsystem, "files": 0, "lines": 0,
            **{key: 0 for key in COUNT_KEYS},
        })
        aggregate["files"] += 1
        aggregate["lines"] += item["lines"]
        for key in COUNT_KEYS:
            aggregate[key] += item["counts"][key]
        aggregate["functions"] = (aggregate["functions_declared"]
                                  + aggregate["functions_defined"])
        aggregate["types"] = (aggregate["typedefs"] + aggregate["structs"]
                              + aggregate["unions"] + aggregate["classes"]
                              + aggregate["enums"])
        by_file.append({
            "path": rel,
            "language": item["language"],
            "role": item["role"],
            "lines": item["lines"],
            **item["counts"],
        })
        if item["role"] == "header":
            for symbol in item["symbols"]:
                if symbol["kind"] == "function" and symbol["name"].startswith("gX_") \
                        and not symbol["static"]:
                    public_api.add(symbol["name"])
        if keep_symbols:
            all_symbols.extend(item["symbols"])
        parse_errors.extend(item["errors"])
    totals["functions"] = totals["functions_declared"] + totals["functions_defined"]
    totals["types"] = (totals["typedefs"] + totals["structs"] + totals["unions"]
                       + totals["classes"] + totals["enums"])
    report = {
        "schema_version": SCHEMA_VERSION,
        "tool": "symbol_census",
        "tier": "lexical",
        "revision": git_revision(root),
        "scope": {
            "include": [str(source.relative_to(root)) + "/"],
            "exclude": [] if include_external else list(DEFAULT_EXCLUDES),
            "include_untracked": include_untracked,
            "files": totals["files"],
        },
        "totals": totals,
        "by_subsystem": sorted(by_subsystem.values(), key=lambda item: item["subsystem"]),
        "by_file": sorted(by_file, key=lambda item: item["path"]),
        "public_api": sorted(public_api),
        "parse_errors": sorted(parse_errors),
        "notes": [
            "Lexical tier counts every preprocessor branch and does not expand macros.",
            "Function/global classification is declarator-shaped, not compiler-grade.",
            "C++ class-member methods are not fully enumerated in this lexical slice.",
        ],
    }
    if keep_symbols:
        report["symbols"] = sorted(all_symbols, key=lambda item: (
            item["file"], item["line"], item["name"], item["kind"]))
    return report


def baseline_from_report(report):
    return {
        "schema_version": SCHEMA_VERSION,
        "tier": "lexical",
        "description": "gX lexical symbol census baseline (GX-I069)",
        "scope": report["scope"],
        "totals": {key: report["totals"][key] for key in (
            "files", "lines", *COUNT_KEYS)},
        "by_subsystem": report.get("by_subsystem", []),
        "public_api": report["public_api"],
    }


def compare_baseline(report, baseline):
    findings = []
    if baseline.get("schema_version") != SCHEMA_VERSION:
        findings.append("baseline schema_version mismatch")
    removed = sorted(set(baseline.get("public_api", [])) - set(report["public_api"]))
    if removed:
        findings.append("public API symbols removed: " + ", ".join(removed))
    return findings


def render_json(report):
    return json.dumps(report, indent=2, sort_keys=True) + "\n"


def _table(rows, columns):
    lines = ["| " + " | ".join(columns) + " |",
             "|" + "|".join("---" for _ in columns) + "|"]
    for row in rows:
        lines.append("| " + " | ".join(str(row.get(column, "")) for column in columns) + " |")
    return lines


def render_markdown(report):
    totals = report["totals"]
    lines = [
        "# Codebase symbol census",
        "",
        "Tier: `%s`  " % report["tier"],
        "Revision: `%s`  " % report["revision"],
        "Scope: `%s` (%s files)" % (
            ", ".join(report["scope"]["include"]), report["scope"]["files"]),
        "",
        "## Totals",
        "",
        "| Category | Count |",
        "|---|---:|",
        "| Files | %d |" % totals["files"],
        "| Lines | %d |" % totals["lines"],
        "| Enums / enumerators | %d / %d |" % (totals["enums"], totals["enumerators"]),
        "| Macros (object / function / guard) | %d / %d / %d |" % (
            totals["macros_object"], totals["macros_function"], totals["include_guards"]),
        "| Functions (declared / defined) | %d / %d |" % (
            totals["functions_declared"], totals["functions_defined"]),
        "| Functions (static / inline) | %d / %d |" % (
            totals["functions_static"], totals["functions_inline"]),
        "| Types (typedef / struct / union / class) | %d / %d / %d / %d |" % (
            totals["typedefs"], totals["structs"], totals["unions"], totals["classes"]),
        "| Variables (global / static / extern) | %d / %d / %d |" % (
            totals["globals"], totals["globals_static"], totals["extern_decls"]),
        "| Markers (AI / opencode) | %d / %d |" % (
            totals["ai_markers"], totals["opencode_markers"]),
        "| Public API candidates | %d |" % len(report["public_api"]),
        "",
        "## By subsystem",
        "",
    ]
    lines.extend(_table(report["by_subsystem"], [
        "subsystem", "files", "lines", "functions", "types",
        "globals", "globals_static", "ai_markers",
    ]))
    lines.extend([
        "",
        "## Top files by function count",
        "",
    ])
    top = sorted(report["by_file"], key=lambda item: (
        -(item["functions_declared"] + item["functions_defined"]), item["path"]))[:15]
    lines.extend(_table(top, [
        "path", "language", "functions_declared", "functions_defined",
        "globals", "globals_static", "ai_markers",
    ]))
    if report.get("diff"):
        diff = report["diff"]
        lines.extend([
            "",
            "## Diff against `%s`" % diff["base"],
            "",
            "Changed files: %d, added symbols: %d, removed symbols: %d" % (
                len(diff["files"]), len(diff["added"]), len(diff["removed"])),
        ])
        if diff["added"]:
            lines.append("")
            lines.append("Added:")
            lines.extend("- `%s` (%s, `%s`)" % (
                item["name"], item["kind"], item["file"]) for item in diff["added"])
        if diff["removed"]:
            lines.append("")
            lines.append("Removed:")
            lines.extend("- `%s` (%s, `%s`)" % (
                item["name"], item["kind"], item["file"]) for item in diff["removed"])
    if report["parse_errors"]:
        lines.extend(["", "## Parse errors", ""])
        lines.extend("- `%s`" % error for error in report["parse_errors"])
    lines.extend(["", "## Notes", ""])
    lines.extend("- %s" % note for note in report["notes"])
    return "\n".join(lines) + "\n"


def diff_report(root, source, base, include_external=False):
    try:
        changed = subprocess.run(
            ["git", "-C", str(root), "diff", "--name-only", "--diff-filter=ACMR",
             base, "--", str(source.relative_to(root))],
            capture_output=True, text=True, check=True).stdout.splitlines()
    except (OSError, subprocess.CalledProcessError) as error:
        raise RuntimeError("git diff against %s failed: %s" % (base, error))
    added = []
    removed = []
    files = []
    for rel in sorted(changed):
        if not rel.endswith(SOURCE_SUFFIXES):
            continue
        if not include_external and rel.startswith(DEFAULT_EXCLUDES):
            continue
        files.append(rel)
        current_path = root / rel
        current_text = current_path.read_text(encoding="utf-8", errors="replace") \
            if current_path.is_file() else ""
        try:
            base_text = subprocess.run(
                ["git", "-C", str(root), "show", "%s:%s" % (base, rel)],
                capture_output=True, text=True, check=True).stdout
        except subprocess.CalledProcessError:
            base_text = ""
        current = analyze_text(current_text, rel)["symbols"]
        previous = analyze_text(base_text, rel)["symbols"]
        current_keys = {(item["name"], item["kind"]) for item in current}
        previous_keys = {(item["name"], item["kind"]) for item in previous}
        seen_added = set()
        seen_removed = set()
        for item in current:
            key = (item["name"], item["kind"], item["file"])
            if (item["name"], item["kind"]) not in previous_keys and key not in seen_added:
                seen_added.add(key)
                added.append(item)
        for item in previous:
            key = (item["name"], item["kind"], item["file"])
            if (item["name"], item["kind"]) not in current_keys and key not in seen_removed:
                seen_removed.add(key)
                removed.append(item)
    return {
        "base": base,
        "files": files,
        "added": sorted(added, key=lambda item: (item["file"], item["name"], item["kind"])),
        "removed": sorted(removed, key=lambda item: (item["file"], item["name"], item["kind"])),
    }


def check_report(report, baseline=None):
    errors = list(report["parse_errors"])
    if baseline is not None:
        errors.extend(compare_baseline(report, baseline))
    if report["totals"]["files"] <= 0:
        errors.append("no source files matched the census scope")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--include-external", action="store_true")
    parser.add_argument("--include-untracked", action="store_true")
    parser.add_argument("--format", choices=("json", "markdown", "both"),
                        default="markdown")
    parser.add_argument("--out-dir", type=Path)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--update-baseline", type=Path)
    parser.add_argument("--diff", metavar="BASE")
    parser.add_argument("--symbols", action="store_true")
    args = parser.parse_args()

    root = args.root.resolve()
    source = (args.source or (root / "src")).resolve()
    try:
        if args.update_baseline:
            report = analyze_repo(root, source, args.include_external,
                                  args.include_untracked)
            baseline = baseline_from_report(report)
            args.update_baseline.parent.mkdir(parents=True, exist_ok=True)
            args.update_baseline.write_text(render_json(baseline), encoding="utf-8")
            print("SYMBOL_CENSUS: baseline updated (%d files, %d functions)" % (
                report["totals"]["files"], report["totals"]["functions"]))
            return 0
        report = analyze_repo(root, source, args.include_external,
                              args.include_untracked, keep_symbols=args.symbols)
        if args.diff:
            report["diff"] = diff_report(root, source, args.diff,
                                         args.include_external)
        baseline = None
        if args.baseline and args.baseline.is_file():
            baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
        if args.check:
            errors = check_report(report, baseline)
            if errors:
                for error in errors:
                    print("SYMBOL_CENSUS: FAIL — %s" % error, file=sys.stderr)
                return 1
        if args.out_dir:
            args.out_dir.mkdir(parents=True, exist_ok=True)
            if args.format in ("json", "both"):
                (args.out_dir / "symbols.json").write_text(
                    render_json(report), encoding="utf-8")
            if args.format in ("markdown", "both"):
                (args.out_dir / "symbols.md").write_text(
                    render_markdown(report), encoding="utf-8")
        if args.format in ("markdown", "both"):
            print(render_markdown(report), end="")
        else:
            print(render_json(report), end="")
    except (OSError, ValueError, RuntimeError) as error:
        print("SYMBOL_CENSUS: FAIL — %s" % error, file=sys.stderr)
        return 1
    totals = report["totals"]
    print("SYMBOL_CENSUS: %d files, %d functions (%d defined), %d types, "
          "%d macros, %d globals (%d static), %d public API" % (
              totals["files"], totals["functions"], totals["functions_defined"],
              totals["types"], totals["macros_object"] + totals["macros_function"],
              totals["globals"], totals["globals_static"], len(report["public_api"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
