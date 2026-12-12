# Code Review — Phase P33 (D111–D132, 22 defects, six waves)

**Pass:** phase-final full pass (all 19 tasks in scope — no earlier P33 marker exists; `precheck.review_marker` points at `review_log_P32.md`). **Tier: FULL** — every scoped task is size M or L, 11 files are shared across tasks, and a phase-final pass is always full.

**Inputs consumed:** `precheck.json` (0 fail_fast, 0 escalation entries, 19/19 coherent, no unattributed changes), `test_verification.json` (independent suite `pass`, exit 0, 249.28 s, node + `pytest -m 'not webengine'`), `build_log.md` waves 507–529, all 19 `docs/build/results/_archive/wave52x_P33-*.json`, `task-graph.json` P33 slice, Phase P33 in `requirements.md` / `plan.md` / `architecture.md`.

**Result summary:** the phase is substantively well built. Two findings: one blocking (an acceptance criterion fails on its own named fixture, and its test fabricates the axis that hides it), one nice-to-have (a dead gesture-key entry). Three recorded concerns were adjudicated: one is a real code bug (D129 renderer half), one is accurate-as-recorded (D128.1), one is fully resolved (D124's second defect).

---

## 1. T19's re-expressions are falsifiable (mutation-tested first-hand)

### 1.1 The amendable-region helper

`tests/d1_span.py` replaces `outside_d1_removals` with `amendable_line_numbers` / `outside_amendable_removals`: the admitted region is HEAD's `### D1` block **plus every `## Phase P<n>` section with n >= `AMENDABLE_PHASE_FLOOR` (32)** — a constant, never a phase list (`_PHASE_HEADING = ^Phase P(\d+)\b` over `heading_blocks`).

Mutations run in a scratch rsync of the live tree (`/private/var/folders/.../opencode/p33review`, `.git`/`.venv` symlinked so `git show HEAD` and the real venv both work; nothing in this repo was modified, and the scratch tree was restored between mutations from the live file):

| # | mutation | gate outcome | required |
|---|---|---|---|
| A | reword a D41 line (`the D36/D37 feature code` → `codes`, requirements.md:3865) | **RED** — `test_d64_batch_gate::test_p22_t5_ac1_history_intact`, `test_d60_follow_offset::test_p21_t3_ac2_history_intact`, `test_p20_proxy_guard::test_p20_t3_ac2_history_intact`, each naming `old line 3863` | must fail ✔ |
| B | delete one D2 line (`- **Area:** Chart panel → price-axis lane…`, requirements.md:1472) | **RED** — same three gates, naming `old line 1470` | must fail ✔ |
| C1 | delete a P33 glossary line (`Designated baseline timeframe…`) | **GREEN** (37 passed) | must be admitted ✔ |
| C2 | delete the P32 section header line (`**P32 — Overnight session band…**`) | **GREEN** | must be admitted ✔ |
| D | synthetic `## Phase P99` appended to HEAD text + a `-U0` removal of its body line | `outside_amendable_removals(head, diff, rel) == []` — **admitted with no code change** | must be admitted ✔ |
| D′ | removal of the `## Phase P31` heading line (control, floor respect) | **reported** (1 entry) — P1–P31 records stay protected | must fail ✔ |

Also measured: the D1 block (lines 1423–1470 of HEAD) is fully inside `allowed`, and the amendable set is 755 of 8,598 lines — the relaxation is scoped to the D1 block plus phase-record sections, not the file.

**Is the widening a relaxation beyond authority?** No. P32's record is the first written under the "a later phase may amend in place" rule and P33 must amend P32's `D110.3` for D129; P1–P31 remain protected. The pre-P33 record is *not* left unpoliced by the widening: `tests/test_p33_fence.py::test_d1_to_d110_are_unchanged_except_the_named_d129_amendment` still diffs the whole D1→D110 region against baseline `2762d0b` with a `difflib` opcode walk, admits only the three named amendment anchors (each of which must self-name `P33/D129`), and is **not** phase-scoped (no skip). Verified by reading the fence; it is not weakened by T19.

### 1.2 The P32 allowlist guard

`test_the_p32_allowlist_covers_the_graph_declared_paths` now runs its permanent pins first (`tests/test_d64_batch_gate.py` ∈ allowlist, `SHIPPED_LWC_ASSETS == {"chart_assets/lwc/overlays.js"}`, `P32_ALLOWLIST.isdisjoint(P33_ONLY_PATHS)`) and only then skips the live comparison:

- **Phase-scoped:** `_skip_if_delta_closed` skips unless `_meta()["phase"] == "P32"`, and skips again when `phase_is_closed("P32")`. Under this tree (phase `P33`) the run reports three skips, each naming `'P33'` (`-rs` output), and `test_the_live_graph_case_skips_naming_its_phase_when_not_p32` passes.
- **Still names a disallowed path:** `test_the_allowlist_decision_is_live_on_a_synthetic_p32_graph` asserts `_graph_declared_breaches(synthetic) == ["tests/test_p33_new.py"]` (a `docs/` path and an allowlisted path in the same fixture are not named) and `== []` once every path is allowlisted.
- **Not vacuous:** gutting `_graph_declared_breaches` to `return []` in the scratch copy reddens exactly that case with `assert [] == ['tests/test_p33_new.py']`.

Verdict: the re-expression is a *phase scope*, not a weakened assertion — the mechanism stays live through the synthetic fixture and the constants stay pinned.

---

## 2. The three adjudications

### 2.1 AC-D129.2 — the renderer half fails on its own fixture → **ESC-158, BUILD, blocking**

**The result file's claim is accurate as a description and wrong as an acceptable outcome.** `session_regions` computes `n = len(xs)` (plotted bar count) and clamps every band with `end = min(end, n - 0.5)` (ui/lwc_view.py:1354-1361), the comment calling `n - 0.5` "the newest bar's own right edge". That is true only when `indices[-1] == n - 1`.

**The app can produce a sparse plotted axis — measured, not assumed.** `logical_indices_from_display` steps by `round(Δdisplay_x / period)`, so any *within-session* hole (the whitespace path the renderer documents for AC-D21.4.4, `hole_spans`) makes `indices[-1] > n - 1`, while `series_times` emits the same number of `None`-valued placeholder rows, so the page's logical index of the last bar is `indices[-1]`. Three measurements on the live tree:

1. **The AC's own fixture** — bars at `16:00` and `20:00`, `5 mins`, ext hours: `xs = [1796763600, 1796778000]`, `indices = [0, 48]`, `n = 2`. `session_regions` returns **only** `post 0.0 → 1.5`. **No overnight band at all**, and the post band stops at logical 1.5 instead of the `20:00` bar at 48. AC-D129.2's first Given ("an overnight band covers the 20:00 bar's span") is unmet, and the retained band is mis-shaded.
2. **A realistic load** — RTH 09:30–16:00 5-min plus 16:00–20:40 extended, with one one-hour lunch hole: 123 plotted bars, `indices[-1] = 134`. Result: `post 78.0 → 122.5` (should end at 126) and the **overnight band `126.0 → 135.0` silently dropped** — exactly the D129 defect the phase was ordered to fix, on an ordinary load with a data hole.
3. **The patch** — `end = min(end, (indices[-1] if indices else n - 1) + 0.5)`: the 2-bar fixture yields `post 0→48` and `overnight 48→48.5`; the realistic load yields `post 78→126`, `overnight 126→134.5`. The phase's own D129 cases stay green under the patch, which proves they cannot tell the broken bound from the fixed one.

**Why the test did not catch it:** `test_d129_one_bar_session_shades_its_own_span` (tests/test_p33_page.py:488-525) calls `LV.session_regions(bars, axis, …)` with `bars` = the two-bar load but `axis = _span(16:00, 20:00)` — a **49-bar synthetic contiguous series** that the widget can never pass for this load (`LwcChartView` passes `self._bars, self._plotted`). The test asserts a world the app cannot produce. This is a test constructed to pass, not a weakened expectation, but the effect on coverage is the same.

**Resolution: BUILD, not a criterion rewording.** A rewording would enshrine a defect the owner explicitly ordered fixed (D129) and would have to declare a sparse axis unsupported — while the renderer deliberately supports it. The fix is one expression plus the D129 cases rewritten against the load's real axis. Note AC-D129.3's parenthetical `(n - 0.5)` carries the same compact-axis shorthand; its intent ("nothing past the newest bar's edge") is preserved by the logical-index form, and its existing assertion (`to <= len(bars) - 0.5` on a contiguous load) still holds under the patch.

The T9 pack prose ("a session holding only the newest bar is shaded to that bar's right edge and the amended band is not silently dropped by the renderer") is **false today** — recorded here as part of the same finding rather than as a separate TASK_MANAGER entry: the BUILD fix makes it true, and editing a frozen pack file would buy no test-visible gain.

### 2.2 AC-D128.1 — "every settle path unregisters" → **accepted as recorded; claim verified**

The worker's statement is accurate (no suite in its command drives the wave watchdog or the AC-D16.4 shortfall, and the P17/P26 suite names in the pack do not exist). But the *behaviour* is not incomplete — I verified every settle path by reading and then by driving the paths the suite misses, using the repo's own P33 fixtures (`_new_session`, `plan_requests`, `MissingSpan`, `MainWindow._on_session_history_wave_timeout` / `_finalize_stranded_history_wave`), with `DB_PATH` pointing at a temp file:

| settle path | unregister site | probe result |
|---|---|---|
| prime END | `on_historical_data_end` :1982 | covered by P33-T6-04 (green) |
| prime error (incl. 200) | `on_historical_error` :1992 | covered |
| prime timeout / supersede / teardown / transport drop | `_retire_prime_request` :575-599 (one home) | covered by P33-T6-05 |
| wave END | `on_historical_data_end` :1993 | covered by P33-T6-04 |
| silence retry (cancel+reissue) | `_retry_silent_chunk` :1617 | in code |
| supersede / teardown / disconnect | `_cancel_history_requests` :1418-1437 (per reqId) | in code |
| **wave watchdog** | `_on_session_history_wave_timeout` → `_finalize_stranded_history_wave` → `_cancel_history_requests` | **probe: map 1 → 0, `_history_req_ids == set()`** |
| **error-162 retry then terminal shortfall** | :2025 (retry) and :2096 (shortfall) | **probe: map 1 → 0 → (reissue 1) → 0; `map == baseline`** |

So `len(_req_to_session)` returns to baseline on every settle path named by AC-D128.1's parenthetical. **Resolution: acceptance as recorded, no escalation.** The uncovered paths are a coverage note, not a criterion failure, and the criterion's own Given ("three completed waves and two prime timeouts") is exactly what P33-T6-04 drives.

### 2.3 D124's second defect — provider shape and margin neutralisation → **verified, no finding**

- **The current shape is the library's.** `priceAutoscaleProvider` now returns `{priceRange: {minValue: lo, maxValue: hi}}` (chart.js:1303-1310). The vendored bundle (`chart_assets/lwc/lightweight-charts.standalone.production.js`, v5.2.1) returns its price-range object as `{minValue, maxValue}`, and the module's own volume provider already used that shape (`volumeScaleRange`, chart.js:551/561). The old `{min, max}` was silently an undefined range — the T12 claim is correct.
- **The one-tick bound is untouched.** `tests/test_p33_page.py:350-360` still asserts `abs(probe["rendered"]["max"] - pin["max"]) <= tick` and the same for `min`, with `tick == priceFormat.minMove == 0.01` pinned one line above; `test_d124_bollinger_study_cannot_widen_the_pinned_range` adds `<= tick` on both edges before/after a study publish. Nothing was relaxed; the node suite (`controls.test.js`) was updated from `{min,max}` to `{minValue,maxValue}` mechanically with all comparators intact (49/49 pass).
- **No fall back to `lwPricePinProbe`.** D124 evidence comes from the new `window.lwPriceProbe()` (pin + provider return + `autoScale` + `scaleMargins` + `paneHeight` + rendered span from `coordinateToPrice(paneHeight)/coordinateToPrice(0)`). `lwPricePinProbe` survives only as (a) the provider-by-construction setter used as *setup* in one D114 case and (b) a node-level helper; it is not cited as pin-landing evidence anywhere.
- **Margin neutralisation is correct and copy-safe.** `pinnedMargins` is a plain `{top,bottom}` copy taken only on the unpinned→pinned transition (`pinnedMargins === null`), `{top:0,bottom:0}` applied with `autoScale: true` and the provider reinstalled on all three price series; `clearPricePin` restores the pair and re-arms. The second-pin-no-overwrite case is asserted in both the node fake (`options()` returns the *live* margins object, so saving the reference would fail) and the real page.

**Note (not a finding):** the rendered-span cases carry `@pytest.mark.webengine` and therefore did not run in the independent suite (`-m 'not webengine'`, a known environment limit). Their assertions are present and correct; they remain owner-gate/CI-lane evidence, not something this pass can execute.

---

## 3. Spot-checks on the highest-risk non-UI edits

### 3.1 T8 — RT-hold latch and refcount (D112/D116/D117)

- **The latch is set only where `ensure_rt_subscribed()` returned** (`_attach_live_feed`, after the PacingExceeded deferral), cleared only on release, on primary teardown, and on `closeEvent`; the three no-hold exits return before it. `_rt_hold_acquired` is consulted at the switch-away release, so a deferred attach cannot release a pop-out's line.
- **Increment, never assign:** both branches of `ensure_rt_subscribed` now do `self._rt_holders += 1`; the terminal-state branch unsubscribes/re-subscribes *before* the bump, so a PacingExceeded from the recovery leaves the count with the existing holder (the D112 trigger-B shape).
- **Tenure semantics:** the window-level gate (`if self._rt_hold_acquired`) talks only to `_primary_session` (or none); a non-primary session takes the ordinary path and keeps its own holder accounting. `_recover_rt_in_place` reuses the tenure's hold (no bump), which is what AC-D117.1 needs.
- 13/13 in `tests/test_p33_rt_holds.py` pass; the tests drive a real `MainWindow` with a fake rt manager and assert counts, reqId identity and subscribed/unsubscribed lists (not shape-only assertions). No finding.

### 3.2 T3 — `volume_baseline` purge (D115.4)

- **One-shot, marker-guarded, transactional:** `_migrate_schema` reads `app_meta['volume_baseline_purge_v1']` first; only when absent does it `SELECT COUNT(*)` + `DELETE` + `INSERT` the key inside one `with self.conn:` block, then log once with count + reason. A second open logs nothing (measured by the phase's own P33-T3-01).
- **Nothing recomputed:** no insert after the delete; the table rebuilds only through `record()` / `prime_from_bars()` — P33-T3-02 writes a real row, opens a third time and asserts it survives.
- **Outside the bar path, provably:** `DELETE FROM volume_baseline` occurs exactly once in `data/db.py`, `_VOLUME_BASELINE_PURGE_KEY` exactly once, and the test scans `services/ ui/ data/ ibkr/ config/` for any `_migrate_schema()` caller outside `data/db.py` and requires none. `_migrate_schema` is reached only from `DB.__init__`. No finding.

---

## 4. Carried-in gates (full pass)

- **B.6 mock/fake/stub/simulat containment — clean (blocking gate, run regardless of tier).** All 21 changed production paths (`chart_assets/lwc/{chart,studies}.js`, `config/{instance_lock,paths}.py`, `data/{alarm_store,bar_aggregator,db,drawing_store}.py`, `ibkr/{pacing,subscription_manager}.py`, `main.py`, `services/{alarm_monitor,backfill_service,session_service,volume_baseline}.py`, `ui/{lwc_bridge,lwc_view,main_window,ticker_session,watchlist_panel}.py`) scanned: zero `mock|fake|stub|simulat` hits in the diffs, and zero hits for the crossed endpoint/client/service/server/api/harness terms. No production module imports a test fake; the fakes live in `tests/` only.
- **Docs gate — not engaged, stated explicitly.** `precheck.doc_candidates` = `USAGE.txt`, `usage.md`, `docs/`, `tests/test_p25_usage_doc.py` (+ a stale `.pyc`); none touched. I identified the project's user docs as `usage.md` (307 lines, authoritative) and `USAGE.txt` (68 lines, a pointer). The phase adds no surface (`Non-Goals`: "No new UI surface") and its one user-visible behaviour change of note — the magnifier's price pin now actually lands — is what `usage.md:150-151` already promises ("Reset also clears any pinned price range and restores autoscale"; the magnifier zooms "on both axes"). Startup-failure dialogs (D125/D127) and the alarm-drag refusal (D131) are error paths, not documented workflows. `tests/test_p25_usage_doc.py` is a test of the doc, not a doc. No doc finding.

  *Residual, not re-opened:* ESC-154's P31 tick-line/`usage.md:160` gap is still real and still relayed to Plan via `task_manager_notes_P31.md`; it is a P31 record, not P33 work, and `usage.md` is Plan-owned.
- **Pack-prose spot-check.** Sampled P33-T1 (first task) and P33-T9 (guarantee-word pack). T1: description/ACs/tests agree, every stated guarantee names its case (P33-T1-01…07), no prose contradicts an AC. T9: the description states a guarantee the phase's own case cannot enforce — that finding is §2.1/ESC-158, recorded once, not duplicated. Other packs were not re-audited (spot-check, not a full prose audit).

---

## 5. Findings

### 5.1 ESC-158 — D129's renderer clamp uses the plotted-bar count as a logical index (BUILD, blocking)

- **Category:** bug · **root cause:** `code_bug` (implementation does not satisfy AC-D129.2; the test fabricates the axis that would hide it).
- **Evidence and reproduction:** §2.1 above (three measurements + the patch result).
- **Location:** `ui/lwc_view.py:1354-1361` (`end = min(end, n - 0.5)`, `n = len(xs)`), comment and docstring at :1308-1320; `tests/test_p33_page.py:488-525` (`test_d129_one_bar_session_shades_its_own_span` passes a 49-bar `axis` for a two-bar load).
- **Expected:** the clamp is the newest bar's right edge in logical-index space (`indices[-1] + 0.5`), and the D129 cases drive the load's real axis (`session_regions(bars, bars, …)`) so the AC's own fixture is what is asserted.

### 5.2 ESC-159 — `_GESTURE_INTERACTION_OPS` names an op kind that is never published (BUILD, nice-to-have)

- **Category:** consistency · **root cause:** `code_bug` (dead declaration) · `ui/lwc_bridge.py:133-139`.
- The set lists `"drag"`, but no channel publishes an op named `drag` — the drag op is `drag_drawing` (ui/lwc_view.py:3539), which lands on the `drawings` channel and is retained per drawing id. **No behavioural damage was found** (the page's `replaceGeometry` applies absolute geometry, so replaying a `drag_drawing` after `set_drawings` is idempotent and a stale drag op is a no-op when its item does not exist yet), but the declaration advertises a gesture rule that nothing exercises, and a future author reading D122.3 would expect a drag never to replay. Rename the entry to what is published, or drop it and say `drag_drawing` is bounded per id.

---

## 6. Escalations and marker

`escalations.json`: 152 entries in, all `addressed`, 0 open — nothing to close out (no `PRE-*` entries; `precheck.escalation_updates` empty). Two new entries this pass: **ESC-158** (BUILD, blocking) and **ESC-159** (BUILD, nice-to-have) → 154 total, 152 addressed, 2 open.

No task was re-reviewed that an earlier marker already covered (there was no P33 marker). No test was weakened, deleted or suggested for removal; no production file was edited by this pass. The scratch tree under `/private/var/folders/.../opencode/p33review` is throwaway; this repository was only read, except for the two files this agent owns.


---

# Pass 2 — P33 rework round 1 (2026-12-12) — **full pass, phase-final**

- **Tier: full pass** (phase-final is always full). Scope per `precheck.json`: **P33-T9** and **P33-T11** only — their archived results (`wave531_P33-T9.json` mtime 1797064805, `wave532_P33-T11.json` mtime 1797064877) are newer than this log's previous marker; every other P33 task was reviewed in pass 1 and is untouched since.
- **Precheck:** 2 tasks scoped, `fail_fast: []`, `escalation_entries: []`, `overlaps: []`, footprints verified (`files_verified` = each result's `files_changed`), 0 unattributed changes inside the two tasks' file sets.
- **Independent suite:** `test_verification.json` = **pass**, exit 0, 245.43 s (`node --test chart_assets/lwc/` + `pytest -q -m 'not webengine'`). I did not re-run the whole suite; I re-ran both tasks' own commands (below).

## 1. ESC-158 (P33-T9) — **fix holds; flipped to addressed**

The D129 renderer clamp is now the newest bar's right edge in **logical-index** space: `end = min(end, (indices[-1] if indices else n - 1) + 0.5)` (`ui/lwc_view.py:1367`), with the docstring (`:1308-1322`) and the in-body comment (`:1352-1366`) both stating the identity and why the bar-count form is correct only on a compact axis. I re-verified with my own probe rather than reading the worker's tests first:

| fixture (`session_regions(bars, bars, …)`, ext hours, 5 mins) | pass-1 measurement (pre-fix) | my probe now |
|---|---|---|
| AC-D129.2's own fixture: 16:00 + 20:00 (`indices == [0, 48]`) | post only, `0.0 -> 1.5`, **no overnight** | post `0.0 -> 48.0`, overnight `48.0 -> 48.5` |
| within-session hole: 09:30-12:00 + 13:00-20:00, 116 bars, `indices[-1] == 126` | post truncated at 122.5, overnight **dropped** | post `78.0 -> 126.0`, overnight `126.0 -> 126.5` |

- **No synthetic axis left.** The D129 renderer cases now drive the load as its own axis (`tests/test_p33_page.py:496-559`), including a new `test_d129_mid_session_hole_keeps_the_final_band`. I grepped **every** `session_regions(` call site in `tests/`: the only place where `bars` and `plotted` are not the same list is `tests/test_p20_futures_scoping.py:355` with `plotted = list(day_feed)` (same content), and every other call is `(x, x, …)`. Nothing passes an axis the widget cannot produce (`LwcChartView` passes `self._bars, self._plotted`).
- **AC-D129.3 preserved.** Its contiguous-load bound is still asserted (`<= len(bars) - 0.5`, `tests/test_p33_page.py:583-587`) and holds there because `indices[-1] == n - 1`; the remaining `n - 0.5` assertions elsewhere are all on compact fixtures and paired with explicit `indices[-1]` identities, so they cannot mask the broken bound again.
- **Service half unchanged by this rework** (as the escalation required): `session_bands`' `clip_end = t_max + bar_period_seconds(timeframe)` and its tests (`tests/test_session_service.py`, `tests/test_p32_overnight_band.py`, `tests/test_lwc_overlays.py`) were re-baselined intent-preservingly, not weakened — each changed expectation carries a D129 note and asserts the *new* value exactly (e.g. `test_s3b` now expects `t_max + 300`, `test_Q83` asserts the added final overnight region and `newest["from"] == indices[-1]`).
- Both commands re-run green: T9's four files → 50 passed; T11's five files → 57 passed.

## 2. ESC-159 (P33-T11) — **fix holds; flipped to addressed**

`_GESTURE_INTERACTION_OPS = frozenset({"zoom", "reset_view"})` (`ui/lwc_bridge.py:142`) — the dead `"drag"` member is gone, and the two docstrings named by the escalation now describe `drag_drawing`'s actual retention and idempotence (the set's comment `:134-141`, `_interaction_state_key`'s docstring `:691-700`). I checked the claims against the code, not the prose: `_channel_state_key("drawings", op)` returns `(kind, op["id"])` for non-clear ops (`:735-738`), `ui/lwc_view.py:3546` publishes `{"op": "drag_drawing", "series": DRAWING_CHANNEL}`, and `chart_assets/lwc/primitives.js::replaceGeometry` (`:788-854`) assigns absolute geometry and returns `false` for an absent id — so "bounded per drawing id" and "replay-idempotent" both hold. No op named `drag` is published anywhere (the other `"drag"` occurrences are `ROUTER_GESTURES`, router state-machine triggers). No test pinned the old membership, so nothing was weakened; the diff is comments + the set member only (**no wire change**).

**Residual, same invariant, different site → ESC-160 (new).** The **module** docstring bullet (`ui/lwc_bridge.py:42-44`) still lists "an in-flight drag" among the gesture intents the interaction channel drops — contradicting `:137-141` in the same file, and mirroring `docs/plan.md:11056` (D122 deliverable 2), the Plan-owned sentence the packs inline. ESC-159's AC said "the gesture declaration" (singular), so the rework fixed exactly the named sites; by the repeat-invariant rule this is not a third BUILD patch but an AC-scoping item.

## 3. Full-pass gates

- **B.6 mock/fake/stub/simulat containment — clean (blocking gate).** The pass's production diff (`services/session_service.py`, `ui/lwc_view.py`, `ui/lwc_bridge.py`) has zero `mock|fake|stub|simulat` hits on added lines, and the only crossed term is the docstring phrase "preview/selection client state" — a QWebChannel description, not an endpoint. No production module imports a test fake; the suite's fakes stay in `tests/`.
- **Docs gate — not engaged, stated explicitly.** `precheck.doc_candidates` = `USAGE.txt`, `usage.md`, `docs/`, `tests/test_p25_usage_doc.py` (+ a stale `.pyc`); none touched. The pass changes no user surface (one internal clamp expression + one declaration set + comments), and pass 1's doc judgment for the phase stands (`usage.md` is the authoritative user doc; the phase adds no new workflow, and the magnifier/pin behaviour it does change is already promised at `usage.md:150-151`). `tests/test_p25_usage_doc.py` is a test *of* the doc. No doc finding. *Residual, unchanged:* ESC-154's P31 `usage.md:160` tick-line gap remains relayed to Plan; it is not P33 work.
- **Pack-prose spot-check (sampled).** The first task in the phase graph (T1) was sampled in pass 1 and its ACs/tests still agree. The guarantee-word sample is **P33-T9** (rework pack): its `description` still says the renderer uses `end = min(end, n - 0.5)` and that "a session holding only the newest bar is shaded to that bar's right edge" — the pre-rework mechanism wording, superseded *inside the same pack* by the ESC-158 block the worker correctly followed. The guarantee now **is** true for the two-bar and hole fixtures (verified in §1) and AC-D129.2's single-21:00-bar clause is the service band, not a renderer span, so nothing in the pack misleads a re-dispatch — and P33-T9 is `done` with no further dispatch. Recorded as a residual (pass 1 §2.1's disposition, now resolved by behaviour), **not** a new prose escalation: editing a consumed pack buys nothing, and the plan-side wording that would regenerate is already covered by ESC-160.

## 4. Findings

### 4.1 ESC-160 — the replay-gesture declaration survives at a third site (TASK_MANAGER, nice-to-have)

- **Category:** consistency · **root cause:** `bad_task_breakdown` (the rule was scoped to "the gesture declaration" instead of the invariant, so the fix stopped at the named sites).
- **Evidence:** `ui/lwc_bridge.py:42-44` lists "an in-flight drag" among dropped gesture intents (contradicting `:137-141`); `tests/test_lwc_bridge.py:435-437` repeats the sentence in its section header; `docs/plan.md:11056` carries it as the design record, and the packs (`docs/build/wave/P33-T9.md`, `P33-T15.md`) inline it. `drag_drawing` is retained per drawing id on `drawings` and is replay-idempotent. Nothing asserts the phrase (comment/docstring only), so no test pins the defect.
- **Invariant stated for the AC:** every declaration of which ops a page-ready replay drops must name exactly the ops actually dropped.
- **Expected:** BUILD rewrites the module bullet to `(symbol_change, zoom, reset_view)` and defers `drag_drawing` to its per-id retention note; PLAN corrects `docs/plan.md:11056`. Description-only; nothing is broken at runtime and no test pins the phrase.

## 5. Escalations and marker

`escalations.json`: 155 entries. **ESC-158 → addressed**, **ESC-159 → addressed** (both re-verified above, in place). **ESC-160 opened** (TASK_MANAGER, nice-to-have) — 1 open entry remains, so the phase gate needs the owner's decision on it before advancing.

No task outside the two scoped ones was re-reviewed; no test was weakened, deleted or suggested for removal; no production file was edited by this pass (only `docs/code_review/`).

---

# Pass 3 — P33 ESC-160 rework (2026-12-12) — **full pass, phase-final (closes the phase)**

- **Tier: full pass** (phase-final is always full). Scope per `precheck.json`: **P33-T20** only — its archived result `wave535_P33-T20.json` is newer than pass 2's marker; every other P33 task is unchanged since its review.
- **Precheck:** 1 task scoped, `fail_fast: []`, `escalation_entries: []`, `overlaps: []`, footprint verified (`files_verified` = `ui/lwc_bridge.py`, `tests/test_lwc_bridge.py`), 0 unattributed changes inside T20's file set. `escalation_updates` flagged ESC-160 (task-graph revised) — re-verified below.
- **Independent suite:** `test_verification.json` = **pass**, exit 0, 242.39 s (`node --test chart_assets/lwc/` + `pytest -q -m 'not webengine'`). I did not re-run the whole suite; I re-ran T20's own command (**26 passed**) and the guard under mutation.

## 1. ESC-160 — **fix holds; flipped to addressed**

The escalation's three demands, checked against the live text and by mutation:

| check | result |
|---|---|
| module bullet's dropped set | `ui/lwc_bridge.py:43-49` now reads `while dropping gesture intents (```symbol_change```, ```zoom```, ```reset_view```)` — **exactly** the three dropped ops, no drag. |
| drag sentence states the retained truth | `:51-55` — "A drawing drag is not an interaction op: ```drag_drawing``` rides the ```drawings``` channel, is retained there per drawing id, and is replay-idempotent because it carries absolute geometry, not a delta, under the page's ```replaceGeometry```" — matches the set comment at `:139-147` and the code (`_channel_state_key("drawings", {"op":"drag_drawing","id":7}) == ("drag_drawing", 7)`). |
| test comment | `tests/test_lwc_bridge.py:436-445` lists only `symbol_change`/`zoom`/`reset_view` as dropped and states the same channel / per-id / `replaceGeometry` fact. No claim that an in-flight drag is a dropped intent remains. |
| guard discriminates | scratch tree at `…/opencode/p33t20review` (repo untouched): corrected → `-k p33_t20` **3 passed**; restoring `an in-flight drag` in the **module bullet** → `test_p33_t20_01` **and** `_02` RED, naming `ui/lwc_bridge.py:47: in-flight drag, …`; restoring it in the **P33-T11 comment** → both RED, naming `tests/test_lwc_bridge.py:439: # in-flight drag, …`. |
| guard scope / self-flag | The needle is assembled from the split literals `dra`+`g`, so it never matches its own source; `docs/plan.md` still holds one `in-flight drag` occurrence and the guard stays green — a plan/wave occurrence cannot redden it (AC-160.2). |
| description-only | T20-03 pins `_GESTURE_INTERACTION_OPS == frozenset({"zoom","reset_view"})`, `_interaction_state_key` returning `None` for `zoom`/`reset_view`/a `symbol_change` router intent and still keying the durable ops, `ENVELOPE_VERSION`/`CHANNELS` untouched. The diff is docstring/comment/test only — **no wire change**. |

**Note, not a finding:** `_drag_dropped_decls` is a ±3-line proximity heuristic, so a *correct* future sentence naming a drag within three lines of a "drop" verb would redden it. That is a fail-closed false positive in a prose guard (visible, trivially fixable, and the AC only requires discrimination in the defect direction), not a defect against AC-160.2 — recorded here so the next author knows the window is proximity, not semantics.

**Residual — accepted exactly as declared, not silently dropped.** `docs/plan.md:11056` (D122 deliverable 2) and the read-only plan quote inlined at `docs/build/wave/P33-T20.md:836` still carry `(symbol_change, in-flight drag, zoom, reset_view)`. `task_manager_notes_P33.md:246-253` records it with its reason: the plan record is Validator-owned and activated, T20 does not write there, and the clause is to be corrected at the next plan amendment (the packs regenerate from it); the graph's `P33-T11` description residue is cosmetic and clears at the P34 re-decomposition. T20's `files_changed` is exactly the two code-owned files (precheck-verified); the `docs/plan.md` working-tree diff is the Plan-authored P33 phase section, not T20.

## 2. Full-pass gates

- **B.6 mock/fake/stub/simulat containment — clean (blocking gate).** The scoped diff's added lines hold zero `mock|fake|stub|simulat` hits and no crossed endpoint/client/service/server/api/harness term; no production module imports a test fake (the only fakes are the suite's own host doubles).
- **Docs gate — not engaged, stated explicitly.** `precheck.doc_candidates` = `USAGE.txt`, `usage.md`, `docs/`, `tests/test_p25_usage_doc.py` (+ a stale `.pyc`); none touched. T20 changes a docstring bullet and a section comment, not behaviour, so no user-facing surface changes. Pass 1's phase-level judgment stands (`usage.md` is the authoritative user doc; the phase adds no new workflow). No doc finding. *Residual, unchanged:* ESC-154's P31 `usage.md:160` tick-line gap remains relayed to Plan; not P33 work.
- **Pack-prose spot-check (sampled).** The only scoped task, P33-T20, is the sample: its description, AC-160.1..3, contracts and tests agree, and the guard the description promises is the one that exists (reddens naming file + line, cannot see docs/wave). The one stale sentence in its pack (line 836) is the read-only `plan.md` D122 quote — the declared residual above, not a pack defect the Task Manager could fix.

## 3. Findings

**None new.** No code-quality, consistency, security or coverage finding in the scoped task; no failure to diagnose. ESC-160 is closed as verified, 0 open escalations remain.

## 4. Escalations and marker

`escalations.json`: 155 entries — **ESC-160 → addressed** (re-verified above, in place); **0 open**. No task outside scope was re-reviewed; no test was weakened, deleted or suggested for removal; no production file was edited by this pass (only `docs/code_review/`).

Status: REVIEW_COMPLETE

