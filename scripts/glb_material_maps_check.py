#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: generated owned GLBs test per-mesh embedded albedo selection without third-party assets.
import argparse
import io
import json
from pathlib import Path
import re
import struct
import tempfile

import numpy as np
from PIL import Image
import audit_common as audit
from gfx_authoring_check import label_fixture
from water_ripple_check import compile_run


def read_hdr_rgb(path):
    data = Path(path).read_bytes()
    if data[:8] != b'GXHDR1\0\0' or struct.unpack_from('<III', data, 8) != (800, 600, 4):
        raise RuntimeError('model/material fix HDR dump header mismatch')
    decoded = np.frombuffer(data, '<f4', offset=20).reshape(600, 800, 4)
    if not np.isfinite(decoded).all():
        raise RuntimeError(f'{path}: non-finite HDR dump values')
    return decoded[..., :3].copy()


#ai: exercise the production source-table mapper, including native defaults and invalid indices.
def native_mapping(out):
    out.mkdir(parents=True, exist_ok=True)
    header = audit.ROOT/'src/renderer/gfx/material_contract.h'
    source = '#include <assert.h>\n#include "'+str(header)+'"\n'+r'''
int main(void)
{
    for (int native = 0; native <= 8; native++)
        for (int source = 0; source <= 8; source++)
            for (int index = -1; index <= native + 1; index++)
            {
                int mapped = gfx_glb_material_index(index, native, source);
                int prefix = native > source ? native - source : 0;
                if (index < 0 || index >= native || source == 0 || index < prefix)
                    assert(mapped == -1);
                else
                    assert(mapped == index - prefix && mapped < source);
            }
    assert(gfx_glb_material_index(0, 4, 3) == -1);
    assert(gfx_glb_material_index(1, 4, 3) == 0);
    assert(gfx_glb_material_index(3, 4, 3) == 2);
    assert(gfx_glb_material_index(2, 6, 4) == 0);
    assert(gfx_glb_material_index(0, 3, 3) == 0);
    assert(gfx_glb_material_index(0, -1, 3) == -1);
    assert(gfx_glb_material_index(0, 3, -1) == -1);
    assert(gfx_glb_material_index(2147483646, 2147483647, 2147483647) == 2147483646);
    assert(gfx_glb_material_index(12, 177, 176) == 11);
    assert(gfx_glb_material_index(41, 177, 176) == 40);
    assert(gfx_glb_material_index(176, 177, 176) == 175);
    assert(gfx_glb_material_index(177, 177, 176) == -1);
    return 0;
}
'''
    compile_run(out, 'material_mapping', source)
    draw = (audit.ROOT/'src/renderer/gfx/model.c').read_text()
    if 'gfx_glb_material_index((gX_I32)matIdx,' not in draw:
        raise RuntimeError('Native draw stopped using its tested file-material mapper')
    if 'model->glbData->materials[matIdx].blendOpacity' in draw:
        raise RuntimeError('Native opacity lookup reverted to unadjusted material index')


#ai: compile exact draw-local upload snippets; resets, repeated alpha and repair phase stay observable.
def native_uploads(out):
    out.mkdir(parents=True, exist_ok=True)
    draw = (audit.ROOT/'src/renderer/gfx/model.c').read_text()
    start = draw.index('gX_I1 HaveOpacity = 0;')
    setup = draw[start:draw.index('for (gX_I32 mi = 0;', start)]
    start = draw.index('gX_F32 Opacity = needBlend ? bFac : 1.0f;', start)
    upload = draw[start:draw.index('gX_Color meshAlbedo =', start)]
    source = '#include <assert.h>\n#include "'+str(audit.ROOT/'src/renderer/gfx/material_contract.h')+'"\n'+r'''
typedef struct { struct { gX_I32 roughnessAlphaLoc, blendOpacityLoc; } locations; } ShaderState;
typedef struct { struct { gX_I1 transparentRoughnessPass; } state; } GfxState;
static gX_I32 FloatCalls, FlagCalls, LastFlag;
static gX_F32 Uploaded[16];
static void gX_Shader_SetValue_Float(gX_I32 program, gX_I32 location, gX_F32 value)
{
    assert(program == 7 && location == 13 && FloatCalls < 16);
    Uploaded[FloatCalls++] = value;
}
static void gX_Shader_SetValue_Int(gX_I32 program, gX_I32 location, gX_I32 value)
{
    assert(program == 7 && location == 809);
    FlagCalls++;
    LastFlag = value;
}
static void draw_values(const gX_F32 *values, gX_I32 count, gX_I1 repair,
    gX_I1 blended)
{
    ShaderState shader = {{809, 13}};
    ShaderState *rshader = &shader;
    GfxState state = {{repair}};
    GfxState *gfx = &state;
    gX_I32 shaderProg = 7;
    gX_I1 BlendedMaterials = blended;
'''+setup+r'''
    for (gX_I32 index = 0; index < count; index++)
    {
        gX_F32 bFac = values[index];
        gX_I1 needBlend = bFac < 0.999f;
'''+upload+r'''
    }
}
int main(void)
{
    gX_F32 plain[] = {1, 1, 1};
    draw_values(plain, 3, 0, 1);
    assert(FloatCalls == 1 && Uploaded[0] == 1 && FlagCalls == 1 && LastFlag == 0);
    draw_values(plain, 3, 1, 1);
    assert(FloatCalls == 2 && FlagCalls == 2 && LastFlag == 1);
    gX_F32 mixed[] = {-1, -1, 0.65f, 0.65f, 1, 1, 0.65f};
    draw_values(mixed, 7, 0, 1);
    assert(FloatCalls == 6 && FlagCalls == 3 && LastFlag == 0);
    assert(Uploaded[2] == -1 && Uploaded[3] == 0.65f && Uploaded[4] == 1 && Uploaded[5] == 0.65f);
    draw_values(mixed, 7, 0, 0);
    assert(FloatCalls == 6 && FlagCalls == 3);
    return 0;
}
'''
    compile_run(out, 'material_uploads', source)


#ai: generate owned multi-material GLBs with controllable factors, maps and checker albedo.
def fixture(path, emissive_tail=False, textureless=False, water_material=False, material_order=None,
            surface_case=None, surface_uniform=False, albedo_pattern=False,
            large_material_count=0, albedo_gray=None, factor_panel_colors=None,
            external_image_uri=None, map_padding_nodes=0, map_light_count=0,
            map_directional_count=0, map_cycle_nodes=0,
            map_directional_mixed=False, panel_emissive=None,
            map_lightmap_uv2=False):
    binary = bytearray()
    views, accessors, primitives, images = [], [], [], []

    def view(data):
        binary.extend(b'\0' * (-len(binary) % 4))
        index = len(views)
        views.append({'buffer': 0, 'byteOffset': len(binary), 'byteLength': len(data)})
        binary.extend(data)
        return index

    def accessor(values, kind, count):
        index = len(accessors)
        accessors.append({'bufferView': view(struct.pack('<'+'f'*len(values), *values)),
                          'componentType': 5126, 'count': count, 'type': kind})
        return index

    panel_colors = ((240, 20, 20), (20, 240, 20), (20, 20, 240))
    factor_colors = ((1.0, 0.05, 0.05, 1.0),
                     (0.05, 1.0, 0.05, 1.0),
                     (0.05, 0.05, 1.0, 1.0))
    material_indices = (11, 40, 2) if large_material_count else (0, 1, 2)
    material_count = large_material_count if large_material_count else 3
    if material_count <= max(material_indices):
        raise ValueError('large material fixture is too small for assigned indices')
    scalar_factors = {
        'metalness_factor': (0.0, 0.5, 1.0),
        'roughness_factor': (0.1, 0.5, 0.9),
    }
    map_colors = {
        'normal': ((128, 128, 255), (255, 128, 128), (128, 255, 128)),
        'metalness': ((128, 128, 0), (128, 128, 128), (128, 128, 255)),
        'roughness': ((128, 0, 0), (128, 128, 0), (128, 255, 0)),
        'ao': ((24, 24, 24), (128, 128, 128), (255, 255, 255)),
    }
    for panel, color in enumerate(panel_colors):
        x = (panel-1)*2
        points = [(x-.8, -.8, 0), (x-.8, .8, 0), (x+.8, .8, 0),
                  (x-.8, -.8, 0), (x+.8, .8, 0), (x+.8, -.8, 0)]
        pos = accessor([v for point in points for v in point], 'VEC3', 6)
        accessors[pos].update(min=[x-.8, -.8, 0], max=[x+.8, .8, 0])
        normal = accessor([0, 0, -1]*6, 'VEC3', 6)
        uv = accessor([0, 0, 0, 1, 1, 1, 0, 0, 1, 1, 1, 0], 'VEC2', 6)
        attributes = {'POSITION': pos, 'NORMAL': normal, 'TEXCOORD_0': uv}
        if map_lightmap_uv2:
            attributes['TEXCOORD_1'] = uv
        primitives.append({'attributes': attributes,
                           'material': material_indices[panel]})
        if surface_case is None:
            image_color = albedo_gray if albedo_gray is not None else color
        elif surface_case in map_colors:
            image_color = map_colors[surface_case][panel]
        else:
            image_color = None
        if image_color is not None:
            stream = io.BytesIO()
            if albedo_pattern and surface_case is None:
                yy, xx = np.indices((8, 8))
                levels = np.where((xx + yy) % 2 == 0, 1.0, 0.25)
                pixels = (np.asarray(image_color, dtype=np.float32)[None, None, :]
                    * levels[:, :, None]).clip(0, 255).astype(np.uint8)
                Image.fromarray(pixels, 'RGB').save(stream, format='PNG')
            else:
                Image.new('RGB', (8, 8), image_color).save(stream, format='PNG')
            if external_image_uri:
                images.append({'uri': external_image_uri})
            else:
                images.append({'bufferView': view(stream.getvalue()),
                               'mimeType': 'image/png'})
    binary.extend(b'\0' * (-len(binary) % 4))
    materials = []
    for material_index in range(material_count):
        panel = material_indices.index(material_index) if material_index in material_indices else -1
        pbr = {'metallicFactor': 0.0, 'roughnessFactor': 1.0}
        material = {'name': 'owned_panel_'+str(panel) if panel >= 0
                    else 'owned_unused_'+str(material_index), 'doubleSided': True}
        if panel_emissive is not None and panel >= 0:
            material['emissiveFactor'] = list(panel_emissive[panel])
        if surface_case == 'factor':
            if factor_panel_colors is None:
                pbr['baseColorFactor'] = factor_colors[panel] if panel >= 0 else [1, 1, 1, 1]
            elif panel < 0:
                pbr['baseColorFactor'] = [1, 1, 1, 1]
            elif factor_panel_colors[panel] is not None:
                pbr['baseColorFactor'] = factor_panel_colors[panel]
        elif surface_case in scalar_factors:
            if panel >= 0:
                value = scalar_factors[surface_case][0 if surface_uniform else panel]
                if surface_case == 'metalness_factor':
                    pbr.update(metallicFactor=value, roughnessFactor=0.35)
                else:
                    pbr.update(metallicFactor=0.25, roughnessFactor=value)
        elif surface_case is None:
            if panel >= 0:
                pbr['baseColorTexture'] = {'index': panel}
        else:
            pbr['baseColorFactor'] = [1.0, 1.0, 1.0, 1.0]
            if panel >= 0 and surface_case == 'normal':
                material['normalTexture'] = {'index': 0 if surface_uniform else panel}
            elif panel >= 0 and surface_case in ('metalness', 'roughness'):
                if surface_case == 'metalness':
                    pbr['metallicFactor'] = 1.0
                pbr['metallicRoughnessTexture'] = {
                    'index': 0 if surface_uniform else panel}
            elif panel >= 0 and surface_case == 'ao':
                material['occlusionTexture'] = {'index': 0 if surface_uniform else panel}
        material['pbrMetallicRoughness'] = pbr
        materials.append(material)
    doc = {'asset': {'version': '2.0'}, 'buffers': [{'byteLength': len(binary)}],
           'bufferViews': views, 'accessors': accessors, 'images': images,
           'textures': [{'source': i} for i in range(len(images))],
           'materials': materials,
           'meshes': [{'primitives': primitives}], 'nodes': [{'mesh': 0}],
           'scenes': [{'nodes': [0]}], 'scene': 0}
    if emissive_tail:
        doc['materials'].append({'name': 'owned_hidden_emitter', 'emissiveFactor': [1, 1, 1]})
        doc['meshes'].append({'primitives': [dict(primitives[0], material=3) for _ in range(130)]})
        doc['nodes'] = [{'mesh': 1, 'translation': [1000, 0, 0]}, {'mesh': 0}]
        doc['scenes'][0]['nodes'] = [0, 1]
    if textureless:
        del doc['materials'][2]['pbrMetallicRoughness']['baseColorTexture']
    if water_material:
        doc['materials'][1]['name'] = 'owned_water_panel'
    if material_order is not None:
        original = doc['materials']
        doc['materials'] = [original[i] for i in material_order]
        for mesh in doc['meshes']:
            for primitive in mesh['primitives']:
                primitive['material'] = material_order.index(primitive['material'])
    #ai: optional map-scale metadata fixture: padding nodes and KHR punctual lights.
    if map_padding_nodes or map_light_count or map_directional_count:
        doc['extensionsUsed'] = ['KHR_lights_punctual']
        doc['extensions'] = {'KHR_lights_punctual': {'lights': []}}
        roots = doc['scenes'][0]['nodes']
        for index in range(map_padding_nodes):
            roots.append(len(doc['nodes']))
            doc['nodes'].append({
                'name': 'map_padding_%03d' % index,
                'translation': [500.0 + index, 0.0, 0.0],
            })
        for index in range(map_light_count):
            roots.append(len(doc['nodes']))
            doc['nodes'].append({
                'name': 'map_light_%02d' % index,
                'translation': [10.0 + index, 20.0 + index * 0.5,
                                -30.0 - index],
                'extensions': {'KHR_lights_punctual': {'light': index}},
            })
            doc['extensions']['KHR_lights_punctual']['lights'].append({
                'name': 'map_light_%02d' % index,
                'type': 'point',
                'color': [1.0, 0.5, 0.25],
                'intensity': 100.0 + index * 10.0,
            })
        for index in range(map_directional_count):
            light_index = map_light_count + index
            roots.append(len(doc['nodes']))
            doc['nodes'].append({
                'name': 'map_dir_%02d' % index,
                'translation': [70.0 + index, 80.0, 90.0],
                'extensions': {
                    'KHR_lights_punctual': {'light': light_index}},
            })
            doc['extensions']['KHR_lights_punctual']['lights'].append({
                'name': 'map_dir_%02d' % index,
                'type': 'directional',
                'color': ([1.0, 1.0, 1.0] if index == 0
                          or not map_directional_mixed else [0.5, 1.0, 1.0]),
                'intensity': 100.0,
            })
    #ai: disconnected non-mesh cycle escapes the native mesh-only traversal.
    if map_cycle_nodes >= 2:
        first = len(doc['nodes'])
        for index in range(map_cycle_nodes):
            doc['nodes'].append({
                'name': 'map_cycle_%02d' % index,
                'children': [first + (index + 1) % map_cycle_nodes],
            })
    encoded = json.dumps(doc).encode()
    encoded += b' ' * (-len(encoded) % 4)
    chunks = struct.pack('<II', len(encoded), 0x4E4F534A)+encoded
    chunks += struct.pack('<II', len(binary), 0x004E4942)+binary
    path.write_bytes(struct.pack('<4sII', b'glTF', 2, len(chunks)+12)+chunks)


#ai: this +Z-facing camera projects the +X third panel to screen left.
#ai: explicit directional lighting makes material probes independent of default-scene light values.
def checks(binary, out, emissive_tail=False, textureless=False, injection=False,
           water_material=False, material_order=None, model_blending=False,
           surface_case=None, surface_uniform=False, large_material_count=0,
           balanced_reflection=None, reflections=False):
    out.mkdir(parents=True, exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix='run_', dir=out))
    model = run_dir/'owned.glb'
    fixture(model, emissive_tail, textureless, water_material, material_order,
            surface_case, surface_uniform, large_material_count=large_material_count)
    preset = label_fixture()
    preset['sky'].update(color=[255, 255, 255, 255], strength=1.0)
    preset['state'].update(ENABLE_SHADOWS=False, ENABLE_LIGHTING_AMBIENT=True,
                           ENABLE_LIGHTING_DIFFUSE=True, ENABLE_LIGHTING_SPECULAR=False,
                           ENABLE_MAP_ALBEDO=True, shaderQuality=1)
    if surface_case == 'normal':
        preset['state']['ENABLE_MAP_NORMAL'] = True
    if surface_case in ('metalness', 'roughness'):
        preset['state']['ENABLE_MAP_METALNESS'] = True
    preset['sun'] = {'dir': [0, 0, 1], 'color': [255, 255, 255, 255],
                     'brightness': 2.0, 'diffuseFactor': 1.0, 'specularFactor': 0.0}
    preset['camera'] = {'position': [0, 0, -8], 'target': [0, 0, 0],
                        'up': [0, 1, 0], 'fovy': 45, 'projection': 0}
    preset['models'] = [{'path': str(model), 'params': {'pos': [0, 0, 0],
                         'scale': [1, 1, 1], 'textVisible': False, 'usePBR': True,
                         'hasAlbedoMap': True, 'albedoTint': [255, 255, 255, 255],
                          'specularColor': [0, 0, 0, 255]}}]
    #ai: owned optional reflection controls preserve every existing material-map fixture default.
    if balanced_reflection is not None:
        preset['models'][0]['params']['balancedReflection'] = balanced_reflection
    if reflections:
        preset['state']['ENABLE_REFLECTIONS'] = True
        preset['models'][0]['params']['enableReflections'] = True
    if surface_case in ('normal', 'metalness', 'roughness', 'ao',
                         'metalness_factor', 'roughness_factor'):
        preset['models'][0]['params']['specularColor'] = [255, 255, 255, 255]
    if surface_case == 'ao':
        preset['sun']['brightness'] = 0.1
    if injection:
        texture = run_dir/'owned_override.png'
        Image.new('RGB', (8, 8), (240, 20, 240)).save(texture)
        preset['textures'] = [{'path': str(texture)}]
        preset['models'][0]['textureID'] = [0]+[-1]*7
        preset['models'][0]['texturePurpose'] = [0]+[-1]*7
    if model_blending:
        preset['models'][0]['params'].update(enableBlending=True, blendOpacity=0.5)
    source = run_dir/'input.json'
    source.write_text(json.dumps(preset))
    dump = run_dir/'hdr.bin'
    result = audit.run_scene('--gfx', audit.scene_env({'GX_GFX_PRESET_LOAD': str(source),
                            'GX_FIXED_DT': '0.0166666667', 'GX_T_HDRDUMP': '1',
                            'GX_HDRDUMP_FRAME': '29', 'GX_HDRDUMP_PATH': str(dump)}, clean=True),
                            binary=binary, width=800, height=600, frames=30, fps=None,
                            extra_args=('--gfx-editor',), check=True)
    (run_dir/'renderer.log').write_text(audit.strip_ansi(result.stdout or ''))
    data = dump.read_bytes()
    assert data[:8] == b'GXHDR1\0\0' and struct.unpack_from('<III', data, 8) == (800, 600, 4)
    rgba = np.frombuffer(data, '<f4', offset=20).reshape(600, 800, 4)
    rgb = rgba[..., :3]
    assert np.isfinite(rgba).all()
    Image.fromarray(np.clip(rgb[::-1]*255, 0, 255).astype('uint8')).save(run_dir/'hdr.png')
    counts = []
    for channel in range(3):
        other = np.max(np.delete(rgb, channel, axis=2), axis=2)
        counts.append(int(((rgb[..., channel] > 0.05) & (rgb[..., channel] > other*3)).sum()))
    samples = {str(x): rgb[300, x].tolist() for x in (220, 400, 580)}
    (run_dir/'report.json').write_text(json.dumps({'dominant_rgb_pixels': counts,
                     'center_rgb': samples}, indent=2)+'\n')
    if water_material:
        return rgba
    if surface_case == 'factor':
        centers = [rgb[300, x] for x in (220, 400, 580)]
        expected = (2, 1, 0)
        valid = all(sample[axis] > 0.1
                    and sample[axis] > max(sample[(axis + 1) % 3],
                                           sample[(axis + 2) % 3]) * 2.0
                    for sample, axis in zip(centers, expected))
        if not valid:
            raise RuntimeError('Per-material '+surface_case+' did not affect panel samples: '
                               +str([sample.tolist() for sample in centers]))
        print('GLB_MATERIAL_SURFACE_CHECK: PASS', surface_case,
              [sample.tolist() for sample in centers])
        return rgb
    if surface_case:
        return rgb
    valid = min(counts) >= 1000
    if textureless:
        patch = rgb[280:320, 200:240]
        valid = min(counts[:2]) >= 1000 and bool((patch.min(axis=2) > 0.2).all())
        valid = valid and bool((np.ptp(patch, axis=2) < 0.01).all())
    if injection:
        valid = all(bool(((rgb[280:320, x-20:x+20, 0] > 0.2)
                          & (rgb[280:320, x-20:x+20, 2] > 0.2)
                          & (rgb[280:320, x-20:x+20, 1] < 0.05)).all())
                    for x in (220, 400, 580))
    if not valid:
        raise RuntimeError('Embedded per-mesh albedo lost: '+str(counts)+' evidence '+str(run_dir))
    print('GLB_MATERIAL_MAPS_CHECK: PASS', {'rgb': counts, 'emissive_tail': emissive_tail,
          'textureless': textureless, 'injection': injection})
    return rgb


#ai: same-owned-geometry A/B makes each packed material map independently observable.
def surface_material_check(binary, out, surface_case):
    valid_cases = ('normal', 'metalness', 'roughness', 'ao',
                   'metalness_factor', 'roughness_factor')
    if surface_case not in valid_cases:
        raise ValueError('unknown material surface case: '+str(surface_case))
    varied = checks(binary, out/'varied', surface_case=surface_case)
    uniform = checks(binary, out/'uniform', surface_case=surface_case,
                     surface_uniform=True)
    deltas = []
    for x in (220, 400, 580):
        varied_patch = varied[292:308, x-8:x+8]
        uniform_patch = uniform[292:308, x-8:x+8]
        deltas.append(float(np.abs(varied_patch-uniform_patch).mean()))
    #ai: first material is the identical control; other panels must vary with their own factors or maps.
    if max(deltas[1:]) <= 0.005:
        raise RuntimeError('Per-material '+surface_case+' map did not change its panels: '
                           +str(deltas))
    (out/'surface_map_report.json').write_text(json.dumps(
        {'case': surface_case, 'panel_mean_abs_delta': deltas}, indent=2)+'\n')
    print('GLB_MATERIAL_SURFACE_SLOT_CHECK: PASS', surface_case, deltas)


#ai: a large GLB keeps raylib's default prefix separate from gX's full-source metadata table.
def large_material_surface_check(binary, out):
    rgba = checks(binary, out, surface_case='factor',
                  large_material_count=176)
    rgb = rgba[..., :3]
    centers = [rgb[300, x] for x in (220, 400, 580)]
    expected = (2, 1, 0)
    valid = all(sample[axis] > 0.1
                and sample[axis] > max(sample[(axis + 1) % 3],
                                       sample[(axis + 2) % 3]) * 2.0
                for sample, axis in zip(centers, expected))
    if not valid:
        raise RuntimeError('Large-GLB factors failed for cached/uncached materials: '
                           +str([sample.tolist() for sample in centers]))
    (out/'large_material_surface_report.json').write_text(json.dumps(
        {'source_material_count': 176, 'metadata_cache_count': 176,
         'panel_rgb': [sample.tolist() for sample in centers]}, indent=2)+'\n')
    print('GLB_LARGE_MATERIAL_SURFACE_CHECK: PASS',
          [sample.tolist() for sample in centers])


#ai: equivalent material-table permutations must not move the file-authored opacity to a neighbour.
def opacity_check(binary, out, model_blending=False):
    reference = checks(binary, out/'reference', water_material=True, model_blending=model_blending)
    metrics = {}
    failures = []
    for order in ((1, 2, 0), (2, 0, 1)):
        name = ''.join(map(str, order))
        candidate = checks(binary, out/name, water_material=True, material_order=order,
                           model_blending=model_blending)
        delta = np.abs(reference-candidate)
        metrics[name] = {'max': float(delta.max()), 'mean': float(delta.mean()),
                         'changed_1e-5': int((delta.max(axis=2)>1e-5).sum())}
        if metrics[name]['max'] > 0.0011:
            failures.append(name)
    (out/'opacity_report.json').write_text(json.dumps(metrics, indent=2)+'\n')
    if failures:
        raise RuntimeError('Material permutation changed opacity: '+str(failures)+' '+str(metrics))
    print('GLB_OPACITY_CHECK: PASS material-table permutation invariance', metrics)



#ai: GX-I236 — GLB U32 indices are accepted only when the actual maximum
#   referenced index fits U16; index count itself has no such cap.
def glb_index_fixture(path, vertex_count, indices):
    path = Path(path)
    positions = np.zeros((vertex_count, 3), dtype='<f4')
    points = np.asarray([[-0.8, -0.8, 0.0], [0.8, 0.8, 0.0],
                         [0.8, -0.8, 0.0]], dtype='<f4')
    positions[:3] = points
    if vertex_count >= 6:
        positions[-3:] = points
    normals = np.zeros((vertex_count, 3), dtype='<f4')
    normals[:, 2] = -1.0
    index_values = np.asarray(indices, dtype='<u4')
    binary = bytearray()
    views = []

    def add_view(payload):
        binary.extend(b'\0' * (-len(binary) % 4))
        views.append({'buffer': 0, 'byteOffset': len(binary),
                      'byteLength': len(payload)})
        binary.extend(payload)
        return len(views) - 1

    pos_view = add_view(positions.tobytes())
    nrm_view = add_view(normals.tobytes())
    idx_view = add_view(index_values.tobytes())
    document = {
        'asset': {'version': '2.0', 'generator': 'gX index-bounds fixture'},
        'scene': 0,
        'scenes': [{'nodes': [0]}],
        'nodes': [{'mesh': 0}],
        'meshes': [{'primitives': [{
            'attributes': {'POSITION': 0, 'NORMAL': 1},
            'indices': 2, 'material': 0, 'mode': 4}]}],
        'materials': [{
            'name': 'index_bounds',
            'doubleSided': True,
            'pbrMetallicRoughness': {
                'baseColorFactor': [1.0, 0.08, 0.08, 1.0],
                'metallicFactor': 0.0,
                'roughnessFactor': 1.0}}],
        'accessors': [
            {'bufferView': pos_view, 'componentType': 5126,
             'count': vertex_count, 'type': 'VEC3',
             'min': positions.min(axis=0).tolist(),
             'max': positions.max(axis=0).tolist()},
            {'bufferView': nrm_view, 'componentType': 5126,
             'count': vertex_count, 'type': 'VEC3'},
            {'bufferView': idx_view, 'componentType': 5125,
             'count': int(index_values.size), 'type': 'SCALAR'}],
        'bufferViews': [
            {'buffer': 0, 'byteOffset': views[0]['byteOffset'],
             'byteLength': views[0]['byteLength'], 'target': 34962},
            {'buffer': 0, 'byteOffset': views[1]['byteOffset'],
             'byteLength': views[1]['byteLength'], 'target': 34962},
            {'buffer': 0, 'byteOffset': views[2]['byteOffset'],
             'byteLength': views[2]['byteLength'], 'target': 34963}],
        'buffers': [{'byteLength': len(binary)}],
    }
    encoded = json.dumps(document, separators=(',', ':')).encode('utf-8')
    encoded += b' ' * (-len(encoded) % 4)
    binary.extend(b'\0' * (-len(binary) % 4))
    total = 12 + 8 + len(encoded) + 8 + len(binary)
    data = struct.pack('<III', 0x46546C67, 2, total)
    data += struct.pack('<II', len(encoded), 0x4E4F534A) + encoded
    data += struct.pack('<II', len(binary), 0x004E4942) + bytes(binary)
    path.write_bytes(data)
    return path


def glb_index_bounds_check(binary, out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)

    def preset(model_path):
        document = label_fixture()
        document['sky'].update(color=[255, 255, 255, 255], strength=1.0)
        document['state'].update(
            ENABLE_SHADOWS=False, ENABLE_LIGHTING_AMBIENT=True,
            ENABLE_LIGHTING_DIFFUSE=True, ENABLE_LIGHTING_SPECULAR=False,
            shaderQuality=1)
        document['sun'] = {
            'dir': [0.5, 0.3, 0.8], 'color': [255, 255, 255, 255],
            'brightness': 2.0, 'diffuseFactor': 1.0, 'specularFactor': 0.0}
        document['camera'] = {
            'position': [0, 0, -8], 'target': [0, 0, 0], 'up': [0, 1, 0],
            'fovy': 45, 'projection': 0}
        document['models'] = []
        if model_path:
            document['models'] = [{
                'path': str(model_path),
                'params': {
                    'pos': [0, 0, 0], 'scale': [1, 1, 1],
                    'textVisible': False, 'usePBR': True,
                    'hasAlbedoMap': False,
                    'albedoTint': [255, 255, 255, 255],
                    'specularColor': [255, 255, 255, 255]}}]
        return document

    def render(name, model_path):
        directory = out / name
        directory.mkdir(parents=True, exist_ok=True)
        source = directory / 'input.json'
        source.write_text(json.dumps(preset(model_path)))
        dump = directory / 'hdr.bin'
        if dump.exists():
            dump.unlink()
        environment = audit.scene_env({
            'GX_GFX_PRESET_LOAD': str(source),
            'GX_FIXED_DT': '0.0166666667',
            'GX_T_HDRDUMP': '1', 'GX_HDRDUMP_FRAME': '29',
            'GX_HDRDUMP_PATH': str(dump),
            'GX_GFX_PANEL_SCENE': '0',
            'GX_GFX_PANEL_INSPECTOR': '0',
            'GX_GFX_PANEL_LABS': '0',
            'GX_GFX_PANEL_ASSET': '0',
            'GX_GFX_PANEL_FOOTER': '0',
            'GX_GFX_PANEL_DOCK': '0'}, clean=True)
        result = audit.run_scene(
            '--gfx', environment, binary=binary, width=800, height=600,
            frames=30, fps=None, extra_args=('--gfx-editor',), check=True)
        log = audit.strip_ansi(result.stdout or '')
        (directory / 'renderer.log').write_text(log)
        data = dump.read_bytes()
        if data[:8] != b'GXHDR1\0\0' or \
                struct.unpack_from('<III', data, 8) != (800, 600, 4):
            raise RuntimeError(f'{name}: HDR dump header mismatch')
        image = np.frombuffer(data, '<f4', offset=20).reshape(
            600, 800, 4)[..., :3].copy()
        if not np.isfinite(image).all():
            raise RuntimeError(f'{name}: non-finite HDR dump values')
        return image, log

    baseline, _ = render('index_baseline', None)
    max_u16 = glb_index_fixture(
        out / 'max_65535.glb', 65536, [0, 1, 2, 65533, 65534, 65535])
    accepted, accepted_log = render('index_max65535', max_u16)
    if 'exceeds u16 range' in accepted_log:
        raise RuntimeError('max index 65535 was rejected')
    if 'max_65535.glb (meshes=1 vcount=65536)' not in accepted_log:
        raise RuntimeError('max index 65535 did not load one mesh')
    if int((np.abs(accepted - baseline).max(axis=2) > 1e-4).sum()) < 1000:
        raise RuntimeError('max index 65535 did not render geometry')
    long_stream = glb_index_fixture(
        out / 'long_small_set.glb', 3, [0, 1, 2] * 23334)
    long_image, long_log = render('index_long_small', long_stream)
    if 'exceeds u16 range' in long_log:
        raise RuntimeError('long index stream over a small vertex set was rejected')
    if 'long_small_set.glb (meshes=1 vcount=3)' not in long_log:
        raise RuntimeError('long index stream did not load one mesh')
    if int((np.abs(long_image - baseline).max(axis=2) > 1e-4).sum()) < 1000:
        raise RuntimeError('long index stream did not render geometry')
    over = glb_index_fixture(
        out / 'max_65536.glb', 65537, [0, 1, 2, 65535, 65536, 65535])
    rejected, rejected_log = render('index_max65536', over)
    marker = 'max_65536.glb (meshes=0 vcount=0)'
    if marker not in rejected_log:
        raise RuntimeError('max index 65536 did not hit the u16 rejection path')
    if not np.isfinite(rejected).all():
        raise RuntimeError('max index 65536 produced non-finite output')
    if float(np.abs(rejected - baseline).mean()) > 0.001:
        raise RuntimeError('rejected u32-index primitive still rendered geometry')
    result = {
        'accepted_changed': int((np.abs(accepted - baseline).max(axis=2) > 1e-4).sum()),
        'long_changed': int((np.abs(long_image - baseline).max(axis=2) > 1e-4).sum()),
        'rejected_marker': marker,
        'rejected_delta': float(np.abs(rejected - baseline).mean()),
    }
    print('GLB_INDEX_BOUNDS_CHECK: PASS', result)
    return result


#ai: model/material fixes — owned A/B assets for authored map toggles, draw-local injection and multi-material OBJ parity.
def fix_contract_check(binary, out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)

    def run_preset(name, preset, env_extra=None):
        directory = out / name
        directory.mkdir(parents=True, exist_ok=True)
        source = directory / 'input.json'
        source.write_text(json.dumps(preset))
        dump = directory / 'hdr.bin'
        if dump.exists():
            dump.unlink()
        environment = {'GX_GFX_PRESET_LOAD': str(source),
                       'GX_FIXED_DT': '0.0166666667',
                       'GX_T_HDRDUMP': '1', 'GX_HDRDUMP_FRAME': '29',
                       'GX_HDRDUMP_PATH': str(dump)}
        if env_extra:
            environment.update(env_extra)
        result = audit.run_scene('--gfx', audit.scene_env(environment, clean=True),
                                 binary=binary, width=800, height=600, frames=30,
                                 fps=None, extra_args=('--gfx-editor',), check=True)
        (directory / 'renderer.log').write_text(
            audit.strip_ansi(result.stdout or ''))
        return read_hdr_rgb(dump)

    def main_preset(model, params_extra=None, state_extra=None, textures=None,
                    entry_extra=None):
        preset = label_fixture()
        preset['sky'].update(color=[255, 255, 255, 255], strength=1.0)
        preset['state'].update(ENABLE_SHADOWS=False,
            ENABLE_LIGHTING_AMBIENT=True, ENABLE_LIGHTING_DIFFUSE=True,
            ENABLE_LIGHTING_SPECULAR=False, ENABLE_MAP_ALBEDO=True,
            ENABLE_MAP_NORMAL=True, shaderQuality=1)
        preset['sun'] = {'dir': [0.5, 0.3, 0.8], 'color': [255, 255, 255, 255],
                         'brightness': 2.0, 'diffuseFactor': 1.0,
                         'specularFactor': 0.0}
        preset['camera'] = {'position': [0, 0, -8], 'target': [0, 0, 0],
                            'up': [0, 1, 0], 'fovy': 45, 'projection': 0}
        params = {'pos': [0, 0, 0], 'scale': [1, 1, 1], 'textVisible': False,
                  'usePBR': True, 'hasAlbedoMap': True,
                  'albedoTint': [255, 255, 255, 255],
                  'specularColor': [255, 255, 255, 255]}
        if params_extra:
            params.update(params_extra)
        entry = {'path': str(model), 'params': params}
        if entry_extra:
            entry.update(entry_extra)
        preset['models'] = [entry]
        if textures:
            preset['textures'] = [{'path': str(path)} for path in textures]
        if state_extra:
            preset['state'].update(state_extra)
        return preset

    def planar_preset(source_path, source_params, sky_color=(0, 0, 0, 255),
                      sun_dir=(0.5, 0.3, 0.8), sun_brightness=1.0):
        preset = label_fixture()
        preset['sky'].update(color=list(sky_color), strength=0.0)
        preset['state'].update({
            'ENABLE_SHADOWS': False, 'ENABLE_LIGHTING_AMBIENT': True,
            'ENABLE_LIGHTING_DIFFUSE': True, 'ENABLE_LIGHTING_SPECULAR': False,
            'ENABLE_MAP_ALBEDO': True, 'ENABLE_MAP_NORMAL': True,
            'shaderQuality': 1, 'ENABLE_REFLECTIONS': False,
            'ENABLE_PLANAR_REFLECTIONS': True, 'ENABLE_BLOOM': False,
            'ENABLE_FXAA': False, 'ENABLE_TAA': False, 'ENABLE_SKYBOX': False,
            'ENABLE_PROCEDURAL_SKY': False, 'ENABLE_FOG': False,
            'ENABLE_WATER': False})
        preset['sun'] = {'dir': list(sun_dir), 'color': [255, 255, 255, 255],
                         'brightness': sun_brightness, 'diffuseFactor': 1.0,
                         'specularFactor': 0.0}
        preset['camera'] = {'position': [4, 4, 6], 'target': [0, 0.2, 0],
                            'up': [0, 1, 0], 'fovy': 45, 'projection': 0}
        plane = {'pos': [0, 0, 0], 'scale': [8, 0.1, 8], 'rotation': [0, 0, 0],
                 'usePBR': True, 'metalness': 1.0, 'roughness': 0.05,
                 'albedo': 1.0, 'albedoTint': [255, 255, 255, 255],
                 'planarReflection': True, 'enableReflections': False,
                 'receiveSSR': False, 'reflectionNormal': [0, 1, 0],
                 'reflectionPlaneHeight': 0.05, 'textVisible': False,
                 'specularColor': [255, 255, 255, 255]}
        source = {'pos': [0, 1.2, 0], 'scale': [0.8, 0.8, 0.8],
                  'rotation': [0, 0, 0], 'usePBR': True,
                  'hasAlbedoMap': True, 'albedoTint': [255, 255, 255, 255],
                  'specularColor': [0, 0, 0, 255], 'doubleSided': True,
                  'textVisible': False}
        source.update(source_params)
        preset['models'] = [
            {'path': str(audit.ROOT / 'resources/model/primitive/cube.glb'),
             'params': plane},
            {'path': str(source_path), 'params': source}]
        return preset

    fixture_dir = out / 'fixtures'
    fixture_dir.mkdir(parents=True, exist_ok=True)
    albedo_glb = fixture_dir / 'albedo.glb'
    fixture(albedo_glb)
    normal_glb = fixture_dir / 'normal.glb'
    fixture(normal_glb, surface_case='normal')

    #ai: authored has*Map toggles survive load and gate the draw uniforms.
    albedo_on = run_preset('albedo_on', main_preset(albedo_glb))
    albedo_off = run_preset('albedo_off', main_preset(albedo_glb, {'hasAlbedoMap': False}))
    albedo_diff = np.abs(albedo_on - albedo_off)
    albedo_changed = int((albedo_diff.max(axis=2) > 1e-5).sum())
    if albedo_changed < 10000 or float(albedo_diff.max()) < 0.5:
        raise RuntimeError('authored hasAlbedoMap toggle did not change rendered maps: '
                           f'changed={albedo_changed} max={albedo_diff.max()}')
    normal_on = run_preset('normal_on', main_preset(normal_glb, {'hasAlbedoMap': False}))
    normal_off = run_preset('normal_off', main_preset(
        normal_glb, {'hasAlbedoMap': False, 'hasNormalMap': False,
                     'normalMapFactor': 1.0}))
    normal_diff = np.abs(normal_on - normal_off)
    normal_changed = int((normal_diff.max(axis=2) > 1e-5).sum())
    if normal_changed < 10000 or float(normal_diff.max()) < 0.5:
        raise RuntimeError('authored hasNormalMap toggle did not change rendered maps: '
                           f'changed={normal_changed} max={normal_diff.max()}')

    #ai: injection is draw-local; clearing it or reloading restores the native map exactly.
    pink = fixture_dir / 'injection_albedo.png'
    Image.new('RGB', (8, 8), (240, 20, 240)).save(pink)
    ramp = fixture_dir / 'injection_normal.png'
    yy, xx = np.indices((64, 64))
    normals = np.empty((64, 64, 3), dtype=np.uint8)
    normals[..., 0] = np.clip((xx / 63.0) * 2.0 - 1.0, -1.0, 1.0) * 127.0 + 128.0
    normals[..., 1] = np.clip((yy / 63.0) * 2.0 - 1.0, -1.0, 1.0) * 127.0 + 128.0
    normals[..., 2] = 255
    Image.fromarray(normals, 'RGB').save(ramp)
    injection_entry = {'textureID': [0] + [-1] * 7,
                       'texturePurpose': [0] + [-1] * 7}
    base_preset = main_preset(normal_glb)
    injection_preset = main_preset(normal_glb, {'hasAlbedoMap': True},
        textures=[pink], entry_extra=injection_entry)
    base_path = out / 'injection_base_preset.json'
    base_path.write_text(json.dumps(base_preset))
    baseline = run_preset('injection_base', base_preset)
    injected = run_preset('injection_on', injection_preset)
    cleared = run_preset('injection_clear', injection_preset,
                         {'GX_GFX_STATE_SCRIPT': '10:MODEL0_CLEAR_INJECTION=1'})
    reloaded = run_preset('injection_reload', injection_preset,
                          {'GX_GFX_PRESET_RELOAD': str(base_path),
                           'GX_GFX_PRESET_RELOAD_FRAME': '15'})
    injection_diff = np.abs(injected - baseline)
    if int((injection_diff.max(axis=2) > 1e-5).sum()) < 10000 \
            or float(injection_diff.max()) < 0.5:
        raise RuntimeError('draw-time material injection did not affect the draw')
    for label, image in (('clear', cleared), ('reload', reloaded)):
        residual = np.abs(image - baseline)
        if float(residual.max()) > 1e-6:
            raise RuntimeError(
                f'material injection {label} leaked native map state: '
                f'max={residual.max()} changed='
                f'{int((residual.max(axis=2) > 1e-5).sum())}')

    #ai: dedicated normal injection and generic normal-slot injection are isolated from albedo injection.
    normal_slot_preset = main_preset(normal_glb, {'hasAlbedoMap': False},
        textures=[ramp], entry_extra={'textureID': [0] + [-1] * 7,
                                      'texturePurpose': [2] + [-1] * 7})
    dedicated_normal_preset = main_preset(normal_glb,
        {'hasAlbedoMap': False, 'injectedNormalMapID': 0}, textures=[ramp])
    dedicated_normal = run_preset('normal_dedicated_on', dedicated_normal_preset)
    dedicated_normal_clear = run_preset('normal_dedicated_clear',
        dedicated_normal_preset,
        {'GX_GFX_STATE_SCRIPT': '10:MODEL0_CLEAR_INJECTION=1'})
    slot_normal = run_preset('normal_slot_on', normal_slot_preset)
    slot_normal_clear = run_preset('normal_slot_clear', normal_slot_preset,
        {'GX_GFX_STATE_SCRIPT': '10:MODEL0_CLEAR_INJECTION=1'})
    normal_injection_metrics = {}
    for label, image, cleared_image in (
            ('dedicated', dedicated_normal, dedicated_normal_clear),
            ('slot', slot_normal, slot_normal_clear)):
        diff = np.abs(image - normal_on)
        changed = int((diff.max(axis=2) > 1e-5).sum())
        if changed < 1000 or float(diff.max()) < 0.02:
            raise RuntimeError(
                f'{label} normal injection did not affect the draw: '
                f'changed={changed} max={diff.max()}')
        residual = np.abs(cleared_image - normal_on)
        if float(residual.max()) > 1e-6:
            raise RuntimeError(
                f'{label} normal injection clear leaked state: '
                f'max={residual.max()}')
        normal_injection_metrics[label] = {
            'changed': changed, 'max': float(diff.max()),
            'clear_max': float(residual.max())}

    #ai: two-material OBJ keeps per-material diffuse and emission colors.
    obj_dir = fixture_dir / 'obj'
    obj_dir.mkdir(exist_ok=True)
    (obj_dir / 'two.mtl').write_text(
        'newmtl red\nKd 1.0 0.0 0.0\nKe 0 0 0\n'
        'newmtl green\nKd 0.0 1.0 0.0\nKe 0 0 1\n')
    obj_path = obj_dir / 'two.obj'
    obj_path.write_text('''mtllib two.mtl
o left
v -1.8 0.8 0
v -1.8 -0.8 0
v -0.2 -0.8 0
v -0.2 0.8 0
usemtl red
f 1 2 3 4
o right
v 0.2 0.8 0
v 0.2 -0.8 0
v 1.8 -0.8 0
v 1.8 0.8 0
usemtl green
f 5 6 7 8
''')
    obj_params = {'hasAlbedoMap': False, 'lightingModel': 0, 'albedo': 1.0,
                  'doubleSided': True}
    obj_image = run_preset('obj_main', main_preset(
        obj_path, obj_params, state_extra={'ENABLE_MAP_ALBEDO': False}))
    centers = [obj_image[300, x] for x in (280, 520)]
    red_centers = [c for c in centers if c[0] > 0.3 and c[1] < 0.1 and c[2] < 0.1]
    green_centers = [c for c in centers if c[1] > 0.3 and c[2] > 0.1 and c[0] < 0.1]
    if len(red_centers) != 1 or len(green_centers) != 1:
        raise RuntimeError('multi-material OBJ lost per-mesh diffuse/emission: '
                           + str([c.tolist() for c in centers]))

    #ai: planar raw fill and main draw agree on authored map toggles.
    planar_on = run_preset('planar_map_on', planar_preset(albedo_glb, {}))
    planar_off = run_preset('planar_map_off', planar_preset(
        albedo_glb, {'hasAlbedoMap': False}))
    planar_diff = np.abs(planar_on - planar_off).max(axis=2)
    upper = int((planar_diff[:300] > 0.05).sum())
    lower = int((planar_diff[300:] > 0.05).sum())
    if float(planar_diff.max()) < 0.1 or upper < 5000 or lower < 5000:
        raise RuntimeError(
            'planar/main map toggle parity failed: '
            f'upper={upper} lower={lower} max={planar_diff.max()}')

    #ai: planar reflection of a multi-material OBJ shows both mesh colors.
    planar_obj = run_preset('planar_obj', planar_preset(
        obj_path, {**obj_params, 'usePBR': True},
        sun_dir=(0, 0, 1), sun_brightness=1.5))
    rr, gg, bb = planar_obj[..., 0], planar_obj[..., 1], planar_obj[..., 2]
    red = (rr > 0.1) & (rr > gg * 2.0) & (rr > bb * 2.0)
    green = (gg > 0.1) & (gg > rr * 2.0) & (bb > 0.1)
    direct_red = int(red[300:450].sum())
    direct_green = int(green[300:450].sum())
    mirror_red = int(red[120:290].sum())
    mirror_green = int(green[120:290].sum())
    if direct_red < 5000 or direct_green < 5000 \
            or mirror_red < 2000 or mirror_green < 2000:
        raise RuntimeError(
            'planar/main OBJ material parity failed: '
            f'direct={direct_red}/{direct_green} mirror={mirror_red}/{mirror_green}')

    #ai: hardware instancing consumes draw-local injected textures; the trace
    #   and two visible changed regions prove the instanced submission ran.
    instanced_state = {'ENABLE_INSTANCING': True}
    instanced_params = {'instanceCount': 2}
    instanced_trace = {'GX_T_INSTANCED_TRACE': '1'}
    instanced_base = run_preset('instanced_base', main_preset(
        albedo_glb, instanced_params, state_extra=instanced_state),
        instanced_trace)
    instanced_injected = run_preset('instanced_injected', main_preset(
        albedo_glb, instanced_params, state_extra=instanced_state,
        textures=[pink], entry_extra=injection_entry), instanced_trace)
    instanced_clear = run_preset('instanced_clear', main_preset(
        albedo_glb, instanced_params, state_extra=instanced_state,
        textures=[pink], entry_extra=injection_entry),
        {**instanced_trace, 'GX_GFX_STATE_SCRIPT': '10:MODEL0_CLEAR_INJECTION=1'})
    instanced_off = run_preset('instanced_off', main_preset(
        albedo_glb, instanced_params,
        state_extra={'ENABLE_INSTANCING': False},
        textures=[pink], entry_extra=injection_entry), instanced_trace)
    instanced_diff = np.abs(instanced_injected - instanced_base)
    instanced_changed = int((instanced_diff.max(axis=2) > 1e-5).sum())
    instanced_left = int((instanced_diff[:, :instanced_diff.shape[1] // 2].max(axis=2) > 1e-5).sum())
    instanced_right = int((instanced_diff[:, instanced_diff.shape[1] // 2:].max(axis=2) > 1e-5).sum())
    if instanced_changed < 1000 or float(instanced_diff.max()) < 0.1:
        raise RuntimeError(
            'instanced draw ignored draw-local injection: '
            f'changed={instanced_changed} max={instanced_diff.max()}')
    if instanced_left < 1000 or instanced_right < 1000:
        raise RuntimeError(
            'instanced injection did not cover two visible regions: '
            f'left={instanced_left} right={instanced_right}')
    instanced_clear_residual = float(np.abs(instanced_clear - instanced_base).max())
    if instanced_clear_residual > 1e-6:
        raise RuntimeError(
            'instanced injection clear did not restore native baseline: '
            f'max={instanced_clear_residual}')
    instanced_re = re.compile(
        r'INSTANCED_DRAW: frame=(\d+) model=(\S+) instances=(\d+) meshes=(\d+)')
    instanced_trace_count = 0
    for label in ('instanced_base', 'instanced_injected', 'instanced_clear'):
        log = (out / label / 'renderer.log').read_text()
        matches = instanced_re.findall(log)
        if not matches:
            raise RuntimeError(f'{label}: instanced submission trace missing')
        if not any(int(instances) == 2 and int(meshes) >= 1
                   for _frame, _model, instances, meshes in matches):
            raise RuntimeError(
                f'{label}: instanced trace did not prove cardinality: {matches[-1]}')
        instanced_trace_count += len(matches)
    off_log = (out / 'instanced_off' / 'renderer.log').read_text()
    if instanced_re.findall(off_log):
        raise RuntimeError('non-instanced control emitted an instanced draw trace')

    glb_index_bounds = glb_index_bounds_check(
        binary, out / 'glb_index_bounds')

    (out / 'fix_contract_report.json').write_text(json.dumps({
        'albedo_changed': albedo_changed,
        'normal_changed': normal_changed,
        'injection_changed': int((injection_diff.max(axis=2) > 1e-5).sum()),
        'injection_clear_max_residual': float(np.abs(cleared - baseline).max()),
        'injection_reload_max_residual': float(np.abs(reloaded - baseline).max()),
        'normal_injection': normal_injection_metrics,
        'instanced_injection_changed': instanced_changed,
        'instanced_injection_left': instanced_left,
        'instanced_injection_right': instanced_right,
        'instanced_injection_max': float(instanced_diff.max()),
        'instanced_clear_max_residual': instanced_clear_residual,
        'instanced_trace_count': instanced_trace_count,
        'instanced_control_trace_count': 0,
        'glb_index_bounds': glb_index_bounds,
        'obj_centers': [c.tolist() for c in centers],
        'planar_toggle_upper': upper, 'planar_toggle_lower': lower,
        'planar_obj_direct': [direct_red, direct_green],
        'planar_obj_mirror': [mirror_red, mirror_green],
    }, indent=2) + '\n')
    print('MODEL_MATERIAL_FIX_CHECK: PASS', {
        'albedo_changed': albedo_changed, 'normal_changed': normal_changed,
        'injection_changed': int((injection_diff.max(axis=2) > 1e-5).sum()),
        'normal_injection': normal_injection_metrics,
        'instanced_injection_changed': instanced_changed,
        'instanced_injection_regions': [instanced_left, instanced_right],
        'instanced_clear_residual': instanced_clear_residual,
        'instanced_trace_count': instanced_trace_count,
        'glb_index_bounds': glb_index_bounds,
        'obj_centers': [c.tolist() for c in centers],
        'planar_toggle': [upper, lower],
        'planar_obj': [[direct_red, direct_green], [mirror_red, mirror_green]]})
if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--binary', type=Path, default=audit.ROOT/'build/gX_build')
    parser.add_argument('--out', type=Path, default=Path('/tmp/opencode/glb_maps'))
    parser.add_argument('--emissive-tail', action='store_true')
    parser.add_argument('--textureless', action='store_true')
    parser.add_argument('--injection', action='store_true')
    parser.add_argument('--surface-case', choices=('factor', 'normal', 'metalness',
                        'roughness', 'ao', 'metalness_factor', 'roughness_factor'))
    args = parser.parse_args()
    cases = [('albedo', {}), ('emissive_tail', {'emissive_tail': True}),
             ('textureless', {'textureless': True}), ('injection', {'injection': True}),
             ('surface_factor', {'surface_case': 'factor'})]
    if args.surface_case:
        cases = ([('surface_factor', {'surface_case': 'factor'})]
                 if args.surface_case == 'factor' else [])
    elif args.emissive_tail or args.textureless or args.injection:
        cases = [('selected', {'emissive_tail': args.emissive_tail,
                  'textureless': args.textureless, 'injection': args.injection})]
    failures = []
    with audit.settings_preserved():
        native_mapping(args.out.resolve()/'native')
        native_uploads(args.out.resolve()/'native_uploads')
        for name, flags in cases:
            try:
                checks(args.binary.resolve(), args.out.resolve()/name, **flags)
            except Exception as error:
                failures.append(name+': '+str(error))
        if not (args.emissive_tail or args.textureless or args.injection) \
                and args.surface_case in (None, 'factor'):
            try:
                large_material_surface_check(args.binary.resolve(),
                    args.out.resolve()/'large_material_surface')
            except Exception as error:
                failures.append('large_material_surface: '+str(error))
        #ai: run per-map A/B fixtures in the regular gate and in a selected case.
        map_cases = ((args.surface_case,) if args.surface_case in
                     ('normal', 'metalness', 'roughness', 'ao',
                      'metalness_factor', 'roughness_factor') else
                     ('normal', 'metalness', 'roughness', 'ao',
                      'metalness_factor', 'roughness_factor')
                     if not (args.emissive_tail or args.textureless or args.injection
                             or args.surface_case) else ())
        for surface_case in map_cases:
            try:
                surface_material_check(args.binary.resolve(),
                    args.out.resolve()/('surface_'+surface_case), surface_case)
            except Exception as error:
                failures.append('surface_'+surface_case+': '+str(error))
        if not (args.emissive_tail or args.textureless or args.injection
                or args.surface_case):
            try:
                opacity_check(args.binary.resolve(), args.out.resolve()/'opacity')
                opacity_check(args.binary.resolve(), args.out.resolve()/'opacity_blended', model_blending=True)
            except Exception as error:
                failures.append('opacity: '+str(error))
    if failures:
        raise RuntimeError('\n'.join(failures))
