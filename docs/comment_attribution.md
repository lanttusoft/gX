<!-- //ai: adopted comment-attribution policy; maintainer review follows docs/ai_policy.md. -->
# Comment attribution

Status: **adopted policy** (2026-11-21). This document defines the optional
comment attribution tag used alongside the AI change markers. It does not
replace Git authorship, `license/provenance.json`, `license/NOTICE.md` or the
human author of record.

## Purpose

The tag records durable context that Git or the code itself does not carry:
which tool drafted a note, which ledger item it belongs to, or why a
non-obvious decision exists. It is not a requirement on every comment and not
a per-line decoration.

## Syntax

| File type | Form |
| --- | --- |
| C / C++ / GLSL | `//[tag: key=value, key=value]` |
| Python / shell / YAML | `#[tag: key=value, key=value]` |
| Markdown / HTML | `<!-- [tag: key=value, key=value] -->` |

The bare form is valid: `//[ai]`, `#[ai]`, `<!-- [ai] -->`.

Legacy forms remain accepted: `//ai:`, `//opencode:`, `#ai:`, `#opencode:`,
`<!-- //ai: -->` and `<!-- //opencode: -->`. New AI markers should use the
bracketed form.

### Tags

| Tag | Meaning |
| --- | --- |
| `ai` | AI-drafted or AI-assisted change; a human author of record still owns review and licensing |
| `opencode` | Legacy alias for an AI marker |
| a project handle | Human-attributed rationale or decision note; use sparingly |

Handles are stable project identifiers, never personal names, email addresses
or private usernames. Third-party code is attributed through
`license/NOTICE.md` and `license/provenance.json`; a comment tag is not a
license.

## Fields

Fields are optional. The bare tag is the default.

| Key | Add when | Notes |
| --- | --- | --- |
| `idea` / `issue` | The change maps to a durable `GX-I###`, audit row or report ID | Preferred over prose |
| `reason` | The code does not make the *why* obvious, or the note records a policy boundary | One short quoted sentence |
| `tool` | AI attribution matters or multiple harnesses are in use | Optional |
| `model` | Exact model identity is useful for reproducibility | Optional; exact ID only |
| `date` | The marker may be copied outside Git history or records a dated decision | Fixed `YYYY-MM-DD`; do not use “current” |
| `at` | Time of day is genuinely part of the evidence | Almost never; fixed ISO timestamp |

Rules:

1. Start with the bare tag.
2. Prefer `idea` over a paragraph when a ledger entry exists.
3. Use `reason` only for the non-obvious *why*, not a description of the code.
4. Do not duplicate Git history: no commit time, changed-line list or author
   name that Git already records.
5. No volatile values: `current_date`, `current_time`, `latest`, `today` and
   similar are invalid.
6. Keep the tag on one line; at most three fields. If it needs more, write a
   ledger or design-document entry and reference it.
7. Quote values that contain spaces or commas; quote `reason` by default.
8. No secrets, private paths, personal data or unrelated private context in
   any field.

Examples:

```c
//[ai: idea=GX-I117, reason="rays take game-space points"]
//[lanttu: idea=GX-I119, reason="preserve authored framing"]
```

```markdown
<!-- [ai: idea=GX-I120, reason="local-only diagnostic report"] -->
```

Avoid:

```c
//[ai: tool=opencode, model=..., date=2026-11-21, time=14:03, author=..., reason="added code"]
```

## Placement

- Put one tag above the affected function, type, file section or logical block.
  It covers that change; do not tag every line or every local comment.
- Do not use a tag to justify a new comment inside a function body. The code
  convention remains “no comments inside function bodies”; legacy exceptions
  stay as they are.
- A local invariant comment inside a body is normally unmarked and covered by
  the enclosing tag. If it is human rationale worth preserving, the comment
  audit reports it; it does not require a tag.
- When the tag would need to explain a large design decision, move the
  explanation to `docs/ideas.md` or the relevant subsystem contract and cite
  the ID.

## Audit rules

`comment_audit` (GX-I121) parses the tag and reports:

- tag, fields, unknown keys, duplicate keys and malformed values;
- legacy aliases;
- scope: `header`, `nested` (brace depth > 0; approximate function body) or
  `inline`;
- attribution: `ai`, handle or `none`;
- private material in any comment, marked or not;
- third-party source/license claims without a matching notice entry.

Only private material is a gate failure in the first slice. Missing tags,
unmarked comments, nested/body comments, malformed tags and third-party claims
are report-only; the marker convention is not a decoration requirement.

Run the report:

```bash
python3 scripts/comment_audit.py resources/shader \
  --json /tmp/opencode/comments.json --human /tmp/opencode/human.txt
python3 scripts/comment_audit.py --all --strict
make comment-audit-check
```

`--all` scans tracked source/Markdown files; the default is
`resources/shader`. `--human` writes the unmarked non-inline rationale list
after filtering separators and commented-out code. The gate runs the unit
controls and a full tracked-file report with `--strict`.

## Relationship to AI policy

`ai` means the change was AI-drafted and still requires human review. It does
not grant authorship, copyright or publication rights. The human author of
record remains responsible for the change, its license and its claims. Asset
provenance and the GPL-3.0-or-later license stance remain governed by
[`ai_policy.md`](ai_policy.md), [`asset_clearance.md`](asset_clearance.md) and
`license/provenance.json`.
