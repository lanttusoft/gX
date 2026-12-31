#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I254 — label glass HDR/blit captures in GX_GATE_PROFILE_JSON.
#ai: GX-I260 — capture frames 13/29 in one HDR launch per moved/fresh variant.
#ai: native routing/feature predicates and HDR moved-vs-fresh full-opacity regressions; no authored asset writes.
from concurrent.futures import ThreadPoolExecutor
import argparse
import copy
import json
from pathlib import Path
import re
import struct
import sys

import numpy as np

import audit_common as audit
from water_ripple_check import compile_run
from water_refraction_check import scene

HDR_FRAMES = (13, 29)
HDR_WIDTH = 800
HDR_HEIGHT = 600
#ai: GX-I349 — bounded nested launch concurrency, matching CapturePool's
#   default worker bound for independent hidden-window probes.
PARALLEL_JOBS = 4
SCENARIO_HOOK_PREFIXES = (
    "GX_BG_", "GX_CUBEMAP_", "GX_DEBUG_", "GX_GLASS_", "GX_HDRDUMP_",
    "GX_LOG_", "GX_PHYSICS_", "GX_SCRIPT_", "GX_SKY_", "GX_SYNTH_",
    "GX_TEXTWRITER_", "GX_THEME_", "GX_WATER_", "GX_WAVETABLE_",
)
SCENARIO_HOOK_KEYS = (
    "GX_GL_MESSAGE_EXPORT", "GX_DUMP_SHADER", "GX_MATH_DUMP",
    "GX_PROFILE_TRACE", "GX_PROFILE_TRACE_EVENTS", "GX_THEME",
    "GX_ASSERT_FATAL", "GX_FORCE_BACKEND_FAIL", "GX_FRAME_WATCHDOG_MS",
    "GX_FRAME_WATCHDOG_ABORT", "GX_HIZ_DUMP", "GX_LABEL_DUMP",
    "GX_PROFILE_DUMP", "GX_RAW_OUTPUT", "GX_GLASS_TEST_MOVE", "GX_GTAO",
)
DEPTH_STAGES = ('beauty_before', 'beauty_after', 'repair_before',
                'repair_after', 'decals_before', 'decals_after')
DEPTH_ARMS = (
    ('blend_off', False, 1.0),
    ('opacity_one', True, 1.0),
    ('opacity_half', True, 0.5),
)


def strip_scenario_hooks(environment):
    for key in list(environment):
        if (key.startswith(SCENARIO_HOOK_PREFIXES)
                or key in SCENARIO_HOOK_KEYS
                or (key.startswith("GX_") and key.endswith("_DUMP"))):
            environment.pop(key, None)


def scenario_env(overrides=None):
    environment = audit.scene_env({}, clean=True)
    strip_scenario_hooks(environment)
    environment["GX_SCRIPT_STATE"] = "0"
    for key, value in (overrides or {}).items():
        if value is not None:
            environment[key] = str(value)
    return environment


class ScenarioPool:
    def __init__(self, jobs=PARALLEL_JOBS):
        self.jobs = max(1, int(jobs))
        self._executor = ThreadPoolExecutor(max_workers=self.jobs)
        self._futures = {}

    def submit(self, key, function, *args, **kwargs):
        if key in self._futures:
            raise ValueError(f"duplicate scenario key: {key}")
        self._futures[key] = self._executor.submit(
            function, *args, **kwargs)

    def result(self, key):
        if key not in self._futures:
            raise KeyError(f"unknown scenario key: {key}")
        return self._futures[key].result()

    def close(self, cancel=False):
        if self._executor is None:
            return
        self._executor.shutdown(wait=True, cancel_futures=cancel)
        self._executor = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close(cancel=exc_type is not None)
        return False


def routing(out):
    source = (audit.ROOT / 'src/renderer/gfx/glass_contract.h').read_text()
    function = source[source.index('static inline gX_I1'):source.rindex('#endif')]
    harness = r'''
//ai: exact finite float witnesses at opacity one and adjacent representable threshold values.
#include <assert.h>
#include <math.h>
typedef int gX_I1;typedef int gX_I32;typedef float gX_F32;
'''+function+r'''
int main(void) {
    float values[]={0,0.5f,nextafterf(0.999f,0),0.999f,nextafterf(0.999f,1),1};
    for(int q=0;q<3;++q)for(int r=0;r<2;++r)for(int b=0;b<2;++b)
        for(int i=0;i<6;++i) {
            int route=gfx_glass_post_capture(r,b,values[i],q);
            if(r && q>=1)assert(route);
            else assert(route==(b && values[i]<0.999f));
        }
    assert(gfx_glass_post_capture(1,0,1,1));
    assert(gfx_glass_post_capture(1,1,1,2));
    assert(!gfx_glass_post_capture(1,1,1,0));
}
'''
    compile_run(out, 'routing', harness)


def source_checks():
    render = (audit.ROOT / 'src/renderer/gfx/gfx_render.c').read_text()
    draw = (audit.ROOT / 'src/renderer/gfx/draw.c').read_text()
    model = (audit.ROOT / 'src/renderer/gfx/model.c').read_text()
    pipeline = (audit.ROOT / 'src/renderer/gfx/gfx_pipeline.c').read_text()
    if 'gfx_glass_post_capture(' not in render or 'gfx_glass_post_capture(' not in draw:
        raise RuntimeError('Opaque/transparent routing no longer shares its tested predicate')
    if 'render->skipBlended && gfx_glass_post_capture(' not in render:
        raise RuntimeError('Opaque pass no longer excludes post-capture models through the predicate')
    if 'if (!gfx_glass_post_capture(modelPtrs[mi].params.enableRefraction' not in draw:
        raise RuntimeError('Transparent admission no longer uses the shared predicate')
    if ('gfx->state.glassRecordPass' not in model
            or 'gfx->debugVis.refractionReady' not in model):
        raise RuntimeError('Refraction sampling lost phase-local capture readiness')
    if ('gfx->debugVis.refractionReady = false;' not in pipeline
            and 'gfx->debugVis.refractionReady = false;' not in draw):
        raise RuntimeError('Pipeline/draw path does not invalidate old capture readiness')
    copy_block = draw[draw.index('if (needRefraction &&'):draw.index('// Collect transparent models')]
    if 'gX_RHI_Blit(' not in copy_block or 'gX_Texture_Draw(' in copy_block:
        raise RuntimeError('Refraction copy reverted to shader/alpha-blended texture drawing')
    if 'GX_T_REFRACTION_BLIT_FAIL' not in copy_block:
        raise RuntimeError('Refraction copy lost its rejection control')
    if 'GX_T_REFRACTION_BLIT_FAIL_FRAME' not in copy_block:
        raise RuntimeError('Refraction copy lost its frame-local rejection control')
    if 'blitOk = gX_RHI_GetError() == gX_RHI_NO_ERROR;' not in copy_block:
        raise RuntimeError('Refraction copy no longer checks blit acceptance')
    if 'if (blitOk)' not in copy_block or 'refractionReady = true;' not in copy_block:
        raise RuntimeError('Refraction readiness is not gated by blit acceptance')
    if 'GX_T_TRANSPARENT_DEPTH_TRACE' not in draw or \
            'TRANSPARENT_DEPTH:' not in draw:
        raise RuntimeError('Transparent depth trace witness is missing')
    if 'repairBlend' not in model or 'modelBlend' not in model:
        raise RuntimeError('Repair pass no longer owns blend policy')
    if 'TRANSPARENT_REPAIR_STATE:' not in model:
        raise RuntimeError('Repair blend state trace is missing')
    if 'GX_T_TRANSPARENT_DEPTH_TRACE' not in model:
        raise RuntimeError('Repair blend state trace is not opt-in')
    decals = draw[draw.index('gX_RendererGFX_Draw_Decals'):]
    if ('locs->roughnessAlphaLoc, 0' not in decals
            or 'locs->roughnessAlphaLoc >=' not in decals):
        raise RuntimeError('Decal material path no longer resets inherited roughnessAlpha')


def native(out):
    routing(out)
    source_checks()


def fixture():
    preset = scene()
    preset['state'].update(shaderQuality=1, ENABLE_WATER=False, ENABLE_SHADOWS=False,
                           ENABLE_SSR=False, ENABLE_TAA=False, ENABLE_MOTION_BLUR=False)
    preset.setdefault('ssao', {})['useSSGI'] = False
    preset['camera'].update(position=[0, 1, -8], target=[0, 0, 0])
    preset['models'] = []
    for y in range(4):
        for x in range(6):
            color = [230, 200, 90, 255] if (x+y) % 2 else [30, 70, 150, 255]
            preset['models'].append({'path': 'resources/model/primitive/cube.glb', 'params': {
                'pos': [(x-2.5)*1.1, (y-1.5)*1.1, 3], 'scale': [0.54, 0.54, 0.1],
                'textVisible': False, 'albedoTint': color, 'emissiveColor': color, 'emissiveFactor': 1}})
    preset['models'].append({'path': 'resources/model/primitive/sphere.glb', 'params': {
        'pos': [0, 0, 0], 'scale': [1.5, 1.5, 1.5], 'textVisible': False,
        'usePBR': True, 'roughness': 0.05, 'enableBlending': True, 'blendOpacity': 1.0,
        'enableRefraction': True, 'refractiveIndex': 1.5}})
    return preset, len(preset['models'])-1


#ai: GX-I215 F04 — decal coverage must not inherit repair-pass roughness alpha.
def decal_fixture(with_decal=True, with_transparent=False):
    preset = scene()
    preset['name'] = 'Decal roughness-alpha witness'
    preset['state'].update(shaderQuality=1, ENABLE_WATER=False, ENABLE_SHADOWS=False,
                           ENABLE_SSR=False, ENABLE_TAA=False, ENABLE_MOTION_BLUR=False,
                           ENABLE_SSAO=False, ENABLE_BLOOM=False,
                           ENABLE_REFLECTIONS=False, ENABLE_PLANAR_REFLECTIONS=False,
                           ENABLE_PROCEDURAL_SKY=False, ENABLE_VOLUME_FOG=False,
                           ENABLE_DECALS=True)
    preset['camera'].update(position=[0.0, 2.2, -4.0], target=[0.0, 0.0, 0.0])
    preset['models'] = [{'path': 'resources/model/primitive/cube.glb', 'params': {
        'pos': [0.0, -0.1, 0.0], 'scale': [4.0, 0.1, 4.0],
        'textVisible': False, 'usePBR': True,
        'albedoTint': [200, 170, 120, 255], 'emissiveColor': [200, 170, 120, 255],
        'emissiveFactor': 0.7}}]
    if with_transparent:
        preset['models'].append({'path': 'resources/model/primitive/cube.glb', 'params': {
            'pos': [40.0, 0.0, 0.0], 'scale': [0.5, 0.5, 0.5],
            'textVisible': False, 'usePBR': True,
            'albedoTint': [40, 200, 90, 255], 'emissiveColor': [40, 200, 90, 255],
            'emissiveFactor': 1.0, 'enableBlending': True, 'blendOpacity': 0.5}})
    if with_decal:
        preset['decals'] = [{'pos': [0.0, 0.02, 0.0], 'normal': [0.0, 1.0, 0.0],
                             'size': 1.4, 'rotation': 0.35, 'textureIndex': -1,
                             'alpha': 0.5, 'snowLayer': False, 'expireTime': -1.0}]
    return preset


def decal_capture(out, tag, preset, binary):
    directory = out / tag
    directory.mkdir()
    source = directory / 'input.json'
    source.write_text(json.dumps(preset))
    dump = directory / 'hdr.bin'
    hooks = {'GX_FIXED_DT': '0.0166666667', 'GX_GFX_PRESET_LOAD': str(source),
             'GX_T_HDRDUMP': '1', 'GX_HDRDUMP_FRAME': '13', 'GX_HDRDUMP_PATH': str(dump)}
    run = audit.run_scene('--gfx', scenario_env(hooks), binary=binary,
        width=800, height=600, fps=None, frames=14, extra_args=('--gfx-editor',), check=True,
        profile_label=f'glass-decal:{tag}')
    log = audit.strip_ansi(run.stdout or '')
    (directory / 'renderer.log').write_text(log)
    data = dump.read_bytes()
    if data[:8] != b'GXHDR1\0\0' or struct.unpack_from('<III', data, 8) != (800, 600, 4):
        raise RuntimeError('Wrong decal HDR capture identity/size')
    array = np.frombuffer(data, '<f4', offset=20).reshape(600, 800, 4)
    if not np.isfinite(array).all():
        raise RuntimeError('Non-finite decal HDR evidence')
    return array


def record_decal_metrics(run, baseline, decal_only, after_repair):
    visible = int((np.abs(decal_only - baseline).max(axis=2) > 1e-5).sum())
    delta = np.abs(after_repair - decal_only)
    rgb_max = float(delta[..., :3].max())
    alpha_max = float(delta[..., 3].max())
    metrics = {'visible': visible, 'rgb_max': rgb_max, 'alpha_max': alpha_max,
               'changed': int((delta.max(axis=2) > 1e-5).sum())}
    (run / 'decal_report.json').write_text(json.dumps(metrics, indent=2) + '\n')
    if visible < 500:
        raise RuntimeError('Decal witness did not cover the expected ROI: ' + str(metrics))
    if rgb_max > 1e-5 or alpha_max > 1e-5:
        raise RuntimeError('Decal inherited roughness-alpha state: ' + str(metrics))
    return metrics


def decal_roughness_control(run, binary):
    baseline = decal_capture(run, 'decal_base', decal_fixture(False, False), binary)
    decal_only = decal_capture(run, 'decal_only', decal_fixture(True, False), binary)
    after_repair = decal_capture(run, 'decal_repair', decal_fixture(True, True), binary)
    return record_decal_metrics(run, baseline, decal_only, after_repair)


def load_hdr(path, log, frame):
    audit.require_hdr_dump(log, str(path), frame, HDR_WIDTH, HDR_HEIGHT)
    data = path.read_bytes()
    if (data[:8] != b'GXHDR1\0\0'
            or struct.unpack_from('<III', data, 8)
            != (HDR_WIDTH, HDR_HEIGHT, 4)):
        raise RuntimeError('Wrong HDR capture identity/size')
    array = np.frombuffer(data, '<f4', offset=20).reshape(
        HDR_HEIGHT, HDR_WIDTH, 4)[..., :3]
    if not np.isfinite(array).all():
        raise RuntimeError('Non-finite glass HDR evidence')
    return array


def hdr_pair(out, tag, preset, binary, moved, frames=HDR_FRAMES):
    directory = out / tag
    directory.mkdir()
    variant = copy.deepcopy(preset)
    if not moved:
        variant['camera']['position'][0] = 0.75
    source = directory / 'input.json'
    source.write_text(json.dumps(variant))
    dumps = {frame: directory / f'hdr_f{frame}.bin' for frame in frames}
    hooks = {
        'GX_FIXED_DT': '0.0166666667',
        'GX_GFX_PRESET_LOAD': str(source),
        'GX_T_HDRDUMP': '1',
        'GX_HDRDUMP_FRAME': ','.join(str(frame) for frame in frames),
        'GX_HDRDUMP_PATH': ','.join(str(dumps[frame]) for frame in frames),
    }
    if moved:
        hooks['GX_WATER_REFRACTION_TEST_TRANSITION'] = '1'
    run = audit.run_scene('--gfx', scenario_env(hooks),
        binary=binary, width=1024 if moved else 800,
        height=768 if moved else 600, fps=None, frames=max(frames) + 1,
        extra_args=('--gfx-editor',), check=True,
        profile_label=f'glass-hdr:{tag}')
    log = audit.strip_ansi(run.stdout or '')
    (directory / 'renderer.log').write_text(log)
    if moved and 'WATER_REFRACTION_TEST_TRANSITION: frame=12' not in log:
        raise RuntimeError('Native camera/resize transition did not execute')
    return {frame: load_hdr(dumps[frame], log, frame) for frame in frames}


def compare(moved, fresh):
    delta = np.abs(moved-fresh)
    return {'max': float(delta.max()), 'mean': float(delta.mean()),
            'changed_1e-5': int((delta.max(axis=2) > 1e-5).sum())}


def blit_trace(run, tag, preset, index, extra, binary):
    variant = copy.deepcopy(preset)
    variant['models'][index]['params'].update(
        blendOpacity=1.0, enableRefraction=True)
    source = run / f'{tag}.json'
    source.write_text(json.dumps(variant))
    hooks = {
        'GX_FIXED_DT': '0.0166666667',
        'GX_GFX_PRESET_LOAD': str(source),
        'GX_T_REFRACTION_TRACE': '1',
        **extra,
    }
    result = audit.run_scene(
        '--gfx', scenario_env(hooks), binary=binary,
        width=800, height=600, fps=None, frames=14, shot_frame=None,
        timeout=120, check=True, extra_args=('--gfx-editor',),
        profile_label=f'glass-blit:{tag}')
    log = audit.strip_ansi(result.stdout or '')
    (run / f'{tag}.log').write_text(log)
    return log


#ai: GX-I215 — transparent/repair/decal depth write and repair blend policy.
DEPTH_TRACE_RE = re.compile(
    r'TRANSPARENT_DEPTH: frame=(\d+) stage=(\S+) hash=([0-9a-f]+) '
    r'nonfar=(\d+) objects=(\d+)')
REPAIR_TRACE_RE = re.compile(
    r'TRANSPARENT_REPAIR_STATE: frame=(\d+) path=(\S+) mesh=(\d+) '
    r'blend=(\d) depthWrite=(\d)')


def depth_capture(run, tag, blending, opacity, preset, index, binary):
    variant = copy.deepcopy(preset)
    variant['models'][index]['params'].update(
        enableBlending=blending, blendOpacity=opacity,
        enableRefraction=True, refractiveIndex=1.5)
    variant['state']['ENABLE_DECALS'] = True
    variant['decals'] = [{
        'pos': [0.0, 0.0, -1.53], 'normal': [0.0, 0.0, -1.0],
        'size': 0.9, 'rotation': 0.0, 'textureIndex': -1,
        'alpha': 0.8, 'snowLayer': False, 'expireTime': -1.0,
    }]
    source = run / f'depth_{tag}.json'
    source.write_text(json.dumps(variant))
    hooks = {
        'GX_FIXED_DT': '0.0166666667',
        'GX_GFX_PRESET_LOAD': str(source),
        'GX_T_TRANSPARENT_DEPTH_TRACE': '1',
        'GX_T_TRANSPARENT_DEPTH_FRAME': '13',
        'GX_T_REFRACTION_TRACE': '1',
    }
    result = audit.run_scene(
        '--gfx', scenario_env(hooks), binary=binary,
        width=800, height=600, fps=None, frames=14, shot_frame=None,
        timeout=180, check=True, extra_args=('--gfx-editor',),
        profile_label=f'glass-depth:{tag}')
    log = audit.strip_ansi(result.stdout or '')
    (run / f'depth_{tag}.log').write_text(log)
    return log


def validate_depth_log(tag, log):
    if 'REFRACTION_BG: frame=13 accepted=1' not in log:
        raise RuntimeError(f'{tag}: refraction pre-copy was not accepted')
    stages = {}
    for frame, stage, digest, nonfar, objects in \
            DEPTH_TRACE_RE.findall(log):
        if int(frame) != 13:
            continue
        if stage in stages:
            raise RuntimeError(f'{tag}: duplicate depth stage {stage}')
        stages[stage] = {
            'hash': digest, 'nonfar': int(nonfar),
            'objects': int(objects),
        }
    if set(stages) != set(DEPTH_STAGES):
        raise RuntimeError(f'{tag}: incomplete depth trace {sorted(stages)}')
    if len({item['hash'] for item in stages.values()}) != 1:
        raise RuntimeError(
            f'{tag}: transparent/repair/decal wrote scene depth '
            f'({stages})')
    if any(item['nonfar'] < 1000 for item in stages.values()):
        raise RuntimeError(f'{tag}: baseline depth is empty ({stages})')
    if stages['decals_after']['objects'] < 1:
        raise RuntimeError(f'{tag}: decal did not draw')
    repair = [(path, blend, depth) for frame, path, mesh, blend, depth in
              REPAIR_TRACE_RE.findall(log) if int(frame) == 13]
    if not repair or any(blend != '1' or depth != '0'
                         for _, blend, depth in repair):
        raise RuntimeError(
            f'{tag}: repair blend/depth policy wrong ({repair})')
    return {
        'hash': stages['beauty_before']['hash'],
        'nonfar': stages['beauty_before']['nonfar'],
        'repair_draws': len(repair),
    }


def save_depth_report(run, metrics):
    (run / 'depth_report.json').write_text(json.dumps(metrics, indent=2) + '\n')


def transparent_depth_trace(run, preset, index, binary):
    metrics = {}
    for tag, blending, opacity in DEPTH_ARMS:
        log = depth_capture(run, tag, blending, opacity, preset, index,
                            binary)
        metrics[tag] = validate_depth_log(tag, log)
    save_depth_report(run, metrics)
    return metrics


def validate_blit_accept(log):
    if 'REFRACTION_BG:' not in log or 'accepted=1' not in log:
        raise RuntimeError('refraction copy did not publish an accepted blit')


def validate_blit_reject(log):
    if 'accepted=0' not in log:
        raise RuntimeError('rejected refraction blit was still published')


def refraction_blit_controls(run, preset, index, binary):
    accepted = blit_trace(run, 'blit_accept', preset, index, {}, binary)
    validate_blit_accept(accepted)
    rejected = blit_trace(run, 'blit_reject', preset, index,
                          {'GX_T_REFRACTION_BLIT_FAIL': '1'}, binary)
    validate_blit_reject(rejected)


def checks_run(run, binary, preset_path=None, keep_ao=False):
    native(run)
    if preset_path:
        preset = json.loads(preset_path.read_text())
        indices = [i for i, m in enumerate(preset['models']) if m['params'].get('enableRefraction')]
        if len(indices) != 1:
            raise RuntimeError('Diagnostic preset must contain exactly one refractive model')
        index = indices[0]
    else:
        preset, index = fixture()
    variants = []
    for opacity in (0.5, 1.0):
        for enabled in (False, True):
            variant = copy.deepcopy(preset)
            variant['models'][index]['params'].update(blendOpacity=opacity, enableRefraction=enabled)
            variant.setdefault('ssao', {})['useSSGI'] = False
            if not keep_ao:
                variant['ssao']['useGTAO'] = False
            base_tag = f'o{opacity}_r{int(enabled)}'
            variants.append((opacity, enabled, base_tag, variant))
    scenarios = ScenarioPool()
    failed = False
    try:
        scenarios.submit('blit_accept', blit_trace, run, 'blit_accept',
                         preset, index, {}, binary)
        scenarios.submit('blit_reject', blit_trace, run, 'blit_reject',
                         preset, index, {'GX_T_REFRACTION_BLIT_FAIL': '1'},
                         binary)
        for tag, blending, opacity in DEPTH_ARMS:
            scenarios.submit(f'depth_{tag}', depth_capture, run, tag,
                             blending, opacity, preset, index, binary)
        if not preset_path:
            scenarios.submit('decal_base', decal_capture, run, 'decal_base',
                             decal_fixture(False, False), binary)
            scenarios.submit('decal_only', decal_capture, run, 'decal_only',
                             decal_fixture(True, False), binary)
            scenarios.submit('decal_repair', decal_capture, run,
                             'decal_repair', decal_fixture(True, True), binary)
        for opacity, enabled, base_tag, variant in variants:
            scenarios.submit(base_tag + '_moved', hdr_pair, run,
                             base_tag + '_moved', variant, binary, True)
            scenarios.submit(base_tag + '_fresh', hdr_pair, run,
                             base_tag + '_fresh', variant, binary, False)

        validate_blit_accept(scenarios.result('blit_accept'))
        validate_blit_reject(scenarios.result('blit_reject'))
        depth_metrics = {}
        for tag, blending, opacity in DEPTH_ARMS:
            log = scenarios.result(f'depth_{tag}')
            depth_metrics[tag] = validate_depth_log(tag, log)
        save_depth_report(run, depth_metrics)
        if not preset_path:
            decal_base = scenarios.result('decal_base')
            decal_only = scenarios.result('decal_only')
            decal_repair = scenarios.result('decal_repair')
            record_decal_metrics(run, decal_base, decal_only, decal_repair)
        metrics = {}
        failures = []
        fresh_controls = {}
        for opacity, enabled, base_tag, variant in variants:
            moved = scenarios.result(base_tag + '_moved')
            fresh = scenarios.result(base_tag + '_fresh')
            for frame in HDR_FRAMES:
                tag = f'{base_tag}_f{frame}'
                metrics[tag] = compare(moved[frame], fresh[frame])
                if metrics[tag]['max'] > 0.0011:
                    failures.append(tag)
                if enabled:
                    effect = compare(fresh[frame],
                        fresh_controls[(opacity, frame)])
                    effect_tag = f'effect_o{opacity}_f{frame}'
                    metrics[effect_tag] = effect
                    if effect['max'] < 0.5 or effect['changed_1e-5'] < 1000:
                        failures.append(effect_tag)
                else:
                    fresh_controls[(opacity, frame)] = fresh[frame]
                (run / 'report.json').write_text(json.dumps(metrics, indent=2)+'\n')
        (run / 'report.json').write_text(json.dumps(metrics, indent=2)+'\n')
        if failures:
            raise RuntimeError('HDR freshness/effect bound failed for '+str(failures)+'; all case metrics retained at '+str(run))
    except BaseException:
        failed = True
        raise
    finally:
        try:
            scenarios.close(cancel=failed)
        except Exception as error:
            message = str(error) or type(error).__name__
            if failed:
                print(f'GLASS_REFRACTION_CHECK: FAIL — {message}', file=sys.stderr)
            else:
                raise RuntimeError(message) from error
    print('GLASS_REFRACTION_CHECK: PASS native routing, immediate/settled full-opacity HDR freshness, transparent/repair/decal depth policy, refraction-effect controls and decal roughness-alpha reset')


def checks(out, binary, preset_path=None, keep_ao=False, keep=False):
    with audit.scratch_run("glass_refraction_check", root=out, keep=keep) as run:
        checks_run(run, binary, preset_path, keep_ao)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--binary', type=Path, default=audit.ROOT / 'build/gX_build')
    parser.add_argument('--out', type=Path, default=Path('/tmp/opencode/glass_refraction_check'))
    parser.add_argument('--preset', type=Path)
    parser.add_argument('--keep-ao', action='store_true', help='retain authored GTAO for unresolved-history diagnostics')
    parser.add_argument('--keep-evidence', action='store_true', help='keep the run directory on success')
    args = parser.parse_args()
    with audit.settings_preserved():
        checks(args.out.resolve(), args.binary.resolve(), args.preset,
               args.keep_ao, args.keep_evidence)
