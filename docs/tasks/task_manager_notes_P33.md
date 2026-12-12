# Task Manager notes — Phase P33 (D111–D132, adversarial-review close-out)

Written 2026-12-12. Inputs: `docs/plan.md` § P33 (`Status: READY_FOR_TASK_MANAGER`), `docs/architecture.md` § P33,
`docs/requirements/requirements.md` § Phase P33 (86 criteria, A265–A285, R208–R223, G9–G14),
`docs/codebase-map.md` (P33 note + selection hints), `docs/plan_review_P33.md` (`Status: APPROVED`).

**Baseline:** `meta.baseline_commit = 2762d0b` — the commit the P33 draft sits on (P32 closed, reviewed).
No hash is copied into a task's assertions; the only consumer is `P33-T18`'s fence (via `git show`).

**Shape:** 18 tasks, five build waves, 86 unique acceptance criteria, 89 tests. `P33-6` is an owner gate
checklist (G9–G14) and **generates no task** — no criterion, wave exit or record asserts any gate.

## Wave → task map

| Wave | Tasks | Findings |
|---|---|---|
| P33-1 | P33-T1…T7 | D111+D121 (T1), D115.1/.2/.3/.5 (T2), D115.4 (T3), D118 (T4), D120 (T5), D119+D128 (T6), D113 (T7) |
| P33-2 | P33-T8 | D112 + D116 + D117 — one state machine, one task |
| P33-3 | P33-T9…T12 | D129 (T9), D114 (T10), D122 (T11), D124 (T12) |
| P33-4 | P33-T13, T14 | D123 (T13), D125+D127 (T14) |
| P33-5 | P33-T15…T18 | D126 (T15), D130+D131 (T16), D132.1–.3 (T17), the fence + map = D132.4 / AC-D129.5's record half (T18) |
| P33-6 | — | G9–G14, **no task** |

## Dependency shape

Every task in wave *N* depends on **all** tasks of wave *N-1*, and `P33-T18` additionally depends on
`P33-T15`–`P33-T17`. The plan declares `P33-1 → P33-2 → P33-3 → P33-4 → P33-5` and the Orchestrator's
constraint is "sequential by wave"; a dependency on the whole previous wave is the only deterministic way to
express that (a per-file edge would let a disjoint task of a later wave run early), so the extra edges are
ordering edges, not claims of a missing interface. Within a wave, Build's `touches_files` overlap is what
serializes: wave 1's `data/bar_aggregator.py` + `ui/ticker_session.py` (T1, T2, T6) and wave 3's
`ui/lwc_view.py` / `chart_assets/lwc/chart.js` (T9–T12) are genuinely shared — the plan says so — while
T3 (DB), T4 (planner), T5 (pacing) and T7 (study guard) are file-disjoint and run in parallel with them.

Logical (non-file) edges that also matter: D111 and D121 are one adoption/duplicate-guard mechanism (T1);
D112 and D117 are one latch + refcount (T8); D115's key and its purge share `data/bar_aggregator.py` /
`data/db.py` but are independent behaviours (T2, T3); D122's replay must not re-arm the `symbol_change` that
D114 always publishes (T11 reads T10's contract but both edit `ui/lwc_view.py`, so they serialize anyway).

## Deliberate non-splits (Orchestrator constraints 2)

- **D112 + D116 + D117 stay in P33-T8.** The latch (`ui/main_window.py`), the increment-never-assign refcount
  (`ui/ticker_session.py`) and the pop-out/main interaction tests are one state machine; splitting the code
  from the tests is exactly the failure the requirements warn about (A269, R210/R211).
- **D113 and D129 are separate tasks even though both edit `ui/lwc_view.py`** — they touch different functions
  (`_study_signature` vs `session_regions`) and different test files, and both waves already serialize on the
  file. Merging would put two 4–5-criterion clusters in one worker for no scheduling gain.

## Size exceptions (L, with justification — constraint 6)

| Task | Why L (rather than "three M tasks") |
|---|---|
| P33-T1 | 7 criteria, one mechanism across two files (`BarAggregator` + `TickerSession.set_bars`); splitting adoption from the priming boundary would leave two workers editing the same two files against each other. |
| P33-T2 | 4 criteria but four production files plus four declared test re-baselines; the key change (`"1m"` → `"1 min"`) is a single sweep that must land at once — a partial sweep leaves the seed and the divisor disagreeing. |
| P33-T4 | 5 criteria, one function (`plan_requests`), four test files whose duration literals become span-derived; the union and the ladder are one rewrite of the chunking loop. |
| P33-T5 | 3 criteria, but the ledger and the sliced replay are one transaction shape (per-pass all-or-nothing); separate tasks would fork `PacingManager`'s and `replay_all`'s contract. |
| P33-T6 | 6 criteria across `ui/main_window.py` + `ui/ticker_session.py`; D128's routing unregistration touches the same settle paths D119's finalise re-reads. |
| P33-T8 | 11 criteria, one state machine (above); reasoned step count ≈ 28–30 (implement 2 files, 11 new cases, audit the re-baseline group, run it in one command). Under the ~32 exception cap. |
| P33-T9 | 5 criteria, service clip + renderer clamp are two halves of one amendment; splitting them produces a service that emits a band the renderer drops (AR-P33-8). |
| P33-T11 | 4 criteria across the bridge's retention/replay, the view's durable-key handling and the page's `price_pin` handler — one protocol-shaped change. |
| P33-T12 | 4 criteria across two JS files and a real-page probe; the pin, the margins and the provider are one mechanism (S-P33-13), and the node half + page half assert the same op. |
| P33-T14 | 8 criteria but two findings that share `main.py`'s startup block: the lock's parent is created by the same deferred path the DB dialog guards (D127.2's "unwritable app-support directory" reaches D125's filesystem branch). |

## Declared re-baselines — where each one lives (constraint 3)

| Declared re-baseline | Task | Pack note |
|---|---|---|
| `tests/test_p32_overnight_band.py` (the `test_r9…` frozen-body source pin at line 345) | **P33-T9** | read_files 330–410 + `touches_files`; subject moves to the amended guard + `end = min(end, n - 0.5)`, the `end > n - 1` drop asserted absent |
| `chart_assets/lwc/controls.test.js` (magnifier release: `autoScale === false`) | **P33-T12** | read_files 540–620, 760–860 + `touches_files`; new subject `autoScale` true + zeroed margins, fake scale gains `options()` |
| `tests/test_d25_alarm_monitor.py` (the `"1m"` literal) | **P33-T2** (keys) and **P33-T15** (a burst fixture feeds `"1 min"`) | both packs name the file |
| `tests/test_d67_forming_candle.py` (prime boundary) | **P33-T1** (D121) and **P33-T6** (prime routing/ids) | both packs name it |

**D67 discovery (new, from reading the file on 2026-12-12):** `tests/test_d67_forming_candle.py::test_ac5_replay_guard_survives_adoption`
(lines 494–520) asserts the **old** behaviour — a redelivered bar at `_last_pushed_ts` with *different* values
(300/400/50/350/999) is dropped, keeping volume 5000 / high 210 / close 205. D121 makes an equal-`ts` bar
**replace** the row, so that case's redelivery half must be re-baselined (subject becomes AC-D121.1: the
completed bar replaces the primed row; a same-value redelivery is idempotent). It is declared in P33-T1's
`touches_files` and pack. `test_ac1` (the prime-skip pin, `requests == []`) stays green and is read-only there.

## Worker-facing advisories carried in the packs (constraint 4)

**P33-T12 (D124), verbatim in substance, in the task description + pack:** (a) `options()` returns the price
scale's **live internal object**, so the saved `scaleMargins` must be **copied** before `{top: 0, bottom: 0}`
is applied — otherwise the save is overwritten; (b) the node fakes' right scale needs an `options()` returning
its `scaleMargins`; (c) the real-page case pins through a **magnifier drag**, never by calling
`lwPricePinProbe` (that probe returns the provider's answer by construction and passed a dead pin — AP-P33-12).

## Probe surfaces named in the packs (constraint 5)

`lwPriceProbe()` and the `price_pin` op are named in **P33-T12** and **P33-T11** respectively (and
`lwPricePinProbe` is named as the probe that must **not** be the assertion); `AC-D124.1`–`.4` and
`AC-D122.1`–`.4` are named in the same tasks, so a worker finds its criterion without reading the plan whole.
Every task names its exact AC ids in `acceptance_criteria` and in `requirement_ids`.

## Symbol resolution (the D44 lesson)

The plan names `MainWindow._maybe_prefetch`; the method in the tree is **`MainWindow.maybe_prefetch`**
(`ui/main_window.py:1584`, alongside `maybe_issue_prefetch_wave` / `_consume_pending_prefetch`). P33-T6's
contract and pack use the real symbol. `volume_baseline.minutes_for_timeframe`, `ticker_session.aggregator_for`,
`ticker_session.ensure_rt_subscribed`, `lwc_bridge.send_channel`, `chart.js`'s `pinPriceRange`/`clearPricePin` /
`installPriceProvider`, `watchlist_panel._flash` and `instance_lock.acquire` were each checked to exist at the
cited path before being put in a contract.

## Pack-budget notes

- Every pack is ≤ 8 `read_files` and every entry carries a range. The remaining `check_tasks.py` warnings are
  the six **new** suites (they do not exist yet — pure output) and **eight of P33-T8's declared re-baseline
  suites** that could not fit the 8-file pack alongside the two production files and four representative
  fixtures. The task description names the whole 13-file group, its re-baseline rule (fresh-subscribe cases keep
  `0 + 1`; recovery cases gain `1 → 2`; no expectation deleted) and its single test command, so the worker
  reads each file as it runs it. This is a pack-budget consequence of the one-state-machine non-split, not a
  missed file.
- `doc_required: false` on every task: no USAGE/README/help text describes any of the changed behaviours, and
  the record work (`D110.3`/`AC-D110.3`/`AC-D110.6`/`FI-P32-1`) is already in `requirements.md` — P33-T9 and
  P33-T18 **assert** it and never edit it. `docs/codebase-map.md`'s P33 note is a task deliverable (P33-T18).

## Not decomposed

- **P33-6 (G9–G14):** owner-run live gates, no code, no task. `test_p33_fence.py` (P33-T18) must not claim any
  gate; the packs say so where the gate neighbours a criterion (G9 in T12, G12 in T10, G10/G11/G13/G14 in the
  data-path tasks' `requirement_ids`).
- **No escalation.** No architecture decision was needed beyond the canonical artifacts: the adoption epoch
  (S-P33-1), the latch (S-P33-9), the pacing ledger (S-P33-6), the purge marker (S-P33-3), the pin/margins
  (S-P33-13, AP-P33-11/12) and the band clamp (S-P33-14, AP-P33-7) are all decided there. No requirements
  ambiguity was found, so `docs/requirements/open_questions.md` is untouched by this run.

## Amendment 1 (2026-12-12) — P33-T11's test_command gains `-m 'not webengine'`

**Trigger:** P33-T11 came back `blocked` with a task defect, not a code defect. Its declared command ran
`tests/test_lwc_bridge.py` **without** the `-m 'not webengine'` marker that every earlier task naming that
file carries (the P30 §3 rule and P31-T3 precedent).

**Root cause (from the blocked result, not re-investigated):** two host cases behind the `webengine` marker
abort under `QT_QPA_PLATFORM=offscreen` — SIGABRT at `ui/lwc_host.py:246`, the pre-existing empty-argv abort.
The suites' `skipif` never fires because `HAS_WEBENGINE` is an **import probe** (does the module import), not a
runtime capability check (does a real Chromium context come up), so the gated cases actually execute offscreen.

**Remedy — the marker, not a harness change.** The same command with the marker passes **53 tests**, including
the four new P33-T11 cases (`P33-T11-01`–`04`) and both re-baselined suites. The harness experiments were
reverted; the working diff stays at the six declared files. `HAS_WEBENGINE` was deliberately **not** changed: a
runtime capability probe is a product decision, not a task-graph one, and the marker is the shipped convention
(`pytest.ini:5` registers it; each skip names its manual-checklist counterpart).

**Edited (exactly two fields, `diff` confirms two lines):**

- `P33-T11.context.test_command` → `… tests/test_d104_stale_claims.py -m 'not webengine' -q` (marker appended
  before `-q`, the P30-T1/P31-T3 shape).
- `P33-T11.status` → `not_started` so the next `advance` re-dispatches it. Its `blocked` result file on disk is
  left alone and will be superseded by the re-run.

Every other task object, status, dependency edge, acceptance criterion, test and pack is byte-identical
(`T1`–`T9` `done`; `T10`, `T12`–`T18` `not_started`). `meta.status` stays `READY_FOR_BUILD`.

## Amendment 2 (2026-12-12) — P33-T11 reset, and why a reset alone is not durable

**Trigger:** after Amendment 1 set `P33-T11.status` to `not_started`, the next `advance` re-consumed the
superseded `blocked` result still sitting in `docs/build/results/` and flipped the task straight back to
`blocked` — so wave 3 never really reopened, and waves 4–5 (T13–T18) were never dispatched. The build logged
`NEEDS_CODE_REVIEW` on a graph whose later waves had never run.

**Root cause (pipeline behaviour, not a task defect):** `advance` consolidates *any* result file present for a
task that is not in a terminal state. `not_started` is not terminal, and `blocked` is not terminal, so a stale
`blocked` result is still eligible for consolidation — resetting the status in the graph does not invalidate the
result on disk. A reset is therefore only durable once the superseded result is out of the results directory.

**Remedy applied:** the stale result was archived out of `docs/build/results/` (kept in `_archive`, not deleted),
*then* the status was reset. No code, no command, and no acceptance criterion was changed in this amendment.

**Edited (exactly one field, `diff` confirms one line):**

- `P33-T11.status` → `not_started`. Its corrected `context.test_command` (the Amendment 1 shape, ending
  `-m 'not webengine' -q`) is untouched.

Every other task object, status, dependency edge, acceptance criterion, test and pack is byte-identical
(`T1`–`T10`, `T12` `done`; `T13`–`T18` `not_started`), and the file's line count is unchanged. `meta.status`
stays `READY_FOR_BUILD`.

## Addition (2026-12-12) — P33-T19, the full-suite reconciliation task

**Trigger.** The P33 build reported `READY_FOR_REVIEW` with all 18 tasks `done`, and `verify_tests.py` (full
suite, 245 s) then found **8 failures that every per-task command had passed** — the same class P32 hit. Four
families, one row each:

| family | failing case(s) | why the per-task command could not see it |
|---|---|---|
| A — requirements history | `test_d60_follow_offset::test_p21_t3_ac2_history_intact`, `test_d64_batch_gate::test_p22_t5_ac1_history_intact`, `test_p20_proxy_guard::test_p20_t3_ac2_history_intact` | D129 amended D110.3/`AC-D110.3` **inside the P32 section**, so the diff against HEAD now removes lines that all three gates require to lie in the D1 block |
| B — P32 fence | `test_p32_fence::test_the_p32_allowlist_covers_the_graph_declared_paths` | it reads the **live** task graph, which is now P33's, so `P32_ALLOWLIST` can never cover it |
| C — duration pins | `test_p19_prefetch_wave::test_t01*`, `test_p7_w3_wide::test_t13`, `::test_t14` | D118 span-derives the plan duration (`1 D`/`3 D`); the cases still pin the configured `30 D` ceiling |
| D — tz replay | `test_d62_timezone_toggle::test_p22_t2_ac1` | D122's durable-key supersession retains only the latest `set_timezone` op; the case expects both |

**One task, not four** (Orchestrator direction): `P33-T19`, size `M`, `not_started`, no dependencies. T1–T18 are
byte-identical, statuses included (`done`).

**Family A is fixed as a mechanism, not a fourth carve-out.** This is the **third occurrence** — P32-T4,
P32-T5, now P33 — so `tests/d1_span.py` gains one heading-derived **amendable region**: the `### D1` block
**plus every `## Phase P<n>` section for n >= 32** (the phase-batch era, whose own sections are that phase's
amendment surface). `outside_d1_removals` is replaced by `outside_amendable_removals` (and
`amendable_line_numbers` for the pure breach function in `test_d64_batch_gate`), so a P34+ phase amending its
own section needs **no** further patch to any gate. The floor is a named constant, not a `{32, 33}` literal.

**Falsifiability is the acceptance for family A:** rewording any D41–D60 line must still fail (a reword is a
removal plus an addition, and the D41→P22 span stays byte-identical); deleting a line from D2 must still fail;
a removal inside the P32 or P33 section must be admitted; a future `## Phase P99` must be admitted with no code
change. Synthetic `tmp_path`/in-text fixtures drive every branch, so none of it rests on the live tree.

**Family B mirrors Q-98's P31 fix exactly:** the live case skips when `meta.phase != "P32"` (a skip naming the
phase, never a failure), its allowlist-constant and `SHIPPED_LWC_ASSETS` assertions stay permanent, and the
mechanism stays alive against a synthetic P32-shaped graph in `tmp_path` with one allowlisted and one
disallowed path, the disallowed one named. **`P32_ALLOWLIST` is not widened.**

**Size exception (step-fit rule, ~32 cap).** The task is `M` by the Orchestrator's sizing but carries **nine**
edit targets (eight suites + `tests/d1_span.py`) because the eight failures share one root defect each and the
Orchestrator explicitly required a single owning task. Splitting it would re-fragment the same lesson across
tasks that then disagree on the helper's name and semantics. The 9-file pack is the recorded cost; every entry
is a write target, so the pack has no read-only padding.

**No architecture decision is taken here.** The span-derivation rule (AC-D118.1), the durable-key supersession
(AC-D122.3) and the D129 amendment (AC-D110.3) are all already decided in the canonical artifacts; this task
only makes the tests assert them.

## ESC-160 round (2026-12-12) — one task, one declared residual

`ESC-160` (`TASK_MANAGER`, nice-to-have) is ESC-159's own residual: the invariant "an in-flight drag is a
dropped gesture intent" survived at the two sites ESC-159's AC wording did not reach, and `ui/lwc_bridge.py`
was left contradicting itself (`:42-44` drop-list vs `:134-141` "not an interaction op, retained per drawing
id, replay-idempotent"). Translation, not re-diagnosis: the graph gains **one** task, `P33-T20`, size `S`,
`not_started`, dependency `P33-T11` (its correctness assumes T11's corrected `:134-141` wording, which is
`done`; the edge documents the assumption and costs no parallelism). `T1–T19` are byte-identical, statuses
included.

**Shape now:** 20 tasks. The new task writes exactly two files — `ui/lwc_bridge.py` (the module docstring's
`bounded channel logs` bullet) and `tests/test_lwc_bridge.py` (the P33-T11 section comment plus the guard) —
so both `touches_files` entries are also `read_files` targets and the pack has no read-only padding beyond
the corrected-wording and retention-code context.

**The ACs are invariant-shaped, not case-shaped.** `AC-160.1` says *every* code-owned declaration must name
exactly the dropped ops and must describe `drag_drawing` as the `drawings`-channel, per-id, replay-idempotent
op; naming the two files as the instances is the test's job, not the criterion's — the ESC-159 lesson was
precisely that a case-shaped AC fixed the literal case and left the invariant broken eight lines away.

**The guard cannot redden on the plan record.** The regression reads only `ui/lwc_bridge.py` and
`tests/test_lwc_bridge.py` (a `repo`-relative `read_text` assertion, the file's existing
`test_no_out_of_scope_surface` pattern), and its needle is built by concatenation so the guard does not flag
itself — recorded in the pack as a `new` contract, since it is a real trap for this task.

### Declared residuals (not silent omissions)

1. **`docs/plan.md:11056`** carries the same clause (`drops gesture intents (symbol_change, in-flight drag,
   zoom, reset_view)`). It is the design record — Validator-owned and activated — and the task-rework lane
   does not write there; the clause is to be corrected **at the next plan amendment**, not by a build task.
   Wave packs `docs/build/wave/P33-T9.md` / `P33-T15.md` inline that sentence and are regenerated from the
   plan, so they clear with it. This is outside `P33-T20`'s write scope by design, hence the regression's
   two-file scope.
2. **`docs/tasks/task-graph.json` `P33-T11.description` and its `context.contracts`** still repeat the stale
   clause. They were preserved **verbatim** this run per the Orchestrator's instruction that `T1–T19` stay
   untouched; T11 is `done` and will not be re-dispatched, no test reads the graph, and the whole file is
   replaced at the P34 decomposition — so the residue is cosmetic and self-clearing.

## Rule (2026-12-12) — every command naming `tests/test_lwc_bridge.py` carries `-m 'not webengine'`

**The rule.** Any task whose `context.test_command` names `tests/test_lwc_bridge.py` **must** pass
`-m 'not webengine'` (marker before `-q`), whatever else the command selects. This is a standing decomposition
rule for every future phase, not a P33 patch: check it when writing the pack, before the graph is validated.

**Why (mechanism, so the rule is not re-litigated).** `HAS_WEBENGINE` in the suites is an **import probe** — it
asks whether the Qt WebEngine module imports — not a runtime capability check (whether a real Chromium context
can come up). The two host cases behind the `webengine` marker therefore execute under
`QT_QPA_PLATFORM=offscreen` and abort with SIGABRT at `ui/lwc_host.py:246` (the pre-existing empty-argv abort),
taking the whole run down with exit 134. The marker is the shipped convention (`pytest.ini:5`); the harness and
`HAS_WEBENGINE` are deliberately left alone (a runtime capability probe is a product decision, outside the
task-graph lane).

**This is the second occurrence, and the reason it is written down.** `P33-T11` hit it first (Amendment 1) and
`P33-T20` repeated it: T20's implementation was complete and its three own cases passed, yet the literal
command aborted on the pre-existing host cases — reproduced on an unmodified HEAD copy, so not a code defect.
Amending the one command each time fixes the instance, not the cause, and the same defect would be rediscovered
on every future phase touching this file. Two instances in one phase, with the fix already recorded once, is
what makes this a rule rather than an anecdote. The graph-wide check is mechanical: no command naming the file
without the marker (confirmed for all 20 P33 tasks after this amendment).

**Edited (exactly two lines, `diff` confirms):**

- `P33-T20.context.test_command` → `QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest
  tests/test_lwc_bridge.py -m 'not webengine' -q` (marker appended before `-q`, the T11/P30-T1/P31-T3 shape).
- `P33-T20.status` → `in_progress` → `not_started`. No result file exists for T20 in `docs/build/results/`, so
  there is nothing stale to archive (unlike Amendment 2's T11 case) and the reset is immediately durable.

No acceptance criterion, test, dependency edge, `touches_files`, or pack entry other than that command was
changed; `T1`–`T19` are byte-identical, `done` statuses included. `check_tasks.py` re-run: `OK: 20 tasks
validated, execution_graph.json written`. `meta.status` stays `READY_FOR_BUILD`.
