"""Pure, Qt-free missing-span detection and chunked-request planner (D16).

This module is the decision layer behind historical-bar backfill. It answers two
questions without any UI, TWS or Qt dependency:

1. *Which trading sessions are missing?* — :func:`find_missing_spans` compares
   the cached bar timestamps against *now* at **mode-aware trading-day presence**
   granularity (a trading day with no cached bar inside the current mode's
   session window is missing — see :func:`present_days`) **plus bar-period
   granularity for the trailing ``TRAILING_BAR_GRANULARITY_DAYS`` trading days**
   (D27.7): a day with *some* bars but an intraday hole (e.g. a stranded wave's
   partial day) yields spans covering the hole, so a later load repairs it.
   Adjacent missing trading days merge into one :class:`MissingSpan`. Weekends
   and US-equity holidays are genuine closures and are never reported as
   missing. An empty cache returns ``[]`` (unless the ``min_sessions`` depth floor
   is requested, in which case it returns the single backwards floor span) so the
   caller falls back to the configured fetch window.

2. *How do we request them?* — :func:`plan_requests` first unions overlapping or
   touching missing spans (D118), then turns each merged span into one or more
   :class:`RequestPlan` objects, **newest chunk first**, with the ``endDateTime``
   anchor in the IBKR UTC-hyphenated ``yyyyMMdd-HH:mm:ss`` format. A chunk's
   duration is derived from the span it still has to cover — the smallest legal
   duration not shorter than that span, within the timeframe's configured
   duration (S-P33-4) — instead of always using the configured duration. Each
   distinct request identity ``(endDateTime, duration, bar_size)`` is planned
   **once** — two spans that share an anchor are the *same* request, so only the
   first occurrence in that newest-first order is emitted (D77) — and a span
   with no positive length (``end_ts <= start_ts``) yields no plan at all (D83).

3. *Where are the intraday holes?* — the bar-level pass assigns each cached bar
   to exactly **one** session window using half-open membership ``[start, end)``,
   with the *now* cap still inclusive so today's open session is never
   over-fetched, and reports a hole wherever two consecutive accounted instants
   (or a session edge and the nearest bar) are more than **1.5 bar periods**
   apart — one threshold for the leading, internal and trailing edges (D82).
   That window-membership rule is **not** the day-level presence predicate of
   :func:`present_days`, which stays inclusive at the window end; see that
   function's docstring for why the two predicates differ.

Public API:
    bar_period_seconds(timeframe)                    -> int
    floor_bar_budget(timeframe, ext_hours)           -> int
    find_missing_spans(cached_ts, now_ts, timeframe) -> list[MissingSpan]
    plan_requests(missing_spans, timeframe)          -> list[RequestPlan]

No PyQt6/pyqtgraph/Qt import appears anywhere in this module; importing it needs
no ``QApplication`` and opens no IBKR connection.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Iterable, List, Set

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover - Python < 3.9 fallback
    from backports.zoneinfo import ZoneInfo  # type: ignore

from config.settings import MIN_INTRADAY_SESSIONS, SESSION_BAR_CAP
from data.bar_aggregator import TIMEFRAME_SECONDS
from ibkr.market_data import TIMEFRAME_CONFIG
from services.market_calendar import is_trading_day, session_windows

_EASTERN = ZoneInfo("America/New_York")

# D42/S18: current-mode session length used by :func:`floor_bar_budget` —
# 6.5 h (RTH, 09:30-16:00 ET) or 16 h (ETH, 04:00-20:00 ET). The daily-or-larger
# timeframes are not covered by the floor and return the flat cap.
_RTH_WINDOW_SECONDS = 6 * 3600 + 30 * 60
_ETH_WINDOW_SECONDS = 16 * 3600

# Fallback timeframe mirroring BarAggregator / req_historical_data defaults.
_FALLBACK_TIMEFRAME = "5 mins"

# D27.7: how many trailing trading days get bar-period-granularity gap
# detection (vs day-presence). A stranded wave's partial day is always
# recent; older days keep the cheaper day-presence check. Configurable via
# the ``trailing_days`` parameter of :func:`find_missing_spans`.
TRAILING_BAR_GRANULARITY_DAYS = 5

# IBKR durationStr unit -> seconds. Mirrors IBKR's duration vocabulary so a
# configured duration ("1 D", "5 D", "10 D", "30 D", "1 Y") can be used as the
# chunk step.
_DURATION_UNIT_SECONDS = {
    "S": 1,
    "D": 86_400,
    "W": 7 * 86_400,
    "M": 30 * 86_400,
    "Y": 365 * 86_400,
}

__all__ = [
    "MissingSpan",
    "RequestPlan",
    "bar_period_seconds",
    "find_missing_spans",
    "floor_bar_budget",
    "futures_trading_days",
    "plan_requests",
    "present_days",
]


@dataclass(frozen=True)
class MissingSpan:
    """An inclusive trading-session span that has no cached bars.

    ``start_ts`` is the ET midnight at the start of the first missing trading
    day; ``end_ts`` is the end of the last missing trading day (the following ET
    midnight, or ``now_ts`` when the tail reaches into *now*'s day).
    """

    start_ts: int
    end_ts: int


@dataclass(frozen=True)
class RequestPlan:
    """One historical request derived from a :class:`MissingSpan` chunk."""

    endDateTime: str
    duration: str
    bar_size: str
    span_start_ts: int
    span_end_ts: int


# ---------------------------------------------------------------------------
# Timeframe / duration helpers
# ---------------------------------------------------------------------------
def bar_period_seconds(timeframe: str) -> int:
    """Return the per-bar period in seconds for ``timeframe``.

    Source of truth is :data:`data.bar_aggregator.TIMEFRAME_SECONDS`; unknown
    timeframes fall back to the same ``5 mins`` default used elsewhere.
    """
    return TIMEFRAME_SECONDS.get(timeframe, TIMEFRAME_SECONDS[_FALLBACK_TIMEFRAME])


def floor_bar_budget(timeframe: str, ext_hours: bool) -> int:
    """Return the floor-aware bar budget for ``timeframe`` in the current mode (S18).

    ``max(SESSION_BAR_CAP, ceil(MIN_INTRADAY_SESSIONS * window_seconds /
    bar_period) * 1.15)``, where ``window_seconds`` is the current mode's session
    length — 6.5 h (RTH, 09:30-16:00 ET) or 16 h (ETH, 04:00-20:00 ET) — and
    ``bar_period`` is :func:`bar_period_seconds`. The ``1.15`` factor is headroom
    so the ``AC-D16.8`` depth floor survives the load path's retention/trim
    (``BarCache.prune``'s ``keep``, the session caps and the panel's ``_bars``
    trim); the flat :data:`SESSION_BAR_CAP` stays the default and the lower bound.

    ``1 day`` (and any daily-or-larger timeframe) is **not** covered by the floor
    and returns the flat cap. The helper is pure and Qt-free.
    """
    period = bar_period_seconds(timeframe)
    if period >= 86_400:
        return SESSION_BAR_CAP
    window_seconds = _ETH_WINDOW_SECONDS if ext_hours else _RTH_WINDOW_SECONDS
    derived = math.ceil(MIN_INTRADAY_SESSIONS * window_seconds / period) * 1.15
    # ``ceil`` on the final value: ``ceil(...) * 1.15`` can land a hair under the
    # intended integer (e.g. 11700 * 1.15 == 13454.999999999998).
    return int(math.ceil(max(SESSION_BAR_CAP, derived)))


def _duration_to_seconds(duration: str) -> int:
    """Convert an IBKR ``durationStr`` (e.g. ``"5 D"``, ``"1 Y"``) to seconds."""
    token = (duration or "").strip().upper()
    if not token:
        raise ValueError("empty duration")
    if token[-1] in _DURATION_UNIT_SECONDS:
        magnitude = token[:-1].strip()
        if magnitude.isdigit():
            return int(magnitude) * _DURATION_UNIT_SECONDS[token[-1]]
    if token.isdigit():  # bare seconds
        return int(token)
    raise ValueError(f"unsupported duration: {duration!r}")


def _format_end_date(ts: int) -> str:
    """Format a unix ts as IBKR ``endDateTime`` ``yyyyMMdd-HH:mm:ss`` in UTC.

    Factored out of ``ui.main_window._ibkr_end_date`` so this module stays
    Qt-free while producing the identical anchor format.
    """
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y%m%d-%H:%M:%S")


# ---------------------------------------------------------------------------
# D118 / S-P33-4: the span-derived duration ladder
# ---------------------------------------------------------------------------
# ``plan_requests`` used to ask for the whole configured duration on every
# chunk. A 15-minute hole on ``1 min`` therefore bought ``30 D``. The ladder
# below instead picks the *smallest* duration that still covers the remaining
# span, from the two families this repository already issues: ``N S`` (whole
# minutes, 60 s floor) for a span under an hour, and ``N D`` / ``N Y`` above
# it. One bar period is the floor and the timeframe's configured duration is
# the ceiling.
_SECONDS_DURATION_LIMIT = 3600  # spans at/under an hour buy ``N S``
_SECONDS_PER_MINUTE = 60
_SECONDS_PER_DAY = 86_400
_DAYS_PER_YEAR = 365
_LEGAL_DAY_CEILING = 365  # IBKR's practical ``N D`` ceiling; wider -> ``N Y``


def _union_spans(spans: Iterable[MissingSpan]) -> List[MissingSpan]:
    """Merge overlapping or touching spans into disjoint intervals (D118).

    Spans are half-open ``[start_ts, end_ts)``; a span that starts exactly where
    another ends is touching and is merged. Spans separated by a gap stay
    separate — the detector keeps its reasons, and a separate request is how a
    disjoint hole is covered. Non-positive spans contribute nothing.
    """
    ordered = [
        span
        for span in sorted(spans, key=lambda s: (s.start_ts, s.end_ts))
        if span.end_ts > span.start_ts
    ]
    merged: List[MissingSpan] = []
    for span in ordered:
        if merged and span.start_ts <= merged[-1].end_ts:
            last = merged[-1]
            if span.end_ts > last.end_ts:
                merged[-1] = MissingSpan(start_ts=last.start_ts, end_ts=span.end_ts)
        else:
            merged.append(MissingSpan(start_ts=span.start_ts, end_ts=span.end_ts))
    return merged


def _span_duration(
    remaining_seconds: int,
    period_seconds: int,
    ceiling_duration: str,
    ceiling_seconds: int,
) -> tuple[str, int]:
    """Smallest legal duration covering ``remaining_seconds`` (S-P33-4).

    Returns ``(duration_string, duration_seconds)``. The duration is:
    ``N S`` with ``N`` a whole number of minutes (60 s floor) when the required
    span is under an hour; otherwise the smallest ``N D`` (or ``N Y`` once the
    span passes one year) that covers it. One bar period is the floor — a span
    shorter than a bar still buys one bar — and the configured duration is the
    ceiling: a span wider than it caps at the configured string, and the caller
    chunks from there.
    """
    required = max(remaining_seconds, period_seconds, 1)
    if required >= ceiling_seconds:
        return ceiling_duration, ceiling_seconds
    if required < _SECONDS_DURATION_LIMIT:
        minutes = max(1, math.ceil(required / _SECONDS_PER_MINUTE))
        seconds = minutes * _SECONDS_PER_MINUTE
        return f"{seconds} S", seconds
    days = math.ceil(required / _SECONDS_PER_DAY)
    if days <= _LEGAL_DAY_CEILING:
        return f"{days} D", days * _SECONDS_PER_DAY
    years = math.ceil(days / _DAYS_PER_YEAR)
    return f"{years} Y", years * _DAYS_PER_YEAR * _SECONDS_PER_DAY



# ---------------------------------------------------------------------------
# ET calendar helpers
# ---------------------------------------------------------------------------
def _et_date(ts: int) -> date:
    return datetime.fromtimestamp(ts, tz=_EASTERN).date()


def _et_day_start_ts(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, tzinfo=_EASTERN).timestamp())


def _day_session_window(day: date, ext_hours: bool) -> tuple[int, int] | None:
    """Return ``day``'s current-mode session window as ``(start_ts, end_ts)``.

    The window is ``09:30-16:00 ET`` when ``ext_hours`` is False (RTH) and
    ``04:00-20:00 ET`` when True (ETH), via
    :func:`market_calendar.session_windows`. ``None`` is returned for a genuine
    closure (weekend / US-equity holiday), which has no session window and so can
    never be *present*.
    """
    day_start = _et_day_start_ts(day)
    day_end = _et_day_start_ts(day + timedelta(days=1))
    windows = session_windows(day_start, day_end, ext_hours)
    if not windows:
        return None
    return windows[0]["start_ts"], windows[0]["end_ts"]


def present_days(
    cached_ts: Iterable[int], ext_hours: bool = False, is_futures: bool = False
) -> Set[date]:
    """Return the ET dates the cached series covers **in the current mode** (S15).

    The exported mode-aware presence predicate (AC-D16.9): a day is *present* iff
    at least one cached bar's timestamp falls inside **that day's current-mode
    session window** — ``09:30-16:00 ET`` when ``ext_hours`` is False (RTH) and
    ``04:00-20:00 ET`` when True (ETH) — computed via
    :func:`market_calendar.session_windows`. Bar timestamps are period **starts**
    (``data/bar_aggregator.py``), so the membership test applies to a bar's start
    timestamp, not its end.

    This replaces the mode-blind ``{_et_date(ts)}`` set: a day whose cached bars
    are all *outside* the current mode's window (e.g. only pre/post bars under
    RTH) is **not** present, so the RTH hole is reported rather than silently
    treated as filled; conversely RTH bars lie inside the extended window, so an
    RTH-only day is present under **both** modes. Genuine closures (weekend /
    holiday) have no window and are never present. The predicate is pure and
    Qt-free, and is reused verbatim by
    ``MainWindow._missing_backfill_trading_days`` (the AC-D16.4 shortfall report)
    so the planner and the report cannot disagree about presence.

    **Inclusive at the close, deliberately.** The equity membership test is
    ``window_start <= ts <= window_end`` — inclusive at *both* edges — and it is
    **not** the half-open ``[start, end)`` window-membership rule the bar-level
    gap pass uses (:func:`_bar_level_missing_spans`). The two answer different
    questions. This one is a per-day boolean over a cache whose coarse bars are
    stamped at the **end** of their period — a ``1 day`` bar arrives at the
    session close, ``16:00`` ET (the tree's own daily fixture convention,
    ``tests/test_history_backfill.py``) — so a half-open presence test would
    judge every cached daily day absent and re-request the whole daily history
    on every load, and it would turn the AC-D16.4 shortfall line into "every day
    short". Keeping the inclusive bound is what lets one predicate admit both
    stamp conventions (period-start-stamped intraday bars and period-end-stamped
    daily bars). Only *window membership* — which window a bar is counted in for
    the gap arithmetic, a partition in which no instant may count twice — is
    half-open.

    S-P20-5: ``is_futures=True`` switches to futures calendar-day presence —
    any bar on the ET calendar date counts (no window filter), Saturday is the
    only closure, and equity holidays are fetched rather than assumed (an empty
    fetch ends in honest shortfall, never a silent hole). Defaults to ``False``
    so every existing caller is byte-identical.
    """
    if is_futures:
        # Calendar-day presence: the near-24 h session has no meaningful
        # RTH/ETH split, so any bar on the ET date counts. Saturday alone is
        # closed (Sun-Fri trade); equity holidays stay open for futures.
        return {
            day
            for day in (_et_date(ts) for ts in cached_ts)
            if not _is_futures_closure(day)
        }
    by_day: dict[date, List[int]] = {}
    for ts in cached_ts:
        by_day.setdefault(_et_date(ts), []).append(ts)

    present: Set[date] = set()
    for day, day_ts in by_day.items():
        window = _day_session_window(day, ext_hours)
        if window is None:
            continue
        window_start, window_end = window
        if any(window_start <= ts <= window_end for ts in day_ts):
            present.add(day)
    return present


def _trading_days(start_day: date, end_day: date) -> List[date]:
    """Return trading days in ``[start_day, end_day]`` ascending."""
    days: List[date] = []
    current = start_day
    while current <= end_day:
        if is_trading_day(current):
            days.append(current)
        current += timedelta(days=1)
    return days


def _is_futures_closure(day: date) -> bool:
    """True only for Saturday — the single futures closure (S-P20-5, AP-P20-4).

    Futures trade Sun-Fri; the futures week has no weekend pair and no equity
    holiday (those sessions are fetched, never assumed — an empty fetch ends
    in honest shortfall, never a silent hole).
    """
    return day.weekday() == 5  # Saturday


def futures_trading_days(start_ts: int, end_ts: int) -> List[date]:
    """Return the ET futures-trading days in the inclusive range, ascending.

    Every ET calendar day except Saturday (S-P20-5): Sun-Fri trade, including
    US-equity holidays. Returns ``[]`` when ``end_ts < start_ts``.
    """
    if end_ts < start_ts:
        return []
    days: List[date] = []
    current = _et_date(start_ts)
    end = _et_date(end_ts)
    while current <= end:
        if not _is_futures_closure(current):
            days.append(current)
        current += timedelta(days=1)
    return days


def _build_span(first_day: date, last_day: date, now_ts: int) -> MissingSpan:
    start_ts = _et_day_start_ts(first_day)
    end_ts = min(now_ts, _et_day_start_ts(last_day + timedelta(days=1)))
    if end_ts < start_ts:
        end_ts = start_ts
    return MissingSpan(start_ts=start_ts, end_ts=end_ts)


def _floor_day(
    now_day: date, min_sessions: int, is_futures: bool = False
) -> date:
    """The ``min_sessions``-th trading day before the current session (S17).

    The current session is *now*'s ET day when it is a trading day, otherwise the
    most recent trading day at or before it (a weekend/holiday *now* still has a
    current session). The returned day is that many trading days earlier, so the
    caller can request the floor **backwards**. With ``is_futures`` (S-P20-5)
    the futures week applies (Saturday the only closure).
    """
    is_open = (
        (lambda day: not _is_futures_closure(day))
        if is_futures
        else is_trading_day
    )
    day = now_day
    while not is_open(day):
        day -= timedelta(days=1)
    floor = day
    remaining = min_sessions
    while remaining > 0:
        day -= timedelta(days=1)
        if is_open(day):
            remaining -= 1
            floor = day
    return floor


def _floor_missing_span(
    now_day: date,
    min_sessions: int,
    present: Set[date],
    now_ts: int,
    is_futures: bool = False,
) -> MissingSpan | None:
    """The single backwards floor span, or ``None`` once the floor is filled (S17).

    Covers ``[floor_day_start, earliest_present_day_start)`` — so the floor is
    fetched backwards and **collapses to empty** once the earliest present day
    reaches the floor day — or ``[floor_day_start, now]`` when nothing is present
    (including the empty-cache case). Returns ``None`` when the span would be
    empty.
    """
    start_ts = _et_day_start_ts(
        _floor_day(now_day, min_sessions, is_futures=is_futures)
    )
    if present:
        end_ts = min(_et_day_start_ts(min(present)), now_ts)
    else:
        end_ts = now_ts
    if end_ts <= start_ts:
        return None
    return MissingSpan(start_ts=start_ts, end_ts=end_ts)


# ---------------------------------------------------------------------------
# Missing-span detection
# ---------------------------------------------------------------------------
def find_missing_spans(
    cached_ts: Iterable[int],
    now_ts: int,
    timeframe: str,
    trailing_days: int = TRAILING_BAR_GRANULARITY_DAYS,
    ext_hours: bool = False,
    min_sessions: int = 0,
    is_futures: bool = False,
) -> List[MissingSpan]:
    """Return the trading sessions missing between the cached series and *now*.

    Detection is **mode-aware trading-day presence** — any trading day from the
    earliest cached day through *now*'s ET day with no cached bar inside the
    current mode's session window (``ext_hours``; see :func:`present_days`) is
    missing, and adjacent missing trading days merge into a single span (a weekend
    or holiday between two missing trading days does not split the span) — **plus
    bar-period granularity for the trailing ``trailing_days`` trading days**
    (D27.7): a day with *some* cached bars but an intraday hole (a stranded
    wave's partial day) yields spans covering the hole, so a later load repairs
    it. Genuine closures are never reported. An empty cache returns ``[]``.

    ``min_sessions`` (S17, default ``0``) adds the **backwards depth floor**: when
    it is ``> 0`` and the timeframe is intraday, the planner emits **at most one**
    additional :class:`MissingSpan` covering ``[floor_day_start,
    earliest_present_day_start)`` — where the floor day is the
    ``min_sessions``-th trading day before the current session — or
    ``[floor_day_start, now]`` when nothing is present (so an empty cache returns
    that floor span rather than ``[]``). The span is fetched backwards and
    collapses to empty once the earliest present day reaches the floor day. The
    default ``0`` keeps every existing caller's semantics exactly (``AP-D42-2``).

    S-P20-5: ``is_futures=True`` (default ``False``, preserving every existing
    caller byte-for-byte) switches to futures presence — calendar-day presence
    (any bar on the ET date counts, Saturday the only closure) with the
    futures week for the floor and the trailing-day enumeration, and full-day
    windows for the bar-level pass. Equity holidays are fetched, not assumed:
    an empty fetch ends in honest shortfall, never a silent hole.

    Bar-level detection is gap-based (it uses the cached timestamps, never
    assumed slot positions, so it is agnostic to bar anchoring): within each
    trailing day's session window, a gap of more than 1.5 bar periods between
    consecutive cached bars — or between a session edge and the nearest bar —
    is a missing span, capped at *now* so today's open session is never
    over-fetched. Days with zero cached bars are left to the day-presence
    pass. ``ext_hours`` selects the session window, matching the load's
    toggle. Daily (and larger) timeframes skip the bar-level pass: day
    presence is already bar granularity there.

    Choice note (D27.7): bar-period detection for trailing N days was picked
    over per-chunk completion records — it is stateless (no new table) and
    repairs any partial day regardless of how the wave stranded. Limitation:
    a gap IBKR genuinely has no bars for (trading halt, IPO morning) is
    re-probed on each load; the probe is one planner chunk and the cache
    dedups whatever returns.
    """
    ts_values = list(cached_ts)
    now_day = _et_date(now_ts)
    # S17: the floor is opt-in (``min_sessions > 0``) and intraday-only — a daily
    # (or larger) timeframe is already at the granularity the floor measures.
    floor_enabled = min_sessions > 0 and bar_period_seconds(timeframe) < 86_400

    if not ts_values:
        # S17: bypass the empty-cache early return when the floor is requested —
        # an empty cache becomes one span from the floor day to *now*.
        if floor_enabled:
            floor_span = _floor_missing_span(
                now_day, min_sessions, set(), now_ts, is_futures=is_futures
            )
            return [floor_span] if floor_span is not None else []
        return []

    present = present_days(ts_values, ext_hours, is_futures=is_futures)
    first_day = min(_et_date(ts) for ts in ts_values)

    spans: List[MissingSpan] = []
    if floor_enabled:
        floor_span = _floor_missing_span(
            now_day, min_sessions, present, now_ts, is_futures=is_futures
        )
        if floor_span is not None:
            spans.append(floor_span)

    if now_day >= first_day:
        if is_futures:
            # S-P20-5: the futures week — every ET day except Saturday.
            trading = [
                first_day + timedelta(days=n)
                for n in range((now_day - first_day).days + 1)
                if not _is_futures_closure(first_day + timedelta(days=n))
            ]
        else:
            trading = _trading_days(first_day, now_day)
        missing = [day for day in trading if day not in present]

        # Merge runs of consecutive *trading* days (holidays/weekends between them
        # do not break a run because they are absent from ``trading``).
        index = {day: i for i, day in enumerate(trading)}
        if missing:
            run_start = run_end = missing[0]
            for day in missing[1:]:
                if index[day] == index[run_end] + 1:
                    run_end = day
                else:
                    spans.append(_build_span(run_start, run_end, now_ts))
                    run_start = run_end = day
            spans.append(_build_span(run_start, run_end, now_ts))

        spans.extend(
            _bar_level_missing_spans(
                ts_values, now_ts, timeframe, trailing_days, ext_hours,
                is_futures=is_futures,
            )
        )
    return spans


def _bar_level_missing_spans(
    ts_values: List[int],
    now_ts: int,
    timeframe: str,
    trailing_days: int,
    ext_hours: bool,
    is_futures: bool = False,
) -> List[MissingSpan]:
    """D27.7: intraday holes in the trailing ``trailing_days`` trading days.

    Gap-based: for each trailing day with cached bars, a gap of more than 1.5
    bar periods between consecutive cached bars (or a session edge and the
    nearest bar) becomes a MissingSpan. See :func:`find_missing_spans`.

    Window membership is **half-open ``[start, end)``** — the assignment of a
    bar to one window of one day is a partition, so an instant stamped exactly
    at a session's end belongs to no window of that session (it can never be
    counted in two). The single exception is the window capped by *now*, where
    the bound is ``now_ts`` itself: ``[start, now_ts]`` stays inclusive so
    today's open session is never over-fetched. One ``gap_threshold`` of **1.5
    bar periods** governs the leading edge (session start -> first bar), the
    internal edges (bar -> bar) and the trailing edge (last bar -> bound).

    S-P20-5: with ``is_futures`` the trailing enumeration uses the futures
    week (Saturday the only closure) and each day's window is the full ET
    calendar day — overnight futures bars sit inside the window, so the
    overnight session is never reported as a hole.
    """
    period = bar_period_seconds(timeframe)
    if period >= 86_400 or trailing_days <= 0:
        return []
    gap_threshold = period * 1.5

    now_day = _et_date(now_ts)
    days: List[date] = []
    day = now_day
    while len(days) < trailing_days:
        is_open = not _is_futures_closure(day) if is_futures else is_trading_day(day)
        if is_open:
            days.append(day)
        day -= timedelta(days=1)

    by_day: dict[date, List[int]] = {}
    for ts in ts_values:
        by_day.setdefault(_et_date(ts), []).append(ts)

    spans: List[MissingSpan] = []
    for day in days:
        day_ts = sorted(by_day.get(day, ()))
        if not day_ts:
            continue  # owned by the day-presence pass
        day_start = _et_day_start_ts(day)
        day_end = _et_day_start_ts(day + timedelta(days=1))
        if is_futures:
            # S-P20-5: the near-24 h session is one full-day window — the
            # overnight range is trading time, never a hole.
            windows = [{"start_ts": day_start, "end_ts": day_end}]
        else:
            windows = session_windows(day_start, day_end, ext_hours)
        for window in windows:
            ws, we = window["start_ts"], window["end_ts"]
            bound = min(we, now_ts)
            # Window membership is half-open ``[ws, we)`` (a partition: no
            # instant belongs to two windows). The single exception is a window
            # capped by *now*, where ``bound`` is ``now_ts`` and the bound stays
            # inclusive so today's open session is not over-fetched (A232).
            if now_ts < we:
                in_window = sorted(t for t in day_ts if ws <= t <= bound)
            else:
                in_window = sorted(t for t in day_ts if ws <= t < bound)
            if not in_window:
                continue
            # Leading edge: session start -> first bar.
            if in_window[0] - ws > gap_threshold:
                spans.append(MissingSpan(start_ts=ws, end_ts=in_window[0]))
            # Internal gaps between consecutive cached bars.
            for prev, cur in zip(in_window, in_window[1:]):
                if cur - prev > gap_threshold:
                    spans.append(MissingSpan(start_ts=prev, end_ts=cur))
            # Trailing edge: last bar -> session bound (capped at now). One
            # threshold for every edge: 1.5 bar periods.
            last = in_window[-1]
            if bound - last > gap_threshold:
                spans.append(MissingSpan(start_ts=last, end_ts=bound))
    return spans


# ---------------------------------------------------------------------------
# Request planning
# ---------------------------------------------------------------------------
def plan_requests(
    missing_spans: Iterable[MissingSpan],
    timeframe: str,
) -> List[RequestPlan]:
    """Chunk missing spans into newest-first historical requests.

    Spans are first **unioned** (D118): overlapping or touching spans become one
    interval per timeframe, so two reasons for the same hole cannot buy two
    overlapping requests. Each merged span is then split newest-first: the
    newest chunk is anchored at the span end and each successive anchor steps
    back by the duration just chosen. A chunk's duration is the smallest legal
    duration that still covers the remaining part of the span — ``N S`` (whole
    minutes, 60 s floor) under an hour, ``N D`` / ``N Y`` above — with one bar
    period as the floor and the timeframe's configured duration as the ceiling
    (S-P33-4). Every plan carries the timeframe's ``bar_size`` and the merged
    span it was derived from.

    Two promises (D77/D83), both independent of how many *reasons* detection
    produced:

    * **One plan per request identity.** The identity is exactly the tuple
      ``req_historical_data`` is called with — ``(endDateTime, duration,
      bar_size)`` — so a second plan with the same identity would be the same
      request under a second reqId. A repeat identity is skipped: the first
      occurrence in the existing newest-first order wins and carries the
      current span's provenance.
    * **No plan for a span with no positive length.** ``end_ts <= start_ts``
      covers nothing, so it is skipped before unioning (which also keeps every
      remaining span one positive interval).

    The function stays pure: no DB, no clock, no Qt.
    """
    cfg = TIMEFRAME_CONFIG.get(timeframe, TIMEFRAME_CONFIG[_FALLBACK_TIMEFRAME])
    ceiling_duration = cfg["duration"]
    bar_size = cfg["bar_size"]
    ceiling_seconds = _duration_to_seconds(ceiling_duration)
    period_seconds = bar_period_seconds(timeframe)

    merged_spans = _union_spans(missing_spans)

    plans: List[RequestPlan] = []
    seen: set[tuple[str, str, str]] = set()
    for span in sorted(merged_spans, key=lambda s: s.end_ts, reverse=True):
        anchor = span.end_ts
        while anchor > span.start_ts:
            duration, duration_seconds = _span_duration(
                anchor - span.start_ts,
                period_seconds,
                ceiling_duration,
                ceiling_seconds,
            )
            end_dt = _format_end_date(anchor)
            key = (end_dt, duration, bar_size)
            if key not in seen:
                seen.add(key)
                plans.append(
                    RequestPlan(
                        endDateTime=end_dt,
                        duration=duration,
                        bar_size=bar_size,
                        span_start_ts=span.start_ts,
                        span_end_ts=span.end_ts,
                    )
                )
            anchor -= duration_seconds
    return plans
