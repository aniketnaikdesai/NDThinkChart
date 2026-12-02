# Plan review — Phase P31 (tick-driven forming candle, D105–D109) — retry 3 of 3

- **Pass type:** `retry_3_of_3` — final targeted re-validation of RC-13/RC-14, then activation.
- **Phase gate:** **OPEN** — P30 `REVIEW_COMPLETE` over a terminal build log; no P31 provisional review.
- **Lint:** `plan_lint.py --phase P31` → **PASS, 0 failures, 0 warnings** (re-run after the activation
  edits below, so the activated section is the linted text).
- **Section stamps:** not written — `pipeline_state.py hash-section` still rejects this repo's
  `## Phase P<n> — <title>` headings (its `PHASE_HDR_RE` requires an exact heading; a `--phase P30`
  control fails identically). Header-with-no-stamps falls back to the mtime rule.

## Review Status

**Status: APPROVED** — RC-13's one-rule log is independently replay-neutral, bounded across 200 boundary
cycles, and its index rebuild cannot corrupt a surviving op; RC-14's red now observes the fake LWC series,
not the snapshot; the five-suite count and the footprint are coherent; nothing accepted earlier was
disturbed. `docs/plan.md` § P31 is activated to `Status: READY_FOR_TASK_MANAGER`.

## RC-13 — verified independently

- **The rule.** `send_ops` logs through `_log_append`: a replace drops the series' earlier entries and
  appends; a live key rewrites its `(series, ts)` slot; `_drop_series_entries` mutates `_op_log[:]`
  in place and rebuilds `_live_log_index` from the survivors; `_slot_matches` gates the rewrite.
- **(a) neutrality.** I implemented the stated rule and diffed it against `apply_ops_to_bars` (candles)
  plus a volume fold over **4,000 randomized sequences** interleaving two series, replaces, live ops
  before/after, clears and directives: **0 divergences**. The hand-built interleaved case
  (`update candles`, `update volume`, `set_partial`, `set_bars`, post-replace candle update, `set_volume`,
  another update, a second directive, `clear`, post-clear update) folds identically for candles and
  volume: a replace resets its own series in both reconstructions, the other series' entries are not
  touched, and a directive is series-less and order-preserved.
- **(b) the N-boundary test is falsifiable.** A 200-cycle run (300-row `set_bars` + `set_volume` + live ops
  before each) leaves `len(replay_log()) == 2` after cycle 20 **and** after cycle 200, and
  `apply_ops_to_bars(log) == apply_ops_to_bars(sent)` for both folds. A log that never drops grows by
  ~2–4 entries per cycle, so the length identity would fail; a log that over-drops fails the fold
  equality. The case also re-checks that a live op after the 200th replace appends and a second same-key
  op rewrites (log grows by one).
- **(c) the index guard.** After every drop the map is rebuilt from the survivors; an external clear
  (`release_resources` shape) leaves the index out of range, and `_slot_matches` degrades to an append
  (my run: no exception, one append). A shifted index can only point at a surviving live op, and the
  `(kind, series, ts)` guard refuses any non-matching slot; a matching same-key survivor would require a
  duplicate key, which the one-entry-per-run rule forbids. No corruption path.
- **(d) the two edited suites are observation-window changes.** `test_ac2`'s log-fidelity assertions are
  re-pointed to the narrowed rule **and** keep `apply_ops_to_bars(log) == apply_ops_to_bars(arrival)`;
  its `flush` assertions and every other case are untouched. `test_p11_symbol_memory.py`'s fresh-frame
  case changes only how it reads the log (append-slice → tail from the last `set_bars`); the asserted
  behaviour (one fresh frame, after the rows, not the remembered range) is identical. Both are declared
  in P31-03's Files/exit, P31-04's allowlist and AP-P31-9 — not silent re-baselines.

## RC-14 — verified

`chart.js::upsertRow` writes `setSnapshot("candles", next)` before `target.update(row)` throws
(`chart.js:1803-1818`), so a snapshot assertion could never be red. The node case (a) now applies the
rejected `[update_bar(12:01), update_bar(12:00), update_bar(volume, 12:00)]` and asserts the **fake LWC
series state** — the candle series still holds the pre-bar close for `12:00`, the volume series is
untouched — and records the throw; **not** `lwSnapshot()`. Shape (b) applies the chosen
`set_bars`/`set_volume` envelope and asserts the corrected series state (with the `lwSnapshot` fold
agreeing), the unchanged `12:01` forming row, the marker still on `12:01`, and no `update` call. The
reasoning sits in the Non-Functional Approach's "How it is proved at the page, not just in Python"
paragraph (`architecture.md`), so a worker reads why the red observes the series.

**Minor — fixed:** the not-frozen list says **five** new suites (four `tests/` modules and the node test);
P31-04 says the same.

## Activation edits (editorial only — no decision changed)

1. `docs/plan.md` § P31: `Status: READY_FOR_VALIDATION` → **`Status: READY_FOR_TASK_MANAGER`** (the
   activation flip).
2. P31-03's exit `git diff` allowlist now includes `tests/test_p11_symbol_memory.py` — the file is already
   in P31-03's Files, AP-P31-9 and P31-04's allowlist; the exit list was the stale copy.
3. Node case (b)'s observation is aligned with its own revision note/architecture wording: the fake LWC
   **series state** is asserted (the `lwSnapshot` fold agrees), not the snapshot alone.
4. The N-boundary case's index sentence now says a live op after the 200th replace **appends**, and a
   second same-key op rewrites (the formerly ambiguous "rewrites" for a single op).

## Footprint — coherent

- **P31-01 → P31-03** both edit `ui/lwc_view.py`, but sequentially (P31-02 runs parallel with P31-03 on
  `ui/ticker_session.py` + `ui/main_window.py` vs `ui/lwc_bridge.py`); each wave re-reads the file.
- `tests/test_p11_symbol_memory.py` is in P31-03's Files and exit and in P31-04's allowlist.
- `chart_assets/lwc/chart.js` is **out of scope**: the completed row rides the shipped
  `set_bars`/`set_volume` path (`applyRows` → `setData`); P31-04's scope record red-flags any change to a
  shipped `chart_assets/lwc/` file (`chart.js`, `envelope.js`, `primitives.js`, the vendored bundle), and
  the only new node file is the test that drives it.
- No new production module, no order path; the new node test is P31-03's and is in P31-04's allowlist.

## Nothing accepted earlier was disturbed

- **RC-2…RC-7** — the run-bounded compaction, the verbatim `set_series`, the P25 supersession marker, the
  two-producer isolation statement, the AST fence, and the never-raising `_subscribe_tick` are unchanged.
- **FI-P31-1** (receipt clock + `trade_ts` seam) and **FI-P31-2** (a freed line = the next load/attach)
  unchanged and accepted.
- **No session tick timer** — the bridge remains the only rate control; the 100-tick page-op bound is
  unaffected by the replace path.
- **Independent watermarks** — `push_tick` writes only `_last_tick_ts`; `push` writes `_last_pushed_ts` and
  `_last_bar_span_end`; no tick touches either.
- **Line/lease predicate** — one `_tick_req_id` per session, counted, acquire-after-bar, headless excluded
  by `views`, pop-out close cannot release the main line.
- **G7** — owner-run, claimed by no AC, wave, exit or record.
- **`[revises P25]`** — the only moved contract, with the S-P25-5 supersession marker present.

## Validation Method (post-retry status)

| Step | Result |
|---|---|
| 1. Requirements coverage | **PASS** — D105–D109, AC-D105.1–AC-D109.3, Journeys 86–91, F1–F4, A251–A257, R192–R199, DG137–DG140 and G7 map to an architecture decision and a wave. |
| 2. Architecture completeness | **PASS** — stack, components, data model, integrations, frozen interfaces, non-functional approach and risks all present with rationale. |
| 3. Architecture consistency | **PASS** — S-P31-8 (the completed-row replace) is consistent with S-P31-6 (the one-rule log), S-P31-1 (the closing bucket) and AR-P31-15; the RC-13 compaction closes the log-growth contradiction. |
| 4. Plan quality | **PASS** — four coarse waves (`01` M, `02` M, `03` M, `04` S), dependency shape `01 → (02 ∥ 03) → 04`, no task graph or per-task test list. |
| 5. Task Manager readiness | **PASS** — every wave has a file allowlist, a falsifiable suite and an exit; no architectural decision is left to the build. |
| 6. Scope integrity | **PASS** — no product scope added; the one moved contract is declared and marked. |
| 7. Existing-repo compliance | **PASS** — substantive Codebase Summary, existing stack first, labels present, additive-only. |
| 8. Frozen interfaces | **PASS** — all entries `[existing]` and verbatim (`set_series(self, mode: str, rows: list) -> None:`); changed bodies under "not frozen"; `update_live_bar`'s older-`ts` branch correctly listed there. |
| 9. Codebase map | **PASS** — modules resolve, P31 labels current, `open_from_tick`/`_closing`, "third `tick_price` consumer", five suites. |
| 10. Pending doc sync | **PASS** — `docs/pending_doc_sync.md` absent. |

## Final Decision

**Status: APPROVED.** `docs/plan.md` § P31 = `Status: READY_FOR_TASK_MANAGER`; `docs/architecture.md` § P31
is the validated record. Task Manager may proceed. No item is left for a further Plan round — the remaining
edits were activation/editorial consistency, not design changes.
