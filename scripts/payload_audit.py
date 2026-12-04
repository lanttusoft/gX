#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: report exact lean-gate sections and approximate live-symbol source contributions.
import argparse
from collections import defaultdict
from dataclasses import dataclass
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]


#ai: keep parsed nm records explicit so exact and approximate accounting stay distinguishable.
@dataclass(frozen=True)
class Symbol:
    name: str
    kind: str
    address: int
    size: int


#ai: parse the GNU size sysv report used by lean_gate.sh.
def parse_size_sysv(text):
    sections = {}
    for line in text.splitlines():
        fields = line.split()
        if len(fields) < 2 or not fields[0].startswith('.'):
            continue
        try:
            sections[fields[0]] = int(fields[1])
        except ValueError:
            continue
    return sections


#ai: compute the exact payload using the same .text + .rodata + .data contract as the gate.
def payload_metrics(sections, binary_bytes):
    text = sections.get('.text', 0)
    rodata = sections.get('.rodata', 0)
    data = sections.get('.data', 0)
    extra = {name: value for name, value in sections.items()
             if name.startswith(('.data.', '.got'))}
    return {
        'text_bytes': text,
        'rodata_bytes': rodata,
        'data_bytes': data,
        'payload_bytes': text + rodata + data,
        'bss_bytes': sections.get('.bss', 0),
        'binary_bytes': binary_bytes,
        'extra_initialized_sections': extra,
    }


#ai: parse the stable GNU nm POSIX format without demangling symbol names.
def parse_nm_posix(text):
    symbols = []
    for line in text.splitlines():
        fields = line.split()
        if len(fields) < 4:
            continue
        name, kind, address, size = fields[:4]
        try:
            symbols.append(Symbol(name, kind, int(address, 16), int(size, 16)))
        except ValueError:
            continue
    return symbols


#ai: parse objdump -h section file offsets/sizes for semantic rodata slices.
def parse_objdump_sections(text):
    sections = {}
    for line in text.splitlines():
        fields = line.split()
        if len(fields) < 6 or not fields[0].isdigit():
            continue
        name = fields[1]
        if not name.startswith('.'):
            continue
        try:
            sections[name] = (int(fields[2], 16), int(fields[5], 16),
                              int(fields[3], 16))
        except ValueError:
            continue
    return sections


#ai: classify printable rodata strings by conservative content heuristics.
def classify_string(value):
    lowered = value.lower()
    if ('#version' in lowered or 'void main' in lowered
            or 'uniform ' in lowered or 'gl_fragcolor' in lowered):
        return 'shader_source'
    if '%' in value:
        return 'format_text'
    if ('/' in value or '\\' in value
            or re.search(r'\.(json|png|jpg|jpeg|glb|gltf|obj|wav|ogg|mp3|as|txt|md)$',
                         lowered)):
        return 'path_text'
    return 'literal_text'


#ai: extract printable strings inside a section; byte counts include the NUL.
def parse_section_strings(text, offset, size):
    strings = []
    end = offset + size
    for line in text.splitlines():
        fields = line.split(None, 1)
        if len(fields) != 2:
            continue
        try:
            address = int(fields[0], 16)
        except ValueError:
            continue
        value = fields[1]
        if address < offset or address + len(value) + 1 > end:
            continue
        strings.append({'address': address, 'value': value,
                        'bytes': len(value) + 1,
                        'class': classify_string(value)})
    return strings


#ai: extract strings from an object's file-backed rodata ranges before the link.
def parse_object_strings(text, ranges):
    strings = []
    seen = set()
    for line in text.splitlines():
        fields = line.split(None, 1)
        if len(fields) != 2:
            continue
        try:
            address = int(fields[0], 16)
        except ValueError:
            continue
        value = fields[1]
        if not any(start <= address
                   and address + len(value) + 1 <= start + size
                   for start, size in ranges):
            continue
        key = (address, value)
        if key in seen:
            continue
        seen.add(key)
        strings.append({'address': address, 'value': value,
                        'bytes': len(value) + 1,
                        'class': classify_string(value)})
    return strings


#ai: read pre-link object strings; final-link symbols cannot attribute pooled literals.
def collect_object_strings(object_root):
    result = {}
    scanned = 0
    for path in sorted(object_root.rglob('*.o')):
        scanned += 1
        sections = parse_objdump_sections(
            run_tool(['objdump', '-h', str(path)]))
        ranges = [(offset, size) for name, (size, offset, _) in sections.items()
                  if name.startswith('.rodata') and size > 0]
        if not ranges:
            continue
        entries = parse_object_strings(
            run_tool(['strings', '-a', '-t', 'x', '-n', '4', str(path)]),
            ranges)
        if not entries:
            continue
        try:
            label = str(path.relative_to(ROOT))
        except ValueError:
            label = str(path)
        result[label] = entries
    return result, scanned


#ai: report pre-link duplicates and candidate final-string ownership; no removal claim.
def object_string_metrics(object_strings, final_strings, top):
    owner_map = defaultdict(lambda: defaultdict(int))
    entries = 0
    total_bytes = 0
    for object_name, strings in object_strings.items():
        for item in strings:
            entries += 1
            total_bytes += item['bytes']
            owner_map[item['value']][object_name] += item['bytes']
    duplicates = []
    for value, owners in owner_map.items():
        if len(owners) < 2:
            continue
        total = sum(owners.values())
        duplicate = total - max(owners.values())
        duplicates.append({
            'value': value[:160],
            'value_length': len(value),
            'truncated': len(value) > 160,
            'class': classify_string(value),
            'object_count': len(owners),
            'total_bytes': total,
            'duplicate_bytes': duplicate,
            'objects': sorted(owners)[:5],
        })
    duplicates.sort(key=lambda item: (-item['duplicate_bytes'],
                                      -item['object_count'], item['value']))
    duplicate_bytes = sum(item['duplicate_bytes'] for item in duplicates)
    ownership = {
        'single_owner': {'strings': 0, 'bytes': 0},
        'multi_owner': {'strings': 0, 'bytes': 0},
        'unattributed': {'strings': 0, 'bytes': 0},
    }
    top_multi = []
    for item in final_strings:
        owners = owner_map.get(item['value'], {})
        if not owners:
            key = 'unattributed'
        elif len(owners) == 1:
            key = 'single_owner'
        else:
            key = 'multi_owner'
            top_multi.append({
                'value': item['value'][:160],
                'value_length': len(item['value']),
                'truncated': len(item['value']) > 160,
                'class': item['class'],
                'bytes': item['bytes'],
                'object_count': len(owners),
                'objects': sorted(owners)[:5],
            })
        ownership[key]['strings'] += 1
        ownership[key]['bytes'] += item['bytes']
    top_multi.sort(key=lambda item: (-item['object_count'],
                                     -item['bytes'], item['value']))
    return {
        'objects_with_strings': len(object_strings),
        'entries': entries,
        'bytes': total_bytes,
        'duplicate_groups': len(duplicates),
        'duplicate_bytes': duplicate_bytes,
        'top_duplicates': duplicates[:top],
        'final_ownership': ownership,
        'top_multi_owner': top_multi[:top],
        'object_count_limit': 5,
        'confidence': 'low (pre-link .rodata strings; linker merge/GC; '
                      'candidate ownership only)',
    }


#ai: name heuristic for numeric-table/constant candidates; report-only.
TABLE_NAME = re.compile(
    r"table|lut|palette|weight|kernel|matrix|curve|coeff|sample|const|array",
    re.IGNORECASE)


def classify_table_symbol(name):
    return bool(TABLE_NAME.search(name))


def table_candidate_symbols(symbols, ranges):
    candidates = []
    for symbol in symbols:
        if symbol.kind not in 'RrDdGgSs' or symbol.size < 64:
            continue
        in_section = False
        for section in ('.rodata', '.data'):
            start, size = ranges.get(section, (0, 0))
            if start <= symbol.address < start + size:
                in_section = True
                break
        if not in_section or not classify_table_symbol(symbol.name):
            continue
        candidates.append(symbol)
    candidates.sort(key=lambda item: item.size, reverse=True)
    return candidates


#ai: sum named rodata/data table candidates without claiming removal.
def numeric_table_candidates(symbols, ranges, top):
    candidates = table_candidate_symbols(symbols, ranges)
    return {
        'candidate_bytes': sum(item.size for item in candidates),
        'candidate_symbols': len(candidates),
        'top': [{'name': item.name, 'bytes': item.size}
                for item in candidates[:top]],
    }


#ai: map table candidates to the unique object symbol origin where possible.
def table_ownership(symbols, ranges, origins, top):
    candidates = table_candidate_symbols(symbols, ranges)
    objects = defaultdict(lambda: {'symbols': 0, 'bytes': 0, 'top': []})
    unmapped = []
    for symbol in candidates:
        path = origins.get(symbol)
        if path is None:
            unmapped.append(symbol)
            continue
        try:
            label = str(path.relative_to(ROOT))
        except ValueError:
            label = str(path)
        entry = objects[label]
        entry['symbols'] += 1
        entry['bytes'] += symbol.size
        entry['top'].append({'name': symbol.name, 'bytes': symbol.size})
    rows = []
    for label, entry in objects.items():
        entry['top'].sort(key=lambda item: (-item['bytes'], item['name']))
        rows.append({'object': label, **entry})
    rows.sort(key=lambda item: (-item['bytes'], item['object']))
    o = {
        'candidate_symbols': len(candidates),
        'candidate_bytes': sum(item.size for item in candidates),
        'mapped_symbols': len(candidates) - len(unmapped),
        'mapped_bytes': sum(item.size for item in candidates
                            if item not in unmapped),
        'unmapped_symbols': len(unmapped),
        'unmapped_bytes': sum(item.size for item in unmapped),
        'objects': rows[:top],
        'confidence': 'low (table name heuristic; unique object symbol match)',
    }
    if unmapped:
        o['unmapped'] = [{'name': item.name, 'bytes': item.size}
                         for item in unmapped[:top]]
    return o


#ai: low-confidence file gap estimate between adjacent file-backed sections.
def payload_padding(section_info, binary_size):
    entries = []
    for name, (size, offset, _) in section_info.items():
        if size <= 0 or name == '.bss':
            continue
        entries.append((offset, size, name))
    entries.sort()
    gap_bytes = 0
    gaps = []
    for (offset, size, name), (next_offset, _, next_name) in zip(
            entries, entries[1:]):
        end = offset + size
        if next_offset > end:
            gap_bytes += next_offset - end
            gaps.append({'after': name, 'before': next_name,
                         'bytes': next_offset - end})
    return {'gap_bytes': gap_bytes, 'gaps': gaps,
            'binary_size': binary_size,
            'confidence': 'low (file gaps can hold headers/metadata)'}


#ai: largest strings and exact duplicate groups; still report-only.
def string_highlights(strings, top):
    ordered = sorted(strings, key=lambda item: (
        -item['bytes'], -len(item['value']), item['value']))
    top_strings = []
    for item in ordered[:top]:
        value = item['value']
        top_strings.append({
            'address': item['address'],
            'bytes': item['bytes'],
            'class': item['class'],
            'value': value[:160],
            'value_length': len(value),
            'truncated': len(value) > 160,
        })
    groups = defaultdict(lambda: {'count': 0, 'bytes': 0})
    for item in strings:
        if len(item['value']) < 8:
            continue
        group = groups[item['value']]
        group['count'] += 1
        group['bytes'] += item['bytes']
    duplicates = []
    for value, group in groups.items():
        if group['count'] < 2:
            continue
        duplicates.append({
            'value': value[:160],
            'value_length': len(value),
            'truncated': len(value) > 160,
            'count': group['count'],
            'total_bytes': group['bytes'],
            'duplicate_bytes': group['bytes'] - (group['bytes'] // group['count']),
        })
    duplicates.sort(key=lambda item: (-item['duplicate_bytes'],
                                      -item['count'], item['value']))
    duplicate_bytes_total = sum(item['duplicate_bytes']
                                for item in duplicates)
    return {
        'top': top_strings,
        'duplicates': duplicates[:top],
        'duplicate_min_chars': 8,
        'duplicates_total': len(duplicates),
        'duplicate_bytes_total': duplicate_bytes_total,
    }


#ai: build semantic estimates without changing the lean payload contract.
def semantic_metrics(binary, sections, symbols, top, object_root, origins=None):
    section_info = parse_objdump_sections(
        run_tool(['objdump', '-h', str(binary)]))
    if '.rodata' not in section_info:
        raise RuntimeError('objdump output is missing .rodata')
    rodata_size, rodata_offset, _ = section_info['.rodata']
    strings = parse_section_strings(
        run_tool(['strings', '-a', '-t', 'x', '-n', '4', str(binary)]),
        rodata_offset, rodata_size)
    classes = defaultdict(lambda: {'bytes': 0, 'count': 0})
    for item in strings:
        entry = classes[item['class']]
        entry['bytes'] += item['bytes']
        entry['count'] += 1
    ranges = {name: (info[2], info[0]) for name, info in section_info.items()}

    def named(kinds, section):
        start, size = ranges.get(section, (0, 0))
        return sum(symbol.size for symbol in symbols
                   if symbol.kind in kinds
                   and start <= symbol.address < start + size)

    text_size = sections.get('.text', 0)
    data_size = sections.get('.data', 0)
    bss_size = sections.get('.bss', 0)
    code_named = named('Tt', '.text')
    rodata_named = named('Rr', '.rodata')
    data_named = named('DdGgSs', '.data')
    bss_named = named('Bb', '.bss')
    string_bytes = sum(item['bytes'] for item in strings)
    highlights = string_highlights(strings, top)
    tables = numeric_table_candidates(symbols, ranges, top)
    tables['ownership'] = table_ownership(symbols, ranges, origins or {}, top)
    padding = payload_padding(section_info, binary.stat().st_size)
    object_strings, objects_scanned = collect_object_strings(object_root)
    object_metrics = object_string_metrics(object_strings, strings, top)
    object_metrics['objects_scanned'] = objects_scanned
    return {
        'sections': {
            'text': text_size,
            'rodata': sections.get('.rodata', 0),
            'data': data_size,
            'bss': bss_size,
        },
        'named_symbols': {
            'code': code_named,
            'code_unnamed': max(0, text_size - code_named),
            'rodata': rodata_named,
            'rodata_unnamed': max(0, sections.get('.rodata', 0) - rodata_named),
            'data': data_named,
            'data_unnamed': max(0, data_size - data_named),
            'bss': bss_named,
            'bss_unnamed': max(0, bss_size - bss_named),
        },
        'strings': {
            'section': '.rodata',
            'count': len(strings),
            'bytes': string_bytes,
            'rodata_other': max(0, sections.get('.rodata', 0) - string_bytes),
            'classes': {name: dict(value) for name, value in classes.items()},
            'top': highlights['top'],
            'duplicates': highlights['duplicates'],
            'duplicates_total': highlights['duplicates_total'],
            'duplicate_bytes_total': highlights['duplicate_bytes_total'],
            'duplicate_min_chars': highlights['duplicate_min_chars'],
        },
        'object_strings': object_metrics,
        'tables': tables,
        'padding': padding,
        'confidence': {
            'sections': 'exact',
            'tables': 'low (name heuristic; >=64 B named rodata/data)',
            'named_symbols': 'medium (nm sizes; aliases/GC/overlap possible)',
            'strings': 'low (printable runs >= 4 bytes; NUL included)',
        },
    }


#ai: run binutils commands with actionable errors instead of silently omitting attribution.
def run_tool(command):
    result = subprocess.run(command, text=True, capture_output=True)
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(f'{command[0]} failed: {detail}')
    return result.stdout


#ai: map live binary symbols to a unique object definition where possible.
def symbol_origins(binary_symbols, object_root):
    objects = sorted(object_root.rglob('*.o'))
    if not objects:
        return {}, 0
    wanted = {(symbol.name, symbol.kind, symbol.size) for symbol in binary_symbols}
    candidates = defaultdict(set)
    for start in range(0, len(objects), 64):
        batch = objects[start:start + 64]
        output = run_tool(['nm', '-A', '--format=posix', '-S', '--defined-only',
                           *map(str, batch)])
        for line in output.splitlines():
            object_name, separator, record = line.partition(': ')
            if not separator:
                continue
            fields = record.split()
            if len(fields) < 4:
                continue
            name, kind, address, size = fields[:4]
            try:
                key = (name, kind, int(size, 16))
            except ValueError:
                continue
            if key in wanted:
                candidates[key].add(Path(object_name))
    origins = {}
    ambiguous = 0
    for symbol in binary_symbols:
        matches = candidates.get((symbol.name, symbol.kind, symbol.size), set())
        if len(matches) == 1:
            origins[symbol] = next(iter(matches))
        elif len(matches) > 1:
            ambiguous += 1
    return origins, ambiguous


#ai: summarize symbol-size estimates by the object that supplied each live symbol.
def object_estimates(binary_symbols, origins, root):
    totals = defaultdict(lambda: {'text_bytes': 0, 'rodata_bytes': 0,
                                  'data_bytes': 0, 'symbols': 0})
    seen = set()
    for symbol, path in origins.items():
        location = (symbol.address, symbol.size, symbol.kind)
        if location in seen:
            continue
        seen.add(location)
        try:
            label = str(path.relative_to(root))
        except ValueError:
            label = str(path)
        total = totals[label]
        total['symbols'] += 1
        if symbol.kind in 'Tt':
            total['text_bytes'] += symbol.size
        elif symbol.kind in 'Rr':
            total['rodata_bytes'] += symbol.size
        elif symbol.kind in 'DdGgSs':
            total['data_bytes'] += symbol.size
    rows = []
    for path, values in totals.items():
        total_bytes = sum(values[key] for key in
                          ('text_bytes', 'rodata_bytes', 'data_bytes'))
        rows.append({'object': path, 'named_symbol_bytes': total_bytes, **values})
    return sorted(rows, key=lambda row: row['named_symbol_bytes'], reverse=True)


#ai: build the full payload report and keep linker section accounting separate from nm estimates.
def audit(binary, object_root, top, semantic=False):
    size_output = run_tool(['size', '--format=sysv', str(binary)])
    sections = parse_size_sysv(size_output)
    if not all(section in sections for section in ('.text', '.rodata', '.data')):
        raise RuntimeError('size output is missing a lean-gate payload section')
    binary_symbols = [symbol for symbol in parse_nm_posix(
        run_tool(['nm', '--format=posix', '-S', '--defined-only', str(binary)]))
        if symbol.size > 0]
    origins, ambiguous = symbol_origins(binary_symbols, object_root)
    text_symbols = sorted((symbol for symbol in binary_symbols if symbol.kind in 'Tt'),
                          key=lambda symbol: symbol.size, reverse=True)
    rows = object_estimates(binary_symbols, origins, ROOT)
    metrics = payload_metrics(sections, binary.stat().st_size)
    if semantic:
        metrics['semantic'] = semantic_metrics(
            binary, sections, binary_symbols, top, object_root, origins)
    metrics.update({
        'top_text_symbols': [
            {'name': symbol.name, 'bytes': symbol.size,
             'object': str(origins[symbol].relative_to(ROOT))
             if symbol in origins and origins[symbol].is_relative_to(ROOT) else None}
            for symbol in text_symbols[:top]],
        'top_objects_by_named_symbol_bytes': rows[:top],
        'live_named_symbols': len(binary_symbols),
        'attributed_symbols': len(origins),
        'ambiguous_symbols': ambiguous,
    })
    return metrics


#ai: print exact gate metrics and label source-level symbol sums as estimates.
def print_semantic(report):
    semantic = report.get('semantic')
    if not semantic:
        return
    named = semantic['named_symbols']
    strings = semantic['strings']
    print('\nPAYLOAD_SEMANTIC: report-only classes (no removal claim)')
    print(f"  code named={named['code']:,} unnamed={named['code_unnamed']:,}")
    print(f"  rodata named={named['rodata']:,} "
          f"unnamed={named['rodata_unnamed']:,}")
    print(f"  data named={named['data']:,} unnamed={named['data_unnamed']:,}")
    print(f"  bss named={named['bss']:,} unnamed={named['bss_unnamed']:,}")
    print(f"  strings count={strings['count']:,} bytes={strings['bytes']:,} "
          f"rodata_other={strings['rodata_other']:,}")
    for name, values in sorted(strings['classes'].items()):
        print(f"    {name:14} count={values['count']:,} "
              f"bytes={values['bytes']:,}")
    tables = semantic['tables']
    print(f"  table candidates: {tables['candidate_symbols']} symbols, "
          f"{tables['candidate_bytes']:,} bytes")
    for item in tables['top']:
        print(f"    {item['bytes']:>8,}  {item['name']}")
    ownership = tables.get('ownership')
    if ownership:
        print(f"  table ownership: mapped={ownership['mapped_bytes']:,} B "
              f"({ownership['mapped_symbols']:,} symbols), "
              f"unmapped={ownership['unmapped_bytes']:,} B "
              f"({ownership['unmapped_symbols']:,} symbols)")
        for item in ownership['objects'][:5]:
            print(f"    {item['bytes']:>8,} B  {item['object']} "
                  f"({item['symbols']} symbols)")
    padding = semantic['padding']
    print(f"  file section gaps: {padding['gap_bytes']:,} bytes "
          f"(low confidence)")
    for name, confidence in semantic['confidence'].items():
        print(f"  confidence {name}: {confidence}")
    print('  largest strings:')
    for item in strings['top']:
        value = item['value'].replace('\\n', '\\n')
        print(f"    {item['bytes']:>7,} {item['class']:14} {value}")
    print(f"  duplicate groups (>= {strings['duplicate_min_chars']} chars): "
          f"{strings['duplicates_total']:,}, "
          f"{strings['duplicate_bytes_total']:,} duplicate bytes; "
          "largest groups:")
    for item in strings['duplicates']:
        value = item['value'].replace('\\n', '\\n')
        print(f"    {item['duplicate_bytes']:>7,} dup-bytes "
              f"count={item['count']:,} bytes={item['total_bytes']:,} {value}")
    object_strings = semantic.get('object_strings')
    if object_strings:
        ownership = object_strings['final_ownership']
        print(f"  object strings: {object_strings['objects_with_strings']}/"
              f"{object_strings['objects_scanned']} objects, "
              f"{object_strings['entries']:,} entries, "
              f"{object_strings['bytes']:,} bytes")
        print(f"    pre-link cross-object duplicates: "
              f"{object_strings['duplicate_groups']:,} groups, "
              f"{object_strings['duplicate_bytes']:,} duplicate bytes")
        for item in object_strings['top_duplicates'][:5]:
            value = item['value'].replace('\\n', '\\n')
            print(f"      {item['duplicate_bytes']:>7,} dup-bytes "
                  f"objects={item['object_count']:,} {value}")
        print(f"    final ownership candidates: "
              f"single={ownership['single_owner']['strings']:,}/"
              f"{ownership['single_owner']['bytes']:,}B, "
              f"multi={ownership['multi_owner']['strings']:,}/"
              f"{ownership['multi_owner']['bytes']:,}B, "
              f"unattributed={ownership['unattributed']['strings']:,}/"
              f"{ownership['unattributed']['bytes']:,}B")
        for item in object_strings['top_multi_owner'][:5]:
            value = item['value'].replace('\\n', '\\n')
            print(f"      {item['bytes']:>7,} bytes objects={item['object_count']:,} "
                  f"{value}")


def print_report(report, baseline_path, budget_path, top):
    print('PAYLOAD_AUDIT: exact linked sections (same definition as lean_gate.sh)')
    print(f"  text    {report['text_bytes']:>10,} bytes")
    print(f"  rodata  {report['rodata_bytes']:>10,} bytes")
    print(f"  data    {report['data_bytes']:>10,} bytes")
    print(f"  payload {report['payload_bytes']:>10,} bytes")
    print(f"  bss     {report['bss_bytes']:>10,} bytes (separate cap)")
    print(f"  file    {report['binary_bytes']:>10,} bytes")
    if baseline_path.exists() and budget_path.exists():
        baseline = json.loads(baseline_path.read_text())
        budget = json.loads(budget_path.read_text())
        image_cap = int(budget['image_max_bytes'])
        bss_cap = int(budget['bss_max_bytes'])
        image_delta = report['payload_bytes'] - int(baseline['image_bytes'])
        print(f"  baseline {baseline['image_bytes']:,} bytes; delta {image_delta:+,}; "
              f"cap {image_cap:,}; headroom {image_cap-report['payload_bytes']:+,}")
        print(f"  bss cap {bss_cap:,}; headroom {bss_cap-report['bss_bytes']:+,}")
    if report['extra_initialized_sections']:
        extra = ', '.join(f'{name}={size:,}' for name, size in
                          sorted(report['extra_initialized_sections'].items()))
        print(f'  initialized sections outside lean payload sum: {extra}')
    print(f'\nLargest {top} live text symbols:')
    for symbol in report['top_text_symbols']:
        origin = symbol['object'] or '[object not uniquely mapped]'
        print(f"  {symbol['bytes']:>8,}  {symbol['name']}  [{origin}]")
    print(f'\nLargest {top} source objects by mapped named-symbol estimate:')
    for row in report['top_objects_by_named_symbol_bytes']:
        print(f"  {row['named_symbol_bytes']:>8,}  {row['object']} "
              f"(text {row['text_bytes']:,}, rodata {row['rodata_bytes']:,}, "
              f"data {row['data_bytes']:,}; {row['symbols']} symbols)")
    print(f"\nMapped {report['attributed_symbols']:,}/{report['live_named_symbols']:,} "
          f"live named symbols; {report['ambiguous_symbols']:,} ambiguous.")
    print('Object totals are symbol-size estimates, not exact section attribution; '
          'unnamed sections, aliases, and linker GC prevent exact source sums.')


#ai: expose the audit as an optional script and JSON report without modifying build configuration.
def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binary', type=Path, default=ROOT/'build/release/gX_build')
    parser.add_argument('--object-root', type=Path)
    parser.add_argument('--top', type=int, default=20)
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--semantic', action='store_true')
    args = parser.parse_args(argv)
    binary = args.binary.resolve()
    object_root = (args.object_root or binary.parent).resolve()
    if args.top < 1:
        parser.error('--top must be at least 1')
    if not binary.is_file():
        parser.error(f'binary does not exist: {binary}')
    if not shutil.which('size') or not shutil.which('nm'):
        parser.error('GNU binutils (size and nm) are required')
    if args.semantic and (not shutil.which('objdump') or not shutil.which('strings')):
        parser.error('objdump and strings are required for --semantic')
    try:
        report = audit(binary, object_root, args.top, args.semantic)
    except (OSError, RuntimeError) as error:
        print(f'PAYLOAD_AUDIT: {error}', file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print_report(report, ROOT/'.lean_baseline', ROOT/'.lean_budget.json', args.top)
        print_semantic(report)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
