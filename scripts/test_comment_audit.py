#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I121 comment-audit controls — tag grammar, legacy aliases, scope,
#   Markdown code exclusion, private-material mapping and human-comment
#   filtering. Report-only behavior is part of the test.

import tempfile
import unittest
from pathlib import Path

import comment_audit


class CommentAuditTests(unittest.TestCase):
    def test_c_comments_scope_and_strings(self):
        text = '''/* [gX: sample] */
//[ai: idea=GX-I121, reason="test marker"]
static int f(void) {
    // human rationale that should survive a refactor
    const char *url = "https://example.invalid//not-a-comment";
    return 0;
}
'''
        comments = comment_audit.c_comments(text)
        self.assertEqual(len(comments), 3)
        self.assertEqual(comments[0]["start_line"], 1)
        self.assertEqual(comments[1]["start_line"], 2)
        self.assertEqual(comment_audit.scope_for(comments[1]), "header")
        self.assertEqual(comment_audit.scope_for(comments[2]), "nested")

    def test_tag_grammar_and_legacy(self):
        tag = comment_audit.parse_tag(
            ' [ai: idea=GX-I121, date=2026-11-21, reason="quote, comma"] ')
        self.assertEqual(tag["tag"], "ai")
        self.assertEqual(tag["fields"]["idea"], "GX-I121")
        self.assertEqual(tag["fields"]["reason"], "quote, comma")
        self.assertEqual(tag["issues"], [])
        legacy = comment_audit.parse_tag(" opencode: old marker text ")
        self.assertEqual(legacy["tag"], "ai")
        self.assertTrue(legacy["legacy"])
        self.assertEqual(legacy["fields"]["reason"], "old marker text")
        self.assertIsNone(comment_audit.parse_tag(" [gX: src/audio.c] "))
        self.assertIsNone(comment_audit.parse_tag(" [nb: upstream note] "))
        bad = comment_audit.parse_tag(
            " [ai: unknown=1, date=21-11-2026, reason=unquoted] ")
        self.assertIn("unknown-unknown", bad["issues"])
        self.assertIn("bad-date", bad["issues"])
        self.assertIn("unquoted-reason", bad["issues"])

    def test_markdown_skips_fenced_and_inline_code(self):
        text = '''<!-- [ai: idea=GX-I121] -->
```text
<!-- [ai: example] -->
```
Use `<!-- [ai: inline example] -->` in prose.
'''
        comments = comment_audit.markdown_comments(text)
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0]["start_line"], 1)

    def test_private_material_is_mapped_to_comment(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "sample.frag"
            private_path = "/mnt/" + "Data4/private/asset"
            path.write_text(
                f"// {private_path}\n"
                "void main() { }\n", encoding="utf-8")
            result = comment_audit.audit_file(path)
            self.assertEqual(len(result["private"]), 1)
            self.assertEqual(result["private"][0]["line"], 1)
            self.assertEqual(result["private"][0]["rule"], "private-path")

    def test_human_filter_skips_code_and_separators(self):
        self.assertFalse(comment_audit.is_rationale_comment("-------sync-------"))
        self.assertFalse(comment_audit.is_rationale_comment("vec3 scanline(...);"))
        self.assertFalse(comment_audit.is_rationale_comment("old"))
        self.assertTrue(comment_audit.is_rationale_comment(
            "preserve the last admitted frame until the candidate is valid"))

    def test_audit_file_classifies_and_keeps_private_gate(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "sample.frag"
            path.write_text(
                "//[ai: idea=GX-I121, reason=\"test\"]\n"
                "void main()\n"
                "{\n"
                "    // local rationale kept for review\n"
                "}\n", encoding="utf-8")
            result = comment_audit.audit_file(path)
            self.assertEqual(len(result["comments"]), 2)
            self.assertEqual(result["comments"][0]["tag"]["tag"], "ai")
            self.assertEqual(result["comments"][1]["scope"], "nested")
            self.assertEqual(result["private"], [])
            self.assertEqual(result["malformed"], [])


if __name__ == "__main__":
    unittest.main()
