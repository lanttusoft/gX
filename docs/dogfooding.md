# Owner dogfooding — walk v1

<!-- [ai: GX-I211 owner dogfooding standard v1; drafted from the 2026-12-13
     read-only GPT-6.3 Astra audit. Human review and owner sign-off required.] -->

Status: **walk v1, tooling experimental** (2026-12-13). This is the operating
standard for the RC ledger's author-dogfooding gate and the `dogfood-walk`
owner assertion used by the gold certificate. It does not change the
212-gate release matrix, does not replace `make check`, and does not turn a
private form into a public release claim.

The source of truth is [`scripts/dogfood_matrix.toml`](../scripts/dogfood_matrix.toml).
The generated checklist in this document is checked against it by
`python3 scripts/dogfood.py matrix --check-doc`. Do not hand-edit the
generated block; change the matrix and regenerate.

## Why five cards

A clean checkout is a precondition, not a session. Five opens and quits, five
copies of one task, or five failed attempts do not satisfy the gate. The walk
is five **distinct owner sessions**, each with its own start, fresh process,
actions, end state, recorded duration and owner sign-off:

- **S1 — arrive and return:** cold boot, launcher, a demo, recovery, quit.
- **S2 — configure the machine:** settings, input, accessibility, window
  handoff, sound.
- **S3 — author a scene:** GFX showcase/editor, material/light/reflection,
  dirty guard, save/reload, error recovery.
- **S4 — edit an interface:** runtime GUI editor, markup, theme, modal report.
- **S5 — use gX-240:** shell, video/pause, saves, cartridge transitions, idle
  wake, gamepad scope.

The single owner assertion summarises all five. The same packet supports RC
gate 1 for that candidate. A proxy or observer session is useful evidence but
gives zero of the five.

## Before first launch

Work from the public repo root on an isolated checkout of the exact candidate,
using the ordinary desktop build that matches the receipt. Record full
identity, not just the short hash:

```bash
git rev-parse HEAD
git rev-parse 'HEAD^{tree}'
git status --porcelain=v1 --untracked-files=all
sha256sum build/gX_build
```

Require a clean status and a matching binary before using existing evidence.
A different path is fine only when the bytes, build provenance and runtime
inputs match; a matching filename is not enough. If a clean clone builds
different bytes, either use a verified copy of the public-tree executable with
its public dependencies, or certify the new build with fresh evidence. Never
pass an unrelated `--binary` to make hashes match.

Check inputs, not just Git. The runtime can still load `../resources/`,
`custom/`, extra modules, old presets, `save/`, settings, editor state or an
imported shader cache. Start a clean shell; review `GX_*` variable **names**
locally, especially `GX_ASSETS`, `GX_GUEST_MODEL`, `GX_MODULE`, `GX_THEME`,
`GX_GFX_PRESET_*`, `GX_SKIPTITLE`, `GX_FRAMES`, `GX_AUDIT_WINDOW`, `GX_T_*`,
`GX_UI_*` and `GX_NO_SETTINGS_SAVE`. Do not dump the environment into a form.

Use new output locations. An initially empty scratch namespace keeps editor
state and save slots away from shipped paths:

```bash
umask 077
W=build/dogfood-work/w1
mkdir -p "$W/editor" "$W/slots"
export GX_EDITOR_STATE_DIR="$PWD/$W/editor"
export GX_CONSOLE_SAVE_DIR="$PWD/$W/slots"
```

Use actual relative paths in GUI fields, not the literal `$W`. Leave
`GX_NO_SETTINGS_SAVE` **absent**, not `=0`: a persistence test must actually
write. On a genuinely fresh clone, use the default `resources/settings.json`.
A dedicated **nonexistent** `GX_SETTINGS_PATH` under `W` is an allowed,
declared isolation variant; check `save/gx.sav` independently. Never remove an
existing owner file to make a run look clean.

Run **S1 before any successful GUI boot**. The first interactive launch can
write settings on exit. If the engine has already launched, obtain a new
isolated first-run state; do not label a forced `--gfx` as a fresh boot. Keep
the same settings for each save/restart pair. Restore a known Basic/default
state after S2, or give later cards separately recorded fresh settings.

## Generate and fill a form

Generate one form per attempt **before** the first task. The generator
prefills identity and environment; it never launches the engine, accepts an
implicit PASS, or fills observations:

```bash
python3 scripts/dogfood.py new --session S1 --owner local-author \
  --role owner --out certificates/dogfood/w1/S1-01.md

python3 scripts/dogfood.py new --session S3 --area C5 --owner local-author \
  --role owner --interactive --out certificates/dogfood/w1/S3-01.md
```

`--area` highlights a row; it never removes the rest of the card. The default
output is `certificates/dogfood/<commit12>-<binary12>-v1/S1-01.md`, which is
ignored by Git. An explicit `--out` must be under an ignored path inside the
checkout or in an owner-controlled directory outside it. The generator refuses
to overwrite an existing form, rejects symlink components and tracked paths,
and creates the file with `0600` permissions. `--interactive` prompts only for
runtime metadata before writing; it does not run the session, prefill an
observation, or accept a verdict.

If the tool cannot run, a hand-fill fallback is allowed: copy an existing
generated form for the same card, keep the same front-matter keys and
canonical steps, and validate it with the same checker. Do not invent a second
schema or present a hand-written form as a tool-generated v1 record.

For each area, fill only the operator lines:

- `Launch:` the exact relative command(s) or UI path, actual dimensions and
  scale.
- `Actions:` the actual choices and data you used.
- `Observed:` a concrete result. `OK`, `works`, `as expected` and a copy of
  the expected text are not observations.
- `Friction:` `NONE` or the comma-separated finding IDs.
- `Result:` `PASS`, `FAIL`, `NOT_RUN` (only in a stopped FAIL session) or
  `PARKED` (only E6).

Copy the finding block from the bottom of the form only when there is
friction. Every finding needs a unique ID, a severity, an impact boundary,
ordered repro steps, expected/actual, frequency, impact, workaround,
disposition, owner, reference, revisit trigger and verification. Keep the
generated `Route:`, step text, `Expected:` and `Watch:` lines unchanged; the
validator rejects edits.

Sign the form only after the session is complete: `signed_by` must equal
`owner`, and `signed_utc` must be at or after `end_utc`. Record the actual
`clean_start`, `clean_end`, `identity_rechecked` and `public_only` values; the
generated snapshot is not a signature.

## Five owner sessions

<!-- dogfood-matrix:begin -->
### Session cards

| Session | Goal | Required IDs | Working time |
|---|---|---|---|
| S1 | Cold boot without a flag; find the launcher, run a demo, recover and quit safely. | A1, A2, A3, A4, X1, X2 | 10-15 min |
| S2 | Change a binding and accessible display preferences, restart to prove persistence, test focus and audio. | B1, B2, B3, B4, B5, X1, X2 | 15-20 min |
| S3 | Inspect motion, build a distinct GFX scene, recover from mistakes and reload saved work after restart. | C1, C2, C3, C4, C5, C6, X1, X2 | 20-30 min |
| S4 | Exercise runtime and CLI GUI workflows, save/reopen markup and a theme, and report a problem locally. | D1, D2, D3, D4, D5, X1, X2 | 15-25 min |
| S5 | Cross three cartridges, change video, save a nondefault view, restore after restart and check wake/pause. | E1, E2, E3, E4, E5, E6, X1, X2 | 15-25 min |

### Area checklist

| ID | Session | Area | Route | Expected result | Impact |
|---|---|---|---|---|---|
| A1 | S1 | First run | ./build/gX_build | Live GFX, a visible ESC menu / Back to Title hint, readable pause, Resume returns to the scene and Back reaches the launcher. | H |
| A2 | S1 | Front end | ./build/gX_build --title | Visible focus, one activation per choice, legible controls, correct Back target; Cancel leaves the launcher usable and confirmed quit exits. | H |
| A3 | S1 | Save Slots and Demos | ./build/gX_build --title | Reserved rows inert; slot 1 opens GFX with no fake save; physics responds and resets; battle shows selection/action feedback; the menu remains usable. | H |
| A4 | S1 | CLI recovery | ./build/gX_build --help ; ./build/gX_build --tools --screenWidth 1024 ; ./build/gX_build --title | Help exits 0; the malformed command exits nonzero, points at a required markup path and does not boot; the next title launch works. | H |
| B1 | S2 | Settings, video and save | ./build/gX_build --title -> SETTINGS ; ./build/gX_build | Extra controls appear at higher levels; the file reflects the chosen values; the return launch opens the title and values survive; Save is not confused with exit auto-save. | H |
| B2 | S2 | Input rebinding | ./build/gX_build --title -> SETTINGS -> Key Bindings ; ./build/gX_build --showcase-y2k | The right binding changes and persists; ordinary input returns after capture; the mapped control works and can be restored. | H |
| B3 | S2 | Accessibility and scale | ./build/gX_build --title -> SETTINGS | Theme change is visible; selected versus disabled is distinguishable without guessing by hue; reduced transitions snap; tool text and targets grow without hiding essential actions. | H |
| B4 | S2 | Window and input handoff | ./build/gX_build --title -w 1024 -h 768 ; ./build/gX_build --gfx -w 1600 -h 900 | Normal window, fullscreen and return are usable; cursor, scene, layout and hit points agree; no stuck movement, double action, lasting blank or shifted picks. | H |
| B5 | S2 | Sound and feel | ./build/gX_build --title --synth-lab | Key highlights and live scope respond even when muted; on a configured device a deliberate sound toggle changes output and no note sticks after release or exit. | H |
| C1 | S3 | GFX versus showcase | ./build/gX_build --gfx ; ./build/gX_build --showcase ; ./build/gX_build --showcase-y2k | Readable scenes, controls work on the appropriate route, HUD/effect toggles are reversible, and there is no persistent previous view, ghost double image or missing scene. | H |
| C2 | S3 | Basic stage | ./build/gX_build --gfx-editor | The stage stays usable, the selected model matches the inspector/list, and transform and undo/redo visibly correspond; end with one identifiable addition and record its numeric transform. | H |
| C3 | S3 | Appearance, light and tier | ./build/gX_build --gfx-editor | Scene and selected values respond; panel hiding reverses and work remains. Record the material, reflection choice and light value for C5. | H |
| C4 | S3 | Host, dirty guard and cancel | ./build/gX_build --gfx-editor | Dirty state is visible; the modal owns input; Cancel preserves the editor, workspace, target work and unsaved transform; the picker can be dismissed; Reset restores usable panels. | H |
| C5 | S3 | Save, restart and reload | ./build/gX_build --gfx-editor | The new local file exists, the first save cleared dirty, Cancel did not overwrite, and reload reproduces the object count, transform, selected material, reflection choice and light parameters. No shipped path changed. | H |
| C6 | S3 | Error and recovery | ./build/gX_build --gfx-editor | A missing preset visibly reports file not found; a missing model produces a diagnostic and no phantom model; the valid request works and the known file is intact. | H |
| D1 | S4 | Runtime GUI editor | ./build/gX_build --title -> EXTRAS -> GUI EDITOR | The tour fits, there is no same-click activation below it, the host yields input, and the native button responds after close. | H |
| D2 | S4 | Markup editor | ./build/gX_build --tools resources/tools/tools_demo.json | A populated preview with named rows; locked elements do not move; panel scrolling does not move the canvas; Fit resets; unlocked selection and history match the properties. | H |
| D3 | S4 | Markup persistence and scale | ./build/gX_build --tools build/dogfood-work/w1/ui.json -w 1024 -h 768 | Changed geometry survives; lock returns and the runtime is not zoomed; tour controls, toolbar and properties are usable at both scales; the shipped demo is untouched. | H |
| D4 | S4 | Theme and gallery | cp resources/style/theme.json W/theme.json ; ./build/gX_build --themlab --theme-editor build/dogfood-work/w1/theme.json | The panel and gallery are visible; the relevant token visibly updates; undo/redo and file restoration agree; the saved theme reloads; Back leaves a usable title. | H |
| D5 | S4 | Modal reporting | ./build/gX_build --title ; Shift+F10 | The draft survives dismissal, Reset clears it, typing does not move the title or trigger commands, opening alone writes no file, and close returns focus. | H |
| E1 | S5 | Console shell | ./build/gX_build --title -> DEMOS -> CONSOLE SHELL ; ./build/gX_build --console-shell -w 1024 -h 768 | The same usable shell, no live control on empty slots, correct Back, the shell video choice carried into the cartridge, a scaled banner that fades, and legible native OSD/menus. | H |
| E2 | S5 | Video and pause | Y2K via the console shell | The scene pauses while the UI works; OSD agrees with the selection; 2x resolves 640x480 to 320x240; native bypasses treatments; Step remains paused; FF visibly arms; Resume responds; no surprise title jump. | H |
| E3 | S5 | Save and recover | Y2K; restart ./build/gX_build --console-shell | Feedback and the actual cartridge, camera framing and video agree; normal speed after load. READY means the file exists, not verification. | H |
| E4 | S5 | Cartridge transitions | shell Y2K > Exit to Shell > RAY-1 > shell > PARTICLE SANDBOX ; ./build/gX_build --cartridge-y2k ; ./build/gX_build --cartridge-ray1 ; ./build/gX_build --cartridge-particle | Distinct fresh scenes, raymarch versus sandbox, no stale Y2K, workable pause and Exit to Shell; the particle status HUD is intentional; Y2K is clean of dev HUD; direct boots default to 320x240 Soft absent overrides. | H |
| E5 | S5 | Idle and compact input | ./build/gX_build --console-shell -w 640 -h 480 | Visible bounds, no pause hint over Step/FF, a dim drifting mark then wake; the first input performs no hidden action and the second works. | H |
| E6 | S5 | Gamepad scope | Default PARKED; physical test only with explicit owner approval and available hardware | With approved hardware: one transition per press, visible focus, Back/resume work and keyboard remains recoverable. Otherwise report not tested with no hardware credit. | H |
| X1 | ALL | Feel and reliability | Current route | All intended actions take effect once, the scene catches up, and there is no persistent artifact or lost input. A brief transition fade is not a stuck black frame. | H |
| X2 | ALL | Readability, discovery and escape | Current route | You can read and act on the primary decision at the recorded size, undo or cancel as offered, regain control and exit. | H |
<!-- dogfood-matrix:end -->

## Feedback tree and report

The main form records the objective evidence: launch, actions, observed result,
friction and verdict. Feedback records only what the form cannot: hesitation,
guesswork and the one cue worth keeping or changing. Generate it **after the
main form is signed**, so the feedback binds to that exact attempt and bytes:

```bash
python3 scripts/dogfood.py feedback new --from-form \
  certificates/dogfood/<campaign>/S1-01.md \
  --out certificates/dogfood/<campaign>/S1-01-feedback.md
```

The generator emits two exit questions for the session and writes
`feedback_schema: 2`, the attempt number and the main form SHA-256. It refuses
an unsigned main form. The session, owner, role, campaign and identity are
derived from that form; optional `--session`, `--owner`, `--role` or
`--campaign` flags are consistency checks only.

`Status:` is the expansion keyword:

- blank or `resolved`: the answer is clear; add no child questions.
- `vague`, `unresolved` or `indeterminate`: add one child question under that
  answer with one more heading level and one more ID segment, for example
  `### Q1.1 — ...`. Answer it; a child can itself be marked and expanded.
- A resolved node must not have child questions at any depth. Expand only where
  the answer is genuinely unclear; do not turn feedback into a second form.

Example:

```markdown
## Q1 — What, if anything, made you hesitate before leaving a scene?
Answer: The Esc decision, because the bar returned before the scene did.
Status: unresolved

### Q1.1 — At which decision did you think the close had failed?
Answer: After Esc from the editor; the scene changed on the next frame.
Status: resolved

## Q2 — Which single cue would you keep or change for a first-time visitor?
Answer: Keep the yellow selection marker; change the close hint.
```

Validate it:

```bash
python3 scripts/dogfood.py feedback validate \
  certificates/dogfood/<campaign>/S1-01-feedback.md
```

A valid v2 feedback file requires answers to Q1 and Q2, an answer for every
added child, a matching owner signature, and a main SHA-256/attempt that match
a credited form in the same campaign. A blank answer, a non-resolved node
without a child, a resolved node with a child, a duplicate session/attempt
tree, or a missing signature is `INCOMPLETE` or `INVALID`; it cannot support
the owner assertion. V1 feedback files remain readable for historical
campaigns only.

Render the private report **outside** the campaign scan directory:

```bash
python3 scripts/dogfood.py report --dir certificates/dogfood/<campaign> \
  --review <private-review>.json \
  --out /path/outside/campaign/report.md
```

The report merges the session verdicts, findings, feedback trees and the
campaign feedback summary from `review.json`. It stays private; never commit
it. The `--out` guard refuses a path inside the campaign or the review file,
because `summary` scans every top-level `.md` except `*-feedback.md` as a form.
The review's `feedback` block is the campaign summary: overall and confidence,
highlights, blockers, themes, recommendations and next actions.
`GATE1_ATTESTED` requires a valid feedback file for every credited session and
a filled campaign feedback block.

## Severity and decision

Use the existing bug-reporting impact vocabulary, but keep the walk impact
boundary separate. The more severe rule prevails; do not infer severity from
console colour, gate tier or an alpha label.

| Walk severity | Examples | Session and aggregate decision |
|---|---|---|
| **B — blocker** | Unexpected host effect, privacy exposure, corrupt save, silent lost edits, valid-input crash/hang | **FAIL immediately**, stop affected work, preserve evidence, do not retry destructive operations. No owner PASS until fixed, regression-protected and reverified on a new candidate. |
| **H — high** | Required task cannot finish normally, wrong result, essential warning missing, false save success, repeatable loss of controls | **FAIL** the session and hold the walk. A workaround or owner deferral cannot convert a failed required check to PASS. Fix and replay. |
| **M — medium** | Impairment with a demonstrated public, supported workaround that still meets the stated result | Session may pass only with the working path recorded and no P0/P1. The owner must explicitly accept it with impact, scope, workaround, tracking reference and revisit trigger, or fix and retest. If the required result is missing, escalate to H. |
| **L — low** | P2 cosmetic or minor inconvenience; essential text/actions remain usable | PASS possible; record and explicitly accept for this candidate or track with a revisit condition. |
| **N — note** | Preference, documented boundary, suggestion; e.g. no general alpha-tool undo, reserved slots, designed fixed window | Record the contract/observation; no defect credit, no waiver. |
| **UNKNOWN** | Not reviewed, unresolved destructive risk, ambiguous evidence, missing scope | **HOLD** pending classification. Never default to Low or accept an unknown as a completed PASS. |

A check passes only with its required actions, a positive observation and
recovery evidence. A symptom on an explicitly negative CLI path is a success
only if it fails as specified. `NONE` means the operator actively reported no
friction; a blank is missing. Do not score by averages.

One required FAIL, B/H, P0/P1 or unsafe loss forces a session FAIL. Partial
work, unapproved substitutions, wrong identity, unknowns, absent fields,
missing signatures or untested mandatory items are incomplete/ineligible, not
successes. A safe unclear symptom may be investigated once for up to ten
minutes, recording both outcomes and the setup; do not retry a crash with a
possible external/destructive effect. A true product B/H is not cleared by a
same-build repeat.

## Failed attempts, fixes and expiry

Keep every attempt, including failed, proxy and incomplete ones. A later PASS
may credit a card only when it is a new, complete owner attempt for the same
candidate and every earlier finding has a disposition. A newer contrary
attempt reopens the card. Do not cherry-pick the best five or silently delete
a failed run.

A fix changes the candidate. Keep the old records and verdicts; link finding
→ fix commit → focused regression failing before/passing after → new owner
attempt. On a new commit, tree or executable, start a new candidate; replay the
failed path and repeat all five. Before issuing against that replacement,
obtain a fresh clean, uncached **`make check-all`** release receipt and
recapture **all six** bound commands against the final identical binary.
Correcting a private form typo with a retained amendment and renewed sign-off
is not a code fix; it changes the packet digest, not the tested commit. A
materially different machine, driver or display profile needs new affected
observations; default to one declared candidate environment.

## Roles and independence

- **Owner session:** the human author of record controls the visible
  application, experiences the task, verifies the outcome and personally
  signs. An assistant may prepare a blank form, take notes **after** the
  owner's independent observation, or check completeness. Record the role,
  intervention and time. If a helper operates a required step, rerun it in a
  new unassisted owner attempt; watching the helper is not the owner's drive.
- **AI proxy or other human:** a separate `ai-proxy` / `observer` role and
  count. Screenshots, scripted input, test logs, outside evaluations and the
  GX-I030/GX-I034 passes are leads, but give **zero** of five. A serious
  current-candidate report from any source still needs triage.
- **Review:** the same owner may do all five. At close, review the actual
  forms, hashes and unresolved entries, not a paraphrase. Record
  self-observation as non-independent. Use an independent non-implementer to
  verify the checker's contract and regression fixes, and review disputed
  classifications against private evidence or a privacy-reviewed extract. If
  the owner wrote the fix, their rerun alone is insufficient verification of
  that change.

The AI policy and attribution rules still apply. Mark AI-drafted public
code/docs and review them as a human. Private forms should record assistance
explicitly; never manufacture an owner signature.

## Private storage and schema

Store the campaign under the already ignored `certificates/dogfood/` tree or
in an owner-controlled directory outside the checkout. The latter is the
authoritative vault for closed records. `build/dogfood-work/` is disposable
work, not the archive. `bugs/` is for optional linked defects, not the session
database. Do not commit forms, raw logs, screenshots, settings, identities,
absolute private paths or uploads. Do not put originals solely in `/tmp` or an
auto-cleaned gate scratch.

One campaign directory holds `S1-01.md`, additional `S3-02.md` attempts,
matching `S1-01-feedback.md` v2 trees, optional `EXTRA-*.md`, the exact
policy/matrix snapshot and a distinct private review JSON. Keep only one active
v2 feedback tree per session/attempt in the scan directory; archive earlier
trees separately. Archive all attempts. Freeze signed bytes; retain the
receipt, bound logs and artifacts separately by subject and class. Suggested
retention: as long as relied on and at least 12 months after supersession. A
lost or unverifiable packet is historical/unavailable, not current support.

The form front matter is a narrow, strict subset of YAML: one `key: value` per
line, values are JSON double-quoted strings, lowercase booleans, decimal
integers, `null` or single-line JSON string arrays. The parser rejects
duplicates, unknown keys, comments, nested objects, non-finite numbers and
multiline YAML. Core fields:

| Field group | Meaning |
|---|---|
| `schema`, `policy`, `matrix_sha256`, `campaign`, `session`, `attempt`, `areas` | Format, frozen policy, campaign and canonical card. |
| `role`, `owner`, `assistance`, `assistance_detail` | Who drove and what help was used. `assisted-drive`/`proxy` never counts. |
| `commit`, `tree`, `binary`, `binary_sha256`, `build` | Exact candidate identity. A clean rebuild is not automatically byte-identical. |
| `clean_start`, `clean_end`, `identity_rechecked` | All three must be true for credit. |
| `os`, `arch`, `gpu`, `driver`, `display`, `inputs`, `audio`, `gamepad` | Declared environment; no hostname, machine IDs, IPs or raw environment. |
| `public_only`, `runtime_state`, `overrides` | Public-input attestation, settings/save/cache state and sanitized overrides. |
| `generated_utc`, `start_utc`, `end_utc`, `duration_s` | UTC chronology and positive wall seconds. |
| `verdict`, `signed_by`, `signed_utc`, `retest_of` | Final decision and owner signature. Only the owner signs an owner form. |

A **packet digest** is SHA-256 over canonical JSON containing the policy,
matrix digest, campaign, commit, tree, binary digest and every retained form's
ID and byte digest, sorted by attempt ID. V2 feedback bytes, their attempt
number and main-form SHA-256 are included too; v1 packets retain their
historical main-only digest. The review is a separate private worksheet with
the packet digest, credited attempts, finding dispositions, scope gaps,
campaign feedback (overall/confidence, highlights, blockers, themes,
recommendations, next actions), reviewer, independence, conflicts, owner,
decision and signature. The review is dated after every underlying main form
and feedback signature. It cannot override a failed invariant.

## Summary and owner assertion

Validate one form:

```bash
python3 scripts/dogfood.py validate certificates/dogfood/w1/S1-01.md
python3 scripts/dogfood.py validate --require-pass certificates/dogfood/w1/S1-01.md
python3 scripts/dogfood.py feedback validate \
  certificates/dogfood/w1/S1-01-feedback.md
```

The label distinguishes `VALID OWNER PASS`, `VALID OWNER FAIL`, `VALID
AI-PROXY PASS`, `VALID OBSERVER PASS`, `INCOMPLETE`, `STALE` and `INVALID`. A
structurally complete honest FAIL is valid evidence, not an eligible pass.
`--historical` checks structure without claiming readiness.

Summarize the campaign:

```bash
python3 scripts/dogfood.py summary --dir certificates/dogfood/w1 \
  --owner local-author --review-template certificates/dogfood/w1/review.json
```

The summary reads the whole campaign, not just selected PASS files, and
reports credited cards, missing/failed/invalid attempts, proxy forms, finding
dispositions, feedback status and the packet digest. `HOLD` and
`READY_FOR_OWNER_REVIEW` are informational; `--require-ready` makes the latter
a zero exit. `GATE1_ATTESTED` requires a matching completed `review.json`
whose decision is PASS and whose signature is after every form, a valid
feedback file for every credited session, and a filled campaign feedback
block. The tool never writes a certificate or a gate PASS.

Check the gold prerequisite without issuing anything:

```bash
python3 scripts/dogfood.py gold-check \
  --dir certificates/dogfood/w1 --owner local-author \
  --review certificates/dogfood/w1/review.json \
  --receipt build/receipts/check-all.json
```

`SUPPORTED_FOR_OWNER_ASSERTION` means the private packet and the clean
212-gate release receipt agree on commit, tree, binary and uncached strict
release plan. It is diagnostic only. The owner then supplies the one status
through the normal certificate path, for example:

```bash
python3 scripts/certify.py --class gold \
  --receipt build/receipts/check-all.json \
  --evidence-json /tmp/opencode/silver-evidence-<commit>.json \
  --evidence dogfood-walk=PASS
```

Retain a private index joining the packet digest, review digest, certificate
and receipt. `dogfood-walk` stays an unbound owner assertion in
`certificates.toml`; the form tool must never inject it.

## Examples and limits

A useful observation is specific: “After Resume the pointer stayed captured;
the second Esc opened the menu but I could not click Back, 2/3 tries.” “Felt
bad” is insufficient. A clean observation should be equally concrete: “Cold
start showed the GFX scene in 2.1 s; Esc opened the pause panel; Resume
returned to the same camera.”

Known route discrepancies are observations, not automatic failures unless
they break a required result. The current help/parser text can advertise
routes such as `--map`, `--menu`, `--editor` or `--rooms` without a matching
long-option registration; `--fullScreen` is parsed but its runtime consumer
is not established; drag-resize is intentionally disabled; `--gfx` and the
interactive showcase are different routes; and title menu variants can differ
between the play and demo builds. Record what actually happened and mark an
unestablished capability `needs owner check`; never confer PASS on an unverified
advertised feature or demand game saves from demo slots.

Excluded from the five-card requirement: `--forest`/`--lake` guest-dependent
examples, arbitrary `--assets`, private modules, `../game` editors, parked
physical CRT/controller validation and hidden 4x SSAA. `--module-scene` is an
empty host by design. Renderer captures, developer labs, optional interop,
bake and temporal tools can add targeted cases when changed; they are not a
requirement to build a modeller, author a game or run a benchmark. A
preference trial never supplies a walk.

## Change rule

The policy string and matrix digest are frozen into every form. Changing a
required area, route, expected result, severity rule or session assignment
requires a new policy version and regenerated forms; do not edit a signed
form to match a new matrix. The public ledger records only the sanitized
result: date, subject commit, `walk-v1`, five owner PASS, accepted impact
counts, parked scope and an opaque packet reference or digest. Raw forms,
screenshots, logs, identities and private paths stay private. This standard is
evidence, not a release status; the public beta makes no RC or release claim
until every RC gate and the operations contract hold.
