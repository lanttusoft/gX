#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: authored refraction persistence/native checkbox/live state controls; no asset import.
import argparse
import copy
import json
from pathlib import Path
import re

import numpy as np

import audit_common as audit
from water_ripple_check import compile_run
from water_refraction_check import capture, scene


#ai: the exact Hi-Z chain can move pixels by one 8-bit level between two
#    otherwise identical capture histories; GX-I364 measured 83/786k after
#    water SSR misses became transparent (still one 8-bit level).
MAX_LIVE_DELTA = 1.0
MAX_LIVE_CHANGED = 128


#ai: reuse the native widget compiler while executing the actual checkbox and launch-override disable block.
def widget(out):
    source = (audit.ROOT / 'src/tools/gfx/water_panel.cpp').read_text()
    statement = re.search(r'gX_I1 sceneRefraction =.*?ImGui::EndDisabled\(\);', source, re.S).group()
    harness = r'''
//ai: extracted editor control, actual ImGui mouse events and override refusal.
#include "imgui.h"
#include <cassert>
#include <cstdlib>
typedef bool gX_I1;
struct Gfx {struct {bool sceneRefractionEnabled=false;bool automaticRipples=true;} water;} Data;
Gfx *gfx=&Data;
ImVec2 Point;
void frame() {
    ImGui::NewFrame();
    ImGui::SetNextWindowPos(ImVec2(0,0));
    ImGui::SetNextWindowSize(ImVec2(600,200));
    ImGui::Begin("Water refraction widget");
'''+statement+r'''
    Point=ImGui::GetItemRectMin();Point.x+=8;Point.y+=8;
    ImGui::End();ImGui::Render();
}
void click() {
    ImGuiIO &io=ImGui::GetIO();
    io.AddMousePosEvent(Point.x,Point.y);frame();
    io.AddMouseButtonEvent(0,true);frame();
    io.AddMouseButtonEvent(0,false);frame();
}
int main() {
    unsetenv("GX_WATER_REFRACTION");
    ImGui::CreateContext();ImGuiIO &io=ImGui::GetIO();
    io.IniFilename=nullptr;io.LogFilename=nullptr;
    io.DisplaySize=ImVec2(800,600);io.DeltaTime=1.0f/60;
    unsigned char *pixels;int width,height;
    io.Fonts->GetTexDataAsRGBA32(&pixels,&width,&height);
    frame();frame();click();assert(Data.water.sceneRefractionEnabled);
    click();assert(!Data.water.sceneRefractionEnabled);
    setenv("GX_WATER_REFRACTION","1",1);frame();click();
    assert(!Data.water.sceneRefractionEnabled && Data.water.automaticRipples);
    ImGui::DestroyContext();
}
'''
    compile_run(out, 'refraction_widget', harness, cpp=True)


def persistence(out, binary):
    base = scene()
    base['water']['sceneRefractionEnabled'] = True
    disabled = copy.deepcopy(base)
    disabled['water']['sceneRefractionEnabled'] = False
    legacy = copy.deepcopy(base)
    legacy['water'].pop('sceneRefractionEnabled')
    absent = copy.deepcopy(legacy)
    absent.pop('water')
    jobs = [('enabled', base, True), ('disabled', disabled, False),
            ('enabled_again', base, True), ('legacy', legacy, False),
            ('enabled_last', base, True), ('absent_water', absent, False)]
    entries = []
    for name, fixture, _ in jobs:
        source = out / (name + '.json')
        source.write_text(json.dumps(fixture))
        entries.append(str(source) + '\t' + str(out / (name + '_saved.json')))
    manifest = out / 'batch.tsv'
    manifest.write_text('\n'.join(entries) + '\n')
    result = audit.run_scene('--gfx', audit.scene_env({'GX_GFX_PRESET_BATCH': str(manifest)}, clean=True),
        binary=binary, frames=3, fps=None, extra_args=('--gfx-editor',), check=True)
    (out / 'persistence.log').write_text(audit.strip_ansi(result.stdout or ''))
    for name, _, expected in jobs:
        saved = json.loads((out / (name + '_saved.json')).read_text())
        if saved['water']['sceneRefractionEnabled'] is not expected:
            raise RuntimeError('Refraction persistence/legacy default failed: ' + name)
        for key in saved['water']:
            if key.startswith('refraction'):
                raise RuntimeError('Transient capture state leaked into water preset: ' + key)


#ai: execute the actual shader selection block with ownership witnesses for unsupported transmission.
def live(out, binary):
    base = scene()
    base['water']['sceneRefractionEnabled'] = False
    #ai: G08 — use the procedural-sky LUT for a deterministic, bright water
    #    environment. The previous fixture's unrendered cube made the
    #    normal/reflection response accidental; the LUT keeps the refraction
    #    state comparison exact and still gives the authored effect contrast.
    base['state']['ENABLE_PROCEDURAL_SKY'] = True
    base['state']['ENABLE_SSR'] = True
    #ai: the dock viewport includes a narrow right-edge editor indicator
    #    (dirty/scroll state) that is not rendered scene content. Keep the
    #    scene comparison exact and exclude that UI strip.
    def reference_delta(first, second):
        width = min(first.shape[1], second.shape[1]) - 24
        difference = np.abs(first[:, :width] - second[:, :width])
        return (float(difference.max()),
                int((difference.max(axis=2) > 0).sum()),
                float(difference.mean()))
    off, _ = capture(out, 'authored_off', base, binary, {})
    enabled = copy.deepcopy(base)
    enabled['water']['sceneRefractionEnabled'] = True
    on, _ = capture(out, 'authored_on', enabled, binary, {})
    _, authored_changed, _ = reference_delta(on, off)
    if authored_changed < 30:
        raise RuntimeError('Authored refraction did not change the owned fixture')
    allowed_live_changed = min(MAX_LIVE_CHANGED, max(1, authored_changed // 2))
    metrics = {'authored_changed_pixels': authored_changed}
    for mode, expected, opposite in [('on', on, off), ('off', off, on),
                                     ('cycle', on, off)]:
        image, log = capture(out, 'live_' + mode, base, binary,
                             {'GX_WATER_REFRACTION_TEST_TOGGLE': mode})
        rows = re.findall(r'WATER_REFRACTION_TOGGLE: frame=(\d+) authored=(\d+) valid=(\d+) shader=(\d+)', log)
        if not rows or len({row[3] for row in rows}) != 1:
            raise RuntimeError('Live transition missing or shader program changed')
        states = {int(frame): (int(authored), int(valid)) for frame, authored, valid, _ in rows}
        for frame, (authored, valid) in states.items():
            wanted = frame >= 12 and (mode == 'on' or frame < 20 or (mode == 'cycle' and frame >= 24))
            if authored != int(wanted) or valid != int(wanted):
                raise RuntimeError('Wrong live capture validity at frame ' + str(frame))
        if not {12, 20, 24}.issubset(states):
            raise RuntimeError('Live transition frame witnesses missing')
        delta, changed, distance = reference_delta(image, expected)
        _, _, opposite_distance = reference_delta(image, opposite)
        metrics[mode + '_reference_max_delta'] = delta
        metrics[mode + '_reference_changed_pixels'] = changed
        metrics[mode + '_reference_mean_delta'] = distance
        metrics[mode + '_opposite_mean_delta'] = opposite_distance
        #ai: preserve the authored-state comparison without treating a
        #    one-level corrected-Hi-Z quantization shift as a state change;
        #    the live image must remain closer to its intended arm than the
        #    opposite arm on the same owned crop.
        if (delta > MAX_LIVE_DELTA or changed > allowed_live_changed
                or distance >= opposite_distance):
            raise RuntimeError(
                'Live state differs from fresh authored-state reference '
                f'(max={delta} changed={changed}/'
                f'{allowed_live_changed} distance={distance:.6f}/'
                f'{opposite_distance:.6f})')
    override, _ = capture(out, 'launch_override_off', enabled, binary,
                          {'GX_WATER_REFRACTION': '0'})
    override_delta, override_changed, _ = reference_delta(override, off)
    if override_delta != 0 or override_changed != 0:
        raise RuntimeError('Explicit launch override did not force legacy fallback')
    return metrics


def checks(out, binary):
    out.mkdir(parents=True, exist_ok=False)
    widget(out)
    persistence(out, binary)
    metrics = live(out, binary)
    (out / 'metrics.json').write_text(json.dumps(metrics, indent=2) + '\n')
    print('WATER_REFRACTION_EDITOR_CHECK: PASS native widget, persistence and live capture freshness')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--binary', type=Path, default=audit.ROOT / 'build/gX_build')
    parser.add_argument('--out', type=Path, default=Path('/tmp/opencode/water_refraction_editor_check'))
    args = parser.parse_args()
    with audit.settings_preserved():
        checks(args.out.resolve(), args.binary.resolve())
