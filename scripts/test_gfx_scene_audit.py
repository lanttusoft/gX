#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the GFX scene audit: GLB node/transform bounds,
#   material/shadow/reflection classification, overlap kinds, missing assets,
#   light/camera containment, decal/emitter/water objects and deterministic
#   reports. Designed synthetic cubes give exact pair assertions.
"""Unit tests for the GFX editor scene classifier/overlap detector."""

import base64
import json
from pathlib import Path
import struct
import tempfile
import unittest

import gfx_scene_audit as audit


ROOT = Path(__file__).resolve().parents[1]
CUBE = "resources/model/primitive/cube.glb"
TEAPOT = "resources/model/teapot.glb"


def model(path=CUBE, pos=(0.0, 0.0, 0.0), scale=(1.0, 1.0, 1.0),
          rotation=(0.0, 0.0, 0.0), **params):
    defaults = {
        "enableAlphaTest": False,
        "alphaCutoff": 0.5,
        "enableBlending": False,
        "blendOpacity": 0.5,
        "enableRefraction": False,
        "usePBR": False,
        "emissiveFactor": 0.0,
        "instanceCount": 0,
        "enableReflections": False,
        "receiveSSR": True,
        "planarReflection": False,
        "nonPlanarReflection": False,
        "mirrorPair": 0,
        "excludeFromPlanarCapture": False,
        "reflectionPlaneHeight": -1.0,
        "reflectionNormal": [0.0, 1.0, 0.0],
        "reflectionPlaneFollowsModel": False,
    }
    defaults.update(params)
    return {"path": path, "params": {
        "pos": list(pos), "scale": list(scale), "rotation": list(rotation),
        **defaults}}


def light(light_type=1, pos=(0.0, 0.0, 0.0), cast_shadows=True):
    return {"type": light_type, "pos": list(pos), "brightness": 1.0,
            "castShadows": cast_shadows}


def scene(models=(), lights=(), camera=None, decals=(), emitters=(),
          water=None, quality=1):
    document = {
        "name": "fixture",
        "state": {"shaderQuality": quality},
        "models": list(models),
        "lights": list(lights),
    }
    if camera is not None:
        document["camera"] = {"position": list(camera),
                              "target": [0.0, 0.0, 0.0],
                              "up": [0.0, 1.0, 0.0], "fovy": 60.0}
    if decals:
        document["decals"] = list(decals)
    if emitters:
        document["particles"] = {"emitters": list(emitters)}
    if water is not None:
        document["water"] = dict(water)
    return document


def report(document):
    return audit.audit(document, "fixture", ROOT)


def kinds(result):
    return [item["kind"] for item in result["findings"]]


class BoundsTests(unittest.TestCase):
    #ai: the repaired teapot bakes its node rotation, so local Y is height.
    def test_glb_world_bounds_are_reported(self):
        result = report(scene([model(TEAPOT)]))
        item = result["objects"][0]
        self.assertTrue(item["bounds_valid"])
        self.assertAlmostEqual(item["aabb_min"][1], 0.0, places=3)
        self.assertAlmostEqual(item["aabb_max"][1], 3.13, places=3)
        self.assertAlmostEqual(item["aabb_min"][0], -2.95, places=3)
        self.assertAlmostEqual(item["aabb_max"][0], 3.434, places=3)

    def test_scene_rotation_expands_the_world_aabb(self):
        result = report(scene([model(rotation=(0.0, 45.0, 0.0))]))
        item = result["objects"][0]
        self.assertAlmostEqual(item["aabb_min"][0], -2 ** 0.5, places=3)
        self.assertAlmostEqual(item["aabb_max"][0], 2 ** 0.5, places=3)
        self.assertAlmostEqual(item["aabb_min"][1], -1.0, places=3)
        self.assertAlmostEqual(item["aabb_max"][2], 2 ** 0.5, places=3)

    def test_gltf_parent_hierarchy_and_missing_minmax(self):
        positions = [
            (x, y, z) for x in (-1.0, 1.0)
            for y in (-1.0, 1.0) for z in (-1.0, 1.0)
        ]
        payload = b"".join(struct.pack("<3f", *point)
                           for point in positions)
        document = {
            "asset": {"version": "2.0"},
            "buffers": [{
                "byteLength": len(payload),
                "uri": "data:application/octet-stream;base64,"
                       + base64.b64encode(payload).decode("ascii"),
            }],
            "bufferViews": [{"buffer": 0, "byteOffset": 0,
                             "byteLength": len(payload)}],
            "accessors": [{"bufferView": 0, "componentType": 5126,
                           "count": len(positions), "type": "VEC3"}],
            "meshes": [{"primitives": [{"attributes": {"POSITION": 0},
                                        "mode": 4}]}],
            "nodes": [
                {"children": [1], "translation": [10.0, 0.0, 0.0],
                 "scale": [2.0, 2.0, 2.0]},
                {"mesh": 0, "translation": [0.0, 1.0, 0.0]},
            ],
            "scenes": [{"nodes": [0]}],
            "scene": 0,
        }
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "nested.gltf"
            path.write_text(json.dumps(document), encoding="utf-8")
            result = report(scene([model(str(path))]))
        item = result["objects"][0]
        self.assertTrue(item["bounds_valid"])
        self.assertEqual(item["aabb_min"], [8.0, 0.0, -2.0])
        self.assertEqual(item["aabb_max"], [12.0, 4.0, 2.0])

    def test_obj_vertex_bounds_and_triangles(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "tri.obj"
            path.write_text(
                "v -1 0 2\nv 3 4 2\nv 3 0 -2\n"
                "f 1 2 3\nf 1 2 3\n", encoding="utf-8")
            result = report(scene([model(str(path))]))
        item = result["objects"][0]
        self.assertTrue(item["bounds_valid"])
        self.assertEqual(item["aabb_min"], [-1.0, 0.0, -2.0])
        self.assertEqual(item["aabb_max"], [3.0, 4.0, 2.0])
        self.assertEqual(item["triangles"], 2)

    def test_engine_layout_srt_matches_multi_axis_rotation(self):
        result = report(scene([model(
            pos=(1.0, 2.0, 3.0), scale=(2.0, 1.0, 0.5),
            rotation=(20.0, 30.0, 40.0))]))
        item = result["objects"][0]
        expected_min = [-1.133498, 0.076089, 1.393553]
        expected_max = [3.133498, 3.923911, 4.606447]
        for got, expected in zip(item["aabb_min"], expected_min):
            self.assertAlmostEqual(got, expected, places=5)
        for got, expected in zip(item["aabb_max"], expected_max):
            self.assertAlmostEqual(got, expected, places=5)

    def test_scene_scale_and_translation(self):
        result = report(scene([model(pos=(5.0, 2.0, -1.0),
                                     scale=(2.0, 3.0, 4.0))]))
        item = result["objects"][0]
        self.assertEqual(item["aabb_min"], [3.0, -1.0, -5.0])
        self.assertEqual(item["aabb_max"], [7.0, 5.0, 3.0])
        self.assertEqual(item["triangles"], 12)


class ClassificationTests(unittest.TestCase):
    def test_material_classes_and_shadow_caster(self):
        cases = [
            (model(), ["opaque"], True),
            (model(enableAlphaTest=True, alphaCutoff=0.3),
             ["alpha-test"], True),
            (model(enableBlending=True, blendOpacity=0.4),
             ["blended"], False),
            (model(enableRefraction=True), ["refractive"], False),
            (model(usePBR=True, emissiveFactor=2.0),
             ["pbr", "emissive"], True),
        ]
        for entry, classes, caster in cases:
            with self.subTest(classes=classes):
                item = report(scene([entry]))["objects"][0]
                self.assertEqual(item["material_classes"], classes)
                self.assertEqual(item["shadow_caster"], caster)
                self.assertEqual(item["post_capture"], not caster)

    def test_low_quality_refraction_casts_an_opaque_shadow(self):
        item = report(scene([model(enableRefraction=True)],
                            quality=0))["objects"][0]
        self.assertTrue(item["shadow_caster"])
        self.assertFalse(item["post_capture"])

    def test_engine_defaults_for_absent_optional_fields(self):
        entry = model(enableBlending=True, planarReflection=True)
        for key in ("blendOpacity", "receiveSSR", "reflectionPlaneHeight"):
            del entry["params"][key]
        result = report(scene([entry]))
        item = result["objects"][0]
        self.assertIn("blended", item["material_classes"])
        self.assertFalse(item["shadow_caster"])
        self.assertIn("ssr-receiver", item["reflection_roles"])
        self.assertAlmostEqual(item["reflection_plane"]["height"], -1.0)
        document = scene([model(enableRefraction=True)])
        del document["state"]
        item = report(document)["objects"][0]
        self.assertTrue(item["shadow_caster"])
        self.assertFalse(item["post_capture"])

    def test_reflection_roles(self):
        item = report(scene([model(
            planarReflection=True, receiveSSR=True,
            enableReflections=True, nonPlanarReflection=True,
            mirrorPair=1, excludeFromPlanarCapture=True,
            reflectionPlaneFollowsModel=True)]))["objects"][0]
        self.assertEqual(item["reflection_roles"], [
            "planar-receiver", "ssr-receiver", "environment-receiver",
            "non-planar-receiver", "mirror-pair",
            "excluded-from-planar-capture", "plane-follows-model",
        ])

    def test_scene_object_kinds_are_classified(self):
        document = scene(
            [model()],
            [light()],
            camera=(0.0, 2.0, 8.0),
            decals=[{"pos": [1.0, 0.0, 0.0],
                     "normal": [0.0, 1.0, 0.0], "size": 1.5,
                     "alpha": 0.8, "textureIndex": 2}],
            emitters=[{"pos": [0.0, 1.0, 0.0], "active": True,
                       "emitRate": 12.0, "life": 2.0, "speed": 1.0}],
            water={"poolHalfSize": 5.0, "poolCenter": [2.0, 3.0],
                   "planeHeight": 0.5, "sceneRefractionEnabled": True})
        result = report(document)
        self.assertEqual(result["summary"]["objects"], 6)
        self.assertEqual(result["summary"]["models"], 1)
        self.assertEqual(result["summary"]["lights"], 1)
        self.assertEqual(result["summary"]["cameras"], 1)
        self.assertEqual(result["summary"]["decals"], 1)
        self.assertEqual(result["summary"]["emitters"], 1)
        self.assertEqual(result["summary"]["water"], 1)
        water = next(item for item in result["objects"]
                     if item["kind"] == "water")
        self.assertEqual(water["position"], [2.0, 0.5, 3.0])
        self.assertEqual(water["aabb_min"], [-3.0, 0.5, -2.0])
        self.assertEqual(water["aabb_max"], [7.0, 0.5, 8.0])
        self.assertTrue(water["refraction"])


class OverlapTests(unittest.TestCase):
    def test_partial_overlap_is_medium(self):
        result = report(scene([model(), model(pos=(1.0, 0.0, 0.0))]))
        finding = result["findings"][0]
        self.assertEqual(finding["kind"], "model-overlap")
        self.assertEqual(finding["severity"], "medium")
        volume = float(finding["detail"].split("volume ")[1].split(" depth=")[0])
        self.assertAlmostEqual(volume, 4.0, places=4)

    def test_touching_boxes_do_not_overlap(self):
        result = report(scene([model(), model(pos=(2.0, 0.0, 0.0))]))
        self.assertEqual(result["findings"], [])

    def test_transparent_intersection_is_high(self):
        result = report(scene([
            model(enableBlending=True, blendOpacity=0.5),
            model(pos=(1.0, 0.0, 0.0), enableBlending=True,
                  blendOpacity=0.5),
        ]))
        self.assertEqual(kinds(result), ["transparent-intersection"])
        self.assertEqual(result["findings"][0]["severity"], "high")

    def test_contained_model_is_low(self):
        result = report(scene([
            model(scale=(4.0, 4.0, 4.0)),
            model(scale=(0.5, 0.5, 0.5)),
        ]))
        self.assertEqual(kinds(result), ["contained-model"])
        self.assertEqual(result["findings"][0]["severity"], "low")

    def test_identical_placement_is_duplicate(self):
        result = report(scene([model(), model()]))
        self.assertEqual(kinds(result), ["duplicate-placement"])
        self.assertEqual(result["findings"][0]["severity"], "low")

    def test_missing_asset_skips_spatial_checks(self):
        result = report(scene([
            model("resources/model/does-not-exist.glb"),
            model(),
        ]))
        self.assertEqual(kinds(result), ["missing-model-asset"])
        self.assertEqual(result["summary"]["high"], 1)
        self.assertEqual(result["warnings"], ["model[0]:does-not-exist.glb: "
                             "model asset unavailable: "
                             "resources/model/does-not-exist.glb"])


class FindingTests(unittest.TestCase):
    def test_alpha_cutoff_instance_count_and_reflection_normal(self):
        result = report(scene([model(
            enableAlphaTest=True, alphaCutoff=1.5, instanceCount=65,
            planarReflection=True, reflectionNormal=[0.0, 0.0, 0.0])]))
        self.assertIn("alpha-cutoff-range", kinds(result))
        self.assertIn("instance-count-clamped", kinds(result))
        self.assertIn("reflection-normal-zero", kinds(result))

    def test_zero_scale_and_non_finite_transform(self):
        result = report(scene([model(scale=(1.0, 0.0, 1.0))]))
        self.assertIn("zero-scale", kinds(result))
        result = report(scene([model(pos=(0.0, float("nan"), 0.0))]))
        self.assertIn("non-finite-transform", kinds(result))
        self.assertFalse(result["objects"][0]["transform_finite"])
        self.assertTrue(result["objects"][0]["bounds_valid"] is False)

    def test_point_light_inside_caster_is_reported(self):
        result = report(scene([model()], [light(1, (0.0, 0.0, 0.0))]))
        self.assertEqual(kinds(result), ["light-enclosed-by-caster"])
        self.assertEqual(result["findings"][0]["severity"], "low")

    def test_legacy_string_light_types_are_classified(self):
        result = report(scene([model()], [
            {"type": "directional", "pos": [0.0, 0.0, 0.0],
             "brightness": 1.0, "castShadows": True},
            {"type": "point", "pos": [0.0, 0.0, 0.0],
             "brightness": 1.0, "castShadows": False},
        ]))
        self.assertEqual(result["objects"][1]["type"], 0)
        self.assertEqual(result["objects"][2]["type"], 1)
        self.assertEqual(result["findings"], [])

    def test_directional_or_shadowless_light_is_ignored(self):
        result = report(scene([model()], [
            light(0, (0.0, 0.0, 0.0)),
            light(1, (0.0, 0.0, 0.0), cast_shadows=False),
        ]))
        self.assertEqual(result["findings"], [])

    def test_camera_inside_model_is_reported(self):
        result = report(scene([model()], camera=(0.0, 0.0, 0.0)))
        self.assertEqual(kinds(result), ["camera-inside-model"])

    def test_multi_plane_and_planar_ssr(self):
        result = report(scene([
            model(planarReflection=True, reflectionPlaneHeight=0.0),
            model(pos=(5.0, 0.0, 0.0), planarReflection=True,
                  reflectionPlaneHeight=2.0, receiveSSR=True),
        ]))
        self.assertNotIn("multi-plane-planar", kinds(result))
        self.assertIn("planar-receiver-ssr", kinds(result))

    def test_planar_budget_matches_engine(self):
        source = (ROOT / "src/renderer/gfx/reflection.h").read_text()
        self.assertIn("#define GFX_PLANAR_MAX 6", source)
        self.assertEqual(audit.MAX_PLANAR_PLANES, 6)

    def test_multi_plane_budget_overflow_is_reported(self):
        result = report(scene([
            model(pos=(float(index) * 5.0, 0.0, 0.0),
                  planarReflection=True,
                  reflectionPlaneHeight=float(index))
            for index in range(7)
        ]))
        self.assertIn("multi-plane-planar", kinds(result))
        finding = [item for item in result["findings"]
                   if item["kind"] == "multi-plane-planar"][0]
        self.assertIn("6-plane capture budget", finding["detail"])

    def test_mirror_pair_count(self):
        result = report(scene([model(mirrorPair=1)]))
        self.assertIn("mirror-pair-count", kinds(result))
        result = report(scene([model(mirrorPair=1),
                               model(pos=(5.0, 0.0, 0.0), mirrorPair=2)]))
        self.assertNotIn("mirror-pair-count", kinds(result))
        for tags in ((1, 1), (2, 2), (1, 1, 2), (1, 2, 2)):
            result = report(scene([
                model(pos=(float(index) * 5.0, 0.0, 0.0), mirrorPair=tag)
                for index, tag in enumerate(tags)
            ]))
            self.assertIn("mirror-pair-count", kinds(result), tags)

    def test_decal_and_emitter_diagnostics(self):
        result = report(scene(
            decals=[{"pos": [0.0, 0.0, 0.0], "normal": [0.0, 0.0, 0.0],
                     "size": 0.0}],
            emitters=[{"pos": [0.0, 0.0, 0.0], "active": True,
                       "emitRate": 0.0}]))
        self.assertIn("decal-size", kinds(result))
        self.assertIn("decal-normal-zero", kinds(result))
        self.assertIn("emitter-zero-rate", kinds(result))


class ReportTests(unittest.TestCase):
    def test_json_and_markdown_are_deterministic(self):
        document = scene([model()], [light()])
        first = report(document)
        second = report(document)
        self.assertEqual(audit.render_json(first), audit.render_json(second))
        self.assertEqual(audit.render_markdown(first),
                         audit.render_markdown(second))
        text = audit.render_markdown(first)
        self.assertIn("GFX scene audit", text)
        self.assertIn("model[0]:cube.glb", text)
        self.assertIn("## Limits", text)

    def test_v2_header_body_is_unwrapped(self):
        source = ROOT / "resources" / "tools" / "gfx_editor.json"
        body = json.loads(source.read_text(encoding="utf-8"))
        document = {
            "format": "gx.preset",
            "version": 2,
            "header": {"name": "v2 wrapper",
                       "description": "header metadata"},
            "comments": ["one"],
            "body": body,
        }
        result = audit.audit(document, source, source.parent)
        self.assertEqual(result["name"], "v2 wrapper")
        self.assertEqual(result["summary"]["models"], 9)
        self.assertEqual(result["summary"]["lights"], 4)

    def test_real_editor_preset_is_a_clean_scene(self):
        source = ROOT / "resources" / "tools" / "gfx_editor.json"
        document = json.loads(source.read_text(encoding="utf-8"))
        result = audit.audit(document, source, source.parent)
        self.assertEqual(result["summary"]["models"], 9)
        self.assertEqual(result["summary"]["lights"], 4)
        self.assertEqual(result["summary"]["high"], 0)
        self.assertEqual(result["summary"]["warnings"], 0)
        self.assertEqual(result["summary"]["unbounded_models"], 0)
        self.assertTrue(all(item["bounds_valid"] for item in result["objects"]
                            if item["kind"] == "model"))


if __name__ == "__main__":
    unittest.main()
