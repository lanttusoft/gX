#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: asymmetric quadrant/notch GPU evidence for actual postprocess DrawTo routing.
import argparse
import json
import re
from pathlib import Path
import numpy as np
from PIL import Image
import audit_common as audit


CASES = 18
#ai: GX-I230 P2-8 — exact per-case input/output fixture extents.
DEFAULT_INPUT_SIZE = (320, 240)
DEFAULT_OUTPUT_SIZE = (480, 272)
EXPECTED_INPUT_SIZES = {
    4: (319, 239),
    15: (319, 239),
    16: (961, 601),
    17: (641, 481),
}
EXPECTED_OUTPUT_SIZES = {
    7: (320, 240),
    8: (320, 240),
    13: (320, 240),
    16: (961, 601),
    17: (641, 481),
}


def inspect(output):
    rows = []
    for case in range(CASES):
        source = Image.open(output / f'case{case}_input.png').convert('RGB')
        result = Image.open(output / f'case{case}_output.png').convert('RGB')
        expected_input = EXPECTED_INPUT_SIZES.get(case, DEFAULT_INPUT_SIZE)
        expected_output = EXPECTED_OUTPUT_SIZES.get(case, DEFAULT_OUTPUT_SIZE)
        if source.size != expected_input:
            raise RuntimeError(
                f'case{case} input extent {source.size} != {expected_input}')
        if result.size != expected_output:
            raise RuntimeError(
                f'case{case} output extent {result.size} != {expected_output}')
        reference = np.asarray(source.resize(result.size, Image.Resampling.BILINEAR), dtype=np.float32)
        actual = np.asarray(result, dtype=np.float32)
        if case in (4, 5, 17):
            reference = 255 - reference
        if case == 12:
            reference[:, :, 0] *= 128 / 255
        height, width = actual.shape[:2]
        errors = []
        for y in (0.25, 0.75):
            for x in (0.25, 0.75):
                cy, cx = int(y * height), int(x * width)
                radius = 3
                region = (slice(cy - radius, cy + radius),
                          slice(cx - radius, cx + radius))
                errors.append(float(np.abs(actual[region] - reference[region]).max()))
        delta = float(np.abs(actual - reference).mean())
        #ai: constant interiors lie outside the 4x4-tap support; five RGBA8 steps
        # bound four normalized passes plus one bilinear presentation quantization.
        passed = max(errors) <= 5.0 and actual.std() > 20
        if case in (16, 17):
            #ai: GX-I197/P2-8 — a rejected first/second pass presents its
            #    accepted input; the pre-filled destination must not leak.
            passed = passed and delta < 3.0
        elif case not in (3, 7, 14, 15):
            passed = passed and delta < 3.0
        if case in (3, 7, 14, 15):
            passed = passed and delta > 0.1
        rows.append({'case': case, 'corner_max_error': max(errors),
                     'mean_error': delta, 'passed': bool(passed),
                     'input_size': source.size, 'output_size': result.size})
    if [row['case'] for row in rows] != list(range(CASES)):
        raise RuntimeError('PP routing case inventory drifted')
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', '--out', dest='output', type=Path,
                        default=audit.SCRATCH / 'pp_routing_check')
    args = parser.parse_args()
    args.output = args.output.resolve()
    args.output.mkdir(parents=True, exist_ok=True)
    legacy = audit.ROOT / 'screenshot000.png'
    saved = legacy.read_bytes() if legacy.exists() else None
    try:
        with audit.settings_preserved():
            with audit.scratch_run('pp_routing_check', root=args.output) as run:
                env = audit.scene_env({
                    'GX_PP_ROUTING_CHECK': str(run),
                    'GX_PP_VIEW': '1',
                    'GX_FIXED_DT': '0.0166666667',
                }, clean=True)
                result = audit.run_scene(
                    '--gfx', env, width=800, height=600, fps=None,
                    frames=4, timeout=120)
                log = result.stdout or ''
                (run / 'renderer.log').write_text(log)
                if log.count('export=1') != 2 * CASES:
                    raise RuntimeError(
                        'PP routing fixture exports missing; see renderer.log')
                scopes = re.findall(
                    r'PP_ROUTING_SCOPE: case=(\d+) before=(\d+) after=(\d+)',
                    log)
                if (len(scopes) != CASES
                        or sorted(int(case) for case, _b, _a in scopes)
                        != list(range(CASES))
                        or any(before != after for _, before, after in scopes)):
                    raise RuntimeError(
                        'PP routing GL scope/case inventory mismatch; '
                        'see renderer.log')
                targets = re.findall(
                    r'PP_ROUTING_TARGET: stage=(\w+) expected=(\d+) '
                    r'actual=(\d+) size=(\d+)x(\d+) '
                    r'viewport=(\d+),(\d+),(\d+),(\d+)', log)
                if not targets or any(
                        expected != actual or x != '0' or y != '0'
                        or (w, h) != (vw, vh)
                        for _, expected, actual, w, h, x, y, vw, vh in targets):
                    raise RuntimeError(
                        'PP routing actual FBO/viewport mismatch; '
                        'see renderer.log')
                if log.count('PP_DRAW: iteration=0 rejected') != 1:
                    raise RuntimeError(
                        'first-pass pre-draw rejection was not reported')
                if log.count('PP_DRAW: iteration=1 rejected') != 1:
                    raise RuntimeError(
                        'second-pass pre-draw rejection was not reported')
                rows = inspect(run)
                (run / 'metrics.json').write_text(
                    json.dumps(rows, indent=2) + '\n')
                for row in rows:
                    print('PP_ROUTING:', row)
                if not all(row['passed'] for row in rows):
                    raise RuntimeError('postprocess routing regression')
    finally:
        if saved is not None:
            legacy.write_bytes(saved)
        elif legacy.exists():
            legacy.unlink()
    print('PP_ROUTING: PASS — 18-case private-scratch routing: empty/'
          'default/input, half-scale blur, odd inversion, zero tail/all-zero, '
          'feedback, canvas alias, pre-draw first-pass reject and second-pass '
          'reject fallback')


if __name__ == '__main__':
    main()
