# Code Review — Phase P32 (D110, overnight grey band) — phase-final pass, **FULL** [2026-12-11]

- **Baseline / build:** `5155a8f` (P32 `meta.baseline_commit`, and HEAD). The phase's delta is uncommitted in the working tree; every "diff vs HEAD" below is therefore the live phase delta.
- **Scope (incremental):** `P32-T1`…`P32-T5`, all `done`; no earlier `review_log_P32.md` marker existed, so the whole phase is in scope. Precheck clean: 0 `fail_fast`, 0 open escalations, 5 doc candidates, one unattributed tree change (`usage.md`, see §6).
- **Independent suite (`test_verification.json`):** **`pass`, exit 0, 232.2 s**, command `node --test chart_assets/lwc/ && QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q -m 'not webengine'`. The progress tail shows two `s` markers and no `F`; the two QtWebEngine `task_policy_set` lines are the known harmless macOS messages.
- **Tier: FULL** — mandatory for a phase-final pass (and the suite/tier conditions would not permit a light pass anyway: two files are shared by two tasks each and `tests/test_p32_overnight_band.py` by three).
- **Method:** diff-first over each task's `files_changed`; the two re-expressed gate groups (T4/T5) were additionally falsified by **mutation in a scratch clone** of the repo (`/private/.../opencode/p32mut`, no write to this tree — see §1); the band itself was re-derived independently from the service and from a live render path probe (§2, §3).

**Verdict: the phase is sound and the two reworks are re-expressions, not relaxations — every mutation that the old gates caught reddens the new ones too, and every mutation the new ones admit is the owner-authorised D1 amendment.** Seven findings-classes were checked; two `nice-to-have` BUILD entries were opened (ESC-156 docstring mechanism, ESC-157 unused import), no blocking or should-fix finding, no code change required to close the phase.

---

## 1. Falsifiability of the T4 / T5 re-expressions (priority 1)

The phase notes record both reworks as a *plan enumeration miss*; the question for review is whether the replacement gates still fail on the thing they protect. Method: `rsync` the tree (minus `.venv`, `build`, `dist`, `graphify-out`, caches) into a scratch clone, mutate one thing at a time, run the gate set with the repo's own interpreter, restore from a saved pristine copy. Nothing in this repo was modified.

Gate set: `test_d64_batch_gate::test_p22_t5_ac1_history_intact` + `::test_p22_t5_ac1_d1_amendment_admitted_history_still_guarded`, `test_d60_follow_offset::test_p21_t3_ac2_history_intact`, `test_p20_proxy_guard::test_p20_t3_ac2_history_intact`, `test_p14_cache_guard::{test_t34_history_markers_intact, test_p28_t14_pin_matches_live_span, test_p28_t14_repin_is_pin_only}`, `test_p15_surfacing::test_t33_history_markers_intact`, all of `test_p32_d1_span.py`, all of `test_p32_fence.py`.

| # | Mutation of the protected thing | Result |
|---|---|---|
| baseline | none | 38 collected → 36 passed, 2 skipped (the two named phase-scoped skips) |
| B | reword one line **inside the D41–D60 span** (`AC-D44.1` body, appended text) | **8 red**: `test_p22_t5_ac1_history_intact`, `test_p21_t3_ac2_history_intact`, `test_p20_t3_ac2_history_intact`, both digest fences, the repin gate, `test_p32_d1_span::test_the_three_sites_carry_one_identical_recorded_digest`, `test_p32_fence::test_the_requirements_delta_is_confined_to_d1_and_the_p32_section`. The D41–D60 span comparison names the offending working-tree line. |
| C | delete one body line **outside D1** (a `### D2` line — outside D41–D60 too, so only the attribution half can catch it) | **8 red**, same set. This is the case that proves the removal-attribution half is live independently of the span half. |
| D | delete the **whole `### D1 …` block** (heading through last body line) | **6 red**: `test_p22_t5_ac1_history_intact` ("the working tree's `### D1` session block is missing"), `test_p32_fence::{test_the_d1_four_session_rows_are_present, test_d1_and_d110_acceptance_criteria_are_present, test_marker_stack_and_d1_criteria_bodies_are_byte_identical_to_baseline}`. The D1 deletion is caught — but **not** by the digest gates (see ESC-156). |
| E | declare an undeclared `tests/` path in the live P32 graph (`tests/test_not_allowed.py` added to `P32-T1.touches_files`) | `test_p32_fence::test_the_p32_allowlist_covers_the_graph_declared_paths` **reddens and names the path**: `['tests/test_not_allowed.py']`. |
| F | neuter the P31 decision function (`_graph_declared_tests_breaches` → `return []`) | the two synthetic P31 cases **redden** (`test_the_under_declaration_guard_still_executes`, `test_the_graph_declared_tests_guard_catches_under_declaration`); the all-allowlisted case stays green, as it must. The live P31 graph case skips with its named reason (`P31 graph-declared-tests guard is phase-scoped; task graph phase is 'P32'`), and the decision stays executable. |

**The T4 synthetic fixtures are not tautological.** `test_p22_t5_ac1_d1_amendment_admitted_history_still_guarded` drives `_p22_history_breaches` through a real `git init`/`commit`/`diff -U0` in `tmp_path`: case 1 (D1-only amendment) must return `[]`, case 2 (D41 reword) must return *both* the span breach and the attribution breach, case 3 (D1 deleted) must return the working-tree pin breach and must **not** return an attribution breach — exactly what the live mutations B/C/D reproduce. The suite's own honesty about case 3 is correct and is the benchmark against which ESC-156 measures `tests/d1_span.py`'s docstring.

**Coverage equivalence of the re-expressed `test_p22_t5_ac1_history_intact`** (property: *no pre-P22 wording is touched*): removals/rewords outside D1 → red (C, and the digest fences); history-span edits → red (B); a whole-block D1 deletion → red via the present-tree pins (D). What it no longer catches *on its own* is a **pure insertion** outside D1 (the old blanket-empty-diff form did) — covered instead by the D41–D60 span identity (insertions inside the span) and by the `marker→D53` digest in `test_p14/test_p15` (insertions anywhere before D53). No hole in the layer; noted so the next phase does not treat one gate as the whole fence.

**Attribution gates are entry-point-faithful.** `test_p20/test_p60` now assert `git show HEAD` has a D1 block *and* that every `-U0` removed old line lies inside it (`outside_d1_removals`), which is precisely AC-D60.6-D1REMOVAL; a HEAD copy without a D1 block reports every removal rather than passing. Same caveat as above: they no longer fail on pure additions (they previously asserted an empty diff) — the span/digest pair carries that.

**One definition, imported everywhere (AC-D1-HELPER-ONE).** `tests/d1_span.py` is the only definition (`heading_blocks`, `d1_block`, `elide_d1`, `removed_old_lines`, `outside_d1_removals`), and `test_p32_d1_span::test_only_d1_span_defines_the_boundary_helpers` scans every `tests/*.py` by AST to keep it that way (a copy re-appearing reddens). `test_p32_fence` only wraps `d1_block` with an assert-non-None. `d1_block` correctly excludes the P32 record's `### D1 amendment …` heading (heading-regex + explicit amendment check, exercised by `test_the_p32_d1_amendment_heading_is_never_the_session_block`).

## 2. The band against D110 / AC-D110.* (priority 2)

Verified from the **code + an independent probe**, not from the result files. Probe (`data.models.Bar`, three ET days, first loaded bar `00:00 D`, explicit bars at `20:00`, `04:00`, last bar `23:30`):

```
overnight 01-10 00:00 -> 01-10 04:00      pre 01-10 04:00 -> 09:30   post 01-10 16:00 -> 20:00
overnight 01-10 20:00 -> 01-11 04:00      pre 01-11 04:00 -> 09:30   post 01-11 16:00 -> 20:00
overnight 01-11 20:00 -> 01-11 23:30
sorted: True   no positive overlap: True   daily-and-coarser: []
20:00 → overnight (not post)     04:00 → pre (not overnight)
session_bands_for_range(...) == session_bands(...)  → True
```

- **Midnight-crossing attributed to its start day** — one dict per ET day D, `[ _ts_at_et(D,20), _ts_at_et(D+1,4) )`, D+1 computed from the date through `_ts_at_et` (never `+seconds`): `services/session_service.py:99-100,114-119`. `session_bands_for_range` is byte-unchanged and inherits it (probe: identical list).
- **First loaded day's `00:00–04:00` tail** — loop starts `start_date − 1 day` (`:93`); the previous day's pre/post clip to zero because both end by `20:00` of D−1, `< t_min` (`t_min`'s ET date *is* `start_date`, so the argument is airtight, not just empirical). Probe shows `start_ts == t_min`; renderer `from == 0` (`r3`). AC-D110.3 ✓.
- **Half-open boundaries** — service: `e > s` gate only, no zero-length windows; renderer membership is `from <= idx < to`. Live probe: `20:00` in overnight and not in post; `04:00` in pre and not in overnight (`r2` asserts all four: 20:00→overnight, 04:00→pre, 09:30→none, 16:00→post). AC-D110.2 ✓.
- **The four emission gates unchanged** — Ext Hours OFF, daily-and-coarser, futures root (both toggle modes), and the Q-83 "≥ 1 plotted bar in the window" gate, each yielding zero regions of every kind; plus the `19:55→21:00` break yielding exactly one region covering bars on both sides (`r4`). The `0 <= from < to <= n-1` guard is likewise untouched. AC-D110.3/D110.4 ✓.
- **`session_regions`' body was NOT edited — verified by diff, not by claim.** `git diff HEAD -- ui/lwc_view.py` touches only two docstring lines inside the function (the summary line and the Q-83 clause), the two module-level prose sites, and the `SESSION_COLORS` literal. Every executable line — the `not ext_hours or not bars or is_daily_or_coarser(...)` early return, the futures suppression, the covered-bar test, the index guard, the `SESSION_COLORS.get(kind, SESSION_POST_COLOR)` paint, the signature `(bars, plotted, timeframe, ext_hours, symbol=None)` — is byte-identical, which is what ledger rows #4–#8 rest on. AC-D110.4 (task) / D110.6 ✓.
- **No data path** — no file outside the allowlist changed; `r5` proves `plotted_index_rows == range(len(bars))`, the `ts` list is unchanged across a render, and a client/pacing/DB spy records zero reads or calls. AC-D110.5 ✓.
- **Display-only consequence worth recording (not a defect):** the service now emits an overnight *window* for every ET day of a load that holds **no** overnight bars (e.g. a 04:00–20:00-only multi-day load). That is the same shape pre/post already had, and the renderer's covered-bar gate drops it (`r4`'s RTH-only case asserts `session_bands != []` while `session_regions == []`). No user-visible change; the single consumer of `session_bands` is `ui/lwc_view.py` (the pyqtgraph `SessionOverlay` is gone), so nothing else inherits the window.

## 3. Colour tables (priority 3)

- `ui/lwc_view.py::SESSION_COLORS == {"pre": "#f59e0b", "post": "#60a5fa", "overnight": "#a1a1aa"}`, `SESSION_POST_COLOR == SESSION_COLORS["post"]`, `SESSION_ALPHA == 0.10`, `SESSION_Z == -10` — read directly, pinned by `r9`, `test_p32_fence::test_the_contract_signatures_and_constants_are_pinned` and `test_p32_overnight_band::test_r9_live_session_constants_are_the_shipped_literals`.
- `chart_assets/lwc/overlays.js::SESSION_COLORS` carries the same three keys and hexes; `r8` proves equality through the real `node` harness (`_run_node({})["colors"] == LV.SESSION_COLORS`), and the fence repeats it by parsing the JS literal. **Python and JS agree.**
- **The mirror is the only shipped-asset change:** `git diff --name-only HEAD` shows exactly two `chart_assets/lwc/` paths — `overlays.js` (shipped) and `envelope.test.js` (a test). The fence enforces `SHIPPED_LWC_ASSETS == {"chart_assets/lwc/overlays.js"}` on the live delta, and `envelope.test.js` gained one case proving the shipped `validateEnvelope` accepts an `overnight` region op (it already did — no page-code change), which is the right proof shape: the validator is exercised, not asserted-by-proxy.
- Grey is measurably distinct at the shipped alpha: `#a1a1aa` parses to (161, 161, 170), channel spread 9/255 (≤ 12 — achromatic), and its composite over `#141822` at `0.10` sits 41.4 total channel units from the background, 24.6 from the pre composite and 14.9 from the post composite (all ≥ 12, the tightest being post — recorded so a future tone change knows its margin).

## 4. Consistency with architecture / plan

- The implementation is the one the plan chose (one midnight-crossing region per ET day; two would have been allowed but this keeps the region count bounded by the ET days and leaves no seam).
- `market_calendar.session_windows` is **not** widened (`04:00–20:00` / `09:30–16:00` only) — the fence asserts it from the live function, including the "no 20:00 open / no 04:00 close" trap. Q123/A260 honoured.
- No new production module; no new user-facing option; no fetch/planner/pacing change. `docs/codebase-map.md` carries the P32 note the fence pins (moved rows, both new suites, the one shipped asset, the no-new-module statement, G8 named and unclaimed).
- Owner rule "no unused code": the new surface is all live (the one exception is a dead *import*, ESC-157).

## 5. Overlaps / cross-task integrity

The precheck's three informational overlaps were checked for a lost update, not just for footprint:
- `tests/test_p32_overnight_band.py` (T1 → T2 → T3): the service half s1–s6, the r8/r9 pins and the r1–r7 renderer half all coexist; nothing from T1 was overwritten by T3's append, and the module-level helpers T3 reuses are the ones T1 wrote.
- `tests/test_d64_batch_gate.py` (T4 → T5): T4's `_p22_history_breaches` + synthetic git fixture and T5's imports of `d1_span` coexist; `_in_allowlist` (T5 removed its use in the graph guard) is still used by the delta-scope case, so no dead helper was left behind there.
- `tests/test_p32_fence.py` (T4 → T5): `P32_ALLOWLIST` is T4's set widened by exactly T5's seven declared paths, and both the live graph-superset guard (T4) and the phase-scoped skip (T5) are present.

## 6. Docs gate, mock scan, pack-prose spot-check

- **Mock endpoints (B.6, blocking check): clean.** `grep -inE "mock|fake|stub|simulat"` over the entire phase diff (production + tests + both new suites + `d1_span.py`) returns **zero** hits. No mock/fake endpoint, client, server or harness anywhere; the new suites drive the real service, the real renderer and the real `node` bundle.
- **Docs gate.** The project's user doc is `usage.md` (same inode as `USAGE.md`; `USAGE.txt` is the short note). Session shading — including the two pre-D1 bands — has never been described there, and precheck shows `usage.md` changed but attributed to no build task: it is **Plan's** `pending_doc_sync` fold (Plan owns `USAGE.md`/`usage.md`; it also deleted `docs/pending_doc_sync.md`, which the fence pins as absent). The "touched but unattributed" flag is therefore expected, not a footprint hole. The phase's `DOCFOLD-P32` clauses are all present (magnifier rectangle on both axes, `Esc` cancels without moving the view, `Reset` clears the pinned range, ESC-154 intra-bar bullet, the window-scoped pop-out feed claim) — pinned by the fence. **Judgment: I did not flag the missing overnight-band sentence as a gap.** The doc documents controls and workflows, never chart chrome; the D1 amber/blue bands are absent from it too, so adding only the grey row would be inconsistent, and G8 (how the grey *reads* on the owner's display) is explicitly not claimable here. Recorded, not escalated — if the owner wants a "Session shading" line in `usage.md`, that is a Plan fold, not a defect in this phase.
- **Pack-prose spot-check** (sampled: the phase's first task `P32-T1`, plus every pack containing a guarantee word — T4 and T5 say "never relax", T1 says "stay byte-identical"). Prose vs ACs: consistent. `P32-T1`'s "byte-identical" list matches the diff exactly (pre/post windows, clip pair, `e > s`, the sort, Q-54, the daily early return, `session_bands_for_range`'s body). T4's "a reword of any D41–D60 line, and a deleted D1 block, still fail" is true (mutations B/D). T5's "keeping every failure mode live" is true (mutations C/E/F). **One prose inaccuracy found** — the AC-D110.9-D1ELIDE parenthetical about a deleted D1 block — recorded in ESC-156 together with the code docstring it mirrors; it is a wording claim, and the guarantee itself is enforced by the presence pins.
- **G8** remains owner-run and claimed by nothing (the fence scans both phase suites for a live-display assertion and finds none).

## 7. Findings

| id | task | route | category | severity | headline |
|---|---|---|---|---|---|
| ESC-156 | P32-T5 | BUILD | consistency | nice-to-have | `tests/d1_span.py`'s docstring (and the pack's AC-D110.9-D1ELIDE parenthetical) claim a deleted D1 block "can never make a digest gate pass vacuously". Measured: a whole-block deletion reproduces the pinned D1-elided digest, so all three digest gates and both attribution gates stay green; the deletion is caught by the working-tree D1 presence pins in `test_d64_batch_gate` and `test_p32_fence`. Guarantee holds, stated mechanism is wrong; wording fix only. |
| ESC-157 | P32-T5 | BUILD | quality | nice-to-have | `tests/test_p32_d1_span.py:28` imports `heading_blocks` and never uses it (name only appears inside helper-name string sets) — the one new unused import in the phase, against the standing "no code nothing calls" rule. |

No blocking or should-fix finding. **No test was weakened:** every enumeration update in `test_lwc_overlays.py`, `test_p12_mode_parity.py`, `test_d48_presentation.py`, `test_session_service.py` moves a two-kind expectation to the three-kind contract and keeps every pre/post bound; `test_Q83_no_region_crosses_a_day_with_no_bars` exempts the overnight band from the single-ET-date rule but adds the equivalent bound (every covered bar inside its own `[20:00 D, 04:00 D+1)` window), which is the only form of that rule a midnight-crossing band can satisfy.

## 8. Observations (no action, recorded so they are not re-litigated)

- **Enumeration completeness beyond the seven re-expressed sites.** I scanned every suite that reads `requirements.md` (`test_d48_gate`, `d56`, `d64`, `d65`, `d66`, `p12`/`p13`/`p25`–`p31` fences) for a *byte*-pin that the D1 amendment would have missed: they assert presence of their own phase artefacts against the live text, not byte-identity, so the amendment passes them legitimately. No stale negative assertion remains (`grep overnight` across `tests/` finds only the two justified P12 "weekend windows hold no plotted bar" negatives). The two-rework history was a genuine plan enumeration miss, and it is now closed by one shared boundary plus one live pin.
- **Candidate memory note for the Orchestrator:** *when a phase amends a canonical record (requirements/architecture) in place, the plan must enumerate every gate that pins that record's bytes — grep for the record's path across `tests/`, not just the tasks the plan lists. P32 found this twice (one gate in T4, five gates + two fence cases in T5) only after the suite went red.*
- **Phase-scoped deltas retire on this marker.** Appending `Status: REVIEW_COMPLETE` makes `phase_is_closed("P32")` true, so `test_p32_fence`'s two delta-record cases and the P31 delta case will skip from the next run on (by design, Q-98); every presence and constant pin stays permanent, and so do the D1 delegation pins in `test_d64_batch_gate`.

## 9. Close-out

`docs/code_review/escalations.json`: 152 entries, **150 addressed, 2 open** (ESC-156, ESC-157 — both `nice-to-have`, both BUILD, both opened this pass). Nothing to flip: no entry was open at the start of this pass and precheck produced no `PRE-*` entries. The two new entries do not touch the phase's shipped behaviour; the phase is **gate-ready to close** on the evidence above, with the two wording/import items awaiting triage.

## 10. Checkpoint pass — post-final rework re-review (P32-T5, wave 505) [2026-12-11]

**Scope: exactly the two entries §7 opened.** A phase-final pass already closed P32; P32-T5 then re-ran to fix ESC-157 (unused `heading_blocks` import) and ESC-156 (`tests/d1_span.py`'s whole-block vacuity claim). Precheck: scope `[P32-T5]`, 0 `fail_fast`, 0 open entries, 0 overlaps, 0 escalation entries; `files_changed` = `tests/d1_span.py`, `tests/test_p32_d1_span.py` — the only files newer than the last marker. Independent suite: **`pass`, exit 0, 231.57 s**, unchanged command.

**Tier: FULL, narrowed to the rework slice.** `tests/d1_span.py` is a shared boundary helper (imported by `test_d64_batch_gate`, `test_p32_fence`, `test_p14_cache_guard`, `test_p15_surfacing`, `test_d60_follow_offset`, `test_p20_proxy_guard`, `test_p32_d1_span`), so the light-pass "no shared/core file" condition fails; and entry C requires reproducing the mutation, not reading the claim. Both files are untracked, so "diff-first" here is against file content; the content matches the result's stated two edits and nothing else moved in either file.

### 10.1 ESC-156 — the docstring now states the measured mechanism (`addressed`)

The landed docstring (`tests/d1_span.py:15-20`) says: a deleted D1 **heading** leaves the body in the span and reddens the digest; a deleted D1 **block** reproduces the pinned elided digest and is caught instead by the working-tree D1 presence pin.

I re-ran both branches in a pristine scratch copy (`/private/var/folders/.../opencode/p32esc156`, rsync of the live tree including the live `requirements.md`; nothing in this repo was touched). `d1_block` resolves the block at heading line 1421, 0-based exclusive end 1468.

| mutation of `requirements.md` | four digest gates | D1 presence pins |
|---|---|---|
| none (baseline) | 4 green | green |
| **whole block** deleted (heading → line before `### D2`) | **4 green** — and the mutated text equals `elide_d1(pristine)` byte-for-byte (asserted in-process) | **red**: `test_d64_batch_gate::test_p22_t5_ac1_history_intact` + `test_p32_fence::{four_session_rows, d1_and_d110_criteria, marker_stack_byte_identical}` (last three: `AC-D1.3 marker missing`) |
| **heading line only** deleted | **4 red** (live digest vs the recorded `149e4d5f…`) | not needed |

So the corrected text is true in both clauses, and the falsehood I filed ("a deleted D1 block can never make a digest gate pass vacuously") is gone from the file a future test author reads. No helper, gate or assertion changed: `test_p32_d1_span.py` is 14 passed on the live tree. **This is a wording fix, exactly the `nice-to-have` shape filed; nothing was weakened.**

*Residual, recorded rather than re-escalated:* the phase AC `AC-D110.9-D1ELIDE` still carries the superseded parenthetical ("…so a deleted D1 block cannot pass vacuously") at `docs/tasks/task-graph.json:928` and `docs/build/wave/P32-T5.md:28`. It is a frozen phase record read by no test, and `graph_struct_hash` covers every task field except `status`/`generation` — so an AC edit now would change `graph_struct_sha256` and leave `execution_graph.json` mismatched until `check_tasks.py` re-runs, mid-build, for no test-visible gain. The docstring — the artifact the escalation targeted — is correct, and the pins it names were measured to redden. Also noted: the docstring says "the working-tree D1 presence pin" (singular, unnamed) where the d64 case and three `test_p32_fence` cases actually bite; substance true, so not opened a second time for the same invariant.

### 10.2 ESC-157 — unused import gone, guard coverage unchanged (`addressed`)

- **AST:** `tests/test_p32_d1_span.py` imports `ast`, `hashlib`, `re`, `pathlib.Path` and `d1_span.{d1_block, elide_d1, outside_d1_removals, removed_old_lines}` — `heading_blocks` is absent. A Name/Attribute usage scan over both changed files now reports **only** the two `from __future__ import annotations` lines: no unused import remains in the phase's changed files, not just the filed one.
- **Coverage is not reduced, proved not assumed:** `heading_blocks` still appears at lines 294-295 and 310, inside the helper-name *string sets*. I drove the module's own detector (`_module_functions`) over a temp directory containing a second module that defines `heading_blocks`; it returns `{d1_span.py: ['heading_blocks'], other_module.py: ['heading_blocks']}`, so `test_only_d1_span_defines_the_boundary_helpers` still reddens on a boundary helper defined outside `d1_span.py`. The `d1_span.py:28` definition stays live (called by `d1_block` at :60) — only the redundant import was dropped, so no code-nothing-calls was added.

### 10.3 Carried-in checks, no findings

- **B.6 mock-endpoint scan (blocking, run regardless of tier): clean.** `mock|fake|stub|simulat` over both changed files: zero hits; neither file names an endpoint/client/service/server/harness.
- **Docs gate:** not engaged — test-only + one docstring, no user-facing surface change. `usage.md` remains Plan-owned and untouched by this rework.
- **Pack-prose spot-check (P32-T5):** "keeping every failure mode live" is still true — every mutation that reddened the old gates still reddens (§10.1, and the phase-final mutations B–F were not undone). The one surviving inaccuracy is the AC parenthetical recorded above, which is the same finding, not a new one.
- **No new escalations. No test weakened. No code outside `docs/code_review/` edited.**

### 10.4 Close-out and marker semantics

`escalations.json`: 152 entries, **152 addressed, 0 open** — ESC-156 and ESC-157 flipped in place after the re-verification above, everything else untouched.

**Observation for the Orchestrator, measured:** `phase_is_closed` is a *last-non-empty-line* test (`tests/test_d64_batch_gate.py:102-126`), so ending this log with `CHECKPOINT_COMPLETE` re-opens P32 for `test_p32_fence`'s two phase-scoped delta cases, which then re-run instead of skipping. I verified both states before writing this line: with the checkpoint marker last, `test_p32_fence` + `test_d64_batch_gate` + `test_p31_fence` = 57 nodes, 2 skips (both the P31 phase-scoped pair), **no failures**; with the final marker last, the same set is green with 4 skips (the two P32 delta cases join). So the checkpoint marker is safe here, and a later phase-final pass must re-append `REVIEW_COMPLETE` to re-close the phase.

## 11. Phase-final close-out (no new work) [2026-12-11]

**Scope: empty by construction.** Every `docs/build/results/*.json` (including the phase's newest, `_archive/wave505_P32-T5.json`, mtime 14:13:53) predates the checkpoint marker write (14:23:07), so no task is newer than `CHECKPOINT_COMPLETE` and there was nothing to re-review. Precheck's `escalation_updates` flags on ESC-156/ESC-157 are an artefact of its own stale marker (`review_marker.ts` 14:12:24, `generated_at` 14:14:11) — both entries were re-verified and flipped in §10.1/§10.2 after that read, and §10 is the record of that verification. Not repeated here.

**Tree unchanged since the checkpoint — measured, not assumed:**
- `git status --porcelain` yields the same modified/untracked set the checkpoint worked against (26 tracked modified, 8 untracked; no additions, deletions or renames).
- An mtime sweep over every path in that set, compared against the checkpoint log's own mtime (14:23:07), reports **NONE newer**. The only file touched since is this log itself.
- Phase task files `tests/d1_span.py` (14:13:28) and `tests/test_p32_d1_span.py` (14:13:30) are byte-identical to what §10 verified — nothing re-ran, so nothing could have drifted.

**Carried-in gate checks (re-run, cheap, non-suite):**
- **B.6 mock-endpoint containment — clean.** `mock|fake|stub|simulat` over both phase task files: zero hits; the endpoint/client/service/server/api/harness cross-term is also zero. No production code is in this slice (test-only + helper), and no test fake is imported by production.
- **Suite:** not re-run by instruction and by rule — `test_verification.json` already records the independent full-suite verdict **`pass`, exit 0, 231.57 s** against this tree.
- **Docs gate:** unchanged, not engaged — no user-facing surface changed in the phase's final slice; `usage.md` untouched here.

**Escalations:** `escalations.json` = 152 entries, **152 addressed, 0 open**. No `PRE-*` entries, nothing to flip, nothing new opened.

**Residual — recorded, deliberately not re-escalated:** the superseded parenthetical in `AC-D110.9-D1ELIDE` (`docs/tasks/task-graph.json:928`, `docs/build/wave/P32-T5.md:28`) stands exactly as filed in §10.1. It is a frozen phase record no test reads; editing it now would shift `graph_struct_sha256` and strand `execution_graph.json` mid-build for no test-visible gain. Same finding, same record — not a second entry.

**Marker:** this is the phase-final pass, so the log ends `REVIEW_COMPLETE` — the last-non-empty-line semantics noted in §10.4 now make `phase_is_closed("P32")` true, retiring the two `test_p32_fence` delta cases and the P31 delta case to skips by design (Q-98); all presence, constant, digest and D1-delegation pins stay permanent. P32 is closed.

Status: REVIEW_COMPLETE
