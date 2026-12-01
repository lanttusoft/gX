#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: lock payload-audit parsing to GNU binutils output shapes without requiring a build.
import unittest

from payload_audit import (classify_string, parse_nm_posix,
                           parse_objdump_sections, parse_section_strings,
                           parse_size_sysv, payload_metrics, string_highlights)


#ai: verify exact sections are independent of non-gated relocation sections.
class PayloadAuditTests(unittest.TestCase):
    def test_size_sysv_sections_and_lean_payload(self):
        sections = parse_size_sysv('''
binary :
section size addr
.text 100 0
.rodata 20 100
.data 10 120
.data.rel.ro 5 130
.got 7 135
.bss 30 200
Total 172
''')
        report = payload_metrics(sections, 900)
        self.assertEqual(report['payload_bytes'], 130)
        self.assertEqual(report['bss_bytes'], 30)
        self.assertEqual(report['binary_bytes'], 900)
        self.assertEqual(report['extra_initialized_sections'],
                         {'.data.rel.ro': 5, '.got': 7})

    def test_objdump_sections_and_string_slice(self):
        sections = parse_objdump_sections("""
  5 .rodata 00000020 0000000000002000 0000000000002000 00001000 2**3
  6 .data   00000008 0000000000003000 0000000000003000 00002000 2**3
""")
        self.assertEqual(sections['.rodata'], (0x20, 0x1000, 0x2000))
        strings = parse_section_strings("""
1000 hello
1006 resources/model/x.glb
1050 outside
""", 0x1000, 0x20)
        self.assertEqual([item['class'] for item in strings],
                         ['literal_text', 'path_text'])
        self.assertEqual([item['bytes'] for item in strings], [6, 22])

    def test_string_classes(self):
        self.assertEqual(
            classify_string('#version 330\nvoid main'), 'shader_source')
        self.assertEqual(classify_string('value=%d'), 'format_text')
        self.assertEqual(
            classify_string('resources/model/x.glb'), 'path_text')
        self.assertEqual(classify_string('plain label'), 'literal_text')

    def test_string_highlights(self):
        strings = [
            {'address': 1, 'bytes': 6, 'class': 'literal_text',
             'value': 'hello'},
            {'address': 2, 'bytes': 20, 'class': 'path_text',
             'value': 'resources/model/x.glb'},
            {'address': 3, 'bytes': 20, 'class': 'path_text',
             'value': 'resources/model/x.glb'},
        ]
        highlights = string_highlights(strings, 2)
        self.assertEqual(highlights['top'][0]['bytes'], 20)
        self.assertEqual(highlights['duplicates'][0]['count'], 2)
        self.assertEqual(highlights['duplicates'][0]['duplicate_bytes'], 20)
        self.assertEqual(highlights['duplicate_bytes_total'], 20)

    def test_nm_posix_symbols(self):
        symbols = parse_nm_posix('''
function T 1000 2a
local_function t 102a 10
object D 2000 8
undefined U 0 0
''')
        self.assertEqual([(s.name, s.kind, s.address, s.size) for s in symbols], [
            ('function', 'T', 0x1000, 0x2a),
            ('local_function', 't', 0x102a, 0x10),
            ('object', 'D', 0x2000, 0x8),
            ('undefined', 'U', 0, 0),
        ])


if __name__ == '__main__':
    unittest.main()
