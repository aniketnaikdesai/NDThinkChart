"""ui/ticker_session.py — per-symbol session model (D24 / D25 / D28.2).

A TickerSession owns everything about one symbol's chart data plane:

- bar series + BarAggregator per timeframe in use (bars capped per session),
- the realtime-bar subscription (refcounted: first holder subscribes, last
  releases — never two reqRealTimeBars for one symbol),
- _last_chart_price with the D27.1 never-move-backward rule,
- alarms + per-session trigger evaluation (DEC-1),
- the history-wave lifecycle (req-id registry, watchdog, generation fencing),
- studies config + _StudyCache, drawings + groups,
- stream-health state (migrated from D27.4).

MainWindow holds the registry (dict[str, TickerSession]) and the reqId →
session routing table. Views (ChartPanel) attach/detach; the main chart is
the primary view. A session is destroyed when its last view detaches AND it
is not alarm-monitored (views > 0 OR monitored).

Only the host (MainWindow) is referenced, duck-typed — never imported, to
avoid a ui.main_window import cycle.
"""

from __future__ import annotations

import bisect
import logging
import math
import time

from typing import Callable

from PyQt6.QtCore import QObject, pyqtSignal as Signal, QTimer

from config import settings
from data.bar_aggregator import (
    BarAggregator,
    TIMEFRAME_SECONDS,
    UnknownTimeframeError,
)
from data.bar_cache import BarCache
from data.alarm_store import AlarmStore
from data.models import Bar
from ibkr.contracts import get_contract_for_symbol
from ibkr.contracts import footprint_cache_key  # D39: resolved-contract key
from ibkr.error_codes import IBKRNotReady
from ibkr.pacing import PacingExceeded, pacing_manager
from ibkr.stream_health import StreamHealth, StreamState
from ibkr.subscription_manager import RT_BARS, S0_TICKS
from ibkr.utils import parse_ibkr_date
from services.alarm_service import evaluate_alarms, evaluate_volume_burst
from services.backfill_service import floor_bar_budget  # D42/S18 cap budget
from services.market_calendar import first_session_open
from services.volume_baseline import (
    VolumeBaselineService,
    minutes_for_timeframe,
)

# D27.9 / ESC-036: IBKR accepts `bar_size='5 secs'` historical requests only
# for a duration in [60 S, 3600 S]. The old ceiling of 7200 S asked for a
# combination IBKR rejects (TWS error 321 "Historical data requested duration
# is invalid"), which failed open and left the aggregator UNPRIMED on the
# '4 hours'/'1 day' timeframes. Clamp the priming span into the accepted
# window instead.
_PRIME_MIN_SPAN_S = 60
_PRIME_MAX_SPAN_S = 3_600
# D43/ESC-036 (second clause): the coarse timeframes ('4 hours' = 14400 s,
# '1 day' = 86400 s) have forming-period spans past the 3600 S ceiling that
# `'5 secs'` bars accept, so they cannot be primed with 5-second bars at all.
# They prime with `'1 min'` bars instead — IBKR accepts a `'1 min'` duration up
# to `'1 D'` — with the duration clamped into [60 S, 1 D].
_PRIME_MAX_SPAN_1MIN_S = 86_400

# D78 (S-P27-3): the prime has ONE completion owner. A pacing-deferred prime
# schedules exactly one retry at ``max(1000, wait_s * 1000)`` ms; the backstop
# is armed from that same deadline (plus one grace tick) so it can never fire
# before the retry it exists to let through. A flat 15 s backstop pre-empted
# every retry whose reported wait exceeded 15 s — exactly the case the retry
# exists for — and attached the live feed without the forming period's partial
# bars. An *issued* prime keeps the flat 15 s answer bound: there is no retry
# to protect, only a request that must not strand the chart.
_PRIME_BACKSTOP_MS = 15_000
_PRIME_RETRY_GRACE_MS = 1_000


def _prime_backstop_ms(retry_ms: int) -> int:
    """D78 (S-P27-3): arm the prime's backstop for the retry's own deadline.

    The backstop covers the retry's deferral plus one grace tick, so the
    scheduled retry always fires first (a wait at or below 14 s keeps the
    flat ``_PRIME_BACKSTOP_MS``; a 15 s wait arms 16_000 ms).
    """
    return max(_PRIME_BACKSTOP_MS, retry_ms + _PRIME_RETRY_GRACE_MS)

# S-P25-1/S-P25-3: the two calendar-bucketed timeframes whose forming candle
# is based on the period row the chart already renders (weeks anchor to
# Monday 00:00 ET, months to the calendar boundary — S-P8-2).
_PERIOD_BASE_TIMEFRAMES = frozenset({"1 week", "1 month"})

# D126 (P33): one designated baseline timeframe per session. Burst baselines
# are recorded and evaluated from exactly this aggregator, so a wall-clock
# minute is counted once even while views at other timeframes are open, a
# coarser bar never contributes its own sample, and opening/closing a pop-out
# at another timeframe cannot move the persisted median/MAD. ``record`` still
# normalises by the bar's own timeframe (unchanged D115.3 arithmetic).
BASELINE_TIMEFRAME = "1 min"

_LOG = logging.getLogger(__name__)

# Q-17: a pacing-limited backfill continuation must never fire exactly on the
# pacing gate. The reported wait is authoritative (ibkr.pacing pads the binding
# interval wait with a safety margin); the timer adds its own margin so an
# early-firing Qt coarse timer still lands past the gate. A residual wait under
# 0.2 s means this tick fired a hair early — re-tick in 50 ms instead of
# rescheduling another full second, which a coarse timer would miss again,
# leaving the wave permanently stalled ("continuing backfill in 0s…").
_NEAR_ZERO_WAIT_S = 0.2
_NEAR_ZERO_TICK_MS = 50
_CONTINUATION_MARGIN_MS = 50

# P7-W2 (S-P7-3): watchdog/pacing coherence. The stranded-wave watchdog
# bound is window-relative — fractions of the rolling historical budget
# window (``pacing_manager._hist_window``, 600 s), never literal seconds —
# so it survives tunable retunes. The base bound (no deferral scheduled)
# is one fifth of the window (the old 120 s fixed bound on a 600 s
# window); the margin above a scheduled continuation delay is one
# twentieth of the window. A wave legitimately waiting out a pacing
# deferral of ``wait_s`` therefore strands only past wait + margin, never
# inside its legal deferral.
_WATCHDOG_BASE_WINDOW_FRACTION = 1 / 5
_WATCHDOG_MARGIN_WINDOW_FRACTION = 1 / 20
# P17-T1 (S-P17-2): silence-retry trigger — a history chunk with no END or
# error for this long after its last activity is cancelled + re-issued
# exactly once. Zero-bar rule primary; trailing-silence rule covers
# partial-then-stalled chunks (Q91). Single-sided bound: activity at
# 30 s minus epsilon restarts the window and fires no retry.
_SILENCE_RETRY_AFTER_S = 30.0
_SILENCE_SWEEP_INTERVAL_MS = 1000


def per_load_historical_cap() -> int:
    """P7-W1 (S-P7-1): max historical requests a single chart load may issue.

    One quarter of the rolling 600 s budget (``floor(B/4)``, at least 1) —
    a fraction of the ``MAX_HISTORICAL_PER_600S`` tunable, never a hardcoded
    count, so the bound survives retunes (50 vs 100). A load that plans more
    chunks than this issues the cap, then yields: the remainder stays queued
    and resumes on a later load (oldest-first, replanned from persisted
    cache state), never inside the same wave.
    """
    return max(1, int(settings.MAX_HISTORICAL_PER_600S) // 4)


# Q-77: silence-retry bound is shape-aware, not a single constant. A measured
# 30 D / 1 min SPX request delivers its first bar at ~42.5 s while the same
# span at 5 mins answers in ~0.1 s; the old fixed 30 s bound cancelled healthy
# 1-min requests (observed "silent 30.0s; retried as …", then 162 acks and a
# full shortfall). The measured-slow shape gets a 90 s bound; every other
# shape keeps the 30 s bound.
_SILENCE_RETRY_SLOW_SHAPE_S = 90.0
_SILENCE_RETRY_SLOW_DURATION_DAYS = 30.0
_DURATION_UNIT_DAYS = {"S": 1.0 / 86_400.0, "D": 1.0, "W": 7.0,
                       "M": 30.0, "Y": 365.0}


def _duration_in_days(duration: object) -> float | None:
    """Parse an IBKR duration string ("30 D", "60 S", …) into days.

    Returns ``None`` when the value is unrecognised, so callers keep the
    default bound rather than guessing.
    """
    if not isinstance(duration, str):
        return None
    parts = duration.strip().upper().split()
    if len(parts) != 2:
        return None
    number, unit = parts
    try:
        value = float(number)
    except ValueError:
        return None
    factor = _DURATION_UNIT_DAYS.get(unit)
    if factor is None or value < 0:
        return None
    return value * factor


def silence_retry_bound_s(bar_size: object, duration: object) -> float:
    """Q-77: per-plan silence bound in seconds.

    ``90.0`` for the measured-slow shape (``bar_size == '1 min'`` with a
    duration of at least 30 D); ``30.0`` for every other or unrecognised
    shape. Pure — no settings, no clock, no Qt.
    """
    if isinstance(bar_size, str) and bar_size.strip().lower() == "1 min":
        days = _duration_in_days(duration)
        if days is not None and days >= _SILENCE_RETRY_SLOW_DURATION_DAYS:
            return _SILENCE_RETRY_SLOW_SHAPE_S
    return _SILENCE_RETRY_AFTER_S


class TickerSession(QObject):
    """Per-symbol data plane. One instance per uppercase symbol per process."""

    # Live data for views.
    bar_updated = Signal(object, bool)   # (Bar, is_new_candle) — incremental tick
    bars_refreshed = Signal(str, list)   # (timeframe, bars) — full series replace
    # Config / overlay data.
    studies_changed = Signal()           # study config replaced
    drawings_changed = Signal()
    alarms_changed = Signal()
    # Trigger events. Carries the firing symbol (D28.2); MainWindow adds
    # toast + sound exactly once per trigger event.
    alarm_triggered = Signal(str, list)     # (symbol, [alarms])
    stream_health_changed = Signal()

    def __init__(self, symbol: str, host):
        super().__init__()
        self.symbol = symbol.upper()
        self._host = host  # MainWindow (duck-typed)
        self._views: list[tuple[object, str]] = []  # (view, timeframe)
        self.monitored: bool = False
        # D40: TWS-gone pause — when True, alarm evaluation (price +
        # burst) is skipped: no evaluation, no triggers, no phantoms.
        # Set by AlarmMonitor.pause_all(), cleared by resume_all().
        self.monitoring_paused: bool = False
        # D40: RT subscribe staged while TWS was gone; resume_all()
        # finishes it (reconcile skips already-monitored sessions).
        self._monitor_subscribe_pending: bool = False

        # ── Data plane (3b-1) ──────────────────────────────────────────
        self._aggregators: dict[str, BarAggregator] = {}
        self._bars: dict[str, list[Bar]] = {}
        # P33 (D111/S-P33-1): the load's adoption epoch and the
        # ``(epoch, row)`` last adopted per calendar timeframe. A chunk END
        # that re-reads the row already adopted in this epoch calls nothing
        # (no regression of a live-merged forming candle); a different
        # current-period row merges monotonically in the aggregator.
        self._adoption_epoch: int = 0
        self._adopted_base: dict[str, tuple[int, tuple]] = {}
        # S-P25-1/S-P25-3: the wall clock that decides "is this row the
        # current period?" and stamps the forming bar's partial flag. Default
        # ``time.time``; MainWindow wires it at session creation to its
        # ``_now_ts`` seam (late-bound) — before either ``set_bars`` path —
        # so a test that replaces the window clock drives adoption and the
        # partial rule deterministically.
        self._wall_now: Callable[[], int] = time.time
        self._rt_req_id: int | None = None
        self._rt_holders: int = 0
        # P31 (D105/D107): this session's own trade-tick line reqId. The
        # ingress filters by it exactly like ``_rt_req_id`` filters bars;
        # P31-02 owns acquisition/release. Fixtures set it directly, the
        # same seam the bar path's fixtures use for ``_rt_req_id``.
        self._tick_req_id: int | None = None
        # D107: one deferred PacingExceeded retry at a time — a second sync
        # in the same turn must not stack a second singleShot.
        self._tick_retry_pending: bool = False
        # S-P28-1: this session's live feed is owed on the next connect. Set
        # by the window gate's refusal and by a drop that invalidated an
        # in-flight load; cleared on a successful subscribe, on consumption
        # and in teardown.
        self._rt_attach_pending: bool = False
        self._last_chart_price: float | None = None
        self._rt_seen: bool = False  # D27.1: live bar observed since (re)load
        self._alarms: list = []  # own alarms (AlarmStore.load(symbol))
        # D39.4: burst alarms from index symbols evaluated on this tape
        # (e.g. SPX alarms on the ES session). Survive reload_alarms().
        self._proxy_alarms: list = []
        # P9 (S-P9-3): in-memory retry queue for alarm IDs whose
        # mark_triggered DB write failed. Flushed on subsequent bars and
        # reload_alarms; holds IDs only (bounded by active-alarm count),
        # never persisted — the store stays the durable truth.
        self._trigger_retry_queue: list[int] = []
        # D39: last forming bar seen per timeframe — when a new candle
        # starts, the previous bar is complete and feeds the baseline.
        self._burst_forming: dict[str, Bar] = {}
        # D39: resolved contract key currently feeding the baseline; a
        # change means the front month rolled → invalidate the old key.
        self._burst_key: str | None = None
        # D39: per-session fallback when the host has no shared baseline
        # service (tests / stub hosts). Production MainWindow owns one.
        self._vb_fallback: VolumeBaselineService | None = None
        self.stream_health = StreamHealth()

        # ── History wave (3b-2) ────────────────────────────────────────
        self._history_req_ids: set[int] = set()
        self._history_req_generation: dict[int, int] = {}
        # P7-W1 (S-P7-2): cancel-tagged reqIds. A 162 arriving for one of
        # these is the expected TWS echo of our own cancel (superseded),
        # classified debug at the error ingress — never a user-facing error.
        self._cancelled_history_req_ids: set[int] = set()
        # P26/D74: the generation each cancel tag was added at. The set above
        # stays the membership source ``is_superseded`` reads; this map is the
        # bookkeeping that lets ``_prune_cancel_tags`` keep the current and
        # previous generation only (never an id cancelled in either), so the
        # tag set is bounded by a generation window instead of growing with
        # the session. Entries are popped when a re-entering reqId's tag is
        # discarded — no state from a previous load is ever readable by the
        # current one.
        self._cancelled_history_gen: dict[int, int] = {}
        self._history_generation: int = 0
        self._pending_bars: list[Bar] = []
        # P7-W1 (S-P7-2): per-chunk persist-and-render. Bars fetched under
        # each in-flight reqId accumulate here until that chunk completes;
        # the completed chunk is then BarCache-persisted and popped, so
        # ``_pending_bars`` always holds the full wave record (flush +
        # status accounting) while this map holds only the not-yet-persisted
        # remainder the finaliser still owes.
        self._req_bars: dict[int, list[Bar]] = {}
        self._backfill_missing_spans: list = []
        self._backfill_failed_req_ids: set[int] = set()
        self._history_stranded_reason: str = ""
        # P19-T2 (S-P19-4): pending-prefetch re-evaluation marker (DG111
        # coalesce seam). Set when a fired trigger arrives while a wave is
        # in flight — the running wave is never cancelled for it. Consumed
        # on wave completion with a fresh-viewport re-evaluation; cleared
        # on every terminal path via _cancel_history_requests.
        self._pending_prefetch: bool = False
        self._wave_timeframe: str | None = None
        self._history_wave_timer = QTimer(self)
        self._history_wave_timer.setSingleShot(True)
        self._history_wave_timer.timeout.connect(self._on_history_wave_timeout)
        # P7-W2 (S-P7-3): the last armed strand bound, in ms (introspection
        # seam: tests assert the bound covers the scheduled continuation
        # delay + margin). Set by every _arm_history_wave_watchdog call.
        self._history_wave_bound_ms: int = 0
        # D28.3: pacing-aware wave issuing. Plans are issued ~60 per wave;
        # when the 600s historical budget is exhausted the remainder stays
        # queued and continues via the timer below (never sleeps).
        self._wave_plan_queue: list = []
        # P26/D72: the per-load cap yield is a designed outcome, not a stall.
        # ``_wave_parked`` marks a wave that stopped issuing at the cap with
        # plans still queued: the queue survives a same-triple reload and the
        # strand bound is settled once nothing is in flight. Cleared by
        # queue_wave_plans, _cancel_history_requests and _finalize_history_wave.
        self._wave_parked: bool = False
        # P26/D76: the readiness episode. A transport that reports not-ready
        # defers the wave on the unchanged 1 s fallback; the episode is
        # surfaced once and its strand bound armed once (never re-armed by the
        # fixed tick), so an indefinitely not-ready client still ends through
        # the bounded watchdog path with a reason that names the transport.
        self._wave_deferral_reason: str = ""
        self._wave_not_ready_announced: bool = False
        self._req_to_plan: dict[int, object] = {}
        self._wave_contract = None
        # P7-W1 (S-P7-1): per-load spend — reset by queue_wave_plans for each
        # load, never by the continuation tick, so one load can never exceed
        # the cap even across pacing-deferred continuations.
        self._wave_issued_this_load: int = 0
        # D28.3/D42: the wave's mode — also the session's mode (S19). Every
        # mode-scoped cache read/write and floor-aware cap for this session
        # uses it, so an RTH and an ETH chart (primary vs pop-out) cannot
        # cross-contaminate.
        self._wave_extended_hours: bool = False
        # P14-W2 (S-P14-2): in-memory wave-start timestamp (wall-clock
        # epoch). Set once when the first plan of a wave issues, cleared
        # when the wave terminates; never reset by a coalesced reload. The
        # indicator's elapsed is a pure read of this field.
        self._wave_start_ts: float | None = None
        self._retried_plans: set = set()  # error-162 retry-once tracking
        # P17-T1 (S-P17-2): per-reqId monotonic last-activity stamps for the
        # silence sweeper. Stamped at registration/issue, re-stamped on each
        # accepted on_historical_bar, removed when the reqId leaves
        # _history_req_ids. Shared with the error-162 axis: a silence
        # re-issue records its plan here too (S-P17-4 shared allowance).
        self._history_req_last_activity: dict[int, float] = {}
        # P17-T1 (S-P17-2): one session silence sweeper (1 s tick, armed only
        # while history reqIds are in flight). Clock-controllable offscreen
        # via _silence_now().
        self._silence_timer = QTimer(self)
        self._silence_timer.setInterval(_SILENCE_SWEEP_INTERVAL_MS)
        self._silence_timer.timeout.connect(self._sweep_silent_chunks)
        self._wave_continue_timer = QTimer(self)
        self._wave_continue_timer.setSingleShot(True)
        self._wave_continue_timer.timeout.connect(
            self._on_wave_continue_timeout
        )
        # P7-W2 (S-P7-4): the last wait handed to _schedule_wave_continuation
        # — the base the prime-precedence slip extends by exactly one
        # HISTORICAL_MIN_INTERVAL_S (never a new literal).
        self._wave_continue_wait_s: float = 0.0
        # D27.9 aggregator priming state (per load).
        self._prime_req_id: int | None = None
        self._prime_symbol: str = ""
        # S-P20-3 / AC-D16.4: TWS error 200 on any prime or wave leg rejects
        # the load's contract. While latched, the host never attaches realtime
        # to the rejected contract (no dead realtime reqIds) and the wave
        # finalizes with the verbatim AC-D16.4 shortfall. Reset by
        # prepare_load (each load starts unrejected).
        self._contract_rejected_200: bool = False
        self._prime_timeframe: str | None = None
        # ESC-036: the current period's start, so priming bars returned from
        # before it (the clamp can over-reach) are not replayed.
        self._prime_period_start: int | None = None
        self._prime_timer = QTimer(self)
        self._prime_timer.setSingleShot(True)
        self._prime_timer.timeout.connect(self._on_prime_timeout)
        # Q-3 (defect B): a pacing-limited priming request is deferred, not
        # skipped. The wait is non-zero for HISTORICAL_MIN_INTERVAL_S after ANY
        # historical request, so a load following a backfill wave almost always
        # hits it. At most ONE retry is in flight (`_prime_retry_pending`) and
        # it identifies itself by the explicit ``retrying=True`` argument — not
        # by instance state (Q-12: a mutable flag could be consumed by an
        # unrelated call, turning the retry into a first-time attempt that
        # logged the warning, restarted the backstop and re-armed itself).
        self._prime_retry_pending: bool = False
        self._prime_retry_args: tuple | None = None
        # P7-W2 (S-P7-4): prime precedence over the backfill wave. A
        # pacing-deferred prime holds an explicit reservation
        # (``_prime_reserved``) against the shared historical-interval gate
        # until it issues or fails open; the wave slips its continuation by
        # exactly one interval so the prime retry reaches the gate first.
        self._prime_reserved: bool = False
        # P7-W2 (S-P7-4): skipped primes — a prime that cannot issue even
        # with precedence and fails open to the live feed. Counted (never
        # just the routine pacing-limited log line).
        self._prime_skipped_count: int = 0

        # ── Studies + drawings (3b-3) ──────────────────────────────────
        self._studies: list[dict] = []  # per-symbol study config
        self._study_cache: dict = {}
        self._drawings: list = []
        self._drawing_groups: list = []

        # ── Tick line (D107/D109) ──────────────────────────────────────
        # One optional reqMktData per session, acquired after the bar line
        # and refused first at the pool cap. ``_tick_req_id`` filters the
        # ingress (``on_tick_price``); MainWindow owns the reqId → session
        # routing map, and the lease is the derived predicate
        # ``(views, _rt_holders)`` (P31-02's ``_sync_tick_line`` and its
        # ``_subscribe_tick``/``_unsubscribe_tick``/``_reissue_tick``/
        # ``_rebind_tick_req_id`` members).

    # ── Identity / lifecycle ───────────────────────────────────────────

    @property
    def view_count(self) -> int:
        return len(self._views)

    @property
    def views(self) -> list:
        """Attached views (for the alarm monitor's headless check)."""
        return [v for v, _tf in self._views]

    @property
    def rt_req_id(self) -> int | None:
        return self._rt_req_id

    @property
    def tick_req_id(self) -> int | None:
        """P31 (D105/D107): the trade-tick line's reqId, or ``None``."""
        return self._tick_req_id

    @property
    def last_chart_price(self) -> float | None:
        return self._last_chart_price

    @last_chart_price.setter
    def last_chart_price(self, value: float | None) -> None:
        self._last_chart_price = value

    @property
    def alarms(self) -> list:
        return self._alarms

    @property
    def drawings(self) -> list:
        """Current drawings (read-only view of the session's records).

        D49.4: the pop-out single-view refresh reads through here so the
        handler never touches the session's private lists.
        """
        return self._drawings

    @property
    def drawing_groups(self) -> list:
        """Current drawing groups (read-only view of the session's records)."""
        return self._drawing_groups

    def attach_view(self, view, timeframe: str, sync: bool = True) -> None:
        """Register a view on this session. No RT side effects.

        sync=True performs the initial full sync (bars → studies → drawings
        → alarms) so the view is correct on first paint (FR-5.5). The main
        chart passes sync=False — its load flow syncs via
        set_bars → bars_refreshed. The RT subscription is managed separately
        via ensure_rt_subscribed/release_rt so the host can order it after
        aggregator priming.
        """
        if all(v is not view for v, _ in self._views):
            self._views.append((view, timeframe))
            if sync:
                self._sync_view(view, timeframe)
            # D25: a view opening promotes a headless monitor.
            monitor = getattr(self._host, "alarm_monitor", None)
            if monitor is not None:
                monitor.on_session_attached(self)

    def detach_view(self, view) -> None:
        """Unregister a view; teardown when orphaned and not monitored.

        D109: the tick line is leased on ``(views, RT holders)``, so a
        leaving view only releases it when the predicate turns false — a
        pop-out close can never cancel the main chart's line.
        """
        self._views = [(v, tf) for v, tf in self._views if v is not view]
        # D25: the last view closing may start headless monitoring.
        monitor = getattr(self._host, "alarm_monitor", None)
        if monitor is not None:
            monitor.on_session_detached(self)
        self._sync_tick_line()
        if not self._views and not self.monitored:
            self._host._teardown_session(self.symbol)

    def ensure_rt_subscribed(self) -> int:
        """Refcounted RT subscribe; returns the reqId. May raise
        PacingExceeded — the caller defers and retries (the view stays
        registered; the retry re-enters here without re-syncing).

        S-P28-15/AC-D90.3/P33 (D116.2): a terminal (EXHAUSTED) **or FAILED**
        stream is recovered by the user's attach — drop the dead line and
        issue one fresh subscribe with the budget reset before the ordinary
        refcount bump. The predicate is the stream state, not
        ``retry_budget_spent``: a mid-storm FAILED stream is recovered by the
        next holder attach with the same mechanics as EXHAUSTED.

        P33 (D112.2/S-P33-9): the holder count increments by exactly one in
        **both** branches (``+= 1``, never ``= 1``) — a fresh subscribe while
        another holder already exists adds the new holder, it does not reset
        the count.
        """
        if self._rt_req_id is not None:
            if self.stream_health.state in (
                StreamState.EXHAUSTED,
                StreamState.FAILED,
            ):
                # One fresh subscribe, reset budget: the same two mechanics
                # ``resubscribe_rt`` uses, with the reset this path needs. A
                # backoff retry never resets (Fix-B), and a PacingExceeded
                # from here propagates to the caller's existing deferral.
                self._unsubscribe_rt()
                self._subscribe_rt(reset_backoff=True)
            self._rt_holders += 1
            # D107: the tick line is acquired AFTER the bar line, so at the
            # pool cap it is the one refused (the bar line is the floor).
            self._sync_tick_line()
            return self._rt_req_id
        self._subscribe_rt()
        self._rt_holders += 1
        self._sync_tick_line()
        return self._rt_req_id

    def release_rt(self) -> None:
        """Release one RT hold; unsubscribe at zero holders.

        D109: the tick line follows the settled count through the same
        derived predicate, so it is released only when nobody holds the
        bars any more.
        """
        if self._rt_holders > 0:
            self._rt_holders -= 1
        if self._rt_holders == 0:
            self._unsubscribe_rt()
        self._sync_tick_line()

    def _sync_view(self, view, timeframe: str) -> None:
        """Initial full sync for a newly attached view (FR-5.5)."""
        bars = self.get_bars(timeframe)
        if bars:
            view.update_chart(bars)
        if self._studies:
            view.set_studies(self._studies)
        if self._drawings or self._drawing_groups:
            view.drawing_overlay.set_data(
                self.symbol, self._drawings, self._drawing_groups
            )
        view.set_alarms(self._alarms)

    def _retire_prime_request(self) -> None:
        """Retire an outstanding priming request exactly once (D128/S-P33-8).

        Every supersede path (a new load, teardown, a transport drop) and the
        prime-timeout backstop funnel here before the id is cleared: the
        reqId's routing entry is dropped and exactly one capability-guarded
        ``cancel_historical_data`` is issued. The guard tolerates a client
        that has no cancel method (the pinned ibapi surface is not assumed).
        """
        req_id = self._prime_req_id
        if req_id is None:
            return
        self._host._unregister_req_id(req_id)
        cancel = getattr(self._host.md_manager, "cancel_historical_data", None)
        if cancel is not None:
            try:
                cancel(req_id)
            except Exception as exc:
                # Q-43: a dying transport still never blocks the retire.
                _LOG.debug(
                    "Prime cancel best-effort failed for %s reqId=%s: %s: %s",
                    self.symbol, req_id, type(exc).__name__, exc,
                )
        self._prime_req_id = None

    def _clear_prime_state(self) -> None:
        """Drop every aggregator-priming marker for this session.

        The one clear: ``teardown``, ``prepare_load``, ``_fail_open_prime``
        and ``MainWindow._on_disconnected`` all call it, so a prime timer can
        never outlive the request or the transport that invalidated it, and
        none of them can forget one of the six statements.

        Q-3/Q-12: an orphaned deferred retry must not re-enter after a
        teardown or a reload — the scheduled callback is a no-op because
        ``_prime_retry_pending`` and its args are gone.
        P7-W2 (S-P7-4): a held prime reservation is dropped with the rest of
        the priming state — the session yields the shared interval gate.
        P33/D128 (S-P33-8): an outstanding issued prime is retired (routing +
        one guarded cancel) before the id is cleared.
        """
        self._retire_prime_request()
        self._prime_timer.stop()
        self._prime_req_id = None
        self._prime_period_start = None
        self._prime_retry_pending = False
        self._prime_retry_args = None
        self._prime_reserved = False

    def teardown(self) -> None:
        """Cancel the RT subscription and the in-flight history wave.

        SQLite caches and persisted state are untouched (FR-1.5).
        """
        self._rt_holders = 0
        self._unsubscribe_rt()
        # D109: a torn-down session never leaves its tick line behind.
        self._unsubscribe_tick()
        self._cancel_history_requests()
        # P26/D72/D75: a torn-down session's parked queue dies with it — the
        # queue belongs to this session's triple and must never issue (the
        # cancel path itself is unchanged; a strand clears explicitly).
        self._wave_plan_queue.clear()
        self._disarm_history_wave_watchdog()
        self._wave_continue_timer.stop()  # D28.5: no deferred wave chunks
        self._clear_prime_state()
        # S-P28-1: a deferred-attach obligation never outlives the session it
        # was set for.
        self._rt_attach_pending = False
    # ── Bars / aggregators (data plane) ────────────────────────────────

    def aggregator_for(self, timeframe: str) -> BarAggregator:
        # P33/D115.2: an unknown key raises the named error — never a silent
        # 300-second aggregator.
        if timeframe not in TIMEFRAME_SECONDS:
            raise UnknownTimeframeError(f"unknown timeframe {timeframe!r}")
        agg = self._aggregators.get(timeframe)
        if agg is None:
            agg = BarAggregator(
                symbol=self.symbol,
                timeframe=timeframe,
                on_bar_update=self._on_aggregated_bar,
            )
            self._aggregators[timeframe] = agg
        return agg

    def get_bars(self, timeframe: str) -> list[Bar]:
        return self._bars.get(timeframe, [])

    def set_bars(self, timeframe: str, bars: list[Bar]) -> None:
        """Replace the in-memory series (capped). Emits bars_refreshed.

        D42/S18: the cap is the floor-aware :func:`floor_bar_budget` for the
        session's mode, not the flat ``SESSION_BAR_CAP`` — otherwise the
        ``AC-D16.8`` 30-session floor would be trimmed back out of memory.

        S-P25-1: this is the single series-replacement choke point, so it is
        also where a ``1 week`` / ``1 month`` aggregator adopts the series'
        current-period row as its base (or drops a stale one). The signature
        and the ``bars_refreshed`` emit contract are unchanged.
        """
        cap = floor_bar_budget(timeframe, self._wave_extended_hours)
        if len(bars) > cap:
            bars = bars[-cap:]
        self._bars[timeframe] = list(bars)
        self._adopt_period_base(timeframe, self._bars[timeframe])
        self.bars_refreshed.emit(timeframe, self._bars[timeframe])

    def _adopt_period_base(self, timeframe: str, bars: list[Bar]) -> None:
        """Adopt (or drop) the calendar period base from a replacement series.

        S-P25-1: for ``1 week`` / ``1 month`` only, and only into an
        aggregator that already exists (``prepare_load`` creates it before
        every ``set_bars`` path). The series' last row is adopted when its
        bucket equals the current period under ``_wall_now``; any other last
        row drops a base-derived state so a stale base can never be re-applied
        over fresher wave rows.

        P33 (D111/S-P33-1): adoption is an **epoch** fact. ``prepare_load``
        opens a load's epoch; the row adopted in it is remembered. A chunk
        END whose last row equals the remembered row calls **nothing** — the
        live-merged forming candle is never regressed and repeated ENDs are
        idempotent (D111.1/.4). A *different* current-period row is handed to
        the aggregator as a monotonic merge (D111.2), which also marks the
        current-period row refreshed for this load (D111.3).
        """
        if timeframe not in _PERIOD_BASE_TIMEFRAMES:
            return
        agg = self._aggregators.get(timeframe)
        if agg is None:
            return
        if not bars:
            agg.drop_period_base()
            self._adopted_base.pop(timeframe, None)
            return
        last = bars[-1]
        try:
            row_period = agg.period_start(int(last.ts))
            current_period = agg.period_start(int(self._wall_now()))
            row = (
                int(last.ts),
                float(last.open),
                float(last.high),
                float(last.low),
                float(last.close),
                float(last.volume),
            )
        except (TypeError, ValueError):
            return
        if row_period != current_period:
            agg.drop_period_base()
            self._adopted_base.pop(timeframe, None)
            return
        remembered = self._adopted_base.get(timeframe)
        if (remembered is not None
                and remembered[0] == self._adoption_epoch
                and remembered[1] == row):
            # The re-read row is the one this load already adopted: no
            # mutation, no adoption call at all (AC-D111.1/.4).
            return
        merge = (remembered is not None
                 and remembered[0] == self._adoption_epoch)
        agg.adopt_period_base(last, epoch=self._adoption_epoch, merge=merge)
        self._adopted_base[timeframe] = (self._adoption_epoch, row)

    def _append_bar(self, timeframe: str, bar: Bar, is_new_candle: bool) -> None:
        """Fold an aggregated bar into the series: a ``ts``-keyed upsert.

        P31 (D106/RC-1): ``ts`` is the row identity, for the bar path and the
        tick path alike. Append when the series is empty or the bar is newer
        than the tail; otherwise replace the row already at that ``ts`` in
        place, so a late bar for the bucket that just closed lands on its own
        row instead of creating a second observation. A ``ts`` the series
        does not hold is a silent no-op (there is no row to correct — the cap
        or a reload has taken it). ``is_new_candle`` stays in the signature
        for the ``bar_updated`` contract but is **no longer the identity**.
        """
        series = self._bars.setdefault(timeframe, [])
        if not series or int(bar.ts) > int(series[-1].ts):
            series.append(bar)
        else:
            i = bisect.bisect_left(
                series, int(bar.ts), key=lambda b: int(b.ts))
            if i < len(series) and int(series[i].ts) == int(bar.ts):
                series[i] = bar
        # D42/S18: floor-aware, mode-scoped cap (see set_bars). It serves
        # both the tick and the bar path, so it must never leave this method.
        cap = floor_bar_budget(timeframe, self._wave_extended_hours)
        if len(series) > cap:
            del series[: len(series) - cap]

    # ── Realtime subscription (refcounted) ─────────────────────────────

    def _subscribe_rt(self, reset_backoff: bool = True) -> None:
        """Subscribe the 5-sec realtime bars. May raise PacingExceeded."""
        # S-P20-1: an adopted probe contract (per-load, never persisted)
        # drives realtime exactly like the wave legs — the freshly resolved
        # symbol has no table row for get_contract_for_symbol to return.
        contract = self._wave_contract or get_contract_for_symbol(self.symbol)
        req_id = self._host.rt_manager.subscribe(self.symbol, contract)
        self._rt_req_id = req_id
        self._host._register_req_id(req_id, self)
        self._host.sub_manager.subscribe(
            self.symbol,
            req_id,
            RT_BARS,
            reissue=self._reissue_rt,
            rebind=self._rebind_rt_req_id,
        )
        # Fix-B: a backoff retry must NOT reset the attempt counter, or the
        # backoff never progresses past the first delay.
        self.stream_health.mark_subscribed(reset_backoff=reset_backoff)
        self.stream_health_changed.emit()

    def _unsubscribe_rt(self) -> None:
        if self._rt_req_id is None:
            return
        self._host._unregister_req_id(self._rt_req_id)
        self._host.sub_manager.unsubscribe(self._rt_req_id)
        try:
            self._host.rt_manager.unsubscribe(self._rt_req_id)
        except Exception as exc:
            # Q-43: true teardown cleanup — stays best-effort, but logged
            # (debug: cleanup noise, not an operational error).
            _LOG.debug(
                "RT unsubscribe best-effort cleanup failed for %s: %s: %s",
                self.symbol, type(exc).__name__, exc,
            )
        self._rt_req_id = None

    def _reissue_rt(self) -> int:
        """Reconnect replay hook: re-subscribe, return the new reqId.

        A236/S-P28-11: a replayed subscription is a fresh subscription — the
        health restarts awaiting-first-bar with the retry budget reset, and
        the badge follows the emitted signal.
        """
        if self._rt_req_id is not None:
            self._host._unregister_req_id(self._rt_req_id)
        contract = self._wave_contract or get_contract_for_symbol(self.symbol)
        req_id = self._host.rt_manager.subscribe(self.symbol, contract)
        self._rt_req_id = req_id
        self._host._register_req_id(req_id, self)
        self.stream_health.mark_subscribed(reset_backoff=True)
        self.stream_health_changed.emit()
        return req_id

    def _rebind_rt_req_id(self, new_req_id: int) -> None:
        """SubscriptionManager rebind hook (post-reissue safety net)."""
        self._rt_req_id = new_req_id
        self._host._register_req_id(new_req_id, self)

    # ── Trade-tick line (D107/D109) ────────────────────────────────────
    #
    # One optional reqMktData per session (one per distinct symbol), acquired
    # AFTER the bar line and leased by the same refcount the bars use. The
    # lease is the derived predicate ``(views, holders)`` — never a second
    # hold API — so a headless monitor holds nothing and a pop-out close can
    # never cancel the main chart's line.

    def _sync_tick_line(self) -> None:
        """D107/D109: wanted iff a chart view is attached and the RT hold is live."""
        wanted = bool(self._views) and self._rt_holders > 0
        if wanted and self._tick_req_id is None:
            self._subscribe_tick()
        elif not wanted and self._tick_req_id is not None:
            self._unsubscribe_tick()

    def _subscribe_tick(self) -> None:
        """Acquire this session's one trade-tick line (D107). Never raises.

        The line is optional: a host without ``_guard_md_lines``/
        ``md_manager``/``sub_manager`` (a stub or test double) simply has
        none, and the bar path is untouched. A budget refusal is the
        unchanged guard's answer — surfaced once by the host, never
        remembered, never retried. A ``PacingExceeded`` defers exactly one
        retry; ``IBKRNotReady``/``ValueError`` return quietly; every other
        exception (including ``reqMktData``'s re-raised send failure) is
        logged once and contained, because the tick line must never break
        ``ensure_rt_subscribed`` (the bar line is the floor, F1).
        """
        if self._tick_req_id is not None or self._tick_retry_pending:
            return
        host = self._host
        guard = getattr(host, "_guard_md_lines", None)
        md = getattr(host, "md_manager", None)
        subs = getattr(host, "sub_manager", None)
        if guard is None or md is None or subs is None:
            # Optional by construction: nothing to register the line with.
            return
        try:
            if not guard(self.symbol, "trade ticks"):
                return
            contract = (
                self._wave_contract or get_contract_for_symbol(self.symbol)
            )
            req_id = int(md.req_mkt_data(contract))
            subs.subscribe(
                self.symbol,
                req_id,
                S0_TICKS,
                reissue=self._reissue_tick,
                rebind=self._rebind_tick_req_id,
            )
            self._tick_req_id = req_id
            register = getattr(host, "_register_tick_req_id", None)
            if register is not None:
                register(req_id, self)
        except PacingExceeded as exc:
            # One deferral at a time (never a retry loop). The retry
            # re-checks the predicate, so a session torn down or detached
            # while waiting acquires nothing.
            self._tick_retry_pending = True
            delay_ms = max(int(exc.wait_seconds * 1000), 250)
            QTimer.singleShot(delay_ms, self._retry_tick_line)
        except (IBKRNotReady, ValueError):
            return
        except Exception as exc:
            _LOG.warning(
                "Tick line subscribe failed for %s: %s: %s",
                self.symbol, type(exc).__name__, exc,
            )

    def _retry_tick_line(self) -> None:
        """The one deferred tick-line retry (D107); never raises."""
        if not self._tick_retry_pending:
            return
        self._tick_retry_pending = False
        self._sync_tick_line()

    def _unsubscribe_tick(self) -> None:
        """Release the trade-tick line (D109); idempotent at ``None``."""
        self._tick_retry_pending = False
        req_id = self._tick_req_id
        if req_id is None:
            return
        # Clear first: a raising teardown path must not leave the line
        # half-released or re-enter the cancel.
        self._tick_req_id = None
        host = self._host
        unregister = getattr(host, "_unregister_tick_req_id", None)
        if unregister is not None:
            try:
                unregister(req_id)
            except Exception as exc:  # pragma: no cover - defensive
                _LOG.debug(
                    "Tick line routing cleanup failed for %s reqId=%s: "
                    "%s: %s", self.symbol, req_id, type(exc).__name__, exc,
                )
        subs = getattr(host, "sub_manager", None)
        if subs is not None:
            try:
                subs.unsubscribe(req_id)
            except Exception as exc:  # pragma: no cover - defensive
                _LOG.debug(
                    "Tick line registry cleanup failed for %s reqId=%s: "
                    "%s: %s", self.symbol, req_id, type(exc).__name__, exc,
                )
        md = getattr(host, "md_manager", None)
        if md is not None:
            try:
                md.cancel_mkt_data(req_id)
            except Exception as exc:  # pragma: no cover - defensive
                _LOG.debug(
                    "Tick line cancel failed for %s reqId=%s: %s: %s",
                    self.symbol, req_id, type(exc).__name__, exc,
                )

    def _reissue_tick(self) -> int:
        """Reconnect replay hook: a fresh reqMktData, no budget guard.

        The replay pass already pre-checked the union budget (the option-leg
        convention), so this is the plain acquire half of the pair.
        """
        md = getattr(self._host, "md_manager", None)
        if md is None:
            raise IBKRNotReady("no market-data manager for tick replay")
        contract = self._wave_contract or get_contract_for_symbol(self.symbol)
        req_id = int(md.req_mkt_data(contract))
        self._tick_req_id = req_id
        return req_id

    def _rebind_tick_req_id(self, new_req_id: int) -> None:
        """SubscriptionManager rebind hook for the tick line (D71 replay)."""
        self._tick_req_id = new_req_id
        register = getattr(self._host, "_register_tick_req_id", None)
        if register is not None:
            register(new_req_id, self)

    def resubscribe_rt(self) -> int:
        """D27.4 retry path: drop the failed subscription, start fresh."""
        self._unsubscribe_rt()
        self._subscribe_rt(reset_backoff=False)
        return self._rt_req_id

    # ── Realtime bar ingress ───────────────────────────────────────────

    def on_realtime_bar(self, req_id: int, ts: int, o: float, h: float,
                        l: float, c: float, vol: float) -> None:
        """Route a 5-sec realtime bar into every active aggregator."""
        if req_id != self._rt_req_id:
            return
        self._rt_seen = True  # D27.1: a live bar was observed
        if not self.stream_health.is_live:
            self.stream_health.mark_first_bar()
            self.stream_health_changed.emit()
        for agg in self._aggregators.values():
            agg.push(ts, o, h, l, c, vol)

    def on_tick_price(self, req_id: int, price: float,
                      trade_ts: int | None = None) -> None:
        """One trade print from this session's tick line (D105).

        ``req_id`` must be this session's tick line — a foreign or unknown
        reqId is ignored, exactly as the bar ingress ignores one. ``trade_ts``
        exists for the ordering rule and for fixtures: ``tickPrice`` carries
        no time, so production omits it and the session clock is used.
        Nothing here evaluates an alarm, advances ``_last_chart_price``,
        marks the stream live or persists anything (AC-D105.3).
        """
        if req_id != self._tick_req_id:
            return
        ts = int(trade_ts) if trade_ts is not None else int(self._wall_now())
        for agg in list(self._aggregators.values()):
            bar, is_new = agg.push_tick(ts, price)
            if bar is not None:
                self._emit_forming_bar(bar, is_new)

    def _emit_forming_bar(self, bar, is_new: bool) -> None:
        """Fan one tick-refined forming bar out through ``bar_updated``.

        S-P31-5: the signal the bar path already emits is the one fan-out —
        no window or pop-out code changes. A tick that would not move the
        displayed candle (same ``ts`` and same six displayed fields) emits
        nothing, which is what keeps a quiet tape nearly free (AP-P31-3).
        The series is written first, so ``current_bar()``, a mid-bucket
        attach and a pop-out all agree; ``_stamp_partial`` then
        ``_append_bar`` are the same two steps the bar path uses.
        """
        previous = self._bars.get(bar.timeframe) or []
        if (previous and previous[-1].ts == bar.ts
                and (previous[-1].open, previous[-1].high, previous[-1].low,
                     previous[-1].close, previous[-1].volume)
                == (bar.open, bar.high, bar.low, bar.close, bar.volume)):
            return                      # the candle did not move: no op, no signal
        self._stamp_partial(bar)        # D67: open candle as today, completed row carries its flag
        self._append_bar(bar.timeframe, bar, is_new)   # ts-keyed upsert
        self.bar_updated.emit(bar, is_new)

    def _stamp_partial(self, bar: Bar) -> None:
        """Mark the forming calendar-period bar when its head is uncovered.

        S-P25-3: one comparison — the earliest bar folded into the candle
        (``covering_since``) against the period's first session open, in the
        load's mode (``_wave_extended_hours``) so RTH and ETH are never mixed.
        A base-backed candle covers its head by construction
        (``covering_since == period_start``); a prime/live-only candle is
        covered exactly when its first bar is at or before that open. Every
        other timeframe stamps ``False``. The flag is transient presentation
        state, so no signal gains a slot.
        """
        if bar.timeframe not in _PERIOD_BASE_TIMEFRAMES:
            bar.partial = False
            return
        agg = self._aggregators.get(bar.timeframe)
        if agg is None:
            bar.partial = False
            return
        # P31 (D106/RC-1/R199): a completed row that is not the open candle
        # carries the marker it already had — recomputing it from the open
        # candle's ``covering_since`` would ask the wrong bucket. The
        # open-candle body below is unchanged.
        open_bar = agg.current_bar()
        if open_bar is None or int(open_bar.ts) != int(bar.ts):
            series = self._bars.get(bar.timeframe) or []
            i = bisect.bisect_left(
                series, int(bar.ts), key=lambda b: int(b.ts))
            if i < len(series) and int(series[i].ts) == int(bar.ts):
                bar.partial = bool(getattr(series[i], "partial", False))
            else:
                bar.partial = False
            return
        first_open = first_session_open(
            agg.period_start(int(bar.ts)),
            int(self._wall_now()),
            self._wave_extended_hours,
        )
        bar.partial = bool(
            (first_open is not None and agg.covering_since > first_open)
            # P33 (D111.3/S-P33-1): a base alone is not a completeness claim.
            # Until this load's wave re-reads the current-period row (a merge
            # sets ``refresh_this_load``), the forming candle carries the
            # marker even though the base's first_ts sits at the period start.
            or (agg.has_period_base and not agg.refresh_this_load)
        )

    def _on_aggregated_bar(self, bar: Bar, is_new_candle: bool) -> None:
        """BarAggregator callback (main thread). Data-plane update + per-
        session alarm evaluation (DEC-1: fires even with zero views)."""
        self._stamp_partial(bar)
        self._append_bar(bar.timeframe, bar, is_new_candle)
        # P9 (S-P9-3): flush persistence retries first, so a recovered DB
        # marks still-pending IDs before this bar's evaluation.
        self._flush_trigger_retries()
        triggered = []
        if not self.monitoring_paused:
            # D40: while TWS is gone, evaluation is fully paused — no
            # triggers, no phantom risk. (Data-plane updates below are
            # unaffected; no bars arrive while the feeds are dead.)
            triggered = evaluate_alarms(
                self._last_chart_price, bar.close, self._alarms
            )
        for alarm in triggered:
            # P9 (S-P9-3): a DB failure here must never skip the in-memory
            # update, the emit, or the price advance below.
            self._persist_alarm_trigger(alarm)
            alarm.triggered = True
        if triggered:
            self.alarm_triggered.emit(self.symbol, triggered)
            self.alarms_changed.emit()
            # D25: a trigger may leave the symbol with no active alarms →
            # reconcile headless monitors.
            monitor = getattr(self._host, "alarm_monitor", None)
            if monitor is not None:
                monitor.on_alarm_changed()
        # D39: volume-burst evaluation on the same per-push path.
        if not self.monitoring_paused:
            # P33/D132.2: a baseline failure (corrupt row, priming, stats)
            # must never skip this bar's price advance or fan-out. Isolate
            # it exactly like the trigger-persistence path above.
            try:
                self._evaluate_burst_alarms(bar, is_new_candle)
            except Exception as exc:
                _LOG.warning(
                    "Volume burst evaluation failed for %s "
                    "timeframe=%s ts=%s: %s: %s",
                    self.symbol, bar.timeframe, bar.ts,
                    type(exc).__name__, exc,
                )
        self._last_chart_price = bar.close
        self.bar_updated.emit(bar, is_new_candle)

    # ── Alarms ─────────────────────────────────────────────────────────

    def set_alarms(self, alarms: list) -> None:
        self._alarms = list(alarms)
        self.alarms_changed.emit()

    def _persist_alarm_trigger(self, alarm) -> None:
        """P9 (S-P9-3): persist one trigger, isolating DB failures.

        A persistence failure is logged with symbol + alarm context and the
        ID is queued for retry — the caller still sets ``alarm.triggered``
        and emits, so notification and the bar path can never be skipped
        by a DB error. The store signature stays frozen (no change inside
        ``AlarmStore.mark_triggered``).
        """
        if alarm.id is None:
            return
        try:
            AlarmStore.mark_triggered(alarm.id)
        except Exception as exc:
            _LOG.error(
                "Alarm persistence failed for %s alarm_id=%s: %s: %s",
                alarm.symbol, alarm.id, type(exc).__name__, exc,
            )
            if alarm.id not in self._trigger_retry_queue:
                self._trigger_retry_queue.append(alarm.id)
                # Bound: IDs only, at most one entry per alarm.
                max_pending = max(
                    1, len(self._alarms) + len(self._proxy_alarms))
                del self._trigger_retry_queue[:-max_pending]

    def _flush_trigger_retries(self) -> None:
        """P9 (S-P9-3): retry queued mark_triggered writes.

        Runs on subsequent bars and reload_alarms. Already-notified alarms
        are never re-emitted here — this only retries the DB write. A
        still-failing flush re-logs once per flush (per bar), carrying every
        still-failing ID, and keeps the IDs queued.
        """
        if not self._trigger_retry_queue:
            return
        pending = list(self._trigger_retry_queue)
        self._trigger_retry_queue.clear()
        failed: list[int] = []
        for alarm_id in pending:
            try:
                AlarmStore.mark_triggered(alarm_id)
            except Exception:
                failed.append(alarm_id)
        if failed:
            _LOG.error(
                "Alarm retry flush failed for %s alarm_ids=%s "
                "(%d of %d still pending)",
                self.symbol, failed, len(failed), len(pending),
            )
            for alarm_id in failed:
                if alarm_id not in self._trigger_retry_queue:
                    self._trigger_retry_queue.append(alarm_id)

    def reload_alarms(self) -> None:
        # P9 (S-P9-3): flush first so a recovered DB marks still-pending
        # IDs before the store re-read (avoids resurrecting an
        # already-notified alarm from its stale untriggered row).
        self._flush_trigger_retries()
        # D39.4: proxy burst alarms (e.g. SPX on the ES tape) survive the
        # reload — they are owned by the AlarmMonitor, not the store query.
        self.set_alarms(AlarmStore.load(self.symbol) + self._proxy_alarms)

    def set_proxy_alarms(self, alarms: list) -> None:
        """D39.4: attach burst alarms from index symbols to this tape."""
        self._proxy_alarms = list(alarms)
        self.reload_alarms()

    # ── D39 volume-burst alarms ──────────────────────────────────────────

    @property
    def _volume_baseline(self) -> VolumeBaselineService:
        """Shared baseline service (host-owned); per-session fallback."""
        vb = getattr(self._host, "volume_baseline", None)
        if vb is None:
            if self._vb_fallback is None:
                self._vb_fallback = VolumeBaselineService()
            vb = self._vb_fallback
        return vb

    def _prime_volume_baseline(self, resolved_key: str) -> None:
        """One-time prime of same-time-of-day buckets from BarCache."""
        vb = self._volume_baseline
        if vb.is_primed(resolved_key):
            return
        for timeframe in ("1 min", "5 mins", "15 mins", "1 hour"):
            bars = BarCache.get_bars(
                self.symbol, timeframe, ext_hours=self._wave_extended_hours
            )
            if bars:
                vb.prime_from_bars(resolved_key, bars)
                return

    def _evaluate_burst_alarms(self, bar: Bar, is_new_candle: bool) -> None:
        """D39.3: per-push volume-burst evaluation alongside price alarms.

        The forming bar is *evaluated* every push (real-time burst
        detection, conservative early in the bar since its volume is still
        accumulating) but only *completed* bars are recorded into the
        baseline: when a new candle starts, the previous bar for that
        timeframe is complete.

        D126 (P33): only the designated ``BASELINE_TIMEFRAME`` aggregator may
        record or evaluate. Every other open timeframe is a no-op here, so
        one wall-clock minute is one sample however many views are open and
        a pop-out at another timeframe cannot move the persisted baseline.
        """
        if bar.timeframe != BASELINE_TIMEFRAME:
            return
        burst_alarms = [
            a for a in self._alarms
            if a.kind == "volume_burst" and a.active and not a.triggered
        ]
        # Baseline bookkeeping runs even with no burst alarms so the
        # baseline is warm if one is created later.
        prev = self._burst_forming.get(bar.timeframe)
        self._burst_forming[bar.timeframe] = bar
        resolved_key = footprint_cache_key(self.symbol)
        # C39.2: the key embeds the front-month contract — a change means a
        # roll, so the old contract's baseline is invalidated, never reused.
        if self._burst_key != resolved_key:
            if self._burst_key is not None:
                self._volume_baseline.invalidate(self._burst_key)
            self._burst_key = resolved_key
        if is_new_candle and prev is not None and prev.ts != bar.ts:
            self._volume_baseline.record(
                resolved_key, prev.ts, prev.timeframe, prev.volume or 0.0)
        if not burst_alarms:
            return
        self._prime_volume_baseline(resolved_key)
        per_min = bar.volume / minutes_for_timeframe(bar.timeframe)
        baseline = self._volume_baseline.baseline(resolved_key, bar.ts)
        fired = evaluate_volume_burst(per_min, baseline, burst_alarms)
        for alarm in fired:
            # P9 (S-P9-3): isolate the DB write — notification still fires.
            self._persist_alarm_trigger(alarm)
            alarm.triggered = True
        if fired:
            # Group by alarm symbol: proxy alarms (SPX on the ES tape)
            # toast under their own symbol, not the session's.
            by_symbol: dict[str, list] = {}
            for alarm in fired:
                by_symbol.setdefault(alarm.symbol, []).append(alarm)
            for sym, group in by_symbol.items():
                self.alarm_triggered.emit(sym, group)
            self.alarms_changed.emit()
            monitor = getattr(self._host, "alarm_monitor", None)
            if monitor is not None:
                monitor.on_alarm_changed()

    # ── Studies ──────────────────────────────────────────────────────

    @property
    def studies(self) -> list:
        return self._studies

    def set_studies(self, studies: list[dict]) -> None:
        """Replace the per-symbol study config; fan out to attached views."""
        from copy import deepcopy

        self._studies = deepcopy(studies)
        for view, _tf in self._views:
            try:
                view.set_studies(self._studies)
            except Exception as exc:
                # Q-43: operational fan-out failure — never silent. Log with
                # symbol/view context and keep looping so one bad view cannot
                # stale the rest; the session stays consistent.
                _LOG.warning(
                    "set_studies fan-out failed for %s view=%r: %s: %s",
                    self.symbol, type(view).__name__,
                    type(exc).__name__, exc,
                )
        self.studies_changed.emit()

    # ── Drawings ─────────────────────────────────────────────────────

    def reload_drawings(self) -> None:
        """Reload drawings + groups from the store (chart (re)load).

        D49.4/S-P13-4: emit-only change point. The single all-view sync
        per change is the caller's direct ``sync_drawings_to_views()``
        (the drawing-commit paths pair reload + one sync); the
        ``drawings_changed`` signal keeps its notification role while
        handlers refresh only their receiving view, so one change costs
        one all-view pass no matter how many pop-outs are open. Update
        semantics are unchanged.
        """
        from data.drawing_store import DrawingStore

        self._drawings = DrawingStore.drawings_for_symbol(self.symbol)
        self._drawing_groups = DrawingStore.groups_for_symbol(self.symbol)
        self.drawings_changed.emit()

    def sync_drawings_to_views(self) -> None:
        """Push the current drawings/groups to all attached views."""
        for view, _tf in self._views:
            try:
                view.drawing_overlay.set_data(
                    self.symbol, self._drawings, self._drawing_groups
                )
            except Exception as exc:
                # Q-43: operational fan-out failure — never silent. Log with
                # symbol/view context; one bad view never blocks the rest.
                _LOG.warning(
                    "sync_drawings fan-out failed for %s view=%r: %s: %s",
                    self.symbol, type(view).__name__,
                    type(exc).__name__, exc,
                )

    def prepare_load(self, timeframe: str) -> None:
        """Reset per-load data-plane state for a (re)load of the chart.

        Fresh aggregator for the timeframe, no live bar observed yet
        (D27.1), and alarms reloaded from the store.

        P33 (D111/S-P33-1): a load also opens a new adoption epoch — the
        old epoch's remembered rows can no longer suppress or seed an
        adoption on the fresh aggregator.
        """
        self._adoption_epoch += 1
        self._adopted_base.pop(timeframe, None)
        self.reset_aggregator(timeframe)
        self._rt_seen = False
        # Q-12: a reload supersedes the previous load's priming state — its
        # scheduled retry must be a no-op (never a second first-time attempt
        # that re-arms the backstop: the pacing-limited loop) and its stale
        # request/timeout must not push bars into the fresh aggregator or
        # fail open against the new load. P7-W2 (S-P7-4): the reload
        # supersedes the previous load's reservation too.
        self._clear_prime_state()
        # S-P20-3: each load starts with an unrejected contract — a previous
        # load's error-200 latch must never gate this load's realtime attach.
        self._contract_rejected_200 = False
        self.reload_alarms()

    def reset_aggregator(self, timeframe: str) -> BarAggregator:
        """Create a fresh aggregator for the timeframe, replacing any."""
        # P33 (D111): a fresh aggregator holds no adopted row, so the
        # remembered adoption for this timeframe must not suppress the next
        # set_bars replacement.
        self._adopted_base.pop(timeframe, None)
        agg = BarAggregator(
            symbol=self.symbol,
            timeframe=timeframe,
            on_bar_update=self._on_aggregated_bar,
        )
        self._aggregators[timeframe] = agg
        return agg

    # ── History wave (3b-2 wires these up) ─────────────────────────────

    def _silence_now(self) -> float:
        """Monotonic clock for silence stamps (P17-T1, S-P17-2 / AP-P17-2).

        Separate seam (never wall-clock ``time.time``) so offscreen tests
        can control it deterministically.
        """
        return time.monotonic()

    def _register_history_request(self, req_id: int) -> None:
        self._history_req_ids.add(req_id)
        self._history_req_generation[req_id] = self._history_generation
        self._req_bars.setdefault(req_id, [])
        # P17-T1: stamp last activity at registration and re-stamp it on each
        # accepted bar in on_historical_bar (the only two stamp sites).
        self._history_req_last_activity[req_id] = self._silence_now()
        # A reqId re-entering the wave is live again, not superseded: a
        # stale cancel tag must never misclassify a later 162 for it. The
        # tag's generation entry dies with the tag (P26/D74), so the ledger
        # never holds a tag whose membership set no longer does.
        self._cancelled_history_req_ids.discard(req_id)
        self._cancelled_history_gen.pop(req_id, None)
        self._host._register_req_id(req_id, self)

    def is_superseded(self, req_id: int) -> bool:
        """True when reqId was cancel-tagged (its inventoried-code error is
        a superseded ack).

        P7-W1 (S-P7-2): read by the window's error ingress to route an error
        for a superseded reqId at debug with no status-bar error. P17-T3
        (S-P17-3): generalised beyond the named 162 to every inventoried
        historical-request code.
        """
        return req_id in self._cancelled_history_req_ids

    def _history_event_accepted(self, req_id: int) -> bool:
        return (
            req_id in self._history_req_ids
            and self._history_req_generation.get(req_id)
            == self._history_generation
        )

    def _cancel_history_requests(self) -> None:
        for req_id in list(self._history_req_ids):
            self._host._unregister_req_id(req_id)
            try:
                self._host.md_manager.cancel_historical_data(req_id)
            except Exception as exc:
                # Q-43: true teardown cleanup — stays best-effort, logged
                # with the request context for strand diagnostics.
                _LOG.debug(
                    "Cancel best-effort cleanup failed for %s reqId=%s: %s: %s",
                    self.symbol, req_id, type(exc).__name__, exc,
                )
            # P7-W1 (S-P7-2): tag the cancel so a later 162 for this reqId
            # classifies as a superseded ack (debug, no status-bar error).
            # The slot was recorded after the send; a wave never refunds.
            self._cancelled_history_req_ids.add(req_id)
            # P26/D74: stamp the generation this tag belongs to. The tag is
            # kept for the current and previous generation only.
            self._cancelled_history_gen[req_id] = self._history_generation
        self._history_req_ids.clear()
        self._history_req_generation.clear()
        self._req_bars.clear()
        self._pending_bars = []
        # P17-T1: the wave terminated — drop silence stamps and park the
        # sweeper (a new wave re-arms it via _issue_wave_chunks).
        self._history_req_last_activity.clear()
        self._silence_timer.stop()
        # P14-W2 (S-P14-2): the wave terminated — clear the elapsed
        # baseline so the next wave re-stamps it. A coalesced reload never
        # cancels, so it can never clear the running baseline.
        self._wave_start_ts = None
        # P19-T2 (S-P19-4): the wave terminated — the pending-prefetch
        # marker dies with it. Every caller of this path (load-chart
        # cancel, teardown, stranded/disconnect finalise) is an abandonment;
        # only wave completion consumes the marker (see
        # MainWindow._on_session_wave_complete), never this path.
        self._pending_prefetch = False
        # P26/D72/D76: the wave terminated — a park can never survive it and
        # the readiness episode dies with it (a new wave re-announces).
        self._wave_parked = False
        self._wave_deferral_reason = ""
        self._wave_not_ready_announced = False

    def _prune_cancel_tags(self) -> None:
        """Bound the cancel-tag ledger to a generation window (P26/D74).

        Keeps every id whose tag was recorded at the current or the previous
        ``_history_generation`` and drops the rest. An id cancelled in the
        wave just cancelled (or the one before it) therefore still classifies
        as superseded — a benign acknowledgement is never a status-bar error
        (R168) — while a session that runs wave after wave cannot grow the
        tag set linearly with the wave count. The id set and the generation
        map are pruned together, so a membership read can never outlive its
        bookkeeping (or the other way round).
        """
        floor = self._history_generation - 1
        stale = [
            req_id
            for req_id, gen in self._cancelled_history_gen.items()
            if gen < floor
        ]
        for req_id in stale:
            self._cancelled_history_gen.pop(req_id, None)
            self._cancelled_history_req_ids.discard(req_id)

    def _history_wave_watchdog_bound_ms(self, wait_s: float = 0.0) -> int:
        """Window-relative strand bound (P7-W2, S-P7-3): max(base, wait+margin).

        ``base`` is one fifth of the rolling historical budget window and
        ``margin`` one twentieth — fractions of the tunable window, never
        literal seconds. A wave waiting out a legal
        pacing deferral of ``wait_s`` is therefore never flagged stranded
        inside its deferral, up to the full budget-window continuation.
        """
        window_s = float(getattr(pacing_manager, "_hist_window", 600.0) or 600.0)
        if window_s <= 0:
            window_s = 600.0
        base_ms = int(window_s * _WATCHDOG_BASE_WINDOW_FRACTION * 1000.0)
        margin_ms = int(window_s * _WATCHDOG_MARGIN_WINDOW_FRACTION * 1000.0)
        wait_ms = int(max(0.0, float(wait_s or 0.0)) * 1000.0)
        return max(base_ms, wait_ms + margin_ms)

    def _arm_history_wave_watchdog(self, wait_s: float = 0.0) -> None:
        """Arm the strand watchdog so it covers a ``wait_s`` deferral + margin.

        P7-W2 (S-P7-3): the bound is never below the scheduled continuation
        delay plus margin — a wave legitimately waiting on pacing never
        reads as stranded. Callers with no deferral scheduled omit the wait
        and get the window-relative base bound.
        """
        bound_ms = self._history_wave_watchdog_bound_ms(wait_s)
        self._history_wave_bound_ms = bound_ms
        self._history_wave_timer.stop()
        self._history_wave_timer.start(bound_ms)

    def _disarm_history_wave_watchdog(self) -> None:
        self._history_wave_timer.stop()

    def _settle_parked_wave(self) -> bool:
        """Settle a parked wave's bound once nothing is in flight (P26/D72).

        A cap-yielded queue is healthy work, not a stall: when the last
        in-flight member ends there is nothing left to bound, so the strand
        watchdog and the continuation timer are stopped and the wave waits
        for a resuming load. While any member is outstanding this is a no-op
        — a real stall inside a parked wave stays bounded (R166) and the
        unchanged watchdog path finalises it exactly once.

        Returns True when the wave settled, False otherwise.
        """
        if not self._wave_parked or self._history_req_ids:
            return False
        self._disarm_history_wave_watchdog()
        self._wave_continue_timer.stop()
        return True

    def _on_history_wave_timeout(self) -> None:
        self._host._on_session_history_wave_timeout(self)

    # ── P17-T1 silence retry (S-P17-2, S-P17-4) ──────────────────────────

    def _refresh_silence_sweeper(self) -> None:
        """Arm the sweeper only while history reqIds are in flight (AP-P17-1)."""
        if self._history_req_ids:
            if not self._silence_timer.isActive():
                self._silence_timer.start(_SILENCE_SWEEP_INTERVAL_MS)
        else:
            self._silence_timer.stop()

    def _sweep_silent_chunks(self) -> None:
        """Fire one silence retry per still-silent, never-retried chunk."""
        now = self._silence_now()
        for req_id in list(self._history_req_ids):
            plan = self._req_to_plan.get(req_id)
            if plan is None or plan in self._retried_plans:
                continue
            stamp = self._history_req_last_activity.get(req_id)
            if stamp is None:
                continue
            bound = silence_retry_bound_s(plan.bar_size, plan.duration)
            if now - stamp >= bound:
                self._retry_silent_chunk(req_id)

    def _surrender_chunk_bars(self, req_id: int) -> None:
        """Give up a re-requested chunk's in-memory bars (P26/D73).

        Pops the chunk's per-reqId buffer and identity-removes exactly those
        ``Bar`` objects from the flat wave record, so a chunk that will be
        re-issued cannot be counted twice when the re-issue redelivers the
        same timestamps. This is the one rule both retry paths share: the
        silence retry and the error-162 retry call this helper, so they are
        identical by construction. Rows already persisted by a completed
        chunk are untouched — ``save_bars`` is ``INSERT OR REPLACE`` on the
        mode-aware PK, so nothing is lost and nothing is duplicated. A chunk
        with no partial bars is a no-op.
        """
        chunk_bars = self._req_bars.pop(req_id, [])
        if not chunk_bars:
            return
        doomed = set(map(id, chunk_bars))
        self._pending_bars = [
            b for b in self._pending_bars if id(b) not in doomed
        ]

    def _retry_silent_chunk(self, req_id: int) -> None:
        """Cancel one silent chunk and re-issue its identical plan exactly once.

        Cancel goes through the existing ``cancel_historical_data`` path with
        superseded tagging and the post-issue slot kept (never refunded); the
        old reqId is dropped; the old chunk's bars are popped and removed from
        ``_pending_bars`` by identity (exactly-once, AP-P17-4); the identical
        plan is re-issued under the current generation with a new reqId and
        recorded in the shared ``_retried_plans`` allowance (S-P17-4), so a
        re-issue's own silence never re-issues (no third issue).
        """
        if req_id not in self._history_req_ids:
            return
        plan = self._req_to_plan.get(req_id)
        if plan is None or plan in self._retried_plans:
            return
        # 1. Cancel via the existing path (A158); tag superseded so late
        # arrivals on the old reqId fence at _history_event_accepted.
        try:
            self._host.md_manager.cancel_historical_data(req_id)
        except Exception as exc:
            _LOG.debug(
                "Silence-retry cancel best-effort failed for %s reqId=%s: "
                "%s: %s",
                self.symbol, req_id, type(exc).__name__, exc,
            )
        self._cancelled_history_req_ids.add(req_id)
        # P26/D74: the silence retry is the second tag site — record the
        # generation so the prune can bound this tag like the cancel path's.
        self._cancelled_history_gen[req_id] = self._history_generation
        # Post-issue rule (P7-W2): the cancelled issue keeps its pacing slot
        # — refund nothing.
        # 2. Drop the old reqId and its per-chunk state.
        # P33/D128 (S-P33-8): the cancel settles the old reqId — its routing
        # entry returns to baseline before the re-issue registers a new one.
        self._host._unregister_req_id(req_id)
        self._history_req_ids.discard(req_id)
        self._req_to_plan.pop(req_id, None)
        self._history_req_last_activity.pop(req_id, None)
        # 3. Surrender the old chunk's bars: the one shared rule both retry
        # paths use (bars already persisted per-chunk stay in the cache —
        # PK-idempotent — and are re-read, never duplicated in memory).
        self._surrender_chunk_bars(req_id)
        # 4. Record the shared once-only allowance BEFORE re-issuing, so any
        # outcome of the new issue (silence, 162) can never issue a third.
        self._retried_plans.add(plan)
        # 5. Paced re-issue of the identical plan at the same plan position
        # under the current generation with a new reqId.
        try:
            new_req_id = self._host.md_manager.req_historical_data(
                contract=self._wave_contract,
                timeframe=self._wave_timeframe,
                endDateTime=plan.endDateTime,
                whatToShow="TRADES",
                useRTH=1,
                extended_hours=self._wave_extended_hours,
                bar_size=plan.bar_size,
                duration=plan.duration,
            )
        except PacingExceeded as e:
            # Queue-with-deadline (S-P17-5): wait through the existing
            # continuation path, bounded by the unchanged watchdog.
            wait = getattr(e, "wait_seconds", None)
            if wait is None:
                wait = 1.0
            self._wave_plan_queue.insert(0, plan)
            self._schedule_wave_continuation(wait)
            self._refresh_silence_sweeper()
            return
        except IBKRNotReady:
            # P26/D76: not a pacing wait — a readiness episode, handled by
            # the same episode rule as the wave's own issue path.
            self._wave_plan_queue.insert(0, plan)
            self._note_readiness_deferral()
            self._refresh_silence_sweeper()
            return
        self._register_history_request(new_req_id)
        self._req_to_plan[new_req_id] = plan
        self._wave_issued_this_load += 1
        self._refresh_silence_sweeper()
        _LOG.warning(
            "Historical request %s silent %ss; retried as %s",
            req_id, silence_retry_bound_s(plan.bar_size, plan.duration),
            new_req_id,
        )

    def _on_prime_timeout(self) -> None:
        # Q-3: the backstop fired (fail open) — cancel any deferred priming
        # retry so it cannot re-enter after the live feed has attached.
        self._prime_retry_pending = False
        self._prime_retry_args = None
        # P7-W2 (S-P7-4): the backstop is an issued-but-unanswered prime, not
        # a skip — release the reservation without counting.
        self._prime_reserved = False
        self._host._on_session_prime_timeout(self)

    # ── D28.3 pacing-aware wave issuing ─────────────────────────────────

    def _status(self, msg: str, ms: int = 8000) -> None:
        """Best-effort status line (the host may be a stub in tests)."""
        bar = getattr(self._host, "status_bar", None)
        if bar is not None:
            bar.showMessage(msg, ms)

    def queue_wave_plans(self, plans, contract, timeframe: str,
                         extended_hours: bool) -> None:
        """D28.3: queue backfill plans and issue the first wave.

        P7-W1 (S-P7-1): a single load issues at most
        :func:`per_load_historical_cap` historical requests before yielding.
        Chunks are issued oldest-first across loads: when the 600s historical
        budget or the per-load cap is exhausted the remainder stays queued
        and resumes on a later load (replanned from the persisted cache),
        never storming TWS with 162s and never sleeping.
        """
        # P26/D74: a new wave is a new scope — the ledger of cancelled ids is
        # pruned to the current + previous generation here, and the failure
        # set starts empty, so neither can report a previous wave's state.
        self._prune_cancel_tags()
        self._wave_plan_queue = list(plans)
        self._wave_contract = contract
        self._wave_timeframe = timeframe
        self._wave_extended_hours = extended_hours
        self._retried_plans = set()
        self._backfill_failed_req_ids = set()
        self._req_bars = {}
        # P17-T1: a new wave re-stamps every chunk it issues.
        self._history_req_last_activity = {}
        self._wave_issued_this_load = 0
        # P26/D72/D76: a new plan list is never parked and never mid-episode.
        self._wave_parked = False
        self._wave_deferral_reason = ""
        self._wave_not_ready_announced = False
        # P14-W2 (S-P14-2): stamp the wave start once. A coalesced reload
        # never reaches here (Branch-A early-returns before the cancel), so
        # it can never reset the running baseline; a genuine new wave
        # re-stamps here after the load-path cancel cleared it.
        if self._wave_start_ts is None:
            self._wave_start_ts = time.time()
        self._issue_wave_chunks()

    def _issue_wave_chunks(self, max_per_wave: int | None = None) -> None:
        """Issue queued plans while the budget allows (D28.3 / P7-W1).

        ``max_per_wave`` is an explicit per-tick bound defaulting to the
        per-load cap; the load's remaining spend
        (``cap - _wave_issued_this_load``) clamps it further, so neither a
        direct call nor a pacing-deferred continuation can push one load
        past the cap. When the per-load spend is exhausted the remainder
        stays queued WITHOUT arming the continuation timer — it resumes on
        a later load. Pacing exhaustion still defers via the continuation
        timer as before.
        """
        cap = per_load_historical_cap()
        if max_per_wave is None:
            max_per_wave = cap
        remaining = max(0, cap - self._wave_issued_this_load)
        allowance = min(max_per_wave, remaining)
        issued = 0
        while self._wave_plan_queue and issued < allowance:
            plan = self._wave_plan_queue[0]
            try:
                req_id = self._host.md_manager.req_historical_data(
                    contract=self._wave_contract,
                    timeframe=self._wave_timeframe,
                    endDateTime=plan.endDateTime,
                    whatToShow="TRADES",
                    useRTH=1,
                    extended_hours=self._wave_extended_hours,
                    bar_size=plan.bar_size,
                    duration=plan.duration,
                )
            except PacingExceeded as e:
                # The pacing owner is authoritative: wait out the reported
                # deferral on the unchanged path (watchdog re-armed for it).
                wait = getattr(e, "wait_seconds", None)
                if wait is None:
                    wait = 1.0
                self._schedule_wave_continuation(wait)
                return
            except IBKRNotReady:
                # P26/D76: the handshake has not landed — a readiness
                # episode, not a pacing wait. Retry shortly on the unchanged
                # fallback; the episode arms the bound once (see
                # _note_readiness_deferral).
                self._note_readiness_deferral()
                return
            self._wave_plan_queue.pop(0)
            self._register_history_request(req_id)
            self._req_to_plan[req_id] = plan
            # P26/D76: the transport accepted a request — the readiness
            # episode is over (a later one re-announces).
            self._wave_deferral_reason = ""
            self._wave_not_ready_announced = False
            issued += 1
            self._wave_issued_this_load += 1
        # P17-T1: arm the silence sweeper while chunks are in flight.
        self._refresh_silence_sweeper()
        if self._wave_plan_queue:
            if self._wave_issued_this_load >= cap:
                # P7-W1: per-load spend exhausted — yield. The remainder stays
                # queued for a later load (oldest-first, from persisted cache);
                # no continuation timer, so this wave never carries the floor
                # by itself.
                self._status(
                    f"{self.symbol} — per-load budget reached "
                    f"({cap} historical request(s)); "
                    f"{len(self._wave_plan_queue)} chunk(s) resume on the "
                    "next load…"
                )
                # P26/D72: the queue is parked, not stalled. Settle the
                # strand bound now only when nothing is in flight (normally
                # members are, so the end/error paths settle it later).
                self._wave_parked = True
                self._settle_parked_wave()
                return
            # Hit the per-tick bound: space waves out over the rolling window.
            wait = pacing_manager.historical_wait_seconds()
            self._schedule_wave_continuation(max(wait, 1.0))

    def _continuation_delay_ms(self, wait_s: float) -> int:
        """Delay before re-issuing a deferred wave chunk (Q-17).

        The reported wait is authoritative: ``ceil + 50 ms`` guarantees the
        tick lands past the pacing gate even when the timer fires a few ms
        early. A near-zero residual means the previous tick was a hair early —
        retry on a short tick so the wave converges immediately instead of
        spinning on another full second (which would be early again).
        """
        wait_s = max(0.0, float(wait_s or 0.0))
        if wait_s < _NEAR_ZERO_WAIT_S:
            return _NEAR_ZERO_TICK_MS
        return int(math.ceil(wait_s * 1000.0)) + _CONTINUATION_MARGIN_MS

    @staticmethod
    def _format_wait(wait_s: float) -> str:
        """Human-readable wait for the status line — never a misleading '0s'."""
        if wait_s < 0.1:
            return "<0.1s"
        return f"{wait_s:.1f}s"

    def _schedule_wave_continuation(
        self, wait_s: float, *, transport_not_ready: bool = False
    ) -> None:
        """Defer the rest of the wave (D28.3): never sleeps, re-arms the
        watchdog so the deferred chunks don't trip the strand bound.

        Q-17: the wait is authoritative, not exact (see
        :meth:`_continuation_delay_ms`); a tick that lands a hair early retries
        on a short tick instead of rescheduling a full second forever.

        P7-W2 (S-P7-3): the watchdog is re-armed for this exact wait + margin,
        so the deferred chunks never trip the strand bound while waiting out
        their legal deferral.

        P26/D76: ``transport_not_ready`` selects the readiness-episode rule.
        A not-ready client pays no pacing wait: the caller owns the episode's
        single surfaced line and has armed the base bound once, so this path
        starts the timer on the unchanged fallback delay without re-arming —
        re-arming on every fixed tick would push the bound out forever. The
        default path is unchanged.
        """
        wait_s = max(0.0, float(wait_s or 0.0))
        self._wave_continue_wait_s = wait_s
        ms = self._continuation_delay_ms(wait_s)
        if not transport_not_ready:
            self._status(
                f"{self.symbol} — pacing-limited, continuing backfill in "
                f"{self._format_wait(wait_s)}…"
            )
            self._arm_history_wave_watchdog(wait_s)
        self._wave_continue_timer.start(ms)

    def _note_readiness_deferral(self) -> None:
        """Defer a wave whose transport reports not-ready (P26/D76).

        One episode, not one retry: the reason names the transport so the
        watchdog's finalise reason can too, the episode is surfaced exactly
        once, the base bound is armed once (only when no bound is already
        running) and the continuation restarts on the unchanged fallback
        delay without re-arming. An indefinitely not-ready client is
        therefore bounded by one watchdog interval instead of pushing the
        bound out on every fixed tick.
        """
        self._wave_deferral_reason = "IBKR not ready"
        if not self._wave_not_ready_announced:
            self._wave_not_ready_announced = True
            self._status(
                f"{self.symbol} — IBKR not ready; retrying backfill…"
            )
        if not self._history_wave_timer.isActive():
            self._arm_history_wave_watchdog()
        self._schedule_wave_continuation(1.0, transport_not_ready=True)

    def _on_wave_continue_timeout(self) -> None:
        self._issue_wave_chunks()

    def _wave_may_complete(self) -> bool:
        """The wave finalises only when nothing is in flight AND nothing
        remains queued for continuation (D28.3)."""
        return not self._history_req_ids and not self._wave_plan_queue

    def flush_pending_bars(self) -> int:
        """P7-W1: persist fetched-but-unfinalized bars (resume-not-restart).

        Saves ``_pending_bars`` to the mode-scoped cache and clears the list
        WITHOUT finalising (no render, no shortfall report): a same-symbol
        reload calls this before cancelling the previous wave, so the next
        load replans from the persisted depth instead of re-requesting it.
        Returns the number of bars saved. No-op when empty.
        """
        if not self._pending_bars:
            return 0
        BarCache.save_bars(
            self._pending_bars, ext_hours=self._wave_extended_hours
        )
        saved = len(self._pending_bars)
        self._pending_bars = []
        return saved

    def register_history_request(self, req_id: int) -> None:
        """Public wrapper: track a backfill-wave member reqId."""
        self._register_history_request(req_id)

    def on_historical_bar(self, req_id: int, bar) -> None:
        """Route one historical bar: priming feeds the aggregator (D27.9),
        wave members append to _pending_bars (D16)."""
        if self._prime_req_id is not None and req_id == self._prime_req_id:
            agg = self._aggregators.get(self._prime_timeframe)
            if agg is not None:
                ts = parse_ibkr_date(bar.date)
                # ESC-036: the clamp can over-reach — the 60 S floor pads a
                # short span up, so IBKR may return bars from BEFORE the current
                # period's start. Dropping them prevents ``BarAggregator.push``
                # from opening a fabricated previous-period candle (AC2).
                if (self._prime_period_start is None
                        or ts >= self._prime_period_start):
                    agg.push(
                        ts,
                        bar.open,
                        bar.high,
                        bar.low,
                        bar.close,
                        float(bar.volume),
                    )
            return
        if not self._history_event_accepted(req_id):
            return
        # P17-T1: every accepted bar re-stamps the trailing-silence window.
        self._history_req_last_activity[req_id] = self._silence_now()
        ts = parse_ibkr_date(bar.date)
        bar_obj = Bar(
            symbol=self.symbol,
            timeframe=self._wave_timeframe or "",
            ts=ts,
            open=bar.open,
            high=bar.high,
            low=bar.low,
            close=bar.close,
            volume=float(bar.volume),
        )
        self._pending_bars.append(bar_obj)
        # P7-W1 (S-P7-2): track the bar under its chunk so the chunk's end
        # marker can persist exactly this chunk (one save) and render it
        # (one set) without waiting for the rest of the wave.
        self._req_bars.setdefault(req_id, []).append(bar_obj)

    def _persist_chunk_bars(self, chunk_bars: list[Bar]) -> None:
        """Persist one completed chunk and render it (S-P7-2).

        Exactly one ``BarCache.save_bars`` plus one ``set_bars`` per
        completed chunk — never per bar. ``save_bars`` is idempotent
        (``INSERT OR REPLACE`` on the mode-aware PK), so an overlapping
        resume that re-fetches already-persisted bars changes no row.
        The re-read keeps the in-memory series identical to the cache
        (deduped, ascending), which is what makes resume-not-restart
        safe; ``set_bars`` emits ``bars_refreshed`` so the chart advances
        monotonically per chunk instead of only at the last chunk.
        """
        mode = self._wave_extended_hours
        BarCache.save_bars(chunk_bars, ext_hours=mode)
        timeframe = self._wave_timeframe
        if not timeframe:
            return
        all_bars = BarCache.get_bars(self.symbol, timeframe, ext_hours=mode)
        self.set_bars(timeframe, all_bars)
        # D27.1: same never-move-backward rule as the final finalise — the
        # live price is newer than history once realtime bars were observed.
        if not self._rt_seen:
            self.last_chart_price = (
                all_bars[-1].close if all_bars else None
            )

    def on_historical_data_end(self, req_id: int) -> None:
        """Route an end marker: priming completion attaches the live feed;
        a wave member persists + renders its chunk, and the last member
        triggers host finalization."""
        if self._prime_req_id is not None and req_id == self._prime_req_id:
            # P33/D128 (S-P33-8): the prime settled normally — its routing
            # entry returns to baseline before the id is cleared.
            self._host._unregister_req_id(req_id)
            self._prime_req_id = None
            self._prime_period_start = None
            self._prime_timer.stop()
            self._host._on_session_prime_complete(self)
            return
        if not self._history_event_accepted(req_id):
            return
        # P33/D128 (S-P33-8): a wave member's END is a settle — unregister its
        # routing entry so the table returns to its pre-wave size.
        self._host._unregister_req_id(req_id)
        self._history_req_ids.discard(req_id)
        self._req_to_plan.pop(req_id, None)
        # P17-T1: the reqId left the wave — drop its silence stamp.
        self._history_req_last_activity.pop(req_id, None)
        self._refresh_silence_sweeper()
        # P7-W1 (S-P7-2): per-chunk persist-and-render — this chunk's bars
        # survive a kill/reload mid-wave even though the remaining chunks
        # are still in flight. Superseded generations return above, so a
        # stale wave can neither persist nor paint over the current one.
        chunk_bars = self._req_bars.pop(req_id, [])
        self._persist_chunk_bars(chunk_bars)
        # P26/D72: the end marker is where a parked wave's bound is released
        # — the last in-flight member of a cap-yielded queue settles it here,
        # before the (unchanged) completion test below.
        self._settle_parked_wave()
        if not self._wave_may_complete():
            return
        # Last member ended: the host finalizes (persist the remainder +
        # render + status). Completed chunks are already in the cache, so
        # the finaliser owes only never-completed members' partial bars.
        self._host._on_session_wave_complete(self)

    def on_historical_error(self, req_id: int, code: int, msg: str) -> None:
        """D16: a failed wave member must not strand the wave. Drop it (so
        the set can still empty) and remember it for the shortfall report."""
        if self._prime_req_id is not None and req_id == self._prime_req_id:
            _LOG.warning(
                "Aggregator priming request %s failed [%s]: %s",
                req_id, code, msg,
            )
            # P33/D128 (S-P33-8): the prime's error is a settle — its routing
            # entry returns to baseline before the id is cleared.
            self._host._unregister_req_id(req_id)
            self._prime_req_id = None
            self._prime_period_start = None
            self._prime_timer.stop()
            if code == 200:
                # S-P20-3: error 200 rejects the contract — never fail open
                # to the live feed (no dead realtime on a rejected contract).
                # The host skips the attach; when no wave leg remains, the
                # wave finalizes with the verbatim AC-D16.4 shortfall.
                self._contract_rejected_200 = True
                self._backfill_failed_req_ids.add(req_id)
                self._settle_parked_wave()
                if self._wave_may_complete():
                    self._host._on_session_wave_complete(self)
                else:
                    self._host._on_session_prime_complete(self)
                return
            # Fail open: attach the live feed rather than strand the chart.
            self._host._on_session_prime_complete(self)
            return
        if req_id in self._history_req_ids:
            # D28.3: IBKR error 162 (pacing violation) retries once after a
            # backoff before the wave finalises short. The failed request
            # is dropped from the in-flight set; its plan is re-queued at
            # the front so the retry preserves newest-first order.
            if code == 162:
                # P26/D73: the retry will redeliver this chunk's timestamps,
                # so its partial bars are surrendered FIRST — through the one
                # helper the silence path uses — before the plan is re-queued.
                # Without this the re-issued chunk's bars would be counted
                # twice in the in-memory wave record.
                self._surrender_chunk_bars(req_id)
                plan = self._req_to_plan.pop(req_id, None)
                # P33/D128 (S-P33-8): the failed issue settles — its routing
                # entry is gone before the retry registers a new reqId.
                self._host._unregister_req_id(req_id)
                self._history_req_ids.discard(req_id)
                # P17-T1: the reqId left the wave — drop its silence stamp.
                self._history_req_last_activity.pop(req_id, None)
                if plan is not None and plan not in self._retried_plans:
                    self._retried_plans.add(plan)
                    self._wave_plan_queue.insert(0, plan)
                    _LOG.warning(
                        "Historical request %s hit pacing violation (162); "
                        "retrying chunk once after backoff", req_id,
                    )
                    self._status(
                        f"{self.symbol} — pacing violation (162); "
                        "retrying chunk once…"
                    )
                    wait = pacing_manager.historical_wait_seconds()
                    self._wave_continue_wait_s = wait
                    self._wave_continue_timer.start(
                        self._continuation_delay_ms(wait)
                    )
                    # P7-W2 (S-P7-3): cover the backoff deferral + margin so
                    # the retried chunk never trips the strand bound.
                    self._arm_history_wave_watchdog(wait)
                    self._refresh_silence_sweeper()
                    return
                _LOG.warning(
                    "Historical request %s failed [162] after retry; "
                    "finalising short", req_id,
                )
            # S-P20-3: TWS error 200 rejects the load's contract — latch it so
            # the host never attaches realtime to it and the wave finalizes
            # with the verbatim AC-D16.4 shortfall (no dead realtime reqIds).
            if code == 200:
                self._contract_rejected_200 = True
            # P33/D128 (S-P33-8): a failed wave member is a settle — its
            # routing entry returns to baseline.
            self._host._unregister_req_id(req_id)
            self._history_req_ids.discard(req_id)
            self._req_to_plan.pop(req_id, None)
            # P17-T1: the reqId left the wave — drop its silence stamp.
            self._history_req_last_activity.pop(req_id, None)
            self._backfill_failed_req_ids.add(req_id)
            _LOG.warning(
                "Historical request %s failed [%s]: %s", req_id, code, msg
            )
            self._refresh_silence_sweeper()
            # P26/D72: a failing member leaving a parked wave settles its
            # bound here too, exactly like the end marker.
            self._settle_parked_wave()
            if self._wave_may_complete():
                self._host._on_session_wave_complete(self)

    def prime_aggregator(self, contract, timeframe: str, now_ts: int,
                         extended_hours: bool,
                         retrying: bool = False) -> bool:
        """D27.9: fetch recent bars for the current partial period.

        The priming bar size follows the elapsed forming-period span
        (D43/ESC-036): the fine timeframes prime with `'5 secs'` bars (duration
        clamped into [60 S, 3600 S]) and the coarse timeframes ('4 hours'/
        '1 day'), whose spans exceed that ceiling, prime with `'1 min'` bars
        (duration clamped into [60 S, 1 D]).

        Per-span priming table (S-P8-5/DG98 — documentation only; the
        span-based branches below are generic over any span, so the D48/D52
        timeframes add rows here, never new branches below):
        intraday spans (<= 3600 s) ................ '5 secs' / [60 S, 3600 S]
        '30 mins' spans (<= 1800 s) ............... '5 secs' / [60 S, 3600 S]
        '4 hours' / '1 day' spans (<= 86400 s) ..... '1 min' / [60 S, 1 D]
        '1 week' spans (<= 604800 s) .............. '1 min' / [60 S, 1 D]
        '1 month' spans (~2.6 Ms) ................. '1 min' / [60 S, 1 D]
        '1 week' / '1 month' with a current-period base .. no request (S-P25-1)

        A week/month load whose series already holds the current period row
        primes **nothing**: the rendered row is the period's own aggregation
        (S-P25-1), so there is no seed-plus-fetch overlap to de-duplicate and
        the caller may attach the live feed immediately.

        ``retrying=True`` marks the single deferred re-entry (Q-3/Q-12). It is
        an explicit argument, never inferred from instance state: a retry that
        is still pacing-limited can therefore never fall back into the
        first-time branch, reschedule itself or restart the backstop.

        Returns True when a priming request was issued (or a pacing-limited
        request was deferred with one scheduled retry) — the caller must NOT
        attach the live feed yet; it attaches from on_historical_data_end,
        on_historical_error (fail-open), the prime timeout backstop, or the
        failed deferred retry.
        Returns False when there is nothing to prime, or when the one allowed
        retry could not issue (the caller fails open).
        """
        if not retrying:
            # A fresh call supersedes any deferred retry an earlier load on
            # this session scheduled; its stale QTimer.singleShot no-ops.
            self._prime_retry_pending = False
            self._prime_retry_args = None
        agg = self._aggregators.get(timeframe)
        if agg is None:
            return False
        # S-P25-1/S-P25-3 (AC-D67.3): a current-period base already covers
        # the forming candle, so no request is issued — on the first entry
        # and on the deferred retry alike, so a retry can never resurrect it.
        # False tells the caller to attach the live feed, exactly as at a
        # period boundary.
        base_candle = agg.current_bar() if agg.has_period_base else None
        if (base_candle is not None
                and agg.period_start(now_ts) == base_candle.ts):
            return False
        period_s = TIMEFRAME_SECONDS.get(timeframe, 300)
        if period_s <= 5:
            return False
        period_start = agg.period_start(now_ts)
        span_s = now_ts - period_start
        if span_s < 5:
            return False  # at a period boundary: nothing to prime
        # D43/ESC-036: pick the bar size from the span. A span up to the
        # '5 secs' ceiling stays on the fine branch (clamped into
        # [60 S, 3600 S]); a longer span (the coarse timeframes) uses
        # '1 min' bars clamped into [60 S, 1 D]. Either way the duration is
        # inside the accepted window for the chosen bar size, so IBKR never
        # rejects the request (error 321). A span below the floor is padded
        # up; the replay guard drops any resulting pre-period bars.
        if span_s <= _PRIME_MAX_SPAN_S:
            bar_size = "5 secs"
            prime_s = max(_PRIME_MIN_SPAN_S, min(span_s, _PRIME_MAX_SPAN_S))
        else:
            bar_size = "1 min"
            prime_s = max(_PRIME_MIN_SPAN_S, min(span_s, _PRIME_MAX_SPAN_1MIN_S))
        try:
            req_id = self._host.md_manager.req_historical_data(
                contract=contract,
                timeframe=timeframe,
                endDateTime="",
                whatToShow="TRADES",
                useRTH=1,
                extended_hours=extended_hours,
                bar_size=bar_size,
                duration=f"{prime_s} S",
            )
        except (PacingExceeded, IBKRNotReady) as e:
            if retrying:
                # Q-3/Q-12: the one allowed retry was also pacing-limited —
                # no issue, no reschedule, no timer restart. The retry caller
                # fails open (see :meth:`_on_prime_retry`).
                return False
            # Q-3 (defect B): DEFER, don't skip. historical_wait_seconds() is
            # non-zero for HISTORICAL_MIN_INTERVAL_S after ANY historical
            # request, so a load following a backfill wave almost always lands
            # here; skipping would drop the forming period's partial bars.
            # One scheduled retry, never a busy loop; the prime timeout stays
            # the backstop, armed for the retry's own deadline (D78) so it can
            # never pre-empt it.
            wait_s = max(
                1.0, float(getattr(e, "wait_seconds", 0.0) or 0.0)
            )
            _LOG.warning(
                "Aggregator priming pacing-limited; retrying once in %.1fs",
                wait_s,
            )
            self._prime_retry_pending = True
            self._prime_retry_args = (contract, timeframe, extended_hours)
            # P7-W2 (S-P7-4): prime precedence over the backfill wave. The
            # wave started alongside this prime, so the wave yields the
            # shared historical-interval gate: a queued wave's continuation
            # slips by exactly one HISTORICAL_MIN_INTERVAL_S (never a new
            # literal) so the prime retry below reaches the gate first
            # instead of starving behind the wave. The slip re-uses the
            # existing continuation path (watchdog re-armed there). The
            # explicit reservation is cleared when the prime issues or
            # fails open.
            self._prime_reserved = True
            if (
                self._wave_plan_queue
                and self._wave_continue_timer.isActive()
                and self._wave_continue_wait_s > 0
            ):
                self._schedule_wave_continuation(
                    self._wave_continue_wait_s
                    + settings.HISTORICAL_MIN_INTERVAL_S
                )
            # D78 (S-P27-3): one computed deadline, two timers. The backstop
            # covers the retry's own deferral (plus one grace tick) and, after
            # an issue, the answer to the issued prime below — never a flat
            # 15 s that would pre-empt a longer retry.
            retry_ms = max(1000, int(wait_s * 1000))
            self._prime_timer.start(_prime_backstop_ms(retry_ms))
            QTimer.singleShot(retry_ms, self._on_prime_retry)
            return True
        self._prime_req_id = req_id
        self._prime_timeframe = timeframe
        self._prime_symbol = self.symbol
        self._prime_period_start = period_start
        self._host._register_req_id(req_id, self)
        # P7-W2 (S-P7-4): the prime took its slot — the precedence
        # reservation is released.
        self._prime_reserved = False
        # Backstop: a priming request that never answers must not strand the
        # chart without a live feed. An issued prime keeps the flat 15 s
        # answer bound (D78: only the deferral is derived from its retry).
        self._prime_timer.start(_PRIME_BACKSTOP_MS)
        return True

    def _fail_open_prime(self, timeframe: str | None = None) -> None:
        """Q-12: attach the live feed when priming cannot issue.

        Stops the 15 s backstop, drops every priming/retry marker (so neither
        the scheduled callback nor the timeout can act again) and tells the
        host the prime is over. Idempotent: state is cleared first.

        P7-W2 (S-P7-4): a skipped prime — one that cannot issue even with
        precedence — is warning-level and counted, naming the symbol and
        timeframe, so a starved prime is visible instead of reading as the
        routine pacing-limited line. A merely deferred prime (first attempt,
        one retry scheduled) is not a skip and is never counted.
        """
        self._clear_prime_state()
        self._prime_skipped_count += 1
        _LOG.warning(
            "Skipped aggregator prime for %s [%s]: pacing-limited retry "
            "did not issue; attaching live feed (skip #%d)",
            self.symbol,
            timeframe if timeframe is not None else self._prime_timeframe,
            self._prime_skipped_count,
        )
        self._host._on_session_prime_complete(self)

    def _on_prime_retry(self) -> None:
        """Q-3 (defect B): the single deferred priming retry.

        Re-enters :meth:`prime_aggregator` with an EXPLICIT ``retrying=True``
        (Q-12) — the call cannot schedule another retry, restart the backstop
        or be mistaken for a first-time attempt. Only one retry is ever in
        flight; a teardown, a reload (``prepare_load``) or the prime-timeout
        backstop clears the flag, so a stale scheduled call is a no-op. When
        the retry cannot issue (pacing still closed, period boundary) the live
        feed is attached fail-open, exactly like the old skip path.
        """
        if not self._prime_retry_pending:
            return
        self._prime_retry_pending = False
        args = self._prime_retry_args
        self._prime_retry_args = None
        if args is None:
            return
        contract, timeframe, extended_hours = args
        if not self.prime_aggregator(
            contract, timeframe, int(time.time()), extended_hours,
            retrying=True,
        ):
            self._fail_open_prime(timeframe)
