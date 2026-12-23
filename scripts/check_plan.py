#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I184 — read-only inventory of the hand-written check/check-fast
#   recipes. Expands recursive `make -s` targets and reports exact/semantic
#   duplicates, the check/check-fast overlap and gate-manifest overlap.
"""Report redundancy in the Makefile check lanes."""

import argparse
import json
import re
import sys
from pathlib import Path

import gate_manifest
import gate_plan
from collections import Counter, defaultdict


ROOT = Path(__file__).resolve().parents[1]
MAKEFILE = ROOT / "Makefile"
GATES = ROOT / "gates.toml"
FAST_MANIFEST = ROOT / "scripts" / "fixtures" / "check_fast_tests.txt"
TARGET_LINE = re.compile(
    r"^([A-Za-z0-9_./-]+)\s*:(?!=)\s*(.*)$")
MAKE_CALL = re.compile(r"\$\(MAKE\)\s+-s\s+([A-Za-z0-9_./-]+)")
BUILD_OWNER_TARGETS = ("check", "check-cpu", "check-fast", "check-all",
                       "check-changed")
UNITTEST = re.compile(
    r"python3\s+-m\s+unittest\s+discover\s+-s\s+scripts\s+-p\s+(\S+)")
SCRIPT = re.compile(r"python3\s+(scripts/[A-Za-z0-9_./-]+\.py)")
GATE_SCRIPT = re.compile(r'^script = "([^"]+)"', re.MULTILINE)
GATE_NAME = re.compile(r"^\[gate\.([^\]]+)\]", re.MULTILINE)
GPU_GATES = re.compile(r"^CHECK_GPU_GATES\s*\?=\s*(\S+)\s*$", re.MULTILINE)
FAST_GPU_GATES = re.compile(
    r"^CHECK_FAST_GPU_GATES\s*\?=\s*(\S+)\s*$", re.MULTILINE)


def parse_recipes(text):
    recipes = defaultdict(list)
    current = None
    pending = ""
    for raw in text.splitlines():
        if raw.startswith("\t"):
            if current is None:
                continue
            line = raw[1:].lstrip()
            if line.startswith("#"):
                continue
            if line.startswith(("@", "-")):
                line = line[1:].lstrip()
            if pending:
                line = pending + " " + line
                pending = ""
            if line.rstrip().endswith("\\"):
                pending = line.rstrip()[:-1].rstrip()
                continue
            if line:
                recipes[current].append(normalize(line))
            continue
        if pending:
            pending = ""
        if not raw or raw.lstrip().startswith("#"):
            continue
        match = re.match(r"^([A-Za-z0-9_./-]+)\s*:", raw)
        current = match.group(1) if match else None
    return recipes


#ai: GX-I289 — recursive build-dependent calls must suppress the already
#   completed `all` wrapper with invocation-local --old-file=all.
def parse_dependencies(text):
    dependencies = {}
    for raw in text.splitlines():
        if not raw or raw.startswith("\t") or raw.lstrip().startswith("#"):
            continue
        match = TARGET_LINE.match(raw)
        if not match:
            continue
        rest = raw[match.end(1):].split("#", 1)[0].strip()
        if rest.startswith(":"):
            rest = rest[1:].strip()
        dependencies[match.group(1)] = [
            item for item in rest.split() if item]
    return dependencies


def build_wrapper_problems(recipes, dependencies):
    problems = []
    for target in BUILD_OWNER_TARGETS:
        if "all" not in dependencies.get(target, []):
            problems.append(f"{target}: missing all build prerequisite")
        for command in recipes.get(target, []):
            for match in re.finditer(
                    r"\$\(MAKE\)\s+-s\s+([A-Za-z0-9_./-]+)(.*)$", command):
                child = match.group(1)
                suffix = match.group(2).split()
                suppressed = "--old-file=all" in suffix
                if "all" in dependencies.get(child, []):
                    if not suppressed:
                        problems.append(
                            f"{target}: recursive build target {child} "
                            "lacks --old-file=all")
                elif suppressed:
                    problems.append(
                        f"{target}: unexpected --old-file=all on non-build "
                        f"target {child}")
    return problems


def normalize(command):
    return re.sub(r"\s+", " ", command.strip())


def expand_target(name, recipes, seen=None):
    if seen is None:
        seen = set()
    if name in seen:
        return []
    seen.add(name)
    commands = []
    for command in recipes.get(name, []):
        commands.append((name, command))
        for sub in MAKE_CALL.findall(command):
            commands.extend(expand_target(sub, recipes, seen))
    return commands


def classify(command):
    test = UNITTEST.search(command)
    if test:
        return "test:" + test.group(1)
    gate = re.search(r"gate_scratch\.py\s+--name\s+(\S+)", command)
    if gate:
        return "gate:" + gate.group(1)
    script = SCRIPT.search(command)
    if script:
        if "DISPLAY=" in command:
            return "display:" + command
        return "script:" + command
    if MAKE_CALL.search(command):
        return "make:" + MAKE_CALL.search(command).group(1)
    if command.startswith("echo "):
        return "echo:" + command
    return "raw:" + command


def count_target(name, recipes):
    direct = recipes.get(name, [])
    expanded = expand_target(name, recipes)
    keys = [classify(command) for _, command in expanded]
    counts = Counter(keys)
    duplicates = {
        key: count for key, count in counts.items()
        if count > 1 and not key.startswith(("make:", "echo:"))
    }
    return {
        "target": name,
        "direct": len(direct),
        "expanded": len(expanded),
        "unique": len(counts),
        "repeats": sum(count - 1 for count in duplicates.values()),
        "duplicates": dict(sorted(duplicates.items())),
        "commands": expanded,
        "direct_commands": list(direct),
    }


def shared_commands(recipes, left="check", right="check-fast"):
    a = Counter(command for _, command in expand_target(left, recipes))
    b = Counter(command for _, command in expand_target(right, recipes))
    return sum((a & b).values())


def shared_direct(recipes, left="check", right="check-fast"):
    a = Counter(recipes.get(left, []))
    b = Counter(recipes.get(right, []))
    return sum((a & b).values())


def gate_overlap(recipes, targets):
    gate_scripts = set(GATE_SCRIPT.findall(GATES.read_text()))
    found = set()
    for target in targets:
        for _, command in expand_target(target, recipes):
            match = SCRIPT.search(command)
            if match:
                found.add(Path(match.group(1)).name)
    return sorted(found & gate_scripts)


def report(recipes, targets):
    result = {
        "makefile": str(MAKEFILE),
        "targets": {},
        "shared_commands": 0,
        "shared_direct": 0,
        "gate_overlap": [],
    }
    for target in targets:
        result["targets"][target] = count_target(target, recipes)
    if "check" in targets and "check-fast" in targets:
        result["shared_commands"] = shared_commands(recipes)
        result["shared_direct"] = shared_direct(recipes)
    result["gate_overlap"] = gate_overlap(recipes, targets)
    return result


# [ai: GX-I184 dedup ownership — these tests are run by their sub-targets.]
DEDUP_TEST_OWNERS = (
    "test_certify.py",
    "test_evidence_capture.py",
    "test_gate_capabilities.py",
    "test_gfx_preset_external_check.py",
    "test_model_import.py",
    "test_reflection_regions.py",
    "test_symbol_census.py",
    "test_teapot_normals.py",
    "test_tool_index.py",
)


def lane_problems(result):
    problems = []
    text = MAKEFILE.read_text()
    known = set(GATE_NAME.findall(GATES.read_text()))
    try:
        plans = gate_plan.load()["plans"]
        manifest = gate_manifest.load()
    except (OSError, RuntimeError, ValueError) as error:
        return [f"plans: {error}"]
    lanes = (
        ("CHECK_GPU_GATES", GPU_GATES, "check", "make:check-gpu",
         "admission"),
        ("CHECK_FAST_GPU_GATES", FAST_GPU_GATES, "check-fast",
         "make:check-fast-gpu", "check-fast"),
    )
    for variable, regex, target, invoke, plan_name in lanes:
        match = regex.search(text)
        if not match:
            problems.append(f"{variable} missing")
            continue
        names = match.group(1).split(",")
        if len(names) != len(set(names)):
            problems.append(f"{variable} contains duplicates")
        for name in names:
            if name not in known:
                problems.append(f"{variable} unknown gate: {name}")
        commands = [
            command
            for _, command in result.get("targets", {}).get(target, {}).get(
                "commands", [])
        ]
        if invoke not in {classify(command) for command in commands}:
            problems.append(f"{target} does not invoke {invoke[5:]}")
        joined = " ".join(commands)
        if f"--plan {plan_name}" not in joined:
            problems.append(f"{target} does not use plan {plan_name}")
        if plan_name in plans:
            try:
                expanded = gate_plan.expand(plans[plan_name], manifest)
            except ValueError as error:
                problems.append(f"plan {plan_name}: {error}")
            else:
                if set(names) != set(expanded) or len(names) != len(expanded):
                    problems.append(
                        f"{variable} does not match plan {plan_name}")
        else:
            problems.append(f"plan {plan_name} missing")
    return problems

def cpu_manifest_tests(path=None):
    from check_cpu_runner import DEFAULT_MANIFEST, TEST_FILE, manifest_commands
    manifest = Path(path) if path else DEFAULT_MANIFEST
    names = []
    for command in manifest_commands(manifest):
        match = TEST_FILE.search(command)
        if not match:
            raise RuntimeError(f"manifest command has no test pattern: {command}")
        names.append(match.group(1))
    return names


def cpu_manifest_problems(result, path=None):
    if "check" not in result["targets"]:
        return []
    names = cpu_manifest_tests(path)
    problems = []
    if len(names) != len(set(names)):
        problems.append("CPU manifest contains duplicate test patterns")
    check_tests = {
        key[5:] for key in (
            classify(command)
            for _, command in result["targets"]["check"]["commands"])
        if key.startswith("test:")
    }
    for name in sorted(set(names) & check_tests):
        problems.append(f"check: CPU manifest duplicates test:{name}")
    return problems


def fast_manifest_tests(path=None):
    from check_cpu_runner import TEST_FILE, manifest_commands, validate_commands
    fast_path = Path(path) if path else FAST_MANIFEST
    commands = manifest_commands(fast_path)
    validate_commands(commands)
    names = []
    for command in commands:
        match = TEST_FILE.search(command)
        if not match:
            raise RuntimeError(
                f"fast manifest command has no test pattern: {command}")
        names.append(match.group(1))
    return names


def fast_manifest_problems(result, path=None, cpu_path=None):
    if "check-fast" not in result["targets"]:
        return []
    from check_cpu_runner import (DEFAULT_MANIFEST, TEST_FILE,
                                  manifest_commands, validate_commands)
    fast_path = Path(path) if path else FAST_MANIFEST
    fast = manifest_commands(fast_path)
    validate_commands(fast)
    cpu = manifest_commands(Path(cpu_path) if cpu_path else DEFAULT_MANIFEST)
    fast_names = [TEST_FILE.search(command).group(1) for command in fast]
    cpu_names = [TEST_FILE.search(command).group(1) for command in cpu]
    problems = []
    if len(fast_names) != len(set(fast_names)):
        problems.append("fast manifest contains duplicate test patterns")
    cpu_commands = set(cpu)
    for name, command in zip(fast_names, fast):
        if command not in cpu_commands:
            problems.append(
                f"fast manifest command not in CPU manifest: {name}")
    target = result["targets"]["check-fast"]
    direct = target.get("direct_commands", target.get("commands", []))
    runners = [command for command in direct
               if "scripts/check_cpu_runner.py" in command]
    if len(runners) != 1:
        problems.append(
            "check-fast: expected one check_cpu_runner.py invocation, "
            f"found {len(runners)}")
    else:
        runner = runners[0]
        match = re.search(r"--manifest\s+(\S+)", runner)
        if not match:
            problems.append("check-fast: runner invocation missing --manifest")
        else:
            declared = Path(match.group(1))
            resolved = declared if declared.is_absolute() else ROOT / declared
            if resolved.resolve() != fast_path.resolve():
                problems.append(
                    "check-fast: runner manifest does not match fast manifest")
        if "--jobs" not in runner or "$(CPU_TEST_JOBS)" not in runner:
            problems.append(
                "check-fast: runner invocation must use "
                "--jobs $(CPU_TEST_JOBS)")
    direct_tests = {}
    for command in direct:
        match = UNITTEST.search(command)
        if match:
            direct_tests[match.group(1)] = command
    fast_set = set(fast_names)
    cpu_set = set(cpu_names)
    for name in sorted(fast_set & set(direct_tests)):
        problems.append(f"check-fast: runner test also invoked directly: {name}")
    for name in sorted(direct_tests):
        if name in cpu_set and name not in fast_set:
            problems.append(
                f"check-fast: CPU-matching test missing from fast manifest: {name}")
    return problems


def duplicate_tests(result, required=()):
    problems = []
    for target, data in result["targets"].items():
        for key, count in data["duplicates"].items():
            if key.startswith("test:"):
                problems.append(f"{target}: {count}x {key}")
    if required and "check" in result["targets"]:
        check_tests = {
            classify(command)
            for _, command in result["targets"]["check"]["commands"]
            if classify(command).startswith("test:")
        }
        for name in required:
            key = "test:" + name
            if key not in check_tests:
                problems.append(f"dedup test missing from check: {key}")
    return problems


def print_report(result):
    for target, data in result["targets"].items():
        print(f"CHECK_PLAN: {target} direct={data['direct']} "
              f"expanded={data['expanded']} unique={data['unique']} "
              f"repeats={data['repeats']}")
        for key, count in sorted(data["duplicates"].items(),
                                 key=lambda item: (-item[1], item[0])):
            print(f"  {count}x {key}")
    if "shared_commands" in result:
        print(f"CHECK_PLAN: check/check-fast shared direct commands="
              f"{result['shared_direct']} expanded={result['shared_commands']}")
    if result["gate_overlap"]:
        print("CHECK_PLAN: gate scripts also invoked directly=" +
              ",".join(result["gate_overlap"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", action="append",
                        choices=("check", "check-cpu", "check-fast", "check-gpu"),
                        help="target to inspect (default: both)")
    parser.add_argument("--json", type=Path, help="write the full report")
    parser.add_argument("--check", action="store_true",
                        help="fail on duplicate test invocations")
    args = parser.parse_args()
    targets = args.target or ["check", "check-fast"]
    text = MAKEFILE.read_text()
    recipes = parse_recipes(text)
    result = report(recipes, targets)
    print_report(result)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(result, indent=2) + "\n")
    if args.check:
        problems = duplicate_tests(result, required=DEDUP_TEST_OWNERS)
        problems.extend(lane_problems(result))
        problems.extend(build_wrapper_problems(
            recipes, parse_dependencies(text)))
        try:
            problems.extend(cpu_manifest_problems(result))
        except (OSError, RuntimeError) as error:
            problems.append(f"CPU manifest unavailable: {error}")
        try:
            problems.extend(fast_manifest_problems(result))
        except (OSError, RuntimeError) as error:
            problems.append(f"fast manifest unavailable: {error}")
        if problems:
            print("CHECK_PLAN_CHECK: FAIL — " + "; ".join(problems),
                  file=sys.stderr)
            return 1
        print("CHECK_PLAN_CHECK: PASS — no duplicate test invocations")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
