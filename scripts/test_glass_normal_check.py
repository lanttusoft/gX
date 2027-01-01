#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.
# ai: display-free controls for the glass normal-fixture gate.
import ast
from concurrent.futures import ThreadPoolExecutor as RealPool
import contextlib
import hashlib
import io
import json
import os
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
import numpy as np
from PIL import Image
import glass_normal_check as check

EXPECTED_CASE_ORDER = ("no_map", "smudge", "imperfection", "smudge_repeat")
EXPECTED_CASES = (
    ("no_map", None),
    ("smudge", check.SMUDGE),
    ("imperfection", check.IMPERFECTION),
    ("smudge_repeat", check.SMUDGE),
)
HOOK_KEYS = (
    "GX_GL_MESSAGE_EXPORT",
    "GX_DUMP_SHADER",
    "GX_MATH_DUMP",
    "GX_PROFILE_TRACE",
    "GX_PROFILE_TRACE_EVENTS",
    "GX_THEME",
    "GX_ASSERT_FATAL",
    "GX_FORCE_BACKEND_FAIL",
    "GX_FRAME_WATCHDOG_MS",
    "GX_FRAME_WATCHDOG_ABORT",
    "GX_HIZ_DUMP",
    "GX_LABEL_DUMP",
    "GX_PROFILE_DUMP",
    "GX_REFLECTION_DEBUG",
    "GX_RAW_OUTPUT",
    "GX_RUN_TESTS",
    "GX_NO_TEXTURE_DDS",
    "GX_GLASS_TEST_MOVE",
    "GX_GTAO",
)
DIGEST = "24a28f078226cadd092647fb14b224eaaddcf02f4dff9731429e1af5e604660a"


def norm(n):
    if isinstance(n, ast.AST):
        return (
            type(n).__name__,
            tuple(
                (a, norm(b))
                for a, b in ast.iter_fields(n)
                if b is not None and not (isinstance(b, list) and not b)
            ),
        )
    if isinstance(n, list):
        return tuple(norm(x) for x in n)
    return n if isinstance(n, (str, int, float, bool)) or n is None else str(n)


def digest(src):
    return hashlib.sha256(
        json.dumps(
            [norm(n) for n in ast.parse(src).body],
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


def replace_fn(src, name, old, new):
    if "." in name:
        cls, meth = name.split(".", 1)
        start = src.index(f"    def {meth}(", src.index(f"class {cls}:"))
        cands = [
            i
            for i in (
                src.find("\n    def ", start + 1),
                src.find("\ndef ", start + 1),
                src.find("\nclass ", start + 1),
            )
            if i != -1
        ]
        end = min(cands) if cands else len(src)
    else:
        start = src.index(f"def {name}(")
        nx = src.find("\ndef ", start + 1)
        end = len(src) if nx == -1 else nx
    block = src[start:end]
    assert old in block, (name, old)
    return src[:start] + block.replace(old, new, 1) + src[end:]


def images():
    base = np.zeros((64, 64, 3), dtype=np.float32)
    sm = base.copy()
    sm.reshape(-1, 3)[0:1100, 0] = 5.0
    imp = base.copy()
    imp.reshape(-1, 3)[1100:2400, 1] = 4.0
    both = base.copy()
    both.reshape(-1, 3)[0:1100, 0] = 5.0
    both.reshape(-1, 3)[2300:3500, 2] = 5.0
    return {
        "no_map": base,
        "smudge": sm,
        "imperfection": imp,
        "smudge_repeat": sm.copy(),
    }


class FakePool:
    def __init__(
        self, events=None, results=None, close_error=None, submit_error=None
    ):
        self.events = [] if events is None else events
        self.results = {} if results is None else results
        self.close_error = close_error
        self.submit_error = submit_error
        self.submissions = []
        self.result_keys = []
        self.closed = []

    def submit(self, key, function, *args, **kwargs):
        if key == self.submit_error:
            raise RuntimeError("submit failed")
        self.submissions.append((key, function, args, kwargs))
        self.events.append(("submit", key))

    def result(self, key):
        self.result_keys.append(key)
        self.events.append(("result", key))
        v = self.results[key]
        if isinstance(v, BaseException):
            raise v
        return v

    def close(self, cancel=False):
        self.closed.append(cancel)
        self.events.append(("close", cancel))
        if self.close_error is not None:
            raise self.close_error


class FixtureMetricTests(unittest.TestCase):
    def test_fixture_injects_generated_map_and_clears_none(self):
        d = check.fixture(check.SMUDGE)
        refractive = [
            m for m in d["models"] if m["params"].get("enableRefraction")
        ]
        self.assertEqual(len(refractive), 1)
        ref = refractive[0]
        self.assertEqual(d["textures"], [{"path": check.SMUDGE}])
        self.assertEqual(ref["params"]["injectedNormalMapID"], 0)
        self.assertEqual(ref["params"]["normalMapFactor"], 1.0)
        self.assertEqual(ref["params"]["normalMapScale"], [6.0, 6.0])
        for k in (
            "ENABLE_SHADOWS",
            "ENABLE_SSR",
            "ENABLE_TAA",
            "ENABLE_SSAO",
            "ENABLE_BLOOM",
        ):
            self.assertIs(d["state"][k], False)
        e = check.fixture(None)
        refractive_none = [
            m for m in e["models"] if m["params"].get("enableRefraction")
        ]
        self.assertEqual(len(refractive_none), 1)
        ref = refractive_none[0]
        self.assertEqual(e["textures"], [])
        self.assertEqual(ref["params"]["injectedNormalMapID"], -1)

    def test_fixture_copies_source(self):
        src, idx = check.glass_fixture()
        before = json.loads(json.dumps(src))
        with mock.patch.object(
            check, "glass_fixture", return_value=(src, idx)
        ):
            a = check.fixture(check.SMUDGE)
            b = check.fixture(None)
        a["state"]["ENABLE_SSR"] = True
        a["models"][idx]["params"]["normalMapScale"] = [1.0, 1.0]
        self.assertEqual(json.loads(json.dumps(src)), before)
        self.assertIsNot(a, b)
        self.assertEqual(
            b["models"][idx]["params"]["normalMapScale"], [6.0, 6.0]
        )

    def test_compare_and_requires(self):
        a = np.zeros((4, 5, 3), dtype=np.float32)
        b = a.copy()
        b[0, 0] = (3.0, 0, 0)
        b[1, 1] = (1.0, 0, 0)
        m = check.compare(a, b)
        self.assertEqual(m["max"], 3.0)
        self.assertEqual(m["changed_2"], 1)
        self.assertEqual(set(m), {"max", "mean", "changed_2"})
        self.assertAlmostEqual(m["mean"], 4 / 60)
        check.require_change("ok", {"max": 1.0, "changed_2": 1000}, 1000)
        with self.assertRaisesRegex(RuntimeError, "too small"):
            check.require_change("s", {"max": 0.9, "changed_2": 1000}, 1000)
        with self.assertRaisesRegex(RuntimeError, "too small"):
            check.require_change("s", {"max": 1.0, "changed_2": 999}, 1000)
        twice = a.copy()
        twice[0, 0, :] = 2.0
        self.assertEqual(check.compare(a, twice)["changed_2"], 0)
        above = twice.copy()
        above[0, 0, :] = 2.001
        self.assertEqual(check.compare(a, above)["changed_2"], 1)
        with self.assertRaisesRegex(RuntimeError, "too small"):
            check.require_change("delta", {"max": 2.0, "changed_2": 499}, 500)
        check.require_change("delta", {"max": 1.0, "changed_2": 500}, 500)
        check.require_exact("e", {"max": 0.0, "changed_2": 0})
        with self.assertRaisesRegex(RuntimeError, "not exact"):
            check.require_exact("r", {"max": 0.0, "changed_2": 1})
        with self.assertRaisesRegex(RuntimeError, "too small"):
            check.require_change("s", {"max": 0.5, "changed_2": 1000}, 1000)
        with self.assertRaisesRegex(RuntimeError, "too small"):
            check.require_change("s", {"max": 1.0, "changed_2": 999}, 1000)
        with self.assertRaisesRegex(RuntimeError, "not exact"):
            check.require_exact("r", {"max": 1.0, "changed_2": 0})
        with self.assertRaisesRegex(RuntimeError, "size mismatch"):
            check.compare(a, np.zeros((4, 4, 3), dtype=np.float32))


class PoolEnvCaptureTests(unittest.TestCase):
    def test_pool(self):
        barrier = threading.Barrier(2)
        calls = {}

        def fake(tag, x=0):
            calls[tag] = x
            barrier.wait(5)
            return tag

        with check.ScenarioPool(jobs=2) as p:
            p.submit("a", fake, "a")
            p.submit("b", fake, "b", x=2)
            self.assertEqual(p.result("b"), "b")
            self.assertEqual(p.result("a"), "a")
        self.assertEqual(calls, {"a": 0, "b": 2})
        with mock.patch.object(check, "ThreadPoolExecutor") as ec:
            p = check.ScenarioPool()
            self.assertEqual(p.jobs, check.PARALLEL_JOBS)
            self.assertFalse(p.__exit__(None, None, None))
            ec.return_value.shutdown.assert_called_once_with(
                wait=True, cancel_futures=False
            )
            ec.assert_called_once_with(max_workers=check.PARALLEL_JOBS)
        with mock.patch.object(check, "ThreadPoolExecutor") as ec:
            clamped = check.ScenarioPool(jobs=0)
            ec.assert_called_once_with(max_workers=1)
            self.assertEqual(clamped.jobs, 1)
            clamped.close()
        keyed = check.ScenarioPool()
        try:
            keyed.submit("same", lambda: "ok")
            with self.assertRaisesRegex(
                ValueError, "duplicate scenario key: same"
            ):
                keyed.submit("same", lambda: "ok")
            with self.assertRaisesRegex(KeyError, "unknown scenario key"):
                keyed.result("missing")
            self.assertEqual(keyed.result("same"), "ok")
        finally:
            keyed.close()
        started = threading.Event()
        release = threading.Event()
        ran = []

        def first():
            started.set()
            release.wait(5)
            ran.append("first")

        def queued():
            ran.append("queued")

        p = check.ScenarioPool(jobs=1)
        p.submit("f", first)
        self.assertTrue(started.wait(5))
        p.submit("q", queued)
        p._futures["q"].add_done_callback(lambda _: release.set())
        p.close(cancel=True)
        self.assertEqual(ran, ["first"])
        started = threading.Event()
        release = threading.Event()
        done = threading.Event()

        def work():
            started.set()
            release.wait(5)
            done.set()

        class W:
            def __init__(self, **kw):
                self.r = RealPool(**kw)
                self.calls = []

            def submit(self, *a, **k):
                return self.r.submit(*a, **k)

            def shutdown(self, wait=True, cancel_futures=False):
                self.calls.append((wait, cancel_futures))
                if len(self.calls) == 1:
                    raise KeyboardInterrupt("stop")
                return self.r.shutdown(
                    wait=wait, cancel_futures=cancel_futures
                )

        made = []
        with mock.patch.object(
            check,
            "ThreadPoolExecutor",
            side_effect=lambda **k: (made.append(W(**k)) or made[-1]),
        ):
            p = check.ScenarioPool(jobs=1)
            p.submit("w", work)
            self.assertTrue(started.wait(5))
            t = threading.Timer(0.05, release.set)
            t.start()
            try:
                with self.assertRaisesRegex(KeyboardInterrupt, "stop"):
                    p.close()
            finally:
                release.set()
                t.cancel()
        self.assertTrue(done.is_set())
        self.assertEqual(made[0].calls, [(True, False), (True, True)])
        batches = []
        timers = []
        real = check.wait_for_futures

        def iw(futs, *a, **k):
            batches.append(list(futs))
            if len(batches) == 1:
                raise KeyboardInterrupt("wait")
            t = threading.Timer(0.05, release.set)
            timers.append(t)
            t.start()
            return real(futs, *a, **k)

        started.clear()
        done.clear()
        release.clear()
        with mock.patch.object(check, "wait_for_futures", side_effect=iw):
            p = check.ScenarioPool(jobs=1)
            p.submit("w", work)
            self.assertTrue(started.wait(5))
            try:
                with self.assertRaisesRegex(KeyboardInterrupt, "wait"):
                    p.close()
            finally:
                release.set()
                [t.cancel() for t in timers]
        self.assertTrue(done.is_set())
        self.assertEqual(len(batches), 2)
        p = check.ScenarioPool()
        p.submit("s", lambda: 1)
        self.assertEqual(p.result("s"), 1)
        p.close()

    def test_env(self):
        ambient = {
            "GX_SCRIPT_STATE": "x",
            "GX_RUN_TESTS": "1",
            "GX_GLASS_TEST_MOVE": "1",
            "GX_GLASS_AMBIENT": "1",
            "GX_T_AMBIENT_HOOK": "1",
            "GX_MATERIAL_DEBUG_MODE": "x",
            "GX_PASS_DUMP": "/x",
            "GX_EDITOR_DEFAULT_SCENE": "1",
            "DISPLAY": ":1",
        }
        with mock.patch.dict(os.environ, ambient, clear=True):
            before = dict(os.environ)
            env = check.scenario_env(
                {"GX_FIXED_DT": "1", "GX_SCRIPT_STATE": None}
            )
            self.assertEqual(dict(os.environ), before)
        for k in (
            "GX_RUN_TESTS",
            "GX_GLASS_TEST_MOVE",
            "GX_GLASS_AMBIENT",
            "GX_T_AMBIENT_HOOK",
            "GX_MATERIAL_DEBUG_MODE",
            "GX_PASS_DUMP",
            "GX_EDITOR_DEFAULT_SCENE",
        ):
            self.assertNotIn(k, env)
        self.assertEqual(env["GX_FIXED_DT"], "1")
        self.assertEqual(env["GX_SCRIPT_STATE"], "0")
        self.assertEqual(env["GX_SKIP_TESTS"], "1")
        raw = dict(ambient)
        check.strip_scenario_hooks(raw)
        self.assertFalse(
            any(
                k.startswith(check.SCENARIO_HOOK_PREFIXES)
                or k in check.SCENARIO_HOOK_KEYS
                or (k.startswith("GX_") and k.endswith("_DUMP"))
                for k in raw
                if k != "GX_PASS_DUMP"
            )
        )

    def test_capture_and_case(self):
        with tempfile.TemporaryDirectory() as t:
            base = Path(t)
            out = base / "run"
            out.mkdir()
            shot = base / "s.png"
            rgba = np.zeros((8, 10, 4), dtype=np.uint8)
            for row in range(8):
                for column in range(10):
                    rgba[row, column] = (
                        row * 10 + 5,
                        column * 10 + 5,
                        (row * 20 + column * 3) % 256,
                        (row * 23 + column * 7) % 256,
                    )
            self.assertGreater(len(np.unique(rgba[..., 3])), 1)
            Image.fromarray(rgba, "RGBA").save(shot)
            expected = np.asarray(
                Image.open(shot).convert("RGB"), dtype=np.float32
            )
            self.assertEqual(expected.shape, (8, 10, 3))
            ambient = {"GX_RUN_TESTS": "1", "GX_SCRIPT_STATE": "x"}
            with mock.patch.dict(os.environ, ambient, clear=True):
                with mock.patch.object(
                    check.audit,
                    "run_scene",
                    return_value=SimpleNamespace(
                        stdout="\x1b[32mGLASS — log\x1b[0m\n"
                    ),
                ) as rs:
                    with mock.patch.object(
                        check.audit, "newest_shot", return_value=shot
                    ) as ns:
                        with mock.patch.object(
                            check.audit,
                            "dock_viewport",
                            return_value=(2, 1, 6, 5),
                        ) as dv:
                            img, log = check.capture(
                                out,
                                "smudge",
                                {"a": 1},
                                base / "bin",
                                {"GX_AI_INPUT": "x"},
                            )
            self.assertEqual(img.shape, (5, 6, 3))
            self.assertEqual(img.dtype, np.float32)
            self.assertTrue(np.array_equal(img, expected[1:6, 2:8]))
            self.assertEqual(log, "GLASS — log\n")
            ns.assert_called_once_with(out / "smudge")
            dv.assert_called_once_with("GLASS — log\n", 10, 8)
            self.assertEqual(
                (out / "smudge" / "renderer.log").read_text(encoding="utf-8"),
                "GLASS — log\n",
            )
            self.assertEqual(
                (out / "smudge" / "input.json").read_text(encoding="utf-8"),
                json.dumps({"a": 1}),
            )
            kwargs = rs.call_args.kwargs
            self.assertEqual(rs.call_args.args[0], "--gfx")
            env = rs.call_args.args[1]
            self.assertEqual(kwargs["binary"], base / "bin")
            self.assertEqual(kwargs["width"], 1024)
            self.assertEqual(kwargs["height"], 768)
            self.assertEqual(kwargs["screenshot_dir"], out / "smudge")
            self.assertEqual(kwargs["frames"], 30)
            self.assertEqual(kwargs["shot_frame"], 30)
            self.assertEqual(kwargs["extra_args"], ("--gfx-editor",))
            self.assertEqual(env["GX_SCRIPT_STATE"], "0")
            self.assertEqual(env["GX_AI_INPUT"], "x")
            self.assertNotIn("GX_RUN_TESTS", env)
            self.assertEqual(kwargs["fps"], None)
            self.assertEqual(env["GX_FIXED_DT"], "0.0166666667")
            self.assertEqual(env["GX_DOCK_TRACE"], "1")
            self.assertEqual(
                env["GX_GFX_PRESET_LOAD"], str(out / "smudge" / "input.json")
            )
            with mock.patch.object(
                check.audit,
                "run_scene",
                return_value=SimpleNamespace(stdout="GL_INVALID_OPERATION\n"),
            ):
                with self.assertRaisesRegex(
                    RuntimeError, "water draw reported GL_INVALID_OPERATION"
                ):
                    check.capture(out, "bad", {}, base / "bin", {})
            with mock.patch.object(
                check, "capture", return_value=(img, log)
            ) as cap:
                with mock.patch.object(
                    check, "fixture", return_value={"f": 1}
                ):
                    self.assertIs(
                        check.capture_case(
                            out, "smudge", check.SMUDGE, base / "bin"
                        ),
                        img,
                    )
                self.assertEqual(
                    (out / "smudge.json").read_text(encoding="utf-8"),
                    json.dumps({"f": 1}),
                )
                self.assertEqual(
                    cap.call_args.args[4],
                    {
                        "GX_GFX_PRESET_LOAD": str(out / "smudge.json"),
                        "GX_AI_INPUT": "0.2 key 295 1",
                    },
                )
                self.assertEqual(
                    (out / "smudge.log").read_text(encoding="utf-8"), log
                )
            with mock.patch.object(
                check, "capture", side_effect=RuntimeError("capture failed")
            ):
                with self.assertRaisesRegex(RuntimeError, "capture failed"):
                    check.capture_case(
                        out, "failed", check.SMUDGE, base / "bin"
                    )
            self.assertFalse((out / "failed.log").exists())
            with self.assertRaises(FileExistsError):
                check.capture(out, "smudge", {}, base / "bin", {})


class OrchestrationTests(unittest.TestCase):
    def test_capture_cases_order_and_failures(self):
        with tempfile.TemporaryDirectory() as t:
            run = Path(t)
            binary = run / "bin"
            imgs = {k: v for k, v in images().items()}
            ev = []
            pool = FakePool(ev, imgs)
            with mock.patch.object(check, "ScenarioPool", return_value=pool):
                res = check.capture_cases(run, binary)
            self.assertEqual(list(res), list(EXPECTED_CASE_ORDER))
            for tag in EXPECTED_CASE_ORDER:
                self.assertIs(res[tag], imgs[tag])
            self.assertEqual(
                ev,
                [
                    *(("submit", t) for t in EXPECTED_CASE_ORDER),
                    *(("result", t) for t in EXPECTED_CASE_ORDER),
                    ("close", False),
                ],
            )
            self.assertEqual(
                pool.submissions,
                [
                    (tag, check.capture_case, (run, tag, normal, binary), {})
                    for tag, normal in EXPECTED_CASES
                ],
            )
            results = dict(imgs)
            results["smudge"] = RuntimeError("bad smudge")
            pool = FakePool([], results)
            with mock.patch.object(check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(RuntimeError, "bad smudge"):
                    check.capture_cases(run, binary)
            self.assertEqual(pool.closed, [True])
            results = dict(imgs)
            pool = FakePool([], results, submit_error="imperfection")
            with mock.patch.object(check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(RuntimeError, "submit failed"):
                    check.capture_cases(run, binary)
            self.assertEqual(pool.result_keys, ["no_map", "smudge"])
            self.assertEqual(pool.closed, [True])
            pool = FakePool([], imgs, close_error=OSError())
            err = io.StringIO()
            with mock.patch.object(check, "ScenarioPool", return_value=pool):
                with contextlib.redirect_stderr(err):
                    with self.assertRaisesRegex(RuntimeError, "OSError"):
                        check.capture_cases(run, binary)
            self.assertEqual(err.getvalue(), "")
            pool = FakePool(
                [], {"no_map": "x"}, close_error=OSError("close failed")
            )
            err = io.StringIO()
            with mock.patch.object(check, "ScenarioPool", return_value=pool):
                with contextlib.redirect_stderr(err):
                    with self.assertRaises(KeyError):
                        check.capture_cases(run, binary)
            self.assertEqual(
                err.getvalue(), "GLASS_NORMAL_CHECK: FAIL — close failed\n"
            )
            results = dict(imgs)
            results["no_map"] = RuntimeError("worker failed")
            pool = FakePool([], results, submit_error="imperfection")
            with mock.patch.object(check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(RuntimeError, "worker failed"):
                    check.capture_cases(run, binary)
            self.assertEqual(pool.result_keys, ["no_map"])
            self.assertEqual(pool.closed, [True])

            class InterruptPool(FakePool):
                def submit(self, key, function, *args, **kwargs):
                    if key == "smudge":
                        raise KeyboardInterrupt("submit interrupt")
                    return super().submit(key, function, *args, **kwargs)

            pool = InterruptPool([], imgs)
            with mock.patch.object(check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                    KeyboardInterrupt, "submit interrupt"
                ):
                    check.capture_cases(run, binary)
            self.assertEqual(pool.result_keys, [])
            self.assertEqual(pool.closed, [True])

    def invoke_checks(self, *, case_error=None, cmp_side=None, imgs=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        out = Path(tmp.name) / "out"
        binary = Path(tmp.name) / "b"
        image_map = images() if imgs is None else imgs
        calls = []

        def fake(run, b):
            calls.append((run, b))
            if case_error:
                raise case_error
            return image_map

        so, se = io.StringIO(), io.StringIO()
        stack = contextlib.ExitStack()
        stack.enter_context(
            mock.patch.object(check, "capture_cases", side_effect=fake)
        )
        if cmp_side:
            stack.enter_context(
                mock.patch.object(check, "compare", side_effect=cmp_side)
            )
        with stack:
            with contextlib.redirect_stdout(so), contextlib.redirect_stderr(
                se
            ):
                try:
                    r = check.checks(out, binary)
                    err = None
                except BaseException as e:
                    r = None
                    err = e
        return SimpleNamespace(
            result=r,
            error=err,
            stdout=so.getvalue(),
            stderr=se.getvalue(),
            out=out,
            binary=binary,
            calls=calls,
            images=image_map,
        )

    def test_checks_success_failure_report(self):
        r = self.invoke_checks()
        self.assertIsNone(r.error)
        self.assertEqual(r.stderr, "")
        run, b = r.calls[0]
        imgs = r.images
        m = {
            "smudge_vs_none": check.compare(imgs["smudge"], imgs["no_map"]),
            "imperfection_vs_none": check.compare(
                imgs["imperfection"], imgs["no_map"]
            ),
            "smudge_vs_imperfection": check.compare(
                imgs["smudge"], imgs["imperfection"]
            ),
            "repeat": check.compare(imgs["smudge"], imgs["smudge_repeat"]),
        }
        self.assertEqual(m["smudge_vs_none"]["changed_2"], 1100)
        self.assertEqual(m["imperfection_vs_none"]["changed_2"], 1300)
        self.assertEqual(m["smudge_vs_imperfection"]["changed_2"], 2400)
        self.assertEqual(
            (run / "report.json").read_text(encoding="utf-8"),
            json.dumps(m, indent=2) + "\n",
        )
        self.assertEqual(
            r.stdout,
            "GLASS_NORMAL_CHECK: PASS smudge=1100 px imperfection=13"
            "00 px map-delta=2400 px repeat exact\n",
        )
        base = {"max": 2.0, "mean": 0.5, "changed_2": 1200}
        exact = {"max": 0.0, "mean": 0.0, "changed_2": 0}
        for idx, label in enumerate(
            (
                "smudge_vs_none",
                "imperfection_vs_none",
                "smudge_vs_imperfection",
            )
        ):
            with self.subTest(label=label):
                vals = [dict(base) for _ in range(4)]
                vals[idx] = {"max": 0.5, "mean": 0.0, "changed_2": 999}
                r = self.invoke_checks(cmp_side=vals)
                self.assertIsInstance(r.error, RuntimeError)
                self.assertIn(
                    label + ": glass normal effect too small", str(r.error)
                )
                self.assertIn("evidence retained at", str(r.error))
                self.assertTrue((r.calls[0][0] / "report.json").is_file())
        vals = [dict(base) for _ in range(4)]
        vals[3] = {"max": 1.0, "mean": 0.0, "changed_2": 0}
        r = self.invoke_checks(cmp_side=vals)
        self.assertIn("repeat: repeat is not exact", str(r.error))
        drift = images()
        drift["smudge_repeat"] = drift["smudge"].copy()
        drift["smudge_repeat"][0, 0, 0] = 2.0
        r = self.invoke_checks(imgs=drift)
        self.assertIsInstance(r.error, RuntimeError)
        self.assertIn("repeat: repeat is not exact", str(r.error))
        r = self.invoke_checks(case_error=RuntimeError("capture failed"))
        self.assertEqual(str(r.error), "capture failed")
        self.assertFalse(
            (r.out).exists() and list(r.out.glob("run_*/report.json"))
        )
        delta_fail = [
            dict(base),
            dict(base),
            {"max": 2.0, "mean": 0.5, "changed_2": 499},
            dict(exact),
        ]
        r = self.invoke_checks(cmp_side=delta_fail)
        self.assertIsInstance(r.error, RuntimeError)
        self.assertIn(
            "smudge_vs_imperfection: glass normal effect too small",
            str(r.error),
        )
        boundary = {"max": 1.0, "mean": 0.0, "changed_2": 1000}
        delta = {"max": 1.0, "mean": 0.0, "changed_2": 500}
        r = self.invoke_checks(
            cmp_side=[dict(boundary), dict(boundary), dict(delta), dict(exact)]
        )
        self.assertIsNone(r.error)
        self.assertIn("smudge=1000 px", r.stdout)
        self.assertIn("map-delta=500 px", r.stdout)


class MainContractTests(unittest.TestCase):
    def run_main(self, args, effect=None):
        events = []

        @contextlib.contextmanager
        def fake_settings():
            events.append("enter")
            yield
            events.append("exit")

        def fake_checks(o, b):
            events.append(("checks", o, b))
            if effect:
                raise effect

        so, se = io.StringIO(), io.StringIO()
        with mock.patch.object(
            check.audit, "settings_preserved", side_effect=fake_settings
        ):
            with mock.patch.object(check, "checks", side_effect=fake_checks):
                with mock.patch.object(
                    __import__("sys"), "argv", ["glass_normal_check.py"] + args
                ):
                    with contextlib.redirect_stdout(
                        so
                    ), contextlib.redirect_stderr(se):
                        code = check.main()
        return SimpleNamespace(
            code=code,
            stdout=so.getvalue(),
            stderr=se.getvalue(),
            events=events,
        )

    def test_main(self):
        with tempfile.TemporaryDirectory() as t:
            base = Path(t)
            b = base / "b"
            b.write_bytes(b"")
            out = base / "out"
            r = self.run_main(
                ["--binary", str(base / "missing"), "--out", str(out)]
            )
            self.assertEqual(r.code, 1)
            self.assertIn("GLASS_NORMAL_CHECK: missing binary", r.stderr)
            self.assertEqual(r.events, [])
            r = self.run_main(["--binary", str(b), "--out", str(out)])
            self.assertEqual(r.code, 0)
            self.assertEqual(
                r.events,
                ["enter", ("checks", out.resolve(), b.resolve()), "exit"],
            )
            for err in (OSError("io"), RuntimeError("boom")):
                r = self.run_main(["--binary", str(b), "--out", str(out)], err)
                self.assertEqual(r.code, 1)
                self.assertEqual(
                    r.stderr, f"GLASS_NORMAL_CHECK: FAIL — {err}\n"
                )

    def test_constants_makefile_and_source_contract(self):
        self.assertEqual(check.PARALLEL_JOBS, 4)
        self.assertEqual(check.SCENARIO_HOOK_KEYS, HOOK_KEYS)
        self.assertEqual(tuple(check.CAPTURE_CASES), EXPECTED_CASES)
        self.assertEqual(check.OUT, check.audit.SCRATCH / "glass_normal_check")
        self.assertEqual(
            check.SMUDGE, "resources/texture/test/glass_smudge_normal.png"
        )
        mlines = (
            (check.audit.ROOT / "Makefile")
            .read_text(encoding="utf-8")
            .splitlines()
        )
        tgt = mlines.index("glass-normal-check: all")
        rec = []
        for l in mlines[tgt + 1 :]:
            if not l.startswith("\t"):
                break
            rec.append(l)
        self.assertEqual(
            rec,
            [
                '\t@echo "== [gX CI] generated glass normals =="',
                "\tpython3 -m unittest discover -s scripts -p test_glass"
                "_normal_check.py",
                "\tDISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch."
                "py --name glass_normal -- python3 scripts/glass_normal_"
                "check.py",
            ],
        )

    def test_gate_source_manifest_matches_contract(self):
        src = (check.audit.ROOT / "scripts/glass_normal_check.py").read_text(
            encoding="utf-8"
        )
        self.assertEqual(digest(src), DIGEST)
        base = digest(src)
        mutations = [
            (
                "no_clean",
                "scenario_env",
                "audit.scene_env({}, clean=True)",
                "audit.scene_env({}, clean=False)",
            ),
            (
                "no_strip",
                "scenario_env",
                "    strip_scenario_hooks(environment)\n",
                "",
            ),
            (
                "no_glass_prefix",
                None,
                '"GX_GLASS_", "GX_HDRDUMP_",',
                '"GX_HDRDUMP_",',
            ),
            (
                "no_pin",
                "scenario_env",
                'environment["GX_SCRIPT_STATE"] = "0"',
                'environment["GX_SCRIPT_STATE"] = "1"',
            ),
            (
                "no_def_pop",
                "scenario_env",
                '    environment.pop("GX_EDITOR_DEFAULT_SCENE", None)\n',
                "",
            ),
            (
                "case_path",
                None,
                '    ("smudge", SMUDGE),\n    ("imperfection", IMPERFECTION),',
                '    ("smudge", IMPERFECTION),\n    ("imperfection", SMUDGE),',
            ),
            (
                "case_repeat",
                None,
                '    ("smudge_repeat", SMUDGE),',
                '    ("smudge_repeat", None),',
            ),
            (
                "fix_copy",
                "fixture",
                "    document = copy.deepcopy(document)",
                "    document = document",
            ),
            (
                "fix_ssr",
                "fixture",
                '"ENABLE_SSR": False,',
                '"ENABLE_SSR": True,',
            ),
            (
                "fix_texture",
                "fixture",
                'document["textures"] = [{"path": normal_path}]',
                'document["textures"] = []',
            ),
            ("fix_injected", "fixture", "injected = 0", "injected = -1"),
            ("fix_injected_none", "fixture", "injected = -1", "injected = 0"),
            (
                "fix_factor",
                "fixture",
                '"normalMapFactor": 1.0,',
                '"normalMapFactor": 0.5,',
            ),
            (
                "fix_scale",
                "fixture",
                '"normalMapScale": [6.0, 6.0],',
                '"normalMapScale": [1.0, 1.0],',
            ),
            (
                "cap_env",
                "capture",
                "    environment = scenario_env({",
                "    environment = audit.scene_env({",
            ),
            (
                "cap_fixed",
                "capture",
                '"GX_FIXED_DT": "0.0166666667",',
                '"GX_FIXED_DT": "0.0",',
            ),
            (
                "cap_dock",
                "capture",
                '"GX_DOCK_TRACE": "1",',
                '"GX_DOCK_TRACE": "0",',
            ),
            (
                "cap_scene",
                "capture",
                '"--gfx", environment',
                '"--title", environment',
            ),
            ("cap_fps", "capture", "fps=None", "fps=60"),
            ("cap_frames", "capture", "frames=30", "frames=29"),
            ("cap_shot", "capture", "shot_frame=30", "shot_frame=29"),
            (
                "cap_extra",
                "capture",
                'extra_args=("--gfx-editor",)',
                'extra_args=("--editor",)',
            ),
            (
                "cap_gl",
                "capture",
                'if "GL_INVALID_OPERATION" in log:',
                "if False:",
            ),
            (
                "cap_crop",
                "capture",
                "return image[y:y + height, x:x + width], log",
                "return image, log",
            ),
            (
                "cap_log",
                "capture",
                '    (directory / "renderer.log").write_text(log, encodi'
                'ng="utf-8")\n',
                "",
            ),
            (
                "cap_log_enc",
                "capture",
                '(directory / "renderer.log").write_text(log, encoding="'
                'utf-8")',
                '(directory / "renderer.log").write_text(log)',
            ),
            (
                "cap_input",
                "capture",
                '    source.write_text(json.dumps(preset), encoding="utf'
                '-8")\n',
                "",
            ),
            (
                "case_hooks",
                "capture_case",
                '"GX_AI_INPUT": "0.2 key 295 1"',
                '"GX_AI_INPUT": "0"',
            ),
            (
                "case_src",
                "capture_case",
                '    source.write_text(json.dumps(document), encoding="u'
                'tf-8")\n',
                "",
            ),
            (
                "case_log",
                "capture_case",
                '    (run / f"{tag}.log").write_text(log, encoding="utf-8")\n',
                "",
            ),
            (
                "case_log_enc",
                "capture_case",
                '(run / f"{tag}.log").write_text(log, encoding="utf-8")',
                '(run / f"{tag}.log").write_text(log)',
            ),
            (
                "case_ret",
                "capture_case",
                "    return image",
                "    return None",
            ),
            (
                "prior_order",
                "capture_cases",
                "for tag, normal_path in CAPTURE_CASES:",
                "for tag, normal_path in reversed(CAPTURE_CASES):",
            ),
            (
                "prior_pending",
                "capture_cases",
                "        if pending_error is not None:\n            rais"
                "e pending_error\n",
                "",
            ),
            (
                "prior_cancel",
                "capture_cases",
                "scenarios.close(cancel=failed)",
                "scenarios.close(cancel=False)",
            ),
            (
                "prior_clean",
                "capture_cases",
                '            if failed:\n                print(f"GLASS_N'
                'ORMAL_CHECK: FAIL — {message}",\n                      '
                "file=sys.stderr)",
                '            if False:\n                print(f"GLASS_NO'
                'RMAL_CHECK: FAIL — {message}",\n                      f'
                "ile=sys.stderr)",
            ),
            (
                "prior_empty",
                "capture_cases",
                "            message = str(error) or type(error).__name__",
                "            message = str(error)",
            ),
            (
                "prior_ret",
                "capture_cases",
                "    return cases",
                "    return {}",
            ),
            (
                "close_cancel",
                "ScenarioPool.close",
                "                        future.cancel()",
                "                        pass",
            ),
            (
                "close_wait",
                "ScenarioPool.close",
                "                pending = [\n                    future"
                " for future in self._futures.values()\n                "
                "    if not future.cancelled() and not future.done()\n  "
                "              ]",
                "                pending = []",
            ),
            (
                "close_drain",
                "ScenarioPool.close",
                "            except (KeyboardInterrupt, SystemExit) as e"
                "rror:\n                if interrupted is None:\n       "
                "             interrupted = error\n                cance"
                "l = True",
                "            except (KeyboardInterrupt, SystemExit):\n  "
                "              raise",
            ),
            (
                "pool_import",
                None,
                "from concurrent.futures import ThreadPoolExecutor",
                "from concurrent.futures import ProcessPoolExecutor",
            ),
            ("jobs", None, "PARALLEL_JOBS = 4", "PARALLEL_JOBS = 1"),
            (
                "cmp_shape",
                "compare",
                "if first.shape != second.shape:",
                "if False:",
            ),
            (
                "cmp_changed",
                "compare",
                "int((delta.max(axis=2) > 2.0).sum())",
                "int((delta.max(axis=2) > 0.0).sum())",
            ),
            (
                "cmp_max",
                "compare",
                '"max": float(delta.max()),',
                '"max": 0.0,',
            ),
            (
                "req_max",
                "require_change",
                'if metrics["max"] < 1.0 or metrics["changed_2"] < changed:',
                'if metrics["changed_2"] < changed:',
            ),
            (
                "req_changed",
                "require_change",
                'if metrics["max"] < 1.0 or metrics["changed_2"] < changed:',
                'if metrics["max"] < 1.0:',
            ),
            (
                "req_exact_max",
                "require_exact",
                'if metrics["max"] != 0.0 or metrics["changed_2"] != 0:',
                'if metrics["changed_2"] != 0:',
            ),
            (
                "req_exact_changed",
                "require_exact",
                'if metrics["max"] != 0.0 or metrics["changed_2"] != 0:',
                'if metrics["max"] != 0.0:',
            ),
            (
                "checks_run",
                "checks",
                "    cases = capture_cases(run, binary)\n",
                "    cases = {}\n",
            ),
            (
                "checks_smudge",
                "checks",
                '"smudge_vs_none": compare(cases["smudge"], cases["no_map"]),',
                '"smudge_vs_none": compare(cases["smudge"], cases["imper'
                'fection"]),',
            ),
            (
                "checks_imp",
                "checks",
                '"imperfection_vs_none": compare(\n            cases["im'
                'perfection"], cases["no_map"]),',
                '"imperfection_vs_none": compare(\n            cases["sm'
                'udge"], cases["no_map"]),',
            ),
            (
                "checks_delta",
                "checks",
                '"smudge_vs_imperfection": compare(\n            cases["'
                'smudge"], cases["imperfection"]),',
                '"smudge_vs_imperfection": compare(\n            cases["'
                'smudge"], cases["no_map"]),',
            ),
            (
                "checks_repeat",
                "checks",
                '"repeat": compare(cases["smudge"], cases["smudge_repeat"]),',
                '"repeat": compare(cases["smudge"], cases["smudge"]),',
            ),
            (
                "checks_thresh",
                "checks",
                'require_change("smudge_vs_none", metrics["smudge_vs_non'
                'e"], 1000)',
                'require_change("smudge_vs_none", metrics["smudge_vs_non'
                'e"], 1001)',
            ),
            (
                "checks_report",
                "checks",
                '    (run / "report.json").write_text(\n        json.dum'
                'ps(metrics, indent=2) + "\\n", encoding="utf-8")\n',
                "",
            ),
            (
                "checks_report_enc",
                "checks",
                '(run / "report.json").write_text(\n        json.dumps(m'
                'etrics, indent=2) + "\\n", encoding="utf-8")',
                '(run / "report.json").write_text(\n        json.dumps(m'
                'etrics, indent=2) + "\\n")',
            ),
            (
                "checks_suffix",
                "checks",
                'f"; evidence retained at {run}"',
                'f"; evidence at {run}"',
            ),
            (
                "checks_pass",
                "checks",
                'print("GLASS_NORMAL_CHECK: PASS "',
                'print("GLASS_NORMAL_CHECK: PASSED "',
            ),
            (
                "checks_pass_map",
                "checks",
                "f\"smudge={metrics['smudge_vs_none']['changed_2']} px \"",
                "f\"smudge={metrics['imperfection_vs_none']['changed_2']"
                '} px "',
            ),
            (
                "main_missing",
                "main",
                "    if not args.binary.is_file():",
                "    if False:",
            ),
            (
                "main_settings",
                "main",
                "        with audit.settings_preserved():",
                "        if True:",
            ),
            (
                "main_catch",
                "main",
                "    except (OSError, RuntimeError) as error:",
                "    except (OSError,) as error:",
            ),
            (
                "main_ret",
                "main",
                'print(f"GLASS_NORMAL_CHECK: FAIL — {error}", file=sys.s'
                "tderr)\n        return 1",
                'print(f"GLASS_NORMAL_CHECK: FAIL — {error}", file=sys.s'
                "tderr)\n        return 0",
            ),
            ("main_guard", None, 'if __name__ == "__main__":', "if False:"),
        ]
        for name, fn, old, new in mutations:
            with self.subTest(name=name):
                if fn is None:
                    self.assertEqual(src.count(old), 1)
                    mutated = src.replace(old, new, 1)
                else:
                    mutated = (
                        replace_fn(src, fn.replace("'", ""), old, new)
                        if fn.endswith("'")
                        else replace_fn(src, fn, old, new)
                    )
                self.assertNotEqual(mutated, src)
                self.assertNotEqual(digest(mutated), base)


if __name__ == "__main__":
    unittest.main()
