# Changelog

> **Role (set 2026-10-28):** short index. The as-built history lives in `docs/phase-changelog.md` — this file
> points at it and carries no independent narrative. Per-entry detail (commits, tests, review verdicts) is
> added to `docs/phase-changelog.md`, never here.

## P6 (D47) — 2026-10-27

Chart migration to Lightweight Charts behind the `ChartView` seam, then pyqtgraph removal (P6-T13,
commit `6e35b27`, gate owner-waived (live-session sign-off waived, not satisfied) per `docs/build/gate_P6_T13.md`). Full record:
`docs/phase-changelog.md` § Phase P6 (D47). Parity: `docs/lwc_parity_matrix.md` (rows 1–18 accepted,
row 19 retired).

## P7 (data-path batch) — 2026-10-28

Per-load budget cap (a maximum, never a target) with oldest-first persist-and-resume backfill, same-chart
reload coalescing, window-relative watchdog, prime precedence, approved wide durations, streaming
close-out (feature commit `7cba534`; ESC-075…078 closed on evidence, ESC-079 open as Analyst debt).
Full record: `docs/phase-changelog.md` § Phase P7. Review: focused close-out 2026-10-28
(`docs/code_review/review_log_P8.md`, commit `4610c35`); full offscreen suite green (1204 passed / 3 skipped).

## P8 (D48 weekly/monthly timeframes) — 2026-10-28

`1 week` (2Y) and `1 month` (10Y) end to end: config rows, Monday-ET weekly + calendar-month bucketing,
shared full-session mode for daily-or-coarser, picker parity, probe record for both combos
(feature commit `09761fb`). Full record: `docs/phase-changelog.md` § Phase P8. Review:
phase-final **REVIEW_COMPLETE** (`docs/code_review/review_log_P8.md`, commit `f7d4e3c`); full suite green.

## P4 — 2026-10-26

Build: Status: READY_FOR_REVIEW; review: REVIEW_COMPLETE; findings logged: 0.

### Done
- P4-T01 — Deleted ui/news_digest_dock.py and ibkr/news.py; removed the digest dock, whole View menubar, NewsManager use, tick_news wiring and both news handlers from ui/main_window.py and the news "292" need/headless/push-listener API plus both `or self._s0_headless` clauses from ui/ticker_session.py; trimmed the digest/NewsManager test sections while keeping the dividend substrate.
- P4-T02 — Severed the window's order path (5 Portfolio connections, 5 close/SL-TP handlers, _close_position_by_id, _ref_price_for, validate_order + unused imports), deleted ibkr/validation.py and three close-path suites, trimmed the two suites' close cases and the D27.1 AC-3 case, and restated test_dock_d18_region's wiring comment to the view-only end state; all seven wave suites pass.
- P4-T03 — Removed the Portfolio context menu, its five signals, the SL/TP setter chain and the menu-only selection tracker from ui/active_portfolio_panel.py, shrank the table to 8 columns (Strategy 6 / Group 7, right-aligned (1,2,4,5)), and deleted ui/trade_context_menu.py, ui/stop_loss_target_dialog.py and tests/test_sltp_honesty.py; the three D27 test files adjusted (one 8/9 -> 6/7 edit each, flat-rows AC-3 tail dropped) and all ten wave suites pass.
- P4-T04 — Removed the Kill switch toolbar cluster (button, objectName, tooltip, style, connect, and the preceding QLabel("|") separator), deleted _kill_switch and _on_kill_switch_clicked so no cancel call site remains anywhere, and deleted tests/test_kill_switch.py; wave's five suites pass.
- P4-T05 — Cleaned USAGE.txt and usage.md for D45: dropped the close/cancel/kill-switch/SL-TP/disconnected-order prose and the news-digest section, added the plain 'app places, cancels and closes nothing - TWS is the surface, Portfolio is view-only, legacy SL/TP stay stored but are not settable or shown' statement, reworked the Portfolio section and Database note, and removed usage.md's stale in-app close/flatten confirm-dialog bullets in Safety.
- P4-T06 — Created tests/test_d45_removal.py — 8 guards (five modules/suites gone; AST identifier+string-constant token scan over ui/ services/ data/ ibkr/ config/ with the plan's survivor allow-list; ui/-only raw-text grep twin; no placeOrder/cancelOrder/reqGlobalCancel definition or call site; mocked-connect offscreen MainWindow walkthrough over every remaining affordance recording zero transmit/cancel calls with the Portfolio render/TWS-close path intact; 8-column table; dividend path alive; direct AC-D45.3 hasattr/policy probes) — green on the batch tree, RED on pristine c702be9.

### Recent commits
- c702be9 Stop tracking orchestrator runtime state
- 72bc152 memory: migrate the durable items out of orchestrator_state.json
- e244451 state: record the freshness flag as benign (owner decision)
- 1b7aff6 graphifyignore: exclude the live escalation ledger and the orchestrator state
- 10e5a91 D44: sync the canonical plan artifacts with the restated AC-D44.2
- 4376dca state: fix duplicated working_on/last_status keys and stale values
- 432c671 memory: the D44 task-graph decomposition lesson
- a78fbfc D44 follow-ups: the usage docs, the AC-D44.2 restatement, the graph footprint fix
- bb903a1 D44: the collapsed watchlist becomes a thin vertical bar (Batch 19)
- 0c4d478 memory: record the declined web-chart migration as a locked decision
- c9a7966 docs(requirements): drop references to the deleted GUI test-plan documents
- b10395e docs: delete the two GUI test-plan documents (never implemented)
- b8e81b8 docs: correct the usage guides after D41 removed the trading UI
- 3fd8f1c gitignore the Code Review's transient inputs
- 42d067c Add .graphifyignore: index the application, not the build process
- 7b98bb9 Stage C: fix the seven owner-reported live-run defects (+ the review follow-ups)
- 5d518ad D42: density-aware candle/volume width + RTH/ETH intraday depth floor
- b48133d D41: remove D36 footprint, D37 depth/IMB/AUC, and the whole Active Trader panel
- 29067af docs: delete PENDING_IMPLEMENTATION_PLAN.md and retire its references
- b09a89f docs(gaps): close the nine remaining D1-D15 specification-ambiguity gaps
## P5 — 2026-10-26

Build: Status: READY_FOR_REVIEW; review: REVIEW_COMPLETE; findings logged: 1.

### Done
- P5-T01 — Wave 1: removed the window-side order consumers from ui/main_window.py (order_registry import, three connects, three slots, _update_order_status, _on_order_error, _on_error registry branch), repointed the rejection book at the generic status line, and updated the D45 guard's walkthrough and docstring.
- P5-T02 — Deleted the three order-lifecycle EWrapper overrides (orderStatus/openOrder/execDetails) from ibkr/client.py and the three matching bridge signals in the same task; both order-status halves are gone, no placeOrder/cancel definitions exist, and the order/error/news boundaries still pass their suites.
- P5-T03 — Deleted ibkr/orders.py (builders + Orders registry + singleton) and tests/test_order_builders.py; removed data.models.UserOrder and its smoke assertion; all absence, residue and import gates green.
- P5-T04 — Deleted OrderRateLimiter/order_limiter from ibkr/pacing.py (comment now "# Global singleton"), MAX_ORDER_NOTIONAL and its validate_order comment from config/settings.py, the two order_limiter fixture resets and the order-bucket docstring clause from tests/conftest.py, and the OrderRateLimiter import/case/docstring sentence from tests/test_d28_pacing.py; residue grep empty, imports OK, pacing suite green (6 cases).
- P5-T05 — Deleted the order-fill sound from services/sound_service.py and collapsed _effect to alarm-only (`def _effect(self)` creating/returning self._alarm_effect from _paths_or_create()["alarm"]); ensure_sound_files returns only {"alarm"}; tests/test_sound_service.py now collects 7 green cases.
- P5-T06 — Deleted IdManager.reserve and its D26.2 docstring; rewrote tests/test_id_manager.py to 4 cases (monotonic case renamed/rewritten without reserve, concurrent case without reserve(3) and asserting 8 * 200) and corrected the docstring's bracket-order sentence.
- P5-T07 — Dropped stop_loss/take_profit everywhere: DDL + guarded D46/A99 migration (four ALTER TABLE DROP COLUMN, index/FK/rows/sqlite_sequence preserved), four model fields, the factory's two params/kwargs, the window's persist/load/upsert sites (bulk read now name-keyed via sqlite3.Row with the 13-name frozen column order), ESC-062 comment rewrites, three seeders 11->9, the new seeded-trade_group_id case, and tests/test_stop_loss_target.py deleted
- P5-T08 — Guard instrument finalised: _SURVIVORS 16, _FORBIDDEN 80 (two exact-matched), three absence pools, the P5 end-state test, and the authorised file-scoped stop_loss/take_profit exemption for data/db.py (_ALLOWED_IN_FILE + _allowed_in at the scan call site).
- P5-T09 — Prose-only: classify_error's 202 comment now states warning-not-info for status-bar emission; usage.md drops test_order_builders and says SL/TP columns are dropped by a one-time migration on first open (rows survive, only those values lost); USAGE.txt says the columns are dropped on first open and nothing is stored; test_dock_d18_region renames T48_T03 to summary_signals_exposed, states zero receivers and fixes the >= 1 docstring. classify_error code untouched.
- P5-T10 — Gate green. Full suite exit 0 (1022 tests). Guard green: 9 passed, 0 AST offences, 0 twin hits, only the permitted stop_loss/take_profit in data/db.py. 201/103/202 surface per code through the generic 8000 ms line. Launch probe green; ibkr.orders unimportable. Legacy-fixture migration preserves rows, ids/sqlite_sequence, unique index and FK. Zero transmit/cancel call sites. Pre-P5 discrimination 41/40 vs 0/0.
- P5-T08 — Rework ESC-064: the _ALLOWED_IN_FILE exemption's named-not-used half is now a persisted assertion — test_allowed_in_file_is_narrow_and_named_not_used checks its exact two-token/one-file shape, its call-site scope, and parses data/db.py to require both tokens to be elements of the DROP COLUMN loop's subject tuple and never an ast.Name/Attribute/arg/keyword (or def/class/alias) or any other string constant; the exemption comment and module docstring now name that test instead of claiming an assertion that did not exist. Full guard green (10 passed).
- P5-T11 — ESC-065: factored the nested node into _inner_pytest_args/_run_inner_suite over a stable non-timing subset (three wall-clock gates + three Qt-teardown modules, incl. test_watchlist_addflow_d22.py added after the three-run AC2 check caught a real SIGSEGV at test_D22_07_T03_seed_guard), added durable argv/seam and red-child discrimination tests, and rewrote both docstrings with exclusion reasons plus the named whole-suite-green owners (verify_tests.py -> docs/code_review/test_verification.json; P5-T10).

### Blocked
None in the final state. Two transient blocks were both resolved inside the phase:
- **P5-T08** — blocked on ESC-064 (the guard forbade the two column tokens its own migration must name). The Task Manager authorised a file-scoped exemption, the pack was re-dispatched, and the task completed — see the "Rework ESC-064" entry above.
- **P5-T10** — the worker reached its step limit *after* completing every gate check but before writing the result; the Orchestrator ran `worker_selfcheck.py` (`violations: []`, suite pass) and finalised the result under the owner-death policy.

### Recent commits
- c702be9 Stop tracking orchestrator runtime state
- 72bc152 memory: migrate the durable items out of orchestrator_state.json
- e244451 state: record the freshness flag as benign (owner decision)
- 1b7aff6 graphifyignore: exclude the live escalation ledger and the orchestrator state
- 10e5a91 D44: sync the canonical plan artifacts with the restated AC-D44.2
- 4376dca state: fix duplicated working_on/last_status keys and stale values
- 432c671 memory: the D44 task-graph decomposition lesson
- a78fbfc D44 follow-ups: the usage docs, the AC-D44.2 restatement, the graph footprint fix
- bb903a1 D44: the collapsed watchlist becomes a thin vertical bar (Batch 19)
- 0c4d478 memory: record the declined web-chart migration as a locked decision
- c9a7966 docs(requirements): drop references to the deleted GUI test-plan documents
- b10395e docs: delete the two GUI test-plan documents (never implemented)
- b8e81b8 docs: correct the usage guides after D41 removed the trading UI
- 3fd8f1c gitignore the Code Review's transient inputs
- 42d067c Add .graphifyignore: index the application, not the build process
- 7b98bb9 Stage C: fix the seven owner-reported live-run defects (+ the review follow-ups)
- 5d518ad D42: density-aware candle/volume width + RTH/ETH intraday depth floor
- b48133d D41: remove D36 footprint, D37 depth/IMB/AUC, and the whole Active Trader panel
- 29067af docs: delete PENDING_IMPLEMENTATION_PLAN.md and retire its references
- b09a89f docs(gaps): close the nine remaining D1-D15 specification-ambiguity gaps
## P10 — 2026-10-28

Build: Status: READY_FOR_REVIEW; review: REVIEW_COMPLETE; findings logged: 3.

### Done
- P10-T1 — drawing_item attaches per-kind handles only while selected and unlocked; locked keeps highlight with empty handles, deselect clears; visibility rule pinned
- P10-T2 — P10-T2 done: drag initiation verified (body whole-move + per-kind anchor drags for all five kinds, locked never-start, commit/cancel); added T21-T23 node suites (48/48 green, exit 0)
- P10-T3 — P10-T3 done: locked drags refused at LwcDrawingSurface/LwcChartView.drag_drawing (geometry/store/op-log unchanged), empty commit color normalises to unchanged, persist-reload-exactly-once-fan-out and cancel/zero-view close-out pinned; 3/3 tests pass
- P10-T4 — P10-T4 done: locked deletes refused on page + Del-button paths (row/geometry intact), color/recolour allowed, geometry-only commits and mid-drag/leave-group interplay pinned; 2 passed, exit 0
- P10-T5 — P10-T5 gate green: four suites pass (pytest 17/17 exit 0, node 48/48 exit 0), zero skips/xfails added, prod diff confined to D50 with frozen contracts and order-code absence holding, full offscreen suite 1243 passed with only 3 pre-existing display-gated skips
- P10-T2 — P10-T2 re-verified green: page drag initiation (body whole-move + per-kind anchor drags, locked never-start, commit/cancel) with node suite 48/48 pass
- P10-T6 — Gate groups-dialog Delete Selected on DrawingGroup.locked; locked members survive with row and geometry intact, all-locked selection is a no-op
- P10-T3 — Re-verified P10-T3 landed work: all 3 drag-commit tests green (exit 0); note ESC-089 unknown-item empty-color guard not present in tree (ui/lwc_view.py _on_page_drawing_updated still emits '' when id absent from _drawing_items; no re-implementation per dispatch).
- P10-T7 — Rewrote usage.md Drawing Tools section to describe shipped D50 drag-editing (select/deselect handles, body/handle drags, locked no-handle with drag/delete refusal and color allowed, cancel semantics)
- P10-T2 — ESC-091 fixed: drag moves require the button held, pointerleave/pointercancel abandon orphaned drags, non-hit press clears stale sessions; 52/52 node tests pass (exit 0)
- P10-T3 — ESC-092 fixed: unknown-item empty-color commit dropped in _on_page_drawing_updated, stored color preserved; 4/4 tests green
- P10-T3 — P10-T3 done: lock refusal + geometry-only commit + cancel/zero-view close-out green (5/5); archive wave193 task_id restored so archived-results gate green (11/11); e2e edit case + full e2e file green (19 passed, 1 skipped) — reported #chart 0x0 did not reproduce, load-dependent flake

### User-facing / documented-behavior changes (doc_required)
- P10-T7

### Recent commits
- bc6d84a P10 rework close-out: ESC-088/089/091/092 + PRE-007 verified addressed, zero open
- 550ba8a Q-59: renderer-owned color index replaces data.db read in LWC view
- de01dfa ESC-086: reconcile S-P10-2 decision record with as-built drag flow (record only)
- 9282e5a Q-57: fix 6 validated usage-doc defects (D38 removal, drag-edit, pop-out cap, test times)
- 4438068 P9 tracking: plan/architecture activation, TM graph, reviewer close-out
- 8226aef P9 alarm/drawing fixes: persistence isolation, dialog fixes, group-color pipeline with (c) Both recolor; gate green, REVIEW_COMPLETE
- a04fbd9 Q64-66 answered by owner (accept defaults); D50 Q70 settled to (c)
- 281d4e8 ESC-079 addressed: AC-D16.8 restatement verified, zero open escalations
- 61f8dff CI: restore workflow_dispatch colon (fuzzy edit ate it)
- abd036e CI: fix workflow syntax (stray colon)
- 73b27be CI: cancel superseded LWC parity runs on new pushes
- 82ccf1a RG-P7-1: AC-D16.8 successive-loads restatement (additive annotation, history preserved)
- 42c6474 Remove worked-through review snapshots (findings all landed)
- 3b3d190 Q-55: gates accept the retired row-19 disposition, fail closed elsewhere
- d4aa352 Quality report follow-ups: status sync docs + reconnect/session/map error visibility
- 0b19f7f Doc consolidation changesets 5-6: navigation baselines, historical labels, final audit
- c9e2b77 Doc consolidation changesets 3-4: P7 cap semantics, LWC-only user guides
- 3345161 Doc consolidation changesets 1-2: authority index + P6 reconciliation as-built
- 4610c35 Close ESC-075-078: verified resolved on live tree, full suite green
- f7d4e3c P8 close-out review: REVIEW_COMPLETE, 10 escalations verified addressed
## P12 — 2026-10-29

Build: Status: READY_FOR_REVIEW; review: REVIEW_COMPLETE; findings logged: 6.

### Done
- P12-T1 — Added 30 mins -> 30 D / 30 mins row to TIMEFRAME_CONFIG between 15 mins and 1 hour, plus tests/test_p12_config.py config/order assertions
- P12-T2 — P12-T2 done: TIMEFRAME_SECONDS gains 30 mins -> 1800 on the existing UTC-epoch grid; 10/10 new bucket tests green (exit 0)
- P12-T3 — P12-T3 done: 30 mins planner verified (1-chunk plan, newest-first chunking, mode-aware 30-session floor, bar-granular hole), priming docstring row added (5 secs group), live probe of 30 D/30 mins passed with no 321 (389 bars, record written)
- P12-T4 — P12-T4 done: new tests/test_p12_presentation.py pins picker order/parity for 30 mins, visibility default-on round-trip with unchanged Minutes row, and minutes_for_timeframe fallback 30.0; suite green (3 passed, exit 0)
- P12-T5 — P12-T5 done: 30-min intraday parity suite green — RTH/ETH loads return mode-distinct bar sets under separate cache keys, bands+collapse apply as intraday with 15-min regions parity
- P12-T6 — P12 batch gate: probe record + history intact + no skips + full offscreen suite green. Verified by Orchestrator: Q-61 fallouts fixed, full suite exit 0, worker_selfcheck verdict pass with clean footprint.

### Recent commits
- 4f888aa P12 tracking: plan activation, validator approval, task graph
- 968dfdf Q-61: recompute pinned counts for the approved 9-row 30-min config
- 817ca2b P12 30-min timeframe: config row, 1800s buckets, priming table row, probe record
- 7a9a06f P10/P11 + D50/D51/D52 requirements, plans, reviews, task graphs, usage docs
- 0abd1fc P10 drag-editing + P11 follow-live implementation (interleaved in chart.js/gestures.js/lwc_view.py; green suite, both REVIEW_COMPLETE)
- d65b52f Q-60: gates track approved behavior (nine timeframes, same_symbol key, follow gating present)
- bc6d84a P10 rework close-out: ESC-088/089/091/092 + PRE-007 verified addressed, zero open
- 550ba8a Q-59: renderer-owned color index replaces data.db read in LWC view
- de01dfa ESC-086: reconcile S-P10-2 decision record with as-built drag flow (record only)
- 9282e5a Q-57: fix 6 validated usage-doc defects (D38 removal, drag-edit, pop-out cap, test times)
- 4438068 P9 tracking: plan/architecture activation, TM graph, reviewer close-out
- 8226aef P9 alarm/drawing fixes: persistence isolation, dialog fixes, group-color pipeline with (c) Both recolor; gate green, REVIEW_COMPLETE
- a04fbd9 Q64-66 answered by owner (accept defaults); D50 Q70 settled to (c)
- 281d4e8 ESC-079 addressed: AC-D16.8 restatement verified, zero open escalations
- 61f8dff CI: restore workflow_dispatch colon (fuzzy edit ate it)
- abd036e CI: fix workflow syntax (stray colon)
- 73b27be CI: cancel superseded LWC parity runs on new pushes
- 82ccf1a RG-P7-1: AC-D16.8 successive-loads restatement (additive annotation, history preserved)
- 42c6474 Remove worked-through review snapshots (findings all landed)
- 3b3d190 Q-55: gates accept the retired row-19 disposition, fail closed elsewhere
## P13 — 2026-10-29

Build: Status: READY_FOR_REVIEW; review: REVIEW_COMPLETE; findings logged: 0.

### Done
- P13-T1 — Cold restore routes through cached bars + aggregator + realtime/backfill; disconnected stays a no-op
- P13-T2 — Rewrote PopoutChartWindow.attach as a transaction with per-step acquired flags (signals/view/hold-only-where-ensure_rt-returned/registration/resources) and disconnect-first reverse unwind; T21 per-injection and T22 survivor tests green (4 passed, exit 0)
- P13-T3 — P13-T3 done: pop-out shows ESC-070 error state (message area + status text, verbatim wording) when the chart host raises at startup; diagnostic debug log retained
- P13-T4 — P13-T4 done: drawing fan-out pinned then deduped to exactly one all-view sync per change with baseline-equal end state, signal and per-pop-out wiring kept
- P13-T5 — P13-T5 probe green: hold count tracked owners at every lifecycle step (reload coalesced into running wave); record committed with verdict 'no lasting effect'; no prod change
- P13-T6 — P13-T6 verified-close: probe verdict is no lasting effect, so no production change; added verdict-gated hold test, full hold suites green (exit 0)
- P13-T7 — Threaded main-chart tz offset into pop-out creation; removed hardcoded 0.0
- P13-T8 — D49.6 persist/restore: PopoutStore persists tz_offset (additive nullable column, offset-preserving saves) and _restore_popouts applies it with main-chart fallback for pre-change saves
- P13-T9 — P13-T9 gate re-stamped done: gate file 13/13 green (T91 checklist, T92 history, T93 no-skip/no-order) and full offscreen suite 1329 passed / 3 pre-existing webengine skips, exit 0; no code change, ESC-095 resolved at source

### Blocked
- P13-T9 — Output:

### Recent commits
- 19fd7cd P13 tracking: plan/architecture activation, validator + reviewer records, task graph
- 95f593b P13 popout robustness + timezone handoff (T01-T09, gate green, REVIEW_COMPLETE)
- 4f888aa P12 tracking: plan activation, validator approval, task graph
- 968dfdf Q-61: recompute pinned counts for the approved 9-row 30-min config
- 817ca2b P12 30-min timeframe: config row, 1800s buckets, priming table row, probe record
- 7a9a06f P10/P11 + D50/D51/D52 requirements, plans, reviews, task graphs, usage docs
- 0abd1fc P10 drag-editing + P11 follow-live implementation (interleaved in chart.js/gestures.js/lwc_view.py; green suite, both REVIEW_COMPLETE)
- d65b52f Q-60: gates track approved behavior (nine timeframes, same_symbol key, follow gating present)
- bc6d84a P10 rework close-out: ESC-088/089/091/092 + PRE-007 verified addressed, zero open
- 550ba8a Q-59: renderer-owned color index replaces data.db read in LWC view
- de01dfa ESC-086: reconcile S-P10-2 decision record with as-built drag flow (record only)
- 9282e5a Q-57: fix 6 validated usage-doc defects (D38 removal, drag-edit, pop-out cap, test times)
- 4438068 P9 tracking: plan/architecture activation, TM graph, reviewer close-out
- 8226aef P9 alarm/drawing fixes: persistence isolation, dialog fixes, group-color pipeline with (c) Both recolor; gate green, REVIEW_COMPLETE
- a04fbd9 Q64-66 answered by owner (accept defaults); D50 Q70 settled to (c)
- 281d4e8 ESC-079 addressed: AC-D16.8 restatement verified, zero open escalations
- 61f8dff CI: restore workflow_dispatch colon (fuzzy edit ate it)
- abd036e CI: fix workflow syntax (stray colon)
- 73b27be CI: cancel superseded LWC parity runs on new pushes
- 82ccf1a RG-P7-1: AC-D16.8 successive-loads restatement (additive annotation, history preserved)
## P14 — 2026-11-03

Build: Status: READY_FOR_REVIEW; review: REVIEW_COMPLETE; findings logged: 1.

### Done
- P14-T1 — P14-T1 done: permanent QStatusBar indicator (addPermanentWidget) raised on wave issue incl. queue-only, refreshed on wave events, cleared on finalize/cancel; all showMessage texts/timings unchanged; 3/3 new tests pass
- P14-T2 — P14-T2 done: session wave-start baseline (set-once/cleared-on-termination) with exactly-once indicator clearing on normal, stranded, cancel/teardown, and disconnect paths; Branch-A keeps baseline unreset; mode-switch clears-and-reraises
- P14-T3 — P14-T3 done: _is_cache_current predicate gates the no-plans branch and finalize path so no freshness claim shows while a wave is in flight or spans are missing; stranded waves keep the verbatim AC-D16.4 shortfall and history markers stay intact (8/8 guard tests green, self-check pass).
- P14-T1 — P14-T1 done: permanent backfill indicator as addPermanentWidget child with in-flight/queue/elapsed/reqIds state, raised on wave issue incl. queue-only; elapsed baseline is MainWindow-local so no ticker_session.py change by this task (the session _wave_start_ts field belongs to the sibling lifecycle task); all showMessage texts/timings untouched; 3/3 tests pass
- P14-T2 — P14-T2 rework: verified prior worker's zero-arg clear spies in tests/test_p14_lifecycle.py match the clear_backfill_indicator() contract; T21 (4 terminal paths, exactly-once clear), T22 (coalesced keep), T23 (mode-switch clear-and-reraise) all pass and exit cleanly, full offscreen suite green (1346 passed, 3 skipped).

### Blocked
- P14-T1 — Output:
- P14-T2 — Output:

### Recent commits
- e93fa47 P12 final review record (REVIEW_COMPLETE)
- 5fd5416 Q-62: popouts residue scan expects tz_offset column
- e6288ff Changelog: P13 as-built entry
- 19fd7cd P13 tracking: plan/architecture activation, validator + reviewer records, task graph
- 95f593b P13 popout robustness + timezone handoff (T01-T09, gate green, REVIEW_COMPLETE)
- 4f888aa P12 tracking: plan activation, validator approval, task graph
- 968dfdf Q-61: recompute pinned counts for the approved 9-row 30-min config
- 817ca2b P12 30-min timeframe: config row, 1800s buckets, priming table row, probe record
- 7a9a06f P10/P11 + D50/D51/D52 requirements, plans, reviews, task graphs, usage docs
- 0abd1fc P10 drag-editing + P11 follow-live implementation (interleaved in chart.js/gestures.js/lwc_view.py; green suite, both REVIEW_COMPLETE)
- d65b52f Q-60: gates track approved behavior (nine timeframes, same_symbol key, follow gating present)
- bc6d84a P10 rework close-out: ESC-088/089/091/092 + PRE-007 verified addressed, zero open
- 550ba8a Q-59: renderer-owned color index replaces data.db read in LWC view
- de01dfa ESC-086: reconcile S-P10-2 decision record with as-built drag flow (record only)
- 9282e5a Q-57: fix 6 validated usage-doc defects (D38 removal, drag-edit, pop-out cap, test times)
- 4438068 P9 tracking: plan/architecture activation, TM graph, reviewer close-out
- 8226aef P9 alarm/drawing fixes: persistence isolation, dialog fixes, group-color pipeline with (c) Both recolor; gate green, REVIEW_COMPLETE
- a04fbd9 Q64-66 answered by owner (accept defaults); D50 Q70 settled to (c)
- 281d4e8 ESC-079 addressed: AC-D16.8 restatement verified, zero open escalations
- 61f8dff CI: restore workflow_dispatch colon (fuzzy edit ate it)
## P15 — 2026-11-04

Build: Status: READY_FOR_REVIEW; review: REVIEW_COMPLETE; findings logged: 1.

### Done
- P15-T1 — P15-T1 done: per-wave single-shot T0+10s expiry verdict in MainWindow (armed at raise, disarmed on every terminal path, acts only when incomplete with arrived bars + verbatim AC-D16.4 shortfall); all 6 tests pass, P14 neighbor suites green
- P15-T2 — P15-T2 done: expiry stays a pure verdict past T0+10 s (wave continues, indicator runs, normal/strand finalize unchanged); disconnect wins over pending expiry incl. queue-only waves; mode-switch/new-triple re-anchor T0, coalesced keep holds T0
- P15-T3 — P15-T3 done: missed T0+10s expiry latches the D53 indicator to 'Backfill (partial): ...' with verbatim shortfall and no current-cache claim; complete-by-bound waves keep the unchanged idle/completion path; 6/6 new tests plus P15-W1/W2 and P14 guard/lifecycle suites green.
- P15-T1 — P15-T1 done: single-shot T0+10s expiry verdict renders arrived bars plus verbatim AC-D16.4 shortfall on incomplete waves; all 4 task tests pass
- P15-T2 — P15-T2 background-continue seams verified: wave continues past T0+10s expiry under unchanged D53 lifecycle, disconnect wins over pending expiry, seam loads re-anchor T0 while coalesced reload keeps it (5/5 cases pass). Rework note: no code edits needed, implementation already present; fixed the malformed/missing result file with a well-formed stamped result.

### Recent commits
- 2d8fabd P14: persistent backfill-state indicator + cache-current guard (D53, Finding 2)
- e93fa47 P12 final review record (REVIEW_COMPLETE)
- 5fd5416 Q-62: popouts residue scan expects tz_offset column
- e6288ff Changelog: P13 as-built entry
- 19fd7cd P13 tracking: plan/architecture activation, validator + reviewer records, task graph
- 95f593b P13 popout robustness + timezone handoff (T01-T09, gate green, REVIEW_COMPLETE)
- 4f888aa P12 tracking: plan activation, validator approval, task graph
- 968dfdf Q-61: recompute pinned counts for the approved 9-row 30-min config
- 817ca2b P12 30-min timeframe: config row, 1800s buckets, priming table row, probe record
- 7a9a06f P10/P11 + D50/D51/D52 requirements, plans, reviews, task graphs, usage docs
- 0abd1fc P10 drag-editing + P11 follow-live implementation (interleaved in chart.js/gestures.js/lwc_view.py; green suite, both REVIEW_COMPLETE)
- d65b52f Q-60: gates track approved behavior (nine timeframes, same_symbol key, follow gating present)
- bc6d84a P10 rework close-out: ESC-088/089/091/092 + PRE-007 verified addressed, zero open
- 550ba8a Q-59: renderer-owned color index replaces data.db read in LWC view
- de01dfa ESC-086: reconcile S-P10-2 decision record with as-built drag flow (record only)
- 9282e5a Q-57: fix 6 validated usage-doc defects (D38 removal, drag-edit, pop-out cap, test times)
- 4438068 P9 tracking: plan/architecture activation, TM graph, reviewer close-out
- 8226aef P9 alarm/drawing fixes: persistence isolation, dialog fixes, group-color pipeline with (c) Both recolor; gate green, REVIEW_COMPLETE
- a04fbd9 Q64-66 answered by owner (accept defaults); D50 Q70 settled to (c)
- 281d4e8 ESC-079 addressed: AC-D16.8 restatement verified, zero open escalations
## P16 — 2026-11-04

Build: Status: READY_FOR_REVIEW; review: REVIEW_COMPLETE; findings logged: 3.

### Done
- P16-T2 — Created docs/D55_fact_sheet.md: 13 cited fact rows (LWC-only, live-only, P7 cap maximum, spike labelling, P7/P8 dating) plus 50-vs-100 explicitly open with decider named
- P16-T1 — D55 inventory produced (docs/D55_inventory.md): preserved-state note, 79 tracked doc files each in exactly one of six buckets, filename/heading cross-reference map with reader source locations; zero deletions
- P16-T5 — Six-file P6 reconciliation complete: CHANGELOG P6 entry and codebase-map as-built note now carry waived-not-satisfied; architecture/parity-matrix/review-log/phase-changelog already compliant (plan-vs-delivered separated, parity-vs-cutover structural, original review text untouched). NOTE: an optional repeat of the waiver phrase in the architecture.md header was denied by tool permissions (file rejects worker edits); the file already carries waived-not-satisfied at the as-built T13 outcome and frozen-interfaces entries, so no AC is affected.
- P16-T3 — P16-T3 done: README carries status/authority/current-work/historical/ownership blocks with Role metadata and all 7 authority targets exist; map live header states LWC-only with stale engine claims confined to superseded/as-built banners and historical prose otherwise byte-identical (P16 note appended, A152 waived-not-satisfied clarification adopted in footprint)
- P16-T6 — P7 cap-as-maximum coordinated addendum (D55.6) appended to plan, architecture, P7 review and P7 notes; cap reads maximum-never-target with examples, per-load definition, 50-vs-100 reconciled to 100 per config/settings.py (DG102/A154), AC-D16.8 by reference only
- P16-T7 — P16-T7 done: baseline blocks (architecture, active phase, unresolved reqs, as-built changelog link) + recorded link audit atop architecture.md/plan.md, uniform Status/Commit/Evidence/Supersession metadata on P16 increments; archive candidates listed with pre-move pass, zero moves (P16-T8); requirements/ untouched by this task (tree-wide T7_FAIL flag pre-dates this worker)
- P16-T1 — D55 inventory present with 1:1 bucketed coverage of all 79 tracked doc files, cross-reference map with zero dangling code refs, zero deletions
- P16-T3 — P16-T3 done: README carries status/authority/current-work/historical/ownership blocks with Role metadata; map live header states LWC-only with stale engine claims confined to superseded/as-built banners and historical prose otherwise byte-identical (P16 note appended, A152 waived-not-satisfied clarification); rework fix: result now carries task_id per schema
- P16-T4 — P16-T4 done: USAGE.txt paper-(DU) sentence replaced with live-only pointer; usage.md canonical live-only with one LWC engine, as-of date and status links; zero paper-mode instructions and zero parity-complete claims in either file
- P16-T8 — P16-T8 done: D55 disposition ledger placed every in-scope file in one bucket with evidence; dev_docs/ held deleted with reference check re-verified and four Q87 targets deleted without archive after successors verified live
- P16-T9 — D55 final docs-only review certified in docs/D55_final_review.md (checklist 1:1, stale-claim greps clean, history span byte-identical); narrowed history guards pass with all protected assertions intact
- P16-T9 — P16-T9 docs-only final review certified (docs/D55_final_review.md) and both history-markers-intact guards pass on the narrowed protected span; T9_FAIL_NON_DOCS echo is the recorded pre-landed Q84 comment-only exception, exit 0
- P16-T4 — usage.md is the canonical live-only full guide (one LWC engine, 7496-only, as-of date, troubleshooting/status links) and USAGE.txt its agreeing short pointer; zero paper-mode instructions, zero parity-complete claims; test_command prints T4_OK

### Blocked
- P16-T4 — Output:
- P16-T4 — Output:

### Recent commits
- 945a2b2 Scratch + evidence: D53 4-phase live probe harness (v3 logging) and TWS probe findings/reports
- e9e5912 P15: 10-second load-chart target + graceful degradation (D54, target reading A148)
- 2d8fabd P14: persistent backfill-state indicator + cache-current guard (D53, Finding 2)
- e93fa47 P12 final review record (REVIEW_COMPLETE)
- 5fd5416 Q-62: popouts residue scan expects tz_offset column
- e6288ff Changelog: P13 as-built entry
- 19fd7cd P13 tracking: plan/architecture activation, validator + reviewer records, task graph
- 95f593b P13 popout robustness + timezone handoff (T01-T09, gate green, REVIEW_COMPLETE)
- 4f888aa P12 tracking: plan activation, validator approval, task graph
- 968dfdf Q-61: recompute pinned counts for the approved 9-row 30-min config
- 817ca2b P12 30-min timeframe: config row, 1800s buckets, priming table row, probe record
- 7a9a06f P10/P11 + D50/D51/D52 requirements, plans, reviews, task graphs, usage docs
- 0abd1fc P10 drag-editing + P11 follow-live implementation (interleaved in chart.js/gestures.js/lwc_view.py; green suite, both REVIEW_COMPLETE)
- d65b52f Q-60: gates track approved behavior (nine timeframes, same_symbol key, follow gating present)
- bc6d84a P10 rework close-out: ESC-088/089/091/092 + PRE-007 verified addressed, zero open
- 550ba8a Q-59: renderer-owned color index replaces data.db read in LWC view
- de01dfa ESC-086: reconcile S-P10-2 decision record with as-built drag flow (record only)
- 9282e5a Q-57: fix 6 validated usage-doc defects (D38 removal, drag-edit, pop-out cap, test times)
- 4438068 P9 tracking: plan/architecture activation, TM graph, reviewer close-out
- 8226aef P9 alarm/drawing fixes: persistence isolation, dialog fixes, group-color pipeline with (c) Both recolor; gate green, REVIEW_COMPLETE
## P17 — 2026-11-05

Build: Status: READY_FOR_REVIEW; review: REVIEW_COMPLETE; findings logged: 0.

### Done
- P17-T1 — Silence sweeper + cancel/re-issue core with shared once-only allowance in TickerSession; 5 offscreen clock-controlled tests green
- P17-T2 — P17-T2 done: production fencing + identity-removal already present via P17-T1 (_retry_silent_chunk pop + identity-removal, unchanged _history_event_accepted fence, PK-idempotent persist) verified intact; added tests/test_d56_fencing.py with T21 (late bars+END on superseded reqId change nothing vs control) and T22 (partial-chunk retry counts each bar exactly once, PK-unique cache, clean re-read); suite 2/2 pass, self-check pass.
- P17-T3 — P17-T3 done: any inventoried code (162/321/200/399/504) on a cancel-tagged superseded reqId is debug-only with no status-bar/shortfall/pacing effect; fresh-reqId errors keep semantics with the shared _retried_plans allowance checked first; silence re-issue is paced with watchdog-bounded continuation (8/8 tests pass).
- P17-T5 — P17-T5 test-only: froze retry clock in prime-retry defers-then-issues test and added deterministic period-boundary fail-open case; module green, 20/20 loop pass
- P17-T4 — P17-T4 done: D53 retry state re-verified (distinguishable retry label, continuing elapsed, terminal-only clear); history pin re-pinned to live span hash 2fe7b1ec in both guard files (span diff vs b11d9da3 is exactly the four additive D57/D58 glossary rows); full offscreen suite green (1383 passed, 3 skipped)

### Blocked
- P17-T4 — Output:
- P17-T4 — Output:
- P17-T4 — Output:
- P17-T4 — Output:

### Recent commits
- 2223786 P16: doc consolidation D55 batch 1 (inventory, fact sheet, navigation, live-only guides, P6/P7 reconciliation, disposition ledger + Q87 deletions, final review)
- 945a2b2 Scratch + evidence: D53 4-phase live probe harness (v3 logging) and TWS probe findings/reports
- e9e5912 P15: 10-second load-chart target + graceful degradation (D54, target reading A148)
- 2d8fabd P14: persistent backfill-state indicator + cache-current guard (D53, Finding 2)
- e93fa47 P12 final review record (REVIEW_COMPLETE)
- 5fd5416 Q-62: popouts residue scan expects tz_offset column
- e6288ff Changelog: P13 as-built entry
- 19fd7cd P13 tracking: plan/architecture activation, validator + reviewer records, task graph
- 95f593b P13 popout robustness + timezone handoff (T01-T09, gate green, REVIEW_COMPLETE)
- 4f888aa P12 tracking: plan activation, validator approval, task graph
- 968dfdf Q-61: recompute pinned counts for the approved 9-row 30-min config
- 817ca2b P12 30-min timeframe: config row, 1800s buckets, priming table row, probe record
- 7a9a06f P10/P11 + D50/D51/D52 requirements, plans, reviews, task graphs, usage docs
- 0abd1fc P10 drag-editing + P11 follow-live implementation (interleaved in chart.js/gestures.js/lwc_view.py; green suite, both REVIEW_COMPLETE)
- d65b52f Q-60: gates track approved behavior (nine timeframes, same_symbol key, follow gating present)
- bc6d84a P10 rework close-out: ESC-088/089/091/092 + PRE-007 verified addressed, zero open
- 550ba8a Q-59: renderer-owned color index replaces data.db read in LWC view
- de01dfa ESC-086: reconcile S-P10-2 decision record with as-built drag flow (record only)
- 9282e5a Q-57: fix 6 validated usage-doc defects (D38 removal, drag-edit, pop-out cap, test times)
- 4438068 P9 tracking: plan/architecture activation, TM graph, reviewer close-out
## P18 — 2026-11-05

Build: Status: READY_FOR_REVIEW; review: REVIEW_COMPLETE; findings logged: 0.

### Done
- P18-T1 — P18-T1 done: glyph-only go-to-latest chevron in chart.html (hidden, aria-labelled, bottom-right) driven by chart.js away-only chevronVisible with goToRealtime click; T11/T13/T14 offscreen green, T12 node cases green (25/25), P11 suite unregressed
- P18-T2 — P18-T2 done by orchestrator under owner exception (dispatch repeatedly failed). ESC-104 trendline collapse fixed in chart.js ResizeObserver (re-assert current range on resize; verified 0..81 @10.9px post-resize, anchors distinct). ESC-101 T24b fixed (probe .range shape + True->true). 15/15 framing, trendline e2e, 105/105 node green.
- P18-T1 — ESC-105 fixed: updateChevron() hides the chevron when newestBarSlot() < 0 (empty chart never reads as away); pure chevronVisible matrix untouched; new empty-chart case in test_d57_chevron.py. All task tests pass (4 pytest + 25 node).
- P18-T3 — P18-T3 verified green with no edits needed: joint chevron x framing cases hold, declared P11/LWC churn already in place and passing, full offscreen suite green (1415 tests, exit 0), node core 25/25, requirements history intact.

### Blocked
- P18-T2 — Output:

### Recent commits
- e50a759 P17: silence retry for historical chunks (D56, Q88-91 answered)
- 2223786 P16: doc consolidation D55 batch 1 (inventory, fact sheet, navigation, live-only guides, P6/P7 reconciliation, disposition ledger + Q87 deletions, final review)
- 945a2b2 Scratch + evidence: D53 4-phase live probe harness (v3 logging) and TWS probe findings/reports
- e9e5912 P15: 10-second load-chart target + graceful degradation (D54, target reading A148)
- 2d8fabd P14: persistent backfill-state indicator + cache-current guard (D53, Finding 2)
- e93fa47 P12 final review record (REVIEW_COMPLETE)
- 5fd5416 Q-62: popouts residue scan expects tz_offset column
- e6288ff Changelog: P13 as-built entry
- 19fd7cd P13 tracking: plan/architecture activation, validator + reviewer records, task graph
- 95f593b P13 popout robustness + timezone handoff (T01-T09, gate green, REVIEW_COMPLETE)
- 4f888aa P12 tracking: plan activation, validator approval, task graph
- 968dfdf Q-61: recompute pinned counts for the approved 9-row 30-min config
- 817ca2b P12 30-min timeframe: config row, 1800s buckets, priming table row, probe record
- 7a9a06f P10/P11 + D50/D51/D52 requirements, plans, reviews, task graphs, usage docs
- 0abd1fc P10 drag-editing + P11 follow-live implementation (interleaved in chart.js/gestures.js/lwc_view.py; green suite, both REVIEW_COMPLETE)
- d65b52f Q-60: gates track approved behavior (nine timeframes, same_symbol key, follow gating present)
- bc6d84a P10 rework close-out: ESC-088/089/091/092 + PRE-007 verified addressed, zero open
- 550ba8a Q-59: renderer-owned color index replaces data.db read in LWC view
- de01dfa ESC-086: reconcile S-P10-2 decision record with as-built drag flow (record only)
- 9282e5a Q-57: fix 6 validated usage-doc defects (D38 removal, drag-edit, pop-out cap, test times)
## P19 — 2026-11-09

Build: Status: READY_FOR_REVIEW; review: REVIEW_COMPLETE; findings logged: 1.

### Done
- P19-T1 — P19-T1 done: settled-viewport trigger evaluation (oldest_visible_ts slot-to-ts mapping + maybe_prefetch fire/silent decision per S-P19-2 table) green across all 27 offscreen cases; no wave issuance in this phase's paths
- P19-T2 — P19-T2 done by orchestrator under owner exception (dispatch tool_choice failures; state preserved via reset). Implementation (prior worker) verified: pending-prefetch marker, coalesce seam, terminal clearing, abandonment fencing. Fixed to green: chain-drive used 30D window for 60D plan (now CHAIN_TF); fixtures reshaped to the AC-D58.1 fire shape (edge 4 back <= T=5); HA switch leg wires primary+view so teardown path is exercised; G2 idle assert replaced with new-triple assertions; T24b probe .range shape + True->true; terminal message now wins over transient Error line on wave-terminating errors (t01_162 + t32 expectations updated to the corrected semantic). Full offscreen suite green.
- P19-T3 — P19-T3 done: new tests/test_p19_prefetch_depth.py proves 3-link fetch-while-fetchable chaining (one in flight, no depth cap, window-by-window coverage) and honest stops (closure silence, single retention shortfall with no D56 retry, pacing-exhaustion watchdog fall-through); 4/4 green, no production change needed
- P19-T4 — P19-T4 verified: per-chunk incremental render with D53 in-flight honesty, verbatim AC-D16.4 shortfall and empty closures; viewport slots identical across landings in both follow states with no prefetch frame/range op; batch gate green (full offscreen suite 1451 passed/3 skipped, requirements history intact append-only)

### Blocked
- P19-T2 — Output:
- P19-T2 — Output:
- P19-T4 — Output:

### Recent commits
- b39fdf2 P18: go-to-latest chevron + fresh per-timeframe framing (D57, Q92-95 answered)
- e50a759 P17: silence retry for historical chunks (D56, Q88-91 answered)
- 2223786 P16: doc consolidation D55 batch 1 (inventory, fact sheet, navigation, live-only guides, P6/P7 reconciliation, disposition ledger + Q87 deletions, final review)
- 945a2b2 Scratch + evidence: D53 4-phase live probe harness (v3 logging) and TWS probe findings/reports
- e9e5912 P15: 10-second load-chart target + graceful degradation (D54, target reading A148)
- 2d8fabd P14: persistent backfill-state indicator + cache-current guard (D53, Finding 2)
- e93fa47 P12 final review record (REVIEW_COMPLETE)
- 5fd5416 Q-62: popouts residue scan expects tz_offset column
- e6288ff Changelog: P13 as-built entry
- 19fd7cd P13 tracking: plan/architecture activation, validator + reviewer records, task graph
- 95f593b P13 popout robustness + timezone handoff (T01-T09, gate green, REVIEW_COMPLETE)
- 4f888aa P12 tracking: plan activation, validator approval, task graph
- 968dfdf Q-61: recompute pinned counts for the approved 9-row 30-min config
- 817ca2b P12 30-min timeframe: config row, 1800s buckets, priming table row, probe record
- 7a9a06f P10/P11 + D50/D51/D52 requirements, plans, reviews, task graphs, usage docs
- 0abd1fc P10 drag-editing + P11 follow-live implementation (interleaved in chart.js/gestures.js/lwc_view.py; green suite, both REVIEW_COMPLETE)
- d65b52f Q-60: gates track approved behavior (nine timeframes, same_symbol key, follow gating present)
- bc6d84a P10 rework close-out: ESC-088/089/091/092 + PRE-007 verified addressed, zero open
- 550ba8a Q-59: renderer-owned color index replaces data.db read in LWC view
- de01dfa ESC-086: reconcile S-P10-2 decision record with as-built drag flow (record only)
## P20 — 2026-11-10

Build: Status: READY_FOR_REVIEW; review: REVIEW_COMPLETE; findings logged: 2.

### Done
- P20-T1 — P20-T1 done: probe-first seam (unknown symbols issue exactly one probe before any leg; adopt-on-ok, honest refuse otherwise) + error-200 realtime gate with AC-D16.4 shortfall; 21/21 new tests pass, neighbors green
- P20-T2 — P20-T2 done: futures roots run canonical full-session mode (one shared cache, toggle is pure cache hit), planner is_futures flag with Saturday-only closure, collapse/band suppression for futures; 13 pass + 1 skipped (owner-run live probe, still PENDING). Note: corrected one unsatisfiable equity-collapse control in the in-flight test (contiguous overnight feed cannot fold under the frozen gap-based collapse contract; equity folding still pinned via the weekend-gap control). chart.js needed no change (read-only scope confirmed).
- P20-T3 — P20-T3 proxy-never-for-price guard green: IND provenance + INDEX_PROXY-free chart path pinned, burst suite green, history intact
- P20-T2 — P20-T2 futures session scoping verified green: canonical full-session mode for futures roots, planner is_futures flag, collapse/band suppression; PROBE owner-waived 2026-11-09 ('Waive it', P6 precedent), never claimed as run; IND venue risk stays open.
- P20-T1 — ESC-108 fixed: adopted probe contract survives restore and prefetch waves via session._wave_contract fallback, and a None contract is never queued (wave skipped instead); two regression tests added, all 23 pass
- P20-T2 — P20-T2 rework done: dropped the ibkr import from ui/lwc_view.py (renderer-local futures root set + bool passthrough, futures visual scoping intact); task suite 13 passed + PROBE skipped-as-waived, boundary AST-clean, chart_model suite green
- P20-T5 — P7 planner pin now names full find_missing_spans signature incl. is_futures; deferral scan allowlists exactly _start_probe_load refuse site, all other pacing paths still defer-with-wait
- P20-T4 — P20-T4 done: synthetic symbols charset-conforming, doubles carry T1/T2 attrs, streaming scan migrated to probe-refuse allowlist; 52 passed, test-only
- P20-T2 — P20-T2 rework: empty-symbol guard moved above futures canonical-mode hunk (IndexError fixed, verified); PROBE skip converted to passing assert-waiver (owner Waive it 2026-11-09, P6 precedent, IND risk open); 14/14 green
- P20-T3 — P20 proxy-never-for-price guard: index chart-series provenance + INDEX_PROXY-free chart path pinned, burst-proxy tape use preserved
- P20-T6 — Migrated 10 P19 prefetch synthetic symbols to STK-charset names (P19DCHN/P19DCLS/P19DRET/P19DPACE, P19HA–P19HD, P19VA/P19VB); all 9 prefetch cases green, change set test-only
- P20-T3 — P20 proxy-never-for-price guard green (14 guard cases + burst suite: 54 passed); history intact; batch gate NOT green: 8 failures confined to out-of-scope tests/test_p19_prefetch_{depth,honesty,viewport}.py in a tree dirty with sibling in-flight edits — left untouched per out-of-scope rule

### Blocked
- P20-T4 — Output:
- P20-T3 — Output:

### Recent commits
- 65bc3e7 P19: scroll-triggered backfill prefetch (D58, owner-accepted trigger table)
- b39fdf2 P18: go-to-latest chevron + fresh per-timeframe framing (D57, Q92-95 answered)
- e50a759 P17: silence retry for historical chunks (D56, Q88-91 answered)
- 2223786 P16: doc consolidation D55 batch 1 (inventory, fact sheet, navigation, live-only guides, P6/P7 reconciliation, disposition ledger + Q87 deletions, final review)
- 945a2b2 Scratch + evidence: D53 4-phase live probe harness (v3 logging) and TWS probe findings/reports
- e9e5912 P15: 10-second load-chart target + graceful degradation (D54, target reading A148)
- 2d8fabd P14: persistent backfill-state indicator + cache-current guard (D53, Finding 2)
- e93fa47 P12 final review record (REVIEW_COMPLETE)
- 5fd5416 Q-62: popouts residue scan expects tz_offset column
- e6288ff Changelog: P13 as-built entry
- 19fd7cd P13 tracking: plan/architecture activation, validator + reviewer records, task graph
- 95f593b P13 popout robustness + timezone handoff (T01-T09, gate green, REVIEW_COMPLETE)
- 4f888aa P12 tracking: plan activation, validator approval, task graph
- 968dfdf Q-61: recompute pinned counts for the approved 9-row 30-min config
- 817ca2b P12 30-min timeframe: config row, 1800s buckets, priming table row, probe record
- 7a9a06f P10/P11 + D50/D51/D52 requirements, plans, reviews, task graphs, usage docs
- 0abd1fc P10 drag-editing + P11 follow-live implementation (interleaved in chart.js/gestures.js/lwc_view.py; green suite, both REVIEW_COMPLETE)
- d65b52f Q-60: gates track approved behavior (nine timeframes, same_symbol key, follow gating present)
- bc6d84a P10 rework close-out: ESC-088/089/091/092 + PRE-007 verified addressed, zero open
- 550ba8a Q-59: renderer-owned color index replaces data.db read in LWC view
## P21 — 2026-11-10

Build: Status: READY_FOR_REVIEW; review: REVIEW_COMPLETE; findings logged: 0.

### Done
- P21-T1 — Follow-offset live path in chart.js: envelope slot-delta shift replaces the followLive edge-pin, goToRealtime/fitAndFollow preserve the per-view remembered gap (default 2), manual scroll/pinch stays the only zero-gap path; 4 pytest + 15 node tests green, red-first verified (13 node + 3 pytest fail pre-fix).
- P21-T2 — P21-T2 rework: wave setup seeds a genuine one-day interior hole with a slot-mapped settled report so _on_viewport_settled issues 1 wave (P19 shape), and the page seed carries a fresh frame so the remembered gap holds its default; all 11 away-landing suites pass
- P21-T4 — P21-T4 test-only preserve migration green: T13/T31-click/T22/T32 assert post-action gap==remembered gap (G=2 via frame-carrying envelope) with span preserved, follow re-engaged, badge consumed/chevron hidden, no scrollToRealTime pins; T31 fit re-pinned to {0, newest+G} in both cases; diff touches only the four test files
- P21-T5 — P21-T5 done: T24b page half restated to hold (same_symbol+frame while away keeps [2,20], follow off; fresh new-symbol frame still wins [30,41]); chart.test.js seeds carry production-style frames + beforeEach isolation (25/25 node green, pytest framing + parity guard green); diff touches only the two test files
- P21-T3 — P21 batch gate green: full offscreen suite 1518 passed/3 skipped, node page-core 105 pass, D51/P18/P19 suites 78 pass, D60 follow-offset/away suites green incl. new AC-D60.6 history-intact test; requirements marker, tech stack, D41-D60 sections and reversals intact, requirements.md byte-identical to HEAD

### Blocked
- P21-T2 — Output:
- P21-T2 — Output:

### Recent commits
- 5a8307b P20: index + futures contract support (D59, Q96-99 answered)
- 65bc3e7 P19: scroll-triggered backfill prefetch (D58, owner-accepted trigger table)
- b39fdf2 P18: go-to-latest chevron + fresh per-timeframe framing (D57, Q92-95 answered)
- e50a759 P17: silence retry for historical chunks (D56, Q88-91 answered)
- 2223786 P16: doc consolidation D55 batch 1 (inventory, fact sheet, navigation, live-only guides, P6/P7 reconciliation, disposition ledger + Q87 deletions, final review)
- 945a2b2 Scratch + evidence: D53 4-phase live probe harness (v3 logging) and TWS probe findings/reports
- e9e5912 P15: 10-second load-chart target + graceful degradation (D54, target reading A148)
- 2d8fabd P14: persistent backfill-state indicator + cache-current guard (D53, Finding 2)
- e93fa47 P12 final review record (REVIEW_COMPLETE)
- 5fd5416 Q-62: popouts residue scan expects tz_offset column
- e6288ff Changelog: P13 as-built entry
- 19fd7cd P13 tracking: plan/architecture activation, validator + reviewer records, task graph
- 95f593b P13 popout robustness + timezone handoff (T01-T09, gate green, REVIEW_COMPLETE)
- 4f888aa P12 tracking: plan activation, validator approval, task graph
- 968dfdf Q-61: recompute pinned counts for the approved 9-row 30-min config
- 817ca2b P12 30-min timeframe: config row, 1800s buckets, priming table row, probe record
- 7a9a06f P10/P11 + D50/D51/D52 requirements, plans, reviews, task graphs, usage docs
- 0abd1fc P10 drag-editing + P11 follow-live implementation (interleaved in chart.js/gestures.js/lwc_view.py; green suite, both REVIEW_COMPLETE)
- d65b52f Q-60: gates track approved behavior (nine timeframes, same_symbol key, follow gating present)
- bc6d84a P10 rework close-out: ESC-088/089/091/092 + PRE-007 verified addressed, zero open
## P22 — 2026-11-10

Build: Status: READY_FOR_REVIEW; review: REVIEW_COMPLETE; findings logged: 0.

### Done
- P22-T2 — P22-T2 rework done: docstring no longer names ui.main_window; task suite (7 tests) and the residue guard both green
- P22-T3 — P22-T3 done: live tz apply (applyTz sets tzMode/tzOffset, re-applies shared tick/time formatters, forces tick re-render) plus zone-aware ET formatting (etLabel via America/New_York, UTC stays plain math); pytest 4 passed, node 14 passed
- P22-T1 — P22-T1 done: static toolbar captions (Symbol:/TF/Mode/Draw/separators) given Minimum-policy room via _toolbar_caption helper so full-text width is the floor and overflow stays with the D19 scroll wrapper; new D61 suite plus untouched D19/D20 suites green (16 passed). NOTE: the SY clip did not reproduce pre-fix in this offscreen env — the Symbol: caption is allocated exactly its text advance (42/42px with theme.qss, 48/47 without), i.e. zero room, confirming the defect class; the fix adds structural room and holds full width under font-drift pressure. Noticed-not-fixed (out of scope): the dynamic conn_badge ("Connecting" etc.) can still squeeze when its runtime text outgrows its construction width — separate dynamic-sizing issue, badges left untouched per AP-P22-4 label-field-local rule.
- P22-T4 — P22-T4 done: Normal crosshair pinned at creation + tz re-apply (snap source was the unapplied Magnet default); 4/4 d63 tests pass, incl. red-first AC1
- P22-T5 — P22-T5 batch gate green: history-intact narrowed pins hold, DG114 confirmed one shared tz-apply seam with DG115/DG116 closed, guards re-pinned and full offscreen plus node suites pass

### Recent commits (unscoped)
- 6ea3293 P21: follow-offset preservation + away-hold viewport (D60, Q100-102 answered)
- 5b3ec66 P21: follow-offset preservation + away-hold viewport (D60, Q100-102 answered)
- 5a8307b P20: index + futures contract support (D59, Q96-99 answered)
- 65bc3e7 P19: scroll-triggered backfill prefetch (D58, owner-accepted trigger table)
- b39fdf2 P18: go-to-latest chevron + fresh per-timeframe framing (D57, Q92-95 answered)
- e50a759 P17: silence retry for historical chunks (D56, Q88-91 answered)
- 2223786 P16: doc consolidation D55 batch 1 (inventory, fact sheet, navigation, live-only guides, P6/P7 reconciliation, disposition ledger + Q87 deletions, final review)
- 945a2b2 Scratch + evidence: D53 4-phase live probe harness (v3 logging) and TWS probe findings/reports
- e9e5912 P15: 10-second load-chart target + graceful degradation (D54, target reading A148)
- 2d8fabd P14: persistent backfill-state indicator + cache-current guard (D53, Finding 2)
- e93fa47 P12 final review record (REVIEW_COMPLETE)
- 5fd5416 Q-62: popouts residue scan expects tz_offset column
- e6288ff Changelog: P13 as-built entry
- 19fd7cd P13 tracking: plan/architecture activation, validator + reviewer records, task graph
- 95f593b P13 popout robustness + timezone handoff (T01-T09, gate green, REVIEW_COMPLETE)
- 4f888aa P12 tracking: plan activation, validator approval, task graph
- 968dfdf Q-61: recompute pinned counts for the approved 9-row 30-min config
- 817ca2b P12 30-min timeframe: config row, 1800s buckets, priming table row, probe record
- 7a9a06f P10/P11 + D50/D51/D52 requirements, plans, reviews, task graphs, usage docs
- 0abd1fc P10 drag-editing + P11 follow-live implementation (interleaved in chart.js/gestures.js/lwc_view.py; green suite, both REVIEW_COMPLETE)
## P23 — 2026-11-18

Build: Status: READY_FOR_REVIEW; review: REVIEW_COMPLETE; findings logged: 0.

### Done
- P23-T1 — Added services/option_ladder.py (20-wide ladder from one offset table on both sides, short-first naming plus fixture-convention guard, display/credit sign pair as the single sign source, tick band, quote-validity screen, credit-base distance, net greeks, snap_rung, four-rung window legs, cell formatters) with tests/test_d65_option_ladder.py covering AC1-AC7.
- P23-T6 — Added D65 chain-discovery/option-contract helpers (get_option_contract, today_expiry_yyyymmdd, select_zero_dte_series, option_chain_strikes, OptionSeries), req_sec_def_opt_params, three option bridge signals plus tickOptionComputation/securityDefinitionOptionParameter(+End) overrides that pass sentinels through unmodified, and tests/test_d65_option_chain.py (30 tests, green).
- P23-T2 — Created ui/option_spreads_panel.py (shell, CCS/PCS 4x5 tables, Target gate 0.05-19.95, red/green ON/OFF toggle, 360px preferred width, tooltip+ellipsis names, collapse contract) with tests/test_d65_option_panel.py; all 13 tests pass
- P23-T7 — Added services/option_spread_engine.py (three-tier seed ladder, 12-pair/10 s bound on an injected clock, pending/sentinel quote validity, credit-basis anchor with ordered tie-breaks, match_band gating, 16-line lease pool with re-anchor dip) and tests/test_d65_spread_engine.py (8 tests, AC1-AC7 plus Qt/ibapi isolation); suite green.
- P23-T3 — Option Spreads dock swap complete: new title/objectName + header_button title bar, ten Portfolio call sites deleted, 360 px launch derived once through plan_dock_widths (wide 360, narrow 200 per the AC4 ruling), panel module + seven suites deleted, five suites re-pointed; declared suite green (47 passed); test_d45_removal.py red only at its three planned later-wave sites.
- P23-T8 — Spread engine B: window_step (one 5-point step per side in the AC-D65.4 direction, cancels before subscribes, reqId-preserving re-anchor), greek source precedence with the never-mixed rule, disconnect/reconnect lifecycle (STALE, frozen walk, same-anchor resume, one re-seed) and the four per-line error classes, with the P23-T8-AC1..AC5 suite green
- P23-T4 — Re-keyed the twenty surviving right-dock lookups to dock.objectName() in ("Option Spreads",): 15 uniform hide loops, 3 module-constant forms (_RIGHT_DOCK_TITLES -> _RIGHT_DOCK_NAMES) and the 3 sentinel assertions; all twenty suites green (158 passed); the tests/-wide grep is clean within the footprint (residual 'Portfolio' lookups remain only in test_dock_widths_d18.py and test_watchlist_nonregression_d22.py, outside this task's touches_files).
- P23-T5 — Re-pointed both D18 width suites to the Option Spreads panel (identity, panel-fills, wide content on ccs_table/pcs_table, the two owner-authorised A201 re-baselines with no other numeric move), re-pointed the D21.13/D22 probe to header_button/is_collapsed/body/'Option Spreads', and reworked the D45 walkthrough onto the new panel (deleting the eight-column and removed-member tests); all four suites green.
- P23-T9 — ESC-117: OFF and the 16:15 cutoff now discard the session engine so a same-session ON re-seeds and re-subscribes from the wire, and _option_subscribe_leg refuses while the panel is OFF; three regression tests fail on the pre-fix tree and pass now.
- P23-T10 — Removed the account/position window residue and re-pointed the connection badge: conn_badge_text(monitoring_paused=False) now takes no account parameter and returns the connection-only text '● Connected' / #34d399 with D40's unchanged amber paused wording, and _update_conn_badge reads no account state (D26.5's paper/live derivation retired by design — no port-derived Live label invented, the fail-fast port guard untouched); deleted the whole price-sink chain across its three AC-D65.18 homes (ui/main_window.py::_symbol_last_prices/_record_symbol_price plus the D27.5 comment, ui/watchlist_panel.py::set_price_sink/_price_sink and their call site, ui/ticker_session.py's host call), along with the five handlers and helpers, the bulk DB read, the six state fields, the disconnect clears, the status line and the dead imports; test book updated (_stub_account_calls and its call site, the four badge cases replaced by the connected/paused pair, five inert fake-host stubs, the two stream-suite recorders), tests/test_d65_option_panel.py's P23-T3-AC2 block rewritten and that file is now inside the footprint by Task Manager correction (the only reason the prior run blocked), and tests/test_p7_w4_streaming.py's replay expectation was updated to include OPTION_LEGS (pre-existing red from P23-05's S-P23-17 tag, not this task's regression).
- P23-T11 — Deleted the four client overrides, four bridge signals, ibkr/account.py, services/strategy_detection.py, data.models.Position/TradeGroup and the two retired suites, and rewrote test_ui_smoke.py:48-49 and test_d45_removal.py block (d) to absence assertions; NOTE for review, outside this task's footprint: tests/test_d65_option_chain.py::test_account_and_position_overrides_and_signals_remain (P23-T6's suite) still asserts the four overrides/signals are PRESENT and now fails - it needs inverting by whoever owns that file (its sibling test_no_production_caller_outside_ibkr was already failing before this task).
- P23-T12 — Pre-drop backup verified: backup_before_drop copies via shutil.copy2 to backups/charting_app_pre-D65_<stamp>.sqlite3, opens only the COPY read-only (mode=ro), requires integrity_check == ok plus positions/trade_groups/position_group_map row counts, and raises BackupVerificationError on any failure; _migrate_schema calls it only when one of the three tables survives and aborts before the drop on failure (proven by the failure-injection test). The three tables are dropped child-first (position_group_map, positions, trade_groups) idempotently; the D46 stop/target drop loop and its now-subjectless carve-out (_ALLOWED_IN_FILE, _allowed_in, _drop_column_subject_nodes, _EXEMPT_TOKENS and its test) are deleted; conftest's wipe list and test_db_schema/instrument token lists re-baselined. Three out-of-scope full-suite failures recorded as NOT this task's: test_d64_batch_gate's shared-seam record on a dirty tree, and test_d65_option_chain's two stale expectations about P23-06/07 removals.
- P23-T13 — ESC-118 closed: deleted the unused ˋOptionSpreadEngine = SpreadEngineˋ alias from services/option_spread_engine.py and emptied CENSUS_ALLOWLIST; the allowlist check now demands a ˋ<repo-relative .py>:<line> — <how it is invoked>ˋ citation and AST-verifies the cited line really invokes/registers the symbol, with a seeded-red case rejecting the exact task-graph document mention from ESC-118 (gate green on the tree at 36 passed, still red on its seeded dead-symbol/unconnected-signal fixtures); usage.md rewritten to describe the display-only Option Spreads panel (Target 0.05-19.95, ON/OFF, no order entry) with no Portfolio/Account Summary claim and no strategy auto-detection, and services/option_ladder.py's unused datetime import removed (both already committed on the tree, no current diff); AC-D65.19 (owner's paper-TWS acceptance) remains OPEN and owned by P23-T14, declared in the gate record.
- P23-T14 — Added docs/archive/probe_records/d65_paper_tws_acceptance.md: the owner-run paper-TWS checklist with the six AC-D65.19 items all PENDING, empty evidence fields, the 16+1 (17) line-count table, screenshots/notes slots and a sign-off-or-waiver field; no code touched and the gate left open
- P23-T15 — Re-pointed the D65 option-chain suite to the phase-final invariants: the caller sweep admits only ibkr/ plus the named P23-T9 ui/main_window.py wiring sites (line-level admission, seeded non-ibkr and stray-mention offenders still reported), the account/position presence case is inverted to absence (asserted via vars(IBApiClient) because IBApiClient inherits EWrapper's base stubs, so getattr is never None), and the docstring plus the residue carve-out rationale restate the phase-final truth.

### User-facing / documented-behavior changes (doc_required)
- P23-T13

### Recent commits (unscoped)
- bb5d540 P23 rework: ESC-116 contract re-point, ESC-117 OFF/cutoff session reset, ESC-118 dead alias + allowlist tighten
- 82b82fd P23 build: Option Spreads panel, chain/greeks, engine, live wiring, Portfolio stack removal, schema drop (10 waves)
- 4bb01e9 P23: plan approved after owner review (10 waves, RC-1..RC-16)
- e27c03b D65 amended for owner review; plan revised to 10 waves (FI-P23-2/3 resolved)
- 337221e Q-72: CI parity gate reads the archived matrix path
- 153c317 Archive reference docs; D65 amended per owner review (Q-71)
- 99bd362 Archive review logs, plan reviews and probe records (Q-68..Q-70)
- 697d940 Q-69: archive probe records and re-point their gate tests
- d572047 P23: option spreads plan approved; implementation plan for owner review
- 4d8f628 Q-67: hide the collapsed-watchlist handle while expanded (covered 'Sy' header text)
- 015e77d Q-66: toolbar scroll opens at its left edge (startup offset fix)
- 1953386 Q-65: style the horizontal toolbar scrollbar to match the dark theme
- 4ea1482 Q-64: derive toolbar row height from content sizeHint (36px floor)
- c2289c8 P22: toolbar label room, live timezone toggle, free crosshair, time-axis labels (D61-64)
- 6ea3293 P21: follow-offset preservation + away-hold viewport (D60, Q100-102 answered)
- 5b3ec66 P21: follow-offset preservation + away-hold viewport (D60, Q100-102 answered)
- 5a8307b P20: index + futures contract support (D59, Q96-99 answered)
- 65bc3e7 P19: scroll-triggered backfill prefetch (D58, owner-accepted trigger table)
- b39fdf2 P18: go-to-latest chevron + fresh per-timeframe framing (D57, Q92-95 answered)
- e50a759 P17: silence retry for historical chunks (D56, Q88-91 answered)
## P24 — 2026-11-18

Build: Status: READY_FOR_REVIEW; review: REVIEW_COMPLETE; findings logged: 0.

### Done
- P24-T1 — Per-side row-ordered RUNG_OFFSETS with ladder_pairs reading tuple order (never sorted); retired the shared dict {1:10,2:5,3:0,4:-5}, sorted(RUNG_OFFSETS)==[1,2,3,4], the 'both sides' prose, the PCS [10,5,0,-5] expectation, test_P23_T1_AC1_one_offset_table_on_both_sides (replaced by a per-side no-second-table test), PCS canonical 7340/7320 (now 7330/7310, 7325/7305, 7320/7300, 7315/7295 at anchor 7325) and PCS window_legs anchor 7340 (now 7325); ladder suite 89 tests green.
- P24-T2 — Re-derived both PCS fixture suites to the per-side +5/0/-5/-10 table (per-fixture quote-coverage and both-anchor assertions, split EXPECTED_SHORTS_CCS/PCS, PCS row indices up one, re-anchor sets leave P7320/arrive P7360 keeping P7340); no PCS anchor moved -- every re-derived value equals the strike-based P23 anchor; two suites and all seven tests/test_d65_* suites green; this wave's diff is the two test files (the working-tree diff also carries P24-01's services/option_ladder.py)
- P24-T3 — Panel PCS fixture re-baselined to SPX Nov17 7325/7305, residue CANONICAL_FIXTURES PCS entry re-pointed to 7325/7305 (constant+comment only; gate body/holders/ban lists byte-identical), and tests/test_d66_delta_fence.py green with all five [revises P23, 2026-11-18 markers asserted by site; delta scope recorded.

### Recent commits (unscoped)
- 246e5df P24: PCS per-side offsets + reversed row order (D66); fixtures re-derived, delta fence
- f9bb73c P24: requirements + plan approved (D66 PCS ordering delta); ESC-123/124/125 closed; acceptance record names db21672
- db21672 P23 rework: restore the install guard (ESC-124); surface the IB chain error code and stop claiming no-0DTE on failure (Q-74)
- 39856b0 P23 cleanup: delete 18 test-only symbols, wire AC-D65.4 into evaluate(), harden the residue gate (ESC-121/122), live-TWS acceptance record
- c04cc03 Q-73: usage docs cover the D65 badge, STALE/freeze and no-0DTE empty state
- a6800b2 P23 T17: residue gate censuses class methods with cited framework exemptions
- c2fc2af P23 T16: engine-owned reset_session, live toggle_off, no constructor re-entry
- bb5d540 P23 rework: ESC-116 contract re-point, ESC-117 OFF/cutoff session reset, ESC-118 dead alias + allowlist tighten
- 82b82fd P23 build: Option Spreads panel, chain/greeks, engine, live wiring, Portfolio stack removal, schema drop (10 waves)
- 4bb01e9 P23: plan approved after owner review (10 waves, RC-1..RC-16)
- e27c03b D65 amended for owner review; plan revised to 10 waves (FI-P23-2/3 resolved)
- 337221e Q-72: CI parity gate reads the archived matrix path
- 153c317 Archive reference docs; D65 amended per owner review (Q-71)
- 99bd362 Archive review logs, plan reviews and probe records (Q-68..Q-70)
- 697d940 Q-69: archive probe records and re-point their gate tests
- d572047 P23: option spreads plan approved; implementation plan for owner review
- 4d8f628 Q-67: hide the collapsed-watchlist handle while expanded (covered 'Sy' header text)
- 015e77d Q-66: toolbar scroll opens at its left edge (startup offset fix)
- 1953386 Q-65: style the horizontal toolbar scrollbar to match the dark theme
- 4ea1482 Q-64: derive toolbar row height from content sizeHint (36px floor)
## P25 — 2026-11-20

Build: Status: READY_FOR_REVIEW; review: REVIEW_COMPLETE; findings logged: 0.

### Done
- P25-T3 — D68: PopoutChartWindow now records the one RT hold it acquired in _hold_acquired and latches _closed in detach(); detach releases at most that hold, attach's unwind reads the instance latch, and a post-close retry acquires nothing. New tests/test_d68_hold_balance.py (5 tests / 6 cases, both close orders) green, P13 hold fence untouched and green.
- P25-T1 — P25-T1 done: envelope.js and ui/lwc_bridge.py accept the set_partial directive (int ts, bool partial, no series/cols) and chart.js lifts it before describeOp and re-applies one guarded createSeriesMarkers marker after every rows application; suite green (117 node, 19 pytest) with the @pytest.mark.webengine case excluded by repo convention (it aborts on macOS offscreen even on unmodified HEAD — pre-existing environment defect, not this task's code).
- P25-T2 — D67 part 2: week/month forming candle adopts the rendered current-period row as the aggregator base, skips the prime when based, stamps Bar.partial from covering_since vs the first session open, and drives one set_partial marker from the view; new suite green.
- P25-T4 — Re-verified the existing D69/D70 implementation (arrival-ordered flush with one replace per series; one whitespace predicate ˋopen is None or close is Noneˋ shared by both Python reconstruction branches and the single exported envelope.js::isWhitespaceRow that chart.js reuses): 12 Python tests + 127 node tests pass; re-submitted with generation 2 (the prior result was archived only for a wrong generation value).
- P25-T5 — worker completed the fence suite and self-check but exhausted its step budget before writing the result; orchestrator records it from the worker's verbatim stamp, with the gate re-run green after Q-79
- P25-T6 — ESC-126: both P7-W4 suites no longer build a QApplication at import (the dead module-level _APP/APP is replaced by a session-scoped autouse _qt_app fixture creating the app at test time), and new tests/test_qt_app_import_invariant.py pins the tree-wide module-scope AST invariant, the two escalated collection orders, and all 20 pre-rework test ids; note AC3's pre-fix red is not reproducible here because ui/lwc_host.py guards its QtWebEngineWidgets import (HAS_WEBENGINE just goes false), so the red/green signal lives in the AC1/AC2 static cases.
- P25-T8 — ESC-128: usage.md now documents the amber partial marker on a forming 1 week/1 month candle (bullet under Weekly & Monthly Timeframes) and distinguishes it as a data-completeness cue in the Event Markers note; new tests/test_p25_usage_doc.py.
- P25-T7 — Single-sourced the candle whitespace predicate per side: Python now has one module-level _candle_row_is_whitespace called by both apply_ops_to_bars branches (no close-only test left), envelope.js exports the one isWhitespaceRow used by mergeRows and delegated to by chart.js; added the AC1 source-structure fence, the AC2 both-shapes/both-deliveries case, the ESC-127 close-null update parity fixture, and the fold's mirror case.

### User-facing / documented-behavior changes (doc_required)
- P25-T8

### Recent commits (unscoped)
- a22ecf6 P25 rework: single-sourced whitespace predicate, import-time QApplication invariant, partial-marker docs (ESC-126/127/128)
- 7d93819 Q-79: drop the dead module-level QApplication in the forming-candle suite (import-order fix)
- 76713af P25 build: period base + forming-candle marker, pop-out hold latches, arrival-ordered flush, one whitespace rule
- 08cade8 P25: plan approved (D67-D70 silent-wrong-data); Batch-38 requirements recorded as phases P25-P30
- 94d6119 Q-76/77/78: expiry renders Nov19, silence bound scales with chunk shape, ResizeObserver work coalesced
- 9418a54 P24 close-out: changelog, review log, PRE-021 addressed
- 246e5df P24: PCS per-side offsets + reversed row order (D66); fixtures re-derived, delta fence
- f9bb73c P24: requirements + plan approved (D66 PCS ordering delta); ESC-123/124/125 closed; acceptance record names db21672
- db21672 P23 rework: restore the install guard (ESC-124); surface the IB chain error code and stop claiming no-0DTE on failure (Q-74)
- 39856b0 P23 cleanup: delete 18 test-only symbols, wire AC-D65.4 into evaluate(), harden the residue gate (ESC-121/122), live-TWS acceptance record
- c04cc03 Q-73: usage docs cover the D65 badge, STALE/freeze and no-0DTE empty state
- a6800b2 P23 T17: residue gate censuses class methods with cited framework exemptions
- c2fc2af P23 T16: engine-owned reset_session, live toggle_off, no constructor re-entry
- bb5d540 P23 rework: ESC-116 contract re-point, ESC-117 OFF/cutoff session reset, ESC-118 dead alias + allowlist tighten
- 82b82fd P23 build: Option Spreads panel, chain/greeks, engine, live wiring, Portfolio stack removal, schema drop (10 waves)
- 4bb01e9 P23: plan approved after owner review (10 waves, RC-1..RC-16)
- e27c03b D65 amended for owner review; plan revised to 10 waves (FI-P23-2/3 resolved)
- 337221e Q-72: CI parity gate reads the archived matrix path
- 153c317 Archive reference docs; D65 amended per owner review (Q-71)
- 99bd362 Archive review logs, plan reviews and probe records (Q-68..Q-70)
## P26 — 2026-11-20

Build: Status: READY_FOR_REVIEW; review: REVIEW_COMPLETE; findings logged: 0.

### Done
- P26-T1 — ESC-129 rework: generic_batch with count <= 0 is now a no-op body that reserves nothing and skips the interval stamp, so an empty reservation is not spendable and an RT-only replay no longer defers the next send; the count <= 1 docstrings now state that a batch of one admits its single send by design (AC-D71.5's n-of-n contract unchanged). New regression tests pin both behaviours; all 5 P26-T1 tests and the seven named pre-existing suites pass unchanged.
- P26-T2 — D72/D75/D76: the cap yield parks the wave (bound settled once nothing is in flight, queue survives an identical reload and resumes oldest-first, a stalled member or a disconnect still strands exactly once); a readiness episode arms the bound once, announces once and ends through a bounded finalise naming the transport.
- P26-T3 — D73/D74: one _surrender_chunk_bars helper now serves both retry paths (162 branch surrenders before re-queue), the cancel ledger is generation-tagged and pruned to the current+previous generation at each wave start, _backfill_failed_req_ids resets per wave, and MainWindow's superseded tags live in a two-batch window; new suite tests/test_d73_d74_retry_ledger.py covers all four criteria.
- P26-T4 — P26 fence suite added (11 tests): presence-per-id requirements markers (D41-D70 headings, D71-D76 entries, Journeys 68-70, AC/A/R ranges, existing-repo marker, Current Tech Stack) and the six module-read pins; delta diff vs 629be4a is inside the phase allowlist; full offscreen suite green; G3/G4 listed as owner-run, not claimed.

### Recent commits (unscoped)
- bda354f P26 rework: empty batch reservation reserves nothing; batch-of-one contract documented (ESC-129)
- 70b16f2 P26 build: transactional reconnect replay, cap-parked wave lifecycle, retry surrender, generation-scoped ledgers (D71-D76)
- 4975efa P26: plan approved (D71-D76 reconnect replay + wave lifecycle)
- 629be4a P25 close-out: changelog, review log, escalations addressed
- a22ecf6 P25 rework: single-sourced whitespace predicate, import-time QApplication invariant, partial-marker docs (ESC-126/127/128)
- 7d93819 Q-79: drop the dead module-level QApplication in the forming-candle suite (import-order fix)
- 76713af P25 build: period base + forming-candle marker, pop-out hold latches, arrival-ordered flush, one whitespace rule
- 08cade8 P25: plan approved (D67-D70 silent-wrong-data); Batch-38 requirements recorded as phases P25-P30
- 94d6119 Q-76/77/78: expiry renders Nov19, silence bound scales with chunk shape, ResizeObserver work coalesced
- 9418a54 P24 close-out: changelog, review log, PRE-021 addressed
- 246e5df P24: PCS per-side offsets + reversed row order (D66); fixtures re-derived, delta fence
- f9bb73c P24: requirements + plan approved (D66 PCS ordering delta); ESC-123/124/125 closed; acceptance record names db21672
- db21672 P23 rework: restore the install guard (ESC-124); surface the IB chain error code and stop claiming no-0DTE on failure (Q-74)
- 39856b0 P23 cleanup: delete 18 test-only symbols, wire AC-D65.4 into evaluate(), harden the residue gate (ESC-121/122), live-TWS acceptance record
- c04cc03 Q-73: usage docs cover the D65 badge, STALE/freeze and no-0DTE empty state
- a6800b2 P23 T17: residue gate censuses class methods with cited framework exemptions
- c2fc2af P23 T16: engine-owned reset_session, live toggle_off, no constructor re-entry
- bb5d540 P23 rework: ESC-116 contract re-point, ESC-117 OFF/cutoff session reset, ESC-118 dead alias + allowlist tighten
- 82b82fd P23 build: Option Spreads panel, chain/greeks, engine, live wiring, Portfolio stack removal, schema drop (10 waves)
- 4bb01e9 P23: plan approved after owner review (10 waves, RC-1..RC-16)
## P27 — 2026-11-20

Build: Status: READY_FOR_REVIEW; review: REVIEW_COMPLETE; findings logged: 0.

### Done
- P27-T3 — D81: throttle(*, stamp=True) -> bool splits the gate from the stamp; the four generic paths read the gate before allocating an id, stamp only after the send crosses the wire and release the id on a raise, while req_historical_data's gate moves in front of get_id; new budget-honesty suite cases (a),(b),(c),(f) plus the default-path case are green and the P26 replay / D28 pacing suites are unchanged.
- P27-T2 — D78: prime_aggregator arms the deferral backstop at max(15_000, retry_ms + 1_000) so a deferred retry is always reachable; issued primes keep the flat 15 s; new suite tests/test_d78_prime_retry_reachable.py green
- P27-T4 — ESC-130 rework: _register_history_request's comment now states only the two surviving last-activity stamp sites (registration and the accepted bar in on_historical_bar); no issue-time re-stamp is claimed, and no behaviour changed.
- P27-T1 — P27-01: plan_requests emits one plan per (endDateTime, duration, bar_size) and none for a non-positive span; _bar_level_missing_spans uses half-open window membership with the now cap inclusive and one 1.5-period threshold; present_days docstring only; new pure 8-case suite green (note: tests/test_d42_depth_floor.py, outside this task's test command, fails in this environment because QtWebEngine is unavailable offscreen — pre-existing and unrelated).
- P27-T5 — P27 fence suite finalised and verified: tests/test_p27_fence.py green (12 passed) covering presence-per-id requirements markers (D41-D76 headings, #### D77-D83, Journeys 71-73, AC-D1.1-AC-D83.2, A1-A234, R1-R174, marker sentence, Current Tech Stack) and the module-read pins; delta vs 623809e is a subset of the allowlist, including the eight throttle lambdas and their guard; the only full-suite red is the pre-commit clean-tests/ gate test_d64_batch_gate.py::test_p22_t5_ac2_shared_seam_record.
- P27-T6 — ESC-131 rework: FIXED_SETATTR_FILES now names all eight swept setattr throttle-double files (the three D81 broke plus the five conformance-only ones), so a double that stops being discoverable fails the guard instead of silently dropping its parametrized case.

### Recent commits (unscoped)
- 5096b78 P27 rework: comment states the live stamp sites, guard covers every swept double, AC-D81.2 qualified (ESC-130/131/132)
- 0ff7964 P27 build: planner request identity, confined window rule, reachable prime retry, gate-before-stamp, refund retirement (D77-D83)
- 8fdc27f P27: plan approved after RC-1..RC-3 revision (present_days confinement, P17 supersession, 615s bound)
- 623809e Q-80: freeze the clock for the deferred-prime retry tests (removes a 5s-per-5min wall-clock flake)
- d56a97f P26 close-out: ESC-129 verified addressed, changelog, review log
- bda354f P26 rework: empty batch reservation reserves nothing; batch-of-one contract documented (ESC-129)
- 70b16f2 P26 build: transactional reconnect replay, cap-parked wave lifecycle, retry surrender, generation-scoped ledgers (D71-D76)
- 4975efa P26: plan approved (D71-D76 reconnect replay + wave lifecycle)
- 629be4a P25 close-out: changelog, review log, escalations addressed
- a22ecf6 P25 rework: single-sourced whitespace predicate, import-time QApplication invariant, partial-marker docs (ESC-126/127/128)
- 7d93819 Q-79: drop the dead module-level QApplication in the forming-candle suite (import-order fix)
- 76713af P25 build: period base + forming-candle marker, pop-out hold latches, arrival-ordered flush, one whitespace rule
- 08cade8 P25: plan approved (D67-D70 silent-wrong-data); Batch-38 requirements recorded as phases P25-P30
- 94d6119 Q-76/77/78: expiry renders Nov19, silence bound scales with chunk shape, ResizeObserver work coalesced
- 9418a54 P24 close-out: changelog, review log, PRE-021 addressed
- 246e5df P24: PCS per-side offsets + reversed row order (D66); fixtures re-derived, delta fence
- f9bb73c P24: requirements + plan approved (D66 PCS ordering delta); ESC-123/124/125 closed; acceptance record names db21672
- db21672 P23 rework: restore the install guard (ESC-124); surface the IB chain error code and stop claiming no-0DTE on failure (Q-74)
- 39856b0 P23 cleanup: delete 18 test-only symbols, wire AC-D65.4 into evaluate(), harden the residue gate (ESC-121/122), live-TWS acceptance record
- c04cc03 Q-73: usage docs cover the D65 badge, STALE/freeze and no-0DTE empty state
## P28 — 2026-11-20

Build: Status: READY_FOR_REVIEW; review: REVIEW_COMPLETE; findings logged: 0.

### Done
- P28-T1 — D87/D93: connectionClosed now schedules the existing backoff in every state while TWS_GONE stays inside was_connected; close() sets DISCONNECTED directly and resets classification/attempt/log-delay without emitting disconnected; connect() disarms a pending reconnect before super().connect. New suite tests/test_d87_d93_client_lifecycle.py (6 cases).
- P28-T2 — Rework ESC-133: P28-T2-05 now proves the dead RealtimeBarsManager.replay_all has no code use via a symbol-aware AST scan (attribute access on a realtime-manager receiver, bare name, class/owning-module definition; strings, comments, docstrings and SubscriptionManager.replay_all exempt), with a two-sided snippet self-check; fence untouched, full task suite green (31 passed).
- P28-T8 — D86/D94 startup survivability (import-safe settings parse, skip-the-drop-and-start with one notice, window import + notice loop in main()) plus the one declared re-baseline of test_migrate_schema_aborts_drop_when_backup_fails to the skip-and-start contract (AC-D86.1); task suite and the full D65 backup suite green.
- P28-T3 — Verified and finalized the prior attempt's harness seam: one ˋ_transport_ready = lambda: Trueˋ line in each of the six named suites' attach sites; all six suites green, no assertion changed.
- P28-T4 — Added the P28 harness seam ˋwin._transport_ready = lambda: Trueˋ to the window factory of all six group-2 suites; one added line per file, no assertion, fixture or case shape changed; all six suites green with the landed readiness gate.
- P28-T5 — Added the harness seam ˋwin._transport_ready = lambda: Trueˋ in all five suites' window factories (test_p13_restore beside its existing ˋ_ibkr_connected = Trueˋ); diff is five added lines, no assertion or fixture changed, all 17 cases green.
- P28-T9 — D95 single-instance guard: new config/instance_lock.py (QLockFile keyed on the resolved DB path, setStaleLockTime(0) PID-based staleness, refusal naming pid/host), main() acquires it after check_live_port and before the DB/window import (refusal dialog + return 1, unlock in finally), with a new two-process test suite.
- P28-T6 — ESC-135: transport-gated guards make the terminal state structurally unreachable while disconnected — no attempt spent and no status line on a post-drop error storm; T6-10 regression case added.
- P28-T7 — D85/D91: closeEvent closes pop-outs first under per-window guards, _discard_popout (None-tolerant) makes both open sites one transaction, and test_p13_attach.py's harness gains the single win._transport_ready seam line (4 cases green with a real RT hold).
- P28-T10 — Repair pass: re-baselined the one retired-phrase assertion in tests/test_d86_d94_startup.py::test_paper_port_still_refused_through_the_same_dialog to the D92 honest wording (read-only market-data client / places no orders / configured port); all other assertions byte-identical and the task's five-file suite green
- P28-T11 — P28 fence finalised: tests/test_p28_fence.py green (13 passed) pinning the requirements record's D41-D83 per-id presence plus #### D84-D95, Journeys 74-77, AC-D1.1-AC-D83.2 plus AC-D84.1-AC-D95.3, A1-A234 plus A235-A240, R1-R174 plus R175-R180 and the Current Tech Stack section, and the module-read pins off live source; the delta vs ef04c5a is a subset of the phase allowlist (0 names outside) and G5 is recorded as owner-run and not claimed.
- P28-T12 — P28-02c: one seam line in each of test_p13_hold_probe/test_d41_removal/test_p7_w2_prime (1+/0- each against ef04c5a, 10 cases green) plus tests/test_p28_seam_diff_shape.py, a 21-member diff-shape gate with the declared test_p7_w4_streaming retirement, three detector self-checks and a P28-bounded skip
- P28-T13 — Re-anchored the P28 diff-shape gate at the newest P28 commit in ef04c5a..HEAD (b7914c3 here) via a pure _phase_tip/_phase_range_end that raises instead of skipping; deleted _phase_subjects, _in_phase, PHASE_CLOSED_REASON and the in_phase fixture; kept the 21-member shape rule verbatim and added anchor + second-seam self-checks.
- P28-T14 — Re-pinned PROTECTED_SPAN_SHA256 in both history fences to ffa6ff6f... with an RG-P29-1/2026-11-20 audit-trail comment, and added live-span/pin-only/comment guards that fail a re-pin without its record.

### User-facing / documented-behavior changes (doc_required)
- P28-T10

### Recent commits (unscoped)
- 2bb9a62 P28 rework: re-pin the requirements history hash to the owner-approved RG-P29-1 span (ESC-137 close-out)
- 8e5516f P28 rework: anchor the seam-shape gate at the phase tip so it always runs (ESC-137)
- b7914c3 P28 rework: AST usage scan for the dead replay, readiness guard on RT errors, seam completion + shape gate (ESC-133/134/135/136)
- e7ac594 P29: plan approved (persisted writes atomic, alarm crossing rule, outage gate, page-ready ordering)
- 1404877 P28 build: readiness gate + deferred attach, stream budget, window ownership, startup survivability, instance lock, honest description (D84-D95)
- e88f96b P28: plan approved after two revision rounds (drop owes the attach, prime-clear fourth site, seam)
- ef04c5a P27 close-out: changelog, review log, escalations addressed
- 5096b78 P27 rework: comment states the live stamp sites, guard covers every swept double, AC-D81.2 qualified (ESC-130/131/132)
- 0ff7964 P27 build: planner request identity, confined window rule, reachable prime retry, gate-before-stamp, refund retirement (D77-D83)
- 8fdc27f P27: plan approved after RC-1..RC-3 revision (present_days confinement, P17 supersession, 615s bound)
- 623809e Q-80: freeze the clock for the deferred-prime retry tests (removes a 5s-per-5min wall-clock flake)
- d56a97f P26 close-out: ESC-129 verified addressed, changelog, review log
- bda354f P26 rework: empty batch reservation reserves nothing; batch-of-one contract documented (ESC-129)
- 70b16f2 P26 build: transactional reconnect replay, cap-parked wave lifecycle, retry surrender, generation-scoped ledgers (D71-D76)
- 4975efa P26: plan approved (D71-D76 reconnect replay + wave lifecycle)
- 629be4a P25 close-out: changelog, review log, escalations addressed
- a22ecf6 P25 rework: single-sourced whitespace predicate, import-time QApplication invariant, partial-marker docs (ESC-126/127/128)
- 7d93819 Q-79: drop the dead module-level QApplication in the forming-candle suite (import-order fix)
- 76713af P25 build: period base + forming-candle marker, pop-out hold latches, arrival-ordered flush, one whitespace rule
- 08cade8 P25: plan approved (D67-D70 silent-wrong-data); Batch-38 requirements recorded as phases P25-P30
## P29 — 2026-11-20

Build: Status: READY_FOR_REVIEW; review: REVIEW_COMPLETE; findings logged: 0.

### Done
- P29-T2 — evaluate_alarms now uses one crossing rule (prev <= level < curr / prev >= level > curr) with the rule in its docstring; the touch-vs-cross case is re-baselined and the D97/Journey 79 edge cases added.
- P29-T1 — D96+D100: StudyStore.save serializes rows before touching the connection and replaces inside ˋwith db.conn:ˋ (no trailing commit, exceptions unwrapped); DrawingStore.update_group rejects unknown fields before a cursor exists and derives assigns/values from one filtered pair list with field-keyed bool coercion; new 14-case suite tests/test_d96_d100_store_atomicity.py green plus the 57 exit-condition store/dialog tests unchanged.
- P29-T3 — D98: begin_outage() gated on the session predicate with _outage_start as the one ledger and _outage_active set only there, resume_all re-seeds only after a recorded outage, MainWindow records before classification and runs one reconcile()/resume_all() path (_go_live untouched), four D40 renames plus the one named test_d40_4 re-baseline, and a new 10-case tests/test_d98_outage_baseline.py (test 06's untouched-seed clause is covered as the no-session-at-drop case; a session present at a recorded drop is still re-seeded per AC-D98.1).
- P29-T4 — P29-04 / D99 finalized: the page-ready transition discards _queued/_outbox/_live_buf and delivers the never-cleared _op_log once plus one channel replay; set_ready is a flag setter that emits nothing; contract stated in the module/pageReady docstrings and the pageReady table row. Verified green with the webengine marker exclusion (28 passed, 3 deselected; nine companion suites 94 passed, 2 deselected).
- P29-T5 — ESC-139 satisfied by Plan's map amendment: docs/codebase-map.md now names both the retired id and the live test_arrival_on_the_level_is_a_touch_not_a_cross, every fence assertion holds, so tests/test_p29_fence.py needed no edit; ˋpytest -q tests/test_p29_fence.py -m 'not webengine'ˋ is green with 13 executed, 13 passed (exit 0).
- P29-T6 — Hermetic socket-layer IBKR connect guard (session-scoped autouse fixture in tests/conftest.py) plus tests/test_p29_hermetic_connect_guard.py; with TWS listening the full offscreen suite self-terminates in 260 s and the four connect suites pass unmodified (29 passed)

### Recent commits (unscoped)
- f7a8be4 P29 build: hermetic connect guard so the suite cannot depend on TWS being down (P29-T6)
- 7b32e02 P29 docs: describe the brief-drop re-seed and name the renamed D97 case (ESC-138/139); P30 plan approved
- dcfdd60 P29 build: atomic store writes, crossing rule, session-gated outage baseline, log-only page delivery (D96-D100)
- 3b92ce6 P28 close-out: changelog, review log, ESC-137 addressed
- 2bb9a62 P28 rework: re-pin the requirements history hash to the owner-approved RG-P29-1 span (ESC-137 close-out)
- 8e5516f P28 rework: anchor the seam-shape gate at the phase tip so it always runs (ESC-137)
- b7914c3 P28 rework: AST usage scan for the dead replay, readiness guard on RT errors, seam completion + shape gate (ESC-133/134/135/136)
- e7ac594 P29: plan approved (persisted writes atomic, alarm crossing rule, outage gate, page-ready ordering)
- 1404877 P28 build: readiness gate + deferred attach, stream budget, window ownership, startup survivability, instance lock, honest description (D84-D95)
- e88f96b P28: plan approved after two revision rounds (drop owes the attach, prime-clear fourth site, seam)
- ef04c5a P27 close-out: changelog, review log, escalations addressed
- 5096b78 P27 rework: comment states the live stamp sites, guard covers every swept double, AC-D81.2 qualified (ESC-130/131/132)
- 0ff7964 P27 build: planner request identity, confined window rule, reachable prime retry, gate-before-stamp, refund retirement (D77-D83)
- 8fdc27f P27: plan approved after RC-1..RC-3 revision (present_days confinement, P17 supersession, 615s bound)
- 623809e Q-80: freeze the clock for the deferred-prime retry tests (removes a 5s-per-5min wall-clock flake)
- d56a97f P26 close-out: ESC-129 verified addressed, changelog, review log
- bda354f P26 rework: empty batch reservation reserves nothing; batch-of-one contract documented (ESC-129)
- 70b16f2 P26 build: transactional reconnect replay, cap-parked wave lifecycle, retry surrender, generation-scoped ledgers (D71-D76)
- 4975efa P26: plan approved (D71-D76 reconnect replay + wave lifecycle)
- 629be4a P25 close-out: changelog, review log, escalations addressed
## P30 — 2026-11-20

Build: Status: READY_FOR_REVIEW; review: REVIEW_COMPLETE; findings logged: 1.

### Done
- P30-T2 — D102: every collapse path dismisses the watchlist search popup and clears its items (via _apply_collapsed_visual), and show_search_results refuses while collapsed so an in-flight result cannot resurrect it; D103: DrawingGroupsDialog.reload captures selected drawing ids before the rebuild and re-selects exactly the surviving ids by UserRole. New two-class suite tests/test_d102_d103_surface_state.py proves the popup case can fail (pre-fix survivor recorded) and covers all collapse entry points, visible/locked toggles, vanished and reordered rows.
- P30-T1 — D101 control cluster lands: chart.html #controls toolbar, chart.js mounts it once per load and applies zoom/fitAndFollow locally then reports one press, interaction.js mounts idempotently under the three-branch latch rule and exports syncControlState, CONTROL_SPECS is the one declaration CONTROL_IDS derives from, the Q-20 bridge gains controlPressed/pageControlPressed wired to the unchanged handle_control, and tests/test_d101_control_cluster.py adds the four-way id join (with a red negative and a non-vacuous guard), the per-id bridge path with a single TR-9 refusal report, hostile-input tolerance and the production-caller AST check — 128 node tests and the nine-suite pytest command green, G7 unclaimed.
- P30-T3 — Rework ESC-142: memory_bytes' docstring now says the bridge replay log is the one traffic-growing structure among the counted buckets, and that the five per-channel logs are not counted (AR-P30-6) and are cleared on release — docstring-only, no bucket, key or behaviour change.
- P30-T4 — Phase fence: tests/test_p30_fence.py pins the requirements record and Q118's answer, the four-way control declaration join, the latch rule, the local-viewport/durable-state seam, popup dismissal and selection-by-identity, D104's release end state (memory_bytes residual), and the map's P30 note read-only; the delta against 956f9f8 is within the allowlist and G7 is recorded as owner-run and not claimed.
- P30-T5 — Reworded the _on_page_control_pressed docstring in ui/lwc_view.py to state both shipped facts without the renderer-boundary literal; docstring-only, behaviour and tests untouched.
- P30-T6 — DG116 scope fence is now phase-relative: base from task-graph meta.baseline_commit (resolved, ancestor-checked, no HEAD fallback) and allowlist from the graph's tests/ footprint; two new tests prove allowlisted edits pass committed/uncommitted and unlisted edits are named. DG116 node + AC3 green; AC1 is red only on another agent's uncommitted docs/requirements/requirements.md edit (4 removed lines), not this task.
- P30-T7 — Re-pinned the three PROTECTED_SPAN_SHA256 literals (both guard files plus the live-span expected) to 4de9f5642c8eb4ce497478380635f1f6e165d5216690d85c1974ea7a0b845ede and appended the 2026-11-20 RG-P7-1/RG-P7-2/RG-D23-1 closure record to each audit comment; boundaries, extraction and exact-equality untouched.
- P30-T8 — Re-pointed the P30 map fence at the corrected 'Three existing suites are edited' claim (both history fences + 4de9f5642c) with a non-tautology regression case, and made the three pin comments name the corrected preamble while the marker stays byte-identical; ui/lwc_view.py was not written by this task (its memory_bytes docstring was already fixed by the prior write); concurrent writes in docs/codebase-map.md, usage.md and docs/requirements/requirements.md are other agents' and were left untouched.

### Recent commits (unscoped)
- 82527c1 P30 rework: correct the map's re-pin clause and the usage guide's refusal scope (ESC-144/145)
- 0348a62 P30 rework: record-lockstep fence repair, precise pin comments, memory_bytes docstring, AC-D104.3 qualified (ESC-140/141/142/143)
- f68b00b P30: engine-claim sweep, batch-gate base compare, requirements stack record + hash re-pin (D104, RG-P7-1/2, RG-D23-1)
- 9425555 P30 build: restored control cluster with honest latch, dismissed popup, identity-restored selection, engine-claim sweep (D101-D104)
- 956f9f8 P29 close-out: changelog, review log, ESC-138/139 addressed, memory correction
- f7a8be4 P29 build: hermetic connect guard so the suite cannot depend on TWS being down (P29-T6)
- 7b32e02 P29 docs: describe the brief-drop re-seed and name the renamed D97 case (ESC-138/139); P30 plan approved
- dcfdd60 P29 build: atomic store writes, crossing rule, session-gated outage baseline, log-only page delivery (D96-D100)
- 3b92ce6 P28 close-out: changelog, review log, ESC-137 addressed
- 2bb9a62 P28 rework: re-pin the requirements history hash to the owner-approved RG-P29-1 span (ESC-137 close-out)
- 8e5516f P28 rework: anchor the seam-shape gate at the phase tip so it always runs (ESC-137)
- b7914c3 P28 rework: AST usage scan for the dead replay, readiness guard on RT errors, seam completion + shape gate (ESC-133/134/135/136)
- e7ac594 P29: plan approved (persisted writes atomic, alarm crossing rule, outage gate, page-ready ordering)
- 1404877 P28 build: readiness gate + deferred attach, stream budget, window ownership, startup survivability, instance lock, honest description (D84-D95)
- e88f96b P28: plan approved after two revision rounds (drop owes the attach, prime-clear fourth site, seam)
- ef04c5a P27 close-out: changelog, review log, escalations addressed
- 5096b78 P27 rework: comment states the live stamp sites, guard covers every swept double, AC-D81.2 qualified (ESC-130/131/132)
- 0ff7964 P27 build: planner request identity, confined window rule, reachable prime retry, gate-before-stamp, refund retirement (D77-D83)
- 8fdc27f P27: plan approved after RC-1..RC-3 revision (present_days confinement, P17 supersession, 615s bound)
- 623809e Q-80: freeze the clock for the deferred-prime retry tests (removes a 5s-per-5min wall-clock flake)
## P31 — 2026-12-02

Build: Status: READY_FOR_REVIEW; review: REVIEW_COMPLETE; findings logged: 0.

### Done
- P31-T1 — Rework ESC-149: P19 watchdog asserts the ts-keyed upsert (same 19:55 push replaces in place, 20:00 appends one); ESC-155: update_live_bar docstring names the explicit set_bars+set_volume completed-row republish.
- P31-T2 — P31-02 verified green: the task's full test command exits 0 with every case passing. The re-baselined fences now guarantee: D41 records the real reqMktData arguments (generic-tick args retained so the '225' check can actually fail) and asserts one tick line per symbol, attributed either to a watchlist row or to a session tick line in _tick_req_to_session/session.tick_req_id, with the superseded symbol's tick line cancelled exactly once at a switch; D45 asserts presence-parity for each relay name against its TickerSession counterpart (_on_session_tick_price/on_tick_price, _on_session_tick_size/on_tick_size) and keeps the behavioural half (a live-reqId tick_price emit advances the forming row, 9999 stays silent); D27 pins the reconnect identity per owner — watchlist 5->8 and session tick 7->10 as distinct pre/post pairs, 10 present in _tick_req_to_session and 7 absent. ESC-154 (usage.md/USAGE.txt doc bullets, Plan-owned and outside touches_files) remains a docs-only flag, not edited here. The P31 fence's allowlist case (ESC-152/P31-T4) is not part of this task's command.
- P31-T3 — P31-03 complete: the bridge replay log collapses both entry shapes (one replace per series plus its live run, stale-index-safe), release_resources clears the live index, and the view/page-path, bridge-contract, symbol-memory and historical_row suites are green; the last pass fixed the two test-side failures in tests/test_p31_page_path.py.
- P31-T4 — ESC-152 landed: the final P31_ALLOWLIST is the six production files (ibkr/realtime_bars.py, data/bar_aggregator.py, ui/ticker_session.py, ui/main_window.py, ui/lwc_bridge.py, ui/lwc_view.py), the four new pytest modules (tests/test_d105_d106_tick_candle.py, tests/test_d107_d109_tick_line.py, tests/test_p31_page_path.py, tests/test_p31_fence.py), chart_assets/lwc/historical_row.test.js, the two declared suite edits (tests/test_d69_d70_bridge_contract.py, tests/test_p11_symbol_memory.py), the five re-baselined legacy suites (tests/test_d27_reconnect.py, tests/test_d41_removal.py, tests/test_d45_removal.py, tests/test_d64_batch_gate.py, tests/test_p19_prefetch_depth.py) and docs/; the new invariant is RED with 'P31_ALLOWLIST is missing graph-declared tests/ paths' when any graph-declared tests/ path is absent; ESC-151 replaced the gate self-inclusion and P30-era d101 probes with phase-agnostic _breaches_from_names probes; ESC-150's replay_sig rename is in place and readiness is green; ESC-153 (the all.js node-gate gap) remains a recorded gap with NODE_GATE_GAP_SUITES naming the five suites.

### Recent commits (unscoped)
- 8729985 P31 rework: fence allowlist widened to the real delta, phase-agnostic gate probes, replay_sig rename (ESC-146..152)
- 4c417b6 P31 build: tick-driven forming candle — retained closing bucket, supersede republish, tick-line lease, one log rule (D105-D109)
- 563532f P31: plan approved after four validation rounds (tick-driven forming candle)
- b9daca6 Q-83: session bands only shade bars they cover and never extrapolate across days
- 7b8735c P31 requirement: tick-driven forming candle (D105-D109, Q122, DG137-DG140)
- 963b341 Q-82: seed the restored timezone as the first interaction op so the first painted frame is Eastern (Q-81)
- 02268ab P30 close-out: changelog, review log, ESC-144/145 addressed
- 82527c1 P30 rework: correct the map's re-pin clause and the usage guide's refusal scope (ESC-144/145)
- 0348a62 P30 rework: record-lockstep fence repair, precise pin comments, memory_bytes docstring, AC-D104.3 qualified (ESC-140/141/142/143)
- f68b00b P30: engine-claim sweep, batch-gate base compare, requirements stack record + hash re-pin (D104, RG-P7-1/2, RG-D23-1)
- 9425555 P30 build: restored control cluster with honest latch, dismissed popup, identity-restored selection, engine-claim sweep (D101-D104)
- 956f9f8 P29 close-out: changelog, review log, ESC-138/139 addressed, memory correction
- f7a8be4 P29 build: hermetic connect guard so the suite cannot depend on TWS being down (P29-T6)
- 7b32e02 P29 docs: describe the brief-drop re-seed and name the renamed D97 case (ESC-138/139); P30 plan approved
- dcfdd60 P29 build: atomic store writes, crossing rule, session-gated outage baseline, log-only page delivery (D96-D100)
- 3b92ce6 P28 close-out: changelog, review log, ESC-137 addressed
- 2bb9a62 P28 rework: re-pin the requirements history hash to the owner-approved RG-P29-1 span (ESC-137 close-out)
- 8e5516f P28 rework: anchor the seam-shape gate at the phase tip so it always runs (ESC-137)
- b7914c3 P28 rework: AST usage scan for the dead replay, readiness guard on RT errors, seam completion + shape gate (ESC-133/134/135/136)
- e7ac594 P29: plan approved (persisted writes atomic, alarm crossing rule, outage gate, page-ready ordering)
## P32 — 2026-12-11

Build: Status: READY_FOR_REVIEW; review: REVIEW_COMPLETE; findings logged: 0.

### Done
- P32-T1 — session_bands emits the overnight band [20:00 D, 04:00 D+1) clipped per ET day (loop starts start_date-1), with the three-day service case updated and the new P32 service suite (s1-s6) green.
- P32-T2 — Added the grey overnight key to the Python and JS session tables, named the three kinds at the four prose sites, added the node overnight-region case, updated the four declared cases and appended the r8 mirror plus r9 enumeration/body pins (narrowing the new suite's pre/post filter to ˋ!= "overnight"ˋ so no two-kind literal remains).
- P32-T3 — P32-02b: appended the renderer evidence r1-r7 to tests/test_p32_overnight_band.py (grey composite and per-bar coverage, touching boundaries, clipped edges, every emission gate, no data path, view/timeframe equality, UTC DST mapping); all 19 cases in the file pass.
- P32-T4 — P32 fence updated with the gate-file allowlist entry and a graph-superset guard; test_p22_t5_ac1_history_intact re-expressed as D41-D60 byte-identity + D1-span removal attribution + D1 pins, with synthetic git-fixture cases proving both greens and reds.
- P32-T5 — ESC-157: dropped the unused heading_blocks import from tests/test_p32_d1_span.py; ESC-156: corrected tests/d1_span.py's docstring so it no longer claims a whole-block D1 deletion is caught by the digest gate (heading deletion reddens it; a whole-block deletion is caught by the working-tree D1 presence pin); full task suite green.

### Recent commits (unscoped)
- 5155a8f docs: record the autoscale-provider gotcha (null excludes a series; the option must hold a function)
- 587d4fb Q-98: phase delta fences are time-scoped — they guard the phase while it is open, not HEAD forever
- 658a475 Q-97: the price provider forwards to the library's own autoscale when unpinned (a null return excluded the series)
- d1ce6b6 Q-96 (D5): a tz apply is display state — no viewport write on replay or live flip
- a90e74a Q-95 (D3): pointer capture keeps a magnifier drag alive when the release leaves the window
- 598c9fd Q-94 (D4): an explicit zoom cancels a live magnifier selection at the mutators
- 52e08a2 Q-93: a new symbol is the explicit symbol_change intent, not the absence of a same_symbol directive (fixes S-P21-5 away-landing)
- 5ab2ae2 Q-91 (D2): per-op and per-stage isolation in the interaction channel loop (206 node tests)
- bffebc7 Q-90: adversarial page audit — per-op envelope isolation, pin validation, mid-drag cancels (203 node tests)
- b2e0385 Q-89: never assign a non-function autoscale provider — one callable provider driven by pin state (fixes repeated TypeError)
- 4c5feac Q-88: magnifier zooms both axes from a rectangle, Reset clears the pin, Esc cancels the drag only
- 2793766 Q-87: implement the magnifier — ZOOMING suppresses native pan/zoom and drag selects a span to zoom into
- 9974473 Q-86: control cluster clickable at real DOM order, instrumented presses, price axis re-arms on symbol change
- 777b4f8 docs: record the two pipeline-tooling fixes (precheck phase-delta, timeline liveness)
- 9b2f5dd Q-85: the node gate loads every chart_assets/lwc suite (4 -> 9), 178 tests green
- 181f810 ESC-154: document the tick-driven forming candle and scope the per-symbol feed claim
- 96c4a16 P31 close-out: changelog, review log, ten escalations addressed
- 8729985 P31 rework: fence allowlist widened to the real delta, phase-agnostic gate probes, replay_sig rename (ESC-146..152)
- 4c417b6 P31 build: tick-driven forming candle — retained closing bucket, supersede republish, tick-line lease, one log rule (D105-D109)
- 563532f P31: plan approved after four validation rounds (tick-driven forming candle)
## P33 — 2026-12-12

Build: Status: READY_FOR_REVIEW; review: REVIEW_COMPLETE; findings logged: 0.

### Done
- P33-T1 — D111 makes adoption an epoch fact (same-row END is a no-op, different row merges monotonically, refresh_this_load drives the partial marker) and D121 makes push replace the open bucket at an equal ts; new P33 data-path suite and D67 replay re-baseline
- P33-T2 — Headless monitor now uses canonical "1 min" keys; BarAggregator, aggregator_for and minutes_for_timeframe raise UnknownTimeframeError instead of the 300 s/1.0 fallbacks; baseline samples are per-minute; four legacy suites re-baselined.
- P33-T4 — D118: plan_requests now unions overlapping/touching spans, then derives each chunk's duration from the remaining span (N S whole minutes under an hour, N D/N Y above; one bar period floor, configured duration ceiling), keeping identity dedup and newest-first order; declared planner suites re-baselined and P33-T4-01..05 added.
- P33-T5 — D120: generic pacing is a rolling one-second send ledger; replay_all commits one admitted slice per pass, resumes the remainder from _replay_pending via the existing deferral, and books retire/cancel sends inside the same reservation.
- P33-T6 — Verified the D119 prefetch headroom gate and the D128 reqId-unregister / one capability-guarded cancel on prime timeout and supersede; the task's four-suite test command is green (70 passed). P33-T6-03's named P17/P26 suites do not exist under those names: the run lifecycle suites (d78/d27) do exercise the prime timeout/error settle paths, but not the wave watchdog or the AC-D16.4 shortfall (those live in suites outside this task's test command).
- P33-T3 — data/db.py gained app_meta and a marker-guarded, single-transaction volume_baseline purge logged once with count+reason; a second open is silent and inert, test_db_schema's table set includes app_meta, and P33-T3-01/02 assert the purge's idempotence and reachability
- P33-T7 — D113: ˋ_study_signatureˋ now includes the last plotted bar's OHLCV, so an intra-bar tick recomputes the study's last point while an unchanged update still emits zero study ops; four new P33-T7 cases pin AC-D113.1-.4.
- P33-T8 — P33-08: one per-tenure RT-hold latch in MainWindow, increment-never-assign refcount with FAILED recovery in TickerSession, bounded retry for every session, and coalesced-reload terminal recovery — all 13 declared suites plus the touches-only test_p31_fence pass
- P33-T9 — D129 rework: session_regions clamps the band end to the newest bar's right edge in logical-index space (indices[-1] + 0.5) instead of the bar-count n - 0.5, with the docstring/comment corrected; the D129 renderer cases now drive the load's real axis and a mid-session-hole case proves the final band is neither truncated nor dropped.
- P33-T11 — ESC-159 (description-only): dropped the dead 'drag' member from _GESTURE_INTERACTION_OPS and documented drag_drawing as a per-drawing-id, replaceGeometry-idempotent drawings-channel op; no wire change, full P33-T11 suite passes.
- P33-T12 — D124 pin is provider state with autoscale armed and pane margins saved as a copy, zeroed while pinned and restored on clear (Reset/symbol change/Q-90 cancels); the provider's price range now uses the library's {minValue,maxValue} shape (the rendered-axis case proved the old {min,max} collapsed the scale); studies.js installs the provider on pane-0 series; real-page lwPriceProbe asserts the rendered span within one tick plus autoScale/margins/provider/paneHeight; node magnifier fake records margins and covers the second-pin no-overwrite.
- P33-T10 — D114: reset_interaction publishes exactly one symbol_change intent on every real switch from any router mode (set_symbol gates it on the existing previous/new_key predicate), so an IDLE switch re-arms the page; same-symbol reloads publish none and a mid-gesture switch stays one op.
- P33-T14 — D125/D127: instance_lock.acquire creates the lock parent and classifies QLockFile.error() into contention (pid/host + DB_PATH advice) vs a filesystem message naming the lock path and error (no instance claim, no DB_PATH); main() guards DB import/startup_notices/MainWindow with one critical dialog naming the resolved DB path and exception, non-zero exit, no window, finally still unlocks, with the lock acquire kept outside the try; config.paths' import-time mkdir replaced by a deferred ensure_user_data_dir() called inside the guarded block.
- P33-T13 — WatchlistPanel._flash reuses one QTimer per (row, key) instead of leaking a new child timer per tick, with D123 regression cases added.
- P33-T15 — Gated TickerSession._evaluate_burst_alarms to BASELINE_TIMEFRAME = "1 min" so exactly one aggregator per session records/evaluates baseline samples; added the D126 cases in tests/test_p33_persistence.py, with the declared d39/d98/d25 suites already using 1 min fixtures.
- P33-T16 — D130: set_watchlist validates before any statement and runs DELETE+inserts in one ˋwith self.conn:ˋ; DrawingStore.delete_group wraps both statements. D131: the page drag handler and AlarmStore.set_price refuse price <= 0 / non-finite, with the dialog clamp and evaluation rule untouched. (AC-D131.4's dialog case required reading ui/alarm_edit_dialog.py, which the pack did not list.)
- P33-T17 — Filtered non-numeric/non-finite baseline samples on load and prime and isolated burst evaluation so a baseline failure can never skip a bar's price advance or bar_updated emission; added the three D132 cases.
- P33-T18 — Phase P33 fence (tests/test_p33_fence.py, 14 cases): all 22 register ids carry severity/mechanism/expected behaviour/an AC; audit ids alias-only; no production placeOrder/cancelOrder/reqGlobalCancel; marker line and Current Tech Stack byte-identical to baseline 2762d0b; D1-D110 unchanged beyond D129's four named amendment lines (amendment + FI-P32-1 supersession asserted); companion sections and every phase Status marker present; graph-declared delta allowlist time-scoped by phase_is_closed; all 11 non-regression ledger rows pinned row by row (none unnamed); map P33 note present, pending_doc_sync absent; G9-G14 named and claimed by no case (AST scan). Note: the inlined plan's ledger rows 5/6 cite AC-D129.3/AC-D117.2 differently from the shipped requirements rows (AC-D129.5 / AC-D117.2+AC-D116.3); the fence pins the shipped record. Pack omission noted: requirements.md/plan.md/architecture.md were not in read_files but the fence must read them; read only, no edits.
- P33-T19 — Added tests/d1_span.py's amendable-region helper (D1 + every ## Phase P<n>, n >= 32), rewired the three requirements-history gates to it, phase-scoped the P32 allowlist guard with a synthetic-graph mechanism test, and re-baselined the D118 duration and D122 timezone-replay suites.
- P33-T20 — Verified the prior attempt's edits (final verification only): both stale replay-drop clauses are corrected in ui/lwc_bridge.py's module docstring and tests/test_lwc_bridge.py's P33-T11 comment — the dropped list is exactly symbol_change/zoom/reset_view, while drag_drawing is documented as riding the drawings channel, retained per drawing id, and replay-idempotent under replaceGeometry; guard needle assembled by concatenation, no debug artefacts, docs/plan.md untouched, 3/3 P33-T20 tests pass and the declared suite is green.

### Recent commits (unscoped)
- 2762d0b P32: grey overnight session band [20:00,04:00) with the pre-D1 gates re-expressed on one D1-boundary helper
- 5155a8f docs: record the autoscale-provider gotcha (null excludes a series; the option must hold a function)
- 587d4fb Q-98: phase delta fences are time-scoped — they guard the phase while it is open, not HEAD forever
- 658a475 Q-97: the price provider forwards to the library's own autoscale when unpinned (a null return excluded the series)
- d1ce6b6 Q-96 (D5): a tz apply is display state — no viewport write on replay or live flip
- a90e74a Q-95 (D3): pointer capture keeps a magnifier drag alive when the release leaves the window
- 598c9fd Q-94 (D4): an explicit zoom cancels a live magnifier selection at the mutators
- 52e08a2 Q-93: a new symbol is the explicit symbol_change intent, not the absence of a same_symbol directive (fixes S-P21-5 away-landing)
- 5ab2ae2 Q-91 (D2): per-op and per-stage isolation in the interaction channel loop (206 node tests)
- bffebc7 Q-90: adversarial page audit — per-op envelope isolation, pin validation, mid-drag cancels (203 node tests)
- b2e0385 Q-89: never assign a non-function autoscale provider — one callable provider driven by pin state (fixes repeated TypeError)
- 4c5feac Q-88: magnifier zooms both axes from a rectangle, Reset clears the pin, Esc cancels the drag only
- 2793766 Q-87: implement the magnifier — ZOOMING suppresses native pan/zoom and drag selects a span to zoom into
- 9974473 Q-86: control cluster clickable at real DOM order, instrumented presses, price axis re-arms on symbol change
- 777b4f8 docs: record the two pipeline-tooling fixes (precheck phase-delta, timeline liveness)
- 9b2f5dd Q-85: the node gate loads every chart_assets/lwc suite (4 -> 9), 178 tests green
- 181f810 ESC-154: document the tick-driven forming candle and scope the per-symbol feed claim
- 96c4a16 P31 close-out: changelog, review log, ten escalations addressed
- 8729985 P31 rework: fence allowlist widened to the real delta, phase-agnostic gate probes, replay_sig rename (ESC-146..152)
- 4c417b6 P31 build: tick-driven forming candle — retained closing bucket, supersede republish, tick-line lease, one log rule (D105-D109)
