# gX — tech debt audit: scope and method

<!-- //ai: proposed cross-cutting audit; no findings yet. -->

Status: **proposed** (2026-11-25). This document is the scope for
[GX-I169](ideas.md), not a completed audit. Findings and dispositions are
added only after the read-only pass.

## Purpose

Find work that is known but unowned, documented but stale, or mechanically
duplicated, and give each item an idea ID, severity, size and disposition.
This is an inventory pass, not another subsystem correctness audit; the
existing reflection, buffer/pipeline, lighting, GUI, gxmath, input/camera,
display, raymarch and texture audits remain authoritative for their domains.

## Debt classes

1. **Dead or orphaned surface** — unreferenced functions, scripts, shaders,
   resources, `#if 0` blocks, abandoned experimental branches and duplicated
   RHI/backend or gxmath/raylib paths.
2. **Hook debt** — every `GX_T_*`, `GX_DIAG_*` and `GX_PROBE_*` hook has an
   owner, a contract/doc mention and a gate or a declared diagnostic-only
   status; hooks restore state and do not survive preset/scene changes
   unintentionally.
3. **Gate debt** — `gates.toml`, Makefile targets and scripts agree; stale
   inputs, screenshot-only assertions, missing negative controls, hardcoded
   thresholds/paths, cache invalidation gaps and tests that can pass on a
   stale binary.
4. **Contract and doc drift** — public `gX_*` symbols missing from
   [api_reference.md](api_reference.md), enum `String()` gaps, stale labels,
   comments or claims that no longer match the code.
5. **Ownership and lifetime debt** — duplicated resource ownership, manual
   free paths, resize/reload/unload gaps, state save/restore, RM versus native
   texture lifetimes.
6. **Portability and warning debt** — compiler warnings, C99/C11
   assumptions, GLSL version drift, GL33/GL43 fallbacks, Windows/MinGW paths,
   shader cache keys and dead `#ifdef` branches.
7. **Process debt** — unmarked rationale comments, TODO/FIXME without an idea
   ID, silent gate retries, stale worktree/branch inventory, stale proof pins,
   and SBOM/provenance drift.
8. **Performance debt** — known redundant passes or copies, per-frame
   allocations, GPU/CPU sync points, uncapped loops, runtime shader
   compilation and full-resolution work that could be scoped.

## Method

- Read-only source and history review at an exact commit.
- Mechanical inventory where possible: hook census, gate-matrix resolution,
  orphan references, symbol census, shader inventory, compiler warnings and
  doc-link checks.
- Use the exact `openai/gpt-6.2-sol` model for any GPT-6.2 Sol audit pass.
- Every finding records file:line, evidence class (proven / likely /
  needs-repro), estimated size (S/M/L), and a proposed gate or follow-up idea.
- Findings that are already covered by a subsystem audit link to that report
  instead of being re-litigated.

## Deliverable

A severity-ranked report with P0/P1/P2 findings and a bounded remediation
queue. Each accepted item gets an idea ID and a scoped change; the audit
itself does not edit source, defaults, branches or worktrees.

## First mechanical slices

1. Hook census: every `getenv("GX_...")` has an owner and a documented
   gate/diagnostic status.
2. Gate-matrix drift: the gate manifest's script and input entries and the
   Makefile targets resolve and agree.
3. Orphan inventory: shaders, scripts and resources with no runtime or gate
   reference.
4. Compiler-warning and portability baseline from the existing checks.
5. Public API, enum and label drift.

## Non-goals

No mass deletion, reformatting, branch pruning, tag/release work, or
re-opening declined ideas. A finding is not authorization to implement it;
the audit produces a reviewed queue, not a second unbounded backlog.
