# Code Review — Phase P31 (D105–D109) — phase-final pass, **FULL** [2026-12-02]

- **Baseline / build:** `563532f` (plan approved) → `4c417b6` (P31 build). Working tree clean at review time.
- **Scope:** `P31-T1`…`P31-T4`, all `done`; precheck clean (0 `fail_fast`, 0 open escalations, no unattributed tree changes; the two overlaps — `ui/ticker_session.py` T1/T2, `ui/lwc_view.py` T1/T3 — are the declared serialized edits).
- **Independent suite (`test_verification.json`):** **`fail`, exit 1, 228.7 s.** Six failures, listed in `test_verification.log`:
  `test_d27_reconnect::test_d27_3_drop_reconnect_reissues_with_rebound_reqids`,
  `test_d41_removal::test_removed_requests_are_never_issued`,
  `test_d45_removal::test_no_dead_session_tick_relay`,
  `test_d64_batch_gate::test_p30_t6_dg116_allowlist_derivation`,
  `test_d84_d88_readiness::test_p28_t2_05_dead_replay_absent_everywhere`,
  `test_p19_prefetch_depth::test_t02_pacing_exhaustion_falls_through_to_watchdog`.
- **Tier: FULL** (the suite is red; a light pass is not permitted). All six were re-run individually in this pass and their mechanisms confirmed against the shipped code and `git diff 563532f..4c417b6`.

**Verdict: no regression in the shipped code.** Five failures are legitimate re-baselines / fence hygiene (the phase's own behaviour moved and the fencing-suites' premises did not), and the sixth (`test_p19`) is a stale expectation that encoded the duplicate-row append P31 correctly removed. **Zero of the six is a case for reverting P31 code.** All six route to BUILD; one blocking TASK_MANAGER entry must first widen the phase's declared footprint, because otherwise the rework edits files no task declares.

---

## 1. Failure-by-failure

### 1.1 `test_d41_removal.py::test_removed_requests_are_never_issued` → **ESC-146** (BUILD, P31-T2, blocking) — re-baseline, fence stricter than its AC

`tests/test_d41_removal.py:385`: `assert not issued["mkt_data"] and not fake.mkt_data` → `fake.mkt_data == [2, 4]`.

- **Not a leak.** The test loads `TEST`, then `TEST2`. Each load's session acquires exactly one tick line (reqId 2, then 4); at the symbol switch `MainWindow._set_chart_data` calls `old_session.release_rt()` (`ui/main_window.py:3450-3452`) → `_rt_holders == 0` → `_sync_tick_line` → `_unsubscribe_tick` → `md.cancel_mkt_data`. One line per distinct symbol is AC-D107.1's rule; the "two" is two symbols, not two per symbol (the d107/d109 suite's `test_one_tick_line_per_symbol_across_windows_and_reloads` covers the same-symbol case).
- **The fence's premise is false by design.** `AC-D41.2` (`requirements.md:3971-3975`) forbids `reqHistoricalTicks`/`reqTickByTickData`/`reqMktDepth`/`cancelMktDepth` and `reqMktData` carrying generic `"225"` — it does **not** forbid a plain tick line. P31/D105 makes the chart the consumer (`bool(self._views) and self._rt_holders > 0`), so "a chart-only session has no market-data consumer" is the *old* D41 state.
- **Second, pre-existing weakness P31 exposes (must be fixed with the re-baseline, not deleted):** the `"225"` half is **vacuous**. `_make_window` swaps `win.md_manager.client` for the test's `_RecordingClient` (`:259-260`), so the monkeypatched `IBApiClient.reqMktData` (`:351`) never records anything; `issued["mkt_data"]` is always `[]`. And `_RecordingClient.reqMktData` (`:236-237`) discards the generic-tick argument. The re-baseline must record the generic list on the object that actually receives the send.
- **Expected:** `forbidden == []` stays; record generic ticks and assert no line requests `"225"`; assert every recorded line is a watchlist row or a registered session tick line; record cancels and assert the superseded symbol's line is cancelled.

### 1.2 `test_d45_removal.py::test_no_dead_session_tick_relay` → **ESC-147** (BUILD, P31-T2, blocking) — re-baseline to the conditional invariant

`tests/test_d45_removal.py:730-733`: `assert not hasattr(MainWindow, "_on_session_tick_price")` → `True`.

- P31 reintroduces the relay **together with** its counterpart: `MainWindow._on_session_tick_price` (`ui/main_window.py:4490-4502`, wired at `:964`) and `TickerSession.on_tick_price` (`ui/ticker_session.py:899-916`). The relay routes only via `_tick_req_to_session`; an unknown reqId (9999) is a no-op.
- The D41 defect was a relay that **outlived its counterpart** (one `AttributeError` per tick), not the name's existence. The correct fence is therefore: `hasattr(MainWindow, name) == hasattr(TickerSession, counterpart)`, per name — `_on_session_tick_size` is absent and `TickerSession.on_tick_size` is absent too, so that half still holds.
- The behavioural half did not run (the test aborts at the `hasattr`); after the re-baseline, keep it and strengthen it: emit on the session's real `tick_req_id` (forming bar moves, nothing raises) as well as on 9999 (silence).

### 1.3 `test_d84_d88_readiness.py::test_p28_t2_05_dead_replay_absent_everywhere` → **ESC-150** (BUILD, P31-T4, blocking) — fence-references hygiene

Hits: `tests/test_p31_fence.py:line 510/511/512: name replay_all`. The P31 fence binds `inspect.signature(SubscriptionManager.replay_all)` to a local named `replay_all` (`tests/test_p31_fence.py:510-512`); the P28 detector flags **any** `ast.Name` with that id (`tests/test_d84_d88_readiness.py:429-430`). This is the *legitimate* `SubscriptionManager.replay_all` (P26), not the deleted `RealtimeBarsManager.replay_all`.

- The fence should **not** switch to a string. `getattr(SubscriptionManager, "replay_all")` would also dodge the scan, but the clean fix is to stop shadowing the name: `replay_sig = inspect.signature(SubscriptionManager.replay_all)` … `replay_sig.parameters`. The pin stays falsifiable (AttributeError if the method is removed; parameter list and `include_types=None` still asserted).
- Do **not** weaken the P28 guard. Its bare-`Name` rule is over-broad for a local variable, but narrowing it is a separate hygiene pass.

### 1.4 `test_d64_batch_gate.py::test_p30_t6_dg116_allowlist_derivation` → **ESC-151** (BUILD, P31-T4, blocking) — test/gate hygiene

`tests/test_d64_batch_gate.py:265`: `assert "tests/test_d64_batch_gate.py" in allowlist`. The allowlist is the **P31 graph's** `tests/` footprint (six files); P31 did not edit the gate, so the gate is correctly absent. The assertion is a P30-specific fact ("the gate joins the delta once edited") frozen into a phase-spanning gate.

Yes, this is a bug in the gate test, not in P31: it should only require the gate's own inclusion when the gate actually changed. The preceding `allowlist == expected` plus `_scope_breaches(repo, base, allowlist) == []` already fail when the gate is edited without being declared, so the extra unconditional line is redundant and can be deleted (or made conditional on `"tests/test_d64_batch_gate.py" in expected`).

### 1.5 `test_p19_prefetch_depth.py::test_t02_pacing_exhaustion_falls_through_to_watchdog` → **ESC-149** (BUILD, P31-T1, blocking) — stale expectation that encoded a duplicate row

`assert 1536 == 1536 + 1`.

- Seed: `_hole_fixture(..., hole_days=1, older_days=3)` = 8 ETH sessions × 192 five-minute bars = **1536**; each session's last bar is `19:55` (`tests/test_p19_prefetch_depth.py:84-101`). The test pushes `_et_ts(2026, 10, 2, 19, 55)` (`:503`) — **exactly the tail's ts**.
- Pre-P31 `_append_bar` was `if is_new_candle or not series: append else: series[-1] = bar`; a fresh aggregator (`is_new=True`) **appended a second 19:55 row** → 1537. P31's ts-keyed upsert (`ui/ticker_session.py:655-679`) replaces the row in place → 1536. That is AC-D106.1's "one row at the bucket's `ts`".
- Not a real regression: the new behaviour is the phase's headline identity rule; the old assertion enshrined the duplicate. Fix by pushing a genuinely newer bucket (`20:00`) and keeping `seeded + 1`, or by asserting the in-place replace (`len == seeded`, tail ts still `19:55`, close/volume = the pushed values). **Do not restore the unconditional append.**

### 1.6 `test_d27_reconnect.py::test_d27_3_drop_reconnect_reissues_with_rebound_reqids` → **ESC-148** (BUILD, P31-T2, blocking) — re-baseline, replay is correct

`assert len(fake.mkt_data) == 2 * _surviving_mkt_lines` → `4 == 2`. Recorded ids `[5, 7, 8, 10]`:

| owner | pre-drop | post-drop |
|---|---|---|
| watchlist row | 5 | 8 |
| session tick line | 7 | 10 |

Each owner is re-issued exactly once. That is the correct replay for "one tick line per session": one live line, one re-issue. The stale premise is the comment at `:220-222` ("the only surviving market-data line is the watchlist row"), which P31/D107 reverses, and the positional unpack at `:226` that assumes exactly two entries. Expected: derive the count from both owners (`2 × (watchlist rows + live session tick lines)`), group the ids per owner, and assert the post-drop tick reqId is in `_tick_req_to_session` (the pre-drop one is not).

---

## 2. Blocking scope finding — **ESC-152** (TASK_MANAGER, P31-T4)

The phase's declared delta is **under-declared for exactly the reason you asked about**: `plan.md`'s revision notes (`:9621-9623`, RC-4) declare only the **P25 log narrowing**, but P31 also supersedes the D41/D45-era fences:

- `tests/test_d41_removal.py` — "a chart-only session opens no market-data line";
- `tests/test_d45_removal.py` — "`MainWindow` has no session tick relay";
- `tests/test_d27_reconnect.py` — "the only surviving market-data line is the watchlist row";
- plus P30-T6's phase-contingent gate assertion (`test_d64_batch_gate.py`), P31's append-identity change (`test_p19`), and P31's own fence tripping the P28 bare-name scan (`test_d84_d88_readiness.py`).

The ACs themselves are **not** superseded — `AC-D41.2`'s forbidden request set still holds, and `AC-D45.*` is untouched. What is undeclared is the *test delta*: none of the five edited paths is in any P31 task's `touches_files`, and `P31_ALLOWLIST` (`tests/test_p31_fence.py:131-147`) lists only two edits. Consequences, both mechanical:

1. a BUILD rework editing those files is a `worker_selfcheck` **footprint violation** (the precheck will bounce it as `PRE-*`);
2. `test_the_delta_scope_is_inside_the_p31_allowlist` (`tests/test_p31_fence.py:857-888`) **reddens for each edited path** unless the allowlist is widened in the same rework.

ESC-152 names the exact mapping (P31-T1 ← p19; P31-T2 ← d41/d45/d27; P31-T4 ← d64 + the allowlist). Until it is applied, the six BUILD fixes cannot land cleanly. Ordering: widen first (a superset allowlist never reddens the scope case), then T1/T2, then T4 (T4 already depends on the others).

*Judgement on a Plan escalation:* I have **not** opened one. The omission is a record-level one in `plan.md`; the machine-actionable place is the task graph, and a Plan re-draft for a revision-note line would cascade Plan → Validator → Task Manager for a wording-only change (the owner already decided that class of flag is benign, `docs/memory.md` 2026-10-23). If you want the revision record itself corrected, route it to PLAN explicitly.

---

## 3. Phase-final design duties

### 3.1 Supersede / `_closing` — **accepted; a late bar does not lose volume under the stated ordered-stream assumption**

`data/bar_aggregator.py::push` (`:242-341`) classifies `ps` three ways and implements the plan's RC-1 exactly: merge / roll / complete-the-retained-`_closing`. Checked the loss paths:

- **Late B1 bar after a tick opens B2** → `ps == _closing.period_start` → merge (high/low/close/volume, never `open`) → emits the B1 row with `is_new=False` → `TickerSession._append_bar`'s upsert lands it on B1's existing row. Volume added exactly once; a duplicate replay is stopped by `ts <= _last_pushed_ts` before any merge.
- **Watermarks are separate as specified:** `push` writes `_last_pushed_ts`/`_last_bar_span_end` only after the callback; `push_tick` writes only `_last_tick_ts` and refuses `ts < _last_bar_span_end`. A bar cannot look like a replay to a tick.
- **The one remaining loss window is the declared one:** `_closing` holds **one** bucket, and the merge branch clears it (`:292`) on the assumption that a bar for the *open* bucket proves no older bar can still arrive. Two bucket boundaries before the prior bucket's last bar, or out-of-order bar publication, would drop that volume. Both are outside the ordered 5-second-bar stream and are named in the plan as the one-slot bound (AR-P31-13); `adopt_period_base`/`drop_period_base` nulling `_closing` is the reload case, not a live stream. **No finding** — the assumption and its bound are declared where a worker reads them.

### 3.2 One-log rule — **neutral; no finding**

`LwBridge._log_append`/`_drop_series_entries`/`_slot_matches` (`ui/lwc_bridge.py:450-503`) implement S-P31-6/RC-13: a replace drops its series' earlier entries (in-place slice, so holders' views stay true), rebuilds `_live_log_index` from the survivors because slots shift, and `_slot_matches` degrades a stale slot to an append instead of corrupting an unrelated op. Neutrality rests on `apply_ops_to_bars`' `set_bars` branch starting from `{}`, which is the same reset the page performs. Covered by the declared edits (`test_d69_d70_bridge_contract.py`, `test_p11_symbol_memory.py`) and by the page case (`historical_row.test.js` shapes a/b/c). `release_resources` clears the index with the log. The 12/12 P31-T3 cases are green.

### 3.3 Tick-line lease `bool(_views) and _rt_holders > 0` — **correct; one non-blocking ordering observation**

The predicate is the derived lease the plan specifies: a headless monitor (`_views == 0`) holds nothing, and a pop-out close cannot cancel a line the main chart still holds (`release_rt` and `detach_view` both re-evaluate the same predicate). `tests/test_d107_d109_tick_line.py` covers one-per-symbol across windows/reloads, the 90/100 budget warning/refusal, single-deferral pacing, the hostile client, pop-out close/cancel-once, failed-attach isolation, headless, replay-reissue/rebind and the silent tick-error branch. No leak found in the d41 symbol-switch path (line cancelled at `release_rt`).

Observation (no escalation): `attach_view` advertises "No RT side effects" and does **not** call `_sync_tick_line`; every shipped attach is followed by an `ensure_rt_subscribed` bump (`ui/main_window.py:3528` → `:3646`; `ui/popout_window.py:376` → `:388`), which opens the line. A bare `attach_view` onto a session already carrying an RT hold would not open the line until the next sync. Not user-reachable today; worth a sentence in the lease comment if that ordering ever changes.

### 3.4 `chart_assets/lwc/chart.js` — **untouched**

`git diff --name-only 563532f..4c417b6 -- chart_assets` = `chart_assets/lwc/historical_row.test.js` only. `chart.js` (85,592 bytes) and the other shipped assets are byte-identical; the fence's `SHIPPED_PAGE_ASSETS` red is not triggered, and no shipped page asset is in the delta.

### 3.5 Node-gate gap (`all.js` lists 4, omits 5) — **acceptable to record for this phase; needs an owner outside P31 → ESC-153 (TASK_MANAGER, nice-to-have)**

P31's fence records it honestly (`tests/test_p31_fence.py:46-57`, `162-169`, `949-962`) and proves the new suite by its own-file invocation instead of pretending the directory gate ran it. It cannot be fixed inside P31: the fence's delta-scope case reddens for any `chart_assets/lwc/` path other than `historical_row.test.js` (`lwc_extra`, `:893-902`), so `all.js` was outside the phase's permitted delta. The risk is durable, not phase-local — the documented `node --test chart_assets/lwc/` is not a gate for 5 of 9 suites. Recommend a separate non-P31 task that makes the directory gate load every `*.test.js`.

### 3.6 G7 — **owner-run, unclaimed, still open**

The plan states G7 is "named, never claimed" and the fence docstring repeats it (`tests/test_p31_fence.py:59-62`); I found no test, fixture or result file that asserts a live TWS run, a visibly moving candle in a real window, or a forced reconnect resuming both lines. Nothing in this pass changes that. G7 remains an owner-run acceptance item; it is not an exit condition for the phase and no reviewer can close it.

### 3.7 Mock-endpoint containment (blocking scan) — **pass**

`git diff 563532f..4c417b6 -- ibkr data ui` grepped for `mock|fake|stub|simulat` × `endpoint|client|service|server|api|harness`: one hit, the `_subscribe_tick` docstring's "a stub or test double" (describing an optional host absence, not a fake endpoint). No production module imports a test fake. No mock endpoint was added.

### 3.8 Usage doc — **finding filed → ESC-154 (BUILD, P31-T2, nice-to-have)**

The phase changes user-visible behaviour (intra-bar forming candle; one extra budgeted market-data line per charted symbol with a visible view, counted against the 90/100-line guard) and touched no user doc (`doc_candidates`: `USAGE.txt`/`usage.md` both untouched). `usage.md:160`'s whole-app-sounding "only one IBKR market-data subscription per symbol" is misleading for a watched-and-charted symbol. Small doc bullet; no code.

### 3.9 Docstring consistency — **finding filed → ESC-155 (BUILD, P31-T1, nice-to-have)**

`ui/lwc_view.py:2655-2668`: "Only the tick's ops cross — history is never resent" now contradicts the method's own older-`ts` branch, which republishes the whole series through `_replace_row` → `set_series` once per boundary (the behaviour RC-9/S-P31-8 deliberately ships; AR-P31-15 accepts the cost). `set_series` does preserve the viewport for the same symbol (S-P11-3), so this is documentation only.

---

## 4. Quality notes on the shipped code (no action)

- `data/bar_aggregator.py::push_tick` never mutates an adopted period base's `period_start`, never clears `_state_from_base`, and never writes volume — R199/A253 hold as written.
- `_emit_forming_bar`'s six-field no-op comparison is the only rate control on the tick path; `partial` cannot differ on a tick (it changes on bar push), so the skipped emit is safe.
- `LwcChartView.update_last_bar` delegates to `update_live_bar` (`:2340-2346`), so the older-row republish is reachable from the production `bar_updated` path (not only from tests).
- `_replace_row` is a no-op when the row is absent (AR-P31-14), and `set_series` re-states the partial marker and keeps same-symbol viewport continuity — no yank, no marker left on a replaced row.
- The per-boundary full-series replace is the accepted cost of S-P31-8 (the page's `series.update` refuses an older time); it is at most once per bucket, not per tick.

---

## 5. Close-out

| id | owner | severity | finding |
|---|---|---|---|
| ESC-146 | BUILD / P31-T2 | blocking | d41 fence: tick line is the consumer; re-baseline and make the `"225"` check real |
| ESC-147 | BUILD / P31-T2 | blocking | d45 fence: relay may exist iff its session counterpart exists; keep/strengthen the behavioural half |
| ESC-148 | BUILD / P31-T2 | blocking | d27 replay: two line owners, each re-issued once |
| ESC-149 | BUILD / P31-T1 | blocking | p19: assert the ts-upsert, not the old duplicate append |
| ESC-150 | BUILD / P31-T4 | blocking | d84/d88: rename the fence's `replay_all` local |
| ESC-151 | BUILD / P31-T4 | blocking | d64 gate: drop the P30-specific self-inclusion assertion |
| ESC-152 | TASK_MANAGER | blocking | widen the P31 footprint/allowlist for the invalidated suites (prerequisite for 146–151) |
| ESC-153 | TASK_MANAGER | nice-to-have | `all.js` node-gate gap needs a non-P31 owner |
| ESC-154 | BUILD / P31-T2 | nice-to-have | usage doc: intra-bar candle + extra market-data line |
| ESC-155 | BUILD / P31-T1 | nice-to-have | `update_live_bar` docstring: "history is never resent" is false for the boundary republish |

Prior escalations: **140 entries, 140 addressed, 0 open** before this pass; nothing to close. Ten new entries, all open.

**The suite is RED and the phase is not gate-ready.** Nothing here asks for a code revert: the shipped D105–D109 behaviour is the plan's, and every failing assertion is a fence/premise the phase legitimately invalidated. But until ESC-152 is applied and ESC-146…151 land green, `REVIEW_COMPLETE` below certifies only that the phase has been *reviewed* — the orchestrator must pause on these open blocking escalations and must not advance.

Status: REVIEW_COMPLETE

---

# P31 rework verification pass — `8729985` [2026-12-02]

- **Basis:** `docs/code_review/test_verification.json` — **pass, exit 0, 229.82 s**, `truncated_log: false`; the log contains **zero** `FAILED`/`ERROR` lines and reaches 100%. I re-ran the six formerly-red nodes plus the whole P31 fence and the new docstring case (**33 tests**) — all green.
- **Commit contents:** `tests/*` (the six re-baselines + one new docstring case), `ui/lwc_view.py` (**docstring only**), `docs/tasks/*`, `docs/code_review/*`. No production behaviour changed since `4c417b6`: `git diff --name-only 4c417b6..8729985 -- ibkr data ui services config chart_assets` = `ui/lwc_view.py` (docstring block). `chart_assets/lwc/chart.js` SHA-256 is identical in both commits (`3b50f72…`).
- **Mock-endpoint scan on the rework diff:** zero `mock|fake|stub|simulat` hits in the production paths.

## 1. Per-finding close-out (all ten verified first-hand)

| id | verdict | what I verified (and how it can still fail) |
|---|---|---|
| ESC-146 | **addressed** | `_RecordingClient.reqMktData` now keeps `(reqId, args, kwargs)` and `cancelMktData` records; the `"225"` check reads `fake.mkt_data` — the fake `md_manager.client` actually calls. **Mutation:** forcing `generic_ticks="225"` in `MarketDataManager.req_mkt_data` turned the test RED (`… ['225', '225']`), so the check is no longer vacuous. Attribution: 2 recorded ids == `{tick_test, tick_test2}`, both registered in `_tick_req_to_session`; `cancelled_mkt.count(tick_test) == 1`; pre-drop id gone from the map. Temp-DB probe: tick 2 → switch cancels [2] → tick 4, map [4]. |
| ESC-147 | **addressed** | Parity assertion for both (price, size) pairs, plus the 9999 behavioural half. **Mutations both directions RED:** adding `TickerSession.on_tick_size` (window side missing) and deleting `TickerSession.on_tick_price` (window side present) each fail with the pair message. The routed-path guarantee lives in `test_d107_d109_tick_line.py:231-236` (real tick id moves the forming close; non-LAST ignored), so the "strengthen it" suggestion is covered without a second home. |
| ESC-148 | **addressed** | Identity-pinned: pre `{5,7}`, post `{8,10}`, `len == 4`, post ∩ pre empty, one fresh id per owner, watchlist rebound, tick routing transferred. **A double-issue (5), a missing re-issue (3), or an id reuse all still go RED.** |
| ESC-149 | **addressed** | Same-19:55 push keeps 1536 rows and replaces the tail (ts 19:55, close 101.25, vol 500.0); 20:00 appends one (1537). A tail-append regression reddens at the first assert. Recorded as P31-T1-12. |
| ESC-150 | **addressed** | `replay_sig` rename; the P28 scan over the fence source returns `[]`, while a real `mgr.replay_all()` still returns a hit (guard intact). The pin is still an `Attribute` node — deleting `SubscriptionManager.replay_all` makes `inspect.signature` raise **AttributeError** (probe), and the parameter/default pins are unchanged. |
| ESC-151 | **addressed** | Self-inclusion and the P30-era d101 probe replaced with phase-derived probes. **Real breach still named:** `_breaches_from_names([gate], frozenset()) == [gate]` and `tests/test_toolbar_d20.py` still fails against the live allowlist. The positive probe now takes the phase's own first declared path. |
| ESC-152 | **addressed** | Graph now declares all five suites (T1←p19; T2←d41/d45/d27; T4←d64), read from `task-graph.json`; `P31_ALLOWLIST` names the same five; the new `test_every_graph_declared_tests_path_is_in_the_allowlist` pins the invariant. **Mutation:** dropping `tests/test_d27_reconnect.py` from the allowlist RED with `P31_ALLOWLIST is missing graph-declared tests/ paths: [...]`. The delta-scope case is green against this diff. |
| ESC-153 | **addressed by record** | `task_manager_notes_P31.md:195-208` records the decision and hands it to a chart_assets-owning phase; the fence still names the five omitted suites and the standalone invocation; `all.js` unchanged (correctly not fixed inside P31). *Record nit:* the note says "four suites while six exist" — nine `*.test.js` files exist (four loaded, five omitted); the fence's own note is accurate. |
| ESC-154 | **addressed by transfer — NOT fixed in the tree** | `usage.md`/`USAGE.txt` are unchanged. `task_manager_notes_P31.md:210-226` records the gap and routes it to **Plan** with the two exact edits (Plan owns the files; `pending_doc_sync.md` is denied to build workers), correcting my BUILD routing. No code/test depends on it; the doc gap stays real until Plan folds it. |
| ESC-155 | **addressed** | `update_live_bar`'s docstring now names the completed-row republish (`set_bars` + `set_volume` per boundary per view) and has no "never resent" claim; pinned by the new `test_j_update_live_bar_docstring_names_the_republish`. |

## 2. Phase-final duties re-check

The rework changed no production code, so the judgments stand, and I re-confirmed the code paths are untouched since `4c417b6`:

- **`_closing`/supersede** (`data/bar_aggregator.py`): unchanged. No volume loss under the ordered 5-second-bar stream; the one-slot / out-of-order window remains the declared AR-P31-13 bound.
- **One-log rule** (`ui/lwc_bridge.py`): unchanged; replace drops in place, index rebuilt from survivors, `_slot_matches` guards a shifted slot.
- **Lease predicate** (`ui/ticker_session.py`): unchanged; `bool(_views) and _rt_holders > 0`, covered by the ten-case d107/d109 suite.
- **`chart_assets/lwc/chart.js`:** byte-identical across `4c417b6` and `8729985` (SHA-256 match), and no other shipped page asset changed.
- **G7:** still owner-run and unclaimed — no test or record asserts a live TWS run; the fence's no-claim statement is unchanged.
- **Mock endpoints:** scan clean (see above).

## 3. Close-out

`escalations.json`: **150 entries, 150 addressed, zero open.** ESC-146…155 were flipped only after the checks above; none was closed on the worker's say-so. Two are *addressed by record/transfer*, not by a code change, and must not be lost:

- **ESC-153** — relay to Plan / the next chart_assets-owning phase (fix `all.js` to load every `*.test.js`).
- **ESC-154** — relay to Plan's next drafting pass (usage bullet + line 160 scoping).

Neither blocks P31: both are `nice-to-have`, outside the phase's permitted delta, and covered by explicit owner records. With the full suite green and every blocking finding closed on evidence, **P31 is gate-ready to close.** G7 remains an owner-run acceptance item and is untouched by this verdict.

Status: REVIEW_COMPLETE
