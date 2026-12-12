# Plan review — Phase P33 (D111–D132, adversarial-review close-out) — targeted re-validation, round 2

**Plan-Section-SHA256: a3a2eea379fea72d7b2d6493818bcd3f9cf263c6e63294a300dbf26b33129048**
**Architecture-Section-SHA256: e60310a1cac96ce119f02af00ec3188ed0db3715460ee5b3579433298fbf6e6e**

- **Pass type:** `retry_2_of_3` — targeted re-validation of the four `CHANGES_REQUIRED` items in the round-1
  review (`docs/plan_review_P33.md` mtime pre-revision), plus a consistency ripple over the areas the revision
  touched. Steps 1–6 and 8–10 were not re-run; their round-1 findings stand and were not contradicted by the
  revision.
- **Revision notes:** present at the top of `docs/plan.md` § P33 (round 1), one bullet per RC, each naming the
  files that moved. Verified they correspond to real edits.
- **Phase gate:** **OPEN** — `docs/code_review/review_log_P32.md` ends `Status: REVIEW_COMPLETE`, newer than
  `docs/build/build_log.md`'s terminal status. P32 is closed; no backward edge can invalidate this phase.
- **Lint:** `plan_lint.py --phase P33` → **PASS, 0 failures, 0 warnings** (re-run after activation).
- **Open Plan-routed escalations:** none (`docs/code_review/escalations.json`: 152 entries, 0 `open`).
- **Pending doc sync:** `docs/pending_doc_sync.md` absent.

## Review Status

**Status: APPROVED** — all four Required Changes are resolved and verified against the code, not against the
plan's claims. `docs/plan.md` § P33 now ends `Status: READY_FOR_TASK_MANAGER`. Three advisory observations
(below) are implementation-detail traps inside the stated mechanism; each is priced by a declared case, so
none is a Task Manager blocker and none reopens the plan.

## Validation Summary

| Step | Result |
|---|---|
| 1. Requirements coverage | PASS (round 1; unchanged by the revision) |
| 2. Architecture completeness | PASS — S-P33-13 now carries the margins mechanism and its rationale; the `[revises P32]` entry and S-P33-14 carry the source-pin re-baseline |
| 3. Architecture consistency | PASS — mechanism, AC, probe and declared test edits now agree; no site still asserts a percentage tolerance or a provider-only probe |
| 4. Plan quality | PASS — five build waves + one no-build gate wave unchanged |
| 5. Task Manager readiness | **PASS** — the D124 case is now implementable as written |
| 6. Scope integrity | PASS — no requirement reworded; the round-1 non-blocking observations were folded, not turned into decisions |
| 7. Existing-repo compliance | PASS (round 1; the revision touches no Codebase-Summary claim that changed) |
| 8. Frozen Interfaces | PASS — `session_regions`' signature still the only carved contract; `pinPriceRange`/`clearPricePin` remain in **Not frozen**, so no new/under-construction entry entered the frozen list |
| 9. Codebase map | PASS (round 1; unchanged) |
| 10. Pending doc sync | PASS — absent |

## Targeted re-validation (the four round-1 Required Changes)

### RC-1 — D124 / `AC-D124.1`–`.2`: the margins mechanism — **RESOLVED**

- **The plan switched mechanism, and the switch is correct.** Verified in
  `chart_assets/lwc/lightweight-charts.standalone.production.js` (v5.2.1, `VERSION`): the price-scale class
  initialises `vo=0, mo=0`, the autoscale pass computes `s = Math.max(s, t.above)` /
  `e = Math.max(e, t.below)` starting from 0, and the margin offsets are consumed only additively —
  `qo() = scaleMargins.bottom * $t() + mo`, `Yo() = scaleMargins.top * $t() + vo`. Nothing subtracts a
  provider margin from `scaleMargins`. **Mechanism (a) (provider returns `margins: {above: 0, below: 0}`) is a
  provable no-op**, exactly as the plan now states; the plan's rejection is sound and its `Do not` list now
  says so.
- **Mechanism (b) is the right one and is fully specified.** `pinPriceRange` saves the right scale's
  `scaleMargins` once per pin and applies `{top: 0, bottom: 0}`; `clearPricePin` restores the saved pair
  (S-P33-13, P33-3 deliverable 3). The bundle's scale-options default is
  `scaleMargins: {bottom: .1, top: .2}`, and `chart.priceScale("right")` is created with only
  `borderVisible: false` in `chart.js:955`, so those defaults are live today — the 1.43× figure in the
  rationale is right.
- **The pane-height source is the height the margin math multiplies.** `chart.panes()` exists on the chart API
  and `IPaneApi.getHeight()` returns `this.yt.$t()`; the pane's height setter propagates into both price
  scales' `$t()` (`oo`), which is the value `qo()`/`Yo()` multiply. `chart.panes()[0].getHeight()` is therefore
  the correct probe source and `clientHeight` (which includes the time axis) is correctly forbidden.
- **The tolerance is now the AC's own bound.** `AC-D124.1` reads "within one tick"; the plan asserts
  `|rendered.max − pin.max| ≤ tick` and `|rendered.min − pin.min| ≤ tick` with `tick` taken from the same probe
  (`priceFormat.minMove`), and explicitly forbids a percentage tolerance. `priceFormat.minMove` is a real
  series option in the bundle (used by the `Kh()` tick-size path; default `{type:"price", precision:2,
  minMove:.01}`), so the fixture's `tick = 0.01` is a real read.
- **`AC-D124.2`'s second half is covered.** `lwPriceProbe()` returns pin **and** `provider`
  (`priceAutoscaleProvider()`'s exact return) **and** the option reads in one object, so the "option read +
  provider return value" measurable no longer rides on a separate, weaker assertion. The plan's AP-P33-12
  correctly explains why the old provider-only probe passed a dead pin.
- **Reachability of the real-page case — PASS.** The page suites already drive real pointer events through a
  DOM `PointerEvent` (`tests/test_lwc_e2e_data.py::_pointer`) and the magnifier through
  `view.handle_control("magnifier", True)`, so the D124 case can pin by the production route
  (`pinPriceRange` via the drag) with no new export. `window.lwPricePinProbe` is deliberately kept as the
  junk-pin entry point, which `controls.test.js`'s case (B) still needs — verified at lines 1039–1054.

### RC-2 — D129 / `AC-D129.5`: the P32 source pin — **RESOLVED**

- The named case exists and pins exactly the line the plan says:
  `tests/test_p32_overnight_band.py::test_r9_session_regions_body_and_signature_are_frozen`, whose
  `assert "if end <= start or start < 0 or end > n - 1:" in source` sits at line 345. The replaced line is real
  (`ui/lwc_view.py:1350`), and the docstring sentence the plan moves is real (`ui/lwc_view.py:1311`:
  ``0 <= from < to <= n - 1``). The stale test comment at `test_p32_overnight_band.py:399` ("exercise the
  frozen ``to <= n - 1`` guard") is also real and is named.
- The re-baseline keeps the case's name, file and strength and changes its subject — two drops retained,
  `end = min(end, n - 0.5)` present, the `end > n - 1` drop absent, docstring asserted in the same case. No
  expectation is deleted, so AP-P33-10 holds. S-P33-14 and the `[revises P32]` bullet carry it in the
  architecture.

### RC-3 — ledger rows 2 and 6 — **RESOLVED**

- Row 6 now cites `AC-D116.3` alone (the coalesced-reload clause), removing the mismatched `AC-D117.2`.
- Row 2 now names the carried pin `tests/test_d67_forming_candle.py::test_ac1_cached_current_period_row_is_the_forming_candle`
  line 286 — verified: the case ends `assert host.md_manager.requests == []  # no prime needed for a base`, so
  the prime-skip half is visibly a test pin rather than an AC that does not assert it.

### RC-4 — editorial criteria count — **RESOLVED**

- The § P33 header now states **86 criteria**. Independently counted from `requirements.md` § P33: 86 unique
  `AC-D*.n` ids across 22 defects (D111 4, D112 5, D113 4, D114 4, D115 5, D116 3, D117 3, D118 5, D119 3,
  D120 3, D121 3, D122 4, D123 3, D124 4, D125 4, D126 5, D127 4, D128 3, D129 5, D130 4, D131 4, D132 4) —
  exact match.
- **One editorial correction made at activation:** the parenthetical grouped the arithmetic "in the register's
  D111→D132 order", but its groups are in fact the five waves' fix sets (P33-1 4+4+5+5+3+3+3+3, P33-2 5+3+3,
  P33-3 4+4+4+5, P33-4 3+4+4, P33-5 5+4+4+4). The phrase now says so. The numbers and the total are correct;
  only the label was wrong. No decision changed.

### Folded extras — **PRESENT in the plan text**

- **D127's lock-acquire-outside-`try` extent** — P33-4 deliverable 3 (plan text, not only the state line):
  "S-P33-17 is authoritative on the guard's extent: the lock acquire stays *before* the `try` and outside it
  (`main.py:71-95`)… do not widen the `try` to swallow the acquisition", plus `paths.ensure_user_data_dir()`
  at the top of the guarded block. Verified against `main.py`: the lock acquire is at :80–85 and the `try`
  opens at :88 wrapping the imports, `startup_notices()` and `MainWindow()`; `config/paths.py:40` is the
  module-level mkdir being removed.
- **`price_pin` op handling named for the worker** — P33-3 deliverable 2: "`chart.js::applyChannel`/`applyOps`
  gains the `price_pin` handler (page side of the same op kind)", alongside the `pricePinReported` slot and the
  `{op: "price_pin"}` replay.
- **Ledger rows 2 and 6** — both rewritten as described under RC-3.

## Advisory observations (non-blocking; priced by declared cases)

1. **The saved margins must be a copy, not the live options object.** `IPriceScaleApi.options()` returns
   `Mi.N()` → the internal `yn` object, and `applyOptions` deep-merges *into* it
   (`_(this.yn, t)` recurses into the existing `scaleMargins` object). So a literal
   `pinnedMargins = chart.priceScale("right").options().scaleMargins` aliases the pair and the subsequent
   `{top: 0, bottom: 0}` mutates it in place — the "restore" would then re-apply zeros forever. The plan is
   safe as written because the declared cases forbid it (P33-3 deliverable 5(b)/(c)/(e) and the
   `controls.test.js` restore assertion require `{top: .2, bottom: .1}` back on clear, read on the real page),
   and copying the pair is a one-line implementation detail, not a decision. Worth putting in the worker's
   pack note. Related: the restore must be a no-op when no pair was saved (`scaleMargins: null` fails the
   bundle's own validation and, being swallowed by `clearPricePin`'s `catch`, would silently stop autoscale
   re-arming — the `autoScale === true` assertions catch it).
2. **Node fakes need an `options()` on the right scale.** `chart_assets/lwc/controls.test.js`'s `rightScale`
   currently has `applyOptions` but no `options()`, and `chart.test.js:77`'s fake returns
   `{ applyOptions() {} }`. The plan declares `controls.test.js` edited ("its fake `applyOptions` models
   `scaleMargins`") but does not mention the getter, and it declares `chart.test.js` **not** edited — so the
   page glue must tolerate a scale with no `options()` (guard it, as the surrounding code already guards
   `typeof chart.priceScale === "function"`), or `chart.test.js`'s existing cases that route through a
   symbol-change replace will throw. Both suites are in the wave's exit condition, so this surfaces
   immediately; no architectural choice is involved.
3. **Name the pinning action in the real-page D124 case.** The case must pin through the drag
   (`handle_control("magnifier", True)` + `_pointer`), never through `lwPricePinProbe(pin)` — the probe sets
   `pricePin` without the margin save/zero step, so a case built on it would fail its own (b)/(e) assertions.
   The plan keeps the probe unchanged on purpose (correct for the junk-pin case); a one-line note in the
   worker's pack prevents the detour.

## Required Changes

None.

## Requirements Escalations

None. `FI-P33-1` remains a non-blocking flagged reading, recorded in the plan; no requirement is ambiguous in
a way that needs the Analyst.

## Task Manager Readiness

**Ready.** The D124 acceptance is now satisfiable by the stated mechanism (verified in the vendored 5.2.1
bundle), its probe names the pane height the margin math uses, its tolerance is the AC's own one-tick bound,
and every remaining suite edit the fix forces is declared. `docs/plan.md` § P33 ends
`Status: READY_FOR_TASK_MANAGER`.

## Final Decision

**Status: APPROVED** — activation performed: the § P33 closing status in `docs/plan.md` was flipped from
`READY_FOR_VALIDATION` to `READY_FOR_TASK_MANAGER`; the architecture's cumulative edits were verified as landed
(S-P33-13, S-P33-14, the `[revises P32]` bullet, the `chart.js` Codebase-Summary and component rows, the Data
Model's page-pin row, AP-P33-11/12, AR-P33-7, the Non-Functional D124 bullet, the Not-frozen list); one
editorial label fix applied to the § P33 header. Task Manager may proceed.

Status: APPROVED
