# Plan review — Phase P32 (overnight session band, D110) — fast approve

- **Pass type:** `fast_approve (lite)` — readiness checks + one semantic spot-check, then activation. The
  full semantic Validation Method (interface-quality judgement, decision-chasing, deep existing-repo
  compliance) is not run on this lane.
- **Phase gate:** **OPEN** — P31's `review_log_P31.md` ends `Status: REVIEW_COMPLETE` over a terminal build
  log (`Wave 495 … Status: READY_FOR_REVIEW`); no P32 provisional review exists.
- **Lint:** `plan_lint.py --phase P32` → **PASS, 0 failures, 0 warnings** (carried in the invocation State,
  and re-run by me after the activation status flip, so the activated section is the linted text).
- **Section stamps:** **not written** — `pipeline_state.py hash-section --file docs/plan.md --phase P32`
  rejects this repo's `## Phase P<n> — <title>` headings (`PHASE_HDR_RE` requires an exact `## Phase P<n>`
  heading); a `--phase P31` control fails identically, as P31's review recorded. The review falls back to
  the mtime rule, as P31 does.

## Review Status

**Status: APPROVED** — the phase is internally complete, every requirement id in the record's P32 section is
carried into the plan, the nine-row non-regression ledger is fully pinned, and the phase's core architectural
claim (gates untouched; new behaviour arrives through the data plus one colour key) holds against the code.
`docs/plan.md` § P32 is activated to `Status: READY_FOR_TASK_MANAGER`.

## Readiness checks

- **Phase header and status — PASS.** `docs/plan.md:10457` and `docs/architecture.md:12779` both carry a
  `## Phase P32 — …` header; the plan section ended `Status: READY_FOR_VALIDATION` (single occurrence,
  unique) and is now `Status: READY_FOR_TASK_MANAGER`. `requirements.md` § P32 ends `Status: READY_FOR_PLAN`.
- **Success criteria carried through — PASS.** `AC-D110.1`–`AC-D110.9`, Journeys 92–94, A258–A264,
  R200–R207, G8, Q123, DG141/DG143, `AC-D1.1`/`.2`/`.3`/`.4`/`.5` and S-P20-5 are all referenced in the
  plan's Traceability table and mapped to a wave (counts checked in the P32 plan span: every `AC-D110.*`
  3–9 hits, every assumption id present, G8 ×7, Q123 ×4, DG141/DG143 ×2 each). `R200–R207` is carried as the
  range and resolved row-for-row by `AR-P32-1…9` in `architecture.md`, each naming its R-number.
- **Frozen Interfaces present — PASS.** `architecture.md` § P32 has the section, every entry `[existing]` and
  verbatim (`session_bands` / `session_bands_for_range` / the `_ts_at_et` helpers; `is_daily_or_coarser`;
  `plotted_index_rows`; `drawing_axis` / `fractional_index_from_display` / `_drawing_frac` / `session_regions`
  / `overlay_op` / `clear_overlay_op` / `SESSION_ALPHA` / `SESSION_Z` / `SESSION_POST_COLOR` /
  `_is_futures_symbol`; the four `overlays.js` contracts; `session_windows` frozen **not widened**), with a
  separate **Not frozen** list naming exactly what this phase changes. Nothing under construction is frozen:
  `SESSION_COLORS`' key set and `session_bands`' emitted kind set are in the *not frozen* list, not the frozen
  one.

## The phase's two risk checks (verified, not assumed)

1. **The nine-row ledger is fully pinned.** Plan `### Non-regression ledger (D110)` rows 1–9 each name an
   existing AC in the `asserted by` column — #1 → `AC-D110.5`; #2 → `AC-D110.1`/`.3`; #3 → `AC-D110.3`;
   #4–#8 → `AC-D110.4`; #9 → `AC-D110.6`. **No row is without a pinning AC.** Rows 4–8 cite `AC-D110.4`
   ("every preserved emission rule") where the record's own ledger column cites the narrative clause
   `D110.3`; both refer to the same rule set, `AC-D110.4` is the criterion text that actually pins them, and
   the plan's citation is the more precise of the two. Nothing is missing and no requirement change is
   needed; recorded here so a reader of both ledgers is not confused by the numbering.
2. **`session_regions`' gates are stated unchanged, and the plan requires no gate edit.** P32-02 deliverable 1
   says its body is **not** edited "not one line of its gates"; ledger rows #4–#8 say "unedited" / "untouched";
   S-P32-2's rationale is exactly "keeping the gates untouched is what makes the ledger's rows #4–#8 true by
   non-modification". I checked the code: `ui/lwc_view.py:1283-1352` gates on `not ext_hours`,
   `is_daily_or_coarser`, `_is_futures_symbol`, the covered-bar test and `end <= start or start < 0 or
   end > n - 1`, then paints `SESSION_COLORS.get(kind, SESSION_POST_COLOR)` — **kind-agnostic**, so a third
   kind flows through with only a table entry. The new behaviour is therefore all data-side
   (`session_bands` gaining `[20:00 D, 04:00 D+1)` plus the `start_date − 1` iteration) plus one colour key
   (Python `SESSION_COLORS`) mirrored in the unused `overlays.js` copy. P32-02's `Do not` forbids editing
   `session_regions`' body or any gate; the only `ui/lwc_view.py` edits are the constant and four docstrings.

## Spot-checks against the tree

- **Named existing cases all resolve:** `tests/test_session_service.py:21`
  `test_session_bands_intraday_returns_pre_post`; `tests/test_lwc_overlays.py:608` and `:628` (the two Q-83
  cases); `tests/test_p12_mode_parity.py:102`; `tests/test_d48_presentation.py:52`. The two new suites
  (`tests/test_p32_overnight_band.py`, `tests/test_p32_fence.py`) correctly do **not** exist yet.
- **The planned service change lands where the code allows it:** `services/session_service.py:84-112` runs one
  ET-day loop with `max(start, t_min)` / `min(end, t_max)` and an `e > s` emit gate, sorted by `start_ts` —
  the shape the plan extends. The day-early iteration is safe exactly as the plan argues: the previous day's
  `pre`/`post` windows end by `20:00` of that day, before `t_min` (≥ `00:00` of `start_date`), so both clip to
  zero and are dropped by the existing gate, while the previous day's `overnight` window clips to
  `[t_min, 04:00 D)` and emits the tail. P32-01 proves it with a pre/post golden rather than by argument.
- **The JS mirror exists as described:** `chart_assets/lwc/overlays.js:56` is
  `{ pre: "#f59e0b", post: "#60a5fa" }` with the `SessionOverlay` comment above it, matching the plan's
  one-key-plus-one-comment edit and the "no page code reads it" claim.
- **The map already carries the P32 note** (`docs/codebase-map.md:772-795`: the row table, the no-new-module
  statement, the two new suites, the one-shipped-asset line), so P32-03's map deliverable is a refresh, not
  missing work.

## Validation steps (short form)

- **Requirements coverage — PASS.** Every `AC-D110.1`–`.9`, Journeys 92–94, A258–A264 and R200–R207 map to a
  wave; G8 is named and claimed by no case, wave or exit condition (the plan says so explicitly, P32-03
  deliverable 8).
- **Architecture completeness — PASS.** Codebase Summary (as a pointer + deltas, per the map), Summary, tech
  stack (existing first, then the two `[new in P32]` entries with rationale and alternatives), System
  Components, Data Model, Integration Points, Frozen Interfaces, Non-Functional Approach, `AR-P32-1…9`,
  `S-P32-1…5` — each `[new in P32]` / `[extends …]` / `[revises nothing]` / `[existing]` labelled.
- **Architecture consistency — PASS.** No component depends on a service P32 does not have; the D21 collapse
  and `market_calendar` are explicitly out of scope on both sides (Non-Goal + A260 + `AR-P32-5` + the fence's
  file scope); the three waves' file sets are disjoint and sequential (`P32-01 → P32-02 → P32-03`).
- **Plan quality — PASS.** Three coarse waves sized S, each with goal, covers, depends-on, files,
  deliverables, exit condition and a `Do not` fence — no per-task breakdown, no task dependency graph, no
  per-task test spec.
- **Task Manager readiness — PASS.** No wave needs a decision only Plan may make: the window, the region
  shape, the colour, the loop start, the golden's provenance and the fence's time-scoping are all decided.
- **Existing-repo compliance — PASS (lite).** `This is an existing repository` marker and Current Tech Stack
  are present in the record and untouched; the existing stack is respected (no dependency, engine, transport
  or migration change); System Components / Data Model / Integration Points all carry `[existing]` /
  `[new/changed]` / `[new]` labels; the Codebase Summary's `[existing]` items (`plotted_index_rows`,
  `is_daily_or_coarser`, `session_windows`, the page's overlay code) are real and appear as such.
- **Frozen Interfaces — PASS (presence + labelling).** See the readiness check above; one interface set is
  deliberately not frozen and is named there.
- **Codebase Map — PASS (presence).** P32 rows resolve to files that exist; the one shipped-asset restriction
  is stated; the deep map validation belongs to the full pass, not this lane.
- **Pending doc sync — PASS.** `docs/pending_doc_sync.md` is absent; the plan records that its single Q-96
  entry was folded into `usage.md` at planning (with the `USAGE.md`/`usage.md` case-insensitive note) and that
  ESC-154 was verified already applied.

## Editorial at activation (disclosed)

None. No trim, no correction and no new obligation were applied — the status flip is the only edit.

## Advisory (non-blocking, no action required before the build)

- **`AC-D110.1`'s per-bar count is scoped by `FI-P32-1`.** The criterion's unconditional "exactly 1 region for
  every plotted bar in `[20:00,04:00)`" cannot hold for a window that clips to zero length at the very end of a
  load; the plan records the adopted reading (a *positive-width* covered stretch, per the record's own
  Glossary) and asserts the edge case as *no band, no extrapolation*. That is a reading of the record, not a
  new decision, and it does not narrow any criterion the build must satisfy — but the fence's `AC-D110.1`
  assertions should follow the plan's stated scope, which they do.
- **The record's ledger column cites `D110.3` where the plan cites `AC-D110.4`** for ledger rows 4–8 (same
  rule set, different numbering axis). Cosmetic on the record's side; the pinning criterion exists and the
  plan points at it. Worth a one-word alignment the next time the analyst touches D1; not a blocker.

## Final Decision

The three waves, the frozen contracts, the file fences and the named owner-run gate G8 are as reviewed.
`docs/plan.md` § P32 now carries the task-manager readiness marker (flipped from `READY_FOR_VALIDATION` as
the whole of the activation — nothing else in the section moved, and `plan_lint.py --phase P32` re-run after
the flip is still PASS). Task Manager may proceed.

Status: APPROVED
