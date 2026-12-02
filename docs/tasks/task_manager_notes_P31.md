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

---

# Rework scoping — P31 code review (build `4c417b6`)

**Trigger:** `reviewer_escalation`. Ten escalations open, eight blocking. The reviewer classified all six
red suites as **zero regressions**: legitimate re-baselines (D105/D107 supersede premise-level fences),
stale expectations (the `ts` upsert, the P19 tail push) and fence hygiene (the P28 bare-name scan, the
P30 gate assertion). None of the escalations asks for a production change — every edit is to a test file,
a docstring or the allowlist. That is why this is a rework of the four delivered tasks, not a new phase:
ESC-149/-146/-147/-148/-150/-151 each name the task that owns the file, and the pipeline's rework path
keys on that `task_id` (memory: "reuse the task the escalation names").

**Statuses:** preserved. All four tasks stay `done` in the graph; `build_wave.py`'s rework path resets the
escalated ones. P31-T3 is not re-dispatched (no escalation names it; `ui/lwc_view.py`'s docstring belongs
to P31-T1, which created `update_live_bar`'s older-`ts` branch).

## ESC-152 first — the declared delta was under-scoped (mapping table)

P31's fences are premise-level D41/D45-era assertions that D105/D107 reverse by design. The behaviour is
unchanged: AC-D41.2's forbidden request set still holds; what changes is "a chart-only session has no
market-data consumer" (false once the chart is the consumer) and "the relay name is absent" (false once
its counterpart exists). Six suites fail; **five files are edited, one is not**:

| Failing suite | Owning task | Graph `touches_files` | `P31_ALLOWLIST` | Escalation |
|---|---|---|---|---|
| `tests/test_d41_removal.py` | P31-T2 | widened (was absent) | widened (was absent) | ESC-146 |
| `tests/test_d45_removal.py` | P31-T2 | widened (was absent) | widened (was absent) | ESC-147 |
| `tests/test_d27_reconnect.py` | P31-T2 | widened (was absent) | widened (was absent) | ESC-148 |
| `tests/test_p19_prefetch_depth.py` | P31-T1 | widened (was absent) | widened (was absent) | ESC-149 |
| `tests/test_d64_batch_gate.py` | P31-T4 | widened (was absent) | widened (was absent) | ESC-151 |
| `tests/test_d84_d88_readiness.py` | **no task — zero edit** | not added | not needed | ESC-150 fixes the *fence* local |

The last row is the important negative: ESC-150's defect is the fence binding
`inspect.signature(SubscriptionManager.replay_all)` to a local named `replay_all`, which the P28 scan
counts as a bare `Name`. The P28 readiness guard is **not weakened** and `test_d84_d88_readiness.py` is
**not edited** — the fix is the rename in `tests/test_p31_fence.py`. Adding the readiness suite to a
footprint would have been the wrong translation of the escalation.

Two independent records had to widen, and they are different records:

1. **The graph footprint** (this rewrite) — what `build_wave.py`'s worker_selfcheck and
   `test_d64_batch_gate.py::_phase_test_allowlist` read. Without it, every rework edit is a footprint
   violation.
2. **`P31_ALLOWLIST` in `tests/test_p31_fence.py`** (P31-T4's edit) — what the fence's delta-scope case
   reads. Without it, each re-baseline reddens
   `test_the_delta_scope_is_inside_the_p31_allowlist`.

ESC-152 also adds the invariant that would have caught the gap: a new fence case asserts **every `tests/`
path in the graph's footprint is in `P31_ALLOWLIST`**. It is RED now and GREEN once P31-T4's allowlist
edit lands — an honest RED, not a fixture change.

Consequence for sequencing: the rework cycle is not green until **P31-T4** lands. T1/T2's edits make the
five paths appear in the baseline diff; only T4's allowlist edit makes the scope case accept them.

## Wave plan

| Wave | Task | Items | Files written | Size |
|---|---|---|---|---|
| R1 | P31-T1 | ESC-149, ESC-155 | `tests/test_p19_prefetch_depth.py`, `ui/lwc_view.py` (docstring) | S (rework) |
| R2 | P31-T2 | ESC-146, ESC-147, ESC-148 | `tests/test_d41_removal.py`, `tests/test_d45_removal.py`, `tests/test_d27_reconnect.py` | S each (task stays M) |
| R3 | P31-T4 | ESC-150, ESC-151, ESC-152 | `tests/test_p31_fence.py`, `tests/test_d64_batch_gate.py` | S |

R1 → R2 → R3 is what the graph already says (T2 depends on T1; T4 depends on T1/T2/T3), and it is also
the only safe order: T1 and T2 share `ui/ticker_session.py` in their declared footprints, so they
serialise on files even though R2's actual edits are test-only. **P31-T2 is deliberately one dispatch**:
its three re-baselines are separate files but one behavioural premise (the tick line exists, one per
symbol with a live view and an RT hold), and splitting them would ship three near-identical packs against
the same two production modules.

## Per-item scoping

- **ESC-146 (P31-T2, S).** `_RecordingClient.reqMktData` keeps `(reqId, args, kwargs)` and `cancelMktData`
  records its reqId; the case asserts `forbidden == []`, attributes every recorded line to a watchlist row
  or a registered session tick line, keeps the `"225"` check **real** (it is vacuous today because
  `_make_window` swaps `win.md_manager.client` for the recorder, so the monkeypatched
  `IBApiClient.reqMktData` never fires and `_RecordingClient` discards the generic-tick argument), and
  asserts the superseded symbol's line is cancelled once. The check is not deleted and the AC's forbidden
  set is not weakened.
- **ESC-147 (P31-T2, S).** The fence states the invariant that caused the D41 defect rather than the
  defect's shape: `hasattr(MainWindow, name) == hasattr(TickerSession, counterpart)` per name pair, with
  the behavioural half strengthened to emit `bridge.tick_price` on the session's **live** reqId (forming
  bar moves, nothing raises) as well as on 9999 (silence). The history record that D41 removed the relays
  and P31 reintroduced the price relay is kept.
- **ESC-148 (P31-T2, S).** The expectation is derived from both line owners, not restored to
  "watchlist-only": 2 × (watchlist rows + live session tick lines) with per-owner pre/post pairs
  (watchlist 5→8, session tick 7→10) and the routing-map assertion (10 in, 7 out). The positional unpack
  that assumed two lines goes.
- **ESC-149 (P31-T1, S).** Fix the expectation, not the upsert: the same-bucket 19:55 push asserts 1536
  rows, tail ts 19:55, close/volume 101.25/500.0; a genuinely newer 20:00 bucket is the append case. This
  is AC-D106.1's one-row-per-span identity, so the old expectation encoded the duplicate-row bug.
- **ESC-150 (P31-T4, S).** Rename the pin's local to `replay_sig`; the `Attribute` node on
  `SubscriptionManager.replay_all` stays, so the pin is still falsifiable (parameter list + `None` default).
  The P28 detector is not touched — narrowing its bare-`Name` rule is noted as optional later hygiene.
- **ESC-151 (P31-T4, S).** Delete the P30-specific "the gate includes itself" assertion (the `== expected`
  and `_scope_breaches` checks already cover it) and keep the falsifiability by asserting
  `_breaches_from_names(["tests/test_d64_batch_gate.py"], frozenset())` still reports the breach. The gate
  joins the footprint **because this rework edits it**, which is exactly why the unconditional assertion
  must not survive: it would pass for the wrong reason.
- **ESC-152 (P31-T4 + this rewrite, S).** The table above; plus the new fence invariant.
- **ESC-155 (P31-T1, S).** Docstring only: the tick path is the ops-only path; the completed-row path is an
  explicit `set_bars` + `set_volume` republish per boundary per view. Asserted by reading
  `inspect.getdoc(...)` from `tests/test_d105_d106_tick_candle.py`, so the sentence can't drift back.

**Sizes.** Every item above is S on its own. The task-level labels are unchanged (T1 M, T2 M, T4 S) because
the Orchestrator re-dispatches the whole task: the worker's job is the delta plus a re-verify of the
existing ACs. No task reaches the ~20-step target's ceiling; no invariant-shape exception is used. The only
multi-file rework cluster is P31-T2's three test files (one dispatch, ~15 steps), and it cannot be S at
task level for the pack-triplication reason above — item-level it is three S edits.

## Pack edits made with the scope change

- **`expected_artifacts` contradicting the new ACs removed.** P31-T1 and P31-T2 both carried
  "No existing suite edited; the exit-condition suites green … with zero diff", which is false after this
  rework (ESC-059/ESC-064 pack-prose rule). Each now names the exact case that moves and states that every
  other case stays byte-identical. P31-T4's "no existing test case changes" likewise narrowed to the gate's
  derivation case.
- **`test_command` widened** so each worker verifies its own re-baseline rather than trusting the full
  suite: P31-T1 += `tests/test_p19_prefetch_depth.py`; P31-T2 += the three legacy suites; P31-T4 +=
  `tests/test_d64_batch_gate.py`.
- **Read packs.** P31-T1: added the two edit sites (P19 case, new-suite docstring case), dropped the
  now-redundant `tests/test_d67_forming_candle.py` mirror to hold the 8-file budget. P31-T2: added the
  three legacy files with edit ranges and dropped two read-only fixture mirrors (`test_d24_popouts.py`,
  `test_d67_forming_candle.py`) — 7 files. P31-T4: added `tests/test_p31_fence.py` (it was in
  `touches_files` but not in `read_files`, a pre-existing pack gap this rework would have made harmful) and
  `tests/test_d64_batch_gate.py` — exactly 8.

## ESC-153 — the node gate (`chart_assets/lwc/all.js`): recorded gap, non-P31, handed to Plan

**Decision: not a P31 task; a recorded gap for a non-P31 owner (a later phase's task or a delta lane).**

Why not now: `all.js` lists four suites while six exist, so `node --test chart_assets/lwc/` silently skips
`historical_row`, `controls`, `follow_offset`, `interaction.controls` and `tz_format`. The fix is real but
it is **outside P31's permitted chart-asset delta by design** — the fence's `lwc_extra` check exists to
prove the phase shipped no page-asset change, and widening it for an unrelated gate repair would weaken the
phase's own evidence to fix a defect P31 did not cause. It also causes zero failures (P31's new suite is
proven by an explicit per-file invocation), and the gap is already **visible, not silent**: the fence
records `NODE_GATE_GAP_SUITES` and the standalone invocation. Making it a P31 task would also be >S (edit
`all.js` to load every `*.test.js`, confirm the five suites green under `node --test`, update the fence's
recorded-gap note), which is a task for a phase that owns `chart_assets/`. The fence's own scope case
skips when the graph phase is not P31, so a later phase can do it without fence surgery.

## ESC-154 — `usage.md`: recorded gap, routed to Plan (not a build task)

**Decision: recorded gap, Plan-owned; not a P31 build task.**

Two user-visible changes are undocumented: the forming intraday candle now advances on every trade print
(D105), and a charted symbol with a visible view consumes one extra budgeted market-data line (D107;
`_md_line_count` warns at 90–99, refuses at 100). `usage.md:160` ("there is only one IBKR market-data
subscription per symbol no matter how many windows show it") reads as a whole-app claim and is misleading
for a symbol that is both watched and charted (quote line + session tick line).

Reason for the routing: `usage.md` / `USAGE.txt` are **Plan-owned user docs** (AGENTS.md ownership table),
and the documented alternative — an entry in `docs/pending_doc_sync.md` — is **denied to Build Workers**
(the deny list covers `docs/pending_doc_sync.md`). A P31 build task would therefore either violate
ownership or be refused at edit time; making it legal would need `usage.md` added to `P31_ALLOWLIST` plus
a decision to move ownership, for a nice-to-have that reddens nothing. Hand it to Plan at the next drafting
pass (two edits: the bullet in the live-chart section, and scoping line 160 to windows/pop-outs, or stating
the watched+charted two-line case).

## Not changed

- No production behaviour, no acceptance criterion of the original four tasks, no dependency edge other
  than the footprints. P31-T3 untouched and still `done`.
- `meta.baseline_commit` stays `563532f`: the rework's edits are inside the same phase delta, and re-basing
  it would drop T1–T4's delivered changes from the scope listing.
- `docs/code_review/escalations.json` is Code Reviewer's file and was not edited.

## Status bookkeeping — P31-T2 (no-wave in_progress trap)

**P31-T2 flipped `in_progress` → `not_started`** (graph-shape change: none; ACs, tests, footprints, dependency edge to P31-T1 unchanged; `check_tasks.py` OK: 4 tasks validated). Its result had been archived to `docs/build/results/_archive`, so nothing was in flight: `advance` matched it to no manifest and republished `wave.json` as `{"status":"WAITING","tasks":[]}` for 3 consecutive waves. A task flipped to `in_progress` **outside a wave manifests never publishes** — the correct lever for re-running a task whose result was archived is `not_started`, not `in_progress`. This bit P28-T10 and now P31-T2.
