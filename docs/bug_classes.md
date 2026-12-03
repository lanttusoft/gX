# gX bug classes

<!-- [ai: GX-I183 proposed taxonomy; maintainer review.] -->

Use these labels in audits, gates, issue reports and commit messages. The
class describes the **impact boundary**, not the log level or the gate tier.
A `FATAL` log is not automatically P0, and a silent failure can be P0.

| Class | Definition | Examples | Admission |
| --- | --- | --- | --- |
| **P0 external** | The program can affect the host or the user outside itself, or can lose/corrupt user data. | Compositor/display/GPU reset; writes outside the workspace or asset sandbox; network/URL launch; device or system state; credentials; save/preset corruption; security boundary. | Block. Remove or disable the path when the boundary cannot be proven. A guard or environment opt-in is not proof if normal execution can still reach the effect. |
| **P0 correctness** | Crash, hang or undefined behavior on startup or on valid input; silent corruption of the advertised product state. | Use-after-free at startup; infinite loop in a default scene; corrupted settings/save on a normal path. | Block. Reproduce and add a regression gate before admission. |
| **P1 admission** | A required, user-visible or advertised behavior is wrong, or the gate that certifies it can false-pass. | Wrong image/route; resource/lifetime leak; gate misses shader fallback or blank output; default-profile regression. | Fix, or record an explicit owner deferral with a replacement gate and a revisit condition. |
| **P2 hardening** | A non-default/profile/diagnostic/performance/documentation gap that does not change the supported default contract. | Extra portability target; missing marker; slow non-default feature; stale table. | May land with a documented limitation and a later slice. |
| **Unknown / unreviewed** | Purpose, state or impact has not been reviewed. | Unowned branch, untracked file, unfamiliar local change. | Not a pass. Keep it unreviewed until an owner classifies it. |

## Expression rules

- **Impact before wording.** “It only resets the user’s display” is still P0
  external. “It only affects an opt-in build” is not automatically lower if
  that build can reset the host.
- **Removal is a valid P0 mitigation.** A feature that cannot be bounded is
  disabled rather than guarded by convention. Record the removed path and its
  replacement evidence.
- **Separate axes.** Bug class (this table), log level (`TRACE`..`FATAL`) and
  gate tier (`quick`/`full`/tooling) answer different questions. Do not infer
  one from another.
- **Evidence per finding.** Every P0/P1 report needs a reproduction, the
  affected boundary, the observed/expected result and the gate or regression
  that protects the fix.
- **No silent downgrade.** Unknown stays unknown; a P2 is a reviewed
  disposition, not an unclassified item.

## Current examples

- GX-I171 windowed GLES: a local NVIDIA/Xwayland ES context reset KWin. It is
  **P0 external**; the windowed ES startup path was removed and replaced by a
  headless EGL-surfaceless loader/context gate. An environment guard alone
  would not have closed the class.
- A gate that only checks process exit while shader compilation fell back to
  the default shader is **P1 admission**, not a green result.

<!-- //ai: GX-I183 review checklist. -->
## Review checklist

- [ ] Name the impact boundary and who or what can be affected.
- [ ] Attach a reproduction, witness or explicit evidence link.
- [ ] Classify by impact, not by log level or gate tier.
- [ ] For P0, name the path removed or disabled when the boundary cannot be
      proven; a guard alone is not closure.
- [ ] For P1, name the gate or regression that fails before and passes after.
- [ ] Record owner, evidence, revisit condition and any accepted limitation.
- [ ] Leave unreviewed work unknown until an owner classifies it.
