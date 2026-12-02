# Task Manager notes — Phase P31 (tick-driven forming candle)

## Baseline

`meta.baseline_commit = 563532f` — the run's actual HEAD (the P31 plan-approval commit), not the plan
section's `b9daca6`. The delta is docs-only (`docs/plan.md`, `docs/architecture.md`, `docs/codebase-map.md`)
and every one of those paths is already inside the P31 allowlist's `docs/` entry, so the scope record is
unchanged; using the run's commit means the fence's diff listing starts where the build actually starts.
Every recorded/baseline diff in the packs names that commit (read from `meta`, never hand-typed).

Waves follow the approved plan, no re-scope: **P31-T1 → (P31-T2 ∥ P31-T3) → P31-T4**.

## Translation notes (plan → graph)

1. **`_slot_matches` is new, not existing.** The plan calls `_slot_matches(idx, op)` "the existing guard",
   but no such symbol exists in `ui/lwc_bridge.py` (or anywhere in `ui/`). The *behaviour* is fully
   specified in the plan (the slot must hold the same op kind, series and first `ts`, else the update
   appends), so this is a naming translation, not an undecided choice: P31-T3 carries it as a `new`
   contract. No `existing` ref was written for it (a ref that does not resolve would fail the graph).
2. **P31-T4 does not edit `docs/codebase-map.md`.** The plan lists the map under P31-04's files, but the
   map is Plan-owned and explicitly denied to build workers (`agents/build_worker.md` edit deny list:
   `"docs/codebase-map.md": deny`). The P31 note the plan asks for is already present at the run baseline
   (`docs/codebase-map.md:720-770`, committed in `563532f`), so P31-T4 **asserts** it read-only
   (`tests/test_p31_fence.py`) instead of rewriting it. Scope unchanged; no worker is asked to write a
   file it cannot write.
3. **Scope record needs untracked files.** The new suites (`test_d105_d106_tick_candle.py`,
   `test_d107_d109_tick_line.py`, `test_p31_page_path.py`, `test_p31_fence.py`,
   `chart_assets/lwc/historical_row.test.js`) are untracked while the build runs, and
   `git diff --name-only <baseline>` does not list untracked files — a fence built on the diff alone would
   be vacuous for exactly the files this phase adds. P31-T4's scope test asserts the **union** of the
   tracked diff and `git ls-files --others --exclude-standard`.
4. **P31-T3's `test_command` carries `-m 'not webengine'`.** `tests/test_lwc_bridge.py` contains
   `@pytest.mark.webengine` cases, so any command naming it must deselect them. Every other suite named in
   the four `test_command`s was checked and carries no `webengine` marker.
5. **The two declared existing-suite edits** (`tests/test_d69_d70_bridge_contract.py` — one docstring
   sentence + `test_ac2`'s log-fidelity assertions; `tests/test_p11_symbol_memory.py` — the fresh-frame
   observation window) are in P31-T3's `touches_files`/exit condition and in P31-T4's allowlist. No other
   case is authorised to move, and no behaviour is re-baselined.

6. **One plan filename corrected.** P31-01's exit condition names `tests/test_p21_follow_offset.py`,
   which does not exist; the follow-offset suite in the tree is `tests/test_d60_follow_offset.py`. The
   pack names the real file (same selection intent, no scope change). Every other suite named in the four
   `test_command`s was confirmed present.

## Sizing

P31-T1/T2/T3 = M, P31-T4 = S (the plan's labels). Step-fit: the largest wave (P31-T3) has 8 packs-worth of
read surface and 12 tests but a single production story; no task needed the invariant-shape exception
(>~32 steps), so none is recorded.

## G7 — owner-run, claimed by no case

Per the plan and `AP-P31-8`: **no** case, exit condition or artifact claims that live TWS accepts both a
tick line and an RT-bar line for one contract, that the candle visibly moves between bar edges in a real
window, or that a forced reconnect resumes both lines live. P31-T4's fence docstring records that fact;
it does not assert it.

## Coverage summary

| Task | ACs | Tests | Files written |
|---|---|---|---|
| P31-T1 | AC-D105.1, AC-D105.3, AC-D106.1–.4, AC-D108.1 (data half) | 11 | `ibkr/realtime_bars.py`, `data/bar_aggregator.py`, `ui/ticker_session.py`, `ui/lwc_view.py`, new suite |
| P31-T2 | AC-D107.1–.3, AC-D109.1–.2 | 10 | `ui/ticker_session.py`, `ui/main_window.py`, new suite |
| P31-T3 | AC-D105.2, AC-D106.1–.3 (page leg), AC-D108.1–.2, S-P31-6, DG140 | 12 | `ui/lwc_bridge.py`, `ui/lwc_view.py` (`release_resources`), two declared suite edits, new pytest suite, new node suite |
| P31-T4 | AC-D109.3, PINS, DG140, SCOPE | 7 | new fence suite (map asserted read-only) |

No `ESCALATED_TO_PLAN` entry: the approved artifacts settle every choice these tasks needed.
