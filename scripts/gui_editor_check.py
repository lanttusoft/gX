#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GUI editor usability gate — open, guide/tour, save, structural hooks,
#   undo/remove and the shipped-markup harness guard. Display hidden.
#ai: GX-I349 — run independent GUI-editor probes through a bounded worker
#   pool and resolve results in the original validation/print order.
import contextlib
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

import audit_common as audit
#ai: GX-I254 — label these editor engine probes in GX_GATE_PROFILE_JSON.
import gate_profile


ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "build" / "gX_build"
SCRATCH = audit.SCRATCH / "gui_editor_check"
GUARD_PROBE_RELATIVE = "resources/tools/gui_editor_guard_probe.json"
GUARD_PROBE = ROOT / GUARD_PROBE_RELATIVE
TOOLS = "Tools: GUI editor"
HOOK_RE = re.compile(
    r"Tools: deferred hooks applied \(add=(-?\d+) rm=(-?\d+) "
    r"undo=(\d+) redo=(\d+)\) used (\d+) -> (\d+) \(amount (\d+)\)")
TOUR_RE = re.compile(
    r"TOOLS: editor tour step=(\d+) window=(\d+)x(\d+) "
    r"next_right=(\d+) skip_right=(\d+) window_right=(\d+)")


#ai: GX-I257 — explicit state-probe frame budgets; tours/actions unchanged.
STATE_FRAMES = 40
TOOLS_STATE_FRAMES = 60
TOUR_FRAMES = 90
#ai: GX-I259 — derive action shot/frame budgets from GX_AI_INPUT timing.
FRAME_DT = 0.0166666667
SETTLE_SECONDS = 1.0
ACTION_TAIL_FRAMES = 5
#ai: GX-I349 — bounded nested launch concurrency, matching CapturePool's
#   default worker bound for independent hidden-window probes.
PARALLEL_JOBS = 4
SCENARIO_HOOK_PREFIXES = (
    "GX_BG_", "GX_DEBUG_", "GX_HDRDUMP_", "GX_LOG_", "GX_PHYSICS_",
    "GX_SKY_", "GX_SYNTH_", "GX_TEXTWRITER_", "GX_THEME_", "GX_WAVETABLE_",
)
SCENARIO_HOOK_KEYS = (
    "GX_GL_MESSAGE_EXPORT", "GX_DUMP_SHADER", "GX_MATH_DUMP",
    "GX_PROFILE_TRACE", "GX_PROFILE_TRACE_EVENTS", "GX_THEME",
    "GX_ASSERT_FATAL", "GX_FORCE_BACKEND_FAIL", "GX_FRAME_WATCHDOG_MS",
    "GX_FRAME_WATCHDOG_ABORT",
)


@contextlib.contextmanager
def private_settings():
    scratch = audit.SCRATCH
    scratch.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix="gx_settings_", dir=scratch))
    try:
        yield directory / "settings.json"
    except BaseException:
        try:
            shutil.rmtree(directory)
        except Exception as error:
            print(f"GUI_EDITOR_CHECK: FAIL — {error}", file=sys.stderr)
        raise
    else:
        shutil.rmtree(directory)


def strip_scenario_hooks(environment):
    audit.strip_hooks(environment)
    for key in list(environment):
        if key.startswith(SCENARIO_HOOK_PREFIXES) or key in SCENARIO_HOOK_KEYS:
            environment.pop(key, None)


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


def script_last_seconds(script):
    if not script:
        return 0.0
    latest = 0.0
    for part in script.split(";"):
        fields = part.strip().split()
        if not fields:
            continue
        try:
            timestamp = float(fields[0])
        except ValueError:
            continue
        if timestamp > latest:
            latest = timestamp
    return latest


def action_frame_budget(actions):
    seconds = script_last_seconds(actions) + SETTLE_SECONDS
    shot = int(round(seconds / FRAME_DT))
    return shot, shot + ACTION_TAIL_FRAMES


def require_action_witnesses(log, target, tag, duplicate=False):
    if duplicate:
        require("Tools: duplicated element " in log,
            f"{tag}: duplicate action witness missing")
    require(f"Tools: markup saved '{target}'" in log,
        f"{tag}: save action witness missing")


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def check_tour(tag, log, scale):
    matches = TOUR_RE.findall(log)
    require(matches, f"{tag}: editor tour geometry trace missing")
    step, width, height, next_right, skip_right, window_right = (
        float(value) for value in matches[-1])
    require(step == 0, f"{tag}: tour did not stay on step 0")
    require(width >= 420.0 * scale * 0.95,
        f"{tag}: tour width {width:.0f} did not scale for {scale:.2f}x")
    require(height >= 180.0 * scale * 0.95,
        f"{tag}: tour height {height:.0f} did not scale for {scale:.2f}x")
    require(next_right > 0 and next_right <= window_right - 4,
        f"{tag}: Next button clipped ({next_right:.0f} > {window_right:.0f})")
    require(skip_right > 0 and skip_right <= window_right - 4,
        f"{tag}: Skip button clipped ({skip_right:.0f} > {window_right:.0f})")


def run(tag, extra, frames=TOUR_FRAMES):
    with private_settings() as settings_path:
        environment = dict(os.environ)
        strip_scenario_hooks(environment)
        environment.update({
            "DISPLAY": audit.display(),
            "GX_AUDIT_WINDOW": "hidden",
            "GX_NO_SETTINGS_SAVE": "1",
            "GX_SETTINGS_PATH": str(settings_path),
            "GX_SKIP_TESTS": "1",
            "GX_FRAMES": str(frames),
            "GX_TOOLS_OPEN": "editor",
            "GX_TOUR": "0",
            "GX_SYNTH_MUTE": "1",
        })
        environment.update({key: str(value) for key, value in extra.items()})
        result = gate_profile.run(
            [str(BIN), "--title"], label=f"gui-editor:{tag}",
            cwd=str(ROOT), env=environment, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
        log = audit.strip_ansi(result.stdout or "")
        require(result.returncode == 0,
            f"{tag}: editor exited {result.returncode}: {log[-500:]}")
    return log


def run_tools(tag, frames=140, markup="resources/tools/tools_demo.json",
              extra=None):
    with private_settings() as settings_path:
        environment = dict(os.environ)
        strip_scenario_hooks(environment)
        environment.update({
            "DISPLAY": audit.display(),
            "GX_AUDIT_WINDOW": "hidden",
            "GX_NO_SETTINGS_SAVE": "1",
            "GX_SETTINGS_PATH": str(settings_path),
            "GX_SKIP_TESTS": "1",
            "GX_FRAMES": str(frames),
            "GX_TOUR": "0",
            "GX_SYNTH_MUTE": "1",
            "GX_AUDIO_MUTE": "1",
        })
        environment.pop("GX_TOOLS_OPEN", None)
        if extra:
            environment.update({
                key: str(value) for key, value in extra.items()})
        result = gate_profile.run(
            [str(BIN), "--tools", str(markup)],
            label=f"gui-editor-tools:{tag}",
            cwd=str(ROOT), env=environment, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
        log = audit.strip_ansi(result.stdout or "")
        require(result.returncode == 0,
            f"{tag}: editor exited {result.returncode}: {log[-500:]}")
    return log


def hook_counts(log, tag):
    match = HOOK_RE.search(log)
    require(match is not None, f"{tag}: deferred-hook trace missing")
    return {
        "add": int(match.group(1)),
        "remove": int(match.group(2)),
        "undo": int(match.group(3)),
        "redo": int(match.group(4)),
        "before": int(match.group(5)),
        "after": int(match.group(6)),
        "amount": int(match.group(7)),
    }


#ai: GUI-H1/M1 — toolbar/menu actions on a disposable shipped markup. Used for
#   undo/save survival and for shortcuts while an ImGui pane has keyboard focus.
def run_tools_actions(target, shots, actions):
    shot_frame, frames = action_frame_budget(actions)
    with private_settings() as settings_path:
        environment = dict(os.environ)
        strip_scenario_hooks(environment)
        environment.update({
            "DISPLAY": audit.display(),
            "GX_AUDIT_WINDOW": "hidden",
            "GX_AUDIT_FULLSIZE": "1",
            "GX_NO_SETTINGS_SAVE": "1",
            "GX_SETTINGS_PATH": str(settings_path),
            "GX_SKIP_TESTS": "1",
            "GX_SYNTH_MUTE": "1",
            "GX_AUDIO_MUTE": "1",
            "GX_FIXED_DT": str(FRAME_DT),
            "GX_FRAMES": str(frames),
            "GX_SHOT_FRAME": str(shot_frame),
            "GX_GUI_TRACE": "1",
            "GX_GFX_LAYOUT_TRACE": "1",
            "GX_TOUR": "0",
            "GX_UI_SCALE": "1.00",
            "GX_DOCK_DISABLE": "1",
            "GX_TOOLS_SELECT": "1",
            "GX_TOOLS_CANVAS_UNLOCK": "1",
            "GX_SCREENSHOT_DIR": str(shots),
            "GX_AI_INPUT": actions,
        })
        result = gate_profile.run(
            [str(BIN), "--tools", str(target), "--screenWidth", "1024",
             "--screenHeight", "768", "--ai-screenshot-final"],
            label="gui-editor-tools-actions",
            cwd=str(ROOT), env=environment, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180)
        log = audit.strip_ansi(result.stdout or "")
        require(result.returncode == 0,
            f"action probe exited {result.returncode}: {log[-500:]}")
    return log


def main():
    if not BIN.is_file():
        print("GUI_EDITOR_CHECK: FAIL — missing binary", file=sys.stderr)
        return 1
    editor_source = (ROOT / "src/tools/editor/editor.cpp").read_text(
        encoding="utf-8")
    file_menu_start = editor_source.index('ImGui::BeginMenu("File"')
    file_menu_end = editor_source.index('ImGui::BeginMenu("Edit"',
        file_menu_start)
    file_menu = editor_source[file_menu_start:file_menu_end]
    require('ImGui::MenuItem("Save markup")' in file_menu
        and "tools_save_request();" in file_menu
        and "gX_Tools_Editor_SaveSnapshot" not in file_menu,
        "File menu Save markup bypasses the shared overwrite request")
    props_start = editor_source.index("static gX_I0 tools_panel_properties")
    props_end = editor_source.index("static const gX_I8 *tools_add_type_name", props_start)
    props_source = editor_source[props_start:props_end]
    for scope in ('props.core', 'props.state', 'props.render', 'props.text', 'props.layout'):
        require(f'ToolsUIIdScope section("{scope}")' in props_source
            or f'ToolsUIIdScope core("{scope}")' in props_source,
            f"Properties section {scope} is missing its scoped ImGui ID")
    require('ImGui::InputText("text"' not in props_source
        and 'ImGui::GetID("text")' not in props_source,
        "Properties still has the legacy unscoped text header/field collision")
    require("Delete the selected element? Undo restores it." in editor_source
        and "cannot be undone" not in editor_source,
        "Remove confirmation still contradicts undo support")
    SCRATCH.mkdir(parents=True, exist_ok=True)
    temporary = tempfile.TemporaryDirectory(prefix="run_", dir=SCRATCH)
    scenarios = None
    failed = False
    result_code = None
    cleanup_errors = []
    probe = GUARD_PROBE
    try:
        root = Path(temporary.name)
        save_path = root / "snapshot.json"

        undo_save_path = root / "undo-save.json"
        undo_save_shots = root / "undo-shots"
        undo_save_shots.mkdir()
        shutil.copyfile(ROOT / "resources" / "tools" / "tools_demo.json",
            undo_save_path)

        shortcut_path = root / "shortcut-undo-save.json"
        shortcut_shots = root / "shortcut-shots"
        shortcut_shots.mkdir()
        shutil.copyfile(ROOT / "resources" / "tools" / "tools_demo.json",
            shortcut_path)

        nudge_path = root / "nudge-save.json"
        nudge_shots = root / "nudge-shots"
        nudge_shots.mkdir()
        shutil.copyfile(ROOT / "resources" / "tools" / "tools_demo.json",
            nudge_path)
        shipped = json.loads(nudge_path.read_text(encoding="utf-8"))
        shipped_hello = next(element for element in shipped["elements"]
            if element.get("name") == "hello")

        undo_workflow_path = root / "undo-workflow.json"
        undo_workflow_shots = root / "undo-workflow-shots"
        undo_workflow_shots.mkdir()
        shutil.copyfile(ROOT / "resources" / "tools" / "tools_demo.json",
            undo_workflow_path)
        undo_before = json.loads(
            undo_workflow_path.read_text(encoding="utf-8"))
        workflow_orig = next(e["gx"] for e in undo_before["elements"]
            if e.get("name") == "hello")

        workflow_path = root / "workflow.json"
        workflow_shots = root / "workflow-shots"
        workflow_shots.mkdir()
        shutil.copyfile(ROOT / "resources" / "tools" / "tools_demo.json",
            workflow_path)
        reopen_path = root / "workflow-reopen.json"

        host_undo_path = root / "host-undo.json"
        shutil.copyfile(ROOT / "resources" / "tools" / "tools_demo.json",
            host_undo_path)
        host_redo_path = root / "host-redo.json"
        shutil.copyfile(ROOT / "resources" / "tools" / "tools_demo.json",
            host_redo_path)

        nested_path = root / "nested-authored.json"
        nested_shots = root / "nested-shots"
        nested_shots.mkdir()
        nested_payload = {
            "name": "nested_authored",
            "description": "GX-I302 authored preservation fixture",
            "css": "resources/style/guitester.css",
            "script": "resources/script/hello.as",
            "templateID": 0,
            "elements": [{
                "type": "panel",
                "name": "root",
                "class": "root-class",
                "style": "color: red",
                "gx": 0,
                "gy": 0,
                "gw": 4,
                "gh": 4,
                "color": [30, 40, 50, 255],
                "text": "",
                "fontSize": 0,
                "texture": "",
                "shader": "",
                "display": "flex-col",
                "justify": "center",
                "align": "end",
                "gap": 0.5,
                "paddingTop": 0.25,
                "paddingRight": 0.5,
                "paddingBottom": 0.75,
                "paddingLeft": 1.0,
                "wrap": True,
                "layer": 0,
                "visible": True,
                "centerX": False,
                "centerY": False,
                "onclick": "rootClicked",
                "children": [{
                    "type": "text",
                    "name": "child",
                    "class": "",
                    "style": "",
                    "gx": 0,
                    "gy": 0,
                    "gw": 2,
                    "gh": 1,
                    "color": [255, 255, 255, 255],
                    "text": "Nested child",
                    "fontSize": 14,
                    "texture": "",
                    "shader": "",
                    "display": "",
                    "layer": 0,
                    "visible": True,
                    "centerX": False,
                    "centerY": False,
                    "onclick": "childClicked",
                    "children": [],
                }, {
                    "type": "panel",
                    "name": "inner",
                    "class": "",
                    "style": "",
                    "gx": 0,
                    "gy": 1,
                    "gw": 4,
                    "gh": 1,
                    "color": [10, 20, 30, 255],
                    "text": "",
                    "fontSize": 0,
                    "texture": "",
                    "shader": "",
                    "display": "flex-row",
                    "layer": 0,
                    "visible": True,
                    "centerX": False,
                    "centerY": False,
                    "onclick": "",
                    "children": [{
                        "type": "text",
                        "name": "grandchild",
                        "class": "",
                        "style": "",
                        "gx": 0,
                        "gy": 0,
                        "gw": 4,
                        "gh": 1,
                        "color": [255, 255, 255, 255],
                        "text": "Grandchild",
                        "fontSize": 12,
                        "texture": "",
                        "shader": "",
                        "display": "",
                        "layer": 0,
                        "visible": True,
                        "centerX": False,
                        "centerY": False,
                        "onclick": "",
                        "children": [],
                    }],
                }],
            }],
        }
        nested_path.write_text(json.dumps(nested_payload, indent=2),
            encoding="utf-8")
        nested_before = nested_path.read_bytes()

        probe.unlink(missing_ok=True)
        scenarios = ScenarioPool()
        scenarios.submit("undo_save", run_tools_actions, undo_save_path, undo_save_shots,
            "1.0 move 73 143 200;1.5 click 73 143;"
            "2.5 move 172 10 200;2.9 click 172 10;"
            "3.4 move 190 32 200;3.8 click 190 32;"
            "4.5 move 150 143 200;4.9 click 150 143")
        scenarios.submit("shortcut", run_tools_actions, shortcut_path, shortcut_shots,
            "1.0 move 73 143 200;1.5 click 73 143;"
            "2.5 key 90 0 1;3.5 move 150 143 200;4.0 click 150 143")
        scenarios.submit("nudge", run_tools_actions, nudge_path, nudge_shots,
            "1.0 move 500 450 200;2.0 key 262;"
            "3.0 move 150 143 200;3.4 click 150 143")
        scenarios.submit("workflow", run_tools_actions, workflow_path, workflow_shots,
            "1.0 move 500 450 200; 1.5 key 262; 2.0 key 90 0 1; "
            "2.5 key 89 0 1; 3.0 key 83 0 1")
        scenarios.submit("undo_workflow", run_tools_actions, undo_workflow_path, undo_workflow_shots,
            "1.0 move 500 450 200; 1.5 key 262; 2.0 key 90 0 1; "
            "2.5 key 83 0 1")
        scenarios.submit("nested", run_tools_actions, nested_path, nested_shots,
            "1.0 key 83 0 1")
        scenarios.submit("tour_175", run, "tour-175", {"GX_TOUR": "force", "GX_UI_SCALE": "1.75"})
        scenarios.submit("tour", run, "tour", {"GX_TOUR": "force"})
        scenarios.submit("host_redo", run_tools, "host-redo", frames=90,
            markup=host_redo_path, extra={
                "GX_EDITOR_HOST": "1",
                "GX_TOOLS_ADD": "1",
                "GX_EDITOR_COMMAND_SEQUENCE":
                    "20:editor.undo; 35:editor.redo; 50:editor.save",
            })
        scenarios.submit("host_undo", run_tools, "host-undo", frames=80,
            markup=host_undo_path, extra={
                "GX_EDITOR_HOST": "1",
                "GX_TOOLS_ADD": "1",
                "GX_EDITOR_COMMAND_SEQUENCE":
                    "20:editor.undo; 40:editor.save",
            })
        scenarios.submit("tools_markup", run_tools, "tools-markup", frames=TOOLS_STATE_FRAMES)
        scenarios.submit("open_save", run, "open-save", {
            "GX_TOOLS_SELECT": "1",
            "GX_TOOLS_FILTER": "button",
            "GX_TOOLS_SOLO": "1",
            "GX_TOOLS_SAVE": str(save_path),
        }, frames=STATE_FRAMES)
        scenarios.submit("add", run, "add", {"GX_TOOLS_ADD": "0"}, frames=STATE_FRAMES)
        scenarios.submit("guard", run, "guard", {
            "GX_TOOLS_SAVE": GUARD_PROBE_RELATIVE,
        }, frames=STATE_FRAMES)
        scenarios.submit("remove_undo", run, "remove-undo", {
            "GX_TOOLS_REMOVE": "2",
            "GX_TOOLS_UNDO": "1",
        }, frames=STATE_FRAMES)
        log = scenarios.result("open_save")
        require(TOOLS in log and "headless snapshot saved" in log,
            "open/save path is missing")
        require(save_path.is_file(), "editor snapshot file missing")
        snapshot = json.loads(save_path.read_text(encoding="utf-8"))
        require(snapshot.get("elements"), "editor snapshot has no elements")
        first_saved = snapshot["elements"][0]
        for key in ("statePresent", "renderPresent", "colorPresent",
                    "extrasPresent"):
            require(first_saved.get(key) is True,
                f"editor snapshot dropped property contract field {key}")

        #ai: the shipped --tools route must open after the markup canvas is
        #   built and expose the named demo elements (not UNKNOWN rows).
        tree = re.search(
            r"GUI_EDITOR_TREE: canvas=(\d+) elements=(\d+) named=(\d+) "
            r"labeled=(\d+)", log)
        require(tree is not None and int(tree.group(4)) > 0,
            "title editor tree has no readable names or text labels")

        tools = scenarios.result("tools_markup")
        require("GUI editor deferred open applied (canvas 0, 4 elements)" in tools,
            "deferred --tools open did not see the markup canvas")
        require("GUI_EDITOR_TREE: canvas=0 elements=4 named=4 labeled=4" in tools,
            "GUI editor tree did not expose the four named demo elements")
        require("MAIN: Masterindex switch errors" not in tools
            and "MAIN: Renderer failed to respond" not in tools
            and "MAIN: Scene failed to respond" not in tools
            and "MAIN: Camera failed to respond" not in tools,
            "GUI-playground switch still reports expected module failures")

        tour = scenarios.result("tour")
        require("Tools: editor tour opened step=0" in tour,
            "first-run editor tour did not open")
        check_tour("tour", tour, 1.0)
        tour175 = scenarios.result("tour_175")
        require("GUI_EDITOR_TITLE: left=Editor - Elements###editor_elements "
                "right=Properties###editor_properties" in tour175,
                "175% inspector did not keep a full unclipped title in the reserved dock")
        require("Tools: editor tour opened step=0" in tour175,
            "175% editor tour did not open")
        check_tour("tour-175", tour175, 1.75)

        added = scenarios.result("add")
        counts = hook_counts(added, "add")
        require(counts["after"] == counts["before"] + 1,
            f"add hook changed {counts['before']} -> {counts['after']}")

        undo = scenarios.result("remove_undo")
        require("Tools: removed element 2" in undo,
            "remove hook did not run")
        counts = hook_counts(undo, "remove-undo")
        require(counts["after"] == counts["before"],
            f"undo did not restore remove {counts['before']} -> {counts['after']}")

        #ai: GUI-H1 regression — Undo must not be wiped by the next GUI refresh
        #   before Save writes the restored markup.
        undo_log = scenarios.result("undo_save")
        require_action_witnesses(undo_log, undo_save_path, "undo/save",
            duplicate=True)
        restored = json.loads(undo_save_path.read_text(encoding="utf-8"))
        require(len(restored.get("elements", [])) == 4,
            "undo/save wrote an empty or truncated markup canvas")
        require({element.get("name") for element in restored["elements"]}
            == {"bg", "hello", "stripe", "gradient"},
            "undo/save did not preserve the shipped element names")

        #ai: GUI-M1 regression — Ctrl+Z must work while an ImGui pane has
        #   keyboard focus; without the fix the duplicate survives Save.
        shortcut_log = scenarios.result("shortcut")
        require_action_witnesses(shortcut_log, shortcut_path,
            "shortcut-undo/save", duplicate=True)
        shortcut_saved = json.loads(shortcut_path.read_text(encoding="utf-8"))
        require(len(shortcut_saved.get("elements", [])) == 4,
            "Ctrl+Z shortcut did not undo the duplicate before Save")

        #ai: GUI-M1 regression — arrow nudge must move the selected element and
        #   Save must keep all four roots (no refresh wipe).
        nudge_log = scenarios.result("nudge")
        require_action_witnesses(nudge_log, nudge_path, "nudge/save")
        nudged = json.loads(nudge_path.read_text(encoding="utf-8"))
        require(len(nudged.get("elements", [])) == 4,
            "arrow nudge/save wrote an empty or truncated canvas")
        nudged_hello = next(element for element in nudged["elements"]
            if element.get("name") == "hello")
        require(nudged_hello.get("gx") != shipped_hello.get("gx"),
            "arrow nudge did not move the selected element before Save")

        #ai: GX-I299 X5 — actual nudge -> undo -> save proves the pre-nudge
        #   snapshot; nudge -> undo -> redo -> save -> reopen proves exact redo
        #   geometry and round-trip persistence.
        undo_log = scenarios.result("undo_workflow")
        require("Tools: undo canvas=0" in undo_log,
            "undo-workflow: Ctrl+Z did not restore history")
        require(f"Tools: markup saved '{undo_workflow_path}'" in undo_log,
            "undo-workflow: Ctrl+S did not save the restored markup")
        undo_saved = json.loads(undo_workflow_path.read_text(encoding="utf-8"))
        undo_gx = next(e["gx"] for e in undo_saved["elements"]
            if e.get("name") == "hello")
        require(abs(undo_gx - workflow_orig) < 1e-4,
            f"undo-workflow: undo left {undo_gx}, expected {workflow_orig}")

        workflow_log = scenarios.result("workflow")
        require("Tools: undo canvas=0" in workflow_log,
            "workflow: Ctrl+Z did not restore the nudged element")
        require("Tools: redo canvas=0" in workflow_log,
            "workflow: Ctrl+Y did not reapply the nudged element")
        require(f"Tools: markup saved '{workflow_path}'" in workflow_log,
            "workflow: Ctrl+S did not save the edited markup")
        workflow_saved = json.loads(workflow_path.read_text(encoding="utf-8"))
        workflow_hello = next(e for e in workflow_saved["elements"]
            if e.get("name") == "hello")
        workflow_gx = workflow_hello["gx"]
        require(abs(workflow_gx - nudged_hello.get("gx", -999.0)) < 1e-4,
            f"workflow: redo left {workflow_gx}, expected "
            f"{nudged_hello.get('gx')}")
        for key in ("textPresent", "statePresent", "renderPresent",
                    "colorPresent", "extrasPresent"):
            require(workflow_hello.get(key) is True,
                f"workflow: saved element missing property contract flag {key}")
        scenarios.submit("workflow_reopen", run_tools, "workflow-reopen",
                         frames=TOOLS_STATE_FRAMES, markup=workflow_path,
                         extra={"GX_TOOLS_SAVE": str(reopen_path)})
        reopen_log = scenarios.result("workflow_reopen")
        require("GUI_EDITOR_TREE: canvas=0 elements=4 named=4 labeled=4"
            in reopen_log, "workflow: reopened markup did not expose 4 named rows")
        require("headless snapshot saved" in reopen_log,
            "workflow: reopened markup was not re-exported")
        reopen_saved = json.loads(reopen_path.read_text(encoding="utf-8"))
        reopen_hello = next(e for e in reopen_saved["elements"]
            if e.get("name") == "hello")
        reopen_gx = reopen_hello["gx"]
        require(abs(reopen_gx - workflow_gx) < 1e-4,
            f"workflow: reopen changed {workflow_gx} -> {reopen_gx}")
        for key in ("stateBits", "renderBits", "textPresent", "textColor",
                    "textOffsetX", "textOffsetY", "textSpacing",
                    "textLineSpacing", "textWrap", "textSdf",
                    "textAutoShrink", "textDraw", "scaleX", "scaleY",
                    "angle", "cornerRadius", "extrasPresent"):
            require(reopen_hello.get(key) == workflow_hello.get(key),
                f"workflow: reopen changed persisted property {key}: "
                f"{workflow_hello.get(key)!r} -> {reopen_hello.get(key)!r}")

        #ai: GX-I299 X2 — host document commands dispatch the active GUI
        #   document's overwrite/history paths (undo, redo, save).
        host_undo_log = scenarios.result("host_undo")
        require("EDITOR_HOST: command frame=20 id=editor.undo ok=1"
            in host_undo_log, "host-undo: editor.undo command did not run")
        require("EDITOR_HOST: command frame=40 id=editor.save ok=1"
            in host_undo_log, "host-undo: editor.save command did not run")
        require("Tools: undo canvas=0" in host_undo_log,
            "host-undo: editor.undo did not pop GUI history")
        require(f"Tools: markup saved '{host_undo_path}'" in host_undo_log,
            "host-undo: editor.save did not write the markup")
        host_undo_saved = json.loads(host_undo_path.read_text(encoding="utf-8"))
        require(len(host_undo_saved.get("elements", [])) == 4,
            "host-undo: saved file did not reflect the undone add")
        require({e.get("name") for e in host_undo_saved["elements"]}
            == {"bg", "hello", "stripe", "gradient"},
            "host-undo: original element names were not restored")

        host_redo_log = scenarios.result("host_redo")
        require("EDITOR_HOST: command frame=35 id=editor.redo ok=1"
            in host_redo_log, "host-redo: editor.redo command did not run")
        require("Tools: redo canvas=0" in host_redo_log,
            "host-redo: editor.redo did not restore GUI history")
        host_redo_saved = json.loads(host_redo_path.read_text(encoding="utf-8"))
        require(len(host_redo_saved.get("elements", [])) == 5,
            "host-redo: saved file did not reflect the redone add")

        #ai: GX-I302 authored-markup preservation — nested tree, CSS/script,
        #   display/layout, and onclick callbacks survive in-place save.
        nested_log = scenarios.result("nested")
        require(f"Tools: markup saved '{nested_path}'" in nested_log,
            "authored nested markup did not save in place")
        require("in-place save refused" not in nested_log,
            "authored nested markup was still refused in place")
        require(nested_path.read_bytes() != nested_before,
            "authored nested markup save did not update the file")
        nested_saved = json.loads(nested_path.read_text(encoding="utf-8"))
        require(nested_saved.get("css") == "resources/style/guitester.css"
            and nested_saved.get("script") == "resources/script/hello.as",
            "authored save lost root css/script paths")
        require(len(nested_saved.get("elements", [])) == 1,
            "authored save did not keep one root element")
        nested_root = nested_saved["elements"][0]
        require(nested_root.get("name") == "root"
            and nested_root.get("class") == "root-class"
            and nested_root.get("style") == "color: red"
            and nested_root.get("display") == "flex-col"
            and nested_root.get("justify") == "center"
            and nested_root.get("align") == "end"
            and abs(nested_root.get("gap", 0) - 0.5) < 1e-4
            and abs(nested_root.get("paddingTop", 0) - 0.25) < 1e-4
            and abs(nested_root.get("paddingRight", 0) - 0.5) < 1e-4
            and abs(nested_root.get("paddingBottom", 0) - 0.75) < 1e-4
            and abs(nested_root.get("paddingLeft", 0) - 1.0) < 1e-4
            and nested_root.get("wrap") is True
            and nested_root.get("onclick") == "rootClicked",
            "authored save lost root layout/display/onclick fields")
        nested_children = nested_root.get("children", [])
        require(len(nested_children) == 2,
            "authored save lost nested children structure")
        nested_child = next((c for c in nested_children
            if c.get("name") == "child"), None)
        nested_inner = next((c for c in nested_children
            if c.get("name") == "inner"), None)
        require(nested_child is not None
            and nested_child.get("text") == "Nested child"
            and nested_child.get("onclick") == "childClicked",
            "authored save lost child text/onclick")
        require(nested_inner is not None
            and nested_inner.get("display") == "flex-row"
            and len(nested_inner.get("children", [])) == 1
            and nested_inner["children"][0].get("name") == "grandchild"
            and nested_inner["children"][0].get("text") == "Grandchild",
            "authored save lost nested container/grandchild tree")

        guard = scenarios.result("guard")
        require("refusing to overwrite shipped GUI markup" in guard,
            "shipped-markup guard message missing")
        require(not probe.exists(),
            "shipped-markup guard wrote the probe file")

        result_code = 0
    except (OSError, subprocess.SubprocessError, RuntimeError, ValueError) as error:
        failed = True
        print(f"GUI_EDITOR_CHECK: FAIL — {error}", file=sys.stderr)
        result_code = 1
    except BaseException:
        failed = True
        raise
    finally:
        try:
            if scenarios is not None:
                try:
                    scenarios.close(cancel=failed)
                except Exception as error:
                    cleanup_errors.append(error)
        finally:
            try:
                try:
                    probe.unlink(missing_ok=True)
                except Exception as error:
                    cleanup_errors.append(error)
            finally:
                try:
                    temporary.cleanup()
                except Exception as error:
                    cleanup_errors.append(error)
        for error in cleanup_errors:
            print(f"GUI_EDITOR_CHECK: FAIL — {error}", file=sys.stderr)
    if cleanup_errors:
        return 1
    if result_code == 0:
        print("GUI_EDITOR_CHECK: PASS open/save, tour, add, remove+undo, "
              "workflow reopen, host commands, authored-markup preservation, "
              "and shipped-markup harness guard")
    return result_code


if __name__ == "__main__":
    sys.exit(main())
