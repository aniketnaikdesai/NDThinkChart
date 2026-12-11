# Task Manager notes — Phase P32 (D110, the grey overnight session band)

**Baseline:** `5155a8f` (HEAD at planning) plus the analyst's uncommitted `docs/` draft. The task graph's
`meta.baseline_commit` carries it for the fence's `git show` / `git diff` comparisons; no hash is copied into
a test. Sources: `docs/plan.md` § P32 (`Status: READY_FOR_TASK_MANAGER`), `docs/architecture.md` § P32
(Frozen Interfaces), `docs/plan_review_P32.md` (**APPROVED**), `docs/requirements/requirements.md` § P32.

**Lane:** lite — all five tasks are `M`. No task needs `L` (the fifth, `P32-T5`, is the 2026-12-11
amendment recorded at the end of this file).

## Graph shape vs the plan's three waves

The plan names three waves (`P32-01 → P32-02 → P32-03`). The graph keeps that order and file-ownership
sequence, but splits the middle wave, whose single task carried 7 files and ten new/updated cases:

| Task | Plan wave | What it owns |
|---|---|---|
| `P32-T1` | P32-01 | `session_bands`' third kind, the `start_date − 1 day` loop start, the docstrings, the updated three-day case, the new suite's service half (s1–s6) |
| `P32-T2` | P32-02 (first half) | `SESSION_COLORS`' overnight key, the four view docstring sites, the JS mirror, the node envelope case, the four declared existing-case updates, r8 + r9 |
| `P32-T3` | P32-02 (second half) | the renderer evidence r1–r7 appended to `tests/test_p32_overnight_band.py` |
| `P32-T4` | P32-03 | the phase fence, the contract pins, the scope record, the map/doc record, G8's no-claim |

**Why split P32-02 (sizing rule, step-fit):** the plan's own estimate is `S`, but the honest action count is
~30–35 (7 files, 2 production docstring clusters, 1 mirror, 1 node case, 5 declared case updates, 8 new
cases, 6 suites to run). That is past the ~20-step target and near the 40-step ceiling before the first
failure iteration. `P32-T2` (implementation + enumerations + pins) and `P32-T3` (renderer evidence) each fit
~20–22 steps, share the new suite file, and are joined by a dependency edge, so the plan's seam rationale
(service instants → rendered regions → record) survives intact. The aggregate file set is exactly the plan's
P32-02 list, so the plan's exit condition is unchanged.

`P32-T4` is `M`, not `L`: it is one test file modelled on `tests/test_p31_fence.py`, no production code.

## Hard constraint: `session_regions`' gates are never edited

The phase's ledger rows #4–#8 are true by non-modification. `P32-T2` adds a source-shape pin (the early
return, the futures branch, the covered-bar test, the `0 <= from < to <= n-1` guard and the
`SESSION_COLORS.get(kind, SESSION_POST_COLOR)` paint are all still present); `P32-T3` asserts the gates'
behaviour through `session_regions`' inputs, never by editing the function. No production gate is edited; the only test-file edit outside the phase's own suites is `P32-T4`'s re-expression of `tests/test_d64_batch_gate.py::test_p22_t5_ac1_history_intact` — see the amendment record below.

## Deviations from the plan's letter, with reasons

1. **`P32-03`'s map deliverable is read-only here.** `docs/codebase-map.md` is Plan-owned
   (`AGENTS.md` ownership table) and on the Build Worker's deny list, so `P32-T4` asserts the P32 note and
   the slash-free `(root)` skeleton row instead of writing them. The plan review records the note already
   present at `docs/codebase-map.md:772-795`; a stale note is reported by the worker, not hand-edited.
2. **No `docs/pending_doc_sync.md` write/delete.** The file is already deleted in the working tree (the Q-96
   entry was folded into `usage.md` at planning) and the path is Build-denied; `P32-T4` asserts its absence
   and the folded clauses' presence.
3. The `chart_assets/lwc/` allowlist counts **shipped** assets only: `overlays.js` is the one asset; the
   `envelope.test.js` change is a test file, not a page asset. The fence implements that distinction.

## Escalations

None. Every architectural choice P32 needs is settled in `architecture.md` § P32 (A258–A264, FI-P32-1,
S-P32-1…5); no `ESC-PLAN` entry is open. No open `escalations.json` entry is routed to `TASK_MANAGER`.

## Test commands (offscreen / node gate, verified against the repo's runner)

- `P32-T1`: `QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest tests/test_session_service.py tests/test_p32_overnight_band.py -q`
- `P32-T2`: `node --test chart_assets/lwc/ && QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest tests/test_lwc_overlays.py tests/test_p12_mode_parity.py tests/test_d48_presentation.py tests/test_p32_overnight_band.py -q`
- `P32-T3`: `QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest tests/test_p32_overnight_band.py -q`
- `P32-T4`: `QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest tests/test_p32_fence.py tests/test_d64_batch_gate.py -q`

## Amendment 2026-12-11 — `P32-T4` widened for the D41–D60 history gate

**Why.** `P32-T4`'s own fence (15 cases) is green, but the task command also runs
`tests/test_d64_batch_gate.py::test_p22_t5_ac1_history_intact`, which asserts that the
`docs/requirements/requirements.md` diff against `HEAD` contains **no removed line at all**. P32 amends D1 **in
place** by owner decision (the session table, `AC-D1.1`, `AC-D1.2`, plus the new `AC-D1.5`), so that gate reds by
design and cannot be fixed inside `P32-T4`'s former footprint (`tests/test_p32_fence.py` only). This is a
decomposition fault, not a build defect: the graph under-declared the file the phase necessarily moves.

**What changed (P32-T4 only; T1–T3 untouched, statuses `done` preserved verbatim).**

- `touches_files` gains `tests/test_d64_batch_gate.py`; the context pack gains it as an `edit:` read
  (`148-175` the gate, `56-66` `_git`), and `phase_is_closed` stays marked read-only.
- New AC `AC-D64.3-D1AMEND` + tests `P32-T4-08` (synthetic-git fixtures: D1-only amendment green, D41–D60 reword
  red, whole-block deletion red) and `P32-T4-09` (the live gate green on the real tree).
- The gate is **re-expressed, not relaxed**: it keeps every presence pin and replaces the blanket
  "no removed line" assertion with (a) the D41–D60 span — `### D41` heading to `## Phase P22` heading,
  heading-derived — byte-identical between `git show HEAD:…` and the working tree, so a reword of any D41–D60 line
  fails; (b) every removed old line attributed to the `### D1` block's span in HEAD's copy (the block carrying
  `#f59e0b`; the P32 section's `### D1 amendment …` heading is not that block), so any removal outside D1 — in
  D41–D60 or in `AC-D1.3`/`AC-D1.4` — fails; (c) the working-tree D1 block must still exist and still carry its
  four session row names, its three colours and `AC-D1.1`–`AC-D1.4`, so deleting the block wholesale fails instead
  of passing vacuously. Verified against the live tree at `HEAD 5155a8f` (the graph's `baseline_commit`): the ten
  removed old lines are `1430–1443`, all inside HEAD's D1 block (`1421–1453`), and the 2 585-line D41→P22 span is
  byte-identical.
- `AC-D110.5` and `P32-T4-05` now name `tests/test_d64_batch_gate.py` in the phase allowlist. The fence's
  hardcoded `P32_ALLOWLIST` must stay a **superset** of the graph's declared paths, while `SHIPPED_LWC_ASSETS`
  stays exactly `{"chart_assets/lwc/overlays.js"}` — the gate is a test file, not a shipped LWC asset.
- `P32-T4.status` reset to `not_started` so the widened task is re-dispatched; no fifth task, no renumbering, the
  task stays `M` (7 pack files, 2 edited files, ~30 steps — inside the M band, no size exception needed).

No `ESC-PLAN` entry is opened: the amendment above is test re-expression under a decision the owner already
made, and it needs no architectural choice beyond what `architecture.md` § P32 settled.

## Amendment 2026-12-11 (second) — `P32-T5`: the seven full-suite failures, re-expressed as gates

**What happened.** P32 reported `READY_FOR_REVIEW` and every per-task command was green, but the full
suite (`verify_tests.py`, 231 s) reds seven cases. None is a new defect in the overnight band and none is a
build-worker error: five are gates that pin the **pre-D1 requirements bytes** and two are P31 fence cases that
read the **live** task graph, which is now P32's.

**This is a plan enumeration miss.** The P32 ledger listed the phase's own fence (`P32-03`) but not the
pre-existing gates the phase necessarily moves. Enumerating a phase's delta is not only "which files does the
new code create" — it is also "which existing gates assert a property this phase's authorised amendment
falsifies". Two families were missed:

1. **The pre-D1 requirements history gates** — `tests/test_d60_follow_offset.py::test_p21_t3_ac2_history_intact`,
   `tests/test_p20_proxy_guard.py::test_p20_t3_ac2_history_intact` (blanket "`git diff HEAD` is empty"), and
   `tests/test_p14_cache_guard.py::test_t34_history_markers_intact`,
   `tests/test_p14_cache_guard.py::test_p28_t14_pin_matches_live_span`,
   `tests/test_p15_surfacing.py::test_t33_history_markers_intact` (protected-span / re-pin digests). The owner
   decision of 2026-12-10 amended D1 in place inside that span; every one of these reds by design. `P32-T4`
   already re-expressed the sibling gate (`tests/test_d64_batch_gate.py::test_p22_t5_ac1_history_intact`) —
   these five were its unenumerated siblings.
2. **The two live-graph cases in `tests/test_p31_fence.py`** — `test_every_graph_declared_tests_path_is_in_the_allowlist`
   and `test_the_under_declaration_guard_still_executes`. Both read `docs/tasks/task-graph.json`, which by
   construction holds the current phase; a P31 allowlist can never be a superset of P32's `tests/` paths.

No worker is blamed and no acceptance criterion is relaxed: the failures are an artefact of a graph/ledger
that under-enumerated the gates the phase moves.

**What changed in the graph.** Exactly one task added — `P32-T5` (`M`, `not_started`, depends on T1–T4).
`P32-T1`…`P32-T4` are byte-identical to the previous graph, statuses `done` preserved, no renumbering, no
reset. `docs/tasks/task-graph.json` is still serialised by `json.dumps(…, indent=2)`; the four existing task
objects round-trip unchanged (verified by comparing the serialised task lists before/after).

`P32-T5` re-expresses, never relaxes, all seven:

- **D60 / P20** keep every presence pin and replace "no removed line at all" with the D1 carve-out: HEAD's
  `### D1` block is located by heading, and every removed old line of `git diff -U0 HEAD` must fall inside
  its span (a reword outside D1 still fails, naming the line and its old number). Live tree: the ten removed
  old lines are `1430–1443`, all inside HEAD's D1 block (`1421–1453`).
- **P14 ×2 / P15** digest the same protected span (marker sentence → `\n### D53 `) with the D1 block elided
  and carry one identical new pin, recorded with a comment naming the 2026-12-10 decision and the elision
  rule. **Reading correction:** `test_p28_t14_pin_matches_live_span` pins the *protected-span* digest, not a
  whole-file digest (verified at `tests/test_p14_cache_guard.py:474-477`); the elision applies to that span.
- **P31**'s graph guard becomes phase-scoped (`skip` unless `meta.phase == "P31"`, same idiom as
  `test_the_delta_scope_is_inside_the_p31_allowlist`) while its mechanism stays alive: the decision is a pure
  function over a graph path, exercised against a synthetic P31-shaped graph in `tmp_path`.

**One helper, one owner.** `tests/d1_span.py` is the single definition of the heading boundary, the D1
selection, the elision and the removal attribution. `tests/test_d64_batch_gate.py` and
`tests/test_p32_fence.py` lose their private copies and import it under their existing names (behaviour
identical: `_d1_block` still returns `None` when absent; the P32 fence keeps a thin assert-non-None wrapper),
so the five gates and the two earlier sites cannot drift. The new falsifiability suite is
`tests/test_p32_d1_span.py`.

**Cross-gate consequences the task must honour** (found while scoping, recorded here so the Code Reviewer
does not have to rediscover them):

- `tests/test_p28_t14_repin_is_pin_only` textually anchors both fence bodies and the pin comment; the elision
  call is added as a *fourth* anchor and the two relaxed forms stay banned.
- `tests/test_p30_fence.py::test_the_repin_comments_say_the_marker_is_byte_identical` requires the comment
  above each pin site to carry `4de9f5642c`, `preamble sentence` and `byte-identical`; the new paragraph is
  appended inside the same contiguous block, so all three survive (the new pin is recorded, the old fragment
  is cited as superseded).
- `tests/test_d64_batch_gate.py::test_p22_t5_ac3_guards_adjudicated_and_page_core_green` asserts both guard
  files contain `'"diff", "HEAD"'` and `'stdout.strip() == ""'`; it must be re-pointed to the carve-out form,
  never deleted.
- `P32_ALLOWLIST` (`tests/test_p32_fence.py:108-123`) must gain this task's seven declared paths or the phase
  scope record reddens on its own amendment. `SHIPPED_LWC_ASSETS` stays exactly
  `{"chart_assets/lwc/overlays.js"}`.

**Size.** `M`, one task, no `L`. Honest action count ≈ 28–30 (7 files read, 7 edited, 2 created, 1 digest
computation, 3 suite runs, 1 report), i.e. inside the ~32 step exception cap rather than the ~20 target. The
exception reason is recorded here per the sizing rule: this is one invariant family (a requirements decision
must not be re-litigated by a gate) whose single-owner property would be broken by splitting it — and the
amendment was directed as exactly one task.

No `ESC-PLAN` entry is opened: every choice here is test re-expression under a decision the owner already
made (2026-12-10, the overnight band), plus mechanical re-pinning. No open `escalations.json` entry is routed
to `TASK_MANAGER`.
