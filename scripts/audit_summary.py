#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#opencode: aggregate GPU audit summary — runs the curated quick gate set and
#   prints one pass/fail table with per-gate wall time. The gates own their own
#   assertions; this runner only schedules and reports, so it never
#   reimplements a metric. Use --full to include the editor/preset gates,
#   --only to pick gates, --json for a machine-readable report, and --jobs N
#   to overlap gates (each gate is a self-contained process with its own temp
#   dirs; the default stays sequential).

import argparse
import concurrent.futures
import datetime
import json
import os
import shutil
import subprocess
import re
import signal
import sys
import tempfile
import time
from pathlib import Path

import audit_common as audit
import audit_cache
import gate_receipt

#ai: GX-I198 — a zero exit with an explicit SKIP marker is unavailable work,
#   not a pass and never a cache entry.
SKIP_MARKER = re.compile(r"(?m)^\S.*\bSKIP\b\s*(?:[—:-]|$)")
import gate_capabilities
import gate_manifest
import gate_plan


#ai: GX-I169 — the manifest is mandatory. A fallback list silently changed the
#   audit scope, capability metadata and cache policy; never dispatch without it.
GATES = []
MANIFEST = None
META = {}


def load_gates(path=None):
    global GATES, MANIFEST, META
    manifest = gate_manifest.load(path)
    if manifest is None:
        raise RuntimeError(
            f"manifest missing: {path or gate_manifest.MANIFEST_PATH}")
    MANIFEST = manifest
    GATES = gate_manifest.as_tuples(manifest)
    META = {gate["name"]: gate for gate in manifest["gates"]}


PASS_MARKERS = ("PASS", "PASSED")


def verdict_line(output):
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    for line in reversed(lines):
        if "FAIL" in line:
            return line
    for line in reversed(lines):
        if any(marker in line for marker in PASS_MARKERS):
            return line
    return lines[-1] if lines else "(no output)"

def capability_check(meta, context, explicit, probes=None):
    """Return (status, reason); PASS means the gate may run."""
    mode = meta.get("mode", "required")
    if mode == "opt-in" and not explicit:
        return "SKIP", "opt-in gate not requested"
    if mode == "release-only" and context != "release" and not explicit:
        return "SKIP", "release-only gate outside release context"
    requires = meta.get("requires", [])
    if not requires:
        return "PASS", ""
    results = gate_capabilities.probe_all(requires, probes)
    missing = [item for item in results if not item["available"]]
    if not missing:
        return "PASS", ""
    detail = "; ".join(f"{item['name']}: {item['detail']}" for item in missing)
    required_for = set(meta.get("required_for", []))
    if explicit or mode == "required" or context in required_for:
        return "BLOCKED", detail
    return "SKIP", detail


def run_process_group(command, cwd, environment, timeout):
    """Run one gate in its own session; kill the whole group on timeout."""
    process = subprocess.Popen(
        command, cwd=cwd, env=environment, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        start_new_session=(os.name == "posix"))
    try:
        output = process.communicate(timeout=timeout)[0]
        return process.returncode, output, False
    except subprocess.TimeoutExpired:
        if os.name == "posix":
            try:
                os.killpg(os.getpgid(process.pid), signal.SIGKILL)
            except ProcessLookupError:
                pass
        else:
            process.kill()
        output = process.communicate()[0]
        return process.returncode, output, True


# [ai: idea=GX-I280] surface cache recovery warnings without failing the run.
def main():
    parser = argparse.ArgumentParser(
        description="Run the curated GPU audit gates and report a summary.")
    parser.add_argument("--full", action="store_true",
                        help="include the editor/preset gates (slower)")
    parser.add_argument("--manifest", metavar="PATH",
                        help="gate manifest path (default: gates.toml)")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--only", metavar="NAMES",
                           help="comma-separated gate names")
    selection.add_argument("--plan", metavar="NAME",
                           help="run one immutable plan from plans.toml")
    parser.add_argument("--plans", metavar="PATH",
                        help="plan manifest path (default: plans.toml)")
    parser.add_argument("--exclude", metavar="NAMES",
                        help="comma-separated gate names to skip; names must exist")
    parser.add_argument("--list", action="store_true",
                        help="list gates and exit")
    parser.add_argument("--json", metavar="PATH",
                        help="write the summary as JSON")
    parser.add_argument("--receipt", metavar="PATH",
                        help="write the versioned run receipt as JSON")
    parser.add_argument("--plan-name", metavar="NAME",
                        help="optional label for the receipt plan")
    parser.add_argument("--timeout", type=float, default=None,
                        help="override each gate's manifest timeout")
    parser.add_argument("--jobs", type=int, default=1, metavar="N",
                        help="run gates concurrently (default 1 = sequential)")
    parser.add_argument("--context", choices=gate_manifest.CONTEXTS,
                        default=None,
                        help="requirement context for capability skips "
                             "(default: plan context or local)")
    parser.add_argument("--no-cache", action="store_true",
                        help="ignore cached gate results")
    parser.add_argument("--cache-clear", action="store_true",
                        help="clear the gate cache before running")
    parser.add_argument("--explain", action="store_true",
                        help="print why each uncached gate will run")
    parser.add_argument("--keep-evidence", action="store_true",
                        help="keep per-gate scratch dirs even when the gate passes")
    args = parser.parse_args()
    started = datetime.datetime.now(datetime.timezone.utc)

    try:
        load_gates(args.manifest)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"audit summary: manifest error: {error}", file=sys.stderr)
        return 1

    names = {gate[0] for gate in GATES}
    if args.list:
        for name, script, script_args, tiers, cache_policy in GATES:
            meta = META.get(name, {})
            suffix = f"mode={meta.get('mode', 'required')}"
            requires = meta.get("requires", [])
            if requires:
                suffix += f" requires={','.join(requires)}"
            print(f"{name:20s} {','.join(tiers):10s} {cache_policy:7s} "
                  f"{suffix:32s} {script} {' '.join(script_args)}")
        return 0
    plan = None
    explicit_selection = args.only is not None
    selected = set(names)
    if args.plan:
        try:
            plans = gate_plan.load(args.plans)
        except (OSError, RuntimeError, ValueError) as error:
            parser.error(str(error))
        if args.plan not in plans["plans"]:
            parser.error(f"unknown plan: {args.plan}")
        plan = plans["plans"][args.plan]
        if args.full:
            parser.error("--plan and --full are mutually exclusive")
        if args.exclude:
            parser.error("--plan and --exclude are mutually exclusive")
        if args.context and args.context != plan["context"]:
            parser.error(
                f"--plan {args.plan} requires context {plan['context']}")
        args.context = plan["context"]
        try:
            selected = set(gate_plan.expand(plan, MANIFEST))
        except ValueError as error:
            parser.error(str(error))
        explicit_selection = True
    elif args.only:
        requested = {item.strip() for item in args.only.split(",") if item.strip()}
        #ai: L1 — an explicit empty selection is not a green zero-work run.
        if not requested:
            parser.error("--only needs at least one gate name")
        unknown = sorted(requested - names)
        if unknown:
            parser.error("unknown gate(s): " + ", ".join(unknown))
        selected &= requested
    elif not args.full:
        selected = {gate[0] for gate in GATES if "quick" in gate[3]}
    else:
        selected = {gate[0] for gate in GATES
                    if "quick" in gate[3] or "full" in gate[3]}
        if MANIFEST:
            names = {gate[0] for gate in GATES}
            selected -= {gate["name"] for gate in MANIFEST["gates"]
                         if gate.get("superseded_by") in names}
    if args.context is None:
        args.context = "local"
    excluded = set()
    if args.exclude:
        requested = {item.strip() for item in args.exclude.split(",")
                     if item.strip()}
        if not requested:
            parser.error("--exclude needs at least one gate name")
        unknown = sorted(requested - names)
        if unknown:
            parser.error("unknown excluded gate(s): " + ", ".join(unknown))
        excluded = requested
        selected -= excluded
        if not selected:
            parser.error("--exclude removed every selected gate")
    if not audit.BIN.is_file():
        print(f"AUDIT_SUMMARY: binary missing: {audit.BIN}", file=sys.stderr)
        return 1

    environment = dict(os.environ)
    environment["DISPLAY"] = audit.display()
    ordered = [gate for gate in GATES if gate[0] in selected]
    use_cache = (not args.no_cache
                 and os.environ.get("AUDIT_CACHE", "1") != "0")
    if plan and (plan["strict"] or not plan["cache"]):
        use_cache = False
    if args.cache_clear:
        audit_cache.clear()
    if use_cache:
        cache, cache_notice = audit_cache.load_with_status()
        if cache_notice:
            print(f"AUDIT_CACHE: {cache_notice}", file=sys.stderr)
    else:
        cache = {"version": audit_cache.CACHE_VERSION, "gates": {}}
    cache_base = audit_cache.base_digest() if use_cache else None

    def run_gate(gate, allow_cache=True):
        name, script, script_args, tiers, cache_policy = gate
        meta = META.get(name, {})
        solo = bool(meta.get("solo", False))
        status, reason = capability_check(meta, args.context,
                                          explicit_selection)
        if status != "PASS":
            return {"gate": name, "solo": solo,
                    "ok": status == "SKIP", "status": status,
                    "seconds": 0.0, "verdict": f"{status}: {reason}",
                    "skip_reason": reason}
        script_path = Path(audit.ROOT) / "scripts" / script
        if not script_path.is_file():
            return {"gate": name, "solo": solo, "ok": False,
                    "status": "FAIL", "seconds": 0.0,
                    "verdict": "script missing"}
        gate_timeout = (float(args.timeout) if args.timeout is not None
                        else float(meta.get("timeout", 1200)))
        use_gate_cache = (allow_cache and use_cache
                          and cache_policy == "content")
        manifest_inputs = (gate_manifest.gate_cache_inputs(MANIFEST, meta)
                           if use_gate_cache and MANIFEST and meta else ())
        parts = (audit_cache.gate_parts(
            cache_base, script_path, script_args, environment,
            inputs=manifest_inputs) if use_gate_cache else None)
        key = audit_cache.key_from_parts(parts) if use_gate_cache else None
        if use_gate_cache:
            entry = audit_cache.lookup(cache, name, key)
            if entry:
                cached = {
                    "gate": name, "solo": solo,
                    "ok": True, "status": "PASS",
                    "seconds": 0.0,
                    "verdict": f"{entry['verdict']} (cached)",
                    "cached": True, "provenance_source": "cache",
                    "cache_key": key,
                    "parent_settings_seed":
                        audit_cache.settings_seed_digest(environment),
                    "host_hardware": audit_cache.hardware_digest(),
                    "published_env":
                        audit_cache.published_environment(environment),
                    "cached_when": entry.get("when"),
                }
                parts = entry.get("parts")
                if isinstance(parts, dict):
                    cached["dispatcher_env_digest"] = parts.get("env")
                    cached["host_hardware"] = parts.get("hardware")
                return cached
            if args.explain:
                print(f"{name:20s} run ({audit_cache.explain(cache, name, parts)})",
                      flush=True)
        elif args.explain:
            print(f"{name:20s} run (cache={cache_policy})", flush=True)
        audit.SCRATCH.mkdir(parents=True, exist_ok=True)
        gate_scratch = Path(tempfile.mkdtemp(
            prefix=f"gx_gate_{name}_", dir=audit.SCRATCH))
        gate_environment = dict(environment)
        gate_environment["GX_SCRATCH"] = str(gate_scratch)
        #ai: GX-I282 — expose outer dispatcher context without altering receipts.
        gate_environment["GX_AUDIT_GATE"] = name
        gate_environment["GX_AUDIT_OUTER_JOBS"] = str(max(1, args.jobs))
        start = time.perf_counter()
        timed_out = False
        try:
            returncode, stdout, timed_out = run_process_group(
                ["python3", str(script_path)] + script_args,
                audit.ROOT, gate_environment, gate_timeout)
            output = audit.strip_ansi(stdout)
            if timed_out:
                ok = False
                status = "FAIL"
                verdict = f"timeout after {gate_timeout:g}s"
            else:
                ok = returncode == 0
                skip_match = SKIP_MARKER.search(output)
                if ok and skip_match:
                    ok = False
                    status = "SKIP"
                    verdict = skip_match.group(0).strip()
                else:
                    status = "PASS" if ok else "FAIL"
                    verdict = verdict_line(output)
        except OSError as error:
            output = ""
            returncode = -1
            ok = False
            status = "FAIL"
            verdict = f"launch failed: {error}"
        seconds = round(time.perf_counter() - start, 2)
        keep_scratch = args.keep_evidence or audit.keep_evidence()
        if ok and not keep_scratch:
            shutil.rmtree(gate_scratch, ignore_errors=True)
        if gate_scratch.exists() and not ok:
            try:
                empty = not any(gate_scratch.iterdir())
            except OSError:
                empty = False
            if empty:
                try:
                    gate_scratch.rmdir()
                except OSError:
                    pass
        scratch = str(gate_scratch) if gate_scratch.exists() else ""
        if scratch:
            print(f"{name:20s} evidence {scratch}", flush=True)
        if ok and use_gate_cache:
            audit_cache.store(cache, name, key, seconds, verdict, script, parts)
        record = {"gate": name, "solo": solo, "ok": ok, "status": status,
                  "seconds": seconds, "verdict": verdict,
                  "timeout": gate_timeout,
                  "timed_out": bool(timed_out),
                  "retry_budget": int(meta.get("retries", 1)),
                  "returncode": returncode,
                  "provenance_source": "dispatcher",
                  "parent_settings_seed":
                      audit_cache.settings_seed_digest(environment),
                  "host_hardware": audit_cache.hardware_digest(),
                  "published_env":
                      audit_cache.published_environment(environment)}
        if use_gate_cache:
            record["cache_key"] = key
            record["dispatcher_env_digest"] = parts["env"]
        if scratch:
            record["scratch"] = scratch
        return record

    summary_start = time.perf_counter()
    solo_count = sum(1 for gate in ordered
                     if META[gate[0]].get("solo", False))
    print(f"audit summary: {len(ordered)} gates"
          + (f" (plan {args.plan})" if plan else
             " (full)" if args.full else " (quick)")
          + (f", {args.jobs} jobs" if args.jobs > 1 else "")
          + (f", {solo_count} solo" if solo_count else "")
          + (f", {len(excluded)} excluded" if excluded else ""))
    results = []
    if args.jobs > 1:
        parallel = [gate for gate in ordered
                    if not META[gate[0]].get("solo", False)]
        solo = [gate for gate in ordered
                if META[gate[0]].get("solo", False)]
        if parallel:
            with concurrent.futures.ThreadPoolExecutor(
                    max_workers=args.jobs) as pool:
                futures = [pool.submit(run_gate, gate) for gate in parallel]
                for future in concurrent.futures.as_completed(futures):
                    record = future.result()
                    results.append(record)
                    print(f"{record['gate']:20s} "
                          f"{'ok' if record['ok'] else 'FAIL':4s} "
                          f"{record['seconds']:6.1f}s  {record['verdict']}",
                          flush=True)
        if solo:
            print(f"audit summary: {len(solo)} solo gate(s) run sequentially",
                  flush=True)
            for gate in solo:
                record = run_gate(gate)
                results.append(record)
                print(f"{record['gate']:20s} "
                      f"{'ok' if record['ok'] else 'FAIL':4s} "
                      f"{record['seconds']:6.1f}s  {record['verdict']}",
                      flush=True)
        order = {gate[0]: index for index, gate in enumerate(ordered)}
        results.sort(key=lambda record: order[record["gate"]])
        #ai: M4 — one retry total. A parallel-only failure can be capture or
        #   context contention, so re-run it alone once after the batch; a
        #   genuine failure still fails. Keep the first verdict and duration
        #   attached instead of running a third attempt.
        gate_by_name = {gate[0]: gate for gate in ordered}
        for index, record in enumerate(results):
            if record.get("status") != "FAIL":
                continue
            budget = int(META.get(record["gate"], {}).get("retries", 1))
            if budget <= 0:
                record["retry_skipped"] = "manifest retries=0"
                continue
            print(f"{record['gate']:20s} retry-sequential "
                  f"({record['verdict']})", flush=True)
            first_scratch = record.get("scratch", "")
            retry = run_gate(gate_by_name[record["gate"]], allow_cache=False)
            retry["retried"] = True
            retry["first_verdict"] = record["verdict"]
            retry["first_seconds"] = record["seconds"]
            if first_scratch:
                retry["first_scratch"] = first_scratch
            retry["seconds"] += record["seconds"]
            retry["parallel_verdict"] = record["verdict"]
            retry["retry_kind"] = ("solo-failure" if record.get("solo")
                                   else "parallel-failure")
            retry["verdict"] += " (sequential retry)"
            results[index] = retry
            print(f"{retry['gate']:20s} "
                  f"{'ok' if retry['ok'] else 'FAIL':4s} "
                  f"{retry['seconds']:6.1f}s  {retry['verdict']}",
                  flush=True)
    else:
        for gate in ordered:
            record = run_gate(gate)
            results.append(record)
            print(f"{record['gate']:20s} "
                  f"{'ok' if record['ok'] else 'FAIL':4s} "
                  f"{record['seconds']:6.1f}s  {record['verdict']}",
                  flush=True)
    wall = time.perf_counter() - summary_start
    if use_cache:
        cache_notice = audit_cache.save(cache)
        if cache_notice:
            print(f"AUDIT_CACHE: {cache_notice}", file=sys.stderr)
    failures = [record["gate"] for record in results
                if record.get("status") == "FAIL"]
    blocked = [record["gate"] for record in results
               if record.get("status") == "BLOCKED"]
    skipped = [record["gate"] for record in results
               if record.get("status") in ("SKIP", "NOT-APPLICABLE")]
    hard_failures = failures + blocked
    passed = [record for record in results if record.get("status") == "PASS"]
    cached_count = sum(1 for record in results if record.get("cached"))

    total = sum(item["seconds"] for item in results)
    cached_note = f", {cached_count} cached" if cached_count else ""
    counts = (f"failed {len(failures)}, skipped {len(skipped)}, "
              f"blocked {len(blocked)}")
    if args.jobs > 1:
        print(f"audit summary: {len(passed)}/{len(results)} gates passed "
              f"in {wall:.1f}s wall ({total:.1f}s gate time)"
              f"{cached_note} ({counts})")
    else:
        print(f"audit summary: {len(passed)}/{len(results)} gates passed "
              f"in {total:.1f}s{cached_note} ({counts})")
    only_list = (sorted(item.strip() for item in args.only.split(",")
                        if item.strip()) if args.only else None)
    receipt = gate_receipt.build(
        root=audit.ROOT,
        manifest_path=(Path(args.manifest) if args.manifest
                       else gate_manifest.MANIFEST_PATH),
        gate_ids=[gate[0] for gate in ordered],
        gates=results,
        request={
            "mode": ("plan" if plan else
                     "explicit" if only_list else
                     "full" if args.full else "quick"),
            "plan": args.plan,
            "strict": bool(plan and plan["strict"]),
            "only": only_list,
            "exclude": sorted(excluded),
            "jobs": args.jobs,
            "solo_gates": [gate[0] for gate in ordered
                           if META[gate[0]].get("solo", False)],
            "cache": use_cache,
            "timeout": args.timeout,
        },
        context=args.context,
        started=started,
        finished=datetime.datetime.now(datetime.timezone.utc),
        wall_seconds=wall,
        gate_seconds=total,
        binary_path=audit.BIN,
        settings_seed=audit_cache.settings_seed_digest(environment),
        hardware=audit_cache.hardware_digest(),
        published_env=audit_cache.published_environment(environment),
        plan_name=(args.plan_name or (args.plan if plan else None)),
    )
    try:
        gate_receipt.verify(receipt)
    except ValueError as error:
        print(f"AUDIT_SUMMARY: invalid receipt: {error}", file=sys.stderr)
        return 1
    if args.json:
        json_path = Path(args.json)
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(json.dumps(
            {"full": args.full, "context": args.context, "gates": results,
             "failures": hard_failures, "failed": failures,
             "blocked": blocked, "skipped": skipped,
             "total_seconds": round(total, 2), "wall_seconds": round(wall, 2),
             "receipt": receipt},
            indent=2))
    if args.receipt:
        receipt_path = Path(args.receipt)
        receipt_path.parent.mkdir(parents=True, exist_ok=True)
        receipt_path.write_text(json.dumps(receipt, indent=2) + "\n")
    if hard_failures:
        print(f"AUDIT_SUMMARY: FAIL — {hard_failures}")
        return 1
    print("AUDIT_SUMMARY: PASS"
          + (f" ({len(skipped)} skipped)" if skipped else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
